"""A board WRITE has to go the way this machine can reach the board.

Owner submit walked OwnerVille on Raf's box, decided who was ready, and then
died on the write with

    ModuleNotFoundError: No module named 'automations.recruiting_report.fill'

`fillers.workbook_for` opens the board with gspread, which does not ship to an
office machine and would have no credentials there if it did. `apply_anywhere`
is the call that branches -- gspread on a Lucy, the relay on a box -- and three
write paths were still reaching past it (2026-12-01):

    presses._press          both of its ticks (owner submit and the ownerville walk)
    fillers.alert           apex_new_starts.eco_run calls it on the box
    fillers.tick            same caller, same box

Two guards: the shipped modules may not call `workbook_for` outside a branch
that has already sent an office machine the other way, and the write paths run
for real with `automations.recruiting_report` made unimportable, which is what
the box actually is.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sys
import unittest
from unittest import mock

from automations.icd_alerts import package as PKG
from automations.icd_onboarding import fillers as F

WEEK = dt.date(2026, 11, 29)

# A function that calls `workbook_for` and never mentions `on_office_machine`
# is a write aimed at gspread on whatever machine it runs on. These are the
# ones that may: they are not on a path an office box takes.
ALLOWED = {
    # The Sterling chase. Hub-only by registration (package.HUB_ONLY_IMPORTS)
    # and never started from `eco_steps`.
    ("automations/icd_onboarding/bg_status.py", "run"),
}


class _NoRecruitingReport:
    """What an office box is: `automations.recruiting_report` is not there."""

    def find_module(self, name, path=None):      # pragma: no cover - py2 shim
        return None

    def find_spec(self, name, path=None, target=None):
        if name == "automations.recruiting_report" or name.startswith(
                "automations.recruiting_report."):
            raise ModuleNotFoundError("No module named %r" % name, name=name)
        return None


class _Blocked:
    def __enter__(self):
        self.finder = _NoRecruitingReport()
        sys.meta_path.insert(0, self.finder)
        self.saved = {k: v for k, v in sys.modules.items()
                      if k.startswith("automations.recruiting_report")}
        for k in self.saved:
            del sys.modules[k]
        return self

    def __exit__(self, *a):
        sys.meta_path.remove(self.finder)
        sys.modules.update(self.saved)
        return False


class NoShippedModuleOpensTheBoardWithGspread(unittest.TestCase):

    def test_every_workbook_for_call_is_behind_the_office_branch(self):
        bad = []
        for rel in PKG.AGENT_FILES:
            if not rel.endswith(".py"):
                continue
            path = pathlib.Path(rel)
            if not path.exists():
                continue
            txt = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(txt)
            except SyntaxError:
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                         and (getattr(n.func, "id", None) == "workbook_for"
                              or getattr(n.func, "attr", None) == "workbook_for")]
                if not calls or fn.name == "workbook_for":
                    continue
                src = ast.get_source_segment(txt, fn) or ""
                if "on_office_machine" in src:
                    continue
                if (rel, fn.name) in ALLOWED:
                    continue
                bad.append("%s:%s" % (rel, fn.name))
        self.assertEqual(
            [], sorted(bad),
            "these ship to an office box and open the board with gspread; "
            "write through fillers.apply_anywhere (or add them to ALLOWED "
            "with a reason they can never run on a box): %s" % sorted(bad))


class _OnABox(unittest.TestCase):
    """Patched the way an office machine answers."""

    def setUp(self):
        from automations.icd_onboarding import relay_board as RB
        from automations.icd_onboarding import board as B
        self.rows = [{"Name": "Test", "Last Name": "Person",
                      B.WEEK: B.week_label(WEEK)}]
        for name, val in (("on_office_machine", True),):
            p = mock.patch.object(F, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)
        self.wrote = []
        for name in ("advance", "tick", "write_values"):
            p = mock.patch.object(
                RB, name,
                side_effect=lambda *a, **k: (self.wrote.append(a)
                                             or {"changed": 1}))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(RB, "week", return_value=self.rows)
        p.start()
        self.addCleanup(p.stop)


class TheWritePathsRunWithNoGspreadOnTheMachine(_OnABox):

    def test_apply_anywhere(self):
        with _Blocked():
            F.apply_anywhere("raf", WEEK, "ownerville",
                             {"Test Person": {"Owner Submit": True}},
                             dry_run=False, log=lambda *a: None)
        self.assertTrue(self.wrote, "nothing reached the relay")

    def test_alert(self):
        with _Blocked():
            F.alert("raf", WEEK, "apex", {"Test Person": "check the spelling"},
                    dry_run=False, log=lambda *a: None)
        self.assertTrue(self.wrote, "nothing reached the relay")

    def test_tick(self):
        with _Blocked():
            F.tick("raf", WEEK, "contacts", ["Test Person"],
                   dry_run=False, log=lambda *a: None)
        self.assertTrue(self.wrote, "nothing reached the relay")

    def test_the_ownerville_walk_ticks_through_the_relay(self):
        """`presses._press` on the cooldown path: every name held back, so it
        writes nothing and still has to reach the board the box's way."""
        from automations.icd_onboarding import presses as PR
        with _Blocked():
            with mock.patch.object(PR, "_ov_program", return_value="prog"), \
                 mock.patch.object(PR, "candidates", return_value=["Test Person"]):
                from automations.icd_onboarding import ov_misses as OVM
                with mock.patch.object(OVM, "fresh", return_value=[]):
                    PR._press("raf", WEEK, column="Owner Submit",
                              what="owner submit", live_gate=False,
                              press=lambda *a, **k: ("refused", "not asked"),
                              budget_s=0, dry_run=False,
                              log=lambda *a: None)
        # No assertion on `self.wrote`: with every name on the cooldown there
        # is nothing to tick, and the point here is that the call REACHES the
        # board's relay path instead of raising on a gspread import.

    def test_the_block_is_real(self):
        """Otherwise the three above would pass on a Mac that has gspread."""
        with _Blocked():
            with self.assertRaises(ModuleNotFoundError):
                __import__("automations.recruiting_report.fill")


class TheClearGoesTheSameWay(_OnABox):
    """Megan, 2026-12-08: "OV is truth - we should match it". The one removing
    write has to take the same branch every tick takes, or it works on the
    Lucys and silently does nothing on the office boxes it was built for."""

    def setUp(self):
        super().setUp()
        from automations.icd_onboarding import relay_board as RB
        self.cleared = []
        p = mock.patch.object(
            RB, "clear",
            side_effect=lambda office, week, column, names, **k: (
                self.cleared.append((column, list(names))) or {"cleared": 1}))
        p.start()
        self.addCleanup(p.stop)

    def _row_with(self, column, said):
        self.rows[0][column] = said

    def test_a_measured_no_reaches_the_relay(self):
        self._row_with("Digi Docs", "11/30/2026")
        with _Blocked():
            F.apply_anywhere("raf", WEEK, "ownerville",
                             {"Test Person": {"Digi Docs": False}},
                             dry_run=False, log=lambda *a: None)
        self.assertEqual(self.cleared, [("Digi Docs", ["Test Person"])])

    def test_a_dry_run_clears_nothing(self):
        self._row_with("Digi Docs", "11/30/2026")
        with _Blocked():
            F.apply_anywhere("raf", WEEK, "ownerville",
                             {"Test Person": {"Digi Docs": False}},
                             dry_run=True, log=lambda *a: None)
        self.assertEqual(self.cleared, [])

    def test_an_unread_step_clears_nothing(self):
        self._row_with("Digi Docs", "11/30/2026")
        with _Blocked():
            F.apply_anywhere("raf", WEEK, "ownerville",
                             {"Test Person": {"Digi Docs": None}},
                             dry_run=False, log=lambda *a: None)
        self.assertEqual(self.cleared, [])

    def test_another_source_clears_nothing(self):
        self._row_with("Blue Ink", "11/30/2026")
        with _Blocked():
            F.apply_anywhere("raf", WEEK, "blueink",
                             {"Test Person": {"Blue Ink": False}},
                             dry_run=False, log=lambda *a: None)
        self.assertEqual(self.cleared, [])

    def test_a_refused_clear_does_not_throw_away_the_ticks(self):
        """`board_clear` is new and an ECO box picks up a new script on its own
        clock. An office still on the older one must not lose a whole pass."""
        from automations.icd_onboarding import relay_board as RB
        self._row_with("Digi Docs", "11/30/2026")
        with mock.patch.object(RB, "clear",
                               side_effect=RB.RelayBoardError("bad day")):
            with _Blocked():
                n = F.apply_anywhere(
                    "raf", WEEK, "ownerville",
                    {"Test Person": {"Digi Docs": False,
                                     "Owner Submit": True}},
                    dry_run=False, log=lambda *a: None)
        self.assertTrue(self.wrote, "the tick should still have been written")
        self.assertEqual(n, 1)

    def test_the_ticks_are_written_before_the_clears(self):
        """A clear that fails leaves the cell as it was; a tick that never ran
        because a clear blew up is work lost."""
        order = []
        from automations.icd_onboarding import relay_board as RB
        self._row_with("Digi Docs", "11/30/2026")
        with mock.patch.object(RB, "tick",
                               side_effect=lambda *a, **k: (
                                   order.append("tick") or {"changed": 1})), \
             mock.patch.object(RB, "clear",
                               side_effect=lambda *a, **k: (
                                   order.append("clear") or {"cleared": 1})):
            with _Blocked():
                F.apply_anywhere("raf", WEEK, "ownerville",
                                 {"Test Person": {"Digi Docs": False,
                                                  "Owner Submit": True}},
                                 dry_run=False, log=lambda *a: None)
        self.assertEqual(order, ["tick", "clear"])


if __name__ == "__main__":
    unittest.main()
