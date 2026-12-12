"""WHO gets a nightly Daily Focus Report post, and where.

One row per office. Everything that differs between offices lives here and
nowhere else — the tab its section sits on, the section label, the Slack
channel, and the timezone its 7 PM is measured in. Adding an office is a data
change, never a code change.

THE ASK (Raf, Loom 2026-08-30):
  "Can we make it where every day at 7 PM local time for that market, this Lucy
  Reporting sends a report that says Daily Focus Report, and then it just sends
  a screenshot of current week and the one last week... and post it in the
  thread. I would like it for my office. And then eventually I want to take
  this to other offices."

So: Lucy STARTS the thread each day (the dated parent post) and replies into it
with the office's section — Current Week and Last Week side by side, which is
one full-width row window on the tab. Raf's office first; the rest follow by
adding rows here once he signs off.

WHY 'owner' AND 'tab' ARE SEPARATE: the Daily Focus workbook has one tab per
CAPTAINSHIP, and each tab carries several owner SECTIONS. Raf's own office is
the first section on the 'Rafael Hidalgo' tab, which also holds John Richard
Young and the rest of his captainship. An office's post is its OWN section, not
its captain's whole tab — so a rollout row names both.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

# The Daily Focus workbook — same id the fill writes to
# (recruiting_report.daily_focus.DAILY_FOCUS_SPREADSHEET_ID).
SPREADSHEET_ID = "11FRYGG1hvuxcbWiYtDv7LzVss6ujZE_SOpqfhrQrVAo"

# The thread's title. Lucy posts '<TITLE> — August 30th 2026' as the parent and
# hangs the screenshot under it. Keep this stable: ensure_named_thread finds
# today's existing parent by this title, so changing it mid-day starts a second
# thread instead of reusing the first.
THREAD_TITLE = "Daily Focus Report"

# Office-local hour the post fires at, 24h. Raf asked for 7 PM.
POST_HOUR = 19

# Mon-Fri only (Megan 2026-08-30). The underlying report is itself a Mon-Fri
# breakdown — weekend numbers are folded into the adjacent weekday by the fill
# (Sat -> Fri, Sun -> Mon), so a Saturday or Sunday post would just repeat
# Friday's board. Monday=0 .. Sunday=6, measured in the OFFICE's timezone.
POST_WEEKDAYS = (0, 1, 2, 3, 4)


@dataclass(frozen=True)
class FocusOffice:
    key: str            # CLI handle, unique
    label: str          # human name for logs
    owner: str          # the col-C section label on the tab, e.g. "Rafael Hidalgo"
    tab: str            # the captainship tab the section lives on
    channel_id: str     # Slack channel the thread is started in
    channel_name: str   # display only — the ID is what posts
    timezone: str = "America/Chicago"
    # Slack user ids tagged on the REPLY (the image message), which is the
    # message that sits in the thread — Raf 2026-08-31: "can I get tagged every
    # time this gets posted? In the thread please." Tagging the parent instead
    # would notify from the channel, not from inside the thread. Per office, so
    # a new office tags its OWN owner rather than inheriting Raf.
    tag_user_ids: tuple = ()
    # iMessage groups that get the same image + date line, right after the
    # Slack post. Resolved by NAME ("contains") on every send, never a stored
    # chat id -- same rule as every other Lucy text. Lucy 1 (the mini, where
    # the 7pm agent runs) must be a member of each.
    text_groups: tuple = ()
    # The "interviews booked" replies (schedule.py): ONE reply per funnel,
    # as (AppStream office id, label) pairs, posted in this order. They go in
    # the day's "Daily Update M/D" thread (Raf, Loom 2026-11-18); the Daily
    # Focus thread only if no Daily Update was posted. Empty = no replies.
    booked_funnels: tuple = ()
    # Funnels whose booked post goes to THEIR OWN channel instead of the
    # Daily Update thread: (AppStream office id, channel id, channel name).
    # Posted top-level there (that channel has no Daily Update thread).
    booked_own_channel: tuple = ()
    # One AppStream office whose Weekly Calendar for the next day is posted as
    # a PICTURE, right after the booked replies. Empty = none.
    linkedin_office: str = ""
    # More SECTIONS of the same tab, each posted as its own picture right
    # under the office's own section, in the same thread:
    # ((col-C section label, short name for the caption/file), ...).
    extra_sections: tuple = ()
    # More calendar PICTURES, posted right after the LinkedIn one, same
    # format: ((AppStream office id, label), ...). Empty = none.
    calendar_shots: tuple = ()
    # The weekend re-check + "as of" + off-schedule warnings
    # (booked_check.py). "off" = none of it; "dry" = the 7 PM post is
    # unchanged and the Sat/Sun noon re-check only LOGS what it would post;
    # "live" = all of it posts. New offices start "off"; Raf went "live"
    # 2026-12-06 (Eve: "si, prendelo").
    booked_recheck: str = "off"
    # The office's 2nd-round grid: {weekday (Mon=0): {"8:30 AM": cap, ...}},
    # cap None = unlimited. Empty = no off-schedule warnings. Counted across
    # `second_round_funnels` together (one set of interviewers).
    second_round_grid: tuple = ()
    second_round_funnels: tuple = ()
    second_round_grid_from: str = ""     # ISO date the grid starts
    # One-date schedules that replace the weekday grid (holidays):
    # ((ISO date, ((time, cap), ...)), ...).
    second_round_grid_dates: tuple = ()
    # ISO dates with no interviews at all: the evening before posts no
    # "interviews booked" for them.
    booked_closed_days: tuple = ()
    # Who gets a DM when a weekend update has no thread to go in (the
    # Friday post isn't found). It never goes loose in the channel.
    recheck_dm_user_ids: tuple = ()
    # Tagged on Lucy's booked ALERTS in the office's own channel: the weekend
    # update, and the 7 PM post when it carries an off-schedule warning. A
    # 7 PM post with nothing wrong tags nobody.
    alert_tag_user_ids: tuple = ()


def _grid() -> tuple:
    """Raf's 2nd-round grid (picture of 2026-12-04), as
    ((weekday, ((time, cap), ...)), ...) -- tuples so the frozen dataclass
    stays hashable. cap None = "Unlimited"."""
    am = (("8:30 AM", 8), ("8:45 AM", 3), ("9:00 AM", 3), ("9:30 AM", 3),
          ("10:00 AM", 3), ("10:30 AM", 3))
    pm = ("12:30 PM", "1:00 PM", "1:30 PM", "2:00 PM", "2:30 PM", "3:00 PM",
          "3:30 PM")
    mon = tuple((t, None if t == "9:00 AM" else c) for t, c in am)
    tue = am + (("11:00 AM", 2), ("11:30 AM", 2), ("12:00 PM", 2)) \
        + tuple((t, 2) for t in pm)
    wed_fri = am + tuple((t, 6) for t in pm)
    sat = (("10:30 AM", 2), ("11:00 AM", 1), ("11:30 AM", 2), ("12:00 PM", 1),
           ("12:30 PM", 2), ("1:00 PM", 1), ("1:30 PM", 2), ("2:00 PM", 1),
           ("2:30 PM", 2), ("3:00 PM", 1), ("3:30 PM", 2))
    return ((0, mon), (1, tue), (2, wed_fri), (3, wed_fri), (4, wed_fri),
            (5, sat))


# Raf's office. The channel is PRIVATE and was renamed from
# #11280-alphalete-marketing-inc-rafael-hidalgo to #rafs-office-recruiting-11280
# — the ID is unchanged and is what matters. lucy_reporting (U0BCG8F9B5Z) is
# already a member (she posts BG Status there daily), so no new invite is needed.
# Irving/Frisco TX -> Central.
RAF = FocusOffice(
    key="raf",
    label="Rafael Hidalgo",
    owner="Rafael Hidalgo",
    tab="Rafael Hidalgo",
    channel_id="C0AUAS88FGW",
    channel_name="#rafs-office-recruiting-11280",
    timezone="America/Chicago",
    # Raf, Loom 2026-11-13: "Can we start tagging MJ, JD, Bass, Al, and
    # Allison on every post ... and actually also tag Tiffany so that everyone
    # knows what really the second round schedule is for the next day."
    # IDs from resources/owner-slack-ids.md (Eve 2026-11-13).
    tag_user_ids=(
        "U045Z8N0ZQC",   # Rafael Hidalgo
        "U0488R0E9D5",   # MJ
        "U05094TTPKQ",   # JD Mascorro (NOT the look-alike U068T4LA0C8)
        "U067WLPK92T",   # Bas (NOT the look-alike U09TWLG53EZ)
        "U09MXMU76MB",   # Al (Algemar) Kennel
        "U0BBG374GE9",   # Alisson Rodriguez
        "U0B9924FHCL",   # Tiffani Brown
    ),
    # Raf, Loom 2026-11-18: "let's separate all of them" -- one post per
    # funnel. Hasan's (24337) and Vincent's (24332) funnels stay OUT: "they're
    # not me. I'm not involved at all." LinkedIn goes last so its calendar
    # picture (linkedin_office) lands right under its own numbers.
    booked_funnels=(
        ("11280", "Main"),
        ("23965", "El Paso"),
        ("24065", "AI"),
        ("24226", "LinkedIn"),
    ),
    # Raf, 2026-11-19 (thread with Megan): "Algemar has his own recruiting
    # funnel ... labeled El Paso. Let's go ahead and post the El Paso
    # recruiting numbers for the next day in the El Paso Slack channel."
    # Lucy is already a member (push report + ad photos post there).
    booked_own_channel=(
        ("23965", "C0CPJ333UQ7", "#24362-algemar-kennel-24362"),
    ),
    # Raf, Daily Recruiting Message Post thread, 2026-11-13: "in the same
    # thread, can we do a 2nd post that grabs the LinkedIn Screenshot of whats
    # booked for the next day" -- Megan: "That would be account #24226".
    linkedin_office="24226",
    # NO extra calendar pictures. AI (24065) was added 2026-12-08 off Raf's
    # "can I get this posted for the FULL AI funnel as well please?" and
    # pulled the same morning: his screenshot was the Daily Recruiting Focus
    # Report, so he wants THAT for AI, not the calendar (Eve: "frenala").
    calendar_shots=(),
    # Raf, Daily Update thread, 2026-12-08 9:43, on a screenshot of this
    # report: "can I get this posted for the FULL AI funnel as well
    # please?" -- section "Rafael Hidalgo FULL AI" on his tab (col V, office
    # 24065 in recruiting_report/icd_office_mappings.json). Eve OK'd the
    # sandbox sample 2026-12-08.
    extra_sections=(("Rafael Hidalgo FULL AI", "FULL AI"),),
    # NO iMessage chats. Added 2026-11-06 at Raf's ask ('Admin Staff' +
    # 'Alphalete A-Team Chat'), then pulled 2026-11-20 — Raf: "Can we have it
    # removed from all my iMessage chats, please?" Slack thread only. Don't
    # add a chat back unless Raf asks again.
    text_groups=(),
    booked_recheck="live",   # Eve 2026-12-06: "si, prendelo"
    # Raf, "2nd rd time slots next week" thread, 2026-12-04 17:42: "this is
    # the new second-round schedule for next week and forward" (his picture,
    # read off by hand 2026-12-06). Main + AI + LinkedIn share it; El Paso is
    # Al's own office and is not on it.
    second_round_grid=_grid(),
    second_round_funnels=("11280", "24065", "24226"),
    second_round_grid_from="2026-12-07",
    # Raf, "Holiday Recruiting Schedule" thread, 2026-12-05 16:15:
    # "Christmas Eve Thursday 24th ... 2nd rds: 11:00am - 3:30, every 30
    # mins, 8 slots each", "Christmas Day Friday 25th OFF". 12/31 and 1/1
    # are normal 2nd-round days, so they need nothing here.
    second_round_grid_dates=(
        ("2026-12-24", tuple((t, 8) for t in (
            "11:00 AM", "11:30 AM", "12:00 PM", "12:30 PM", "1:00 PM",
            "1:30 PM", "2:00 PM", "2:30 PM", "3:00 PM", "3:30 PM"))),
    ),
    booked_closed_days=("2026-12-25",),
    # Eve 2026-12-06: "que mande dm a rafael y eve".
    recheck_dm_user_ids=("U045Z8N0ZQC",    # Rafael Hidalgo
                         "U088E2KJEV8"),   # Eve
    # Raf, on the Sat 12/12 update (Eve asked if the alerts should tag him
    # and Maria): "yes, please tag both!"
    alert_tag_user_ids=("U045Z8N0ZQC",     # Rafael Hidalgo
                        "U07LPLU7BBP"),    # Maria Isabel Quintero

)

# ENROLLED — start with Raf alone (his explicit ask: "I would like it for my
# office. And then eventually I want to take this to other offices"). Add a row
# above and list it here to roll out; nothing else needs to change.
ROSTER: List[FocusOffice] = [RAF]

BY_KEY = {o.key: o for o in ROSTER}


def get(key: str) -> FocusOffice:
    try:
        return BY_KEY[key]
    except KeyError:
        raise SystemExit(
            f"unknown office {key!r}. enrolled: {', '.join(BY_KEY)}")


def validate() -> List[str]:
    """Structural check. Two offices sharing a channel is the copy-paste
    mistake that posts one office's numbers into another's room, so it is a
    hard error rather than a warning."""
    problems: List[str] = []
    seen_channel = {}
    seen_key = set()
    for o in ROSTER:
        if o.key in seen_key:
            problems.append(f"{o.key}: duplicate key")
        seen_key.add(o.key)
        for f in ("label", "owner", "tab", "channel_id", "channel_name", "timezone"):
            if not (getattr(o, f) or "").strip():
                problems.append(f"{o.key}: empty {f}")
        if o.channel_id in seen_channel:
            problems.append(
                f"{o.key}: channel {o.channel_id} already used by "
                f"{seen_channel[o.channel_id]!r} — two offices must never share "
                f"a Daily Focus channel")
        else:
            seen_channel[o.channel_id] = o.key
    return problems
