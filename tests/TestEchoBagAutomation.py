import unittest
from unittest.mock import MagicMock

from src.echo_builder.models import EchoCandidate, InProgressEcho, MainStatId, SubstatId
from src.task.EchoBagAutomation import (
    ECHO_TAB_POS,
    EchoBagAutomation,
    EnhanceStepStatus,
    crop_regions_for_aspect,
    detect_out_of_materials_ocr,
    is_safe_to_recycle,
    parse_echo_detail_ocr,
    parse_enhance_substats_ocr,
)


class _Box:
    def __init__(self, name, x=0, y=0, width=100, height=24):
        self.name = name
        self.x = x
        self.y = y
        self.width = width
        self.height = height

    def center(self):
        return (self.x + self.width / 2, self.y + self.height / 2)


class TestEchoBagAutomation(unittest.TestCase):
    def test_is_safe_to_recycle_rejects_locked_equipped_unmarked_or_level0(self):
        safe = EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=True)
        self.assertTrue(is_safe_to_recycle(safe))
        self.assertFalse(is_safe_to_recycle(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=True, locked=True)))
        self.assertFalse(is_safe_to_recycle(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=True, equipped=True)))
        self.assertFalse(is_safe_to_recycle(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=False)))
        self.assertFalse(is_safe_to_recycle(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=0, discarded=True)))

    def test_parse_echo_detail_ocr_multilang(self):
        zh_tw_boxes = [
            _Box('角', 1200, 140),
            _Box('+0', 1200, 180),
            _Box('COST 4', 1420, 180),
            _Box('浮星祛暗', 1200, 220),
            _Box('暴擊', 1200, 270),
            _Box('4.4%', 1450, 270),
        ]
        c_tw = parse_echo_detail_ocr(zh_tw_boxes, 1920, 1200)
        self.assertIsNotNone(c_tw)
        self.assertEqual(c_tw.name, 'Jué')
        self.assertEqual(c_tw.cost, 4)
        self.assertEqual(c_tw.sonata_set, 'Celestial Light')
        self.assertEqual(c_tw.main_stat, MainStatId.CRIT_RATE)
        self.assertEqual(c_tw.level, 0)
        self.assertFalse(c_tw.equipped)

        en_boxes = [
            _Box('Fallacy of No Return', 1200, 140),
            _Box('+10', 1200, 180),
            _Box('COST 4', 1420, 180),
            _Box('Rejuvenating Glow', 1200, 220),
            _Box('Healing Bonus', 1200, 270),
            _Box('Equipped', 1200, 500),
        ]
        c_en = parse_echo_detail_ocr(en_boxes, 1920, 1080)
        self.assertIsNotNone(c_en)
        self.assertEqual(c_en.name, 'Fallacy of No Return')
        self.assertEqual(c_en.cost, 4)
        self.assertEqual(c_en.sonata_set, 'Rejuvenating Glow')
        self.assertEqual(c_en.main_stat, MainStatId.HEALING_BONUS)
        self.assertEqual(c_en.level, 10)
        self.assertTrue(c_en.equipped)

        zh_cn_boxes = [
            _Box('无归的谬误', 1200, 140),
            _Box('+0', 1200, 180),
            _Box('COST 3', 1420, 180),
            _Box('隐世回光', 1200, 220),
            _Box('共鸣效率', 1200, 270),
        ]
        c_cn = parse_echo_detail_ocr(zh_cn_boxes, 1920, 1080)
        self.assertIsNotNone(c_cn)
        self.assertEqual(c_cn.cost, 3)
        self.assertEqual(c_cn.sonata_set, 'Rejuvenating Glow')
        self.assertEqual(c_cn.main_stat, MainStatId.ENERGY_REGEN)

    def test_parse_enhance_substats_ocr_y_pairing(self):
        boxes = [
            _Box('暴擊', 200, 400),
            _Box('8.4%', 520, 402),
            _Box('攻擊', 200, 445),
            _Box('9.4%', 520, 447),
            _Box('攻擊', 200, 490),
            _Box('50', 520, 492),
            _Box('Energy Regen', 200, 535),
            _Box('10.8%', 520, 537),
            _Box('CRIT DMG', 200, 580),
            _Box('17.4%', 520, 582),
        ]
        parsed = parse_enhance_substats_ocr(boxes)
        self.assertEqual(
            parsed,
            (
                (SubstatId.CRIT_RATE, 8.4),
                (SubstatId.ATK_PCT, 9.4),
                (SubstatId.ATK_FLAT, 50.0),
                (SubstatId.ENERGY_REGEN, 10.8),
                (SubstatId.CRIT_DMG, 17.4),
            ),
        )

    def test_detect_out_of_materials_ocr(self):
        self.assertTrue(detect_out_of_materials_ocr([_Box('材料不足')]))
        self.assertTrue(detect_out_of_materials_ocr([_Box('調諧器不足')]))
        self.assertTrue(detect_out_of_materials_ocr([_Box('经验不足')]))
        self.assertTrue(detect_out_of_materials_ocr([_Box('Insufficient materials')]))
        self.assertFalse(detect_out_of_materials_ocr([_Box('強化並調諧')]))

    def test_open_echo_bag_clicks_verified_echo_tab_pos(self):
        task = MagicMock()
        task.width = 1280
        task.height = 800
        task.key_config = {'Bag Key': 'b'}
        bag = EchoBagAutomation(task)
        bag.find_develop_button = MagicMock(side_effect=[None, _Box('培養')])
        self.assertTrue(bag.open_echo_bag(sort_ascending=True))
        self.assertEqual(ECHO_TAB_POS, (0.034, 0.293))
        task.send_key.assert_called_once_with('b', after_sleep=2.0)
        task.click_relative.assert_called_once_with(0.034, 0.293, after_sleep=1.2)

    def test_duplicate_page_stop_prevents_endless_scrolling(self):
        task = MagicMock()
        task.width = 1920
        task.height = 1200
        bag = EchoBagAutomation(task)
        same_echo = EchoCandidate('Lightcrusher', 3, 'Molten Rift', MainStatId.FUSION_DMG, level=0)
        bag.read_selected_echo_info = MagicMock(return_value=same_echo)

        result = bag.scan_and_select_candidate(lambda _c: [], max_pages=12)
        self.assertIsNone(result)
        # Page 0 scrolls once to page 1; page 1 matches page 0 fingerprint and stops immediately.
        self.assertEqual(task.scroll_relative.call_count, 1)

        task.scroll_relative.reset_mock()
        bag.open_echo_bag = MagicMock(return_value=True)
        in_prog = InProgressEcho(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, 5)
        self.assertIsNone(bag.find_and_select_in_progress(in_prog, max_pages=12))
        self.assertEqual(task.scroll_relative.call_count, 1)

    def test_enhance_one_step_uses_staged_insert_and_detects_out_of_materials(self):
        task = MagicMock()
        task.width = 1920
        task.height = 1200
        task.wait_ocr.side_effect = [
            [_Box('階段放入')],  # staged_add
            None,                # popup loop
        ]
        task.ocr.side_effect = [
            [_Box('材料不足')],  # out of materials warning
        ]
        bag = EchoBagAutomation(task)
        res = bag.enhance_one_step()
        self.assertEqual(res.status, EnhanceStepStatus.OUT_OF_MATERIALS)
        task.click_relative.assert_not_called()

    def test_salvage_aborts_if_candidate_is_locked_or_not_discarded(self):
        task = MagicMock()
        task.width = 1920
        task.height = 1200
        bag = EchoBagAutomation(task)
        bag.open_echo_bag = MagicMock(return_value=True)
        bag._exit_enhance_to_bag = MagicMock()
        unsafe_items = [
            EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=True, locked=True),
            EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=True, equipped=True),
            EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=15, discarded=False),
        ]
        idx = {'i': 0}

        def fake_read():
            item = unsafe_items[idx['i'] % len(unsafe_items)]
            idx['i'] += 1
            return item

        bag.read_selected_echo_info = fake_read
        salvaged = bag.salvage_discarded_leveled_echoes(max_items=5)
        self.assertEqual(salvaged, 0)
        task.wait_ocr.assert_not_called()

    def test_16_10_vs_16_9_crop_regions_valid(self):
        for aspect in ('16:10', '16:9'):
            regions = crop_regions_for_aspect(aspect)
            self.assertIn('detail_panel', regions)
            self.assertIn('substats_panel', regions)
            self.assertIn('enhance_button', regions)
            for name, rect in regions.items():
                x1, y1, x2, y2 = rect
                with self.subTest(aspect=aspect, region=name):
                    self.assertGreaterEqual(x1, 0.0)
                    self.assertGreaterEqual(y1, 0.0)
                    self.assertLessEqual(x2, 1.0)
                    self.assertLessEqual(y2, 1.0)
                    self.assertLess(x1, x2)
                    self.assertLess(y1, y2)


if __name__ == '__main__':
    unittest.main()
