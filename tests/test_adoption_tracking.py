from itertools import product
from unittest import TestCase

from tiletrace.replay.measure import exhaustive
from tiletrace.tracking.decode import Unreachable, solve, solve_with_prefix
from tiletrace.tracking.paths import Track, footprint


class TestPrefixDecode(TestCase):
    def test_hall_revision_keeps_confirmed_zero_lane_prefix(self):
        matrix = [[0, 1, 10], [2, 4, 9], [0, 5, 7], [1, 4, 8]]
        global_track = solve(matrix, 1)
        self.assertEqual(global_track.lanes, (2, 2, 2, 2))
        with self.assertRaisesRegex(ValueError, "jumps too far"):
            # Splicing the global optimum straight onto the prefix is illegal.
            footprint(matrix, [0, 0, 2, 2], 1)
        constrained = solve_with_prefix(matrix, 1, (0, 0))
        self.assertEqual(constrained, Track(15, (0, 0, 1, 2)))
        # The unconditional optimum is still the global one without a prefix.
        self.assertEqual(solve_with_prefix(matrix, 1, ()), global_track)

    def test_prefix_constrained_result_is_best_among_matching_paths(self):
        matrix = [[7, 0, -3], [0, 2, 0], [-9, 1, 30], [-9, 0, 20]]
        prefix = (0,)
        options = [path for path in product(range(3), repeat=4)
                   if list(path[:len(prefix)]) == list(prefix)
                   and all(abs(a - b) <= 1 for a, b in zip(path, path[1:]))
                   and all(row[pos] is not None for row, pos in zip(matrix, path))]
        best = max(options, key=lambda path: (sum(row[pos] for row, pos in zip(matrix, path)),
                                              tuple(-lane for lane in path)))
        track = solve_with_prefix(matrix, 1, prefix)
        self.assertEqual(track.lanes, best)
        self.assertEqual(track.score, sum(row[pos] for row, pos in zip(matrix, best)))
        # Fixing frame 0 on lane 0 cannot beat the unconstrained optimum.
        self.assertLessEqual(track.score, exhaustive(matrix, 1)[0])
        self.assertEqual(solve(matrix, 1).score, 59)

    def test_full_length_prefix_is_scored_directly(self):
        matrix = [[0, 1, 10], [2, 4, 9], [0, 5, 7], [1, 4, 8]]
        track = solve_with_prefix(matrix, 1, (0, 0, 1, 2))
        self.assertEqual(track, Track(15, (0, 0, 1, 2)))

    def test_illegal_prefix_edge_reports_the_joining_frame(self):
        matrix = [[0, 1, 10], [2, 4, 9], [0, 5, 7], [1, 4, 8]]
        with self.assertRaises(Unreachable) as raised:
            solve_with_prefix(matrix, 1, (0, 2))
        self.assertEqual(raised.exception.frame, 1)

    def test_unobserved_prefix_lane_reports_prefix_frame(self):
        matrix = [[0, None, 10], [2, 4, 9]]
        with self.assertRaises(Unreachable) as raised:
            solve_with_prefix(matrix, 1, (1,))
        self.assertEqual(raised.exception.frame, 0)

    def test_disconnected_suffix_holds_at_absolute_frame(self):
        matrix = [[1, None, None], [2, None, None], [None, None, 8]]
        with self.assertRaises(Unreachable) as raised:
            solve_with_prefix(matrix, 1, (0, 0))
        self.assertEqual(raised.exception.frame, 2)

    def test_tied_suffixes_keep_full_track_lane_order(self):
        matrix = [[0, 0, 0], [1, -2, 1], [-1, 1, 1], [1, 1, -1]]
        track = solve_with_prefix(matrix, 2, (0,))
        expected = [path for path in product(range(3), repeat=4)
                    if path[0] == 0
                    and all(abs(a - b) <= 2 for a, b in zip(path, path[1:]))]
        best = max(expected, key=lambda path: (sum(row[pos] for row, pos in zip(matrix, path)),
                                               tuple(-lane for lane in path)))
        self.assertEqual(track.lanes, best)
