import unittest
from pathlib import Path

from src.echo_builder.catalog import (
    boss_groups_for_sonata,
    bosses_for_sonata,
    default_main_stat_for_cost,
    echo_display_name,
    get_sonata_info,
    list_sonata_sets,
    sonata_display_name,
    sonata_icon_path,
    valid_main_stats_for_cost,
)
from src.echo_builder.glossary import SONATA_LOCALIZATION
from src.echo_builder.models import (
    MainStatId,
    SubstatId,
    default_echo_cards,
    normalize_echo_cards,
    parse_echo_cards,
)


class TestEchoCatalog(unittest.TestCase):
    def test_every_sonata_set_has_existing_icon_file(self):
        sets = list_sonata_sets()
        self.assertEqual(len(sets), len(SONATA_LOCALIZATION))
        self.assertEqual({s.canonical_en for s in sets}, set(SONATA_LOCALIZATION.keys()))
        for info in sets:
            icon = Path(sonata_icon_path(info.canonical_en))
            self.assertTrue(icon.exists(), f'Missing icon for {info.canonical_en}: {icon}')
            self.assertGreater(icon.stat().st_size, 0, f'Empty icon for {info.canonical_en}: {icon}')

    def test_sonata_display_names_and_info(self):
        info = get_sonata_info('Celestial Light')
        self.assertIsNotNone(info)
        self.assertEqual(sonata_display_name('Celestial Light', 'zh_TW'), '浮星祛暗')
        self.assertEqual(sonata_display_name('Celestial Light', 'zh_CN'), '浮星祛暗')
        self.assertEqual(sonata_display_name('Celestial Light', 'en_US'), 'Celestial Light')
        self.assertTrue(get_sonata_info('Dream of the Lost').nightmare_only)
        self.assertTrue(get_sonata_info('Dream of the Lost').is_3pc)
        self.assertFalse(get_sonata_info('Celestial Light').nightmare_only)
        self.assertEqual(echo_display_name('Jué', 'zh_TW'), '角')

    def test_bosses_for_sonata_orders_matching_first_and_includes_any(self):
        matching, others = boss_groups_for_sonata('Celestial Light')
        self.assertIn('Jué', matching)
        self.assertIn('Mourning Aix', matching)
        self.assertNotIn('Jué', others)
        full = bosses_for_sonata('Celestial Light')
        self.assertEqual(full[0], 'Any')
        self.assertEqual(full[1:1 + len(matching)], matching)
        self.assertIn('Crownless', full)

    def test_valid_main_stats_and_defaults_by_cost(self):
        self.assertEqual(
            valid_main_stats_for_cost(4),
            (
                MainStatId.CRIT_RATE,
                MainStatId.CRIT_DMG,
                MainStatId.HEALING_BONUS,
                MainStatId.ATK_PCT,
                MainStatId.HP_PCT,
                MainStatId.DEF_PCT,
            ),
        )
        self.assertIn(MainStatId.SPECTRO_DMG, valid_main_stats_for_cost(3))
        self.assertIn(MainStatId.ENERGY_REGEN, valid_main_stats_for_cost(3))
        self.assertNotIn(MainStatId.CRIT_RATE, valid_main_stats_for_cost(3))
        self.assertEqual(
            valid_main_stats_for_cost(1),
            (MainStatId.ATK_PCT, MainStatId.HP_PCT, MainStatId.DEF_PCT),
        )
        self.assertEqual(default_main_stat_for_cost(4), MainStatId.CRIT_RATE)
        self.assertEqual(default_main_stat_for_cost(3), MainStatId.ATK_PCT)
        self.assertEqual(default_main_stat_for_cost(1), MainStatId.ATK_PCT)

    def test_default_and_normalize_echo_cards(self):
        defaults = default_echo_cards()
        self.assertEqual([c['cost'] for c in defaults], [4, 3, 3, 1, 1])
        self.assertEqual(defaults[0]['sonata_set'], 'Celestial Light')
        self.assertEqual(defaults[0]['boss_4c'], 'Jué')
        self.assertEqual(defaults[0]['main_stat'], MainStatId.CRIT_RATE.value)
        self.assertEqual(defaults[1]['main_stat'], MainStatId.SPECTRO_DMG.value)
        self.assertEqual(defaults[3]['main_stat'], MainStatId.ATK_PCT.value)

        # Corrupt / truncated / invalid inputs normalize cleanly to 5 cards
        norm = normalize_echo_cards([
            {'cost': 1, 'sonata_set': 'Unknown Set', 'main_stat': 'CRIT Rate', 'boss_4c': 'Jué', 'useful_substats': ['CRIT Rate', 'bad']},
            {'cost': 99, 'sonata_set': 'Molten Rift', 'main_stat': 'Fusion DMG', 'useful_substats': []},
        ])
        self.assertEqual(len(norm), 5)
        self.assertEqual(norm[0]['cost'], 1)
        self.assertEqual(norm[0]['main_stat'], MainStatId.ATK_PCT.value)
        self.assertEqual(norm[0]['boss_4c'], 'Any')
        self.assertEqual(norm[0]['useful_substats'], [SubstatId.CRIT_RATE.value])
        self.assertEqual(norm[1]['cost'], 3)
        self.assertEqual(norm[1]['main_stat'], MainStatId.FUSION_DMG.value)
        self.assertEqual(norm[1]['useful_substats'], [])

        parsed = parse_echo_cards(norm)
        self.assertEqual(len(parsed), 5)
        self.assertEqual(parsed[0].main_stat, MainStatId.ATK_PCT)
        self.assertEqual(parsed[1].useful_substats, ())
        self.assertEqual(len(normalize_echo_cards('not-a-list')), 5)
        self.assertEqual(len(normalize_echo_cards(defaults + defaults)), 5)


if __name__ == '__main__':
    unittest.main()
