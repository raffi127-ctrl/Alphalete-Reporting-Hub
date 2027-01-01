"""A capped or stale Tableau pull is ALWAYS heard — every report, every day.

WHY (Megan, 2026-08-17, "daily loud on EVERYTHING"): the BOX Order Log spent
2026-08-14, 8/15 and 8/16 sending real emails and posting a real Slack thread
built on an export frozen at 8/13. Nothing was broken in a way anything could
see: the pull succeeded, the rows parsed, the numbers rendered — they were just
three days short, because the view's `Contract ID` filter had re-pinned to a
stale ID list. The one guard that existed (box_order_log.window.should_block_send)
only refuses to DELIVER at 4+ days behind, so 1-3 days behind shipped silently.
On 8/17 it finally crossed the threshold and everyone noticed — three days late.

That guard was per-report and delivery-time. This one is neither: it hangs off
the SHARED crosstab download, so all ~120 Tableau-pulling modules inherit it
without a line of their own, and it fires whether the report then sends,
suppresses, writes a Sheet, or does nothing at all. Being heard is not
conditional on the report deciding to stop.

WHAT COUNTS AS STALE
Default: the newest date anywhere in the export is 2+ days behind today. A
healthy daily feed pulled in the morning has yesterday's data (1 day behind) and
stays quiet. A feed that freezes is 2 days behind by the next morning and alerts
then — which on the 8/13 incident means the first alert lands the morning of
8/15, before that day's bad send, instead of on 8/17 after three of them.

A source that is WEEKLY by nature is judged against the week, not the day —
see WEEKLY_SOURCE_MARKERS. Direct Deposit posts one Sat/Sun pair per week, so
"1 day behind" is a bar it can only clear on Mondays; asking for it produced two
false alarms in two days before the rule existed (Eve 2026-08-19). The other
shape of the same problem: a WEEK-scoped view whose only report runs on Mondays
(LeadPenetrationOverview / alphalete_org_report). Its newest row is always the
Saturday that closed the week, so the daily bar is one it can never clear on the
only day it is ever pulled — a thread every Monday, forever (Eve 2026-08-24).

One day of slack is deliberate. Sunday-quiet campaigns, a supplier that posts
overnight, a report that runs at 4am against a feed refreshed at 7am — all sit
exactly one day back on a good day, and a gate that shouts about those would be
muted within a week. `max_days_behind` raises it per source for feeds that are
legitimately laggier; `needs` sets an explicit date the export must reach.

A source can also be daily and never have SUNDAY rows at all, because its
business is shut that day — see SUNDAY_QUIET_MARKERS. The BOX energy order log
sells to businesses (Eve 2026-08-24): its Monday pull is newest-Saturday on five
Mondays out of six, so the daily bar opened a thread every Monday for a feed
with nothing wrong with it. That rule loosens Monday alone; Tuesday through
Saturday keep the daily bar untouched.

A source can also be daily and simply not have loaded yesterday yet at the hour
its one caller pulls it — see LAGGY_SOURCE_DAYS, which buys a named view one
extra day WITHOUT the week-wide blindness of the weekly bar. That is the
AUTOMATIONPULL-NICHURNVIEW case (Eve 2026-08-24): the Monday Focus run reads it
before Sunday lands, and the week it reports ended the Saturday that IS there.

And a source can be perfectly healthy and still return the SAME BYTES for a
week, because the caller pins it to a week that has already closed — see
WEEK_PINNED_MARKERS. That one loosens the FROZEN bar only; the days-behind bar
is untouched, because these exports have no date column to judge in the first
place.

WHAT IS NOT JUDGED
An export with no parseable date column is returned as "unknown" and never
alerts — rosters, mappings and reference lists have no data date, and inventing
staleness for them would be noise. Silence here means "cannot judge", which is
why it is logged rather than swallowed.

NOISE CONTROL
One alert per (view, sheet) per day, tracked by a dated marker, so a source
pulled 50 times by 50 offices produces ONE line. The alert carries every report
that hit it that day, appended as it learns them — the second report to hit a
stale source updates the existing thread rather than opening another. Alerts ride
section_drop_alert into #claudecorrections-and-requests, keyed by source, so a
source stuck for a week is one thread with a reply a day, not seven posts.

NEVER BREAKS A RUN. Every entry point is wrapped: a bug in the freshness check
must not take down a report that pulled its data perfectly well.
"""
from __future__ import annotations

import codecs
import csv
import datetime as dt
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = REPO_ROOT / "output" / "tableau_freshness"

# Newest data date may sit this many days behind today before it's "stale".
# 1 = yesterday is fine, the day before is not. See the module docstring.
DEFAULT_MAX_DAYS_BEHIND = 1

# A column carries a row's own event date if the word "date" appears in its
# header. Surveyed against every crosstab this repo has on disk (279 exports,
# 2026-08-17): that one rule catches "Sale Date", "Order Date", "Accepted Date",
# "Status Date", "cl.Activation Date", "spe.Install Date", "sp.Order Date (copy)",
# "Date / Blank", "Date of Last Sale in Zip" — and, because it needs no
# enumeration, the misspelled "Activatoin Date (order log)" that a hand-written
# list would have missed and quietly under-covered.
#
# WORD boundary, not substring: "0-30 Day Churn", "Days Since Last Sale",
# "Days to Appointment" and the weekday columns ("Monday"…"Sunday") are metric
# names, not dates, and matching them would feed junk to the parser.
_DATE_WORD = re.compile(r"\bdates?\b")
# Headers that ARE dates but describe the PULL, never the data. These carry
# TODAY every single time, so treating one as the data date would certify any
# frozen feed as perfectly fresh — the exact failure this module exists to catch.
DATE_COLUMN_EXCLUDE = (
    "date pulled", "pull date", "report date", "run date", "as of",
    "last refresh", "refreshed", "generated", "export date", "today",
    "week ending", "week of",   # rollup labels, not row events
)

_DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%d/%m/%Y",
                 "%B %d, %Y", "%b %d, %Y")
# A bare date at the start of a cell, e.g. "8/13/2026 4:21:07 PM".
_LEADING_DATE = re.compile(r"^\s*(\d{1,4}[/-]\d{1,2}[/-]\d{2,4})")
# YEARLESS day labels, the shape the by-day boards use: "Mon (07-13)", "(8/16)",
# "07-13". The org / country / box sales boards are all pivoted this way — the
# day is the COLUMN, so its label is the only date in the file. Without this they
# read as "no parseable dates" and the daily boards, which are exactly the ones
# a frozen feed would embarrass us on, would carry no freshness cover at all.
_YEARLESS = re.compile(r"^\s*(?:[A-Za-z]{3,9}\s*)?\(?\s*(\d{1,2})[/-](\d{1,2})\s*\)?\s*$")


# --------------------------------------------------------------------------
# reading an export
# --------------------------------------------------------------------------

def _decode(path) -> str:
    """Tableau crosstabs come back UTF-16 tab-separated more often than not, but
    the HTTP-direct pulls are UTF-8 comma-separated.

    DECIDE ON THE BYTES, NEVER ON "it decoded" (Eve 2026-08-19). Trying utf-16
    first and keeping whatever didn't raise silently mangled every UTF-8 export
    whose length happens to be EVEN: utf-16 pairs the bytes up, ASCII text comes
    back as CJK mojibake, no exception is raised, and the header row then carries
    no recognisable column at all. The export was then judged "no event-date
    column" and quietly dropped out of staleness cover — a coin flip, per file,
    per day. Real UTF-16 is unmistakable in the raw bytes (a BOM, or the NUL
    that sits beside every ASCII character), so ask that instead."""
    raw = Path(path).read_bytes()
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        order = ("utf-16", "utf-8-sig", "utf-8", "latin-1")
    elif raw.startswith(codecs.BOM_UTF8):
        order = ("utf-8-sig", "utf-8", "latin-1")
    elif 0 in raw[:4096]:
        # BOM-less UTF-16 — the interleaved NUL is the tell, and no UTF-8
        # crosstab has one.
        order = ("utf-16", "utf-8", "latin-1")
    else:
        order = ("utf-8-sig", "utf-8", "latin-1")
    for enc in order:
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
        if text.strip():
            return text
    return raw.decode("latin-1", errors="replace")


def _rows(path, limit: int = 200_000) -> Tuple[List[str], List[List[str]]]:
    """(header, rows). Sniffs tab vs comma on the header line — a crosstab is
    tab-separated, an HTTP CSV pull is not, and both reach this module."""
    text = _decode(path)
    if not text.strip():
        return [], []
    first = text.splitlines()[0]
    delim = "\t" if first.count("\t") >= first.count(",") else ","
    # newline="" so a cell containing a bare CR (Tableau emits them inside
    # free-text fields like rep notes) doesn't raise "new-line character seen in
    # unquoted field" and cost us the whole export's freshness cover.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    try:
        header = next(reader)
    except StopIteration:
        return [], []
    bom = codecs.BOM_UTF8.decode("utf-8")
    header = [h.replace(bom, "").lstrip("﻿").strip() for h in header]
    out = []
    for i, r in enumerate(reader):
        if i >= limit:
            break
        out.append(r)
    return header, out


def parse_date(value: str, today: Optional[dt.date] = None) -> Optional[dt.date]:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    m = _LEADING_DATE.match(value)
    if m:
        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
            try:
                return dt.datetime.strptime(m.group(1), fmt).date()
            except ValueError:
                continue
    m = _YEARLESS.match(value)
    if m:
        today = today or dt.date.today()
        mo, day = int(m.group(1)), int(m.group(2))
        # Pick the year that puts the label nearest to today WITHOUT going into
        # the future: a "12-28" column read on Jan 3rd is last December, not next.
        for year in (today.year, today.year - 1):
            try:
                cand = dt.date(year, mo, day)
            except ValueError:
                continue
            if cand <= today + dt.timedelta(days=1):
                return cand
    return None


def _date_columns(header: Sequence[str]) -> List[int]:
    idx = []
    for i, h in enumerate(header):
        low = (h or "").strip().lower()
        if not low or any(x in low for x in DATE_COLUMN_EXCLUDE):
            continue
        if _DATE_WORD.search(low):
            idx.append(i)
    return idx


def newest_date(path,
                today: Optional[dt.date] = None) -> Tuple[Optional[dt.date], str]:
    """(newest event date in the export, which column it came from).

    (None, reason) when the export carries no judgeable date. Dates in the
    FUTURE are ignored — scheduled-install and appointment columns are full of
    them, and one appointment booked for next month would otherwise certify a
    frozen feed as perfectly fresh."""
    today = today or dt.date.today()
    header, rows = _rows(path)
    if not header:
        return None, "empty export"
    cols = _date_columns(header)
    if not cols:
        return None, "no event-date column"
    best, best_col = None, ""
    for r in rows:
        for i in cols:
            if i >= len(r):
                continue
            d = parse_date(r[i], today=today)
            if d is None or d > today:
                continue
            if best is None or d > best:
                best, best_col = d, header[i]
    if best is None:
        return None, "no parseable dates in {}".format(
            ", ".join(header[i] for i in cols)[:80])
    return best, best_col


# --------------------------------------------------------------------------
# the daily alert (one per source per day, reports appended as they arrive)
# --------------------------------------------------------------------------

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60]


def _already_sent_remediation(reports, report_id: str) -> Optional[dict]:
    """Re-word a stale-source alert once a report has already PULLED off it.

    The `stale_source` wording is written for the case where the freshness check
    notices the lag before anything consumes it: "nothing dropped, nothing to
    re-run" is then exactly right. It is wrong the moment a report has run —
    that report SENT, and what it sent is as old as the feed.

    2026-09-15 is the whole argument. The Box feed sat at 9/12; box_order_log
    posted `THIS 9.14-9.20 paid=0` to two channels, the Box tracker went to 13,
    and the tracker text reached 36 people in two iMessage groups. This alert
    said "nothing to re-run" and the triage reply under it said "Nothing to do."
    Carlos found it himself at 9:04am. Waiting fixes the FEED; only a re-send
    fixes what already went out, and that is a person's call.

    Returns None when nothing has pulled yet, so that case keeps the calm
    original wording and never goes loud.

    PULLED, NOT SENT (2026-10-28). This fires from inside the pull, before the
    report has decided anything, so the names here are reports that DOWNLOADED
    the feed — not reports that delivered it. box_order_log pulled at 7:00,
    held its post on its own stale gate, and this alert told the channel it
    "already ran and SENT"; triage under it then said "Nothing to do". Two
    contradicting lines, and the true one was the second. So this says what is
    known at this moment (who pulled), and a report that holds says so in the
    thread itself (record_held).
    """
    named = sorted(str(r) for r in (reports or []) if r)
    if not named:
        return None
    joined = ", ".join("`{}`".format(r) for r in named)
    return {
        "tail_headline": ("pulled by {} — anything that posts off this pull "
                          "carries the old numbers.".format(joined)),
        "fix": ("open the view in Tableau and see whether the day or week it's "
                "missing is actually there. Then check what {} did with it: a "
                "report that held its post says so in this thread; one that "
                "posted needs a RE-SEND once the feed is current, because the "
                "feed catching up does NOT repair what already went out. Do not "
                "re-run `{}` — that id is the SOURCE, not a report.".format(
                    joined, report_id)),
        "tail": ("Pulled off this feed: {}. Anything that posted from it needs "
                 "a re-send once the feed is current.".format(joined)),
    }


def record_held(report: str = "", today: Optional[dt.date] = None,
                why: str = "", dry_run: bool = False) -> List[str]:
    """`report` pulled a stale feed and then HELD its post — nothing went out.

    Marks it `held` on every one of today's stale states that lists it (so
    incident_triage stops counting it as delivered), and says so ONCE in each
    workbook thread whose alert named it. Returns the incident ids it touched.
    Never raises: a hold that can't be announced is still a hold."""
    touched: List[str] = []
    try:
        today = today or dt.date.today()
        report = report or _current_report()
        if not report or not STATE_DIR.exists():
            return touched
        for path in sorted(STATE_DIR.glob("*-{}.json".format(today.isoformat()))):
            try:
                st = json.loads(path.read_text("utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(st, dict) or report not in (st.get("reports") or []):
                continue
            held = list(st.get("held") or [])
            if report in held:
                continue
            held.append(report)
            st["held"] = held
            if not dry_run:
                path.write_text(json.dumps(st, indent=1), encoding="utf-8")
            # Only the workbook-level state stands for a thread; per-view states
            # share it, so announcing from them would post twice.
            if not path.name.endswith("-workbook-{}.json".format(
                    today.isoformat())):
                continue
            rid = "tableau-stale-{}".format(
                path.name[:-len("-{}.json".format(today.isoformat()))])
            touched.append(rid)
            if not dry_run:
                _say_held_in_thread(rid, report, why)
    except Exception:  # noqa: BLE001 — never sink the run that is holding
        pass
    return touched


def _say_held_in_thread(rid: str, report: str, why: str = "") -> None:
    from automations.shared import incident_thread as it
    inc = it.find_live("drop-{}".format(rid))
    if not inc or not inc.get("ts"):
        return
    text = ("⏸️ `{}` HELD its post — nothing went out off this pull, so there "
            "is nothing to re-send for it. It posts on its own once the feed "
            "catches up.".format(report))
    if why:
        text += " ({})".format(why)
    client = it._client()
    it._post(client, inc.get("channel") or it.CHANNEL, text,
             thread_ts=inc["ts"])


def _state_path(source_key: str, day: dt.date) -> Path:
    return STATE_DIR / "{}-{}.json".format(_slug(source_key), day.isoformat())


def _load_state(source_key: str, day: dt.date) -> dict:
    try:
        return json.loads(_state_path(source_key, day).read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_state(source_key: str, day: dt.date, state: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _state_path(source_key, day).write_text(
            json.dumps(state, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _view_label(view_url: str, sheet: str = "") -> str:
    """'B2BBOXEnergyTracker/BoxOrderLog → Order Log' — the workbook/view path a
    person can actually open, not the 200-char URL with its uuid and :iid."""
    m = re.search(r"/views/([^?#]+)", view_url or "")
    path = m.group(1) if m else (view_url or "unknown view")
    parts = [p for p in path.split("/") if p and not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", p)]
    label = "/".join(parts[:3]) if parts else path
    return "{} → {}".format(label, sheet) if sheet else label


# --- ONE THREAD PER WORKBOOK -------------------------------------------------
# A frozen workbook is ONE problem. Box's extract stopped at Thu 10/22 and by Sun
# 10/25 the channel held nine separate threads for it — Order Log three times
# over, Daily Tracker Sales, Daily Tracker Metrics, Bulletin, Sales Metrics,
# Drops — every one saying the same thing: "B2BBOXEnergyTracker hasn't refreshed"
# (Megan 2026-10-25, "this alert keeps happening"). So every view of a workbook
# files under one id; the first view to go stale opens the thread and each later
# view is named on its status line ("Also dropped since: …").
#
# Closing has to respect that one thread now speaks for several views. A view
# may close it only if THAT view was behind, and only once every view this
# machine saw go behind has caught up — otherwise any fresh pull of a view that
# was never stale would wave the all-clear over the ones still stuck. The set
# lives in `open-<workbook>.json`, per machine like the rest of this state.
_OPEN_VIEW_TTL_DAYS = 1   # a view not seen behind since yesterday stops holding it


def _workbook(view_label: str) -> str:
    """'B2BBOXEnergyTracker/BoxOrderLog → Order Log' → 'B2BBOXEnergyTracker'.
    Empty when the label carries no workbook/view path to split."""
    head = (view_label or "").split(" → ")[0]
    if "/" not in head:
        return ""
    return head.split("/")[0].strip()


def _incident_id(source_key: str, view_label: str) -> str:
    """The thread a stale view files under: its workbook's, or — for a label with
    no workbook in it — its own, exactly as before."""
    wb = _workbook(view_label)
    if wb:
        return "tableau-stale-{}".format(_slug(wb + " workbook"))
    return "tableau-stale-{}".format(_slug(source_key))


def _short_view(view_label: str) -> str:
    """The view without its workbook — what a workbook thread names per line."""
    head, sep, sheet = (view_label or "").partition(" → ")
    rest = head.split("/", 1)[1] if "/" in head else head
    return "{}{}{}".format(rest, sep, sheet)


def _open_path(view_label: str) -> Path:
    return STATE_DIR / "open-{}.json".format(_slug(_workbook(view_label)))


def _load_open(view_label: str) -> dict:
    try:
        d = json.loads(_open_path(view_label).read_text("utf-8"))
        return dict(d.get("views") or {})
    except Exception:  # noqa: BLE001
        return {}


def _save_open(view_label: str, views: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _open_path(view_label).write_text(
            json.dumps({"views": views}, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _mark_open(source_key: str, view_label: str, today: dt.date) -> None:
    """Record that this view is behind, so it holds its workbook's thread open."""
    if not _workbook(view_label):
        return
    views = _load_open(view_label)
    views[source_key] = today.isoformat()
    _save_open(view_label, views)


def _close_view(source_key: str, view_label: str, today: dt.date,
                dry_run: bool = False) -> Tuple[bool, bool]:
    """This view caught up. Returns (was_open, none_left): whether it was one of
    the views holding the workbook thread open, and whether any still are."""
    views = _load_open(view_label)
    was_open = source_key in views
    views.pop(source_key, None)
    cutoff = today - dt.timedelta(days=_OPEN_VIEW_TTL_DAYS)
    for k, seen in list(views.items()):
        try:
            if dt.date.fromisoformat(seen) < cutoff:
                views.pop(k)
        except Exception:  # noqa: BLE001 — an unreadable entry holds nothing
            views.pop(k)
    if was_open and not dry_run:
        _save_open(view_label, views)
    return was_open, not views


def _note_workbook(view_label: str, today: dt.date, reports) -> None:
    """Keep the workbook's day state beside the per-view ones, so incident_triage
    — which finds a thread's state file by the slug in its key — reads the
    reports that hit ANY of the workbook's views."""
    wb = _workbook(view_label)
    if not wb:
        return
    key = wb + " workbook"
    st = _load_state(key, today)
    merged = list(st.get("reports") or [])
    for r in reports or []:
        if r and r not in merged:
            merged.append(r)
    _save_state(key, today, dict(st, alerted=True, reports=merged,
                                 view=wb))


def _say(msg: str) -> None:
    """print() that cannot take an alert down with it.

    Every print in this module sits INSIDE a blanket `except Exception`, and the
    lines carry "⚠" and the label's "→". On a Windows cp1252 console that raises
    UnicodeEncodeError, the except swallows it, and the message that could not be
    printed silently ate the `alert_stale()` call that came AFTER it: verdict
    "stale", `alerted=False`, no thread, no sound at all. Found 2026-08-24 —
    it is why three of this module's own tests fail on Windows and pass under
    PYTHONIOENCODING=utf-8. Reports run on the mini, so nothing in production was
    ever silenced; a `lucy rerun` from Eve's laptop was.

    Falls back to whatever the console CAN encode. Never raises."""
    try:
        print(msg, flush=True)
        return
    except UnicodeEncodeError:
        pass
    except Exception:  # noqa: BLE001
        return
    try:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(msg.encode(enc, "replace").decode(enc, "replace"), flush=True)
    except Exception:  # noqa: BLE001
        pass


# --- LATE IS NOT AN ALERT BEFORE 6 AM ----------------------------------------
# Megan 2026-12-31: "maybe we try at 4 and then every hour and alert at 6am if
# still delayed?" The 4am run reads Tableau before it has normally loaded, and
# the same workbook posted at 4:01 on four of the last five mornings of
# December and caught up by itself each time.
#
# Only the POST waits. The state file says `alerted` straight away, because the
# email gates read it to keep a late email from going out. What is owed is kept
# in `held_alert`; a pull that comes back current drops it (clear_stale), and
# shared/tableau_recheck pulls again at 5 and 6 and posts what is still behind.
ALERT_FROM_HOUR = 6     # Central


def _ct_now() -> dt.datetime:
    from automations.shared.weekend_release import CENTRAL
    return dt.datetime.now(CENTRAL).replace(tzinfo=None)


def before_alert_hour(today: dt.date) -> bool:
    try:
        now = _ct_now()
    except Exception:  # noqa: BLE001 -- can't tell the time: post now
        return False
    return now.date() == today and now.hour < ALERT_FROM_HOUR


def held_alerts(today: dt.date) -> List[dict]:
    """Alerts owed for `today` that are waiting for ALERT_FROM_HOUR."""
    out = []
    for p in sorted(STATE_DIR.glob("*-{}.json".format(today.isoformat()))):
        try:
            h = json.loads(p.read_text("utf-8")).get("held_alert")
        except Exception:  # noqa: BLE001
            continue
        if h:
            out.append(h)
    return out


def _drop_held(source_key: str, today: dt.date) -> bool:
    """This source is current again before its alert was due: say nothing."""
    dropped = False
    for key in (source_key, "{} frozen".format(source_key)):
        state = _load_state(key, today)
        if state.pop("held_alert", None):
            state["caught_up_quietly"] = _ct_now().strftime("%H:%M")
            _save_state(key, today, state)
            _note_used_old(source_key, state, today)
            dropped = True
    return dropped


# --- CAUGHT UP QUIETLY, BUT A REPORT ALREADY USED THE OLD NUMBERS ------------
# Megan 2026-12-31: "we want to make sure we would still have this so it can be
# updated". The late alert used to name every report that had pulled the old
# numbers; dropping it must not drop that. So each such report is kept here
# until it pulls that source again itself, and is named at ALERT_FROM_HOUR.
# One file a day, named so the email gates' "*-<day>.json" glob skips it.
RECHECK_ENV = "TABLEAU_RECHECK"     # the re-check's own pulls update no report
# Pull to see whether the data is in; they deliver nothing themselves.
NOT_REPORTS = ("unknown-report", "day_orchestrator", "shared")
# Refresh themselves once the source is current (fiber_zip_catchup, every 30
# min from 6:00), so they get until this hour before anyone is told.
SELF_UPDATING = {"fiber_zip_penetration": 7}


def _used_old_path(today: dt.date) -> Path:
    return STATE_DIR / "usedold.{}.json".format(today.isoformat())


def _load_used_old(today: dt.date) -> dict:
    try:
        return json.loads(_used_old_path(today).read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_used_old(today: dt.date, d: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _used_old_path(today).write_text(json.dumps(d, indent=1), encoding="utf-8")


def _note_used_old(source_key: str, state: dict, today: dt.date) -> None:
    held = {str(r) for r in state.get("held") or []}
    d = _load_used_old(today)
    for r in state.get("reports") or []:
        if r and r not in NOT_REPORTS and r not in held:
            d.setdefault(r, {"views": {}})["views"][source_key] = (
                state.get("view") or source_key)
    if d:
        _save_used_old(today, d)


def _old_numbers_key(report: str) -> str:
    return "old-tableau-numbers-{}".format(_slug(report))


def _report_refreshed(source_key: str, today: dt.date) -> None:
    """The running report just pulled this source CURRENT, so it is no longer
    sitting on the old numbers. Its post closes with its last old source."""
    if os.environ.get(RECHECK_ENV):
        return
    d = _load_used_old(today)
    report = _current_report()
    row = d.get(report)
    if not row or source_key not in row["views"]:
        return
    row["views"].pop(source_key)
    if not row["views"]:
        d.pop(report)
    _save_used_old(today, d)
    if not row["views"] and row.get("posted"):
        from automations.shared import incident_thread as it
        it.resolve_if_open(_old_numbers_key(report),
                           what="*{}* ran again on current numbers".format(report))


def used_old_due(today: dt.date) -> Dict[str, dict]:
    """Reports to name now: {report: row}. Not before the alert hour."""
    if before_alert_hour(today):
        return {}
    hour = _ct_now().hour
    return {r: row for r, row in _load_used_old(today).items()
            if not row.get("posted") and hour >= SELF_UPDATING.get(r, 0)}


def post_used_old(today: dt.date) -> int:
    """One post per report that went out on old numbers and hasn't pulled the
    current ones since. Returns how many posted; a failed one stays owed."""
    n = 0
    for report, row in sorted(used_old_due(today).items()):
        try:
            from automations.shared import incident_thread as it
            views = sorted(set(row["views"].values()))
            posted = it.open_or_followup(
                key=_old_numbers_key(report),
                title="⚠️ *{}* used old Tableau numbers this morning".format(
                    report),
                body=["Tableau was late when it ran and has caught up since, "
                      "but what it already filled or sent still has the old "
                      "numbers.", "",
                      "*Late at the time:*"] + ["• " + v for v in views] + [
                      "", "*To update it:* `lucy rerun {}`. If it posts or "
                      "emails, that sends again.".format(report)],
                subjects=views, day=today, label="*{}*".format(report),
                needs_human=True)
            if not posted:
                continue            # Slack didn't take it: still owed
            d = _load_used_old(today)
            if report in d:
                d[report]["posted"] = True
                _save_used_old(today, d)
            n += 1
        except Exception as e:  # noqa: BLE001
            _say("  could not post the old-numbers note for {}: {}: {}".format(
                report, type(e).__name__, str(e)[:160]))
    return n


def post_held(today: dt.date) -> int:
    """Post every alert still owed. Returns how many went out. An alert whose
    post fails stays owed, so the next pass tries it again."""
    if before_alert_hour(today):
        return 0
    n = 0
    for h in held_alerts(today):
        reports = list(h.get("reports") or [])
        rep = reports[0] if reports else ""
        if h.get("kind") == "frozen":
            n += bool(alert_frozen(h["source_key"], h["view"], h["days_same"],
                                   today, rep))
        else:
            n += bool(alert_stale(
                h["source_key"], h["view"],
                dt.date.fromisoformat(h["newest"]) if h.get("newest") else None,
                dt.date.fromisoformat(h["needs"]), today, rep,
                detail=h.get("detail") or ""))
    return n


def alert_stale(source_key: str, view_label: str, newest: Optional[dt.date],
                needs: dt.date, today: dt.date, report: str,
                detail: str = "", pull: Optional[dict] = None) -> bool:
    """Fire (or extend) today's ONE alert for this stale source.

    `pull` = {"url", "sheet"} of the export, so it can be pulled again before
    the alert is due (see ALERT_FROM_HOUR).

    Returns True if a message went out, False if today's alert already exists
    and this report was already on it. Never raises."""
    try:
        state = _load_state(source_key, today)
        reports = list(state.get("reports") or [])
        first_time = not state.get("alerted") or bool(state.get("held_alert"))
        if report and report not in reports:
            reports.append(report)
        _mark_open(source_key, view_label, today)
        _note_workbook(view_label, today, reports)
        if first_time and before_alert_hour(today):
            old = state.get("held_alert") or {}
            state.update({
                "alerted": True, "reports": reports,
                "newest": newest.isoformat() if newest else None,
                "view": view_label,
                "held_alert": {
                    "kind": "stale", "source_key": source_key,
                    "view": view_label, "needs": needs.isoformat(),
                    "newest": newest.isoformat() if newest else None,
                    "detail": detail or old.get("detail") or "",
                    "reports": reports, "pull": pull or old.get("pull")}})
            _save_state(source_key, today, state)
            _say("  [freshness] {} is late -- checking again until {} AM "
                 "before alerting".format(view_label, ALERT_FROM_HOUR))
            return False
        if not first_time:
            # ONE message per stale source per day. Every later report that hits
            # the same frozen view is recorded in the state file but stays quiet:
            # the org-wide feeds are pulled by ~20 offices apiece, and appending
            # a thread reply per office would bury the one line that matters
            # under twenty that say the same thing. The source is the
            # actionable fact; who tripped over it is forensics, and it's on
            # disk in output/tableau_freshness/ when someone wants it.
            _save_state(source_key, today, dict(state, reports=reports))
            return False

        behind = (today - newest).days if newest else None
        if newest:
            how = "newest data is {} — {} day(s) behind {}, needs {}".format(
                newest, behind, today, needs)
        else:
            how = "no usable dates in the export at all (needs {})".format(needs)
        line = "{} — {}".format(view_label, how)
        if detail:
            line += " · {}".format(detail)
        if reports:
            line += " · hit by: {}".format(", ".join(sorted(reports)))

        from automations.shared import section_drop_alert as sda
        # report_id is the SOURCE, not the report: fifty offices pulling one
        # frozen view is one problem with one thread, and the reports that hit
        # it ride inside the line. Every view of one workbook shares that thread
        # — see _incident_id.
        _rid = _incident_id(source_key, view_label)
        sda.alert(report_id=_rid, failed=[line], kind="stale_source", day=today,
                  remediation=_already_sent_remediation(reports, _rid),
                  subjects=["{} (newest {})".format(
                      _short_view(view_label),
                      newest.isoformat() if newest else "none")])
        state.update({"alerted": True, "reports": reports,
                      "newest": newest.isoformat() if newest else None,
                      "view": view_label})
        state.pop("held_alert", None)
        _save_state(source_key, today, state)
        return True
    except Exception:  # noqa: BLE001 — an alert must never sink a run
        return False


def clear_stale(source_key: str, view_label: str, newest: Optional[dt.date],
                today: dt.date, *, dry_run: bool = False) -> bool:
    """This source is serving current data again → close the thread it left open.

    WHY THIS EXISTS (Megan 2026-08-26, "fix it"). `alert_stale` opened an
    incident and NOTHING ever closed one. The state file it writes is per-DAY, so
    a source that is still behind tomorrow correctly re-alerts — but a source
    that CATCHES UP just leaves yesterday's thread sitting open forever. That is
    precisely the "which of these is still real?" pile the incident threads were
    built to prevent, and it is what left
    drop-tableau-stale-atttracker2-1-d2d-fiberleadperformance-office-new-fiber-lead
    open from 08-25 07:30 with nobody able to say whether it still mattered.

    Cheap when there is nothing to close: resolve_report checks a local index
    first and throttles the cross-machine channel scan. Best-effort throughout —
    a report whose data is FINE must never fail because the all-clear didn't
    post."""
    try:
        if not dry_run:
            _drop_held(source_key, today)
            _report_refreshed(source_key, today)
        from automations.shared import incident_thread as _inc
        note = (("Serving current data again — newest is now {}.".format(
                     newest.isoformat()) if newest else
                 "Moving again — its contents changed on this pull.")
                + " The pulls that hit it while it was behind understated "
                  "reality; anything built on them is worth re-reading.")
        # The per-VIEW id first: threads opened before alerts were grouped by
        # workbook (2026-10-25) still close the way they always did.
        closed = bool(_inc.resolve_report(
            "tableau-stale-{}".format(_slug(source_key)),
            what="*{}*".format(view_label), note=note,
            day=today, dry_run=dry_run))
        wb = _workbook(view_label)
        if not wb:
            return closed
        # The WORKBOOK thread speaks for every view of it, so one view catching
        # up closes it only if that view was behind and none other still is.
        was_open, none_left = _close_view(source_key, view_label, today,
                                          dry_run=dry_run)
        if not (was_open and none_left):
            return closed
        return bool(_inc.resolve_report(
            _incident_id(source_key, view_label),
            what="*{}*".format(wb), note=note,
            day=today, dry_run=dry_run)) or closed
    except Exception:  # noqa: BLE001 — an all-clear must never sink a good run
        return False


# --- a pull that judges ITSELF -----------------------------------------------
# Some exports can't be judged here at all: the org board's BOX crosstab has
# its days as COLUMN headers ("Mon (10-19)"), no event-date column, so
# check_export calls it "unknown" and only the 3-day frozen bar ever fires. The
# caller knows the newest day it parsed, so it reports it through these two.
# The board emails' gate (board_emails.auto_send.stale_sources) reads the same
# state file and follows the late-Tableau rule for it (2026-10-25: the Org
# board email for 10/24 was HELD for a Box extract that stopped at Thu 10/22).
def _workbook_alerted(view_label: str, today: dt.date) -> bool:
    wb = _workbook(view_label)
    return bool(wb) and bool(_load_state(wb + " workbook", today).get("alerted"))


def record_stale(source_key: str, view_label: str, newest: Optional[dt.date],
                 needs: dt.date, today: dt.date, report: str,
                 section: str = "", detail: str = "") -> bool:
    """A caller-judged source is behind: write today's state for it.

    Posts through alert_stale only when nothing about this source's WORKBOOK
    was posted today — a Box extract that stopped already has its workbook
    thread (Order Log, the frozen bar, …), and the same fact twice is noise.
    Either way the state file carries `alerted`, `reports`, `newest` and
    `section`, which is what the email gates read. True if a message went out.
    Never raises."""
    try:
        state = _load_state(source_key, today)
        posted = False
        # Before the alert hour each view is held on its own: the workbook's
        # other view may catch up, and then nothing would speak for this one.
        if not state.get("alerted") and (before_alert_hour(today)
                                         or not _workbook_alerted(view_label,
                                                                  today)):
            posted = alert_stale(source_key, view_label, newest, needs, today,
                                 report, detail=detail)
            state = _load_state(source_key, today)
        reports = list(state.get("reports") or [])
        if report and report not in reports:
            reports.append(report)
        if not posted:
            _mark_open(source_key, view_label, today)
        state.update({"alerted": True, "reports": reports,
                      "newest": newest.isoformat() if newest else None,
                      "needs": needs.isoformat(), "view": view_label,
                      "section": section})
        state.pop("caught_up", None)
        _save_state(source_key, today, state)
        return posted
    except Exception:  # noqa: BLE001 — an alert must never sink a run
        return False


def record_caught_up(source_key: str, view_label: str,
                     newest: Optional[dt.date], today: dt.date) -> bool:
    """A caller-judged source is current again: release what record_stale set.

    Flips today's state to not-alerted (so the email gates stop waiting) and
    closes the thread the way check_export does for a dated source. True if
    there was something to release. Never raises."""
    try:
        state = _load_state(source_key, today)
        if not state.get("alerted"):
            return False
        mine = [str(r) for r in state.get("reports") or []]
        state.update({"alerted": False,
                      "caught_up": newest.isoformat() if newest else None})
        _save_state(source_key, today, state)
        # alert_stale also listed these reports on the WORKBOOK's day state;
        # leave them there only if another of today's alerts still names them.
        wb = _workbook(view_label)
        if wb and mine:
            key = wb + " workbook"
            own = {_state_path(key, today).name, _state_path(source_key,
                                                             today).name}
            still = set()
            for p in STATE_DIR.glob("*-{}.json".format(today.isoformat())):
                if p.name in own:
                    continue
                try:
                    st = json.loads(p.read_text("utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                if st.get("alerted") and _workbook(str(st.get("view") or "")) == wb:
                    still.update(str(r) for r in st.get("reports") or [])
            wst = _load_state(key, today)
            if wst:
                wst["reports"] = [r for r in wst.get("reports") or []
                                  if r not in mine or r in still]
                _save_state(key, today, wst)
        clear_stale(source_key, view_label, newest, today)
        return True
    except Exception:  # noqa: BLE001
        return False


def alert_unconfirmed_filter(source_key: str, view_label: str,
                             problems: Sequence[str], today: dt.date,
                             report: str = "") -> bool:
    """One daily alert when a view's pinning filters can't be CONFIRMED released.

    Sibling of alert_stale, sharing its dedupe and its thread: a pinned filter is
    the usual CAUSE of a stale export, so the two belong in one conversation
    rather than as two unrelated posts about the same morning. Called by
    box_order_log.window.confirm_release; any other view that learns to release
    its own pins can call this the same way."""
    try:
        state = _load_state(source_key, today)
        reports = list(state.get("reports") or [])
        if report and report not in reports:
            reports.append(report)
        if state.get("alerted"):
            _save_state(source_key, today, dict(state, reports=reports))
            return False
        line = ("{} — could not confirm the view is unpinned: {}. Any export "
                "taken now may be silently capped.".format(
                    view_label, " · ".join(problems)))
        if reports:
            line += " · hit by: {}".format(", ".join(sorted(reports)))
        from automations.shared import section_drop_alert as sda
        sda.alert(report_id="tableau-stale-{}".format(_slug(source_key)),
                  failed=[line], kind="capped", day=today)
        _save_state(source_key, today,
                    {"alerted": True, "reports": reports, "view": view_label,
                     "kind": "unconfirmed-filter"})
        return True
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------
# the dateless case: a feed that stopped CHANGING
# --------------------------------------------------------------------------
# 88% of this repo's exports (246 of 279, measured 2026-08-17) carry no
# row-level event date at all — they're aggregate crosstabs: churn rates, rep
# counts, "This Week" rollups, Monday..Sunday pivots. The date gate above can't
# judge those, which left the majority of our Tableau surface with no staleness
# cover whatsoever. A frozen feed behind one of them looks exactly like a quiet
# week (Megan 2026-08-18: "fix it").
#
# So for those we watch a different signal: the export's CONTENT. Fingerprint
# each pull; if a source returns byte-identical numbers several days running,
# the feed behind it has stopped moving.
#
# THE FALSE-ALARM PROBLEM, AND THE SELF-CALIBRATION THAT SOLVES IT
# Plenty of views are legitimately static — a roster, an office mapping, a
# weekly board read on a Wednesday. "Unchanged for 3 days" would cry wolf about
# every one of them, daily, and this alert would be muted inside a week.
#
# So a source has to EARN the right to be judged: we only call it frozen if its
# own history shows it changing at least twice before. A roster that never moves
# never establishes a cadence and is never alerted on — we simply have no
# evidence it should be moving. A daily feed proves it moves, then stops, and
# that stop is exactly what we want to hear about. No per-source config, no
# allow-list to maintain: each source teaches us its own normal.

FINGERPRINT_DAYS = 14          # history kept per source
FROZEN_AFTER_DAYS = 3          # identical this many days running -> suspicious
_MIN_DISTINCT_TO_JUDGE = 2     # ...but only if it has ever changed


# --- Sources that are WEEKLY by nature ---------------------------------------
# The daily default judges a weekly feed as stale on every day but one. Direct
# Deposit is the case that proved it (Eve 2026-08-19): DD is paid per week —
# `cl.DD Week` is the Sat/Sun deposit pair, the view only ever serves the week
# that just ended, and so the newest date in the export IS that Sunday from the
# moment it lands. Judged at 1 day behind it reads "stale" every Tuesday through
# Saturday for data that is exactly as fresh as it will ever be. Two threads in
# two days came from that and both were false:
#   8/18  DDDETAILORG → ORG DD Detail, newest 8/09, "9 days behind"  (harvest)
#   8/19  DDDETAIL    → ICD dd Detail, newest 8/16, "3 days behind"  (vantura_payroll)
# day_orchestrator's own dd_week readiness probe already refuses to use the
# generic day-coverage rule on this source for exactly this reason ("DD is
# weekly … we compare the extract's newest DD week against the week that just
# ended") — this is that same reasoning, moved to where the alert fires.
#
# Matched on the lowercased view label, so one entry covers every sheet of the
# workbook and both the ICD and ORG cuts.
WEEKLY_SOURCE_MARKERS = (
    "directdepositicdviewversion2_0",
    # LeadPenetrationOverview (NDS-SNRES-ATT-OOFWorkbook) — the same shape, found
    # 2026-08-24 when it opened its first thread ("newest 2026-08-22, needs
    # 2026-08-23"). Its ONLY caller is alphalete_org_report/opt_nds, which the
    # scheduler runs on Mondays alone (`alphalete_org_focus`, cadence.weekdays
    # [0]), against the view's THISWEEK cut — so on the one day a year's worth of
    # pulls ever happen, the newest row is the SATURDAY that closed the week, two
    # days back, every time. Confirmed on two Mondays eight weeks apart from the
    # exports themselves: 2026-06-29 → newest 6/27 (Sat), 2026-08-24 → newest
    # 8/22 (Sat). The daily bar is one this source cannot clear on any day it is
    # pulled, so it would have posted a thread every Monday forever.
    # The judged column is "Date of Last  Sale in Zip" (last sale per zip, the
    # export's only date header) — a per-zip metric, not a pull stamp, so
    # the weekly bar still watches it move.
    "leadpenetrationoverview",
    # NETSUITE SECURITY LEDGER SFDC → SFDC Total Balance: one balance per ICD,
    # no date column, so only the content check watches it. A balance moves only
    # when NetSuite posts a transaction, and those post a few times a week at
    # best — Carlos's own rows show 8- and 16-day gaps (9/23 → 10/1, 7/12 →
    # 7/28). Thread `drop-tableau-stale-overridesicdview-netsuitesecurity…`,
    # 2026-10-05 ("IDENTICAL data 3 days running": Sat/Sun/Mon after a Thursday
    # posting) while the balance that went out ($44,368.71) matched the 10/1
    # transfer to the cent. ⚠ Name the SHEET: Transaction Details carries a
    # Date column and keeps the daily bar.
    "netsuitesecurityledgersfdc → sfdc total balance",
)
# A weekly feed still has to move. `needs` becomes the Sunday BEFORE the one
# that just ended, so ONE missed week is still loud: the deposits post mid-week
# (the DD bulletin's own probe holds until Thursday 09:30 for them), which is
# why the bar is a full week back and not the current Sunday.
WEEKLY_FROZEN_AFTER_DAYS = 9   # byte-identical for a week is normal here


def is_weekly_source(label: str) -> bool:
    """Is this view a weekly feed, where days-behind is the wrong yardstick?"""
    low = (label or "").lower()
    return any(m in low for m in WEEKLY_SOURCE_MARKERS)


def weekly_needs(today: dt.date) -> dt.date:
    """Oldest newest-date a healthy weekly source may carry: the Sunday before
    the one that just ended (i.e. one whole week of posting lag is fine)."""
    last_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    return last_sunday - dt.timedelta(days=7)


# --- Sources that land a day LATER than the daily bar assumes -----------------
# NOT weekly. These are daily feeds that simply have not loaded yesterday yet at
# the hour their one caller pulls them. Loosening the bar by a day for a NAMED
# view keeps the source under a daily-shaped watch — a real freeze still shouts
# on the next pull — instead of the week-wide blindness of WEEKLY_SOURCE_MARKERS.
#
# AUTOMATIONPULL-NICHURNVIEW (ATTTRACKER2_1-D2D/FiberLeadPerformance), first
# thread 2026-08-24: "newest 2026-08-22, needs 2026-08-23". Its only caller is
# recruiting_report/opt_phase — the weekly ATT Focus run (att_focus_raf,
# cadence.weekdays [0]) — which pulls it Monday morning, and at that hour the
# feed's newest row is the SATURDAY that closed the week, with Sunday not loaded
# at all. Measured from the exports on disk:
#   Mon 2026-08-17 09:25  newest 8/15 (Sat), ZERO rows dated 8/16   -> 2 days
#   Mon 2026-08-24        newest 8/22 (Sat), the alert itself       -> 2 days
#   Tue 2026-05-26 15:20  newest 5/25 (Mon), Sunday 5/24 present    -> 1 day
# The count per date peaks on the newest day (204 zips on Sat 8/15, 255 on Mon
# 5/25) and falls off going back, which is the shape of a "last sale per zip"
# max — so the Saturday IS the end of the loaded data, not a straggler.
#
# Scoped to the CUSTOM VIEW, not the workbook: int_wow_penetration pulls the
# same worksheet through the workbook's DEFAULT view on Tuesdays. It still owes
# the daily bar and is deliberately NOT listed below — but the reason has
# changed, so read this before adding it (Eve 2026-09-08).
#
# It DID open its own thread, three Tuesdays running:
#   Tue 8/25 07:30  newest Sat 8/22, its WE closed Sun 8/23  -> short its Sunday
#   Tue 9/01 09:10  newest Sun 8/30, its WE closed Sun 8/30  -> complete
#   Tue 9/08 08:08  newest Sat 9/05, its WE closed Sun 9/06  -> short its Sunday
# So the old note here ("carries yesterday") was simply wrong about the hour:
# at ~08:00 CT this view has not loaded the weekend, and on two of those three
# Tuesdays the day it was missing was the report's OWN weekending Sunday. The
# alert was telling the truth; loosening the bar would have hidden a WE column
# being written a day short.
#
# The feed loads LATE, not never. Same view, same day, measured:
#   Tue 2026-09-08 08:08  newest 2026-09-05 (Sat)
#   Tue 2026-09-08 13:21  newest 2026-09-07 (Mon)   read-only re-pull
#   Tue 2026-05-26 15:20  newest 2026-05-25 (Mon)   the one older sample
# Fixed where the problem is — the pull hour, not the yardstick:
# schedule_config int_wow_penetration now carries cadence.not_before 13:30.
#
# Worth saying plainly: the Monday pull is not short of anything it needs. The
# Focus week is Sun-Sat, so a Monday run reporting the week that ended Saturday
# has every day of that week. The Sunday it is missing belongs to the week that
# just started. Nothing built on this pull understated anything.
# The judged column is "Date of Last  Sale in Zip" (last sale per zip, the
# export's only date header) — a metric, not a pull stamp, so the looser bar
# still watches it move.
#
# JEAllRetailersSalesSummarybyLocation (JustEnergyRTL-SalesStaffingProductivity
# Workbook), thread `drop-tableau-stale-justenergyrtl-…-jeallretaile` the same
# day: "newest 2026-08-22, needs 2026-08-23". Same shape, and the repo already
# knew — org_sales_board/sources.py carries a whole staleness guard for it ("at
# a week's start JE runs a day behind") and icd_sales_board/campaigns.py says it
# outright ("Runs a day behind (Sunday posts Monday)"). This gate was the one
# place that did not. Its only caller of this sheet is
# alphalete_org_report/opt_je, inside the Monday-only alphalete_org_focus run.
#
# Unlike the BOX log below, JE's Sunday is REAL and it is big. Read off the view
# week by week on 2026-08-24, org-wide, rows and sales on the Sunday:
#   WE 7/12  98 / 776    WE 7/19  93 / 724    WE 7/26 100 / 728
#   WE 8/02  97 / 822    WE 8/09  99 / 988    WE 8/16  94 / 842
#   WE 8/23  — no Sunday rows at all, the week stops at Sat 8/22
# Six full Mon..Sun weeks and then a week that ends on Saturday: the Sunday is
# not missing, it has not posted yet. So this is a lag, not a quiet day.
#
# The judged column is the day itself ("Date"), so the looser bar still watches
# the feed move day to day. The extra day applies every day, not only Mondays —
# bounded here because opt_je is this sheet's only caller and runs Mondays only,
# so no other day is ever judged.
#
# SUPERSEDED 2026-09-21 for JE: the "+1 day" bar still alerted on a Monday
# when the one ICD opt_je pulls simply didn't sell Saturday. That view now sits
# under ONE_OWNER_MARKERS instead (never date-judged); the history above is
# kept because the org-wide JE views really do lag a day.
#
# BOX DropsTracker is SPARSE, not late (2026-12-10). The 10/05 read (825 drops,
# ~2.5 a weekday) made "yesterday's drop" a fair bar. The Drops Pull export on
# Lucy 2 now holds 35 drops, Dropped Date 10/02..12/04 — under one a weekday —
# and the gaps are the data: 11/19 -> 11/24, 11/25 -> 12/02, 12/04 -> (12/10).
# Every gap opened `drop-tableau-stale-b2bboxenergytracker-workbook`, rolled
# over unfixed 11/27 through 12/10, while the drop count it feeds
# (org_campaign_metrics) was a true 0 for Ryan and Roshan. Counted in BUSINESS
# days (it is also WEEKDAY_ONLY): a full Mon-Fri week with no drop still shouts.
LAGGY_SOURCE_DAYS = {
    "automationpull-nichurnview": 2,
    "dropstracker": 5,
}


def source_max_days(label: str) -> Optional[int]:
    """Days-behind bar for a source that is legitimately laggier than the daily
    default, or None to keep the default."""
    low = (label or "").lower()
    for marker, days in LAGGY_SOURCE_DAYS.items():
        if marker in low:
            return days
    return None


# --- Sources whose data never lands on a SUNDAY ------------------------------
# A third shape, smaller than both of the above. Not weekly, and not late: the
# feed is daily and perfectly current, it just has no Sunday rows to be current
# WITH. The daily bar asks Monday for yesterday, yesterday is a day this source
# can never have, and the thread opens every Monday forever.
#
# The BOX energy order log is the case that proved it (Eve 2026-08-24, thread
# `drop-tableau-stale-b2bboxenergytracker-boxorderlog-carlosorderlog-order-log`,
# "newest 2026-08-22, needs 2026-08-23"). It sells energy contracts TO
# BUSINESSES, and businesses are shut on Sunday. Counted off the merged
# high-water tabs of three separate BOX offices, which only ever move forward
# (sheet.newest_sale_date's "Lucy Box Data"):
#
#   Sundays, Carlos (the CarlosOrderLog cut that alerted):
#     7/19  0    7/26  0    8/02  0    8/09  0    8/16  1    8/23  0
#   Saturdays, same weeks, for scale:  3, 3, 6, 6, 7
#
# So Monday's newest is Saturday's on roughly five Mondays out of six.
#
# NOT a capped pull — the failure this module was built for looks nothing like
# it. A re-pinned `Contract ID` list caps the export at a stale snapshot of IDs,
# which guts every office at once and leaves a cliff (2026-08-13: a whole week
# of Roshan's real sales simply absent). Here all three offices ran normal daily
# volume right up to the edge — Carlos 11 on Fri 8/21, his strongest Friday of
# the window, and 7 on Sat 8/22; Roshan 28 and 22. Full volume into Saturday and
# nothing on Sunday is a closed weekend, not a cap.
#
# Matched on the lowercased view label, so one entry covers the whole workbook:
# Carlos's CarlosOrderLog cut, the org-wide base view the per-owner emails pull,
# and the ALLEXPORDERLOG team view behind per_office.
SUNDAY_QUIET_MARKERS = (
    "b2bboxenergytracker",
)


def is_sunday_quiet_source(label: str) -> bool:
    """Does this view's feed simply have no Sunday rows to be behind on?"""
    low = (label or "").lower()
    return any(m in low for m in SUNDAY_QUIET_MARKERS)


# Same shape one day wider: a feed with no SATURDAY rows either. The BOX
# DropsTracker ("Dropped Date") is the supplier's drop processing, and that only
# runs Mon-Fri. Read off the view on 2026-10-05 (Eve, thread
# `drop-tableau-stale-b2bboxenergytracker-dropstracker-drops-pull`, "newest
# 2026-10-02, needs 2026-10-03"): 825 rows back to 2025-06-23, by weekday
#   Sun 0   Mon 152   Tue 186   Wed 174   Thu 149   Fri 164   Sat 0
# while the footer said "Latest Sales Data Update: 10/4/2026" — current, with
# nothing to be current with. So Monday asks for Friday here. Name the VIEW: the
# rest of the workbook does sell on Saturday.
#
# NETSUITE SECURITY LEDGER SFDC → Transaction Details is the same shape: NetSuite
# posts Mon-Fri. Read off the view on 2026-10-11 (thread `drop-tableau-stale-
# overridesicdview-netsuitesecurityledgersfdc-transaction-deta`, Sunday, "newest
# 2026-10-08, needs 2026-10-10"): 6,266 rows back to 2022-10-31, Sat 41 in four
# years, and since 9/06 not one weekend row — every weekday 8/31-10/09 has rows.
# The daily bar asked Sunday for SATURDAY, a day this ledger never carries. Fri
# is still owed. (Lucy 2's "newest 10/08" was NOT a late load: that login is
# Carlos's and sees only his rows — carlos_security_ledger now skips the judge
# for its own pull.) Name the SHEET — SFDC Total Balance sits under
# WEEKLY_SOURCE_MARKERS instead.
WEEKDAY_ONLY_MARKERS = (
    "dropstracker",
    "netsuitesecurityledgersfdc → transaction details",
)


def is_weekday_only_source(label: str) -> bool:
    """Does this view's feed have no Saturday OR Sunday rows to be behind on?"""
    low = (label or "").lower()
    return any(m in low for m in WEEKDAY_ONLY_MARKERS)


def business_needs(today: dt.date,
                   max_days_behind: int = DEFAULT_MAX_DAYS_BEHIND,
                   skip_saturday: bool = False) -> dt.date:
    """`max_days_behind` days back, counting only days this source can carry.

    Sundays are skipped, so the bar moves by exactly one day and only on
    Mondays: Monday asks for Saturday instead of Sunday, and Tuesday through
    Saturday are untouched — a feed that freezes mid-week is still caught on
    the next morning's pull, exactly as before.

    The one thing this gives up is deliberate: a freeze starting right after
    Saturday's data lands is heard Tuesday instead of Monday. Saturday-newest on
    a Monday is genuinely indistinguishable from a closed Sunday, and the guard
    that decides delivery (box_order_log.window.should_block_send, 4 days) is
    untouched either way."""
    d = today
    left = max(0, max_days_behind)
    while left > 0:
        d -= dt.timedelta(days=1)
        if d.weekday() != 6 and not (skip_saturday and d.weekday() == 5):
            left -= 1                               # 5 = Sat, 6 = Sun
    return d


# --- Views the CALLER pins to a week that already closed ---------------------
# The fourth shape, and the only one that belongs to the FROZEN bar rather than
# the days-behind one. The view itself is daily, ordinary and correct. What
# makes it sit still is the pull: due_diligence walks the last C.WEEKS closing
# Sundays and pulls DDfullyEXP once per week, with the week in the QUERY STRING
# (`?Sale Date Week Ending (mon-sun)=YYYY-MM-DD`, opt_phase._week_url). Every
# one of those weeks is finished, so every one of those exports is finished too.
#
# `_view_label` strips the query string on purpose — a person opening the view
# should get a path they can paste, not a filter. So all eight of the day's
# pulls collapse into ONE history key and the day's fingerprint is whichever
# week the loop ended on. That content changes exactly once a week, when the
# eight-week window rolls on Sunday, and is byte-identical for the six days
# after it. FROZEN_AFTER_DAYS = 3 turns that into a thread every day from
# Tuesday to Saturday (Eve 2026-08-25 and again 8/26: "IDENTICAL data 3 days
# running", then 4 — counted from Sunday 8/23, the roll).
#
# ⚠ The marker names the VIEW, never the workbook. PRODUCTSALESSUMMARY4WK is
# pulled UNFILTERED by ~8 other reports, and a real freeze there has to shout.
WEEK_PINNED_MARKERS = (
    "ddfullyexp",
)


# --- Views only ever pulled filtered to ONE owner ----------------------------
# The fifth shape, and the only one where the date column cannot speak for the
# feed at all. A crosstab lists only the days that owner sold, so its newest
# date is that owner's last sale — a small ICD's quiet weekend reads exactly
# like a frozen feed.
#
# JEAllRetailersSalesSummarybyLocation is the case (thread
# `drop-tableau-stale-justenergyrtl-…-jeallretaile`, 2026-09-21: "newest
# 2026-09-18, needs 2026-09-19"). Its only caller, alphalete_org_report/opt_je,
# pulls it with `ICD Name=<one ICD>` in the URL. That morning the one ICD was
# Brandon Stallkamp: 2 stores, 4 sales all week, dated 9/15 and 9/18 — and the
# feed itself was fine: org_sales_board's org-wide JE pull (WeeklyMetricsbyICD,
# Lucy 1, same morning) had every day Mon 9/14..Sat 9/19, Saturday the biggest
# (27 sales across the board's 3 ICDs). It sat under LAGGY_SOURCE_DAYS before
# this, which only moved the bar a day; no bar fits a one-owner slice.
#
# Not judged, not un-watched: JE freshness is still judged org-wide every
# morning through WeeklyMetricsbyICD (content check) and org_sales_board's own
# staleness guard. ⚠ Name the VIEW, never the workbook — WeeklyMetricsbyICD
# lives in the same workbook and must keep being judged.
ONE_OWNER_MARKERS = (
    "jeallretailerssalessummarybylocation",
)


# --- Views pulled across a WINDOW of periods, last pull wins the key --------
# The sixth shape. override_bulletin/run._scan_summary pulls the ORG Override
# Summary once per retail period in a window (month+1, month, month+2, month-1,
# month+3), each with `?Period=Period YYYY-N` in the URL. `_view_label` strips
# the query string, so all of them land on ONE history key and the day's
# fingerprint is whichever period the loop ends on — a CLOSED or FUTURE period,
# never the live one. Identical every run by construction: thread
# `drop-tableau-stale-overridesicdview-orgoverridesummary-…`, 2026-09-25
# ("IDENTICAL data 4 days running") while the bulletin that morning filled
# WE 9.20.26 with fresh numbers (32 of 39 rows differ from 9.13).
#
# Not judged here, not un-watched: the bulletin gates itself —
# run.resolve_target_week HOLDS when the newest week the summary has is
# already filled, so a summary that stops rolling means NO send, not a send
# with old numbers. ⚠ Name the VIEW; other sheets of OverridesICDView (the
# NetSuite ledger) keep being judged.
#
# RafOverrideBonus ("Payout- Raf wow") is the same shape, one step worse:
# backtrack re-pulls it for each of the last 5 weeks on EVERY pass (HOLD passes
# included), so the day's fingerprint is the oldest — closed — period. Thread
# `drop-tableau-stale-resattspecialdealoverride-raf-…`, 2026-10-02 ("IDENTICAL
# data 3 days running") while that morning's bulletin carried a fresh special
# for WE 9.27.26 ($29,500 vs $36,768 on 9.20). Guarded the same way: the
# special is matched by its Processed Week header, so a feed that stops
# rolling leaves the cell BLANK ("not sourced yet" in the review), never a
# repeat of last week's number.
#
# MyOverrideSummary ("My Override Summary") is the third (2026-11-22):
# carlos_security_ledger.write_override_by_icd pulls it once per retail period
# (?Period=Period YYYY-N) in one loop, every label sharing one history key, so
# the day's fingerprint is whichever period the loop ended on. Thread
# `drop-tableau-stale-overridesicdview-workbook`, 2026-11-22 ("IDENTICAL data 3
# days running"). Only Carlos's P&L Sheet is built off it; nothing posts.
PERIOD_SCAN_MARKERS = (
    "orgoverridesummary",
    "rafoverridebonus",
    "myoverridesummary",
)


# CALENDARS, NOT FEEDS. A view whose rows are a published schedule of dates
# (pay dates, period dates) has no "newest event": its last PAST date is just
# the last payout. OverridesICDView "Dates to Remember" (Available for Payments
# / Credico Dates / Period Dates, pulled by carlos_security_ledger) read as
# "newest 10/23, 11 days behind" on 2026-11-03 -- 10/23 was the last override
# payout and the next is 11/13. Matched on the VIEW, so every sheet of it is
# skipped; the rest of OverridesICDView keeps being judged.
CALENDAR_MARKERS = (
    "datestoremember",
)


def is_calendar_source(label: str) -> bool:
    """Is this view a fixed calendar of dates rather than a data feed?"""
    low = (label or "").lower()
    return any(m in low for m in CALENDAR_MARKERS)


def is_period_scan_source(label: str) -> bool:
    """Is this view pulled once per period in a loop, so the day's fingerprint
    is a closed/future period and says nothing about the feed?"""
    low = (label or "").lower()
    return any(m in low for m in PERIOD_SCAN_MARKERS)


def is_one_owner_source(label: str) -> bool:
    """Is this view only ever pulled filtered to a single owner, so its newest
    date says nothing about whether the feed is current?"""
    low = (label or "").lower()
    return any(m in low for m in ONE_OWNER_MARKERS)


def is_week_pinned_source(label: str) -> bool:
    """Is this view pulled against a week that has already closed, so identical
    bytes day over day are the correct answer and not a dead feed?"""
    low = (label or "").lower()
    return any(m in low for m in WEEK_PINNED_MARKERS)


# --- A pull pinned to a period that has already CLOSED ------------------------
# Not the same as WEEK_PINNED_MARKERS, which names one view. This is any pull
# whose URL pins it to dates that are all in the past — and its trap is sharing
# a history key with the SAME view pulled for the current week.
#
# org_campaign_metrics pulls BoxSalesMetrics twice a run: `Selected
# Weekending=<this Sunday>` and `=<last Sunday>`. `_view_label` strips the query
# string, so both landed on one fingerprint key holding one value per day — the
# last pull's. The closed week never changes, so it read FROZEN and opened a
# thread; the current week's pull then compared against that closed week's
# bytes, read "moving", and closed the thread again. A ✅ on 10/24 and again on
# 10/25 while the whole workbook sat at 10/22 (Megan 2026-10-25).
#
# So a closed-period pull keeps its own history, judged by the weekly bar: it is
# EXPECTED to repeat until its window rolls, and only a roll that never comes is
# a frozen feed. The current-period pull keeps the plain key, and its own clean
# day-over-day history.
_ISO_IN_QUERY = re.compile(r"(?<![0-9])(\d{4}-\d{2}-\d{2})(?![0-9])")


def is_closed_period_pull(view_url: str, today: dt.date) -> bool:
    """Does this URL pin the view to dates that have all already passed?"""
    parts = (view_url or "").split("?", 1)
    if len(parts) < 2:
        return False
    from urllib.parse import unquote
    dates = []
    for m in _ISO_IN_QUERY.findall(unquote(parts[1])):
        try:
            dates.append(dt.date.fromisoformat(m))
        except ValueError:
            pass
    return bool(dates) and all(d < today for d in dates)


# --- A pull whose URL ENDS its window before the day the feed owes ------------
# A date column in such an export can't say anything about the feed: every row
# was filtered to a window that closed before `needs`, so "newest" is whatever
# later date a status column happens to carry. nds_metrics/owner_churn walks the
# ATTTRACKER2_1-D2D order log back in chunks (`Start Date=..&End Date=` 61-105
# and 106-150 days ago) for its 90-day churn buckets. Each chunk read as "newest
# 12/08, needs 12/09" (Status Date on an August order) and opened
# `drop-tableau-stale-atttracker2-1-d2d-workbook` every morning 12/04-12/10,
# while the same run's live 60-day pull read newest 12/10 (ok). A chunk whose
# status dates happened to reach `needs` CLOSED the thread instead, so it
# flapped: resolved 03:12, reopened 09:16. Only a key naming an END ("End Date",
# "Weekending", "Week Ending (mon-sun)") counts: a bare Start Date is open-ended.
# "Max Date" is the same thing on the SARA by-day view: a pull of the closed week
# read as "newest 12/13, needs 12/20" with the feed current (Eve 2026-12-24).
def pinned_window_end(view_url: str) -> Optional[dt.date]:
    """The latest END date this URL pins the view to, or None."""
    parts = (view_url or "").split("?", 1)
    if len(parts) < 2:
        return None
    from urllib.parse import unquote
    ends = []
    for pair in parts[1].split("&"):
        key, _, value = unquote(pair).partition("=")
        if "end" not in key.lower() and key.strip().lower() != "max date":
            continue
        m = _ISO_IN_QUERY.fullmatch(value.strip())
        if not m:
            continue
        try:
            ends.append(dt.date.fromisoformat(m.group(1)))
        except ValueError:
            pass
    return max(ends) if ends else None


def _fingerprint(path) -> Optional[str]:
    """A stable digest of the export's DATA (header excluded — a column rename
    isn't new data, and a stable header is what makes runs comparable)."""
    import hashlib
    try:
        header, rows = _rows(path)
        if not header and not rows:
            return None
        h = hashlib.sha1()
        h.update(str(len(rows)).encode())
        for r in rows:
            h.update("\x1f".join(r).encode("utf-8", "replace"))
            h.update(b"\x1e")
        return h.hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return None


def _history_path(source_key: str) -> Path:
    return STATE_DIR / "history-{}.json".format(_slug(source_key))


def check_unchanged(path, source_key: str, view_label: str,
                    today: dt.date, report: str = "",
                    frozen_after: int = FROZEN_AFTER_DAYS,
                    pull: Optional[dict] = None) -> Dict[str, object]:
    """Track this source's content day over day; alert when a feed that USED to
    move stops. The dateless half of the freshness story — see the block comment.

    Returns {'verdict': 'moving'|'frozen'|'learning', 'days_same', 'alerted'}.
    'learning' = not enough history, or this source has never been seen to
    change, so we decline to judge it."""
    out = {"verdict": "learning", "days_same": 0, "alerted": False}
    try:
        fp = _fingerprint(path)
        if not fp:
            return out
        p = _history_path(source_key)
        try:
            hist = json.loads(p.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            hist = {}
        entries = {k: v for k, v in (hist.get("days") or {}).items()}
        entries[today.isoformat()] = fp
        # keep the window bounded
        for k in sorted(entries)[:-FINGERPRINT_DAYS]:
            entries.pop(k, None)
        hist["days"] = entries
        hist["view"] = view_label
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(hist, indent=1), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

        days = sorted(entries)
        # how many CONSECUTIVE most-recent days share today's fingerprint
        same = 0
        for d in reversed(days):
            if entries[d] == fp:
                same += 1
            else:
                break
        out["days_same"] = same
        if len(set(entries.values())) < _MIN_DISTINCT_TO_JUDGE:
            return out              # never seen it change: not ours to judge
        if same < frozen_after:
            out["verdict"] = "moving"
            # A feed that started moving again closes its own thread, same as a
            # date-bearing source that caught up. alert_frozen files under the
            # SAME `tableau-stale-<slug>` id, so one call clears either kind.
            out["cleared"] = clear_stale(source_key, view_label, None, today)
            return out
        out["verdict"] = "frozen"
        _say("  ⚠ FROZEN FEED: {} — byte-identical for {} day(s) running, "
             "and this source normally changes. The numbers behind it have "
             "stopped moving.".format(view_label, same))
        out["alerted"] = alert_frozen(source_key, view_label, same, today,
                                      report or _current_report(), pull=pull)
        return out
    except Exception:  # noqa: BLE001
        return out


def alert_frozen(source_key: str, view_label: str, days_same: int,
                 today: dt.date, report: str = "",
                 pull: Optional[dict] = None) -> bool:
    """One daily alert for a source whose contents stopped changing."""
    try:
        key = "{} frozen".format(source_key)
        state = _load_state(key, today)
        reports = list(state.get("reports") or [])
        if report and report not in reports:
            reports.append(report)
        _mark_open(source_key, view_label, today)
        _note_workbook(view_label, today, reports)
        if state.get("alerted") and not state.get("held_alert"):
            _save_state(key, today, dict(state, reports=reports))
            return False
        if before_alert_hour(today):
            old = state.get("held_alert") or {}
            _save_state(key, today, {
                "alerted": True, "reports": reports, "view": view_label,
                "kind": "frozen",
                "held_alert": {"kind": "frozen", "source_key": source_key,
                               "view": view_label, "days_same": days_same,
                               "reports": reports,
                               "pull": pull or old.get("pull")}})
            return False
        line = ("{} — returned IDENTICAL data {} days running. This source "
                "normally changes day to day, so the feed behind it has "
                "stopped refreshing; anything built on it is repeating "
                "{}-day-old numbers.".format(view_label, days_same, days_same - 1))
        if reports:
            line += " · hit by: {}".format(", ".join(sorted(reports)))
        from automations.shared import section_drop_alert as sda
        _rid = _incident_id(source_key, view_label)
        sda.alert(report_id=_rid, failed=[line], kind="stale_source", day=today,
                  remediation=_already_sent_remediation(reports, _rid),
                  subjects=["{} (identical {} days)".format(
                      _short_view(view_label), days_same)])
        _save_state(key, today, {"alerted": True, "reports": reports,
                                 "view": view_label, "kind": "frozen"})
        return True
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------
# the gate every pull goes through
# --------------------------------------------------------------------------

def check_export(path,
                 view_url: str = "",
                 sheet: str = "",
                 report: str = "",
                 needs: Optional[dt.date] = None,
                 max_days_behind: int = DEFAULT_MAX_DAYS_BEHIND,
                 today: Optional[dt.date] = None,
                 verbose: bool = False) -> Dict[str, object]:
    """Judge a freshly-downloaded export and alert loudly if it's stale.

    Returns {'verdict', 'newest', 'needs', 'column', 'behind', 'alerted'} where
    verdict is 'fresh' | 'stale' | 'unknown'. 'unknown' means the export has no
    event-date column to judge — reported, never alerted.

    Wrapped end to end: a report whose data is fine must never fail because the
    freshness check tripped over something."""
    out = {"verdict": "unknown", "newest": None, "needs": None,
           "column": "", "behind": None, "alerted": False}
    try:
        today = today or dt.date.today()
        label = _view_label(view_url, sheet)
        if is_one_owner_source(label):
            # Its dates are ONE owner's sales days, not the feed's — nothing
            # here can say the feed is behind. See ONE_OWNER_MARKERS.
            out["column"] = "one owner's slice — not judged for feed freshness"
            if verbose:
                _say("  [freshness] {} — {}".format(label, out["column"]))
            return out
        if is_calendar_source(label):
            out["column"] = "a calendar of dates, not a feed — not judged"
            if verbose:
                _say("  [freshness] {} — {}".format(label, out["column"]))
            return out
        if is_period_scan_source(label):
            out["column"] = ("period-scan pull — the bulletin's own week gate "
                             "guards it; not judged for feed freshness")
            if verbose:
                _say("  [freshness] {} — {}".format(label, out["column"]))
            return out
        # A weekly source gets the weekly bar unless the CALLER named a date:
        # an explicit `needs` is a report saying it knows better, and this must
        # never tighten it — only loosen the daily default that never fitted.
        weekly = is_weekly_source(label)
        if needs is None and weekly:
            needs = weekly_needs(today)
        if needs is None and max_days_behind == DEFAULT_MAX_DAYS_BEHIND:
            # Same rule as the weekly bar: this only ever loosens the default
            # nobody chose. A caller that named its own bar keeps it.
            max_days_behind = source_max_days(label) or max_days_behind
        # Counted AFTER the laggy bump so the two compose: whatever the bar is,
        # it is measured over days this source can actually carry data. Only
        # ever loosens, and only ever a Monday. See SUNDAY_QUIET_MARKERS.
        weekday_only = is_weekday_only_source(label)
        sunday_quiet = is_sunday_quiet_source(label) or weekday_only
        if needs is None and sunday_quiet:
            needs = business_needs(today, max_days_behind,
                                   skip_saturday=weekday_only)
        needs = needs or (today - dt.timedelta(days=max_days_behind))
        # Deliberately does NOT touch `needs`: a week-pinned view is judged on
        # whether its CONTENT moves, and only that bar is loosened.
        week_pinned = is_week_pinned_source(label)
        out["needs"] = needs
        out["weekly"] = weekly
        out["sunday_quiet"] = sunday_quiet
        out["week_pinned"] = week_pinned
        p = Path(path)
        if not p.exists() or p.stat().st_size == 0:
            out["column"] = "missing or empty export"
            return out
        newest, col = newest_date(p, today=today)
        out["newest"], out["column"] = newest, col
        if newest is None:
            # No event date to judge — fall back to watching whether the CONTENT
            # still moves. This is the 88% of our exports (aggregate crosstabs)
            # that had no staleness cover at all until 2026-08-18.
            closed = is_closed_period_pull(view_url, today)
            out["closed_period"] = closed
            unchanged = check_unchanged(p,
                                        source_key=(label + " [closed period]"
                                                    if closed else label),
                                        view_label=label,
                                        today=today,
                                        report=report or _current_report(),
                                        frozen_after=(WEEKLY_FROZEN_AFTER_DAYS
                                                      if weekly or week_pinned
                                                      or closed
                                                      else FROZEN_AFTER_DAYS),
                                        pull={"url": view_url, "sheet": sheet})
            out["verdict"] = {"frozen": "stale"}.get(
                unchanged["verdict"], "unknown")
            out["days_same"] = unchanged["days_same"]
            out["alerted"] = unchanged["alerted"]
            if verbose:
                _say("  [freshness] {} — no date column; content {} ({} day(s) "
                     "identical)".format(label, unchanged["verdict"],
                                         unchanged["days_same"]))
            return out
        window_end = pinned_window_end(view_url)
        if window_end is not None and window_end < needs:
            # Neither opens NOR closes a thread — see pinned_window_end.
            out["closed_window"] = window_end
            out["column"] = ("window ends {} — can't hold {}; not judged for "
                             "feed freshness".format(window_end, needs))
            if verbose:
                _say("  [freshness] {} — {}".format(label, out["column"]))
            return out
        out["behind"] = (today - newest).days
        if newest >= needs:
            out["verdict"] = "fresh"
            # …and if this source had an open stale thread, it is over. Nothing
            # else in the codebase closes one: alert_stale's state file is
            # per-day, so a source that stays behind re-alerts correctly while a
            # source that CATCHES UP strands its thread indefinitely.
            out["cleared"] = clear_stale(label, label, newest, today)
            if verbose:
                why = (", weekly source" if weekly else
                       ", no weekend data" if weekday_only else
                       ", no Sunday data" if sunday_quiet else "")
                _say("  [freshness] {} — newest {} (ok{}){}".format(
                    label, newest, why,
                    " · closed its stale alert" if out["cleared"] else ""))
            return out
        out["verdict"] = "stale"
        _say("  ⚠ STALE PULL: {} — newest data {}, needs {} ({} day(s) "
             "behind). Numbers built on this UNDERSTATE reality.".format(
                 label, newest, needs, out["behind"]))
        # Key on the LABEL, not the URL: the workbook/view/sheet path is stable
        # and readable, so the incident thread reads
        # `tableau-stale-b2bboxenergytracker-boxorderlog-order-log` instead of
        # 60 chars of truncated hostname. Two URLs for the same view (differing
        # :iid, a uuid segment) also collapse to one source, which is right.
        out["alerted"] = alert_stale(
            source_key=label, view_label=label, newest=newest,
            needs=needs, today=today, report=report or _current_report(),
            pull={"url": view_url, "sheet": sheet})
        return out
    except Exception:  # noqa: BLE001
        return out


def _current_report() -> str:
    """Best-effort name of the report doing the pulling, for the alert line.

    The orchestrator exports ALPHALETE_REPORT_ID around each run; outside it we
    fall back to the module python was invoked with (`python -m
    automations.box_order_log.run` → box_order_log), which covers `lucy rerun`
    and hand-runs."""
    import os
    import sys
    rid = (os.environ.get("ALPHALETE_REPORT_ID") or "").strip()
    if rid:
        return rid
    for a in sys.argv:
        m = re.match(r"automations\.([a-z0-9_]+)", a or "")
        if m:
            return m.group(1)
    try:
        main = sys.modules.get("__main__")
        name = getattr(main, "__package__", "") or ""
        if name.startswith("automations."):
            return name.split(".")[1]
    except Exception:  # noqa: BLE001
        pass
    return "unknown-report"
