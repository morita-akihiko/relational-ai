import os
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class InteractiveContinuityAppTest(unittest.TestCase):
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
                self.addCleanup(app.session_state.mvp41_workspace[0].cleanup)
                second = app.session_state.mvp41_controller
                self.assertNotEqual(first.session.session_id, second.session.session_id)
                self.assertTrue(second.unresolved)
                self.assertEqual(second.last_result.decision.selected, "repair")
