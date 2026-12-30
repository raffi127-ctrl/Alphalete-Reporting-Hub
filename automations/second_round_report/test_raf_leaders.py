"""Raf's office by-leader page, from ApplicantStream lists (made-up people)."""
import datetime as dt
import unittest

from automations.second_round_report import raf_leaders as RL

TUE = dt.date(2026, 12, 29)


class RafFromApplicantStream(unittest.TestCase):
    def test_weeks_ahead(self):
        w = RL.weeks_ahead(TUE)
        self.assertEqual([(x["lo"], x["hi"], x["this_week"]) for x in w][:2],
                         [(dt.date(2026, 12, 30), dt.date(2027, 1, 3), True),
                          (dt.date(2027, 1, 4), dt.date(2027, 1, 10), False)])
        self.assertEqual(len(w), 4)

    def test_summary(self):
        P = lambda d, lbl, who: {"day": d, "label": lbl, "who": who}
        first = dt.date(2026, 12, 7)
        people = [dict(P(TUE, RL.SHOWED, "Tiffani Brown"), offered=True), P(TUE, RL.SHOWED, "TIFFANI BROWN"),
                  P(TUE, RL.OFFERED, "Tiffani Brown"), P(TUE, RL.BOB_L, "Tiffani Brown"),
                  P(dt.date(2026, 12, 28), RL.NS, "Bill Hirwa"), P(dt.date(2026, 12, 28), RL.NS_SHOWED, "Bill Hirwa"),
                  P(dt.date(2027, 1, 4), RL.NS, "Tiffani Brown"),
                  P(dt.date(2026, 12, 1), RL.SHOWED, "Old One")]          # before the window
        L = RL.summarize(people, first, TUE, RL.weeks_ahead(TUE))
        T = L["teams"][RL.TEAM]
        got = {n: (b["conducted"], b["offered"], b["accepted"], ns["scheduled"], ns["showed"]) for n, b, ns, _ in T["leaders"]}
        self.assertEqual(got, {"Tiffani Brown": (2, 1, 1, 0, 0), "Bill Hirwa": (0, 0, 0, 1, 1)})
        self.assertEqual(T["ahead"]["Tiffani Brown"], [0, 1, 0, 0])
        self.assertEqual(T["total"]["conducted"], 2)


    def test_offered_from_the_calendar(self):
        self.assertTrue(RL.cal_offered({"offer": "Yes"}))
        self.assertTrue(RL.cal_offered({"follow": "BOB - Waiting Answer"}))
        self.assertTrue(RL.cal_offered({"outcome": "Declined (12-29 1:15 PM)"}))
        self.assertFalse(RL.cal_offered({"offer": "No", "follow": "BOB - Called | SMS Sent"}))
        self.assertFalse(RL.cal_offered({"follow": "Left Message", "outcome": "First Day of Sales | Decline"}))
        S = {"day": TUE, "label": RL.SHOWED, "who": "X", "email": "", "phone": "2145550101", "name": "ann one"}
        S2 = dict(S, phone="2145550102", name="bo two")
        n = RL.mark_offered([S, S2], {TUE: [{"phone": "2145550101", "name": "Ann One", "offer": "Yes"},
                                            {"phone": "2145550102", "name": "Bo Two", "offer": "No"}]})
        self.assertEqual((S["offered"], S2["offered"], n), (True, False, (0, 1)))

    def test_leader_names(self):
        self.assertEqual(RL.leader("ana Griffin"), "Ana Griffin")
        self.assertEqual(RL.leader("TIFFANI BROWN"), "Tiffani Brown")
        self.assertEqual(RL.leader("12/29/2026 9:00 Am"), RL.NO_LEADER)
        self.assertEqual(RL.leader("Kareem Abdul-Sultan"), "Kareem Abdul-Sultan")

    def test_leader_from_the_2nd_round(self):
        P = lambda d, lbl, who, email: {"day": d, "label": lbl, "who": who, "email": email, "phone": "", "name": ""}
        people = [P(dt.date(2026, 12, 21), RL.ROSTER, "Tiffani Brown", "a@x.com"),
                  P(dt.date(2026, 12, 22), RL.BOB_L, "", "a@x.com"),
                  P(dt.date(2027, 1, 4), RL.NS, "", "a@x.com"),
                  P(dt.date(2026, 12, 22), RL.BOB_L, "", "nobody@x.com")]
        self.assertEqual(RL.fill_leaders(people), 1)
        self.assertEqual([p["who"] for p in people[1:3]], ["Tiffani Brown", "Tiffani Brown"])


if __name__ == "__main__":
    unittest.main()
