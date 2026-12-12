"""Evidence reports retain source identity as well as the numeric grid."""
from dataclasses import dataclass

from tiletrace.evidence.frames import blockers, frame_series
from tiletrace.wire import digest


@dataclass(frozen=True, slots=True)
class Evidence:
    grid: object
    frames: tuple

    @classmethod
    def collect(cls, grid, readings):
        return cls(grid, frame_series(grid, readings))

    @property
    def matrix(self):
        return tuple(frame.scores for frame in self.frames)

    @property
    def coverage(self):
        return {
            "frame_count": self.grid.frames,
            "ready_frames": sum(frame.eligible for frame in self.frames),
            "blocked": blockers(self.frames),
        }

    @property
    def ready(self):
        return all(frame.eligible for frame in self.frames)

    def source_basis(self):
        return [reading.json() for frame in self.frames for reading in frame.sources]

    def content(self):
        return {"run": self.grid.run, "grid": self.grid.fingerprint,
                "coverage": self.coverage, "frames": [frame.json() for frame in self.frames],
                "source_basis": self.source_basis()}

    def to_record(self):
        content = self.content()
        return {"digest": digest(content), **content}


def source_changes(before, after):
    """Describe changed worker/frame contributions between two reports."""
    old = {(value["frame"], value["source"]): value for value in before["source_basis"]}
    new = {(value["frame"], value["source"]): value for value in after["source_basis"]}
    rows = []
    for index, source in sorted(old.keys() | new.keys()):
        left = old.get((index, source))
        right = new.get((index, source))
        if left != right:
            rows.append({"frame": index, "source": source,
                         "before": left["revision"] if left else None,
                         "after": right["revision"] if right else None})
    return rows


def explain_lane(evidence, frame_index, lane):
    from tiletrace.evidence.frames import contributions
    from tiletrace.wire import integer

    integer(frame_index, "frame", 0, evidence.grid.frames - 1)
    integer(lane, "lane", 0, evidence.grid.lanes - 1)
    frame = evidence.frames[frame_index]
    return {"frame": frame_index, "lane": lane, "candidate": frame.eligible,
            "score": frame.scores[lane], "terms": contributions(frame, evidence.grid, lane)}


def inventory(evidence):
    """Show complete inputs, masks and gaps without deriving model probabilities."""
    from tiletrace.evidence.frames import contiguous_gaps, source_coverage

    count = evidence.grid.frames * evidence.grid.lanes
    observed = sum(value is not None for row in evidence.matrix for value in row)
    return {"run": evidence.grid.run, "coverage": evidence.coverage,
            "workers": source_coverage(evidence.frames, evidence.grid),
            "gaps": contiguous_gaps(evidence.frames), "score_range": observed_range(evidence.frames),
            "masked_cells": count - observed, "observed_cells": observed}


def observed_range(frames):
    bounds = []
    for frame in frames:
        if not frame.eligible:
            continue
        valid = [score for score in frame.scores if score is not None]
        bounds.append((min(valid), max(valid)))
    if not bounds:
        return None
    return {"low": min(pair[0] for pair in bounds), "high": max(pair[1] for pair in bounds)}
