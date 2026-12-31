"""Static config for the B2B Dispositions report (Carlos, 2026-07-29).

Everything OwnerVille-shaped here was read directly off Carlos's screen in his
Loom walkthrough (https://www.loom.com/share/36f30a9222fb4b0fb9307450e0b6d2b7),
office 11580. Page ids, the `pane`/`teritoryId` params, and the campaign labels
are the LIVE values, not guesses — but they still get verified on the first
--dry-run against Lucy 2 before anything posts.

No hardcoded rows/columns: territories are enumerated live from the page's own
dropdown (see capture.list_territories), never a fixed list.
"""
from __future__ import annotations

# --- OwnerVille pages (v2.ownerville.com/index.cfm?p=<ID>&rqst=<TOKEN>) --------
# Today's Activity  = p=88  (left rep-list panel: names + knock-count badges)
# Disposition by Rep = p=89 (Territory Stats is a pane on it, see below)
# Time Tracker      = p=510 (Reps Under/Over 15 Minute Gap cards + data table)
PAGE_TODAYS_ACTIVITY = 88
PAGE_DISPOSITION = 89
PAGE_TIME_TRACKER = 510

# Territory Stats is Disposition-by-Rep with these extra params. NOTE the param
# is spelled `teritoryId` (single r) in OwnerVille — match it EXACTLY or the
# page ignores it and shows the empty "select a territory" prompt.
DISPOSITION_PANE = "territoryStats"
TERRITORY_ID_PARAM = "teritoryId"

# --- Campaigns ----------------------------------------------------------------
# The top-right campaign dropdown. Same mapping car_rides proved live
# (2026-07-15): B2B AT&T SBS is the default (no URL param); B2B-BOX-Energy
# reloads the page with invD2DClientId=16. Carlos SAID "B2B AT&T SMS" / "B2B Box"
# in the Loom, but his screen showed these exact labels.
CAMPAIGN_ATT = "B2B AT&T SBS"
CAMPAIGN_BOX = "B2B-BOX-Energy"

# campaign label -> invD2DClientId. Discovered live via --probe-campaigns on
# Lucy 2 (2026-07-29): AT&T SBS = 2, BOX-Energy = 16. Navigating Time Tracker
# (p=510) with the explicit id sets the sticky session-global, which every other
# page then reflects — the reliable switch (the toolbar dropdown is AJAX and
# resisted automation). car_rides used None for AT&T (default), which only worked
# from a fresh session; the explicit id switches even from a Box-stuck session.
CAMPAIGN_URL_IDS = {CAMPAIGN_ATT: 2, CAMPAIGN_BOX: 16}

# Short tag used in captions / filenames so a reader knows which campaign a shot
# is (and so ATT vs Box replies can't be confused inside one thread).
CAMPAIGN_TAG = {CAMPAIGN_ATT: "AT&T", CAMPAIGN_BOX: "Box"}

# Order we capture campaigns in. ATT first (the default session state), then Box
# (invD2DClientId=16) — capturing ATT last would risk the session still being on
# Box from a prior switch, so ATT-then-Box keeps the default-state read honest.
CAMPAIGNS = [CAMPAIGN_ATT, CAMPAIGN_BOX]

# The HOURLY post (Today's Activity + Reps Over 15 Min Gap) is BOX ONLY
# (Carlos 2026-09-29: "D1a completely stop" — the AT&T hourly board). The
# end-of-day territory post still captures both campaigns from CAMPAIGNS.
# To bring the AT&T hourly back, put CAMPAIGN_ATT back in this list.
HOURLY_CAMPAIGNS = [CAMPAIGN_BOX]

# The TERRITORY STATS post is BOX ONLY too (Carlos 2026-09-29: "D2A stop
# posting"). To bring the AT&T territories back, add CAMPAIGN_ATT here.
DISPOSITION_CAMPAIGNS = [CAMPAIGN_BOX]

# --- Slack delivery -----------------------------------------------------------
# #alphalete-gp-sales ONLY (Carlos 2026-09-21, #l10-alphalete: "lucy sends
# these two screenshots in my aplayers chat. can we have her stop please").
# #a-players-b2b (C0AJQA8P716) mirrored GP Sales from 7/29 to 9/21 — both the
# hourly activity pair and the 7pm territory pair, with the three @mentions on
# every reply, which is what made the room noisy. Its id stays in CHANNEL_LABEL
# so retitle_today / old-thread lookups still name it; to mirror again, put the
# id back in this list and nothing else moves.
#   #alphalete-gp-sales  C07J46MQNUX  ("GP Sales")
CHANNELS = ["C07J46MQNUX"]
CHANNEL_LABEL = {
    "C07J46MQNUX": "#alphalete-gp-sales",
    "C0AJQA8P716": "#a-players-b2b",
}

# TWO per-day threads (Megan 7/29), a bold dated parent with image replies:
#   * "Hourly Activity" — one STACKED image per campaign (Today's Activity + the
#     Reps Over 15 Min Gap card), posted hourly. Combined into one phone-friendly
#     image so Slack stays clean (Megan wanted fewer, taller images for mobile).
#   * "B2B Dispositions" — one Territory Stats image PER territory, at 6:30pm.
THREAD_HOURLY = "Box Today's Activity"   # was "Hourly Activity" (Carlos 2026-10-03: campaign first)
# ALL THE BOX POSTS RIDE THE MORNING "Box Metrics — <Month D, YYYY>" THREAD
# (Carlos 2026-10-19: "instead of making a thread for all of these lets just
# post them in the metrics thread that gets posted in the morning"). The
# titles below are only the FALLBACK parents, opened if that thread is not
# in the room yet. Set False to go back to one thread per report.
USE_BOX_METRICS_THREAD = True
# Carlos 2026-10-22: the NDS board + gaps reply into the morning "NDS
# Metrics" thread (same pattern); their own threads are fallbacks only.
USE_NDS_METRICS_THREAD = True
BOX_METRICS_TITLE = "Box Metrics —"

# Renamed "B2B Dispositions" -> "Territory Stats" (Carlos 2026-09-29), and
# the territories now post one picture each instead of one tall stack.
THREAD_DISPOSITIONS = "Box Territory Stats"   # Carlos 2026-10-03

# --- Slack threading + mentions (Carlos 2026-08-06) ---------------------------
# Carlos: "every hour it creates a new thread. Can you have it only create one
# thread for the day and tag nico sebastian and myself everytime it posts in
# that thread." So the hourly parent is dated ONLY — the slot moved into the
# reply caption, which is what makes every run land in the same day's thread.
# (The 6:30 territory post already runs once a day, so it keeps its own thread.)
#
# Tagged on EVERY hourly reply — that's the point: a thread left open all day
# stops notifying, so without mentions nobody sees the 4pm update.
#
# Slack user IDs, never names: this workspace holds 8 Nicos and 7 Sebastians, so
# a name lookup would eventually tag the wrong person in a leaders' channel.
# All three confirmed by Megan 2026-08-06.
THREAD_ONE_PER_DAY = True

SLACK_MENTION_USERS = [
    "U046G04P5LG",   # Carlos Hidalgo        · carloshidalgo349@gmail.com
    "U047D64M0RW",   # Nico Murrugarra       · nicolasmurrugarra0413@gmail.com
    "U05LLCCSB2Q",   # Sebastian Avellaneda  · sebavellaneda10@gmail.com
]

# Labels drawn on each panel of the stacked hourly image.
PANEL_TODAYS_ACTIVITY = "TODAY'S ACTIVITY"
PANEL_TIME_TRACKER = "REPS OVER 15 MIN GAP"

# --- iMessage delivery (Carlos, 2026-08-04) -----------------------------------
# Each posting has one Box image and one AT&T image, and each goes to its own
# iMessage group — Box's to "Box B2B", AT&T's to "ATT B2B Leaders" (Megan 8/4,
# confirmed with Carlos). Both post types go to both groups.
#
# Group NAMES, never chat GUIDs, and that is the whole point: a group's GUID is
# minted fresh every time membership changes, so a stored id silently starts
# "sending" into a defunct thread that nobody reads and nothing errors. That is
# exactly how the Texas de Brazil texts vanished. text_post.resolve_group() looks
# the name up on EVERY send. Carlos is still adding people to these groups, so
# the ids WILL churn — by design, we never notice.
#
# Matching is substring, deliberately: the AT&T group's real display name ends in
# a trailing space ("ATT B2B Leaders "), which an equality check would miss.
# Verified live on Lucy 2 2026-08-04 (`lucy find_group ...`): "Box B2B" -> 1 chat,
# 19 participants; "ATT B2B Leaders" -> 1 chat, 20 participants.
TEXT_GROUP_ATT = "ATT B2B Leaders"
TEXT_GROUP_BOX = "Box B2B"
# Megan 8/4: both campaigns also go to this group, on top of their own.
TEXT_GROUP_ALL = "NEW A Players"

# The two post types, as used in the routing key below.
POST_HOURLY = "hourly"              # activity + time gaps, every hour
POST_DISPOSITIONS = "dispositions"  # territory stats, once a day at 6:30
# BOX-3 (Carlos 2026-09-29): the Reps Over 15 Min Gap list is its OWN report
# now, split off the hourly Today's Activity post -- Slack and the Box B2B
# text every 30 minutes, 12 to 6 (Sat 12 to 4). Its own daily Slack thread.
POST_GAPS = "gaps"
THREAD_GAPS = "Box 15 Min Gaps"

# (campaign, post-type) -> the groups that get it.
# Emptying a list is how you stop texting that pair — nothing else changes.
#
# ALL FOUR ARE OFF (Carlos 2026-09-16, #l10-alphalete: "can we stop both of
# these text message automations"; Megan the same day: "remove the hourly and
# territory posts - keep all trackers"). Between the hourly runs and the 7pm
# per-territory images, these four routes were the bulk of what landed in the
# groups — "NEW A Players" sat on every one of them, so it got both campaigns
# every hour on top of everything else it receives.
#
# What did NOT stop: the Slack posts (CHANNELS above) still run unchanged, and
# the Tableau country trackers still text — those live in tracker_texts.ROUTES
# and are deliberately a separate module. See automations/tracker_texts/.
#
# The group-name constants stay defined because tracker_texts imports them; do
# not delete them to "clean up" or the trackers lose their routing.
#
# To turn a pair back on, put its groups back in its list. Nothing else moved.
TEXT_ROUTES = {
    (CAMPAIGN_ATT, POST_HOURLY): [],
    (CAMPAIGN_ATT, POST_DISPOSITIONS): [],
    (CAMPAIGN_BOX, POST_HOURLY): [],
    (CAMPAIGN_BOX, POST_DISPOSITIONS): [],
    # ON (Carlos 2026-09-29): the Box gaps card texts Box B2B every run.
    # Box OFF (Carlos 2026-10-28): the gaps text to Box B2B is retired with
    # the Box agents; [] so even a hand run texts nobody.
    (CAMPAIGN_BOX, POST_GAPS): [],
    (CAMPAIGN_ATT, POST_GAPS): [],
    # NDS (RES AT&T OOF) board + gaps from automations/nds_oof (Carlos
    # 2026-10-19): his crew's two rooms. The manifests ride this module's
    # text handoff, so the routes live here.
    # TEST (Carlos 2026-11-07): NEW A Players gets the board WITH the
    # "Knocks Last 30 Min" column (nds_board_30); ATT B2B Leaders the plain
    # one. Put TEXT_GROUP_ALL back on nds_board when the test ends.
    ("RES AT&T OOF", "nds_board"): [TEXT_GROUP_ATT],
    ("RES AT&T OOF", "nds_board_30"): [TEXT_GROUP_ALL],
    # GPS alerts, 3 failed knocks in a row (Carlos 2026-11-07): leaders only.
    ("RES AT&T OOF", "nds_gps"): [TEXT_GROUP_ATT],
    ("RES AT&T OOF", "nds_gaps"): [TEXT_GROUP_ALL, TEXT_GROUP_ATT],
    # "No dispositions from" at 2:30/2:45/3:00/3:15 (nds_oof). Carlos
    # 2026-11-06: "just on the att b2b leaders text chain".
    ("RES AT&T OOF", "nds_no_dispo"): [TEXT_GROUP_ATT],
    ("RES AT&T OOF", "nds_week"): [TEXT_GROUP_ALL, TEXT_GROUP_ATT],
    # Daily plan text, 8:00 AM Mon-Sat (daily_plan_text). Carlos 2026-11-11:
    # "Send it as a text message in the A Players text chain."
    ("DAILY PLAN", "daily_plan"): [TEXT_GROUP_ALL],
    # NDS Customer Churn rolloff shot, every morning right after the NDS
    # Metrics thread posts it (nds_metrics.TEXT_SECTIONS). Carlos 2026-11-14:
    # "B2B leaders text chain and the A-players text chain".
    # Carlos 2026-11-27: customer churn + revenue board ride the 7:30 "Morning
    # Reports" PDF (automations.text_bundles) instead of texting on their own;
    # churn by rep: "you can stop posting" (texts only -- Slack keeps it).
    ("NDS METRICS", "nds_customer_churn"): ["BUNDLE:morning:customer_churn"],
    # nds_churn_rates: STOPPED 2026-11-27 (Carlos: "stop sending on this
    # thread and stop sending via text"). No route = never texted.
    ("NDS METRICS", "nds_churn_by_rep"): [],
    # NDS Revenue Board with the tier-bonus columns (Carlos 2026-11-14:
    # "send this new revenue board on the text chains and slack moving forward").
    ("NDS METRICS", "nds_revenue_board"): ["BUNDLE:morning:revenue_board"],
    # Carlos 2026-12-14: the Team Leaderboard, a page of the Morning Reports PDF.
    ("NDS METRICS", "nds_team_leaderboard"): ["BUNDLE:morning:team_leaderboard"],
    # The thread's Activation Report + Revenue Overview: a page of the Morning
    # Reports PDF since 2026-12-11 (Carlos 12/10: "let's add that into the
    # morning thread that you sent on the A players and the B2B leaders text
    # chain in that file that you send").
    ("NDS METRICS", "nds_activation_combined"): ["BUNDLE:morning:activation_combined"],
    # Carlos 2026-12-14: the four-week team boards replace it in the morning file
    ("NDS METRICS", "nds_team_activation_week"): ["BUNDLE:morning:team_activation_week"],
    ("NDS METRICS", "nds_team_rep_activation"): ["BUNDLE:morning:team_rep_activation"],
    # ... and the 6-week activation rate by team (same day: "i like this one too")
    ("NDS METRICS", "nds_activation_by_team"): ["BUNDLE:morning:activation_by_team"],
    # Carlos's own Wireless Churn row on a morning Tableau is down (2026-12-15), in the owners' churn page's place
    ("NDS METRICS", "nds_office_churn"): ["BUNDLE:morning:owner_churn"],
    # The NDS Sales Board's Teams box, when Carlos asks for it (nds_metrics
    # ON_REQUEST). Carlos 2026-11-19: "as text message to the Aplayer and
    # leaders chat".
    # Carlos 2026-11-20: "on the slack NDS metrics thread and on the b2b
    # leaders text chain" -- leaders chain only from now on.
    ("NDS METRICS", "nds_teams_board"): [TEXT_GROUP_ATT],
    # Week tables off the AT&T (NDS) + Verizon Sales Boards (week_one_text),
    # Mon-Fri: WEEK 1 cut at today's column at 10:45, WEEK 1-4 at 11:30.
    # Carlos 2026-11-19: "it should be sent on the A Players text chain" /
    # "you'll do it both for AT&T and Verizon".
    # Carlos 2026-11-27: the four week tables + the Teams box go out as ONE
    # "Week Tables" PDF at 11:35, A Players only (automations.text_bundles).
    ("NDS WEEK 1", "nds_week_one"): ["BUNDLE:weeks:nds_week1"],
    ("VZ WEEK 1", "vz_week_one"): ["BUNDLE:weeks:vz_week1"],
    ("NDS WEEKS 1-4", "nds_weeks"): ["BUNDLE:weeks:nds_weeks"],
    ("VZ WEEKS 1-4", "vz_weeks"): ["BUNDLE:weeks:vz_weeks"],
    # ... and the boards' TERMINATED tables, on request only (Carlos 2026-11-19:
    # "Send it out as a text message on the new A players text chain").
    ("NDS TERMINATED", "nds_terminated"): [TEXT_GROUP_ALL],
    ("VZ TERMINATED", "vz_terminated"): [TEXT_GROUP_ALL],
    # 2nd rounds & new starts report cards (second_round_report --text).
    # Carlos 2026-11-19: "Tomorrow morning in the A Players chat ... just the
    # top three tables that shows the total numbers for the Office, AT&T, and
    # Verizon."
    ("2ND ROUNDS", "second_rounds_cards"): [TEXT_GROUP_ALL],
    # The by-leader picture (second_round_report --view leaders --text), daily
    # Mon-Sat 9:00 AM. Carlos 2026-11-20: "Send daily in the morning on the
    # Aplayers and leaders text chain" / "On the A Players you can send now.
    # Leaders you can send at 9am" -- one kind per chain so each texts once a day.
    # Carlos 2026-11-27: into the 7:30 Morning Reports PDF (both chains get
    # the PDF), so the leaders-chain copy stops; the agent now runs 7:15.
    ("2ND ROUNDS", "second_rounds_leaders_ap"): ["BUNDLE:morning:second_rounds"],
    ("2ND ROUNDS", "second_rounds_leaders_att"): [],
    # The same page sent by hand to ONE chat, outside the morning PDF
    # (second_round_report --text-now). Carlos 2026-12-19: "send out this
    # updated one on the A player's text chain" -- a late bundle page would
    # have gone to both chats.
    ("2ND ROUNDS", "second_rounds_now_ap"): [TEXT_GROUP_ALL],
    ("2ND ROUNDS", "second_rounds_now_att"): [TEXT_GROUP_ATT],
    # Val's Daily Update post (today's 2nd rounds + next week's starts), made by
    # Lucy at 4:45 PM (automations.daily_update_fill.new_hires_post). Carlos
    # 2026-12-31: "Send it in a slack message on the recruiting chat ... and on
    # the aplayers text chain at 4:45pm".
    ("NEW HIRES", "new_hires_ap"): [TEXT_GROUP_ALL],
    # The bundles themselves (automations.text_bundles, Carlos 2026-11-27):
    # one PDF per chain. A part that lands after its bundle went out is
    # texted alone to the same chains (bundle_late_*).
    ("TEXT BUNDLES", "bundle_morning"): [TEXT_GROUP_ALL, TEXT_GROUP_ATT],
    ("TEXT BUNDLES", "bundle_late_morning"): [TEXT_GROUP_ALL, TEXT_GROUP_ATT],
    # One chat's own copy (text_bundles.config.GROUP_ONLY: a page that only
    # some chats get -- Carlos's ad ranking, A Players only, 2026-12-18).
    ("TEXT BUNDLES", "bundle_morning_ap"): [TEXT_GROUP_ALL],
    ("TEXT BUNDLES", "bundle_morning_att"): [TEXT_GROUP_ATT],
    ("TEXT BUNDLES", "bundle_late_morning_ap"): [TEXT_GROUP_ALL],
    ("TEXT BUNDLES", "bundle_late_morning_att"): [TEXT_GROUP_ATT],
    ("TEXT BUNDLES", "bundle_weeks"): [TEXT_GROUP_ALL],
    ("TEXT BUNDLES", "bundle_late_weeks"): [TEXT_GROUP_ALL],
    # The morning file again at 1pm off Tableau's later refresh, A Players only
    # (Carlos 2026-12-30: "redo the morning file everyday at 1pm and resend it on
    # the a players text chain"). No late kind: its late pages are not texted.
    ("TEXT BUNDLES", "bundle_redo"): [TEXT_GROUP_ALL],
}

# Seconds to wait after handing Messages an image. TdB proved a group image send
# needs this: without the pause Messages is still uploading when the next command
# lands and recipients get nothing, with no error raised.
IMAGE_SEND_DELAY_S = 18

# --- Schedule (mini-LOCAL / Central) -----------------------------------------
# Today's Activity + Time Tracker: hourly 12pm..6pm, plus a final at 7pm.
# Dispositions (per territory): 7pm only.
#
# The final moved 6:30pm -> 7pm (Carlos 8/6, "so the text chains don't get
# clogged up"): at 6:30 it landed half an hour after the 6pm hourly, so the
# groups got two rounds of pictures almost back to back. An hour of spacing
# makes the last one read as the wrap-up it is. Keep this in step with
# StartCalendarInterval in deploy/com.alphalete.b2b-dispositions-final.plist —
# this constant only labels the caption; the plist is what actually fires.
#
# ONCE A DAY SINCE 2026-09-29 (Carlos: "D1B post once a day at 6pm", Territory
# Stats "at 6pm"). ONE agent (com.alphalete.b2b-dispositions-hourly, now
# --which all) fires Mon-Fri 6pm and Sat 4pm (his 9/27 rule: no disposition
# posts after 5:30 on Saturdays). The -final agent is retired. The gaps card
# (BOX-3) also runs at 12, 2 and 4 from com.alphalete.b2b-dispositions-gaps.
# These slots only label the caption.
# BOX-3 is every 30 minutes (Carlos 2026-09-29), so the caption snaps to the
# half hour: 12:00, 12:30 ... 6:00 (Sat to 4:00).
HOURLY_SLOTS = [(h, m) for h in range(12, 19) for m in (0, 30)][:-1]
FINAL_SLOT = (19, 0)

# Weekend shape (Carlos 2026-08-06):
#   * Sunday: OFF completely — no Slack post, no text.
#   * Saturday: the LAST Slack post and text land at 4pm, not 7pm.
# The launchd plists carry weekday-scoped StartCalendarInterval entries so
# nothing fires on Sunday at all; RUN_WEEKDAYS is the belt-and-braces check
# inside the run itself, because a sleeping mini can wake and fire a missed job
# on the wrong day (see the launchd-drift history on these runners).
SUNDAY = 6                      # Python weekday(): Mon=0 … Sun=6
SATURDAY = 5
RUN_WEEKDAYS = (0, 1, 2, 3, 4, 5)          # Mon-Sat; Sunday deliberately absent
SATURDAY_HOURLY_SLOTS = [(h, m) for h in range(12, 17) for m in (0, 30)][:-1]
SATURDAY_FINAL_SLOT = (16, 0)


def final_slot_for(weekday: int):
    """The day's last run. Saturday wraps up at 4pm instead of 7pm."""
    return SATURDAY_FINAL_SLOT if weekday == SATURDAY else FINAL_SLOT


def hourly_slots_for(weekday: int):
    """Saturday stops feeding the thread after 3pm, so the 4pm final is the last
    thing anyone gets."""
    return SATURDAY_HOURLY_SLOTS if weekday == SATURDAY else HOURLY_SLOTS
