import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.echo_builder.models import (
    BuildCheckpoint,
    EchoCardSpec,
    InProgressEcho,
    MainStatId,
    SlotStatus,
    SubstatId,
    default_echo_cards,
    parse_echo_cards,
)
from src.echo_builder.planner import EchoBuildPlanner, load_checkpoint
from src.macos_support.echo_cards_editor import (
    apply_substats_to_all_cards,
    checkpoint_summary_text,
    effective_min_note,
    slot_badge_text,
    sync_cards_and_checkpoint,
    update_card_field,
)


class TestEchoCardsEditorLogic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_update_card_field_cost_clamps_main_stat_and_resets_boss_4c(self):
        cards = default_echo_cards()
        self.assertEqual(cards[0]['cost'], 4)
        self.assertEqual(cards[0]['main_stat'], MainStatId.CRIT_RATE.value)
        self.assertEqual(cards[0]['boss_4c'], 'Jué')

        updated = update_card_field(cards, 0, 'cost', 1)
        self.assertEqual(updated[0]['cost'], 1)
        self.assertEqual(updated[0]['main_stat'], MainStatId.ATK_PCT.value)
        self.assertEqual(updated[0]['boss_4c'], 'Any')

        updated_4c = update_card_field(updated, 1, 'cost', 4)
        self.assertEqual(updated_4c[1]['cost'], 4)
        self.assertEqual(updated_4c[1]['main_stat'], MainStatId.CRIT_RATE.value)

    def test_apply_substats_to_all_cards_preserves_completed_checkpoints(self):
        cards = default_echo_cards()
        planner = EchoBuildPlanner(parse_echo_cards(cards), self.data_dir)
        planner.mark_slot_completed(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, [])

        new_subs = [SubstatId.CRIT_RATE.value, SubstatId.CRIT_DMG.value, SubstatId.SKILL_DMG.value]
        updated = apply_substats_to_all_cards(cards, new_subs)
        for c in updated:
            self.assertEqual(c['useful_substats'], new_subs)

        cp = sync_cards_and_checkpoint(self.data_dir, updated)
        self.assertEqual(cp.slots[0].status, SlotStatus.COMPLETED)

    def test_sync_cards_single_card_invalidation(self):
        cards = default_echo_cards()
        planner = EchoBuildPlanner(parse_echo_cards(cards), self.data_dir)
        planner.mark_slot_completed(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, [])
        planner.mark_slot_completed(1, 'Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, [])

        updated = update_card_field(cards, 1, 'sonata_set', 'Molten Rift')
        cp = sync_cards_and_checkpoint(self.data_dir, updated)
        self.assertEqual(cp.slots[0].status, SlotStatus.COMPLETED)
        self.assertEqual(cp.slots[1].status, SlotStatus.PENDING)
        self.assertEqual(load_checkpoint(self.data_dir).slots[1].status, SlotStatus.PENDING)

    def test_summary_badge_and_effective_min_note(self):
        cards = default_echo_cards()
        cp = BuildCheckpoint()
        self.assertEqual(checkpoint_summary_text(cp, 'en_US'), 'Checkpoint: 0 / 5 completed')
        self.assertEqual(slot_badge_text(cp, 0, 'en_US'), 'Pending')

        cp.in_progress_echo = InProgressEcho(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, 15)
        self.assertEqual(slot_badge_text(cp, 0, 'en_US'), 'In Progress +15')
        self.assertEqual(slot_badge_text(cp, 0, 'zh_TW'), '強化中 +15')

        cp.slots[1].status = SlotStatus.COMPLETED
        cp.slots[1].echo_name = 'Capitaneus'
        self.assertEqual(slot_badge_text(cp, 1, 'en_US'), 'Completed · Capitaneus')
        self.assertEqual(checkpoint_summary_text(cp, 'en_US'), 'Checkpoint: 1 / 5 completed')

        cp.slots[2].status = SlotStatus.SKIPPED
        self.assertEqual(slot_badge_text(cp, 2, 'en_US'), 'Skipped')

        self.assertEqual(effective_min_note(cards[0], 3, 'en_US'), '')
        two_sub = dict(cards[0], useful_substats=[SubstatId.ENERGY_REGEN.value, SubstatId.HP_PCT.value])
        self.assertIn('2', effective_min_note(two_sub, 3, 'en_US'))
        self.assertIn('0', effective_min_note(dict(cards[0], useful_substats=[]), 3, 'en_US'))

    def test_qt_editor_widget_and_running_lock_offscreen(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication
            from src.macos_support.echo_cards_editor import EchoCardsEditor
        except Exception as error:
            self.skipTest(f'Qt offscreen unavailable: {error}')

        app = QApplication.instance() or QApplication([])
        _ = app
        task = MagicMock()
        task.running = False
        task._get_data_dir.return_value = self.data_dir
        cfg = {'Echo Cards': default_echo_cards(), 'Min Useful Substats': 3}

        class _DictCfg(dict):
            def get_default(self, k):
                return default_echo_cards() if k == 'Echo Cards' else 3

        dcfg = _DictCfg(cfg)
        editor = EchoCardsEditor('5 Echo Cards', dcfg, 'Echo Cards', task)
        emitted = []
        editor.value_changed.connect(emitted.append)

        # Contract checks required by ok-script ConfigForm
        editor.set_first(True)
        editor.set_indent(False)
        self.assertEqual(len(editor.slot_cards), 5)
        self.assertTrue(editor.slot_cards[0].sonata_combo.count() >= 30)
        self.assertFalse(editor.slot_cards[0].boss_combo.isHidden())
        self.assertTrue(editor.slot_cards[1].boss_combo.isHidden())

        # Mutate via helper-backed combobox callback & verify signal emitted
        editor.slot_cards[0].skip_checkbox.setChecked(True)
        self.assertTrue(dcfg['Echo Cards'][0]['skipped'])
        self.assertTrue(len(emitted) >= 1)

        # Running lock disables controls while task is running
        task.running = True
        editor.refresh_from_checkpoint()
        self.assertFalse(editor.reset_all_btn.isEnabled())
        self.assertFalse(editor.slot_cards[0].sonata_combo.isEnabled())
        task.running = False
        editor.refresh_from_checkpoint()
        self.assertTrue(editor.reset_all_btn.isEnabled())
        self.assertTrue(editor.slot_cards[0].sonata_combo.isEnabled())

        # Reset Config / update_value reloads defaults silently without spurious signal
        dcfg['Echo Cards'] = default_echo_cards()
        before = len(emitted)
        editor.update_value()
        self.assertEqual(len(emitted), before)
        self.assertFalse(editor.slot_cards[0].skip_checkbox.isChecked())

    def test_config_form_renders_full_character_echo_task_offscreen(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from ok import Config
        import ok.ui.qt.tasks.config_editors as ok_editors
        import ok.ui.qt.tasks.config_form as ok_config_form
        from src.macos_support.qt_ui import _patch_flow_layout_and_editors
        from src.task.CharacterEchoTask import CharacterEchoTask

        app = QApplication.instance() or QApplication([])
        _ = app
        _patch_flow_layout_and_editors()
        self.assertIs(ok_editors.config_editor, ok_config_form.config_editor)

        task = CharacterEchoTask(MagicMock(), None)
        task.running = False
        task._get_data_dir = MagicMock(return_value=self.data_dir)
        cfg = Config('character_echo_test', dict(task.default_config), folder=str(self.data_dir))

        form = ok_config_form.ConfigForm(
            task,
            cfg,
            task.default_config,
            task.config_description,
            task.config_type,
        )
        self.assertIn('Echo Cards', form.config_widget_by_key)
        widget = form.config_widget_by_key['Echo Cards']
        self.assertEqual(len(widget.slot_cards), 5)

        # Verify all CharacterEchoTask config keys rendered cleanly without exceptions
        for key in task.default_config:
            self.assertIn(key, form.config_widget_by_key)

        # Mutate card 0, verify JSON persistence on disk and reload in fresh ok.Config
        widget.slot_cards[0].skip_checkbox.setChecked(True)
        reloaded = Config('character_echo_test', dict(task.default_config), folder=str(self.data_dir))
        self.assertTrue(reloaded['Echo Cards'][0]['skipped'])

        # Reset config and sync form cleanly
        cfg.reset_to_default()
        form.update_config()
        self.assertFalse(widget.slot_cards[0].skip_checkbox.isChecked())


if __name__ == '__main__':
    unittest.main()
