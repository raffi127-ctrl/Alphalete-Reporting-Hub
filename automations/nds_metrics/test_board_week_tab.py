"""Monday's NDS Sales Board pages = last week's final (Carlos 2026-12-14: "Yes
I want last weeks final numbers on Monday"). board_shots.week_tab, with the
Sheet faked.

  python -m unittest automations.nds_metrics.test_board_week_tab
"""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import board_shots as BS

MON, TUE = dt.date(2026, 12, 14), dt.date(2026, 12, 15)


class _WS:
    def __init__(self, title, b2="12.20", grid=None, wid=7):
        self.title, self.id, self._b2 = title, wid, b2
        self.grid = grid or [["", "NDS"], ["", b2], ["", "REP"], ["", ""], ["", "Ana Test"],
                             ["", "Teams — Current Week", "Apps"]]
        self.writes, self.b2_writes = [], []
        self.box = [["Teams — Current Week", "Apps"]]

    def get(self, rng, value_render_option=None):
        if value_render_option == "FORMULA":
            return self.box
        return [["", "", ""], ["", self._b2, ""], ["", "", ""]]

    def get_all_values(self):
        return self.grid

    def batch_update(self, writes, value_input_option=None):
        self.writes.extend(writes)

    def update(self, values=None, range_name=None, value_input_option=None):
        self.b2_writes.append((range_name, values, value_input_option))


class _Sheet:
    def __init__(self, live):
        self.live, self.tmp, self.deleted, self.requests = live, None, [], []

    def worksheet(self, title):
        assert title == BS.LIVE_TAB
        return self.live

    def worksheets(self):
        return [self.live] + ([self.tmp] if self.tmp else [])

    def duplicate_sheet(self, sid, new_sheet_name=None):
        self.tmp = _WS(new_sheet_name, b2=self.live._b2, grid=[list(r) for r in self.live.grid], wid=99)
        return self.tmp

    def batch_update(self, body):
        self.requests.append(body)

    def del_worksheet(self, ws):
        self.deleted.append(ws.title)


def _patched(sheet, snap):
    return [mock.patch("automations.recruiting_report.fill.open_by_key", return_value=sheet),
            mock.patch("automations.recruiting_report.fill._retry", lambda f, *a, **k: f(*a, **k)),
            mock.patch("automations.sales_boards.run.roll_snapshot", return_value=snap),
            mock.patch("automations.sales_boards.run.rewind_writes",
                       return_value=([{"range": "E5:K5", "values": [[1, 2, 0, "X", 3, 1, 2]]}], []))]


class RetryExport(unittest.TestCase):
    def _http(self, code):
        import requests
        e = requests.HTTPError("x")
        e.response = mock.Mock(status_code=code)
        return e

    def test_a_400_is_tried_again(self):
        fn = mock.Mock(side_effect=[self._http(400), "ok"])
        with mock.patch.object(BS.time, "sleep") as sleep:
            self.assertEqual(BS.retry_export(fn, "tab", log=lambda *_a: None), "ok")
        self.assertEqual(fn.call_count, 2)
        sleep.assert_called_once()

    def test_other_errors_and_the_last_try_raise(self):
        import requests
        with mock.patch.object(BS.time, "sleep"):
            with self.assertRaises(requests.HTTPError):
                BS.retry_export(mock.Mock(side_effect=self._http(403)), log=lambda *_a: None)
            fn = mock.Mock(side_effect=[self._http(400)] * BS.EXPORT_TRIES)
            with self.assertRaises(requests.HTTPError):
                BS.retry_export(fn, log=lambda *_a: None)
        self.assertEqual(fn.call_count, BS.EXPORT_TRIES)


class WeekTab(unittest.TestCase):
    def _run(self, day, sheet, snap):
        ps = _patched(sheet, snap) + [mock.patch.object(BS.time, "sleep")]
        for p in ps:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in ps])
        quiet = lambda *_a, **_k: None  # noqa: E731
        with BS.week_tab(day, log=quiet) as tab:
            return tab

    def test_not_monday_is_the_live_board_untouched(self):
        with mock.patch("automations.recruiting_report.fill.open_by_key",
                        side_effect=AssertionError("no sheet on a Tuesday")):
            with BS.week_tab(TUE) as tab:
                self.assertEqual(tab, BS.LIVE_TAB)

    def test_monday_before_the_roll_is_the_live_board(self):
        sheet = _Sheet(_WS(BS.LIVE_TAB, b2="12.13"))
        self.assertEqual(self._run(MON, sheet, snap=None), BS.LIVE_TAB)
        self.assertIsNone(sheet.tmp)

    def test_monday_after_the_roll_is_a_copy_rewound_to_last_week(self):
        sheet = _Sheet(_WS(BS.LIVE_TAB, b2="12.20"))
        tab = self._run(MON, sheet, snap={"reps": [{"name": "Ana Test"}], "_path": "snap.json"})
        self.assertTrue(tab.startswith("_nds_lastweek_"))
        self.assertEqual(sheet.tmp.title, tab)
        self.assertIn({"range": "E5:K5", "values": [[1, 2, 0, "X", 3, 1, 2]]}, sheet.tmp.writes)
        self.assertIn({"range": "B6", "values": [[BS.LAST_WEEK_TEAMS_LABEL]]}, sheet.tmp.writes)
        self.assertEqual(sheet.tmp.b2_writes, [("B2", [["12.13"]], "RAW")])   # the week that just closed, as text
        self.assertEqual(sheet.deleted, [tab])                                 # gone again afterwards
        self.assertEqual(sheet.live.writes, [])                                # the live board is only read

    def test_mondays_copy_leaves_this_weeks_new_starts_out_of_the_head_counts(self):
        """12/17: In Training counts the week's new starts. On Monday those are the NEW
        week's; last week's are rep rows by then."""
        from automations.sales_boards import teams_box as TB
        base = '=SUMPRODUCT(($O$5:$O$33=$B7)*($L$5:$L$33="NDS")*($B$5:$B$33<>""))'
        f = [["Teams — Current Week", "Apps", "Total Head Count"], ["AT&T NDS", "=1", base + TB.new_start_term("NDS", None, 33)],
             ["Red", "=1", base + TB.new_start_term("NDS", "$B8", 33)], ["Generational", "=1", base]]
        self.assertEqual(BS.last_week_heads(f, 6), [{"range": "D7", "values": [[base]]}, {"range": "D8", "values": [[base]]}])

    def test_every_copy_has_its_own_title_and_only_old_leftovers_go(self):
        # 12/14: a second copy under the same title was looked up to the first, deleted copy's id
        sheet = _Sheet(_WS(BS.LIVE_TAB, b2="12.20"))
        snap = {"reps": [{"name": "Ana Test"}], "_path": "snap.json"}
        first = self._run(MON, sheet, snap=snap)
        second = self._run(MON, sheet, snap=snap)
        self.assertNotEqual(first, second)
        now = 2_000_000_000
        self.assertTrue(BS.is_orphan(f"{BS.COPY_PREFIX}{now - 4000}_12_1", now))
        self.assertFalse(BS.is_orphan(f"{BS.COPY_PREFIX}{now - 60}_99_1", now))    # another run's live copy
        self.assertFalse(BS.is_orphan(f"{BS.COPY_PREFIX}x_1", now))

    def test_rolled_without_a_snapshot_says_so(self):
        sheet = _Sheet(_WS(BS.LIVE_TAB, b2="12.20"))
        with self.assertRaises(RuntimeError):
            self._run(MON, sheet, snap=None)
        self.assertIsNone(sheet.tmp)


if __name__ == "__main__":
    unittest.main()
