"""Previews to the laptop through the control sheet (Carlos 2026-12-14:
"Send me the preview here not on slack").

  python -m unittest automations.shared.test_preview_tab
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import preview_tab as PT


class Encoding(unittest.TestCase):
    def test_round_trip_across_chunks(self):
        data = os.urandom(PT.CHUNK * 2)            # base64 is 4/3 bigger: 3 chunks
        rows = PT.encode(data, "x.png")
        self.assertEqual(len(rows), 1 + 3)
        self.assertTrue(all(len(r[0]) <= PT.CHUNK for r in rows[1:]))
        self.assertEqual(PT.decode(rows), ("x.png", data))

    def test_a_torn_tab_is_refused(self):
        rows = PT.encode(os.urandom(PT.CHUNK * 2), "x.png")
        with self.assertRaises(ValueError):
            PT.decode(rows[:-1])
        with self.assertRaises(ValueError):
            PT.decode([])


class OnlyOutputPicturesAndPdfs(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "output" / "x").mkdir(parents=True)
        p = mock.patch.object(PT, "REPO_ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_paths(self):
        ok = self.root / "output" / "x" / "board.png"
        ok.write_bytes(b"png")
        self.assertEqual(PT.checked_path("output/x/board.png"), ok.resolve())
        (self.root / "output" / "x" / "creds.json").write_text("{}")
        (self.root / "secret.png").write_bytes(b"png")
        for bad in ("output/x/creds.json", "secret.png", "output/../secret.png", "output/x/missing.pdf"):
            with self.assertRaises(ValueError):
                PT.checked_path(bad)

    def test_cli_refuses_without_touching_the_sheet(self):
        with mock.patch("automations.recruiting_report.fill._client", side_effect=AssertionError("no sheet")):
            self.assertEqual(PT.main([str(self.root / "secret.png")]), 2)


if __name__ == "__main__":
    unittest.main()
