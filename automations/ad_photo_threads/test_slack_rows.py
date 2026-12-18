"""Valeria's 1st rounds read off Ana's Slack replies, not the sheet (10/22).

    python -m unittest automations.ad_photo_threads.test_slack_rows
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.ad_photo_threads import collect, config

DAY = dt.date(2026, 10, 21)


class SlackRowTest(unittest.TestCase):
    def test_name_ad_verdict_stars(self):
        r = collect.slack_row(
            "Devin Hyatt – AT&amp;T Team Member – YES – 1:15 – :star::star::star::star:☆ (4/5)\n"
            "Customer service experience.", DAY)
        self.assertEqual(r[config.COL_NAME], "Devin Hyatt")
        self.assertEqual(r[config.COL_TITLE], "AT&T Team Member")
        self.assertEqual(r[config.COL_QUALIFY], "Qualify")
        self.assertEqual(r[config.COL_STARS], "4")
        self.assertEqual(r[config.COL_DATE], "10/21/2026")

    def test_old_format_has_no_ad(self):
        r = collect.slack_row("*Leeann Rolon – NO – 1:15 PM –* :star:*️*:star:*️*\n*Summary:* ...", DAY)
        self.assertEqual(r[config.COL_NAME], "Leeann Rolon")
        self.assertEqual(r[config.COL_TITLE], "")
        self.assertEqual(r[config.COL_QUALIFY], "Disqualify")
        self.assertEqual(r[config.COL_STARS], "2")

    def test_verdict_left_out(self):
        r = collect.slack_row("Ivonne Zarate – Entry Level Sales Account Assistant – 4:15 – :star::star::star:", DAY)
        self.assertEqual(r[config.COL_TITLE], "Entry Level Sales Account Assistant")
        self.assertEqual(r[config.COL_QUALIFY], "")

    def test_time_line_before_the_name(self):
        r = collect.slack_row("3:00\n*Sheyla Garcia – YES – 3:00 PM –* :star:", DAY)
        self.assertEqual(r[config.COL_NAME], "Sheyla Garcia")

    def test_chatter_is_no_row(self):
        self.assertIsNone(collect.slack_row("Thank you!", DAY))
        self.assertIsNone(collect.slack_row("running 5 min late - sorry", DAY))


class MultiSlackRowTest(unittest.TestCase):
    """Salik's threads (10/23 on): several candidates per reply."""

    def rows(self, text):
        return [(r[config.COL_NAME], r[config.COL_TITLE], r[config.COL_QUALIFY],
                 r[config.COL_STARS]) for r in collect.multi_slack_rows(text, DAY)]

    def test_double_slash_job_then_ad(self):
        self.assertEqual(self.rows(
            "1:20\nShanell Robinson//Property office//Entry Level AT&amp;T Team Member"
            "//Start ASAP//2:<star://Schedule:yes>\n\n"
            "Janay Stanback//Floor Supervisor United Airline//AT&amp;T Retail Sales Associate"
            "//:star:3//Start ASAP//Schedule:yes\nZekaryah-tech issue reschedule requested"),
            [("Shanell Robinson", "Entry Level AT&T Team Member", "Qualify", "2"),
             ("Janay Stanback", "AT&T Retail Sales Associate", "Qualify", "3")])

    def test_double_slash_ad_after_start(self):
        self.assertEqual(self.rows(
            "Tanisha Mason//McDonalds//Start ASAP//:star:2//Entry Level Sales Representative AT&amp;T//Schedule:yes"),
            [("Tanisha Mason", "Entry Level Sales Representative AT&T", "Qualify", "2")])

    def test_double_slash_no_ad_is_blank(self):
        self.assertEqual(self.rows(
            "Quante Malone//Package Handler Fed-ex//:star:3//start within a week//Schedule Yes"),
            [("Quante Malone", "", "Qualify", "3")])

    def test_job_glued_to_name(self):
        self.assertEqual(self.rows(
            ":white_check_mark:Natacha Nze- Accounting//AT&T Retail Sales Associate//:star::star:\n"
            ":white_check_mark:Aamaron Lewis-Esthetician//Entry Level AT&T Team Member//:star::star:"),
            [("Natacha Nze", "AT&T Retail Sales Associate", "Qualify", "2"),
             ("Aamaron Lewis", "Entry Level AT&T Team Member", "Qualify", "2")])

    def test_pipes(self):
        self.assertEqual(self.rows(
            "*9.45*\n• Alyssa Bartsch - canvassing for the election - can start ASAP- :x: not a good fit"
            "  ||  Entry Level AT&T Team Member\n"
            "• Chiyu Keyser (CC)- bilingual - can start two weeks - Qualified :white_check_mark: 4:star:"
            " || _Event Sales &amp; Marketing Assistant_"),
            [("Alyssa Bartsch", "Entry Level AT&T Team Member", "Disqualify", ""),
             ("Chiyu Keyser", "Event Sales & Marketing Assistant", "Qualify", "4")])

    def test_their_job_is_not_the_ad(self):
        self.assertEqual(self.rows(
            ":white_check_mark:Jane Doe // 4:star://Medical Assistant // ASAP // Schedule Yes"
            "//Entry Level AT&amp;T Team Member"),
            [("Jane Doe", "Entry Level AT&T Team Member", "Qualify", "4")])

    def test_xx_is_turned_down_not_a_name(self):
        self.assertEqual(self.rows("XX Jane Doe//Customer Service//\nXxavi Roe//Retail//AT&T Sales Agent"),
                         [("Jane Doe", "", "Disqualify", ""),
                          ("Xxavi Roe", "AT&T Sales Agent", "", "")])

    def test_hopped_off_and_reschedule_are_no_interview(self):
        self.assertEqual(self.rows(
            "1pm\n:white_check_mark:Jane Doe//Billing//:star: 2//Schedule Yes\n"
            ":x: Ann Roe//Hopped Off\n:x:Bo Poe//Hop off\n"
            ":x: Cy Loe // Hop Off - Improper Meeting Etiquette\n"
            ":x: Di Moe-hop off//AT&amp;T Retail Sales Associate //\n"
            ":double_vertical_bar: Ed Noe // Reschedule Requested - Camera Issue\n"
            "Fay Hoe//Driving, rescheduled"),
            [("Jane Doe", "", "Qualify", "2")])

    def test_valeria_line_is_not_multi(self):
        self.assertEqual(self.rows("Devin Hyatt – AT&amp;T Team Member – YES – 1:15 – :star:"), [])
        self.assertEqual(self.rows("no one showed up"), [])

    def test_salik_thread_names(self):
        rx = config.office("salik")["sources"][0]["thread_re"]
        for t in ("*FIRST ROUND INTERVIEW THREAD 11/16*", "*FIRST ROUND THREAD 11.13*",
                  "*FIRST ROUND THREAD: 10/23*",
                  # 11/20-12/1 went out under these and nobody was read (Maddie 12/14).
                  "*First round interviews thread 11/19*", "*1ST ROUND INTERVIEW THREAD 11/25*",
                  "*1ST ROUND THREAD 11/30*", "*FIRST ROUNDS THREAD 12/1*"):
            self.assertTrue(rx.search(t), t)
        self.assertFalse(rx.search("*Lucy Second Round Scorecards* — Friday, Nov 20"))



class LabeledRowsTest(unittest.TestCase):
    """Aya + Haytham, in-house since November (Camila 11/24)."""

    def test_aya_job_ad(self):
        rows = collect.labeled_slack_rows(
            "12:30\nAna lopez :white_check_mark:/marketing/mor4e handson/3 weeks/3 star/"
            "job ad New application for AT&amp;T Representative, Carmel, IN,\n"
            "Bea ruiz:x:/different schedule/JOB AD NO AD\n"
            "Cara Diaz:white_check_mark:/plasma center/2 weeks/3 stars", DAY)
        self.assertEqual([r[config.COL_NAME] for r in rows],
                         ["Ana lopez", "Bea ruiz", "Cara Diaz"])
        self.assertEqual(rows[0][config.COL_TITLE], "AT&T Representative, Carmel, IN")
        self.assertEqual(rows[0][config.COL_STARS], "3")
        self.assertEqual(rows[0][config.COL_QUALIFY], "Qualify")
        self.assertEqual(rows[1][config.COL_TITLE], "")
        self.assertEqual(rows[1][config.COL_QUALIFY], "Disqualify")
        self.assertEqual(rows[2][config.COL_TITLE], "")

    def test_haytham_job_title(self):
        rows = collect.labeled_slack_rows(
            "2:20 pm\n\n"
            "• Dana Smith-  :x:Commute too far! *Job Title:* Customer Sales Associate (Spanish Required)\n"
            "• Eli Jones - Owns Moving company, ASAP, Job Title: Event Marketing &amp; Sales "
            "Assistant:white_check_mark: (5:star:)", DAY)
        self.assertEqual([r[config.COL_NAME] for r in rows], ["Dana Smith", "Eli Jones"])
        self.assertEqual(rows[0][config.COL_TITLE], "Customer Sales Associate (Spanish Required)")
        self.assertEqual(rows[0][config.COL_QUALIFY], "Disqualify")
        self.assertEqual(rows[1][config.COL_TITLE], "Event Marketing & Sales Assistant")
        self.assertEqual(rows[1][config.COL_STARS], "5")

    def test_haytham_line_without_job_title_is_blank(self):
        rows = collect.labeled_slack_rows("1:20 pm\n\n• Fay Brown- :x: was busy doing something else", DAY)
        self.assertEqual([(r[config.COL_NAME], r[config.COL_TITLE]) for r in rows], [("Fay Brown", "")])

    def test_haytham_job_board_ad_without_label(self):
        # 12/14: the ad behind "Handshake /", no "Job Title:" -- was blank.
        rows = collect.labeled_slack_rows(
            "2:40 pm\n\n"
            "• Pat Example - Health technician. MBA. 2 WEEKS. Handshake / Business Management "
            "Trainee:white_check_mark: (5:star:)\n"
            "• Sam Sample- :x:Out of state! Handshake / Business Manager - Entry Level", DAY)
        self.assertEqual([(r[config.COL_NAME], r[config.COL_TITLE]) for r in rows],
                         [("Pat Example", "Handshake / Business Management Trainee"),
                          ("Sam Sample", "Handshake / Business Manager - Entry Level")])

    def test_haytham_job_title_with_job_board_keeps_the_ad(self):
        # Read as a plain "Job Title:" it was cut at the "/" -> "Handshake".
        rows = collect.labeled_slack_rows(
            "• Lee Doe - ASAP, Job Title: Handshake / Sales Trainee:white_check_mark: (4:star:)", DAY)
        self.assertEqual(rows[0][config.COL_TITLE], "Handshake / Sales Trainee")

    def test_chat_is_not_a_row(self):
        self.assertEqual(collect.labeled_slack_rows("<@U0BG6LK4JJH> for tmr", DAY), [])


if __name__ == "__main__":
    unittest.main()


class ColonRowsTest(unittest.TestCase):
    """Tre (Elexa, 12/1 on): "Name: notes :emoji: N:star:. Ad, City Tx"."""

    def rows(self, text):
        return [(r[config.COL_NAME], r[config.COL_TITLE], r[config.COL_QUALIFY],
                 r[config.COL_STARS]) for r in collect.colon_slack_rows(text, DAY)]

    def test_two_per_reply_ad_last(self):
        text = ("*2:00pm\n*Marquis Kniesh:* exp security at airport/full time/asap. "
                ":white_check_mark:2:star:. AT&amp;T Team Member, Spring Tx  \n"
                "*Tasha Johnson:* exp Account Treasurer/full time/asap. :x:not a good fit, "
                "overqualified. Customer Service Agent, Cypress Tx  \n")
        self.assertEqual(self.rows(text), [
            ("Marquis Kniesh", "AT&T Team Member, Spring Tx", "Qualify", "2"),
            ("Tasha Johnson", "Customer Service Agent, Cypress Tx", "Disqualify", "")])

    def test_no_ad_and_emoji_right_after_name(self):
        text = ("1:40pm\nJacob Baba::x:commute too far.  Customer Accoutn rep, Houston tx \n"
                "*Evelyn Bonilla: exp receptionist/full time/asap*. :white_check_mark:2:star:. (Forgot ss)")
        self.assertEqual(self.rows(text), [
            ("Jacob Baba", "Customer Accoutn Representative, Houston tx", "Disqualify", ""),
            ("Evelyn Bonilla", "", "Qualify", "2")])

    def test_ad_on_next_line_and_late_join(self):
        text = ("*9:45*\n*Korsheunta Green:* customer service exp / Full time / ASAP. "
                ":white_check_mark:2:star:\nCustomer Service Agent ? Cypress TX\n"
                "*Kaelob Rooney(late join): exp Truck Driver 4 years/full time/ January*. :x:")
        self.assertEqual(self.rows(text), [
            ("Korsheunta Green", "Customer Service Agent ? Cypress TX", "Qualify", "2"),
            ("Kaelob Rooney", "", "Disqualify", "")])

    def test_not_a_person(self):
        self.assertEqual(self.rows("2:20pm\nno shows\nNO SHOW FOR 3PM\n<@U045Z8N0ZQC>"), [])


class SlotRepliesTest(unittest.TestCase):
    """Kash 12/7: one reply per time slot, first names, a "Job ad:" line."""
    D = dt.date(2026, 12, 8)

    def rows(self, text):
        from automations.ad_photo_threads import collect, config
        return [(r[config.COL_NAME], r[config.COL_TITLE], r[config.COL_QUALIFY], r["_ts"])
                for r in collect.slot_slack_rows(text, self.D, "1.2")]

    def test_trailer_line_covers_the_reply(self):
        got = self.rows("9am\nLindsey:x: Left Zoom early\n"
                        "Kaylee:white_check_mark:Child care, open schedule\n"
                        "Job ad: Entry Level AT&amp;T Associate")
        self.assertEqual(got, [("Lindsey", "Entry Level AT&T Associate", "Disqualify", "1.2"),
                               ("Kaylee", "Entry Level AT&T Associate", "Qualify", "1.2")])

    def test_header_lines_split_the_reply(self):
        got = self.rows("10am\n*Job ad:* Sales Rep\nAna:white_check_mark: x\n"
                        "Job ad: Retail Associate\nCamden(Acie) :x: part time only")
        self.assertEqual([(n, t) for n, t, _, _ in got],
                         [("Ana", "Sales Rep"), ("Camden", "Retail Associate")])

    def test_no_ad_line_blank_title_and_no_show_skipped(self):
        self.assertEqual(self.rows("8am\nNo Show"), [])
        self.assertEqual([t for _, t, _, _ in self.rows("8am\nErik:white_check_mark: ok")], [""])

    def test_angle_brackets_position_and_unknown(self):
        # Kash 12/7-12/11: "Job ad: <...>" opened a "<...>" thread per ad.
        got = self.rows("1pm\nAna:white_check_mark: x\n"
                        "Job ad:&lt;AT&amp;T Sales Representative&gt;\n"
                        "Bo:white_check_mark: y\n"
                        "Job ad: &lt;AT&amp;T Entry Level Associate position&gt;\n"
                        "Cy:x: no\nJob ad: &lt;Unknown&gt;")
        self.assertEqual([(n, t) for n, t, _, _ in got],
                         [("Ana", "AT&T Sales Representative"),
                          ("Bo", "AT&T Entry Level Associate"), ("Cy", "")])

    def test_day_counts_only_with_a_job_ad_line(self):
        from automations.ad_photo_threads import collect
        self.assertFalse(collect.has_slot_ad("9am\nKaylee:white_check_mark: job in retail"))
        self.assertTrue(collect.has_slot_ad("9am\nKaylee:white_check_mark: x\nJob ad: Sales Rep"))


class BoldSlotRowsTest(unittest.TestCase):
    """Kash 12/8 (Violeta): "*Name:* notes", the ad as the bare line under it."""
    D = dt.date(2026, 12, 8)
    REPLY = ("*8:00*\n*Bryan Mills:* customer service, bar / Full time / 2 weeks notice.\n"
             "AT&amp;T Entry Level Associate ? Newark TX:white_check_mark:2:star:\n"
             "*Melody Wallace:* postal service management exp / Full time.:x:not a good fit\n"
             "AT&amp;T Enrollment Associate ? Fort Worth TX\n"
             "*Kaydran Brown (alex):* front desk / Full time / ASAP.:white_check_mark:3:star:\n"
             "Entry Level Customer Associate - AT&amp;T Sales")

    def rows(self, text):
        from automations.ad_photo_threads import collect, config
        return [(r[config.COL_NAME], r[config.COL_TITLE], r[config.COL_QUALIFY],
                 r[config.COL_STARS], r["_ts"])
                for r in collect.bold_slot_rows(text, self.D, "1.2")]

    def test_name_line_then_ad_line(self):
        self.assertEqual(self.rows(self.REPLY), [
            ("Bryan Mills", "AT&T Entry Level Associate ? Newark TX", "Qualify", "2", "1.2"),
            ("Melody Wallace", "AT&T Enrollment Associate ? Fort Worth TX", "Disqualify", "", "1.2"),
            ("Kaydran Brown", "Entry Level Customer Associate - AT&T Sales", "Qualify", "3", "1.2")])

    def test_nickname_in_brackets_is_the_zoom_name(self):
        # Kash 12/8: "*Kaydran Brown (alex):*" was "Alex Brown" on the Zoom,
        # so the crop never found the tile.
        from automations.ad_photo_threads import collect, config
        alts = {r[config.COL_NAME]: r["_alt"]
                for r in collect.bold_slot_rows(self.REPLY, self.D, "1.2")}
        self.assertEqual(alts["Kaydran Brown"], ["Alex Brown", "Alex"])
        self.assertEqual(alts["Bryan Mills"], [])
        self.assertEqual(collect._nickname_alts("Kaydran Brown", "alex smith"), ["Alex Smith"])
        self.assertEqual(collect._nickname_alts("Kaydran Brown", "2nd interview"), [])

    def test_no_show_and_eod_have_nobody(self):
        self.assertEqual(self.rows("*9:00* No show"), [])
        self.assertEqual(self.rows("*EOD*"), [])

    def test_turns_the_day_on_without_a_job_ad_line(self):
        from automations.ad_photo_threads import collect
        self.assertTrue(collect.has_bold_slot(self.REPLY))
        self.assertFalse(collect.has_bold_slot("9am\nKaylee:white_check_mark: x"))
        # Lucia's first-name lines still read the old way, not as bold rows.
        self.assertEqual(collect.slot_slack_rows(self.REPLY, self.D), [])
