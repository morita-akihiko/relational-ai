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
    EventType, MemoryCategory, MemoryProposal, MemoryRecord,
    MemoryScope, MemoryStatus, MemoryUseRecord, RelationalEvent, Relationship, require_id, utc_now,
)

STORAGE_SCHEMA_VERSION = 2
REDACTED_CONTENT = '[Superseded content removed at user request]'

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


_TOMBSTONES = """
CREATE TABLE memory_tombstones (
    relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id),
    memory_id TEXT NOT NULL,
    PRIMARY KEY (relationship_id, memory_id)
)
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
                db.execute(_TOMBSTONES)
                db.execute(f"PRAGMA user_version = {STORAGE_SCHEMA_VERSION}")
            elif version == 1:
                # Add only content-free deletion markers; original data stays intact.
                db.execute(_TOMBSTONES)
                db.execute(f"PRAGMA user_version = {STORAGE_SCHEMA_VERSION}")
            elif version != STORAGE_SCHEMA_VERSION:
                raise ValueError("Unsupported database schema version; no migration attempted.")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA secure_delete = ON")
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

    def _encode_content(self, content: str, relationship_id: str, memory_id: str,
                        version: int) -> str | bytes:
        return content

    def _decode_content(self, row: sqlite3.Row | dict) -> str:
        return row["content"]

    def _record(self, row: sqlite3.Row) -> MemoryRecord:
        proposal = MemoryProposal(
            relationship_id=row["relationship_id"], source_session_id=row["source_session_id"],
            content=self._decode_content(row), category=MemoryCategory(row["category"]),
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

    def _insert_record(self, db: sqlite3.Connection, record: MemoryRecord) -> None:
        p = record.proposal
        db.execute("INSERT INTO memory_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            p.relationship_id, p.memory_id, record.version, p.source_session_id, record.source_event_id,
            self._encode_content(p.content, p.relationship_id, p.memory_id, record.version),
            p.category.value, p.scope.value, p.scope_id, record.status.value,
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
            if db.execute("SELECT 1 FROM memory_tombstones WHERE relationship_id=? AND memory_id=?",
                          (relationship_id, proposal.memory_id)).fetchone():
                raise StaleRevisionError("A deleted memory ID cannot be reactivated.")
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
                expected_version: int, confirmed: bool, retain_history: bool = True) -> MemoryRecord:
        """Atomically supersede an active revision with a newly confirmed one."""
        require_id(relationship_id)
        if confirmed is not True or proposal.relationship_id != relationship_id:
            raise ValueError("Explicit confirmation within the selected relationship is required.")
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("Invalid expected revision.")
        if type(retain_history) is not bool:
            raise ValueError("An explicit retention choice is required.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM memory_records WHERE relationship_id=? AND memory_id=? AND status IN ('active','disputed') ORDER BY version DESC LIMIT 1",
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
            if not retain_history:
                # Keep a content-free revision chain, but erase earlier text and
                # any text-bearing use traces/descriptions of those revisions.
                previous_versions = db.execute(
                    "SELECT version FROM memory_records WHERE relationship_id=? AND memory_id=? AND version<?",
                    (relationship_id, proposal.memory_id, record.version),
                ).fetchall()
                db.executemany(
                    "UPDATE memory_records SET content=? WHERE relationship_id=? AND memory_id=? AND version=?",
                    [(self._encode_content(REDACTED_CONTENT, relationship_id, proposal.memory_id, row["version"]),
                      relationship_id, proposal.memory_id, row["version"]) for row in previous_versions],
                )
                db.execute("DELETE FROM memory_uses WHERE relationship_id=? AND memory_id=? AND memory_version<?",
                           (relationship_id, proposal.memory_id, record.version))
                db.execute("""UPDATE relational_events SET description=NULL WHERE relationship_id=? AND event_id IN (
                           SELECT source_event_id FROM memory_records WHERE relationship_id=? AND memory_id=? AND version<?)""",
                           (relationship_id, relationship_id, proposal.memory_id, record.version))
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

    @staticmethod
    def _latest(db: sqlite3.Connection, relationship_id: str, memory_id: str) -> sqlite3.Row | None:
        return db.execute(
            "SELECT * FROM memory_records WHERE relationship_id=? AND memory_id=? ORDER BY version DESC LIMIT 1",
            (relationship_id, memory_id),
        ).fetchone()

    @staticmethod
    def _validate_target(relationship_id: str, memory_id: str, expected_version: int) -> None:
        require_id(relationship_id)
        require_id(memory_id)
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("Invalid expected revision.")

    def revoke(self, relationship_id: str, memory_id: str, *, expected_version: int,
               retain_history: bool, source_session_id: str) -> bool:
        """Withdraw use, retaining the history only upon explicit choice.

        False retention delegates to erasure; an exact repeated action is safe.
        """
        self._validate_target(relationship_id, memory_id, expected_version)
        require_id(source_session_id)
        if type(retain_history) is not bool:
            raise ValueError("An explicit retention choice is required.")
        if not retain_history:
            return self.delete(relationship_id, memory_id, expected_version=expected_version)
        with self._transaction() as db:
            row = self._latest(db, relationship_id, memory_id)
            if row is None or row["version"] != expected_version:
                raise StaleRevisionError("The selected memory revision is unavailable.")
            if row["status"] == MemoryStatus.REVOKED.value:
                return False
            if row["status"] not in {MemoryStatus.ACTIVE.value, MemoryStatus.DISPUTED.value}:
                raise StaleRevisionError("Selected memory is not withdrawable.")
            record = self._record(row)
            event = RelationalEvent(relationship_id, source_session_id,
                                    EventType.MEMORY_REVOKED, "user",
                                    related_event_id=record.source_event_id)
            self._insert_event(db, event)
            db.execute("UPDATE memory_records SET status='revoked' WHERE relationship_id=? AND memory_id=? AND version=?",
                       (relationship_id, memory_id, expected_version))
            return True

    def delete(self, relationship_id: str, memory_id: str, *, expected_version: int) -> bool:
        """Erase every revision, related event and use trace in one transaction.

        A content-free tombstone (relationship and memory ID) prevents stale UI
        confirmations from silently recreating the deleted memory. No guarantee
        is made about prior exports, backups or external storage.
        """
        self._validate_target(relationship_id, memory_id, expected_version)
        with self._transaction() as db:
            row = self._latest(db, relationship_id, memory_id)
            if row is None:
                if db.execute("SELECT 1 FROM memory_tombstones WHERE relationship_id=? AND memory_id=?",
                              (relationship_id, memory_id)).fetchone():
                    return False
                raise StaleRevisionError("The selected memory revision is unavailable.")
            if row["version"] != expected_version:
                raise StaleRevisionError("The selected memory revision has changed.")
            # Collect the event family before removing the memory-to-event FKs.
            # Currently these are confirmation, correction and withdrawal events.
            event_ids = [r[0] for r in db.execute(
                """WITH RECURSIVE family(event_id) AS (
                       SELECT source_event_id FROM memory_records WHERE relationship_id=? AND memory_id=?
                       UNION
                       SELECT e.event_id FROM relational_events e JOIN family f
                           ON e.related_event_id=f.event_id WHERE e.relationship_id=?
                   ) SELECT event_id FROM family""",
                (relationship_id, memory_id, relationship_id),
            )]
            db.execute("DELETE FROM memory_uses WHERE relationship_id=? AND memory_id=?",
                       (relationship_id, memory_id))
            db.execute("DELETE FROM memory_records WHERE relationship_id=? AND memory_id=?",
                       (relationship_id, memory_id))
            # All event dependencies in the family must be deleted together.
            if event_ids:
                placeholders = ",".join("?" for _ in event_ids)
                db.execute(f"DELETE FROM relational_events WHERE relationship_id=? AND event_id IN ({placeholders})",
                           (relationship_id, *event_ids))
            db.execute("INSERT OR IGNORE INTO memory_tombstones VALUES (?, ?)", (relationship_id, memory_id))
            return True

    def export_snapshot(self, relationship_id: str, *, include_tombstones: bool = False) -> dict:
        """Return one consistent, relationship-scoped snapshot, not a saved file."""
        require_id(relationship_id)
        with self._transaction() as db:
            rel = db.execute("SELECT * FROM relationships WHERE relationship_id=?",
                             (relationship_id,)).fetchone()
            if rel is None:
                raise ValueError("Unknown relationship.")
            snapshot = {
                "format": "relational-ai-history",
                "format_version": 1,
                "exported_at": _time(utc_now()),
                "relationship": dict(rel),
                "memory_records": [dict(row) for row in db.execute(
                    "SELECT * FROM memory_records WHERE relationship_id=? ORDER BY memory_id, version",
                    (relationship_id,))],
                "relational_events": [dict(row) for row in db.execute(
                    "SELECT * FROM relational_events WHERE relationship_id=? ORDER BY created_at, event_id",
                    (relationship_id,))],
                "memory_uses": [dict(row) for row in db.execute(
                    "SELECT * FROM memory_uses WHERE relationship_id=? ORDER BY created_at, use_id",
                    (relationship_id,))],
            }

            for row in snapshot["memory_records"]:
                row["content"] = self._decode_content(row)
            if include_tombstones:
                snapshot["deleted_memory_ids"] = [row[0] for row in db.execute(
                    "SELECT memory_id FROM memory_tombstones WHERE relationship_id=? ORDER BY memory_id",
                    (relationship_id,))]
            return snapshot

    def apply_transferred_withdrawals(self, relationship_id: str,
                                      memory_ids: tuple[str, ...], *, require_empty: bool = False) -> None:
        """Keep content-free replay blocks and withdraw any local active copies."""
        require_id(relationship_id)
        for memory_id in memory_ids:
            require_id(memory_id)
        with self._transaction() as db:
            if require_empty and any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                                     for table in ("memory_records", "relational_events", "memory_uses")):
                raise ValueError("Restore requires a destination without existing history.")
            for memory_id in memory_ids:
                row = self._latest(db, relationship_id, memory_id)
                if row is not None and row["status"] in ("active", "disputed"):
                    event = RelationalEvent(
                        relationship_id, "synthetic-transfer", EventType.MEMORY_REVOKED,
                        "user", related_event_id=row["source_event_id"],
                    )
                    self._insert_event(db, event)
                    db.execute(
                        "UPDATE memory_records SET status='revoked' "
                        "WHERE relationship_id=? AND memory_id=? AND version=?",
                        (relationship_id, memory_id, row["version"]),
                    )
                db.execute("INSERT OR IGNORE INTO memory_tombstones VALUES (?, ?)",
                           (relationship_id, memory_id))

    def list_relationships(self) -> list[Relationship]:
        """Local single-operator namespace selector, not authentication."""
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM relationships ORDER BY created_at, relationship_id").fetchall()
        return [Relationship(r["relationship_id"], _parse(r["created_at"]),
                             r["constitution_version"], r["schema_version"]) for r in rows]

    def record_response_uses(self, relationship_id: str, project_id: str | None,
                             uses: tuple[MemoryUseRecord, ...]) -> None:
        """Commit a response's trace only while every referenced revision is eligible.

        The controller supplies truthful dispositions. This transaction validates
        the current revision, scope and expiry, not the semantics of a response.
        No raw prompt/response text is stored here.
        """
        require_id(relationship_id)
        if project_id is not None:
            require_id(project_id)
        if not uses:
            return
        if len({(u.session_id, u.response_id) for u in uses}) != 1:
            raise ValueError("A trace batch must describe one response.")
        with self._transaction() as db:
            now = utc_now()
            for use in uses:
                if use.relationship_id != relationship_id:
                    raise ValueError("Trace belongs to another relationship.")
                row = self._latest(db, relationship_id, use.memory_id)
                if row is None or row["version"] != use.memory_version:
                    raise StaleRevisionError("Trace memory revision changed.")
                record = self._record(row)
                p = record.proposal
                if (record.status is not MemoryStatus.ACTIVE or record.source != "user_confirmed"
                    or (p.expires_at is not None and p.expires_at <= now)
                    or (p.scope is MemoryScope.PROJECT and p.scope_id != project_id)):
                    raise StaleRevisionError("Trace memory is no longer eligible.")
                db.execute("INSERT INTO memory_uses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    relationship_id, use.use_id, use.session_id, use.response_id,
                    use.memory_id, use.memory_version, use.disposition.value,
                    use.reason, _time(use.created_at),
                ))
