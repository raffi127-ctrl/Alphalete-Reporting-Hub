"""A login stuck on SaraPlus's own form asks for the password at every office,
from the 5th hang in a row. Before that it may be SaraPlus that is down."""
import datetime as dt
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import (autoprompt as AP, dialogs, run as RUN,
                                    sara_read as SR)

FORM = "https://www.saraplus.com/e/(S(abc))/servicepages/login.aspx"
HOME = "https://ui.saraplus.com/"


class _Timeout(Exception):
    pass


_Timeout.__name__ = "TimeoutError"


class _Page:
    def __init__(self, url):
        self.url = url

    def evaluate(self, js):
        return self.url if "location.href" in js else "Email: password:"


def _stuck(url, hangs=5):
    """The AccountProblem the Nth hang in a row raises on this page."""
    last = None
    def login(*a, **k):
        raise _Timeout("Timeout 30000ms exceeded.")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        with mock.patch.object(SR, "LOGIN_TIMEOUTS_PATH", d / "t.txt"), \
                mock.patch.object(SR, "SESSION_PATH", d / "s.txt"), \
                mock.patch.object(SR.C, "SARA_STOP_PATH", d / "stop.json"), \
                mock.patch.object(SR.C, "creds",
                                  lambda: {"email": "e", "password": "p"}), \
                mock.patch.object(SR.S, "_login", login), \
                mock.patch("automations.icd_alerts.relay.report_fault"):
            for _ in range(hangs):
                try:
                    SR._sign_in_raw(_Page(url), log=lambda *a: None)
                except SR.AccountProblem as e:
                    last = e
                except _Timeout:
                    pass
    return last


def _offered(problem, key):
    """What cmd_once puts on the screen for this problem at this office."""
    offers = []
    with mock.patch.object(SR.C, "enrollments", lambda: [{"office_key": key}]), \
            mock.patch.object(RUN.sara_read, "sara_held_until", lambda: None), \
            mock.patch.object(RUN.sara_read, "hold_sara"), \
            mock.patch.object(RUN.sara_read, "session_evidence", lambda: ""), \
            mock.patch.object(RUN.sara_read, "read_day", side_effect=problem), \
            mock.patch.object(RUN, "_report"), \
            mock.patch.object(AP, "offer",
                              lambda s, **k: offers.append((s, k))):
        RUN.cmd_once(True, True, dt.date(2026, 12, 29))
    return offers


class WhereItHung(unittest.TestCase):
    def test_on_the_login_form(self):
        self.assertTrue(_stuck(FORM).stuck_on_login)

    def test_on_the_home_page_it_is_not_the_password(self):
        self.assertFalse(_stuck(HOME).stuck_on_login)


class WhatOpens(unittest.TestCase):
    def test_every_office_gets_the_password_box(self):
        for key in ("kash", "jairo15", "jose", "drew"):
            (system, kw), = _offered(_stuck(FORM), key)
            self.assertEqual(system, "saraplus_password")
            self.assertEqual(kw["cooldown_minutes"], 720)

    def test_a_saraplus_outage_does_not_ask_for_a_password(self):
        """12/14 and 12/24: a dozen offices hung 3 or 4 times, then cleared."""
        for hangs in (3, 4):
            (system, _), = _offered(_stuck(FORM, hangs), "drew")
            self.assertEqual(system, "saraplus")

    def test_a_refused_or_forced_password_asks_at_once(self):
        for text in ("SaraPlus did not accept that email and password.",
                     "SaraPlus is asking for a NEW password on this account"):
            (system, _), = _offered(SR.AccountProblem(text), "drew")
            self.assertEqual(system, "saraplus_password")

    def test_a_home_page_hang_keeps_the_window_at_kash(self):
        (system, _), = _offered(_stuck(HOME), "kash")
        self.assertEqual(system, "saraplus")


class WhatTheDmSays(unittest.TestCase):
    def _said(self, key, system="saraplus_stuck"):
        from automations.icd_alerts import post as P
        said = []
        P.ask_office_to_sign_in(key, "11:33", system=system,
                                force=True, log=said.append)
        return said[-1]

    def test_every_password_ask_says_the_box_opens_by_itself(self):
        for system in ("saraplus_stuck", "saraplus_password",
                       "saraplus_new_password"):
            self.assertIn("a box opens by itself", self._said("drew", system))

    def test_a_forced_change_is_set_in_saraplus_first(self):
        text = self._said("drew", "saraplus_new_password")
        self.assertLess(text.index("1. Set the new password in SaraPlus"),
                        text.index("2. Use that computer"))


class TheCooldown(unittest.TestCase):
    def test_an_hour_later_waits_and_the_next_day_asks(self):
        now = dt.datetime(2026, 12, 29, 11, 0)
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "stamp"
            p.write_text((now - dt.timedelta(hours=1)).isoformat())
            with mock.patch.object(AP, "_stamp_path", lambda s: p):
                self.assertTrue(AP.recently_offered("x", now, minutes=720))
                self.assertFalse(AP.recently_offered("x", now))
                self.assertFalse(AP.recently_offered(
                    "x", now + dt.timedelta(hours=12), minutes=720))


class TheBox(unittest.TestCase):
    def _run(self, key, check):
        asked, order = [], []

        def password(q):
            asked.append(q)
            return "pw"

        def checked(**k):
            order.append("check")
            return check()
        with mock.patch.object(SR.C, "enrollments",
                               lambda: [{"office_key": key}]), \
                mock.patch.object(RUN.C, "creds", lambda: {"email": "e"}), \
                mock.patch.object(RUN.C, "save_creds"), \
                mock.patch.object(SR, "clear_sara_hold"), \
                mock.patch.object(SR, "_forget_session",
                                  lambda: order.append("forget")), \
                mock.patch.object(SR, "check_account", checked), \
                mock.patch.object(dialogs, "text", lambda q: ""), \
                mock.patch.object(dialogs, "password", password), \
                mock.patch.object(dialogs, "choose",
                                  lambda q, o: asked.append(q) or o[1]), \
                mock.patch.object(dialogs, "message"):
            rc = RUN.cmd_set_login()
        return rc, asked, order

    def test_todays_password_is_asked_and_really_tried(self):
        for key in ("kash", "drew"):
            rc, asked, order = self._run(key, lambda: {"ok": True})
            self.assertEqual(rc, 0)
            self.assertIn("TODAY", asked[0])
            self.assertEqual(order, ["forget", "check"])

    def test_a_wrong_one_says_so_plainly(self):
        def check():
            raise SR.AccountProblem(SR.LOGIN_TIMEOUT_MESSAGE % 166)
        rc, asked, _ = self._run("kash", check)
        self.assertEqual(rc, 1)
        self.assertIn("did not let Lucy in", asked[1])
        self.assertNotIn("166", asked[1])


if __name__ == "__main__":
    unittest.main()
