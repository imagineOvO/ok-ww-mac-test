import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import config as app_config
from src.echo_builder.models import (
    EchoCandidate,
    MainStatId,
    PlannerActionKind,
    StaminaMode,
    SubstatId,
)
from src.task.CharacterEchoTask import (
    BACKUP_STAMINA_OPTIONS,
    CharacterEchoTask,
    match_f2_row_in_boxes,
)
from src.task.EchoBagAutomation import EnhanceStepResult, EnhanceStepStatus


class _Box:
    def __init__(self, name, x=450, y=300, width=180, height=32):
        self.name = name
        self.x = x
        self.y = y
        self.width = width
        self.height = height

    def center(self):
        return (self.x + self.width / 2, self.y + self.height / 2)


def _make_executor():
    ex = MagicMock()
    ex.scene = MagicMock()
    return ex


def _make_task(tmp_dir: str, overrides: dict | None = None) -> CharacterEchoTask:
    task = CharacterEchoTask(executor=_make_executor(), app=None)
    task.config = dict(task.default_config)
    task.config['Reset Saved Progress'] = True
    if overrides:
        task.config.update(overrides)
    task._progress_dir = Path(tmp_dir)
    task._cache_dir = Path(tmp_dir) / 'cache'
    task.info = {}
    task.info_set = lambda k, v: task.info.__setitem__(k, v)
    task.info_get = lambda k, d=0: task.info.get(k, d)
    task.info_incr = lambda k, v=1: task.info.__setitem__(k, task.info.get(k, 0) + v)
    task.notifications = []
    task.log_info = lambda msg, notify=False: task.notifications.append((msg, notify))
    task.log_warning = lambda msg, notify=False: task.notifications.append((msg, notify))
    task.log_error = lambda msg, notify=False: task.notifications.append((msg, notify))
    task.ensure_main = MagicMock()
    task.sleep = MagicMock()
    return task


class TestCharacterEchoTask(unittest.TestCase):
    def test_task_registered_and_config_schema_complete(self):
        tasks = app_config.config['onetime_tasks']
        self.assertIn(['src.task.CharacterEchoTask', 'CharacterEchoTask'], tasks)

        task = CharacterEchoTask(executor=_make_executor(), app=None)
        self.assertEqual(task.group_name, 'Echo Management')
        self.assertEqual(task.supported_languages, ['zh_TW', 'zh_CN', 'en_US'])
        self.assertIn('Character', task.config_type)
        self.assertGreaterEqual(len(task.config_type['Character']['options']), 60)
        self.assertEqual(task.config_type['Backup Stamina Mode']['options'], list(BACKUP_STAMINA_OPTIONS))
        self.assertIn('Custom', task.config_type['Quality Preset']['sub_configs'])
        self.assertEqual(len(task.config_type['Skip Completed Slots']['options']), 5)
        for key in task.default_config:
            self.assertIn(key, task.config_description, f'Missing config_description for {key}')

    def test_multilang_f2_ocr_row_matching(self):
        boxes_tw = [
            _Box('浮星祛暗', 450, 260),
            _Box('前往', 1520, 265, width=90),
            _Box('沉日劫明', 450, 420),
            _Box('前往', 1520, 425, width=90),
        ]
        hit_tw = match_f2_row_in_boxes(boxes_tw, ('Celestial Light', '浮星祛暗'))
        self.assertIsNotNone(hit_tw)
        self.assertEqual(hit_tw.x, 1520)

        boxes_en = [
            _Box('Celestial Light Tacet Field', 450, 260),
            _Box('Proceed', 1520, 265, width=90),
        ]
        hit_en = match_f2_row_in_boxes(boxes_en, ('Celestial Light', '浮星祛暗'))
        self.assertIsNotNone(hit_en)
        self.assertEqual(hit_en.x, 1520)

        boxes_cn = [
            _Box('隐世回光', 450, 320),
            _Box('直接挑战', 1520, 325, width=100),
        ]
        hit_cn = match_f2_row_in_boxes(boxes_cn, ('Rejuvenating Glow', '隱世回光', '隐世回光'))
        self.assertIsNotNone(hit_cn)
        self.assertEqual(hit_cn.x, 1520)

    def test_full_orchestration_flow_reaches_5_of_5_with_recycle_and_refuel(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = _make_task(tmp, {
                'Character': 'Jinhsi',
                'Quality Preset': 'Good',
                'Backup Stamina Mode': StaminaMode.WAVEPLATE_CRYSTAL.value,
                'Skip Completed Slots': [
                    'Slot 3 (3C/1C)',
                    'Slot 4 (1C)',
                    'Slot 5 (1C)',
                ],
            })
            bag = MagicMock()
            # 1st scan returns +0 Jué (slot 0) which fails at +15 -> triggers immediate salvage.
            # 2nd scan returns +0 Jué (slot 0) which hits OUT_OF_MATERIALS at +10 -> Tacet refuel -> resume -> KEEP!
            # 3rd scan returns None (bag exhausted) -> 4C/3C farm -> returns Lightcrusher (slot 1) -> KEEP!
            jue = EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, level=0)
            lightcrusher = EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=0)
            scan_results = [(jue, 0), (jue, 0), None, (lightcrusher, 1)]
            scan_idx = {'i': 0}

            def fake_scan(_matcher):
                res = scan_results[scan_idx['i']] if scan_idx['i'] < len(scan_results) else None
                scan_idx['i'] += 1
                return res

            bag.open_echo_bag.return_value = True
            bag.enter_enhance_screen.return_value = True
            bag.scan_and_select_candidate.side_effect = fake_scan
            bag.find_and_select_in_progress.return_value = EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, level=10)
            bag.salvage_discarded_leveled_echoes.return_value = 1

            step_seq = [
                # Jué #1: +5 ok -> +10 ok -> +15 FAIL (3 dead/low stats -> triggers immediate salvage)
                EnhanceStepResult(EnhanceStepStatus.OK, 5, ((SubstatId.CRIT_RATE, 6.3),)),
                EnhanceStepResult(EnhanceStepStatus.OK, 10, ((SubstatId.CRIT_RATE, 6.3), (SubstatId.DEF_FLAT, 40.0))),
                EnhanceStepResult(EnhanceStepStatus.OK, 15, ((SubstatId.DEF_PCT, 8.1), (SubstatId.DEF_FLAT, 40.0), (SubstatId.HP_FLAT, 320.0))),
                # Jué #2: +5 ok -> +10 ok -> OUT_OF_MATERIALS
                EnhanceStepResult(EnhanceStepStatus.OK, 5, ((SubstatId.CRIT_RATE, 9.3),)),
                EnhanceStepResult(EnhanceStepStatus.OK, 10, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6))),
                EnhanceStepResult(EnhanceStepStatus.OUT_OF_MATERIALS, 10, ()),
                # Resumed Jué #2: +15 -> +20 -> +25 KEEP
                EnhanceStepResult(EnhanceStepStatus.OK, 15, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4))),
                EnhanceStepResult(EnhanceStepStatus.OK, 20, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4), (SubstatId.SKILL_DMG, 9.4))),
                EnhanceStepResult(EnhanceStepStatus.OK, 25, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4), (SubstatId.SKILL_DMG, 9.4), (SubstatId.ENERGY_REGEN, 10.0))),
                # Lightcrusher (Slot 1): +5..+25 KEEP
                EnhanceStepResult(EnhanceStepStatus.OK, 5, ((SubstatId.CRIT_RATE, 9.3),)),
                EnhanceStepResult(EnhanceStepStatus.OK, 10, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6))),
                EnhanceStepResult(EnhanceStepStatus.OK, 15, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4))),
                EnhanceStepResult(EnhanceStepStatus.OK, 20, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4), (SubstatId.SKILL_DMG, 9.4))),
                EnhanceStepResult(EnhanceStepStatus.OK, 25, ((SubstatId.CRIT_RATE, 9.3), (SubstatId.CRIT_DMG, 18.6), (SubstatId.ATK_PCT, 9.4), (SubstatId.SKILL_DMG, 9.4), (SubstatId.ENERGY_REGEN, 10.0))),
            ]
            bag.enhance_one_step.side_effect = step_seq

            task._bag = bag
            task._run_tacet_batch = MagicMock(return_value=60)
            task._run_boss_batch = MagicMock(return_value=5)
            task._run_nightmare_batch = MagicMock(return_value=True)
            task._has_allowed_stamina = MagicMock(return_value=True)

            result = task.run_orchestration(max_iterations=25)
            self.assertEqual(result, PlannerActionKind.COMPLETE)
            bag.salvage_discarded_leveled_echoes.assert_called()
            task._run_tacet_batch.assert_called()
            bag.lock_and_exit_enhance.assert_called()
            self.assertEqual(task.info.get('Locked'), 2)
            self.assertTrue(any(n for _, n in task.notifications))

    def test_stops_exhausted_across_all_four_stamina_modes(self):
        for mode in StaminaMode:
            with self.subTest(mode=mode.value), tempfile.TemporaryDirectory() as tmp:
                task = _make_task(tmp, {'Backup Stamina Mode': mode.value})
                bag = MagicMock()
                bag.open_echo_bag.return_value = True
                bag.scan_and_select_candidate.return_value = None
                task._bag = bag
                task._has_allowed_stamina = MagicMock(return_value=False)
                task._run_boss_batch = MagicMock(return_value=0)
                task.config['Enable 4C Boss Farm'] = False
                res = task.run_orchestration(max_iterations=10)
                self.assertEqual(res, PlannerActionKind.STOP_EXHAUSTED)
                self.assertTrue(any(n for _, n in task.notifications))


if __name__ == '__main__':
    unittest.main()
