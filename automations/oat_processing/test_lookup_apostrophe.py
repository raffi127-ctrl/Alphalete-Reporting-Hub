"""Names with an apostrophe match the Indeed list however it is typed (2026-12-15)."""
import unittest
from automations.oat_processing import octo_lookup as O


class _Cell:
    def __init__(self, t): self.t = t
    def inner_text(self): return self.t


class _Cells:
    def __init__(self, names): self.names = names
    def count(self): return len(self.names)
    def nth(self, i): return _Cell(self.names[i])


class _Page:
    def __init__(self, names): self.c = _Cells(names)
    def locator(self, sel): return self.c


class ApostropheNames(unittest.TestCase):
    def test_plain_drops_apostrophes(self):
        self.assertEqual(O._plain("Da'Nae Sample"), "danae sample")
        self.assertEqual(O._plain("Da’Nae Sample"), "danae sample")
        self.assertEqual(O._plain("ZOÉ SAMPLÉ"), "zoe sample")

    def test_curly_on_indeed_matches_straight_in_appstream(self):
        page = _Page(["Someone Else", "Da’Nae Sample"])
        hit, shown = O._pick_candidate(page, "Da'Nae Sample")
        self.assertIsNotNone(hit)

    def test_no_apostrophe_on_indeed(self):
        page = _Page(["JLynn Test-Person"])
        hit, _ = O._pick_candidate(page, "J'Lynn Test-Person")
        self.assertIsNotNone(hit)

    def test_other_person_still_not_matched(self):
        page = _Page(["Maria Sample"])
        hit, _ = O._pick_candidate(page, "Da'Nae Sample")
        self.assertIsNone(hit)


if __name__ == "__main__":
    unittest.main()
