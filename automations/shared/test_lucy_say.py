"""A code file Lucy attaches has to open in Slack as text, not "Binary"
(Megan 2026-12-04: the relay .gs came through as Binary and she couldn't open
it). Nothing here sends: snippet_type is a pure lookup.

    python -m unittest automations.shared.test_lucy_say
"""
import tempfile
import unittest
from pathlib import Path

from automations.shared.lucy_say import snippet_type

REPO = Path(__file__).resolve().parents[2]


class SnippetTypeTest(unittest.TestCase):
    def test_relay_script_goes_as_a_snippet(self):
        self.assertEqual(snippet_type(REPO / "resources" / "icd-alerts-relay.gs"), "javascript")

    def test_unknown_text_file_goes_as_plain_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "notes.weird"
            p.write_text("hello\n", encoding="utf-8")
            self.assertEqual(snippet_type(p), "text")

    def test_real_binary_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pic.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe")
            self.assertIsNone(snippet_type(p))

    def test_zip_is_never_a_snippet(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "folder.zip"
            p.write_text("looks like text\n", encoding="utf-8")
            self.assertIsNone(snippet_type(p))


if __name__ == "__main__":
    unittest.main()
