"""`knocks_off` turns an office's knocks section off and survives the 17:30
enrollment regen (2026-12-04, Sabrina). Blanking knocks_office did not hold:
the Office Onboarding form requires that field, and the regen wrote her name
straight back (b633eaf2b)."""
import json
import unittest

from automations.b2b_metrics import offices
from automations.office_onboarding import apply


class KnocksOffTest(unittest.TestCase):
    def test_sabrina_has_no_knocks_office(self):
        self.assertEqual(offices.OFFICES["sabrina"].knocks_office, "")

    def test_others_keep_their_knocks(self):
        self.assertEqual(offices.OFFICES["jamis"].knocks_office, "Jamis Garay")

    def test_regen_keeps_the_switch(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.json"
            path.write_text(json.dumps([{"key": "sabrina", "knocks_office": "Sabrina Alicea",
                                         "knocks_off": True}]))
            orig = apply.REPO_ROOT
            apply.REPO_ROOT = Path(d)
            try:
                apply._merge_json(path, [{"key": "sabrina",
                                          "knocks_office": "Sabrina Alicea"}], write=True)
            finally:
                apply.REPO_ROOT = orig
            row = json.loads(path.read_text())[0]
            self.assertIs(row.get("knocks_off"), True)


if __name__ == "__main__":
    unittest.main()
