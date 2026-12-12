"""SQLite schema and transaction boundaries for the label workbench."""
from contextlib import closing, contextmanager
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS recording (
    run TEXT PRIMARY KEY,
    grid TEXT NOT NULL,
    desk TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS camera_reading (
    run TEXT NOT NULL REFERENCES recording(run),
    frame INTEGER NOT NULL CHECK(frame >= 0),
    source TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0),
    scores TEXT NOT NULL,
    PRIMARY KEY(run, frame, source, revision)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS artifact (
    ordinal INTEGER PRIMARY KEY,
    run TEXT NOT NULL REFERENCES recording(run),
    kind TEXT NOT NULL CHECK(kind IN ('evidence', 'manifest')),
    digest TEXT NOT NULL,
    document TEXT NOT NULL,
    UNIQUE(run, kind, digest)
);
CREATE INDEX IF NOT EXISTS artifact_latest ON artifact(run, kind, ordinal);
CREATE TABLE IF NOT EXISTS audit_event (
    seq INTEGER PRIMARY KEY,
    run TEXT NOT NULL REFERENCES recording(run),
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_recording ON audit_event(run, seq);
"""


class Database:
    def __init__(self, path):
        self.location = str(path)
        if self.location == ':memory:':
            raise ValueError("provide a SQLite file for durable annotation state")
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            version, = db.execute("PRAGMA user_version").fetchone()
            if version not in (0, 1):
                raise ValueError(f"unsupported annotation database schema {version}")
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version = 1")

    def connect(self):
        db = sqlite3.connect(self.location, timeout=5)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, write=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def health(db):
    error, = db.execute("PRAGMA quick_check").fetchone()
    foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
    mode, = db.execute("PRAGMA journal_mode").fetchone()
    return {"healthy": error == "ok" and not foreign_keys,
            "sqlite": error, "foreign_key_errors": len(foreign_keys), "journal_mode": mode}
