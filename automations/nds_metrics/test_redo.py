"""The 1pm redo on Lucy 2 (Carlos 2026-12-30: "by 1pm tableau should always have
updated again. can you redo the morning file everyday at 1pm and resend it on
the a players text chain"): `nds_metrics --redo redo` builds the morning file's
Tableau pages again and drops them into the "redo" bundle. It never posts in
Slack and never texts. Tableau, the sheets and the pictures are faked."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from automations.nds_metrics import run as N
from automations.text_bundles import config as C
from automations.text_bundles import store as ST


def _png(path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (300, 120), (0, 120, 0)).save(path)
    return path


class Headed(list):
    """A team board's pictures carry a heading each (team_activation.Pages)."""
    headings = ["Direct Hit", "Akatsuki"]


class Redo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(C, "ROOT", self.tmp / "bundles"),
                  mock.patch.object(N, "OUT_DIR", self.tmp / "out")):
            p.start()
            self.addCleanup(p.stop)
        self.day = dt.date.today()
        self.logs = []

    def test_the_pages_it_rebuilds_are_the_morning_files_nds_pages(self):
        got = N.morning_file_sections()
        self.assertEqual(got, {"activation_by_team": "activation_by_team",
                               "customer_churn": "customer_churn",
                               "revenue_board": "revenue_board",
                               "team_activation_week": "team_activation_week",
                               "team_leaderboard": "team_leaderboard",
                               "team_rep_activation": "team_rep_activation"})
        self.assertTrue(set(got.values()) <= set(C.REDO_REBUILT))

    def _builders(self, fail=()):
        def make(sid):
            def fn(cols, crew, today):
                if sid in fail:
                    raise RuntimeError("tableau said no")
                if sid == "team_rep_activation":
                    return Headed([_png(self.tmp / "a.png"), _png(self.tmp / "b.png")])
                return _png(self.tmp / ("%s.png" % sid))
            return fn
        return [(sid, e, t, make(sid)) for sid, e, t, _fn in N.SECTIONS]

    def _run(self, fail=(), tracker="dropped", week="dropped"):
        with mock.patch.object(N, "SECTIONS", self._builders(fail)), \
             mock.patch.object(N, "_redo_export", return_value=self.tmp / "x.csv"), \
             mock.patch.object(N, "load_crew", return_value=([], [])), \
             mock.patch("automations.nds_metrics.order_log_tab.refresh") as tab, \
             mock.patch.object(N, "activation_week_page", return_value=week) as page, \
             mock.patch.object(N, "redo_tracker", return_value=tracker), \
             mock.patch.object(N, "post_thread") as post, \
             mock.patch.object(N, "_text_section") as text:
            rc = N.redo_morning_file(self.day, "redo", log=self.logs.append)
        post.assert_not_called()
        text.assert_not_called()
        tab.assert_called_once()
        page.assert_called_once_with(self.day, log=self.logs.append, bundle="redo")
        return rc

    def test_pages_go_into_the_redo_bundle_with_the_mornings_titles(self):
        self.assertEqual(self._run(), 0)
        got = ST.parts("redo", self.day)
        self.assertEqual(sorted(got), sorted(N.morning_file_sections().values()))
        when = "%s %d" % (self.day.strftime("%B"), self.day.day)
        self.assertEqual(got["customer_churn"]["text"], "NDS Customer Churn — %s" % when)
        self.assertEqual(got["team_rep_activation"]["text"],
                         "Direct Hit — %s\nAkatsuki — %s" % (when, when))
        self.assertEqual(len(got["team_rep_activation"]["images"]), 2)
        self.assertEqual(ST.parts("morning", self.day), {})       # the morning's folder untouched

    def test_a_failed_page_is_left_to_the_morning_copy_and_the_run_says_so(self):
        self.assertEqual(self._run(fail=("revenue_board",), tracker="failed"), 1)
        got = ST.parts("redo", self.day)
        self.assertNotIn("revenue_board", got)
        self.assertIn("customer_churn", got)
        self.assertTrue(any("stands in for: revenue_board, tracker" in m for m in self.logs))

    def test_after_the_1pm_file_went_it_does_nothing(self):
        ST.mark_sent("redo", self.day)
        with mock.patch.object(N, "_redo_export") as pull:
            self.assertEqual(N.redo_morning_file(self.day, "redo", log=self.logs.append), 0)
        pull.assert_not_called()

    def test_refuses_a_bundle_that_is_not_a_redo(self):
        self.assertEqual(N.redo_morning_file(self.day, "morning", log=self.logs.append), 2)

    def test_the_flag_wins_over_the_post_rerun_carries(self):
        with mock.patch.object(N, "redo_morning_file", return_value=0) as redo, \
             mock.patch.object(N, "post_thread") as post, \
             mock.patch.object(N, "pull") as pull:
            self.assertEqual(N.main(["--post", "--redo", "redo"]), 0)
        redo.assert_called_once()
        post.assert_not_called()
        pull.assert_not_called()

    def test_activation_page_goes_in_the_named_bundle(self):
        now = dt.datetime.combine(self.day, dt.time(13, 5))
        with mock.patch("automations.nds_metrics.activation_week_tab.render_png",
                        side_effect=lambda out, log=print, **kw: _png(out)):
            self.assertEqual(N.activation_week_page(self.day, log=self.logs.append, now=now,
                                                    bundle="redo"), "dropped")
        self.assertIn("activation_by_we", ST.parts("redo", self.day))
        self.assertEqual(ST.parts("morning", self.day), {})

    def test_the_tracker_is_shot_painted_and_dropped(self):
        shot = _png(self.tmp / "raw.png")
        painted = _png(self.tmp / "painted.png")

        class Session:
            def __enter__(self):
                return "page"

            def __exit__(self, *a):
                return False

        hl = mock.Mock()
        hl.png_for.return_value = painted
        with mock.patch("automations.shared.tableau_patchright.tableau_session", return_value=Session()), \
             mock.patch("automations.tableau_screenshots.capture.capture_page", return_value=shot), \
             mock.patch("automations.tableau_screenshots.highlight.Highlighter", return_value=hl):
            self.assertEqual(N.redo_tracker(self.day, "redo", log=self.logs.append), "dropped")
        hl.png_for.assert_called_once()
        self.assertEqual(hl.png_for.call_args[0][0], "C07J46MQNUX")
        rec = ST.parts("redo", self.day)["tracker"]
        self.assertTrue(rec["text"].startswith("NDS Tracker — "))
        self.assertEqual(Path(rec["images"][0]).read_bytes(), painted.read_bytes())

    def test_a_failed_tracker_shot_leaves_the_mornings(self):
        class Broken:
            def __enter__(self):
                raise RuntimeError("profile in use")

            def __exit__(self, *a):
                return False

        with mock.patch("automations.shared.tableau_patchright.tableau_session", return_value=Broken()):
            self.assertEqual(N.redo_tracker(self.day, "redo", log=self.logs.append), "failed")
        self.assertEqual(ST.parts("redo", self.day), {})


if __name__ == "__main__":
    unittest.main()
