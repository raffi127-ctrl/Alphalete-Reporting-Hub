"""The 1pm redo of the morning file (Carlos 2026-12-30: "by 1pm tableau should
always have updated again. can you redo the morning file everyday at 1pm and
resend it on the a players text chain"). The pages rebuilt at 1pm go in the
"redo" bundle; every other page comes from the morning's folder; it goes to
A Players only, "(1pm update)" after the date. No Messages, no Sheets."""
import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from automations.b2b_dispositions import config as B
from automations.text_bundles import config as C
from automations.text_bundles import run as R
from automations.text_bundles import store as ST


def _png(path: Path, color=(200, 0, 0)) -> Path:
    Image.new("RGB", (300, 120), color).save(path)
    return path


class Redo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(C, "ROOT", self.tmp / "bundles")
        p.start()
        self.addCleanup(p.stop)
        self.day = dt.date(2026, 12, 30)
        self.morning = dt.datetime(2026, 12, 30, 6, 30)
        self.one = dt.datetime(2026, 12, 30, 13, 10)

    def _fill(self, bundle, pids, now, word):
        for pid in pids:
            ST.drop(C.token(bundle, pid), "%s %s" % (pid, word),
                    [_png(self.tmp / ("%s_%s.png" % (bundle, pid)))], now=now)

    def _morning_file(self):
        self._fill("morning", [p for p, _l, _d in C.BUNDLES["morning"]["parts"]
                               if p not in ("day_board", "week_board", "pct_on_board",
                                            "teams_board", "activation_combined")],
                   self.morning, "6:30")
        ST.mark_sent("morning", self.day, "22 pages")

    def test_config(self):
        r, m = C.BUNDLES["redo"], C.BUNDLES["morning"]
        self.assertEqual([p[0] for p in r["parts"]], [p[0] for p in m["parts"]])   # same page order
        self.assertEqual(r["groups"], [B.TEXT_GROUP_ALL])
        self.assertEqual((r["base"], r["late"], r["note"]), ("morning", False, "1pm update"))
        waited = {p for p, _l, days in r["parts"] if days}
        self.assertEqual(waited, set(C.REDO_REBUILT))
        self.assertNotIn("schedule", waited)
        self.assertEqual(B.TEXT_ROUTES[(C.TEXT_CAMPAIGN, "bundle_redo")], [B.TEXT_GROUP_ALL])
        self.assertIn(("redo", "owner_leaders"), C.PAGE_PER_IMAGE)

    def test_ticks_from_1_30_to_2(self):
        at = lambda h, m: dt.datetime(2026, 12, 30, h, m)
        self.assertEqual(R.due(at(13, 30)), [("redo", False)])
        self.assertEqual(R.due(at(13, 45)), [("redo", False)])
        self.assertEqual(R.due(at(14, 1)), [("redo", True)])
        self.assertEqual(R.due(at(13, 0)), [])
        self.assertEqual(R.due(dt.datetime(2027, 1, 2, 13, 30)), [("redo", False)])   # Saturday too

    def test_rebuilt_pages_win_and_the_rest_come_from_the_morning(self):
        self._morning_file()
        self._fill("redo", ["tracker", "customer_churn"], self.one, "1pm")
        pages, got = R._assemble("redo", self.day)
        heads = {pid: h for pid, h, _b, _i in pages}
        self.assertEqual(heads["tracker"], "tracker 1pm")
        self.assertEqual(heads["customer_churn"], "customer_churn 1pm")
        self.assertEqual(heads["schedule"], "schedule 6:30")
        self.assertEqual(got["schedule"].get("from_base"), "morning")
        self.assertIsNone(got["tracker"].get("from_base"))
        self.assertEqual([p[0] for p in pages],
                         [p for p, _l, _d in C.BUNDLES["redo"]["parts"] if p in heads])

    def test_early_ticks_wait_for_the_rebuilt_pages_not_the_morning_copies(self):
        self._morning_file()
        self._fill("redo", ["tracker"], self.one, "1pm")
        _pp, got = R._assemble("redo", self.day)
        gap = R.missing("redo", got, self.day)
        self.assertIn("NDS Customer Churn", gap)
        self.assertNotIn("NDS Tracker", gap)
        self.assertNotIn("Today's 1st/2nd-round schedule", gap)
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch.object(R, "board_pages", return_value={}):
            R.send_bundle("redo", self.day, final=False, send=True)
        drop.assert_not_called()
        self.assertFalse(ST.is_sent("redo", self.day))

    def test_final_tick_sends_one_pdf_to_a_players_with_the_note(self):
        self._morning_file()
        self._fill("redo", ["tracker"], self.one, "1pm")
        out = io.StringIO()
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"), \
             mock.patch.object(R, "board_pages", return_value={}), contextlib.redirect_stdout(out):
            R.send_bundle("redo", self.day, final=True, send=True)
        drop.assert_called_once()
        man = json.loads(Path(drop.call_args[0][0]).read_text())
        self.assertEqual(man["kind"], "bundle_redo")
        self.assertEqual(man["title"], "Morning Reports — December 30 (1pm update)")
        (pdf,) = man["by_campaign"][C.TEXT_CAMPAIGN]
        self.assertEqual(Path(pdf).name, "Morning Reports 12-30 1pm update.pdf")
        self.assertIn("from the morning file", out.getvalue())
        self.assertTrue(ST.is_sent("redo", self.day))
        self.assertTrue(ST.is_sent("morning", self.day))       # the morning's own marker untouched

    def test_complete_rebuild_goes_at_the_first_tick(self):
        self._morning_file()
        self._fill("redo", C.REDO_REBUILT, self.one, "1pm")
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"), \
             mock.patch.object(R, "board_pages", return_value={}):
            R.send_bundle("redo", self.day, final=False, send=True)
        drop.assert_called_once()

    def test_a_page_after_it_went_is_not_texted_alone(self):
        ST.mark_sent("redo", self.day)
        with mock.patch.object(ST, "late_send") as late:
            res = ST.drop("BUNDLE:redo:owner_weeks", "late", [_png(self.tmp / "w.png")], now=self.one)
        late.assert_not_called()
        self.assertIn("not texted", res["skipped"])
        self.assertEqual(ST.parts("redo", self.day), {})

    def test_the_morning_still_texts_its_late_pages(self):
        ST.mark_sent("morning", self.day)
        with mock.patch.object(ST, "late_send", return_value={"late": True}) as late:
            ST.drop("BUNDLE:morning:owner_weeks", "late", [_png(self.tmp / "w.png")], now=self.morning)
        late.assert_called_once()


if __name__ == "__main__":
    unittest.main()
