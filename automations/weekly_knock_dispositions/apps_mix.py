"""READ-ONLY check: what an NDS office's 'Total Apps' on the weekly board is
made of. Posts nothing, writes no Sheet.

Why (Megan 2026-12-14): the NDS offices' sales column now comes from the NDS
workbook's Product Sales Summary (apps.nds_rep_apps_for_owner), which sums
EVERY product type. The standing sales rule says tablets, watches and
wireless upgrades are not sales. Product Sales Summary only splits WIRELESS /
NEW INTERNET / VIDEO / AIR, so a tablet would hide inside WIRELESS. The NDS-SN
order log has the per-line truth (spe.Wireless Type, TN type), classified the
way the NDS boards already do it (nds_metrics.revenue_extras.line_kind).

For each owner, the board's week (Mon–Sat): the Product Sales Summary count by
product type, next to the order log's lines by kind.

    lucy rerun weekly_knock_dispositions --apps-mix
    lucy rerun weekly_knock_dispositions --apps-mix --office "Dana Iverson"

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional

from automations.recruiting_report import opt_phase
from automations.weekly_knock_dispositions import apps as A


def _pss_rows(path: Path, owner: str, we_sunday: dt.date,
              aliases_map: Dict[str, List[str]]):
    """(rep, product type, {weekday: count}) for `owner`, Mon–Sat of the week
    ending `we_sunday`, from the NDS Product Sales crosstab — the same cells
    nds_rep_apps_for_owner sums into the board's apps column."""
    rows = A._read_quoted_tsv(path)
    weeks = [c.strip() for c in rows[0]]
    heads = [c.strip() for c in rows[1]]
    owner_col = heads.index("Owner & Office")
    rep_col = heads.index("Rep Name")
    type_col = next(i for i, h in enumerate(heads) if h.startswith("Product Type"))
    label = A._week_label(we_sunday)
    cols = [(i, h) for i, (w, h) in enumerate(zip(weeks, heads))
            if w == label and h in A.DAY_ORDER]
    cands = {opt_phase._norm(owner)}
    for canon, al in aliases_map.items():
        pool = {opt_phase._norm(canon)} | {opt_phase._norm(a) for a in al}
        if cands & pool:
            cands |= pool
    current = ""
    for r in rows[2:]:
        if len(r) > owner_col and r[owner_col].strip():
            current = re.split(r"[\r\n]", r[owner_col].strip())[0].strip()
        if not current or opt_phase._norm(current) not in cands:
            continue
        rep = (r[rep_col] if len(r) > rep_col else "").strip()
        if not rep or rep.lower() == "total":
            continue
        ptype = (r[type_col] if len(r) > type_col else "").strip() or "(blank)"
        yield rep, ptype, {h: A._count(r[i]) for i, h in cols if i < len(r)}


def pss_by_type(path: Path, owner: str, we_sunday: dt.date,
                aliases_map: Dict[str, List[str]]) -> Dict[str, int]:
    """{product type: count} for `owner`'s board week."""
    out: Dict[str, int] = collections.Counter()
    for _rep, ptype, days in _pss_rows(path, owner, we_sunday, aliases_map):
        out[ptype] += sum(days.values())
    return dict(out)


def pss_by_rep(path: Path, owner: str, we_sunday: dt.date,
               aliases_map: Dict[str, List[str]]) -> Dict[str, dict]:
    """{rep: {"total": n, "days": {weekday: n}}} for `owner`'s board week."""
    out: Dict[str, dict] = {}
    for rep, _ptype, days in _pss_rows(path, owner, we_sunday, aliases_map):
        rec = out.setdefault(rep, {"total": 0, "days": collections.Counter()})
        rec["total"] += sum(days.values())
        rec["days"].update(days)
    return out


def orderlog_kinds(cols, data, i_owner: int, owner: str, monday: dt.date,
                   saturday: dt.date) -> Optional[Dict[str, int]]:
    """{line kind: lines} for `owner`'s NDS-SN order-log lines ordered
    Mon–Sat, by the NDS boards' own rule (revenue_extras.line_kind): 'new
    phone' / 'byod' / 'new number' / 'upgrade' / 'device' (tablet, watch,
    hotspot) / 'air' / 'internet' / 'other'. None = owner not on the log."""
    from automations.nds_metrics import owner_weeks as OW
    from automations.nds_metrics import revenue_extras as RX
    from automations.nds_metrics.run import _c, _parse_date
    rows, hit = OW.office_rows(cols, data, i_owner, owner)
    if not rows:
        return None
    idx = RX.column_index(cols)
    i_od = cols.need("order date", "sp.order date")
    out: Dict[str, int] = collections.Counter()
    for r in rows:
        od = _parse_date(_c(cols, r, i_od))
        if od is None or not (monday <= od <= saturday):
            continue
        out[RX.line_kind(RX.line_rec(cols, r, idx))] += 1
    return dict(out)


NOT_SALES = ("device", "upgrade")       # the standing rule: tablets/watches, upgrades


def orderlog_by_rep(cols, data, i_owner: int, owner: str, monday: dt.date,
                    saturday: dt.date) -> Dict[str, List[dict]]:
    """{rep: [line, ...]} for `owner`'s order-log lines ordered Mon–Sat; each
    line = its kind plus the fields that say why a summary might not count
    it (status, TN type, wireless type, product)."""
    from automations.nds_metrics import owner_weeks as OW
    from automations.nds_metrics import revenue_extras as RX
    from automations.nds_metrics.run import _c, _parse_date
    rows, _hit = OW.office_rows(cols, data, i_owner, owner)
    idx = RX.column_index(cols)
    i_od = cols.need("order date", "sp.order date")
    extra = {k: cols.find(*names) for k, names in (
        ("dtr status", ("dtr status",)), ("spe.status", ("spe.status",)),
        ("product", ("product type (broken out)", "product type")),
        ("tn type", ("spe.tn type", "tn type")),
        ("wireless type", ("spe.wireless type", "wireless type")),
        ("spm", ("sp.spm number", "spm number")))}
    out: Dict[str, List[dict]] = {}
    for r in rows:
        od = _parse_date(_c(cols, r, i_od))
        if od is None or not (monday <= od <= saturday):
            continue
        rep = _c(cols, r, idx.get("rep")) if idx.get("rep") is not None else ""
        line = {"order date": od.isoformat(),
                "kind": RX.line_kind(RX.line_rec(cols, r, idx))}
        line.update({k: _c(cols, r, i) if i is not None else ""
                     for k, i in extra.items()})
        out.setdefault(rep.strip(), []).append(line)
    return out


def rep_gaps(pss: Dict[str, dict], log_reps: Dict[str, List[dict]]
             ) -> List[tuple]:
    """[(rep, board count, order-log count that should be sales)] for every
    rep where the two differ, matched case/space-insensitively. Pure."""
    def norm(n: str) -> str:
        return " ".join(str(n).lower().split())
    board = {norm(k): (k, v["total"]) for k, v in pss.items()}
    olog = {norm(k): (k, sum(1 for ln in v if ln["kind"] not in NOT_SALES))
            for k, v in log_reps.items()}
    out = []
    for key in sorted(set(board) | set(olog)):
        name = (board.get(key) or olog.get(key))[0]
        b = board.get(key, (name, 0))[1]
        o = olog.get(key, (name, 0))[1]
        if b != o:
            out.append((name, b, o))
    return out


def run(offices: List[dict], monday: dt.date, saturday: dt.date,
        we_sunday: dt.date) -> int:
    from automations.focus_office_att.aliases import load_aliases
    try:
        aliases_map = dict(load_aliases())
    except Exception:  # noqa: BLE001
        aliases_map = {}
    nds = [o for o in offices if o.get("nds_owner")]
    print(f"[wkd-mix] READ-ONLY — {len(nds)} NDS office(s), {monday} → "
          f"{saturday}", flush=True)
    on_disk = A.OUT_DIR / f"nds_pss_rep_{dt.date.today().isoformat()}.csv"
    pss_path = (on_disk if on_disk.exists() and on_disk.stat().st_size > 0
                else A.nds_crosstab_today())
    print(f"[wkd-mix] NDS Product Sales crosstab: {pss_path}", flush=True)
    try:
        from automations.nds_metrics import owner_weeks as OW
        from automations.nds_metrics import run as NM
        from automations.office_metrics import nds_orderlog as NO
        log_path = NM.pull(dt.date.today())
        cols, data, i_owner = OW.load_export(NO._read_csv(log_path))
    except Exception as e:  # noqa: BLE001 — the PSS half still prints
        print(f"[wkd-mix] ⚠ NDS-SN order log unavailable: {type(e).__name__}: "
              f"{str(e)[:160]}", flush=True)
        cols = data = i_owner = None
    for o in nds:
        owner = o["nds_owner"]
        print(f"\n=== {o['name']} (NDS owner {owner}) ===", flush=True)
        if pss_path is not None:
            try:
                p = pss_by_type(pss_path, owner, we_sunday, aliases_map)
                print(f"  Product Sales Summary (board's apps, NDS half): "
                      f"{sum(p.values())} = {p}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"  Product Sales Summary: {type(e).__name__}: "
                      f"{str(e)[:160]}", flush=True)
        if cols is not None:
            k = orderlog_kinds(cols, data, i_owner, owner, monday, saturday)
            if k is None:
                print("  order log: owner not on the NDS-SN export", flush=True)
            else:
                not_sales = {n: k.get(n, 0) for n in NOT_SALES}
                print(f"  order log lines: {sum(k.values())} = {k}", flush=True)
                print(f"  → tablets/watches/hotspots {not_sales['device']}, "
                      f"wireless upgrades {not_sales['upgrade']}", flush=True)
                if pss_path is not None:
                    _rep_detail(pss_path, owner, we_sunday, aliases_map,
                                cols, data, i_owner, monday, saturday)
    print("\n[wkd-mix] done — nothing posted, nothing written.", flush=True)
    return 0


def _rep_detail(pss_path, owner, we_sunday, aliases_map, cols, data, i_owner,
                monday, saturday, max_lines: int = 30) -> None:
    """Every rep whose board count differs from the order log's sales lines:
    the board's count per day, then that rep's order-log lines."""
    try:
        pss = pss_by_rep(pss_path, owner, we_sunday, aliases_map)
        log_reps = orderlog_by_rep(cols, data, i_owner, owner, monday, saturday)
    except Exception as e:  # noqa: BLE001
        print(f"  per-rep: {type(e).__name__}: {str(e)[:160]}", flush=True)
        return
    gaps = rep_gaps(pss, log_reps)
    if not gaps:
        print("  per-rep: every rep matches", flush=True)
        return
    print(f"  per-rep: {len(gaps)} rep(s) differ (board vs order-log sales "
          f"lines):", flush=True)
    lower = {" ".join(k.lower().split()): k for k in log_reps}
    plow = {" ".join(k.lower().split()): k for k in pss}
    for name, b, o in gaps:
        key = " ".join(name.lower().split())
        days = dict(pss[plow[key]]["days"]) if key in plow else {}
        print(f"   • {name}: board {b}, order log {o}  "
              f"(board by day: {days or 'not on the summary'})", flush=True)
        for ln in (log_reps.get(lower.get(key, ""), []))[:max_lines]:
            print("       " + " | ".join(f"{k}={v}" for k, v in ln.items()
                                         if v not in ("", None)), flush=True)
