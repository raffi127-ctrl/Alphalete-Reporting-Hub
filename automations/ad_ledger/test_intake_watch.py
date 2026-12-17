"""intake_watch.judge on made-up sheets. Run:
.venv/bin/python -m unittest automations.ad_ledger.test_intake_watch"""
import datetime as dt
import unittest

from automations.ad_ledger import intake_watch as W

NOW = dt.datetime(2026, 12, 1, 14, 45)          # a Tuesday
T_HEAD = ["Week Ending", "Date Posted", "Closed Date", "Indeed Account", "Active", "Ad Title", "Daily Budget",
          "Premium", "Location", "Days Live", "Ad Pull", "Ad CPA", "Cost / 2nd Booked", "Days Down", "Ad Spend"]
L_HEAD = ["Key", "Indeed Account", "Ad Title", "City", "Zip", "Posted", "Status", "Plan", "Daily Budget",
          "Applicants (Indeed)", "Impressions", "Clicks", "Apply Starts", "Applies", "Spend", "Cost / Apply",
          "First Day", "Last Activity", "Days With Spend", "Job Key", "Updated"]
D_HEAD = ["Key", "Date", "Indeed Account", "Ad Title", "City", "Zip", "Impressions", "Clicks", "Apply Starts",
          "Applies", "Spend", "Job Key"]


def trow(account, title, loc, posted, pull, closed="", week="12/6/2026"):
    return [week, posted, closed, account, "No" if closed else "Yes", title, "$60", "No", loc, "2", str(pull)]


def lrow(account, title, city, zp, posted, applicants, applies, status="Open", read="2026-12-01 14:26"):
    key = "%s|%s|%s|%s" % (W.store.squeeze(title), zp, posted, W.store.squeeze(account))
    return [key, account, title, city, zp, posted, status, "Standard", "60", str(applicants), "0", "0", "0",
            str(applies), "0", "", posted, posted, "1", "jk", read]


def drow(key, day, applies):
    return [key, day, "", "", "", "", "0", "0", "0", str(applies), "0", "jk"]


def srow(inbox_name, title, city, pull, days=(), week="2026-11-30"):
    r = ["Carlos Hidalgo", "", inbox_name, "", title, city, str(pull), "0", "", "", week] + [""] * 24
    for i, v in enumerate(days):
        r[W.DAY_COL0 + i] = str(v)
    return r


S_HEAD = ["Manager", "Week", "Account", "", "Ad Title", "City", "Pull", "To Call List", "", "", "Week Start"]
HAWK = ("Hawk Specialized Marketing", "AT&T Sales Representative")
REVOLT = ("Revolt Consulting Marketing", "AT&T Sales Representative")


def sheets(hawk_pull=0, hawk_indeed=21, hawk_posted="11/30/2026 1:23 PM", read="2026-12-01 14:26", extra_data=()):
    tracker = [T_HEAD,
               trow(REVOLT[0], REVOLT[1], "Dallas, TX 75220", "11/5/2026 9:45 AM", 183),
               trow(HAWK[0], HAWK[1], "Dallas, TX 75211", hawk_posted, hawk_pull),
               trow("Iron Sales Group", "Old Ad", "Dallas, TX 75206", "11/4/2026 10:00 AM", 0,
                    closed="11/25/2026 7:02 PM", week="11/29/2026")]
    ledger = [L_HEAD,
              lrow(REVOLT[0], REVOLT[1], "Dallas", "75220", "2026-11-05", 190, 183, read=read),
              lrow(HAWK[0], HAWK[1], "Dallas", "75211", "2026-11-30", hawk_indeed, min(hawk_indeed, 15), read=read)]
    rk = ledger[1][0]
    daily = [D_HEAD, drow(rk, "2026-11-30", 9), drow(rk, "2026-12-01", 4)]
    data = [S_HEAD, srow("Revoltconsulting Marketing", REVOLT[1], "Dallas, TX", 10, days=(6, 4))] + list(extra_data)
    return tracker, ledger, daily, data


class Never(unittest.TestCase):
    def test_new_ad_with_applicants_and_no_pull_is_told(self):
        r = W.judge(*sheets(), {}, NOW)
        self.assertEqual([a["kind"] for a in r["alerts"]], ["never"])
        t = r["alerts"][0]["text"]
        self.assertIn("AT&amp;T Sales Representative", t)      # Slack's escaping; it shows as AT&T
        self.assertIn("Hawk Specialized Marketing", t)
        self.assertIn("Dallas, TX 75211", t)
        self.assertIn("21 applicants", t)
        self.assertIn("0 from this account this week", t)
        self.assertNotIn("@", t)
        self.assertEqual(r["checked"], 2)

    def test_the_other_account_with_the_same_title_and_city_is_left_alone(self):
        r = W.judge(*sheets(), {}, NOW)
        self.assertNotIn("Revolt", r["alerts"][0]["text"])
        self.assertEqual(len(r["alerts"]), 1)

    def test_too_few_applicants_or_too_new_says_nothing(self):
        self.assertEqual(W.judge(*sheets(hawk_indeed=4), {}, NOW)["alerts"], [])
        self.assertEqual(W.judge(*sheets(hawk_posted="12/1/2026 1:00 PM"), {}, NOW)["alerts"], [])

    def test_other_titles_from_the_same_inbox_are_named(self):
        x = [srow("Hawkspecialized Marketing", "Some Other Ad", "DeSoto, TX", 5, days=(5,))]
        t = W.judge(*sheets(extra_data=x), {}, NOW)["alerts"][0]["text"]
        self.assertIn("5 from this account's other ads this week", t)

    def test_arriving_ad_is_quiet(self):
        x = [srow("Hawkspecialized Marketing", HAWK[1], "Dallas, TX", 12, days=(8, 4))]
        self.assertEqual(W.judge(*sheets(hawk_pull=12, extra_data=x), {}, NOW)["alerts"], [])


class Stopped(unittest.TestCase):
    def _s(self, days, pull=40, y_applies=7):
        tr, le, da, sd = sheets(hawk_pull=pull, extra_data=[
            srow("Hawkspecialized Marketing", HAWK[1], "Dallas, TX", sum(days), days=days),
            srow("Hawkspecialized Marketing", HAWK[1], "Dallas, TX", 40, days=(9, 9, 9, 9, 4), week="2026-11-23")])
        da.append(drow(le[2][0], "2026-11-30", y_applies))
        return tr, le, da, sd

    def test_a_full_day_on_indeed_with_nothing_arriving_is_told(self):
        r = W.judge(*self._s((0, 0)), {}, NOW)
        self.assertEqual([a["kind"] for a in r["alerts"]], ["stopped"])
        self.assertIn("7 applicants yesterday", r["alerts"][0]["text"])

    def test_something_today_or_yesterday_is_quiet(self):
        self.assertEqual(W.judge(*self._s((0, 2)), {}, NOW)["alerts"], [])
        self.assertEqual(W.judge(*self._s((3, 0)), {}, NOW)["alerts"], [])

    def test_a_slow_day_on_indeed_is_quiet(self):
        self.assertEqual(W.judge(*self._s((0, 0), y_applies=2), {}, NOW)["alerts"], [])

    def test_a_pull_the_feed_cannot_match_is_skipped_not_alarmed(self):
        r = W.judge(*sheets(hawk_pull=40), {}, NOW)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(len(r["skipped"]), 1)


class Guards(unittest.TestCase):
    def test_an_old_indeed_read_is_not_judged(self):
        r = W.judge(*sheets(read="2026-11-30 14:26"), {}, NOW)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(len(r["skipped"]), 2)

    def test_the_4am_read_still_counts_until_the_9pm_one(self):
        """Two reads a day since 2026-12-17: the alert must not go quiet from 4pm to 9pm."""
        self.assertGreaterEqual(W.STALE_HOURS, 21 - 4 + 1)

    def test_a_loading_tracker_is_not_judged(self):
        tr, le, da, sd = sheets()
        tr[1][10] = "Loading..."
        r = W.judge(tr, le, da, sd, {}, NOW)
        self.assertEqual((r["alerts"], r["checked"]), ([], 0))
        self.assertIn("loading", r["note"])

    def test_every_ad_at_zero_is_the_feed_reloading(self):
        """2026-12-03: the feed arrived without its numbers and all 19 ads read 0."""
        tracker, ledger, daily, data = sheets()
        tracker[1][10] = "0"                                     # Revolt, 190 on Indeed
        tracker.insert(2, trow("W Edge", "AT&T Wireless Associate", "Keller, TX 76248", "11/2/2026 2:00 PM", 0))
        got = W.judge(tracker, ledger, daily, data, {}, NOW)
        self.assertEqual((got["alerts"], got["checked"]), ([], 0))
        self.assertIn("reloading", got["note"])

    def test_no_block_for_this_week_is_not_judged(self):
        tr, le, da, sd = sheets()
        r = W.judge(tr, le, da, [S_HEAD], {}, NOW)
        self.assertEqual(r["alerts"], [])
        self.assertIn("no block", r["note"])

    def test_an_ad_missing_from_the_ledger_is_skipped(self):
        tr, le, da, sd = sheets()
        r = W.judge(tr, le[:2], da, sd, {}, NOW)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(len(r["skipped"]), 1)

    def test_newest_block_is_found_when_it_is_not_on_top(self):
        tr, le, da, sd = sheets()
        tr = [tr[0], tr[3], tr[1], tr[2]]
        self.assertEqual(len(W.judge(tr, le, da, sd, {}, NOW)["alerts"]), 1)

    def test_closed_rows_are_ignored(self):
        tr, le, da, sd = sheets()
        tr[2][2] = "12/1/2026 2:00 PM"
        self.assertEqual(W.judge(tr, le, da, sd, {}, NOW)["alerts"], [])


class Telling(unittest.TestCase):
    def test_told_once_a_day_then_again_the_next_day(self):
        s = sheets()
        r = W.judge(*s, {}, NOW)
        st = W.told({}, r, [r["alerts"][0]["key"]], NOW.date())
        self.assertEqual(W.judge(*s, st, NOW)["alerts"], [])
        tr, le, da, sd = sheets(read="2026-12-02 06:26")
        sd.append(srow("Revoltconsulting Marketing", REVOLT[1], "Dallas, TX", 0))
        again = W.judge(tr, le, da, sd, st, dt.datetime(2026, 12, 2, 7, 45))
        self.assertEqual(len(again["alerts"]), 1)
        self.assertIn("Still broken (day 2)", again["alerts"][0]["text"])

    def test_coming_back_is_said_once(self):
        s = sheets()
        r = W.judge(*s, {}, NOW)
        st = W.told({}, r, [r["alerts"][0]["key"]], NOW.date())
        x = [srow("Hawkspecialized Marketing", HAWK[1], "Dallas, TX", 12, days=(8, 4))]
        ok = sheets(hawk_pull=12, extra_data=x)
        back = W.judge(*ok, st, NOW)
        self.assertEqual(len(back["recovered"]), 1)
        self.assertIn("reaching ApplicantStream again", back["recovered"][0]["text"])
        st = W.told(st, back, [back["recovered"][0]["key"]], NOW.date())
        self.assertEqual(W.judge(*ok, st, NOW)["recovered"], [])

    def test_a_closed_broken_ad_closes_its_alert(self):
        tr, le, da, sd = sheets()
        r = W.judge(tr, le, da, sd, {}, NOW)
        st = W.told({}, r, [r["alerts"][0]["key"]], NOW.date())
        tr[2][2] = "12/1/2026 3:00 PM"
        back = W.judge(tr, le, da, sd, st, NOW)
        self.assertIn("no longer open", back["recovered"][0]["text"])

    def test_nothing_is_cleared_while_part_of_the_board_could_not_be_read(self):
        tr, le, da, sd = sheets()
        r = W.judge(tr, le, da, sd, {}, NOW)
        st = W.told({}, r, [r["alerts"][0]["key"]], NOW.date())
        self.assertEqual(W.judge(tr, le[:2], da, sd, st, NOW)["recovered"], [])


class Sending(unittest.TestCase):
    def _go(self, state, s, now=NOW, fail=()):
        sent, logs = [], []

        def say(text):
            if any(f in text for f in fail):
                raise RuntimeError("slack said no")
            sent.append(text)
        r = W.judge(*s, state, now)
        return W.send(state, r, now, say=say, log=logs.append), sent, logs

    def test_each_broken_ad_goes_out_once_and_is_remembered(self):
        st, sent, _ = self._go({}, sheets())
        self.assertEqual(len(sent), 1)
        self.assertIn("*Ad alert*", sent[0])
        self.assertNotIn("**", sent[0])          # Slack's own bold, not markdown's
        st, sent, _ = self._go(st, sheets())
        self.assertEqual(sent, [])

    def test_a_send_that_fails_is_tried_again_next_pass(self):
        st, sent, logs = self._go({}, sheets(), fail=("Hawk",))
        self.assertEqual((sent, st), ([], {}))
        self.assertIn("NOT sent", logs[0])
        st, sent, _ = self._go(st, sheets())
        self.assertEqual(len(sent), 1)

    def test_nothing_goes_out_before_eight(self):
        early = dt.datetime(2026, 12, 2, 7, 5)
        tr, le, da, sd = sheets(read="2026-12-02 06:26")
        sd.append(srow("Revoltconsulting Marketing", REVOLT[1], "Dallas, TX", 0))
        st, sent, logs = self._go({}, (tr, le, da, sd), now=early)
        self.assertEqual((sent, st), ([], {}))
        self.assertIn("held until 8:00", logs[0])
        st, sent, _ = self._go(st, (tr, le, da, sd), now=dt.datetime(2026, 12, 2, 8, 5))
        self.assertEqual(len(sent), 1)

    def test_the_group_is_carlos_and_the_maddie_who_answers(self):
        self.assertEqual(W.PEOPLE, ("U046G04P5LG", "U09HN07PPU5"))
        self.assertNotIn("U0AN0E5LQ92", W.PEOPLE)

    def test_cleared_goes_out_once_too(self):
        st, sent, _ = self._go({}, sheets())
        x = [srow("Hawkspecialized Marketing", HAWK[1], "Dallas, TX", 12, days=(8, 4))]
        st, sent, _ = self._go(st, sheets(hawk_pull=12, extra_data=x))
        self.assertEqual(len(sent), 1)
        self.assertIn("Ad alert cleared", sent[0])
        st, sent, _ = self._go(st, sheets(hawk_pull=12, extra_data=x))
        self.assertEqual((sent, st), ([], {}))


class Accounts(unittest.TestCase):
    def test_inbox_names_match_their_accounts_and_no_one_elses(self):
        ok = [("Hawk Specialized Marketing", "Hawkspecialized Marketing"), ("W Edge", "Wedgestrategies"),
              ("Iron Sales Group", "Ironsalesteam"), ("Peak Sales Strategies", "Peaksalesstrategiestx"),
              ("Market Minds", "Marketminds Tx"), ("Ascendra", "Ascendraacquisitions"),
              ("New Ascendra", "Ascendraacquisitions"), ("Raw Sales Group Marketing", "Rawsalesgroup Marketing")]
        for a, b in ok:
            self.assertTrue(W._same_account(a, b), (a, b))
        for a, b in [("Hawk Specialized Marketing", "Hausspecialized Marketing"),
                     ("Magma Inc Marketing", "Marketminds Tx"), ("Market Minds", "Magmainc Marketing")]:
            self.assertFalse(W._same_account(a, b), (a, b))


if __name__ == "__main__":
    unittest.main()
