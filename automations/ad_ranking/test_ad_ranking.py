"""Carlos's daily ad ranking page (2026-12-18). Made-up people only."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ad_ranking import build as B
from automations.ad_ranking import render as RN
from automations.ad_ranking import run as RUN

TODAY = dt.date(2026, 12, 18)
HEAD = ["Key", "Indeed Account", "Ad Title", "City", "Zip", "Posted", "Status", "Plan", "Daily Budget",
        "Applicants (Indeed)", "Impressions", "Clicks", "Apply Starts", "Applies", "Spend", "Cost / Apply",
        "First Day", "Last Activity", "Days With Spend", "Job Key", "Updated"]


def led(acct, title, city, zip_, posted, status="Open", budget="60", spend="900", last="2026-12-17", applies=""):
    return ["k", acct, title, city, zip_, posted, status, "Standard", budget, "", "", "", "", applies, spend, "",
            posted, last, "", "", "2026-12-18 4:28"]


LEDGER = [HEAD,
          led("Peak Sales Strategies", "Verizon Sales Representative", "Fort Worth", "76109", "2026-11-27",
              spend="1500"),
          led("Hawk Specialized Marketing", "AT&T Sales Representative", "Dallas", "75211", "2026-11-30",
              status="Flagged", budget="70", spend="1400"),
          led("Revolt Consulting Marketing", "Event Marketing & Sales Assistant (Spanish Needed)", "Dallas",
              "75216", "2026-12-03", status="Closed", spend="880", last="2026-12-17"),
          led("Market Minds", "Sales Consultant – Verizon", "Burleson", "76028", "2026-12-01", status="Closed",
              last="2026-12-15"),
          led("Kinetic Marketing Partners", "Verizon Enrollment Representative - Entry Level", "Irving", "75061",
              "2026-12-09", budget="85", spend="640"),
          led("Raw Sales Group Marketing", "Verizon Sales Representative", "Grand Prairie", "75051", "2026-12-14",
              budget="69", spend="400", applies="64")]


def ads():
    return B.ads_from_ledger(LEDGER, TODAY)


def by(ads_, acct):
    return next(a for a in ads_ if a["account"] == acct)


class Ledger(unittest.TestCase):
    def test_short_names(self):
        self.assertEqual(B.short_account("Peak Sales Strategies"), "Peak")
        self.assertEqual(B.short_account("Titanium TX"), "Titanium")
        self.assertEqual(B.short_account("Raw Sales Group Marketing"), "Raw")
        self.assertEqual(B.short_account("W Edge"), "W Edge")
        self.assertEqual(B.short_account("Market Minds"), "Market Minds")
        self.assertEqual(B.short_account("Kinetic Marketing Partners"), "Kinetic")

    def test_live_ads_and_yesterdays_closes(self):
        a = ads()
        self.assertEqual(sorted(x["account"] for x in a), ["Hawk", "Kinetic", "Peak", "Raw", "Revolt"])
        self.assertFalse(by(a, "Revolt")["live"])            # closed, spent yesterday: shown grayed
        self.assertTrue(by(a, "Hawk")["live"])               # flagged still runs
        self.assertTrue(by(a, "Kinetic")["raf"])
        self.assertTrue(by(a, "Raw")["new"] and not by(a, "Peak")["new"])

    def test_an_old_close_is_gone_even_when_its_last_activity_moves(self):
        # 12/19: an ad closed 12/14 read "Last Activity 12/18" and came back on the page
        rows = [HEAD] + [list(r) for r in LEDGER[1:]]
        for i, r in enumerate(rows[1:]):
            r[0] = "k%d" % i
        daily = [["Key", "Date", "Spend"], ["k0", "2026-12-17", "20"], ["k2", "2026-12-14", "65"],
                 ["k2", "2026-12-17", "0"]]
        spent = B.last_spend(daily)
        self.assertEqual(spent, {"k0": dt.date(2026, 12, 17), "k2": dt.date(2026, 12, 14)})
        self.assertNotIn("Revolt", [a["account"] for a in B.ads_from_ledger(rows, TODAY, spent)])
        daily.append(["k2", "2026-12-17", "4"])
        self.assertIn("Revolt", [a["account"] for a in B.ads_from_ledger(rows, TODAY, B.last_spend(daily))])

    def test_an_account_with_no_spend_for_days_is_named(self):
        a = ads()
        by(a, "Kinetic")["last"] = dt.date(2026, 12, 15)
        by(a, "Hawk")["last"] = dt.date(2026, 12, 15)          # flagged: the other line already says so
        self.assertEqual(RUN.quiet_accounts(a, TODAY), [("Kinetic", 1, dt.date(2026, 12, 15))])
        self.assertIn("Kinetic: no spend since Tuesday, December 15", " ".join(RUN.warnings(a, TODAY)))

    def test_budgets_leave_out_closed_and_keep_kinetic_apart(self):
        b = B.budgets(ads())
        self.assertEqual(b["mine"], (3, 60 + 70 + 69))
        self.assertEqual(b["raf"], (1, 85))
        self.assertEqual(b["all"], (4, 284))

    def test_one_window_per_posting_date(self):
        w = B.windows(ads(), TODAY)
        self.assertEqual(w[0], ("p112726", "11-27-2026", "01-15-2027"))
        self.assertEqual(len(w), 5)

    def test_an_older_ad_is_asked_for_in_pieces_the_site_will_answer(self):
        # 12/19: posted 10/27 .. 1/16 is 81 days, and past 62 the report has no table
        w = B.windows([{"posted": dt.date(2026, 10, 27)}, {"posted": dt.date(2026, 12, 1)}], dt.date(2026, 12, 19))
        self.assertEqual(w, [("p102726", "10-27-2026", "12-25-2026"), ("p102726", "12-26-2026", "01-16-2027"),
                             ("p120126", "12-01-2026", "01-16-2027")])
        day = lambda s: dt.datetime.strptime(s, "%m-%d-%Y").date()
        for age in range(0, 200, 7):
            today = dt.date(2026, 12, 19)
            w = B.windows([{"posted": today - dt.timedelta(days=age)}], today)
            self.assertTrue(all((day(b) - day(a)).days < B.MAX_WINDOW_DAYS for _l, a, b in w))
            self.assertEqual([(day(x[2]) + dt.timedelta(days=1)) for x in w[:-1]], [day(x[1]) for x in w[1:]])   # no gap, no day twice
            self.assertEqual((day(w[0][1]), day(w[-1][2])), (today - dt.timedelta(days=age), today + dt.timedelta(days=28)))


class Sources(unittest.TestCase):
    def test_the_call_list_is_read_off_the_org_tracker(self):
        from automations.ad_sales_board import names
        self.assertEqual((RUN.HUB_BOOK, RUN.CALL_LIST_TAB), (names.TRACKER_ID, "Call List"))


class Matching(unittest.TestCase):
    def test_subjects(self):
        hawk = by(ads(), "Hawk")
        kin = by(ads(), "Kinetic")
        self.assertTrue(B.subject_matches(B.norm("AT&T Sales Representative, Dallas, TX"), hawk))
        self.assertFalse(B.subject_matches(B.norm("AT&T Sales Representative (Spanish Required), Dallas, TX"), hawk))
        # Indeed's short subject with no city (Kinetic Irving, 12/17)
        self.assertTrue(B.subject_matches(B.norm("Verizon Enrollment Representative"), kin))

    def test_dump_rows_go_to_their_window_and_inbox(self):
        a = ads()
        h = ["Window", "Start", "End", "Email Inbox", "Email Subject Line", "Process Emails",
             "Second Interviews Booked", "Second Interviews Showed-up", "First Day of Training Booked"]
        rows = [["p113026", "", "", "jobs@hawkspecializedmarketing.com",
                 "[Action required] New application for AT&T Sales Representative, Dallas, TX", "100", "12", "8", "4"],
                ["p113026", "", "", "jobs@hawkspecializedmarketing.com",
                 "AT&T Sales Representative, Dallas, TX", "20", "2", "1", "0"],
                ["p112726", "", "", "jobs@hawkspecializedmarketing.com",     # other window
                 "AT&T Sales Representative, Dallas, TX", "500", "50", "50", "50"],
                ["p113026", "", "", "jobs@revoltconsultingmarketing.com",    # other account
                 "AT&T Sales Representative, Dallas, TX", "500", "50", "50", "50"]]
        f = B.from_dump(a, h, rows, log=lambda m: None)[by(a, "Hawk").key]
        self.assertEqual((f["apps"], f["s2"], f["s2s"], f["hire"]), (120, 14, 9, 4))
        # the second piece of the same posting's period adds on
        more = rows + [["p113026", "01-29-2027", "", "jobs@hawkspecializedmarketing.com",
                        "AT&T Sales Representative, Dallas, TX", "0", "3", "0", "2"]]
        f = B.from_dump(a, h, more, log=lambda m: None)[by(a, "Hawk").key]
        self.assertEqual((f["apps"], f["s2"], f["s2s"], f["hire"]), (120, 17, 9, 6))

    def test_a_person_goes_to_the_ad_they_applied_to_after_it_was_posted(self):
        a = ads()
        cl = [["CARLOS HIDALGO", "Ann", "Test", "ann@example.com", "15550001111", "0", "Indeed",
               "12/01/2026 9:00 AM", "[Action required] New application for AT&T Sales Representative, Dallas, TX"],
              ["CARLOS HIDALGO", "Bo", "Test", "bo@example.com", "15550002222", "0", "Indeed",
               "11/20/2026 9:00 AM", "AT&T Sales Representative, Dallas, TX"],              # before the posting
              ["Rafael Hidalgo", "Cy", "Test", "cy@example.com", "15550003333", "0", "Indeed",
               "12/01/2026 9:00 AM", "AT&T Sales Representative, Dallas, TX"]]              # Raf's office
        idx = B.call_list_index(cl)
        self.assertEqual(B.person_ad(idx, "ANN@example.com", "", "", "", a)["account"], "Hawk")
        self.assertEqual(B.person_ad(idx, "", "(555) 000-1111", "", "", a)["account"], "Hawk")   # by phone
        self.assertIsNone(B.person_ad(idx, "bo@example.com", "", "", "", a))
        self.assertIsNone(B.person_ad(idx, "cy@example.com", "", "", "", a))
        # an offer is matched on what they had applied to by that day
        self.assertIsNone(B.person_ad(idx, "ann@example.com", "", "", "", a, by=dt.date(2026, 11, 30)))

    def test_offers_are_past_days_and_upcoming_is_today_on(self):
        a = ads()
        cl = [["CARLOS HIDALGO", "Ann", "Test", "ann@example.com", "", "0", "Indeed", "12/01/2026 9:00 AM",
               "AT&T Sales Representative, Dallas, TX"],
              ["CARLOS HIDALGO", "Dee", "Test", "dee@example.com", "", "0", "Indeed", "12/02/2026 9:00 AM",
               "Verizon Sales Representative, Fort Worth, TX"]]
        idx = B.call_list_index(cl)
        pull = [["2026-12-10", B.L_OFFER, "Ann", "Test", "ann@example.com", ""],
                ["2026-12-11", B.L_OFFER, "Ann", "Test", "ann@example.com", ""],     # same person once
                ["2026-12-18", B.L_OFFER, "Dee", "Test", "dee@example.com", ""],     # today: not yet
                ["2026-12-18", B.L_2ND, "Dee", "Test", "dee@example.com", ""],
                ["2026-12-17", B.L_2ND, "Ann", "Test", "ann@example.com", ""],       # yesterday: not upcoming
                ["2026-12-21", B.L_START, "Ann", "Test", "ann@example.com", ""],
                ["2026-12-21", B.L_START, "Zed", "Nobody", "zed@example.com", ""]]   # on no ad
        p = B.people_counts(pull, idx, a, TODAY, log=lambda m: None)
        self.assertEqual(p[by(a, "Hawk").key], {"off": 1, "up2": 0, "upst": 1})
        self.assertEqual(p[by(a, "Peak").key], {"off": 0, "up2": 1, "upst": 0})


class Numbers(unittest.TestCase):
    def test_counts_always_add_up(self):
        a = ads()
        k = by(a, "Peak").key
        f = {k: {"s2": 30, "s2s": 15, "hire": 8, "hs": 2}}
        m = by(B.metrics(a, f, {k: {"off": 5, "up2": 4, "upst": 6}}), "Peak")
        self.assertEqual((m["due2"], m["due_st"], m["sched"], m["off"]), (26, 2, 6, 8))   # a hire is an offer
        # more upcoming than the report can hold: never below what already showed
        m = by(B.metrics(a, f, {k: {"off": 9, "up2": 25, "upst": 9}}), "Peak")
        self.assertEqual((m["due2"], m["due_st"], m["sched"]), (15, 2, 6))
        self.assertEqual(m["due_st"] + m["sched"], m["hire"])

    def test_ranked_by_cost_per_2nd_with_new_and_kinetic_apart(self):
        a = ads()
        f = {by(a, "Peak").key: {"s2": 30}, by(a, "Hawk").key: {"s2": 10}, by(a, "Revolt").key: {"s2": 20},
             by(a, "Kinetic").key: {"s2": 20}, by(a, "Raw").key: {"s2": 3}}
        S = B.sections(B.metrics(a, f, {}))
        self.assertEqual([x["account"] for x in S["mine"]], ["Revolt", "Peak", "Hawk"])   # $44, $50, $140
        self.assertEqual([x["account"] for x in S["new"]], ["Raw"])
        self.assertEqual([x["account"] for x in S["raf"]], ["Kinetic"])

    def test_new_ads_are_in_cost_order_too_and_no_spend_is_not_free(self):
        rows = LEDGER + [led("Magma Inc Marketing", "Sales Associate", "Irving", "75062", "2026-12-15", spend="200"),
                         led("Ascendra", "Sales Associate", "Euless", "76040", "2026-12-17", spend="0")]
        a = B.ads_from_ledger(rows, TODAY)
        f = {by(a, "Raw").key: {"s2": 4}, by(a, "Magma").key: {"s2": 4}, by(a, "Ascendra").key: {"s2": 1}}
        m = B.metrics(a, f, {})
        self.assertEqual([x["account"] for x in B.sections(m)["new"]], ["Magma", "Raw", "Ascendra"])   # $50, $100, unread
        self.assertIsNone(B.cost_per(by(m, "Ascendra"), "s2"))
        self.assertEqual(B.cost_per(by(m, "Raw"), "applies"), 6.25)

    def test_an_ad_is_ranked_the_morning_it_turns_seven_days_old(self):
        self.assertEqual(B.moving_up(ads()), [(dt.date(2026, 12, 21), 1)])        # Raw, posted Monday 12/14
        for day, new in ((20, True), (21, False)):
            self.assertEqual(by(B.ads_from_ledger(LEDGER, dt.date(2026, 12, day)), "Raw")["new"], new)


    def test_totals_add_counts_and_average_costs_over_all_the_money(self):
        a = ads()
        f = {by(a, "Peak").key: {"s2": 30, "s2s": 15, "hire": 8, "hs": 2}, by(a, "Hawk").key: {"s2": 10, "s2s": 9},
             by(a, "Revolt").key: {"s2": 20, "s2s": 6, "hire": 1}}
        S = B.sections(B.metrics(a, f, {by(a, "Peak").key: {"off": 11, "up2": 4, "upst": 6}}))["mine"]
        t = B.totals(S)
        self.assertEqual((t["s2"], t["s2s"], t["due2"], t["hire"], t["off"], t["hs"], t["due_st"], t["sched"]),
                         (60, 30, 56, 9, 12, 2, 3, 6))
        self.assertEqual(t["budget"], sum(x["budget"] for x in S if x["live"]))      # closed ads spend nothing a day
        self.assertLess(t["budget"], sum(x["budget"] for x in S))
        money = sum(x["spend"] for x in S)
        self.assertAlmostEqual(t["cost"]["s2"], money / 60)
        self.assertAlmostEqual(t["cost"]["hire"], money / 9)                          # Hawk's money counts too
        # an account the sweep could not read: its bookings never make the rest look cheaper
        unread = B.Ad(S[0], spend=0.0, s2=100)
        self.assertAlmostEqual(B.totals(list(S) + [unread])["cost"]["s2"], money / 60)
        self.assertEqual(B.totals([unread])["cost"], {"s2": None, "hire": None, "applies": None})


class RafPays(unittest.TestCase):
    def test_kinetic_is_off_the_page_from_1_2(self):
        # Carlos 2027-01-02: "the ads on kinetic you can remove from the list"
        self.assertIn("Kinetic", [a["account"] for a in B.ads_from_ledger(LEDGER, dt.date(2027, 1, 1))])
        self.assertNotIn("Kinetic", [a["account"] for a in B.ads_from_ledger(LEDGER, dt.date(2027, 1, 2))])
        self.assertFalse(B.retired("Kinetic", dt.date(2027, 1, 5), dt.date(2027, 1, 6)))   # a new posting shows
        self.assertFalse(B.retired("Peak", dt.date(2026, 12, 1), dt.date(2027, 1, 6)))

    def test_maverick_is_rafs_from_12_21_only(self):
        self.assertTrue(B.raf_pays("Kinetic", dt.date(2026, 12, 9)))
        self.assertFalse(B.raf_pays("Maverick", dt.date(2026, 12, 14)))   # Carlos's AT&T Sales Rep
        self.assertTrue(B.raf_pays("Maverick", dt.date(2026, 12, 22)))
        self.assertFalse(B.raf_pays("Peak", dt.date(2026, 12, 22)))


class FirstDays(unittest.TestCase):
    def test_from_noon_todays_first_days_have_come(self):
        morning, afternoon = RUN.labels_for(TODAY), RUN.labels_for(TODAY, starts_done=True)
        self.assertEqual(morning(TODAY), [B.L_2ND, B.L_START])
        self.assertEqual(afternoon(TODAY), [B.L_2ND])          # today's 2nds can still be ahead
        self.assertEqual(afternoon(TODAY + dt.timedelta(days=1)), [B.L_2ND, B.L_START])
        self.assertEqual(afternoon(TODAY - dt.timedelta(days=1)), [B.L_OFFER])


class Page(unittest.TestCase):
    def test_a_total_row_under_each_table_with_two_or_more_ads(self):
        html = RN.page_html(B.metrics(ads(), {}, {}), dt.datetime(2026, 12, 18, 5, 20))
        self.assertEqual(html.count('<tr class="tot">'), 1)          # one new ad and one Kinetic ad need none
        mine = html.split("Your ads <small>")[1].split("<h2>")[0]
        self.assertTrue(mine.split('<tr class="tot">')[1].endswith("</tr></table>\n"))
        self.assertIn("<b>Total / average</b><span>3 ads</span>", mine)

    def test_every_table_has_the_same_columns_with_cpa_last(self):
        a = ads()
        html = RN.page_html(B.metrics(a, {by(a, "Raw").key: {"apps": 70, "f1": 30, "s2": 8}}, {}),
                            dt.datetime(2026, 12, 18, 5, 20))
        self.assertEqual(html.count("<th>Daily<br>budget</th><th>CPA</th></tr>"), 3)
        self.assertEqual(html.count("Cost per<br>2nd booked"), 3)
        self.assertNotIn("Applicants</th>", html)
        self.assertNotIn("1sts<br>booked", html)
        new = html.split("Too new to rank")[1].split("<h2>")[0]
        self.assertIn("1 moves up Monday, December 21", new)
        self.assertIn('<td class="k">$50</td><td>8</td>', new)
        self.assertIn('<td class="cd">$69</td><td>$6.25</td></tr>', new)

    def test_columns_colors_and_closed(self):
        a = ads()
        k = by(a, "Peak").key
        m = B.metrics(a, {k: {"s2": 30, "s2s": 15, "hire": 8, "hs": 2}}, {k: {"off": 11, "up2": 4, "upst": 6}})
        html = RN.page_html(m, dt.datetime(2026, 12, 18, 5, 20), ["<b>flag</b>"], "Spend through Thursday.")
        for want in ("Showed /<br>scheduled", "Scheduled<br>to start", "Hires booked<br>of offered",
                     "15/26", 'class="y">58%', "8/11", 'class="g">73%', "2/2", 'class="x">100%',
                     '<em class="cl">closed</em>', "Raf pays (1)", "Raf pays for these <small>Kinetic</small>", "$199</b> a day",
                     "Too new to rank", "<b>flag</b>", "Spend through Thursday."):
            self.assertIn(want, html)


class Down(unittest.TestCase):
    def test_a_down_ad_gets_a_light_red_title_box(self):
        a = ads()
        by(a, "Kinetic")["last"] = dt.date(2026, 12, 15)        # account quiet = paused
        RUN.mark_down(a, TODAY)
        self.assertTrue(by(a, "Hawk")["down"])                    # Flagged
        self.assertTrue(by(a, "Kinetic")["down"])
        self.assertFalse(by(a, "Peak")["down"])
        self.assertFalse(by(a, "Revolt")["down"])                 # closed is gray, not red
        m = B.metrics(a, {}, {})
        html = RN.page_html(m, dt.datetime(2026, 12, 18, 5, 20))
        self.assertEqual(html.count('<td class="ad dn">'), 2)
        self.assertIn('<td colspan="2" class="ad dn">', RN.table([by(m, "Hawk")], ranks=False))
        self.assertIn("Ad is down", html)


DAILY = [["Key", "Date", "Spend"]]
CARDS = {"Hawk Specialized Marketing": "4242", "Peak Sales Strategies": "PayPal", "Kinetic Marketing Partners": "5555"}


class Drop(unittest.TestCase):
    """The 5:00 build: the plain page into the texted PDF, and Carlos's Slack
    copy (cards in brackets) to his DM when anything is down."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pages = {}
        self.dms = []
        self.clock = dt.datetime(2026, 12, 18, 5, 0)
        from automations.text_bundles import config as C
        for p in (mock.patch.object(C, "ROOT", self.tmp / "bundles"), mock.patch.object(RUN, "OUT_DIR", self.tmp),
                  mock.patch.object(RUN, "SLACK_STATE", self.tmp / "slack_state.json"),
                  mock.patch.object(RUN, "_now", side_effect=lambda: self.clock),
                  mock.patch.object(RUN, "read_ledger", return_value=(LEDGER, DAILY)),
                  mock.patch.object(RUN, "read_cards", return_value=dict(CARDS)),
                  mock.patch.object(RUN, "dm_carlos", side_effect=lambda png, text: self.dms.append((png, text))),
                  mock.patch.object(RN, "render_png", side_effect=self._fake_png)):
            p.start()
            self.addCleanup(p.stop)

    def _fake_png(self, page, out):
        from PIL import Image
        Image.new("RGB", (40, 40), "white").save(out)
        self.pages[Path(out).name] = page
        return Path(out)

    def _gather(self):
        a = ads()
        RUN.mark_down(a, TODAY)
        return mock.patch.object(RUN, "gather", return_value=(B.metrics(a, {}, {}), [], ""))

    def test_it_goes_in_the_morning_pdf_once(self):
        from automations.text_bundles import store as ST
        with self._gather() as g:
            self.assertEqual(RUN.main(["--drop"]), 0)
            self.assertEqual(RUN.main(["--drop"]), 0)                 # the next tick stops early
        g.assert_called_once()
        got = ST.parts("morning", TODAY)
        self.assertEqual(list(got), ["ad_ranking"])
        self.assertEqual(len(self.dms), 1)                            # Hawk is flagged: his copy went once

    def test_the_texted_picture_never_shows_a_card(self):
        with self._gather():
            RUN.main(["--drop"])
        plain = self.pages["ad_ranking_2026-12-18.png"]
        slack = self.pages["ad_ranking_2026-12-18_slack.png"]
        self.assertNotIn("(4242)", plain)
        self.assertNotIn("(PayPal)", plain)
        self.assertNotIn("( ) after the account", plain)
        self.assertIn("Hawk (4242), Dallas 75211", slack)            # table row and the flagged box
        self.assertIn("Peak (PayPal)", slack)
        self.assertIn("( ) after the account", slack)
        png, text = self.dms[0]
        self.assertEqual(png.name, "ad_ranking_2026-12-18_slack.png")
        self.assertIn("Hawk (4242)", text)
        self.assertIn("this morning", text)

    def test_after_the_pdf_went_it_is_never_texted_alone(self):
        from automations.text_bundles import store as ST
        ST.mark_sent("morning", TODAY)
        with mock.patch.object(RUN, "gather") as g, mock.patch.object(ST, "late_send") as late:
            self.assertEqual(RUN.main(["--drop", "--slack", "off"]), 0)
        g.assert_not_called()
        late.assert_not_called()

    def test_after_the_pdf_went_his_slack_copy_still_goes(self):
        from automations.text_bundles import store as ST
        ST.mark_sent("morning", TODAY)
        with self._gather():
            self.assertEqual(RUN.main(["--drop"]), 0)
        self.assertEqual(ST.parts("morning", TODAY), {})
        self.assertEqual(len(self.dms), 1)

    def test_nothing_down_sends_nothing_and_builds_nothing_extra(self):
        from automations.text_bundles import store as ST
        ST.mark_sent("morning", TODAY)
        with mock.patch.object(RUN, "ledger_down", return_value=[]), mock.patch.object(RUN, "gather") as g:
            self.assertEqual(RUN.main(["--drop"]), 0)
        g.assert_not_called()
        self.assertEqual(self.dms, [])

    def test_evening_only_for_an_account_the_last_picture_did_not_show(self):
        self.clock = dt.datetime(2026, 12, 18, 21, 45)
        RUN._save_slack_state({"down": ["Hawk", "Kinetic", "Peak", "Raw"]})
        with self._gather() as g:
            self.assertEqual(RUN.main(["--drop"]), 0)
        g.assert_not_called()                                         # nothing new: no build, no DM
        self.assertEqual(self.dms, [])
        RUN._save_slack_state({"down": ["Kinetic"]})
        with self._gather():
            self.assertEqual(RUN.main(["--drop"]), 0)
        self.assertEqual(len(self.dms), 1)
        self.assertIn("tonight", self.dms[0][1])
        from automations.text_bundles import store as ST
        self.assertEqual(ST.parts("morning", TODAY), {})              # the evening never drops


class Cards(unittest.TestCase):
    def test_the_payment_method_on_the_billing_page(self):
        from automations.ad_ledger import cards as CD
        page = ("We couldn't process your invoice payment. Update your payment method to activate account.\n"
                "Update payment method\nPayment method\nVISA ending in 4242\nTransaction history\n"
                "Payment of Invoice #X  VISA ending in 9999")
        self.assertEqual(CD.parse_card(page), "4242")
        self.assertEqual(CD.parse_card("Payment method\nPayPal\nTransaction history"), "PayPal")
        self.assertEqual(CD.parse_card("Payment method\nMastercard •••• 4455"), "4455")
        self.assertIsNone(CD.parse_card("Sign in to Indeed"))
        # a PayPal promo above the heading does not beat the card under it
        self.assertEqual(CD.parse_card("Update your payment method\nPay with PayPal today\nPayment method\n"
                                       "VISA ending in 4242"), "4242")
        self.assertEqual(CD.label("4242"), "4242")
        self.assertEqual(CD.label("4111111111114242"), "")            # never more than the last four

    def test_paypal_payments_matched_to_the_bank_feed(self):
        # Carlos 2027-01-02: "cross reference with all of my charges that way you
        # can include the card next to where it says PayPal"
        from automations.ad_ledger import cards as CD
        page = ("Transaction history\nDate\nActivity\n1/2/2027\nPayment of Invoice #USI27-00000002\n501.79\n"
                "12/31/2026\nDecember advertising: Invoice #USI27-00000002\nSponsored Jobs\n(501.79)\nDownload\n"
                "12/25/2026\nPayment of Invoice #USI26-00000001\n551.33\n"
                "12/14/2026\nPayment of Invoice #USI26-00000000\n1,533.11\nPayment method\nPayment method\nPayPal")
        pays = CD.parse_payments(page)
        self.assertEqual([p["invoice"] for p in pays], ["USI27-00000002", "USI26-00000001", "USI26-00000000"])
        self.assertEqual(pays[2]["amount"], 1533.11)
        self.assertEqual(CD.parse_card(page), "PayPal")
        feed = [["", "Date", "Description", "Category", "Amount", "Account", "Account #", "Institution",
                 "Full Description"],
                ["", "12/27/2026", "x", "", "-$551.33", "Biz card", "4242", "Bank", "PAYPAL *INDEED INC I800 TX"],
                ["", "12/28/2026", "x", "", "-$533.35", "Biz card", "4242", "Bank", "PAYPAL *INDEED INC I800 TX"],
                ["", "12/28/2026", "x", "", "-$533.35", "Checking", "1111", "Bank", "PAYPAL *INDEED INC I800 TX"],
                ["", "12/16/2026", "x", "", "-$1,533.11", "Other", "9999", "Bank", "Indeed USI26-00000000"],
                ["", "12/29/2026", "x", "", "-$1.00", "Other", "9999", "Bank", "ONLINE JOB ADS INDEED"]]
        ch = CD.bank_charges(feed)
        self.assertEqual(len(ch), 4)                                   # the $1 card check is left out
        cards = {"A": {"card": "PayPal", "payments": pays},
                 "B": {"card": "PayPal", "payments": [{"date": "2026-12-27", "invoice": "USI26-00000003", "amount": 533.35}]},
                 "C": {"card": "PayPal", "payments": [{"date": "2026-12-27", "invoice": "USI26-00000004", "amount": 533.35}]},
                 "D": {"card": "4242", "payments": [{"date": "2026-12-25", "invoice": "USI26-00000005", "amount": 551.33}]}}
        got = CD.match_paypal(cards, ch)
        self.assertEqual(got["A"], {"card": "4242", "paid": "2026-12-25", "invoice": "USI26-00000001"})
        self.assertEqual(sorted([got["B"]["card"], got["C"]["card"]]), ["1111", "4242"])   # one charge each
        self.assertNotIn("D", got)                                     # not a PayPal account
        cards["A"]["via"] = got["A"]
        self.assertEqual(CD.tab_card(cards["A"], dt.date(2027, 1, 2)), "PayPal 4242")
        self.assertEqual(CD.tab_card(cards["A"], dt.date(2027, 2, 2)), "PayPal")     # too old to say
        self.assertEqual(CD.tab_card(cards["D"]), "4242")
        self.assertEqual(CD.label("PayPal 4242"), "PayPal 4242")
        self.assertEqual(CD.label("PayPal 4111111111114242"), "")
        # switching from PayPal to a card drops the old PayPal card
        CD.remember(cards, "A", {"card": "4242", "payments": []})
        self.assertNotIn("via", cards["A"])
        self.assertEqual(len(cards["A"]["payments"]), 3)              # a read with none keeps the last ones

    def test_when_the_sweep_reads_a_card(self):
        from automations.ad_ledger import cards as CD
        now = dt.datetime(2026, 12, 29, 4, 10)
        fresh = {"card": "4242", "read": "2026-12-28 21:10"}
        self.assertTrue(CD.due(fresh, alert=True, now=now))            # held: read it every sweep
        self.assertFalse(CD.due(fresh, alert=False, now=now))
        self.assertTrue(CD.due(dict(fresh, alert=True), alert=False, now=now))   # the sweep after a hold
        self.assertTrue(CD.due({"card": "4242", "read": "2026-12-20 04:10"}, alert=False, now=now))
        self.assertTrue(CD.due(None, alert=False, now=now))
        c = {"X": {"card": "4242", "read": "2026-12-20 04:10"}}
        self.assertFalse(CD.remember(c, "X", {"card": None, "status": "walled"}))
        self.assertEqual(c["X"]["card"], "4242")                       # a failed read keeps the last good card


if __name__ == "__main__":
    unittest.main()
