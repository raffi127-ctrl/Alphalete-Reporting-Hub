"""Let a SCHEDULED run report itself to the Hub.

The Hub logs runs from inside `dashboard.py` — but only for runs a human
started by clicking a card. A launchd run reports nothing, which is why cards
like Sales Boards are marked `self_scheduled` and kept out of the completion
tallies: the Hub simply can't see them.

That matters for a card with `daily_runs > 1`, which is supposed to sit amber
after the first pass and turn green after the last. With nothing reporting,
the tile has no passes to count and never goes green.

This appends a COMPLETED row to the same "Hub Activity" tab the dashboard
reads (`_hub_recent_runs` → the calendar's per-day success counts), so a run
on Lucy 2 shows up on Megan's Hub. Start/end pairing is deliberately skipped —
a scheduled run has no one watching a progress pill, and one row per finished
run is exactly what the day-counting logic wants.

Best-effort by design: never raises. A report must not fail because it
couldn't tell the Hub about itself.
"""
from __future__ import annotations

import datetime as dt
import socket
import uuid
from typing import Optional

from automations.shared import hub_log
from automations.shared.hub_identity import activity_machine as _activity_machine

# The Hub's backend workbook (the "Automation Backlog" intake Sheet), mirroring
# dashboard.HUB_ACTIVITY_SHEET_ID / _TAB. Kept in sync by hand; a mismatch
# means the row lands somewhere the Hub doesn't read.
SHEET_ID = hub_log.SHEET_ID
TAB = hub_log.TAB
HEADERS = ["RunID", "Started At", "Report ID", "Report Name",
           "User", "Machine", "PID", "Status", "Ended At"]


def log_completed(report_id: str, report_name: str, *,
                  status: str = "success",
                  started_at: Optional[dt.datetime] = None,
                  user: str = "schedule",
                  register_card: bool = True) -> bool:
    """Record one finished scheduled run. Returns True if the row landed.

    `report_id` MUST be the Hub CARD id (e.g. "box-order-log"), not the
    orchestrator's rerun id — the calendar counts by card id.

    `register_card=False` writes the row WITHOUT self-registering a library
    card. Used by ids that are deliberately not cards but PHASES of one — the
    "…-approved" rows from the review gates (shared/review_approval.py) exist
    only to colour an existing card's pill, and auto-creating a card for each
    would put a permanently-white duplicate on the Hub next to the real one.
    """
    try:
        from automations.recruiting_report.fill import open_by_key, _retry
        import gspread as _gs

        sh = open_by_key(SHEET_ID)
        try:
            ws = sh.worksheet(TAB)
        except _gs.WorksheetNotFound:
            return False        # the Hub creates it; don't invent one here

        # This module reported itself, so the hand-run hook in
        # shared/hub_autopublish.py must stay out of the way — two rows for
        # one run would green a daily_runs>1 pill off a single pass.
        try:
            from automations.shared import hub_autopublish
            hub_autopublish.mark_reported()
        except Exception:   # noqa: BLE001
            pass

        # Self-register: if this card id has no Hub card yet, create a shared
        # Report Library card so a standalone LaunchAgent report (which reports
        # here, not through the orchestrator) is never invisible. Best-effort —
        # a card-creation hiccup must not stop the run row from landing.
        if register_card:
            try:
                from automations.day_orchestrator import hub_coverage
                if report_id not in hub_coverage.existing_card_ids():
                    hub_coverage.ensure_library_card(report_id, report_name)
            except Exception:
                pass

        now = dt.datetime.now()
        started = (started_at or now).isoformat(timespec="seconds")
        _retry(lambda: ws.append_row(
            [uuid.uuid4().hex[:12], started, report_id, report_name,
             user, _activity_machine(), "", status,
             now.isoformat(timespec="seconds")],
            value_input_option="RAW"))
        return True
    except Exception:
        return False            # never let reporting sink the report


def started_at(text: str) -> Optional[dt.datetime]:
    """Read one 'Started At' cell. None when it cannot be read.

    Rows are written ISO by log_completed and by the Hub, but the column is
    plain text in a Sheet a human can edit, so a stray US-format value is one
    typo away. Unreadable is None, never a raise — a caller asking WHEN a
    report ran can answer "don't know", and none of them should die over it.
    """
    text = (text or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def runs(report_name: str, *, since: Optional[dt.datetime] = None,
         until: Optional[dt.datetime] = None,
         values=None) -> Optional[list]:
    """WHEN a report ran, by the name the Hub shows. None = could not read.

    Matched on "Report Name" and not "Report ID" on purpose: most of the
    per-office metrics runs share the single card id `office-metrics`, so the
    id cannot tell Aya's run from Kash's. The display name can, and it is the
    orchestrator's `display_name` verbatim.

    Returns [(started, status)] sorted, for starts inside [since, until).
    None means the tab could not be read at all, which a caller must not
    confuse with "it never ran".
    """
    if values is None:
        try:
            from automations.recruiting_report.fill import open_by_key
            ws = open_by_key(SHEET_ID).worksheet(TAB)
            back = since.date() if since else dt.date.today() - dt.timedelta(days=45)
            values = [HEADERS] + hub_log.tail_since(ws, back)[1]
        except Exception:       # noqa: BLE001
            return None
    if not values:
        return None

    want = " ".join(str(report_name or "").split()).strip().lower()
    out = []
    for r in values[1:]:
        r = list(r) + [""] * (len(HEADERS) - len(r))
        if " ".join(str(r[3] or "").split()).strip().lower() != want:
            continue
        when = started_at(r[1])
        if when is None:
            continue
        if since is not None and when < since:
            continue
        if until is not None and when >= until:
            continue
        out.append((when, (r[7] or "").strip().lower()))
    return sorted(out)
