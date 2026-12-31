import unittest
from unittest.mock import Mock

from ok import Box, TaskDisabledException
from src.task.BaseWWTask import BOSS_BOOK_PATTERNS, BaseWWTask


class TestOpenBossBook(unittest.TestCase):
    def _make_task(self, width, height, supported_ratio=16 / 9):
        executor = Mock()
        executor.method.width = width
        executor.method.height = height
        executor.device_manager.supported_ratio = supported_ratio
        executor.global_config.get_config.return_value = {}
        app = Mock()
        app.tr.side_effect = lambda msg: msg
        task = BaseWWTask(executor, app)
        for name in ('click', 'click_relative', 'sleep', 'log_info', 'ocr'):
            setattr(task, name, Mock())
        task.ocr.return_value = []
        return task

    def test_16_10_ocr_selects_wuyin_and_mengyan_without_scrolling(self):
        task = self._make_task(2000, 1253)
        sidebar = task._boss_book_sidebar_box()
        self.assertLessEqual(sidebar.y, 120)
        self.assertGreaterEqual(sidebar.y + sidebar.height, 1180)

        for label in ('无音清剿', '無音清剿', 'Tacet Suppression'):
            task.click.reset_mock()
            task.click_relative.reset_mock()
            box = Box(280, 800, 150, 36, name=label)
            task.ocr.return_value = [box]
            task.open_boss_book('wuyin')
            task.ocr.assert_called_with(box=sidebar, match=BOSS_BOOK_PATTERNS['wuyin'], log=False)
            task.click.assert_called_once_with(box, after_sleep=2)
            task.click_relative.assert_not_called()

        # On 16:10, mengyan is visible without scrolling when OCR matches it.
        task.click.reset_mock()
        task.click_relative.reset_mock()
        mengyan_box = Box(280, 1050, 150, 36, name='梦魇祓除')
        task.ocr.return_value = [mengyan_box]
        task.open_boss_book('mengyan')
        task.click.assert_called_once_with(mengyan_box, after_sleep=2)
        task.click_relative.assert_not_called()

    def test_16_9_mengyan_scrolls_then_clicks_ocr_match(self):
        task = self._make_task(1920, 1080)
        mengyan_box = Box(260, 900, 140, 32, name='梦魇祓除')
        task.ocr.side_effect = [[], [mengyan_box]]
        task.open_boss_book('mengyan', after_sleep=1.5)
        task.click_relative.assert_called_once_with(0.356, 0.882, after_sleep=1.5)
        task.click.assert_called_once_with(mengyan_box, after_sleep=1.5)

    def test_16_10_coordinate_fallback_uses_top_anchored_positions(self):
        task = self._make_task(2000, 1253)
        expected = {
            'moni': ((480, 338), (265, 365)),
            'ningsu': ((480, 450), (390, 490)),
            'qiangdi': ((480, 551), (515, 615)),
            'zhange': ((480, 686), (640, 740)),
            'wuyin': ((480, 821), (765, 865)),
            'canxiang': ((480, 934), (890, 990)),
            'mengyan': ((480, 1063), (1015, 1115)),
        }
        for name, (coords, (ymin, ymax)) in expected.items():
            task.click.reset_mock()
            task.click_relative.reset_mock()
            task.open_boss_book(name)
            task.click_relative.assert_not_called()
            task.click.assert_called_once_with(coords[0], coords[1], after_sleep=2, name=name)
            self.assertTrue(ymin <= coords[1] <= ymax, f'{name}: {coords[1]} not in [{ymin}, {ymax}]')

    def test_16_9_coordinate_fallback_preserves_upstream_click_relative(self):
        task = self._make_task(1920, 1080)
        task.open_boss_book('wuyin')
        task.click_relative.assert_called_once_with(0.24, 0.73, after_sleep=2, name='wuyin')
        task.click.assert_not_called()

        task.click_relative.reset_mock()
        task.open_boss_book('mengyan')
        self.assertEqual(
            task.click_relative.call_args_list,
            [
                unittest.mock.call(0.356, 0.882, after_sleep=2),
                unittest.mock.call(0.24, 0.86, after_sleep=2, name='mengyan'),
            ],
        )
        task.click.assert_not_called()

    def test_unknown_name_and_task_disabled_propagation(self):
        task = self._make_task(2000, 1253)
        with self.assertRaises(Exception) as ctx:
            task.open_boss_book('nonexistent')
        self.assertIn('nonexistent', str(ctx.exception))
        task.click.assert_not_called()
        task.click_relative.assert_not_called()

        task.ocr.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task.open_boss_book('wuyin')
        task.click.assert_not_called()

    def test_highlight_verification_retries_once_when_tab_stays_dark(self):
        import numpy as np

        task = self._make_task(2000, 1253)
        task.log_warning = Mock()
        box = Box(280, 800, 150, 36, name='无音清剿')
        task.ocr.return_value = [box]

        # Bright selected card -> clicked once
        bright_frame = np.full((1253, 2000, 3), 220, dtype=np.uint8)
        task.executor.frame = bright_frame
        task.open_boss_book('wuyin')
        task.click.assert_called_once_with(box, after_sleep=2)
        task.log_warning.assert_not_called()

        # Dark unselected card -> retries once and logs warning
        task.click.reset_mock()
        dark_frame = np.full((1253, 2000, 3), 43, dtype=np.uint8)
        task.executor.frame = dark_frame
        task.open_boss_book('wuyin')
        self.assertEqual(task.click.call_count, 2)
        task.log_warning.assert_called_once()


if __name__ == '__main__':
    unittest.main()
