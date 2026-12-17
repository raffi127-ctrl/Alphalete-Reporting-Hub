"""Copy customers' feedback replies into an office's OWN cancels sheet.

Some offices keep their cancelled / disconnected orders on a sheet of their own
with a "Feedback" column (Sahil Multani's "Sahils Cancels" workbook, Dylan
2026-12-17). Every reply we log on the Responses tab for one of those offices is
also written into that column, on the row whose Customer Phone matches.

Rules:
  - Columns are found by header label ("Customer Phone", "Feedback"), never by
    index — the tabs differ (Cancelled Orders vs Disconnects).
  - An empty Feedback cell gets the reply. A cell someone already typed in is
    KEPT: the reply goes on a new line under it. A reply already in the cell is
    never written twice, so a re-run changes nothing.
  - STOP-style opt-outs are not feedback and are left out.
  - A phone on several rows (more than one order) is written on its most recent
    row by Status Date only.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Tuple

from automations.cancel_feedback.source import normalize_phone

# owner (as in the Outreach "Owner" column) -> where that office logs feedback
OFFICE_SHEETS: Dict[str, Dict] = {
    "Sahil Multani": {
        "sheet_id": "1laMmSBpQa6kn0aoYc4ctNwwHMkmjvygx17eYGsAQdHM",
        "tabs": ["Sahil's Office - Cancelled Orders", "Sahil's Office - Disconnects"],
    },
}

PHONE_HEADER = "Customer Phone"
FEEDBACK_HEADER = "Feedback"
STATUS_DATE_HEADER = "Status Date"


def _date(s: str) -> dt.date:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            continue
    return dt.date.min


def reply_line(received_at: str, text: str) -> str:
    """One reply as it appears in the cell: 'Text reply 12/17: <text>'."""
    d = _date(str(received_at)[:10])
    stamp = "%d/%d" % (d.month, d.day) if d != dt.date.min else ""
    text = " ".join(str(text or "").split())
    return ("Text reply %s: %s" % (stamp, text)).replace("  ", " ").strip()


def plan_updates(values: List[List[str]], replies: Dict[str, List[str]]
                 ) -> List[Tuple[int, int, str]]:
    """Pure: given a tab's values (header in row 1) and phone -> [reply lines],
    return [(row_1based, col_1based, new_cell_text)] for cells that change."""
    if not values:
        return []
    hdr = [h.strip() for h in values[0]]
    if PHONE_HEADER not in hdr or FEEDBACK_HEADER not in hdr:
        return []
    pi, fi = hdr.index(PHONE_HEADER), hdr.index(FEEDBACK_HEADER)
    si = hdr.index(STATUS_DATE_HEADER) if STATUS_DATE_HEADER in hdr else -1

    # newest row per phone
    best: Dict[str, Tuple[dt.date, int]] = {}
    for i, row in enumerate(values[1:], start=2):
        p = normalize_phone(row[pi] if len(row) > pi else "")
        if not p or p not in replies:
            continue
        d = _date(row[si]) if 0 <= si < len(row) else dt.date.min
        if p not in best or d >= best[p][0]:
            best[p] = (d, i)

    out: List[Tuple[int, int, str]] = []
    for p, (_, i) in best.items():
        row = values[i - 1]
        cur = (row[fi] if len(row) > fi else "").strip()
        add = [ln for ln in replies[p] if ln and ln not in cur]
        if not add:
            continue
        new = "\n".join(([cur] if cur else []) + add)
        out.append((i, fi + 1, new))
    return out


def replies_by_owner(response_rows: List[Dict]) -> Dict[str, Dict[str, List[str]]]:
    """Responses-tab records -> owner -> phone -> [reply lines], oldest first,
    opt-outs left out, only owners that have an office sheet."""
    out: Dict[str, Dict[str, List[str]]] = {}
    rows = sorted(response_rows, key=lambda r: str(r.get("Received At", "")))
    for r in rows:
        owner = str(r.get("Owner", "")).strip()
        if owner not in OFFICE_SHEETS:
            continue
        if str(r.get("Opted Out", "")).strip().lower() in ("yes", "true", "1"):
            continue
        p = normalize_phone(str(r.get("Phone", "")))
        text = str(r.get("Feedback", "")).strip()
        if not p or not text:
            continue
        line = reply_line(str(r.get("Received At", "")), text)
        lst = out.setdefault(owner, {}).setdefault(p, [])
        if line not in lst:
            lst.append(line)
    return out


def sync(owners: Optional[set] = None, *, dry_run: bool = True, log=print) -> int:
    """Write every logged reply for `owners` (default: all mapped offices) into
    their office sheet. Returns the number of cells changed (or that would be)."""
    from automations.recruiting_report import fill as rfill
    from automations.cancel_feedback import config as C
    from automations.cancel_feedback import log as flog
    if not flog.configured():
        return 0
    gc = rfill._client()
    rows = gc.open_by_key(C.LOG_SHEET_ID).worksheet(C.RESPONSES_TAB).get_all_records()
    by_owner = replies_by_owner(rows)
    total = 0
    for owner, phones in by_owner.items():
        if owners is not None and owner not in owners:
            continue
        cfg = OFFICE_SHEETS[owner]
        sh = gc.open_by_key(cfg["sheet_id"])
        for tab in cfg["tabs"]:
            ws = sh.worksheet(tab)
            changes = plan_updates(ws.get_all_values(), phones)
            log("office sheet %s / %s: %d feedback cell(s) to fill%s"
                % (owner, tab, len(changes), "  (DRY RUN)" if dry_run else ""))
            for r, c, text in changes:
                log("  row %d: %r" % (r, text[:140]))
            if changes and not dry_run:
                import gspread
                cells = [gspread.Cell(r, c, text) for r, c, text in changes]
                ws.update_cells(cells, value_input_option="RAW")
            total += len(changes)
    return total
