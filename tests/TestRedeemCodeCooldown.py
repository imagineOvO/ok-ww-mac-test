"""Verify redeem_all() waits between codes so the server rate limit does not reject them."""
import unittest
from unittest.mock import MagicMock

from src.task import redeem_codes
from src.task.RedeemCodeTask import RedeemCodeTask
import src.task.RedeemCodeTask as redeem_task_module


class TestRedeemAllPacing(unittest.TestCase):

    def make_task(self, cooldown=3.0):
        task = RedeemCodeTask.__new__(RedeemCodeTask)
        task.redeem_cooldown = cooldown
        task.sleep = MagicMock()
        task.redeem = MagicMock(side_effect=lambda code: f'ok:{code}')
        task.open_redeem_row = MagicMock()
        task.log_info = MagicMock()
        task.info_set = MagicMock()
        task.ensure_main = MagicMock()
        task.claim_mail = MagicMock()
        task.tr = lambda s: s
        return task

    def run_with_active_codes(self, task):
        original = redeem_task_module.codes_active
        redeem_task_module.codes_active = lambda *a, **k: True
        try:
            return task.redeem_all(claim_mail=False)
        finally:
            redeem_task_module.codes_active = original

    def test_waits_between_codes_but_not_before_first(self):
        task = self.make_task()
        results = self.run_with_active_codes(task)
        self.assertEqual(len(task.sleep.call_args_list), len(redeem_codes.CODES) - 1)
        for call in task.sleep.call_args_list:
            self.assertAlmostEqual(call.args[0], 3.0)
        self.assertEqual(task.redeem.call_count, len(redeem_codes.CODES))
        self.assertEqual(results[redeem_codes.CODES[0]], f'ok:{redeem_codes.CODES[0]}')

    def test_cooldown_is_overridable(self):
        task = self.make_task(cooldown=7.5)
        self.run_with_active_codes(task)
        self.assertTrue(all(abs(c.args[0] - 7.5) < 1e-9 for c in task.sleep.call_args_list))

    def test_expired_codes_do_nothing(self):
        task = self.make_task()
        original = redeem_task_module.codes_active
        redeem_task_module.codes_active = lambda *a, **k: False
        try:
            results = task.redeem_all(claim_mail=False)
        finally:
            redeem_task_module.codes_active = original
        self.assertEqual(results, {})
        task.open_redeem_row.assert_not_called()
        task.redeem.assert_not_called()

    def test_open_redeem_row_clicks_top_anchored_tabs_on_16_10(self):
        from types import SimpleNamespace
        from ok import Box

        task = RedeemCodeTask.__new__(RedeemCodeTask)
        task._executor = SimpleNamespace(method=SimpleNamespace(width=2560, height=1607))
        task.ensure_main = MagicMock()
        task.send_key = MagicMock()
        task.wait_click_feature = MagicMock()
        task.click = MagicMock()
        task.move = MagicMock()
        task.sleep = MagicMock()
        task.scroll_relative = MagicMock()
        task.find_redeem_row = MagicMock(return_value=Box(300, 1100, 200, 40, name='兑换码'))

        task.open_redeem_row()

        task.click.assert_called_once_with(round(0.0396 * 2560), round(0.8019 * 1440), after_sleep=1.5)

    def test_redeem_clicks_detected_row_pixel_without_double_scaling(self):
        from types import SimpleNamespace
        from ok import Box

        task = RedeemCodeTask.__new__(RedeemCodeTask)
        task._executor = SimpleNamespace(method=SimpleNamespace(width=2560, height=1607))
        task.find_redeem_row = MagicMock(return_value=Box(300, 1150, 200, 40, name='兑换码'))
        task.click = MagicMock()
        task.wait_until = MagicMock(return_value=True)
        task.input_text = MagicMock()
        task.sleep = MagicMock()
        task.dialog_buttons = MagicMock(return_value=(False, True))
        task.log_info = MagicMock()

        result = task.redeem('CODE123')

        self.assertEqual(result, 'success')
        self.assertEqual(task.click.call_args_list[0].args, (round(0.7198 * 2560), 1170))

        task.find_redeem_row.return_value = None
        self.assertEqual(task.find_redeem_button_y(), round(0.7407 * 1440))


if __name__ == '__main__':
    unittest.main()
