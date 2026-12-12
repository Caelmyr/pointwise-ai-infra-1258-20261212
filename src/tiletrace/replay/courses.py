"""Repeatable training-label input for the demo and resource measurements."""
from random import Random
from tempfile import TemporaryDirectory
from pathlib import Path

from tiletrace.capture import Grid

STABLE = ((8, 1, 0), (8, 2, 1), (8, 3, 2), (8, 1, 0))
REVISED = ((0, 1, 10), (2, 4, 9), (0, 5, 7), (1, 4, 8))


def camera(source, frame, revision, scores):
    return {"source": source, "frame": frame, "revision": revision, "scores": list(scores)}


def overview():
    return Grid.from_json({"run": "hall-west", "frames": 4, "lanes": 3, "max_step": 1,
                           "page_size": 2, "sources": {"front": 1, "overhead": 1}})


def course_readings(revised=False):
    trials = REVISED if revised else STABLE
    for index, scores in enumerate(trials):
        yield camera("front", index, 2 if revised else 1, scores)
        if not revised:
            yield camera("overhead", index, 1, [0, 0, 0])


def training_course(frames, seed, synthetic_revisions=True):
    grid = Grid.from_json({"run": "bench-hall", "frames": frames, "lanes": 6,
                           "max_step": 1, "page_size": min(19, frames),
                           "sources": {"roof": 2, "cart": 1, "mirror": 3}})
    random = Random(seed)
    rows = []
    lane = random.randrange(grid.lanes)
    for index in range(frames):
        lane = random.choice(range(max(0, lane - 1), min(grid.lanes, lane + 2)))
        for source, _ in grid.sources:
            scores = [random.randint(-9000, 9000) for _ in range(grid.lanes)]
            scores[lane] += 20000
            masked = random.choice([candidate for candidate in range(grid.lanes) if candidate != lane])
            scores[masked] = None
            if synthetic_revisions and random.randrange(7) == 0:
                rows.append(camera(source, index, 1, [None] * grid.lanes))
                revision = 2
            else:
                revision = 1
            rows.append(camera(source, index, revision, scores))
    return grid, rows


def chunks(rows, width):
    if width <= 0:
        raise ValueError("chunk width must be positive")
    return [rows[offset:offset + width] for offset in range(0, len(rows), width)]


def demo():
    from tiletrace.workbench import Workbench

    with TemporaryDirectory(prefix="tiletrace-") as temp:
        work = Workbench(Path(temp) / "annotation.sqlite")
        grid = overview()

        def command(action, **payload):
            return work.execute(action, {"run": grid.run, **payload})

        command("configure", grid=grid.json())
        command("ingest", chunks=chunks(list(course_readings()), 3))
        result = command("build")
        manifest = result["manifest"]
        command("issue", manifest=manifest["digest"])
        for page in manifest["pages"]:
            number = page["page"]
            lease = command("take", request=f"take-{number}", worker="annotator")
            command("confirm", request=f"confirm-{number}", worker="annotator",
                    lease=lease["lease"], labels=lease["labels"])
        status = command("status")
        return {"run": grid.run, "manifest": manifest, "desk": status["active"],
                "receipts": command("receipts")["receipts"], "checks": command("checks")}
