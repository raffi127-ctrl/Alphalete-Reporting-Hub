"""One office on two campaigns is one board (Aya, T-Mobile + AT&T, 2026-12-28).

    python -m unittest automations.rashad_metrics.test_split_campaign_office
"""
import datetime as dt
import os
import unittest
from unittest import mock

from automations.knocks_running_week import week as RW
from automations.total_knocks.pull import COL_TMO_SALES
from automations.weekly_knock_dispositions import apps as A
from automations.icd_alerts import config as C, knocks_map, run
from automations.rashad_metrics import knocks_pull as KP
from automations.shared import ownerville_knocks as K
from automations.total_knocks import pull as TP
from automations.weekly_knock_dispositions import pull as W

DAY = dt.date(2026, 12, 23)


def raw(rid, rep, knocks, first="1:00 PM", last="8:00 PM", **more):
    r = {"id": rid, "rep": rep, "total knocks": str(knocks), "first knock": first,
         "last knock": last, "no answer": "5", "talk to - not interested": "3",
         "presentation – not interested": "1", "come back": "1", "sale": "1",
         "inaccessible": "0", "do not knock": "0"}
    r.update(more)
    return r


ATT = [raw("1", "Gage", 55), raw("2", "Derrick", 78)]
TMO = [raw("3", "Kaitlyn", 180, **{"dnq": "4", "current customer": "9"}),
       raw("1", "Gage", 20, "12:30 PM", "3:00 PM", **{"dnq": "2", "current customer": "1"})]


class Merge(unittest.TestCase):
    def test_everybody_is_there_once_and_shared_reps_are_added(self):
        got = {r["rep"]: r for r in K.merge_campaign_rows(ATT, TMO)}
        self.assertEqual(sorted(got), ["Derrick", "Gage", "Kaitlyn"])
        self.assertEqual(got["Gage"]["total knocks"], "75")
        self.assertEqual((got["Gage"]["first knock"], got["Gage"]["last knock"]),
                         ("12:30 PM", "8:00 PM"))
        self.assertEqual(got["Derrick"]["dnq"], "0")
        self.assertEqual(ATT[0]["total knocks"], "55")       # inputs untouched

    def test_noon_is_after_eleven(self):
        got = K.merge_campaign_rows([raw("1", "A", 1, "11:50 AM", "12:10 PM")],
                                    [raw("1", "A", 1, "12:05 PM", "1:00 PM")])[0]
        self.assertEqual((got["first knock"], got["last knock"]), ("11:50 AM", "1:00 PM"))

    def test_one_empty_side_changes_nothing(self):
        self.assertEqual(K.merge_campaign_rows([], TMO), TMO)
        self.assertEqual(K.merge_campaign_rows(ATT, []), ATT)

    def test_a_pin_that_did_not_take_is_seen(self):
        self.assertTrue(K.same_read(ATT, [dict(r) for r in reversed(ATT)]))
        self.assertFalse(K.same_read(ATT, TMO))
        self.assertFalse(K.same_read([], []))

    def test_tracker_gaps(self):
        got = K.merge_campaign_rows(
            [{"id": 1, "name": "G", "gaps": "3 gaps (24, 32, 23 min)", "totalGapMinutes": 79}],
            [{"id": 1, "name": "G", "gaps": "1 gap (20 min)", "totalGapMinutes": 20}])
        self.assertEqual(knocks_map.gaps_by_id(got),
                         {"1": {TP.COL_GAPS: 4, TP.COL_TOTAL_GAPS: 99}})


    def test_a_tracker_that_follows_the_rep_is_not_doubled(self):
        t = {"id": 1, "name": "G", "gaps": "3 gaps (24 min)", "totalGapMinutes": 79,
             "lastKnockTimestamp": "2026-12-23T20:00:09", "lastKnockMessage": "late"}
        early = dict(t, lastKnockTimestamp="2026-12-23T17:01:00", lastKnockMessage="early",
                     gaps="1 gap (5 min)", totalGapMinutes=5)
        self.assertEqual(K.merge_campaign_rows([t], [dict(t)]), [t])
        got = K.merge_campaign_rows([early], [t])[0]
        self.assertEqual((got["lastKnockTimestamp"], got["lastKnockMessage"],
                          got["totalGapMinutes"]), (t["lastKnockTimestamp"], "late", 84))


class LiveBoard(unittest.TestCase):
    def test_dnq_is_a_talk_to_and_current_customer_is_not(self):
        got = {r["Rep"]: r for r in knocks_map.to_rows(K.merge_campaign_rows(ATT, TMO))}
        self.assertEqual(got["Kaitlyn"][TP.COL_TOTAL_TALK_TO], 6 + 4)
        self.assertEqual(got["Derrick"][TP.COL_TOTAL_TALK_TO], 6)
        self.assertEqual(knocks_map.shape_of(list(got.values())), "house")

    def test_a_grid_with_only_dnq_is_not_tmobile(self):
        self.assertEqual(TP.extra_talk_to({TP.COL_TMO_DNQ: 4}), 0)

    def _sweep(self, reads):
        sent = []
        rec = {"office_key": "aya", "campaign": "att"}
        with mock.patch.object(run.C, "active_enrollments", return_value=[rec]), \
                mock.patch.object(run.C, "enrollments", return_value=[rec]), \
                mock.patch.object(run.C, "OV_SIGNIN_LOCK", mock.Mock(
                    read_text=mock.Mock(side_effect=OSError))), \
                mock.patch.object(run.C, "OV_CREDS_PATH", mock.Mock(
                    exists=mock.Mock(return_value=True))), \
                mock.patch.object(run, "_report") as rep, \
                mock.patch.object(run.W, "timed", side_effect=lambda s, f, **k: f()), \
                mock.patch.object(run.ov_read, "read_knocks", side_effect=(
                    lambda day, headless, campaign, log: {
                        "rows": reads[campaign], "time_tracker": []})), \
                mock.patch.object(run.R, "send_knocks", side_effect=(
                    lambda rows, day, **k: sent.append(rows))):
            code = run.cmd_knocks(True, False, DAY)
        return code, sent, rep

    def test_ayas_machine_sends_both(self):
        code, sent, _ = self._sweep({"att": ATT, "tmobile": TMO})
        self.assertEqual((code, len(sent), len(sent[0])), (0, 1, 3))

    def test_a_doubled_read_is_not_sent(self):
        code, sent, rep = self._sweep({"att": ATT, "tmobile": ATT})
        self.assertEqual((code, sent), (1, []))
        self.assertTrue(rep.called)

    def test_the_heading_says_tmobile(self):
        from automations.icd_alerts import knocks_post, offices
        self.assertEqual(knocks_post._board_title(offices.get("aya")),
                         "Aya's Local Office (T-Mobile)")
        self.assertIn("AT&T Fiber", knocks_post._board_title(offices.get("kash")))

    def test_nobody_else_reads_twice(self):
        self.assertEqual(C.also_knocks({"office_key": "kash"}), ())
        self.assertEqual(C.CAMPAIGN_IDS["tmobile"], KP.ALSO_KNOCKS["aya al-khafaji"][0])


class HubPull(unittest.TestCase):
    def test_which_campaigns(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("KNOCKS_CAMPAIGN_ID", None)
            self.assertEqual(KP.campaigns_to_read("Aya Al-Khafaji"), ["3", "9"])
            self.assertEqual(KP.campaigns_to_read("Aya Al-Khafaji", "3"), ["3", "9"])
            self.assertEqual(KP.campaigns_to_read("Aya Al-Khafaji", "9"), ["9"])
            self.assertEqual(KP.campaigns_to_read("Aya Mohamed"), ["3"])
            os.environ["KNOCKS_CAMPAIGN_ID"] = "9"
            self.assertEqual(KP.campaigns_to_read("Aya Al-Khafaji", "9"), ["9"])

    def _pull(self, by_camp, office="Aya Al-Khafaji"):
        now = {}
        pins = []

        def pin(page, rqst, cid, verbose=True):
            now["c"] = cid
            pins.append(cid)
        with mock.patch.multiple(
                KP, _exit_impersonation=mock.Mock(return_value=True),
                _navigate_to_office_access=mock.Mock(return_value=True),
                _find_owner_and_impersonate=mock.Mock(return_value=("r" * 20, "")),
                assert_impersonating=mock.Mock(), page_rqst=mock.Mock(return_value=""),
                _pin_campaign=pin,
                _scrape_day_on_page=lambda *a, **k: [dict(r) for r in by_camp[now["c"]]]), \
                mock.patch.object(KP.knocks, "_navigate"):
            days = [DAY, DAY + dt.timedelta(days=1)]
            return KP.pull_office_days_on_page(mock.Mock(), office, {}, days,
                                               verbose=False), pins

    def test_both_campaigns_every_day_one_pin_each(self):
        got, pins = self._pull({"3": ATT, "9": TMO})
        self.assertEqual(pins, ["3", "9"])
        self.assertEqual([len(v) for v in got.values()], [3, 3])

    def test_a_doubled_read_fails(self):
        with self.assertRaises(KP.KnocksPullFailed):
            self._pull({"3": ATT, "9": ATT})

    def test_another_office_is_read_once(self):
        got, pins = self._pull({"3": ATT}, "Kash Patel")
        self.assertEqual((pins, [len(v) for v in got.values()]), (["3"], [2, 2]))


class TotalApps(unittest.TestCase):
    """Tableau has no T-Mobile: 2026-12-29 the weekly said 0 for everyone."""

    def test_added_to_tableau_even_when_it_spells_the_rep_differently(self):
        rows = [{"Rep": "Gage Sherrill Jr", COL_TMO_SALES: 1},
                {"Rep": "Kaitlyn Leonard", COL_TMO_SALES: 5},
                {"Rep": "Sid Large", COL_TMO_SALES: 0}]
        self.assertEqual(
            A.add_tmobile_sales(rows, {"Gage Sherrill": 2, "No Doors": 1}),
            {"Gage Sherrill Jr": 3, "Kaitlyn Leonard": 5, "No Doors": 1})

    def test_unread_tableau_stays_blank_and_others_are_untouched(self):
        self.assertIsNone(A.add_tmobile_sales([{"Rep": "A", COL_TMO_SALES: 1}], None))
        apps = {"A": 2}
        self.assertIs(A.add_tmobile_sales([{"Rep": "A", "Sale": 9}], apps), apps)

    def test_the_running_week(self):
        def r(**k):
            return dict({"ID": "1", "Rep": "Kaitlyn", "Total Knocks": 180,
                         "Total Leads Knocked": 107, "No answer": 53,
                         "Inaccessible": 2, "Talk To - Not Interested": 32,
                         "Sale": 5, "DNQ": 0, "Current Customer": 1,
                         "Total Talk to": 51}, **k)
        rows = RW.build_rows({DAY: [r(**{COL_TMO_SALES: 5})]},
                             DAY - dt.timedelta(days=DAY.weekday()))
        self.assertEqual((rows[0][COL_TMO_SALES], rows[0][W.K_TALK_TO]), (5, 51))
        with mock.patch.dict(os.environ):
            os.environ.pop("KNOCKS_CAMPAIGN_ID", None)
            self.assertFalse(RW.whole("Aya Al-Khafaji", [r()]))
            self.assertTrue(RW.whole("Aya Al-Khafaji", [r(**{COL_TMO_SALES: 0})]))
            self.assertTrue(RW.whole("Kash Patel", [r()]))


class Week(unittest.TestCase):
    def _day(self, rid, rep, n, **more):
        return dict({W.COL_ID: rid, W.COL_REP: rep, W.COL_FIRST_KNOCK: "1:00 PM",
                     W.COL_LAST_KNOCK: "8:00 PM", "Sale": 1, W._DAY_KNOCKS: n,
                     W.K_TALK_TO: 1}, **more)

    def _week(self, by_camp, name="Aya Al-Khafaji"):
        now = {}
        with mock.patch.multiple(
                W, _exit_impersonation=mock.Mock(return_value=True),
                _navigate_to_office_access=mock.Mock(return_value=True),
                _find_owner_and_impersonate=mock.Mock(return_value=("r", "")),
                page_rqst=mock.Mock(return_value="r"), _navigate_day=mock.Mock(),
                _pin_campaign=lambda p, r, c, verbose=True: now.update(c=c),
                _scrape_day_rows=lambda p, c=None: by_camp[now["c"]],
                _week_tt=lambda *a, **k: {"1": {
                    "rep": "Gage", "first": [(DAY, 780)], "last": [(DAY, 1200)],
                    "gap_min": 10, "gaps": [(DAY, 10)], "tt_days": [(DAY, 1)]}}):
            return W.pull_office_week(
                mock.Mock(), {"name": name, "ov": "impersonate", "campaign_id": "3"},
                {}, dt.date(2026, 12, 21), dt.date(2026, 12, 26), verbose=False)

    def test_the_week_adds_both(self):
        rows, cols = self._week({
            "3": ([self._day("1", "Gage", 50)], ["Sale"], ["Sale"]),
            "9": ([self._day("1", "Gage", 5, DNQ=2), self._day("3", "Kaitlyn", 100, DNQ=1)],
                  ["Sale", "DNQ"], ["Sale", "DNQ"])})
        got = {r[W.COL_REP]: r for r in rows}
        self.assertEqual(got["Gage"][W.K_TOTAL_KNOCKS], 55 * 6)
        self.assertEqual(got["Kaitlyn"][W.K_TOTAL_KNOCKS], 600)
        self.assertEqual(got["Kaitlyn"][W.K_TALK_TO], 12)
        self.assertEqual(got["Gage"][W.K_GAP_MIN], 10)     # same figure, not doubled
        self.assertEqual(cols, ["Sale", "DNQ"])

    def test_tmobile_sales_are_kept_apart(self):
        rows, _ = self._week({
            "3": ([self._day("1", "Gage", 50)], ["Sale"], ["Sale"]),
            "9": ([self._day("1", "Gage", 5), self._day("3", "Kaitlyn", 100)],
                  ["Sale"], ["Sale"])})
        got = {r[W.COL_REP]: r[COL_TMO_SALES] for r in rows}
        self.assertEqual(got, {"Gage": 6, "Kaitlyn": 6})     # not Gage's AT&T 6

    def test_other_offices_unchanged(self):
        rows, cols = self._week({"3": ([self._day("1", "Gage", 50)], ["Sale"], ["Sale"])},
                                "Kash Patel")
        self.assertEqual((len(rows), rows[0][W.K_TOTAL_KNOCKS], rows[0][W.K_GAP_MIN]),
                         (1, 300, 10))

    def test_current_customer_is_shown_not_counted(self):
        self.assertIn("current customer", W._NO_CONTACT)


if __name__ == "__main__":
    unittest.main()
