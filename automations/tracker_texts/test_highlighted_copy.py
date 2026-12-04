"""The texted NDS Tracker is the HIGHLIGHTED one (Carlos 2026-12-04: "in the
morning pdf on the tracker no one is highlighted"). send_tracker takes the copy
Lucy 3 posted in the Country Trackers thread and only falls back to its own
(un-highlighted) capture when that copy can't be had. Nothing real is called:
Slack, Tableau and the text send are all faked."""
import contextlib
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.tracker_texts import config as cfg
from automations.tracker_texts import run as TT

D = dt.date(2026, 12, 4)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class HighlightedCopy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.slack_png = self.tmp / "slack_copy.png"
        self.slack_png.write_bytes(PNG)
        self.sent = []
        self.captures = []
        self.sleeps = []

    def _fetch_ok(self, day, log=print):
        return self.slack_png

    def _fetch_fail(self, day, log=print):
        raise RuntimeError("no NDS Tracker in today's Country Trackers thread yet")

    @contextlib.contextmanager
    def _session(self, **kw):
        yield "page"

    def _capture(self, page, spec, out_dir, verbose=True):
        p = Path(out_dir) / "captured.png"
        p.write_bytes(b"raw")
        self.captures.append(p)
        return p

    def _run(self, fetch, tracker="nds"):
        from automations.nds_metrics import tracker_copy as TC
        from automations.tableau_screenshots import capture as cap
        from automations.shared import tableau_patchright as tpw
        send = lambda group, text, imgs, dry_run=True: (
            self.sent.append((group, [Path(i).read_bytes() for i in imgs]))
            or {"ok": True})
        with mock.patch.object(cfg, "OUTPUT_DIR", self.tmp / "tt"), \
                mock.patch.object(cfg, "ROUTES", {"nds": ["BUNDLE:morning:tracker"],
                                                  "b2b_box": ["Some Chat"]}), \
                mock.patch.object(TC, "fetch", fetch), \
                mock.patch.object(TT.tp, "send_to_group", send), \
                mock.patch.object(TT.time, "sleep", self.sleeps.append), \
                mock.patch.object(tpw, "tableau_session", self._session), \
                mock.patch.object(cap, "capture_page", self._capture), \
                mock.patch("automations.day_orchestrator.chrome_guard.close_stray_chrome",
                           lambda: None):
            return TT.send_tracker(tracker, day=D, dry_run=False)

    def test_texts_the_highlighted_copy_and_never_captures(self):
        res = self._run(self._fetch_ok)
        self.assertTrue(res["ok"])
        self.assertEqual(self.captures, [])
        self.assertEqual(self.sent, [("BUNDLE:morning:tracker", [PNG])])
        self.assertIn("highlighted", res["source"])
        self.assertTrue(res["image"].endswith("nds_highlighted.png"))

    def test_waits_for_a_late_copy(self):
        calls = []
        def flaky(day, log=print):
            calls.append(day)
            if len(calls) < 3:
                raise RuntimeError("not yet")
            return self.slack_png
        res = self._run(flaky)
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.sleeps, [TT.SLACK_COPY_WAIT_S] * 2)
        self.assertEqual(self.captures, [])
        self.assertEqual(self.sent[0][1], [PNG])
        self.assertIn("highlighted", res["source"])

    def test_falls_back_to_a_capture_so_the_pdf_still_gets_a_tracker(self):
        res = self._run(self._fetch_fail)
        self.assertEqual(len(self.captures), 1)
        self.assertEqual(self.sleeps, [TT.SLACK_COPY_WAIT_S] * (TT.SLACK_COPY_TRIES - 1))
        self.assertEqual(self.sent, [("BUNDLE:morning:tracker", [b"raw"])])
        self.assertIn("NOT highlighted", res["source"])
        self.assertTrue(res["ok"])

    def test_other_trackers_keep_their_own_capture(self):
        fetched = []
        res = self._run(lambda day, log=print: fetched.append(day) or self.slack_png,
                        tracker="b2b_box")
        self.assertEqual(fetched, [])
        self.assertEqual(len(self.captures), 1)
        self.assertEqual(self.sent, [("Some Chat", [b"raw"])])

    def test_the_sent_marker_still_stops_a_second_text(self):
        self._run(self._fetch_ok)
        self.sent.clear()
        res = self._run(self._fetch_ok)
        self.assertIn("already texted", res.get("skipped", ""))
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
