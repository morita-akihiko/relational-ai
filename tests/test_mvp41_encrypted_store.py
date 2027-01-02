from dataclasses import replace
from pathlib import Path
import sqlite3
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from tempfile import TemporaryDirectory
import unittest

from implementation.memory_retrieval import MemoryRetrieval, RetrievalContext
from implementation.memory_store import REDACTED_CONTENT, StaleRevisionError
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope, Relationship
from mvp41_memory_transfer import export_synthetic_memory, parse_transfer


class EncryptedSyntheticStoreTest(unittest.TestCase):
    def test_reopen_redact_and_reject_old_transfer_after_withdrawal(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "encrypted.sqlite3"
        secret = "fictional storage passphrase"
        store = EncryptedMemoryStore(path, secret)
        store.create_relationship(Relationship("synthetic"))
        proposal = MemoryProposal("synthetic", "fictional-source", "Fictional private text one",
                                  MemoryCategory.TURNING_POINT, MemoryScope.RELATIONSHIP)
        store.confirm("synthetic", proposal, confirmed=True)
        old_export = export_synthetic_memory(store, "synthetic")
        with self.assertRaises(ValueError):
            EncryptedMemoryStore(path, "wrong passphrase")
        reopened = EncryptedMemoryStore(path, secret)
        self.assertEqual(reopened.list_memory("synthetic")[0].proposal, proposal)
        revised = replace(proposal, content="Fictional private text two")
        reopened.correct("synthetic", revised, expected_version=1, confirmed=True, retain_history=False)
        self.assertEqual(reopened.list_memory("synthetic")[0].proposal.content, REDACTED_CONTENT)
        with sqlite3.connect(path) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            self.assertEqual(tables, ["encrypted_workspace"])
            sealed = db.execute("SELECT sealed FROM encrypted_workspace").fetchone()[0]
            self.assertIsInstance(sealed, bytes)
        for text in (proposal.content, revised.content, REDACTED_CONTENT, proposal.source_session_id,
                     proposal.memory_id, "memory_tombstones"):
            self.assertNotIn(text.encode(), path.read_bytes())
        reopened.revoke("synthetic", proposal.memory_id, expected_version=2,
                        retain_history=False, source_session_id="fictional-withdrawal")
        reopened = EncryptedMemoryStore(path, secret)
        old_items, _ = parse_transfer(old_export, "synthetic")
        with self.assertRaises(StaleRevisionError):
            reopened.confirm("synthetic", old_items[0].proposal, confirmed=True)
        self.assertEqual(reopened.list_memory("synthetic"), [])

    def test_metadata_is_encrypted_and_scope_and_expiry_apply_after_reopen(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "sealed.sqlite3"
        secret = "fictional storage passphrase"
        store = EncryptedMemoryStore(path, secret)
        store.create_relationship(Relationship("synthetic-relationship"))
        expiry = datetime(2099, 2, 3, 4, 5, 6, tzinfo=timezone.utc)
        proposal = MemoryProposal(
            "synthetic-relationship", "fictional-source-reference", "Fictional scoped memory",
            MemoryCategory.SHARED_AGREEMENT, MemoryScope.PROJECT, "fictional-private-project", expiry,
        )
        store.confirm(proposal.relationship_id, proposal, confirmed=True)
        disk = path.read_bytes()
        for text in (proposal.relationship_id, proposal.source_session_id, proposal.scope.value,
                     proposal.scope_id, expiry.isoformat(), proposal.content):
            self.assertNotIn(text.encode(), disk)

        reopened = EncryptedMemoryStore(path, secret)
        self.assertEqual(reopened.list_memory(proposal.relationship_id)[0].proposal, proposal)
        retrieval = MemoryRetrieval(reopened)
        categories = frozenset({proposal.category})
        matching = RetrievalContext(proposal.relationship_id, proposal.scope_id, categories)
        other = RetrievalContext(proposal.relationship_id, "another-project", categories)
        with patch("implementation.memory_retrieval.utc_now", return_value=expiry - timedelta(seconds=1)):
            self.assertEqual([item.record.proposal for item in retrieval.select(matching)], [proposal])
            self.assertEqual(retrieval.select(other), ())
        with patch("implementation.memory_retrieval.utc_now", return_value=expiry):
            self.assertEqual(retrieval.select(matching), ())
