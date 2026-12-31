"""macOS runtime adapter wiring native windowing, capture, input, and UI into ok-script."""

import ctypes
import ctypes.wintypes
import os
from pathlib import Path
import queue
import shlex
import subprocess
import sys
import threading
import time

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
_CUSTOM_SHORTCUTS = {}  # name -> (mac_keycode, frozenset[str], callback)
_CARBON_HOTKEYS = {}  # name -> (hotkey_id, hotkey_ref, callback)
_CARBON_ID_TO_NAME = {}  # hotkey_id -> name
_CARBON_NEXT_ID = 1
_CARBON_LIB = None
_CARBON_HANDLER_REF = None
_CARBON_HANDLER_PROC = None
_HOTKEY_QUEUE = queue.Queue()
_COCOA_MONITORS = []
_TASK_DONE_CONNECTED = False

# Carbon HIToolbox constants
_CARBON_SIGNATURE = 0x4F4B5757  # 'OKWW'
_K_EVENT_CLASS_KEYBOARD = 0x6B657962  # 'keyb'
_K_EVENT_HOT_KEY_PRESSED = 5
_K_EVENT_PARAM_DIRECT_OBJECT = 0x2D2D2D2D  # '----'
_TYPE_EVENT_HOT_KEY_ID = 0x686B6964  # 'hkid'
_CARBON_MOD_BITS = {
    'command': 1 << 8,   # cmdKey
    'shift': 1 << 9,     # shiftKey
    'option': 1 << 11,   # optionKey
    'control': 1 << 12,  # controlKey
}

_MACOS_EXE_NAMES = [
    'Client-Mac-Shipping',
    'WutheringWaves',
    'Wuthering Waves',
    '鳴潮',
    '鸣潮',
    '명조:워더링 웨이브',
]
_MACOS_16_10_RESIZE_SIZES = [(2560, 1600), (1920, 1200), (1280, 800)]
_MACOS_VCENTER_FEATURES = (
    'claim_stamina_sign',
    'gem_add_stamina',
    'gray_confirm_exit_button',
    'skip_quest_confirm',
    'skip_quest_confirm_new',
    'skip_dialog_confirm',
    'message_dialog',
    'login_close',
    'echo_enhance_confirm',
    'map_way_point_pop_up_box',
    'garden_confirm',
    'garden_continue_game',
    'garden_new_stage',
    'garden_unpause',
    'garden_get_gold',
    'garden_get_purple',
    'garden_get_skip',
    'garden_get_confirm_gray',
    'garden_not_interested_confirm',
    'garden_tip_close',
    'garden_shop_buy',
    'garden_shop_close',
    'a_garden_back',
    'a_garden_restart',
)
_MACOS_HCENTER_FEATURES = (
    'gem_add_stamina',
    'gray_confirm_exit_button',
    'skip_dialog_confirm',
    'echo_enhance_confirm',
    'garden_tip_close',
    'garden_shop_buy',
)


class _CarbonEventTypeSpec(ctypes.Structure):
    _fields_ = [
        ('eventClass', ctypes.c_uint32),
        ('eventKind', ctypes.c_uint32),
    ]


class _CarbonEventHotKeyID(ctypes.Structure):
    _fields_ = [
        ('signature', ctypes.c_uint32),
        ('id', ctypes.c_uint32),
    ]


def _ensure_carbon_handler():
    global _CARBON_LIB, _CARBON_HANDLER_REF, _CARBON_HANDLER_PROC
    if sys.platform != 'darwin':
        return None
    if _CARBON_LIB is not None and _CARBON_HANDLER_REF is not None:
        return _CARBON_LIB
    try:
        carbon = ctypes.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon')
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_CarbonEventTypeSpec),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.GetEventParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        carbon.GetEventParameter.restype = ctypes.c_int32
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _CarbonEventHotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        carbon.UnregisterEventHotKey.restype = ctypes.c_int32

        handler_type = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

        def _on_carbon_hotkey(_next_handler, event_ref, _user_data):
            hk_id = _CarbonEventHotKeyID()
            status = carbon.GetEventParameter(
                event_ref,
                _K_EVENT_PARAM_DIRECT_OBJECT,
                _TYPE_EVENT_HOT_KEY_ID,
                None,
                ctypes.sizeof(hk_id),
                None,
                ctypes.byref(hk_id),
            )
            if status != 0 or hk_id.signature != _CARBON_SIGNATURE:
                return -9874  # eventNotHandledErr
            with _HOTKEY_LOCK:
                name = _CARBON_ID_TO_NAME.get(int(hk_id.id))
                entry = _CARBON_HOTKEYS.get(name) if name is not None else None
            if entry is not None:
                cb = entry[2]
                try:
                    cb()
                except Exception as exc:
                    logger.debug(f'Carbon hotkey callback failed for {name}: {exc}')
                return 0
            return -9874

        _CARBON_HANDLER_PROC = handler_type(_on_carbon_hotkey)
        spec = _CarbonEventTypeSpec(_K_EVENT_CLASS_KEYBOARD, _K_EVENT_HOT_KEY_PRESSED)
        handler_ref = ctypes.c_void_p()
        target = carbon.GetApplicationEventTarget()
        if not target:
            return None
        status = carbon.InstallEventHandler(
            target,
            _CARBON_HANDLER_PROC,
            1,
            ctypes.byref(spec),
            None,
            ctypes.byref(handler_ref),
        )
        if status != 0:
            logger.debug(f'Carbon InstallEventHandler failed with OSStatus={status}')
            return None
        _CARBON_LIB = carbon
        _CARBON_HANDLER_REF = handler_ref
        return _CARBON_LIB
    except Exception as error:
        logger.debug(f'Carbon hotkey backend unavailable: {error}')
        return None


def _register_carbon_hotkey(name: str, keycode: int, modifiers, callback):
    global _CARBON_NEXT_ID
    carbon = _ensure_carbon_handler()
    if carbon is None:
        return None
    try:
        mod_mask = 0
        for mod in modifiers:
            mod_mask |= _CARBON_MOD_BITS.get(str(mod).lower(), 0)
        with _HOTKEY_LOCK:
            hotkey_id = _CARBON_NEXT_ID
            _CARBON_NEXT_ID += 1
        hk_id = _CarbonEventHotKeyID(_CARBON_SIGNATURE, hotkey_id)
        hk_ref = ctypes.c_void_p()
        target = carbon.GetApplicationEventTarget()
        status = carbon.RegisterEventHotKey(int(keycode), int(mod_mask), hk_id, target, 0, ctypes.byref(hk_ref))
        if status != 0 or not hk_ref.value:
            logger.debug(f'Carbon RegisterEventHotKey({name}) failed with OSStatus={status}')
            return None
        return (hotkey_id, hk_ref)
    except Exception as error:
        logger.debug(f'Carbon RegisterEventHotKey({name}) error: {error}')
        return None


def _unregister_carbon_hotkey(handle) -> None:
    if handle is None or _CARBON_LIB is None:
        return
    try:
        _hk_id, hk_ref = handle
        if hk_ref:
            _CARBON_LIB.UnregisterEventHotKey(hk_ref)
    except Exception as error:
        logger.debug(f'Carbon UnregisterEventHotKey error: {error}')


def _mac_flags_match(win_modifiers: int, ns_flags: int) -> bool:
    import AppKit
    want_alt = bool(win_modifiers & 0x0001)
    want_ctrl = bool(win_modifiers & 0x0002)
    want_shift = bool(win_modifiers & 0x0004)
    has_alt = bool(ns_flags & AppKit.NSEventModifierFlagOption)
    has_ctrl = bool(ns_flags & AppKit.NSEventModifierFlagControl)
    has_shift = bool(ns_flags & AppKit.NSEventModifierFlagShift)
    return want_alt == has_alt and want_ctrl == has_ctrl and want_shift == has_shift


def _mac_custom_flags_match(required_modifiers, ns_flags: int, *, flags_mask=None, mod_bits=None) -> bool:
    """Match all four macOS modifier keys strictly so combos like Cmd+Option+Space do not alias Option+Space."""
    if mod_bits is None or flags_mask is None:
        import AppKit
        mod_bits = {
            'option': int(AppKit.NSEventModifierFlagOption),
            'control': int(AppKit.NSEventModifierFlagControl),
            'shift': int(AppKit.NSEventModifierFlagShift),
            'command': int(AppKit.NSEventModifierFlagCommand),
        }
        flags_mask = int(getattr(AppKit, 'NSEventModifierFlagDeviceIndependentFlagsMask', 0xFFFF0000))
    relevant = int(ns_flags) & int(flags_mask)
    wanted_names = {str(m).lower() for m in (required_modifiers or ())}
    expected = 0
    for name, bit in mod_bits.items():
        if name in wanted_names:
            expected |= int(bit)
    all_mod_bits = 0
    for bit in mod_bits.values():
        all_mod_bits |= int(bit)
    return (relevant & all_mod_bits) == expected


def register_macos_shortcut(name: str, keycode: int, modifiers, callback) -> str:
    """Register a global macOS shortcut, preferring Carbon consumption with NSEvent fallback."""
    unregister_macos_shortcut(name)
    norm_mods = frozenset(str(m).lower() for m in (modifiers or ()))
    handle = _register_carbon_hotkey(name, int(keycode), norm_mods, callback)
    if handle is not None:
        with _HOTKEY_LOCK:
            _CARBON_HOTKEYS[name] = (handle, norm_mods, callback)
            if isinstance(handle, tuple) and handle:
                _CARBON_ID_TO_NAME[int(handle[0])] = name
        return 'carbon'
    ensure_cocoa_hotkey_monitor()
    with _HOTKEY_LOCK:
        _CUSTOM_SHORTCUTS[name] = (int(keycode), norm_mods, callback)
    return 'nsevent'


def unregister_macos_shortcut(name: str) -> None:
    """Unregister a previously registered Carbon or NSEvent custom global shortcut."""
    with _HOTKEY_LOCK:
        _CUSTOM_SHORTCUTS.pop(name, None)
        carbon_entry = _CARBON_HOTKEYS.pop(name, None)
        if carbon_entry is not None:
            handle = carbon_entry[0]
            if isinstance(handle, tuple) and handle:
                _CARBON_ID_TO_NAME.pop(int(handle[0]), None)
    if carbon_entry is not None:
        _unregister_carbon_hotkey(carbon_entry[0])


def _handle_cocoa_keydown(event) -> bool:
    try:
        keycode = int(event.keyCode())
        flags = int(event.modifierFlags())
    except Exception:
        return False
    with _HOTKEY_LOCK:
        items = list(_REGISTERED_HOTKEYS.items())
        custom_items = list(_CUSTOM_SHORTCUTS.items())
    for hotkey_id, (win_mods, target_kc) in items:
        if keycode == target_kc and _mac_flags_match(win_mods, flags):
            _HOTKEY_QUEUE.put(int(hotkey_id))
    consumed = False
    for name, (target_kc, req_mods, callback) in custom_items:
        if keycode == target_kc and _mac_custom_flags_match(req_mods, flags):
            consumed = True
            try:
                callback()
            except Exception as error:
                logger.debug(f'Custom shortcut callback failed for {name}: {error}')
    return consumed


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
            mask, lambda ev: None if _handle_cocoa_keydown(ev) else ev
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


# NOTE: ok-script's RunBar (F9-F12) and DiagnosisPage import `ctypes.windll`
# at module load time. This adapter backs those hotkey hooks with native Cocoa
# NSEvent monitors so ok-script works on macOS without modifying site-packages.
class _MacWinDllShim:
    def __init__(self):
        self.user32 = _MacUser32Shim()

    def __getattr__(self, name):
        raise AttributeError(f"macOS ctypes.windll shim has no DLL {name!r}")


def _install_windll_shim():
    if not hasattr(ctypes, 'windll'):
        ctypes.windll = _MacWinDllShim()


def find_macos_game_app(running_path=None):
    """Locate the Wuthering Waves ``.app`` bundle on macOS (Global or CN client)."""
    if running_path:
        path = Path(running_path)
        for candidate in (path, *path.parents):
            if candidate.suffix == '.app' and candidate.exists():
                return str(candidate)
        if path.exists():
            return str(path)

    candidates = [
        Path('/Applications/WutheringWaves.app'),
        Path.home() / 'Applications' / 'WutheringWaves.app',
        Path('/Applications/鸣潮.app'),
        Path.home() / 'Applications' / '鸣潮.app',
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    for bundle_id in ('com.kurogame.wutheringwaves.global', 'com.kurogame.mingchao'):
        try:
            result = subprocess.run(
                ['mdfind', f'kMDItemCFBundleIdentifier == "{bundle_id}"'],
                capture_output=True, text=True, timeout=2, check=False,
            )
            for line in result.stdout.splitlines():
                line = line.strip()
                if line and Path(line).exists():
                    return line
        except Exception:
            pass
    return None


def apply_macos_config(config: dict) -> dict:
    """Apply minimal macOS overrides to upstream ``config`` dict in place."""
    from ok import ConfigOption

    ocr_cfg = config.setdefault('ocr', {})
    ocr_params = ocr_cfg.setdefault('params', {})
    ocr_params['use_openvino'] = False
    ocr_params['use_npu'] = False

    win_cfg = config.setdefault('windows', {})
    win_cfg['calculate_pc_exe_path'] = find_macos_game_app
    win_cfg['launch_arguments'] = lambda: ''
    win_cfg['exe'] = list(_MACOS_EXE_NAMES)
    win_cfg['hwnd_class'] = None
    win_cfg['top_hwnd_class'] = None
    win_cfg['interaction'] = ['Quartz']
    win_cfg['capture_method'] = ['SCK', 'CGWindow']
    win_cfg['check_auto_hdr'] = False
    win_cfg['check_night_light'] = False

    for key in ('child_session', 'browser', 'update_pyappify'):
        config.pop(key, None)

    trigger_tasks = config.get('trigger_tasks')
    if isinstance(trigger_tasks, list):
        config['trigger_tasks'] = [
            entry for entry in trigger_tasks
            if not (isinstance(entry, (list, tuple)) and len(entry) >= 2 and entry[1] == 'MouseResetTask')
        ]

    global_configs = config.get('global_configs')
    if isinstance(global_configs, list):
        filtered = [opt for opt in global_configs if getattr(opt, 'name', None) != 'Cloud Game']
        if not any(getattr(opt, 'name', None) == 'macOS Config' for opt in filtered):
            filtered.append(ConfigOption(
                'macOS Config',
                {
                    'Game Language': 'Auto',
                    'Screen Aspect Ratio': 'Auto',
                },
                config_type={
                    'Game Language': {
                        'type': 'drop_down',
                        'options': ['Auto', 'zh_CN', 'zh_TW', 'en_US', 'es_ES', 'ja_JP', 'ko_KR'],
                    },
                    'Screen Aspect Ratio': {
                        'type': 'drop_down',
                        'options': ['Auto', '16:10', '16:9'],
                    },
                },
                config_description={
                    'Game Language': 'Override the detected in-game UI language when using the Mac App Store client (e.g. zh_CN for Simplified Chinese).',
                    'Screen Aspect Ratio': 'Screen aspect ratio profile: Auto adapts to MacBook 16:10 displays and external 16:9 monitors automatically; choose 16:10 for MacBook built-in screen or 16:9 when outputting to a 16:9 display.',
                },
            ))
        config['global_configs'] = filtered

    config['window_size'] = {
        'width': 920,
        'height': 620,
        'min_width': 760,
        'min_height': 520,
    }

    res_cfg = config.get('supported_resolution')
    if isinstance(res_cfg, dict):
        existing = [tuple(item) for item in (res_cfg.get('resize_to') or ())]
        merged = list(_MACOS_16_10_RESIZE_SIZES)
        for item in existing:
            if item not in merged:
                merged.append(item)
        res_cfg['resize_to'] = merged

    tm_cfg = config.get('template_matching')
    if isinstance(tm_cfg, dict):
        vcenter = list(tm_cfg.get('vcenter_features') or ())
        for name in _MACOS_VCENTER_FEATURES:
            if name not in vcenter:
                vcenter.append(name)
        tm_cfg['vcenter_features'] = vcenter

        hcenter = list(tm_cfg.get('hcenter_features') or ())
        for name in _MACOS_HCENTER_FEATURES:
            if name not in hcenter:
                hcenter.append(name)
        tm_cfg['hcenter_features'] = hcenter

    return config


def _resolve_mac_app_bundle(game_cmd: str):
    if not game_cmd:
        return None
    stripped = str(game_cmd).strip().strip('"')
    if not stripped:
        return None
    path = Path(stripped)
    for candidate in (path, *path.parents):
        if candidate.suffix == '.app' and candidate.is_dir():
            return str(candidate)
    return None


def _patch_process_helpers():
    import ok.util.process as ok_process
    import ok.core.start_controller as ok_start_controller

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

    ok_process.execute = mac_execute
    ok_start_controller.execute = mac_execute

    ok_process.kill_exe = mac_kill_exe
    import ok.device.DeviceManager as ok_device_manager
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
    mac_capture_labels = {
        'zh_TW': {
            'SCK': 'SCK - ScreenCaptureKit（快速，隱藏游標）',
            'CGWindow': 'CGWindow - Quartz 視窗擷取（備用）',
        },
        'zh_CN': {
            'SCK': 'SCK - ScreenCaptureKit（快速，隐藏光标）',
            'CGWindow': 'CGWindow - Quartz 窗口截取（备用）',
        },
        'en': {
            'SCK': 'SCK - ScreenCaptureKit (Fast, Hides Cursor)',
            'CGWindow': 'CGWindow - Quartz Window Capture (Fallback)',
        },
        'es': {
            'SCK': 'SCK - ScreenCaptureKit (rápido, oculta el cursor)',
            'CGWindow': 'CGWindow - Captura de ventana Quartz (alternativa)',
        },
        'ja': {
            'SCK': 'SCK - ScreenCaptureKit（高速・カーソル非表示）',
            'CGWindow': 'CGWindow - Quartz ウィンドウキャプチャ（予備）',
        },
        'ko': {
            'SCK': 'SCK - ScreenCaptureKit (빠름, 커서 숨김)',
            'CGWindow': 'CGWindow - Quartz 창 캡처 (대체)',
        },
    }

    def mac_capture_method_label(method_name):
        from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
        extra = mac_capture_labels[_locale_bucket(get_ui_locale_name())]
        return extra.get(method_name, orig_label(method_name))

    ok_capture_labels.capture_method_label = mac_capture_method_label
    if 'ok.ui.qt.shell.connection' in sys.modules:
        sys.modules['ok.ui.qt.shell.connection'].capture_method_label = mac_capture_method_label


def _patch_device_manager():
    import ok.device.DeviceManager as ok_device_manager
    from src.macos_support.interaction import QuartzInteraction

    DM = ok_device_manager.DeviceManager
    orig_init = DM.__init__
    orig_update_pc_device = DM.update_pc_device

    def _disabled_adb(_self):
        raise RuntimeError('ADB is disabled on macOS')

    def mac_dm_init(self, app_config, exit_event=None, global_config=None):
        prev_flag = ok_device_manager.IS_WINDOWS
        ok_device_manager.IS_WINDOWS = True
        try:
            orig_init(self, app_config, exit_event=exit_event, global_config=global_config)
        finally:
            ok_device_manager.IS_WINDOWS = prev_flag

        # Disable all non-macOS device backends (ADB, emulators, browser/cloud, child session).
        self.adb_capture_config = None
        self.browser_config = None
        self.child_session_config = None
        self.in_child_session = False
        if getattr(self, 'handler', None) is not None:
            self.handler.name = 'RefreshMacOS'
            if getattr(self.handler, 'thread', None) is not None:
                self.handler.thread.name = 'RefreshMacOS'

        self.win_interaction_class = QuartzInteraction
        configured_captures = (self.windows_capture_config or {}).get('capture_method') or ['SCK', 'CGWindow']
        if isinstance(configured_captures, str):
            configured_captures = [configured_captures]
        if self.config.get('capture') not in configured_captures:
            self.config['capture'] = configured_captures[0]
        if self.config.get('interaction') != 'Quartz':
            self.config['interaction'] = 'Quartz'

    def mac_available_capture_methods(self, device=None):
        configured = (self.windows_capture_config or {}).get('capture_method') or ['SCK', 'CGWindow']
        methods = configured if isinstance(configured, list) else [configured]
        return [ok_device_manager.method_name(item) for item in methods if item]

    def mac_available_interaction_methods(self, device=None):
        return ['Quartz']

    def mac_set_interaction(self, interaction):
        interaction_name = interaction.__name__ if isinstance(interaction, type) else interaction
        if interaction_name != 'Quartz':
            logger.info(f'Ignoring non-macOS interaction {interaction_name!r}; using Quartz')
        if self._active_interaction() != 'Quartz' or self.win_interaction_class is not QuartzInteraction:
            self.config['interaction'] = 'Quartz'
            self.win_interaction_class = QuartzInteraction
            self.start()

    def mac_update_pc_device(self):
        imei = orig_update_pc_device(self)
        if imei and imei in self.device_dict:
            self.device_dict[imei]['is_macos'] = True
        return imei

    DM.__init__ = mac_dm_init
    DM.adb = property(_disabled_adb)
    DM.refresh_emulators = lambda self, current=False: None
    DM.refresh_phones = lambda self, current=False: None
    DM.update_browser_device = lambda self: None
    DM.adb_connect = lambda self, addr, try_connect=True: None
    DM.try_kill_adb = lambda self, e=None: None
    DM.available_capture_methods = mac_available_capture_methods
    DM.available_interaction_methods = mac_available_interaction_methods
    DM.set_interaction = mac_set_interaction
    DM.update_pc_device = mac_update_pc_device


def _patch_start_controller():
    import ok.core.start_controller as ok_sc
    from ok import og
    from src.macos_support.permissions import check_macos_permissions

    SC = ok_sc.StartController
    orig_check_device_error = SC.check_device_error
    orig_start_device = SC.start_device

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

    SC.check_device_error = mac_check_device_error
    SC.start_device = mac_start_device
    SC._launch_arguments = lambda self, device: ''
    SC.check_auto_hdr = lambda self: None
    SC._start_gpu_driver_post_processing_check = lambda self: None
    SC.check_gpu_driver_post_processing = lambda self: None
    SC.resize_to_requested_size = lambda self: None


def _patch_resolution_check():
    import ok.core.start_controller as ok_sc
    import ok.task.TaskExecutor as ok_te
    from ok import og
    from ok.core.events import communicate
    from ok.core.notifications import alert_error, alert_info
    from ok.device.capture import BaseWindowsCaptureMethod
    from src.macos_support.aspect_ratio import (
        get_configured_aspect_ratio,
        is_supported_macos_resolution,
    )

    TE = ok_te.TaskExecutor
    SC = ok_sc.StartController

    def mac_check_frame_and_resolution(self, supported_ratio, min_size, time_out=8.0, frame=None):
        if supported_ratio is None or min_size is None:
            return True, '0x0'
        logger.info('start check_frame_and_resolution (macOS)')
        self.device_manager.update_resolution_for_hwnd()
        start = time.time()
        while frame is None and (time.time() - start) < time_out:
            frame = self.method.get_frame()
            time.sleep(0.1)
        if frame is None:
            logger.error(f'check_frame_and_resolution failed can not get frame after {time_out} {time.time() - start}')
            return False, '0x0'
        height, width = frame.shape[:2]
        configured = get_configured_aspect_ratio(getattr(og, 'global_config', None))
        support, expected_label = is_supported_macos_resolution(
            width, height, configured=configured, min_size=min_size
        )
        if not support:
            logger.error(f'resolution error {width}x{height} expected={expected_label} (setting={configured})')
            communicate.screenshot.emit(frame, "resolution_error", False, None)
        return support, f"{width}x{height}"

    def mac_check_resolution(self, frame=None):
        error = None
        supported_resolution = self.config.get('supported_resolution', {})
        supported_ratio = supported_resolution.get('ratio')
        min_size = supported_resolution.get('min_size')
        resize_to = supported_resolution.get('resize_to')
        force_ratio = supported_resolution.get('force_ratio')
        capture_method = og.device_manager.capture_method
        is_windows_capture = isinstance(capture_method, BaseWindowsCaptureMethod)
        auto_resize_enabled = (
            not is_windows_capture
            or og.global_config.get_config('Basic Options').get('Auto Resize Game Window', True)
        )
        supported, resolution = og.executor.check_frame_and_resolution(supported_ratio, min_size, frame=frame)
        if not supported:
            resize_success = False
            if resize_to and is_windows_capture and auto_resize_enabled:
                if chosen := self.configured_resize_size():
                    resize_to = [chosen] + [size for size in resize_to if tuple(size) != chosen]
                resize_success = capture_method.hwnd_window.try_resize_to(resize_to)
            if not resize_success:
                configured = get_configured_aspect_ratio(getattr(og, 'global_config', None))
                _, expected_label = is_supported_macos_resolution(0, 0, configured=configured, min_size=min_size)
                error = self.tr(
                    'Resolution {resolution} check failed, some tasks might not work correctly!'
                ).format(resolution=resolution)
                if expected_label:
                    error += self.tr(', the supported ratio is {supported_ratio}').format(
                        supported_ratio=expected_label
                    )
                if min_size:
                    error += self.tr(', the supported min resolution is {min_size}').format(
                        min_size=f'{min_size[0]}x{min_size[1]}'
                    )
        if error:
            from src.macos_support.notifications import TASK_RUN_TRACKER
            TASK_RUN_TRACKER.record_prestart_caution(error)
        if error and not auto_resize_enabled:
            logger.info(f'check_resolution: {error}')
            alert_info(error)
            return None
        if force_ratio:
            return error
        elif error:
            alert_error(error, tray=True)

    TE.check_frame_and_resolution = mac_check_frame_and_resolution
    SC.check_resolution = mac_check_resolution


def _patch_notifications_and_task_completion():
    global _TASK_DONE_CONNECTED
    import ok.notification.manager as ok_nm
    import ok.task.TaskExecutor as ok_te
    import ok.task.task as ok_task
    from ok.core.events import communicate
    from src.macos_support.notifications import (
        MacOSSystemNotifier,
        TASK_RUN_TRACKER,
        is_caution_info_message,
    )

    NM = ok_nm.NotificationManager
    orig_nm_init = NM.__init__

    def mac_nm_init(self, *args, **kwargs):
        orig_nm_init(self, *args, **kwargs)
        if not isinstance(getattr(self, 'system_notifier', None), MacOSSystemNotifier):
            self.system_notifier = MacOSSystemNotifier(
                app_name=self.app_name,
                fallback_notifier=getattr(self, 'system_notifier', None),
            )

    NM.__init__ = mac_nm_init

    BT = ok_task.BaseTask
    orig_log_warning = BT.log_warning
    orig_log_error = BT.log_error
    orig_log_info = BT.log_info

    def mac_log_warning(self, message, *args, **kwargs):
        try:
            TASK_RUN_TRACKER.record_caution(str(message))
        except Exception:
            pass
        return orig_log_warning(self, message, *args, **kwargs)

    def mac_log_error(self, message, exception=None, *args, **kwargs):
        try:
            text = str(message)
            if exception is not None:
                exc_detail = str(exception.args[0]) if getattr(exception, 'args', None) else str(exception)
                if exc_detail and exc_detail not in text:
                    text = f'{text}: {exc_detail}'
            TASK_RUN_TRACKER.record_caution(text)
        except Exception:
            pass
        return orig_log_error(self, message, exception=exception, *args, **kwargs)

    def mac_log_info(self, message, *args, **kwargs):
        try:
            msg = str(message)
            if is_caution_info_message(msg):
                TASK_RUN_TRACKER.record_caution(msg)
        except Exception:
            pass
        return orig_log_info(self, message, *args, **kwargs)

    BT.log_warning = mac_log_warning
    BT.log_error = mac_log_error
    BT.log_info = mac_log_info

    TE = ok_te.TaskExecutor
    orig_prepare = TE._prepare_task_for_run
    orig_finish = TE._finish_task

    def mac_prepare_task_for_run(self, is_trigger_task):
        if not is_trigger_task and self.current_task is not None:
            TASK_RUN_TRACKER.begin(self.current_task)
        return orig_prepare(self, is_trigger_task)

    def mac_finish_task(self, task, is_trigger_task):
        if not is_trigger_task:
            TASK_RUN_TRACKER.archive_if_active(task)
        return orig_finish(self, task, is_trigger_task)

    TE._prepare_task_for_run = mac_prepare_task_for_run
    TE._finish_task = mac_finish_task

    if not _TASK_DONE_CONNECTED:
        def _on_task_done(task):
            finished, caution = TASK_RUN_TRACKER.finish_normal(task)
            f_title, f_body, _f_tone = finished
            logger.info(f'Task finished notification: {f_title} | {f_body.replace(chr(10), " / ")}')
            communicate.notification.emit(f_body, f_title, False, True, None, None, None)
            if caution is not None:
                c_title, c_body, _c_tone = caution
                logger.info(f'Task caution notification: {c_title} | {c_body.replace(chr(10), " / ")}')
                communicate.notification.emit(c_body, c_title, False, True, None, None, None)

        communicate.task_done.connect(_on_task_done)
        _TASK_DONE_CONNECTED = True

    try:
        import ok as ok_pkg
        from src.macos_support.notifications import enrich_disrupted_notification
        if hasattr(ok_pkg, 'HeadlessApp'):
            HA = ok_pkg.HeadlessApp
            orig_ha_notify = HA.show_notification

            def mac_ha_notify(self, message, title=None, error=False, tray=False,
                              _show_tab=None, params=None, images=None):
                translated_message = self.tr(message)
                if params:
                    try:
                        translated_message = translated_message.format(**params)
                    except Exception:
                        pass
                translated_title = self.tr(title) if title else ''
                enriched = enrich_disrupted_notification(
                    message, title, error,
                    translated_message=translated_message,
                    translated_title=translated_title,
                )
                if enriched is not None:
                    e_title, e_body, e_tone = enriched
                    if self.notification_manager is not None:
                        self.notification_manager.notify_system(
                            e_title, e_body, error=(error or e_tone in ('warning', 'danger')), tray=True,
                        )
                        self.notification_manager.submit(e_title, e_body, images)
                    return
                pending_tone = TASK_RUN_TRACKER.pop_toast_tone(title or '', message or '')
                if pending_tone is None and (translated_title != (title or '') or translated_message != (message or '')):
                    pending_tone = TASK_RUN_TRACKER.pop_toast_tone(translated_title, translated_message)
                if pending_tone in ('success', 'warning', 'danger'):
                    if self.notification_manager is not None:
                        self.notification_manager.notify_system(
                            translated_title,
                            translated_message,
                            error=(error or pending_tone in ('warning', 'danger')),
                            tray=tray,
                        )
                        self.notification_manager.submit(translated_title, translated_message, images)
                    return
                return orig_ha_notify(
                    self, message, title=title, error=error, tray=tray,
                    _show_tab=_show_tab, params=params, images=images,
                )

            HA.show_notification = mac_ha_notify
    except Exception as error:
        logger.debug(f'Skipped HeadlessApp notification patch: {error}')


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
            'AppleSDGothicNeo.ttc', 'Arial Unicode.ttf', 'Arial.ttf', 'Helvetica.ttc',
        ]
        for folder in ('/System/Library/Fonts', '/System/Library/Fonts/Supplemental'):
            if os.path.isdir(folder):
                if hit := orig_find(mac_fonts, folder):
                    return hit
        return ''

    ok_screenshot.find_first_existing_file = mac_find_font


def _build_macos_language_fallbacks(locale_name: str, orig_fn=None) -> list[str]:
    """Return gettext fallback codes including the canonical catalog for regional/short variants."""
    from src.macos_support.notifications import canonical_locale_name

    base_list = list(orig_fn(locale_name)) if callable(orig_fn) else []
    raw = str(locale_name or 'en_US').strip().replace('-', '_')
    canonical = canonical_locale_name(raw)
    result = []
    for item in (raw, canonical, *base_list, canonical.split('_', 1)[0]):
        if item and item not in result:
            result.append(item)
    return result


def _patch_i18n_fallbacks():
    """Ensure regional/short macOS locale codes map to OK-WW's 6 supported catalogs."""
    try:
        import ok.util.i18n as ok_i18n
        orig_fallbacks = ok_i18n.get_language_fallbacks

        def mac_get_language_fallbacks(locale_name: str) -> list[str]:
            return _build_macos_language_fallbacks(locale_name, orig_fallbacks)

        ok_i18n.get_language_fallbacks = mac_get_language_fallbacks
        try:
            import ok.core.translation as ok_trans
            ok_trans.get_language_fallbacks = mac_get_language_fallbacks
        except Exception as error:
            logger.debug(f'Skipped ok.core.translation fallback patch: {error}')
    except Exception as error:
        logger.debug(f'Skipped ok.util.i18n fallback patch: {error}')

    try:
        import ok.ui.qt.util.app as ok_app
        from src.macos_support.notifications import canonical_locale_name

        orig_install_translator = ok_app.install_translator

        def mac_install_translator(app):
            locale = orig_install_translator(app)
            if getattr(ok_app, '_translator', None) is not None:
                return locale
            canon = canonical_locale_name(locale.name() if hasattr(locale, 'name') else str(locale))
            if canon == 'en_US' or (hasattr(locale, 'name') and locale.name() == canon):
                return locale
            try:
                from PySide6.QtCore import QTranslator
                translator = QTranslator(app)
                if translator.load(canon, ':/i18n'):
                    app.installTranslator(translator)
                    ok_app._translator = translator
                    logger.info(f'translator fallback install success {canon} (from {locale.name()})')
                else:
                    translator.deleteLater()
            except Exception as error:
                logger.debug(f'Skipped Qt translator fallback for {canon}: {error}')
            return locale

        ok_app.install_translator = mac_install_translator
    except Exception as error:
        logger.debug(f'Skipped ok.ui.qt.util.app translator patch: {error}')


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
    """Apply macOS config overrides and wire native capture, windowing, input, and UI into ok-script."""
    global _INSTALLED
    if sys.platform != 'darwin':
        return
    if config is not None:
        apply_macos_config(config)
    if _INSTALLED:
        return
    _INSTALLED = True

    os.environ.setdefault('OK_DISABLE_PYAPPIFY', '1')
    _install_windll_shim()
    _patch_i18n_fallbacks()
    _patch_screenshot_fonts()
    _patch_windows_schedule()
    _patch_process_helpers()
    _patch_window_and_capture()
    _patch_device_manager()
    _patch_start_controller()
    _patch_resolution_check()
    _patch_notifications_and_task_completion()
    from src.macos_support.tall_viewport import install_macos_tall_viewport_patches
    from src.macos_support.click_guard import install_macos_click_guard
    install_macos_tall_viewport_patches()
    install_macos_click_guard()
    from src.macos_support.qt_ui import install_macos_qt_ui_patches
    install_macos_qt_ui_patches()
    logger.info('Installed macOS support backend (SCK/CGWindow + QuartzInteraction + Click Guard + Trigger Shortcuts)')
