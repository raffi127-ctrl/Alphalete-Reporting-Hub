"""The selection rule, on a board built to break it.

The whole report turns on one question -- is this person still with us? -- and
getting it wrong costs a real person a payroll record or puts one there for
somebody who left on Tuesday. So the cases here are the ones the live board
actually produced on WE 9.6, plus the shapes that would silently break a
positional reader.
"""
from __future__ import annotations

import pytest

from automations.apex_new_starts import board as BRD

# A miniature tab with the same SHAPE as the real one: row 1 carries the
# roster's per-rep titles and its MON..SUN day blocks, then the roster, then the
# 'New Starts/Raf' label, its own weekday header, a 'Roll Call' sub-header, and
# the box rows. Column positions here are nothing like the live board's on
# purpose -- if anything reads by index instead of by label, these tests fail.
def _grid():
    width = 40
    def row(pairs):
        r = [""] * width
        for c, v in pairs.items():
            r[c - 1] = v
        return r

    g = []
    # row 1: per-rep column titles + the roster's day blocks (4 wide here)
    g.append(row({6: "Start Date", 7: "# Days Worked", 8: "Termination Date",
                  10: "MON", 14: "TUES", 18: "WED", 22: "THURS", 26: "FRI",
                  30: "SAT", 34: "SUN"}))
    g.append(row({2: "#", 3: "WE 8/31- 9/6"}))            # roster header
    for i, name in enumerate(["Tenured One", "Tenured Two", "Tenured Three",
                              "Tenured Four", "Tenured Five"]):
        g.append(row({2: str(i + 1), 3: name}))
    g.append(row({3: "New Starts/Raf"}))                   # box label
    g.append(row({3: "Classroom", 4: "Trainers", 5: "Email", 9: "Location",
                  11: "Team", 12: "Monday", 16: "Tuesday", 20: "Wednesday",
                  24: "Thursday", 28: "Friday", 32: "Saturday",
                  36: "Reason Lost "}))
    g.append(row({12: "Roll Call", 16: "Roll Call", 20: "Roll Call",
                  24: "Roll Call", 28: "Roll Call", 32: "Roll Call"}))
    return g, row


def _people(rows):
    g, row = _grid()
    g.extend(row(r) for r in rows)
    return BRD.read_box(g, "Sales Board WE 9.6")


DAYS = {0: 12, 1: 16, 2: 20, 3: 24, 4: 28, 5: 32}


def _person(name, roll, extra=None):
    r = {3: name}
    r.update({DAYS[d]: v for d, v in roll.items()})
    r.update(extra or {})
    return r


def test_working_new_start_is_added():
    people = _people([_person("Caitlin Jeter",
                              {0: "CR", 1: "Hwk1C", 2: "Here", 3: "Here"},
                              {4: "Nima Aweida", 9: "Midlothian"})])
    add, skipped = BRD.to_add(people)
    assert [p.name for p in add] == ["Caitlin Jeter"]
    assert not skipped
    assert add[0].trainer == "Nima Aweida"
    assert add[0].location == "Midlothian"


def test_terminated_anywhere_in_the_week_is_skipped():
    """The rule is 'terminated ANYWHERE in the week', not 'terminated today' --
    somebody who went on Tuesday still reads Terminated on Thursday, and
    somebody terminated on Saturday must not be added on Friday either."""
    people = _people([
        _person("Gone Tuesday", {0: "CR", 1: "Terminated", 2: "Terminated"}),
        _person("Gone Saturday", {0: "CR", 1: "Here", 5: "Terminated"}),
    ])
    add, skipped = BRD.to_add(people)
    assert not add
    assert [why for _, why in skipped] == ["terminated Tuesday",
                                           "terminated Saturday"]


def test_ona_is_not_a_termination():
    """Megan, 2026-09-03: O-NA is off/NA -- 'more than likely terminated but
    isn't 100% yet'. So they are added, and flagged so a human looks."""
    people = _people([_person("Winnisha Higgins",
                              {0: "CR", 1: "Hwk1C", 2: "Off", 3: "O-NA"})])
    add, _ = BRD.to_add(people)
    assert [p.name for p in add] == ["Winnisha Higgins"]
    assert add[0].ona is True
    assert add[0].terminated is False


def test_skip_ona_holds_them_back():
    people = _people([_person("Winnisha Higgins", {0: "CR", 3: "O-NA"})])
    add, skipped = BRD.to_add(people, include_ona=False)
    assert not add
    assert "O-NA" in skipped[0][1]


def test_ona_and_terminated_reads_as_terminated():
    """A week that holds both marks is a termination. O-NA on Wednesday and
    Terminated on Thursday is somebody who went."""
    people = _people([_person("Both Marks", {2: "O-NA", 3: "Terminated"})])
    add, skipped = BRD.to_add(people)
    assert not add and skipped[0][1] == "terminated Thursday"


def test_the_box_ends_at_the_first_blank_name():
    """Below the box sits 'Leadership Promotions from this week'. Reading past
    the blank row would add a section heading to payroll."""
    g, row = _grid()
    g.append(row(_person("Real Person", {0: "CR"})))
    g.append(row({}))
    g.append(row({3: "Leadership Promotions from this week"}))
    g.append(row({3: "Somebody Promoted"}))
    people = BRD.read_box(g, "t")
    assert [p.name for p in people] == ["Real Person"]


def test_case_and_spacing_dont_matter():
    people = _people([_person("Loud Exit", {1: "  TERMINATED  "})])
    assert people[0].terminated is True


def test_missing_weekday_columns_is_a_refusal_not_an_empty_week():
    """Without the day columns every single person reads as 'not terminated'.
    That must raise, not quietly return the whole box."""
    g, row = _grid()
    # blank out the box's weekday header row
    g[8] = [""] * len(g[8])
    g[8][3 - 1] = "Classroom"
    g.append(row(_person("Anyone", {0: "CR"})))
    with pytest.raises(Exception):
        BRD.read_box(g, "t")


def test_the_hire_date_is_the_classroom_day_not_just_monday():
    """Megan, 2026-09-03: the hire date is where they're marked CR. Usually
    that IS Monday, but a late add starts mid-week and their record has to say
    the day they actually started."""
    import datetime as dt
    people = _people([
        _person("Started Monday", {0: "CR", 1: "Hwk1C", 2: "Here"}),
        _person("Added Wednesday", {2: "CR", 3: "Here"}),
    ])
    for p in people:
        p.week_start = dt.date(2026, 8, 31)      # Monday of WE 9.6
    assert people[0].hire_date == dt.date(2026, 8, 31)
    assert people[1].hire_date == dt.date(2026, 9, 2)


def test_no_classroom_day_falls_back_to_that_monday():
    """Megan, 2026-09-10: "CR=Classroom = day 1 - would be the date of that
    Monday". Three people on WE 9.13 had no CR -- absent on the Monday, there
    on the Tuesday -- and came through with no hire date at all. The Monday is
    the answer, flagged as assumed rather than passed off as read."""
    import datetime as dt
    people = _people([_person("Carried Over", {0: "", 1: "Hwk1C"})])
    people[0].week_start = dt.date(2026, 8, 31)
    assert people[0].hire_date == dt.date(2026, 8, 31)
    assert people[0].hire_assumed is True

    marked = _people([_person("Late Start", {0: "", 1: "CR"})])
    marked[0].week_start = dt.date(2026, 8, 31)
    assert marked[0].hire_date == dt.date(2026, 9, 1), \
        "a CR on the Tuesday still means the Tuesday"
    assert marked[0].hire_assumed is False


def test_the_week_monday_comes_off_the_tab_name():
    import datetime as dt
    assert BRD.tab_monday("Sales Board WE 9.6",
                          dt.date(2026, 9, 3)) == dt.date(2026, 8, 31)
    assert BRD.tab_monday("not a week tab") is None


def test_gender_comes_off_the_board_not_off_a_name():
    """Apex requires a gender on the employee profile and no form this report
    reads asks for one, so Megan added a column (2026-09-03). A blank cell
    stays blank -- a name is not evidence of anything."""
    import datetime as dt
    from automations.apex_new_starts import run as RUN
    g, row = _grid()
    g[8][40 - 1] = "Gender"                     # far right of the box header
    g.append(row({3: "Ann Lee", DAYS[0]: "CR", 40: "Female"}))
    g.append(row({3: "Pat Ray", DAYS[0]: "CR"}))
    people = BRD.read_box(g, "Sales Board WE 9.6", dt.date(2026, 9, 3))
    assert [p.gender for p in people] == ["Female", ""]
    assert RUN._gender("f") == "Female" and RUN._gender("M") == "Male"
    assert RUN._gender("") == ""


def test_a_bare_T_is_a_termination_too():
    """Megan, 2026-09-09: "if they get marked T, then we don't need to worry
    about them". This reader only looked for the WORD, so a T-marked person
    would have been added to payroll while terminated_reps -- reading the same
    box -- filed them as gone. Two reports, one box, opposite answers."""
    people = _people([
        _person("Marked With A T", {0: "CR", 1: "Hwk1C", 2: "T"}),
        _person("Spelled Out", {0: "CR", 1: "Terminated"}),
        _person("Still Here", {0: "CR", 1: "Hwk1C", 2: "Here"}),
    ])
    add, skipped = BRD.to_add(people)
    assert [p.name for p in add] == ["Still Here"]
    assert [why for _, why in skipped] == ["terminated Wednesday",
                                           "terminated Tuesday"]


def test_a_bare_T_does_not_swallow_ordinary_roll_call_values():
    """'T' matches EXACTLY. The box is full of values that start with or
    contain a t, and none of them mean gone."""
    for value in ("Here", "Terminate", "Late", "Off", "O-NA", "NoShow",
                  "Hwk1C", "CR", "STF"):
        people = _people([_person("Someone", {0: value})])
        expected = value.lower().startswith("terminat")
        assert people[0].terminated is expected, value


def test_a_week_that_is_over_adds_nobody():
    """Only THIS week's new starts go into Apex.

    Megan, 2026-12-12: "we should only be adding from THIS week". Three
    things could put an old week in front of the run -- `pick_tab` falls back
    to the newest tab when this week's has not been made yet, `--date`
    pretends it is another day, and `--tab` names one outright -- and none of
    them should turn a September new start into a December payroll record.
    The alert for a long-over week was already quietened; the button still
    carried the people, which is the half that mattered.

    Nobody VANISHES: they move to `skipped` with the reason, like every
    other hold.
    """
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import run as RUN

    old = dt.date.today() - dt.timedelta(days=90)
    old -= dt.timedelta(days=old.weekday())        # that week's Monday
    person = BRD.Candidate(name="Ada Fournier", trainer="", email="",
                           location="", team="", reason_lost="",
                           roll={0: "CR"}, tab="t", row=1, week_start=old)

    real_load, real_hires = BRD.load, RUN.BID.for_people
    BRD.load = lambda today, tab=None: ("Sales Board WE old", [person])
    RUN.BID.for_people = lambda people: {}
    try:
        _title, add, skipped, _hires = RUN.gather(dt.date.today())
    finally:
        BRD.load, RUN.BID.for_people = real_load, real_hires

    assert add == [], add
    assert any(c.name == "Ada Fournier" and "week of" in why
               for c, why in skipped), skipped


def test_a_week_the_admin_picked_is_added_even_though_it_is_over(monkeypatch):
    """Megan, 2026-12-14: "we should be able to pick the WE on the obcl ext
    and add to apex that group at any time". The hazard the week gate was
    built for is an INFERRED week -- a newest-tab fallback, a pretended
    date, a tab named on a command line nobody is watching. A week a person
    picked off the extension's own list is none of those, and Apex is where
    a cohort that started before the week turned over gets finished.
    """
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import run as RUN

    over = dt.date.today() - dt.timedelta(days=90)
    over -= dt.timedelta(days=over.weekday())
    who = BRD.Candidate(name="Picked Week", trainer="", email="",
                        location="", team="", reason_lost="",
                        roll={0: "CR"}, tab="t", row=1,
                        week_start=over)

    monkeypatch.setattr(BRD, "load", lambda *a, **k: ("WE old", [who]))
    monkeypatch.setattr(BRD, "to_add", lambda *a, **k: ([who], []))
    monkeypatch.setattr(RUN.BID, "for_people", lambda *a, **k: {})

    _t, add, skipped, _h = RUN.gather(dt.date.today(), chosen_week=True)
    assert [c.name for c in add] == ["Picked Week"], (add, skipped)

    _t, add2, skipped2, _h = RUN.gather(dt.date.today())
    assert add2 == [], add2
    assert any("week of" in str(r) for _c, r in skipped2), skipped2
