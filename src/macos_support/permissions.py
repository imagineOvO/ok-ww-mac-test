"""macOS TCC permission helpers (Screen Recording & Accessibility)."""

import subprocess
import sys
import threading

_OPENED_PANES = set()

_PRIVACY_URLS = {
    'ScreenCapture': 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture',
    'Accessibility': 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility',
}


def has_screen_recording_permission() -> bool:
    if sys.platform != 'darwin':
        return True
    try:
        import Quartz
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        return False


def _probe_sck_shareable_content(timeout: float = 1.0) -> None:
    """Trigger ScreenCaptureKit enumeration so macOS registers the host app in TCC."""
    try:
        import ScreenCaptureKit
        done = threading.Event()
        ScreenCaptureKit.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, False, lambda _content, _error: done.set()
        )
        done.wait(timeout=timeout)
    except Exception:
        pass


def request_screen_recording_permission() -> bool:
    if sys.platform != 'darwin':
        return True
    granted = False
    try:
        import Quartz
        granted = bool(Quartz.CGRequestScreenCaptureAccess())
    except Exception:
        granted = False
    if not granted:
        _probe_sck_shareable_content(timeout=1.0)
        granted = has_screen_recording_permission()
    return granted


def open_privacy_settings(pane: str) -> bool:
    """Open macOS Privacy & Security pane once per session so the user can toggle access."""
    if sys.platform != 'darwin' or pane in _OPENED_PANES:
        return False
    url = _PRIVACY_URLS.get(pane)
    if not url:
        return False
    _OPENED_PANES.add(pane)
    try:
        subprocess.Popen(['/usr/bin/open', url])
        return True
    except Exception:
        return False


def has_accessibility_permission(prompt: bool = False) -> bool:
    if sys.platform != 'darwin':
        return True
    try:
        import ApplicationServices
        options = {ApplicationServices.kAXTrustedCheckOptionPrompt: bool(prompt)}
        return bool(ApplicationServices.AXIsProcessTrustedWithOptions(options))
    except Exception:
        return False


def check_macos_permissions(prompt: bool = True, require_accessibility: bool = True):
    """Return None when required macOS permissions are granted, else an actionable error string."""
    if sys.platform != 'darwin':
        return None

    missing = []
    if not has_screen_recording_permission():
        if prompt:
            request_screen_recording_permission()
        if not has_screen_recording_permission():
            missing.append('Screen & System Audio Recording')
            if prompt:
                open_privacy_settings('ScreenCapture')

    if require_accessibility and not has_accessibility_permission(prompt=prompt):
        missing.append('Accessibility')
        if prompt and 'Screen & System Audio Recording' not in missing:
            open_privacy_settings('Accessibility')

    if not missing:
        return None

    joined = ' and '.join(missing)
    return (
        f"macOS {joined} permission is required. "
        "Enable it for your terminal/IDE or Python in System Settings -> Privacy & Security, "
        "then restart OK-WW."
    )
