"""The send ledger -- our own tab, so nobody gets Blue Ink twice.

Lives in the same workbook (not a local file) on purpose: the Hub runs from any
machine and Lucy 2 runs it on a schedule, so the "already sent" record has to be
somewhere both can see. We create and own this tab; we never write into the
recruiting team's own OBCL columns.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List

import gspread

from automations.blueink_docs import config
from automations.blueink_docs.roster import NewStart, _norm

HEADER = ["Sent At", "Week Tab", "Name", "Email", "Bundle ID",
          "Status", "Last Checked", "Note"]

COL_SENT_AT = 0
COL_WEEK, COL_NAME, COL_EMAIL = 1, 2, 3
COL_BUNDLE, COL_STATUS, COL_CHECKED = 4, 5, 6


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def open_ledger(workbook):
    """The ledger tab, created with its header the first time we ever send."""
    try:
        return workbook.worksheet(config.LEDGER_TAB)
    except gspread.WorksheetNotFound:
        ws = workbook.add_worksheet(config.LEDGER_TAB, rows=500, cols=len(HEADER))
        ws.update("A1", [HEADER])
        return ws


def read(workbook) -> List[List[str]]:
    try:
        return workbook.worksheet(config.LEDGER_TAB).get_all_values()[1:]
    except gspread.WorksheetNotFound:
        return []


def already_sent(workbook, rows: List[List[str]] = None) -> Dict[str, str]:
    """{person key: bundle id} for everyone who has ever been sent.

    Keyed by normalized name AND by email, because a name gets respelled
    between tabs more often than an address does -- either hit is enough to
    hold fire. A row with no bundle id was a failure, not a send.

    `rows` lets a caller that already read the tab hand them in, so asking two
    questions of the ledger in one run costs one Sheets read, not two.
    """
    out: Dict[str, str] = {}
    for row in (read(workbook) if rows is None else rows):
        row = (row + [""] * len(HEADER))[:len(HEADER)]
        bundle = row[COL_BUNDLE].strip()
        if not bundle:
            continue
        name = row[COL_NAME].strip()
        email = row[COL_EMAIL].strip().lower()
        parts = name.split()
        if len(parts) >= 2:
            out[f"{_norm(parts[-1])}|{_norm(' '.join(parts[:-1]))}"] = bundle
        if email:
            out[email] = bundle
    return out


def sent_when(rows: List[List[str]]) -> Dict[str, str]:
    """{person key / email: 'M/D/YY'} for the LAST send we logged for them.

    Same keys as `already_sent`, so the same person is found the same way; the
    value is the date instead of the bundle, because that is the half a reader
    needs. A carried-over row on the sheet says nothing on its own -- "sent" and
    "nobody has touched this" look identical -- so the date is what tells whoever
    reads Slack whether to chase a signature or leave it alone.

    Rows are appended in time order, so a later send simply overwrites an
    earlier one and the newest date wins.
    """
    out: Dict[str, str] = {}
    for row in (rows or []):
        row = (row + [""] * len(HEADER))[:len(HEADER)]
        if not row[COL_BUNDLE].strip():
            continue                      # a failure row is not a send
        when = _sent_on(row[COL_SENT_AT])
        if not when:
            continue
        stamp = "%d/%d/%s" % (when.month, when.day, when.strftime("%y"))
        name = row[COL_NAME].strip()
        email = row[COL_EMAIL].strip().lower()
        parts = name.split()
        if len(parts) >= 2:
            out[f"{_norm(parts[-1])}|{_norm(' '.join(parts[:-1]))}"] = stamp
        if email:
            out[email] = stamp
    return out


def when(when_map: Dict[str, str], person: NewStart) -> str:
    """The date we last sent this person, '' if we never did."""
    return (when_map.get(person.key)
            or when_map.get(person.email.strip().lower(), ""))


def a_recent_send(rows: List[List[str]], within_days: int,
                  today: dt.date = None) -> str:
    """One address this report sent and logged RECENTLY -- the address the
    pre-send duplicate check uses as its positive canary.

    Newest first, and preferring something inside `within_days`: the canary
    proves Blue Ink's search still finds our own sends, so it should ask about
    a packet the app is certainly still listing, not the oldest row we ever
    wrote. Falls back to the newest logged address whatever its age -- an
    imperfect canary still tests the search, and NO canary is what lets a
    search that has stopped finding anything sail through and mail everybody a
    second packet.

    Empty only when the ledger holds no send at all (the first-ever run).
    """
    got = recent_sends(rows, within_days, n=1, today=today)
    return got[0] if got else ""


def recent_sends(rows: List[List[str]], within_days: int, n: int = 3,
                 today: dt.date = None) -> List[str]:
    """Up to `n` DIFFERENT logged addresses for the positive canary, best
    first: sends inside `within_days` newest first, then older ones newest
    first. The first one is exactly what a_recent_send() returns.

    WHY MORE THAN ONE (2026-12-08). The canary asked about ONE packet -- the
    newest in the log. On 12/7 at 1:27pm that was Jesus Ortiz, sent to a
    mistyped address (ortise1@ for ortisej1@). The address was corrected on the
    OBCL and that packet is no longer in Blue Ink's list, so from then on every
    7:30 run asked about a packet that is gone, read "the search can't find
    our own sends", and refused to send to ANYONE. One missing packet must not
    read as a broken search. A search that really finds nothing misses all of
    them, so asking about three keeps that check exactly as strict.
    """
    today = today or dt.date.today()
    recent: List[str] = []
    older: List[str] = []
    for row in reversed(rows or []):
        row = (row + [""] * len(HEADER))[:len(HEADER)]
        email = row[COL_EMAIL].strip().lower()
        if not email or "@" not in email or not row[COL_BUNDLE].strip():
            continue
        if email in recent or email in older:
            continue
        when = _sent_on(row[COL_SENT_AT])
        if when and 0 <= (today - when).days <= within_days:
            recent.append(email)
            if len(recent) >= n:
                break
        elif len(older) < n:
            older.append(email)
    return (recent + older)[:n]


def _sent_on(stamp: str):
    """The date out of a 'Sent At' cell, or None if it can't be read."""
    try:
        return dt.datetime.strptime(str(stamp or "").strip()[:10],
                                    "%Y-%m-%d").date()
    except ValueError:
        return None


def seen(sent_map: Dict[str, str], person: NewStart) -> str:
    return sent_map.get(person.key) or sent_map.get(person.email.strip().lower(), "")


def record(workbook, rows: List[list]) -> None:
    """Append every send in ONE call.

    A per-row append loop burns through the Sheets write quota and 429s the
    next report as well as this one, so the whole batch goes up together.
    """
    if not rows:
        return
    open_ledger(workbook).append_rows(rows, value_input_option="RAW")


class Writer:
    """Per-person ledger writes that can never abort the batch.

    The packet has ALREADY gone out by the time its row is written, so a
    failed write loses a log line, not a delivery. On 2026-09-28 one 429 on
    the shared alphaletereporting@ read quota (the append re-fetched the tab
    every person) crashed the whole Monday send after 14 of 55, and 41 new
    starts got nothing. Now:

    - the tab is looked up ONCE per run, not once per person (~55 fewer reads);
    - a row that won't write is held and goes up with the next person's row;
    - `finish()` makes a last attempt, and whatever still won't write is
      handed back BY NAME so the Slack summary can say so.

    A sent-but-unlogged person can't be double-sent next run: Blue Ink's own
    14-day history check (recent_ui.screen) holds anyone with a live packet,
    whoever or whatever sent it.
    """

    def __init__(self, workbook, final_wait: float = 60.0):
        self.workbook = workbook
        self.final_wait = final_wait
        self._ws = None
        self.pending: List[list] = []

    def add(self, row: list) -> bool:
        self.pending.append(row)
        return self.flush()

    def flush(self) -> bool:
        if not self.pending:
            return True
        try:
            if self._ws is None:
                self._ws = open_ledger(self.workbook)
            self._ws.append_rows(self.pending, value_input_option="RAW")
        except Exception as exc:                     # noqa: BLE001
            first = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
            print(f"     (couldn't write to the {config.LEDGER_TAB!r} tab: "
                  f"{first[:160]} -- holding {len(self.pending)} row(s), "
                  f"will retry; the batch carries on)")
            return False
        self.pending = []
        return True

    def finish(self, sleep=None) -> List[str]:
        """Last attempt(s) at anything held. Returns the names still unlogged."""
        if self.pending and not self.flush() and self.final_wait:
            import time
            (sleep or time.sleep)(self.final_wait)   # let the per-minute quota reset
            self.flush()
        return [(r + [""] * len(HEADER))[COL_NAME] for r in self.pending]


def row_for(person: NewStart, bundle_id: str, status: str, note: str = "") -> list:
    return [_now(), person.tab, person.name, person.email,
            bundle_id, status, _now(), note]


def update_statuses(workbook, updates: Dict[int, str]) -> None:
    """{sheet row number: new status} -> one batched write."""
    if not updates:
        return
    ws = open_ledger(workbook)
    now = _now()
    ws.batch_update([
        {"range": gspread.utils.rowcol_to_a1(r, COL_STATUS + 1)
                  + ":" + gspread.utils.rowcol_to_a1(r, COL_CHECKED + 1),
         "values": [[status, now]]}
        for r, status in sorted(updates.items())
    ], value_input_option="RAW")
