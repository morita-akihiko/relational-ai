"""Local single-operator SQLite foundation for MVP4.

All reads and writes are scoped by relationship ID. IDs are not credentials.
Only explicit confirmation operations persist candidates. No UI, model,
retrieval or public deployment authorization is provided by this module.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
from typing import Iterator

from .relational_history import (
    SCHEMA_VERSION, EventType, MemoryCategory, MemoryProposal, MemoryRecord,
    MemoryScope, MemoryStatus, RelationalEvent, Relationship, require_id, utc_now,
)

_SCHEMA = """
CREATE TABLE relationships (
    relationship_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    constitution_version TEXT NOT NULL,
    schema_version INTEGER NOT NULL
);
CREATE TABLE relational_events (
    relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id),
    event_id TEXT NOT NULL,
    source_session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    description TEXT,
    related_event_id TEXT,
    authority TEXT,
    PRIMARY KEY (relationship_id, event_id),
    FOREIGN KEY (relationship_id, related_event_id)
        REFERENCES relational_events(relationship_id, event_id)
);
CREATE TABLE memory_records (
    relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id),
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version >= 1),
    source_session_id TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    content TEXT NOT NULL,
    category TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('relationship', 'project')),
    scope_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('active', 'superseded', 'revoked', 'disputed')),
    expires_at TEXT,
    created_at TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    supersedes_version INTEGER,
    source TEXT NOT NULL CHECK (source = 'user_confirmed'),
    constitution_version TEXT NOT NULL,
    CHECK ((scope = 'project' AND scope_id IS NOT NULL) OR
           (scope = 'relationship' AND scope_id IS NULL)),
    CHECK ((version = 1 AND supersedes_version IS NULL) OR
           (version > 1 AND supersedes_version = version - 1)),
    PRIMARY KEY (relationship_id, memory_id, version),
    FOREIGN KEY (relationship_id, source_event_id)
        REFERENCES relational_events(relationship_id, event_id),
    FOREIGN KEY (relationship_id, memory_id, supersedes_version)
        REFERENCES memory_records(relationship_id, memory_id, version)
);
CREATE UNIQUE INDEX one_active_revision
    ON memory_records(relationship_id, memory_id) WHERE status = 'active';
CREATE TABLE memory_uses (
    relationship_id TEXT NOT NULL,
    use_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    response_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    disposition TEXT NOT NULL CHECK (disposition IN ('selected', 'applied', 'excluded')),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (relationship_id, use_id),
    FOREIGN KEY (relationship_id, memory_id, memory_version)
        REFERENCES memory_records(relationship_id, memory_id, version)
);
"""


class StaleRevisionError(ValueError):
    """A stale operation cannot create, replace or reactivate memory."""


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


class MemoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) == ":memory:":
            raise ValueError("Use a temporary file for persistent-store tests.")
        with self._transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                # Execute each statement inside this transaction; executescript
                # would implicitly commit an existing transaction.
                for statement in _SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION:
                raise ValueError("Unsupported database schema version; no migration attempted.")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def create_relationship(self, relationship: Relationship) -> Relationship:
        with self._transaction() as db:
            db.execute(
                "INSERT INTO relationships VALUES (?, ?, ?, ?)",
                (relationship.relationship_id, _time(relationship.created_at),
                 relationship.constitution_version, relationship.schema_version),
            )
        return relationship

    def get_relationship(self, relationship_id: str) -> Relationship | None:
        require_id(relationship_id)
        with self._transaction() as db:
            row = db.execute("SELECT * FROM relationships WHERE relationship_id = ?",
                             (relationship_id,)).fetchone()
        return None if row is None else Relationship(
            row["relationship_id"], _parse(row["created_at"]),
            row["constitution_version"], row["schema_version"],
        )

    @staticmethod
    def _record(row: sqlite3.Row) -> MemoryRecord:
        proposal = MemoryProposal(
            relationship_id=row["relationship_id"], source_session_id=row["source_session_id"],
            content=row["content"], category=MemoryCategory(row["category"]),
            scope=MemoryScope(row["scope"]), scope_id=row["scope_id"],
            expires_at=_parse(row["expires_at"]), memory_id=row["memory_id"],
        )
        return MemoryRecord(
            proposal=proposal, source_event_id=row["source_event_id"],
            confirmed_at=_parse(row["confirmed_at"]), created_at=_parse(row["created_at"]),
            status=MemoryStatus(row["status"]), version=row["version"],
            supersedes_version=row["supersedes_version"], source=row["source"],
            constitution_version=row["constitution_version"],
        )

    @staticmethod
    def _insert_event(db: sqlite3.Connection, event: RelationalEvent) -> None:
        db.execute("INSERT INTO relational_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            event.relationship_id, event.event_id, event.source_session_id,
            event.event_type.value, event.actor, _time(event.created_at),
            event.description, event.related_event_id, event.authority,
        ))

    @classmethod
    def _insert_record(cls, db: sqlite3.Connection, record: MemoryRecord) -> None:
        p = record.proposal
        db.execute("INSERT INTO memory_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            p.relationship_id, p.memory_id, record.version, p.source_session_id, record.source_event_id,
            p.content, p.category.value, p.scope.value, p.scope_id, record.status.value,
            _time(p.expires_at), _time(record.created_at), _time(record.confirmed_at),
            record.supersedes_version, record.source, record.constitution_version,
        ))

    def confirm(self, relationship_id: str, proposal: MemoryProposal, *, confirmed: bool) -> MemoryRecord:
        """Persist exact user-confirmed content and its event atomically.

        The caller must present the proposal to the user before passing True.
        A repeat of the exact active initial revision is idempotent; a stale
        confirmation must never resurrect a superseded memory.
        """
        require_id(relationship_id)
        if confirmed is not True or proposal.relationship_id != relationship_id:
            raise ValueError("Explicit confirmation within the selected relationship is required.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM memory_records WHERE relationship_id=? AND memory_id=? ORDER BY version DESC LIMIT 1",
                (relationship_id, proposal.memory_id),
            ).fetchone()
            if row is not None:
                old = self._record(row)
                if (old.version == 1 and old.status is MemoryStatus.ACTIVE and old.proposal == proposal
                        and (proposal.expires_at is None or proposal.expires_at > utc_now())):
                    return old
                raise StaleRevisionError("Memory already exists or has changed.")
            now = utc_now()
            event = RelationalEvent(relationship_id, proposal.source_session_id,
                                    EventType.MEMORY_CONFIRMED, "user", created_at=now)
            record = MemoryRecord(proposal, event.event_id, now, now)
            self._insert_event(db, event)
            self._insert_record(db, record)
        return record

    def correct(self, relationship_id: str, proposal: MemoryProposal, *,
                expected_version: int, confirmed: bool) -> MemoryRecord:
        """Atomically supersede an active revision with a newly confirmed one."""
        require_id(relationship_id)
        if confirmed is not True or proposal.relationship_id != relationship_id:
            raise ValueError("Explicit confirmation within the selected relationship is required.")
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("Invalid expected revision.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM memory_records WHERE relationship_id=? AND memory_id=? AND status='active'",
                (relationship_id, proposal.memory_id),
            ).fetchone()
            if row is None or row["version"] != expected_version:
                raise StaleRevisionError("The active revision changed or is unavailable.")
            old = self._record(row)
            now = utc_now()
            event = RelationalEvent(relationship_id, proposal.source_session_id,
                                    EventType.MEMORY_CORRECTED, "user", created_at=now,
                                    related_event_id=old.source_event_id)
            record = MemoryRecord(proposal, event.event_id, now, now,
                                  version=expected_version + 1, supersedes_version=expected_version)
            db.execute("UPDATE memory_records SET status='superseded' WHERE relationship_id=? AND memory_id=? AND version=?",
                       (relationship_id, proposal.memory_id, expected_version))
            self._insert_event(db, event)
            self._insert_record(db, record)
        return record

    def list_memory(self, relationship_id: str) -> list[MemoryRecord]:
        """Management/history view only; not an authorized retrieval result."""
        require_id(relationship_id)
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM memory_records WHERE relationship_id=? ORDER BY memory_id, version",
                (relationship_id,),
            ).fetchall()
        return [self._record(row) for row in rows]

    def list_events(self, relationship_id: str) -> list[RelationalEvent]:
        require_id(relationship_id)
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM relational_events WHERE relationship_id=? ORDER BY created_at, event_id",
                              (relationship_id,)).fetchall()
        return [RelationalEvent(
            relationship_id=row["relationship_id"], source_session_id=row["source_session_id"],
            event_type=EventType(row["event_type"]), actor=row["actor"], event_id=row["event_id"],
            created_at=_parse(row["created_at"]), description=row["description"],
            related_event_id=row["related_event_id"], authority=row["authority"],
        ) for row in rows]
