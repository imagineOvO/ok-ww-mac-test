import copy
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import config as app_config


class TestMacOSShortcutAndConfig(unittest.TestCase):
    def tearDown(self):
        import src.macos_support as ms
        if hasattr(ms, 'unregister_macos_shortcut'):
            ms.unregister_macos_shortcut('floating_hud_test')

    def test_macos_config_option_has_floating_defaults_and_preserves_existing_keys(self):
        import src.macos_support as ms

        cfg = copy.deepcopy(app_config.config)
        ms.apply_macos_config(cfg)
        mac_opt = next(opt for opt in cfg['global_configs'] if getattr(opt, 'name', None) == 'macOS Config')
        self.assertEqual(mac_opt.default_config.get('Game Language'), 'Auto')
        self.assertEqual(mac_opt.default_config.get('Screen Aspect Ratio'), 'Auto')
        self.assertNotIn('Floating Mode on Launch', mac_opt.default_config)
        self.assertEqual(mac_opt.default_config.get('Floating Panel Shortcut'), 'Option+Space')
        self.assertEqual(
            mac_opt.config_type['Floating Panel Shortcut'],
            {'type': 'macos_shortcut'},
        )
        self.assertNotIn('Floating Mode on Launch', mac_opt.config_description)
        self.assertIn('Floating Panel Shortcut', mac_opt.config_description)
        self.assertEqual(cfg['window_size'], {
            'width': 920,
            'height': 620,
            'min_width': 760,
            'min_height': 520,
        })

    def test_custom_flags_match_checks_all_four_modifiers_strictly(self):
        import src.macos_support as ms

        mod_bits = {'option': 1 << 19, 'control': 1 << 18, 'shift': 1 << 17, 'command': 1 << 20}
        mask = mod_bits['option'] | mod_bits['control'] | mod_bits['shift'] | mod_bits['command']

        # Exact match + unrelated non-modifier device bits ignored
        self.assertTrue(ms._mac_custom_flags_match({'option'}, mod_bits['option'] | 0x0100, flags_mask=mask, mod_bits=mod_bits))
        # Extra Command modifier must NOT match Option+Space
        self.assertFalse(ms._mac_custom_flags_match({'option'}, mod_bits['option'] | mod_bits['command'], flags_mask=mask, mod_bits=mod_bits))
        # Plain Space must NOT match Option+Space
        self.assertFalse(ms._mac_custom_flags_match({'option'}, 0, flags_mask=mask, mod_bits=mod_bits))
        # Multi-modifier exact match
        self.assertTrue(ms._mac_custom_flags_match({'command', 'shift'}, mod_bits['command'] | mod_bits['shift'], flags_mask=mask, mod_bits=mod_bits))
        self.assertFalse(ms._mac_custom_flags_match({'command', 'shift'}, mod_bits['command'], flags_mask=mask, mod_bits=mod_bits))

    def test_register_macos_shortcut_prefers_carbon_and_falls_back_to_nsevent(self):
        import src.macos_support as ms

        cb = MagicMock()
        # 1) Carbon success path
        with patch.object(ms, '_register_carbon_hotkey', return_value=object()) as mock_reg, \
                patch.object(ms, '_unregister_carbon_hotkey') as mock_unreg:
            backend = ms.register_macos_shortcut('floating_hud_test', 0x31, ('option',), cb)
            self.assertEqual(backend, 'carbon')
            mock_reg.assert_called_once()
            ms.unregister_macos_shortcut('floating_hud_test')
            mock_unreg.assert_called_once()

        # 2) Fallback to NSEvent path when Carbon fails
        fake_appkit = types.SimpleNamespace(
            NSEventModifierFlagOption=1 << 19,
            NSEventModifierFlagControl=1 << 18,
            NSEventModifierFlagShift=1 << 17,
            NSEventModifierFlagCommand=1 << 20,
            NSEventModifierFlagDeviceIndependentFlagsMask=0xFFFF0000,
        )
        with patch.object(ms, '_register_carbon_hotkey', return_value=None), \
                patch.object(ms, 'ensure_cocoa_hotkey_monitor'), \
                patch.dict('sys.modules', {'AppKit': fake_appkit}):
            backend = ms.register_macos_shortcut('floating_hud_test', 0x31, ('option',), cb)
            self.assertEqual(backend, 'nsevent')

            # Matching Option+Space event triggers callback and returns True (swallow locally)
            matching_ev = types.SimpleNamespace(keyCode=lambda: 0x31, modifierFlags=lambda: fake_appkit.NSEventModifierFlagOption)
            self.assertTrue(ms._handle_cocoa_keydown(matching_ev))
            cb.assert_called_once()

            # Cmd+Option+Space must NOT trigger or swallow
            cb.reset_mock()
            combo_ev = types.SimpleNamespace(
                keyCode=lambda: 0x31,
                modifierFlags=lambda: fake_appkit.NSEventModifierFlagOption | fake_appkit.NSEventModifierFlagCommand,
            )
            self.assertFalse(ms._handle_cocoa_keydown(combo_ev))
            cb.assert_not_called()

            # Unregister stops matching
            ms.unregister_macos_shortcut('floating_hud_test')
            self.assertFalse(ms._handle_cocoa_keydown(matching_ev))
            cb.assert_not_called()

    def test_early_log_buffer_captures_and_caps_entries(self):
        import src.macos_support as ms

        ms._EARLY_LOG_BUFFER.clear()
        for i in range(60):
            ms._record_early_log(20, f'msg {i}')
        logs = ms.get_recent_macos_logs()
        self.assertEqual(len(logs), 50)
        self.assertEqual(logs[0], (20, 'msg 10'))
        self.assertEqual(logs[-1], (20, 'msg 59'))


class TestLiquidGlassFloatingBridge(unittest.TestCase):
    def tearDown(self):
        from src.macos_support import liquid_glass as lg
        if hasattr(lg, 'reset_cached_activation_policy'):
            lg.reset_cached_activation_policy()

    def test_configure_macos_floating_panel_sets_nonactivating_fullscreen_flags(self):
        from src.macos_support import liquid_glass as lg

        ns_window = MagicMock()
        ns_window.styleMask.return_value = 0x10
        ns_window.respondsToSelector_.return_value = True
        ns_view = MagicMock()
        ns_view.window.return_value = ns_window
        fake_objc = types.SimpleNamespace(objc_object=MagicMock(return_value=ns_view))
        fake_appkit = types.SimpleNamespace(
            NSWindowStyleMaskNonactivatingPanel=1 << 7,
            NSStatusWindowLevel=25,
            NSWindowCollectionBehaviorCanJoinAllSpaces=1 << 0,
            NSWindowCollectionBehaviorFullScreenAuxiliary=1 << 8,
            NSWindowCollectionBehaviorIgnoresCycle=1 << 6,
        )
        widget = MagicMock()
        widget.winId.return_value = 12345

        with patch.object(lg.sys, 'platform', 'darwin'), \
                patch.object(lg, '_can_apply_native_glass', return_value=True), \
                patch.object(lg, 'apply_macos_liquid_glass', return_value=True) as mock_glass, \
                patch.dict('sys.modules', {'AppKit': fake_appkit, 'objc': fake_objc}):
            ok = lg.configure_macos_floating_panel(widget, dark=True, corner_radius=20.0, order_front=True)

        self.assertTrue(ok)
        ns_window.setStyleMask_.assert_called_once_with(0x10 | (1 << 7))
        ns_window.setFloatingPanel_.assert_called_once_with(True)
        ns_window.setHidesOnDeactivate_.assert_called_once_with(False)
        ns_window.setLevel_.assert_called_once_with(25)
        ns_window.setCollectionBehavior_.assert_called_once_with((1 << 0) | (1 << 8) | (1 << 6))
        ns_window.setMovableByWindowBackground_.assert_called_once_with(False)
        ns_window.setHasShadow_.assert_called_once_with(True)
        ns_window.orderFrontRegardless.assert_called_once()
        mock_glass.assert_called_once_with(
            widget,
            backdrop='acrylic',
            dark=True,
            unified_titlebar=False,
            corner_radius=20.0,
        )

    def test_hide_macos_floating_panel_orders_out(self):
        from src.macos_support import liquid_glass as lg

        ns_window = MagicMock()
        ns_view = MagicMock()
        ns_view.window.return_value = ns_window
        fake_objc = types.SimpleNamespace(objc_object=MagicMock(return_value=ns_view))
        widget = MagicMock()
        widget.winId.return_value = 12345

        with patch.object(lg.sys, 'platform', 'darwin'), \
                patch.object(lg, '_can_apply_native_glass', return_value=True), \
                patch.dict('sys.modules', {'objc': fake_objc}):
            self.assertTrue(lg.hide_macos_floating_panel(widget))
        ns_window.orderOut_.assert_called_once_with(None)

    def test_set_macos_activation_policy_deduplicates_transitions(self):
        from src.macos_support import liquid_glass as lg

        ns_app = MagicMock()
        fake_appkit = types.SimpleNamespace(
            NSApplication=types.SimpleNamespace(sharedApplication=MagicMock(return_value=ns_app)),
            NSApplicationActivationPolicyRegular=0,
            NSApplicationActivationPolicyAccessory=1,
        )
        with patch.object(lg.sys, 'platform', 'darwin'), \
                patch.dict('sys.modules', {'AppKit': fake_appkit}):
            lg.reset_cached_activation_policy()
            self.assertTrue(lg.set_macos_activation_policy(accessory=True))
            self.assertTrue(lg.set_macos_activation_policy(accessory=True))
            ns_app.setActivationPolicy_.assert_called_once_with(1)
            self.assertTrue(lg.set_macos_activation_policy(accessory=False))
            self.assertEqual(ns_app.setActivationPolicy_.call_count, 2)
            ns_app.setActivationPolicy_.assert_called_with(0)


class TestFloatingPanelPureCore(unittest.TestCase):
    def test_shortcut_presets_and_badges(self):
        from src.macos_support import floating_panel as fp

        self.assertEqual(fp.resolve_shortcut_preset('Option+Space'), (0x31, ('option',), '⌥Space'))
        self.assertEqual(fp.shortcut_badge('Option+Space'), '⌥Space')
        self.assertEqual(fp.shortcut_badge('Cmd+Shift+O'), '⌘⇧O')
        self.assertIsNone(fp.resolve_shortcut_preset('Disabled'))
        self.assertEqual(fp.shortcut_badge('Disabled'), '')

    def test_arbitrary_shortcut_parsing_and_qt_key_event_conversion(self):
        from PySide6.QtCore import Qt
        from src.macos_support import floating_panel as fp

        self.assertEqual(fp.parse_macos_shortcut('Cmd+Shift+F'), (0x03, ('command', 'shift'), '⌘⇧F'))
        self.assertEqual(fp.parse_macos_shortcut('Ctrl+Option+1'), (0x12, ('control', 'option'), '⌃⌥1'))
        self.assertEqual(fp.parse_macos_shortcut('F8'), (0x64, (), 'F8'))
        self.assertIsNone(fp.parse_macos_shortcut('Disabled'))
        self.assertIsNone(fp.parse_macos_shortcut(''))
        # Bare non-function keys and Escape are rejected
        self.assertIsNone(fp.parse_macos_shortcut('A'))
        self.assertIsNone(fp.parse_macos_shortcut('Space'))
        self.assertIsNone(fp.parse_macos_shortcut('Escape'))
        self.assertIsNone(fp.parse_macos_shortcut('Cmd+Escape'))

        # Non-darwin Qt modifiers: Control -> control, Meta -> command
        self.assertEqual(
            fp.qt_key_event_to_shortcut(
                Qt.Key.Key_F.value,
                (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier).value,
                is_darwin=False,
            ),
            'Ctrl+Shift+F',
        )
        # macOS Qt modifier swap: ControlModifier -> command, MetaModifier -> control
        self.assertEqual(
            fp.qt_key_event_to_shortcut(
                Qt.Key.Key_O.value,
                (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier).value,
                is_darwin=True,
            ),
            'Cmd+Shift+O',
        )
        # macOS native_vk takes priority so Option dead-keys (e.g. Option+K producing '˚') map cleanly
        self.assertEqual(
            fp.qt_key_event_to_shortcut(
                ord('˚'),
                Qt.KeyboardModifier.AltModifier.value,
                native_vk=0x28,
                is_darwin=True,
            ),
            'Option+K',
        )
        self.assertEqual(
            fp.qt_key_event_to_shortcut(
                0,
                Qt.KeyboardModifier.AltModifier.value,
                native_vk=0x31,
                is_darwin=True,
            ),
            'Option+Space',
        )
        self.assertIsNone(
            fp.qt_key_event_to_shortcut(Qt.Key.Key_A.value, 0, is_darwin=False)
        )
        self.assertIsNone(
            fp.qt_key_event_to_shortcut(Qt.Key.Key_Escape.value, Qt.KeyboardModifier.AltModifier.value, is_darwin=False)
        )

    def test_state_atomic_roundtrip_and_corrupt_json_fallback(self):
        import tempfile
        from pathlib import Path
        from src.macos_support import floating_panel as fp

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'floating_panel.json'
            # Missing file -> defaults
            st = fp.load_panel_state(path)
            self.assertIsNone(st.x)
            self.assertIsNone(st.y)
            self.assertEqual(st.active_tab, 'triggers')

            # Save & reload
            fp.save_panel_state(path, fp.FloatingPanelState(x=980, y=42, active_tab='tasks'))
            loaded = fp.load_panel_state(path)
            self.assertEqual(loaded, fp.FloatingPanelState(x=980, y=42, active_tab='tasks'))
            self.assertFalse(path.with_suffix('.json.tmp').exists())

            # Corrupt JSON falls back cleanly
            path.write_text('{bad json', encoding='utf-8')
            fallback = fp.load_panel_state(path)
            self.assertEqual(fallback.active_tab, 'triggers')
            self.assertIsNone(fallback.x)

    def test_clamp_panel_position_default_and_disconnected_monitor(self):
        from src.macos_support import floating_panel as fp

        # First-run default: top-right with 24pt inset
        x, y = fp.clamp_panel_position(None, None, 360, 480, (0, 25, 1440, 875))
        self.assertEqual((x, y), (1440 - 360 - 24, 25 + 24))

        # Off-screen from unplugged external monitor (3400, 1800) clamped onto 1440x900
        cx, cy = fp.clamp_panel_position(3400, 1800, 360, 480, (0, 0, 1440, 900))
        self.assertEqual((cx, cy), (1440 - 360, 900 - 480))

        # Negative off-screen clamped to origin
        nx, ny = fp.clamp_panel_position(-200, -50, 360, 480, (10, 20, 1440, 900))
        self.assertEqual((nx, ny), (10, 20))

    def test_log_ring_buffer_filters_debug_strips_prefix_and_preserves_cjk(self):
        import logging
        from src.macos_support import floating_panel as fp

        buf = fp.LogRingBuffer(maxlen=50)
        self.assertIsNone(buf.append(logging.DEBUG, 'noisy debug frame', timestamp=1000.0))
        e1 = buf.append(logging.INFO, '2026-12-27 03:00:01,123 INFO Thread-1 AutoCombat:Chars 今汐, 守岸人', timestamp=1000.0)
        e2 = buf.append(logging.WARNING, 'line one\nline two', timestamp=1001.0)
        e3 = buf.append(logging.ERROR, '擷取失敗', timestamp=1002.0)

        self.assertIsNotNone(e1)
        self.assertEqual(e1.level_tag, 'INFO')
        self.assertIn('Chars 今汐, 守岸人', e1.message)
        self.assertNotIn('2026-12-27', e1.message)
        self.assertEqual(e2.level_tag, 'WARN')
        self.assertEqual(e2.message, 'line one line two')
        self.assertEqual(e3.level_tag, 'ERR')
        self.assertEqual(e3.message, '擷取失敗')
        self.assertEqual(len(buf.tail(2)), 2)

        for i in range(60):
            buf.append(logging.INFO, f'row {i}', timestamp=1010.0 + i)
        self.assertEqual(len(buf.entries()), 50)
        self.assertEqual(buf.entries()[-1].message, 'row 59')

    def test_compute_game_status_and_auto_unpause_truth_table(self):
        from src.macos_support import floating_panel as fp

        dm_none = MagicMock()
        dm_none.get_preferred_device.return_value = None
        st = fp.compute_game_status(dm_none, locale='en_US')
        self.assertEqual(st.tone, 'neutral')
        self.assertFalse(st.connected)
        self.assertEqual(st.label, 'No Game')

        st_start = fp.compute_game_status(dm_none, starting=True, locale='zh_TW')
        self.assertEqual(st_start.tone, 'warning')
        self.assertEqual(st_start.label, '啟動中…')

        dm_conn = MagicMock()
        dm_conn.get_preferred_device.return_value = {
            'connected': True, 'nick': 'Wuthering Waves', 'device': 'windows', 'resolution': '1280x832'
        }
        dm_conn.get_preferred_capture.return_value = 'SCK'
        st_conn = fp.compute_game_status(dm_conn, window_visible=True, width=1280, height=832, fps=30.0, locale='en_US')
        self.assertEqual(st_conn.tone, 'success')
        self.assertTrue(st_conn.connected)
        self.assertEqual(st_conn.label, '1280×832')
        self.assertIn('SCK', st_conn.tooltip)
        self.assertIn('30', st_conn.tooltip)

        # Connected without dimensions
        dm_conn.get_preferred_device.return_value = {'connected': True, 'nick': 'Wuthering Waves', 'device': 'windows'}
        st_nodim = fp.compute_game_status(dm_conn, window_visible=True, width=0, height=0, locale='en_US')
        self.assertEqual(st_nodim.label, 'Connected')

        # Auto-unpause truth table
        self.assertTrue(fp.should_auto_unpause_on_trigger(True, True, True))
        self.assertFalse(fp.should_auto_unpause_on_trigger(True, True, False))
        self.assertFalse(fp.should_auto_unpause_on_trigger(True, False, True))
        self.assertFalse(fp.should_auto_unpause_on_trigger(False, True, True))

    def test_task_action_gesture_controller_all_transitions(self):
        from src.macos_support import floating_panel as fp

        now = [10.0]
        g = fp.TaskActionGestureController(clock=lambda: now[0])

        # Idle -> start
        self.assertEqual(g.on_press('idle'), 'none')
        now[0] += 0.08
        self.assertEqual(g.on_release('idle'), 'start')

        # Queued -> stop
        self.assertEqual(g.on_press('queued'), 'none')
        now[0] += 0.08
        self.assertEqual(g.on_release('queued'), 'stop')

        # Running: 1x tap (<300ms) -> pause immediately
        self.assertEqual(g.on_press('running'), 'none')
        now[0] += 0.12
        self.assertEqual(g.on_release('running'), 'pause')

        # 2nd tap within 450ms (even though task is now paused) -> escalate to stop!
        now[0] += 0.20
        self.assertEqual(g.on_press('paused'), 'stop')
        now[0] += 0.05
        self.assertEqual(g.on_release('paused'), 'none')

        # Running: hold 2.0s -> ring progresses and stops ONCE; release at 2.3s does NOT double-fire
        g.reset()
        self.assertEqual(g.on_press('running'), 'none')
        now[0] += 1.0
        prog, act = g.tick('running')
        self.assertAlmostEqual(prog, 0.5, places=2)
        self.assertEqual(act, 'none')
        now[0] += 1.0
        prog, act = g.tick('running')
        self.assertAlmostEqual(prog, 1.0, places=2)
        self.assertEqual(act, 'stop')
        now[0] += 0.3
        self.assertEqual(g.on_release('running'), 'none')

        # Running: release at 1.2s cancels ring safely with no action
        g.reset()
        self.assertEqual(g.on_press('running'), 'none')
        now[0] += 1.2
        self.assertEqual(g.on_release('running'), 'none')
        self.assertFalse(g.is_holding())

        # Paused (well after escalation window): 1x tap -> resume; 2.0s hold -> stop
        now[0] += 2.0
        self.assertEqual(g.on_press('paused'), 'none')
        now[0] += 0.10
        self.assertEqual(g.on_release('paused'), 'resume')

        now[0] += 2.0
        self.assertEqual(g.on_press('paused'), 'none')
        now[0] += 2.0
        prog, act = g.tick('paused')
        self.assertEqual(act, 'stop')
        self.assertEqual(g.on_release('paused'), 'none')


class TestFloatingHudWidgetsOffscreen(unittest.TestCase):
    def setUp(self):
        import os, tempfile
        from pathlib import Path
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        self.tmp = tempfile.TemporaryDirectory()
        self.state_path = Path(self.tmp.name) / 'floating_panel.json'

    def tearDown(self):
        self.tmp.cleanup()

    def _make_fake_env(self):
        trigger_task = MagicMock()
        trigger_task.name = '⚔️ Auto Combat'
        trigger_task.visible = True
        trigger_task.enabled = False
        trigger_task.paused = False
        trigger_task.running = False
        trigger_task.icon = None
        trigger_task.group_name = None

        daily = MagicMock()
        daily.name = '📅 Daily Task'
        daily.visible = True
        daily.enabled = False
        daily.paused = False
        daily.running = False
        daily.first_run_alert = None
        daily.config = {}
        daily.icon = None
        daily.group_name = 'Daily Activities'

        executor = MagicMock()
        executor.trigger_tasks = [trigger_task]
        executor.onetime_tasks = [daily]
        executor.current_task = None
        executor.paused = True
        executor.waiting_for_task.return_value = None

        dm = MagicMock()
        dm.get_preferred_device.return_value = {
            'connected': True, 'nick': 'Wuthering Waves', 'device': 'windows', 'resolution': '1280x832'
        }
        dm.get_preferred_capture.return_value = 'SCK'

        start_ctrl = MagicMock()
        start_ctrl.is_task_pending.return_value = False
        fake_app = MagicMock()
        fake_app.start_controller = start_ctrl

        mw = MagicMock()
        mw.executor = executor
        mw.global_config = MagicMock()
        mw.global_config.get_config.return_value = {
            'Floating Mode on Launch': True,
            'Floating Panel Shortcut': 'Option+Space',
        }
        mw.isMinimized.return_value = False
        mw.isVisible.return_value = False
        return mw, executor, dm, fake_app, start_ctrl, trigger_task, daily

    def _build_controller(self):
        from PySide6.QtWidgets import QApplication
        from ok import og
        from src.macos_support import floating_panel as fp

        QApplication.instance() or QApplication([])
        mw, executor, dm, fake_app, start_ctrl, trigger_task, daily = self._make_fake_env()
        og_patch = patch.multiple(og, executor=executor, device_manager=dm, app=fake_app, task_manager=None)
        og_patch.start()
        self.addCleanup(og_patch.stop)
        with patch('src.macos_support.register_macos_shortcut', return_value='carbon') as mock_reg, \
                patch('src.macos_support.unregister_macos_shortcut'), \
                patch('src.macos_support.floating_panel.set_macos_activation_policy') as mock_pol, \
                patch('src.macos_support.floating_panel.configure_macos_floating_panel', return_value=True), \
                patch('src.macos_support.floating_panel.hide_macos_floating_panel', return_value=True):
            ctrl = fp.install_floating_hud(mw, state_path=self.state_path)
            self.addCleanup(ctrl.dispose)
            return ctrl, mw, executor, dm, start_ctrl, trigger_task, daily, mock_reg, mock_pol

    def test_panel_layout_has_no_close_button_and_switches_tabs_persisting_state(self):
        from PySide6.QtWidgets import QPushButton
        from src.macos_support import floating_panel as fp

        ctrl, *_ = self._build_controller()
        panel = ctrl.panel
        self.assertEqual(panel.width(), fp.PANEL_WIDTH)
        self.assertEqual(panel.height(), fp.PANEL_HEIGHT)
        self.assertIsNotNone(panel.expand_button)
        self.assertIsNotNone(panel.master_toggle_button)
        self.assertIsNotNone(panel.status_pill)
        # Ensure zero close ('×' / '✕' / 'Close') buttons exist anywhere on the panel
        for btn in panel.findChildren(QPushButton):
            self.assertNotIn(btn.text().strip(), ('×', '✕', 'x', 'X', 'Close', '關閉', '关闭'))

        self.assertEqual(panel.tab_stack.currentIndex(), 0)
        panel.tasks_tab_btn.click()
        self.assertEqual(panel.tab_stack.currentIndex(), 1)
        self.assertEqual(fp.load_panel_state(self.state_path).active_tab, 'tasks')

    def test_trigger_switch_auto_unpauses_only_when_game_connected(self):
        ctrl, _mw, executor, dm, start_ctrl, trigger_task, _daily, *_ = self._build_controller()
        panel = ctrl.panel

        mock_set = MagicMock()
        fake_tp = types.SimpleNamespace(set_trigger_enabled=mock_set)
        with patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}):
            # Connected + paused -> auto-unpauses via start_controller.start()
            executor.paused = True
            dm.get_preferred_device.return_value = {'connected': True, 'nick': 'WW', 'device': 'windows'}
            panel._on_trigger_toggled(trigger_task, True)
            mock_set.assert_called_once_with(trigger_task, True)
            start_ctrl.start.assert_called_once()

            # Disconnected + paused -> does NOT launch game unexpectedly
            mock_set.reset_mock()
            start_ctrl.start.reset_mock()
            dm.get_preferred_device.return_value = {'connected': False, 'nick': 'WW', 'device': 'windows'}
            panel._on_trigger_toggled(trigger_task, True)
            mock_set.assert_called_once_with(trigger_task, True)
            start_ctrl.start.assert_not_called()

    def test_onetime_task_gesture_button_pause_doubletap_stop_and_2s_hold_never_hides_panel(self):
        ctrl, _mw, _executor, _dm, _start_ctrl, _trigger, daily, *_ = self._build_controller()
        panel = ctrl.panel
        panel.show_floating()
        self.assertTrue(panel.isVisible())

        mock_start = MagicMock()
        mock_stop = MagicMock()
        fake_tp = types.SimpleNamespace(start_task=mock_start, stop_task=mock_stop)
        with patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}):
            panel._on_task_action(daily, 'start')
            mock_start.assert_called_once()
            self.assertTrue(panel.isVisible())

            # Running -> pause
            daily.enabled = True
            daily.running = True
            daily.paused = False
            panel._on_task_action(daily, 'pause')
            daily.pause.assert_called_once()
            self.assertTrue(panel.isVisible())

            # Double-tap / 2s hold -> stop (never hides)
            panel._on_task_action(daily, 'stop')
            mock_stop.assert_called_once_with(daily)
            self.assertTrue(panel.isVisible())

            # Exercise _TaskGestureButton paint & hold timer paths directly
            _t, _row, btn, _badge = panel.task_rows[0]
            btn.set_task_state('running')
            btn._ring_progress = 0.5
            btn.repaint()
            btn._ring_progress = 0.8
            btn.repaint()
            emitted = []
            btn.action_triggered.connect(emitted.append)
            btn._gesture.reset()
            btn._gesture._press_ts = 0.0
            btn._gesture._press_state = 'running'
            btn._gesture._clock = lambda: 2.0
            btn._on_hold_tick()
            btn._gesture._clock = lambda: 2.3
            self.assertEqual(btn._gesture.on_release('running'), 'none')
            self.assertEqual(emitted, ['stop'])

    def test_double_tap_on_task_gesture_button_survives_refresh_tasks(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        ctrl, _mw, _executor, _dm, _start_ctrl, _trigger, daily, *_ = self._build_controller()
        panel = ctrl.panel
        daily.enabled = True
        daily.running = True
        daily.paused = False
        panel.refresh_tasks()

        _t, _row, btn, _badge = panel.task_rows[0]
        now = [100.0]
        btn._gesture._clock = lambda: now[0]

        def _fake_pause():
            daily.running = False
            daily.paused = True

        daily.pause.side_effect = _fake_pause
        mock_stop = MagicMock()
        fake_tp = types.SimpleNamespace(start_task=MagicMock(), stop_task=mock_stop)

        def _mouse_ev(ev_type):
            pt = QPointF(btn.width() / 2.0, btn.height() / 2.0)
            return QMouseEvent(ev_type, pt, pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

        with patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}):
            # Tap 1 (100ms): running -> pause, triggering refresh_tasks() inside _on_task_action
            btn.mousePressEvent(_mouse_ev(QMouseEvent.Type.MouseButtonPress))
            now[0] += 0.10
            btn.mouseReleaseEvent(_mouse_ev(QMouseEvent.Type.MouseButtonRelease))
            daily.pause.assert_called_once()
            # Ensure widget stayed alive & same instance
            self.assertIs(panel.task_rows[0][2], btn)

            # Tap 2 (200ms later, within 450ms window): must escalate to stop, NOT unpause!
            now[0] += 0.20
            btn.mousePressEvent(_mouse_ev(QMouseEvent.Type.MouseButtonPress))
            now[0] += 0.05
            btn.mouseReleaseEvent(_mouse_ev(QMouseEvent.Type.MouseButtonRelease))
            mock_stop.assert_called_once_with(daily)
            daily.unpause.assert_not_called()

    def test_onetime_task_first_run_alert_opens_full_window(self):
        ctrl, mw, _executor, _dm, _start_ctrl, _trigger, daily, *_ = self._build_controller()
        daily.first_run_alert = 'Confirm once before running'
        daily.config = {}

        mock_start = MagicMock()
        fake_tp = types.SimpleNamespace(start_task=mock_start, stop_task=MagicMock())
        with patch.object(ctrl, 'open_full_window') as mock_open, \
                patch.dict('sys.modules', {'ok.ui.qt.tasks.tasks_page': fake_tp}):
            ctrl.panel._on_task_action(daily, 'start')
            mock_open.assert_called_once()
            mock_start.assert_called_once_with(daily, mw)

    def test_master_toggle_button_starts_and_pauses_executor(self):
        ctrl, _mw, executor, _dm, start_ctrl, *_ = self._build_controller()
        executor.paused = True
        ctrl.panel.refresh_master_button()
        ctrl.panel._on_master_toggle_clicked()
        start_ctrl.start.assert_called_once()

        executor.paused = False
        executor.current_task = None
        ctrl.panel.refresh_master_button()
        ctrl.panel._on_master_toggle_clicked()
        executor.pause.assert_called_once()

    def test_floating_panel_has_no_log_section_uses_kit_switch_and_never_clips_toggles_on_long_titles(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication, QCheckBox
        from ok.ui.qt.kit.switch import Switch as KitSwitch
        from src.macos_support import floating_panel as fp

        ctrl, _mw, executor, _dm, _sc, trigger_task, daily, *_ = self._build_controller()
        trigger_task.name = '⚔️ 超级长名称触发任务测试(仅用于验证绝对不会遮挡右侧开关按钮)'
        long_task = MagicMock()
        long_task.name = '🎛️ 批量修改声骸主属性(仅支持简中游戏语言)'
        long_task.visible = True
        long_task.enabled = False
        long_task.paused = False
        long_task.running = False
        long_task.first_run_alert = None
        long_task.config = {}
        long_task.icon = None
        long_task.group_name = 'Echo Management'
        executor.onetime_tasks = [daily, long_task] + [
            MagicMock(
                name=f'Task {i}',
                visible=True,
                enabled=False,
                paused=False,
                running=False,
                first_run_alert=None,
                config={},
                icon=None,
                group_name=None,
            )
            for i in range(11)
        ]
        for i, extra in enumerate(executor.onetime_tasks[2:]):
            extra.name = f'📅 测试任务 #{i + 1}'

        panel = ctrl.panel
        self.assertEqual(panel.width(), 380)
        self.assertEqual(panel.height(), 420)
        self.assertFalse(hasattr(panel, 'log_card'))
        self.assertFalse(hasattr(panel, 'log_view'))

        ss = panel.styleSheet()
        self.assertIn('QScrollBar:vertical', ss)
        self.assertIn('width: 7px', ss)
        self.assertIn('QScrollBar::add-line:vertical', ss)

        panel.refresh_tasks()
        panel.show_floating()
        QApplication.processEvents()

        # Trigger tab: must use real KitSwitch (not QCheckBox) and fit inside viewport
        panel.set_active_tab('triggers', persist=False)
        QApplication.processEvents()
        trig_vp = panel._triggers_container.viewport()
        self.assertGreater(len(panel.trigger_rows), 0)
        for task, row in panel.trigger_rows:
            sw = panel._trigger_switches[id(task)]
            self.assertIsInstance(sw, KitSwitch)
            self.assertNotIsInstance(sw, QCheckBox)
            self.assertLessEqual(row.width(), trig_vp.width())
            sw_right = sw.mapTo(row, QPoint(sw.width(), 0)).x()
            self.assertLessEqual(sw_right, row.width())

        # Tasks tab: 13 rows activate scrollbar; long CJK title must elide instead of clipping button
        panel.set_active_tab('tasks', persist=False)
        QApplication.processEvents()
        task_vp = panel._tasks_container.viewport()
        self.assertEqual(len(panel.task_rows), 13)
        self.assertGreater(panel._tasks_container.verticalScrollBar().maximum(), 0)
        for _task, row, btn, _badge in panel.task_rows:
            self.assertLessEqual(row.width(), task_vp.width())
            btn_right = btn.mapTo(row, QPoint(btn.width(), 0)).x()
            self.assertLessEqual(btn_right, row.width())

    def test_shortcut_recorder_editor_records_clears_cancels_and_hotswaps_without_restart(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
        from src.macos_support.shortcut_editor import ShortcutRecorderEditor
        from src.macos_support import floating_panel as fp

        QApplication.instance() or QApplication([])
        ctrl, mw, *_ = self._build_controller()
        from ok import og
        og.app.tr.side_effect = lambda s: s
        mac_cfg = {'Floating Panel Shortcut': 'Option+Space'}
        mw.global_config.get_config.return_value = mac_cfg

        # Lightweight dict-like config wrapper matching ok-script Config API
        class FakeConfig(dict):
            def get_default(self, k):
                return 'Option+Space'

        cfg = FakeConfig({'Floating Panel Shortcut': 'Option+Space'})
        mac_cfg_ref = mac_cfg

        class _ConfigProxy(FakeConfig):
            def __setitem__(self, k, v):
                super().__setitem__(k, v)
                mac_cfg_ref[k] = v

        proxy = _ConfigProxy({'Floating Panel Shortcut': 'Option+Space'})
        editor = ShortcutRecorderEditor({'Floating Panel Shortcut': 'desc'}, proxy, 'Floating Panel Shortcut')
        self.addCleanup(editor.deleteLater)

        self.assertEqual(editor.recorder_button.text(), '⌥Space')

        with patch('src.macos_support.register_macos_shortcut', return_value='carbon') as mock_reg, \
                patch('src.macos_support.unregister_macos_shortcut') as mock_unreg:
            # Start recording pauses active shortcut
            editor.start_recording()
            self.assertTrue(editor._recording)
            mock_unreg.assert_called_with(fp.SHORTCUT_NAME)

            # Escape cancels recording and restores Option+Space immediately
            esc_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            editor.eventFilter(editor.recorder_button, esc_ev)
            self.assertFalse(editor._recording)
            self.assertEqual(proxy['Floating Panel Shortcut'], 'Option+Space')
            mock_reg.assert_called_with(fp.SHORTCUT_NAME, 0x31, ('option',), ctrl._on_hotkey_fired)

            # Record Ctrl+Shift+F -> saves AND hot-swaps live without restart
            mock_reg.reset_mock()
            editor.start_recording()
            combo_ev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_F,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            editor.eventFilter(editor.recorder_button, combo_ev)
            self.assertFalse(editor._recording)
            expected = 'Cmd+Shift+F' if sys.platform == 'darwin' else 'Ctrl+Shift+F'
            expected_mods = ('command', 'shift') if sys.platform == 'darwin' else ('control', 'shift')
            self.assertEqual(proxy['Floating Panel Shortcut'], expected)
            mock_reg.assert_called_with(fp.SHORTCUT_NAME, 0x03, expected_mods, ctrl._on_hotkey_fired)

            # Clear button disables and unregisters immediately
            mock_reg.reset_mock()
            mock_unreg.reset_mock()
            editor.clear_button.click()
            self.assertEqual(proxy['Floating Panel Shortcut'], 'Disabled')
            self.assertFalse(editor.clear_button.isEnabled())
            mock_unreg.assert_called_with(fp.SHORTCUT_NAME)
            mock_reg.assert_not_called()

            # Reset Config -> update_value() hot-swaps back to Option+Space
            proxy['Floating Panel Shortcut'] = 'Option+Space'
            editor.update_value()
            self.assertTrue(editor.clear_button.isEnabled())
            self.assertEqual(editor.recorder_button.text(), '⌥Space')
            mock_reg.assert_called_with(fp.SHORTCUT_NAME, 0x31, ('option',), ctrl._on_hotkey_fired)

    def test_shortcut_recorder_darwin_synthetic_vs_native_vk_zero(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
        from src.macos_support.shortcut_editor import ShortcutRecorderEditor
        from src.macos_support import floating_panel as fp

        QApplication.instance() or QApplication([])
        ctrl, mw, *_ = self._build_controller()
        from ok import og
        og.app.tr.side_effect = lambda s: s
        mac_cfg = {'Floating Panel Shortcut': 'Option+Space'}
        mw.global_config.get_config.return_value = mac_cfg

        class _ConfigProxy(dict):
            def get_default(self, _k):
                return 'Option+Space'

            def __setitem__(self, k, v):
                super().__setitem__(k, v)
                mac_cfg[k] = v

        proxy = _ConfigProxy({'Floating Panel Shortcut': 'Option+Space'})
        editor = ShortcutRecorderEditor({'Floating Panel Shortcut': 'desc'}, proxy, 'Floating Panel Shortcut')
        self.addCleanup(editor.deleteLater)

        with patch.object(sys, 'platform', 'darwin'), \
                patch('src.macos_support.register_macos_shortcut', return_value='carbon') as mock_reg, \
                patch('src.macos_support.unregister_macos_shortcut'):
            # 1) Synthetic 3-arg QKeyEvent (nativeVirtualKey=0, nativeModifiers=0, spontaneous=False)
            #    must NOT be misread as kVK_ANSI_A (0x00) on macOS.
            editor.start_recording()
            syn_ev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_F,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            editor.eventFilter(editor.recorder_button, syn_ev)
            self.assertEqual(proxy['Floating Panel Shortcut'], 'Cmd+Shift+F')
            mock_reg.assert_called_with(fp.SHORTCUT_NAME, 0x03, ('command', 'shift'), ctrl._on_hotkey_fired)

            # 2) Real macOS Option+A dead-key ('å') carrying kVK_ANSI_A=0x00 plus nativeModifiers
            #    must STILL resolve to Option+A (keycode 0x00).
            mock_reg.reset_mock()
            editor.start_recording()
            native_a_ev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Aring,
                Qt.KeyboardModifier.AltModifier,
                0,
                0x00,
                0x80000,
            )
            editor.eventFilter(editor.recorder_button, native_a_ev)
            self.assertEqual(proxy['Floating Panel Shortcut'], 'Option+A')
            mock_reg.assert_called_with(fp.SHORTCUT_NAME, 0x00, ('option',), ctrl._on_hotkey_fired)

    def test_mutual_exclusivity_between_floating_panel_and_full_window(self):
        ctrl, mw, *_ = self._build_controller()
        mw_visible = [False]
        mw.isVisible.side_effect = lambda: mw_visible[0]
        mw.show.side_effect = lambda: mw_visible.__setitem__(0, True)
        mw.hide.side_effect = lambda: mw_visible.__setitem__(0, False)

        with patch('src.macos_support.floating_panel.set_macos_activation_policy') as mock_pol, \
                patch('src.macos_support.floating_panel.configure_macos_floating_panel', return_value=True), \
                patch('src.macos_support.floating_panel.hide_macos_floating_panel', return_value=True), \
                patch('src.macos_support.unregister_macos_shortcut') as mock_unreg:
            # Launch into floating mode: panel visible, MainWindow hidden, Regular policy (Dock dot always on)
            ctrl.enter_floating_mode_on_launch()
            mock_pol.assert_called_with(accessory=False)
            self.assertTrue(ctrl.panel.isVisible())
            self.assertFalse(mw.isVisible())

            # Opening Full Window hides floating panel, keeps Regular policy, shows MainWindow
            ctrl.open_full_window()
            mock_pol.assert_called_with(accessory=False)
            self.assertFalse(ctrl.panel.isVisible())
            self.assertTrue(mw.isVisible())

            # Switching back to floating window hides MainWindow, keeps Regular policy, shows panel
            ctrl.switch_to_floating_window()
            mock_pol.assert_called_with(accessory=False)
            self.assertFalse(mw.isVisible())
            self.assertTrue(ctrl.panel.isVisible())

            # Toggle while MainWindow is visible switches straight to floating (hides MainWindow)
            ctrl.panel.hide_floating()
            mw_visible[0] = True
            self.assertFalse(ctrl.panel.isVisible())
            ctrl.toggle_floating_panel()
            self.assertFalse(mw.isVisible())
            self.assertTrue(ctrl.panel.isVisible())

            # Toggle again hides floating panel
            ctrl.toggle_floating_panel()
            self.assertFalse(ctrl.panel.isVisible())

            # Closing Full Window keeps Regular policy so the Dock dot stays visible
            ctrl.on_full_window_hidden()
            mock_pol.assert_called_with(accessory=False)

            for call in mock_pol.call_args_list:
                self.assertEqual(call.kwargs.get('accessory'), False)

            ctrl.dispose()
            mock_unreg.assert_called()

    def test_main_window_toolbar_has_switch_to_floating_button(self):
        import ok.ui.qt.kit.navigation as real_nav_mod
        try:
            import ok.ui.qt.tasks.tasks_page as real_tp_mod
        except ImportError:
            real_tp_mod = None
        from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget
        from src.macos_support import qt_ui

        orig_real_nav_init = real_nav_mod.NavigationView.__init__
        orig_real_tp_init = real_tp_mod.TasksPage.__init__ if real_tp_mod is not None else None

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

        hud_mock = MagicMock()
        fake_mw_mod = types.SimpleNamespace(MainWindow=DummyMW)
        fake_tp_cls = type('DummyTP', (), {
            '__init__': lambda self: None,
            'refresh_tasks': lambda self: None,
            'select_task': lambda self, _t=None: None,
            'resizeEvent': lambda self, _e=None: None,
            'showEvent': lambda self, _e=None: None,
        })
        fake_tp_mod = types.SimpleNamespace(TasksPage=fake_tp_cls)
        fake_nav_cls = type('DummyNav', (), {
            '__init__': lambda self, parent=None: None,
            'add_section': lambda self, key, title=None: None,
            'add_item': lambda self, key, text, icon=None, section=None, bottom=False: None,
        })
        fake_nav_mod = types.SimpleNamespace(NavigationView=fake_nav_cls, EXPANDED_WIDTH=200, SIDEBAR_PADDING=8)
        fake_sched_mod = types.SimpleNamespace(resolve_current_schedule_task=None)
        with patch.dict('sys.modules', {
            'ok.ui.qt.MainWindow': fake_mw_mod,
            'ok.ui.qt.tasks.tasks_page': fake_tp_mod,
            'ok.ui.qt.kit.navigation': fake_nav_mod,
            'ok.ui.qt.tasks.schedule_index_sync': fake_sched_mod,
        }), patch('src.macos_support.qt_ui.ok_theme', MagicMock(), create=True), \
                patch('src.macos_support.ensure_cocoa_hotkey_monitor'), \
                patch('src.macos_support.floating_panel.install_floating_hud', return_value=hud_mock), \
                patch('src.macos_support.menu_bar.install_macos_menu_bar', return_value=None), \
                patch('src.macos_support.tray_menu.install_macos_tray_menu', return_value=None), \
                patch('PySide6.QtCore.QTimer.singleShot'):
            qt_ui._patch_navigation_and_main_window()
            mw = DummyMW()
            self.addCleanup(mw.deleteLater)
            btn = mw.title_bar.findChild(QPushButton, 'macFloatingSwitchBtn')
            self.assertIsNotNone(btn)
            self.assertEqual(btn.text(), '↙')
            btn.click()
            hud_mock.switch_to_floating_window.assert_called_once()

        self.assertIs(real_nav_mod.NavigationView.__init__, orig_real_nav_init)
        if real_tp_mod is not None:
            self.assertIs(real_tp_mod.TasksPage.__init__, orig_real_tp_init)


class TestFloatingHudIntegration(unittest.TestCase):
    def test_bootstrap_runtime_runs_once_without_showing_main_window(self):
        from ok import og
        from src.macos_support import qt_ui

        mw = MagicMock()
        mw.shown = False
        mw.basic_global_config = {}
        ok_runtime = MagicMock()
        with patch.object(og, 'ok', ok_runtime), \
                patch('PySide6.QtCore.QTimer.singleShot') as mock_timer:
            self.assertTrue(qt_ui.bootstrap_runtime_without_showing_main_window(mw))
            self.assertTrue(mw.shown)
            ok_runtime.start_runtime.assert_called_once()
            mw._check_okscript_args.assert_called_once()
            mw.show.assert_not_called()
            mock_timer.assert_called_once()

            # Second call is a no-op
            self.assertFalse(qt_ui.bootstrap_runtime_without_showing_main_window(mw))
            ok_runtime.start_runtime.assert_called_once()

    def test_close_event_hides_full_window_to_accessory_unless_exiting(self):
        from src.macos_support import qt_ui

        mw = MagicMock()
        ctrl = MagicMock()
        mw._macos_floating_controller = ctrl
        mw.app = MagicMock()
        orig_close = MagicMock()

        # Not exiting: ignore close, hide MainWindow, switch back to Accessory
        mw.app.exit_event.is_set.return_value = False
        ev = MagicMock()
        qt_ui.handle_macos_main_window_close(mw, ev, orig_close)
        ev.ignore.assert_called_once()
        mw.hide.assert_called_once()
        ctrl.on_full_window_hidden.assert_called_once()
        ctrl.dispose.assert_not_called()
        orig_close.assert_not_called()

        # Exiting: dispose floating controller and delegate to orig_close
        mw.app.exit_event.is_set.return_value = True
        ev2 = MagicMock()
        qt_ui.handle_macos_main_window_close(mw, ev2, orig_close)
        ctrl.dispose.assert_called_once()
        orig_close.assert_called_once_with(mw, ev2)

    def test_tray_menu_includes_toggle_floating_panel_and_preserves_show_ok_ww_order(self):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMainWindow
        import src.macos_support.tray_menu as tm

        QApplication.instance() or QApplication([])
        mw = QMainWindow()
        mw.executor = MagicMock()
        mw.executor.onetime_tasks = []
        mw.executor.current_task = None
        tray_mock = MagicMock()
        mw.tray = tray_mock
        ctrl_hud = MagicMock()
        ctrl_hud.shortcut_badge.return_value = '⌥Space'
        mw._macos_floating_controller = ctrl_hud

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
            self.assertIn('No task currently working', texts)
            self.assertIn('Start On-Demand Task', texts)
            self.assertIn('Toggle Floating Panel (⌥Space)', texts)
            self.assertIn('Show OK-WW', texts)
            self.assertIn('Check Permissions…', texts)
            self.assertLess(texts.index('Toggle Floating Panel (⌥Space)'), texts.index('Show OK-WW'))
            self.assertLess(texts.index('Show OK-WW'), texts.index('Check Permissions…'))

            # Native AppKit Dock menu received mirrored items without Exit.
            ns_menu = delegate.dockMenu()
            self.assertIsNotNone(ns_menu)
            self.assertFalse(ns_menu.autoenables)
            ns_titles = [it.title for it in ns_menu.items if not it.sep]
            self.assertEqual(ns_titles, texts)
            self.assertNotIn('Exit', ns_titles)

            by_text = {a.text(): a for a in acts}
            by_text['Toggle Floating Panel (⌥Space)'].trigger()
            ctrl_hud.toggle_floating_panel.assert_called_once()
            by_text['Show OK-WW'].trigger()
            ctrl_hud.open_full_window.assert_called_once()

            tray_ctrl.dispose()
            self.assertIsNone(delegate.dockMenu())
        mw.deleteLater()

    def test_menu_bar_window_menu_includes_toggle_floating_panel(self):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMainWindow, QMenuBar
        from src.macos_support.menu_bar import MacOSMenuBarController

        QApplication.instance() or QApplication([])
        mw = QMainWindow()
        hud_ctrl = MagicMock()
        mw._macos_floating_controller = hud_ctrl
        mb = QMenuBar()
        with patch('src.macos_support.menu_bar.get_ui_locale_name', return_value='en_US'):
            ctrl = MacOSMenuBarController(mw, menu_bar=mb)
            win_actions = [a for a in ctrl._window_menu.actions() if not a.isSeparator()]
            by_text = {a.text(): a for a in win_actions}
            self.assertIn('Toggle Floating Panel', by_text)
            by_text['Toggle Floating Panel'].trigger()
            hud_ctrl.toggle_floating_panel.assert_called_once()
        mw.deleteLater()

    def test_permissions_dialog_uses_none_qt_parent_when_main_window_hidden(self):
        from src.macos_support import permissions_ui as pui

        hidden_parent = MagicMock()
        hidden_parent.isVisible.return_value = False
        hidden_parent._macos_permissions_dialog = None
        fake_dlg = MagicMock()
        with patch.object(pui, 'MacOSPermissionsDialog', return_value=fake_dlg) as mock_cls:
            dlg = pui.show_macos_permissions_dialog(hidden_parent, auto_request=False, mark_completed=False)
            mock_cls.assert_called_once_with(None)
            self.assertIs(dlg, fake_dlg)
            self.assertIs(hidden_parent._macos_permissions_dialog, fake_dlg)

    def test_do_show_main_always_opens_and_activates_full_window_on_launch(self):
        import ok as ok_pkg
        from src.macos_support import floating_panel as fp
        from src.macos_support import qt_ui

        orig_do_show_main = ok_pkg.App.do_show_main
        self.addCleanup(setattr, ok_pkg.App, 'do_show_main', orig_do_show_main)

        called = []

        class DummyMW:
            def closeEvent(self, _e):
                pass

            def showEvent(self, _e):
                pass

            def dispose(self):
                pass

            def bring_to_front(self):
                called.append('bring_to_front')

        fake_mw_mod = types.SimpleNamespace(MainWindow=DummyMW)
        ns_app = MagicMock()
        fake_appkit = types.SimpleNamespace(
            NSApplication=types.SimpleNamespace(sharedApplication=MagicMock(return_value=ns_app)),
        )

        mw = MagicMock()
        hud_ctrl = MagicMock()
        panel = MagicMock()
        panel.isVisible.return_value = True
        hud_ctrl.panel = panel
        mw._macos_floating_controller = hud_ctrl

        fake_app = types.SimpleNamespace(
            main_window=mw,
            global_config=MagicMock(),
        )
        fake_app.global_config.get_config.return_value = {'Floating Mode on Launch': True}

        def fake_orig_do_show_main(_self):
            called.append('orig_do_show_main')
            return 'shown'

        ok_pkg.App.do_show_main = fake_orig_do_show_main
        with patch.dict('sys.modules', {'ok.ui.qt.MainWindow': fake_mw_mod, 'AppKit': fake_appkit}), \
                patch.object(fp, 'set_macos_activation_policy') as mock_policy:
            qt_ui._patch_floating_hud_lifecycle()
            result = ok_pkg.App.do_show_main(fake_app)

        self.assertEqual(result, 'shown')
        self.assertEqual(called, ['orig_do_show_main'])
        mock_policy.assert_called_with(accessory=False)
        ns_app.activateIgnoringOtherApps_.assert_called_with(True)
        panel.hide_floating.assert_called_once()
        mw.raise_.assert_called_once()
        mw.activateWindow.assert_called_once()
        hud_ctrl.enter_floating_mode_on_launch.assert_not_called()

        # Also verify bring_to_front activates macOS full window before delegating.
        dummy = DummyMW()
        dummy._macos_floating_controller = hud_ctrl
        panel.reset_mock()
        ns_app.reset_mock()
        with patch.dict('sys.modules', {'AppKit': fake_appkit}), \
                patch.object(fp, 'set_macos_activation_policy') as mock_policy:
            dummy.bring_to_front()
        mock_policy.assert_called_once_with(accessory=False)
        ns_app.activateIgnoringOtherApps_.assert_called_once_with(True)
        panel.hide_floating.assert_called_once()
        self.assertIn('bring_to_front', called)

    def test_dock_quit_qevent_sets_exit_event_disposes_everything_and_accepts_close(self):
        import threading
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from ok import og
        from src.macos_support import qt_ui

        qapp = QApplication.instance() or QApplication([])
        prev_filter = qt_ui._MACOS_QUIT_EVENT_FILTER
        prev_mw = qt_ui._MACOS_ACTIVE_MAIN_WINDOW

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

        self.addCleanup(_cleanup)
        qt_ui._MACOS_QUIT_EVENT_FILTER = None

        exit_event = threading.Event()
        executor = MagicMock()
        hud_ctrl = MagicMock()
        tray_ctrl = MagicMock()
        perm_dlg = MagicMock()
        upd_dlg = MagicMock()
        tray = MagicMock()
        ok_app = MagicMock()
        ok_app.exit_event = exit_event

        mw = MagicMock()
        mw.app = ok_app
        mw.exit_event = exit_event
        mw.executor = executor
        mw._macos_floating_controller = hud_ctrl
        mw._macos_tray_controller = tray_ctrl
        mw._macos_permissions_dialog = perm_dlg
        mw._macos_update_dialog = upd_dlg
        mw.tray = tray

        with patch.object(og, 'app', ok_app), \
                patch.object(og, 'executor', executor), \
                patch.object(og, 'exit_event', exit_event, create=True), \
                patch.object(qapp, 'setQuitOnLastWindowClosed') as mock_quit_last:
            flt = qt_ui.install_macos_quit_event_filter(mw)
            self.assertIsNotNone(flt)
            mock_quit_last.assert_called_once_with(False)
            consumed = flt.eventFilter(qapp, QEvent(QEvent.Type.Quit))
            self.assertFalse(consumed)

            self.assertTrue(exit_event.is_set())
            executor.request_destroy.assert_called_once()
            hud_ctrl.dispose.assert_called_once()
            tray_ctrl.dispose.assert_called_once()
            perm_dlg.close.assert_called_once()
            upd_dlg.close.assert_called_once()
            tray.hide.assert_called_once()
            ok_app._close_device_manager.assert_called_once()

            close_ev = MagicMock()
            orig_close = MagicMock()
            qt_ui.handle_macos_main_window_close(mw, close_ev, orig_close)
            orig_close.assert_called_once_with(mw, close_ev)
            close_ev.ignore.assert_not_called()
            mw.hide.assert_not_called()
            # Idempotent: closeEvent after QEvent.Quit must not double-dispose.
            hud_ctrl.dispose.assert_called_once()
            tray_ctrl.dispose.assert_called_once()
            executor.request_destroy.assert_called_once()

    def test_application_activate_reopens_full_window_on_dock_click(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication
        from src.macos_support import qt_ui

        qapp = QApplication.instance() or QApplication([])
        prev_filter = qt_ui._MACOS_QUIT_EVENT_FILTER
        prev_mw = qt_ui._MACOS_ACTIVE_MAIN_WINDOW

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

        self.addCleanup(_cleanup)
        qt_ui._MACOS_QUIT_EVENT_FILTER = None

        hud_ctrl = MagicMock()
        mw = MagicMock()
        mw._macos_floating_controller = hud_ctrl
        mw._macos_permissions_dialog = None
        mw._macos_update_dialog = None
        mw.shown = True
        mw.isVisible.return_value = False
        mw.isMinimized.return_value = False
        mw.__dict__['_macos_full_quit_done'] = False

        # Reopens hidden Full Window via QEvent.Type.ApplicationActivate.
        flt = qt_ui.install_macos_quit_event_filter(mw)
        flt.eventFilter(qapp, QEvent(QEvent.Type.ApplicationActivate))
        hud_ctrl.open_full_window.assert_called_once()

        # Reopens minimized Full Window.
        hud_ctrl.reset_mock()
        mw.isVisible.return_value = True
        mw.isMinimized.return_value = True
        self.assertTrue(qt_ui.handle_macos_application_activate(mw))
        hud_ctrl.open_full_window.assert_called_once()

        # Does not reopen when a standalone permissions or update dialog is visible.
        hud_ctrl.reset_mock()
        mw.isVisible.return_value = False
        mw.isMinimized.return_value = False
        dlg = MagicMock()
        dlg.isVisible.return_value = True
        mw._macos_permissions_dialog = dlg
        self.assertFalse(qt_ui.handle_macos_application_activate(mw))
        mw._macos_permissions_dialog = None
        mw._macos_update_dialog = dlg
        self.assertFalse(qt_ui.handle_macos_application_activate(mw))
        mw._macos_update_dialog = None
        hud_ctrl.open_full_window.assert_not_called()

        # Does not reopen before initial show or after full quit begins.
        mw.shown = False
        self.assertFalse(qt_ui.handle_macos_application_activate(mw))
        mw.shown = True
        mw.__dict__['_macos_full_quit_done'] = True
        self.assertFalse(qt_ui.handle_macos_application_activate(mw))
        hud_ctrl.open_full_window.assert_not_called()

    def test_app_quit_tears_down_floating_hud_dialogs_tray_and_main_window(self):
        import threading
        import ok as ok_pkg
        from ok import og
        from src.macos_support import qt_ui

        orig_do_show_main = ok_pkg.App.do_show_main
        orig_app_quit_attr = ok_pkg.App.quit
        self.addCleanup(setattr, ok_pkg.App, 'do_show_main', orig_do_show_main)
        self.addCleanup(setattr, ok_pkg.App, 'quit', orig_app_quit_attr)

        class DummyMW:
            def closeEvent(self, _e):
                pass

            def showEvent(self, _e):
                pass

            def dispose(self):
                pass

            def bring_to_front(self):
                pass

        exit_event = threading.Event()
        executor = MagicMock()
        hud_ctrl = MagicMock()
        tray_ctrl = MagicMock()
        perm_dlg = MagicMock()
        upd_dlg = MagicMock()
        tray = MagicMock()

        mw = MagicMock()
        mw.exit_event = exit_event
        mw.executor = executor
        mw._macos_floating_controller = hud_ctrl
        mw._macos_tray_controller = tray_ctrl
        mw._macos_permissions_dialog = perm_dlg
        mw._macos_update_dialog = upd_dlg
        mw.tray = tray
        mw.isVisible.return_value = True

        fake_app = types.SimpleNamespace(
            main_window=mw,
            exit_event=exit_event,
            _close_device_manager=MagicMock(),
        )
        mw.app = fake_app

        orig_quit_spy = MagicMock()
        ok_pkg.App.quit = orig_quit_spy
        fake_mw_mod = types.SimpleNamespace(MainWindow=DummyMW)
        with patch.dict('sys.modules', {'ok.ui.qt.MainWindow': fake_mw_mod}), \
                patch.object(og, 'app', fake_app), \
                patch.object(og, 'executor', executor), \
                patch.object(og, 'exit_event', exit_event, create=True):
            qt_ui._patch_floating_hud_lifecycle()
            ok_pkg.App.quit(fake_app)

        self.assertTrue(exit_event.is_set())
        executor.request_destroy.assert_called_once()
        hud_ctrl.dispose.assert_called_once()
        tray_ctrl.dispose.assert_called_once()
        perm_dlg.close.assert_called_once()
        upd_dlg.close.assert_called_once()
        tray.hide.assert_called_once()
        fake_app._close_device_manager.assert_called_once()
        mw.close.assert_called_once()
        orig_quit_spy.assert_called_once_with(fake_app)


if __name__ == '__main__':
    unittest.main()
