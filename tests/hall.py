"""Small fixtures shared by component tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tiletrace.capture.model import Grid, Reading
from tiletrace.replay.courses import camera, course_readings
from tiletrace.workbench import Workbench


def grid(**changes):
    body = {"run": "training", "frames": 4, "lanes": 3, "max_step": 1,
            "page_size": 2, "sources": {"front": 1, "overhead": 1}, **changes}
    return Grid.from_json(body)


def reading(cfg, source, frame, values, revision=1):
    return Reading.from_json(camera(source, frame, revision, values), cfg)


class Case(TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="tiletrace-test-")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite"
        self.work = Workbench(self.path)
        self.grid = grid()
        self.run_id = self.grid.run

    def call(self, action, **body):
        return self.work.execute(action, {"run": self.run_id, **body})

    def register(self):
        return self.call("configure", grid=self.grid.json())

    def ready(self):
        self.register()
        self.call("ingest", chunks=[list(course_readings())])
        return self.call("build")["manifest"]

    def confirm(self, lease, key):
        return self.call("confirm", request=key, lease=lease["lease"], worker=lease["worker"],
                         labels=lease["labels"])
