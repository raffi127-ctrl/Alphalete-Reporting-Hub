"""Crosstab parsing + per-office slicing: dedup by phone, product tags, dead
orders dropped, owner aliases, date window, and config wiring. Offline."""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import tempfile
import unittest

from automations.office_wrap_ups import config as C
from automations.office_wrap_ups import customers as CU

HDR = ["Rep", "sp.Order Date (copy)", "Customer Name", "sp.SPM Number",
       "spe.Account BAN", "Product Type (Broken Out)", "sp.Customer Phone",
       "Package", "spe.Install Date", "DTR Status", "Status Date",
       "Eligibility Reason", "Auto Bill Pay", "Tech Install", "Owner Name"]


def _row(rep, date, name, prod, phone, dtr, owner):
    d = {"Rep": rep, "sp.Order Date (copy)": date, "Customer Name": name,
         "Product Type (Broken Out)": prod, "sp.Customer Phone": phone,
         "DTR Status": dtr, "Owner Name": owner}
    return [d.get(h, "") for h in HDR]


def _write(rows):
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    with open(path, "w", encoding="utf-16-le", newline="") as f:
        csv.writer(f, delimiter="\t").writerows([HDR] + rows)
    return path


def _prof(key="aya", owner="Aya Al-Khafaji", aliases=None):
    return {"key": key, "owner": owner,
            "owner_aliases": aliases or [owner],
            "channel_id": "C_X", "channel_name": "#x", "slack_token_file": ""}


DAY = dt.date(2026, 10, 20)
NO = lambda *a, **k: None


class TestForOffice(unittest.TestCase):
    def _run(self, rows, prof=None, since=DAY, until=DAY):
        got = CU.read_crosstab(_write(rows))
        return CU.for_office(got, prof or _prof(), since, until, log=NO)

    def test_dedup_by_phone_collects_products(self):
        rows = [_row("Rep A", "10/20/2026", "John Doe", "NEW INTERNET",
                     "214-555-0001", "", "Aya Al-Khafaji"),
                _row("Rep A", "10/20/2026", "John Doe", "NEW WIRELESS",
                     "214-555-0001", "", "Aya Al-Khafaji")]
        out = self._run(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["products"], ["Internet", "Wireless"])

    def test_product_tag_tv(self):
        rows = [_row("R", "10/20/2026", "Vi", "DIRECTV STREAM", "214-555-0004",
                     "", "Aya Al-Khafaji")]
        self.assertEqual(self._run(rows)[0]["products"], ["TV"])

    def test_dead_orders_excluded(self):
        rows = [_row("R", "10/20/2026", "Dead", "NEW INTERNET", "214-555-0003",
                     "Cancelled", "Aya Al-Khafaji"),
                _row("R", "10/20/2026", "Gone", "NEW INTERNET", "214-555-0005",
                     "Disconnected", "Aya Al-Khafaji")]
        self.assertEqual(self._run(rows), [])

    def test_other_office_excluded(self):
        rows = [_row("R", "10/20/2026", "Theirs", "NEW INTERNET", "214-555-0009",
                     "", "Cody Cannon")]
        self.assertEqual(self._run(rows), [])

    def test_internet_air_only_excluded(self):
        # Internet Air => Product Type 'AIR' => no Internet/TV/Wireless tag =>
        # customer not listed (Dylan 2026-11-03).
        rows = [_row("R", "10/20/2026", "Air Cust", "AIR", "214-555-7777",
                     "", "Aya Al-Khafaji")]
        self.assertEqual(self._run(rows), [])

    def test_air_plus_internet_keeps_internet(self):
        rows = [_row("R", "10/20/2026", "Mixed", "AIR", "214-555-8888",
                     "", "Aya Al-Khafaji"),
                _row("R", "10/20/2026", "Mixed", "NEW INTERNET", "214-555-8888",
                     "", "Aya Al-Khafaji")]
        out = self._run(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["products"], ["Internet"])

    def test_internet_upgrade_excluded(self):
        # Upgrades don't owe a wrap-up (Dylan 2026-11-18).
        rows = [_row("R", "10/20/2026", "Upg", "INTERNET UPGRADE", "214-555-2001",
                     "", "Aya Al-Khafaji")]
        self.assertEqual(self._run(rows), [])

    def test_upgrade_plus_new_wireless_keeps_wireless(self):
        rows = [_row("R", "10/20/2026", "Mix", "Upgrade Internet", "214-555-2002",
                     "", "Aya Al-Khafaji"),
                _row("R", "10/20/2026", "Mix", "WIRELESS", "214-555-2002",
                     "", "Aya Al-Khafaji")]
        out = self._run(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["products"], ["Wireless"])

    def test_order_type_column_upgrade_excluded(self):
        global HDR
        old = HDR
        HDR = old + ["Order Type"]
        try:
            r = _row("R", "10/20/2026", "OT", "NEW INTERNET", "214-555-2003",
                     "", "Aya Al-Khafaji")
            r[-1] = "Upgrade"
            self.assertEqual(self._run([r]), [])
        finally:
            HDR = old

    def test_date_window(self):
        rows = [_row("R", "10/18/2026", "Old", "NEW INTERNET", "214-555-0008",
                     "", "Aya Al-Khafaji"),
                _row("R", "10/20/2026", "New", "NEW INTERNET", "214-555-0007",
                     "", "Aya Al-Khafaji")]
        out = self._run(rows)
        self.assertEqual([c["customer_name"] for c in out], ["New"])

    def test_owner_alias_matches(self):
        # Salik's office appears under both spellings.
        prof = _prof("salik", "Salik Mallick", ["Salik Mallick", "Salik Malik"])
        rows = [_row("R", "10/20/2026", "A", "NEW INTERNET", "214-555-1001",
                     "", "Salik Malik"),
                _row("R", "10/20/2026", "B", "NEW INTERNET", "214-555-1002",
                     "", "Salik Mallick")]
        out = self._run(rows, prof=prof)
        self.assertEqual(len(out), 2)


class TestConfig(unittest.TestCase):
    def test_oren_has_own_rc_line_and_others_share_dylans(self):
        self.assertEqual(C.rc_line("oren")[0], "932529017")
        self.assertEqual(C.rc_line("aya")[0], C.WATCH_EXTENSION_ID)

    def test_oren_posts_to_omnia_sales(self):
        oren = next(p for p in C.office_profiles() if p["key"] == "oren")
        self.assertEqual(oren["channel_name"], "#omnia-sales")
        self.assertEqual(oren["owner"], "Oren Shezaf")

    def test_all_offices_resolve(self):
        profs = C.office_profiles()
        self.assertEqual(len(profs), len(C.OFFICE_KEYS))
        # every one has a channel id except nothing; keys match
        self.assertEqual({p["key"] for p in profs}, set(C.OFFICE_KEYS))
        for p in profs:
            self.assertTrue(p["channel_id"], "no channel for %s" % p["key"])

    def test_hammad_and_salik_share_a_channel(self):
        by = {p["key"]: p["channel_id"] for p in C.office_profiles()}
        self.assertEqual(by["hammad"], by["salik"])

    def test_trang_is_cross_workspace(self):
        tr = next(p for p in C.office_profiles() if p["key"] == "trang")
        self.assertTrue(tr["slack_token_file"])

    def test_shares_dylans_rc_line(self):
        from automations.rc_contact_sync_raf import config as RAF
        self.assertEqual(C.WATCH_EXTENSION_ID, RAF.WATCH_EXTENSION_ID)
        self.assertEqual(C.EXPECTED_OWNER_ID, RAF.EXPECTED_OWNER_ID)


class TestTagging(unittest.TestCase):
    """Who gets @-mentioned at the bottom of a post. Dry-run only — no Slack."""

    def _dry_body(self, prof):
        from automations.office_wrap_ups import run as R
        lines = []
        missing = [{"rep": "Rep A", "customer_name": "John Doe",
                    "phone": "214-555-0001", "business": "", "products": ["Internet"]}]
        R.post_office(prof, DAY, missing, 1, dry_run=True,
                      cancel_map={}, log=lambda *a: lines.append(" ".join(map(str, a))))
        return "\n".join(lines)

    def test_crossws_freshsuccess_tags_dylan_and_zadrian(self):
        prof = {"key": "trang", "owner": "Trang Canavan",
                "owner_aliases": ["Trang Canavan"], "channel_id": "C_FS",
                "channel_name": "#freshsuccess-all-leaders",
                "slack_token_file": "slack-token-freshsuccess"}
        body = self._dry_body(prof)
        self.assertIn("<@U0BHD2UK0TA>", body)   # Dylan in Fresh Success
        self.assertIn("<@U09B65SUW5A>", body)   # Zadrian Kessler in Fresh Success

    def test_oren_footer_names_682_not_214(self):
        oren = next(p for p in C.office_profiles() if p["key"] == "oren")
        body = self._dry_body(oren)
        self.assertIn("682-688-6044", body)
        self.assertNotIn("214-845-6450", body)

    def test_oren_tags_dylan_and_jean_bueno(self):
        oren = next(p for p in C.office_profiles() if p["key"] == "oren")
        body = self._dry_body(oren)
        self.assertIn("<@%s>" % C.TAG_USER_ID, body)
        self.assertIn("<@U0CGHBU2W4T>", body)
        self.assertNotIn("U0CGHBU2W4T", self._dry_body(_prof()))

    def test_other_offices_keep_214_footer(self):
        self.assertIn("214-845-6450", self._dry_body(_prof()))

    def test_test_flag_needs_office(self):
        from automations.office_wrap_ups import run as R
        self.assertEqual(R.main(["--test"]), 2)

    def test_test_post_is_marked_and_dry_run_is_not(self):
        lines = []
        from automations.office_wrap_ups import run as R
        R.post_office(_prof(), DAY, [], 0, dry_run=True, test=True,
                      cancel_map={}, log=lambda *a: lines.append(" ".join(map(str, a))))
        self.assertIn("TEST", "\n".join(lines))
        self.assertNotIn("TEST", self._dry_body(_prof()))

    def test_samews_office_tags_only_dylan_ao(self):
        body = self._dry_body(_prof())          # same-ws, no token file
        self.assertIn("<@%s>" % C.TAG_USER_ID, body)
        self.assertNotIn("U09B65SUW5A", body)   # Zadrian is Fresh-Success-only


if __name__ == "__main__":
    unittest.main()
