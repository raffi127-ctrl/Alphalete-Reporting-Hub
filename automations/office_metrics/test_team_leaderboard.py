"""Team Leaderboard in an NDS owner's own metrics thread (Khalil 2026-12-17:
"Would you be able to build this for me? Where I can get it in my metrics?").
Made-up owners and reps; no Tableau, no Chrome, no Slack.

  python -m unittest automations.office_metrics.test_team_leaderboard
"""
import datetime as dt
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from automations.office_metrics import nds_orderlog as NO

WED = dt.date(2026, 12, 16)
MON = dt.date(2026, 12, 14)
HDR = ["Owner & Office", "Rep", "sp.Order Date (copy)", "Ported From", "spe.TN Type", "Package",
       "sp.SPM Number", "DTR Status", "Product Type (Broken Out)", "Device Description",
       "Wireless Installment Plan", "IF/OOF", "Auto Bill Pay"]


def _line(owner, rep, od, spm, tn="port", device="iPhone 18 - 256GB - Black"):
    return [owner, rep, od, "T-MOBILE" if tn == "port" else "", tn, "AT&T Extra 2.0", spm, "Shipped",
            "Wireless", device, "Next36", "OOF", "N"]


EXPORT = [HDR,
          _line("ALPHA OWNER [alpha inc]", "Ann One", "12/14/2026", "S1"),
          _line("ALPHA OWNER [alpha inc]", "Ann One", "12/14/2026", "S1"),
          _line("ALPHA OWNER [alpha inc]", "Bo Two", "12/15/2026", "S2", device="BYOD"),
          _line("ALPHA OWNER [alpha inc]", "Bo Two", "12/8/2026", "S0"),    # last week
          _line("BETA OWNER [beta llc]", "Cy Three", "12/15/2026", "S3")]


class Board(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(NO, "pull", return_value=self.tmp / "x.csv"),
                  mock.patch.object(NO, "_read_csv", return_value=EXPORT),
                  mock.patch.object(NO, "load", return_value=(HDR, [])),
                  mock.patch("automations.office_metrics.owner_match.accepted_spellings",
                             lambda owner: {owner.lower()}),       # no alias-sheet read
                  mock.patch("automations.nds_metrics.double_tier.days", lambda seed, log=print: set()),
                  mock.patch("automations.nds_metrics.leaderboard.render",
                             side_effect=lambda reps, *a, **k: a[3])):
            p.start()
            self.addCleanup(p.stop)
        from automations.nds_metrics import leaderboard as LB
        self.render = LB.render

    def _run(self, owner, day=WED):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = NO.run(owner, "team_leaderboard", target=day, dry_run=True, out_dir=self.tmp)
        return rc, out.getvalue()

    def test_his_reps_only_this_week_with_his_name_on_top(self):
        rc, _log = self._run("Alpha Owner")
        self.assertEqual(rc, 0)
        (reps, monday, through, final, dest), kw = self.render.call_args
        self.assertEqual(sorted(r["rep"] for r in reps), ["Ann One", "Bo Two"])   # never Beta's
        self.assertEqual(monday, MON)
        self.assertFalse(final)
        self.assertEqual(kw["kicker"], "ALPHA OWNER · SALES PERFORMANCE TIERS")
        self.assertEqual(kw["thresholds"], [4, 5, 7, 9])
        bo = next(r for r in reps if r["rep"] == "Bo Two")
        self.assertEqual(bo["lines"], 1)                     # last week's line left out
        self.assertEqual(dest.parent, self.tmp)              # not nds_metrics' own page file

    def test_monday_is_last_weeks_final(self):
        self._run("Alpha Owner", day=dt.date(2026, 12, 21))
        (_reps, monday, through, final, _dest), _kw = self.render.call_args
        self.assertEqual((monday, through, final), (MON, dt.date(2026, 12, 20), True))

    def test_not_on_the_export_fails_instead_of_posting_blank(self):
        with self.assertRaises(RuntimeError):
            self._run("Nobody Here")
        self.render.assert_not_called()

    def test_no_sale_this_week_says_so_in_words(self):
        rc, log = self._run("Alpha Owner", day=dt.date(2026, 12, 29))   # week of 12/28: nothing sold
        self.assertEqual(rc, 0)
        self.render.assert_not_called()
        self.assertIn("No sales yet this week", log)


class Wiring(unittest.TestCase):
    def test_every_nds_office_gets_it_and_no_other_office_does(self):
        from automations.office_metrics import offices as OFF
        from automations.office_metrics import runner as R
        for key, o in OFF.OFFICES.items():
            slugs = [m["slug"] for m in R.default_metrics(o)]
            if getattr(o, "nds", False) and "rep_activations" in slugs:
                self.assertIn("team_leaderboard", slugs, key)
            elif not getattr(o, "nds", False):
                self.assertNotIn("team_leaderboard", slugs, key)

    def test_a_tableau_spelling_from_the_alias_sheet_is_found(self):
        tmp = Path(tempfile.mkdtemp())
        export = EXPORT + [_line("ZAID ARABYAT [aces acquisitions, inc.]", "Zed Rep", "12/15/2026", "Z1")]
        out = io.StringIO()
        with mock.patch.object(NO, "pull", return_value=tmp / "x.csv"), \
                mock.patch.object(NO, "_read_csv", return_value=export), \
                mock.patch.object(NO, "load", return_value=(HDR, [])), \
                mock.patch("automations.office_metrics.owner_match.accepted_spellings",
                           return_value={"zaid arabiyat", "zaid arabyat"}), \
                mock.patch("automations.nds_metrics.double_tier.days", lambda seed, log=print: set()), \
                mock.patch("automations.nds_metrics.leaderboard.render",
                           side_effect=lambda reps, *a, **k: a[3]) as render, \
                redirect_stdout(out):
            rc = NO.run("Zaid Arabiyat", "team_leaderboard", target=WED, dry_run=True, out_dir=tmp)
        self.assertEqual(rc, 0)
        (reps, *_rest), kw = render.call_args
        self.assertEqual([r["rep"] for r in reps], ["Zed Rep"])
        self.assertEqual(kw["kicker"], "ZAID ARABIYAT · SALES PERFORMANCE TIERS")

    def test_runner_posts_it_in_khalils_thread(self):
        from automations.office_metrics import offices as OFF
        from automations.office_metrics import runner as R
        o = OFF.get("khalil")
        slugs = [m["slug"] for m in R.default_metrics(o)]
        self.assertIn("team_leaderboard", slugs)
        self.assertLess(slugs.index("team_leaderboard"), slugs.index("rep_activations"))
        m = next(m for m in R.metrics_for(o) if m["slug"] == "team_leaderboard")
        self.assertEqual(m["module"], "automations.office_metrics.nds_orderlog")
        self.assertEqual(m["owner_args"], ["--owner", o.owner, "--board", "team_leaderboard"])


if __name__ == "__main__":
    unittest.main()
