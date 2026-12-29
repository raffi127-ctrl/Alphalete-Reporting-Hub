"""The week header has no year (2026-12-29: 'WE 01.03' read as January 2026, and
every run rolled the tab one more week -- seven before anybody looked)."""
import datetime as dt
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.org_active_headcount import daily as d


def _on(label, today):
    with mock.patch.object(d, "find_ongoing", return_value={"wcols": [(3, label)]}):
        return d.board_sunday([], today)


class TheYearOfTheWeekHeader(unittest.TestCase):

    def test_january_seen_from_december_is_next_year(self):
        self.assertEqual(_on("WE 01.03", dt.date(2026, 12, 29)), dt.date(2027, 1, 3))

    def test_december_seen_from_january_is_last_year(self):
        self.assertEqual(_on("WE 12.27", dt.date(2027, 1, 2)), dt.date(2026, 12, 27))

    def test_an_ordinary_week(self):
        self.assertEqual(_on("WE 09.20", dt.date(2026, 9, 18)), dt.date(2026, 9, 20))
        self.assertEqual(_on("WE 09.13", dt.date(2026, 9, 15)), dt.date(2026, 9, 13))

    def test_a_leap_day_sunday(self):
        self.assertEqual(_on("WE 02.29", dt.date(2032, 3, 1)), dt.date(2032, 2, 29))


class NeverRollsALongWay(unittest.TestCase):

    def _run(self, on, today, reason=""):
        ws = mock.MagicMock()
        with mock.patch.object(d, "paused_reason", return_value=reason), \
                mock.patch.object(d, "open_tab", return_value=ws) as opened, \
                mock.patch.object(d, "board_sunday", return_value=on), \
                mock.patch.object(d, "apply_roll", side_effect=AssertionError("rolled")):
            try:
                return d.run(apply_changes=True, today=today, logfn=lambda *_: None), opened, ws
            except RuntimeError as e:
                return e, opened, ws

    def test_a_year_behind_stops_and_writes_nothing(self):
        got, _, ws = self._run(dt.date(2026, 1, 3), dt.date(2026, 12, 29))
        self.assertIn("not rolling", str(got))
        ws.batch_update.assert_not_called()
        ws.batch_clear.assert_not_called()

    def test_paused_never_opens_the_tab_and_is_not_a_clean_run(self):
        got, opened, _ = self._run(dt.date(2027, 1, 3), dt.date(2026, 12, 29), "on hold")
        self.assertEqual(got, 1)
        opened.assert_not_called()


class DryRunWins(unittest.TestCase):

    def test_beside_apply(self):
        for argv, writes in ((["--apply"], True), (["--apply", "--dry-run"], False)):
            with mock.patch.object(d, "run", return_value=0) as r:
                d.main(argv)
            self.assertEqual(r.call_args.kwargs["apply_changes"], writes)


class ThePauseFile(unittest.TestCase):

    def test_there_or_not(self):
        f = pathlib.Path(tempfile.mkdtemp()) / "PAUSED"
        with mock.patch.object(d, "PAUSE_FILE", f):
            self.assertEqual(d.paused_reason(), "")
            f.write_text("why\n")
            self.assertEqual(d.paused_reason(), "why")

    def test_the_email_gate_sends_nothing_while_paused(self):
        from automations.board_emails import review_gate as rg
        with mock.patch.object(d, "paused_reason", return_value="on hold"), \
                mock.patch.object(rg, "build_preview", side_effect=AssertionError), \
                mock.patch.object(rg, "_find_post", side_effect=AssertionError):
            self.assertEqual(rg.main(["--board", "headcount", "--post"]), 1)
            self.assertEqual(rg.main(["--board", "headcount", "--post", "--refresh"]), 1)
            self.assertEqual(rg.main(["--board", "headcount", "--check", "--send"]), 0)


if __name__ == "__main__":
    unittest.main()
