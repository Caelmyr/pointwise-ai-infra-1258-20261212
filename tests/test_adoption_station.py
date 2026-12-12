from copy import deepcopy
from unittest import TestCase

from tests.hall import grid
from tiletrace.adoption.policy import HoldReason
from tiletrace.capture import Reading
from tiletrace.edition.manifest import compile_edition
from tiletrace.evidence.report import Evidence
from tiletrace.replay.courses import camera
from tiletrace.station.work import Desk
from tiletrace.tracking.decode import solve
from tiletrace.wire import Absent, Conflict, digest


def edition(cfg, rows):
    evidence = Evidence.collect(cfg, rows)
    track = solve(evidence.matrix, cfg.max_step)
    return compile_edition(cfg, evidence, track), evidence


def readings(cfg, lanes_by_frame, revision=1):
    rows = []
    for frame, lane in enumerate(lanes_by_frame):
        for source, _ in cfg.sources:
            scores = [-10] * cfg.lanes
            scores[lane] = 20
            rows.append(Reading.from_json(camera(source, frame, revision, scores), cfg))
    return rows


class TestDeskAdoption(TestCase):
    def setUp(self):
        self.cfg = grid()
        self.rows = readings(self.cfg, [0, 0, 0, 0])
        self.manifest, self.evidence = edition(self.cfg, self.rows)
        self.desk = Desk()
        self.desk.issue(self.manifest)

    def take_confirm(self, page):
        lease = self.desk.take(f"take-{page}", "lee", self.manifest)
        return self.desk.confirm(f"ack-{page}", lease["lease"], "lee", lease["labels"])

    def adopt(self, evidence, identity="adopt-1", base=None):
        return self.desk.adopt(
            identity, self.manifest["digest"] if base is None else base,
            self.cfg, evidence, lambda key: self.manifest if key == self.manifest["digest"] else None)

    def test_adoption_invalidates_unconfirmed_reservation(self):
        receipt = self.take_confirm(0)
        leased = self.desk.take("take-1", "lee", self.manifest)
        revised_rows = readings(self.cfg, [0, 0, 1, 2], revision=2)
        revised, revised_evidence = edition(self.cfg, revised_rows)
        decision, manifest = self.desk.adopt(
            "adopt-1", self.manifest["digest"], self.cfg, revised_evidence,
            lambda key: self.manifest)
        self.assertEqual(decision["status"], "adopted")
        self.assertEqual(manifest, revised)
        self.assertEqual(decision["confirmed"], {"start": 0, "stop": 2})
        self.assertEqual(decision["receipts"], [receipt["receipt"]])
        self.assertEqual(decision["next_page"], 1)
        self.assertEqual(self.desk.active["manifest"], revised["digest"])
        self.assertIsNone(self.desk.active["lease"])
        # The old lease cannot confirm the new edition even with identical labels.
        with self.assertRaisesRegex(Conflict, "not current"):
            self.desk.confirm("late", leased["lease"], "lee", leased["labels"])
        # Its claim id is dead: a retry under the new edition mints a fresh lease
        # for the adopted page rather than handing the invalidated one back.
        reissued = self.desk.take("take-1", "lee", manifest)
        self.assertNotEqual(reissued["lease"], leased["lease"])
        self.assertEqual(reissued["session"], self.desk.active["generation"])
        self.assertEqual(reissued["labels"], [{"frame": 2, "lane": 1}, {"frame": 3, "lane": 2}])

    def test_same_labels_old_lease_still_rejected_after_second_adoption(self):
        self.take_confirm(0)
        first_lease = self.desk.take("take-1", "lee", self.manifest)
        revised, evidence = edition(self.cfg, readings(self.cfg, [0, 0, 0, 0], revision=2))
        self.desk.adopt("adopt-1", self.manifest["digest"], self.cfg, evidence, lambda key: self.manifest)
        # New edition happens to carry the exact same labels on the leased page.
        current = self.desk.active
        self.assertEqual(revised["pages"][1]["labels"], first_lease["labels"])
        with self.assertRaisesRegex(Conflict, "not current"):
            self.desk.confirm("late-ack", first_lease["lease"], "lee", first_lease["labels"])
        self.assertEqual(self.desk.active, current)
        self.assertEqual(len(self.desk.receipts), 1)

    def test_adoption_is_idempotent_under_restart_and_rejects_rebound_id(self):
        self.take_confirm(0)
        revised, evidence = edition(self.cfg, readings(self.cfg, [0, 0, 1, 2], revision=2))
        decision, _ = self.adopt(evidence)
        restarted = Desk(deepcopy(self.desk.to_record()))
        replay, none = restarted.adopt("adopt-1", self.manifest["digest"], self.cfg, evidence,
                                       lambda key: None)
        self.assertIsNone(none)
        self.assertEqual(replay, decision)
        with self.assertRaisesRegex(Conflict, "id reused"):
            restarted.adopt("adopt-1", digest({"other": 1}), self.cfg, evidence, lambda key: None)

    def test_stale_base_manifest_changes_nothing(self):
        self.take_confirm(0)
        _, evidence = edition(self.cfg, readings(self.cfg, [0, 0, 1, 2], revision=2))
        before = deepcopy(self.desk.to_record())
        with self.assertRaisesRegex(Conflict, "base_manifest"):
            self.desk.adopt("adopt-x", "f" * 64, self.cfg, evidence, lambda key: None)
        self.assertEqual(self.desk.to_record(), before)

    def test_held_adoption_keeps_cursor_and_persists_reason(self):
        self.take_confirm(0)
        blocked = Evidence.collect(self.cfg, readings(self.cfg, [0, 0, 1, 2])[:6])
        decision, manifest = self.adopt(blocked, "adopt-held")
        self.assertIsNone(manifest)
        self.assertEqual(decision["status"], "held")
        self.assertEqual(decision["reason"], HoldReason.SOURCE_COVERAGE)
        self.assertIsNone(decision["next_page"])
        self.assertEqual(self.desk.active["manifest"], self.manifest["digest"])
        self.assertEqual(self.desk.active["page"], 1)
        self.assertEqual(len(self.desk.receipts), 1)
        # The hold is itself stored and replays identically after a restart.
        reloaded = Desk(deepcopy(self.desk.to_record()))
        replay, _ = reloaded.adopt("adopt-held", self.manifest["digest"], self.cfg, blocked,
                                   lambda key: self.manifest)
        self.assertEqual(replay, decision)

    def test_prefix_that_cannot_join_records_hold_reason(self):
        self.take_confirm(0)
        # Revised frame 2 only observes lane 2, two lateral steps from lane 0.
        rows = readings(self.cfg, [0, 0, 2, 2], revision=2)
        for index, reading in enumerate(rows):
            if reading.frame == 2:
                rows[index] = Reading.from_json(
                    camera(reading.source, 2, 2, [None, None, 20]), self.cfg)
        broken = Evidence.collect(self.cfg, rows)
        decision, manifest = self.adopt(broken, "adopt-broken")
        self.assertIsNone(manifest)
        self.assertEqual(decision["status"], "held")
        self.assertEqual(decision["reason"], HoldReason.PREFIX_JOIN_ILLEGAL)
        self.assertEqual(decision["frame"], 2)
        self.assertEqual(self.desk.active["manifest"], self.manifest["digest"])

    def test_disconnected_evidence_without_prefix_holds_at_frame(self):
        disconnected = [
            Reading.from_json(camera(source, frame, 2, (0, None, None) if frame < 2
                                     else (None, None, 0)), self.cfg)
            for source, _ in self.cfg.sources for frame in range(4)]
        evidence = Evidence.collect(self.cfg, disconnected)
        decision, manifest = self.adopt(evidence, "adopt-disconnected")
        self.assertIsNone(manifest)
        self.assertEqual(decision["reason"], HoldReason.NO_CONTINUOUS_TRACK)
        self.assertEqual(decision["frame"], 2)
        self.assertEqual(self.desk.active["manifest"], self.manifest["digest"])

    def test_prefix_lane_masked_by_revision_is_distinct_hold_reason(self):
        self.take_confirm(0)
        # The revision masks the confirmed frame-1 lane for every source, so
        # the retained prefix itself is no longer an observed position.
        rows = readings(self.cfg, [0, 0, 1, 2], revision=2)
        for index, reading in enumerate(rows):
            if reading.frame == 1:
                rows[index] = Reading.from_json(
                    camera(reading.source, 1, 2, [None, 20, None]), self.cfg)
        evidence = Evidence.collect(self.cfg, rows)
        decision, manifest = self.adopt(evidence, "adopt-masked-prefix")
        self.assertIsNone(manifest)
        self.assertEqual(decision["reason"], HoldReason.PREFIX_UNOBSERVED)
        self.assertEqual(decision["frame"], 1)
        self.assertEqual(self.desk.active["manifest"], self.manifest["digest"])

    def test_adoption_requires_an_issued_edition(self):
        desk = Desk()
        with self.assertRaises(Conflict):
            desk.adopt("adopt-1", self.manifest["digest"], self.cfg, self.evidence, lambda key: None)

    def test_finished_edition_adopts_without_a_next_page(self):
        self.take_confirm(0)
        self.take_confirm(1)
        revised, evidence = edition(self.cfg, readings(self.cfg, [0, 0, 1, 2], revision=2))
        decision, manifest = self.adopt(evidence)
        self.assertEqual(decision["next_page"], None)
        self.assertTrue(self.desk.active["finished"])
        self.assertEqual(decision["confirmed"]["stop"], 4)
        self.assertEqual(len(decision["receipts"]), 2)
