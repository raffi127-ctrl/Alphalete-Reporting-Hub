"""The morning knocks thread for the ECO offices without one in their metrics."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from automations.icd_alerts import knocks_morning as M

TODAY = dt.date(2026, 12, 9)                      # a Wednesday
OFFICE = NS(key="zz", owner="Zed Zulu", label="Zed's Local Office",
            campaign="nds", active=True, saturday=True, day_end="20:30",
            sat_end="17:00", timezone="America/Chicago")


def relay(day, received="21:00:00", knocks=100, key="zz"):
    rows = [{"id": "1", "rep": "Rep One", "total leads knocked": str(knocks),
             "total knocks": str(knocks), "first knock": "1:00 PM",
             "last knock": "7:00 PM", "no answer": "60",
             "talk to - not interested": "30",
             "presentation – not interested": "5", "come back": "2",
             "sale": "1", "inaccessible": "2", "do not knock": "0"}]
    return [key, day, json.dumps(rows if knocks else []), "[]", "1",
            "%s %s" % (day, received), "", ""]


class Offices(unittest.TestCase):
    def test_the_metrics_offices_are_not_posted_twice(self):
        for key in ("raf", "cody", "kash", "trang", "dana", "khalil-nds"):
            self.assertFalse(M.covers(key), key)

    def test_the_ones_without_knocks_in_metrics_are_ours(self):
        for key in ("zaid", "aiden", "atef", "george", "joseph", "luke",
                    "jamis", "eveliz", "valeria", "ryan", "roshan", "nicolas"):
            self.assertTrue(M.covers(key), key)

    def test_a_board_its_owner_stopped_stays_stopped(self):
        self.assertFalse(M.covers("carlos-b2batt"))

    def test_b2b_takes_the_section_out_of_its_metrics_thread(self):
        from automations.b2b_metrics import offices as B, runner as R
        self.assertNotIn("knocks", R.expected_ids(B.get("luke")))

    def test_two_owners_in_one_room_get_their_own_thread(self):
        approved = {"carlos": [NS(id="C1")], "nicolas": [NS(id="C1")],
                    "luke": [NS(id="C2")]}
        self.assertIn("(Nicolas", M.thread_title("C1", "Nicolas M", approved))
        self.assertNotIn("(", M.thread_title("C2", "Luke B", approved))


class Days(unittest.TestCase):
    def test_a_day_cut_short_is_left_out_not_zero(self):
        mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
        got = M.days_relayed(OFFICE, [[], relay("12/7/2026", "18:31:00"),
                                      relay("12/8/2026")], [mon, tue],
                             log=lambda *_: None)
        self.assertEqual(list(got), [tue])


class Build(unittest.TestCase):
    def build(self, *rows, today=TODAY):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(M, "OUT_DIR", Path(d)), \
             mock.patch("automations.weekly_knock_dispositions.teams.load",
                        return_value=None):
            return M.build(OFFICE, [[], *rows], today, log=lambda *_: None)

    def test_both_boards(self):
        b = self.build(relay("12/7/2026"), relay("12/8/2026"))
        self.assertTrue(b["day"] and b["week"])
        self.assertIn("Dec 7–8 (week so far)", b["week_text"])
        self.assertNotIn("Not included", b["week_text"])

    def test_a_missing_day_is_named(self):
        b = self.build(relay("12/8/2026"))
        self.assertIn("Not included: Dec 7", b["week_text"])

    def test_nobody_knocking_posts_nothing(self):
        self.assertIsNone(self.build(relay("12/7/2026", knocks=0),
                                     relay("12/8/2026", knocks=0)))

    def test_a_handful_of_knocks_is_not_a_board(self):
        self.assertIsNone(self.build(relay("12/7/2026", knocks=3),
                                     relay("12/8/2026", knocks=0)))

    def test_monday_shows_the_finished_week_and_no_sunday(self):
        b = self.build(relay("12/8/2026"), today=dt.date(2026, 12, 14))
        self.assertEqual(b["day"], [])
        self.assertNotIn("so far", b["week_text"])


class Run(unittest.TestCase):
    def go(self, built, hour=8, state=None, upload=None):
        client = mock.Mock()
        if upload:
            client.files_upload_v2.side_effect = upload
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        st = Path(d.name) / "s.json"
        P = "automations.icd_alerts.post."
        S = "automations.shared.slack_metrics_post."
        with mock.patch.object(M, "STATE", st), \
             mock.patch.object(M, "office_keys", return_value=["zz"]), \
             mock.patch.object(M.O, "get", return_value=OFFICE), \
             mock.patch.object(M, "build", return_value=built), \
             mock.patch(P + "approved_channels",
                        return_value={"zz": [NS(id="C9")]}), \
             mock.patch(P + "_dm") as dm, \
             mock.patch("automations.rashad_metrics.knocks_relay."
                        "_knocks_values", return_value=[[]]), \
             mock.patch(S + "ensure_named_thread",
                        return_value={"thread_ts": "1.1"}), \
             mock.patch(S + "_client", return_value=client):
            for _ in range(4):
                M.run(TODAY, send=True,
                      now=dt.datetime(2026, 12, 9, hour, 0),
                      log=lambda *_: None)
        return client.files_upload_v2, dm

    BUILT = {"waiting": False, "day": [Path("d.png")], "week": [Path("w.png")],
             "day_text": "d", "week_text": "w"}

    def test_each_board_goes_out_once(self):
        up, dm = self.go(self.BUILT)
        self.assertEqual(up.call_count, 2)
        self.assertEqual({c.kwargs["thread_ts"] for c in up.call_args_list},
                         {"1.1"})
        dm.assert_not_called()

    def test_a_failure_half_way_does_not_repeat_the_first_half(self):
        up, _ = self.go(self.BUILT, upload=[None, RuntimeError("x"), None])
        self.assertEqual([c.kwargs["initial_comment"]
                          for c in up.call_args_list], ["d", "w", "w"])

    def test_it_waits_for_yesterday_then_goes_without(self):
        late = dict(self.BUILT, waiting=True, day=[])
        self.assertEqual(self.go(late, hour=8)[0].call_count, 0)
        self.assertEqual(self.go(late, hour=10)[0].call_count, 1)

    def test_three_failures_tell_a_person_once(self):
        up, dm = self.go(self.BUILT, upload=RuntimeError("no"))
        self.assertEqual(up.call_count, M.MAX_TRIES)
        self.assertEqual(dm.call_count, len(M.O.APPROVERS))


class Clock(unittest.TestCase):
    def test_mornings_only(self):
        at = lambda h, m: dt.datetime(2026, 12, 9, h, m)
        self.assertTrue(M.due(at(8, 0)))
        self.assertFalse(M.due(at(8, 1)))
        self.assertFalse(M.due(at(12, 0)))


if __name__ == "__main__":
    unittest.main()
