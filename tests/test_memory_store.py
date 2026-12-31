import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from implementation.memory_store import MemoryStore, StaleRevisionError
from implementation.relational_history import (
    EventType, MemoryCategory, MemoryProposal, MemoryScope, MemoryStatus, Relationship, utc_now,
)


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "history.sqlite3"
        self.store = MemoryStore(self.path)
        self.rel = self.store.create_relationship(Relationship())
        self.rid = self.rel.relationship_id
        self.proposal = MemoryProposal(self.rid, "session-1", "Ask what matters first.",
                                       MemoryCategory.SHARED_AGREEMENT, MemoryScope.RELATIONSHIP)

    def test_confirmed_memory_and_event_survive_reopen(self):
        result = self.store.confirm(self.rid, self.proposal, confirmed=True)
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.get_relationship(self.rid), self.rel)
        self.assertEqual(reopened.list_memory(self.rid), [result])
        events = reopened.list_events(self.rid)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, EventType.MEMORY_CONFIRMED)
        self.assertEqual(result.source_event_id, events[0].event_id)
        self.assertIsNone(events[0].description)

    def test_proposal_not_persisted_without_explicit_confirmation(self):
        with self.assertRaises(ValueError):
            self.store.confirm(self.rid, self.proposal, confirmed=False)
        self.assertEqual(MemoryStore(self.path).list_memory(self.rid), [])
        self.assertEqual(self.store.list_events(self.rid), [])

    def test_session_and_expired_memory_never_persist(self):
        for invalid in (replace(self.proposal, scope=MemoryScope.SESSION),
                        replace(self.proposal, expires_at=utc_now()-timedelta(seconds=1))):
            with self.assertRaises(ValueError):
                self.store.confirm(self.rid, invalid, confirmed=True)
        self.assertEqual(self.store.list_memory(self.rid), [])
        self.assertEqual(self.store.list_events(self.rid), [])

    def test_exact_confirmation_is_idempotent(self):
        first = self.store.confirm(self.rid, self.proposal, confirmed=True)
        self.assertEqual(self.store.confirm(self.rid, self.proposal, confirmed=True), first)
        self.assertEqual(len(self.store.list_events(self.rid)), 1)
        with self.assertRaises(StaleRevisionError):
            self.store.confirm(self.rid, replace(self.proposal, content="Different"), confirmed=True)

    def test_project_scope_and_expiry_round_trip(self):
        p = replace(self.proposal, scope=MemoryScope.PROJECT, scope_id="project-a",
                    expires_at=utc_now()+timedelta(days=1))
        result = self.store.confirm(self.rid, p, confirmed=True)
        self.assertEqual(MemoryStore(self.path).list_memory(self.rid), [result])

    def test_correction_is_atomic_and_stale_confirmation_fails(self):
        old = self.store.confirm(self.rid, self.proposal, confirmed=True)
        p = replace(self.proposal, content="Ask first for consequential choices.",
                    source_session_id="session-2", scope=MemoryScope.PROJECT, scope_id="career")
        new = self.store.correct(self.rid, p, expected_version=1, confirmed=True)
        records = MemoryStore(self.path).list_memory(self.rid)
        self.assertEqual([r.status for r in records], [MemoryStatus.SUPERSEDED, MemoryStatus.ACTIVE])
        self.assertEqual(new.version, 2)
        self.assertEqual(new.supersedes_version, old.version)
        events = self.store.list_events(self.rid)
        self.assertEqual(events[1].related_event_id, events[0].event_id)
        with self.assertRaises(StaleRevisionError):
            self.store.confirm(self.rid, self.proposal, confirmed=True)
        with self.assertRaises(StaleRevisionError):
            self.store.correct(self.rid, p, expected_version=1, confirmed=True)
        self.assertEqual(self.store.list_memory(self.rid), records)

    def test_relationship_isolation_and_foreign_keys(self):
        other = self.store.create_relationship(Relationship()).relationship_id
        self.store.confirm(self.rid, self.proposal, confirmed=True)
        self.assertEqual(self.store.list_memory(other), [])
        self.assertEqual(self.store.list_events(other), [])
        with self.assertRaises(ValueError):
            self.store.confirm(other, self.proposal, confirmed=True)
        with self.assertRaises(StaleRevisionError):
            self.store.correct(other, replace(self.proposal, relationship_id=other),
                               expected_version=1, confirmed=True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.confirm("missing", replace(self.proposal, relationship_id="missing"), confirmed=True)
        self.assertEqual(len(self.store.list_memory(self.rid)), 1)

    def test_failure_rolls_back_event_and_supersede(self):
        old = self.store.confirm(self.rid, self.proposal, confirmed=True)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER test_abort BEFORE INSERT ON memory_records
                       WHEN NEW.version = 2 BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.correct(self.rid, replace(self.proposal, content="Corrected"),
                               expected_version=1, confirmed=True)
        self.assertEqual(self.store.list_memory(self.rid), [old])
        self.assertEqual(len(self.store.list_events(self.rid)), 1)

    def test_future_schema_not_silently_overwritten(self):
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA user_version = 99")
        with self.assertRaises(ValueError):
            MemoryStore(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)
