"""Gemini-style macOS floating HUD panel (pure-Python core + lazy PySide6 UI)."""

from __future__ import annotations

import collections
import dataclasses
import datetime
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Callable

PANEL_WIDTH = 360
PANEL_HEIGHT = 480
PANEL_CORNER_RADIUS = 20.0
DEFAULT_INSET = 24
SHORTCUT_NAME = 'floating_hud_toggle'

SHORTCUT_PRESETS: dict[str, tuple[int, tuple[str, ...], str] | None] = {
    'Option+Space': (0x31, ('option',), '⌥Space'),
    'Cmd+Shift+O': (0x1F, ('command', 'shift'), '⌘⇧O'),
    'Option+Backquote': (0x32, ('option',), '⌥`'),
    'Option+K': (0x28, ('option',), '⌥K'),
    'Disabled': None,
}

_LOG_PREFIX_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s+'
    r'(?:DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\s+'
    r'\S+\s+'
    r'(?:[A-Za-z0-9_.\-]+:)?'
)

_UI_STRINGS = {
    'en': {
        'expand_tooltip': 'Open Full Window',
        'master_start': 'Start OK-WW',
        'master_pause': 'Pause OK-WW',
        'master_cancel': 'Cancel Launch',
        'no_game': 'No Game',
        'starting': 'Starting…',
        'connected': 'Connected',
        'tab_triggers': 'Triggers',
        'tab_tasks': 'Tasks',
        'btn_start': 'Start',
        'btn_cancel': 'Stop',
        'gesture_hint_running': 'Tap: Pause · Double-tap or Hold 2s: Stop',
        'gesture_hint_paused': 'Tap: Resume · Double-tap or Hold 2s: Stop',
        'status_running': 'Running',
        'status_paused': 'Paused',
        'status_queued': 'Queued',
        'empty_triggers': 'No trigger tasks available',
        'empty_tasks': 'No one-time tasks available',
        'log_placeholder': 'Ready · Press {badge} to hide',
        'log_placeholder_nobadge': 'Ready',
        'tooltip_window': 'Window',
        'tooltip_capture': 'Capture',
        'tooltip_fps': 'FPS',
    },
    'zh_TW': {
        'expand_tooltip': '開啟完整視窗',
        'master_start': '開始 OK-WW',
        'master_pause': '暫停 OK-WW',
        'master_cancel': '取消啟動',
        'no_game': '未偵測到遊戲',
        'starting': '啟動中…',
        'connected': '已連線',
        'tab_triggers': '觸發任務',
        'tab_tasks': '單次任務',
        'btn_start': '開始',
        'btn_cancel': '停止',
        'gesture_hint_running': '點按：暫停 · 連按兩下或長按 2 秒：停止',
        'gesture_hint_paused': '點按：繼續 · 連按兩下或長按 2 秒：停止',
        'status_running': '執行中',
        'status_paused': '已暫停',
        'status_queued': '排隊中',
        'empty_triggers': '無可用的觸發任務',
        'empty_tasks': '無可用的單次任務',
        'log_placeholder': '就緒 · 按 {badge} 隱藏',
        'log_placeholder_nobadge': '就緒',
        'tooltip_window': '視窗',
        'tooltip_capture': '擷取',
        'tooltip_fps': 'FPS',
    },
    'zh_CN': {
        'expand_tooltip': '打开完整窗口',
        'master_start': '开始 OK-WW',
        'master_pause': '暂停 OK-WW',
        'master_cancel': '取消启动',
        'no_game': '未检测到游戏',
        'starting': '启动中…',
        'connected': '已连接',
        'tab_triggers': '触发任务',
        'tab_tasks': '单次任务',
        'btn_start': '开始',
        'btn_cancel': '停止',
        'gesture_hint_running': '点按：暂停 · 连按两下或长按 2 秒：停止',
        'gesture_hint_paused': '点按：继续 · 连按两下或长按 2 秒：停止',
        'status_running': '运行中',
        'status_paused': '已暂停',
        'status_queued': '排队中',
        'empty_triggers': '无可用的触发任务',
        'empty_tasks': '无可用的单次任务',
        'log_placeholder': '就绪 · 按 {badge} 隐藏',
        'log_placeholder_nobadge': '就绪',
        'tooltip_window': '窗口',
        'tooltip_capture': '截取',
        'tooltip_fps': 'FPS',
    },
}


def _locale_key(locale_name: str | None) -> str:
    loc = str(locale_name or '').lower()
    if any(tag in loc for tag in ('tw', 'hk', 'hant')):
        return 'zh_TW'
    if 'zh' in loc or 'cn' in loc:
        return 'zh_CN'
    return 'en'


def _strings(locale_name: str | None = None) -> dict[str, str]:
    if locale_name is None:
        try:
            from src.macos_support.notifications import get_ui_locale_name
            locale_name = get_ui_locale_name()
        except Exception:
            locale_name = os.environ.get('LANG', 'en_US')
    return _UI_STRINGS[_locale_key(locale_name)]


def resolve_shortcut_preset(name: str | None) -> tuple[int, tuple[str, ...], str] | None:
    """Resolve a configured shortcut option name to ``(mac_keycode, modifiers, badge)``."""
    if not name:
        return SHORTCUT_PRESETS['Option+Space']
    return SHORTCUT_PRESETS.get(str(name), None)


def shortcut_badge(name: str | None) -> str:
    """Return the compact display glyph badge (e.g. ``⌥Space``) for a shortcut preset."""
    resolved = resolve_shortcut_preset(name)
    return resolved[2] if resolved is not None else ''


@dataclasses.dataclass
class FloatingPanelState:
    x: int | None = None
    y: int | None = None
    active_tab: str = 'triggers'

    def normalized(self) -> 'FloatingPanelState':
        tab = self.active_tab if self.active_tab in ('triggers', 'tasks') else 'triggers'
        nx = int(self.x) if isinstance(self.x, (int, float)) and not isinstance(self.x, bool) else None
        ny = int(self.y) if isinstance(self.y, (int, float)) and not isinstance(self.y, bool) else None
        return FloatingPanelState(x=nx, y=ny, active_tab=tab)


def panel_state_path(data_dir: Path | str | None = None) -> Path:
    """Return the path for persistent floating HUD geometry and tab state."""
    if data_dir is not None:
        return Path(data_dir) / 'floating_panel.json'
    return Path(os.environ.get('OK_WW_DATA_DIR') or '.') / 'configs' / 'floating_panel.json'


def load_panel_state(path: Path | str) -> FloatingPanelState:
    """Load floating panel state from JSON, falling back to defaults on missing/corrupt data."""
    p = Path(path)
    if not p.is_file():
        return FloatingPanelState()
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return FloatingPanelState()
        return FloatingPanelState(
            x=data.get('x'),
            y=data.get('y'),
            active_tab=str(data.get('active_tab', 'triggers')),
        ).normalized()
    except Exception:
        return FloatingPanelState()


def save_panel_state(path: Path | str, state: FloatingPanelState) -> None:
    """Atomically write floating panel state via temp file + ``os.replace``."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    norm = state.normalized()
    payload = json.dumps(dataclasses.asdict(norm), ensure_ascii=False, indent=2)
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(payload, encoding='utf-8')
    os.replace(tmp, p)


def clamp_panel_position(
    x: int | None,
    y: int | None,
    width: int,
    height: int,
    screen_rect: tuple[int, int, int, int],
    *,
    inset: int = DEFAULT_INSET,
) -> tuple[int, int]:
    """Clamp panel ``(x, y)`` into ``screen_rect = (sx, sy, sw, sh)`` or place top-right by default."""
    sx, sy, sw, sh = (int(v) for v in screen_rect)
    max_x = sx + max(0, sw - int(width))
    max_y = sy + max(0, sh - int(height))
    if x is None or y is None:
        default_x = sx + sw - int(width) - int(inset)
        default_y = sy + int(inset)
        return (max(sx, min(max_x, default_x)), max(sy, min(max_y, default_y)))
    return (max(sx, min(max_x, int(x))), max(sy, min(max_y, int(y))))


@dataclasses.dataclass(frozen=True)
class LogEntry:
    time_str: str
    level: int
    level_tag: str
    message: str


def _clean_log_message(raw: str) -> str:
    text = str(raw or '').replace('\r\n', ' ').replace('\r', ' ').replace('\n', ' ')
    text = _LOG_PREFIX_RE.sub('', text)
    return ' '.join(text.split())


class LogRingBuffer:
    """Bounded INFO+ log ring buffer tailored for the compact 4-5 row HUD card."""

    def __init__(self, maxlen: int = 50):
        self._entries: collections.deque[LogEntry] = collections.deque(maxlen=max(1, int(maxlen)))

    def append(self, levelno: int, raw_message: str, timestamp: float | None = None) -> LogEntry | None:
        lvl = int(levelno)
        if lvl < logging.INFO:
            return None
        cleaned = _clean_log_message(raw_message)
        if not cleaned:
            return None
        ts = time.time() if timestamp is None else float(timestamp)
        t_str = datetime.datetime.fromtimestamp(ts).strftime('%H:%M:%S')
        if lvl >= logging.ERROR:
            tag = 'ERR'
        elif lvl >= logging.WARNING:
            tag = 'WARN'
        else:
            tag = 'INFO'
        entry = LogEntry(time_str=t_str, level=lvl, level_tag=tag, message=cleaned)
        self._entries.append(entry)
        return entry

    def entries(self) -> list[LogEntry]:
        return list(self._entries)

    def tail(self, n: int = 5) -> list[LogEntry]:
        if n <= 0:
            return []
        return list(self._entries)[-int(n):]

    def clear(self) -> None:
        self._entries.clear()


@dataclasses.dataclass(frozen=True)
class GameStatusSnapshot:
    tone: str  # 'success' | 'warning' | 'neutral'
    label: str
    tooltip: str
    connected: bool


def _parse_resolution_text(device: dict | None, width: int, height: int) -> str:
    if width > 0 and height > 0:
        return f'{int(width)}×{int(height)}'
    if device:
        raw = str(device.get('resolution') or '').strip()
        if raw:
            return raw.replace('x', '×').replace('X', '×').replace(' ', '')
    return ''


def compute_game_status(
    device_manager,
    *,
    window_visible: bool | None = None,
    width: int = 0,
    height: int = 0,
    starting: bool = False,
    fps: float = 0.0,
    locale: str = 'en_US',
) -> GameStatusSnapshot:
    """Compute the top-right status pill text, tone, and hover tooltip."""
    s = _strings(locale)
    device = None
    capture = ''
    if device_manager is not None:
        try:
            device = device_manager.get_preferred_device()
        except Exception:
            device = None
        try:
            if device and device.get('device') == 'windows':
                capture = str(device_manager.get_preferred_capture() or '')
        except Exception:
            capture = ''

    connected = bool(device and device.get('connected'))
    if not connected and window_visible is True and width > 0 and height > 0:
        connected = True

    if starting and not connected:
        return GameStatusSnapshot(
            tone='warning',
            label=s['starting'],
            tooltip=s['starting'],
            connected=False,
        )

    if not connected:
        return GameStatusSnapshot(
            tone='neutral',
            label=s['no_game'],
            tooltip=s['no_game'],
            connected=False,
        )

    res_text = _parse_resolution_text(device, width, height)
    label = res_text or s['connected']
    win_name = str((device or {}).get('nick') or 'Wuthering Waves')
    tip_parts = [f"{s['tooltip_window']}: {win_name}"]
    if res_text:
        tip_parts.append(res_text)
    if capture:
        tip_parts.append(f"{s['tooltip_capture']}: {capture}")
    if fps and fps > 0:
        tip_parts.append(f"{s['tooltip_fps']}: {round(float(fps))}")
    return GameStatusSnapshot(
        tone='success',
        label=label,
        tooltip=' · '.join(tip_parts),
        connected=True,
    )


def should_auto_unpause_on_trigger(trigger_enabled: bool, executor_paused: bool, game_connected: bool) -> bool:
    """Return True when flipping a Trigger ON should unpause the engine automatically."""
    return bool(trigger_enabled) and bool(executor_paused) and bool(game_connected)


class TaskActionGestureController:
    """Pure state machine for the single compact One-Time Task action/gesture button.

    - ``idle``: release -> ``'start'``
    - ``queued``: release (or 2.0s hold) -> ``'stop'``
    - ``running``:
        - tap (< 300ms) -> ``'pause'`` immediately and open 450ms double-tap escalation window
        - hold (2.0s) -> circular ring completes -> ``'stop'`` once (no release double-fire)
        - release between 300ms and 2.0s -> cancel ring (``'none'``)
    - ``paused``:
        - press within 450ms of pause tap -> escalate to ``'stop'`` immediately
        - after window: tap (< 300ms) -> ``'resume'``, double-tap or 2.0s hold -> ``'stop'``
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        tap_max_s: float = 0.30,
        double_tap_window_s: float = 0.45,
        hold_stop_s: float = 2.0,
    ):
        self._clock = clock
        self.tap_max_s = float(tap_max_s)
        self.double_tap_window_s = float(double_tap_window_s)
        self.hold_stop_s = float(hold_stop_s)
        self._press_ts: float | None = None
        self._press_state: str | None = None
        self._hold_triggered: bool = False
        self._last_tap_ts: float | None = None
        self._last_tap_kind: str | None = None

    def reset(self) -> None:
        self._press_ts = None
        self._press_state = None
        self._hold_triggered = False
        self._last_tap_ts = None
        self._last_tap_kind = None

    def is_holding(self) -> bool:
        return self._press_ts is not None and not self._hold_triggered

    def progress(self) -> float:
        if self._press_ts is None or self._hold_triggered:
            return 0.0
        elapsed = max(0.0, self._clock() - self._press_ts)
        return min(1.0, elapsed / self.hold_stop_s) if self.hold_stop_s > 0 else 1.0

    def _in_escalation_window(self, now: float) -> bool:
        return (
            self._last_tap_ts is not None
            and (now - self._last_tap_ts) <= self.double_tap_window_s
            and self._last_tap_kind in ('pause', 'resume')
        )

    def on_press(self, task_state: str) -> str:
        now = self._clock()
        self._hold_triggered = False
        self._press_state = task_state
        if task_state in ('paused', 'running') and self._in_escalation_window(now):
            self._press_ts = None
            self._last_tap_ts = None
            self._last_tap_kind = None
            self._hold_triggered = True
            return 'stop'
        self._press_ts = now
        return 'none'

    def tick(self, task_state: str) -> tuple[float, str]:
        if self._press_ts is None or self._hold_triggered:
            return (0.0, 'none')
        if task_state not in ('running', 'paused', 'queued'):
            return (0.0, 'none')
        elapsed = max(0.0, self._clock() - self._press_ts)
        prog = min(1.0, elapsed / self.hold_stop_s) if self.hold_stop_s > 0 else 1.0
        if prog >= 1.0:
            self._hold_triggered = True
            self._press_ts = None
            self._last_tap_ts = None
            self._last_tap_kind = None
            return (1.0, 'stop')
        return (prog, 'none')

    def on_release(self, task_state: str) -> str:
        if self._hold_triggered:
            self._hold_triggered = False
            self._press_ts = None
            self._press_state = None
            return 'none'
        if self._press_ts is None:
            return 'none'
        now = self._clock()
        elapsed = max(0.0, now - self._press_ts)
        state = self._press_state or task_state
        self._press_ts = None
        self._press_state = None

        if state == 'idle':
            self._last_tap_ts = None
            self._last_tap_kind = None
            return 'start'
        if state == 'queued':
            self._last_tap_ts = None
            self._last_tap_kind = None
            return 'stop'
        if elapsed >= self.hold_stop_s:
            self._last_tap_ts = None
            self._last_tap_kind = None
            return 'stop'
        if elapsed < self.tap_max_s:
            if state == 'running':
                self._last_tap_ts = now
                self._last_tap_kind = 'pause'
                return 'pause'
            if state == 'paused':
                self._last_tap_ts = now
                self._last_tap_kind = 'resume'
                return 'resume'
        return 'none'
