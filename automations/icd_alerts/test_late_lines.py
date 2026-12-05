"""After-midnight lines to the text group (late_lines.py). Pure helpers only:
nothing here reads a sheet or sends a text."""
import datetime as dt
import unittest
from pathlib import Path

from automations.icd_alerts import config as C
from automations.icd_alerts import late_lines as L

FRI = dt.date(2026, 12, 4)


class LateLinesTests(unittest.TestCase):
    def test_every_five_minutes(self):
        self.assertTrue(L.due(dt.datetime(2026, 12, 5, 0, 5)))
        self.assertTrue(L.due(dt.datetime(2026, 12, 5, 1, 0)))
        self.assertFalse(L.due(dt.datetime(2026, 12, 5, 1, 2)))

    def test_final_means_the_2am_read(self):
        self.assertTrue(L.is_final("2026-12-05 2:02:09", FRI))
        self.assertTrue(L.is_final("2026-12-05 12:40:00", FRI))   # deferred
        self.assertFalse(L.is_final("2026-12-05 1:50:00", FRI))
        self.assertFalse(L.is_final("2026-12-04 23:58:01", FRI))
        self.assertFalse(L.is_final("", FRI))

    def test_after_midnight(self):
        self.assertTrue(L.after_midnight("2026-12-05 0:12:00", FRI))
        self.assertFalse(L.after_midnight("2026-12-04 23:58:01", FRI))
        self.assertFalse(L.after_midnight("junk", FRI))

    def test_titles_name_the_day_without_zero_pads(self):
        self.assertEqual(L.title(FRI, final=True), "FINAL for Friday 12/4")
        self.assertEqual(L.title(FRI, final=False),
                         "Friday 12/4 - lines after midnight")

    def test_write_back_keeps_credit_counts(self):
        merged = {"MARIA": {"Air": 0, "NL": 8}}
        last = {"MARIA": {"Air": 0, "NL": 4, "cc": 2}, "ANA": {"cc": 1}}
        out = L.with_kept_extras(merged, last, ("Air", "NL"))
        self.assertEqual(out["MARIA"], {"Air": 0, "NL": 8, "cc": 2})
        self.assertEqual(out["ANA"], {"cc": 1})

    def test_nothing_sent_for_days_before_go_live(self):
        # Returns before any Sheets read, so no relay is touched here.
        self.assertEqual(L.post_late_lines(FRI, send=True), 0)

    def test_one_list_for_both_halves(self):
        # The laptop's night reads and Lucy 1's texts read the same set, so
        # an office can't get one half without the other.
        self.assertIs(L._offices(), C.LATE_NIGHT_OFFICES)
        self.assertIn("samuel", C.LATE_NIGHT_OFFICES)

    def test_poster_script_runs_late_lines_at_night(self):
        sh = Path("deploy/icd_alerts_poster.sh").read_text()
        self.assertIn("automations.icd_alerts.late_lines", sh)
        self.assertIn('[ "$HOUR" -gt 2 ] && exit 0', sh)


if __name__ == "__main__":
    unittest.main()
