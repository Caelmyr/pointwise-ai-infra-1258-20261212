from contextlib import redirect_stdout
from io import StringIO
import json
from unittest import TestCase

from tests.hall import Case
from tiletrace.__main__ import main
from tiletrace.api import route
from tiletrace.replay.courses import camera, course_readings
from tiletrace.workbench import Workbench


class TestInterfaces(Case, TestCase):
    def lookup(self, action, **data):
        return route(self.work, "POST", "/v1/" + action, {"run": self.run_id, **data})

    def test_cli_and_post_have_same_persisted_grid(self):
        args = ["--db", str(self.path), "op", "configure",
                json.dumps({"run": self.run_id, "grid": self.grid.json()})]
        with redirect_stdout(StringIO()) as text:
            self.assertEqual(main(args), 0)
        self.assertTrue(json.loads(text.getvalue())["created"])
        status, response = self.lookup("status")
        self.assertEqual(status, 200)
        self.assertEqual(response["grid"], self.grid.json())
        self.assertIsNone(response["active"])

    def test_held_report_is_structured_and_no_manifest_is_stored(self):
        self.register()
        status, build = self.lookup("build")
        self.assertEqual(status, 200)
        self.assertEqual(build["status"], "held")
        self.assertEqual(build["reason"], "source-coverage")
        self.assertEqual(len(build["evidence"]["coverage"]["blocked"]), 4)
        self.assertEqual(self.call("status")["artifacts"], {})

    def test_covered_but_disconnected_frames_hold_at_bad_edge(self):
        self.register()
        rows = [camera(source, frame, 1, (0, None, None) if frame < 2 else (None, None, 0))
                for source in ("front", "overhead") for frame in range(4)]
        self.call("ingest", chunks=[rows])
        self.assertEqual(self.call("track-options"), {"status": "held", "reason": "no-continuous-track", "frame": 2})
        self.assertEqual(self.call("build")["reason"], "no-continuous-track")
        self.assertEqual(self.call("coverage")["coverage"]["ready_frames"], 4)

    def test_current_manifest_check_and_history_comparison(self):
        old = self.ready()
        self.call("ingest", chunks=[list(course_readings(revised=True))])
        current = self.call("build")["manifest"]
        report = self.call("manifest-check", manifest=current["digest"])
        self.assertEqual(report["source_observations"], 8)
        self.assertEqual(report["lane_frames"], {"2": 4})
        diff = self.call("comparison", left=old["digest"], right=current["digest"])
        self.assertEqual(diff["changed_pages"], [0, 1])
        self.assertEqual(diff["score_change"], 2)
        self.assertEqual(self.lookup("issue", manifest=old["digest"])[0], 409)
        self.assertEqual(self.lookup("issue", manifest=current["digest"])[0], 200)

    def test_http_error_classes_and_catalog(self):
        code, routes = route(self.work, "GET", "/routes", {})
        self.assertEqual(code, 200)
        self.assertIn("/v1/confirm", routes["post"])
        self.assertEqual(self.lookup("status")[0], 404)
        self.assertEqual(route(self.work, "POST", "/v1/build", [])[0], 400)
        self.assertEqual(route(self.work, "GET", "/v1/status", {})[0], 404)

    def test_last_page_export_matches_actual_labels_after_reopening(self):
        record = self.ready()
        self.call("issue", manifest=record["digest"])
        first = self.call("take", request="one", worker="issuer")
        self.confirm(first, "seen-one")
        self.work = Workbench(self.path)
        second = self.call("take", request="two", worker="issuer")
        section = self.call("export", manifest=record["digest"], start=2, stop=4)
        self.assertEqual(second["labels"], section["pages"][0]["labels"])
        self.confirm(second, "seen-two")
        self.assertEqual(self.call("receipts")["workers"]["issuer"], {"pages": 2, "frames": 4})
        self.assertTrue(self.call("checks")["healthy"])

    def test_late_source_withdrawal_preserves_original_artifact(self):
        original = self.ready()
        self.call("ingest", chunks=[[camera("front", 1, 2, [None, None, None]),
                                     camera("overhead", 1, 2, [None, None, None])]])
        report = self.call("build")
        self.assertEqual(report["status"], "held")
        self.assertEqual(report["evidence"]["coverage"]["blocked"], [{"frame": 1, "reason": "no-observed-lane"}])
        self.assertEqual(self.call("manifest", digest=original["digest"]), original)
        self.assertEqual(self.lookup("issue", manifest=original["digest"])[0], 409)

    def test_history_and_scan_pages_remain_separate(self):
        self.ready()
        scan = self.call("source-log", source="front", limit=2)
        self.assertEqual([entry["frame"] for entry in scan["rows"]], [0, 1])
        last = self.call("source-log", source="front", limit=2, after=scan["next"])
        self.assertEqual([entry["frame"] for entry in last["rows"]], [2, 3])
        self.assertIsNone(last["next"])
        logs = self.call("history", limit=1)["events"]
        self.assertEqual(logs[0]["action"], "configure")
        self.assertEqual(self.call("history", after=logs[0]["sequence"], limit=1)["events"][0]["action"], "ingest")

    def test_same_manifest_issue_retry_preserves_open_lease(self):
        manifest = self.ready()
        self.call("issue", manifest=manifest["digest"])
        lease = self.call("take", request="page-0", worker="w")
        open_session = self.call("status")["active"]
        again = self.call("issue", manifest=manifest["digest"])
        self.assertEqual(again["active"], open_session)
        self.assertEqual(again["active"]["lease"], lease)
        self.assertEqual(self.call("status")["audit"]["events"], 5)
