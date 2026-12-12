"""Identifiers and payload checks at the annotation console boundary."""
from tiletrace.edition import normalized_labels
from tiletrace.wire import Conflict, digest, name, reference


def make_lease(run, session, manifest, page, worker, key):
    content = {"run": run, "session": session, "manifest": manifest,
               "worker": worker, "request": key, "page": page["page"],
               "page_digest": page["digest"], "labels": page["labels"],
               "start": page["start"], "stop": page["stop"]}
    return {"lease": digest(content), **content}


def confirm_payload(key, token, worker, labels):
    return {"request": name(key, "request"), "lease": reference(token, "lease"),
            "worker": name(worker, "worker"), "labels": normalized_labels(labels)}


def compare_return(lease, request, session):
    if lease is None or request["lease"] != lease["lease"]:
        raise Conflict("lease is not current at this station")
    if lease["session"] != session["generation"] or lease["manifest"] != session["manifest"]:
        raise Conflict("lease belongs to another edition")
    if request["worker"] != lease["worker"]:
        raise Conflict("lease assigned to a different worker")
    if request["labels"] != lease["labels"]:
        raise Conflict("returned labels differ from the leased page")


def acknowledge(lease, request):
    content = {key: lease[key] for key in ("run", "session", "manifest", "lease", "worker",
                                           "page", "page_digest", "labels", "start", "stop")}
    content["request"] = request["request"]
    return {"receipt": digest(content), **content}


def verify_receipt(receipt):
    claimed = receipt["receipt"]
    content = {key: value for key, value in receipt.items() if key != "receipt"}
    return digest(content) == claimed


def audit_against_manifest(receipt, manifest):
    from tiletrace.edition import page_at

    if not verify_receipt(receipt):
        return "checksum"
    if receipt["run"] != manifest["run"] or receipt["manifest"] != manifest["digest"]:
        return "manifest"
    page = page_at(manifest, receipt["page"])
    if receipt["page_digest"] != page["digest"]:
        return "page-digest"
    for key in ("labels", "start", "stop"):
        if receipt[key] != page[key]:
            return key
    return None
