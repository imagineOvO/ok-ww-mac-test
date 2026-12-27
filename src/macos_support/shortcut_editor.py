"""Live macOS global shortcut recorder editor for Settings (hot-swaps without restart)."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QWidget

from ok.ui.qt.tasks.config_editors import ConfigEditor
from src.macos_support.floating_panel import (
    pause_active_floating_shortcut,
    qt_key_event_to_shortcut,
    shortcut_badge,
    sync_active_floating_shortcut,
)

_STRINGS = {
    'en': {
        'disabled': 'Disabled',
        'recording': 'Press shortcut…',
        'need_mod': 'Add ⌘ / ⌥ / ⌃ / ⇧',
        'tooltip': 'Click and press any shortcut (Esc to cancel, Backspace to disable)',
        'clear_tooltip': 'Disable',
    },
    'zh_TW': {
        'disabled': '已停用',
        'recording': '請按下快捷鍵…',
        'need_mod': '請搭配 ⌘ / ⌥ / ⌃ / ⇧',
        'tooltip': '點擊後按下任意快捷鍵（Esc 取消，Backspace 停用）',
        'clear_tooltip': '停用',
    },
    'zh_CN': {
        'disabled': '已禁用',
        'recording': '请按下快捷键…',
        'need_mod': '请搭配 ⌘ / ⌥ / ⌃ / ⇧',
        'tooltip': '点击后按下任意快捷键（Esc 取消，Backspace 禁用）',
        'clear_tooltip': '禁用',
    },
}

_MOD_GLYPHS = {
    'control': '⌃',
    'option': '⌥',
    'command': '⌘',
    'shift': '⇧',
}


def _locale_key() -> str:
    try:
        from src.macos_support.notifications import get_ui_locale_name
        loc = str(get_ui_locale_name() or '').lower()
    except Exception:
        loc = str(os.environ.get('LANG', 'en_US')).lower()
    if any(tag in loc for tag in ('tw', 'hk', 'hant')):
        return 'zh_TW'
    if 'zh' in loc or 'cn' in loc:
        return 'zh_CN'
    return 'en'


def _strings() -> dict[str, str]:
    return _STRINGS[_locale_key()]


def _enum_int(val) -> int:
    return int(val.value) if hasattr(val, 'value') else int(val)


def _mods_value(event) -> int:
    return _enum_int(event.modifiers())


def _modifier_preview(mods_val: int, *, is_darwin: bool | None = None) -> str:
    darwin = (sys.platform == 'darwin') if is_darwin is None else bool(is_darwin)
    swap_ctrl_meta = darwin
    if darwin:
        try:
            from PySide6.QtCore import QCoreApplication
            if QCoreApplication.testAttribute(Qt.ApplicationAttribute.AA_MacDontSwapCtrlAndMeta):
                swap_ctrl_meta = False
        except Exception:
            pass
    parts: list[str] = []
    if swap_ctrl_meta:
        if mods_val & _enum_int(Qt.KeyboardModifier.MetaModifier):
            parts.append(_MOD_GLYPHS['control'])
        if mods_val & _enum_int(Qt.KeyboardModifier.AltModifier):
            parts.append(_MOD_GLYPHS['option'])
        if mods_val & _enum_int(Qt.KeyboardModifier.ControlModifier):
            parts.append(_MOD_GLYPHS['command'])
        if mods_val & _enum_int(Qt.KeyboardModifier.ShiftModifier):
            parts.append(_MOD_GLYPHS['shift'])
    else:
        if mods_val & _enum_int(Qt.KeyboardModifier.ControlModifier):
            parts.append(_MOD_GLYPHS['control'])
        if mods_val & _enum_int(Qt.KeyboardModifier.AltModifier):
            parts.append(_MOD_GLYPHS['option'])
        if mods_val & _enum_int(Qt.KeyboardModifier.MetaModifier):
            parts.append(_MOD_GLYPHS['command'])
        if mods_val & _enum_int(Qt.KeyboardModifier.ShiftModifier):
            parts.append(_MOD_GLYPHS['shift'])
    return ''.join(parts)


def _is_disabled_value(raw) -> bool:
    return str(raw or '').strip().lower() in ('', 'disabled', 'none')


class ShortcutRecorderEditor(ConfigEditor):
    """Settings row letting users record any macOS shortcut and hot-swap it live."""

    def __init__(self, config_desc, config, key: str):
        self._recording = False
        s = _strings()

        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.recorder_button = QPushButton(holder)
        self.recorder_button.setObjectName('macShortcutRecorder')
        self.recorder_button.setMinimumWidth(140)
        self.recorder_button.setFixedHeight(28)
        self.recorder_button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.recorder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recorder_button.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.recorder_button.setToolTip(s['tooltip'])
        self.recorder_button.setProperty('recording', False)
        self.recorder_button.clicked.connect(self._on_recorder_clicked)

        self.clear_button = QPushButton('✕', holder)
        self.clear_button.setObjectName('macShortcutClear')
        self.clear_button.setFixedSize(QSize(26, 26))
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clear_button.setToolTip(s['clear_tooltip'])
        self.clear_button.clicked.connect(self._on_clear_clicked)

        lay.addWidget(self.recorder_button)
        lay.addWidget(self.clear_button)

        super().__init__(config_desc, config, key, holder)
        self.recorder_button.installEventFilter(self)
        self._refresh_display()

    def _display_text_for(self, raw) -> str:
        s = _strings()
        if _is_disabled_value(raw):
            return s['disabled']
        badge = shortcut_badge(str(raw))
        return badge if badge else s['disabled']

    def _set_recording_style(self, active: bool) -> None:
        self.recorder_button.setProperty('recording', bool(active))
        self.recorder_button.style().unpolish(self.recorder_button)
        self.recorder_button.style().polish(self.recorder_button)

    def _refresh_display(self) -> None:
        raw = self.config.get(self.key)
        self.recorder_button.setText(self._display_text_for(raw))
        self.clear_button.setEnabled(not _is_disabled_value(raw))
        self._set_recording_style(self._recording)

    def _on_recorder_clicked(self) -> None:
        if self._recording:
            self.cancel_recording()
        else:
            self.start_recording()

    def start_recording(self) -> None:
        self._recording = True
        pause_active_floating_shortcut()
        s = _strings()
        self.recorder_button.setText(s['recording'])
        self._set_recording_style(True)
        self.recorder_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def cancel_recording(self) -> None:
        if not self._recording:
            return
        self._recording = False
        self._refresh_display()
        sync_active_floating_shortcut()

    def _commit_shortcut(self, value: str) -> None:
        self._recording = False
        self.update_config(value)
        self._refresh_display()
        sync_active_floating_shortcut()

    def _on_clear_clicked(self) -> None:
        self._commit_shortcut('Disabled')

    def update_value(self) -> None:
        self._recording = False
        self._refresh_display()
        sync_active_floating_shortcut()

    def _handle_key_press(self, event) -> bool:
        key_val = _enum_int(event.key())
        mods_val = _mods_value(event)
        s = _strings()

        if key_val == _enum_int(Qt.Key.Key_Escape):
            self.cancel_recording()
            return True

        no_mods = (mods_val & (
            _enum_int(Qt.KeyboardModifier.ControlModifier)
            | _enum_int(Qt.KeyboardModifier.AltModifier)
            | _enum_int(Qt.KeyboardModifier.MetaModifier)
            | _enum_int(Qt.KeyboardModifier.ShiftModifier)
        )) == 0
        if no_mods and key_val in (_enum_int(Qt.Key.Key_Backspace), _enum_int(Qt.Key.Key_Delete)):
            self._commit_shortcut('Disabled')
            return True

        mod_only_keys = {
            _enum_int(Qt.Key.Key_Control), _enum_int(Qt.Key.Key_Shift), _enum_int(Qt.Key.Key_Alt),
            _enum_int(Qt.Key.Key_Meta), _enum_int(Qt.Key.Key_AltGr), _enum_int(Qt.Key.Key_CapsLock),
            _enum_int(Qt.Key.Key_Super_L), _enum_int(Qt.Key.Key_Super_R),
        }
        if key_val in mod_only_keys:
            preview = _modifier_preview(mods_val)
            self.recorder_button.setText(f'{preview}…' if preview else s['recording'])
            return True

        native_vk = None
        if hasattr(event, 'nativeVirtualKey'):
            try:
                raw_vk = event.nativeVirtualKey()
                if raw_vk is not None:
                    raw_vk_int = int(raw_vk)
                    if raw_vk_int != 0:
                        native_vk = raw_vk_int
                    else:
                        # On macOS kVK_ANSI_A is 0x00, which collides with Qt's
                        # default 0 on synthetic QKeyEvents. Only trust vk=0
                        # when the event carries real native OS key metadata.
                        has_scan = bool(hasattr(event, 'nativeScanCode') and int(event.nativeScanCode() or 0) != 0)
                        has_mods = bool(hasattr(event, 'nativeModifiers') and int(event.nativeModifiers() or 0) != 0)
                        is_spont = bool(callable(getattr(event, 'spontaneous', None)) and event.spontaneous())
                        if has_scan or has_mods or is_spont:
                            native_vk = 0
            except Exception:
                native_vk = None

        canonical = qt_key_event_to_shortcut(key_val, mods_val, native_vk=native_vk)
        if canonical is None:
            self.recorder_button.setText(s['need_mod'])
            return True

        self._commit_shortcut(canonical)
        return True

    def eventFilter(self, obj, event) -> bool:
        if obj is self.recorder_button and self._recording:
            etype = event.type()
            if etype == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if etype == QEvent.Type.KeyPress:
                if self._handle_key_press(event):
                    event.accept()
                    return True
            if etype == QEvent.Type.FocusOut:
                self.cancel_recording()
                return False
        return super().eventFilter(obj, event)
