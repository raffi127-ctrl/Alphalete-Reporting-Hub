"""Ongoing Cancel counts new internet only, upgrades out (Dylan 2026-12-13)."""
import os
import unittest
from pathlib import Path
from unittest import mock

from automations.office_metrics import offices
from automations.ongoing_cancel import pull
from automations.rc_contact_sync_raf import cancel_rates


class NewInternetOnly(unittest.TestCase):
    def test_the_download_asks_for_new_internet(self):
        for view in (pull.VIEW_URL, offices.ALL_OFFICE_CANCEL_VIEW):
            with mock.patch.object(pull, "VIEW_URL", view), \
                    mock.patch.object(pull, "download_crosstab_patchright") as dl:
                pull.fetch_crosstab(Path("x.csv"))
            self.assertEqual(dl.call_args[0][0],
                             view + "&" + pull.NEW_INTERNET_FILTER)

    def test_filter_is_added_once_and_only_to_this_workbook(self):
        once = pull.new_internet_only(offices.ALL_OFFICE_CANCEL_VIEW)
        self.assertEqual(pull.new_internet_only(once), once)
        b2b = "https://x/#/site/sci/views/ATTTRACKER-B2B/B2BCancelRates?:iid=1"
        self.assertEqual(pull.new_internet_only(b2b), b2b)

    def test_every_office_is_new_internet_only(self):
        # Oren's too since 2026-12-21 (Raf + Dylan, #omnia-sales).
        asked = {}
        for o in offices.OFFICES.values():
            with mock.patch.dict(os.environ, {"ONGOING_CANCEL_SLICE_OWNER": o.owner}), \
                    mock.patch.object(pull, "VIEW_URL", offices.ALL_OFFICE_CANCEL_VIEW), \
                    mock.patch.object(pull, "download_crosstab_patchright") as dl:
                pull.fetch_crosstab(Path("x.csv"))
            asked[o.key] = pull.NEW_INTERNET_FILTER in dl.call_args[0][0]
        self.assertEqual([k for k, new_only in asked.items() if not new_only], [])

    def _wrap_up_map(self, full_fails=False):
        def fetch(with_upgrades=None):
            if with_upgrades and full_fails:
                raise RuntimeError("tableau")
            return "full" if with_upgrades else "new"

        def parse(which, days=7):
            rate = {"full": "10.8%", "new": "12.2%"}[which]
            return {"days": ["d"], "rows": [
                {"owner": "Oren Shezaf", "rep": "REP ONE", "per_day": {"d": (rate, "")}},
                {"owner": "Cyrus Wade", "rep": "REP TWO", "per_day": {"d": (rate, "")}}]}
        # The keep-upgrades path, on an office put back on the list.
        with mock.patch.dict(os.environ), \
                mock.patch.object(pull, "KEEP_UPGRADES_OWNERS", ("Oren Shezaf",)), \
                mock.patch.object(pull, "fetch_crosstab", fetch), \
                mock.patch.object(pull, "parse", parse):
            return cancel_rates.fetch_map(log=lambda *_: None, every_office=True)

    def test_wrap_up_rates_match_each_offices_report(self):
        self.assertEqual(self._wrap_up_map(), {"Rep One": "10.8%", "Rep Two": "12.2%"})

    def test_wrap_up_leaves_oren_out_if_his_pull_fails(self):
        self.assertEqual(self._wrap_up_map(full_fails=True), {"Rep Two": "12.2%"})


if __name__ == "__main__":
    unittest.main()
