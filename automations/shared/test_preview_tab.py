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


class FakeTab:
    def __init__(self, rows):
        self.rows = rows

    def acell(self, _a1):
        return mock.Mock(value=self.rows[0][0] if self.rows else None)

    def get_all_values(self):
        return self.rows

    def clear(self):
        self.rows = []


class WhichWorkbook(unittest.TestCase):
    """Each Lucy leaves hers in her own workbook (12/15: the shared one hung all afternoon)."""

    def books(self, **tabs):
        from automations.day_orchestrator import control_books as CB
        by_key = {CB.BOOKS["Lucy %s" % k[-1]]: v for k, v in tabs.items()}

        def open_by_key(key):
            self.assertNotEqual(key, CB.LEGACY_BOOK)
            if key not in by_key:
                raise RuntimeError("APIError 404")
            return mock.Mock(worksheet=lambda _tab: by_key[key])
        return mock.patch("automations.recruiting_report.fill._client", return_value=mock.Mock(open_by_key=open_by_key))

    def tab(self, name, at):
        rows = PT.encode(name.encode(), name)
        rows[0][0] = rows[0][0].replace('"at": "', '"at": "%s' % at, 1)
        return FakeTab(rows)

    def test_the_newest_one_and_its_tab_is_emptied(self):
        one, two = self.tab("old.png", "2026-12-15T08:00:00"), self.tab("new.png", "2026-12-15T17:00:00")
        with self.books(lucy1=one, lucy2=two):
            self.assertEqual(PT.read(), ("new.png", b"new.png"))
            self.assertEqual((two.rows, len(one.rows)), ([], 2))
            self.assertEqual(PT.read(machine="Lucy 1", keep=True)[0], "old.png")
            self.assertEqual(len(one.rows), 2)

    def test_nothing_waiting(self):
        with self.books(lucy2=FakeTab([])), self.assertRaises(ValueError):
            PT.read()

    def test_a_lucy_writes_in_her_own(self):
        from automations.day_orchestrator import control_books as CB
        from automations.day_orchestrator import mini_control as MC
        with mock.patch.object(MC, "_machine_profile", return_value="Lucy 2"):
            self.assertEqual(PT._own_book(), CB.BOOKS["Lucy 2"])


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
