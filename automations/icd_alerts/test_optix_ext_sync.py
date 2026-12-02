"""The Lucy Optix folder Chrome reads follows the release -- and only ever
gains files, never loses the office's own config.

Megan 2026-12-02: Nico was told a reload would show 1.0.3, and it could not --
~/Documents/Lucy Optix was copied once at install and nothing refreshed it.

    python -m unittest automations.icd_alerts.test_optix_ext_sync
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import optix_ext_sync as S

HERE = Path(__file__).resolve().parent


def _folder(root: Path, version: str, name: str = "Lucy Optix",
            body: str = "old") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps({"name": name, "version": version}))
    (root / "background.js").write_text(body)
    (root / "icons").mkdir(exist_ok=True)
    (root / "icons" / "lucy-16.png").write_bytes(b"png-" + body.encode())
    return root


class FollowsTheRelease(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = _folder(self.tmp / "app" / "optix_extension", "1.0.3", body="new")
        self.dest = self.tmp / "Documents" / "Lucy Optix"
        self.log = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        return S.ensure(log=self.log.append, src=self.src, dest=self.dest)

    def test_an_older_folder_gets_the_shipped_files(self):
        _folder(self.dest, "1.0.2")
        self.assertEqual(self._run(), "updated")
        self.assertEqual(json.loads((self.dest / "manifest.json").read_text())["version"], "1.0.3")
        self.assertEqual((self.dest / "background.js").read_text(), "new")
        self.assertEqual((self.dest / "icons" / "lucy-16.png").read_bytes(), b"png-new")
        self.assertTrue(any("1.0.2 -> 1.0.3" in l for l in self.log))

    def test_the_offices_config_is_never_touched(self):
        _folder(self.dest, "1.0.2")
        cfg = '{"office": "nicolas", "key": "k", "tz": "America/Chicago"}'
        (self.dest / "config.json").write_text(cfg)
        (self.src / "config.json").write_text('{"office": "", "key": ""}')
        self._run()
        self.assertEqual((self.dest / "config.json").read_text(), cfg)

    def test_nothing_is_deleted(self):
        _folder(self.dest, "1.0.2")
        (self.dest / "notes.txt").write_text("owner's")
        self._run()
        self.assertEqual((self.dest / "notes.txt").read_text(), "owner's")

    def test_the_same_version_writes_nothing(self):
        _folder(self.dest, "1.0.3", body="as-loaded")
        self.assertEqual(self._run(), "current")
        self.assertEqual((self.dest / "background.js").read_text(), "as-loaded")
        self.assertEqual(self.log, [])

    def test_no_folder_is_not_a_verizon_office(self):
        self.assertEqual(self._run(), "absent")
        self.assertFalse(self.dest.exists(), "must never create the folder")

    def test_a_folder_that_is_not_lucy_optix_is_left_alone(self):
        _folder(self.dest, "1.0.2", name="Something Else", body="theirs")
        self.assertEqual(self._run(), "not-ours")
        self.assertEqual((self.dest / "background.js").read_text(), "theirs")

    def test_a_copy_cut_off_half_way_still_reads_as_old(self):
        # The manifest goes in LAST, so a failure part-way leaves the old
        # version number and the next sweep tries again.
        _folder(self.dest, "1.0.2")
        real = Path.write_bytes

        def flaky(p, data):
            if p.name == "lucy-16.png":
                raise OSError("disk full")
            return real(p, data)

        with mock.patch.object(Path, "write_bytes", flaky):
            self.assertEqual(self._run(), "failed")
        self.assertEqual(json.loads((self.dest / "manifest.json").read_text())["version"], "1.0.2")

    def test_it_never_raises(self):
        with mock.patch.object(S, "_manifest", side_effect=RuntimeError("x")):
            self.assertEqual(self._run(), "failed")


class WiredIn(unittest.TestCase):

    def test_the_shipped_folder_is_lucy_optix(self):
        m = json.loads((S.SRC / "manifest.json").read_text())
        self.assertEqual(m["name"], S.NAME)

    def test_same_folder_the_installer_points_chrome_at(self):
        setup = (HERE / "dist" / "setup.py").read_text()
        self.assertIn('HOME / "Documents" / "Lucy Optix"', setup)
        self.assertEqual(S.dest_dir().parts[-2:], ("Documents", "Lucy Optix"))

    def test_the_sweep_calls_it(self):
        self.assertIn("optix_ext_sync.ensure(", (HERE / "run.py").read_text())

    def test_it_ships_to_the_offices(self):
        from automations.icd_alerts import package
        self.assertIn("automations/icd_alerts/optix_ext_sync.py", package.AGENT_FILES)
        self.assertIn("automations/icd_alerts/optix_ext_sync.py",
                      (HERE / "agent_files.txt").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
