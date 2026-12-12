"""Immutable label manifests and an independently verifiable page inventory."""
from tiletrace.edition.pages import check_page, paginate
from tiletrace.tracking import describe
from tiletrace.wire import digest, fields, reference


def compile_edition(grid, evidence, track):
    detail = describe(evidence.matrix, track, grid.max_step)
    content = {"run": grid.run, "grid": grid.fingerprint,
               "evidence": evidence.to_record()["digest"],
               "score": detail["score"], "lanes": detail["lanes"],
               "lane_changes": detail["lane_changes"],
               "pages": [page.to_record() for page in paginate(track.lanes, grid.page_size)]}
    return {"digest": digest(content), **content}


def verify_edition(record):
    keys = ("digest", "run", "grid", "evidence", "score", "lanes", "lane_changes", "pages")
    fields(record, keys)
    for key in ("grid", "evidence", "digest"):
        reference(record[key], key)
    if digest({key: record[key] for key in keys if key != "digest"}) != record["digest"]:
        raise ValueError("manifest checksum disagrees with its content")
    if not record["pages"]:
        raise ValueError("manifest has no pages")
    lanes = []
    start = 0
    for index, page in enumerate(record["pages"]):
        values, start = check_page(page, index, start)
        lanes.extend(values)
    if lanes != record["lanes"]:
        raise ValueError("manifest path disagrees with its pages")
    return {"pages": len(record["pages"]), "frames": start, "digest": record["digest"]}


def summarize_edition(record):
    return {"digest": record["digest"], "evidence": record["evidence"],
            "score": record["score"], "lanes": record["lanes"],
            "page_count": len(record["pages"]), "frame_count": len(record["lanes"])}


def page_diff(left, right):
    """Distinguish equal page content from equal manifest identity."""
    if left["grid"] != right["grid"]:
        raise ValueError("manifest grid differs")
    return [{"page": old["page"], "old": old["digest"], "new": new["digest"],
             "labels_changed": old["digest"] != new["digest"]}
            for old, new in zip(left["pages"], right["pages"])]


def verify_basis(grid, record, raw):
    """Reconstruct a recorded edition's score, boundary crossings and coverage."""
    from tiletrace.edition.pages import layout
    from tiletrace.tracking import Track

    checked = verify_edition(record)
    if record["run"] != grid.run or record["grid"] != grid.fingerprint:
        raise ValueError("manifest belongs to another configured grid")
    if raw["digest"] != record["evidence"]:
        raise ValueError("manifest references another evidence record")
    if digest({key: value for key, value in raw.items() if key != "digest"}) != raw["digest"]:
        raise ValueError("evidence checksum disagrees with its content")
    if raw["grid"] != record["grid"] or raw["run"] != record["run"]:
        raise ValueError("evidence belongs to another configured grid")
    if [frame["frame"] for frame in raw["frames"]] != list(range(grid.frames)):
        raise ValueError("evidence omits an absolute frame")
    if raw["coverage"]["blocked"] or not all(frame["eligible"] for frame in raw["frames"]):
        raise ValueError("evidence is incomplete")
    matrix = [row["scores"] for row in raw["frames"]]
    info = describe(matrix, Track(record["score"], tuple(record["lanes"])), grid.max_step)
    if info["lane_changes"] != record["lane_changes"]:
        raise ValueError("movement report differs from manifest")
    return {**checked, **layout(record, grid.page_size, grid.frames),
            "evidence": raw["digest"], "score": info["score"], "lane_changes": info["lane_changes"]}


def unchanged_pages(left, right):
    rows = page_diff(left, right)
    return {"changed_pages": [row["page"] for row in rows if row["labels_changed"]],
            "same_label_pages": [row["page"] for row in rows if not row["labels_changed"]]}


def verify_sources(grid, raw):
    """Rebuild archived evidence from its immutable, sorted camera readings."""
    from tiletrace.capture import Reading
    from tiletrace.evidence import Evidence

    basis = [Reading.from_json(row, grid) for row in raw["source_basis"]]
    rebuilt = Evidence.collect(grid, basis).to_record()
    if raw != rebuilt:
        raise ValueError("archived scores or provenance disagree with camera readings")
    return {"source_observations": len(basis), "ready_frames": rebuilt["coverage"]["ready_frames"]}


def edition_comments(record, basis_check):
    """Summarize immutable edition coverage before giving labels to an operator."""
    from tiletrace.tracking import lane_intervals

    intervals = lane_intervals(record["lanes"])
    counts = {}
    for segment in intervals:
        lane = str(segment["lane"])
        counts[lane] = counts.get(lane, 0) + segment["stop"] - segment["start"]
    return {**basis_check, "lane_frames": counts, "intervals": intervals,
            "longest_interval": max(segment["stop"] - segment["start"] for segment in intervals)}
