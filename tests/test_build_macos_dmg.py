import importlib.util
from pathlib import Path
import unittest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "build_macos_dmg.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("build_macos_dmg", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestBuildMacOSDMG(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def test_normalize_bundle_version(self):
        self.assertEqual(self.mod.normalize_bundle_version("v3.8.31"), "3.8.31")
        self.assertEqual(self.mod.normalize_bundle_version("v3.8.31-mac.1"), "3.8.31")
        self.assertEqual(self.mod.normalize_bundle_version("dev-cb4df354"), "0.0.1")
        self.assertEqual(self.mod.normalize_bundle_version("3.8"), "3.8.0")

    def test_dmg_filename(self):
        self.assertEqual(
            self.mod.dmg_filename("v3.8.31"),
            "ok-ww-macos-arm64-v3.8.31.dmg",
        )
        self.assertEqual(
            self.mod.dmg_filename("release/3.8.31 beta"),
            "ok-ww-macos-arm64-release-3.8.31-beta.dmg",
        )

    def test_extract_runtime_dependencies_excludes_dev_extras(self):
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        deps = self.mod.extract_runtime_dependencies(pyproject)
        self.assertIn("ok-script[ocr,qt]==3.0.29", deps)
        self.assertTrue(any(d.startswith("pyobjc-framework-ScreenCaptureKit") for d in deps))
        self.assertTrue(any(d.startswith("pyobjc-framework-UserNotifications") for d in deps))
        self.assertFalse(any(d.startswith("pytest") for d in deps))

    def test_build_info_plist_fields(self):
        plist = self.mod.build_info_plist("v3.8.31-mac.1")
        self.assertEqual(plist["CFBundleExecutable"], "OK-WW")
        self.assertEqual(plist["CFBundleIdentifier"], "com.ok-ww.macos")
        self.assertEqual(plist["CFBundleShortVersionString"], "3.8.31")
        self.assertEqual(plist["CFBundleVersion"], "3.8.31")
        self.assertEqual(plist["LSArchitecturePriority"], ["arm64"])
        self.assertTrue(plist["NSHighResolutionCapable"])
        self.assertEqual(plist["NSUserNotificationAlertStyle"], "alert")
        self.assertIn("Screen Recording", plist["NSScreenCaptureUsageDescription"])

    def test_launcher_embeds_libpython_for_bundle_identity(self):
        src = self.mod._LAUNCHER_C
        self.assertIn("dlopen(", src)
        self.assertIn("Py_BytesMain", src)
        self.assertIn('"-psn_"', src)
        self.assertIn("libpython3.12.dylib", src)


if __name__ == "__main__":
    unittest.main()
