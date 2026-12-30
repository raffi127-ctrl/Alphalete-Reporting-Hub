"""Dim photos must come out brighter, never darker, and never blown out.

    python -m unittest automations.brand_audit.test_photo_brighten
"""
import unittest

import numpy as np
from PIL import Image

from automations.brand_audit import photo_edit


def _lum(img):
    return float(np.asarray(img.convert("L"), dtype=np.float32).mean())


def _ramp(top):
    """A smooth gray ramp from 0 to `top`, so auto-levels has a real range."""
    row = np.linspace(0, top, 256).astype("uint8")
    return Image.fromarray(np.repeat(np.tile(row, (64, 1))[..., None], 3, axis=2))


class TestBrighten(unittest.TestCase):
    def test_lift_brightens_midtones(self):
        g = Image.new("RGB", (4, 4), (80, 80, 80))
        self.assertGreater(photo_edit._shadow_lift(g, 0.92).getpixel((0, 0))[0], 80)

    def test_lift_keeps_black_and_white(self):
        for v in (0, 255):
            g = Image.new("RGB", (4, 4), (v, v, v))
            self.assertEqual(photo_edit._shadow_lift(g, 0.84).getpixel((0, 0)), (v, v, v))

    def test_darker_photo_gets_lifted_more(self):
        g = Image.new("RGB", (4, 4), (60, 60, 60))
        mild = photo_edit._shadow_lift(g, 0.95).getpixel((0, 0))[0]
        strong = photo_edit._shadow_lift(g, 0.84).getpixel((0, 0))[0]
        self.assertGreater(strong, mild)

    def test_enhance_brightens_a_dim_photo(self):
        # one white strip pins the bright end, so only the lift can brighten it
        dim = _ramp(120)
        dim.paste((255, 255, 255), (0, 0, 256, 2))
        self.assertGreater(_lum(photo_edit.enhance(dim)), _lum(dim))


if __name__ == "__main__":
    unittest.main()
