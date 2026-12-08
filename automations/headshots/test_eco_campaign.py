"""An office computer uploads a headshot under the OBCL's campaign only.

    python -m unittest automations.headshots.test_eco_campaign

WHY (2026-12-07, Aimar Welsh). Raf's computer was handed a name and nothing
else, so it walked RES-AT&T first -- and Aimar, a Spectrum rep, also has an
AT&T profile. His photo went there; his Charter profile stayed empty. Lucy 3's
own uploads already read the OBCL's campaign (ov_upload._obcl_campaign); the
job now carries it to the office computer, through the relay. Mocked
throughout: no relay, no browser, no OwnerVille, no Sheet.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.headshots import eco
from automations.headshots import run as R

CHARTER = "Charter Communications D2D - SCI"
RAF = SimpleNamespace(key="raf", eco_key="raf", mode="live", channel="C1",
                      sheet_log=True)
OMAR = SimpleNamespace(key="omar", eco_key="omar", mode="live", channel="C2",
                       sheet_log=False)


class LucySends(unittest.TestCase):
    def test_raf_job_carries_the_obcl_campaign(self):
        with mock.patch("automations.headshots.ov_upload._obcl_campaign",
                        return_value=[CHARTER]):
            self.assertEqual(R._eco_campaign(RAF, "Enriqueta Antuna"), CHARTER)

    def test_not_on_the_obcl_sends_nothing(self):
        with mock.patch("automations.headshots.ov_upload._obcl_campaign",
                        return_value=None):
            self.assertEqual(R._eco_campaign(RAF, "Nobody Here"), "")

    def test_an_office_without_our_obcl_sends_nothing(self):
        with mock.patch("automations.headshots.ov_upload._obcl_campaign",
                        return_value=[CHARTER]) as look:
            self.assertEqual(R._eco_campaign(OMAR, "Calvin Kilgore"), "")
        look.assert_not_called()

    def test_a_failed_read_never_blocks_the_hand_over(self):
        with mock.patch("automations.headshots.ov_upload._obcl_campaign",
                        side_effect=RuntimeError("sheets down")):
            self.assertEqual(R._eco_campaign(RAF, "Enriqueta Antuna"), "")

    def test_hand_over_passes_it_to_the_relay(self):
        with mock.patch("automations.headshots.ov_upload._obcl_campaign",
                        return_value=[CHARTER]), \
                mock.patch.object(eco, "enqueue", return_value="j1") as enq, \
                mock.patch.object(R, "_save_state"):
            R._eco_handoff_note(RAF, "Enriqueta Antuna", Path("x.png"), "1.2",
                                {}, "k", {})
        self.assertEqual(enq.call_args.kwargs["campaign"], CHARTER)

    def test_enqueue_puts_it_in_the_call(self):
        with mock.patch.object(eco, "_call", return_value={"job_id": "j"}) as c, \
                mock.patch.object(Path, "read_bytes", return_value=b"png"):
            eco.enqueue("raf", "Enriqueta Antuna", Path("x.png"), mode="live",
                        campaign=CHARTER)
        self.assertEqual(c.call_args.args[0]["headshot_enqueue"]["campaign"],
                         CHARTER)


class OfficeComputerUses(unittest.TestCase):
    """headshot_jobs._work hands the campaign to the uploader as the ONLY
    place to look; no campaign = the old walk (campaigns=None)."""

    def work(self, job):
        from automations.headshots import ov_upload
        from automations.icd_alerts import headshot_jobs as H
        from automations.icd_alerts import ov_read
        from automations.shared import ownerville_knocks as K
        page = mock.MagicMock()
        ctx = mock.MagicMock(pages=[page])
        pw = mock.MagicMock()
        pw.__enter__.return_value = mock.MagicMock()
        with mock.patch("patchright.sync_api.sync_playwright", return_value=pw), \
                mock.patch.object(H.C, "ownerville_creds"), \
                mock.patch.object(ov_read, "_context", return_value=ctx), \
                mock.patch.object(K, "capture_rqst", return_value="tok"), \
                mock.patch.object(K, "pin_campaign"), \
                mock.patch.object(ov_upload, "upload_on_page",
                                  return_value={"status": "uploaded"}) as up:
            H._work([dict(job_id="j", mode="live", png_b64="", **job)],
                    log=lambda *_: None)
        return up.call_args.kwargs["campaigns"]

    def test_campaign_from_the_job_pins_the_search(self):
        self.assertEqual(self.work({"name": "Enriqueta Antuna",
                                    "campaign": CHARTER}), [CHARTER])

    def test_no_campaign_keeps_the_old_walk(self):
        self.assertIsNone(self.work({"name": "Calvin Kilgore"}))
        self.assertIsNone(self.work({"name": "Calvin Kilgore", "campaign": " "}))


class RelayCarriesIt(unittest.TestCase):
    """The relay is pasted into Apps Script by hand; check the text."""
    GS = (Path(__file__).resolve().parents[2] / "resources"
          / "icd-alerts-relay.gs").read_text(encoding="utf-8")

    def test_column_stored_and_handed_out(self):
        self.assertIn("'Replace', 'Campaign']", self.GS)
        self.assertIn("CAMPAIGN: 14", self.GS)
        self.assertRegex(self.GS, r"String\(j\.campaign \|\| ''\)\.trim\(\)\]\);")
        self.assertRegex(self.GS, r"campaign: String\(r\[HS\.CAMPAIGN\] \|\| ''\)")

    def test_head_and_row_agree(self):
        head = re.search(r"var HS_HEAD = \[(.*?)\];", self.GS, re.S).group(1)
        self.assertEqual(len(re.findall(r"'[^']*'", head)), 15)


if __name__ == "__main__":
    unittest.main()
