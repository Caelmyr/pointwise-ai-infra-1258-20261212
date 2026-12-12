from copy import deepcopy
from unittest import TestCase

from tests.hall import grid, reading
from tiletrace.edition.manifest import (compile_edition, edition_comments, page_diff, verify_basis,
                                       verify_edition, verify_sources)
from tiletrace.edition.pages import check_page, export_slice, layout, paginate
from tiletrace.evidence.report import Evidence
from tiletrace.tracking.decode import solve
from tiletrace.wire import digest


class TestEdition(TestCase):
    def setUp(self):
        self.cfg = grid(frames=5, page_size=2)
        rows = [reading(self.cfg, source, frame, (3 - frame, 5, None))
                for frame in range(5) for source, _ in self.cfg.sources]
        self.evidence = Evidence.collect(self.cfg, rows)
        self.track = solve(self.evidence.matrix, self.cfg.max_step)
        self.record = compile_edition(self.cfg, self.evidence, self.track)

    def test_tail_page_neither_drops_nor_pads_frames(self):
        self.assertEqual([(p.start, p.stop) for p in paginate(self.track.lanes, 2)], [(0, 2), (2, 4), (4, 5)])
        tail = self.record["pages"][-1]
        self.assertEqual(tail["labels"], [{"frame": 4, "lane": 1}])
        self.assertEqual(layout(self.record, 2, 5), {"page_size": 2, "tail_width": 1})
        self.assertEqual(verify_edition(self.record)["frames"], 5)

    def test_page_checks_position_before_accepting_valid_checksum(self):
        page = self.record["pages"][0]
        wrong = {key: value for key, value in page.items() if key != "digest"}
        wrong["labels"] = [{"frame": 1, "lane": 1}, {"frame": 2, "lane": 1}]
        with self.assertRaisesRegex(ValueError, "skipped or duplicated"):
            check_page({**wrong, "digest": digest(wrong)}, 0, 0)

    def test_tampered_manifest_digest_rejected(self):
        changed = deepcopy(self.record)
        changed["score"] += 1
        with self.assertRaisesRegex(ValueError, "manifest checksum"):
            verify_edition(changed)

    def test_wrong_signed_score_still_rejected_after_redigest(self):
        content = {key: value for key, value in self.record.items() if key != "digest"}
        content["score"] += 1
        manifest = {**content, "digest": digest(content)}
        self.assertEqual(verify_edition(manifest)["pages"], 3)
        with self.assertRaisesRegex(ValueError, "score disagrees"):
            verify_basis(self.cfg, manifest, self.evidence.to_record())

    def test_equal_page_labels_after_new_evidence_keep_separate_manifest(self):
        previous = self.evidence.source_basis()
        frame = reading(self.cfg, "front", 4, (-1, 5, None), revision=2)
        readings = [reading(self.cfg, row["source"], row["frame"], row["scores"], row["revision"])
                    for row in previous]
        changed = Evidence.collect(self.cfg, [*readings, frame])
        edition = compile_edition(self.cfg, changed, self.track)
        self.assertNotEqual(edition["digest"], self.record["digest"])
        self.assertTrue(all(not row["labels_changed"] for row in page_diff(self.record, edition)))

    def test_export_slice_reaches_last_absolute_frame(self):
        result = export_slice(self.record, 1, 5)
        self.assertEqual([[x["frame"] for x in page["labels"]] for page in result["pages"]], [[1], [2, 3], [4]])
        with self.assertRaises(ValueError):
            export_slice(self.record, 2, 6)

    def test_sources_recompute_exactly_after_round_trip(self):
        basis = self.evidence.to_record()
        proof = verify_basis(self.cfg, self.record, basis)
        self.assertEqual(verify_sources(self.cfg, basis), {"source_observations": 10, "ready_frames": 5})
        self.assertEqual(edition_comments(self.record, proof)["lane_frames"], {"1": 5})
        corrupt = deepcopy(basis)
        changed_frame = corrupt["frames"][0]
        changed_frame["scores"][1] += 1
        with self.assertRaisesRegex(ValueError, "disagree"):
            verify_sources(self.cfg, corrupt)
