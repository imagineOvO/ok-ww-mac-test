import tempfile
import unittest
from pathlib import Path

from src.echo_builder.models import EvalStatus, QualityPreset, SubstatId
from src.echo_builder.prydwen import PrydwenRepository
from src.echo_builder.scoring import CustomScoringConfig, EchoScorer, compile_substat_weights, roll_quality


SNAPSHOT = Path(__file__).resolve().parents[1] / 'assets' / 'prydwen_ww_snapshot.json'


class TestEchoScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory()
        cls.repo = PrydwenRepository(cache_dir=Path(cls._tmp_dir.name), snapshot_path=SNAPSHOT, remote_snapshot_url=None)
        cls.jinhsi = cls.repo.get_build('jinhsi')
        cls.shorekeeper = cls.repo.get_build('the-shorekeeper')

    @classmethod
    def tearDownClass(cls):
        cls._tmp_dir.cleanup()

    def test_roll_quality_min_mid_max_clamping(self):
        self.assertAlmostEqual(roll_quality(SubstatId.CRIT_RATE, 6.3), 0.5, places=4)
        self.assertAlmostEqual(roll_quality(SubstatId.CRIT_RATE, 8.4), 0.75, places=4)
        self.assertAlmostEqual(roll_quality(SubstatId.CRIT_RATE, 10.5), 1.0, places=4)
        self.assertAlmostEqual(roll_quality(SubstatId.CRIT_RATE, 1.0), 0.5, places=4)
        self.assertAlmostEqual(roll_quality(SubstatId.CRIT_RATE, 20.0), 1.0, places=4)

    def test_jinhsi_dps_weights_and_double_crit_required(self):
        weights = compile_substat_weights(self.jinhsi.substat_priority)
        self.assertAlmostEqual(weights[SubstatId.ENERGY_REGEN], 0.90, places=4)
        self.assertAlmostEqual(weights[SubstatId.CRIT_RATE], 1.0, places=4)
        self.assertAlmostEqual(weights[SubstatId.CRIT_DMG], 1.0, places=4)
        self.assertAlmostEqual(weights[SubstatId.ATK_PCT], 0.72, places=4)
        self.assertEqual(weights.get(SubstatId.DEF_FLAT, 0.0), 0.0)

        self.assertTrue(EchoScorer(self.jinhsi, QualityPreset.GOOD).requires_double_crit)
        self.assertTrue(EchoScorer(self.jinhsi, QualityPreset.ENDGAME).requires_double_crit)
        self.assertFalse(EchoScorer(self.jinhsi, QualityPreset.USABLE).requires_double_crit)

    def test_shorekeeper_support_does_not_force_crit_rate(self):
        weights = compile_substat_weights(self.shorekeeper.substat_priority)
        self.assertAlmostEqual(weights[SubstatId.ENERGY_REGEN], 0.90, places=4)
        self.assertAlmostEqual(weights[SubstatId.CRIT_DMG], 1.0, places=4)
        self.assertAlmostEqual(weights[SubstatId.LIBERATION_DMG], 0.85, places=4)
        self.assertAlmostEqual(weights[SubstatId.HP_PCT], 0.85 * 0.72, places=4)
        self.assertLess(weights[SubstatId.CRIT_RATE], 0.75)

        scorer = EchoScorer(self.shorekeeper, QualityPreset.GOOD)
        self.assertFalse(scorer.requires_double_crit)
        # No Crit Rate, strong support piece -> KEEP!
        decision = scorer.evaluate([
            (SubstatId.ENERGY_REGEN, 10.8),
            (SubstatId.CRIT_DMG, 18.6),
            (SubstatId.LIBERATION_DMG, 9.4),
            (SubstatId.HP_PCT, 9.4),
            (SubstatId.HP_FLAT, 430.0),
        ])
        self.assertEqual(decision.status, EvalStatus.KEEP)
        self.assertGreaterEqual(decision.score, 56.0)

    def test_branch_and_bound_prunes_at_checkpoints(self):
        good_dps = EchoScorer(self.jinhsi, QualityPreset.GOOD)
        # Dead stat at +5 fails immediately under GOOD strict early cut.
        d5 = good_dps.evaluate([(SubstatId.DEF_FLAT, 50.0)])
        self.assertEqual(d5.status, EvalStatus.FAIL)

        # At +15 with 3 useful non-crit stats, 2 crits missing and rem=2 -> CONTINUE.
        d15 = good_dps.evaluate([
            (SubstatId.ENERGY_REGEN, 10.0),
            (SubstatId.ATK_PCT, 9.4),
            (SubstatId.SKILL_DMG, 9.4),
        ])
        self.assertEqual(d15.status, EvalStatus.CONTINUE)

        # At +20 with 0 crits, missing_crits=2 > rem=1 -> FAIL immediately!
        d20 = good_dps.evaluate([
            (SubstatId.ENERGY_REGEN, 10.0),
            (SubstatId.ATK_PCT, 9.4),
            (SubstatId.SKILL_DMG, 9.4),
            (SubstatId.ATK_FLAT, 50.0),
        ])
        self.assertEqual(d20.status, EvalStatus.FAIL)

        # ENDGAME: low-roll 4-slot echo with 2 crits still can't reach 68.0 -> FAIL at +20.
        endgame = EchoScorer(self.jinhsi, QualityPreset.ENDGAME)
        low_d20 = endgame.evaluate([
            (SubstatId.DEF_FLAT, 40.0),
            (SubstatId.HP_FLAT, 320.0),
            (SubstatId.CRIT_RATE, 6.3),
            (SubstatId.CRIT_DMG, 12.6),
        ])
        self.assertEqual(low_d20.status, EvalStatus.FAIL)

        # Strong full DPS echo -> KEEP on ENDGAME.
        keep = endgame.evaluate([
            (SubstatId.CRIT_RATE, 9.3),
            (SubstatId.CRIT_DMG, 18.6),
            (SubstatId.ATK_PCT, 10.1),
            (SubstatId.SKILL_DMG, 9.4),
            (SubstatId.ENERGY_REGEN, 10.0),
        ])
        self.assertEqual(keep.status, EvalStatus.KEEP)
        self.assertGreaterEqual(keep.score, 68.0)

    def test_custom_scoring_overrides(self):
        cfg = CustomScoringConfig(
            min_score=30.0,
            min_useful_substats=1,
            require_double_crit=False,
            strict_early_cut=False,
        )
        scorer = EchoScorer(self.jinhsi, QualityPreset.CUSTOM, custom=cfg)
        self.assertFalse(scorer.requires_double_crit)
        d5 = scorer.evaluate([(SubstatId.DEF_FLAT, 50.0)])
        self.assertEqual(d5.status, EvalStatus.CONTINUE)


if __name__ == '__main__':
    unittest.main()
