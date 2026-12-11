"""verizon_nightly: who the evening pass plans for Nicolas's calendar (no browser, no sheet)."""
import datetime as dt

from automations.second_round_report import verizon_nightly as N

NIGHT = dt.date(2026, 12, 8)
ROSTERS = {"AT&T": ["Dana Fox"], "Verizon": ["Nick Murr", "Will Bau"]}


def _row(day, label, first, last, email, phone, who2=""):
    return {"Day": day, "Row": label, "First": first, "Last": last, "Email": email, "Phone": phone, "Done By 2nd": who2}


def _pair(day, first, last, email, phone, who2):
    """A second round that showed: the booking row carries Done By, the showed row does not."""
    return [_row(day, N.BOOKED, first, last, email, phone, who2), _row(day, N.SHOWED, first, last, email, phone)]


def _du(row, cand, who, date2, team, email="", phone="", orient=None, showed=True):
    return {"row": row, "cand": cand, "who": who, "date2": date2, "team": team, "email": email, "phone": phone,
            "orient": orient, "showed": showed}


PULL = (_pair("2026-12-08", "Ann", "Lee", "ann@example.com", "(214) 555-0101", "Nicholas Murr")
        + _pair("2026-12-08", "Bo", "Kim", "bo@example.com", "214-555-0102", "Dana Fox")
        + _pair("2026-12-08", "Cy", "Roe", "cy@example.com", "214-555-0103", "Carlos Hidalgo")
        + _pair("2026-12-08", "Di", "Poe", "di@example.com", "214-555-0104", "William Bau")
        + [_row("2026-12-08", N.BOOKED, "Ed", "Noshow", "ed@example.com", "214-555-0105", "Nicholas Murr"),
           _row("2026-12-10", N.STARTS, "Ann", "Lee", "ANN@example.com", "", "")])


def _first_day(first, last, phone, time):
    """A row of Carlos's first-day list, as calendar_starts reads it."""
    return {"n": 1, "cells": [time, first, last, phone, "", ""], "fname": "", "lname": "", "mail": "", "radios": [],
            "links": [], "selects": []}


def _plan(pull=PULL, du=(), tab=(), aliases=()):
    return {p["first"]: p for p in N.build(NIGHT, list(pull), list(du), ROSTERS, list(tab), list(aliases))}


def test_tonights_verizon_second_rounds_are_added_and_the_rest_are_not():
    p = _plan()
    assert sorted(p) == ["Ann", "Bo", "Cy", "Di"]                       # Ed was booked but did not show
    assert p["Ann"]["plan"] == "add" and p["Ann"]["start"] == "2026-12-10" and "brought on board for 2026-12-10" in p["Ann"]["why"]
    assert p["Di"]["plan"] == "add" and p["Di"]["start"] == "" and "no start date yet" in p["Di"]["why"]
    assert p["Bo"]["plan"] == "skip" and "AT&T" in p["Bo"]["why"]
    assert p["Cy"]["plan"] == "wait" and "Carlos" in p["Cy"]["why"]      # his on purpose: the Daily Update decides


def test_nobody_is_planned_twice():
    tab = [{"first": "Ann", "last": "Lee", "email": "", "phone": "2145550101", "status": "done", "start_date": "2026-12-10", "rownum": 16}]
    p = _plan(tab=tab)
    assert p["Ann"]["plan"] == "skip" and "already" in p["Ann"]["why"] and p["Ann"]["tab_row"] == 16
    twice = PULL + _pair("2026-12-08", "Ann", "Lee", "ann@example.com", "2145550101", "Nicholas Murr")
    assert len([x for x in N.build(NIGHT, twice, [], ROSTERS, []) if x["first"] == "Ann"]) == 1


def test_the_daily_update_brings_in_the_ones_marked_under_carlos_a_day_late():
    pull = PULL + [_row("2026-12-07", N.BOOKED, "Flo", "Ray", "flo@example.com", "2145550106", "Carlos Hidalgo")]
    du = [_du(40, "Flo Ray", "Nick Murr", dt.date(2026, 12, 7), "Verizon", "flo@example.com", "", dt.date(2026, 12, 9)),
          _du(41, "Cy Roe", "Will Bau", dt.date(2026, 12, 8), "Verizon", "cy@example.com"),
          _du(42, "Gus Old", "Nick Murr", dt.date(2026, 12, 1), "Verizon", "gus@example.com", "2145550107"),   # before the first night
          _du(43, "Hal Att", "Dana Fox", dt.date(2026, 12, 7), "AT&T", "hal@example.com", "2145550108"),
          _du(44, "Ann Lee", "Nick Murr", dt.date(2026, 12, 8), "Verizon", "ann@example.com")]
    p = _plan(pull=pull, du=du)
    assert "Gus" not in p and "Hal" not in p
    flo = p["Flo"]
    assert flo["plan"] == "add" and flo["phone"] == "2145550106" and flo["start"] == "2026-12-09"       # phone from ApplicantStream
    assert "dated tonight, not 2026-12-07" in flo["why"] and flo["source"] == "Daily Update row 40"
    assert p["Cy"]["plan"] == "add" and p["Cy"]["source"] == "Daily Update row 41"                      # no longer waiting
    assert p["Ann"]["source"] == "ApplicantStream"                                                      # not doubled by the Daily Update


def test_a_start_date_that_comes_later_brings_them_on_board():
    tab = [{"first": "Flo", "last": "Ray", "email": "flo@example.com", "phone": "2145550106", "status": "2nd only",
            "start_date": "", "rownum": 17}]
    du = [_du(40, "Flo Ray", "Nick Murr", dt.date(2026, 12, 7), "Verizon", "flo@example.com", "2145550106", dt.date(2026, 12, 10))]
    p = _plan(du=du, tab=tab)["Flo"]
    assert p["plan"] == "bring on board" and p["start"] == "2026-12-10" and p["tab_row"] == 17
    gone = [_du(40, "Flo Ray", "Nick Murr", dt.date(2026, 12, 7), "Verizon", "flo@example.com", "2145550106", dt.date(2026, 12, 8) - dt.timedelta(days=0))]
    assert _plan(du=gone, tab=tab)["Flo"]["plan"] == "bring on board"                                    # a start today is still allowed
    past = [_du(40, "Flo Ray", "Nick Murr", dt.date(2026, 12, 4), "Verizon", "flo@example.com", "2145550106", dt.date(2026, 12, 7))]
    assert "Flo" not in _plan(du=past, tab=tab)                                                         # older than the first night


def test_a_person_the_form_cannot_take_is_skipped_with_the_reason():
    pull = _pair("2026-12-08", "Ivy", "Nophone", "ivy@example.com", "555", "Nick Murr")
    p = _plan(pull=pull)["Ivy"]
    assert p["plan"] == "skip" and "ten-digit phone" in p["why"]


def test_done_by_uses_the_alias_tabs_spelling():
    aliases = [["William Bau", "William Baltist"], ["", "Nobody"]]
    p = _plan(aliases=aliases)
    assert p["Di"]["done_by"] == "William Baltist"                       # the list's own spelling
    assert p["Ann"]["done_by"] == "Nicholas Murr"                        # no alias: the name as given
    assert N.leader_for("Will Bau", aliases, ROSTERS) == "William Baltist"


def test_the_rows_written_for_calendar_add():
    plan = N.build(NIGHT, list(PULL), [], ROSTERS, [])
    N.set_times(plan, {"2026-12-10": [_first_day("Ann", "Lee", "(214) 555-0101", "10:00 AM")]})
    rows = N.add_rows(plan, NIGHT)
    assert [r[1] for r in rows] == ["Ann", "Di"] and all(len(r) == 15 for r in rows)
    ann, di = rows
    assert ann[0] == "N 12/08 #1" and ann[5:8] == ["Indeed", "2026-12-10", "10:00 AM"] and ann[12] == "Nicholas Murr" and ann[14] == "2026-12-08"
    assert di[6:8] == ["", ""] and di[8:12] == ["", "", "", ""]
    assert N.counts(plan) == "2 add, 1 wait, 1 skip"
    assert len(N.plan_rows(plan, NIGHT, "t")[0]) == len(N.PLAN_HEADER)


def test_a_start_with_no_time_on_carloss_calendar_is_not_entered_yet():
    build = lambda tab=(): N.build(NIGHT, list(PULL), [], ROSTERS, list(tab))
    ann_of = lambda plan: next(p for p in plan if p["first"] == "Ann")
    plan = build()
    N.set_times(plan, {"2026-12-10": [_first_day("Someone", "Else", "(214) 555-0199", "12:00 PM")]})
    ann = ann_of(plan)
    assert ann["plan"] == "add" and ann["start"] == "" and "no time" in ann["why"]           # second round only, never a guessed time
    assert N.add_rows(plan, NIGHT)[0][6:8] == ["", ""]
    tab = [{"first": "Ann", "last": "Lee", "email": "ann@example.com", "phone": "2145550101", "status": "2nd only",
            "start_date": "", "rownum": 7}]
    later = build(tab)
    assert ann_of(later)["plan"] == "bring on board"
    N.set_times(later, {})
    assert ann_of(later)["plan"] == "wait" and "no time" in ann_of(later)["why"]
    again = build(tab)
    N.set_times(again, {"2026-12-10": [_first_day("Ann", "Lee", "(214) 555-0101", "2:00 PM")]})
    assert ann_of(again)["plan"] == "bring on board" and ann_of(again)["start_time"] == "2:00 PM"


def test_which_report_rows_are_opened_for_a_day():
    f = N.labels_for(NIGHT)
    assert f(NIGHT) == [N.BOOKED, N.SHOWED] and f(NIGHT - dt.timedelta(days=1)) == [N.BOOKED] and f(NIGHT + dt.timedelta(days=3)) == [N.STARTS]



def test_someone_hired_days_after_their_second_round_is_brought_on_board():
    # second round 12/1 (outside the week the Daily Update is read for), stopped at "second round only";
    # a start shows up for them now -> brought on board, on their own calendar day
    tab = [{"first": "Gus", "last": "Hall", "email": "gus@example.com", "phone": "2145550107", "status": "2nd only",
            "start_date": "", "calendar_day": "2026-12-01", "leader": "Nicolas Murrugarra", "rownum": 21}]
    pull = PULL + [_row("2026-12-12", N.STARTS, "Gus", "Hall", "gus@example.com", "", "")]
    g = {p["first"]: p for p in N.build(NIGHT, pull, [], ROSTERS, tab)}["Gus"]
    assert g["plan"] == "bring on board" and g["start"] == "2026-12-12" and g["tab_row"] == 21
    # no start anywhere yet ("letting us know"): nothing is planned for them
    assert "Gus" not in {p["first"] for p in N.build(NIGHT, PULL, [], ROSTERS, tab)}
    # the Daily Update's orientation date is enough too
    du = [_du(99, "Gus Hall", "Nick Murr", dt.date(2026, 12, 1), "Verizon", email="gus@example.com", orient=dt.date(2026, 12, 14))]
    g = {p["first"]: p for p in N.build(NIGHT, PULL, du, ROSTERS, tab)}["Gus"]
    assert g["plan"] == "bring on board" and g["start"] == "2026-12-14"


def test_the_training_days_whose_marks_are_copied_are_last_weeks_starts_of_ours():
    tab = [{"status": "done", "start_date": "2026-12-07"}, {"status": "done", "start_date": "2026-12-08"},
           {"status": "done", "start_date": "2026-12-14"}, {"status": "2nd only", "start_date": ""},
           {"status": "done", "start_date": "2026-11-20"}, {"status": "stopped", "start_date": "2026-12-08"}]
    assert N.start_days(tab, NIGHT) == [dt.date(2026, 12, 7), dt.date(2026, 12, 8)]


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
