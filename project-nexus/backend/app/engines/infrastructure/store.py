"""SQLite persistence: replaceable active state, permanent event history."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .models import Component, Connection
from .network import InfrastructureNetwork

DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "infrastructure.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS components (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS connections (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES components(id),
    target_id TEXT NOT NULL REFERENCES components(id),
    data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS simulation_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    sim_time INTEGER NOT NULL, run_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    sim_time INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    component_id TEXT,
    related_event_id INTEGER REFERENCES events(id),
    details TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_are_immutable
BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events are immutable'); END;
"""


class SimulationStore:
    def __init__(self, path=DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        # sqlite3's own context manager does not close the file, which keeps
        # it locked on Windows, so close explicitly.
        db = sqlite3.connect(self.path)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:  # one transaction: commit, or roll back on error
                yield db
        finally:
            db.close()

    def has_state(self) -> bool:
        with self._connect() as db:
            return db.execute("SELECT 1 FROM simulation_state").fetchone() is not None

    def run_id(self) -> int:
        """Increases on every reset, separating one run's events from another."""
        with self._connect() as db:
            row = db.execute("SELECT run_id FROM simulation_state").fetchone()
            return row[0] if row else 0

    def save(self, network: InfrastructureNetwork, sim_time: int,
             events: Iterable[dict] = (),
             consequences: Iterable[dict] = ()) -> List[int]:
        """Save state and its events atomically. Each event is a dict with
        event_type and optional component_id, related_event_id, details.
        Consequences are linked to the first event, which caused them."""
        with self._connect() as db:
            row = db.execute("SELECT run_id FROM simulation_state").fetchone()
            run_id = row[0] if row else 1
            self._write_state(db, network, sim_time, run_id)
            # An event may carry its own sim_time (it happened mid-advance).
            ids = [self._insert_event(db, run_id, **{"sim_time": sim_time, **e})
                   for e in events]
            for event in consequences:
                cause = ids[0] if ids else None
                ids.append(self._insert_event(
                    db, run_id,
                    **{"sim_time": sim_time, **event, "related_event_id": cause}))
            return ids

    def load(self) -> Tuple[InfrastructureNetwork, int]:
        derived = ("status", "availability")
        with self._connect() as db:
            state = db.execute("SELECT sim_time FROM simulation_state").fetchone()
            if state is None:
                raise LookupError("No saved simulation state")
            network = InfrastructureNetwork()
            for (data,) in db.execute("SELECT data FROM components ORDER BY id"):
                record = json.loads(data)
                for key in derived:
                    record.pop(key, None)
                network.add_component(Component.model_validate(record))
            for (data,) in db.execute("SELECT data FROM connections ORDER BY id"):
                network.add_connection(Connection.model_validate(json.loads(data)))
            return network, state[0]

    def reset(self, initial: InfrastructureNetwork,
              delete_history: bool = False) -> None:
        """Replace the active state with `initial` at time 0. History is kept
        unless deletion is explicitly requested."""
        with self._connect() as db:
            row = db.execute("SELECT run_id FROM simulation_state").fetchone()
            run_id = (row[0] if row else 0) + 1
            if delete_history:
                db.execute("DELETE FROM events")
            self._write_state(db, initial, 0, run_id)
            self._insert_event(db, run_id, 0, "RESET",
                               details={"history_deleted": delete_history})

    def events(self, component_id: Optional[str] = None) -> List[dict]:
        sql = ("SELECT id, run_id, sim_time, event_type, component_id, "
               "related_event_id, details FROM events")
        args: tuple = ()
        if component_id is not None:
            sql += " WHERE component_id = ?"
            args = (component_id,)
        keys = ("id", "run_id", "sim_time", "event_type", "component_id",
                "related_event_id", "details")
        with self._connect() as db:
            rows = db.execute(sql + " ORDER BY id", args).fetchall()
        return [dict(zip(keys, row[:-1] + (json.loads(row[-1]),))) for row in rows]

    @staticmethod
    def _write_state(db, network, sim_time, run_id) -> None:
        db.execute("DELETE FROM connections")
        db.execute("DELETE FROM components")
        db.executemany("INSERT INTO components VALUES (?, ?)",
                       [(c.id, c.model_dump_json()) for c in network.components()])
        db.executemany("INSERT INTO connections VALUES (?, ?, ?, ?)",
                       [(c.id, c.source_id, c.target_id, c.model_dump_json())
                        for c in network.connections()])
        db.execute("INSERT OR REPLACE INTO simulation_state VALUES (1, ?, ?)",
                   (sim_time, run_id))

    @staticmethod
    def _insert_event(db, run_id, sim_time, event_type, component_id=None,
                      related_event_id=None, details=None) -> int:
        return db.execute(
            "INSERT INTO events (run_id, sim_time, event_type, component_id, "
            "related_event_id, details) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, sim_time, event_type, component_id, related_event_id,
             json.dumps(details or {}, sort_keys=True))).lastrowid
