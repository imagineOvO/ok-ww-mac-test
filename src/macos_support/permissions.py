"""macOS TCC permission helpers (Screen Recording, Accessibility, Notifications)."""

import json
import os
import subprocess
import sys
import threading

FIRST_LAUNCH_PERMISSIONS_FILENAME = '_macos_permissions_prompted.json'

_OPENED_PANES = set()

_PRIVACY_URLS = {
    'ScreenCapture': 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture',
    'Accessibility': 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility',
    'Notifications': 'x-apple.systempreferences:com.apple.Notifications-Settings.extension',
}


def is_macos_app_bundle() -> bool:
    """Return True when running inside a real macOS ``.app`` bundle with a bundle ID."""
    if sys.platform != 'darwin':
        return False
    try:
        import Foundation
        bundle = Foundation.NSBundle.mainBundle()
        if bundle is None:
            return False
        bundle_id = bundle.bundleIdentifier()
        bundle_path = str(bundle.bundlePath() or '')
        return bool(bundle_id) and bundle_path.endswith('.app')
    except Exception:
        return False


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


def open_privacy_settings(pane: str, force: bool = False) -> bool:
    """Open macOS System Settings pane for ``pane`` (deduped per session unless ``force=True``)."""
    if sys.platform != 'darwin':
        return False
    if not force and pane in _OPENED_PANES:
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


def get_notification_permission_status(timeout: float = 1.5) -> str:
    """Return ``'authorized'``, ``'denied'``, ``'not_determined'``, or ``'unavailable'``."""
    if sys.platform != 'darwin' or not is_macos_app_bundle():
        return 'unavailable'
    try:
        import UserNotifications
        center = UserNotifications.UNUserNotificationCenter.currentNotificationCenter()
        if center is None:
            return 'unavailable'
        done = threading.Event()
        holder: dict[str, str] = {}

        def _handler(settings):
            try:
                raw_status = int(settings.authorizationStatus()) if settings is not None else -1
                if raw_status in (2, 3):  # Authorized or Provisional
                    holder['status'] = 'authorized'
                elif raw_status == 1:  # Denied
                    holder['status'] = 'denied'
                elif raw_status == 0:  # NotDetermined
                    holder['status'] = 'not_determined'
                else:
                    holder['status'] = 'unavailable'
            except Exception:
                holder['status'] = 'unavailable'
            finally:
                done.set()

        center.getNotificationSettingsWithCompletionHandler_(_handler)
        if not done.wait(timeout=max(0.1, float(timeout))):
            return 'unavailable'
        return holder.get('status', 'unavailable')
    except Exception:
        return 'unavailable'


def request_notification_permission(on_complete=None, wait: bool = False, timeout: float = 15.0) -> bool:
    """Request macOS Notification Center authorization (Alert, Sound, Badge)."""
    if sys.platform != 'darwin' or not is_macos_app_bundle():
        if callable(on_complete):
            try:
                on_complete(False)
            except Exception:
                pass
        return False
    try:
        import UserNotifications
        center = UserNotifications.UNUserNotificationCenter.currentNotificationCenter()
        if center is None:
            if callable(on_complete):
                on_complete(False)
            return False
        opt_badge = int(getattr(UserNotifications, 'UNAuthorizationOptionBadge', 1 << 0))
        opt_sound = int(getattr(UserNotifications, 'UNAuthorizationOptionSound', 1 << 1))
        opt_alert = int(getattr(UserNotifications, 'UNAuthorizationOptionAlert', 1 << 2))
        options = opt_alert | opt_sound | opt_badge

        done = threading.Event()
        holder = {'granted': False}

        def _handler(granted, _error):
            ok = bool(granted)
            holder['granted'] = ok
            done.set()
            if callable(on_complete):
                try:
                    on_complete(ok)
                except Exception:
                    pass

        center.requestAuthorizationWithOptions_completionHandler_(options, _handler)
        if wait:
            done.wait(timeout=max(0.1, float(timeout)))
            return bool(holder['granted'])
        return True
    except Exception:
        if callable(on_complete):
            try:
                on_complete(False)
            except Exception:
                pass
        return False


def get_macos_permissions_status() -> dict:
    """Return a snapshot of Screen Recording, Accessibility, and Notification permissions."""
    screen = has_screen_recording_permission()
    accessibility = has_accessibility_permission(prompt=False)
    notifications = get_notification_permission_status()
    all_granted = bool(screen and accessibility and notifications in ('authorized', 'unavailable'))
    return {
        'screen_recording': screen,
        'accessibility': accessibility,
        'notifications': notifications,
        'all_granted': all_granted,
    }


def request_all_macos_permissions(on_notification_complete=None, open_settings_for_missing: bool = False) -> dict:
    """Request Notifications, Screen Recording, and Accessibility permissions if missing."""
    if sys.platform != 'darwin':
        return {
            'screen_recording': True,
            'accessibility': True,
            'notifications': 'unavailable',
            'all_granted': True,
        }

    notif_status = get_notification_permission_status()
    if notif_status == 'not_determined':
        request_notification_permission(on_complete=on_notification_complete, wait=False)

    if not has_screen_recording_permission():
        request_screen_recording_permission()

    if not has_accessibility_permission(prompt=False):
        has_accessibility_permission(prompt=True)

    status = get_macos_permissions_status()
    if open_settings_for_missing:
        if not status['screen_recording']:
            open_privacy_settings('ScreenCapture')
        elif not status['accessibility']:
            open_privacy_settings('Accessibility')
        elif status['notifications'] == 'denied':
            open_privacy_settings('Notifications')
    return status


def _first_launch_marker_path(config_dir: str = 'configs') -> str:
    return os.path.join(str(config_dir or 'configs'), FIRST_LAUNCH_PERMISSIONS_FILENAME)


def has_completed_first_launch_permissions_check(config_dir: str = 'configs') -> bool:
    """Return True if the first-launch macOS permissions onboarding has already run."""
    path = _first_launch_marker_path(config_dir)
    if not os.path.isfile(path):
        return False
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return bool(isinstance(data, dict) and data.get('prompted'))
    except Exception:
        return False


def mark_first_launch_permissions_checked(config_dir: str = 'configs') -> bool:
    """Persist that the first-launch macOS permissions check has been completed."""
    path = _first_launch_marker_path(config_dir)
    try:
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump({'prompted': True, 'version': 1}, fh, indent=2)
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
    target_app = 'OK-WW' if is_macos_app_bundle() else 'your terminal/IDE or Python'
    return (
        f"macOS {joined} permission is required. "
        f"Enable it for {target_app} in System Settings -> Privacy & Security, "
        "then restart OK-WW."
    )
