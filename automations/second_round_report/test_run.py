import datetime as dt

from automations.second_round_report import run as R

ROSTERS = {"AT&T": ["Nick Smedra", "Andrew De La Torre", "Nathaly Benitez", "Annett Michell Climaco"],
           "Verizon": ["Will Bautista", "Brandy Ahumada Ruiz", "Gary Van Whitaker", "Jair Hernandez Otero"]}


def test_interviewer_team_by_board_roster():
    assert R.team_of("Nicholas Smedra", ROSTERS) == ("AT&T", "Nick Smedra")          # nickname
    assert R.team_of("William Bautista", ROSTERS) == ("Verizon", "Will Bautista")
    assert R.team_of("Gary Van Whitaker II", ROSTERS) == ("Verizon", "Gary Van Whitaker")   # suffix
    assert R.team_of("Brandy Ahumada", ROSTERS) == ("Verizon", "Brandy Ahumada Ruiz")     # 2nd surname
    assert R.team_of("Jair otero", ROSTERS) == ("Verizon", "Jair Hernandez Otero")
    assert R.team_of("Nathaly Elizabeth Molina Benitez", ROSTERS) == ("AT&T", "Nathaly Benitez")
    assert R.team_of("?", ROSTERS) == (None, None)
    assert R.team_of("Isabella Upegui", ROSTERS) == (None, None)


def test_campaign_fallback():
    assert R.campaign_team("NDS") == "AT&T" and R.campaign_team("B2B ATT") == "AT&T"
    assert R.campaign_team("VERIZON") == "Verizon" and R.campaign_team("Box") is None


def _row(**k):
    base = dict(row=2, cand="X", camp="NDS", who="Nick Smedra", date2=dt.date(2026, 11, 16), orient=None,
                showed=True, noshow=False, offered=True, not_offered=False, accepted=False,
                declined=False, waiting=False, ns_showed=False)
    base.update(k)
    return base


def test_summary_and_day_gaps():
    rows = [_row(cand="A", accepted=True), _row(cand="B", offered=False, not_offered=True),
            _row(cand="C", who="Will Bautista", camp="VERIZON", accepted=True),
            _row(cand="D", showed=False, noshow=True, who="Isabella Upegui", camp=""),
            _row(cand="E", showed=False, offered=False, orient=dt.date(2026, 11, 17), ns_showed=True)]
    R.assign_teams(rows, ROSTERS)
    lo, hi = dt.date(2026, 11, 16), dt.date(2026, 11, 22)
    aps = {dt.date(2026, 11, 16): {"s2": 3, "off": 3, "bob": 2, "nss": 0, "nsh": 0, "b2": 4},
           dt.date(2026, 11, 17): {"s2": 0, "off": 0, "bob": 0, "nss": 1, "nsh": 1, "b2": 0}}
    s = R.summarize(rows, lo, hi, aps)
    assert (s["total"]["conducted"], s["total"]["offered"], s["total"]["accepted"]) == (3, 2, 2)
    assert (s["AT&T"]["conducted"], s["Verizon"]["conducted"]) == (2, 1)
    assert s["ns_total"] == {"scheduled": 1, "showed": 1, "show_pct": 1.0}
    assert s["no_shows"] == 1
    offers = [g for g in s["gaps"] if g["what"] == "offers"]
    assert offers and offers[0]["hint"] == ["B"] and (offers[0]["appstream"], offers[0]["du"]) == (3, 2)
    note = R.offer_note(s)
    assert "off by 1" in note and "B is marked N" in note


def test_closing_pct_is_accepted_over_offered():
    # Carlos 12/30: closing goes off how many got offered the job, not 2nd rounds conducted
    b = R.second_block([_row(accepted=True), _row(), _row(), _row()])
    assert b["close_pct"] == 0.25 and b["offer_pct"] == 1.0
    b = R.second_block([_row(accepted=True), _row(), _row(offered=False), _row(offered=False)])
    assert b["close_pct"] == 0.5 and b["offer_pct"] == 0.5


def test_same_leader_and_carlos():
    assert R.same_leader("Nicholas Smedra", "Nick Smedra", ROSTERS)
    assert R.same_leader("William Bautista", "Will Bautista", ROSTERS)
    assert not R.same_leader("Will Bautista", "Gary Van Whitaker", ROSTERS)
    assert R.is_carlos("Carlos Hidalgo") and R.is_carlos("SELECT=Carlos  Hidalgo") is True
    assert R._clean_who("SELECT=None") == "" and R._clean_who(" Gary  Van Whitaker ") == "Gary Van Whitaker"


def test_leaders_with_appstream_done_by():
    d = dt.date(2026, 11, 16)
    rows = [_row(cand="Ann Lee", accepted=True), _row(cand="Bo Kim"), _row(cand="Cy Do", who="Will Bautista", camp="VERIZON"),
            _row(cand="Di Fox", who="Will Bautista", camp="VERIZON"), _row(cand="Ed Ray", who="Will Bautista", camp="VERIZON")]
    R.assign_teams(rows, ROSTERS)
    asr = [{"Day": d.isoformat(), "Row": "Second Interviews Showed Up", "First": f, "Last": l, "Email": "", "Phone": "",
            "Done By 2nd": who} for f, l, who in (("Ann", "Lee", "Nicholas Smedra"), ("Bo", "Kim", "Carlos Hidalgo"),
                                                  ("Cy", "Do", "Gary Van Whitaker"), ("Di", "Fox", ""))]
    L = R.leaders_summary(rows, d, d, asr, ROSTERS)
    assert L["kinds"] == {"same": 1, "carlos": 1, "other": 1, "blank": 1, "not found": 1}
    att = dict((n, (b, k)) for n, b, ns, k in L["teams"]["AT&T"]["leaders"])
    assert att["Nick Smedra"][0]["conducted"] == 2 and att["Nick Smedra"][1] == {"same": 1, "carlos": 1}
    assert [r["cand"] for r in L["others"]] == ["Cy Do"]
    page = R.render_leaders(L, d, 4)
    assert "Nick Smedra" in page and "Will Bautista" in page
    # Carlos 11/20: no bottom notes box, no AppStream done-by column -- Daily Update numbers only
    assert "class='foot'" not in page and "AppStream" not in page and "Done By" not in page


def test_through_day():
    fri = dt.date(2026, 11, 20)
    assert R.through_day("yesterday", fri) == dt.date(2026, 11, 19)
    assert R.through_day(None, fri) == fri and R.through_day("today", fri) == fri
    assert R.through_day("2026-11-18", fri) == dt.date(2026, 11, 18)


def test_caught_up_through_stops_at_the_last_day_on_the_daily_update():
    wed, thu = dt.date(2026, 11, 18), dt.date(2026, 11, 19)
    rows = [{"showed": True, "date2": wed}] * 11
    asd = {wed: {"s2": 11}, thu: {"s2": 11}}
    assert R.caught_up_through(rows, asd, thu) == wed                      # 11/20: Thursday not typed in yet
    assert R.caught_up_through(rows + [{"showed": True, "date2": thu}] * 10, asd, thu) == thu   # one short is fine
    assert R.caught_up_through(rows, {wed: {"s2": 11}}, thu) == thu        # AppStream shows nothing Thursday
    assert R.caught_up_through(rows, {}, thu) == thu                       # no AppStream log: no step back
    assert R.week_window(wed, 4) == (dt.date(2026, 11, 16), dt.date(2026, 10, 26))
    assert R.week_window(dt.date(2026, 11, 23), 4) == (dt.date(2026, 11, 23), dt.date(2026, 11, 2))


def test_text_routes_one_chain_each():
    from automations.b2b_dispositions import config as C
    # since 11/28 the by-leader picture is a page of the Morning Reports PDF, which goes to both chains
    want = {("cards", "aplayers"): [C.TEXT_GROUP_ALL], ("leaders", "aplayers"): ["BUNDLE:morning:second_rounds"],
            ("leaders", "leaders"): []}
    assert set(R.TEXT_KINDS) == set(want)
    for pc, groups in want.items():
        assert C.TEXT_ROUTES[(R.TEXT_CAMPAIGN, R.TEXT_KINDS[pc])] == groups, pc


def test_text_retry_stops_early_once_every_chain_is_sent():
    """The 9:20 retry after a good 9:00 send returns before any sheet / AppStream read."""
    import json, tempfile
    from pathlib import Path
    from unittest import mock
    state = Path(tempfile.mkdtemp()) / "state.json"
    key = "leaders|4|2026-11-19|full"
    boom = mock.Mock(side_effect=AssertionError("read a sheet"))
    with mock.patch.object(R, "TEXT_STATE", state), mock.patch.object(R, "_sheet", boom):
        state.write_text(json.dumps({key + "|aplayers": "07:45", key + "|leaders": "09:04"}))
        assert R.main(["--view", "leaders", "--through", "2026-11-19", "--text"]) == 0
        state.write_text(json.dumps({key + "|aplayers": "07:45"}))       # A Players only, sent by hand
        assert R.main(["--view", "leaders", "--through", "2026-11-19", "--text", "--to", "aplayers"]) == 0
        try:                                                               # leaders still owed -> does the work
            R.main(["--view", "leaders", "--through", "2026-11-19", "--text"])
            raise RuntimeError("should have read the sheet")
        except AssertionError:
            pass
    assert boom.call_count == 1


# ---- the WE columns (Carlos 12/19): who is scheduled to start. Made-up people. ----

AHEAD_ROSTERS = {"AT&T": ["Lee Stone", "Max Rivera"], "Verizon": ["Nat Brook"]}


def _start(cand, day, who="Lee Stone", camp="NDS", **k):
    """A hired person with a start day (2nd round long ago, so only the starts count)."""
    return _row(cand=cand, who=who, camp=camp, orient=day, date2=dt.date(2026, 10, 1), accepted=True,
                **dict({"ns_marked": False}, **k))


def _ahead(rows, first, through):
    R.assign_teams(rows, AHEAD_ROSTERS)
    L = R.leaders_summary(rows, first, through, [], AHEAD_ROSTERS)
    return L, [("%d/%d" % (w["hi"].month, w["hi"].day), w["this_week"], [r["cand"] for r in w["rows"]]) for w in L["ahead"]]


def test_starts_still_ahead_are_not_in_scheduled_and_get_a_column_per_week():
    sat = dt.date(2026, 12, 18)                                             # Saturday's page, through Friday
    rows = [_start("A", dt.date(2026, 12, 14), ns_marked=True, ns_showed=True), _start("B", dt.date(2026, 12, 14), ns_marked=True),
            _start("C", dt.date(2026, 12, 21)), _start("D", dt.date(2026, 12, 25), who="Nat Brook", camp="VERIZON"),
            _start("F", dt.date(2027, 1, 4)), _start("G", dt.date(2027, 1, 11))]   # over New Year; the 4th week out
    L, ahead = _ahead(rows, dt.date(2026, 11, 23), sat)
    assert L["teams"]["AT&T"]["ns"] == {"scheduled": 2, "showed": 1, "show_pct": 0.5}
    assert ahead == [("12/27", False, ["C", "D"]), ("1/3", False, []), ("1/10", False, ["F"])]
    assert L["teams"]["AT&T"]["ahead"]["Lee Stone"] == [1, 0, 1] and L["teams"]["AT&T"]["ahead_total"] == [1, 0, 1]
    assert L["teams"]["Verizon"]["ahead_total"] == [1, 0, 0]
    # Nat Brook has nothing in the last 4 weeks, only a person still to start: still a line
    assert [n for n, *_ in L["teams"]["Verizon"]["leaders"]] == ["Nat Brook"]
    page = R.render_leaders(L, sat, 4)
    assert "WE 12/27" in page and "WE 1/3" in page and "WE 1/10" in page and "NEXT 3 WEEKS" in page
    assert "still to come" not in page and "WE 12/20" not in page


def test_monday_morning_puts_todays_class_in_the_first_week():
    L, ahead = _ahead([_start("A", dt.date(2026, 12, 21))], dt.date(2026, 11, 23), dt.date(2026, 12, 20))
    assert ahead == [("12/27", False, ["A"]), ("1/3", False, []), ("1/10", False, [])]
    assert L["teams"]["AT&T"]["ns"]["scheduled"] == 0


def test_a_class_later_this_week_gets_its_own_column_and_three_weeks_still_follow():
    tue = dt.date(2026, 12, 21)                                             # Tuesday's page, through Monday
    rows = [_start("A", dt.date(2026, 12, 21), ns_marked=True, ns_showed=True), _start("B", dt.date(2026, 12, 25))]
    L, ahead = _ahead(rows, dt.date(2026, 11, 30), tue)
    assert ahead == [("12/27", True, ["B"]), ("1/3", False, []), ("1/10", False, []), ("1/17", False, [])]
    assert L["teams"]["AT&T"]["ns"]["scheduled"] == 1                      # B has not had a chance to show up
    page = R.render_leaders(L, tue, 4)
    assert "WE 12/27<br>still to come" in page and "THIS WEEK + NEXT 3 WEEKS" in page


def test_a_start_day_nobody_has_marked_waits_instead_of_reading_as_no_shows():
    mon, tue = dt.date(2026, 12, 21), dt.date(2026, 12, 21)
    rows = [_start("A", mon), _start("B", mon), _start("C", mon)]
    L, ahead = _ahead(rows, dt.date(2026, 11, 30), tue)
    assert L["teams"]["AT&T"]["ns"]["scheduled"] == 0 and ahead[0] == ("12/27", True, ["A", "B", "C"])
    rows[0].update(ns_marked=True, ns_showed=True)                          # the day is being typed in: it counts, all of it
    L, ahead = _ahead(rows, dt.date(2026, 11, 30), tue)
    assert L["teams"]["AT&T"]["ns"] == {"scheduled": 3, "showed": 1, "show_pct": 1 / 3}
    assert [w[0] for w in ahead] == ["1/3", "1/10", "1/17"]
    # the week after, a day never marked counts as before: scheduled, nobody showed
    L, _ = _ahead([_start("A", mon)], dt.date(2026, 12, 7), dt.date(2026, 12, 28))
    assert L["teams"]["AT&T"]["ns"] == {"scheduled": 1, "showed": 0, "show_pct": 0.0}


def test_every_booked_start_is_counted_exactly_once_whatever_the_day():
    days = [dt.date(2026, 12, 7) + dt.timedelta(days=i) for i in range(35)]
    for back in range(21):
        through = dt.date(2026, 12, 14) + dt.timedelta(days=back)
        rows = [_start("p%d" % i, d, ns_marked=d <= through and i % 3 > 0) for i, d in enumerate(days)]
        monday, first = R.week_window(through, 4)
        past = R.had_their_day(rows, first, through)
        ahead = [r for w in R.starts_ahead(rows, first, through) for r in w["rows"]]
        last = monday + dt.timedelta(days=6 + 7 * R.WEEKS_AHEAD)
        assert sorted(r["cand"] for r in past + ahead) == sorted(r["cand"] for r in rows if r["orient"] <= last), through
        assert all(r["orient"] <= through for r in past)


def test_one_leader_one_line_when_the_first_name_is_typed_in_full():
    ros = {"AT&T": ["Nat Brook"], "Verizon": ["Nat Brook", "Al Fox"]}
    assert R.board_spelling("Nathaniel Brook", "Verizon", ros) == "Nat Brook"
    assert R.board_spelling("Nathaniel Stone", "Verizon", ros) is None      # another last name
    assert R.board_spelling("Albert Fox", "Verizon", ros) is None           # two letters is not enough to go on
    assert R.board_spelling("Nathaniel", "Verizon", ros) is None and R.board_spelling("Nathaniel Brook", None, ros) is None
    rows = [_row(cand="A", who="Nat Brook", camp="VERIZON"), _row(cand="B", who="Nathaniel Brook", camp="VERIZON")]
    R.assign_teams(rows, {"AT&T": [], "Verizon": ["Nat Brook"]})
    assert [(r["team"], r["shown"], r["how"]) for r in rows] == [("Verizon", "Nat Brook", "interviewer"), ("Verizon", "Nat Brook", "campaign")]


def test_whoever_backed_out_stays_in_the_scheduled_count_before_and_after_the_day():
    """Carlos 12/19: "The people that backed out should still be in scheduled count"."""
    hdr = ["Status", "Secondary Status", "Campaign", "Name", "Email", "Phone #", "2nd round\nInterview Date", "2nd round ",
           "2nd show/no show", "Offered", "BOB Status", "Orientation Date", "Classroom Retention"]
    body = [["Orientation Scheduled", "Confirmed Classroom", "NDS", "A"] + [""] * 7 + ["12/21/2026", ""],
            ["Not Active", "Declined Position", "NDS", "B"] + [""] * 7 + ["12/21/2026", ""],
            ["Not Active", "", "NDS", "C"] + [""] * 7 + ["12/14/2026", "CR No Show"]]

    class Tab:
        def worksheet(self, _): return self
        def get(self, _): return [hdr] + body
    rows = R.read_du(Tab(), 2026)
    assert [(r["ns_marked"], r["ns_showed"]) for r in rows] == [(False, False), (False, False), (True, False)]
    first, fri = dt.date(2026, 11, 23), dt.date(2026, 12, 18)
    R.assign_teams(rows, AHEAD_ROSTERS)
    L = R.leaders_summary(rows, first, fri, [], AHEAD_ROSTERS)
    assert L["teams"]["AT&T"]["ahead_total"] == [2, 0, 0]                    # A, and B who declined
    assert L["teams"]["AT&T"]["ns"] == {"scheduled": 1, "showed": 0, "show_pct": 0.0}   # C, after the day


def test_text_now_goes_to_the_one_chat_asked_for_and_once_a_day():
    import json, tempfile
    from pathlib import Path
    from unittest import mock
    from automations.b2b_dispositions import config as C, text_post as tp
    from automations.day_orchestrator import text_outbox as tob
    assert C.TEXT_ROUTES[(R.TEXT_CAMPAIGN, R.NOW_KINDS["aplayers"])] == [C.TEXT_GROUP_ALL]     # never both, never the bundle
    assert C.TEXT_ROUTES[(R.TEXT_CAMPAIGN, R.NOW_KINDS["leaders"])] == [C.TEXT_GROUP_ATT]
    assert set(R.NOW_KINDS) == set(R.CHAINS)
    d = Path(tempfile.mkdtemp()); png = d / "page.png"; png.write_bytes(b"x"); now = dt.datetime(2026, 12, 19, 9, 5)
    got = []

    def manifest(spec, out_dir, slot):
        got.append(spec); p = d / "m.json"; p.write_text(json.dumps({"kind": spec["kind"]})); return p
    with mock.patch.object(R, "TEXT_STATE", d / "state.json"), mock.patch.object(tp, "write_manifest", manifest), \
            mock.patch.object(tob, "drop") as drop:
        assert R.queue_text(png, "title", "now|2026-12-19|aplayers", R.NOW_KINDS["aplayers"], now) is True
        assert R.queue_text(png, "title", "now|2026-12-19|aplayers", R.NOW_KINDS["aplayers"], now) is False     # the queue retrying it
        assert R.queue_text(png, "title", "now|2026-12-19|aplayers", R.NOW_KINDS["aplayers"], now, force=True) is True
    assert drop.call_count == 2 and {g["kind"] for g in got} == {"second_rounds_now_ap"}
    assert got[0]["by_campaign"] == {"2ND ROUNDS": [str(png)]}

