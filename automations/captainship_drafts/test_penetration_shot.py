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

    def test_one_flaky_load_is_retried(self):
        # 2026-12-01: Starr/Sahil/Jess lost the section to one slow board
        calls = []

        def flaky(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("could not find the 'Penetration View' dropdown")
            return "ok.png"
        orig = P._shot_once
        P._shot_once = flaky
        try:
            self.assertEqual(P.captain_penetration_shot("x", None, "."), "ok.png")
        finally:
            P._shot_once = orig
        self.assertEqual(len(calls), 2)

    def test_gives_up_after_last_try(self):
        def broken(*a, **k):
            raise RuntimeError("board blank")
        orig = P._shot_once
        P._shot_once = broken
        try:
            with self.assertRaises(RuntimeError):
                P.captain_penetration_shot("x", None, ".")
        finally:
            P._shot_once = orig

    def test_already_selected_market_expectations_counts(self):
        class Loc:
            def __init__(self, hit): self.hit = hit
            def filter(self, has_text): return Loc(has_text == P.VIEW_LABEL)
            def count(self): return 1 if self.hit else 0
            @property
            def first(self): return "box"

        class Fr:
            def locator(self, sel): return Loc(False)

        class Page:
            def wait_for_timeout(self, ms): pass
        box, already = P._find_view_box(Fr(), Page(), wait_ms=0)
        self.assertEqual((box, already), ("box", True))


if __name__ == "__main__":
    unittest.main()
