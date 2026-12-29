"""Everything about this report a human might want to change.

No row/column indexes: columns are found by header LABEL and the week by the
date in the tab title, per the no-hardcoded-columns rule in CLAUDE.md.

The OwnerVille selections below are CONSTANTS on purpose. Every one of them was
a deliberate choice of Megan's (2026-08-25), several of them choices that mail
someone a legal document if got wrong — so they are named, in one place, rather
than buried in a click-path where nobody would find them the day the answer
changes.
"""
from __future__ import annotations

# The workbook + weekly tab are blueink's: same cohort, same sheet, read the
# same way (every chart on the tab — Monday's has two).
from automations.blueink_docs.config import (      # noqa: F401
    SHEET_ID, DATED_TAB_PREFIX,
)

# --- Columns on the OBCL tabs ----------------------------------------------
# "Digi Doc", not "Digi Docs": the lookup is CONTAINS, and the OBCL header is
# now "Digi Doc / 4 B" (Megan 2026-11-30, merged with Charter's 4B). This one
# fragment finds the old header and the new one.
COL_DIGI_DOCS = "Digi Doc"
# Read to spot a day-1 no-show: blank Location AND blank Final Status,
# once the chart's date has passed, means nobody ever saw them.
COL_LOCATION = "Location"

# --- Which campaign each new start is on: the OBCL decides --------------
# Megan 2026-11-30: "before sending out digi docs, we need to check the OBCL
# to make sure they get added under the correct campaign". Every row on the
# tab carries a Campaign picker (AT&T or Spectrum) since that night. So, per
# person:
#   AT&T      -> added under RES-AT&T and sent the bundle, exactly as before
#   Spectrum  -> added under the Charter campaign and sent the SAME bundle,
#                with the Telecom commission grid instead of the AT&T one
#                (Megan, later that night: "for digi docs on charter (we do
#                send them) it's all the same up to this point but for
#                charter we choose telecom". An earlier "charter doesn't get
#                digi docs" is superseded -- and Charter REJECTED Yashica
#                Brown's owner submit for exactly the missing "Telecom D2D -
#                Commission Grid compliance document".)
#   blank /   -> HELD: not added anywhere, nothing sent, and said out loud.
#   anything     Adding is itself a send (it mails that campaign's onboarding
#   else         email) and a bundle generated on the wrong campaign cannot
#                be regenerated, so a guess is the one thing this must not do.
# A chart with NO Campaign column (an ICD office's board, an old tab) is all
# AT&T, the way every chart was before the column existed.
COL_CAMPAIGN = "Campaign"
SPECTRUM_CAMPAIGN = "Charter Communications D2D - SCI"     # OwnerVille bid 316
# The one Spectrum difference on the Generate Document page: this commission
# box is ticked INSTEAD of "AT&T Door to Door with Drug Free Workplace Policy".
SPECTRUM_COMMISSION = ("Telecom D2D- Commission Grid",)
# Charter's Set Status calls the digital-doc row "4B Compliance" (RES-AT&T:
# "Onboarding Documents"). Same "Access Digital Doc Portal" button inside it.
SPECTRUM_DOCS_ROW = "4B COMPLIANCE"
# ...and the OBCL tracks a Spectrum rep's bundle in its "4B Compliance" column
# (the "Digi Docs" column is greyed out on Spectrum rows), so that is the cell
# a Spectrum send tints and the box that says it is signed.
COL_SPECTRUM_DOCS = "4B Compliance"


def campaign_kind(cell: str, *, has_column: bool = True) -> str:
    """'att', 'spectrum', 'blank' or 'other' for one OBCL Campaign cell."""
    if not has_column:
        return "att"
    v = " ".join((cell or "").split()).lower()
    if not v:
        return "blank"
    if v.startswith(("spectrum", "charter")):
        return "spectrum"
    if v.replace(" ", "").startswith(("at&t", "att", "res-at&t")):
        return "att"
    return "other"

# --- Day-1 no-show: DETECTED, NOT A SEND GATE ----------------------------
# Megan 2026-08-25: "if they haven't been marked as showed up or a location
# entered by the date on the chart that means they no showed to day 1" -- and
# then, decisively: "these will send to everyone on the OBCL that's scheduled to
# start. But they may not show."
#
# Those are not in tension once the SEND TIME is in the picture. We send Monday
# 7:45am. Nobody has shown up at 7:45am on Monday; the location and status cells
# fill in as the week runs. So a showed-up gate at send time sends to almost
# nobody -- it gave 1 of 71 on the 8.24 tab, which I briefly read as a healthy
# steady state rather than as the gate being wrong.
#
# The rule describes how to READ a tab after the fact, not who to send to. We
# send to everyone scheduled to start, knowing some will not turn up. Sending a
# no-show their onboarding documents costs nothing; withholding them from
# somebody who does start costs them their first day.
#
# So the detection stays and is reported -- useful for a mid-week re-run and for
# saying who we sent to that never came -- and it filters nothing.
DETECT_NO_SHOWS = True
COL_QUIZZES = "Onboarding Quizzes"   # reference only -- never written

# --- Start Time: when each person's bundle actually goes (Raf, 2026-08-26) ---
# Not one 7:45am batch any more. Each rep gets their documents SEND_LEAD_MINUTES
# before THEIR start time, read from this column.
COL_START_TIME = "Start Time"
SEND_LEAD_MINUTES = 30

# RAF'S OFFICE SENDS 45 MINUTES AHEAD, not 30 (Megan 2026-12-14: "send 45 min
# before their scheduled start (just for Raf) since it seems to be behind every
# week"). Keyed like OFFICE_TZ_BY_KEY: "" is Alphalete's own office -- Raf's,
# what Lucy 3 runs with no --office -- and "raf" is the same office by its ECO
# key, so the lead follows him when his sends move to his own computer. Every
# other office keeps SEND_LEAD_MINUTES.
SEND_LEAD_MINUTES_BY_KEY = {"": 45, "raf": 45}


def send_lead_minutes(office_key: str = "") -> int:
    """How many minutes before a person's start THIS office sends their bundle."""
    key = str(office_key or "").strip().lower()
    return SEND_LEAD_MINUTES_BY_KEY.get(key, SEND_LEAD_MINUTES)


# WHOSE CLOCK A START TIME IS ON.
#
# All times on Raf's tab are CENTRAL (Megan 2026-08-26) and Lucy 3 is Central
# too, so "now" was read machine-local and the two agreed by luck. For any
# office outside Central that is an hour or three of drift, and it drifts
# EARLY on the west coast -- a contract landing before anybody is in the room
# (Megan, 2026-11-24: "we'll need to make sure that we're reading the calendar
# in the right time zone").
#
# ALPHALETE'S OWN DEFAULT, not a global one. `office_tz` below answers for a
# named office and falls back to this; an office's own answer comes off its
# enrolment, so adding an office never means editing code.
OFFICE_TZ = "America/Chicago"

# The offices whose clock is NOT Central, by LucyEco office key. One line per
# office until the enrolment form asks for it -- and the enrolment answer wins
# the moment it is there, so this list only ever shrinks.
#
# A zone and not an offset, on purpose: an offset is wrong twice a year, and
# the fortnight either side of a clock change is exactly when a 30-minute lead
# becomes a 90-minute one without anybody touching anything.
OFFICE_TZ_BY_KEY = {}

# The column the enrolment form writes it to, on the shared Office Settings
# tab. `eco_onboarding.store` creates a column it does not find, so naming it
# here is all that is needed for the answer to start winning.
TZ_COLUMN = "Time Zone"


def office_tz(office_key: str = "") -> str:
    """The zone a given office's start times are written in.

    IN ORDER: the office's own enrolment answer, then the hand list above, then
    Alphalete's Central. Nothing here guesses from a state or an area code --
    a guessed zone is indistinguishable from a right one until a send lands an
    hour out.
    """
    key = str(office_key or "").strip().lower()
    if key:
        try:
            from automations.eco_onboarding import store as _store
            said = str((_store.read(key) or {}).get(TZ_COLUMN) or "").strip()
            if said:
                # TOLERANT OF EITHER SHAPE. The form stores the zone name
                # (`settings.row_for` converts "Pacific" before writing), but
                # a cell filled in by hand before the question existed may
                # hold the word -- and a reader that only understood one of
                # the two would quietly fall back to Central for the other.
                try:
                    from automations.eco_onboarding.settings import zone_name
                    return zone_name(said) or said
                except Exception:   # noqa: BLE001 -- not reachable here
                    return said
        except Exception:      # noqa: BLE001 -- no sheet reachable here, or no
            # answer yet. An office that has not been asked keeps Central,
            # which is what it has had all along.
            pass
        if key in OFFICE_TZ_BY_KEY:
            return OFFICE_TZ_BY_KEY[key]
    return OFFICE_TZ


def office_now(office_key: str = "", now=None):
    """`now` on that office's clock, whatever clock this machine keeps.

    ON THE OFFICE'S OWN COMPUTER this is a no-op -- machine-local IS the
    office's zone, which is the destination every one of these steps is moving
    to. It matters while a Lucy in Central is deciding when a bundle for an
    office in Phoenix or Los Angeles is due.
    """
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
    except ImportError:        # noqa: BLE001 -- 3.8 and earlier
        return now or _dt.datetime.now()
    want = office_tz(office_key)
    try:
        zone = ZoneInfo(want)
    except Exception:          # noqa: BLE001 -- an unknown zone name
        # A typo in a zone must not move every send by a random amount. Fall
        # back to the machine's own clock, which is at least the behaviour
        # everybody has had since August.
        return now or _dt.datetime.now()
    if now is None:
        return _dt.datetime.now(zone)
    if now.tzinfo is None:
        # A naive `now` is this machine's wall clock; say so before converting.
        now = now.astimezone()
    return now.astimezone(zone)

# THE ONE THING THIS COLUMN DOES NOT SAY: AM or PM.
#
# Checked against the live 8.24 tab (2026-08-26): the cells are PLAIN TEXT, not
# real Sheets time values. The unformatted read comes back as the string
# '1:00', so there is no underlying 13:00 to recover — a 12-hour clock with the
# meridiem left off is genuinely all the sheet contains.
#
# So it is read the way a person reads it. Nobody starts a shift at 1am:
#     12:xx        -> PM   (12:30 is half twelve, not half midnight)
#     1:00 - 6:59  -> PM   (the afternoon starts on this tab: 1:00, 1:30)
#     7:00 - 11:59 -> AM   (a morning start is written 8:00, and means 8am)
# An explicit "1:00 PM" or a 24-hour "13:00" always wins over the rule.
#
# Anything this cannot read is NOT sent on a guess -- it is reported as needing
# a time, because the cost of guessing wrong is a contract landing at the wrong
# hour or, worse, the whole day's sends firing at once first thing.
ASSUME_PM_BEFORE_HOUR = 7

# The add pass has no such timing: it just has to be done before the earliest
# send. Megan 2026-08-26: anywhere in the 8-10am window, whenever Lucy 3 is
# most free. Moved 08:00 -> 11:00 -> 10:30 since; this said "08:00" for months
# because nothing read it. It is READ now (the blank-Campaign heads-up names
# it as the deadline), so test_add_pass_time pins it to the plist that
# actually fires: deploy/com.alphalete.digi-docs-add.plist.
ADD_PASS_TIME = "10:30"


def add_pass_time(office_key: str = "") -> str:
    """'HH:MM' the add pass runs for this office, or '' when it has none of
    its own. Only Raf's office ("" on Lucy 3, "raf" by its ECO key) has one."""
    key = str(office_key or "").strip().lower()
    return ADD_PASS_TIME if key in ("", "raf") else ""

# --- NOT LIVE BEFORE THIS DATE (Megan 2026-08-26) -------------------------
# "we can't take this live until next mon." So: no --live pass of either phase
# does anything before Monday 2026-08-31, whatever is installed and whatever a
# chart is dated for.
#
# A date in code rather than uninstalling the agents, because the two failure
# modes are not symmetric. An uninstalled agent needs somebody to remember to
# put it back on Monday morning, and if they don't, nobody gets their documents
# and there is no signal at all. This guard clears itself, and until it does it
# says so on every run.
#
# It gates the ADD pass too. That pass DOES mail (the onboarding email) —
# but "not live until Monday" is a plain instruction and reading it as "except
# the half I judged safe" is how software surprises people.
#
# TO GO LIVE: delete this line, or set it to a past date.
GO_LIVE_ON = "2026-08-31"

# --- Quiet days: back off instead of asking 168 times ---------------------
# The send tick fires every 5 minutes from 6am to 8pm. On a day no chart is
# dated for, that is 168 firings that each start Python, authenticate and read
# the whole tab to conclude there is nothing to do — about eight minutes of CPU
# and several hundred Sheets calls for no answer that ever changes (Megan
# 2026-08-26: "if no one is scheduled then we don't need to send the tick every
# 5 min that day unless it doesn't cost us anything").
#
# So a tick that finds no chart dated today leaves a marker, and the wrapper
# skips in pure shell until it is this old. 30 minutes takes a quiet day from
# 168 reads to 28, and still notices a chart somebody adds mid-morning well
# before its own send time comes round.
#
# NOT longer than this, and not a whole-day latch: the marker says "there was
# no work half an hour ago", which is a fact that expires. A latch would mean
# a chart added at 10am is never seen, and the first anyone knows is that
# nobody got their documents.
QUIET_RECHECK_MINUTES = 30

# Our own log tab, created on first send. We never write into OBCL columns
# other than the two above.
LEDGER_TAB = "Digi Docs Log"

# --- What we are allowed to write (Megan 2026-08-25) ----------------------
# Tint the Digi Docs CELL light green and nothing else. NOT the name -- Blue
# Ink tints the first name in column D, this report does not -- and NEVER the
# checkbox: a person hand-marks that once the docs are actually done.
#
# The distinction is the point. The tint is this automation saying "I sent it";
# the tick is a human saying "this is complete". Blue Ink can write both because
# it reads a Blue Ink "signed" list to back the second one; we have no such
# source, so a tick from us would assert something nobody verified.
TINT_CELL_ONLY = True
TINT_THE_NAME = False
NEVER_WRITE_CHECKBOX = True

# --- Machine: LUCY 6 -----------------------------------------------------
# MOVED FROM LUCY 3, 2026-12-29 (Megan: "We can't have digital documents be
# waiting"). One OwnerVille session per machine, and on 2026-12-28 the hourly
# ICD Onboarding run on Lucy 3 took it twice while people were due. Lucy 6 is
# also signed in as Raf (resources/lucy-login-standard.md) and nothing else
# there drives OwnerVille during the day. What follows is why it was Lucy 3.
#
# Both phases run on ONE machine, and it has to be one: they share a single
# OwnerVille session. Phase 2 flips the activation-date filter to Show All and
# then works on the reps phase 1 just added -- split across boxes that is two
# sessions and no shared state.
#
# Lucy 3 because that is where OwnerVille already lives: headshots/ov_upload.py
# drives the very same Onboard -> View Progress page for the very same weekly
# cohort from there, so the session plumbing, the login and the Turnstile
# workaround are all in place. It is also the lightest machine (17 scheduler
# handles against Lucy 1's 59 and Lucy 2's 56).
#
# It is ALL Raf's logins (Megan 2026-08-25), and Lucy 3 mirrors Lucy 1's
# accounts -- rcaptain AppStream, ownerville, Tableau (workflows/
# lucy3-provisioning.md). So the usual "wrong box = wrong data" rule does NOT
# bite here: that one is about Raf vs Carlos, and nothing in new-start
# onboarding is Carlos's.
#
# What actually pins each step to a machine is which SESSION is seeded there:
# BG Check on Lucy 1 for the raffi127@ gmail app-password, Blue Ink on Lucy 2
# for its hand-seeded Blue Ink browser session, the OwnerVille steps wherever an
# OV session lives. Those are re-seedable, so consolidating all three onto one
# box is possible -- it just is not free, and nobody has asked for it.
#
# One real risk from sharing an account across boxes, worth knowing before
# anything else moves: two machines holding warm sessions on the SAME ownerville
# account can kick each other's logins, which is itself a wedge cause. The OV
# keep-warm holder deliberately runs on ONE box (Lucy 1); Lucy 3 logs in on
# demand instead. This report follows headshots and does the same.
MACHINE = "Lucy 6"

# --- When it runs ---------------------------------------------------------
# Monday 7:45am, alongside Blue Ink's 7:30 (Megan 2026-08-25). Different
# machines -- Blue Ink is Lucy 2, this is Lucy 3 -- so the two do not contend;
# they just cover the same cohort on the same morning, which is the point.
#
# Runway on this box is wider than it looks. The headshots Monday 8:30 job only
# POSTS THE THREAD -- a Slack message, no OwnerVille -- and no photos arrive to
# process until after noon (Megan 2026-08-25). So the 8:30 clock on the calendar
# is not an OwnerVille collision at all: from 7:45 there is nothing else driving
# OwnerVille on Lucy 3 until the afternoon.
#
# The 5-minute headshots tick DOES drive OwnerVille, but only once there are
# photos in the thread. A batch would have to run past noon to meet it, which
# would itself be the thing worth looking at. Separate browser profiles mean
# they cannot block each other outright either way.
RUN_WEEKDAY = 0          # Monday
RUN_TIME = "07:45"

# OWN browser profile, never the shared one. headshots learned this the hard
# way (profile-lock wedge, 2026-08-19) and keeps its own so it cannot collide
# with the tracker screenshots on this same machine. We need the same: the
# headshots tick runs EVERY 5 MINUTES all week on Lucy 3, and a batched send is
# a long run -- sharing a profile would put the two of them in each other's way
# most of the time. Separate profiles don't block each other.
BROWSER_PROFILE_DIRNAME = ".browser_profile_digi_docs"

# ...and even with separate profiles, don't schedule the send batch on top of
# the Monday 8:30am headshots thread post. Same site, same reps, same morning.
AVOID_OVERLAP_WITH = ("headshots_monday", "headshots_tick")

# --- OwnerVille: the choices, all of them --------------------------------
# Onboard -> View Progress. Same page + session headshots/ov_upload.py drives.
VIEW_PROGRESS_P = 201

# "Filter by Activation Date" — a just-added rep may not be in the default
# "Show Last 3 Weeks" window. Flipped ONCE at the top of the send phase.
FILTER_SHOW_ALL = "Show All"

# Generate Document for Employee. EVERY new start gets this bundle type right
# now (Megan 2026-08-25). A wireless or retail office will want a different
# one — that is the day someone comes looking for this constant.
BUNDLE_TYPE = "Base (Door to Door/Business to Business)"

# Under that bundle type the Select Bundle dropdown holds exactly ONE real
# option. If it ever holds more, the campaign or the plan changed: REFUSE the
# rep rather than take the first row. Picking row one of a list that quietly
# grew is how somebody gets mailed the wrong contract.
BUNDLE = "Door to Door- General 1"
BUNDLE_EXPECT_SINGLE_OPTION = True

# Commission bundles: tick the first, leave the second alone.
COMMISSION_BUNDLES_TICK = ("AT&T Door to Door with Drug Free Workplace Policy",)
COMMISSION_BUNDLES_LEAVE = ("Energy D2D- Commission Grid",)

# Set Status modal, after the bundle is generated.
BG_CHECK_TICK = ("Elite or Elite Extra Background Check Required",)
# Two boxes. The second states that the company HAS REVIEWED the drug screen
# and confirmed it passes — an assertion to AT&T, not a status flag. Raised
# with Megan 2026-08-25; her call was to tick it ("we know how to do it"), so
# the automation does what the hand process does. Matched on a distinctive
# fragment because the full sentences are long and name the company twice.
DRUG_TEST_TICK = (
    "requires a passing 4 panel drug screen",
    "has reviewed the drug screen and confirmed",
)
SERVICE_RADIO = "RES-ATT"          # the other option is RES-ATT-OOF

# THE CAMPAIGN A NEW START IS ADDED UNDER (Megan 2026-08-31, after the fact).
# add_sales_rep used to add on whatever campaign the page happened to be
# showing, and what it was showing was wherever find_rep's search had ENDED —
# the last option in the dropdown, "Water - Primo / RSW B2B". So a whole
# morning of new starts went in under Water/Primo instead of RES-AT&T, which
# is also why their bundles were wrong: the bundle list is per campaign.
# Selected explicitly before every add now, and a name that does not match
# exactly one option is a refusal rather than a guess.
ADD_CAMPAIGN = "RES-AT&T"

# The Set Status row whose state says whether documents are still owed. A rep
# NOT showing this has their bundle already — skip.
#
# OwnerVille itself refuses a second generate for the same rep (Megan
# 2026-08-25), so this is NOT what prevents a double-send — the platform is.
# It is what keeps a re-run QUIET: batching makes re-running the send phase the
# normal path, and without this check every already-done rep would walk the
# whole nine-step click-path just to collect a refusal at the end. It also keeps
# that refusal MEANINGFUL: if we only ever generate for reps we believe still
# need it, a "won't allow" coming back means our picture is wrong and is worth
# saying out loud, instead of being the expected noise of every re-run.
DOCS_ROW = "ONBOARDING DOCUMENTS"
DOCS_NEEDED_STATE = "REQUIRED ACTION"

# States that mean this person is genuinely finished and owes nothing. ONLY
# these are skipped quietly.
#
# Everything else — PENDING above all — is skipped but REPORTED (Megan
# 2026-08-31). The check used to be "REQUIRED ACTION or skip", so any other
# state made a person invisible: no send, no retry, no alert, on every run
# forever. That is how a cohort sat in PENDING all morning while each run
# walked past them in silence. Whether PENDING means "packet out, awaiting
# signature" or "started and never delivered" is not something this code can
# tell, and that is exactly why it must not decide alone.
DOCS_DONE_STATES = ("COMPLETED",)
# PENDING WAS IN HERE AND IS NOT ANY MORE (Megan 2026-09-07). The tell the
# 2026-08-31 note asked for arrived: Ashari Evans, Miguel Rodríguez Tapia,
# Jayla Callier and Lurabeth Cottle all sat in PENDING, all had no documents,
# and Megan sent all four by hand — "All were NOT sent digital docs and should
# have been". So PENDING does not mean "packet out, awaiting signature". It
# means nothing has gone yet, and treating it as finished made those people
# invisible: no send, no alert, every run walking past them in silence.
#
# The old note's fix was to drop it from this tuple, but that alone only moves
# them into the REPORTED-but-still-not-sent branch. To actually send them
# PENDING has to be a state the send ACTS on — see DOCS_SENDABLE_STATES.


# The states the send pass will generate a bundle for. ONLY "REQUIRED ACTION".
#
# PENDING WAS BRIEFLY IN HERE AND IT WAS WRONG (2026-09-07, caught same day).
# The reasoning was that Megan's four — Ashari Evans, Miguel Rodríguez Tapia,
# Jayla Callier, Lurabeth Cottle — sat in PENDING with no documents, so PENDING
# must mean "nothing sent". Then the record settled it the other way:
#
#   Ossaid Abusroor, 12:03 — bundle generated, success banner, 4 boxes ticked
#   Ossaid Abusroor, 12:36 — "skipped — Onboarding Documents is PENDING"
#
# Generating a bundle LEAVES the row in PENDING. So PENDING is ambiguous: it is
# where a person lands whether their packet is out awaiting signature or was
# never sent at all, and the row cannot tell you which. Making it sendable
# would have re-generated for everyone already sent, every five minutes, all
# day — and the wrapper gates on the clock, not the weekday, so every day.
# Generating IS the send. There is no unsend.
#
# So PENDING is not sent, and it is also NOT in DOCS_DONE_STATES: it falls to
# the reported-but-not-sent branch, which names those people in the run summary
# instead of walking past them in silence. That keeps the real harm from
# 2026-08-31 fixed (nobody invisible) without the irreversible one.
#
# To actually send them, the discriminator has to come from the DOCUMENTS, not
# the status: look in the portal for whether a bundle already exists.
DOCS_SENDABLE_STATES = (DOCS_NEEDED_STATE,)

# THAT DISCRIMINATOR (2026-10-05). PENDING itself is still not sendable. A
# PENDING person who is not on today's sent ledger gets their row opened, and
# is sent ONLY when OwnerVille's own text there says nothing was generated
# (ownerville.docs_generated). A row that is open without this line means a
# bundle exists: darker green, no alert. A row that will not open: reported.
DOCS_NOT_GENERATED = "not yet generated"
# And the bundle-exists side needs its own words, not just the absence of the
# line above (seen 2026-10-05 on Kierra Smith: "Digital doc generated but Sales
# Rep have not yet signed."). Neither phrase = reported, never sent or silenced.
DOCS_GENERATED = "generated but"

# --- Onboarding Quizzes: NOT automated (Megan 2026-08-25) -----------------
# No completion sweep, unlike Blue Ink's signed-packet check. The six rows below
# are the REP's own coursework and stay PENDING long after our run finishes, so
# ticking that column would mean polling for work we do not do and cannot make
# happen. Megan's call: leave it to a person.
#
# Kept here as reference only -- nothing reads them today. They are what the
# Set Status modal shows, and the day someone does want that sweep, this is the
# list rather than a fresh screenshot-reading exercise.
QUIZ_ROWS_REFERENCE_ONLY = (
    "FTC DIRECTV COMPLIANCE TRAINING",
    "AT&T PROTECTIVE ADVANTAGE COURSE",
    "AT&T BROADBAND FACTS",
    "AT&T PROTECTING CPNI",
    "AT&T COMPLIANCE - 2023",
    "2024 CONSENT DECREE MANUAL CPNI/SPI",
)
# The "do all six count, or just FTC?" question is retired with the sweep --
# nothing ticks that column, so it never needed answering.

# Where the by-hand leftovers get posted, same room as its two siblings.
SLACK_CHANNEL = "#rafs-office-recruiting-11280"

# Who gets @-tagged when somebody could NOT be sent (Megan 2026-08-26: "so they
# get on it asap"). Onboarding owns the fix, and a name sitting unread in a busy
# channel is the same as no alert -- these people have to actually get pinged.
#
# Tagged ONLY when there is something to act on: a refusal, or a run that
# stopped early. A clean send tags nobody, or the mention stops meaning
# anything by the third week.
#
# IDs, not handles: a display name change silently breaks an @handle, and all
# three of these were confirmed as members of the channel above on 2026-08-26
# rather than matched on a name. Tiff is Tiffani Brown -- the workspace has six
# Tiffanys and she is the only one in this room, display name "tiff".
ESCALATE_ON_FAILURE = (
    ("Alisson", "U0BBG374GE9"),    # Alisson Rodriguez  (@machadopaola2020)
# Tiff and Aimee Garibay dropped 2026-10-20 (Megan): Tiff no longer gets
# onboarding pings, Aimee is terminated.
)


# --- CAMPAIGN MOVES (Megan 2026-12-14) --------------------------------------
# Four people were moved between AT&T and Spectrum on the OBCL AFTER their
# bundle went out (Alisia Caldwell, Ingrid Mills -> AT&T; Claudia Appel, Isabel
# Medina -> Spectrum). Every one was a by-hand fix. "Door to Door- General 1"
# is shared by both campaigns, so a move only needs the OTHER campaign's
# commission grid, that campaign's Set Status boxes, and the old campaign's
# badge taken off (Raf: nobody holds both). See run._move_pass.
ALL_DOCS_P = 752                 # Digital Docs -> All Docs
ACTIVATE_P = 204                 # Onboard -> Activate Sales Rep
CAMPAIGN_BID = {"att": "19", "spectrum": "316"}      # RES-AT&T / Charter
CAMPAIGN_WORD = {"att": "AT&T", "spectrum": "Spectrum"}
COMMISSION_GRID = {"att": COMMISSION_BUNDLES_TICK[0],
                   "spectrum": SPECTRUM_COMMISSION[0]}
# A move never holds up a send: at most this many per tick, and the pass stops
# the moment anybody else's bundle comes due.
MOVE_MAX_PER_TICK = 4
# Take a moved person OFF the campaign they left (Raf: nobody holds both an
# AT&T and a Spectrum badge). That is a removal in OwnerVille, so it stays OFF
# until Megan says yes; until then Lucy's post says "Still on <old>".
MOVE_TAKE_OFF_OLD = False
