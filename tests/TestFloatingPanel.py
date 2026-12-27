import types
import unittest
from unittest.mock import MagicMock, patch

import config as app_config


class TestMacOSShortcutAndConfig(unittest.TestCase):
    def tearDown(self):
        import src.macos_support as ms
        if hasattr(ms, 'unregister_macos_shortcut'):
            ms.unregister_macos_shortcut('floating_hud_test')

    def test_macos_config_option_has_floating_defaults_and_preserves_existing_keys(self):
        mac_opt = app_config.macos_config_option
        self.assertEqual(mac_opt.default_config.get('Game Language'), 'Auto')
        self.assertEqual(mac_opt.default_config.get('Screen Aspect Ratio'), 'Auto')
        self.assertIs(mac_opt.default_config.get('Floating Mode on Launch'), True)
        self.assertEqual(mac_opt.default_config.get('Floating Panel Shortcut'), 'Option+Space')
        self.assertEqual(
            mac_opt.config_type['Floating Panel Shortcut']['options'],
            ['Option+Space', 'Cmd+Shift+O', 'Option+Backquote', 'Option+K', 'Disabled'],
        )
        self.assertIn('Floating Mode on Launch', mac_opt.config_description)
        self.assertIn('Floating Panel Shortcut', mac_opt.config_description)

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
        e1 = buf.append(logging.INFO, '2026-12-27 03:00:01,123 INFO Thread-1 AutoCombat:Chars Anna, 莫寧', timestamp=1000.0)
        e2 = buf.append(logging.WARNING, 'line one\nline two', timestamp=1001.0)
        e3 = buf.append(logging.ERROR, '擷取失敗', timestamp=1002.0)

        self.assertIsNotNone(e1)
        self.assertEqual(e1.level_tag, 'INFO')
        self.assertIn('Chars Anna, 莫寧', e1.message)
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


if __name__ == '__main__':
    unittest.main()
