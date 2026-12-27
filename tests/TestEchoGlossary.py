import unittest

from src.echo_builder.glossary import (
    boss_f2_category,
    is_nightmare_only_sonata,
    localized_variants,
    main_stat_display_name,
    match_echo_name,
    match_sonata_name,
    normalize_main_stat,
    normalize_substat,
    sonata_nightmare_aliases,
    sonata_tacet_aliases,
    substat_display_name,
)
from src.echo_builder.models import MainStatId, SubstatId


class TestEchoGlossary(unittest.TestCase):
    def test_normalize_substat_multilang_and_ocr_fixes(self):
        self.assertEqual(normalize_substat('暴擊', '8.1%'), SubstatId.CRIT_RATE)
        self.assertEqual(normalize_substat('暴击伤害', '16.2%'), SubstatId.CRIT_DMG)
        self.assertEqual(normalize_substat('暴擊傷窖', '15.0％'), SubstatId.CRIT_DMG)
        self.assertEqual(normalize_substat('CRIT Rate', '7.5%'), SubstatId.CRIT_RATE)
        self.assertEqual(normalize_substat('CRIT DMG', '15.0%'), SubstatId.CRIT_DMG)
        self.assertEqual(normalize_substat('共鳴校率', '10.0%'), SubstatId.ENERGY_REGEN)
        self.assertEqual(normalize_substat('Energy Regen', '9.2%'), SubstatId.ENERGY_REGEN)
        self.assertEqual(normalize_substat('攻擊', '8.6%'), SubstatId.ATK_PCT)
        self.assertEqual(normalize_substat('攻擊', '40'), SubstatId.ATK_FLAT)
        self.assertEqual(normalize_substat('HP', '7.9%'), SubstatId.HP_PCT)
        self.assertEqual(normalize_substat('HP', '430'), SubstatId.HP_FLAT)
        self.assertEqual(normalize_substat('防禦', '10.2%'), SubstatId.DEF_PCT)
        self.assertEqual(normalize_substat('DEF', '50'), SubstatId.DEF_FLAT)
        self.assertEqual(normalize_substat('普攻傷害加成', '8.6%'), SubstatId.BASIC_DMG)
        self.assertEqual(normalize_substat('重击伤害加成', '8.6%'), SubstatId.HEAVY_DMG)
        self.assertEqual(normalize_substat('Resonance Skill DMG Bonus', '8.6%'), SubstatId.SKILL_DMG)
        self.assertEqual(normalize_substat('共鳴解放傷害加成', '8.6%'), SubstatId.LIBERATION_DMG)
        self.assertIsNone(normalize_substat('unknown label', ''))

    def test_normalize_main_stat_multilang_and_ocr_fixes(self):
        self.assertEqual(normalize_main_stat('主屬性：暴擊率', '22%'), MainStatId.CRIT_RATE)
        self.assertEqual(normalize_main_stat('暴击伤害', '44%'), MainStatId.CRIT_DMG)
        self.assertEqual(normalize_main_stat('治療效果加成', '26.4%'), MainStatId.HEALING_BONUS)
        self.assertEqual(normalize_main_stat('行射傷害加成', '30%'), MainStatId.SPECTRO_DMG)
        self.assertEqual(normalize_main_stat('主属性灭伤害加成', '30%'), MainStatId.HAVOC_DMG)
        self.assertEqual(normalize_main_stat('Aero DMG', '30%'), MainStatId.AERO_DMG)
        self.assertEqual(normalize_main_stat('Glacio DMG', '30%'), MainStatId.GLACIO_DMG)
        self.assertEqual(normalize_main_stat('Fusion DMG', '30%'), MainStatId.FUSION_DMG)
        self.assertEqual(normalize_main_stat('Electro DMG', '30%'), MainStatId.ELECTRO_DMG)
        self.assertEqual(normalize_main_stat('共鳴效率', '32%'), MainStatId.ENERGY_REGEN)
        self.assertEqual(normalize_main_stat('ATK%', '18%'), MainStatId.ATK_PCT)
        self.assertEqual(normalize_main_stat('生命', '22.8%'), MainStatId.HP_PCT)
        self.assertEqual(normalize_main_stat('防御', '22.8%'), MainStatId.DEF_PCT)

    def test_match_sonata_and_echo_names(self):
        self.assertEqual(match_sonata_name('凝夜自霜'), 'Freezing Frost')
        self.assertEqual(match_sonata_name('浮星祛暗'), 'Celestial Light')
        self.assertEqual(match_sonata_name('失序彼岸之梦'), 'Dream of the Lost')
        self.assertEqual(match_echo_name('夢魘·赫卡忒'), 'Nightmare: Hecate')
        self.assertEqual(match_echo_name('赫卡忒'), 'Hecate')
        self.assertEqual(match_echo_name('角'), 'Jué')
        self.assertEqual(match_echo_name('反應爐外殼'), 'Reactor Husk')
        self.assertEqual(match_echo_name('反应炉外壳'), 'Reactor Husk')

    def test_boss_categories_and_nightmare_only_flags(self):
        self.assertEqual(boss_f2_category('Jué'), 'Weekly Challenge')
        self.assertEqual(boss_f2_category('Nightmare: Hecate'), 'Special Nightmare')
        self.assertEqual(boss_f2_category('Sentry Construct'), 'Boss Challenge')
        self.assertTrue(is_nightmare_only_sonata('Dream of the Lost'))
        self.assertFalse(is_nightmare_only_sonata('Celestial Light'))
        self.assertEqual(sonata_tacet_aliases('Dream of the Lost'), ())
        self.assertIn('浮星祛暗', sonata_tacet_aliases('Celestial Light'))
        self.assertIn('失序彼岸之夢', sonata_nightmare_aliases('Dream of the Lost'))
        self.assertIn('Jué', localized_variants('Jué'))

    def test_display_names(self):
        self.assertEqual(main_stat_display_name(MainStatId.CRIT_RATE, 'zh_TW'), '暴擊率')
        self.assertEqual(main_stat_display_name(MainStatId.CRIT_RATE, 'zh_CN'), '暴击率')
        self.assertEqual(main_stat_display_name(MainStatId.CRIT_RATE, 'en_US'), 'CRIT Rate')
        self.assertEqual(substat_display_name(SubstatId.CRIT_DMG, 'zh_TW'), '暴傷')
        self.assertEqual(substat_display_name(SubstatId.CRIT_DMG, 'zh_CN'), '爆伤')
        self.assertEqual(substat_display_name(SubstatId.CRIT_DMG, 'en_US'), 'Crit DMG')


if __name__ == '__main__':
    unittest.main()
