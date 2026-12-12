"""Normalize transport chunks before any camera reading is written."""
from dataclasses import dataclass

from tiletrace.capture.model import MAX_BATCH, Reading
from tiletrace.wire import Conflict, digest, sequence


@dataclass(frozen=True, slots=True)
class Batch:
    entries: tuple[Reading, ...]
    repeated: int

    @property
    def fingerprint(self):
        return digest([item.json() for item in self.entries])


def normalize(chunks, grid):
    sequence(chunks, "chunks", 1, MAX_BATCH)
    unique = {}
    count = 0
    for chunk in chunks:
        sequence(chunk, "chunk", 0, MAX_BATCH)
        count += len(chunk)
        if count > MAX_BATCH:
            raise ValueError("batch row limit exceeded")
        for raw in chunk:
            item = Reading.from_json(raw, grid)
            prior = unique.get(item.key)
            if prior is not None and item != prior:
                raise Conflict(f"conflicting reading for {item.source} frame {item.frame} revision {item.revision}")
            unique[item.key] = item
    if not count:
        raise ValueError("chunks contain no observations")
    return Batch(tuple(unique[key] for key in sorted(unique)), count - len(unique))


def plan_insert(batch, existing):
    """Check every immutable identity before inserting any part of the batch."""
    pending = []
    repeated = batch.repeated
    for entry in batch.entries:
        prior_scores = existing.get(entry.key)
        if prior_scores is None:
            pending.append(entry)
        elif prior_scores == entry.scores:
            repeated += 1
        else:
            raise Conflict(f"stored revision disagrees for {entry.source} frame {entry.frame} revision {entry.revision}")
    return pending, repeated


def ingest_summary(batch, inserted, repeated):
    frames = sorted({entry.frame for entry in batch.entries})
    workers = sorted({entry.source for entry in batch.entries})
    return {"observations_added": len(inserted), "duplicate_rows": repeated,
            "fingerprint": batch.fingerprint, "frames": frames, "sources": workers}


def inspection_page(selector, readings):
    """Build a cursor from actual rows, retaining the final short page."""
    visible = readings[:selector.limit]
    following = list(visible[-1].key) if len(readings) > selector.limit else None
    sources = {}
    for reading in visible:
        summary = sources.setdefault(reading.source, {"rows": 0, "masked_lanes": 0})
        summary["rows"] += 1
        summary["masked_lanes"] += reading.scores.count(None)
    return {"window": selector.describe(), "rows": [item.json() for item in visible],
            "next": following, "page_sources": sources}


def observed_by_source(entries, grid):
    counts = {source: {"observed": 0, "masked": 0, "negative": 0, "zero": 0} for source, _ in grid.sources}
    for entry in entries:
        summary = counts[entry.source]
        for score in entry.scores:
            if score is None:
                summary["masked"] += 1
            else:
                summary["observed"] += 1
                summary["negative"] += int(score < 0)
                summary["zero"] += int(score == 0)
    return counts
