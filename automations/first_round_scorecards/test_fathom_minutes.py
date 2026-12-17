"""Interview length = the talking time (Megan, 2026-12-16).

A Zoom left open all day made a 433-minute recording with an hour of
talking, and the scorecard said "Average interview: 433 min"."""
import unittest

from automations.first_round_scorecards import fathom


def _m(opened_min, stamps):
    return {"recording_start_time": "2026-12-16T14:49:00Z",
            "recording_end_time": f"2026-12-16T{14 + (49 + opened_min) // 60:02d}:{(49 + opened_min) % 60:02d}:00Z",
            "transcript": [{"timestamp": s, "text": "hi", "speaker": {}} for s in stamps]}


class TalkingTimeTest(unittest.TestCase):
    def test_all_day_meeting_counts_only_the_talking(self):
        # Victoria's 12/16: open 433 min, last line at 1:00:23
        self.assertEqual(fathom.minutes(_m(433, ["00:00:05", "00:30:00", "01:00:23"])), 60)

    def test_quiet_start_is_not_counted(self):
        self.assertEqual(fathom.minutes(_m(25, ["00:04:00", "00:22:00"])), 18)

    def test_never_more_than_the_recording(self):
        self.assertEqual(fathom.minutes(_m(10, ["00:00:00", "00:15:00"])), 10)

    def test_no_times_falls_back_to_the_recording(self):
        self.assertEqual(fathom.minutes(_m(17, [])), 17)
        self.assertEqual(fathom.minutes(_m(17, ["00:01:00"])), 17)
        self.assertEqual(fathom.minutes(_m(17, ["", "x"])), 17)

    def test_minutes_and_seconds_stamps(self):
        self.assertEqual(fathom.minutes(_m(30, ["00:10", "12:10"])), 12)

    def test_no_recording_times_uses_the_talking(self):
        m = _m(0, ["00:00:00", "00:21:00"])
        del m["recording_end_time"]
        self.assertEqual(fathom.minutes(m), 21)
        self.assertEqual(fathom.minutes({}), 0)


if __name__ == "__main__":
    unittest.main()
