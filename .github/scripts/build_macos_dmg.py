#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "ds-store>=1.3.1",
#   "mac-alias>=2.2.2",
# ]
# ///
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
import time
import tomllib

APP_NAME = "OK-WW"
BUNDLE_NAME = f"{APP_NAME}.app"
BUNDLE_ID = "com.ok-ww.macos"
MIN_MACOS_VERSION = "13.0"
DEFAULT_SIGNING_IDENTITY = "OK-WW Code Signing"
DMG_FORMAT = "ULMO"
DMG_WINDOW_WIDTH = 640
DMG_WINDOW_HEIGHT = 420
DMG_ICON_SIZE = 128
DMG_ICON_X = 320
DMG_ICON_Y = 172
DMG_BG_DIRNAME = ".background"
DMG_BG_FILENAME = "background.tiff"

_DMG_BG_OBJC = r"""
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <stdlib.h>
#import <stdio.h>

static void draw_glow(CGContextRef ctx, CGPoint center, CGFloat radius,
                      CGFloat r, CGFloat g, CGFloat b, CGFloat alpha) {
    CGColorSpaceRef cs = CGColorSpaceCreateDeviceRGB();
    CGFloat comps[12] = {
        r, g, b, alpha,
        r, g, b, alpha * 0.42,
        r, g, b, 0.0,
    };
    CGFloat locs[3] = { 0.0, 0.5, 1.0 };
    CGGradientRef grad = CGGradientCreateWithColorComponents(cs, comps, locs, 3);
    CGContextDrawRadialGradient(ctx, grad, center, 0.0, center, radius, 0);
    CGGradientRelease(grad);
    CGColorSpaceRelease(cs);
}

static void draw_centered_text(NSString *text, NSFont *font, NSColor *color,
                               CGFloat canvasWidth, CGFloat topY, CGFloat canvasHeight) {
    NSDictionary *attrs = @{
        NSFontAttributeName: font,
        NSForegroundColorAttributeName: color,
    };
    NSSize sz = [text sizeWithAttributes:attrs];
    CGFloat x = (canvasWidth - sz.width) * 0.5;
    CGFloat y = canvasHeight - topY - sz.height * 0.5;
    [text drawAtPoint:NSMakePoint(x, y) withAttributes:attrs];
}

int main(int argc, char *argv[]) {
    @autoreleasepool {
        if (argc < 2) {
            fprintf(stderr, "Usage: gen_dmg_bg <out.png> [scale]\n");
            return 2;
        }
        NSString *outPath = [NSString stringWithUTF8String:argv[1]];
        NSInteger scale = (argc >= 3) ? (NSInteger)strtol(argv[2], NULL, 10) : 2;
        if (scale != 1 && scale != 2) {
            scale = 2;
        }

        const CGFloat logicalW = 640.0;
        const CGFloat logicalH = 420.0;
        const NSInteger pxW = (NSInteger)(logicalW * scale);
        const NSInteger pxH = (NSInteger)(logicalH * scale);

        NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL
                          pixelsWide:pxW
                          pixelsHigh:pxH
                       bitsPerSample:8
                     samplesPerPixel:4
                            hasAlpha:YES
                            isPlanar:NO
                      colorSpaceName:NSDeviceRGBColorSpace
                         bytesPerRow:0
                        bitsPerPixel:0];
        if (!rep) {
            fprintf(stderr, "Failed to allocate NSBitmapImageRep\n");
            return 1;
        }
        [rep setSize:NSMakeSize(logicalW, logicalH)];

        NSGraphicsContext *nsCtx = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
        [NSGraphicsContext saveGraphicsState];
        [NSGraphicsContext setCurrentContext:nsCtx];

        CGContextRef ctx = [nsCtx CGContext];
        CGContextSetFillColorWithColor(ctx, [[NSColor whiteColor] CGColor]);
        CGContextFillRect(ctx, CGRectMake(0, 0, logicalW, logicalH));

        // Soft layered blue ambient lighting surrounding the centered app icon (320, 172 from top).
        draw_glow(ctx, CGPointMake(320.0, logicalH - 172.0), 175.0, 0.24, 0.56, 1.00, 0.30);
        draw_glow(ctx, CGPointMake(270.0, logicalH - 144.0), 135.0, 0.40, 0.78, 1.00, 0.26);
        draw_glow(ctx, CGPointMake(368.0, logicalH - 190.0), 140.0, 0.12, 0.44, 0.98, 0.24);
        draw_glow(ctx, CGPointMake(278.0, logicalH - 202.0), 125.0, 0.32, 0.80, 0.98, 0.20);
        draw_glow(ctx, CGPointMake(356.0, logicalH - 140.0), 125.0, 0.38, 0.52, 0.98, 0.18);

        NSString *headline = @"Double-click to install and open";
        NSString *subline = @"Installs automatically to Applications";
        NSColor *titleColor = [NSColor colorWithCalibratedRed:0.114 green:0.114 blue:0.122 alpha:1.0];
        NSColor *subColor = [NSColor colorWithCalibratedRed:0.388 green:0.388 blue:0.400 alpha:1.0];

        draw_centered_text(
            headline,
            [NSFont systemFontOfSize:21.0 weight:NSFontWeightSemibold],
            titleColor,
            logicalW,
            316.0,
            logicalH
        );
        draw_centered_text(
            subline,
            [NSFont systemFontOfSize:14.0 weight:NSFontWeightRegular],
            subColor,
            logicalW,
            350.0,
            logicalH
        );

        [NSGraphicsContext restoreGraphicsState];

        NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!png || ![png writeToFile:outPath atomically:YES]) {
            fprintf(stderr, "Failed to write PNG to %s\n", argv[1]);
            return 1;
        }
    }
    return 0;
}
"""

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
    char libpython_path[PATH_MAX];
    char app_dir[PATH_MAX];
    char main_py[PATH_MAX];

    if (snprintf(resources_dir, sizeof(resources_dir), "%s/Resources", contents_dir) >= (int)sizeof(resources_dir) ||
        snprintf(python_home, sizeof(python_home), "%s/python", resources_dir) >= (int)sizeof(python_home) ||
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
    char cert_file[PATH_MAX];
    int cert_len = snprintf(
        cert_file,
        sizeof(cert_file),
        "%s/lib/python3.12/site-packages/certifi/cacert.pem",
        python_home
    );
    if (cert_len > 0 && cert_len < (int)sizeof(cert_file) && access(cert_file, R_OK) == 0) {
        setenv("SSL_CERT_FILE", cert_file, 0);
    } else if (access("/etc/ssl/cert.pem", R_OK) == 0) {
        setenv("SSL_CERT_FILE", "/etc/ssl/cert.pem", 0);
    }

    const char *run_python = getenv("OK_WW_RUN_PYTHON");
    char **child_argv = calloc((size_t)argc + 3, sizeof(char *));
    if (!child_argv) {
        fprintf(stderr, "OK-WW: out of memory\n");
        return 1;
    }

    int idx = 0;
    child_argv[idx++] = exe_path;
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
    if (py_lib == NULL) {
        fprintf(stderr, "OK-WW: dlopen failed for %s: %s\n", libpython_path, dlerror());
        free(child_argv);
        return 127;
    }
    int (*py_bytes_main)(int, char **) = (int (*)(int, char **))dlsym(py_lib, "Py_BytesMain");
    if (py_bytes_main == NULL) {
        fprintf(stderr, "OK-WW: Py_BytesMain not found in %s: %s\n", libpython_path, dlerror());
        free(child_argv);
        return 127;
    }
    int rc = py_bytes_main(idx, child_argv);
    free(child_argv);
    return rc;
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


_PRUNED_PACKAGES = {
    "pip",
    "dulwich",
    "cryptography",
    "mcp",
    "mcp_types",
    "uvicorn",
    "starlette",
    "sse_starlette",
    "pydantic",
    "pydantic_core",
    "httpx2",
    "httpcore2",
    "jsonschema",
    "jsonschema_specifications",
    "rpds",
    "rpds_py",
    "referencing",
    "attrs",
    "websockets",
    "anyio",
    "h11",
    "click",
    "python_multipart",
    "multipart",
    "jwt",
    "pyjwt",
    "opentelemetry",
    "opentelemetry_api",
    "annotated_types",
    "typing_inspection",
    "cffi",
    "pycparser",
    "google",
    "protobuf",
}

_FAT_MACHO_MAGICS = {
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf",
    b"\xbf\xba\xfe\xca",
}


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=False)


def _normalize_pkg_name(name: str) -> str:
    return name.lower().replace("-", "_")


def prune_bundled_python(python_dir: Path) -> None:
    """Strip unused tools, stdlib modules, packages, tests, stubs, and caches from bundled Python."""
    for rel in ("bin", "include", "share", "lib/pkgconfig"):
        _remove_path(python_dir / rel)

    lib_dir = python_dir / "lib"
    if lib_dir.is_dir():
        for pattern in ("tcl*", "tk*", "itcl*", "thread*", "libtcl*.dylib", "libtk*.dylib"):
            for entry in lib_dir.glob(pattern):
                _remove_path(entry)

    stdlib_dir = lib_dir / "python3.12"
    if stdlib_dir.is_dir():
        for name in (
            "config-3.12-darwin",
            "lib2to3",
            "pydoc_data",
            "doctest.py",
            "pydoc.py",
            "turtle.py",
            "turtledemo",
            "idlelib",
            "tkinter",
            "ensurepip",
        ):
            _remove_path(stdlib_dir / name)

    site_packages = stdlib_dir / "site-packages"
    if site_packages.is_dir():
        for entry in list(site_packages.iterdir()):
            name = entry.name
            if name.endswith((".dist-info", ".egg-info")):
                base = name.rsplit(".", 1)[0]
                dist_name = base.split("-", 1)[0]
                if _normalize_pkg_name(dist_name) in _PRUNED_PACKAGES:
                    _remove_path(entry)
                continue
            if name.startswith("_cffi_backend") and name.endswith(".so"):
                _remove_path(entry)
                continue
            if _normalize_pkg_name(name) in _PRUNED_PACKAGES:
                _remove_path(entry)

        ort_capi = site_packages / "onnxruntime" / "capi"
        if ort_capi.is_dir():
            for dylib in ort_capi.glob("libonnxruntime*.dylib"):
                _remove_path(dylib)

        for rel in (
            "onnxruntime/transformers",
            "onnxruntime/quantization",
            "onnxruntime/tools",
            "onnxruntime/datasets",
            "onnxruntime/backend",
            "numpy/f2py",
            "numpy/testing",
            "numpy/doc",
            "ok/agent_resources",
            "ok/test",
        ):
            _remove_path(site_packages / rel)

        for dirpath, dirnames, _filenames in os.walk(site_packages, topdown=True):
            for d in list(dirnames):
                if d in ("tests", "test"):
                    _remove_path(Path(dirpath) / d)
                    dirnames.remove(d)

    for dirpath, dirnames, filenames in os.walk(python_dir, topdown=True):
        root_p = Path(dirpath)
        for d in list(dirnames):
            if d == "__pycache__":
                _remove_path(root_p / d)
                dirnames.remove(d)
        for fn in filenames:
            if fn.endswith((".pyc", ".pyo", ".pyi", ".a")):
                _remove_path(root_p / fn)

    # Remove dangling symlinks left after pruning (codesign --verify fails on them).
    for dirpath, dirnames, filenames in os.walk(python_dir, topdown=True):
        root_p = Path(dirpath)
        for name in list(dirnames) + list(filenames):
            entry = root_p / name
            if entry.is_symlink() and not entry.exists():
                entry.unlink(missing_ok=True)
                if name in dirnames:
                    dirnames.remove(name)


def thin_macho_binaries_to_arm64(root: Path) -> int:
    """Thin universal (fat) Mach-O binaries under root to arm64 while preserving symlinks and modes."""
    thinned = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            path = Path(dirpath) / fn
            if path.is_symlink() or not path.is_file():
                continue
            try:
                with path.open("rb") as fh:
                    magic = fh.read(4)
            except OSError:
                continue
            if magic not in _FAT_MACHO_MAGICS:
                continue
            archs_proc = subprocess.run(
                ["/usr/bin/lipo", "-archs", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            if archs_proc.returncode != 0:
                continue
            archs = archs_proc.stdout.split()
            if "arm64" not in archs or len(archs) <= 1:
                continue
            fd, tmp_name = tempfile.mkstemp(prefix=".thin_", dir=str(path.parent))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                _run(["/usr/bin/lipo", "-thin", "arm64", str(path), "-output", str(tmp_path)])
                shutil.copymode(path, tmp_path)
                os.replace(tmp_path, path)
                thinned += 1
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
    print(f"Thinned {thinned} universal Mach-O binaries to arm64 in {root}", flush=True)
    return thinned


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
    if not (src_python_prefix / "lib" / "libpython3.12.dylib").exists():
        raise FileNotFoundError(
            f"Expected relocatable standalone libpython3.12.dylib under {src_python_prefix / 'lib'} "
            f"(got framework or non-standalone Python at {src_python_prefix}). "
            "Use uv's managed standalone CPython via --python-preference only-managed."
        )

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

    if not (dst_python_dir / "lib" / "python3.12" / "site-packages" / "ok").is_dir():
        raise RuntimeError(
            f"Expected 'ok' package inside bundled site-packages ({dst_python_dir / 'lib' / 'python3.12' / 'site-packages'}); "
            "uv pip install may have targeted a host Python environment instead."
        )

    prune_bundled_python(dst_python_dir)
    certifi_pem = dst_python_dir / "lib" / "python3.12" / "site-packages" / "certifi" / "cacert.pem"
    if not certifi_pem.is_file():
        raise FileNotFoundError(f"Expected bundled certifi CA bundle at {certifi_pem}")
    thin_macho_binaries_to_arm64(dst_python_dir)


def _ignore_app_files(_directory: str, names: list[str]) -> set[str]:
    skip = {"__pycache__", ".DS_Store"}
    return {n for n in names if n in skip or n.endswith((".pyc", ".pyo"))}


def copy_app_files(repo_root: Path, dst_app_dir: Path) -> None:
    """Copy OK-WW macOS runtime sources, assets, icons, and i18n into the bundle."""
    dst_app_dir.mkdir(parents=True, exist_ok=True)
    directories = ("src", "assets", "i18n", "icons")
    files = ("main.py", "config.py", "LICENSE.txt")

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

    for required in (
        dst_app_dir / "main.py",
        dst_app_dir / "config.py",
        dst_app_dir / "assets" / "templates",
        dst_app_dir / "assets" / "echo_model" / "echo.onnx",
    ):
        if not required.exists():
            raise FileNotFoundError(f"Missing required bundled path: {required}")


def build_designated_requirement(bundle_id: str, cert_sha1: str) -> str:
    """Build a stable certificate-leaf designated requirement (no cdhash) so macOS TCC persists across updates."""
    return f'=designated => identifier "{bundle_id}" and certificate leaf = H"{cert_sha1.lower()}"'


def _resolve_signing_identity() -> str:
    explicit = os.environ.get("APPLE_SIGNING_IDENTITY")
    if explicit:
        return explicit
    try:
        proc = subprocess.run(
            ["/usr/bin/security", "find-identity", "-p", "codesigning"],
            capture_output=True,
            text=True,
            check=False,
        )
        if DEFAULT_SIGNING_IDENTITY in proc.stdout:
            return DEFAULT_SIGNING_IDENTITY
    except Exception:
        pass
    return "-"


def _extract_cert_sha1(identity: str) -> str | None:
    try:
        proc = subprocess.run(
            ["/usr/bin/security", "find-certificate", "-c", identity, "-Z"],
            capture_output=True,
            text=True,
            check=False,
        )
        match = re.search(r"SHA-1 hash:\s*([0-9A-Fa-f]{40})", proc.stdout)
        if match:
            return match.group(1).upper()
    except Exception:
        pass
    return None


def _strip_bundle_xattrs(app_path: Path) -> None:
    """Strip extended attributes that invalidate macOS code signatures and break TCC."""
    for attr in ("com.apple.FinderInfo", "com.apple.ResourceFork", "com.apple.quarantine"):
        subprocess.run(
            ["/usr/bin/xattr", "-dr", attr, str(app_path)],
            check=False,
            capture_output=True,
        )


def codesign_app(app_path: Path) -> None:
    """Sign OK-WW.app using persistent certificate identity (stable TCC requirement) or ad-hoc fallback."""
    _strip_bundle_xattrs(app_path)
    identity = _resolve_signing_identity()
    sign_cmd = ["/usr/bin/codesign", "--force", "--deep", "--sign", identity]
    cert_sha1 = None
    if identity != "-":
        cert_sha1 = _extract_cert_sha1(identity)
        if cert_sha1:
            req = build_designated_requirement(BUNDLE_ID, cert_sha1)
            sign_cmd.extend(["--requirements", req])
            print(f"Signing {app_path} with '{identity}' (SHA-1={cert_sha1}, non-cdhash requirement)", flush=True)
        else:
            print(f"Signing {app_path} with '{identity}' (SHA-1 lookup missed)", flush=True)
    else:
        print(f"Signing {app_path} ad-hoc (no persistent code signing identity found)", flush=True)
    sign_cmd.append(str(app_path))
    _run(sign_cmd)

    verify_proc = subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if verify_proc.returncode != 0:
        combined = f"{verify_proc.stdout}\n{verify_proc.stderr}"
        # On a developer machine where a self-signed cert is imported into login.keychain
        # without being root-trusted in System.keychain, verify signature integrity via
        # designated requirement instead of failing with CSSMERR_TP_NOT_TRUSTED.
        if identity != "-" and ("not trusted" in combined.lower() or "CSSMERR_TP_NOT_TRUSTED" in combined):
            req_proc = subprocess.run(
                ["/usr/bin/codesign", "-dv", "-r", "-", str(app_path)],
                capture_output=True,
                text=True,
                check=True,
            )
            req_out = f"{req_proc.stdout}\n{req_proc.stderr}"
            if f'identifier "{BUNDLE_ID}"' not in req_out or "cdhash" in req_out.lower():
                raise RuntimeError(f"Unexpected designated requirement for {app_path}: {req_out}")
            print("codesign integrity OK (self-signed cert not system-root-trusted on this host)", flush=True)
        else:
            sys.stderr.write(combined)
            raise subprocess.CalledProcessError(verify_proc.returncode, verify_proc.args)


def dmg_volume_name(raw_version: str) -> str:
    """Return the Finder DMG volume title (e.g. 'OK-WW 4.0.3' or 'OK-WW' for dev builds)."""
    text = (raw_version or "").strip()
    if not text or text.lower().startswith("dev") or not re.search(r"\d", text):
        return APP_NAME
    return f"{APP_NAME} {normalize_bundle_version(text)}"


def generate_dmg_background_png(out_path: Path, app_name: str = APP_NAME) -> None:
    """Compile and run a tiny AppKit helper to render a HiDPI white + blue-glow DMG background."""
    _ = app_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="okww_dmg_bg_") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / "gen_dmg_bg.m"
        exe = tmp_path / "gen_dmg_bg"
        src.write_text(_DMG_BG_OBJC, encoding="utf-8")
        _run([
            "/usr/bin/clang", "-fobjc-arc", "-O2",
            "-framework", "AppKit", "-framework", "CoreGraphics",
            "-o", str(exe), str(src),
        ])
        if out_path.suffix.lower() in (".tif", ".tiff"):
            bg_1x = tmp_path / "bg_1x.png"
            bg_2x = tmp_path / "bg_2x.png"
            _run([str(exe), str(bg_1x), "1"])
            _run([str(exe), str(bg_2x), "2"])
            _run(["/usr/bin/tiffutil", "-cathidpicheck", str(bg_1x), str(bg_2x), "-out", str(out_path)])
        else:
            _run([str(exe), str(out_path), "2"])


def build_dmg_ds_store_config(
    vol_name: str,
    bundle_name: str = BUNDLE_NAME,
    *,
    bg_alias_bytes: bytes | None = None,
) -> dict:
    """Build deterministic Finder .DS_Store records for the centered single-icon DMG window."""
    _ = vol_name
    left, top = 200, 120
    bwsp = {
        "ShowStatusBar": False,
        "WindowBounds": f"{{{{{left}, {top}}}, {{{DMG_WINDOW_WIDTH}, {DMG_WINDOW_HEIGHT}}}}}",
        "ContainerShowSidebar": False,
        "PreviewPaneVisibility": False,
        "SidebarWidth": 0,
        "ShowTabView": False,
        "ShowToolbar": False,
        "ShowPathbar": False,
        "ShowSidebar": False,
    }
    icvp = {
        "viewOptionsVersion": 1,
        "backgroundType": 2 if bg_alias_bytes else 1,
        "backgroundColorRed": 1.0,
        "backgroundColorGreen": 1.0,
        "backgroundColorBlue": 1.0,
        "gridOffsetX": 0.0,
        "gridOffsetY": 0.0,
        "gridSpacing": 100.0,
        "arrangeBy": "none",
        "showIconPreview": True,
        "showItemInfo": False,
        "labelOnBottom": True,
        "textSize": 14.0,
        "iconSize": float(DMG_ICON_SIZE),
        "scrollPositionX": 0.0,
        "scrollPositionY": 0.0,
    }
    if bg_alias_bytes:
        icvp["backgroundImageAlias"] = bg_alias_bytes
    return {
        "bwsp": bwsp,
        "icvp": icvp,
        "icvl": (b"type", b"icnv"),
        "icon_locations": {bundle_name: (DMG_ICON_X, DMG_ICON_Y)},
    }


def _can_write_ds_store() -> bool:
    try:
        import ds_store  # noqa: F401
        import mac_alias  # noqa: F401
        return True
    except ImportError:
        return False


def write_dmg_ds_store(mount_path: Path, vol_name: str, bundle_name: str = BUNDLE_NAME) -> bool:
    """Write Finder .DS_Store directly via ds_store and mac_alias without needing Finder AppleScript."""
    try:
        from ds_store import DSStore
        from mac_alias import Alias
    except ImportError:
        return False

    bg_path = mount_path / DMG_BG_DIRNAME / DMG_BG_FILENAME
    alias = Alias.for_file(str(bg_path))
    alias.volume.posix_path = f"/Volumes/{vol_name}".encode("utf-8")
    cfg = build_dmg_ds_store_config(vol_name, bundle_name, bg_alias_bytes=alias.to_bytes())

    ds_path = mount_path / ".DS_Store"
    with DSStore.open(str(ds_path), "w+") as store:
        store["."]["vSrn"] = ("long", 1)
        store["."]["bwsp"] = cfg["bwsp"]
        store["."]["icvp"] = cfg["icvp"]
        store["."]["icvl"] = cfg["icvl"]
        for name, location in cfg["icon_locations"].items():
            store[name]["Iloc"] = location
    return True


def _applescript_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def build_finder_applescript(vol_name: str, bundle_name: str = BUNDLE_NAME) -> str:
    """Build AppleScript that configures the mounted DMG as a clean single-icon Finder window."""
    q_vol = _applescript_quote(vol_name)
    q_bundle = _applescript_quote(bundle_name)
    left, top = 200, 120
    right, bottom = left + DMG_WINDOW_WIDTH, top + DMG_WINDOW_HEIGHT
    return "\n".join([
        'tell application "Finder"',
        f'  tell disk "{q_vol}"',
        "    open",
        "    set current view of container window to icon view",
        "    set toolbar visible of container window to false",
        "    set statusbar visible of container window to false",
        f"    set the bounds of container window to {{{left}, {top}, {right}, {bottom}}}",
        "    set viewOptions to the icon view options of container window",
        "    set arrangement of viewOptions to not arranged",
        f"    set icon size of viewOptions to {DMG_ICON_SIZE}",
        "    set text size of viewOptions to 14",
        f'    set background picture of viewOptions to file "{DMG_BG_DIRNAME}:{DMG_BG_FILENAME}"',
        f'    set position of item "{q_bundle}" of container window to {{{DMG_ICON_X}, {DMG_ICON_Y}}}',
        "    close",
        "    open",
        "    update without registering applications",
        "    delay 1",
        "    close",
        "  end tell",
        "end tell",
        "",
    ])


def _set_custom_volume_icon_flag(mount_point: Path) -> None:
    """Hide .VolumeIcon.icns and mark the volume root with kHasCustomIcon (0x0400), best-effort."""
    icon_file = mount_point / ".VolumeIcon.icns"
    if not icon_file.is_file():
        return
    subprocess.run(["/usr/bin/chflags", "hidden", str(icon_file)], check=False)
    setfile = Path("/usr/bin/SetFile")
    if setfile.is_file():
        subprocess.run([str(setfile), "-a", "C", str(mount_point)], check=False)
        return
    # 32-byte FinderInfo with kHasCustomIcon (big-endian uint16 0x0400 at byte offset 8).
    finder_info = bytearray(32)
    finder_info[8] = 0x04
    subprocess.run(
        ["/usr/bin/xattr", "-wx", "com.apple.FinderInfo", finder_info.hex(), str(mount_point)],
        check=False,
    )


def _dir_size_mb(path: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.is_symlink():
                continue
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return max(1, (total + (1024 * 1024) - 1) // (1024 * 1024))


def _parse_hdiutil_attach_plist(plist_bytes: bytes) -> tuple[str | None, Path | None]:
    data = plistlib.loads(plist_bytes)
    dev_entry = None
    mount_point = None
    for entity in data.get("system-entities", []):
        if entity.get("dev-entry") and dev_entry is None:
            dev_entry = str(entity["dev-entry"])
        if entity.get("mount-point"):
            mount_point = Path(str(entity["mount-point"]))
            if entity.get("dev-entry"):
                dev_entry = str(entity["dev-entry"])
            break
    return dev_entry, mount_point


def create_dmg(app_path: Path, out_dmg: Path, version: str = "") -> str:
    """Create a Gemini-style single-icon ULMO (LZMA) DMG and write its .sha256 sidecar."""
    out_dmg.parent.mkdir(parents=True, exist_ok=True)
    if out_dmg.exists():
        out_dmg.unlink()

    vol_name = dmg_volume_name(version)
    with tempfile.TemporaryDirectory(prefix="okww_dmg_stage_") as tmp:
        tmp_path = Path(tmp)
        stage = tmp_path / "stage"
        bg_dir = stage / DMG_BG_DIRNAME
        rw_dmg = tmp_path / "rw.dmg"
        stage.mkdir(parents=True)
        bg_dir.mkdir(parents=True)

        shutil.copytree(app_path, stage / BUNDLE_NAME, symlinks=True)
        generate_dmg_background_png(bg_dir / DMG_BG_FILENAME, APP_NAME)

        icns_src = app_path / "Contents" / "Resources" / "AppIcon.icns"
        if icns_src.is_file():
            shutil.copy2(icns_src, stage / ".VolumeIcon.icns")

        _run([
            "/usr/bin/hdiutil", "create",
            "-volname", vol_name,
            "-srcfolder", str(stage),
            "-fs", "HFS+",
            "-ov",
            "-format", "UDRW",
            str(rw_dmg),
        ])

        target_mb = _dir_size_mb(stage) + 40
        resize_proc = subprocess.run(
            ["/usr/bin/hdiutil", "resize", "-size", f"{target_mb}m", str(rw_dmg)],
            capture_output=True,
            text=True,
            check=False,
        )
        if resize_proc.returncode != 0:
            print(f"Note: hdiutil resize skipped ({resize_proc.stderr.strip()})", flush=True)

        attach_cmd = ["/usr/bin/hdiutil", "attach", "-readwrite", "-noverify", "-noautoopen"]
        if _can_write_ds_store():
            attach_cmd.append("-nobrowse")
        attach_cmd.extend(["-plist", str(rw_dmg)])
        attach_proc = subprocess.run(
            attach_cmd,
            capture_output=True,
            check=True,
        )
        dev_entry, mount_path = _parse_hdiutil_attach_plist(attach_proc.stdout)
        if mount_path is None:
            raise RuntimeError(f"Failed to determine mount point for writable DMG {rw_dmg}")
        try:
            styled = write_dmg_ds_store(mount_path, vol_name, BUNDLE_NAME)
            if not styled:
                script = build_finder_applescript(mount_path.name, BUNDLE_NAME)
                try:
                    os_proc = subprocess.run(
                        ["/usr/bin/osascript", "-"],
                        input=script,
                        text=True,
                        capture_output=True,
                        timeout=25,
                        check=False,
                    )
                    if os_proc.returncode != 0:
                        print(
                            f"Warning: Finder DMG styling returned {os_proc.returncode}: "
                            f"{os_proc.stderr.strip()}",
                            flush=True,
                        )
                except Exception as error:
                    print(f"Warning: Finder DMG styling skipped ({error})", flush=True)
                time.sleep(1.0)
            subprocess.run(["/usr/bin/chflags", "hidden", str(mount_path / DMG_BG_DIRNAME)], check=False)
            # Finder hides .app extensions automatically; SetFile -a E writes
            # com.apple.FinderInfo onto OK-WW.app and invalidates its code signature.
            _strip_bundle_xattrs(mount_path / BUNDLE_NAME)
            _set_custom_volume_icon_flag(mount_path)
            for leftover in (".Trashes", ".fseventsd"):
                shutil.rmtree(mount_path / leftover, ignore_errors=True)
            subprocess.run(["/bin/sync"], check=False)
            time.sleep(0.5)
        finally:
            detach_target = dev_entry or str(mount_path)
            detach_proc = subprocess.run(
                ["/usr/bin/hdiutil", "detach", detach_target],
                capture_output=True,
                text=True,
                check=False,
            )
            if detach_proc.returncode != 0:
                time.sleep(1.0)
                subprocess.run(
                    ["/usr/bin/hdiutil", "detach", detach_target, "-force"],
                    check=False,
                )

        _run([
            "/usr/bin/hdiutil", "convert",
            str(rw_dmg),
            "-format", DMG_FORMAT,
            "-ov",
            "-o", str(out_dmg),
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
    """Mount the DMG read-only and verify single-icon Gemini layout, launcher, and bundled imports."""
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
            bg_file = mnt / DMG_BG_DIRNAME / DMG_BG_FILENAME
            ds_store_file = mnt / ".DS_Store"
            if not launcher.is_file():
                raise FileNotFoundError(f"Missing launcher inside mounted DMG: {launcher}")
            if not bg_file.is_file():
                raise FileNotFoundError(f"Missing DMG background image inside mounted DMG: {bg_file}")
            if not ds_store_file.is_file() or ds_store_file.stat().st_size == 0:
                raise FileNotFoundError(f"Missing or empty .DS_Store inside mounted DMG: {ds_store_file}")
            if (mnt / "Applications").exists() or (mnt / "Applications").is_symlink():
                raise RuntimeError("Unexpected Applications entry in single-icon Gemini-style DMG")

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
                "from src.macos_support import install_macos_support, find_macos_game_app\n"
                "from src.macos_support.capture import MacSCKCaptureMethod, MacCGWindowCaptureMethod\n"
                "from src.macos_support.click_guard import install_macos_click_guard\n"
                "from src.macos_support.tall_viewport import install_macos_tall_viewport_patches\n"
                "from src.macos_support.interaction import QuartzInteraction\n"
                "from src.macos_support.macos_window import MacHwndWindow\n"
                "from src.macos_support.qt_ui import install_macos_qt_ui_patches\n"
                "from src.macos_support.trigger_shortcuts import MacOSTriggerShortcutsController, install_macos_trigger_shortcuts\n"
                "from src.macos_support.liquid_glass import apply_macos_liquid_glass\n"
                "from src.macos_support.permissions_ui import MacOSPermissionsDialog\n"
                "from src.macos_support.menu_bar import MacOSMenuBarController\n"
                "from src.macos_support.tray_menu import MacOSTrayMenuController\n"
                "from src.macos_support.notifications import MacOSSystemNotifier\n"
                "from src.macos_support.updater import MacOSUpdateDialog, _build_ssl_context, select_macos_dmg_release\n"
                "from src.macos_support.dmg_installer import is_running_from_dmg, maybe_install_from_dmg_and_relaunch\n"
                "assert is_running_from_dmg('/Volumes/OK-WW 4.0.3/OK-WW.app', check_mount=False)\n"
                "assert not is_running_from_dmg('/Applications/OK-WW.app')\n"
                "assert os.path.exists(sys.executable), sys.executable\n"
                "import certifi, requests, ssl, urllib.request\n"
                "assert ssl.HAS_SNI\n"
                "assert os.path.isfile(certifi.where()), certifi.where()\n"
                "assert os.path.isfile(os.environ.get('SSL_CERT_FILE', '')), os.environ.get('SSL_CERT_FILE')\n"
                "assert len(ssl.create_default_context().get_ca_certs()) > 0\n"
                "assert len(_build_ssl_context().get_ca_certs()) > 0\n"
                "assert Foundation.NSBundle.mainBundle().bundleIdentifier() == 'com.ok-ww.macos', Foundation.NSBundle.mainBundle().bundleIdentifier()\n"
                "assert UserNotifications.UNUserNotificationCenter.currentNotificationCenter() is not None\n"
                f"assert os.path.realpath(os.getcwd()) == os.path.realpath({str(data_dir)!r}), os.getcwd()\n"
                f"assert config.version == {expected_version!r}, f'version mismatch: {{config.version!r}}'\n"
                f"for parts, expected in ((('assets', 'templates'), {str(expected_templates)!r}), (('assets', 'echo_model', 'echo.onnx'), {str(expected_model)!r}), (('icons', 'icon.png'), {str(expected_icon)!r}), (('i18n',), {str(expected_i18n)!r})):\n"
                "    resolved = pathlib.Path(ok.get_path_relative_to_exe(*parts)).resolve()\n"
                "    assert resolved == pathlib.Path(expected) and resolved.exists(), (parts, resolved, expected)\n"
                f"sess = onnxruntime.InferenceSession({str(expected_model)!r}, providers=['CPUExecutionProvider'])\n"
                "assert sess.get_inputs()\n"
                "from onnxocr.onnx_paddleocr import ONNXPaddleOcr\n"
                "ocr = ONNXPaddleOcr(use_angle_cls=False, use_gpu=False)\n"
                "assert ocr is not None\n"
                "print('DMG verification OK:', config.version, ok.get_path_relative_to_exe('assets', 'templates'))\n"
            )
            env = os.environ.copy()
            env.update({
                "OK_WW_RUN_PYTHON": "1",
                "OK_WW_DATA_DIR": str(data_dir),
                "QT_QPA_PLATFORM": "offscreen",
                "OK_DISABLE_SYSTEM_NOTIFICATIONS": "1",
                "OK_WW_DISABLE_DMG_AUTO_INSTALL": "1",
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

        sha256 = create_dmg(app_path, out_dmg, version=version)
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
