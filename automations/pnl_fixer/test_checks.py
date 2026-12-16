import unittest

from automations.pnl_fixer import checks as P


def pnl(reps, weeks=6, spare=2):
    """The template's shape: A-D rep columns, then per week Brought In / Got
    Paid / Profit/Loss; a blank row, then the totals (label in Got Paid)."""
    row1 = ["PNL 2026", "", "REPS", "", "46026"]
    row2 = ["Current", "Leader", "First Name", "Last Name"]
    for w in range(weeks):
        if w:
            row1 += ["", "", "=%s1+7" % P.K.col_letter(5 + 3 * (w - 1))]
        row2 += ["Brought In", "Got Paid", "Profit/Loss"]
    row1 += [""] * 2
    f = [row1, row2]
    for i, (first, last, amounts, gaps) in enumerate(reps + [("", "", {}, ())] * spare):
        r = 3 + i
        row = ["", "", first, last]
        for w in range(weeks):
            bi, gp = amounts.get(w, ("", ""))
            e, g = P.K.col_letter(5 + 3 * w), P.K.col_letter(6 + 3 * w)
            row += [bi, gp, "" if w in gaps else "=SUM(%s%d)-(%s%d*1.12)" % (e, r, g, r)]
        f.append(row)
    last_rep = len(f)
    f.append([""] * len(row2))
    for lab, tmpl in (("Total Loss", '=SUMIF({p}3:{p}%d,"<0")' % last_rep),
                      ("Total Gross Profit", '=SUMIF({p}3:{p}%d,">0")' % last_rep),
                      ("Payroll", "=SUM({g}3:{g}%d)" % last_rep),
                      ("Expenses", "500")):
        row = ["", "", "", ""]
        for w in range(weeks):
            p, g = P.K.col_letter(7 + 3 * w), P.K.col_letter(6 + 3 * w)
            row += ["", lab, tmpl.format(p=p, g=g)]
        f.append(row)
    return f


class Reps(unittest.TestCase):
    def test_missing_formula_in_a_week_with_money_is_put_back(self):
        f = pnl([("Nick", "", {1: ("411", "500")}, (1, 2))] + [("Rep%d" % i, "", {}, ()) for i in range(6)])
        found = P.check_reps(f, f)
        self.assertEqual([(x.kind, x.where, x.value) for x in found],
                         [("pl_missing", "J3", "=SUM(H3)-(I3*1.12)")])   # week 3 empty: left alone

    def test_a_different_formula_and_a_typed_number_are_only_reported(self):
        reps = [("Rep%d" % i, "", {}, ()) for i in range(7)]
        f = pnl(reps)
        f[2][6] = "=E3-F3"
        f[3][6] = "679"
        found = P.check_reps(f, f)
        self.assertEqual([(x.kind, x.fixable) for x in found],
                         [("pl_differs", False), ("pl_typed", False)])


class Totals(unittest.TestCase):
    def test_a_lost_weekly_total_comes_back_from_the_other_weeks(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(6)])
        r = next(i for i, row in enumerate(f) if len(row) > 5 and row[5] == "Total Loss")
        f[r][9] = ""
        found = [x for x in P.check_totals(f, f) if x.fixable]
        self.assertEqual([(x.where, x.value) for x in found], [("J%d" % (r + 1), '=SUMIF(J3:J10,"<0")')])

    def test_the_expenses_row_is_never_touched(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(6)])
        r = next(i for i, row in enumerate(f) if len(row) > 5 and row[5] == "Expenses")
        f[r][6] = "=$FJ$40"
        self.assertEqual([x for x in P.check_totals(f, f) if "expenses" in x.detail], [])

    def test_a_rep_added_under_the_range_stretches_it(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(6)], spare=0)
        # the totals read rows 3..8; a rep is typed into the spacer row 9
        f[8] = ["", "", "New", "Rep"] + ["5", "1", "=SUM(E9)-(F9*1.12)"] + [""] * 15
        found = [x for x in P.check_totals(f, f) if x.kind == "range_short"]
        self.assertTrue(found)
        self.assertEqual(found[0].value, '=SUMIF(G3:G9,"<0")')

    def test_rows_inserted_at_the_top_pull_every_range_back_to_the_first_rep(self):
        # Cyrus 12/9 (Rafael's Loom): reps added at the top pushed EVERY week's
        # total down to start at row 57 -- the majority itself is wrong
        f = pnl([("Rep%d" % i, "", {0: ("900", "300")}, ()) for i in range(8)])
        for row in f:
            for c, x in enumerate(row):
                if isinstance(x, str) and x.startswith(("=SUMIF(", "=SUM(")) and "3:" in x:
                    row[c] = x.replace("3:", "6:")
        r = next(i for i, row in enumerate(f) if len(row) > 5 and row[5] == "Total Loss")
        f[r][9] = '=SUMIF(J3:J12,"<0")'          # one week fixed by hand already
        found = P.check_totals(f, f)
        tl = {x.where: x for x in found if x.where.endswith(str(r + 1))}
        self.assertEqual(tl["G%d" % (r + 1)].value, '=SUMIF(G3:G12,"<0")')
        self.assertEqual(tl["G%d" % (r + 1)].kind, "range_short")
        self.assertNotIn("J%d" % (r + 1), tl)    # the hand-fixed week is not "different"
        self.assertNotIn("total_differs", {x.kind for x in found})

    def test_a_range_that_starts_late_over_empty_rows_is_left_alone(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(8)])
        for i in (2, 3, 4):
            f[i][2:4] = ["", ""]                  # rows 3-5 blank
        for row in f:
            for c, x in enumerate(row):
                if isinstance(x, str) and x.startswith("=SUMIF(") and "3:" in x:
                    row[c] = x.replace("3:", "6:")
        self.assertEqual([x for x in P.check_totals(f, f) if x.kind == "range_short"], [])

    def test_a_week_whose_total_skips_paid_rows_gets_the_other_weeks_range(self):
        f = pnl([("Rep%d" % i, "", {0: ("900", "300")}, ()) for i in range(6)])
        r = next(i for i, row in enumerate(f) if len(row) > 5 and row[5] == "Payroll")
        f[r][6] = "=SUM(F6:F10)"                                 # week 1 skips rows 3-5
        found = [x for x in P.check_totals(f, f) if x.where == "G%d" % (r + 1)]
        self.assertEqual([(x.kind, x.value) for x in found], [("range_short", "=SUM(F3:F10)")])

    def test_week_dates_chain(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(6)])
        f[0][13] = "=#REF!+7"                                    # week 4's date (N1)
        found = [x for x in P.check_totals(f, f) if x.where == "N1"]
        self.assertEqual([x.value for x in found], ["=K1+7"])


def rng(r0, r1, c0, c1=None):
    """1-based inclusive rows/cols -> a Sheets grid range."""
    return {"sheetId": 7, "startRowIndex": r0 - 1, "endRowIndex": r1,
            "startColumnIndex": c0 - 1, "endColumnIndex": (c1 or c0)}


def rule(ctype, vals, ranges):
    return {"ranges": ranges, "booleanRule": {
        "condition": {"type": ctype, "values": [{"userEnteredValue": v} for v in vals]},
        "format": {"backgroundColor": P.GREEN}}}


class Colors(unittest.TestCase):
    def setUp(self):
        self.f = pnl([("Rep%d" % i, "", {0: ("900", "300")}, ()) for i in range(6)], weeks=3)
        self.lay = P.layout(self.f)
        self.pl = self.lay.pl_cols                     # G, J, M
        self.first, spacer = self.lay.reps
        self.last = spacer - 1                         # the blank row above the totals stays out

    def good(self):
        return [rule(t, v, [rng(self.first, self.last, c) for c in self.pl]) for _, t, v, _ in P.PL_RULES]

    def test_right_colors_say_nothing(self):
        self.assertEqual(P.check_colors(self.f, self.good(), 7), [])

    def test_rule_that_stops_early_and_paints_got_paid_is_rewritten(self):
        cfs = self.good()
        # Cy, 11/11: stops before the newest reps, also paints Got Paid
        cfs[0]["ranges"] = [rng(self.first, 6, c) for c in self.pl] + \
                           [rng(5, 6, c - 1) for c in self.pl]
        found = P.check_colors(self.f, cfs, 7)
        self.assertEqual([x.kind for x in found], ["colors_wrong"])
        self.assertIn("sin color", found[0].detail)
        self.assertIn("pintados fuera", found[0].detail)
        new = found[0].extra["request"]["updateConditionalFormatRule"]["rule"]["ranges"]
        self.assertEqual(new, [rng(self.first, self.last, c) for c in self.pl])

    def test_blank_cells_only_are_not_worth_a_rewrite(self):
        cfs = self.good()
        cfs[0]["ranges"] += [rng(self.last, self.last, c - 1) for c in self.pl]   # blank spare row
        self.assertEqual(P.check_colors(self.f, cfs, 7), [])

    def test_a_range_outside_the_rep_rows_is_kept(self):
        cfs = self.good()
        office = rng(self.last + 5, self.last + 5, self.pl[0])
        cfs[1]["ranges"] = [rng(self.first, 4, self.pl[0])] + [office]
        found = P.check_colors(self.f, cfs, 7)
        new = found[0].extra["request"]["updateConditionalFormatRule"]["rule"]["ranges"]
        self.assertIn(office, new)

    def test_missing_rule_is_added(self):
        found = P.check_colors(self.f, self.good()[:1], 7)
        self.assertEqual([x.kind for x in found], ["colors_missing"])
        self.assertIn("addConditionalFormatRule", found[0].extra["request"])


class PctPaid(unittest.TestCase):
    def with_pct(self, reps):
        """Maud's layout: Brought In | Got Paid | Profit/Loss | % Paid to Rep."""
        f = pnl(reps, weeks=3)
        out = []
        for r, row in enumerate(f, 1):
            new = row[:4]
            for w in range(3):
                blk = row[4 + 3 * w: 7 + 3 * w]
                c = 5 + 4 * w
                if r == 2:
                    extra = "% Paid to Rep"
                elif 3 <= r <= 2 + len(reps):
                    e, g = P.K.col_letter(c), P.K.col_letter(c + 1)
                    blk = [blk[0], blk[1], "=SUM(%s%d)-(%s%d*1.12)" % (e, r, g, r)]
                    extra = "=iferror(%s%d/%s%d,0)" % (g, r, e, r)
                else:
                    extra = ""
                new += blk + [extra]
            out.append(new)
        return out

    def test_tab_without_the_column_is_reported(self):
        f = pnl([("Rep%d" % i, "", {}, ()) for i in range(6)])
        self.assertEqual([x.kind for x in P.check_pct(f, f)], ["pct_missing_col"])

    def test_typed_pct_with_money_goes_back_to_formula(self):
        f = self.with_pct([("Rep%d" % i, "", {0: ("100", "40")}, ()) for i in range(6)])
        f[3][7] = "0.4"                                        # H4 typed
        found = P.check_pct(f, f)
        self.assertEqual([(x.where, x.value) for x in found], [("H4", "=iferror(F4/E4,0)")])

    def pct_setup(self):
        f = self.with_pct([("Rep%d" % i, "", {0: ("100", "40")}, ()) for i in range(6)])
        lay = P.layout(f)
        return f, lay, P.pct_cols(f, lay), lay.pl_cols

    def test_pct_colors_are_removed(self):
        """Maud 12/16: no color on % Paid to Rep. A rule painting only it goes."""
        f, lay, pcs, pl = self.pct_setup()
        first, spacer = lay.reps
        cfs = [rule(t, v, [rng(first, spacer - 1, c) for c in pl]) for _, t, v, _ in P.PL_RULES]
        cfs.append(rule("NUMBER_GREATER_THAN_EQ", ["0.55"], [rng(first, spacer - 1, c) for c in pcs]))
        found = P.check_colors(f, cfs, 7)
        self.assertEqual([x.kind for x in found], ["pct_colors"])
        self.assertEqual(found[0].extra["request"], {"deleteConditionalFormatRule": {"index": 2, "sheetId": 7}})

    def test_shared_rule_keeps_its_other_columns(self):
        f, lay, pcs, pl = self.pct_setup()
        first, spacer = lay.reps
        # one range covering Profit/Loss AND % Paid of the first week side by side
        wide = rng(first, spacer - 1, pl[0], pcs[0])
        cfs = [rule(t, v, [rng(first, spacer - 1, c) for c in pl]) for _, t, v, _ in P.PL_RULES]
        cfs.append(rule("NUMBER_GREATER", ["0"], [wide]))
        found = [x for x in P.check_colors(f, cfs, 7) if x.kind == "pct_colors"]
        self.assertEqual(len(found), 1)
        kept = found[0].extra["request"]["updateConditionalFormatRule"]["rule"]["ranges"]
        self.assertEqual(kept, [rng(first, spacer - 1, pl[0])])

    def test_no_pct_rule_is_ever_added(self):
        f, lay, pcs, pl = self.pct_setup()
        first, spacer = lay.reps
        cfs = [rule(t, v, [rng(first, spacer - 1, c) for c in pl]) for _, t, v, _ in P.PL_RULES]
        self.assertEqual(P.check_colors(f, cfs, 7), [])


if __name__ == "__main__":
    unittest.main()
