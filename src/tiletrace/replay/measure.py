"""Exact small-track oracle and measured merge-to-manifest replays."""
from itertools import product
from math import ceil
from random import Random
from time import perf_counter_ns
import tracemalloc

from tiletrace.capture import normalize
from tiletrace.edition import compile_edition, verify_edition
from tiletrace.evidence import Evidence
from tiletrace.replay.courses import chunks, training_course
from tiletrace.tracking import solve
from tiletrace.wire import integer


def build_report(grid, transport):
    rows = normalize(transport, grid).entries
    evidence = Evidence.collect(grid, rows)
    if not evidence.ready:
        raise ValueError("replay course is incomplete")
    key = evidence.to_record()["digest"]
    track = solve(evidence.matrix, grid.max_step)
    manifest = compile_edition(grid, evidence, track)
    verify_edition(manifest)
    if manifest["evidence"] != key:
        raise ValueError("manifest lost the normalized evidence identity")
    return manifest, evidence


def exhaustive(matrix, max_step):
    """Enumerate short paths independently of the layered decoder."""
    options = [[lane for lane, score in enumerate(row) if score is not None] for row in matrix]
    best = None
    for path in product(*options):
        if any(abs(left - right) > max_step for left, right in zip(path, path[1:])):
            continue
        score = sum(row[lane] for row, lane in zip(matrix, path))
        item = (-score, path)
        if best is None or item < best:
            best = item
    if best is None:
        return None
    return -best[0], best[1]


def replay_variants(grid, rows, seed):
    random = Random(seed)
    shuffled = [*rows, *rows[::4]]
    random.shuffle(shuffled)
    width = random.randint(2, 13)
    return {"one-batch": [rows], "singletons": chunks(rows, 1),
            "reverse-tail": chunks(list(reversed(rows)), 7),
            "shuffled-duplicates": chunks(shuffled, width)}


def fuzz(frames, rounds, seed):
    integer(frames, "frames", 1, 128)
    integer(rounds, "rounds", 1, 200)
    random = Random(seed)
    checked = 0
    oracles = 0
    for _ in range(rounds):
        trial = random.randrange(2**31)
        grid, rows = training_course(frames, trial)
        variants = replay_variants(grid, rows, trial)
        baseline, evidence = build_report(grid, variants.pop("one-batch"))
        for label, alternate in variants.items():
            actual, report = build_report(grid, alternate)
            if actual != baseline or report.to_record() != evidence.to_record():
                raise ValueError(f"layout changed the manifest: round {checked}, {label}, seed {trial}")
            checked += 1
        prefix = evidence.matrix[:4]
        exact = exhaustive(prefix, grid.max_step)
        track = solve(prefix, grid.max_step)
        if exact != (track.score, track.lanes):
            raise ValueError(f"decoder disagrees with exhaustive enumeration, seed {trial}")
        oracles += 1
    return {"seed": seed, "frames": frames, "rounds": rounds, "layout_comparisons": checked,
            "exhaustive_checks": oracles, "invariant": True}


def measure(operation, iterations):
    latency = []
    peaks = []
    output = None
    for _ in range(iterations):
        tracemalloc.start()
        start = perf_counter_ns()
        try:
            output = operation()
            latency.append(perf_counter_ns() - start)
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
    return output, latency, peaks


def bench(frames, repeats, seed):
    integer(frames, "frames", 1, 4096)
    integer(repeats, "repeats", 2, 30)
    grid, rows = training_course(frames, seed)
    transport = chunks(rows, 17)
    output, latency, peaks = measure(lambda: build_report(grid, transport)[0], repeats)
    samples = sorted(latency)
    elapsed = sum(latency) / 1e9
    p95 = samples[ceil(len(samples) * 0.95) - 1] / 1e6
    return {"frames_per_run": frames, "rows_per_run": len(rows), "repeats": repeats,
            "wall_measured_seconds": elapsed, "frames_per_second": frames * repeats / elapsed,
            "rows_per_second": len(rows) * repeats / elapsed, "p95_ms": p95,
            "min_ms": samples[0] / 1e6, "max_ms": samples[-1] / 1e6,
            "latency_samples_ms": [sample / 1e6 for sample in latency],
            "peak_tracemalloc_bytes": max(peaks), "manifest": output["digest"],
            "scope": "validate chunks, combine evidence, decode, build and verify pages"}
