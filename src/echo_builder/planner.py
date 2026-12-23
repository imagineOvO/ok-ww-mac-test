"""Persistent 5-slot Echo planner, flexible 3pc+2pc quota, and smart hybrid recycle policy."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from src.echo_builder.glossary import is_nightmare_only_sonata, match_echo_name, normalize_main_stat
from src.echo_builder.models import (
    ECHO_EXP_REFUND_RATE,
    RANK5_CUM_EXP,
    RANK5_STEP_EXP,
    BuildProgress,
    CharacterBuild,
    EchoCandidate,
    EchoCatalogEntry,
    InProgressEcho,
    MainStatId,
    PlannerAction,
    PlannerActionKind,
    PlannerObservation,
    RecycleDecision,
    RecycleKind,
    SlotState,
    SlotStatus,
    SonataBuildOption,
    SubstatId,
)

ELEMENT_DMG_STATS: tuple[MainStatId, ...] = (
    MainStatId.AERO_DMG,
    MainStatId.GLACIO_DMG,
    MainStatId.FUSION_DMG,
    MainStatId.ELECTRO_DMG,
    MainStatId.HAVOC_DMG,
    MainStatId.SPECTRO_DMG,
)

ELEMENT_TO_MAIN_STAT: dict[str, MainStatId] = {
    'Aero': MainStatId.AERO_DMG,
    'Glacio': MainStatId.GLACIO_DMG,
    'Fusion': MainStatId.FUSION_DMG,
    'Electro': MainStatId.ELECTRO_DMG,
    'Havoc': MainStatId.HAVOC_DMG,
    'Spectro': MainStatId.SPECTRO_DMG,
}

OVERFLOW_TOLERANCE = 1.15


@dataclass(frozen=True)
class PlannerConfig:
    character_slug: str
    sonata_choice: str = 'Auto (Prydwen #1)'
    secondary_2pc_choice: str = 'Auto (Prydwen #1)'
    cost_layout: str = '4-3-3-1-1'
    main_stat_4c_override: str = 'Auto (Prydwen)'
    main_stat_3c_override: str = 'Auto (Prydwen)'
    skipped_slots: tuple[int, ...] = ()
    enable_4c_boss: bool = True
    enable_nightmare: bool = True
    enable_tacet: bool = True
    manual_tacet_index: int = 0


def _canon_echo(name: str) -> str:
    return (match_echo_name(name) or name or '').strip().lower()


def _select_sonata_option(build: CharacterBuild, choice: str) -> SonataBuildOption:
    if not build.sonata_options:
        return SonataBuildOption(name='Lingering Tunes', is_3pc=False)
    m = re.match(r'^Auto \(Prydwen #(\d+)\)$', (choice or '').strip())
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(build.sonata_options):
            return build.sonata_options[idx]
        return build.sonata_options[0]
    for opt in build.sonata_options:
        if opt.name.lower() == choice.strip().lower():
            return opt
    return SonataBuildOption(name=choice.strip(), is_3pc=False)


def _select_secondary_2pc(opt: SonataBuildOption, choice: str) -> str | None:
    if not opt.is_3pc:
        return None
    if choice and not choice.startswith('Auto'):
        return choice.strip()
    if opt.secondary_2pc_options:
        return opt.secondary_2pc_options[0]
    return None


def _resolve_4c_stats(build: CharacterBuild, override: str) -> tuple[MainStatId, ...]:
    if override and override != 'Auto (Prydwen)':
        parsed = normalize_main_stat(override)
        if parsed is not None:
            return (parsed,)
    for slot in build.slots_43311:
        if slot.cost == 4 and slot.preferred_main_stats:
            return slot.preferred_main_stats
    return (MainStatId.CRIT_RATE, MainStatId.CRIT_DMG)


def _resolve_3c_stats(build: CharacterBuild, slot_idx: int, override: str) -> tuple[MainStatId, ...]:
    if override and override != 'Auto (Prydwen)':
        if override == 'Element DMG':
            elem_stat = ELEMENT_TO_MAIN_STAT.get(build.element)
            return (elem_stat,) if elem_stat else ELEMENT_DMG_STATS
        parsed = normalize_main_stat(override)
        if parsed is not None:
            return (parsed,)
    cost3_slots = [s for s in build.slots_43311 if s.cost == 3]
    if cost3_slots:
        pick = cost3_slots[min(max(0, slot_idx - 1), len(cost3_slots) - 1)]
        if pick.preferred_main_stats:
            return pick.preferred_main_stats
    elem_stat = ELEMENT_TO_MAIN_STAT.get(build.element)
    return (elem_stat, MainStatId.ATK_PCT) if elem_stat else (MainStatId.ATK_PCT,)


def _resolve_1c_stats(build: CharacterBuild) -> tuple[MainStatId, ...]:
    for slot in build.slots_43311:
        if slot.cost == 1 and slot.preferred_main_stats:
            return slot.preferred_main_stats
    return (MainStatId.ATK_PCT,)


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def _progress_to_dict(p: BuildProgress) -> dict:
    return {
        'character_slug': p.character_slug,
        'character_name': p.character_name,
        'primary_sonata_set': p.primary_sonata_set,
        'secondary_2pc_set': p.secondary_2pc_set,
        'is_3pc_combo': p.is_3pc_combo,
        'cost_layout': p.cost_layout,
        'slots': [
            {
                'slot_index': s.slot_index,
                'cost': s.cost,
                'target_sonata_set': s.target_sonata_set,
                'allowed_main_stats': [m.name for m in s.allowed_main_stats],
                'preferred_echo_names': list(s.preferred_echo_names),
                'status': s.status.value,
                'completed_echo_name': s.completed_echo_name,
                'completed_main_stat': s.completed_main_stat.name if s.completed_main_stat else None,
                'completed_sonata_set': s.completed_sonata_set,
                'completed_score': s.completed_score,
            }
            for s in p.slots
        ],
        'in_progress_echo': (
            {
                'slot_index': p.in_progress_echo.slot_index,
                'name': p.in_progress_echo.name,
                'cost': p.in_progress_echo.cost,
                'sonata_set': p.in_progress_echo.sonata_set,
                'main_stat': p.in_progress_echo.main_stat.name,
                'level': p.in_progress_echo.level,
                'substats': [[st.name, val] for st, val in p.in_progress_echo.substats],
            }
            if p.in_progress_echo
            else None
        ),
        'pending_salvage_levels': list(p.pending_salvage_levels),
        'needs_immediate_salvage': p.needs_immediate_salvage,
    }


def _dict_to_progress(data: dict) -> BuildProgress:
    ip_raw = data.get('in_progress_echo')
    ip = (
        InProgressEcho(
            slot_index=int(ip_raw['slot_index']),
            name=ip_raw['name'],
            cost=int(ip_raw['cost']),
            sonata_set=ip_raw['sonata_set'],
            main_stat=MainStatId[ip_raw['main_stat']],
            level=int(ip_raw['level']),
            substats=tuple((SubstatId[st], float(val)) for st, val in ip_raw.get('substats', ())),
        )
        if isinstance(ip_raw, dict)
        else None
    )
    slots = [
        SlotState(
            slot_index=int(s['slot_index']),
            cost=int(s['cost']),
            target_sonata_set=s.get('target_sonata_set'),
            allowed_main_stats=tuple(MainStatId[m] for m in s.get('allowed_main_stats', ())),
            preferred_echo_names=tuple(s.get('preferred_echo_names', ())),
            status=SlotStatus(s.get('status', 'PENDING')),
            completed_echo_name=s.get('completed_echo_name'),
            completed_main_stat=MainStatId[s['completed_main_stat']] if s.get('completed_main_stat') else None,
            completed_sonata_set=s.get('completed_sonata_set'),
            completed_score=s.get('completed_score'),
        )
        for s in data.get('slots', ())
    ]
    return BuildProgress(
        character_slug=data['character_slug'],
        character_name=data['character_name'],
        primary_sonata_set=data['primary_sonata_set'],
        secondary_2pc_set=data.get('secondary_2pc_set'),
        is_3pc_combo=bool(data.get('is_3pc_combo', False)),
        cost_layout=data.get('cost_layout', '4-3-3-1-1'),
        slots=slots,
        in_progress_echo=ip,
        pending_salvage_levels=[int(x) for x in data.get('pending_salvage_levels', ())],
        needs_immediate_salvage=bool(data.get('needs_immediate_salvage', False)),
    )


class EchoBuildPlanner:
    """Stateful 5-slot Echo build planner with persistent JSON progress and smart hybrid recycling."""

    def __init__(
        self,
        build: CharacterBuild,
        config: PlannerConfig,
        progress_dir: Path,
        echo_catalog: Sequence[EchoCatalogEntry] = (),
        reset_progress: bool = False,
    ):
        self.build = build
        self.config = config
        self.progress_dir = Path(progress_dir)
        self.progress_file = self.progress_dir / f'{build.slug}_progress.json'
        self.echo_catalog = list(echo_catalog)
        self.sonata_option = _select_sonata_option(build, config.sonata_choice)

        loaded = None if reset_progress else self._load_progress()
        if loaded is not None and self._is_compatible_progress(loaded):
            self.progress = loaded
        else:
            self.progress = self._create_fresh_progress()
        self._apply_skipped_slots()
        self.save_progress()

    def _is_compatible_progress(self, prog: BuildProgress) -> bool:
        expected_sec = _select_secondary_2pc(self.sonata_option, self.config.secondary_2pc_choice)
        return (
            prog.character_slug == self.build.slug
            and prog.primary_sonata_set == self.sonata_option.name
            and prog.secondary_2pc_set == expected_sec
            and prog.cost_layout == self.config.cost_layout
            and len(prog.slots) == 5
        )

    def _create_fresh_progress(self) -> BuildProgress:
        costs = (4, 4, 1, 1, 1) if self.config.cost_layout == '4-4-1-1-1' else (4, 3, 3, 1, 1)
        primary = self.sonata_option.name
        secondary = _select_secondary_2pc(self.sonata_option, self.config.secondary_2pc_choice)
        is_3pc = bool(self.sonata_option.is_3pc and secondary)
        main_echoes = tuple(self.sonata_option.main_echoes)
        c4_stats = _resolve_4c_stats(self.build, self.config.main_stat_4c_override)
        c1_stats = _resolve_1c_stats(self.build)

        slots: list[SlotState] = []
        for idx, cost in enumerate(costs):
            if cost == 4:
                allowed = c4_stats
                pref_echoes = main_echoes if idx == 0 else ()
            elif cost == 3:
                allowed = _resolve_3c_stats(self.build, idx, self.config.main_stat_3c_override)
                pref_echoes = ()
            else:
                allowed = c1_stats
                pref_echoes = ()
            target_set = primary if (idx == 0 or not is_3pc) else None
            slots.append(
                SlotState(
                    slot_index=idx,
                    cost=cost,
                    target_sonata_set=target_set,
                    allowed_main_stats=allowed,
                    preferred_echo_names=pref_echoes,
                )
            )

        return BuildProgress(
            character_slug=self.build.slug,
            character_name=self.build.name,
            primary_sonata_set=primary,
            secondary_2pc_set=secondary if is_3pc else None,
            is_3pc_combo=is_3pc,
            cost_layout=self.config.cost_layout,
            slots=slots,
        )

    def _apply_skipped_slots(self) -> None:
        skip_set = set(self.config.skipped_slots or ())
        for slot in self.progress.slots:
            if slot.slot_index in skip_set and slot.status == SlotStatus.PENDING:
                slot.status = SlotStatus.SKIPPED

    def _load_progress(self) -> BuildProgress | None:
        if not self.progress_file.is_file():
            return None
        try:
            data = json.loads(self.progress_file.read_text(encoding='utf-8'))
            return _dict_to_progress(data)
        except Exception:
            return None

    def save_progress(self) -> Path:
        _atomic_write_json(self.progress_file, _progress_to_dict(self.progress))
        return self.progress_file

    def _used_echo_names(self) -> set[str]:
        return {
            _canon_echo(s.completed_echo_name)
            for s in self.progress.slots
            if s.status == SlotStatus.COMPLETED and s.completed_echo_name
        }

    def _sonata_counts(self) -> tuple[int, int]:
        primary = self.progress.primary_sonata_set
        secondary = self.progress.secondary_2pc_set
        p_cnt = 0
        s_cnt = 0
        for slot in self.progress.slots:
            if slot.status != SlotStatus.COMPLETED or not slot.completed_sonata_set:
                continue
            if slot.completed_sonata_set == primary:
                p_cnt += 1
            elif secondary and slot.completed_sonata_set == secondary:
                s_cnt += 1
        return p_cnt, s_cnt

    def _allowed_sonata_for_slot(self, slot: SlotState, candidate_sonata: str) -> bool:
        if slot.target_sonata_set is not None:
            return candidate_sonata == slot.target_sonata_set
        if not self.progress.is_3pc_combo:
            return candidate_sonata == self.progress.primary_sonata_set
        p_cnt, s_cnt = self._sonata_counts()
        if candidate_sonata == self.progress.primary_sonata_set:
            return p_cnt < 3
        if self.progress.secondary_2pc_set and candidate_sonata == self.progress.secondary_2pc_set:
            return s_cnt < 2
        return False

    def _allowed_main_stats_for_slot(self, slot: SlotState) -> tuple[MainStatId, ...]:
        allowed = slot.allowed_main_stats
        # In 4-4-1-1-1 Auto mode, enforce complementary CRIT Rate + CRIT DMG pairing across the two 4C slots.
        if (
            self.progress.cost_layout == '4-4-1-1-1'
            and slot.cost == 4
            and self.config.main_stat_4c_override == 'Auto (Prydwen)'
            and MainStatId.CRIT_RATE in allowed
            and MainStatId.CRIT_DMG in allowed
        ):
            for other in self.progress.slots:
                if other.slot_index == slot.slot_index or other.cost != 4:
                    continue
                if other.status == SlotStatus.COMPLETED and other.completed_main_stat in (
                    MainStatId.CRIT_RATE,
                    MainStatId.CRIT_DMG,
                ):
                    partner = (
                        MainStatId.CRIT_DMG
                        if other.completed_main_stat == MainStatId.CRIT_RATE
                        else MainStatId.CRIT_RATE
                    )
                    return (partner,)
        return allowed

    def match_candidate(self, candidate: EchoCandidate) -> int | None:
        """Return matching PENDING slot index for an unlocked, unequipped, non-discarded +0 echo."""
        if candidate.locked or candidate.equipped or candidate.discarded or candidate.level != 0:
            return None
        used_names = self._used_echo_names()
        cand_name = _canon_echo(candidate.name)
        if cand_name in used_names:
            return None

        for slot in self.progress.slots:
            if slot.status != SlotStatus.PENDING:
                continue
            if candidate.cost != slot.cost:
                continue
            if not self._allowed_sonata_for_slot(slot, candidate.sonata_set):
                continue
            if candidate.main_stat not in self._allowed_main_stats_for_slot(slot):
                continue
            if slot.preferred_echo_names:
                allowed_names = {_canon_echo(n) for n in slot.preferred_echo_names}
                if cand_name not in allowed_names:
                    continue
            return slot.slot_index
        return None

    def mark_slot_completed(
        self,
        slot_index: int,
        echo_name: str,
        main_stat: MainStatId,
        sonata_set: str,
        score: float,
    ) -> None:
        slot = self.progress.slots[slot_index]
        slot.status = SlotStatus.COMPLETED
        slot.completed_echo_name = echo_name
        slot.completed_main_stat = main_stat
        slot.completed_sonata_set = sonata_set
        slot.completed_score = float(score)
        if self.progress.in_progress_echo and self.progress.in_progress_echo.slot_index == slot_index:
            self.progress.in_progress_echo = None
        self.save_progress()

    def set_in_progress_echo(self, echo: InProgressEcho | None) -> None:
        self.progress.in_progress_echo = echo
        self.save_progress()

    def clear_salvage_queue(self) -> None:
        self.progress.pending_salvage_levels.clear()
        self.progress.needs_immediate_salvage = False
        self.save_progress()

    def decide_recycle_action(
        self,
        target_current_level: int,
        discarded_leveled_levels: Sequence[int],
    ) -> RecycleDecision:
        next_level = min(25, ((int(target_current_level) // 5) + 1) * 5)
        need_exp = RANK5_STEP_EXP.get(next_level, 0)
        if not discarded_leveled_levels or need_exp <= 0:
            return RecycleDecision(RecycleKind.NONE, target_need_exp=need_exp, reason='no donor candidates')

        eligible: list[tuple[int, int]] = []
        oversized = False
        for lvl in discarded_leveled_levels:
            lvl_i = int(lvl)
            if lvl_i <= 0:
                continue
            cum = RANK5_CUM_EXP.get(lvl_i, RANK5_CUM_EXP.get((lvl_i // 5) * 5, 0))
            refund = int(round(ECHO_EXP_REFUND_RATE * cum))
            if refund <= need_exp * OVERFLOW_TOLERANCE:
                eligible.append((lvl_i, refund))
            else:
                oversized = True

        if eligible:
            best_lvl, best_refund = max(eligible, key=lambda pair: pair[0])
            return RecycleDecision(
                RecycleKind.DIRECT_FEED,
                donor_level=best_lvl,
                estimated_refund_exp=best_refund,
                target_need_exp=need_exp,
                reason=f'direct-feed +{best_lvl} ({best_refund} EXP) into +{target_current_level}->+{next_level} ({need_exp} EXP)',
            )
        if oversized:
            return RecycleDecision(
                RecycleKind.SALVAGE_TO_TUBES,
                target_need_exp=need_exp,
                reason=f'failed echo refund exceeds +{target_current_level}->+{next_level} tolerance',
            )
        return RecycleDecision(RecycleKind.NONE, target_need_exp=need_exp, reason='no eligible leveled echo')

    def record_failed_echo(self, level: int) -> RecycleKind:
        """Record a discarded failed echo and flag immediate salvage if oversized."""
        lvl = int(level)
        self.progress.in_progress_echo = None
        if lvl <= 0:
            self.save_progress()
            return RecycleKind.NONE

        active_target_lvl = self.progress.in_progress_echo.level if self.progress.in_progress_echo else 0
        decision = self.decide_recycle_action(active_target_lvl, [lvl])
        if decision.kind == RecycleKind.SALVAGE_TO_TUBES or lvl >= 15:
            self.progress.pending_salvage_levels.append(lvl)
            self.progress.needs_immediate_salvage = True
            self.save_progress()
            return RecycleKind.SALVAGE_TO_TUBES
        self.save_progress()
        return RecycleKind.DIRECT_FEED

    def resolve_tacet_refuel_sonata(self) -> str | None:
        """Pick primary Sonata if it has a Tacet Suppression, else secondary 2pc, else None."""
        primary = self.progress.primary_sonata_set
        if not is_nightmare_only_sonata(primary):
            return primary
        secondary = self.progress.secondary_2pc_set
        if secondary and not is_nightmare_only_sonata(secondary):
            return secondary
        return None

    def _pending_slots(self) -> list[SlotState]:
        return [s for s in self.progress.slots if s.status == SlotStatus.PENDING]

    def _preferred_4c_boss(self) -> str | None:
        if self.sonata_option.main_echoes:
            return self.sonata_option.main_echoes[0]
        return None

    def next_action(self, obs: PlannerObservation) -> PlannerAction:
        pending = self._pending_slots()
        pending_ids = tuple(s.slot_index for s in pending)
        if not pending:
            return PlannerAction(PlannerActionKind.COMPLETE, reason='all 5 slots completed or skipped')

        if self.progress.needs_immediate_salvage or (obs.out_of_materials and obs.has_discarded_leveled_echoes):
            return PlannerAction(
                PlannerActionKind.SALVAGE_FAILED,
                reason='salvage oversized or needed discarded leveled echoes before upgrading',
                pending_slots=pending_ids,
            )

        if self.progress.in_progress_echo is not None and not obs.out_of_materials:
            return PlannerAction(
                PlannerActionKind.RESUME_IN_PROGRESS,
                reason=f'resume in-progress +{self.progress.in_progress_echo.level} echo',
                pending_slots=pending_ids,
            )

        if not obs.bag_exhausted and not obs.out_of_materials:
            return PlannerAction(
                PlannerActionKind.UPGRADE_BAG,
                reason='scan and upgrade matching +0 echoes in Bag',
                pending_slots=pending_ids,
            )

        if obs.out_of_materials:
            if self.config.enable_tacet and obs.has_allowed_stamina:
                return PlannerAction(
                    PlannerActionKind.FARM_TACET,
                    reason='refuel EXP Tubes and Tuners via Tacet Suppression',
                    target_sonata=self.resolve_tacet_refuel_sonata(),
                    pending_slots=pending_ids,
                )
            return PlannerAction(
                PlannerActionKind.STOP_EXHAUSTED,
                reason='EXP/Tuners and all allowed stamina exhausted',
                pending_slots=pending_ids,
            )

        # Bag exhausted: choose best eligible farm source for remaining pending slots.
        needs_3c_or_1c = any(s.cost in (3, 1) for s in pending)
        needs_4c = any(s.cost == 4 for s in pending)

        if (
            needs_3c_or_1c
            and self.config.enable_nightmare
            and not obs.nightmare_done_today
            and is_nightmare_only_sonata(self.progress.primary_sonata_set)
        ):
            return PlannerAction(
                PlannerActionKind.FARM_NIGHTMARE,
                reason=f'farm daily Nightmare Nest for {self.progress.primary_sonata_set}',
                target_sonata=self.progress.primary_sonata_set,
                pending_slots=pending_ids,
            )

        if needs_4c and self.config.enable_4c_boss:
            boss = self._preferred_4c_boss()
            return PlannerAction(
                PlannerActionKind.FARM_4C_BOSS,
                reason=f'farm 4C Boss ({boss or "configured boss"})',
                target_sonata=self.progress.primary_sonata_set,
                target_boss=boss,
                pending_slots=pending_ids,
            )

        if needs_3c_or_1c and self.config.enable_tacet and obs.has_allowed_stamina:
            return PlannerAction(
                PlannerActionKind.FARM_TACET,
                reason='farm Tacet Suppression for 3C/1C echoes + Tubes + Tuners',
                target_sonata=self.resolve_tacet_refuel_sonata(),
                pending_slots=pending_ids,
            )

        return PlannerAction(
            PlannerActionKind.STOP_EXHAUSTED,
            reason='no matching candidates and no eligible farm source or stamina remaining',
            pending_slots=pending_ids,
        )
