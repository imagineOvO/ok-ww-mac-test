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
        self.assertTrue(np.array_equal(bgr[0, 0], np.array([0, 0, 255], dtype=np.uint8)))
        self.assertTrue(np.array_equal(bgr[-1, -1], np.array([0, 0, 255], dtype=np.uint8)))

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
            click_relative=Mock(),
        )
        task.out_of_ratio = lambda: False
        task.box_of_screen = BaseWWTask.box_of_screen.__get__(task)
        task.find_boxes = BaseWWTask.find_boxes.__get__(task)

        result = BaseWWTask.wait_login(task)
        self.assertFalse(result)
        self.assertTrue(task.login_screen_visible)
        task.click_relative.assert_called_once_with(0.5, 0.5, after_sleep=3)
        task.click.assert_not_called()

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
        from opencc import OpenCC
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        opencc_connect = OpenCC('t2s').convert(OpenCC('jp2t').convert('點擊連線'))
        self.assertEqual('点击联线', opencc_connect)

        for label, expect_button_click in (
            (opencc_connect, False),
            ('点击连线', False),
            ('点击进入', False),
            ('进入游戏', True),
        ):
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
                if expect_button_click:
                    task.click.assert_called_once_with(target_box, after_sleep=3)
                    task.click_relative.assert_not_called()
                else:
                    task.click_relative.assert_called_once_with(0.5, 0.5, after_sleep=3)
                    task.click.assert_not_called()

    def test_macos_wait_login_detects_faded_start_screen_via_static_markers(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        def make_task(ocr_boxes, switch_account_hit=None):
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
                find_one=lambda name, **kwargs: switch_account_hit if name == 'switch_account' else None,
                get_box_by_name=lambda _name: Box(1800, 1300, 760, 307, name=_name),
                ocr=lambda log=False: list(ocr_boxes),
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
            return task

        markers = [
            Box(1613, 116, 835, 35, name='OS_Mac_Product_3.8.0_9278539_3.8.17_9847674*'),
            Box(1235, 1255, 88, 48, name='Asia'),
            Box(2397, 1565, 160, 34, name='登入状态:0'),
        ]
        # Without switch_account match
        task = make_task(markers, switch_account_hit=None)
        self.assertFalse(BaseWWTask.wait_login(task))
        self.assertTrue(task.login_screen_visible)
        task.click_relative.assert_called_once_with(0.5, 0.5, after_sleep=3)

        # With switch_account match
        task_sw = make_task(markers, switch_account_hit=Box(2395, 741, 57, 56, name='switch_account'))
        self.assertFalse(BaseWWTask.wait_login(task_sw))
        self.assertTrue(task_sw.login_screen_visible)
        task_sw.click_relative.assert_called_once_with(0.5, 0.5, after_sleep=3)

        # Phone login (+86) must never be clicked
        task_phone = make_task(markers + [Box(1100, 800, 200, 40, name='+86 手机号')])
        self.assertFalse(BaseWWTask.wait_login(task_phone))
        self.assertFalse(task_phone.login_screen_visible)
        task_phone.click_relative.assert_not_called()

        # Unrelated text must not trigger click
        task_other = make_task([Box(1235, 1255, 88, 48, name='side ui')])
        self.assertFalse(BaseWWTask.wait_login(task_other))
        self.assertFalse(task_other.login_screen_visible)
        task_other.click_relative.assert_not_called()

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

    def test_macos_qt_fusion_style_and_multiselection_no_overlap_or_clipping(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QCheckBox, QRadioButton, QVBoxLayout, QWidget, QWidgetItem
        from ok.ui.qt.tasks.config_editors import MultiSelectionEditor

        app = QApplication.instance() or QApplication([])
        app.setStyle('Fusion')
        self.assertEqual(app.style().objectName().lower(), 'fusion')

        probe_host = QWidget()
        probe_layout = QVBoxLayout(probe_host)
        probe_widgets = [
            QCheckBox('檢查每週樂園'),
            QCheckBox('夢魘拔除'),
            QCheckBox('殘象聚落'),
            QRadioButton('SCK'),
        ]
        for widget in probe_widgets:
            probe_layout.addWidget(widget)
        probe_host.show()
        app.processEvents()
        for widget in probe_widgets:
            item = QWidgetItem(widget)
            self.assertEqual(item.sizeHint(), widget.sizeHint())
        probe_host.deleteLater()

        cases = [
            (
                ['檢查每週樂園', '自動刷所有夢魘巢穴', '已棄置聲骸超過1000時融合', '傳送並刷取4C聲骸'],
                'Additional Tasks',
            ),
            (
                ['Check Weekly Garden', 'Auto Farm All Nightmare Nests', 'Merge Discarded Echoes Over 1000', 'Teleport and Farm 4C Echo'],
                'Additional Tasks',
            ),
            (
                ['夢魘拔除', '殘象聚落'],
                'Farm Target',
            ),
        ]
        for options, key in cases:
            with self.subTest(options=options):
                cfg = {key: list(options)}
                editor = MultiSelectionEditor({}, options, cfg, key)
                editor.resize(780, 140)
                editor.show()
                app.processEvents()
                editor.layout().activate()
                holder = editor.control
                holder.layout().activate()
                boxes = editor.check_boxes
                for i, box in enumerate(boxes):
                    geo = box.geometry()
                    hint = box.sizeHint()
                    self.assertGreaterEqual(geo.width(), hint.width(), f'Clipped width on {box.text()}')
                    self.assertLessEqual(geo.right(), holder.rect().right(), f'Right overflow on {box.text()}')
                    self.assertLessEqual(geo.bottom(), holder.rect().bottom(), f'Bottom overflow on {box.text()}')
                    for other in boxes[i + 1:]:
                        ogeo = other.geometry()
                        self.assertFalse(
                            geo.intersects(ogeo),
                            f'Overlap between {box.text()} ({geo}) and {other.text()} ({ogeo})',
                        )
                        same_row = min(geo.bottom(), ogeo.bottom()) >= max(geo.top(), ogeo.top())
                        if same_row:
                            gap = max(ogeo.left() - geo.right() - 1, geo.left() - ogeo.right() - 1)
                            self.assertGreaterEqual(gap, 12, f'Insufficient horizontal gap ({gap}px) between {box.text()} and {other.text()}')
                        else:
                            vgap = max(ogeo.top() - geo.bottom() - 1, geo.top() - ogeo.bottom() - 1)
                            self.assertGreaterEqual(vgap, 8, f'Insufficient vertical gap ({vgap}px) between {box.text()} and {other.text()}')
                editor.deleteLater()

    def test_macos_navigation_spacing_and_windows_features_disabled(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from ok import OK
        from ok.ui.qt.kit.navigation import NavigationView
        from ok.ui.qt.shell.connection import device_label
        from ok.util.GlobalConfig import (
            GlobalConfig,
            register_basic_options,
            create_notification_options,
        )

        QApplication.instance() or QApplication([])

        self.assertEqual(os.environ.get('OK_DISABLE_PYAPPIFY'), '1')
        self.assertTrue(device_label({'device': 'windows', 'nick': 'WutheringWaves'}).startswith('macOS'))

        nav = NavigationView()
        nav.add_section('run', 'Run')
        _box, box_layout, _header = nav._sections['run']
        self.assertGreaterEqual(box_layout.spacing(), 6)
        self.assertGreaterEqual(nav._bottom.spacing(), 6)
        nav.deleteLater()

        with tempfile.TemporaryDirectory() as tmpdir:
            gc = GlobalConfig([])
            basic = register_basic_options(gc, enable_blur=True, resize_to=[(1280, 720)])
            basic_opt = gc.config_options['Basic Options']
            for key in (
                'Auto Resize Game Window',
                'Resize Game Window To',
                'Mute Game while in Background',
                'Launch with DX11',
                'Kill Launcher After Start',
                'Create Start Menu Shortcut',
                'Create Desktop Shortcut',
            ):
                self.assertTrue(basic_opt.config_type.get(key, {}).get('hidden'), f'{key} should be hidden on macOS')
            self.assertFalse(basic['Auto Resize Game Window'])
            self.assertFalse(basic['Mute Game while in Background'])
            self.assertFalse(basic['Launch with DX11'])

            notif_opt = create_notification_options()
            for key in (
                'QQ Desktop Notification (Not Reliable)',
                'QQ Desktop Nickname',
                'WeChat Desktop Notification (Not Reliable)',
                'WeChat Desktop Nickname',
            ):
                self.assertTrue(notif_opt.config_type.get(key, {}).get('hidden'), f'{key} should be hidden on macOS')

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
                dm = ok_app.device_manager
                self.assertIsNone(dm.adb_capture_config)
                self.assertIsNone(dm.browser_config)
                self.assertIsNone(dm.child_session_config)
                self.assertEqual(dm.available_capture_methods({'device': 'windows'}), ['SCK', 'CGWindow'])
                self.assertEqual(dm.available_interaction_methods({'device': 'windows'}), ['Quartz'])
                self.assertIs(dm.win_interaction_class, QuartzInteraction)
                self.assertIsNone(dm.refresh_emulators())
                self.assertIsNone(dm.refresh_phones())
                self.assertIsNone(dm.update_browser_device())
                with self.assertRaises(RuntimeError):
                    _ = dm.adb
            finally:
                if ok_app is not None:
                    ok_app.quit()
                os.chdir(old_cwd)

    def test_macos_aspect_ratio_config_and_resolution_validation(self):
        from src.macos_support.aspect_ratio import is_supported_macos_resolution

        mac_opt = config.macos_config_option
        self.assertEqual(mac_opt.default_config.get('Screen Aspect Ratio'), 'Auto')
        self.assertEqual(
            mac_opt.config_type['Screen Aspect Ratio']['options'],
            ['Auto', '16:10', '16:9'],
        )

        # Auto accepts both MacBook ~16:10 and external 16:9 displays
        for w, h in (
            (2940, 1846), (2560, 1607), (1280, 800), (1280, 832),
            (3024, 1964), (2560, 1664),
            (1920, 1080), (2560, 1440), (1280, 720),
        ):
            with self.subTest(setting='Auto', size=(w, h)):
                ok, label = is_supported_macos_resolution(w, h, configured='Auto')
                self.assertTrue(ok)
                self.assertEqual(label, '16:10 / 16:9')

        for w, h in ((800, 500), (2560, 1080), (1024, 768)):
            with self.subTest(setting='Auto_reject', size=(w, h)):
                ok, _ = is_supported_macos_resolution(w, h, configured='Auto')
                self.assertFalse(ok)

        # Explicit 16:10
        for w, h in ((2940, 1846), (2560, 1607), (1280, 800), (1280, 832)):
            ok, label = is_supported_macos_resolution(w, h, configured='16:10')
            self.assertTrue(ok)
            self.assertEqual(label, '16:10')
        self.assertFalse(is_supported_macos_resolution(1920, 1080, configured='16:10')[0])

        # Explicit 16:9
        for w, h in ((1920, 1080), (2560, 1440), (1280, 720)):
            ok, label = is_supported_macos_resolution(w, h, configured='16:9')
            self.assertTrue(ok)
            self.assertEqual(label, '16:9')
        self.assertFalse(is_supported_macos_resolution(2560, 1607, configured='16:9')[0])
        self.assertFalse(is_supported_macos_resolution(1280, 800, configured='16:9')[0])

    def test_compute_client_geometry_strips_windowed_title_bar_for_16_10_and_16_9(self):
        from src.macos_support.macos_window import compute_client_geometry

        with patch('src.macos_support.macos_window._is_fullscreen_rect', return_value=False):
            # Windowed 1280x832 -> 1280x800 client (32pt title bar)
            for setting in ('Auto', '16:10'):
                cx, cy, cw, ch, tb = compute_client_geometry(100, 50, 1280, 832, aspect_ratio=setting)
                self.assertEqual((cx, cy, cw, ch, tb), (100, 82, 1280, 800, 32))

            # Borderless 1280x800 -> no crop
            cx, cy, cw, ch, tb = compute_client_geometry(0, 0, 1280, 800, aspect_ratio='Auto')
            self.assertEqual((cx, cy, cw, ch, tb), (0, 0, 1280, 800, 0))

            # Windowed 1280x748 -> 1280x720 client (28pt title bar)
            for setting in ('Auto', '16:9'):
                cx, cy, cw, ch, tb = compute_client_geometry(100, 50, 1280, 748, aspect_ratio=setting)
                self.assertEqual((cx, cy, cw, ch, tb), (100, 78, 1280, 720, 28))

            # Borderless 1280x720 -> no crop
            cx, cy, cw, ch, tb = compute_client_geometry(0, 0, 1280, 720, aspect_ratio='Auto')
            self.assertEqual((cx, cy, cw, ch, tb), (0, 0, 1280, 720, 0))

        # Fullscreen never strips a title bar
        with patch('src.macos_support.macos_window._is_fullscreen_rect', return_value=True):
            cx, cy, cw, ch, tb = compute_client_geometry(0, 0, 1470, 923, aspect_ratio='Auto')
            self.assertEqual((cx, cy, cw, ch, tb), (0, 0, 1470, 923, 0))

    def test_vcenter_features_include_reward_and_modal_dialogs(self):
        vcenter = set(config.config['template_matching']['vcenter_features'])
        for feat in (
            'claim_stamina_sign',
            'gem_add_stamina',
            'gray_confirm_exit_button',
            'message_dialog',
            'skip_dialog_confirm',
            'skip_quest_confirm',
            'skip_quest_confirm_new',
            'login_close',
            'echo_enhance_confirm',
        ):
            self.assertIn(feat, vcenter, f'{feat} must be in vcenter_features for 16:10 centering')

    def test_hcenter_features_include_anna_phantom(self):
        hcenter = set(config.config['template_matching']['hcenter_features'])
        self.assertIn('anna_phantom', hcenter, 'anna_phantom must be in hcenter_features for 16:10 centering')

    def test_has_claim_stamina_ocr_fallback_traditional_and_simplified(self):
        from types import SimpleNamespace
        from ok import Box
        from src.task.BaseWWTask import BaseWWTask

        for title, single, double in (
            ('領取獎勵', '單倍領取', '雙倍領取'),
            ('领取奖励', '单倍领取', '双倍领取'),
        ):
            with self.subTest(title=title):
                ocr_boxes = [
                    Box(592, 523, 187, 56, name=title),
                    Box(843, 959, 170, 56, name=single),
                    Box(1664, 959, 171, 53, name=double),
                ]
                task = SimpleNamespace(
                    width=2560,
                    height=1607,
                    in_team=lambda: (False, None, None),
                    find_one=lambda _name: None,
                    ocr=lambda box=None: ocr_boxes,
                )
                task.find_boxes = BaseWWTask.find_boxes.__get__(task)
                task._dialog_ocr_box = BaseWWTask._dialog_ocr_box.__get__(task)
                hit = BaseWWTask.has_claim_stamina(task)
                self.assertTrue(hit)

    def test_click_dialog_buttons_ocr_fallback_and_raises_when_missing(self):
        from types import SimpleNamespace
        from ok import Box, CannotFindException
        from src.task.BaseWWTask import BaseWWTask

        for single, double in (('單倍領取', '雙倍領取'), ('单倍领取', '双倍领取')):
            with self.subTest(double=double):
                single_box = Box(843, 959, 170, 56, name=single)
                double_box = Box(1664, 959, 171, 53, name=double)
                task = SimpleNamespace(
                    width=2560,
                    height=1607,
                    find_one=lambda _names: None,
                    ocr=lambda box=None: [single_box, double_box],
                    click=Mock(),
                    tr=lambda msg: msg,
                )
                task.find_boxes = BaseWWTask.find_boxes.__get__(task)
                task._dialog_button_ocr_box = BaseWWTask._dialog_button_ocr_box.__get__(task)
                task._find_dialog_button_by_ocr = BaseWWTask._find_dialog_button_by_ocr.__get__(task)

                right_target = BaseWWTask.click_dialog_right_button(task)
                self.assertIs(right_target, double_box)
                task.click.assert_called_with(double_box, after_sleep=2)

                left_target = BaseWWTask.click_dialog_left_button(task)
                self.assertIs(left_target, single_box)
                task.click.assert_called_with(single_box, after_sleep=2)

        # Missing both template and OCR raises CannotFindException
        empty_task = SimpleNamespace(
            width=2560,
            height=1607,
            find_one=lambda _names: None,
            ocr=lambda box=None: [],
            click=Mock(),
            tr=lambda msg: msg,
        )
        empty_task.find_boxes = BaseWWTask.find_boxes.__get__(empty_task)
        empty_task._dialog_button_ocr_box = BaseWWTask._dialog_button_ocr_box.__get__(empty_task)
        empty_task._find_dialog_button_by_ocr = BaseWWTask._find_dialog_button_by_ocr.__get__(empty_task)
        with self.assertRaises(CannotFindException):
            BaseWWTask.click_dialog_right_button(empty_task)
        with self.assertRaises(CannotFindException):
            BaseWWTask.click_dialog_left_button(empty_task)

    def test_use_stamina_selects_double_or_single_reward(self):
        from types import SimpleNamespace
        from src.task.BaseWWTask import BaseWWTask

        cases = (
            # (current, back_up, must_use, expect_side, expect_can_continue, expect_used)
            (240, 357, 0, 'right', True, 120),
            (60, 357, 0, 'left', False, 60),
            (60, 357, 180, 'right', True, 120),
        )
        for current, back_up, must_use, expect_side, expect_cont, expect_used in cases:
            with self.subTest(current=current, back_up=back_up, must_use=must_use):
                task = SimpleNamespace(
                    sleep=lambda _t: None,
                    get_stamina=lambda: (current, back_up, current + back_up),
                    click_dialog_right_button=Mock(return_value='right_btn'),
                    click_dialog_left_button=Mock(return_value='left_btn'),
                    wait_feature=lambda *args, **kwargs: None,
                    click_relative=Mock(),
                    back=Mock(),
                    click=Mock(),
                )
                can_continue, used = BaseWWTask.use_stamina(task, once=60, must_use=must_use)
                self.assertEqual((can_continue, used), (expect_cont, expect_used))
                if expect_side == 'right':
                    task.click_dialog_right_button.assert_called_once()
                    task.click_dialog_left_button.assert_not_called()
                else:
                    task.click_dialog_left_button.assert_called_once()
                    task.click_dialog_right_button.assert_not_called()

    def test_format_duration_localized(self):
        from src.macos_support.notifications import format_duration

        self.assertEqual(format_duration(0, 'en_US'), '0s')
        self.assertEqual(format_duration(45.4, 'en_US'), '45s')
        self.assertEqual(format_duration(125, 'en_US'), '2m 5s')
        self.assertEqual(format_duration(3725, 'en_US'), '1h 02m 05s')

        self.assertEqual(format_duration(45, 'zh_TW'), '45秒')
        self.assertEqual(format_duration(125, 'zh_TW'), '2分5秒')
        self.assertEqual(format_duration(3725, 'zh_TW'), '1小時02分05秒')

        self.assertEqual(format_duration(45, 'zh_CN'), '45秒')
        self.assertEqual(format_duration(125, 'zh_CN'), '2分5秒')
        self.assertEqual(format_duration(3725, 'zh_CN'), '1小时02分05秒')

    def test_build_task_completion_notification_locales_and_cautions(self):
        from src.macos_support.notifications import (
            build_task_caution_notification,
            build_task_finished_notification,
        )

        # Normal finished notification: ONLY status + time taken (no cautions line)
        title, body, tone = build_task_finished_notification('Daily Task', 95, locale_name='en_US')
        self.assertEqual(tone, 'success')
        self.assertEqual(title, 'Daily Task Finished')
        self.assertEqual(body, 'Time taken: 1m 35s')
        self.assertNotIn('Caution', body)

        title, body, tone = build_task_finished_notification('每日任務', 95, locale_name='zh_TW')
        self.assertEqual(tone, 'success')
        self.assertEqual(title, '每日任務 已完成')
        self.assertEqual(body, '耗時：1分35秒')
        self.assertNotIn('注意事項', body)

        title, body, tone = build_task_finished_notification('每日任务', 95, locale_name='zh_CN')
        self.assertEqual(tone, 'success')
        self.assertEqual(title, '每日任务 已完成')
        self.assertEqual(body, '耗时：1分35秒')
        self.assertNotIn('注意事项', body)

        # Caution notification is None when there was no disruption
        self.assertIsNone(build_task_caution_notification('Daily Task', 95, [], locale_name='en_US'))
        self.assertIsNone(build_task_caution_notification('Daily Task', 95, ['   '], reason='', locale_name='zh_TW'))

        # Sub-task disruption cautions (reason=None): deduplication + >4 cap
        cautions = ['w1', 'w2', 'w1', 'w3', 'w4', 'w5', 'w6']
        caution_res = build_task_caution_notification('Tacet', 60, cautions, locale_name='en_US')
        self.assertIsNotNone(caution_res)
        title, body, tone = caution_res
        self.assertEqual(tone, 'warning')
        self.assertEqual(title, 'Caution · Tacet Disruption')
        self.assertIn('Disruptions during run (6):', body)
        self.assertIn('w1 (×2)', body)
        self.assertIn('w4', body)
        self.assertNotIn('w5', body)
        self.assertIn('+2 more', body)

        title_tw, body_tw, tone_tw = build_task_caution_notification('無音區', 60, cautions, locale_name='zh_TW')
        self.assertEqual(tone_tw, 'warning')
        self.assertEqual(title_tw, '注意 · 無音區 執行異常')
        self.assertIn('…另有 2 項', body_tw)

        # Disrupted finish (reason set): danger/warning with elapsed time, reason, and extra cautions
        err_res = build_task_caution_notification(
            'Daily Task', 12, ['boom', 'death recovered'], reason='boom', error=True, locale_name='en_US',
        )
        self.assertIsNotNone(err_res)
        title_err, body_err, tone_err = err_res
        self.assertEqual(tone_err, 'danger')
        self.assertEqual(title_err, 'Caution · Daily Task Disrupted')
        self.assertIn('Time taken: 12s', body_err)
        self.assertIn('Reason: boom', body_err)
        self.assertIn('death recovered', body_err)
        self.assertEqual(body_err.count('boom'), 1)

        stop_res = build_task_caution_notification(
            '每日任務', 25, [], reason='任務已停止', error=False, locale_name='zh_TW',
        )
        self.assertEqual(stop_res[2], 'warning')
        self.assertEqual(stop_res[0], '注意 · 每日任務 已中斷')
        self.assertIn('耗時：25秒', stop_res[1])
        self.assertIn('原因：任務已停止', stop_res[1])

    def test_task_run_tracker_lifecycle_and_prestart_cautions(self):
        from types import SimpleNamespace
        from src.macos_support.notifications import TaskRunTracker, is_caution_info_message

        # Normal farming end/fallback states are NOT treated as disruptions
        self.assertFalse(is_caution_info_message('not enough stamina'))
        self.assertFalse(is_caution_info_message('体力不足'))
        self.assertFalse(is_caution_info_message('體力不足'))
        self.assertFalse(is_caution_info_message('no echo collected, re-teleport'))
        self.assertFalse(is_caution_info_message('fighting wave 2'))

        # Genuine disruptions ARE tracked
        self.assertTrue(is_caution_info_message('farm_tacet: death recovered, re-enter from F2 book'))
        self.assertTrue(is_caution_info_message('exceeded recovery retries (3), stop farming'))
        self.assertTrue(is_caution_info_message('nightmare nest unreachable'))
        self.assertTrue(is_caution_info_message('Cultivation Target requires Simplified Chinese'))
        self.assertTrue(is_caution_info_message('Resolution 1024x768 check failed'))

        tracker = TaskRunTracker()
        task = SimpleNamespace(name='Tacet Suppression', start_time=0, info={})

        # Clean run: finished tuple only, caution is None
        tracker.begin(task, now=50.0)
        finished_clean, caution_clean = tracker.finish_normal(task, now=110.0, locale_name='en_US')
        self.assertEqual(finished_clean, ('Tacet Suppression Finished', 'Time taken: 1m 0s', 'success'))
        self.assertIsNone(caution_clean)
        self.assertEqual(tracker.pop_toast_tone(finished_clean[0], finished_clean[1]), 'success')

        # Run with disruptions: TWO separate notifications
        tracker.record_prestart_caution('stale warning', now=100.0)
        tracker.record_prestart_caution('recent resolution warning', now=115.0)
        tracker.begin(task, now=120.0)
        tracker.record_caution('first caution')
        tracker.record_caution('second caution')

        finished, caution = tracker.finish_normal(task, now=185.0, locale_name='en_US')
        self.assertEqual(finished, ('Tacet Suppression Finished', 'Time taken: 1m 5s', 'success'))
        self.assertNotIn('Caution', finished[1])
        self.assertIsNotNone(caution)
        c_title, c_body, c_tone = caution
        self.assertEqual(c_tone, 'warning')
        self.assertEqual(c_title, 'Caution · Tacet Suppression Disruption')
        self.assertIn('recent resolution warning', c_body)
        self.assertNotIn('stale warning', c_body)
        self.assertIn('first caution', c_body)
        self.assertIn('second caution', c_body)
        self.assertEqual(tracker.pop_toast_tone(c_title, c_body), 'warning')
        self.assertIsNone(tracker.pop_toast_tone(c_title, c_body))

        # Disrupted mid-run (stopped)
        tracker.begin(task, now=200.0)
        tracker.record_caution('window unfocused')
        disrupted = tracker.finish_disrupted(task, reason=None, error=False, now=210.0, locale_name='en_US')
        self.assertEqual(disrupted[2], 'warning')
        self.assertIn('Disrupted', disrupted[0])
        self.assertIn('Task stopped', disrupted[1])
        self.assertIn('window unfocused', disrupted[1])
        self.assertIsNone(tracker.get_active_task_if_named('Tacet Suppression'))

    def test_macos_system_notifier_argv_and_fallback(self):
        from types import SimpleNamespace
        from src.macos_support.notifications import MacOSSystemNotifier

        captured = []

        def ok_runner(cmd):
            captured.append(cmd)
            return SimpleNamespace(returncode=0, stderr='')

        notifier = MacOSSystemNotifier(app_name='OK-WW', runner=ok_runner, async_dispatch=False)
        body = '耗時：1分20秒\n注意事項："test" & 體力不足'
        self.assertTrue(notifier.show('每日任務 已完成', body, error=False))
        self.assertEqual(captured[-1][0], '/usr/bin/osascript')
        self.assertEqual(captured[-1][1], '-e')
        self.assertEqual(captured[-1][3], 'OK-WW · 每日任務 已完成')
        self.assertEqual(captured[-1][4], body)
        self.assertEqual(captured[-1][5], 'Glass')

        self.assertTrue(notifier.show('OK-WW 錯誤', 'failed', error=True))
        self.assertEqual(captured[-1][3], 'OK-WW 錯誤')
        self.assertEqual(captured[-1][5], 'Basso')

        # Fallback invoked on non-zero return code and on exception
        fallback = Mock()
        fallback.show.return_value = True
        fail_notifier = MacOSSystemNotifier(
            app_name='OK-WW',
            fallback_notifier=fallback,
            runner=lambda _cmd: SimpleNamespace(returncode=1, stderr='boom'),
            async_dispatch=False,
        )
        self.assertTrue(fail_notifier.show('Title', 'Msg', error=False))
        fallback.show.assert_called_once_with('Title', 'Msg', False)

        fallback.reset_mock()

        def raising_runner(_cmd):
            raise OSError('no osascript')

        exc_notifier = MacOSSystemNotifier(
            app_name='OK-WW',
            fallback_notifier=fallback,
            runner=raising_runner,
            async_dispatch=False,
        )
        self.assertTrue(exc_notifier.show('Title', 'Msg', error=True))
        fallback.show.assert_called_once_with('Title', 'Msg', True)

    def test_task_done_emits_completion_notification_and_manager_wraps_notifier(self):
        from types import SimpleNamespace
        from ok.core.events import communicate
        from ok.notification.manager import NotificationManager
        from ok.task.TaskExecutor import TaskExecutor
        from ok.task.task import BaseTask
        from src.macos_support.notifications import MacOSSystemNotifier, TASK_RUN_TRACKER

        # NotificationManager wraps system_notifier with MacOSSystemNotifier
        from ok.util.GlobalConfig import GlobalConfig, NOTIFICATION_OPTION_NAME
        from ok.util.handler import ExitEvent
        gc = GlobalConfig([])
        gc.config_options[NOTIFICATION_OPTION_NAME] = gc.config_options.get(NOTIFICATION_OPTION_NAME) or SimpleNamespace(
            default_config={}, name=NOTIFICATION_OPTION_NAME,
        )
        gc.get_config = lambda _name: {}
        nm = NotificationManager(
            gc, SimpleNamespace(ocr_lib=None), ExitEvent(), app_name='OK-WW',
        )
        try:
            self.assertIsInstance(nm.system_notifier, MacOSSystemNotifier)
        finally:
            nm.stop()

        # End-to-end: _prepare_task_for_run -> log_warning -> task_done -> communicate.notification
        emitted = []

        def capture_notification(message, title, error, tray, show_tab, params, images):
            emitted.append((title, message, error, tray))

        fake_task = SimpleNamespace(
            name='Tacet Suppression',
            start_time=0,
            info={},
            logger=Mock(),
            info_set=lambda *args, **kwargs: None,
            _write_log_images=lambda *args, **kwargs: None,
        )
        fake_executor = SimpleNamespace(current_task=fake_task, interaction=None)

        communicate.notification.connect(capture_notification)
        try:
            # 1) Clean run emits ONLY 1 notification (finished + duration, no cautions)
            TaskExecutor._prepare_task_for_run(fake_executor, False)
            communicate.task_done.emit(fake_task)

            self.assertEqual(len(emitted), 1)
            f_title, f_message, f_error, f_tray = emitted[0]
            self.assertFalse(f_error)
            self.assertTrue(f_tray)
            self.assertIn('Tacet Suppression', f_title)
            self.assertNotIn('Caution', f_message)
            self.assertNotIn('注意事項', f_message)
            TASK_RUN_TRACKER.pop_toast_tone(f_title, f_message)

            # 2) Run with disruption emits 2 SEPARATE notifications (finished, then caution)
            emitted.clear()
            TaskExecutor._prepare_task_for_run(fake_executor, False)
            BaseTask.log_warning(fake_task, 'recovery triggered')
            communicate.task_done.emit(fake_task)
        finally:
            communicate.notification.disconnect(capture_notification)
            TASK_RUN_TRACKER.clear_if_active(fake_task)

        self.assertEqual(len(emitted), 2)
        f_title, f_message, f_error, f_tray = emitted[0]
        c_title, c_message, c_error, c_tray = emitted[1]
        self.assertFalse(f_error)
        self.assertTrue(f_tray)
        self.assertIn('Tacet Suppression', f_title)
        self.assertNotIn('recovery triggered', f_message)
        self.assertFalse(c_error)
        self.assertTrue(c_tray)
        self.assertIn('recovery triggered', c_message)
        TASK_RUN_TRACKER.pop_toast_tone(f_title, f_message)
        TASK_RUN_TRACKER.pop_toast_tone(c_title, c_message)

    def test_macos_tray_menu_idle_working_paused_queued_and_launcher(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import time
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication, QMenu, QWidget
        from src.macos_support.tray_menu import MacOSTrayMenuController

        QApplication.instance() or QApplication([])

        def make_task(name, visible=True, running=False, enabled=False, paused=False, start_time=0.0):
            return SimpleNamespace(
                name=name,
                visible=visible,
                running=running,
                enabled=enabled,
                paused=paused,
                start_time=start_time,
                icon=None,
                group_name='Daily Activities',
                first_run_alert=None,
                config={},
                pause=Mock(),
                unpause=Mock(),
                disable=Mock(),
            )

        daily = make_task('📅 Daily Task')
        tacet = make_task('🌊 Tacet Suppression')
        hidden = make_task('Hidden Task', visible=False)
        fake_executor = SimpleNamespace(
            onetime_tasks=[daily, tacet, hidden],
            trigger_tasks=[],
            current_task=None,
        )

        class FakeMainWindow(QWidget):
            def __init__(self):
                super().__init__()
                self.title = 'OK-WW'
                self.executor = fake_executor
                self.tray = None
                self.tray_quit = Mock()
                self.show_task = Mock()

        mw = FakeMainWindow()
        menu = QMenu(mw)
        with patch('src.macos_support.tray_menu.get_ui_locale_name', return_value='zh_TW'), \
             patch('ok.ui.qt.tasks.tasks_page.start_pending', return_value=False):
            ctrl = MacOSTrayMenuController(mw, menu=menu)

            # 1) Idle state in zh_TW
            texts = [a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertIn('OK-WW', texts)
            self.assertIn('目前無執行中的任務', texts)
            self.assertIn('開始手動任務', texts)
            self.assertIn('顯示主視窗', texts)
            self.assertIn('退出', texts)

            self.assertEqual(len(ctrl._submenus), 1)
            sub_actions = ctrl._submenus[0].actions()
            sub_texts = [a.text() for a in sub_actions]
            self.assertEqual(sub_texts, ['Daily Task', 'Tacet Suppression'])

            # Launching an on-demand task from submenu calls start_task
            with patch('ok.ui.qt.tasks.tasks_page.start_task') as mock_start:
                sub_actions[0].trigger()
                mock_start.assert_called_once_with(daily, mw)

            # 2) Running state: shows elapsed time, Pause, Stop, and checks active task in submenu
            daily.running = True
            daily.enabled = True
            daily.start_time = time.time() - 75
            fake_executor.current_task = daily
            ctrl.rebuild()

            actions_by_text = {a.text(): a for a in menu.actions() if not a.isSeparator()}
            self.assertTrue(any(t.startswith('執行中：Daily Task（1分') for t in actions_by_text))
            self.assertIn('暫停任務', actions_by_text)
            self.assertIn('停止任務', actions_by_text)
            sub_actions = ctrl._submenus[0].actions()
            self.assertTrue(sub_actions[0].isChecked())
            self.assertIn('執行中', sub_actions[0].text())

            actions_by_text['暫停任務'].trigger()
            daily.pause.assert_called_once()

            # 3) Paused state: shows Resume and Stop
            daily.paused = True
            ctrl.rebuild()
            actions_by_text = {a.text(): a for a in menu.actions() if not a.isSeparator()}
            self.assertIn('已暫停：Daily Task', actions_by_text)
            self.assertIn('繼續任務', actions_by_text)
            actions_by_text['繼續任務'].trigger()
            daily.unpause.assert_called_once()

            actions_by_text = {a.text(): a for a in menu.actions() if not a.isSeparator()}
            with patch('ok.ui.qt.tasks.tasks_page.stop_task') as mock_stop:
                actions_by_text['停止任務'].trigger()
                mock_stop.assert_called_once_with(daily)

            # 4) Queued state (en_US): shows queued label + Cancel
            daily.running = False
            daily.paused = False
            daily.enabled = True
            fake_executor.current_task = None
            with patch('src.macos_support.tray_menu.get_ui_locale_name', return_value='en_US'):
                ctrl.rebuild()
                en_texts = {a.text(): a for a in menu.actions() if not a.isSeparator()}
                self.assertIn('Queued: Daily Task', en_texts)
                self.assertIn('Cancel Queued Task', en_texts)
                self.assertIn('Start On-Demand Task', en_texts)
                self.assertIn('Show OK-WW', en_texts)
                self.assertIn('Exit', en_texts)

        mw.deleteLater()

    def test_task_run_tracker_archived_state_survives_finish_before_disrupted_notification(self):
        from types import SimpleNamespace
        from src.macos_support.notifications import TASK_RUN_TRACKER, enrich_disrupted_notification

        # 1) Mid-run stop (TaskDisabledException) path: _finish_task runs before 'Stopped' notification
        task_stop = SimpleNamespace(name='Tacet Suppression', start_time=0, info={})
        with patch('src.macos_support.notifications.time.monotonic', return_value=100.0):
            TASK_RUN_TRACKER.begin(task_stop)
            TASK_RUN_TRACKER.record_caution('recovery triggered')
        with patch('src.macos_support.notifications.time.monotonic', return_value=112.0):
            TASK_RUN_TRACKER.archive_if_active(task_stop)

        with patch('src.macos_support.notifications.time.monotonic', return_value=113.0), \
                patch('src.macos_support.notifications.get_ui_locale_name', return_value='en_US'):
            enriched = enrich_disrupted_notification('Stopped', task_stop.name, False)
            self.assertIsNotNone(enriched)
            e_title, e_body, e_tone = enriched
            self.assertEqual(e_tone, 'warning')
            self.assertIn('Tacet Suppression', e_title)
            self.assertIn('recovery triggered', e_body)
            self.assertIn('12', e_body)
            # Subsequent call returns None (archived entry was consumed)
            self.assertIsNone(enrich_disrupted_notification('Stopped', task_stop.name, False))

        # 2) Async crash + immediate next task start path: enriches task1 without affecting task2
        task1 = SimpleNamespace(name='Daily Task', start_time=0, info={})
        task2 = SimpleNamespace(name='Forgery Challenge', start_time=0, info={})
        with patch('src.macos_support.notifications.time.monotonic', return_value=200.0):
            TASK_RUN_TRACKER.begin(task1)
            TASK_RUN_TRACKER.record_caution('first caution')
        with patch('src.macos_support.notifications.time.monotonic', return_value=215.0):
            TASK_RUN_TRACKER.archive_if_active(task1)
        with patch('src.macos_support.notifications.time.monotonic', return_value=216.0):
            TASK_RUN_TRACKER.begin(task2)
            TASK_RUN_TRACKER.record_caution('second caution')
        try:
            with patch('src.macos_support.notifications.time.monotonic', return_value=217.0), \
                    patch('src.macos_support.notifications.get_ui_locale_name', return_value='en_US'):
                enriched1 = enrich_disrupted_notification('boom', task1.name, True)
                self.assertIsNotNone(enriched1)
                t1_title, t1_body, t1_tone = enriched1
                self.assertEqual(t1_tone, 'danger')
                self.assertIn('Daily Task', t1_title)
                self.assertIn('first caution', t1_body)
                self.assertIn('boom', t1_body)
                self.assertNotIn('second caution', t1_body)
                # Active task2 is still tracked intact
                self.assertIs(TASK_RUN_TRACKER.get_active_task_if_named('Forgery Challenge'), task2)
        finally:
            TASK_RUN_TRACKER.clear_if_active(task2)

        # 3) Archive TTL expiry
        task_expired = SimpleNamespace(name='Simulation Challenge', start_time=0, info={})
        TASK_RUN_TRACKER.begin(task_expired, now=100.0)
        TASK_RUN_TRACKER.archive_if_active(task_expired, now=100.0)
        self.assertIsNone(TASK_RUN_TRACKER.get_active_task_if_named(task_expired.name, now=106.0))
        TASK_RUN_TRACKER.clear_if_active(task_expired)

    def test_echo_tasks_open_screenshots_via_macos_open_not_startfile(self):
        from unittest.mock import PropertyMock
        from src.task.ChangeEchoTask import ChangeEchoTask
        from src.task.EnhanceEchoTask import EnhanceEchoTask

        expected_dir = os.path.abspath('screenshots')

        change_task = ChangeEchoTask.__new__(ChangeEchoTask)
        change_task.info_set = Mock()
        change_task.find_echo_enhance = Mock(return_value=object())
        change_task.is_0_level = Mock(return_value=False)
        change_task.info_get = Mock(side_effect=lambda k: 1 if k == '成功声骸数量' else 0)
        change_task.log_info = Mock()
        change_task.log_error = Mock()
        change_task.tr = lambda s: s

        enhance_task = EnhanceEchoTask.__new__(EnhanceEchoTask)
        enhance_task.info_set = Mock()
        enhance_task.find_echo_enhance = Mock(return_value=object())
        enhance_task.select_0_level_echo = Mock(return_value=False)
        enhance_task.info_get = Mock(side_effect=lambda k: 1 if k == '成功声骸数量' else 0)
        enhance_task.log_info = Mock()
        enhance_task.log_error = Mock()
        enhance_task.tr = lambda s: s

        with patch.object(ChangeEchoTask, 'debug', new_callable=PropertyMock, return_value=False), \
                patch.object(EnhanceEchoTask, 'debug', new_callable=PropertyMock, return_value=False), \
                patch('subprocess.Popen') as mock_popen, \
                patch('src.task.EnhanceEchoTask.clear_folder'):
            change_task.run()
            enhance_task.run()
            self.assertEqual(mock_popen.call_count, 2)
            for call in mock_popen.call_args_list:
                self.assertEqual(call.args, (['/usr/bin/open', expected_dir],))
            change_task.log_error.assert_not_called()
            enhance_task.log_error.assert_not_called()

    def test_headless_show_notification_pops_caution_tone_and_sets_error_flag(self):
        from types import SimpleNamespace
        import ok as ok_pkg
        from src.macos_support.notifications import TASK_RUN_TRACKER

        self.assertTrue(hasattr(ok_pkg, 'HeadlessApp'))
        title = 'Caution · Daily Task Disruption'
        body = 'Disruptions during run (1):\n• recovery triggered'
        TASK_RUN_TRACKER.register_toast_tone(title, body, 'warning')
        fake_nm = Mock()
        fake_app = SimpleNamespace(
            tr=lambda s: s,
            notification_manager=fake_nm,
        )
        ok_pkg.HeadlessApp.show_notification(fake_app, body, title=title, error=False, tray=True)
        fake_nm.notify_system.assert_called_once_with(title, body, error=True, tray=True)
        fake_nm.submit.assert_called_once_with(title, body, None)
        self.assertIsNone(TASK_RUN_TRACKER.pop_toast_tone(title, body))

    def test_crop_frame_for_window_uses_effective_scale_on_downscaled_retina(self):
        from src.macos_support.capture import _crop_frame_for_window

        # 1440pt wide 2x Retina window downscaled to 2560px (effective scale = 2560/1440 ~= 1.7778)
        frame = np.zeros((1650, 2560, 3), dtype=np.uint8)
        frame[:50, :, :] = 240  # uniform 50px title bar ~= 28.125pt at effective scale
        rng = np.random.default_rng(42)
        frame[50:, :, :] = rng.integers(0, 255, size=(1600, 2560, 3), dtype=np.uint8)

        reported = []
        fake_hwnd = Mock()
        fake_hwnd.is_fullscreen = False
        fake_hwnd.scaling = 2.0
        fake_hwnd.window_width = 1440
        fake_hwnd.frame_aspect_ratio = 0.0
        fake_hwnd.report_title_bar_pt.side_effect = reported.append

        with patch('src.macos_support.capture._title_bar_ratio', return_value=0.0):
            cropped = _crop_frame_for_window(frame, fake_hwnd)

        self.assertEqual(cropped.shape[0], 1600)
        self.assertEqual(len(reported), 1)
        self.assertGreaterEqual(reported[0], 27.5)
        self.assertLessEqual(reported[0], 28.8)

    def test_garden_get_skip_picks_card_center_and_clicks_confirm_via_ocr_and_fallbacks(self):
        from ok import Box
        from src.task.GardenTask import GardenTask

        # Bottom-bar garden templates must not be vertically centered on 16:10
        vcenter = set(config.config['template_matching']['vcenter_features'])
        self.assertNotIn('garden_get_skip', vcenter)
        self.assertNotIn('garden_get_confirm_gray', vcenter)

        task = GardenTask.__new__(GardenTask)
        task.garden_features = ['garden_get_skip', 'garden_get_confirm_gray']
        task.garden_priority_features = ['garden_get_skip']
        task.feature_exists = lambda _name: True
        task.tr = lambda s: s
        task.log_info = Mock()
        task.info_set = Mock()
        task.sleep = Mock()
        task.click = Mock()
        task.ocr = Mock()
        task.find_one = Mock()
        task.get_box_by_name = Mock(return_value=Box(877, 668, 29, 39, name='garden_get_confirm_gray'))

        # 1) find_best_garden_feature uses vertical_variance=0.15 for garden_get_skip
        skip_box = Box(663, 667, 33, 42, name='garden_get_skip', confidence=0.865)
        task.find_feature = Mock(return_value=[skip_box])
        found = task.find_best_garden_feature()
        self.assertIs(found, skip_box)
        task.find_feature.assert_called_once_with('garden_get_skip', vertical_variance=0.15)

        # 2) _click_garden_get_confirm prefers OCR match (確認 / 确认 / Confirm)
        for text in ('確認', '确认', '確定', 'Confirm'):
            task.click.reset_mock()
            confirm_ocr = Box(960, 670, 49, 31, name=text)
            task.ocr.return_value = [confirm_ocr]
            self.assertTrue(task._click_garden_get_confirm(skip_box))
            task.click.assert_called_once_with(confirm_ocr, after_sleep=1)
            self.assertEqual(task.ocr.call_args.args, (0.62, 0.72, 0.92, 0.94))

        # 3) Fallback 1: template match shifted inward inside the confirm button
        task.click.reset_mock()
        task.ocr.return_value = []
        tpl_box = Box(877, 668, 29, 39, name='garden_get_confirm_gray')
        task.find_one.return_value = tpl_box
        with patch.object(GardenTask, 'width', new=1276, create=True):
            self.assertTrue(task._click_garden_get_confirm(skip_box))
        task.find_one.assert_called_once_with(
            'garden_get_confirm_gray', horizontal_variance=0.08, vertical_variance=0.15, threshold=0.7,
        )
        task.click.assert_called_once_with(877 + 58, 668 + 19, after_sleep=1)

        # 4) Fallback 2: same horizontal row as skip_box at 0.77 * width
        task.click.reset_mock()
        task.find_one.return_value = None
        with patch.object(GardenTask, 'width', new=1276, create=True):
            self.assertTrue(task._click_garden_get_confirm(skip_box))
        task.click.assert_called_once_with(int(1276 * 0.77), int(skip_box.y + skip_box.height / 2), after_sleep=1)

        # 5) Card fallback in run() clicks (0.5, 0.45), not (0.5, 0.2)
        task.click.reset_mock()
        task.find_one.return_value = None
        task.ensure_main = Mock()
        task.open_garden_weekly_page = Mock()
        task.is_weekly_garden_completed = Mock(return_value=False)
        task.find_best_garden_feature = Mock(return_value=skip_box)
        task._click_garden_get_confirm = Mock(side_effect=StopIteration)
        with patch('src.task.GardenTask.WWOneTimeTask.run'), self.assertRaises(StopIteration):
            task.run()
        self.assertEqual(task.click.call_args_list[-1].args, (0.5, 0.45))

    def test_macos_system_notifier_un_user_notification_center_and_fallback(self):
        from types import SimpleNamespace
        from src.macos_support.notifications import MacOSSystemNotifier

        sent_requests = []
        attached_delegates = []
        fake_content = Mock()
        fake_request = object()
        fake_sound_default = object()
        fake_sound_basso = object()

        class FakeCenter:
            def setDelegate_(self, delegate):
                attached_delegates.append(delegate)

            def addNotificationRequest_withCompletionHandler_(self, req, handler):
                sent_requests.append(req)
                handler(None)

        fake_center = FakeCenter()
        fake_un = SimpleNamespace(
            UNUserNotificationCenter=SimpleNamespace(currentNotificationCenter=lambda: fake_center),
            UNMutableNotificationContent=SimpleNamespace(alloc=lambda: SimpleNamespace(init=lambda: fake_content)),
            UNNotificationSound=SimpleNamespace(
                defaultSound=lambda: fake_sound_default,
                soundNamed_=lambda name: fake_sound_basso if name == 'Basso' else None,
            ),
            UNNotificationRequest=SimpleNamespace(
                requestWithIdentifier_content_trigger_=lambda ident, content, trigger: (ident, content, trigger)
            ),
            UNNotificationPresentationOptionSound=1 << 1,
            UNNotificationPresentationOptionList=1 << 3,
            UNNotificationPresentationOptionBanner=1 << 4,
        )

        # 1) Authorized path delivers natively without invoking osascript
        with patch.dict(sys.modules, {'UserNotifications': fake_un}), \
                patch('src.macos_support.permissions.is_macos_app_bundle', return_value=True), \
                patch('src.macos_support.permissions.get_notification_permission_status', return_value='authorized'), \
                patch('src.macos_support.notifications._ensure_un_delegate', side_effect=lambda c: c.setDelegate_('stub')), \
                patch('src.macos_support.notifications.subprocess.run') as mock_run:
            notifier = MacOSSystemNotifier(app_name='OK-WW', async_dispatch=False)
            with patch.dict(os.environ, {'PYTEST_CURRENT_TEST': '', 'OK_DISABLE_SYSTEM_NOTIFICATIONS': '0'}):
                self.assertTrue(notifier.show('Daily Task', 'Time taken: 1m', error=False))
                self.assertTrue(notifier.show('Daily Task', 'Boom', error=True))
            mock_run.assert_not_called()
            self.assertEqual(len(sent_requests), 2)
            self.assertEqual(len(attached_delegates), 2)
            self.assertEqual(fake_content.setSound_.call_args_list[0].args, (fake_sound_default,))
            self.assertEqual(fake_content.setSound_.call_args_list[1].args, (fake_sound_basso,))

        # 2) Not determined path requests permission first
        with patch.dict(sys.modules, {'UserNotifications': fake_un}), \
                patch('src.macos_support.permissions.is_macos_app_bundle', return_value=True), \
                patch('src.macos_support.permissions.get_notification_permission_status', return_value='not_determined'), \
                patch('src.macos_support.permissions.request_notification_permission', return_value=True) as mock_req, \
                patch('src.macos_support.notifications._ensure_un_delegate'), \
                patch('src.macos_support.notifications.subprocess.run') as mock_run:
            notifier = MacOSSystemNotifier(app_name='OK-WW', async_dispatch=False)
            with patch.dict(os.environ, {'PYTEST_CURRENT_TEST': '', 'OK_DISABLE_SYSTEM_NOTIFICATIONS': '0'}):
                self.assertTrue(notifier.show('Title', 'Body', error=False))
            mock_req.assert_called_once_with(wait=True, timeout=15.0)
            mock_run.assert_not_called()

        # 3) Denied path falls back to osascript
        with patch.dict(sys.modules, {'UserNotifications': fake_un}), \
                patch('src.macos_support.permissions.is_macos_app_bundle', return_value=True), \
                patch('src.macos_support.permissions.get_notification_permission_status', return_value='denied'), \
                patch('src.macos_support.notifications._ensure_un_delegate'), \
                patch('src.macos_support.notifications.subprocess.run', return_value=SimpleNamespace(returncode=0, stderr='')) as mock_run:
            notifier = MacOSSystemNotifier(app_name='OK-WW', async_dispatch=False)
            with patch.dict(os.environ, {'PYTEST_CURRENT_TEST': '', 'OK_DISABLE_SYSTEM_NOTIFICATIONS': '0'}):
                self.assertTrue(notifier.show('Title', 'Body', error=False))
            mock_run.assert_called_once()
            self.assertEqual(mock_run.call_args.args[0][0], '/usr/bin/osascript')

    def test_main_window_show_notification_forces_external_when_system_enabled(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication, QWidget
        import ok.ui.qt.MainWindow as ok_mw

        QApplication.instance() or QApplication([])
        mw = QWidget()
        mw.navigate_tab = Mock()
        fake_nm = Mock()
        fake_nm.system_enabled = True
        mw.notification_manager = fake_nm

        with patch('ok.ui.qt.kit.feedback.show_toast'):
            ok_mw.MainWindow.show_notification(mw, 'Hello', title='Alert', error=False, tray=False)
        fake_nm.notify_system.assert_called_once_with('Alert', 'Hello', False, True)
        fake_nm.submit.assert_called_once_with('Alert', 'Hello', None)

        # When system notifications are disabled, tray=False is preserved
        fake_nm.reset_mock()
        fake_nm.system_enabled = False
        with patch('ok.ui.qt.kit.feedback.show_toast'):
            ok_mw.MainWindow.show_notification(mw, 'Quiet', title='Alert', error=False, tray=False)
        fake_nm.notify_system.assert_called_once_with('Alert', 'Quiet', False, False)
        mw.deleteLater()

    def test_macos_permissions_status_request_marker_and_first_launch_flow(self):
        import tempfile
        from src.macos_support import permissions, permissions_ui

        # open_privacy_settings supports force=True bypassing per-session dedupe
        permissions._OPENED_PANES.clear()
        with patch('src.macos_support.permissions.subprocess.Popen') as mock_popen:
            self.assertTrue(permissions.open_privacy_settings('Notifications'))
            self.assertFalse(permissions.open_privacy_settings('Notifications'))
            self.assertTrue(permissions.open_privacy_settings('Notifications', force=True))
            self.assertEqual(mock_popen.call_count, 2)
        permissions._OPENED_PANES.clear()

        # get_macos_permissions_status & all_granted calculation
        with patch('src.macos_support.permissions.has_screen_recording_permission', return_value=True), \
                patch('src.macos_support.permissions.has_accessibility_permission', return_value=True), \
                patch('src.macos_support.permissions.get_notification_permission_status', return_value='authorized'):
            st = permissions.get_macos_permissions_status()
            self.assertTrue(st['all_granted'])

        with patch('src.macos_support.permissions.has_screen_recording_permission', return_value=True), \
                patch('src.macos_support.permissions.has_accessibility_permission', return_value=False), \
                patch('src.macos_support.permissions.get_notification_permission_status', return_value='not_determined'):
            st = permissions.get_macos_permissions_status()
            self.assertFalse(st['all_granted'])

        # request_all_macos_permissions requests every missing permission
        with patch('src.macos_support.permissions.get_notification_permission_status', return_value='not_determined'), \
                patch('src.macos_support.permissions.request_notification_permission', return_value=True) as mock_req_notif, \
                patch('src.macos_support.permissions.has_screen_recording_permission', return_value=False), \
                patch('src.macos_support.permissions.request_screen_recording_permission', return_value=False) as mock_req_scr, \
                patch('src.macos_support.permissions.has_accessibility_permission', side_effect=[False, False, False]) as mock_ax:
            permissions.request_all_macos_permissions(open_settings_for_missing=False)
            mock_req_notif.assert_called_once()
            mock_req_scr.assert_called_once()
            self.assertTrue(any(call.kwargs.get('prompt') is True for call in mock_ax.call_args_list))

        # Marker persistence + maybe_prompt_first_launch_permissions guards
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertFalse(permissions.has_completed_first_launch_permissions_check(tmpdir))
            self.assertTrue(permissions.mark_first_launch_permissions_checked(tmpdir))
            self.assertTrue(permissions.has_completed_first_launch_permissions_check(tmpdir))

        # Already all granted -> stays silent without opening dialog
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.dict(os.environ, {'PYTEST_CURRENT_TEST': '', 'QT_QPA_PLATFORM': 'cocoa', 'OK_DISABLE_PERMISSION_PROMPT': '0'}), \
                patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
                    'screen_recording': True, 'accessibility': True, 'notifications': 'authorized', 'all_granted': True,
                }), \
                patch('src.macos_support.permissions_ui.show_macos_permissions_dialog') as mock_show:
            self.assertFalse(permissions_ui.check_permissions_on_launch(None, config_dir=tmpdir))
            self.assertFalse(permissions_ui.maybe_prompt_first_launch_permissions(None, config_dir=tmpdir))
            mock_show.assert_not_called()

        # Missing permissions on launch -> opens dialog with auto_request=True EVERY launch (even after marker set)
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.dict(os.environ, {'PYTEST_CURRENT_TEST': '', 'QT_QPA_PLATFORM': 'cocoa', 'OK_DISABLE_PERMISSION_PROMPT': '0'}), \
                patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
                    'screen_recording': False, 'accessibility': True, 'notifications': 'not_determined', 'all_granted': False,
                }), \
                patch('src.macos_support.permissions_ui.show_macos_permissions_dialog') as mock_show:
            self.assertTrue(permissions.mark_first_launch_permissions_checked(tmpdir))
            self.assertTrue(permissions_ui.check_permissions_on_launch(None, config_dir=tmpdir))
            self.assertTrue(permissions_ui.maybe_prompt_first_launch_permissions(None, config_dir=tmpdir))
            self.assertEqual(mock_show.call_count, 2)
            for call in mock_show.call_args_list:
                self.assertTrue(call.kwargs['auto_request'])
                self.assertFalse(call.kwargs['mark_completed'])

    def test_permissions_dialog_and_tray_menu_action(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication, QMainWindow
        from src.macos_support.permissions_ui import MacOSPermissionsDialog
        from src.macos_support.tray_menu import MacOSTrayMenuController

        QApplication.instance() or QApplication([])
        with patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
            'screen_recording': True, 'accessibility': False, 'notifications': 'not_determined', 'all_granted': False,
        }):
            dlg = MacOSPermissionsDialog(locale_name='en_US')
            self.assertEqual(dlg._status_labels['screen_recording'].text(), 'Granted')
            self.assertEqual(dlg._status_labels['accessibility'].text(), 'Missing')
            self.assertEqual(dlg._status_labels['notifications'].text(), 'Not Requested')
            dlg.deleteLater()

        mw = QMainWindow()
        mw.executor = SimpleNamespace(onetime_tasks=[], current_task=None)
        mw.tray = Mock()
        mw.tray.contextMenu.return_value = None
        mw.tray_quit = Mock()
        ctrl = MacOSTrayMenuController(mw)
        with patch('src.macos_support.tray_menu.get_ui_locale_name', return_value='en_US'):
            ctrl.rebuild()
            texts = [a.text() for a in ctrl.menu.actions() if a.text()]
            self.assertIn('Check Permissions…', texts)
            self.assertLess(texts.index('Show OK-WW'), texts.index('Check Permissions…'))
            self.assertLess(texts.index('Check Permissions…'), texts.index('Exit'))
        mw.deleteLater()

    def test_macos_liquid_glass_tokens_qss_accent_and_backdrops(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication
        import importlib
        import ok.ui.qt.MainWindow as ok_mw
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        import ok.ui.qt.kit.window as ok_window
        from src.macos_support import liquid_glass

        QApplication.instance() or QApplication([])

        accent_light = liquid_glass.get_macos_system_accent_color(dark=False)
        accent_dark = liquid_glass.get_macos_system_accent_color(dark=True)
        self.assertIsInstance(accent_light, QColor)
        self.assertIsInstance(accent_dark, QColor)
        self.assertTrue(accent_light.isValid())
        self.assertTrue(accent_dark.isValid())

        for bd in (ok_theme.Backdrop.NONE, ok_theme.Backdrop.MICA, ok_theme.Backdrop.ACRYLIC):
            self.assertTrue(ok_theme.backdrop_supported(bd))
        self.assertEqual(
            set(ok_theme.supported_backdrops()),
            {ok_theme.Backdrop.NONE, ok_theme.Backdrop.MICA, ok_theme.Backdrop.ACRYLIC},
        )

        # Ensure tokens keep valid QColor hex values (except rgba scrim)
        for tokens in (ok_theme.LIGHT_TOKENS, ok_theme.DARK_TOKENS):
            for key, val in tokens.items():
                if key == 'scrim':
                    self.assertTrue(val.startswith('rgba('))
                else:
                    self.assertTrue(QColor(val).isValid(), f'Invalid token color {key}={val}')

        orig_mode = ok_theme.theme.mode
        orig_backdrop = ok_theme.theme.backdrop()
        try:
            for mode in (ok_theme.Theme.LIGHT, ok_theme.Theme.DARK):
                for bd in (ok_theme.Backdrop.ACRYLIC, ok_theme.Backdrop.MICA, ok_theme.Backdrop.NONE):
                    ok_theme.theme.set_theme(mode)
                    ok_theme.theme.set_backdrop(bd)
                    qss = liquid_glass.build_macos_liquid_glass_qss(ok_theme.theme)
                    self.assertIn('Apple macOS Tahoe Liquid Glass Layer', qss)
                    self.assertIn('QFrame#permCard', qss)
                    full_qss = ok_theme.theme.stylesheet()
                    self.assertIn('Apple macOS Tahoe Liquid Glass Layer', full_qss)
                    if bd == ok_theme.Backdrop.NONE:
                        self.assertEqual(ok_theme.theme.background('layer').alpha(), 0)
                    else:
                        self.assertEqual(ok_theme.theme.background('sidebar').alpha(), 0)
                        self.assertGreater(ok_theme.theme.background('layer').alpha(), 150)
        finally:
            ok_theme.theme.set_theme(orig_mode)
            ok_theme.theme.set_backdrop(orig_backdrop)

        self.assertEqual(ok_window.ContentLayer.RADIUS, 16)
        self.assertFalse(ok_window.KitWindow._draws_mica(None))
        mw_accent = ok_mw.MainWindow._system_accent(None)
        self.assertIsInstance(mw_accent, QColor)
        self.assertTrue(mw_accent.isValid())

    def test_macos_apple_widgets_offscreen_paint_and_permissions_dialog(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        import ok.ui.qt.kit.navigation as ok_nav
        import ok.ui.qt.kit.switch as ok_switch
        import importlib
        import ok.ui.qt.kit.tabs as ok_tabs
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        import ok.ui.qt.kit.window as ok_window
        from src.macos_support.permissions_ui import MacOSPermissionsDialog

        app = QApplication.instance() or QApplication([])
        orig_mode = ok_theme.theme.mode
        orig_backdrop = ok_theme.theme.backdrop()
        try:
            win = ok_window.KitWindow()
            win.resize(640, 420)
            nav = ok_nav.NavigationView(win)
            nav.add_section('run', 'Run')
            nav.add_item('tasks', 'Tasks', 'tasks', section='run')
            nav.set_current('tasks')
            tabs = ok_tabs.TabStrip('pill', win)
            tabs.add_tab('all', 'All', count=3)
            tabs.add_tab('daily', 'Daily', count=1)
            tabs.set_current('all')
            sw = ok_switch.Switch(True, win)
            layer = ok_window.ContentLayer(win)
            layer.resize(300, 200)

            with patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
                'screen_recording': True, 'accessibility': False, 'notifications': 'denied', 'all_granted': False,
            }):
                dlg = MacOSPermissionsDialog(locale_name='en_US')
                for mode in (ok_theme.Theme.LIGHT, ok_theme.Theme.DARK):
                    for bd in (ok_theme.Backdrop.ACRYLIC, ok_theme.Backdrop.MICA, ok_theme.Backdrop.NONE):
                        ok_theme.theme.set_theme(mode)
                        ok_theme.theme.set_backdrop(bd)
                        app.processEvents()
                        for w in (win, nav, tabs, sw, layer, dlg):
                            pix = w.grab()
                            self.assertFalse(pix.isNull())
                dlg.deleteLater()
            win.deleteLater()
        finally:
            ok_theme.theme.set_theme(orig_mode)
            ok_theme.theme.set_backdrop(orig_backdrop)

    def test_macos_liquid_glass_appkit_bridge_guards_offscreen(self):
        import types
        from src.macos_support import liquid_glass

        dummy_widget = Mock()
        dummy_widget.winId.return_value = 12345
        dummy_widget._macos_glass_view = None

        # Guarded offscreen / pytest
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen', 'PYTEST_CURRENT_TEST': ''}):
            self.assertFalse(liquid_glass.apply_macos_liquid_glass(dummy_widget))
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'cocoa', 'PYTEST_CURRENT_TEST': 'test_x'}):
            self.assertFalse(liquid_glass.apply_macos_liquid_glass(dummy_widget))

        # Mocked AppKit/objc path for NSGlassEffectView, NSVisualEffectView fallback, and none cleanup
        class FakeGlassView:
            def __init__(self, frame):
                self.frame = frame
                self.style = None
                self.corner_radius = None
                self.clips = None
                self.tint = None
                self.mask = None
                self.removed = False

            @classmethod
            def alloc(cls):
                return cls

            @classmethod
            def initWithFrame_(cls, frame):
                return cls(frame)

            def setAutoresizingMask_(self, mask):
                self.mask = mask

            def setFrame_(self, frame):
                self.frame = frame

            def setStyle_(self, style):
                self.style = style

            def setCornerRadius_(self, radius):
                self.corner_radius = radius

            def setClipsToBounds_(self, clips):
                self.clips = clips

            def setTintColor_(self, color):
                self.tint = color

            def removeFromSuperview(self):
                self.removed = True

        class FakeVisualEffectView:
            def __init__(self, frame):
                self.frame = frame
                self.material = None
                self.blending = None
                self.state = None
                self.mask = None
                self.removed = False

            @classmethod
            def alloc(cls):
                return cls

            @classmethod
            def initWithFrame_(cls, frame):
                return cls(frame)

            def setAutoresizingMask_(self, mask):
                self.mask = mask

            def setFrame_(self, frame):
                self.frame = frame

            def setMaterial_(self, material):
                self.material = material

            def setBlendingMode_(self, mode):
                self.blending = mode

            def setState_(self, state):
                self.state = state

            def removeFromSuperview(self):
                self.removed = True

        fake_superview = Mock()
        fake_superview.bounds.return_value = (0, 0, 800, 600)
        fake_layer = Mock()
        fake_window = Mock()
        fake_window.styleMask.return_value = 0x0F
        fake_window.respondsToSelector_.return_value = True
        fake_ns_view = Mock()
        fake_ns_view.window.return_value = fake_window
        fake_ns_view.superview.return_value = fake_superview
        fake_ns_view.layer.return_value = fake_layer

        fake_objc = types.SimpleNamespace(
            objc_object=lambda c_void_p=None: fake_ns_view,
            lookUpClass=lambda name: FakeGlassView if name == 'NSGlassEffectView' else None,
        )
        fake_appkit = types.SimpleNamespace(
            NSAppearance=Mock(appearanceNamed_=Mock(return_value='dark-appearance')),
            NSAppearanceNameDarkAqua='NSAppearanceNameDarkAqua',
            NSAppearanceNameAqua='NSAppearanceNameAqua',
            NSWindowStyleMaskFullSizeContentView=1 << 15,
            NSWindowTitleHidden=1,
            NSWindowToolbarStyleUnified=3,
            NSColor=Mock(
                clearColor=Mock(return_value='clear'),
                windowBackgroundColor=Mock(return_value='winbg'),
                colorWithSRGBRed_green_blue_alpha_=Mock(return_value='tint'),
            ),
            NSVisualEffectView=FakeVisualEffectView,
            NSVisualEffectMaterialUnderWindowBackground=21,
            NSVisualEffectMaterialSidebar=7,
            NSVisualEffectBlendingModeBehindWindow=0,
            NSVisualEffectStateFollowsWindowActiveState=0,
            NSViewWidthSizable=2,
            NSViewHeightSizable=16,
            NSWindowBelow=-1,
        )

        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'cocoa', 'PYTEST_CURRENT_TEST': ''}), \
                patch.dict(sys.modules, {'objc': fake_objc, 'AppKit': fake_appkit}), \
                patch('src.macos_support.liquid_glass.shiboken6.isValid', return_value=True), \
                patch('src.macos_support.liquid_glass.supports_ns_glass_effect', return_value=True), \
                patch('src.macos_support.liquid_glass.is_reduced_transparency_enabled', return_value=False):
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(dummy_widget, backdrop='acrylic', dark=True))
            glass_view = dummy_widget._macos_glass_view
            self.assertIsInstance(glass_view, FakeGlassView)
            self.assertEqual(glass_view.corner_radius, 16.0)
            fake_window.setTitlebarAppearsTransparent_.assert_called_with(True)
            fake_window.setOpaque_.assert_called_with(False)
            fake_superview.addSubview_positioned_relativeTo_.assert_called_once()

            # Switch to mica -> replaces NSGlassEffectView with NSVisualEffectView
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(dummy_widget, backdrop='mica', dark=False))
            self.assertTrue(glass_view.removed)
            effect_view = dummy_widget._macos_glass_view
            self.assertIsInstance(effect_view, FakeVisualEffectView)
            self.assertEqual(effect_view.material, 21)

            # Switch to none -> removes backdrop view and restores opaque window
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(dummy_widget, backdrop='none', dark=False))
            self.assertTrue(effect_view.removed)
            self.assertIsNone(dummy_widget._macos_glass_view)
            fake_window.setOpaque_.assert_called_with(True)

    def test_macos_liquid_glass_preserves_size_when_style_mask_shrinks_frame(self):
        import types
        from src.macos_support import liquid_glass

        state = {'w': 1200, 'h': 800, 'frame_w': 640, 'frame_h': 480}
        widget = Mock()
        widget.winId.return_value = 999
        widget._macos_glass_view = None
        widget.minimumWidth.return_value = 1120
        widget.minimumHeight.return_value = 720
        widget.width.side_effect = lambda: state['w']
        widget.height.side_effect = lambda: state['h']
        widget.resize.side_effect = lambda w, h: state.update(w=w, h=h)

        fake_superview = Mock()
        fake_superview.bounds.return_value = (0, 0, 1200, 800)
        fake_layer = Mock()
        fake_window = Mock()
        fake_window.styleMask.return_value = 0x0F
        fake_window.respondsToSelector_.return_value = True

        def _fake_set_style_mask(_mask):
            # Simulate AppKit synchronously reporting stale 640x480 frame
            state['w'] = 640
            state['h'] = 480
            state['frame_w'] = 640
            state['frame_h'] = 480

        fake_window.setStyleMask_.side_effect = _fake_set_style_mask
        fake_window.frame.side_effect = lambda: types.SimpleNamespace(
            size=types.SimpleNamespace(width=state['frame_w'], height=state['frame_h'])
        )
        fake_window.setContentSize_.side_effect = lambda sz: state.update(frame_w=sz[0], frame_h=sz[1])

        fake_ns_view = Mock()
        fake_ns_view.window.return_value = fake_window
        fake_ns_view.superview.return_value = fake_superview
        fake_ns_view.layer.return_value = fake_layer

        class FakeVE:
            def __init__(self, frame):
                self.frame = frame

            @classmethod
            def alloc(cls):
                return cls

            @classmethod
            def initWithFrame_(cls, frame):
                return cls(frame)

            def setAutoresizingMask_(self, _m):
                pass

            def setFrame_(self, frame):
                self.frame = frame

            def setMaterial_(self, _m):
                pass

            def setBlendingMode_(self, _m):
                pass

            def setState_(self, _s):
                pass

        fake_objc = types.SimpleNamespace(
            objc_object=lambda c_void_p=None: fake_ns_view,
            lookUpClass=lambda _name: None,
        )
        fake_appkit = types.SimpleNamespace(
            NSAppearance=Mock(appearanceNamed_=Mock(return_value='aqua')),
            NSAppearanceNameDarkAqua='NSAppearanceNameDarkAqua',
            NSAppearanceNameAqua='NSAppearanceNameAqua',
            NSWindowStyleMaskFullSizeContentView=1 << 15,
            NSWindowTitleHidden=1,
            NSWindowToolbarStyleUnified=3,
            NSMakeSize=lambda w, h: (w, h),
            NSColor=Mock(
                clearColor=Mock(return_value='clear'),
                windowBackgroundColor=Mock(return_value='winbg'),
                colorWithSRGBRed_green_blue_alpha_=Mock(return_value='tint'),
            ),
            NSVisualEffectView=FakeVE,
            NSVisualEffectMaterialUnderWindowBackground=21,
            NSVisualEffectMaterialSidebar=7,
            NSVisualEffectBlendingModeBehindWindow=0,
            NSVisualEffectStateFollowsWindowActiveState=0,
            NSViewWidthSizable=2,
            NSViewHeightSizable=16,
            NSWindowBelow=-1,
        )

        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'cocoa', 'PYTEST_CURRENT_TEST': ''}), \
                patch.dict(sys.modules, {'objc': fake_objc, 'AppKit': fake_appkit}), \
                patch('src.macos_support.liquid_glass.shiboken6.isValid', return_value=True), \
                patch('src.macos_support.liquid_glass.supports_ns_glass_effect', return_value=False):
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(widget, backdrop='mica', dark=False))
            fake_window.setContentMinSize_.assert_called_with((1120.0, 720.0))
            fake_window.setMinSize_.assert_called_with((1120.0, 720.0))
            fake_window.setContentSize_.assert_called_with((1200.0, 800.0))
            self.assertEqual((state['w'], state['h']), (1200, 800))
            self.assertEqual(widget._macos_glass_view.frame, (0, 0, 1200, 800))

    def test_macos_min_window_size_stale_config_reset_and_polish(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QApplication
        import ok.ui.qt.MainWindow as ok_mw
        import ok.ui.qt.kit.window as ok_window
        import ok.ui.qt.tasks.tasks_page as ok_tasks_page
        from src.macos_support import qt_ui

        QApplication.instance() or QApplication([])

        self.assertNotIn('SF Pro Text', qt_ui.MACOS_FONT_FAMILY)
        win = ok_window.KitWindow()
        self.assertEqual(win.title_bar.height(), 52)
        win.deleteLater()

        # MainWindow.set_window_size enforces anti-crush minimum and resets stale 640x480 config
        mw = ok_window.KitWindow()
        mw.ok_config = {
            'window_x': 415,
            'window_y': 218,
            'window_width': 640,
            'window_height': 480,
            'window_maximized': False,
            'navigation_expanded': True,
        }
        mw.navigation = Mock()
        mw.apply_navigation_state = lambda: None
        with patch.object(mw, 'screen', return_value=Mock(availableGeometry=lambda: QRect(0, 0, 1470, 849))):
            ok_mw.MainWindow.set_window_size(mw, 900, 600, 800, 500)
        self.assertGreaterEqual(mw.minimumWidth(), qt_ui.MACOS_MIN_WINDOW_WIDTH)
        self.assertGreaterEqual(mw.minimumHeight(), qt_ui.MACOS_MIN_WINDOW_HEIGHT)
        self.assertEqual((mw.minimumWidth(), mw.minimumHeight()), (800, qt_ui.MACOS_MIN_WINDOW_HEIGHT))
        self.assertEqual((mw.width(), mw.height()), (900, 600))
        self.assertEqual(mw.ok_config['window_width'], 0)
        self.assertEqual(mw.ok_config['window_height'], 0)
        self.assertEqual(mw._macos_target_size, (900, 600))

        # Undersized request clamps to compact anti-crush minimum (760x520)
        with patch.object(mw, 'screen', return_value=Mock(availableGeometry=lambda: QRect(0, 0, 1470, 849))):
            ok_mw.MainWindow.set_window_size(mw, 640, 480, 640, 480)
        self.assertEqual((mw.minimumWidth(), mw.minimumHeight()), (qt_ui.MACOS_MIN_WINDOW_WIDTH, qt_ui.MACOS_MIN_WINDOW_HEIGHT))
        self.assertEqual((mw.width(), mw.height()), (qt_ui.MACOS_MIN_WINDOW_WIDTH, qt_ui.MACOS_MIN_WINDOW_HEIGHT))

        # 1200x800 request on 1470x849 screen keeps full 1200x800 size
        with patch.object(mw, 'screen', return_value=Mock(availableGeometry=lambda: QRect(0, 0, 1470, 849))):
            ok_mw.MainWindow.set_window_size(mw, 1200, 800, 1200, 800)
        self.assertEqual((mw.minimumWidth(), mw.minimumHeight()), (1200, 800))
        self.assertEqual((mw.width(), mw.height()), (1200, 800))

        # update_ok_config ignores degenerate sizes below minimumSize()
        mw.ok_config.update({'window_x': 100, 'window_y': 80, 'window_width': 1200, 'window_height': 800})
        with patch.object(mw, 'geometry', return_value=QRect(415, 218, 640, 480)), \
                patch.object(mw, 'isMaximized', return_value=False):
            ok_mw.MainWindow.update_ok_config(mw)
        self.assertEqual((mw.ok_config['window_width'], mw.ok_config['window_height']), (1200, 800))
        mw.deleteLater()

        # TasksPage adapts cleanly with HIG master-detail minimums
        from ok import og
        old_executor = getattr(og, 'executor', None)
        old_tm = getattr(og, 'task_manager', None)
        try:
            og.executor = Mock(
                onetime_tasks=[],
                trigger_tasks=[],
                global_config=Mock(get_all_visible_configs=lambda: []),
            )
            og.task_manager = None
            page = ok_tasks_page.TasksPage()
            self.assertGreaterEqual(page.detail.minimumWidth(), qt_ui.MACOS_TASKS_DETAIL_MIN_WIDTH)
            self.assertGreaterEqual(page.list_holder.width(), qt_ui.MACOS_TASKS_LIST_MIN_WIDTH)
            self.assertLessEqual(page.list_holder.width(), qt_ui.MACOS_TASKS_LIST_MAX_WIDTH)
            page.dispose()
            page.deleteLater()
        finally:
            og.executor = old_executor
            og.task_manager = old_tm

    def test_garden_shop_buys_best_affordable_and_closes(self):
        import numpy as np
        from ok import Box
        from src.task.GardenTask import GardenTask

        from unittest.mock import PropertyMock
        task = object.__new__(GardenTask)
        # Build a synthetic BGR frame with gold bar at (row=0, col=3, cost=8) and purple bar at (row=1, col=0, cost=6)
        frame = np.full((800, 1280, 3), 240, dtype=np.uint8)
        for col_idx, row_idx, bgr in (
            (3, 0, (40, 190, 240)),   # gold
            (0, 1, (210, 90, 180)),   # purple
            (0, 0, (220, 130, 50)),   # blue
            (1, 0, (140, 140, 140)),  # gray/basic
        ):
            cx = GardenTask.SHOP_GRID_COL_XS[col_idx]
            by = GardenTask.SHOP_GRID_ROW_YS[row_idx] + 0.036
            x1, x2 = int((cx - 0.025) * 1280), int((cx + 0.025) * 1280)
            y1, y2 = int((by - 0.01) * 800), int((by + 0.01) * 800)
            frame[y1:y2, x1:x2] = bgr

        crystals_seq = [15, 7, 7, 1, 1, 0, 0]
        idx = {'i': 0}

        def fake_ocr(x1, y1, x2, y2, match=None):
            if match is GardenTask.GARDEN_SHOP_TITLE_TEXT:
                return [Box(200, 100, 120, 30, name='樂園商店')]
            if match is GardenTask.GARDEN_SHOP_BUY_TEXT:
                return [Box(950, 530, 80, 30, name='購買')]
            if match is GardenTask.GARDEN_SHOP_CLOSE_TEXT:
                return [Box(1040, 90, 60, 30, name='關閉')]
            if (x1, y1, x2, y2) == (0.67, 0.08, 0.80, 0.17):
                val = crystals_seq[min(idx['i'], len(crystals_seq) - 1)]
                idx['i'] += 1
                return [Box(900, 90, 40, 30, name=str(val))]
            if (x1, y1, x2, y2) == (0.15, 0.26, 0.64, 0.62):
                out = []
                for col_idx, row_idx, cost in (
                    (0, 0, '1'),
                    (1, 0, '1'),
                    (3, 0, '8'),
                    (0, 1, '6'),
                ):
                    cx = (GardenTask.SHOP_GRID_COL_XS[col_idx] + 0.02) * 1280
                    cy = (GardenTask.SHOP_GRID_ROW_YS[row_idx] + 0.055) * 800
                    out.append(Box(int(cx - 10), int(cy - 10), 20, 20, name=cost))
                return out
            return []

        clicks = []
        task.ocr = fake_ocr
        task.find_one = lambda *a, **k: None
        task.sleep = lambda _s: None
        task.log_info = lambda *a, **k: None
        task.click = lambda x, y=None, after_sleep=0: clicks.append((x, y))

        with patch.object(GardenTask, 'frame', new_callable=PropertyMock, return_value=frame), \
                patch.object(GardenTask, 'width', new_callable=PropertyMock, return_value=1280), \
                patch.object(GardenTask, 'height', new_callable=PropertyMock, return_value=800):
            self.assertTrue(task._is_garden_shop_open())
            bought = task._handle_garden_shop()
        self.assertEqual(bought, 3)
        # Verify close button OCR box was clicked at end
        self.assertTrue(any(isinstance(c[0], Box) and c[0].name == '關閉' for c in clicks))

        # Verify unbuyable slot is skipped without infinite loop
        task2 = object.__new__(GardenTask)
        buy_clicks = []
        task2.sleep = lambda _s: None
        task2.log_info = lambda *a, **k: None
        task2.find_one = lambda *a, **k: None
        task2.click = lambda x, y=None, after_sleep=0: buy_clicks.append((x, y))
        task2.ocr = lambda x1, y1, x2, y2, match=None: (
            [Box(900, 90, 40, 30, name='5')] if (x1, y1, x2, y2) == (0.67, 0.08, 0.80, 0.17)
            else [Box(int((GardenTask.SHOP_GRID_COL_XS[0] + 0.02) * 1280 - 10),
                      int((GardenTask.SHOP_GRID_ROW_YS[0] + 0.055) * 800 - 10), 20, 20, name='3')]
            if (x1, y1, x2, y2) == (0.15, 0.26, 0.64, 0.62)
            else [Box(1040, 90, 60, 30, name='關閉')] if match is GardenTask.GARDEN_SHOP_CLOSE_TEXT
            else [Box(950, 530, 80, 30, name='購買')] if match is GardenTask.GARDEN_SHOP_BUY_TEXT
            else []
        )
        with patch.object(GardenTask, 'frame', new_callable=PropertyMock, return_value=None), \
                patch.object(GardenTask, 'width', new_callable=PropertyMock, return_value=1280), \
                patch.object(GardenTask, 'height', new_callable=PropertyMock, return_value=800):
            self.assertEqual(task2._handle_garden_shop(), 0)
        self.assertEqual(sum(1 for c in buy_clicks if isinstance(c[0], Box) and c[0].name == '購買'), 1)

    def test_garden_blessing_selection_and_confirm(self):
        from ok import Box
        from src.task.GardenTask import GardenTask

        task = object.__new__(GardenTask)
        clicks = []
        blessing_open = {'v': True}

        def fake_ocr(x1, y1, x2, y2, match=None):
            if match is GardenTask.GARDEN_BLESSING_TITLE_TEXT:
                return [Box(640, 200, 120, 30, name='幻夢祝福')] if blessing_open['v'] else []
            if match is GardenTask.GARDEN_CONFIRM_TEXT:
                return [Box(1020, 650, 80, 36, name='確認')]
            return []

        task.ocr = fake_ocr
        task.click = lambda x, y=None, after_sleep=0: (
            clicks.append((x, y)),
            blessing_open.update(v=False) if isinstance(x, Box) and x.name == '確認' else None,
        )
        self.assertTrue(task._is_garden_blessing_open())
        task._choose_first_blessing()
        # Clicked blessing button, card 1, and bottom-right OCR 確認
        self.assertEqual(len(clicks), 3)
        self.assertTrue(isinstance(clicks[2][0], Box) and clicks[2][0].name == '確認')

        # Fallback coordinate when OCR misses confirm text
        clicks_fb = []
        task.ocr = lambda *a, **k: []
        task.click = lambda x, y=None, after_sleep=0: clicks_fb.append((x, y))
        task._select_and_confirm_blessing()
        self.assertEqual(clicks_fb[0], (0.37, 0.52))
        self.assertEqual(clicks_fb[1], (0.83, 0.825))

    def test_macos_tahoe_chrome_hidden_headers_and_system_menu_bar(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QLabel, QMenuBar, QPushButton, QWidget
        import ok.ui.qt.MainWindow as ok_mw
        import ok.ui.qt.kit.navigation as ok_nav
        import ok.ui.qt.kit.window as ok_window
        import ok.ui.qt.tasks.tasks_page as ok_tasks_page
        import ok.ui.qt.shell.log_page as ok_log_page
        import ok.ui.qt.debug.diagnosis_page as ok_diag_page
        import ok.ui.qt.settings.settings_page as ok_settings_page
        from src.macos_support.menu_bar import MacOSMenuBarController
        from ok import og

        QApplication.instance() or QApplication([])

        # Build lightweight MainWindow shell using patched Tahoe toolbar helper
        mw = ok_window.KitWindow()
        mw.ok_config = {'navigation_expanded': False}
        mw.navigation = ok_nav.NavigationView(mw)
        mw.navigation.add_section('run', 'Run')
        mw.navigation.add_item('tasks', 'Tasks', 'tasks', section='run')
        mw.navigation.add_item('log', 'Log', 'file', section='run')
        mw.navigation.set_current('tasks')
        mw._pages = {}

        # Fake run_bar containing the controls moved into TitleBar
        rb = QWidget(mw)
        for attr in (
            'ring', 'task_label', 'elapsed_label', 'cancel_task_button',
            'queue_pill', 'message_label', 'connection_pill', 'executor_button',
        ):
            setattr(rb, attr, QPushButton(attr, rb))
        mw.run_bar = rb

        ok_mw.MainWindow._install_tahoe_toolbar(mw)
        self.assertTrue(mw.title_bar.icon_label.isHidden())
        self.assertTrue(mw.title_bar.title_label.isHidden())
        self.assertTrue(mw.title_bar.badge_label.isHidden())
        self.assertTrue(mw.run_bar.isHidden())
        self.assertEqual(mw.run_bar.height(), 0)
        self.assertIs(mw.run_bar.connection_pill.parentWidget(), mw.title_bar)
        self.assertIs(mw.run_bar.executor_button.parentWidget(), mw.title_bar)
        self.assertIsNotNone(mw._macos_sidebar_toggle)
        self.assertTrue(mw.navigation.collapse_button.isHidden())

        # Sidebar toggle hides/shows full expanded sidebar and persists ok_config
        mw._set_macos_sidebar_visible = lambda v, animate=True: ok_mw.MainWindow._set_macos_sidebar_visible(
            mw, v, animate=animate
        )
        mw._toggle_macos_sidebar = lambda: ok_mw.MainWindow._toggle_macos_sidebar(mw)
        ok_mw.MainWindow._set_macos_sidebar_visible(mw, False)
        self.assertTrue(mw.navigation.isHidden())
        self.assertFalse(mw.ok_config['navigation_expanded'])
        ok_mw.MainWindow._toggle_macos_sidebar(mw)
        self.assertFalse(mw.navigation.isHidden())
        self.assertFalse(mw.navigation.is_compact())
        self.assertTrue(mw.ok_config['navigation_expanded'])

        # TasksPage hides 任務 title and filter_tabs
        old_executor = getattr(og, 'executor', None)
        old_tm = getattr(og, 'task_manager', None)
        try:
            og.executor = Mock(
                onetime_tasks=[],
                trigger_tasks=[],
                global_config=Mock(get_all_visible_configs=lambda: []),
            )
            og.task_manager = None
            tpage = ok_tasks_page.TasksPage()
            tpage.filter_tabs.clear()
            tpage.filter_tabs.add_tab('all', 'All', count=3)
            tpage.filter_tabs.add_tab('onetime', 'On-demand', count=2)
            tpage.filter_tabs.set_current('all')
            self.assertTrue(tpage.title_label.isHidden())
            self.assertTrue(tpage.filter_tabs.isHidden())
            mw.tasks_page = tpage
            mw._pages['tasks'] = tpage
            mw.current_page = lambda: tpage

            # Native QMenuBar controller populates View, Tasks, Page, Window
            mb = QMenuBar()
            ctrl = MacOSMenuBarController(mw, menu_bar=mb)
            menu_titles = [a.text() for a in mb.actions()]
            self.assertEqual(len(menu_titles), 5)
            view_texts = [a.text() for a in ctrl._view_menu.actions() if a.text()]
            self.assertTrue(any('Sidebar' in t or '側邊欄' in t or '侧边栏' in t for t in view_texts))
            task_texts = [a.text() for a in ctrl._tasks_menu.actions() if a.text()]
            self.assertTrue(any('All' in t and '3' in t for t in task_texts))
            self.assertTrue(any('On-demand' in t and '2' in t for t in task_texts))

            # LogPage, DiagnosisPage, SettingsPage hide display labels (and Settings anchor column)
            lpage = ok_log_page.LogPage()
            self.assertFalse(any(l.property('role') == 'display' and not l.isHidden() for l in lpage.findChildren(QLabel)))
            dpage = ok_diag_page.DiagnosisPage(Mock(), debug=False)
            self.assertFalse(any(l.property('role') == 'display' and not l.isHidden() for l in dpage.findChildren(QLabel)))
            spage = ok_settings_page.SettingsPage()
            self.assertFalse(any(l.property('role') == 'display' and not l.isHidden() for l in spage.findChildren(QLabel)))
            if spage.anchors:
                self.assertTrue(spage.anchors[0].parentWidget().isHidden())

            for w in (tpage, lpage, dpage, spage, mb, mw):
                w.deleteLater()
        finally:
            og.executor = old_executor
            og.task_manager = old_tm

    def test_macos_unified_toolbar_alignment_and_apple_motion(self):
        import types
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QEasingCurve, Qt
        from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
        import ok.ui.qt.MainWindow as ok_mw
        import ok.ui.qt.kit.dialogs as ok_dialogs
        import ok.ui.qt.kit.feedback as ok_feedback
        import ok.ui.qt.kit.motion as ok_motion
        import ok.ui.qt.kit.navigation as ok_nav
        import ok.ui.qt.kit.popover as ok_popover
        import ok.ui.qt.kit.switch as ok_switch
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')
        import ok.ui.qt.kit.window as ok_window
        from src.macos_support import liquid_glass, qt_ui

        QApplication.instance() or QApplication([])

        # Reduced motion helper returns bool safely
        fake_ws = Mock()
        fake_ws.accessibilityDisplayShouldReduceMotion.return_value = True
        fake_ak = types.SimpleNamespace(NSWorkspace=Mock(sharedWorkspace=Mock(return_value=fake_ws)))
        with patch.dict(sys.modules, {'AppKit': fake_ak}):
            self.assertTrue(liquid_glass.is_reduced_motion_enabled())
        fake_ws.accessibilityDisplayShouldReduceMotion.return_value = False
        with patch.dict(sys.modules, {'AppKit': fake_ak}):
            self.assertFalse(liquid_glass.is_reduced_motion_enabled())

        # QSS sizing and states for single-line unified toolbar pills (32px content + 2x1px border = 34px)
        qss = liquid_glass.build_macos_liquid_glass_qss(ok_theme.theme)
        self.assertIn('min-width: 32px;', qss)
        self.assertIn('min-height: 32px;', qss)
        self.assertIn('border-radius: 17px;', qss)
        self.assertIn('QPushButton#macSidebarToggle:checked', qss)
        self.assertIn('ConnectionPill:pressed', qss)

        # NSToolbar attached idempotently + WA_ContentsMarginsRespectsSafeArea disabled
        created_toolbars = []

        class FakeToolbar:
            def __init__(self, identifier):
                self.identifier = identifier
                self.display_mode = None
                self.shows_baseline = None
                self.allows_custom = None
                self.autosaves = None

            @classmethod
            def alloc(cls):
                return cls

            @classmethod
            def initWithIdentifier_(cls, identifier):
                tb = cls(identifier)
                created_toolbars.append(tb)
                return tb

            def setDisplayMode_(self, mode):
                self.display_mode = mode

            def setShowsBaselineSeparator_(self, flag):
                self.shows_baseline = flag

            def setAllowsUserCustomization_(self, flag):
                self.allows_custom = flag

            def setAutosavesConfiguration_(self, flag):
                self.autosaves = flag

        state = {'w': 1200, 'h': 800, 'toolbar': None}
        fake_window = Mock()
        fake_window.styleMask.return_value = 0x0F
        fake_window.respondsToSelector_.return_value = True
        fake_window.toolbar.side_effect = lambda: state['toolbar']
        fake_window.setToolbar_.side_effect = lambda tb: state.update(toolbar=tb)
        fake_window.frame.side_effect = lambda: types.SimpleNamespace(
            size=types.SimpleNamespace(width=state['w'], height=state['h'])
        )
        fake_superview = Mock()
        fake_superview.bounds.return_value = (0, 0, 1200, 800)
        fake_ns_view = Mock()
        fake_ns_view.window.return_value = fake_window
        fake_ns_view.superview.return_value = fake_superview
        fake_ns_view.layer.return_value = Mock()

        class FakeVE:
            def __init__(self, frame):
                self.frame = frame

            @classmethod
            def alloc(cls):
                return cls

            @classmethod
            def initWithFrame_(cls, frame):
                return cls(frame)

            def setAutoresizingMask_(self, _m):
                pass

            def setFrame_(self, frame):
                self.frame = frame

            def setMaterial_(self, _m):
                pass

            def setBlendingMode_(self, _m):
                pass

            def setState_(self, _s):
                pass

        widget = Mock()
        widget.winId.return_value = 4242
        widget._macos_glass_view = None
        widget.minimumWidth.return_value = 1120
        widget.minimumHeight.return_value = 720
        widget.width.return_value = 1200
        widget.height.return_value = 800

        fake_objc = types.SimpleNamespace(
            objc_object=lambda c_void_p=None: fake_ns_view,
            lookUpClass=lambda _name: None,
        )
        fake_appkit = types.SimpleNamespace(
            NSToolbar=FakeToolbar,
            NSToolbarDisplayModeIconOnly=2,
            NSAppearance=Mock(appearanceNamed_=Mock(return_value='aqua')),
            NSAppearanceNameDarkAqua='NSAppearanceNameDarkAqua',
            NSAppearanceNameAqua='NSAppearanceNameAqua',
            NSWindowStyleMaskFullSizeContentView=1 << 15,
            NSWindowTitleHidden=1,
            NSWindowToolbarStyleUnified=3,
            NSMakeSize=lambda w, h: (w, h),
            NSColor=Mock(
                clearColor=Mock(return_value='clear'),
                windowBackgroundColor=Mock(return_value='winbg'),
                colorWithSRGBRed_green_blue_alpha_=Mock(return_value='tint'),
            ),
            NSVisualEffectView=FakeVE,
            NSVisualEffectMaterialUnderWindowBackground=21,
            NSVisualEffectMaterialSidebar=7,
            NSVisualEffectBlendingModeBehindWindow=0,
            NSVisualEffectStateFollowsWindowActiveState=0,
            NSViewWidthSizable=2,
            NSViewHeightSizable=16,
            NSWindowBelow=-1,
        )

        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'cocoa', 'PYTEST_CURRENT_TEST': ''}), \
                patch.dict(sys.modules, {'objc': fake_objc, 'AppKit': fake_appkit}), \
                patch('src.macos_support.liquid_glass.shiboken6.isValid', return_value=True), \
                patch('src.macos_support.liquid_glass.supports_ns_glass_effect', return_value=False):
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(widget, backdrop='mica', unified_titlebar=True))
            self.assertTrue(liquid_glass.apply_macos_liquid_glass(widget, backdrop='mica', unified_titlebar=True))

        self.assertEqual(len(created_toolbars), 1)
        tb = created_toolbars[0]
        self.assertEqual(tb.display_mode, 2)
        self.assertFalse(tb.shows_baseline)
        self.assertFalse(tb.allows_custom)
        self.assertFalse(tb.autosaves)
        fake_window.setToolbarStyle_.assert_called_with(3)
        safe_area_attr = getattr(Qt.WidgetAttribute, 'WA_ContentsMarginsRespectsSafeArea', None)
        if safe_area_attr is not None:
            widget.setAttribute.assert_any_call(safe_area_attr, False)

        # TitleBar geometry, margins, #macSidebarToggle size, and sidebar toggle
        mw = ok_window.KitWindow()
        if safe_area_attr is not None:
            self.assertFalse(mw.testAttribute(safe_area_attr))
        self.assertEqual(mw.title_bar.height(), 52)
        m = mw.title_bar.layout().contentsMargins()
        self.assertEqual((m.left(), m.top(), m.right(), m.bottom()), (94, 0, 16, 0))

        mw.ok_config = {'navigation_expanded': False}
        mw.navigation = ok_nav.NavigationView(mw)
        rb = QWidget(mw)
        for attr in (
            'ring', 'task_label', 'elapsed_label', 'cancel_task_button',
            'queue_pill', 'message_label', 'connection_pill', 'executor_button',
        ):
            setattr(rb, attr, QPushButton(attr, rb))
        mw.run_bar = rb
        ok_mw.MainWindow._install_tahoe_toolbar(mw)
        self.assertEqual(mw._macos_sidebar_toggle.width(), 34)
        self.assertEqual(mw._macos_sidebar_toggle.height(), 34)
        self.assertEqual(mw.run_bar.connection_pill.height(), 34)
        self.assertEqual(mw.run_bar.executor_button.height(), 34)

        mw._set_macos_sidebar_visible = lambda v, animate=True: ok_mw.MainWindow._set_macos_sidebar_visible(
            mw, v, animate=animate
        )
        ok_mw.MainWindow._set_macos_sidebar_visible(mw, False, animate=False)
        self.assertFalse(mw._macos_sidebar_target_visible)
        self.assertTrue(mw.navigation.isHidden())
        ok_mw.MainWindow._toggle_macos_sidebar(mw)
        self.assertTrue(mw._macos_sidebar_target_visible)
        self.assertFalse(mw.navigation.isHidden())
        self.assertEqual(mw.navigation.width(), ok_nav.EXPANDED_WIDTH)

        # Fullscreen margin switch
        with patch.object(mw, 'isFullScreen', return_value=True):
            from PySide6.QtCore import QEvent
            mw.changeEvent(QEvent(QEvent.Type.WindowStateChange))
        mf = mw.title_bar.layout().contentsMargins()
        self.assertEqual((mf.left(), mf.top(), mf.right(), mf.bottom()), (16, 0, 16, 0))

        # Apple-tuned kit motion curves & no leaked graphicsEffect in offscreen mode
        stack = ok_motion.AnimatedStackedWidget()
        self.assertEqual(stack._distance, 10)
        self.assertEqual(stack._animation.duration(), 200)
        self.assertEqual(stack._animation.easingCurve().type(), QEasingCurve.Type.OutQuart)

        ind = ok_motion.SlidingIndicator(mw, lambda _i: None)
        self.assertEqual(ind._animation.duration(), 190)
        self.assertEqual(ind._animation.easingCurve().type(), QEasingCurve.Type.OutQuart)

        sw = ok_switch.Switch()
        self.assertEqual(sw._animation.duration(), 170)
        self.assertEqual(sw._animation.easingCurve().type(), QEasingCurve.Type.OutQuart)

        pop = ok_popover.Popover(mw)
        pop.popup(mw._macos_sidebar_toggle, above=False)
        self.assertIsNone(pop.graphicsEffect())
        pop.close_popover()
        self.assertIsNone(pop.graphicsEffect())

        dlg = ok_dialogs.Dialog(mw, 'Title', 'Message')
        dlg.open()
        self.assertIsNone(dlg.panel.graphicsEffect())
        dlg._finish(False, 'cancel')
        self.assertIsNone(dlg.panel.graphicsEffect())

        toast = ok_feedback.Toast('Hello')
        ok_feedback.toast_host(mw).add(toast, 0)
        self.assertIsNone(toast.graphicsEffect())
        toast.close()

        for w in (stack, sw, pop, dlg, mw):
            w.deleteLater()

    def test_macos_updater_versions_selection_sha_script_and_dialog(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from src.macos_support import updater

        # Version parsing and comparisons
        self.assertEqual(updater.parse_version_tuple('v3.8.37-mac.2'), (3, 8, 37, 0, 2))
        self.assertEqual(updater.parse_version_tuple('v3.8.37'), (3, 8, 37, 1, 0))
        self.assertEqual(updater.parse_version_tuple('v4.0-test'), (4, 0, 0, 0, 0))
        self.assertEqual(updater.parse_version_tuple('v4.0.0'), (4, 0, 0, 1, 0))
        self.assertIsNone(updater.parse_version_tuple('dev'))
        self.assertIsNone(updater.parse_version_tuple('dev-12345678'))
        self.assertTrue(updater.is_newer_version('v3.8.37-mac.2', 'v3.8.37-mac.1'))
        self.assertTrue(updater.is_newer_version('v3.8.37', 'v3.8.37-mac.2'))
        self.assertTrue(updater.is_newer_version('v4.0-test', 'v3.8.37-mac.2'))
        self.assertTrue(updater.is_newer_version('v4.0.0', 'v4.0-test'))
        self.assertFalse(updater.is_newer_version('v3.8.37-mac.1', 'v3.8.37-mac.1'))
        self.assertFalse(updater.is_newer_version('v3.8.36-mac.7', 'v3.8.37-mac.1'))
        self.assertFalse(updater.is_newer_version('v3.8.37-mac.2', 'dev'))

        # Release selection skips drafts and picks highest newer DMG release
        releases = [
            {'tag_name': 'v3.9.0', 'draft': True, 'assets': [{'name': 'a.dmg', 'browser_download_url': 'https://x/a.dmg'}]},
            {'tag_name': 'v3.8.37-mac.1', 'draft': False, 'prerelease': True, 'assets': [{'name': 'old.dmg', 'browser_download_url': 'https://x/old.dmg'}]},
            {'tag_name': 'v3.8.37-mac.2', 'draft': False, 'prerelease': True, 'body': 'Notes 2', 'assets': [
                {'name': 'ok-ww-macos-arm64-v3.8.37-mac.2.dmg', 'browser_download_url': 'https://x/m2.dmg', 'size': 104857600},
                {'name': 'ok-ww-macos-arm64-v3.8.37-mac.2.dmg.sha256', 'browser_download_url': 'https://x/m2.sha256'},
            ]},
            {'tag_name': 'v3.8.37-mac.3', 'draft': False, 'prerelease': True, 'body': 'No dmg', 'assets': []},
        ]
        chosen = updater.select_macos_dmg_release(releases, 'v3.8.37-mac.1')
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen['version'], 'v3.8.37-mac.2')
        self.assertEqual(chosen['sha256_url'], 'https://x/m2.sha256')
        self.assertIsNone(updater.select_macos_dmg_release(releases, 'v3.8.37-mac.2'))

        # SHA-256 parsing & verification + skip persistence
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'sample.bin'
            payload = b'ok-ww-macos-updater-test'
            p.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            self.assertEqual(updater.parse_sha256_text(f'{digest}  sample.bin\n'), digest)
            self.assertTrue(updater.verify_file_sha256(p, digest.upper()))
            self.assertFalse(updater.verify_file_sha256(p, '0' * 64))
            self.assertTrue(updater.save_skipped_version('v3.8.37-mac.2', config_dir=tmp))
            self.assertEqual(updater.load_skipped_version(config_dir=tmp), 'v3.8.37-mac.2')

            # Replace & relaunch script quotes paths safely and clears quarantine
            script = updater.build_replace_relaunch_script(
                Path(tmp) / 'staged/OK-WW.app',
                Path('/Applications/OK-WW.app'),
                12345,
                Path(tmp) / 'cleanup dir',
            )
            self.assertIn('PID=12345', script)
            self.assertIn('xattr -dr com.apple.quarantine', script)
            self.assertIn('/usr/bin/open -n', script)
            self.assertIn('mv "$BACKUP" "$TARGET"', script)

            # Dialog offscreen render, skip action, and manual check guard
            QApplication.instance() or QApplication([])
            dlg = updater.MacOSUpdateDialog(chosen, current_version='v3.8.37-mac.1', config_dir=tmp, locale_name='en')
            self.assertLessEqual(dlg.minimumWidth(), 420)
            self.assertEqual(dlg.notes_edit.toPlainText(), 'Notes 2')
            self.assertTrue(dlg.progress_bar.isHidden())
            dlg._on_skip()
            self.assertEqual(updater.load_skipped_version(config_dir=tmp), 'v3.8.37-mac.2')
            dlg.deleteLater()

    def test_macos_compact_help_buttons_hide_inline_descriptions(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMenuBar, QWidget
        import ok.ui.qt.kit.cards as ok_cards
        import ok.ui.qt.settings.config_section as ok_cs
        import ok.ui.qt.tasks.tasks_page as ok_tasks_page
        from ok.util.config import Config, ConfigOption
        from src.macos_support.menu_bar import MacOSMenuBarController
        from src.macos_support.permissions_ui import MacOSPermissionsDialog

        QApplication.instance() or QApplication([])

        # SettingRow hides inline description_label and toggles '?' help_button
        row_with_desc = ok_cards.SettingRow('Aspect Ratio', 'Choose 16:10 or 16:9', QWidget())
        row_with_desc.resize(420, 160)
        row_with_desc.show()
        self.assertTrue(row_with_desc.description_label.isHidden())
        self.assertFalse(row_with_desc.help_button.isHidden())
        self.assertEqual(row_with_desc.help_button.toolTip(), 'Choose 16:10 or 16:9')
        row_with_desc.help_button.click()
        pop = getattr(row_with_desc.window(), '_macos_help_popover', None)
        self.assertIsNotNone(pop)
        self.assertTrue(pop.isVisible())
        pop.close_popover()
        self.assertFalse(pop.isVisible())

        row_no_desc = ok_cards.SettingRow('Simple', None, QWidget())
        self.assertTrue(row_no_desc.description_label.isHidden())
        self.assertTrue(row_no_desc.help_button.isHidden())

        # TaskRow & TaskDetail hide inline description and show '?' only when description exists
        dummy_task = Mock(
            description='Helpful task explanation',
            icon=None,
            group_name=None,
            enabled=False,
            paused=False,
            running=False,
            visible=True,
            config={},
            default_config={},
            config_description={},
            config_type={},
            instructions='',
            is_custom=False,
            show_create_shortcut=False,
        )
        dummy_task.name = 'Test Task'
        trow = ok_tasks_page.TaskRow(dummy_task, True)
        self.assertEqual(trow.height(), 44)
        self.assertTrue(trow.description_label.isHidden())
        self.assertFalse(trow.help_button.isHidden())

        tdetail = ok_tasks_page.TaskDetail()
        tdetail.show_task(dummy_task, True)
        self.assertTrue(tdetail.description_label.isHidden())
        self.assertFalse(tdetail.help_button.isHidden())

        # ConfigSection hides description_label and shows '?'
        opt = ConfigOption('Demo', {'k': False}, description='Section help text')
        cfg = Config('demo_help_test', {'k': False})
        cs = ok_cs.ConfigSection(cfg, opt)
        self.assertTrue(cs.description_label.isHidden())
        self.assertFalse(cs.help_button.isHidden())

        # MacOSPermissionsDialog is compact and replaces inline descriptions with '?' buttons
        with patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
            'screen_recording': True, 'accessibility': False, 'notifications': 'not_determined', 'all_granted': False,
        }):
            pdlg = MacOSPermissionsDialog(locale_name='en')
            self.assertLessEqual(pdlg.minimumWidth(), 420)
            self.assertFalse(pdlg.help_button.isHidden())
            self.assertEqual(set(pdlg._row_help_buttons.keys()), {'screen_recording', 'accessibility', 'notifications'})
            pdlg.deleteLater()

        # Menu bar exposes Check for Updates action
        mb = QMenuBar()
        fake_mw = QWidget()
        fake_mw._pages = {}
        ctrl = MacOSMenuBarController(fake_mw, menu_bar=mb)
        app_texts = [a.text() for a in ctrl._app_menu.actions() if a.text()]
        self.assertTrue(any('Update' in t or '更新' in t for t in app_texts))

        for w in (row_with_desc, row_no_desc, trow, tdetail, cs, mb, fake_mw):
            w.deleteLater()

    def test_macos_hig_layout_hierarchy_alignment_and_responsiveness(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QScrollArea, QSpacerItem
        import ok.ui.qt.about.AboutTab as ok_about
        import ok.ui.qt.debug.diagnosis_page as ok_diag_page
        import ok.ui.qt.kit.cards as ok_cards
        import ok.ui.qt.kit.navigation as ok_nav
        import ok.ui.qt.settings.GlobalConfigTab as ok_gct
        import ok.ui.qt.settings.settings_page as ok_settings_page
        import ok.ui.qt.shell.log_page as ok_log_page
        import ok.ui.qt.tasks.config_editors as ok_editors
        import ok.ui.qt.tasks.tasks_page as ok_tasks_page
        from ok import og
        from ok.util.config import Config, ConfigOption
        from src.macos_support import liquid_glass, qt_ui, updater
        from src.macos_support.permissions_ui import MacOSPermissionsDialog

        app = QApplication.instance() or QApplication([])
        ok_theme = importlib.import_module('ok.ui.qt.kit.theme')

        # Sidebar follows 8pt HIG width & spacing
        self.assertEqual(ok_nav.EXPANDED_WIDTH, 200)
        nav = ok_nav.NavigationView()
        nav.add_section('main', 'Main')
        item = nav.add_item('tasks', 'Tasks', 'tasks', section='main')
        self.assertEqual(nav.width(), 200)
        self.assertEqual(item.height(), 32)
        nav.deleteLater()

        # MultiSelectionEditor stacks cleanly below the title row inside SettingRow
        cfg = Config('hig_mse_test', {'opts': ['A']})
        editor = ok_editors.MultiSelectionEditor(
            {'opts': 'Extra tasks description'},
            ['Check Weekly Garden', 'Auto Farm all Nightmare Nest', 'Merge Echoes'],
            cfg,
            'opts',
        )
        self.assertTrue(editor.control.property('macStackedControl'))
        row = ok_cards.SettingRow('Additional Tasks', 'Runs after daily', editor.control)
        row.set_indent(True)
        self.assertEqual(row.property('indent'), True)
        row.resize(340, 200)
        row.show()
        app.processEvents()
        self.assertTrue(row._macos_stacked)
        self.assertGreaterEqual(editor.control.y(), row.title_label.y() + row.title_label.height() - 1)
        self.assertLessEqual(editor.control.x() + editor.control.width(), row.width() + 1)

        # TasksPage master-detail adapts smoothly without overflow at 760px (sidebar open & closed) and 1200px
        old_executor = getattr(og, 'executor', None)
        old_tm = getattr(og, 'task_manager', None)
        try:
            og.executor = Mock(
                onetime_tasks=[],
                trigger_tasks=[],
                global_config=Mock(get_all_visible_configs=lambda: []),
            )
            og.task_manager = None

            tpage = ok_tasks_page.TasksPage()
            self.assertEqual(tpage.onetime_section.property('look'), 'inset')
            self.assertEqual(tpage.trigger_section.property('look'), 'inset')
            self.assertEqual(tpage.onetime_section.header.height(), 40)

            # 760px window with 200px sidebar open -> TasksPage gets 560px
            tpage.resize(560, 468)
            tpage.show()
            app.processEvents()
            m = tpage.layout().contentsMargins()
            total_needed = m.left() + m.right() + tpage.list_holder.width() + 12 + tpage.detail.minimumWidth()
            self.assertLessEqual(total_needed, 560)

            # 1200px window with sidebar closed -> list caps at 280px
            tpage.resize(1200, 748)
            app.processEvents()
            self.assertEqual(tpage.list_holder.width(), qt_ui.MACOS_TASKS_LIST_MAX_WIDTH)
            self.assertGreaterEqual(tpage.detail.width(), 800)

            # Readable column centering on SettingsPage, GlobalConfigTab, AboutTab
            spage = ok_settings_page.SettingsPage()
            spage.resize(1280, 720)
            spage.show()
            app.processEvents()
            sm = spage.column.contentsMargins()
            self.assertGreater(sm.left(), qt_ui.MACOS_PAGE_MARGIN_H)
            self.assertEqual(sm.left(), sm.right())
            spage.resize(760, 520)
            app.processEvents()
            sm_narrow = spage.column.contentsMargins()
            self.assertEqual(sm_narrow.left(), qt_ui.MACOS_PAGE_MARGIN_H)
            self.assertEqual(sm_narrow.right(), qt_ui.MACOS_PAGE_MARGIN_H)

            gopt = ConfigOption('Demo Tab', {'k': False}, show_at_tab=True)
            gcfg = Config('hig_gct_test', {'k': False})
            gct = ok_gct.GlobalConfigTab(gcfg, gopt)
            gct.resize(1280, 720)
            gct.show()
            app.processEvents()
            g_scroll = gct.findChildren(QScrollArea)[0]
            gm = g_scroll.widget().layout().contentsMargins()
            self.assertGreater(gm.left(), qt_ui.MACOS_PAGE_MARGIN_H)
            self.assertEqual(gm.left(), gm.right())

            about = ok_about.AboutTab(config.config, pyappify_module=Mock())
            about.resize(1280, 720)
            about.show()
            app.processEvents()
            am = about.vBoxLayout.contentsMargins()
            self.assertGreater(am.left(), qt_ui.MACOS_PAGE_MARGIN_H)
            self.assertEqual(am.left(), am.right())

            # LogPage removes orphaned spacer after hidden display label so level_combo aligns with view
            lpage = ok_log_page.LogPage()
            lpage.resize(900, 500)
            lpage.show()
            app.processEvents()
            toolbar = lpage.layout().itemAt(0).layout()
            self.assertFalse(isinstance(toolbar.itemAt(1), QSpacerItem))
            self.assertEqual(lpage.level_combo.x(), lpage.view.x())

            # DiagnosisPage adapts its right Recent sidebar cleanly
            dpage = ok_diag_page.DiagnosisPage(Mock(), debug=False)
            dpage.resize(760, 500)
            dpage.show()
            app.processEvents()
            self.assertEqual(dpage._macos_diag_side.width(), qt_ui.MACOS_DIAG_SIDEBAR_MIN_WIDTH)
            dpage.resize(1280, 720)
            app.processEvents()
            self.assertEqual(dpage._macos_diag_side.width(), qt_ui.MACOS_DIAG_SIDEBAR_MAX_WIDTH)

            # Dialogs use HIG 20px outer margins and theme-aware badge QSS
            with patch('src.macos_support.permissions_ui.get_macos_permissions_status', return_value={
                'screen_recording': True, 'accessibility': False, 'notifications': 'not_determined', 'all_granted': False,
            }):
                pdlg = MacOSPermissionsDialog(locale_name='en')
                pm = pdlg.layout().contentsMargins()
                self.assertEqual((pm.left(), pm.top(), pm.right(), pm.bottom()), (20, 16, 20, 16))
                pdlg.deleteLater()

            udlg = updater.MacOSUpdateDialog(
                {'version': 'v4.0-test', 'body': 'Test notes', 'dmg_size': 104857600},
                current_version='v3.8.37-mac.2',
                locale_name='en',
            )
            um = udlg.layout().contentsMargins()
            self.assertEqual((um.left(), um.top(), um.right(), um.bottom()), (20, 16, 20, 16))
            self.assertEqual(udlg.version_badge.styleSheet(), '')
            self.assertIn('QLabel#updateVersionBadge', liquid_glass.build_macos_liquid_glass_qss(ok_theme.theme))
            udlg.deleteLater()

            tpage.dispose()
            for w in (row, editor, tpage, spage, gct, about, lpage, dpage):
                w.deleteLater()
        finally:
            og.executor = old_executor
            og.task_manager = old_tm


if __name__ == '__main__':
    unittest.main()
