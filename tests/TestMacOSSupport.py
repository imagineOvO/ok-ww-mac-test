"""Cross-platform unit tests for minimal Apple Silicon macOS runtime support."""

import ctypes
import ctypes.wintypes
import copy
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, Mock, patch

import src.macos_support as macos_support
from src.macos_support import aspect_ratio, permissions, qt_compat
from src import game_launcher, user_data_transfer
from src.task.BaseWWTask import BaseWWTask


class TestAspectRatio(unittest.TestCase):
    def test_normalize_aspect_ratio_setting(self):
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting(None), 'Auto')
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting('16x10'), '16:10')
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting('16:10'), '16:10')
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting('16x9'), '16:9')
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting('auto'), 'Auto')
        self.assertEqual(aspect_ratio.normalize_aspect_ratio_setting('invalid'), 'Auto')

    def test_ratio_detectors_cover_macbook_and_16_9(self):
        for w, h in ((1280, 800), (1920, 1200), (2560, 1600), (2560, 1664), (3024, 1964), (3456, 2234)):
            self.assertTrue(aspect_ratio.is_16_10_ratio(w, h), (w, h))
            self.assertFalse(aspect_ratio.is_16_9_ratio(w, h), (w, h))
        for w, h in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            self.assertTrue(aspect_ratio.is_16_9_ratio(w, h), (w, h))
            self.assertFalse(aspect_ratio.is_16_10_ratio(w, h), (w, h))

    def test_supported_macos_resolution(self):
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(3024, 1964, configured='Auto'), (True, '16:10 / 16:9'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(1920, 1080, configured='Auto'), (True, '16:10 / 16:9'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(1920, 1200, configured='16:10'), (True, '16:10'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(1920, 1080, configured='16:10'), (False, '16:10'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(1920, 1080, configured='16:9'), (True, '16:9'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(1920, 1200, configured='16:9'), (False, '16:9'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(800, 500, configured='Auto', min_size=(1280, 720)), (False, '16:10 / 16:9'))

    def test_candidate_height_ratios(self):
        self.assertEqual(aspect_ratio.candidate_height_ratios('16:9'), (9.0 / 16.0, 10.0 / 16.0))
        self.assertEqual(aspect_ratio.candidate_height_ratios('16:10'), (10.0 / 16.0, 9.0 / 16.0))
        self.assertEqual(aspect_ratio.candidate_height_ratios('Auto'), (10.0 / 16.0, 9.0 / 16.0))


class TestPermissions(unittest.TestCase):
    def test_non_darwin_reports_granted(self):
        with patch.object(permissions.sys, 'platform', 'linux'):
            self.assertTrue(permissions.has_screen_recording_permission())
            self.assertTrue(permissions.has_accessibility_permission(prompt=True))
            self.assertFalse(permissions.is_macos_app_bundle())
            self.assertIsNone(permissions.check_macos_permissions(prompt=True))

    def test_darwin_missing_and_granted_permissions(self):
        with patch.object(permissions.sys, 'platform', 'darwin'), \
                patch.object(permissions, 'has_screen_recording_permission', return_value=False), \
                patch.object(permissions, 'has_accessibility_permission', return_value=False), \
                patch.object(permissions, 'is_macos_app_bundle', return_value=True):
            err = permissions.check_macos_permissions(prompt=False, require_accessibility=True)
            self.assertIsNotNone(err)
            self.assertIn('Screen & System Audio Recording', err)
            self.assertIn('Accessibility', err)
            self.assertIn('OK-WW', err)

        with patch.object(permissions.sys, 'platform', 'darwin'), \
                patch.object(permissions, 'has_screen_recording_permission', return_value=True), \
                patch.object(permissions, 'has_accessibility_permission', return_value=True):
            self.assertIsNone(permissions.check_macos_permissions(prompt=False, require_accessibility=True))


class TestMacOSRuntimeAdapter(unittest.TestCase):
    def tearDown(self):
        with macos_support._HOTKEY_LOCK:
            macos_support._REGISTERED_HOTKEYS.clear()
        while not macos_support._HOTKEY_QUEUE.empty():
            macos_support._HOTKEY_QUEUE.get_nowait()

    def test_windll_hotkey_shim_and_cocoa_keydown(self):
        shim = macos_support._MacWinDllShim()
        # F9-F12, D, S map to macOS keycodes; unknown VK returns 0
        for idx, vk in enumerate((0x44, 0x53, 0x78, 0x79, 0x7A, 0x7B), start=1):
            self.assertEqual(shim.user32.RegisterHotKey(0, idx, 0x0001, vk), 1)
        self.assertEqual(shim.user32.RegisterHotKey(0, 99, 0, 0xFF), 0)

        fake_appkit = types.SimpleNamespace(
            NSEventModifierFlagOption=1 << 19,
            NSEventModifierFlagControl=1 << 18,
            NSEventModifierFlagShift=1 << 17,
        )
        fake_event = Mock(keyCode=Mock(return_value=0x65), modifierFlags=Mock(return_value=1 << 19))  # Option+F9
        with patch.dict('sys.modules', {'AppKit': fake_appkit}):
            macos_support._handle_cocoa_keydown(fake_event)

        msg = ctypes.wintypes.MSG()
        # Peek without remove_msg leaves item queued
        self.assertEqual(shim.user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 0), 0)
        self.assertEqual(shim.user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1), 1)
        self.assertEqual(msg.message, macos_support._WM_HOTKEY)
        self.assertEqual(msg.wParam, 3)

        self.assertEqual(shim.user32.UnregisterHotKey(0, 3), 1)
        with macos_support._HOTKEY_LOCK:
            self.assertNotIn(3, macos_support._REGISTERED_HOTKEYS)

        with self.assertRaises(AttributeError):
            _ = shim.kernel32

    def test_resolve_mac_app_bundle_and_find_game_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / 'WutheringWaves.app'
            inner = app_dir / 'Contents' / 'MacOS' / 'Client-Mac-Shipping'
            inner.parent.mkdir(parents=True)
            inner.touch()

            self.assertEqual(macos_support._resolve_mac_app_bundle(str(app_dir)), str(app_dir))
            self.assertEqual(macos_support._resolve_mac_app_bundle(str(inner)), str(app_dir))
            self.assertEqual(macos_support.find_macos_game_app(str(inner)), str(app_dir))
            self.assertIsNone(macos_support._resolve_mac_app_bundle(str(Path(tmp) / 'missing.app')))

    def test_apply_macos_config_updates_copy_idempotently(self):
        import config as app_config

        cfg = copy.deepcopy(app_config.config)
        # Ensure Windows-specific keys exist in our fixture even when running on darwin.
        cfg.setdefault('child_session', {'resolution': (1920, 1080)})
        cfg.setdefault('browser', {'url': 'https://example.com'})
        cfg.setdefault('update_pyappify', {'to_version': '1.2.3'})
        if not any(isinstance(t, (list, tuple)) and len(t) >= 2 and t[1] == 'MouseResetTask'
                   for t in cfg.get('trigger_tasks', [])):
            cfg['trigger_tasks'].append(['src.task.MouseResetTask', 'MouseResetTask'])

        macos_support.apply_macos_config(cfg)
        macos_support.apply_macos_config(cfg)  # idempotent

        self.assertFalse(cfg['ocr']['params']['use_openvino'])
        self.assertFalse(cfg['ocr']['params']['use_npu'])
        self.assertEqual(cfg['windows']['interaction'], ['Quartz'])
        self.assertEqual(cfg['windows']['capture_method'], ['SCK', 'CGWindow'])
        self.assertIs(cfg['windows']['calculate_pc_exe_path'], macos_support.find_macos_game_app)
        for removed_key in ('child_session', 'browser', 'update_pyappify'):
            self.assertNotIn(removed_key, cfg)
        self.assertFalse(any(t[1] == 'MouseResetTask' for t in cfg['trigger_tasks']))

        names = [opt.name for opt in cfg['global_configs']]
        self.assertNotIn('Cloud Game', names)
        self.assertEqual(names.count('macOS Config'), 1)

        resize_to = cfg['supported_resolution']['resize_to']
        for size in ((2560, 1600), (1920, 1200), (1280, 800)):
            self.assertIn(size, resize_to)
        self.assertEqual(len(resize_to), len(set(resize_to)))


class TestQtCompat(unittest.TestCase):
    def test_patch_connection_popover_formats_macos_device_and_quartz(self):
        fake_conn = types.SimpleNamespace(
            device_label=lambda d: f"WIN:{d.get('nick')}",
            interaction_options=lambda dm, d: ([('Win', '', None)], 0, ['Win']),
        )
        with patch.dict('sys.modules', {'ok.ui.qt.shell.connection': fake_conn}):
            qt_compat._patch_connection_popover()
            self.assertEqual(
                fake_conn.device_label({'device': 'windows', 'nick': 'Wuthering Waves', 'address': '123'}),
                'macOS · Wuthering Waves · 123',
            )
            self.assertEqual(fake_conn.device_label({'device': 'adb', 'nick': 'Phone'}), 'WIN:Phone')
            dm = Mock(
                available_interaction_methods=Mock(return_value=['Quartz']),
                get_preferred_interaction=Mock(return_value='Quartz'),
            )
            options, index, names = fake_conn.interaction_options(dm, {'device': 'windows'})
            self.assertEqual(names, ['Quartz'])
            self.assertEqual(index, 0)
            self.assertEqual(options[0][0], 'Quartz')
            self.assertIn('Foreground', options[0][1])

    def test_patch_global_config_options_hides_windows_only_keys(self):
        class FakeOption:
            def __init__(self, name):
                self.name = name
                self.config_type = {}

        class FakeConfig(dict):
            def __init__(self, data):
                super().__init__(data)
                self.default = dict(data)

        basic = FakeOption('Basic Options')
        gc = types.SimpleNamespace(config_options={'Basic Options': basic})
        fake_gc_mod = types.SimpleNamespace(
            register_basic_options=lambda global_config, enable_blur=False, resize_to=None: FakeConfig({
                'Auto Resize Game Window': True,
                'Mute Game while in Background': True,
                'Launch with DX11': True,
                'Kill Launcher After Start': True,
            }),
            create_notification_options=lambda: FakeOption('Notifications'),
        )
        with patch.dict('sys.modules', {'ok.util.GlobalConfig': fake_gc_mod}):
            qt_compat._patch_global_config_options()
            cfg = fake_gc_mod.register_basic_options(gc)
            for key in qt_compat.WINDOWS_ONLY_BASIC_OPTION_KEYS:
                self.assertEqual(basic.config_type[key], {'hidden': True})
            for key in (
                'Auto Resize Game Window',
                'Mute Game while in Background',
                'Launch with DX11',
                'Kill Launcher After Start',
            ):
                self.assertFalse(cfg[key])
                self.assertFalse(cfg.default[key])
            notif = fake_gc_mod.create_notification_options()
            for key in qt_compat.WINDOWS_ONLY_NOTIFICATION_KEYS:
                self.assertEqual(notif.config_type[key], {'hidden': True})

    def test_patch_main_window_overrides_native_event_and_accent(self):
        calls = []

        class FakeMainWindow:
            def __init__(self):
                calls.append('init')

            def nativeEvent(self, event_type, message):
                raise AssertionError('Win32 nativeEvent must not run on macOS')

            def _system_accent(self, color_type_name='Accent'):
                raise AssertionError('Win32 accent lookup must not run on macOS')

        class FakeKitWindow:
            @staticmethod
            def nativeEvent(_self, event_type, message):
                return (True, f'{event_type}:{message}')

        fake_mw_mod = types.SimpleNamespace(MainWindow=FakeMainWindow)
        fake_kit_mod = types.SimpleNamespace(KitWindow=FakeKitWindow)
        with patch.dict('sys.modules', {'ok.ui.qt.MainWindow': fake_mw_mod, 'ok.ui.qt.kit': fake_kit_mod}), \
                patch.object(macos_support, 'ensure_cocoa_hotkey_monitor') as mock_mon:
            qt_compat._patch_main_window()
            mw = FakeMainWindow()
            mock_mon.assert_called_once()
            self.assertEqual(calls, ['init'])
            self.assertEqual(mw.nativeEvent(b'mac', 42), (True, "b'mac':42"))
            self.assertIsNone(mw._system_accent())


class TestUpstreamCrossPlatformGuards(unittest.TestCase):
    def test_game_launcher_darwin_matches_app_bundle_without_win_api(self):
        bundle = '/Applications/WutheringWaves.app'
        inner_exe = f'{bundle}/Contents/MacOS/Client-Mac-Shipping'
        procs = [
            Mock(pid=101, info={'name': 'Client-Mac-Shipping'}, exe=Mock(return_value=inner_exe)),
            Mock(pid=102, info={'name': 'OtherApp'}, exe=Mock(return_value='/Applications/Other.app/Contents/MacOS/OtherApp')),
        ]
        with patch.object(game_launcher.sys, 'platform', 'darwin'), \
                patch.object(game_launcher.psutil, 'process_iter', return_value=procs):
            self.assertEqual(game_launcher._game_pids({bundle}), {101})

    def test_user_data_transfer_handles_missing_is_junction(self):
        class FakePath:
            def __init__(self, path):
                self._p = Path(path)

            def __truediv__(self, other):
                return FakePath(self._p / other)

            def is_symlink(self):
                return False

        user_data_transfer._check_local_path(FakePath('/tmp'), Path('configs/foo.json'))

    def test_base_ww_task_game_lang_respects_macos_override(self):
        from unittest.mock import PropertyMock
        task = BaseWWTask.__new__(BaseWWTask)
        task.is_browser = lambda: False

        with patch('src.task.BaseWWTask.sys.platform', 'darwin'), \
                patch.object(BaseWWTask, 'hwnd_title', new_callable=PropertyMock, return_value='Wuthering Waves'):
            task.get_global_config = lambda name: {'Game Language': 'zh_CN'} if name == 'macOS Config' else None
            self.assertEqual(task.game_lang, 'zh_CN')

            task.get_global_config = lambda name: {'Game Language': 'Auto'} if name == 'macOS Config' else None
            self.assertEqual(task.game_lang, 'en_US')


if __name__ == '__main__':
    unittest.main()
