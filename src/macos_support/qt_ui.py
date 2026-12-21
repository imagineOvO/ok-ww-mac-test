"""macOS Qt UI fixes, Apple HIG styling, and native Tahoe Liquid Glass integration."""

import importlib
import os
import sys

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False

MACOS_FONT_FAMILY = '".AppleSystemUIFont", "PingFang TC", "PingFang SC", "Helvetica Neue", sans-serif'
MACOS_MONO_FONT_FAMILY = '"SF Mono", "Menlo", "Monaco", monospace'

MACOS_MIN_WINDOW_WIDTH = 1120
MACOS_MIN_WINDOW_HEIGHT = 720

WINDOWS_ONLY_BASIC_OPTION_KEYS = (
    'Auto Resize Game Window',
    'Resize Game Window To',
    'Mute Game while in Background',
    'Launch with DX11',
    'Kill Launcher After Start',
    'Create Start Menu Shortcut',
    'Create Desktop Shortcut',
)

WINDOWS_ONLY_NOTIFICATION_KEYS = (
    'QQ Desktop Notification (Not Reliable)',
    'QQ Desktop Nickname',
    'WeChat Desktop Notification (Not Reliable)',
    'WeChat Desktop Nickname',
)

MACOS_INTERACTION_LABELS = {
    'Quartz': ('Quartz', 'macOS Native HID Input (Foreground)', None),
}

_MATERIAL_LABELS = {
    'zh_TW': {
        'acrylic': '液態玻璃',
        'mica': '毛玻璃',
        'none': '純色',
        'desc': '液態玻璃使用系統原生 Tahoe 玻璃材質，毛玻璃套用柔和霧面模糊。',
    },
    'zh_CN': {
        'acrylic': '液态玻璃',
        'mica': '毛玻璃',
        'none': '纯色',
        'desc': '液态玻璃使用系统原生 Tahoe 玻璃材质，毛玻璃应用柔和雾面模糊。',
    },
    'en': {
        'acrylic': 'Liquid Glass',
        'mica': 'Frosted Glass',
        'none': 'Solid',
        'desc': 'Liquid Glass uses native macOS Tahoe glass; Frosted Glass uses subtle behind-window vibrancy.',
    },
}


def _apply_macos_fonts():
    ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
    ok_qss = importlib.import_module('ok.ui.qt.kit.qss')

    ok_theme.FONT_FAMILY = MACOS_FONT_FAMILY
    ok_theme.MONO_FONT_FAMILY = MACOS_MONO_FONT_FAMILY
    ok_qss.FONT_FAMILY = MACOS_FONT_FAMILY
    ok_qss.MONO_FONT_FAMILY = MACOS_MONO_FONT_FAMILY


def _patch_app_style_and_fonts():
    from PySide6.QtWidgets import QApplication
    import ok.ui.qt.util.app as ok_app

    _apply_macos_fonts()

    # Keep Fusion as Qt's base style so QSS radii/padding work cleanly without QMacStyle clipping.
    existing_app = QApplication.instance()
    if existing_app is not None:
        existing_app.setStyle('Fusion')

    orig_init_app_config = ok_app.init_app_config

    def mac_init_app_config():
        _apply_macos_fonts()
        app, locale = orig_init_app_config()
        if app is not None:
            app.setStyle('Fusion')
        _apply_macos_fonts()
        return app, locale

    ok_app.init_app_config = mac_init_app_config


def _patch_theme_and_qss():
    from PySide6.QtGui import QColor
    ok_qss = importlib.import_module('ok.ui.qt.kit.qss')
    ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
    from src.macos_support.liquid_glass import (
        APPLE_DEFAULT_ACCENT,
        MACOS_DARK_TOKENS,
        MACOS_LIGHT_TOKENS,
        build_macos_liquid_glass_qss,
        get_macos_system_accent_color,
        is_reduced_transparency_enabled,
    )

    Backdrop = ok_theme.Backdrop

    ok_theme.DEFAULT_ACCENT = APPLE_DEFAULT_ACCENT
    ok_theme.LIGHT_TOKENS = dict(MACOS_LIGHT_TOKENS)
    ok_theme.DARK_TOKENS = dict(MACOS_DARK_TOKENS)
    ok_theme.BACKDROP_TINT = {
        (Backdrop.ACRYLIC, False): 0.14,
        (Backdrop.ACRYLIC, True): 0.22,
        (Backdrop.MICA, False): 0.30,
        (Backdrop.MICA, True): 0.36,
    }

    def mac_backdrop_supported(backdrop) -> bool:
        b = Backdrop(backdrop)
        return b in (Backdrop.NONE, Backdrop.MICA, Backdrop.ACRYLIC)

    def mac_supported_backdrops() -> list:
        return [Backdrop.NONE, Backdrop.MICA, Backdrop.ACRYLIC]

    def mac_background(self, name: str) -> QColor:
        if self._backdrop == Backdrop.NONE:
            return QColor(0, 0, 0, 0) if name == 'layer' else self.color(name)
        if name == 'sidebar':
            return QColor(0, 0, 0, 0)
        if name == 'layer':
            reduced = is_reduced_transparency_enabled()
            if self.is_dark():
                return QColor(28, 28, 32, 236 if reduced else 206)
            return QColor(255, 255, 255, 236 if reduced else 212)
        return self.frame_tint(self._backdrop)

    ok_theme.backdrop_supported = mac_backdrop_supported
    ok_theme.supported_backdrops = mac_supported_backdrops
    ok_theme.ThemeManager.background = mac_background

    orig_build_stylesheet = ok_qss.build_stylesheet

    def mac_build_stylesheet(manager) -> str:
        return orig_build_stylesheet(manager) + '\n' + build_macos_liquid_glass_qss(manager)

    ok_qss.build_stylesheet = mac_build_stylesheet

    if ok_theme.theme._accent.name().upper() == '#7C5CFF':
        ok_theme.theme._accent = get_macos_system_accent_color(dark=ok_theme.theme.is_dark())


def _patch_apple_kit_widgets():
    from PySide6.QtCore import QPoint, QRect, QRectF, QTimer, Qt
    from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
    import shiboken6
    import ok.ui.qt.kit.motion as ok_motion
    import ok.ui.qt.kit.navigation as ok_nav
    import ok.ui.qt.kit.switch as ok_switch
    import ok.ui.qt.kit.tabs as ok_tabs
    ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
    import ok.ui.qt.kit.window as ok_window
    from src.macos_support.liquid_glass import apply_macos_liquid_glass, sync_macos_window_min_size

    KW = ok_window.KitWindow
    TB = ok_window.TitleBar
    CL = ok_window.ContentLayer
    NV = ok_nav.NavigationView
    TS = ok_tabs.TabStrip
    SW = ok_switch.Switch

    # Critical: never let Windows paint_mica() paint an opaque bitmap over native Liquid Glass.
    KW._draws_mica = lambda self: False

    def _sync_title_bar_margins(win) -> None:
        bar = getattr(win, 'title_bar', None)
        if bar is None or bar.layout() is None:
            return
        left = 14 if win.isFullScreen() else 78
        bar.layout().setContentsMargins(left, 0, 14, 0)

    def _sync_window_glass(win) -> None:
        apply_macos_liquid_glass(
            win,
            backdrop=ok_theme.theme.backdrop().value,
            dark=ok_theme.theme.is_dark(),
            unified_titlebar=True,
            corner_radius=16.0,
        )
        _sync_title_bar_margins(win)

    orig_tb_init = TB.__init__

    def mac_tb_init(self, window):
        orig_tb_init(self, window)
        self.setFixedHeight(50)
        if self.layout() is not None:
            self.layout().setContentsMargins(78, 0, 14, 0)
            self.layout().setSpacing(8)

    TB.__init__ = mac_tb_init

    orig_kw_init = KW.__init__
    orig_kw_winid = KW.winId
    orig_kw_show = KW.showEvent
    orig_kw_change = KW.changeEvent
    orig_kw_theme_changed = KW._on_kit_theme_changed

    def mac_kw_winid(self):
        # Must be set before the very first winId() creates QNSWindow, otherwise
        # Qt Cocoa permanently locks NSWindow.isOpaque() to True.
        if not getattr(self, '_mac_translucent_prepared', False):
            self._mac_translucent_prepared = True
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        return orig_kw_winid(self)

    def mac_kw_init(self, parent=None):
        orig_kw_init(self, parent=parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        _sync_title_bar_margins(self)

    def mac_kw_show(self, event):
        orig_kw_show(self, event)
        _sync_window_glass(self)

        def _guard_post_show_size():
            if not shiboken6.isValid(self) or not self.isVisible():
                return
            min_w = max(0, int(self.minimumWidth()))
            min_h = max(0, int(self.minimumHeight()))
            target = getattr(self, '_macos_target_size', None)
            first_show_guard = not getattr(self, '_macos_first_show_guarded', False)
            self._macos_first_show_guarded = True
            want_w, want_h = min_w, min_h
            if first_show_guard and target:
                want_w = max(want_w, int(target[0]))
                want_h = max(want_h, int(target[1]))
            if want_w > 0 and want_h > 0 and (self.width() < want_w or self.height() < want_h):
                self.resize(max(self.width(), want_w), max(self.height(), want_h))
                sync_macos_window_min_size(self, min_w, min_h)
                _sync_window_glass(self)
            elif min_w > 0 and min_h > 0:
                sync_macos_window_min_size(self, min_w, min_h)

        QTimer.singleShot(0, _guard_post_show_size)

    def mac_kw_change(self, event):
        orig_kw_change(self, event)
        if event.type() == event.Type.WindowStateChange:
            _sync_title_bar_margins(self)

    def mac_kw_theme_changed(self):
        orig_kw_theme_changed(self)
        if self.isVisible():
            _sync_window_glass(self)

    KW.winId = mac_kw_winid
    KW.__init__ = mac_kw_init
    KW.showEvent = mac_kw_show
    KW.changeEvent = mac_kw_change
    KW._on_kit_theme_changed = mac_kw_theme_changed

    CL.RADIUS = 16

    def mac_cl_paint(self, _event) -> None:
        fill = ok_theme.theme.background('layer')
        if fill.alpha() == 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = ok_theme.theme.is_dark()
        edge = QColor(255, 255, 255, 36 if dark else 175)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, self.RADIUS * 2, self.RADIUS * 2)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)

    CL.paintEvent = mac_cl_paint

    def mac_nv_paint(self, event) -> None:
        NV.__bases__[0].paintEvent(self, event)
        rect = self._indicator.rect()
        if rect is None:
            return
        viewport = self._scroll.viewport()
        top = viewport.mapTo(self, QPoint(0, 0)).y()
        item = self._indicator.item()
        if self._indicator.is_animating() or item.parentWidget() is self:
            clip = QRectF(0, top, self.width(), self.height() - top)
        else:
            clip = QRectF(0, top, self.width(), viewport.height())
        rect = rect.intersected(clip)
        if rect.isEmpty():
            return
        accent = ok_theme.theme.color('accent')
        dark = ok_theme.theme.is_dark()
        fill = QColor(accent)
        fill.setAlphaF(0.22 if dark else 0.14)
        border = QColor(255, 255, 255, 42) if dark else QColor(accent.red(), accent.green(), accent.blue(), 68)
        ok_motion.paint_rounded(self, rect, 10, fill, border)

    NV.paintEvent = mac_nv_paint

    def mac_ts_paint(self, event) -> None:
        TS.__bases__[0].paintEvent(self, event)
        rect = self._indicator.rect()
        if rect is None:
            return
        if self._look == 'underline':
            ok_motion.paint_rounded(self, rect, 1.5, QColor(ok_theme.theme.color('accent')))
            return
        dark = ok_theme.theme.is_dark()
        if dark:
            fill = QColor(255, 255, 255, 44)
            border = QColor(255, 255, 255, 62)
        else:
            fill = QColor(255, 255, 255, 232)
            border = QColor(0, 0, 0, 20)
        ok_motion.paint_rounded(self, rect, 12, fill, border)

    TS.paintEvent = mac_ts_paint

    def mac_sw_paint(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(0.5, 0.5, self.WIDTH - 1, self.HEIGHT - 1)
        radius = track.height() / 2.0
        enabled = self.isEnabled()
        dark = ok_theme.theme.is_dark()
        if self._animation.state() != self._animation.State.Running:
            self._position = 1.0 if self.isChecked() else 0.0
        p = self._position

        if self.isChecked():
            accent = ok_theme.theme.accent()
            top_c = accent.lighter(112)
            bot_c = accent.darker(106)
            if not enabled:
                top_c.setAlphaF(0.45)
                bot_c.setAlphaF(0.45)
            grad = QLinearGradient(track.left(), track.top(), track.left(), track.bottom())
            grad.setColorAt(0.0, top_c)
            grad.setColorAt(1.0, bot_c)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
        else:
            off_color = QColor(120, 120, 128, 92 if dark else 56)
            if not enabled:
                off_color.setAlphaF(off_color.alphaF() * 0.6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(off_color)
        painter.drawRoundedRect(track, radius, radius)

        knob = 18.0
        pad = (self.HEIGHT - knob) / 2.0
        x = pad + (self.WIDTH - 2.0 * pad - knob) * p
        y = pad

        # Subtle soft drop shadow beneath the pure white Apple knob.
        shadow_alpha = 58 if enabled else 28
        painter.setBrush(QColor(0, 0, 0, shadow_alpha))
        painter.drawEllipse(QRectF(x, y + 1.0, knob, knob))

        knob_color = QColor(255, 255, 255, 255 if enabled else 190)
        painter.setBrush(knob_color)
        painter.drawEllipse(QRectF(x, y, knob, knob))

        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus and self._keyboard_focus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ok_theme.theme.accent(), 1.5))
            painter.drawRoundedRect(track.adjusted(-0.5, -0.5, 0.5, 0.5), radius, radius)

    SW.paintEvent = mac_sw_paint


def _patch_flow_layout_and_editors():
    from PySide6.QtCore import QPoint, QRect, QSize
    from PySide6.QtWidgets import QCheckBox, QSizePolicy, QWidget
    import ok.ui.qt.kit.layout as ok_layout
    import ok.ui.qt.tasks.config_editors as ok_editors

    FL = ok_layout.FlowLayout

    def _item_hint(item) -> QSize:
        hint = item.sizeHint()
        widget = item.widget()
        if widget is not None:
            return hint.expandedTo(widget.sizeHint())
        return hint

    orig_fl_init = FL.__init__

    def mac_fl_init(self, parent=None, spacing: int = 8, preferred_width: int = None, v_spacing: int = None):
        orig_fl_init(self, parent=parent, spacing=spacing, preferred_width=preferred_width)
        self._v_spacing = spacing if v_spacing is None else v_spacing

    def mac_fl_size_hint(self) -> QSize:
        minimum = self.minimumSize()
        if self._preferred_width is None:
            return minimum

        widths = [_item_hint(item).width() for item in self._items if not item.isEmpty()]
        margins = self.contentsMargins()
        margin_h = margins.left() + margins.right()
        max_item_width = max(widths, default=0) + margin_h
        single_row_width = sum(widths) + max(0, len(widths) - 1) * self._spacing + margin_h
        width = max(minimum.width(), max_item_width, min(single_row_width, self._preferred_width))
        return QSize(width, self.heightForWidth(width))

    def mac_fl_minimum_size(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize().expandedTo(_item_hint(item)))
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def mac_fl_arrange(self, rect: QRect, apply: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        v_spacing = getattr(self, '_v_spacing', self._spacing)
        for item in self._items:
            if item.isEmpty():
                continue
            hint = _item_hint(item)
            if x + hint.width() > area.right() + 1 and line_height > 0:
                x = area.x()
                y += line_height + v_spacing
                line_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()

    FL.__init__ = mac_fl_init
    FL.sizeHint = mac_fl_size_hint
    FL.minimumSize = mac_fl_minimum_size
    FL._arrange = mac_fl_arrange

    MSE = ok_editors.MultiSelectionEditor

    def mac_mse_init(self, config_desc, options, config, key):
        self.options = list(options)
        holder = QWidget()
        holder.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        flow = FL(holder, spacing=18, preferred_width=380, v_spacing=10)
        flow.setContentsMargins(2, 4, 8, 4)
        self.check_boxes = []
        for option in self.options:
            box = QCheckBox(ok_editors._app_tr(option))
            box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            box.toggled.connect(self._on_toggled)
            self.check_boxes.append(box)
            flow.addWidget(box)
        ok_editors.ConfigEditor.__init__(self, config_desc, config, key, holder, control_width=380)
        self.update_value()

    MSE.__init__ = mac_mse_init


def _patch_navigation_and_main_window():
    import ok.ui.qt.kit.navigation as ok_nav
    ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
    import ok.ui.qt.MainWindow as ok_mw
    import ok.ui.qt.tasks.tasks_page as ok_tasks_page
    from ok.ui.qt.kit import KitWindow
    from src.macos_support import ensure_cocoa_hotkey_monitor
    from src.macos_support.liquid_glass import get_macos_system_accent_color, sync_macos_window_min_size

    try:
        import ok.ui.qt.tasks.schedule_index_sync as ok_sched_sync
        ok_sched_sync.resolve_current_schedule_task = lambda: None
    except Exception as error:
        logger.debug(f'Skipped schedule_index_sync patch: {error}')

    NV = ok_nav.NavigationView
    orig_nv_init = NV.__init__
    orig_nv_add_section = NV.add_section

    def mac_nv_init(self, parent=None):
        orig_nv_init(self, parent=parent)
        self._bottom.setSpacing(6)
        if self.layout() is not None:
            self.layout().setSpacing(8)

    def mac_nv_add_section(self, key: str, title: str = None) -> None:
        existed = key in self._sections
        orig_nv_add_section(self, key, title=title)
        if not existed and key in self._sections:
            _box, box_layout, _header = self._sections[key]
            box_layout.setContentsMargins(0, 0, 0, 14)
            box_layout.setSpacing(6)

    NV.__init__ = mac_nv_init
    NV.add_section = mac_nv_add_section

    MW = ok_mw.MainWindow
    orig_mw_init = MW.__init__
    orig_mw_set_window_size = MW.set_window_size
    orig_mw_update_ok_config = MW.update_ok_config
    orig_mw_apply_nav_state = MW.apply_navigation_state
    orig_mw_switch_to = MW.switch_to

    _SIDEBAR_TIPS = {
        'zh_TW': ('顯示側邊欄', '隱藏側邊欄'),
        'zh_CN': ('显示侧边栏', '隐藏侧边栏'),
        'en': ('Show Sidebar', 'Hide Sidebar'),
    }

    def _sidebar_tip(visible: bool) -> str:
        from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
        show_tip, hide_tip = _SIDEBAR_TIPS[_locale_bucket(get_ui_locale_name())]
        return hide_tip if visible else show_tip

    def _set_macos_sidebar_visible(self, visible: bool) -> None:
        nav = getattr(self, 'navigation', None)
        if nav is not None:
            # Always keep the full expanded Fig 5 sidebar when visible.
            if hasattr(nav, 'set_compact'):
                nav.set_compact(False, animate=False)
            nav.setVisible(bool(visible))
        btn = getattr(self, '_macos_sidebar_toggle', None)
        if btn is not None:
            btn.setToolTip(_sidebar_tip(bool(visible)))
            btn.setChecked(bool(visible))
        ok_cfg = getattr(self, 'ok_config', None)
        if ok_cfg is not None:
            ok_cfg['navigation_expanded'] = bool(visible)
        mb = getattr(self, '_macos_menu_bar', None)
        if mb is not None and hasattr(mb, 'rebuild_view_menu'):
            mb.rebuild_view_menu()

    def _toggle_macos_sidebar(self) -> None:
        nav = getattr(self, 'navigation', None)
        cur = bool(nav is not None and nav.isVisible())
        self._set_macos_sidebar_visible(not cur)

    def _install_tahoe_toolbar(self) -> None:
        from PySide6.QtCore import QSize, Qt
        from PySide6.QtWidgets import QPushButton
        import shiboken6
        from ok.ui.qt.kit.icons import icon as kit_icon

        tb = getattr(self, 'title_bar', None)
        if tb is None or tb.layout() is None:
            return

        # Requirement 2: remove OK-WW icon, title, and version badge from top bar.
        for attr in ('icon_label', 'title_label', 'badge_label'):
            w = getattr(tb, attr, None)
            if w is not None:
                w.hide()

        # Requirement 1: circular Liquid Glass sidebar toggle beside traffic lights.
        toggle_btn = QPushButton(tb)
        toggle_btn.setObjectName('macSidebarToggle')
        toggle_btn.setCheckable(True)
        toggle_btn.setFixedSize(32, 32)
        toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle_btn.setIconSize(QSize(16, 16))
        toggle_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        def _refresh_toggle_icon():
            if shiboken6.isValid(toggle_btn):
                toggle_btn.setIcon(kit_icon('panel', 'text', 1.7))

        _refresh_toggle_icon()
        ok_theme.theme.changed.connect(_refresh_toggle_icon)
        toggle_btn.clicked.connect(lambda _c=False: self._toggle_macos_sidebar())
        tb.layout().insertWidget(0, toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self._macos_sidebar_toggle = toggle_btn

        nav = getattr(self, 'navigation', None)
        if nav is not None and getattr(nav, 'collapse_button', None) is not None:
            nav.collapse_button.hide()

        # Requirement 3: move RunBar controls to the top-right of TitleBar.
        rb = getattr(self, 'run_bar', None)
        if rb is not None:
            tb_layout = tb.layout()
            controls = (
                'ring', 'task_label', 'elapsed_label', 'cancel_task_button',
                'queue_pill', 'message_label', 'connection_pill', 'executor_button',
            )
            for attr in controls:
                ctrl = getattr(rb, attr, None)
                if ctrl is None:
                    continue
                if attr in ('connection_pill', 'executor_button'):
                    ctrl.setFixedHeight(34)
                tb_layout.addWidget(ctrl, 0, Qt.AlignmentFlag.AlignVCenter)
            rb.hide()
            rb.setFixedHeight(0)

    def mac_mw_init(self, *args, **kwargs):
        from PySide6.QtCore import QTimer
        import shiboken6

        executor = kwargs.get('executor')
        if executor is None and len(args) >= 2:
            executor = args[1]
        if executor is None:
            try:
                from ok import og
                executor = getattr(og, 'executor', None)
            except Exception:
                executor = None
        if executor is not None:
            for task in getattr(executor, 'onetime_tasks', ()) or ():
                task.support_schedule_task = False
        orig_mw_init(self, *args, **kwargs)
        self._install_tahoe_toolbar()
        ensure_cocoa_hotkey_monitor()
        from src.macos_support.tray_menu import install_macos_tray_menu
        self._macos_tray_controller = install_macos_tray_menu(self)
        from src.macos_support.menu_bar import install_macos_menu_bar
        self._macos_menu_bar = install_macos_menu_bar(self)
        # Apply default hidden sidebar state (Fig 4) unless saved otherwise.
        self._set_macos_sidebar_visible(bool(self.ok_config.get('navigation_expanded', False)))

        def _prompt_permissions():
            if shiboken6.isValid(self):
                from src.macos_support.permissions_ui import check_permissions_on_launch
                check_permissions_on_launch(self)

        QTimer.singleShot(400, _prompt_permissions)

    def mac_mw_apply_nav_state(self):
        ok_cfg = getattr(self, 'ok_config', None)
        visible = bool(ok_cfg.get('navigation_expanded', False)) if ok_cfg is not None else False
        if hasattr(self, '_set_macos_sidebar_visible'):
            self._set_macos_sidebar_visible(visible)
        else:
            orig_mw_apply_nav_state(self)

    def mac_mw_switch_to(self, widget):
        orig_mw_switch_to(self, widget)
        mb = getattr(self, '_macos_menu_bar', None)
        if mb is not None and hasattr(mb, 'refresh_dynamic'):
            mb.refresh_dynamic()

    def mac_mw_set_window_size(self, width, height, min_width, min_height):
        eff_min_w_req = max(int(min_width), MACOS_MIN_WINDOW_WIDTH)
        eff_min_h_req = max(int(min_height), MACOS_MIN_WINDOW_HEIGHT)
        eff_w_req = max(int(width), eff_min_w_req)
        eff_h_req = max(int(height), eff_min_h_req)

        screen = self.screen().availableGeometry()
        eff_w, eff_h, eff_min_w, eff_min_h = ok_mw.fit_window_size(
            eff_w_req, eff_h_req, eff_min_w_req, eff_min_h_req, screen.width(), screen.height()
        )

        ok_cfg = getattr(self, 'ok_config', None)
        target_w, target_h = eff_w, eff_h
        if ok_cfg is not None:
            saved_w = int(ok_cfg.get('window_width', 0) or 0)
            saved_h = int(ok_cfg.get('window_height', 0) or 0)
            if (saved_w > 0 and saved_w < eff_min_w) or (saved_h > 0 and saved_h < eff_min_h):
                logger.info(
                    f'Resetting stale undersized saved geometry {saved_w}x{saved_h} '
                    f'(min {eff_min_w}x{eff_min_h}) to centered {eff_w}x{eff_h}'
                )
                ok_cfg['window_width'] = 0
                ok_cfg['window_height'] = 0
                ok_cfg['window_x'] = 0
                ok_cfg['window_y'] = 0
            elif saved_w >= eff_min_w and saved_h >= eff_min_h:
                target_w, target_h, _, _ = ok_mw.fit_window_size(
                    saved_w, saved_h, eff_min_w, eff_min_h, screen.width(), screen.height()
                )

        self._macos_target_size = (target_w, target_h)
        orig_mw_set_window_size(self, eff_w, eff_h, eff_min_w, eff_min_h)
        sync_macos_window_min_size(self, eff_min_w, eff_min_h)

    def mac_mw_update_ok_config(self):
        if not self.isMaximized():
            min_w = max(0, int(self.minimumWidth()))
            min_h = max(0, int(self.minimumHeight()))
            geo = self.geometry()
            if (min_w > 0 and geo.width() < min_w) or (min_h > 0 and geo.height() < min_h):
                logger.debug(
                    f'Skipping degenerate geometry save {geo.width()}x{geo.height()} '
                    f'(< min {min_w}x{min_h})'
                )
                return
        return orig_mw_update_ok_config(self)

    def mac_native_event(self, event_type, message):
        return KitWindow.nativeEvent(self, event_type, message)

    def mac_system_accent(self, color_type_name='Accent'):
        return get_macos_system_accent_color(dark=ok_theme.theme.is_dark())

    MW._set_macos_sidebar_visible = _set_macos_sidebar_visible
    MW._toggle_macos_sidebar = _toggle_macos_sidebar
    MW._install_tahoe_toolbar = _install_tahoe_toolbar
    MW.__init__ = mac_mw_init
    MW.apply_navigation_state = mac_mw_apply_nav_state
    MW.switch_to = mac_mw_switch_to
    MW.set_window_size = mac_mw_set_window_size
    MW.update_ok_config = mac_mw_update_ok_config
    MW.nativeEvent = mac_native_event
    MW._system_accent = mac_system_accent

    TP = ok_tasks_page.TasksPage
    orig_tp_init = TP.__init__
    orig_tp_refresh = TP.refresh_tasks

    def mac_tp_init(self, *args, **kwargs):
        orig_tp_init(self, *args, **kwargs)
        detail = getattr(self, 'detail', None)
        if detail is not None:
            detail.setMinimumWidth(460)
        # Requirement 4: hide Tasks title ("任務") and horizontal filter bar; shown in system menu bar.
        if getattr(self, 'title_label', None) is not None:
            self.title_label.hide()
        if getattr(self, 'filter_tabs', None) is not None:
            self.filter_tabs.hide()
            self.filter_tabs.current_changed.connect(
                lambda _k: getattr(getattr(self.window(), '_macos_menu_bar', None), 'rebuild_tasks_menu', lambda: None)()
            )
        lay = self.layout()
        if lay is not None:
            lay.setContentsMargins(18, 10, 18, 16)
            lay.setSpacing(0)
            top_item = lay.itemAt(0)
            if top_item is not None and top_item.layout() is not None:
                top_item.layout().setSpacing(0)
                top_item.layout().setContentsMargins(0, 0, 0, 0)

    def mac_tp_refresh(self):
        orig_tp_refresh(self)
        win = self.window()
        mb = getattr(win, '_macos_menu_bar', None) if win is not None else None
        if mb is not None and hasattr(mb, 'rebuild_tasks_menu'):
            mb.rebuild_tasks_menu()

    TP.__init__ = mac_tp_init
    TP.refresh_tasks = mac_tp_refresh


def _patch_main_window_notifications():
    from PySide6.QtCore import QCoreApplication
    import ok.ui.qt.MainWindow as ok_mw
    from ok.ui.qt.kit.feedback import show_toast
    from src.macos_support.notifications import TASK_RUN_TRACKER, enrich_disrupted_notification

    MW = ok_mw.MainWindow
    orig_show_notification = MW.show_notification

    def mac_show_notification(self, message, title=None, error=False, tray=False,
                              show_tab=None, params=None, images=None):
        from ok import og
        translated_message = QCoreApplication.translate('app', message)
        if params:
            try:
                translated_message = translated_message.format(**params)
            except Exception:
                pass
        translated_title = og.app.tr(title) if title and getattr(og, 'app', None) is not None else (title or '')

        pending_tone = None
        enriched = enrich_disrupted_notification(
            message, title, error,
            translated_message=translated_message,
            translated_title=translated_title,
        )
        if enriched is not None:
            title, message, pending_tone = enriched
            translated_title, translated_message = title, message
            tray = True

        if pending_tone is None:
            pending_tone = TASK_RUN_TRACKER.pop_toast_tone(title or '', message or '')
        if pending_tone is None and (translated_title != (title or '') or translated_message != (message or '')):
            pending_tone = TASK_RUN_TRACKER.pop_toast_tone(translated_title, translated_message)

        notification_manager = getattr(self, 'notification_manager', None)
        force_external = bool(getattr(notification_manager, 'system_enabled', False))
        effective_tray = True if force_external else tray

        if pending_tone in ('success', 'warning', 'danger'):
            show_toast(
                self.window(),
                translated_message,
                translated_title or None,
                pending_tone,
                duration=10000,
            )
            if notification_manager is not None:
                notification_manager.notify_system(
                    translated_title,
                    translated_message,
                    error=(error or pending_tone in ('warning', 'danger')),
                    tray=effective_tray,
                )
                notification_manager.submit(translated_title, translated_message, images)
            self.navigate_tab(show_tab)
            return

        return orig_show_notification(
            self, message, title=title, error=error, tray=effective_tray,
            show_tab=show_tab, params=params, images=images,
        )

    MW.show_notification = mac_show_notification


def _patch_connection_popover():
    from PySide6.QtWidgets import QHBoxLayout
    import ok.ui.qt.shell.connection as ok_conn

    orig_device_label = ok_conn.device_label
    orig_interaction_options = ok_conn.interaction_options
    orig_popover_init = ok_conn.ConnectionPopover.__init__

    def mac_device_label(device: dict) -> str:
        if device.get('device') == 'windows':
            parts = ['macOS', str(device.get('nick') or ''), str(device.get('address') or '')]
            return ' · '.join(part for part in parts if part)
        return orig_device_label(device)

    def mac_interaction_options(device_manager, device: dict):
        if device.get('device') == 'windows':
            names = device_manager.available_interaction_methods(device)
            options = [
                MACOS_INTERACTION_LABELS.get(name, (name, '', None))
                for name in names
            ]
            current = (
                device_manager.get_preferred_interaction()
                if hasattr(device_manager, 'get_preferred_interaction')
                else device_manager.config.get('interaction')
            )
            index = names.index(current) if current in names else 0
            return options, index, names
        return orig_interaction_options(device_manager, device)

    def _widen_tight_rows(layout):
        if layout is None:
            return
        if isinstance(layout, QHBoxLayout) and layout.spacing() == 2:
            layout.setSpacing(6)
        for idx in range(layout.count()):
            child = layout.itemAt(idx).layout()
            if child is not None:
                _widen_tight_rows(child)

    def mac_popover_init(self, parent):
        orig_popover_init(self, parent)
        _widen_tight_rows(self.layout())
        details_label = getattr(self, 'details_label', None)
        if details_label is not None:
            details_label.setWordWrap(True)

    ok_conn.device_label = mac_device_label
    ok_conn.interaction_options = mac_interaction_options
    ok_conn.ConnectionPopover.__init__ = mac_popover_init


def _patch_settings_page_labels():
    try:
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        ok_settings = importlib.import_module('ok.ui.qt.settings.settings_page')
        from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
    except Exception as error:
        logger.debug(f'Skipped settings_page Liquid Glass label patch: {error}')
        return

    ok_settings.supported_backdrops = ok_theme.supported_backdrops

    SP = ok_settings.SettingsPage
    orig_add_appearance = SP._add_appearance

    def mac_add_appearance(self) -> None:
        orig_add_appearance(self)
        tabs = getattr(self, 'backdrop_tabs', None)
        if tabs is None:
            return
        labels = _MATERIAL_LABELS[_locale_bucket(get_ui_locale_name())]
        for key in ('acrylic', 'mica', 'none'):
            if key in getattr(tabs, '_items', {}):
                item = tabs.item(key)
                if hasattr(item, 'text_label'):
                    item.text_label.setText(labels[key])
                item.setToolTip(labels[key])
        row = tabs.parentWidget()
        while row is not None and type(row).__name__ != 'SettingRow':
            row = row.parentWidget()
        if row is not None:
            for lbl in row.findChildren(ok_settings.Label):
                if lbl.property('role') == 'secondary':
                    lbl.setText(labels['desc'])
                    break

    SP._add_appearance = mac_add_appearance


def _patch_global_config_options():
    import ok.util.GlobalConfig as ok_gc

    os.environ.setdefault('OK_DISABLE_PYAPPIFY', '1')

    orig_register_basic = ok_gc.register_basic_options
    orig_create_notif = ok_gc.create_notification_options

    def mac_register_basic_options(global_config, enable_blur=False, resize_to=None):
        config = orig_register_basic(global_config, enable_blur=enable_blur, resize_to=resize_to)
        registered = global_config.config_options.get('Basic Options')
        if registered is not None:
            if registered.config_type is None:
                registered.config_type = {}
            for key in WINDOWS_ONLY_BASIC_OPTION_KEYS:
                registered.config_type[key] = {'hidden': True}
        for key in (
            'Auto Resize Game Window',
            'Mute Game while in Background',
            'Launch with DX11',
            'Kill Launcher After Start',
        ):
            if key in config.default:
                config.default[key] = False
            if key in config:
                config[key] = False
        return config

    def mac_create_notification_options():
        option = orig_create_notif()
        if option.config_type is None:
            option.config_type = {}
        for key in WINDOWS_ONLY_NOTIFICATION_KEYS:
            option.config_type[key] = {'hidden': True}
        if option.config_description is not None:
            option.config_description[ok_gc.SYSTEM_NOTIFICATION_ENABLED] = (
                'Show notifications using macOS notifications'
            )
        return option

    ok_gc.register_basic_options = mac_register_basic_options
    ok_gc.create_notification_options = mac_create_notification_options


def _hide_display_labels(widget) -> None:
    from PySide6.QtWidgets import QLabel
    for lbl in widget.findChildren(QLabel):
        if lbl.property('role') == 'display':
            lbl.hide()


def _patch_minimal_page_headers():
    # Requirement 4: hide redundant display word hints & section bars on non-task pages.
    try:
        ok_settings = importlib.import_module('ok.ui.qt.settings.settings_page')
        SP = ok_settings.SettingsPage
        orig_sp_init = SP.__init__

        def mac_sp_init(self, *args, **kwargs):
            orig_sp_init(self, *args, **kwargs)
            _hide_display_labels(self)
            anchors = getattr(self, 'anchors', ()) or ()
            if anchors:
                holder = anchors[0].parentWidget()
                if holder is not None and holder is not self:
                    holder.hide()
            col = getattr(self, 'column', None)
            if col is not None:
                col.setContentsMargins(0, 14, 16, 40)
            lay = self.layout()
            if lay is not None:
                first_item = lay.itemAt(0)
                first_widget = first_item.widget() if first_item is not None else None
                if first_widget is not None and first_widget is not getattr(self, 'scroll', None):
                    first_widget.hide()
                lay.setContentsMargins(24, 14, 20, 0)
                lay.setSpacing(0)

        SP.__init__ = mac_sp_init
    except Exception as error:
        logger.debug(f'Skipped SettingsPage header patch: {error}')

    try:
        ok_about = importlib.import_module('ok.ui.qt.about.AboutTab')
        AT = ok_about.AboutTab
        orig_at_build_header = AT._build_header

        def mac_at_build_header(self, config, pyappify_module):
            header = orig_at_build_header(self, config, pyappify_module)
            ver_lbl = getattr(self, 'version_label', None)
            if ver_lbl is not None and 'macOS' not in ver_lbl.text():
                ver_lbl.setText(f'{ver_lbl.text()} · macOS arm64')
            return header

        AT._build_header = mac_at_build_header
    except Exception as error:
        logger.debug(f'Skipped AboutTab header patch: {error}')

    for mod_name, cls_name, method_name in (
        ('ok.ui.qt.shell.log_page', 'LogPage', '__init__'),
        ('ok.ui.qt.debug.diagnosis_page', 'DiagnosisPage', '__init__'),
        ('ok.ui.qt.settings.GlobalConfigTab', 'GlobalConfigTab', '__init__'),
        ('ok.ui.qt.tasks.EditTaskTab', 'EditTaskTab', '__init__'),
        ('ok.ui.qt.tasks.TemplateTab', 'TemplateTab', 'init_ui'),
        ('ok.ui.qt.tasks.ScheduleTaskTab', 'ScheduleTaskTab', '__init__'),
        ('ok.ui.qt.plugins.PluginTab', 'PluginTab', '__init__'),
    ):
        try:
            mod = importlib.import_module(mod_name)
            cls = getattr(mod, cls_name, None)
            if cls is None or not hasattr(cls, method_name):
                continue
            orig_fn = getattr(cls, method_name)

            def _make_wrapper(fn):
                def _wrapped(self, *args, **kwargs):
                    result = fn(self, *args, **kwargs)
                    _hide_display_labels(self)
                    return result
                return _wrapped

            setattr(cls, method_name, _make_wrapper(orig_fn))
        except Exception as error:
            logger.debug(f'Skipped {cls_name} header patch: {error}')


def install_macos_qt_ui_patches():
    """Install all macOS Qt style, Apple HIG, Liquid Glass, layout, popover, and config-hiding patches."""
    global _INSTALLED
    if sys.platform != 'darwin' or _INSTALLED:
        return
    _INSTALLED = True

    _patch_global_config_options()
    _patch_app_style_and_fonts()
    _patch_theme_and_qss()
    _patch_apple_kit_widgets()
    _patch_flow_layout_and_editors()
    _patch_navigation_and_main_window()
    _patch_main_window_notifications()
    _patch_connection_popover()
    _patch_settings_page_labels()
    _patch_minimal_page_headers()
    logger.info('Installed macOS Qt UI patches (Apple HIG, Tahoe Liquid Glass, FlowLayout anti-overlap)')
