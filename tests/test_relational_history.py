import unittest
from dataclasses import replace
from datetime import datetime, timedelta

from implementation.relational_history import (
    MemoryCategory, MemoryProposal, MemoryRecord, MemoryScope, MemoryUseRecord,
    Relationship, UseDisposition, utc_now,
)


class RelationalHistoryTests(unittest.TestCase):
    def setUp(self):
        self.relationship = Relationship()
        self.proposal = MemoryProposal(
            self.relationship.relationship_id, "session-1", "Ask what matters first.",
            MemoryCategory.SHARED_AGREEMENT, MemoryScope.RELATIONSHIP,
        )

    def test_distinct_relationships_and_utc_timestamp(self):
        self.assertNotEqual(self.relationship.relationship_id, Relationship().relationship_id)
        self.assertIsNotNone(self.relationship.created_at.utcoffset())
        with self.assertRaises(ValueError):
            Relationship(created_at=datetime(2026, 12, 31))

    def test_scope_requires_explicit_project(self):
        with self.assertRaises(ValueError):
            replace(self.proposal, scope=MemoryScope.PROJECT)
        with self.assertRaises(ValueError):
            replace(self.proposal, scope_id="project-a")
        self.assertEqual(replace(self.proposal, scope=MemoryScope.PROJECT,
                                 scope_id="project-a").scope_id, "project-a")

    def test_empty_and_untyped_content_rejected(self):
        for changes in ({"content": " "}, {"content": "x" * 2001},
                        {"category": "diagnosis"}, {"scope": "unknown"},
                        {"source_session_id": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.proposal, **changes)

    def test_record_requires_confirmed_durable_scope(self):
        now = utc_now()
        with self.assertRaises(ValueError):
            MemoryRecord(replace(self.proposal, scope=MemoryScope.SESSION), "event-1", now, now)
        with self.assertRaises(ValueError):
            MemoryRecord(self.proposal, "event-1", now, now, source="model_proposed")
        with self.assertRaises(ValueError):
            MemoryRecord(self.proposal, "event-1", now, now, version=2)

    def test_expired_memory_cannot_be_confirmed(self):
        now = utc_now()
        with self.assertRaises(ValueError):
            MemoryRecord(replace(self.proposal, expires_at=now-timedelta(seconds=1)),
                         "event-1", now, now)

    def test_trace_requires_version_and_disposition(self):
        use = MemoryUseRecord(self.relationship.relationship_id, "session-2", "response-1",
                              self.proposal.memory_id, 1, UseDisposition.SELECTED, "Scope matches.")
        self.assertEqual(use.memory_version, 1)
        with self.assertRaises(ValueError):
            replace(use, memory_version=0)
        with self.assertRaises(ValueError):
            replace(use, disposition="invented")
