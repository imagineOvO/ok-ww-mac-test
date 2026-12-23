"""Automated Prydwen-driven Character Echo Farmer & Upgrader task for OK-WW."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Sequence

from ok import Logger
from src.echo_builder.glossary import (
    boss_f2_category,
    localized_variants,
    sonata_nightmare_aliases,
    sonata_tacet_aliases,
)
from src.echo_builder.models import (
    EvalStatus,
    InProgressEcho,
    PlannerActionKind,
    PlannerObservation,
    QualityPreset,
    StaminaMode,
)
from src.echo_builder.planner import EchoBuildPlanner, PlannerConfig
from src.echo_builder.prydwen import DEFAULT_SNAPSHOT_PATH, PrydwenRepository
from src.echo_builder.scoring import CustomScoringConfig, EchoScorer
from src.task.BaseCombatTask import BaseCombatTask
from src.task.EchoBagAutomation import EchoBagAutomation, EnhanceStepStatus
from src.task.StaminaManager import StaminaPolicy, has_enough_stamina_to_enter
from src.task.task_icons import task_icon
from src.task.WWOneTimeTask import WWOneTimeTask

logger = Logger.get_logger(__name__)

BACKUP_STAMINA_OPTIONS: tuple[str, ...] = (
    StaminaMode.NONE.value,
    StaminaMode.WAVEPLATE_CRYSTAL.value,
    StaminaMode.CRYSTAL_SOLVENT.value,
    StaminaMode.BOTH.value,
)

SLOT_LABELS: tuple[str, ...] = (
    'Slot 1 (4C Main)',
    'Slot 2 (3C/4C)',
    'Slot 3 (3C/1C)',
    'Slot 4 (1C)',
    'Slot 5 (1C)',
)

_PROCEED_BTN_RE = re.compile(r'前往|直接挑戰|直接挑战|Proceed|Challenge|Go', re.IGNORECASE)


def _compact(text: str) -> str:
    return re.sub(r'[\s·•:：,，.。\'’"“”\-_/()（）\[\]【】]+', '', (text or '').lower())


def match_f2_row_in_boxes(boxes, candidate_names: Sequence[str]):
    """Find the action/proceed button aligned with any localized target row name."""
    if not boxes or not candidate_names:
        return None
    norm_targets = [_compact(n) for n in candidate_names if n and _compact(n)]
    if not norm_targets:
        return None

    buttons = [b for b in boxes if _PROCEED_BTN_RE.search(str(getattr(b, 'name', '')))]
    for box in boxes:
        text = str(getattr(box, 'name', ''))
        if _PROCEED_BTN_RE.search(text):
            continue
        comp = _compact(text)
        if not comp:
            continue
        if any(t in comp or (len(comp) >= 2 and comp in t) for t in norm_targets):
            if buttons:
                cy = box.center()[1]
                nearest = min(buttons, key=lambda b: abs(b.center()[1] - cy))
                if abs(nearest.center()[1] - cy) <= max(box.height * 2.5, 60):
                    return nearest
            return box
    return None


def _default_data_dir() -> Path:
    env_dir = os.environ.get('OK_WW_DATA_DIR')
    base = Path(env_dir) if env_dir else Path('.')
    return base / 'configs' / 'echo_builder'


def _load_catalog_options() -> tuple[list[str], list[str]]:
    try:
        repo = PrydwenRepository(
            cache_dir=_default_data_dir(),
            snapshot_path=DEFAULT_SNAPSHOT_PATH,
            remote_snapshot_url=None,
        )
        chars = sorted({c.name for c in repo.list_characters()})
        sets = repo.get_sonata_sets()
        if chars and sets:
            return chars, sets
    except Exception as error:
        logger.debug(f'Could not preload Prydwen snapshot options: {error}')
    return ['Jinhsi', 'The Shorekeeper', 'Phrolova', 'Aemeath', 'Anna'], ['Celestial Light', 'Rejuvenating Glow']


class CharacterEchoTask(WWOneTimeTask, BaseCombatTask):
    """Build a complete 5-piece Echo set for one character using Prydwen recommendations."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '✨ Character Echo Builder (Prydwen)'
        self.icon = task_icon('echo-upgrade')
        self.group_name = 'Echo Management'
        self.group_icon = task_icon('category-echo')
        self.description = (
            'Farm, staged-upgrade, score, early-prune, smart-recycle, and lock a complete '
            '5-piece Echo set for one character using Prydwen build data.'
        )
        self.supported_languages = ['zh_TW', 'zh_CN', 'en_US']

        char_options, sonata_options = _load_catalog_options()
        default_char = 'Jinhsi' if 'Jinhsi' in char_options else char_options[0]

        self.default_config.update({
            'Character': default_char,
            'Build / Sonata Set': 'Auto (Prydwen #1)',
            'Secondary 2pc Set': 'Auto (Prydwen #1)',
            'Cost Layout': '4-3-3-1-1',
            '4C Main Stat': 'Auto (Prydwen)',
            '3C Main Stat': 'Auto (Prydwen)',
            'Quality Preset': QualityPreset.GOOD.value,
            'Custom Min Score': 56.0,
            'Custom Min Useful Substats': 3,
            'Custom Require Double Crit': True,
            'Custom Strict Early Cut': True,
            'Backup Stamina Mode': StaminaMode.WAVEPLATE_CRYSTAL.value,
            'Skip Completed Slots': [],
            'Reset Saved Progress': False,
            'Enable 4C Boss Farm': True,
            '4C Boss Kills per Batch': 5,
            'Enable Nightmare Nest Farm': True,
            'Clear All Daily Nests': False,
            'Enable Tacet Farm': True,
            'Tacet Claims per Batch': 2,
            'Refresh Prydwen Data': False,
            'Manual F2 Tacet Index': 0,
            'Manual F2 Boss Tab': 'Auto',
            'Manual F2 Boss Index': 0,
            'Manual F2 Nightmare Index': 0,
        })

        self.config_type = {
            'Character': {'type': 'drop_down', 'options': char_options},
            'Build / Sonata Set': {
                'type': 'drop_down',
                'options': ['Auto (Prydwen #1)', 'Auto (Prydwen #2)', 'Auto (Prydwen #3)', *sonata_options],
            },
            'Secondary 2pc Set': {
                'type': 'drop_down',
                'options': ['Auto (Prydwen #1)', *sonata_options],
            },
            'Cost Layout': {'type': 'drop_down', 'options': ['4-3-3-1-1', '4-4-1-1-1']},
            '4C Main Stat': {
                'type': 'drop_down',
                'options': ['Auto (Prydwen)', 'CRIT Rate', 'CRIT DMG', 'HP%', 'ATK%', 'Healing Bonus'],
            },
            '3C Main Stat': {
                'type': 'drop_down',
                'options': ['Auto (Prydwen)', 'Element DMG', 'ATK%', 'Energy Regen', 'HP%'],
            },
            'Quality Preset': {
                'type': 'drop_down',
                'options': [p.value for p in QualityPreset],
                'sub_configs': {
                    'Custom': [
                        'Custom Min Score',
                        'Custom Min Useful Substats',
                        'Custom Require Double Crit',
                        'Custom Strict Early Cut',
                    ],
                },
            },
            'Backup Stamina Mode': {'type': 'drop_down', 'options': list(BACKUP_STAMINA_OPTIONS)},
            'Skip Completed Slots': {'type': 'multi_selection', 'options': list(SLOT_LABELS)},
            'Manual F2 Boss Tab': {
                'type': 'drop_down',
                'options': ['Auto', 'Boss Challenge', 'Weekly Challenge', 'Special Nightmare'],
            },
        }

        self.config_description = {
            'Character': 'Target character whose Prydwen Echo build will be farmed and upgraded.',
            'Build / Sonata Set': 'Choose an Auto Prydwen rank or override the primary Sonata set.',
            'Secondary 2pc Set': '2-piece partner set for 3pc+2pc builds.',
            'Cost Layout': '4-3-3-1-1 (default) or 4-4-1-1-1 (auto-pairs CR + CD in Auto mode).',
            '4C Main Stat': 'Optional override for 4-Cost main stat (useful for weapon balancing).',
            '3C Main Stat': 'Optional override for 3-Cost main stat.',
            'Quality Preset': 'Target Echo Fit Score tier (Usable / Good / Endgame / Custom).',
            'Custom Min Score': 'Minimum 0-100 Echo Fit Score for Custom preset.',
            'Custom Min Useful Substats': 'Minimum useful substats (weight >= 0.35) for Custom preset.',
            'Custom Require Double Crit': 'Require both CRIT Rate and CRIT DMG for Custom preset.',
            'Custom Strict Early Cut': 'Stop immediately at +5 on a dead stat or +10 with 0 useful stats.',
            'Backup Stamina Mode': 'Choose None, Waveplate Crystal, Crystal Solvent, or Both (never Astrite).',
            'Skip Completed Slots': 'Slots you already own and want to skip in this character build.',
            'Reset Saved Progress': 'Clear the saved 5-slot checklist for this character on start.',
            'Enable 4C Boss Farm': 'Farm the character main 4C Boss when Bag lacks matching 4C candidates.',
            '4C Boss Kills per Batch': 'Number of 4C Boss kills before returning to Bag to upgrade drops.',
            'Enable Nightmare Nest Farm': 'Farm matching daily Nightmare Nest (0 Waveplates) when eligible.',
            'Clear All Daily Nests': 'Run the full NightmareNestTask instead of targeting one Sonata nest.',
            'Enable Tacet Farm': 'Farm matching Tacet Suppression for 3C/1C echoes, EXP Tubes, and Tuners.',
            'Tacet Claims per Batch': 'Number of Tacet claims before returning to Bag to upgrade drops.',
            'Refresh Prydwen Data': 'Force sync from the GitHub snapshot mirror before starting.',
            'Manual F2 Tacet Index': 'Optional manual F2 Tacet row index (0 = auto OCR matching).',
            'Manual F2 Boss Tab': 'Optional F2 tab override for 4C Boss lookup (Auto uses glossary).',
            'Manual F2 Boss Index': 'Optional manual F2 Boss row index (0 = auto OCR matching).',
            'Manual F2 Nightmare Index': 'Optional manual F2 Nightmare Nest index (0 = auto OCR matching).',
        }

        self._bag: EchoBagAutomation | None = None
        self._progress_dir: Path | None = None
        self._cache_dir: Path | None = None

    def _get_dirs(self) -> tuple[Path, Path]:
        base = self._progress_dir or _default_data_dir()
        cache = self._cache_dir or base
        return base, cache

    def _get_bag(self) -> EchoBagAutomation:
        if self._bag is None:
            self._bag = EchoBagAutomation(self)
        return self._bag

    def _build_scorer(self, build) -> EchoScorer:
        preset_str = self.config.get('Quality Preset', QualityPreset.GOOD.value)
        preset = next((p for p in QualityPreset if p.value == preset_str), QualityPreset.GOOD)
        custom = CustomScoringConfig(
            min_score=float(self.config.get('Custom Min Score', 56.0)),
            min_useful_substats=int(self.config.get('Custom Min Useful Substats', 3)),
            require_double_crit=bool(self.config.get('Custom Require Double Crit', True)),
            strict_early_cut=bool(self.config.get('Custom Strict Early Cut', True)),
        )
        return EchoScorer(build, preset=preset, custom=custom)

    def _build_planner(self, build, catalog) -> EchoBuildPlanner:
        progress_dir, _ = self._get_dirs()
        skipped_labels = set(self.config.get('Skip Completed Slots') or ())
        skipped_indices = tuple(idx for idx, lbl in enumerate(SLOT_LABELS) if lbl in skipped_labels)
        cfg = PlannerConfig(
            character_slug=build.slug,
            sonata_choice=self.config.get('Build / Sonata Set', 'Auto (Prydwen #1)'),
            secondary_2pc_choice=self.config.get('Secondary 2pc Set', 'Auto (Prydwen #1)'),
            cost_layout=self.config.get('Cost Layout', '4-3-3-1-1'),
            main_stat_4c_override=self.config.get('4C Main Stat', 'Auto (Prydwen)'),
            main_stat_3c_override=self.config.get('3C Main Stat', 'Auto (Prydwen)'),
            skipped_slots=skipped_indices,
            enable_4c_boss=bool(self.config.get('Enable 4C Boss Farm', True)),
            enable_nightmare=bool(self.config.get('Enable Nightmare Nest Farm', True)),
            enable_tacet=bool(self.config.get('Enable Tacet Farm', True)),
            manual_tacet_index=int(self.config.get('Manual F2 Tacet Index', 0) or 0),
        )
        return EchoBuildPlanner(
            build=build,
            config=cfg,
            progress_dir=progress_dir,
            echo_catalog=catalog,
            reset_progress=bool(self.config.get('Reset Saved Progress', False)),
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
        scorer: EchoScorer,
        slot_index: int,
        candidate,
    ) -> str:
        """Enhance one echo across +5 checkpoints. Returns 'KEEP' | 'FAIL' | 'OUT_OF_MATERIALS'."""
        if not bag.enter_enhance_screen():
            return 'OUT_OF_MATERIALS'
        current_level = candidate.level
        current_subs = candidate.substats
        while True:
            step = bag.enhance_one_step(direct_feed_discarded=False)
            if step.status == EnhanceStepStatus.OUT_OF_MATERIALS:
                planner.set_in_progress_echo(
                    InProgressEcho(
                        slot_index=slot_index,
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
            decision = scorer.evaluate(current_subs)
            if decision.status.value == 'FAIL':
                bag.discard_and_exit_enhance()
                planner.record_failed_echo(current_level)
                self.info_incr('Recycled')
                return 'FAIL'
            if decision.status.value == 'KEEP':
                bag.lock_and_exit_enhance(f'echo_builder/{planner.build.slug}_slot{slot_index + 1}')
                planner.mark_slot_completed(
                    slot_index, candidate.name, candidate.main_stat, candidate.sonata_set, decision.score
                )
                self.info_incr('Locked')
                done_count = sum(1 for s in planner.progress.slots if s.status.value != 'PENDING')
                self.info_set('Progress', f'{done_count}/5')
                self.log_info(
                    f'Completed Slot {slot_index + 1}: {candidate.name} ({decision.score:.1f}/100)',
                    notify=True,
                )
                return 'KEEP'

    def run_orchestration(self, max_iterations: int = 200) -> PlannerActionKind:
        _, cache_dir = self._get_dirs()
        repo = PrydwenRepository(cache_dir=cache_dir, snapshot_path=DEFAULT_SNAPSHOT_PATH)
        force_refresh = bool(self.config.get('Refresh Prydwen Data', False))
        build = repo.get_build(self.config.get('Character', 'Jinhsi'), force_refresh=force_refresh)
        catalog = repo.get_echo_catalog(force_refresh=False)
        scorer = self._build_scorer(build)
        planner = self._build_planner(build, catalog)
        policy = self._stamina_policy()
        bag = self._get_bag()

        self.info_set('Character', build.name)
        self.info_set('Sonata Set', planner.progress.primary_sonata_set)
        self.info_set('Checked', 0)
        self.info_set('Locked', 0)
        self.info_set('Recycled', 0)
        self.info_set('Stamina Used', 0)

        bag_exhausted = False
        out_of_materials = False
        nightmare_done_today = False

        for _ in range(max_iterations):
            done_count = sum(1 for s in planner.progress.slots if s.status.value != 'PENDING')
            self.info_set('Progress', f'{done_count}/5')
            has_stamina = self._has_allowed_stamina(policy) if (bag_exhausted or out_of_materials) else True
            obs = PlannerObservation(
                bag_exhausted=bag_exhausted,
                out_of_materials=out_of_materials,
                has_allowed_stamina=has_stamina,
                has_discarded_leveled_echoes=bool(planner.progress.pending_salvage_levels),
                nightmare_done_today=nightmare_done_today,
            )
            action = planner.next_action(obs)
            self.info_set('Phase', action.kind.value)

            if action.kind == PlannerActionKind.COMPLETE:
                self.info_set('Stop Reason', action.reason)
                self.log_info(f'{build.name} 5-piece Echo set complete!', notify=True)
                return PlannerActionKind.COMPLETE

            if action.kind == PlannerActionKind.STOP_EXHAUSTED:
                self.info_set('Stop Reason', action.reason)
                self.log_info(f'Stopped: {action.reason}', notify=True)
                return PlannerActionKind.STOP_EXHAUSTED

            if action.kind == PlannerActionKind.SALVAGE_FAILED:
                bag.salvage_discarded_leveled_echoes()
                planner.clear_salvage_queue()
                out_of_materials = False
                continue

            if action.kind == PlannerActionKind.RESUME_IN_PROGRESS:
                target = planner.progress.in_progress_echo
                found = bag.find_and_select_in_progress(target)
                if found is None:
                    planner.set_in_progress_echo(None)
                    continue
                res = self._upgrade_active_echo(bag, planner, scorer, target.slot_index, found)
                if res == 'OUT_OF_MATERIALS':
                    out_of_materials = True
                continue

            if action.kind == PlannerActionKind.UPGRADE_BAG:
                if not bag.open_echo_bag(sort_ascending=True):
                    bag_exhausted = True
                    continue
                match = bag.scan_and_select_candidate(planner.match_candidate)
                if match is None:
                    bag_exhausted = True
                    continue
                cand, slot_idx = match
                self.info_incr('Checked')
                res = self._upgrade_active_echo(bag, planner, scorer, slot_idx, cand)
                if res == 'OUT_OF_MATERIALS':
                    out_of_materials = True
                continue

            if action.kind == PlannerActionKind.FARM_NIGHTMARE:
                nightmare_done_today = True
                if self._run_nightmare_batch(action.target_sonata):
                    bag_exhausted = False
                continue

            if action.kind == PlannerActionKind.FARM_4C_BOSS:
                kills = self._run_boss_batch(action.target_boss)
                if kills > 0:
                    bag_exhausted = False
                else:
                    self.config['Enable 4C Boss Farm'] = False
                continue

            if action.kind == PlannerActionKind.FARM_TACET:
                spent = self._run_tacet_batch(action.target_sonata, policy)
                if spent > 0:
                    out_of_materials = False
                    bag_exhausted = False
                continue

        return PlannerActionKind.STOP_EXHAUSTED

    def run(self):
        super().run()
        self.ensure_main(time_out=180)
        return self.run_orchestration()
