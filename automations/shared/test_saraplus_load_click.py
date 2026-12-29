import unittest
from automations.shared import saraplus as S


class LoadRecordsPlaceholder(unittest.TestCase):
    def test_only_the_single_placeholder_row_needs_a_click(self):
        self.assertTrue(S.needs_load_click([["", "Clickto load records."]]))
        self.assertTrue(S.needs_load_click([["", "Click to load records.", ""]]))
        self.assertFalse(S.needs_load_click([]))
        self.assertFalse(S.needs_load_click([["", "History"], ["", "7_History", "10/27/26", "1"]]))
        self.assertFalse(S.needs_load_click([["", "6_Agent", "A REP", "3"]]))

    def test_a_click_that_never_loads_says_so(self):
        class Loc:
            def __init__(self, ok): self.ok = ok
            @property
            def first(self): return self
            def click(self, timeout=0):
                if not self.ok: raise RuntimeError("no such element")
        class Page:
            def locator(self, sel): return Loc(ok="tbody" in sel)
            def wait_for_timeout(self, ms): pass
            def evaluate(self, js, grid): return [["", "Clickto load records."]]
        rows = S._click_load_records(Page(), "#g", [["", "Clickto load records."]])
        self.assertTrue(S.needs_load_click(rows))
        self.assertIn("still the placeholder", S.LAST_LOAD_CLICK["note"])
        self.assertIn("no click via", S.LAST_LOAD_CLICK["note"])

    def test_a_click_that_loads_returns_the_rows(self):
        class Loc:
            @property
            def first(self): return self
            def click(self, timeout=0): pass
        class Page:
            n = 0
            def locator(self, sel): return Loc()
            def wait_for_timeout(self, ms): Page.n += 1
            def evaluate(self, js, grid):
                return [["", "6_Agent", "A REP", "3"]] if Page.n >= 2 else [["", "Clickto load records."]]
        rows = S._click_load_records(Page(), "#g", [["", "Clickto load records."]])
        self.assertEqual(rows[0][1], "6_Agent")
        self.assertIn("rows after click: 1", S.LAST_LOAD_CLICK["note"])


class _ButtonPage:
    """A grid whose placeholder button can be pressed; `loads_at` is the poll
    the rows arrive on, None = never."""
    def __init__(self, loads_at=None):
        self.loads_at, self.polls = loads_at, 0

    @property
    def first(self): return self
    def click(self, timeout=0): self.polls = 0
    def locator(self, sel): return self
    def wait_for_timeout(self, ms): self.polls += 1
    def evaluate(self, js, *grid):
        if not grid:
            return False                       # no postback ever comes back
        if self.loads_at and self.polls >= self.loads_at:
            return [["", "6_Agent", "A REP", "3"]]
        return [["", "Clickto load records."]]


class AButtonThatNeverAnswers(unittest.TestCase):
    """Sahil 2026-12-29: 45s on each of five grids put a read at the 300s
    limit, and the office went dark."""
    BLANK = [["", "Clickto load records."]]

    def test_only_the_first_press_on_a_page_waits_in_full(self):
        page = _ButtonPage()
        S._click_load_records(page, "#a", self.BLANK)
        self.assertEqual(page.polls, S.LOAD_POLLS_FULL)
        S._click_load_records(page, "#b", self.BLANK)
        self.assertEqual(page.polls, S.LOAD_POLLS_AFTER_SILENCE)

    def test_a_new_page_starts_over(self):
        S._click_load_records(_ButtonPage(), "#a", self.BLANK)
        page = _ButtonPage()
        S._click_load_records(page, "#a", self.BLANK)
        self.assertEqual(page.polls, S.LOAD_POLLS_FULL)

    def test_a_slow_grid_that_does_answer_is_still_read(self):
        """Omar's takes 20-30s."""
        rows = S._click_load_records(_ButtonPage(loads_at=20), "#a", self.BLANK)
        self.assertEqual(rows[0][1], "6_Agent")

    def test_an_answer_brings_the_full_wait_back(self):
        page = _ButtonPage()
        S._click_load_records(page, "#a", self.BLANK)
        page.loads_at = 3
        S._click_load_records(page, "#b", self.BLANK)
        page.loads_at = 20
        rows = S._click_load_records(page, "#c", self.BLANK)
        self.assertEqual(rows[0][1], "6_Agent")


if __name__ == "__main__":
    unittest.main()
