"""macOS Qt UI fixes: Fusion style, native fonts, FlowLayout anti-overlap, sidebar spacing, and Windows UI hiding."""

import os
import sys

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False

MACOS_FONT_FAMILY = '"PingFang TC", "PingFang SC", "-apple-system", "SF Pro Text", "Helvetica Neue", sans-serif'
MACOS_MONO_FONT_FAMILY = '"Menlo", "Monaco", monospace'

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


def _apply_macos_fonts():
    import ok.ui.qt.kit.theme as ok_theme
    import ok.ui.qt.kit.qss as ok_qss

    ok_theme.FONT_FAMILY = MACOS_FONT_FAMILY
    ok_theme.MONO_FONT_FAMILY = MACOS_MONO_FONT_FAMILY
    ok_qss.FONT_FAMILY = MACOS_FONT_FAMILY
    ok_qss.MONO_FONT_FAMILY = MACOS_MONO_FONT_FAMILY


def _patch_app_style_and_fonts():
    from PySide6.QtWidgets import QApplication
    import ok.ui.qt.util.app as ok_app

    _apply_macos_fonts()

    # In tests where a QApplication already exists, apply Fusion immediately.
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
    import ok.ui.qt.MainWindow as ok_mw
    from ok.ui.qt.kit import KitWindow
    from src.macos_support import ensure_cocoa_hotkey_monitor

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
        ensure_cocoa_hotkey_monitor()
        from src.macos_support.tray_menu import install_macos_tray_menu
        self._macos_tray_controller = install_macos_tray_menu(self)

        def _prompt_permissions():
            if shiboken6.isValid(self):
                from src.macos_support.permissions_ui import maybe_prompt_first_launch_permissions
                maybe_prompt_first_launch_permissions(self)

        QTimer.singleShot(400, _prompt_permissions)

    def mac_native_event(self, event_type, message):
        return KitWindow.nativeEvent(self, event_type, message)

    def mac_system_accent(self, color_type_name='Accent'):
        return None

    MW.__init__ = mac_mw_init
    MW.nativeEvent = mac_native_event
    MW._system_accent = mac_system_accent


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


def install_macos_qt_ui_patches():
    """Install all macOS Qt style, font, layout, sidebar, popover, and config-hiding patches."""
    global _INSTALLED
    if sys.platform != 'darwin' or _INSTALLED:
        return
    _INSTALLED = True

    _patch_global_config_options()
    _patch_app_style_and_fonts()
    _patch_flow_layout_and_editors()
    _patch_navigation_and_main_window()
    _patch_main_window_notifications()
    _patch_connection_popover()
    logger.info('Installed macOS Qt UI patches (Fusion style, PingFang fonts, FlowLayout anti-overlap)')
