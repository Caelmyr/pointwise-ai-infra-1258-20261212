"""Sequential page dispatch and receipts with restart-safe repeat requests."""
from tiletrace.edition import page_at
from tiletrace.station.tickets import acknowledge, compare_return, confirm_payload, make_lease
from tiletrace.wire import Absent, Conflict, digest, name


class Desk:
    def __init__(self, document=None):
        state = {} if document is None else document
        self.active = state.get("active")
        self.claims = state.get("claims", {})
        self.confirmations = state.get("confirmations", {})
        self.receipts = state.get("receipts", [])

    def to_record(self):
        return {"active": self.active, "claims": self.claims,
                "confirmations": self.confirmations, "receipts": self.receipts}

    def current(self, manifest):
        if self.active is None:
            raise Absent("no manifest issued to the annotation console")
        if self.active["manifest"] != manifest["digest"]:
            raise Conflict("manifest differs from the console edition")
        return self.active

    def issue(self, manifest):
        if self.active and self.active["manifest"] == manifest["digest"]:
            return self.describe()
        if self.active and not self.active["finished"]:
            raise Conflict("finish the current annotation issue before changing editions")
        generation = self.active["generation"] + 1 if self.active else 1
        self.active = {"generation": generation, "manifest": manifest["digest"],
                       "page": 0, "confirmed_frames": 0, "lease": None,
                       "pages": len(manifest["pages"]), "finished": False}
        return self.describe()

    def take(self, key, worker, manifest):
        name(key, "request")
        name(worker, "worker")
        state = self.current(manifest)
        prior = self.claims.get(key)
        if prior is not None:
            if prior["worker"] != worker:
                raise Conflict("claim id used by a different worker")
            if state["lease"] is None or prior["lease"] != state["lease"]["lease"]:
                raise Conflict("claim id no longer has an outstanding lease")
            return prior
        if state["finished"]:
            raise Conflict("annotation issue is already complete")
        if state["lease"] is not None:
            raise Conflict("a page is already out for annotation")
        page = page_at(manifest, state["page"])
        lease = make_lease(manifest["run"], state["generation"], manifest["digest"], page, worker, key)
        self.claims[key] = lease
        state["lease"] = lease
        return lease

    def confirm(self, key, token, worker, labels):
        payload = confirm_payload(key, token, worker, labels)
        fingerprint = digest(payload)
        prior = self.confirmations.get(key)
        if prior is not None:
            if fingerprint != prior["payload"]:
                raise Conflict("confirmation id reused with different contents")
            return prior["receipt"]
        if self.active is None:
            raise Absent("no manifest issued to the annotation console")
        state = self.active
        lease = state["lease"]
        compare_return(lease, payload, state)
        receipt = acknowledge(lease, payload)
        self.confirmations[key] = {"payload": fingerprint, "receipt": receipt}
        self.receipts.append(receipt)
        state["page"] += 1
        state["confirmed_frames"] = lease["stop"]
        state["finished"] = state["page"] == state["pages"]
        state["lease"] = None
        return receipt

    def describe(self):
        if self.active is None:
            return {"active": None, "receipt_count": len(self.receipts)}
        return {"active": {**self.active}, "receipt_count": len(self.receipts)}

    def receipt_diagnostics(self, manifest_lookup):
        from tiletrace.station.tickets import audit_against_manifest

        errors = []
        editions = {}
        next_page = {}
        seen = set()
        for receipt in self.receipts:
            token = receipt["receipt"]
            if token in seen:
                errors.append({"receipt": token, "reason": "duplicate"})
            seen.add(token)
            generation = receipt["session"]
            expected = next_page.get(generation, 0)
            if receipt["page"] != expected:
                errors.append({"receipt": token, "reason": "page-order"})
            next_page[generation] = expected + 1
            manifest_key = receipt["manifest"]
            if manifest_key not in editions:
                try:
                    editions[manifest_key] = manifest_lookup(manifest_key)
                except Absent:
                    editions[manifest_key] = None
            manifest = editions[manifest_key]
            reason = "no-manifest" if manifest is None else audit_against_manifest(receipt, manifest)
            if reason:
                errors.append({"receipt": token, "reason": reason})
            confirmation = self.confirmations.get(receipt["request"])
            if confirmation is None or confirmation["receipt"] != receipt:
                errors.append({"receipt": token, "reason": "confirmation-reference"})
        if self.active:
            state = self.active
            if state["page"] != next_page.get(state["generation"], 0):
                errors.append({"reason": "active-page"})
            lease = state["lease"]
            if lease and (lease["page"] != state["page"] or lease["session"] != state["generation"]
                          or lease["manifest"] != state["manifest"] or state["finished"]):
                errors.append({"reason": "active-lease"})
        return errors

    def worker_summary(self):
        workers = {}
        for receipt in self.receipts:
            item = workers.setdefault(receipt["worker"], {"pages": 0, "frames": 0})
            item["pages"] += 1
            item["frames"] += receipt["stop"] - receipt["start"]
        return workers
