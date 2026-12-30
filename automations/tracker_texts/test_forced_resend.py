"""A corrected tracker can be texted the same day (Carlos 2026-12-30: "Tracker
this morning sent out wasn't updated. Send out the updated one").

The 6:30 file took the tracker from Slack, and text_bundles' drop() skips a later
copy of that page as "already in today's PDF". A FORCED re-send goes around that
through the bundle's late path, by itself, marked "(updated)". --from-tab texts
the picture the laptop session left in this machine's 'Claude Preview' tab.
Nothing real is called: Slack, the sheet, the outbox and the send are faked."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.tracker_texts import config as cfg
from automations.tracker_texts import run as TT
from automations.text_bundles import store

D = dt.date(2026, 12, 30)
PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 64
OLD = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class ForcedResend(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.slack_png = self.tmp / "slack_copy.png"
        self.slack_png.write_bytes(OLD)
        self.dropped, self.late, self.reads = [], [], []

    def _send_to_group(self, group, text, imgs, dry_run=True):
        self.dropped.append((group, text, [Path(i).read_bytes() for i in imgs]))
        return {"ok": True, "dropped": {"skipped": "already in today's PDF (taken from Slack)"}}

    def _late_send(self, bundle, part, text, imgs, day):
        self.late.append((bundle, part, text, [Path(i).read_bytes() for i in imgs], day))
        return {"bundle": bundle, "part": part, "late": True, "queued": True}

    def _read(self, tab):
        def read(**kw):
            self.reads.append(kw)
            return tab
        return read

    def _run(self, *, force, sent=True, from_tab=None, tab=("NDS Tracker__hl.png", PNG)):
        from automations.nds_metrics import tracker_copy as TC
        from automations.shared import preview_tab as PT
        with mock.patch.object(cfg, "OUTPUT_DIR", self.tmp / "tt"), \
                mock.patch.object(cfg, "ROUTES", {"nds": ["BUNDLE:morning:tracker"]}), \
                mock.patch.object(TC, "fetch", lambda day, log=print: self.slack_png), \
                mock.patch.object(TT.tp, "send_to_group", self._send_to_group), \
                mock.patch.object(store, "is_sent", lambda bundle, day: sent), \
                mock.patch.object(store, "late_send", self._late_send), \
                mock.patch.object(PT, "read", self._read(tab)), \
                mock.patch("automations.day_orchestrator.mini_control._machine_profile",
                           lambda: "Lucy 2"):
            return TT.send_tracker("nds", day=D, dry_run=False, force=force,
                                   from_tab=from_tab)

    def test_forced_resend_after_the_file_went_is_texted_alone(self):
        res = self._run(force=True)
        self.assertTrue(res["ok"])
        self.assertEqual(self.dropped, [])
        self.assertEqual(self.late, [("morning", "tracker", "NDS Tracker — Dec 30 (updated)",
                                      [OLD], D)])

    def test_unforced_send_still_goes_through_drop(self):
        res = self._run(force=False)
        self.assertTrue(res["ok"])
        self.assertEqual(self.late, [])
        self.assertEqual(self.dropped, [("BUNDLE:morning:tracker", "NDS Tracker — Dec 30", [OLD])])

    def test_forced_before_the_file_went_joins_the_file(self):
        self._run(force=True, sent=False)
        self.assertEqual(self.late, [])
        self.assertEqual([d[0] for d in self.dropped], ["BUNDLE:morning:tracker"])

    def test_from_tab_texts_the_tab_picture_not_the_slack_copy(self):
        res = self._run(force=True, from_tab="Tracker_Fix")
        self.assertEqual(self.late[0][3], [PNG])
        self.assertTrue(res["image"].endswith("nds_updated.png"))
        self.assertIn("Tracker_Fix", res["source"])
        self.assertEqual(self.reads, [{"tab": "Tracker_Fix", "machine": "Lucy 2"}])

    def test_from_tab_refuses_something_that_is_not_a_picture(self):
        with self.assertRaises(ValueError):
            self._run(force=True, from_tab="Tracker_Fix", tab=("notes.txt", b"hello"))
        self.assertEqual(self.late, [])
        self.assertEqual(self.dropped, [])

    def test_from_tab_needs_force(self):
        with self.assertRaises(SystemExit):
            TT.main(["--tracker", "nds", "--send", "--from-tab"])

    def test_from_tab_default_and_named(self):
        seen = []
        def fake(tracker, **kw):
            seen.append(kw["from_tab"])
            return {"ok": True, "skipped": "test"}
        with mock.patch.object(TT, "send_tracker", fake), \
                mock.patch.object(TT, "_nds_thread_copy", lambda *a, **k: None):
            TT.main(["--tracker", "nds", "--force", "--from-tab"])
            TT.main(["--tracker", "nds", "--force", "--from-tab", "Tracker_Fix"])
            TT.main(["--tracker", "nds", "--force"])
        self.assertEqual(seen, ["Claude Preview", "Tracker_Fix", None])


class ThreadCopy(unittest.TestCase):
    def test_corrected_picture_is_posted_with_a_note_and_the_file_is_cleared(self):
        from automations.nds_metrics import tracker_copy as TC
        seen = []
        def copy(day, force=False, note="", **kw):
            seen.append((TC.USE_FILE, force, note))
            return "posted"
        pic = Path("/tmp/nds_updated.png")
        with mock.patch.object(TC, "copy_to_thread", copy):
            TT._nds_thread_copy("nds", D, False, picture=pic)
        self.assertEqual(seen, [(pic, True, "(updated)")])
        self.assertIsNone(TC.USE_FILE)

    def test_plain_run_still_copies_once(self):
        from automations.nds_metrics import tracker_copy as TC
        seen = []
        with mock.patch.object(TC, "copy_to_thread",
                               lambda day, **kw: seen.append(kw) or "already"):
            TT._nds_thread_copy("nds", D, False)
        self.assertEqual(seen, [{}])


if __name__ == "__main__":
    unittest.main()
