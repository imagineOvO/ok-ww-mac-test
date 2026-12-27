import tempfile
import unittest
from pathlib import Path

from src.echo_builder.models import (
    EchoCandidate,
    EchoCardSpec,
    InProgressEcho,
    MainStatId,
    PlannerActionKind,
    SlotStatus,
    SubstatId,
)
from src.echo_builder.planner import (
    EchoBuildPlanner,
    checkpoint_path,
    clear_slot_checkpoint,
    load_checkpoint,
    reconcile_checkpoint,
    reset_all_checkpoints,
)


def _cards():
    return [
        EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
        EchoCardSpec(1, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
        EchoCardSpec(2, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG, SubstatId.SKILL_DMG)),
        EchoCardSpec(3, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
        EchoCardSpec(4, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE, SubstatId.CRIT_DMG)),
    ]


class TestEchoPlanner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_partial_card_edit_and_substat_only_edit(self):
        cards = _cards()
        planner = EchoBuildPlanner(cards, self.data_dir)
        planner.mark_slot_completed(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, [(SubstatId.CRIT_RATE, 8.1)])
        planner.mark_slot_completed(2, 'Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, [(SubstatId.CRIT_DMG, 15.0)])
        planner.set_in_progress_echo(
            InProgressEcho(2, 'Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, 10)
        )

        # Substat-only edit on slot 0 does NOT invalidate completion.
        sub_edited = list(cards)
        sub_edited[0] = EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, (SubstatId.ATK_PCT,))
        cp = reconcile_checkpoint(self.data_dir, sub_edited)
        self.assertEqual(cp.slots[0].status, SlotStatus.COMPLETED)
        self.assertEqual(cp.slots[2].status, SlotStatus.COMPLETED)
        self.assertIsNotNone(cp.in_progress_echo)

        # Core-target edit on slot 2 resets ONLY slot 2 and clears slot 2's in_progress_echo.
        core_edited = list(sub_edited)
        core_edited[2] = EchoCardSpec(2, 3, 'Celestial Light', 'Any', MainStatId.ENERGY_REGEN, (SubstatId.ATK_PCT,))
        cp2 = reconcile_checkpoint(self.data_dir, core_edited)
        self.assertEqual(cp2.slots[0].status, SlotStatus.COMPLETED)
        self.assertEqual(cp2.slots[2].status, SlotStatus.PENDING)
        self.assertIsNone(cp2.in_progress_echo)

        # Editing slot 3 does NOT clear slot 1's in_progress_echo.
        planner2 = EchoBuildPlanner(core_edited, self.data_dir)
        planner2.set_in_progress_echo(
            InProgressEcho(1, 'Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, 5)
        )
        core_edited[3] = EchoCardSpec(3, 1, 'Molten Rift', 'Any', MainStatId.ATK_PCT, (SubstatId.CRIT_RATE,))
        cp3 = reconcile_checkpoint(self.data_dir, core_edited)
        self.assertEqual(cp3.slots[0].status, SlotStatus.COMPLETED)
        self.assertEqual(cp3.slots[3].status, SlotStatus.PENDING)
        self.assertIsNotNone(cp3.in_progress_echo)
        self.assertEqual(cp3.in_progress_echo.slot_index, 1)

    def test_skip_and_unskip_preserves_matching_completion(self):
        cards = _cards()
        planner = EchoBuildPlanner(cards, self.data_dir)
        planner.mark_slot_completed(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, [])

        skipped = list(cards)
        skipped[0] = EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, (), skipped=True)
        cp_skip = reconcile_checkpoint(self.data_dir, skipped)
        self.assertEqual(cp_skip.slots[0].status, SlotStatus.SKIPPED)
        self.assertEqual(cp_skip.slots[0].echo_name, 'Jué')

        unskipped = list(cards)
        cp_back = reconcile_checkpoint(self.data_dir, unskipped)
        self.assertEqual(cp_back.slots[0].status, SlotStatus.COMPLETED)

    def test_distinct_echo_name_within_same_sonata_only(self):
        cards = [
            EchoCardSpec(0, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG),
            EchoCardSpec(1, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG),
            EchoCardSpec(2, 3, 'Molten Rift', 'Any', MainStatId.FUSION_DMG),
            EchoCardSpec(3, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT),
            EchoCardSpec(4, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT),
        ]
        planner = EchoBuildPlanner(cards, self.data_dir)
        cand_cel = EchoCandidate('Lightcrusher', 3, '浮星祛暗', MainStatId.SPECTRO_DMG, level=0)
        self.assertEqual(planner.matching_pending_slots(cand_cel), [0, 1])

        planner.mark_slot_completed(0, 'Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, [])
        # Same name in same Sonata set is rejected.
        self.assertEqual(planner.matching_pending_slots(cand_cel), [])

        # Different name in same Sonata set matches slot 1.
        cand_other = EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=0)
        self.assertEqual(planner.matching_pending_slots(cand_other), [1])

        # Same name in a DIFFERENT Sonata set is allowed.
        cand_molten = EchoCandidate('Lightcrusher', 3, 'Molten Rift', MainStatId.FUSION_DMG, level=0)
        self.assertEqual(planner.matching_pending_slots(cand_molten), [2])

        # Locked, equipped, discarded, or leveled echoes never match +0 candidate scanning.
        self.assertEqual(
            planner.matching_pending_slots(EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, locked=True)),
            [],
        )
        self.assertEqual(
            planner.matching_pending_slots(EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, equipped=True)),
            [],
        )
        self.assertEqual(
            planner.matching_pending_slots(EchoCandidate('Capitaneus', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, level=5)),
            [],
        )

    def test_salvage_triggers_and_action_priority(self):
        cards = _cards()
        planner = EchoBuildPlanner(cards, self.data_dir)

        # Resume in-progress takes priority over bag scan.
        planner.set_in_progress_echo(InProgressEcho(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, 5))
        self.assertEqual(
            planner.next_action(bag_exhausted=False, out_of_materials=False, has_stamina=True, today='2026-12-26').kind,
            PlannerActionKind.RESUME_IN_PROGRESS,
        )

        # Failed +5/+10 accumulate; 3rd triggers immediate salvage.
        planner.record_failed_echo(5)
        self.assertFalse(planner.checkpoint.needs_immediate_salvage)
        planner.record_failed_echo(10)
        self.assertFalse(planner.checkpoint.needs_immediate_salvage)
        planner.record_failed_echo(5)
        self.assertTrue(planner.checkpoint.needs_immediate_salvage)
        self.assertEqual(
            planner.next_action(bag_exhausted=False, out_of_materials=False, has_stamina=True, today='2026-12-26').kind,
            PlannerActionKind.SALVAGE_FAILED,
        )
        planner.mark_salvage_done()
        self.assertEqual(planner.checkpoint.pending_salvage_levels, [])

        # Failed >= +15 triggers immediate salvage on its own.
        planner.record_failed_echo(15)
        self.assertTrue(planner.checkpoint.needs_immediate_salvage)
        planner.mark_salvage_done()

        # Out of materials with pending +5 triggers salvage before farming Tacet.
        planner.record_failed_echo(5)
        self.assertEqual(
            planner.next_action(bag_exhausted=False, out_of_materials=True, has_stamina=True, today='2026-12-26').kind,
            PlannerActionKind.SALVAGE_FAILED,
        )
        planner.mark_salvage_done()

        # Out of materials with nothing to salvage -> FARM_TACET.
        act = planner.next_action(bag_exhausted=False, out_of_materials=True, has_stamina=True, today='2026-12-26')
        self.assertEqual(act.kind, PlannerActionKind.FARM_TACET)
        self.assertEqual(act.target_sonata, 'Celestial Light')

        # Bag exhausted with 4C pending -> FARM_4C_BOSS with Jué.
        act_boss = planner.next_action(bag_exhausted=True, out_of_materials=False, has_stamina=True, today='2026-12-26')
        self.assertEqual(act_boss.kind, PlannerActionKind.FARM_4C_BOSS)
        self.assertEqual(act_boss.target_boss, 'Jué')

    def test_nightmare_only_out_of_materials_tacet_fallback_none(self):
        cards = [
            EchoCardSpec(0, 4, 'Dream of the Lost', 'Nightmare: Hecate', MainStatId.CRIT_RATE),
            EchoCardSpec(1, 3, 'Dream of the Lost', 'Any', MainStatId.HAVOC_DMG),
            EchoCardSpec(2, 3, 'Dream of the Lost', 'Any', MainStatId.HAVOC_DMG),
            EchoCardSpec(3, 1, 'Dream of the Lost', 'Any', MainStatId.ATK_PCT),
            EchoCardSpec(4, 1, 'Dream of the Lost', 'Any', MainStatId.ATK_PCT),
        ]
        planner = EchoBuildPlanner(cards, self.data_dir)
        act_mats = planner.next_action(bag_exhausted=False, out_of_materials=True, has_stamina=True, today='2026-12-26')
        self.assertEqual(act_mats.kind, PlannerActionKind.FARM_TACET)
        self.assertIsNone(act_mats.target_sonata)

        # When bag is exhausted (with materials), farm Nightmare Nest first.
        act_nm = planner.next_action(bag_exhausted=True, out_of_materials=False, has_stamina=True, today='2026-12-26')
        self.assertEqual(act_nm.kind, PlannerActionKind.FARM_NIGHTMARE)
        self.assertEqual(act_nm.target_sonata, 'Dream of the Lost')

        # After Nightmare done today, move on to 4C boss.
        planner.mark_nightmare_done('2026-12-26')
        act_boss = planner.next_action(bag_exhausted=True, out_of_materials=False, has_stamina=True, today='2026-12-26')
        self.assertEqual(act_boss.kind, PlannerActionKind.FARM_4C_BOSS)
        self.assertEqual(act_boss.target_boss, 'Nightmare: Hecate')

    def test_corrupt_checkpoint_and_clear_reset(self):
        path = checkpoint_path(self.data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{broken json', encoding='utf-8')
        cp = load_checkpoint(self.data_dir)
        self.assertEqual(cp.version, 2)
        self.assertEqual(len(cp.slots), 5)

        cards = _cards()
        planner = EchoBuildPlanner(cards, self.data_dir)
        planner.mark_slot_completed(0, 'Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, [])
        planner.mark_slot_completed(1, 'Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG, [])
        cp_cleared = clear_slot_checkpoint(self.data_dir, cards, 0)
        self.assertEqual(cp_cleared.slots[0].status, SlotStatus.PENDING)
        self.assertEqual(cp_cleared.slots[1].status, SlotStatus.COMPLETED)

        cp_reset = reset_all_checkpoints(self.data_dir, cards)
        self.assertTrue(all(s.status == SlotStatus.PENDING for s in cp_reset.slots))


if __name__ == '__main__':
    unittest.main()
