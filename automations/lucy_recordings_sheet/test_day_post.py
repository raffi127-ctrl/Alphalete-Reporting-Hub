"""End-of-day all-office scorecards post (Raf 2026-11-30).

    python -m unittest automations.lucy_recordings_sheet.test_day_post
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.lucy_recordings_sheet import day_post as dp

D = dt.date
EXPORT = {"owners": [{"id": "o1", "name": "Rafael Hidalgo"}, {"id": "o2", "name": "Jacob Dover"},
                     {"id": "o3", "name": "Cody Cannon"}],
          "reps": {"U1": {"owner_id": "o1"}, "U2": {"owner_id": "o2"}, "U3": {"owner_id": "o3"}},
          "names": {"U1": "Ana Lopez", "U2": "Ben Cruz"}}


def rec(uid, ts):
    return {"uid": uid, "ts": ts, "pdf": "x.pdf", "score": 7.0}


class Tags(unittest.TestCase):
    def test_cody_always_raf_for_two_weeks(self):
        self.assertEqual(dp.tags_for(D(2026, 12, 1)), "<@U06JC024Y2U> <@U045Z8N0ZQC>")
        self.assertEqual(dp.tags_for(D(2026, 12, 14)), "<@U06JC024Y2U> <@U045Z8N0ZQC>")
        self.assertEqual(dp.tags_for(D(2026, 12, 15)), "<@U06JC024Y2U>")


class PlanDay(unittest.TestCase):
    def test_only_that_day_only_cody(self):
        kept = [rec("U1", "2026-12-01T10:00:00"), rec("U2", "2026-12-01T15:00:00"),
                rec("U3", "2026-12-01T16:00:00"), rec("U3", "2026-11-30T10:00:00")]
        p = dp.plan_day(kept, EXPORT, {}, D(2026, 12, 1))
        self.assertEqual(list(p), ["Cody Cannon"])
        self.assertEqual(len(p["Cody Cannon"]["2026-12-01"]), 1)

    def test_owner_name_with_extra_words(self):
        self.assertTrue(dp.is_owner("Owner: Cody Cannon"))
        self.assertFalse(dp.is_owner("Cody Smith"))


class Message(unittest.TestCase):
    def test_title_tags_and_list(self):
        rows = [["10:00 AM", "Ana Lopez", "Cody Cannon", 25, 7.0, "Counted"]]
        m = dp.message(D(2026, 12, 1), rows)
        self.assertTrue(m.startswith("*LUCY 2nd Round Scorecards — Tuesday, Dec 1*"))
        self.assertIn("<@U06JC024Y2U>", m)
        self.assertIn("Ana L.", m)
        self.assertNotIn("Yesterday", m)


class Post(unittest.TestCase):
    def test_once_a_day_and_pdfs_in_thread(self):
        c = mock.MagicMock()
        c.chat_postMessage.return_value = {"ts": "1.2"}
        rows = [["10:00 AM", "Ana Lopez", "Cody Cannon", 25, 7.0, "Counted"]]
        pdfs = {("Cody Cannon", "2026-12-01"): (Path("a.pdf"), 1)}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(dp, "LEDGER_DIR", Path(t)), \
                mock.patch.object(dp, "PAUSE_S", 0):
            self.assertEqual(dp.post(c, "C9", D(2026, 12, 1), rows, pdfs, log=lambda *_: None), "1.2")
            self.assertEqual(dp.post(c, "C9", D(2026, 12, 1), rows, pdfs, log=lambda *_: None), "")
        self.assertEqual(c.chat_postMessage.call_count, 1)
        self.assertEqual(c.files_upload_v2.call_args.kwargs["thread_ts"], "1.2")


if __name__ == "__main__":
    unittest.main()
