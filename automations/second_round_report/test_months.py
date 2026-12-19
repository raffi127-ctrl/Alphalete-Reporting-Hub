import datetime as dt

from automations.second_round_report import months as M
from automations.second_round_report import run as R

THR = dt.date(2026, 12, 18)


def _r(cand="X", camp="NDS", who="Lee Stone", day=None, start=None, offered=True, bob=None, showed=False):
    """A made-up Daily Update row; hired (BOB) whenever it has a start day, unless told otherwise."""
    return {"cand": cand, "camp": camp, "who": who, "date2": day, "orient": start, "offered": offered,
            "accepted": (start is not None) if bob is None else bob, "ns_showed": showed}


def _month(S, m, y=2026):
    return next(x for x in S["months"] if x["ym"] == (y, m))


def test_every_campaign_but_verizon_is_att_and_an_unknown_one_is_left_out():
    d, s = dt.date(2026, 10, 5), dt.date(2026, 10, 12)
    rows = [_r(camp=c, day=d, start=s, showed=True) for c in ("NDS", "B2B ATT", "Box", "VERIZON", "Just Energy", "BASE", "Solar")]
    S = M.summarize(rows, THR)
    o = _month(S, 10)
    assert o["AT&T"] == {"offered": 5, "accepted": 5, "scheduled": 5, "showed": 5, "accept_pct": 1.0, "show_pct": 1.0}
    assert (o["Verizon"]["offered"], o["Verizon"]["showed"]) == (1, 1)
    assert S["left_out"] == {("Solar", "offers"): 1, ("Solar", "starts"): 1}


def test_offers_go_by_the_second_round_and_starts_by_the_start_day():
    rows = [_r(day=dt.date(2026, 10, 30), start=dt.date(2026, 11, 2), showed=True), _r(day=dt.date(2026, 10, 30)),
            _r(day=dt.date(2026, 10, 30), offered=False)]
    S = M.summarize(rows, THR)
    assert _month(S, 10)["AT&T"] == {"offered": 2, "accepted": 1, "scheduled": 0, "showed": 0, "accept_pct": 0.5, "show_pct": None}
    assert _month(S, 11)["AT&T"]["scheduled"] == 1 and _month(S, 11)["AT&T"]["showed"] == 1
    assert S["total"]["AT&T"]["offered"] == 2 and S["total"]["AT&T"]["show_pct"] == 1.0


def test_this_month_stops_at_the_last_day_of_the_page():
    rows = [_r(day=dt.date(2026, 12, 10), start=dt.date(2026, 12, 14)), _r(day=dt.date(2026, 12, 11), start=dt.date(2026, 12, 21))]
    d = _month(M.summarize(rows, THR), 12)
    assert d["partial"] and (d["AT&T"]["offered"], d["AT&T"]["accepted"]) == (2, 2)       # both said yes
    assert (d["AT&T"]["scheduled"], d["AT&T"]["showed"]) == (1, 0)                         # 12/21 has not had its day


def test_accepted_is_a_start_day_booked():
    d = dt.date(2026, 1, 6)
    rows = [_r(day=d, start=dt.date(2026, 1, 12), bob=False),        # the BOB column was not in use yet
            _r(day=d, bob=True),                                      # BOB, never booked: not in ApplicantStream at all
            _r(day=d, start=dt.date(2026, 1, 12), bob=False, offered=False)]   # booked, so offered
    j = _month(M.summarize(rows, THR), 1)["AT&T"]
    assert (j["offered"], j["accepted"]) == (2, 2)


def test_verizon_before_verizon_hiring_is_att_and_so_are_its_leaders():
    old, new = dt.date(2026, 6, 18), dt.date(2026, 9, 9)
    S = M.summarize([_r(camp="VERIZON", day=old, start=dt.date(2026, 6, 22)), _r(camp="VERIZON", day=new, start=dt.date(2026, 9, 14)),
                     _r(camp="B2B ATT", who="Nat Brook", day=old)], THR)
    assert _month(S, 6)["AT&T"]["offered"] == 2 and _month(S, 6)["Verizon"]["offered"] == 0
    assert _month(S, 9)["Verizon"]["offered"] == 1


def test_no_campaign_typed_goes_by_what_the_interviewer_was_hiring_for_then():
    feb, sep = dt.date(2026, 2, 5), dt.date(2026, 9, 20)
    known = [_r(camp="Solar", who="Max Rivera", day=feb)] * 3 + [_r(camp="B2B ATT", who="Max Rivera", day=sep)] * 5
    blank = [_r(camp="", who="Max Rivera", day=feb), _r(camp="", who="Max J Rivera", day=sep), _r(camp="", who="", day=feb)]
    rows = known + blank
    M.assign(rows)
    assert [r["mteam"] for r in blank] == ["other", "AT&T", None]


def test_the_table_holds_twelve_months_also_in_january():
    assert M.month_list(THR) == [(2026, m) for m in range(1, 13)]
    assert M.month_list(dt.date(2027, 1, 5))[0] == (2026, 2) and M.month_list(dt.date(2027, 1, 5))[-1] == (2027, 1)
    S = M.summarize([], dt.date(2027, 1, 5))
    assert [m["label"] for m in S["months"]][:1] == ["Feb '26"] and S["months"][-1]["label"] == "Jan '27"
    page = M.render(S, dict(M.GOALS))
    assert "LAST 12 MONTHS" in page and "12 months" in page
    assert "2026 BY MONTH" in M.render(M.summarize([], THR), dict(M.GOALS))


def test_colours_go_by_the_goal_on_the_percent_shown():
    g = 0.55
    assert [M.band(v, g) for v in (0.70, 0.695, 0.69, 0.55, 0.546, 0.54, 0.45, 0.44, 0.0, None)] == \
        ["g2", "g2", "g1", "g1", "g1", "y", "y", "r", "r", "na"]


def test_goals_come_off_the_goals_tab_by_office_and_header():
    hdr = ["Office", "Manager", "BOB", "BOB Conversion", "NS Scheduled", "NS Showed", "New Start Show %"]
    vals = [hdr, ["11,280", "A", 46, "60%", 46, 23, "45%"], [11580, "B", 15, 0.58, 15, 8, "52%"]]
    assert M.goals_from(vals, "11580") == {"accept": 0.58, "show": 0.52}
    assert M.goals_from(vals, "11280") == {"accept": 0.60, "show": 0.45}
    assert M.goals_from(vals, "99999") == M.GOALS and M.goals_from([], "11580") == M.GOALS
    assert M.goals_from([hdr, ["11,580", "B", 15, "", 15, 8, "n/a"]], "11580") == M.GOALS       # nothing usable typed


def test_render_marks_thin_months_and_empty_verizon_months():
    rows = [_r(day=dt.date(2026, 2, 3), start=dt.date(2026, 2, 9), showed=True), _r(day=dt.date(2026, 5, 4)),
            _r(camp="VERIZON", day=dt.date(2026, 10, 5), start=dt.date(2026, 10, 12))]
    page = M.render(M.summarize(rows, THR), dict(M.GOALS))
    assert "100%*" in page and "Runs high" in page and "VERIZON (since September)" in page
    assert "Dec so far" in page and "Goals: accept 55%, show 50%" in page and page.count("%s") == 0


def test_a_broken_months_table_leaves_the_leaders_page_standing():
    from unittest import mock
    with mock.patch.object(M, "read_goals", side_effect=RuntimeError("down")), mock.patch.object(M, "summarize", side_effect=KeyError("x")):
        assert R.months_section([], THR) == ""
    with mock.patch.object(M, "read_goals", side_effect=RuntimeError("down")):
        assert "BY MONTH" in R.months_section([], THR)                       # no goals read: the last known ones
    L = {"lo": dt.date(2026, 11, 23), "teams": {}, "ahead": []}
    assert "BY LEADER <span>&middot; 2ND ROUNDS" in R.render_leaders(L, THR, 4)
    page = R.render_leaders(L, THR, 4, months="<p>months</p>")
    assert "BY LEADER AND BY MONTH" in page
    assert page.index("AT&T leader") < page.index("Verizon leader") < page.index("<p>months</p>")     # Carlos 12/19: below them


def test_a_date_typed_without_a_year_stays_in_2026():
    hdr = ["Campaign", "Name", "Email", "Phone #", "2nd round\nInterview Date", "2nd round ", "2nd show/no show", "Offered",
           "BOB Status", "Orientation Date", "Classroom Retention"]

    class Tab:
        def worksheet(self, _): return self
        def get(self, _): return [hdr, ["NDS", "A", "", "", "1/12"], ["NDS", "B", "", "", "1/12/2027"]]
    for year in (2026, 2027):
        assert [r["date2"] for r in R.read_du(Tab(), year)] == [dt.date(2026, 1, 12), dt.date(2027, 1, 12)]
