"""READ-ONLY: what the deposit paid next to what the order log shows, line by line and day by day.

Carlos 2026-12-10: "go through the order log again. It makes no sense that on
the order log, there are sales that don't show active, but on the direct
deposit, those sales got paid out ... see if you find a correlation with the
payout and the activation. Something must have changed."

  lucy rerun nds_metrics_probe --orderlog-lines    (Lucy 2)
      Every line on Carlos's owner in today's export as SCI sends it (the raw
      copy, before sara_fill), all columns, plus the HISTORY of the ones that
      move (status, dates, deposit) across every cached daily export, and
      SaraPlus's own history and activation day -> the 'Order Log Check' tab
      of THIS machine's own control workbook (never AUTOMATION MASTER: it
      stopped answering for an hour on 12/10 and took the first run down with
      it). Customer, order and account values go out as short
      hashes (cust_key, so the deposit's rows can be joined on the other
      side), the number as its last four; address, zip and SSN never.

  lucy rerun nds_metrics_probe --orderlog-days     (any Lucy; the log)
      Every OWNER on today's export(s): how many lines carry each activation
      day, what the deposit paid per week against what is posted, and which
      columns a paid-but-not-posted line fills. NDS, plus the D2D and B2B
      order logs when today's copy is on the machine. Counts only.

Nothing is pulled when today's export is already cached; nothing is posted.
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics.run import OUT_DIR, Cols, _c, _parse_date

HASHED = re.compile(r"customer name|spm number|ordernumber|account ban", re.I)
NEVER = re.compile(r"address|zip|ssn|lead ?id|lead rep id|rep number|credit", re.I)
TRACKED = ("DTR Status", "DTR Active Date", "spe.dtr Posted Date", "spe.Status", "Order Status",
           "Status Date", "cl.DD Date", "Rep Tier Bonus Status", "Tracker Status")
TAB = "Order Log Check"
FILE_RE = re.compile(r"nds_orderlog_(\d{4}-\d{2}-\d{2})\.csv$")


def cust_key(v) -> str:
    """The same short hash for 'JANE  DOE' and 'Jane Doe'; '' stays ''."""
    s = " ".join(re.sub(r"[^A-Z0-9 ]", " ", str(v or "").upper()).split())
    return hashlib.sha1(("nds|" + s).encode()).hexdigest()[:12] if s else ""


def safe_cell(name: str, v) -> str:
    """A cell as it may leave the machine: never an address / zip / SSN / lead id, a customer / order /
    account as a hash, the phone number as its last four."""
    v = " ".join(str(v or "").split())
    if not v or NEVER.search(name):
        return ""
    if name.strip().lower() == "spe.tn":
        return re.sub(r"\D", "", v)[-4:]
    return cust_key(v) if HASHED.search(name) else v


def own_tab(rows: int, cols: int, log=print):
    """The check tab in this machine's own control workbook, emptied; None (and a NOTE) when it has none."""
    import gspread
    from automations.day_orchestrator import control_books, mini_control
    from automations.recruiting_report.fill import open_by_key
    book = control_books.book_for(mini_control._machine_profile())
    if not book:
        log("[lines] NOTE: no own control workbook on this machine -- the log is all there is")
        return None
    sh = open_by_key(book)
    try:
        tab = sh.worksheet(TAB)
        tab.clear()
        tab.resize(rows=rows, cols=cols)
    except gspread.WorksheetNotFound:
        tab = sh.add_worksheet(TAB, rows=rows, cols=cols)
    return tab


def daily_exports(out_dir: Path = OUT_DIR) -> List[Tuple[dt.date, Path]]:
    """Every cached daily export, oldest first, as SCI sent it (the raw copy when sara_fill kept one)."""
    out = []
    for p in out_dir.glob("nds_orderlog_*.csv"):
        m = FILE_RE.search(p.name)
        if m:
            raw = p.with_name(p.name.replace("nds_orderlog_", "nds_raw_orderlog_", 1))
            out.append((dt.date.fromisoformat(m.group(1)), raw if raw.exists() else p))
    return sorted(out)


def read(path: Path) -> Tuple[Cols, list]:
    """-> (Cols, one row per line): the long format's second measure row dropped, blank rows too."""
    from automations.office_metrics import nds_orderlog as NO
    rows = NO._read_csv(path)
    hi = next(i for i, r in enumerate(rows[:25]) if any(str(c).strip().lower() == "rep" for c in r))
    cols = Cols(rows[hi])
    data = [r for r in rows[hi + 1:] if any(str(c).strip() for c in r)]
    i_mn = cols.find("measure names")
    if i_mn is not None:
        ms = sorted({_c(cols, r, i_mn) for r in data})
        keep = next((m for m in ms if "unit count" in m.lower()), ms[0] if ms else "")
        data = [r for r in data if _c(cols, r, i_mn) == keep]
    return cols, data


def owned(cols: Cols, rows: Sequence, tokens=("CARLOS", "HIDALGO")) -> list:
    i = cols.need("owner", "owner & office", "owner name", "owner")
    return [r for r in rows if all(t in _c(cols, r, i).upper() for t in tokens)]


def fold(history: Dict[str, Dict[str, list]], day: dt.date, cols: Cols, rows: Sequence) -> None:
    """Add one export to {line id: {column: [(first day with this value, value), ...]}}."""
    i_id = cols.find("spe.name")
    ix = {n: cols.find(n) for n in TRACKED}
    for r in rows:
        key = _c(cols, r, i_id) if i_id is not None else ""
        if not key:
            continue
        h = history.setdefault(key, {})
        for n, i in ix.items():
            v = _c(cols, r, i) if i is not None else ""
            seq = h.setdefault(n, [])
            if not seq or seq[-1][1] != v:
                seq.append((day, v))


def hist_text(seq: Sequence[Tuple[dt.date, str]]) -> str:
    return " > ".join("%s %s" % (d.strftime("%m/%d"), v or "-") for d, v in seq)


def lines(today: dt.date, log=print, write: bool = True) -> int:
    """--orderlog-lines."""
    from automations.nds_churn import sara_lines as SL
    from automations.nds_metrics import line_revenue as LR
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics import run as R
    files = daily_exports()
    if not files or files[-1][0] != today:
        R.pull(today, log=log)
        files = daily_exports()
    history: Dict[str, Dict[str, list]] = {}
    cols, mine = None, []
    for day, p in files:
        try:
            cols, rows = read(p)
        except Exception as e:  # noqa: BLE001
            log("[lines] %s unreadable (%s)" % (p.name, type(e).__name__))
            continue
        mine = owned(cols, rows)
        fold(history, day, cols, mine)
    log("[lines] %d export(s) %s .. %s; today's: %d line(s) on Carlos's owner"
        % (len(files), files[0][0], files[-1][0], len(mine)))
    feeds = LR.cached_feeds()
    feed_hist, _last = SL.status_history(SL.parsed_feeds(feeds, log=lambda *_a: None))
    ledger = ROL.sara_activations(log=log)
    I = ROL._cols_index(cols)
    head = (["line id", "SaraPlus activation day", "SaraPlus history"] + ["HIST " + n for n in TRACKED]
            + list(cols.header))
    out = [head]
    i_id = cols.find("spe.name")
    for r in mine:
        spm, tn = _c(cols, r, I["spm"]), _c(cols, r, I["tn"])
        k = SL.find(feed_hist, spm, tn)
        d = ledger.get(ROL.line_key(spm, tn)) or (ledger.get(ROL.line_key("", tn)) if tn else None)
        key = _c(cols, r, i_id)
        out.append([key, d.isoformat() if d else "", hist_text(feed_hist[k]) if k else ""]
                   + [hist_text(history.get(key, {}).get(n, [])) for n in TRACKED]
                   + [safe_cell(h, _c(cols, r, i)) for i, h in enumerate(cols.header)])
    log("[lines] SaraPlus feeds %d (%s .. %s); %d line(s) with a SaraPlus activation day"
        % (len(feeds), feeds[0][0] if feeds else "-", feeds[-1][0] if feeds else "-",
           sum(1 for o in out[1:] if o[1])))
    if write:
        tab = own_tab(len(out) + 5, len(head), log=log)
        if tab is not None:
            tab.update(out, "A1", value_input_option="RAW")
            log("[lines] %d line(s) x %d column(s) -> the '%s' tab of this machine's control workbook"
                % (len(out) - 1, len(head), TAB))
    return 0


# ---------------------------------------------------------------- every owner ----

def _days(counter: Dict[dt.date, int], since: dt.date) -> str:
    return ", ".join("%s=%d" % (d.strftime("%a %m/%d"), n) for d, n in sorted(counter.items()) if d >= since) or "none"


def day_report(label: str, cols: Cols, rows: Sequence, today: dt.date, log=print, since_days: int = 24,
               owners: int = 12) -> dict:
    """Counts only: lines per activation day, the deposit against the posting, the newest date per column."""
    since = today - dt.timedelta(days=since_days)
    i_st = cols.find("dtr status (enriched)", "dtr status")
    i_act = cols.find("dtr active date", "activatoin date (order log)", "activatoin date", "activation date")
    i_post = cols.find("spe.dtr posted date (copy)", "spe.dtr posted date", "posted date")
    i_sd = cols.find("dtr status date", "status date")
    i_spe, i_os, i_dd = cols.find("spe.status"), cols.find("order status"), cols.find("cl.dd date")
    i_own = cols.find("owner & office", "owner name", "owner")
    i_prod = cols.find("product type (broken out)", "product type")
    g = lambda r, i: _c(cols, r, i) if i is not None else ""   # noqa: E731
    log("[days] == %s: %d line(s), %d owner(s); columns: status=%r active=%r posted=%r status date=%r "
        "saraplus=%r order status=%r deposit=%r" % ((label, len(rows), len({g(r, i_own) for r in rows}))
        + tuple(cols.header[i] if i is not None else None for i in (i_st, i_act, i_post, i_sd, i_spe, i_os, i_dd))))
    for name, i in (("activation day", i_act), ("posted day", i_post)):
        if i is None:
            continue
        c = collections.Counter(_parse_date(g(r, i)) for r in rows)
        c.pop(None, None)
        log("[days] %s: lines per %s (%s): %s; newest %s" % (label, name, cols.header[i], _days(c, since),
                                                             max(c) if c else "-"))
    if i_sd is not None and i_st is not None:
        by = collections.defaultdict(collections.Counter)
        for r in rows:
            d = _parse_date(g(r, i_sd))
            if d:
                by[g(r, i_st) or "(blank)"][d] += 1
        for st, c in sorted(by.items(), key=lambda kv: -sum(kv[1].values()))[:9]:
            log("[days] %s: Status Date of %s lines: %s; newest %s" % (label, st, _days(c, since), max(c)))
    for name, i in (("order day", cols.find("sp.order date (copy)", "sp.order date", "order date")),):
        if i is not None:
            c = collections.Counter(_parse_date(g(r, i)) for r in rows)
            c.pop(None, None)
            log("[days] %s: lines per %s: %s" % (label, name, _days(c, since)))
    posted = lambda r: bool(g(r, i_act) or g(r, i_post))   # noqa: E731
    out = {"lines": len(rows)}
    if i_dd is not None:
        wk = collections.defaultdict(collections.Counter)
        for r in rows:
            d = _parse_date(g(r, i_dd))
            if d:
                wk[d]["paid"] += 1
                wk[d]["posted"] += posted(r)
        log("[days] %s: deposit week: lines paid / of them posted / NOT posted: " % label
            + ", ".join("%s: %d / %d / %d" % (d.strftime("%m/%d"), c["paid"], c["posted"], c["paid"] - c["posted"])
                        for d, c in sorted(wk.items())[-8:]))
        own = collections.defaultdict(collections.Counter)
        for r in rows:
            o = own[g(r, i_own).split("[")[0].strip()]
            o["lines"] += 1
            if g(r, i_dd) and not posted(r):
                o["paid_np"] += 1
            if g(r, i_spe).lower() == "active" and not posted(r):
                o["act_np"] += 1
        log("[days] %s: owners, paid but not posted / SaraPlus Active not posted: " % label
            + ", ".join("%s %d / %d" % (k[:22], c["paid_np"], c["act_np"])
                        for k, c in sorted(own.items(), key=lambda kv: -kv[1]["paid_np"])[:owners])
            + "; owners with any: %d of %d" % (sum(1 for c in own.values() if c["paid_np"]), len(own)))
        np = [r for r in rows if g(r, i_dd) and not posted(r)]
        ok = [r for r in rows if g(r, i_dd) and posted(r)]
        out["paid_not_posted"] = len(np)
        fill = []
        for i, h in enumerate(cols.header):
            a = sum(1 for r in np if g(r, i)) / max(1, len(np))
            b = sum(1 for r in ok if g(r, i)) / max(1, len(ok))
            if abs(a - b) >= 0.15:
                fill.append("%s %d%% vs %d%%" % (h, round(a * 100), round(b * 100)))
        log("[days] %s: columns filled differently, paid NOT posted (%d) vs paid + posted (%d): %s"
            % (label, len(np), len(ok), "; ".join(fill) or "none"))
        for name, i in (("DTR Status", i_st), ("spe.Status", i_spe), ("Order Status", i_os)):
            if i is not None:
                log("[days] %s: %s of paid NOT posted: %s | paid + posted: %s" % (
                    label, name, dict(collections.Counter(g(r, i) or "(blank)" for r in np).most_common(8)),
                    dict(collections.Counter(g(r, i) or "(blank)" for r in ok).most_common(8))))
    if i_os is not None:
        x = collections.Counter((g(r, i_os) or "(blank)", "posted" if posted(r) else "not posted",
                                 "paid" if i_dd is not None and g(r, i_dd) else "not paid") for r in rows
                                if i_prod is None or "WIRELESS" in (g(r, i_prod).upper() or "WIRELESS"))
        log("[days] %s: Order Status x posted x paid (wireless): %s" % (
            label, "; ".join("%s=%d" % (" + ".join(k), n) for k, n in x.most_common(16))))
    return out


def days(today: dt.date, log=print) -> int:
    """--orderlog-days."""
    from automations.nds_metrics import run as R
    files = [f for f in daily_exports() if f[0] == today]
    if not files:
        R.pull(today, log=log)
        files = [f for f in daily_exports() if f[0] == today]
    cols, rows = read(files[-1][1])
    day_report("NDS", cols, rows, today, log=log)
    mine = owned(cols, rows)
    if mine:
        day_report("NDS Carlos", cols, mine, today, log=log)
    root = OUT_DIR.parent
    for label, pat in (("D2D", "fiber_metrics/d2d_orderlog_%s.csv" % today.isoformat()),
                       ("B2B", "att_order_log/_crosstab/orderlog_*.csv")):
        hits = sorted(root.glob(pat), key=lambda p: p.stat().st_mtime)
        if not hits:
            log("[days] %s: no copy on this machine (%s)" % (label, pat))
            continue
        p = hits[-1]
        try:
            from automations.commission_sheet.sources import read_crosstab
            grid = read_crosstab(p)
            hi = next(i for i, r in enumerate(grid[:25]) if any(str(c).strip().lower() in ("rep", "rep name")
                                                                for c in r))
            c2 = Cols(grid[hi])
            data = [r for r in grid[hi + 1:] if any(str(c).strip() for c in r)]
            log("[days] %s: %s, saved %s" % (label, p.name,
                                             dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%m/%d %H:%M")))
            day_report(label, c2, data, today, log=log)
        except Exception as e:  # noqa: BLE001
            log("[days] %s: %s unreadable (%s: %s)" % (label, p.name, type(e).__name__, str(e)[:120]))
    return 0


def entry(args: Sequence[str]) -> int:
    today = dt.date.today()
    kept: List[str] = []

    def say(m):
        kept.append(str(m))
        print(m, flush=True)
    if "--orderlog-lines" in args:
        rc = lines(today, log=say)
    else:
        rc = days(today, log=say)
        tab = own_tab(len(kept) + 5, 1, log=say)
        if tab is not None:
            tab.update([[k[:4000]] for k in kept], "A1", value_input_option="RAW")
    print("=== done ===", flush=True)
    return rc
