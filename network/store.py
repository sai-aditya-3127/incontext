"""SQLite storage for one world. Every record is a JSON document with a kind and an id."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any

from pydantic import BaseModel
from pydantic_core import from_json, to_json

from network.models import (
    Agent, Event, Job, Message, Objection, PeerReview, Receipt, ScoreChange, Task, Work,
)

# Kinds that come back as a model. Any other kind comes back as a plain dict.
MODELS: dict[str, type[BaseModel]] = {
    "agent": Agent, "candidate": Agent, "job": Job, "work": Work, "objection": Objection, "message": Message,
    "task": Task, "receipt": Receipt, "peer_review": PeerReview, "change": ScoreChange,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL, at REAL NOT NULL, data TEXT NOT NULL,
    UNIQUE (kind, id)
);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_keys (hash TEXT PRIMARY KEY, agent_id TEXT NOT NULL);
"""


class Store:
    """Safe to share between threads: one connection behind one re-entrant lock."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.lock = RLock()
        self._depth = 0
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Everything inside is saved together, or not at all if it raises. May be nested."""
        with self.lock:
            if self._depth == 0:
                self._db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self._db.execute("COMMIT")

    # --- Documents ---

    def put(self, kind: str, id: str, value: BaseModel | dict[str, Any], at: float = 0.0) -> None:
        """Insert or replace. `at` is the creation time and is kept when replacing."""
        data = _dump(value)
        with self.transaction():
            self._db.execute(
                "INSERT INTO docs (kind, id, at, data) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (kind, id) DO UPDATE SET data = excluded.data",
                (kind, id, at, data),
            )

    def get(self, kind: str, id: str) -> Any:
        """One document, or None."""
        with self.lock:
            row = self._db.execute("SELECT data FROM docs WHERE kind = ? AND id = ?", (kind, id)).fetchone()
        return _load(kind, row[0]) if row else None

    def find(self, kind: str, /, before: float | None = None, **fields: Any) -> list[Any]:
        """Documents whose top-level fields equal these values, oldest first."""
        query, values = "SELECT data FROM docs WHERE kind = ?", [kind]
        if before is not None:
            query += " AND at < ?"
            values.append(before)
        for name, value in fields.items():  # names come from our own code, never from a request
            query += f" AND json_extract(data, '$.{name}') IS ?"
            values.append(value)
        with self.lock:
            rows = self._db.execute(query + " ORDER BY seq", values).fetchall()
        return [_load(kind, row[0]) for row in rows]

    def delete(self, kind: str, id: str) -> None:
        with self.transaction():
            self._db.execute("DELETE FROM docs WHERE kind = ? AND id = ?", (kind, id))

    def restart_task_timers(self, at: float) -> None:
        """Count waiting time from now, so a stop or a restart is not blamed on the agents."""
        with self.transaction():
            self._db.execute("UPDATE docs SET at = ? WHERE kind = 'task'", (at,))

    # --- Events (append-only) ---

    def add_event(self, event: Event) -> None:
        with self.transaction():
            self._db.execute("INSERT INTO events (id, data) VALUES (?, ?)", (event.id, _dump(event)))

    def events(self, after: int = 0, limit: int = 1000) -> list[Event]:
        with self.lock:
            rows = self._db.execute(
                "SELECT data FROM events WHERE id > ? ORDER BY id LIMIT ?", (after, limit)
            ).fetchall()
        return [Event.model_validate_json(row[0]) for row in rows]

    # --- API keys (only hashes are stored) ---

    def add_key(self, key_hash: str, agent_id: str) -> None:
        with self.transaction():
            self._db.execute("INSERT INTO api_keys (hash, agent_id) VALUES (?, ?)", (key_hash, agent_id))

    def agent_for_key(self, key_hash: str) -> str | None:
        with self.lock:
            row = self._db.execute("SELECT agent_id FROM api_keys WHERE hash = ?", (key_hash,)).fetchone()
        return row[0] if row else None

    def take_keys(self, agent_id: str) -> list[str]:
        """Remove this agent's key hashes and return them, so they can be given to another record."""
        with self.transaction():
            rows = self._db.execute("SELECT hash FROM api_keys WHERE agent_id = ?", (agent_id,)).fetchall()
            self._db.execute("DELETE FROM api_keys WHERE agent_id = ?", (agent_id,))
        return [row[0] for row in rows]

    # --- Snapshots ---

    def save(self, path: str | Path) -> None:
        """Copy everything, key hashes included, to a snapshot file."""
        with self.lock:
            target = sqlite3.connect(path)
            try:
                self._db.backup(target)
            finally:
                target.close()

    def load(self, path: str | Path) -> None:
        """Replace everything here with the contents of a snapshot file."""
        if not Path(path).is_file():
            raise FileNotFoundError(path)
        with self.lock:
            source = sqlite3.connect(path)
            try:
                source.backup(self._db)
            finally:
                source.close()

    def close(self) -> None:
        with self.lock:
            self._db.close()


def _dump(value: Any) -> str:
    return to_json(value, inf_nan_mode="null").decode()


def _load(kind: str, data: str) -> Any:
    model = MODELS.get(kind)
    return model.model_validate_json(data) if model else from_json(data)
