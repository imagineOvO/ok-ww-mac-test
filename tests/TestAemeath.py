import unittest
from unittest.mock import Mock

from src.char.Aemeath import Aemeath
from src.char.BaseChar import BaseChar, CharType, SwitchPriority
from src.char.ShoreKeeper import ShoreKeeper


class TestAemeathRotation(unittest.TestCase):
    def run_turn(self, *teammates, intro, skipped_before=0):
        task = Mock()
        aemeath = Aemeath(task, 0)
        aemeath.skipped_turns_without_intro = skipped_before
        task.chars = [aemeath, *teammates]
        aemeath.has_intro = intro
        aemeath.has_long_action = Mock(return_value=False)
        task.find_one.side_effect = lambda template, **kwargs: template == 'aemeath_e1'
        task.time_elapsed_accounting_for_freeze.side_effect = [0, 13]
        actions = Mock()
        for name in ('continues_normal_attack', 'click_liberation', 'click_resonance',
                     'click_echo', 'switch_next_char'):
            setattr(aemeath, name, getattr(actions, name))
        actions.click_liberation.return_value = False
        actions.click_resonance.return_value = (True, None)

        aemeath.do_perform()

        self.assertFalse(aemeath.must_cast_lib2_this_turn)
        return aemeath, [name for name, _, _ in actions.mock_calls]

    def test_lone_healer_allows_enhanced_resonance_before_switch(self):
        healer = ShoreKeeper(None, 1, char_type=CharType.HEALER)
        rotation = ['click_liberation', 'click_resonance', 'click_echo', 'click_liberation', 'switch_next_char']
        for intro in (False, True):
            with self.subTest(intro=intro):
                expected = ['continues_normal_attack'] + rotation if intro else rotation
                _aemeath, calls = self.run_turn(healer, intro=intro)
                self.assertEqual(calls, expected)

    def test_sub_dps_teams_wait_once_then_attack_to_avoid_starvation(self):
        sub_dps = BaseChar(None, 1, char_type=CharType.SUB_DPS)
        healer = ShoreKeeper(None, 2, char_type=CharType.HEALER)
        rotation = ['click_liberation', 'click_resonance', 'click_echo', 'click_liberation', 'switch_next_char']
        for teammates in ((sub_dps,), (sub_dps, healer)):
            with self.subTest(teammates=len(teammates)):
                # First non-intro turn skips once to wait for sub-DPS intro.
                aemeath, calls = self.run_turn(*teammates, intro=False, skipped_before=0)
                self.assertEqual(calls, ['switch_next_char'])
                self.assertEqual(aemeath.skipped_turns_without_intro, 1)

                # Second consecutive non-intro turn attacks instead of starving Aemeath.
                aemeath, calls = self.run_turn(*teammates, intro=False, skipped_before=1)
                self.assertEqual(calls, rotation)
                self.assertEqual(aemeath.skipped_turns_without_intro, 0)

                # Intro from sub-DPS always attacks immediately and has MUST switch priority.
                aemeath, calls = self.run_turn(*teammates, intro=True, skipped_before=1)
                self.assertEqual(calls, ['continues_normal_attack'] + rotation)
                self.assertEqual(aemeath.skipped_turns_without_intro, 0)
                self.assertEqual(
                    aemeath.get_switch_priority(current_char=sub_dps, has_intro=True),
                    SwitchPriority.MUST,
                )


if __name__ == '__main__':
    unittest.main()
