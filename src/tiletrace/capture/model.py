"""Absolute video-frame grid and immutable camera-worker observations."""
from dataclasses import dataclass

from tiletrace.wire import digest, fields, integer, name, sequence

MAX_SCORE = 2**60
MAX_FRAMES = 4096
MAX_LANES = 64
MAX_BATCH = 32768
MAX_REVISION = 2**31 - 1


@dataclass(frozen=True, slots=True)
class Grid:
    run: str
    frames: int
    lanes: int
    max_step: int
    page_size: int
    sources: tuple[tuple[str, int], ...]

    @classmethod
    def from_json(cls, raw):
        fields(raw, ("run", "frames", "lanes", "max_step", "page_size", "sources"))
        frame_count = integer(raw["frames"], "frames", 1, MAX_FRAMES)
        lane_count = integer(raw["lanes"], "lanes", 2, MAX_LANES)
        sources = raw["sources"]
        if not isinstance(sources, dict) or not 1 <= len(sources) <= 16:
            raise ValueError("sources must list 1..16 named workers with integer weights")
        normal = tuple(sorted((name(key, "source"), integer(weight, "weight", 1, 1000))
                              for key, weight in sources.items()))
        return cls(name(raw["run"], "run"), frame_count, lane_count,
                   integer(raw["max_step"], "max_step", 0, min(lane_count - 1, 8)),
                   integer(raw["page_size"], "page_size", 1, frame_count), normal)

    def json(self):
        return {"run": self.run, "frames": self.frames, "lanes": self.lanes,
                "max_step": self.max_step, "page_size": self.page_size,
                "sources": dict(self.sources)}

    @property
    def fingerprint(self):
        return digest(self.json())


@dataclass(frozen=True, slots=True)
class Reading:
    source: str
    frame: int
    revision: int
    scores: tuple[int | None, ...]

    @classmethod
    def from_json(cls, raw, grid):
        fields(raw, ("source", "frame", "revision", "scores"))
        source = name(raw["source"], "source")
        if source not in dict(grid.sources):
            raise ValueError(f"source {source} is outside the grid")
        values = sequence(raw["scores"], "scores", grid.lanes, grid.lanes)
        normalized = tuple(None if value is None else integer(value, "score", -MAX_SCORE, MAX_SCORE)
                           for value in values)
        return cls(source, integer(raw["frame"], "frame", 0, grid.frames - 1),
                   integer(raw["revision"], "revision", 1, MAX_REVISION), normalized)

    @property
    def key(self):
        return self.frame, self.source, self.revision

    @property
    def cell(self):
        return self.frame, self.source

    def json(self):
        return {"source": self.source, "frame": self.frame,
                "revision": self.revision, "scores": list(self.scores)}


@dataclass(frozen=True, slots=True)
class Slice:
    """Half-open selectors for inspecting stored acquisition history."""

    start: int
    stop: int
    source: str | None
    limit: int
    after: tuple[int, str, int] | None

    @classmethod
    def from_json(cls, raw, grid):
        optional = ("start", "stop", "source", "limit", "after")
        fields(raw, ("run",), optional)
        start = integer(raw.get("start", 0), "start", 0, grid.frames - 1)
        stop = integer(raw.get("stop", grid.frames), "stop", start + 1, grid.frames)
        source = raw.get("source")
        if source is not None:
            name(source, "source")
            if source not in dict(grid.sources):
                raise ValueError("source is outside the grid")
        limit = integer(raw.get("limit", 50), "limit", 1, 200)
        after = raw.get("after")
        if after is not None:
            sequence(after, "after", 3, 3)
            frame = integer(after[0], "cursor frame", start, stop - 1)
            worker = name(after[1], "cursor source")
            if worker not in dict(grid.sources) or (source is not None and source != worker):
                raise ValueError("cursor source is outside the selected history")
            revision = integer(after[2], "cursor revision", 1, MAX_REVISION)
            after = (frame, worker, revision)
        return cls(start, stop, source, limit, after)

    def describe(self):
        return {"start": self.start, "stop": self.stop, "source": self.source, "limit": self.limit}
