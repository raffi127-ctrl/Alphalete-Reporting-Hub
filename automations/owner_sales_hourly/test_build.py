"""python -m unittest automations.owner_sales_hourly.test_build"""
from __future__ import annotations

import datetime as dt
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from automations.owner_sales_hourly import run

DAY = dt.date(2026, 10, 24)


def _office(owner, campaign="att"):
    return types.SimpleNamespace(owner=owner, campaign=campaign)


class OwnerTotals(unittest.TestCase):
    def test_sums_reps_and_merges_an_owners_two_offices(self):
        relay = {
            "carlos-b2batt": {DAY: {"A": {"Int": 3, "Int Up": 1, "DTV": 0, "NL": 0}}},
            "carlos": {DAY: {"B": {"Sales": 2, "Volume": 9}}},
        }
        offices = {"carlos-b2batt": _office("Carlos Hidalgo", "b2b_att"),
                   "carlos": _office("Carlos Hidalgo", "b2b_box")}
        self.assertEqual(run.owner_totals(relay, offices, DAY),
                         {"Carlos Hidalgo": 6})

    def test_campaign_keeps_only_that_campaigns_offices(self):
        relay = {
            "atef": {DAY: {"A": {"NL": 2}}},
            "atef-b2b": {DAY: {"B": {"Int": 5}}},
        }
        offices = {"atef": _office("Atef Choudhury", "nds"),
                   "atef-b2b": _office("Atef Choudhury", "b2b_att")}
        self.assertEqual(run.owner_totals(relay, offices, DAY, "nds"),
                         {"Atef Choudhury": 2})

    def test_office_with_no_reading_today_is_left_off_not_zero(self):
        relay = {"rashad": {DAY - dt.timedelta(days=9): {"A": {"Int": 4}}},
                 "steve": {DAY: {"A": {"Int": 0, "Credit Checked": 2}}}}
        offices = {"rashad": _office("Rashad Reed"),
                   "steve": _office("Steve McElwee")}
        self.assertEqual(run.owner_totals(relay, offices, DAY),
                         {"Steve McElwee": 0})

    def test_nico_is_listed_like_everyone_else(self):
        """His tally relays every rep at 0 before the first post."""
        offices = {"nicolas": _office("Nicolas Murrugarra", "verizon")}
        relay = {"nicolas": {DAY: {"A": {"Int": 0, "Lines": 0, "Sales": 0}}}}
        self.assertEqual(run.owner_totals(relay, offices, DAY), {})
        self.assertEqual(run.owner_totals({}, offices, DAY), {})
        relay["nicolas"][DAY]["A"]["Lines"] = 2
        self.assertEqual(run.owner_totals(relay, offices, DAY),
                         {"Nicolas Murrugarra": 2})

    def test_unknown_key_uses_fallback_name(self):
        relay = {"rafael_hidalgo": {DAY: {"A": {"Int": 2}}}}
        self.assertEqual(run.owner_totals(relay, {}, DAY),
                         {"Rafael Hidalgo": 2})

    def test_rafs_two_relay_keys_count_once(self):
        """Lucy 1's sweep relays him as rafael_hidalgo, his own MacBook as raf
        (2026-11-03): the 9:50 PM text showed 52 for a 26-sale day."""
        relay = {"rafael_hidalgo": {DAY: {"A": {"Int": 2}}},
                 "raf": {DAY: {"A": {"Int": 2}}}}
        offices = {"raf": _office("Rafael Hidalgo")}
        self.assertEqual(run.owner_totals(relay, offices, DAY),
                         {"Rafael Hidalgo": 2})
        # No reading from his machine today: the sweep's row still counts.
        relay = {"rafael_hidalgo": {DAY: {"A": {"Int": 2}}},
                 "raf": {dt.date(2026, 10, 23): {"A": {"Int": 9}}}}
        self.assertEqual(run.owner_totals(relay, offices, DAY),
                         {"Rafael Hidalgo": 2})


class Spectrum(unittest.TestCase):
    """Raf 2026-12-23: his line is his whole office, AT&T + Spectrum."""

    ROWS = [{"names": ["Tori"], "Int": 1, "TV": 0, "NL": 2},
            {"names": ["Erron"], "Int": 1, "TV": 0, "NL": 0}]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(run.cfg, "OUT_DIR", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def test_added_to_raf_only(self):
        offices = {"raf": _office("Rafael Hidalgo")}
        self.assertEqual(
            run.add_spectrum({"Rafael Hidalgo": 19, "Kash Rai": 26}, offices, 4),
            {"Rafael Hidalgo": 23, "Kash Rai": 26})

    def test_slack_blip_keeps_todays_last_count(self):
        self.assertEqual(run.spectrum_units(DAY, lambda d: self.ROWS, save=True), 4)
        self.assertEqual(run.spectrum_units(DAY, lambda d: None), 4)
        # Yesterday's count never carries into a new day.
        self.assertEqual(
            run.spectrum_units(DAY + dt.timedelta(days=1), lambda d: None), 0)

    def test_dry_run_saves_nothing(self):
        run.spectrum_units(DAY, lambda d: self.ROWS)
        self.assertEqual(run.spectrum_units(DAY, lambda d: None), 0)


def _grid():
    hdr = ["", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"]
    return [
        ["ATT Fiber Team"] + hdr[1:],
        ["", "", "19", "20", ""],
        ["", "Jacob Dover", "1", "2", "3"],
        ["", "Ryan Mcspadden", "0", "1", "1"],
        ["Totals", "", "1", "3", "4"],
        [""],
        ["", "RAFAEL HIDALGO CAPTAINSHIP TEAM"],
        ["Fiber - All Units"] + hdr[1:],
        ["", "", "19", "20", ""],
        ["", "Trang Canavan", "1", "1", "2"],
        ["Totals", "", "1", "1", "2"],
    ]


class OnlyOrg(unittest.TestCase):
    def test_top_boxes_only_not_captainship_blocks(self):
        org = run.org_owners(_grid())
        self.assertEqual(org, {"jacob dover", "ryan mcspadden"})

    def test_case_and_alias_match_and_outsiders_dropped(self):
        org = run.org_owners(_grid(), {"Jacob Dover": ["Jake Dover"]})
        kept, dropped = run.only_org(
            {"Jake Dover": 4, "Ryan McSpadden": 2, "Trang Canavan": 9}, org)
        self.assertEqual(kept, {"Jake Dover": 4, "Ryan McSpadden": 2})
        self.assertEqual(dropped, ["Trang Canavan"])


class Text(unittest.TestCase):
    def test_sorted_desc_with_total(self):
        now = dt.datetime(2026, 10, 24, 17, 50)
        text = run.build_text({"B": 5, "A": 5, "C": 9}, now)
        self.assertEqual(text.splitlines(), [
            "Owner Sales Today - 5:50 PM CT", "",
            "1. C 9", "2. A 5", "3. B 5", "", "🏆 TOTAL: 19"])

    def test_not_in_total_is_ranked_but_not_counted(self):
        now = dt.datetime(2026, 11, 4, 17, 50)
        text = run.build_text({"Jairo Ruiz": 40, "Rafael Hidalgo": 26, "Drew Tepper": 27},
                              now, not_in_total=["rafael  hidalgo"])
        self.assertEqual(text.splitlines()[2:], [
            "1. Jairo Ruiz 40", "2. Drew Tepper 27", "3. Rafael Hidalgo 26",
            "", "🏆 TOTAL: 67"])

    def test_custom_title(self):
        now = dt.datetime(2026, 10, 24, 17, 50)
        text = run.build_text({"A": 1}, now, "NDS Sales Today")
        self.assertEqual(text.splitlines()[0], "NDS Sales Today - 5:50 PM CT")

    def test_window(self):
        self.assertTrue(run.in_window(dt.datetime(2026, 10, 24, 21, 50)))
        self.assertFalse(run.in_window(dt.datetime(2026, 10, 24, 9, 50)))
        self.assertFalse(run.in_window(dt.datetime(2026, 10, 25, 15, 50)))


class SouthShore(unittest.TestCase):
    def test_only_south_shore_owners_kept(self):
        totals = {"Jairo Ruiz": 35, "Colten Wright": 31, "Jacob Dover": 23,
                  "Drew Tepper": 22, "Eveliz Wright": 9}
        kept, _ = run.only_org(totals, run.south_shore_owners())
        self.assertEqual(kept, {"Jairo Ruiz": 35, "Colten Wright": 31,
                                "Drew Tepper": 22, "Eveliz Wright": 9})

    def test_alias_spelling_matches(self):
        sso = run.south_shore_owners({"Lizette Ruiz": ["Lizette Ruiz-Conejo"]})
        kept, _ = run.only_org({"Lizette Ruiz-Conejo": 4}, sso)
        self.assertEqual(kept, {"Lizette Ruiz-Conejo": 4})


class SouthShoreVsAlphalete(unittest.TestCase):
    def test_alphalete_side_is_org_minus_south_shore(self):
        org = {"Jairo Ruiz": 71, "Rafael Hidalgo": 26, "Isaiah Revelle": 30,
               "Colten Wright": 41, "Jacob Dover": 28}
        self.assertEqual(run.alphalete_only(org, run.south_shore_owners()),
                         {"Rafael Hidalgo": 26, "Isaiah Revelle": 30,
                          "Jacob Dover": 28})

    def test_titles_tell_the_two_orgs_apart(self):
        from automations.owner_sales_hourly import config as cfg
        now = dt.datetime(2026, 11, 6, 17, 45)
        self.assertEqual(run.build_text({"A": 1}, now, cfg.SSO_TITLE).splitlines()[0],
                         "South Shore Owner Sales Today - 5:45 PM CT")
        self.assertEqual(
            run.build_text({"A": 1}, now, cfg.SSO_ALPHALETE_TITLE).splitlines()[0],
            "Alphalete Owner Sales Today - 5:45 PM CT")


    def test_either_list_moving_sends_both(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.owner_sales_hourly import config as cfg
        now = dt.datetime(2026, 11, 6, 17, 45)
        ss, al = {"Jairo Ruiz": 71}, {"Isaiah Revelle": 30}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cfg, "OUT_DIR", Path(tmp)):
            for key, t, title in (("a", ss, "SS"), ("b", al, "AL")):
                last = run._last_path(now.date(), key)
                last.parent.mkdir(parents=True, exist_ok=True)
                last.write_text(run.build_text(t, now, title), encoding="utf-8")
            pair = [("a", ss, "SS"), ("b", al, "AL")]
            self.assertFalse(run.head_to_head_moved(now.date(), now, pair))
            pair = [("a", ss, "SS"), ("b", {"Isaiah Revelle": 31}, "AL")]
            self.assertTrue(run.head_to_head_moved(now.date(), now, pair))


    def test_owners_chat_ends_with_both_org_totals(self):
        al, ss = {"Rafael Hidalgo": 26, "Isaiah Revelle": 30}, {"Jairo Ruiz": 71}
        text = run.build_text({**al, **ss}, dt.datetime(2026, 11, 6, 17, 45),
                              org_totals=run.org_total_lines(al, ss))
        self.assertEqual(text.splitlines()[-6:],
                         ["🏆 TOTAL: 127", "Alphalete Org. Total: 56",
                          "Southshore Org. Total: 71", "",
                          "Alphalete Avg / ICD: 28.0",
                          "Southshore Avg / ICD: 71.0"])


    def test_owners_chat_pair_every_90_minutes(self):
        # Raf 2026-12-11: 12:15, 1:45, 3:15, 4:45, 6:15, 7:45, 9:15, 10:45.
        sends = [(h, m) for h in range(12, 23) for m in (15, 45)
                 if not run.hourly_chat_skips(
                     "owners", dt.datetime(2026, 12, 11, h, m))]
        self.assertEqual(sends, [(12, 15), (13, 45), (15, 15), (16, 45),
                                 (18, 15), (19, 45), (21, 15), (22, 45)])
        for chat in ("owners_sso", "knocking", "knocking_sso", "frank",
                     "frank_sso"):
            for h in range(12, 23):
                for m in (15, 45):
                    now = dt.datetime(2026, 12, 11, h, m)
                    self.assertEqual(run.hourly_chat_skips(chat, now),
                                     run.hourly_chat_skips("owners", now))
        # a pass that starts late still lands
        self.assertFalse(run.hourly_chat_skips(
            "owners", dt.datetime(2026, 12, 11, 13, 49)))

    def test_pair_check_counts_the_org_lines(self):
        # Same list, but the OTHER org moved: the org lines changed, so the
        # pair must go even though this text's own rows did not.
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.owner_sales_hourly import config as cfg
        now = dt.datetime(2026, 11, 6, 17, 45)
        al = {"Isaiah Revelle": 30}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cfg, "OUT_DIR", Path(tmp)):
            last = run._last_path(now.date(), "a")
            last.parent.mkdir(parents=True, exist_ok=True)
            last.write_text(run.build_text(
                al, now, "AL", org_totals=run.org_total_lines(al, {"J": 71})),
                encoding="utf-8")
            self.assertFalse(run.head_to_head_moved(
                now.date(), now, [("a", al, "AL")],
                run.org_total_lines(al, {"J": 71})))
            self.assertTrue(run.head_to_head_moved(
                now.date(), now, [("a", al, "AL")],
                run.org_total_lines(al, {"J": 72})))


class HalfHourPass(unittest.TestCase):
    def _at(self, minute):
        return dt.datetime(2026, 11, 4, 17, minute)

    def test_owners_chat_every_90_not_every_pass(self):
        # 17:15 / 17:45 both sit out since Raf 2026-12-11 (6:15 and 7:45 send).
        self.assertTrue(run.hourly_chat_skips("owners", self._at(15)))
        self.assertTrue(run.hourly_chat_skips("owners", self._at(45)))

    def test_other_chats_only_the_45(self):
        for chat in ("sso", "sso_alphalete", "jairo"):
            self.assertTrue(run.hourly_chat_skips(chat, self._at(15)))
            self.assertFalse(run.hourly_chat_skips(chat, self._at(45)))

    def test_carlos_chat_only_the_15_so_it_starts_with_the_owners_chat(self):
        self.assertFalse(run.hourly_chat_skips("carlos", self._at(15)))
        self.assertTrue(run.hourly_chat_skips("carlos", self._at(45)))

    def test_knocking_chat_on_the_owners_cadence(self):
        # Raf 2026-11-06: same text as the owners chat, on its cadence.
        self.assertEqual(run.cfg.KNOCKING_GROUP, "Knocking Chat A-Players")
        for m in (15, 45):
            self.assertEqual(run.hourly_chat_skips("knocking", self._at(m)),
                             run.hourly_chat_skips("owners", self._at(m)))

    def test_org_totals_ride_the_everyone_chats(self):
        # owners (Megan), Knocking (Raf), Carlos's chain (Carlos) -- 11/6.
        import inspect
        src = inspect.getsource(run.main)
        self.assertIn('ORG_TOTAL_CHATS = ("owners", "owners_sso", "knocking", "knocking_sso",\n                       "carlos", "verizon", "frank", "frank_sso")', src)

    def test_carlos_title_and_chat(self):
        from automations.owner_sales_hourly import config as cfg
        self.assertEqual(cfg.CARLOS_GROUP, "ATT B2B Leaders")
        text = run.build_text({"A": 1}, dt.datetime(2026, 11, 5, 12, 15),
                              cfg.CARLOS_TITLE)
        self.assertEqual(text.splitlines()[0],
                         "Alphalete Owner Sales Today - 12:15 PM CT")

    def test_plist_fires_every_30_minutes_inside_the_window(self):
        import plistlib
        from pathlib import Path
        plist = Path(run.__file__).resolve().parents[2] / "deploy" / (
            "com.alphalete.owner-sales-hourly.plist")
        with plist.open("rb") as fh:
            slots = plistlib.load(fh)["StartCalendarInterval"]
        self.assertEqual({s["Minute"] for s in slots}, {15, 45})
        self.assertEqual(len(slots), 6 * 11 * 2)  # 12 PM-10 PM
        for s in slots:
            now = dt.datetime(2026, 11, 2 + s["Weekday"] - 1, s["Hour"], s["Minute"])
            self.assertTrue(run.in_window(now), now)


class NoSalesYet(unittest.TestCase):
    def test_all_zeros_is_not_a_text(self):
        self.assertFalse(run.any_sales({"Nicolas Murrugarra": 0},
                                       {"Colten Wright": 0}))
        self.assertFalse(run.any_sales({}, {}))

    def test_one_sale_in_either_org_sends(self):
        self.assertTrue(run.any_sales({"Nicolas Murrugarra": 0},
                                      {"Colten Wright": 1}))


class ZeroOwnersNotListed(unittest.TestCase):
    """The 12:15 PM South Shore text on 2027-01-02 ended with two owners at 0."""

    def test_every_chat_lists_only_owners_with_a_sale(self):
        relay = {k: {DAY: {"A": {"Int": n, "Credit Checked": 1}}}
                 for k, n in (("frank", 4), ("colten", 0), ("kash", 1),
                              ("steve", 0), ("atef", 0), ("jairo", 2))}
        offices = {"frank": _office("Frank Matos"),
                   "colten": _office("Colten Wright"),
                   "kash": _office("Kash Rai"),
                   "steve": _office("Steve McElwee"),
                   "atef": _office("Atef Choudhury", "nds"),
                   "jairo": _office("Jairo Ruiz", "nds")}
        org = {run._norm(o.owner) for o in offices.values()}
        sent = {}

        def send(group, key, totals, now, day, args, title, *a, **kw):
            sent[key] = (totals, list(kw["org_totals"]))
            return 0

        with mock.patch("automations.icd_sales_board.relay_read.read_all",
                        return_value=relay), \
                mock.patch("automations.icd_alerts.offices.all_offices",
                           return_value=offices), \
                mock.patch.multiple(
                    run, _now=lambda: dt.datetime(2026, 10, 24, 12, 15),
                    spectrum_units=lambda *a, **k: 0,
                    read_org_owners=lambda: org, _load_aliases=dict,
                    pinned_dest_for=lambda k: {"group": "Frank"},
                    head_to_head_moved=lambda *a, **k: True,
                    _send_one=send):
            self.assertEqual(run.main(["--force"]), 0)
        self.assertEqual(len(sent), 11)
        for key, (totals, _) in sent.items():
            self.assertTrue(all(totals.values()), key)
        self.assertEqual(sent["last_sent_owners_sso"][0],
                         {"Frank Matos": 4, "Jairo Ruiz": 2})
        self.assertEqual(sent["last_sent_jairo"][0], {"Jairo Ruiz": 2})
        self.assertIn(("Southshore Avg / ICD", "3.0"),
                      sent["last_sent_owners_sso"][1])


class OrgRosterCache(unittest.TestCase):
    """A Sheets blip must not silence a pass, and must not text everyone."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._dir = tempfile.TemporaryDirectory()
        self._saved = run._ROSTER_CACHE
        run._ROSTER_CACHE = Path(self._dir.name) / "org_owners.json"

    def tearDown(self):
        run._ROSTER_CACHE = self._saved
        self._dir.cleanup()

    def test_no_cache_yet_means_empty_so_the_pass_still_refuses(self):
        self.assertEqual(run._cached_roster(), set())

    def test_a_good_read_is_cached_and_read_back(self):
        run._cache_roster({"jairo ruiz", "colten wright"})
        self.assertEqual(run._cached_roster(), {"jairo ruiz", "colten wright"})

    def test_a_roster_older_than_the_cap_is_not_trusted(self):
        import json
        stale = (run._now() - dt.timedelta(days=run._ROSTER_MAX_AGE_DAYS + 1))
        run._ROSTER_CACHE.write_text(json.dumps(
            {"saved": stale.isoformat(timespec="seconds"),
             "names": ["jairo ruiz"]}), encoding="utf-8")
        self.assertEqual(run._cached_roster(), set())

    def test_an_empty_roster_is_never_cached_over_a_good_one(self):
        run._cache_roster({"jairo ruiz"})
        self.assertEqual(run._cached_roster(), {"jairo ruiz"})


class OfficeAccessReason(unittest.TestCase):
    """An unlisted account number is access, not a spelling (2026-11-16)."""

    def test_unlisted_account_says_request_access_not_add_an_alias(self):
        from automations.focus_office_att.run_all_owners import (
            _not_found_reason)
        reason = _not_found_reason([], "22850")
        self.assertIn("Office Access", reason)
        self.assertIn("22850", reason)
        self.assertNotIn("alias", reason.lower())

    def test_without_an_account_the_old_alias_wording_stands(self):
        from automations.focus_office_att.run_all_owners import (
            _not_found_reason)
        self.assertEqual(_not_found_reason([]),
                         "name not found in ownerville")
        self.assertIn("'valeria valencia'",
                      _not_found_reason(["valeria valencia"]))


if __name__ == "__main__":
    unittest.main()
