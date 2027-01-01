"""Which ICD offices get credit-check alerts, and where each one's go.

ONE ROW PER OFFICE, and `active` is the revoke switch. Turning an office off
here stops the posting even if their laptop keeps relaying happily -- which is
the whole reason the posting lives on our side. Nothing on their machine has to
cooperate with being switched off.

The channel ids are the ones office_metrics already posts each office's metrics
into, so Lucy is a member and `chat_postMessage` is already proven for them.
#palace-sales is PRIVATE: if Lucy is ever removed, Slack answers
`channel_not_found` rather than `not_in_channel` -- it will not admit a private
channel exists to a non-member -- so that error means MEMBERSHIP, not a bad id.

Adding an office is a row here plus a relay key. Nothing else.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, NamedTuple, Optional


# Where alerts go when an office is relaying but nobody has decided its
# channel yet. NOT a team room: a guess that lands in front of 20 people is
# worse than one that lands in front of Megan. New ICDs will not already be
# enrolled in anything (Megan 2026-09-11), so this is the normal state for a
# day or two, not an error -- the alerts are real and they are held, not lost.
HOLDING_DM = "U04G5HJBGFN"

# WHO CAN FINISH AN OFFICE'S SET-UP, and who has to be in the room before one
# is switched on (Megan 2026-09-13: "I want it so Eve or I can complete the
# set up"). Either of them runs the approval; the check reports on ALL of
# them, so it does not matter which.
#
# Eve is Evelyn Sobrino, and the id was RESOLVED rather than guessed: a search
# for "Eve" returned twenty-odd people, while her full name matched exactly
# one. That difference matters -- everything here is used to decide whether a
# room is ready, and a wrong id says a person is missing who is standing right
# there, or present when they are not.
APPROVERS = {
    "U04G5HJBGFN": "Megan",
    "U088E2KJEV8": "Eve",        # Evelyn Sobrino, @Evelyn Sobrino
}          # Megan
HOLDING_LABEL = "Megan (no channel set yet)"

# Where OUR problems go: an office gone quiet, an enrolment waiting on a
# human. #claudecorrections-and-requests, not Megan's DM (Megan 2026-09-12).
#
# A DM is one person's inbox, and these are things anyone on the team may need
# to pick up -- the channel is where every other report already reports its
# failures, so this stops being a separate place to remember to look.
# HELD OFFICE ALERTS still go to the DM: those are an office's real numbers
# waiting on a routing decision, not an operational fault, and a channel of
# failures is the wrong place for somebody's credit checks.
OPS_CHANNEL = "C0BK5PRG259"         # #claudecorrections-and-requests

# The Apps Script web app every laptop hands its totals to. One url for every
# office -- the KEY is what identifies and authorises, not the address, so
# there is nothing per-office to get wrong here. Deployed from
# resources/icd-alerts-relay.gs against the 'Lucy Access App' workbook.
RELAY_URL = ("https://script.google.com/macros/s/"
             "AKfycbwl4YR_SsJyWWRFV3cEQrNGq3vzqFDMUBGm4v692ZBJnfHVFMvnTfFm9vxG_r5cE4Wn"
             "/exec")


class Channel(NamedTuple):
    id: str
    name: str                 # for logs and previews; Slack only needs the id


class AlertOffice(NamedTuple):
    """One office's alerts, and everywhere they go.

    THE CHANNELS LIVE HERE, NOT ON THE LAPTOP, and that is deliberate (Megan
    2026-09-11 asked whether the installer should ask). A laptop that could
    name its own channel could name ANY channel in the AO workspace, and the
    whole reason the posting stays on our side is that it cannot. Changing
    where an office posts is a line in this file, not something 52 people can
    each decide.

    A TUPLE, because an office can have more than one room -- an owner's own
    channel plus a regional one, say. One is the common case and reads the
    same.
    """
    key: str                  # matches office_metrics.offices, and the relay
    owner: str
    label: str
    channels: tuple
    timezone: str
    active: bool = True
    # WHICH LAUNCHER THEIR PACKAGE CARRIES, recorded once so nobody has to
    # remember. It is not cosmetic: GMAIL STRIPS .bat EVEN INSIDE A ZIP, so a
    # "both" package cannot reliably be emailed at all and the bounce does not
    # say why. Knowing the office's platform is what lets the build be right
    # the first time instead of after a rebuild.
    platform: str = "mac"
    # The OWNER's Slack id, for the 11am nudge when their laptop has not
    # checked in. Empty = nudge Megan only, which is the safe default: a DM to
    # the wrong person about a machine they do not own is worse than no DM.
    # Fill it with `python -m automations.icd_alerts.whois "Kash Rai"`, or from
    # Slack: click their name, the three dots, Copy member ID.
    slack_user_id: str = ""
    # WHEN THIS OFFICE'S REPS ARE ACTUALLY OUT, on their own clock. The knocks
    # board only posts inside these hours: a board at 9pm about an office that
    # stopped at 8:30 is a report on a finished day, and a gap alert after the
    # last knock is noise with somebody's name on it.
    #
    # PER OFFICE, not one shared default. Kash finishes at 8:30 and Cyrus at
    # 8:30, but their Saturdays differ by 45 minutes at the start and an hour
    # at the end (Megan 2026-09-12) -- and a single org-wide window would have
    # posted into both of their quiet time.
    day_start: str = "13:30"
    day_end: str = "20:30"
    sat_start: str = "10:45"
    sat_end: str = "17:00"
    saturday: bool = True
    # Which campaign this office's board is. Defaults to AT&T: every office
    # enrolled before campaigns existed was on it.
    campaign: str = "att"

    def display(self) -> str:
        where = ", ".join(c.name for c in self.channels) or "no channel set yet"
        return "%s (%s)" % (self.label, where)


# CARLOS'S TWO CAMPAIGNS SHARE ONE ROOM, ON PURPOSE (Megan, 2026-09-16:
# "keep it shared"). Box and B2B AT&T both post to #alphalete-gp-sales. It
# looks like a routing mistake and is not one -- the board header names the
# campaign, and he wants them together. Do not "fix" it.
#
# Kash is the pilot (Megan 2026-09-10). Everything about him was already wired
# by office_metrics -- office key, owner, channel, timezone -- so the only new
# thing in his rollout is the laptop agent.
OFFICES: Dict[str, AlertOffice] = {
    "kash": AlertOffice(
        key="kash", owner="Kash Rai", label="Kash's Local Office",
        # NO CHANNEL CONFIRMED YET. #palace-sales (C09AVM17PAR) is where
        # office_metrics posts his metrics and where the Tableau trackers go,
        # so Lucy is already a member and it is the obvious candidate -- but
        # Megan has not confirmed Kash wants his credit-check pings there
        # (2026-09-11: "Idk if he wants the palace sales channel"). Until she
        # says so, his alerts go to the holding DM. Putting them in front of
        # his whole team on a guess is not a thing to undo.
        channels=(),
        timezone="America/Chicago", active=True, platform="mac",
        slack_user_id="U046XBPN0G2",     # Kash Rai, @palace.kash
        # WHAT HIS OFFICE ACTUALLY WORKS, read off his own relayed Time
        # Tracker rather than asked for again (Megan 2026-09-17: "fix kash
        # and cyrus's hours to their real ones"). He gave 13:30-20:30 on
        # 2026-09-12 and his reps do not work it: across 09-14, 09-15 and
        # 09-16 the first knock landed 1:14-1:24pm and the LAST landed
        # 9:02-9:09pm, better than half an hour past the recorded close.
        #
        # That half hour was not cosmetic. in_field_hours gates the knocks
        # board, so his last board of the day went out at 20:09 while 14 of
        # his 18 reps were still knocking -- and the close-out gate judges a
        # day finished against day_end, so a too-early one calls a short day
        # complete. Ends 21:15, which covers the observed 9:09pm and still
        # sits inside the agent's own 21:30 window.
        #
        # 13:00, not 13:15: his earliest observed first knock is 1:14pm and
        # a window that opens a minute before it is a window that will be
        # wrong the first time somebody starts early. Opening too early costs
        # nothing -- there is simply no data to draw yet.
        #
        # SATURDAY IS LEFT ALONE: 10:40am-4:57pm observed on 09-12 fits the
        # 10:30-17:00 already recorded. One Saturday of data, so it is not
        # worth moving on.
        day_start="13:00", day_end="21:15",
        sat_start="10:30", sat_end="17:00",
    ),
    "cyrus": AlertOffice(
        key="cyrus", owner="Cyrus Wade", label="Cyrus's Local Office",
        # UNROUTED until he asks and Megan approves, same as Kash.
        # #ambient-sales-1 (C0B1DHEFVLH, private, 53 people) is where
        # office_metrics already posts his daily metrics, so Lucy is a member
        # and it is the obvious candidate -- but "obvious to us" is not the
        # same as "what he wants his credit-check pings in", and the installer
        # asks him.
        channels=(),
        timezone="America/Chicago", active=True,     # Tyler, TX
        platform="mac",                              # confirmed 2026-09-12
        # HE IS "Cy Wade" IN SLACK, not Cyrus Wade -- which is why a search on
        # his canonical name found nobody in his own channel. Found by
        # searching #ambient-sales-1 for 'wade'; @wadebusiness7 is the only
        # Wade in the room. Worth a glance from Megan before the first nudge:
        # this id is a DM recipient, and the cost of the wrong one is a
        # message to a stranger about a machine they do not own.
        slack_user_id="U06A1QA642X",     # Cy Wade, @wadebusiness7
        # HIS REAL HOURS, from his own relayed Time Tracker (Megan
        # 2026-09-17). What he gave on 2026-09-12 was wrong at both ends of
        # both windows:
        #   weekday  13:30-20:30 recorded; observed first knock 12:47pm
        #            (09-14) and 1:10pm (09-16), last knock 9:11pm and
        #            9:09pm. 09-15 is excluded -- his agent died at 14:52,
        #            so that day's end time is an artefact, not an early
        #            finish.
        #   Saturday 11:15-16:00 recorded; observed 11:11am to 5:00pm on
        #            09-12. A FULL HOUR past the recorded close, so his
        #            Saturday board stopped while the office was still out.
        #
        # One Saturday of data, so 17:15 is a margin on a single reading
        # rather than a settled fact; worth re-checking once a few more
        # Saturdays have relayed.
        # 11:30, not 12:45: his 09-15 first knock was 11:47am, a full hour
        # before the other days. Opening early costs nothing; opening after
        # the office has started means no board while they work.
        day_start="11:30", day_end="21:15",
        sat_start="11:00", sat_end="17:15",
    ),
    # A STRAY FROM A FIRST SIGN-UP ATTEMPT, switched off (Megan, 2026-09-16).
    # Khalil enrolled twice and installed as "khalil-nds", which is the live
    # office; this key has never relayed and never will. Left active it would
    # have reported itself as a quiet office every morning forever, and a
    # standing false alarm is how the real ones stop being read.
    #
    # `active` is the revoke switch and the code table wins over the sign-up
    # tab, so this needs no edit to anybody's sheet. The row is otherwise a
    # copy of what he filled in, so nothing here contradicts the form.
    "khalil": AlertOffice(
        key="khalil", owner="Khalil Mansour", label="Khalil's Local Office",
        channels=(),
        timezone="America/Chicago", active=False, platform="mac",
        slack_user_id="U045F9JCPJT",     # Khalil Mansour
        day_start="13:30", day_end="21:00",
        sat_start="10:45", sat_end="20:00", saturday=True,
        campaign="nds",
    ),
    # THE SAME STRAY, ONE WEEK LATER (2026-09-28). Maxamad Aden submitted the
    # form twice a minute apart, as "maxamad" and "maxamad-nds", and his iMac
    # installed as "maxamad" (first relay 19:44). Both had been approved so
    # whichever key he used would be live; this is the one he did not use,
    # switched off the same way Khalil's was so it never reports itself as a
    # quiet office. Everything he actually gets rides the "maxamad" row from
    # the sign-up tab.
    "maxamad-nds": AlertOffice(
        key="maxamad-nds", owner="Maxamad Aden", label="Maxamad's Local Office",
        channels=(),
        timezone="America/Chicago", active=False, platform="mac",
        slack_user_id="U09SDDHGWQH",     # Maxamad
        day_start="13:30", day_end="20:30",
        sat_start="10:45", sat_end="18:00", saturday=True,
        campaign="nds",
    ),
    # NEVER RELAYED, NOT ONCE, and switched off for it (Megan 2026-09-16).
    # A test enrolment that stayed on the books: left active it reported
    # itself as a quiet office every morning, which is a standing false alarm
    # of exactly the kind that teaches people to skim the real ones.
    "ztest": AlertOffice(
        key="ztest", owner="Test Office", label="Test Office",
        channels=(), timezone="America/Chicago", active=False,
        platform="mac", campaign="b2b_box",
    ),
    # Her sign-up came through as "Roshan Amin  ahmad" -- a double space and a
    # lowercase surname, which is what a form field gives you. It shows in the
    # quiet-machine nudge and on her Hub card, so it is spelled properly here.
    # OwnerVille already has it right ("Roshan Amin Ahmad").
    #
    # Everything else is HER form answer, copied rather than defaulted: the
    # 10:30-18:30 day is a B2B office's, not a typo for a D2D one.
    "roshan": AlertOffice(
        key="roshan", owner="Roshan Amin Ahmad",
        label="Roshan's Local Office",
        channels=(),
        timezone="America/Chicago", active=True, platform="mac",
        # Looked up 2026-09-18. Without it the quiet nudge said "No Slack id
        # on file -- nudge them yourself", so every alert about her machine
        # reached Megan and Eve and never the one person who could walk to it.
        # Slack spells her "Amin Ahmad Roshan"; we spell her the other way
        # round, which is why a name match alone was not enough to trust.
        slack_user_id="U066B1ZUT4J",
        day_start="10:30", day_end="18:30",
        sat_start="10:30", sat_end="17:00", saturday=True,
        campaign="b2b_box",
    ),

    "aya": AlertOffice(
        key="aya", owner="Aya Al-Khafaji", label="Aya's Local Office",
        # UNROUTED on purpose: the installer asks them where they want
        # their alerts, and a human approves it. Nothing posts until then.
        channels=(),
        timezone="America/New_York", active=True, platform="mac",
        slack_user_id="U07QGLA10EN",
        # HER OWN ANSWERS, off the sign-up form (2026-09-17) -- not the org
        # default. They have to be copied here because all_offices() merges
        # the sign-up tab and then the code table, CODE WINNING, so a row
        # here silently overrides whatever the owner typed into the form.
        # Left at the default it cost her the last hour of Saturday (she
        # sells to 18:00, the default stops at 17:00) and the first half hour
        # of every weekday.
        day_start="13:00", day_end="20:30",
        sat_start="11:00", sat_end="18:00", saturday=True,
        # AT&T fiber, which is also the default -- said plainly so the
        # next person does not have to know what the default is.
        campaign="att",
    ),

    "raf": AlertOffice(
        key="raf", owner="Rafael Hidalgo", label="Rafael's Local Office",
        # UNROUTED on purpose: the installer asks them where they want
        # their alerts, and a human approves it. Nothing posts until then.
        channels=(Channel("C068PH3RFSM", "#alphalete-sales"),),   # #alphalete-sales -- where his sales board sweep posts today (Megan 2026-11-03: "exactly as it is now")
        timezone="America/Chicago", active=True, platform="mac",
        slack_user_id="U045Z8N0ZQC",
        # Hours are the ORG DEFAULT, not this owner's own -- nobody
        # has told us theirs yet. Correct them here when they do.
        day_start="13:30", day_end="22:00",
        sat_start="10:45", sat_end="20:00", saturday=True,
        # AT&T fiber, which is also the default -- said plainly so the
        # next person does not have to know what the default is.
        campaign="att",
    ),
    "aiden": AlertOffice(
        key="aiden", owner="Aiden Atoori", label="Aiden's Local Office",
        # #odysseyy, his own private room (Megan 2026-11-03). Enrolled by
        # command, so no installer request ever named it: until this line
        # his credit checks fell through to Megan's DM.
        channels=(Channel("C0CES186PGC", "#odysseyy"),),   # the second #odysseyy -- Megan 2026-11-03: "This should be his slack channel"
        timezone="America/Los_Angeles", active=True, platform="mac",
        slack_user_id="U07Q243HP7Z",
        # His own hours, from his installer's knocks note (2026-11-03):
        # "Mon-Fri 1PM to 9PM, Saturdays 10am to 6pm" (Pacific).
        day_start="13:00", day_end="21:00",
        sat_start="10:00", sat_end="18:00", saturday=True,
        campaign="nds",
    ),
    "nicolas": AlertOffice(
        key="nicolas", owner="Nicolas Murrugarra", label="Nicolas's Local Office",
        # His sales cheers go where his reps post the 🩸 tally (Megan
        # 2026-11-07: they were landing in her DM as "no Slack channel set").
        channels=(Channel("C07J46MQNUX", "#alphalete-gp-sales"),),   # #alphalete-gp-sales (shared with Carlos)
        timezone="America/Chicago", active=True, platform="mac",
        slack_user_id="U047D64M0RW",
        # Hours are the ORG DEFAULT, not this owner's own -- nobody
        # has told us theirs yet. Correct them here when they do.
        day_start="13:30", day_end="20:30",
        sat_start="10:45", sat_end="17:00", saturday=True,
        campaign="verizon",
    ),
}


# ONE-OFF FIELD DAYS, per office key -> ISO date -> (start, end) on the
# office's own clock. That date the office's boards post inside that window
# even though the weekday says no (a Sunday), and the day's last board goes at
# the end time. Only the office that asked moves. Safe to leave old dates here.
#   raf -- Raf 2026-12-20 (a Sunday, via Megan): "his lucy turned on today for
#          knock boards / sales until 7:30" Central. His own computer's half
#          (reading and announcing sales) is config.EXTRA_SELLING_DATES.
#   nicolas -- New Year's Eve 2026 (a Thursday): his reps were on the doors
#          from 10:21 AM and Nico wrote "Nothing has been sent" at 11:51 --
#          his weekday window opens at 1:30 PM (the org default; nobody has
#          told us his own hours), so every board was held as "outside field
#          hours". Megan, same day: "he wants 12 CST today" -- opened from
#          noon that one day, his usual 8:30 PM end.
EXTRA_FIELD_DAYS = {"raf": {"2026-12-20": ("12:00", "19:30")},
                    "nicolas": {"2026-12-31": ("12:00", "20:30")}}


# ONE-OFF HOURS AN OWNER GAVE LUCY (Megan 2026-12-31: "will lucy check the
# responses and adjust accordingly?" -- "build it"). The Holiday Hours Check
# (automations/holiday_hours_ask) asks each owner three days before a holiday,
# reads the answer in their group DM and appends it to this tab of the relay
# workbook: Office | Day | Start | End | Set At | From. The LAST row for an
# office + day wins; Start "off" = closed that day; a blank Start = back to the
# usual hours.
#
# Every machine keeps its own copy (ONE_OFF_CACHE), rewritten each time it
# re-reads the signup tab, so judging an office's hours never waits on Google
# and never depends on another machine. No file = everyone's usual hours.
ONE_OFF_TAB = "Holiday Hours"
ONE_OFF_CACHE = Path.home() / ".config" / "recruiting-report" / "one_off_hours.json"
_ONE_OFF_MEMO: tuple = (None, {})


def one_off_rows_to_map(rows: List[List[str]]) -> Dict[str, Dict[str, list]]:
    """Tab rows (no header) -> {office key: {YYYY-MM-DD: [start, end] or ["off"]}}."""
    out: Dict[str, Dict[str, list]] = {}
    for r in rows:
        r = [str(c).strip() for c in list(r) + ["", "", "", ""]][:4]
        key, day, start, end = r[0].lower(), r[1], r[2].lower(), r[3]
        if not key or len(day) != 10:
            continue
        if not start:                       # "back to usual": forget the day
            out.get(key, {}).pop(day, None)
        elif start == "off":
            out.setdefault(key, {})[day] = ["off"]
        else:
            try:
                _hm(start), _hm(end)
            except Exception:  # noqa: BLE001 -- a typo in the tab is no hours, not a crash
                continue
            out.setdefault(key, {})[day] = [start, end]
    return out


def _save_one_off(book) -> None:
    """Refresh this machine's copy from the tab. Never raises: a missing tab or
    a slow Google leaves the last copy in place."""
    import json
    try:
        rows = book.worksheet(ONE_OFF_TAB).get_all_values()[1:]
        ONE_OFF_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = ONE_OFF_CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(one_off_rows_to_map(rows), sort_keys=True))
        tmp.replace(ONE_OFF_CACHE)
    except Exception:  # noqa: BLE001
        pass


def one_off_hours(office: "AlertOffice", day) -> Optional[list]:
    """[start, end], ["off"], or None -- what the owner told Lucy for that day."""
    import json
    global _ONE_OFF_MEMO
    try:
        stamp = ONE_OFF_CACHE.stat().st_mtime
        if _ONE_OFF_MEMO[0] != stamp:
            _ONE_OFF_MEMO = (stamp, json.loads(ONE_OFF_CACHE.read_text()))
        return (_ONE_OFF_MEMO[1].get(str(getattr(office, "key", "") or "").lower())
                or {}).get(day.isoformat())
    except Exception:  # noqa: BLE001 -- no file, or half-written: usual hours
        return None


def closed_day(office: "AlertOffice", now) -> bool:
    """The owner told Lucy the office is off that day."""
    return one_off_hours(office, now.date()) == ["off"]


def extra_field_day(office: "AlertOffice", now):
    """(start, end) if `now`'s date is a one-off field day for this office.
    What is written here in EXTRA_FIELD_DAYS wins over what an owner told Lucy."""
    fixed = (EXTRA_FIELD_DAYS.get(str(getattr(office, "key", "") or "").lower())
             or {}).get(now.date().isoformat())
    if fixed:
        return fixed
    told = one_off_hours(office, now.date())
    return tuple(told) if told and len(told) == 2 else None


def field_end(office: "AlertOffice", now) -> Optional[str]:
    """When this office's field day ends on `now`'s date, "HH:MM" -- a one-off
    day's own end included. None = no field day (Sunday, a Saturday they don't
    work, or a day the owner told Lucy they are off). Everything that asks
    "is their day over?" asks here, so a holiday's hours move the recap and
    the day's last line too, not only the boards."""
    once = extra_field_day(office, now)
    if once:
        return once[1]
    if closed_day(office, now) or now.weekday() == 6:
        return None
    if now.weekday() == 5:
        return office.sat_end if getattr(office, "saturday", True) else None
    return office.day_end


def in_field_hours(office: "AlertOffice", now=None) -> bool:
    """Is this office's field actually out right now, on their own clock?

    Sunday is off for everyone. Each office carries its own window, because
    they genuinely differ -- and posting a board into a room whose day ended
    an hour ago is how a useful feed becomes one people mute.
    """
    now = now or office_now(office)
    once = extra_field_day(office, now)
    if once:
        return _hm(once[0]) <= (now.hour, now.minute) <= _hm(once[1])
    if closed_day(office, now):
        return False
    if now.weekday() == 6:
        return False
    if now.weekday() == 5:
        if not office.saturday:
            return False
        start, end = office.sat_start, office.sat_end
    else:
        start, end = office.day_start, office.day_end
    return _hm(start) <= (now.hour, now.minute) <= _hm(end)


def _hm(text: str):
    h, m = str(text).split(":")
    return int(h), int(m)


def office_now(office: "AlertOffice", fallback=None):
    """Now, on THIS office's clock.

    Everything that judges an office judges it here: a board saying a rep has
    been quiet 48 minutes is a claim about their evening, and 11am means 11am
    where they are. An Eastern office is an hour further into its morning than
    a Central one, and a single shared cutoff would nag one early and let the
    other slide.
    """
    import datetime as _dt
    if fallback is not None:
        return fallback
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo(office.timezone)).replace(tzinfo=None)
    except Exception:  # noqa: BLE001 — a missing tzdata must not stop a report
        return _dt.datetime.now()



# ---------------------------------------------------------------------------
# OFFICES THAT SIGNED THEMSELVES UP.
#
# The table above is hand-written and needs a commit and a push. That was the
# whole four-step enrolment Megan cut down on 2026-09-13 -- and it cannot work
# at all for the flow she asked for next: the sign-up form runs on Streamlit's
# servers, not on a machine with this repo, so it can mint a key and write a
# row but can never write Python. An office that signs up has to become real
# without anybody pushing anything.
#
# So the roster is the code table PLUS the sign-up tab. The CODE ALWAYS WINS
# on a key that appears in both: kash and cyrus carry hand-checked Slack ids
# and hours that a form answer must never quietly overwrite.
#
# READ THROUGH A FILE CACHE. The poster runs as a fresh process every two
# minutes, and a Sheets read per tick would spend the quota that the office
# writes actually need [[reference_sheets_write_quota_429]]. Ten minutes is
# far quicker than anybody can install.
# ---------------------------------------------------------------------------
SHEET_CACHE = (Path.home() / ".config" / "recruiting-report"
               / "icd_sheet_offices.json")
SHEET_CACHE_TTL_S = 600


def typed_name(raw) -> str:
    """A person's name as they typed it on the form, cased for display.

    The form is free text and people fill it in a hurry. Carlos typed his name
    all lowercase, and "carlos hidalgo" then rendered verbatim on his Hub card,
    in the invite listing, and in every Slack line that names his office. House
    style is title-cased names [[feedback_report_formatting_standard]].

    ONLY WHEN THE TYPING CARRIES NO CASE INFORMATION -- all lower, or all upper.
    A value somebody cased deliberately is returned untouched, because .title()
    is actively WRONG for a fair share of real surnames: it turns this roster's
    own "Ryan McSpadden" into "Ryan Mcspadden" and "Aya Al-Khafaji" survives
    only by luck. There is no rule that recovers those, so the split is between
    typing that tells us something and typing that does not.

    The honest limit: a surname typed all lowercase cannot be fully recovered
    either -- "mcspadden" can only become "Mcspadden" here. That is still
    closer than leaving it lowercase, and the owner can override it by typing
    their name with capitals, which this function then preserves exactly.
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    if s == s.lower() or s == s.upper():
        return s.title()
    return s


_SLACK_IDS_MD = (Path(__file__).resolve().parents[2] / "resources"
                 / "owner-slack-ids.md")


def _plain(text: str) -> List[str]:
    import re
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()


def slack_id_on_file(owner: str, path: Optional[Path] = None) -> str:
    """The owner's Slack id from resources/owner-slack-ids.md, or ''.

    WHY (Megan 2026-11-10: "this alert should have went into a dm with sam").
    The form does not ask for a Slack id, so a sign-up row starts with the
    column blank and stays blank until somebody remembers to fill it. Samuel's
    never was: his "computer has gone quiet" notice reached Megan and Eve and
    not him. The owners file is where every confirmed id already lives (it is
    written at the dry run, before the sign-up exists), so a blank cell falls
    back to it.

    FIRST AND LAST NAME, EXACTLY, and only the id in the id column -- the
    notes column is where the look-alike accounts are written down, and a
    DM to a look-alike is worse than no DM. Never raises.
    """
    import re
    want = _plain(owner)
    if len(want) < 2:
        return ""
    try:
        lines = (path or _SLACK_IDS_MD).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.fullmatch(r"U[A-Z0-9]{8,12}", cells[2]):
            continue
        name = _plain(re.sub(r"\(.*?\)", "", cells[0]))
        if name and name[0] == want[0] and name[-1] == want[-1]:
            return cells[2]
    return ""


def _office_from_signup(row: Dict) -> Optional[AlertOffice]:
    key = str(row.get("office_key") or "").strip().lower()
    if not key:
        return None
    status = str(row.get("status") or "").strip().lower()
    def _b(v):
        return str(v).strip().upper() in ("TRUE", "YES", "Y", "1")
    saturday = _b(row.get("saturday"))
    owner = typed_name(row.get("owner"))
    return AlertOffice(
        key=key,
        owner=owner,
        # DERIVED FROM THE CASED OWNER, so the fallback label inherits the fix
        # rather than carrying "carlos's Local Office" alongside a corrected
        # "Carlos Hidalgo". An office_label somebody typed for themselves is
        # left exactly as typed -- it is their own wording, and it is not a
        # person's name, so title-casing it would mangle things like AT&T.
        label=(str(row.get("office_label") or "").strip()
               or "%s's Local Office" % ((owner or "there").split()
                                         or ["there"])[0]),
        # NEVER ROUTED FROM THE FORM. What they typed is a request on the
        # 'Office Channels' tab; a human approves it. A sign-up that could
        # name its own channel would be an office enrolling itself into
        # somebody else's room.
        channels=(),
        timezone=str(row.get("timezone") or "America/Chicago").strip(),
        # A DECLINED office is switched off; everything else stays on. An
        # office that has installed but is not approved yet must still be
        # ACCEPTED by the relay -- its numbers are real and are simply held
        # until somebody says where they go [[destinations]].
        active=status != "declined",
        platform=str(row.get("platform") or "mac").strip().lower(),
        # The sheet's cell wins; a blank one falls back to the owners file,
        # so an office is never without its owner in the DM just because
        # nobody filled the column after the form was submitted.
        slack_user_id=(str(row.get("slack_user_id") or "").strip()
                       or slack_id_on_file(owner)),
        day_start=str(row.get("day_start") or "13:30").strip(),
        day_end=str(row.get("day_end") or "20:30").strip(),
        sat_start=str(row.get("sat_start") or "10:45").strip(),
        sat_end=str(row.get("sat_end") or "17:00").strip(),
        saturday=saturday,
        campaign=str(row.get("campaign") or "att").strip().lower(),
    )


def _read_signup_tab() -> List[Dict]:
    from automations.icd_alerts import post as P
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(P.RELAY_SPREADSHEET_ID)
    rows = book.worksheet("ICD Signup").get_all_records()
    _save_one_off(book)      # same workbook, already open: the hours owners gave Lucy
    return rows


def sheet_offices(force: bool = False) -> Dict[str, AlertOffice]:
    """Signed-up offices, from the cache unless it is stale.

    NEVER RAISES. This sits under get() and active(), which every posting path
    calls; an exception here would take out the offices that ARE working in
    order to report a problem with one that is not.
    """
    import json
    import time

    if not force:
        try:
            age = time.time() - SHEET_CACHE.stat().st_mtime
            if age < SHEET_CACHE_TTL_S:
                return _one_per_key(json.loads(SHEET_CACHE.read_text()))
        except Exception:  # noqa: BLE001
            pass
    try:
        rows = _read_signup_tab()
    except Exception:  # noqa: BLE001 — fall back to whatever the cache holds
        try:
            rows = json.loads(SHEET_CACHE.read_text())
        except Exception:  # noqa: BLE001
            return {}
    else:
        try:
            SHEET_CACHE.parent.mkdir(parents=True, exist_ok=True)
            SHEET_CACHE.write_text(json.dumps(rows, indent=2, default=str))
        except Exception:  # noqa: BLE001
            pass
    return _one_per_key(rows)


def _one_per_key(rows: List[Dict]) -> Dict[str, AlertOffice]:
    """{key: office}, the row with the strongest status speaking for a key.

    BOTH RETURNS GO THROUGH HERE. It used to be `out[o.key] = o` on the fresh
    read and a dict comprehension on the cached one -- the LAST row won either
    way, so a pending duplicate under a declined row switched a refused key
    back on, and its alerts went to Megan's DM (Jairo's strays, 2026-10-05).
    Same rule as icd_signup.store.one_per_key, ranked off the same table.
    """
    from automations.icd_signup.schema import status_rank
    out: Dict[str, AlertOffice] = {}
    rank: Dict[str, int] = {}
    for r in rows:
        o = _office_from_signup(r)
        if not o:
            continue
        n = status_rank(r.get("status"))
        if o.key not in out or n > rank[o.key]:
            out[o.key] = o
            rank[o.key] = n
    return out


# WHO ELSE ACTUALLY DOES AN OFFICE'S MACHINE WORK.
#
# Khalil's computer is looked after by Francia, not by Khalil (Megan,
# 2026-09-18: "For khalil's alerts it should include Francia in the DM"). She
# ran every sign-in step on it for two days while the alerts went to him and
# to us -- so the one person walking to that machine was the only one not
# being told when it needed her.
#
# KEYED HERE, not a field on AlertOffice, because an office can come from the
# SIGN-UP TAB rather than the code table -- khalil-nds does -- and a code row
# added just to carry this would silently override whatever the owner typed
# into the form. That cost Aya an hour of her Saturday on 2026-09-17.
#
# ADDED TO the owner, never instead.
HELPERS = {
    # Khalil's sign-in / Indeed DMs go to his "Everforward Automations" group:
    # Francia + the Everforward office account + Khalil + Megan + Eve
    # (Megan 2026-10-29). Lucy opens that same set of people (plus herself).
    "khalil": ("U0543NQEWMD", "U0ASETVB6BS"),        # Francia Olivares, Everforward
    "khalil-nds": ("U0543NQEWMD", "U0ASETVB6BS"),    # same machine, the live enrolment
    # Atef's alert DMs = his group "Atef Choudhury, Atef's Office Slack, 3
    # others" (Megan 2026-12-11, with a screenshot of the members): Atef, the
    # office's own Slack account, Cesar Castillo, Megan, Eve. Cesar since
    # 2026-10-29; the office account was the one left out.
    "atef": ("U07GR1FUHKL", "U0CCYL2JZ7G"),   # Cesar Castillo, Atef's Office Slack
    # Trang's sign-in DMs (Megan 2026-11-02): Megan, Eve, Trang, Michael Canavan,
    # Amber. These three are AO-workspace users, so the DM goes on Lucy's AO
    # token like every other office's; only her boards live in Fresh Success.
    "trang": ("U0C3J8MN99S", "U09S2LTUZ55"),   # Michael Canavan, Amber (Hester)
    # George Delgado, Skyline Elite (Megan 2026-11-12, with a screenshot of
    # the group: "this will be who needs included in the message. for all
    # alerts for George") -- Colten Wright, Nickolas Oramas, George, Megan,
    # Eve. Under both keys: `george` is what his sign-up will be given,
    # `george-delgado` is the key his metrics were wired under that morning.
    "george": ("U047M3AAN0G", "U07M9JHP9V2"),          # Colten Wright, Nickolas Oramas
    "george-delgado": ("U047M3AAN0G", "U07M9JHP9V2"),
}


# THE OWNERVILLE CLOCK IS THE LOGIN'S, NOT THE OFFICE'S. OwnerVille renders
# every knock time in the logged-in user's profile timezone. Colten's profile
# is Eastern and his board reads right; Omar's profile is Central, so on
# 2026-10-30 his 3:25 PM Eastern board showed every last knock an hour ago
# (2:22 PM) and the gap list judged his reps 60 minutes idle (Megan: "Omar's
# knock boards need to be posting in eastern"). The permanent fix is the
# profile; until then, name the clock here and the board shifts the times
# into the office's own timezone. Remove the entry once the profile is fixed.
OV_CLOCK = {
    "omar": "America/Chicago",
}


def ov_clock_shift_minutes(office, when=None) -> int:
    """Minutes to ADD to an OwnerVille time to read it on this office's clock.
    0 when the login's clock is the office's (the default)."""
    import datetime as _dt
    key = (getattr(office, "key", "") or "").strip().lower()
    clock = OV_CLOCK.get(key)
    if not clock:
        return 0
    try:
        from zoneinfo import ZoneInfo
        when = when or _dt.datetime.now()
        naive = when.replace(tzinfo=None)
        off_office = ZoneInfo(office.timezone).utcoffset(naive) or _dt.timedelta(0)
        off_clock = ZoneInfo(clock).utcoffset(naive) or _dt.timedelta(0)
        return int((off_office - off_clock).total_seconds() // 60)
    except Exception:  # noqa: BLE001 -- a bad zone name must not cost a board
        return 0


def helpers_for(key: str) -> tuple:
    """Extra Slack ids to tell alongside the owner. Never raises."""
    return tuple(HELPERS.get((key or "").strip().lower()) or ())


def _campaign_tag(campaign: str) -> str:
    """'B2B — AT&T' for a campaign key, or the key itself if it is unknown.

    Borrowed from the sign-up form rather than spelled again here: the two
    intake forms are deliberately kept agreeing about what this company sells,
    and a third spelling of "Box Energy" is how that stops being true.
    """
    key = str(campaign or "").strip().lower()
    try:
        from automations.icd_signup.schema import campaign_label
        return campaign_label(key) or key
    except Exception:  # noqa: BLE001 — a label must never break the roster
        return key


def _paused_keys() -> frozenset:
    """config.PAUSED_KEYS, or nothing if config will not import. A label must
    never break the roster, so a failed import just means no key is skipped."""
    try:
        from automations.icd_alerts.config import PAUSED_KEYS
        return frozenset(k.strip().lower() for k in PAUSED_KEYS)
    except Exception:  # noqa: BLE001
        return frozenset()


def _disambiguate(merged: Dict[str, AlertOffice]) -> Dict[str, AlertOffice]:
    """Name the campaign on any label two offices would otherwise share.

    ONE OWNER CAN HAVE TWO OFFICES. Carlos runs B2B AT&T and B2B Box as
    separate keys (`carlos`, `carlos-b2batt`) that deliberately post to ONE
    room -- see the note above OFFICES -- and the label is derived from his
    first name, so both read "Carlos's Local Office". The Hub roster printed
    that twice with nothing to tell them apart, and so did every other line
    built from `label`: a withheld-board notice, a held-alert header, the
    invite listing. Two identical entries where one is stalled and one is fine
    is worse than no entry, because the reader cannot tell which they are
    looking at.

    THE CAMPAIGN IS ALREADY THE DISCRIMINATOR everywhere else -- the knocks
    board header names it for exactly this reason -- so this says out loud on
    the label what the board has always said in its heading.

    ONLY the labels that actually collide are touched. An owner with one office
    keeps the plain "Kash's Local Office"; tagging every office with its
    campaign would be noise on nine rows to fix two.

    AMONG THE ACTIVE ONES ONLY. `khalil` sits in the code table switched OFF
    while `khalil-nds` runs from the form, both labelled "Khalil's Local
    Office" -- counting the dead row would tag the live one for a twin nobody
    can see. Switch khalil back on and they both get tagged, which is then
    right.

    AND THE TAG HAS TO ACTUALLY SEPARATE THEM. Those two Khalil rows are BOTH
    `nds`, so the campaign alone would hand back two identical labels again --
    noise, and still ambiguous. When that happens the key goes on instead; it
    is unique by construction, which is the one thing that cannot collide.

    A PAUSED KEY IS NOT A LIVE TWIN EITHER (2026-11-27). `carlos` (his Box
    key) has sat in PAUSED_KEYS since 10/22 -- he stopped selling Box, then
    moved to NDS altogether -- and it still tagged his one working office
    "Carlos's Local Office (B2B — Box Energy)" on the 11/27 Indeed billing
    alert. Megan: "Carlos is now NDS -- nothing of his should say B2B
    anymore." So the live offices are settled first, among themselves, and a
    paused twin that still collides is the one that takes the tag. It can
    still raise an alert (that billing alert came through `carlos`), so it
    keeps a label of its own -- it just no longer renames the working office.
    """
    paused = _paused_keys()
    live = [o for o in merged.values() if o.active and o.key not in paused]
    out = _tag_collisions(merged, live)

    # Paused twins: tagged only where they still collide with a settled label.
    taken = {(o.label or "").strip().lower()
             for k, o in out.items() if o.active and k not in paused}
    for key, o in merged.items():
        if not o.active or key not in paused:
            continue
        lbl = (o.label or "").strip()
        if lbl.lower() not in taken:
            taken.add(lbl.lower())
            continue
        tag = _campaign_tag(o.campaign)
        cand = "%s (%s)" % (lbl, tag) if tag else ""
        if not cand or cand.lower() in taken:
            cand = "%s (%s)" % (lbl, o.key)
        out[key] = o._replace(label=cand)
        taken.add(cand.lower())
    return out


def _tag_collisions(merged: Dict[str, AlertOffice],
                    live: List[AlertOffice]) -> Dict[str, AlertOffice]:
    """Campaign-tag (or key-tag) every label two `live` offices share."""
    seen: Dict[str, int] = {}
    for o in live:
        lbl = (o.label or "").strip().lower()
        seen[lbl] = seen.get(lbl, 0) + 1
    dupes = {lbl for lbl, n in seen.items() if n > 1 and lbl}
    if not dupes:
        return dict(merged)

    # Would the campaign tag be enough, for each colliding label?
    tagged: Dict[str, int] = {}
    for o in live:
        if (o.label or "").strip().lower() not in dupes:
            continue
        cand = "%s (%s)" % (o.label, _campaign_tag(o.campaign))
        tagged[cand.lower()] = tagged.get(cand.lower(), 0) + 1

    live_keys = {o.key for o in live}
    out = dict(merged)
    for key, o in merged.items():
        if (o.key not in live_keys
                or (o.label or "").strip().lower() not in dupes):
            continue
        tag = _campaign_tag(o.campaign)
        cand = "%s (%s)" % (o.label, tag) if tag else ""
        if cand and tagged.get(cand.lower(), 0) == 1:
            out[key] = o._replace(label=cand)
        else:
            out[key] = o._replace(label="%s (%s)" % (o.label, o.key))
    return out


def all_offices() -> Dict[str, AlertOffice]:
    """The code table plus the sign-up tab, code winning on a shared key."""
    merged = dict(sheet_offices())
    merged.update(OFFICES)
    return _disambiguate(merged)


# The fields an OWNER chooses for themselves on the sign-up form. A code row
# that disagrees with one of these is overriding a person's own answer.
OWNER_CHOSEN = ("campaign", "timezone", "day_start", "day_end",
                "sat_start", "sat_end", "saturday")


def shadowed(sheet=None) -> Dict[str, Dict]:
    """Offices whose code row contradicts what they typed into the form.

    all_offices() merges the sign-up tab and then the code table, CODE
    WINNING -- which is right for an office that predates the form, and wrong
    the moment the owner answers for themselves. The override is SILENT: the
    form accepts their hours, shows them as saved, and something else is
    served.

    It cost Aya the last hour of her Saturday on 2026-09-17 (she sells to
    18:00; the org default in her code row stopped at 17:00) and nobody would
    have found it from either side alone -- the form says 18:00 and the code
    says 17:00 and neither is aware of the other.

    Returns {office_key: {field: (form_value, code_value)}}. Empty is good.
    """
    rows = sheet if sheet is not None else sheet_offices()
    out: Dict[str, Dict] = {}
    for key, signed in rows.items():
        coded = OFFICES.get(key)
        if not coded:
            continue
        diff = {f: (getattr(signed, f, None), getattr(coded, f, None))
                for f in OWNER_CHOSEN
                if getattr(signed, f, None) != getattr(coded, f, None)}
        if diff:
            out[key] = diff
    return out


def get(key: str) -> Optional[AlertOffice]:
    return all_offices().get((key or "").strip().lower())


def active() -> List[AlertOffice]:
    return [o for o in all_offices().values() if o.active]


def destinations(office: "AlertOffice", approved=None):
    """Where this office's alerts actually go right now.

    `approved` is what the 'Office Channels' tab says a human has signed off.
    It WINS over the code, because the person approving must not need a commit
    to do it -- an approval that waits on an engineer is an approval that does
    not happen. The code row stays as the fallback for offices that predate
    the tab.

    Never empty. An office with nothing approved is HELD, not dropped: the
    alerts are real, somebody just has not said where they belong yet.
    """
    if approved:
        return [_as_channel(c) for c in approved], False
    if office.channels:
        # A CODE ROW MAY SAY A BARE ID ("C0CES186PGC",) -- raf, aiden and
        # nicolas all do. Every caller reads .id/.name, so a bare string here
        # crashed the poster on AttributeError for the whole tick. It only
        # showed once the sheet approval was gone and this fallback ran:
        # Aiden's reinstall cleared his on 2026-12-01 and his sales stopped
        # posting from 13:02 PT until someone noticed.
        return [_as_channel(c) for c in office.channels], False
    return [Channel(HOLDING_DM, HOLDING_LABEL)], True


def _as_channel(c) -> "Channel":
    """A Channel, whether the row held one or just its id."""
    if isinstance(c, Channel):
        return c
    cid = str(c).strip()
    return Channel(cid, cid)


def is_enrolled(key: str) -> bool:
    """True only for an office that exists AND is switched on. A relay row from
    anywhere else is ignored rather than errored: a laptop we have revoked is
    expected to keep talking for a while, and that is not a fault."""
    o = get(key)
    return bool(o and o.active)
