"""Every email this repo sends gives up if the line dies (Megan 2027-01-01).

Starr's captainship report hung for two hours when Lucy 3's internet dropped
mid-send: smtplib waits forever unless it is told not to.

    python -m unittest automations.shared.test_email_time_limit
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TimeLimit(unittest.TestCase):
    def test_every_smtp_connection_has_one(self):
        bad, seen = [], 0
        for p in ROOT.rglob("*.py"):
            src = p.read_text(encoding="utf-8", errors="replace")
            if "smtplib.SMTP" not in src or p.name.startswith("test_"):
                continue
            for n in ast.walk(ast.parse(src)):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and n.func.attr in ("SMTP", "SMTP_SSL")):
                    seen += 1
                    if not any(k.arg == "timeout" for k in n.keywords):
                        bad.append(f"{p.relative_to(ROOT)}:{n.lineno}")
        self.assertGreater(seen, 10)
        self.assertEqual(bad, [], "no timeout= on these sends")


if __name__ == "__main__":
    unittest.main()
