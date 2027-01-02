import json
from datetime import timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from implementation.memory_store import MemoryStore, StaleRevisionError
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_legacy_migration import LEGACY_CONTEXT, migrate_legacy_synthetic_store
from implementation.mvp41_transfer_encryption import derive_passphrase_cipher
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope, Relationship, utc_now


class LegacySyntheticMigrationTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.directory / "history.sqlite3"
        self.target = EncryptedMemoryStore(self.directory / "sealed-history.sqlite3", "new synthetic secret")
        self.relationship = "mvp41-local-synthetic"
        self.target.create_relationship(Relationship(self.relationship))
        store = MemoryStore(self.source)
        store.create_relationship(Relationship(self.relationship))
        self.active = self.add_memory(store, "active")
        self.revoked = self.add_memory(store, "revoked")
        self.deleted = self.add_memory(store, "deleted")
        for proposal, retain in ((self.revoked, True), (self.deleted, False)):
            store.revoke(self.relationship, proposal.memory_id, expected_version=1,
                         retain_history=retain, source_session_id="fictional-withdrawal")
        self.expected = store.export_snapshot(self.relationship, include_tombstones=True)
        del self.expected["exported_at"]

    def add_memory(self, store, identity):
        proposal = MemoryProposal(
            self.relationship, f"fictional-source-{identity}", f"Fictional memory {identity}",
            MemoryCategory.TURNING_POINT, MemoryScope.PROJECT, "fictional-lighthouse",
            utc_now() + timedelta(days=5), memory_id=identity,
        )
        store.confirm(self.relationship, proposal, confirmed=True)
        return proposal

    def encrypt_legacy_fixture(self):
        salt = bytes(range(16))
        cipher = derive_passphrase_cipher("old synthetic secret", salt)
        with sqlite3.connect(self.source) as db:
            db.execute("CREATE TABLE mvp41_key_check (id INTEGER PRIMARY KEY, salt BLOB, sealed BLOB)")
            nonce = (0).to_bytes(12, "big")
            db.execute("INSERT INTO mvp41_key_check VALUES (1, ?, ?)",
                       (salt, nonce + cipher.encrypt(nonce, b"mvp41-key-check", LEGACY_CONTEXT)))
            rows = db.execute("SELECT memory_id, version, content FROM memory_records").fetchall()
            for index, (memory_id, version, content) in enumerate(rows, 1):
                nonce = index.to_bytes(12, "big")
                binding = json.dumps([self.relationship, memory_id, version]).encode("utf-8")
                blob = nonce + cipher.encrypt(nonce, content.encode(), LEGACY_CONTEXT + binding)
                db.execute("UPDATE memory_records SET content=? WHERE memory_id=? AND version=?",
                           (blob, memory_id, version))

    def test_encrypted_legacy_preserves_metadata_and_blocks_replay(self):
        self.encrypt_legacy_fixture()
        original = self.source.read_bytes()
        with self.assertRaises(ValueError):
            migrate_legacy_synthetic_store(self.source, self.target, self.relationship, "wrong secret")
        self.assertEqual(self.target.list_memory(self.relationship), [])
        counts = migrate_legacy_synthetic_store(self.source, self.target, self.relationship, "old synthetic secret")
        self.assertEqual(counts["memory_records"], 2)
        self.assertEqual(counts["memory_tombstones"], 1)
        self.assertEqual(self.source.read_bytes(), original)

        reopened = EncryptedMemoryStore(self.target.path, "new synthetic secret")
        snapshot = reopened.export_snapshot(self.relationship, include_tombstones=True)
        del snapshot["exported_at"]
        self.assertEqual(snapshot, self.expected)
        for proposal in (self.revoked, self.deleted):
            with self.assertRaises(StaleRevisionError):
                reopened.confirm(self.relationship, proposal, confirmed=True)
        self.assertNotIn(self.active.source_session_id.encode(), reopened.path.read_bytes())
        with self.assertRaises(ValueError):
            migrate_legacy_synthetic_store(self.source, reopened, self.relationship, "old synthetic secret")

    def test_failed_write_rolls_back_and_plaintext_source_can_be_retried(self):
        original_source = self.source.read_bytes()
        original_target = self.target.path.read_bytes()
        failing_cipher = Mock(wraps=self.target._cipher)
        failing_cipher.encrypt.side_effect = OSError("simulated write failure")
        with patch.object(self.target, "_cipher", failing_cipher):
            with self.assertRaises(OSError):
                migrate_legacy_synthetic_store(self.source, self.target, self.relationship, "")
        self.assertEqual(self.source.read_bytes(), original_source)
        self.assertEqual(self.target.path.read_bytes(), original_target)
        self.assertEqual(self.target.list_memory(self.relationship), [])
        migrate_legacy_synthetic_store(self.source, self.target, self.relationship, "")
        self.assertEqual(self.source.read_bytes(), original_source)
        self.assertIn(self.active, [row.proposal for row in self.target.list_memory(self.relationship)])

    def test_migration_screen_requires_synthetic_confirmation(self):
        from streamlit.testing.v1 import AppTest
        import os

        expected_directory = self.directory / ".relational-ai-mvp41-synthetic"
        expected_directory.mkdir()
        self.source.replace(expected_directory / self.source.name)
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.directory),
              patch("streamlit.get_option", return_value="127.0.0.1")):
            app = AppTest.from_file("mvp41_app.py").run()
            next(w for w in app.text_input if w.label == "Storage passphrase").set_value("new synthetic secret")
            next(b for b in app.button if b.label == "Unlock synthetic memory").click().run()
            next(b for b in app.button if b.label == "Migrate legacy workspace").click().run()
            self.assertTrue(app.error)
            target = app.session_state.mvp41_workspace
            self.assertEqual(target.list_memory(self.relationship), [])
            next(c for c in app.checkbox if c.label.startswith("I confirm this workspace")).check()
            next(b for b in app.button if b.label == "Migrate legacy workspace").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)
            self.assertEqual(len(target.list_memory(self.relationship)), 2)
