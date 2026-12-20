import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import Quartz

import config
from src import game_launcher
from src.OnnxYolo8Detect import OnnxYolo8Detect
from src.macos_support.capture import (
    MacSCKCaptureMethod,
    cgimage_to_srgb_bgr,
    detect_title_bar_px,
)
from src.macos_support.interaction import QuartzInteraction, resolve_mac_keycode
from src.macos_support.macos_window import (
    MacHwndWindow,
    _match_exe_names,
    compute_client_geometry,
    is_foreground_window,
)


@unittest.skipUnless(sys.platform == 'darwin', 'macOS-specific integration tests')
class TestMacOSSupport(unittest.TestCase):

    def test_all_configured_tasks_and_scene_import_cleanly(self):
        for module_name, class_name in (
            *config.config['onetime_tasks'],
            *config.config['trigger_tasks'],
            config.config['scene'],
        ):
            with self.subTest(target=f'{module_name}.{class_name}'):
                module = importlib.import_module(module_name)
                self.assertTrue(hasattr(module, class_name))

    def test_calculate_pc_exe_path_finds_installed_wuthering_waves_app(self):
        expected_app = Path('/Applications/WutheringWaves.app')
        if not expected_app.exists():
            self.skipTest('/Applications/WutheringWaves.app is not installed on this host')
        found = config.calculate_pc_exe_path(None)
        self.assertEqual(str(expected_app), found)

    def test_game_launcher_skips_windows_alert_for_macos_bundle(self):
        device_manager = Mock()
        device_manager.get_preferred_device.return_value = {
            'device': 'windows',
            'is_macos': True,
            'exe': ['Client-Mac-Shipping', 'WutheringWaves'],
        }
        device_manager.get_exe_path.return_value = '/Applications/WutheringWaves.app'
        with patch.object(game_launcher, 'og', Mock(device_manager=device_manager)), \
                patch.object(game_launcher, 'alert_error') as alert:
            args = game_launcher.get_game_launch_arguments()
        self.assertEqual('', args)
        alert.assert_not_called()

    def test_compute_client_geometry_and_retina_get_abs_cords(self):
        client_x, client_y, client_w, client_h, title_bar_pt = compute_client_geometry(100, 50, 1280, 748)
        self.assertEqual((100, 78, 1280, 720, 28), (client_x, client_y, client_w, client_h, title_bar_pt))

        win = MacHwndWindow.__new__(MacHwndWindow)
        win.x = client_x
        win.y = client_y
        win.client_width = client_w
        win.client_height = client_h
        win._frame_size = (2560, 1440)  # 2x Retina captured frame

        self.assertEqual((100, 78), win.get_abs_cords(0, 0))
        self.assertEqual((740, 438), win.get_abs_cords(1280, 720))
        self.assertEqual((1380, 798), win.get_abs_cords(2560, 1440))

    def test_cgimage_to_srgb_bgr_preserves_channel_order_and_crops_title_bar(self):
        width, height = 160, 100
        buf = bytearray(width * height * 4)
        cs = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        ctx = Quartz.CGBitmapContextCreate(
            buf, width, height, 8, width * 4, cs,
            Quartz.kCGImageAlphaPremultipliedFirst | Quartz.kCGBitmapByteOrder32Little,
        )
        # Top 20 rows (in Quartz bottom-up coordinates: y=80..100) blue, bottom 80 rows pure red.
        Quartz.CGContextSetRGBFillColor(ctx, 1.0, 0.0, 0.0, 1.0)
        Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, width, 80))
        Quartz.CGContextSetRGBFillColor(ctx, 0.0, 0.0, 1.0, 1.0)
        Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 80, width, 20))

        cg_image = Quartz.CGBitmapContextCreateImage(ctx)
        bgr = cgimage_to_srgb_bgr(cg_image, max_width=2560, title_bar_ratio=0.2)
        self.assertIsNotNone(bgr)
        self.assertEqual((80, 160, 3), bgr.shape)
        np.testing.assert_array_equal(bgr[0, 0], np.array([0, 0, 255], dtype=np.uint8))
        np.testing.assert_array_equal(bgr[-1, -1], np.array([0, 0, 255], dtype=np.uint8))

    def test_quartz_interaction_keycodes_and_modifier_tracking(self):
        self.assertEqual(0x3A, resolve_mac_keycode('alt'))
        self.assertEqual(0x31, resolve_mac_keycode('space'))
        self.assertEqual(0x78, resolve_mac_keycode('f2'))
        self.assertEqual(0x35, resolve_mac_keycode('esc'))

        capture = Mock()
        capture.get_abs_cords.return_value = (500, 400)
        hwnd = Mock()
        hwnd.is_foreground.return_value = True
        interaction = QuartzInteraction(capture, hwnd)

        posted = []
        with patch.object(Quartz, 'CGEventPost', side_effect=lambda tap, ev: posted.append(ev)):
            interaction.send_key_down('alt')
            self.assertTrue(interaction._held_flags & Quartz.kCGEventFlagMaskAlternate)
            interaction.click(100, 100)
            self.assertTrue(any(
                Quartz.CGEventGetFlags(ev) & Quartz.kCGEventFlagMaskAlternate for ev in posted
            ))
            interaction.send_key_up('alt')
            self.assertEqual(0, interaction._held_flags)

            interaction.send_key_down('lshift')
            self.assertTrue(interaction._held_flags & Quartz.kCGEventFlagMaskShift)
            interaction.on_destroy()
            self.assertEqual(0, interaction._held_flags)
            self.assertEqual(set(), interaction._held_keys)

    def test_headless_ok_yolo_and_onnxocr_initialization(self):
        from ok import OK, og

        weights = Path(__file__).resolve().parents[1] / 'assets' / 'echo_model' / 'echo.onnx'
        self.assertTrue(weights.is_file(), f'Missing YOLO weights: {weights}')

        with tempfile.TemporaryDirectory() as tmpdir:
            headless_cfg = dict(config.config)
            headless_cfg.pop('gui', None)
            headless_cfg['use_gui'] = False
            headless_cfg['check_mutex'] = False
            headless_cfg['config_folder'] = tmpdir

            old_cwd = os.getcwd()
            os.chdir(Path(__file__).resolve().parents[1])
            ok_app = None
            try:
                ok_app = OK(headless_cfg)
                self.assertIsNotNone(ok_app.device_manager)
                self.assertIsNotNone(ok_app.feature_set)
                self.assertIsNotNone(og.task_manager)

                yolo = OnnxYolo8Detect(weights=str(weights))
                dummy = np.zeros((720, 1280, 3), dtype=np.uint8)
                self.assertIsInstance(yolo.detect(dummy), list)

                ocr_lib = ok_app.task_executor.ocr_lib()
                self.assertIsNotNone(ocr_lib)
                result = ocr_lib.ocr(np.zeros((64, 256, 3), dtype=np.uint8))
                self.assertIsInstance(result, list)
            finally:
                if ok_app is not None:
                    ok_app.quit()
                os.chdir(old_cwd)

    def test_do_update_window_size_with_sck_and_device_refresh_no_win32con(self):
        from ok import OK

        win = MacHwndWindow.__new__(MacHwndWindow)
        win.x = 0
        win.y = 0
        win.window_width = 1280
        win.window_height = 720
        win.client_width = 1280
        win.client_height = 720
        win.scaling = 1.0
        win.hwnd = 0
        win.exists = False
        win.device_manager = Mock(capture_method=MacSCKCaptureMethod(win))
        win.do_update_window_size()

        with tempfile.TemporaryDirectory() as tmpdir:
            headless_cfg = dict(config.config)
            headless_cfg.pop('gui', None)
            headless_cfg['use_gui'] = False
            headless_cfg['check_mutex'] = False
            headless_cfg['config_folder'] = tmpdir

            old_cwd = os.getcwd()
            os.chdir(Path(__file__).resolve().parents[1])
            ok_app = None
            try:
                ok_app = OK(headless_cfg)
                ok_app.device_manager.do_refresh(True)
            finally:
                if ok_app is not None:
                    ok_app.quit()
                os.chdir(old_cwd)

    def test_match_exe_names_handles_localized_owner_and_bundle_id(self):
        exe_targets = config.config['windows']['exe']
        self.assertTrue(_match_exe_names(exe_targets, '', '', '鳴潮'))
        self.assertTrue(_match_exe_names(exe_targets, '', '', '鸣潮'))
        self.assertTrue(_match_exe_names(exe_targets, '', '', '명조:워더링 웨이브'))
        self.assertTrue(
            _match_exe_names(
                ['Client-Mac-Shipping'], '', '', '', bundle_id='com.kurogame.wutheringwaves.global'
            )
        )
        self.assertFalse(
            _match_exe_names(exe_targets, 'Safari', '/Applications/Safari.app/Contents/MacOS/Safari', 'Safari', bundle_id='com.apple.Safari')
        )

    def test_sck_capture_method_gcd_queue_config_and_screenshot_fallback(self):
        import ScreenCaptureKit
        from types import SimpleNamespace
        import src.macos_support.capture as capture_mod

        win = MacHwndWindow.__new__(MacHwndWindow)
        win.hwnd = 12345
        win.window_width = 1280
        win.window_height = 748
        win.title_bar_pt = 28
        win.scaling = 1.0
        sck = MacSCKCaptureMethod(win)
        self.assertIsNotNone(sck._dispatch_queue)

        mock_sc_win = Mock()
        mock_sc_win.frame.return_value = Quartz.CGRectMake(0, 0, 1280, 748)
        stream_cfg, w, h = sck._build_stream_config(mock_sc_win)
        self.assertEqual((1280, 748), (w, h))
        if hasattr(stream_cfg, 'ignoreShadowsSingleWindow'):
            self.assertTrue(stream_cfg.ignoreShadowsSingleWindow())
        if hasattr(stream_cfg, 'scalesToFit'):
            self.assertTrue(stream_cfg.scalesToFit())

        width, height = 160, 100
        buf = bytearray(width * height * 4)
        cs = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        ctx = Quartz.CGBitmapContextCreate(
            buf, width, height, 8, width * 4, cs,
            Quartz.kCGImageAlphaPremultipliedFirst | Quartz.kCGBitmapByteOrder32Little,
        )
        Quartz.CGContextSetRGBFillColor(ctx, 0.0, 1.0, 0.0, 1.0)
        Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, width, height))
        cg_image = Quartz.CGBitmapContextCreateImage(ctx)

        mock_stream = Mock()
        mock_stream.addStreamOutput_type_sampleHandlerQueue_error_.return_value = (True, None)
        mock_stream.startCaptureWithCompletionHandler_.side_effect = lambda cb: cb(None)
        mock_stream.stopCaptureWithCompletionHandler_.side_effect = lambda cb: cb(None)

        fake_sck = SimpleNamespace(
            SCStreamOutputTypeScreen=ScreenCaptureKit.SCStreamOutputTypeScreen,
            SCContentFilter=Mock(
                alloc=Mock(return_value=Mock(initWithDesktopIndependentWindow_=Mock(return_value=object())))
            ),
            SCStream=Mock(
                alloc=Mock(return_value=Mock(initWithFilter_configuration_delegate_=Mock(return_value=mock_stream)))
            ),
            SCScreenshotManager=Mock(
                captureImageWithFilter_configuration_completionHandler_=Mock(
                    side_effect=lambda _flt, _cfg, handler: handler(cg_image, None)
                )
            ),
        )

        with patch.object(sck, '_find_sc_window', return_value=mock_sc_win), \
                patch.object(sck, '_build_stream_config', return_value=(stream_cfg, w, h)), \
                patch.object(capture_mod, 'ScreenCaptureKit', fake_sck), \
                patch.object(capture_mod, '_SCKStreamDelegate', Mock(alloc=Mock(return_value=Mock(initWithOwner_=Mock(return_value=object()))))), \
                patch.object(capture_mod.time, 'sleep', return_value=None):
            frame = sck.do_get_frame()

        self.assertIsNotNone(frame)
        self.assertEqual(3, frame.shape[2])
        call_args = mock_stream.addStreamOutput_type_sampleHandlerQueue_error_.call_args[0]
        self.assertIsNotNone(call_args[2])
        sck.close()

    def test_quartz_interaction_hid_source_and_click_state(self):
        capture = Mock()
        capture.get_abs_cords.return_value = (320, 240)
        hwnd = Mock()
        hwnd.is_foreground.return_value = True
        interaction = QuartzInteraction(capture, hwnd)
        self.assertIsNotNone(interaction._event_source)

        posted = []
        with patch.object(Quartz, 'CGAssociateMouseAndMouseCursorPosition'), \
                patch.object(Quartz, 'CGWarpMouseCursorPosition'), \
                patch.object(Quartz, 'CGEventPost', side_effect=lambda tap, ev: posted.append(ev)):
            interaction.click(100, 100, down_time=0.001)

        click_events = [
            ev for ev in posted
            if Quartz.CGEventGetType(ev) in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp)
        ]
        self.assertEqual(2, len(click_events))
        for ev in click_events:
            self.assertEqual(1, Quartz.CGEventGetIntegerValueField(ev, Quartz.kCGMouseEventClickState))

    def test_quartz_interaction_zero_suppression_no_warp_and_event_numbers(self):
        capture = Mock()
        capture.get_abs_cords.return_value = (450, 360)
        hwnd = Mock()
        hwnd.is_foreground.return_value = True
        interaction = QuartzInteraction(capture, hwnd)
        self.assertIsNotNone(interaction._event_source)
        self.assertEqual(
            0.0, Quartz.CGEventSourceGetLocalEventsSuppressionInterval(interaction._event_source)
        )

        posted = []
        flag_calls = []
        orig_set_flags = Quartz.CGEventSetFlags
        with patch.object(Quartz, 'CGAssociateMouseAndMouseCursorPosition'), \
                patch.object(Quartz, 'CGWarpMouseCursorPosition') as warp_mock, \
                patch.object(Quartz, 'CGEventSetFlags', side_effect=lambda ev, flags: (flag_calls.append(flags), orig_set_flags(ev, flags))), \
                patch.object(Quartz, 'CGEventPost', side_effect=lambda tap, ev: posted.append(ev)):
            interaction.click(100, 100, down_time=0.001)

        warp_mock.assert_not_called()
        self.assertIn(0, flag_calls)
        down_events = [ev for ev in posted if Quartz.CGEventGetType(ev) == Quartz.kCGEventLeftMouseDown]
        up_events = [ev for ev in posted if Quartz.CGEventGetType(ev) == Quartz.kCGEventLeftMouseUp]
        self.assertEqual(1, len(down_events))
        self.assertEqual(1, len(up_events))
        down_num = Quartz.CGEventGetIntegerValueField(down_events[0], Quartz.kCGMouseEventNumber)
        up_num = Quartz.CGEventGetIntegerValueField(up_events[0], Quartz.kCGMouseEventNumber)
        self.assertGreater(down_num, 0)
        self.assertEqual(down_num, up_num)
        self.assertEqual(1, Quartz.CGEventGetIntegerValueField(down_events[0], Quartz.kCGMouseEventClickState))
        self.assertEqual(1, Quartz.CGEventGetIntegerValueField(up_events[0], Quartz.kCGMouseEventClickState))

    def test_is_foreground_window_respects_live_window_z_order(self):
        import src.macos_support.macos_window as mw

        target_entry = {
            Quartz.kCGWindowNumber: 200,
            Quartz.kCGWindowOwnerPID: 9999,
            Quartz.kCGWindowLayer: 0,
            Quartz.kCGWindowBounds: {'X': 0, 'Y': 0, 'Width': 1280, 'Height': 752},
        }
        other_top = {
            Quartz.kCGWindowNumber: 300,
            Quartz.kCGWindowOwnerPID: 8888,
            Quartz.kCGWindowLayer: 0,
            Quartz.kCGWindowBounds: {'X': 0, 'Y': 0, 'Width': 1200, 'Height': 800},
        }

        with patch.object(mw, '_find_window_dict', return_value=target_entry), \
                patch.object(mw, '_list_windows', return_value=[other_top, target_entry]):
            self.assertFalse(is_foreground_window(200))

        with patch.object(mw, '_find_window_dict', return_value=target_entry), \
                patch.object(mw, '_list_windows', return_value=[target_entry, other_top]):
            self.assertTrue(is_foreground_window(200))

    def test_detect_title_bar_px_and_report_title_bar_pt(self):
        frame = np.zeros((896, 1280, 3), dtype=np.uint8)
        frame[:64, :, :] = 255
        self.assertEqual(64, detect_title_bar_px(frame, scaling=2.0))

        sample = Path(__file__).resolve().parents[1] / 'screenshots' / '2026-12-17_10-11-17-549_resolution_error_original.png'
        if sample.is_file():
            import cv2
            img = cv2.imread(str(sample))
            if img is not None:
                self.assertEqual(64, detect_title_bar_px(img, scaling=2.0))

        win = MacHwndWindow.__new__(MacHwndWindow)
        win.hwnd = 777
        win._win_x = 100
        win._win_y = 50
        win.x = 100
        win.y = 50
        win.window_width = 1280
        win.window_height = 896
        win.client_width = 1280
        win.client_height = 896
        win.width = 1280
        win.height = 896
        win.title_bar_pt = 0
        win.frame_aspect_ratio = 0
        win._frame_size = (1280, 832)
        win._detected_title_bar_map = {}

        win.report_title_bar_pt(32.0)
        self.assertEqual(32, win.title_bar_pt)
        self.assertEqual(82, win.y)
        self.assertEqual(864, win.client_height)
        self.assertEqual(864, win.height)
        self.assertEqual((100, 82), win.get_abs_cords(0, 0))
        self.assertEqual((1380, 946), win.get_abs_cords(1280, 832))

    def test_sck_on_stream_stopped_resets_stream_state(self):
        win = MacHwndWindow.__new__(MacHwndWindow)
        win.hwnd = 12345
        sck = MacSCKCaptureMethod(win)
        fake_stream = object()
        sck._stream = fake_stream
        sck._delegate = object()
        sck._sc_filter = object()
        sck._sc_config = object()
        sck._stream_hwnd = 12345
        sck._stream_size = (1280, 748)
        sck._latest_frame = np.zeros((100, 100, 3), dtype=np.uint8)

        sck._on_stream_stopped(fake_stream, 'SCStreamErrorDomain -3815')
        self.assertIsNone(sck._stream)
        self.assertIsNone(sck._delegate)
        self.assertIsNone(sck._sc_filter)
        self.assertIsNone(sck._sc_config)
        self.assertEqual(0, sck._stream_hwnd)
        self.assertEqual((0, 0), sck._stream_size)
        self.assertIsNone(sck._latest_frame)

    def test_macos_wait_login_clicks_lower_connect_without_switch_account(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        connect_box = Box(860, 820, 200, 40, name='點擊連線')
        task = SimpleNamespace(
            logged_in=False,
            debug=False,
            login_screen_visible=False,
            executor=SimpleNamespace(method=SimpleNamespace(width=1920, height=1080)),
            in_team_and_world=lambda: False,
            handle_monthly_card=lambda: False,
            find_one=lambda *args, **kwargs: None,
            get_box_by_name=lambda _name: Box(1400, 780, 520, 300, name=_name),
            ocr=lambda log=False: [connect_box],
            sleep=lambda _t: None,
            log_info=lambda *args, **kwargs: None,
            log_debug=lambda *args, **kwargs: None,
            tr=lambda msg: msg,
            click=Mock(),
        )
        task.out_of_ratio = lambda: False
        task.box_of_screen = BaseWWTask.box_of_screen.__get__(task)
        task.find_boxes = BaseWWTask.find_boxes.__get__(task)

        result = BaseWWTask.wait_login(task)
        self.assertFalse(result)
        self.assertTrue(task.login_screen_visible)
        task.click.assert_called_once_with(connect_box, after_sleep=3)

    def test_open_boss_book_uses_ocr_to_click_wuyin_not_canxiang(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        wuyin_box = Box(460, 1080, 140, 36, name='無音清剿')
        canxiang_box = Box(460, 1220, 140, 36, name='殘象聚落')
        task = SimpleNamespace(
            width=2560,
            height=1607,
            debug=False,
            out_of_ratio=lambda: True,
            ocr=lambda box=None, log=False: [wuyin_box, canxiang_box],
            sleep=lambda _t: None,
            log_info=lambda *args, **kwargs: None,
            tr=lambda msg: msg,
            click=Mock(),
            click_relative=Mock(),
        )
        task.find_boxes = BaseWWTask.find_boxes.__get__(task)
        task._find_boss_book_tab_box = BaseWWTask._find_boss_book_tab_box.__get__(task)

        BaseWWTask.open_boss_book(task, 'wuyin', after_sleep=2)

        task.click.assert_called_once_with(wuyin_box, after_sleep=2, name='wuyin')
        task.click_relative.assert_not_called()

    def test_open_boss_book_fallback_uses_vcenter_when_out_of_ratio(self):
        from types import SimpleNamespace
        from src.task.BaseWWTask import BaseWWTask

        task = SimpleNamespace(
            width=2560,
            height=1607,
            debug=False,
            out_of_ratio=lambda: True,
            ocr=lambda box=None, log=False: [],
            sleep=lambda _t: None,
            log_info=lambda *args, **kwargs: None,
            tr=lambda msg: msg,
            click=Mock(),
            click_relative=Mock(),
        )
        task.find_boxes = BaseWWTask.find_boxes.__get__(task)
        task._find_boss_book_tab_box = BaseWWTask._find_boss_book_tab_box.__get__(task)

        BaseWWTask.open_boss_book(task, 'wuyin', after_sleep=2)

        task.click.assert_not_called()
        task.click_relative.assert_called_once_with(0.24, 0.73, vcenter=True, after_sleep=2, name='wuyin')

    def test_macos_wait_login_clicks_simplified_opencc_and_bottom_start_on_16_10(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        for label in ('点击连线', '点击进入', '进入游戏'):
            with self.subTest(label=label):
                target_box = Box(1160, 1510, 240, 44, name=label)
                task = SimpleNamespace(
                    logged_in=False,
                    debug=False,
                    login_screen_visible=False,
                    width=2560,
                    height=1607,
                    screen_width=2560,
                    screen_height=1607,
                    executor=SimpleNamespace(
                        method=SimpleNamespace(width=2560, height=1607),
                        device_manager=SimpleNamespace(supported_ratio=16 / 9),
                    ),
                    in_team_and_world=lambda: False,
                    handle_monthly_card=lambda: False,
                    find_one=lambda *args, **kwargs: None,
                    get_box_by_name=lambda _name: Box(1800, 1300, 760, 307, name=_name),
                    ocr=lambda log=False: [target_box],
                    sleep=lambda _t: None,
                    log_info=lambda *args, **kwargs: None,
                    log_debug=lambda *args, **kwargs: None,
                    tr=lambda msg: msg,
                    click=Mock(),
                    click_relative=Mock(),
                )
                task.out_of_ratio = lambda: True
                task.box_of_screen_scaled = BaseWWTask.box_of_screen_scaled.__get__(task)
                task.box_of_screen = BaseWWTask.box_of_screen.__get__(task)
                task.find_boxes = BaseWWTask.find_boxes.__get__(task)

                result = BaseWWTask.wait_login(task)
                self.assertFalse(result)
                self.assertTrue(task.login_screen_visible)
                task.click.assert_called_once_with(target_box, after_sleep=3)

    def test_macos_wait_login_ignores_upper_connect_and_unrelated_lower_text(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        for label, top in (('点击连线', 150), ('side ui', 1520)):
            with self.subTest(label=label, top=top):
                other_box = Box(1160, top, 240, 44, name=label)
                task = SimpleNamespace(
                    logged_in=False,
                    debug=False,
                    login_screen_visible=False,
                    width=2560,
                    height=1607,
                    screen_width=2560,
                    screen_height=1607,
                    executor=SimpleNamespace(
                        method=SimpleNamespace(width=2560, height=1607),
                        device_manager=SimpleNamespace(supported_ratio=16 / 9),
                    ),
                    in_team_and_world=lambda: False,
                    handle_monthly_card=lambda: False,
                    find_one=lambda *args, **kwargs: None,
                    get_box_by_name=lambda _name: Box(1800, 1300, 760, 307, name=_name),
                    ocr=lambda log=False: [other_box],
                    sleep=lambda _t: None,
                    log_info=lambda *args, **kwargs: None,
                    log_debug=lambda *args, **kwargs: None,
                    tr=lambda msg: msg,
                    click=Mock(),
                    click_relative=Mock(),
                )
                task.out_of_ratio = lambda: True
                task.box_of_screen_scaled = BaseWWTask.box_of_screen_scaled.__get__(task)
                task.box_of_screen = BaseWWTask.box_of_screen.__get__(task)
                task.find_boxes = BaseWWTask.find_boxes.__get__(task)

                BaseWWTask.wait_login(task)
                self.assertFalse(task.login_screen_visible)
                task.click.assert_not_called()
                task.click_relative.assert_not_called()


if __name__ == '__main__':
    unittest.main()
