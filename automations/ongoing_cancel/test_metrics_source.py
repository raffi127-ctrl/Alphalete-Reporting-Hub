"""An office the cancel view doesn't carry gets its numbers from Metrics."""
import csv
import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ongoing_cancel import metrics_source as ms, pull, run

HEAD = ["Captain's Bonus Teams", ms.COL_OWNER, ms.COL_REP, "Rolling 4 Weeks",
        ms.COL_CANCEL_030, ms.COL_CANCELS_030, ms.COL_SALES_030]
TODAY = dt.date(2026, 12, 14)


def _rows(cancels, sales, rate):
    return [HEAD,
            ["Grand Total", "", "", "80%", "9.0%", "900.00", "10,000.00"],
            ["Aaron's Team", "NIGEL MARSHALL", "Total", "67.9%", rate, cancels, sales],
            ["", "", "Rep One", "50.0%", "45.5%", "5.00", "11.00"],
            ["", "", "Rep Two", "", "", "0.00", "0.00"],
            ["", "", "Rep Three", "100.0%", "0.0%", "0.00", "3.00"],
            ["", "OTHER OWNER", "Total", "1%", "1.0%", "1.00", "100.00"],
            ["", "", "Rep Four", "1%", "1.0%", "1.00", "100.00"]]


class MetricsSource(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(ms._far, "OUT_DIR", self.dir),
                  mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def save(self, day, rows):
        with open(self.dir / f"metrics_{day}.csv", "w", encoding="utf-16",
                  newline="") as f:
            csv.writer(f, delimiter="\t").writerows(rows)

    def test_each_mornings_file_fills_the_day_before(self):
        self.save("2026-12-14", _rows("9.00", "55.00", "16.4%"))
        self.save("2026-12-12", _rows("8.00", "50.00", "16.0%"))
        got = ms.build("Nigel Marshall", TODAY)
        self.assertEqual(got["days"][0], "12/13/2026")
        self.assertEqual(len(got["days"]), 7)
        self.assertEqual(got["grand_total_per_day"],
                         {"12/13/2026": "16.4%", "12/11/2026": "16.0%"})
        self.assertEqual(got["counts"]["Grand Total"]["12/13/2026"], [9.0, 55.0])
        self.assertEqual([r["rep"] for r in got["rows"]], ["Rep One", "Rep Three"])
        self.assertEqual(got["rows"][0]["per_day"]["12/13/2026"], ("45.5%", "Red"))

    def test_owner_not_in_metrics_is_none(self):
        self.save("2026-12-14", _rows("9.00", "55.00", "16.4%"))
        self.assertIsNone(ms.build("Nobody Here", TODAY))

    def test_a_failed_pull_keeps_the_older_days(self):
        self.save("2026-12-13", _rows("9.00", "55.00", "16.4%"))
        with mock.patch.object(ms, "_pull_today", side_effect=RuntimeError("x")):
            got = ms.build("Nigel Marshall", TODAY)
        self.assertEqual(list(got["grand_total_per_day"]), ["12/12/2026"])

    def _run(self, owner, view_rows):
        seen = {}
        empty = {"days": ["12/13/2026"], "rows": view_rows,
                 "grand_total_per_day": {}, "counts": {}}
        with mock.patch.dict(os.environ, {"ONGOING_CANCEL_SLICE_OWNER": owner}), \
                mock.patch.object(pull, "fetch_crosstab"), \
                mock.patch.object(pull, "parse", return_value=empty), \
                mock.patch.object(run.render, "render",
                                  lambda parsed, out: seen.update(parsed)), \
                mock.patch.object(run.slack_post, "post_reply_with_image",
                                  return_value="ok"):
            run.main(["--date", "2026-12-14", "--dry-run"])
        return [r["rep"] for r in seen["rows"]]

    def test_only_an_office_missing_from_the_view_uses_metrics(self):
        self.save("2026-12-14", _rows("9.00", "55.00", "16.4%"))
        self.assertEqual(self._run("Nigel Marshall", []), ["Rep One", "Rep Three"])
        has = [{"owner": "Nigel Marshall", "rep": "From View", "per_day": {}}]
        self.assertEqual(self._run("Nigel Marshall", has), ["From View"])


if __name__ == "__main__":
    unittest.main()
