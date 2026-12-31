import concurrent.futures
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from mvp4_public_demo import ACTIONS, run_exercise

APP = str(Path(__file__).resolve().parents[1] / "pages" / "2_MVP4.py")


class PublicDemoTests(unittest.TestCase):
    def test_all_four_sessions_and_matched_control(self):
        rows = run_exercise(4)
        self.assertEqual(len(rows), 5)
        self.assertNotEqual(rows[2].response, rows[0].response)
        self.assertNotEqual(rows[3].response, rows[2].response)
        self.assertEqual(rows[4].response, rows[0].response)
        self.assertEqual(rows[4].trace, ())
        self.assertEqual({u[1] for u in rows[2].trace if u[2] == "applied"}, {1})
        self.assertEqual({u[1] for u in rows[3].trace if u[2] == "applied"}, {2})
        self.assertEqual(rows[2].selected_action, rows[0].selected_action)
        self.assertEqual(rows[3].selected_action, rows[0].selected_action)

    def test_invalid_stage_rejected(self):
        for bad in (-1, 5, True, "4", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run_exercise(bad)

    def test_temp_database_cleanup_and_no_local_store(self):
        original = tempfile.TemporaryDirectory
        created = []
        with original() as local:
            private_path = Path(local) / "private-history.sqlite3"
            private_path.write_bytes(b"synthetic sentinel")
            def tracked(*args, **kwargs):
                obj = original(*args, **kwargs)
                created.append(Path(obj.name))
                return obj
            with patch.dict(os.environ, {"MVP4_DB_PATH": str(private_path),
                                         "MVP4_LOCAL_SYNTHETIC": "1"}), \
                 patch("mvp4_public_demo.tempfile.TemporaryDirectory", side_effect=tracked):
                run_exercise(4)
                self.assertEqual(private_path.read_bytes(), b"synthetic sentinel")
                self.assertTrue(created)
                self.assertTrue(all(not p.exists() for p in created))
                with patch("mvp4_public_demo.RelationalContinuity.respond", side_effect=RuntimeError("failure")):
                    with self.assertRaises(RuntimeError):
                        run_exercise(4)
                self.assertTrue(all(not p.exists() for p in created))

    def test_two_concurrent_exercises_are_isolated(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(run_exercise, (4, 4)))
        self.assertEqual(first[-1].response, second[-1].response)
        first_ids = {u[0] for row in first for u in row.trace}
        second_ids = {u[0] for row in second for u in row.trace}
        self.assertTrue(first_ids)
        self.assertTrue(first_ids.isdisjoint(second_ids))

    def test_public_page_has_no_user_data_inputs_and_full_flow(self):
        app = AppTest.from_file(APP, default_timeout=15).run()
        self.assertFalse(list(app.exception))
        self.assertFalse(list(app.text_input))
        self.assertFalse(list(app.text_area))
        for action in ACTIONS:
            next(b for b in app.button if b.label == action).click().run()
            self.assertFalse(list(app.exception))
            self.assertFalse(list(app.text_input))
            self.assertFalse(list(app.text_area))
        self.assertEqual(app.session_state["mvp4_public_stage"], 4)
        self.assertTrue(any("withdrawal restores the control response" in x.value for x in app.success))
        next(b for b in app.button if b.label == "Reset exercise").click().run()
        self.assertEqual(app.session_state["mvp4_public_stage"], 0)

    def test_separate_browser_session_starts_at_control(self):
        first = AppTest.from_file(APP, default_timeout=15).run()
        next(b for b in first.button if b.label == ACTIONS[0]).click().run()
        second = AppTest.from_file(APP, default_timeout=15).run()
        self.assertEqual(first.session_state["mvp4_public_stage"], 1)
        self.assertEqual(second.session_state["mvp4_public_stage"], 0)
