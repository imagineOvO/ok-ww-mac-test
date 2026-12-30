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

PANEL_WIDTH = 380
PANEL_HEIGHT = 420
PANEL_CORNER_RADIUS = 20.0
DEFAULT_INSET = 24
SHORTCUT_NAME = 'floating_hud_toggle'

MAC_KEYCODE_MAP: dict[str, int] = {
    'A': 0x00, 'S': 0x01, 'D': 0x02, 'F': 0x03, 'H': 0x04, 'G': 0x05, 'Z': 0x06,
    'X': 0x07, 'C': 0x08, 'V': 0x09, 'B': 0x0B, 'Q': 0x0C, 'W': 0x0D, 'E': 0x0E,
    'R': 0x0F, 'Y': 0x10, 'T': 0x11, 'O': 0x1F, 'U': 0x20, 'I': 0x22, 'P': 0x23,
    'L': 0x25, 'J': 0x26, 'K': 0x28, 'N': 0x2D, 'M': 0x2E,
    '1': 0x12, '2': 0x13, '3': 0x14, '4': 0x15, '6': 0x16, '5': 0x17, '9': 0x19,
    '7': 0x1A, '8': 0x1C, '0': 0x1D,
    'F1': 0x7A, 'F2': 0x78, 'F3': 0x63, 'F4': 0x76, 'F5': 0x60, 'F6': 0x61,
    'F7': 0x62, 'F8': 0x64, 'F9': 0x65, 'F10': 0x6D, 'F11': 0x67, 'F12': 0x6F,
    'F13': 0x69, 'F14': 0x6B, 'F15': 0x71, 'F16': 0x6A, 'F17': 0x40, 'F18': 0x4F,
    'F19': 0x50, 'F20': 0x5A,
    'Space': 0x31, 'Tab': 0x30, 'Return': 0x24, 'Backquote': 0x32,
    'Minus': 0x1B, 'Equal': 0x18, 'LeftBracket': 0x21, 'RightBracket': 0x1E,
    'Backslash': 0x2A, 'Semicolon': 0x29, 'Quote': 0x27, 'Comma': 0x2B,
    'Period': 0x2F, 'Slash': 0x2C, 'Delete': 0x33, 'ForwardDelete': 0x75,
    'Home': 0x73, 'PageUp': 0x74, 'End': 0x77, 'PageDown': 0x79,
    'Left': 0x7B, 'Right': 0x7C, 'Down': 0x7D, 'Up': 0x7E,
}
_MAC_KEYCODE_TO_KEY_NAME: dict[int, str] = {kc: name for name, kc in MAC_KEYCODE_MAP.items()}
_MODIFIER_HARDWARE_KEYCODES = frozenset({0x36, 0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F})
_FUNCTION_KEYS = frozenset(f'F{i}' for i in range(1, 21))

_MOD_CANON_ORDER = ('control', 'option', 'command', 'shift')
_MOD_ALIASES: dict[str, str] = {
    'ctrl': 'control', 'control': 'control', '⌃': 'control',
    'option': 'option', 'opt': 'option', 'alt': 'option', '⌥': 'option',
    'cmd': 'command', 'command': 'command', 'meta': 'command', 'super': 'command', '⌘': 'command',
    'shift': 'shift', '⇧': 'shift',
}
_MOD_GLYPHS: dict[str, str] = {
    'control': '⌃', 'option': '⌥', 'command': '⌘', 'shift': '⇧',
}
_MOD_CANON_LABELS: dict[str, str] = {
    'control': 'Ctrl', 'option': 'Option', 'command': 'Cmd', 'shift': 'Shift',
}
_KEY_ALIASES: dict[str, str] = {name.lower(): name for name in MAC_KEYCODE_MAP}
_KEY_ALIASES.update({
    ' ': 'Space',
    'enter': 'Return',
    'grave': 'Backquote',
    '`': 'Backquote',
    '~': 'Backquote',
    '-': 'Minus',
    '=': 'Equal',
    'equals': 'Equal',
    '[': 'LeftBracket',
    ']': 'RightBracket',
    '\\': 'Backslash',
    ';': 'Semicolon',
    "'": 'Quote',
    ',': 'Comma',
    '.': 'Period',
    '/': 'Slash',
    'backspace': 'Delete',
    'del': 'ForwardDelete',
    'pgup': 'PageUp',
    'pgdn': 'PageDown',
})
_KEY_GLYPHS: dict[str, str] = {
    'Backquote': '`',
    'Minus': '-',
    'Equal': '=',
    'LeftBracket': '[',
    'RightBracket': ']',
    'Backslash': '\\',
    'Semicolon': ';',
    'Quote': "'",
    'Comma': ',',
    'Period': '.',
    'Slash': '/',
    'Delete': '⌫',
    'ForwardDelete': '⌦',
    'Return': '↩',
    'Tab': '⇥',
    'Left': '←',
    'Right': '→',
    'Up': '↑',
    'Down': '↓',
}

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


def format_shortcut_canonical(modifiers, key_name: str) -> str:
    """Format modifiers + canonical key name (e.g. ``('command', 'shift'), 'O'`` -> ``'Cmd+Shift+O'``)."""
    mod_set = {_MOD_ALIASES.get(str(m).strip().lower(), '') for m in (modifiers or ())}
    mod_parts = [_MOD_CANON_LABELS[m] for m in _MOD_CANON_ORDER if m in mod_set]
    canon_key = _KEY_ALIASES.get(str(key_name or '').strip().lower(), str(key_name or '').strip())
    return '+'.join((*mod_parts, canon_key)) if canon_key else '+'.join(mod_parts)


def parse_macos_shortcut(raw: str | None) -> tuple[int, tuple[str, ...], str] | None:
    """Parse any valid macOS shortcut string to ``(mac_keycode, mods_tuple, glyph_badge)`` or ``None``."""
    text = str(raw or '').strip()
    if not text or text.lower() in ('disabled', 'none'):
        return None
    parts = [p.strip() for p in text.split('+') if p.strip()]
    if not parts:
        return None
    mods: set[str] = set()
    key_name: str | None = None
    for token in parts:
        low = token.lower()
        if low in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[low])
            continue
        if low in ('esc', 'escape'):
            return None
        resolved_key = _KEY_ALIASES.get(low)
        if resolved_key is None or key_name is not None:
            return None
        key_name = resolved_key
    if key_name is None:
        return None
    if not mods and key_name not in _FUNCTION_KEYS:
        return None
    ordered_mods = tuple(m for m in _MOD_CANON_ORDER if m in mods)
    badge = ''.join(_MOD_GLYPHS[m] for m in ordered_mods) + _KEY_GLYPHS.get(key_name, key_name)
    return (MAC_KEYCODE_MAP[key_name], ordered_mods, badge)


def qt_key_event_to_shortcut(
    qt_key,
    qt_modifiers,
    *,
    native_vk: int | None = None,
    is_darwin: bool | None = None,
) -> str | None:
    """Convert a Qt key event into a canonical macOS shortcut string, or ``None`` if invalid."""
    import sys
    from PySide6.QtCore import Qt

    def _ei(val) -> int:
        return int(val.value) if hasattr(val, 'value') else int(val)

    darwin = (sys.platform == 'darwin') if is_darwin is None else bool(is_darwin)
    mods_val = _ei(qt_modifiers or 0)
    key_val = _ei(qt_key or 0)

    if key_val == _ei(Qt.Key.Key_Escape):
        return None
    mod_only_keys = {
        _ei(Qt.Key.Key_Control), _ei(Qt.Key.Key_Shift), _ei(Qt.Key.Key_Alt),
        _ei(Qt.Key.Key_Meta), _ei(Qt.Key.Key_AltGr), _ei(Qt.Key.Key_CapsLock),
        _ei(Qt.Key.Key_Super_L), _ei(Qt.Key.Key_Super_R),
    }
    if key_val in mod_only_keys:
        return None

    key_name: str | None = None
    if darwin and native_vk is not None:
        vk = int(native_vk)
        if vk == 0x35 or vk in _MODIFIER_HARDWARE_KEYCODES:
            return None
        key_name = _MAC_KEYCODE_TO_KEY_NAME.get(vk)

    if key_name is None:
        if _ei(Qt.Key.Key_A) <= key_val <= _ei(Qt.Key.Key_Z):
            key_name = chr(key_val)
        elif _ei(Qt.Key.Key_0) <= key_val <= _ei(Qt.Key.Key_9):
            key_name = chr(key_val)
        elif _ei(Qt.Key.Key_F1) <= key_val <= _ei(Qt.Key.Key_F20):
            key_name = f'F{key_val - _ei(Qt.Key.Key_F1) + 1}'
        else:
            special_qt_keys = {
                _ei(Qt.Key.Key_Space): 'Space',
                _ei(Qt.Key.Key_Tab): 'Tab',
                _ei(Qt.Key.Key_Return): 'Return',
                _ei(Qt.Key.Key_Enter): 'Return',
                _ei(Qt.Key.Key_QuoteLeft): 'Backquote',
                _ei(Qt.Key.Key_AsciiTilde): 'Backquote',
                _ei(Qt.Key.Key_Minus): 'Minus',
                _ei(Qt.Key.Key_Underscore): 'Minus',
                _ei(Qt.Key.Key_Equal): 'Equal',
                _ei(Qt.Key.Key_Plus): 'Equal',
                _ei(Qt.Key.Key_BracketLeft): 'LeftBracket',
                _ei(Qt.Key.Key_BraceLeft): 'LeftBracket',
                _ei(Qt.Key.Key_BracketRight): 'RightBracket',
                _ei(Qt.Key.Key_BraceRight): 'RightBracket',
                _ei(Qt.Key.Key_Backslash): 'Backslash',
                _ei(Qt.Key.Key_Bar): 'Backslash',
                _ei(Qt.Key.Key_Semicolon): 'Semicolon',
                _ei(Qt.Key.Key_Colon): 'Semicolon',
                _ei(Qt.Key.Key_Apostrophe): 'Quote',
                _ei(Qt.Key.Key_QuoteDbl): 'Quote',
                _ei(Qt.Key.Key_Comma): 'Comma',
                _ei(Qt.Key.Key_Less): 'Comma',
                _ei(Qt.Key.Key_Period): 'Period',
                _ei(Qt.Key.Key_Greater): 'Period',
                _ei(Qt.Key.Key_Slash): 'Slash',
                _ei(Qt.Key.Key_Question): 'Slash',
                _ei(Qt.Key.Key_Backspace): 'Delete',
                _ei(Qt.Key.Key_Delete): 'ForwardDelete',
                _ei(Qt.Key.Key_Home): 'Home',
                _ei(Qt.Key.Key_PageUp): 'PageUp',
                _ei(Qt.Key.Key_End): 'End',
                _ei(Qt.Key.Key_PageDown): 'PageDown',
                _ei(Qt.Key.Key_Left): 'Left',
                _ei(Qt.Key.Key_Right): 'Right',
                _ei(Qt.Key.Key_Down): 'Down',
                _ei(Qt.Key.Key_Up): 'Up',
            }
            key_name = special_qt_keys.get(key_val)

    if key_name is None:
        return None

    swap_ctrl_meta = darwin
    if darwin:
        try:
            from PySide6.QtCore import QCoreApplication
            if QCoreApplication.testAttribute(Qt.ApplicationAttribute.AA_MacDontSwapCtrlAndMeta):
                swap_ctrl_meta = False
        except Exception:
            pass

    mods: list[str] = []
    if swap_ctrl_meta:
        if mods_val & _ei(Qt.KeyboardModifier.MetaModifier):
            mods.append('control')
        if mods_val & _ei(Qt.KeyboardModifier.AltModifier):
            mods.append('option')
        if mods_val & _ei(Qt.KeyboardModifier.ControlModifier):
            mods.append('command')
        if mods_val & _ei(Qt.KeyboardModifier.ShiftModifier):
            mods.append('shift')
    else:
        if mods_val & _ei(Qt.KeyboardModifier.ControlModifier):
            mods.append('control')
        if mods_val & _ei(Qt.KeyboardModifier.AltModifier):
            mods.append('option')
        if mods_val & _ei(Qt.KeyboardModifier.MetaModifier):
            mods.append('command')
        if mods_val & _ei(Qt.KeyboardModifier.ShiftModifier):
            mods.append('shift')

    canonical = format_shortcut_canonical(mods, key_name)
    return canonical if parse_macos_shortcut(canonical) is not None else None


def resolve_shortcut_preset(name: str | None) -> tuple[int, tuple[str, ...], str] | None:
    """Resolve a configured shortcut string to ``(mac_keycode, modifiers, badge)`` or ``None``."""
    if name is None:
        return SHORTCUT_PRESETS['Option+Space']
    raw = str(name).strip()
    if raw.lower() in ('', 'disabled', 'none'):
        return None
    if raw in SHORTCUT_PRESETS:
        return SHORTCUT_PRESETS[raw]
    return parse_macos_shortcut(raw)


def shortcut_badge(name: str | None) -> str:
    """Return the compact display glyph badge (e.g. ``⌥Space``) for a shortcut string."""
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


_ACTIVE_CONTROLLER = None


def get_active_floating_controller():
    """Return the currently installed ``_FloatingHudController`` instance, if any."""
    return _ACTIVE_CONTROLLER


def pause_active_floating_shortcut() -> None:
    """Temporarily unregister the global floating-panel shortcut while recording a new combo."""
    try:
        from src.macos_support import unregister_macos_shortcut
        unregister_macos_shortcut(SHORTCUT_NAME)
    except Exception:
        pass


def sync_active_floating_shortcut() -> bool:
    """Re-read the configured floating-panel shortcut and hot-swap it live without restarting."""
    ctrl = _ACTIVE_CONTROLLER
    if ctrl is None:
        return False
    try:
        import shiboken6
        if not shiboken6.isValid(ctrl):
            return False
    except Exception:
        pass
    if getattr(ctrl, '_disposed', False):
        return False
    ctrl.sync_shortcut_from_config()
    return True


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
    from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
    import shiboken6

    try:
        from ok.ui.qt.kit.switch import Switch as _KitSwitch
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

    class _ElidedLabel(QLabel):
        """Single-line label that elides overflow with ellipsis so rows never widen the scroll area."""

        def __init__(self, text: str = '', parent=None):
            super().__init__(text, parent)
            self.setMinimumWidth(0)
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self._full_text = str(text or '')

        def setText(self, text: str) -> None:
            self._full_text = str(text or '')
            super().setText(self._full_text)
            self.update()

        def minimumSizeHint(self) -> QSize:
            return QSize(0, super().minimumSizeHint().height())

        def sizeHint(self) -> QSize:
            sh = super().sizeHint()
            return QSize(min(180, sh.width()), sh.height())

        def paintEvent(self, _event) -> None:
            rect = self.contentsRect()
            fm = QFontMetrics(self.font())
            elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, max(0, rect.width()))
            tip = self._full_text if elided != self._full_text else ''
            if self.toolTip() != tip:
                self.setToolTip(tip)
            painter = QPainter(self)
            painter.setFont(self.font())
            self.style().drawItemText(
                painter,
                rect,
                int(self.alignment() | Qt.AlignmentFlag.AlignVCenter),
                self.palette(),
                self.isEnabled(),
                elided,
                self.foregroundRole(),
            )
            painter.end()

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
                self.setFixedSize(58, 26)
                self.setToolTip('')
            elif state == 'queued':
                self.setText(s['btn_cancel'])
                self.setFixedSize(54, 26)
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
            self._window_visible: bool | None = None
            self._win_width = 0
            self._win_height = 0
            self._starting = False
            self._fps = 0.0
            self._drag_offset: QPoint | None = None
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

            self.set_active_tab(self._state.active_tab, persist=False)
            self.apply_theme()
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
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }')
            body = QWidget(scroll)
            body.setMinimumWidth(0)
            body.setStyleSheet('background: transparent;')
            lay = QVBoxLayout(body)
            lay.setContentsMargins(0, 2, 4, 2)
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
            tab_on_bg = 'rgba(255, 255, 255, 0.20)' if dark else '#FFFFFF'
            accent = '#0A84FF' if dark else '#007AFF'
            sb_thumb = 'rgba(255, 255, 255, 0.28)' if dark else 'rgba(0, 0, 0, 0.22)'
            sb_hover = 'rgba(255, 255, 255, 0.48)' if dark else 'rgba(0, 0, 0, 0.38)'
            sb_press = 'rgba(255, 255, 255, 0.62)' if dark else 'rgba(0, 0, 0, 0.52)'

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
                f'QPushButton#hudTaskAction {{ background: {accent}; color: white; border: none; '
                f'border-radius: 13px; font-size: 11px; font-weight: 600; padding: 0 8px; }}'
                f'QPushButton#hudTaskAction[active="true"] {{ background: {sub_bg}; color: {fg}; border: 1px solid {border}; }}'
                f'QScrollBar:vertical {{ background: transparent; width: 7px; margin: 4px 1px; border: none; }}'
                f'QScrollBar::handle:vertical {{ background: {sb_thumb}; border-radius: 3px; min-height: 28px; border: none; }}'
                f'QScrollBar::handle:vertical:hover {{ background: {sb_hover}; }}'
                f'QScrollBar::handle:vertical:pressed {{ background: {sb_press}; }}'
                f'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; width: 0px; background: none; border: none; }}'
                f'QScrollBar::up-arrow:vertical, QScrollBar::down-arrow:vertical {{ width: 0px; height: 0px; background: none; border: none; }}'
                f'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; border: none; }}'
                f'QScrollBar:horizontal {{ height: 0px; width: 0px; background: none; border: none; }}'
            )
            self.refresh_status()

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
            row.setMinimumWidth(0)
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(10, 6, 10, 6)
            lay.setSpacing(8)

            icon = _safe_task_icon(task, is_trigger=True)
            if icon is not None:
                icon_lbl = QLabel()
                icon_lbl.setPixmap(icon.pixmap(QSize(18, 18)))
                icon_lbl.setFixedSize(20, 20)
                lay.addWidget(icon_lbl)

            title = _ElidedLabel(_safe_task_name(task), row)
            title.setObjectName('hudRowTitle')
            lay.addWidget(title, 1)

            enabled = bool(getattr(task, 'enabled', False))
            if _KitSwitch is not None:
                sw = _KitSwitch(enabled, row)
            else:
                sw = QCheckBox(row)
                sw.setChecked(enabled)
            sw.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            with QSignalBlocker(sw):
                sw.setChecked(enabled)
            sw.toggled.connect(lambda checked, t=task: self._on_trigger_toggled(t, bool(checked)))
            lay.addWidget(sw, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._trigger_switches[id(task)] = sw
            return row

        def _make_onetime_row(self, task, state: str, s: dict[str, str]):
            row = QFrame()
            row.setObjectName('hudRow')
            row.setFixedHeight(46)
            row.setMinimumWidth(0)
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
            title = _ElidedLabel(_safe_task_name(task), row)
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
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.setProperty('active', state != 'idle')
            btn.set_task_state(state)
            btn.action_triggered.connect(lambda act, t=task: self._on_task_action(t, act))
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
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
            try:
                hide_macos_floating_panel(self)
            except Exception:
                pass
            self.hide()
            try:
                self.close()
            except Exception:
                pass

    class _FloatingHudController(QObject):
        """Coordinates ``FloatingHudPanel``, ``MainWindow``, ``Accessory``/``Regular`` policy, and global hotkey."""

        _toggle_requested = Signal()

        def __init__(self, main_window, *, state_path=None):
            global _ACTIVE_CONTROLLER
            super().__init__(None)
            self.main_window = main_window
            self.state_path = panel_state_path(state_path) if state_path is None else Path(state_path)
            self._connected_signals: list[tuple[object, object]] = []
            self._disposed = False
            self.panel = _FloatingHudPanel(self)
            self._toggle_requested.connect(self.toggle_floating_panel, Qt.ConnectionType.QueuedConnection)
            self._connect_events()
            _ACTIVE_CONTROLLER = self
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
                    raw = mac_cfg.get('Floating Panel Shortcut', 'Option+Space')
                    return 'Option+Space' if raw is None else str(raw)
                except Exception:
                    pass
            return 'Option+Space'

        def shortcut_badge(self) -> str:
            return shortcut_badge(self._configured_shortcut_name())

        def sync_shortcut_from_config(self) -> None:
            from src.macos_support import register_macos_shortcut, unregister_macos_shortcut
            name = self._configured_shortcut_name()
            resolved = resolve_shortcut_preset(name)
            unregister_macos_shortcut(SHORTCUT_NAME)
            if resolved is not None:
                keycode, modifiers, _badge = resolved
                register_macos_shortcut(SHORTCUT_NAME, keycode, modifiers, self._on_hotkey_fired)
            tray_ctrl = getattr(self.main_window, '_macos_tray_controller', None)
            if tray_ctrl is not None and callable(getattr(tray_ctrl, 'rebuild', None)):
                try:
                    tray_ctrl.rebuild()
                except Exception:
                    pass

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

        def _is_main_window_visible(self) -> bool:
            mw = self.main_window
            if mw is None:
                return False
            try:
                if not shiboken6.isValid(mw):
                    return False
            except TypeError:
                pass
            try:
                return bool(mw.isVisible())
            except Exception:
                return False

        def enter_floating_mode_on_launch(self) -> None:
            if self._is_main_window_visible():
                self.main_window.hide()
            set_macos_activation_policy(accessory=False)
            self.panel.show_floating()

        def switch_to_floating_window(self) -> None:
            if self._disposed or not shiboken6.isValid(self.panel):
                return
            if self._is_main_window_visible():
                self.main_window.hide()
            set_macos_activation_policy(accessory=False)
            self.panel.show_floating()

        def open_full_window(self) -> None:
            if not self._disposed and shiboken6.isValid(self.panel) and self.panel.isVisible():
                self.panel.hide_floating()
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
            set_macos_activation_policy(accessory=False)

        def toggle_floating_panel(self) -> None:
            if self._disposed or not shiboken6.isValid(self.panel):
                return
            if self.panel.isVisible():
                self.panel.hide_floating()
            elif self._is_main_window_visible():
                self.switch_to_floating_window()
            else:
                set_macos_activation_policy(accessory=False)
                self.panel.show_floating()

        def dispose(self) -> None:
            global _ACTIVE_CONTROLLER
            if self._disposed:
                return
            self._disposed = True
            if _ACTIVE_CONTROLLER is self:
                _ACTIVE_CONTROLLER = None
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

