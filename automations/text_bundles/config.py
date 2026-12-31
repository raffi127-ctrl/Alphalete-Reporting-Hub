"""Text bundles: several morning texts sent as ONE PDF (Carlos 2026-11-27).

    "can all of these be posted in one pdf file? in the morning. NDS Tracker,
     today's 1st/2nd-round schedule, Customer Churn and Revenue Board, 2nd
     rounds and new starts by leader"            -> "morning", both chains, 7:30
                                                    (6:30-7:30 since 11/29, below)
    "Lets post these all at once in one PDF file as well: AT&T and Verizon
     Week 1s, AT&T teams week so far, AT&T and Verizon Weeks 1-4"
                                                 -> "weeks", A Players only, 11:30

HOW: each report still builds on its own clock, but its text route points at a
bundle token ("BUNDLE:<bundle>:<part>") instead of a chat. text_post sees the
token and DROPS the picture/text into today's bundle folder on Lucy 2
(store.py) instead of texting. The bundle's own agent (run.py, launchd
com.alphalete.text-bundles) stitches what arrived into one PDF at its tick and
queues ONE text per chat through the normal text outbox. A part that is still
missing makes the early ticks wait; the FINAL tick sends whatever is there. A
part that lands after the bundle went out is texted on its own (never lost).

To take a report back out of a bundle: put its chat(s) back in its route.
Python 3.9-safe (Lucy 2).
"""
from __future__ import annotations

from pathlib import Path

from automations.b2b_dispositions.config import TEXT_GROUP_ALL, TEXT_GROUP_ATT

ROOT = Path(__file__).resolve().parents[2] / "output" / "text_bundles"
PREFIX = "BUNDLE:"
TEXT_CAMPAIGN = "TEXT BUNDLES"          # b2b_dispositions.config.TEXT_ROUTES key

ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
MON_SAT = [0, 1, 2, 3, 4, 5]
MON_FRI = [0, 1, 2, 3, 4]


def token(bundle: str, part: str) -> str:
    return "%s%s:%s" % (PREFIX, bundle, part)


# parts: (part id, label, weekdays it is EXPECTED -- a missing expected part
# holds the early ticks, unless its report marked it empty for today
# (store.mark_none: Carlos's schedule on a day with nothing booked); it is
# still included on any day it shows up).
# Order here = page order in the PDF.
BUNDLES = {
    "morning": {
        "label": "Morning Reports",
        "groups": [TEXT_GROUP_ALL, TEXT_GROUP_ATT],
        "weekdays": ALL_DAYS,
        # EARLIER (Carlos 2026-11-29: "If possible are you able to get the
        # morning reports earlier?"). Was 7:30/7:45/8:00/8:30. Now it goes at
        # the first tick that has every page, and 7:30 -- the old FIRST tick --
        # is the final one. The pages were moved up to match: the 1st/2nd-round
        # schedule reads at 6:00 (recruiting_day_texts carlos morning_at), the
        # 2nd rounds by leader at 6:00 (second-round-leaders-daily), the NDS
        # chain starts at the first report boundary after 6:00 once the NDS
        # extract is fresh (schedule start_on_time), and the tracker is taken
        # from the Country Trackers thread the moment it posts (FETCH_FROM).
        # AT&T's Tableau refresh is the floor: the NDS Tracker posted between
        # 5:54 and 7:10 on 9 of the 10 mornings before this change.
        "ticks": [(6, 30), (6, 45), (7, 0), (7, 15), (7, 30)],     # last = final
        "parts": [
            ("tracker", "NDS Tracker", ALL_DAYS),
            ("schedule", "Today's 1st/2nd-round schedule", MON_SAT),
            # Carlos 2026-12-11, the Teams board: "Add that to the morning file.
            # Also add the NDS percentages on the board: the NDS sales board
            # week-to-date and the NDS sales board yesterday." Nothing drops
            # them: run.board_pages puts them in as the PDF goes, so they are
            # never waited for and never texted alone.
            ("day_board", "NDS Sales Board — Yesterday", []),
            ("week_board", "NDS Sales Board — Week to Date", []),
            ("pct_on_board", "NDS % On Board", []),
            ("teams_board", "NDS Teams Board", []),
            # Carlos 2026-12-14: "Make something like this ... include this in
            # the morning file. Today's should show where everyone finished
            # Monday - Sunday" -- reps in tier sections with customers, lines
            # and revenue (nds_metrics.leaderboard), dropped with the Revenue
            # Board. Monday's page = the week that just closed.
            ("team_leaderboard", "NDS Team Leaderboard", ALL_DAYS),
            # Carlos 2026-12-14: "Are you able to include Jairo, Coltens and
            # khalils 'team leader board'?" -- counted on Lucy 1, drawn on Lucy 2
            # (nds_metrics.owner_leaders), a page per owner (PAGE_PER_IMAGE).
            ("owner_leaders", "Owners — Team Leaderboards", ALL_DAYS),
            ("customer_churn", "NDS Customer Churn", ALL_DAYS),
            # Carlos 2026-12-06 ("lets add to the morning report you send via
            # text"): the owners' Wireless Churn picture (Non-BYOD | BYOD |
            # combined + tier charts), built on Lucy 2 off Tableau's views by
            # the owner_churn_morning report right after the NDS chain;
            # nds_metrics.owner_churn marks it none on a failed build.
            ("owner_churn", "Owners — Wireless Churn", ALL_DAYS),
            # Carlos 2026-12-10, "the activation board that includes me, jairo,
            # Khalil, Atef, and Raf": "Let's include it in the morning reports
            # file." Built on Lucy 1 (owner_weeks_pdf), drawn on Lucy 2; a
            # failed build marks it none (nds_metrics.owner_weeks).
            ("owner_weeks", "Owners — Activation Rate by Week Ending", ALL_DAYS),
            ("revenue_board", "NDS Revenue Board", ALL_DAYS),
            # Carlos 2026-12-10: "the NDS activation report and revenue
            # overview that you send in the NDS metrics thread, let's add that
            # into the morning thread ... in that file that you send". The
            # thread's own picture, dropped with the two NDS boards above.
            ("activation_combined", "NDS Activation Report + Revenue Overview", []),
            # Carlos 2026-12-14: "lets have these replace the ones we currently
            # send starting tomorrow. Add to the morning file and on the nds
            # metrics thread" -- the four-week team boards, $ (lines) in one
            # table (nds_metrics.team_activation). activation_combined above is
            # retired (never waited for; only a by-hand --with puts it in).
            ("team_activation_week", "NDS Activation Report + Revenue — by Team", ALL_DAYS),
            # Carlos 2026-12-14: "i like this one too so lets add it to the nds
            # metrics thread and the morning file" -- the last 6 weeks'
            # activation rate by team (nds_metrics.team_activation.build).
            ("activation_by_team", "NDS Activation Rate by Week Ending — by Team", ALL_DAYS),
            ("team_rep_activation", "NDS Activation Report + Revenue — Each Team", ALL_DAYS),
            # Carlos 2026-12-22, a phone screenshot of the Vantura board's 'NDS
            # Activation by WE' tab: "Let's add this screenshot to the morning
            # file right under one of the activation reports" -- under the last of them
            # (the team group above stays together). Shot by
            # nds_metrics right after the morning order-log rewrite
            # (activation_week_tab.render_png); a failed shot marks it none.
            ("activation_by_we", "NDS Activation by Week Ending", ALL_DAYS),
            # Sundays too since 2026-12-20 (Carlos 12/19: "Let's do it this way
            # every morning"; 12/20: "There's reporting a missing in the
            # morning file today"): it had stayed Mon-Sat.
            ("second_rounds", "2nd rounds & new starts by leader", ALL_DAYS),
            # Carlos 2026-12-18, his Indeed ads ranked by cost per 2nd round
            # (the PDF built for him 12/17): "Remake this every morning and add
            # to the morning files in the Aplayers text chain". Built on Lucy 2
            # at 5:00 by automations.ad_ranking; never waited for, and A Players
            # only (GROUP_ONLY): the leaders' chain gets the file without it.
            ("ad_ranking", "Indeed Ads — Carlos, ranked by cost per 2nd round", []),
            # Carlos 2026-12-31, Val's old Daily Update post ("include it in the
            # morning daily file ... Before you resend in the morning just make
            # sure check because it's probably been updated by then"): the
            # latest day's 2nd rounds + next week's starts, rebuilt at 5:45 after
            # a fresh Daily Update pass (daily_update_fill.new_hires_post).
            # Never waited for; A Players only (GROUP_ONLY), like his ads page.
            ("new_hires", "New hires (Daily Update) + next week's starts", []),
        ],
    },
    "weeks": {
        "label": "Week Tables",
        "groups": [TEXT_GROUP_ALL],
        "weekdays": MON_FRI,
        "ticks": [(11, 35), (11, 45), (12, 0)],
        "parts": [
            ("nds_week1", "AT&T Week 1s", MON_FRI),
            ("vz_week1", "Verizon Week 1s", MON_FRI),
            # Built by run.py at send time (the NDS Sales Board's Teams box).
            ("teams", "AT&T teams, week so far", []),
            ("nds_weeks", "AT&T Weeks 1-4", MON_FRI),
            ("vz_weeks", "Verizon Weeks 1-4", MON_FRI),
        ],
    },
}


# THE 1PM REDO (Carlos 2026-12-30: "by 1pm tableau should always have updated
# again. can you redo the morning file everyday at 1pm and resend it on the a
# players text chain"). That morning's file went at 6:30 with Tuesday only part
# loaded in Tableau (the NDS Tracker had 44 of Tuesday's 1,157 lines). Every page
# that comes off Tableau is rebuilt from 13:00 -- Lucy 2: nds_churn_redo, then
# nds_metrics_redo (`--redo redo`, which also shoots the NDS Tracker); Lucy 1:
# the owners' pages with `--bundle redo` -- and the file goes to A Players only,
# "(1pm update)" after the date. `base`: a page this bundle did not get (not
# rebuilt -- the schedule, 2nd rounds, the ads -- or its rebuild failed) is taken
# from that morning's file, so the file is always whole; only the rebuilt pages
# are waited for. `boards`: the NDS Sales Board pages as in the morning. `late`
# False: a page that lands after it went is NOT texted by itself.
REDO_REBUILT = ("tracker", "team_leaderboard", "owner_leaders", "customer_churn",
                "owner_churn", "owner_weeks", "revenue_board", "team_activation_week",
                "activation_by_team", "team_rep_activation", "activation_by_we")
BUNDLES["redo"] = {
    "label": BUNDLES["morning"]["label"],
    "note": "1pm update",
    "groups": [TEXT_GROUP_ALL],
    "weekdays": ALL_DAYS,
    "ticks": [(13, 30), (13, 45), (14, 0)],     # last = final
    "base": "morning",
    "boards": True,
    "late": False,
    "parts": [(pid, label, ALL_DAYS if pid in REDO_REBUILT else [])
              for pid, label, _days in BUNDLES["morning"]["parts"]],
}


# THE TRACKER CAN BE FETCHED WHEN ITS TEXT NEVER CAME (Carlos 2026-11-28:
# "This morning report is missing the tracker"). Its 7:00 capture lost Lucy
# 2's Tableau browser profile to the Box per-office run, gave up after 6
# minutes and nothing retried, so the 8:30 PDF went without page 1. From
# FETCH_FROM on, a tick that is still missing it takes today's NDS Tracker
# from the Country Trackers thread in Slack (the copy the NDS Metrics thread
# already uses, nds_metrics.tracker_copy) and marks tracker_texts' .sent, so
# a capture that lands later is not texted a second time on its own.
#
# Since 2026-11-29 (the earlier PDF) that is from the FIRST tick: the board in
# the thread is the same picture Lucy 2's capture takes, and it is there as soon
# as Tableau refreshes. A capture still in flight when the PDF goes would have
# texted the tracker a second time on its own; store.drop skips a part the PDF
# already carried from Slack (mark_fetched / was_fetched).
FETCH_FROM = (6, 30)
FETCHABLE = {("morning", "tracker")}
# A part whose pictures each get their own page (the heading of each = the
# part's text, one line per picture, in order); every other part's pictures
# share one page.
PAGE_PER_IMAGE = {(b, p) for b in ("morning", "redo")
                  for p in ("owner_leaders", "team_rep_activation", "new_hires")}


# A page only some of the bundle's chats get. When one is in today's bundle the
# PDF is built once per set of chats (the others get it without that page) and
# each chat gets its own text kind (kind(bundle) + "_" + GROUP_KIND[chat]); a
# late copy of the page goes only to its own chats too.
GROUP_ONLY = {("morning", "ad_ranking"): [TEXT_GROUP_ALL],
              ("morning", "new_hires"): [TEXT_GROUP_ALL]}      # Carlos 2026-12-31
GROUP_KIND = {TEXT_GROUP_ALL: "ap", TEXT_GROUP_ATT: "att"}


def group_kind(kind_name: str, group: str) -> str:
    return "%s_%s" % (kind_name, GROUP_KIND[group])


def kind(bundle: str) -> str:
    return "bundle_" + bundle


def late_kind(bundle: str) -> str:
    return "bundle_late_" + bundle
