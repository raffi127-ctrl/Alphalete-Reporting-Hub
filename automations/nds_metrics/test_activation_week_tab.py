import unittest

from automations.nds_metrics import activation_week_tab as W
from automations.nds_metrics import order_log_tab as T


class Layout(unittest.TestCase):
    def test_col_letter(self):
        self.assertEqual([W.col_letter(i) for i in (0, 25, 26, 28, 51, 52)],
                         ["A", "Z", "AA", "AC", "AZ", "BA"])

    def test_reads_the_order_log_columns_by_their_current_letters(self):
        r = W.ranges()
        for key, name in (("we", "Week Ending"), ("ls", "Line Status"),
                          ("act", "Activation Date"), ("bw", "Being worked on"),
                          ("dlv", "Delivered"), ("ss", "Shipping Status"),
                          ("dev", "Device"), ("ship", "Ship Date")):
            L = W.col_letter(T._COL[name])
            self.assertEqual(r[key], "'NDS Order Log'!$%s$2:$%s" % (L, L))

    def test_week_columns_blank_without_a_week(self):
        f = W.formulas("D$3")
        for k, v in f.items():
            self.assertTrue(v.startswith('=IF(D$3="",""'), k)
        self.assertIn("D4", f["rate"])
        self.assertIn("D5", f["rate"])

    def test_pending_leaves_out_not_saveable_cancelled_disconnected(self):
        p = W.formulas("C$3")["pending"]
        self.assertIn('(1-(LOWER(TRIM(', p)
        self.assertIn('"cancel|return"', p)
        self.assertIn('"disconnect"', p)

    def test_weve_activated_is_part_of_pending(self):
        f = W.formulas("C$3")
        self.assertIn("we.ve activated", f["wa"])
        self.assertNotIn("we.ve activated", f["pending"])                   # pending still counts them
        self.assertEqual([W.ROW_OF[k] - W.ROW_OF["pending"] for k in ("dnew", "dbyod", "esim", "shp", "nd", "wa")],
                         [1, 2, 3, 4, 5, 6])
        self.assertIn("(1-REGEXMATCH(LOWER(", f["dnew"])                       # new phone = not BYOD
        self.assertNotIn('"^(shipped|in transit', f["dnew"])
        self.assertIn('"^(shipped|in transit', f["shp"])
        self.assertIn('"^delivered"', f["nd"])
        self.assertIn('"byod"', f["nd"])                                     # eSIM BYODs left out
        self.assertIn('"^(shipped|in transit', f["nd"])                       # not yet shipped = not shipped either
        self.assertIn("Not yet shipped", [l for l, _k, _v in W.ROWS])
        self.assertNotIn('"byod"', f["pending"])                             # ... but still pending
        self.assertIn("motorola|galaxy s21", f["esim"])                       # SIM-kit stand-ins are not eSIM
        self.assertIn("We've Activated", __import__(
            "automations.nds_metrics.order_log_tab", fromlist=["x"]).DROPDOWNS["Being worked on"])

    def test_grid_shape_newest_week_first(self):
        g = W.grid()
        self.assertEqual(g[W.HEADER_ROW - 1][0], "Week ending")
        self.assertIn("FALSE", g[W.HEADER_ROW - 1][W.FIRST_WEEK_COL])     # sorted descending
        self.assertEqual([row[0] for row in g[W.HEADER_ROW:]], [l or "" for l, _k, _v in W.ROWS])
        self.assertEqual(len(g[0]), W.FIRST_WEEK_COL + W.WEEK_COLS)



class MorningPicture(unittest.TestCase):
    """Carlos 2026-12-22: "Let's add this screenshot to the morning file right
    under one of the activation reports" -- his phone showed 8 weeks."""

    def test_the_picture_is_labels_all_nds_and_the_newest_8_weeks(self):
        self.assertEqual(W.picture_range(), "A3:J%d" % W.LAST_ROW)
        self.assertEqual(W.LAST_ROW, W.ROW_OF["dis"])
        self.assertEqual(W.picture_range(4), "A3:F%d" % W.LAST_ROW)

    def test_waits_until_the_new_formulas_read_numbers(self):
        self.assertTrue(W.ready([1171, 27]))
        self.assertTrue(W.ready([1171.0, 0, ""]))
        for row in ([], [1171], ["", 27], [1171, ""], ["Loading...", 27], [True, 27]):
            self.assertFalse(W.ready(row), row)


if __name__ == "__main__":
    unittest.main()
