"""Lucy 3 -> Lucy 5 (Megan, 2026-12-31): one Lucy per night, never two or none.

    python -m unittest automations.captainship_night_knocks.test_machine_move
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from automations.captainship_night_knocks import run, schedule as S

CT = ZoneInfo("America/Chicago")


def at(y, m, d, hh, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=CT).astimezone(dt.timezone.utc)


def on(name):
    return mock.patch("automations.shared.hub_identity.machine_name",
                      return_value=name)


class OneLucyPerNight(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(S, "MOVED_ON", dt.date(2027, 1, 1))
        p.start()
        self.addCleanup(p.stop)

    def test_every_moment_has_exactly_one_sender(self):
        t = at(2026, 12, 31, 12)
        for _ in range(3 * 24 * 12):
            acting = []
            for m in ("Lucy 3", "Lucy 5"):
                with on(m):
                    if run.not_this_machine(S.night_of(t)) is None:
                        acting.append(m)
            self.assertEqual(len(acting), 1, t)
            t += dt.timedelta(minutes=5)

    def test_new_years_eve_stays_on_lucy_3_through_its_notice(self):
        for now in (at(2026, 12, 31, 20), at(2027, 1, 1, 0, 50),
                    at(2027, 1, 1, 1, 40)):
            self.assertEqual(S.machine_for(S.night_of(now)), "Lucy 3")
        for now in (at(2027, 1, 1, 20), at(2027, 1, 2, 0, 50),
                    at(2027, 1, 2, 17)):
            self.assertEqual(S.machine_for(S.night_of(now)), "Lucy 5")

    def test_a_computer_that_is_not_a_lucy_is_not_stopped(self):
        with on("EVE-PC"):
            self.assertIsNone(run.not_this_machine(dt.date(2027, 1, 5)))

    def test_the_wrong_lucy_sends_nothing(self):
        with on("Lucy 3"), mock.patch.object(run, "tick") as tick, \
                mock.patch.object(run, "notice") as notice, \
                mock.patch.object(S, "night_of",
                                  return_value=dt.date(2027, 1, 1)):
            self.assertEqual(run.main(["--tick", "--send", "--live"]), 0)
        tick.assert_not_called()
        notice.assert_not_called()

    def test_a_resend_on_the_wrong_lucy_is_refused(self):
        with on("Lucy 5"), mock.patch.object(run, "resend") as resend:
            self.assertEqual(run.main(
                ["--resend", "2026-12-30", "--send", "--live"]), 2)
        resend.assert_not_called()


class LiveNeverHarvests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(S, "MOVED_ON", dt.date(2027, 1, 1))
        p.start()
        self.addCleanup(p.stop)

    def test_live_tick(self):
        with on("Lucy 5"), mock.patch.object(run, "maybe_harvest") as h, \
                mock.patch.object(run, "tick", return_value=0), \
                mock.patch.object(run, "notice"), \
                mock.patch.object(run, "place_new_offices"), \
                mock.patch.object(S, "night_of",
                                  return_value=dt.date(2027, 1, 1)):
            run.main(["--tick", "--send", "--live"])
        h.assert_not_called()


class NewOffices(unittest.TestCase):
    def test_once_a_day_at_noon(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run, "OUT_DIR", Path(d)), \
                mock.patch("automations.captainship_night_knocks.await_zone"
                           ".main") as aw:
            self.assertFalse(run.place_new_offices(at(2027, 1, 4, 11, 55)))
            self.assertTrue(run.place_new_offices(at(2027, 1, 4, 12, 2)))
            self.assertFalse(run.place_new_offices(at(2027, 1, 4, 12, 7)))
            self.assertEqual(aw.call_count, 1)


if __name__ == "__main__":
    unittest.main()
