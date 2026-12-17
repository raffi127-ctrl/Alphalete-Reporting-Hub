"""Where the Hub's run log lives, and how to read it WITHOUT reading all of it.

WHY (Megan, 2026-12-17: "we shouldn't keep having the same issue"). The "Hub
Activity" tab sat in AUTOMATION MASTER, a 357-tab, 7.1M-cell workbook, and had
grown to 70k rows. Every report that started or finished, the 10-minute watch
and every open Hub (every 10 s) downloaded the WHOLE tab to look at today. The
file jammed: that morning a five-column tab in it took 167 s to read while the
same tab in its own small workbook took 0.2 s. Same freeze as 2026-10-29.

So: the log has a workbook of its own, and every reader goes through here and
asks for the newest rows only. Rows are appended in time order, so "the last N
days" is always the bottom of the tab.

Don't add a get_all_values()/get_all_records()/find() on this tab anywhere.
test_hub_log fails if one comes back.

Stdlib only, 3.9-safe. Callers pass the worksheet in.
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Dict, List, Optional, Tuple

#: "LUCY HUB - Activity Log". Same people as AUTOMATION MASTER's log had.
SHEET_ID = "1XWBJD-Lmpd6QVNOhjEEURMPAL3jnU8J1Z6zPeXTj8Yg"
TAB = "Hub Activity"
#: The old home (AUTOMATION MASTER). Kept as history; nothing reads or writes it.
OLD_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"

HEADERS = ["RunID", "Started At", "Report ID", "Report Name", "User",
           "Machine", "PID", "Status", "Ended At", "Code Version"]
LAST_COL = "J"

#: The log takes ~900 rows a day, so one chunk is about two days.
CHUNK = 2000


def _values(ws, a1: str) -> List[list]:
    return [list(r) for r in (ws.get(a1) or [])]


def tail(ws, n: int = CHUNK) -> Tuple[int, List[list]]:
    """(row number of the first row returned, the rows) for the last `n` rows
    of the grid. Open-ended at the bottom, so rows appended since `ws` was
    opened are included."""
    start = max(2, int(ws.row_count) - n + 1)
    return start, _values(ws, "A%d:%s" % (start, LAST_COL))


def _day(row: list) -> str:
    """The row's Started At day as YYYY-MM-DD, or '' when it isn't one."""
    d = str(row[1] if len(row) > 1 else "").strip()[:10]
    return d if len(d) == 10 and d[4:5] == "-" else ""


def tail_since(ws, since: dt.date) -> Tuple[int, List[list]]:
    """Like tail(), reaching back until it covers every run started on or after
    `since` (or the top of the tab). Doubles instead of guessing, so a busy
    week can never silently cut the window short."""
    n = CHUNK
    want = since.isoformat()
    while True:
        start, rows = tail(ws, n)
        # A heartbeat re-stamps Started At forward, so look at several old rows
        # and trust the EARLIEST of them.
        days = [d for d in (_day(r) for r in rows[:80]) if d]
        if start <= 2 or (days and min(days) < want):
            return start, rows
        n *= 2


def as_records(rows: List[list]) -> List[dict]:
    out = []
    for r in rows:
        if not any(str(c).strip() for c in r):
            continue
        out.append(dict(zip(HEADERS, list(r) + [""] * (len(HEADERS) - len(r)))))
    return out


def recent(ws, days: int, today: Optional[dt.date] = None) -> List[dict]:
    """Every run of the last `days` days (today counts as one), oldest first."""
    today = today or dt.date.today()
    return as_records(tail_since(ws, today - dt.timedelta(days=max(days, 1)))[1])


def find_run_row(ws, run_id: str) -> Optional[int]:
    """The sheet row holding `run_id`, looking in the RunID column only: the
    newest rows first, the full column only if it isn't there."""
    want = str(run_id or "").strip()
    if not want:
        return None
    starts = [max(2, int(ws.row_count) - CHUNK + 1)]
    if starts[0] > 2:
        starts.append(2)
    for start in starts:
        col = _values(ws, "A%d:A" % start)
        for i in range(len(col) - 1, -1, -1):
            if col[i] and str(col[i][0]).strip() == want:
                return start + i
    return None


class Feed:
    """The log as a long-lived reader (an open Hub) wants it: the full window
    every `full_every_s`, and only the newest rows in between."""

    def __init__(self, days: int = 15, full_every_s: float = 600.0,
                 fresh_rows: int = 600):
        self.days, self.full_every_s = days, full_every_s
        self.fresh_rows = fresh_rows
        self._by_id: Dict[str, dict] = {}
        self._full_at: Optional[float] = None
        self._lock = threading.Lock()

    def read(self, ws) -> List[dict]:
        with self._lock:
            now = time.monotonic()
            if self._full_at is None or now - self._full_at >= self.full_every_s:
                rows = recent(ws, self.days)
                self._by_id = {}
                self._full_at = now
            else:
                rows = as_records(tail(ws, self.fresh_rows)[1])
            for i, r in enumerate(rows):
                self._by_id[r["RunID"] or "row-%s-%d" % (r["Started At"], i)] = r
            return list(self._by_id.values())
