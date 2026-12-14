"""The week-so-far board: which days, how they add up, where it posts."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.knocks_running_week import run as R, week as W
from automations.weekly_knock_dispositions import board as B, pull as P

MON = dt.date(2026, 12, 7)


def day(i):
    return MON + dt.timedelta(days=i)


def rec(rid="1", rep="Rep One", leads=100, knocks=120, noans=60, inacc=5,
        first="1:00 PM", last="7:00 PM", gaps=60, **kw):
    return {"ID": rid, "Rep": rep, "Total Leads Knocked": leads,
            "Total Knocks": knocks, "Total Talk to": 20, "First Knock": first,
            "Last Knock": last, "No answer": noans,
            "Talk To - Not Interested": 10, "Presentation – Not Interested": 5,
            "Come Back": 3, "Sale": 2, "Inaccessible": inacc,
            "Do Not Knock": 0, "Gaps": 1, "Total Gaps (min)": gaps, **kw}


class Window(unittest.TestCase):
    def test_wednesday_is_monday_and_tuesday(self):
        self.assertEqual(W.window(day(2)), (MON, 2))

    def test_tuesday_is_monday_alone(self):
        self.assertEqual(W.window(day(1)), (MON, 1))

    def test_sunday_and_monday_are_the_finished_week(self):
        self.assertEqual(W.window(day(6)), (MON, 6))
        self.assertEqual(W.window(day(7)), (MON, 6))


class Build(unittest.TestCase):
    def test_days_add_up_and_average_over_the_days_so_far(self):
        rows = W.build_rows({day(0): [rec(knocks=100)],
                             day(1): [rec(knocks=200)]}, MON)
        self.assertEqual(rows[0][P.K_TOTAL_KNOCKS], 300)
        self.assertEqual(rows[0][P.K_DAILY_KNOCKS], [100, 200, 0, 0, 0, 0])
        t = dict(zip(B.headers_for([]), B.totals_row(rows, None, [], days=2)))
        self.assertEqual(float(t["Mon–Fri Avg Doors / Day"]), 150)

    def test_a_day_off_does_not_pull_the_average_down(self):
        rows = W.build_rows({day(0): [rec(knocks=100)], day(1): []}, MON)
        t = dict(zip(B.headers_for([]), B.totals_row(rows, None, [], days=2)))
        self.assertEqual(float(t["Mon–Fri Avg Doors / Day"]), 100)

    def test_talk_tos_count_like_the_sunday_board(self):
        # 100 leads - 60 no answer - 5 inaccessible, not the daily's 20.
        self.assertEqual(W.talk_tos(rec()), 35)

    def test_a_log_row_reads_the_same_as_a_fresh_one(self):
        self.assertEqual(
            W.talk_tos({k: str(v) for k, v in rec().items()}), 35)

    def test_no_time_tracker_is_not_a_day_without_gaps(self):
        rows = W.build_rows({day(0): [rec(**{"Total Gaps (min)": ""})]}, MON)
        self.assertNotIn(P.K_GAP_MIN, rows[0])

    def test_one_rep_is_matched_by_badge_not_by_spelling(self):
        rows = W.build_rows({day(0): [rec(rep="Rep One")],
                             day(1): [rec(rep="Rep  One ")]}, MON)
        self.assertEqual(len(rows), 1)


class Log(unittest.TestCase):
    HEAD = ["Date", "Office"] + list(rec())

    def grid(self, *rows):
        return [self.HEAD] + [[d, o] + [str(v) for v in r.values()]
                              for d, o, r in rows]

    def test_only_this_office_and_a_repeated_rep_once(self):
        got = W.rows_from_log(self.grid(
            ("2026-12-07", "Cody Cannon", rec()),
            ("2026-12-07", "Cody Cannon", rec()),
            ("2026-12-07", "Someone Else", rec("2"))), "Cody Cannon", {})
        self.assertEqual([len(v) for v in got.values()], [1])

    def test_an_nds_day_is_left_to_the_next_source(self):
        r = rec(**{"Talk To - Not Interested": ""})
        self.assertEqual(W.rows_from_log(
            self.grid(("2026-12-07", "Cody Cannon", r)), "Cody Cannon", {}), {})


class Render(unittest.TestCase):
    def test_the_finished_week_headers_are_untouched(self):
        self.assertEqual(B.span_header("Mon–Sat Total Apps", 2),
                         "Mon–Tue Total Apps")
        self.assertEqual(B.span_header("Mon–Sat Total Apps", 1),
                         "Mon Total Apps")


class Post(unittest.TestCase):
    def go(self, today, png=Path("x.png"), email=None):
        with mock.patch.object(R, "build", return_value=(png, MON, 2)) as b, \
             mock.patch("automations.shared.slack_metrics_post._email_capture",
                        return_value=email), \
             mock.patch("automations.shared.slack_metrics_post."
                        "ensure_knocks_thread",
                        return_value={"thread_ts": "9.9"}) as t, \
             mock.patch("automations.shared.slack_metrics_post."
                        "post_reply_with_image",
                        return_value={"ok": True}) as img, \
             mock.patch("automations.shared.slack_metrics_post."
                        "post_reply_text_only",
                        return_value={"ok": True}) as txt:
            rc = R.run("Cody Cannon", today, live=True)
        return rc, b, t, img, txt

    def test_posts_into_the_knocks_thread(self):
        rc, _b, _t, img, _x = self.go(day(2))
        self.assertEqual(rc, 0)
        self.assertEqual(img.call_args.kwargs["thread_ts"], "9.9")
        self.assertIn("week so far", img.call_args.kwargs["comment"])

    def test_sunday_and_monday_belong_to_the_finished_board(self):
        for i in (6, 7):
            rc, b, t, *_ = self.go(day(i))
            self.assertEqual(rc, 0)
            b.assert_not_called()
            t.assert_not_called()

    def test_an_email_office_still_gets_it_on_sunday(self):
        self.assertEqual(self.go(day(6), email="dir")[3].call_count, 1)

    def test_nobody_knocked_says_so(self):
        _rc, _b, _t, img, txt = self.go(day(2), png=None)
        img.assert_not_called()
        self.assertIn("No data available", txt.call_args.args[0])

    def test_a_missing_day_posts_nothing(self):
        with mock.patch.object(R, "build", side_effect=RuntimeError("no day")), \
             mock.patch("automations.shared.slack_metrics_post._email_capture",
                        return_value=None), \
             mock.patch("automations.shared.slack_metrics_post."
                        "ensure_knocks_thread") as t:
            self.assertEqual(R.run("Cody Cannon", day(2), live=True), 1)
        t.assert_not_called()


class Apps(unittest.TestCase):
    TSV = ("Owner Name\tRep\tProduct Type\tMonday\tTuesday\tTotal\n"
           "X\tRep One\tNEW INTERNET\t1,200\t\t1200\n")

    def has(self, day_name):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.csv"
            f.write_text(self.TSV, encoding="utf-16")
            return R._has_sales(f, day_name)

    def test_a_day_tableau_does_not_have_yet(self):
        self.assertTrue(self.has("Monday"))
        self.assertFalse(self.has("Tuesday"))
        self.assertFalse(self.has("Wednesday"))


class Runner(unittest.TestCase):
    def test_the_two_boards_travel_together(self):
        from automations.office_metrics import runner as O
        d, w, x = ({"slug": s} for s in ("knocks_gaps", "knocks_week", "abp"))
        self.assertEqual(O._pair_knocks([x, d], [d, w, x]), [x, d, w])
        self.assertEqual(O._pair_knocks([x, w], [d, w, x]), [x])

    def test_every_office_that_has_the_daily_has_the_weekly(self):
        from automations.office_metrics import offices as F, runner as O
        offs = getattr(F, "OFFICES")
        for o in (offs.values() if isinstance(offs, dict) else offs):
            s = [m["slug"] for m in O.metrics_for(o)]
            self.assertEqual("knocks_gaps" in s, "knocks_week" in s, o.key)
            if "knocks_gaps" in s:
                self.assertEqual(s[s.index("knocks_gaps") + 1], "knocks_week")


if __name__ == "__main__":
    unittest.main()
