"""python -m unittest automations.captainship_cancel_rate.test_sales_log"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from automations.captainship_cancel_rate import pull, sales_log

HEAD = [pull.COL_TEAM, pull.COL_OWNER, pull.COL_CANCEL_030, pull.COL_ACT_3060,
        pull.COL_CANCELS_030, pull.COL_SALES_030]
ROWS = [HEAD,
        ["Test Team", "Total", "10.0%", "80%", "120", "1,200"],
        ["Test Team", "ANN OWNER", "10.0%", "80%", "110", "1,100"],
        ["Test Team", "BOB OWNER", "10.0%", "80%", "10", "100"],
        ["Test Team", "CY OWNER", "", "80%", "", ""]]
DAY = dt.date(2026, 12, 29)


def parsed(rows=ROWS):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "x.csv"
        p.write_text("\n".join("\t".join(r) for r in rows), encoding="utf-16")
        return pull.parse(p, alias_raw={})


class SalesLog(unittest.TestCase):
    def test_row_round_trips(self):
        row = sales_log.row_for(parsed(), "Test Team", DAY)
        got = sales_log.pick([sales_log.HEADER, row], "test team")
        self.assertEqual(got, {"day": DAY, "total": "1,200",
                               "owners": {"ANN OWNER": "1,100",
                                          "BOB OWNER": "100"}})

    def test_no_count_columns_is_no_row(self):
        rows = [r[:4] for r in ROWS]
        self.assertIsNone(sales_log.row_for(parsed(rows), "Test Team", DAY))

    def test_fill_after_and_before_see_the_same_slice(self):
        # run.py calls for_team for the fill, then again for the log.
        p = parsed()
        pull.for_team(p, "Test Team")
        self.assertEqual(sales_log.row_for(p, "Test Team", DAY)[2], "1,200")

    def test_column_only_on_the_same_day(self):
        from automations.captainship_drafts import daily_box_render as R
        sec = {"data": {"dates": ["Tue 12/29/26"], "avg": ["10%"],
                        "avg_row": 2, "col_step": 1,
                        "reps": [("Ann Owner", 4, ["10%"])]}}
        with tempfile.TemporaryDirectory() as tmp:
            def width(day):
                sales = {"day": day, "total": "9", "owners": {"ANN OWNER": "9"}}
                p = R.render_box(None, sec, "T", Path(tmp) / "x.png",
                                 sales=sales, logfn=lambda *_: None)
                with Image.open(p) as im:
                    return im.width
            self.assertEqual(width(DAY) - width(DAY - dt.timedelta(1)),
                             R.SALES_COL_W)


if __name__ == "__main__":
    unittest.main()
