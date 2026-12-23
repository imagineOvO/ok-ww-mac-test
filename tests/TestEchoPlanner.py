import tempfile
import unittest
from pathlib import Path

from src.echo_builder.models import (
    EchoCandidate,
    InProgressEcho,
    MainStatId,
    PlannerActionKind,
    PlannerObservation,
    RecycleKind,
    SlotStatus,
    SubstatId,
)
from src.echo_builder.planner import EchoBuildPlanner, PlannerConfig
from src.echo_builder.prydwen import PrydwenRepository


SNAPSHOT = Path(__file__).resolve().parents[1] / 'assets' / 'prydwen_ww_snapshot.json'


class TestEchoPlanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory()
        cls.repo = PrydwenRepository(cache_dir=Path(cls._tmp_dir.name), snapshot_path=SNAPSHOT, remote_snapshot_url=None)
        cls.jinhsi = cls.repo.get_build('jinhsi')
        cls.phrolova = cls.repo.get_build('phrolova')

    @classmethod
    def tearDownClass(cls):
        cls._tmp_dir.cleanup()

    def test_distinct_echo_species_enforced_and_main_echo_on_slot0(self):
        with tempfile.TemporaryDirectory() as tmp:
            planner = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), Path(tmp))
            wrong_main = EchoCandidate('Mourning Aix', 4, 'Celestial Light', MainStatId.CRIT_RATE)
            self.assertIsNone(planner.match_candidate(wrong_main))
            good_main = EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE)
            self.assertEqual(planner.match_candidate(good_main), 0)
            planner.mark_slot_completed(0, 'Jué', MainStatId.CRIT_RATE, 'Celestial Light', 72.0)

            c3_a = EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG)
            self.assertEqual(planner.match_candidate(c3_a), 1)
            planner.mark_slot_completed(1, 'Lightcrusher', MainStatId.SPECTRO_DMG, 'Celestial Light', 66.0)

            # Duplicate species rejected for slot 2!
            self.assertIsNone(planner.match_candidate(c3_a))
            c3_b = EchoCandidate('Rocksteady Guardian', 3, 'Celestial Light', MainStatId.ATK_PCT)
            self.assertEqual(planner.match_candidate(c3_b), 2)

    def test_3pc_plus_2pc_flexible_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            planner = EchoBuildPlanner(self.phrolova, PlannerConfig(character_slug='phrolova'), Path(tmp))
            self.assertTrue(planner.progress.is_3pc_combo)
            self.assertEqual(planner.progress.primary_sonata_set, 'Dream of the Lost')
            self.assertEqual(planner.progress.secondary_2pc_set, 'Havoc Eclipse')

            # Slot 0 pinned to primary 3pc set + Main Echo.
            self.assertIsNone(planner.match_candidate(EchoCandidate('Nightmare: Hecate', 4, 'Havoc Eclipse', MainStatId.CRIT_RATE)))
            self.assertEqual(planner.match_candidate(EchoCandidate('Nightmare: Hecate', 4, 'Dream of the Lost', MainStatId.CRIT_RATE)), 0)
            planner.mark_slot_completed(0, 'Nightmare: Hecate', MainStatId.CRIT_RATE, 'Dream of the Lost', 70.0)

            # Remaining 4 slots accept up to 2 more Dream of the Lost and 2 Havoc Eclipse in any order.
            self.assertEqual(planner.match_candidate(EchoCandidate('Havoc Dreadmane', 3, 'Havoc Eclipse', MainStatId.HAVOC_DMG)), 1)
            planner.mark_slot_completed(1, 'Havoc Dreadmane', MainStatId.HAVOC_DMG, 'Havoc Eclipse', 65.0)
            self.assertEqual(planner.match_candidate(EchoCandidate('Tambourinist', 3, 'Havoc Eclipse', MainStatId.HAVOC_DMG)), 2)
            planner.mark_slot_completed(2, 'Tambourinist', MainStatId.HAVOC_DMG, 'Havoc Eclipse', 65.0)

            # 3rd Havoc Eclipse rejected (secondary quota 2/2 already full)!
            self.assertIsNone(planner.match_candidate(EchoCandidate('Havoc Prism', 1, 'Havoc Eclipse', MainStatId.ATK_PCT)))
            # Primary 3pc set accepted for slots 3 and 4!
            self.assertEqual(planner.match_candidate(EchoCandidate('Tick Tack', 1, 'Dream of the Lost', MainStatId.ATK_PCT)), 3)

    def test_44111_complementary_crit_rate_and_crit_dmg_pairing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = PlannerConfig(character_slug='jinhsi', cost_layout='4-4-1-1-1')
            planner = EchoBuildPlanner(self.jinhsi, cfg, Path(tmp))
            self.assertEqual([s.cost for s in planner.progress.slots], [4, 4, 1, 1, 1])

            slot0 = planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE))
            self.assertEqual(slot0, 0)
            planner.mark_slot_completed(0, 'Jué', MainStatId.CRIT_RATE, 'Celestial Light', 75.0)

            # Slot 1 must now require CRIT_DMG (rejecting another CRIT_RATE).
            self.assertIsNone(planner.match_candidate(EchoCandidate('Mourning Aix', 4, 'Celestial Light', MainStatId.CRIT_RATE)))
            self.assertEqual(planner.match_candidate(EchoCandidate('Mourning Aix', 4, 'Celestial Light', MainStatId.CRIT_DMG)), 1)

    def test_4c_and_3c_main_stat_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = PlannerConfig(
                character_slug='jinhsi',
                main_stat_4c_override='CRIT DMG',
                main_stat_3c_override='ATK%',
            )
            planner = EchoBuildPlanner(self.jinhsi, cfg, Path(tmp))
            self.assertIsNone(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE)))
            self.assertEqual(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_DMG)), 0)
            self.assertIsNone(planner.match_candidate(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.SPECTRO_DMG)))
            self.assertEqual(planner.match_candidate(EchoCandidate('Lightcrusher', 3, 'Celestial Light', MainStatId.ATK_PCT)), 1)

    def test_smart_hybrid_recycle_direct_feed_vs_immediate_salvage(self):
        with tempfile.TemporaryDirectory() as tmp:
            planner = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), Path(tmp))
            # +5 refund (3300) fits +0->+5 (4400) -> DIRECT_FEED
            d1 = planner.decide_recycle_action(target_current_level=0, discarded_leveled_levels=[5])
            self.assertEqual(d1.kind, RecycleKind.DIRECT_FEED)
            self.assertEqual(d1.donor_level, 5)
            # +10 refund (12375) fits +5->+10 (12100, 1.02x <= 1.15x) -> DIRECT_FEED
            d2 = planner.decide_recycle_action(target_current_level=5, discarded_leveled_levels=[10])
            self.assertEqual(d2.kind, RecycleKind.DIRECT_FEED)
            self.assertEqual(d2.donor_level, 10)
            # +10 refund does NOT fit +0->+5 (4400 * 1.15 = 5060) -> SALVAGE_TO_TUBES
            d3 = planner.decide_recycle_action(target_current_level=0, discarded_leveled_levels=[10])
            self.assertEqual(d3.kind, RecycleKind.SALVAGE_TO_TUBES)
            # +15 failing triggers immediate salvage!
            rec = planner.record_failed_echo(15)
            self.assertEqual(rec, RecycleKind.SALVAGE_TO_TUBES)
            self.assertTrue(planner.progress.needs_immediate_salvage)
            action = planner.next_action(PlannerObservation(has_discarded_leveled_echoes=True))
            self.assertEqual(action.kind, PlannerActionKind.SALVAGE_FAILED)

    def test_in_progress_echo_persists_and_resumes_after_tacet_refuel(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            planner = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), pdir)
            ip = InProgressEcho(
                slot_index=1,
                name='Lightcrusher',
                cost=3,
                sonata_set='Celestial Light',
                main_stat=MainStatId.SPECTRO_DMG,
                level=10,
                substats=((SubstatId.CRIT_RATE, 8.4), (SubstatId.ATK_PCT, 9.4)),
            )
            planner.set_in_progress_echo(ip)
            # Reload from disk to verify persistence.
            planner2 = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), pdir)
            self.assertIsNotNone(planner2.progress.in_progress_echo)
            self.assertEqual(planner2.progress.in_progress_echo.level, 10)

            # Out of materials -> FARM_TACET.
            a1 = planner2.next_action(PlannerObservation(out_of_materials=True, has_allowed_stamina=True))
            self.assertEqual(a1.kind, PlannerActionKind.FARM_TACET)
            self.assertEqual(a1.target_sonata, 'Celestial Light')

            # Once refueled -> RESUME_IN_PROGRESS before UPGRADE_BAG.
            a2 = planner2.next_action(PlannerObservation(bag_exhausted=True, out_of_materials=False))
            self.assertEqual(a2.kind, PlannerActionKind.RESUME_IN_PROGRESS)

    def test_nightmare_only_sonata_refuel_falls_back_to_secondary(self):
        with tempfile.TemporaryDirectory() as tmp:
            planner = EchoBuildPlanner(self.phrolova, PlannerConfig(character_slug='phrolova'), Path(tmp))
            self.assertEqual(planner.resolve_tacet_refuel_sonata(), 'Havoc Eclipse')
            # When bag exhausted & Nightmare not yet done today -> FARM_NIGHTMARE first.
            a = planner.next_action(PlannerObservation(bag_exhausted=True, nightmare_done_today=False))
            self.assertEqual(a.kind, PlannerActionKind.FARM_NIGHTMARE)

    def test_rejects_locked_equipped_discarded_or_non_zero_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            planner = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), Path(tmp))
            self.assertIsNone(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, locked=True)))
            self.assertIsNone(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, equipped=True)))
            self.assertIsNone(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, discarded=True)))
            self.assertIsNone(planner.match_candidate(EchoCandidate('Jué', 4, 'Celestial Light', MainStatId.CRIT_RATE, level=5)))

    def test_skip_slots_and_reset_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            cfg = PlannerConfig(character_slug='jinhsi', skipped_slots=(0, 1, 2, 3, 4))
            planner = EchoBuildPlanner(self.jinhsi, cfg, pdir)
            self.assertTrue(all(s.status == SlotStatus.SKIPPED for s in planner.progress.slots))
            self.assertEqual(planner.next_action(PlannerObservation()).kind, PlannerActionKind.COMPLETE)

            planner2 = EchoBuildPlanner(self.jinhsi, PlannerConfig(character_slug='jinhsi'), pdir, reset_progress=True)
            self.assertTrue(all(s.status == SlotStatus.PENDING for s in planner2.progress.slots))


if __name__ == '__main__':
    unittest.main()
