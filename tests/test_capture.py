from unittest import TestCase

from tests.hall import grid, reading
from tiletrace.capture.intake import inspection_page, normalize, observed_by_source, plan_insert
from tiletrace.capture.model import Slice
from tiletrace.wire import Conflict


class TestCapture(TestCase):
    def setUp(self):
        self.cfg = grid()

    def row(self, source="front", frame=0, scores=(None, 0, -7), revision=1):
        return reading(self.cfg, source, frame, scores, revision).json()

    def test_sort_and_deduplicate(self):
        front = self.row()
        later = self.row(frame=3)
        batch = normalize([[later], [], [front, later]], self.cfg)
        expected = normalize([[front, later]], self.cfg)
        self.assertEqual(batch.fingerprint, expected.fingerprint)
        self.assertEqual([x.frame for x in batch.entries], [0, 3])
        self.assertEqual(batch.repeated, 1)

    def test_reject_conflict_across_chunks(self):
        first = self.row()
        conflict = {**first, "scores": [0, 0, -7]}
        with self.assertRaisesRegex(Conflict, "conflicting reading"):
            normalize([[first], [conflict]], self.cfg)

    def test_atomic_plan_rejects_stored_revision_conflict(self):
        first = self.row()
        second = self.row(frame=1)
        batch = normalize([[first, second]], self.cfg)
        existing = {batch.entries[1].key: (None, 0, 6)}
        with self.assertRaisesRegex(Conflict, "stored revision"):
            plan_insert(batch, existing)
        self.assertEqual(len(existing), 1)

    def test_known_mask_and_zero_are_distinct(self):
        item = normalize([[self.row()]], self.cfg).entries[0]
        self.assertEqual(item.scores, (None, 0, -7))
        stats = observed_by_source([item], self.cfg)
        self.assertEqual(stats["front"], {"observed": 2, "masked": 1, "negative": 1, "zero": 1})
        self.assertEqual(stats["overhead"]["observed"], 0)

    def test_bool_float_wrong_width_and_unknown_source_rejected(self):
        row = self.row()
        bad = [{**row, "scores": [True, 1, 2]}, {**row, "scores": [2.0, 1, 0]},
               {**row, "scores": [1, 2]}, {**row, "source": "walkie"}, {**row, "frame": 4}]
        for case in bad:
            with self.subTest(case=case), self.assertRaises(ValueError):
                normalize([[case]], self.cfg)

    def test_old_retry_and_new_revision_are_separate_identities(self):
        old = self.row()
        new = self.row(revision=4, scores=(0, 0, 8))
        batch = normalize([[new, old, old]], self.cfg)
        pending, duplicate = plan_insert(batch, {batch.entries[0].key: batch.entries[0].scores})
        self.assertEqual([item.revision for item in pending], [4])
        self.assertEqual(duplicate, 2)

    def test_source_history_cursor_reports_last_short_page(self):
        selector = Slice.from_json({"run": self.cfg.run, "source": "front", "limit": 1}, self.cfg)
        rows = [reading(self.cfg, "front", frame, (None, 1, 2)) for frame in (0, 1)]
        head = inspection_page(selector, rows)
        self.assertEqual(head["next"], [0, "front", 1])
        tail = inspection_page(selector, rows[1:])
        self.assertIsNone(tail["next"])
        self.assertEqual(tail["page_sources"]["front"]["masked_lanes"], 1)

    def test_range_cursor_cannot_resume_other_source(self):
        body = {"run": self.cfg.run, "source": "front", "after": [0, "overhead", 1]}
        with self.assertRaisesRegex(ValueError, "cursor source"):
            Slice.from_json(body, self.cfg)
