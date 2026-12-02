"""`from <shipped package> import <module>` has to ship that module too.

`test_knocks.test_every_import_the_agent_makes_is_shipped` asks whether ANY of
the paths an import could mean is in the package -- and `pkg/__init__.py` is
one of them. So the moment a package shipped, every `from pkg import <module>`
inside it was called satisfied and `pkg/<module>.py` was never looked at.

Raf's box, 2026-12-02, with that guard green:

    ImportError: cannot import name 'ov_json' from 'automations.obcl_ov_sweep'

on the owner-submit path, because `obcl_ov_sweep/__init__.py` ships and
`ov_json.py` did not. The same hole hid `icd_alerts.blueink_setup`, which made
the Blue Ink step report "no Blue Ink login saved on this computer" when the
truth was that the module that answers that question could not be imported --
a wrong answer that reads exactly like a right one. Both now ship.

WHY THIS IS STRICTER AND WHY THAT IS SAFE: when `pkg/<name>.py` exists in the
repo, `from pkg import name` IS a module import and only that file satisfies
it. When it does not exist, `name` is an attribute of the package's
`__init__.py` and the package is enough. That is decidable from the repo.

WHY A BASELINE RATHER THAN A SWEEP: turning this on found fourteen, and twelve
are in report flows nobody is migrating today. Shipping twelve modules, or
declaring twelve Hub-only, on the way past a different job is how one fix takes
down three boards ([[feedback_stay_in_scope_on_runners]]). They are listed, with
what each one costs, so that the list can only shrink -- and so that nothing
NEW joins them unnoticed, which is the protection that was missing.
"""
from __future__ import annotations

import ast
import pathlib
import unittest

from automations.icd_alerts.package import AGENT_FILES, HUB_ONLY_IMPORTS

REPO = pathlib.Path(__file__).resolve().parents[2]

# (the unshipped module, the shipped file that imports it, the function).
# Each line is a real ImportError waiting on an office box if that function
# runs there. None of them is on a path the onboarding board takes.
KNOWN_GAPS = {
    # The Apex board, imported at values.py's TOP LEVEL -- so anything that
    # imports values.py on a box fails before it runs. The worst-shaped of
    # the twelve and the first worth fixing.
    ("automations/apex_new_starts/board.py",
     "automations/apex_new_starts/values.py", None),
    # Slack posting. `code_answer` ships because an office reads its own
    # Sterling codes with it; the posting half is the Hub's, and anything in
    # the corrections channel is meant to go out as Lucy from the mini
    # anyway, never from an office box.
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "_main"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "_tell_us"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "answer_requests"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "check_forward_scope"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "confirm_forwards"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "publish_confirmed"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "publish_working"),
    ("automations/icd_alerts/post.py",
     "automations/icd_alerts/code_answer.py", "record_forwards"),
    ("automations/icd_alerts/post.py",
     "automations/icd_onboarding/bg_status.py", "office_by_address"),
    # The office NAME list, which is ours and not an office's.
    ("automations/icd_alerts/offices.py",
     "automations/blueink_docs/config.py", "office_name"),
    ("automations/icd_alerts/offices.py",
     "automations/icd_alerts/code_answer.py", "_tell_us"),
    # Installer steps that only ever run from the installer on our side.
    ("automations/icd_alerts/digi_docs_setup.py",
     "automations/icd_alerts/sterling_setup.py", "digi_docs_step"),
    # The gspread half of the board. Deliberately not shipped: an office box
    # reaches its board through the relay, and every one of these sits inside
    # the branch that is not taken there (fillers.rows_anywhere and friends).
    ("automations/icd_onboarding/sheet.py",
     "automations/icd_onboarding/fillers.py", "apply"),
    ("automations/icd_onboarding/sheet.py",
     "automations/icd_onboarding/fillers.py", "mark_removed_anywhere"),
    ("automations/icd_onboarding/sheet.py",
     "automations/icd_onboarding/fillers.py", "rows_anywhere"),
    ("automations/icd_onboarding/sheet.py",
     "automations/icd_onboarding/fillers.py", "seed_anywhere"),
    ("automations/icd_onboarding/sheet.py",
     "automations/icd_onboarding/office_steps.py", "mark_not_applicable"),
    # The sweep's own entry points, reached only by a Hub-side campaign read.
    ("automations/obcl_ov_sweep/run.py",
     "automations/headshots/ov_upload.py", "_obcl_campaign"),
    ("automations/obcl_ov_sweep/sweep.py",
     "automations/headshots/ov_upload.py", "_obcl_campaign"),
    # The IMAP reader behind the Sterling inbox -- the Hub's mailbox.
    ("automations/shared/email_ingest.py",
     "automations/icd_alerts/code_answer.py", "_imap"),
    # The corrections-channel thread. `presses._alert` reaches it on a LIVE
    # pass, so this one does sit on the board's path when a press fails --
    # but shipping it pulls in alert_thread, mini_control, slack_metrics_post
    # and slack_retry, and a post from an office box is the wrong shape
    # regardless. Worth its own look.
    ("automations/shared/incident_thread.py",
     "automations/icd_onboarding/presses.py", "_alert"),
    # Chart helpers for the OBCL roster, a Lucy's job.
    ("automations/shared/obcl_charts.py",
     "automations/blueink_docs/roster.py", "attach_chart_dates"),
    ("automations/shared/obcl_charts.py",
     "automations/blueink_docs/roster.py", "other_week_charts"),
    # Hub machinery by definition: the auto-publish hook's own manifest.
    ("automations/shared/run_manifest.py",
     "automations/shared/hub_autopublish.py", "_status_with_manifest"),
    # Gender suggestions for the Apex packet, off the Hub's own sheet.
    ("automations/icd_onboarding/gender_suggest.py",
     "automations/apex_new_starts/eco_run.py", "_genders_for"),
}


def _found():
    shipped = set(AGENT_FILES) | {"automations/__init__.py",
                                  "automations/shared/__init__.py"}
    out = set()
    for rel in AGENT_FILES:
        if not rel.endswith(".py"):
            continue
        path = REPO / rel
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        stack = [(tree, None)]
        while stack:
            node, fn = stack.pop()
            for child in ast.iter_child_nodes(node):
                inner = (child.name
                         if isinstance(child, (ast.FunctionDef,
                                               ast.AsyncFunctionDef)) else fn)
                stack.append((child, inner))
                if not isinstance(child, ast.ImportFrom) or not child.module:
                    continue
                if not child.module.startswith("automations"):
                    continue
                spellings = {child.module} | {
                    "%s.%s" % (child.module, a.name)
                    for a in child.names if a.name != "*"}
                if any((rel, m, fn) in HUB_ONLY_IMPORTS for m in spellings):
                    continue
                base = child.module.replace(".", "/")
                for a in child.names:
                    if a.name == "*":
                        continue
                    sub = "%s/%s.py" % (base, a.name)
                    if (REPO / sub).exists() and sub not in shipped:
                        out.add((sub, rel, fn))
    return out


class EveryFromPackageImportModuleShips(unittest.TestCase):

    def test_nothing_new_joins_the_list(self):
        new = sorted(_found() - KNOWN_GAPS)
        self.assertEqual(
            [], new,
            "a shipped file imports an unshipped MODULE out of a shipped "
            "package -- on an office box that is `ImportError: cannot import "
            "name ...`, which is what hid ov_json and blueink_setup. Ship it, "
            "register it in HUB_ONLY_IMPORTS naming the module (not just its "
            "package), or add it to KNOWN_GAPS with what it costs: %s" % new)

    def test_the_list_holds_nothing_already_fixed(self):
        """A gap that has been closed must leave the list, or the list stops
        describing the code and starts excusing it."""
        stale = sorted(KNOWN_GAPS - _found())
        self.assertEqual(
            [], stale,
            "these are listed as gaps and are not gaps any more -- delete "
            "them: %s" % stale)

    def test_the_two_that_broke_rafs_box_are_not_in_it(self):
        gaps = {m for m, _, _ in KNOWN_GAPS}
        self.assertNotIn("automations/obcl_ov_sweep/ov_json.py", gaps)
        self.assertNotIn("automations/icd_alerts/blueink_setup.py", gaps)
        self.assertIn("automations/obcl_ov_sweep/ov_json.py", set(AGENT_FILES))
        self.assertIn("automations/icd_alerts/blueink_setup.py",
                      set(AGENT_FILES))


if __name__ == "__main__":
    unittest.main()
