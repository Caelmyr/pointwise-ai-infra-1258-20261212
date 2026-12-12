from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from tests.hall import Case
from tiletrace.archive.database import Database, health
from tiletrace.archive.recording import Recording
from tiletrace.capture.model import Slice
from tiletrace.replay.courses import course_readings
from tiletrace.wire import Absent, Conflict
from tiletrace.workbench import Workbench


class TestArchive(Case, TestCase):
    def test_transaction_rollback_leaves_no_partial_run(self):
        database = Database(self.path)
        with self.assertRaisesRegex(ValueError, "rollback"), database.transaction(write=True) as db:
            run = Recording(db, self.run_id)
            run.configure(self.grid)
            run.log("configure", {})
            raise ValueError("rollback")
        with database.transaction() as db:
            run = Recording(db, self.run_id)
            with self.assertRaises(Absent):
                run.load()
            self.assertEqual(run.events(0, 10), [])
            self.assertEqual(health(db)["journal_mode"], "wal")

    def test_exact_replay_does_not_append_redundant_history(self):
        first = self.ready()
        saved = self.call("history")
        repeated = self.call("ingest", chunks=[list(course_readings())])
        self.assertEqual(repeated["observations_added"], 0)
        self.assertEqual(repeated["duplicate_rows"], 8)
        self.assertEqual(self.call("build")["manifest"], first)
        self.assertEqual(self.call("history"), saved)

    def test_reject_batch_conflict_before_any_insert(self):
        self.ready()
        originals = list(course_readings())
        fresh = {**originals[0], "revision": 2}
        conflicting = {**originals[-1], "scores": [1, 1, 1]}
        prior = self.call("status")
        with self.assertRaises(Conflict):
            self.call("ingest", chunks=[[fresh], [conflicting]])
        self.assertEqual(self.call("status"), prior)

    def test_restart_reads_manifest_evidence_lease_and_receipt(self):
        record = self.ready()
        self.call("issue", manifest=record["digest"])
        lease = self.call("take", request="head", worker="w")
        self.work = Workbench(self.path)
        self.assertEqual(self.call("take", request="head", worker="w"), lease)
        confirmed = self.confirm(lease, "one")
        self.work = Workbench(self.path)
        self.assertEqual(self.confirm(lease, "one"), confirmed)
        self.assertEqual(self.call("manifest", digest=record["digest"]), record)
        self.assertEqual(self.call("evidence", digest=record["evidence"])["coverage"]["ready_frames"], 4)
        self.assertTrue(self.call("checks")["healthy"])

    def test_two_clients_cannot_lease_the_same_page(self):
        record = self.ready()
        self.call("issue", manifest=record["digest"])

        def claim(index):
            try:
                return self.call("take", request=f"req-{index}", worker=f"w-{index}")["lease"]
            except Conflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, range(2)))
        success = [key for key in results if key is not None]
        self.assertEqual(len(success), 1)
        self.assertEqual(self.call("status")["active"]["lease"]["lease"], success[0])

    def test_consistent_scan_order_with_multiple_revisions_per_frame(self):
        self.ready()
        self.call("ingest", chunks=[list(course_readings(revised=True))])
        db = Database(self.path)
        with db.transaction() as conn:
            store = Recording(conn, self.run_id)
            selector = Slice.from_json({"run": self.run_id, "after": [0, "front", 1], "limit": 1}, self.grid)
            rows = store.scan_readings(selector)
            self.assertEqual([row.key for row in rows], [(0, "front", 2), (0, "overhead", 1)])
            active = store.current_readings()
            self.assertEqual(len(active), 8)
            self.assertEqual([row.revision for row in active if row.source == "front"], [2] * 4)

    def test_ledger_isolation_by_recording_and_history_cursor(self):
        artifact = self.ready()
        self.run_id = "different"
        self.call("configure", grid={**self.grid.json(), "run": self.run_id})
        with self.assertRaises(Absent):
            self.call("manifest", digest=artifact["digest"])
        events = self.call("history", limit=1)["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(self.call("history", after=events[0]["sequence"])["events"], [])
