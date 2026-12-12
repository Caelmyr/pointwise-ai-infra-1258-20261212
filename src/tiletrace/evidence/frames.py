"""Exact per-lane evidence on the absolute frame grid."""
from dataclasses import dataclass

from tiletrace.capture import Reading
from tiletrace.wire import Conflict


@dataclass(frozen=True, slots=True)
class Frame:
    index: int
    scores: tuple[int | None, ...]
    sources: tuple[Reading, ...]
    missing: tuple[str, ...]

    def json(self):
        return {"frame": self.index, "scores": list(self.scores),
                "revisions": {reading.source: reading.revision for reading in self.sources},
                "missing": list(self.missing), "eligible": self.eligible}

    @property
    def eligible(self):
        return not self.missing and any(value is not None for value in self.scores)


def active_readings(readings):
    """Select replacements by worker and frame, in either arrival direction."""
    selected = {}
    for reading in readings:
        prior = selected.get(reading.cell)
        if prior is None or reading.revision > prior.revision:
            selected[reading.cell] = reading
        elif reading.revision == prior.revision and reading != prior:
            raise Conflict(f"ambiguous revision at {reading.cell}")
    return selected


def project_frame(index, grid, selected):
    scores = [0] * grid.lanes
    counts = [0] * grid.lanes
    missing = []
    used = []
    for source, weight in grid.sources:
        reading = selected.get((index, source))
        if reading is None:
            missing.append(source)
            continue
        used.append(reading)
        for lane, value in enumerate(reading.scores):
            if value is not None:
                scores[lane] += weight * value
                counts[lane] += 1
    values = tuple(total if count else None for total, count in zip(scores, counts))
    return Frame(index, values, tuple(used), tuple(missing))


def frame_series(grid, readings):
    selected = active_readings(readings)
    return tuple(project_frame(index, grid, selected) for index in range(grid.frames))


def blockers(frames):
    output = []
    for frame in frames:
        if frame.missing:
            output.append({"frame": frame.index, "reason": "missing-sources", "sources": list(frame.missing)})
        elif not frame.eligible:
            output.append({"frame": frame.index, "reason": "no-observed-lane"})
    return output


def contributions(frame, grid, lane):
    """Expose exactly which source terms formed this signed lane score."""
    chosen = {reading.source: reading for reading in frame.sources}
    result = []
    for source, weight in grid.sources:
        reading = chosen.get(source)
        if reading is None:
            result.append({"source": source, "weight": weight, "reason": "missing-source"})
            continue
        value = reading.scores[lane]
        if value is None:
            result.append({"source": source, "weight": weight, "revision": reading.revision,
                           "reason": "masked"})
        else:
            result.append({"source": source, "weight": weight, "revision": reading.revision,
                           "reading": value, "contribution": weight * value})
    return result


def source_coverage(frames, grid):
    stats = {source: {"available_frames": 0, "all_masked_frames": 0, "observed_cells": 0,
                      "missing_frames": []} for source, _ in grid.sources}
    for frame in frames:
        for worker in frame.missing:
            stats[worker]["missing_frames"].append(frame.index)
        for reading in frame.sources:
            record = stats[reading.source]
            active = sum(score is not None for score in reading.scores)
            record["available_frames"] += 1
            record["all_masked_frames"] += int(active == 0)
            record["observed_cells"] += active
    return stats


def contiguous_gaps(frames):
    gaps = []
    first = None
    for frame in frames:
        if frame.eligible:
            if first is not None:
                gaps.append({"start": first, "stop": frame.index})
                first = None
        elif first is None:
            first = frame.index
    if first is not None:
        gaps.append({"start": first, "stop": len(frames)})
    return gaps
