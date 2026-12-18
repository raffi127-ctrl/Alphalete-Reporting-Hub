"""Pure tests: crosstab parse, captain match, % math, sheet plan."""
import datetime as dt
import unittest

from automations.captainship_penetration import core, fill

HEAD = "\t".join(["Office Lead Penetration (Fixed)", "Account_Owner_Name__c",
                  "Account Captain Email", "Customer Zip", "Lead Count",
                  "Total Sales"])
ROWS = [
    ("Grand Total", "Total", "Total", "Total", "999", "9"),
    ("1.0%", "Rafael Hidalgo", "Raffi127@gmail.com", "1", "1,000", "10"),
    ("1.0%", "Rafael Hidalgo", "Raffi127@gmail.com", "2", "1,000", "10"),
    ("2.3%", "Kash Rai", "raffi127@gmail.com", "3", "1,000", "20"),
    ("2.3%", "Kash Rai", "raffi127@gmail.com", "4", "1,000", "25"),
    ("0.5%", "Trang Canavan", "Raffi127@gmail.com", "5", "2,000", "10"),
    ("1.1%", "Wayne Rude", "wayne.rude@gmail.com", "6", "100", "1"),
    ("1.2%", "Bill Fischer", "wayne.rude@gmail.com", "7", "100", "1"),
    ("", "No Pct", "wayne.rude@gmail.com", "8", "0", "0"),
    ("1.0%", "Loose Owner", "", "9", "10", "1"),
]
TEXT = "\n".join([HEAD] + ["\t".join(r) for r in ROWS])


TEAM_TEXT = TEXT.replace("Account Captain Email", "Captain Team").replace(
    "Raffi127@gmail.com", "Raf's Team").replace(
    "raffi127@gmail.com", "Raf's Team").replace(
    "wayne.rude@gmail.com", "Wayne's Team").replace(
    "\t\t9\t", "\tUnassigned\t9\t")


class ColumnsRenamed1218(unittest.TestCase):
    """12/18: Tableau renamed the owner and penetration columns."""

    def test_new_names_read_the_same(self):
        new = TEAM_TEXT.replace("Account_Owner_Name__c", "Owner Name").replace(
            "Office Lead Penetration (Fixed)", "Office Lead Penetration")
        self.assertEqual(core.parse_owners(new), core.parse_owners(TEAM_TEXT))


class CaptainTeamColumn(unittest.TestCase):
    """12/11: the view swapped 'Account Captain Email' for 'Captain Team'."""

    def setUp(self):
        self.o = core.parse_owners(TEAM_TEXT)

    def test_groups_by_team_name(self):
        d = core.captainship("rafael", self.o)
        self.assertEqual(d["email"], "Raf's Team")
        self.assertEqual(d["owners"], {"Kash Rai": "2.3%", "Trang Canavan": "0.5%"})
        self.assertEqual(core.captainship("wayne", self.o)["email"], "Wayne's Team")

    def test_unassigned_is_nobodys_group(self):
        self.assertNotIn("Unassigned", core.groups(self.o))


class Core(unittest.TestCase):
    def setUp(self):
        self.o = core.parse_owners(TEXT)

    def test_one_entry_per_owner_zips_summed(self):
        self.assertEqual(len(self.o), 7)
        self.assertNotIn("Total", self.o)
        self.assertEqual(self.o["Kash Rai"]["zip_sales"], 45)
        self.assertEqual(self.o["Kash Rai"]["zip_leads"], 2000)

    def test_owner_pct_is_tableaus_own_number(self):
        d = core.captainship("rafael", self.o)
        self.assertEqual(d["owners"], {"Kash Rai": "2.3%", "Trang Canavan": "0.5%"})

    def test_nickname_email_found_by_own_office_case_folded(self):
        d = core.captainship("rafael", self.o)
        self.assertEqual(d["email"], "Raffi127@gmail.com")
        self.assertNotIn("Rafael Hidalgo", d["owners"])

    def test_avg_is_weighted_zip_total_without_captain(self):
        d = core.captainship("rafael", self.o)
        self.assertEqual(d["avg"], "1.38%")          # (45+10) / (2000+2000)

    def test_missing_pct_is_blank(self):
        d = core.captainship("wayne", self.o)
        self.assertEqual(d["owners"]["No Pct"], "")
        self.assertEqual(d["avg"], "1.00%")          # Wayne himself left out

    def test_owner_with_two_captains_counts_for_both(self):
        text = TEXT + "\n" + "\t".join(
            ("1.4%", "Shared Owner", "raffi127@gmail.com, wayne.rude@gmail.com",
             "10", "100", "2"))
        o = core.parse_owners(text)
        self.assertIn("Shared Owner", core.captainship("rafael", o)["owners"])
        self.assertIn("Shared Owner", core.captainship("wayne", o)["owners"])

    def test_unknown_captain_raises(self):
        with self.assertRaises(ValueError):
            core.captainship("chan", self.o)


class Sheet(unittest.TestCase):
    COL_A = ["Wayne Rude - Captainship Penetration", "PENETRATION RATE (ONGOING)",
             "Captainship Avg", "Owner", "Bill Fischer", "Gone Owner"]

    def test_find_box_by_label(self):
        b = fill.find_boxes_in(self.COL_A)["penetration"]
        self.assertEqual((b["header_row"], b["office_avg_row"],
                          b["rep_header_row"]), (2, 3, 4))
        self.assertEqual(b["rep_rows"], {"bill fischer": 5, "gone owner": 6})

    def test_new_wording_found_title_not_taken_for_header(self):
        # Eve 11/30: the title now ALSO says "Penetration Rate (ongoing)"
        col = ["Wayne Rude - Captainship Penetration Rate (ongoing)",
               "Office Level Rate", "Captainship Avg", "Owner", "Bill Fischer"]
        b = fill.find_boxes_in(col)["penetration"]
        self.assertEqual((b["header_row"], b["office_avg_row"],
                          b["rep_header_row"]), (2, 3, 4))
        self.assertEqual(fill.relabel_cells(col[0], b, "T", col), [])

    def test_old_tab_gets_relabeled(self):
        b = fill.find_boxes_in(self.COL_A)["penetration"]
        cells = fill.relabel_cells("Wayne Rude - Captainship Penetration Rate "
                                   "(ongoing)", b, "T", self.COL_A)
        self.assertEqual(sorted((c["range"], c["values"][0][0]) for c in cells),
                         [("'T'!A1", "Wayne Rude - Captainship Penetration "
                                     "Rate (ongoing)"),
                          ("'T'!A2", "Office Level Rate")])

    def test_plan_new_tab_today_and_new_day(self):
        b = fill.find_boxes_in(self.COL_A)["penetration"]
        owners = {"Bill Fischer": "1.20%", "New Owner": "0.90%"}
        day = dt.date(2026, 11, 27)
        empty = [[c] for c in self.COL_A]
        self.assertFalse(fill.plan(empty, b, day, owners)["insert_col"])
        same = [list(r) for r in empty]; same[1] = [self.COL_A[1], "Fri 11/27/26"]
        self.assertFalse(fill.plan(same, b, day, owners)["insert_col"])
        old = [list(r) for r in empty]; old[1] = [self.COL_A[1], "Thu 11/26/26"]
        p = fill.plan(old, b, day, owners)
        self.assertTrue(p["insert_col"])
        self.assertEqual(p["new_owners"], ["New Owner"])

    def test_owner_who_left_is_blanked(self):
        b = fill.find_boxes_in(self.COL_A)["penetration"]
        cells = fill.cells_for("T", b, dt.date(2026, 11, 27),
                               {"avg": "1.20%", "owners": {"Bill Fischer": "1.20%"}})
        by = {c["range"]: c["values"][0][0] for c in cells}
        self.assertEqual(by["'T'!B5"], "1.20%")
        self.assertEqual(by["'T'!B6"], "")
        self.assertEqual(by["'T'!B2"], "2026-11-27")


class Drafts(unittest.TestCase):
    def test_screenshot_rolled_out_box_still_held(self):
        # Eve 11/30: the Market Expectations screenshot goes to every fiber
        # captainship + Raf; the daily-tab box stays out of the email.
        from automations.captainship_drafts import config
        for k in ("rafael", "wayne", "pat", "jess"):
            c = config.BY_KEY[k]
            self.assertIn("penetration", [k for _, k in c.sections])
            # the daily tab's box is declared but never shown in the email
            self.assertNotIn("penetration", [b.slot for b in c.boxes_shown()])


if __name__ == "__main__":
    unittest.main()


class Style(unittest.TestCase):
    def test_style_uses_captain_color_and_borders(self):
        b = fill.find_boxes_in(Sheet.COL_A)["penetration"]
        reqs = fill.style_requests(7, b, 8, "#E69138")
        kinds = [next(iter(r)) for r in reqs]
        self.assertIn("mergeCells", kinds)
        self.assertIn("updateBorders", kinds)
        title = next(r for r in reqs if "repeatCell" in r)["repeatCell"]
        bg = title["cell"]["userEnteredFormat"]["backgroundColor"]
        self.assertAlmostEqual(bg["red"], 0xE6 / 255)
        border = next(r for r in reqs if "updateBorders" in r)["updateBorders"]
        self.assertEqual(border["range"]["endRowIndex"], 6)   # last owner row

    def test_a_title_merge_that_grew_is_unmerged_whole(self):
        """Wayne 12/01: the daily insert at B widened the title merge to
        A1:J1 while the unmerge asked for A1:I1 -> Sheets 400, no style."""
        b = fill.find_boxes_in(Sheet.COL_A)["penetration"]
        title_row = b["header_row"] - 1
        grown = {"sheetId": 7, "startRowIndex": title_row - 1,
                 "endRowIndex": title_row, "startColumnIndex": 0,
                 "endColumnIndex": 10}
        elsewhere = {"sheetId": 7, "startRowIndex": title_row + 3,
                     "endRowIndex": title_row + 4, "startColumnIndex": 0,
                     "endColumnIndex": 3}
        reqs = fill.style_requests(7, b, 8, "#E69138",
                                   merges=[grown, elsewhere])
        unmerges = [r["unmergeCells"]["range"] for r in reqs
                    if "unmergeCells" in r]
        self.assertEqual(unmerges, [grown])          # its real width, not 8
        merge = next(r for r in reqs if "mergeCells" in r)["mergeCells"]
        self.assertEqual(merge["range"]["endColumnIndex"], 8)

    def test_no_merge_list_unmerges_the_whole_title_row(self):
        b = fill.find_boxes_in(Sheet.COL_A)["penetration"]
        reqs = fill.style_requests(7, b, 8, "#E69138")
        rng = next(r for r in reqs if "unmergeCells" in r)["unmergeCells"]["range"]
        self.assertNotIn("endColumnIndex", rng)

    def test_a_title_row_with_no_merge_asks_for_no_unmerge(self):
        b = fill.find_boxes_in(Sheet.COL_A)["penetration"]
        reqs = fill.style_requests(7, b, 8, "#E69138", merges=[])
        self.assertFalse([r for r in reqs if "unmergeCells" in r])

    def test_every_captain_has_a_color(self):
        from automations.captainship_penetration import core
        for k in core.CAPTAIN_OWNER:
            self.assertTrue(fill.captain_color(k).startswith("#"))


class Sort(unittest.TestCase):
    def test_sorts_owner_rows_only_by_today_desc(self):
        b = fill.find_boxes_in(Sheet.COL_A)["penetration"]
        r = fill.sort_request(7, b, 9)["sortRange"]
        self.assertEqual((r["range"]["startRowIndex"], r["range"]["endRowIndex"]),
                         (4, 6))            # rows 5-6: owners, not avg/header
        self.assertEqual(r["sortSpecs"], [{"dimensionIndex": 1,
                                           "sortOrder": "DESCENDING"}])
