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

KEY = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


class Apex(unittest.TestCase):
    def test_code_matches_the_standard(self):
        # RFC 6238's own example (SHA1, 59s), last six digits
        self.assertEqual(apex.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59), "287082")

    def test_key_is_read_off_the_page(self):
        self.assertEqual(apex.key_from_page(
            "Scan or enter this key jbsw y3dp ehpk 3pxp into your app"), "JBSWY3DPEHPK3PXP")
        with self.assertRaises(S.Stop):
            apex.key_from_page("nothing here")

    def test_its_own_browser_cannot_change_anything(self):
        ok = apex.allowed
        self.assertTrue(ok("GET", "https://apex.herbjoyent.com/payrolls"))
        self.assertTrue(ok("POST", "https://apexapi.herbjoyent.com//auth/token"))
        self.assertFalse(ok("PUT", "https://apexapi.herbjoyent.com/payrolls/1/entries/2"))
        self.assertFalse(ok("PUT", "https://apexapi.herbjoyent.com/payrolls/1/locked/true"))
        self.assertFalse(ok("GET", apex.URL + apex.CONFIGURE))
        self.assertFalse(ok("GET", apex.URL + "Identity/Account/Manage"))


class Pretend:
    """Apex and Blue Ink as small pages behind the real addresses."""

    def __init__(self, verify_works=True):
        self.log, self.verify_works = [], verify_works

    def __call__(self, route):
        q = route.request
        u = urlsplit(q.url)
        path = u.path.lower().rstrip("/") or "/"
        self.log.append((q.method, path, q.post_data or ""))
        form = lambda to, inner: "<form method=post action='%s'>%s<button type=submit>Go</button></form>" % (to, inner)  # noqa: E731
        html = "?"
        if path == "/":
            html = form("/Identity/Account/Login", "<input name=UserName><input type=password name=Password>")
        elif path == "/identity/account/login":
            html = form("/Identity/Account/LoginWith2fa", "<input name=Code>")
        elif path == "/identity/account/loginwith2fa":
            html = "<a href='/payrolls'>Payroll</a>"
        elif path == "/" + apex.TWO_FA:
            html = "<a id=use href='/%s'>Use Authenticator</a>" % apex.CONFIGURE
        elif path == "/" + apex.CONFIGURE and (q.method == "GET" or not self.verify_works):
            html = "Scan or enter this key %s into your app" % KEY.lower() + form(
                "/" + apex.CONFIGURE, "<input type=password name=Password><input name=Code>")
        elif path == "/" + apex.CONFIGURE:
            # Not a 302: a redirect skips this pretend site and reaches the real one.
            html = "<script>location.href='/Identity/Account/Manage/ShowRecoveryCodes'</script>"
        elif "showrecoverycodes" in path:
            html = "Put these recovery codes in a safe place"
        route.fulfill(status=200, content_type="text/html", body="<html><body>%s</body></html>" % html)


class InABrowser(unittest.TestCase):
    def setUp(self):
        from patchright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(headless=True)
        self.addCleanup(self.pw.stop)
        self.addCleanup(self.browser.close)
        self.home = Path(tempfile.mkdtemp())
        for target, name, value in ((apex, "CLOUDFLARE_S", 0), (apex, "PERSON_S", 6),
                                    (apex, "PENDING", self.home / "pending.json")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def page(self, site):
        ctx = self.browser.new_context()
        ctx.route("**/*", site)
        return ctx.new_page()

    def test_signs_in_alone_with_the_app_code(self):
        site = Pretend()
        page = self.page(site)
        apex.sign_in_alone(page, {"username": "u", "password": "p", "totp_key": KEY})
        self.assertTrue(apex.inside(page))
        sent = [b for m, path, b in site.log if path.endswith("loginwith2fa") and m == "POST"]
        self.assertRegex(sent[0], r"^Code=\d{6}$")

    def turn_on(self, site, presses_verify=True):
        page = self.page(site)
        page.goto(apex.URL + apex.TWO_FA)
        real = apex.fill_configure

        def person(_msg):
            if apex.at(page, apex.TWO_FA):
                page.click("#use")

        def fill_then_press(pg, d, key):
            real(pg, d, key)
            self.assertTrue(apex.PENDING.exists(), "key must be on disk before Verify")
            if presses_verify:
                pg.click("button")
        with mock.patch.object(S, "tell", person), \
                mock.patch.object(apex, "fill_configure", fill_then_press):
            return apex.turn_on_app(page, {"username": "u", "password": "p"})

    def test_he_presses_both_buttons_and_the_key_comes_back(self):
        self.assertEqual(self.turn_on(Pretend()), KEY)

    def test_verify_refused_or_not_pressed_saves_nothing(self):
        for site, press in ((Pretend(verify_works=False), True), (Pretend(), False)):
            with self.assertRaisesRegex(S.Stop, "did not go through"):
                self.turn_on(site, press)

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
