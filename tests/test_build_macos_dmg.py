import importlib.util
from pathlib import Path
import tempfile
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
        self.assertEqual(self.mod.normalize_bundle_version("v4.0-test"), "4.0.0")
        self.assertEqual(self.mod.normalize_bundle_version("dev-cb4df354"), "0.0.1")
        self.assertEqual(self.mod.normalize_bundle_version("3.8"), "3.8.0")

    def test_dmg_filename(self):
        self.assertEqual(
            self.mod.dmg_filename("v3.8.31"),
            "ok-ww-macos-arm64-v3.8.31.dmg",
        )
        self.assertEqual(
            self.mod.dmg_filename("v4.0-test"),
            "ok-ww-macos-arm64-v4.0-test.dmg",
        )
        self.assertEqual(
            self.mod.dmg_filename("release/3.8.31 beta"),
            "ok-ww-macos-arm64-release-3.8.31-beta.dmg",
        )

    def test_extract_runtime_dependencies_excludes_dev_extras(self):
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        deps = self.mod.extract_runtime_dependencies(pyproject)
        self.assertIn("ok-script[ocr,qt]==3.0.34", deps)
        self.assertTrue(any(d.startswith("opencv-python-headless") for d in deps))
        self.assertFalse(any(d.startswith("dulwich") for d in deps))
        self.assertFalse(any(d.startswith("mcp") for d in deps))
        self.assertFalse(any(d.startswith("pyappify") for d in deps))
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
        self.assertNotIn("bin/python3.12", src)

    def test_build_designated_requirement_excludes_cdhash(self):
        req = self.mod.build_designated_requirement(
            "com.ok-ww.macos",
            "D78E29D1E27E85F333C8014E9ACED6FD42E830D8",
        )
        self.assertEqual(
            req,
            '=designated => identifier "com.ok-ww.macos" and certificate leaf = H"d78e29d1e27e85f333c8014e9aced6fd42e830d8"',
        )
        self.assertNotIn("cdhash", req.lower())

    def test_prune_bundled_python_removes_bloat_and_preserves_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            py_dir = Path(tmp) / "python"
            sp = py_dir / "lib" / "python3.12" / "site-packages"
            removed_targets = [
                py_dir / "bin" / "python3.12",
                py_dir / "include" / "Python.h",
                py_dir / "lib" / "libtcl9.0.dylib",
                py_dir / "lib" / "tcl9.0" / "init.tcl",
                py_dir / "lib" / "python3.12" / "lib2to3" / "main.py",
                sp / "pip" / "__init__.py",
                sp / "pip-26.3.1.dist-info" / "METADATA",
                sp / "dulwich" / "__init__.py",
                sp / "dulwich-1.2.21.dist-info" / "METADATA",
                sp / "cryptography" / "__init__.py",
                sp / "cryptography-51.0.1.dist-info" / "METADATA",
                sp / "mcp" / "__init__.py",
                sp / "mcp-2.3.0.dist-info" / "METADATA",
                sp / "pydantic" / "__init__.py",
                sp / "pydantic-2.14.4.dist-info" / "METADATA",
                sp / "google" / "__init__.py",
                sp / "protobuf-7.37.1.dist-info" / "METADATA",
                sp / "onnxruntime" / "capi" / "libonnxruntime.1.32.0.dylib",
                sp / "onnxruntime" / "transformers" / "optimizer.py",
                sp / "numpy" / "f2py" / "__init__.py",
                sp / "shapely" / "tests" / "test_geom.py",
                sp / "PySide6" / "QtCore.pyi",
                sp / "ok" / "agent_resources" / "docs" / "mcp.md",
            ]
            kept_targets = [
                py_dir / "lib" / "libpython3.12.dylib",
                sp / "onnxruntime" / "capi" / "onnxruntime_pybind11_state.so",
                sp / "ok" / "ui.py",
                sp / "pyappify" / "__init__.py",
            ]
            for target in (*removed_targets, *kept_targets):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("x", encoding="utf-8")

            dangling_link = py_dir / "Headers"
            dangling_link.symlink_to(py_dir / "include" / "python3.12")
            valid_link = py_dir / "lib" / "libpython_link.dylib"
            valid_link.symlink_to(py_dir / "lib" / "libpython3.12.dylib")

            self.mod.prune_bundled_python(py_dir)

            for target in removed_targets:
                self.assertFalse(target.exists(), f"Expected removed: {target}")
            for target in kept_targets:
                self.assertTrue(target.exists(), f"Expected preserved: {target}")
            self.assertFalse(dangling_link.is_symlink(), "Expected dangling symlink removed")
            self.assertTrue(valid_link.is_symlink() and valid_link.exists(), "Expected valid symlink preserved")

    def test_copy_app_files_excludes_non_runtime_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            dst = Path(tmp) / "dst_app"
            required_files = [
                repo / "main.py",
                repo / "config.py",
                repo / "LICENSE.txt",
                repo / "src" / "app.py",
                repo / "assets" / "templates" / "btn.png",
                repo / "assets" / "echo_model" / "echo.onnx",
                repo / "i18n" / "en_US.mo",
                repo / "icons" / "icon.png",
            ]
            doc_files = [
                repo / "readme" / "en.md",
                repo / "README.md",
                repo / "MACOS.md",
                repo / "CHANGELOG.md",
            ]
            for target in (*required_files, *doc_files):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("x", encoding="utf-8")

            self.mod.copy_app_files(repo, dst)

            for target in required_files:
                rel = target.relative_to(repo)
                self.assertTrue((dst / rel).exists(), f"Expected copied: {rel}")
            for target in doc_files:
                rel = target.relative_to(repo)
                self.assertFalse((dst / rel).exists(), f"Expected excluded: {rel}")

    def test_dmg_uses_ulmo_compression(self):
        self.assertEqual(self.mod.DMG_FORMAT, "ULMO")


if __name__ == "__main__":
    unittest.main()
