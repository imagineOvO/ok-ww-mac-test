"""5-card Echo slot planner and atomic, thread-safe checkpoint persistence."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from src.echo_builder.catalog import get_sonata_info
from src.echo_builder.glossary import (
    is_nightmare_only_sonata,
    match_echo_name,
    match_sonata_name,
)
from src.echo_builder.models import (
    BuildCheckpoint,
    EchoCandidate,
    EchoCardSpec,
    InProgressEcho,
    MainStatId,
    PlannerAction,
    PlannerActionKind,
    SlotProgress,
    SlotStatus,
    SubstatId,
)

CHECKPOINT_LOCK = threading.RLock()


def checkpoint_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / 'checkpoint.json'


def load_checkpoint(data_dir: Path | str) -> BuildCheckpoint:
    with CHECKPOINT_LOCK:
        path = checkpoint_path(data_dir)
        if not path.exists():
            return BuildCheckpoint()
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return BuildCheckpoint()
        return BuildCheckpoint.from_dict(raw)


def save_checkpoint(data_dir: Path | str, checkpoint: BuildCheckpoint) -> None:
    with CHECKPOINT_LOCK:
        path = checkpoint_path(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'{path.name}.tmp')
        payload = json.dumps(checkpoint.to_dict(), indent=2, ensure_ascii=False) + '\n'
        tmp.write_text(payload, encoding='utf-8')
        os.replace(tmp, path)


def _apply_reconcile(cp: BuildCheckpoint, cards: Sequence[EchoCardSpec]) -> bool:
    """Reconcile checkpoint slots against the 5 cards in place. Returns True if mutated."""
    changed = False
    while len(cp.slots) < 5:
        cp.slots.append(SlotProgress(slot_index=len(cp.slots)))
        changed = True
    cp.slots = cp.slots[:5]

    for idx in range(5):
        card = cards[idx]
        slot = cp.slots[idx]
        sig = card.signature()
        sig_changed = slot.card_signature != sig

        if sig_changed:
            cp.slots[idx] = SlotProgress(
                slot_index=idx,
                card_signature=sig,
                status=SlotStatus.SKIPPED if card.skipped else SlotStatus.PENDING,
            )
            if cp.in_progress_echo is not None and cp.in_progress_echo.slot_index == idx:
                cp.in_progress_echo = None
            changed = True
            continue

        if card.skipped:
            if slot.status != SlotStatus.SKIPPED:
                slot.status = SlotStatus.SKIPPED
                changed = True
        elif slot.status == SlotStatus.SKIPPED:
            slot.status = SlotStatus.COMPLETED if slot.has_valid_completion() else SlotStatus.PENDING
            changed = True
    return changed


def reconcile_checkpoint(data_dir: Path | str, cards: Sequence[EchoCardSpec]) -> BuildCheckpoint:
    with CHECKPOINT_LOCK:
        cp = load_checkpoint(data_dir)
        if _apply_reconcile(cp, cards):
            save_checkpoint(data_dir, cp)
        return cp


def reset_all_checkpoints(data_dir: Path | str, cards: Sequence[EchoCardSpec]) -> BuildCheckpoint:
    with CHECKPOINT_LOCK:
        cp = BuildCheckpoint(
            slots=[
                SlotProgress(
                    slot_index=i,
                    card_signature=cards[i].signature(),
                    status=SlotStatus.SKIPPED if cards[i].skipped else SlotStatus.PENDING,
                )
                for i in range(5)
            ]
        )
        save_checkpoint(data_dir, cp)
        return cp


def clear_slot_checkpoint(
    data_dir: Path | str,
    cards: Sequence[EchoCardSpec],
    slot_index: int,
) -> BuildCheckpoint:
    with CHECKPOINT_LOCK:
        cp = load_checkpoint(data_dir)
        _apply_reconcile(cp, cards)
        if 0 <= slot_index < 5:
            card = cards[slot_index]
            cp.slots[slot_index] = SlotProgress(
                slot_index=slot_index,
                card_signature=card.signature(),
                status=SlotStatus.SKIPPED if card.skipped else SlotStatus.PENDING,
            )
            if cp.in_progress_echo is not None and cp.in_progress_echo.slot_index == slot_index:
                cp.in_progress_echo = None
        save_checkpoint(data_dir, cp)
        return cp


class EchoBuildPlanner:
    """Chooses matching bag candidates, next farming target, and maintains checkpoint state."""

    def __init__(
        self,
        cards: Sequence[EchoCardSpec],
        data_dir: Path | str,
        *,
        enable_4c_boss: bool = True,
        enable_nightmare: bool = True,
        enable_tacet: bool = True,
    ):
        self.cards = list(cards)[:5]
        self.data_dir = Path(data_dir)
        self.enable_4c_boss = bool(enable_4c_boss)
        self.enable_nightmare = bool(enable_nightmare)
        self.enable_tacet = bool(enable_tacet)
        self.checkpoint = reconcile_checkpoint(self.data_dir, self.cards)

    def _completed_names_for_sonata(self, sonata_set: str) -> set[str]:
        target_sonata = match_sonata_name(sonata_set) or sonata_set.strip()
        names: set[str] = set()
        for slot in self.checkpoint.slots:
            if slot.status != SlotStatus.COMPLETED or not slot.echo_name:
                continue
            slot_sonata = match_sonata_name(slot.sonata_set) or slot.sonata_set.strip()
            if slot_sonata == target_sonata:
                names.add(match_echo_name(slot.echo_name) or slot.echo_name.strip())
        return names

    def matching_pending_slots(
        self,
        candidate: EchoCandidate,
        *,
        require_level_zero: bool = True,
    ) -> list[int]:
        """Return all pending card indices compatible with `candidate`."""
        if candidate.locked or candidate.equipped or candidate.discarded:
            return []
        if require_level_zero and candidate.level != 0:
            return []

        cand_sonata = match_sonata_name(candidate.sonata_set) or candidate.sonata_set.strip()
        cand_name = match_echo_name(candidate.name) or candidate.name.strip()
        used_names = self._completed_names_for_sonata(cand_sonata)

        matches: list[int] = []
        for idx, card in enumerate(self.cards):
            if self.checkpoint.slots[idx].status != SlotStatus.PENDING:
                continue
            if candidate.cost != card.cost:
                continue
            if cand_sonata != card.sonata_set:
                continue
            if candidate.main_stat != card.main_stat:
                continue
            if card.cost == 4 and card.boss_4c != 'Any':
                if cand_name != (match_echo_name(card.boss_4c) or card.boss_4c.strip()):
                    continue
            # Distinct Echo name rule within the same Sonata set.
            if cand_name and cand_name in used_names:
                continue
            matches.append(idx)
        return matches

    def set_in_progress_echo(self, echo: InProgressEcho | None) -> None:
        with CHECKPOINT_LOCK:
            self.checkpoint.in_progress_echo = echo
            save_checkpoint(self.data_dir, self.checkpoint)

    def record_failed_echo(self, level: int) -> None:
        with CHECKPOINT_LOCK:
            lvl = max(0, int(level))
            self.checkpoint.in_progress_echo = None
            self.checkpoint.total_recycled += 1
            if lvl > 0:
                self.checkpoint.pending_salvage_levels.append(lvl)
                if lvl >= 15 or len(self.checkpoint.pending_salvage_levels) >= 3:
                    self.checkpoint.needs_immediate_salvage = True
            save_checkpoint(self.data_dir, self.checkpoint)

    def mark_slot_completed(
        self,
        slot_index: int,
        echo_name: str,
        cost: int,
        sonata_set: str,
        main_stat: MainStatId,
        substats: Sequence[tuple[SubstatId, float]],
    ) -> None:
        with CHECKPOINT_LOCK:
            card = self.cards[slot_index]
            canon_sonata = match_sonata_name(sonata_set) or sonata_set.strip()
            canon_name = match_echo_name(echo_name) or echo_name.strip()
            self.checkpoint.slots[slot_index] = SlotProgress(
                slot_index=slot_index,
                card_signature=card.signature(),
                status=SlotStatus.COMPLETED,
                echo_name=canon_name,
                cost=int(cost),
                sonata_set=canon_sonata,
                main_stat=main_stat.value if isinstance(main_stat, MainStatId) else str(main_stat),
                substats=tuple(
                    (s.value if isinstance(s, SubstatId) else str(s), float(v))
                    for s, v in substats
                ),
                completed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
            )
            self.checkpoint.in_progress_echo = None
            self.checkpoint.total_upgraded += 1
            save_checkpoint(self.data_dir, self.checkpoint)

    def mark_salvage_done(self) -> None:
        with CHECKPOINT_LOCK:
            self.checkpoint.pending_salvage_levels.clear()
            self.checkpoint.needs_immediate_salvage = False
            save_checkpoint(self.data_dir, self.checkpoint)

    def mark_nightmare_done(self, today: str) -> None:
        with CHECKPOINT_LOCK:
            self.checkpoint.nightmare_done_date = str(today)
            save_checkpoint(self.data_dir, self.checkpoint)

    def _pending_indices(self) -> list[int]:
        return [i for i in range(len(self.cards)) if self.checkpoint.slots[i].status == SlotStatus.PENDING]

    def _tacet_fallback_sonata(self) -> str | None:
        for idx in self._pending_indices():
            sonata = self.cards[idx].sonata_set
            if not is_nightmare_only_sonata(sonata):
                return sonata
        for card in self.cards:
            if not is_nightmare_only_sonata(card.sonata_set):
                return card.sonata_set
        return None

    def next_action(
        self,
        *,
        bag_exhausted: bool,
        out_of_materials: bool,
        has_stamina: bool,
        today: str,
    ) -> PlannerAction:
        pending = self._pending_indices()
        if not pending:
            return PlannerAction(PlannerActionKind.COMPLETE, reason='all_slots_done')

        has_pending_salvage = bool(self.checkpoint.pending_salvage_levels)
        if self.checkpoint.needs_immediate_salvage or (out_of_materials and has_pending_salvage):
            return PlannerAction(PlannerActionKind.SALVAGE_FAILED, reason='salvage_failed_leveled_echoes')

        if self.checkpoint.in_progress_echo is not None and not out_of_materials:
            return PlannerAction(
                PlannerActionKind.RESUME_IN_PROGRESS,
                slot_index=self.checkpoint.in_progress_echo.slot_index,
                reason='resume_saved_echo',
            )

        if not bag_exhausted and not out_of_materials:
            return PlannerAction(PlannerActionKind.UPGRADE_BAG, reason='scan_and_upgrade_bag')

        if out_of_materials:
            if self.enable_tacet and has_stamina:
                return PlannerAction(
                    PlannerActionKind.FARM_TACET,
                    target_sonata=self._tacet_fallback_sonata(),
                    reason='refuel_materials_via_tacet',
                )
            return PlannerAction(PlannerActionKind.STOP_EXHAUSTED, reason='out_of_materials')

        # Bag exhausted with materials available: farm missing pieces in priority order.
        if self.enable_nightmare and self.checkpoint.nightmare_done_date != today:
            for idx in pending:
                card = self.cards[idx]
                if card.cost in (3, 1) and is_nightmare_only_sonata(card.sonata_set):
                    return PlannerAction(
                        PlannerActionKind.FARM_NIGHTMARE,
                        slot_index=idx,
                        target_sonata=card.sonata_set,
                        reason='farm_nightmare_only_set',
                    )

        if self.enable_4c_boss:
            for idx in pending:
                card = self.cards[idx]
                if card.cost == 4:
                    boss = card.boss_4c
                    if boss == 'Any':
                        info = get_sonata_info(card.sonata_set)
                        boss = info.bosses_4c[0] if (info and info.bosses_4c) else None
                    return PlannerAction(
                        PlannerActionKind.FARM_4C_BOSS,
                        slot_index=idx,
                        target_sonata=card.sonata_set,
                        target_boss=boss,
                        reason='farm_4c_boss',
                    )

        if self.enable_tacet and has_stamina:
            for idx in pending:
                card = self.cards[idx]
                if card.cost in (3, 1) and not is_nightmare_only_sonata(card.sonata_set):
                    return PlannerAction(
                        PlannerActionKind.FARM_TACET,
                        slot_index=idx,
                        target_sonata=card.sonata_set,
                        reason='farm_tacet_for_3c_1c',
                    )

        return PlannerAction(PlannerActionKind.STOP_EXHAUSTED, reason='no_farming_target_available')
