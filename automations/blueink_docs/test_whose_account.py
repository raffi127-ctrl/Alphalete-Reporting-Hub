"""Which Blue Ink account the person at an office Mac is told to sign in as.

Naming Alphalete's on an ICD's machine would send their new starts our
contract bundle, so an enrolled machine is told "your own". Alphalete's own
office is enrolled like any other now, and there the refusal names nothing --
the account they want is the one it declines to print.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.blueink_docs import session as S
from automations.icd_alerts import config as C

ALPHALETE = "alphaletemarketing@gmail.com"


class WhoseAccount(unittest.TestCase):

    def _on_box(self, office_key):
        return (mock.patch.object(C, "install", return_value={"x": 1}),
                mock.patch.object(C, "enrollments",
                                  return_value=[{"office_key": office_key}]))

    def test_an_icd_is_told_to_use_their_own(self):
        a, b = self._on_box("figspire")
        with a, b:
            self.assertEqual("", S.whose_account())

    def test_alphaletes_own_office_is_named(self):
        for key in ("raf", "RAF", "alphalete"):
            a, b = self._on_box(key)
            with a, b:
                self.assertEqual(ALPHALETE, S.whose_account(),
                                 "office_key %r" % key)

    def test_a_machine_of_ours_is_named(self):
        with mock.patch.object(C, "install", return_value=None):
            self.assertEqual(ALPHALETE, S.whose_account())

    def test_an_unreadable_enrolment_falls_back_to_their_own(self):
        """Not to ours: naming Alphalete's on an office we cannot identify is
        the mistake this whole function exists to prevent."""
        with mock.patch.object(C, "install", return_value={"x": 1}), \
             mock.patch.object(C, "enrollments", side_effect=OSError("gone")):
            self.assertEqual("", S.whose_account())


if __name__ == "__main__":
    unittest.main()
