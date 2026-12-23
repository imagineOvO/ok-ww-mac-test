import unittest
from unittest.mock import MagicMock

from src.echo_builder.models import StaminaMode
from src.task.StaminaManager import (
    ASTRITE_TEXT,
    CRYSTAL_SOLVENT_TEXT,
    WAVEPLATE_CRYSTAL_TEXT,
    StaminaPolicy,
    decide_replenish_source,
    has_enough_stamina_to_enter,
    replenish_stamina_dialog,
)


class _FakeBox:
    def __init__(self, name, x=100, y=100):
        self.name = name
        self.x = x
        self.y = y
        self.width = 80
        self.height = 30

    def center(self):
        return (self.x + self.width / 2, self.y + self.height / 2)


class TestStaminaManager(unittest.TestCase):
    def test_allow_astrite_raises_value_error(self):
        with self.assertRaises(ValueError):
            StaminaPolicy(mode=StaminaMode.BOTH, allow_astrite=True)

    def test_none_mode_stops_when_current_below_cost_even_with_backup(self):
        p = StaminaPolicy(mode=StaminaMode.NONE)
        self.assertFalse(has_enough_stamina_to_enter(current=40, back_up=240, once=60, policy=p))
        self.assertIsNone(decide_replenish_source(current=40, back_up=240, once=60, policy=p))
        self.assertTrue(has_enough_stamina_to_enter(current=60, back_up=0, once=60, policy=p))

    def test_waveplate_crystal_only_never_uses_solvent(self):
        p = StaminaPolicy(mode=StaminaMode.WAVEPLATE_CRYSTAL)
        self.assertTrue(has_enough_stamina_to_enter(current=20, back_up=60, once=60, policy=p))
        self.assertEqual(decide_replenish_source(current=20, back_up=60, once=60, policy=p), 'waveplate_crystal')
        # When waveplate crystal is insufficient, do NOT fall back to solvent.
        self.assertFalse(has_enough_stamina_to_enter(current=20, back_up=30, once=60, policy=p))
        self.assertIsNone(decide_replenish_source(current=20, back_up=30, once=60, policy=p))

    def test_crystal_solvent_only_never_uses_crystal(self):
        p = StaminaPolicy(mode=StaminaMode.CRYSTAL_SOLVENT)
        self.assertTrue(has_enough_stamina_to_enter(current=0, back_up=0, once=60, policy=p, solvent_exhausted=False))
        self.assertEqual(decide_replenish_source(current=0, back_up=240, once=60, policy=p), 'crystal_solvent')
        self.assertFalse(has_enough_stamina_to_enter(current=0, back_up=240, once=60, policy=p, solvent_exhausted=True))
        self.assertIsNone(decide_replenish_source(current=0, back_up=240, once=60, policy=p, solvent_exhausted=True))

    def test_both_mode_crystal_then_solvent_then_stop(self):
        p = StaminaPolicy(mode=StaminaMode.BOTH)
        self.assertEqual(decide_replenish_source(current=10, back_up=100, once=60, policy=p), 'waveplate_crystal')
        self.assertEqual(decide_replenish_source(current=10, back_up=20, once=60, policy=p), 'crystal_solvent')
        self.assertIsNone(decide_replenish_source(current=10, back_up=20, once=60, policy=p, solvent_exhausted=True))
        self.assertFalse(has_enough_stamina_to_enter(current=10, back_up=20, once=60, policy=p, solvent_exhausted=True))

    def test_multilang_patterns_and_astrite_guard(self):
        for txt in ('結晶單質', '结晶单质', 'Waveplate Crystal'):
            self.assertRegex(txt, WAVEPLATE_CRYSTAL_TEXT)
        for txt in ('結晶溶劑', '结晶溶剂', 'Crystal Solvent'):
            self.assertRegex(txt, CRYSTAL_SOLVENT_TEXT)
        for txt in ('星聲', '星声', 'Astrite'):
            self.assertRegex(txt, ASTRITE_TEXT)

        # If dialog shows Astrite tab as the active/only match, MUST abort without confirming.
        for astrite_word in ('星聲', '星声', 'Astrite'):
            task = MagicMock()
            task.ocr.side_effect = [
                [_FakeBox(astrite_word)],  # target source tab scan -> not found
            ]
            ok = replenish_stamina_dialog(task, 'crystal_solvent')
            self.assertFalse(ok)
            task.click_dialog_right_button.assert_not_called()

        # Even if tab matches, if confirmation body says Astrite, MUST abort!
        task2 = MagicMock()
        task2.ocr.side_effect = [
            [_FakeBox('Crystal Solvent')],  # tab found
            [_FakeBox('Consume 60 Astrite?')],  # body mentions Astrite!
        ]
        ok2 = replenish_stamina_dialog(task2, 'crystal_solvent')
        self.assertFalse(ok2)
        task2.click_dialog_right_button.assert_not_called()

        # Normal safe replenish succeeds.
        task3 = MagicMock()
        task3.ocr.side_effect = [
            [_FakeBox('Waveplate Crystal')],  # tab found
            [_FakeBox('Convert Waveplate Crystal (60)')],  # safe body
        ]
        ok3 = replenish_stamina_dialog(task3, 'waveplate_crystal')
        self.assertTrue(ok3)
        task3.click_dialog_right_button.assert_called_once()


if __name__ == '__main__':
    unittest.main()
