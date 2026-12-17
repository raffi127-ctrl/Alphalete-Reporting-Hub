"""The Hub's run log is read from the bottom, never whole (2026-12-17).

    python -m unittest automations.shared.test_hub_log
"""
import datetime as dt
import pathlib
import re
import unittest

from automations.shared import hub_log as H

TODAY = dt.date(2026, 12, 17)


class FakeLog:
    """A worksheet over `rows` (header excluded) that counts cells served and
    refuses the calls that download the whole tab."""

    def __init__(self, rows, blank=0):
        self.rows, self.blank, self.served = rows, blank, 0

    @classmethod
    def from_records(cls, records):
        """From dicts keyed by the log's headers (other tests build these)."""
        return cls([[str(r.get(h, "") or "") for h in H.HEADERS] for r in records])

    @property
    def row_count(self):
        return 1 + len(self.rows) + self.blank

    def get(self, a1):
        m = re.match(r"^A(\d+):([A-Z])$", a1)
        start, width = int(m.group(1)), ord(m.group(2)) - 64
        out = [r[:width] for r in self.rows[start - 2:]]
        self.served += len(out)
        return out

    def _no(self, *a, **k):
        raise AssertionError("the whole log was read")
    get_all_values = get_all_records = find = _no


def log(days, per_day):
    rows = []
    for d in range(days - 1, -1, -1):
        day = (TODAY - dt.timedelta(days=d)).isoformat()
        for i in range(per_day):
            rows.append(["%s-%d" % (day, i), day + "T08:00:00", "card", "Card",
                         "u", "m", "", "success", day + "T08:01:00", ""])
    return rows


class HubLog(unittest.TestCase):
    def test_today_costs_one_chunk_of_a_big_log(self):
        ws = FakeLog(log(80, 900))
        got = H.recent(ws, 1, today=TODAY)
        self.assertEqual(sum(r["Started At"][:10] == "2026-12-17" for r in got), 900)
        self.assertLessEqual(ws.served, H.CHUNK)

    def test_a_long_window_is_never_cut_short(self):
        got = H.recent(FakeLog(log(80, 900)), 30, today=TODAY)
        days = {r["Started At"][:10] for r in got}
        for n in range(31):
            day = (TODAY - dt.timedelta(days=n)).isoformat()
            self.assertIn(day, days)
            self.assertEqual(sum(r["Started At"][:10] == day for r in got), 900)

    def test_blank_rows_at_the_bottom_do_not_hide_the_log(self):
        got = H.recent(FakeLog(log(3, 5), blank=5000), 2, today=TODAY)
        self.assertEqual(len(got), 15)

    def test_an_empty_log(self):
        self.assertEqual(H.recent(FakeLog([]), 5, today=TODAY), [])
        self.assertIsNone(H.find_run_row(FakeLog([]), "x"))

    def test_the_row_number_is_the_sheet_row(self):
        rows = log(10, 900)
        ws = FakeLog(rows)
        self.assertEqual(H.find_run_row(ws, rows[-1][0]), 1 + len(rows))
        self.assertLessEqual(ws.served, H.CHUNK)
        self.assertEqual(H.find_run_row(ws, rows[0][0]), 2)     # an old run too
        self.assertIsNone(H.find_run_row(ws, "nope"))

    def test_an_open_hub_reads_few_rows_and_sees_a_run_finish(self):
        rows = log(15, 900)
        ws, feed = FakeLog(rows), H.Feed(days=14, fresh_rows=600)
        first = feed.read(ws)
        ws.served = 0
        rows[-1][7] = "failed"
        rows.append(["new", "2026-12-17T09:00:00", "c2", "C2", "u", "m", "", "started", "", ""])
        again = feed.read(ws)
        self.assertLessEqual(ws.served, 600)
        self.assertEqual(len(again), len(first) + 1)
        by = {r["RunID"]: r for r in again}
        self.assertEqual(by["2026-12-17-899"]["Status"], "failed")
        self.assertEqual(by["new"]["Status"], "started")


class NobodyReadsItWhole(unittest.TestCase):
    ROOT = pathlib.Path(__file__).resolve().parents[1]
    FILES = ["shared/hub_activity.py", "day_orchestrator/hub_publish.py",
             "day_orchestrator/load_check.py"]

    def test_the_log_modules(self):
        for f in self.FILES:
            text = (self.ROOT / f).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\.get_all_(values|records)\(|\bws\.find\(", f)

    def test_nothing_points_at_the_old_log(self):
        for f in self.FILES + ["machine_digest/run.py"]:
            self.assertNotIn(H.OLD_SHEET_ID, (self.ROOT / f).read_text(encoding="utf-8"), f)
        dash = (self.ROOT / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("HUB_ACTIVITY_SHEET_ID = hub_log.SHEET_ID", dash)
        self.assertNotIn("_hub_activity_ws().get_all", dash)


if __name__ == "__main__":
    unittest.main()
