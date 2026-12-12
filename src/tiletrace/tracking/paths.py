"""Track operations on an indexed, signed confidence lattice."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Track:
    score: int
    lanes: tuple[int, ...]

    def labels(self):
        return [{"frame": index, "lane": lane} for index, lane in enumerate(self.lanes)]

    def json(self):
        return {"score": self.score, "lanes": list(self.lanes)}


def footprint(matrix, lanes, max_step):
    """Read local contributions and check every edge of a supplied full track."""
    if len(lanes) != len(matrix):
        raise ValueError("track length differs from the frame grid")
    previous = None
    result = []
    for index, (row, lane) in enumerate(zip(matrix, lanes)):
        if type(lane) is not int or not 0 <= lane < len(row):
            raise ValueError(f"track lane outside frame {index}")
        signed = row[lane]
        if signed is None:
            raise ValueError(f"unobserved lane at frame {index}")
        delta = 0 if previous is None else lane - previous
        if abs(delta) > max_step:
            raise ValueError(f"track jumps too far into frame {index}")
        result.append({"frame": index, "lane": lane, "evidence_score": signed, "lateral_step": delta})
        previous = lane
    return result


def describe(matrix, track, max_step):
    visits = footprint(matrix, track.lanes, max_step)
    total = sum(item["evidence_score"] for item in visits)
    if total != track.score:
        raise ValueError("track score disagrees with evidence")
    return {**track.json(), "steps": visits,
            "lane_changes": sum(item["lateral_step"] != 0 for item in visits),
            "frame_count": len(visits)}


def compare_tracks(old, new):
    if len(old) != len(new):
        raise ValueError("only tracks from the same frame grid are comparable")
    changes = []
    start = None
    for index, (left, right) in enumerate(zip(old, new)):
        if left != right:
            if start is None:
                start = index
        elif start is not None:
            changes.append({"start": start, "stop": index})
            start = None
    if start is not None:
        changes.append({"start": start, "stop": len(old)})
    return changes


def alternative_report(track, forced_scores):
    """Identify equal-score alternate lanes and the global score cost of a move."""
    if len(track.lanes) != len(forced_scores):
        raise ValueError("marginal frame grid disagrees with track")
    report = []
    for frame, (selected, row) in enumerate(zip(track.lanes, forced_scores)):
        if row[selected] != track.score:
            raise ValueError("chosen lane does not realize the track score")
        changes = []
        for lane, total in enumerate(row):
            if lane == selected or total is None:
                continue
            if total > track.score:
                raise ValueError("alternate lane has higher score than the track")
            changes.append({"lane": lane, "track_score": total, "cost": track.score - total})
        changes.sort(key=lambda item: (item["cost"], item["lane"]))
        report.append({"frame": frame, "chosen": selected, "alternatives": changes})
    return report


def lane_intervals(lanes):
    """Half-open runs useful when the annotator scrubs through a long clip."""
    if not lanes:
        return []
    runs = []
    start = 0
    current = lanes[0]
    for frame, lane in enumerate(lanes[1:], 1):
        if lane != current:
            runs.append({"start": start, "stop": frame, "lane": current})
            start = frame
            current = lane
    runs.append({"start": start, "stop": len(lanes), "lane": current})
    return runs
