from unittest import TestCase

from tests.hall import grid, reading
from tiletrace.evidence.report import Evidence, explain_lane, inventory, source_changes


class TestEvidence(TestCase):
    def setUp(self):
        self.grid = grid(frames=3, sources={"front": 2, "overhead": 1})

    def read(self, source, frame, values, revision=1):
        return reading(self.grid, source, frame, values, revision)

    def test_signed_large_cancellation(self):
        readings = [self.read("front", 0, (2**55, -3, None)),
                    self.read("overhead", 0, (-(2**56) + 1, 8, 0))]
        forward = Evidence.collect(self.grid, readings)
        reverse = Evidence.collect(self.grid, reversed(readings))
        self.assertEqual(forward.matrix[0], (1, 2, 0))
        self.assertEqual(forward.to_record(), reverse.to_record())

    def test_missing_source_distinguished_from_zero(self):
        row = self.read("front", 0, (0, 0, 0))
        current = Evidence.collect(self.grid, [row])
        self.assertFalse(current.ready)
        self.assertEqual(current.coverage["blocked"][0], {"frame": 0, "reason": "missing-sources", "sources": ["overhead"]})
        zero = self.read("overhead", 0, (0, None, None))
        complete = Evidence.collect(self.grid, [zero, row])
        self.assertEqual(complete.coverage["ready_frames"], 1)
        self.assertTrue(complete.frames[0].eligible)

    def test_revision_entire_row_replaces_old_entries(self):
        prior = self.read("front", 0, (90, 10, 30))
        new = self.read("front", 0, (None, -5, 0), revision=2)
        overhead = self.read("overhead", 0, (None, 0, 0))
        before = Evidence.collect(self.grid, [prior, overhead]).to_record()
        report = Evidence.collect(self.grid, [new, prior, overhead, prior])
        self.assertEqual(report.matrix[0], (None, -10, 0))
        self.assertEqual(source_changes(before, report.to_record()),
                         [{"frame": 0, "source": "front", "before": 1, "after": 2}])

    def test_all_masked_has_own_reason_even_with_full_source_list(self):
        rows = [self.read(source, 1, (None, None, None)) for source, _ in self.grid.sources]
        report = Evidence.collect(self.grid, rows)
        self.assertEqual(report.coverage["blocked"][1], {"frame": 1, "reason": "no-observed-lane"})
        self.assertIsNone(inventory(report)["score_range"])

    def test_gap_summary_includes_tail_and_workers(self):
        rows = [self.read(source, 1, (-4, None, 0)) for source, _ in self.grid.sources]
        report = inventory(Evidence.collect(self.grid, rows))
        self.assertEqual(report["gaps"], [{"start": 0, "stop": 1}, {"start": 2, "stop": 3}])
        self.assertEqual(report["workers"]["front"]["missing_frames"], [0, 2])
        self.assertEqual(report["workers"]["front"]["observed_cells"], 2)
        self.assertEqual(report["score_range"], {"low": -12, "high": 0})

    def test_term_report_preserves_mask_and_exact_weight(self):
        rows = [self.read("front", 0, (-3, 2, None)), self.read("overhead", 0, (None, 0, None))]
        report = Evidence.collect(self.grid, rows)
        cell = explain_lane(report, 0, 0)
        self.assertTrue(cell["candidate"])
        self.assertEqual(cell["score"], -6)
        self.assertEqual(cell["terms"][0]["contribution"], -6)
        self.assertEqual(cell["terms"][1]["reason"], "masked")
        with self.assertRaises(ValueError):
            explain_lane(report, 0, 3)

    def test_digest_tracks_corrected_source_even_when_scores_equal(self):
        first = self.read("front", 0, (0, 0, 0))
        next_revision = self.read("front", 0, (0, 0, 0), revision=2)
        old = Evidence.collect(self.grid, [first]).to_record()
        new = Evidence.collect(self.grid, [first, next_revision]).to_record()
        self.assertEqual(old["frames"][0]["scores"], new["frames"][0]["scores"])
        self.assertNotEqual(old["digest"], new["digest"])
