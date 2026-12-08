"""The board's rules, which are mostly about what it must NOT do.

Every one of these exists because the thing it forbids would quietly lose work
somebody did by hand, or quietly put a terminated person back on a list that
ends in a payroll record.
"""
from __future__ import annotations

import datetime as dt

import pytest

from automations.icd_onboarding import board as B

SUNDAY = dt.date(2026, 11, 8)   # the board's week starts on a Sunday
MONDAY = SUNDAY                # older name, same week


def _cal(*names):
    return [{"first_name": n.split()[0], "last_name": " ".join(n.split()[1:]),
             "email": n.split()[0].lower() + "@example.com", "phone": "5550100001"}
            for n in names]


# ------------------------------------------------------------- seeding

def test_the_seed_fills_identity_and_nothing_else():
    """Every other column belongs to the automation that owns that step.
    Writing a blank here would be this module claiming to know something."""
    rows = B.seed_rows(_cal("Ada Fournier"), started=MONDAY)
    assert rows[0]["Name"] == "Ada" and rows[0]["Last Name"] == "Fournier"
    assert rows[0]["Start"] == "11/08/2026"
    for col in B.TICKS:
        assert col not in rows[0], "%s is not the seed's to write" % col
    assert B.CLASSROOM not in rows[0], "the classroom is the ICD's to set"


def test_a_second_seed_adds_newcomers_and_rewrites_nobody():
    """Somebody's hand-typed cell is worth more than a tidy re-seed."""
    existing = [dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
                     **{"Blue Ink": "✓", "Final Status": ""})]
    got = B.merge(existing, B.seed_rows(_cal("Ada Fournier", "Bruno Castell"), MONDAY))
    assert [r["Name"] for r in got["add"]] == ["Bruno"]
    assert got["keep"] == 1


def test_somebody_the_icd_marked_off_does_not_come_back():
    """The calendar will go on saying they showed up for training. The board
    is the only thing that knows they left -- that is why it exists."""
    gone = dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
                **{B.TERMINATED_AT: "11/06/2026"})
    got = B.merge([gone], B.seed_rows(_cal("Ada Fournier"), MONDAY))
    assert got["add"] == [], "they were marked off; the seed must not re-add them"
    assert got["left"] == [B.person_key(gone)]


def test_people_are_matched_on_email_not_spelling():
    a = B.seed_rows(_cal("Esme Vance"), MONDAY)[0]
    b = dict(a, Name="Esmé", **{"Last Name": "Vance-Hale"})
    assert B.person_key(a) == B.person_key(b)


# --------------------------------------------------------- hide, never delete

def test_terminated_rows_are_hidden_not_dropped():
    rows = [dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0]),
            dict(B.seed_rows(_cal("Bruno Castell"), MONDAY)[0],
                 **{B.TERMINATED_AT: "11/06/2026"})]
    assert [r["Name"] for r in B.visible(rows)] == ["Ada"]
    assert [r["Name"] for r in B.visible(rows, show_terminated=True)] == ["Ada", "Bruno"]
    assert len(rows) == 2, "the row itself is still there"


# ------------------------------------------------------------- ticks go on

def test_a_tick_is_never_taken_off():
    rows = [dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0], **{"Blue Ink": "✓"}),
            dict(B.seed_rows(_cal("Bruno Castell"), MONDAY)[0])]
    plan = B.tick_plan(rows, "Blue Ink", ["Bruno Castell"])
    assert plan == [1], "only the untouched one"
    assert B.tick_plan(rows, "Blue Ink", []) == [], "nobody named = nothing cleared"


def test_an_already_ticked_row_is_not_rewritten():
    rows = [dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0], **{"Digi Docs": "✓"})]
    assert B.tick_plan(rows, "Digi Docs", ["Ada Fournier"]) == []


# ------------------------------------------- the removal section is inert
#
# A row somebody marked off still exists -- it is how the board answers what
# happened to somebody months later, and it is what stops the seed adding them
# back. Nothing a machine does may change it again.

def test_marked_off_is_asked_in_one_place():
    live = B.seed_rows(_cal("Ada Fournier"), MONDAY)[0]
    off = dict(B.seed_rows(_cal("Bruno Castell"), MONDAY)[0],
               **{B.TERMINATED_AT: "11/12/2026"})
    assert B.marked_off(off) is True
    assert B.marked_off(live) is False
    assert [r["Name"] for r in B.live([live, off])] == ["Ada"]


def test_a_blank_terminated_cell_is_not_marked_off():
    """Including whitespace somebody left behind -- that is not a removal."""
    for said in ("", "   ", None):
        row = dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
                   **{B.TERMINATED_AT: said})
        assert B.marked_off(row) is False, repr(said)


def test_a_tick_never_lands_on_a_row_somebody_marked_off():
    """`names` is a list of PEOPLE and two rows can carry one name, so "who did
    we decide about" and "which cells get written" are different questions.

    Raf's board, 2026-12-08: one new start had eight duplicate rows, all marked
    off the day before, and the live row's Showed Up and Contact Added were
    written onto all nine."""
    rows = [B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
            dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
                 **{B.TERMINATED_AT: "11/12/2026",
                    B.REMOVED_WHY: "Duplicate row"})]
    assert B.tick_plan(rows, "Blue Ink", ["Ada Fournier"]) == [0]


def test_a_marked_off_row_alone_is_ticked_not_at_all():
    rows = [dict(B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
                 **{B.TERMINATED_AT: "11/12/2026"})]
    assert B.tick_plan(rows, "Blue Ink", ["Ada Fournier"]) == []


def test_for_week_still_carries_the_marked_off_rows():
    """`live` is deliberately NOT folded into `for_week`: the panel, the chase
    sheet and `merge` all need them -- `merge` because a row somebody took off
    the board is exactly what stops the seed adding them back."""
    rows = [B.seed_rows(_cal("Ada Fournier"), MONDAY)[0],
            dict(B.seed_rows(_cal("Bruno Castell"), MONDAY)[0],
                 **{B.TERMINATED_AT: "11/12/2026"})]
    assert len(B.for_week(rows, MONDAY)) == 2
    got = B.merge(rows, B.seed_rows(_cal("Ada Fournier", "Bruno Castell"), MONDAY))
    assert got["add"] == [], "a marked-off row must not be re-added"


def test_the_classroom_is_not_a_machine_column():
    """It is the ICD's: they say who goes on which printed sheet."""
    rows = B.seed_rows(_cal("Ada Fournier"), MONDAY)
    with pytest.raises(ValueError, match="not a column a machine may write"):
        B.tick_plan(rows, B.CLASSROOM, ["Ada Fournier"])
    assert B.CLASSROOM not in B.TICKS


def test_there_is_no_final_status_column():
    """Megan, 2026-11-08: "I don't think that we need a final status on this."
    Terminating is something the ICD DOES in the panel, so it is row state and
    never a box on the chart."""
    assert "Final Status" not in B.COLUMNS
    assert B.TERMINATED_AT not in B.COLUMNS


def test_the_identity_columns_are_not_tickable_either():
    rows = B.seed_rows(_cal("Ada Fournier"), MONDAY)
    for col in ("Name", "Email", "Start"):
        with pytest.raises(ValueError):
            B.tick_plan(rows, col, ["Ada Fournier"])


# ------------------------------------------------------------------ the week

def test_the_week_runs_sunday_to_saturday():
    """Megan, 2026-11-09: "every new start scheduled for that week Sunday -
    Sat". Training runs on Saturdays, so a Monday-start week would split a
    Saturday classroom off into the following week's column."""
    sunday, saturday = dt.date(2026, 11, 8), dt.date(2026, 11, 14)
    for day in (sunday, dt.date(2026, 11, 9), saturday):
        assert B.week_label(day) == "11/08/2026", day
    # The day either side belongs to the week either side, not this one.
    assert B.week_label(sunday - dt.timedelta(days=1)) == "11/01/2026"
    assert B.week_label(saturday + dt.timedelta(days=1)) == "11/15/2026"


def test_one_tab_per_office_and_the_week_is_a_column():
    assert B.TAB == "Onboarding"
    assert B.WEEK in B.COLUMNS


def test_the_columns_come_from_the_real_obcl():
    for col in ("Contact Added", "BG Status", "Digi Docs", "Onboarding Quizzes",
                "Blue Ink", "Headshot Photo", "UID Request", "Owner Submit",
                "Added to APEX"):
        assert col in B.COLUMNS


# --------------------------------------------------- the printed chart

def _row(name, classroom="", **steps):
    r = dict(B.seed_rows(_cal(name), MONDAY)[0])
    r[B.CLASSROOM] = classroom
    r.update(steps)
    return r


def test_remaining_lists_only_the_steps_still_outstanding():
    r = _row("Ada Fournier", "A", **{"Blue Ink": "✓", "BG Status": "Passed"})
    left = B.remaining(r)
    assert "Blue Ink" not in left and "BG Status" not in left
    assert "Digi Docs" in left and "Added to APEX" in left
    assert left == [c for c in B.STEPS if c in left], "kept in step order"


def test_a_blank_step_is_a_gap_not_a_quiet_zero():
    """A step nobody can see is a step nobody chases."""
    assert len(B.remaining(_row("Ada Fournier"))) == len(B.steps_for({}))


def test_one_sheet_per_classroom():
    rows = [_row("Ada Fournier", "Tuesday AM"), _row("Bruno Castell", "Tuesday AM"),
            _row("Cora Nilsen", "Thursday PM")]
    got = B.sheets(rows)
    assert [s["classroom"] for s in got] == ["Thursday AM".replace("AM", "PM"), "Tuesday AM"] \
        or [s["classroom"] for s in got] == ["Thursday PM", "Tuesday AM"]
    assert [len(s["people"]) for s in got] == [1, 2]


def test_people_with_no_classroom_land_on_a_sheet_of_their_own_LAST():
    """It is a job to do, not a classroom — it should not head the stack."""
    rows = [_row("Ada Fournier", "Tuesday AM"), _row("Bruno Castell")]
    got = B.sheets(rows)
    assert got[-1]["classroom"] == B.UNASSIGNED
    assert got[-1]["people"][0]["name"] == "Bruno Castell"


def test_the_sheet_leads_with_whoever_has_most_outstanding():
    # THIS ROW'S OWN steps, not the first eight names in STEPS: since
    # 2026-12-05 the eighth is one of Charter's, which an AT&T row never owes,
    # so ticking it would prove nothing about a count.
    rows = [_row("Ada Fournier", "A",
                 **{c: "✓" for c in B.steps_for({})[:8]}),
            _row("Bruno Castell", "A")]
    people = B.sheets(rows)[0]["people"]
    assert people[0]["name"] == "Bruno Castell", "most left first"
    assert people[1]["done"] == 8


def test_somebody_finished_still_appears_with_nothing_left():
    """Dropping them would make the sheet say they left, not that they're done."""
    rows = [_row("Ada Fournier", "A", **{c: "✓" for c in B.STEPS})]
    sheet = B.sheets(rows)[0]
    assert sheet["people"][0]["remaining"] == []
    assert sheet["everyone_done"] is True
    assert sheet["outstanding"] == 0


def test_terminated_people_are_off_the_printout_unless_asked_for():
    rows = [_row("Ada Fournier", "A"),
            _row("Bruno Castell", "A", **{B.TERMINATED_AT: "11/06/2026"})]
    assert [p["name"] for p in B.sheets(rows)[0]["people"]] == ["Ada Fournier"]
    both = B.sheets(rows, show_terminated=True)[0]["people"]
    assert len(both) == 2


# ------------------------------------------------------- the printout itself

def test_each_person_gets_a_checklist_not_a_run_on_line():
    """Megan, 2026-11-08: "what's needed in like a bulleted form that they can
    check off". Ten steps on one comma-separated line is not checkable.

    Counted off THIS ROW'S steps, not the full list: Charter's seven boxes are
    not an AT&T rep's work and never print as a box for them."""
    rows = [_row("Ada Fournier", "Tuesday AM", **{"Blue Ink": "✓"})]
    text = B.print_text(B.sheets(rows))
    boxes = [l for l in text.splitlines() if "[ ]" in l]
    assert len(boxes) == len(B.steps_for(rows[0])) - 1
    assert all(l.count("[ ]") == 1 for l in boxes), "one step per line"
    assert "Blue Ink" not in text, "a done step is not on the list to tick"


def test_the_sheet_is_a_grid_with_a_column_for_every_step():
    """Megan, 2026-11-09: the printed page mimics Raf's OBCL. That is a grid --
    a row per person, a column per step -- so every step gets a head whether or
    not anybody on the page still owes it."""
    rows = [_row("Ada Fournier", "A", **{c: "✓" for c in B.steps_for({})[:7]})]
    html = B.print_html(B.sheets(rows), week="Week of 11.02")
    for step in B.STEPS:
        assert ">%s<" % B.SHORT.get(step, step) in html
    assert "Week of 11.02" in html


def test_an_outstanding_step_leaves_an_empty_cell_to_tick():
    """The leader is holding a pen. A step nobody has done has to print as an
    enterable box, not as a cell with something already in it."""
    rows = [_row("Ada Fournier", "A", **{c: "✓" for c in B.steps_for({})[:7]})]
    html = B.print_html(B.sheets(rows))
    body = html.split("<tbody>")[1]
    # Derived, never a hard 2: the step list grows (OV BG Status landed
    # 2026-11-11) and a count typed in here just starts failing.
    assert body.count("<td class=''></td>") == len(B.steps_for(rows[0])) - 7
    assert body.count("class='on'>✓<") == 7


def test_each_classroom_starts_a_new_sheet_of_paper():
    """One printed sheet per classroom is the request, so the page break is
    not decoration."""
    rows = [_row("Ada Fournier", "Tuesday AM"), _row("Cora Nilsen", "Thursday PM")]
    html = B.print_html(B.sheets(rows))
    assert html.count("class='sheet'") == 2
    assert "page-break-after: always" in html


def test_somebody_finished_prints_with_no_boxes():
    rows = [_row("Ada Fournier", "A", **{c: "✓" for c in B.STEPS})]
    html = B.print_html(B.sheets(rows))
    assert "<td class=''></td>" not in html
    assert "t-done'>done<" in html


def test_a_name_with_an_ampersand_does_not_break_the_page():
    rows = [_row("Ada Fournier", "R&D <b>")]
    html = B.print_html(B.sheets(rows))
    assert "R&amp;D &lt;b&gt;" in html and "<b>" not in html.split("<style>")[1]


# ---------------------------------------------------------- colour coding

def test_the_bands_are_by_how_much_is_left():
    assert B.band_of({"remaining": []}) == "done"
    assert B.band_of({"remaining": ["a"]}) == "close"
    assert B.band_of({"remaining": ["a", "b"]}) == "close"
    assert B.band_of({"remaining": ["a", "b", "c"]}) == "behind"


def test_the_colour_is_never_the_only_thing_saying_it():
    """These get printed. A sheet that says it only in colour says nothing on a
    mono printer, or to anyone who cannot pick the shades apart."""
    # THIS ROW'S OWN steps, not the first eight names in STEPS: since
    # 2026-12-05 the eighth is one of Charter's, which an AT&T row never owes,
    # so ticking it would prove nothing about a count.
    rows = [_row("Ada Fournier", "A",
                 **{c: "✓" for c in B.steps_for({})[:8]}),
            _row("Bruno Castell", "A")]
    html = B.print_html(B.sheets(rows))
    assert "class='t-close'>8/%d<" % len(B.steps_for({})) in html
    assert "class='t-behind'>0/%d<" % len(B.steps_for({})) in html
    text = B.print_text(B.sheets(rows))
    assert "[CLOSE]" in text and "[BEHIND]" in text


def test_every_band_has_a_colour_and_they_differ():
    assert set(B.BAND_COLOUR) == {"done", "close", "behind"}
    washes = {v["wash"] for v in B.BAND_COLOUR.values()}
    assert len(washes) == 3


def test_the_sheet_carries_a_key_so_the_colours_mean_something():
    html = B.print_html(B.sheets([_row("Ada Fournier", "A")]))
    assert "class='key'" in html
    for word in ("done", "close", "behind"):
        assert word in html


# ------------------------------------------------- free-typed classrooms

def test_one_room_typed_four_ways_prints_as_one_sheet():
    """Megan, 2026-11-09: "classrooms would be a free type field and then group
    the same ones together for a print." Grouping on the raw string printed
    four sheets for one classroom, each holding part of the register."""
    rows = [_row("Ada Fournier", "Tuesday AM"),
            _row("Bruno Castell", "tuesday am"),
            _row("Cora Nilsen", " Tuesday AM "),
            _row("Dag Iversen", "Tuesday  AM")]
    pages = B.sheets(rows)
    assert len(pages) == 1
    assert len(pages[0]["people"]) == 4


def test_the_spelling_printed_is_the_one_the_icd_typed():
    """Their own wording is the heading the leader recognises, so grouping
    ignores case and spacing without rewriting either."""
    rows = [_row("Ada Fournier", "Tuesday AM"), _row("Bruno Castell", "tuesday am")]
    assert B.sheets(rows)[0]["classroom"] == "Tuesday AM"


def test_different_rooms_still_get_their_own_sheet():
    rows = [_row("Ada Fournier", "Tuesday AM"), _row("Bruno Castell", "Tuesday PM")]
    assert [p["classroom"] for p in B.sheets(rows)] == ["Tuesday AM", "Tuesday PM"]


def test_the_unassigned_pile_is_still_last():
    rows = [_row("Ada Fournier", ""), _row("Bruno Castell", "zebra room")]
    assert [p["classroom"] for p in B.sheets(rows)][-1] == B.UNASSIGNED


# ------------------------------ Gender: the other column only a person fills

def test_gender_is_NOT_on_the_board():
    """Megan, 2026-11-24: "gender now is just assumed based on name and does
    not belong on the OBCL. It'll only come into play on the Apex fill."

    It was the one column here nobody in the office needed to look at -- not a
    step, nothing waiting on it, and the only reader was ever the Apex record.
    So it is guessed from the first name AT THE MOMENT IT IS TYPED into Apex
    (apex_new_starts.eco_run._genders_for), where somebody is sitting there and
    can fix it, rather than sitting pre-filled on a board nobody was prompted
    to check.
    """
    assert B.GENDER not in B.COLUMNS
    assert B.GENDER not in B.BY_HAND


def test_the_gender_name_is_kept_even_though_the_column_is_gone():
    """Apex still asks `gender_suggest` the same question; only the place the
    answer is produced changed. A board that already has the column keeps its
    answers -- `ensure_columns` only ever appends, so nothing is deleted."""
    assert B.GENDER == "Gender"


def test_gender_is_not_something_an_automation_may_write():
    """Same as Classroom: a guess here lands on a payroll record."""
    assert B.GENDER not in B.TICKS
    assert B.CLASSROOM not in B.TICKS


def test_gender_is_not_counted_as_an_outstanding_step():
    """The printed sheet counts steps, and a blank Gender is not one -- it
    would make every office read as permanently behind."""
    assert B.GENDER not in B.STEPS
    row = {c: "" for c in B.STEPS}
    row.update({"Name": "Ada", "Last Name": "F"})
    assert B.GENDER not in set(B.remaining(row))


class TestFunnelDividers:
    """Several AppStream accounts, one OBCL (Megan 2026-11-20)."""

    def test_the_funnel_rides_along_as_identity(self):
        rows = B.seed_rows(
            [{"first_name": "Jaime", "last_name": "Molina",
              B.FUNNEL: "Algemar Kennel El Paso"},
             {"first_name": "Mirsha", "last_name": "Ruiz"}],
            started=dt.date(2026, 11, 16))
        assert rows[0][B.FUNNEL] == "Algemar Kennel El Paso"
        assert rows[1][B.FUNNEL] == ""          # the office's own account

    def test_a_divider_is_never_mistaken_for_a_person(self):
        d = B.divider_row("11/16/2026", "Algemar Kennel El Paso")
        assert B.is_divider(d)
        assert d.get("Name", "") == ""
        assert d.get("Last Name", "") == ""
        assert "Algemar Kennel El Paso" in d[B.DIVIDER_AT]

    def test_a_divider_carries_the_week_so_it_filters_with_its_block(self):
        # week_label normalises to the week's Sunday -- a divider built with
        # the raw start date would drop out of its own block's filter
        wk = dt.date(2026, 11, 16)
        d = B.divider_row(B.week_label(wk), "Algemar")
        assert B.for_week([d], wk) == [d]

    def test_a_real_person_is_not_a_divider(self):
        assert not B.is_divider({"Name": "Jaime", "Last Name": "Molina"})
        # a hand-typed Classroom is not a divider either
        assert not B.is_divider({"Name": "", "Last Name": "",
                                 B.DIVIDER_AT: "Classroom A"})

    def test_the_funnel_column_is_on_the_board(self):
        assert B.FUNNEL in B.COLUMNS
        # identity, not a step -- no automation ticks it, no person types it
        assert B.FUNNEL not in B.TICKS
        assert B.FUNNEL not in B.BY_HAND


class TestMergeSurvivesAMistypedEmail:
    """The duplicate is between the calendar and the rows ALREADY THERE --
    `merge` is what decides that, and it keyed on the address alone."""

    def _row(self, email, first="Carmen", last="Lopez"):
        return {"Name": first, "Last Name": last, "Email": email}

    def _fresh(self, email, first="Carmen", last="Lopez"):
        return {"first_name": first, "last_name": last, "email": email}

    def test_one_letter_in_the_domain_is_not_a_second_person(self):
        got = B.merge([self._row("carmenlopezcr@icloud.co")],
                      [self._fresh("carmenlopezcr@icloud.com")])
        assert got["add"] == [], "seeded her twice"

    def test_the_same_address_still_matches(self):
        got = B.merge([self._row("a@x.com")], [self._fresh("a@x.com")])
        assert got["add"] == []

    def test_a_genuinely_new_person_is_still_added(self):
        got = B.merge([self._row("a@x.com")],
                      [self._fresh("z@x.com", "Zachary", "Murphy")])
        assert len(got["add"]) == 1

    def test_the_email_is_still_tried_first(self):
        """Same email, different spelling of the name -- still one person."""
        got = B.merge([self._row("a@x.com", "Bob", "Smith")],
                      [self._fresh("a@x.com", "Robert", "Smith")])
        assert got["add"] == []

    def test_a_row_with_no_name_cannot_swallow_anybody(self):
        got = B.merge([{"Name": "", "Last Name": "", "Email": "a@x.com"}],
                      [self._fresh("b@x.com", "Real", "Person")])
        assert len(got["add"]) == 1
