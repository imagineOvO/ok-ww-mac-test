"""macOS runtime adapter wiring native windowing, capture, and input into ok-script."""

import ctypes
import ctypes.wintypes
import os
import queue
import shlex
import subprocess
import sys
import threading

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False

# Windows VK codes used by ok-script RunBar (F9-F12) and DiagnosisPage (D, S) -> macOS keyCodes
_VK_TO_MAC_KEYCODE = {
    0x44: 0x02,  # D
    0x53: 0x01,  # S
    0x78: 0x65,  # F9
    0x79: 0x6D,  # F10
    0x7A: 0x67,  # F11
    0x7B: 0x6F,  # F12
}
_WM_HOTKEY = 0x0312
_HOTKEY_LOCK = threading.Lock()
_REGISTERED_HOTKEYS = {}  # hotkey_id -> (win_modifiers, mac_keycode)
_HOTKEY_QUEUE = queue.Queue()
_COCOA_MONITORS = []


def _mac_flags_match(win_modifiers: int, ns_flags: int) -> bool:
    import AppKit
    want_alt = bool(win_modifiers & 0x0001)
    want_ctrl = bool(win_modifiers & 0x0002)
    want_shift = bool(win_modifiers & 0x0004)
    has_alt = bool(ns_flags & AppKit.NSEventModifierFlagOption)
    has_ctrl = bool(ns_flags & AppKit.NSEventModifierFlagControl)
    has_shift = bool(ns_flags & AppKit.NSEventModifierFlagShift)
    return want_alt == has_alt and want_ctrl == has_ctrl and want_shift == has_shift


def _handle_cocoa_keydown(event):
    try:
        keycode = int(event.keyCode())
        flags = int(event.modifierFlags())
    except Exception:
        return
    with _HOTKEY_LOCK:
        items = list(_REGISTERED_HOTKEYS.items())
    for hotkey_id, (win_mods, target_kc) in items:
        if keycode == target_kc and _mac_flags_match(win_mods, flags):
            _HOTKEY_QUEUE.put(int(hotkey_id))


def ensure_cocoa_hotkey_monitor():
    """Install Cocoa global+local keydown monitors once on the main thread."""
    if _COCOA_MONITORS or threading.current_thread() is not threading.main_thread():
        return
    try:
        import AppKit
        if AppKit.NSApplication.sharedApplication() is None:
            return
        mask = AppKit.NSEventMaskKeyDown
        global_mon = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            mask, _handle_cocoa_keydown
        )
        local_mon = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            mask, lambda ev: (_handle_cocoa_keydown(ev), ev)[1]
        )
        if global_mon is not None:
            _COCOA_MONITORS.append(global_mon)
        if local_mon is not None:
            _COCOA_MONITORS.append(local_mon)
    except Exception as error:
        logger.debug(f'Could not install macOS global hotkey monitor: {error}')


class _MacUser32Shim:
    @staticmethod
    def RegisterHotKey(_hwnd, hotkey_id, fs_modifiers, vk):
        mac_kc = _VK_TO_MAC_KEYCODE.get(int(vk))
        if mac_kc is None:
            return 0
        with _HOTKEY_LOCK:
            _REGISTERED_HOTKEYS[int(hotkey_id)] = (int(fs_modifiers), mac_kc)
        return 1

    @staticmethod
    def UnregisterHotKey(_hwnd, hotkey_id):
        with _HOTKEY_LOCK:
            _REGISTERED_HOTKEYS.pop(int(hotkey_id), None)
        return 1

    @staticmethod
    def PeekMessageW(msg_ptr, _hwnd, _msg_min, _msg_max, remove_msg):
        try:
            hotkey_id = _HOTKEY_QUEUE.get_nowait() if remove_msg else None
        except queue.Empty:
            return 0
        if hotkey_id is None:
            return 0
        try:
            msg = ctypes.cast(msg_ptr, ctypes.POINTER(ctypes.wintypes.MSG)).contents
            msg.message = _WM_HOTKEY
            msg.wParam = hotkey_id
            return 1
        except Exception:
            return 0

    @staticmethod
    def GetSystemMetrics(_index):
        return 4


class _MacWinDllShim:
    def __init__(self):
        self.user32 = _MacUser32Shim()

    def __getattr__(self, name):
        raise AttributeError(f"macOS ctypes.windll shim has no DLL {name!r}")


def _install_windll_shim():
    if not hasattr(ctypes, 'windll'):
        ctypes.windll = _MacWinDllShim()


def _resolve_mac_app_bundle(game_cmd: str):
    if not game_cmd:
        return None
    stripped = str(game_cmd).strip().strip('"')
    if stripped.endswith('.app') and os.path.isdir(stripped):
        return stripped
    if '.app/' in stripped:
        bundle = stripped.split('.app/', 1)[0] + '.app'
        if os.path.isdir(bundle):
            return bundle
    return None


def _patch_process_helpers():
    import ok.util.process as ok_process
    import ok.core.start_controller as ok_start_controller
    import ok.device.DeviceManager as ok_device_manager
    import ok.device.interaction_methods.pynput as ok_pynput

    orig_execute = ok_process.execute
    orig_kill_exe = ok_process.kill_exe

    def mac_is_admin():
        return True

    def mac_execute(game_cmd: str, arguments=None, start_method=ok_process.WINDOWS_START_METHOD_START):
        app_bundle = _resolve_mac_app_bundle(game_cmd)
        if app_bundle is not None:
            cmd = ['/usr/bin/open', '-a', app_bundle]
            args_text = (arguments or '').strip()
            if args_text:
                cmd.extend(['--args', *shlex.split(args_text)])
            logger.info(f'Launching macOS app bundle: {cmd}')
            try:
                subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except Exception as error:
                logger.error(f'macOS open -a failed for {app_bundle}: {error}')
                return False
        return orig_execute(game_cmd, arguments=arguments, start_method=start_method)

    def mac_kill_exe(relative_path=None, abs_path=None):
        if abs_path and str(abs_path).endswith('.app'):
            inner = os.path.realpath(os.path.join(abs_path, 'Contents', 'MacOS'))
            return orig_kill_exe(relative_path=inner, abs_path=None)
        return orig_kill_exe(relative_path=relative_path, abs_path=abs_path)

    ok_process.is_admin = mac_is_admin
    ok_start_controller.is_admin = mac_is_admin
    ok_pynput.is_admin = mac_is_admin

    ok_process.execute = mac_execute
    ok_start_controller.execute = mac_execute

    ok_process.kill_exe = mac_kill_exe
    ok_device_manager.kill_exe = mac_kill_exe


def _patch_window_and_capture():
    import ok.util.window as ok_window
    import ok.device.capture_methods as ok_capture_methods
    import ok.device.capture as ok_capture
    import ok.device.DeviceManager as ok_device_manager
    import ok.core.capture_labels as ok_capture_labels
    from src.macos_support import macos_window
    from src.macos_support.capture import update_macos_capture_method

    ok_window._native_backend = lambda: macos_window

    ok_capture_methods.HwndWindow = macos_window.MacHwndWindow
    ok_capture_methods.update_capture_method = update_macos_capture_method
    ok_capture.HwndWindow = macos_window.MacHwndWindow
    ok_capture.update_capture_method = update_macos_capture_method
    ok_device_manager.HwndWindow = macos_window.MacHwndWindow
    ok_device_manager.update_capture_method = update_macos_capture_method

    orig_label = ok_capture_labels.capture_method_label

    def mac_capture_method_label(method_name):
        extra = {
            'SCK': 'SCK - ScreenCaptureKit (Fast, Hides Cursor)',
            'CGWindow': 'CGWindow - Quartz Window Capture (Fallback)',
        }
        return extra.get(method_name, orig_label(method_name))

    ok_capture_labels.capture_method_label = mac_capture_method_label
    if 'ok.ui.qt.shell.connection' in sys.modules:
        sys.modules['ok.ui.qt.shell.connection'].capture_method_label = mac_capture_method_label


def _patch_device_manager():
    import ok.device.DeviceManager as ok_device_manager
    from ok.device.interaction_methods.pynput import PynputInteraction
    from src.macos_support.interaction import QuartzInteraction

    PynputInteraction.keep_on_top = True

    DM = ok_device_manager.DeviceManager
    orig_init = DM.__init__
    orig_set_interaction = DM.set_interaction
    orig_update_pc_device = DM.update_pc_device

    def mac_dm_init(self, app_config, exit_event=None, global_config=None):
        prev_flag = ok_device_manager.IS_WINDOWS
        ok_device_manager.IS_WINDOWS = True
        try:
            orig_init(self, app_config, exit_event=exit_event, global_config=global_config)
        finally:
            ok_device_manager.IS_WINDOWS = prev_flag
        if getattr(self, 'win_interaction_class', None) in ('Quartz', None):
            self.win_interaction_class = QuartzInteraction

    def mac_set_interaction(self, interaction):
        interaction_name = interaction.__name__ if isinstance(interaction, type) else interaction
        if interaction_name == 'Quartz':
            if self._active_interaction() != 'Quartz':
                self.config['interaction'] = 'Quartz'
                self.win_interaction_class = QuartzInteraction
                self.start()
            return
        return orig_set_interaction(self, interaction)

    def mac_update_pc_device(self):
        imei = orig_update_pc_device(self)
        if imei and imei in self.device_dict:
            self.device_dict[imei]['is_macos'] = True
        return imei

    DM.__init__ = mac_dm_init
    DM.set_interaction = mac_set_interaction
    DM.update_pc_device = mac_update_pc_device


def _patch_start_controller():
    import ok.core.start_controller as ok_sc
    from ok import og
    from src.macos_support.permissions import check_macos_permissions

    SC = ok_sc.StartController
    orig_check_device_error = SC.check_device_error
    orig_start_device = SC.start_device
    orig_launch_arguments = SC._launch_arguments

    def mac_check_device_error(self):
        device = og.device_manager.get_preferred_device() if getattr(og, 'device_manager', None) else None
        if device and device.get('device') == 'windows':
            if perm_err := check_macos_permissions(prompt=True, require_accessibility=True):
                return perm_err
        return orig_check_device_error(self)

    def mac_start_device(self, initial_refresh_done=False):
        device = og.device_manager.get_preferred_device() if getattr(og, 'device_manager', None) else None
        if device and device.get('device') == 'windows':
            if perm_err := check_macos_permissions(prompt=True, require_accessibility=True):
                ok_sc.communicate.starting_emulator.emit(True, perm_err, 0)
                return False
        return orig_start_device(self, initial_refresh_done=initial_refresh_done)

    def mac_launch_arguments(self, device):
        if device and device.get('device') == 'windows':
            launch_arguments = (self.config.get('windows') or {}).get('launch_arguments')
            if callable(launch_arguments):
                val = launch_arguments()
                return val or ''
            return launch_arguments or ''
        return orig_launch_arguments(self, device)

    SC.check_device_error = mac_check_device_error
    SC.start_device = mac_start_device
    SC._launch_arguments = mac_launch_arguments


def _patch_qt_main_window():
    import ok.ui.qt.MainWindow as ok_mw
    from ok.ui.qt.kit import KitWindow

    MW = ok_mw.MainWindow
    orig_init = MW.__init__

    def mac_mw_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        ensure_cocoa_hotkey_monitor()

    def mac_native_event(self, event_type, message):
        return KitWindow.nativeEvent(self, event_type, message)

    def mac_system_accent(self, color_type_name='Accent'):
        return None

    MW.__init__ = mac_mw_init
    MW.nativeEvent = mac_native_event
    MW._system_accent = mac_system_accent


def _patch_screenshot_fonts():
    import ok.core.screenshot as ok_screenshot

    os.environ.setdefault('WINDIR', '/System/Library')
    orig_find = ok_screenshot.find_first_existing_file

    def mac_find_font(filenames, directory):
        found = orig_find(filenames, directory)
        if found:
            return found
        mac_fonts = [
            'PingFang.ttc', 'STHeiti Medium.ttc', 'Hiragino Sans GB.ttc',
            'Arial Unicode.ttf', 'Arial.ttf', 'Helvetica.ttc',
        ]
        for folder in ('/System/Library/Fonts', '/System/Library/Fonts/Supplemental'):
            if os.path.isdir(folder):
                if hit := orig_find(mac_fonts, folder):
                    return hit
        return ''

    ok_screenshot.find_first_existing_file = mac_find_font


def _patch_windows_schedule():
    try:
        import ok.util.windows_schedule as ws
    except Exception as error:
        logger.debug(f'Skipped windows_schedule patch: {error}')
        return

    manager_cls = ws.WindowsScheduleManager
    manager_cls._init_com = lambda self: setattr(self, 'SCHEDULE_SERVICE', None)
    manager_cls._query_tasks_via_schtasks = lambda self: []
    manager_cls.query_all_tasks = lambda self, force_sync=False: self.cache.get_all()


def install_macos_support(config=None):
    """Wire macOS capture, window tracking, input, and Qt guards into ok-script."""
    global _INSTALLED
    if sys.platform != 'darwin' or _INSTALLED:
        return
    _INSTALLED = True

    _install_windll_shim()
    _patch_screenshot_fonts()
    _patch_windows_schedule()
    _patch_process_helpers()
    _patch_window_and_capture()
    _patch_device_manager()
    _patch_start_controller()
    _patch_qt_main_window()
    logger.info('Installed macOS support backend (SCK/CGWindow + QuartzInteraction)')
