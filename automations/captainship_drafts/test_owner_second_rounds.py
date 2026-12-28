import datetime as dt
import os
import unittest
from unittest import mock

from automations.captainship_drafts import config
from automations.captainship_drafts import owner_second_rounds as C

DAYS = [dt.date(2026, 12, 21), dt.date(2026, 12, 26)]
low = str.lower


def office(owner, *held):
    return {"owner": owner, "held": [list(h) for h in held]}


class Offices(unittest.TestCase):
    def test_ownerville_list_beats_the_old_mapping(self):
        got = C.offices_of(["Vince", "Kash", "Luke"], [["24332", "VINCE"]],
                           [{"sheet_tab": "Vince", "office_id": "24290"},
                            {"sheet_tab": "Kash", "office_id": 22177}], low)
        self.assertEqual(got, {"Vince": ["24332"], "Kash": ["22177"], "Luke": []})


class Rows(unittest.TestCase):
    def test_ranked_by_done_then_unseen_owners_as_dashes(self):
        raw = {"1": office("Ann", ("Ann", True, "09:00"), ("Bo", False, "13:00")),
               "2": office("Cy", *[("Cy", True, "10:00")] * 3),
               "3": office("Di"), "4": {"error": "Not authorized for office 4."}}
        got = C.rows(["Ann", "Cy", "Di", "Ed", "Flo"],
                     {"Ann": ["1"], "Cy": ["2"], "Di": ["3"], "Ed": ["4"], "Flo": []}, raw, low)
        self.assertEqual([r[:3] for r in got], [["Cy", 3, 3], ["Ann", 1, 2], ["Di", 0, 0],
                                                ["Ed", None, None], ["Flo", None, None]])


class Picture(unittest.TestCase):
    def setUp(self):
        C._cache.clear()

    def _png(self, raw, offices):
        with mock.patch.object(C, "roster", return_value=list(offices)), \
                mock.patch.object(C, "_read", return_value=(offices, raw, low)) as read, \
                mock.patch("automations.lucy_recordings_sheet.owner_threads.render_png",
                           side_effect=lambda h, out, width: out) as draw:
            got = C.captain_png(config.BY_KEY["wayne"], dt.date(2026, 12, 27), "x",
                                logfn=lambda *_: None)
            C.captain_png(config.BY_KEY["wayne"], dt.date(2026, 12, 27), "x",
                          logfn=lambda *_: None)
        self.assertEqual(read.call_count, 1)        # one pull, many captains
        return got, draw

    def test_only_this_captainship_under_its_own_title(self):
        got, draw = self._png({"1": office("Ann", ("Ann", True, "09:00"))}, {"Ann": ["1"]})
        self.assertTrue(str(got).endswith("wayne_owner_second_rounds.png"))
        self.assertIn("Wayne&#x27;s Captainship", draw.call_args[0][0])

    def test_nobody_visible_is_no_picture(self):
        self.assertIsNone(self._png({}, {"Luke": []})[0])

    def test_a_failed_read_raises(self):
        with self.assertRaises(RuntimeError):
            self._png({"1": {"error": "timeout"}}, {"Ann": ["1"]})

    def test_a_dead_ownerville_is_tried_twice_for_the_whole_run(self):
        with mock.patch.object(C, "_read", side_effect=OSError("down")) as read:
            for _ in range(5):
                with self.assertRaises(RuntimeError):
                    C._read_once(DAYS, "wayne")
        self.assertEqual(read.call_count, 2)


class Live(unittest.TestCase):
    def test_last_section_of_every_captains_email_every_day(self):
        with mock.patch.dict(os.environ, {config.PREVIEW_ENV: ""}):
            for c in config.CAPTAINS:
                for d in range(28, 31):
                    kinds = [k for _h, k in c.body_sections_on(dt.date(2026, 12, d))]
                    self.assertEqual(kinds[-1], "owner_second_rounds", c.key)


if __name__ == "__main__":
    unittest.main()
