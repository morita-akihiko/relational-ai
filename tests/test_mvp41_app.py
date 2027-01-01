import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class InteractiveContinuityAppTest(unittest.TestCase):
    def setUp(self):
        self.synthetic_home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("pathlib.Path.home", return_value=self.synthetic_home))

    def open_app(self):
        return AppTest.from_file("mvp41_app.py").run()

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
