"""Static config for Rep Gap Alerts (Raf, 2026-08-26).

This is the BOTTOM HALF of Carlos's hourly B2B Dispositions post — the "Reps
Over 15 Min Gap" card and nothing else (Megan 8/26: "we only want the bottom
section showing only reps with gaps over 15 min"). No Today's Activity panel,
no territory stats, no Slack: it goes to one iMessage group, every 10 minutes of
the selling day (Raf moved it off 5 minutes on 2026-08-27 — see TICK_MINUTES).

Shaped as an OFFICE TABLE from the start even though Raf is the only row. The
b2b_dispositions module is Carlos-shaped throughout and adding a second office
to it meant touching every function; the same request has now arrived twice, so
the second office here is a dict, not a refactor.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional

from automations.shared import fleet as _fleet

# --- OwnerVille ---------------------------------------------------------------
# Same JSON endpoint b2b_dispositions and total_knocks read: p=510's
# report_timeTracker.cfc?method=getTimeTrackingData. The live card WIDGET does
# not render under patchright (only a hidden template loads), which is why the
# card is redrawn from the data — see b2b_dispositions.capture.render_gap_card.
PAGE_TIME_TRACKER = 510

# Today's Activity (p=88): the rep list with each rep's knock-count badge. Raf
# asked for it 2026-08-27 — "can we actually get that column that Carlos gets
# that shows total knocks" — so his card now carries the same two panels
# Carlos's hourly B2B post has, in the same order.
PAGE_TODAYS_ACTIVITY = 88

# Disposition by Rep — the grid the knock board is built from, and the one whose
# column headers decide whether a campaign can be scraped at all.
PAGE_DISPOSITION = 89

# "Over 15 minute gap" is the card's own name for it, and >15 (not >=) is what
# b2b_dispositions has been sending Carlos since July. Kept identical so the two
# offices are looking at the same definition of "inactive".
GAP_THRESHOLD_MIN = 15

# --- offices ------------------------------------------------------------------
# name         ownerville office name (impersonation + alias lookup)
# ov           "master"      — the login IS this office (Raf: rhidalgo = 11280)
#              "impersonate" — enter Office Access as this owner, then exit
# campaign_id  TeleMapper campaign pin (invD2DClientId). The campaign is a
#              STICKY session-global that ANY other job on the box can move, so
#              every pull re-pins it. "3" = RES AT&T, the same value
#              weekly_knock_dispositions pins for Raf's office.
# group        iMessage group NAME. Resolved fresh on every send by
#              text_post.resolve_group — never a stored chat id: a group's GUID
#              is reminted on every membership change and a stale one "sends"
#              into a dead thread without erroring. That is how the Texas de
#              Brazil texts vanished.
# C09JG28CD27 is #alphalete-lvl1-chat, PRIVATE — the same channel
# slack_metrics_post already mirrors #alphalete-sales into, so Lucy is a member.
# A private channel Lucy has not joined fails with a 200 and sign-in HTML, not
# a 401, so membership is the thing to check first if this ever goes quiet.
SLACK_HOURLY_CHANNEL = "C09JG28CD27"      # #alphalete-lvl1-chat


RAF = {
    "key": "rafael",
    "name": "Rafael Hidalgo",
    "ov": "master",
    "campaign_id": "3",
    "group": "Knocking Chat A-Players",
    "label": "",           # blank = no office name on the card (Raf's own room)
    "compare": True,       # Chan's teal TOTAL line
    # Raf's office only. "Our slack lvl 1 chat" is HIS org's channel; Calvin is
    # Energy Wells, a different business, and his board landing in front of
    # Raf's reps would invite a comparison nobody asked for.
    #
    # SPELLED OUT rather than left to the `slack_hourly` shorthand, because Raf
    # now wants three destinations on two different cadences (2026-09-01, in
    # the #l10-alphalete thread): "Can we change it to every 30minutes for the
    # lvl 1 chat please? Can we also post it in the A-players ever 30minutes
    # please?" The shorthand can only express one group plus an hourly Slack
    # channel. THIS CHANGES RAF ONLY — Calvin and Jay keep the shorthand.
    #
    # The A-players room is the iMessage group "Alphalete A-Team Chat🔥🔥" (23
    # participants, Lucy is a member). Matched on the emoji-free prefix: the
    # resolver refuses on 0 or 2+ hits rather than guessing, and this prefix is
    # unique on the machine. Note a SEPARATE chat called "NEW A Players" (15
    # participants) also exists — it is NOT this one.
    # BOTH iMESSAGE ROOMS RUN AT 30, ON OPPOSITE HALVES OF THE HOUR (Raf,
    # 2026-09-18). Partners was at 15 and the A-Team at 30, so every :00 and
    # :30 the SAME board landed in both rooms at once and the people in both
    # got pinged twice for one board. Raf: "post every 30 min in each but be
    # the opposite 30 in the partner chat."
    #
    # `offset_min` is that "opposite" — the A-Team takes the office's own
    # anchors (:00/:30 after the stagger) and Partners takes them shifted a
    # half-cadence later (:15/:45). Neither room loses a board: each still
    # gets one every 30 minutes, and no minute of the day carries both.
    #
    # ONE iMESSAGE ROOM NOW (Raf, 2026-09-28, #l10-alphalete "Knocking chat"):
    # "move the posting that Lucy does for my Alphaletes Partners chat and
    # Alphaletes A-Team Players chat ... onto this Knocking Chat A-Players" —
    # "all of it". Both rooms above are replaced by that one, every 30 on the
    # office's own anchors; no offset, there is nothing left to dodge.
    #
    # `leader_tags` — tag the office's LEADERS on the day's first Slack post
    # (Megan 2026-09-20). RAF ONLY, and the flag is what keeps it that way:
    # gap_alerts.leaders reads the 'Alphalete SALES BOARD 2025' workbook, which
    # is HIS roster, so an office that switched this on would @-ping Raf's
    # leaders into its own room. The sign-up form never emits the key, so no
    # onboarded office can turn it on by accident.
    "leader_tags": True,
    # SATURDAY FIRST KNOCK 9:15 (Raf, 2026-10-24, #l10-alphalete "1st knock
    # Saturday local office"): "moving forward, can we change first knock to
    # be 9:15". HIS OFFICE ONLY -- every other office keeps the org 10:45.
    # This is the start of his Saturday window, so it moves BOTH the first
    # board of the day AND the time first knock reads green against
    # (run._first_knock_goal). One-off dates live in RAF_DATE_STARTS.
    "sat_start": "09:15",
    # UNDER-125 TEXT (Raf, 2026-10-19, #claudecorrections thread "Local office
    # - Text Message of 125 doors knocked or less"): "in my A players chat at
    # 9:00 CEN can I get a text broken down by each team, of every rep that
    # doesn't have 125 doors knocked for the day". Once a day, typed (no
    # flyer), teams from his sales board. `at` is the office clock; Saturday's
    # window closes at 8pm (Megan's hard stop), so its text goes with the 8pm
    # board -- the last pull of a Saturday.
    "floor_text": {"min_knocks": 125, "at": "21:00", "sat_at": "20:00",
                   "group": "Knocking Chat A-Players"},
    # REPS WHO KNOCK UNDER RAF BUT BELONG TO CARLOS (2026-09-25). They are
    # off Raf's board entirely — see total_knocks.guests — and their own board
    # goes to CARLOS'S rooms from here, because this is the job that already
    # holds his pull AND runs on the box that can text (Lucy 1; Megan
    # 2026-09-25 confirmed the machine and both groups).
    #
    # The two groups are the ones his B2B disposition shots already go to
    # (b2b_dispositions.config TEXT_GROUP_ALL / TEXT_GROUP_ATT). "NEW A
    # Players" is NOT Raf's "Alphalete A-Team Chat🔥🔥" — two different rooms
    # with similar names, see the note above.
    #
    # EVERY 15 (Carlos, 2026-09-26, forwarded by Raf: "can the 15 mins gap text
    # message be sent every 15 mins instead of every hour?"). It launched HOURLY
    # on 2026-09-25 on the reasoning that these rooms already get his B2B shots
    # on the hour and this board is a second flyer into the same 15-20 phones —
    # he has now asked for it tighter, which is the number that note said to
    # change.
    #
    # ONE PULL A TICK. Raf's own room is on :00/:30 only since 2026-09-28
    # (the Knocking chat replaced Partners+A-Team), so on :15/:45 this office
    # is pulled for these rooms alone — the same pull count as when Partners
    # held those anchors. run.py keeps the office in the plan when only a
    # guest room is owed.
    #
    # BOTH ROOMS LAND ON THE SAME ANCHOR, on purpose and unchanged: they shared
    # one before at 60 and they share one at 15. The overlap between them is
    # real (~15-20 phones across the two), so anyone in both gets two texts a
    # tick — that was true hourly too. If Carlos asks for that halved, give ONE
    # of them offset_min 15 the way Raf's Partners room has it, rather than
    # dropping either back to 30.
    # "team" names a guest's posts: "Fiber Team Knocks — 3:00 PM" for the
    # board and "Fiber 15 min gaps — 3 PM" for the list (Carlos 2026-09-29).
    "guest_teams": {"Carlos Hidalgo": "Fiber"},
    # FIBER REPORTS OFF (Carlos 2026-10-19, after NDS went live at 2:30pm):
    # his crew's knocks board, gap list and call-outs now come from HIS
    # Ownerville's RES AT&T OOF campaign (automations/nds_oof on Lucy 2). The
    # roster (total_knocks.guests) stays so these reps are still kept off
    # Raf's boards; no room gets a text from here.
    "guest_teams": {"Carlos Hidalgo": "Fiber"},
    "guests": {"Carlos Hidalgo": []},
    # RAF'S BOARDS COME FROM HIS OWN MACHINE NOW (Lucy ECO, Megan 2026-11-03
    # "do the switch so Raf's is now running on his own machine"). The three
    # rooms below moved, unchanged, onto his Office Channels row: Knocking
    # Chat A-Players every 30, #alphalete-lvl1-chat every 30 in one thread a
    # day (knocks_post.THREAD_TITLES), #alphalete-sales every 30. Nothing here
    # may post or the rooms get every board twice. The old list is kept as a
    # comment so the cutover can be undone in one edit.
    "destinations": [],
    # AND SWITCHED OFF OUTRIGHT: an empty list is not enough, destinations()
    # falls back to `group` at the tick cadence, which would have kept
    # texting the Knocking Chat every 15 minutes from here.
    "enabled": False,
    # STAND-IN FOR HIS OWN COMPUTER (Megan 2026-12-21). His MacBook stopped
    # checking in at 10:59 AM, a restart did not bring it back, nobody was at
    # it, and an office computer cannot be reached from here. While it is
    # dark (alphalete_sales_board.eco_cover.dark) Lucy 1 posts his board to
    # these two Slack rooms, exactly where his own computer posts it; the
    # moment his computer hands anything over again, this stops. See
    # enabled(). SLACK ONLY ON PURPOSE: no text group, no under-125 text, no
    # leader tags -- a stand-in posts the board and nothing else.
    "cover_destinations": [
        {"kind": "slack", "channel_id": SLACK_HOURLY_CHANNEL, "cadence_min": 30, "thread_daily": True},
        {"kind": "slack", "channel_id": "C068PH3RFSM", "name": "#alphalete-sales", "cadence_min": 30},
    ],
    # "destinations": [
    #     {"kind": "imessage", "name": "Knocking Chat A-Players", "cadence_min": 30},
    #     {"kind": "slack", "channel_id": SLACK_HOURLY_CHANNEL, "cadence_min": 30, "thread_daily": True},
    #     {"kind": "slack", "channel_id": "C068PH3RFSM", "name": "#alphalete-sales", "cadence_min": 30},
    # ],
}

# RES-ENERGYWELL. Megan read it off the live URL 2026-08-29
# (…index.cfm?p=89&…&invD2DClientId=40) after a long and useless hunt through
# the campaign picker — see feedback_ask_for_the_url.
ENERGY_WELLS_CAMPAIGN_ID = "40"


# Calvin Ribera — ENERGY WELLS, added 2026-08-28 (Raf's Loom).
#
# NAME: ownerville spells him "Calvin RIBERA" (office 22162, Vernon Inc.);
# everyone says "Rivera". That is an ICD-alias row, not a per-report patch, and
# it is already in the alias sheet — impersonation resolves either spelling.
#
# NO CAMPAIGN PIN, and that is deliberate: he is Energy-Wells-ONLY, so the
# campaign he lands on after impersonation already IS Energy Wells. Pinning
# Raf's "3" here would be actively wrong — that is RES AT&T.
#
# VERIFIED 2026-08-28 by --probe-campaigns: his Disposition grid carries every
# column the scraper needs ("missing: nothing"), so this office needs no
# schema work. Raf said Energy Wells also counts "VL" as a talk-to; there is
# NO VL column in the live grid (the 13 extras are the same TM metadata and
# side dispositions fiber has), so Total Talk To is the standard sum until
# somebody can point at what VL is called on screen.
CALVIN = {
    "key": "calvin",
    "name": "Calvin Ribera",
    "ov": "impersonate",
    # RES-ENERGYWELL. Megan read it off the live URL 2026-08-29 after a long
    # and useless hunt through the campaign picker — invD2DClientId=40. It MUST
    # be pinned: the campaign is a sticky session-global, so with no pin Calvin
    # inherits whatever Raf's pull left it on (AT&T), which is exactly what he
    # was silently doing.
    # Used by the GAP-LIST pull (p=510). The BOARD pull pins its campaign
    # through rashad_metrics.knocks_pull.CAMPAIGN_OVERRIDES, which forces every
    # office to 3 (RES AT&T) unless listed — this field alone does NOT reach
    # it, which is why Calvin returned zero rows even after it was set. Both
    # say 40; change them together.
    "campaign_id": ENERGY_WELLS_CAMPAIGN_ID,
    "group": "ENERGY WELLS DOMINATION",
    # EVERY 30, not the 15-minute default (Raf, 2026-09-12: "for the energy
    # well group chat, it's pulling every 15 minutes — can you change it to
    # every 30 minutes instead?"). Set on all THREE offices that feed this
    # chat — Calvin, JAY_ATT and JAY_EW — because the cadence Raf is watching
    # is the chat's, and leaving any one of them at 15 would keep boards
    # landing in that room on the old rhythm. Raf's own rooms are untouched.
    "cadence_min": 30,
    "label": "Calvin",
    # Shown in the post's header (Megan 2026-08-30). Raf's office runs one
    # campaign and its name would say nothing; this chat is named for the
    # campaign, and Jay will run TWO, so the board has to say which one it is.
    "campaign_label": "EnergyWell",
    # Chan's comparison line, ON (Megan 2026-08-30 listed it as missing).
    # He is a FIBER office, so the two are different businesses — his line
    # fills the columns the shapes SHARE (knocks, talk-tos, times, gaps) and
    # blanks under VL and Presentation, which fiber has no equivalent of.
    # Blank there is honest; the alternative was no board at all.
    "compare": True,
    # ON 2026-08-29 once both halves were in: the campaign pinned above, and
    # an Energy Wells COLUMN SET (its grid has Not Interested / Presentation /
    # VL where fiber has Talk To - Not Interested / Presentation - Not
    # Interested / Sale, so the fixed fiber column list raised on it). Both the
    # scrape and the board now detect the shape by its VL column.
    # BACK ON 2026-09-09. Parked on 09-02 because ownerville would not change
    # the campaign for an IMPERSONATED office — the pin "loaded" and reverted,
    # so Calvin's grid came back B2B Box-shaped and both of Jay's held the same
    # reps. Megan reported it to the vendor and it was fixed. Proved before
    # re-enabling, on 09-08 data: Calvin @40 -> Energy-Wells-shaped, 2 reps
    # (Calvin Ribera, Scott Varnell); Jay @3 -> 9 reps; Jay @40 -> 2 reps, and
    # the two sets DIFFER — which is the whole test, since identical sets are
    # what "the pin did not take" looks like.
}

# Jay Turnage — Clear View Consultants, Inc., account 21959, 144 sales reps.
# TWO SEPARATE reports, not combined (Raf: "not combined, 2 separate reports,
# knocks posted for each").
#
# LIVE 2026-08-30 — Office Access granted.
#
# BOTH need an explicit campaign pin, unlike Calvin. Calvin is Energy-Wells-
# only so his post-impersonation default is already the right campaign; Jay
# runs both, so whichever he happens to land on would silently decide which
# report is which.
#
# ONE OFFICE, TWO CAMPAIGNS is also why the campaign now travels with the PULL
# JOB. CAMPAIGN_OVERRIDES in knocks_pull is keyed by office NAME and holds one
# value per office, so it cannot express this at all — putting Jay there would
# quietly give both of his reports the same campaign.
#
# 144 reps is three times Raf's roster — worth an eye on the first board for
# how the image reads at that length before assuming the layout holds.
JAY_ATT = {
    "key": "jay_att",
    "name": "Jay Turnage",
    "ov": "impersonate",
    "campaign_id": "3",              # RES AT&T, same id Raf's office pins
    "group": "ENERGY WELLS DOMINATION",
    "cadence_min": 30,               # Raf 2026-09-12 — see CALVIN
    "label": "Jay",
    "campaign_label": "AT&T",
    "compare": True,
    # BACK ON 2026-09-09. Parked on 09-02 because ownerville would not change
    # the campaign for an IMPERSONATED office — the pin "loaded" and reverted,
    # so Calvin's grid came back B2B Box-shaped and both of Jay's held the same
    # reps. Megan reported it to the vendor and it was fixed. Proved before
    # re-enabling, on 09-08 data: Calvin @40 -> Energy-Wells-shaped, 2 reps
    # (Calvin Ribera, Scott Varnell); Jay @3 -> 9 reps; Jay @40 -> 2 reps, and
    # the two sets DIFFER — which is the whole test, since identical sets are
    # what "the pin did not take" looks like.
}

JAY_EW = {
    "key": "jay_ew",
    "name": "Jay Turnage",
    "ov": "impersonate",
    "campaign_id": ENERGY_WELLS_CAMPAIGN_ID,
    "group": "ENERGY WELLS DOMINATION",
    "cadence_min": 30,               # Raf 2026-09-12 — see CALVIN
    "label": "Jay",
    "campaign_label": "EnergyWell",
    "compare": True,
    # BACK ON 2026-09-09. Parked on 09-02 because ownerville would not change
    # the campaign for an IMPERSONATED office — the pin "loaded" and reverted,
    # so Calvin's grid came back B2B Box-shaped and both of Jay's held the same
    # reps. Megan reported it to the vendor and it was fixed. Proved before
    # re-enabling, on 09-08 data: Calvin @40 -> Energy-Wells-shaped, 2 reps
    # (Calvin Ribera, Scott Varnell); Jay @3 -> 9 reps; Jay @40 -> 2 reps, and
    # the two sets DIFFER — which is the whole test, since identical sets are
    # what "the pin did not take" looks like.
}

# Jay is BACK IN, behind a guard rather than on trust (2026-09-01). Earlier
# that evening impersonating him fell THROUGH to the master office instead of
# failing: his board carried Raf's exact 37 reps and Raf's exact gap list and
# posted to the Energy Wells chat titled "Jay — AT&T". Raf's numbers wearing
# Jay's title is worse than a blank board, because nobody reading it can tell.
#
# What makes him safe to list again is not a fix to impersonation — ownerville
# gives an impersonated session the same rqst as master, so a fall-through
# cannot be detected from the session at all. It is that run.py now checks
# IDENTITY IN THE DATA: two offices returning the same rep ids cannot both be
# real, and a gap list whose people are not on this office's board is not this
# office's gap list. A fall-through now produces NO board for Jay instead of
# Raf's board with Jay's name on it.
# Lajahnik "Lala" Valentine — Aventis Consulting, Inc. (Utah). Owner coming
# from Lumen into AT&T fiber, under no captainship. Raf 2026-10-08 (email
# "Metrics reporting"): "send out a dispositions email for her every night and
# every morning". She has no channel or chat with us, so the board goes to her
# INBOX only:
#   * NIGHT — one fixed slot, 9:00 PM on HER clock (Mountain = 10 PM Central,
#     the last tick the weekday wrapper admits). Saturday's field ends at 8 PM,
#     so there is no Saturday night mail; Sunday's morning recap covers it.
#   * MORNING — not a slot here: the selling-day window never opens in the
#     morning. Schedule entry `lajahnik_dispositions_morning` re-sends
#     YESTERDAY's full board with --date yesterday --force.
# Impersonation needs Office Access from her in OwnerVille, same as Jay. A
# fall-through to Raf's office is caught by the identity check in run.py (no
# board rather than Raf's board with her name on it).
LALA = {
    "key": "lajahnik",
    "name": "Lajahnik Valentine",
    "ov": "impersonate",
    "campaign_id": "3",              # RES AT&T — she sells AT&T fiber
    "label": "Lala",
    "campaign_label": "AT&T",
    "tz": "America/Denver",
    "destinations": [
        {"kind": "email", "name": "", "channel_id": "",
         "emails": ["lajahnikv@gmail.com"],
         # 0 = SLOT_CADENCE (defined below): fixed times, read `slots`.
         "cadence_min": 0, "slots": ["21:00"],
         # A tick lost at 9:00 (ownerville busy) still sends up to 9:59.
         # 2026-12-01 she got no night mail: 9:00 SKIPPED, then "nothing due".
         "catch_up_min": 60},
    ],
}

# Lala's QUANTUM FIBER reps — the same office on a second campaign, same
# shape as Jay's two. She asked 2026-10-12 ("will this only share the AT&T
# people? I have people on Quantum Fiber as well"). Probed that morning on
# Lucy 1 (rerun-2026-10-12-070813-gap_alerts.log): campaign 7 is on her
# office (invD2DClientId 7 x11 in the page links), its grid has battery /
# device / coverage columns AT&T's does not, and the scraper reads it as-is.
# Its own email, so each board says which team it is.
# Previewed to Eve's inbox on 10/11 data (3 reps: Biancy Torres Rojas, Paris
# Spaulding, Oakleigh Harbaugh — none on her AT&T board), live to Lala
# 2026-10-12. Also rides `lajahnik_dispositions_morning`.
LALA_QF = {
    "key": "lajahnik_qf",
    "name": "Lajahnik Valentine",
    "ov": "impersonate",
    "campaign_id": "7",              # RES-ATT-Quantum Fiber
    "label": "Lala",
    "campaign_label": "Quantum Fiber",
    "tz": "America/Denver",
    "destinations": [
        {"kind": "email", "name": "", "channel_id": "",
         "emails": ["lajahnikv@gmail.com"],
         "cadence_min": 0, "slots": ["21:00"],
         # A tick lost at 9:00 (ownerville busy) still sends up to 9:59.
         # 2026-12-01 she got no night mail: 9:00 SKIPPED, then "nothing due".
         "catch_up_min": 60},
    ],
}

# ENERGY WELLS DOMINATION — RETIRED 2026-10-15. Raf (Slack, 10/14 8:50 PM):
# "We can turn this off, the guys are no longer going to be selling for energy
# well". All THREE rows that feed that chat go off together — Jay's AT&T board
# included, because that chat was its only destination — so nothing lands in
# the room at all. Rows stay wired (not deleted) so /knocks history and the
# shared-chat tests still describe them; flip enabled back to bring one home.
for _retired in (CALVIN, JAY_ATT, JAY_EW):
    _retired["enabled"] = False

OFFICES: List[Dict] = [RAF, CALVIN, JAY_ATT, JAY_EW, LALA, LALA_QF]

# --- self-serve enrollments ---------------------------------------------------
# Offices that signed themselves up through the Daily Dispositions link
# (disposition_signup/app.py) and that Megan confirmed. The form writes the
# Sheet; `disposition_signup.apply --write` materializes this file; this merges
# it. Same shape as the dicts above plus the fields the form asks for that a
# hardcoded row has never needed:
#
#   cadence_min    15 | 30 | 60   — how often THIS office is sent (Raf's
#                                   question 4). Absent = TICK_MINUTES.
#   deliver        ["imessage", "email"] — absent = ["imessage"], which is what
#                                   every hardcoded row does today.
#   email_to       [addr, ...]     — only read when "email" is in deliver.
#   slack_channel  "C..."          — this office's own channel for the hourly
#                                   post. Absent = SLACK_HOURLY_CHANNEL, which
#                                   is Raf's org's room and must never be the
#                                   silent default for someone else's board.
#
# A hardcoded key always wins: if a form row somehow lands under an existing
# key, the reviewed code is the truth and the file is ignored for that office.
ONBOARDED_JSON = Path(__file__).resolve().parent / "onboarded_offices.json"


def _merge_onboarded() -> None:
    import json
    if not ONBOARDED_JSON.exists():
        return
    try:
        rows = json.loads(ONBOARDED_JSON.read_text())
    except Exception as e:                           # noqa: BLE001
        # A broken file must not take the whole report down with it — the
        # hardcoded offices still have a day to run.
        print("[gap_alerts.config] ignoring %s: %s: %s"
              % (ONBOARDED_JSON.name, type(e).__name__, str(e)[:120]))
        return
    have = {o.get("key") for o in OFFICES}
    for r in rows:
        if not isinstance(r, dict) or not r.get("key") or r["key"] in have:
            continue
        OFFICES.append(r)
        have.add(r["key"])


_merge_onboarded()


def cadence_for(cfg: Dict) -> int:
    """How many minutes between this office's sends. Only values that divide
    60 AND are multiples of TICK_MINUTES survive — anything else drifts across
    the hour, and the wrapper only wakes Python on the quarter hour anyway, so
    a stray 20 would fire at :00 and then not again until the next :00."""
    try:
        want = int(cfg.get("cadence_min") or TICK_MINUTES)
    except (TypeError, ValueError):
        return TICK_MINUTES
    if want < TICK_MINUTES or want % TICK_MINUTES or 60 % want:
        return TICK_MINUTES
    return want


def destinations(cfg: Dict) -> List[Dict]:
    """Every place this office's board goes, each with its own cadence.

    {kind: "imessage"|"slack"|"email", name, channel_id, emails, cadence_min,
     offset_min}

    An office can now list SEVERAL — the owners' room every 15 minutes and the
    rep channel once an hour (Megan 2026-09-01) — which is why cadence lives on
    the destination and not on the office.

    `offset_min` (optional) shifts THIS destination's anchors within its
    cadence, so two rooms of one office on the same cadence do not fire
    together — see dest_offset.

    A HARDCODED row has no `destinations` key, and its shape is translated here
    rather than in four call sites: its `group` at the office cadence, plus the
    org Slack channel hourly when slack_hourly is set. That is exactly what Raf,
    Calvin and Jay have had, so nothing about their sends changes.
    """
    listed = cfg.get("destinations")
    if listed:
        out = []
        for d in listed:
            if not isinstance(d, dict) or not d.get("kind"):
                continue
            d = dict(d)
            d.setdefault("cadence_min", TICK_MINUTES)
            out.append(d)
        return out
    out = []
    if (cfg.get("group") or "").strip():
        out.append({"kind": "imessage", "name": cfg["group"].strip(),
                    "cadence_min": cadence_for(cfg)})
    if cfg.get("slack_hourly"):
        out.append({"kind": "slack", "name": "",
                    "channel_id": (cfg.get("slack_channel") or "").strip()
                                  or SLACK_HOURLY_CHANNEL,
                    "cadence_min": 60})
    for addr_key in ("email_to",):
        if cfg.get(addr_key):
            out.append({"kind": "email", "emails": list(cfg[addr_key]),
                        "cadence_min": cadence_for(cfg)})
    return out


def guest_destinations(cfg: Dict, guest: str = "") -> Dict:
    """{guest office: [destination, …]} for the reps who knock under this
    office but belong to somebody else, or {} for an office with none.

    Same destination shape as `destinations()`, so the cadence, the offset and
    the anchor bookkeeping are the ones every other room already uses — a
    guest's room is a room, not a special case. `guest` narrows it to one.
    """
    raw = cfg.get("guests") or {}
    out = {}
    for name, dests in raw.items():
        if guest and name.strip().lower() != guest.strip().lower():
            continue
        clean = []
        for d in dests or []:
            if not isinstance(d, dict) or not d.get("kind"):
                continue
            d = dict(d)
            d.setdefault("cadence_min", TICK_MINUTES)
            clean.append(d)
        if clean:
            out[name] = clean
    return out


# A destination with cadence_min == 0 runs at FIXED TIMES (its `slots`), not
# on an interval — Cody Cannon's shape: first knocks, money lap, end of day.
SLOT_CADENCE = 0


def dest_slots(dest: Dict) -> List[str]:
    """['14:00', '17:15', ...] for a fixed-times destination, else []. Only
    quarter-hour slots survive: the job wakes on the quarter hour, so a 17:20
    would never fire and silently promising it is worse than dropping it."""
    # `x or default` would swallow this: SLOT_CADENCE is 0, which is falsy,
    # so a fixed-times destination read that way looks like "no cadence set"
    # and quietly becomes a 15-minute one — ninety boards a day instead of
    # three.
    raw = dest.get("cadence_min")
    if raw is None or int(raw) != SLOT_CADENCE:
        return []
    out = []
    for t in dest.get("slots") or []:
        t = str(t).strip()
        try:
            h, m = [int(x) for x in t.split(":")]
        except Exception:                            # noqa: BLE001
            continue
        if 0 <= h <= 23 and 0 <= m <= 59 and m % TICK_MINUTES == 0:
            out.append("%02d:%02d" % (h, m))
    return out


def dest_catch_up(dest: Dict) -> int:
    """Minutes after a fixed slot during which a MISSED slot is still sent
    (`catch_up_min` on the destination). 0 = never late, the default: most
    slots are moments. Only meaningful on a fixed-slot destination."""
    try:
        return max(0, int(dest.get("catch_up_min") or 0))
    except (TypeError, ValueError):
        return 0


def dest_cadence(dest: Dict) -> int:
    """This destination's cadence, clamped the same way an office's is: it must
    divide 60 AND be a multiple of TICK_MINUTES, or it drifts across the hour
    and the wrapper — which only wakes Python on the quarter hour — would fire
    it at :00 and then not again until the next :00."""
    raw = dest.get("cadence_min")
    if raw is None or raw == "":
        return TICK_MINUTES
    try:
        want = int(raw)                  # NOT `raw or TICK_MINUTES`: 0 is real
    except (TypeError, ValueError):
        return TICK_MINUTES
    # Fixed-times mode is NOT an interval and must not be clamped up to the
    # tick — 0 is a real value here, and rounding it to 15 would turn Cody's
    # three boards a day into ninety.
    if want == SLOT_CADENCE:
        return SLOT_CADENCE
    if want < TICK_MINUTES or want % TICK_MINUTES or 60 % want:
        return TICK_MINUTES
    return want


def dest_channel(dest: Dict) -> str:
    """The Slack channel this destination posts to. NEVER falls back to the
    module default for a form-built destination: SLACK_HOURLY_CHANNEL is Raf's
    org's room, and inheriting it silently would put one office's numbers in
    front of another."""
    return (dest.get("channel_id") or "").strip()


def dest_label(dest: Dict) -> str:
    kind = dest.get("kind", "?")
    if kind == "email":
        where = ", ".join(dest.get("emails") or []) or "?"
    else:
        where = dest.get("name") or dest.get("channel_id") or "?"
    return "%s:%s" % (kind, where)


# WHOSE OwnerVille login each box is supposed to be carrying. Lucy 1 is Raf's,
# Lucy 2 is Carlos's — the standing rule, now written where the code can check
# it instead of only in someone's memory.
#
# 2026-09-01: Lucy 1's session was switched to Carlos to look at a B2B office.
# Nothing errored. `is_master_office` compares the name in CONFIG, not the name
# actually logged in, so Raf's board was pulled from Carlos's office and came
# back empty, and every impersonation target vanished because Carlos's Office
# Access list is not Raf's. Boards silently stopped for 40 minutes.
# From the one roster (automations/shared/fleet.py). Lucy 3 and Lucy 4 were
# MISSING here, so `expected_owner()` returned "" on the box most likely to be
# mid-rerun and the line fell back to "this machine's owner".
MACHINE_OWNER = _fleet.MACHINE_OWNER


def expected_owner(machine: str = "") -> str:
    return MACHINE_OWNER.get((machine or this_machine()).strip(), "")


def this_machine() -> str:
    """This box's profile name — the same marker mini_control reads. A laptop
    with no marker is 'Lucy 1', which is what it has always been."""
    try:
        from automations.day_orchestrator.mini_control import _machine_profile
        return _machine_profile()
    except Exception:                                # noqa: BLE001
        return "Lucy 1"


# WHICH BOXES CAN ACTUALLY SEND AN iMESSAGE FROM A LaunchAgent.
#
# Not a preference and not a capability of the machine — a macOS CONSENT, and it
# is granted per EXECUTABLE IDENTITY. On Lucy 1 the Allow was clicked for
# /bin/bash on a wrapper, which is the identity this job runs as, so it texts.
# On Lucy 2 the Allow was clicked for the mini_control poller (.venv/bin/python,
# 2026-08-03) and NOT for a wrapper — which is precisely why b2b_dispositions
# never sends from its scheduled job and queues its texts to the poller instead.
#
# An unconsented send does not raise. It BLOCKS on a dialog nobody is there to
# click, for about five minutes, every tick. So the send loop asks this first
# and skips the route out loud rather than hanging the pass.
#
# To put texting on a new box: send once from the identity the agent runs as,
# with someone at the keyboard to click Allow, then add the machine here.
# LUCY 3 IS IN, as of 2026-09-15 12:20 — and how it got here is the whole
# point of this set. A text AND a picture were SEEN landing in the Admin
# Staff chat, sent by the orchestrator under launchd, not by a terminal.
# What follows is the history, kept because the distinction cost most of a
# morning and will cost it again otherwise.
# A test message from deploy/text_consent_check.sh was seen landing in the
# Alphalete Partners chat on 2026-09-15 -- but that script runs from a
# terminal, so the Allow it collected belongs to TERMINAL. This send loop runs
# under the orchestrator's python, which is a different executable identity
# and holds no grant of its own (schedule_config's new_start_sat_texts note
# says the same thing from the other side: on Lucy 1 it is the orchestrator
# python that holds it, never a bash wrapper).
#
# CONFIRMED THE HARD WAY, same day: `lucy rerun imessage_identity_probe` on
# Lucy 3 ran 12:01:36 -> 12:05:41 and died with
#     Messages got an error: AppleEvent timed out. (-1712)
# Four minutes of nothing, which IS what an ungranted identity looks like --
# it blocks on a dialog nobody is there to click. Terminal on that machine
# texts fine; the orchestrator has its own grant and does not have it.
#
# Closed by deploy/grant_orchestrator_messages.sh: it queues the probe and
# kickstarts com.alphalete.mini-control so the POLLER raises the dialog, which
# is the only way the right identity gets asked. Typing the same send in a
# terminal grants Terminal and changes nothing here.
#
# For the next machine: run that script on it, click Allow, see both the line
# and the image arrive, and only then add it below.
# From the one roster. The instruction just above still stands and is now
# written where the code reads it: flip `can_text` in fleet.py for the next
# machine only after running that script ON it and seeing both the line and
# the image arrive.
TEXTING_MACHINES = set(_fleet.TEXTING_MACHINES)


def can_text(machine: str = "") -> bool:
    return (machine or this_machine()).strip() in TEXTING_MACHINES


def for_this_machine(offices: List[Dict]) -> List[Dict]:
    """Only the offices THIS box can actually reach.

    An office is impersonated from the machine whose OwnerVille login has
    access to it — Lucy 1 is Raf's (D2D), Lucy 2 is Carlos's (B2B) — so the
    same registry is read by both runners and each takes its own half. A row
    with no `machine` is a hardcoded office and belongs to Lucy 1, which is
    where every one of them has always run.
    """
    here = this_machine()
    return [o for o in offices
            if (o.get("machine") or "Lucy 1").strip() == here]


# THE STAND-IN SWITCH. False = wired but posting nothing by itself: a hand run
# naming the office (--only rafael) still builds it, which is how the board is
# previewed before this goes live. True = Lucy 1 posts for an office whose own
# computer is dark, and only while it is.
ECO_COVER_LIVE = True     # live 2026-12-21, after the preview to Megan's DM
_ECO_DARK: Dict[str, bool] = {}          # one answer per process (one tick)


def _eco_dark() -> bool:
    if "v" not in _ECO_DARK:
        try:
            from automations.alphalete_sales_board import eco_cover
            _ECO_DARK["v"] = bool(eco_cover.dark_cached(log=lambda *_a: None))
        except Exception:  # noqa: BLE001 -- unknown is "his computer is fine"
            _ECO_DARK["v"] = False
    return _ECO_DARK["v"]


def covering(only: str = "") -> List[Dict]:
    """Offices this machine is standing in for right now (see RAF's
    `cover_destinations`). Each comes back as a COPY that is switched on with
    the stand-in rooms and nothing else, so the real row -- and everything
    else that reads it -- still says his board is off here."""
    named = {k.strip().lower() for k in (only or "").split(",") if k.strip()}
    out = []
    for o in OFFICES:
        if o.get("enabled", True) or not o.get("cover_destinations"):
            continue
        if o["key"] in named or (ECO_COVER_LIVE and _eco_dark()):
            # compare=False: his own computer's board has no same-day Chan
            # line above the office total, so the stand-in has none either.
            c = dict(o, enabled=True, leader_tags=False, compare=False,
                     destinations=[dict(d) for d in o["cover_destinations"]])
            c.pop("floor_text", None)
            out.append(c)
    return out


def enabled(only: str = "") -> List[Dict]:
    """The offices that actually run. A row with enabled=False is WIRED but
    switched off — Jay's two are waiting on Office Access, and a live row we
    cannot impersonate would fail every tick and open incidents instead of
    posting. Plus any office this machine is standing in for (covering)."""
    return for_this_machine(covering(only)
                            + [o for o in OFFICES if o.get("enabled", True)])


def office(key: str) -> Optional[Dict]:
    for o in OFFICES:
        if o["key"] == key.strip().lower():
            return o
    return None


# --- the card -----------------------------------------------------------------
CARD_TITLE = "KNOCKS & DISPOSITIONS"
PANEL_TODAYS_ACTIVITY = "TODAY'S ACTIVITY"
PANEL_GAPS = "REPS OVER 15 MIN GAP"

# --- the gap list, as TEXT ----------------------------------------------------
# Raf's second Loom (2026-08-28): the gap CARD is gone. "It's just too much
# friction... what I want it to be is just a text message... listed out
# alphabetically of who is at 15 minutes or more gaps. And then every time
# there's a new one, similar to the sales board, have it post a fire emoji, that
# way we know this is the newest person that just made the list so we know who
# to text."
#
# Alphabetical, NOT longest-dark-first. That was right when the card was a
# picture you scanned top-down; this list is read as a to-text list, and the
# emoji — not the ordering — is what says "act on this one".
#
# Clock, not fire (Megan 2026-08-28) — fire already means a SALE in the sales
# board texts these same people read, and a gap is the opposite of a sale.
GAP_TEXT_HEADER = "15 min of gaps"
GAP_NEW_EMOJI = "\u23F0"

# --- send gate ----------------------------------------------------------------
# The scheduled job keeps running and keeps building whatever this says; False
# only stops the texting. Paused 2026-08-28 for a layout review, resumed the
# same day once Megan had seen it. One constant, no reinstall — that is the
# lever to reach for when something needs to stop going to the room NOW.
SEND_ENABLED = True

# Chan Park's TOTAL line under Raf's board (Raf 2026-08-28: "can we have it
# compare to chans every 15 minutes"). Resolved through the shared alias table,
# pulled in the SAME ownerville session as Raf — a comparison must never cost
# its own login at four ticks an hour. Set False to drop the line; a failed
# comparison already drops it on its own without touching the board.
COMPARE_TO_CHAN = True

# --- the hourly Slack post ----------------------------------------------------
# Raf 2026-08-29: "On our slack lvl 1 chat, once an hr can we get it posted
# there please? Ranked highest knocks to least. I put myself on blast, everyone
# is trying to beat me, if they do, they get owner pay."
#
# ONCE AN HOUR, not every tick: the chat texts run every 15 minutes because the
# people in them are acting on gaps; a channel of reps reading a leaderboard
# does not need four a hour, and four would train them to scroll past it.
#
# The board is ALREADY ranked highest-knocks-first — that is what the iMessage
# post has carried since it was ranked, so "ranked highest to least" needs no
# separate sort here.
#


def compares(cfg: Dict) -> bool:
    """Does this office's board carry Chan's comparison line? Per-office since
    Calvin arrived: Chan is fiber, and his totals under an Energy Wells board
    would compare two different businesses."""
    return bool(COMPARE_TO_CHAN and cfg.get("compare", True))

# "Avg Knocks / Hr" + "Avg Doors / Rep" on the board (Raf 2026-08-28).
# Previewed, then rolled out to every knock board — the renderer now defaults
# them on, so this is only an explicit local override.
RATE_COLUMNS = True

# Raf 2026-08-29: "can we turn the total doors knocked bright green once the
# rep hits 140 please". Rep rows only — the target is a rep's day, and a green
# office total would be claiming something else.
#
# NONE, NOT 140 (Megan 2026-09-12). A number here is an explicit override that
# BEATS the day's real target, so a flat 140 greened a weekday rep who was 20
# doors short of the 160 Raf actually asks for — every weekday since. The
# renderer's default already varies by day (160 weekday / 140 Saturday); this
# override was what kept that fix from ever reaching his board.
#
# 140 was never wrong, it was just Saturday's number written down during a
# Saturday conversation. Set an integer here again only to pin a bar that is
# genuinely the same every day.
KNOCKS_GREEN_AT = 140

# The screenshot needs a real viewport; the JSON pull did not. Tall on purpose —
# a plain screenshot only sees what is in-frame, and Raf's roster is ~48 reps
# against Carlos's ~22.
VIEWPORT = {"width": 1680, "height": 1600}

# --- delivery format ----------------------------------------------------------
# Raf 2026-08-27, after the first two-panel card landed: "Can we make it a PDF
# so it's easier to see please?" Stacking his ~48-rep roster above the gap card
# made one very tall, very narrow image, which Messages shows inline as an
# unreadable sliver.
#
# Carlos hit the same wall on 8/6 and split his post into TWO pictures — that
# works at his ~22 reps. Raf's roster is more than twice that, so even a split
# leaves a sliver; a PDF opens full-screen and zooms, which is what he asked for.
SEND_AS_PDF = True

# A PDF page taller than this many times its width gets sliced into more pages.
# The whole point is that a page fits the screen at fit-to-width; one enormous
# page would just move the squinting from Messages into Preview.
PDF_MAX_ASPECT = 1.45

# Slices overlap by this many pixels so a rep row cut by a page break still
# appears whole on the next page. Cheap insurance against the one thing a naive
# slice gets wrong.
# Slices no longer overlap — the cut snaps to the gap BETWEEN rows, so nothing
# is severed and nothing needs repeating. Kept at 0 as the record of why.
PDF_SLICE_OVERLAP_PX = 0

# Render at N device pixels per CSS pixel, so the screenshot carries N× the
# detail. The panel is narrower than the PDF page, so a viewer scales it up and
# 1× text arrives soft — the only real fix is capturing more pixels, since
# nothing recovers detail a screenshot never took.
#
# NOT CSS ZOOM, and the difference is the whole lesson of 2026-08-27. Zoom
# scales the LAYOUT: at zoom=2 the rep column went narrow, every name wrapped
# onto two lines, the panel came back twice as tall, and it sliced into 29
# near-empty pages. Raf called it "mushed". device_scale paints the SAME layout
# with more pixels — nothing reflows, aspect ratios are unchanged, so the page
# count and the row cuts come out exactly as they do at 1×.
#
# Same knob tableau_screenshots has used for crisper Tableau posts.
#
# 2 -> 3 on 2026-08-27: at 2x the text was legible but still soft once Raf
# zoomed in, and zooming in is the whole reason this is a PDF. 3 is 50% more
# linear resolution. Safe to turn precisely because it is NOT zoom: the layout
# is identical, so page counts and row cuts do not move. The cost is a bigger
# screenshot and a slightly longer run — worth watching against
# MIN_SEND_GAP_MINUTES, which has to stay under (cadence - runtime).
CAPTURE_DEVICE_SCALE = 3

# The gap card is drawn by us, not screenshotted, so it has to be drawn bigger
# to match. A 1× card beside a 2× screenshot on one page width is visibly the
# softer of the two, and the PDF should read as one document.
CARD_RENDER_SCALE = 3

# WINDOW SIZE: left at the launcher's default ON PURPOSE. See capture_window().
BASE_WINDOW = (1680, 1280)


def capture_window():
    """The launcher default, unscaled.

    Scaling the window WITH the device scale is arithmetically right — the
    window is in device pixels, so 1680 at scale 3 is a 560px CSS viewport and
    OwnerVille lays the page out phone-width, which is why the "3x" capture came
    back only 993px wide. But actually doing it (5040x3840) broke the capture
    outright: the crop came back 3462x40 — three thousand pixels wide and FORTY
    tall, i.e. the rep list gone, an empty strip texted to the room
    (2026-08-27). Something in that layout leaves the measured element collapsed
    at the moment we shoot; a 1280 CSS-px-tall viewport is far taller than the
    page normally gets, and the list very likely had not laid out yet.

    So this stays unscaled: dpr 3 on the default window gives a complete,
    correct 993x8557 capture. Sharpening past that means finding out WHY the
    element collapses in a tall viewport — worth a proper look, not another live
    iteration in front of the room.
    """
    return BASE_WINDOW

# --- the selling day (machine-local; Lucy 1 is Central) -----------------------
# Ticks every 15 minutes inside these windows (Megan 2026-08-26):
#     Mon–Fri  1:30pm – 10:00pm
#     Saturday 10:45am – 8:00pm    (Megan 9/5)
#     Sunday   off entirely
#
# Saturday has its OWN START AND its own end — it is the one day the field is
# out in the morning and the one day it goes in early. Every other
# short-interval job in this repo happens to share one window across the week,
# so this is the thing to notice when editing: there are two windows here, not
# one window with a short Saturday. Neither the starts nor the ends agree.
#
# The END is load-bearing. Once the field stops knocking, EVERY rep reads
# "inactive 90 min ago" and the card degenerates into the whole roster — a wall
# of red that says nothing. That is why the day is fenced to the hours reps are
# actually out rather than left to run to midnight.
DAY_START_HHMM = (13, 30)
DAY_END_HHMM = (22, 0)   # 10pm (Raf, 2026-08-28: "can we have this come till 10:00pm")
SATURDAY_START_HHMM = (10, 45)   # Raf 2026-08-29: "can it start at 10:45am"
# 8:00pm (Megan, 2026-09-05). Saturday has its own START (10:45am; the field is
# out in the morning) AND its own END — it is NOT the weekday's 10pm. A prior
# session that same day pushed this to 22:00 to match the weekday; Megan
# corrected it to 8pm within the hour. Read the 9/05 history entries below as
# "too early, then overshot", not as "longer is always safer".
#
# HISTORY, because this number has now been wrong twice in the same direction
# and both times it read as "Lucy is shut down":
#   8/29  Saturday sat at 5:00pm while weekdays had already moved to 10pm —
#         the 8/28 "till 10:00pm" was applied to DAY_END_HHMM only (8473d41,
#         titled "on weekdays"). Texts appeared to die at 4:45 PM.
#   8/30  Moved to 6:30pm.
#   9/05  Still too early at 6:30pm. The team was live in the Partners chat at
#         8pm asking whether the report was dead while reps were in the field
#         closing. Refused ticks exit 0 in ~1s and log
#         "outside its window", so the failure is SILENT — nothing alerts.
#   9/05  Overshot to 10pm chasing that, on the reasoning that Saturday should
#         just be the weekday. Megan: 8pm. 8pm IS the Saturday standard — it is
#         where the field actually goes in on a Saturday, and the 8pm complaint
#         above was about 6:30, not about 8.
# Do not move this in either direction without Megan saying so.
#
# The END is load-bearing (see the block above): past the hour the field
# actually stops, every rep reads "inactive 90 min ago" and the card degenerates
# into the whole roster.
#
# CHANGING THIS ALSO MEANS CHANGING THE HOUR GATE in deploy/gap_alerts_5min.sh
# — that gate exits before Python ever runs, so config alone cannot widen the
# day. Keep the two consistent. Note the END IS INCLUSIVE (in_office_window
# uses start <= local <= end), so the 8:00 PM tick itself is a real slot and
# the bash gate has to admit hour 20, not stop at 19.
#
# 8PM IS A HARD STOP (Megan, 2026-09-05). On that evening this was briefly held
# open to 22:00 for one night because the 8pm change landed at ~8:15pm with the
# team still in the field — then reverted within the hour, because a hard 8pm is
# the actual intent. Do not re-open it "just for tonight" again: past 8pm every
# rep reads inactive and the card degenerates into the whole roster (the 8:42pm
# board that evening went out 46-of-46 flagged, 0 new, which is what that hold
# actually buys).
SATURDAY_END_HHMM = (20, 0)
WEEKDAYS = (0, 1, 2, 3, 4, 5)          # Mon-Sat; Sunday is not a selling day
SATURDAY = 5

# THIS CONSTANT ONLY LABELS COPY. The gate that actually enforces the cadence is
# MINUTE % 15 in deploy/gap_alerts_5min.sh (whose filename is historic — see the
# note at the top of that script). If the two ever disagree, THE WRAPPER WINS and
# this is the one that is wrong — read it there before believing this number.
#
# Walked 5 → 10 → 15: 5 from launch; 10 on 2026-08-27 (Raf — at 5 minutes the
# card arrived faster than the room could act on it); 15 on 2026-08-28 (Raf,
# "sending in the iMessage chat every fifteen minutes"). 60 divides by 15, so
# the anchors are a clean :00 :15 :30 :45 — keep any future value dividing the
# hour or the cadence drifts across it.
#
# CHANGE BOTH. MIN_SEND_GAP_MINUTES is NOT "just under this" — see its own note
# for why that reasoning was the 2026-08-27 bug.
TICK_MINUTES = 15

# HOW OFTEN PYTHON GETS TO DECIDE, as opposed to how often any one office is
# sent. Every office still gets its exact cadence; they just do not all land on
# the same anchor (Megan 2026-09-01: "1 ICD could go out at 1:15 1:30 1:45, 2nd
# could go out at 1:20 1:35 1:55 — that would be fine, just as long as it's
# every 15 min").
#
# THIS IS WHAT MAKES TWENTY OWNERS FIT. Un-staggered, every office on a
# 15-minute cadence is due at :00, :15, :30, :45 — twenty offices scraped in
# one burst, 1-4 minutes each, inside a 15-minute window. The pid lock would
# then SKIP the overrun, so boards would quietly stop arriving rather than
# erroring. Spread across three 5-minute buckets, each wake carries about a
# third of them.
#
# MUST DIVIDE every cadence in CADENCE_CHOICES, and the wrapper's minute gate
# has to match it (deploy/gap_alerts_5min.sh: MINUTE % 5).
WAKE_MINUTES = 5


def office_offset(cfg: Dict) -> int:
    """This office's stagger, a stable 0 / 5 / 10 derived from its key.

    Deterministic across processes — hashlib, NOT hash(), whose salt changes
    every interpreter start and would move an office's slot on every tick.
    Derived rather than configured so nobody has to hand out offsets, and so
    adding an office cannot collide two of them on purpose.
    """
    import hashlib
    key = str(cfg.get("key") or "")
    if not key:
        return 0
    buckets = max(1, TICK_MINUTES // WAKE_MINUTES)
    digest = hashlib.sha1(key.encode("utf-8")).digest()
    return (digest[0] % buckets) * WAKE_MINUTES

def dest_offset(dest: Dict, cfg: Dict) -> int:
    """This DESTINATION's stagger: the office's own offset plus the
    destination's optional `offset_min`.

    WHY A DESTINATION NEEDS ITS OWN. office_offset spreads DIFFERENT offices
    across the wake buckets so twenty of them do not all scrape at :00. It says
    nothing about two rooms of the SAME office, which share the key and so
    share the offset — put both on a 30-minute cadence and they land on the
    same two anchors every hour, which is one board pinging the same people
    twice (Raf, 2026-09-18: Partners at 15 and the A-Team at 30 collided on
    :00 and :30).

    `offset_min` is how a row says "this room takes the OTHER half of the
    hour": cadence 30 with offset_min 15 gives :15/:45 where offset 0 gives
    :00/:30. Clamped to a multiple of WAKE_MINUTES and reduced modulo the
    cadence — the job only wakes on the 5-minute grid, so an offset of 7 would
    describe anchors no tick ever lands on, and an offset of 45 on a 30-minute
    cadence is just 15.
    """
    base = office_offset(cfg or {})
    try:
        extra = int(dest.get("offset_min") or 0)
    except (TypeError, ValueError):
        extra = 0
    if extra <= 0 or extra % WAKE_MINUTES:
        return base
    cadence = dest_cadence(dest)
    if cadence <= 0:                     # fixed-times: moments, never shifted
        return base
    return base + (extra % cadence)


# A card is REFUSED if this office got one less than this many minutes ago.
#
# WHY IT EXISTS. The pid lock stops two ticks OVERLAPPING; it does nothing
# about two landing back to back, and the room reads two near-identical cards
# as a broken alert. A launchd job fires the moment it is (re)loaded and again
# after a wake, the Hub button runs on top of the schedule, and so does a
# `lucy rerun`. All three happened the first evening this went live.
#
# MUST BE WELL UNDER (cadence - runtime), and that is the part that bit us.
# It was set to 9 against a 10-minute cadence on the reasoning that "just under
# a full tick" was safest — but the guard measures from when the card SENT,
# while the cadence anchors on when the tick FIRES, and a run takes 1-4 minutes
# in between. So each send landed ~1.5 min after its anchor, the next anchored
# tick was only ~8.5 minutes later, and the guard ate it: every second tick
# skipped, a real cadence of 20 minutes, and Raf watching an empty chat
# (2026-08-27, "it's not posting? it's been over 10 min").
#
# 5 leaves room for the slowest run we have seen (3m52s) and still blocks what
# it is for: the :01 catch-up minute after a :00 send, a reinstall fire, a
# hand-run stacked on the schedule.
MIN_SEND_GAP_MINUTES = 5

# How long a tick may queue for the machine-wide ownerville session
# (tableau_patchright.OWNERVILLE_SESSION_LOCK) before giving the tick up.
#
# LONG ENOUGH TO OUTLAST A `/knocks`, which is the thing that actually takes
# it (Megan 2026-09-03: "the post should take priority over the individual
# request... we shouldn't just go blank for an enrolled service").
#
# 120s was chosen against the captainship build, which holds ownerville for
# ~2h — nothing survives that, so skipping is right and 240 fails just as
# cleanly. But the common case is not the build: it is somebody running
# `/knocks` in Slack through the Jiraiya bot, which takes the session for a
# few minutes per office. On 2026-09-03 three of those inside Raf's window
# (Cyrus Wade, Kash Rai, Rafael Hidalgo) cost him 8:15, 8:25 and 8:28. Two
# minutes was under the length of the thing it was waiting for, so an enrolled
# 15-minute post went blank for an ad-hoc request — backwards.
#
# The old worry — "queueing would stack ticks that all fire at once" — no
# longer applies: _dest_due compares ANCHORS now, so a tick that finally gets
# the session sends ONE board for the current anchor, not the pile it missed.
#
# This is the blunt half. The real rule is a priority reservation so an
# on-demand request QUEUES BEHIND a due scheduled post instead of racing it.
OWNERVILLE_SESSION_WAIT_S = 240

STATE_PATH = Path.home() / ".config" / "recruiting-report" / "gap_alerts_state.json"
LOCK_PATH = Path.home() / ".config" / "recruiting-report" / "gap_alerts.lock"

# Its OWN browser profile. The shared .browser_profile is held by the 4am batch
# and by anything else driving ownerville; a job that wakes up 96 times a day
# must never queue behind — or evict — one of those.
# Named .browser_profile_* on purpose: that wildcard is already in .gitignore,
# and this repo is PUBLIC — a profile dir holding a live OwnerVille session is
# one `git add .` away from being published. Same convention the captainship
# and other-office jobs use.
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / ".browser_profile_gap_alerts")


def window_for(weekday: int):
    """((start_h, start_m), (end_h, end_m)) for a weekday, or None on Sunday."""
    if weekday not in WEEKDAYS:
        return None
    if weekday == SATURDAY:
        return SATURDAY_START_HHMM, SATURDAY_END_HHMM
    return DAY_START_HHMM, DAY_END_HHMM


def window_label(weekday: Optional[int] = None) -> str:
    """'1:30 PM-8:30 PM' — for the log line that explains a skipped tick."""
    win = window_for(dt.datetime.now().weekday() if weekday is None else weekday)
    if not win:
        return "off (Sunday)"
    return "%s-%s" % (_fmt12(win[0]), _fmt12(win[1]))


def _fmt12(hm) -> str:
    h, m = hm
    # No %-I: Windows has no such format code and every report here has to
    # import on both platforms.
    return "%d:%02d %s" % (h % 12 or 12, m, "AM" if h < 12 else "PM")


# --- per-office windows -------------------------------------------------------
# Everything above is the ORG default, in Lucy 1's own clock (Central). An
# office that enrolled through the sign-up form brings its own: its timezone,
# and the hours its reps are actually out. Four offices in this company are
# EASTERN (see project_cody_knocks_intraday) — one Central window for all of
# them would text a Boston roster an hour after they went in.
#
# Per-office keys, all optional (absent = the org default above):
#   tz                "America/New_York" — IANA name, never an abbreviation
#   day_start/day_end  "13:30" / "22:00"  — Mon-Fri, in the OFFICE'S clock
#   sat_start/sat_end  "10:45" / "18:30"  — Saturday has its own start AND end
#   weekdays          [0..5] — Python weekday numbers; default Mon-Sat
DEFAULT_TZ = "America/Chicago"      # Lucy 1's clock, and the company's


def _hhmm(text: str, fallback):
    """'13:30' -> (13, 30). Anything unparseable falls back rather than
    raising: a typo in one office's row must not take the report down."""
    try:
        h, m = str(text).strip().split(":")
        h, m = int(h), int(m)
    except Exception:                                # noqa: BLE001
        return fallback
    if 0 <= h <= 23 and 0 <= m <= 59:
        return (h, m)
    return fallback


def office_now(cfg: Dict, now: Optional[dt.datetime] = None) -> dt.datetime:
    """`now` in the OFFICE'S clock. Falls back to the machine clock when the
    zone is missing or unknown — Windows has no system tz database unless
    `tzdata` is installed, and a missing zone must degrade to "Central-ish",
    never to a crash."""
    now = now or dt.datetime.now()
    name = (cfg.get("tz") or "").strip()
    if not name or name == DEFAULT_TZ:
        return now
    try:
        from zoneinfo import ZoneInfo
        here = now if now.tzinfo else now.astimezone()
        return here.astimezone(ZoneInfo(name)).replace(tzinfo=None)
    except Exception:                                # noqa: BLE001
        return now


def office_window(cfg: Dict, weekday: int):
    """((start_h, start_m), (end_h, end_m)) for this office on `weekday`, or
    None if it is not a selling day for them."""
    days = cfg.get("weekdays")
    days = tuple(days) if days else WEEKDAYS
    if weekday not in days:
        return None
    if weekday == SATURDAY:
        return (_hhmm(cfg.get("sat_start"), SATURDAY_START_HHMM),
                _hhmm(cfg.get("sat_end"), SATURDAY_END_HHMM))
    return (_hhmm(cfg.get("day_start"), DAY_START_HHMM),
            _hhmm(cfg.get("day_end"), DAY_END_HHMM))


# RAF'S OPEN SUNDAYS (Raf via Megan, 2026-10-04: "knock boards and sara alerts
# run today till 7pm CST as well as next Sunday and then stop on Sunday
# again"; Megan: "this is only for Raf"). HIS ROOMS ONLY -- every other office,
# Carlos's guest rooms included, keeps its own Sunday rule. The Sara alerts
# already run seven days (alphalete_sales_board); this opens the knock boards.
# A date here is Saturday's start to the 7pm close, Central; a date that has
# passed does nothing, so Sunday is off again by itself. Delete old dates.
# The wrapper (deploy/gap_alerts_5min.sh) has to let the job wake on these
# dates too -- keep the two in step.
RAF_OPEN_SUNDAYS = {
    "2026-10-04": ((10, 45), (19, 0)),
    "2026-10-11": ((10, 45), (19, 0)),
}


# ONE-DAY START TIMES FOR RAF (start only; the day's normal end stands).
# 2026-10-24 (Raf, #l10-alphalete): "For today, can we change first knock for
# Saturday to 9:45" -- then 9:15 from RAF["sat_start"] on. A passed date does
# nothing; delete old ones.
RAF_DATE_STARTS = {
    "2026-10-24": (9, 45),
}


def office_window_on(cfg: Dict, day: "dt.date"):
    """office_window, but by DATE: Raf's open Sundays and his one-day start
    times are the cases where the weekday alone does not decide."""
    if (cfg.get("key") or "") == RAF["key"]:
        if day.weekday() == 6:
            win = RAF_OPEN_SUNDAYS.get(day.isoformat())
            if win:
                return win
        start = RAF_DATE_STARTS.get(day.isoformat())
        win = office_window(cfg, day.weekday())
        if start and win:
            return start, win[1]
        return win
    return office_window(cfg, day.weekday())


def in_office_window(cfg: Dict, now: Optional[dt.datetime] = None) -> bool:
    """Is this office inside its own selling day, on its own clock?"""
    local = office_now(cfg, now)
    win = office_window_on(cfg, local.date())
    if not win:
        return False
    (sh, sm), (eh, em) = win
    start = local.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = local.replace(hour=eh, minute=em, second=0, microsecond=0)
    return start <= local <= end


def office_window_label(cfg: Dict, now: Optional[dt.datetime] = None) -> str:
    """'1:30 PM-10:00 PM America/New_York' — for the log line that explains a
    skipped office."""
    local = office_now(cfg, now)
    win = office_window_on(cfg, local.date())
    if not win:
        return "off today"
    return "%s-%s %s" % (_fmt12(win[0]), _fmt12(win[1]),
                         (cfg.get("tz") or DEFAULT_TZ))


# Zone abbreviations, spelled the way Megan spells them: CST/EST year-round,
# never CDT/EDT. The card is read by field reps, not by a clock nerd.
TZ_ABBREV = {"America/Chicago": "CST", "America/New_York": "EST",
             "America/Denver": "MST", "America/Phoenix": "MST",
             "America/Los_Angeles": "PST"}


def slot_label_for(cfg: Dict, now: Optional[dt.datetime] = None) -> str:
    """The clock stamp drawn on THIS office's card — their time, not Lucy 1's.

    An Eastern office reading "4:45 PM" on a board built at 5:45 their time
    cannot tell a fresh card from one that scrolled up, which is the only thing
    the stamp is for. Central stays bare (it is the company clock and the vast
    majority of boards); anywhere else carries its zone.
    """
    local = office_now(cfg, now)
    label = "%d:%02d %s" % (local.hour % 12 or 12, local.minute,
                            "AM" if local.hour < 12 else "PM")
    name = (cfg.get("tz") or DEFAULT_TZ).strip()
    if name and name != DEFAULT_TZ:
        return "%s %s" % (label, TZ_ABBREV.get(name, ""))
    return label


def any_office_in_window(now: Optional[dt.datetime] = None) -> bool:
    """Does ANY enabled office want this tick? The job's early exit.

    Was `in_selling_window()` — one Central window for everybody. Once offices
    bring their own timezone that check would gate an Eastern office's evening
    against a Central clock and silently cut its last hour.
    """
    return any(in_office_window(o, now) for o in enabled())


def in_selling_window(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    win = window_for(now.weekday())
    if not win:
        return False
    (sh, sm), (eh, em) = win
    start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    return start <= now <= end


def slot_label(now: Optional[dt.datetime] = None) -> str:
    """'4:35 PM' — the tick's own clock time, drawn on the card so a reader can
    tell a fresh card from one that scrolled up. No %-I: Windows has no such
    format code and every report here has to import on both."""
    now = now or dt.datetime.now()
    h12 = now.hour % 12 or 12
    ampm = "AM" if now.hour < 12 else "PM"
    return "%d:%02d %s" % (h12, now.minute, ampm)
