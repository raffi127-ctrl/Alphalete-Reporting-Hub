"""The OBCL picture groups by classroom and tints the names to match the sheet
(Megan 2026-09-28).

    python -m pytest automations/obcl_ov_sweep/test_snapshot_classroom.py -q
"""
import unittest

from automations.obcl_ov_sweep import snapshot as sn


def _rec(name, classroom):
    r = {c: {"v": "", "bg": None} for c in sn.COLUMNS}
    r["Name"] = {"v": name, "bg": None}
    r["Classroom"] = {"v": classroom, "bg": None}
    r["Start Time"] = {"v": "1:00", "bg": None}
    return r


class Grouping(unittest.TestCase):
    def test_rows_sort_into_classroom_groups(self):
        recs = [_rec("A", "Willie"), _rec("B", "Aimee"), _rec("C", "Willie"),
                _rec("D", "JD")]
        recs.sort(key=lambda x: (sn.classroom_key(x["Classroom"]["v"]),
                                 sn._start_key(x["Start Time"]["v"]),
                                 x["Name"]["v"].lower()))
        self.assertEqual([r["Classroom"]["v"] for r in recs],
                         ["Aimee", "JD", "Willie", "Willie"])

    def test_no_classroom_yet_sorts_last_not_first(self):
        keys = [sn.classroom_key(""), sn.classroom_key("Aimee")]
        self.assertEqual(sorted(keys), [keys[1], keys[0]])


class Colours(unittest.TestCase):
    """Megan 2026-11-30: "our text should match the colors on the OBCL as
    well for everything even the classroom trainer names"."""

    def test_chips_are_the_sheets_sampled_pixels(self):
        self.assertEqual(sn.classroom_chip("Willie"),
                         ((17, 115, 75), (255, 255, 255)))
        self.assertEqual(sn.classroom_chip("marchetti"),
                         ((10, 83, 168), (191, 224, 246)))
        self.assertEqual(sn.classroom_fill("Tiffani"), (247, 26, 155))

    def test_every_classroom_on_the_dropdown_has_a_chip(self):
        # The 11.30 tab's Classroom dropdown list, plus Raf on a row.
        for room in ("Al", "Bas", "Tiffani", "Drew", "JD", "MJ", "Safiya",
                     "Willie", "Marchetti", "Raf"):
            self.assertIsNotNone(sn.classroom_chip(room), room)

    def test_unknown_classroom_draws_plain(self):
        self.assertIsNone(sn.classroom_chip("Someone New"))
        self.assertIsNone(sn.classroom_fill("Someone New"))


class Drawn(unittest.TestCase):
    """Render one row and read the pixels back."""

    def _draw(self, cells, cols=None):
        import tempfile
        from pathlib import Path
        from PIL import Image
        cols = cols or ["Name", "Classroom", "UID Request", "Digi Docs",
                        "Headshot Photo"]
        r = {c: {"v": "", "bg": None, "fg": None} for c in sn.READ}
        r.update(cells)
        out = Path(tempfile.mkdtemp()) / "t.png"
        sn.render([r], "t", out, columns=cols)
        im = Image.open(out).convert("RGB")
        return im, im.getcolors(im.width * im.height)

    def _has(self, colours, rgb):
        return any(c == rgb for _, c in colours)

    def test_name_uses_the_sheets_own_text_colour(self):
        _, colours = self._draw({"Name": {"v": "Amar", "bg": (1, 1, 1),
                                          "fg": (1, 0, 1)}})
        self.assertTrue(self._has(colours, (255, 0, 255)))   # magenta

    def test_rq_is_green_text_not_an_empty_box(self):
        green = (0.22, 0.463, 0.114)
        _, colours = self._draw({"UID Request": {
            "v": "RQ", "bg": (0.851, 0.918, 0.827), "fg": green}})
        self.assertTrue(self._has(colours, sn._rgb(green)))

    def test_open_box_is_drawn_in_the_sheets_red(self):
        _, colours = self._draw({"Digi Docs": {
            "v": "FALSE", "bg": (1, 1, 1), "fg": (0.8, 0, 0)}})
        self.assertTrue(self._has(colours, (204, 0, 0)))

    def test_greyed_out_box_draws_no_box(self):
        grey = (0.4, 0.4, 0.4)
        im, _ = self._draw({"Headshot Photo": {"v": "TRUE", "bg": grey,
                                                "fg": grey}},
                           cols=["Headshot Photo"])
        # The one data cell, inside its border: grey and nothing else -- the
        # sheet hides the box there (no white tick), so the picture does too.
        cell = im.crop((3, im.height - 37, im.width - 3, im.height - 3))
        self.assertEqual({c for _, c in cell.getcolors()},
                         {sn._rgb(grey)})

    def test_classroom_chip_text_colour(self):
        _, colours = self._draw({"Classroom": {"v": "Marchetti", "bg": None,
                                               "fg": None}})
        self.assertTrue(self._has(colours, (10, 83, 168)))


if __name__ == "__main__":
    unittest.main()
