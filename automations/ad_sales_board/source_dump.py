"""Raw Source Report dump for office 11580 -- READ ONLY in ApplicantStream.

Carlos 2026-12-13: per-ad numbers must come from the Source Report with
"Breakdown by Email" + "Group by Original Subject" on, so each row is one ad on
one account's inbox (same title + city on two accounts stays two rows).

    lucy rerun source_dump_carlos --machine "Lucy 2" -- \
        --window wk1213=12-07-2026..12-13-2026 --window p1127=11-27-2026..01-10-2027

Each --window LABEL=START..END (mm-dd-yyyy) is one p=702 pull. Every table row
that has an Email Inbox and a subject is written as-is (all report columns, no
title folding, no noise filter) to the control sheet tab --tab, rewritten each
run, with the window label and dates in front. Nothing in ApplicantStream is
changed; nothing else reads the tab.
"""
from __future__ import annotations  # Lucy 2 / mini run Python 3.9

import argparse
import datetime as dt
import io
import sys
from typing import List, Tuple

from automations.indeed_source_report import fetch

CONTROL_SHEET = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
OFFICE_ID = "11580"
OWNER = "CARLOS HIDALGO"
LEAD = ["Window", "Start", "End", "Email Inbox", "Email Subject Line"]


def parse_window(s: str) -> Tuple[str, str, str]:
    label, _, rng = s.partition("=")
    start, _, end = rng.partition("..")
    for d in (start, end):
        dt.datetime.strptime(d, "%m-%d-%Y")  # raises on a bad date
    if not label:
        raise ValueError("window needs LABEL=START..END: %r" % s)
    return label, start, end


def table_rows(html: str, keep_blank: bool = False) -> Tuple[List[str], List[List[str]]]:
    """(other column names, rows) for every row with an inbox and a subject.
    keep_blank: also rows with no inbox and/or no subject (manual entries,
    subtotals), written with "(none)" in the missing field."""
    import pandas as pd
    frames = [f for f in pd.read_html(io.StringIO(html)) if "Email Subject Line" in f.columns]
    if not frames:
        return [], []
    d = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    others = [str(c) for c in d.columns if str(c) not in ("Email Inbox", "Email Subject Line")]
    out = []
    for _, r in d.iterrows():
        subj, inbox = r.get("Email Subject Line"), r.get("Email Inbox")
        has_subj = isinstance(subj, str) and bool(subj.strip())
        has_inbox = isinstance(inbox, str) and inbox.strip() not in ("", "—")
        if not (has_subj and has_inbox):
            if not keep_blank:
                continue
            subj = subj if has_subj else "(none)"
            inbox = inbox if has_inbox else "(none)"
        vals = []
        for c in others:
            v = r.get(c)
            vals.append("" if v is None or (isinstance(v, float) and v != v) else str(v))
        out.append([inbox.strip(), subj.strip()] + vals)
    return others, out


class OwnerMismatch(RuntimeError):
    """The report came back for somebody else's office."""


def dump(wins, keep_blank: bool = False, log=print) -> Tuple[List[str], List[List[str]]]:
    """(report column names, rows) for every window, one ApplicantStream
    session. Each row = [label, start, end, inbox, subject] + those columns.
    Raises OwnerMismatch when a window comes back for another owner."""
    fetch.GROUP_SUBJECT = True
    from automations.shared.tableau_patchright import appstream_direct_session
    header, rows = None, []
    with appstream_direct_session(headless=True, verbose=False,
                                  allow_form_login=False) as page:
        tok = fetch.token(page)
        fetch.select_office(page, tok, OFFICE_ID)
        for label, start, end in wins:
            html, owner, _n = fetch.source_report(page, tok, start, end)
            got = {w for w in str(owner).lower().split() if w.isalpha()}
            if not (got & {w for w in OWNER.lower().split()}):
                raise OwnerMismatch("%s came back for %r, not %s" % (label, owner, OWNER))
            others, got_rows = table_rows(html, keep_blank=keep_blank)
            if header is None and others:
                header = others
            for r in got_rows:
                vals = dict(zip(others, r[2:]))
                rows.append([label, start, end, r[0], r[1]]
                            + [vals.get(c, "") for c in (header or others)])
            log("[source_dump] %s %s..%s: %d rows" % (label, start, end, len(got_rows)))
    return header or [], rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", action="append", required=True,
                    help="LABEL=MM-DD-YYYY..MM-DD-YYYY, repeatable")
    ap.add_argument("--tab", default="Source Dump (Carlos)")
    ap.add_argument("--keep-blank", action="store_true",
                    help="also keep rows with no inbox or no subject (manual entries, subtotals)")
    a = ap.parse_args(argv)
    wins = [parse_window(w) for w in a.window]
    fetch.GROUP_SUBJECT = True

    try:
        header, rows = dump(wins, keep_blank=a.keep_blank)
    except OwnerMismatch as e:
        print("[source_dump] ABORT -- %s; nothing written." % e, flush=True)
        return 3

    from automations.recruiting_report.fill import open_by_key, _retry
    full = [LEAD + (header or [])] + rows
    sh = open_by_key(CONTROL_SHEET)
    try:
        ws = sh.worksheet(a.tab)
    except Exception:  # noqa: BLE001 -- first run: make the tab
        ws = sh.add_worksheet(title=a.tab, rows=len(full) + 10, cols=len(full[0]))
    _retry(lambda: ws.clear())
    if ws.row_count < len(full) + 5:
        ws.add_rows(len(full) + 5 - ws.row_count)
    if ws.col_count < len(full[0]):
        ws.add_cols(len(full[0]) - ws.col_count)
    _retry(lambda: ws.update("A1", full, value_input_option="RAW"))
    print("[source_dump] wrote %d rows to '%s'" % (len(rows), a.tab), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
