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

    def _run_phase1(self, session_pages, argv=("--dry-run",), swapped_wl=False):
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

        ni_fetch, wl_fetch = fake_fetch("ni"), fake_fetch("wl")
        # The fakes stand in for each module's OWN fetch, except when the test
        # plays nds_churn: then wl's fetch is a swapped-in one.
        own = {"new-internet": ni_fetch,
               "wireless": self.run._OWN_FETCH["wireless"] if swapped_wl else wl_fetch}
        with mock.patch.object(self.run, "tableau_session", fake_session), \
             mock.patch.object(self.run.ni_pull, "parse", stop("new-internet")), \
             mock.patch.object(self.run.wl_pull, "parse", stop("wireless")), \
             mock.patch.object(self.run.ni_pull, "fetch_crosstab", ni_fetch), \
             mock.patch.object(self.run.wl_pull, "fetch_crosstab", wl_fetch), \
             mock.patch.dict(self.run._OWN_FETCH, own):
            with self.assertRaises(_StopAtPhase2):
                self.run.main(list(argv))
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

    def test_swapped_in_view_never_reads_the_default_views_cache(self):
        # nds_churn swaps wl_pull.fetch_crosstab for the NDS view but leaves
        # VIEW_URL at the D2D default. A cached D2D file under that key must
        # NOT be handed to the NDS office.
        self._seed(self.run.wl_pull, "D2D wireless file")
        seen, opened = self._run_phase1(object(), argv=("--dry-run", "--only", "wireless"),
                                        swapped_wl=True)
        self.assertEqual(len(opened), 1)
        self.assertEqual(self.fetched, ["wl"])
        self.assertEqual(seen["wireless"].read_text(), "live wl")

    def test_swapped_fetch_that_names_its_view_reads_that_views_copy(self):
        # nds_churn tags its fetch with the NDS view (2026-12-02), so an NDS
        # office gets today's ChurnALlExp copy -- not the D2D one -- and no login.
        nds_view = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES/x/ChurnALlExp?:iid=1",
                    "Churn Rates (ICD)")
        self._seed(self.run.wl_pull, "D2D wireless file")
        root = __import__("pathlib").Path(os.environ["METRICS_XTAB_CACHE"])
        p = self.tp._xtab_cache_path(root, nds_view[0], nds_view[1])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("NDS churn file")

        def nds_fetch(verbose=False, page=None):
            raise AssertionError("must not pull: today's NDS copy is cached")
        nds_fetch.cache_view = nds_view
        seen = {}

        def parse(path):
            seen["wireless"] = Path(path)
            raise _StopAtPhase2()

        @contextlib.contextmanager
        def no_session(verbose=False):
            raise AssertionError("logged in to Tableau with the NDS view cached")
            yield
        with mock.patch.object(self.run, "tableau_session", no_session), \
             mock.patch.object(self.run.wl_pull, "parse", parse), \
             mock.patch.object(self.run.wl_pull, "fetch_crosstab", nds_fetch):
            with self.assertRaises(_StopAtPhase2):
                self.run.main(["--dry-run", "--only", "wireless"])
        self.assertEqual(seen["wireless"].read_text(), "NDS churn file")

    def test_swapped_fetch_with_an_uncached_view_still_pulls(self):
        nds_view = ("https://example/NDS/ChurnALlExp", "Churn Rates (ICD)")
        pulled = []

        def nds_fetch(verbose=False, page=None):
            pulled.append(1)
            out = self.tmp / "live_nds.csv"
            out.write_text("live nds")
            return out
        nds_fetch.cache_view = nds_view

        @contextlib.contextmanager
        def session(verbose=False):
            yield object()

        def parse(path):
            raise _StopAtPhase2()
        with mock.patch.object(self.run, "tableau_session", session), \
             mock.patch.object(self.run.wl_pull, "parse", parse), \
             mock.patch.object(self.run.wl_pull, "fetch_crosstab", nds_fetch):
            with self.assertRaises(_StopAtPhase2):
                self.run.main(["--dry-run", "--only", "wireless"])
        self.assertEqual(pulled, [1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
