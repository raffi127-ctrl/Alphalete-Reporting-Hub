"""Churn checks today's saved copies BEFORE it logs in to Tableau.

lucy-cleanup 3.2 (2026-12-01). Phase 1 used to open a Tableau session first and
only then find both views cached, so every office after the first on Lucy 4
paid a Chrome launch + an OwnerVille SSO hop (holding the box's OwnerVille
lock) for two files already on disk. ~40 of those a morning.

Pinned here:
  * both views cached  -> no Tableau session at all, Phase 2 gets the copies
  * one view cached    -> ONE session, pulling only the missing view
  * nothing cached     -> one session, both views, exactly as before

Run:  python -m automations.churn.test_cache_before_login   (or via pytest)

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class _StopAtPhase2(Exception):
    """Raised by the patched parse: Phase 1 is all this test is about."""


class TestCacheBeforeLogin(unittest.TestCase):
    def setUp(self):
        from automations.shared import tableau_patchright as tp
        from automations.churn import run as churn_run
        self.tp, self.run = tp, churn_run
        self.tmp = Path(tempfile.mkdtemp(prefix="churn_cache_test_"))
        self._env = {k: os.environ.get(k)
                     for k in ("METRICS_XTAB_CACHE", "HARVEST_MODE")}
        os.environ["METRICS_XTAB_CACHE"] = str(self.tmp / "cache")
        os.environ["HARVEST_MODE"] = "off"     # this test is about the box cache
        self.patches = [
            mock.patch.object(tp, "_ledger", lambda *a, **k: None),
            mock.patch.object(tp, "_freshness", lambda *a, **k: None),
            mock.patch.object(sys, "stdout", new=mock.MagicMock()),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self, pull_mod, text):
        root = Path(os.environ["METRICS_XTAB_CACHE"])
        p = self.tp._xtab_cache_path(root, pull_mod.VIEW_URL, pull_mod.WORKSHEET)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def _run_phase1(self, session_pages):
        """Run main() up to Phase 2. Returns (csvs given to parse, sessions opened)."""
        seen = {}
        opened = []
        self.fetched = []

        @contextlib.contextmanager
        def fake_session(verbose=False):
            opened.append(1)
            yield session_pages

        def stop(slug):
            def _parse(path):
                seen[slug] = Path(path)
                raise _StopAtPhase2()
            return _parse

        def fake_fetch(slug):
            def _fetch(verbose=False, page=None):
                self.assertIs(page, session_pages, "pulled outside the session")
                self.fetched.append(slug)
                out = self.tmp / ("live_%s.csv" % slug)
                out.write_text("live " + slug)
                return out
            return _fetch

        with mock.patch.object(self.run, "tableau_session", fake_session), \
             mock.patch.object(self.run.ni_pull, "parse", stop("new-internet")), \
             mock.patch.object(self.run.ni_pull, "fetch_crosstab", fake_fetch("ni")), \
             mock.patch.object(self.run.wl_pull, "fetch_crosstab", fake_fetch("wl")):
            with self.assertRaises(_StopAtPhase2):
                self.run.main(["--dry-run"])
        return seen, opened

    def test_both_cached_opens_no_tableau_session(self):
        self._seed(self.run.ni_pull, "cached ni")
        self._seed(self.run.wl_pull, "cached wl")
        seen, opened = self._run_phase1(object())
        self.assertEqual(opened, [], "logged in to Tableau with both views cached")
        self.assertEqual(self.fetched, [])
        self.assertEqual(seen["new-internet"].read_text(), "cached ni")

    def test_one_cached_pulls_only_the_missing_view(self):
        self._seed(self.run.ni_pull, "cached ni")
        seen, opened = self._run_phase1(object())
        self.assertEqual(len(opened), 1)
        self.assertEqual(self.fetched, ["wl"])
        self.assertEqual(seen["new-internet"].read_text(), "cached ni")

    def test_nothing_cached_pulls_both_in_one_session(self):
        seen, opened = self._run_phase1(object())
        self.assertEqual(len(opened), 1)
        self.assertEqual(self.fetched, ["ni", "wl"])
        self.assertEqual(seen["new-internet"].read_text(), "live ni")

    def test_cache_off_means_live_like_before(self):
        os.environ.pop("METRICS_XTAB_CACHE", None)
        seen, opened = self._run_phase1(object())
        self.assertEqual(len(opened), 1)
        self.assertEqual(seen["new-internet"].read_text(), "live ni")


if __name__ == "__main__":
    unittest.main(verbosity=2)
