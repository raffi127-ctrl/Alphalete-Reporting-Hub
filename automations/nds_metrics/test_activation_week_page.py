"""The morning file's 'NDS Activation by Week Ending' page (Carlos 2026-12-22:
"Let's add this screenshot to the morning file right under one of the
activation reports"): shot after the order-log rewrite, dropped into today's
PDF before it goes -- never after (a late part is texted alone to both chats)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from automations.nds_metrics import run as N
from automations.text_bundles import config as C
from automations.text_bundles import run as R
from automations.text_bundles import store as ST


class ActivationWeekPage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p1 = mock.patch.object(C, "ROOT", self.tmp / "bundles")
        p2 = mock.patch.object(N, "OUT_DIR", self.tmp / "out")
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        self.now = dt.datetime(2026, 12, 22, 6, 17)
        self.day = self.now.date()
        self.logs = []

    def _shot(self, out, log=print, **_kw):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (300, 120), (200, 0, 0)).save(out)
        return Path(out)

    def test_dropped_into_the_morning_file_before_it_goes(self):
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png", side_effect=self._shot):
            self.assertEqual(N.activation_week_page(self.day, log=self.logs.append, now=self.now), "dropped")
        got = ST.parts("morning", self.day)
        self.assertIn("activation_by_we", got)
        self.assertEqual(got["activation_by_we"]["text"], "NDS Activation by Week Ending — December 22")

    def test_after_the_file_went_nothing_is_shot_or_texted(self):
        ST.mark_sent("morning", self.day, "test")
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png") as shot, \
             mock.patch.object(ST, "late_send") as late:
            self.assertEqual(N.activation_week_page(self.day, log=self.logs.append, now=self.now), "already sent")
        shot.assert_not_called()
        late.assert_not_called()

    def test_the_file_going_while_the_picture_is_taken_texts_nobody(self):
        def shot_then_sent(out, log=print, **_kw):
            p = self._shot(out)
            ST.mark_sent("morning", self.day, "went meanwhile")
            return p
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png", side_effect=shot_then_sent), \
             mock.patch.object(ST, "late_send") as late:
            self.assertEqual(N.activation_week_page(self.day, log=self.logs.append, now=self.now), "already sent")
        late.assert_not_called()

    def test_a_failed_shot_marks_it_none_so_the_file_does_not_wait(self):
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png", side_effect=RuntimeError("no numbers")):
            self.assertEqual(N.activation_week_page(self.day, log=self.logs.append, now=self.now), "failed")
        self.assertTrue(ST.is_none("morning", "activation_by_we", self.day))
        self.assertNotIn("NDS Activation by Week Ending", R.missing("morning", {}, self.day))

    def test_a_past_day_never_goes_in_todays_file(self):
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png") as shot:
            self.assertEqual(N.activation_week_page(self.day - dt.timedelta(days=1), log=self.logs.append,
                                                    now=self.now), "not today")
        shot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
