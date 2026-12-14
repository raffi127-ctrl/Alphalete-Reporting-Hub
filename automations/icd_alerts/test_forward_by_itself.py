"""Lucy opens the Gmail window by herself when only the filter is missing.

Dana, 2026-12-14: Gmail had confirmed our address on 12/9 and the filter was
never saved, so no code reached Lucy -- and every window she opened by herself
was the SaraPlus one, which asks for the code the filter would have brought.
"""
import unittest
from unittest import mock

from automations.icd_alerts import autoprompt as A
from automations.icd_alerts import code_forward as CF
from automations.icd_alerts import gmail_browser as GB
from automations.icd_alerts import relay as R
from automations.icd_alerts import sara_code as SC
from automations.icd_alerts import sara_read as SR

quiet = lambda *_: None  # noqa: E731


class WhichWindowTest(unittest.TestCase):
    def _offered(self, only_filter):
        with mock.patch.object(CF, "only_filter_missing", **only_filter), \
             mock.patch.object(A, "offer", return_value=True) as offer:
            A.offer_saraplus("dana", log=quiet)
        offer.assert_called_once()
        return offer.call_args

    def test_only_the_filter_missing_opens_gmail(self):
        call = self._offered({"return_value": True})
        self.assertEqual(call[0][0], "saraplus_forward")
        self.assertEqual(call[1]["extra"], ["--office", "dana"])

    def test_everyone_else_keeps_the_saraplus_window(self):
        self.assertEqual(self._offered({"return_value": False})[0][0], "saraplus")

    def test_cannot_tell_keeps_the_saraplus_window(self):
        self.assertEqual(self._offered({"side_effect": OSError("x")})[0][0], "saraplus")

    def test_the_fallback_after_a_failed_code_uses_it(self):
        with mock.patch.object(R, "report_fault"), \
             mock.patch.object(A, "offer_saraplus") as offer:
            SC._fall_back("no code", "dana", log=quiet)
        self.assertEqual(offer.call_args[0][0], "dana")


class OnlyFilterMissingTest(unittest.TestCase):
    def _ask(self, marked=False, confirmed=True, working=False, login="a@gmail.com"):
        with mock.patch.object(CF, "already_set_up", return_value=marked), \
             mock.patch.object(CF, "_lucy_clicks", return_value=True), \
             mock.patch.object(CF, "_login_email", return_value=login), \
             mock.patch.object(R, "forward_confirmed", return_value=confirmed), \
             mock.patch.object(R, "forward_working", return_value=working):
            return CF.only_filter_missing("dana")

    def test_cases(self):
        self.assertTrue(self._ask())
        self.assertFalse(self._ask(marked=True))
        self.assertFalse(self._ask(confirmed=False))
        self.assertFalse(self._ask(working=True))
        self.assertFalse(self._ask(login=""))


class ByItselfTest(unittest.TestCase):
    def _run(self, made, held=True):
        ask = mock.Mock()
        with mock.patch.object(CF, "only_filter_missing", return_value=True), \
             mock.patch.object(CF, "_login_email", return_value="a@gmail.com"), \
             mock.patch.object(CF, "_mark") as mark, \
             mock.patch.object(CF, "_step"), \
             mock.patch.object(GB, "make_filter", return_value=made), \
             mock.patch.object(R, "report_fault") as fault, \
             mock.patch.object(SR, "SARA_HOLD_PATH", mock.Mock(exists=lambda: held)), \
             mock.patch.object(SC, "launch") as launch:
            rc = CF.by_itself("dana", say=quiet, ask=ask)
        return rc, ask, mark, fault, launch

    def test_made_marks_and_asks_for_a_code_at_once(self):
        rc, ask, mark, fault, launch = self._run(GB.MADE)
        self.assertEqual(rc, 0)
        mark.assert_called_once()
        self.assertEqual(launch.call_args[0][0], "dana")
        ask.message.assert_called_once_with(CF.ALL_SET)

    def test_no_wall_up_no_extra_sign_in(self):
        self._run(GB.MADE, held=False)[4].assert_not_called()

    def test_nobody_signed_in_leaves_no_box_and_no_fault(self):
        rc, ask, mark, fault, launch = self._run(GB.NO_SIGNIN)
        self.assertEqual(rc, 1)
        for m in (ask.message, mark, fault, launch):
            m.assert_not_called()

    def test_gmail_looked_different_is_ours(self):
        self._run(GB.STUCK)[3].assert_called_once()


if __name__ == "__main__":
    unittest.main()
