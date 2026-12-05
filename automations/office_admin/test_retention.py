"""The Retention Report reader — the parts that do not need a browser."""
from __future__ import annotations

import datetime as dt

import pytest

from automations.office_admin import fdot, retention as R


# --------------------------------------------------------- the people it makes

def _row(first, last, email="", phone="", **extra):
    out = {"First Name": first, "Last Name": last, "Email": email,
           "Phone": phone, "Rating": "3", "Job Board": "Indeed"}
    out.update(extra)
    return out


def test_it_returns_exactly_what_the_calendar_walk_returns():
    """The seed does not know which reader filled it, so the two have to agree
    on the SHAPE as well as the people. The day they differ is the day one of
    them starts seeding a different person."""
    mine = R._as_people([_row("Ada", "Fournier", "ada@example.com", "(469) 350-6078")])
    theirs = fdot.showed_up([{"first": "Ada", "last": "Fournier",
                              "email": "ada@example.com", "phone": "(469) 350-6078",
                              "show": "Yes", "section": fdot.SECTION}])
    assert mine == theirs


def test_the_phone_is_digits_only_and_the_last_ten():
    got = R._as_people([_row("Ada", "F", phone="+1 (469) 350-6078")])
    assert got[0]["phone"] == "4693506078"


def test_somebody_listed_twice_is_one_person():
    got = R._as_people([_row("Ada", "F", "ada@example.com"),
                        _row("Ada", "F", "ADA@example.com")])
    assert len(got) == 1


def test_two_people_with_no_email_are_told_apart_by_name_and_phone():
    got = R._as_people([_row("Ada", "F", phone="4690000001"),
                        _row("Ada", "F", phone="4690000002")])
    assert len(got) == 2


def test_a_row_with_no_first_name_is_not_a_person():
    assert R._as_people([_row("", "Fournier", "x@example.com")]) == []


# ------------------------------------------------------------ the week it asks

def test_retargeting_moves_both_dates_together():
    """A href with a start from one week and an end from another returns a
    mixture, and nothing downstream could tell."""
    href = ("index.cfm?p=715&rqst=TOK&count=0&dt=11/08/2026&dt2=11/14/2026"
            "&accId=5046&id=Hired_Showed_Up")
    got = R._retarget(href, dt.date(2026, 11, 1))
    assert "dt=11/01/2026" in got and "dt2=11/07/2026" in got
    assert "11/08/2026" not in got and "11/14/2026" not in got


def test_retargeting_asks_for_sunday_through_saturday():
    got = R._retarget("x?dt=A&dt2=B", dt.date(2026, 11, 8))
    assert "dt=11/08/2026" in got and "dt2=11/14/2026" in got


def test_nothing_else_in_the_url_is_touched():
    href = "index.cfm?p=715&rqst=TOK&dt=A&dt2=B&accId=5046&id=Hired_Showed_Up"
    got = R._retarget(href, dt.date(2026, 11, 1))
    for keep in ("p=715", "rqst=TOK", "accId=5046", "id=Hired_Showed_Up"):
        assert keep in got


# ------------------------------------------------- what it refuses to guess at

class FakePage:
    def __init__(self, payload):
        self.payload = payload

    def evaluate(self, *a, **k):
        return self.payload


class FakeApp:
    def __init__(self, payload):
        self.page = FakePage(payload)


def test_a_renamed_column_is_a_refusal_not_a_position_guess():
    """This table has already gained a column (Rating) the older detail tables
    do not have. Reading by position would have shifted every field after it
    onto the wrong one, silently."""
    app = FakeApp({"head": ["", "First", "Last Name", "Email", "Phone", ""],
                   "rows": [], "banner": ""})
    with pytest.raises(RuntimeError, match="First Name"):
        R._detail_rows(app)


def test_a_page_with_no_table_raises_rather_than_reading_empty():
    """An unread week must never seed as a week where nobody showed up."""
    with pytest.raises(RuntimeError):
        R._detail_rows(FakeApp(None))


def test_the_row_it_looks_for_is_the_new_starts_one():
    assert R.ROW_LABEL == "New Starts Showed Up"
    assert R.ROW_ID == "Hired_Showed_Up"


# ------------------------------------------- the row the BOARD is seeded from

WEEK = dt.date(2026, 11, 8)


def test_the_board_is_seeded_from_who_is_scheduled_not_who_showed_up():
    """Megan, 2026-11-15: a BOB on Monday can have a start date a fortnight
    out, and the board's week is the week somebody actually starts in the
    office. Seeded from the showed-up row, a row only appeared the morning
    they walked in — too late to onboard anybody from."""
    assert R.SCHEDULED_ROW_LABEL == "Total New Starts Scheduled"
    assert R.SCHEDULED_ROW_LABEL != R.ROW_LABEL


def test_a_scheduled_person_carries_the_day_they_are_due():
    got = R._as_people(
        [_row("Ada", "Fournier", "a@f.com", "(555) 111-2222",
              **{"Date and Time": "11/10/2026 9:00 AM"})],
        stage=R.SCHEDULED_STAGE, week_start=WEEK, dated=True)
    assert got[0]["started"] == dt.date(2026, 11, 10)
    assert got[0]["stage"] == R.SCHEDULED_STAGE


def test_an_unreadable_day_falls_back_to_the_week_and_never_invents_one():
    """A wrong Start on a row somebody onboards from is worse than a vague
    one. No `started` means board.seed_rows uses the week's Sunday, which is
    what every retention-seeded row already carries."""
    got = R._as_people(
        [_row("Ada", "Fournier", **{"Date and Time": "n/a"}),
         _row("Bruno", "Castell", **{"Date and Time": ""})],
        stage=R.SCHEDULED_STAGE, week_start=WEEK, dated=True)
    assert all("started" not in p for p in got), got


def test_a_day_outside_the_week_is_not_taken():
    """A date that is not a day of the week asked for means the page was not
    answering the question it was asked."""
    assert R._day("11/30/2026", WEEK) is None
    assert R._day("11/07/2026", WEEK) is None        # the Saturday before
    assert R._day("11/08/2026", WEEK) == WEEK        # the Sunday itself
    assert R._day("11/14/2026", WEEK) == dt.date(2026, 11, 14)


def test_a_scheduled_read_insists_on_the_date_column():
    """It is the Start on every row it makes. A table without it is the wrong
    page, and guessing a position is what the Rating column already punished."""
    app = FakeApp({"head": ["First Name", "Last Name", "Email", "Phone"],
                   "rows": [], "banner": ""})
    with pytest.raises(RuntimeError, match="Date and Time"):
        R._detail_rows(app, R.WANT + (R.DATE_COLUMN,))
    # ...and the showed-up read, which does not use it, still reads fine.
    assert R._detail_rows(app) == []


def test_the_scheduled_read_is_not_the_showed_up_read_with_a_flag():
    """They answer different questions, so one standing in for the other
    seeds a different set of people. The labels must reach the page."""
    import inspect
    src = inspect.getsource(R.read_scheduled_week)
    code = [l for l in src.splitlines() if not l.strip().startswith("#")]
    joined = "\n".join(code)
    assert "SCHEDULED_ROW_LABEL" in joined
    assert "dated=True" in joined


# ------------------------------------------- several rows, one report load

class _FakePage:
    def __init__(self, hrefs, shown):
        self.hrefs, self.shown = hrefs, shown

    def evaluate(self, js, label=None):
        if label is not None:                        # _week_href
            return self.hrefs.get(label)
        return self.shown.strftime("%m/%d/%Y") + " " + self.shown.strftime("%m/%d/%Y")


class _FakeApp:
    def __init__(self, hrefs, shown):
        self.page = _FakePage(hrefs, shown)
        self.opens, self.visited = 0, []

    def open_retention_details(self):
        self.opens += 1

    def _goto_detail(self, href):
        self.visited.append(href)


def test_read_weeks_opens_the_report_once_for_every_row_and_week(monkeypatch):
    """11/23-11/25 the 2nd-round audit re-opened the report for every (row,
    week) -- 30 loads an office -- and was killed at its timeout every day."""
    shown = dt.date(2026, 11, 22)
    href = "detail.cfm?id=X&dt=11/22/2026&dt2=11/28/2026"
    app = _FakeApp({"A": href, "B": href.replace("X", "Y")}, shown)
    monkeypatch.setattr(R, "_checked_rows",
                        lambda app, want, week: [_row("Ada", "F", "a@x.com")])
    weeks = [dt.date(2026, 11, 15), shown]
    got = R.read_weeks(app, "11280", ["A", "B", "Missing"], weeks, log=lambda *a: None)
    assert app.opens == 1
    assert len(app.visited) == 4
    assert "dt=11/15/2026&dt2=11/21/2026" in app.visited[0]
    assert app.visited[1] == href                     # the shown week is not rebuilt
    assert got["Missing"] is None                     # unread, never "empty"
    assert [p["first_name"] for p in got["A"][shown]] == ["Ada"]


# --------------------------------- a page is only an answer once it proves it
#
# 2026-12-01: the 11/30 7pm 2nd-round cleanup read half-drawn / other-week
# detail pages as complete ones and took 447 contacts off six phones. A page
# now has to say it is the week asked for and hold as many rows as it claims.

NOV22 = dt.date(2026, 11, 22)
BANNER = "For Date: Sunday, Nov 22, 2026 - Saturday, Nov 28, 2026 | Total Apps: %d"


def _page(n_rows, total, banner=None):
    rows = [_row("P%d" % i, "X", "p%d@x.com" % i) for i in range(n_rows)]
    return {"head": list(R.WANT), "rows": rows, "drawn": n_rows,
            "banner": banner if banner is not None else BANNER % total,
            "total": str(total)}


class _Pages:
    """A page that answers a different payload on each look."""
    def __init__(self, *payloads):
        self.payloads, self.looks = list(payloads), 0

    def evaluate(self, *a, **k):
        p = self.payloads[min(self.looks, len(self.payloads) - 1)]
        self.looks += 1
        return p


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _checked(*payloads, wait_s=20.0):
    app = FakeApp(None)
    app.page = _Pages(*payloads)
    clock = _Clock()
    rows = R._checked_rows(app, R.WANT, NOV22, wait_s=wait_s, poll_s=1.5,
                           sleep=clock.sleep, clock=clock)
    return rows, app.page.looks


def test_a_complete_page_for_the_right_week_is_read_on_the_first_look():
    rows, looks = _checked(_page(29, 29))
    assert len(rows) == 29 and looks == 1


def test_a_page_still_drawing_is_waited_for_not_taken():
    """36 of 108 is what Raf's office read as at 7pm on 11/30."""
    rows, looks = _checked(_page(36, 108), _page(70, 108), _page(108, 108))
    assert len(rows) == 108 and looks == 3


def test_a_page_that_never_finishes_drawing_raises():
    with pytest.raises(R.DetailNotReady, match="36 of the 108"):
        _checked(_page(36, 108), wait_s=5)


def test_another_weeks_page_raises_instead_of_answering_for_this_one():
    other = "For Date: Sunday, Nov 15, 2026 - Saturday, Nov 21, 2026 | Total Apps: 3"
    with pytest.raises(R.DetailNotReady, match="week of 2026-11-15"):
        _checked(_page(3, 3, banner=other), wait_s=5)


def test_a_page_with_no_banner_is_not_proof_of_anything():
    with pytest.raises(R.DetailNotReady, match="For Date"):
        _checked(_page(3, 3, banner=""), wait_s=0)


def test_an_empty_week_is_an_answer_when_the_page_says_zero():
    rows, _ = _checked(_page(0, 0))
    assert rows == []


def test_no_table_yet_is_waited_for():
    rows, looks = _checked(None, _page(2, 2))
    assert len(rows) == 2 and looks == 2


def test_a_renamed_column_still_raises_at_once_not_after_waiting():
    bad = {"head": ["First", "Last Name", "Email", "Phone"], "rows": [],
           "drawn": 0, "banner": BANNER % 0, "total": "0"}
    with pytest.raises(RuntimeError, match="First Name"):
        _checked(bad)


def test_the_banner_date_reads_both_month_spellings():
    assert R._banner_start(BANNER % 1) == NOV22
    assert R._banner_start("For Date: Sunday, November 22, 2026 | Total Apps: 1") == NOV22
    assert R._banner_start("nothing here") is None


def test_read_weeks_checks_every_page_it_reads(monkeypatch):
    """The audit path, end to end: a week whose page never proves itself
    sinks the read instead of coming back short."""
    shown = NOV22
    href = "detail.cfm?id=X&dt=11/22/2026&dt2=11/28/2026"
    app = _FakeApp({"A": href}, shown)

    def checked(app, want, week):
        if week != shown:
            raise R.DetailNotReady("the detail page drew 36 of the 108")
        return [_row("Ada", "F", "a@x.com")]

    monkeypatch.setattr(R, "_checked_rows", checked)
    with pytest.raises(R.DetailNotReady):
        R.read_weeks(app, "11280", ["A"], [dt.date(2026, 11, 15), shown],
                     log=lambda *a: None)


# --- "no such row" and "a row holding a zero" want opposite answers ---------
# One is a report we could not read; the other is a PROVEN ZERO. The seed
# deliberately does not fall back to the calendar walk (that answers a
# different question), so this error is the end of the line for a funnel --
# and "11280 has no 'Total New Starts Scheduled' row" cannot be acted on. The
# label was probed against both of Raf's funnels on 2026-11-22 and was there,
# so "absent" is the surprising half.


class _SayingPage:
    def __init__(self, says):
        self._says = says

    def evaluate(self, _script, *a):
        if isinstance(self._says, Exception):
            raise self._says
        return self._says


def test_it_reports_a_row_that_is_present():
    page = _SayingPage("the row IS there: [Total New Starts Scheduled | 0]; "
                       "links on it: none")
    got = R._what_the_report_shows(page, "Total New Starts Scheduled")
    assert "the row IS there" in got


def test_it_lists_what_the_report_does_have():
    page = _SayingPage("no such row. the rows it does have start: A / B")
    got = R._what_the_report_shows(page, "Total New Starts Scheduled")
    assert "no such row" in got


def test_it_never_raises():
    """It only ever decorates an error already on its way out."""
    got = R._what_the_report_shows(_SayingPage(RuntimeError("target closed")),
                                   "x")
    assert "would not say" in got


def test_the_raise_carries_the_week_and_the_rows():
    import inspect
    src = inspect.getsource(R.read_week)
    assert "_what_the_report_shows" in src
    assert "report showing" in src
