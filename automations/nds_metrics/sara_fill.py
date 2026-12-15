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
  * Disconnected while DTR still says Posted: DTR Status := Disconnected and
    Status Date := the first morning SaraPlus's feed said so
    (nds_churn.sara_lines). Active Source = "SaraPlus disconnect, dated".
    Tableau's own Status Date on such a line is the day it POSTED: left in
    place it put the activation date in the NDS Order Log tab's Cancel /
    Disconnect Date on 12/9 (Elvin Joya 11/23, really first seen 12/7). No
    feed day for it = blank, never the posted date.
A line SaraPlus cannot date as activated stays as Tableau has it.

2026-12-10: SCI put the dates back between our 11:03 and 15:26 pulls, for
every office (NDS and D2D), AT&T's own days through 12/9. All 87 lines on
Carlos's 12/6 deposit are posted on the deposit's activation day, and the day
this fill had given was right on 78 of the 79 it could be checked against. It
only ever touches a line AT&T has not posted, so it is idle now and stays as
the net for the next time (`nds_churn --refresh` / `--owner-weeks --refresh`
re-pull a log SCI corrects during the day).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import shutil
from pathlib import Path
from typing import Optional

FILL_FROM = dt.date(2026, 12, 3)       # lines activated before this had AT&T's posting to go by
SOURCE_COL = "Active Source"
DISC_UNDATED = "SaraPlus disconnect"       # the 12/9 - 12/10 files: Status Date still Tableau's
DISC_DATED = "SaraPlus disconnect, dated"
POSTED_WORDS = ("posted", "posted bre")
DEAD_WORDS = ("disconnected", "canceled", "cancelled", "pending disconnect")


def raw_path(path: Path) -> Path:
    return path.with_name(path.name.replace("nds_orderlog_", "nds_raw_orderlog_", 1))


def _date_str(d: dt.date) -> str:
    return "%d/%d/%d" % (d.month, d.day, d.year)


def disconnect_days(log=print) -> dict:
    """{line_key(order id, number): the first morning feed that showed the line Disconnected, for
    every line SaraPlus shows Disconnected now}, also keyed ("", number) when the number sits on one
    order. {} (and a NOTE) when the feeds can't be read."""
    from automations.nds_metrics import rep_order_log as ROL
    try:
        from automations.nds_churn import sara_lines as SL
        from automations.nds_metrics import line_revenue as LR
        hist, _last = SL.status_history(SL.parsed_feeds(LR.cached_feeds(), log=lambda *_a: None))
    except Exception as e:  # noqa: BLE001
        log(f"[nds] SaraPlus fill: NOTE disconnect days unread ({type(e).__name__}: {str(e)[:100]})")
        return {}
    out = {}
    for (order_id, tn), h in hist.items():
        if "disconnect" in h[-1][1].lower():
            out[ROL.line_key(order_id, tn)] = h[-1][0]
            if SL.find(hist, "", tn):
                out[ROL.line_key("", tn)] = h[-1][0]
    return out


def _day_for(days: dict, spm, tn) -> Optional[dt.date]:
    from automations.nds_metrics import rep_order_log as ROL
    return days.get(ROL.line_key(spm, tn)) or (days.get(ROL.line_key("", tn)) if tn else None)


def fill_rows(header, rows, sara: dict, owner_tokens=("CARLOS", "HIDALGO"), fill_from: dt.date = FILL_FROM,
              disc_days: Optional[dict] = None):
    """In place over `rows` (lists, the export's data rows; header = its header row). -> (header with
    SOURCE_COL, Counter of what was filled). `disc_days` = disconnect_days()."""
    import collections
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics.run import Cols, _parse_date
    cols = Cols(header)
    need = {k: cols.find(*c) for k, c in {
        "owner": ("owner & office", "owner"), "dtr": ("dtr status",), "spe": ("spe.status",),
        "act": ("dtr active date",), "posted": ("spe.dtr posted date",), "tn": ("spe.tn",),
        "sdate": ("dtr status date", "status date"),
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
                d = _day_for(disc_days or {}, cell(r, "spm"), tn)
                put(r, "sdate", _date_str(d) if d else "")
                src = DISC_DATED
        while len(r) < width:
            r.append("")
        r.append(src)
        if src:
            c[src] += 1
    return list(header) + [SOURCE_COL], c


def redate_rows(header, rows, disc_days: dict) -> int:
    """A file filled before the disconnect got its own date: the same cells, now dated. -> rows."""
    from automations.nds_metrics.run import Cols
    cols = Cols(header)
    i_src, i_tn, i_spm = cols.find(SOURCE_COL), cols.find("spe.tn"), cols.find("sp.spm number", "spm number")
    i_sd = cols.find("dtr status date", "status date")
    n = 0
    for r in rows:
        if i_src is None or len(r) <= i_src or str(r[i_src]).strip() != DISC_UNDATED:
            continue
        r[i_src] = DISC_DATED
        n += 1
        if i_sd is not None:
            d = _day_for(disc_days, r[i_spm] if i_spm is not None else "", str(r[i_tn]).strip())
            r[i_sd] = _date_str(d) if d else ""
    return n


def _write(path: Path, raw: bytes, rows) -> None:
    """The file keeps its time: "Order log pulled 4:45pm" on a picture is this file's, and it read 6:10pm on 12/10
    after a later run only re-dated a few disconnects in it."""
    was = path.stat()
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(buf.getvalue().encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"))
    tmp.replace(path)
    os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))


def fill_file(path: Path, today: dt.date, log=print, sara: Optional[dict] = None,
              disc_days: Optional[dict] = None) -> int:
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
    data = rows[hi + 1:]
    if any(h.lower() == SOURCE_COL.lower() for h in header):
        if any(DISC_UNDATED == str(c).strip() for r in data for c in r[-1:]):
            days = disconnect_days(log=log) if disc_days is None else disc_days
            n = redate_rows(header, data, days) if days else 0
            if n:
                _write(path, raw, rows)
                log(f"[nds] SaraPlus fill ({path.name}): {n} disconnect row(s) now carry SaraPlus's day")
        return 0
    if sara is None:
        sara = ROL.sara_activations(log=log)
        if sara:
            sara = ROL.mark_replaced(Cols(header), data, sara)
    if not sara:
        log(f"[nds] SaraPlus fill: no SaraPlus activations readable -- {path.name} left as Tableau has it")
        return 0
    late = []
    try:                        # an order SaraPlus has and this export doesn't yet (12/15: 5 of Monday's 6)
        from automations.nds_metrics import sara_orderlog
        late = sara_orderlog.late_for(header, data, today, log=log)
    except Exception as e:  # noqa: BLE001 -- Tableau's own lines never wait on it
        log(f"[nds] SaraPlus fill: NOTE late orders not looked for ({type(e).__name__}: {str(e)[:120]})")
    new_header, c = fill_rows(header, data, sara,
                              disc_days=disconnect_days(log=log) if disc_days is None else disc_days)
    keep = raw_path(path)
    if not keep.exists():
        shutil.copy2(path, keep)
    _write(path, raw, rows[:hi] + [new_header] + data + late)
    if late:
        c["order rows Tableau does not have yet"] = len(late)
    n = c.get("SaraPlus", 0) + c.get(DISC_DATED, 0) + len(late)
    log(f"[nds] SaraPlus fill ({path.name}): "
        + (", ".join("%s %d" % (k, v) for k, v in sorted(c.items())) + " row(s)" if c
           else "nothing to fill, AT&T has posted every active line")
        + f"; raw kept as {keep.name}")
    return n
