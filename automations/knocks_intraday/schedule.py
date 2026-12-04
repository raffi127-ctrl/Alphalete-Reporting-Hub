"""WHICH office is due for WHICH slot, right now — in that office's own clock.

Cody Cannon, Slack DM 2026-08-24: "Posting the knock metrics for the day in the
slack every day at specific times! 2pm to track first knocks / 5:15 to track
knocks into the start of money lap / 9pm to track eod knocks." Raf, the next
morning, asked for the 9 PM board org-wide. Megan settled the clock question on
2026-08-25: **each office's own local time**, all three slots, Mon-Sat.

THE THREE TIMES ARE MOMENTS IN A REP'S DAY, NOT A REPORTING SCHEDULE. That is
why they are local. 2 PM is "did we get out the door"; 5:15 is the money lap
starting; 9 PM is the day finished. Fired on one org-wide clock, an Eastern
office would get its "first knocks" board at 3 PM — an hour into the afternoon
it was meant to be checking on. Four of the eleven enrolled offices are Eastern
(aya, hammad, salik, nii), so this is not a hypothetical.

NOTHING HERE TOUCHES THE NETWORK OR THE CLOCK IT DOESN'T OWN. `due()` takes
`now` as a parameter and returns decisions; the caller supplies the time, does
the pulling and the posting, and owns the marker store. That split is what lets
the whole schedule be tested at 3 AM in July without waiting for 5:15 PM.

    from automations.knocks_intraday import schedule
    for d in schedule.due(dt.datetime.now(dt.timezone.utc), offices, done):
        ...  # d.office, d.slot.label, d.local_date
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Slot:
    key: str        # stable id used in markers + the CLI. never re-spell it.
    hour: int
    minute: int
    label: str      # what the post calls this moment


# The three moments, in office-local time. Every one of them is a partial day —
# even EOD, which is why the morning board must still re-collect the date (see
# run.py's no-morning-reuse note).
SLOTS = (
    Slot("first", 14, 0,  "First Knocks"),
    Slot("money", 17, 15, "Money Lap"),
    Slot("eod",   21, 0,  "End of Day"),
)


def _hour_label(h: int) -> str:
    return f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}"


# HOURLY offices (roster.HOURLY — trang, for now) get the same full-day board as
# Raf's 9 PM End-of-Day view, but every hour of the working day instead of the
# three fixed moments (Megan 2026-09-16: "match Raf's but only every hour").
# One Slot per hour reuses is_due/slot_window/markers EXACTLY — each hour fires
# once and dedups on its own marker. 12 PM–9 PM office-local: the 9 PM tick IS
# the end-of-day board, so an hourly office is dropped from the shared `eod`
# slot (roster.enrolled) and never double-posts. Marker keys stay unique
# (h12…h21) so they can't collide with first/money/eod.
HOURLY_SLOTS = tuple(Slot(f"h{h:02d}", h, 0, _hour_label(h))
                     for h in range(12, 22))   # 12:00 … 21:00 inclusive

# Every slot the module can fire — standard three + the hourly set. --tick walks
# this; the fixed CLI --slot still lists only the named three.
ALL_SLOTS = SLOTS + HOURLY_SLOTS

SLOTS_BY_KEY = {s.key: s for s in ALL_SLOTS}


def slots_for(office) -> tuple:
    """The slot set THIS office actually rides. An HOURLY office (roster.HOURLY —
    trang) rides the hourly slots INSTEAD of the fixed three, so `due` never
    fires a standard slot for it (that's what keeps its 9 PM board single). Every
    other office rides the standard three. Lazy import to avoid a load-order
    cycle (roster imports office_metrics, not this module)."""
    try:
        from automations.knocks_intraday.roster import HOURLY
    except Exception:      # noqa: BLE001 — a broken import must not stop the fixed slots
        return SLOTS
    return HOURLY_SLOTS if getattr(office, "key", "") in HOURLY else SLOTS

# How late a slot may still fire. Covers the launchd tick interval plus a busy
# box. MUST be >= the tick, or a slot can fall between two passes and never run
# — the same trap card_scheduler's GRACE_MIN guards against.
GRACE_MIN = 15

# END OF DAY GETS AN HOUR (2026-12-04). Three End-of-Day failures in a week
# (11/28, 12/01, 12/03) were the same shape: the ONE tick inside the 15-minute
# window hit a dead OwnerVille session, and by the next tick the window had
# shut — so five offices simply had no 9 PM board, while Raf's board at 21:02
# Central, off the very same session, posted fine. On 12/03 the holder was
# restarted by that failing pass itself (20:14 CT); a retry five minutes later
# would have landed.
# An office whose board landed has its marker, so the longer window only ever
# re-tries the offices that DIDN'T post — it never double-posts. A 9:20 PM
# end-of-day board is still the end of the day; a 2 PM board at 3 PM is not,
# so First Knocks / Money Lap / the hourly boards keep GRACE_MIN. Same call
# captainship_night_knocks made for the same reason (its GRACE_MIN = 60).
EOD_GRACE_MIN = 60


def grace_for(slot) -> int:
    """How many minutes after its fire time `slot` may still post."""
    return EOD_GRACE_MIN if getattr(slot, "key", "") == "eod" else GRACE_MIN

# Mon-Sat (Megan 2026-08-25). Python weekday(): Mon=0 … Sun=6.
WORKING_WEEKDAYS = frozenset({0, 1, 2, 3, 4, 5})


@dataclass(frozen=True)
class Due:
    """One board to produce: this office, this slot, this office-local date."""
    office: object          # office_metrics.offices.Office
    slot: Slot
    local_date: dt.date
    local_now: dt.datetime

    @property
    def marker(self) -> str:
        """Idempotency key. The DATE IS THE OFFICE'S OWN, never the runner's:
        at 9 PM Eastern it is already the next day in some clocks and still the
        same day in others, and 'has this office had its 9 PM board' is a
        question about the office's calendar, not the mini's."""
        return marker_for(getattr(self.office, "key", "?"), self.slot,
                          self.local_date)


def marker_for(office_key: str, slot: Slot, local_date: dt.date) -> str:
    return f"{office_key}:{slot.key}:{local_date.isoformat()}"


def office_zone(office) -> ZoneInfo:
    """The office's own zone. Falls back to the registry default rather than
    raising: a missing timezone should cost an hour of accuracy for one office,
    never the whole slot for everyone. `unconfirmed_timezones()` is how that
    fallback gets surfaced instead of hidden."""
    from automations.office_metrics.offices import DEFAULT_TIMEZONE
    return ZoneInfo(getattr(office, "timezone", "") or DEFAULT_TIMEZONE)


def local_now(office, now: dt.datetime) -> dt.datetime:
    """`now` (any aware datetime) as this office reads it off the wall."""
    if now.tzinfo is None:
        raise ValueError(
            "now must be timezone-aware — a naive datetime silently means "
            "'whatever tz this machine happens to run in', which is the bug "
            "this module exists to prevent.")
    return now.astimezone(office_zone(office))


def slot_window(office, slot: Slot, now: dt.datetime) -> tuple:
    """(fire_time, deadline) for `slot` on the office-local day containing
    `now`. Both are aware datetimes in the office's zone."""
    here = local_now(office, now)
    fire = here.replace(hour=slot.hour, minute=slot.minute,
                        second=0, microsecond=0)
    return fire, fire + dt.timedelta(minutes=grace_for(slot))


def is_due(office, slot: Slot, now: dt.datetime,
           done: Optional[Set[str]] = None) -> bool:
    """Is this office owed this slot's board at `now`?

    Four ways to be not-due, all of them silent and all of them correct:
      * it is Sunday where the office is,
      * the moment hasn't arrived yet in the office's own clock,
      * the grace window has closed (a missed slot is NOT posted hours late —
        a 2 PM 'first knocks' board landing at 6 PM is worse than nothing),
      * this office already got this slot today.
    """
    here = local_now(office, now)
    if here.weekday() not in WORKING_WEEKDAYS:
        return False
    fire, deadline = slot_window(office, slot, now)
    if not (fire <= here < deadline):
        return False
    if done and marker_for(getattr(office, "key", "?"), slot,
                           here.date()) in done:
        return False
    return True


def due(now: dt.datetime, offices: Iterable, done: Optional[Set[str]] = None
        ) -> List[Due]:
    """Every (office, slot) owed a board at `now`, in registry order.

    Returns [] most of the time, which is the normal answer for a job that
    ticks every few minutes — the caller should do nothing at all, not open a
    browser to discover there is nothing to do."""
    out: List[Due] = []
    for office in offices:
        for slot in slots_for(office):
            if is_due(office, slot, now, done):
                here = local_now(office, now)
                out.append(Due(office=office, slot=slot,
                               local_date=here.date(), local_now=here))
    return out


def next_fire(office, now: dt.datetime, slots=None) -> Optional[dt.datetime]:
    """The office's next slot time at or after `now`, skipping Sundays. Used to
    print a human-readable 'nothing until …' line in the run log, so a quiet
    tick is visibly quiet-on-purpose rather than quiet-because-broken.

    `slots` is the slots THIS office is actually enrolled for — pass it, or the
    log promises an office a 2 PM board it is not on the roster for."""
    slots = SLOTS if slots is None else tuple(slots)
    if not slots:
        return None
    here = local_now(office, now)
    for day_offset in range(0, 8):
        day = here + dt.timedelta(days=day_offset)
        if day.weekday() not in WORKING_WEEKDAYS:
            continue
        for slot in slots:
            fire = day.replace(hour=slot.hour, minute=slot.minute,
                               second=0, microsecond=0)
            if fire >= here:
                return fire
    return None


def describe(now: dt.datetime, offices: Iterable, slots_for=None) -> List[str]:
    """One line per office: its local time and what it is next owed. The run
    log prints this on an idle tick so a silent night is auditable.

    `slots_for(office) -> slots` scopes each line to what that office is
    enrolled for; without it every office is described against all three."""
    lines = []
    for office in offices:
        here = local_now(office, now)
        slots = SLOTS if slots_for is None else tuple(slots_for(office))
        nxt = next_fire(office, now, slots)
        key = getattr(office, "key", "?")
        tz = getattr(office, "timezone", "?")
        if nxt is None:
            lines.append(f"{key:10} {tz:30} local {here:%a %H:%M}  "
                         "no upcoming slot")
            continue
        which = next((s.label for s in slots
                      if (s.hour, s.minute) == (nxt.hour, nxt.minute)), "?")
        lines.append(f"{key:10} {tz:30} local {here:%a %H:%M}  "
                     f"next {nxt:%a %H:%M} ({which})")
    return lines
