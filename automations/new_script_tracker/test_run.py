"""python -m unittest automations.new_script_tracker.test_run  (no Google, no Slack)"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.new_script_tracker import run as R

D = dt.date
PERSON = {"name": "Valentina Rusconi", "start": "2026-12-11", "goal": 0.8,
          "baseline": {"showed": 67, "marked": 102}, "send_to": ["U04G5HJBGFN"]}


def row(d1, d2=None, result="", who="Valentina Rusconi", booked=True):
    return {R.DATE1: d1, R.WHO: who, R.BOOKED: "Booked" if booked else "Not Booked",
            R.DATE2: d2 or "", R.SHOWED: result}


class Counting(unittest.TestCase):
    def setUp(self):
        self.rows = [
            # old script: 1st round before start, 2nd round after -> never counted
            row("2026-12-10", "2026-12-12", "Showed"),
            row("2026-12-10", "2026-12-12", "No Show"),
            # new script
            row("2026-12-11", "2026-12-12", "Showed"),
            row("2026-12-11", "2026-12-12", "Showed"),
            row("2026-12-11", "2026-12-12", "Cancelled"),
            row("2026-12-11", "2026-12-12", ""),                 # not marked yet
            row("2026-12-12", "2026-12-14", "Showed"),
            row("2026-12-12", "2026-12-14", "Reschedule Requested"),
            row("2026-12-12", booked=False),
            row("2026-12-14", "2026-12-16", ""),
            row("2026-12-11", "2026-12-12", "Showed", who="Someone Else"),
        ]
        self.c = R.candidates(self.rows, "valentina  rusconi")   # name match ignores case/spaces

    def test_only_her_rows(self):
        self.assertEqual(len(self.c), 10)

    def test_old_script_candidates_are_left_out(self):
        s = R.day_stats(self.c, PERSON, D(2026, 12, 12))
        self.assertEqual(s["today"], {"booked": 4, "marked": 3, "showed": 2, "unmarked": 1})

    def test_unmarked_is_not_a_no_show(self):
        s = R.day_stats(self.c, PERSON, D(2026, 12, 12))
        self.assertAlmostEqual(s["today_pct"], 2 / 3)

    def test_day_over_day_and_running_total(self):
        s = R.day_stats(self.c, PERSON, D(2026, 12, 14))
        self.assertEqual(s["prev_day"], D(2026, 12, 12))
        self.assertAlmostEqual(s["today_pct"], 1 / 2)
        self.assertAlmostEqual(s["prev_pct"], 2 / 3)
        self.assertEqual((s["total"]["showed"], s["total"]["marked"]), (3, 5))
        self.assertAlmostEqual(s["total_prev_pct"], 2 / 3)
        self.assertEqual(s["firsts"], 1)
        self.assertEqual(s["coming_up"], 1)          # the 12/16 one
        msg = R.message(s)
        self.assertIn("1 of 2 showed — *50%* ⬇️ from 67% on Sat 12/12", msg)
        self.assertIn("3 of 5 showed — *60%* ⬇️ from 67%", msg)
        self.assertIn("Goal *80%* · before the script *66%*", msg)
        self.assertIn("1 2nd round not marked yet", msg)

    def test_day_one_has_no_show_results_yet(self):
        s = R.day_stats(self.c, PERSON, D(2026, 12, 11))
        msg = R.message(s)
        # Megan's trimmed post: title + goal line (+ link added in main), nothing else
        self.assertEqual(msg, "📈 *Valentina Rusconi · New 1st Round Script* — Fri 12/11\n"
                              "• Goal *80%* · before the script *66%*")

    def test_quiet_day_sends_nothing(self):
        self.assertIsNone(R.message(R.day_stats(self.c, PERSON, D(2026, 12, 13))))

    def test_before_start_counts_nothing(self):
        s = R.day_stats(self.c, PERSON, D(2026, 12, 10))
        self.assertEqual(s["firsts"], 0)
        self.assertIsNone(R.message(s))

    def test_baseline_uses_old_script_rows_with_a_result(self):
        b = R.baseline(self.c, D(2026, 12, 11))
        self.assertEqual((b["showed"], b["marked"]), (1, 2))


class Arrows(unittest.TestCase):
    def test_whole_percent_compare(self):
        self.assertEqual(R.arrow(0.596, 0.601), "➡️")
        self.assertEqual(R.arrow(0.7, 0.6), "⬆️")
        self.assertEqual(R.arrow(0.5, 0.6), "⬇️")
        self.assertEqual(R.arrow(None, 0.6), "")


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.flag = self.tmp / "sent.txt"
        p = mock.patch.object(R, "PAUSE_FLAG", self.tmp / "PAUSED")
        p.start()
        self.addCleanup(p.stop)

    def test_sends_at_7pm_mon_to_sat_once(self):
        self.assertIsNone(R.scheduled_gate(dt.datetime(2026, 12, 12, 19, 5), self.flag))   # Sat
        self.flag.write_text("x")
        self.assertIn("already", R.scheduled_gate(dt.datetime(2026, 12, 12, 19, 5), self.flag))

    def test_not_other_hours_or_sunday(self):
        self.assertIn("send hour", R.scheduled_gate(dt.datetime(2026, 12, 11, 18, 5), self.flag))
        self.assertIn("not a send day", R.scheduled_gate(dt.datetime(2026, 12, 13, 19, 5), self.flag))

    def test_pause_file(self):
        (self.tmp / "PAUSED").write_text("")
        self.assertIn("PAUSED", R.scheduled_gate(dt.datetime(2026, 12, 11, 19, 5), self.flag))


class NoSendWithoutFlag(unittest.TestCase):
    def test_print_only_by_default(self):
        rows = [row("2026-12-11", "2026-12-12", "Showed")]
        with mock.patch.object(R, "read_rows", return_value=rows), \
                mock.patch.object(R, "send") as send, \
                mock.patch.object(R, "OUT_DIR", Path(tempfile.mkdtemp())), \
                mock.patch.object(R, "load_config", return_value=[PERSON]), \
                mock.patch("automations.new_script_tracker.sheet.sync") as sync:
            R.main(["--date", "2026-12-12"])
        send.assert_not_called()
        sync.assert_not_called()          # a print-only run never writes the live sheet


class BaselineAndHistory(unittest.TestCase):
    def test_fixed_pct_wins(self):
        self.assertAlmostEqual(R.baseline_pct(dict(PERSON, baseline={"pct": 0.61})), 0.61)
        self.assertAlmostEqual(R.baseline_pct(PERSON), 67 / 102)

    def test_history_rows_and_running_pct(self):
        rows = [row("2026-12-14", "2026-12-15", "Showed"), row("2026-12-14", "2026-12-15", "No Show"),
                row("2026-12-15", "2026-12-16", "Showed"), row("2026-12-11", "2026-12-15", "Showed")]
        p = dict(PERSON, start="2026-12-14")
        h = R.history(R.candidates(rows, p["name"]), p, D(2026, 12, 16))
        self.assertEqual([r["day"] for r in h], [D(2026, 12, 14), D(2026, 12, 15), D(2026, 12, 16)])
        self.assertEqual((h[1]["showed"], h[1]["marked"]), (1, 2))      # the 12/11 old-script one left out
        self.assertAlmostEqual(h[2]["since"], 2 / 3)
        self.assertEqual(h[0]["firsts"], 2)


class Chart(unittest.TestCase):
    def test_no_results_no_chart(self):
        from automations.new_script_tracker import chart
        out = Path(tempfile.mkdtemp()) / "c.png"
        self.assertIsNone(chart.render([{"day": D(2026, 12, 14), "marked": 0}], name="X",
                                       start=D(2026, 12, 14), goal=0.8, before=0.61, path=out))
        self.assertFalse(out.exists())

    def test_last_seven_days(self):
        from automations.new_script_tracker import chart
        rows = [{"day": D(2026, 12, 1) + dt.timedelta(days=i), "marked": 2, "showed": 1,
                 "pct": 0.5, "since": 0.5} for i in range(10)]
        out = chart.render(rows, name="X", start=D(2026, 12, 1), goal=0.8, before=0.61,
                           path=Path(tempfile.mkdtemp()) / "c.png")
        self.assertTrue(out.exists())

    def test_bar_colors(self):
        from automations.new_script_tracker import chart
        self.assertEqual(chart.bar_color(0.80, 0.8, 0.61), chart.GREEN)
        self.assertEqual(chart.bar_color(0.70, 0.8, 0.61), chart.ORANGE)
        self.assertEqual(chart.bar_color(0.60, 0.8, 0.61), chart.RED)


if __name__ == "__main__":
    unittest.main()


class SendToGroup(unittest.TestCase):
    def _client(self, members):
        c = mock.Mock()
        c.auth_test.return_value = {"user_id": R.LUCY_USER_ID}
        c.conversations_members.return_value = {"members": members}
        return c

    def test_posts_to_the_group_when_lucy_is_in_it(self):
        c = self._client(["U1", R.LUCY_USER_ID])
        with mock.patch("automations.shared.slack_metrics_post._client", return_value=c):
            self.assertEqual(R.send("hi", ["C0CRMQBANCC"]), "C0CRMQBANCC")
        c.conversations_open.assert_not_called()
        c.chat_postMessage.assert_called_once()

    def test_refuses_when_lucy_is_not_in_the_group(self):
        c = self._client(["U1", "U2"])
        with mock.patch("automations.shared.slack_metrics_post._client", return_value=c):
            with self.assertRaises(SystemExit):
                R.send("hi", ["C0CRMQBANCC"])
        c.chat_postMessage.assert_not_called()
        c.files_upload_v2.assert_not_called()
