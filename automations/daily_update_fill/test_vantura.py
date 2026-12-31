"""Carlos's Daily Update fill (vantura.py): the rules, on made-up people."""
import datetime as dt
import unittest

from automations.daily_update_fill import vantura as V

ROSTERS = {"AT&T": ["Carlos Hidalgo", "Sebastian Avellaneda"], "Verizon": ["Nico Murrugarra"]}
TUE = dt.date(2026, 12, 29)
WED = dt.date(2026, 12, 30)


def rr(first, last, done2="Sebastian Avellaneda", when="12/29/2026 1:00 PM", email=None, phone=None):
    phone = phone or "21455501%02d" % (sum(map(ord, first + last)) % 100)
    return [first, last, email or "%s@example.com" % first.lower(), phone, "", "Admin One", done2, "Indeed",
            when, "AT&T Sales Representative, Dallas, TX"]


def day(roster=(), showed=(), offered=(), bob=(), train=(), tshow=(), cal=()):
    return {"roster": list(roster), "showed": [r[:4] for r in showed], "offered": [r[:4] for r in offered],
            "bob": [r[:4] + ["", "", "", ""] for r in bob], "train": [r[:4] for r in train],
            "tshow": [r[:4] for r in tshow], "cal": list(cal)}


def cal(r, outcome="", follow="", text="", offer=""):
    c = {"first": r[0], "last": r[1], "phone": r[3], "follow": follow, "offer": offer, "outcome": outcome,
         "text": "", "note": text, "tips": ""}
    c.update(V.person(r[0], r[1], "", r[3]))
    return c


NOW = dt.datetime(2026, 12, 30, 16, 0, tzinfo=V.CENTRAL)


class CalendarWords(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(V.cal_result({"outcome": "Brought on Board (Jan 04) | Pause"}, TUE),
                         {"outcome": V.BOB, "start": dt.date(2027, 1, 4)})
        self.assertEqual(V.cal_result({"outcome": "Declined (12-29 1:15 PM)"}, TUE)["outcome"], V.DECLINED)
        self.assertEqual(V.cal_result({"follow": "BOB - Waiting Answer"}, TUE)["outcome"], V.LETTING)
        self.assertEqual(V.cal_result({"follow": "BOB - Called | SMS Sent"}, TUE)["outcome"], V.LM)
        # "Left Message" also chases no-shows: it says nothing about an offer
        self.assertEqual(V.cal_result({"follow": "Left Message"}, TUE)["outcome"], "")
        self.assertEqual(V.cal_result({"outcome": "Reschedule 2nd | Pause"}, TUE)["outcome"], "noshow")

    def test_note_reads_only_going_to(self):
        R = {"AT&T": ["Carlos Hidalgo", "Sebastian Avellaneda", "Nick Smedra", "Diego Borres"],
             "Verizon": ["Nico Murrugarra", "Will Bautista", "Diego Chacon"]}
        vz = lambda n: V.note_verizon({"note": n}, R)
        self.assertTrue(vz("going to VZ NICO || AT&T Wireless Associate (Spanish Required), Arlington, TX"))
        self.assertTrue(vz("going to nico || Verizon Wireless Associate (Spanish Required), Irving, TX"))
        self.assertTrue(vz("going to VZ WILL Bautista || E ntry Level Sales Representative ? Verizon, Mesquite, TX"))
        self.assertFalse(vz("going to sebastian NDS || Verizon Wireless Associate (Spanish Required), Irving, TX"))
        self.assertFalse(vz("going to NDS NICK SMEDRA || E ntry Level Sales Representative ? Verizon, Fort Worth, TX"))
        self.assertFalse(vz("going to diego borres || AT&T Entry Level Customer Representative, DeSoto, TX"))
        self.assertFalse(vz("Verizon Sales Representative, Fort Worth, TX"))
        self.assertFalse(vz("will call back to let me know a time || Verizon Sales Representative, Fort Worth, TX"))
        self.assertFalse(vz(""))

    def test_year_rolls_over(self):
        self.assertEqual(V.parse_day("Jan 04", dt.date(2026, 12, 29)), dt.date(2027, 1, 4))
        self.assertEqual(V.parse_day("12/23/2026"), dt.date(2026, 12, 23))


class NewRows(unittest.TestCase):
    def run_plan(self, data, rows=None, now=NOW):
        rows = rows if rows is not None else []
        return V.plan(data, rows, 100, now, ROSTERS)

    def test_office_words(self):
        a, b, c, d = rr("Ann", "One"), rr("Bo", "Two"), rr("Cy", "Three"), rr("Di", "Four")
        e = rr("Ed", "Five", done2="Admin One")
        data = {TUE: day(roster=[a, b, c, d, e], showed=[a, b, c, d], offered=[a, b, c], bob=[a],
                         cal=[cal(a, "Brought on Board (Jan 04)"), cal(b, follow="BOB - Waiting Answer"),
                              cal(c, "Declined (12-29 2:00 PM)"), cal(d, "First Day of Sales | Decline")])}
        new, _ = self.run_plan(data)
        got = {r["name"]: (r["show"], r["offered"], r["bob"], r["campaign"], r["orient"], r["status"]) for r in new}
        self.assertEqual(got["Ann One"], ("Showed", "Y", "BOB", "NDS", "1/4/2027", "Orientation Scheduled"))
        self.assertEqual(got["Bo Two"], ("Showed", "Y", "Letting us know", "NDS", "", "Not Active"))
        self.assertEqual(got["Cy Three"], ("Showed", "Y", "Declined", "NDS", "", "Not Active"))
        # Carlos 12/31: not called yet (no hire-call follow-up) -> BOB Status blank
        self.assertEqual(got["Di Four"], ("Showed", "", "", "NDS", "", "Not Active"))
        self.assertEqual(got["Ed Five"], ("No Show", "", "", "", "", "Not Active"))
        self.assertEqual([r["row"] for r in new], [100, 101, 102, 103, 104])

    def test_no_show_keeps_the_admin_and_a_clean_ad(self):
        e = rr("Ed", "Five", done2="")
        e[9] = "[Action required] New application for Verizon Sales Representative, Fort Worth, TX"
        new, _ = self.run_plan({TUE: day(roster=[e])})
        self.assertEqual((new[0]["second"], new[0]["ad"]),
                         ("Admin One", "Verizon Sales Representative, Fort Worth, TX"))

    def test_carlos_verizon_note(self):
        a = rr("Ann", "One", done2="CARLOS HIDALGO")
        b = rr("Bo", "Two", done2="CARLOS HIDALGO")
        data = {TUE: day(roster=[a, b], showed=[a, b], offered=[a], bob=[a],
                         cal=[cal(a, "Brought on Board (Jan 04)", text="going to Nico"), cal(b)])}
        new, _ = self.run_plan(data)
        got = {r["name"]: (r["second"], r["campaign"]) for r in new}
        self.assertEqual(got["Ann One"], ("CARLOS HIDALGO", "VERIZON"))
        self.assertEqual(got["Bo Two"], ("CARLOS HIDALGO", "NDS"))

    def test_verizon_leader(self):
        a = rr("Ann", "One", done2="Nico Murrugarra")
        new, _ = self.run_plan({TUE: day(roster=[a], showed=[a])})
        self.assertEqual(new[0]["campaign"], "VERIZON")

    def test_today_waits_for_the_time(self):
        early = rr("Ann", "One", when="12/30/2026 3:45 PM")
        done = rr("Bo", "Two", when="12/30/2026 1:00 PM")
        new, _ = self.run_plan({WED: day(roster=[early, done])})
        self.assertEqual([r["name"] for r in new], ["Bo Two"])

    def test_bob_goes_to_the_latest_interview(self):
        # no-show Monday, rebooked and hired Tuesday: Monday's row stays a no-show
        mon = dt.date(2026, 12, 28)
        a = rr("Ann", "One", when="12/28/2026 1:00 PM")
        a2 = rr("Ann", "One")
        data = {mon: day(roster=[a]), TUE: day(roster=[a2], showed=[a2], offered=[a2], bob=[a2])}
        new, _ = self.run_plan(data)
        got = {r["date2"]: (r["show"], r["bob"]) for r in new}
        self.assertEqual(got[mon], ("No Show", ""))
        self.assertEqual(got[TUE], ("Showed", "BOB"))

    def test_nobody_twice(self):
        a = rr("Ann", "One")
        tab = [{"row": 7, "name": "Ann One", "email": "ann@example.com", "phone": "", "date2": TUE,
                "status": "Not Active", "campaign": "NDS", "ad": "x", "first": "Admin One",
                "second": "Sebastian Avellaneda", "show": "Showed", "offered": "Y", "bob": "LM", "orient": "",
                "orient_d": None, "cr": ""}]
        new, changes = self.run_plan({TUE: day(roster=[a], showed=[a], offered=[a])}, rows=tab)
        self.assertEqual((new, changes), ([], []))


class DaysBefore(unittest.TestCase):
    def tab_row(self, **kw):
        r = {"row": 7, "name": "Ann One", "email": "ann@example.com", "phone": "", "date2": TUE,
             "status": "Not Active", "campaign": "NDS", "ad": "x", "first": "Admin One",
             "second": "Sebastian Avellaneda", "show": "Showed", "offered": "Y", "bob": "LM", "orient": "",
             "orient_d": None, "cr": ""}
        r.update(kw)
        return r

    def test_called_back_and_took_it(self):
        a = rr("Ann", "One")
        tab = [self.tab_row()]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a], bob=[a],
                                      cal=[cal(a, "Brought on Board (Jan 04)")])}, tab, 100, NOW, ROSTERS)
        got = {c["field"]: c["now"] for c in changes}
        self.assertEqual(got, {"bob": "BOB", "orient": "1/4/2027", "status": "Orientation Scheduled"})

    def test_bob_never_taken_off(self):
        a = rr("Ann", "One")
        tab = [self.tab_row(bob="BOB", orient="1/4/2027", orient_d=dt.date(2027, 1, 4),
                            status="Orientation Scheduled")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a],
                                      cal=[cal(a, "Declined (12-30 9:00 AM)")])}, tab, 100, NOW, ROSTERS)
        self.assertEqual(changes, [])

    def test_note_moves_campaign_and_keeps_the_leader(self):
        a = rr("Ann", "One", done2="CARLOS HIDALGO")
        tab = [self.tab_row(second="CARLOS HIDALGO")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a],
                                      cal=[cal(a, text="going to verizon w/ Nico")])}, tab, 100, NOW, ROSTERS)
        self.assertEqual([(c["field"], c["now"]) for c in changes], [("campaign", "VERIZON")])

    def test_not_called_yet_is_blank_then_moves_up(self):
        a, b = rr("Ann", "One"), rr("Bo", "Two")
        data = {TUE: day(roster=[a, b], showed=[a, b], offered=[a],
                         cal=[cal(a, follow="Confirmed"), cal(b, follow="Delay Disqualification")])}
        new, _ = V.plan(data, [], 100, NOW, ROSTERS)
        got = {r["name"]: (r["offered"], r["bob"]) for r in new}
        self.assertEqual(got["Ann One"], ("Y", ""))                    # offered, not called yet
        self.assertEqual(got["Bo Two"], ("N", "Didn't offer them "))   # the leader's "no"
        tab = [self.tab_row(offered="Y", bob="")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a],
                                      cal=[cal(a, follow="BOB - Called | SMS Sent")])}, tab, 100, NOW, ROSTERS)
        self.assertIn(("bob", "LM"), [(c["field"], c["now"]) for c in changes])

    def test_nico_att_note(self):
        """Carlos 12/31: "Yesterday Nico did some that are going to me / att"."""
        a = rr("Ann", "One", done2="Nico Murrugarra")
        b = rr("Bo", "Two", done2="Nico Murrugarra")
        data = {TUE: day(roster=[a, b], showed=[a, b], offered=[a, b], bob=[a, b],
                         cal=[cal(a, "Brought on Board (Jan 04)", text="going to carlos || Verizon Sales Rep, Irving, TX"),
                              cal(b, "Brought on Board (Jan 04)")])}
        new, _ = V.plan(data, [], 100, NOW, ROSTERS)
        got = {r["name"]: (r["second"], r["campaign"]) for r in new}
        self.assertEqual(got["Ann One"], ("Nico Murrugarra", "NDS"))
        self.assertEqual(got["Bo Two"], ("Nico Murrugarra", "VERIZON"))
        tab = [self.tab_row(second="Nico Murrugarra", campaign="VERIZON", bob="BOB", offered="Y")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a], bob=[a],
                                      cal=[cal(a, "Brought on Board (Jan 04)", text="going to AT&T")])},
                            tab, 100, NOW, ROSTERS)
        self.assertIn(("campaign", "NDS"), [(c["field"], c["now"]) for c in changes])

    def test_note_team_att_words(self):
        R = {"AT&T": ["Carlos Hidalgo", "Sebastian Avellaneda"], "Verizon": ["Nico Murrugarra"]}
        for n in ("going to carlos", "going to AT&T", "going to att w/ carlos", "going to NDS", "going to sebastian"):
            self.assertEqual(V.note_team(n, R), "AT&T", n)
        self.assertEqual(V.note_team("going to VZ NICO", R), "Verizon")
        self.assertIsNone(V.note_team("Verizon Sales Representative, Fort Worth, TX", R))
        self.assertTrue(V._noted("Nico Murrugarra") and V._noted("CARLOS HIDALGO"))
        self.assertFalse(V._noted("None") or V._noted("-Select-") or V._noted(""))

    def test_retyped_under_nico_goes_back_to_carlos_verizon(self):
        a = rr("Ann", "One", done2="CARLOS HIDALGO")
        tab = [self.tab_row(second="Nico Murrugarra", campaign="VERIZON")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a],
                                      cal=[cal(a, text="going to Nico")])}, tab, 100, NOW, ROSTERS)
        self.assertEqual([(c["field"], c["now"]) for c in changes], [("second", "CARLOS HIDALGO")])

    def test_late_show_takes_the_leader(self):
        a = rr("Ann", "One", done2="Sebastian Avellaneda")
        tab = [self.tab_row(show="No Show", second="Admin One", offered="", bob="", campaign="")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a])}, tab, 100, NOW, ROSTERS)
        got = {c["field"]: c["now"] for c in changes}
        self.assertEqual(got["show"], "Showed")
        self.assertEqual(got["second"], "Sebastian Avellaneda")
        self.assertEqual(got["offered"], "Y")
        self.assertNotIn("bob", got)           # offered, but no hire call on the calendar yet: blank
        self.assertEqual(got["campaign"], "NDS")

    def test_no_flip_without_a_leader(self):
        a = rr("Ann", "One", done2="Admin One")
        tab = [self.tab_row(show="No Show", second="Admin One", offered="", bob="", campaign="")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a])}, tab, 100, NOW, ROSTERS)
        self.assertEqual(changes, [])

    def test_leader_set_later(self):
        a = rr("Ann", "One", done2="Sebastian Avellaneda")
        tab = [self.tab_row(second="Admin One")]
        _, changes = V.plan({TUE: day(roster=[a], showed=[a], offered=[a])}, tab, 100, NOW, ROSTERS)
        self.assertEqual([(c["field"], c["now"]) for c in changes], [("second", "Sebastian Avellaneda")])

    def test_training_marks(self):
        mon = dt.date(2026, 12, 28)
        a = rr("Ann", "One")
        tab = [self.tab_row(date2=dt.date(2026, 12, 23), bob="BOB", orient="12/28/2026", orient_d=mon,
                            status="Orientation Scheduled")]
        _, changes = V.plan({mon: day(train=[a], tshow=[a])}, tab, 100, NOW, ROSTERS)
        got = {c["field"]: c["now"] for c in changes}
        self.assertEqual(got, {"cr": "Showed To CR", "status": "Showed to Classroom"})


class LeaderPage(unittest.TestCase):
    def test_carlos_verizon_line(self):
        from automations.second_round_report import run as R
        rows = [{"who": "CARLOS HIDALGO", "camp": "VERIZON"}, {"who": "CARLOS HIDALGO", "camp": "NDS"},
                {"who": "Sebastian Avellaneda", "camp": "VERIZON"}]
        R.assign_teams(rows, ROSTERS)
        self.assertEqual([(r["team"], r["shown"]) for r in rows],
                         [("Verizon", "Carlos Hidalgo (Verizon)"), ("AT&T", "Carlos Hidalgo"),
                          ("AT&T", "Sebastian Avellaneda")])


if __name__ == "__main__":
    unittest.main()
