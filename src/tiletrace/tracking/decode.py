"""Max-sum dynamic programming with a stable full-path tie order."""
from dataclasses import dataclass

from tiletrace.tracking.paths import Track


class Unreachable(ValueError):
    def __init__(self, frame):
        super().__init__(f"no continuous observed track through frame {frame}")
        self.frame = frame


@dataclass(frozen=True, slots=True)
class Layer:
    totals: dict[int, int]
    ranks: dict[int, int]
    parents: dict[int, int]


def start_layer(row):
    totals = {lane: value for lane, value in enumerate(row) if value is not None}
    ranks = {lane: rank for rank, lane in enumerate(totals)}
    return Layer(totals, ranks, {})


def advance(previous, row, max_step):
    totals = {}
    parents = {}
    width = len(row)
    for lane, value in enumerate(row):
        if value is None:
            continue
        lower = max(0, lane - max_step)
        upper = min(width, lane + max_step + 1)
        eligible = (prior for prior in range(lower, upper) if prior in previous.totals)
        parent = min(eligible, key=lambda prior: (-previous.totals[prior], previous.ranks[prior]), default=None)
        if parent is not None:
            totals[lane] = previous.totals[parent] + value
            parents[lane] = parent
    # Prefix ranks order the *whole* paths. Lane order alone cannot break later ties.
    order = sorted(totals, key=lambda lane: (previous.ranks[parents[lane]], lane))
    return Layer(totals, {lane: rank for rank, lane in enumerate(order)}, parents)


def walk(matrix, max_step):
    if not matrix:
        raise ValueError("no frames to decode")
    first = start_layer(matrix[0])
    if not first.totals:
        raise Unreachable(0)
    yield first
    frame_count = len(matrix)
    width = len(matrix[0])
    previous = first
    for index in range(1, frame_count):
        row = matrix[index]
        if len(row) != width:
            raise ValueError("score matrix is not rectangular")
        current = advance(previous, row, max_step)
        if not current.totals:
            raise Unreachable(index)
        yield current
        previous = current


def solve(matrix, max_step):
    history = []
    for layer in walk(matrix, max_step):
        history.append(layer.parents)
    target = min(layer.totals, key=lambda lane: (-layer.totals[lane], layer.ranks[lane]))
    score = layer.totals[target]
    lanes = [target]
    for parents in reversed(history[1:]):
        target = parents[target]
        lanes.append(target)
    return Track(score, tuple(reversed(lanes)))


def solve_with_prefix(matrix, max_step, prefix):
    """Highest-scoring full track whose first lanes equal a confirmed prefix.

    The same layered ranking as :func:`solve` applies, so ties among suffixes
    keep the whole-track lane-order rule once the confirmed prefix is fixed.
    """
    if not matrix:
        raise ValueError("no frames to decode")
    if not prefix:
        return solve(matrix, max_step)
    if len(prefix) > len(matrix):
        raise ValueError("confirmed prefix is longer than the frame grid")
    width = len(matrix[0])
    total = 0
    previous = None
    for index, lane in enumerate(prefix):
        if len(matrix[index]) != width:
            raise ValueError("score matrix is not rectangular")
        if type(lane) is not int or not 0 <= lane < width or matrix[index][lane] is None:
            raise Unreachable(index)
        if previous is not None and abs(lane - previous) > max_step:
            raise Unreachable(index)
        total += matrix[index][lane]
        previous = lane
    if len(prefix) == len(matrix):
        return Track(total, tuple(prefix))
    anchor = prefix[-1]
    layer = Layer({anchor: total}, {anchor: 0}, {})
    history = []
    for index in range(len(prefix), len(matrix)):
        row = matrix[index]
        if len(row) != width:
            raise ValueError("score matrix is not rectangular")
        layer = advance(layer, row, max_step)
        if not layer.totals:
            raise Unreachable(index)
        history.append(layer.parents)
    target = min(layer.totals, key=lambda lane: (-layer.totals[lane], layer.ranks[lane]))
    score = layer.totals[target]
    suffix = [target]
    for parents in reversed(history):
        target = parents[target]
        suffix.append(target)
    suffix.reverse()
    return Track(score, tuple(prefix[:-1]) + tuple(suffix))


def reachable_widths(matrix, max_step):
    return [len(layer.totals) for layer in walk(matrix, max_step)]


def max_marginals(matrix, max_step):
    """Best complete path score passing through each particular frame and lane."""
    forward = [layer.totals for layer in walk(matrix, max_step)]
    backward = [layer.totals for layer in walk(matrix[::-1], max_step)]
    backward.reverse()
    result = []
    for row, prefix, suffix in zip(matrix, forward, backward):
        values = []
        for lane, value in enumerate(row):
            if lane not in prefix or lane not in suffix:
                values.append(None)
            else:
                values.append(prefix[lane] + suffix[lane] - value)
        result.append(values)
    return result
