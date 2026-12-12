from copy import deepcopy
from unittest import TestCase

from tiletrace.edition.pages import paginate
from tiletrace.station.tickets import audit_against_manifest, verify_receipt
from tiletrace.station.work import Desk
from tiletrace.wire import Absent, Conflict


class TestStation(TestCase):
    def setUp(self):
        self.manifest = {"run": "training", "digest": "1" * 64,
                         "pages": [p.to_record() for p in paginate([0, 0, 0, 0], 2)]}
        self.desk = Desk()
        self.desk.issue(self.manifest)

    def take(self, key="claim-1", worker="lee"):
        return self.desk.take(key, worker, self.manifest)

    def confirm(self, lease, key="ack-1", worker="lee", labels=None):
        return self.desk.confirm(key, lease["lease"], worker, lease["labels"] if labels is None else labels)

    def test_outstanding_claim_idempotent_under_restart(self):
        first = self.take()
        self.desk = Desk(deepcopy(self.desk.to_record()))
        self.assertEqual(self.take(), first)
        with self.assertRaisesRegex(Conflict, "already out"):
            self.take(key="other")

    def test_wrong_worker_or_label_does_not_advance(self):
        first = self.take()
        with self.assertRaisesRegex(Conflict, "different worker"):
            self.confirm(first, worker="other")
        bad = deepcopy(first["labels"])
        bad[0]["lane"] = 2
        with self.assertRaisesRegex(Conflict, "labels differ"):
            self.confirm(first, labels=bad)
        self.assertEqual(self.desk.active["page"], 0)
        self.assertFalse(self.desk.receipts)
        self.assertEqual(self.desk.active["lease"], first)

    def test_exact_confirmation_replay_keeps_receipt_count_and_position(self):
        lease = self.take()
        receipt = self.confirm(lease)
        self.desk = Desk(deepcopy(self.desk.to_record()))
        later = self.take("claim-2")
        self.assertEqual(self.confirm(lease), receipt)
        self.assertEqual(self.desk.active["lease"], later)
        self.assertEqual(self.desk.describe()["receipt_count"], 1)
        self.assertTrue(verify_receipt(receipt))
        self.assertIsNone(audit_against_manifest(receipt, self.manifest))

    def test_same_tiles_from_old_session_do_not_authorize_current_page(self):
        first = self.take()
        self.confirm(first)
        second = self.take("claim-2")
        self.confirm(second, "ack-2")
        changed = {**self.manifest, "digest": "2" * 64}
        self.desk.issue(changed)
        fresh = self.desk.take("claim-new", "lee", changed)
        self.assertEqual(first["labels"], fresh["labels"])
        with self.assertRaisesRegex(Conflict, "not current"):
            self.confirm(first, "late-ack")
        self.assertEqual(self.desk.active["lease"], fresh)
        self.assertEqual(len(self.desk.receipts), 2)

    def test_confirm_key_cannot_be_rebound(self):
        first = self.take()
        self.confirm(first)
        next_lease = self.take("claim-2")
        with self.assertRaisesRegex(Conflict, "id reused"):
            self.confirm(next_lease)
        self.assertEqual(len(self.desk.receipts), 1)

    def test_issue_new_manifest_rejected_during_open_edition(self):
        first = self.take()
        self.confirm(first)
        second = self.take("claim-2")
        with self.assertRaisesRegex(Conflict, "finish the current"):
            self.desk.issue({**self.manifest, "digest": "2" * 64})
        self.assertEqual(self.desk.active["lease"], second)

    def test_audit_detects_missing_editions_and_damaged_receipts(self):
        first = self.take()
        self.confirm(first)

        def missing(key):
            raise Absent(key)

        self.assertEqual(self.desk.receipt_diagnostics(missing)[0]["reason"], "no-manifest")
        self.desk.receipts[0]["stop"] += 1
        problems = self.desk.receipt_diagnostics(lambda _: self.manifest)
        self.assertEqual(problems[0]["reason"], "checksum")
