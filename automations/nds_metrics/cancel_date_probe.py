"""READ-ONLY: is Tableau's DTR Status Date the line's CANCEL date?

Carlos 2026-11-29: "The DTR status would be the Cancel Date, and it's either
going to have a Cancel Date, a Disconnect Date, or an Active Date ... go ahead
and check the things that you said you haven't checked." Two checks, off the
caches Lucy 2's nds_metrics run already keeps (nothing is pulled):

  1. every DTR Status value in today's NDS-SN ORDERLOG export, with how many
     carry a Status Date / Active Date / phone number (spe.TN) / order
     number (sp.SPM Number);
  2. on Canceled lines: the Tableau Status Date vs SaraPlus's own
     "Wireless Cancel Date" (the Sales Order History export) for the same
     order -- same day, off by N days, or one side blank;
  3. the export's Order Date range vs NDS_SINCE (does the 60-day window
     still reach the first NDS order?), and the NDS Order Log tab's
     Cancelled lines with no Canceled line in the export.

Writes the report to the control sheet's 'Cancel Probe' tab.

    lucy rerun nds_cancel_date_probe
Python 3.9-safe.
"""
from __future__ import annotations

import collections
import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional

from automations.nds_metrics.run import NDS_SINCE, OUT_DIR, _parse_date

TAB = "Cancel Probe"


def _norm(s: str) -> str:
    return " ".join(str(s or "").strip().lower().split())


def _find(header, *names) -> Optional[int]:
    h = [_norm(x) for x in header]
    for n in names:
        if n in h:
            return h.index(n)
    for n in names:
        for i, x in enumerate(h):
            if n in x:
                return i
    return None


def _cell(r, i) -> str:
    return str(r[i]).strip() if i is not None and i < len(r) and r[i] is not None else ""


def _digits(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else d


def _latest(pattern: str) -> Optional[Path]:
    files = sorted(OUT_DIR.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def run(log=print) -> int:
    from automations.office_metrics.nds_orderlog import _read_csv
    out: List[str] = []

    def say(s=""):
        log(s)
        out.append(str(s))

    # ---- the Tableau export ------------------------------------------------
    exports = sorted(OUT_DIR.glob("nds_orderlog_*.csv"), key=lambda p: p.stat().st_mtime)
    say("Tableau exports cached: %s" % ", ".join(p.name for p in exports[-6:]))
    import re
    plain = [p for p in exports if re.match(r"nds_orderlog_\d{4}-", p.name)]
    wide = [p for p in exports if re.match(r"nds_orderlog_\d+d_", p.name)]
    path = plain[-1] if plain else None
    widest = wide[-1] if wide else None
    for p in [x for x in (path, widest) if x]:
        grid = _read_csv(p)
        say("")
        say("=== %s: %d rows ===" % (p.name, max(0, len(grid) - 1)))
        if not grid:
            continue
        hdr = grid[0]
        say("header: %s" % " | ".join(hdr))
        ist = _find(hdr, "dtr status (enriched)", "dtr status", "order status")
        isd = _find(hdr, "dtr status date", "status date")
        iact = _find(hdr, "dtr active date", "active date", "activation date")
        itn = _find(hdr, "spe.tn")
        ispm = _find(hdr, "sp.spm number", "spm number")
        iod = _find(hdr, "sp.order date (copy)", "sp.order date", "order date")
        say("columns used: status=%s status date=%s active=%s tn=%s spm=%s order date=%s"
            % tuple(hdr[i] if i is not None else None for i in (ist, isd, iact, itn, ispm, iod)))
        seen = set()
        by_status = collections.Counter()
        has = collections.defaultdict(collections.Counter)
        ods = []
        for r in grid[1:]:
            key = (_cell(r, ispm), _digits(_cell(r, itn)), _cell(r, ist))
            if key in seen:
                continue
            seen.add(key)
            st = _cell(r, ist) or "(blank)"
            by_status[st] += 1
            has[st]["status date"] += bool(_parse_date(_cell(r, isd)))
            has[st]["active date"] += bool(_parse_date(_cell(r, iact)))
            has[st]["phone (spe.TN)"] += bool(_digits(_cell(r, itn)))
            has[st]["order # (SPM)"] += bool(_cell(r, ispm))
            od = _parse_date(_cell(r, iod))
            if od:
                ods.append(od)
        for st, n in by_status.most_common():
            say("  %-28s %4d lines   %s" % (st, n, ", ".join(
                "%s %d" % (k, v) for k, v in sorted(has[st].items()))))
        if ods:
            say("order dates %s .. %s  (NDS since %s: %s)" % (
                min(ods), max(ods), NDS_SINCE,
                "reaches it" if min(ods) <= NDS_SINCE + dt.timedelta(days=7) else "DOES NOT reach it"))

    # ---- Canceled lines vs SaraPlus's Wireless Cancel Date ------------------
    if path:
        grid = _read_csv(path)
        hdr = grid[0]
        ist = _find(hdr, "dtr status (enriched)", "dtr status", "order status")
        isd = _find(hdr, "dtr status date", "status date")
        ispm = _find(hdr, "sp.spm number", "spm number")
        itn = _find(hdr, "spe.tn")
        iod = _find(hdr, "sp.order date (copy)", "sp.order date", "order date")
        tab_cancel: Dict[str, set] = collections.defaultdict(set)
        tab_lines = collections.defaultdict(list)
        for r in grid[1:]:
            if "cancel" in _cell(r, ist).lower():
                d = _parse_date(_cell(r, isd))
                tab_cancel[_cell(r, ispm)].add(d)
                tab_lines[_cell(r, ispm)].append((_digits(_cell(r, itn)), d, _parse_date(_cell(r, iod))))
        soh = _latest("nds_soh_*.csv")
        say("")
        say("=== Canceled lines: Tableau Status Date vs SaraPlus Wireless Cancel Date (%s) ==="
            % (soh.name if soh else "NO SOH CACHE"))
        if soh:
            import csv
            import io
            raw = soh.read_bytes().decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(raw)))
            sh = rows[0] if rows else []
            ioid = _find(sh, "order id")
            icd = _find(sh, "wireless cancel date")
            iws = _find(sh, "wireless status", "order status")
            soh_cd = {}
            for r in rows[1:]:
                soh_cd[_cell(r, ioid)] = (_parse_date(_cell(r, icd)), _cell(r, iws))
            say("SOH columns: order id=%s cancel date=%s status=%s; %d orders"
                % (sh[ioid] if ioid is not None else None, sh[icd] if icd is not None else None,
                   sh[iws] if iws is not None else None, len(soh_cd)))
            tally = collections.Counter()
            for oid, ds in sorted(tab_cancel.items()):
                t = sorted(d for d in ds if d)
                s, sst = soh_cd.get(oid, (None, "(order not in SOH window)"))
                if not t and not s:
                    verdict = "both blank"
                elif not t:
                    verdict = "Tableau blank"
                elif not s:
                    verdict = "SaraPlus blank"
                elif s in t:
                    verdict = "SAME DAY"
                else:
                    verdict = "off by %+d days" % (t[0] - s).days
                tally[verdict.split(" by")[0] if verdict.startswith("off") else verdict] += 1
                say("  order %s: Tableau %s | SaraPlus %s (%s) -> %s   lines %s" % (
                    oid, ",".join(str(d) for d in t) or "-", s or "-", sst, verdict,
                    "; ".join("…%s %s" % (tn[-4:] if tn else "no #", od or "") for tn, _d, od in tab_lines[oid])))
            say("summary: %s" % ", ".join("%s %d" % kv for kv in tally.most_common()))

    # ---- Canceled lines vs the day Lucy's daily feed first showed them dead --
    if path:
        from automations.sp_order_log import wireless_lines as WL
        state = WL.load_state()
        say("")
        say("=== Canceled/Disconnected lines: Tableau Status Date vs the day the SaraPlus feed first showed the line dead (Lucy's tracker, %d lines) ===" % len(state))
        tally = collections.Counter()
        for r in grid[1:]:
            st = _cell(r, ist).lower()
            if "cancel" not in st and "disconnect" not in st:
                continue
            tn = _digits(_cell(r, itn))
            rec = state.get(tn) if tn else None
            if not rec or not rec.get("first_dead"):
                continue
            t = _parse_date(_cell(r, isd))
            f = dt.date.fromisoformat(rec["first_dead"])
            k = (tn, st)
            if k in tally:
                continue
            diff = (f - t).days if t else None
            tally[k] = 1
            say("  %-12s …%s  Tableau %s | first seen dead %s (%s) -> %s" % (
                st, tn[-4:], t or "-", f, rec.get("status", ""),
                "no Tableau date" if diff is None else ("SAME DAY" if diff == 0 else "%+d days" % diff)))

    # ---- the NDS Order Log tab's Cancelled lines --------------------------
    try:
        from automations.nds_metrics.order_log_tab import TAB as OL_TAB, VANTURA_SHEET_ID
        from automations.recruiting_report.fill import _retry, open_by_key
        v = _retry(lambda: open_by_key(VANTURA_SHEET_ID).worksheet(OL_TAB).get_all_values())
        h = v[0]
        ls, dsi, ph, od = (h.index(x) for x in ("Line Status", "DSI #", "Phone #", "Order Date"))
        canc = [r for r in v[1:] if "cancel" in r[ls].lower()]
        tab_spm = set(tab_cancel) if path else set()
        missing = [r for r in canc if r[dsi] not in tab_spm]
        say("")
        say("=== NDS Order Log tab: %d Cancelled lines; %d of them have no Canceled line in the export ==="
            % (len(canc), len(missing)))
        exp_status = collections.defaultdict(set)
        if path:
            for r in grid[1:]:
                exp_status[_cell(r, ispm)].add("%s:%s" % (_digits(_cell(r, itn))[-4:] or "no#", _cell(r, ist) or "(blank)"))
        for r in missing[:40]:
            say("  DSI %s …%s ordered %s -- export has: %s" % (
                r[dsi], r[ph][-4:], r[od], ", ".join(sorted(exp_status.get(r[dsi], []))) or "NOT IN EXPORT"))
    except Exception as e:  # noqa: BLE001
        say("(order log tab not read: %s: %s)" % (type(e).__name__, str(e)[:120]))

    try:
        from automations.rc_contact_sync.status_probe import _upload_bytes
        _upload_bytes("\n".join(out).encode(), TAB, log=log)
    except Exception as e:  # noqa: BLE001
        log("  (upload failed: %s: %s)" % (type(e).__name__, str(e)[:120]))
    print("=== done ===", flush=True)
    return 0


def byod_devices(log=print) -> int:
    """Carlos 2026-11-29: "in tableau when we do a byod does it show you the
    make of the phone?" -- for the export's lines on orders the NDS Order Log
    calls BYOD, every device-ish column's values (counts), plus the same
    for non-BYOD lines to compare. -> 'Cancel Probe' tab."""
    from automations.office_metrics.nds_orderlog import _read_csv
    from automations.nds_metrics.order_log_tab import TAB as OL_TAB, VANTURA_SHEET_ID
    from automations.recruiting_report.fill import _retry, open_by_key
    out: List[str] = []

    def say(s=""):
        log(s)
        out.append(str(s))
    exports = sorted(OUT_DIR.glob("nds_orderlog_2*.csv"), key=lambda p: p.stat().st_mtime)
    grid = _read_csv(exports[-1])
    hdr = grid[0]
    v = _retry(lambda: open_by_key(VANTURA_SHEET_ID).worksheet(OL_TAB).get_all_values())
    h = v[0]
    byod_tn = {_digits(r[h.index("Phone #")]) for r in v[1:]
               if "byod" in (r[h.index("Device")] + r[h.index("Line Status")]).lower()}
    ours_tn = {_digits(r[h.index("Phone #")]) for r in v[1:]}
    itn = _find(hdr, "spe.tn")
    cols = [i for i, x in enumerate(hdr) if any(k in _norm(x) for k in (
        "device", "phone model", "product type", "tn type", "installment", "package",
        "wireless type", "order type"))]
    say("export %s; NDS Order Log BYOD lines: %d" % (exports[-1].name, len(byod_tn)))
    for label, want in (("BYOD lines", byod_tn), ("our NON-BYOD lines", ours_tn - byod_tn)):
        say("")
        say("=== %s, as Tableau shows them ===" % label)
        hits = [r for r in grid[1:] if _digits(_cell(r, itn)) in want]
        say("%d export rows" % len(hits))
        for i in cols:
            c = collections.Counter(_cell(r, i) or "(blank)" for r in hits)
            say("  %s: %s" % (hdr[i], "; ".join("%s x%d" % kv for kv in c.most_common(12))))
    from automations.rc_contact_sync.status_probe import _upload_bytes
    _upload_bytes("\n".join(out).encode(), TAB, log=log)
    print("=== done ===", flush=True)
    return 0


def byod_trends(log=print) -> int:
    """Carlos 2026-11-29: "look more into the 166 says byod and the 91
    pending and see if theres any more trends" -- one row per BYOD line
    (NDS Order Log BYOD lines joined to the export by phone), crossed by
    Tableau's Wireless Installment Plan. -> 'Cancel Probe' tab."""
    from automations.office_metrics.nds_orderlog import _read_csv
    from automations.nds_metrics.order_log_tab import TAB as OL_TAB, VANTURA_SHEET_ID
    from automations.recruiting_report.fill import _retry, open_by_key
    out: List[str] = []

    def say(s=""):
        log(s)
        out.append(str(s))
    exports = sorted(OUT_DIR.glob("nds_orderlog_2*.csv"), key=lambda p: p.stat().st_mtime)
    grid = _read_csv(exports[-1])
    hdr = grid[0]
    ix = {k: _find(hdr, *names) for k, names in {
        "tn": ("spe.tn",), "plan": ("wireless installment plan",), "model": ("phone model",),
        "desc": ("device description",), "dtr": ("dtr status",), "tntype": ("spe.tn type",),
        "otype": ("spe.dtr order type",), "pkg": ("package",), "act": ("dtr active date",),
        "rep": ("rep",)}.items()}
    tab = {}
    for r in grid[1:]:
        tn = _digits(_cell(r, ix["tn"]))
        if not tn:
            continue
        cur = tab.setdefault(tn, {})
        for k, i in ix.items():
            v = _cell(r, i)
            if v and not cur.get(k):
                cur[k] = v
    v = _retry(lambda: open_by_key(VANTURA_SHEET_ID).worksheet(OL_TAB).get_all_values())
    h = v[0]
    g = lambda r, n: r[h.index(n)]  # noqa: E731
    lines = []
    for r in v[1:]:
        if "byod" not in (g(r, "Device") + g(r, "Line Status")).lower():
            continue
        t = tab.get(_digits(g(r, "Phone #")), {})
        ls = g(r, "Line Status")
        model = t.get("model", "")
        desc = t.get("desc", "")
        lines.append({
            "plan": t.get("plan") or "(not in export)",
            "status": ls or "(blank)",
            "activated": "activated" if (g(r, "Activation Date") or ls == "Active") else "not activated",
            "ship": "has ship date" if g(r, "Ship Date") else "no ship date",
            "shipping": (g(r, "Shipping Status").split(" (")[0].split(" Nov")[0].split(" Oct")[0] or "(blank)"),
            "model": ("Motorola XT2215-1" if desc.startswith("XT2215") else
                      "Galaxy S21 (SM-G991U BYO)" if "G991U" in desc else "other real model" if model else "(none)"),
            "tn type": t.get("tntype") or "-", "order type": t.get("otype") or "(blank)",
            "package": t.get("pkg") or "(blank)", "dtr": t.get("dtr") or "(blank)",
            "week": g(r, "Week Ending"), "rep": g(r, "Rep"),
        })
    say("%d BYOD lines on the NDS Order Log; export %s" % (len(lines), exports[-1].name))
    plans = collections.Counter(l["plan"] for l in lines)
    say("by Wireless Installment Plan: %s" % "; ".join("%s %d" % kv for kv in plans.most_common()))
    for field in ("activated", "status", "dtr", "ship", "shipping", "model", "tn type", "order type",
                  "package", "week", "rep"):
        say("")
        say("--- %s x installment plan ---" % field)
        cross = collections.defaultdict(collections.Counter)
        for l in lines:
            cross[l[field]][l["plan"]] += 1
        cols = [p for p, _n in plans.most_common()]
        say("  %-34s %s" % ("", " | ".join("%12s" % c[:12] for c in cols)))
        for val, c in sorted(cross.items(), key=lambda kv: -sum(kv[1].values())):
            say("  %-34s %s" % (str(val)[:34], " | ".join("%12d" % c.get(p, 0) for p in cols)))
    from automations.rc_contact_sync.status_probe import _upload_bytes
    _upload_bytes("\n".join(out).encode(), TAB, log=log)
    print("=== done ===", flush=True)
    return 0


def find(tokens, log=print) -> int:
    """--find TOKEN...: every raw row that holds one of the tokens (an order
    number, DSI #, BAN or phone) in today's SaraPlus feed lines and in every
    cached Tableau export, all non-blank fields -- "does it say cancelled
    anywhere?" (Carlos 2026-12-01)."""
    from automations.office_metrics.nds_orderlog import _read_csv
    from automations.nds_metrics import order_log_tab as T
    out: List[str] = []

    def say(s=""):
        log(s)
        out.append(str(s))

    toks = [t for t in tokens if t]
    digs = [_digits(t) for t in toks if len(_digits(t)) >= 10]

    def hit(vals) -> bool:
        blob = " ".join(str(v) for v in vals)
        return any(t in blob for t in toks) or any(d and d in _digits_all(blob) for d in digs)

    say("=== SaraPlus feed (today's cached lines) ===")
    lines = T.today_lines(dt.date.today(), log=lambda *a, **k: None) or []
    for ln in lines:
        flat = {k: v for k, v in ln.items() if v not in (None, "", [], {})}
        if hit(flat.values()):
            say(" | ".join("%s=%s" % (k, str(v)[:80]) for k, v in sorted(flat.items())))
    exports = sorted(OUT_DIR.glob("nds_orderlog_*.csv"), key=lambda p: p.stat().st_mtime)
    for p in exports[-3:]:
        grid = _read_csv(p)
        if not grid:
            continue
        say("")
        say("=== Tableau %s ===" % p.name)
        hdr = grid[0]
        for r in grid[1:]:
            if hit(r):
                say(" | ".join("%s=%s" % (h, _cell(r, i)) for i, h in enumerate(hdr) if _cell(r, i)))
    from automations.rc_contact_sync.status_probe import _upload_bytes
    _upload_bytes("\n".join(out).encode(), TAB, log=log)
    print("=== done ===", flush=True)
    return 0


def _digits_all(s: str) -> str:
    return " ".join("".join(ch for ch in w if ch.isdigit()) for w in str(s).split())


if __name__ == "__main__":
    import sys as _sys
    if "--find" in _sys.argv:
        raise SystemExit(find(_sys.argv[_sys.argv.index("--find") + 1:]))
    raise SystemExit(byod_devices() if "--byod" in _sys.argv
                     else byod_trends() if "--byod-trends" in _sys.argv else run())
