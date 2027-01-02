from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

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
            contents = [row[0] for row in db.execute("SELECT content FROM memory_records")]
        self.assertEqual(len(contents), 2)
        self.assertTrue(all(isinstance(content, bytes) for content in contents))
        for text in (proposal.content, revised.content, REDACTED_CONTENT):
            self.assertNotIn(text.encode(), path.read_bytes())
        reopened.revoke("synthetic", proposal.memory_id, expected_version=2,
                        retain_history=False, source_session_id="fictional-withdrawal")
        reopened = EncryptedMemoryStore(path, secret)
        old_items, _ = parse_transfer(old_export, "synthetic")
        with self.assertRaises(StaleRevisionError):
            reopened.confirm("synthetic", old_items[0].proposal, confirmed=True)
        self.assertEqual(reopened.list_memory("synthetic"), [])
