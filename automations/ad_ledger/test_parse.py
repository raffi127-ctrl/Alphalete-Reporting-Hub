"""The ledger's pure pieces: jobs-list rows, the report's answer, the merge.
Run: .venv/bin/python -m unittest automations.ad_ledger.test_parse"""
import datetime as dt
import json
import unittest

from automations.ad_ledger import indeed, store
from automations.ad_ledger.run import days_wanted

CELLS = ["", "", "Verizon Sales Representative Fort Worth, TX 76109 Fort Worth, TX 76109",
         "16 All 16 New Matches", "Standard $69.00 daily • $142.21 total Upgrade to Premium",
         "2 days ago November 27, 2026", "TE", "Open", "Use up and down arrow keys"]


def _edge(jid, title, city, created, spend, applies, imp=10, last="2026-11-24"):
    return {"node": {"typedDimensions": [
        {"dimensionId": "EMPLOYER_JOB_ID", "idValue": jid},
        {"dimensionId": "JOB_ID", "idValue": "k" + jid},
        {"dimensionId": "ACTUAL_TITLE", "stringValue": title},
        {"dimensionId": "CITY", "stringValue": city},
        {"dimensionId": "JOB_CREATE_DATE", "dateValue": created},
        {"dimensionId": "METADATA_CATEGORY", "stringValue": "someone@example.com,shjverified"}],
        "metrics": [{"metricId": "TOTAL_SPEND", "decimalValue": spend},
                    {"metricId": "SUM_TOTAL_APPLIES", "integralValue": str(applies)},
                    {"metricId": "SUM_TOTAL_IMPRESSIONS", "integralValue": str(imp)},
                    {"metricId": "LAST_JOB_ACTIVITY_DATE", "dateValue": last}]}}


def _payload(*edges):
    return {"data": {"groupedAnalyticsMetrics": {"data": {"edges": list(edges)}}}}


class Parse(unittest.TestCase):
    def test_job_row(self):
        p = indeed.parse_job_row("ID1", CELLS)
        self.assertEqual((p["title"], p["zip"], p["posted"], p["status"], p["budget"], p["applicants"], p["plan"]),
                         ("Verizon Sales Representative", "76109", "2026-11-27", "Open", 69.0, 16, "Standard"))

    def test_free_job_has_no_budget(self):
        cells = list(CELLS)
        cells[3], cells[4] = "0 Applicants 0 New Matches", "Free Upgrade plan"
        p = indeed.parse_job_row("ID2", cells)
        self.assertIsNone(p["budget"])
        self.assertEqual((p["plan"], p["applicants"]), ("Free", 0))

    def test_report_rows_carry_the_posting_id_and_never_the_email(self):
        rows = indeed.parse_report(_payload(_edge("A", "Verizon Sales Representative", "Midlothian",
                                                  "2026-10-27", 1844.740004, 305)))
        self.assertEqual((rows[0]["id"], rows[0]["spend"], rows[0]["applies"]), ("A", 1844.74, 305))
        self.assertNotIn("example.com", json.dumps(rows))

    def test_range_of(self):
        body = json.dumps({"variables": {"queryInput": {"id": indeed.REPORT_QUERY, "filter": {"fieldFilters": [
            {"dateRangeFilter": [{"id": "ACTIVITY_DATE", "start": "2026-11-28", "end": "2026-11-28"}]}]}}}})
        self.assertEqual(indeed.range_of(body), ("2026-11-28", "2026-11-28"))
        self.assertIsNone(indeed.range_of(body.replace(indeed.REPORT_QUERY, "jc_catalog")))


class Ledger(unittest.TestCase):
    def test_a_repost_is_its_own_posting(self):
        """Same title, same zip, same account: two keys, two rows, two totals."""
        st = {"postings": {}, "daily": {}, "days_done": {}}
        jobs = [dict(indeed.parse_job_row("OLD", CELLS), posted="2026-11-04", status="Closed", budget=64.0),
                indeed.parse_job_row("NEW", CELLS)]
        wide = indeed.parse_report(_payload(
            _edge("OLD", "Verizon Sales Representative", "Fort Worth", "2026-11-04", 1329.95, 194),
            _edge("NEW", "Verizon Sales Representative", "Fort Worth", "2026-11-27", 142.21, 16, last="2026-11-29")))
        day = indeed.parse_report(_payload(
            _edge("NEW", "Verizon Sales Representative", "Fort Worth", "2026-11-27", 34.09, 7)))
        today = dt.date(2026, 11, 29)
        store.merge_account(st, "Peak Sales Strategies", jobs, wide, {"2026-11-28": day}, today,
                            final_before=today - dt.timedelta(days=1))
        ledger, daily = store.tables(st, dt.datetime(2026, 11, 29, 20, 0))
        keys = [r[0] for r in ledger[1:]]
        self.assertEqual(keys, ["verizonsalesrepresentative|76109|2026-11-27|peaksalesstrategies",
                                "verizonsalesrepresentative|76109|2026-11-04|peaksalesstrategies"])
        self.assertEqual([r[14] for r in ledger[1:]], [142.21, 1329.95])
        self.assertEqual(daily[1][:2] + daily[1][9:11],
                         ["verizonsalesrepresentative|76109|2026-11-27|peaksalesstrategies", "2026-11-28", 7, 34.09])
        self.assertEqual(st["days_done"]["Peak Sales Strategies"], [])      # yesterday is not final yet

    def test_two_accounts_same_ad_same_zip_same_day_stay_apart(self):
        """Pinnacle and Iron, Dallas 75217, 10/20: two keys, and the funnel
        (which SL History files without an account) goes to one of them only."""
        st = {"postings": {}, "daily": {}, "days_done": {}}
        cells = list(CELLS)
        cells[2] = "Verizon Retail Associate (Bilingual Spanish Required) Dallas, TX 75217 Dallas, TX 75217"
        cells[5] = "5 weeks ago October 20, 2026"
        today = dt.date(2026, 11, 29)
        for acct, jid, spend, applies in (("Iron Sales Group", "IRON", 968.78, 77),
                                          ("Pinnacle Growth Acquisitions", "PIN", 102.94, 8)):
            wide = indeed.parse_report(_payload(_edge(jid, "Verizon Retail Associate (Bilingual Spanish Required)",
                                                      "Dallas", "2026-10-20", spend, applies)))
            store.merge_account(st, acct, [indeed.parse_job_row(jid, cells)], wide, {}, today, final_before=today)
        f = {("verizonretailassociatebilingualspanishrequired", "dallas", "2026-10-20"):
             {"as_of": "2026-11-23", "apps": 77, "cl": 70, "frb": 30, "frs": 12, "srb": 4, "srs": 2, "tb": 2, "ts": 1}}
        ledger, _ = store.tables(st, dt.datetime(2026, 11, 29), f)
        by = {r[1]: r for r in ledger[1:]}
        self.assertEqual(len({r[0] for r in ledger[1:]}), 2)                       # two different keys
        self.assertEqual(by["Iron Sales Group"][24], 4)                           # SR Booked on the big one
        self.assertEqual(by["Pinnacle Growth Acquisitions"][24], "")              # and not copied onto the other
        self.assertEqual(by["Iron Sales Group"][14], 968.78)

    def test_yesterday_is_marked_done_only_once_it_is_final(self):
        st = {"postings": {}, "daily": {}, "days_done": {}}
        today = dt.date(2026, 11, 29)
        rows = indeed.parse_report(_payload(_edge("A", "T", "C", "2026-11-01", 5.0, 1)))
        store.merge_account(st, "Acct", [], rows, {"2026-11-26": rows, "2026-11-28": rows}, today,
                            final_before=today - dt.timedelta(days=1))
        self.assertEqual(st["days_done"]["Acct"], ["2026-11-26"])

    def test_a_posting_that_never_ran_is_left_out(self):
        st = {"postings": {}, "daily": {}, "days_done": {}}
        cells = list(CELLS)
        cells[3], cells[4] = "0 Applicants 0 New Matches", "Free Upgrade plan"
        store.merge_account(st, "Acct", [indeed.parse_job_row("DRAFT", cells)], [], {}, dt.date(2026, 11, 29),
                            final_before=dt.date(2026, 11, 28))
        self.assertEqual(len(store.tables(st, dt.datetime(2026, 11, 29))[0]), 1)     # header only

    def test_funnel_of_a_replaced_version_stops_the_day_before_its_repost(self):
        """Until 11/11 a reposted family's snapshots ran from the OLDEST posting
        and mixed both versions -- those days must not be read as the old ad's."""
        H = [["Snapshot", "Ad Title", "City", "Posted", "Apps", "Removed", "Sent to CL", "FR Booked", "FR Showed",
              "SR Booked", "SR Showed", "Trn Booked", "Trn Showed"],
             ["2026-11-05", "Event Marketing & Sales", "Fort Worth, TX", "2026-10-19", "90", "8", "82", "40", "18", "7", "4", "4", "1"],
             ["2026-11-10", "Event Marketing & Sales", "Fort Worth, TX", "2026-10-19", "120", "9", "111", "55", "25", "11", "6", "6", "2"],
             ["2026-11-20", "Event Marketing & Sales", "Fort Worth, TX", "2026-11-06", "60", "5", "55", "30", "14", "6", "3", "3", "1"]]
        f = store.funnel_by_posting(H)
        old = f[("eventmarketingsales", "fort worth", "2026-10-19")]
        self.assertEqual((old["as_of"], old["srb"]), ("2026-11-05", 7))
        self.assertEqual(f[("eventmarketingsales", "fort worth", "2026-11-06")]["srb"], 6)
        self.assertEqual(store._funnel_cells(old, 310.81)[8], round(310.81 / 7, 2))

    def test_a_repost_indeed_knows_about_cuts_the_old_funnel_before_sl_history_does(self):
        """Peak 11/27: SL History still files the family under 10/27 for a day
        or two after the repost -- those snapshots already hold the new ad's
        applicants, so the old ad's funnel must stop before 11/27."""
        H = [["2026-11-23", "Verizon Sales Representative", "Midlothian, TX", "2026-10-27", "300", "12", "288", "190", "105", "36", "24", "12", "7"],
             ["2026-11-29", "Verizon Sales Representative", "Midlothian, TX", "2026-10-27", "328", "12", "315", "198", "111", "39", "26", "13", "8"]]
        posts = {"OLD": {"title": "Verizon Sales Representative", "location": "Midlothian, TX 76065", "posted": "2026-10-27", "applicants": 305},
                 "NEW": {"title": "Verizon Sales Representative", "location": "Midlothian, TX 76065", "posted": "2026-11-27", "applicants": 23}}
        nxt = store.next_versions(posts)
        self.assertEqual(nxt, {("verizonsalesrepresentative", "midlothian", "2026-10-27"): "2026-11-27"})
        f = store.funnel_by_posting(H, nxt)[("verizonsalesrepresentative", "midlothian", "2026-10-27")]
        self.assertEqual((f["as_of"], f["srb"]), ("2026-11-23", 36))

    def test_days_wanted_covers_each_postings_life_and_skips_done(self):
        wide = indeed.parse_report(_payload(_edge("A", "T", "C", "2026-11-04", 10.0, 2, last="2026-11-06")))
        got = days_wanted(wide, dt.date(2026, 10, 17), dt.date(2026, 11, 29), {"2026-11-05"})
        self.assertEqual([d.isoformat() for d in got], ["2026-11-03", "2026-11-04", "2026-11-06", "2026-11-07"])



class Score(unittest.TestCase):
    """Cost per expected new start: spend / (applies x chance of a start)."""

    def _f(self, apps, cl, frb, frs, srb, srs, tb, ts):
        return {"as_of": "2026-11-29", "apps": apps, "cl": cl, "frb": frb, "frs": frs, "srb": srb, "srs": srs, "tb": tb, "ts": ts}

    def test_a_lucky_small_ad_does_not_beat_a_proven_one(self):
        today = dt.date(2026, 11, 29)
        big = {"id": "BIG", "f": self._f(305, 284, 178, 97, 35, 23, 11, 7), "applies": 305, "spend": 1844.74, "posted": "2026-10-27"}
        lucky = {"id": "LUCKY", "f": self._f(22, 20, 9, 5, 2, 1, 1, 1), "applies": 22, "spend": 300.0, "posted": "2026-11-01"}
        avg = {"id": "AVG", "f": self._f(2000, 1800, 1050, 530, 220, 128, 78, 37), "applies": 2000, "spend": 24000.0, "posted": "2026-10-20"}
        sc = store.scores([big, lucky, avg], today)
        self.assertLess(sc["BIG"][1], sc["LUCKY"][1])            # raw: lucky is $300 per start, big is $264 -- and stays ahead
        self.assertGreater(sc["LUCKY"][1], 300.0)                # one start out of 22 is not read as 4.5 per 100
        self.assertAlmostEqual(sc["BIG"][1], 1844.74 / (305 * sc["BIG"][0] / 100), delta=1.0)

    def test_too_new_or_too_small_is_not_scored(self):
        today = dt.date(2026, 11, 29)
        base = self._f(60, 55, 30, 15, 6, 4, 2, 1)
        items = [{"id": "NEW", "f": base, "applies": 60, "spend": 400.0, "posted": "2026-11-27"},
                 {"id": "SMALL", "f": self._f(8, 7, 4, 3, 1, 1, 0, 0), "applies": 8, "spend": 342.36, "posted": "2026-10-23"},
                 {"id": "NOFUNNEL", "f": None, "applies": 55, "spend": 1105.08, "posted": "2026-10-18"},
                 {"id": "OK", "f": base, "applies": 60, "spend": 400.0, "posted": "2026-11-10"}]
        self.assertEqual(sorted(store.scores(items, today)), ["OK"])

    def test_second_round_score_is_the_cost_of_one_second_round_booked(self):
        today = dt.date(2026, 11, 29)
        big = {"id": "BIG", "f": self._f(305, 284, 178, 97, 35, 23, 11, 7), "applies": 305, "spend": 1844.74, "posted": "2026-10-27"}
        none = {"id": "NONE", "f": self._f(40, 36, 20, 9, 0, 0, 0, 0), "applies": 40, "spend": 500.0, "posted": "2026-11-01"}
        avg = {"id": "AVG", "f": self._f(2000, 1800, 1050, 530, 220, 128, 78, 37), "applies": 2000, "spend": 24000.0, "posted": "2026-10-20"}
        sc = store.scores([big, none, avg], today)
        self.assertAlmostEqual(sc["BIG"][2], 1844.74 / 35, delta=4.0)      # a proven ad: close to its raw cost per second round
        self.assertLess(sc["BIG"][2], sc["BIG"][1])                        # a second round always costs less than a start who shows
        self.assertGreater(sc["NONE"][2], sc["BIG"][2])                    # no second rounds yet still gets a number, and a worse one
        self.assertEqual(len(store.LEDGER_HEAD), 34)                       # new columns go at the END: sheets read it by number
        self.assertEqual(store.LEDGER_HEAD[32:], ["Score", "2nd Round Score"])


class Mirror(unittest.TestCase):
    """mirror.py's guards -- the pieces that decide what is safe to copy."""

    def test_the_hub_copy_keeps_its_three_date_columns_formatted(self):
        """12/3: four rows of the hub copy showed date serials and the billing
        check lost Hawk's open ad. One updateCells per pass, rows 2..n, A:C."""
        from automations.ad_ledger import mirror
        u = mirror.date_format_request(777001, 128)["updateCells"]
        self.assertEqual(u["range"], {"sheetId": 777001, "startRowIndex": 1, "endRowIndex": 128,
                                      "startColumnIndex": 0, "endColumnIndex": 3})
        self.assertEqual(len(u["rows"]), 127)
        kinds = [c["userEnteredFormat"]["numberFormat"]["type"] for c in u["rows"][0]["values"]]
        self.assertEqual(kinds, ["DATE", "DATE_TIME", "DATE_TIME"])
        self.assertEqual(u["fields"], "userEnteredFormat.numberFormat", "the number format only: nothing else is touched")

    def test_only_carlos_rows_and_no_names_or_inbox(self):
        from automations.ad_ledger import mirror
        col_a = [["Manager"], ["Rafael Hidalgo"], ["Carlos Hidalgo"], ["Carlos Hidalgo"], ["Khalil Mansour"]]
        block = [["Carlos Hidalgo", "wk", "Peak", "inbox@example.com", "Verizon Sales Representative",
                  "Midlothian, TX", 34, 30, 2, "A Person; B Person", 46349],
                 ["Carlos Hidalgo", "wk", "", "", "TOTAL", "", 128]]
        rows = mirror.carlos_rows(col_a, block, first_row=3)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]), mirror.DATA_COLS)
        self.assertEqual((rows[0][3], rows[0][8], rows[0][9]), ("", "", ""))
        self.assertEqual((rows[0][4], rows[0][6], rows[0][10]), ("Verizon Sales Representative", 34, 46349))

    def test_an_empty_or_misshaped_tracker_is_never_copied_to_the_hub(self):
        from automations.ad_ledger import mirror
        head = ["Week Ending", "Date Posted", "Closed Date", "Indeed Account", "Active", "Ad Title", "Daily Budget"]
        good = [head] + [[46355, 46353.75, "", "Peak Sales Strategies", "Yes", "Verizon Sales Representative", 68]] * 12
        self.assertTrue(mirror.tracker_ok(good))
        self.assertFalse(mirror.tracker_ok([head]))                         # header only
        self.assertFalse(mirror.tracker_ok([["Loading..."]]))               # a formula mid-load
        self.assertFalse(mirror.tracker_ok([head] + [[46355, 46353.75, "", "Peak", "Yes", ""]] * 12))   # no titles
        self.assertFalse(mirror.tracker_ok([["Date Posted"] + head] + good[1:]))                        # columns shifted

    def test_a_tracker_still_loading_sends_only_its_typed_columns(self):
        from automations.ad_ledger import mirror
        row = [46355, 46353.75, "", "Peak Sales Strategies", "Yes", "Verizon Sales Representative", 68, "No",
               "Midlothian, TX 76065", 3, 23, 5.91, "", 0, 136.01]
        self.assertTrue(mirror.tracker_settled([["h"] * 15, row]))
        self.assertFalse(mirror.tracker_settled([["h"] * 15, row[:10] + ["Loading..."] + row[11:]]))
        self.assertFalse(mirror.tracker_settled([["h"] * 15, row[:11] + ["#REF!"] + row[12:]]))
        self.assertTrue(mirror.tracker_settled([["h"] * 15, row[:5] + ["#1 Verizon Rep"] + row[6:]]))   # a title is not an error


class Reopen(unittest.TestCase):
    """status.py picks its postings by ledger key and by nothing looser."""

    def test_targets_are_exactly_the_keys_asked_for(self):
        from automations.ad_ledger import status
        st = {"postings": {
            "OLD": {"account": "Peak Sales Strategies", "title": "Verizon Sales Representative", "zip": "76065",
                    "posted": "2026-10-27", "applicants": 305},
            "NEW": {"account": "Peak Sales Strategies", "title": "Verizon Sales Representative", "zip": "76065",
                    "posted": "2026-11-27", "applicants": 23},
            "GV": {"account": "Peak Sales Strategies", "title": "Entry Level Sales Representative \u2013 Verizon",
                   "zip": "76051", "posted": "2026-10-27", "applicants": 257}}}
        got = status.targets(st, ["entrylevelsalesrepresentativeverizon|76051|2026-10-27|peaksalesstrategies"])
        self.assertEqual([p["id"] for p in got["Peak Sales Strategies"]], ["GV"])     # not the twin titles in Midlothian
        with self.assertRaises(SystemExit):
            status.targets(st, ["verizonsalesrepresentative|76065|2026-10-28|peaksalesstrategies"])     # one day off = no match

    def test_survey_prompt_is_not_a_question(self):
        """2026-11-30: 'Help us improve' sits on the jobs list before any click; it must not read as Indeed asking."""
        from automations.ad_ledger import status
        self.assertEqual(status.new_questions(["Help us improve"], ["Help us improve"]), [])
        self.assertEqual(status.new_questions([], ["Help us improve"]), [])                 # it popped up mid-run
        self.assertEqual(status.new_questions(["Help us improve"], ["Help us improve", "Confirm your daily budget"]),
                         ["Confirm your daily budget"])


if __name__ == "__main__":
    unittest.main()
