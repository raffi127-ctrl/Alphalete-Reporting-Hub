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


def pss_by_type(path: Path, owner: str, we_sunday: dt.date,
                aliases_map: Dict[str, List[str]]) -> Dict[str, int]:
    """{product type: count} for `owner`, Mon–Sat of the week ending
    `we_sunday`, from the NDS Product Sales crosstab — the same rows
    nds_rep_apps_for_owner sums into the board's apps column."""
    rows = A._read_quoted_tsv(path)
    weeks = [c.strip() for c in rows[0]]
    heads = [c.strip() for c in rows[1]]
    owner_col = heads.index("Owner & Office")
    rep_col = heads.index("Rep Name")
    type_col = next(i for i, h in enumerate(heads) if h.startswith("Product Type"))
    label = A._week_label(we_sunday)
    cols = [i for i, (w, h) in enumerate(zip(weeks, heads))
            if w == label and h in A.DAY_ORDER]
    cands = {opt_phase._norm(owner)}
    for canon, al in aliases_map.items():
        pool = {opt_phase._norm(canon)} | {opt_phase._norm(a) for a in al}
        if cands & pool:
            cands |= pool
    out: Dict[str, int] = collections.Counter()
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
        out[ptype] += sum(A._count(r[c]) for c in cols if c < len(r))
    return dict(out)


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
    pss_path = A.nds_crosstab_today()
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
                not_sales = {n: k.get(n, 0) for n in ("device", "upgrade")}
                print(f"  order log lines: {sum(k.values())} = {k}", flush=True)
                print(f"  → tablets/watches/hotspots {not_sales['device']}, "
                      f"wireless upgrades {not_sales['upgrade']}", flush=True)
    print("\n[wkd-mix] done — nothing posted, nothing written.", flush=True)
    return 0
