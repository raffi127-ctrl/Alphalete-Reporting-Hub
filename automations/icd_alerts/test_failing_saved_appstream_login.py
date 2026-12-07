"""A saved AppStream login that fails does not get to stay (Ryan McSpadden,
2026-12-07).

His first setup run happened before his standard login (LucyECORyan) existed,
so setup asked, and his own username went in. AppStream rejected it, and every
later run signed in as it again, because a saved login meant the standard one
was never tried. These pin the way out, in both places setup runs from.
"""
from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
SETUP = (HERE / "dist" / "setup.py").read_text(encoding="utf-8")

BAD = {"username": "r@mcspadden25", "password": "nope"}
STD = {"username": "LucyECORyan", "password": "Ryan123!"}


def _installer(tmp, works_for):
    """The real installer functions against a fake config dir. check_appstream
    'signs in' only when the saved username is in works_for."""
    names = ("def _standard_appstream_pair(", "def _write_appstream_creds(",
             "def try_standard_appstream_login(")
    src, keep = [], False
    for line in SETUP.splitlines():
        if line.startswith("def "):
            keep = line.startswith(names)
        if keep:
            src.append(line)
    tried = []

    def check_appstream():
        p = tmp / "appstream-creds.json"
        if not p.exists():
            return False
        u = json.loads(p.read_text())["username"]
        tried.append(u)
        return u in works_for

    ns = {"CONFIG_DIR": tmp, "json": json, "say": lambda *a: None,
          "check_appstream": check_appstream,
          "_load_current": lambda: {"owner": "Ryan McSpadden"}}
    exec("\n".join(src), ns)
    return ns["try_standard_appstream_login"], tried


class TheInstaller(unittest.TestCase):

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.path = self.tmp / "appstream-creds.json"

    def _save(self, creds):
        self.path.write_text(json.dumps(creds))

    def _saved(self):
        return json.loads(self.path.read_text()) if self.path.exists() else None

    def test_a_failing_saved_login_is_replaced_by_the_standard_one(self):
        self._save(BAD)
        run, tried = _installer(self.tmp, works_for={"LucyECORyan"})
        self.assertTrue(run())
        self.assertEqual(tried, ["r@mcspadden25", "LucyECORyan"])
        self.assertEqual(self._saved()["username"], "LucyECORyan")

    def test_a_working_saved_login_is_kept(self):
        self._save(BAD)
        run, tried = _installer(self.tmp, works_for={"r@mcspadden25"})
        self.assertTrue(run())
        self.assertEqual(tried, ["r@mcspadden25"])
        self.assertEqual(self._saved()["username"], "r@mcspadden25")

    def test_both_failing_puts_the_saved_one_back(self):
        self._save(BAD)
        run, _ = _installer(self.tmp, works_for=set())
        self.assertFalse(run())
        self.assertEqual(self._saved(), BAD)

    def test_a_saved_standard_login_is_not_rechecked_here(self):
        self._save(STD)
        run, tried = _installer(self.tmp, works_for=set())
        self.assertTrue(run())
        self.assertEqual(tried, [])

    def test_nothing_saved_tries_the_standard_one_and_cleans_up(self):
        run, tried = _installer(self.tmp, works_for=set())
        self.assertFalse(run())
        self.assertEqual(tried, ["LucyECORyan"])
        self.assertIsNone(self._saved())


class FinishSetup(unittest.TestCase):

    def setUp(self):
        from automations.icd_alerts import config as C
        self.path = pathlib.Path(tempfile.mkdtemp()) / "appstream-creds.json"
        p = mock.patch.object(C, "AS_CREDS_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)
        self.rows = [{"owner": "Ryan McSpadden"}]

    def _run(self, works_for):
        from automations.icd_alerts import config as C
        from automations.icd_alerts import finish_setup as F
        from automations.icd_alerts import resume_push as RP
        tried = []

        def check_login(log=print):
            u = C.appstream_creds().get("username")
            tried.append(u)
            return 0 if u in works_for else 1

        C.save_appstream_creds(BAD["username"], BAD["password"])
        with mock.patch.object(RP, "check_login", side_effect=check_login):
            out = F._replace_failing_login(self.rows, dict(BAD), lambda *a: None)
        return out, tried, C.appstream_creds()

    def test_failing_saved_login_swaps_to_the_standard_one(self):
        out, tried, saved = self._run({"LucyECORyan"})
        self.assertEqual(out, "done")
        self.assertEqual(tried, ["r@mcspadden25", "LucyECORyan"])
        self.assertEqual(saved["username"], "LucyECORyan")

    def test_working_saved_login_stays(self):
        out, tried, saved = self._run({"r@mcspadden25"})
        self.assertEqual(out, "done")
        self.assertEqual(tried, ["r@mcspadden25"])
        self.assertEqual(saved["username"], "r@mcspadden25")

    def test_both_failing_restores_the_saved_one(self):
        out, _, saved = self._run(set())
        self.assertEqual(out, "both failed")
        self.assertEqual(saved, BAD)

    def test_the_standard_one_already_saved_is_left_to_the_normal_check(self):
        from automations.icd_alerts import finish_setup as F
        self.assertEqual(
            F._replace_failing_login(self.rows, dict(STD), lambda *a: None),
            "keep")


class TheOfficeDerivesTheSameLoginTheHubMakes(unittest.TestCase):
    """finish_setup cannot import the Hub's provisioner on an office machine,
    so it carries its own copy of the rule. The two must never drift."""

    def test_same_as_the_provisioner(self):
        from automations.icd_alerts.finish_setup import _eco_login
        from automations.shared.appstream_provision import eco_login
        for owner in ("Ryan McSpadden", "José  Velásquez", "nigel marshall",
                      "Ja'Mal O'Neil"):
            hub = eco_login(owner)
            self.assertEqual(_eco_login(owner),
                             {"username": hub["username"],
                              "password": hub["password"]}, owner)
        self.assertIsNone(_eco_login(""))

    def test_finish_setup_does_not_import_the_hub_provisioner(self):
        src = (HERE / "finish_setup.py").read_text(encoding="utf-8")
        self.assertNotIn("from automations.shared.appstream_provision", src)


if __name__ == "__main__":
    unittest.main()
