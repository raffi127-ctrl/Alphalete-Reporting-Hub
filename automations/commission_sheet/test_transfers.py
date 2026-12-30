"""Spectrum transfers: DD "D MARTIN" vs form "Durell Martin" (Maud 2026-12-23)."""
import datetime as dt
import unittest

from automations.commission_sheet.pct_transfers import spectrum_hits


def line(cust, rep="Aric Dale", day="12/7/2026", src="Spectrum", acct=""):
    return {"Customer Name": cust, "Rep Full Name": rep, "Sale Date": day,
            "_src": src, "_acct": acct}


class SpectrumHits(unittest.TestCase):
    DAY = dt.date(2026, 12, 7)

    def hits(self, form, *lines, acct="", frm="Aric Dale"):
        return spectrum_hits(form, acct, self.DAY, (frm, "Erron Ferrand"), list(lines))

    def test_initial_and_surname(self):
        self.assertEqual(self.hits("Durell Martin", line("D MARTIN")), [0])

    def test_two_word_surname(self):
        self.assertEqual(self.hits("Durell Ruvalcaba Santana", line("D RUVALCABA SANTANA")), [0])

    def test_other_person_rep_or_source(self):
        self.assertEqual(self.hits("Durell Martin", line("B MARTIN"), line("D MARTINEZ"),
                                   line("D MARTIN", rep="Jay Turnage"),
                                   line("D MARTIN", src=None)), [])

    def test_another_weeks_sale_needs_the_account(self):
        far = line("D MARTIN", day="11/7/2026", acct="8317100890191371")
        self.assertEqual(self.hits("Durell Martin", far), [])
        self.assertEqual(self.hits("Durell Martin", far, acct="8317100890191371"), [0])


class PnlNames(unittest.TestCase):
    def test_first_and_last_name(self):
        from automations.commission_sheet.rep_pnl import same_person
        self.assertFalse(same_person("Daniela Gonzalez", "Angel Gonzalez"))
        self.assertFalse(same_person("Jordan Ruiz", "Jordan Sullivan"))
        self.assertTrue(same_person("Justin Carlos Avila", "Justin Avila"))
        self.assertTrue(same_person("Pranish Shreshta", "Pranish Shrestha"))


class SameLinesTwice(unittest.TestCase):
    HEAD = ["Timestamp", "Your Name", "Name that the Sale is under", "Date of Sale", "Product",
            "Customers Name", "Customer Number", "SPM #", "Install Date", "Notes",
            "Quantity for each Product", "Is this splitting of commission with new Start?",
            "Do you want to split this with a new Start?", "Status", "Paid Weeks"]

    def form(self, spm, qty="NL-1"):
        return ["12/23/2026", "Danneh Alpha", "Alejandro Carmona", "12/20/2026", "", "Pat Doe",
                "", spm, "", "", qty, "Splitting 50% of commission", "", "", ""]

    def run_plan(self, spes, forms):
        from automations.commission_sheet.pct_transfers import plan
        ed = [{"Customer Name": "pat doe", "Rep Full Name": "Alejandro Carmona", "_spe": s,
               "_ctype": "Base", "Sale Date": "12/20/2026", "Total $ to ICD": 288.0,
               "Product": "Internet 1000"} for s in spes]
        return plan([self.HEAD] + forms, ed, ["Danneh Alpha", "Alejandro Carmona"],
                    "WE 12.27", dt.date(2026, 12, 29))

    def test_two_forms_two_orders_split_once(self):
        p = self.run_plan(["A", "B"], [self.form("SPM111111111"), self.form("SPM222222222")])
        self.assertEqual([s[0] for s in p.ns_splits], [[0, 1]])
        self.assertEqual(sorted(p.updates), [2, 3])

    def test_second_product_not_on_the_dd_waits(self):
        p = self.run_plan(["A"], [self.form("SPM111111111"), self.form("SPM222222222")])
        self.assertEqual(len(p.ns_splits), 1)
        self.assertEqual(sorted(p.updates), [2])


class RollCall(unittest.TestCase):
    def test_a_day_with_a_blank_roll_call_title(self):
        from automations.commission_sheet.pct_payout import _roll_cols
        from automations.terminated_reps import board as BD
        hdr = ["Apps", "Cx", "Roll Call", "Apps", "Cx", " "]
        self.assertEqual(_roll_cols(BD, hdr, [(4, 1, 3), (5, 4, 6)]), {3, 6})

    def test_warns_about_a_blank_title_and_an_empty_day(self):
        from types import SimpleNamespace as NS
        from automations.commission_sheet.pct_payout import roll_call_problems
        from automations.terminated_reps import board as BD
        grid = [["Apps", "Roll Call", "Apps", "", "Apps", "Roll Call"],
                ["1", "Here", "1", "Late", "1", ""]]
        lay = NS(header_row=1, roster_rows=[2], day_blocks=((3, 1, 2), (5, 3, 4), (4, 5, 6)))
        self.assertEqual(roll_call_problems(BD, grid, lay),
                         ['Sat: no "Roll Call" title (used the day\'s last column)',
                          "Fri: roll call is empty for everyone"])
        self.assertEqual(len(roll_call_problems(BD, grid, lay, {4})), 1)


class Owed(unittest.TestCase):
    def test_owed_pay_is_not_called_extra_bonus(self):
        from automations.commission_sheet import pct_payout as P
        note = "Level 1 · $50.00 owed from WE 1.2 (a day wasn't counted)"
        o = P.owed_for(note, 50)
        self.assertEqual(o, ("WE 1.2", 50.0))
        self.assertIsNone(P.owed_for("Level 1", 50))
        self.assertIsNone(P.owed_for(note, 0))
        rows = lambda rest: [r[0] for r in P.top_spec("Pat Doe", {
            P.PL["Extra Bonus"]: True, "owed": o, "xb_rest": rest}, [], [])]
        self.assertEqual(rows(False), ["Rep", "Owed from WE 1.2"])
        self.assertEqual(rows(True), ["Rep", "Owed from WE 1.2", "Extra Bonus"])


class SharedOut(unittest.TestCase):
    def rec(self, rep, prod, amt, note=""):
        return {"Rep Full Name": rep, "Product": prod, "Description Detail": note,
                "Total $ to ICD": amt, "_src": "Spectrum"}

    def test_lump_sum_goes_to_the_reps_and_still_adds_up(self):
        from automations.commission_sheet import pct_payout as P
        note = P.SHARED_NOTE + "Spectrum Incentives · Worked"
        ed, labels = [self.rec("Spectrum Incentives", "Spectrum Incentives", 300.0)], ["Spectrum Incentives"]
        P.share_out(ed, labels, [self.rec("A", "Support", 200.0, note), self.rec("B", "Support", 100.0, note)])
        self.assertEqual([d["Rep Full Name"] for d in ed], ["A", "B"])
        self.assertEqual(labels, [])
        self.assertEqual(P.rate_tags(ed), [(0.6, P.SHARED_NOTE)])     # same % for every rep
        ed = [self.rec("Spectrum Incentives", "Spectrum Incentives", 100.0)]
        with self.assertRaises(RuntimeError):
            P.share_out(ed, labels, [self.rec("A", "Support", 200.0, note)])

    def test_left_off_that_week_only_shared_or_not(self):
        from automations.commission_sheet import pct_payout as P
        rows = [self.rec("Spectrum Incentives", "Spectrum Incentives", 300.0), self.rec("A", "Internet", 50.0),
                self.rec("A", "Support", 200.0, P.SHARED_NOTE + "Spectrum Incentives · Worked")]
        self.assertEqual(P.dd_lines_left_off(rows, dt.date(2026, 12, 27)), rows[1:2])
        self.assertEqual(P.dd_lines_left_off(rows, dt.date(2027, 1, 3)), rows)


class RepNote(unittest.TestCase):
    def test_not_shown_to_the_rep(self):
        from automations.commission_sheet import pct_payout as P
        self.assertEqual(P.rep_note("LinkedIn"), "")
        self.assertEqual(P.rep_note("LinkedIn · Guarantee (5 of 6 days) · $20.00 owed from WE 12.20 (Saturday wasn't counted)"),
                         "Guarantee (5 of 6 days)")
        self.assertEqual(P.rep_note("Level 1 · $1,000.00 bonus from Raf"), "Level 1")


class Christmas(unittest.TestCase):
    def line(self, rep, day, product="Internet 1000", note="", **k):
        return dict({"Rep Full Name": rep, "Sale Date": day, "Product": product, "Description": "",
                     "Description Detail": note, "Order Type": "", "Total $ to ICD": 288.0}, **k)

    def test_makeup_sunday_only_week_1_keeps_owner_pay(self):
        from automations.commission_sheet import pct_payout as P
        b = P.Board()
        b.week1 = {dt.date(2026, 12, 20): {P._name_key("New Rep")}}
        rows = [self.line("New Rep", "12/20/2026", note=P.SUNDAY_NOTE),
                self.line("Old Rep", "12/20/2026", note=P.SUNDAY_NOTE + " · x"),
                self.line("Old Rep", "12/27/2026", note=P.SUNDAY_NOTE)]
        self.assertEqual(P.no_makeup_sunday(rows, b), 1)
        self.assertEqual([r["Description Detail"] for r in rows],
                         [P.SUNDAY_NOTE, "x", P.SUNDAY_NOTE])

    def test_week_1_is_the_new_starts_box_not_wk_2(self):
        from types import SimpleNamespace as NS
        from automations.commission_sheet import pct_payout as P
        from automations.terminated_reps import board as BD
        grid = [["Name"], ["Ann Lee (Wk 2)"], ["Bo Ray (Wk 1)"], ["Cy Fox"]]
        lay = NS(roster_rows=[2, 3], name_col=1, box_first_row=4, box_name_col=1)
        self.assertEqual(P._week1_names(BD, grid, lay),
                         {P._name_key("Bo Ray"), P._name_key("Cy Fox")})

    def test_raf_att_sales_left_off_that_week_only(self):
        from automations.commission_sheet import pct_payout as P
        raf = P.RAF_CODE_NAMES[0] if isinstance(P.RAF_CODE_NAMES, (list, tuple)) else sorted(P.RAF_CODE_NAMES)[0]
        rows = [self.line(raf, "12/18/2026"), self.line("A", "12/18/2026"),
                self.line(raf, "12/18/2026", _src="Spectrum")]
        self.assertEqual(P.raf_left_off(rows, dt.date(2026, 12, 27)), rows[1:])
        self.assertEqual(P.raf_left_off(rows, dt.date(2027, 1, 3)), rows)

    def test_christmas_day_internet_only(self):
        from automations.commission_sheet import pct_payout as P
        self.assertEqual(P.date_rate(self.line("A", "12/25/2026"))[0], 0.70)
        self.assertIsNone(P.date_rate(self.line("A", "12/25/2026", "Upgrade Internet 1000")))

    def test_eve_bonus_as_they_activate(self):
        from automations.commission_sheet import pct_payout as P
        att = lambda n: [self.line("A", "12/24/2026")] * n
        sp = lambda n: [self.line("A", "12/24/2026", "Spectrum Internet", Description="ISOFee",
                                  **{"Order Type": "Internet"})] * n
        pay = lambda rows, before=(): [x[2] for x in P.day_bonuses(rows, P._day_counts(before))]
        self.assertEqual(pay(att(1)), [])
        self.assertEqual(pay(att(2)), [50.0])
        self.assertEqual(pay(att(3)), [100.0])
        self.assertEqual(pay(att(1), att(2)), [50.0])       # third one a week later
        self.assertEqual(pay(att(1), att(3)), [])           # already at the top
        self.assertEqual(pay(sp(2)), [])
        self.assertEqual(pay(sp(3)), [50.0])
        self.assertEqual(pay(sp(4)), [100.0])
        self.assertEqual(pay(att(1) + sp(2)), [])           # counted apart
        self.assertEqual(pay([self.line("A", "12/24/2026", "Upgrade Internet 1000")] * 3), [])


if __name__ == "__main__":
    unittest.main()
