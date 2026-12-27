"""5-card Echo Set Auto-Farmer & Upgrader orchestrator with persistent checkpoints."""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from typing import Sequence

from ok import Logger
from src.echo_builder.evaluator import EchoChecklistEvaluator
from src.echo_builder.glossary import (
    boss_f2_category,
    localized_variants,
    sonata_nightmare_aliases,
    sonata_tacet_aliases,
)
from src.echo_builder.models import (
    ChecklistRuleConfig,
    EchoCandidate,
    EchoCardSpec,
    EvalStatus,
    InProgressEcho,
    PlannerActionKind,
    StaminaMode,
    default_echo_cards,
    parse_echo_cards,
)
from src.echo_builder.planner import EchoBuildPlanner
from src.task.BaseCombatTask import BaseCombatTask
from src.task.EchoBagAutomation import (
    DEFAULT_MAX_BAG_SCAN_PAGES,
    EchoBagAutomation,
    EnhanceStepStatus,
)
from src.task.StaminaManager import StaminaPolicy, has_enough_stamina_to_enter
from src.task.WWOneTimeTask import WWOneTimeTask
from src.task.task_icons import task_icon

logger = Logger.get_logger(__name__)


def _compact(text: str) -> str:
    return re.sub(r'[\s·•:：,，.。\'’"“”\-_/()（）\[\]【】]+', '', str(text or '').lower())


def match_f2_row_in_boxes(boxes, candidate_names: Sequence[str]):
    """Find a clickable F2 Guidebook row matching any localized variant."""
    if not boxes or not candidate_names:
        return None
    targets = [_compact(name) for name in candidate_names if _compact(name)]
    if not targets:
        return None
    for box in boxes:
        text = _compact(getattr(box, 'name', ''))
        if not text:
            continue
        for target in targets:
            if target == text or (len(target) >= 2 and target in text):
                return box
    return None


def _default_data_dir() -> Path:
    return Path(os.environ.get('OK_WW_DATA_DIR') or '.') / 'configs' / 'echo_builder'


class CharacterEchoTask(WWOneTimeTask, BaseCombatTask):
    """Farm, scan, stage-upgrade, safely salvage, and lock 5 user-configured Echo cards."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '✨ Echo Auto-Farmer & Upgrader'
        self.icon = task_icon('echo-upgrade')
        self.group_name = 'Echo Management'
        self.description = (
            'Farm and upgrade 5 user-configured Echo cards with persistent checkpoints. '
            'Never spends Astrite.'
        )
        self.default_config = {
            'Echo Cards': default_echo_cards(),
            'Min Useful Substats': 3,
            'Require Double Crit': True,
            'First Substat Must Be Useful': True,
            'Early Cut Before Double Crit': True,
            'Min Crit Value': 0.0,
            'Backup Stamina Mode': StaminaMode.NONE.value,
            'Enable 4C Boss Farm': True,
            '4C Boss Kills per Batch': 5,
            'Enable Nightmare Nest Farm': True,
            'Clear All Daily Nests': False,
            'Enable Tacet Farm': True,
            'Tacet Claims per Batch': 2,
            'Max Bag Scan Pages': DEFAULT_MAX_BAG_SCAN_PAGES,
            'Manual F2 Tacet Index': 0,
            'Manual F2 Boss Tab': 'Auto',
            'Manual F2 Boss Index': 0,
        }
        self.config_type = {
            'Echo Cards': {'type': 'echo_cards'},
            'Min Useful Substats': {'type': 'int', 'min': 1, 'max': 5},
            'Min Crit Value': {'type': 'float', 'min': 0.0, 'max': 42.0},
            'Backup Stamina Mode': {
                'type': 'drop_down',
                'options': [m.value for m in StaminaMode],
            },
            '4C Boss Kills per Batch': {'type': 'int', 'min': 1, 'max': 50},
            'Tacet Claims per Batch': {'type': 'int', 'min': 1, 'max': 20},
            'Max Bag Scan Pages': {'type': 'int', 'min': 1, 'max': 40},
            'Manual F2 Tacet Index': {'type': 'int', 'min': 0, 'max': 30},
            'Manual F2 Boss Tab': {
                'type': 'drop_down',
                'options': ['Auto', 'Boss Challenge', 'Weekly Challenge', 'Special Nightmare'],
            },
            'Manual F2 Boss Index': {'type': 'int', 'min': 0, 'max': 40},
        }
        self.config_description = {
            'Echo Cards': 'Configure 5 Echo slots (set icon, 4C Echo, main stat, and useful substats). Progress saves automatically.',
            'Min Useful Substats': 'Minimum checked useful substats required (clamped to each card if fewer are checked).',
            'Require Double Crit': 'Require both CRIT Rate and CRIT DMG on cards that check both Crit substats.',
            'First Substat Must Be Useful': 'Stop and mark discarded immediately at +5 if the first substat is not checked.',
            'Early Cut Before Double Crit': 'Stop early if a dead substat rolls before either Crit line appears.',
            'Min Crit Value': 'Optional minimum CRIT Rate + CRIT DMG / 2 at +25 (0 disables).',
            'Backup Stamina Mode': 'Allowed Waveplate backup sources. Astrite is never used.',
            'Enable 4C Boss Farm': 'Farm pending 4C Echo bosses when the Echo bag runs out of matching +0 pieces.',
            '4C Boss Kills per Batch': 'Number of boss kills per batch before returning to check the bag.',
            'Enable Nightmare Nest Farm': 'Farm daily Nightmare Nests for Nightmare-only 3C/1C Sonata sets.',
            'Clear All Daily Nests': 'Run the full NightmareNestTask instead of only the target Sonata nest.',
            'Enable Tacet Farm': 'Farm Tacet Suppressions for missing 3C/1C pieces or EXP/Tuner refueling.',
            'Tacet Claims per Batch': 'Reward claims per Tacet batch before re-checking the bag.',
            'Max Bag Scan Pages': 'Maximum bag pages scanned per pass (up to 25 Echoes/page; pre-filtering in-game speeds up very large bags).',
            'Manual F2 Tacet Index': 'Optional 1-based F2 Tacet row override (0 = Auto OCR match).',
            'Manual F2 Boss Tab': 'Optional F2 tab override for 4C Boss farming.',
            'Manual F2 Boss Index': 'Optional 1-based F2 Boss row override (0 = Auto OCR match).',
        }

    def _get_data_dir(self) -> Path:
        return _default_data_dir()

    def _get_bag(self) -> EchoBagAutomation:
        return EchoBagAutomation(self)

    def _build_cards(self) -> list[EchoCardSpec]:
        return parse_echo_cards(self.config.get('Echo Cards'))

    def _build_evaluator(self) -> EchoChecklistEvaluator:
        rules = ChecklistRuleConfig(
            min_useful_substats=int(self.config.get('Min Useful Substats', 3) or 3),
            require_double_crit=bool(self.config.get('Require Double Crit', True)),
            first_substat_must_be_useful=bool(self.config.get('First Substat Must Be Useful', True)),
            early_cut_before_double_crit=bool(self.config.get('Early Cut Before Double Crit', True)),
            min_crit_value=float(self.config.get('Min Crit Value', 0.0) or 0.0),
        )
        return EchoChecklistEvaluator(rules)

    def _build_planner(self, cards: Sequence[EchoCardSpec]) -> EchoBuildPlanner:
        return EchoBuildPlanner(
            cards=cards,
            data_dir=self._get_data_dir(),
            enable_4c_boss=bool(self.config.get('Enable 4C Boss Farm', True)),
            enable_nightmare=bool(self.config.get('Enable Nightmare Nest Farm', True)),
            enable_tacet=bool(self.config.get('Enable Tacet Farm', True)),
        )

    def _stamina_policy(self) -> StaminaPolicy:
        return StaminaPolicy.from_label(self.config.get('Backup Stamina Mode', StaminaMode.NONE.value))

    def _has_allowed_stamina(self, policy: StaminaPolicy) -> bool:
        try:
            self.openF2Book('gray_book_boss')
            current, back_up, _ = self.get_stamina()
            return has_enough_stamina_to_enter(
                current, back_up, 60, policy, getattr(self, '_solvent_exhausted', False)
            )
        except Exception as error:
            logger.warning(f'Could not read stamina state: {error}')
            return False

    def resolve_f2_row_by_names(self, tab_name: str, candidate_names: Sequence[str], max_scrolls: int = 8):
        """Open F2 Guidebook tab and locate target row button via multi-language OCR."""
        self.openF2Book('gray_book_boss')
        self.open_boss_book(tab_name)
        for attempt in range(max_scrolls + 1):
            boxes = self.ocr(0.32, 0.14, 0.98, 0.94)
            hit = match_f2_row_in_boxes(boxes, candidate_names)
            if hit is not None:
                return hit
            if attempt < max_scrolls:
                self.scroll_relative(0.68, 0.60, -5)
                self.sleep(0.8)
        return None

    def _run_tacet_batch(self, target_sonata: str | None, policy: StaminaPolicy) -> int:
        from src.task.TacetTask import TacetTask

        tacet = self.get_task_by_class(TacetTask)
        manual_idx = int(self.config.get('Manual F2 Tacet Index', 0) or 0)
        claims = max(1, int(self.config.get('Tacet Claims per Batch', 2) or 2))

        def enter_matching_tacet():
            if manual_idx > 0:
                self.open_boss_book('wuyin')
                tacet.teleport_to_tacet(manual_idx - 1)
                return
            aliases = sonata_tacet_aliases(target_sonata) if target_sonata else ()
            if aliases:
                hit = self.resolve_f2_row_by_names('wuyin', aliases)
                if hit is not None:
                    self.click(hit, after_sleep=1.5)
                    return
                raise RuntimeError(
                    f'Could not OCR-locate Tacet Suppression for {target_sonata}; set Manual F2 Tacet Index.'
                )
            self.open_boss_book('wuyin')
            fallback_idx = max(0, int(tacet.config.get('Which Tacet Suppression to Farm', 1)) - 1)
            tacet.teleport_to_tacet(fallback_idx)

        spent = tacet.farm_tacet(
            config=tacet.config,
            enter_tacet=enter_matching_tacet,
            stamina_policy=policy,
            max_claims=claims,
        )
        self.info_incr('Stamina Used', spent)
        return spent

    def _run_boss_batch(self, boss_name: str | None) -> int:
        from src.task.FarmEchoTask import FarmEchoTask

        boss_task = self.get_task_by_class(FarmEchoTask)
        batch = max(1, int(self.config.get('4C Boss Kills per Batch', 5) or 5))
        tab_override = self.config.get('Manual F2 Boss Tab', 'Auto')
        category = boss_f2_category(boss_name or '') if tab_override == 'Auto' else tab_override
        manual_idx = int(self.config.get('Manual F2 Boss Index', 0) or 0)

        saved_cfg = dict(boss_task.config)
        try:
            boss_task.config['Repeat Farm Count'] = batch
            boss_task.config['Teleport to Boss'] = category
            if manual_idx > 0:
                if category == 'Weekly Challenge':
                    boss_task.config['Which Weekly Boss to Teleport'] = manual_idx
                elif category == 'Special Nightmare':
                    boss_task.config['Which Special Nightmare to Teleport'] = manual_idx
                else:
                    boss_task.config['Which Boss Challenge to Teleport'] = manual_idx
            elif boss_name:
                tab_key = 'weekly' if category == 'Weekly Challenge' else (
                    'mengyan' if category == 'Special Nightmare' else 'boss'
                )
                hit = self.resolve_f2_row_by_names(tab_key, localized_variants(boss_name))
                if hit is None:
                    raise RuntimeError(
                        f'Could not OCR-locate 4C Boss {boss_name}; set Manual F2 Boss Tab/Index.'
                    )
                self.click(hit, after_sleep=1.5)
                boss_task.config['Teleport to Boss'] = 'No'
            boss_task.run()
        finally:
            boss_task.config = saved_cfg
        return batch

    def _run_nightmare_batch(self, target_sonata: str | None) -> bool:
        from src.task.NightmareNestTask import NestTarget, NightmareNestTask

        nightmare = self.get_task_by_class(NightmareNestTask)
        if self.config.get('Clear All Daily Nests', False):
            self.run_task_by_class(NightmareNestTask)
            return True
        aliases = sonata_nightmare_aliases(target_sonata) if target_sonata else ()
        hit = self.resolve_f2_row_by_names('mengyan', aliases) or self.resolve_f2_row_by_names('canxiang', aliases)
        if hit is None:
            return False
        nightmare.combat_nest(NestTarget(hit, f'echo_builder:{target_sonata}'))
        return True

    def _upgrade_active_echo(
        self,
        bag: EchoBagAutomation,
        planner: EchoBuildPlanner,
        evaluator: EchoChecklistEvaluator,
        cards: Sequence[EchoCardSpec],
        candidate_slots: Sequence[int],
        candidate: EchoCandidate,
    ) -> str:
        """Enhance one echo across +5 checkpoints with multi-card mid-upgrade rebinding.

        Returns 'KEEP' | 'FAIL' | 'OUT_OF_MATERIALS'.
        """
        viable_slots = [idx for idx in candidate_slots if 0 <= idx < len(cards)]
        if not viable_slots:
            return 'FAIL'
        active_slot = viable_slots[0]
        if not bag.enter_enhance_screen():
            planner.set_in_progress_echo(
                InProgressEcho(
                    slot_index=active_slot,
                    name=candidate.name,
                    cost=candidate.cost,
                    sonata_set=candidate.sonata_set,
                    main_stat=candidate.main_stat,
                    level=candidate.level,
                    substats=candidate.substats,
                )
            )
            return 'OUT_OF_MATERIALS'

        current_level = candidate.level
        current_subs = candidate.substats
        while True:
            step = bag.enhance_one_step()
            if step.status == EnhanceStepStatus.OUT_OF_MATERIALS:
                planner.set_in_progress_echo(
                    InProgressEcho(
                        slot_index=active_slot,
                        name=candidate.name,
                        cost=candidate.cost,
                        sonata_set=candidate.sonata_set,
                        main_stat=candidate.main_stat,
                        level=current_level,
                        substats=current_subs,
                    )
                )
                return 'OUT_OF_MATERIALS'

            current_level = step.level
            current_subs = step.substats
            keep_slot: int | None = None
            still_viable: list[int] = []
            for idx in viable_slots:
                decision = evaluator.evaluate(cards[idx], current_subs)
                if decision.status == EvalStatus.KEEP and keep_slot is None:
                    keep_slot = idx
                if decision.status != EvalStatus.FAIL:
                    still_viable.append(idx)

            if keep_slot is not None:
                bag.lock_and_exit_enhance(f'echo_builder/slot{keep_slot + 1}')
                planner.mark_slot_completed(
                    keep_slot,
                    candidate.name,
                    candidate.cost,
                    candidate.sonata_set,
                    candidate.main_stat,
                    current_subs,
                )
                self.info_incr('Locked')
                done = sum(1 for s in planner.checkpoint.slots if s.status.value != 'PENDING')
                self.info_set('Progress', f'{done}/5')
                self.log_info(
                    f'Completed Card {keep_slot + 1}: {candidate.name} (+{current_level})',
                    notify=True,
                )
                return 'KEEP'

            if not still_viable:
                bag.discard_and_exit_enhance()
                planner.record_failed_echo(current_level)
                self.info_incr('Recycled')
                return 'FAIL'

            viable_slots = still_viable
            if active_slot not in viable_slots:
                active_slot = viable_slots[0]

    def run_orchestration(self, max_iterations: int = 200) -> PlannerActionKind:
        cards = self._build_cards()
        evaluator = self._build_evaluator()
        planner = self._build_planner(cards)
        bag = self._get_bag()
        policy = self._stamina_policy()
        max_pages = max(1, int(self.config.get('Max Bag Scan Pages', DEFAULT_MAX_BAG_SCAN_PAGES) or DEFAULT_MAX_BAG_SCAN_PAGES))
        today = date.today().isoformat()

        bag_exhausted = False
        out_of_materials = False
        last_kind = PlannerActionKind.STOP_EXHAUSTED

        for _ in range(max_iterations):
            has_stamina = False
            if (out_of_materials or bag_exhausted) and planner.enable_tacet:
                has_stamina = self._has_allowed_stamina(policy)
            action = planner.next_action(
                bag_exhausted=bag_exhausted,
                out_of_materials=out_of_materials,
                has_stamina=has_stamina,
                today=today,
            )
            last_kind = action.kind
            self.info_set('Action', action.kind.value)
            done = sum(1 for s in planner.checkpoint.slots if s.status.value != 'PENDING')
            self.info_set('Progress', f'{done}/5')

            if action.kind == PlannerActionKind.COMPLETE:
                self.log_info('All 5 Echo cards are completed or skipped!', notify=True)
                return action.kind

            if action.kind == PlannerActionKind.STOP_EXHAUSTED:
                self.log_info(f'Stopped: {action.reason}')
                return action.kind

            if action.kind == PlannerActionKind.SALVAGE_FAILED:
                salvaged = bag.salvage_discarded_leveled_echoes()
                planner.mark_salvage_done()
                if salvaged > 0:
                    out_of_materials = False
                continue

            if action.kind == PlannerActionKind.RESUME_IN_PROGRESS:
                target = planner.checkpoint.in_progress_echo
                found = bag.find_and_select_in_progress(target, max_pages=max_pages) if target else None
                if found is None:
                    planner.set_in_progress_echo(None)
                    continue
                compatible = planner.matching_pending_slots(found, require_level_zero=False)
                ordered_slots = [target.slot_index] if target.slot_index in compatible else []
                ordered_slots.extend(i for i in compatible if i not in ordered_slots)
                if not ordered_slots:
                    planner.set_in_progress_echo(None)
                    continue
                outcome = self._upgrade_active_echo(bag, planner, evaluator, cards, ordered_slots, found)
                if outcome == 'OUT_OF_MATERIALS':
                    out_of_materials = True
                elif outcome == 'KEEP':
                    bag_exhausted = False
                continue

            if action.kind == PlannerActionKind.UPGRADE_BAG:
                if not bag.open_echo_bag(sort_ascending=True):
                    bag_exhausted = True
                    continue
                picked = bag.scan_and_select_candidate(
                    lambda c: planner.matching_pending_slots(c, require_level_zero=True),
                    max_pages=max_pages,
                )
                if picked is None:
                    bag_exhausted = True
                    continue
                cand, slots = picked
                outcome = self._upgrade_active_echo(bag, planner, evaluator, cards, slots, cand)
                if outcome == 'OUT_OF_MATERIALS':
                    out_of_materials = True
                continue

            if action.kind == PlannerActionKind.FARM_NIGHTMARE:
                ran = self._run_nightmare_batch(action.target_sonata)
                planner.mark_nightmare_done(today)
                if ran:
                    bag_exhausted = False
                continue

            if action.kind == PlannerActionKind.FARM_4C_BOSS:
                self._run_boss_batch(action.target_boss)
                bag_exhausted = False
                continue

            if action.kind == PlannerActionKind.FARM_TACET:
                spent = self._run_tacet_batch(action.target_sonata, policy)
                if spent <= 0:
                    return PlannerActionKind.STOP_EXHAUSTED
                out_of_materials = False
                bag_exhausted = False
                continue

        return last_kind

    def run(self):
        self.ensure_main(time_out=30)
        return self.run_orchestration()
