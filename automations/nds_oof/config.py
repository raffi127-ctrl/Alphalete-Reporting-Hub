"""NDS (RES AT&T OOF) reports for Carlos's crew -- settings.

Carlos 2026-10-19: "instead of going through fiber codes and Raf's login
... you're going to start going through mine ... the campaign on Ownerville
... AT&T OOF ... OOF is out of footprint ... we're just going to refer to it
as NDS, so label NDS knocks board etc."

Runs on LUCY 2 (its Ownerville login IS Carlos's office 11580 -- no
impersonation), under the RES AT&T OOF campaign. Replaces the Fiber reports
(gap_alerts guests on Lucy 1), which are switched off in their own config.
"""
from __future__ import annotations

from pathlib import Path

TEAM = "NDS"                                   # the word in front of every post
CAMPAIGN_LABEL = "RES AT&T OOF"                # as the Ownerville picker shows it
# invD2DClientId of RES AT&T OOF on office 11580. Found by
# `rerun b2b_dispositions --probe-campaigns` on Lucy 2 (2026-10-19).
CAMPAIGN_ID = "1"       # picker href on 2026-10-19: p=510&invD2DClientId=1

# Where it goes (Carlos's rooms).
TEXT_GROUPS = ["NEW A Players", "ATT B2B Leaders"]
SLACK_CHANNEL = "C07J46MQNUX"                  # #alphalete-gp-sales
# `--recap-week`: last week's Mon-Sat board + every day's end-of-day board in
# ONE new thread here (Carlos 2026-11-06: "Create a thread on the a players
# slack and post them all on there").
RECAP_CHANNEL = "C0AJQA8P716"                  # #a-players-b2b
THREAD_BOARD = "%s Knocks Board" % TEAM        # "<title> — Month Dth YYYY" (shared style)
THREAD_GAPS = "%s 15 Min Gaps" % TEAM

# Hours, on this machine's clock (Lucy 2 = Central). Sunday off unless
# shared/day_override says that date is a Saturday.
# 1:30 since 2026-11-03 (Carlos: "lets start our knocks board 30 mins earlier
# moving forward"); was 2:00. Saturday unchanged.
WEEKDAY_START, WEEKDAY_STOP = (13, 30), (21, 0)
SATURDAY_START, SATURDAY_STOP = (11, 45), (18, 0)    # 11:45-6:00 since 2026-11-07 (Carlos); was 10:15-5:30
# One-off earlier starts, by date (Carlos 2026-10-30: "the NDS knock board and
# the NDS 15-minute gaps start 30 minutes early today"). Only the START moves;
# stop and slots are unchanged. Safe to leave old dates here.
START_OVERRIDES = {"2026-10-30": (13, 30),
                   "2026-12-24": (12, 0),   # Carlos 12/24: "People started knocking early today ... Like now"
                   "2026-12-31": (11, 15)}  # Carlos 12/31 11:12: "Knocks board and gaps can start getting sent out now"
# "Knocks by 8:30" column, right after Avg Doors / Rep (Carlos 2026-12-27):
# each rep's knocks so far + their Avg Knocks / Hr x the time left until the
# crew's end time. Weekdays 8:30, Saturday 6:00; a date here has its own end
# (Sun 12/27 = 5:00, "People are really only working until 5 today"). The
# header names the end time. Carlos's NDS board only.
PROJECT_END_WEEKDAY, PROJECT_END_SAT = (20, 30), (18, 0)
# Per-date STOP (Carlos 12/31 6:20pm: "People are done so you can stop for the
# rest of the night with the gaps and knocks board").
STOP_OVERRIDES = {"2026-12-31": (18, 20)}
PROJECT_END_OVERRIDES = {"2026-12-27": (18, 0)}   # Carlos 12/27: "Knocks by 6 not 5"

# One-off DAYS OFF: no board, gaps, no-dispo, GPS or call-outs that date
# (Carlos 2026-12-25: "today you don't need to send out the knocks board, whos
# not dispositioning etc. no ones really working today"). Safe to leave old dates.
OFF_DAYS = {"2026-12-25"}
# One-off TEXT-ONLY days, by date -> (start, stop). Opens the window on a day
# that is normally off (Sunday) and sends ONLY the two texts: the knocks board
# (plain one to ATT B2B Leaders, the last-30 test board to NEW A Players) and
# the 15-min gaps (both chats). No Slack posts, no call-out, no no-dispo, no
# GPS alerts, no weekly board. Carlos 2026-11-22 (a Sunday): "Can you have the
# knocks board and 15 min gaps be sent via text today until 530pm". Safe to
# leave old dates here.
TEXT_ONLY_DAYS = {"2026-11-22": ((12, 0), (17, 30)),
                  "2026-12-27": ((12, 0), (17, 0))}
# Text-only days that ALSO send the other Mon-Sat texts: no-dispo (Saturday
# slots) + GPS alerts. Carlos 2026-12-27 (a Sunday): "start sending out the text
# automations that you would normally send out Monday through Saturday ...
# the end time can be 5". Safe to leave old dates here.
TEXT_DAY_ALERTS = {"2026-12-27"}

# First Knock colours on the board (Sebastian 2026-10-21, OK'd by Eve): this
# crew starts at 2:00, not Raf's 1:30 -- green up to 2:00, gray 2:01-2:29, red
# from 2:30. Every other KPI still reads Raf's "Knocking KPI's" tab.
FIRST_KNOCK_GREEN_AT = (14, 0)
FIRST_KNOCK_RED_AT = (14, 30)

# Extra board slots on top of the hourly ones (Carlos 2026-10-22: "send the
# knock board at 2:30 as well and then have it continue its regular
# schedule"). Weekday clock; each is a (hour, minute) half-hour slot.
EXTRA_BOARD_SLOTS: list = []       # 2:30 is covered by the half-hour rule now
# Saturday (Carlos 2026-10-24: "board + gaps at 10:15, 10:30, 10:45, 11 and
# then continue on the regular schedule"): three extra board slots inside the
# 10 o'clock hour; 11:00 onward is the hourly rule.
# Saturday (Carlos 2026-11-07): boards 11:45, 12:00, 12:15, 12:30, then every
# 30 min to 6:00. An hour with named slots uses ONLY those, so hour 12 names
# all three; 1pm onward is the half-hour rule.
SAT_EXTRA_BOARD_SLOTS = [(11, 45), (12, 0), (12, 15), (12, 30)]
GAPS_EVERY_MIN = 15          # the typed list
BOARD_EVERY_MIN = 30         # the picture (hourly until 2026-10-26: "send every 30 minutes instead of every hour")
CALLOUT_EVERY_MIN = 60       # "no dispo, no credit check" lines
GAP_THRESHOLD_MIN = 15
# Raf's relayed rows older than this are left out of the gaps (12/29).
BORROWED_GAP_STALE_MIN = 20

# Post kinds, as the b2b_dispositions text handoff keys them.
KIND_BOARD = "nds_board"
KIND_GAPS = "nds_gaps"
KIND_WEEK = "nds_week"
# TEST (Carlos 2026-11-07): the board with a "Knocks Last 30 Min" column
# (knocks since the previous board went out) texted to NEW A Players only;
# the plain board keeps going to Slack + ATT B2B Leaders. Routes in
# b2b_dispositions TEXT_ROUTES. Off = one board everywhere, as before.
KIND_BOARD_30 = "nds_board_30"
BOARD_30_TEST = True
# NEW A Players' board is drawn BY TEAM (Carlos 2026-12-30). False = the
# regular board again; ATT B2B Leaders and Slack never change.
BOARD_30_BY_TEAM = False   # ON after Carlos OKs the preview
BOARD_30_COL = "Knocks Since Last Board"   # was "Knocks Last 30 Min" (Carlos 12/27: "knocks since last screenshot")
# The Mon–Sat combined board (weekly_knock_dispositions, row key below) on
# Saturday, right after the last board of the day (Carlos 2026-10-26).
WEEK_ROW_KEY = "Carlos Hidalgo (NDS)"
WEEK_AFTER = SATURDAY_STOP
# Monday morning: last week's Mon–Sat board again, as a reply in that day's
# "NDS Metrics —" thread (Carlos 2026-11-02: "didn't we go over Monday morning
# posting an NDS knocks board for the whole [week] in the NDS metrics thread").
# Slack only (the Saturday one already texted it). First tick at/after this
# clock on a Monday; the metrics thread is up by ~7:45.
WEEK_MONDAY_AFTER = (10, 0)
WEEK_MONDAY_THREAD = "NDS Metrics"

# Reps who knock on RAF's Ownerville but belong on THIS knocks board (Carlos
# 2026-11-03: "theres two people whos knocks will be under rafs owner ville
# (just for knocks not anywhere else) ... Cinthya reyes and nathaly benitez").
# Their rows are lifted off the relay workbook's 'Lucy Knocks' tab, where
# gap_alerts (Lucy 1) drops Raf's board rows every 30 min -- no second
# Ownerville session, no impersonation. Keyed by that tab's Key column; names
# matched the way total_knocks.guests matches (loose, unique hits only).
# BOARD ONLY: not the gaps list, not the call-outs, not the owners' board
# share (Raf's row there already carries them). Raf's own board is untouched.
# Carlos 2026-11-13: "Anette look for her where you find cinthya. Nathaly look
# for her where everyone else is at" -- Annett joins the borrowed list, Nathaly
# knocks on Carlos's own Ownerville again and comes off it.
# Carlos 2026-11-17: "annett and bri are on rafs ownerville" -- Brianna joins
# the standing list (she was only picked up on days she rode with Cinthya).
BORROWED_ROWS = {"rafael": ["Cinthya Reyes", "Anette Climaco",       # Raf's rows read "Anette Climaco GP",
                            "Brianna Belen Contreras",               # "Brianna Belen GP"
                            "Amir Vaca"]}                            # 12/28: on Raf's with no GP tag
# Carlos 2026-11-14: "the people in Cynthia's car ride, those people are going
# to be on Raf's ownerville today, and the rest of them you'll see on my
# ownerville". So whoever rides with these leaders on the Stations car-ride
# grid (Territory Leader + Rep #1-#3) is ALSO looked for on
# that owner's rows. Safe every day: a name already on our own rows is never
# doubled, and a car member with no row on Raf's side is just a log line.
BORROWED_RIDE_LEADERS = {"rafael": ["Cinthya Reyes"]}
# Carlos 2026-11-22: "there's a couple of us knocking on Raf's ownerville ...
# check on there for anyone that has GP next to their name? They belong to our
# Knock board." Every row on that owner's relayed rows whose name ENDS in one
# of Carlos's name tags ('... GP', '... GP RT', '... GP Road Trip', '... Carlos
# Road Trip' -- total_knocks.guests GUEST_TAGS, the same tags that take them
# OFF Raf's board) rides our board too, with no name list. On top of the
# names above; board only, like them. Key -> (host, guest) as GUEST_TAGS has it.
BORROWED_TAGGED = {"rafael": ("Rafael Hidalgo", "Carlos Hidalgo")}
# Raf's rows are re-shared only when HIS board draws (~:04 and ~:34), so a
# board drawn at :00/:30 carried numbers 26 minutes old (Carlos 2026-11-03
# 2:30pm: "the numbers dont seem accurate"). Before pulling, a board tick
# waits up to this many minutes for a share newer than the slot's start;
# past that it draws with what is there and says so in the log.
BORROWED_FRESH_WAIT_MIN = 9
# Carlos 2026-11-19: the wait made every board 6-8 min late (1 min before
# 11/3) -- "lets do your suggestion": ONE board, on time, no waiting; the
# borrowed reps show Raf's last shared numbers and their names say when those
# are from, e.g. "Cinthya Reyes GP (as of 2:04)". BORROWED_WAIT True brings
# the 11/3 behaviour back (hold the board for a share from this slot).
BORROWED_WAIT = False
BORROWED_AS_OF = True
# Since 2026-11-03 Raf's board draws on HIS office Mac (Lucy 1's gap_alerts
# for him is switched off), so nothing writes his 'Lucy Knocks' row any more
# -- Cinthya + Nathaly vanished from the NDS board 11/04-11/05. His Mac
# relays his knocks to the 'ICD Knocks' tab like every office; this maps a
# borrowed key to that office key. Both tabs are read; the newer row wins.
BORROWED_ICD_OFFICES = {"rafael": "raf"}   # ICD office key read off the relay 2026-11-06

# Credit checks for the call-outs come from Carlos's own SaraPlus, relayed by
# his office Mac mini under this ICD office key (icd_alerts).
RELAY_OFFICE_KEY = "carlos-b2batt"

# "No dispositions from" (Carlos 2026-11-06): at these weekday slots, every
# rep in the Stations tab's car-ride grid (Vantura master, Territory Leader +
# Rep #1-#3 under ALPHALETE NDS; the box is found by its labels, rows get added:
# shared/vantura_stations) who has no dispositions yet is
# named in one message. Reads the same pull the gaps use (our Ownerville +
# the borrowed rows off Raf's relay for Cinthya/Nathaly). Slots that fall on
# a board draw (2:30, 3:00) post right after the board's wait for Raf's
# share, so ~:35/:05; 2:45 and 3:15 land on the tick.
NO_DISPO_SLOTS = [(14, 0), (14, 15), (14, 30), (14, 45), (15, 0), (15, 15)]   # Mon-Fri (Carlos 2026-11-30: start at 2:00; was 2:30)
NO_DISPO_SAT_SLOTS = [(12, 15), (12, 30), (12, 45), (13, 0), (13, 15)]   # Saturday (Carlos 2026-11-07, +1:00/1:15 same day)
NO_DISPO_WEEKDAYS = [0, 1, 2, 3, 4, 5]         # Mon-Sat (Carlos 2026-11-07: Saturday too)
NO_DISPO_SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura master
NO_DISPO_TAB = "Stations"
NO_DISPO_SLOT_GRACE_MIN = 14                   # anything before the next slot still counts (a slow tick)
KIND_NO_DISPO = "nds_no_dispo"
# Carlos 2026-11-06: "just on the att b2b leaders text chain" -- a text to
# ATT B2B Leaders only (b2b_dispositions TEXT_ROUTES), no Slack post.
NO_DISPO_SEND = True

# GPS alerts (Carlos 2026-11-07: "do it on the ATT b2b Leaders text chain
# every 30 mins like raf does"): on every board tick (:00/:30 in the window)
# read HIS Ownerville's Today's Activity knock table; a rep with
# GPS_FAIL_STREAK+ failed-GPS knocks IN A ROW gets one text per streak (same
# wording as Raf's rep_knock_breakdown), never repeated (state 'gps_texted').
# Cinthya/Nathaly knock on Raf's Ownerville -- his job covers them.
GPS_ALERTS = True
GPS_FAIL_STREAK = 3
KIND_GPS = "nds_gps"

STATE_PATH = Path.home() / ".config" / "recruiting-report" / "nds_oof_state.json"
PROFILE_DIR = Path(__file__).resolve().parents[1] / "uploaded" / ".browser_profile_nds_oof"
