"""Lucy's Gmail window (gmail_browser) and Gmail's mails in Spanish. 2026-11-17.

The clicking itself was proven live on Eve's test Gmail (sobrino.eve, Spanish):
address added after one phone tap, confirmed, filter made after a second tap,
read back from the filter list. What is pinned here is what needs no browser.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_alerts import code_answer as CA
from automations.icd_alerts import gmail_browser as GB


class TheAccountInTheTitle(unittest.TestCase):
    def test_gmail_names_the_account(self):
        self.assertEqual(GB._account_in("Recibidos (3) - Owner.X@gmail.com - Gmail"),
                         "owner.x@gmail.com")
        self.assertEqual(GB._account_in("Configuración - a+b@office.com - Gmail"), "a+b@office.com")

    def test_no_account_while_signing_in(self):
        self.assertEqual(GB._account_in("Gmail"), "")
        self.assertEqual(GB._account_in("Sign in - Google Accounts"), "")


class ThePhoneNumber(unittest.TestCase):
    def test_a_line_that_is_only_the_number(self):
        self.assertEqual(GB._phone_number("Verify it's you\n94\nTap this number"), "94")

    def test_no_number(self):
        self.assertEqual(GB._phone_number("Enter your password\n2-Step Verification"), "")


class TheUrls(unittest.TestCase):
    def test_gmail_in_that_account_reloaded(self):
        u = GB.gmail_url("a+b@office.com", "settings/fwdandpop")
        self.assertTrue(u.startswith("https://mail.google.com/mail/?authuser=a%2Bb@office.com&lucy="))
        self.assertTrue(u.endswith("#settings/fwdandpop"))

    def test_sign_in_names_the_account(self):
        self.assertIn("Email=owner@gmail.com", GB.signin_url("owner@gmail.com"))


class NeverTheWholeInbox(unittest.TestCase):
    def test_nothing_touches_the_forward_a_copy_switch(self):
        import inspect
        src = inspect.getsource(GB)
        self.assertNotIn("sx_em][value", src.replace(" ", ""))
        self.assertNotIn("value=\"1\"", src)


SPANISH_SUBJECT = "(Gmail Confirmación de reenvío - Recibir correos de Owner@gmail.com"
SPANISH_BODY = ("Para permitir que owner@gmail.com reenvíe el correo electrónico\n"
                "haz clic en el siguiente vínculo para confirmar la solicitud:\n\n"
                "https://mail-settings.google.com/mail/vf-abc\n\n"
                "Si hiciste clic ... haz clic en\nhttps://mail-settings.google.com/mail/uf-zzz\n")
ENGLISH_BODY = ("To allow owner@gmail.com to automatically forward mail to your address,\n"
                "please click the link below to confirm the request:\n\n"
                "https://mail-settings.google.com/mail/vf-abc\n\n"
                "If you click the link and it appears to be broken...\n"
                "https://mail-settings.google.com/mail/uf-zzz\n")


class GmailMailInSpanish(unittest.TestCase):
    """A Spanish Gmail mails its confirmation in Spanish; it was never matched."""

    def test_the_requester(self):
        self.assertEqual(CA.requester_of(SPANISH_SUBJECT), "owner@gmail.com")
        self.assertEqual(CA.requester_of(
            "(Gmail Forwarding Confirmation - Receive Mail from owner@gmail.com"), "owner@gmail.com")

    def test_the_confirm_link_never_the_cancel_one(self):
        self.assertEqual(CA.confirmation_link(SPANISH_BODY), "https://mail-settings.google.com/mail/vf-abc")
        self.assertEqual(CA.confirmation_link(ENGLISH_BODY), "https://mail-settings.google.com/mail/vf-abc")

    def test_the_search_is_by_sender_only(self):
        self.assertNotIn("subject:", CA.CONFIRM_QUERY)
        self.assertIn("from:forwarding-noreply@google.com", CA.CONFIRM_QUERY)


class ThePageInSpanish(unittest.TestCase):
    def _page(self, before, after):
        import contextlib

        class Page:
            def __init__(self):
                self.text, self.clicked = before, None

            def goto(self, *a, **k):
                pass

            def inner_text(self, _):
                return self.text

            @contextlib.contextmanager
            def expect_navigation(self, **_):
                yield

            def click(self, sel):
                self.clicked = sel
                self.text = after
        page = Page()

        @contextlib.contextmanager
        def open_page():
            yield page
        return page, open_page

    def test_spanish_page_is_confirmed(self):
        page, open_page = self._page(
            "Confirmación\nconfirma el reenvío de correo de owner@gmail.com a alphaletereporting@gmail.com.",
            "¡Confirmación exitosa! owner@gmail.com ahora puede reenviar mensajes")
        CA.accept_confirmation("https://mail-settings.google.com/mail/vf-x", "owner@gmail.com",
                               open_page=open_page)
        self.assertEqual(page.clicked, 'input[type="submit"]')

    def test_a_page_for_someone_else_is_never_pressed(self):
        page, open_page = self._page("confirma el reenvío de correo de other@gmail.com", "")
        with self.assertRaises(ValueError):
            CA.accept_confirmation("https://mail-settings.google.com/mail/vf-x", "owner@gmail.com",
                                   open_page=open_page)
        self.assertIsNone(page.clicked)


class _Clock:
    """time.time / time.sleep for the module under test: sleeping moves it."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


class _Popup:
    """Google's phone window: asks until `closes_at`, then is gone."""

    def __init__(self, clock, closes_at, text="Check your phone\nGoogle sent a notification"):
        self.clock, self.closes_at, self.text = clock, closes_at, text

    def is_closed(self):
        return self.clock.now >= self.closes_at

    def inner_text(self, sel, timeout=0):
        return self.text

    def evaluate(self, *a):
        return False


class _Gmail:
    """The Gmail page behind it: no notice box, nothing else to press."""

    def evaluate(self, js, *a):
        return ""

    def click(self, *a, **k):
        pass


class _Ctx:
    def __init__(self):
        self.cb = None

    def on(self, event, cb):
        self.cb = cb


class _Ask:
    def message(self, body):
        pass


class DoneWaitsForTheTap(unittest.TestCase):
    """Khalil 2026-12-04: Gmail closed the filter panel the moment Google's
    phone window opened, Lucy took that for done, found no filter, and called
    it ours -- three times, while the forward was being made."""

    def _run(self, popup_closes_at, done=lambda: True, with_popup=True):
        from unittest import mock
        clock = _Clock()
        ctx = _Ctx()
        heard = []
        start = clock.now
        popup = _Popup(clock, start + popup_closes_at)

        def press():
            if with_popup:
                ctx.cb(popup)
        with mock.patch.object(GB, "time", clock), mock.patch.object(GB, "_banner", lambda *a: None), \
                mock.patch.object(GB, "_show", lambda *a: None):
            got = GB._through_google(ctx, _Gmail(), _Ask(), heard.append, press, done)
        return got, clock.now - start, heard

    def test_panel_gone_is_not_done_while_google_waits_on_the_phone(self):
        got, took, heard = self._run(popup_closes_at=60)
        self.assertIs(got, True)
        self.assertGreaterEqual(took, 60)
        self.assertTrue(any("waiting for the phone tap" in h for h in heard))

    def test_never_tapped_is_the_owners_part_not_ours(self):
        got, _, _ = self._run(popup_closes_at=GB.PHONE_MAX_S * 10)
        self.assertEqual(got, GB.NO_TAP)

    def test_no_google_window_done_at_once(self):
        got, took, _ = self._run(popup_closes_at=0, with_popup=False)
        self.assertIs(got, True)
        self.assertLess(took, 5)

    def test_a_window_past_the_phone_does_not_hold_it(self):
        # "forward to alphaletereporting@...?" asks nothing of the phone.
        from unittest import mock
        clock = _Clock()
        ctx = _Ctx()
        popup = _Popup(clock, clock.now + 10 ** 6, text="Forward to alphaletereporting@gmail.com?")
        with mock.patch.object(GB, "time", clock), mock.patch.object(GB, "_banner", lambda *a: None), \
                mock.patch.object(GB, "_show", lambda *a: None):
            got = GB._through_google(ctx, _Gmail(), _Ask(), lambda m: None,
                                     lambda: ctx.cb(popup), lambda: True)
        self.assertIs(got, True)


class _FilterPage:
    """Enough of Gmail's filter panel for _make_filter to reach Create."""

    def __init__(self):
        self.keyboard = self

    def evaluate(self, js, *a):
        if js == GB._OUR_OPTION:
            return True
        if js == GB._ITS_BOX:
            return True
        if js == GB._PANEL:
            return "step2:1"
        return None

    def click(self, *a, **k):
        pass

    def press(self, *a):
        pass

    def goto(self, *a, **k):
        pass


class TheFilterIsLookedForTwice(unittest.TestCase):
    """A filter saved just after the tap is missing from the open page's list."""

    def _make(self, listed):
        from unittest import mock
        looks = iter(listed)
        heard = []
        with mock.patch.object(GB, "_filter_listed", lambda pg, a: next(looks)), \
                mock.patch.object(GB, "_go", lambda *a: None), \
                mock.patch.object(GB, "_reload", lambda *a: None), \
                mock.patch.object(GB, "_banner", lambda *a: None), \
                mock.patch.object(GB, "_through_google", lambda *a, **k: True), \
                mock.patch.object(GB, "_wait_for",
                                  lambda pg, js, arg=None, want=bool, **k: "step1" if want("step1") else "step2:1"), \
                mock.patch.object(GB.time, "sleep", lambda s: None):
            got = GB._make_filter(None, _FilterPage(), "owner@gmail.com", _Ask(), heard.append)
        return got, heard

    def test_found_from_a_fresh_gmail_is_made(self):
        got, _ = self._make([False, False, True])
        self.assertEqual(got, GB.MADE)

    def test_never_listed_says_so_by_name(self):
        got, heard = self._make([False, False, False])
        self.assertEqual(got, GB.STUCK)
        self.assertTrue(any("not in Gmail's filter list" in h for h in heard))



class _StalledPage(_FilterPage):
    """Gmail's filter panel as it was when the second step never came."""

    url = ("https://mail.google.com/mail/?authuser=owner%40gmail.com&lucy=1"
           "#create-filter/from=noreply%40example.com")

    def __init__(self, boxes=(2, 1)):
        super().__init__()
        self.boxes = list(boxes)

    def evaluate(self, js, *a):
        if js == GB._PANELS_SEEN:
            return self.boxes
        return super().evaluate(js, *a)


class TheStuckFilterSaysWhatGmailShowed(unittest.TestCase):
    """12/8: the filter step failed 3 times, then worked 6 minutes later, and
    the fault could not say what Gmail had up. Now it does."""

    def _stall(self, answers, page=None):
        from unittest import mock
        looks = iter(answers)
        heard = []
        with mock.patch.object(GB, "_filter_listed", lambda pg, a: False), \
                mock.patch.object(GB, "_go", lambda *a: None), \
                mock.patch.object(GB, "_banner", lambda *a: None), \
                mock.patch.object(GB, "_wait_for", lambda *a, **k: next(looks)), \
                mock.patch.object(GB.time, "sleep", lambda s: None):
            got = GB._make_filter(None, page or _StalledPage(), "owner@gmail.com",
                                  _Ask(), heard.append)
        self.assertEqual(got, GB.STUCK)
        line = [h for h in heard if "never reached its second step" in h]
        self.assertEqual(len(line), 1)
        return line[0]

    def test_create_pressed_three_times_and_nothing_moved(self):
        line = self._stall(["step1", "step1", "step1", "step1", "step1", "step1", "step1"])
        self.assertIn("the first step still, after 3 Create presses", line)
        self.assertIn("(2 filter boxes on the page, 1 showing)", line)
        self.assertIn("on mail.google.com#create-filter", line)

    def test_the_box_went_away(self):
        line = self._stall(["step1", "none", "none"])
        self.assertIn("no filter box", line)

    def test_no_box_from_the_start(self):
        line = self._stall(["none", "none"], _StalledPage(boxes=(0, 0)))
        self.assertIn("no filter box (0 filter boxes on the page, 0 showing)", line)

    def test_a_page_that_never_answered(self):
        line = self._stall([None, None])
        self.assertIn("a page that never answered", line)

    def test_never_the_owners_address(self):
        line = self._stall(["step1", "step1", "step1", "step1", "step1", "step1", "step1"])
        self.assertNotIn("owner", line)
        self.assertNotIn("@", line)
        self.assertNotIn("%40", line)

    def test_a_page_with_no_address_still_says_the_step(self):
        line = self._stall(["none", "none"], _FilterPage())
        self.assertIn("gmail showed no filter box", line)


class ClosedWindow(unittest.TestCase):
    """Dana, 2026-12-17: a window somebody shut was alerted as ours to fix."""

    def test_waiting_for_the_sign_in_stops_at_once(self):
        pg = mock.Mock()
        pg.is_closed.return_value = True
        self.assertEqual(GB._wait_signed_in(pg, "a@gmail.com", sleep=mock.Mock(
            side_effect=AssertionError("it must not wait"))), GB.CLOSED)

    def test_playwrights_closed_error_is_closed_not_stuck(self):
        class TargetClosedError(Exception):
            pass
        for err, want in ((TargetClosedError("Page.goto: Target page, context or "
                                             "browser has been closed"), GB.CLOSED),
                          (RuntimeError("boom"), GB.STUCK)):
            fake = mock.MagicMock()
            with mock.patch.dict("sys.modules", {"patchright": mock.MagicMock(),
                                                 "patchright.sync_api": fake}), \
                    mock.patch.object(GB, "_launch", side_effect=err):
                fake.sync_playwright.return_value.__exit__.return_value = False
                self.assertEqual(GB._session("a@gmail.com", mock.Mock(), lambda *_: None,
                                             None, introduce=False), want)


if __name__ == "__main__":
    unittest.main()
