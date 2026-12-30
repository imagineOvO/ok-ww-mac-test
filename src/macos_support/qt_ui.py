"""macOS Qt UI fixes, Apple HIG styling, and native Tahoe Liquid Glass integration."""

import importlib
import os
import sys

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False

MACOS_FONT_FAMILY = '".AppleSystemUIFont", "PingFang TC", "PingFang SC", "Helvetica Neue", sans-serif'
MACOS_MONO_FONT_FAMILY = '"SF Mono", "Menlo", "Monaco", monospace'

MACOS_MIN_WINDOW_WIDTH = 760
MACOS_MIN_WINDOW_HEIGHT = 520

# Apple HIG — Layout (8pt spatial grid, readable column, master-detail rhythm)
MACOS_GRID_UNIT = 8
MACOS_PAGE_MARGIN_H = 16
MACOS_PAGE_MARGIN_TOP = 12
MACOS_PAGE_MARGIN_BOTTOM = 16
MACOS_SECTION_SPACING = 20
MACOS_CARD_PADDING = 16
MACOS_ROW_PADDING_H = 16
MACOS_ROW_PADDING_V = 12
MACOS_ITEM_SPACING = 8
MACOS_READABLE_MAX_WIDTH = 760
MACOS_SIDEBAR_WIDTH = 200
MACOS_SUB_ROW_INDENT = 20
MACOS_CONTROL_COLUMN = 184
MACOS_TAB_CONTROL_MAX_WIDTH = 280
MACOS_TASKS_SPLIT_GAP = 12
MACOS_TASKS_LIST_MIN_WIDTH = 204
MACOS_TASKS_LIST_MAX_WIDTH = 280
MACOS_TASKS_DETAIL_MIN_WIDTH = 312
MACOS_DIAG_SIDEBAR_MIN_WIDTH = 220
MACOS_DIAG_SIDEBAR_MAX_WIDTH = 280

MACOS_TITLEBAR_HEIGHT = 52
MACOS_TITLEBAR_LEFT_WINDOWED = 94
MACOS_TITLEBAR_LEFT_FULLSCREEN = 16
MACOS_TITLEBAR_RIGHT = 16


def _apply_readable_column_margins(scroll_area, layout, *,
                                   max_width: int = MACOS_READABLE_MAX_WIDTH,
                                   base_h: int = MACOS_PAGE_MARGIN_H,
                                   top: int = MACOS_PAGE_MARGIN_TOP,
                                   bottom: int = 24) -> None:
    """Center scrollable form content within ``max_width`` while keeping safe side margins."""
    if scroll_area is None or layout is None:
        return
    viewport = scroll_area.viewport() if hasattr(scroll_area, 'viewport') else None
    vp_w = viewport.width() if viewport is not None and viewport.width() > 0 else scroll_area.width()
    if vp_w <= 0:
        layout.setContentsMargins(base_h, top, base_h, bottom)
        return
    extra = max(0, (vp_w - max_width) // 2)
    layout.setContentsMargins(base_h + extra, top, base_h + extra, bottom)


def _install_readable_column_margins(scroll_area, layout, *,
                                     max_width: int = MACOS_READABLE_MAX_WIDTH,
                                     base_h: int = MACOS_PAGE_MARGIN_H,
                                     top: int = MACOS_PAGE_MARGIN_TOP,
                                     bottom: int = 24) -> None:
    """Attach a viewport event filter that keeps ``layout`` centered at ``<= max_width``."""
    from PySide6.QtCore import QEvent, QObject

    if scroll_area is None or layout is None:
        return
    viewport = scroll_area.viewport()

    class _ReadableMarginFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
                _apply_readable_column_margins(
                    scroll_area, layout,
                    max_width=max_width, base_h=base_h, top=top, bottom=bottom,
                )
            return False

    flt = _ReadableMarginFilter(scroll_area)
    viewport.installEventFilter(flt)
    filters = getattr(scroll_area, '_macos_margin_filters', None)
    if filters is None:
        filters = []
        scroll_area._macos_margin_filters = filters
    filters.append(flt)
    _apply_readable_column_margins(
        scroll_area, layout,
        max_width=max_width, base_h=base_h, top=top, bottom=bottom,
    )


def _sync_tasks_split_widths(page) -> None:
    """Adapt TasksPage master/detail widths smoothly from 760px (sidebar open) to wide displays."""
    list_holder = getattr(page, 'list_holder', None)
    detail = getattr(page, 'detail', None)
    if detail is not None:
        detail.setMinimumWidth(MACOS_TASKS_DETAIL_MIN_WIDTH)
    if list_holder is None:
        return
    page_w = page.width()
    avail = max(0, page_w - 2 * MACOS_PAGE_MARGIN_H - MACOS_TASKS_SPLIT_GAP)
    if page_w <= 0 or avail <= 0:
        list_holder.setFixedWidth(MACOS_TASKS_LIST_MIN_WIDTH)
        return
    list_w = max(MACOS_TASKS_LIST_MIN_WIDTH, min(MACOS_TASKS_LIST_MAX_WIDTH, round(avail * 0.31)))
    if avail >= MACOS_TASKS_LIST_MIN_WIDTH + 360:
        list_w = min(list_w, avail - 360)
    elif avail >= MACOS_TASKS_LIST_MIN_WIDTH + MACOS_TASKS_DETAIL_MIN_WIDTH:
        list_w = min(list_w, avail - MACOS_TASKS_DETAIL_MIN_WIDTH)
    else:
        list_w = MACOS_TASKS_LIST_MIN_WIDTH
    list_w = max(MACOS_TASKS_LIST_MIN_WIDTH, min(MACOS_TASKS_LIST_MAX_WIDTH, int(list_w)))
    list_holder.setFixedWidth(list_w)


def _sync_diagnosis_sidebar_width(page) -> None:
    """Keep DiagnosisPage screenshot viewer dominant while adapting the Recent sidebar."""
    side = getattr(page, '_macos_diag_side', None)
    if side is None:
        return
    page_w = page.width()
    if page_w <= 0:
        side.setFixedWidth(MACOS_DIAG_SIDEBAR_MIN_WIDTH)
        return
    w = max(MACOS_DIAG_SIDEBAR_MIN_WIDTH, min(MACOS_DIAG_SIDEBAR_MAX_WIDTH, round(page_w * 0.27)))
    side.setFixedWidth(int(w))


def _show_help_popover(anchor, text: str) -> None:
    """Show or toggle a compact floating Liquid Glass help popover anchored to ``anchor``."""
    from PySide6.QtWidgets import QVBoxLayout
    import shiboken6
    from ok.ui.qt.kit.labels import Label
    from ok.ui.qt.kit.popover import Popover

    clean = str(text or '').strip()
    if not clean or anchor is None or not shiboken6.isValid(anchor):
        return
    win = anchor.window()
    if win is None or not shiboken6.isValid(win):
        return

    pop = getattr(win, '_macos_help_popover', None)
    if pop is not None and shiboken6.isValid(pop):
        if pop.isVisible() and getattr(pop, '_anchor', None) is anchor:
            pop.close_popover()
            return
        pop.close_popover()
        pop.deleteLater()

    pop = Popover(win)
    pop.setObjectName('macHelpPopover')
    pop.setFixedWidth(280)
    lay = QVBoxLayout(pop)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(0)
    lbl = Label(clean, 'secondary', pop, word_wrap=True)
    lay.addWidget(lbl)
    win._macos_help_popover = pop
    pop.popup(anchor, above=False, gap=6)


def _create_help_button(parent, text_getter):
    """Create a compact circular ``?`` button showing explanation text on hover and click."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    btn = QPushButton('?', parent)
    btn.setObjectName('macHelpButton')
    btn.setFixedSize(18, 18)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _resolve() -> str:
        raw = text_getter() if callable(text_getter) else text_getter
        return str(raw or '').strip()

    initial = _resolve()
    btn.setToolTip(initial)
    btn.setVisible(bool(initial))

    def _on_click():
        text = _resolve()
        if text:
            btn.setToolTip(text)
            _show_help_popover(btn, text)

    btn.clicked.connect(_on_click)
    return btn


def _should_animate(widget) -> bool:
    """Return True when subtle Apple-native animations should play for ``widget``."""
    if widget is None:
        return False
    if os.environ.get('QT_QPA_PLATFORM') == 'offscreen' or os.environ.get('PYTEST_CURRENT_TEST'):
        return False
    try:
        import shiboken6
        if not shiboken6.isValid(widget) or not widget.isVisible():
            return False
    except Exception:
        return False
    try:
        from src.macos_support.liquid_glass import is_reduced_motion_enabled
        if is_reduced_motion_enabled():
            return False
    except Exception:
        pass
    return True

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
        left = MACOS_TITLEBAR_LEFT_FULLSCREEN if win.isFullScreen() else MACOS_TITLEBAR_LEFT_WINDOWED
        bar.layout().setContentsMargins(left, 0, MACOS_TITLEBAR_RIGHT, 0)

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
        self.setFixedHeight(MACOS_TITLEBAR_HEIGHT)
        if self.layout() is not None:
            self.layout().setContentsMargins(MACOS_TITLEBAR_LEFT_WINDOWED, 0, MACOS_TITLEBAR_RIGHT, 0)
            self.layout().setSpacing(10)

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
        safe_area_attr = getattr(Qt.WidgetAttribute, 'WA_ContentsMarginsRespectsSafeArea', None)
        if safe_area_attr is not None:
            self.setAttribute(safe_area_attr, False)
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
    import ok.ui.qt.tasks.config_form as ok_config_form

    FL = ok_layout.FlowLayout

    if getattr(FL.__init__, '__name__', '') != 'mac_fl_init':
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

    if getattr(MSE.__init__, '__name__', '') != 'mac_mse_init':
        def mac_mse_init(self, config_desc, options, config, key):
            self.options = list(options)
            holder = QWidget()
            holder.setProperty('macStackedControl', True)
            holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            flow = FL(holder, spacing=16, preferred_width=None, v_spacing=MACOS_ITEM_SPACING)
            flow.setContentsMargins(0, 2, 0, 2)
            self.check_boxes = []
            for option in self.options:
                box = QCheckBox(ok_editors._app_tr(option))
                box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                box.toggled.connect(self._on_toggled)
                self.check_boxes.append(box)
                flow.addWidget(box)
            ok_editors.ConfigEditor.__init__(self, config_desc, config, key, holder, control_width=MACOS_CONTROL_COLUMN)
            self.update_value()

        MSE.__init__ = mac_mse_init

    if not getattr(ok_editors.config_editor, '_ok_ww_macos_editors_patched', False):
        orig_config_editor = ok_editors.config_editor

        def mac_config_editor(config_type, config_desc, config, key, value, task):
            the_type = config_type.get(key) if isinstance(config_type, dict) else None
            if isinstance(the_type, dict) and the_type.get('type') == 'macos_shortcut':
                from src.macos_support.shortcut_editor import ShortcutRecorderEditor
                return ShortcutRecorderEditor(config_desc, config, key)
            return orig_config_editor(config_type, config_desc, config, key, value, task)

        mac_config_editor._ok_ww_macos_editors_patched = True
        ok_editors.config_editor = mac_config_editor
        ok_config_form.config_editor = mac_config_editor


def _patch_navigation_and_main_window():
    ok_nav = importlib.import_module('ok.ui.qt.kit.navigation')
    ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
    ok_mw = importlib.import_module('ok.ui.qt.MainWindow')
    ok_tasks_page = importlib.import_module('ok.ui.qt.tasks.tasks_page')
    from ok.ui.qt.kit import KitWindow
    from src.macos_support import ensure_cocoa_hotkey_monitor
    from src.macos_support.liquid_glass import get_macos_system_accent_color, sync_macos_window_min_size

    try:
        ok_sched_sync = importlib.import_module('ok.ui.qt.tasks.schedule_index_sync')
        ok_sched_sync.resolve_current_schedule_task = lambda: None
    except Exception as error:
        logger.debug(f'Skipped schedule_index_sync patch: {error}')

    NV = ok_nav.NavigationView
    ok_nav.EXPANDED_WIDTH = MACOS_SIDEBAR_WIDTH
    ok_nav.SIDEBAR_PADDING = MACOS_GRID_UNIT
    orig_nv_init = NV.__init__
    orig_nv_add_section = NV.add_section
    orig_nv_add_item = NV.add_item

    def mac_nv_init(self, parent=None):
        orig_nv_init(self, parent=parent)
        self.setFixedWidth(MACOS_SIDEBAR_WIDTH)
        self._bottom.setSpacing(6)
        if self.layout() is not None:
            self.layout().setContentsMargins(MACOS_GRID_UNIT, 12, MACOS_GRID_UNIT, 12)
            self.layout().setSpacing(6)

    def mac_nv_add_section(self, key: str, title: str = None) -> None:
        existed = key in self._sections
        orig_nv_add_section(self, key, title=title)
        if not existed and key in self._sections:
            _box, box_layout, header = self._sections[key]
            box_layout.setContentsMargins(0, 0, 0, 16)
            box_layout.setSpacing(6)
            if header is not None:
                header.setContentsMargins(10, 4, 8, 4)

    def mac_nv_add_item(self, key: str, text: str, icon=None, section: str = None, bottom: bool = False):
        item = orig_nv_add_item(self, key, text, icon=icon, section=section, bottom=bottom)
        if item is not None:
            item.setFixedHeight(32)
        return item

    NV.__init__ = mac_nv_init
    NV.add_section = mac_nv_add_section
    NV.add_item = mac_nv_add_item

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

    def _set_macos_sidebar_visible(self, visible: bool, animate: bool = True) -> None:
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        import shiboken6

        target_visible = bool(visible)
        self._macos_sidebar_target_visible = target_visible
        nav = getattr(self, 'navigation', None)
        btn = getattr(self, '_macos_sidebar_toggle', None)
        if btn is not None:
            btn.setToolTip(_sidebar_tip(target_visible))
            btn.setChecked(target_visible)
        ok_cfg = getattr(self, 'ok_config', None)
        if ok_cfg is not None:
            ok_cfg['navigation_expanded'] = target_visible
        mb = getattr(self, '_macos_menu_bar', None)
        if mb is not None and hasattr(mb, 'rebuild_view_menu'):
            mb.rebuild_view_menu()

        if nav is None:
            return
        # Always keep the full expanded Fig 5 sidebar when visible.
        if hasattr(nav, 'set_compact'):
            nav.set_compact(False, animate=False)

        expanded_w = ok_nav.EXPANDED_WIDTH
        gen = int(getattr(self, '_macos_sidebar_anim_gen', 0)) + 1
        self._macos_sidebar_anim_gen = gen
        anim = getattr(self, '_macos_sidebar_anim', None)
        if anim is not None:
            anim.stop()

        if not animate or not _should_animate(self):
            nav.setFixedWidth(expanded_w)
            nav.setVisible(target_visible)
            return

        start_w = nav.width() if nav.isVisible() else 0
        end_w = expanded_w if target_visible else 0
        if start_w == end_w:
            nav.setFixedWidth(expanded_w)
            nav.setVisible(target_visible)
            return

        if anim is None:
            anim = QVariantAnimation(self)
            anim.setDuration(220)
            anim.setEasingCurve(QEasingCurve.Type.OutQuart)

            def _on_step(val):
                target_nav = getattr(self, 'navigation', None)
                if target_nav is not None and shiboken6.isValid(target_nav):
                    target_nav.setFixedWidth(max(0, int(val)))

            def _on_finish():
                target_nav = getattr(self, 'navigation', None)
                if target_nav is None or not shiboken6.isValid(target_nav):
                    return
                if not getattr(self, '_macos_sidebar_target_visible', False):
                    target_nav.hide()
                target_nav.setFixedWidth(expanded_w)

            anim.valueChanged.connect(_on_step)
            anim.finished.connect(_on_finish)
            self._macos_sidebar_anim = anim

        if target_visible:
            nav.setFixedWidth(max(0, start_w))
            nav.show()
        anim.setStartValue(int(start_w))
        anim.setEndValue(int(end_w))
        anim.start()

    def _toggle_macos_sidebar(self) -> None:
        nav = getattr(self, 'navigation', None)
        cur = getattr(self, '_macos_sidebar_target_visible', bool(nav is not None and nav.isVisible()))
        self._set_macos_sidebar_visible(not cur, animate=True)

    def _switch_to_macos_floating_panel(self) -> None:
        hud_ctrl = getattr(self, '_macos_floating_controller', None)
        if hud_ctrl is not None and callable(getattr(hud_ctrl, 'switch_to_floating_window', None)):
            hud_ctrl.switch_to_floating_window()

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
        toggle_btn.setFixedSize(34, 34)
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

        def _floating_switch_tooltip() -> str:
            from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
            bucket = _locale_bucket(get_ui_locale_name())
            if bucket == 'zh_TW':
                return '切換至懸浮視窗'
            if bucket == 'zh_CN':
                return '切换至悬浮窗口'
            return 'Switch to Floating Panel'

        floating_btn = QPushButton('↙', tb)
        floating_btn.setObjectName('macFloatingSwitchBtn')
        floating_btn.setFixedSize(34, 34)
        floating_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        floating_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        floating_btn.setToolTip(_floating_switch_tooltip())
        floating_btn.clicked.connect(lambda _c=False: self._switch_to_macos_floating_panel())
        tb.layout().insertWidget(1, floating_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self._macos_floating_switch_button = floating_btn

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
        try:
            global _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD
            from src.macos_support.floating_panel import install_floating_hud
            self._macos_floating_controller = install_floating_hud(self)
            if _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD:
                _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD = False
                self._macos_floating_controller.panel.show_floating()
        except Exception as error:
            logger.debug(f'Skipped floating HUD install: {error}')
            self._macos_floating_controller = None
        try:
            install_macos_quit_event_filter(self)
        except Exception as error:
            logger.debug(f'Skipped macOS quit event filter install: {error}')
        tray = getattr(self, 'tray', None)
        if tray is not None:
            try:
                tray.hide()
            except Exception:
                pass
            try:
                tray.setVisible(False)
            except Exception:
                pass
            try:
                tray.show = lambda: None
            except Exception:
                pass
        try:
            from src.macos_support.floating_panel import set_macos_activation_policy
            set_macos_activation_policy(accessory=False)
        except Exception:
            pass
        from src.macos_support.tray_menu import install_macos_tray_menu
        self._macos_tray_controller = install_macos_tray_menu(self)
        from src.macos_support.menu_bar import install_macos_menu_bar
        self._macos_menu_bar = install_macos_menu_bar(self)
        # Apply default hidden sidebar state (Fig 4) unless saved otherwise.
        self._set_macos_sidebar_visible(bool(self.ok_config.get('navigation_expanded', False)), animate=False)

        def _prompt_permissions():
            if shiboken6.isValid(self):
                from src.macos_support.permissions_ui import check_permissions_on_launch
                check_permissions_on_launch(self)

        def _check_updates():
            if shiboken6.isValid(self):
                from src.macos_support.updater import check_for_updates_on_launch
                check_for_updates_on_launch(self)

        QTimer.singleShot(400, _prompt_permissions)
        QTimer.singleShot(1500, _check_updates)

    def mac_mw_apply_nav_state(self):
        ok_cfg = getattr(self, 'ok_config', None)
        visible = bool(ok_cfg.get('navigation_expanded', False)) if ok_cfg is not None else False
        if hasattr(self, '_set_macos_sidebar_visible'):
            self._set_macos_sidebar_visible(visible, animate=False)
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
    MW._switch_to_macos_floating_panel = _switch_to_macos_floating_panel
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
    orig_tp_select = TP.select_task
    orig_tp_resize = getattr(TP, 'resizeEvent', None)
    orig_tp_show = getattr(TP, 'showEvent', None)

    def mac_tp_init(self, *args, **kwargs):
        orig_tp_init(self, *args, **kwargs)
        # Calm recessed source list hierarchy vs elevated detail workspace card.
        for sec_attr in ('onetime_section', 'trigger_section'):
            sec = getattr(self, sec_attr, None)
            if sec is not None:
                sec.setProperty('look', 'inset')
                if getattr(sec, 'header', None) is not None:
                    sec.header.setFixedHeight(40)
                    h_lay = sec.header.layout()
                    if h_lay is not None:
                        h_lay.setContentsMargins(12, 0, 12, 0)
                        h_lay.setSpacing(MACOS_ITEM_SPACING)
                if getattr(sec, 'rows_layout', None) is not None:
                    sec.rows_layout.setContentsMargins(MACOS_GRID_UNIT, 6, MACOS_GRID_UNIT, MACOS_GRID_UNIT)
                    sec.rows_layout.setSpacing(4)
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
            lay.setContentsMargins(
                MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP,
                MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_BOTTOM,
            )
            lay.setSpacing(0)
            top_item = lay.itemAt(0)
            if top_item is not None and top_item.layout() is not None:
                top_item.layout().setSpacing(0)
                top_item.layout().setContentsMargins(0, 0, 0, 0)
            body_item = lay.itemAt(1)
            if body_item is not None and body_item.layout() is not None:
                body_item.layout().setSpacing(MACOS_TASKS_SPLIT_GAP)
        if getattr(self, 'list_column', None) is not None:
            self.list_column.setSpacing(MACOS_TASKS_SPLIT_GAP)
        _sync_tasks_split_widths(self)

    def mac_tp_resize(self, event):
        if orig_tp_resize is not None:
            orig_tp_resize(self, event)
        _sync_tasks_split_widths(self)

    def mac_tp_show(self, event):
        if orig_tp_show is not None:
            orig_tp_show(self, event)
        _sync_tasks_split_widths(self)

    def mac_tp_refresh(self):
        orig_tp_refresh(self)
        win = self.window()
        mb = getattr(win, '_macos_menu_bar', None) if win is not None else None
        if mb is not None and hasattr(mb, 'rebuild_tasks_menu'):
            mb.rebuild_tasks_menu()

    def mac_tp_select(self, task, scroll_to: bool = True):
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        import shiboken6

        prev_task = getattr(self, 'selected_task', None)
        orig_tp_select(self, task, scroll_to=scroll_to)
        if task is None or task is prev_task:
            return
        detail = getattr(self, 'detail', None)
        card = getattr(detail, 'card', None) if detail is not None else None
        if not _should_animate(card) or card.graphicsEffect() is not None:
            return
        prev_anim = getattr(card, '_macos_fade_anim', None)
        if prev_anim is not None:
            prev_anim.stop()
        effect = QGraphicsOpacityEffect(card)
        effect.setOpacity(0.55)
        card.setGraphicsEffect(effect)
        anim = QVariantAnimation(card)
        anim.setDuration(140)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.55)
        anim.setEndValue(1.0)
        card._macos_fade_anim = anim

        def _step(val):
            try:
                if shiboken6.isValid(card) and isinstance(card.graphicsEffect(), QGraphicsOpacityEffect):
                    card.graphicsEffect().setOpacity(float(val))
            except RuntimeError:
                pass

        def _done():
            try:
                if shiboken6.isValid(card) and isinstance(card.graphicsEffect(), QGraphicsOpacityEffect):
                    card.setGraphicsEffect(None)
            except RuntimeError:
                pass

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        anim.start()

    TP.__init__ = mac_tp_init
    TP.refresh_tasks = mac_tp_refresh
    TP.select_task = mac_tp_select
    TP.resizeEvent = mac_tp_resize
    TP.showEvent = mac_tp_show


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
                    lbl.hide()
                    break
            if hasattr(row, '_sync_help_button'):
                row._sync_help_button()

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
    # Requirement 4: hide redundant display word hints & section bars on non-task pages,
    # and enforce uniform Apple HIG outer margins & readable centered form columns.
    from PySide6.QtWidgets import QSpacerItem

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
            scroll = getattr(self, 'scroll', None)
            if col is not None:
                col.setSpacing(MACOS_SECTION_SPACING)
                if scroll is not None:
                    _install_readable_column_margins(
                        scroll, col,
                        max_width=MACOS_READABLE_MAX_WIDTH,
                        base_h=MACOS_PAGE_MARGIN_H,
                        top=MACOS_PAGE_MARGIN_TOP,
                        bottom=24,
                    )
                else:
                    col.setContentsMargins(MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP, MACOS_PAGE_MARGIN_H, 24)
            lay = self.layout()
            if lay is not None:
                first_item = lay.itemAt(0)
                first_widget = first_item.widget() if first_item is not None else None
                if first_widget is not None and first_widget is not scroll:
                    first_widget.hide()
                # Keep outer margins zero so scrollbar hugs the window edge natively.
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setSpacing(0)

        SP.__init__ = mac_sp_init
    except Exception as error:
        logger.debug(f'Skipped SettingsPage header patch: {error}')

    try:
        ok_gct = importlib.import_module('ok.ui.qt.settings.GlobalConfigTab')
        from PySide6.QtWidgets import QScrollArea
        GCT = ok_gct.GlobalConfigTab
        orig_gct_init = GCT.__init__

        def mac_gct_init(self, *args, **kwargs):
            orig_gct_init(self, *args, **kwargs)
            _hide_display_labels(self)
            scrolls = self.findChildren(QScrollArea)
            if scrolls:
                scroll = scrolls[0]
                contents = scroll.widget()
                col = contents.layout() if contents is not None else None
                if col is not None:
                    col.setSpacing(MACOS_SECTION_SPACING)
                    _install_readable_column_margins(
                        scroll, col,
                        max_width=MACOS_READABLE_MAX_WIDTH,
                        base_h=MACOS_PAGE_MARGIN_H,
                        top=MACOS_PAGE_MARGIN_TOP,
                        bottom=24,
                    )

        GCT.__init__ = mac_gct_init
    except Exception as error:
        logger.debug(f'Skipped GlobalConfigTab layout patch: {error}')

    try:
        ok_about = importlib.import_module('ok.ui.qt.about.AboutTab')
        from PySide6.QtWidgets import QScrollArea
        AT = ok_about.AboutTab
        orig_at_init = AT.__init__
        orig_at_build_header = AT._build_header

        def mac_at_init(self, *args, **kwargs):
            orig_at_init(self, *args, **kwargs)
            col = getattr(self, 'vBoxLayout', None)
            if col is not None:
                col.setSpacing(MACOS_SECTION_SPACING)
                scrolls = self.findChildren(QScrollArea)
                if scrolls:
                    _install_readable_column_margins(
                        scrolls[0], col,
                        max_width=MACOS_READABLE_MAX_WIDTH,
                        base_h=MACOS_PAGE_MARGIN_H,
                        top=MACOS_PAGE_MARGIN_TOP,
                        bottom=24,
                    )
                else:
                    col.setContentsMargins(MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP, MACOS_PAGE_MARGIN_H, 24)

        def mac_at_build_header(self, config, pyappify_module):
            header = orig_at_build_header(self, config, pyappify_module)
            ver_lbl = getattr(self, 'version_label', None)
            if ver_lbl is not None and 'macOS' not in ver_lbl.text():
                ver_lbl.setText(f'{ver_lbl.text()} · macOS arm64')
            return header

        AT.__init__ = mac_at_init
        AT._build_header = mac_at_build_header
    except Exception as error:
        logger.debug(f'Skipped AboutTab header patch: {error}')

    try:
        ok_log = importlib.import_module('ok.ui.qt.shell.log_page')
        LP = ok_log.LogPage
        orig_lp_init = LP.__init__

        def mac_lp_init(self, *args, **kwargs):
            orig_lp_init(self, *args, **kwargs)
            _hide_display_labels(self)
            lay = self.layout()
            if lay is not None:
                lay.setContentsMargins(MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP, MACOS_PAGE_MARGIN_H, 12)
                lay.setSpacing(12)
                toolbar_item = lay.itemAt(0)
                toolbar = toolbar_item.layout() if toolbar_item is not None else None
                if toolbar is not None:
                    toolbar.setSpacing(MACOS_ITEM_SPACING)
                    # Remove the orphaned 12px spacer right after the hidden display label so
                    # level_combo aligns cleanly with the leading edge of logView.
                    spacer_item = toolbar.itemAt(1)
                    if isinstance(spacer_item, QSpacerItem):
                        spacer_item.changeSize(0, 0)
                        toolbar.removeItem(spacer_item)
                    toolbar.invalidate()

        LP.__init__ = mac_lp_init
    except Exception as error:
        logger.debug(f'Skipped LogPage layout patch: {error}')

    try:
        ok_diag = importlib.import_module('ok.ui.qt.debug.diagnosis_page')
        DP = ok_diag.DiagnosisPage
        orig_dp_init = DP.__init__
        orig_dp_resize = getattr(DP, 'resizeEvent', None)

        def mac_dp_init(self, *args, **kwargs):
            orig_dp_init(self, *args, **kwargs)
            _hide_display_labels(self)
            lay = self.layout()
            if lay is not None:
                lay.setContentsMargins(
                    MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP,
                    MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_BOTTOM,
                )
                lay.setSpacing(12)
                header_item = lay.itemAt(0)
                if header_item is not None and header_item.layout() is not None:
                    header_item.layout().setSpacing(MACOS_ITEM_SPACING)
                body_item = lay.itemAt(1)
                body_lay = body_item.layout() if body_item is not None else None
                if body_lay is not None:
                    body_lay.setSpacing(12)
                    side_item = body_lay.itemAt(1)
                    side = side_item.widget() if side_item is not None else None
                    if side is not None:
                        self._macos_diag_side = side
                        _sync_diagnosis_sidebar_width(self)

        def mac_dp_resize(self, event):
            if orig_dp_resize is not None:
                orig_dp_resize(self, event)
            _sync_diagnosis_sidebar_width(self)

        DP.__init__ = mac_dp_init
        DP.resizeEvent = mac_dp_resize
    except Exception as error:
        logger.debug(f'Skipped DiagnosisPage layout patch: {error}')

    for mod_name, cls_name, method_name in (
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
                    lay = self.layout()
                    if lay is not None:
                        lay.setContentsMargins(
                            MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_TOP,
                            MACOS_PAGE_MARGIN_H, MACOS_PAGE_MARGIN_BOTTOM,
                        )
                    return result
                return _wrapped

            setattr(cls, method_name, _make_wrapper(orig_fn))
        except Exception as error:
            logger.debug(f'Skipped {cls_name} header patch: {error}')


def _patch_apple_motion():
    """Tune Qt kit motion curves and add subtle, reduced-motion-aware macOS reveals."""
    from PySide6.QtCore import QEasingCurve, QVariantAnimation, Qt
    from PySide6.QtWidgets import QGraphicsOpacityEffect
    import shiboken6

    def _clear_opacity_effect(widget):
        try:
            if shiboken6.isValid(widget) and isinstance(widget.graphicsEffect(), QGraphicsOpacityEffect):
                widget.setGraphicsEffect(None)
        except RuntimeError:
            pass

    def _run_glide_fade(widget, *, dy: int, duration: int):
        prev_anim = getattr(widget, '_macos_reveal_anim', None)
        if prev_anim is not None:
            prev_anim.stop()
        target_x = widget.x()
        target_y = widget.y()
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        widget.move(target_x, target_y + dy)
        anim = QVariantAnimation(widget)
        anim.setDuration(duration)
        anim.setEasingCurve(QEasingCurve.Type.OutQuart)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        widget._macos_reveal_anim = anim
        widget._macos_reveal_target = (target_x, target_y)

        def _step(val):
            try:
                if not shiboken6.isValid(widget):
                    return
                t = float(val)
                widget.move(target_x, target_y + round((1.0 - t) * dy))
                eff = widget.graphicsEffect()
                if isinstance(eff, QGraphicsOpacityEffect):
                    eff.setOpacity(t)
            except RuntimeError:
                pass

        def _done():
            try:
                if shiboken6.isValid(widget):
                    widget.move(target_x, target_y)
                    _clear_opacity_effect(widget)
            except RuntimeError:
                pass

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        anim.start()

    try:
        ok_motion = importlib.import_module('ok.ui.qt.kit.motion')
        ASW = ok_motion.AnimatedStackedWidget
        orig_asw_init = ASW.__init__

        def mac_asw_init(self, orientation=Qt.Orientation.Vertical, distance: int = 10,
                         duration: int = 200, parent=None):
            eff_duration = 200 if duration == 250 else duration
            orig_asw_init(self, orientation=orientation, distance=distance, duration=eff_duration, parent=parent)
            self._animation.setEasingCurve(QEasingCurve.Type.OutQuart)

        ASW.__init__ = mac_asw_init

        SI = ok_motion.SlidingIndicator
        orig_si_init = SI.__init__

        def mac_si_init(self, host, rect_for, duration: int = 190):
            eff_duration = 190 if duration == 250 else duration
            orig_si_init(self, host, rect_for, duration=eff_duration)
            self._animation.setEasingCurve(QEasingCurve.Type.OutQuart)

        SI.__init__ = mac_si_init
    except Exception as error:
        logger.debug(f'Skipped kit.motion curve patch: {error}')

    try:
        ok_switch = importlib.import_module('ok.ui.qt.kit.switch')
        SW = ok_switch.Switch
        orig_sw_init = SW.__init__

        def mac_sw_init(self, checked: bool = False, parent=None):
            orig_sw_init(self, checked=checked, parent=parent)
            self._animation.setDuration(170)
            self._animation.setEasingCurve(QEasingCurve.Type.OutQuart)

        SW.__init__ = mac_sw_init
    except Exception as error:
        logger.debug(f'Skipped kit.switch motion patch: {error}')

    try:
        ok_popover = importlib.import_module('ok.ui.qt.kit.popover')
        POP = ok_popover.Popover
        orig_pop_popup = POP.popup
        orig_pop_close = POP.close_popover

        def mac_pop_popup(self, anchor, above: bool = True, gap: int = 8):
            orig_pop_popup(self, anchor, above=above, gap=gap)
            if _should_animate(self) and self.graphicsEffect() is None:
                dy = 8 if above else -8
                _run_glide_fade(self, dy=dy, duration=160)

        def mac_pop_close(self):
            anim = getattr(self, '_macos_reveal_anim', None)
            if anim is not None:
                anim.stop()
                target = getattr(self, '_macos_reveal_target', None)
                if target is not None and shiboken6.isValid(self):
                    self.move(target[0], target[1])
            _clear_opacity_effect(self)
            orig_pop_close(self)

        POP.popup = mac_pop_popup
        POP.close_popover = mac_pop_close
    except Exception as error:
        logger.debug(f'Skipped kit.popover motion patch: {error}')

    try:
        ok_feedback = importlib.import_module('ok.ui.qt.kit.feedback')
        TH = ok_feedback._ToastHost
        orig_th_add = TH.add

        def mac_th_add(self, toast, duration: int):
            orig_th_add(self, toast, duration)
            if _should_animate(toast) and toast.graphicsEffect() is None:
                _run_glide_fade(toast, dy=-10, duration=180)

        TH.add = mac_th_add
    except Exception as error:
        logger.debug(f'Skipped kit.feedback toast motion patch: {error}')

    try:
        ok_dialogs = importlib.import_module('ok.ui.qt.kit.dialogs')
        DLG = ok_dialogs.Dialog
        orig_dlg_open = DLG.open
        orig_dlg_finish = DLG._finish

        def mac_dlg_open(self):
            orig_dlg_open(self)
            panel = getattr(self, 'panel', None)
            if _should_animate(self) and panel is not None and panel.graphicsEffect() is None:
                _run_glide_fade(panel, dy=8, duration=170)

        def mac_dlg_finish(self, result: bool, choice: str = None):
            panel = getattr(self, 'panel', None)
            if panel is not None:
                anim = getattr(panel, '_macos_reveal_anim', None)
                if anim is not None:
                    anim.stop()
                    target = getattr(panel, '_macos_reveal_target', None)
                    if target is not None and shiboken6.isValid(panel):
                        panel.move(target[0], target[1])
                _clear_opacity_effect(panel)
            orig_dlg_finish(self, result, choice)

        DLG.open = mac_dlg_open
        DLG._finish = mac_dlg_finish
    except Exception as error:
        logger.debug(f'Skipped kit.dialogs motion patch: {error}')


def _patch_compact_help_ui():
    """Replace inline explanation text with compact circular '?' help buttons and HIG form layout."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout

    try:
        ok_cards = importlib.import_module('ok.ui.qt.kit.cards')
        ok_cards.CONTROL_COLUMN = MACOS_CONTROL_COLUMN
        ok_cards.SUB_ROW_INDENT = MACOS_SUB_ROW_INDENT
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        SR = ok_cards.SettingRow
        orig_sr_init = SR.__init__
        orig_sr_set_indent = SR.set_indent
        orig_sr_set_control = SR.set_control

        def _sr_sync_help(self) -> None:
            btn = getattr(self, 'help_button', None)
            desc_lbl = getattr(self, 'description_label', None)
            if desc_lbl is not None:
                desc_lbl.hide()
            if btn is None:
                return
            text = desc_lbl.text().strip() if desc_lbl is not None else ''
            btn.setToolTip(text)
            btn.setVisible(bool(text))

        def _sr_apply_stacked(self, control) -> None:
            if getattr(self, '_macos_stacked', False) or control is None:
                return
            self._macos_stacked = True
            self._control_box.removeWidget(control)
            # Clear stretch item inside _control_box so nothing pushes width out
            while self._control_box.count():
                self._control_box.takeAt(0)
            self._row_layout.setDirection(QHBoxLayout.Direction.TopToBottom)
            self._row_layout.setSpacing(MACOS_ITEM_SPACING)
            control.setMinimumWidth(0)
            control.setMaximumWidth(16777215)
            control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self._control_box.addWidget(control, 1)
            self._row_layout.setStretch(0, 0)
            self._row_layout.setStretch(1, 0)

        def mac_sr_init(self, title: str, description: str = None, control=None,
                        control_width: int = MACOS_CONTROL_COLUMN, indent: bool = False, parent=None):
            eff_ctrl_w = control_width
            if control is not None and type(control).__name__ == 'TabStrip':
                eff_ctrl_w = min(int(control_width), MACOS_TAB_CONTROL_MAX_WIDTH)
            self._macos_indent = bool(indent)
            self._macos_stacked = False
            orig_sr_init(
                self, title, description=description, control=control,
                control_width=eff_ctrl_w, indent=indent, parent=parent,
            )
            self.description_label.hide()
            self.help_button = _create_help_button(self, lambda: self.description_label.text())
            self._row_layout.setSpacing(MACOS_ROW_PADDING_H)
            text_item = self._row_layout.itemAt(0)
            text_lay = text_item.layout() if text_item is not None else None
            if text_lay is not None:
                self.title_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
                text_lay.removeWidget(self.title_label)
                title_row = QHBoxLayout()
                title_row.setContentsMargins(0, 0, 0, 0)
                title_row.setSpacing(6)
                title_row.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
                title_row.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
                title_row.addStretch(1)
                text_lay.insertLayout(0, title_row)
            if self.control is not None and bool(self.control.property('macStackedControl')):
                _sr_apply_stacked(self, self.control)
            self._sync_help_button()

        def mac_sr_set_control(self, control) -> None:
            if control is not None and type(control).__name__ == 'TabStrip':
                self._control_width = min(int(self._control_width), MACOS_TAB_CONTROL_MAX_WIDTH)
            orig_sr_set_control(self, control)
            if control is not None and bool(control.property('macStackedControl')):
                _sr_apply_stacked(self, control)
            elif getattr(self, '_macos_stacked', False) and control is not None:
                self._macos_stacked = False
                self._row_layout.setDirection(QHBoxLayout.Direction.LeftToRight)
                self._row_layout.setSpacing(MACOS_ROW_PADDING_H)
                self._control_box.insertStretch(0, 1)
                self._row_layout.setStretch(0, 1)
                self._row_layout.setStretch(1, 0)

        def mac_sr_set_indent(self, indent: bool) -> None:
            self._macos_indent = bool(indent)
            ok_theme.set_style_property(self, 'indent', bool(indent))
            orig_sr_set_indent(self, indent)
            self._row_layout.setContentsMargins(
                MACOS_ROW_PADDING_H + (MACOS_SUB_ROW_INDENT if indent else 0),
                MACOS_ROW_PADDING_V,
                MACOS_ROW_PADDING_H,
                MACOS_ROW_PADDING_V,
            )

        SR._sync_help_button = _sr_sync_help
        SR.__init__ = mac_sr_init
        SR.set_control = mac_sr_set_control
        SR.set_indent = mac_sr_set_indent
    except Exception as error:
        logger.debug(f'Skipped SettingRow compact help patch: {error}')

    try:
        ok_tasks_page = importlib.import_module('ok.ui.qt.tasks.tasks_page')
        ok_tasks_page.ROW_HEIGHT = 44
        ok_tasks_page.LIST_WIDTH = MACOS_TASKS_LIST_MAX_WIDTH

        TR = ok_tasks_page.TaskRow
        orig_tr_init = TR.__init__
        orig_tr_elide = TR._elide_description

        def mac_tr_init(self, task, is_trigger: bool, parent=None):
            orig_tr_init(self, task, is_trigger, parent=parent)
            self.setFixedHeight(44)
            self.tile.setFixedSize(30, 30)
            self.description_label.hide()
            self.help_button = _create_help_button(self, lambda: self._description)
            lay = self.layout()
            if lay is not None:
                lay.setContentsMargins(MACOS_GRID_UNIT, 0, MACOS_GRID_UNIT, 0)
                lay.setSpacing(MACOS_ITEM_SPACING)
                idx = lay.indexOf(self.status_pill)
                if idx >= 0:
                    lay.insertWidget(idx, self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
                else:
                    lay.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)

        def mac_tr_elide(self):
            orig_tr_elide(self)
            self.description_label.hide()
            btn = getattr(self, 'help_button', None)
            if btn is not None:
                btn.setToolTip(self._description)
                btn.setVisible(bool(self._description))

        TR.__init__ = mac_tr_init
        TR._elide_description = mac_tr_elide

        TD = ok_tasks_page.TaskDetail
        orig_td_init = TD.__init__
        orig_td_set_has = TD._set_has_task
        orig_td_show = TD.show_task

        def mac_td_init(self, parent=None):
            orig_td_init(self, parent=parent)
            self.description_label.hide()
            self.help_button = _create_help_button(self, lambda: self.description_label.text())
            card_lay = self.card.layout()
            if card_lay is not None:
                card_lay.setContentsMargins(20, 16, 20, 16)
                card_lay.setSpacing(12)
                header_item = card_lay.itemAt(0)
                header_lay = header_item.layout() if header_item is not None else None
                text_item = header_lay.itemAt(0) if header_lay is not None else None
                text_lay = text_item.layout() if text_item is not None else None
                if text_lay is not None:
                    text_lay.removeWidget(self.title_label)
                    title_row = QHBoxLayout()
                    title_row.setContentsMargins(0, 0, 0, 0)
                    title_row.setSpacing(6)
                    title_row.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
                    title_row.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
                    title_row.addStretch(1)
                    text_lay.insertLayout(0, title_row)
            self.help_button.hide()

        def mac_td_set_has(self, has_task: bool):
            orig_td_set_has(self, has_task)
            self.description_label.hide()
            if not has_task and hasattr(self, 'help_button'):
                self.help_button.hide()

        def mac_td_show(self, task, is_trigger: bool):
            orig_td_show(self, task, is_trigger)
            self.description_label.hide()
            btn = getattr(self, 'help_button', None)
            if btn is not None:
                desc = self.description_label.text().strip()
                btn.setToolTip(desc)
                btn.setVisible(bool(task is not None and desc))

        TD.__init__ = mac_td_init
        TD._set_has_task = mac_td_set_has
        TD.show_task = mac_td_show
    except Exception as error:
        logger.debug(f'Skipped TaskRow/TaskDetail compact help patch: {error}')

    try:
        ok_cs = importlib.import_module('ok.ui.qt.settings.config_section')
        CS = ok_cs.ConfigSection
        orig_cs_init = CS.__init__

        def mac_cs_init(self, config, option, title_role: str = 'subtitle', parent=None,
                        group=None, keys=None, show_description=True):
            orig_cs_init(
                self, config, option, title_role=title_role, parent=parent,
                group=group, keys=keys, show_description=show_description,
            )
            self.description_label.hide()
            desc = self.description_label.text().strip() if show_description else ''
            self.help_button = _create_help_button(self, lambda d=desc: d)
            lay = self.layout()
            if lay is not None:
                lay.setSpacing(10)
            header_item = lay.itemAt(0) if lay is not None else None
            header_lay = header_item.layout() if header_item is not None else None
            if header_lay is not None:
                header_lay.removeWidget(self.title_label)
                title_row = QHBoxLayout()
                title_row.setContentsMargins(0, 0, 0, 0)
                title_row.setSpacing(6)
                title_row.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
                title_row.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
                title_row.addStretch(1)
                header_lay.insertLayout(0, title_row, 1)

        CS.__init__ = mac_cs_init
    except Exception as error:
        logger.debug(f'Skipped ConfigSection compact help patch: {error}')


_MACOS_FLOATING_VISIBLE_BEFORE_REBUILD = False


def bootstrap_runtime_without_showing_main_window(main_window) -> bool:
    """Run ``MainWindow.showEvent``'s one-time runtime bootstrap while keeping ``MainWindow`` hidden."""
    if main_window is None or getattr(main_window, 'shown', False):
        return False
    from PySide6.QtCore import QTimer
    from ok import og

    main_window.shown = True
    runtime = getattr(og, 'ok', None)
    if runtime is not None and callable(getattr(runtime, 'start_runtime', None)):
        runtime.start_runtime()

    basic_cfg = getattr(main_window, 'basic_global_config', None) or {}
    if basic_cfg.get('Kill Launcher After Start'):
        try:
            from ok.util.process import request_pyappify_shutdown
            request_pyappify_shutdown()
        except Exception:
            pass

    check_args = getattr(main_window, '_check_okscript_args', None)
    if callable(check_args):
        check_args()

    post_startup = getattr(main_window, '_post_show_startup', None)
    if callable(post_startup):
        try:
            import ok.ui.qt.MainWindow as ok_mw
            delay_ms = int(getattr(ok_mw, 'POST_SHOW_STARTUP_DELAY_MS', 500))
        except Exception:
            delay_ms = 500
        QTimer.singleShot(delay_ms, post_startup)
    return True


_MACOS_QUIT_EVENT_FILTER = None
_MACOS_ACTIVE_MAIN_WINDOW = None


def _is_qt_valid(obj) -> bool:
    if obj is None:
        return False
    try:
        import shiboken6
        return bool(shiboken6.isValid(obj))
    except TypeError:
        return True
    except Exception:
        return True


def _is_object_dict_flag_set(obj, key: str) -> bool:
    try:
        return bool(obj.__dict__.get(key) is True)
    except Exception:
        return False


def _set_object_dict_flag(obj, key: str, value: bool = True) -> None:
    try:
        obj.__dict__[key] = value
    except Exception:
        pass


def request_macos_full_quit(main_window=None, *, app_obj=None, close_main_window: bool = False) -> None:
    """Idempotently trigger full shutdown of OK-WW windows, dialogs, floating panel, hotkeys, and executor."""
    mw = main_window
    if mw is None:
        mw = _MACOS_ACTIVE_MAIN_WINDOW
    if mw is None and app_obj is not None:
        mw = getattr(app_obj, 'main_window', None)
    if mw is not None and not _is_qt_valid(mw):
        mw = None

    try:
        from ok import og
    except Exception:
        og = None

    ok_app = app_obj
    if ok_app is None and mw is not None:
        ok_app = getattr(mw, 'app', None)
    if ok_app is None and og is not None:
        ok_app = getattr(og, 'app', None)

    if not os.environ.get('PYTEST_CURRENT_TEST') and os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
        try:
            from ok.util.process import start_exit_watchdog
            start_exit_watchdog()
        except Exception:
            pass

    for ev in (
        getattr(ok_app, 'exit_event', None) if ok_app is not None else None,
        getattr(mw, 'exit_event', None) if mw is not None else None,
        getattr(og, 'exit_event', None) if og is not None else None,
    ):
        if ev is not None and callable(getattr(ev, 'set', None)):
            try:
                ev.set()
            except Exception:
                pass

    already_torn_down = mw is not None and _is_object_dict_flag_set(mw, '_macos_full_quit_done')
    if not already_torn_down:
        if mw is not None:
            _set_object_dict_flag(mw, '_macos_full_quit_done', True)

        seen_executors = set()
        for executor in (
            getattr(mw, 'executor', None) if mw is not None else None,
            getattr(og, 'executor', None) if og is not None else None,
        ):
            if executor is None or id(executor) in seen_executors:
                continue
            seen_executors.add(id(executor))
            req_destroy = getattr(executor, 'request_destroy', None)
            if callable(req_destroy):
                try:
                    req_destroy()
                except Exception:
                    pass

        if mw is not None:
            hud_ctrl = getattr(mw, '_macos_floating_controller', None)
            if hud_ctrl is not None and callable(getattr(hud_ctrl, 'dispose', None)):
                try:
                    hud_ctrl.dispose()
                except Exception:
                    pass

            tray_ctrl = getattr(mw, '_macos_tray_controller', None)
            if tray_ctrl is not None and callable(getattr(tray_ctrl, 'dispose', None)):
                try:
                    tray_ctrl.dispose()
                except Exception:
                    pass

            for dlg_attr in ('_macos_permissions_dialog', '_macos_update_dialog'):
                dlg = getattr(mw, dlg_attr, None)
                if dlg is not None and _is_qt_valid(dlg):
                    try:
                        if callable(getattr(dlg, 'close', None)):
                            dlg.close()
                    except Exception:
                        pass
                    try:
                        if callable(getattr(dlg, 'hide', None)):
                            dlg.hide()
                    except Exception:
                        pass

            tray = getattr(mw, 'tray', None)
            if tray is not None and callable(getattr(tray, 'hide', None)):
                try:
                    tray.hide()
                except Exception:
                    pass

        if ok_app is not None and callable(getattr(ok_app, '_close_device_manager', None)):
            try:
                ok_app._close_device_manager()
            except Exception:
                pass

    if close_main_window and mw is not None and _is_qt_valid(mw):
        try:
            is_vis = mw.isVisible() if callable(getattr(mw, 'isVisible', None)) else True
            if is_vis and callable(getattr(mw, 'close', None)):
                mw.close()
        except Exception:
            pass


def handle_macos_application_activate(main_window) -> bool:
    """Reopen the Full Window when clicking the OK-WW Dock icon while hidden or minimized."""
    if main_window is None or not _is_qt_valid(main_window):
        return False
    if _is_object_dict_flag_set(main_window, '_macos_full_quit_done'):
        return False
    if getattr(main_window, 'shown', True) is False:
        return False
    for dlg_attr in ('_macos_permissions_dialog', '_macos_update_dialog'):
        dlg = getattr(main_window, dlg_attr, None)
        if dlg is not None and _is_qt_valid(dlg):
            try:
                if callable(getattr(dlg, 'isVisible', None)) and dlg.isVisible() is True:
                    return False
            except Exception:
                pass
    try:
        is_hidden = callable(getattr(main_window, 'isVisible', None)) and main_window.isVisible() is False
        is_min = callable(getattr(main_window, 'isMinimized', None)) and main_window.isMinimized() is True
    except Exception:
        return False
    if is_hidden or is_min:
        hud_ctrl = getattr(main_window, '_macos_floating_controller', None)
        if hud_ctrl is not None and callable(getattr(hud_ctrl, 'open_full_window', None)):
            hud_ctrl.open_full_window()
            return True
        if is_min and callable(getattr(main_window, 'showNormal', None)):
            main_window.showNormal()
        if callable(getattr(main_window, 'show', None)):
            main_window.show()
        bring = getattr(main_window, 'bring_to_front', None)
        if callable(bring):
            bring()
        else:
            if callable(getattr(main_window, 'raise_', None)):
                main_window.raise_()
            if callable(getattr(main_window, 'activateWindow', None)):
                main_window.activateWindow()
        return True
    return False


def install_macos_quit_event_filter(main_window=None):
    """Install a QApplication filter for Dock/Cmd+Q quit events and Dock icon reopen clicks."""
    global _MACOS_QUIT_EVENT_FILTER, _MACOS_ACTIVE_MAIN_WINDOW
    if main_window is not None:
        _MACOS_ACTIVE_MAIN_WINDOW = main_window

    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    qapp = QApplication.instance()
    if qapp is None:
        return None
    if callable(getattr(qapp, 'setQuitOnLastWindowClosed', None)):
        try:
            qapp.setQuitOnLastWindowClosed(False)
        except Exception:
            pass
    if _MACOS_QUIT_EVENT_FILTER is not None and _is_qt_valid(_MACOS_QUIT_EVENT_FILTER):
        return _MACOS_QUIT_EVENT_FILTER

    class _MacOSQuitEventFilter(QObject):
        def eventFilter(self, _obj, event):
            if event is not None:
                ev_type = event.type()
                if ev_type == QEvent.Type.Quit:
                    request_macos_full_quit(close_main_window=False)
                elif ev_type == QEvent.Type.ApplicationActivate:
                    handle_macos_application_activate(_MACOS_ACTIVE_MAIN_WINDOW)
            return False

    flt = _MacOSQuitEventFilter(qapp)
    qapp.installEventFilter(flt)
    if hasattr(qapp, 'aboutToQuit'):
        qapp.aboutToQuit.connect(lambda: request_macos_full_quit(close_main_window=False))
    _MACOS_QUIT_EVENT_FILTER = flt
    return flt


def handle_macos_main_window_close(main_window, event, orig_close) -> None:
    """Hide Full Window back to Accessory mode on close unless OK-WW is quitting."""
    app = getattr(main_window, 'app', None)
    app_exit_event = getattr(app, 'exit_event', None) if app is not None else None
    mw_exit_event = getattr(main_window, 'exit_event', None)
    is_exiting = bool(
        (app_exit_event is not None and app_exit_event.is_set() is True)
        or (mw_exit_event is not None and mw_exit_event.is_set() is True)
    )
    hud_ctrl = getattr(main_window, '_macos_floating_controller', None)
    if is_exiting:
        request_macos_full_quit(main_window, close_main_window=False)
        orig_close(main_window, event)
        return
    if hud_ctrl is not None:
        event.ignore()
        main_window.hide()
        if callable(getattr(hud_ctrl, 'on_full_window_hidden', None)):
            hud_ctrl.on_full_window_hidden()
        return
    orig_close(main_window, event)


def _activate_macos_full_window(main_window) -> None:
    """Switch macOS activation policy to regular, activate the app, and hide any visible floating panel."""
    if main_window is None:
        return
    hud_ctrl = getattr(main_window, '_macos_floating_controller', None)
    if hud_ctrl is not None:
        panel = getattr(hud_ctrl, 'panel', None)
        try:
            if panel is not None and panel.isVisible():
                panel.hide_floating()
        except Exception:
            pass
    try:
        from src.macos_support.floating_panel import set_macos_activation_policy
        set_macos_activation_policy(accessory=False)
    except Exception:
        pass
    try:
        import AppKit
        ns_app = AppKit.NSApplication.sharedApplication()
        if ns_app is not None and hasattr(ns_app, 'activateIgnoringOtherApps_'):
            ns_app.activateIgnoringOtherApps_(True)
    except Exception:
        pass


def _patch_floating_hud_lifecycle():
    global _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD
    try:
        import ok as ok_pkg
        ok_mw = importlib.import_module('ok.ui.qt.MainWindow')

        MW = ok_mw.MainWindow
        orig_mw_close = MW.closeEvent
        orig_mw_show_event = getattr(MW, 'showEvent', None)
        orig_mw_dispose = getattr(MW, 'dispose', None)
        orig_mw_bring_to_front = getattr(MW, 'bring_to_front', None)

        def mac_mw_close_event(self, event):
            handle_macos_main_window_close(self, event, orig_mw_close)

        MW.closeEvent = mac_mw_close_event

        if orig_mw_show_event is not None:
            def mac_mw_show_event(self, event):
                hud_ctrl = getattr(self, '_macos_floating_controller', None)
                if hud_ctrl is not None:
                    panel = getattr(hud_ctrl, 'panel', None)
                    try:
                        if panel is not None and panel.isVisible():
                            panel.hide_floating()
                    except Exception:
                        pass
                    try:
                        from src.macos_support.floating_panel import set_macos_activation_policy
                        set_macos_activation_policy(accessory=False)
                    except Exception:
                        pass
                return orig_mw_show_event(self, event)

            MW.showEvent = mac_mw_show_event

        if orig_mw_bring_to_front is not None:
            def mac_mw_bring_to_front(self):
                _activate_macos_full_window(self)
                return orig_mw_bring_to_front(self)

            MW.bring_to_front = mac_mw_bring_to_front

        if orig_mw_dispose is not None:
            def mac_mw_dispose(self):
                global _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD
                hud_ctrl = getattr(self, '_macos_floating_controller', None)
                if hud_ctrl is not None:
                    panel = getattr(hud_ctrl, 'panel', None)
                    _MACOS_FLOATING_VISIBLE_BEFORE_REBUILD = bool(panel is not None and panel.isVisible())
                    if callable(getattr(hud_ctrl, 'dispose', None)):
                        hud_ctrl.dispose()
                return orig_mw_dispose(self)

            MW.dispose = mac_mw_dispose

        app_cls = getattr(ok_pkg, 'App', None)
        if app_cls is not None and hasattr(app_cls, 'do_show_main'):
            orig_do_show_main = app_cls.do_show_main

            def mac_do_show_main(self):
                try:
                    from src.macos_support.floating_panel import set_macos_activation_policy
                    set_macos_activation_policy(accessory=False)
                except Exception:
                    pass
                result = orig_do_show_main(self)
                mw = getattr(self, 'main_window', None)
                if mw is not None:
                    _activate_macos_full_window(mw)
                    try:
                        mw.raise_()
                        mw.activateWindow()
                    except Exception:
                        pass
                return result

            app_cls.do_show_main = mac_do_show_main

        if app_cls is not None and hasattr(app_cls, 'quit'):
            orig_app_quit = app_cls.quit

            def mac_app_quit(self):
                request_macos_full_quit(getattr(self, 'main_window', None), app_obj=self, close_main_window=True)
                return orig_app_quit(self)

            app_cls.quit = mac_app_quit
    except Exception as error:
        logger.debug(f'Skipped floating HUD lifecycle patch: {error}')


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
    _patch_compact_help_ui()
    _patch_navigation_and_main_window()
    _patch_floating_hud_lifecycle()
    _patch_apple_motion()
    _patch_main_window_notifications()
    _patch_connection_popover()
    _patch_settings_page_labels()
    _patch_minimal_page_headers()
    logger.info('Installed macOS Qt UI patches (Apple HIG, Tahoe Liquid Glass, Floating HUD, FlowLayout anti-overlap)')
