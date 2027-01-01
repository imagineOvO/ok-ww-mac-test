"""macOS launch update checker, Liquid Glass update dialog, and direct DMG self-updater."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)
import shiboken6

from ok.util.logger import Logger
from src.macos_support.liquid_glass import apply_macos_liquid_glass
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name

logger = Logger.get_logger(__name__)

_DEFAULT_GITHUB_REPO = "ok-oldking/ok-wuthering-waves"
_GITHUB_URL_RE = re.compile(r"github\.com/([^/\s]+/[^/\s]+?)(?:\.git)?/?$")


def _resolve_github_repo() -> str:
    override = str(os.environ.get("OK_WW_MACOS_UPDATE_REPO") or "").strip()
    if override:
        return override
    try:
        import config as app_config
        links = getattr(app_config, "config", {}).get("links", {})
        url = str((links.get("default") or {}).get("github") or "").strip()
        match = _GITHUB_URL_RE.search(url)
        if match:
            return match.group(1)
    except Exception:
        pass
    return _DEFAULT_GITHUB_REPO


GITHUB_REPO = _resolve_github_repo()
GITHUB_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=15"
UPDATER_STATE_FILENAME = "_macos_updater.json"
DEFAULT_SIGNING_IDENTITY = "OK-WW Code Signing"
_USER_AGENT = "OK-WW-macOS-Updater/1.0"

_VERSION_RE = re.compile(
    r"^v?(?P<major>\d+)\.(?P<minor>\d+)(?:\.(?P<patch>\d+))?(?:[-.](?P<pre_tag>[a-zA-Z]+)(?:[.-]?(?P<pre_num>\d+))?)?$"
)

_STRINGS = {
    "zh_TW": {
        "title": "發現新版本",
        "subtitle": "偵測到較新的 macOS 版本，可直接下載並取代目前應用程式。",
        "update_now": "立即更新",
        "later": "稍後更新",
        "skip_version": "略過此版本",
        "cancel": "取消",
        "open_release": "開啟下載頁面",
        "downloading": "正在下載… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "正在下載… {done:.1f} MB",
        "verifying": "正在驗證檔案完整性 (SHA-256)…",
        "extracting": "正在解壓縮並準備更新…",
        "relaunching": "正在取代舊版本並重新啟動…",
        "cancelled": "已取消下載。",
        "err_generic": "更新失敗：{err}",
        "err_sha": "SHA-256 驗證失敗，已中止更新。",
        "err_readonly": "無法寫入目標位置，請手動開啟下載頁面更新。",
        "up_to_date": "目前已是最新版本 ({version})",
        "check_failed": "檢查更新失敗：{err}",
        "notes_empty": "（此版本未提供更新說明）",
        "help_title": "更新說明",
        "size_mb": "{size:.1f} MB",
    },
    "zh_CN": {
        "title": "发现新版本",
        "subtitle": "检测到较新的 macOS 版本，可直接下载并替换当前应用。",
        "update_now": "立即更新",
        "later": "稍后更新",
        "skip_version": "跳过此版本",
        "cancel": "取消",
        "open_release": "打开下载页面",
        "downloading": "正在下载… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "正在下载… {done:.1f} MB",
        "verifying": "正在验证文件完整性 (SHA-256)…",
        "extracting": "正在解压并准备更新…",
        "relaunching": "正在替换旧版本并重新启动…",
        "cancelled": "已取消下载。",
        "err_generic": "更新失败：{err}",
        "err_sha": "SHA-256 验证失败，已中止更新。",
        "err_readonly": "无法写入目标位置，请手动打开下载页面更新。",
        "up_to_date": "当前已是最新版本 ({version})",
        "check_failed": "检查更新失败：{err}",
        "notes_empty": "（此版本未提供更新说明）",
        "help_title": "更新说明",
        "size_mb": "{size:.1f} MB",
    },
    "en": {
        "title": "Update Available",
        "subtitle": "A newer macOS release is available. You can download and replace the app directly.",
        "update_now": "Update Now",
        "later": "Not Now",
        "skip_version": "Skip This Version",
        "cancel": "Cancel",
        "open_release": "Open Release Page",
        "downloading": "Downloading… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "Downloading… {done:.1f} MB",
        "verifying": "Verifying checksum (SHA-256)…",
        "extracting": "Extracting update from DMG…",
        "relaunching": "Replacing old app and relaunching…",
        "cancelled": "Download cancelled.",
        "err_generic": "Update failed: {err}",
        "err_sha": "SHA-256 verification failed. Update aborted.",
        "err_readonly": "Target folder is not writable. Open the release page to update manually.",
        "up_to_date": "You're up to date ({version})",
        "check_failed": "Update check failed: {err}",
        "notes_empty": "(No release notes provided.)",
        "help_title": "Update Help",
        "size_mb": "{size:.1f} MB",
    },
    "es": {
        "title": "Actualización disponible",
        "subtitle": "Hay una versión más reciente para macOS. Puedes descargarla y reemplazar la aplicación directamente.",
        "update_now": "Actualizar ahora",
        "later": "Más tarde",
        "skip_version": "Omitir esta versión",
        "cancel": "Cancelar",
        "open_release": "Abrir página de descarga",
        "downloading": "Descargando… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "Descargando… {done:.1f} MB",
        "verifying": "Verificando suma de comprobación (SHA-256)…",
        "extracting": "Extrayendo actualización desde DMG…",
        "relaunching": "Reemplazando la app anterior y reiniciando…",
        "cancelled": "Descarga cancelada.",
        "err_generic": "Error al actualizar: {err}",
        "err_sha": "La verificación SHA-256 falló. Actualización cancelada.",
        "err_readonly": "La carpeta de destino no tiene permisos de escritura. Abre la página de descarga para actualizar manualmente.",
        "up_to_date": "Ya tienes la última versión ({version})",
        "check_failed": "No se pudo comprobar actualizaciones: {err}",
        "notes_empty": "(No se proporcionaron notas de la versión.)",
        "help_title": "Ayuda de actualización",
        "size_mb": "{size:.1f} MB",
    },
    "ja": {
        "title": "アップデートがあります",
        "subtitle": "新しい macOS 版が利用可能です。このままダウンロードしてアプリを置き換えられます。",
        "update_now": "今すぐ更新",
        "later": "あとで",
        "skip_version": "このバージョンをスキップ",
        "cancel": "キャンセル",
        "open_release": "ダウンロードページを開く",
        "downloading": "ダウンロード中… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "ダウンロード中… {done:.1f} MB",
        "verifying": "チェックサムを検証中 (SHA-256)…",
        "extracting": "DMG からアップデートを展開中…",
        "relaunching": "旧アプリを置き換えて再起動中…",
        "cancelled": "ダウンロードをキャンセルしました。",
        "err_generic": "更新に失敗しました：{err}",
        "err_sha": "SHA-256 検証に失敗しました。更新を中止しました。",
        "err_readonly": "インストール先に書き込めません。ダウンロードページを開いて手動で更新してください。",
        "up_to_date": "最新バージョンです ({version})",
        "check_failed": "アップデートの確認に失敗しました：{err}",
        "notes_empty": "（リリースノートはありません）",
        "help_title": "アップデートについて",
        "size_mb": "{size:.1f} MB",
    },
    "ko": {
        "title": "업데이트 가능",
        "subtitle": "더 새로운 macOS 버전이 있습니다. 바로 다운로드하여 앱을 교체할 수 있습니다.",
        "update_now": "지금 업데이트",
        "later": "나중에",
        "skip_version": "이 버전 건너뛰기",
        "cancel": "취소",
        "open_release": "다운로드 페이지 열기",
        "downloading": "다운로드 중… {pct}% ({done:.1f} / {total:.1f} MB)",
        "downloading_unknown": "다운로드 중… {done:.1f} MB",
        "verifying": "체크섬 확인 중 (SHA-256)…",
        "extracting": "DMG에서 업데이트 압축 해제 중…",
        "relaunching": "기존 앱을 교체하고 다시 시작하는 중…",
        "cancelled": "다운로드가 취소되었습니다.",
        "err_generic": "업데이트 실패: {err}",
        "err_sha": "SHA-256 검증에 실패했습니다. 업데이트가 중단되었습니다.",
        "err_readonly": "대상 폴더에 쓸 수 없습니다. 다운로드 페이지를 열어 수동으로 업데이트하세요.",
        "up_to_date": "최신 버전입니다 ({version})",
        "check_failed": "업데이트 확인 실패: {err}",
        "notes_empty": "(릴리스 노트가 없습니다.)",
        "help_title": "업데이트 도움말",
        "size_mb": "{size:.1f} MB",
    },
}


def _updater_strings(locale_name: str | None = None) -> dict[str, str]:
    loc = locale_name if locale_name is not None else get_ui_locale_name()
    return _STRINGS[_locale_bucket(loc)]


def parse_version_tuple(version_str: str | None) -> tuple[int, int, int, int, int] | None:
    """Parse ``v4.0-test``, ``v3.8.37-mac.2``, or ``v3.8.37`` into a sortable 5-tuple, or ``None`` for dev builds."""
    raw = str(version_str or "").strip()
    if not raw or raw.lower().startswith("dev"):
        return None
    m = _VERSION_RE.match(raw)
    if not m:
        return None
    major = int(m.group("major"))
    minor = int(m.group("minor"))
    patch = int(m.group("patch") or 0)
    pre_tag = m.group("pre_tag")
    pre_num = m.group("pre_num")
    if pre_tag is not None:
        return (major, minor, patch, 0, int(pre_num) if pre_num is not None else 0)
    return (major, minor, patch, 1, 0)


def is_newer_version(latest: str | None, current: str | None) -> bool:
    """Return True when ``latest`` represents a strictly newer version than ``current``."""
    latest_t = parse_version_tuple(latest)
    current_t = parse_version_tuple(current)
    if latest_t is None or current_t is None:
        return False
    return latest_t > current_t


def select_macos_dmg_release(releases: list[dict], current_version: str) -> dict | None:
    """Pick the highest non-draft release newer than ``current_version`` carrying a macOS ``.dmg`` asset."""
    best_tuple = None
    best_info = None
    for rel in releases or []:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        ver_tuple = parse_version_tuple(tag)
        if ver_tuple is None or not is_newer_version(tag, current_version):
            continue
        assets = rel.get("assets") or []
        dmg_asset = None
        sha_asset = None
        for asset in assets:
            name = str(asset.get("name") or "")
            if name.endswith(".dmg") and dmg_asset is None:
                dmg_asset = asset
            elif name.endswith(".dmg.sha256") and sha_asset is None:
                sha_asset = asset
        if dmg_asset is None or not dmg_asset.get("browser_download_url"):
            continue
        if best_tuple is None or ver_tuple > best_tuple:
            best_tuple = ver_tuple
            best_info = {
                "version": tag,
                "name": str(rel.get("name") or tag),
                "body": str(rel.get("body") or ""),
                "html_url": str(rel.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"),
                "prerelease": bool(rel.get("prerelease")),
                "dmg_name": str(dmg_asset.get("name") or ""),
                "dmg_url": str(dmg_asset["browser_download_url"]),
                "dmg_size": int(dmg_asset.get("size") or 0),
                "sha256_url": str(sha_asset["browser_download_url"]) if sha_asset and sha_asset.get("browser_download_url") else None,
            }
    return best_info


_RELEASES_API_REPO_RE = re.compile(r"api\.github\.com/repos/([^/\s]+/[^/\s]+)/releases")
_RELEASE_TAG_URL_RE = re.compile(r"/releases/tag/([^/?#]+)")
_EXPANDED_ASSET_HREF_RE = re.compile(r'href="([^"]+/releases/download/[^"]+)"')


def _build_ssl_context() -> ssl.SSLContext:
    """Build an SSLContext preserving system/env CAs and additively loading certifi and macOS roots."""
    ctx = ssl.create_default_context()
    loaded: set[str] = set()
    env_cafile = str(os.environ.get("SSL_CERT_FILE") or "").strip()
    if env_cafile and os.path.isfile(env_cafile):
        loaded.add(os.path.realpath(env_cafile))

    candidates: list[str] = []
    try:
        import certifi
        cafile = certifi.where()
        if cafile:
            candidates.append(str(cafile))
    except Exception as error:
        logger.debug(f"Could not resolve certifi CA bundle: {error}")
    candidates.append("/etc/ssl/cert.pem")

    for cafile in candidates:
        if not os.path.isfile(cafile):
            continue
        real = os.path.realpath(cafile)
        if real in loaded:
            continue
        try:
            ctx.load_verify_locations(cafile=cafile)
            loaded.add(real)
        except Exception as error:
            logger.debug(f"Could not load CA bundle {cafile}: {error}")
    return ctx


def _extract_repo_from_releases_api(api_url: str) -> str:
    match = _RELEASES_API_REPO_RE.search(str(api_url or ""))
    return match.group(1) if match else GITHUB_REPO


def _fetch_latest_macos_release_from_web(
    repo: str,
    current_version: str,
    *,
    timeout: float = 15.0,
    ssl_context: ssl.SSLContext | None = None,
) -> dict | None:
    """Fallback to GitHub web release pages when the REST API is rate-limited (HTTP 403/429)."""
    ctx = ssl_context if ssl_context is not None else _build_ssl_context()
    latest_url = f"https://github.com/{repo}/releases/latest"
    head_req = urllib.request.Request(latest_url, method="HEAD", headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(head_req, timeout=timeout, context=ctx) as resp:
        final_url = str(resp.geturl() or "")
    tag_match = _RELEASE_TAG_URL_RE.search(final_url)
    if not tag_match:
        return None
    tag = urllib.parse.unquote(tag_match.group(1)).strip()
    if not tag or not is_newer_version(tag, current_version):
        return None

    assets_url = f"https://github.com/{repo}/releases/expanded_assets/{urllib.parse.quote(tag, safe='')}"
    assets_req = urllib.request.Request(assets_url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(assets_req, timeout=timeout, context=ctx) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    dmg_url = None
    dmg_name = ""
    sha256_url = None
    for href in _EXPANDED_ASSET_HREF_RE.findall(html):
        full_url = urllib.parse.urljoin("https://github.com", href)
        asset_name = os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(full_url).path))
        if asset_name.endswith(".dmg") and dmg_url is None:
            dmg_url = full_url
            dmg_name = asset_name
        elif asset_name.endswith(".dmg.sha256") and sha256_url is None:
            sha256_url = full_url

    if not dmg_url:
        return None
    return {
        "version": tag,
        "name": tag,
        "body": "",
        "html_url": f"https://github.com/{repo}/releases/tag/{urllib.parse.quote(tag, safe='')}",
        "prerelease": False,
        "dmg_name": dmg_name,
        "dmg_url": dmg_url,
        "dmg_size": 0,
        "sha256_url": sha256_url,
    }


def fetch_latest_macos_release(current_version: str, *, timeout: float = 15.0) -> dict | None:
    """Query GitHub Releases API and return the newest newer macOS DMG release, or ``None``."""
    ctx = _build_ssl_context()
    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": _USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (403, 429):
            repo = _extract_repo_from_releases_api(GITHUB_RELEASES_API)
            logger.info(f"GitHub API returned HTTP {error.code}; falling back to web release lookup for {repo}")
            return _fetch_latest_macos_release_from_web(repo, current_version, timeout=timeout, ssl_context=ctx)
        raise
    if not isinstance(data, list):
        return None
    return select_macos_dmg_release(data, current_version)


def _state_path(config_dir: str = "configs") -> str:
    return os.path.join(str(config_dir or "configs"), UPDATER_STATE_FILENAME)


def load_skipped_version(config_dir: str = "configs") -> str:
    path = _state_path(config_dir)
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return str(data.get("skipped_version") or "") if isinstance(data, dict) else ""
    except Exception:
        return ""


def save_skipped_version(version: str, config_dir: str = "configs") -> bool:
    path = _state_path(config_dir)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"skipped_version": str(version or "").strip()}, fh, indent=2)
        return True
    except Exception:
        return False


def parse_sha256_text(text: str | None) -> str | None:
    """Extract a 64-hex SHA-256 digest from standard ``sha256sum`` / ``shasum`` sidecar text."""
    if not text:
        return None
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    return m.group(1).lower() if m else None


def verify_file_sha256(file_path: Path, expected_sha256: str) -> bool:
    """Return True if ``file_path`` matches ``expected_sha256``."""
    expected = str(expected_sha256 or "").strip().lower()
    if len(expected) != 64:
        return False
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected


def download_file_with_progress(
    url: str,
    dst_path: Path,
    *,
    on_progress=None,
    cancel_event: threading.Event | None = None,
    timeout: float = 30.0,
) -> Path:
    """Stream ``url`` to ``dst_path`` reporting ``(downloaded_bytes, total_bytes)``."""
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    dst_path = Path(dst_path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
        total_raw = resp.headers.get("Content-Length")
        total = int(total_raw) if total_raw and total_raw.isdigit() else 0
        downloaded = 0
        with open(dst_path, "wb") as out:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("cancelled")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if callable(on_progress):
                    on_progress(downloaded, total)
    return dst_path


def get_current_app_bundle_path() -> Path | None:
    """Return the running ``.app`` bundle path on macOS, or ``/Applications/OK-WW.app`` if present."""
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
    fallback = Path("/Applications/OK-WW.app")
    return fallback if fallback.is_dir() else None


def _is_adhoc_signed(app_path: Path) -> bool:
    try:
        proc = subprocess.run(
            ["/usr/bin/codesign", "-dv", str(app_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        combined = f"{proc.stdout}\n{proc.stderr}"
        return "Signature=adhoc" in combined
    except Exception:
        return False


def _resign_with_local_identity_if_needed(app_path: Path) -> None:
    """If downloaded app is ad-hoc signed and our persistent cert exists locally, sign with it."""
    if not _is_adhoc_signed(app_path):
        return
    try:
        ident_proc = subprocess.run(
            ["/usr/bin/security", "find-identity", "-p", "codesigning"],
            capture_output=True,
            text=True,
            check=False,
        )
        if DEFAULT_SIGNING_IDENTITY not in ident_proc.stdout:
            return
        cert_proc = subprocess.run(
            ["/usr/bin/security", "find-certificate", "-c", DEFAULT_SIGNING_IDENTITY, "-Z"],
            capture_output=True,
            text=True,
            check=False,
        )
        m = re.search(r"SHA-1 hash:\s*([0-9A-Fa-f]{40})", cert_proc.stdout)
        cmd = ["/usr/bin/codesign", "--force", "--deep", "--sign", DEFAULT_SIGNING_IDENTITY]
        if m:
            sha1 = m.group(1).lower()
            req = f'=designated => identifier "com.ok-ww.macos" and certificate leaf = H"{sha1}"'
            cmd += ["--requirements", req]
        cmd.append(str(app_path))
        subprocess.run(cmd, capture_output=True, text=True, check=False)
    except Exception as error:
        logger.debug(f"Optional local re-sign skipped: {error}")


def extract_app_from_dmg(dmg_path: Path, stage_app_path: Path) -> Path:
    """Mount ``dmg_path`` read-only, copy ``OK-WW.app`` into ``stage_app_path``, and detach."""
    dmg_path = Path(dmg_path)
    stage_app_path = Path(stage_app_path)
    if stage_app_path.exists():
        shutil.rmtree(stage_app_path)
    stage_app_path.parent.mkdir(parents=True, exist_ok=True)
    mount_dir = Path(tempfile.mkdtemp(prefix="okww_upd_mnt_"))
    try:
        subprocess.run(
            ["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount_dir), str(dmg_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        src_app = mount_dir / "OK-WW.app"
        if not src_app.is_dir():
            candidates = list(mount_dir.glob("*.app"))
            if not candidates:
                raise FileNotFoundError("No .app bundle found inside downloaded DMG")
            src_app = candidates[0]
        subprocess.run(["/usr/bin/ditto", str(src_app), str(stage_app_path)], check=True)
        for attr in ("com.apple.quarantine", "com.apple.FinderInfo", "com.apple.ResourceFork"):
            subprocess.run(["/usr/bin/xattr", "-dr", attr, str(stage_app_path)], check=False, capture_output=True)
        _resign_with_local_identity_if_needed(stage_app_path)
        return stage_app_path
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", str(mount_dir), "-force"], check=False, capture_output=True)
        shutil.rmtree(mount_dir, ignore_errors=True)


def build_replace_relaunch_script(
    staged_app: Path,
    target_app: Path,
    current_pid: int,
    cleanup_dir: Path,
) -> str:
    """Return a shell script that waits for PID exit, swaps the app atomically, and relaunches."""
    s_staged = shlex.quote(str(staged_app))
    s_target = shlex.quote(str(target_app))
    s_backup = shlex.quote(str(target_app) + ".old")
    s_cleanup = shlex.quote(str(cleanup_dir))
    pid = int(current_pid)
    return (
        "#!/bin/sh\n"
        "set -u\n"
        f"PID={pid}\n"
        f"STAGED={s_staged}\n"
        f"TARGET={s_target}\n"
        f"BACKUP={s_backup}\n"
        f"CLEANUP={s_cleanup}\n"
        "i=0\n"
        "while kill -0 \"$PID\" 2>/dev/null && [ \"$i\" -lt 100 ]; do\n"
        "  sleep 0.2\n"
        "  i=$((i + 1))\n"
        "done\n"
        "rm -rf \"$BACKUP\"\n"
        "if [ -e \"$TARGET\" ]; then\n"
        "  mv \"$TARGET\" \"$BACKUP\" || exit 1\n"
        "fi\n"
        "if mv \"$STAGED\" \"$TARGET\"; then\n"
        "  rm -rf \"$BACKUP\"\n"
        "  /usr/bin/xattr -dr com.apple.quarantine \"$TARGET\" 2>/dev/null || true\n"
        "  /usr/bin/xattr -dr com.apple.FinderInfo \"$TARGET\" 2>/dev/null || true\n"
        "  /usr/bin/xattr -dr com.apple.ResourceFork \"$TARGET\" 2>/dev/null || true\n"
        "  rm -rf \"$CLEANUP\"\n"
        "  /usr/bin/open -n \"$TARGET\"\n"
        "else\n"
        "  if [ -e \"$BACKUP\" ]; then mv \"$BACKUP\" \"$TARGET\"; fi\n"
        "  rm -rf \"$CLEANUP\"\n"
        "  exit 1\n"
        "fi\n"
    )


def schedule_app_replace_and_relaunch(
    staged_app: Path,
    target_app: Path,
    cleanup_dir: Path,
    *,
    current_pid: int | None = None,
) -> Path:
    """Spawn a detached helper script that replaces ``target_app`` and relaunches it after exit."""
    pid = os.getpid() if current_pid is None else int(current_pid)
    script_path = Path(cleanup_dir) / "apply_update.sh"
    script_path.write_text(
        build_replace_relaunch_script(staged_app, target_app, pid, cleanup_dir),
        encoding="utf-8",
    )
    script_path.chmod(0o755)
    subprocess.Popen(
        ["/bin/sh", str(script_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return script_path


def _current_app_version() -> str:
    try:
        import config as app_config
        return str(getattr(app_config, "version", "") or "")
    except Exception:
        return ""


class MacOSUpdateDialog(QDialog):
    """Compact Liquid Glass update prompt supporting direct DMG download and replace."""

    _progress_signal = Signal(int, float, float)
    _status_signal = Signal(str)
    _error_signal = Signal(str, bool)
    _ready_signal = Signal(object, object, object)

    def __init__(
        self,
        release_info: dict,
        parent=None,
        *,
        current_version: str | None = None,
        config_dir: str = "configs",
        locale_name: str | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("macosUpdateDialog")
        self.release_info = dict(release_info)
        self._current_version = current_version if current_version is not None else (_current_app_version() or "?")
        self._config_dir = config_dir
        self._strings = _updater_strings(locale_name)
        self._downloading = False
        self._cancel_event = threading.Event()
        self._help_popover = None

        self.setWindowTitle(self._strings["title"])
        self.setMinimumWidth(420)
        self.setMaximumWidth(480)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

        self._progress_signal.connect(self._on_progress)
        self._status_signal.connect(self._on_status)
        self._error_signal.connect(self._on_error)
        self._ready_signal.connect(self._on_ready_to_swap)

        self._build_ui()

        from ok.ui.qt.kit.theme import theme as kit_theme
        self._kit_theme = kit_theme
        kit_theme.install(self)
        kit_theme.changed.connect(self._on_theme_changed)

    def _build_ui(self) -> None:
        s = self._strings
        rel = self.release_info
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(16)

        # Header row: title + '?' help button + theme-aware version badge
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(s["title"])
        title.setObjectName("permTitle")
        header.addWidget(title)

        from src.macos_support.qt_ui import _create_help_button
        self.help_button = _create_help_button(self, lambda: s["subtitle"])
        header.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)

        size_bytes = int(rel.get("dmg_size") or 0)
        size_part = f" · {s['size_mb'].format(size=size_bytes / (1024 * 1024))}" if size_bytes > 0 else ""
        self.version_badge = QLabel(f"{self._current_version} → {rel.get('version', '')}{size_part}")
        self.version_badge.setObjectName("updateVersionBadge")
        header.addWidget(self.version_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        # Release notes box inside subtle card
        self.notes_edit = QPlainTextEdit(self)
        self.notes_edit.setObjectName("updateNotes")
        self.notes_edit.setReadOnly(True)
        self.notes_edit.setFixedHeight(140)
        body = str(rel.get("body") or "").strip() or s["notes_empty"]
        self.notes_edit.setPlainText(body)
        layout.addWidget(self.notes_edit)

        # Progress bar & status label (hidden until update starts)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("updateProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("")
        self.status_label.setObjectName("permDesc")
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.skip_btn = QPushButton(s["skip_version"])
        self.skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_btn.clicked.connect(self._on_skip)

        self.open_page_btn = QPushButton(s["open_release"])
        self.open_page_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_page_btn.clicked.connect(self._open_release_page)
        self.open_page_btn.hide()

        self.later_btn = QPushButton(s["later"])
        self.later_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.later_btn.clicked.connect(self._on_later_or_cancel)

        self.update_btn = QPushButton(s["update_now"])
        self.update_btn.setObjectName("permPrimaryBtn")
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.setDefault(True)
        self.update_btn.clicked.connect(self.start_update)

        btn_row.addWidget(self.skip_btn)
        btn_row.addWidget(self.open_page_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.later_btn)
        btn_row.addWidget(self.update_btn)
        layout.addLayout(btn_row)

    def _apply_glass(self) -> None:
        if not shiboken6.isValid(self):
            return
        apply_macos_liquid_glass(
            self,
            backdrop='none',
            dark=self._kit_theme.is_dark(),
            unified_titlebar=False,
            corner_radius=16.0,
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_glass()

    def _on_theme_changed(self) -> None:
        if shiboken6.isValid(self) and self.isVisible():
            self._apply_glass()

    def _open_release_page(self) -> None:
        url = str(self.release_info.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
        try:
            subprocess.Popen(["/usr/bin/open", url])
        except Exception:
            pass

    def _on_skip(self) -> None:
        save_skipped_version(str(self.release_info.get("version") or ""), self._config_dir)
        self.reject()

    def _on_later_or_cancel(self) -> None:
        if self._downloading:
            self._cancel_event.set()
            return
        self.reject()

    def _on_progress(self, pct: int, done_mb: float, total_mb: float) -> None:
        self.progress_bar.show()
        self.status_label.show()
        if total_mb > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(max(0, min(100, pct)))
            self.status_label.setText(self._strings["downloading"].format(pct=pct, done=done_mb, total=total_mb))
        else:
            self.progress_bar.setRange(0, 0)
            self.status_label.setText(self._strings["downloading_unknown"].format(done=done_mb))

    def _on_status(self, text: str) -> None:
        self.progress_bar.show()
        self.progress_bar.setRange(0, 0)
        self.status_label.show()
        self.status_label.setText(text)

    def _on_error(self, message: str, show_open_page: bool) -> None:
        self._downloading = False
        self.progress_bar.hide()
        self.status_label.show()
        self.status_label.setText(message)
        self.skip_btn.setEnabled(True)
        self.update_btn.setEnabled(True)
        self.later_btn.setText(self._strings["later"])
        if show_open_page:
            self.open_page_btn.show()

    def _on_ready_to_swap(self, staged_app: Path, target_app: Path, work_dir: Path) -> None:
        self._on_status(self._strings["relaunching"])
        schedule_app_replace_and_relaunch(staged_app, target_app, work_dir)
        app = QApplication.instance()
        parent = self.parentWidget()
        if parent is not None and hasattr(parent, "tray_quit"):
            try:
                parent.tray_quit()
                return
            except Exception:
                pass
        if app is not None:
            app.quit()

    def start_update(self) -> None:
        if self._downloading:
            return
        target_app = get_current_app_bundle_path()
        if target_app is None or not os.access(target_app.parent, os.W_OK):
            self._on_error(self._strings["err_readonly"], True)
            return

        self._downloading = True
        self._cancel_event.clear()
        self.skip_btn.setEnabled(False)
        self.update_btn.setEnabled(False)
        self.open_page_btn.hide()
        self.later_btn.setText(self._strings["cancel"])
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.show()
        self.status_label.setText(self._strings["downloading_unknown"].format(done=0.0))

        threading.Thread(
            target=self._download_and_prepare,
            args=(target_app,),
            name="MacOSUpdater",
            daemon=True,
        ).start()

    def _download_and_prepare(self, target_app: Path) -> None:
        work_dir = Path(tempfile.mkdtemp(prefix="okww_update_"))
        try:
            dmg_url = str(self.release_info["dmg_url"])
            dmg_name = str(self.release_info.get("dmg_name") or "OK-WW-update.dmg")
            dmg_path = work_dir / dmg_name

            def _progress(done: int, total: int) -> None:
                pct = round(done * 100 / total) if total > 0 else 0
                self._progress_signal.emit(pct, done / (1024 * 1024), total / (1024 * 1024))

            download_file_with_progress(
                dmg_url,
                dmg_path,
                on_progress=_progress,
                cancel_event=self._cancel_event,
            )

            sha_url = self.release_info.get("sha256_url")
            if sha_url:
                self._status_signal.emit(self._strings["verifying"])
                sha_req = urllib.request.Request(sha_url, headers={"User-Agent": _USER_AGENT})
                with urllib.request.urlopen(sha_req, timeout=15.0, context=_build_ssl_context()) as resp:
                    expected = parse_sha256_text(resp.read().decode("utf-8", errors="ignore"))
                if expected and not verify_file_sha256(dmg_path, expected):
                    shutil.rmtree(work_dir, ignore_errors=True)
                    self._error_signal.emit(self._strings["err_sha"], True)
                    return

            if self._cancel_event.is_set():
                raise RuntimeError("cancelled")

            self._status_signal.emit(self._strings["extracting"])
            staged_app = work_dir / "OK-WW.app"
            extract_app_from_dmg(dmg_path, staged_app)
            self._ready_signal.emit(staged_app, target_app, work_dir)
        except Exception as error:
            shutil.rmtree(work_dir, ignore_errors=True)
            if str(error) == "cancelled" or self._cancel_event.is_set():
                self._error_signal.emit(self._strings["cancelled"], False)
            else:
                logger.warning(f"macOS update failed: {error}")
                self._error_signal.emit(self._strings["err_generic"].format(err=error), True)


class _MainThreadUpdateDispatcher(QObject):
    update_found = Signal(dict)
    up_to_date = Signal(str)
    check_failed = Signal(str)

    def __init__(self, main_window, config_dir: str):
        super().__init__(main_window)
        self.main_window = main_window
        self.config_dir = config_dir
        self.update_found.connect(self._on_found)
        self.up_to_date.connect(self._on_up_to_date)
        self.check_failed.connect(self._on_failed)

    def _on_found(self, info: dict) -> None:
        if shiboken6.isValid(self.main_window):
            show_macos_update_dialog(self.main_window, info, config_dir=self.config_dir)

    def _on_up_to_date(self, version: str) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        try:
            from ok.ui.qt.kit.feedback import show_toast
            show_toast(self.main_window, _updater_strings()["up_to_date"].format(version=version), tone="success")
        except Exception as error:
            logger.debug(f"Could not show up-to-date toast: {error}")

    def _on_failed(self, err: str) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        try:
            from ok.ui.qt.kit.feedback import show_toast
            show_toast(self.main_window, _updater_strings()["check_failed"].format(err=err), tone="warning")
        except Exception as error:
            logger.debug(f"Could not show update-check failure toast: {error}")


def _get_dispatcher(main_window, config_dir: str) -> _MainThreadUpdateDispatcher:
    disp = getattr(main_window, "_macos_update_dispatcher", None)
    if disp is None or not shiboken6.isValid(disp):
        disp = _MainThreadUpdateDispatcher(main_window, config_dir)
        main_window._macos_update_dispatcher = disp
    return disp


def show_macos_update_dialog(parent, release_info: dict, *, config_dir: str = "configs") -> MacOSUpdateDialog:
    existing = getattr(parent, "_macos_update_dialog", None) if parent is not None else None
    if existing is not None and shiboken6.isValid(existing):
        existing.close()
        existing.deleteLater()
    qt_parent = parent
    if parent is not None and callable(getattr(parent, "isVisible", None)):
        try:
            if not parent.isVisible():
                qt_parent = None
        except Exception:
            pass
    dialog = MacOSUpdateDialog(release_info, qt_parent, config_dir=config_dir)
    if parent is not None:
        parent._macos_update_dialog = dialog
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


def check_for_updates_on_launch(main_window, *, config_dir: str = "configs") -> bool:
    """Check GitHub Releases in the background on every launch and pop up dialog if newer."""
    if sys.platform != "darwin":
        return False
    if (
        os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        or os.environ.get("OK_DISABLE_UPDATE_CHECK") == "1"
    ):
        return False
    current_version = _current_app_version()
    if parse_version_tuple(current_version) is None:
        return False

    disp = _get_dispatcher(main_window, config_dir)

    def _worker():
        try:
            info = fetch_latest_macos_release(current_version)
            if info is None:
                return
            skipped = load_skipped_version(config_dir)
            if skipped and info.get("version") == skipped:
                logger.info(f"Skipping previously dismissed update {skipped}")
                return
            disp.update_found.emit(info)
        except Exception as error:
            logger.debug(f"Background update check skipped: {error}")

    threading.Thread(target=_worker, name="UpdateCheckOnLaunch", daemon=True).start()
    return True


def check_for_updates_manual(main_window, *, config_dir: str = "configs") -> None:
    """Check GitHub Releases immediately when requested from the macOS menu bar."""
    current_version = _current_app_version() or "dev"
    disp = _get_dispatcher(main_window, config_dir)

    def _worker():
        try:
            info = fetch_latest_macos_release(current_version)
            if info is not None:
                disp.update_found.emit(info)
            else:
                disp.up_to_date.emit(current_version)
        except Exception as error:
            logger.warning(f"Manual update check failed: {error}")
            disp.check_failed.emit(str(error))

    threading.Thread(target=_worker, name="UpdateCheckManual", daemon=True).start()
