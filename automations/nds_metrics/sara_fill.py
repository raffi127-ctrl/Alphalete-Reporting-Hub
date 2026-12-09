"""AT&T's posting in SCI's NDS Order Log froze after Fri 12/4/2026 -- fill it from SaraPlus.

Carlos 2026-12-09: "I'm guessing the order log changed, and now we have to
look somewhere else for the active status ... remake all the reports for
today: the churn reports, the reps' order logs, and all the stuff that uses
the order log". The --orderlog-scrub history (every cached export since
10/21): through the 12/4 export AT&T's DTR posting tracked SaraPlus Active
day by day (12/04, order week 11/23: 54 Active / 55 posted). From 12/5 the
posted counts never moved -- week 11/23 stuck at 55, week 11/30 at 7 of 56
Active -- while the 12/6 deposit paid 32 lines AT&T never posted. No column
was added for it: the 'Active' column that appeared on 11/18 is rep.Status,
the REP's status (one value per rep). Every NDS report that reads DTR
"Posted" / DTR Active Date as activated -- the rep order logs, NDS CHURN,
churn by rep, activation by rep, activation by week (Tableau), the NDS
Order Log tab -- went short from 12/5.

fill_file() runs once per daily export, at the download (nds_metrics.run.pull),
so every reader gets the same lines. It is idempotent: an 'Active Source'
column marks a filled file, and the untouched export is kept beside it as
nds_raw_orderlog_<...>.csv. On Carlos's owner, a line SaraPlus shows:
  * Active, that AT&T has not posted, with a SaraPlus activation day on or
    after FILL_FROM (sara_activations, the activation ledger the revenue
    board uses): DTR Status := Posted, DTR Active Date := spe.dtr Posted
    Date := that day. Active Source = "SaraPlus".
  * Disconnected while DTR still says Posted: DTR Status := Disconnected.
    Active Source = "SaraPlus disconnect".
A line SaraPlus cannot date stays as Tableau has it.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import shutil
from pathlib import Path
from typing import Optional

FILL_FROM = dt.date(2026, 12, 3)       # lines activated before this had AT&T's posting to go by
SOURCE_COL = "Active Source"
POSTED_WORDS = ("posted", "posted bre")
DEAD_WORDS = ("disconnected", "canceled", "cancelled", "pending disconnect")


def raw_path(path: Path) -> Path:
    return path.with_name(path.name.replace("nds_orderlog_", "nds_raw_orderlog_", 1))


def _date_str(d: dt.date) -> str:
    return "%d/%d/%d" % (d.month, d.day, d.year)


def fill_rows(header, rows, sara: dict, owner_tokens=("CARLOS", "HIDALGO"), fill_from: dt.date = FILL_FROM):
    """In place over `rows` (lists, the export's data rows; header = its header row). -> (header with
    SOURCE_COL, Counter of what was filled)."""
    import collections
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics.run import Cols, _parse_date
    cols = Cols(header)
    need = {k: cols.find(*c) for k, c in {
        "owner": ("owner & office", "owner"), "dtr": ("dtr status",), "spe": ("spe.status",),
        "act": ("dtr active date",), "posted": ("spe.dtr posted date",), "tn": ("spe.tn",),
        "spm": ("sp.spm number", "spm number")}.items()}
    if any(need[k] is None for k in ("dtr", "spe", "tn")):
        raise RuntimeError("the export has no DTR Status / spe.Status / spe.TN column -- nothing filled")
    width = len(header)
    replaced = sara.get(ROL.REPLACED, ()) if sara else ()
    c = collections.Counter()

    def cell(r, k):
        i = need[k]
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    def put(r, k, v):
        i = need[k]
        if i is None:
            return
        while len(r) <= i:
            r.append("")
        r[i] = v

    for r in rows:
        src = ""
        own = cell(r, "owner").upper()
        if all(t in own for t in owner_tokens):
            dtr, spe = cell(r, "dtr").lower(), cell(r, "spe").lower()
            tn = cell(r, "tn")
            if spe == "active" and dtr not in POSTED_WORDS + DEAD_WORDS \
                    and not (_parse_date(cell(r, "act")) or _parse_date(cell(r, "posted"))):
                d = sara.get(ROL.line_key(cell(r, "spm"), tn))
                if d is None and tn and ROL.line_key("", tn)[1] not in replaced:
                    d = sara.get(ROL.line_key("", tn))
                if d is not None and d >= fill_from:
                    put(r, "dtr", "Posted")
                    put(r, "act", _date_str(d))
                    put(r, "posted", _date_str(d))
                    src = "SaraPlus"
                elif d is None:
                    c["active, no SaraPlus date (left)"] += 1
                else:
                    c["active before %s, not posted (left)" % fill_from.strftime("%m/%d")] += 1
            elif spe == "disconnected" and dtr in POSTED_WORDS:
                put(r, "dtr", "Disconnected")
                src = "SaraPlus disconnect"
        while len(r) < width:
            r.append("")
        r.append(src)
        if src:
            c[src] += 1
    return list(header) + [SOURCE_COL], c


def fill_file(path: Path, today: dt.date, log=print, sara: Optional[dict] = None) -> int:
    """Fill one cached export in place (see the module doc). -> rows filled; 0 when already filled."""
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics.run import Cols
    from automations.office_metrics import nds_orderlog as NO
    raw = path.read_bytes()
    rows = NO._read_csv(path)
    hi = next((i for i, r in enumerate(rows) if any(str(x).strip().lower() == "rep" for x in r)), None)
    if hi is None:
        raise RuntimeError(f"{path.name}: no header row")
    header = [str(h).strip() for h in rows[hi]]
    if any(h.lower() == SOURCE_COL.lower() for h in header):
        return 0
    data = rows[hi + 1:]
    if sara is None:
        sara = ROL.sara_activations(log=log)
        if sara:
            sara = ROL.mark_replaced(Cols(header), data, sara)
    if not sara:
        log(f"[nds] SaraPlus fill: no SaraPlus activations readable -- {path.name} left as Tableau has it")
        return 0
    new_header, c = fill_rows(header, data, sara)
    keep = raw_path(path)
    if not keep.exists():
        shutil.copyfile(path, keep)
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows[:hi]:
        w.writerow(r)
    w.writerow(new_header)
    w.writerows(data)
    text = buf.getvalue()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"))
    tmp.replace(path)
    n = c.get("SaraPlus", 0) + c.get("SaraPlus disconnect", 0)
    log(f"[nds] SaraPlus fill ({path.name}; AT&T posting frozen since 12/5): "
        + ", ".join("%s %d" % (k, v) for k, v in sorted(c.items())) + f" row(s); raw kept as {keep.name}")
    return n
