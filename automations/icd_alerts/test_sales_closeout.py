"""The sales board's hours and its 2am catch-up. No network, no browser."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import config as C
from automations.icd_alerts import sales_closeout as SC


def at(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


class SalesWindowTests(unittest.TestCase):
    def test_saturday_evening_is_read_now(self):
        # The gap the morning check found: Saturdays stopped at 17:00.
        self.assertTrue(C.in_sales_window(at("2026-09-19 20:45")))
        self.assertFalse(C.in_selling_window(at("2026-09-19 20:45")))

    def test_sunday_is_read(self):
        self.assertTrue(C.in_sales_window(at("2026-09-20 15:00")))

    def test_noon_to_midnight(self):
        self.assertFalse(C.in_sales_window(at("2026-09-21 11:59")))
        self.assertTrue(C.in_sales_window(at("2026-09-21 12:00")))
        self.assertTrue(C.in_sales_window(at("2026-09-21 23:59")))
        self.assertFalse(C.in_sales_window(at("2026-09-22 00:30")))


class CatchUpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(
            SC, "STATE", Path(self.tmp.name) / "sales_closeout.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_not_before_two(self):
        self.assertIsNone(SC.due(at("2026-09-22 01:59")))

    def test_yesterday_after_two(self):
        self.assertEqual(SC.due(at("2026-09-22 02:05")), dt.date(2026, 9, 21))

    def test_sunday_is_closed_out_too(self):
        # Seven days a week: Monday 2am finalises Sunday.
        self.assertEqual(SC.due(at("2026-09-21 02:05")), dt.date(2026, 9, 20))

    # AFTER MIDNIGHT (Samuel 2026-12-05): an office in LATE_NIGHT_OFFICES
    # re-reads the day just ended every 10 min until the 2am final.
    def _late(self, on=True):
        return mock.patch.object(C, "reads_late_night", return_value=on)

    def test_night_reads_only_for_an_office_that_asked(self):
        with self._late(False):
            self.assertIsNone(SC.night_due(at("2026-12-05 00:30")))
        with self._late():
            self.assertEqual(SC.night_due(at("2026-12-05 00:30")),
                             dt.date(2026, 12, 4))

    def test_night_reads_stop_at_the_2am_final(self):
        with self._late():
            self.assertEqual(SC.night_due(at("2026-12-05 01:59")),
                             dt.date(2026, 12, 4))
            self.assertIsNone(SC.night_due(at("2026-12-05 02:00")))
            self.assertIsNone(SC.night_due(at("2026-12-05 23:30")))

    def test_night_reads_are_ten_minutes_apart_and_leave_the_final_owed(self):
        seen, quiet = [], (lambda *_: None)
        with self._late():
            for t in ("00:02", "00:06", "00:12", "00:13"):
                SC.maybe_run_night(lambda d: seen.append(t) or 0,
                                   now=at("2026-12-05 " + t), log=quiet)
            self.assertEqual(seen, ["00:02", "00:12"])
            self.assertEqual(SC.due(at("2026-12-05 02:05")),
                             dt.date(2026, 12, 4))

    def test_a_failed_night_read_waits_its_turn(self):
        calls, quiet = [], (lambda *_: None)

        def boom(d):
            calls.append(d)
            raise RuntimeError("grid")
        with self._late():
            SC.maybe_run_night(boom, now=at("2026-12-05 00:20"), log=quiet)
            SC.maybe_run_night(boom, now=at("2026-12-05 00:22"), log=quiet)
        self.assertEqual(len(calls), 1)

    def test_the_night_read_precedes_the_gate_too(self):
        src = Path("automations/icd_alerts/run.py").read_text()
        gate = "if args.if_due and not (alerting or C.in_sales_window()):"
        self.assertLess(src.index("sales_closeout.maybe_run_night"),
                        src.index(gate))

    def test_once_done_it_stops(self):
        seen = []
        SC.maybe_run(lambda d: seen.append(d) or 0, now=at("2026-09-22 02:05"),
                     log=lambda *_: None)
        SC.maybe_run(lambda d: seen.append(d) or 0, now=at("2026-09-22 02:20"),
                     log=lambda *_: None)
        self.assertEqual(seen, [dt.date(2026, 9, 21)])

    def test_gives_up_after_the_cap(self):
        calls = []
        for i in range(SC.MAX_ATTEMPTS + 3):
            SC.maybe_run(lambda d: calls.append(d) or 1,
                         now=at("2026-09-22 02:05") + dt.timedelta(minutes=i),
                         log=lambda *_: None)
        self.assertEqual(len(calls), SC.MAX_ATTEMPTS)

    def test_a_crash_never_escapes(self):
        def boom(_d):
            raise RuntimeError("SaraPlus is down")
        self.assertIsNone(SC.maybe_run(boom, now=at("2026-09-22 02:05"),
                                       log=lambda *_: None))


if __name__ == "__main__":
    unittest.main()
