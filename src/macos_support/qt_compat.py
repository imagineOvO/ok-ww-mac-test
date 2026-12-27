"""Minimal macOS Qt compatibility patches for the standard upstream ok-script UI."""

import importlib
import sys

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False

MACOS_FONT_FAMILY = '".AppleSystemUIFont", "PingFang TC", "PingFang SC", "Helvetica Neue", sans-serif'
MACOS_MONO_FONT_FAMILY = '"SF Mono", "Menlo", "Monaco", monospace'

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
    ok_qss = importlib.import_module('ok.ui.qt.kit.qss')
    ok_qss.FONT_FAMILY = MACOS_FONT_FAMILY
    ok_qss.MONO_FONT_FAMILY = MACOS_MONO_FONT_FAMILY


def _patch_app_style_and_fonts():
    from PySide6.QtWidgets import QApplication
    ok_app = importlib.import_module('ok.ui.qt.util.app')

    _apply_macos_fonts()

    # Keep Fusion as Qt's base style so QSS radii/padding render cleanly without QMacStyle clipping.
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


def _patch_main_window():
    ok_mw = importlib.import_module('ok.ui.qt.MainWindow')
    from ok.ui.qt.kit import KitWindow
    from src.macos_support import ensure_cocoa_hotkey_monitor

    MW = ok_mw.MainWindow
    orig_mw_init = MW.__init__

    def mac_mw_init(self, *args, **kwargs):
        orig_mw_init(self, *args, **kwargs)
        ensure_cocoa_hotkey_monitor()

    def mac_native_event(self, event_type, message):
        return KitWindow.nativeEvent(self, event_type, message)

    def mac_system_accent(self, color_type_name='Accent'):
        return None

    MW.__init__ = mac_mw_init
    MW.nativeEvent = mac_native_event
    MW._system_accent = mac_system_accent


def _patch_connection_popover():
    ok_conn = importlib.import_module('ok.ui.qt.shell.connection')

    orig_device_label = ok_conn.device_label
    orig_interaction_options = ok_conn.interaction_options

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

    ok_conn.device_label = mac_device_label
    ok_conn.interaction_options = mac_interaction_options


def _patch_global_config_options():
    ok_gc = importlib.import_module('ok.util.GlobalConfig')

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
        return option

    ok_gc.register_basic_options = mac_register_basic_options
    ok_gc.create_notification_options = mac_create_notification_options


def install_macos_qt_compat():
    """Install minimal macOS Qt compatibility patches without altering upstream UI layout."""
    global _INSTALLED
    if sys.platform != 'darwin' or _INSTALLED:
        return
    _INSTALLED = True

    _patch_global_config_options()
    _patch_app_style_and_fonts()
    _patch_main_window()
    _patch_connection_popover()
    logger.info('Installed minimal macOS Qt compatibility patches')
