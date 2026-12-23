"""Nothing here may tell Google to revoke a login.

    python -m unittest automations.shared.test_no_google_revoke

Revoking ONE login drops EVERY login that Google account has with our app, on
every machine. 2026-12-23: all of alphaletereporting@'s went at once and the
queues on Lucys 2-6 stopped. A tool that is done with a permission just forgets
it.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KINDS = {".py", ".sh", ".command", ".js", ".html", ".ps1", ".bat", ".gs"}
ADDRESSES = ("oauth2.googleapis.com/" + "revoke",
             "accounts.google.com/o/oauth2/" + "revoke")


class NobodyRevokes(unittest.TestCase):
    def test_no_file_calls_googles_revoke(self):
        hits, seen = [], 0
        for top in ("automations", "deploy", "docs"):
            for f in (ROOT / top).rglob("*"):
                if f.suffix not in KINDS or not f.is_file():
                    continue
                seen += 1
                text = f.read_text(encoding="utf-8", errors="ignore")
                if any(a in text for a in ADDRESSES):
                    hits.append(str(f.relative_to(ROOT)))
        self.assertGreater(seen, 100, "looked in the wrong folder")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
