import unittest
from pathlib import Path
from unittest.mock import patch

import config


class TestMacOSConfig(unittest.TestCase):

    def test_calculate_pc_exe_path_delegates_to_macos_app_lookup(self):
        expected = "/Applications/WutheringWaves.app"
        with patch.object(config, "_find_macos_game_app", return_value=expected) as find:
            result = config.calculate_pc_exe_path(None)
        find.assert_called_once_with(None)
        self.assertEqual(expected, result)

    def test_calculate_pc_exe_path_returns_none_when_not_found(self):
        with patch.object(config, "_find_macos_game_app", return_value=None):
            self.assertIsNone(config.calculate_pc_exe_path(None))

    def test_calculate_pc_exe_path_resolves_app_bundle_from_running_binary(self):
        expected_app = Path('/Applications/WutheringWaves.app')
        if not expected_app.exists():
            self.skipTest('/Applications/WutheringWaves.app is not installed on this host')
        inner = expected_app / 'Contents' / 'MacOS' / 'Client-Mac-Shipping'
        self.assertEqual(str(expected_app), config.calculate_pc_exe_path(str(inner)))

    def test_config_contains_only_macos_backends_and_no_windows_or_cloud_entries(self):
        cfg = config.config
        self.assertEqual(cfg['windows']['capture_method'], ['SCK', 'CGWindow'])
        self.assertEqual(cfg['windows']['interaction'], ['Quartz'])
        self.assertFalse(cfg['windows']['check_auto_hdr'])
        self.assertFalse(cfg['windows']['check_night_light'])
        self.assertEqual(cfg['ocr']['params'], {'use_openvino': False, 'use_npu': False})
        self.assertNotIn('browser', cfg)
        self.assertNotIn('child_session', cfg)
        self.assertNotIn('update_pyappify', cfg)
        trigger_classes = [entry[1] for entry in cfg['trigger_tasks']]
        self.assertNotIn('MouseResetTask', trigger_classes)
        global_names = [opt.name for opt in cfg['global_configs']]
        self.assertIn('macOS Config', global_names)
        self.assertNotIn('Cloud Game', global_names)


if __name__ == "__main__":
    unittest.main()
