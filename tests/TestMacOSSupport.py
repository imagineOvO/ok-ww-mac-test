"""Cross-platform unit tests for Apple Silicon macOS runtime and UX support."""

import ctypes
import ctypes.wintypes
import copy
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import src.macos_support as macos_support
from src.macos_support import (
    aspect_ratio,
    liquid_glass,
    notifications,
    permissions,
    permissions_ui,
    qt_ui,
    updater,
)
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
        mac_opt = next(opt for opt in cfg['global_configs'] if opt.name == 'macOS Config')
        self.assertNotIn('Floating Mode on Launch', mac_opt.default_config)
        self.assertEqual(mac_opt.default_config['Floating Panel Shortcut'], 'Option+Space')
        self.assertEqual(mac_opt.config_type['Floating Panel Shortcut'], {'type': 'macos_shortcut'})
        self.assertEqual(cfg['window_size'], {
            'width': 920,
            'height': 620,
            'min_width': 760,
            'min_height': 520,
        })
        # Original Windows config dict must stay untouched on non-darwin hosts.
        if sys.platform != 'darwin':
            self.assertNotIn('macOS Config', [opt.name for opt in app_config.config['global_configs']])
            self.assertEqual(app_config.config['window_size']['width'], 1200)
            self.assertEqual(app_config.config['window_size']['height'], 800)

        resize_to = cfg['supported_resolution']['resize_to']
        for size in ((2560, 1600), (1920, 1200), (1280, 800)):
            self.assertIn(size, resize_to)
        self.assertEqual(len(resize_to), len(set(resize_to)))


class TestMacOSUIAndUX(unittest.TestCase):
    def test_patch_connection_popover_formats_macos_device_and_quartz(self):
        import ok.ui.qt.shell.connection as real_conn

        orig_device_label = real_conn.device_label
        orig_interaction_options = real_conn.interaction_options
        orig_popover_init = real_conn.ConnectionPopover.__init__
        self.addCleanup(setattr, real_conn, 'device_label', orig_device_label)
        self.addCleanup(setattr, real_conn, 'interaction_options', orig_interaction_options)
        self.addCleanup(setattr, real_conn.ConnectionPopover, '__init__', orig_popover_init)

        real_conn.device_label = lambda d: f"WIN:{d.get('nick')}"
        real_conn.interaction_options = lambda dm, d: ([('Win', '', None)], 0, ['Win'])
        real_conn.ConnectionPopover.__init__ = lambda self, parent: None

        qt_ui._patch_connection_popover()
        self.assertEqual(
            real_conn.device_label({'device': 'windows', 'nick': 'Wuthering Waves', 'address': '123'}),
            'macOS · Wuthering Waves · 123',
        )
        self.assertEqual(real_conn.device_label({'device': 'adb', 'nick': 'Phone'}), 'WIN:Phone')
        dm = Mock(
            available_interaction_methods=Mock(return_value=['Quartz']),
            get_preferred_interaction=Mock(return_value='Quartz'),
        )
        options, index, names = real_conn.interaction_options(dm, {'device': 'windows'})
        self.assertEqual(names, ['Quartz'])
        self.assertEqual(index, 0)
        self.assertEqual(options[0][0], 'Quartz')
        self.assertIn('Foreground', options[0][1])

    def test_patch_global_config_options_hides_windows_only_keys(self):
        import ok.util.GlobalConfig as real_gc

        class FakeOption:
            def __init__(self, name):
                self.name = name
                self.config_type = {}
                self.config_description = {}

        class FakeConfig(dict):
            def __init__(self, data):
                super().__init__(data)
                self.default = dict(data)

        orig_reg = real_gc.register_basic_options
        orig_notif = real_gc.create_notification_options
        self.addCleanup(setattr, real_gc, 'register_basic_options', orig_reg)
        self.addCleanup(setattr, real_gc, 'create_notification_options', orig_notif)

        basic = FakeOption('Basic Options')
        gc = types.SimpleNamespace(config_options={'Basic Options': basic})
        real_gc.register_basic_options = lambda global_config, enable_blur=False, resize_to=None: FakeConfig({
            'Auto Resize Game Window': True,
            'Mute Game while in Background': True,
            'Launch with DX11': True,
            'Kill Launcher After Start': True,
        })
        real_gc.create_notification_options = lambda: FakeOption('Notifications')

        qt_ui._patch_global_config_options()
        cfg = real_gc.register_basic_options(gc)
        for key in qt_ui.WINDOWS_ONLY_BASIC_OPTION_KEYS:
            self.assertEqual(basic.config_type[key], {'hidden': True})
        for key in (
            'Auto Resize Game Window',
            'Mute Game while in Background',
            'Launch with DX11',
            'Kill Launcher After Start',
        ):
            self.assertFalse(cfg[key])
            self.assertFalse(cfg.default[key])
        notif = real_gc.create_notification_options()
        for key in qt_ui.WINDOWS_ONLY_NOTIFICATION_KEYS:
            self.assertEqual(notif.config_type[key], {'hidden': True})
        self.assertIn('macOS notifications', notif.config_description[real_gc.SYSTEM_NOTIFICATION_ENABLED])

    def test_liquid_glass_qss_and_non_darwin_noop(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication, QWidget
        from ok.ui.qt.kit.theme import Backdrop

        QApplication.instance() or QApplication([])
        manager = Mock(
            is_dark=Mock(return_value=True),
            backdrop=Mock(return_value=Backdrop.ACRYLIC),
            accent=Mock(return_value=QColor('#0A84FF')),
        )
        qss = liquid_glass.build_macos_liquid_glass_qss(manager)
        self.assertIsInstance(qss, str)
        self.assertTrue(len(qss) > 0)

        w = QWidget()
        self.addCleanup(w.deleteLater)
        with patch.object(liquid_glass.sys, 'platform', 'win32'):
            self.assertFalse(liquid_glass.apply_macos_liquid_glass(w))

    def test_permissions_status_marker_and_dialog_offscreen(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        with patch.object(permissions.sys, 'platform', 'win32'):
            status = permissions.get_macos_permissions_status()
            self.assertTrue(status['screen_recording'])
            self.assertTrue(status['accessibility'])
            self.assertTrue(status['all_granted'])

        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(permissions.has_completed_first_launch_permissions_check(tmp))
            self.assertTrue(permissions.mark_first_launch_permissions_checked(tmp))
            self.assertTrue(permissions.has_completed_first_launch_permissions_check(tmp))

        dlg = permissions_ui.MacOSPermissionsDialog(None)
        self.addCleanup(dlg.deleteLater)
        self.assertIsNotNone(dlg)

    def test_task_run_tracker_separates_finished_and_caution(self):
        tracker = notifications.TaskRunTracker()
        task = types.SimpleNamespace(name='Daily Task', info={})
        tracker.begin(task, now=100.0)
        tracker.record_caution('Stamina low', require_active_thread=False)
        finished, caution = tracker.finish_normal(task, now=115.0, locale_name='en_US')
        self.assertEqual(finished[2], 'success')
        self.assertIn('Daily Task', finished[0])
        self.assertIn('15s', finished[1])
        self.assertIsNotNone(caution)
        self.assertEqual(caution[2], 'warning')
        self.assertIn('Stamina low', caution[1])

    def test_updater_repo_resolution_and_release_selection(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OK_WW_MACOS_UPDATE_REPO', None)
            self.assertEqual(updater._resolve_github_repo(), 'ok-oldking/ok-wuthering-waves')

        with patch.dict(os.environ, {'OK_WW_MACOS_UPDATE_REPO': 'example/custom-fork'}):
            self.assertEqual(updater._resolve_github_repo(), 'example/custom-fork')

        self.assertIsNone(updater.parse_version_tuple('dev-abc12345'))
        self.assertTrue(updater.is_newer_version('v4.0.3', 'v4.0.2'))
        self.assertTrue(updater.is_newer_version('v4.0.2', 'v4.0.2-mac.1'))
        self.assertFalse(updater.is_newer_version('v4.0.1', 'v4.0.2'))

        releases = [
            {
                'tag_name': 'v4.1.0',
                'draft': False,
                'prerelease': False,
                'assets': [{'name': 'ok-ww-win32.zip', 'browser_download_url': 'https://example.com/win.zip'}],
            },
            {
                'tag_name': 'v4.0.3',
                'draft': False,
                'prerelease': False,
                'assets': [
                    {'name': 'ok-ww-macos-arm64-v4.0.3.dmg', 'browser_download_url': 'https://example.com/403.dmg', 'size': 1024},
                    {'name': 'ok-ww-macos-arm64-v4.0.3.dmg.sha256', 'browser_download_url': 'https://example.com/403.dmg.sha256'},
                ],
            },
            {
                'tag_name': 'v4.0.4',
                'draft': True,
                'prerelease': False,
                'assets': [{'name': 'ok-ww-macos-arm64-v4.0.4.dmg', 'browser_download_url': 'https://example.com/404.dmg'}],
            },
        ]
        picked = updater.select_macos_dmg_release(releases, 'v4.0.2')
        self.assertIsNotNone(picked)
        self.assertEqual(picked['version'], 'v4.0.3')
        self.assertEqual(picked['dmg_name'], 'ok-ww-macos-arm64-v4.0.3.dmg')
        self.assertEqual(picked['sha256_url'], 'https://example.com/403.dmg.sha256')

    def test_updater_ssl_context_and_rate_limit_fallback(self):
        import io
        import json
        import ssl
        import urllib.error

        with patch.dict(os.environ, {'SSL_CERT_FILE': '/nonexistent/cacert.pem'}):
            ctx = updater._build_ssl_context()
        self.assertIsInstance(ctx, ssl.SSLContext)
        self.assertGreater(len(ctx.get_ca_certs()), 0)

        class _FakeResp:
            def __init__(self, body=b'', url='', headers=None):
                self._buf = io.BytesIO(body)
                self._url = url
                self.headers = headers or {}

            def read(self, size=-1):
                return self._buf.read(size)

            def geturl(self):
                return self._url

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        seen_contexts = []
        payload = json.dumps([
            {
                'tag_name': 'v4.0.5',
                'draft': False,
                'prerelease': False,
                'assets': [
                    {
                        'name': 'ok-ww-macos-arm64-v4.0.5.dmg',
                        'browser_download_url': 'https://github.com/ok-oldking/ok-wuthering-waves/releases/download/v4.0.5/ok-ww-macos-arm64-v4.0.5.dmg',
                        'size': 2048,
                    },
                ],
            }
        ]).encode('utf-8')

        def _api_ok(req, timeout=None, context=None):
            seen_contexts.append(context)
            return _FakeResp(payload, url=req.full_url)

        with patch.object(updater.urllib.request, 'urlopen', side_effect=_api_ok):
            picked = updater.fetch_latest_macos_release('v4.0.3')
        self.assertIsNotNone(picked)
        self.assertEqual(picked['version'], 'v4.0.5')
        self.assertEqual(len(seen_contexts), 1)
        self.assertIsInstance(seen_contexts[0], ssl.SSLContext)

        def _rate_limited_not_newer(req, timeout=None, context=None):
            if 'api.github.com' in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 403, 'rate limit exceeded', hdrs=None, fp=None)
            if req.full_url.endswith('/releases/latest'):
                self.assertEqual(req.get_method(), 'HEAD')
                self.assertIsInstance(context, ssl.SSLContext)
                return _FakeResp(url='https://github.com/ok-oldking/ok-wuthering-waves/releases/tag/v4.0.3')
            raise AssertionError(f'Unexpected URL: {req.full_url}')

        with patch.object(updater.urllib.request, 'urlopen', side_effect=_rate_limited_not_newer):
            self.assertIsNone(updater.fetch_latest_macos_release('v4.0.3'))

        html = (
            '<a href="/ok-oldking/ok-wuthering-waves/releases/download/v4.0.6/ok-ww-macos-arm64-v4.0.6.dmg">dmg</a>'
            '<a href="/ok-oldking/ok-wuthering-waves/releases/download/v4.0.6/ok-ww-macos-arm64-v4.0.6.dmg.sha256">sha</a>'
        ).encode('utf-8')

        def _rate_limited_newer(req, timeout=None, context=None):
            self.assertIsInstance(context, ssl.SSLContext)
            if 'api.github.com' in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 403, 'rate limit exceeded', hdrs=None, fp=None)
            if req.full_url.endswith('/releases/latest'):
                return _FakeResp(url='https://github.com/ok-oldking/ok-wuthering-waves/releases/tag/v4.0.6')
            if req.full_url.endswith('/releases/expanded_assets/v4.0.6'):
                return _FakeResp(html, url=req.full_url)
            raise AssertionError(f'Unexpected URL: {req.full_url}')

        with patch.object(updater.urllib.request, 'urlopen', side_effect=_rate_limited_newer):
            picked = updater.fetch_latest_macos_release('v4.0.3')
        self.assertIsNotNone(picked)
        self.assertEqual(picked['version'], 'v4.0.6')
        self.assertEqual(picked['dmg_name'], 'ok-ww-macos-arm64-v4.0.6.dmg')
        self.assertEqual(
            picked['dmg_url'],
            'https://github.com/ok-oldking/ok-wuthering-waves/releases/download/v4.0.6/ok-ww-macos-arm64-v4.0.6.dmg',
        )
        self.assertEqual(
            picked['sha256_url'],
            'https://github.com/ok-oldking/ok-wuthering-waves/releases/download/v4.0.6/ok-ww-macos-arm64-v4.0.6.dmg.sha256',
        )

    def test_download_file_with_progress_passes_ssl_context(self):
        import io
        import ssl

        class _FakeResp:
            headers = {'Content-Length': '5'}

            def __init__(self):
                self._buf = io.BytesIO(b'hello')

            def read(self, size=-1):
                return self._buf.read(size)

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        captured = {}

        def _fake_urlopen(req, timeout=None, context=None):
            captured['url'] = req.full_url
            captured['context'] = context
            return _FakeResp()

        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'update.dmg'
            with patch.object(updater.urllib.request, 'urlopen', side_effect=_fake_urlopen):
                out = updater.download_file_with_progress('https://example.com/update.dmg', dst)
            self.assertEqual(out, dst)
            self.assertEqual(dst.read_bytes(), b'hello')
            self.assertIsInstance(captured['context'], ssl.SSLContext)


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


class TestMacOSDMGInstaller(unittest.TestCase):
    def test_is_running_from_dmg_detects_volumes_and_translocation_only(self):
        from src.macos_support import dmg_installer

        self.assertTrue(dmg_installer.is_running_from_dmg('/Volumes/OK-WW 4.0.3/OK-WW.app', check_mount=False))
        self.assertTrue(
            dmg_installer.is_running_from_dmg(
                '/private/var/folders/ab/cd/T/AppTranslocation/1234-UUID/d/OK-WW.app',
                check_mount=False,
            )
        )
        self.assertFalse(dmg_installer.is_running_from_dmg('/Applications/OK-WW.app'))
        self.assertFalse(dmg_installer.is_running_from_dmg(str(Path.home() / 'Applications' / 'OK-WW.app')))
        self.assertFalse(dmg_installer.is_running_from_dmg('/Users/dev/ok-ww/dist/OK-WW.app'))
        self.assertFalse(dmg_installer.is_running_from_dmg(''))
        self.assertFalse(dmg_installer.is_running_from_dmg(None))

    def test_get_dmg_mount_point(self):
        from src.macos_support import dmg_installer

        self.assertEqual(
            dmg_installer.get_dmg_mount_point('/Volumes/OK-WW 4.0.3/OK-WW.app'),
            Path('/Volumes/OK-WW 4.0.3'),
        )
        self.assertIsNone(
            dmg_installer.get_dmg_mount_point('/private/var/folders/ab/cd/T/AppTranslocation/UUID/d/OK-WW.app')
        )
        self.assertIsNone(dmg_installer.get_dmg_mount_point('/Applications/OK-WW.app'))

    def test_choose_install_target_prefers_writable_system_apps_else_user_apps(self):
        from src.macos_support import dmg_installer

        with tempfile.TemporaryDirectory() as tmp:
            sys_apps = Path(tmp) / 'Applications'
            usr_apps = Path(tmp) / 'UserApplications'
            sys_apps.mkdir()

            with patch.object(dmg_installer.os, 'access', return_value=True):
                self.assertEqual(
                    dmg_installer.choose_install_target('OK-WW.app', system_apps=sys_apps, user_apps=usr_apps),
                    sys_apps / 'OK-WW.app',
                )
            with patch.object(dmg_installer.os, 'access', return_value=False):
                self.assertEqual(
                    dmg_installer.choose_install_target('OK-WW.app', system_apps=sys_apps, user_apps=usr_apps),
                    usr_apps / 'OK-WW.app',
                )
            missing_sys = Path(tmp) / 'MissingApplications'
            self.assertEqual(
                dmg_installer.choose_install_target('OK-WW.app', system_apps=missing_sys, user_apps=usr_apps),
                usr_apps / 'OK-WW.app',
            )

    def test_install_bundle_to_applications_atomic_swap_and_rollback(self):
        import shutil
        from src.macos_support import dmg_installer

        with tempfile.TemporaryDirectory() as tmp:
            src_app = Path(tmp) / 'src' / 'OK-WW.app'
            (src_app / 'Contents').mkdir(parents=True)
            (src_app / 'Contents' / 'version.txt').write_text('new-4.0.3', encoding='utf-8')

            apps_dir = Path(tmp) / 'Applications'
            target_app = apps_dir / 'OK-WW.app'
            (target_app / 'Contents').mkdir(parents=True)
            (target_app / 'Contents' / 'version.txt').write_text('old-4.0.2', encoding='utf-8')

            def _fake_copy(src, dst):
                shutil.copytree(src, dst, symlinks=True)

            installed = dmg_installer.install_bundle_to_applications(src_app, target_app, copy_fn=_fake_copy)
            self.assertEqual(installed, target_app)
            self.assertEqual((target_app / 'Contents' / 'version.txt').read_text(encoding='utf-8'), 'new-4.0.3')
            self.assertEqual(sorted(p.name for p in apps_dir.iterdir()), ['OK-WW.app'])

            def _failing_copy(_src, dst):
                Path(dst).mkdir(parents=True, exist_ok=True)
                raise OSError('disk full')

            with self.assertRaises(OSError):
                dmg_installer.install_bundle_to_applications(src_app, target_app, copy_fn=_failing_copy)
            self.assertEqual((target_app / 'Contents' / 'version.txt').read_text(encoding='utf-8'), 'new-4.0.3')
            self.assertEqual(sorted(p.name for p in apps_dir.iterdir()), ['OK-WW.app'])

    def test_build_relaunch_and_eject_script_and_skip_guards(self):
        from src.macos_support import dmg_installer

        script_with_mount = dmg_installer.build_relaunch_and_eject_script(
            Path('/Applications/OK-WW.app'),
            12345,
            dmg_mount=Path('/Volumes/OK-WW 4.0.3'),
        )
        self.assertIn('TARGET=/Applications/OK-WW.app', script_with_mount)
        self.assertIn('/usr/bin/open -n "$TARGET"', script_with_mount)
        self.assertIn('PID=12345', script_with_mount)
        self.assertIn('/usr/bin/hdiutil detach', script_with_mount)
        self.assertIn("'/Volumes/OK-WW 4.0.3'", script_with_mount)

        script_no_mount = dmg_installer.build_relaunch_and_eject_script(
            Path('/Applications/OK-WW.app'),
            12345,
            dmg_mount=None,
        )
        self.assertNotIn('hdiutil detach', script_no_mount)

        with patch.object(dmg_installer.sys, 'platform', 'win32'):
            self.assertFalse(dmg_installer.maybe_install_from_dmg_and_relaunch())
        with patch.object(dmg_installer.sys, 'platform', 'darwin'), \
                patch.dict(os.environ, {'OK_WW_DISABLE_DMG_AUTO_INSTALL': '1'}):
            self.assertFalse(dmg_installer.maybe_install_from_dmg_and_relaunch())

    def test_build_macos_dmg_gemini_layout_helpers(self):
        import importlib.util

        script_path = Path(__file__).resolve().parents[1] / '.github' / 'scripts' / 'build_macos_dmg.py'
        spec = importlib.util.spec_from_file_location('build_macos_dmg_test', script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        self.assertEqual(mod.dmg_volume_name('v4.0.3'), 'OK-WW 4.0.3')
        self.assertEqual(mod.dmg_volume_name('dev-abc12345'), 'OK-WW')

        self.assertEqual(mod.DMG_BG_FILENAME, 'background.tiff')
        self.assertEqual(mod.DMG_ICON_Y, 172)

        applescript = mod.build_finder_applescript('OK-WW 4.0.3')
        self.assertIn('icon size of viewOptions to 128', applescript)
        self.assertIn('.background:background.tiff', applescript)
        self.assertIn('{320, 172}', applescript)
        self.assertNotIn('Applications', applescript)

        ds_cfg = mod.build_dmg_ds_store_config('OK-WW 4.0.3', bg_alias_bytes=b'fake-alias')
        bwsp = ds_cfg['bwsp']
        self.assertFalse(bwsp['ShowToolbar'])
        self.assertFalse(bwsp['ShowSidebar'])
        self.assertFalse(bwsp['ShowPathbar'])
        self.assertFalse(bwsp['ShowStatusBar'])
        self.assertEqual(bwsp['WindowBounds'], '{{200, 120}, {640, 420}}')
        icvp = ds_cfg['icvp']
        self.assertEqual(icvp['backgroundType'], 2)
        self.assertEqual(
            (icvp['backgroundColorRed'], icvp['backgroundColorGreen'], icvp['backgroundColorBlue']),
            (1.0, 1.0, 1.0),
        )
        self.assertEqual(icvp['iconSize'], 128.0)
        self.assertEqual(icvp['backgroundImageAlias'], b'fake-alias')
        self.assertEqual(ds_cfg['icvl'], (b'type', b'icnv'))
        self.assertEqual(ds_cfg['icon_locations']['OK-WW.app'], (320, 172))

        self.assertIn('Double-click to install and open', mod._DMG_BG_OBJC)
        self.assertIn('Installs automatically to Applications', mod._DMG_BG_OBJC)
        self.assertIn('[NSColor whiteColor]', mod._DMG_BG_OBJC)
        self.assertIn('0.24, 0.56, 1.00', mod._DMG_BG_OBJC)

        self.assertIn('site-packages/certifi/cacert.pem', mod._LAUNCHER_C)
        self.assertIn('setenv("SSL_CERT_FILE", cert_file, 0);', mod._LAUNCHER_C)
        self.assertIn('setenv("SSL_CERT_FILE", "/etc/ssl/cert.pem", 0);', mod._LAUNCHER_C)
        script_src = script_path.read_text(encoding='utf-8')
        self.assertIn('"ds-store>=1.3.1"', script_src)
        self.assertIn('"mac-alias>=2.2.2"', script_src)
        self.assertIn('tiffutil', script_src)
        self.assertIn('-cathidpicheck', script_src)
        self.assertIn('ds_store_file = mnt / ".DS_Store"', script_src)
        self.assertIn('assert os.path.isfile(certifi.where())', script_src)
        self.assertIn('assert len(_build_ssl_context().get_ca_certs()) > 0', script_src)


if __name__ == '__main__':
    unittest.main()
