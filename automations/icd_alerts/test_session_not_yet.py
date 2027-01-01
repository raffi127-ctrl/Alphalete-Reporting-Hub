"""A slow OwnerVille page is not a lost session (2027-01-01, 8:44-9:33)."""
import unittest
from unittest import mock

from automations.icd_alerts import ov_read as OV
from automations.shared import ownerville_knocks as K

WELCOME = "https://v2.ownerville.com/index.cfm?p=1&rqst=ABC-123"


class Page:
    def __init__(self, lands=None, after=0, form=False, times_out=False):
        self.url, self.lands, self.after = "about:blank", lands, after
        self.form, self.times_out = form, times_out
        self.waits, self.gotos = 0, []

    def goto(self, url, **kw):
        self.gotos.append(url)
        self.url = url
        if self.lands and not self.after:
            self.url = self.lands
        if self.times_out:
            raise TimeoutError("25000ms")

    def wait_for_timeout(self, ms):
        self.waits += 1
        if self.lands and self.waits >= self.after:
            self.url = self.lands

    def evaluate(self, js):
        return self.form if "password" in js else ""


class Token(unittest.TestCase):
    def test_a_bounce_still_under_way_is_waited_for(self):
        p = Page(lands=WELCOME, after=6)
        self.assertEqual(K.capture_rqst(p), "ABC-123")
        self.assertEqual(len(p.gotos), 1)

    def test_a_page_that_timed_out_after_landing_still_counts(self):
        self.assertEqual(K.capture_rqst(Page(lands=WELCOME, times_out=True)), "ABC-123")

    def test_a_login_form_is_an_answer_and_is_not_waited_on(self):
        p = Page(form=True)
        self.assertIsNone(K.capture_rqst(p))
        self.assertEqual(p.waits, 0)

    def test_signed_out_ends(self):
        p = Page()
        self.assertIsNone(K.capture_rqst(p))
        self.assertLessEqual(p.waits, K.RQST_BOUNCE_MS // 500)


    def test_it_says_what_it_saw(self):
        K.capture_rqst(Page(times_out=True))
        self.assertEqual(len(K.LAST_ASK), 2)
        self.assertIn("TimeoutError", K.LAST_ASK[0])
        K.capture_rqst(Page(lands=WELCOME))
        self.assertEqual(K.LAST_ASK, [])


class Probe(unittest.TestCase):
    def _probe(self, tokens, held=""):
        page = mock.MagicMock()
        ctx = mock.MagicMock(pages=[page])
        with mock.patch.object(OV, "_context", return_value=ctx), \
                mock.patch.object(OV, "ov_hold_message", return_value=held), \
                mock.patch.object(K, "capture_rqst", side_effect=tokens) as c:
            got = OV._has_session(object(), log=lambda *_: None)
        ctx.close.assert_called_once()
        return got, c.call_count

    def test_live(self):
        self.assertEqual(self._probe(["t"]), (True, 1))

    def test_a_no_is_asked_twice(self):
        self.assertEqual(self._probe([None, "t"]), (True, 2))
        self.assertEqual(self._probe([None, None]), (False, 2))

    def test_once_while_held(self):
        self.assertEqual(self._probe([None], held="wait"), (False, 1))


class AfterAStall(unittest.TestCase):
    def _session(self, tokens):
        with mock.patch.object(K, "capture_rqst", side_effect=tokens), \
                mock.patch.object(OV.C, "ownerville_creds",
                                  return_value={"username": "u", "password": "p"}), \
                mock.patch.object(OV, "ov_hold_message", return_value=""), \
                mock.patch.object(OV, "_refused_when_typed", return_value=False), \
                mock.patch.object(OV, "_note_unsent") as note, \
                mock.patch.object(OV, "clear_ov_hold") as clear, \
                mock.patch.object(K, "login", side_effect=K.SecurityCheckPending("x")):
            try:
                return OV._session(mock.MagicMock(), log=lambda *_: None), note, clear
            except OV.KnocksProblem as e:
                return e, note, clear

    def test_a_session_that_is_there_is_used(self):
        got, note, clear = self._session([None, "tok"])
        self.assertEqual(got, "tok")
        clear.assert_called_once()

    def test_no_session_waits_the_hour_as_before(self):
        got, note, _ = self._session([None, None])
        self.assertIn("security check did not finish", str(got))
        note.assert_called_once()


if __name__ == "__main__":
    unittest.main()
