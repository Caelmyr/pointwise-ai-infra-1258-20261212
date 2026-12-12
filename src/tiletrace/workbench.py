"""Application commands shared by the CLI and label-station HTTP server."""
from tiletrace.archive.database import Database, health
from tiletrace.archive.recording import Recording
from tiletrace.capture.intake import ingest_summary, inspection_page, normalize, observed_by_source, plan_insert
from tiletrace.capture.model import Grid, Slice
from tiletrace.edition.manifest import (compile_edition, edition_comments, page_diff, summarize_edition,
                                       unchanged_pages, verify_basis, verify_sources)
from tiletrace.edition.pages import export_slice
from tiletrace.evidence.report import Evidence, explain_lane, inventory, source_changes
from tiletrace.tracking.decode import Unreachable, max_marginals, solve
from tiletrace.tracking.paths import alternative_report, compare_tracks
from tiletrace.wire import Absent, Conflict, canonical, fields, integer, name, reference


def read_evidence(recording, grid):
    return Evidence.collect(grid, recording.current_readings())


def configure(recording, body):
    fields(body, ("run", "grid"))
    grid = Grid.from_json(body["grid"])
    if recording.run != grid.run:
        raise ValueError("request run differs from the grid run")
    created = recording.configure(grid)
    if created:
        recording.log("configure", {"grid": grid.fingerprint})
    return {"created": created, "grid": grid.json(), "fingerprint": grid.fingerprint}


def upload(recording, grid, body):
    fields(body, ("run", "chunks"))
    batch = normalize(body["chunks"], grid)
    added, duplicates = plan_insert(batch, recording.get_scores(batch.entries))
    recording.insert_readings(added)
    summary = ingest_summary(batch, added, duplicates)
    summary["coverage_delta"] = observed_by_source(added, grid)
    if added:
        recording.log("ingest", summary)
    return summary


def build(recording, grid):
    evidence = read_evidence(recording, grid)
    raw = evidence.to_record()
    if not evidence.ready:
        return {"status": "held", "evidence": raw, "reason": "source-coverage"}
    try:
        track = solve(evidence.matrix, grid.max_step)
    except Unreachable as error:
        return {"status": "held", "evidence": raw, "reason": "no-continuous-track", "frame": error.frame}
    manifest = compile_edition(grid, evidence, track)
    recording.append_artifact("evidence", raw)
    if recording.append_artifact("manifest", manifest):
        recording.log("build", summarize_edition(manifest))
    return {"status": "built", "evidence": raw, "manifest": manifest}


def compare(recording, left, right):
    old = recording.find_artifact("manifest", reference(left, "left"))
    new = recording.find_artifact("manifest", reference(right, "right"))
    prior = recording.find_artifact("evidence", old["evidence"])
    later = recording.find_artifact("evidence", new["evidence"])
    return {"left": left, "right": right, "source_changes": source_changes(prior, later),
            "lane_changes": compare_tracks(old["lanes"], new["lanes"]),
            "pages": page_diff(old, new), "score_change": new["score"] - old["score"],
            **unchanged_pages(old, new)}


def console(recording, grid, desk, action, body):
    before = canonical(desk.to_record())
    if action == "issue":
        fields(body, ("run", "manifest"))
        manifest = recording.find_artifact("manifest", reference(body["manifest"], "manifest"))
        basis = recording.find_artifact("evidence", manifest["evidence"])
        verify_basis(grid, manifest, basis)
        if manifest["evidence"] != read_evidence(recording, grid).to_record()["digest"]:
            raise Conflict("manifest is not based on current camera evidence")
        result = desk.issue(manifest)
    elif action == "take":
        fields(body, ("run", "request", "worker"))
        if desk.active is None:
            raise Absent("no manifest issued to the annotation console")
        manifest = recording.find_artifact("manifest", desk.active["manifest"])
        result = desk.take(body["request"], body["worker"], manifest)
    elif action == "adopt":
        fields(body, ("run", "adoption", "base_manifest"))
        reference(body["base_manifest"], "base_manifest")
        evidence = read_evidence(recording, grid)
        decision, manifest = desk.adopt(
            body["adoption"], body["base_manifest"], grid, evidence,
            lambda key: recording.find_artifact("manifest", key))
        if decision["status"] == "adopted" and manifest is not None:
            recording.append_artifact("evidence", evidence.to_record())
            recording.append_artifact("manifest", manifest)
        result = decision
        if before != canonical(desk.to_record()):
            recording.save_desk(desk)
            recording.log(action, decision)
        return result
    else:
        fields(body, ("run", "request", "lease", "worker", "labels"))
        result = desk.confirm(body["request"], body["lease"], body["worker"], body["labels"])
    if before != canonical(desk.to_record()):
        recording.save_desk(desk)
        recording.log(action, result)
    return result


class Workbench:
    WRITES = {"configure", "ingest", "build", "issue", "take", "confirm", "adopt"}
    READS = {"status", "inspect", "evidence", "manifest", "comparison", "receipts", "history", "checks",
             "source-log", "coverage", "lane-evidence", "track-options", "export", "manifest-check"}

    def __init__(self, database):
        self.db = Database(database)

    def commands(self):
        return sorted(self.WRITES | self.READS)

    def execute(self, action, body):
        if action not in self.commands():
            raise Absent("unknown operation")
        if not isinstance(body, dict) or "run" not in body:
            raise ValueError("request requires a recording run")
        run = name(body["run"], "run")
        with self.db.transaction(action in self.WRITES) as db:
            recording = Recording(db, run)
            if action == "configure":
                return configure(recording, body)
            grid, desk = recording.load()
            if action == "ingest":
                return upload(recording, grid, body)
            if action in {"issue", "take", "confirm", "adopt"}:
                return console(recording, grid, desk, action, body)
            if action in {"evidence", "manifest"}:
                fields(body, ("run", "digest"))
                return recording.find_artifact(action, reference(body["digest"], action))
            if action == "source-log":
                selector = Slice.from_json(body, grid)
                return inspection_page(selector, recording.scan_readings(selector))
            if action == "lane-evidence":
                fields(body, ("run", "frame", "lane"))
                return explain_lane(read_evidence(recording, grid), body["frame"], body["lane"])
            if action in {"export", "manifest-check"}:
                keys = ("run", "manifest", "start", "stop") if action == "export" else ("run", "manifest")
                fields(body, keys)
                manifest = recording.find_artifact("manifest", reference(body["manifest"], "manifest"))
                if action == "export":
                    return export_slice(manifest, body["start"], body["stop"])
                basis = recording.find_artifact("evidence", manifest["evidence"])
                report = verify_basis(grid, manifest, basis)
                report.update(verify_sources(grid, basis))
                return edition_comments(manifest, report)
            if action == "history":
                fields(body, ("run",), ("after", "limit"))
                after = integer(body.get("after", 0), "after", 0, 2**63 - 1)
                limit = integer(body.get("limit", 50), "limit", 1, 200)
                return {"events": recording.events(after, limit)}
            if action == "comparison":
                fields(body, ("run", "left", "right"))
                return compare(recording, body["left"], body["right"])
            fields(body, ("run",))
            if action == "build":
                return build(recording, grid)
            if action == "inspect":
                return read_evidence(recording, grid).to_record()
            if action == "coverage":
                return inventory(read_evidence(recording, grid))
            if action == "track-options":
                evidence = read_evidence(recording, grid)
                if not evidence.ready:
                    return {"status": "held", "coverage": evidence.coverage}
                try:
                    track = solve(evidence.matrix, grid.max_step)
                    forced = max_marginals(evidence.matrix, grid.max_step)
                except Unreachable as error:
                    return {"status": "held", "reason": "no-continuous-track", "frame": error.frame}
                return {"status": "ready", "track": track.json(), "options": alternative_report(track, forced)}
            if action == "receipts":
                return {"receipts": desk.receipts, "workers": desk.worker_summary()}
            if action == "checks":
                data = health(db)
                problems = desk.receipt_diagnostics(lambda key: recording.find_artifact("manifest", key))
                return {**data, "healthy": data["healthy"] and not problems, "receipt_problems": problems}
            return {"grid": grid.json(), "observations": recording.reading_counts(),
                    "latest_manifest": recording.latest("manifest"), "artifacts": recording.inventory(),
                    "audit": recording.event_bounds(),
                    **desk.describe()}
