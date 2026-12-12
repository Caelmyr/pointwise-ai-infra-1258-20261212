from unittest import TestCase

from tiletrace.replay.courses import chunks, demo, training_course
from tiletrace.replay.measure import bench, build_report, exhaustive, fuzz, replay_variants
from tiletrace.tracking.decode import solve


class TestReplay(TestCase):
    def test_odd_transport_tail_with_revisions(self):
        grid, rows = training_course(13, 74)
        variants = replay_variants(grid, rows, 27)
        outputs = {key: build_report(grid, value)[0] for key, value in variants.items()}
        for result in outputs.values():
            self.assertEqual(result, outputs["one-batch"])
            self.assertEqual(result["pages"][-1]["stop"], 13)
        self.assertEqual(sum(map(len, variants["singletons"])), len(rows))
        self.assertTrue(len(variants["shuffled-duplicates"]) > 1)

    def test_prior_revisions_dont_fill_replaced_masked_lane(self):
        grid, rows = training_course(4, 831)
        first, *_ = rows
        replaced = {**first, "revision": 9, "scores": [None] * 6}
        out, report = build_report(grid, chunks([*rows, replaced], 3))
        source = report.frames[first["frame"]].json()["revisions"]
        self.assertEqual(source[first["source"]], 9)
        self.assertEqual(len(out["lanes"]), 4)

    def test_fuzz_proves_layout_and_exhaustive_comparisons(self):
        result = fuzz(7, 3, 6)
        self.assertEqual(result, {"seed": 6, "frames": 7, "rounds": 3, "layout_comparisons": 9,
                                  "exhaustive_checks": 3, "invariant": True})
        self.assertEqual(fuzz(7, 3, 6), result)

    def test_exhaustive_oracle_handles_unreachable_case(self):
        self.assertIsNone(exhaustive([[0, None, None], [None, None, 0]], 1))
        row = [[0, 0, 0], [0, 0, 0]]
        actual = solve(row, 1)
        self.assertEqual(exhaustive(row, 1), (actual.score, actual.lanes))
        self.assertEqual(actual.lanes, (0, 0))

    def test_benchmark_uses_elapsed_samples_and_observed_allocation(self):
        report = bench(3, 3, 44)
        self.assertEqual(len(report["latency_samples_ms"]), 3)
        self.assertEqual(report["p95_ms"], max(report["latency_samples_ms"]))
        self.assertAlmostEqual(report["frames_per_second"] * report["wall_measured_seconds"], 9)
        self.assertAlmostEqual(report["rows_per_second"] * report["wall_measured_seconds"], 3 * report["rows_per_run"])
        self.assertGreater(report["peak_tracemalloc_bytes"], 0)
        self.assertEqual(len(report["manifest"]), 64)

    def test_demo_completes_a_real_recording(self):
        result = demo()
        self.assertEqual(result["manifest"]["score"], 32)
        self.assertTrue(result["desk"]["finished"])
        self.assertEqual(result["desk"]["confirmed_frames"], 4)
        self.assertEqual([row["page"] for row in result["receipts"]], [0, 1])
        self.assertTrue(result["checks"]["healthy"])
