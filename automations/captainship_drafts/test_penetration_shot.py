"""Pure tests for penetration_shot's URL (the live part was proven in Chrome)."""
import unittest
from urllib.parse import unquote

from automations.captainship_drafts import penetration_shot as P


class T(unittest.TestCase):
    def test_url_filters_owners_only(self):
        u = unquote(P.view_url(["Kash Rai", "Trang Canavan"]))
        self.assertIn("Owner Name=Kash Rai,Trang Canavan", u)
        # these two blank the board when put in the link (11/26)
        self.assertNotIn("Penetration View", u)
        self.assertNotIn("Account Captain Email", u)

    def test_section_rolled_out_to_every_fiber_captain(self):
        # Eve 2026-11-30: on for Raf + every fiber captainship
        from automations.captainship_drafts import config
        for c in config.CAPTAINS:
            if c.flavor in ("rafael", "fiber"):
                self.assertIn("penetration", [k for _, k in c.sections], c.key)


if __name__ == "__main__":
    unittest.main()
