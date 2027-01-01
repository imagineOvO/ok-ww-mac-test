"""macOS window discovery, geometry, focus, and resize backend for ok-script."""

import contextlib
import os
import re
import threading
import time

import AppKit
import ApplicationServices
import psutil
import Quartz

from ok.core.events import communicate
from ok.core.notifications import alert_info
from ok.device.capture_methods.base import BaseWindowsCaptureMethod
from ok.util.GlobalConfig import basic_options
from ok.util.logger import Logger
from src.macos_support.aspect_ratio import (
    ASPECT_RATIO_16_10,
    ASPECT_RATIO_16_9,
    candidate_height_ratios,
    get_configured_aspect_ratio,
    is_16_10_ratio,
    is_16_9_ratio,
)

logger = Logger.get_logger(__name__)

WINDOWS_BUILD_NUMBER = -1
user32 = None

ENFORCE_SETTLE_TIME = 1
ENFORCE_MIN_INTERVAL = 2
ENFORCE_MAX_INTERVAL = 60
ENFORCE_STABLE_TIME = 30

_TITLE_BAR_MIN_PT = 16
_TITLE_BAR_MAX_PT = 44


def windows_graphics_available():
    return False


def _match_text(value, pattern):
    if pattern is None:
        return True
    if not value:
        return False
    if isinstance(pattern, re.Pattern):
        return bool(pattern.search(value))
    if isinstance(pattern, (list, tuple, set)):
        return any(_match_text(value, item) for item in pattern)
    return str(pattern).casefold() in value.casefold()


def _pid_app_info(pid):
    exe_path = ""
    exe_name = ""
    bundle_id = ""
    try:
        proc = psutil.Process(int(pid))
        exe_path = proc.exe() or ""
        exe_name = proc.name() or (os.path.basename(exe_path) if exe_path else "")
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError):
        pass

    try:
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if app is not None:
            raw_bundle_id = app.bundleIdentifier()
            if raw_bundle_id:
                bundle_id = str(raw_bundle_id)
            bundle_url = app.bundleURL()
            exec_url = app.executableURL()
            if not exe_path:
                if exec_url is not None and exec_url.path():
                    exe_path = str(exec_url.path())
                    exe_name = exe_name or os.path.basename(exe_path)
                elif bundle_url is not None and bundle_url.path():
                    exe_path = str(bundle_url.path())
            elif not exe_name:
                exe_name = os.path.basename(exe_path)
            if not exe_name and app.localizedName():
                exe_name = str(app.localizedName())
    except Exception:
        pass
    return exe_name, exe_path, bundle_id


def _pid_exe_info(pid):
    exe_name, exe_path, _ = _pid_app_info(pid)
    return exe_name, exe_path


_WW_BUNDLE_PREFIXES = (
    "com.kurogame.wutheringwaves",
    "com.kurogame.mingchao",
)

_WW_TARGET_ALIASES = {
    "client-mac-shipping",
    "wutheringwaves",
    "wuthering waves",
    "鳴潮",
    "鸣潮",
    "명조:워더링 웨이브",
    "com.kurogame.wutheringwaves",
    "com.kurogame.wutheringwaves.global",
    "com.kurogame.mingchao",
}


def _match_exe_names(exe_names, exe_name, exe_path, owner_name, bundle_id=""):
    if not exe_names:
        return True
    if isinstance(exe_names, str):
        exe_names = [exe_names]
    candidates = [
        exe_name,
        os.path.basename(exe_path) if exe_path else "",
        owner_name,
        bundle_id,
    ]
    # Also match enclosing .app bundle name (e.g. WutheringWaves.app -> WutheringWaves)
    if exe_path and ".app" in exe_path:
        bundle_part = exe_path.split(".app", 1)[0]
        candidates.append(os.path.basename(bundle_part))
        candidates.append(os.path.basename(bundle_part) + ".app")

    lowered_candidates = [c.casefold() for c in candidates if c]
    lowered_bundle_id = (bundle_id or "").casefold()
    is_ww_bundle = any(lowered_bundle_id.startswith(prefix) for prefix in _WW_BUNDLE_PREFIXES)

    for target in exe_names:
        if not target:
            continue
        t = str(target).casefold()
        if is_ww_bundle and t in _WW_TARGET_ALIASES:
            return True
        for cand in lowered_candidates:
            if cand == t or cand.startswith(t) or t in cand:
                return True
    return False


def _display_scale_for_rect(win_x, win_y, win_w, win_h):
    cx = win_x + win_w * 0.5
    cy = win_y + win_h * 0.5
    try:
        screens = AppKit.NSScreen.screens()
        if screens:
            primary_height = float(screens[0].frame().size.height)
            # CG coordinates have origin at top-left of primary display; NSScreen has bottom-left.
            ns_y = primary_height - cy
            for screen in screens:
                frame = screen.frame()
                if (frame.origin.x <= cx <= frame.origin.x + frame.size.width
                        and frame.origin.y <= ns_y <= frame.origin.y + frame.size.height):
                    return float(screen.backingScaleFactor())
            return float(screens[0].backingScaleFactor())
    except Exception:
        pass
    try:
        display_id = Quartz.CGMainDisplayID()
        bounds = Quartz.CGDisplayBounds(display_id)
        if bounds.size.width > 0:
            return float(Quartz.CGDisplayPixelsWide(display_id)) / float(bounds.size.width)
    except Exception:
        pass
    return 1.0


def _ax_window_is_fullscreen(pid, target_title=None):
    if not pid or int(pid) <= 0:
        return None
    ax_win = _select_ax_window(int(pid), target_title)
    if ax_win is None:
        return None
    try:
        attr = getattr(ApplicationServices, 'kAXFullScreenAttribute', 'AXFullScreen')
        err, val = ApplicationServices.AXUIElementCopyAttributeValue(ax_win, attr, None)
        if err == 0 and val is not None:
            return bool(val)
    except Exception:
        pass
    return None


def _is_fullscreen_for_screens(win_x, win_y, win_w, win_h, screens, ax_fullscreen=None):
    win_y_f = float(win_y or 0.0)
    win_w_f = float(win_w or 0.0)
    win_h_f = float(win_h or 0.0)
    if win_w_f <= 0 or win_h_f <= 0:
        return False
    if ax_fullscreen is True:
        return True
    for s_w, s_h, safe_top in screens:
        s_w_f = float(s_w or 0.0)
        s_h_f = float(s_h or 0.0)
        safe_top_f = float(safe_top or 0.0)
        if s_w_f <= 0 or s_h_f <= 0:
            continue
        if abs(win_w_f - s_w_f) <= 2.0 and abs(win_h_f - s_h_f) <= 2.0:
            if ax_fullscreen is False and win_y_f > 2.0:
                continue
            return True
        if ax_fullscreen is False and win_y_f > 2.0:
            continue
        if abs(win_w_f - s_w_f) <= 2.0 and safe_top_f > 0.0 and abs(win_h_f - (s_h_f - safe_top_f)) <= 4.0:
            return True
        if (abs(win_w_f - s_w_f) <= 2.0
                and 18.0 <= (s_h_f - win_h_f) <= 44.0
                and (s_w_f / s_h_f) < 1.56
                and 1.57 <= (win_w_f / win_h_f) <= 1.63):
            return True
    return False


def _is_fullscreen_rect(win_x, win_y, win_w, win_h, ax_fullscreen=None):
    win_w_f = float(win_w or 0.0)
    win_h_f = float(win_h or 0.0)
    if win_w_f <= 0 or win_h_f <= 0:
        return False
    try:
        screens = AppKit.NSScreen.screens()
        if screens:
            screen_specs = []
            for screen in screens:
                frame = screen.frame()
                safe_top = 0.0
                if hasattr(screen, 'safeAreaInsets'):
                    try:
                        safe_top = float(screen.safeAreaInsets().top)
                    except Exception:
                        safe_top = 0.0
                screen_specs.append((float(frame.size.width), float(frame.size.height), safe_top))
            return _is_fullscreen_for_screens(
                win_x, win_y, win_w_f, win_h_f, screen_specs, ax_fullscreen=ax_fullscreen
            )
    except Exception:
        pass
    try:
        rect = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        return _is_fullscreen_for_screens(
            win_x, win_y, win_w_f, win_h_f, [(float(rect.size.width), float(rect.size.height), 0.0)],
            ax_fullscreen=ax_fullscreen,
        )
    except Exception:
        return False


def compute_client_geometry(win_x, win_y, win_w, win_h, detected_title_bar_pt=None, aspect_ratio=None,
                            ax_fullscreen=None):
    """Return ``(client_x, client_y, client_w, client_h, title_bar_pt)`` in logical points.

    In macOS windowed mode (e.g. 1280x832 for a 1280x800 16:10 client area, or
    1280x748 for a 1280x720 16:9 client area), ``kCGWindowBounds`` includes the
    top title bar. Strip it so the client rectangle matches the playable viewport.
    """
    win_w_i = int(round(win_w))
    win_h_i = int(round(win_h))
    title_bar_pt = 0
    is_fs = (_is_fullscreen_rect(win_x, win_y, win_w, win_h)
             if ax_fullscreen is None
             else _is_fullscreen_rect(win_x, win_y, win_w, win_h, ax_fullscreen=ax_fullscreen))
    if is_fs:
        title_bar_pt = 0
    elif detected_title_bar_pt is not None and 0 <= float(detected_title_bar_pt) <= 56:
        title_bar_pt = int(round(float(detected_title_bar_pt)))
    elif win_w_i >= 640 and win_h_i > 0:
        is_exact_borderless = any(abs(win_h_i - round(win_w_i * r)) <= 2 for r in (10.0 / 16.0, 9.0 / 16.0))
        if not is_exact_borderless:
            for height_ratio in candidate_height_ratios(aspect_ratio):
                expected_h = round(win_w_i * height_ratio)
                diff = win_h_i - expected_h
                if _TITLE_BAR_MIN_PT <= diff <= _TITLE_BAR_MAX_PT:
                    title_bar_pt = diff
                    break
    client_x = int(round(win_x))
    client_y = int(round(win_y + title_bar_pt))
    client_w = win_w_i
    client_h = max(0, win_h_i - title_bar_pt)
    return client_x, client_y, client_w, client_h, title_bar_pt


def _list_windows(on_screen_only=True):
    flags = Quartz.kCGWindowListExcludeDesktopElements
    if on_screen_only:
        flags |= Quartz.kCGWindowListOptionOnScreenOnly
    else:
        flags |= Quartz.kCGWindowListOptionAll
    info = Quartz.CGWindowListCopyWindowInfo(flags, Quartz.kCGNullWindowID)
    return list(info or [])


def _find_window_dict(hwnd, on_screen_only=False):
    if not hwnd:
        return None
    for entry in _list_windows(on_screen_only=on_screen_only):
        if int(entry.get(Quartz.kCGWindowNumber, 0) or 0) == int(hwnd):
            return entry
    return None


def _window_entry_meta(entry):
    hwnd = int(entry.get(Quartz.kCGWindowNumber, 0) or 0)
    pid = int(entry.get(Quartz.kCGWindowOwnerPID, 0) or 0)
    owner = str(entry.get(Quartz.kCGWindowOwnerName) or "")
    name = str(entry.get(Quartz.kCGWindowName) or "")
    title = name or owner
    bounds = entry.get(Quartz.kCGWindowBounds) or {}
    win_x = float(bounds.get("X", 0.0))
    win_y = float(bounds.get("Y", 0.0))
    win_w = float(bounds.get("Width", 0.0))
    win_h = float(bounds.get("Height", 0.0))
    return hwnd, pid, owner, title, win_x, win_y, win_w, win_h


def is_window_minimized(hwnd):
    if not hwnd:
        return False
    on_screen = _find_window_dict(hwnd, on_screen_only=True)
    if on_screen is not None:
        return False
    return _find_window_dict(hwnd, on_screen_only=False) is not None


def get_exe_by_hwnd(hwnd):
    entry = _find_window_dict(hwnd, on_screen_only=False)
    if entry is None:
        return "", "", ""
    _, pid, owner, title, *_ = _window_entry_meta(entry)
    exe_name, exe_path = _pid_exe_info(pid)
    return title, exe_name or owner, exe_path


def get_window_bounds(hwnd, detected_title_bar_pt=None, aspect_ratio=None, ax_fullscreen=None):
    entry = _find_window_dict(hwnd, on_screen_only=False)
    if entry is None:
        return 0, 0, 0, 0, 0, 0, 1.0
    _, _, _, _, win_x, win_y, win_w, win_h = _window_entry_meta(entry)
    client_x, client_y, client_w, client_h, _ = compute_client_geometry(
        win_x, win_y, win_w, win_h,
        detected_title_bar_pt=detected_title_bar_pt,
        aspect_ratio=aspect_ratio,
        ax_fullscreen=ax_fullscreen,
    )
    scaling = _display_scale_for_rect(win_x, win_y, win_w, win_h)
    return client_x, client_y, int(round(win_w)), int(round(win_h)), client_w, client_h, scaling


def _frontmost_layer0_window():
    for win in _list_windows(on_screen_only=True):
        if int(win.get(Quartz.kCGWindowLayer, -1)) == 0:
            bounds = win.get(Quartz.kCGWindowBounds) or {}
            if float(bounds.get("Width", 0)) >= 200 and float(bounds.get("Height", 0)) >= 200:
                return (
                    int(win.get(Quartz.kCGWindowNumber, 0) or 0),
                    int(win.get(Quartz.kCGWindowOwnerPID, 0) or 0),
                )
    return 0, 0


def is_foreground_window(hwnd):
    if not hwnd:
        return False
    entry = _find_window_dict(hwnd, on_screen_only=False)
    if entry is None:
        return False
    pid = int(entry.get(Quartz.kCGWindowOwnerPID, 0) or 0)
    if pid <= 0:
        return False
    top_hwnd, top_pid = _frontmost_layer0_window()
    if top_hwnd:
        if not (top_hwnd == int(hwnd) or top_pid == pid):
            return False
        try:
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
            if app is not None:
                return bool(app.isActive())
        except Exception:
            pass
        return True
    try:
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if app is not None:
            return bool(app.isActive())
    except Exception:
        pass
    try:
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None and int(front.processIdentifier()) == pid:
            return True
    except Exception:
        pass
    return False


def sort_hwnds_top_to_bottom(hwnds):
    order = {
        int(entry.get(Quartz.kCGWindowNumber, 0) or 0): idx
        for idx, entry in enumerate(_list_windows(on_screen_only=True))
    }
    return sorted(hwnds, key=lambda item: order.get(item[0] if isinstance(item, tuple) else item, 10**9))


def expand_clickable_hwnds(hwnds, main_hwnd=0, top_hwnd_class=None):
    return list(hwnds)


def find_overlay_hwnds(main, top_hwnd_class):
    return [main]


def show_title_bar(hwnd):
    return False


def hide_title_bar(hwnd):
    return None


def set_window_style(hwnd, style, ex_style):
    return False


def _ax_windows_for_pid(pid):
    try:
        app_ref = ApplicationServices.AXUIElementCreateApplication(int(pid))
        err, windows = ApplicationServices.AXUIElementCopyAttributeValue(
            app_ref, ApplicationServices.kAXWindowsAttribute, None
        )
        if err == 0 and windows:
            return list(windows)
    except Exception:
        pass
    return []


def _select_ax_window(pid, target_title=None):
    windows = _ax_windows_for_pid(pid)
    if not windows:
        return None
    if target_title:
        for ax_win in windows:
            try:
                err, val = ApplicationServices.AXUIElementCopyAttributeValue(
                    ax_win, ApplicationServices.kAXTitleAttribute, None
                )
                if err == 0 and val and target_title in str(val):
                    return ax_win
            except Exception:
                pass
    return windows[0]


def _bring_pid_to_front(pid, target_title=None):
    if pid <= 0:
        return False
    activated = False
    bundle_target = None
    bundle_id = None
    try:
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if app is not None:
            ns_app = getattr(AppKit, 'NSApp', None)
            if ns_app is not None and hasattr(ns_app, 'yieldActivationToApplication_'):
                try:
                    ns_app.yieldActivationToApplication_(app)
                except Exception:
                    pass
            all_windows = getattr(AppKit, 'NSApplicationActivateAllWindows', 1)
            ignore_other = getattr(AppKit, 'NSApplicationActivateIgnoringOtherApps', 2)
            activated = bool(app.activateWithOptions_(all_windows | ignore_other))
            bundle_url = app.bundleURL()
            if bundle_url is not None and bundle_url.path():
                bundle_target = str(bundle_url.path())
            raw_bundle_id = app.bundleIdentifier()
            if raw_bundle_id:
                bundle_id = str(raw_bundle_id)
                bundle_target = bundle_target or bundle_id
    except Exception as error:
        logger.debug(f'NSRunningApplication activate failed: {error}')

    ax_win = _select_ax_window(pid, target_title)
    if ax_win is not None:
        try:
            ApplicationServices.AXUIElementSetAttributeValue(
                ax_win, ApplicationServices.kAXMinimizedAttribute, False
            )
        except Exception:
            pass
        try:
            ApplicationServices.AXUIElementSetAttributeValue(
                ax_win, ApplicationServices.kAXMainAttribute, True
            )
        except Exception:
            pass
        try:
            ApplicationServices.AXUIElementSetAttributeValue(
                ax_win, ApplicationServices.kAXFocusedAttribute, True
            )
        except Exception:
            pass
        try:
            ApplicationServices.AXUIElementPerformAction(
                ax_win, ApplicationServices.kAXRaiseAction
            )
            activated = True
        except Exception:
            pass

    _, top_pid = _frontmost_layer0_window()
    if top_pid != int(pid) and isinstance(bundle_target, str) and bundle_target:
        try:
            import subprocess
            subprocess.run(['/usr/bin/open', '-a', bundle_target], check=False, timeout=2)
        except Exception as error:
            logger.debug(f'open -a fallback failed: {error}')
        _, top_pid = _frontmost_layer0_window()

    if top_pid != int(pid) and isinstance(bundle_id, str) and bundle_id:
        try:
            import subprocess
            subprocess.run(
                ['/usr/bin/osascript', '-e', f'tell application id "{bundle_id}" to activate'],
                check=False,
                timeout=2,
            )
        except Exception as error:
            logger.debug(f'osascript activate fallback failed: {error}')
    return activated


def resize_window(hwnd, width, height):
    entry = _find_window_dict(hwnd, on_screen_only=False)
    if entry is None:
        return False
    _, pid, _, title, win_x, win_y, _, _ = _window_entry_meta(entry)
    ax_win = _select_ax_window(pid, title)
    if ax_win is None:
        return False
    try:
        size = Quartz.CGSizeMake(float(width), float(height))
        ax_size = ApplicationServices.AXValueCreate(
            ApplicationServices.kAXValueCGSizeType, size
        )
        err = ApplicationServices.AXUIElementSetAttributeValue(
            ax_win, ApplicationServices.kAXSizeAttribute, ax_size
        )
        if err != 0:
            logger.warning(f'AXUIElementSetAttributeValue kAXSizeAttribute failed: {err}')
            return False

        # Ensure window remains inside visible display bounds after resize.
        bounds = get_monitors_bounds()
        if bounds:
            left, top, right, bottom = bounds[0]
            new_x = max(left, min(win_x, right - width))
            new_y = max(top, min(win_y, bottom - height))
            if abs(new_x - win_x) > 1 or abs(new_y - win_y) > 1:
                pos = Quartz.CGPointMake(float(new_x), float(new_y))
                ax_pos = ApplicationServices.AXValueCreate(
                    ApplicationServices.kAXValueCGPointType, pos
                )
                ApplicationServices.AXUIElementSetAttributeValue(
                    ax_win, ApplicationServices.kAXPositionAttribute, ax_pos
                )
        return True
    except Exception as error:
        logger.warning(f'resize_window failed on macOS: {error}')
        return False


def enum_child_windows(biggest, frame_aspect_ratio, frame_width, frame_height):
    return None


def find_all_visible_windows():
    results = []
    seen = set()
    for entry in _list_windows(on_screen_only=True):
        if int(entry.get(Quartz.kCGWindowLayer, -1)) != 0:
            continue
        hwnd, pid, owner, title, _, _, win_w, win_h = _window_entry_meta(entry)
        if not hwnd or hwnd in seen or win_w < 200 or win_h < 200:
            continue
        seen.add(hwnd)
        exe_name, exe_path = _pid_exe_info(pid)
        results.append((hwnd, title, exe_name or owner, exe_path))
    return results


def find_hwnd(title, exe_names, frame_width, frame_height, player_id=-1, class_name=None,
              selected_hwnd=0, top_hwnd_class=None, last_hwnd=0, aspect_ratio=None):
    candidates = []
    for on_screen_only in (True, False):
        for entry in _list_windows(on_screen_only=on_screen_only):
            if int(entry.get(Quartz.kCGWindowLayer, -1)) != 0:
                continue
            hwnd, pid, owner, win_title, win_x, win_y, win_w, win_h = _window_entry_meta(entry)
            if not hwnd or win_w < 200 or win_h < 200:
                continue
            exe_name, exe_path, bundle_id = _pid_app_info(pid)
            if exe_names and not _match_exe_names(exe_names, exe_name, exe_path, owner, bundle_id):
                continue
            if title and not _match_text(win_title, title) and not _match_text(owner, title):
                continue
            ax_fs = _ax_window_is_fullscreen(pid, win_title)
            client_x, client_y, client_w, client_h, _ = compute_client_geometry(
                win_x, win_y, win_w, win_h, aspect_ratio=aspect_ratio, ax_fullscreen=ax_fs
            )
            area = client_w * client_h
            candidates.append(
                (hwnd, win_title, exe_path, 0, 0, client_w, client_h, area, on_screen_only, win_x, win_y)
            )
        if candidates:
            break

    if not candidates:
        return None, 0, None, 0, 0, 0, 0, []

    chosen = None
    for cand in candidates:
        if selected_hwnd and cand[0] == selected_hwnd:
            chosen = cand
            break
    if chosen is None and last_hwnd:
        for cand in candidates:
            if cand[0] == last_hwnd:
                chosen = cand
                break
    if chosen is None:
        chosen = max(candidates, key=lambda c: c[7])

    hwnd_infos = [
        (c[0], c[1], c[5], c[6], int(round(c[9])), int(round(c[10])))
        for c in candidates
    ]
    return chosen[1], chosen[0], chosen[2], 0, 0, chosen[5], chosen[6], hwnd_infos


def get_monitors_bounds():
    try:
        err, display_ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
        if err == 0 and display_ids:
            bounds_list = []
            for did in display_ids[:count]:
                rect = Quartz.CGDisplayBounds(did)
                left = int(round(rect.origin.x))
                top = int(round(rect.origin.y))
                right = int(round(rect.origin.x + rect.size.width))
                bottom = int(round(rect.origin.y + rect.size.height))
                bounds_list.append((left, top, right, bottom))
            if bounds_list:
                return bounds_list
    except Exception:
        pass
    rect = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return [(
        int(round(rect.origin.x)),
        int(round(rect.origin.y)),
        int(round(rect.origin.x + rect.size.width)),
        int(round(rect.origin.y + rect.size.height)),
    )]


def is_window_in_screen_bounds(window_left, window_top, window_width, window_height, monitors_bounds):
    window_right, window_bottom = window_left + window_width, window_top + window_height
    for monitor_left, monitor_top, monitor_right, monitor_bottom in monitors_bounds:
        if (window_left >= monitor_left - 20 and window_top >= monitor_top - 20
                and window_right <= monitor_right + 20 and window_bottom <= monitor_bottom + 20):
            return True
    return False


def check_pos(x, y, width, height, monitors_bounds):
    return width >= 0 and height >= 0 and is_window_in_screen_bounds(x, y, width, height, monitors_bounds)


def _visible_screen_size():
    try:
        screen = AppKit.NSScreen.mainScreen() or (AppKit.NSScreen.screens() or [None])[0]
        if screen is not None:
            frame = screen.visibleFrame()
            return int(round(frame.size.width)), int(round(frame.size.height))
    except Exception:
        pass
    rect = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return int(round(rect.size.width)), int(round(rect.size.height))


class MacHwndWindow:
    """macOS window tracker mirroring ``ok.device.capture_methods.hwnd_window.HwndWindow``."""

    def __init__(self, exit_event, title, exe_name=None, frame_width=0, frame_height=0,
                 player_id=-1, hwnd_class=None, global_config=None, device_manager=None,
                 top_hwnd_class=None):
        super().__init__()
        logger.info(f'MacHwndWindow init title:{title} exe_name:{exe_name}')
        self.app_exit_event = exit_event
        self.exe_names = None
        self.device_manager = device_manager
        self.to_handle_mute = False
        self.stop_event = threading.Event()
        self.visible = False
        self.player_id = player_id
        self.window_width = 0
        self.window_height = 0
        self.client_width = 0
        self.client_height = 0
        self.title_bar_pt = 0
        self.x = 0
        self.y = 0
        self._win_x = 0
        self._win_y = 0
        self._raw_w = 0.0
        self._raw_h = 0.0
        self._client_x = 0.0
        self._client_y = 0.0
        self._client_w = 0.0
        self._client_h = 0.0
        self.is_fullscreen = False
        self._detected_title_bar_map = {}
        self.width = 0
        self.height = 0
        self.hwnd = 0
        self.pid = 0
        self.frame_width = 0
        self.frame_height = 0
        self.exists = False
        self.title = None
        self.exe_full_path = None
        self.real_width = 0
        self.real_height = 0
        self.real_x_offset = 0
        self.real_y_offset = 0
        self.scaling = 1.0
        self.frame_aspect_ratio = 0
        self.hwnds = []
        self.top_hwnd = 0
        self.top_offset_x = 0
        self.top_offset_y = 0
        self.hwnd_class = hwnd_class
        self.top_hwnd_class = top_hwnd_class
        self.pos_valid = False
        self._hwnd_title = ""
        self.monitors_bounds = get_monitors_bounds()
        self._enforced_size = None
        self._enforce_mismatch_since = 0
        self._enforce_last_resize = 0
        self._enforce_interval = ENFORCE_MIN_INTERVAL
        self._frame_size = None
        self._frame_size_time = 0
        self.global_config = global_config
        self.mute_option = global_config.get_config(basic_options) if global_config else {}
        self.visible_monitors = []
        self._geom_lock = threading.RLock()
        self.update_window(title, exe_name, frame_width, frame_height, player_id, hwnd_class, top_hwnd_class)
        self.thread = threading.Thread(target=self.update_window_size, name="update_window_size", daemon=True)
        self.thread.start()

    def _state_lock(self):
        lock = getattr(self, '_geom_lock', None)
        return lock if lock is not None else contextlib.nullcontext()

    def get_capture_geometry(self):
        with self._state_lock():
            return (
                bool(getattr(self, 'is_fullscreen', False)),
                float(getattr(self, 'window_width', 0) or 0),
                float(getattr(self, 'window_height', 0) or 0),
                float(getattr(self, 'title_bar_pt', 0) or 0),
                float(getattr(self, 'scaling', 1.0) or 1.0),
            )

    def stop(self):
        try:
            self.stop_event.set()
            window_thread = getattr(self, 'thread', None)
            if window_thread is not None and window_thread is not threading.current_thread():
                window_thread.join(timeout=1)
        except Exception as error:
            logger.error(f'MacHwndWindow stop failed: {error}')

    def bring_to_front(self):
        if not self.hwnd:
            self.do_update_window_size()
        if not self.hwnd:
            return False
        entry = _find_window_dict(self.hwnd, on_screen_only=False)
        if entry is None:
            self.do_update_window_size()
            entry = _find_window_dict(self.hwnd, on_screen_only=False)
        if entry is None:
            return False
        pid = int(entry.get(Quartz.kCGWindowOwnerPID, 0) or 0)
        self.pid = pid
        if _bring_pid_to_front(pid, self._hwnd_title):
            self.visible = self.is_foreground()
            return True
        return False

    def try_resize_to(self, resize_to, force=False):
        if not force and self.global_config:
            basic = self.global_config.get_config('Basic Options')
            if basic and not basic.get('Auto Resize Game Window'):
                return False
        if not (self.hwnd and self.window_width > 0):
            return False
        screen_width, screen_height = _visible_screen_size()
        title_height = max(0, self.window_height - self.client_height)
        scale = max(1.0, float(getattr(self, 'scaling', 1.0) or 1.0))

        candidates = list(resize_to)
        if not force:
            configured = get_configured_aspect_ratio(self.global_config)
            if configured == ASPECT_RATIO_16_9:
                preferred = [r for r in candidates if is_16_9_ratio(r[0], r[1])]
                if preferred:
                    candidates = preferred
            elif configured == ASPECT_RATIO_16_10:
                preferred = [r for r in candidates if is_16_10_ratio(r[0], r[1])]
                if preferred:
                    candidates = preferred

        for resolution in candidates:
            raw_w, raw_h = int(resolution[0]), int(resolution[1])
            target_w = int(round(raw_w / scale))
            target_h = int(round(raw_h / scale))
            if screen_width >= target_w and screen_height >= target_h + title_height:
                if resize_window(self.hwnd, target_w, target_h + title_height):
                    self.do_update_window_size()
                    return True
        return False

    def enforce_size(self, size):
        self._enforced_size = (int(size[0]), int(size[1]))
        self._enforce_mismatch_since = 0
        self._enforce_last_resize = time.time()
        self._enforce_interval = ENFORCE_MIN_INTERVAL
        self._frame_size = None
        logger.info(f'enforce window size {size[0]}x{size[1]}')

    def report_frame_size(self, width, height, now=None):
        self._frame_size = (int(width), int(height))
        self._frame_size_time = time.time() if now is None else now

    def check_enforced_size(self, now=None):
        size = self._enforced_size
        if size is None:
            return False
        now = time.time() if now is None else now
        if not self.hwnd or not self.exists or self.window_width <= 0:
            self._enforce_mismatch_since = 0
            return False
        frame_size = self._frame_size
        fresh = frame_size is not None and self._frame_size_time > self._enforce_last_resize
        if not fresh or frame_size == size or (self.client_width, self.client_height) == size:
            self._enforce_mismatch_since = 0
            if (self._enforce_interval > ENFORCE_MIN_INTERVAL
                    and now - self._enforce_last_resize >= ENFORCE_STABLE_TIME):
                self._enforce_interval = ENFORCE_MIN_INTERVAL
            return False
        if not self._enforce_mismatch_since:
            self._enforce_mismatch_since = now
            return False
        if (now - self._enforce_mismatch_since < ENFORCE_SETTLE_TIME
                or now - self._enforce_last_resize < self._enforce_interval):
            return False
        self._enforce_last_resize = now
        self._enforce_mismatch_since = 0
        try:
            return bool(self.try_resize_to([size], force=True))
        finally:
            self._enforce_interval = min(self._enforce_interval * 2, ENFORCE_MAX_INTERVAL)

    def update_window(self, title, exe_name, frame_width, frame_height, player_id=-1,
                      hwnd_class=None, top_hwnd_class=None):
        self.player_id = player_id
        self.title = title
        self.exe_names = [exe_name] if isinstance(exe_name, str) else exe_name
        self.hwnd_class = hwnd_class
        self.top_hwnd_class = top_hwnd_class
        self.update_frame_size(frame_width, frame_height)

    def update_frame_size(self, width, height):
        if width != self.frame_width or height != self.frame_height:
            self.frame_width = width
            self.frame_height = height
            if width > 0 and height > 0:
                self.frame_aspect_ratio = width / height
        self.hwnd = 0
        self.do_update_window_size()

    def report_title_bar_pt(self, title_bar_pt: float):
        with self._state_lock():
            if self.is_fullscreen or self.hwnd <= 0 or self.window_width <= 0 or self.window_height <= 0:
                return
            pt = max(0, min(56, int(round(float(title_bar_pt)))))
            self._detected_title_bar_map[(int(self.hwnd), int(self.window_width), int(self.window_height))] = pt
            if pt != self.title_bar_pt:
                self.title_bar_pt = pt
                self.y = int(round(self._win_y)) + pt
                self.client_height = max(0, int(self.window_height) - pt)
                self._client_y = float(self._win_y) + pt
                raw_h = getattr(self, '_raw_h', 0.0) or float(self.window_height)
                self._client_h = max(0.0, raw_h - pt)
                height = self.client_height
                if self.frame_aspect_ratio != 0 and height != 0:
                    if self.client_width / height < self.frame_aspect_ratio:
                        height = int(self.client_width / self.frame_aspect_ratio)
                self.height = height

    def update_window_size(self):
        try:
            while (self.app_exit_event is None or not self.app_exit_event.is_set()) and not self.stop_event.is_set():
                self.do_update_window_size()
                try:
                    self.check_enforced_size()
                except Exception as error:
                    logger.error(f'check_enforced_size exception: {error}')
                time.sleep(0.2)
        except Exception as error:
            logger.error(f'update_window_size exception: {error}')

    def get_abs_cords(self, x, y):
        """Convert captured frame pixel coordinates (x, y) to macOS logical screen points."""
        with self._state_lock():
            client_w = float(getattr(self, '_client_w', 0.0) or 0.0)
            client_h = float(getattr(self, '_client_h', 0.0) or 0.0)
            client_x = float(getattr(self, '_client_x', 0.0) or 0.0)
            client_y = float(getattr(self, '_client_y', 0.0) or 0.0)
            use_float = (
                client_w > 0.0
                and int(round(client_w)) == self.client_width
                and int(round(client_h)) == self.client_height
                and int(round(client_x)) == self.x
                and int(round(client_y)) == self.y
            )
            cx = client_x if use_float else float(self.x)
            cy = client_y if use_float else float(self.y)
            cw = client_w if use_float else float(self.client_width)
            ch = client_h if use_float else float(self.client_height)
            frame_w, frame_h = self._frame_size or (cw, ch)
        scale_x = (frame_w / cw) if (frame_w > 0 and cw > 0) else 1.0
        scale_y = (frame_h / ch) if (frame_h > 0 and ch > 0) else 1.0
        return int(round(cx + x / scale_x)), int(round(cy + y / scale_y))

    def get_capture_origin(self):
        offset_x = max(0, (self.client_width - self.width) // 2)
        offset_y = max(0, (self.client_height - self.height) // 2)
        return self.x + offset_x, self.y + offset_y

    def get_top_window_cords(self, x, y):
        return x, y

    @property
    def capture_target_signature(self):
        with self._state_lock():
            return (
                self.hwnd,
                self.width,
                self.height,
                self.client_width,
                self.client_height,
                self.title_bar_pt,
            )

    def do_update_window_size(self):
        if self.device_manager and getattr(self.device_manager, 'capture_method', None):
            if type(self.device_manager.capture_method).__name__ == 'BrowserCaptureMethod':
                return
        try:
            changed = False
            visible, x, y = self.visible, self.x, self.y
            window_width, window_height = self.window_width, self.window_height
            client_width, client_height = self.client_width, self.client_height
            width, height, scaling = self.width, self.height, self.scaling

            name, find_hwnd_res, exe_full_path, real_x_offset, real_y_offset, real_width, real_height, hwnds = find_hwnd(
                self.title,
                self.exe_names or (self.device_manager.config.get('selected_exe') if self.device_manager else None),
                self.frame_width, self.frame_height, player_id=self.player_id,
                class_name=self.hwnd_class,
                selected_hwnd=(self.device_manager.config.get('selected_hwnd') if self.device_manager else 0),
                top_hwnd_class=self.top_hwnd_class, last_hwnd=self.hwnd,
            )

            if find_hwnd_res > 0 and self.hwnd != find_hwnd_res:
                self.hwnd = find_hwnd_res
                self.exe_full_path = exe_full_path
                self._hwnd_title = name or ""
                changed = True

            if find_hwnd_res > 0:
                self.hwnds = hwnds
                self.top_hwnd = find_hwnd_res
                self.real_x_offset = real_x_offset
                self.real_y_offset = real_y_offset
                self.real_width = real_width
                self.real_height = real_height

            entry = _find_window_dict(self.hwnd, on_screen_only=False) if self.hwnd > 0 else None
            exists = entry is not None
            if exists:
                _, pid, owner, win_title, win_x, win_y, raw_w, raw_h = _window_entry_meta(entry)
                if raw_w < 200 or raw_h < 200:
                    self.exists = True
                    return
                ax_fs = _ax_window_is_fullscreen(pid, win_title)
                is_fs = _is_fullscreen_rect(win_x, win_y, raw_w, raw_h, ax_fullscreen=ax_fs)
                visible = is_foreground_window(self.hwnd)
                raw_w_i, raw_h_i = int(round(raw_w)), int(round(raw_h))
                detected_pt = 0 if is_fs else self._detected_title_bar_map.get(
                    (int(self.hwnd), raw_w_i, raw_h_i)
                )
                aspect_ratio = get_configured_aspect_ratio(self.global_config)
                x, y, window_width, window_height, client_width, client_height, scaling = get_window_bounds(
                    self.hwnd, detected_title_bar_pt=detected_pt, aspect_ratio=aspect_ratio, ax_fullscreen=ax_fs
                )
                new_title_bar_pt = max(0, window_height - client_height)
                width, height = client_width, client_height
                if self.frame_aspect_ratio != 0 and height != 0:
                    window_ratio = width / height
                    if window_ratio < self.frame_aspect_ratio:
                        height = int(width / self.frame_aspect_ratio)
                monitors_bounds = get_monitors_bounds()
                pos_valid = check_pos(x, y, width, height, monitors_bounds)
                with self._state_lock():
                    self.pid = pid
                    if win_title:
                        self._hwnd_title = win_title
                    self._win_x = win_x
                    self._win_y = win_y
                    self._raw_w = float(raw_w)
                    self._raw_h = float(raw_h)
                    self.is_fullscreen = is_fs
                    self.title_bar_pt = new_title_bar_pt
                    self._client_x = float(win_x)
                    self._client_y = float(win_y) + float(new_title_bar_pt)
                    self._client_w = float(raw_w)
                    self._client_h = max(0.0, float(raw_h) - float(new_title_bar_pt))
                    self.monitors_bounds = monitors_bounds
                    if pos_valid != self.pos_valid:
                        self.pos_valid = pos_valid
            else:
                if self.hwnd:
                    if (self.global_config
                            and self.global_config.get_config('Basic Options').get('Exit App when Game Exits')
                            and self.device_manager and self.device_manager.executor is not None
                            and self.device_manager.executor.pause()):
                        alert_info('Auto exit because game exited', True)
                        communicate.quit.emit()
                    else:
                        communicate.notification.emit('Game Exited', None, True, True, None, None, None)
                    self.hwnd = 0
                    self.pid = 0
                    visible = False

            if visible != self.visible:
                self.visible = visible
                for visible_monitor in self.visible_monitors:
                    visible_monitor.on_visible(visible)
                changed = True

            with self._state_lock():
                if (window_width != self.window_width or window_height != self.window_height
                        or client_width != self.client_width or client_height != self.client_height
                        or x != self.x or y != self.y or width != self.width
                        or height != self.height or scaling != self.scaling):
                    self.x, self.y = x, y
                    self.window_width, self.window_height = window_width, window_height
                    self.client_width, self.client_height = client_width, client_height
                    self.width, self.height, self.scaling = width, height, scaling
                    changed = True

                if self.exists != exists:
                    self.exists = exists
                    changed = True

            if changed and self.device_manager is not None:
                device = self.device_manager.get_preferred_device()
                if device:
                    device['is_macos'] = True
                    device['connected'] = self.exists
                    device['width'] = width
                    device['height'] = height
                    device['resolution'] = f"{width}x{height}"
                    communicate.adb_devices.emit(True)
                capture_x, capture_y = self.get_capture_origin()
                communicate.window.emit(
                    self.visible, capture_x, capture_y,
                    self.window_width, self.window_height,
                    self.width, self.height, self.scaling,
                )
        except Exception as error:
            logger.error("do_update_window_size exception", error)

    def is_foreground(self):
        return is_foreground_window(self.hwnd)

    def handle_mute(self, mute=None):
        pass

    def frame_ratio(self, size):
        if self.frame_width > 0 and self.width > 0:
            return int(size / self.frame_width * self.width)
        return size

    @property
    def hwnd_title(self):
        if not self._hwnd_title and self.hwnd:
            _, _, owner, win_title, *_ = _window_entry_meta(
                _find_window_dict(self.hwnd, on_screen_only=False) or {}
            )
            self._hwnd_title = win_title or owner or ""
        return self._hwnd_title

    def __str__(self) -> str:
        return (
            f"title_{self.title}_{self.exe_names}_{self.width}x{self.height}_"
            f"{self.hwnd}_{self.exists}_{self.visible}"
        )
