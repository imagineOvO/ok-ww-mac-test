"""macOS-native game update restart monitor and process helpers."""

import os
import time

import psutil

from ok import Logger

logger = Logger.get_logger(__name__)

RESTART_GRACE = 120
RESTART_TIMEOUT = 600


def _normalize_path(path):
    return os.path.normcase(os.path.normpath(str(path)))


def _game_pids(paths, session=None):
    """Return PIDs matching any target executable or enclosing ``.app`` bundle on macOS."""
    del session  # Kept for API parity with upstream callers; macOS has no Win32 session IDs.
    norm_paths = {_normalize_path(p) for p in (paths or ()) if p}
    if not norm_paths:
        return set()
    app_bundles = [p for p in norm_paths if p.endswith('.app')]
    names = {os.path.basename(p) for p in norm_paths if os.path.basename(p)}
    pids = set()
    for proc in psutil.process_iter(['name']):
        try:
            proc_name = os.path.normcase(proc.info.get('name') or '')
            proc_exe_raw = proc.exe()
            proc_exe = _normalize_path(proc_exe_raw) if proc_exe_raw else ''
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            # An unreadable matching client is not evidence that it is safe to launch.
            proc_name = os.path.normcase(proc.info.get('name') or '')
            if proc_name and proc_name in names:
                pids.add(proc.pid)
            continue

        if proc_exe in norm_paths:
            pids.add(proc.pid)
            continue
        if proc_exe and any(proc_exe.startswith(bundle + os.sep) for bundle in app_bundles):
            pids.add(proc.pid)
            continue
        if proc_name and proc_name in names:
            pids.add(proc.pid)
    return pids


def wait_for_update_restart(task, old_hwnd):
    """Reconnect without dispatching a launch while the game's restart is in progress."""
    manager = task.executor.device_manager
    controller = task._app.start_controller
    device = manager.get_preferred_device()
    if not device or device['device'] != 'windows':
        return False

    raw_paths = (device.get('full_path'), manager.get_exe_path(device))
    paths = {_normalize_path(path) for path in raw_paths if path}
    started = time.monotonic()
    absent_since = previous = None

    while not task.exit_is_set() and time.monotonic() - started < RESTART_TIMEOUT:
        task.executor.check_enabled()
        window = manager.hwnd_window
        if window:
            window.do_update_window_size()
        hwnd = window.capture_target_signature[0] if window else None
        pids = _game_pids(paths)
        now = time.monotonic()
        if previous != (hwnd, pids):
            logger.info(f'Update restart +{now - started:.1f}s: hwnd={hwnd}, game PIDs={sorted(pids)}')
            previous = hwnd, pids
        if hwnd and hwnd != old_hwnd:
            manager.do_refresh(True)
            if controller.check_device_error() is None:
                logger.info(
                    f'Reusing restarted game window {hwnd}, capture ready after {time.monotonic() - started:.1f}s'
                )
                controller.resize_to_requested_size()
                return True
        if not hwnd:
            old_hwnd = None
        if hwnd or pids:
            absent_since = None
        elif absent_since is None:
            absent_since = now
        elif now - absent_since >= RESTART_GRACE and paths:
            manager.do_refresh(True)
            current = manager.get_preferred_device()
            if (current and current['device'] == 'windows' and not current['connected']
                    and not _game_pids(paths)):
                task.executor.check_enabled()
                if task.exit_is_set():
                    return False
                logger.warning(f'No game process or window for {now - absent_since:.1f}s, starting game once')
                return controller.start_device()
            absent_since = None
        # Task.sleep can block until capture is available again with foreground input.
        task.executor.exit_event.wait(1)
    logger.warning('Timed out waiting for the game to restart after update')
    return False
