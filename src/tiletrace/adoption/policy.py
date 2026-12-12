"""Retain-the-confirmed-prefix adoption policy.

A legal recording revision replaces the source evidence. The annotation
console keeps every confirmed receipt: the adopted full track is the highest
scoring track *conditional on* the confirmed lane prefix, and dispatch resumes
on the first page after that prefix. There is no caller-selected strategy —
retaining the prefix is the only policy this service offers.
"""
from tiletrace.edition.manifest import compile_edition
from tiletrace.tracking.decode import Unreachable, solve_with_prefix
from tiletrace.wire import Conflict, digest


class HoldReason:
    SOURCE_COVERAGE = "source-coverage"
    NO_CONTINUOUS_TRACK = "no-continuous-track"
    PREFIX_UNOBSERVED = "prefix-unobserved"
    PREFIX_JOIN_ILLEGAL = "prefix-joins-illegal"


def request_fingerprint(run, adoption, base_manifest):
    return digest({"run": run, "adoption": adoption, "base_manifest": base_manifest})


def adoption_token(record):
    return digest({key: value for key, value in record.items() if key != "token"})


def confirmed_prefix(desk, manifest):
    """Lanes of frames [0, confirmed_frames) taken from the honored receipts.

    Receipts from earlier retained-prefix editions still cover the leading
    frames, so every receipt whose page lies inside the confirmed frame range
    contributes, regardless of which generation issued it.
    """
    if desk.active is None or desk.active["manifest"] != manifest["digest"]:
        raise Conflict("base_manifest is not the current console edition")
    stop = desk.active["confirmed_frames"]
    lanes = {}
    for receipt in desk.receipts:
        if receipt["stop"] <= stop:
            for label in receipt["labels"]:
                lanes[label["frame"]] = label["lane"]
    missing = [frame for frame in range(stop) if frame not in lanes]
    if missing:
        raise Conflict("confirmed prefix is not covered by stored receipts")
    return tuple(lanes[frame] for frame in range(stop))


def _held(adoption, base_manifest, evidence_digest, prefix, receipts, reason, frame):
    record = {
        "adoption": adoption, "status": "held", "base_manifest": base_manifest,
        "evidence": evidence_digest, "manifest": None, "score": None, "lanes": None,
        "confirmed": {"start": 0, "stop": len(prefix)}, "receipts": receipts,
        "next_page": None, "reason": reason, "frame": frame,
    }
    return {**record, "token": adoption_token(record)}, None


def build_adoption(grid, evidence, prefix, adoption, base_manifest, receipts):
    """Decide the adopted edition, or a hold, without touching console state."""
    evidence_record = evidence.to_record()
    evidence_digest = evidence_record["digest"]
    if not evidence.ready:
        return _held(adoption, base_manifest, evidence_digest, prefix, receipts,
                     HoldReason.SOURCE_COVERAGE, None)
    try:
        track = solve_with_prefix(evidence.matrix, grid.max_step, tuple(prefix))
    except Unreachable as error:
        if not prefix:
            reason = HoldReason.NO_CONTINUOUS_TRACK
        elif error.frame < len(prefix):
            reason = HoldReason.PREFIX_UNOBSERVED
        else:
            reason = HoldReason.PREFIX_JOIN_ILLEGAL
        return _held(adoption, base_manifest, evidence_digest, prefix, receipts,
                     reason, error.frame)
    manifest = compile_edition(grid, evidence, track)
    next_page = next((page["page"] for page in manifest["pages"]
                      if page["start"] == len(prefix)), None)
    record = {
        "adoption": adoption, "status": "adopted", "base_manifest": base_manifest,
        "evidence": evidence_digest, "manifest": manifest["digest"],
        "score": track.score, "lanes": list(track.lanes),
        "confirmed": {"start": 0, "stop": len(prefix)}, "receipts": receipts,
        "next_page": next_page, "reason": None, "frame": None,
    }
    return {**record, "token": adoption_token(record)}, manifest
