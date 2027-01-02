import unittest
from unittest.mock import patch

from implementation.mvp41_windows_auth import (
    WindowsAuthenticationError, _require_owner_sid, confirm_windows_owner,
)


class WindowsAuthenticationBoundaryTest(unittest.TestCase):
    def test_different_windows_token_sid_is_rejected(self):
        with self.assertRaises(WindowsAuthenticationError):
            _require_owner_sid("S-1-5-21-1000", "S-1-5-21-2000")
        self.assertEqual(_require_owner_sid("S-1-5-21-1000", "S-1-5-21-1000"), "S-1-5-21-1000")

    def test_non_windows_does_not_prompt_or_authenticate(self):
        with (patch("implementation.mvp41_windows_auth.sys.platform", "linux"),
              patch("implementation.mvp41_windows_auth._prompt_and_log_on") as native):
            with self.assertRaises(WindowsAuthenticationError):
                confirm_windows_owner()
        native.assert_not_called()
