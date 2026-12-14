"""_find_plus against a drawn page: no browser, no Tableau.

Run: python -m unittest automations.shared.test_b2b_sales_summary_plus
"""
import io
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from automations.shared import b2b_sales_summary as B

BOX = {"x": 0, "y": 38, "width": 1408, "height": 606}
PLUS = (54, 398)           # inside the viz box


class FakePage:
    """The '+' paints only with the pointer near it; the table can repaint."""

    def __init__(self, repaint_at_ms=None, plus=True, plus_after_ms=0):
        self.mouse, self.pos, self.ms = self, (0, 0), 0
        self.repaint_at_ms, self.plus = repaint_at_ms, plus
        self.plus_after_ms = plus_after_ms

    def move(self, x, y):
        self.pos = (x - BOX["x"], y - BOX["y"])

    def wait_for_timeout(self, ms):
        self.ms += ms

    def screenshot(self, clip=None, path=None):
        im = Image.new("L", (1408, 700), 255)
        d = ImageDraw.Draw(im)
        if self.repaint_at_ms is not None and self.ms >= self.repaint_at_ms:
            d.rectangle((100, 345, 235, 520), fill=90)
        near = abs(self.pos[0] - PLUS[0]) < 12 and abs(self.pos[1] - PLUS[1]) < 12
        if self.plus and near and self.ms >= self.plus_after_ms:
            x, y = PLUS[0], PLUS[1] + BOX["y"]
            d.line((x - 4, y, x + 4, y), fill=60)
            d.line((x, y - 4, x, y + 4), fill=60)
        c = clip
        im = im.crop((c["x"], c["y"], c["x"] + c["width"], c["y"] + c["height"]))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()


class FindPlus(unittest.TestCase):
    def found(self, page):
        with mock.patch.object(B, "_save_miss") as miss:
            got = B._find_plus(page, BOX, verbose=False)
        return got, miss.called

    def assertOnPlus(self, got):
        self.assertIsNotNone(got)
        self.assertLess(abs(got[0] - PLUS[0]), 3)
        self.assertLess(abs(got[1] - (PLUS[1] + BOX["y"])), 3)

    def test_still_table(self):
        got, miss = self.found(FakePage())
        self.assertOnPlus(got)
        self.assertFalse(miss)

    def test_table_repaints_mid_scan(self):
        got, _ = self.found(FakePage(repaint_at_ms=5_000))
        self.assertOnPlus(got)

    def test_plus_only_answers_on_a_later_pass(self):
        got, _ = self.found(FakePage(plus_after_ms=40_000))
        self.assertOnPlus(got)

    def test_no_plus_keeps_a_picture(self):
        got, miss = self.found(FakePage(plus=False))
        self.assertIsNone(got)
        self.assertTrue(miss)


if __name__ == "__main__":
    unittest.main()
