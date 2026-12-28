"""Why My Service Cloud signed a computer out, and an ask that says it is the
SAME sign-out (Megan 2026-12-28, Roshan's office)."""
import datetime as dt
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import box_read as B, post as P

QUIET = lambda *a, **k: None  # noqa: E731


def _book(faults, relay):
    tabs = {P.FAULTS_TAB: [["h"] * 12] + [
                ["roshan", d, "signin-servicecloud", "signed out", "", "9",
                 a, z, "", "", "", "x"] for d, a, z in faults],
            P.RELAY_TAB: [["h"] * 4] + [["roshan", d, "{}", at]
                                        for d, at in relay]}
    book = mock.MagicMock()
    book.worksheet.side_effect = lambda n: mock.Mock(
        **{"get_all_values.return_value": tabs[n]})
    return book


SAT = ("2026-12-26", "12/26/2026 10:49:11", "12/26/2026 23:59:38")
SUN = ("2026-12-27", "12/27/2026 2:01:20", "12/27/2026 23:58:08")
MON = ("2026-12-28", "12/28/2026 2:01:37", "12/28/2026 2:01:37")
GOOD = ("2026-12-26", "12/26/2026 10:47:02")


class StillSignedOutSince(unittest.TestCase):
    def _ask(self, book, when, system="servicecloud"):
        d = pathlib.Path(tempfile.mkdtemp())
        said = []
        with mock.patch.object(P, "SIGNIN_WARNED_PATH", d / "a.json"), \
             mock.patch.object(P, "SIGNIN_FIXED_PATH", d / "f.json"):
            P.ask_office_to_sign_in("roshan", when, system=system, book=book,
                                    log=said.append)
        return said[-1]

    def test_roshans_third_morning_is_one_sign_out(self):
        text = self._ask(_book([SAT, SUN, MON], [GOOD]), MON[1])
        self.assertIn("still signed out of My Service Cloud since "
                      "Sat 12/26 at 10:49 AM", text)
        self.assertNotIn("2:01", text)
        self.assertIn("setup.html", text)

    def test_the_first_day_reads_as_it_always_has(self):
        text = self._ask(_book([SAT], [GOOD]), SAT[1])
        self.assertIn("cannot sign into My Service Cloud", text)
        self.assertIn("stopped updating at 12/26/2026 10:49:11", text)

    def test_a_good_read_in_between_makes_it_a_new_one(self):
        text = self._ask(_book([SAT, MON], [GOOD, ("2026-12-27",
                         "12/27/2026 15:00:00")]), MON[1])
        self.assertNotIn("still", text.split("\n")[0])

    def test_fixed_and_out_again_the_same_day_counts_from_the_last_good_read(self):
        text = self._ask(_book([SAT, SUN], [("2026-12-26",
                         "12/26/2026 18:30:00")]), SUN[1])
        self.assertIn("since Sat 12/26 at 6:30 PM", text)

    def test_an_unreadable_sheet_still_asks(self):
        book = mock.MagicMock()
        book.worksheet.side_effect = RuntimeError("429")
        self.assertIn("cannot sign into", self._ask(book, MON[1]))


class WhyItWasSignedOut(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for n in ("SESSION_NOTE", "SIGNOUT_NOTE", "SIGNIN_NOTE"):
            p = mock.patch.object(B, n, d / n)
            p.start()
            self.addCleanup(p.stop)
        self.future = dt.datetime(2099, 1, 1).timestamp()
        self.ctx = mock.MagicMock()
        self.ctx.cookies.return_value = [
            {"name": "sid", "domain": "myservicecloud.net",
             "expires": self.future, "value": "SECRETVALUE"},
            {"name": "other", "domain": "elsewhere.com", "expires": 1}]
        self.page = mock.MagicMock()
        self.page.url = "https://myservicecloud.net/sign-in?code=ABC123"
        self.page.inner_text.return_value = "You signed in on another device"
        self.page.evaluate.return_value = [["local auth", 1, self.future]]

    def test_it_says_what_the_site_showed_and_no_values(self):
        B.note_signed_in()
        B.note_good_read(self.ctx)
        text = B.signout_evidence(self.page, self.ctx, ["302 /spa/contracts"])
        for want in ("another device", "302 /spa/contracts",
                     "sid @myservicecloud.net until 2099", "still signed out"):
            self.assertIn(want, text)
        for never in ("SECRETVALUE", "ABC123", "elsewhere"):
            self.assertNotIn(never, text)

    def test_a_cookie_that_vanished_is_named(self):
        B.note_good_read(self.ctx)
        self.ctx.cookies.return_value = []
        self.assertIn("sid @myservicecloud.net GONE (was good until 2099",
                      B.signout_evidence(self.page, self.ctx, []))

    def test_the_first_look_is_kept_until_a_good_read(self):
        one = B.signout_evidence(self.page, self.ctx, [])
        self.page.inner_text.return_value = "something else"
        self.assertEqual(B.signout_evidence(self.page, self.ctx, []), one)
        B.note_good_read(self.ctx)
        self.assertIn("something else",
                      B.signout_evidence(self.page, self.ctx, []))

    def test_customer_pages_are_never_copied(self):
        self.page.url = "https://myservicecloud.net/spa/contracts"
        self.page.inner_text.return_value = "WHATACARS AUTO SALES"
        self.assertNotIn("WHATACARS",
                         B.signout_evidence(self.page, self.ctx, []))

    def test_a_broken_page_still_gives_the_rest(self):
        self.page.evaluate.side_effect = RuntimeError("closed")
        self.page.wait_for_timeout.side_effect = RuntimeError("closed")
        self.assertIn("last good read",
                      B.signout_evidence(self.page, self.ctx, []))


if __name__ == "__main__":
    unittest.main()
