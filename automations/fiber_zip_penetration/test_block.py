import unittest

from automations.fiber_zip_penetration import block


DATA = {
    "75001": {"leads": 100.0, "pct": 0.012, "sales": 1.0, "needed": 1.0, "expected": 2.0,
              "days": 5.0, "state": "TX"},
    "75002": {"leads": 300.0, "pct": 0.02, "sales": 6.0, "needed": 0.0, "expected": 6.0,
              "days": 1.0, "state": "TX"},
}


class BlockTest(unittest.TestCase):
    def test_grid_sorted_with_total(self):
        g, total = block.grid("Cody Cannon", DATA, 10, 0)
        self.assertEqual(g[0][0], block.title("Cody Cannon"))
        self.assertEqual(g[1], block.HEADERS)
        self.assertEqual(g[1][:2], ["City, State", "Zip Code"])     # city in front of zip
        self.assertEqual([g[2][1], g[3][1]], ["75002", "75001"])    # most leads first
        self.assertEqual(g[2][0], "Allen, TX")
        self.assertEqual(g[2][3], "2.00%")
        self.assertEqual(g[2][4], "=S3-R3")                        # sales - needed 1.5%
        self.assertEqual(g[2][5], "=M3*0.66%")                      # Raf 12/17: leads * 0.6%
        self.assertEqual(g[2][6], "=P3-S3")                        # needed 0.6% - sales
        self.assertEqual(g[2][7], "=M3*1.5%")                      # leads column = col+2 = M
        self.assertEqual(g[2][8], 6)                               # Total Current Sales
        self.assertEqual(total, 4)
        self.assertEqual(g[4][0], "Total")
        self.assertEqual(g[4][2], "=SUM(M3:M4)")
        self.assertEqual(g[4][5], "=M5*0.66%")
        self.assertEqual(g[4][6], "=P5-S5")
        self.assertEqual(g[4][7], "=M5*1.5%")
        self.assertEqual(g[4][8], "=SUM(S3:S4)")
        self.assertEqual(g[4][11], "=MIN(V3:V4)")
        self.assertEqual(g[4][3], "1.75%")                         # 7 sales / 400 leads
        self.assertTrue(all(len(r) == block.WIDTH for r in g))

    def test_old_10_wide_block_grows_in_place(self):
        # Before 12/17 the block was 10 wide; with room on its right it stays put.
        r0 = ["x", "", "", "", block.title("Cody Cannon")] + [""] * 9
        r1 = ["x", "", "", ""] + ["h"] * 10
        vals = [r0, r1, ["x", "", "", ""] + ["1"] * 10]
        p = block.place(vals, vals, "Cody Cannon")
        self.assertEqual((p["col"], p["old_col"], p["old_width"]), (4, 4, 10))

    def test_shared_line_up_left_block_grows_right_one_slides(self):
        # 12/17: Hammad (old 10-wide at F) and Salik (at S) on one Line Up,
        # GAP between them. Hammad grows in place; Salik then slides right.
        def blk(owner, at, width, rows):
            for i, (r, x) in enumerate(zip(rows, [block.title(owner), "h", "1"])):
                r += [""] * (at - len(r)) + [x] + [x if i else ""] * (width - 1)
        vals = [["x", "x"], ["x", "x"], ["x", "x"]]
        blk("Hammad Haque", 2 + block.GAP, 10, vals)
        blk("Salik Mallick", 2 + block.GAP + 10 + block.GAP, 10, vals)
        p = block.place(vals, vals, "Hammad Haque")
        self.assertEqual((p["col"], p["old_col"]), (5, 5))
        after = [["x", "x"], ["x", "x"], ["x", "x"]]
        blk("Hammad Haque", 5, 12, after)
        blk("Salik Mallick", 18, 10, after)
        p = block.place(after, after, "Salik Mallick")
        self.assertEqual((p["old_col"], p["col"]), (18, 5 + 12 + block.GAP))

    def test_city_state(self):
        self.assertEqual(block.city_state("48066"), "Roseville, MI")
        self.assertEqual(block.city_state("77049"), "Houston, TX")
        self.assertEqual(block.city_state("00000", "LA"), "LA")    # unknown zip: state only
        self.assertEqual(block.city_state("00000"), "")

    def test_grid_pads_old_rows(self):
        g, _ = block.grid("X", DATA, 0, 9)
        self.assertEqual(len(g), 9)
        self.assertEqual(g[-1], [""] * block.WIDTH)

    def test_find_and_last_used(self):
        vals = [["a", "", "", block.title("Cody Cannon")], ["b", "c"]]
        self.assertEqual(block.find_block(vals, "Cody Cannon"), 3)
        self.assertIsNone(block.find_block(vals, "Jacob Dover"))
        self.assertEqual(block.last_used_col([["a", ""], ["", "", ""]], [["", "", "=1"]]), 2)

    def test_rows_in_use(self):
        vals = [["", "", "t"], ["", "", "h"], ["x"], ["", "", "", "z"]]
        self.assertEqual(block.block_rows_in_use(vals, 2), 4)

    def test_place_new_block_leaves_gap(self):
        vals = [["a", "b"], ["c"]]
        self.assertEqual(block.place(vals, vals, "Cody Cannon")["col"], 1 + 1 + block.GAP)

    def _old_block(self, at, owner, board_cols=2):
        """Board in A..(board_cols), old 8-wide block (no City) starting at `at`."""
        r0 = ["x"] * board_cols + [""] * (at - board_cols) + [block.title(owner)] + [""] * 7
        r1 = ["x"] * board_cols + [""] * (at - board_cols) + ["h"] * 8
        r2 = ["x"] * board_cols + [""] * (at - board_cols) + ["1"] * 8
        return [r0, r1, r2]

    def test_place_moves_a_block_that_is_too_close(self):
        vals = self._old_block(3, "Cody Cannon")             # board A:B, 1 blank col, block D
        p = block.place(vals, vals, "Cody Cannon")
        self.assertEqual((p["col"], p["old_col"], p["old_width"], p["old_rows"]),
                         (2 + block.GAP, 3, 8, 3))

    def test_place_keeps_a_block_already_spaced(self):
        vals = self._old_block(2 + block.GAP, "Cody Cannon")
        p = block.place(vals, vals, "Cody Cannon")
        self.assertEqual(p["col"], p["old_col"])

    def test_place_jumps_over_the_next_owners_block(self):
        # Hammad's old block at D, Salik's at M (shared Line Up): moving Hammad
        # right would land on Salik -> Hammad goes to the far right instead.
        vals = self._old_block(3, "Hammad Haque")
        for r, x in zip(vals, [block.title("Salik Mallick"), "h", "1"]):
            r += [""] + [x] + [x if x != block.title("Salik Mallick") else ""] * 7
        p = block.place(vals, vals, "Hammad Haque")
        self.assertEqual(p["old_col"], 3)
        self.assertEqual(p["col"], 12 + 7 + 1 + block.GAP)

    def test_cf_delete_only_rules_inside_block(self):
        existing = [{"ranges": [{"startColumnIndex": 0, "endColumnIndex": 40}]},   # owner's
                    {"ranges": [{"startColumnIndex": 13, "endColumnIndex": 14}]}]  # Lucy's
        reqs = block.cf_delete_requests(7, existing, range(10, 19))
        self.assertEqual([r["deleteConditionalFormatRule"]["index"] for r in reqs], [1])

    def test_format_has_borders_and_merged_title(self):
        reqs = block.format_requests(7, 10, 5, old_rows=9)
        kinds = [next(iter(r)) for r in reqs]
        self.assertIn("mergeCells", kinds)
        self.assertIn("updateBorders", kinds)
        merge = next(r["mergeCells"]["range"] for r in reqs if "mergeCells" in r)
        self.assertEqual((merge["startColumnIndex"], merge["endColumnIndex"]), (10, 10 + block.WIDTH))
        self.assertEqual(reqs[-1]["updateCells"]["range"]["startRowIndex"], 6)  # leftovers reset

    def test_table_title_span(self):
        vals = [["x", "", "", "", ""],
                ["#", "Zip Code", "City", "Days", ""]]
        self.assertEqual(block.table_title_span(vals, 1, 1, "Rafael Hidalgo"), (1, 4))
        vals[0][2] = block.title("Rafael Hidalgo")               # already there: fine
        self.assertEqual(block.table_title_span(vals, 1, 1, "Rafael Hidalgo"), (1, 4))
        vals[0][3] = "Maud's note"                               # somebody typed: hands off
        self.assertIsNone(block.table_title_span(vals, 1, 1, "Rafael Hidalgo"))
        self.assertIsNone(block.table_title_span(vals, 0, 1, "Rafael Hidalgo"))

    def test_raf_city_state_column(self):
        vals = [["", "", "", ""],
                ["#", "City, State", "Zip Code", "Days"],
                ["", "Addison", "75001", "2"],
                ["", "Allen, TX", "75002", "1"],
                ["", "-", "Total", "1"]]
        self.assertEqual(block.city_col(vals, 1, 2), 1)
        self.assertEqual(block.city_writes(vals, 1, 2),
                         [{"range": "B3", "values": [["Addison, TX"]]}])
        self.assertEqual(block.table_title_span(vals, 1, 2, "Rafael Hidalgo"), (1, 4))
        vals[1][1] = "City"                                      # old layout: untouched
        self.assertEqual(block.city_writes(vals, 1, 2), [])
        self.assertEqual(block.table_title_span(vals, 1, 2, "Rafael Hidalgo"), (2, 4))

    def test_outside_changed(self):
        before = [["a", "b", ""], ["c", "", ""]]
        after = [["a", "b", "NEW"], ["c", "", "x"]]
        self.assertEqual(block.outside_changed(before, after, 2), [])
        after2 = [["a", "B", "NEW"]]
        self.assertEqual(len(block.outside_changed(before, after2, 2)), 2)
        self.assertEqual(len(block.outside_changed(before, after2, 2, range(1, 2))), 1)  # B1 skipped

    def test_cf_delete_spares_the_block_in_between(self):
        # Salik moves S -> AR; Hammad's rules at AH (col 33) sit in between.
        existing = [{"ranges": [{"startColumnIndex": 21, "endColumnIndex": 22}]},   # Salik old
                    {"ranges": [{"startColumnIndex": 33, "endColumnIndex": 34}]},   # Hammad
                    {"ranges": [{"startColumnIndex": 46, "endColumnIndex": 47}]}]   # Salik new
        reqs = block.cf_delete_requests(7, existing, [range(43, 53), range(18, 27)])
        self.assertEqual([r["deleteConditionalFormatRule"]["index"] for r in reqs], [2, 0])


if __name__ == "__main__":
    unittest.main()
