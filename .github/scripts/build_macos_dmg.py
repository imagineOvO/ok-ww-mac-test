#!/usr/bin/env python3
"""Build a self-contained macOS Apple Silicon (.app + .dmg) release bundle for OK-WW."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

APP_NAME = "OK-WW"
BUNDLE_NAME = f"{APP_NAME}.app"
BUNDLE_ID = "com.ok-ww.macos"
MIN_MACOS_VERSION = "13.0"

_ICON_SIZES = [
    (16, "icon_16x16.png"),
    (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"),
    (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"),
    (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"),
    (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"),
    (1024, "icon_512x512@2x.png"),
]

_LAUNCHER_C = r"""
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef OK_WW_BAKED_VERSION
#define OK_WW_BAKED_VERSION "dev"
#endif

static int mkdir_p(const char *path) {
    char tmp[PATH_MAX];
    size_t len = strlen(path);
    if (len == 0 || len >= sizeof(tmp)) {
        return -1;
    }
    memcpy(tmp, path, len + 1);
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            if (mkdir(tmp, 0755) != 0 && errno != EEXIST) {
                return -1;
            }
            *p = '/';
        }
    }
    if (mkdir(tmp, 0755) != 0 && errno != EEXIST) {
        return -1;
    }
    return 0;
}

int main(int argc, char *argv[]) {
    char raw_exe[PATH_MAX];
    uint32_t size = sizeof(raw_exe);
    if (_NSGetExecutablePath(raw_exe, &size) != 0) {
        fprintf(stderr, "OK-WW: failed to resolve executable path\n");
        return 1;
    }

    char exe_path[PATH_MAX];
    if (realpath(raw_exe, exe_path) == NULL) {
        fprintf(stderr, "OK-WW: realpath failed: %s\n", strerror(errno));
        return 1;
    }

    // <bundle>/Contents/MacOS/OK-WW -> <bundle>/Contents/Resources
    char contents_dir[PATH_MAX];
    snprintf(contents_dir, sizeof(contents_dir), "%s", exe_path);
    char *slash = strrchr(contents_dir, '/');  // /OK-WW
    if (!slash) return 1;
    *slash = '\0';
    slash = strrchr(contents_dir, '/');        // /MacOS
    if (!slash) return 1;
    *slash = '\0';

    char resources_dir[PATH_MAX];
    char python_home[PATH_MAX];
    char python_bin[PATH_MAX];
    char libpython_path[PATH_MAX];
    char app_dir[PATH_MAX];
    char main_py[PATH_MAX];

    if (snprintf(resources_dir, sizeof(resources_dir), "%s/Resources", contents_dir) >= (int)sizeof(resources_dir) ||
        snprintf(python_home, sizeof(python_home), "%s/python", resources_dir) >= (int)sizeof(python_home) ||
        snprintf(python_bin, sizeof(python_bin), "%s/bin/python3.12", python_home) >= (int)sizeof(python_bin) ||
        snprintf(libpython_path, sizeof(libpython_path), "%s/lib/libpython3.12.dylib", python_home) >= (int)sizeof(libpython_path) ||
        snprintf(app_dir, sizeof(app_dir), "%s/app", resources_dir) >= (int)sizeof(app_dir) ||
        snprintf(main_py, sizeof(main_py), "%s/main.py", app_dir) >= (int)sizeof(main_py)) {
        fprintf(stderr, "OK-WW: bundle path exceeds PATH_MAX\n");
        return 1;
    }

    char data_dir[PATH_MAX];
    const char *env_data_dir = getenv("OK_WW_DATA_DIR");
    if (env_data_dir && env_data_dir[0] != '\0') {
        snprintf(data_dir, sizeof(data_dir), "%s", env_data_dir);
    } else {
        const char *home = getenv("HOME");
        if (!home || home[0] == '\0') {
            fprintf(stderr, "OK-WW: HOME is not set\n");
            return 1;
        }
        snprintf(data_dir, sizeof(data_dir), "%s/Library/Application Support/OK-WW", home);
    }

    if (mkdir_p(data_dir) != 0) {
        fprintf(stderr, "OK-WW: failed to create data dir %s: %s\n", data_dir, strerror(errno));
        return 1;
    }
    if (chdir(data_dir) != 0) {
        fprintf(stderr, "OK-WW: failed to chdir to %s: %s\n", data_dir, strerror(errno));
        return 1;
    }

    setenv("PYTHONHOME", python_home, 1);
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    setenv("PYTHONIOENCODING", "UTF-8", 1);
    setenv("OK_DISABLE_PYAPPIFY", "1", 1);
    setenv("OK_WW_BUNDLE_DIR", app_dir, 1);
    setenv("OK_WW_APP_VERSION", OK_WW_BAKED_VERSION, 0);

    const char *run_python = getenv("OK_WW_RUN_PYTHON");
    char **child_argv = calloc((size_t)argc + 3, sizeof(char *));
    if (!child_argv) {
        fprintf(stderr, "OK-WW: out of memory\n");
        return 1;
    }

    int idx = 0;
    child_argv[idx++] = python_bin;
    if (run_python && strcmp(run_python, "1") == 0) {
        setenv("PYTHONPATH", app_dir, 1);
    } else {
        child_argv[idx++] = main_py;
    }
    for (int i = 1; i < argc; i++) {
        if (strncmp(argv[i], "-psn_", 5) == 0) {
            continue;
        }
        child_argv[idx++] = argv[i];
    }
    child_argv[idx] = NULL;

    // Embed libpython in-process so macOS preserves OK-WW.app's bundle identity
    // (required for UNUserNotificationCenter and attributing TCC prompts to OK-WW).
    void *py_lib = dlopen(libpython_path, RTLD_NOW | RTLD_GLOBAL);
    if (py_lib != NULL) {
        int (*py_bytes_main)(int, char **) = (int (*)(int, char **))dlsym(py_lib, "Py_BytesMain");
        if (py_bytes_main != NULL) {
            int rc = py_bytes_main(idx, child_argv);
            free(child_argv);
            return rc;
        }
        fprintf(stderr, "OK-WW: Py_BytesMain not found in %s: %s\n", libpython_path, dlerror());
    } else {
        fprintf(stderr, "OK-WW: dlopen failed for %s: %s\n", libpython_path, dlerror());
    }

    execv(python_bin, child_argv);
    fprintf(stderr, "OK-WW: failed to exec %s: %s\n", python_bin, strerror(errno));
    free(child_argv);
    return 127;
}
"""


def normalize_bundle_version(raw_version: str) -> str:
    """Extract a numeric X.Y.Z string suitable for CFBundleShortVersionString/CFBundleVersion."""
    text = (raw_version or "").strip()
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not match:
        return "0.0.1"
    major, minor, patch = match.group(1), match.group(2), match.group(3) or "0"
    return f"{major}.{minor}.{patch}"


def sanitize_filename_version(raw_version: str) -> str:
    """Return a filesystem-safe version label for the .dmg filename."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw_version or "").strip()).strip("-.")
    return cleaned or "dev"


def dmg_filename(raw_version: str) -> str:
    """Return the canonical macOS arm64 DMG filename for a given version."""
    return f"ok-ww-macos-arm64-{sanitize_filename_version(raw_version)}.dmg"


def extract_runtime_dependencies(pyproject_path: Path) -> list[str]:
    """Read [project].dependencies from pyproject.toml without dev/docs extras."""
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    deps = data.get("project", {}).get("dependencies", [])
    return [str(dep) for dep in deps]


def build_info_plist(raw_version: str) -> dict:
    """Build the Info.plist dictionary for OK-WW.app."""
    bundle_ver = normalize_bundle_version(raw_version)
    return {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleExecutable": APP_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "AppIcon",
        "CFBundleShortVersionString": bundle_ver,
        "CFBundleVersion": bundle_ver,
        "LSMinimumSystemVersion": MIN_MACOS_VERSION,
        "LSArchitecturePriority": ["arm64"],
        "NSHighResolutionCapable": True,
        "NSScreenCaptureUsageDescription": (
            "OK-WW needs Screen Recording permission to capture the Wuthering Waves game window."
        ),
        "NSAppleEventsUsageDescription": (
            "OK-WW needs Apple Events permission to show notifications and automate Wuthering Waves."
        ),
        "NSUserNotificationAlertStyle": "alert",
    }


def _run(cmd: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    print(f"+ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, env=env, cwd=str(cwd) if cwd else None, check=True)


def _detect_default_version(repo_root: Path) -> str:
    try:
        tag = subprocess.check_output(
            ["git", "describe", "--tags", "--exact-match"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if tag:
            return tag
    except Exception:
        pass
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short=8", "HEAD"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if sha:
            return f"dev-{sha}"
    except Exception:
        pass
    return "0.0.1"


def build_icns(icon_png: Path, out_icns: Path) -> None:
    """Convert icons/icon.png into an Apple .icns file via sips and iconutil."""
    with tempfile.TemporaryDirectory(prefix="okww_icon_") as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir(parents=True)
        for px, filename in _ICON_SIZES:
            _run([
                "/usr/bin/sips", "-z", str(px), str(px),
                str(icon_png), "--out", str(iconset / filename),
            ])
        out_icns.parent.mkdir(parents=True, exist_ok=True)
        _run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(out_icns)])


def compile_native_launcher(out_binary: Path, raw_version: str) -> None:
    """Compile the arm64 Mach-O launcher that boots bundled Python inside OK-WW.app."""
    out_binary.parent.mkdir(parents=True, exist_ok=True)
    escaped_ver = raw_version.replace("\\", "\\\\").replace('"', '\\"')
    with tempfile.TemporaryDirectory(prefix="okww_launcher_") as tmp:
        src = Path(tmp) / "launcher.c"
        src.write_text(_LAUNCHER_C, encoding="utf-8")
        _run([
            "/usr/bin/clang", "-arch", "arm64", "-O2", "-Wall", "-Wextra",
            f'-DOK_WW_BAKED_VERSION="{escaped_ver}"',
            "-o", str(out_binary), str(src),
        ])
    out_binary.chmod(0o755)


def _ignore_python_stdlib(_directory: str, names: list[str]) -> set[str]:
    skip = {"__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip"}
    return {n for n in names if n in skip or n.endswith((".pyc", ".pyo"))}


def bundle_python_runtime(
    src_python_prefix: Path,
    dst_python_dir: Path,
    deps: list[str],
    *,
    offline: bool = False,
) -> None:
    """Copy a standalone relocatable CPython prefix and install runtime dependencies into it."""
    if not (src_python_prefix / "bin" / "python3.12").exists():
        raise FileNotFoundError(f"Expected standalone python3.12 under {src_python_prefix / 'bin'}")

    print(f"Copying standalone Python runtime from {src_python_prefix} -> {dst_python_dir}", flush=True)
    shutil.copytree(src_python_prefix, dst_python_dir, symlinks=True, ignore=_ignore_python_stdlib)

    py_bin = dst_python_dir / "bin" / "python3.12"
    with tempfile.TemporaryDirectory(prefix="okww_reqs_") as tmp:
        req_file = Path(tmp) / "requirements-macos.txt"
        req_file.write_text("\n".join(deps) + "\n", encoding="utf-8")
        cmd = [
            "uv", "pip", "install",
            "--python", str(py_bin),
            "--break-system-packages",
            "-r", str(req_file),
        ]
        if offline:
            cmd.append("--offline")
        _run(cmd)


def _ignore_app_files(_directory: str, names: list[str]) -> set[str]:
    skip = {"__pycache__", ".DS_Store"}
    return {n for n in names if n in skip or n.endswith((".pyc", ".pyo"))}


def copy_app_files(repo_root: Path, dst_app_dir: Path) -> None:
    """Copy OK-WW macOS runtime sources, assets, icons, i18n, and docs into the bundle."""
    dst_app_dir.mkdir(parents=True, exist_ok=True)
    directories = ("src", "assets", "i18n", "icons", "readme")
    files = ("main.py", "config.py", "README.md", "MACOS.md", "LICENSE.txt")

    for dirname in directories:
        src_dir = repo_root / dirname
        if src_dir.is_dir():
            shutil.copytree(src_dir, dst_app_dir / dirname, symlinks=True, ignore=_ignore_app_files)

    result_json = dst_app_dir / "assets" / "result.json"
    if result_json.exists():
        result_json.unlink()

    for filename in files:
        src_file = repo_root / filename
        if src_file.is_file():
            shutil.copy2(src_file, dst_app_dir / filename)

    for changelog in sorted(repo_root.glob("CHANGELOG*.md")):
        shutil.copy2(changelog, dst_app_dir / changelog.name)

    for required in (
        dst_app_dir / "main.py",
        dst_app_dir / "config.py",
        dst_app_dir / "assets" / "templates",
        dst_app_dir / "assets" / "echo_model" / "echo.onnx",
    ):
        if not required.exists():
            raise FileNotFoundError(f"Missing required bundled path: {required}")


def codesign_app(app_path: Path) -> None:
    """Sign OK-WW.app (ad-hoc by default, or APPLE_SIGNING_IDENTITY if provided) and verify."""
    identity = os.environ.get("APPLE_SIGNING_IDENTITY") or "-"
    _run(["/usr/bin/codesign", "--force", "--deep", "--sign", identity, str(app_path)])
    _run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)])


def create_dmg(app_path: Path, out_dmg: Path) -> str:
    """Create a compressed drag-to-Applications UDZO DMG and write its .sha256 sidecar."""
    out_dmg.parent.mkdir(parents=True, exist_ok=True)
    if out_dmg.exists():
        out_dmg.unlink()

    with tempfile.TemporaryDirectory(prefix="okww_dmg_stage_") as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir(parents=True)
        shutil.copytree(app_path, stage / BUNDLE_NAME, symlinks=True)
        os.symlink("/Applications", stage / "Applications")
        _run([
            "/usr/bin/hdiutil", "create",
            "-volname", APP_NAME,
            "-srcfolder", str(stage),
            "-ov",
            "-format", "UDZO",
            "-imagekey", "zlib-level=9",
            str(out_dmg),
        ])

    _run(["/usr/bin/hdiutil", "verify", str(out_dmg)])

    digest = hashlib.sha256()
    with out_dmg.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    sha256 = digest.hexdigest()
    sha_path = out_dmg.with_name(out_dmg.name + ".sha256")
    sha_path.write_text(f"{sha256}  {out_dmg.name}\n", encoding="utf-8")
    return sha256


def verify_dmg(dmg_path: Path, expected_version: str) -> None:
    """Mount the DMG read-only and verify the signed OK-WW.app launcher and bundled imports."""
    with tempfile.TemporaryDirectory(prefix="okww_dmg_verify_") as tmp:
        mnt = Path(tmp) / "mnt"
        data_dir = Path(tmp) / "data"
        mnt.mkdir(parents=True)
        data_dir.mkdir(parents=True)
        _run([
            "/usr/bin/hdiutil", "attach",
            "-nobrowse", "-readonly",
            "-mountpoint", str(mnt),
            str(dmg_path),
        ])
        try:
            launcher = mnt / BUNDLE_NAME / "Contents" / "MacOS" / APP_NAME
            app_link = mnt / "Applications"
            if not launcher.is_file():
                raise FileNotFoundError(f"Missing launcher inside mounted DMG: {launcher}")
            if not app_link.is_symlink():
                raise FileNotFoundError(f"Missing Applications symlink inside mounted DMG: {app_link}")

            expected_app_dir = (mnt / BUNDLE_NAME / "Contents" / "Resources" / "app").resolve()
            expected_main = expected_app_dir / "main.py"
            expected_templates = expected_app_dir / "assets" / "templates"
            expected_model = expected_app_dir / "assets" / "echo_model" / "echo.onnx"
            expected_icon = expected_app_dir / "icons" / "icon.png"
            expected_i18n = expected_app_dir / "i18n"
            smoke = (
                "import os, pathlib, sys\n"
                f"sys.argv[0] = {str(expected_main)!r}\n"
                "import config, ok, PySide6.QtWidgets, onnxruntime, onnxocr, opencc, Quartz, ScreenCaptureKit, Foundation, UserNotifications\n"
                "from ok.ui.qt.MainWindow import MainWindow\n"
                "from src.macos_support.notifications import MacOSSystemNotifier\n"
                "from src.macos_support.tray_menu import MacOSTrayMenuController\n"
                "assert Foundation.NSBundle.mainBundle().bundleIdentifier() == 'com.ok-ww.macos', Foundation.NSBundle.mainBundle().bundleIdentifier()\n"
                "assert UserNotifications.UNUserNotificationCenter.currentNotificationCenter() is not None\n"
                f"assert os.path.realpath(os.getcwd()) == os.path.realpath({str(data_dir)!r}), os.getcwd()\n"
                f"assert config.version == {expected_version!r}, f'version mismatch: {{config.version!r}}'\n"
                f"for parts, expected in ((('assets', 'templates'), {str(expected_templates)!r}), (('assets', 'echo_model', 'echo.onnx'), {str(expected_model)!r}), (('icons', 'icon.png'), {str(expected_icon)!r}), (('i18n',), {str(expected_i18n)!r})):\n"
                "    resolved = pathlib.Path(ok.get_path_relative_to_exe(*parts)).resolve()\n"
                "    assert resolved == pathlib.Path(expected) and resolved.exists(), (parts, resolved, expected)\n"
                "print('DMG verification OK:', config.version, ok.get_path_relative_to_exe('assets', 'templates'))\n"
            )
            env = os.environ.copy()
            env.update({
                "OK_WW_RUN_PYTHON": "1",
                "OK_WW_DATA_DIR": str(data_dir),
                "QT_QPA_PLATFORM": "offscreen",
                "OK_DISABLE_SYSTEM_NOTIFICATIONS": "1",
            })
            _run([str(launcher), "-c", smoke], env=env)
        finally:
            subprocess.run(
                ["/usr/bin/hdiutil", "detach", str(mnt), "-force"],
                check=False,
            )


def _resolve_python_prefix(python_arg: str | None) -> Path:
    if python_arg:
        py = Path(python_arg).resolve()
        prefix = subprocess.check_output(
            [str(py), "-c", "import sys; print(sys.base_prefix)"],
            text=True,
        ).strip()
        return Path(prefix).resolve()
    return Path(sys.base_prefix).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build OK-WW macOS arm64 .app and .dmg")
    parser.add_argument("--version", default=None, help="Release/build version label (e.g. v3.8.31 or dev-abc12345)")
    parser.add_argument("--output-dir", default="dist", help="Directory where the .dmg and .sha256 are written")
    parser.add_argument("--python", default=None, help="Path to standalone python3.12 executable")
    parser.add_argument("--offline", action="store_true", help="Pass --offline to uv pip install")
    parser.add_argument("--verify-dmg", action="store_true", help="Mount the built DMG read-only and smoke-test launch")
    parser.add_argument("--keep-app", action="store_true", help="Also copy OK-WW.app into --output-dir")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[2]
    version = args.version or _detect_default_version(repo_root)
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    out_dmg = output_dir / dmg_filename(version)

    deps = extract_runtime_dependencies(repo_root / "pyproject.toml")
    src_python_prefix = _resolve_python_prefix(args.python)

    with tempfile.TemporaryDirectory(prefix="okww_build_") as tmp:
        app_path = Path(tmp) / BUNDLE_NAME
        contents = app_path / "Contents"
        macos_dir = contents / "MacOS"
        resources = contents / "Resources"
        macos_dir.mkdir(parents=True)
        resources.mkdir(parents=True)

        info_plist = build_info_plist(version)
        with (contents / "Info.plist").open("wb") as fh:
            plistlib.dump(info_plist, fh)

        build_icns(repo_root / "icons" / "icon.png", resources / "AppIcon.icns")
        compile_native_launcher(macos_dir / APP_NAME, version)
        bundle_python_runtime(src_python_prefix, resources / "python", deps, offline=args.offline)
        copy_app_files(repo_root, resources / "app")
        codesign_app(app_path)

        sha256 = create_dmg(app_path, out_dmg)
        if args.keep_app:
            kept = output_dir / BUNDLE_NAME
            if kept.exists():
                shutil.rmtree(kept)
            shutil.copytree(app_path, kept, symlinks=True)

    print(f"Built {out_dmg} ({out_dmg.stat().st_size / (1024 * 1024):.1f} MiB) sha256={sha256}", flush=True)

    if args.verify_dmg:
        verify_dmg(out_dmg, version)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
