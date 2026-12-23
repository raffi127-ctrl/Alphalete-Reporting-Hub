import unittest

from automations.shared import box_borders as B

T = {"style": "SOLID_THICK"}
ALL = {s: T for s in B.SIDES}


def cell(v="", borders=None):
    return {"formattedValue": v, "effectiveFormat": {"borders": borders or {}}}


def tab(*bare):
    """Rep header + 3 owners x 2 columns; owners in `bare` have no borders."""
    rows = [{"values": [cell("ABP %", ALL), cell("Wed", ALL)]},
            {"values": [cell("Rep", ALL), cell("%", ALL)]}]
    for i, n in enumerate(("Ann", "Bob", "Cy")):
        b = None if i in bare else ALL
        rows.append({"values": [cell(n, b), cell("", b)]})
    return rows + [{"values": [cell(), cell()]}, {"values": [cell("notes"), cell("x")]}]


class BoxBorders(unittest.TestCase):
    def test_complete_box_needs_nothing(self):
        self.assertEqual(B.missing(tab()), [])

    def test_new_last_row_is_completed_even_when_blank(self):
        gaps = B.missing(tab(2))
        self.assertIn(("bottom", "SOLID_THICK", 4, 4, 0), gaps)
        self.assertIn(("right", "SOLID_THICK", 4, 4, 1), gaps)
        # its top edge is the previous row's bottom edge: already drawn
        self.assertNotIn("top", {g[0] for g in gaps})

    def test_nothing_outside_the_box(self):
        self.assertTrue(all(2 <= g[2] <= g[3] <= 4 for g in B.missing(tab(1, 2))))

    def test_box_without_borders_is_left_alone(self):
        self.assertEqual(B.missing([
            {"values": [cell("Rep")]}, {"values": [cell("Ann")]}]), [])

    def test_two_new_rows_get_the_line_between_them(self):
        reqs = B.requests(7, B.missing(tab(1, 2)))
        self.assertTrue(any("innerHorizontal" in r["updateBorders"] for r in reqs))

    def test_looks_never_fail_the_report(self):
        self.assertEqual(B.tidy_safe(type("W", (), {"title": "x"})(),
                                     logfn=lambda *_: None), 0)


if __name__ == "__main__":
    unittest.main()
