import base64
import json
import os
import sys
import time
from pathlib import Path

import psutil

from ok import Logger, og
from ok.core.notifications import alert_error

logger = Logger.get_logger(__name__)
GAME_PACKAGES = ('sd', 'hd', 'uhd')
GAME_ASSETS_QUALITY_ERROR = 'Failed to read game assets quality config. Starting with HD assets.'
RESTART_GRACE = 120
RESTART_TIMEOUT = 600


def _game_pids_macos(paths):
    """Return PIDs matching target executables or enclosing ``.app`` bundles on macOS."""
    def _norm(path):
        return os.path.normcase(os.path.normpath(str(path)))

    norm_paths = {_norm(p) for p in (paths or ()) if p}
    if not norm_paths:
        return set()
    app_bundles = [p for p in norm_paths if p.endswith('.app')]
    names = {os.path.basename(p) for p in norm_paths if os.path.basename(p)}
    pids = set()
    for proc in psutil.process_iter(['name']):
        try:
            proc_name = os.path.normcase(proc.info.get('name') or '')
            proc_exe_raw = proc.exe()
            proc_exe = _norm(proc_exe_raw) if proc_exe_raw else ''
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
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


def _game_pids(paths, session=None):
    """Include the bootstrap executable while the shipping client has no window."""
    if sys.platform == 'darwin':
        return _game_pids_macos(paths)
    from ok.child_session.win_api import process_session_id

    names = {os.path.basename(path) for path in paths}
    pids = set()
    for proc in psutil.process_iter(['name']):
        name = os.path.normcase(proc.info['name'] or '')
        if name not in names or process_session_id(proc.pid) != session:
            continue
        try:
            if os.path.normcase(proc.exe()) in paths:
                pids.add(proc.pid)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            # An unreadable matching client is not evidence that it is safe to launch.
            pids.add(proc.pid)
    return pids


def wait_for_update_restart(task, old_hwnd):
    """Reconnect without dispatching a launch while the game's restart is in progress."""
    manager = task.executor.device_manager
    controller = task._app.start_controller
    device = manager.get_preferred_device()
    if not device or device['device'] != 'windows':
        return False
    is_darwin = sys.platform == 'darwin'
    if is_darwin:
        session = None
        paths = {os.path.normcase(os.path.normpath(path))
                 for path in (device.get('full_path'), manager.get_exe_path(device)) if path}
    else:
        from ok.child_session.win_api import child_session_id, current_session_id
        session = child_session_id() if manager.uses_child_session() else current_session_id()
        paths = {os.path.normcase(path) for path in (device.get('full_path'), manager.get_exe_path(device)) if path}
    started = time.monotonic()
    absent_since = previous = None
    while not task.exit_is_set() and time.monotonic() - started < RESTART_TIMEOUT:
        task.executor.check_enabled()
        window = manager.hwnd_window
        if window:
            window.do_update_window_size()
        hwnd = window.capture_target_signature[0] if window else None
        pids = _game_pids(paths, session)
        now = time.monotonic()
        if previous != (hwnd, pids):
            logger.info(f'Update restart +{now - started:.1f}s: hwnd={hwnd}, game PIDs={sorted(pids)}')
            previous = hwnd, pids
        if hwnd and hwnd != old_hwnd:
            manager.do_refresh(True)
            if controller.check_device_error() is None:
                logger.info(f'Reusing restarted game window {hwnd}, capture ready after {time.monotonic() - started:.1f}s')
                controller.resize_to_requested_size()
                return True
        if not hwnd:
            old_hwnd = None
        if hwnd or pids:
            absent_since = None
        elif absent_since is None:
            absent_since = now
        elif now - absent_since >= RESTART_GRACE and (session is not None or is_darwin) and paths:
            manager.do_refresh(True)
            current = manager.get_preferred_device()
            if (current and current['device'] == 'windows' and not current['connected']
                    and not _game_pids(paths, session)):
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


def _read_launcher_config(path, encoded=False):
    try:
        data = path.read_bytes()
        if encoded:
            # Kuro's launcher stores its UI state as Base64 with an XOR mask.
            data = bytes(value ^ 0x63 for value in base64.b64decode(data, validate=True))
        config = json.loads(data.decode('utf-8-sig'))
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError, UnicodeError) as error:
        logger.debug(f'Could not read launcher config {path}: {error}')
        return {}


def detect_game_package(game_exe_path):
    """Read the selected Wuthering Waves bundle from this installation's launcher."""
    game_folder = Path(game_exe_path).parent
    state = _read_launcher_config(
        game_folder.parent / 'kr_game_cache' / 'platform_ui_state.bin', encoded=True,
    )
    active = state.get('activeGameScope')
    recent_games = state.get('recentGames')
    recent = recent_games.get('Aki') if isinstance(recent_games, dict) else None
    for scope in (active, recent):
        if not isinstance(scope, dict):
            continue
        if scope is active and scope.get('gameIdentity') != 'Aki':
            continue
        package = scope.get('bundleName')
        if isinstance(package, str) and package.lower() in GAME_PACKAGES:
            return package.lower()

    # A download manifest can identify the package only when it is unambiguous.
    manifest = _read_launcher_config(game_folder / 'launcherDownloadConfig.json')
    bundles = manifest.get('bundles')
    if isinstance(bundles, dict):
        packages = {name.lower() for name in bundles if name.lower() in GAME_PACKAGES}
        if len(packages) == 1:
            return packages.pop()
    return None


def get_game_launch_arguments():
    """Detect the launcher selection on each launch, alerting and using HD on failure."""
    device_manager = getattr(og, 'device_manager', None)
    if device_manager is not None:
        device = device_manager.get_preferred_device()
        if device and device.get('device') == 'windows':
            game_exe_path = device_manager.get_exe_path(device)
            if game_exe_path and (package := detect_game_package(game_exe_path)):
                logger.info(f'Detected game package {package} from launcher config')
                return f'-krqlv={package}'
    logger.warning(GAME_ASSETS_QUALITY_ERROR)
    app = getattr(og, 'app', None)
    message = app.tr(GAME_ASSETS_QUALITY_ERROR) if app is not None else GAME_ASSETS_QUALITY_ERROR
    alert_error(message, tray=True)
    return '-krqlv=hd'
