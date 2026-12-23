import sys
import unittest

from src.echo_builder.models import (
    ECHO_EXP_REFUND_RATE,
    RANK5_CUM_EXP,
    RANK5_STEP_EXP,
    SUBSTAT_ROLL_RANGES,
    MainStatId,
    SubstatId,
)
from src.echo_builder.glossary import (
    boss_f2_category,
    is_nightmare_only_sonata,
    localized_variants,
    match_echo_name,
    match_sonata_name,
    normalize_main_stat,
    normalize_substat,
    sonata_nightmare_aliases,
    sonata_tacet_aliases,
)


class TestEchoGlossary(unittest.TestCase):
    def test_exp_tables_and_roll_ranges(self):
        self.assertEqual(ECHO_EXP_REFUND_RATE, 0.75)
        self.assertEqual(RANK5_STEP_EXP, {5: 4400, 10: 12100, 15: 23100, 20: 39500, 25: 63500})
        self.assertEqual(RANK5_CUM_EXP[0], 0)
        self.assertEqual(RANK5_CUM_EXP[25], 142600)
        self.assertEqual(len(SUBSTAT_ROLL_RANGES), len(SubstatId))
        for stat in SubstatId:
            rng = SUBSTAT_ROLL_RANGES[stat]
            self.assertLess(rng.min_val, rng.max_val)
        self.assertEqual(SUBSTAT_ROLL_RANGES[SubstatId.CRIT_RATE].min_val, 6.3)
        self.assertEqual(SUBSTAT_ROLL_RANGES[SubstatId.CRIT_RATE].max_val, 10.5)
        self.assertEqual(SUBSTAT_ROLL_RANGES[SubstatId.CRIT_DMG].min_val, 12.6)
        self.assertEqual(SUBSTAT_ROLL_RANGES[SubstatId.CRIT_DMG].max_val, 21.0)
        self.assertFalse(SUBSTAT_ROLL_RANGES[SubstatId.ATK_FLAT].is_percent)
        self.assertTrue(SUBSTAT_ROLL_RANGES[SubstatId.ATK_PCT].is_percent)

    def test_normalize_substat_all_languages_and_percent_disambiguation(self):
        cases = [
            ('CRIT Rate', '8.4%', SubstatId.CRIT_RATE),
            ('Crit. Rate', '7.5%', SubstatId.CRIT_RATE),
            ('暴擊', '8.4%', SubstatId.CRIT_RATE),
            ('暴击', '8.4%', SubstatId.CRIT_RATE),
            ('CRIT DMG', '16.2%', SubstatId.CRIT_DMG),
            ('暴擊傷害', '16.2%', SubstatId.CRIT_DMG),
            ('暴击伤害', '16.2%', SubstatId.CRIT_DMG),
            ('ATK', '9.4%', SubstatId.ATK_PCT),
            ('ATK', '40', SubstatId.ATK_FLAT),
            ('ATK%', '10.1%', SubstatId.ATK_PCT),
            ('攻擊', '9.4%', SubstatId.ATK_PCT),
            ('攻擊', '40', SubstatId.ATK_FLAT),
            ('攻击百分比', '9.4', SubstatId.ATK_PCT),
            ('攻击', '50', SubstatId.ATK_FLAT),
            ('HP', '8.6%', SubstatId.HP_PCT),
            ('HP', '430', SubstatId.HP_FLAT),
            ('生命', '8.6％', SubstatId.HP_PCT),
            ('生命', '390', SubstatId.HP_FLAT),
            ('DEF', '10.9%', SubstatId.DEF_PCT),
            ('DEF', '50', SubstatId.DEF_FLAT),
            ('防禦', '11.8%', SubstatId.DEF_PCT),
            ('防御', '60', SubstatId.DEF_FLAT),
            ('Energy Regen', '10.0%', SubstatId.ENERGY_REGEN),
            ('共鳴效率', '10.8%', SubstatId.ENERGY_REGEN),
            ('共鸣效率', '9.2%', SubstatId.ENERGY_REGEN),
            ('Basic Attack DMG Bonus', '8.6%', SubstatId.BASIC_DMG),
            ('普攻傷害加成', '8.6%', SubstatId.BASIC_DMG),
            ('普攻伤害加成', '8.6%', SubstatId.BASIC_DMG),
            ('Heavy Attack DMG Bonus', '9.4%', SubstatId.HEAVY_DMG),
            ('重擊傷害加成', '9.4%', SubstatId.HEAVY_DMG),
            ('Resonance Skill DMG Bonus', '10.1%', SubstatId.SKILL_DMG),
            ('共鳴技能傷害加成', '10.1%', SubstatId.SKILL_DMG),
            ('共鸣技能伤害加成', '10.1%', SubstatId.SKILL_DMG),
            ('Resonance Liberation DMG Bonus', '10.9%', SubstatId.LIBERATION_DMG),
            ('共鳴解放傷害加成', '10.9%', SubstatId.LIBERATION_DMG),
            ('共鸣解放伤害加成', '10.9%', SubstatId.LIBERATION_DMG),
            # Common OCR typos
            ('共鸣校率', '9.2%', SubstatId.ENERGY_REGEN),
            ('暴击伤窖', '15.0%', SubstatId.CRIT_DMG),
        ]
        for raw, val, expected in cases:
            with self.subTest(raw=raw, val=val):
                self.assertEqual(normalize_substat(raw, val), expected)

    def test_normalize_main_stat_all_languages_and_typos(self):
        cases = [
            ('Crit. Rate', '22.0%', MainStatId.CRIT_RATE),
            ('CRIT DMG', '44.0%', MainStatId.CRIT_DMG),
            ('暴擊', '22.0%', MainStatId.CRIT_RATE),
            ('暴击伤害', '44.0%', MainStatId.CRIT_DMG),
            ('Healing Bonus', '26.0%', MainStatId.HEALING_BONUS),
            ('治療效果加成', '26.0%', MainStatId.HEALING_BONUS),
            ('治疗效果加成', '26.0%', MainStatId.HEALING_BONUS),
            ('ATK%', '30.0%', MainStatId.ATK_PCT),
            ('ATK', '18.0%', MainStatId.ATK_PCT),
            ('攻擊', '30.0%', MainStatId.ATK_PCT),
            ('HP%', '30.0%', MainStatId.HP_PCT),
            ('DEF', '38.0%', MainStatId.DEF_PCT),
            ('Energy Regen', '32.0%', MainStatId.ENERGY_REGEN),
            ('Aero DMG', '30.0%', MainStatId.AERO_DMG),
            ('氣動傷害加成', '30.0%', MainStatId.AERO_DMG),
            ('Glacio DMG', '30.0%', MainStatId.GLACIO_DMG),
            ('冷凝傷害加成', '30.0%', MainStatId.GLACIO_DMG),
            ('Fusion DMG', '30.0%', MainStatId.FUSION_DMG),
            ('熱熔傷害加成', '30.0%', MainStatId.FUSION_DMG),
            ('Electro DMG', '30.0%', MainStatId.ELECTRO_DMG),
            ('導電傷害加成', '30.0%', MainStatId.ELECTRO_DMG),
            ('Havoc DMG', '30.0%', MainStatId.HAVOC_DMG),
            ('湮滅傷害加成', '30.0%', MainStatId.HAVOC_DMG),
            ('Spectro DMG', '30.0%', MainStatId.SPECTRO_DMG),
            ('衍射傷害加成', '30.0%', MainStatId.SPECTRO_DMG),
            ('衍射伤窖加成', '30.0%', MainStatId.SPECTRO_DMG),
        ]
        for raw, val, expected in cases:
            with self.subTest(raw=raw, val=val):
                self.assertEqual(normalize_main_stat(raw, val), expected)

    def test_sonata_matching_and_variants(self):
        cases = [
            ('Celestial Light', 'Celestial Light'),
            ('浮星祛暗', 'Celestial Light'),
            ('Rejuvenating Glow', 'Rejuvenating Glow'),
            ('隱世回光', 'Rejuvenating Glow'),
            ('隐世回光', 'Rejuvenating Glow'),
            ('Havoc Eclipse', 'Havoc Eclipse'),
            ('沉日劫明', 'Havoc Eclipse'),
            ('Frosty Resolve', 'Frosty Resolve'),
            ('凌冽決斷之心', 'Frosty Resolve'),
            ('Dream of the Lost', 'Dream of the Lost'),
            ('失序彼岸之夢', 'Dream of the Lost'),
            ('Thorns of Ambition', 'Thorns of Ambition'),
            ('Pact of Neonlight Leap', 'Pact of Neonlight Leap'),
            ('Flower of Tinged Yearning', 'Flower of Tinged Yearning'),
            ('Halo of Starry Radiance', 'Halo of Starry Radiance'),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(match_sonata_name(raw), expected)
        variants = localized_variants('Rejuvenating Glow')
        self.assertIn('Rejuvenating Glow', variants)
        self.assertIn('隱世回光', variants)
        self.assertIn('隐世回光', variants)

    def test_boss_category_echo_match_and_nightmare_helpers(self):
        self.assertEqual(boss_f2_category('Jué'), 'Weekly Challenge')
        self.assertEqual(boss_f2_category('Fallacy of No Return'), 'Boss Challenge')
        self.assertEqual(boss_f2_category('Nightmare: Hecate'), 'Special Nightmare')
        self.assertEqual(match_echo_name('角'), 'Jué')
        self.assertEqual(match_echo_name('无归的谬误'), 'Fallacy of No Return')
        self.assertTrue(is_nightmare_only_sonata('Dream of the Lost'))
        self.assertFalse(is_nightmare_only_sonata('Celestial Light'))
        self.assertTrue(len(sonata_tacet_aliases('Celestial Light')) > 0)
        self.assertTrue(len(sonata_nightmare_aliases('Dream of the Lost')) > 0)


if __name__ == '__main__':
    unittest.main()
