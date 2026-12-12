"""Store grids, immutable camera revisions, compiled material and console progress."""
import json

from tiletrace.capture import Grid, Reading
from tiletrace.station import Desk
from tiletrace.wire import Absent, Conflict, canonical


class Recording:
    def __init__(self, db, run):
        self.db = db
        self.run = run

    def configure(self, grid):
        prior = self.db.execute("SELECT grid FROM recording WHERE run=?", (self.run,)).fetchone()
        document = canonical(grid.json())
        if prior:
            if prior[0] != document:
                raise Conflict("recording is already registered with another grid")
            return False
        self.db.execute("INSERT INTO recording VALUES (?, ?, ?)",
                        (self.run, document, canonical(Desk().to_record())))
        return True

    def load(self):
        record = self.db.execute("SELECT grid,desk FROM recording WHERE run=?", (self.run,)).fetchone()
        if record is None:
            raise Absent(f"recording {self.run} is not configured")
        grid, desk = (json.loads(item) for item in record)
        return Grid.from_json(grid), Desk(desk)

    def save_desk(self, desk):
        self.db.execute("UPDATE recording SET desk=? WHERE run=?", (canonical(desk.to_record()), self.run))

    def get_scores(self, entries):
        result = {}
        for frame, source, revision in (entry.key for entry in entries):
            row = self.db.execute(
                "SELECT scores FROM camera_reading WHERE run=? AND frame=? AND source=? AND revision=?",
                (self.run, frame, source, revision)).fetchone()
            if row is not None:
                result[frame, source, revision] = tuple(json.loads(row[0]))
        return result

    def insert_readings(self, entries):
        self.db.executemany("INSERT INTO camera_reading VALUES (?, ?, ?, ?, ?)",
                            ((self.run, entry.frame, entry.source, entry.revision, canonical(entry.scores))
                             for entry in entries))

    def current_readings(self):
        rows = self.db.execute("""
            SELECT c.source,c.frame,c.revision,c.scores
            FROM camera_reading c
            JOIN (SELECT frame,source,MAX(revision) AS revision FROM camera_reading
                  WHERE run=? GROUP BY frame,source) v
            USING (frame,source,revision)
            WHERE c.run=? ORDER BY c.frame,c.source
            """, (self.run, self.run))
        return [Reading(source, frame, revision, tuple(json.loads(scores)))
                for source, frame, revision, scores in rows]

    def reading_counts(self):
        rows = self.db.execute("SELECT source,COUNT(*),COUNT(DISTINCT frame) FROM camera_reading "
                               "WHERE run=? GROUP BY source ORDER BY source", (self.run,))
        return {source: {"revisions": total, "frames": distinct_frames}
                for source, total, distinct_frames in rows}

    def append_artifact(self, kind, document):
        cursor = self.db.execute("INSERT OR IGNORE INTO artifact(run,kind,digest,document) VALUES (?,?,?,?)",
                                 (self.run, kind, document["digest"], canonical(document)))
        return cursor.rowcount == 1

    def find_artifact(self, kind, key):
        row = self.db.execute("SELECT document FROM artifact WHERE run=? AND kind=? AND digest=?",
                              (self.run, kind, key)).fetchone()
        if row is None:
            raise Absent(f"{kind} digest not found in this recording")
        return json.loads(row[0])

    def latest(self, kind):
        row = self.db.execute("SELECT digest FROM artifact WHERE run=? AND kind=? ORDER BY ordinal DESC LIMIT 1",
                              (self.run, kind)).fetchone()
        return None if row is None else row[0]

    def log(self, action, detail):
        self.db.execute("INSERT INTO audit_event(run,action,detail) VALUES (?,?,?)",
                        (self.run, action, canonical(detail)))

    def events(self, after, limit):
        rows = self.db.execute("SELECT seq,action,detail FROM audit_event WHERE run=? AND seq>? "
                               "ORDER BY seq LIMIT ?", (self.run, after, limit))
        return [{"sequence": seq, "action": action, "detail": json.loads(detail)}
                for seq, action, detail in rows]

    def scan_readings(self, selector):
        criteria = ["run=?", "frame>=?", "frame<?"]
        args = [self.run, selector.start, selector.stop]
        if selector.source is not None:
            criteria.append("source=?")
            args.append(selector.source)
        if selector.after is not None:
            criteria.append("(frame, source, revision) > (?, ?, ?)")
            args.extend(selector.after)
        args.append(selector.limit + 1)
        sql = ("SELECT source,frame,revision,scores FROM camera_reading WHERE "
               + " AND ".join(criteria) + " ORDER BY frame,source,revision LIMIT ?")
        return [Reading(source, frame, revision, tuple(json.loads(scores)))
                for source, frame, revision, scores in self.db.execute(sql, args)]

    def inventory(self):
        result = {}
        rows = self.db.execute("SELECT kind,COUNT(*) FROM artifact WHERE run=? GROUP BY kind", (self.run,))
        for kind, count in rows:
            result[kind] = {"count": count, "latest": self.latest(kind)}
        return result

    def event_bounds(self):
        first, last, events = self.db.execute("SELECT MIN(seq),MAX(seq),COUNT(*) FROM audit_event WHERE run=?",
                                              (self.run,)).fetchone()
        return {"first": first, "last": last, "events": events}
