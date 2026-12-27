import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.echo_builder.evaluator import EchoChecklistEvaluator
from src.echo_builder.models import (
    ChecklistRuleConfig,
    EchoCandidate,
    EchoCardSpec,
    InProgressEcho,
    MainStatId,
    PlannerActionKind,
    SlotStatus,
    StaminaMode,
    SubstatId,
)
from src.echo_builder.planner import EchoBuildPlanner, load_checkpoint
from src.task.CharacterEchoTask import CharacterEchoTask
from src.task.EchoBagAutomation import EnhanceStepResult, EnhanceStepStatus


def _make_task(data_dir: Path) -> CharacterEchoTask:
    task = CharacterEchoTask(MagicMock(), None)
    task.tr = str
    task.info = {}
    task.config = dict(task.default_config)
    task.log_info = MagicMock()
    task.log_warning = MagicMock()
    task.log_error = MagicMock()
    task.info_set = lambda k, v: task.info.__setitem__(k, v)
    task.info_incr = lambda k, inc=1: task.info.__setitem__(k, task.info.get(k, 0) + inc)
    task.ensure_main = MagicMock()
    task._get_data_dir = MagicMock(return_value=data_dir)
    return task


class TestCharacterEchoTask(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_config_defaults_and_echo_cards_type(self):
        task = CharacterEchoTask(MagicMock(), None)
        self.assertEqual(task.group_name, 'Echo Management')
        self.assertEqual(task.config_type['Echo Cards'], {'type': 'echo_cards'})
        self.assertEqual(len(task.default_config['Echo Cards']), 5)
        self.assertEqual(task.default_config['Max Bag Scan Pages'], 12)
        self.assertEqual(task.default_config['Backup Stamina Mode'], StaminaMode.NONE.value)
        self.assertNotIn('Reset Saved Progress', task.default_config)

    def test_multi_card_mid_upgrade_rebinding_keeps_echo_for_other_slot(self):
        cards = [
            EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
            EchoCardSpec(1, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG, SubstatId.SKILL_DMG)),
            EchoCardSpec(2, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG, SubstatId.HEAVY_DMG)),
            EchoCardSpec(3, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
            EchoCardSpec(4, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
        ]
        planner = EchoBuildPlanner(cards, self.data_dir)
        evaluator = EchoChecklistEvaluator(ChecklistRuleConfig(min_useful_substats=3))
        task = _make_task(self.data_dir)

        bag = MagicMock()
        bag.enter_enhance_screen.return_value = True
        # Step +5 rolls Heavy DMG: Card 1 (Skill) fails immediately; Card 2 (Heavy) continues!
        steps = [
            EnhanceStepResult(EnhanceStepStatus.OK, 5, ((SubstatId.HEAVY_DMG, 8.6),)),
            EnhanceStepResult(EnhanceStepStatus.OK, 10, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5))),
            EnhanceStepResult(EnhanceStepStatus.OK, 15, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0))),
            EnhanceStepResult(EnhanceStepStatus.OK, 20, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0), (SubstatId.DEF_FLAT, 40.0))),
            EnhanceStepResult(EnhanceStepStatus.OK, 25, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0), (SubstatId.DEF_FLAT, 40.0), (SubstatId.HP_FLAT, 390.0))),
        ]
        bag.enhance_one_step.side_effect = steps

        cand = EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=0)
        outcome = task._upgrade_active_echo(bag, planner, evaluator, cards, [1, 2], cand)
        self.assertEqual(outcome, 'KEEP')
        bag.discard_and_exit_enhance.assert_not_called()
        bag.lock_and_exit_enhance.assert_called_once()
        self.assertEqual(planner.checkpoint.slots[1].status, SlotStatus.PENDING)
        self.assertEqual(planner.checkpoint.slots[2].status, SlotStatus.COMPLETED)
        self.assertEqual(planner.checkpoint.slots[2].echo_name, 'Capitaneus')

    def test_out_of_materials_saves_rebound_slot_and_resumes_across_restart(self):
        cards = [
            EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
            EchoCardSpec(1, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG, SubstatId.SKILL_DMG)),
            EchoCardSpec(2, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG, SubstatId.HEAVY_DMG)),
            EchoCardSpec(3, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
            EchoCardSpec(4, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
        ]
        task = _make_task(self.data_dir)
        task.config['Echo Cards'] = [c.to_dict() for c in cards]
        task.config['Enable Tacet Farm'] = False
        task.config['Enable 4C Boss Farm'] = False
        task.config['Enable Nightmare Nest Farm'] = False

        bag = MagicMock()
        bag.open_echo_bag.return_value = True
        bag.enter_enhance_screen.return_value = True
        cand = EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=0)
        bag.scan_and_select_candidate.return_value = (cand, [1, 2])
        bag.enhance_one_step.side_effect = [
            EnhanceStepResult(EnhanceStepStatus.OK, 5, ((SubstatId.HEAVY_DMG, 8.6),)),
            EnhanceStepResult(EnhanceStepStatus.OUT_OF_MATERIALS, 5, message='no tubes'),
        ]
        task._get_bag = MagicMock(return_value=bag)
        task._has_allowed_stamina = MagicMock(return_value=False)

        result = task.run_orchestration(max_iterations=10)
        self.assertEqual(result, PlannerActionKind.STOP_EXHAUSTED)
        saved = load_checkpoint(self.data_dir)
        self.assertIsNotNone(saved.in_progress_echo)
        # Rebound to slot 2 before saving out-of-materials checkpoint!
        self.assertEqual(saved.in_progress_echo.slot_index, 2)
        self.assertEqual(saved.in_progress_echo.level, 5)

        # Simulate app restart: new task instance resumes in_progress_echo and finishes slot 2.
        task2 = _make_task(self.data_dir)
        task2.config['Echo Cards'] = [c.to_dict() for c in cards]
        task2.config['Enable Tacet Farm'] = False
        task2.config['Enable 4C Boss Farm'] = False
        task2.config['Enable Nightmare Nest Farm'] = False
        bag2 = MagicMock()
        bag2.open_echo_bag.return_value = True
        bag2.enter_enhance_screen.return_value = True
        bag2.find_and_select_in_progress.return_value = EchoCandidate(
            'Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=5,
            substats=((SubstatId.HEAVY_DMG, 8.6),),
        )
        bag2.enhance_one_step.side_effect = [
            EnhanceStepResult(EnhanceStepStatus.OK, 10, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5))),
            EnhanceStepResult(EnhanceStepStatus.OK, 15, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0))),
            EnhanceStepResult(EnhanceStepStatus.OK, 20, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0), (SubstatId.DEF_FLAT, 40.0))),
            EnhanceStepResult(EnhanceStepStatus.OK, 25, ((SubstatId.HEAVY_DMG, 8.6), (SubstatId.CRIT_RATE, 7.5), (SubstatId.CRIT_DMG, 15.0), (SubstatId.DEF_FLAT, 40.0), (SubstatId.HP_FLAT, 390.0))),
        ]
        bag2.scan_and_select_candidate.return_value = None
        task2._get_bag = MagicMock(return_value=bag2)
        task2._has_allowed_stamina = MagicMock(return_value=False)

        result2 = task2.run_orchestration(max_iterations=10)
        self.assertEqual(result2, PlannerActionKind.STOP_EXHAUSTED)
        reloaded = load_checkpoint(self.data_dir)
        self.assertEqual(reloaded.slots[2].status, SlotStatus.COMPLETED)
        self.assertIsNone(reloaded.in_progress_echo)

    def test_nightmare_only_tacet_fallback_uses_none_sonata(self):
        cards = [
            EchoCardSpec(0, 4, 'Dream of the Lost', 'Nightmare: Hecate', MainStatId.CRIT_RATE),
            EchoCardSpec(1, 3, 'Dream of the Lost', 'Any', MainStatId.HAVOC_DMG),
            EchoCardSpec(2, 3, 'Dream of the Lost', 'Any', MainStatId.HAVOC_DMG),
            EchoCardSpec(3, 1, 'Dream of the Lost', 'Any', MainStatId.ATK_PCT),
            EchoCardSpec(4, 1, 'Dream of the Lost', 'Any', MainStatId.ATK_PCT),
        ]
        task = _make_task(self.data_dir)
        task.config['Echo Cards'] = [c.to_dict() for c in cards]
        task.config['Enable 4C Boss Farm'] = False
        task.config['Enable Nightmare Nest Farm'] = False

        bag = MagicMock()
        bag.open_echo_bag.return_value = True
        bag.enter_enhance_screen.return_value = False
        bag.scan_and_select_candidate.return_value = (
            EchoCandidate('Nightmare: Hecate', 4, 'Dream of the Lost', MainStatId.CRIT_RATE, level=0),
            [0],
        )
        task._get_bag = MagicMock(return_value=bag)
        task._has_allowed_stamina = MagicMock(side_effect=[True, False])
        task._run_tacet_batch = MagicMock(return_value=60)

        res = task.run_orchestration(max_iterations=10)
        self.assertEqual(res, PlannerActionKind.STOP_EXHAUSTED)
        task._run_tacet_batch.assert_called_once()
        self.assertIsNone(task._run_tacet_batch.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
