import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from src.echo_builder.models import MainStatId, SubstatId
from src.echo_builder.prydwen import (
    DEFAULT_GITHUB_SNAPSHOT_URL,
    PrydwenRepository,
    extract_next_f_payloads,
    parse_character_build_html,
    parse_characters_html,
    parse_echoes_html,
    parse_substat_priority,
)


CHARACTERS_HTML = '''
<html><body>
<a href="/wuthering-waves/characters/jinhsi">
  <div class="avatar pw-card ww rarity-5 true">
    <img alt="Jinhsi" src="https://cdn.prydwen.gg/images/ww/characters/jinhsi.webp">
    <span class="emp-name">Jinhsi</span>
  </div>
  <span class="floating-element"><img alt="Spectro" src="element_spectro.webp"></span>
</a>
<a href="/wuthering-waves/characters/the-shorekeeper">
  <div class="avatar pw-card ww rarity-5 true">
    <img alt="The Shorekeeper" src="sk.webp">
    <span class="emp-name">The Shorekeeper</span>
  </div>
  <span class="floating-element"><img alt="Spectro" src="element_spectro.webp"></span>
</a>
<a href="/wuthering-waves/characters/sanhua">
  <div class="avatar pw-card ww rarity-4 true">
    <img alt="Sanhua" src="sanhua.webp">
    <span class="emp-name">Sanhua</span>
  </div>
  <span class="floating-element"><img alt="Glacio" src="element_glacio.webp"></span>
</a>
</body></html>
'''

JINHSI_BUILD_RSC = (
    '<h1>Jinhsi</h1><h6>Best Echo Sets</h6>'
    '<div class="echo-set">100.00% <strong>Celestial Light</strong>'
    '<p>Below you can find Main Echo options:</p><ul><li>Jué - Best Spectro main echo.</li></ul></div>'
    '<h6>Best Echo Stats</h6>'
    '<ul><li>4 cost: CRIT Rate / CRIT DMG</li>'
    '<li>3 cost: Spectro DMG</li>'
    '<li>3 cost: Spectro DMG ≥ ATK%</li>'
    '<li>1 cost: ATK%</li>'
    '<li>1 cost: ATK%</li></ul>'
    '<p>Substats: Energy Regen (Until Satisfied) &gt; CRIT Rate = CRIT DMG &gt; ATK% &gt; Resonance Skill DMG% &gt; ATK</p>'
    '<h6>Best Endgame Stats (Level 90)</h6>'
    '<ul><li>HP: 15000+</li><li>ATK: 2000-2400+</li><li>CRIT Rate: 65-80%+</li><li>CRIT DMG: 210-280%+</li><li>Energy Regen: 100-125%+</li></ul>'
)

JINHSI_HTML = (
    '<html><head><title>Jinhsi</title></head><body>'
    '<script>self.__next_f.push([1,' + json.dumps(JINHSI_BUILD_RSC) + '])</script>'
    '</body></html>'
)

PHROLOVA_HTML = '''
<html><body>
<h6>Best Echo Sets</h6>
<div>100.00% <strong>Dream of the Lost</strong>
<p>Best combined with your choice of:</p>
<ul><li>2P Havoc Eclipse / Midnight Veil (Recommended)</li><li>2P Frosty Resolve</li></ul>
<p>Below you can find Main Echo options:</p>
<ul><li>Nightmare: Hecate - Core active echo.</li></ul>
</div>
<h6>Best Echo Stats</h6>
<ul>
<li>4 cost: CRIT Rate / CRIT DMG</li>
<li>3 cost: Havoc DMG</li>
<li>3 cost: Havoc DMG</li>
<li>1 cost: ATK%</li>
<li>1 cost: ATK%</li>
</ul>
<p>Substats: CRIT Rate = CRIT DMG > ATK% > Resonance Skill DMG% > Energy Regen</p>
</body></html>
'''

ANNA_HTML = '''
<html><body>
<h6>Best Echo Sets</h6>
<div>100.00% <strong>Thorns of Ambition</strong>
<p>Below you can find Main Echo options:</p><ul><li>Polemos - Mode A.</li></ul></div>
<div>100.00% <strong>Pact of Neonlight Leap</strong>
<p>Below you can find Main Echo options:</p><ul><li>Hyvatia - Mode B.</li></ul></div>
<h6>Best Echo Stats</h6>
<ul>
<li>4 cost: CRIT Rate / CRIT DMG</li>
<li>3 cost: Fusion DMG</li>
<li>3 cost: Fusion DMG ≥ ATK%</li>
<li>1 cost: ATK%</li>
<li>1 cost: ATK%</li>
</ul>
<p>Substats: CRIT Rate = CRIT DMG > ATK% > Resonance Liberation DMG% > Energy Regen</p>
</body></html>
'''

ECHOES_HTML = '''
<html><body>
<div class="option "><h6>All echo sets</h6></div>
<div class="option "><img alt="Celestial Light" src="set_1.webp"><h6>Celestial Light</h6></div>
<div class="option "><img alt="Havoc Eclipse" src="set_2.webp"><h6>Havoc Eclipse</h6></div>
<div class="ww-data"><h4>Abyssal Gladius </h4><div class="ww-info"><p>Class: <strong class="rarity-ww rar-1">Elite</strong></p><p>Cost: <strong class="rarity-ww rar-1">3</strong></p></div></div>
<div class="ww-data"><h4>Jué</h4><div class="ww-info"><p>Class: <strong class="rarity-ww rar-1">Calamity</strong></p><p>Cost: <strong class="rarity-ww rar-1">4</strong></p></div></div>
</body></html>
'''


class TestPrydwenParser(unittest.TestCase):
    def test_extract_next_f_payloads(self):
        chunks = extract_next_f_payloads(JINHSI_HTML)
        self.assertEqual(len(chunks), 1)
        self.assertIn('Celestial Light', chunks[0])

    def test_parse_characters_html(self):
        chars = parse_characters_html(CHARACTERS_HTML)
        self.assertEqual(len(chars), 3)
        by_slug = {c.slug: c for c in chars}
        self.assertEqual(by_slug['jinhsi'].name, 'Jinhsi')
        self.assertEqual(by_slug['jinhsi'].element, 'Spectro')
        self.assertEqual(by_slug['jinhsi'].rarity, 5)
        self.assertEqual(by_slug['sanhua'].rarity, 4)

    def test_parse_substat_priority_operators_and_thresholds(self):
        entries = parse_substat_priority(
            'Energy Regen (Until 230%) > CRIT DMG ≥ Liberation DMG% > HP% > CRIT Rate > HP > ATK% = ATK'
        )
        self.assertEqual(entries[0].stat, SubstatId.ENERGY_REGEN)
        self.assertEqual(entries[0].threshold_note, 'Until 230%')
        self.assertEqual(entries[1].stat, SubstatId.CRIT_DMG)
        self.assertEqual(entries[2].stat, SubstatId.LIBERATION_DMG)
        self.assertTrue(entries[2].soft_greater)
        self.assertEqual(entries[-2].stat, SubstatId.ATK_PCT)
        self.assertEqual(entries[-1].stat, SubstatId.ATK_FLAT)
        self.assertTrue(entries[-1].tied_with_prev)

    def test_parse_character_build_jinhsi_from_rsc(self):
        build = parse_character_build_html('jinhsi', JINHSI_HTML, fetched_at='2026-12-23')
        self.assertEqual(build.sonata_options[0].name, 'Celestial Light')
        self.assertEqual(build.sonata_options[0].main_echoes, ('Jué',))
        self.assertEqual(len(build.slots_43311), 5)
        self.assertEqual(build.slots_43311[0].cost, 4)
        self.assertIn(MainStatId.CRIT_RATE, build.slots_43311[0].preferred_main_stats)
        self.assertIn(MainStatId.CRIT_DMG, build.slots_43311[0].preferred_main_stats)
        self.assertIn(MainStatId.SPECTRO_DMG, build.slots_43311[1].preferred_main_stats)
        self.assertEqual(build.substat_priority[0].stat, SubstatId.ENERGY_REGEN)
        self.assertEqual(build.substat_priority[0].threshold_note, 'Until Satisfied')
        self.assertIn('CRIT Rate', build.endgame_targets)

    def test_parse_character_build_phrolova_3pc_and_anna_multi_mode(self):
        phrolova = parse_character_build_html('phrolova', PHROLOVA_HTML)
        opt = phrolova.sonata_options[0]
        self.assertTrue(opt.is_3pc)
        self.assertEqual(opt.name, 'Dream of the Lost')
        self.assertIn('Havoc Eclipse', opt.secondary_2pc_options)
        self.assertIn('Midnight Veil', opt.secondary_2pc_options)
        self.assertIn('Frosty Resolve', opt.secondary_2pc_options)
        self.assertEqual(opt.main_echoes, ('Nightmare: Hecate',))

        anna = parse_character_build_html('anna', ANNA_HTML)
        names = [o.name for o in anna.sonata_options]
        self.assertIn('Thorns of Ambition', names)
        self.assertIn('Pact of Neonlight Leap', names)

    def test_parse_echoes_html(self):
        echoes, sets = parse_echoes_html(ECHOES_HTML)
        self.assertEqual(sets, ['Celestial Light', 'Havoc Eclipse'])
        self.assertEqual(len(echoes), 2)
        self.assertEqual(echoes[0].name, 'Abyssal Gladius')
        self.assertEqual(echoes[0].cost, 3)
        self.assertEqual(echoes[1].name, 'Jué')
        self.assertEqual(echoes[1].cost, 4)

    def test_offline_and_corrupt_response_fallback(self):
        self.assertIn('raw.githubusercontent.com', DEFAULT_GITHUB_SNAPSHOT_URL)
        snapshot = Path(__file__).resolve().parents[1] / 'assets' / 'prydwen_ww_snapshot.json'
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)

            def failing_fetcher(_url):
                raise urllib.error.URLError('offline')

            repo = PrydwenRepository(cache_dir=cache_dir, snapshot_path=snapshot, fetcher=failing_fetcher)
            chars = repo.list_characters()
            self.assertGreaterEqual(len(chars), 60)
            build = repo.get_build('jinhsi')
            self.assertEqual(build.sonata_options[0].name, 'Celestial Light')

            # Corrupt live JSON response falls back cleanly to stale cache, never crashing.
            def corrupt_fetcher(_url):
                return '{not valid json'

            repo2 = PrydwenRepository(cache_dir=cache_dir, snapshot_path=snapshot, fetcher=corrupt_fetcher)
            chars2 = repo2.list_characters(force_refresh=True)
            self.assertGreaterEqual(len(chars2), 60)

    def test_custom_builds_override_and_bundled_snapshot_integrity(self):
        snapshot = Path(__file__).resolve().parents[1] / 'assets' / 'prydwen_ww_snapshot.json'
        self.assertTrue(snapshot.is_file())
        self.assertLess(snapshot.stat().st_size, 2 * 1024 * 1024)
        data = json.loads(snapshot.read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(data['characters']), 60)
        self.assertGreaterEqual(len(data['sonata_sets']), 35)
        self.assertGreaterEqual(len(data['echoes']), 30)
        for slug in ('jinhsi', 'the-shorekeeper', 'phrolova', 'aemeath', 'anna'):
            self.assertIn(slug, data['builds'])
            self.assertTrue(data['builds'][slug]['sonata_options'])
            self.assertTrue(data['builds'][slug]['substat_priority'])

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            custom_file = cache_dir / 'custom_builds.json'
            custom = {
                'jinhsi': {
                    **data['builds']['jinhsi'],
                    'sonata_options': [
                        {'name': 'Lingering Tunes', 'is_3pc': False, 'secondary_2pc_options': [], 'main_echoes': ['Mech Abomination'], 'weight_pct': 100.0, 'rank': 1}
                    ],
                }
            }
            custom_file.write_text(json.dumps(custom), encoding='utf-8')
            repo = PrydwenRepository(cache_dir=cache_dir, snapshot_path=snapshot, fetcher=lambda _u: '')
            self.assertEqual(repo.get_build('jinhsi').sonata_options[0].name, 'Lingering Tunes')


if __name__ == '__main__':
    unittest.main()
