import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .state import GameState, Id

_SCHEMA = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY, context TEXT NOT NULL, started_at TEXT NOT NULL
);
CREATE TABLE events (
    seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id),
    type TEXT NOT NULL, ref TEXT NOT NULL, occurred_at TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE(type, ref)
);
CREATE INDEX events_run ON events(run_id, seq);
PRAGMA user_version = 1;
"""


class Recorder:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in _SCHEMA.strip().rstrip(";").split(";"):
                    db.execute(statement)
            elif version != 1:
                raise ValueError("unsupported run database version")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @staticmethod
    def _append(db, run_id, kind, ref, payload):
        existing = db.execute(
            "SELECT run_id, payload FROM events WHERE type = ? AND ref = ?", (kind, ref)
        ).fetchone()
        data = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if existing is not None:
            if existing["run_id"] != run_id or existing["payload"] != data:
                raise ValueError("event ID already used for different data")
            return
        db.execute(
            "INSERT INTO events(run_id, type, ref, occurred_at, payload) VALUES (?, ?, ?, ?, ?)",
            (run_id, kind, ref, datetime.now(UTC).isoformat(), data),
        )

    def save_snapshot(self, state: GameState) -> None:
        run_context = state.game_context.model_dump_json()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO runs VALUES (?, ?, ?)",
                (state.run_id, run_context, state.captured_at.isoformat()),
            )
            context = db.execute(
                "SELECT context FROM runs WHERE run_id = ?", (state.run_id,)
            ).fetchone()[0]
            if context != run_context:
                raise ValueError("snapshot context differs from run context")
            self._append(
                db, state.run_id, "snapshot", state.snapshot_id, state.model_dump(mode="json")
            )

    def load_snapshot(self, snapshot_id: Id) -> GameState:
        return GameState.model_validate(self.read_event("snapshot", snapshot_id)["payload"])

    def read_event(self, kind: str, ref: Id):
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM events WHERE type = ? AND ref = ?", (kind, ref)
            ).fetchone()
        if row is None:
            raise KeyError(f"{kind} not found")
        return self._event(row)

    def begin_decision(self, state: GameState, decision_id: Id, payload: dict):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT run_id, payload FROM events WHERE type = 'decision_started' AND ref = ?",
                (decision_id,),
            ).fetchone()
            if existing is not None:
                if existing["run_id"] != state.run_id or json.loads(existing["payload"]) != payload:
                    raise ValueError("decision ID already used for different inputs")
                return False
            self._append(db, state.run_id, "decision_started", decision_id, payload)
            return True

    def append(self, run_id: Id, kind: str, ref: Id, data: dict) -> None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._append(db, run_id, kind, ref, data)

    def list_runs(self, limit: int = 50, offset: int = 0):
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM runs ORDER BY started_at DESC, run_id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [self._run(row) for row in rows]

    def history(self, run_id: Id, after: int = 0, limit: int = 500):
        with closing(self._connect()) as db:
            run = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError("run not found")
            rows = db.execute(
                "SELECT * FROM events WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                (run_id, after, limit),
            ).fetchall()
        return {
            "export_schema_version": 1,
            "run": self._run(run),
            "events": [self._event(row) for row in rows],
        }

    def export(self, run_id: Id):
        # A single read transaction pins the export to one consistent database view.
        with closing(self._connect()) as db, db:
            db.execute("BEGIN")
            run = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError("run not found")
            rows = db.execute("SELECT * FROM events WHERE run_id = ? ORDER BY seq", (run_id,))
            return {
                "export_schema_version": 1,
                "run": self._run(run),
                "events": [self._event(row) for row in rows],
            }

    @staticmethod
    def _run(row):
        return {
            "run_id": row["run_id"],
            "context": json.loads(row["context"]),
            "started_at": row["started_at"],
        }

    @staticmethod
    def _event(row):
        return {
            "seq": row["seq"],
            "type": row["type"],
            "ref": row["ref"],
            "occurred_at": row["occurred_at"],
            "payload": json.loads(row["payload"]),
        }
