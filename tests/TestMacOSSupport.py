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
        self.assertNotIn('Floating Panel Shortcut', mac_opt.default_config)
        self.assertNotIn('Floating Panel Shortcut', mac_opt.config_type)
        self.assertNotIn('Floating Panel Shortcut', mac_opt.config_description)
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

        vcenter = cfg['template_matching']['vcenter_features']
        hcenter = cfg['template_matching']['hcenter_features']
        self.assertEqual(len(vcenter), len(set(vcenter)))
        self.assertEqual(len(hcenter), len(set(hcenter)))
        for name in macos_support._MACOS_VCENTER_FEATURES:
            self.assertIn(name, vcenter)
        for name in macos_support._MACOS_HCENTER_FEATURES:
            self.assertIn(name, hcenter)
        if sys.platform != 'darwin':
            self.assertNotIn('claim_stamina_sign', app_config.config['template_matching']['vcenter_features'])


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


def _import_stubbed_macos_window_and_capture():
    import importlib
    import numpy as np

    class _ObjcError(Exception):
        pass

    class _FakeNSObject:
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__()

        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

    class _FakeObjc:
        error = _ObjcError
        super = super

        @staticmethod
        def protocolNamed(_name):
            raise _ObjcError('unavailable on non-darwin')

    class _FakeSCContentFilter:
        @classmethod
        def alloc(cls):
            return cls()

        def initWithDesktopIndependentWindow_(self, sc_window):
            self.sc_window = sc_window
            return self

    class _FakeSCStreamConfiguration:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            self.values = {}
            return self

        def __getattr__(self, name):
            if name.startswith('set') and name.endswith('_'):
                return lambda val: self.values.__setitem__(name[3:-1], val)
            raise AttributeError(name)

    class _FakeSCStream:
        created = []

        @classmethod
        def alloc(cls):
            return cls()

        def initWithFilter_configuration_delegate_(self, content_filter, config, delegate):
            self.content_filter = content_filter
            self.config = config
            self.delegate = delegate
            self.stopped = False
            _FakeSCStream.created.append(self)
            return self

        def addStreamOutput_type_sampleHandlerQueue_error_(self, _delegate, _output_type, _queue, _err):
            return True, None

        def startCaptureWithCompletionHandler_(self, handler):
            handler(None)

        def stopCaptureWithCompletionHandler_(self, handler):
            self.stopped = True
            handler(None)

    fake_quartz = types.SimpleNamespace(
        kCVPixelFormatType_32BGRA=0x42475241,
        kCGColorSpaceSRGB='sRGB',
        kCVPixelBufferLock_ReadOnly=1,
        kCGWindowListExcludeDesktopElements=1,
        kCGWindowListOptionOnScreenOnly=2,
        kCGWindowListOptionAll=0,
        kCGNullWindowID=0,
        kCGWindowNumber='kCGWindowNumber',
        kCGWindowOwnerPID='kCGWindowOwnerPID',
        kCGWindowOwnerName='kCGWindowOwnerName',
        kCGWindowName='kCGWindowName',
        kCGWindowBounds='kCGWindowBounds',
        kCGWindowLayer='kCGWindowLayer',
        CGDisplayBounds=lambda _id: types.SimpleNamespace(
            origin=types.SimpleNamespace(x=0.0, y=0.0),
            size=types.SimpleNamespace(width=1470.0, height=956.0),
        ),
        CGMainDisplayID=lambda: 1,
        CGGetActiveDisplayList=lambda *_args: (0, [1], 1),
    )
    fake_appkit = types.SimpleNamespace(NSScreen=types.SimpleNamespace(screens=lambda: []))
    fake_app_services = types.SimpleNamespace()
    fake_core_media = types.SimpleNamespace(CMTimeMake=lambda val, scale: (val, scale))
    fake_foundation = types.SimpleNamespace(NSObject=_FakeNSObject)
    fake_sck = types.SimpleNamespace(
        SCStreamOutputTypeScreen=0,
        SCContentFilter=_FakeSCContentFilter,
        SCStreamConfiguration=_FakeSCStreamConfiguration,
        SCStream=_FakeSCStream,
    )

    stubs = {
        'AppKit': fake_appkit,
        'ApplicationServices': fake_app_services,
        'Quartz': fake_quartz,
        'CoreMedia': fake_core_media,
        'objc': _FakeObjc,
        'ScreenCaptureKit': fake_sck,
        'Foundation': fake_foundation,
    }
    saved_targets = {
        name: sys.modules.pop(name, None)
        for name in ('src.macos_support.macos_window', 'src.macos_support.capture')
    }
    with patch.dict(sys.modules, stubs):
        macos_window = importlib.import_module('src.macos_support.macos_window')
        capture = importlib.import_module('src.macos_support.capture')
    for name, prev in saved_targets.items():
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev
    return macos_window, capture, _FakeSCStream, fake_sck, np


class TestCloudConfigAbsence(unittest.TestCase):
    def test_missing_cloud_game_config_does_not_crash_native_tasks(self):
        from ok import og
        from ok.task.task import BaseTask
        from src import cloud_compat, cloud_input

        gc = Mock()
        gc.get_config.side_effect = RuntimeError('Can not find global config Cloud Game')
        with patch.object(og, 'global_config', gc):
            self.assertFalse(cloud_compat.compat_enabled())
            self.assertFalse(cloud_input._enabled(cloud_input.KEY_HIDE_CURSOR))
            task = Mock()
            self.assertFalse(cloud_input.middle_click_in_place(task))
            task.mouse_down.assert_not_called()

            gc.get_config.reset_mock()
            ww_task = BaseWWTask.__new__(BaseWWTask)
            ww_task.is_browser = lambda: False
            with patch.object(BaseTask, 'back', return_value=True) as super_back:
                self.assertTrue(ww_task.back())
            super_back.assert_called_once()
            gc.get_config.assert_not_called()


class TestNotchedFullscreenAndTitleBarCrop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.macos_window, cls.capture, _, _, cls.np = _import_stubbed_macos_window_and_capture()

    def test_is_fullscreen_for_screens_notched_and_windowed_cases(self):
        fn = self.macos_window._is_fullscreen_for_screens
        # Exact match
        self.assertTrue(fn(0, 0, 1470, 956, [(1470, 956, 0)]))
        # Notched MacBook Air 13.6" (with safe_top and fallback without safe_top)
        self.assertTrue(fn(0, 33, 1470, 923, [(1470, 956, 33)]))
        self.assertTrue(fn(0, 33, 1470, 923, [(1470, 956, 0)]))
        # Notched MacBook Pro 14" and 16"
        self.assertTrue(fn(0, 37, 1512, 945, [(1512, 982, 37)]))
        self.assertTrue(fn(0, 37, 1512, 945, [(1512, 982, 0)]))
        self.assertTrue(fn(0, 37, 1728, 1080, [(1728, 1117, 37)]))
        # Windowed and maximized non-notched displays must stay False
        self.assertFalse(fn(100, 100, 1280, 832, [(1470, 956, 33)]))
        self.assertFalse(fn(100, 100, 640, 448, [(1470, 956, 33)]))
        self.assertFalse(fn(0, 25, 1440, 875, [(1440, 900, 0)]))
        self.assertFalse(fn(0, 25, 1920, 1055, [(1920, 1080, 0)]))

    def test_report_title_bar_pt_ignored_in_fullscreen(self):
        win = self.macos_window.MacHwndWindow.__new__(self.macos_window.MacHwndWindow)
        win.hwnd = 1208
        win.window_width = 1470
        win.window_height = 923
        win.client_width = 1470
        win.client_height = 923
        win.height = 923
        win.title_bar_pt = 0
        win._win_y = 33
        win.frame_aspect_ratio = 0
        win._detected_title_bar_map = {}

        win.is_fullscreen = True
        win.report_title_bar_pt(32)
        self.assertEqual(win.title_bar_pt, 0)
        self.assertEqual(win._detected_title_bar_map, {})

        win.is_fullscreen = False
        win.report_title_bar_pt(32)
        self.assertEqual(win.title_bar_pt, 32)
        self.assertEqual(win._detected_title_bar_map[(1208, 1470, 923)], 32)

    def test_should_accept_detected_title_bar(self):
        fn = self.capture._should_accept_detected_title_bar
        # Reject false-positive crops on already-valid borderless/fullscreen frames
        self.assertFalse(fn(2560, 1607, 56, configured='16:10'))
        self.assertFalse(fn(2560, 1607, 56, configured='Auto'))
        self.assertFalse(fn(2560, 1600, 47, configured='16:10'))
        # Accept genuine macOS windowed title bars
        self.assertTrue(fn(1280, 896, 64, configured='16:10'))
        self.assertTrue(fn(1280, 896, 64, configured='Auto'))
        self.assertTrue(fn(2560, 1664, 64, configured='16:10'))
        self.assertTrue(fn(1280, 748, 28, configured='16:9'))
        self.assertTrue(fn(1280, 748, 28, configured='Auto'))

    def test_crop_frame_for_window_skips_false_crop_and_aligns_windowed_crop(self):
        np = self.np
        gc_16_10 = types.SimpleNamespace(get_config=lambda name: {'Screen Aspect Ratio': '16:10'} if name == 'macOS Config' else {})

        # Synthetic 2560x1607 frame with dark 56px top band that triggers detect_title_bar_px
        fs_frame = np.full((1607, 2560, 3), 200, dtype=np.uint8)
        fs_frame[:56, :] = 30
        for is_fs in (True, False):
            win = types.SimpleNamespace(
                is_fullscreen=is_fs,
                window_width=1470,
                window_height=923,
                title_bar_pt=0,
                scaling=2.0,
                global_config=gc_16_10,
                report_title_bar_pt=Mock(),
            )
            out = self.capture._crop_frame_for_window(fs_frame, win)
            self.assertEqual(out.shape, (1607, 2560, 3))
            win.report_title_bar_pt.assert_not_called()

        # Synthetic windowed 1280x896 (logical 640x448 @2x) with 64px title bar
        win_frame = np.full((896, 1280, 3), 200, dtype=np.uint8)
        win_frame[:64, :] = 30
        win = types.SimpleNamespace(
            is_fullscreen=False,
            window_width=640,
            window_height=448,
            title_bar_pt=0,
            scaling=2.0,
            global_config=gc_16_10,
            report_title_bar_pt=Mock(),
        )
        out = self.capture._crop_frame_for_window(win_frame, win)
        self.assertEqual(out.shape, (832, 1280, 3))
        win.report_title_bar_pt.assert_called_once_with(32)


class TestSCKStreamStability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.capture, cls.fake_stream_cls, cls.fake_sck, _ = _import_stubbed_macos_window_and_capture()

    def setUp(self):
        self.fake_stream_cls.created.clear()

    def _make_method(self, hwnd, width, height):
        hwnd_win = types.SimpleNamespace(hwnd=hwnd, window_width=width, window_height=height, scaling=2.0)
        method = self.capture.MacSCKCaptureMethod(hwnd_win)
        method._dispatch_queue = object()
        return method, hwnd_win

    def test_ensure_stream_rejects_tiny_window_and_debounces_resizes(self):
        method, hwnd_win = self._make_method(1208, 143, 90)
        with patch.object(self.capture, 'ScreenCaptureKit', self.fake_sck), \
                patch.object(method, '_find_sc_window') as find_win:
            self.assertFalse(method._ensure_stream())
            find_win.assert_not_called()

        # Logical window looks large, but SCWindow.frame() shrank mid-animation
        hwnd_win.window_width, hwnd_win.window_height = 1470, 923
        tiny_sc_win = types.SimpleNamespace(frame=lambda: types.SimpleNamespace(size=types.SimpleNamespace(width=143, height=90)))
        with patch.object(self.capture, 'ScreenCaptureKit', self.fake_sck), \
                patch.object(method, '_find_sc_window', return_value=tiny_sc_win):
            self.assertFalse(method._ensure_stream())
            self.assertIsNone(method._stream)

        # Start real stream at 1470x923
        sc_win_1470 = types.SimpleNamespace(frame=lambda: types.SimpleNamespace(size=types.SimpleNamespace(width=1470, height=923)))
        with patch.object(self.capture, 'ScreenCaptureKit', self.fake_sck), \
                patch.object(method, '_find_sc_window', return_value=sc_win_1470), \
                patch.object(method, '_stop_stream', wraps=method._stop_stream) as stop_spy, \
                patch.object(self.capture.time, 'monotonic', side_effect=[10.0, 10.2, 10.4, 11.0, 11.6]):
            self.assertTrue(method._ensure_stream())
            self.assertEqual(method._stream_size, (1470, 923))
            initial_stream = method._stream
            stop_spy.reset_mock()

            # Transient animation sizes within < 0.5s keep the existing stream
            for w, h in ((1149, 722), (689, 433), (909, 571)):
                hwnd_win.window_width, hwnd_win.window_height = w, h
                self.assertTrue(method._ensure_stream())
                self.assertIs(method._stream, initial_stream)
            stop_spy.assert_not_called()

            # Settled valid resize: first sighting starts timer (t=11.0), second after >=0.5s restarts ONCE (t=11.6)
            sc_win_640 = types.SimpleNamespace(frame=lambda: types.SimpleNamespace(size=types.SimpleNamespace(width=640, height=448)))
            with patch.object(method, '_find_sc_window', return_value=sc_win_640):
                hwnd_win.window_width, hwnd_win.window_height = 640, 448
                self.assertTrue(method._ensure_stream())
                self.assertIs(method._stream, initial_stream)
                stop_spy.assert_not_called()

                self.assertTrue(method._ensure_stream())
                stop_spy.assert_called_once()
                self.assertIsNot(method._stream, initial_stream)
                self.assertEqual(method._stream_size, (640, 448))


class TestGlobalShortcutAndActivationPolicy(unittest.TestCase):
    def tearDown(self):
        macos_support.unregister_macos_shortcut('trigger_task_test')
        liquid_glass.reset_cached_activation_policy()

    def test_custom_flags_match_checks_all_four_modifiers_strictly(self):
        mod_bits = {'option': 1 << 19, 'control': 1 << 18, 'shift': 1 << 17, 'command': 1 << 20}
        mask = mod_bits['option'] | mod_bits['control'] | mod_bits['shift'] | mod_bits['command']

        combo = mod_bits['control'] | mod_bits['option'] | mod_bits['command']
        self.assertTrue(
            macos_support._mac_custom_flags_match(
                {'control', 'option', 'command'}, combo | 0x0100, flags_mask=mask, mod_bits=mod_bits
            )
        )
        # Missing or extra modifier must not match
        self.assertFalse(
            macos_support._mac_custom_flags_match(
                {'control', 'option', 'command'}, combo | mod_bits['shift'], flags_mask=mask, mod_bits=mod_bits
            )
        )
        self.assertFalse(
            macos_support._mac_custom_flags_match(
                {'control', 'option', 'command'}, mod_bits['option'] | mod_bits['command'], flags_mask=mask, mod_bits=mod_bits
            )
        )
        self.assertFalse(macos_support._mac_custom_flags_match({'option'}, 0, flags_mask=mask, mod_bits=mod_bits))

    def test_register_macos_shortcut_prefers_carbon_and_falls_back_to_nsevent(self):
        cb = MagicMock()
        with patch.object(macos_support, '_register_carbon_hotkey', return_value=object()) as mock_reg, \
                patch.object(macos_support, '_unregister_carbon_hotkey') as mock_unreg:
            backend = macos_support.register_macos_shortcut(
                'trigger_task_test', 0x12, ('control', 'option', 'command'), cb
            )
            self.assertEqual(backend, 'carbon')
            mock_reg.assert_called_once()
            macos_support.unregister_macos_shortcut('trigger_task_test')
            mock_unreg.assert_called_once()

        fake_appkit = types.SimpleNamespace(
            NSEventModifierFlagOption=1 << 19,
            NSEventModifierFlagControl=1 << 18,
            NSEventModifierFlagShift=1 << 17,
            NSEventModifierFlagCommand=1 << 20,
            NSEventModifierFlagDeviceIndependentFlagsMask=0xFFFF0000,
        )
        want_flags = (
            fake_appkit.NSEventModifierFlagControl
            | fake_appkit.NSEventModifierFlagOption
            | fake_appkit.NSEventModifierFlagCommand
        )
        with patch.object(macos_support, '_register_carbon_hotkey', return_value=None), \
                patch.object(macos_support, 'ensure_cocoa_hotkey_monitor'), \
                patch.dict('sys.modules', {'AppKit': fake_appkit}):
            backend = macos_support.register_macos_shortcut(
                'trigger_task_test', 0x12, ('control', 'option', 'command'), cb
            )
            self.assertEqual(backend, 'nsevent')

            matching_ev = types.SimpleNamespace(keyCode=lambda: 0x12, modifierFlags=lambda: want_flags)
            self.assertTrue(macos_support._handle_cocoa_keydown(matching_ev))
            cb.assert_called_once()

            cb.reset_mock()
            extra_shift_ev = types.SimpleNamespace(
                keyCode=lambda: 0x12,
                modifierFlags=lambda: want_flags | fake_appkit.NSEventModifierFlagShift,
            )
            self.assertFalse(macos_support._handle_cocoa_keydown(extra_shift_ev))
            cb.assert_not_called()

            macos_support.unregister_macos_shortcut('trigger_task_test')
            self.assertFalse(macos_support._handle_cocoa_keydown(matching_ev))
            cb.assert_not_called()

    def test_set_macos_activation_policy_deduplicates_transitions(self):
        ns_app = MagicMock()
        fake_appkit = types.SimpleNamespace(
            NSApplication=types.SimpleNamespace(sharedApplication=MagicMock(return_value=ns_app)),
            NSApplicationActivationPolicyRegular=0,
            NSApplicationActivationPolicyAccessory=1,
        )
        with patch.object(liquid_glass.sys, 'platform', 'darwin'), \
                patch.dict('sys.modules', {'AppKit': fake_appkit}):
            liquid_glass.reset_cached_activation_policy()
            self.assertTrue(liquid_glass.set_macos_activation_policy(accessory=True))
            self.assertTrue(liquid_glass.set_macos_activation_policy(accessory=True))
            ns_app.setActivationPolicy_.assert_called_once_with(1)
            self.assertTrue(liquid_glass.set_macos_activation_policy(accessory=False))
            self.assertEqual(ns_app.setActivationPolicy_.call_count, 2)
            ns_app.setActivationPolicy_.assert_called_with(0)


class TestMacOSTriggerShortcuts(unittest.TestCase):
    def test_slot_table_and_badges_match_macos_ansi_order(self):
        from src.macos_support import trigger_shortcuts as ts

        self.assertEqual(ts.TRIGGER_SHORTCUT_MODIFIERS, ('control', 'option', 'command'))
        self.assertIs(ts.ON_DEMAND_SHORTCUT_SLOTS, ts.TRIGGER_SHORTCUT_SLOTS)
        expected_keycodes = [0x12, 0x13, 0x14, 0x15, 0x17, 0x16, 0x1A, 0x1C, 0x19, 0x1D]
        expected_badges = ['⌃⌥⌘1', '⌃⌥⌘2', '⌃⌥⌘3', '⌃⌥⌘4', '⌃⌥⌘5', '⌃⌥⌘6', '⌃⌥⌘7', '⌃⌥⌘8', '⌃⌥⌘9', '⌃⌥⌘0']
        self.assertEqual(len(ts.TRIGGER_SHORTCUT_SLOTS), 10)
        for i, (slot_idx, name, badge, kc) in enumerate(ts.TRIGGER_SHORTCUT_SLOTS):
            self.assertEqual(slot_idx, i)
            self.assertEqual(name, f'on_demand_task_{i + 1}')
            self.assertEqual(badge, expected_badges[i])
            self.assertEqual(kc, expected_keycodes[i])
            self.assertEqual(ts.trigger_shortcut_badge(i), expected_badges[i])
            self.assertEqual(ts.on_demand_shortcut_badge(i), expected_badges[i])
        self.assertEqual(ts.trigger_shortcut_badge(-1), '')
        self.assertEqual(ts.trigger_shortcut_badge(10), '')

    def test_register_toggle_notify_and_dispose_on_demand_tasks(self):
        from PySide6.QtWidgets import QApplication
        from ok import og
        from src.macos_support import trigger_shortcuts as ts

        QApplication.instance() or QApplication([])

        onetime = []
        for i in range(10):
            t = MagicMock()
            t.name = f'Daily {i + 1}'
            t.visible = True
            t.enabled = False
            t.paused = False
            t.first_run_alert = None
            t.config = {}
            onetime.append(t)

        triggers = [MagicMock(name=f'Trigger {i + 1}', visible=True, enabled=False) for i in range(3)]
        executor = MagicMock(onetime_tasks=onetime, trigger_tasks=triggers, paused=True)
        notif_mgr = MagicMock()
        fake_app = types.SimpleNamespace(start_controller=MagicMock())
        mw = MagicMock(executor=executor, app=fake_app, notification_manager=notif_mgr)
        mw.isMinimized.return_value = False

        def _fake_start(task, _parent):
            if task.first_run_alert and not task.config.get('_first_run_alert'):
                return  # simulate user clicking Cancel
            task.enabled = True
            task.paused = False

        def _fake_stop(task):
            task.enabled = False
            task.paused = False

        mock_start = MagicMock(side_effect=_fake_start)
        mock_stop = MagicMock(side_effect=_fake_stop)
        fake_tp = types.SimpleNamespace(
            visible_tasks=lambda ex, _tm=None: (list(ex.onetime_tasks), list(ex.trigger_tasks)),
            task_active=lambda task: bool(task.enabled is True and task.paused is not True),
            start_task=mock_start,
            stop_task=mock_stop,
            display_name=lambda task: task.name,
        )

        with patch('src.macos_support.register_macos_shortcut', return_value='carbon') as mock_reg, \
                patch('src.macos_support.unregister_macos_shortcut') as mock_unreg, \
                patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}), \
                patch.multiple(og, executor=executor, device_manager=None, app=fake_app, task_manager=None), \
                patch.object(ts, 'get_ui_locale_name', return_value='zh_TW'):
            ctrl = ts.install_macos_trigger_shortcuts(mw)
            self.assertIsNotNone(ctrl)
            self.assertEqual(mock_reg.call_count, 10)
            for i, (_slot, name, _badge, kc) in enumerate(ts.TRIGGER_SHORTCUT_SLOTS):
                call_args = mock_reg.call_args_list[i].args
                self.assertEqual(call_args[:3], (name, kc, ('control', 'option', 'command')))

            # Slot 0 idle -> starts onetime[0] + zh_TW '已開始' notification
            self.assertTrue(ctrl.toggle_slot(0))
            mock_start.assert_called_with(onetime[0], mw)
            self.assertTrue(onetime[0].enabled)
            notif_mgr.notify_system.assert_called_with('Daily 1（⌃⌥⌘1）', '已開始', error=False, tray=True)

            # Slot 0 active -> stops onetime[0] + zh_CN '已停止' notification
            mock_stop.reset_mock()
            notif_mgr.notify_system.reset_mock()
            with patch.object(ts, 'get_ui_locale_name', return_value='zh_CN'):
                self.assertTrue(ctrl.toggle_slot(0))
            mock_stop.assert_called_with(onetime[0])
            self.assertFalse(onetime[0].enabled)
            notif_mgr.notify_system.assert_called_with('Daily 1（⌃⌥⌘1）', '已停止', error=False, tray=True)

            # Slot 1 paused -> resumes onetime[1] + en_US 'Resumed' notification
            onetime[1].enabled = True
            onetime[1].paused = True
            mock_start.reset_mock()
            notif_mgr.notify_system.reset_mock()
            with patch.object(ts, 'get_ui_locale_name', return_value='en_US'):
                self.assertTrue(ctrl.toggle_slot(1))
            mock_start.assert_called_with(onetime[1], mw)
            self.assertFalse(onetime[1].paused)
            notif_mgr.notify_system.assert_called_with('Daily 2 (⌃⌥⌘2)', 'Resumed', error=False, tray=True)

            # Slot 2 with unacknowledged first_run_alert -> brings window to front; cancel returns False without notify
            onetime[2].first_run_alert = 'Confirm?'
            onetime[2].config = {}
            mw.show.reset_mock()
            mw.bring_to_front.reset_mock()
            notif_mgr.notify_system.reset_mock()
            self.assertFalse(ctrl.toggle_slot(2))
            mw.show.assert_called_once()
            mw.bring_to_front.assert_called_once()
            notif_mgr.notify_system.assert_not_called()

            # Fewer on-demand tasks than slots -> ignores trigger_tasks and returns False
            mock_start.reset_mock()
            mock_stop.reset_mock()
            notif_mgr.notify_system.reset_mock()
            executor.onetime_tasks = onetime[:2]
            self.assertFalse(ctrl.toggle_slot(2))
            mock_start.assert_not_called()
            mock_stop.assert_not_called()
            notif_mgr.notify_system.assert_not_called()
            for trig in triggers:
                self.assertFalse(trig.enabled)

            # Dispose unregisters all 10 shortcuts idempotently
            ctrl.dispose()
            self.assertEqual(mock_unreg.call_count, 10)
            unreg_names = [c.args[0] for c in mock_unreg.call_args_list]
            self.assertEqual(unreg_names, [slot[1] for slot in ts.TRIGGER_SHORTCUT_SLOTS])
            ctrl.dispose()
            self.assertEqual(mock_unreg.call_count, 10)

    def test_on_demand_shortcut_notification_resolution_and_fallbacks(self):
        from PySide6.QtWidgets import QApplication, QWidget
        from ok import og
        from src.macos_support import notifications, trigger_shortcuts as ts

        QApplication.instance() or QApplication([])

        task = MagicMock()
        task.name = 'Daily Task'
        task.visible = True
        task.enabled = False
        task.paused = False
        task.first_run_alert = None
        task.config = {}

        executor = MagicMock(onetime_tasks=[task], trigger_tasks=[])

        def _fake_start(t, _parent):
            t.enabled = True
            t.paused = False

        def _fake_stop(t):
            t.enabled = False
            t.paused = False

        fake_tp = types.SimpleNamespace(
            visible_tasks=lambda ex, _tm=None: (list(ex.onetime_tasks), []),
            task_active=lambda t: bool(t.enabled is True and t.paused is not True),
            start_task=MagicMock(side_effect=_fake_start),
            stop_task=MagicMock(side_effect=_fake_stop),
            display_name=lambda t: t.name,
        )

        mw_notif = MagicMock()
        app_notif = MagicMock()
        fake_app = types.SimpleNamespace(start_controller=MagicMock(), notification_manager=app_notif)

        with patch('src.macos_support.register_macos_shortcut', return_value='carbon'), \
                patch('src.macos_support.unregister_macos_shortcut'), \
                patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}), \
                patch.multiple(og, executor=executor, device_manager=None, app=fake_app, task_manager=None), \
                patch.object(ts, 'get_ui_locale_name', return_value='en_US'), \
                patch.object(notifications.MacOSSystemNotifier, 'show', return_value=True) as mock_fallback_show, \
                patch('ok.ui.qt.kit.feedback.show_toast') as mock_toast:
            # 1) mw.notification_manager takes precedence over app.notification_manager
            mw = MagicMock(executor=executor, app=fake_app, notification_manager=mw_notif)
            ctrl = ts.install_macos_trigger_shortcuts(mw)
            self.assertTrue(ctrl.toggle_slot(0))
            mw_notif.notify_system.assert_called_once_with('Daily Task (⌃⌥⌘1)', 'Started', error=False, tray=True)
            app_notif.notify_system.assert_not_called()
            mock_fallback_show.assert_not_called()
            mock_toast.assert_not_called()

            # 2) Falls back to app.notification_manager when mw.notification_manager is None
            mw.notification_manager = None
            mw_notif.notify_system.reset_mock()
            self.assertTrue(ctrl.toggle_slot(0))
            mw_notif.notify_system.assert_not_called()
            app_notif.notify_system.assert_called_once_with('Daily Task (⌃⌥⌘1)', 'Stopped', error=False, tray=True)
            mock_fallback_show.assert_not_called()

            # 3) Falls back to MacOSSystemNotifier.show when both notification managers are None
            fake_app.notification_manager = None
            app_notif.notify_system.reset_mock()
            self.assertTrue(ctrl.toggle_slot(0))
            app_notif.notify_system.assert_not_called()
            mock_fallback_show.assert_called_once_with('Daily Task (⌃⌥⌘1)', 'Started', error=False)
            ctrl.dispose()

            # 4) Shows in-app toast when main_window is a visible QWidget (and skips when hidden)
            widget = QWidget()
            self.addCleanup(widget.deleteLater)
            widget.executor = executor
            widget.app = fake_app
            widget.notification_manager = mw_notif
            mw_notif.notify_system.reset_mock()
            ctrl_w = ts.install_macos_trigger_shortcuts(widget)
            # Hidden widget: no toast
            task.enabled = False
            self.assertTrue(ctrl_w.toggle_slot(0))
            mock_toast.assert_not_called()
            # Visible widget: shows warning toast on stop and success toast on start
            widget.show()
            QApplication.processEvents()
            self.assertTrue(ctrl_w.toggle_slot(0))
            mock_toast.assert_called_with(widget.window(), 'Stopped', 'Daily Task (⌃⌥⌘1)', 'warning', duration=4000)
            mock_toast.reset_mock()
            self.assertTrue(ctrl_w.toggle_slot(0))
            mock_toast.assert_called_with(widget.window(), 'Started', 'Daily Task (⌃⌥⌘1)', 'success', duration=4000)
            ctrl_w.dispose()


class TestMacOSDockAndWindowLifecycle(unittest.TestCase):
    def test_tray_menu_hides_icon_attaches_dock_menu_and_omits_floating_item(self):
        from PySide6.QtWidgets import QApplication, QMainWindow
        import src.macos_support.tray_menu as tm

        QApplication.instance() or QApplication([])
        mw = QMainWindow()
        self.addCleanup(mw.deleteLater)
        mw.executor = MagicMock(onetime_tasks=[], current_task=None)
        tray_mock = MagicMock()
        mw.tray = tray_mock

        class _FakeNSMenuItem:
            def __init__(self, title='', sep=False):
                self.title = title
                self.sep = sep
                self.enabled = True
                self.tag = None
                self.target = None
                self.action = None
                self.submenu = None
                self.state = 0

            @classmethod
            def separatorItem(cls):
                return cls(sep=True)

            @classmethod
            def alloc(cls):
                return cls()

            def initWithTitle_action_keyEquivalent_(self, title, _action, _equiv):
                self.title = title
                return self

            def setSubmenu_(self, sub):
                self.submenu = sub

            def setTag_(self, tag):
                self.tag = tag

            def setTarget_(self, target):
                self.target = target

            def setAction_(self, action):
                self.action = action

            def setEnabled_(self, enabled):
                self.enabled = enabled

            def setState_(self, state):
                self.state = state

        class _FakeNSMenu:
            def __init__(self):
                self.title = ''
                self.items = []
                self.delegate = None
                self.autoenables = True

            @classmethod
            def alloc(cls):
                return cls()

            def initWithTitle_(self, title):
                self.title = title
                return self

            def setAutoenablesItems_(self, val):
                self.autoenables = val

            def setDelegate_(self, dlg):
                self.delegate = dlg

            def removeAllItems(self):
                self.items.clear()

            def addItem_(self, item):
                self.items.append(item)

        class _FakeDelegate:
            def __init__(self):
                self._dock_menu = None

            def respondsToSelector_(self, sel):
                return sel in ('setDockMenu:', 'dockMenu')

            def setDockMenu_(self, menu):
                self._dock_menu = menu

            def dockMenu(self):
                return self._dock_menu

        class _FakeBridge:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

        delegate = _FakeDelegate()
        fake_ns_app = MagicMock(delegate=MagicMock(return_value=delegate))
        fake_appkit = types.SimpleNamespace(
            NSApplication=types.SimpleNamespace(sharedApplication=MagicMock(return_value=fake_ns_app)),
            NSMenu=_FakeNSMenu,
            NSMenuItem=_FakeNSMenuItem,
            NSControlStateValueOn=1,
        )
        env_without_offscreen = {k: v for k, v in os.environ.items() if k != 'QT_QPA_PLATFORM'}
        with patch.dict('os.environ', env_without_offscreen, clear=True), \
                patch.dict('sys.modules', {'AppKit': fake_appkit}), \
                patch.object(tm.sys, 'platform', 'darwin'), \
                patch.object(tm, '_get_dock_menu_bridge_class', return_value=_FakeBridge), \
                patch('src.macos_support.tray_menu.get_ui_locale_name', return_value='en_US'), \
                patch('src.macos_support.tray_menu.collect_on_demand_tasks', return_value=[]):
            tray_ctrl = tm.install_macos_tray_menu(mw)
            self.assertIsNotNone(tray_ctrl)
            tray_mock.hide.assert_called_once()
            tray_mock.setVisible.assert_called_once_with(False)

            acts = [a for a in tray_ctrl.menu.actions() if not a.isSeparator()]
            texts = [a.text() for a in acts]
            self.assertNotIn('OK-WW', texts)
            self.assertNotIn('Exit', texts)
            self.assertFalse(any('Floating' in t for t in texts))
            self.assertIn('Show OK-WW', texts)
            self.assertIn('Check Permissions…', texts)
            self.assertLess(texts.index('Show OK-WW'), texts.index('Check Permissions…'))

            ns_menu = delegate.dockMenu()
            self.assertIsNotNone(ns_menu)
            self.assertEqual([it.title for it in ns_menu.items if not it.sep], texts)

            by_text = {a.text(): a for a in acts}
            with patch.object(mw, 'show') as mock_show, \
                    patch.object(mw, 'raise_') as mock_raise, \
                    patch.object(mw, 'activateWindow') as mock_activate:
                by_text['Show OK-WW'].trigger()
                mock_show.assert_called_once()
                mock_raise.assert_called_once()
                mock_activate.assert_called_once()

            tray_ctrl.dispose()
            self.assertIsNone(delegate.dockMenu())

    def test_menu_bar_window_menu_omits_toggle_floating_panel(self):
        from PySide6.QtWidgets import QApplication, QMainWindow, QMenuBar
        from src.macos_support.menu_bar import MacOSMenuBarController

        QApplication.instance() or QApplication([])
        mw = QMainWindow()
        self.addCleanup(mw.deleteLater)
        mb = QMenuBar()
        with patch('src.macos_support.menu_bar.get_ui_locale_name', return_value='en_US'):
            ctrl = MacOSMenuBarController(mw, menu_bar=mb)
            win_texts = [a.text() for a in ctrl._window_menu.actions() if not a.isSeparator()]
            self.assertFalse(any('Floating' in t for t in win_texts))
            self.assertIn('Bring OK-WW to Front', win_texts)

    def test_toolbar_has_no_floating_button_and_tasks_page_shows_trigger_badges(self):
        import ok.ui.qt.kit.navigation as real_nav_mod
        from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget

        orig_real_nav_init = real_nav_mod.NavigationView.__init__
        QApplication.instance() or QApplication([])

        class DummyMW(QWidget):
            def __init__(self):
                super().__init__()
                self.title_bar = QWidget(self)
                self.title_bar.setLayout(QHBoxLayout(self.title_bar))
                self.navigation = None
                self.run_bar = None
                self.ok_config = {}
                self.tray = None

            def apply_navigation_state(self):
                pass

            def switch_to(self, _w):
                pass

            def set_window_size(self, *args):
                pass

            def update_ok_config(self):
                pass

        onetime_tasks = [MagicMock(name=f'd{i}', enabled=False) for i in range(11)]
        onetime_tasks[2].enabled = True  # active task must keep its status pill
        trigger_tasks = [MagicMock(name=f't{i}', enabled=False) for i in range(3)]
        rows = {}
        for i, t in enumerate(onetime_tasks):
            btn = MagicMock()
            btn.toolTip.return_value = 'Start'
            pill = MagicMock()
            pill.toolTip.return_value = 'Running' if i == 2 else ''
            rows[t] = types.SimpleNamespace(
                task=t, is_trigger=False, status_pill=pill, action_button=btn, _name=f'Daily {i + 1}',
            )
        for i, t in enumerate(trigger_tasks):
            sw = MagicMock()
            sw.toolTip.return_value = f'Trigger {i + 1}'
            rows[t] = types.SimpleNamespace(
                task=t, is_trigger=True, status_pill=MagicMock(), switch=sw, _name=f'Trigger {i + 1}',
            )

        class DummyTP:
            def __init__(self):
                self.onetime_tasks = onetime_tasks
                self.trigger_tasks = trigger_tasks
                self.rows = rows

            def window(self):
                return None

            def layout(self):
                return None

            def width(self):
                return 800

            def refresh_tasks(self):
                pass

            def select_task(self, _t=None):
                pass

            def resizeEvent(self, _e=None):
                pass

            def showEvent(self, _e=None):
                pass

        fake_mw_mod = types.SimpleNamespace(MainWindow=DummyMW)
        fake_tp_mod = types.SimpleNamespace(TasksPage=DummyTP, start_pending=lambda _t: False)
        fake_nav_cls = type('DummyNav', (), {
            '__init__': lambda self, parent=None: None,
            'add_section': lambda self, key, title=None: None,
            'add_item': lambda self, key, text, icon=None, section=None, bottom=False: None,
        })
        fake_nav_mod = types.SimpleNamespace(NavigationView=fake_nav_cls, EXPANDED_WIDTH=200, SIDEBAR_PADDING=8)
        fake_sched_mod = types.SimpleNamespace(resolve_current_schedule_task=None)
        shortcut_mock = MagicMock()
        with patch.dict('sys.modules', {
            'ok.ui.qt.MainWindow': fake_mw_mod,
            'ok.ui.qt.tasks.tasks_page': fake_tp_mod,
            'ok.ui.qt.kit.navigation': fake_nav_mod,
            'ok.ui.qt.tasks.schedule_index_sync': fake_sched_mod,
        }), patch('src.macos_support.qt_ui.ok_theme', MagicMock(), create=True), \
                patch('src.macos_support.ensure_cocoa_hotkey_monitor'), \
                patch('src.macos_support.trigger_shortcuts.install_macos_trigger_shortcuts', return_value=shortcut_mock), \
                patch('src.macos_support.menu_bar.install_macos_menu_bar', return_value=None), \
                patch('src.macos_support.tray_menu.install_macos_tray_menu', return_value=None), \
                patch('PySide6.QtCore.QTimer.singleShot'):
            qt_ui._patch_navigation_and_main_window()
            mw = DummyMW()
            self.addCleanup(mw.deleteLater)
            self.assertIsNone(mw.title_bar.findChild(QPushButton, 'macFloatingSwitchBtn'))
            self.assertIs(mw._macos_trigger_shortcuts, shortcut_mock)

            tp = DummyTP()
            tp.refresh_tasks()
            rows[onetime_tasks[0]].status_pill.setText.assert_called_with('⌃⌥⌘1')
            rows[onetime_tasks[0]].status_pill.setVisible.assert_called_with(True)
            rows[onetime_tasks[0]].action_button.setToolTip.assert_called_with('Start (⌃⌥⌘1)')
            # Active task keeps its status pill text and only appends badge to tooltip
            rows[onetime_tasks[2]].status_pill.setText.assert_not_called()
            rows[onetime_tasks[2]].status_pill.setToolTip.assert_called_with('Running (⌃⌥⌘3)')
            rows[onetime_tasks[9]].status_pill.setText.assert_called_with('⌃⌥⌘0')
            rows[onetime_tasks[9]].status_pill.setVisible.assert_called_with(True)
            rows[onetime_tasks[10]].status_pill.setVisible.assert_called_with(False)
            for t in trigger_tasks:
                rows[t].status_pill.setText.assert_not_called()
                rows[t].status_pill.setVisible.assert_called_with(False)

        self.assertIs(real_nav_mod.NavigationView.__init__, orig_real_nav_init)

    def test_window_close_activate_do_show_main_and_quit_lifecycle(self):
        import threading
        import ok as ok_pkg
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from ok import og

        qapp = QApplication.instance() or QApplication([])
        prev_filter = qt_ui._MACOS_QUIT_EVENT_FILTER
        prev_mw = qt_ui._MACOS_ACTIVE_MAIN_WINDOW
        orig_do_show_main = ok_pkg.App.do_show_main
        orig_app_quit_attr = ok_pkg.App.quit

        def _cleanup():
            flt_now = qt_ui._MACOS_QUIT_EVENT_FILTER
            if flt_now is not None and flt_now is not prev_filter:
                try:
                    qapp.removeEventFilter(flt_now)
                except Exception:
                    pass
                try:
                    flt_now.deleteLater()
                except Exception:
                    pass
            qt_ui._MACOS_QUIT_EVENT_FILTER = prev_filter
            qt_ui._MACOS_ACTIVE_MAIN_WINDOW = prev_mw
            ok_pkg.App.do_show_main = orig_do_show_main
            ok_pkg.App.quit = orig_app_quit_attr

        self.addCleanup(_cleanup)
        qt_ui._MACOS_QUIT_EVENT_FILTER = None

        # 1) Red-button close hides Full Window and keeps Regular Dock policy
        mw = MagicMock()
        shortcut_ctrl = MagicMock()
        tray_ctrl = MagicMock()
        perm_dlg = MagicMock()
        upd_dlg = MagicMock()
        tray = MagicMock()
        executor = MagicMock()
        exit_event = threading.Event()
        ok_app = MagicMock(exit_event=exit_event)
        mw.app = ok_app
        mw.exit_event = exit_event
        mw.executor = executor
        mw._macos_trigger_shortcuts = shortcut_ctrl
        mw._macos_tray_controller = tray_ctrl
        mw._macos_permissions_dialog = perm_dlg
        mw._macos_update_dialog = upd_dlg
        mw.tray = tray
        mw.shown = True
        mw.isVisible.return_value = False
        mw.isMinimized.return_value = False
        mw.__dict__['_macos_full_quit_done'] = False

        orig_close = MagicMock()
        ev = MagicMock()
        with patch.object(liquid_glass, 'set_macos_activation_policy') as mock_pol:
            qt_ui.handle_macos_main_window_close(mw, ev, orig_close)
        ev.ignore.assert_called_once()
        mw.hide.assert_called_once()
        mock_pol.assert_called_once_with(accessory=False)
        shortcut_ctrl.dispose.assert_not_called()
        orig_close.assert_not_called()

        # 2) ApplicationActivate reopens hidden/minimized MainWindow
        ns_app = MagicMock()
        fake_appkit = types.SimpleNamespace(
            NSApplication=types.SimpleNamespace(sharedApplication=MagicMock(return_value=ns_app)),
        )
        with patch.dict('sys.modules', {'AppKit': fake_appkit}), \
                patch.object(liquid_glass, 'set_macos_activation_policy') as mock_pol:
            flt = qt_ui.install_macos_quit_event_filter(mw)
            mw._macos_permissions_dialog = None
            mw._macos_update_dialog = None
            flt.eventFilter(qapp, QEvent(QEvent.Type.ApplicationActivate))
        mw.show.assert_called()
        mw.bring_to_front.assert_called()
        mock_pol.assert_called_with(accessory=False)
        mw._macos_permissions_dialog = perm_dlg
        mw._macos_update_dialog = upd_dlg

        # 3) do_show_main activates Full Window on launch
        class DummyMW:
            def closeEvent(self, _e):
                pass

            def showEvent(self, _e):
                pass

            def dispose(self):
                pass

            def bring_to_front(self):
                pass

        launch_mw = MagicMock()
        fake_launch_app = types.SimpleNamespace(main_window=launch_mw, exit_event=exit_event, _close_device_manager=MagicMock())
        ok_pkg.App.do_show_main = MagicMock(return_value='shown')
        ok_pkg.App.quit = MagicMock()
        with patch.dict('sys.modules', {'ok.ui.qt.MainWindow': types.SimpleNamespace(MainWindow=DummyMW), 'AppKit': fake_appkit}), \
                patch.object(liquid_glass, 'set_macos_activation_policy') as mock_pol:
            qt_ui._patch_macos_window_lifecycle()
            self.assertEqual(ok_pkg.App.do_show_main(fake_launch_app), 'shown')
        mock_pol.assert_called_with(accessory=False)
        launch_mw.raise_.assert_called_once()
        launch_mw.activateWindow.assert_called_once()

        # 4) QEvent.Quit sets exit_event and disposes trigger shortcuts, Dock menu, dialogs, and executor idempotently
        with patch.object(og, 'app', ok_app), \
                patch.object(og, 'executor', executor), \
                patch.object(og, 'exit_event', exit_event, create=True):
            flt.eventFilter(qapp, QEvent(QEvent.Type.Quit))
            self.assertTrue(exit_event.is_set())
            executor.request_destroy.assert_called_once()
            shortcut_ctrl.dispose.assert_called_once()
            tray_ctrl.dispose.assert_called_once()
            perm_dlg.close.assert_called_once()
            upd_dlg.close.assert_called_once()
            tray.hide.assert_called_once()
            ok_app._close_device_manager.assert_called_once()

            close_ev = MagicMock()
            qt_ui.handle_macos_main_window_close(mw, close_ev, orig_close)
            orig_close.assert_called_once_with(mw, close_ev)
            shortcut_ctrl.dispose.assert_called_once()


class TestMacOSOpaqueThemeAndLocales(unittest.TestCase):
    def test_opaque_qss_and_pure_darker_blue_buttons(self):
        from PySide6.QtGui import QColor
        from ok.ui.qt.kit.theme import Backdrop

        self.assertFalse(liquid_glass.supports_ns_glass_effect())
        self.assertEqual(liquid_glass.MACOS_BUTTON_BLUE, '#004C99')
        self.assertEqual(liquid_glass.APPLE_DEFAULT_ACCENT, '#004C99')
        self.assertEqual(liquid_glass.get_macos_system_accent_color(dark=False).name().upper(), '#004C99')
        self.assertEqual(liquid_glass.get_macos_system_accent_color(dark=True).name().upper(), '#004C99')

        for dark, expected_root in ((False, '#F5F5F7'), (True, '#1C1C1E')):
            for backdrop in (Backdrop.NONE, Backdrop.MICA, Backdrop.ACRYLIC):
                manager = Mock(
                    is_dark=Mock(return_value=dark),
                    backdrop=Mock(return_value=backdrop),
                    accent=Mock(return_value=QColor('#007AFF')),
                )
                qss = liquid_glass.build_macos_liquid_glass_qss(manager)
                self.assertIn(f'QWidget#kitRoot, KitWindow {{\n    background: {expected_root};', qss)
                self.assertNotIn('qlineargradient', qss)
                self.assertNotIn('QPushButton#macShortcutRecorder', qss)
                self.assertNotIn('QPushButton#macShortcutClear', qss)
                self.assertIn('Button[variant="primary"] {\n    background: #004C99;', qss)
                self.assertIn('color: #FFFFFF;\n    border: 1px solid #004C99;', qss)
                self.assertIn('QPushButton#permPrimaryBtn {\n    background: #004C99;', qss)
                self.assertIn('QProgressBar#updateProgressBar::chunk {\n    background: #004C99;', qss)
                self.assertNotIn('QWidget#kitTitleBar {\n    background: transparent;', qss)
                self.assertNotIn('QWidget#kitSidebar {\n    background: transparent;', qss)

    def test_apply_macos_liquid_glass_always_opaque_removes_old_glass(self):
        from PySide6.QtCore import Qt

        widget = MagicMock()
        existing_glass = MagicMock()
        widget._macos_glass_view = existing_glass
        widget.winId.return_value = 1234
        widget.minimumWidth.return_value = 760
        widget.minimumHeight.return_value = 520
        widget.width.return_value = 920
        widget.height.return_value = 620

        layer = MagicMock()
        ns_window = MagicMock()
        ns_window.toolbar.return_value = object()
        ns_window.styleMask.return_value = 1 << 15
        ns_view = MagicMock()
        ns_view.window.return_value = ns_window
        ns_view.layer.return_value = layer

        win_bg_sentinel = object()
        fake_appkit = types.SimpleNamespace(
            NSAppearance=types.SimpleNamespace(appearanceNamed_=Mock(return_value=object())),
            NSColor=types.SimpleNamespace(windowBackgroundColor=Mock(return_value=win_bg_sentinel)),
            NSVisualEffectView=Mock(side_effect=AssertionError('Must not create NSVisualEffectView')),
        )
        fake_objc = types.SimpleNamespace(
            objc_object=Mock(return_value=ns_view),
            lookUpClass=Mock(side_effect=AssertionError('Must not look up NSGlassEffectView')),
        )

        with patch.object(liquid_glass, '_can_apply_native_glass', return_value=True), \
                patch.dict('sys.modules', {'AppKit': fake_appkit, 'objc': fake_objc}):
            ok = liquid_glass.apply_macos_liquid_glass(widget, backdrop='acrylic', dark=True, unified_titlebar=False)

        self.assertTrue(ok)
        existing_glass.removeFromSuperview.assert_called_once()
        self.assertIsNone(widget._macos_glass_view)
        widget.setAttribute.assert_called_with(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        ns_window.setOpaque_.assert_called_once_with(True)
        ns_window.setBackgroundColor_.assert_called_once_with(win_bg_sentinel)
        layer.setOpaque_.assert_called_once_with(True)

    def test_theme_patch_enforces_backdrop_none_and_hides_material_row(self):
        import importlib
        import ok.ui.qt.common.config as ok_cfg
        import ok.ui.qt.kit.qss as ok_qss
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        import ok.ui.qt.settings.settings_page as ok_settings

        Backdrop = ok_theme.Backdrop
        orig_default_accent = ok_theme.DEFAULT_ACCENT
        orig_light = ok_theme.LIGHT_TOKENS
        orig_dark = ok_theme.DARK_TOKENS
        orig_tint = ok_theme.BACKDROP_TINT
        orig_supported = ok_theme.backdrop_supported
        orig_list = ok_theme.supported_backdrops
        orig_bg = ok_theme.ThemeManager.background
        orig_theme_backdrop = ok_theme.theme._backdrop
        orig_theme_accent = ok_theme.theme._accent
        orig_qss_build = ok_qss.build_stylesheet
        orig_settings_list = ok_settings.supported_backdrops
        orig_cfg_default = ok_cfg.DEFAULT_BACKDROP
        orig_cfg_backdrop = ok_cfg.cfg.backdrop

        def _restore():
            ok_theme.DEFAULT_ACCENT = orig_default_accent
            ok_theme.LIGHT_TOKENS = orig_light
            ok_theme.DARK_TOKENS = orig_dark
            ok_theme.BACKDROP_TINT = orig_tint
            ok_theme.backdrop_supported = orig_supported
            ok_theme.supported_backdrops = orig_list
            ok_theme.ThemeManager.background = orig_bg
            ok_theme.theme._backdrop = orig_theme_backdrop
            ok_theme.theme._accent = orig_theme_accent
            ok_qss.build_stylesheet = orig_qss_build
            ok_settings.supported_backdrops = orig_settings_list
            ok_cfg.DEFAULT_BACKDROP = orig_cfg_default
            ok_cfg.cfg.backdrop = orig_cfg_backdrop

        self.addCleanup(_restore)
        ok_cfg.cfg.backdrop = 'acrylic'
        ok_theme.theme._backdrop = Backdrop.ACRYLIC

        qt_ui._patch_theme_and_qss()
        qt_ui._patch_settings_page_labels()

        self.assertEqual(ok_theme.supported_backdrops(), [Backdrop.NONE])
        self.assertEqual(ok_settings.supported_backdrops(), [Backdrop.NONE])
        self.assertTrue(ok_theme.backdrop_supported(Backdrop.NONE))
        self.assertFalse(ok_theme.backdrop_supported(Backdrop.MICA))
        self.assertFalse(ok_theme.backdrop_supported(Backdrop.ACRYLIC))
        self.assertEqual(ok_theme.theme._backdrop, Backdrop.NONE)
        self.assertEqual(ok_cfg.DEFAULT_BACKDROP, 'none')
        self.assertEqual(ok_cfg.cfg.backdrop, 'none')
        self.assertEqual(ok_theme.DEFAULT_ACCENT, '#004C99')
        self.assertEqual(ok_theme.theme._accent.name().upper(), '#004C99')

    def test_dialogs_do_not_use_translucent_background(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        perm_dlg = permissions_ui.MacOSPermissionsDialog(None, locale_name='es_ES')
        self.addCleanup(perm_dlg.deleteLater)
        self.assertFalse(perm_dlg.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertIn('macOS', perm_dlg.windowTitle())

        upd_dlg = updater.MacOSUpdateDialog(
            {'version': 'v4.1.0', 'body': 'notes', 'dmg_size': 1024 * 1024},
            None,
            current_version='v4.0.3',
            locale_name='ja_JP',
        )
        self.addCleanup(upd_dlg.deleteLater)
        self.assertFalse(upd_dlg.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertIn('アップデート', upd_dlg.windowTitle())

    def test_six_language_support_across_macos_modules_and_gettext(self):
        import gettext
        from unittest.mock import PropertyMock
        from src.macos_support import menu_bar, tray_menu, trigger_shortcuts, dmg_installer

        # 1) _locale_bucket & canonical_locale_name mapping
        cases = {
            'zh-cn': ('zh_CN', 'zh_CN'),
            'zh_CN': ('zh_CN', 'zh_CN'),
            'zh-tw': ('zh_TW', 'zh_TW'),
            'zh_TW': ('zh_TW', 'zh_TW'),
            'zh_HK': ('zh_TW', 'zh_TW'),
            'zh-Hant': ('zh_TW', 'zh_TW'),
            'en': ('en', 'en_US'),
            'en_US': ('en', 'en_US'),
            'es': ('es', 'es_ES'),
            'es_ES': ('es', 'es_ES'),
            'es_MX': ('es', 'es_ES'),
            'jp': ('ja', 'ja_JP'),
            'ja': ('ja', 'ja_JP'),
            'ja_JP': ('ja', 'ja_JP'),
            'kr': ('ko', 'ko_KR'),
            'ko': ('ko', 'ko_KR'),
            'ko_KR': ('ko', 'ko_KR'),
        }
        for raw, (exp_bucket, exp_canon) in cases.items():
            self.assertEqual(notifications._locale_bucket(raw), exp_bucket, raw)
            self.assertEqual(notifications.canonical_locale_name(raw), exp_canon, raw)

        expected_buckets = {'zh_TW', 'zh_CN', 'en', 'es', 'ja', 'ko'}

        # 2) Dictionary key parity across all 6 locales
        for mod_name, table in (
            ('notifications', notifications._NOTIF_STRINGS),
            ('tray_menu', tray_menu._STRINGS),
            ('menu_bar', menu_bar._STRINGS),
            ('permissions_ui', permissions_ui._STRINGS),
            ('permissions', permissions._PERMISSION_STRINGS),
            ('updater', updater._STRINGS),
            ('dmg_installer', dmg_installer._STRINGS),
            ('interaction_desc', qt_ui._INTERACTION_DESC),
        ):
            self.assertEqual(set(table.keys()), expected_buckets, mod_name)
            en_keys = set(table['en'].keys())
            for bucket in expected_buckets:
                self.assertEqual(set(table[bucket].keys()), en_keys, f'{mod_name}:{bucket}')
                for k, val in table[bucket].items():
                    self.assertTrue(str(val).strip(), f'{mod_name}:{bucket}:{k}')

        # 3) Helpers return localized values for all 6 locales
        for loc in ('zh_CN', 'zh_TW', 'en_US', 'es_ES', 'ja_JP', 'ko_KR'):
            self.assertTrue(notifications.format_duration(3725, loc))
            ft, fb, tone = notifications.build_task_finished_notification('Daily', 75, locale_name=loc)
            self.assertEqual(tone, 'success')
            self.assertIn('Daily', ft)
            self.assertTrue(fb)
            ct, cb, ctone = notifications.build_task_caution_notification(
                'Daily', 75, ['warn1'], reason='boom', error=True, locale_name=loc,
            )
            self.assertEqual(ctone, 'danger')
            self.assertIn('Daily', ct)
            self.assertIn('boom', cb)
            tt, tb = trigger_shortcuts.format_trigger_toggle_notification('Auto', '⌃⌥⌘1', True, loc)
            self.assertIn('⌃⌥⌘1', tt)
            self.assertTrue(tb)
            for action in ('started', 'resumed', 'stopped'):
                ot, ob = trigger_shortcuts.format_on_demand_shortcut_notification('Daily', '⌃⌥⌘1', action, loc)
                self.assertIn('⌃⌥⌘1', ot)
                self.assertTrue(ob)
            self.assertEqual(dmg_installer._ui_strings(loc)['title'], dmg_installer._STRINGS[notifications._locale_bucket(loc)]['title'])
            self.assertTrue(qt_ui._macos_interaction_option('Quartz', loc)[1])

        with patch.object(permissions.sys, 'platform', 'darwin'), \
                patch.object(permissions, 'has_screen_recording_permission', return_value=False), \
                patch.object(permissions, 'has_accessibility_permission', return_value=False), \
                patch.object(permissions, 'is_macos_app_bundle', return_value=True):
            for loc in ('zh_CN', 'zh_TW', 'en_US', 'es_ES', 'ja_JP', 'ko_KR'):
                err = permissions.check_macos_permissions(prompt=False, require_accessibility=True, locale_name=loc)
                self.assertIn('OK-WW', err)

        # 4) Game Language options include all 6 locales + fallback normalization
        import config as app_config
        cfg = copy.deepcopy(app_config.config)
        macos_support.apply_macos_config(cfg)
        mac_opt = next(opt for opt in cfg['global_configs'] if opt.name == 'macOS Config')
        self.assertEqual(
            mac_opt.config_type['Game Language']['options'],
            ['Auto', 'zh_CN', 'zh_TW', 'en_US', 'es_ES', 'ja_JP', 'ko_KR'],
        )
        self.assertIn('es_ES', macos_support._build_macos_language_fallbacks('es_MX'))
        self.assertIn('ja_JP', macos_support._build_macos_language_fallbacks('jp'))
        self.assertIn('ko_KR', macos_support._build_macos_language_fallbacks('kr'))
        self.assertIn('zh_TW', macos_support._build_macos_language_fallbacks('zh-Hant'))

        # 5) BaseWWTask Korean title recognition
        from src.task.BaseWWTask import BaseWWTask
        task = object.__new__(BaseWWTask)
        task.is_browser = lambda: False
        task.get_global_config = lambda _name: {'Game Language': 'Auto'}
        with patch.object(BaseWWTask, 'hwnd_title', new_callable=PropertyMock, return_value='명조:워더링 웨이브'):
            self.assertEqual(task.game_lang, 'ko_KR')

        # 6) All 5 compiled ok.mo gettext catalogs load and translate all 6 macOS msgids
        msgids = (
            'macOS Config',
            'Game Language',
            'Screen Aspect Ratio',
            'Override the detected in-game UI language when using the Mac App Store client (e.g. zh_CN for Simplified Chinese).',
            'Screen aspect ratio profile: Auto adapts to MacBook 16:10 displays and external 16:9 monitors automatically; choose 16:10 for MacBook built-in screen or 16:9 when outputting to a 16:9 display.',
            'Show notifications using macOS notifications',
        )
        for loc in ('zh_CN', 'zh_TW', 'es_ES', 'ja_JP', 'ko_KR'):
            mo_path = Path('i18n') / loc / 'LC_MESSAGES' / 'ok.mo'
            self.assertTrue(mo_path.is_file(), str(mo_path))
            with open(mo_path, 'rb') as fh:
                tr = gettext.GNUTranslations(fh)
            for msgid in msgids:
                translated = tr.gettext(msgid)
                self.assertNotEqual(translated, msgid, f'{loc} missing translation for {msgid!r}')


class Test2560x1607MacOSWindowAndInput(unittest.TestCase):
    @staticmethod
    def _fake_objc_modules(active=True):
        fake_quartz = types.SimpleNamespace(
            kCGWindowNumber='kCGWindowNumber',
            kCGWindowOwnerPID='kCGWindowOwnerPID',
            kCGWindowOwnerName='kCGWindowOwnerName',
            kCGWindowName='kCGWindowName',
            kCGWindowBounds='kCGWindowBounds',
            kCGWindowLayer='kCGWindowLayer',
            kCGWindowListExcludeDesktopElements=1,
            kCGWindowListOptionOnScreenOnly=2,
            kCGWindowListOptionAll=4,
            kCGNullWindowID=0,
            kCGEventSourceStateHIDSystemState=0,
            kCGEventFlagMaskShift=1 << 17,
            kCGEventFlagMaskAlternate=1 << 19,
            kCGEventFlagMaskControl=1 << 18,
            kCGEventFlagMaskCommand=1 << 20,
            kCGMouseButtonLeft=0,
            kCGMouseButtonRight=1,
            kCGMouseButtonCenter=2,
            kCGEventLeftMouseDown=1,
            kCGEventLeftMouseUp=2,
            kCGEventRightMouseDown=3,
            kCGEventRightMouseUp=4,
            kCGEventMouseMoved=5,
            kCGEventLeftMouseDragged=6,
            kCGEventRightMouseDragged=7,
            kCGEventOtherMouseDown=25,
            kCGEventOtherMouseUp=26,
            kCGEventOtherMouseDragged=27,
            kCGHIDEventTap=0,
            kCGMouseEventButtonNumber=3,
            kCGMouseEventSubtype=7,
            kCGMouseEventClickState=1,
            kCGMouseEventNumber=2,
            kCGScrollEventUnitLine=1,
            CGWindowListCopyWindowInfo=MagicMock(return_value=[]),
            CGDisplayBounds=MagicMock(),
            CGMainDisplayID=MagicMock(return_value=1),
            CGAssociateMouseAndMouseCursorPosition=MagicMock(),
            CGWarpMouseCursorPosition=MagicMock(),
            CGEventSourceCreate=MagicMock(return_value=object()),
            CGEventSourceSetLocalEventsSuppressionInterval=MagicMock(),
            CGSetLocalEventsSuppressionInterval=MagicMock(),
            CGEventCreate=MagicMock(return_value=object()),
            CGEventGetLocation=MagicMock(return_value=types.SimpleNamespace(x=100.0, y=100.0)),
            CGEventCreateMouseEvent=MagicMock(return_value=object()),
            CGEventSetIntegerValueField=MagicMock(),
            CGEventSetFlags=MagicMock(),
            CGEventPost=MagicMock(),
            CGEventCreateKeyboardEvent=MagicMock(return_value=object()),
            CGEventKeyboardSetUnicodeString=MagicMock(),
            CGEventCreateScrollWheelEvent=MagicMock(return_value=object()),
        )
        app_obj = types.SimpleNamespace(isActive=lambda: active, processIdentifier=lambda: 4242)
        fake_appkit = types.SimpleNamespace(
            NSScreen=types.SimpleNamespace(screens=lambda: []),
            NSRunningApplication=types.SimpleNamespace(
                runningApplicationWithProcessIdentifier_=lambda _pid: app_obj,
            ),
            NSWorkspace=types.SimpleNamespace(
                sharedWorkspace=lambda: types.SimpleNamespace(frontmostApplication=lambda: app_obj),
            ),
        )
        fake_sck = types.SimpleNamespace(SCStreamOutputTypeScreen=0)
        fake_cm = types.SimpleNamespace()
        fake_objc = types.SimpleNamespace(protocolNamed=lambda _name: None, error=RuntimeError)
        class _FakeNSObject:
            def __init_subclass__(cls, **kwargs):
                pass

        fake_foundation = types.SimpleNamespace(NSObject=_FakeNSObject)
        fake_app_services = types.SimpleNamespace()
        return {
            'ApplicationServices': fake_app_services,
            'Quartz': fake_quartz,
            'AppKit': fake_appkit,
            'ScreenCaptureKit': fake_sck,
            'CoreMedia': fake_cm,
            'objc': fake_objc,
            'Foundation': fake_foundation,
        }

    def test_2560x1607_aspect_ratio_fullscreen_and_titlebar_guard(self):
        self.assertTrue(aspect_ratio.is_16_10_ratio(2560, 1607))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(2560, 1607, configured='Auto'), (True, '16:10 / 16:9'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(2560, 1607, configured='16:10'), (True, '16:10'))
        self.assertEqual(aspect_ratio.is_supported_macos_resolution(2560, 1607, configured='16:9'), (False, '16:9'))

        mods = self._fake_objc_modules(active=True)
        with patch.dict(sys.modules, mods):
            sys.modules.pop('src.macos_support.macos_window', None)
            sys.modules.pop('src.macos_support.capture', None)
            import src.macos_support.macos_window as mw_mod
            import src.macos_support.capture as cap_mod

            # Notched MacBook Air 1280x832 (safe_top=37) with menu-bar-cropped 1280x803.5 at y=28.5
            self.assertTrue(mw_mod._is_fullscreen_for_screens(0, 28.5, 1280, 803.5, [(1280, 832, 37.0)]))
            with patch.object(mw_mod, '_is_fullscreen_rect', return_value=True):
                cx, cy, cw, ch, tb = mw_mod.compute_client_geometry(0, 28.5, 1280, 803.5, aspect_ratio='Auto')
                self.assertEqual((cw, ch, tb), (1280, 804, 0))
                self.assertEqual((cx, cy), (0, 28))

            # False-positive title-bar crop rejected for 2560x1607, real title bar accepted for 2560x1664
            self.assertFalse(cap_mod._should_accept_detected_title_bar(2560, 1607, 56, configured='Auto'))
            self.assertTrue(cap_mod._should_accept_detected_title_bar(2560, 1664, 57, configured='Auto'))

            # Sub-point accuracy in MacHwndWindow.get_abs_cords
            win = mw_mod.MacHwndWindow.__new__(mw_mod.MacHwndWindow)
            win.x, win.y = 0, round(28.5)
            win.client_width, win.client_height = 1280, round(803.5)
            win._client_x, win._client_y = 0.0, 28.5
            win._client_w, win._client_h = 1280.0, 803.5
            win._frame_size = (2560, 1607)
            self.assertEqual(win.get_abs_cords(0, 0), (0, 28))
            self.assertEqual(win.get_abs_cords(1280, 803.5), (640, 430))
            self.assertEqual(win.get_abs_cords(2560, 1607), (1280, 832))

            # Direct mutation of int attributes still honored by get_abs_cords
            win.y = 50
            self.assertEqual(win.get_abs_cords(0, 0), (0, 50))

    def test_is_foreground_window_requires_active_app(self):
        entry = {
            'kCGWindowNumber': 101,
            'kCGWindowOwnerPID': 4242,
            'kCGWindowLayer': 0,
            'kCGWindowBounds': {'X': 0, 'Y': 28.5, 'Width': 1280, 'Height': 803.5},
        }
        for active_flag in (False, True):
            mods = self._fake_objc_modules(active=active_flag)
            mods['Quartz'].CGWindowListCopyWindowInfo.return_value = [entry]
            with patch.dict(sys.modules, mods):
                sys.modules.pop('src.macos_support.macos_window', None)
                import src.macos_support.macos_window as mw_mod
                self.assertIs(mw_mod.is_foreground_window(101), active_flag)

    def test_quartz_interaction_warp_verify_hold_and_modifier_clear(self):
        mods = self._fake_objc_modules(active=True)
        fq = mods['Quartz']
        # Simulate cursor initially far from target so arrival retry fires once, then lands on target.
        fq.CGEventGetLocation.side_effect = [
            types.SimpleNamespace(x=10.0, y=10.0),
            types.SimpleNamespace(x=500.0, y=400.0),
        ]
        sleeps = []
        with patch.dict(sys.modules, mods):
            sys.modules.pop('src.macos_support.interaction', None)
            import src.macos_support.interaction as inter_mod

            cap = MagicMock()
            cap.get_abs_cords.return_value = (500, 400)
            hwnd_win = MagicMock(exists=True)
            hwnd_win.is_foreground.return_value = True
            qi = inter_mod.QuartzInteraction(cap, hwnd_win)
            qi._held_flags = fq.kCGEventFlagMaskCommand
            qi._held_keys.add('cmd')
            qi._held_buttons.add('right')

            with patch.object(inter_mod.time, 'sleep', side_effect=sleeps.append):
                qi.on_run()
                self.assertEqual(qi._held_flags, 0)
                self.assertEqual(qi._held_keys, set())
                self.assertEqual(qi._held_buttons, set())

                # Positioned UI click (move=True) warps, retries arrival drift, and holds >= 0.05s
                qi.click(1000, 800, down_time=0.02, move=True, key='left')
                self.assertEqual(fq.CGWarpMouseCursorPosition.call_count, 2)
                self.assertTrue(any(s >= 0.05 for s in sleeps), sleeps)
                event_types = [c.args[1] for c in fq.CGEventCreateMouseEvent.call_args_list]
                self.assertIn(fq.kCGEventMouseMoved, event_types)
                self.assertIn(fq.kCGEventLeftMouseDown, event_types)
                self.assertIn(fq.kCGEventLeftMouseUp, event_types)

                # Fast combat click from BaseWWTask.click() (move=False, down_time=0.01) skips hover/retry and holds 0.01s
                fq.CGWarpMouseCursorPosition.reset_mock()
                fq.CGEventGetLocation.side_effect = None
                fq.CGEventGetLocation.return_value = types.SimpleNamespace(x=500.0, y=400.0)
                sleeps.clear()
                qi.click(500, 400, down_time=0.01, move=False, key='left')
                fq.CGWarpMouseCursorPosition.assert_not_called()
                self.assertEqual(sleeps, [0.01])

                # In-place click (-1, -1) skips warp when inside window and respects caller down_time
                fq.CGWarpMouseCursorPosition.reset_mock()
                sleeps.clear()
                qi.click(-1, -1, down_time=0.02, key='left')
                fq.CGWarpMouseCursorPosition.assert_not_called()
                self.assertEqual(sleeps, [0.02])

    def test_quartz_interaction_windowed_focus_guard_input_text_scroll_and_swipe(self):
        mods = self._fake_objc_modules(active=True)
        fq = mods['Quartz']
        # Cursor starts outside windowed client rect (x=200, y=100, w=1280, h=800)
        fq.CGEventGetLocation.side_effect = None
        fq.CGEventGetLocation.return_value = types.SimpleNamespace(x=10.0, y=10.0)
        sleeps = []
        with patch.dict(sys.modules, mods):
            sys.modules.pop('src.macos_support.interaction', None)
            import src.macos_support.interaction as inter_mod

            cap = MagicMock()
            cap.get_abs_cords.side_effect = lambda px, py: (200 + int(px // 2), 100 + int(py // 2))
            hwnd_win = types.SimpleNamespace(
                exists=True, x=200, y=100, client_width=1280, client_height=800,
                is_foreground=lambda: True,
            )
            qi = inter_mod.QuartzInteraction(cap, hwnd_win)
            qi._held_flags = fq.kCGEventFlagMaskCommand

            with patch.object(inter_mod.time, 'sleep', side_effect=sleeps.append):
                # 1) Unpositioned click(-1, -1) warps outside cursor to client center (840, 500)
                qi.click(-1, -1, down_time=0.01, key='left')
                fq.CGWarpMouseCursorPosition.assert_called_with((840.0, 500.0))

                # 2) mouse_down(-1, -1) and mouse4 key-down also warp outside cursor into window
                fq.CGWarpMouseCursorPosition.reset_mock()
                qi.mouse_down(-1, -1, key='right')
                fq.CGWarpMouseCursorPosition.assert_called_with((840.0, 500.0))

                fq.CGWarpMouseCursorPosition.reset_mock()
                qi.send_key_down('mouse4')
                fq.CGWarpMouseCursorPosition.assert_called_with((840.0, 500.0))

                # 3) input_text zeroes modifier flags and delays 0.005s down->up + 0.01s inter-char
                fq.CGEventSetFlags.reset_mock()
                sleeps.clear()
                qi.input_text('AB')
                flag_calls = [c.args[1] for c in fq.CGEventSetFlags.call_args_list]
                self.assertEqual(flag_calls, [0, 0, 0, 0])
                self.assertEqual(sleeps, [0.005, 0.01, 0.005, 0.01])

                # 4) scroll settles 0.04s after move and uses Windows-equivalent 3 lines/notch
                fq.CGEventCreateScrollWheelEvent.reset_mock()
                sleeps.clear()
                qi.scroll(100, 100, -2)
                self.assertEqual(sleeps[0], 0.04)
                scroll_deltas = [c.args[3] for c in fq.CGEventCreateScrollWheelEvent.call_args_list]
                self.assertEqual(scroll_deltas, [-3, -3])

                # 5) swipe pairs event_number across down/dragged/up and moves cursor via CGWarp
                fq.CGWarpMouseCursorPosition.reset_mock()
                fq.CGEventSetIntegerValueField.reset_mock()
                qi.swipe(100, 100, 300, 200, 50, settle_time=0)
                self.assertGreaterEqual(fq.CGWarpMouseCursorPosition.call_count, 1)
                ev_nums = {
                    c.args[2]
                    for c in fq.CGEventSetIntegerValueField.call_args_list
                    if c.args[1] == fq.kCGMouseEventNumber
                }
                self.assertEqual(len(ev_nums), 1)

    def test_maximized_windowed_ax_fullscreen_resize_scaling_and_capture_lock(self):
        mods = self._fake_objc_modules(active=True)
        fq = mods['Quartz']
        fas = mods['ApplicationServices']
        fas.kAXFullScreenAttribute = 'AXFullScreen'
        fas.kAXWindowsAttribute = 'AXWindows'
        fas.kAXSizeAttribute = 'AXSize'
        fas.kAXPositionAttribute = 'AXPosition'
        fas.kAXValueCGSizeType = 1
        fas.kAXValueCGPointType = 2
        fas.AXUIElementCreateApplication = MagicMock(return_value='app')
        ax_win = object()
        fas.AXUIElementCopyAttributeValue = MagicMock(side_effect=lambda obj, attr, _out: (
            (0, [ax_win]) if attr == 'AXWindows' else (0, False)
        ))
        fas.AXValueCreate = MagicMock(side_effect=lambda _t, v: v)
        fas.AXUIElementSetAttributeValue = MagicMock(return_value=0)
        fq.CGSizeMake = MagicMock(side_effect=lambda w, h: (w, h))
        fq.CGPointMake = MagicMock(side_effect=lambda x, y: (x, y))

        with patch.dict(sys.modules, mods):
            sys.modules.pop('src.macos_support.macos_window', None)
            sys.modules.pop('src.macos_support.capture', None)
            import src.macos_support.macos_window as mw_mod
            import src.macos_support.capture as cap_mod

            # Zoomed/maximized window below menu bar with AXFullScreen=False is NOT fullscreen
            self.assertFalse(
                mw_mod._is_fullscreen_for_screens(
                    0, 33, 1470, 923, [(1470, 956, 33.0)], ax_fullscreen=False
                )
            )
            # True native fullscreen with AXFullScreen=True IS fullscreen
            self.assertTrue(
                mw_mod._is_fullscreen_for_screens(
                    0, 33, 1470, 923, [(1470, 956, 33.0)], ax_fullscreen=True
                )
            )
            self.assertFalse(mw_mod._ax_window_is_fullscreen(4242))

            # try_resize_to scales physical pixels by self.scaling and respects Screen Aspect Ratio == '16:9'
            win = mw_mod.MacHwndWindow.__new__(mw_mod.MacHwndWindow)
            win._geom_lock = __import__('threading').RLock()
            win.hwnd = 101
            win.window_width = 1280
            win.window_height = 832
            win.client_height = 800
            win.scaling = 2.0
            win.is_fullscreen = False
            win.title_bar_pt = 32
            win.global_config = types.SimpleNamespace(
                get_config=lambda name: {'Screen Aspect Ratio': '16:9'} if name == 'macOS Config' else {'Auto Resize Game Window': True}
            )
            with patch.object(win, 'do_update_window_size'), \
                    patch.object(mw_mod, '_visible_screen_size', return_value=(1470, 923)), \
                    patch.object(mw_mod, 'resize_window', return_value=True) as mock_resize:
                ok = win.try_resize_to([(2560, 1600), (1920, 1200), (2560, 1440), (1920, 1080)])
                self.assertTrue(ok)
                # (2560, 1440) / 2.0 = (1280, 720) + 32 title bar = (1280, 752)
                mock_resize.assert_called_once_with(101, 1280, 752)

            # get_capture_geometry feeds atomic snapshot into _crop_frame_for_window
            np = __import__('numpy')
            win_frame = np.full((832, 1280, 3), 200, dtype=np.uint8)
            cropped = cap_mod._crop_frame_for_window(win_frame, win)
            self.assertEqual(cropped.shape, (800, 1280, 3))

            # End-to-end do_update_window_size exercising real get_window_bounds(..., ax_fullscreen=...)
            win.device_manager = None
            win.title = 'Wuthering Waves'
            win.exe_names = ['Client-Mac-Shipping']
            win.frame_width = 0
            win.frame_height = 0
            win.frame_aspect_ratio = 0
            win.player_id = -1
            win.hwnd_class = None
            win.top_hwnd_class = None
            win.visible = False
            win.exists = False
            win.pos_valid = True
            win.x = 0
            win.y = 0
            win.width = 0
            win.height = 0
            win.client_width = 0
            win.client_height = 0
            win.window_width = 0
            win.window_height = 0
            win.hwnd = 0
            win.exe_full_path = ''
            win._hwnd_title = ''
            win._detected_title_bar_map = {}
            win.visible_monitors = []
            fake_entry = {
                fq.kCGWindowNumber: 101,
                fq.kCGWindowOwnerPID: 4242,
                fq.kCGWindowOwnerName: 'Client-Mac-Shipping',
                fq.kCGWindowName: 'Wuthering Waves',
                fq.kCGWindowLayer: 0,
                fq.kCGWindowBounds: {'X': 0.0, 'Y': 0.0, 'Width': 1280.0, 'Height': 804.0},
            }
            with patch.object(mw_mod, '_list_windows', return_value=[fake_entry]), \
                    patch.object(mw_mod, '_pid_app_info', return_value=('Client-Mac-Shipping', '/Applications/WutheringWaves.app', 'com.kurogame.wutheringwaves.global')), \
                    patch.object(mw_mod, '_display_scale_for_rect', return_value=2.0), \
                    patch.object(mw_mod, 'get_monitors_bounds', return_value=[(0, 0, 1280, 804)]):
                win.do_update_window_size()
            self.assertTrue(win.exists)
            self.assertEqual(win.hwnd, 101)
            self.assertEqual((win.client_width, win.client_height), (1280, 804))


class TestMacOSClickGuardAndTallViewport(unittest.TestCase):
    def test_click_guard_settles_and_retries_once_on_unchanged_frame(self):
        import time as _time
        import numpy as np
        from src.macos_support import click_guard

        static_a = np.full((200, 300, 3), 50, dtype=np.uint8)
        anim_b = np.full((200, 300, 3), 90, dtype=np.uint8)
        changed = np.full((200, 300, 3), 180, dtype=np.uint8)

        # Hover-changed frame: button at (120, 80) lights up on hover
        hover_a = static_a.copy()
        hover_a[65:95, 100:140] = 170

        # Small 16x16 checkbox toggle inside 120x120 patch (full_diff < 1.2 & local_diff < 2.5, inner_diff >= 2.5)
        checkbox_after = static_a.copy()
        checkbox_after[74:86, 114:126] = 230

        self.assertTrue(click_guard.should_guard_click(100, 200, 'left', 0.5))
        self.assertTrue(click_guard.should_guard_click(100, 200, 'left', 0.2))
        self.assertFalse(click_guard.should_guard_click(100, 200, 'left', 0.2, move=False, down_time=0.01))
        self.assertTrue(click_guard.should_guard_click(100, 200, 'left', 0.2, move=False, down_time=0.2))
        self.assertFalse(click_guard.should_guard_click(-1, -1, 'left', 0.5))
        self.assertFalse(click_guard.should_guard_click(100, 200, 'left', 0.1))
        self.assertFalse(click_guard.should_guard_click(100, 200, 'right', 0.5))
        self.assertFalse(click_guard.should_guard_click(0.5, 0.5, 'left', 1.0))

        # wait_page_settled waits through animation and returns once settled
        frames = [anim_b, static_a, static_a]
        idx = {'i': 0}

        def next_f():
            f = frames[min(idx['i'], len(frames) - 1)]
            idx['i'] += 1
            return f

        sleeps = []
        settled = click_guard.wait_page_settled(next_f, sleeps.append, max_wait=0.36, poll_interval=0.06)
        self.assertIs(settled, static_a)
        self.assertGreaterEqual(len(sleeps), 2)

        # Install guard onto a fake BaseTask class inside ok.task.task
        import ok.task.task as ok_task
        orig_click = ok_task.BaseTask.click
        calls = []

        def fake_orig(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
                      down_time=0.02, after_sleep=0, key='left', hcenter=False, vcenter=False):
            calls.append((x, y, down_time, key, move))
            return True

        try:
            click_guard._INSTALLED = False
            ok_task.BaseTask.click = fake_orig
            click_guard.install_macos_click_guard()

            task = MagicMock()
            task.last_click_time = 0.0
            task.sleep = Mock()
            task.executor.interaction.clickable = Mock(return_value=True)
            task.executor.interaction.move = Mock()
            task.executor.reset_scene = Mock()

            # Case 1: Frame unchanged after click -> retries once
            task.executor.method.get_frame.side_effect = [static_a, static_a, static_a, static_a]
            ok_task.BaseTask.click(task, 120, 80, after_sleep=1.0, name='btn')
            self.assertEqual(len(calls), 2)
            self.assertGreaterEqual(calls[1][2], 0.07)

            # Case 2: Frame changed after click -> clicks once only
            calls.clear()
            task.executor.method.get_frame.side_effect = [static_a, static_a, static_a, changed]
            ok_task.BaseTask.click(task, 120, 80, after_sleep=1.0, name='btn')
            self.assertEqual(len(calls), 1)

            # Case 3: Hover changed UI, then click dropped (after == hover) -> retries once!
            calls.clear()
            task.executor.method.get_frame.side_effect = [static_a, static_a, hover_a, hover_a]
            ok_task.BaseTask.click(task, 120, 80, after_sleep=0.5, name='hover_btn')
            self.assertEqual(len(calls), 2)

            # Case 4: Small 12x12 checkbox toggled -> inner_diff prevents retry/untoggle!
            calls.clear()
            task.executor.method.get_frame.side_effect = [static_a, static_a, static_a, checkbox_after]
            ok_task.BaseTask.click(task, 120, 80, after_sleep=0.5, name='checkbox')
            self.assertEqual(len(calls), 1)

            # Case 5: Combat click (after_sleep=0 or move=False, down_time=0.01) bypasses get_frame completely
            calls.clear()
            task.executor.method.get_frame.reset_mock()
            ok_task.BaseTask.click(task, 120, 80, after_sleep=0, key='left')
            ok_task.BaseTask.click(task, 120, 80, after_sleep=0.2, move=False, down_time=0.01, key='left')
            self.assertEqual(len(calls), 2)
            task.executor.method.get_frame.assert_not_called()

            # Case 6: Active interval skips wait_page_settled completely
            calls.clear()
            task.last_click_time = _time.time()
            ok_task.BaseTask.click(task, 120, 80, interval=10.0, after_sleep=1.0)
            self.assertEqual(len(calls), 1)
            task.executor.method.get_frame.assert_not_called()
            task.last_click_time = 0.0

            # Case 7: Non-ndarray mocked frame delegates directly
            calls.clear()
            task.executor.method.get_frame.side_effect = [None]
            ok_task.BaseTask.click(task, 120, 80, after_sleep=1.0)
            self.assertEqual(len(calls), 1)
        finally:
            ok_task.BaseTask.click = orig_click
            click_guard._INSTALLED = False

    def test_tall_viewport_extends_spanning_boxes_without_affecting_16_9_or_21_9(self):
        from ok import Box
        from src.macos_support import tall_viewport

        # 2560x1607 (ratio 1.593 < 16/9): scale = 1440 / 1607 = 0.89607965...
        # box_of_screen(0.9113, 0.229, 0.9613, 0.861) clipped bottom ends at round(0.861 * 1440) = 1240;
        # bottom-anchored edge is 1607 - round((1 - 0.861) * 1440) = 1607 - 200 = 1407.
        clipped = Box(2333, 330, 128, 910, name='proceed')
        fixed = tall_viewport.adjust_tall_span_box(clipped, 0.229, 0.861, 0.0, False, 2560, 1607, 16 / 9)
        self.assertEqual((fixed.x, fixed.y, fixed.y + fixed.height), (2333, 330, 1407))

        # y1 == 0.5 boundary (e.g. SCREEN_REGIONS bottom/bottom_right/bottom_left) also extends on 2560x1607
        half_clipped = Box(1280, 720, 1280, 720, name='bottom_right')
        half_fixed = tall_viewport.adjust_tall_span_box(half_clipped, 0.5, 1.0, 0.0, False, 2560, 1607, 16 / 9)
        self.assertEqual((half_fixed.y, half_fixed.y + half_fixed.height), (720, 1607))

        # vcenter=True left untouched
        self.assertIs(
            tall_viewport.adjust_tall_span_box(clipped, 0.229, 0.861, 0.0, True, 2560, 1607, 16 / 9),
            clipped,
        )
        # 16:9 (1920x1080) and 21:9 (2560x1080) untouched
        b169 = Box(1750, 247, 96, 683)
        self.assertIs(tall_viewport.adjust_tall_span_box(b169, 0.229, 0.861, 0.0, False, 1920, 1080, 16 / 9), b169)
        self.assertIs(tall_viewport.adjust_tall_span_box(b169, 0.229, 0.861, 0.0, False, 2560, 1080, 16 / 9), b169)

        # End-to-end BaseTask.box_of_screen patch test (both y1 < 0.5 and y1 == 0.5)
        import ok.task.task as ok_task
        orig_bos = ok_task.BaseTask.box_of_screen
        try:
            tall_viewport._INSTALLED = False
            tall_viewport.install_macos_tall_viewport_patches()
            ex = Mock()
            ex.method.width, ex.method.height = 2560, 1607
            ex.device_manager.supported_ratio = 16 / 9
            ex.global_config.get_config.return_value = {}
            task = BaseWWTask(ex, Mock())
            b = task.box_of_screen(0.9113, 0.229, 0.9613, 0.861)
            self.assertEqual((b.y, b.y + b.height), (330, 1407))
            br = task.box_of_screen(0.5, 0.5, 1.0, 1.0)
            self.assertEqual((br.y, br.y + br.height), (720, 1607))
        finally:
            ok_task.BaseTask.box_of_screen = orig_bos
            tall_viewport._INSTALLED = False

    def test_macos_centered_modal_templates_match_on_2560x1607_and_stay_identical_on_16_9(self):
        import numpy as np
        import config as app_config
        from ok.feature.FeatureSet import FeatureSet

        def make_fs(tm_cfg):
            return FeatureSet(
                debug=False,
                coco_json=None,
                template_folder=tm_cfg['template_folder'],
                default_horizontal_variance=tm_cfg['default_horizontal_variance'],
                default_vertical_variance=tm_cfg['default_vertical_variance'],
                default_threshold=tm_cfg['default_threshold'],
                feature_processor=tm_cfg['feature_processor'],
                hcenter_features=tm_cfg['hcenter_features'],
                vcenter_features=tm_cfg['vcenter_features'],
            )

        mac_cfg = macos_support.apply_macos_config(copy.deepcopy(app_config.config))
        mac_fs = make_fs(mac_cfg['template_matching'])
        upstream_fs = make_fs(app_config.config['template_matching'])

        # 2560x1607 (16:10 notched menu-bar-cropped viewport)
        canvas = np.zeros((1607, 2560, 3), dtype=np.uint8)
        mac_fs.check_size(canvas)
        upstream_fs.check_size(canvas)

        claim = mac_fs.get_feature_by_name(canvas, 'claim_stamina_sign')
        gem = mac_fs.get_feature_by_name(canvas, 'gem_add_stamina')
        exit_btn = mac_fs.get_feature_by_name(canvas, 'gray_confirm_exit_button')
        self.assertEqual(claim.y, 516)
        self.assertEqual(gem.y, 633)
        self.assertEqual(exit_btn.y, 941)

        # Confirm default-variance matching succeeds with macOS vcenter overrides and fails without.
        for name in (
            'claim_stamina_sign',
            'echo_enhance_confirm',
            'garden_confirm',
            'a_garden_restart',
        ):
            canvas.fill(0)
            feat = mac_fs.get_feature_by_name(canvas, name)
            canvas[feat.y:feat.y + feat.height, feat.x:feat.x + feat.width] = feat.mat
            self.assertTrue(mac_fs.find_feature(canvas, name), f'{name} failed on 2560x1607 with mac_fs')
            self.assertEqual(upstream_fs.find_feature(canvas, name), [], f'{name} unexpectedly matched upstream_fs')

        # 16:9 (1920x1080) and 21:9 (2560x1080): exact 0-px parity with upstream config.
        checked = macos_support._MACOS_VCENTER_FEATURES
        for fw, fh in ((1920, 1080), (2560, 1080)):
            frame = np.zeros((fh, fw, 3), dtype=np.uint8)
            mac_fs.check_size(frame)
            upstream_fs.check_size(frame)
            for name in checked:
                mf = mac_fs.get_feature_by_name(frame, name)
                uf = upstream_fs.get_feature_by_name(frame, name)
                if fw == 1920 or name not in macos_support._MACOS_HCENTER_FEATURES:
                    self.assertEqual(
                        (mf.x, mf.y, mf.width, mf.height),
                        (uf.x, uf.y, uf.width, uf.height),
                        f'{name} diverged at {fw}x{fh}',
                    )
                else:
                    self.assertEqual((mf.y, mf.width, mf.height), (uf.y, uf.width, uf.height))
                    self.assertLessEqual(mf.x, uf.x, f'{name} should be horizontally centered at {fw}x{fh}')

    def test_domain_rechallenge_checkbox_uses_vcenter(self):
        from src.task.DomainTask import DomainTask

        task = DomainTask.__new__(DomainTask)
        task.teleport_timeout = 100
        confirm_box = Mock(name='confirm')
        task.wait_ocr = Mock(return_value=[])
        task.click = Mock()
        task.wait_feature = Mock(return_value=confirm_box)
        task.wait_click_feature = Mock()
        task.wait_in_team_and_world = Mock()
        task.sleep = Mock()

        task.rechallenge_domain()

        task.click.assert_any_call(0.49, 0.55, hcenter=True, vcenter=True, after_sleep=0.5)


class TestCodeSignatureXattrHygiene(unittest.TestCase):
    def test_build_macos_dmg_strips_xattrs_and_never_runs_setfile_on_bundle(self):
        import importlib.util
        from pathlib import Path

        script_path = Path('.github/scripts/build_macos_dmg.py')
        src = script_path.read_text(encoding='utf-8')
        self.assertNotIn('"-a", "E"', src)
        self.assertIn('_strip_bundle_xattrs(app_path)', src)
        self.assertIn('_strip_bundle_xattrs(mount_path / BUNDLE_NAME)', src)

        spec = importlib.util.spec_from_file_location('build_macos_dmg', script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        calls = []
        with patch.object(mod.subprocess, 'run', side_effect=lambda cmd, **kw: calls.append(cmd)):
            mod._strip_bundle_xattrs(Path('/tmp/OK-WW.app'))

        self.assertEqual(
            calls,
            [
                ['/usr/bin/xattr', '-dr', 'com.apple.FinderInfo', '/tmp/OK-WW.app'],
                ['/usr/bin/xattr', '-dr', 'com.apple.ResourceFork', '/tmp/OK-WW.app'],
                ['/usr/bin/xattr', '-dr', 'com.apple.quarantine', '/tmp/OK-WW.app'],
            ],
        )

    def test_dmg_installer_strips_disallowed_xattrs_on_darwin(self):
        import tempfile
        from pathlib import Path
        from src.macos_support import dmg_installer

        with tempfile.TemporaryDirectory() as tmp:
            src_app = Path(tmp) / 'src' / 'OK-WW.app'
            dst_app = Path(tmp) / 'Applications' / 'OK-WW.app'
            src_app.mkdir(parents=True)

            calls = []

            def fake_copy(s, d):
                Path(d).mkdir(parents=True, exist_ok=True)

            with (
                patch.object(dmg_installer.sys, 'platform', 'darwin'),
                patch.object(dmg_installer.subprocess, 'run', side_effect=lambda cmd, **kw: calls.append(cmd)),
                patch.object(dmg_installer, '_terminate_other_instances'),
                patch('src.macos_support.updater._resign_with_local_identity_if_needed') as mock_resign,
            ):
                dmg_installer.install_bundle_to_applications(src_app, dst_app, copy_fn=fake_copy)

            mock_resign.assert_called_once()
            stripped = [(c[2], c[3]) for c in calls if c[:2] == ['/usr/bin/xattr', '-dr']]
            self.assertEqual(
                [attr for attr, _ in stripped],
                ['com.apple.quarantine', 'com.apple.FinderInfo', 'com.apple.ResourceFork'],
            )

    def test_updater_relaunch_script_strips_disallowed_xattrs(self):
        from pathlib import Path
        from src.macos_support import updater

        script = updater.build_replace_relaunch_script(
            Path('/tmp/stage/OK-WW.app'),
            Path('/Applications/OK-WW.app'),
            current_pid=1234,
            cleanup_dir=Path('/tmp/stage'),
        )
        for attr in ('com.apple.quarantine', 'com.apple.FinderInfo', 'com.apple.ResourceFork'):
            self.assertIn(f'/usr/bin/xattr -dr {attr} "$TARGET" 2>/dev/null || true', script)


if __name__ == '__main__':
    unittest.main()
