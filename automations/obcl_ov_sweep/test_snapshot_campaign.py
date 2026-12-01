"""Two campaigns on one OBCL: the hourly text counts owner submits per
campaign, and each picture shows only its campaign's boxes (Megan 2026-11-30).

    python -m pytest automations/obcl_ov_sweep/test_snapshot_campaign.py -q
"""
import unittest
from pathlib import Path
from unittest import mock

from automations.obcl_ov_sweep import snapshot as sn


def _rec(name, campaign, owner_submit="FALSE"):
    r = {c: {"v": "", "bg": None} for c in sn.READ}
    r["Name"] = {"v": name, "bg": None}
    r["Last Name"] = {"v": "X", "bg": None}
    r["Campaign"] = {"v": campaign, "bg": None}
    r["Owner Submit"] = {"v": owner_submit, "bg": None}
    return r


class Caption(unittest.TestCase):
    def test_megans_shape_with_both_campaigns(self):
        G = sn.GROUPS
        made = [(G[0], "AT&T", 11, None), (G[0], "Spectrum", 5, None),
                (G[1], "AT&T", 4, None), (G[1], "Spectrum", 2, None),
                (G[2], "AT&T", 40, None), (G[2], "Spectrum", 7, None)]
        self.assertEqual(
            sn.caption(made, campaigns=["AT&T", "Spectrum"]),
            "OBCL update\n"
            "✅ 11 owner submitted for AT&T\n"
            "✅ 5 owner submitted for Spectrum\n"
            "➡️ 6 New Lucy Owner Submitted\n"
            "⚠️ 47 waiting on BG / still missing checks")

    def test_a_spectrum_class_with_nobody_submitted_still_says_zero(self):
        made = [(sn.GROUPS[0], "AT&T", 3, None),
                (sn.GROUPS[2], "Spectrum", 9, None)]
        cap = sn.caption(made, campaigns=["AT&T", "Spectrum"])
        self.assertIn("✅ 0 owner submitted for Spectrum", cap)

    def test_an_att_only_week_says_nothing_about_spectrum(self):
        cap = sn.caption([(sn.GROUPS[0], "AT&T", 3, None)])
        self.assertNotIn("Spectrum", cap)


class Campaign(unittest.TestCase):
    def test_blank_campaign_is_att(self):
        self.assertEqual(sn.campaign_of(_rec("A", "")), "AT&T")
        self.assertEqual(sn.campaign_of({}), "AT&T")       # pre-11/30 tabs
        self.assertEqual(sn.campaign_of(_rec("A", "Spectrum")), "Spectrum")

    def test_each_campaign_shows_only_its_own_boxes(self):
        att, spec = sn.columns_for("AT&T"), sn.columns_for("Spectrum")
        for c in ("Digi Docs", "Onboarding Quizzes", "UID Request"):
            self.assertIn(c, att)
            self.assertNotIn(c, spec)
        for c in ("4B Compliance", "ID Uploaded", "BG Report Uploaded",
                  "Privacy Notice Signed", "Phone Verify", "Email Verify",
                  "Charter D2D Course", "Data Security Course"):
            self.assertIn(c, spec)
            self.assertNotIn(c, att)
        self.assertEqual(att, sn.COLUMNS)          # AT&T picture unchanged
        for c in spec[7:] + att[7:]:
            self.assertIn(c, sn.CHECKBOXES)


class Pictures(unittest.TestCase):
    def test_one_picture_per_group_and_campaign_with_its_own_columns(self):
        recs = [_rec("Ann", "AT&T", "TRUE"), _rec("Bo", "Spectrum", "TRUE"),
                _rec("Cy", "Spectrum"), _rec("Di", "")]
        drawn = []

        def fake(rows, title, out, columns=None):
            drawn.append((title.split("  ·")[0], [r["Name"]["v"] for r in rows],
                          columns))
            return Path(out)

        with mock.patch.object(sn, "render", side_effect=fake):
            made = sn.draw_set(recs, "11/30/2026", "stamp", "7:00 PM")
        self.assertEqual([(g, c, n) for g, c, n, _ in made], [
            (sn.GROUPS[0], "AT&T", 1), (sn.GROUPS[0], "Spectrum", 1),
            (sn.GROUPS[2], "AT&T", 1), (sn.GROUPS[2], "Spectrum", 1)])
        self.assertEqual(drawn[1][1], ["Bo"])
        self.assertEqual(drawn[1][2], sn.SPECTRUM_COLUMNS)
        self.assertEqual(drawn[2][1], ["Di"])           # blank = AT&T
        self.assertEqual(drawn[2][2], sn.COLUMNS)
        self.assertTrue(drawn[0][0].startswith("Owner Submitted — AT&T (1)"))


if __name__ == "__main__":
    unittest.main()
