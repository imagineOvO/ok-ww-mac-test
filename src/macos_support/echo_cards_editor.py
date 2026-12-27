"""Inline 5-card Echo Set builder editor for OK-WW's macOS Qt Settings tab."""

from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import Any

from src.echo_builder.catalog import (
    boss_groups_for_sonata,
    echo_display_name,
    list_sonata_sets,
    sonata_display_name,
    sonata_icon_path,
)
from src.echo_builder.glossary import main_stat_display_name, substat_display_name
from src.echo_builder.models import (
    BuildCheckpoint,
    MainStatId,
    SlotStatus,
    SubstatId,
    default_main_stat_for_cost,
    normalize_echo_cards,
    parse_echo_cards,
    valid_main_stats_for_cost,
)
from src.echo_builder.planner import (
    clear_slot_checkpoint,
    reconcile_checkpoint,
    reset_all_checkpoints,
)

# ---------------------------------------------------------------------------
# Pure-Python helpers (zero Qt imports; unit-testable headlessly)
# ---------------------------------------------------------------------------


def _is_zh_tw(locale: str) -> bool:
    loc = str(locale or '').lower()
    return 'tw' in loc or 'hk' in loc or 'hant' in loc


def _is_zh_cn(locale: str) -> bool:
    loc = str(locale or '').lower()
    return ('cn' in loc or 'zh' in loc) and not _is_zh_tw(loc)


def _ui_text(en: str, zh_tw: str, zh_cn: str, locale: str) -> str:
    if _is_zh_tw(locale):
        return zh_tw
    if _is_zh_cn(locale):
        return zh_cn
    return en


def _detect_locale() -> str:
    try:
        from ok.ui.qt.common.config import cfg
        loc = cfg.get(cfg.language)
        if loc is not None and hasattr(loc, 'value'):
            val = loc.value
            return val.name() if hasattr(val, 'name') else str(val)
    except Exception:
        pass
    return os.environ.get('LANG', 'en_US')


def _resolve_data_dir(task: Any = None) -> Path:
    if task is not None and callable(getattr(task, '_get_data_dir', None)):
        try:
            return Path(task._get_data_dir())
        except Exception:
            pass
    return Path(os.environ.get('OK_WW_DATA_DIR') or '.') / 'configs' / 'echo_builder'


def update_card_field(cards: list[dict], slot_index: int, field: str, value: Any) -> list[dict]:
    """Return a normalized 5-card list with a single card field updated."""
    normalized = normalize_echo_cards(cards)
    if not (0 <= slot_index < 5):
        return normalized
    entry = dict(normalized[slot_index])
    entry[field] = value
    if field == 'cost':
        cost = int(value) if int(value) in (4, 3, 1) else entry['cost']
        entry['cost'] = cost
        allowed = [m.value for m in valid_main_stats_for_cost(cost)]
        if entry.get('main_stat') not in allowed:
            entry['main_stat'] = default_main_stat_for_cost(cost).value
        if cost != 4:
            entry['boss_4c'] = 'Any'
    normalized[slot_index] = entry
    return normalize_echo_cards(normalized)


def apply_substats_to_all_cards(cards: list[dict], substats: list[str] | tuple[str, ...]) -> list[dict]:
    """Copy a substat selection across all 5 cards without touching core farming targets."""
    normalized = normalize_echo_cards(cards)
    copied = list(substats)
    updated = []
    for entry in normalized:
        item = dict(entry)
        item['useful_substats'] = copied
        updated.append(item)
    return normalize_echo_cards(updated)


def sync_cards_and_checkpoint(data_dir: Path | str, cards: list[dict]) -> BuildCheckpoint:
    """Reconcile checkpoint.json against the normalized 5-card list."""
    return reconcile_checkpoint(data_dir, parse_echo_cards(cards))


def checkpoint_summary_text(cp: BuildCheckpoint, locale: str = 'en_US') -> str:
    done = sum(1 for s in cp.slots[:5] if s.status == SlotStatus.COMPLETED)
    return _ui_text(
        f'Checkpoint: {done} / 5 completed',
        f'進度：{done} / 5 已完成',
        f'进度：{done} / 5 已完成',
        locale,
    )


def slot_badge_text(cp: BuildCheckpoint, slot_index: int, locale: str = 'en_US') -> str:
    slot = cp.slots[slot_index] if 0 <= slot_index < len(cp.slots) else None
    if cp.in_progress_echo is not None and cp.in_progress_echo.slot_index == slot_index:
        lvl = cp.in_progress_echo.level
        return _ui_text(f'In Progress +{lvl}', f'強化中 +{lvl}', f'强化中 +{lvl}', locale)
    if slot is None or slot.status == SlotStatus.PENDING:
        return _ui_text('Pending', '待刷取', '待刷取', locale)
    if slot.status == SlotStatus.SKIPPED:
        return _ui_text('Skipped', '已跳過', '已跳过', locale)
    name = echo_display_name(slot.echo_name, locale) if slot.echo_name else ''
    if name:
        return _ui_text(f'Completed · {name}', f'已完成 · {name}', f'已完成 · {name}', locale)
    return _ui_text('Completed', '已完成', '已完成', locale)


def effective_min_note(card: dict, min_useful: int, locale: str = 'en_US') -> str:
    subs = card.get('useful_substats') or []
    count = len(subs)
    target = max(1, min(5, int(min_useful or 3)))
    if count == 0:
        return _ui_text(
            '0 selected: match set & main stat only',
            '未勾選 (0)：僅比對套裝與主屬性',
            '未勾选 (0)：仅比对套装与主属性',
            locale,
        )
    if count < target:
        return _ui_text(
            f'Target clamped to {count} (fewer than {target} checked)',
            f'目標自動下調為 {count} 條（少於 {target} 條）',
            f'目标自动下调为 {count} 条（少于 {target} 条）',
            locale,
        )
    return ''


# ---------------------------------------------------------------------------
# Qt Editor Widget (lazy PySide6 imports)
# ---------------------------------------------------------------------------


def _build_qt_editor_class():
    from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSizePolicy,
        QVBoxLayout,
        QWidget,
    )

    from ok.ui.qt.kit.layout import FlowLayout

    def _is_dark() -> bool:
        try:
            theme_mod = importlib.import_module('ok.ui.qt.kit.theme')
            theme_obj = getattr(theme_mod, 'theme', theme_mod)
            return bool(theme_obj.is_dark())
        except Exception:
            return False

    class _EchoSlotCard(QFrame):
        def __init__(self, slot_index: int, locale: str, on_change, on_apply_all, on_clear, parent=None):
            super().__init__(parent)
            self.slot_index = slot_index
            self.locale = locale
            self._on_change = on_change
            self._on_apply_all = on_apply_all
            self._on_clear = on_clear
            self._all_controls: list[QWidget] = []

            self.setObjectName(f'echoSlotCard{slot_index}')
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

            root = QVBoxLayout(self)
            root.setContentsMargins(12, 10, 12, 10)
            root.setSpacing(8)

            # Header row
            header = QHBoxLayout()
            header.setSpacing(8)
            title = QLabel(_ui_text(f'Card {slot_index + 1}', f'聲骸卡 {slot_index + 1}', f'声骸卡 {slot_index + 1}', locale))
            font = title.font()
            font.setBold(True)
            title.setFont(font)
            header.addWidget(title)

            self.cost_combo = QComboBox()
            for cost_val in (4, 3, 1):
                self.cost_combo.addItem(f'{cost_val}C', cost_val)
            self.cost_combo.setFixedWidth(64)
            self.cost_combo.currentIndexChanged.connect(self._emit_cost)
            header.addWidget(self.cost_combo)

            header.addStretch(1)

            self.status_pill = QLabel()
            self.status_pill.setObjectName('echoSlotBadge')
            self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header.addWidget(self.status_pill)

            self.clear_btn = QPushButton(_ui_text('Clear', '清除', '清除', locale))
            self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.clear_btn.setFlat(True)
            self.clear_btn.clicked.connect(lambda: self._on_clear(self.slot_index))
            self.clear_btn.hide()
            header.addWidget(self.clear_btn)

            self.skip_checkbox = QCheckBox(_ui_text('Skip', '跳過', '跳过', locale))
            self.skip_checkbox.toggled.connect(lambda checked: self._on_change(self.slot_index, 'skipped', bool(checked)))
            header.addWidget(self.skip_checkbox)
            root.addLayout(header)

            # Body row: Left (44%) = Echo Set + 4C Echo, Right (56%) = Main Stat + Substats
            body = QHBoxLayout()
            body.setSpacing(14)

            left_col = QVBoxLayout()
            left_col.setSpacing(6)
            left_col.addWidget(self._caption(_ui_text('Echo Set', '套裝', '套装', locale)))
            self.sonata_combo = QComboBox()
            self.sonata_combo.setIconSize(QSize(22, 22))
            self.sonata_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.sonata_combo.setMinimumContentsLength(10)
            for info in list_sonata_sets():
                icon_path = sonata_icon_path(info.canonical_en)
                icon = QIcon(icon_path) if icon_path else QIcon()
                self.sonata_combo.addItem(icon, sonata_display_name(info.canonical_en, locale), info.canonical_en)
            self.sonata_combo.currentIndexChanged.connect(self._emit_sonata)
            left_col.addWidget(self.sonata_combo)

            self.boss_label = self._caption(_ui_text('4C Echo', '4C 聲骸', '4C 声骸', locale))
            left_col.addWidget(self.boss_label)
            self.boss_combo = QComboBox()
            self.boss_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.boss_combo.setMinimumContentsLength(10)
            self.boss_combo.currentIndexChanged.connect(self._emit_boss)
            left_col.addWidget(self.boss_combo)
            left_col.addStretch(1)

            right_col = QVBoxLayout()
            right_col.setSpacing(6)
            right_col.addWidget(self._caption(_ui_text('Main Stat', '主屬性', '主属性', locale)))
            self.main_stat_combo = QComboBox()
            self.main_stat_combo.currentIndexChanged.connect(self._emit_main_stat)
            right_col.addWidget(self.main_stat_combo)

            sub_header = QHBoxLayout()
            sub_header.setSpacing(6)
            sub_header.addWidget(self._caption(_ui_text('Useful Substats', '有效副詞條', '有效副词条', locale)))
            sub_header.addStretch(1)
            self.apply_all_btn = QPushButton(
                _ui_text('Apply to all 5', '套用至全部 5 張', '应用至全部 5 张', locale)
            )
            self.apply_all_btn.setFlat(True)
            self.apply_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.apply_all_btn.clicked.connect(lambda: self._on_apply_all(self.selected_substats()))
            sub_header.addWidget(self.apply_all_btn)
            right_col.addLayout(sub_header)

            self.effective_note = QLabel('')
            self.effective_note.setWordWrap(True)
            self.effective_note.hide()
            right_col.addWidget(self.effective_note)

            chips_holder = QWidget()
            chips_layout = FlowLayout(chips_holder, spacing=4)
            chips_layout.setContentsMargins(0, 0, 0, 0)
            self.substat_buttons: dict[SubstatId, QPushButton] = {}
            for sid in SubstatId:
                btn = QPushButton(substat_display_name(sid, locale))
                btn.setCheckable(True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setProperty('substatChip', True)
                btn.toggled.connect(self._emit_substats)
                chips_layout.addWidget(btn)
                self.substat_buttons[sid] = btn
            right_col.addWidget(chips_holder)

            body.addLayout(left_col, 44)
            body.addLayout(right_col, 56)
            root.addLayout(body)

            self._all_controls = [
                self.cost_combo,
                self.sonata_combo,
                self.boss_combo,
                self.main_stat_combo,
                self.skip_checkbox,
                self.clear_btn,
                self.apply_all_btn,
                *self.substat_buttons.values(),
            ]
            self.apply_theme()

        @staticmethod
        def _caption(text: str) -> QLabel:
            lbl = QLabel(text)
            f = lbl.font()
            f.setPointSize(max(10, f.pointSize() - 1))
            lbl.setFont(f)
            return lbl

        def apply_theme(self) -> None:
            dark = _is_dark()
            bg = 'rgba(255,255,255,0.06)' if dark else 'rgba(0,0,0,0.03)'
            border = 'rgba(255,255,255,0.12)' if dark else 'rgba(0,0,0,0.09)'
            chip_bg = 'rgba(255,255,255,0.08)' if dark else 'rgba(0,0,0,0.05)'
            chip_fg = '#E5E7EB' if dark else '#1F2937'
            chip_on_bg = '#0A84FF' if dark else '#007AFF'
            note_fg = '#FBBF24' if dark else '#B45309'
            link_fg = '#60A5FA' if dark else '#0066CC'
            self.setStyleSheet(
                f'QFrame#{self.objectName()} {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}'
                f'QPushButton[substatChip="true"] {{ background: {chip_bg}; color: {chip_fg}; '
                f'border: 1px solid {border}; border-radius: 6px; padding: 2px 7px; font-size: 11px; }}'
                f'QPushButton[substatChip="true"]:checked {{ background: {chip_on_bg}; color: white; border-color: {chip_on_bg}; }}'
            )
            self.effective_note.setStyleSheet(f'color: {note_fg}; font-size: 11px;')
            self.apply_all_btn.setStyleSheet(f'color: {link_fg}; font-size: 11px; padding: 0 2px;')
            self.clear_btn.setStyleSheet(f'color: {link_fg}; font-size: 11px; padding: 0 4px;')

        def _populate_bosses(self, sonata_set: str, current_boss: str) -> None:
            with QSignalBlocker(self.boss_combo):
                self.boss_combo.clear()
                matching, others = boss_groups_for_sonata(sonata_set)
                self.boss_combo.addItem(echo_display_name('Any', self.locale), 'Any')
                for b in matching:
                    self.boss_combo.addItem(echo_display_name(b, self.locale), b)
                if others:
                    self.boss_combo.insertSeparator(self.boss_combo.count())
                    for b in others:
                        self.boss_combo.addItem(echo_display_name(b, self.locale), b)
                idx = self.boss_combo.findData(current_boss)
                self.boss_combo.setCurrentIndex(idx if idx >= 0 else 0)

        def _populate_main_stats(self, cost: int, current_main: str) -> None:
            with QSignalBlocker(self.main_stat_combo):
                self.main_stat_combo.clear()
                for ms in valid_main_stats_for_cost(cost):
                    self.main_stat_combo.addItem(main_stat_display_name(ms, self.locale), ms.value)
                idx = self.main_stat_combo.findData(current_main)
                self.main_stat_combo.setCurrentIndex(idx if idx >= 0 else 0)

        def load_card(self, card: dict, min_useful: int) -> None:
            cost = int(card.get('cost', 4))
            sonata = str(card.get('sonata_set', 'Celestial Light'))
            boss = str(card.get('boss_4c', 'Any'))
            main_stat = str(card.get('main_stat', MainStatId.CRIT_RATE.value))
            selected = set(card.get('useful_substats') or [])
            skipped = bool(card.get('skipped', False))

            with QSignalBlocker(self.cost_combo):
                idx = self.cost_combo.findData(cost)
                self.cost_combo.setCurrentIndex(idx if idx >= 0 else 0)

            with QSignalBlocker(self.sonata_combo):
                idx = self.sonata_combo.findData(sonata)
                self.sonata_combo.setCurrentIndex(idx if idx >= 0 else 0)

            self._populate_bosses(sonata, boss)
            is_4c = cost == 4
            self.boss_label.setVisible(is_4c)
            self.boss_combo.setVisible(is_4c)

            self._populate_main_stats(cost, main_stat)

            with QSignalBlocker(self.skip_checkbox):
                self.skip_checkbox.setChecked(skipped)

            for sid, btn in self.substat_buttons.items():
                with QSignalBlocker(btn):
                    btn.setChecked(sid.value in selected)

            note = effective_min_note(card, min_useful, self.locale)
            self.effective_note.setText(note)
            self.effective_note.setVisible(bool(note))

        def update_checkpoint_badge(self, cp: BuildCheckpoint) -> None:
            text = slot_badge_text(cp, self.slot_index, self.locale)
            self.status_pill.setText(text)
            slot = cp.slots[self.slot_index]
            in_prog = cp.in_progress_echo is not None and cp.in_progress_echo.slot_index == self.slot_index
            dark = _is_dark()
            if in_prog:
                bg, fg = ('rgba(245,158,11,0.24)', '#FCD34D') if dark else ('rgba(245,158,11,0.16)', '#92400E')
            elif slot.status == SlotStatus.COMPLETED:
                bg, fg = ('rgba(16,185,129,0.24)', '#6EE7B7') if dark else ('rgba(16,185,129,0.15)', '#065F46')
            elif slot.status == SlotStatus.SKIPPED:
                bg, fg = ('rgba(107,114,128,0.24)', '#D1D5DB') if dark else ('rgba(107,114,128,0.14)', '#4B5563')
            else:
                bg, fg = ('rgba(107,114,128,0.16)', '#9CA3AF') if dark else ('rgba(107,114,128,0.10)', '#6B7280')
            self.status_pill.setStyleSheet(
                f'background: {bg}; color: {fg}; border-radius: 9px; padding: 2px 8px; font-size: 11px;'
            )
            self.clear_btn.setVisible(in_prog or slot.status == SlotStatus.COMPLETED)

        def set_controls_enabled(self, enabled: bool) -> None:
            for ctrl in self._all_controls:
                ctrl.setEnabled(enabled)

        def selected_substats(self) -> list[str]:
            return [sid.value for sid, btn in self.substat_buttons.items() if btn.isChecked()]

        def _emit_cost(self) -> None:
            data = self.cost_combo.currentData()
            if data is not None:
                self._on_change(self.slot_index, 'cost', int(data))

        def _emit_sonata(self) -> None:
            self._on_change(self.slot_index, 'sonata_set', str(self.sonata_combo.currentData()))

        def _emit_boss(self) -> None:
            data = self.boss_combo.currentData()
            if data is not None:
                self._on_change(self.slot_index, 'boss_4c', str(data))

        def _emit_main_stat(self) -> None:
            data = self.main_stat_combo.currentData()
            if data is not None:
                self._on_change(self.slot_index, 'main_stat', str(data))

        def _emit_substats(self, _checked: bool) -> None:
            self._on_change(self.slot_index, 'useful_substats', self.selected_substats())

    class _EchoCardsEditor(QWidget):
        """Inline 5-card editor matching ok-script ConfigForm's editor contract."""

        value_changed = Signal(object)

        def __init__(self, config_desc, config, key, task=None, parent=None):
            super().__init__(parent)
            self.config_desc = config_desc
            self.config = config
            self.key = key
            self.task = task
            self.locale = _detect_locale()
            self._syncing = False
            self._comm_connected = False
            self._theme_connected = False

            outer = QVBoxLayout(self)
            outer.setContentsMargins(10, 8, 10, 10)
            outer.setSpacing(8)

            top_bar = QHBoxLayout()
            top_bar.setSpacing(8)
            self.summary_label = QLabel()
            sfont = self.summary_label.font()
            sfont.setBold(True)
            self.summary_label.setFont(sfont)
            top_bar.addWidget(self.summary_label)
            top_bar.addStretch(1)
            self.reset_all_btn = QPushButton(
                _ui_text('Reset All Checkpoints', '重置全部進度', '重置全部进度', self.locale)
            )
            self.reset_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.reset_all_btn.clicked.connect(self._on_reset_all_checkpoints)
            top_bar.addWidget(self.reset_all_btn)
            outer.addLayout(top_bar)

            self.slot_cards: list[_EchoSlotCard] = []
            for i in range(5):
                card = _EchoSlotCard(
                    slot_index=i,
                    locale=self.locale,
                    on_change=self._on_card_field_changed,
                    on_apply_all=self._on_apply_substats_all,
                    on_clear=self._on_clear_slot,
                    parent=self,
                )
                self.slot_cards.append(card)
                outer.addWidget(card)

            self.update_value()
            self._connect_signals()

        def _connect_signals(self) -> None:
            try:
                from ok.core.events import communicate
                communicate.task.connect(self._on_task_event)
                self._comm_connected = True
            except Exception:
                pass
            try:
                theme_mod = importlib.import_module('ok.ui.qt.kit.theme')
                theme_obj = getattr(theme_mod, 'theme', theme_mod)
                if hasattr(theme_obj, 'changed'):
                    theme_obj.changed.connect(self._on_theme_changed)
                    self._theme_connected = True
            except Exception:
                pass
            if self._comm_connected or self._theme_connected:
                self.destroyed.connect(self._disconnect_signals)

        def _disconnect_signals(self, *_args) -> None:
            if self._comm_connected:
                self._comm_connected = False
                try:
                    from ok.core.events import communicate
                    communicate.task.disconnect(self._on_task_event)
                except Exception:
                    pass
            if self._theme_connected:
                self._theme_connected = False
                try:
                    theme_mod = importlib.import_module('ok.ui.qt.kit.theme')
                    theme_obj = getattr(theme_mod, 'theme', theme_mod)
                    if hasattr(theme_obj, 'changed'):
                        theme_obj.changed.disconnect(self._on_theme_changed)
                except Exception:
                    pass

        def _on_theme_changed(self, *_args) -> None:
            try:
                import shiboken6
                if not shiboken6.isValid(self):
                    return
            except Exception:
                pass
            for card in self.slot_cards:
                card.apply_theme()
            self.refresh_from_checkpoint()

        def _on_task_event(self, task_obj) -> None:
            try:
                import shiboken6
                if not shiboken6.isValid(self):
                    return
            except Exception:
                pass
            if task_obj is None or task_obj is self.task:
                self.refresh_from_checkpoint()

        def set_first(self, _first: bool) -> None:
            pass

        def set_indent(self, _indent: bool) -> None:
            pass

        def _min_useful(self) -> int:
            try:
                return int(self.config.get('Min Useful Substats', 3) or 3)
            except Exception:
                return 3

        def _data_dir(self) -> Path:
            return _resolve_data_dir(self.task)

        def _commit_cards(self, cards: list[dict]) -> None:
            self.config[self.key] = cards
            cp = sync_cards_and_checkpoint(self._data_dir(), cards)
            self._render(cards, cp)
            self.value_changed.emit(cards)

        def _on_card_field_changed(self, slot_index: int, field: str, value: Any) -> None:
            if self._syncing:
                return
            cards = update_card_field(self.config.get(self.key) or [], slot_index, field, value)
            self._commit_cards(cards)

        def _on_apply_substats_all(self, substats: list[str]) -> None:
            if self._syncing:
                return
            cards = apply_substats_to_all_cards(self.config.get(self.key) or [], substats)
            self._commit_cards(cards)

        def _on_clear_slot(self, slot_index: int) -> None:
            cards = normalize_echo_cards(self.config.get(self.key) or [])
            cp = clear_slot_checkpoint(self._data_dir(), parse_echo_cards(cards), slot_index)
            self._render(cards, cp)

        def _on_reset_all_checkpoints(self) -> None:
            cards = normalize_echo_cards(self.config.get(self.key) or [])
            cp = reset_all_checkpoints(self._data_dir(), parse_echo_cards(cards))
            self._render(cards, cp)

        def _render(self, cards: list[dict], cp: BuildCheckpoint) -> None:
            self._syncing = True
            try:
                min_useful = self._min_useful()
                running = bool(getattr(self.task, 'running', False))
                self.summary_label.setText(checkpoint_summary_text(cp, self.locale))
                self.reset_all_btn.setEnabled(not running)
                for idx, widget in enumerate(self.slot_cards):
                    widget.load_card(cards[idx], min_useful)
                    widget.update_checkpoint_badge(cp)
                    widget.set_controls_enabled(not running)
            finally:
                self._syncing = False

        def refresh_from_checkpoint(self) -> None:
            cards = normalize_echo_cards(self.config.get(self.key) or [])
            cp = sync_cards_and_checkpoint(self._data_dir(), cards)
            self._render(cards, cp)

        def update_value(self) -> None:
            cards = normalize_echo_cards(self.config.get(self.key) or [])
            cp = sync_cards_and_checkpoint(self._data_dir(), cards)
            self._render(cards, cp)

        def showEvent(self, event) -> None:
            super().showEvent(event)
            self.refresh_from_checkpoint()

    return _EchoCardsEditor


_ECHO_CARDS_EDITOR_CLS = None


def EchoCardsEditor(config_desc, config, key, task=None, parent=None):
    """Instantiate the inline 5-card Qt editor (lazily imports PySide6)."""
    global _ECHO_CARDS_EDITOR_CLS
    if _ECHO_CARDS_EDITOR_CLS is None:
        _ECHO_CARDS_EDITOR_CLS = _build_qt_editor_class()
    return _ECHO_CARDS_EDITOR_CLS(config_desc, config, key, task=task, parent=parent)
