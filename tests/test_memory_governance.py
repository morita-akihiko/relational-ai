import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from implementation.memory_governance import MemoryGovernance
from implementation.memory_store import MemoryStore, REDACTED_CONTENT, StaleRevisionError
from implementation.relational_history import (
    EventType, MemoryCategory, MemoryProposal, MemoryScope, MemoryStatus, Relationship,
)


class MemoryGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "history.sqlite3"
        self.store = MemoryStore(self.path)
        self.rid = self.store.create_relationship(Relationship()).relationship_id
        self.gov = MemoryGovernance(self.store, self.rid)
        self.p = MemoryProposal(self.rid, "session-1", "Synthetic original memory",
                                MemoryCategory.SHARED_AGREEMENT, MemoryScope.RELATIONSHIP)

    def confirm(self):
        return self.gov.confirm(self.p, confirmed=True)

    def test_all_mutations_require_explicit_permission(self):
        with self.assertRaises(ValueError):
            self.gov.confirm(self.p, confirmed=False)
        self.confirm()
        with self.assertRaises(ValueError):
            self.gov.correct(self.p, expected_version=1, confirmed=False, retain_history=True)
        with self.assertRaises(ValueError):
            self.gov.revoke(self.p.memory_id, expected_version=1, confirmed=False,
                            retain_history=True, source_session_id="session-2")
        with self.assertRaises(ValueError):
            self.gov.delete(self.p.memory_id, expected_version=1, confirmed=False)
        with self.assertRaises(ValueError):
            self.gov.export_json(requested_by_user=False)
        self.assertEqual(self.gov.review()[0].status, MemoryStatus.ACTIVE)
        self.assertEqual(len(self.gov.history()), 1)

    def test_scope_change_requires_new_revision(self):
        old = self.confirm()
        changed = replace(self.p, scope=MemoryScope.PROJECT, scope_id="project-a",
                          source_session_id="session-2")
        new = self.gov.correct(changed, expected_version=1, confirmed=True, retain_history=True)
        self.assertEqual(new.version, 2)
        self.assertEqual(new.proposal.scope_id, "project-a")
        self.assertEqual(self.gov.review()[0].proposal.content, old.proposal.content)

    def test_correction_can_remove_old_content(self):
        self.confirm()
        changed = replace(self.p, content="Revised synthetic memory", source_session_id="session-2")
        self.gov.correct(changed, expected_version=1, confirmed=True, retain_history=False)
        data = self.gov.export_json(requested_by_user=True)
        self.assertNotIn(self.p.content, data)
        self.assertEqual(self.gov.review()[0].proposal.content, REDACTED_CONTENT)
        self.assertEqual(self.gov.review()[0].status, MemoryStatus.SUPERSEDED)
        self.assertIn(changed.content, data)

    def test_revoke_retains_history_only_when_requested(self):
        self.confirm()
        self.assertTrue(self.gov.revoke(self.p.memory_id, expected_version=1, confirmed=True,
                                        retain_history=True, source_session_id="session-2"))
        self.assertEqual(self.gov.review()[0].status, MemoryStatus.REVOKED)
        self.assertEqual(self.gov.history()[-1].event_type, EventType.MEMORY_REVOKED)
        self.assertEqual(self.gov.history()[-1].source_session_id, "session-2")
        self.assertFalse(self.gov.revoke(self.p.memory_id, expected_version=1, confirmed=True,
                                         retain_history=True, source_session_id="session-2"))
        with self.assertRaises(StaleRevisionError):
            self.confirm()

    def test_revoke_without_retention_deletes_and_blocks_resurrection(self):
        self.confirm()
        self.gov.revoke(self.p.memory_id, expected_version=1, confirmed=True,
                        retain_history=False, source_session_id="session-2")
        self.assertEqual(self.gov.review(), [])
        self.assertEqual(self.gov.history(), [])
        with self.assertRaises(StaleRevisionError):
            self.confirm()

    def test_delete_erases_every_revision_and_use_trace(self):
        self.confirm()
        self.gov.correct(replace(self.p, content="Synthetic revised"), expected_version=1,
                         confirmed=True, retain_history=True)
        self.gov.revoke(self.p.memory_id, expected_version=2, confirmed=True,
                        retain_history=True, source_session_id="session-3")
        # Synthetic fixture for the reserved trace table; response integration is later.
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO memory_uses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (self.rid, "use-1", "session-2", "response-1", self.p.memory_id, 1,
                        "applied", self.p.content, "2026-12-31T00:00:00+00:00"))
        with self.assertRaises(StaleRevisionError):
            self.gov.delete(self.p.memory_id, expected_version=1, confirmed=True)
        self.assertTrue(self.gov.delete(self.p.memory_id, expected_version=2, confirmed=True))
        reopened = MemoryGovernance(MemoryStore(self.path), self.rid)
        self.assertFalse(reopened.delete(self.p.memory_id, expected_version=2, confirmed=True))
        data = json.loads(reopened.export_json(requested_by_user=True))
        for key in ("memory_records", "relational_events", "memory_uses"):
            self.assertEqual(data[key], [])
        self.assertNotIn(self.p.content, json.dumps(data))
        with self.assertRaises(StaleRevisionError):
            reopened.confirm(self.p, confirmed=True)

    def test_other_relationship_cannot_mutate_or_export(self):
        self.confirm()
        other = self.store.create_relationship(Relationship()).relationship_id
        g = MemoryGovernance(self.store, other)
        with self.assertRaises(ValueError):
            g.confirm(self.p, confirmed=True)
        with self.assertRaises(StaleRevisionError):
            g.delete(self.p.memory_id, expected_version=1, confirmed=True)
        self.assertEqual(g.review(), [])
        data = json.loads(g.export_json(requested_by_user=True))
        self.assertEqual(data["relationship"]["relationship_id"], other)
        self.assertEqual(data["memory_records"], [])
        self.assertEqual(data["relational_events"], [])

    def test_versioned_export_contains_authorized_retained_history(self):
        self.confirm()
        self.gov.revoke(self.p.memory_id, expected_version=1, confirmed=True,
                        retain_history=True, source_session_id="session-2")
        data = json.loads(self.gov.export_json(requested_by_user=True))
        self.assertEqual(data["format"], "relational-ai-history")
        self.assertEqual(data["format_version"], 1)
        self.assertEqual(data["memory_records"][0]["status"], "revoked")
        self.assertIn("exported_at", data)
        self.assertEqual(len(data["relational_events"]), 2)

    def test_storage_v1_migration_preserves_existing_data(self):
        saved = self.confirm()
        # Recreate the exact v1 schema by removing only the v2 addition.
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE memory_tombstones")
            db.execute("PRAGMA user_version = 1")
        migrated = MemoryStore(self.path)
        self.assertEqual(migrated.list_memory(self.rid), [saved])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertTrue(migrated.delete(self.rid, self.p.memory_id, expected_version=1))
