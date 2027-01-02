from datetime import timedelta
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from implementation.memory_governance import MemoryGovernance
from implementation.memory_store import MemoryStore, StaleRevisionError
from implementation.relational_history import (
    MemoryCategory, MemoryProposal, MemoryScope, MemoryStatus, Relationship, utc_now,
)
from mvp41_memory_transfer import export_synthetic_memory, parse_transfer


class SyntheticTransferTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.source = MemoryStore(self.home / "source.sqlite3")
        self.source.create_relationship(Relationship("source"))
        self.proposal = MemoryProposal(
            "source", "synthetic-lighthouse-01", "Fictional lighthouse memory",
            MemoryCategory.TURNING_POINT, MemoryScope.PROJECT, "lighthouse",
            utc_now() + timedelta(days=7),
        )
        self.source.confirm("source", self.proposal, confirmed=True)

    def test_approval_on_another_store_preserves_source_scope_and_expiry(self):
        raw = export_synthetic_memory(self.source, "source")
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(raw) if kw.get("key") == "mvp41_transfer" else None)):
            app = AppTest.from_file("mvp41_app.py").run()
            store = app.session_state.mvp41_workspace
            relationship = store.list_relationships()[0].relationship_id
            self.assertEqual(store.list_memory(relationship), [])
            displayed = [item.value for item in app.text]
            self.assertIn("Source: synthetic-lighthouse-01 · source revision 1", displayed)
            self.assertIn("Scope: project · lighthouse", displayed)
            self.assertIn(f"Expires: {self.proposal.expires_at}", displayed)
            next(b for b in app.button if b.label == "Approve transferred memory").click().run()
            self.assertFalse(app.exception)
            saved = store.list_memory(relationship)[0].proposal
            self.assertEqual(saved.memory_id, self.proposal.memory_id)
            self.assertEqual(saved.source_session_id, self.proposal.source_session_id)
            self.assertEqual(saved.scope, self.proposal.scope)
            self.assertEqual(saved.scope_id, self.proposal.scope_id)
            self.assertEqual(saved.expires_at, self.proposal.expires_at)

    def test_withdrawal_snapshot_blocks_old_export_in_existing_and_fresh_destinations(self):
        old = export_synthetic_memory(self.source, "source")
        memory_id = self.proposal.memory_id
        self.source.revoke("source", memory_id, expected_version=1,
                           retain_history=True, source_session_id="synthetic-revoke")
        current = export_synthetic_memory(self.source, "source")
        self.assertNotIn(self.proposal.content.encode(), current)
        for already_imported in (False, True):
            with self.subTest(already_imported=already_imported):
                destination = MemoryStore(self.home / f"destination-{already_imported}.sqlite3")
                destination.create_relationship(Relationship("destination"))
                governance = MemoryGovernance(destination, "destination")
                candidates, _ = parse_transfer(old, "destination")
                if already_imported:
                    governance.confirm(candidates[0].proposal, confirmed=True)
                items, blocked = parse_transfer(current, "destination")
                self.assertEqual(items, ())
                self.assertEqual(blocked, (memory_id,))
                destination.apply_transferred_withdrawals("destination", blocked)
                destination = MemoryStore(destination.path)
                with self.assertRaises(StaleRevisionError):
                    destination.confirm("destination", candidates[0].proposal, confirmed=True)
                if already_imported:
                    self.assertEqual(destination.list_memory("destination")[0].status, MemoryStatus.REVOKED)
                    self.assertTrue(destination.delete("destination", memory_id, expected_version=1))
                self.assertEqual(destination.list_memory("destination"), [])

    def test_erased_memory_exports_only_an_id(self):
        self.source.delete("source", self.proposal.memory_id, expected_version=1)
        data = export_synthetic_memory(self.source, "source")
        self.assertNotIn(self.proposal.content.encode(), data)
        self.assertEqual(parse_transfer(data, "destination"), ((), (self.proposal.memory_id,)))
