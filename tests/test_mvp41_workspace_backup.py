import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from implementation.memory_store import StaleRevisionError
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_zip_history import read_zip_history
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope, Relationship
from mvp41_workspace_backup import (
    BACKUP_FILENAME, WITHDRAWALS_FILENAME, apply_backup_withdrawals,
    create_withdrawal_checkpoint, create_workspace_backup, create_workspace_backup_bundle,
    restore_workspace_backup, unlock_withdrawal_checkpoint, unlock_workspace_backup, unlock_workspace_bundle,
    preview_workspace_bundle_update, refresh_workspace_bundle, update_workspace_bundle,
)


class SyntheticWorkspaceBackupTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("implementation.mvp41_windows_auth.confirm_windows_owner",
                                return_value="S-1-5-21-1000"))
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.relationship = "mvp41-local-synthetic"
        self.source = self.open_store("source.sqlite3")
        self.active = self.save(self.source, "active-id")
        self.revoked = self.save(self.source, "withdrawn-id")
        self.deleted = self.save(self.source, "deleted-id")
        self.backup = create_workspace_backup(self.source, "synthetic backup secret")
        self.withdrawals = self.issue_withdrawals(self.source, self.backup)

    def issue_withdrawals(self, store, backup, secret="synthetic withdrawal secret"):
        return create_withdrawal_checkpoint(
            store, self.relationship, secret, backup=unlock_workspace_backup(backup, "synthetic backup secret"),
        )

    def open_store(self, name):
        store = EncryptedMemoryStore(self.home / name, "synthetic storage secret")
        store.create_relationship(Relationship(self.relationship))
        return store

    def save(self, store, memory_id):
        proposal = MemoryProposal(self.relationship, "fictional-source", "Fictional project note",
                                  MemoryCategory.TURNING_POINT, MemoryScope.PROJECT, "fictional",
                                  memory_id=memory_id)
        store.confirm(self.relationship, proposal, confirmed=True)
        return proposal

    def test_screen_requires_authentication_and_review_before_restore(self):
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        uploads = {"mvp41_backup_upload": self.backup}
        later_backup = create_workspace_backup(self.source, "synthetic backup secret")
        foreign = self.open_store("foreign-ui.sqlite3")
        foreign_file = self.issue_withdrawals(foreign, create_workspace_backup(foreign, "synthetic backup secret"))
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()
            next(w for w in app.text_input if w.label == "Storage passphrase").set_value("synthetic storage secret")
            next(b for b in app.button if b.label == "Unlock synthetic memory").click().run()
            store = app.session_state.mvp41_workspace
            def inspect(secret):
                next(w for w in app.text_input if w.label == "Backup passphrase for restore").set_value(secret)
                next(b for b in app.button if b.label == "Inspect workspace backup").click().run()

            inspect("wrong passphrase")
            self.assertTrue(app.error)
            self.assertFalse(any(b.label == "Restore reviewed backup" for b in app.button))
            inspect("synthetic backup secret")
            self.assertEqual(store.list_memory(self.relationship), [])
            self.assertTrue(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)
            uploads["mvp41_backup_upload"] = later_backup
            uploads["mvp41_withdrawal_upload"] = self.withdrawals
            app.run()
            inspect("synthetic backup secret")

            def verify_withdrawals():
                next(w for w in app.text_input if w.label == "Withdrawal passphrase for restore").set_value(
                    "synthetic withdrawal secret")
                next(b for b in app.button if b.label == "Verify and apply withdrawal file").click().run()

            verify_withdrawals()
            self.assertTrue(any("Different backup ID" in e.value for e in app.error))
            self.assertTrue(any("predates the backup" in e.value for e in app.error))
            self.assertTrue(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)
            uploads["mvp41_withdrawal_upload"] = foreign_file
            app.run()
            verify_withdrawals()
            self.assertTrue(any("Different workspace" in e.value for e in app.error))
            self.assertTrue(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)
            self.assertEqual(store.list_memory(self.relationship), [])

            uploads["mvp41_backup_upload"] = self.backup
            app.run()
            inspect("synthetic backup secret")
            uploads["mvp41_withdrawal_upload"] = self.withdrawals
            app.run()
            next(w for w in app.text_input if w.label == "Withdrawal passphrase for restore").set_value(
                "wrong secret")
            next(b for b in app.button if b.label == "Verify and apply withdrawal file").click().run()
            self.assertTrue(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)
            self.assertEqual(store.list_memory(self.relationship), [])
            next(w for w in app.text_input if w.label == "Withdrawal passphrase for restore").set_value(
                "synthetic withdrawal secret")
            next(b for b in app.button if b.label == "Verify and apply withdrawal file").click().run()
            next(b for b in app.button if b.label == "Restore reviewed backup").click().run()
            self.assertTrue(any("Same workspace." in c.value for c in app.caption))
            self.assertFalse(app.exception)
            self.assertTrue(any("Latest version cannot be verified" in c.value for c in app.caption))
            self.assertEqual({r.proposal for r in store.list_memory(self.relationship)},
                             {self.active, self.revoked, self.deleted})

    def test_restore_preserves_known_withdrawals_over_older_backup(self):
        self.source.revoke(self.relationship, self.revoked.memory_id, expected_version=1,
                           retain_history=True, source_session_id="synthetic-withdrawal")
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        current = self.issue_withdrawals(self.source, self.backup)
        checkpoint = unlock_withdrawal_checkpoint(current, "synthetic withdrawal secret")
        self.assertEqual(checkpoint.memory_ids, {self.revoked.memory_id, self.deleted.memory_id})
        target = self.open_store("destination.sqlite3")
        image = unlock_workspace_backup(self.backup, "synthetic backup secret")
        with self.assertRaises(ValueError):
            restore_workspace_backup(image, target, self.relationship)
        with self.assertRaises(ValueError):
            restore_workspace_backup(image, target, self.relationship, checkpoint=checkpoint)
        apply_backup_withdrawals(image, target, self.relationship, checkpoint)
        restore_workspace_backup(image, target, self.relationship, checkpoint=checkpoint)
        target = EncryptedMemoryStore(target.path, "synthetic storage secret")
        self.assertEqual([r.proposal for r in target.list_memory(self.relationship)], [self.active])
        for proposal in (self.revoked, self.deleted):
            with self.assertRaises(StaleRevisionError):
                target.confirm(self.relationship, proposal, confirmed=True)

    def test_errors_preserve_existing_database_and_roll_back_uncommitted_restore(self):
        image = unlock_workspace_backup(self.backup, "synthetic backup secret")
        checkpoint = unlock_withdrawal_checkpoint(self.withdrawals, "synthetic withdrawal secret")
        target = self.open_store("existing.sqlite3")
        existing = self.save(target, "existing-id")
        original = target.path.read_bytes()
        with self.assertRaises(ValueError):
            restore_workspace_backup(image, target, self.relationship, checkpoint=checkpoint)
        self.assertEqual(target.path.read_bytes(), original)
        self.assertEqual(target.list_memory(self.relationship)[0].proposal, existing)
        damaged = self.backup[:-1] + bytes([self.backup[-1] ^ 1])
        with self.assertRaises(ValueError):
            unlock_workspace_backup(damaged, "synthetic backup secret")

        empty = self.open_store("empty.sqlite3")
        empty.apply_transferred_withdrawals(self.relationship, (self.revoked.memory_id,))
        apply_backup_withdrawals(image, empty, self.relationship, checkpoint)
        original = empty.path.read_bytes()
        failing_cipher = Mock(wraps=empty._cipher)
        failing_cipher.encrypt.side_effect = OSError("simulated commit failure")
        with patch.object(empty, "_cipher", failing_cipher), self.assertRaises(OSError):
            restore_workspace_backup(image, empty, self.relationship, checkpoint=checkpoint)
        self.assertEqual(empty.path.read_bytes(), original)
        self.assertEqual(empty.list_memory(self.relationship), [])
        with self.assertRaises(StaleRevisionError):
            empty.confirm(self.relationship, self.revoked, confirmed=True)

    def test_unrelated_or_incomplete_checkpoint_is_rejected(self):
        foreign = self.open_store("foreign.sqlite3")
        unrelated = self.issue_withdrawals(foreign, create_workspace_backup(foreign, "synthetic backup secret"),
                                           "other secret")
        target = self.open_store("fresh.sqlite3")
        image = unlock_workspace_backup(self.backup, "synthetic backup secret")
        with self.assertRaises(ValueError):
            apply_backup_withdrawals(image, target, self.relationship,
                                     unlock_withdrawal_checkpoint(unrelated, "other secret"))
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        newer = create_workspace_backup(self.source, "synthetic backup secret")
        with self.assertRaises(ValueError):
            apply_backup_withdrawals(unlock_workspace_backup(newer, "synthetic backup secret"),
                                     target, self.relationship,
                                     unlock_withdrawal_checkpoint(self.withdrawals, "synthetic withdrawal secret"))
        damaged = self.withdrawals[:-1] + bytes([self.withdrawals[-1] ^ 1])
        with self.assertRaises(ValueError):
            unlock_withdrawal_checkpoint(damaged, "synthetic withdrawal secret")

    def test_checkpoint_versions_survive_restart_and_old_files_cannot_replace_newer_ones(self):
        from dataclasses import replace

        secret = "synthetic withdrawal secret"
        old = unlock_withdrawal_checkpoint(self.withdrawals, secret)
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        reopened_source = EncryptedMemoryStore(self.source.path, "synthetic storage secret")
        latest = unlock_withdrawal_checkpoint(
            self.issue_withdrawals(reopened_source, self.backup, secret), secret,
        )
        self.assertEqual((old.version, latest.version), (1, 2))
        self.assertLessEqual(old.issued_at, latest.issued_at)
        self.assertEqual(latest.issued_at.utcoffset().total_seconds(), 0)
        target = self.open_store("version-check.sqlite3")
        image = unlock_workspace_backup(self.backup, "synthetic backup secret")
        apply_backup_withdrawals(image, target, self.relationship, latest)

        reopened = EncryptedMemoryStore(target.path, "synthetic storage secret")
        data_before = reopened.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Older or conflicting"):
            apply_backup_withdrawals(image, reopened, self.relationship, old)
        with self.assertRaisesRegex(ValueError, "Older or conflicting"):
            apply_backup_withdrawals(image, reopened, self.relationship,
                                     replace(latest, memory_ids=frozenset()))
        self.assertEqual(reopened.path.read_bytes(), data_before)
        apply_backup_withdrawals(image, reopened, self.relationship, latest)
        restore_workspace_backup(image, reopened, self.relationship, checkpoint=latest)
        self.assertNotIn(self.deleted, [record.proposal for record in reopened.list_memory(self.relationship)])


    def test_backup_number_increments_and_timestamp_rejects_older_checkpoint(self):
        first = unlock_workspace_backup(self.backup, "synthetic backup secret")
        reopened = EncryptedMemoryStore(self.source.path, "synthetic storage secret")
        latest = unlock_workspace_backup(create_workspace_backup(reopened, "synthetic backup secret"),
                                         "synthetic backup secret")
        self.assertEqual((first.version, latest.version), (1, 2))
        self.assertLess(first.created_at, latest.created_at)
        from dataclasses import replace

        original_checkpoint = unlock_withdrawal_checkpoint(self.withdrawals, "synthetic withdrawal secret")
        checkpoint = replace(original_checkpoint, backup_id=latest.backup_id)
        target = self.open_store("dated-destination.sqlite3")
        before = target.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "predates"):
            apply_backup_withdrawals(latest, target, self.relationship, checkpoint)
        self.assertEqual(target.path.read_bytes(), before)

    def test_previous_backup_without_creation_time_cannot_restore(self):
        from implementation.mvp41_transfer_encryption import encrypt_transfer
        from mvp41_workspace_backup import LEGACY_BACKUP_PREFIX

        versioned = unlock_workspace_backup(self.backup, "synthetic backup secret")
        legacy = unlock_workspace_backup(
            encrypt_transfer(LEGACY_BACKUP_PREFIX + versioned.image, "synthetic backup secret"),
            "synthetic backup secret",
        )
        self.assertIsNone(legacy.created_at)
        target = self.open_store("legacy-dated-destination.sqlite3")
        with self.assertRaisesRegex(ValueError, "creation time is unknown"):
            apply_backup_withdrawals(
                legacy, target, self.relationship,
                unlock_withdrawal_checkpoint(self.withdrawals, "synthetic withdrawal secret"),
            )
        self.assertEqual(target.list_memory(self.relationship), [])


    def test_later_withdrawals_for_one_backup_cannot_restore_another_backup_from_same_source(self):
        second_file = create_workspace_backup(self.source, "synthetic backup secret")
        first = unlock_workspace_backup(self.backup, "synthetic backup secret")
        second = unlock_workspace_backup(second_file, "synthetic backup secret")
        self.assertNotEqual(first.backup_id, second.backup_id)
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        checkpoint = unlock_withdrawal_checkpoint(self.issue_withdrawals(self.source, self.backup),
                                                   "synthetic withdrawal secret")
        self.assertEqual(checkpoint.backup_id, first.backup_id)
        self.assertGreaterEqual(checkpoint.issued_at, second.created_at)
        target = self.open_store("matched-backup.sqlite3")
        before = target.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "different backup ID"):
            apply_backup_withdrawals(second, target, self.relationship, checkpoint)
        self.assertEqual(target.path.read_bytes(), before)
        apply_backup_withdrawals(first, target, self.relationship, checkpoint)
        with self.assertRaisesRegex(ValueError, "different backup ID"):
            restore_workspace_backup(second, target, self.relationship, checkpoint=checkpoint)
        restore_workspace_backup(first, target, self.relationship, checkpoint=checkpoint)
        self.assertNotIn(self.deleted, [row.proposal for row in target.list_memory(self.relationship)])

    def test_screen_creates_matching_pair_then_issues_later_withdrawal_separately(self):
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        uploads = {}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()
            def enter(label, value):
                next(w for w in app.text_input if w.label == label).set_value(value)

            def press(label):
                next(b for b in app.button if b.label == label).click().run()

            enter("Storage passphrase", "synthetic storage secret")
            press("Unlock synthetic memory")
            source = app.session_state.mvp41_workspace
            proposal = self.save(source, "synthetic-pair-id")
            enter("Backup passphrase", "synthetic backup secret")
            enter("Initial withdrawal file passphrase", "synthetic withdrawal secret")
            press("Prepare backup and initial withdrawal file")
            self.assertFalse(app.exception)
            bundle = app.session_state.mvp41_workspace_backup_bundle
            with ZipFile(io.BytesIO(bundle)) as archive:
                self.assertEqual(set(archive.namelist()), {BACKUP_FILENAME, WITHDRAWALS_FILENAME})
                raw_backup = archive.read(BACKUP_FILENAME)
                initial = unlock_withdrawal_checkpoint(archive.read(WITHDRAWALS_FILENAME),
                                                       "synthetic withdrawal secret")
            backup = unlock_workspace_backup(raw_backup, "synthetic backup secret")
            self.assertEqual(initial.backup_id, backup.backup_id)
            self.assertGreaterEqual(initial.issued_at, backup.created_at)
            self.assertEqual(initial.memory_ids, frozenset())
            source.delete(self.relationship, proposal.memory_id, expected_version=1)

            uploads["mvp41_withdrawal_target"] = raw_backup
            app.run()
            enter("Target backup passphrase", "synthetic backup secret")
            enter("Withdrawal file passphrase", "later synthetic secret")
            press("Prepare encrypted withdrawal file")
            later = unlock_withdrawal_checkpoint(app.session_state.mvp41_withdrawal_download,
                                                 "later synthetic secret")
            self.assertEqual(later.backup_id, backup.backup_id)
            self.assertGreater(later.version, initial.version)
            self.assertEqual(later.memory_ids, {proposal.memory_id})

            target = self.open_store("pair-target.sqlite3")
            apply_backup_withdrawals(backup, target, self.relationship, later)
            restore_workspace_backup(backup, target, self.relationship, checkpoint=later)
            self.assertEqual(target.list_memory(self.relationship), [])

    def test_bundle_failure_does_not_publish_or_advance_either_version(self):
        before = self.source.path.read_bytes()
        with self.assertRaises(ValueError):
            create_workspace_backup_bundle(self.source, self.relationship, "synthetic backup secret", "")
        self.assertEqual(self.source.path.read_bytes(), before)

    def test_zip_restore_screen_checks_both_members_and_can_apply_later_file(self):
        backup_secret, withdrawal_secret = "synthetic backup secret", "synthetic withdrawal secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        with ZipFile(io.BytesIO(bundle)) as archive:
            raw_backup = archive.read(BACKUP_FILENAME)
            raw_withdrawals = archive.read(WITHDRAWALS_FILENAME)
        second = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        with ZipFile(io.BytesIO(second)) as archive:
            incompatible = archive.read(WITHDRAWALS_FILENAME)

        def pack(withdrawals):
            output = io.BytesIO()
            with ZipFile(output, "w") as archive:
                archive.writestr(BACKUP_FILENAME, raw_backup)
                if withdrawals is not None:
                    archive.writestr(WITHDRAWALS_FILENAME, withdrawals)
            return output.getvalue()

        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        later = self.issue_withdrawals(self.source, raw_backup)
        uploads = {}
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()

            def enter(label, value):
                next(w for w in app.text_input if w.label == label).set_value(value)

            def press(label):
                next(b for b in app.button if b.label == label).click().run()

            enter("Storage passphrase", "synthetic storage secret")
            press("Unlock synthetic memory")
            target = app.session_state.mvp41_workspace

            def inspect(candidate):
                uploads["mvp41_backup_upload"] = candidate
                app.run()
                enter("Backup passphrase for restore", backup_secret)
                enter("Bundled withdrawal passphrase", withdrawal_secret)
                press("Inspect workspace backup")

            damaged = raw_withdrawals[:-1] + bytes([raw_withdrawals[-1] ^ 1])
            for candidate, error in (
                (pack(None), "exactly"),
                (pack(damaged), "authenticated"),
                (pack(incompatible), "different backup ID"),
            ):
                inspect(candidate)
                self.assertTrue(any(error in e.value for e in app.error))
                self.assertFalse(any(b.label == "Restore reviewed backup" for b in app.button))
                self.assertEqual(target.list_memory(self.relationship), [])

            inspect(bundle)
            self.assertTrue(any("ZIP verified" in caption.value for caption in app.caption))
            press("Apply bundled withdrawal file")
            self.assertFalse(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)

            uploads["mvp41_withdrawal_upload"] = later
            app.run()
            self.assertTrue(next(b for b in app.button if b.label == "Restore reviewed backup").disabled)
            enter("Withdrawal passphrase for restore", withdrawal_secret)
            press("Verify and apply withdrawal file")
            press("Restore reviewed backup")
            self.assertFalse(app.exception)
            self.assertEqual({record.proposal for record in target.list_memory(self.relationship)},
                             {self.active, self.revoked})

    def test_bundled_checkpoint_can_restore_without_separate_file(self):
        secret = "synthetic secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, secret, secret)
        backup, initial = unlock_workspace_bundle(bundle, secret, secret, self.relationship)
        target = self.open_store("bundle-only.sqlite3")
        apply_backup_withdrawals(backup, target, self.relationship, initial)
        restore_workspace_backup(backup, target, self.relationship, checkpoint=initial)
        self.assertEqual({r.proposal for r in target.list_memory(self.relationship)},
                         {self.active, self.revoked, self.deleted})

    def test_later_issue_screen_accepts_zip_and_rejects_bad_members(self):
        backup_secret, withdrawal_secret = "synthetic backup secret", "synthetic withdrawal secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        second = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        with ZipFile(io.BytesIO(bundle)) as archive:
            raw_backup = archive.read(BACKUP_FILENAME)
            raw_withdrawals = archive.read(WITHDRAWALS_FILENAME)
        with ZipFile(io.BytesIO(second)) as archive:
            incompatible = archive.read(WITHDRAWALS_FILENAME)

        def pack(withdrawals):
            output = io.BytesIO()
            with ZipFile(output, "w") as archive:
                archive.writestr(BACKUP_FILENAME, raw_backup)
                if withdrawals is not None:
                    archive.writestr(WITHDRAWALS_FILENAME, withdrawals)
            return output.getvalue()

        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        directory = self.home / ".relational-ai-mvp41-synthetic"
        directory.mkdir()
        app_path = directory / "sealed-history.sqlite3"
        app_path.write_bytes(self.source.path.read_bytes())
        uploads = {}
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()

            def enter(label, value):
                next(w for w in app.text_input if w.label == label).set_value(value)

            def press(label):
                next(b for b in app.button if b.label == label).click().run()

            enter("Storage passphrase", "synthetic storage secret")
            press("Unlock synthetic memory")

            def issue(candidate):
                uploads["mvp41_withdrawal_target"] = candidate
                app.run()
                enter("Target backup passphrase", backup_secret)
                enter("Target ZIP bundled withdrawal passphrase", withdrawal_secret)
                enter("Withdrawal file passphrase", "later synthetic secret")
                press("Prepare encrypted withdrawal file")

            damaged = raw_withdrawals[:-1] + bytes([raw_withdrawals[-1] ^ 1])
            before = app_path.read_bytes()
            for candidate, error in (
                (pack(None), "exactly"),
                (pack(damaged), "authenticated"),
                (pack(incompatible), "different backup ID"),
            ):
                issue(candidate)
                self.assertTrue(any(error in entry.value for entry in app.error))
                self.assertNotIn("mvp41_withdrawal_download", app.session_state)
                self.assertEqual(app_path.read_bytes(), before)

            issue(bundle)
            self.assertFalse(app.exception)
            self.assertTrue(any("Target ZIP verified" in entry.value for entry in app.success))
            later_blob = app.session_state.mvp41_withdrawal_download

        backup, initial = unlock_workspace_bundle(bundle, backup_secret, withdrawal_secret, self.relationship)
        later = unlock_withdrawal_checkpoint(later_blob, "later synthetic secret")
        self.assertEqual(later.backup_id, initial.backup_id)
        self.assertGreater(later.version, initial.version)
        target = self.open_store("zip-issue-restore.sqlite3")
        apply_backup_withdrawals(backup, target, self.relationship, later)
        restore_workspace_backup(backup, target, self.relationship, checkpoint=later)
        self.assertEqual({r.proposal for r in target.list_memory(self.relationship)},
                         {self.active, self.revoked})

    def test_update_zip_screen_keeps_backup_identical_and_restores_with_new_withdrawals(self):
        backup_secret, current_secret = "synthetic backup secret", "current synthetic secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, current_secret)
        with ZipFile(io.BytesIO(bundle)) as archive:
            original_backup = archive.read(BACKUP_FILENAME)
            original_withdrawals = archive.read(WITHDRAWALS_FILENAME)
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        later_secret = "new synthetic secret"
        later = self.issue_withdrawals(self.source, original_backup, later_secret)
        different_backup = create_workspace_backup(self.source, backup_secret)
        incompatible = self.issue_withdrawals(self.source, different_backup, later_secret)

        uploads = {"mvp41_bundle_update_original": bundle}
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()

            def enter(label, value):
                next(w for w in app.text_input if w.label == label).set_value(value)

            def press(label):
                next(b for b in app.button if b.label == label).click().run()

            enter("Storage passphrase", "synthetic storage secret")
            press("Unlock synthetic memory")

            next(w for w in app.radio if w.label == "Withdrawal update source").set_value(
                "Existing withdrawal file").run()

            def prepare(replacement, secret, action="Preview ZIP update"):
                uploads["mvp41_bundle_update_replacement"] = replacement
                app.run()
                enter("Backup passphrase for ZIP update", backup_secret)
                enter("Current bundled withdrawal passphrase", current_secret)
                enter("Newer withdrawal file passphrase", secret)
                press(action)

            prepare(incompatible, later_secret)
            self.assertTrue(any("different backup ID" in error.value for error in app.error))
            self.assertNotIn("mvp41_updated_bundle", app.session_state)
            prepare(original_withdrawals, current_secret)
            self.assertTrue(any("later withdrawal version" in error.value for error in app.error))
            self.assertNotIn("mvp41_updated_bundle", app.session_state)
            prepare(later, later_secret)
            self.assertNotIn("mvp41_updated_bundle", app.session_state)
            self.assertTrue(any("No approved ZIP updates" in c.value for c in app.caption))
            prepare(later, later_secret, "Approve and prepare updated ZIP")
            history = app.table[0].value.to_dict(orient="records")
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["Added withdrawal or deletion IDs"], self.deleted.memory_id)
            self.assertFalse(app.exception)
            self.assertTrue(any("Updated ZIP prepared" in ok.value for ok in app.success))
            updated = app.session_state.mvp41_updated_bundle[1]

        with ZipFile(io.BytesIO(updated)) as archive:
            self.assertEqual(archive.read(BACKUP_FILENAME), original_backup)
            self.assertEqual(archive.read(WITHDRAWALS_FILENAME), later)
        with self.assertRaisesRegex(ValueError, "later withdrawal version"):
            update_workspace_bundle(updated, original_withdrawals, self.relationship,
                                    backup_passphrase=backup_secret, bundled_passphrase=later_secret,
                                    later_passphrase=current_secret, store=self.source)

        backup, checkpoint = unlock_workspace_bundle(updated, backup_secret, later_secret, self.relationship)
        target = self.open_store("updated-zip.sqlite3")
        apply_backup_withdrawals(backup, target, self.relationship, checkpoint)
        restore_workspace_backup(backup, target, self.relationship, checkpoint=checkpoint)
        self.assertEqual({r.proposal for r in target.list_memory(self.relationship)},
                         {self.active, self.revoked})

    def test_refresh_zip_from_current_workspace_and_restore_without_extra_file(self):
        backup_secret, withdrawal_secret = "synthetic backup secret", "current withdrawal secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        backup, initial = unlock_workspace_bundle(bundle, backup_secret, withdrawal_secret, self.relationship)
        with ZipFile(io.BytesIO(bundle)) as archive:
            original_backup = archive.read(BACKUP_FILENAME)
            original_withdrawals = archive.read(WITHDRAWALS_FILENAME)
        second = create_workspace_backup_bundle(self.source, self.relationship, backup_secret, withdrawal_secret)
        with ZipFile(io.BytesIO(second)) as archive:
            wrong_id = archive.read(WITHDRAWALS_FILENAME)
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)

        def pack(withdrawals):
            output = io.BytesIO()
            with ZipFile(output, "w") as archive:
                archive.writestr(BACKUP_FILENAME, original_backup)
                if withdrawals is not None:
                    archive.writestr(WITHDRAWALS_FILENAME, withdrawals)
            return output.getvalue()

        directory = self.home / ".relational-ai-mvp41-synthetic"
        directory.mkdir()
        path = directory / "sealed-history.sqlite3"
        path.write_bytes(self.source.path.read_bytes())
        uploads = {}
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("pathlib.Path.home", return_value=self.home),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                    io.BytesIO(uploads[kw["key"]]) if kw.get("key") in uploads else None)):
            app = AppTest.from_file("mvp41_app.py").run()

            def enter(label, value):
                next(w for w in app.text_input if w.label == label).set_value(value)

            def press(label):
                next(b for b in app.button if b.label == label).click().run()

            enter("Storage passphrase", "synthetic storage secret")
            press("Unlock synthetic memory")

            def refresh(candidate, action="Preview ZIP update"):
                uploads["mvp41_bundle_update_original"] = candidate
                app.run()
                enter("Backup passphrase for ZIP update", backup_secret)
                enter("Current bundled withdrawal passphrase", withdrawal_secret)
                press(action)

            initial_store = path.read_bytes()
            modified = original_withdrawals[:-1] + bytes([original_withdrawals[-1] ^ 1])
            for invalid in (pack(None), pack(modified), pack(wrong_id)):
                refresh(invalid)
                self.assertTrue(app.error)
                self.assertNotIn("mvp41_updated_bundle", app.session_state)
                self.assertEqual(path.read_bytes(), initial_store)

            refresh(bundle)
            self.assertNotIn("mvp41_updated_bundle", app.session_state)
            self.assertEqual(path.read_bytes(), initial_store)
            self.assertIn(f"Backup ID: {backup.backup_id}", [item.value for item in app.text])
            self.assertTrue(any(item.value == self.deleted.memory_id for item in app.code))
            refresh(bundle, "Approve and prepare updated ZIP")
            self.assertFalse(app.exception)
            self.assertTrue(any("Updated ZIP prepared" in ok.value for ok in app.success))
            updated = app.session_state.mvp41_updated_bundle[1]

            initial_history = app.table[0].value.to_dict(orient="records")
            self.assertEqual(len(initial_history), 1)
            self.assertEqual(initial_history[0]["Backup ID"], backup.backup_id)
            self.assertEqual(initial_history[0]["Previous version"], initial.version)
            self.assertGreater(initial_history[0]["New version"], initial.version)
            self.assertEqual(initial_history[0]["Added withdrawal or deletion IDs"], self.deleted.memory_id)
            self.assertTrue(initial_history[0]["Updated (UTC)"].endswith("+00:00"))

            reopened_app = AppTest.from_file("mvp41_app.py").run()
            next(w for w in reopened_app.text_input if w.label == "Storage passphrase").set_value(
                "synthetic storage secret")
            next(b for b in reopened_app.button if b.label == "Unlock synthetic memory").click().run()
            self.assertEqual(reopened_app.table[0].value.to_dict(orient="records"), initial_history)

        with ZipFile(io.BytesIO(updated)) as archive:
            self.assertEqual(archive.read(BACKUP_FILENAME), original_backup)
        restored_backup, latest = unlock_workspace_bundle(updated, backup_secret, withdrawal_secret,
                                                           self.relationship)
        self.assertEqual(restored_backup.backup_id, backup.backup_id)
        self.assertGreater(latest.version, initial.version)
        self.assertIn(self.deleted.memory_id, latest.memory_ids)
        target = self.open_store("refreshed-restore.sqlite3")
        apply_backup_withdrawals(restored_backup, target, self.relationship, latest)
        restore_workspace_backup(restored_backup, target, self.relationship, checkpoint=latest)
        self.assertEqual({r.proposal for r in target.list_memory(self.relationship)},
                         {self.active, self.revoked})

    def test_no_change_or_changed_preview_does_not_issue_a_version(self):
        secret = "synthetic secret"
        bundle = create_workspace_backup_bundle(self.source, self.relationship, secret, secret)
        options = {"backup_passphrase": secret, "bundled_passphrase": secret}
        baseline = self.source.path.read_bytes()
        preview = preview_workspace_bundle_update(bundle, self.source, self.relationship, **options)
        self.assertEqual(preview.added_ids, frozenset())
        self.assertEqual(self.source.path.read_bytes(), baseline)
        with self.assertRaisesRegex(ValueError, "No new withdrawal"):
            refresh_workspace_bundle(bundle, self.source, self.relationship, reviewed=preview, **options)
        self.assertEqual(self.source.path.read_bytes(), baseline)
        with self.source._transaction() as db:
            self.assertEqual(read_zip_history(db), [])
        self.source.delete(self.relationship, self.deleted.memory_id, expected_version=1)
        preview = preview_workspace_bundle_update(bundle, self.source, self.relationship, **options)
        self.source.delete(self.relationship, self.revoked.memory_id, expected_version=1)
        baseline = self.source.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Preview and approve"):
            refresh_workspace_bundle(bundle, self.source, self.relationship, reviewed=preview, **options)
        self.assertEqual(self.source.path.read_bytes(), baseline)
