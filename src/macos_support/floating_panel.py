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


# ---------------------------------------------------------------------------
# AppKit bridge indirection (patchable in unit tests; zero AppKit on import)
# ---------------------------------------------------------------------------


def configure_macos_floating_panel(widget, *, dark: bool = False, corner_radius: float = PANEL_CORNER_RADIUS, order_front: bool = True) -> bool:
    from src.macos_support.liquid_glass import configure_macos_floating_panel as _impl
    return _impl(widget, dark=dark, corner_radius=corner_radius, order_front=order_front)


def hide_macos_floating_panel(widget) -> bool:
    from src.macos_support.liquid_glass import hide_macos_floating_panel as _impl
    return _impl(widget)


def set_macos_activation_policy(accessory: bool) -> bool:
    from src.macos_support.liquid_glass import set_macos_activation_policy as _impl
    return _impl(accessory=accessory)


def _is_dark_theme() -> bool:
    try:
        import importlib
        theme_mod = importlib.import_module('ok.ui.qt.kit.theme')
        theme_obj = getattr(theme_mod, 'theme', theme_mod)
        return bool(theme_obj.is_dark())
    except Exception:
        return False


def _theme_obj():
    try:
        import importlib
        theme_mod = importlib.import_module('ok.ui.qt.kit.theme')
        return getattr(theme_mod, 'theme', theme_mod)
    except Exception:
        return None


def _build_qt_classes():
    from PySide6.QtCore import QObject, QPoint, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
    from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextCharFormat, QTextCursor
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
    import shiboken6

    try:
        from ok.ui.qt.kit.controls import Switch as _KitSwitch
    except Exception:
        _KitSwitch = None

    def _safe_task_name(task) -> str:
        try:
            from ok.ui.qt.tasks.tasks_page import display_name
            label = display_name(task)
            if label:
                return str(label)
        except Exception:
            pass
        return str(getattr(task, 'name', None) or type(task).__name__)

    def _safe_task_icon(task, is_trigger: bool):
        try:
            from ok.ui.qt.tasks.tasks_page import task_icon
            icon = task_icon(task, is_trigger=is_trigger)
            if icon is not None and not icon.isNull():
                return icon
        except Exception:
            pass
        return None

    def _safe_task_state(task, executor) -> str:
        try:
            from ok.ui.qt.tasks.tasks_page import start_pending
            pending = start_pending(task)
        except Exception:
            pending = False
        if not getattr(task, 'enabled', False):
            return 'queued' if pending else 'idle'
        if getattr(task, 'paused', False):
            return 'paused'
        if getattr(task, 'running', False):
            return 'running'
        return 'queued'

    def _safe_visible_tasks(executor, task_manager):
        if executor is None:
            return [], []
        try:
            from ok.ui.qt.tasks.tasks_page import visible_tasks
            return visible_tasks(executor, task_manager)
        except Exception:
            onetime = [t for t in (getattr(executor, 'onetime_tasks', None) or ()) if getattr(t, 'visible', True)]
            triggers = [t for t in (getattr(executor, 'trigger_tasks', None) or ()) if getattr(t, 'visible', True)]
            return onetime, triggers

    def _compute_master_button_state(executor, device_manager, starting: bool) -> tuple[str, str]:
        if executor is None:
            return ('disabled', '')
        current = getattr(executor, 'current_task', None)
        exclusive = getattr(current, 'exclusive', None) if current is not None else None
        if exclusive and getattr(current, 'running', False):
            return ('disabled', str(getattr(current, 'name', '')))
        if starting:
            return ('cancel', '')
        if getattr(executor, 'paused', True):
            return ('start', '')
        return ('pause', '')

    class _TaskGestureButton(QPushButton):
        """Compact task control: ``Start`` pill when idle; 1x Pause / 2x or 2.0s-ring Stop when active."""

        action_triggered = Signal(str)

        def __init__(self, locale: str, parent=None, *, gesture: TaskActionGestureController | None = None):
            super().__init__(parent)
            self._locale = locale
            self._task_state = 'idle'
            self._gesture = gesture if gesture is not None else TaskActionGestureController()
            self._ring_progress = 0.0
            self._hold_timer = QTimer(self)
            self._hold_timer.setInterval(16)
            self._hold_timer.timeout.connect(self._on_hold_tick)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.set_task_state('idle')

        def set_task_state(self, state: str) -> None:
            s = _strings(self._locale)
            if state != self._task_state:
                self._hold_timer.stop()
                self._ring_progress = 0.0
                if state not in ('paused', 'running'):
                    self._gesture.reset()
                self._task_state = state
            if state == 'idle':
                self.setText(s['btn_start'])
                self.setFixedSize(56, 26)
                self.setToolTip('')
            elif state == 'queued':
                self.setText(s['btn_cancel'])
                self.setFixedSize(52, 26)
                self.setToolTip(s['btn_cancel'])
            elif state == 'paused':
                self.setText('▶')
                self.setFixedSize(30, 30)
                self.setToolTip(s['gesture_hint_paused'])
            else:  # running
                self.setText('⏸')
                self.setFixedSize(30, 30)
                self.setToolTip(s['gesture_hint_running'])
            self.update()

        def mousePressEvent(self, event) -> None:
            if event.button() != Qt.MouseButton.LeftButton:
                super().mousePressEvent(event)
                return
            action = self._gesture.on_press(self._task_state)
            self._ring_progress = 0.0
            if action != 'none':
                self._hold_timer.stop()
                self.action_triggered.emit(action)
                self.update()
                return
            if self._task_state in ('running', 'paused', 'queued'):
                self._hold_timer.start()
            self.update()

        def mouseReleaseEvent(self, event) -> None:
            if event.button() != Qt.MouseButton.LeftButton:
                super().mouseReleaseEvent(event)
                return
            self._hold_timer.stop()
            self._ring_progress = 0.0
            if self.rect().contains(event.position().toPoint()):
                action = self._gesture.on_release(self._task_state)
                if action != 'none':
                    self.action_triggered.emit(action)
            else:
                self._gesture.reset()
            self.update()

        def _on_hold_tick(self) -> None:
            progress, action = self._gesture.tick(self._task_state)
            self._ring_progress = progress
            if action != 'none':
                self._hold_timer.stop()
                self._ring_progress = 0.0
                self.action_triggered.emit(action)
            self.update()

        def paintEvent(self, event) -> None:
            super().paintEvent(event)
            if self._ring_progress <= 0.0 or self._task_state not in ('running', 'paused', 'queued'):
                return
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen_color = QColor('#FF453A') if self._ring_progress >= 0.65 else QColor('#FF9F0A')
            pen = QPen(pen_color, 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
            span = int(-round(self._ring_progress * 360.0 * 16.0))
            painter.drawArc(rect, 90 * 16, span)
            painter.end()

    class _FloatingHudPanel(QWidget):
        """Frameless Gemini-on-Mac-style floating panel (no close button; shortcut-only hide)."""

        def __init__(self, controller, parent=None):
            super().__init__(parent)
            self.controller = controller
            self._state = load_panel_state(controller.state_path)
            self._log_buffer = LogRingBuffer(maxlen=50)
            self._window_visible: bool | None = None
            self._win_width = 0
            self._win_height = 0
            self._starting = False
            self._fps = 0.0
            self._drag_offset: QPoint | None = None
            self._shortcut_badge = controller.shortcut_badge()
            self._locale = self._detect_locale()
            self._disposed = False

            self.trigger_rows: list[tuple[object, QWidget]] = []
            self.task_rows: list[tuple[object, QWidget, _TaskGestureButton, QLabel]] = []
            self._trigger_switches: dict[int, QWidget] = {}
            self._task_row_map: dict[int, tuple[object, _TaskGestureButton, QLabel]] = {}
            self._task_gestures: dict[int, TaskActionGestureController] = {}

            self.setWindowTitle('OK-WW HUD')
            self.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setFixedSize(PANEL_WIDTH, PANEL_HEIGHT)

            root_lay = QVBoxLayout(self)
            root_lay.setContentsMargins(0, 0, 0, 0)
            root_lay.setSpacing(0)

            self.card = QFrame(self)
            self.card.setObjectName('floatingHudCard')
            root_lay.addWidget(self.card)

            card_lay = QVBoxLayout(self.card)
            card_lay.setContentsMargins(14, 12, 14, 14)
            card_lay.setSpacing(10)

            s = _strings(self._locale)

            # Top header bar (no × button; drag anywhere on header)
            self.header_bar = QWidget(self.card)
            self.header_bar.setFixedHeight(34)
            header = QHBoxLayout(self.header_bar)
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(6)

            self.expand_button = QPushButton('↗', self.header_bar)
            self.expand_button.setObjectName('hudExpandBtn')
            self.expand_button.setFixedSize(30, 30)
            self.expand_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.expand_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.expand_button.setToolTip(s['expand_tooltip'])
            self.expand_button.clicked.connect(self.controller.open_full_window)
            header.addWidget(self.expand_button)

            self.title_label = QLabel('OK-WW', self.header_bar)
            self.title_label.setObjectName('hudTitleLabel')
            tfont = self.title_label.font()
            tfont.setBold(True)
            tfont.setPointSize(12)
            self.title_label.setFont(tfont)
            header.addWidget(self.title_label)
            header.addStretch(1)

            self.master_toggle_button = QPushButton('▶', self.header_bar)
            self.master_toggle_button.setObjectName('hudMasterBtn')
            self.master_toggle_button.setFixedSize(28, 28)
            self.master_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.master_toggle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.master_toggle_button.clicked.connect(self._on_master_toggle_clicked)
            header.addWidget(self.master_toggle_button)

            self.status_pill = QFrame(self.header_bar)
            self.status_pill.setObjectName('hudStatusPill')
            pill_lay = QHBoxLayout(self.status_pill)
            pill_lay.setContentsMargins(8, 3, 9, 3)
            pill_lay.setSpacing(5)
            self.status_dot = QLabel('●', self.status_pill)
            self.status_dot.setObjectName('hudStatusDot')
            self.status_label = QLabel(s['no_game'], self.status_pill)
            self.status_label.setObjectName('hudStatusLabel')
            pill_lay.addWidget(self.status_dot)
            pill_lay.addWidget(self.status_label)
            header.addWidget(self.status_pill)
            card_lay.addWidget(self.header_bar)

            # Segmented pill switcher: Triggers | Tasks
            self.tab_track = QFrame(self.card)
            self.tab_track.setObjectName('hudTabTrack')
            tab_lay = QHBoxLayout(self.tab_track)
            tab_lay.setContentsMargins(3, 3, 3, 3)
            tab_lay.setSpacing(4)

            self.triggers_tab_btn = QPushButton(s['tab_triggers'], self.tab_track)
            self.triggers_tab_btn.setCheckable(True)
            self.triggers_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.triggers_tab_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.triggers_tab_btn.setProperty('hudTab', True)
            self.triggers_tab_btn.clicked.connect(lambda: self.set_active_tab('triggers'))

            self.tasks_tab_btn = QPushButton(s['tab_tasks'], self.tab_track)
            self.tasks_tab_btn.setCheckable(True)
            self.tasks_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tasks_tab_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.tasks_tab_btn.setProperty('hudTab', True)
            self.tasks_tab_btn.clicked.connect(lambda: self.set_active_tab('tasks'))

            tab_lay.addWidget(self.triggers_tab_btn, 1)
            tab_lay.addWidget(self.tasks_tab_btn, 1)
            card_lay.addWidget(self.tab_track)

            # Middle stacked scrollable task lists
            self.tab_stack = QStackedWidget(self.card)
            self._triggers_container, self._triggers_layout = self._make_scroll_page()
            self._tasks_container, self._tasks_layout = self._make_scroll_page()
            self.tab_stack.addWidget(self._triggers_container)
            self.tab_stack.addWidget(self._tasks_container)
            card_lay.addWidget(self.tab_stack, 1)

            # Bottom rounded log card (~4-5 lines visible)
            self.log_card = QFrame(self.card)
            self.log_card.setObjectName('hudLogCard')
            self.log_card.setFixedHeight(116)
            log_lay = QVBoxLayout(self.log_card)
            log_lay.setContentsMargins(10, 8, 10, 8)
            log_lay.setSpacing(0)

            self.log_view = QPlainTextEdit(self.log_card)
            self.log_view.setObjectName('hudLogView')
            self.log_view.setReadOnly(True)
            self.log_view.setFrameShape(QFrame.Shape.NoFrame)
            self.log_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.log_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            log_font = QFont('SF Mono')
            log_font.setStyleHint(QFont.StyleHint.Monospace)
            log_font.setPointSize(10)
            self.log_view.setFont(log_font)
            log_lay.addWidget(self.log_view)
            card_lay.addWidget(self.log_card)

            self.update_shortcut_hint(self._shortcut_badge)
            self.set_active_tab(self._state.active_tab, persist=False)
            self.apply_theme()
            self._seed_early_logs()
            self.refresh_tasks()
            self.refresh_status()
            self.refresh_master_button()

        def _detect_locale(self) -> str:
            try:
                from src.macos_support.notifications import get_ui_locale_name
                return get_ui_locale_name()
            except Exception:
                return os.environ.get('LANG', 'en_US')

        def _make_scroll_page(self):
            scroll = QScrollArea(self.card)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }')
            body = QWidget(scroll)
            body.setStyleSheet('background: transparent;')
            lay = QVBoxLayout(body)
            lay.setContentsMargins(2, 2, 2, 2)
            lay.setSpacing(6)
            lay.addStretch(1)
            scroll.setWidget(body)
            return scroll, lay

        def _clear_layout_rows(self, layout) -> None:
            while layout.count() > 1:
                item = layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()

        def apply_theme(self) -> None:
            dark = _is_dark_theme()
            bg = 'rgba(28, 28, 32, 0.88)' if dark else 'rgba(248, 248, 250, 0.90)'
            border = 'rgba(255, 255, 255, 0.16)' if dark else 'rgba(0, 0, 0, 0.11)'
            sub_bg = 'rgba(255, 255, 255, 0.08)' if dark else 'rgba(0, 0, 0, 0.05)'
            row_bg = 'rgba(255, 255, 255, 0.06)' if dark else 'rgba(255, 255, 255, 0.72)'
            fg = '#F5F5F7' if dark else '#1D1D1F'
            fg2 = '#AEAEB2' if dark else '#636366'
            log_bg = 'rgba(18, 18, 22, 0.68)' if dark else 'rgba(255, 255, 255, 0.80)'
            tab_on_bg = 'rgba(255, 255, 255, 0.20)' if dark else '#FFFFFF'
            accent = '#0A84FF' if dark else '#007AFF'

            self.setStyleSheet(
                f'QFrame#floatingHudCard {{ background: {bg}; border: 1px solid {border}; border-radius: 20px; }}'
                f'QLabel#hudTitleLabel {{ color: {fg}; background: transparent; }}'
                f'QPushButton#hudExpandBtn, QPushButton#hudMasterBtn {{ background: {sub_bg}; color: {fg}; '
                f'border: 1px solid {border}; border-radius: 14px; font-size: 13px; padding: 0px; }}'
                f'QPushButton#hudExpandBtn:hover, QPushButton#hudMasterBtn:hover {{ background: {tab_on_bg}; }}'
                f'QFrame#hudStatusPill {{ background: {sub_bg}; border: 1px solid {border}; border-radius: 12px; }}'
                f'QLabel#hudStatusLabel {{ color: {fg}; font-size: 11px; background: transparent; }}'
                f'QFrame#hudTabTrack {{ background: {sub_bg}; border: 1px solid {border}; border-radius: 14px; }}'
                f'QPushButton[hudTab="true"] {{ background: transparent; color: {fg2}; border: none; '
                f'border-radius: 11px; padding: 5px 10px; font-size: 12px; font-weight: 600; }}'
                f'QPushButton[hudTab="true"]:checked {{ background: {tab_on_bg}; color: {fg}; }}'
                f'QFrame#hudRow {{ background: {row_bg}; border: 1px solid {border}; border-radius: 12px; }}'
                f'QLabel#hudRowTitle {{ color: {fg}; font-size: 12px; font-weight: 500; background: transparent; }}'
                f'QLabel#hudRowBadge {{ color: {fg2}; font-size: 10px; background: transparent; }}'
                f'QFrame#hudLogCard {{ background: {log_bg}; border: 1px solid {border}; border-radius: 16px; }}'
                f'QPlainTextEdit#hudLogView {{ background: transparent; color: {fg2}; border: none; }}'
                f'QPushButton#hudTaskAction {{ background: {accent}; color: white; border: none; '
                f'border-radius: 13px; font-size: 11px; font-weight: 600; padding: 0 8px; }}'
                f'QPushButton#hudTaskAction[active="true"] {{ background: {sub_bg}; color: {fg}; border: 1px solid {border}; }}'
            )
            self.refresh_status()
            self._rerender_logs()

        def set_active_tab(self, tab: str, *, persist: bool = True) -> None:
            norm = 'tasks' if tab == 'tasks' else 'triggers'
            self._state = FloatingPanelState(x=self._state.x, y=self._state.y, active_tab=norm)
            with QSignalBlocker(self.triggers_tab_btn):
                self.triggers_tab_btn.setChecked(norm == 'triggers')
            with QSignalBlocker(self.tasks_tab_btn):
                self.tasks_tab_btn.setChecked(norm == 'tasks')
            self.tab_stack.setCurrentIndex(1 if norm == 'tasks' else 0)
            if persist:
                save_panel_state(self.controller.state_path, self._state)

        def _executor(self):
            ex = getattr(self.controller.main_window, 'executor', None)
            if ex is not None:
                return ex
            try:
                from ok import og
                return getattr(og, 'executor', None)
            except Exception:
                return None

        def _device_manager(self):
            try:
                from ok import og
                return getattr(og, 'device_manager', None)
            except Exception:
                return None

        def _task_manager(self):
            try:
                from ok import og
                return getattr(og, 'task_manager', None)
            except Exception:
                return None

        def _start_controller(self):
            try:
                from ok import og
                app = getattr(og, 'app', None)
                return getattr(app, 'start_controller', None)
            except Exception:
                return None

        def refresh_tasks(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            executor = self._executor()
            onetime, triggers = _safe_visible_tasks(executor, self._task_manager())
            s = _strings(self._locale)

            # Triggers: update in place when list identity/order is unchanged
            if [id(t) for t, _ in self.trigger_rows] == [id(t) for t in triggers] and triggers:
                for task in triggers:
                    sw = self._trigger_switches.get(id(task))
                    if sw is not None and shiboken6.isValid(sw):
                        with QSignalBlocker(sw):
                            sw.setChecked(bool(getattr(task, 'enabled', False)))
            else:
                self._clear_layout_rows(self._triggers_layout)
                self.trigger_rows.clear()
                self._trigger_switches.clear()
                if not triggers:
                    empty = QLabel(s['empty_triggers'])
                    empty.setObjectName('hudRowBadge')
                    empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._triggers_layout.insertWidget(0, empty)
                else:
                    for task in triggers:
                        row = self._make_trigger_row(task)
                        self._triggers_layout.insertWidget(self._triggers_layout.count() - 1, row)
                        self.trigger_rows.append((task, row))

            # One-time tasks: update in place so _TaskGestureButton double-tap & 2.0s hold survive live refreshes
            has_active_onetime = False
            if [id(t) for t, _, _, _ in self.task_rows] == [id(t) for t in onetime] and onetime:
                for task, _row, btn, badge in self.task_rows:
                    state = _safe_task_state(task, executor)
                    if state != 'idle':
                        has_active_onetime = True
                    badge_text = (
                        s['status_running'] if state == 'running'
                        else s['status_paused'] if state == 'paused'
                        else s['status_queued'] if state == 'queued'
                        else ''
                    )
                    badge.setText(badge_text)
                    badge.setVisible(bool(badge_text))
                    want_active = state != 'idle'
                    if bool(btn.property('active')) != want_active:
                        btn.setProperty('active', want_active)
                        btn.style().unpolish(btn)
                        btn.style().polish(btn)
                    btn.set_task_state(state)
            else:
                self._clear_layout_rows(self._tasks_layout)
                self.task_rows.clear()
                self._task_row_map.clear()
                if not onetime:
                    empty = QLabel(s['empty_tasks'])
                    empty.setObjectName('hudRowBadge')
                    empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._tasks_layout.insertWidget(0, empty)
                else:
                    for task in onetime:
                        state = _safe_task_state(task, executor)
                        if state != 'idle':
                            has_active_onetime = True
                        row, btn, badge = self._make_onetime_row(task, state, s)
                        self._tasks_layout.insertWidget(self._tasks_layout.count() - 1, row)
                        self.task_rows.append((task, row, btn, badge))
                        self._task_row_map[id(task)] = (task, btn, badge)

            base_tasks_label = s['tab_tasks']
            self.tasks_tab_btn.setText(f'{base_tasks_label} •' if has_active_onetime else base_tasks_label)

        def _make_trigger_row(self, task) -> QFrame:
            row = QFrame()
            row.setObjectName('hudRow')
            row.setFixedHeight(44)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(10, 6, 10, 6)
            lay.setSpacing(8)

            icon = _safe_task_icon(task, is_trigger=True)
            if icon is not None:
                icon_lbl = QLabel()
                icon_lbl.setPixmap(icon.pixmap(QSize(18, 18)))
                icon_lbl.setFixedSize(20, 20)
                lay.addWidget(icon_lbl)

            title = QLabel(_safe_task_name(task))
            title.setObjectName('hudRowTitle')
            title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            lay.addWidget(title, 1)

            if _KitSwitch is not None:
                sw = _KitSwitch(row)
            else:
                sw = QCheckBox(row)
            with QSignalBlocker(sw):
                sw.setChecked(bool(getattr(task, 'enabled', False)))
            sw.toggled.connect(lambda checked, t=task: self._on_trigger_toggled(t, bool(checked)))
            lay.addWidget(sw)
            self._trigger_switches[id(task)] = sw
            return row

        def _make_onetime_row(self, task, state: str, s: dict[str, str]):
            row = QFrame()
            row.setObjectName('hudRow')
            row.setFixedHeight(46)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(10, 6, 8, 6)
            lay.setSpacing(8)

            icon = _safe_task_icon(task, is_trigger=False)
            if icon is not None:
                icon_lbl = QLabel()
                icon_lbl.setPixmap(icon.pixmap(QSize(18, 18)))
                icon_lbl.setFixedSize(20, 20)
                lay.addWidget(icon_lbl)

            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(1)
            title = QLabel(_safe_task_name(task))
            title.setObjectName('hudRowTitle')
            text_col.addWidget(title)

            badge = QLabel('')
            badge.setObjectName('hudRowBadge')
            badge_text = (
                s['status_running'] if state == 'running'
                else s['status_paused'] if state == 'paused'
                else s['status_queued'] if state == 'queued'
                else ''
            )
            badge.setText(badge_text)
            badge.setVisible(bool(badge_text))
            text_col.addWidget(badge)
            lay.addLayout(text_col, 1)

            gesture = self._task_gestures.setdefault(id(task), TaskActionGestureController())
            btn = _TaskGestureButton(self._locale, row, gesture=gesture)
            btn.setObjectName('hudTaskAction')
            btn.setProperty('active', state != 'idle')
            btn.set_task_state(state)
            btn.action_triggered.connect(lambda act, t=task: self._on_task_action(t, act))
            lay.addWidget(btn)
            return row, btn, badge

        def _on_trigger_toggled(self, task, enabled: bool) -> None:
            from ok.ui.qt.tasks.tasks_page import set_trigger_enabled
            set_trigger_enabled(task, bool(enabled))
            executor = self._executor()
            dm = self._device_manager()
            dev = dm.get_preferred_device() if dm is not None else None
            connected = bool(dev and dev.get('connected')) or (self._window_visible is True and self._win_width > 0)
            paused = bool(getattr(executor, 'paused', True)) if executor is not None else True
            if should_auto_unpause_on_trigger(bool(enabled), paused, connected):
                sc = self._start_controller()
                if sc is not None and callable(getattr(sc, 'start', None)):
                    sc.start()
            self.refresh_master_button()

        def _on_task_action(self, task, action: str) -> None:
            from ok.ui.qt.tasks.tasks_page import start_task, stop_task
            if action == 'start':
                needs_alert = bool(
                    getattr(task, 'first_run_alert', None)
                    and not (getattr(task, 'config', None) or {}).get('_first_run_alert')
                )
                if needs_alert:
                    self.controller.open_full_window()
                    parent = self.controller.main_window
                else:
                    parent = self
                start_task(task, parent)
            elif action == 'pause':
                pause_fn = getattr(task, 'pause', None)
                if callable(pause_fn):
                    pause_fn()
            elif action == 'resume':
                unpause_fn = getattr(task, 'unpause', None)
                if callable(unpause_fn):
                    unpause_fn()
            elif action == 'stop':
                stop_task(task)
            self.refresh_tasks()
            self.refresh_master_button()

        def _on_master_toggle_clicked(self) -> None:
            executor = self._executor()
            dm = self._device_manager()
            state, _msg = _compute_master_button_state(executor, dm, self._starting)
            if state == 'disabled':
                return
            sc = self._start_controller()
            if state == 'cancel':
                if sc is not None and callable(getattr(sc, 'cancel_start', None)):
                    sc.cancel_start()
            elif state == 'pause':
                if executor is not None and callable(getattr(executor, 'pause', None)):
                    executor.pause()
            elif state == 'start':
                if sc is not None and callable(getattr(sc, 'start', None)):
                    sc.start()
            self.refresh_master_button()

        def refresh_master_button(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            s = _strings(self._locale)
            state, msg = _compute_master_button_state(self._executor(), self._device_manager(), self._starting)
            if state == 'cancel':
                self.master_toggle_button.setText('■')
                self.master_toggle_button.setEnabled(True)
                self.master_toggle_button.setToolTip(s['master_cancel'])
            elif state == 'pause':
                self.master_toggle_button.setText('⏸')
                self.master_toggle_button.setEnabled(True)
                self.master_toggle_button.setToolTip(s['master_pause'])
            elif state == 'disabled':
                self.master_toggle_button.setText('▶')
                self.master_toggle_button.setEnabled(False)
                self.master_toggle_button.setToolTip(msg)
            else:
                self.master_toggle_button.setText('▶')
                self.master_toggle_button.setEnabled(True)
                self.master_toggle_button.setToolTip(s['master_start'])

        def refresh_status(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            snap = compute_game_status(
                self._device_manager(),
                window_visible=self._window_visible,
                width=self._win_width,
                height=self._win_height,
                starting=self._starting,
                fps=self._fps,
                locale=self._locale,
            )
            self.status_label.setText(snap.label)
            self.status_pill.setToolTip(snap.tooltip)
            dark = _is_dark_theme()
            dot_color = (
                ('#30D158' if dark else '#1B873F') if snap.tone == 'success'
                else ('#FF9F0A' if dark else '#B86B00') if snap.tone == 'warning'
                else ('#8E8E93' if dark else '#8E8E93')
            )
            self.status_dot.setStyleSheet(f'color: {dot_color}; font-size: 10px; background: transparent;')

        def update_window_event(self, visible, _x=0, _y=0, width=0, height=0, *_rest) -> None:
            self._window_visible = bool(visible)
            if width:
                self._win_width = int(width)
            if height:
                self._win_height = int(height)
            self.refresh_status()

        def update_fps(self, fps_val) -> None:
            try:
                self._fps = float(fps_val)
            except Exception:
                return
            self.refresh_status()

        def update_starting(self, done, _error=None, _seconds_left=0) -> None:
            self._starting = not bool(done)
            self.refresh_status()
            self.refresh_master_button()

        def update_shortcut_hint(self, badge: str) -> None:
            self._shortcut_badge = str(badge or '')
            s = _strings(self._locale)
            if self._shortcut_badge:
                placeholder = s['log_placeholder'].format(badge=self._shortcut_badge)
            else:
                placeholder = s['log_placeholder_nobadge']
            self.log_view.setPlaceholderText(placeholder)

        def _seed_early_logs(self) -> None:
            try:
                from src.macos_support import get_recent_macos_logs
                for lvl, msg in get_recent_macos_logs():
                    self._log_buffer.append(lvl, msg)
            except Exception:
                pass
            self._rerender_logs()

        def _append_entry_to_view(self, entry: LogEntry) -> None:
            dark = _is_dark_theme()
            if entry.level >= logging.ERROR:
                color = '#FF453A' if dark else '#D70015'
            elif entry.level >= logging.WARNING:
                color = '#FF9F0A' if dark else '#B86B00'
            else:
                color = '#E5E5EA' if dark else '#3A3A3C'
            sb = self.log_view.verticalScrollBar()
            at_bottom = sb.value() >= max(0, sb.maximum() - 4)
            cursor = self.log_view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            if self.log_view.document().characterCount() > 1:
                cursor.insertBlock()
            time_fmt = QTextCharFormat()
            time_fmt.setForeground(QColor('#8E8E93'))
            cursor.insertText(f'{entry.time_str}  ', time_fmt)
            msg_fmt = QTextCharFormat()
            msg_fmt.setForeground(QColor(color))
            cursor.insertText(entry.message, msg_fmt)
            if at_bottom:
                sb.setValue(sb.maximum())

        def _rerender_logs(self) -> None:
            self.log_view.clear()
            for entry in self._log_buffer.entries():
                self._append_entry_to_view(entry)

        def append_log(self, levelno: int, message: str) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            entry = self._log_buffer.append(levelno, message)
            if entry is not None:
                self._append_entry_to_view(entry)

        def _restore_clamped_position(self) -> None:
            screen = self.screen() or QApplication.primaryScreen()
            if screen is None:
                return
            geo = screen.availableGeometry()
            tx, ty = clamp_panel_position(
                self._state.x,
                self._state.y,
                self.width(),
                self.height(),
                (geo.x(), geo.y(), geo.width(), geo.height()),
            )
            self.move(tx, ty)

        def _persist_position(self) -> None:
            pos = self.pos()
            self._state = FloatingPanelState(x=pos.x(), y=pos.y(), active_tab=self._state.active_tab)
            save_panel_state(self.controller.state_path, self._state)

        def show_floating(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            self._restore_clamped_position()
            self.refresh_tasks()
            self.refresh_status()
            self.refresh_master_button()
            self.show()
            configure_macos_floating_panel(
                self,
                dark=_is_dark_theme(),
                corner_radius=PANEL_CORNER_RADIUS,
                order_front=True,
            )

        def hide_floating(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            self._persist_position()
            hide_macos_floating_panel(self)
            self.hide()

        def toggle_floating(self) -> None:
            if self.isVisible():
                self.hide_floating()
            else:
                self.show_floating()

        def mousePressEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:
            if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
                self.move(event.globalPosition().toPoint() - self._drag_offset)
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:
            if self._drag_offset is not None:
                self._drag_offset = None
                self._persist_position()
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def dispose(self) -> None:
            if self._disposed:
                return
            self._disposed = True
            self._persist_position()
            for _task, _row, btn, _badge in self.task_rows:
                try:
                    btn._hold_timer.stop()
                except Exception:
                    pass
            self.hide()

    class _FloatingHudController(QObject):
        """Coordinates ``FloatingHudPanel``, ``MainWindow``, ``Accessory``/``Regular`` policy, and global hotkey."""

        _toggle_requested = Signal()

        def __init__(self, main_window, *, state_path=None):
            super().__init__(None)
            self.main_window = main_window
            self.state_path = panel_state_path(state_path) if state_path is None else Path(state_path)
            self._connected_signals: list[tuple[object, object]] = []
            self._disposed = False
            self.panel = _FloatingHudPanel(self)
            self._toggle_requested.connect(self.toggle_floating_panel, Qt.ConnectionType.QueuedConnection)
            self._connect_events()
            self.sync_shortcut_from_config()

        def _configured_shortcut_name(self) -> str:
            gc = getattr(self.main_window, 'global_config', None)
            if gc is None:
                try:
                    from ok import og
                    gc = getattr(og, 'global_config', None)
                except Exception:
                    gc = None
            if gc is not None and callable(getattr(gc, 'get_config', None)):
                try:
                    mac_cfg = gc.get_config('macOS Config') or {}
                    return str(mac_cfg.get('Floating Panel Shortcut', 'Option+Space') or 'Option+Space')
                except Exception:
                    pass
            return 'Option+Space'

        def shortcut_badge(self) -> str:
            return shortcut_badge(self._configured_shortcut_name())

        def sync_shortcut_from_config(self) -> None:
            from src.macos_support import register_macos_shortcut, unregister_macos_shortcut
            name = self._configured_shortcut_name()
            resolved = resolve_shortcut_preset(name)
            badge = resolved[2] if resolved is not None else ''
            self.panel.update_shortcut_hint(badge)
            if resolved is None:
                unregister_macos_shortcut(SHORTCUT_NAME)
                return
            keycode, modifiers, _badge = resolved
            register_macos_shortcut(SHORTCUT_NAME, keycode, modifiers, self._on_hotkey_fired)

        def _on_hotkey_fired(self) -> None:
            if self._disposed or not shiboken6.isValid(self):
                return
            self._toggle_requested.emit()

        def _connect(self, sig, slot) -> None:
            if sig is not None and hasattr(sig, 'connect'):
                try:
                    sig.connect(slot)
                    self._connected_signals.append((sig, slot))
                except Exception:
                    pass

        def _connect_events(self) -> None:
            try:
                from ok.core.events import communicate
                self._connect(getattr(communicate, 'log', None), self._on_log)
                self._connect(getattr(communicate, 'window', None), self._on_window)
                self._connect(getattr(communicate, 'fps', None), self._on_fps)
                self._connect(getattr(communicate, 'task', None), self._on_task)
                self._connect(getattr(communicate, 'task_done', None), self._on_task)
                self._connect(getattr(communicate, 'executor_paused', None), self._on_executor_paused)
                self._connect(getattr(communicate, 'starting_emulator', None), self._on_starting)
                self._connect(getattr(communicate, 'task_list_updated', None), self._on_task)
                self._connect(getattr(communicate, 'global_config', None), self._on_global_config)
            except Exception:
                pass
            theme_obj = _theme_obj()
            if theme_obj is not None and hasattr(theme_obj, 'changed'):
                self._connect(theme_obj.changed, self._on_theme_changed)

        def _on_log(self, levelno, message) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.append_log(levelno, message)

        def _on_window(self, *args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.update_window_event(*args)

        def _on_fps(self, fps_val) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.update_fps(fps_val)

        def _on_task(self, *_args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.refresh_tasks()
                self.panel.refresh_master_button()

        def _on_executor_paused(self, *_args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.refresh_master_button()

        def _on_starting(self, *args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.update_starting(*args)

        def _on_global_config(self, *_args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.sync_shortcut_from_config()

        def _on_theme_changed(self, *_args) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.apply_theme()
                if self.panel.isVisible():
                    configure_macos_floating_panel(
                        self.panel,
                        dark=_is_dark_theme(),
                        corner_radius=PANEL_CORNER_RADIUS,
                        order_front=False,
                    )

        def enter_floating_mode_on_launch(self) -> None:
            set_macos_activation_policy(accessory=True)
            self.panel.show_floating()

        def open_full_window(self) -> None:
            set_macos_activation_policy(accessory=False)
            try:
                import AppKit
                ns_app = AppKit.NSApplication.sharedApplication()
                if ns_app is not None and hasattr(ns_app, 'activateIgnoringOtherApps_'):
                    ns_app.activateIgnoringOtherApps_(True)
            except Exception:
                pass
            mw = self.main_window
            if mw is None:
                return
            try:
                if not shiboken6.isValid(mw):
                    return
            except TypeError:
                pass
            if hasattr(mw, 'isMinimized') and mw.isMinimized():
                mw.showNormal()
            mw.show()
            bring = getattr(mw, 'bring_to_front', None)
            if callable(bring):
                bring()
            else:
                mw.raise_()
                mw.activateWindow()

        def on_full_window_hidden(self) -> None:
            set_macos_activation_policy(accessory=True)

        def toggle_floating_panel(self) -> None:
            if not self._disposed and shiboken6.isValid(self.panel):
                self.panel.toggle_floating()

        def dispose(self) -> None:
            if self._disposed:
                return
            self._disposed = True
            try:
                from src.macos_support import unregister_macos_shortcut
                unregister_macos_shortcut(SHORTCUT_NAME)
            except Exception:
                pass
            for sig, slot in self._connected_signals:
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass
            self._connected_signals.clear()
            if shiboken6.isValid(self.panel):
                self.panel.dispose()
                self.panel.deleteLater()

    return _FloatingHudPanel, _FloatingHudController


_QT_CLASSES = None


def _get_qt_classes():
    global _QT_CLASSES
    if _QT_CLASSES is None:
        _QT_CLASSES = _build_qt_classes()
    return _QT_CLASSES


def install_floating_hud(main_window, *, state_path=None):
    """Create and attach the floating HUD controller for ``main_window``."""
    _panel_cls, ctrl_cls = _get_qt_classes()
    return ctrl_cls(main_window, state_path=state_path)

