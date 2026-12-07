"""A box gets the PACKAGES the shipped code imports, not just the files.

Raf's Mac, 2026-12-02, with Megan standing at it:

    Reception contacts   did not finish: ModuleNotFoundError:
                         No module named 'google_auth_oauthlib'

and nothing opened. Contact Added had moved onto the office's own computer,
and the Google client libraries had never been installed anywhere but the
Hub. The installer has only ever installed patchright and certifi, and
`update.sh` only copied files -- so `lucy update` could not have fixed it
either, and the step read from the Hub as one with nothing to write.

Shipping the code that needs a package is half of shipping it.
"""
from __future__ import annotations

import ast
import pathlib
import re
import unittest

from automations.icd_alerts.package import AGENT_FILES, HUB_ONLY_IMPORTS

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]

# third-party top-level module -> the pip name that provides it
PROVIDED_BY = {
    "patchright": "patchright",
    "certifi": "certifi",
    "google_auth_oauthlib": "google-auth-oauthlib",
    "googleapiclient": "google-api-python-client",
    "google": "google-auth",
}

# Imported by shipped code and deliberately NOT installed on a box. Each line
# says why absence is survivable there, because "it is inside a try" is not an
# answer on its own -- `google_auth_oauthlib` was inside a try too, and all
# that bought was a step reporting "did not finish" instead of crashing.
OPTIONAL = {
    # Falls back to urllib when absent -- the whole point of the stdlib
    # fallback added on 2026-12-01.
    "requests": "blueink.py has a urllib fallback",
    # The fallback FOR patchright, which is installed. A box uses patchright;
    # this import only runs where that one is missing.
    "playwright": "the except-ImportError fallback for patchright",
    # Read only when present: sterling_reports.check_pdf reads page 1 of the
    # downloaded report with it, and without it falls back to the panel's own
    # "Order Result: Passed" gate plus a real-PDF check (charter_bg job).
    "pypdf": "sterling_reports.check_pdf falls back to the panel gate",
    # --- NOT REACHED ON A BOX. These ship because their file does, and the
    # function that imports them is a Hub path. Listed rather than installed:
    # putting Pillow, PyMuPDF, pdfminer and the Anthropic SDK on forty office
    # Macs to satisfy a function none of them calls is the wrong trade.
    # Each one is a crash waiting IF a box ever reaches that function, which
    # is what `test_submodule_ships` and HUB_ONLY_IMPORTS are for.
    "PIL": "b2b_dispositions/capture.py -- a Hub-side screenshot crop",
    "anthropic": "applicant_contacts/extract.py and oat_processing/run.py "
                 "-- the Hub reads resumes with it",
    "dotenv": "applicant_tracker/config.py -- reads a .env that only the Hub "
              "has",
    "fitz": "oat_processing/resume_download.py -- Hub-side PDF reading",
    "pdfminer": "oat_processing/resume_download.py -- the same, its fallback",
    "openpyxl": "fiber_owners_distro/roster.py -- a Hub-side xlsx read",
}


def _third_party_imports():
    """{top-level module: [shipped files that import it]} for non-stdlib."""
    import sys
    std = set(getattr(sys, "stdlib_module_names", ()))
    out = {}
    for rel in AGENT_FILES:
        if not rel.endswith(".py"):
            continue
        path = REPO / rel
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module.split(".")[0]]
            for n in names:
                if n in std or n == "automations" or n.startswith("_"):
                    continue
                out.setdefault(n, []).append(rel)
    return out


class TheInstallerInstallsWhatTheCodeImports(unittest.TestCase):

    def test_every_third_party_import_is_installed_or_optional(self):
        setup = (HERE / "dist" / "setup.py").read_text(encoding="utf-8")
        got = _third_party_imports()
        missing = {}
        for mod, files in sorted(got.items()):
            if mod in OPTIONAL:
                self.assertTrue(
                    str(OPTIONAL[mod]).strip(),
                    "%s is listed as optional with no reason" % mod)
                continue
            pip_name = PROVIDED_BY.get(mod)
            if pip_name is None:
                missing[mod] = ("neither installed nor listed in OPTIONAL "
                                "with a reason a box survives without it",
                                sorted(set(files))[:3])
                continue
            if pip_name not in setup:
                missing[mod] = ("setup.py never installs %r" % pip_name,
                                sorted(set(files))[:3])
        self.assertEqual(
            {}, missing,
            "shipped code imports these and a box would not have them: %s"
            % missing)

    def test_the_google_libraries_are_named(self):
        setup = (HERE / "dist" / "setup.py").read_text(encoding="utf-8")
        for pkg in ("google-auth-oauthlib", "google-api-python-client"):
            self.assertIn(pkg, setup)


class AnUpdateBringsThemToo(unittest.TestCase):
    """An update that brings code whose imports are not installed leaves the
    box WORSE than before: the step fails on import, which reads as a step
    with nothing to write."""

    def test_update_installs_what_is_missing(self):
        sh = (HERE / "update.sh").read_text(encoding="utf-8")
        self.assertIn("google_auth_oauthlib", sh)
        self.assertIn("pip install", sh)

    def test_it_only_runs_when_something_is_missing(self):
        sh = (HERE / "update.sh").read_text(encoding="utf-8")
        self.assertRegex(sh, r'if ! "\$PY" -c "import [^"]*google')

    def test_a_failed_install_does_not_fail_the_update(self):
        """Yesterday's packages with today's files still run every step that
        does not need them."""
        sh = (HERE / "update.sh").read_text(encoding="utf-8")
        line = [l for l in sh.splitlines() if "pip install --quiet" in l
                or ("pip install" in l and "google" in l)]
        self.assertTrue(line, "no pip install line found")
        tail = sh[sh.index("pip install"):]
        self.assertIn("||", tail.split("\n\n")[0],
                      "the install has to tolerate failing")


if __name__ == "__main__":
    unittest.main()
