"""Sequential page dispatch and receipts with restart-safe repeat requests."""
from tiletrace.adoption.policy import build_adoption, confirmed_prefix, request_fingerprint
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
        self.adoptions = state.get("adoptions", {})

    def to_record(self):
        return {"active": self.active, "claims": self.claims,
                "confirmations": self.confirmations, "receipts": self.receipts,
                "adoptions": self.adoptions}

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

    def adopt(self, adoption_id, base_manifest, grid, evidence, manifest_lookup):
        """Move the console onto a revised edition while retaining receipts.

        Unconfirmed claims are reservations: every outstanding lease is
        invalidated when an adoption is accepted, so an old lease can never
        confirm a page of the adopted edition. The same adoption identity is
        safely replayable across processes; a reused identity with different
        contents conflicts.
        """
        name(adoption_id, "adoption")
        identity = request_fingerprint(grid.run, adoption_id, base_manifest)
        prior = self.adoptions.get(adoption_id)
        if prior is not None:
            if prior["request"] != identity:
                raise Conflict("adoption id reused with different contents")
            return prior["record"], None
        # A digest that does not name a stored edition is a missing resource;
        # a stored edition that is no longer current is a state conflict.
        base = manifest_lookup(base_manifest)
        if self.active is None:
            raise Conflict("no manifest issued to the annotation console")
        if self.active["manifest"] != base_manifest:
            raise Conflict("base_manifest is not the current console edition")
        prefix = confirmed_prefix(self, base)
        receipts = [receipt["receipt"] for receipt in self.receipts
                    if receipt["stop"] <= len(prefix)]
        decision, manifest = build_adoption(grid, evidence, prefix, adoption_id,
                                            base_manifest, receipts)
        stored = {"request": identity, "record": decision}
        self.adoptions[adoption_id] = stored
        if decision["status"] != "adopted":
            return decision, None
        base_page = next((page["page"] for page in manifest["pages"]
                          if page["start"] == len(prefix)), len(manifest["pages"]))
        generation = self.active["generation"] + 1
        self.active = {"generation": generation, "manifest": manifest["digest"],
                       "page": base_page, "confirmed_frames": len(prefix),
                       "lease": None, "pages": len(manifest["pages"]),
                       "finished": base_page == len(manifest["pages"]),
                       "base_page": base_page, "adoption": adoption_id}
        # Reservations do not survive an edition change: their leases no longer
        # match the active lease, and claim retries cannot recreate them.
        self.claims = {key: claim for key, claim in self.claims.items()
                       if claim["session"] == generation}
        return decision, manifest

    def describe(self):
        if self.active is None:
            return {"active": None, "receipt_count": len(self.receipts),
                    "adoption_count": len(self.adoptions), "latest_adoption": None}
        return {"active": {**self.active}, "receipt_count": len(self.receipts),
                "adoption_count": len(self.adoptions),
                "latest_adoption": next(reversed(self.adoptions), None)}

    def receipt_diagnostics(self, manifest_lookup):
        from tiletrace.station.tickets import audit_against_manifest

        errors = []
        editions = {}
        next_page = {}
        first_page = {}
        seen = set()
        if self.active:
            first_page[self.active["generation"]] = self.active.get("base_page", 0)
        for receipt in self.receipts:
            token = receipt["receipt"]
            if token in seen:
                errors.append({"receipt": token, "reason": "duplicate"})
            seen.add(token)
            generation = receipt["session"]
            expected = next_page.get(generation, first_page.get(generation, 0))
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
            base_page = state.get("base_page", 0)
            if state["page"] != next_page.get(state["generation"], base_page):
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
