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


if __name__ == '__main__':
    unittest.main()
