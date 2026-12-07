"""The Leader In Calendar step picks the office before it looks for the box.

Ryan McSpadden's box, 2026-12-07: signed in fine, then p=345 said "Office must
be selected" and the step answered "needs the ApplicantStream sign-in first".
Read live on Megan's session the same day: `p=345&newOfficeId=<id>` picks the
office and opens the page, and the box is #iviewByInCal. Pure: a stand-in
page, no browser, no AppStream.

    python -m unittest automations.icd_alerts.test_leader_in_calendar
"""
import contextlib
import unittest
from unittest import mock

from automations.icd_alerts import leader_in_calendar as L


class _Loc:
    def __init__(self, n, checked=False):
        self.n, self.checked = n, checked
        self.first = self

    def count(self):
        return self.n

    def is_checked(self, timeout=0):
        if not self.n:
            raise RuntimeError("no such element")
        return self.checked


class _Page:
    """A p=345 that shows the box only once an office is picked in the URL."""

    def __init__(self, ticked=None, picks=True):
        self.ticked = ticked or {}          # office id -> ticked?
        self.picks = picks                  # does newOfficeId pick the office?
        self.url, self.opened = "", []

    def goto(self, url, **kw):
        self.url = url
        self.opened.append(url)

    def wait_for_timeout(self, ms):
        pass

    def _office(self):
        return self.url.split("newOfficeId=")[1] if "newOfficeId=" in self.url and self.picks else ""

    def locator(self, sel):
        oid = self._office()
        if sel == "#" + L.BOX_ID and oid:
            return _Loc(1, self.ticked.get(oid, False))
        return _Loc(0)

    def get_by_text(self, text, exact=False):
        oid = self._office()
        if text == L.LABEL:
            return _Loc(1 if oid else 0)
        if text == L.MUST_PICK:
            return _Loc(0 if oid else 1)
        return _Loc(0)


class _App:
    def __init__(self, page):
        self.page, self.token = page, "TOKEN"


def _here(page):
    @contextlib.contextmanager
    def cm(log=print):
        yield _App(page)
    return cm


def _run(page, offices=("22820",), owners=(), search=()):
    with mock.patch("automations.icd_onboarding.eco_steps.appstream_here", _here(page)), \
         mock.patch.object(L, "known_offices", lambda: list(offices)), \
         mock.patch.object(L, "owner_names", lambda: list(owners)), \
         mock.patch.object(L, "_search_owner", lambda app, owner, log=print: list(search)):
        return L.run(log=lambda *a: None, dialogs=mock.Mock())


class PicksTheOffice(unittest.TestCase):
    def test_url_carries_the_office(self):
        with mock.patch("automations.icd_alerts.resume_push.AS_BASE", "https://x/index.cfm"):
            self.assertEqual(L._page_url("T", "22820"), "https://x/index.cfm?rqst=T&p=345&newOfficeId=22820")

    def test_ticked_office_is_already_done_with_no_window(self):
        page = _Page(ticked={"22820": True})
        dialogs = mock.Mock()
        with mock.patch("automations.icd_onboarding.eco_steps.appstream_here", _here(page)), \
             mock.patch.object(L, "known_offices", lambda: ["22820"]):
            self.assertEqual(L.run(log=lambda *a: None, dialogs=dialogs), "already done")
        dialogs.message.assert_not_called()
        self.assertIn("newOfficeId=22820", page.opened[0])

    def test_every_office_on_the_machine_is_checked(self):
        page = _Page(ticked={"11280": True, "23965": True, "24065": True})
        self.assertEqual(_run(page, offices=("11280", "23965", "24065")), "already done")
        self.assertEqual(len(page.opened), 3)

    def test_office_found_under_the_owners_name(self):
        page = _Page(ticked={"22820": True})
        self.assertEqual(_run(page, offices=(), owners=("Ryan McSpadden",), search=("22820",)),
                         "already done")

    def test_no_office_anywhere_says_so_not_sign_in(self):
        said = _run(_Page(), offices=(), owners=("Ryan McSpadden",), search=())
        self.assertIn("could not tell which ApplicantStream office", said)
        self.assertNotIn("sign-in", said)

    def test_page_still_asking_for_an_office_is_not_called_a_sign_in(self):
        said = _run(_Page(picks=False))
        self.assertIn("could not pick office 22820", said)
        self.assertNotIn("sign-in", said)


class OwnerRows(unittest.TestCase):
    ROWS = ["22820\nRyan McSpadden\nHighline Management Team, Inc. 2",
            "30000\nRyan Smith\nSomebody Else LLC", "header text"]

    def test_first_and_last_name_must_both_match(self):
        self.assertEqual(L.offices_for_owner(self.ROWS, "Ryan McSpadden"), ["22820"])
        self.assertEqual(L.offices_for_owner(self.ROWS, "Kyle McSpadden"), [])
        self.assertEqual(L.offices_for_owner(self.ROWS, "McSpadden"), [])


if __name__ == "__main__":
    unittest.main()
