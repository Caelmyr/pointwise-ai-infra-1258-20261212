from itertools import product
from random import Random
from unittest import TestCase

from tiletrace.replay.measure import exhaustive
from tiletrace.tracking.decode import Unreachable, max_marginals, reachable_widths, solve
from tiletrace.tracking.paths import Track, alternative_report, compare_tracks, describe, footprint, lane_intervals


class TestTracking(TestCase):
    def test_global_choice_across_frame_boundaries(self):
        matrix = [[7, 0, -3], [0, 2, 0], [-9, 1, 30], [-9, 0, 20]]
        result = solve(matrix, 1)
        self.assertEqual(result, Track(59, (0, 1, 2, 2)))
        self.assertEqual(describe(matrix, result, 1)["lane_changes"], 2)

    def test_same_score_uses_full_path_lexicographic_rule(self):
        matrix = [[0, 1, 0], [1, -2, 1], [-1, 1, 1], [1, 1, -1]]
        for max_step in (0, 1, 2):
            expected = exhaustive(matrix, max_step)
            actual = solve(matrix, max_step)
            self.assertEqual((actual.score, actual.lanes), expected)

    def test_disconnected_observations_fail_at_absolute_frame(self):
        matrix = [[1, None, None], [2, None, None], [None, None, 8]]
        with self.assertRaises(Unreachable) as raised:
            solve(matrix, 1)
        self.assertEqual(raised.exception.frame, 2)

    def test_negative_scores_have_no_missing_zero_path(self):
        matrix = [[-4, None, -2], [-9, -5, None]]
        self.assertEqual(solve(matrix, 1), Track(-7, (2, 1)))
        self.assertEqual(reachable_widths(matrix, 1), [2, 2])

    def test_exhaustive_random_paths_cover_ties_and_masking(self):
        rng = Random(147)
        for _ in range(30):
            matrix = [[rng.choice([None, -1, 0, 0, 1]) for _ in range(3)] for _ in range(4)]
            expected = exhaustive(matrix, 1)
            if expected is None:
                with self.assertRaises(Unreachable):
                    solve(matrix, 1)
            else:
                actual = solve(matrix, 1)
                self.assertEqual((actual.score, actual.lanes), expected)

    def test_forced_lane_totals_against_all_legal_paths(self):
        matrix = [[9, -1, None], [0, 2, 1], [None, 5, 9]]
        marginals = max_marginals(matrix, 1)
        for frame, lane in product(range(3), repeat=2):
            allowed = [path for path in product(range(3), repeat=3)
                       if path[frame] == lane and all(abs(a - b) <= 1 for a, b in zip(path, path[1:]))
                       and all(row[pos] is not None for row, pos in zip(matrix, path))]
            score = max((sum(row[pos] for row, pos in zip(matrix, path)) for path in allowed), default=None)
            self.assertEqual(marginals[frame][lane], score)
        track = solve(matrix, 1)
        for row in alternative_report(track, marginals):
            self.assertTrue(all(item["cost"] >= 0 for item in row["alternatives"]))

    def test_footprint_detects_illegal_prefix_join(self):
        matrix = [[0, 1, 10], [2, 4, 9], [0, 5, 7], [1, 4, 8]]
        with self.assertRaisesRegex(ValueError, "frame 2"):
            footprint(matrix, [0, 0, 2, 2], 1)
        with self.assertRaisesRegex(ValueError, "score disagrees"):
            describe(matrix, Track(34, (0, 0, 1, 2)), 1)
        self.assertEqual(describe(matrix, Track(15, (0, 0, 1, 2)), 1)["score"], 15)

    def test_lane_interval_breaks_and_terminal_segment(self):
        self.assertEqual(compare_tracks([0, 1, 1, 2], [0, 2, 1, 1]),
                         [{"start": 1, "stop": 2}, {"start": 3, "stop": 4}])
        self.assertEqual(lane_intervals([0, 0, 1]),
                         [{"start": 0, "stop": 2, "lane": 0}, {"start": 2, "stop": 3, "lane": 1}])
