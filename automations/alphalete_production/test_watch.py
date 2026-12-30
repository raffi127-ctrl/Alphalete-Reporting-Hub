import datetime as dt
import unittest

from automations.alphalete_production import watch as W

TODAY = dt.date(2026, 12, 2)          # yesterday = Tue 12/1


def _grid(ana_tue="2", bo_tue="1", ana_running="9", bo_mon="3"):
    # cols: # | _ | name | running APPS | Campaign | MON Apps Int | TUES Apps Int
    return [
        ["#", "", "", "RUNNING", "Campaign", "MON", "", "TUES", ""],
        ["", "", "", "", "", "30", "", "1", ""],
        ["", "", "Name", "APPS", "", "Apps", "Int", "Apps", "Int"],
        ["1", "", "Ana", ana_running, "Spectrum", "1", "0", ana_tue, "1"],
        ["2", "", "Bo", "5", "Fiber", bo_mon, "0", bo_tue, "0"],
        ["", "", "", "", "", "", "", "", ""],
        ["", "", "TOTALS", "", "", "", "", "", ""],
    ]


class FingerprintTest(unittest.TestCase):
    def fp(self, **kw):
        return W.board_fingerprint(_grid(**kw), TODAY)

    def test_yesterday_edit_changes_it(self):
        self.assertNotEqual(self.fp(), self.fp(bo_tue="4"))     # highrollers

    def test_spectrum_earlier_day_does_not(self):
        base = W.board_fingerprint(_grid(), TODAY)
        g = _grid()
        g[3][5] = "7"                                           # Ana (Spectrum) Monday
        self.assertEqual(base, W.board_fingerprint(g, TODAY))

    def test_running_total_does_not(self):
        # the 5-min sweep adds TODAY's sales to running totals all day
        self.assertEqual(self.fp(), self.fp(ana_running="12"))

    def test_non_spectrum_earlier_day_does_not(self):
        self.assertEqual(self.fp(), self.fp(bo_mon="8"))

    def test_moving_a_row_does_not(self):
        g = _grid()
        g[3], g[4] = g[4], g[3]
        self.assertEqual(self.fp(), W.board_fingerprint(g, TODAY))

    def test_roll_call_mark_does_not(self):
        for mark in ("X", "T", "O-NA", ""):
            self.assertEqual(self.fp(bo_tue="0.00"), self.fp(bo_tue=mark))

    def test_week_tag_on_the_name_does_not(self):
        g = _grid()
        g[3][2] = "Ana (Wk 2)"
        self.assertEqual(self.fp(), W.board_fingerprint(g, TODAY))

    def test_sale_moved_to_another_rep_changes_it(self):
        self.assertNotEqual(self.fp(ana_tue="2", bo_tue="1"),
                            self.fp(ana_tue="1", bo_tue="2"))

    def test_spectrum_sale_typed_late_changes_it(self):
        self.assertNotEqual(self.fp(ana_tue="0.00"), self.fp(ana_tue="7.00"))


class RebaselineTest(unittest.TestCase):
    def test_only_todays_old_version_baseline(self):
        old = {"date": TODAY.isoformat(), "posted": "A"}
        self.assertTrue(W.needs_rebaseline(old, TODAY))
        self.assertFalse(W.needs_rebaseline(
            dict(old, fp_version=W.FP_VERSION), TODAY))
        self.assertFalse(W.needs_rebaseline(dict(old, date="2026-12-01"), TODAY))
        self.assertFalse(W.needs_rebaseline({}, TODAY))


class DecideTest(unittest.TestCase):
    def st(self, **kw):
        return dict({"date": TODAY.isoformat(), "posted": "A", "reposts": 0,
                     "pending": None}, **kw)

    def test_no_post_today(self):
        a, _ = W.decide({"date": "2026-12-01", "posted": "A"}, TODAY, "B")
        self.assertTrue(a.startswith("none"))

    def test_same(self):
        a, _ = W.decide(self.st(), TODAY, "A")
        self.assertTrue(a.startswith("none"))

    def test_change_waits_one_tick_then_reposts(self):
        a, s = W.decide(self.st(), TODAY, "B")
        self.assertTrue(a.startswith("wait"))
        a, _ = W.decide(s, TODAY, "B")
        self.assertEqual(a, "repost")

    def test_still_typing_keeps_waiting(self):
        _, s = W.decide(self.st(), TODAY, "B")
        a, _ = W.decide(s, TODAY, "C")
        self.assertTrue(a.startswith("wait"))

    def test_cap(self):
        a, _ = W.decide(self.st(reposts=W.MAX_REPOSTS, pending="B"), TODAY, "B")
        self.assertTrue(a.startswith("none"))


class UpdateBannerTest(unittest.TestCase):
    def _run(self, env):
        import os
        from unittest import mock
        from automations.alphalete_production import slack_post as S
        seen = []
        fake = lambda client, ch, caps, secs, today, banner="": (
            seen.append(banner) or {"ok": True})
        with mock.patch.dict(os.environ, env, clear=False),                 mock.patch.object(S.smp, "_client", return_value=object()),                 mock.patch.object(S.smp, "mirror_channels", return_value=[]),                 mock.patch.object(S, "_post_thread", side_effect=fake):
            os.environ.pop("ALPHALETE_UPDATE", None) if not env else None
            S.post_all([], [], TODAY)
        return seen

    def test_update_flags_the_post(self):
        self.assertEqual(self._run({"ALPHALETE_UPDATE": "1"}),
                         [__import__("automations.alphalete_production.slack_post",
                                     fromlist=["x"]).UPDATE_BANNER])
        self.assertIn("UPDATE", self._run({"ALPHALETE_UPDATE": "1"})[0])

    def test_4am_post_unchanged(self):
        self.assertEqual(self._run({}), [""])


class TransfersTest(unittest.TestCase):
    def test_runs_once_after_two_equal_ticks_and_again_on_a_change(self):
        got, st = [], {}
        for fp in ("a", "a", "a", "b", "c", "c", "c"):
            go, st = W.decide_transfers(st, TODAY, fp)
            got.append(go)
        self.assertEqual(got, [False, True, False, False, False, True, False])

    def test_new_day_starts_over(self):
        go, st = W.decide_transfers({"date": "2026-12-01", "ran": "a", "pending": "a"},
                                    TODAY, "a")
        self.assertFalse(go)
        self.assertTrue(W.decide_transfers(st, TODAY, "a")[0])


class OrgBoardTest(unittest.TestCase):
    ROWS = [["Spectrum", "", "30", "136"],                 # product summary
            ["1", "Rafael Hidalgo", "30", "136"],
            ["Spectrum", "", "Monday", "Tuesday", "Wednesday"],
            ["1", "Rafael Hidalgo", "30", "0", ""]]

    def test_reads_the_daily_section(self):
        self.assertEqual(W.org_board_spectrum(self.ROWS, dt.date(2026, 12, 28)), 30)
        self.assertEqual(W.org_board_spectrum(self.ROWS, dt.date(2026, 12, 29)), 0)
        self.assertIsNone(W.org_board_spectrum(self.ROWS, dt.date(2026, 12, 30)))

    def _ticks(self, counts, shown, rc=0):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.org_sales_board import spectrum_pull as S
        ws = mock.Mock()
        rows = [list(r) for r in self.ROWS]
        rows[3][3] = str(shown)
        ws.worksheet.return_value.get.return_value = rows
        today, day = dt.date(2026, 12, 30), dt.date(2026, 12, 29)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(W, "ORG_PATH", Path(d) / "s.json"), \
                mock.patch.object(W.capture, "open_by_key", return_value=ws), \
                mock.patch.object(W.subprocess, "call", return_value=rc) as call:
            for n in counts:
                with mock.patch.object(S, "count_board", return_value={day: n}):
                    W.refresh_org_board([], today, False)
        return call.call_count

    def test_late_sales_repull_once(self):
        self.assertEqual(self._ticks([0, 0, 25, 25, 25], shown=0), 1)

    def test_same_number_does_nothing(self):
        self.assertEqual(self._ticks([25, 25, 25], shown=25), 0)

    def test_failed_repull_is_retried(self):
        self.assertEqual(self._ticks([25, 25, 25], shown=0, rc=75), 2)


if __name__ == "__main__":
    unittest.main()
