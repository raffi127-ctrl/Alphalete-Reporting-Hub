"""The NDS activation boxes say the window Tableau really gives (Eve 2026-12-09).

Colten asked for "0-30 and 90 day"; NDS's Tableau only has 10-19 / 20-29 /
30-60. The mail carries 20-29 and 30-60 under THOSE names: if a number ever
doesn't match what they see, it must not look like we relabeled the data.
"""
import unittest

from automations.captainship_drafts import config


class NdsActivationLabels(unittest.TestCase):
    def test_mail_carries_20_29_and_30_60_only(self):
        kinds = [k for k in config.SECTION_KINDS["nds"] if k.startswith("box:nds-act-")]
        self.assertEqual(kinds, ["box:nds-act-20-29", "box:nds-act-30-60"])

    def test_names_are_the_real_windows(self):
        _, items = config._INTRO["nds"]
        act = [i for i in items if "Activation" in i]
        self.assertEqual(len(act), 2)
        self.assertIn("20-29 Days", act[0])
        self.assertIn("30-60 Days", act[1])
        titles = [b.title for b in config._nds_boxes("Khalil")]
        self.assertEqual(titles, ["ACTIVATION RATE, 20-29 DAYS (NEW/PORT)",
                                  "ACTIVATION RATE, 30-60 DAYS (NEW/PORT)"])
        for text in act + titles:
            for wrong in ("0-30", "60 Day ", "90"):
                self.assertNotIn(wrong, text.replace("30-60", "").replace("20-29", ""))


if __name__ == "__main__":
    unittest.main()
