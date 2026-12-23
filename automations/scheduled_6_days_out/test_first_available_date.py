"""First Available Date on the 6+ days post and the Order Log.

Run:  python -m unittest automations.scheduled_6_days_out.test_first_available_date
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.scheduled_6_days_out import pull, run

HEADER = ["Owner Name", "Rep", "Customer Name", "sp.Customer Phone",
          "Days to Appointment", "Tech Install", "Product Type (Broken Out)"]
DAY = dt.date(2026, 12, 23)


def _export(rows, fad_name="First available date"):
    p = Path(tempfile.mkdtemp()) / "o.csv"
    p.write_text("\n".join("\t".join(r) for r in [HEADER + [fad_name]] + rows)
                 + "\n", encoding="utf-16-le")
    return p


def _row(fad, days="8", owner="Jacob Dover"):
    return [owner, "Rep A", "Cust", "555", days, "Tech Install", "NEW INTERNET", fad]


class Parse(unittest.TestCase):
    def test_both_names_placeholder_and_blank(self):
        for name in ("First available date", "spe.dtr First Available Date"):
            got = pull.parse_and_filter(_export(
                [_row("12/26/2026"), _row("12/31/2036"), _row("")], name))
            self.assertEqual([r[pull.FAD] for r in got],
                             ["12/26/2026", pull.FAD_NO_DATES, ""])

    def test_missing_column_still_parses(self):
        got = pull.parse_and_filter(_export([_row("x")], "Other"))
        self.assertEqual(got[0][pull.FAD], "")


class Post(unittest.TestCase):
    def _go(self, today_rows, prev):
        def fetch(day, out_path=None, **k):
            if day == DAY:
                return _export(today_rows)
            if isinstance(prev, Exception):
                raise prev
            return _export(prev)
        with mock.patch.object(run.pull, "fetch_crosstab_allreps", side_effect=fetch), \
             mock.patch.object(run.render, "render") as rend, \
             mock.patch.object(run.slack_metrics_post, "post_reply_with_image",
                               return_value={"dry_run": True}) as img, \
             mock.patch.object(run.slack_metrics_post, "post_reply_text_only",
                               return_value={"dry_run": True}) as txt:
            rc = run._run_single_owner("Jacob Dover", DAY, post_slack=False, dry_run=True)
        return rc, rend, img, txt

    def test_two_sections(self):
        rc, rend, img, _ = self._go([_row("")], [_row("12/26/2026")])
        self.assertEqual(rc, 0)
        self.assertEqual(rend.call_args[1]["previous"][1][0][pull.FAD], "12/26/2026")
        img.assert_called_once()

    def test_day_before_failing_never_costs_the_post(self):
        rc, rend, img, _ = self._go([_row("")], RuntimeError("timeout"))
        self.assertEqual(rc, 0)
        self.assertIsNone(rend.call_args[1]["previous"])
        img.assert_called_once()

    def test_yesterday_not_loaded_is_never_covered_by_the_day_before(self):
        rc, _, img, txt = self._go([], [_row("12/26/2026")])
        self.assertNotEqual(rc, 0)
        img.assert_not_called()

    def test_none_in_either_day_is_the_one_line(self):
        rc, _, img, txt = self._go([_row("", days="2")], [_row("", days="2")])
        self.assertEqual(rc, 0)
        img.assert_not_called()
        self.assertEqual(txt.call_args[0][0], run.NONE_TEXT)


if __name__ == "__main__":
    unittest.main()
