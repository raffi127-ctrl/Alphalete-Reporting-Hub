"""A Hub-only reach on an office box arrives as an instruction, not a module name.

`test_resume_walk_ships` requires every entry in `package.HUB_ONLY_IMPORTS` to
sit inside a try, so that a box that reaches one gets a caught error instead of
a crash. It does not say the caught error has to be USEFUL, and that is the
half that cost the time: four board write paths answered

    ModuleNotFoundError: No module named 'automations.recruiting_report.fill'

with nothing saying what to use instead, and owner submit was called "blocked"
for a day over it (2026-12-02).

So each guard names the call that should have been made. These tests make the
Hub module genuinely unimportable -- which is what an office box IS -- and
hold the message to that.
"""
from __future__ import annotations

import sys
import unittest

HUB = ("automations.recruiting_report", "automations.office_metrics",
       "automations.shared.tableau_patchright", "automations.bg_check_sync.email_source",
       "automations.digi_docs.office_config")


class _Gone:
    """An office box: these modules are not in the bundle."""

    def __init__(self, *names):
        self.names = names

    def find_spec(self, name, path=None, target=None):
        for n in self.names:
            if name == n or name.startswith(n + "."):
                raise ModuleNotFoundError("No module named %r" % name, name=name)
        return None

    def __enter__(self):
        sys.meta_path.insert(0, self)
        self.saved = {k: v for k, v in sys.modules.items()
                      if any(k == n or k.startswith(n + ".") for n in self.names)}
        for k in self.saved:
            del sys.modules[k]
        return self

    def __exit__(self, *a):
        sys.meta_path.remove(self)
        sys.modules.update(self.saved)
        return False


class ItSaysWhatToUseInstead(unittest.TestCase):

    def _refusal(self, call, *gone):
        with _Gone(*gone):
            with self.assertRaises(Exception) as got:
                call()
        e = got.exception
        self.assertNotIsInstance(
            e, ModuleNotFoundError,
            "a module name is not an instruction: %s" % e)
        self.assertIsInstance(e, RuntimeError)
        return str(e)

    def test_the_board_opened_with_gspread(self):
        from automations.icd_onboarding import fillers as F
        said = self._refusal(lambda: F.workbook_for("raf"),
                             "automations.recruiting_report")
        self.assertIn("apply_anywhere", said)
        self.assertIn("relay", said)

    def test_the_office_list_behind_it(self):
        from automations.icd_onboarding import fillers as F
        said = self._refusal(lambda: F.workbook_for("raf"),
                             "automations.office_metrics")
        self.assertIn("relay", said)

    def test_the_hubs_shared_ownerville_session(self):
        from automations.icd_onboarding import fillers as F
        from automations.icd_onboarding import sessions as SES
        from unittest import mock

        def call():
            with mock.patch.object(F, "on_office_machine", return_value=False):
                with SES.session_anywhere("raf") as _:
                    pass
        said = self._refusal(call, "automations.shared.tableau_patchright")
        self.assertIn("ownerville_here", said)
        self.assertIn("on_office_machine", said,
                      "it has to name why this branch was taken at all")

    def test_the_hubs_shared_applicantstream_console(self):
        from automations.applicant_tracker import applicantstream as A

        def call():
            with A.session() as _:
                pass
        said = self._refusal(call, "automations.shared.tableau_patchright")
        self.assertIn("appstream_here", said)

    def test_the_digi_docs_ownerville_session(self):
        from automations.digi_docs import ownerville as OV
        said = self._refusal(lambda: OV.session(),
                             "automations.shared.tableau_patchright")
        self.assertIn("ownerville_here", said)

    def test_the_sterling_inbox_reader(self):
        from automations.icd_onboarding import bg_status as BG
        said = self._refusal(lambda: BG.events(since_days=1, verbose=False),
                             "automations.bg_check_sync.email_source")
        self.assertIn("code_answer", said)

    def test_the_per_office_digi_docs_list_refuses_rather_than_defaulting(self):
        """Falling back to Alphalete's bundle would mail one office's
        documents to another office's new start."""
        from automations.digi_docs import ownerville as OV
        said = self._refusal(lambda: OV.bundle_settings(),
                             "automations.digi_docs.office_config")
        self.assertIn("pass this office's own settings", said)

    def test_settings_that_were_passed_never_reach_the_guard(self):
        from automations.digi_docs import ownerville as OV
        sentinel = object()
        with _Gone("automations.digi_docs.office_config"):
            self.assertIs(sentinel, OV.bundle_settings(sentinel))


class TheGuardReadsBothSpellingsOfOneImport(unittest.TestCase):
    """`from automations.digi_docs import office_config` is the package in the
    ast's `module` field and `automations.digi_docs.office_config` as a module
    path, and HUB_ONLY_IMPORTS is written in whichever names the thing being
    guarded. Recognising only the package made every entry written the other
    way look stale, and this guard sat red on main over exactly that."""

    def test_both(self):
        from automations.icd_alerts.test_resume_walk_ships import (
            _imports_by_function)
        got = _imports_by_function("automations/digi_docs/ownerville.py")
        mods = {m for m, _, _ in got}
        self.assertIn("automations.digi_docs", mods)
        self.assertIn("automations.digi_docs.office_config", mods)

    def test_a_star_import_does_not_become_a_dotted_name(self):
        import ast
        from automations.icd_alerts import test_resume_walk_ships as T
        src = ast.unparse(ast.parse("from automations.x import *"))
        self.assertIn("import *", src)      # the shape the walker must skip
        self.assertIn('alias.name != "*"', __import__("inspect").getsource(
            T._imports_by_function))


if __name__ == "__main__":
    unittest.main()
