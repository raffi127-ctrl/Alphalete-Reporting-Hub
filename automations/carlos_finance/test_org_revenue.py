import datetime as dt
import unittest

from automations.carlos_finance import org_revenue as O

D = [[" ICD ", " Active ", " Campaign ", " ORG ", " Total ", " 12.20.26 ", " 12.13.26 "],
     [" Khalil Mansour ", " YES ", "", "", "", "$55,628.00", "$44,408.00"],
     [" Roshan Amin Ahmad ", " YES ", "", "", "", "$36,111.00", "$35,469.00"],
     [" Carlos Hidalgo TX ", " YES ", "", "", "", "$22,917.00", "$23,727.00"],
     [" Total - Raf ", "", "", "", "", "$9,999,999.00"],
     [" Not An ICD ", "", "", "", "", "$1.00"]]
OV = [["Dec 20, 2026", "Dec 26, 2026", "P13", "Khalil Mansour", "x", "$2,443.98"],
      ["Dec 20, 2026", "Dec 26, 2026", "P13", "Roshan Ahmad", "x", "$461.06"],
      ["Dec 20, 2026", "Dec 26, 2026", "P13", "Carlos Hidalgo", "x", "$1,302.30"],
      ["Dec 13, 2026", "Dec 19, 2026", "P13", "Khalil Mansour", "x", "$2,015.33"],
      ["Jun 1, 2026", "Jun 6, 2026", "P6", "Cinthya Reyes", "x", "$100.00"]]
CR = [["Nov", "Nicolas Murrugarra", "x", "12/13/2026", "1290", "", ""],
      ["Nov", "Nicolas Murrugarra", "x", "Period Total", "9999", "", ""],
      ["Nov", "Override Grand Total To Icd", "", "12/13/2026", "1290", "", ""]]


class OrgRevenueTests(unittest.TestCase):
    def setUp(self):
        self.dd, self.ddn = O.bulletin_dd(D)
        self.ov, self.ovn = O.overrides(OV, CR)
        self.b = O.build(self.dd, self.ddn, self.ov, self.ovn, {"khalilmansour": "7%"}, dt.date(2026, 12, 25))

    def test_names_line_up(self):
        self.assertEqual(O.key("Roshan Amin Ahmad"), O.key("Roshan Ahmad"))
        self.assertEqual(O.key(" Carlos Hidalgo TX "), O.key("Carlos Hidalgo"))
        self.assertEqual(O.key("Ryan McSpadden"), O.key("Ryan Mcspadden"))

    def test_bulletin_stops_at_totals(self):
        self.assertNotIn(O.key("Not An ICD"), self.dd)
        self.assertEqual(self.dd["khalilmansour"][dt.date(2026, 12, 20)], 55628.0)

    def test_credico_counted_once(self):
        self.assertEqual(dict(self.ov["nicolasmurrugarra"]), {dt.date(2026, 12, 13): 1290.0})
        self.assertNotIn(O.key("Override Grand Total To Icd"), self.ov)

    def test_sorted_by_newest_week(self):
        self.assertEqual([r["key"] for r in self.b["dd"]["rows"]][:3], ["khalilmansour", "roshanahmad", "carloshidalgo"])

    def test_generations(self):
        self.assertEqual({r["key"] for r in self.b["first"]["rows"]}, {"khalilmansour", "nicolasmurrugarra", "carloshidalgo"})
        self.assertEqual({r["key"] for r in self.b["depth"]["rows"]}, {"roshanahmad"})
        self.assertEqual(next(r for r in self.b["first"]["rows"] if r["key"] == "nicolasmurrugarra")["rate"], "Credico")

    def test_no_dd_but_rate_shows_tableau_commission(self):
        ov = {k: dict(v) for k, v in self.ov.items()}
        ov["davidmartinez"] = {dt.date(2026, 12, 20): 434.70}
        b = O.build(self.dd, self.ddn, ov, dict(self.ovn, davidmartinez="David Martinez"),
                    {"davidmartinez": "7%"}, dt.date(2026, 12, 25))
        row = next(r for r in b["dd"]["rows"] if r["key"] == "davidmartinez")
        self.assertAlmostEqual(row["weeks"][0], 434.70 / (0.07 * 0.92), places=1)
        self.assertIn("Tableau commission", row["name"])

    def test_revenue_split_by_generation(self):
        self.assertEqual({r["key"] for r in self.b["dd_first"]["rows"]}, {"khalilmansour", "nicolasmurrugarra", "carloshidalgo"})
        self.assertEqual({r["key"] for r in self.b["dd_depth"]["rows"]}, {"roshanahmad"})
        self.assertEqual(self.b["dd_first"]["total"][0] + self.b["dd_depth"]["total"][0], self.b["dd"]["total"][0])

    def test_office_reps(self):
        raw = [["12.13", "Ann", "", "", "", "", "", "$1,000.00 "], ["12.13", "Bob", "", "", "", "", "", "$500.00 "],
               ["12.13", "Bob", "", "", "", "", "", "-$500.00 "], ["12.2", "Ann", "", "", "", "", "", "$1,500.00 "],
               ["12.2", "Cy", "", "", "", "", "", "$500.00 "]]
        o = O.office_reps(raw)
        self.assertEqual(o["reps"], 1.5)            # Bob netted $0 in week 1, so he did not sell
        self.assertAlmostEqual(o["avg"], 1000.0)    # $3,000 over 3 selling rep-weeks
        self.assertAlmostEqual(o["need"], 50.0)
        self.assertEqual(O.office_reps([]), {})

    def test_summary_ties_to_every_override(self):
        everything = sum(x for d in self.ov.values() for x in d.values())
        self.assertAlmostEqual(sum(self.b["summary"][-1][1]), everything)   # stopped ICDs (Cinthya) still count
