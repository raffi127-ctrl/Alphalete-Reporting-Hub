"""Exit-code semantics for the Captainship Cancel Rate runner (2026-08-15).

The 2026-08-15 orchestrator paged "Captainship - Cancel Rate (ATT Fiber)"
FAILED (exit 1) even though the run did its whole job — it filled EVERY captain
tab — and then merely NOTED a data-quality finding: Melik El Jaiez had recent
history on Tony's 0-30 section but no value today ("STOPPED filling"), plus one
blank on Sahil's 30-60. The day-orchestrator reads ANY non-zero exit as a hard
FAILED page and fires the immediate failure email, so a fill-but-flag FINDING
wrongly paged.

Same class already fixed on owners_metrics_churn (e568bf9) and
vantura_board_audit (8fa4e2e). NOT the same as the missing-'Rep Name'-column
crash (9cced82) — that one IS a genuine failure and still exits non-zero.

These tests pin the contract:

  (a) every tab filled + an ICD stopped filling -> exit 0, recorded in the
      run-manifest as ok=False (soft INCOMPLETE) with the finding as its note
  (b) a REAL exception (Tableau pull / sheet write raising) -> exit non-zero
  (c) fully clean run (nothing dark, nothing failed) -> exit 0 + mark_clean

Run:  python -m automations.captainship_cancel_rate.test_run   (or via pytest)

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime) — the
mini runs Python 3.9.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import sys
import types
import unittest
from unittest import mock

# run.py -> tableau_patchright imports `patchright.sync_api` at module load, a
# heavy scrape dependency that isn't installed in a test/CI env. Register a
# lightweight stub so these tests stay hermetic (no browser, no network, no
# Google auth) and run identically on the laptop and the mini. The symbols only
# need to EXIST at import time — every test patches the fetch/session layer, so
# none of them is ever called.
if "patchright.sync_api" not in sys.modules:
    _pw = types.ModuleType("patchright")
    _pw_api = types.ModuleType("patchright.sync_api")
    _pw_api.sync_playwright = lambda *a, **k: None
    _pw_api.Page = object

    class _PWTimeout(Exception):
        pass

    _pw_api.TimeoutError = _PWTimeout
    _pw.sync_api = _pw_api
    sys.modules.setdefault("patchright", _pw)
    sys.modules.setdefault("patchright.sync_api", _pw_api)

from automations.captainship_cancel_rate import captains as C  # noqa: E402
from automations.captainship_cancel_rate import fill          # noqa: E402
from automations.captainship_cancel_rate import run as ccr     # noqa: E402

# One fake captain so main() drives exactly one tab and never touches Tableau
# or gspread.
_FAKE_CAP = C.Captain("tony", "Cancel Rate - Tony (ATT Fiber)", 797904270,
                      "Tony's Team")

# What a healthy _fill_one returns for that tab.
_CLEAN_RESULT = {
    "summary": {"0-30": {"avg": "7.7%", "filled": 6, "blank": [],
                         "unmatched": []},
                "30-60": {"avg": "15.7%", "filled": 5, "blank": [],
                          "unmatched": []}},
    "added": {},
    "went_dark": {},
}

# The 2026-08-15 shape: every tab filled, one owner blank with recent history.
_DARK_RESULT = {
    "summary": {"0-30": {"avg": "7.7%", "filled": 5,
                         "blank": ["Melik El Jaiez"], "unmatched": []},
                "30-60": {"avg": "15.7%", "filled": 5, "blank": [],
                          "unmatched": []}},
    "added": {},
    "went_dark": {"0-30": ["Melik El Jaiez"]},
}


def setUpModule():
    # The paused-owner check reads the live ORG board and can post: never here.
    p = mock.patch("automations.captainship_cancel_rate.paused_watch.check")
    p.start()
    unittest.addModuleCleanup(p.stop)
    # Every blank is worth a post here; test_dark_watch covers which ones are.
    p = mock.patch("automations.captainship_cancel_rate.dark_watch.worth_a_post",
                   side_effect=lambda dark, *a, **k: {
                       (t, n) for t, per in dark.items()
                       for ns in per.values() for n in ns})
    p.start()
    unittest.addModuleCleanup(p.stop)


@contextlib.contextmanager
def _dummy_session(verbose=False):
    yield object()   # stand-in "page"; the patched pull.fetch ignores it


def _fake_parse(_csv):
    return {"shape": "owner-collapsed", "teams_seen": ["Tony's Team"]}


class ExitCodeSemantics(unittest.TestCase):

    def _run(self, fill_one, argv=None, parse=_fake_parse,
             fetch=lambda path, page=None, verbose=False: path):
        """Run main() with Tableau + the fill phase stubbed and the manifest
        calls captured. Returns (rc, write_manifest_mock, mark_clean_mock)."""
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(C, "CAPTAINS", [_FAKE_CAP]))
            stack.enter_context(mock.patch.object(C, "SLUGS", ["tony"]))
            stack.enter_context(
                mock.patch.object(ccr, "tableau_session", _dummy_session))
            stack.enter_context(mock.patch.object(ccr.pull, "fetch", fetch))
            stack.enter_context(mock.patch.object(ccr.pull, "parse", parse))
            stack.enter_context(mock.patch.object(ccr, "_fill_one", fill_one))
            wm = stack.enter_context(
                mock.patch("automations.shared.run_manifest.write_manifest"))
            mc = stack.enter_context(
                mock.patch("automations.shared.run_manifest.mark_clean"))
            rc = ccr.main(argv or [])
        return rc, wm, mc

    def test_stopped_filling_is_a_finding_not_a_failure(self):
        """(a) Every tab filled but an ICD stopped filling: exit 0, and the
        finding is recorded in the manifest as a SOFT INCOMPLETE (ok=False via
        remediation) with the owner named in the note — never a hard exit 1."""
        rc, wm, mc = self._run(lambda *a, **k: _DARK_RESULT)
        self.assertEqual(rc, 0,
                         "a stopped-filling FINDING must exit 0, not hard-fail")
        self.assertTrue(wm.called, "the finding must be recorded in the manifest")
        kwargs = wm.call_args.kwargs
        # ok resolves False because `failed` is non-empty AND a remediation is
        # passed (run_manifest.write_manifest default) — a SOFT INCOMPLETE, so
        # the checkpoint shows a note instead of a green DONE.
        self.assertTrue(kwargs.get("failed"),
                        "the tab with the finding must be named in the manifest")
        self.assertIsNotNone(kwargs.get("remediation"),
                             "a finding must carry remediation (-> ok=False)")
        self.assertFalse(mc.called,
                         "a run with a finding must not mark itself clean")

    def test_alert_is_low_key_and_names_the_owner(self):
        """Megan 2026-08-15: "the alert on Melik just needs to say his is the
        only one not filled so we know that's not a big deal / fail." So the
        manifest must hand the alert (a) the OWNER, not the tab, with enough
        context to place them, (b) the tabs that DID fill, so the Hub reads
        PARTIAL/orange rather than red, and (c) the 'unfilled_icd' kind that
        picks the reassuring wording."""
        rc, wm, mc = self._run(lambda *a, **k: _DARK_RESULT)
        self.assertEqual(rc, 0)
        kwargs = wm.call_args.kwargs
        self.assertEqual(kwargs.get("kind"), "unfilled_icd",
                         "the kind is what picks the low-key wording — under "
                         "the old 'report' it fell back to '🚨 dropped 1 "
                         "section this run — it did NOT post'")
        self.assertEqual(list(kwargs.get("failed") or []),
                         ["Melik El Jaiez (Tony's team, 0-30)"],
                         "name the OWNER and where, not the tab title")
        self.assertEqual(list(kwargs.get("succeeded") or []),
                         ["Cancel Rate - Tony (ATT Fiber)"],
                         "the filled tabs make outcome() read PARTIAL, not "
                         "failed — a red pill on a run that did its whole job "
                         "trains people to ignore red")
        note = kwargs.get("note", "")
        self.assertIn("Every captain tab filled", note)
        self.assertIn("not a break", note)
        rem = kwargs.get("remediation") or {}
        blob = (str(rem.get("fix", "")) + " " + str(rem.get("message", "")))
        self.assertIn("Usually nothing", blob,
                      "a blank is usually CORRECT — lead with that, not with "
                      "'almost always a Tableau-side change' (Melik's 30-60 "
                      "filled the same minute his 0-30 went blank)")
        self.assertIn("nothing broken", blob.lower())

    def test_partial_outcome_is_not_a_red_pill(self):
        """The Hub colours `succeeded` + `failed` as PARTIAL (orange). Pin it
        end-to-end through the real manifest writer, not just the call args."""
        from automations.shared import run_manifest as rm
        rc, wm, mc = self._run(lambda *a, **k: _DARK_RESULT)
        kwargs = wm.call_args.kwargs
        data = {"ok": False, "succeeded": list(kwargs.get("succeeded") or []),
                "failed": list(kwargs.get("failed") or [])}
        self.assertTrue(data["succeeded"] and data["failed"])
        with mock.patch.object(rm, "read_manifest",
                               return_value=dict(data, run_ts="")):
            self.assertEqual(rm.outcome("x", today_only=False), "partial")

    def test_tab_that_raised_still_exits_nonzero(self):
        """(b1) A tab whose fill RAISED is a genuine crash (a Tableau/sheet
        exception, caught so the healthy tabs still fill) — still exit 1 so the
        orchestrator pages a human."""
        def _boom(*a, **k):
            raise RuntimeError("simulated Tableau/sheet failure")
        rc, wm, mc = self._run(_boom)
        self.assertEqual(rc, 1, "a real exception must still hard-fail")
        self.assertTrue(wm.called)
        self.assertEqual(list(wm.call_args.kwargs.get("failed") or []), ["tony"])
        self.assertFalse(mc.called)

    def test_missing_column_crash_propagates(self):
        """(b2) The missing-'Rep Name'-column class (9cced82) and any other
        Phase-1 pull/parse crash is NOT swallowed — it propagates so the process
        exits non-zero."""
        def _parse_boom(_csv):
            raise KeyError("0-30 day New Internet cancel rate")
        with self.assertRaises(KeyError):
            self._run(lambda *a, **k: _CLEAN_RESULT, parse=_parse_boom)

    def test_sahil_tab_is_copied_to_the_shared_sheet(self):
        sahil = C.Captain("sahil", "Cancel Rate - Sahil (ATT Fiber)", 367210987,
                          "Sahil's Team")
        for copy_failed, want_rc in ((False, 0), (True, 1)):
            # _run() drives whichever captain _FAKE_CAP is
            with mock.patch(f"{__name__}._FAKE_CAP", sahil), \
                 mock.patch("automations.shared.tab_mirror.after_fill",
                            return_value=[sahil.tab] if copy_failed else []) as af:
                rc, wm, _ = self._run(lambda *a, **k: _CLEAN_RESULT)
            self.assertEqual(rc, want_rc)
            af.assert_called_once()
            self.assertEqual(af.call_args.args, (C.REAL_SHEET_ID, [sahil.tab]))
            if copy_failed:   # the retry targets Sahil, which refills + copies
                self.assertEqual(wm.call_args.kwargs["failed"], ["sahil"])

    def test_clean_run_exits_zero_and_marks_clean(self):
        """(c) Nothing dark, nothing failed -> exit 0 and a clean manifest
        (clears any prior finding so the Hub's INCOMPLETE flag disappears)."""
        rc, wm, mc = self._run(lambda *a, **k: _CLEAN_RESULT)
        self.assertEqual(rc, 0)
        self.assertTrue(mc.called, "a clean run should mark the manifest clean")
        self.assertFalse(wm.called, "a clean run writes no failure manifest")

    def test_a_blank_not_worth_a_post_yet_is_a_clean_run(self):
        with mock.patch("automations.captainship_cancel_rate.dark_watch"
                        ".worth_a_post", return_value=set()):
            rc, wm, mc = self._run(lambda *a, **k: _DARK_RESULT)
        self.assertEqual(rc, 0)
        self.assertTrue(mc.called)
        self.assertFalse(wm.called)

    def test_dry_run_with_finding_exits_zero_no_manifest(self):
        """--dry-run that finds a stopped-filling ICD: exit 0, and no manifest
        written (dry-runs never touch the manifest, matching main()'s guard)."""
        rc, wm, mc = self._run(lambda *a, **k: _DARK_RESULT, argv=["--dry-run"])
        self.assertEqual(rc, 0)
        self.assertFalse(wm.called)
        self.assertFalse(mc.called)


class NoDataVsMissingFromThePull(unittest.TestCase):
    """Megan 2026-08-15: "if there's no data on tableau — that's what the report
    should insert — not leave it blank."

    Verified at the source the same day: Melik El Jaiez IS in the Metrics
    crosstab under Tony's Team, and his '0-30 day New Internet cancel rate' cell
    is genuinely EMPTY because it is cancels/sales = 0/0 — undefined, not zero
    (his '0-30 day new internet sales' column reads 0, and his 30-60 activation
    reads 90.0%, which is why that section filled).

    So an empty cell has two very different causes and they must not look alike:
      owner IN the pull, no number  -> write "No Data". Nothing to chase.
      owner ABSENT from the pull    -> write "". THIS is the drop worth chasing.
    Writing 0.00% for the first would be a lie that also drags the captainship
    average down."""

    def _write(self, reps, rows=("Melik El Jaiez", "Tony Chavez")):
        """Run write_today against a stub worksheet; return (summary, cells)."""
        sections = {"0-30": {"header_row": 2, "avg_row": 3,
                             "rep_header_row": 4,
                             "rep_rows": {fill._norm(n): 5 + i
                                          for i, n in enumerate(rows)}}}
        written = {}

        class _WS:
            title = "Cancel Rate - Tony (ATT Fiber)"

            class spreadsheet:
                @staticmethod
                def values_batch_update(body):
                    for c in body["data"]:
                        written[c["range"]] = c["values"][0][0]

        fill.write_today(_WS(), sections, dt.date(2026, 8, 15),
                         {"avg": {"0-30": "7.6%"}, "reps": reps},
                         logfn=lambda *_a: None)
        return written

    def test_present_but_empty_writes_no_data(self):
        written = self._write({"Melik El Jaiez": {"0-30": ""},
                               "Tony Chavez": {"0-30": "7.7%"}})
        self.assertEqual(written["Cancel Rate - Tony (ATT Fiber)!B5"],
                         "No Data",
                         "Tableau HAS him and has no number — say so")
        self.assertEqual(written["Cancel Rate - Tony (ATT Fiber)!B6"], "7.7%")

    def test_never_writes_a_zero_for_an_undefined_rate(self):
        written = self._write({"Melik El Jaiez": {"0-30": ""}})
        self.assertNotIn(written["Cancel Rate - Tony (ATT Fiber)!B5"],
                         ("0", "0%", "0.0%", "0.00%"),
                         "0 cancels / 0 sales is UNDEFINED, not a 0% cancel "
                         "rate — writing 0 would also drag the avg down")

    def test_absent_from_the_pull_stays_blank(self):
        written = self._write({"Tony Chavez": {"0-30": "7.7%"}})
        self.assertEqual(written["Cancel Rate - Tony (ATT Fiber)!B5"], "",
                         "not in the pull at all -> blank, and THAT is the "
                         "case the went-dark guard exists for")

    def test_summary_separates_the_two(self):
        sections = {"0-30": {"header_row": 2, "avg_row": 3,
                             "rep_header_row": 4,
                             "rep_rows": {fill._norm("Melik El Jaiez"): 5,
                                          fill._norm("Ghost Owner"): 6}}}
        summary = fill.write_today(
            types.SimpleNamespace(title="t"), sections, dt.date(2026, 8, 15),
            {"avg": {}, "reps": {"Melik El Jaiez": {"0-30": ""}}},
            dry_run=True, logfn=lambda *_a: None)
        self.assertEqual(summary["0-30"]["no_data"], ["Melik El Jaiez"])
        self.assertEqual(summary["0-30"]["blank"], ["Ghost Owner"])

    def test_no_data_owner_never_reaches_the_went_dark_guard(self):
        """The whole point: an owner Tableau has is not a drop, so the run stays
        clean instead of flagging him every morning."""
        clean = dict(_CLEAN_RESULT)
        clean["summary"] = {"0-30": {"avg": "7.6%", "filled": 5,
                                     "blank": [], "no_data": ["Melik El Jaiez"],
                                     "unmatched": []}}
        rc, wm, mc = ExitCodeSemantics._run(
            ExitCodeSemantics("test_clean_run_exits_zero_and_marks_clean"),
            lambda *a, **k: clean)
        self.assertEqual(rc, 0)
        self.assertTrue(mc.called, "a 'No Data' cell is not a finding")
        self.assertFalse(wm.called)


class InactiveIcdsAreExpectedBlanks(unittest.TestCase):
    """A known wind-down going blank is EXPECTED and must never reach the
    went-dark set (that's what kept this report from failing every morning on
    Mason Davis). Pinning it here so the exit-code change can't be mistaken for
    permission to drop the distinction."""

    def test_known_winddown_is_inactive(self):
        self.assertTrue(C.is_inactive("Mason Davis"))
        self.assertTrue(C.is_inactive("  mason   davis "))
        # 2026-08-19: same wind-down, Starr's Team (two-week zero rule).
        self.assertTrue(C.is_inactive("Jason Strid"))
        # 2026-08-20: same wind-down, Sahil's Team — dropped out of the
        # Metrics view on both reports the same morning.
        self.assertTrue(C.is_inactive("Jeremiah Minor"))

        # 2026-08-26: both came off their captainship under the two-week zero
        # rule (captain_gate.EXCLUDE) and then off the Metrics view — Melik
        # pinned out 8/19, Sassenberg 8/25.
        self.assertTrue(C.is_inactive("Melik El Jaiez"))
        self.assertTrue(C.is_inactive("William Sassenberg"))
        # 2026-09-11: office 23576 closed 2026-09-09 (Terminated ICDs).
        self.assertTrue(C.is_inactive("Kimberly Rodriguez"))
        # 2026-09-15: Kobe Cireus off Tony's captainship (Eve). Until that
        # decision he was the "still on the team" case below — the list only
        # grows by a decision, never because a blank looks odd.
        self.assertTrue(C.is_inactive("Kobe Cireus"))
        # 2026-09-20: Roberto Luconi — off Pat's captainship 2026-09-08
        # (two-week zero rule), out of the Metrics view from 9/19 on all four
        # boxes at once.
        self.assertTrue(C.is_inactive("Roberto Luconi"))

    def test_an_owner_still_on_the_team_is_not_a_winddown(self):
        """The list is per-name and only ever grows by a decision. An owner
        who is still on his captain's Tableau team stays OUT of it, so a
        genuine drop (a broken filter, a rename past the alias) is still the
        finding this guard exists for."""
        self.assertFalse(C.is_inactive("Tony Chavez"))
        self.assertFalse(C.is_inactive(""))


if __name__ == "__main__":
    unittest.main()
