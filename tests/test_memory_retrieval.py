import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from implementation.memory_governance import MemoryGovernance
from implementation.memory_store import MemoryStore
from implementation.memory_retrieval import MemoryRetrieval, RetrievalContext
from implementation.relational_history import (
    MemoryCategory, MemoryProposal, MemoryScope, Relationship, utc_now,
)


class MemoryRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = MemoryStore(Path(self.tmp.name) / "history.sqlite3")
        self.rid = self.store.create_relationship(Relationship()).relationship_id
        self.gov = MemoryGovernance(self.store, self.rid)
        self.retrieval = MemoryRetrieval(self.store)
        self.cat = MemoryCategory.SHARED_AGREEMENT
        self.ctx = RetrievalContext(self.rid, "project-a", frozenset({self.cat}))

    def add(self, text, scope=MemoryScope.RELATIONSHIP, scope_id=None, category=None, expiry=None):
        p = MemoryProposal(self.rid, "session-1", text, category or self.cat, scope,
                           scope_id=scope_id, expires_at=expiry)
        self.gov.confirm(p, confirmed=True)
        return p

    def selected_ids(self, ctx=None):
        return [x.record.proposal.memory_id for x in self.retrieval.select(ctx or self.ctx)]

    def test_scope_and_category_filter(self):
        relationship = self.add("General")
        project = self.add("Project A", MemoryScope.PROJECT, "project-a")
        other = self.add("Project B", MemoryScope.PROJECT, "project-b")
        self.add("Boundary", category=MemoryCategory.BOUNDARY)
        self.assertEqual(self.selected_ids(), [project.memory_id, relationship.memory_id])
        self.assertEqual(self.selected_ids(replace(self.ctx, project_id=None)), [relationship.memory_id])
        self.assertNotIn(other.memory_id, self.selected_ids())

    def test_no_implicit_category_or_unknown_relationship(self):
        self.add("General")
        self.assertEqual(self.retrieval.select(RetrievalContext(self.rid)), ())
        with self.assertRaises(ValueError):
            self.retrieval.select(replace(self.ctx, relationship_id="unknown"))

    def test_revoked_and_deleted_not_selected_and_stale_context_drops(self):
        revoked, deleted = self.add("First"), self.add("Second")
        old = self.retrieval.select(self.ctx)
        self.gov.revoke(revoked.memory_id, expected_version=1, confirmed=True,
                        retain_history=True, source_session_id="session-2")
        self.gov.delete(deleted.memory_id, expected_version=1, confirmed=True)
        self.assertEqual(self.selected_ids(), [])
        self.assertEqual(self.retrieval.revalidate(self.ctx, old), ())

    def test_correction_replaces_revision_and_revalidation_never_adds(self):
        p = self.add("Original")
        old = self.retrieval.select(self.ctx)
        revised = replace(p, content="New", scope=MemoryScope.PROJECT, scope_id="project-a")
        self.gov.correct(revised, expected_version=1, confirmed=True, retain_history=True)
        new = self.retrieval.select(self.ctx)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0].record.version, 2)
        self.assertEqual(new[0].record.proposal.content, "New")
        self.assertEqual(self.retrieval.revalidate(self.ctx, old), ())
        self.assertEqual(self.retrieval.revalidate(self.ctx, new), new)

    def test_expiry_is_checked_again_at_retrieval(self):
        now = utc_now()
        self.add("Temporary", expiry=now+timedelta(minutes=5))
        old = self.retrieval.select(self.ctx)
        self.assertEqual(len(old), 1)
        with patch("implementation.memory_retrieval.utc_now", return_value=now+timedelta(minutes=5)):
            self.assertEqual(self.selected_ids(), [])
            self.assertEqual(self.retrieval.revalidate(self.ctx, old), ())

    def test_limit_and_cross_relationship_isolation(self):
        self.add("General")
        self.add("Project", MemoryScope.PROJECT, "project-a")
        self.assertEqual(len(self.retrieval.select(replace(self.ctx, limit=1))), 1)
        other = self.store.create_relationship(Relationship()).relationship_id
        self.assertEqual(self.retrieval.select(replace(self.ctx, relationship_id=other)), ())
        with self.assertRaises(ValueError):
            replace(self.ctx, limit=21)

    def test_unconfirmed_and_session_candidates_excluded(self):
        proposal = MemoryProposal(self.rid, "s1", "Ephemeral", self.cat, MemoryScope.RELATIONSHIP)
        with self.assertRaises(ValueError):
            self.gov.confirm(proposal, confirmed=False)
        with self.assertRaises(ValueError):
            self.gov.confirm(replace(proposal, scope=MemoryScope.SESSION), confirmed=True)
        self.assertEqual(self.selected_ids(), [])
