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


class WhoIsCounted(unittest.TestCase):
    def test_a_blank_location_still_counts(self):
        # Keiri Diaz, 11/30: Owner submitted, Location blank -> was left out,
        # so the text said 31 Spectrum where the sheet has 32.
        self.assertTrue(sn.included({"Final Status": "Owner submitted",
                                     "Location": ""}))

    def test_quit_and_blank_status_stay_out(self):
        self.assertFalse(sn.included({"Final Status": "Quit during CR",
                                      "Location": "McKinney"}))
        self.assertFalse(sn.included({"Final Status": "", "Location": "Plano"}))


class Caption(unittest.TestCase):
    def test_megans_shape_with_both_campaigns(self):
        # Megan 2026-11-30, her exact copy: X/Y per campaign, Spectrum first.
        G = sn.GROUPS
        # The ⚠️ line is out of EVERYONE ("47/53 ... so it shows a total").
        made = [(G[0], "Spectrum", 11, None), (G[0], "AT&T", 5, None),
                (G[1], sn.BOTH, 6, None), (G[2], sn.BOTH, 37, None)]
        self.assertEqual(
            sn.caption(made, campaigns=["AT&T", "Spectrum"],
                       totals={"Spectrum": 30, "AT&T": 23}),
            "OBCL update\n"
            "✅ 11/30 owner submitted For Spectrum\n"
            "✅ 5/23 owner submitted For At&t\n"
            "➡️ 6 New Lucy Owner Submitted\n"
            "⚠️ 37/53 waiting on BG / still missing checks")

    def test_waiting_total_without_totals_is_everyone_drawn(self):
        G = sn.GROUPS
        made = [(G[0], "AT&T", 4, None), (G[2], sn.BOTH, 9, None)]
        self.assertIn("⚠️ 9/13 waiting on BG", sn.caption(made))

    def test_a_spectrum_class_with_nobody_submitted_still_says_zero(self):
        made = [(sn.GROUPS[0], "AT&T", 3, None),
                (sn.GROUPS[2], sn.BOTH, 9, None)]
        cap = sn.caption(made, campaigns=["AT&T", "Spectrum"],
                         totals={"AT&T": 5, "Spectrum": 7})
        self.assertIn("✅ 0/7 owner submitted For Spectrum", cap)

    def test_an_att_only_week_says_nothing_about_spectrum(self):
        cap = sn.caption([(sn.GROUPS[0], "AT&T", 3, None)],
                         totals={"AT&T": 4})
        self.assertNotIn("Spectrum", cap)
        self.assertIn("✅ 3/4 owner submitted For At&t", cap)


class Campaign(unittest.TestCase):
    def test_blank_campaign_is_att(self):
        self.assertEqual(sn.campaign_of(_rec("A", "")), "AT&T")
        self.assertEqual(sn.campaign_of({}), "AT&T")       # pre-11/30 tabs
        self.assertEqual(sn.campaign_of(_rec("A", "Spectrum")), "Spectrum")

    def test_each_campaign_shows_only_its_own_boxes(self):
        att, spec = sn.columns_for("AT&T"), sn.columns_for("Spectrum")
        for c in ("Onboarding Quizzes", "UID Request"):
            self.assertIn(c, att)
            self.assertNotIn(c, spec)
        # One merged column, both campaigns (Megan 2026-11-30: "Digi docs and
        # 4B are the same thing").
        self.assertIn("Digi Docs", att)
        self.assertIn("Digi Docs", spec)
        for c in ("ID Uploaded", "BG Report Uploaded",
                  "Privacy Notice Signed", "Phone Verify", "Email Verify",
                  "Charter D2D Course", "Data Security Course"):
            self.assertIn(c, spec)
            self.assertNotIn(c, att)
        self.assertEqual(att, sn.COLUMNS)          # AT&T picture unchanged
        # Boxes start at Digi Docs (by label: OV BG Status, a text column,
        # sits before them since 2026-12-03).
        for c in (spec[spec.index("Digi Docs"):]
                  + att[att.index("Digi Docs"):]):
            self.assertIn(c, sn.CHECKBOXES)


class Pictures(unittest.TestCase):
    def test_four_pictures_one_per_line_of_the_text(self):
        # Megan 2026-11-30: "4 images (1 for each outline)".
        recs = [_rec("Ann", "AT&T", "TRUE"), _rec("Bo", "Spectrum", "TRUE"),
                _rec("Cy", "Spectrum"), _rec("Di", ""),
                _rec("Ed", "Spectrum", "TRUE")]
        drawn, stacked = [], []

        def fake(rows, title, out, columns=None):
            drawn.append((title.split("  ·")[0], [r["Name"]["v"] for r in rows],
                          columns))
            return Path(out)

        with mock.patch.object(sn, "render", side_effect=fake), \
                mock.patch.object(sn, "_stack",
                                  side_effect=lambda parts, out:
                                  stacked.append(len(parts)) or out), \
                mock.patch.object(Path, "rename", lambda self, t: Path(t)):
            made = sn.draw_set(recs, "11/30/2026", "stamp", "7:00 PM",
                               lucy_new=["Ed X"])
        self.assertEqual([(g, c, n) for g, c, n, _ in made], [
            (sn.GROUPS[0], "Spectrum", 2), (sn.GROUPS[0], "AT&T", 1),
            (sn.GROUPS[1], sn.BOTH, 1), (sn.GROUPS[2], sn.BOTH, 2)])
        # Spectrum's table drawn with Spectrum's boxes, AT&T's with AT&T's
        self.assertEqual(drawn[0][2], sn.SPECTRUM_COLUMNS)
        self.assertEqual(drawn[1][2], sn.COLUMNS)
        # the waiting picture is two tables (Cy on Spectrum, Di on AT&T) stacked
        self.assertEqual(stacked, [2])
        self.assertEqual(len({str(p) for *_, p in made}), 4)


if __name__ == "__main__":
    unittest.main()
