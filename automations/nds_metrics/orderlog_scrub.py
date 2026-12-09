"""READ-ONLY: what changed in SCI's NDS Order Log, checked against SaraPlus and our pictures.

Carlos 2026-12-09: "there's a new column ... that shows active ... for some
people. I'm not really sure what changed, but go through and scrub the order
log, and cross-reference with Sara Plus and what you've been posting, and see
if you can figure out what the changes are." SCI's 11/24 email ("NDS - Tableau
Tracker Updates") added a 'Tracker Status' column to the Order Log; this finds
everything else too. It logs:

  * today's export: every column, and which ones are new or gone against the
    11/15 copy (BASELINE_1115) and every cached export still on disk;
  * for the crew's wireless lines: the values in each status column, which
    columns hold one value per REP (a rep attribute, not a line status), and
    the status columns crossed with each other;
  * SaraPlus: the export's spe.Status vs the line's status in this morning's
    SaraPlus wireless feed;
  * what we post: each line's status on the rep order log picture vs SCI's
    Tracker Status.
Nothing is written, posted or sent.
  lucy rerun nds_metrics --orderlog-scrub
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional

# The 42 columns of the 11/15 export (the mini's copy, output/nds_metrics/nds_orderlog_2026-11-15.csv).
BASELINE_1115 = [
    "Auto Bill Pay", "cl.DD Date", "Credit Score Category", "Customer Name", "Customer Zip Simple", "CX Address",
    "Device Description", "DTR Active Date", "DTR Status", "icd.Lead Rep ID", "IF/OOF", "LeadID Match Code",
    "Measure Names", "Order date to Install Date Days", "Order Status", "Owner & Office", "Package", "Phone Model",
    "Product Type (Broken Out)", "Rep", "Rep Tier Bonus Status", "rep.Rep Number", "sp.Generic SSN",
    "sp.Order Date (copy)", "sp.SPM Number", "spe.Account BAN", "SPE.DTR Current Due Date (date)",
    "spe.dtr Order Type", "spe.dtr Posted Date", "spe.Install Date", "spe.Name", "spe.Port Carrier", "spe.Status",
    "spe.TN", "spe.TN Type", "spe.Wireless Type", "Status Date", "Tech Install", "Wireless Installment Plan",
    "Past Install Date", "Voice Line Count", "Measure Values"]
# Never logged: customer / account / identity columns.
PRIVATE = re.compile(r"customer name|cx address|ssn|spe\.name|account ban|lead ?id|spe\.tn$|^tn$|phone number|email",
                     re.I)
WATCH = ("tracker status", "rep.status", "spe.status", "dtr status", "order status", "rep tier bonus status")
FILE_RE = re.compile(r"nds_orderlog_(?:(\d+)d_)?(\d{4}-\d{2}-\d{2})\.csv$")


def _header(path: Path) -> List[str]:
    csv.field_size_limit(10_000_000)
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        for i, row in enumerate(csv.reader(f)):
            if any(str(c).strip().lower() == "rep" for c in row):
                return [str(c).strip() for c in row]
            if i > 20:
                break
    return []


def headers_report(out_dir: Path, today_path: Path, log=print) -> List[str]:
    hdr = _header(today_path)
    log(f"[scrub] today's export {today_path.name}: {len(hdr)} columns")
    for i in range(0, len(hdr), 8):
        log("[scrub]   " + " | ".join(hdr[i:i + 8]))
    base = {h.lower() for h in BASELINE_1115}
    now = {h.lower() for h in hdr}
    log("[scrub] NEW since the 11/15 copy: " + (", ".join(h for h in hdr if h.lower() not in base) or "none"))
    log("[scrub] GONE since the 11/15 copy: " + (", ".join(h for h in BASELINE_1115 if h.lower() not in now) or "none"))
    files = []
    for p in out_dir.glob("nds_orderlog_*.csv"):
        m = FILE_RE.search(p.name)
        if m and not m.group(1):
            files.append((m.group(2), p))
    files.sort()
    log(f"[scrub] cached daily exports on disk: {len(files)} ({files[0][0] if files else '-'} .. "
        f"{files[-1][0] if files else '-'})")
    prev = None
    for day, p in files:
        h = _header(p)
        if prev is not None:
            add = [x for x in h if x.lower() not in {y.lower() for y in prev}]
            gone = [x for x in prev if x.lower() not in {y.lower() for y in h}]
            if add or gone:
                log(f"[scrub]   {day}: + {', '.join(add) or '-'}  |  - {', '.join(gone) or '-'}")
        prev = h
    return hdr


def values_report(cols, rows: list, log=print, top: int = 14) -> None:
    from automations.nds_metrics.run import _c
    i_rep = cols.find("rep")
    new_cols = [h for h in cols.header if h.lower() not in {b.lower() for b in BASELINE_1115}]
    names = []
    for h in list(WATCH) + [x.lower() for x in new_cols]:
        if h not in names:
            names.append(h)
    for h in names:
        i = cols.find(h)
        if i is None or PRIVATE.search(cols.header[i]):
            continue
        vals = collections.Counter(_c(cols, r, i) or "(blank)" for r in rows)
        per_rep = collections.defaultdict(set)
        for r in rows:
            per_rep[_c(cols, r, i_rep)].add(_c(cols, r, i) or "(blank)")
        one_per_rep = sum(1 for v in per_rep.values() if len(v) == 1)
        log(f"[scrub] {cols.header[i]!r}: {len(vals)} value(s); one value per rep for {one_per_rep}/{len(per_rep)} reps"
            + ("  <-- a REP attribute, not a line status" if per_rep and one_per_rep == len(per_rep) and len(vals) > 1
               else ""))
        log("[scrub]     " + "; ".join("%s=%d" % (v[:40], n) for v, n in vals.most_common(top)))
        if per_rep and one_per_rep == len(per_rep) and len(vals) > 1:
            by_val = collections.defaultdict(list)
            for rep, v in per_rep.items():
                by_val[next(iter(v))].append(rep)
            for v, reps in sorted(by_val.items(), key=lambda kv: -len(kv[1])):
                log(f"[scrub]     {v[:30]} ({len(reps)} reps): " + ", ".join(sorted(reps))[:600])


def crosstab(label: str, pairs, log=print, top: int = 20) -> None:
    c = collections.Counter(pairs)
    log(f"[scrub] {label}: " + "; ".join("%s=%d" % (" x ".join(str(x)[:28] for x in k), n)
                                        for k, n in c.most_common(top)))


def sara_status(log=print) -> Dict[tuple, str]:
    """{line key: SaraPlus line status} off the newest cached wireless feed, keyed (order, number) and
    ("", number)."""
    from automations.nds_metrics import line_revenue as LR
    from automations.nds_metrics import rep_order_log as ROL
    feeds = LR.cached_feeds()
    if not feeds:
        log("[scrub] no cached SaraPlus wireless feed")
        return {}
    d, p = feeds[-1]
    lines = LR.parse_feed(p.read_bytes())
    out: Dict[tuple, str] = {}
    for ln in lines:
        st = str(ln.get("line_status") or "").strip() or "(blank)"
        out[ROL.line_key(ln.get("order_id"), ln.get("tn"))] = st
        out.setdefault(ROL.line_key("", ln.get("tn")), st)
    log(f"[scrub] SaraPlus: feed {p.name} ({d}), {len(lines)} line(s)")
    return out


def run(today: dt.date, log=print, weeks: int = 6) -> dict:
    from automations.nds_metrics import rep_order_log as ROL
    from automations.nds_metrics import run as R
    from automations.nds_metrics.run import _c, _parse_date
    quiet = lambda *_a, **_k: None   # noqa: E731
    path = R.OUT_DIR / f"nds_orderlog_{today.isoformat()}.csv"
    if not path.exists():
        path = R.pull(today, log=log)
    raw = path.with_name(path.name.replace("nds_orderlog_", "nds_raw_orderlog_", 1))
    headers_report(R.OUT_DIR, raw if raw.exists() else path, log=log)
    cols, crew = R.load_crew(path, log=quiet)
    I = ROL._cols_index(cols)
    since = today - dt.timedelta(days=7 * weeks)
    g = lambda r, k: _c(cols, r, I[k]) if I.get(k) is not None else ""   # noqa: E731
    rows = []
    for r in crew:
        prod = (g(r, "prod") or "").upper()
        od = _parse_date(g(r, "od"))
        if (prod and "WIRELESS" not in prod) or od is None or od < since:
            continue
        rows.append(r)
    log(f"[scrub] crew wireless lines ordered since {since:%m/%d}: {len(rows)}")
    values_report(cols, rows, log=log)
    i_tr, i_rs = cols.find("tracker status"), cols.find("rep.status")
    t = lambda r: _c(cols, r, i_tr) if i_tr is not None else "-"   # noqa: E731
    crosstab("spe.Status x DTR Status", ((g(r, "spe") or "-", g(r, "dtr") or "-") for r in rows), log=log)
    crosstab("Tracker Status x spe.Status", ((t(r) or "-", g(r, "spe") or "-") for r in rows), log=log)
    if i_rs is not None:
        crosstab("rep.Status x spe.Status", ((_c(cols, r, i_rs) or "-", g(r, "spe") or "-") for r in rows), log=log)
    # SaraPlus
    sara = sara_status(log=log)
    pairs, miss = [], 0
    for r in rows:
        k = ROL.line_key(g(r, "spm"), g(r, "tn"))
        s = sara.get(k) or sara.get(ROL.line_key("", g(r, "tn")))
        if s is None:
            miss += 1
            s = "(not in feed)"
        pairs.append((g(r, "spe") or "-", s))
    agree = sum(1 for a, b in pairs if a.strip().lower() == b.strip().lower())
    log(f"[scrub] export spe.Status vs SaraPlus feed: {agree}/{len(pairs)} agree; {miss} not in the feed")
    crosstab("spe.Status x SaraPlus", pairs, log=log)
    # what we post
    pic = []
    for r in rows:
        status, act = ROL.placed(ROL._status(g(r, "dtr"), g(r, "spe")),
                                 _parse_date(g(r, "act")) or _parse_date(g(r, "posted")), {}, g(r, "spm"), g(r, "tn"))
        pic.append((ROL.picture_status(status, act, _parse_date(g(r, "dd"))), t(r) or "-"))
    crosstab("our picture status x Tracker Status", pic, log=log)
    by_week = collections.Counter((ROL._deposit_week(_parse_date(g(r, "od"))).strftime("%m/%d"), t(r) or "-")
                                  for r in rows)
    crosstab("order week x Tracker Status", ((w, s) for (w, s), n in by_week.items() for _ in range(n)), log=log,
             top=40)
    history(R.OUT_DIR, log=log)
    return {"lines": len(rows)}


def history(out_dir: Path, log=print) -> int:
    """Every cached daily export, oldest first: for the two most recent CLOSED Mon-Sun order weeks as of that
    export, Carlos's owner's wireless lines -> lines / SaraPlus Active / DTR posted / paid (cl.DD Date) / paid but
    not posted. Shows WHEN the deposit started paying lines before AT&T posts them. Owner filter only (no crew
    roster read per file)."""
    from automations.nds_metrics.run import Cols, _parse_date
    from automations.office_metrics import nds_orderlog as NO
    files = []
    for p in out_dir.glob("nds_orderlog_*.csv"):
        m = FILE_RE.search(p.name)
        if m and not m.group(1):
            files.append((dt.date.fromisoformat(m.group(2)), p))
    files.sort()
    log("[hist] export | order week: lines / SaraPlus Active / DTR posted / paid (cl.DD) / paid NOT posted "
        "| the week before: same")
    n = 0
    for day, p in files:
        raw = p.with_name(p.name.replace("nds_orderlog_", "nds_raw_orderlog_", 1))
        p = raw if raw.exists() else p          # the export as SCI sent it, before the SaraPlus fill
        try:
            rows = NO._read_csv(p)
        except Exception as e:  # noqa: BLE001
            log(f"[hist] {day}: unreadable ({type(e).__name__})")
            continue
        hi = next((i for i, r in enumerate(rows) if any(str(c).strip().lower() == "rep" for c in r)), None)
        if hi is None:
            continue
        cols = Cols(rows[hi])
        data = rows[hi + 1:]
        i_mn = cols.find("measure names")
        if i_mn is not None:
            ms = sorted({str(r[i_mn]).strip() for r in data if len(r) > i_mn})
            keep = next((m for m in ms if "unit count" in m.lower()), ms[0] if ms else "")
            data = [r for r in data if len(r) > i_mn and str(r[i_mn]).strip() == keep]
        g = lambda r, i: (str(r[i]).strip() if i is not None and len(r) > i else "")   # noqa: E731
        i_own, i_od = cols.find("owner & office", "owner"), cols.find("sp.order date (copy)", "order date")
        i_prod, i_spe = cols.find("product type (broken out)", "product type"), cols.find("spe.status")
        i_act, i_post, i_dd = cols.find("dtr active date"), cols.find("spe.dtr posted date"), cols.find("cl.dd date")
        mon = day - dt.timedelta(days=day.weekday())
        weeks = [mon - dt.timedelta(days=7), mon - dt.timedelta(days=14)]
        c = {w: collections.Counter() for w in weeks}
        for r in data:
            own = g(r, i_own).upper()
            if "CARLOS" not in own or "HIDALGO" not in own:
                continue
            prod = g(r, i_prod).upper()
            if prod and "WIRELESS" not in prod:
                continue
            od = _parse_date(g(r, i_od))
            if od is None:
                continue
            w = od - dt.timedelta(days=od.weekday())
            if w not in c:
                continue
            posted = bool(g(r, i_act) or g(r, i_post))
            paid = bool(g(r, i_dd))
            c[w]["lines"] += 1
            c[w]["active"] += g(r, i_spe).lower() == "active"
            c[w]["posted"] += posted
            c[w]["paid"] += paid
            c[w]["paid_np"] += paid and not posted
        cell = lambda w: "%s: %3d / %3d / %3d / %3d / %3d" % (   # noqa: E731
            w.strftime("%m/%d"), c[w]["lines"], c[w]["active"], c[w]["posted"], c[w]["paid"], c[w]["paid_np"])
        log(f"[hist] {day:%m/%d %a} | {cell(weeks[0])} | {cell(weeks[1])}")
        n += 1
    return n
