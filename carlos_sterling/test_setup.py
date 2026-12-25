"""Blue Ink + Apex against pretend pages. No real login, nothing leaves the Mac."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apex  # noqa: E402
import blueink  # noqa: E402
import setup  # noqa: E402
import signin as S  # noqa: E402


class Apex(unittest.TestCase):
    def test_its_own_browser_cannot_change_anything(self):
        ok = apex.allowed
        self.assertTrue(ok("GET", "https://apex.herbjoyent.com/payrolls"))
        self.assertTrue(ok("POST", "https://apexapi.herbjoyent.com//auth/token"))
        self.assertFalse(ok("PUT", "https://apexapi.herbjoyent.com/payrolls/1/entries/2"))
        self.assertFalse(ok("PUT", "https://apexapi.herbjoyent.com/payrolls/1/locked/true"))
        self.assertFalse(ok("GET", apex.URL + "Identity/Account/Manage/EnableAuthenticator"))
        self.assertFalse(ok("GET", apex.URL + "Identity/Account/Manage"))


def pretend_apex(after):
    """Apex's login page behind its real address; `after` is what login leads to."""
    def site(route):
        if route.request.method == "POST":
            html = after
        else:
            html = ("<form method=post action='/Identity/Account/Login'><input name=Input.Email>"
                    "<input type=password name=Input.Password><button type=submit></button></form>")
        route.fulfill(status=200, content_type="text/html", body="<html><body>%s</body></html>" % html)
    return site


class InABrowser(unittest.TestCase):
    def setUp(self):
        from patchright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(headless=True)
        self.addCleanup(self.pw.stop)
        self.addCleanup(self.browser.close)
        for name, value in (("CLOUDFLARE_S", 0), ("WAIT_S", 3)):
            p = mock.patch.object(apex, name, value)
            p.start()
            self.addCleanup(p.stop)

    def page(self, site):
        ctx = self.browser.new_context()
        ctx.route("**/*", site)
        return ctx.new_page()

    def sign_in(self, after):
        apex.sign_in(self.page(pretend_apex(after)), {"username": "u", "password": "p"})

    def test_apex_signs_in(self):
        self.sign_in("<a href='/payrolls'>Payroll</a>")

    def test_apex_wrong_password_and_code_are_told_apart(self):
        with self.assertRaisesRegex(S.Stop, "did not accept"):
            self.sign_in("Invalid login attempt")
        with self.assertRaisesRegex(S.Stop, "asked for a code"):
            self.sign_in("<input name=Code>")

    def test_blue_ink_types_the_two_screens(self):
        got = []

        def site(route):
            got.append(route.request.url)
            route.fulfill(status=200, content_type="text/html", body="""<html><body>
              <form onsubmit="event.preventDefault(); if(!window.n){window.n=1;
                this.innerHTML='<input type=password name=password><button type=submit>Log In</button>'}
                else history.pushState({},'','/dashboard/')">
              <input id="loginForm-email" type=text><button type=submit>Continue</button></form>""")
        page = self.page(site)
        page.goto(blueink.URL)
        self.assertFalse(blueink.signed_in(page))
        blueink.type_login(page, {"username": "a@b.c", "password": "p"})
        self.assertTrue(blueink.wait_signed_in(page, 9))


class Gmail(unittest.TestCase):
    def ask(self, words, login=None, again=True):
        box = mock.Mock()
        box.login.side_effect = login
        with mock.patch.object(S.imaplib, "IMAP4_SSL", return_value=box), \
                mock.patch.object(S, "ask", side_effect=words), \
                mock.patch.object(S, "yes_no", return_value=again):
            return S.ask_gmail()

    def test_odd_spaces_are_dropped(self):
        got = self.ask(["me@x.com", "abcd\xa0efgh ijkl\xa0mnop"])
        self.assertEqual(got["gmail_app_password"], "abcdefghijklmnop")

    def test_refused_then_right(self):
        got = self.ask(["me@x.com", "a" * 16, "me@x.com", "b" * 16],
                       login=[S.imaplib.IMAP4.error("no"), None])
        self.assertEqual(got["gmail_app_password"], "b" * 16)

    def test_normal_password_then_by_hand(self):
        self.assertEqual(self.ask(["me@x.com", "MyDog123!"], again=False), {})


class OneVisit(unittest.TestCase):
    def run_step(self, **kw):
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(apex, "CREDS", Path(t) / "a.json"), \
                mock.patch.object(S, "report") as told:
            if kw.get("saved"):
                S.save_creds({"username": "u", "password": "p"}, apex.CREDS)
            with mock.patch.object(S, "yes_no", return_value=kw.get("start", True)), \
                    mock.patch.object(apex, "setup", side_effect=kw.get("boom")) as ran:
                return setup.step("Apex", apex, "x"), ran.called, told

    def test_saved_ones_are_never_run_again(self):
        words, ran, _ = self.run_step(saved=True)
        self.assertEqual((words, ran), ("already done", False))

    def test_skip(self):
        self.assertEqual(self.run_step(start=False)[:2], ("skipped", False))

    def test_a_browser_error_never_repeats_the_password(self):
        words, _, told = self.run_step(boom=ValueError("fill('hunter2')"))
        self.assertNotIn("hunter2", words + str(told.call_args))


if __name__ == "__main__":
    unittest.main()
