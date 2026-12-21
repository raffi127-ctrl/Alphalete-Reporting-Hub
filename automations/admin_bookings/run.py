"""First rounds by who booked them, and how far ahead they were booked.

Carlos 2026-12-21: per admin (AI Messaging counts as its own admin) the 1st
rounds booked and showed, then how many were booked FOR THE SAME DAY and how
many of those showed, and the same for bookings ONE DAY OUT -- for the office
and per admin.

Retention Details (p=701 with the admin breakdown, recruiter_stats) has booked
and showed per admin, but not WHEN a booking was made. The Calendar day view
(p=102) does: its "Booked by" cell reads "AI Messaging at 09/28 03:07 PM".
One page per day, no applicant dialogs, so a month is a few minutes.

READ-ONLY on AppStream. Writes ONE tab of this Lucy's own queue workbook,
"Admin Bookings <office>": a meta line, a header, then one row per first
interview -- interview day, slot, the Booked by cell, show up, job board,
follow up status, done by. No applicant names, phones or emails leave the
page. Times are as the page prints them (Lucy's AppStream account reads
Pacific; see late_join_audit MARK_TZ) -- the reader converts.

    lucy rerun admin_bookings --office 11580 --from 2026-11-22 --through 2026-12-19
"""
from __future__ import annotations  # Lucy runs Python 3.9 -- keep lazy

import argparse
import datetime as dt
import re
import sys
import time
from typing import Dict, List

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

TAB_PREFIX = "Admin Bookings"
HEADER = ["interview_day", "slot", "booked_by", "show_up", "job_board",
          "follow_up_status", "done_by"]


def _col(cells: Dict[str, str], name: str) -> str:
    """A column by header name, case and spacing ignored ('Booked by' and
    'Booked By' both occur)."""
    want = re.sub(r"\s+", " ", name).strip().lower()
    for k, v in cells.items():
        if re.sub(r"\s+", " ", k or "").strip().lower() == want:
            return v or ""
    return ""


def _sel(cell: str) -> str:
    m = re.search(r"SELECT=([^|;]*)", cell or "")
    v = m.group(1).strip() if m else (cell or "").strip()
    return "" if v.lower() == "none" else v


def show_up(cell: str) -> str:
    """'Yes No ; (x)1 ; ( )2' -> 'yes'; (x)2 -> 'no'; neither ticked -> ''.

    Once someone is moved on, the radios are REPLACED by text -- '2nd On
    Nov 25', 'First Day of Sales' (interviewer_retention.from_calendar) --
    and those people showed. The first run (12/21) read them as blank:
    382 of 389 blanks were 'Invite to next - Booked' with a Done By."""
    c = cell or ""
    if "(x)1" in c:
        return "yes"
    if "(x)2" in c:
        return "no"
    low = c.strip().lower()
    if low.startswith("2nd on") or "first day" in low:
        return "yes"
    return ""


def first_rows(day: dt.date, raw: List[List[str]]) -> List[List[str]]:
    """The FIRST INTERVIEWS rows of one day's dump, as HEADER rows."""
    heads, out = {}, []
    for r in raw:
        if not r:
            continue
        if r[0] == "SECTION":
            heads[r[1]] = r[2:]
            continue
        if r[0] != "ROW" or len(r) < 2:
            continue
        sec = r[1] or ""
        if "FIRST INTERVIEW" not in sec.upper():
            continue
        cells = dict(zip(heads.get(sec, []), r[2:]))
        if not (_col(cells, "First Name") or _col(cells, "Last Name")):
            continue
        out.append([day.isoformat(), _col(cells, "Time").strip(),
                    _col(cells, "Booked by").strip(),
                    show_up(_col(cells, "Show Up")),
                    _col(cells, "Job Board").strip(),
                    _sel(_col(cells, "Follow Up Status")),
                    _sel(_col(cells, "Done By"))])
    return out


def read(office: str, days: List[dt.date]):
    """({day: raw rows}, [days that would not open]) off one session."""
    from automations.interviewer_retention import read as IR
    from automations.shared.tableau_patchright import appstream_direct_session
    from automations.sms_thread_dump import run as dump
    got, missed = {}, []
    with appstream_direct_session(headless=True, verbose=False) as page:
        tok = dump._rqst(page)
        if not tok:
            raise RuntimeError("no rqst token on the AppStream console page")
        page.goto("https://www.applicantstream.com/index.cfm?p=104&rqst={}"
                  "&newOfficeId={}".format(tok, office))
        page.wait_for_load_state("networkidle")
        time.sleep(1.0)
        body = page.evaluate("() => document.body.innerText || ''") or ""
        if "Office ID: {}".format(office) not in body:
            raise RuntimeError("the console did not switch to office " + office)
        for d in days:
            try:
                got[d] = IR.day_view(page, tok, d)
            except Exception as e:  # noqa: BLE001 -- one bad day, not the month
                print("  {} {:%a %m/%d}: would not open ({})".format(
                    office, d, type(e).__name__), flush=True)
                missed.append(d)
                continue
            n = len(first_rows(d, got[d]))
            print("  {} {:%a %m/%d}: {} first interviews".format(office, d, n),
                  flush=True)
    return got, missed


def write(office: str, rows: List[List[str]], meta: str) -> str:
    from automations.recruiting_report import fill
    from automations.shared import preview_tab
    tab = "{} {}".format(TAB_PREFIX, office)
    sh = fill._client().open_by_key(preview_tab._own_book())
    values = [[meta] + [""] * (len(HEADER) - 1), HEADER] + rows
    try:
        ws = sh.worksheet(tab)
    except Exception:  # noqa: BLE001 -- first use: make the tab
        ws = sh.add_worksheet(title=tab, rows=len(values) + 50, cols=len(HEADER))
    if ws.row_count < len(values):
        ws.resize(rows=len(values) + 50)
    ws.clear()
    ws.update(values=values, range_name="A1", value_input_option="RAW")
    return tab


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="admin_bookings")
    ap.add_argument("--office", default="11580")
    ap.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--through", required=True, help="YYYY-MM-DD")
    ap.add_argument("--dry-run", action="store_true", help="read, print, write nothing")
    a = ap.parse_args(argv)
    start = dt.date.fromisoformat(a.start)
    end = dt.date.fromisoformat(a.through)
    if end < start or (end - start).days > 62:
        ap.error("--from/--through: a window of 1 to 63 days")
    days = [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
    got, missed = read(a.office, days)
    rows = [r for d in sorted(got) for r in first_rows(d, got[d])]
    meta = ("office {} {} to {} | read {} | days {} | missed {} | first "
            "interviews {}".format(a.office, start, end,
                                   dt.datetime.now().isoformat(timespec="seconds"),
                                   len(got), ",".join(str(d) for d in missed) or "none",
                                   len(rows)))
    print(meta, flush=True)
    if a.dry_run:
        return 0 if got else 1
    tab = write(a.office, rows, meta)
    print("wrote {} rows to '{}'".format(len(rows), tab), flush=True)
    return 0 if got and not missed else 1


if __name__ == "__main__":
    sys.exit(main())
