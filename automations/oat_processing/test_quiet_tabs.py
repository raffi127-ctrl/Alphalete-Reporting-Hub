"""Reading a resume must not bring Lucy's Chrome onto the screen (Megan
2026-12-30: "Carlos' resumes are taking over the screen- we need it fully in the
background") -- and must not cost a number when Indeed refuses the quiet tab."""
import unittest
from unittest import mock

from automations.oat_processing import run as R
from automations.oat_processing import test_picture_resume as TP

GOOD = ("Pat Sample Fort Worth, TX (817) 555-0142 pat@example.com "
        "Work experience Education Skills ") * 4
CHECK = "Just a moment... Verify you are human"


class _Clicked(TP._Panel):
    clicks = 0

    def expect_page(self, **k):
        self.clicks += 1
        return super().expect_page(**k)


def _run(quiet_tab, click_tab, on=True):
    panel = _Clicked(click_tab)
    with mock.patch.object(R, "QUIET_TABS", on), \
         mock.patch.object(R, "_open_quiet", return_value=quiet_tab) as opened, \
         mock.patch.object(TP, "_Panel", lambda _t: panel):
        out, _seen, walled = TP._read(click_tab, [""])
    return out, panel.clicks, opened.call_count, walled


class QuietTabs(unittest.TestCase):
    def test_a_quiet_read_never_clicks(self):
        out, clicks, opened, _w = _run(TP._Tab("r", GOOD), TP._Tab("r", GOOD))
        self.assertEqual(R._digits(out[0]), "8175550142")
        self.assertEqual((clicks, opened), (0, 1))

    def test_indeeds_check_falls_back_to_the_click(self):
        quiet = TP._Tab("Just a moment...", CHECK)
        out, clicks, _o, walled = _run(quiet, TP._Tab("r", GOOD))
        self.assertEqual(R._digits(out[0]), "8175550142")
        self.assertEqual(clicks, 1)
        self.assertTrue(quiet.closed)
        self.assertFalse(walled)

    def test_no_quiet_tab_still_reads(self):
        out, clicks, _o, _w = _run(None, TP._Tab("r", GOOD))
        self.assertEqual(R._digits(out[0]), "8175550142")
        self.assertEqual(clicks, 1)

    def test_off_by_default(self):
        self.assertFalse(R.QUIET_TABS)
        _out, clicks, opened, _w = _run(None, TP._Tab("r", GOOD), on=False)
        self.assertEqual((clicks, opened), (1, 0))

    def test_a_page_for_a_person_really_comes_forward(self):
        pg = mock.MagicMock()
        with mock.patch.object(R, "QUIET_TABS", True):
            R._bring_front(pg)
            pg.bring_to_front.assert_not_called()
            R._bring_front(pg, for_person=True)
            pg.bring_to_front.assert_called_once()


if __name__ == "__main__":
    unittest.main()
