import json
from pathlib import Path

from tests.hall import Case
from tiletrace.api import route
from tiletrace.wire import Conflict

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"


def load(name):
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def flatten(chunks):
    return [row for chunk in chunks for row in chunk]


class TestHallWestAdoption(Case):
    def setUp(self):
        super().setUp()
        self.grid_doc = load("hall-grid.json")["grid"]
        self.run_id = "hall-west"
        self.grid = type(self.grid).from_json({**self.grid_doc, "run": self.run_id})
        self.captures = load("hall-captures.json")
        self.revision = load("hall-revision.json")

    def prepare(self):
        self.call("configure", grid=self.grid_doc)
        # Split and reorder the transport on purpose: evidence must be order-independent.
        rows = flatten(self.captures["chunks"])
        self.call("ingest", chunks=[rows[5:], rows[:2], rows[2:5]])
        manifest = self.call("build")["manifest"]
        self.assertEqual(manifest["lanes"], [0, 0, 0, 0])
        self.call("issue", manifest=manifest["digest"])
        page0 = self.call("take", request="take-page-0", worker="qa-west")
        self.assertEqual([label["lane"] for label in page0["labels"]], [0, 0])
        receipt0 = self.confirm(page0, "ack-page-0")
        page1 = self.call("take", request="take-page-1", worker="qa-west")
        self.assertEqual([label["lane"] for label in page1["labels"]], [0, 0])
        return manifest, receipt0, page1

    def test_full_revision_adoption_chain_on_sample_recording(self):
        manifest, receipt0, page1 = self.prepare()
        self.call("ingest", chunks=self.revision["chunks"])

        # A digest that names no stored edition is 404 and changes nothing.
        status_before = self.call("status")
        receipts_before = self.call("receipts")
        code, body = self._post("adopt", adoption="adopt-west", base_manifest="b" * 64)
        self.assertEqual(code, 404)
        self.assertEqual(self.call("status"), status_before)
        self.assertEqual(self.call("receipts"), receipts_before)

        # A stored but no-longer-current base_manifest is a 409 conflict later on.
        decision = self.call("adopt", adoption="adopt-west", base_manifest=manifest["digest"])
        self._assert_west_adoption(decision, manifest, receipt0)

        # Replay with the same adoption identity returns the same record and adds nothing.
        self.assertEqual(
            self.call("adopt", adoption="adopt-west", base_manifest=manifest["digest"]),
            decision)
        self.assertEqual(self.call("status")["audit"]["events"], status_before["audit"]["events"] + 1)

        # The original base is stored but stale now, so reusing it is a 409 conflict.
        code, _ = self._post("adopt", adoption="adopt-stale", base_manifest=manifest["digest"])
        self.assertEqual(code, 409)

        # The late, unconfirmed reservation cannot confirm the adopted page.
        with self.assertRaisesRegex(Conflict, "not current"):
            self.call("confirm", request="late-ack", worker="qa-west",
                      lease=page1["lease"], labels=page1["labels"])

        # Already-succeeded confirmations replay with the original receipt and no new receipt.
        replay = self.call("confirm", request="ack-page-0", worker="qa-west",
                           lease=receipt0["lease"], labels=receipt0["labels"])
        self.assertEqual(replay, receipt0)
        self.assertEqual(len(self.call("receipts")["receipts"]), 1)

        # Dispatch continues from the first post-prefix page of the adopted edition.
        lease = self.call("take", request="take-adopted-1", worker="qa-east")
        self.assertEqual(lease["page"], 1)
        self.assertEqual(lease["start"], 2)
        self.assertEqual([label["lane"] for label in lease["labels"]], [1, 2])
        receipt1 = self.confirm(lease, "ack-adopted-1")
        status = self.call("status")
        self.assertTrue(status["active"]["finished"])
        self.assertEqual(status["active"]["confirmed_frames"], 4)
        self.assertTrue(self.call("checks")["healthy"])
        self.assertEqual(self.call("checks")["receipt_problems"], [])

        # Restart: adoption, receipts and confirmations read back and replay safely.
        self.work = type(self.work)(self.path)
        replayed = self.call("adopt", adoption="adopt-west", base_manifest=manifest["digest"])
        self.assertEqual(replayed, decision)
        self.assertEqual(
            self.call("confirm", request="ack-page-0", worker="qa-west",
                      lease=receipt0["lease"], labels=receipt0["labels"]),
            receipt0)
        self.assertEqual(
            self.call("confirm", request="ack-adopted-1", worker="qa-east",
                      lease=receipt1["lease"], labels=receipt1["labels"]),
            receipt1)
        self.assertEqual(len(self.call("receipts")["receipts"]), 2)
        self.assertTrue(self.call("checks")["healthy"])

    def test_same_value_new_revision_invalidates_late_lease_but_keeps_labels(self):
        manifest, _, page1 = self.prepare()
        self.call("ingest", chunks=self.revision["chunks"])
        first = self.call("adopt", adoption="adopt-west", base_manifest=manifest["digest"])
        # Reopen the adopted edition so its post-prefix page is again an open reservation.
        self.call("issue", manifest=first["manifest"])
        leased = self.call("take", request="take-adopted", worker="qa-east")
        self.assertEqual([label["lane"] for label in leased["labels"]], [1, 2])

        # A further revision changes only source revisions; weighted values stay equal.
        same_value = [{**row, "revision": row["revision"] + 2}
                      for row in flatten(self.revision["chunks"])]
        self.call("ingest", chunks=[same_value])
        second = self.call("adopt", adoption="adopt-west-2",
                           base_manifest=first["manifest"])
        self.assertEqual(second["status"], "adopted")
        self.assertEqual(second["lanes"], [0, 0, 1, 2])
        self.assertEqual(second["score"], first["score"])
        self.assertNotEqual(second["evidence"], first["evidence"])
        self.assertNotEqual(second["manifest"], first["manifest"])

        # The reservation captured before the second adoption carries identical labels,
        # yet it must not authorize the current page.
        self.assertEqual(leased["labels"], self._current_page_labels(second["manifest"]))
        with self.assertRaisesRegex(Conflict, "not current"):
            self.call("confirm", request="late-same-labels", worker="qa-east",
                      lease=leased["lease"], labels=leased["labels"])
        fresh = self.call("take", request="take-after-second", worker="qa-east")
        self.assertEqual(fresh["labels"], leased["labels"])
        self.assertNotEqual(fresh["lease"], leased["lease"])
        self.confirm(fresh, "ack-after-second")
        self.assertTrue(self.call("status")["active"]["finished"])
        self.assertTrue(self.call("checks")["healthy"])

    def test_http_adopt_mapping_and_route_catalog(self):
        manifest, _, _ = self.prepare()
        self.call("ingest", chunks=self.revision["chunks"])
        code, routes = route(self.work, "GET", "/routes", {})
        self.assertEqual(code, 200)
        self.assertIn("/v1/adopt", routes["post"])
        code, body = self._post("adopt", adoption="http-adopt",
                                base_manifest=manifest["digest"])
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "adopted")
        replay_code, replay = self._post("adopt", adoption="http-adopt",
                                         base_manifest=manifest["digest"])
        self.assertEqual(replay_code, 200)
        self.assertEqual(replay, body)
        # Malformed adoption input is a 400, not a state change.
        code, body = self._post("adopt", base_manifest=manifest["digest"])
        self.assertEqual(code, 400)

    def test_ingestion_layout_and_order_never_change_adoption_identity(self):
        layouts = {
            "singletons": lambda rows: [[row] for row in rows],
            "reversed": lambda rows: [list(reversed(rows))],
            "shuffled": lambda rows: self._shuffled(rows),
        }
        outcomes = {}
        for name, layout in layouts.items():
            self.setUp()
            self.call("configure", grid=self.grid_doc)
            for batch in layout(flatten(self.captures["chunks"])):
                self.call("ingest", chunks=[batch])
            manifest = self.call("build")["manifest"]
            self.call("issue", manifest=manifest["digest"])
            lease = self.call("take", request=f"take-{name}", worker="w")
            self.confirm(lease, f"ack-{name}")
            self.call("take", request=f"open-{name}", worker="w")
            for batch in layout(flatten(self.revision["chunks"])):
                self.call("ingest", chunks=[batch])
            decision = self.call("adopt", adoption=f"adopt-{name}",
                                 base_manifest=manifest["digest"])
            outcomes[name] = (decision["evidence"], decision["manifest"],
                              decision["score"], tuple(decision["lanes"]))
        self.assertEqual(len(set(outcomes.values())), 1)
        self.assertEqual(next(iter(outcomes.values()))[3], (0, 0, 1, 2))

    @staticmethod
    def _shuffled(rows):
        from random import Random

        mixed = [*rows]
        Random(11).shuffle(mixed)
        return [mixed[i:i + 2] for i in range(0, len(mixed), 2)]

    def _assert_west_adoption(self, decision, manifest, receipt0):
        self.assertEqual(decision["status"], "adopted")
        self.assertEqual(decision["adoption"], "adopt-west")
        self.assertEqual(decision["base_manifest"], manifest["digest"])
        # The unconditional optimum [2,2,2,2] is not spliceable onto prefix [0,0].
        self.assertEqual(decision["lanes"], [0, 0, 1, 2])
        self.assertEqual(decision["score"], 15)
        self.assertEqual(decision["confirmed"], {"start": 0, "stop": 2})
        self.assertEqual(decision["receipts"], [receipt0["receipt"]])
        self.assertEqual(decision["next_page"], 1)
        self.assertIsNone(decision["reason"])
        self.assertRegex(decision["token"], r"^[0-9a-f]{64}$")
        adopted_manifest = self.call("manifest", digest=decision["manifest"])
        self.assertEqual(adopted_manifest["lanes"], decision["lanes"])
        self.assertEqual(adopted_manifest["score"], decision["score"])
        evidence = self.call("evidence", digest=decision["evidence"])
        self.assertEqual(evidence["coverage"]["ready_frames"], 4)
        # The adopted manifest re-verifies against the archived revised evidence.
        check = self.call("manifest-check", manifest=decision["manifest"])
        self.assertEqual(check["digest"], decision["manifest"])

    def _current_page_labels(self, manifest_digest):
        record = self.call("manifest", digest=manifest_digest)
        return record["pages"][1]["labels"]

    def _post(self, action, **body):
        return route(self.work, "POST", "/v1/" + action, {"run": self.run_id, **body})
