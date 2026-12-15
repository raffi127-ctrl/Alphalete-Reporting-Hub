"""Tableau is down: today's NDS order log, made from the last one Tableau gave us + this morning's SaraPlus.

Carlos 2026-12-15: "A lot of the reports can't be done right now because Tableau is down, but can you try and do as
many of the reports as possible based off of Sara Plus reporting? Send that through the NDS metrics thread and in a
morning file text chain. Once Tableau is up and running, redo everything." (The whole morning died at the first step:
every NDS board reads one Tableau export, and Tableau answered it with its sign-in page.)

SaraPlus cannot replace that export by itself -- it has no activation date, no in / out of footprint, no rep tier, no
deposit date, and its line report only reaches back 31 days. But yesterday's export has all of that for every line
sold before it was pulled. So the stand-in is:

    the newest real export (SCI's own copy), Carlos's owner only
      + every line's status brought to this morning's SaraPlus
          Active, not posted by AT&T yet  -> Posted on SaraPlus's activation day (line_revenue's ledger: the first
                                             morning it showed Active, less the feed's two-day lag)
          Disconnected                    -> Disconnected on the day SaraPlus first showed it, less the same lag
          Cancelled, never posted         -> Canceled, the same way
      + a row for every line sold since (SaraPlus's wireless report; Internet Air off its Sales Order History), in or
        out of footprint by where the rep's knocks were that day (footprint.py, the live sales text's rule)

It is written as today's export (nds_orderlog_<date>.csv) with a marker beside it (....from_sara.json). Only a run that
asks for it reads it (`nds_metrics --from-sara`, `nds_churn --from-sara`): any other reader still goes to Tableau, and
the first pull Tableau answers replaces the file and drops the marker (run.pull). Nothing here reaches another owner's
numbers -- Carlos's SaraPlus login only shows his own office.

    lucy rerun nds_metrics --sara-check            # READ-ONLY: the same thing built for the last days Tableau DID
                                                   # answer, next to the real export
    lucy rerun nds_metrics --from-sara --no-post   # build the boards, post nothing
    lucy rerun nds_metrics --from-sara             # the thread + the morning file pages
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import io
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics import sara_fill
from automations.nds_metrics.run import OUT_DIR, Cols, _parse_date

ENV = "NDS_FROM_SARA"         # set by --from-sara; an env var because `python -m ...run` is __main__ and the boards
                              # import the runner a second time, so a module flag would not reach them
BASE_DAYS = 7                 # how old the last real export may be
WORDS = "SaraPlus, Tableau is down"
SOLD_SINCE = "SaraPlus, sold since"            # the source cell of a line this module adds ...
LATE = "SaraPlus, not on Tableau yet"         # ... and of one added to Tableau's own export (late_orders)
POSTED, DEAD = sara_fill.POSTED_WORDS, sara_fill.DEAD_WORDS
OWNER = ("CARLOS", "HIDALGO")

# role -> the export's headers, the names every reader looks up (order_log_columns keeps the pre-12/1 ones)
FIELDS = {
    "owner": ("owner & office", "owner"), "rep": ("rep",), "rep_no": ("rep.rep number",),
    "od": ("sp.order date (copy)", "sp.order date", "order date"), "cust": ("customer name",),
    "prod": ("product type (broken out)", "product type"), "tn": ("spe.tn",), "tn_type": ("spe.tn type", "tn type"),
    "wt": ("spe.wireless type", "wireless type"), "dev": ("device description",), "wip": ("wireless installment plan",),
    "pkg": ("package",), "dtr": ("dtr status",), "spe": ("spe.status",), "both": ("status (dtr, else saraplus)",),
    "act": ("dtr active date",), "posted": ("spe.dtr posted date",), "sdate": ("dtr status date", "status date"),
    "spm": ("sp.spm number", "spm number"), "line": ("spe.name",), "ifoof": ("if/oof",), "abp": ("auto bill pay",),
    "ban": ("spe.account ban", "account ban"), "measure": ("measure names",), "value": ("measure values",),
    "install": ("spe.install date",), "zip": ("customer zip simple",),
}


def on() -> bool:
    """Is this run working off the SaraPlus stand-in?"""
    return os.environ.get(ENV) == "1"


# ------------------------------------------------------------------ files ----

def day_path(day: dt.date) -> Path:
    return OUT_DIR / ("nds_orderlog_%s.csv" % day.isoformat())


def mark_path(day: dt.date) -> Path:
    return OUT_DIR / ("nds_orderlog_%s.from_sara.json" % day.isoformat())


def is_standin(day: dt.date) -> bool:
    """Is the day's order log on disk the SaraPlus one?"""
    return mark_path(day).exists()


def clear(day: dt.date) -> None:
    """Tableau answered: the day's file is the real one again."""
    if mark_path(day).exists():
        mark_path(day).unlink()


def base_export(day: dt.date) -> Optional[Tuple[dt.date, Path]]:
    """(its day, file): the newest export Tableau really gave us before `day` -- SCI's own copy when the day's file
    was filled from SaraPlus (sara_fill keeps it as nds_raw_orderlog_...)."""
    for back in range(1, BASE_DAYS + 1):
        d = day - dt.timedelta(days=back)
        p = day_path(d)
        if is_standin(d):
            continue
        for cand in (sara_fill.raw_path(p), p):
            if cand.exists() and cand.stat().st_size > 5000:
                return d, cand
    return None


# ---------------------------------------------------------------- SaraPlus ----

def feed(day: dt.date, log=print) -> List[dict]:
    """The day's wireless report, a dict a line (line_revenue.parse_feed), plus the orders older than its 31 days off
    the day's long audit pull when there is one (wireless_pull --audit)."""
    from automations.nds_metrics import line_revenue as LR
    from automations.nds_metrics import wireless_pull as WP
    f = WP.cached(day)
    if not f:
        raise RuntimeError("no SaraPlus wireless report cached for %s -- rerun nds_wireless_pull" % day)
    lines = LR.parse_feed(f.read_bytes())
    if not lines:
        raise RuntimeError("%s: no lines in it" % f.name)
    have = {ln["order_id"] for ln in lines}
    n = len(lines)
    long_pull = OUT_DIR / ("nds_wireless_audit_%s.html" % day.isoformat())
    if long_pull.exists():
        lines = lines + [ln for ln in LR.parse_feed(long_pull.read_bytes()) if ln["order_id"] not in have]
    log("[sara-log] SaraPlus %s: %d line(s)%s" % (day, n, " + %d older one(s) off %s" % (len(lines) - n, long_pull.name)
                                                 if len(lines) > n else ""))
    return lines


def soh(day: dt.date) -> Tuple[Dict[str, int], List[List[str]]]:
    """(header index, rows) of the day's cached Sales Order History, every rep."""
    p = OUT_DIR / ("nds_soh_%s.csv" % day.isoformat())
    if not p.exists():
        return {}, []
    rows = list(csv.reader(io.StringIO(p.read_bytes().decode("utf-8-sig", errors="replace"))))
    return ({str(h).strip(): i for i, h in enumerate(rows[0])}, rows[1:]) if rows else ({}, [])


def _order(v) -> str:
    return str(v or "").strip().upper()


def _digits(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ""


def ledger(day: dt.date, lines: Sequence[dict], log=print) -> Tuple[Dict[int, dt.date], Dict[int, dt.date]]:
    """({position in `lines`: activation day}, {position: day it died}) off every morning's report up to `day` --
    line_revenue's ledger and its two-day lag, never before the order was placed (an activation the number earned on
    an older order is not this line's)."""
    from automations.nds_metrics import line_revenue as LR
    from automations.sp_order_log import wireless_lines as WL
    quiet = lambda *_a, **_k: None   # noqa: E731
    ix, rows = soh(day)
    active, cancel = LR.soh_dates(ix, rows) if rows else ({}, {})
    state, _fd, _ls = LR.replay([f for f in LR.cached_feeds() if f[0] <= day], active, log=quiet, save=False)
    act: Dict[int, dt.date] = {}
    dead: Dict[int, dt.date] = {}
    for i, ln in enumerate(lines):
        rec, low, od = state.get(WL.line_key(ln)), ln["line_status"].lower(), _parse_date(ln["order_date"])
        a = LR.activation_date(rec, LR._iso(active.get(ln["order_id"])))
        if a and od and a < od:                     # the lag ran past the sale day, or the number sat on an older order
            a = od if (rec or {}).get("order_id") == ln["order_id"] else None
        if a and (low == "active" or "disconnect" in low):
            act[i] = a
        d = LR.dead_date(rec, low, cancel.get(ln["order_id"]))
        if d:
            dead[i] = max(d, od) if od else d
    log("[sara-log] ledger: %d of %d line(s) with an activation day, %d dead (%d order(s) on the Sales Order History)"
        % (len(act), len(lines), len(dead), len(rows)))
    return act, dead


# --------------------------------------------------------------- the rows ----

class _Sheet:
    """The export's rows by role; every write lands on every column that says the same thing."""

    def __init__(self, header: Sequence[str]):
        cols = Cols(list(header))
        self.n = len(header)
        self.ix = {k: cols.find(*c) for k, c in FIELDS.items()}
        if self.ix["dev"] is None:
            self.ix["dev"] = cols.find("spe.phone", "device")
        for k in ("rep", "od", "dtr", "spe", "tn", "spm"):
            if self.ix[k] is None:
                raise RuntimeError("the export has no %s column (%s)" % (k, ", ".join(FIELDS[k])))

    def get(self, r, k) -> str:
        i = self.ix[k]
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    def put(self, r, k, v) -> None:
        i = self.ix[k]
        if i is None:
            return
        while len(r) <= i:
            r.append("")
        r[i] = v

    def status(self, r, dtr=None, spe=None) -> None:
        if spe is not None:
            self.put(r, "spe", spe)
        if dtr is not None:
            self.put(r, "dtr", dtr)
            self.put(r, "both", dtr)

    def activated(self, r, d: dt.date) -> None:
        self.put(r, "act", sara_fill._date_str(d))
        self.put(r, "posted", sara_fill._date_str(d))


def _device(ln: dict) -> str:
    """The Device Description Tableau would carry: AT&T's own device by name, BYOD for the customer's own phone
    (nds_churn.compute.is_byod reads ' - ' in the name as AT&T's)."""
    from automations.nds_metrics import line_revenue as LR
    dev = str(ln.get("device") or "").strip()
    if " - " in dev and "byod" not in dev.lower():
        return dev
    return "BYOD" if LR.is_byod(ln) else dev


def _tn_type(ln: dict) -> str:
    t = str(ln.get("line_type") or "").strip()
    return "Port" if t.lower() in ("byod", "") else t


def _merge_status(sh: _Sheet, r, ln: dict, act: Optional[dt.date], dead: Optional[dt.date]) -> str:
    """One export row brought to SaraPlus's status. -> what changed ('' = nothing the boards count). AT&T's own word
    stands once it has posted or closed the line, except a posted line SaraPlus shows Disconnected."""
    word = " ".join(str(ln.get("line_status") or "").split())
    low, dtr = word.lower(), sh.get(r, "dtr").lower()
    if word:
        sh.status(r, spe=word)
    if dtr in DEAD:
        return ""
    if "disconnect" in low:
        if dtr not in POSTED and act:
            sh.activated(r, act)
        sh.status(r, dtr="Disconnected")
        sh.put(r, "sdate", sara_fill._date_str(dead) if dead else "")
        return "disconnected"
    if dtr in POSTED:
        return ""
    if low == "active":
        if act and act >= sara_fill.FILL_FROM:
            sh.status(r, dtr="Posted")
            sh.activated(r, act)
            return "activated"
        return "active, not dated" if not act else "active before %s" % sara_fill.FILL_FROM.strftime("%m/%d")
    if "cancel" in low:
        sh.status(r, dtr="Canceled")
        sh.put(r, "sdate", sara_fill._date_str(dead) if dead else "")
        return "canceled"
    return ""


def pair(sh: _Sheet, rows: Sequence[list], lines: Sequence[dict]) -> Tuple[Dict[int, int], List[int]]:
    """({row number: feed line number}, the feed lines no row has). Order id + phone number; else the number alone
    when SaraPlus files it under an order id the export does not know and the export under one SaraPlus does not (SPM
    orders); else the leftovers of one order when both sides have the same count (a number AT&T had not given yet)."""
    by_key: Dict[tuple, int] = {}
    by_tn: Dict[str, List[int]] = collections.defaultdict(list)
    for i, ln in enumerate(lines):
        tn = _digits(ln.get("tn"))
        if tn:
            by_key.setdefault((_order(ln["order_id"]), tn), i)
            by_tn[tn].append(i)
    rows_orders = {_order(sh.get(r, "spm")) for r in rows}
    feed_orders = {_order(ln["order_id"]) for ln in lines}
    # the export is long (a row per measure): the rows of one line move together
    groups: Dict[tuple, List[int]] = collections.OrderedDict()
    for n, r in enumerate(rows):
        key = (_order(sh.get(r, "spm")), _digits(sh.get(r, "tn")), sh.get(r, "line") or "row%d" % n)
        groups.setdefault(key, []).append(n)
    hit: Dict[int, int] = {}
    used, left = set(), collections.defaultdict(list)
    for (spm, tn, _line), ns in groups.items():
        i = by_key.get((spm, tn)) if tn else None
        if i is None and tn and spm not in feed_orders:
            alone = [j for j in by_tn.get(tn, ()) if _order(lines[j]["order_id"]) not in rows_orders]
            i = alone[0] if len(alone) == 1 else None
        if i is None or i in used:
            left[spm].append(ns)
            continue
        used.add(i)
        for n in ns:
            hit[n] = i
    free = collections.defaultdict(list)
    for i, ln in enumerate(lines):
        if i not in used:
            free[_order(ln["order_id"])].append(i)
    for spm, gs in left.items():
        cand = free.get(spm) or []
        if spm and len(cand) == len(gs):
            for ns, i in zip(gs, cand):
                used.add(i)
                for n in ns:
                    hit[n] = i
    return hit, [i for i in range(len(lines)) if i not in used]


def _modal(values) -> str:
    c = collections.Counter(v for v in values if v)
    return c.most_common(1)[0][0] if c else ""


def rebuild(header: Sequence[str], rows: Sequence[Sequence[str]], lines: Sequence[dict], act: Dict[int, dt.date],
            dead: Dict[int, dt.date], footprint=None, air: Sequence[dict] = (), since: Optional[dt.date] = None
            ) -> Tuple[List[str], List[list], collections.Counter]:
    """The export's rows on Carlos's owner + SaraPlus -> (header, rows, what was done). Pure. `footprint(login, day)`
    = 'IF' / 'OOF' for a line sold since the export; `air` = air_orders(); `since` = the first sale day a line may be
    added for (default: the last one on the export)."""
    from automations.nds_metrics import line_revenue as LR
    from automations.nds_metrics import revenue_extras as RX
    from automations.nds_metrics.log_revenue import pretty
    sh = _Sheet(header)
    mine = [list(r) for r in rows if all(t in sh.get(r, "owner").upper() for t in OWNER)]
    if not mine:
        raise RuntimeError("the last export has no line on Carlos's owner")
    c: collections.Counter = collections.Counter()
    source = [""] * len(mine)
    wireless = [n for n, r in enumerate(mine) if "AIR" not in sh.get(r, "prod").upper() and "INTERNET" not in sh.get(r, "prod").upper()]
    hit, new = pair(sh, [mine[n] for n in wireless], lines)
    done = set()
    for k, i in hit.items():
        n = wireless[k]
        what = _merge_status(sh, mine[n], lines[i], act.get(i), dead.get(i))
        if not sh.get(mine[n], "tn") and lines[i].get("tn"):
            sh.put(mine[n], "tn", lines[i]["tn"])
        if what in ("activated", "disconnected", "canceled"):
            source[n] = "SaraPlus"
        if what and i not in done:
            c[what] += 1
        done.add(i)
    c["matched"] = len(done)
    c["not on SaraPlus's report"] = len({sh.get(mine[n], "line") or n for k, n in enumerate(wireless) if k not in hit})

    # ---- lines sold since the export
    last = since or max((d for d in (_parse_date(sh.get(r, "od")) for r in mine) if d), default=None)
    known = {_order(sh.get(r, "spm")) for r in mine}
    reps = [n for n, _k in collections.Counter(sh.get(r, "rep") for r in mine).most_common() if n]
    rep_no = {n: _modal(sh.get(r, "rep_no") for r in mine if sh.get(r, "rep") == n) for n in reps}
    owner = _modal(sh.get(r, "owner") for r in mine)
    measures = [m for m, _n in collections.Counter(sh.get(r, "measure") for r in mine).most_common() if m] or [""]

    def add(fields: dict, login: str, day: Optional[dt.date]) -> None:
        rep = RX.match_rep(login, reps) or pretty(login)
        for m in measures:
            r = [""] * sh.n
            for k, v in {"owner": owner, "rep": rep, "rep_no": rep_no.get(rep, ""), "measure": m, "value": "1",
                         "od": day.strftime("%m/%d/%Y") if day else "", **fields}.items():
                sh.put(r, k, v)
            sh.put(r, "both", sh.get(r, "dtr") or sh.get(r, "spe"))
            mine.append(r)
            source.append(SOLD_SINCE)

    for i in new:
        ln = lines[i]
        day = _parse_date(ln["order_date"])
        if day is None or (last and day < last):
            c["older, never on Tableau's log (left out)"] += 1
            continue
        if _order(ln["order_id"]) in known:
            c["extra line on an order Tableau has (left out)"] += 1
            continue
        _amt, kind = LR.price_line(ln)
        if kind == "air":                      # an Air's line here too would count it twice (line_revenue's rule)
            continue
        login = ln.get("salesperson") or ""
        word = " ".join(str(ln.get("line_status") or "").split())
        hay = " ".join(str(ln.get(k) or "") for k in ("device_type", "device", "line_type")).lower()
        dev = _device(ln)
        f = {"cust": ln.get("customer") or "", "prod": "WIRELESS", "tn": ln.get("tn") or "", "tn_type": _tn_type(ln),
             "wt": ("Wearable" if "watch" in hay or "wearable" in hay else "Tablet") if kind == "tablet" else "Phone",
             "dev": dev, "wip": "BYOD" if dev == "BYOD" else "Pending", "pkg": ln.get("plan") or "",
             "spe": word, "spm": ln["order_id"], "line": "SARA-%s-%s" % (ln["order_id"], ln.get("line_idx") or i),
             "ifoof": footprint(login, day) if footprint else "OOF"}
        add(f, login, day)
        for r in mine[-len(measures):]:
            what = _merge_status(sh, r, ln, act.get(i), dead.get(i))
            sh.put(r, "both", sh.get(r, "dtr") or sh.get(r, "spe"))
        c["sold since"] += 1
        c["sold since %s" % day.strftime("%m/%d")] += 1
        if what == "canceled":
            c["sold since, canceled"] += 1

    # ---- Internet Air: the Sales Order History carries it, the wireless report does not
    by_air = collections.defaultdict(list)
    for n, r in enumerate(mine):
        if "AIR" in sh.get(r, "prod").upper():
            by_air[_order(sh.get(r, "spm"))].append(n)
    for a in air:
        ns = by_air.get(_order(a["order_id"]))
        day = _parse_date(a["order_date"])
        low, inst = a["status"].lower(), a["installed"]
        if not ns:
            if day is None or (last and day < last) or _order(a["order_id"]) in known:
                continue
            add({"cust": a["customer"], "prod": "AIR", "pkg": "AT&T Internet Air", "abp": a["abp"], "spe": a["status"],
                 "spm": a["order_id"], "line": "SARA-%s-AIR" % a["order_id"], "wip": "", "ifoof": "OOF"}, a["rep"], day)
            ns = list(range(len(mine) - len(measures), len(mine)))
            c["Air sold since"] += 1
        moved = ""
        for n in ns:
            r, dtr = mine[n], sh.get(mine[n], "dtr").lower()
            if dtr in DEAD:
                continue
            if "cancel" in low or "disconnect" in low:
                sh.status(r, dtr="Disconnected" if dtr in POSTED else "Canceled", spe=a["status"])
                sh.put(r, "sdate", sara_fill._date_str(a["canceled"]) if a["canceled"] else "")
                moved = "Air gone"
            elif low == "active" and inst and dtr not in POSTED:
                sh.status(r, dtr="Posted", spe=a["status"])
                sh.activated(r, inst)
                moved = "Air activated"
            if moved and not source[n]:
                source[n] = "SaraPlus"
        if moved:
            c[moved] += 1
    out = []
    for r, s in zip(mine, source):
        r = r + [""] * (sh.n - len(r))
        out.append(r[:sh.n] + [s])
    return list(header) + [sara_fill.SOURCE_COL], out, c


def air_orders(ix: Dict[str, int], rows: Sequence[Sequence[str]]) -> List[dict]:
    """The Internet Air sales on the Sales Order History."""
    g = lambda r, h: str(r[ix[h]]).strip() if h in ix and ix[h] < len(r) and r[ix[h]] else ""   # noqa: E731
    out = []
    for r in rows:
        if "air" not in g(r, "Internet Package").lower() or not (g(r, "Internet Status") or g(r, "Internet Install Date")):
            continue
        out.append({"order_id": g(r, "Order ID"), "rep": g(r, "User Name"), "order_date": g(r, "Order Date"),
                    "customer": g(r, "Customer Name"), "status": g(r, "Internet Status") or "Pending",
                    "installed": _parse_date(g(r, "Internet Install Date")),
                    "canceled": _parse_date(g(r, "Internet Cancel Date")), "abp": g(r, "ABP").upper()[:1]})
    return out


def footprints(log=print):
    """footprint(login, day) for the lines sold since: where that rep's knocks were that day."""
    from automations.nds_metrics import footprint as F
    rows, days = None, {}
    try:
        from automations.vantura_slack_sales import run as V
        _ws, g = V.board_grid("B2B")
        rows = V.campaign_rows(g, "B2B")
    except Exception as e:  # noqa: BLE001 -- names alone then
        log("[sara-log] NDS Sales Board not read for names (%s)" % type(e).__name__)

    def of(login: str, day: dt.date) -> str:
        if day not in days:
            days[day] = F.today_footprints(day, rows, log=log)
        return F.of(login, days[day], rows, day)
    return of


# ---------------------------------------------------------------- late orders ----

def _last_sale(header: Sequence[str], rows: Sequence[Sequence[str]], day: dt.date) -> Optional[dt.date]:
    """The last day before `day` Carlos's office has a sale on the export."""
    sh = _Sheet(header)
    return max((d for d in (_parse_date(sh.get(r, "od")) for r in rows if all(t in sh.get(r, "owner").upper() for t in OWNER))
                if d and d < day), default=None)


def late_orders(header: Sequence[str], rows: Sequence[Sequence[str]], lines: Sequence[dict], act: Dict[int, dt.date],
                dead: Dict[int, dt.date], day: dt.date, footprint=None, log=print) -> List[list]:
    """The orders SaraPlus has and Tableau's OWN export of `day` does not yet, as rows for it (source cell LATE).
    Pure; `lines` = the day's SaraPlus lines sold before it.

    2026-12-15: Tableau's first answer after the outage (4:42pm) had 5 of Monday's 6 orders, so the redone Revenue Board
    said $3,997 for a $4,749 week, under boards that had it right off SaraPlus. Only the last sale day on the export
    before `day`, and later, is looked at: an older order it never had is another campaign's. An order the export may
    carry under an id SaraPlus does not know, with no number on it to tell, is left alone: same rep, same day, same
    line count."""
    sh, since = _Sheet(header), _last_sale(header, rows, day)
    if since is None:
        return []
    _h, out, _c = rebuild(header, rows, lines, act, dead, footprint=footprint, since=since)
    by_order: Dict[str, List[list]] = collections.OrderedDict()
    for r in out:
        if r[-1] == SOLD_SINCE:
            by_order.setdefault(_order(sh.get(r, "spm")), []).append(r)
    if not by_order:
        return []
    ids, numbers = {_order(ln["order_id"]) for ln in lines}, {_digits(ln.get("tn")) for ln in lines} - {""}
    alone: Dict[tuple, set] = collections.defaultdict(set)
    for r in rows:
        if all(t in sh.get(r, "owner").upper() for t in OWNER) and _order(sh.get(r, "spm")) not in ids:
            alone[(sh.get(r, "rep"), _parse_date(sh.get(r, "od")), _order(sh.get(r, "spm")))].add(
                (sh.get(r, "line"), _digits(sh.get(r, "tn")) in numbers))
    maybe = collections.Counter((rep, day, len(ls)) for (rep, day, _spm), ls in alone.items()
                                if not any(known for _line, known in ls))
    late: List[list] = []
    for spm, rs in by_order.items():
        n = len({sh.get(r, "line") for r in rs})
        key = (sh.get(rs[0], "rep"), _parse_date(sh.get(rs[0], "od")), n)
        if maybe[key]:
            maybe[key] -= 1
            log("[sara-log] order %s (%d line(s), %s) may be on Tableau under another id -- left alone"
                % (spm, n, key[1]))
            continue
        late += [r[:-1] + [LATE] for r in rs]
        log("[sara-log] Tableau does not have order %s yet: %d line(s) sold %s added from SaraPlus" % (spm, n, key[1]))
    return late


def late_for(header: Sequence[str], rows: Sequence[Sequence[str]], day: dt.date, log=print, footprint=None) -> List[list]:
    """late_orders off the day's own SaraPlus report; [] when there is none."""
    from automations.nds_metrics import wireless_pull as WP
    quiet = lambda *_a, **_k: None   # noqa: E731
    if not WP.cached(day):
        return []
    lines = [ln for ln in feed(day, log=quiet) if (_parse_date(ln["order_date"]) or day) < day]
    since, sh = _last_sale(header, rows, day), _Sheet(header)
    have = {_order(sh.get(r, "spm")) for r in rows}
    if since is None or not any(_order(ln["order_id"]) not in have and _parse_date(ln["order_date"]) >= since for ln in lines):
        return []                              # every normal morning: nothing else is read
    act, dead = ledger(day, lines, log=quiet)
    return late_orders(header, rows, lines, act, dead, day, footprint=footprint or footprints(log=quiet), log=log)


# -------------------------------------------------------------------- build ----

def _read(path: Path) -> Tuple[List[str], List[list]]:
    """(header, data rows) of an export as Tableau sent it: without the source column when only the filled copy was
    kept, and without what SaraPlus added to it."""
    from automations.office_metrics import nds_orderlog as NO
    grid = NO._read_csv(path)
    hi = next(i for i, r in enumerate(grid) if any(str(x).strip().lower() == "rep" for x in r))
    header, rows = [str(h).strip() for h in grid[hi]], grid[hi + 1:]
    if header and header[-1].lower() == sara_fill.SOURCE_COL.lower():
        rows = [r[:len(header) - 1] for r in rows if not (len(r) == len(header) and r[-1] == LATE)]
        header = header[:-1]
    return header, rows


def make(day: dt.date, log=print, footprint=None):
    """-> (header, rows, counts, (base day, base file)) for `day`; nothing written."""
    base = base_export(day)
    if not base:
        raise RuntimeError("no real order log from the last %d days to start from" % BASE_DAYS)
    header, rows = _read(base[1])
    lines = feed(day, log=log)
    act, dead = ledger(day, lines, log=log)
    h, out, c = rebuild(header, rows, lines, act, dead, footprint=footprint, air=air_orders(*soh(day)))
    log("[sara-log] %s = Tableau's %s log + SaraPlus: %s" % (day, base[0], ", ".join("%s %d" % kv for kv in sorted(c.items()))))
    return h, out, c, base


def build(day: dt.date, log=print) -> Path:
    """Write the day's stand-in (and its marker). Never over a real export."""
    from automations.nds_metrics import wireless_pull as WP
    out = day_path(day)
    if out.exists() and not is_standin(day):
        raise RuntimeError("%s is Tableau's own -- nothing to stand in for" % out.name)
    header, rows, c, base = make(day, log=log, footprint=footprints(log=log))
    buf = io.StringIO()
    csv.writer(buf).writerows([header] + rows)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(buf.getvalue().encode("utf-8"))
    mark_path(day).write_text(json.dumps({"built": dt.datetime.now().isoformat(timespec="seconds"), "base": base[1].name,
                                          "counts": dict(c)}, indent=1))
    tmp.replace(out)
    at = WP.cached(day).stat().st_mtime         # "SaraPlus pulled 6:10am" on the pictures is this file's time
    os.utime(out, (at, at))
    return out


def words(text: str) -> str:
    """A picture's source line, saying SaraPlus when this run stands in for Tableau."""
    if not on():
        return text
    return (text.replace("Tableau's NDS-SN order log", WORDS).replace("Tableau's order log", WORDS)
            .replace("from the D2D order log", "from " + WORDS)
            .replace("Order log pulled", "SaraPlus pulled").replace("export pulled", "SaraPlus pulled"))


# ---------------------------------------------------------------- the check ----

def _figures(cols, rows, day: dt.date) -> dict:
    """What the boards would say off these rows on `day`."""
    from automations.nds_metrics import log_revenue as LV
    from automations.nds_metrics import revenue_extras as RX
    from automations.nds_metrics import run as R
    quiet = lambda *_a, **_k: None   # noqa: E731
    i_od = cols.need("order date", "sp.order date (copy)", "sp.order date", "order date")
    sold = collections.Counter(_parse_date(R._c(cols, r, i_od)) for r in rows)
    res = LV.compute(cols, rows, day)
    n = LV.count_tables(res)
    asof = RX.board_day(day)
    _mon, _asof, reps = R.week_figures(cols, rows, asof, log=quiet)
    return {"sold": sold, "weeks": {w: (res["tables"][w]["label"], res["tables"][w]["totals"], n[w]["totals"]) for w in ("last", "this")},
            "board": (sum(r["customers"] for r in reps), sum(r["lines"] for r in reps), sum(r["revenue"] for r in reps))}


def check(today: dt.date, days: int = 4, log=print) -> int:
    """READ-ONLY: the stand-in built for each of the last `days` days that has a real export, next to that export."""
    from automations.nds_metrics import run as R
    quiet = lambda *_a, **_k: None   # noqa: E731
    fp = footprints(log=quiet)
    for back in range(0, days + 1):
        day = today - dt.timedelta(days=back)
        p = day_path(day)
        if not p.exists() or is_standin(day):
            log("[sara-check] %s: no real export that day" % day)
            continue
        try:
            own = sara_fill.raw_path(p) if sara_fill.raw_path(p).exists() else p
            h0, r0 = _read(own)
            late = late_for(h0, r0, day, log=log, footprint=fp)
            log("[sara-check] %s: %d row(s) SaraPlus has that Tableau's own export did not" % (day, len(late)))
            if back == 0:
                continue
            cols, crew = R.load_crew(p, log=quiet)
            real = _figures(cols, cols.owner_lines, day)
            header, rows, c, base = make(day, log=log, footprint=fp)
            keep = next((m for m in sorted({r[Cols(header).find("measure names")] for r in rows}) if "unit count" in m.lower()), None)
            scols = Cols(header)
            srows = [r for r in rows if keep is None or r[scols.find("measure names")] == keep]
            ours = _figures(scols, srows, day)
        except Exception as e:  # noqa: BLE001 -- the other days still print
            log("[sara-check] %s FAILED: %s: %s" % (day, type(e).__name__, str(e)[:200]))
            continue
        log("[sara-check] ===== %s (from Tableau's %s log): Tableau's own | SaraPlus stand-in" % (day, base[0]))
        for d in sorted(x for x in set(real["sold"]) | set(ours["sold"]) if x and x >= day - dt.timedelta(days=9)):
            a, b = real["sold"].get(d, 0), ours["sold"].get(d, 0)
            log("[sara-check]   lines sold %s: %d | %d%s" % (d.strftime("%a %m/%d"), a, b, "" if a == b else "   <-"))
        for w in ("last", "this"):
            lab, rt, rn = real["weeks"][w]
            _l, ot, on = ours["weeks"][w]
            log("[sara-check]   %s: posted $%s (%d) | $%s (%d); canceled $%s (%d) | $%s (%d); open $%s (%d) | $%s (%d)" % (
                (lab,) + tuple(x for k in ("posted", "canceled", "pending")
                               for x in (format(rt[k], ","), rn[k], format(ot[k], ","), on[k]))))
        log("[sara-check]   Revenue Board week: %d customers, %d lines, $%s | %d customers, %d lines, $%s" % (
            real["board"][0], real["board"][1], format(int(real["board"][2]), ","),
            ours["board"][0], ours["board"][1], format(int(ours["board"][2]), ",")))
    print("=== done ===", flush=True)
    return 0
