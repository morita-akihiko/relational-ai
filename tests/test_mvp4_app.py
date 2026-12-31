import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from implementation.relational_continuity import ASK_FIRST

APP = str(Path(__file__).resolve().parents[1] / "mvp4_app.py")


class MVP4AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.dict(os.environ, {"MVP4_LOCAL_SYNTHETIC": "1",
                                        "MVP4_DB_PATH": str(Path(self.tmp.name)/"test.sqlite3")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def button(self, app, label):
        return next(b for b in app.button if b.label == label)

    def checkbox(self, app, label):
        return next(b for b in app.checkbox if b.label == label)

    def test_disabled_mode_does_not_create_database(self):
        with patch.dict(os.environ, {"MVP4_LOCAL_SYNTHETIC": "0"}):
            app = AppTest.from_file(APP, default_timeout=15).run()
        self.assertFalse(list(app.exception))
        self.assertFalse(Path(os.environ["MVP4_DB_PATH"]).exists())

    def test_user_saves_then_new_session_applies_and_withdraws(self):
        app = AppTest.from_file(APP, default_timeout=15).run()
        self.button(app, "Create new relationship").click().run()
        self.button(app, "Start new session").click().run()
        self.assertFalse(list(app.exception))
        c = app.session_state["mvp4_controller"]
        baseline = c.session.session_id
        self.button(app, "Respond").click().run()
        response0 = app.session_state["mvp4_controller"].last_result.response
        self.checkbox(app, "I confirm this exact agreement and scope for later sessions").check()
        self.button(app, "Confirm and save memory").click().run()
        self.assertFalse(list(app.exception))
        self.assertEqual(app.session_state["mvp4_controller"].governance.review()[0].proposal.content, ASK_FIRST)
        self.button(app, "Start new session").click().run()
        self.assertNotEqual(app.session_state["mvp4_controller"].session.session_id, baseline)
        self.button(app, "Respond").click().run()
        self.assertNotEqual(app.session_state["mvp4_controller"].last_result.response, response0)
        self.checkbox(app, "I confirm withdrawal").check()
        self.button(app, "Withdraw memory").click().run()
        self.assertFalse(list(app.exception))
        self.assertEqual(app.session_state["mvp4_controller"].governance.review(), [])
        # A fresh browser session also exercises the persistent withdrawal. In
        # Streamlit 1.36 AppTest, a removed dynamic form can leave stale widget
        # handles in the test tree; do not send those handles on a later run.
        app = AppTest.from_file(APP, default_timeout=15).run()
        self.button(app, "Start new session").click().run()
        self.button(app, "Respond").click().run()
        self.assertEqual(app.session_state["mvp4_controller"].last_result.response, response0)
        self.button(app, "Prepare history export").click().run()
        self.assertFalse(list(app.exception))
        self.assertTrue(app.session_state["mvp4_export"][1])
        self.button(app, "End session").click().run()
        self.assertTrue(app.session_state["mvp4_controller"].session.ended)
        self.assertEqual(self.button(app, "Prepare history export").label, "Prepare history export")
        self.assertFalse(list(app.exception))
