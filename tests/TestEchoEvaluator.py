import unittest

from src.echo_builder.evaluator import EchoChecklistEvaluator
from src.echo_builder.models import (
    ChecklistRuleConfig,
    EchoCardSpec,
    EvalStatus,
    MainStatId,
    SubstatId,
)


def _dps_card(useful=None, cost=4):
    return EchoCardSpec(
        slot_index=0,
        cost=cost,
        sonata_set='Celestial Light',
        boss_4c='Jué' if cost == 4 else 'Any',
        main_stat=MainStatId.CRIT_RATE if cost == 4 else MainStatId.SPECTRO_DMG,
        useful_substats=useful if useful is not None else (
            SubstatId.CRIT_RATE,
            SubstatId.CRIT_DMG,
            SubstatId.ATK_PCT,
            SubstatId.ENERGY_REGEN,
        ),
    )


class TestEchoEvaluator(unittest.TestCase):
    def test_effective_min_clamps_to_card_useful_count(self):
        ev = EchoChecklistEvaluator(ChecklistRuleConfig(min_useful_substats=3))
        support = _dps_card(useful=(SubstatId.ENERGY_REGEN, SubstatId.HP_PCT))
        self.assertEqual(ev.effective_min_useful(support), 2)
        self.assertFalse(ev.double_crit_applies(support))

        # Keeps at +25 with 2 useful stats even though global rule asks for 3.
        subs = [
            (SubstatId.ENERGY_REGEN, 9.2),
            (SubstatId.HP_PCT, 8.6),
            (SubstatId.DEF_FLAT, 50.0),
            (SubstatId.ATK_FLAT, 40.0),
            (SubstatId.HP_FLAT, 390.0),
        ]
        res = ev.evaluate(support, subs)
        self.assertEqual(res.status, EvalStatus.KEEP)
        self.assertEqual(res.effective_min, 2)
        self.assertEqual(res.useful_count, 2)

    def test_zero_checked_substats_keeps_at_25(self):
        ev = EchoChecklistEvaluator(ChecklistRuleConfig(min_useful_substats=3, require_double_crit=True))
        empty = _dps_card(useful=())
        self.assertEqual(ev.effective_min_useful(empty), 0)
        self.assertEqual(ev.evaluate(empty, []).status, EvalStatus.CONTINUE)
        self.assertEqual(ev.evaluate(empty, [(SubstatId.DEF_FLAT, 50.0)] * 4).status, EvalStatus.CONTINUE)
        self.assertEqual(ev.evaluate(empty, [(SubstatId.DEF_FLAT, 50.0)] * 5).status, EvalStatus.KEEP)

    def test_first_substat_must_be_useful(self):
        card = _dps_card()
        ev = EchoChecklistEvaluator(ChecklistRuleConfig(first_substat_must_be_useful=True))
        self.assertEqual(ev.evaluate(card, [(SubstatId.DEF_FLAT, 50.0)]).status, EvalStatus.FAIL)
        self.assertEqual(ev.evaluate(card, [(SubstatId.ATK_PCT, 7.9)]).status, EvalStatus.CONTINUE)

        ev_relaxed = EchoChecklistEvaluator(
            ChecklistRuleConfig(first_substat_must_be_useful=False, early_cut_before_double_crit=False)
        )
        self.assertEqual(ev_relaxed.evaluate(card, [(SubstatId.DEF_FLAT, 50.0)]).status, EvalStatus.CONTINUE)

    def test_double_crit_enforcement_and_healer_exemption(self):
        dps = _dps_card()
        healer = _dps_card(useful=(SubstatId.ENERGY_REGEN, SubstatId.HP_PCT, SubstatId.ATK_PCT))
        ev = EchoChecklistEvaluator(
            ChecklistRuleConfig(
                min_useful_substats=3,
                require_double_crit=True,
                first_substat_must_be_useful=False,
                early_cut_before_double_crit=False,
            )
        )
        # DPS at +20 (k=4, rem=1) with 0 crits -> missing_crit=2 > rem=1 -> FAIL
        subs_no_crit = [
            (SubstatId.ATK_PCT, 8.6),
            (SubstatId.ENERGY_REGEN, 9.2),
            (SubstatId.DEF_FLAT, 50.0),
            (SubstatId.HP_FLAT, 400.0),
        ]
        self.assertEqual(ev.evaluate(dps, subs_no_crit).status, EvalStatus.FAIL)

        # Healer with same substats (no crit in useful list) continues and keeps with 3 useful at +25
        self.assertEqual(ev.evaluate(healer, subs_no_crit).status, EvalStatus.CONTINUE)
        self.assertEqual(
            ev.evaluate(healer, subs_no_crit + [(SubstatId.HP_PCT, 8.6)]).status,
            EvalStatus.KEEP,
        )

        # DPS at +25 with only 1 crit -> FAIL
        one_crit = [
            (SubstatId.CRIT_RATE, 7.5),
            (SubstatId.ATK_PCT, 8.6),
            (SubstatId.ENERGY_REGEN, 9.2),
            (SubstatId.DEF_FLAT, 50.0),
            (SubstatId.HP_FLAT, 400.0),
        ]
        self.assertEqual(ev.evaluate(dps, one_crit).status, EvalStatus.FAIL)

    def test_early_cut_before_double_crit(self):
        card = _dps_card()
        ev = EchoChecklistEvaluator(
            ChecklistRuleConfig(
                min_useful_substats=3,
                require_double_crit=True,
                first_substat_must_be_useful=True,
                early_cut_before_double_crit=True,
            )
        )
        # At +10: 0 crits and 1 dead line -> FAIL immediately
        self.assertEqual(
            ev.evaluate(card, [(SubstatId.ATK_PCT, 7.9), (SubstatId.DEF_FLAT, 50.0)]).status,
            EvalStatus.FAIL,
        )
        # At +10: 1 crit already rolled and 1 dead line -> CONTINUE (still room for 2nd crit & 3 useful)
        self.assertEqual(
            ev.evaluate(card, [(SubstatId.CRIT_RATE, 7.5), (SubstatId.DEF_FLAT, 50.0)]).status,
            EvalStatus.CONTINUE,
        )

    def test_useful_count_branch_and_bound_pruning(self):
        card = _dps_card()
        ev = EchoChecklistEvaluator(
            ChecklistRuleConfig(
                min_useful_substats=4,
                require_double_crit=True,
                first_substat_must_be_useful=True,
                early_cut_before_double_crit=False,
            )
        )
        # At +15 (k=3, rem=2): only 1 useful -> 1 + 2 = 3 < 4 -> FAIL
        self.assertEqual(
            ev.evaluate(card, [
                (SubstatId.CRIT_RATE, 7.5),
                (SubstatId.DEF_FLAT, 50.0),
                (SubstatId.HP_FLAT, 400.0),
            ]).status,
            EvalStatus.FAIL,
        )

    def test_min_crit_value_pruning_and_keep(self):
        card = _dps_card()
        ev = EchoChecklistEvaluator(ChecklistRuleConfig(min_useful_substats=2, min_crit_value=20.0))
        # Rolled CRIT Rate 6.3% -> max remaining CV = 21.0 / 2 = 10.5 -> max total = 16.8 < 20.0 -> FAIL early
        self.assertEqual(
            ev.evaluate(card, [(SubstatId.CRIT_RATE, 6.3)]).status,
            EvalStatus.FAIL,
        )
        # Rolled CRIT Rate 9.9% -> max total = 20.4 >= 20.0 -> CONTINUE
        self.assertEqual(
            ev.evaluate(card, [(SubstatId.CRIT_RATE, 9.9)]).status,
            EvalStatus.CONTINUE,
        )
        # At +25 with CRIT Rate 9.9 + CRIT DMG 21.0 -> CV = 20.4 >= 20.0 -> KEEP
        res = ev.evaluate(card, [
            (SubstatId.CRIT_RATE, 9.9),
            (SubstatId.CRIT_DMG, 21.0),
            (SubstatId.DEF_FLAT, 50.0),
            (SubstatId.HP_FLAT, 400.0),
            (SubstatId.ATK_FLAT, 40.0),
        ])
        self.assertEqual(res.status, EvalStatus.KEEP)
        self.assertAlmostEqual(res.crit_value, 20.4, places=4)

        # Disabled when min_crit_value == 0.0
        ev_off = EchoChecklistEvaluator(ChecklistRuleConfig(min_useful_substats=2, min_crit_value=0.0))
        self.assertEqual(ev_off.evaluate(card, [(SubstatId.CRIT_RATE, 6.3)]).status, EvalStatus.CONTINUE)


if __name__ == '__main__':
    unittest.main()
