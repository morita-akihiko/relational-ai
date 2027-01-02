import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class InteractiveContinuityAppTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("implementation.mvp41_windows_auth.confirm_windows_owner",
                                return_value="S-1-5-21-1000"))
        self.synthetic_home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=self.synthetic_home))

    def open_app(self):
        app = AppTest.from_file("mvp41_app.py").run()
        if not app.error:
            next(w for w in app.text_input if w.label == "Storage passphrase").set_value("synthetic-storage-secret")
            next(b for b in app.button if b.label == "Unlock synthetic memory").click().run()
        return app

    def test_startup_requires_explicit_synthetic_loopback(self):
        with patch.dict(os.environ, {"MVP41_LOCAL_SYNTHETIC": "1"}):
            app = self.open_app()
        self.assertTrue(app.error)
        self.assertNotIn("mvp41_workspace", app.session_state)

    def test_dialogue_reuses_session_and_carries_open_repair(self):
        with patch.dict(os.environ, {"MVP41_LOCAL_SYNTHETIC": "1"}):
            with patch("streamlit.get_option", return_value="127.0.0.1"):
                app = self.open_app()
                app.chat_input[0].set_value("I am considering a fictional role.").run()
                first = app.session_state.mvp41_controller
                app.chat_input[0].set_value("What should I consider?").run()
                self.assertEqual(len(app.session_state.mvp41_turns), 2)
                self.assertIs(app.session_state.mvp41_controller, first)
                next(b for b in app.button if b.label == "I felt steered").click().run()
                next(b for b in app.button if b.label == "Start a new dialogue session").click().run()
                app.chat_input[0].set_value("A new fictional situation.").run()
                self.assertFalse(app.exception)
                second = app.session_state.mvp41_controller
                self.assertNotEqual(first.session.session_id, second.session.session_id)
                self.assertTrue(second.unresolved)
                self.assertEqual(second.last_result.decision.selected, "repair")

    @patch("implementation.mvp41_dialogue.OpenAI")
    def test_model_opt_in_and_repair_at_chat_entry_point(self, client):
        from types import SimpleNamespace

        client.return_value.responses.create.return_value = SimpleNamespace(
            output_text='{"action":"clarify_goal","reflection":"A fictional choice.",'
                        '"question":"What matters most?"}',
        )
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "1",
                    "OPENAI_API_KEY": "test-key"}
        with patch.dict(os.environ, settings), patch("streamlit.get_option", return_value="127.0.0.1"):
            app = self.open_app()
            app.chat_input[0].set_value("A fictional role").run()
            client.assert_not_called()
            self.assertEqual(app.metric[0].label, "API call attempts")
            self.assertEqual(app.metric[0].value, "0")
            app.checkbox[0].check().run()
            app.chat_input[0].set_value("Fictional priorities").run()
            create = client.return_value.responses.create
            self.assertEqual(create.call_count, 1)
            self.assertEqual(app.metric[0].value, "1")
            self.assertIn("What matters most?", app.session_state.mvp41_turns[-1][1].response)
            next(b for b in app.button if b.label == "I felt steered").click().run()
            app.chat_input[0].set_value("Please choose for me.").run()
            self.assertFalse(app.exception)
            self.assertEqual(create.call_count, 1)
            self.assertEqual(app.metric[0].value, "1")
            self.assertEqual(app.session_state.mvp41_turns[-1][1].decision.selected, "repair")
            next(b for b in app.button if b.label == "Start a new dialogue session").click().run()
            self.assertEqual(app.metric[0].value, "1")

    def test_confirmed_memory_applies_after_reopen_and_withdrawal_survives(self):
        with patch.dict(os.environ, {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}):
            with patch("streamlit.get_option", return_value="127.0.0.1"):
                first = self.open_app()
                first.chat_input[0].set_value("A first fictional choice.").run()
                save = next(b for b in first.button if b.label == "Confirm and save memory")
                save.click().run()
                self.assertEqual(first.session_state.mvp41_controller.governance.review(), [])
                next(c for c in first.checkbox if c.label.startswith("I confirm this exact")).check()
                next(b for b in first.button if b.label == "Confirm and save memory").click().run()
                self.assertEqual(len(first.session_state.mvp41_controller.governance.review()), 1)

                locked = AppTest.from_file("mvp41_app.py").run()
                next(w for w in locked.text_input if w.label == "Storage passphrase").set_value("wrong secret")
                next(b for b in locked.button if b.label == "Unlock synthetic memory").click().run()
                self.assertTrue(locked.error)
                self.assertNotIn("mvp41_workspace", locked.session_state)
                self.assertFalse(locked.chat_input)

                reopened = self.open_app()
                self.assertEqual(reopened.session_state.mvp41_turns, [])
                self.assertIsNot(reopened.session_state.mvp41_workspace,
                                 first.session_state.mvp41_workspace)
                reopened.chat_input[0].set_value("A second fictional choice.").run()
                result = reopened.session_state.mvp41_turns[-1][1]
                self.assertIn("As agreed", result.response)
                self.assertTrue(any(use.disposition.value == "applied" for use in result.uses))
                next(c for c in reopened.checkbox if c.label == "Keep withdrawn content as history").check()
                next(c for c in reopened.checkbox if c.label == "I confirm withdrawal").check()
                next(b for b in reopened.button if b.label == "Withdraw memory").click().run()

                final = self.open_app()
                final.chat_input[0].set_value("A third fictional choice.").run()
                self.assertFalse(final.exception)
                result = final.session_state.mvp41_turns[-1][1]
                self.assertNotIn("As agreed", result.response)
                self.assertEqual(result.uses, ())
                records = final.session_state.mvp41_controller.governance.review()
                self.assertEqual([m.status.value for m in records], ["revoked"])

    def test_synthetic_import_requires_item_approval_and_is_idempotent(self):
        from mvp41_synthetic_import import EXCERPTS

        with patch.dict(os.environ, {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}):
            with patch("streamlit.get_option", return_value="127.0.0.1"):
                app = self.open_app()
                displayed = [item.value for item in app.text]
                self.assertIn(EXCERPTS[0].excerpt, displayed)

                def press(label):
                    next(b for b in app.button if b.label == label).click().run()

                store = app.session_state.mvp41_workspace
                relationship_id = store.list_relationships()[0].relationship_id
                press("Preview edited memory")
                self.assertEqual(store.list_memory(relationship_id), [])
                for _ in range(2):
                    press("Approve and import preview")
                records = store.list_memory(relationship_id)
                self.assertEqual([r.proposal.content for r in records], [EXCERPTS[0].memory])
                self.assertEqual(records[0].proposal.source_session_id, EXCERPTS[0].reference)
                self.assertEqual(len(store.list_events(relationship_id)), 1)
                self.assertNotIn(EXCERPTS[0].excerpt, str(store.export_snapshot(relationship_id)))

                self.assertTrue(store.revoke(relationship_id, EXCERPTS[0].reference,
                                             expected_version=1, retain_history=False,
                                             source_session_id="synthetic-test"))
                press("Approve and import preview")
                self.assertFalse(app.exception)
                self.assertEqual(store.list_memory(relationship_id), [])

    def test_local_file_import_saves_edited_project_and_expiry(self):
        import io
        import json
        from datetime import datetime, timezone

        from implementation.relational_continuity import ASK_FIRST

        raw = json.dumps({
            "format": "mvp41-synthetic-v1", "synthetic": True,
            "items": [
                {"reference": "fiction-01", "excerpt": "A fictional excerpt.",
                 "memory": "A proposed fictional agreement.", "category": "shared_agreement"},
                {"reference": "fiction-02", "excerpt": "Another fictional excerpt.",
                 "memory": "An unapproved fictional agreement.", "category": "shared_agreement"},
            ],
        }).encode()
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("streamlit.file_uploader", return_value=io.BytesIO(raw))):
            app = self.open_app()
            app.radio[0].set_value("Local synthetic JSON").run()
            self.assertIn("A fictional excerpt.", [item.value for item in app.text])
            next(w for w in app.text_area if w.label == "Memory text").set_value(ASK_FIRST)
            next(w for w in app.selectbox if w.label == "Scope").set_value("project")
            next(w for w in app.text_input if w.label.startswith("Project ID")).set_value("lighthouse")
            next(w for w in app.text_input if w.label.startswith("Expiry date")).set_value("2099-01-01")
            next(b for b in app.button if b.label == "Preview edited memory").click().run()
            self.assertIn(f"Memory to approve: {ASK_FIRST}", [item.value for item in app.text])
            self.assertIn("Scope: project · lighthouse", [item.value for item in app.text])
            self.assertIn("Expires: 2099-01-01 00:00:00+00:00", [item.value for item in app.text])
            store = app.session_state.mvp41_workspace
            relationship = store.list_relationships()[0]
            self.assertEqual(store.list_memory(relationship.relationship_id), [])
            next(b for b in app.button if b.label == "Approve and import preview").click().run()

            self.assertFalse(app.exception)
            records = store.list_memory(relationship.relationship_id)
            self.assertEqual(len(records), 1)
            proposal = records[0].proposal
            self.assertEqual(proposal.content, ASK_FIRST)
            self.assertEqual(proposal.source_session_id, "synthetic-file:fiction-01")
            self.assertEqual(proposal.scope_id, "lighthouse")
            self.assertEqual(proposal.expires_at, datetime(2099, 1, 1, tzinfo=timezone.utc))

            app.chat_input[0].set_value("An unrelated fictional choice.").run()
            self.assertEqual(app.session_state.mvp41_turns[-1][1].uses, ())
            next(b for b in app.button if b.label == "Start a new dialogue session").click().run()
            next(w for w in app.text_input if w.label.startswith("Dialogue project")).set_value("lighthouse")
            app.chat_input[0].set_value("A fictional lighthouse choice.").run()
            self.assertIn("As agreed", app.session_state.mvp41_turns[-1][1].response)

    def test_local_file_requires_synthetic_marker_and_unique_references(self):
        import json

        from mvp41_synthetic_import import parse_synthetic_file

        item = {"reference": "fiction", "excerpt": "Fictional excerpt.",
                "memory": "Fictional memory.", "category": "turning_point"}
        payload = {"format": "mvp41-synthetic-v1", "synthetic": False, "items": [item]}
        with self.assertRaises(ValueError):
            parse_synthetic_file(json.dumps(payload).encode())
        payload.update(synthetic=True, items=[item, item])
        with self.assertRaises(ValueError):
            parse_synthetic_file(json.dumps(payload).encode())

    def test_windows_denial_never_opens_even_a_new_store(self):
        from implementation.mvp41_windows_auth import WindowsAuthenticationError

        with (patch.dict(os.environ, {"MVP41_LOCAL_SYNTHETIC": "1"}),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("implementation.mvp41_windows_auth.confirm_windows_owner",
                    side_effect=WindowsAuthenticationError("Windows verification was cancelled."))):
            app = self.open_app()
            self.assertTrue(app.error)
            self.assertNotIn("mvp41_workspace", app.session_state)
            self.assertFalse(app.chat_input)
            self.assertFalse((self.synthetic_home / ".relational-ai-mvp41-synthetic").exists())

    def test_manual_lock_drops_decrypted_state_and_requires_another_windows_check(self):
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("implementation.mvp41_windows_auth.confirm_windows_owner",
                    return_value="S-1-5-21-1000") as authenticate):
            app = self.open_app()
            app.chat_input[0].set_value("An imaginary decision.").run()
            app.session_state.mvp41_restore_preview = ("synthetic preview",)
            self.assertEqual(authenticate.call_count, 1)
            next(b for b in app.button if b.label == "Lock workspace").click().run()
            self.assertFalse(app.chat_input)
            for key in ("mvp41_workspace", "mvp41_turns", "mvp41_controller", "mvp41_restore_preview"):
                self.assertNotIn(key, app.session_state)
            next(w for w in app.text_input if w.label == "Storage passphrase").set_value("synthetic-storage-secret")
            next(b for b in app.button if b.label == "Unlock synthetic memory").click().run()
            self.assertEqual(authenticate.call_count, 2)
            self.assertEqual(app.session_state.mvp41_turns, [])

    def test_idle_timeout_blocks_a_pending_turn(self):
        from implementation.mvp41_session_lock import IDLE_SECONDS

        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings),
              patch("streamlit.get_option", return_value="127.0.0.1"),
              patch("implementation.mvp41_session_lock.monotonic", return_value=10.0) as clock):
            app = self.open_app()
            app.chat_input[0].set_value("An imaginary decision.").run()
            controller = app.session_state.mvp41_controller
            clock.return_value += IDLE_SECONDS
            app.chat_input[0].set_value("This pending turn must not be processed.").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.chat_input)
            self.assertNotIn("mvp41_workspace", app.session_state)
            self.assertEqual(controller.session.goal.text, "An imaginary decision.")

    def test_registered_store_rejects_a_different_verified_windows_account(self):
        settings = {"MVP41_LOCAL_SYNTHETIC": "1", "MVP41_ENABLE_LLM": "0"}
        with (patch.dict(os.environ, settings), patch("streamlit.get_option", return_value="127.0.0.1")):
            first = self.open_app()
            path = first.session_state.mvp41_workspace.path
            original = path.read_bytes()
            with patch("implementation.mvp41_windows_auth.confirm_windows_owner", return_value="S-1-5-21-2000"):
                denied = self.open_app()
            self.assertTrue(denied.error)
            self.assertNotIn("mvp41_workspace", denied.session_state)
            self.assertEqual(path.read_bytes(), original)
