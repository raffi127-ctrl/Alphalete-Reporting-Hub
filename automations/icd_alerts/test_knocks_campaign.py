"""An office's knocks can be read under another campaign than its sales.

    python -m unittest automations.icd_alerts.test_knocks_campaign
"""
import inspect
import unittest

from automations.icd_alerts import config as C, ov_read, run


class KnocksCampaign(unittest.TestCase):
    def test_only_nigel_is_read_under_quantum(self):
        self.assertEqual(C.knocks_campaign({"office_key": "nigel", "campaign": "att"}), "quantum")
        self.assertEqual(C.CAMPAIGN_IDS["quantum"], "7")
        self.assertEqual(C.CAMPAIGN_IDS["nds_oof"], C.CAMPAIGN_IDS["nds"])
        for camp in ("att", "nds", "b2b_att", "b2b_box"):
            self.assertEqual(C.knocks_campaign({"office_key": "kash", "campaign": camp}), camp)
        self.assertEqual(C.knocks_campaign({}), "att")
        self.assertEqual(C.knocks_campaign(None), "att")

    def test_the_knocks_read_uses_it_and_sales_do_not(self):
        self.assertIn("C.knocks_campaign(rec)", inspect.getsource(run.cmd_knocks))
        self.assertFalse(C.wireless_lines_wanted({"office_key": "nigel", "campaign": "att"}))

    def test_plain_att_is_never_picked_for_oof(self):
        words = ov_read._CLIENT_WORDS["nds_oof"]
        self.assertFalse(any(w in "res at&t" for w in words))
        self.assertTrue(any(w in "res at&t oof" for w in words))

    def test_quantum_never_picks_plain_att(self):
        words = ov_read._CLIENT_WORDS["quantum"]
        self.assertFalse(any(w in "res at&t" for w in words))
        self.assertTrue(any(w in "res-att-quantum fiber" for w in words))
        self.assertIn("res-att-quantum fiber", ov_read._CLIENT_NAMES["quantum"])


if __name__ == "__main__":
    unittest.main()
