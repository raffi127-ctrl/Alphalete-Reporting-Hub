"""The no-ad answers come off a private tab (the repo is public). Made-up names."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ad_photo_threads import answers, config

ROWS = [answers.HEADERS,
        ["2026-01-05", "Ana Test", "Sales Rep ? Dallas TX", "", "", "why"],
        ["2026-01-06", "Bo Test", "", "Robert Test", ""],
        ["2026-01-07", "Cy Test", "", "", "x"],
        ["1/8/2026", "Di Test", "Sales Rep", "", ""],
        ["", "", "", "", ""]]


class AnswersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name) / "a.json"
        for t, n, v in ((answers, "CACHE", self.cache), (answers, "_done", False),
                        (config, "NO_AD_ANSWERS", {}), (config, "NO_AD_SAME_PERSON", {}),
                        (config, "APPSTREAM_AD_REJECTED", set())):
            p = mock.patch.object(t, n, v)
            p.start()
            self.addCleanup(p.stop)

    def test_rows_fill_the_three_tables_once(self):
        with mock.patch.object(answers, "_read", return_value=answers.parse(ROWS)) as rd:
            answers.ensure()
            answers.ensure()
        rd.assert_called_once()
        self.assertEqual(config.NO_AD_ANSWERS, {"2026-01-05|ana test": "Sales Rep ? Dallas TX"})
        self.assertEqual(config.NO_AD_SAME_PERSON, {"2026-01-06|bo test": "Robert Test"})
        self.assertEqual(config.APPSTREAM_AD_REJECTED, {"2026-01-07|cy test"})

    def test_sheet_down_uses_the_last_copy(self):
        self.cache.write_text(json.dumps(answers.parse(ROWS)), encoding="utf-8")
        with mock.patch.object(answers, "_read", side_effect=OSError("down")):
            answers.ensure()
        self.assertIn("2026-01-05|ana test", config.NO_AD_ANSWERS)

    def test_no_sheet_and_no_copy_raises(self):
        with mock.patch.object(answers, "_read", side_effect=OSError("down")):
            with self.assertRaises(OSError):
                answers.ensure()

    def test_an_empty_or_headless_tab_is_an_error(self):
        for rows in ([], [answers.HEADERS], [["x"]]):
            with self.assertRaises(ValueError):
                answers.parse(rows)

    def test_no_names_in_the_code(self):
        src = Path(config.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(src, r"""["']20\d\d-\d\d-\d\d\|""")


if __name__ == "__main__":
    unittest.main()
