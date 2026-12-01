"""What every office is enrolled in, and when each thing runs.

Megan 2026-10-05: a link anyone can open showing "what everyone is enrolled in
and on what schedule". Nobody could answer that without opening five
registries, so it was answered five different ways.

ASSEMBLED, NEVER RE-KEYED. Every column reads the registry that already
decides it, so this page cannot drift from what actually runs:

  Sara+ Alerts        'Office Channels' tab, Alerts Approved
  Text Scoreboard     same tab, Texts Approved
  Knock & Dispo       same tab, Knocks Approved
  Resume Pushing      applicant_push.OFFICES
  Metrics thread      office_metrics.OFFICES + its schedule_config entry
  Trackers            office_metrics (a metrics office gets the tracker set)
  Dispo alerts        gap_alerts.config.OFFICES
  Own board           board_access — WHETHER they have a code, never the code

A CELL IS THE SCHEDULE, NOT A TICK. "Yes" tells an owner nothing they wanted;
"9pm local" answers the actual question. Blank means not enrolled.

NOTHING SENSITIVE. This is built to be served WITHOUT an access code, so it
carries no board codes, no money, no phone numbers, no channel ids — names,
what runs, and when. `SAFE_COLUMNS` is the whole contract and a test pins it.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import time

# The columns this page may ever show. Anything not here is a leak, and the
# test that checks it is the point of the list existing.
# LAST READING SITS NEXT TO THE NAME (Megan 2026-12-01: "so it's seen
# first"). It is the one column that says whether anything else on the row
# is actually working, and it carries the problem in words when it is not.
SAFE_COLUMNS = ["ICD", "Last reading", "Campaigns", "LucyECO",
                "Sara+ Alerts", "Text Scoreboard", "Call-outs",
                "Knock & Dispo Boards", "Gap Alerts", "Weather Report",
                "Ad Photo Threads", "Resume Pushing", "Metrics Thread",
                "Tableau Trackers", "On latest update"]

# Separates the columns inside one cell. The page splits on it to build a
# small aligned table; anything reading these as plain text still gets a
# sensible line.
FIELD = " \u00b7 "

# A feature an office does NOT have says so (Megan 2026-10-05: "not just
# blank - should be light red"). A blank cell is ambiguous between "no" and
# "we did not check".
NOT_ON = "Not Enrolled"

# EVERYTHING THE OFFICE'S OWN MACHINE FEEDS, headed in one colour so the
# block reads as a block (Megan 2026-10-06). These are the columns that go
# Pending together when a machine has not reported, and the ones an owner
# asks about as a set; the rest are things we run for them from our side.
ECO_GROUP = ("LucyECO", "Sara+ Alerts", "Text Scoreboard", "Call-outs",
             "Knock & Dispo Boards", "Gap Alerts")

# HEADER TINTS. The relay-fed block shares one so it reads as a block; the
# two admin columns share green; everything else gets its own, because they
# are unrelated reports that happen to sit side by side and a single grey
# run made them look like one more group (Megan 2026-10-06). These are
# header colours only — the cells keep green/amber/red for status, and these
# are deliberately paler so the two languages do not collide.
# NO HEADER MAY SIT NEAR A STATUS COLOUR, and no two may sit near each
# other. Resume Pushing's rose read as the red the cells use for Not
# Enrolled, and Weather's sky blue was a shade off the group's blue (Megan
# 2026-10-06). So: one blue for the block, green for the admin pair because
# that was asked for, then violet / pink / slate / yellow / orange — all far
# apart in hue, and none of them red.
HEADER_TINT = {
    **{c: "#DBEAFE" for c in ECO_GROUP},          # the office's own machine
    "Last reading": "#BBF7D0", "On latest update": "#BBF7D0",
    "Weather Report": "#E9D5FF",                  # violet
    "Ad Photo Threads": "#FBCFE8",                # pink
    "Resume Pushing": "#E2E8F0",                  # slate — never rose
    "Metrics Thread": "#FEF08A",                  # yellow
    "Tableau Trackers": "#FED7AA",                # orange
}

# Two columns the gated sales board adds and the public page never does.
# They are about chasing an INSTALL, not about what an office receives, and
# 'last reading' on an open page is a liveness probe of someone's laptop.
# ON EVERY SURFACE NOW (Megan 2026-10-06: "we lost the last relay time and
# if it's on the latest update"). They were held back from the ungated page
# when 'Gone quiet' still read as Partial enrolment — the column said the
# machine was down and these would have said it twice. Now that enrolment
# and health are separate, the health has to be SOMEWHERE, and a timestamp
# plus a yes/no about our own agent is not rep data.
ADMIN_EXTRA: list = []

# NOT FEATURES. Every other column answers "is this office enrolled?", so a
# blank there is filled with Not Enrolled. These two answer "is the machine
# reporting?", where a blank means there is no reading to show -- and the
# fill turned 21 offices' Last reading into the words "Not Enrolled", which
# reads as though readings were something you opt into.
STATUS_COLUMNS = ["Last reading", "On latest update"]

# Schedules that are the same wherever the feature is switched on. Each is
# read off the module that enforces it rather than retyped from memory; where
# that module holds the hours as config, the comment says which.
# Sara+ alerts and the text scoreboard run noon to midnight with a 2am
# catch-up, which is near enough round the clock that printing the window was
# noise in a column people scan for "do they have it?" (Megan 2026-10-05: "it
# should just say active since it's pretty much 24/7"). The hours still live
# in icd_alerts.config SALES_* — this is how they READ, not what they are.
ALWAYS_ON = "Active"
# The knocks poster is hour-gated 8–23 in its wrapper; what differs per office
# is the cadence and the rooms, which come off that office's own approved
# destinations (Megan 2026-10-05: "a time start-end and every 15 min or
# whatever they enrolled in and where at - text / slack").
def _ampm(hm) -> str:
    """(20, 30) or '20:30' as '8:30pm'. Built from ints, never %-I — that
    strftime flag is Mac-only and these have to run on Windows too."""
    if isinstance(hm, str):
        try:
            h, m = (int(x) for x in hm.split(":")[:2])
        except ValueError:
            return hm
    else:
        h, m = hm
    ap = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d}{ap}" if m else f"{h12}{ap}"


def _window(office, cut=None, sat_cut=None) -> str:
    """'11:30am-8:30pm M-F' / '11am-5pm Sat', one per line.

    TWO SHORT LINES, NOT ONE LONG ONE (Megan 2026-10-05, with a mock-up). The
    day label goes AFTER the hours so the times line up down the column and
    the eye reads the numbers, not the labels; a column of
    '11:30am–8:30pm · Sat 11am–5pm' was most of the table's width."""
    def end(val, wall):
        hm = tuple(int(x) for x in str(val).split(":")[:2])
        return min(hm, wall) if wall else hm
    try:
        lines = [f"{_ampm(office.day_start)}-"
                 f"{_ampm(end(office.day_end, cut))} M-F"]
        if getattr(office, "saturday", True):
            lines.append(f"{_ampm(office.sat_start)}-"
                         f"{_ampm(end(office.sat_end, sat_cut))} Sat")
        else:
            lines.append("no Sat")
        return "\n".join(lines)
    except Exception:   # noqa: BLE001
        return ""
# Call-outs ride the alert rooms and stop at a wall on the office's own clock:
# 8:30pm Mon–Fri, 5pm Saturday, nothing on Sunday (icd_alerts.gap_callouts).
# Call-outs stop at a wall on the office's own clock — 8:30pm Mon–Fri, 5pm
# Saturday — but they only START when that office's field does, and every
# office carries its own window (Cyrus 11:30–21:15, the default 13:30–20:30).
# So the cell is built per office rather than from one constant.
CALLOUT_CUT = (20, 30)
CALLOUT_SAT_CUT = (17, 0)

# gap_alerts' own wrapper gate. Named Gap Alerts on the page, not 'Dispo
# Alerts': it is the reps-over-a-15-minute-gap card, and sitting next to
# 'Knock & Dispo Boards' the old name read like the same thing twice.
def _gap_tick() -> int:
    try:
        from automations.gap_alerts import config as GCW
        return int(getattr(GCW, "TICK_MINUTES", 15) or 15)
    except Exception:   # noqa: BLE001
        return 15


def _gap_module_window() -> str:
    """'1:30pm-10pm M-F' / '10:45am-8pm Sat', from gap_alerts' own config
    rather than retyped — it has moved twice. The cadence rides each
    DESTINATION line, the way every other column does it, instead of
    floating on a line of its own."""
    try:
        from automations.gap_alerts import config as GCW
        wk, sat = GCW.window_for(0), GCW.window_for(5)
        bits = []
        if wk:
            bits.append(f"{_ampm(wk[0])}-{_ampm(wk[1])} M-F")
        if sat:
            bits.append(f"{_ampm(sat[0])}-{_ampm(sat[1])} Sat")
        return "\n".join(bits)
    except Exception:   # noqa: BLE001
        return "every 15 min, Mon–Sat"


DISPO_WINDOW = "every 15 min, Mon–Sat"
# "daily" told nobody anything — every one of these runs daily, so the column
# was a wall of the same word (Megan 2026-10-05: "instead of daily it should
# say Enrolled and be in green"). The ones with a real time keep it; these
# three just say whether the office has them.
ENROLLED = "Enrolled"

# NOT THE SAME AS "YOU DO NOT HAVE THIS". Resume Pushing is built and live
# for nobody -- applicant_push lists 11 offices and every scheduler entry is
# off -- so a red 'Not Enrolled' told every owner they were missing out on
# something that does not run for anyone yet (Megan 2026-10-06: "we need to
# put a coming soon note on the resume pushing"). Amber, because it is the
# same kind of answer as Pending: real, set up, not running.
COMING_SOON = "Coming Soon"
BOARD_WHEN = ENROLLED

# HOW LucyECO READS ON THIS PAGE (Megan 2026-10-05: "it should be active /
# not on / or partial/pending"). The rollout list keeps its five states
# because chasing an install needs to tell 'on an old agent' from 'laptop has
# been shut for two days'. A page anyone can open needs four words:
#
#   Active   reporting, on the current agent
#   Partial  enrolled and HAS reported, but something is off — an old agent,
#            or nothing heard for two days. On, not working properly.
#   Pending  enrolled and has never reported. Waiting on the install.
#   Not on   no feed at all
ECO_STATE = {
    "Live": "Active",
    "Needs update": "Partial",
    "Gone quiet": "Active",
    "Signed up — not reporting": "Pending",
    "Not on LucyECO": "Not on",
}


# The two words that mean "this office has it". Everything else a feature
# column can hold is also a yes — a window, a cadence — so the colour rule is
# by MEANING, not by matching words: green for anything that says they have
# it, red for the one phrase that says they do not, amber for the two states
# that mean "on, but not working yet".
GOOD_WORDS = (ALWAYS_ON, ENROLLED)
BAD_WORDS = (NOT_ON, "Not on")
WAIT_WORDS = ("Pending", "Partial", "Coming Soon")
# Columns that are a fact about the office rather than a yes/no, so they are
# never coloured: a green name tells you nothing.
UNCOLOURED = ("ICD", "Campaigns")

# Everything downstream of the office's own machine. A channel can be
# approved while nothing is coming through it — Eveliz and Rashad are both
# signed up with rooms set up and have never relayed, and the page called
# their alerts Active (Megan 2026-10-05: "doesn't have an active sara+ yet so
# it should say pending"). Approved is not flowing, so when the office has
# never reported these read Pending rather than Active. The ones WE run off
# our own scrape — metrics, trackers — are unaffected.
RELAY_FED = ("Sara+ Alerts", "Text Scoreboard", "Call-outs",
             "Knock & Dispo Boards",
             # The gap list RIDES THE BOARD POST, so it rides the office's
             # machine too -- Rashad read a live gap schedule having never
             # relayed (2026-10-06). Raf is unaffected: his gaps come from
             # the gap_alerts module, and HOUSE_RUN keeps him Active.
             "Gap Alerts")

# OFFICES WE RUN FROM OUR OWN MACHINES, not from an agent on theirs. The page
# was built out of the ECO registries, so the two biggest offices came back
# nearly empty: Raf has no ECO agent at all (the Alphalete sweep relays for
# him) and Carlos's metrics come from b2b_metrics rather than the generic
# office_metrics runner. Megan 2026-10-05: "carlos has metrics thread and
# tableau", "raf also has nothing filled out and is active for almost all".
#
# Each entry cites the module that actually does it, so this stays checkable
# rather than becoming a list someone keeps by hand.
HOUSE_RUN = {
    "rafaelhidalgo": {
        # alphalete_sales_board's 5-minute SaraPlus sweep, noon-midnight.
        "Sara+ Alerts": ALWAYS_ON,
        # Its half-hour snapshot text to the Partners chat (project
        # times_of_sales).
        "Text Scoreboard": (ALWAYS_ON, ["iMessage Alphalete Partners"]),
        # total_knocks posts the board into the Metrics thread each morning.
        # total_knocks runs inside daily_metrics, the morning batch.
        "Knock & Dispo Boards": ("Daily, morning batch",
                                 ["Slack #alphalete-sales"]),
    },
}


# WHAT EACH COLUMN MEANS, and a picture — or two — where we have them. The screenshots
# are the Hub's own card images, so they are the real thing rather than a
# mock-up. A feature with no shot yet gets the words only — better than a
# broken image, and dropping a PNG in `resources/report-screenshots/` under
# the name below is all it takes to give it one.
EXPLAINS = {
    "Sara+ Alerts": ("Every sale and credit check off the office's own "
                     "SaraPlus, posted as it happens live.",
                     "sara-plus-alerts.png"),
    "Text Scoreboard": ("The running scoreboard texted to the office's "
                        "iMessage group through the day.",
                        "text-scoreboard.png"),
    "Call-outs": ("Lucy calling out a rep who has gone quiet, and praising "
                  "a good pace, in the office's room.",
                  ["sara-plus-callouts.png",
                   "sara-plus-callouts-positive.png"]),
    "Knock & Dispo Boards": ("The knocks and dispositions board, posted on "
                             "the office's own cadence.",
                             "knock-dispo-boards.png"),
    "Weather Report": ("The morning forecast for that office's city.",
                       "weather-report.png"),
    "Ad Photo Threads": ("One Slack thread per Indeed ad, headed with that "
                         "ad's % removed and average star rating. Inside the "
                         "thread: a reply per day with each candidate "
                         "interviewed, their rating, their interviewer and "
                         "the Zoom screenshot cropped to them.",
                         "ad-photo-threads.png"),
    "Resume Pushing": ("Pulling resumes out of ApplicantStream and sending "
                       "them to the AI.", "resume-pushing.png"),
    "Metrics Thread": ("The office's daily metrics thread in Slack.",
                       "office-metrics-thread.png"),
    "Tableau Trackers": ("The tracker boards, drawn from Tableau.",
                         "tableau-trackers.png"),
    "Gap Alerts": ("Reps over a 15 minute gap.",
                     "gap-alerts-card.png"),
}


def cell_tone(column: str, value) -> str:
    """'good' | 'bad' | 'wait' | '' for one cell."""
    v = str(value or "").strip()
    if column in UNCOLOURED or not v:
        return ""
    # A NO IS A NO, WHATEVER COLUMN IT IS IN. These two have their own
    # rules below, and those rules answered "is there a value?" -- so the
    # words "Not Enrolled", left in a Last reading cell by an older
    # snapshot, came out GREEN, and amber in On latest update (Megan
    # 2026-10-06: "these not enrolled are still green"). Checked first so
    # no column-specific rule can ever paint a refusal as a yes.
    if v in BAD_WORDS:
        return "bad"
    if column == "On latest update":
        # Green on the current agent, amber on an older one — an office
        # reporting on a stale build is a thing to chase, not a failure.
        return "good" if v.lower() in ("yes", "y") else "wait"
    if column == "Last reading":
        # A reading at all is the good state; an office with none shows
        # blank, which the caller already reads as nothing to say.
        return "good"
    if v in BAD_WORDS:
        return "bad"
    if v in WAIT_WORDS:
        return "wait"
    return "good"


STALE_AFTER_MIN = 120


def reading_tone(stamp: str, office=None, now=None) -> str:
    """'down' when a relay has gone quiet for over two hours IN SELLING HOURS.

    Megan 2026-10-06: "if the last read time is over 2 hours (if during
    posting times) then it should go bright red so we know it's down".

    BOTH SIDES OF THIS COMPARISON ARE ON THE OFFICE'S OWN CLOCK. The stamp
    the relay records is office-local, checked across three timezones on
    2026-10-06: Aya and Colten read 18:09 while Cyrus, Kash and Maxamad read
    17:0x at the same instant. Judged against one shared clock every Eastern
    office would look an hour fresher than it is and every Central one an
    hour staler -- an hour either side of a two-hour rule decides whether a
    cell is red.

    OUTSIDE SELLING HOURS A QUIET RELAY IS NOT A FAULT. The machine is quiet
    because the office is shut, and a column that goes red every evening and
    all day Sunday is a column nobody reads by Tuesday.

    A blank or unparseable stamp is left to the caller: an office that has
    never relayed is a different thing from one that stopped, and its
    LucyECO cell already says Pending.
    """
    import datetime as _dt
    v = str(stamp or "").strip()
    if not v or v in ("-", "—"):
        return ""                       # nothing to say: no reading column
    if v.lower() == "never":
        # NEVER IS NOT A QUIET EVENING. A machine that has reported before
        # and stopped is judged against selling hours, because the office
        # being shut is a fine reason to be quiet. One that has NEVER
        # reported is a standing fact at any hour, and it sat there in
        # green (Megan 2026-10-06: "rashad's never should be in red").
        return "down"
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            when = _dt.datetime.strptime(v, fmt)
            break
        except ValueError:
            when = None
    if when is None:
        return ""
    if now is None:
        try:
            from automations.icd_alerts import offices as _O
            now = _O.office_now(office) if office is not None \
                else _dt.datetime.now()
        except Exception:   # noqa: BLE001
            now = _dt.datetime.now()

    def _hm(val, default):
        try:
            bits = str(val).split(":")
            return int(bits[0]), int(bits[1])
        except Exception:   # noqa: BLE001
            return default

    start, end = (9, 0), (21, 0)        # a wide default, never a narrow guess
    sat = True
    if office is not None:
        if now.weekday() == 5:          # Saturday keeps its own hours
            start = _hm(getattr(office, "sat_start", ""), start)
            end = _hm(getattr(office, "sat_end", ""), end)
            sat = bool(getattr(office, "saturday", True))
        else:
            start = _hm(getattr(office, "day_start", ""), start)
            end = _hm(getattr(office, "day_end", ""), end)
    if now.weekday() == 6 or (now.weekday() == 5 and not sat):
        return "good"                   # shut today: quiet is expected
    if not (start <= (now.hour, now.minute) <= end):
        return "good"                   # before open or after close
    if (now - when).total_seconds() > STALE_AFTER_MIN * 60:
        return "down"
    return "good"


def _name_groups() -> list:
    """Every spelling of one person, as one set of letter-keys.

    The ICD Aliases sheet holds rows BOTH ways for several people
    ('Maxamad Aden' is an alias of 'Maxamed Aden' AND the reverse), so
    resolving a name through alias_to_canonical gives A->B while B->A and
    neither ever meets the retired list. Grouping sidesteps direction
    entirely: the GROUP is what gets judged and what gets collapsed.
    """
    groups: list = []
    for canon, al in (_aliases() or {}).items():
        g = {_letters(x) for x in ([canon] + list(al)) if x}
        hit = next((e for e in groups if e & g), None)
        if hit is None:
            groups.append(set(g))
        else:
            hit |= g
    return groups


def _collapse(names, groups) -> list:
    """One row per person. The SALES BOARD's spelling wins, because that is
    the name the rest of the Hub prints -- not whichever alias row was
    typed last."""
    from automations.icd_sales_board import profiles as _P
    try:
        board = {_letters(n) for n in _P.load()}
    except Exception:   # noqa: BLE001
        board = set()

    def group_of(k):
        return frozenset(next((g for g in groups if k in g), {k}))

    def canonical(n) -> bool:
        try:
            return _letters(_canon(n)) == _letters(n)
        except Exception:   # noqa: BLE001
            return False

    pick: dict = {}
    for n in names:
        g = group_of(_letters(n))
        cur = pick.get(g)
        on_board, cur_on_board = _letters(n) in board, \
            cur is not None and _letters(cur) in board
        # OFF THE BOARD, THE ALIAS SHEET'S OWN SPELLING WINS, not whichever
        # source was read first: 'Nico Murrugarra' won by arriving first,
        # and the bulletin's campaign -- filed under 'Nicolas' -- fell off
        # the merged row (2026-12-01).
        if (cur is None or (on_board and not cur_on_board)
                or (not on_board and not cur_on_board
                    and canonical(n) and not canonical(cur))):
            pick[g] = n
    return sorted(set(pick.values()))


def _last_reading_of(feeds, st=None) -> str:
    """The freshest reading across this office's machines, as it is shown.

    ASKED OF THE FEED KEYS, like _has_relayed. The status registry is
    joined by NAME and misses offices outright -- Tre Mitchell relayed at
    15:48 and his row showed a blank Last reading while LucyECO said
    Active, because those two were answered from different places. An
    owner can run two machines, so the freshest of them is the answer.
    """
    best, best_raw = None, ""
    try:
        from automations.icd_sales_board import relay_read as _RR
        for f in (feeds or []):
            key = getattr(f, "key", "") or ""
            if not key:
                continue
            got = str((_RR.last_reading(key) or {}).get("local_time") or "")
            when = _parse_stamp(got)
            # COMPARED AS TIMES, not text: '2026-12-01 9:05' sorts after
            # '2026-12-01 10:00' as a string.
            if when and (best is None or when > best):
                best = when
            elif got and best is None and not best_raw:
                best_raw = got
    except Exception:   # noqa: BLE001
        pass
    if best:
        return best.strftime("%Y-%m-%d %H:%M")   # seconds are noise
    if best_raw:
        return best_raw[:16]
    return ((st or {}).get("Last reading") or "").strip()


def _has_relayed(feeds, st=None) -> bool:
    """Has ANY of this office's machines ever checked in?

    An owner can run two feeds (Jamis runs AT&T and Box off one Mac); one
    of them reporting means the machine is alive. Falls back to the status
    row's reading, which is how an office with no feed key of its own
    (Raf, relayed by our sweep) still answers True.
    """
    try:
        from automations.icd_sales_board import relay_read as _RR
        for f in (feeds or []):
            key = getattr(f, "key", "") or ""
            if key and (_RR.last_reading(key) or {}).get("day"):
                return True
    except Exception:   # noqa: BLE001
        pass
    v = ((st or {}).get("Last reading") or "").strip().lower()
    return bool(v) and v not in ("never", "-", "—")


def _aliases() -> dict:
    """The ICD Aliases table, cached: it is a Sheets read like any other."""
    key = "aliases"
    now = time.time()
    if key in _CACHE and now - _CACHE[key][0] < _TTL:
        return _CACHE[key][1]
    try:
        from automations.focus_office_att import aliases as _AL
        raw = _AL.load_aliases()
    except Exception:   # noqa: BLE001 — unreadable: every name stands as-is
        raw = {}
    _CACHE[key] = (now, raw)
    return raw


def _canon(name: str) -> str:
    """One person, one spelling — through the sheet that already decides it.

    The org bulletin calls him 'Salik Waqar' and every other registry calls
    him 'Salik Mallick' (his own address is salikmallick6@), so he arrived
    on the page as two offices (Megan 2026-10-06: "this is the same
    person"). Resolved against 'ICD Aliases', which is where a spelling
    mismatch belongs, so the next variant needs no code change here.
    """
    try:
        from automations.focus_office_att import aliases as _AL
        return _AL.alias_to_canonical(name, _aliases()) or name
    except Exception:   # noqa: BLE001
        return name


def _with_where(schedule: str, names) -> str:
    """'1pm-8:30pm M-F' / '11am-5pm Sat' / '#everforward-sales'."""
    if not schedule:
        return ""
    lines = [schedule] + [n for n in (names or []) if n]
    return "\n".join(lines)


# Rooms no registry names, so the page would otherwise print a bare 'Slack'.
# Each one cited where it is written down, because an id is unreadable and a
# wrong name is worse than none.
KNOWN_ROOMS = {
    # tableau_screenshots/slack_post.py:42, new_start_followup, and the
    # lvl1 mirror — Raf's private level-1 room.
    "C09JG28CD27": "#alphalete-lvl1-chat",
}


def _room_name(channel_id: str) -> str:
    """A Slack room's name from its id, out of the registries that hold both.
    '' when nothing knows it — the caller then says 'Slack' and no more."""
    cid = (channel_id or "").strip()
    if not cid:
        return ""
    key = ("rooms", "byid")
    import time as _t
    now = _t.time()
    if key in _CACHE and now - _CACHE[key][0] < _TTL:
        return _CACHE[key][1].get(cid, "")
    byid = dict(KNOWN_ROOMS)
    try:
        from automations.office_metrics import offices as OM
        for o in OM.OFFICES.values():
            if getattr(o, "channel_id", "") and getattr(o, "channel_name", ""):
                byid[o.channel_id] = o.channel_name
    except Exception:   # noqa: BLE001
        pass
    try:
        from automations.icd_alerts import post as AP3
        for chans in (AP3.approved_channels() or {}).values():
            for c in chans:
                cid2 = (getattr(c, "id", "") or "").strip()
                nm = (getattr(c, "name", "") or "").strip()
                if cid2 and nm:
                    byid[cid2] = nm
    except Exception:   # noqa: BLE001
        pass
    _CACHE[key] = (now, byid)
    return byid.get(cid, "")


def _gap_rooms(me: str, gap_dests: dict) -> list:
    """Where this office's gap card goes, each with the tick it goes on."""
    for key, names in (gap_dests or {}).items():
        if key == me or (len(key) >= 5 and me.startswith(key)):
            return [f"Every {_gap_tick()} Min{FIELD}{n}" for n in names]
    return []


def _first_office(feeds, alert_office):
    """The alert-office record behind this ICD's first live feed, or None."""
    for f in feeds:
        o = alert_office.get(f.key)
        if o is not None:
            return o
    return None


# Not offices. Both are test rows that exist in the ECO registries.
_TEST_OWNERS = {"ztest", "testoffice"}

HIDDEN_FILE = pathlib.Path(__file__).resolve().parent / "lucyeco_hidden.json"


def hidden_names() -> set:
    """Offices Megan asked to keep off this page, as written in the file.

    NOT THE RETIRED LIST. Retiring (icd_profiles.json) takes an office off
    every surface, its own sales board included; these eight still have
    boards, metrics threads and ad photo threads that keep running (Megan
    2026-12-01: "remove these ICDs from the list"). This hides the row and
    touches nothing else."""
    try:
        import json
        raw = json.loads(HIDDEN_FILE.read_text(encoding="utf-8"))
        return {n.strip() for n in (raw.get("hidden") or {}) if n.strip()}
    except Exception:   # noqa: BLE001 — no file, nothing hidden
        return set()


def _feeds_for(icd: str, groups, all_feeds: dict, offices: dict) -> list:
    """Every ECO machine this ICD owns, matched THROUGH THE ALIAS SHEET.

    eco_feeds.for_icd matches letters only, so a machine signed up under
    another spelling never met its row: Milly's is 'Emiliano Villagrana' and
    Zaid's is 'Zaid Arabyat', and both read 'Not on' while relaying every
    few minutes (Megan 2026-12-01: "I'm pretty sure he is"). The ICD Aliases
    sheet already joins those names; this asks it.

    Also takes the hand-entered ECO offices that no sign-up row ever named
    -- Raf's MacBook ('raf') and Aiden's machine ('aiden') relay, and
    neither was on this page at all.

    Relaying machines first, like for_icd, so the first one is the live one.
    """
    from automations.icd_sales_board import eco_feeds as _E
    from automations.icd_sales_board import relay_read as _RR
    me = _letters(icd)
    mine = next((g for g in (groups or []) if me in g), {me})
    out = {k: f for k, f in (all_feeds or {}).items()
           if _letters(f.owner) in mine}
    for k, o in (offices or {}).items():
        if k in out or not getattr(o, "active", False):
            continue
        if _letters(getattr(o, "owner", "")) in mine:
            out[k] = _E.Feed(k, o.owner, getattr(o, "campaign", "") or "att")

    def live(f):
        try:
            return bool((_RR.last_reading(f.key) or {}).get("day"))
        except Exception:   # noqa: BLE001
            return False
    return sorted(out.values(), key=lambda f: (not live(f), f.key))


def _campaigns_of(feeds, bulletin: str) -> str:
    """'Verizon, JE Retail' -- what the office's machines sell, plus the
    org bulletin's campaign when it names a different one.

    Only for offices with no status row (everyone off the ORG board): their
    Campaigns cell came from the bulletin alone, so Nicolas read 'JE
    Retail' while his machine relays Verizon (Megan 2026-12-01: "doing a
    new campaign so it should be on there"). A bulletin entry that is the
    same programme in its own words ('ATT-RES-Fiber' beside 'AT&T Fiber')
    is left out rather than listed twice.
    """
    from automations.icd_sales_board import relay_read as _RR
    labels = []
    for f in feeds or []:
        try:
            if not (_RR.last_reading(f.key) or {}).get("day"):
                continue
        except Exception:   # noqa: BLE001
            continue
        lab = f.label
        if lab == (f.campaign or ""):          # no friendly name on file
            lab = lab.replace("_", " ").title()
        if lab and lab not in labels:
            labels.append(lab)
    b = (bulletin or "").strip()
    if b:
        b_letters = _letters(b)
        same = any(len(w) >= 3 and w in b_letters
                   for lab in labels for w in
                   (_letters(x) for x in lab.split()))
        if not same:
            labels.append(b)
    return ", ".join(labels)


# ---------------------------------------------------------------------------
# WHAT IS WRONG, IN WORDS (Megan 2026-12-01: "I also want it to say the issue
# like 'Sara login needed' or power lost"). A red time says THAT something is
# wrong; nobody can act on it without the why.
#
# Two places know: the office's own machine writes every problem it hits to
# the relay's 'ICD Faults' tab, and its readings stop when it is off. Only the
# problems an OWNER has to fix get named here. OwnerVille and AppStream are
# deliberately absent: those logins never need a person
# (resources/lucy-login-standard.md), so naming one would send somebody to
# fix a thing that fixes itself.
# ---------------------------------------------------------------------------
SARA_LOGIN = "Sara login needed"
SERVICE_CLOUD_LOGIN = "Service Cloud login needed"
OPTIX_LOGIN = "Verizon Optix login needed"
POWERED_OFF = "Computer off, asleep, or lost power"
ON_NO_READINGS = "Computer on, but no sales readings"
NEVER_SET_UP = "Setup not finished"
ISSUES = (SARA_LOGIN, SERVICE_CLOUD_LOGIN, OPTIX_LOGIN, POWERED_OFF,
          ON_NO_READINGS, NEVER_SET_UP)

# The laptop's own wording for a SaraPlus sign-in only the owner can clear.
_SARA_SIGNIN_WORDS = ("did not accept", "no saraplus login",
                      "will not finish signing in", "code it emails",
                      "emailed code", "new password")

# How recent a fault must be to still be the problem, and how recent any row
# from the machine must be to prove it is switched on. Faults repeat every
# tick while they last, so two hours is many repeats.
_CURRENT_MIN = 120


def _parse_stamp(value):
    """'2026-11-01 0:01:23' / '2026-12-01 13:17' -> datetime, else None.

    The relay writes single-digit hours, so cutting the string at 16
    characters left '2026-11-01 0:01:' on the page, and comparing two of
    them as TEXT put 9:05 after 10:00."""
    v = str(value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S"):
        try:
            return dt.datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def _signin_issue(stage: str, summary: str) -> str:
    """The owner-must-sign-in problem this fault row is, or ''."""
    st_ = (stage or "").strip().lower()
    s = (summary or "").lower()
    if st_.startswith("probe-"):
        return ""                      # diagnostics, not problems
    if st_ == "signin-saraplus" or (
            st_ in ("sweep", "login") and any(p in s for p in
                                               _SARA_SIGNIN_WORDS)):
        return SARA_LOGIN
    if st_ == "signin-servicecloud":
        return SERVICE_CLOUD_LOGIN
    if st_ == "signin-optix":
        return OPTIX_LOGIN
    return ""


def _faults_recent() -> dict:
    """{office_key: [(stage, summary, local datetime)]} from 'ICD Faults',
    today and yesterday only. Never raises; cached like the other reads.

    TWO SMALL READS, NOT THE TAB. The tab keeps every fault since September
    (16,000+ rows), so the Day column is read first and only the rows from
    yesterday on are fetched."""
    key = "faults"
    now = time.time()
    if key in _CACHE and now - _CACHE[key][0] < _TTL:
        return _CACHE[key][1]
    out: dict = {}
    try:
        from automations.icd_alerts import post as _PO
        from automations.recruiting_report.fill import open_by_key
        ws = open_by_key(_PO.RELAY_SPREADSHEET_ID).worksheet(_PO.FAULTS_TAB)
        days = ws.col_values(_PO.F_DAY + 1)
        since = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        first = next((i for i, d in enumerate(days)
                      if i and _PO._day_key(d) >= since), None)
        if first is not None:
            got = ws.get(f"A{first + 1}:{chr(ord('A') + _PO.F_LOCAL)}"
                         f"{len(days)}") or []
            for r in got:
                if len(r) <= _PO.F_LOCAL:
                    continue
                office = (r[_PO.F_OFFICE] or "").strip().lower()
                when = _parse_stamp(r[_PO.F_LOCAL])
                if office and when:
                    out.setdefault(office, []).append(
                        ((r[_PO.F_STAGE] or "").strip(),
                         (r[_PO.F_SUMMARY] or "").strip(), when))
    except Exception:   # noqa: BLE001 — no faults read is not an error
        out = {}
    _CACHE[key] = (now, out)
    return out


def _office_clock(office):
    """Now, on the office's own clock; Central when we do not know theirs.

    Never the server's clock: the hosted page runs on UTC, which would make
    every office look five or six hours staler than it is."""
    try:
        from automations.icd_alerts import offices as _O
        if office is not None:
            return _O.office_now(office)
    except Exception:   # noqa: BLE001
        pass
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Chicago")).replace(
            tzinfo=None)
    except Exception:   # noqa: BLE001
        return dt.datetime.now()


def issue_for(stamp: str, feeds, office, faults: dict, now=None) -> str:
    """The problem in words, or '' when nothing is wrong.

    `stamp` is the Last reading as shown ('' / 'never' when none). Order:
      1. a sign-in only the owner can do, still happening after the last
         good reading -> 'Sara login needed' (and Service Cloud, Optix);
      2. no reading for 2+ hours in selling hours, or for 2+ days at any
         hour -> the machine is either off (nothing at all from it) or on
         and not reading (it is still writing other rows);
      3. signed up and never once checked in -> setup not finished.
    """
    if not feeds:
        return ""                      # not on ECO: nothing to be broken
    now = now or _office_clock(office)
    rows_ = [r for f in feeds for r in (faults or {}).get(f.key, [])]
    recent = [r for r in rows_
              if dt.timedelta(0) <= now - r[2]
              <= dt.timedelta(minutes=_CURRENT_MIN)]
    alive = bool(recent)
    v = str(stamp or "").strip()
    if not v or v.lower() == "never":
        return ON_NO_READINGS if alive else NEVER_SET_UP
    last = _parse_stamp(v)
    for stage, summary, when in sorted(recent, key=lambda r: r[2],
                                       reverse=True):
        lab = _signin_issue(stage, summary)
        if lab and (last is None or when >= last):
            return lab
    if last is None:
        return ""
    stale = (now.date() - last.date()).days >= 2 or \
        reading_tone(v, office, now) == "down"
    if not stale:
        return ""
    return ON_NO_READINGS if alive else POWERED_OFF


def _names_of(feeds, chan, field) -> list:
    """Every line across this office's feeds, grouped by where it lands.

    An owner with two campaigns posts into the same rooms on two clocks —
    Carlos's Box feed hourly and his B2B feed every 30 minutes, both into
    #alphalete-gp-sales. Both lines are true and both belong; sorting by the
    ROOM keeps the pair together instead of interleaving four rooms."""
    seen = {}
    order = []
    plain = []
    for f in feeds:
        for ln in (chan.get(f.key, {}).get(field) or []):
            when, sep, where = ln.partition(FIELD)
            if not sep:
                # No cadence on this one — it is a destination on its own
                # (the text scoreboard goes out live). Merging those as if
                # they were cadences for one room ran Carlos's three groups
                # together as 'A & B & C'.
                if ln not in plain:
                    plain.append(ln)
                continue
            if where not in seen:
                seen[where] = []
                order.append(where)
            if when not in seen[where]:
                seen[where].append(when)
    # ONE ROW PER ROOM. An owner running two campaigns into the same room
    # produced that room twice, once per cadence — Carlos had four lines for
    # two rooms. The cadences merge onto the room's own row instead.
    out = list(plain)
    for where in sorted(order):
        whens = seen[where]
        def _n(w):
            digits = "".join(c for c in w if c.isdigit())
            return int(digits) if digits else 999
        merged = " & ".join(w.replace("Every ", "").replace(" Min", "")
                            for w in sorted(whens, key=_n))
        label = (f"Every {merged} Min" if all(w.startswith("Every ")
                                              for w in whens)
                 else " & ".join(whens))
        out.append(f"{label}{FIELD}{where}" if where else label)
    return out


def _rooms_for(feeds, approved_rooms) -> list:
    """The alert rooms, each said to be Slack — same reason as _knock_lines."""
    out = []
    for f in feeds:
        for c in (approved_rooms.get(f.key) or []):
            nm = (getattr(c, "name", "") or "").strip()
            if nm:
                nm = nm if nm.lower().startswith(("slack", "imessage")) \
                    else "Slack " + nm
                if nm not in out:
                    out.append(nm)
    return out


def _rooms(feeds, chan, approved_rooms) -> str:
    """Every room and group this office's feeds post into, by NAME."""
    names = []
    for f in feeds:
        for c in (approved_rooms.get(f.key) or []):
            nm = (getattr(c, "name", "") or "").strip()
            if nm and nm not in names:
                names.append(nm)
        for nm in (chan.get(f.key, {}).get("knock_names") or []):
            if nm not in names:
                names.append(nm)
    return ", ".join(names)


NOT_ON_ECO = "Not on"


def eco_state(status: str) -> str:
    """One of Active / Partial / Pending / Not on."""
    return ECO_STATE.get((status or "").strip(), "Not on")

_CACHE: dict = {}
_TTL = 600


def _letters(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def _label_dest(name: str, cid: str) -> str:
    """'Slack #room' or 'iMessage Group' — never a bare name."""
    from automations.icd_alerts import post as P
    if P.is_text_dest(cid or ""):
        return "iMessage " + (name or P.text_group_of(cid or ""))
    return ("Slack " + name) if name else ""


def _text_lines(raw: str) -> list:
    """'Every 15 Min · iMessage RSW A-players' for each approved text group.

    A TEXT DESTINATION KEYS ITS NAME UNDER `group`, not `channel_name` —
    which is why the Text Scoreboard column said Active and nothing else for
    every office that has one (Megan 2026-10-05: "I still don't see text
    groups").

    ONLY THE GROUP NAME LEAVES THIS FUNCTION. That blob also carries
    `chat_guid` and `require_handles`, which is a list of PHONE NUMBERS, and
    this page is served without an access code."""
    import json
    try:
        dests = json.loads(raw or "[]")
    except ValueError:
        return []
    out = []
    for d in dests:
        if not isinstance(d, dict):
            continue
        name = str(d.get("group") or d.get("channel_name")
                   or d.get("name") or "").strip()
        if not name:
            continue
        try:
            mins = int(d.get("cadence_min") or 0)
        except (TypeError, ValueError):
            mins = 0
        # NO CADENCE HERE. The scoreboard goes out as the sales happen, so a
        # cadence on it was describing the board that shares the same group,
        # not the scoreboard (Megan 2026-10-05: "they happen live - should
        # just say active and where it posts").
        line = "iMessage " + name
        if line not in out:
            out.append(line)
    return out


def _dest_names(raw: str) -> list:
    """The rooms or groups in an approved-destinations blob, by NAME.

    THE NAME GOES IN THE CELL WITH THE SCHEDULE (Megan 2026-10-05, with a
    mock-up: the hours and '#slackchannel' side by side). Knowing an office
    gets call-outs is half an answer; the other half is where they land."""
    import json
    try:
        dests = json.loads(raw or "[]")
    except ValueError:
        return []
    out = []
    for d in dests:
        if not isinstance(d, dict):
            continue
        nm = _label_dest(
            str(d.get("channel_name") or d.get("name") or "").strip(),
            str(d.get("channel_id") or ""))
        if nm and nm not in out:
            out.append(nm)
    return out


def _knock_names(raw: str) -> list:
    """The rooms an office's knock boards land in, by name."""
    import json
    try:
        dests = json.loads(raw or "[]")
    except ValueError:
        return []
    out = []
    for d in dests:
        nm = str((d or {}).get("channel_name") or "").strip()
        if nm and nm not in out:
            out.append(nm)
    return out


def _gap_lines(raw: str, default_on: bool = False) -> list:
    """'Every 60 Min · Slack #palace-sales' for each destination with gaps.

    AN ECO OFFICE TURNS GAPS ON PER DESTINATION, as `gaps_min` beside the
    board's own cadence — not through the gap_alerts module, which only knows
    the four offices hardcoded in it. Reading only that module showed Raf and
    nobody else, when Kash has had gaps hourly in his Slack all along (Megan
    2026-10-05).

    BUT `gaps_min` IS THE SLACK OPT-IN ONLY, and reading it as the whole
    answer was wrong: knocks_post skips text destinations before it ever
    checks the flag (`if P.is_text_dest(cid): continue`), because the typed
    list has ALWAYS gone to iMessage groups — the flag was added so a Slack
    room could have one too (Kash, 2026-09-24). So every approved text group
    gets gaps, with no opt-in, and this column called them Not Enrolled:
    Luke and Jamis were both receiving the list while the page denied it
    (Megan 2026-10-06). `default_on` is how the caller says which side of
    that line a destination list sits on.

    The cadence shown is the one that destination actually gets: the list
    rides the board post, so for a text group that is its own cadence_min,
    and for a Slack room it is the slower `gaps_min` clock it opted into.
    """
    import json
    try:
        dests = json.loads(raw or "[]")
    except ValueError:
        return []
    from automations.icd_alerts import post as P
    out = []
    for d in dests:
        if not isinstance(d, dict):
            continue
        try:
            mins = int(d.get("gaps_min") or 0)
        except (TypeError, ValueError):
            mins = 0
        if not mins and default_on:
            # A text group's list rides its board, so it runs on the board's
            # own clock rather than a separate gaps_min.
            try:
                mins = int(d.get("cadence_min") or 0)
            except (TypeError, ValueError):
                mins = 0
        if not mins:
            continue
        cid = str(d.get("channel_id") or "")
        nm = str(d.get("channel_name") or d.get("group") or "").strip()
        # A TEXT GROUP CARRIES NO CHANNEL ID, so is_text_dest("") is False
        # and every iMessage group was labelled Slack -- 'Slack Indelible
        # Lvl 1🔥', 'Slack A Players B2B'. The `group` key is what marks a
        # text destination in this registry; default_on only ever covers
        # text lists, so it says the same thing.
        is_text = bool(d.get("group")) or default_on or P.is_text_dest(cid)
        where = ("iMessage " + (nm or P.text_group_of(cid))
                 if is_text else ("Slack " + nm) if nm else "")
        line = f"Every {mins} Min{FIELD}{where}" if where \
            else f"Every {mins} Min"
        if line not in out:
            out.append(line)
    return out


def _slot_times() -> str:
    """'2pm, 5:15pm, 9pm' — the fixed slots, from the schedule that runs them.

    'Set times' told nobody anything (Megan 2026-10-05: "nothing should say
    set times - it should say the times"). Read from knocks_intraday rather
    than typed here, so moving a slot moves this."""
    try:
        from automations.knocks_intraday.schedule import SLOTS
        return ", ".join(_ampm((s.hour, s.minute)) for s in SLOTS)
    except Exception:   # noqa: BLE001
        return "set times"


def _knock_lines(raw: str) -> list:
    """One line PER DESTINATION: 'Every 30 Min · #palace-sales'.

    AN OFFICE'S BOARDS GO TO SEVERAL PLACES ON DIFFERENT CLOCKS (Megan
    2026-10-05: "Raf has dispo boards in multiple places", with a mock-up of
    a row per destination). Carlos posts hourly into two rooms; Ryan posts
    every 30 minutes into one and every 60 into another. Collapsing that to
    'every 30-60m' and a separate list of names made you pair them up
    yourself and guess which cadence belonged to which room.

    A destination whose id carries the imessage: prefix is a text group, and
    it is labelled as one — '#room' and a group name look alike otherwise.
    """
    import json
    try:
        dests = json.loads(raw or "[]")
    except ValueError:
        return []
    from automations.icd_alerts import post as P
    out = []
    for d in dests:
        if not isinstance(d, dict):
            continue
        cid = str(d.get("channel_id") or "")
        name = str(d.get("channel_name") or d.get("name") or "").strip()
        # SAY WHICH IT IS. A leading '#' is the only thing that marked a
        # Slack room apart from an iMessage group, and nobody should have to
        # know that convention to read the page (Megan 2026-10-05: "this is
        # confusing - should say slack or iMessage"). The label goes in
        # FRONT, so the column reads Slack/Slack/iMessage down its left edge
        # rather than hiding the kind at the end of a long room name.
        if P.is_text_dest(cid):
            grp = (name or P.text_group_of(cid) or "").strip()
            # '"iMessage " + ""' is truthy and printed a label with no group.
            name = ("iMessage " + grp) if grp else ""
        elif name:
            name = "Slack " + name
        # A CADENCE WITH NOWHERE TO GO IS NOT A DESTINATION. Jamis runs two
        # campaigns off one Mac (Megan 2026-10-06) and the second one has no
        # approved room yet, so his column carried a bare 'Every 30 Min'
        # beside the real 'Every 30 Min · Slack #jamis-sales'. That tells a
        # reader nothing and breaks the rule that every destination says
        # which app it is. Skipped rather than guessed: this column is where
        # boards ACTUALLY post, and an office with nothing approved reads as
        # not enrolled, which is the truth.
        if not name:
            continue
        try:
            mins = int(d.get("cadence_min") or 0)
        except (TypeError, ValueError):
            mins = 0
        when = f"Every {mins} Min" if mins else _slot_times()
        # TWO FIELDS, not one string: the page lays these out as columns so
        # the cadences line up under each other and the room names line up
        # under each other. Run together with a '·' they wrapped mid-name and
        # read as a wall (Megan 2026-10-05: "this looks so sloppy").
        line = f"{when}{FIELD}{name}" if name else when
        if line not in out:
            out.append(line)
    return out


def _channels() -> dict:
    """{office key: {alerts, knocks, texts, knock_detail}} off Office Channels."""
    key = "channels"
    now = time.time()
    if key in _CACHE and now - _CACHE[key][0] < _TTL:
        return _CACHE[key][1]
    out: dict = {}
    try:
        from automations.icd_alerts import post as P
        from automations.recruiting_report.fill import open_by_key, _retry
        grid = _retry(open_by_key(P.RELAY_SPREADSHEET_ID)
                      .worksheet(P.CHANNELS_TAB).get_all_values)

        def yes(row, i):
            return (len(row) > i
                    and str(row[i]).strip().upper() in ("TRUE", "YES", "Y"))

        for r in grid[1:]:
            k = (r[P.CH_OFFICE] or "").strip().lower() if r else ""
            if not k:
                continue
            out[k] = {
                "alerts": yes(r, P.CH_APPROVED),
                "knocks": yes(r, P.CH_KN_APPROVED),
                "texts": yes(r, P.CH_TX_APPROVED),
                "text_names": _text_lines(
                    (r[P.CH_TX_APPROVED_JSON]
                     if len(r) > P.CH_TX_APPROVED_JSON else "")
                    or (r[P.CH_TX_JSON] if len(r) > P.CH_TX_JSON else "")),
                "knock_names": _knock_names(
                    (r[P.CH_KN_APPROVED_JSON]
                     if len(r) > P.CH_KN_APPROVED_JSON else "")
                    or (r[P.CH_KN_JSON] if len(r) > P.CH_KN_JSON else "")),
                "gap_lines": _gap_lines(
                    (r[P.CH_KN_APPROVED_JSON]
                     if len(r) > P.CH_KN_APPROVED_JSON else "")
                    or (r[P.CH_KN_JSON] if len(r) > P.CH_KN_JSON else ""))
                + _gap_lines(
                    (r[P.CH_TX_APPROVED_JSON]
                     if len(r) > P.CH_TX_APPROVED_JSON else ""),
                    default_on=True),
                "knock_lines": _knock_lines(
                    (r[P.CH_KN_APPROVED_JSON]
                     if len(r) > P.CH_KN_APPROVED_JSON else "")
                    or (r[P.CH_KN_JSON] if len(r) > P.CH_KN_JSON else "")),
            }
    except Exception:   # noqa: BLE001 — the page shows what it can read
        out = {}
    _CACHE[key] = (now, out)
    return out


def _metrics_schedule() -> dict:
    """{office key: 'daily 4am on Lucy 4'} from the scheduler's own entries."""
    out: dict = {}
    try:
        import json
        from pathlib import Path
        here = Path(__file__).resolve().parents[1] / "day_orchestrator"
        reps = json.loads((here / "schedule_config.json").read_text())["reports"]
        for rid, v in reps.items():
            if not rid.endswith("_metrics") or not v.get("on_scheduler"):
                continue
            days = (v.get("cadence") or {}).get("weekdays") or []
            when = ("daily" if len(days) == 7 else
                    "weekdays" if days == [0, 1, 2, 3, 4] else
                    f"{len(days)} day(s)" if days else "")
            at = (v.get("cadence") or {}).get("not_before")
            out[rid[: -len("_metrics")]] = " ".join(
                p for p in (when, f"from {at}" if at else "") if p)
    except Exception:   # noqa: BLE001
        pass
    return out


def _by_owner(pairs) -> dict:
    """{letters-only owner: value} — the only join that survives spellings."""
    return {_letters(o): v for o, v in pairs if _letters(o)}


def rows(icds=None, admin: bool = False) -> list:
    """One row per ICD, every cell a schedule or blank. Never raises.

    `admin` adds ADMIN_EXTRA — the sales board shows one table with them, the
    public page one without, rather than two tables saying different halves
    of the same thing (Megan 2026-10-06: "I don't want 2 different
    sections")."""
    out = []
    try:
        from automations.icd_sales_board import eco_feeds as E
        from automations.icd_sales_board import profiles as P
        from automations.icd_sales_board import rollout as RO
        # CANONICALISE THE BASE LIST TOO, not just what gets appended to it.
        # The board calls him 'Ron Dawson' and the retired list says 'Ronald
        # Dawson', so he survived a filter that was working perfectly -- and
        # the test asserting 'ronald dawson' was absent passed while the
        # page showed him (Megan 2026-10-06: "still not updated!!"). Same
        # for 'Cinthya' vs 'Cinthya Reyes', and it is what left 'Hammad
        # Haque' and 'Muhammad Haque' as two rows when the alias sheet has
        # joined them all along.
        names = sorted(icds if icds is not None else P.load())
        bulletin_campaign = {}
        _groups = None
        if icds is None:
            # ANYONE WE RUN SOMETHING FOR BELONGS HERE, not only the offices
            # on the ORG sales board (Megan 2026-10-05: "anyone getting ad
            # photo threads should be on this list"). Three were missing —
            # Salik Hammad, Samuel Acay and Jose Velasquez — because the
            # roster came from the board alone.
            # EVERY ACTIVE ICD ON THE ORG BULLETIN, which is also every ICD
            # in a captainship — the bulletin's ORG column IS the captainship
            # grouping (Raf 9, Carlos 12, Colten 5 …), so one source answers
            # both (Megan 2026-10-06). 42 of them against the board's 30.
            try:
                from automations.icd_sales_board import org_money as _OM2
                from automations.recruiting_report.fill import (open_by_key,
                                                                _retry)
                _g = _retry(open_by_key(_OM2.BOOK)
                            .worksheet(_OM2.DD_TAB).get_all_values)
                have = {_letters(n) for n in names}
                # The bulletin names each ICD's campaign. An office with no
                # ECO feed had a blank Campaigns cell — Abel, Roshan and
                # everyone else we do not relay for (Megan 2026-10-06).
                bulletin_campaign = {}
                for _r in _g[1:]:
                    if len(_r) < 2 or not (_r[0] or "").strip():
                        continue
                    if (_r[1] or "").strip().upper() != "YES":
                        continue
                    nm = " ".join((_r[0] or "").split())
                    # The bulletin suffixes some with a state — 'Rafael
                    # Hidalgo TX' is the same person as 'Rafael Hidalgo'.
                    bare = nm
                    bits = nm.split()
                    if len(bits) > 2 and len(bits[-1]) == 2 and bits[-1].isupper():
                        bare = " ".join(bits[:-1])
                    camp = (_r[2] or "").strip() if len(_r) > 2 else ""
                    # Canonicalised FIRST, so the campaign is filed under the
                    # spelling that survives -- key it under the bulletin's
                    # own and the merged row reads a blank campaign.
                    bare = _canon(bare)
                    if camp:
                        bulletin_campaign.setdefault(_letters(bare), camp)
                    if _letters(bare) in have:
                        continue
                    names.append(bare)
                    have.add(_letters(bare))
            except Exception:   # noqa: BLE001
                bulletin_campaign = {}
            try:
                from automations.ad_photo_threads import config as _APC
                have = {_letters(n) for n in names}
                for o in _APC.OFFICES:
                    own = (o.get("owner") or "").strip()
                    own = _canon(own) if own else own
                    if o.get("live") and own and _letters(own) not in have:
                        names.append(own)
                        have.add(_letters(own))
                names = sorted(names)
            except Exception:   # noqa: BLE001
                pass
            # AN OFFICE THAT SIGNED UP IS AN OFFICE WE RUN SOMETHING FOR,
            # even before it reaches the board or the bulletin. Luke Baldwin
            # and Jennifer Figueroa both enrolled on 2026-10-06, both were
            # installing that afternoon, and neither appeared here at all --
            # the roster only knew the board, the bulletin and the ad-photo
            # config, and a same-day sign-up is on none of them (Megan
            # 2026-10-06: "we need to add luke baldwin"). Reading the
            # sign-ups means the next one needs no code change.
            #
            # DECLINED IS LEFT OUT. A refused sign-up is not an office we
            # run anything for, and this page is public.
            try:
                from automations.icd_signup import store as _SS
                have = {_letters(n) for n in names}
                for _s in _SS.all_signups(strict=True):
                    own = (getattr(_s, "owner", "") or "").strip()
                    if not own or (getattr(_s, "status", "") or "") == "declined":
                        continue
                    own = _canon(own)
                    if _letters(own) in have:
                        continue
                    names.append(own)
                    have.add(_letters(own))
                names = sorted(names)
            except Exception:   # noqa: BLE001
                pass
            # EVERY OFFICE ON LUCYECO IS ON THIS PAGE (Megan 2026-12-01:
            # "make sure all those who are on ECO ARE on this sheet"). The
            # sign-up tab is not the whole of ECO: Aiden and Raf's MacBook
            # were enrolled by hand in icd_alerts.offices and never filled
            # the form, so Aiden relayed daily and had no row here at all.
            # Every switched-on ECO office, plus the owner of every machine
            # that has actually relayed.
            try:
                from automations.icd_alerts import offices as _AO0
                from automations.icd_sales_board import relay_read as _RR0
                have = {_letters(n) for n in names}
                live = set(_RR0.offices())
                owners = [getattr(o, "owner", "") for o in _AO0.active()]
                owners += [f.owner for k, f in E.feeds().items()
                           if k in live]
                for own in owners:
                    own = (own or "").strip()
                    if not own or _letters(own) in _TEST_OWNERS:
                        continue
                    own = _canon(own)
                    if _letters(own) in have:
                        continue
                    names.append(own)
                    have.add(_letters(own))
                names = sorted(names)
            except Exception:   # noqa: BLE001
                pass

            # A RETIRED OFFICE STAYS GONE, whichever source named it.
            # profiles.load() drops them, but the two blocks above append
            # from the org bulletin and the ad-photo config and neither
            # consults that list -- so a terminated owner still reading
            # Active ICD = YES on the bulletin walked straight back onto the
            # public page (Ronald Dawson, Megan 2026-10-06). Filtered LAST,
            # after every source has had its say.
            # COLLAPSE LAST, after the bulletin, the ad-photo config and the
            # sign-ups have each added their own spelling -- collapsing only
            # the base list left 'Abel (Ben)' beside 'Abel Draper' because
            # the bulletin appended its own after the merge had run.
            _groups = _name_groups()
            names = _collapse(names, _groups)
            try:
                _gone = {_letters(n) for n in P.retired_names()}
                if _gone:
                    # EVERY SPELLING OF A RETIRED PERSON IS RETIRED. The
                    # list says 'Ronald Dawson' and the board says 'Ron
                    # Dawson'; matching one string kept him on a public
                    # page after he was asked to be removed, twice.
                    for _g in _groups:
                        if _g & _gone:
                            _gone |= _g
                    names = [n for n in names if _letters(n) not in _gone]
            except Exception:   # noqa: BLE001
                pass
            # ASKED OFF THIS PAGE, every spelling, same as retired -- but
            # page only (see hidden_names).
            try:
                _hide = {_letters(n) for n in hidden_names()}
                if _hide:
                    for _g in _groups:
                        if _g & _hide:
                            _hide |= _g
                    names = [n for n in names if _letters(n) not in _hide]
            except Exception:   # noqa: BLE001
                pass
        if _groups is None:
            _groups = _name_groups()
        try:
            _all_feeds = E.feeds()
        except Exception:   # noqa: BLE001
            _all_feeds = {}
        chan = _channels()
        sched = _metrics_schedule()

        # METRICS BY ALIAS, not raw letters: that registry calls him 'Hammad
        # Haque' and the board calls him 'Muhammad Haque', so a letters-only
        # join said he had no metrics thread when he does (Megan 2026-10-05).
        try:
            from automations.office_metrics import offices as OM
            metrics = _by_owner((o.owner, k) for k, o in OM.OFFICES.items())
            # THREE RUNNERS POST A METRICS THREAD, not one. office_metrics is
            # the generic one; Carlos, Atef, Jamis, Sabrina and Eveliz come
            # from b2b_metrics, and Raf from daily_metrics. Reading only the
            # first called Carlos and Raf un-enrolled.
            try:
                from automations.b2b_metrics import offices as BM
                for k, o in BM.OFFICES.items():
                    own = getattr(o, "owner", None) or (
                        o.get("owner") if isinstance(o, dict) else "")
                    if own:
                        metrics.setdefault(_letters(own), k)
            except Exception:   # noqa: BLE001
                pass
            metrics.setdefault(_letters("Rafael Hidalgo"), "daily_metrics")
            emailed = {k for k, o in OM.OFFICES.items()
                       if getattr(o, "emails_only", False)}
            # WHICH ROOM (Megan 2026-10-05: "metrics and trackers need to say
            # what channel"). Some rows carry the '#', some do not.
            metrics_room = {}
            for k, o in OM.OFFICES.items():
                nm = (getattr(o, "channel_name", "") or "").strip()
                if nm:
                    metrics_room[k] = "Slack " + (nm if nm.startswith("#")
                                                  else "#" + nm)
            # ROSHAN AND ABEL GET THEIRS BY EMAIL, 7-8am, off the per-owner
            # BOX order log — which also fills their metrics sheet. They are
            # in no metrics registry, so the page called them un-enrolled
            # while they have had a mail every morning (Megan 2026-10-05).
            for owner_key in ("roshan", "abel"):
                for icd in names:
                    if _letters(icd).startswith(owner_key):
                        metrics.setdefault(_letters(icd),
                                           "box_order_log_" + owner_key)
                        emailed.add("box_order_log_" + owner_key)
            try:
                from automations.focus_office_att import aliases as _AL
                _raw = _AL.load_aliases()
                for _icd in names:
                    if _letters(_icd) in metrics:
                        continue
                    for _cand in _AL.get_search_candidates(_icd, _raw):
                        if _letters(_cand) in metrics:
                            metrics[_letters(_icd)] = metrics[_letters(_cand)]
                            break
            except Exception:   # noqa: BLE001
                pass
        except Exception:   # noqa: BLE001
            metrics, emailed, metrics_room = {}, set(), {}
        # RESUME PUSHING: CONFIGURED IS NOT RUNNING. applicant_push lists 11
        # offices, and every one of its schedule entries is on_scheduler
        # False — it has only just launched and is live for nobody (Megan
        # 2026-10-05). Reading the config list called all 11 enrolled, which
        # is the page confidently stating something untrue.
        try:
            import json as _json
            from pathlib import Path as _Path
            _sc = _Path(__file__).resolve().parents[1] / "day_orchestrator"
            _reps = _json.loads(
                (_sc / "schedule_config.json").read_text())["reports"]
            _on = any(v.get("on_scheduler")
                      and (v.get("cadence") or {}).get("weekdays")
                      for k, v in _reps.items()
                      if k.startswith(("applicant_push", "resume_pushing"))
                      and not k.startswith(("install_", "disable_")))
            from automations.applicant_push import offices as AP
            resume = (_by_owner((o.get("owner"), o.get("office_id"))
                                for o in AP.OFFICES.values()) if _on else {})
        except Exception:   # noqa: BLE001
            resume = {}
        # GAP ALERTS KEY BY SHORT NAME, not by owner: its offices are 'rafael',
        # 'calvin', 'jay_att'. Several carry no owner at all, so an owner join
        # matched nobody and the column read zero for everyone — including Raf,
        # whose office is the one it was built for.
        try:
            from automations.gap_alerts import config as GC
            dispo = set()
            for o in GC.OFFICES:
                for attr in ("owner", "key"):
                    v = (getattr(o, attr, None)
                         if not isinstance(o, dict) else o.get(attr))
                    if v:
                        dispo.add(_letters(v))
        except Exception:   # noqa: BLE001
            dispo = set()
        try:
            # Where the gap card actually lands, by name — it was the one
            # feature saying only WHEN (Megan 2026-10-05).
            from automations.gap_alerts import config as GC2
            gap_dests = {}
            for o in GC2.OFFICES:
                key = _letters((o.get("key") if isinstance(o, dict)
                                else getattr(o, "key", "")) or "")
                # NOT `names` — that is the list of ICDs this function is
                # looping over, and reusing it here emptied it: the loop ran
                # zero times and the whole page came back blank with no error
                # to show for it.
                dests = []
                for d in ((o.get("destinations") if isinstance(o, dict)
                           else getattr(o, "destinations", None)) or []):
                    nm = _label_dest(str(d.get("name") or "").strip(),
                                     "imessage:" if d.get("kind") == "imessage"
                                     else "")
                    if d.get("kind") == "slack" and not d.get("name"):
                        # NEVER THE RAW ID. gap_alerts stores this room by id
                        # with no name, and printing 'Slack C09JG28CD27' put
                        # exactly the thing this page promises not to carry on
                        # a link anyone can open. Resolved to a name where we
                        # know one, and just 'Slack' where we do not — the
                        # answer people want is which room, and an id is not
                        # that answer anyway.
                        nm = "Slack " + _room_name(
                            str(d.get("channel_id") or "")) \
                            if _room_name(str(d.get("channel_id") or "")) \
                            else "Slack"
                    if nm and nm not in dests:
                        dests.append(nm)
                if key:
                    gap_dests[key] = dests
        except Exception:   # noqa: BLE001
            gap_dests = {}
        try:
            # Eve's ad photo threads — the daily 1st-round screenshots, one
            # Slack thread per Indeed ad. Only the offices switched on.
            # BY OWNER, not by feed key. ad_photo_threads calls Raf's office
            # 'rafael' and the relay calls it 'rafael_hidalgo', so a key join
            # said he was not on his own ad threads when he has three of them.
            from automations.ad_photo_threads import config as APC
            # THROUGH THE ALIAS SHEET, like the roster itself. This registry
            # names Salik's thread 'Salik Hammad' -- the room is shared with
            # Hammad -- so a raw-letters join left the real owner reading
            # Not Enrolled on an ad thread that is live (Megan 2026-10-06).
            ads = {_letters(_canon(o.get("owner"))) for o in APC.OFFICES
                   if o.get("live") and o.get("owner")}
        except Exception:   # noqa: BLE001
            ads = set()
        try:
            # EVERY ECO OFFICE, not only the ones with an Office Channels
            # row: the hours and timezone come from here, and an office
            # missing from it was judged on the server's clock.
            from automations.icd_alerts import offices as AO
            alert_office = dict(AO.all_offices())
            for k in chan:
                if k not in alert_office:
                    o = AO.get(k)
                    if o is not None:
                        alert_office[k] = o
        except Exception:   # noqa: BLE001
            alert_office = {}
        faults = _faults_recent()
        try:
            from automations.icd_alerts import post as AP2
            approved_rooms = AP2.approved_channels()
        except Exception:   # noqa: BLE001
            approved_rooms = {}
        try:
            # POSITIONALLY, not by unpacking a fixed width: office_posts()
            # documents a 3-tuple and its metrics half appends 4-tuples, so
            # `for k, city, chans in ...` raised and the whole column read
            # empty for every office — a silent blank, not an error.
            from automations.weather_alert import run as WX
            weather = {row[0] for row in WX.office_posts()
                       if len(row) > 2 and row[2]}
        except Exception:   # noqa: BLE001
            weather = set()
        try:
            from automations.icd_alerts import gap_callouts as GCO
            opted_out = {str(k).lower() for k in GCO.CALLOUT_OPT_OUT}
        except Exception:   # noqa: BLE001
            opted_out = set()
        try:
            from automations.icd_sales_board import board_access as BA
            boards = {_letters(i) for i in BA.codes().values()}
        except Exception:   # noqa: BLE001
            boards = set()

        status = {r["ICD"]: r for r in RO.status_rows(light=True)}

        for icd in names:
            me = _letters(icd)
            feeds = (_feeds_for(icd, _groups, _all_feeds, alert_office)
                     or E.for_icd(icd))
            _office = _first_office(feeds, alert_office)
            _stamp = _last_reading_of(feeds, st=status.get(icd, {}))
            _issue = issue_for(_stamp, feeds, _office, faults)
            if _stamp.lower() == "never":
                _stamp = "Never"
            # THE PROBLEM GOES IN THE SAME CELL, under the time: the cell
            # is the red one, so the reason is where the eye already is.
            _shown = "\n".join(x for x in (_stamp, _issue) if x)
            _tone = "down" if _issue else (
                reading_tone(_stamp, _office, _office_clock(_office))
                if _stamp else "")
            # An office's ECO switches are per FEED key, and one owner can run
            # two. Enrolled in either is enrolled.
            mine = [chan.get(f.key, {}) for f in feeds]
            on = lambda w: any(m.get(w) for m in mine)   # noqa: E731
            mkey = metrics.get(me, "")
            st = status.get(icd, {})
            out.append({
                "ICD": icd,
                # The relay knows the campaign for an office we relay for;
                # for everyone else the bulletin does.
                "Campaigns": (st.get("Campaign", "")
                              or _campaigns_of(
                                  feeds, bulletin_campaign.get(me, ""))),
                "LucyECO": eco_state(st.get("Status", "")),
                "Sara+ Alerts": _with_where(
                    ALWAYS_ON if on("alerts") else "",
                    _rooms_for(feeds, approved_rooms)),
                "Text Scoreboard": _with_where(
                    ALWAYS_ON if on("texts") else "",
                    _names_of(feeds, chan, "text_names")),
                # Call-outs ride the alert rooms, so an office with alerts
                # has them unless it opted out (Colten did, 2026-09-29). The
                # window is this office's own field hours, stopped at the wall.
                "Call-outs": _with_where(
                    _window(_first_office(feeds, alert_office),
                            CALLOUT_CUT, CALLOUT_SAT_CUT)
                    if on("alerts") and not any(
                        f.key.lower() in opted_out for f in feeds) else "",
                    _rooms_for(feeds, approved_rooms)),
                # Approved with no destinations parsed still means they get
                # it — show the window rather than a blank that reads as 'not
                # enrolled' (Drew and Jairo are approved with none listed).
                # The window once, then a line per place it lands.
                "Knock & Dispo Boards": _with_where(
                    _window(_first_office(feeds, alert_office))
                    if on("knocks") else "",
                    _names_of(feeds, chan, "knock_lines")),
                "Weather Report": ENROLLED if any(
                    f.key in weather for f in feeds) else "",
                "Ad Photo Threads": ENROLLED if me in ads else "",
                # Coming Soon rather than blank: blank becomes 'Not
                # Enrolled' below, and nobody is enrolled BECAUSE it has
                # not launched, not because they were left out.
                "Resume Pushing": ENROLLED if me in resume else COMING_SOON,
                # An office with no Slack gets the same numbers as one
                # email a day (office_metrics emails_only) — 'Enrolled' hid
                # the one thing an owner would ask about it.
                "Metrics Thread": (
                    "Emailed Daily" if mkey in emailed else
                    _with_where(ENROLLED, [metrics_room[mkey]])
                    if mkey in metrics_room else ENROLLED) if mkey else "",
                # The trackers ride the same room as the metrics thread; an
                # email-only office gets them in that same daily mail.
                # NOT A COLUMN. Whether this office's machine has ever
                # checked in -- the evidence the Pending rule below needs,
                # and the public rows have to carry it too.
                # Asked of the FEED KEYS, not the office name. The status
                # row is joined by name and misses Jamis entirely, so a
                # name-based answer called a machine relaying every few
                # minutes "never relayed" -- the same lie as calling a dead
                # one Active, just pointing the other way.
                "_relayed": _has_relayed(feeds, st),
                "Last reading": _shown,
                "On latest update": st.get("On latest update", ""),
                # NOT A COLUMN -- html_table reads it to colour the cell.
                # Judged from the reading SHOWN, not the status row's: that
                # row exists only for offices on the ORG board, so Tre sat
                # a month stale with no colour at all.
                "_reading_tone": _tone,
                "Tableau Trackers": (
                    "Emailed Daily" if mkey in emailed else
                    _with_where(ENROLLED, [metrics_room[mkey]])
                    if mkey in metrics_room else ENROLLED) if mkey else "",
                # A short key is a PREFIX of the full name ('rafael' ->
                # 'rafaelhidalgo'), which is how that registry names an office.
                # Two ways an office gets these: the gap_alerts module (its
                # four hardcoded offices) or `gaps_min` on an ECO
                # destination. Either counts.
                "Gap Alerts": _with_where(
                    _gap_module_window() if any(
                        d == me or (len(d) >= 5 and me.startswith(d))
                        for d in dispo)
                    else (_window(_first_office(feeds, alert_office))
                          if _names_of(feeds, chan, "gap_lines") else ""),
                    _gap_rooms(me, gap_dests)
                    or _names_of(feeds, chan, "gap_lines")),
                # WHERE IT ALL LANDS, by name (Megan 2026-10-05: "the name of
                # the slack and imessage chat names on there so they know
                # where they are"). Names only — never the channel ids, which
                # this page has no business carrying.
            })
        for r in out:
            house = HOUSE_RUN.get(_letters(r["ICD"]))
            if not house:
                continue
            for col, val in house.items():
                if r.get(col):
                    continue          # the registry already answered
                if isinstance(val, tuple):
                    r[col] = _with_where(val[0], val[1])
                else:
                    r[col] = val

        skip = ({"ICD", "Campaigns", "LucyECO", "Posts to"}
                | set(ADMIN_EXTRA) | set(STATUS_COLUMNS))
        for r in out:
            # NOTHING RIDING A MACHINE CAN BE ACTIVE BEFORE THE MACHINE IS
            # (Megan 2026-10-06: "luke can't be active for sara alerts if
            # eco isn't on"). Luke and Jennifer signed up, were approved and
            # had their rooms set up the same afternoon, so every relay-fed
            # column read Active with a full schedule -- while their agents
            # had never once checked in.
            #
            # An office with rooms configured and no status at all is not
            # 'Not on', which reads as nobody ever asked: it is signed up
            # and waiting on its own machine, exactly like Rashad, who did
            # read Pending only because he happens to carry a status row.
            # HOUSE_RUN is exempt -- Raf has no ECO agent and never will,
            # because our own sweep relays for him.
            # A MACHINE THAT IS CHECKING IN IS ON, whatever the status
            # cell says. Jamis and Jennifer both enrolled on 2026-10-06 and
            # were relaying within the hour, while the status registry --
            # joined by name, which misses them -- still read 'Not on'.
            # The reading is first-hand evidence; the cell is a cache of
            # somebody else's write. Partial and Pending are left alone,
            # because those say something this cannot.
            if r.get("_relayed") and r.get("LucyECO") == NOT_ON_ECO:
                r["LucyECO"] = "Active"
            # ONLY WHEN THE MACHINE HAS NEVER CHECKED IN. Jamis enrolled
            # the same day and his status row had not caught up, so a rule
            # keyed on "no status" called a machine that was relaying every
            # few minutes Pending -- which is the same lie in the other
            # direction. The reading is the evidence, not the status cell.
            if (r.get("LucyECO") not in ("Active", "Pending")
                    and not r.get("_relayed")
                    and _letters(r.get("ICD") or "") not in HOUSE_RUN
                    and any(r.get(c) for c in RELAY_FED)):
                r["LucyECO"] = "Pending"
            # Nothing has come through this office's machine yet, so anything
            # that rides it is set up and waiting, not running.
            if r.get("LucyECO") == "Pending":
                for c in RELAY_FED:
                    if r.get(c):
                        r[c] = "Pending"
            # A blank reads as "we did not check"; say no out loud.
            for c in SAFE_COLUMNS:
                if c not in skip and not r.get(c):
                    r[c] = NOT_ON
            # _relayed WAS SCAFFOLDING FOR THE RULES ABOVE and has no
            # business leaving with the row. The public page has no access
            # code, so "a row carries nothing outside the safe list" is a
            # real control and not a tidiness rule -- it caught this.
            # Admin rows keep it: that surface is gated, and the invariant
            # tests read it.
            if not admin:
                r.pop("_relayed", None)
        # ANYONE IN RED GOES TO THE TOP (Megan 2026-12-01), A-Z within each
        # half, so the offices that need something done are never below the
        # fold.
        out.sort(key=lambda r: (r.get("_reading_tone") != "down",
                                str(r.get("ICD") or "").lower()))
    except Exception:   # noqa: BLE001
        return out
    return out


# A COLD READ IS ABOUT SEVENTY SECONDS — eight Sheets reads, serial, each one
# subject to the per-user rate cap. That is fine for a page nobody is waiting
# on and awful for a link people open; and the app restarts on every deploy,
# so somebody always pays it. The last good answer is kept on disk and served
# instantly while it is recent, which turns the usual visit into no wait at
# all. It is a CACHE, not a source: if it is missing or stale the registries
# are read as before.
SNAPSHOT = (pathlib.Path(__file__).resolve().parents[2]
            / "output" / "lucyeco-enrollment.json")
SNAPSHOT_FRESH_MIN = 30

# THE COPY THAT SHIPS WITH THE CODE. output/ is gitignored, so a hosted app
# starts with no snapshot at all and every single visitor pays a cold read —
# about forty Sheets calls, serial, against a quota the whole Hub shares.
# The deployed page sat on "Reading the registries…" for minutes (Megan
# 2026-10-06), which is survivable for one person and hopeless for a link
# sent to every ICD at once.
#
# So a snapshot lives BESIDE THE CODE and is deployed with it: the page
# renders instantly from it and says when it was taken, and the live read
# only happens when it is old. Refresh it with
#   python -m automations.icd_sales_board.publish_snapshot
PUBLISHED = pathlib.Path(__file__).resolve().parent / "lucyeco-published.json"
# How old the shipped copy may be before a visitor waits for a live read.
# Enrollment changes a few times a week, so half a day is generous and
# still means nobody looks at last month.
PUBLISHED_MAX_HOURS = 12


def _code_stamp() -> str:
    """Changes whenever this module does."""
    try:
        return str(int(pathlib.Path(__file__).stat().st_mtime))
    except Exception:   # noqa: BLE001
        return "0"


def _read_snapshot():
    """(rows, taken_at) from disk, or (None, None).

    A SNAPSHOT FROM OLDER CODE IS NOT SERVED. The cache made the page fast
    and also made it show yesterday's WORDING for half an hour after a
    change — Megan was still seeing 'Set times' minutes after it stopped
    saying that. The file carries the module's stamp; a mismatch means the
    snapshot predates the change and is ignored."""
    try:
        import json
        blob = json.loads(SNAPSHOT.read_text())
        if blob.get("code") != _code_stamp():
            return None, None
        taken = dt.datetime.fromisoformat(blob["taken_at"])
        return blob.get("rows") or None, taken
    except Exception:   # noqa: BLE001 — no snapshot is not an error
        return None, None


def _write_snapshot(rows_: list) -> None:
    try:
        import json
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        tmp = SNAPSHOT.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(
            {"taken_at": dt.datetime.now().isoformat(timespec="seconds"),
             "code": _code_stamp(), "rows": rows_}, indent=1))
        tmp.replace(SNAPSHOT)      # atomic: a half-written file reads as none
    except Exception:   # noqa: BLE001 — a cache we cannot write is not fatal
        pass


def admin_columns(rows_: list) -> list:
    """The column order for the gated view: the public set, then the two."""
    return [c for c in SAFE_COLUMNS if any(c in r for r in rows_)] + \
        [c for c in ADMIN_EXTRA if any(c in r for r in rows_)]


def rows_cached(max_age_min: int = SNAPSHOT_FRESH_MIN):
    """(rows, taken_at). The snapshot while it is recent, else a fresh read.

    `taken_at` is handed back so the page can say how old the answer is —
    a cached page that does not admit it is a page people stop trusting."""
    got, taken = _read_snapshot()
    if got and taken and (dt.datetime.now() - taken
                          <= dt.timedelta(minutes=max_age_min)):
        return got, taken
    # THE SHIPPED COPY, BEFORE PAYING FOR A LIVE READ. This is what makes a
    # hosted page open instantly instead of making each visitor wait on
    # forty serial Sheets calls.
    pub, pub_taken = _read_published()
    if pub and pub_taken and (dt.datetime.now() - pub_taken
                              <= dt.timedelta(hours=PUBLISHED_MAX_HOURS)):
        return pub, pub_taken
    fresh = rows()
    if fresh:
        _write_snapshot(fresh)
        return fresh, dt.datetime.now()
    # A failed read must not throw away a good answer — the local snapshot
    # if there is one, otherwise whatever shipped, however old.
    if got:
        return got, taken
    return (pub or []), pub_taken


def _read_published():
    """(rows, taken_at) from the copy that ships with the code."""
    import json
    try:
        blob = json.loads(PUBLISHED.read_text())
        return (blob.get("rows") or [],
                dt.datetime.fromisoformat(blob["taken"]))
    except Exception:   # noqa: BLE001 — absent or unreadable: just read live
        return [], None


def publish_snapshot(path=None) -> int:
    """Write the shipped snapshot. Returns how many offices it holds.

    PUBLIC ROWS ONLY. This file is committed and deployed, so it must carry
    exactly what the ungated page may show and nothing else — the same
    contract SAFE_COLUMNS enforces at render.
    """
    import json
    path = pathlib.Path(path) if path else PUBLISHED
    got = rows()
    if not got:
        raise SystemExit("refusing to publish an empty snapshot")
    safe = [{c: r.get(c, "") for c in SAFE_COLUMNS if c in r} for r in got]
    for r in safe:
        for k in list(r):
            if str(k).startswith("_") or k not in SAFE_COLUMNS:
                r.pop(k, None)
    path.write_text(json.dumps(
        {"taken": dt.datetime.now().isoformat(timespec="seconds"),
         "rows": safe}, indent=1, ensure_ascii=False) + "\n")
    return len(safe)


_CSS = """<style>
.eco{border-collapse:collapse;font-size:12.5px;width:100%}
.eco th,.eco td{border:1px solid #CBD5E1;padding:4px 7px;text-align:center;
  vertical-align:middle;line-height:1.35;white-space:nowrap}
.eco th{background:#F1F5F9;font-weight:700;font-size:11.5px}
/* Header tints are set inline per column (HEADER_TINT) — they group and
   separate the columns; they never grade a value. */
.eco td.name{text-align:left;font-weight:600;white-space:nowrap}
.eco tr:nth-child(even) td{background-image:linear-gradient(rgba(0,0,0,.02),
  rgba(0,0,0,.02))}
/* Each line is already as short as it can be, so nothing wraps mid-word —
   '#a-players-b2b' split across two lines was the last thing making this
   look uncondensed. The table scrolls sideways instead, which keeps a row
   readable. */
/* The two-column layout inside one cell: cadence on the left, where it
   lands on the right, so several destinations read as rows rather than as a
   paragraph. Borderless — the outer cell is already the box. */
.sub{border-collapse:collapse;margin:0 auto}
.sub td{border:0;padding:0 4px;white-space:nowrap}
.sub td.k{text-align:right;opacity:.85}
.sub td.v{text-align:left;font-weight:600}
.sub td.w{text-align:center;padding-bottom:1px}
.eco-wrap{overflow-x:auto}
</style>"""

_TONE_CSS = {
    "good": "background:#DCFCE7;color:#065F46;font-weight:600",
    "wait": "background:#FEF3C7;color:#78350F;font-weight:600",
    # DEEPER, AND BOLD LIKE THE OTHER TWO. good and wait were both
    # font-weight 600 and this was not, so "Not Enrolled" read as a washed
    # out grey-pink beside them and did not look like a no at all (Megan
    # 2026-10-06: "any not enrolled should be red"). Still clearly apart
    # from `down`, which is a solid alarm red on white text and means
    # something is BROKEN rather than simply switched off.
    "bad": "background:#FECACA;color:#7F1D1D;font-weight:600",
    # BRIGHT red, not the pale one 'bad' uses: this is the only cell on the
    # table that means something is broken RIGHT NOW (Megan 2026-10-06:
    # "bright red so we know it's down").
    "down": "background:#DC2626;color:#FFFFFF;font-weight:700",
}


def _cell_html(value) -> str:
    """A cell's lines, with any two-field line laid out as columns.

    enrollment separates a cadence from the room it posts to, so they can sit
    under each other instead of running together and wrapping mid-name. Lines
    with no separator (a window, a bare status) span the whole cell."""
    lines = str(value or "").split("\n")
    if not any(FIELD in ln for ln in lines):
        return _esc(value)
    out = []
    for ln in lines:
        left, sep, right = ln.partition(FIELD)
        if sep:
            out.append(f'<tr><td class="k">{_esc(left)}</td>'
                       f'<td class="v">{_esc(right)}</td></tr>')
        else:
            out.append(f'<tr><td class="w" colspan="2">{_esc(ln)}</td></tr>')
    return '<table class="sub">' + "".join(out) + "</table>"


def _esc(text: str) -> str:
    """Escape, THEN turn newlines into breaks — never the other way round, or
    the breaks get escaped along with the content."""
    import html
    return html.escape(str(text or "")).replace("\n", "<br>")


def render_explainers(st, cols: list, root=None) -> int:
    """'What each column means — click one', as one popover per feature.

    ONE IMPLEMENTATION, TWO SURFACES. This lived only in lucyeco_page, so
    when the board's LucyEco view became the same table it came up without
    them and Megan lost "the previews at the top of what things are"
    (2026-10-06). A table header cannot be clicked, so the answer sits
    directly above the table — same gesture, and it works on a phone.

    Returns how many were drawn, so a caller can tell nothing-to-show from
    a registry that failed.
    """
    import pathlib as _pl
    root = root or _pl.Path(__file__).resolve().parents[2]
    picks = [c for c in cols if c in EXPLAINS]
    if not picks:
        return 0
    st.caption("What each column means — click one:")
    for chunk in range(0, len(picks), 5):
        for col, box in zip(picks[chunk:chunk + 5], st.columns(5)):
            words, shots = EXPLAINS[col]
            # One name or several — call-outs are two different messages,
            # the nudge and the praise, and one of them explains half.
            shots = [shots] if isinstance(shots, str) else list(shots or [])
            with box.popover(col, use_container_width=True):
                st.markdown("**%s**" % col)
                st.write(words)
                shown = 0
                for shot in shots:
                    img = root / "resources" / "report-screenshots" / shot
                    if shot and img.exists():
                        st.image(str(img), use_container_width=True)
                        shown += 1
                if not shown:
                    st.caption("No example image for this one yet.")
    st.write("")
    return len(picks)


def html_table(rows: list, cols: list) -> str:
    """The table as HTML — shared by the public page and the
    sales board's LucyEco view, so the two cannot drift."""
    head = "".join(
        f'<th style="background:{HEADER_TINT[c]}">{_esc(c)}</th>'
        if c in HEADER_TINT else f"<th>{_esc(c)}</th>" for c in cols)
    body = []
    for r in rows:
        cells = []
        for c in cols:
            v = r.get(c, "")
            # A tone the ROW worked out wins: staleness needs the office's
            # clock and selling hours, which cell_tone cannot see from a
            # column name and a string.
            tone = (r.get("_reading_tone") or "") if c == "Last reading" \
                else ""
            # A NAMED PROBLEM IS RED WHEREVER THE ROW CAME FROM. The shipped
            # snapshot drops every underscored key, `_reading_tone` with
            # them, so a row served from it said "Computer off" on white.
            if c == "Last reading" and any(
                    line.strip() in ISSUES for line in str(v).split("\n")):
                tone = "down"
            css = _TONE_CSS.get(tone or cell_tone(c, v), "")
            klass = ' class="name"' if c == "ICD" else ""
            cells.append(f'<td{klass} style="{css}">{_cell_html(v)}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (_CSS + '<div class="eco-wrap"><table class="eco"><thead><tr>'
            + head + "</tr></thead><tbody>" + "".join(body)
            + "</tbody></table></div>")



def rows_cached_admin(max_age_min: int = SNAPSHOT_FRESH_MIN):
    """rows_cached, with the two admin columns. Its own snapshot file, so the
    public one can never pick up a row that carries them."""
    global SNAPSHOT
    pub, SNAPSHOT = SNAPSHOT, SNAPSHOT.with_name("lucyeco-enrollment-admin.json")
    try:
        got, taken = _read_snapshot()
        if got and taken and (dt.datetime.now() - taken
                              <= dt.timedelta(minutes=max_age_min)):
            return got, taken
        fresh = rows(admin=True)
        if fresh:
            _write_snapshot(fresh)
            return fresh, dt.datetime.now()
        return (got or []), taken
    finally:
        SNAPSHOT = pub


def counts(rows_: list) -> dict:
    """{column: how many offices have it} for the columns that are features."""
    feats = [c for c in SAFE_COLUMNS if c not in ("ICD", "Campaigns", "LucyECO")]
    return {c: sum(1 for r in rows_ if r.get(c)) for c in feats}
