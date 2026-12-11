"""2026-12-11: a read is only an office's read if ApplicantStream was ON that
office before and after it.

At 7 PM on 12/10 another job on Lucy 1 switched the shared AppStream office
while the audit was reading Vincent Dodson's 24290. It read another office's
weeks -- nobody offered, none of his people booked or started -- so 23 of his
46 looked "not hired". The brake held them; the 11 AM read of the same weeks
found 21 offered and 10 of those 23 as new starts.
"""
import datetime as dt
import unittest
from unittest import mock

from automations.second_round_contacts import run as RUN

T = dt.date(2026, 12, 11)


class FakePage:
    def __init__(self, app):
        self.app = app

    def evaluate(self, script, *a):
        if "innerText" in script and "slice" in script:      # office_shown
            if self.app.where == "detail" or not self.app.banner:
                return "First Last Phone Email"
            return "Office ID: %s   Owner: Rafael Hidalgo" % self.app.office
        return {"header": [], "rows": []}


class FakeApp:
    """One shared AppStream session. `others` is the office another job on
    the Lucy switches it to, after `after_reads` reads of ours have started."""

    def __init__(self, banner=True, others=None, after_reads=0):
        self.office, self.where, self.banner = "", "report", banner
        self.others, self.after_reads, self.reads = list(others or []), after_reads, 0
        self.page = FakePage(self)
        self.pages = []

    def select_office(self, office):
        self.office, self.where = str(office), "report"
        return "Rafael Hidalgo"

    def goto_page(self, n):
        self.pages.append(n)
        self.where = "report"

    def open_retention_details(self):
        self.where = "report"

    def detail_href(self, *_a):
        return None

    def read(self, _owner):
        """Our read: lands on a detail page, and the other job may strike."""
        self.reads += 1
        self.where = "detail"
        if self.others and self.reads > self.after_reads:
            self.office = self.others.pop(0)
        return ["people of whatever office is up: %s" % self.office]


class OnOffice(unittest.TestCase):
    def _run(self, app, office="24290"):
        logs = []
        with mock.patch.object(RUN, "_log", logs.append):
            out = RUN.on_office(app, office, app.read)
        return out, logs

    def test_a_read_that_stays_on_the_office_stands(self):
        app = FakeApp()
        out, logs = self._run(app)
        self.assertEqual(out, ["people of whatever office is up: 24290"])
        self.assertEqual(app.reads, 1)
        self.assertFalse([l for l in logs if "~" in l])

    def test_switched_mid_read_is_read_again_not_trusted(self):
        """12/10: the office changed under the read. That read is dropped."""
        app = FakeApp(others=["23206"])
        out, logs = self._run(app)
        self.assertEqual(app.reads, 2)
        self.assertEqual(out, ["people of whatever office is up: 24290"])
        self.assertTrue(any("changed to 23206" in l for l in logs), logs)

    def test_an_office_that_never_stays_raises_and_reads_nothing(self):
        app = FakeApp(others=["23206", "11280", "22815"])
        with mock.patch.object(RUN, "_log", lambda *_: None):
            with self.assertRaises(RUN.WrongOffice) as cm:
                RUN.on_office(app, "24290", app.read)
        self.assertEqual(app.reads, RUN.OFFICE_TRIES)
        self.assertIn("24290", str(cm.exception))
        self.assertIn("23206", str(cm.exception))

    def test_on_another_office_before_the_read_selects_again(self):
        app = FakeApp()
        real = app.select_office
        calls = []

        def select(office):
            calls.append(office)
            real(office)
            if len(calls) == 1:          # the other job got in first
                app.office = "11280"
            return "Rafael Hidalgo"
        app.select_office = select
        out, logs = self._run(app)
        self.assertEqual(len(calls), 2)
        self.assertEqual(app.reads, 1, "no read is spent on the wrong office")
        self.assertTrue(any("is on office 11280" in l for l in logs), logs)

    def test_no_office_id_anywhere_reads_as_before_and_says_so(self):
        app = FakeApp(banner=False)
        out, logs = self._run(app)
        self.assertEqual(app.reads, 1)
        self.assertTrue(any("could not be confirmed" in l for l in logs), logs)

    def test_a_detail_page_without_the_header_is_checked_on_the_calendar(self):
        app = FakeApp()
        self._run(app)
        self.assertIn(RUN.CHECK_PAGE, app.pages,
                      "after the read the page in front is a bare detail table")


class BothReadersAreChecked(unittest.TestCase):
    def test_read_weeks_raises_when_the_office_never_stays(self):
        app = FakeApp(others=["23206", "11280", "22815"])

        def fake_read_weeks(a, office, labels, weeks, log=None):
            a.read(None)
            return {lab: {} for lab in labels}
        from automations.office_admin import retention as RET
        with mock.patch.object(RET, "read_weeks", fake_read_weeks), \
                mock.patch.object(RUN, "_log", lambda *_: None):
            with self.assertRaises(RUN.WrongOffice):
                RUN.read_weeks(app, "24290", ["Total Daily Bob"], [T], T)

    def test_the_audit_skips_an_owner_whose_office_never_stays(self):
        """gather_facts RAISES, which is what makes the audit skip the owner
        instead of reading strangers as 'not hired'."""
        with mock.patch.object(RUN, "read_weeks",
                               side_effect=RUN.WrongOffice("office 24290")):
            with self.assertRaises(RUN.WrongOffice):
                RUN.gather_facts(None, ["24290"], {"p:1"}, T)

    def test_read_lists_goes_through_the_check(self):
        app = FakeApp(others=["23206", "11280", "22815"])
        app.read_count = 0
        real_href = app.detail_href

        def href(*a):          # the other job strikes during the add read
            if app.others:
                app.office = app.others.pop(0)
            return real_href(*a)
        app.detail_href = href
        with mock.patch.object(RUN, "_log", lambda *_: None):
            with self.assertRaises(RUN.WrongOffice):
                RUN.read_lists(app, "24290", ["Second Interviews Booked"], [T])


if __name__ == "__main__":
    unittest.main()
