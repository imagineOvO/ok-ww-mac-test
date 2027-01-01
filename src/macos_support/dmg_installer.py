"""Gemini-style automatic macOS DMG-to-Applications installer and relauncher."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

logger = logging.getLogger(__name__)

APP_BUNDLE_NAME = "OK-WW.app"
BUNDLE_ID = "com.ok-ww.macos"

_STRINGS = {
    "en": {
        "title": "Installing OK-WW",
        "subtitle": "Copying to Applications and opening…",
    },
    "zh_CN": {
        "title": "正在安装 OK-WW",
        "subtitle": "正在复制到“应用程序”并启动…",
    },
    "zh_TW": {
        "title": "正在安裝 OK-WW",
        "subtitle": "正在複製到「應用程式」並啟動…",
    },
    "es": {
        "title": "Instalando OK-WW",
        "subtitle": "Copiando a Aplicaciones y abriendo…",
    },
    "ja": {
        "title": "OK-WW をインストール中",
        "subtitle": "アプリケーションへコピーして起動しています…",
    },
    "ko": {
        "title": "OK-WW 설치 중",
        "subtitle": "응용 프로그램에 복사하고 여는 중…",
    },
}


def _ui_strings(locale_name: str | None = None) -> dict[str, str]:
    loc = locale_name
    if loc is None:
        try:
            from src.macos_support.notifications import _locale_bucket, get_ui_locale_name

            return _STRINGS[_locale_bucket(get_ui_locale_name())]
        except Exception:
            loc = os.environ.get("LC_ALL") or os.environ.get("LANG") or "en_US"
    try:
        from src.macos_support.notifications import _locale_bucket

        return _STRINGS[_locale_bucket(loc)]
    except Exception:
        pass
    low = str(loc).strip().replace("-", "_").lower()
    if low.startswith(("zh_tw", "zh_hk", "zh_mo")) or low == "zh_hant" or low.startswith("zh_hant_"):
        return _STRINGS["zh_TW"]
    if low == "zh" or low.startswith("zh_"):
        return _STRINGS["zh_CN"]
    if low in ("ja", "jp") or low.startswith(("ja_", "jp_")):
        return _STRINGS["ja"]
    if low in ("ko", "kr") or low.startswith(("ko_", "kr_")):
        return _STRINGS["ko"]
    if low == "es" or low.startswith("es_"):
        return _STRINGS["es"]
    return _STRINGS["en"]


def resolve_current_app_bundle(bundle_dir_env: str | None = None) -> Path | None:
    """Resolve the enclosing ``.app`` bundle path for the running OK-WW process."""
    raw = os.environ.get("OK_WW_BUNDLE_DIR") if bundle_dir_env is None else bundle_dir_env
    if raw:
        path = Path(raw)
        for candidate in (path, *path.parents):
            if candidate.suffix == ".app" and candidate.is_dir():
                return candidate
    if sys.platform == "darwin":
        try:
            import Foundation

            bundle = Foundation.NSBundle.mainBundle()
            if bundle is not None:
                bp = str(bundle.bundlePath() or "")
                if bp.endswith(".app") and Path(bp).is_dir():
                    return Path(bp)
        except Exception:
            pass
    return None


def is_running_from_dmg(bundle_path: Path | str | None, *, check_mount: bool = True) -> bool:
    """Return True when running from a mounted read-only DMG volume or App Translocation."""
    if not bundle_path:
        return False
    raw = str(bundle_path).strip()
    if not raw:
        return False
    path_str = os.path.realpath(raw) if os.path.exists(raw) else raw

    if "/AppTranslocation/" in path_str:
        return True

    if path_str.startswith("/Applications/"):
        return False
    user_apps_prefix = str(Path.home() / "Applications") + "/"
    if path_str.startswith(user_apps_prefix):
        return False

    if path_str.startswith("/Volumes/"):
        if not check_mount:
            return True
        try:
            rdonly_flag = getattr(os, "ST_RDONLY", 1)
            if os.statvfs(path_str).f_flag & rdonly_flag:
                return True
        except OSError:
            pass
        return not os.access(path_str, os.W_OK)

    return False


def get_dmg_mount_point(bundle_path: Path | str | None) -> Path | None:
    """Return ``/Volumes/<VolumeName>`` for a bundle inside a mounted DMG, else ``None``."""
    if not bundle_path:
        return None
    path_str = str(bundle_path)
    if "/AppTranslocation/" in path_str or not path_str.startswith("/Volumes/"):
        return None
    parts = Path(path_str).parts
    if len(parts) < 3 or parts[0] != "/" or parts[1] != "Volumes":
        return None
    return Path("/Volumes") / parts[2]


def choose_install_target(
    app_name: str = APP_BUNDLE_NAME,
    *,
    system_apps: Path | None = None,
    user_apps: Path | None = None,
) -> Path:
    """Prefer ``/Applications/<app_name>`` when writable, else ``~/Applications/<app_name>``."""
    sys_dir = Path("/Applications") if system_apps is None else Path(system_apps)
    sys_target = sys_dir / app_name
    if sys_dir.is_dir() and os.access(sys_dir, os.W_OK):
        if not sys_target.exists() or os.access(sys_target, os.W_OK):
            return sys_target
    usr_dir = (Path.home() / "Applications") if user_apps is None else Path(user_apps)
    return usr_dir / app_name


def _terminate_other_instances(bundle_id: str = BUNDLE_ID) -> None:
    """Best-effort terminate any other running OK-WW instance before replacing the bundle."""
    if sys.platform != "darwin":
        return
    try:
        import AppKit

        apps = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle_id)
        my_pid = os.getpid()
        others = [proc for proc in (apps or ()) if int(proc.processIdentifier()) != my_pid]
        for proc in others:
            try:
                proc.terminate()
            except Exception:
                pass
        deadline = time.monotonic() + 1.5
        while others and time.monotonic() < deadline:
            alive = [proc for proc in others if not proc.isTerminated()]
            if not alive:
                break
            time.sleep(0.1)
            others = alive
    except Exception as error:
        logger.debug("Skipped terminating existing instances: %s", error)


def install_bundle_to_applications(
    source_app: Path,
    target_app: Path,
    *,
    copy_fn=None,
) -> Path:
    """Copy ``source_app`` into a sibling staging path and atomically swap it into ``target_app``."""
    source_app = Path(source_app)
    target_app = Path(target_app)
    if not source_app.is_dir():
        raise FileNotFoundError(f"Source app bundle does not exist: {source_app}")

    target_app.parent.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    staging = target_app.parent / f".{target_app.name}.installing.{pid}"
    backup = target_app.parent / f".{target_app.name}.backup.{pid}"

    if staging.exists():
        shutil.rmtree(staging, ignore_errors=False)

    try:
        if copy_fn is not None:
            copy_fn(source_app, staging)
        elif sys.platform == "darwin":
            subprocess.run(["/usr/bin/ditto", str(source_app), str(staging)], check=True)
        else:
            shutil.copytree(source_app, staging, symlinks=True)

        if sys.platform == "darwin":
            for attr in ("com.apple.quarantine", "com.apple.FinderInfo", "com.apple.ResourceFork"):
                subprocess.run(
                    ["/usr/bin/xattr", "-dr", attr, str(staging)],
                    check=False,
                    capture_output=True,
                )
            try:
                from src.macos_support.updater import _resign_with_local_identity_if_needed

                _resign_with_local_identity_if_needed(staging)
            except Exception as error:
                logger.debug("Optional local re-sign skipped during DMG install: %s", error)

        _terminate_other_instances()

        if backup.exists():
            shutil.rmtree(backup, ignore_errors=False)

        had_existing = target_app.exists() or target_app.is_symlink()
        if had_existing:
            os.rename(target_app, backup)
        try:
            os.rename(staging, target_app)
        except Exception:
            if had_existing and backup.exists() and not target_app.exists():
                os.rename(backup, target_app)
            raise

        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return target_app
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise


def build_relaunch_and_eject_script(
    target_app: Path,
    current_pid: int,
    dmg_mount: Path | None = None,
) -> str:
    """Build a POSIX helper script that opens the installed app, waits for exit, and ejects the DMG."""
    s_target = shlex.quote(str(target_app))
    pid = int(current_pid)
    lines = [
        "#!/bin/sh",
        "set -u",
        f"PID={pid}",
        f"TARGET={s_target}",
        '/usr/bin/open -n "$TARGET"',
        "i=0",
        'while kill -0 "$PID" 2>/dev/null && [ "$i" -lt 50 ]; do',
        "  sleep 0.2",
        "  i=$((i + 1))",
        "done",
    ]
    if dmg_mount is not None and str(dmg_mount).startswith("/Volumes/"):
        s_mount = shlex.quote(str(dmg_mount))
        lines.extend([
            f"MOUNT={s_mount}",
            'if [ -d "$MOUNT" ]; then',
            '  /usr/bin/hdiutil detach "$MOUNT" -quiet 2>/dev/null || (sleep 1 && /usr/bin/hdiutil detach "$MOUNT" -quiet 2>/dev/null || true)',
            "fi",
        ])
    lines.append('rm -f "$0"')
    return "\n".join(lines) + "\n"


def spawn_relaunch_and_eject(
    target_app: Path,
    dmg_mount: Path | None = None,
    *,
    current_pid: int | None = None,
) -> Path:
    """Launch a detached helper script to open ``target_app`` and eject ``dmg_mount``."""
    pid = os.getpid() if current_pid is None else int(current_pid)
    fd, tmp_name = tempfile.mkstemp(prefix="okww_dmg_install_", suffix=".sh")
    os.close(fd)
    script_path = Path(tmp_name)
    script_path.write_text(
        build_relaunch_and_eject_script(target_app, pid, dmg_mount=dmg_mount),
        encoding="utf-8",
    )
    script_path.chmod(0o700)
    subprocess.Popen(
        ["/bin/sh", str(script_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return script_path


def _install_with_progress_ui(source_app: Path, target_app: Path) -> Path:
    """Run bundle installation in a background thread with a compact Apple-style progress window."""
    if os.environ.get("OK_WW_NO_INSTALL_UI") == "1":
        return install_bundle_to_applications(source_app, target_app)

    try:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QIcon, QPixmap
        from PySide6.QtWidgets import (
            QApplication,
            QFrame,
            QHBoxLayout,
            QLabel,
            QProgressBar,
            QVBoxLayout,
            QWidget,
        )
    except Exception:
        return install_bundle_to_applications(source_app, target_app)

    qapp = QApplication.instance()
    owns_app = qapp is None
    if owns_app:
        try:
            qapp = QApplication(sys.argv[:1])
        except Exception:
            return install_bundle_to_applications(source_app, target_app)

    strings = _ui_strings()
    dark = False
    try:
        palette = qapp.palette()
        dark = palette.window().color().lightness() < 128
    except Exception:
        pass

    bg = "#2C2C2E" if dark else "#FFFFFF"
    border = "#48484A" if dark else "#E5E5EA"
    title_fg = "#F5F5F7" if dark else "#1D1D1F"
    sub_fg = "#AEAEB2" if dark else "#636366"
    track_bg = "#3A3A3C" if dark else "#E5E5EA"

    win = QWidget()
    win.setWindowTitle(strings["title"])
    win.setWindowFlags(
        Qt.WindowType.Window
        | Qt.WindowType.WindowStaysOnTopHint
    )
    win.setStyleSheet(f"background: {bg};")
    win.setFixedSize(360, 148)

    outer = QVBoxLayout(win)
    outer.setContentsMargins(0, 0, 0, 0)

    card = QFrame(win)
    card.setObjectName("dmgInstallCard")
    card.setStyleSheet(
        f"QFrame#dmgInstallCard {{ background: {bg}; border: 1px solid {border}; }}"
    )
    outer.addWidget(card)

    body = QVBoxLayout(card)
    body.setContentsMargins(24, 22, 24, 22)
    body.setSpacing(14)

    header = QHBoxLayout()
    header.setSpacing(14)

    icon_label = QLabel(card)
    icon_label.setFixedSize(52, 52)
    bundle_dir = os.environ.get("OK_WW_BUNDLE_DIR")
    icon_path = Path(bundle_dir) / "icons" / "icon.png" if bundle_dir else None
    if icon_path is not None and icon_path.is_file():
        pm = QPixmap(str(icon_path))
        if not pm.isNull():
            icon_label.setPixmap(
                pm.scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            win.setWindowIcon(QIcon(pm))
    header.addWidget(icon_label)

    text_col = QVBoxLayout()
    text_col.setSpacing(3)
    title_label = QLabel(strings["title"], card)
    title_label.setStyleSheet(f"color: {title_fg}; font-size: 16px; font-weight: 600; background: transparent;")
    sub_label = QLabel(strings["subtitle"], card)
    sub_label.setStyleSheet(f"color: {sub_fg}; font-size: 12px; background: transparent;")
    sub_label.setWordWrap(True)
    text_col.addWidget(title_label)
    text_col.addWidget(sub_label)
    text_col.addStretch(1)
    header.addLayout(text_col, 1)
    body.addLayout(header)

    progress = QProgressBar(card)
    progress.setRange(0, 0)
    progress.setTextVisible(False)
    progress.setFixedHeight(6)
    progress.setStyleSheet(
        f"QProgressBar {{ background: {track_bg}; border: none; border-radius: 3px; }}"
        "QProgressBar::chunk { background: #004C99; border-radius: 3px; }"
    )
    body.addWidget(progress)

    try:
        screen = qapp.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            win.move(geo.center().x() - win.width() // 2, geo.center().y() - win.height() // 2)
    except Exception:
        pass

    result: dict[str, object] = {"done": False, "path": None, "error": None}

    def _worker() -> None:
        try:
            result["path"] = install_bundle_to_applications(source_app, target_app)
        except Exception as exc:
            result["error"] = exc
        finally:
            result["done"] = True

    thread = threading.Thread(target=_worker, name="DMGAutoInstall", daemon=True)
    thread.start()

    timer = QTimer(win)

    def _poll() -> None:
        if result["done"]:
            timer.stop()
            win.close()
            if owns_app:
                qapp.quit()

    timer.timeout.connect(_poll)
    timer.start(80)

    win.show()
    win.raise_()
    win.activateWindow()
    if owns_app:
        qapp.exec()
    else:
        while not result["done"]:
            qapp.processEvents()
            time.sleep(0.05)
        timer.stop()
        win.close()
    thread.join(timeout=2.0)

    if result["error"] is not None:
        raise result["error"]  # type: ignore[misc]
    return result["path"] or target_app  # type: ignore[return-value]


def maybe_install_from_dmg_and_relaunch() -> bool:
    """If launched from a DMG or App Translocation, install to Applications, relaunch, and eject."""
    if sys.platform != "darwin":
        return False
    if (
        os.environ.get("OK_WW_DISABLE_DMG_AUTO_INSTALL") == "1"
        or os.environ.get("OK_WW_RUN_PYTHON") == "1"
        or os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("QT_QPA_PLATFORM") == "offscreen"
    ):
        return False
    try:
        source_app = resolve_current_app_bundle()
        if source_app is None or not is_running_from_dmg(source_app):
            return False
        target_app = choose_install_target(source_app.name)
        if source_app.resolve() == target_app.resolve():
            return False
        logger.info("Auto-installing %s -> %s", source_app, target_app)
        installed_app = _install_with_progress_ui(source_app, target_app)
        spawn_relaunch_and_eject(installed_app, get_dmg_mount_point(source_app))
        return True
    except Exception as error:
        logger.warning("DMG auto-install failed; continuing launch in place: %s", error)
        return False
