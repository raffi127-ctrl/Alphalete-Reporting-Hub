"""READ-ONLY: what Smart Circle grades the rep tier DNQ on, checked against every office's order log.

The rule is on Tableau itself ('Rep Tier DNQ', sheets 'DNQ Flag' and 'DNQ
Metrics'): 0-30 day churn over 7% on lines that are not BYOD, or over 25% on
BYOD lines, or an activation rate under 60% on the sales made 30-60 days ago;
Sean Balderrama, 10/19/2026: "only if 20+ Activations" / "only if 20+ Sales".
Neither says which day a sale week is graded on, or whether the 20 is all the
rep's phones, so this sets the page's own answer (which weeks, which reason)
next to each rep's lines and the two can be compared off the machine.

  lucy rerun nds_metrics_probe --dnq-fit        (Lucy 1: its login sees every office)

Uses today's order log and the sheets --dnq-pages downloaded. One row per rep on
this machine's own 'Order Log Check' tab: a number (the name only for Carlos's
office), the four weeks' status, today's counts, and the lines packed as
sold.activated.gone.flags (days since 1/1/2026; flags: p port / n new / u other,
b BYOD, x canceled, d disconnected, then the tier status). Nothing is pulled,
written to a board or posted. Python 3.9-safe.
"""
from __future__ import annotations

import collections
import datetime as dt
from typing import Dict, List, Sequence

from automations.nds_churn import compute as C
from automations.nds_metrics.run import OUT_DIR, _c, _parse_date

DAY0 = dt.date(2026, 1, 1)
SINCE = dt.date(2026, 9, 1)


def day(d) -> str:
    return str((d - DAY0).days) if d else ""


def lines(path) -> Dict[tuple, List[str]]:
    """{(owner, rep): [packed phone line, ...]} of an export, every owner."""
    from automations.nds_metrics.orderlog_lines import read
    cols, rows = read(path)
    f = lambda *n: cols.find(*n)   # noqa: E731
    i = {"own": f("owner & office", "owner name", "owner"), "rep": f("rep"), "sold": f("sp.order date (copy)", "sp.order date", "order date"),
         "st": f("dtr status"), "act": f("dtr active date"), "on": f("status date"), "tn": f("spe.tn type", "tn type"), "dev": f("device description"),
         "wip": f("wireless installment plan"), "pack": f("package"), "wt": f("spe.wireless type"), "prod": f("product type (broken out)"),
         "tier": f("rep tier bonus status")}
    g = lambda r, k: _c(cols, r, i[k]) if i[k] is not None else ""   # noqa: E731
    out = collections.defaultdict(list)
    for r in rows:
        sold = _parse_date(g(r, "sold"))
        if "WIRELESS" not in g(r, "prod").upper() or not sold or sold < SINCE:
            continue
        rec = {"device": g(r, "dev"), "wireless_ip": g(r, "wip"), "package": g(r, "pack"), "wireless_type": g(r, "wt"), "tn_type": g(r, "tn")}
        if C.is_non_phone(rec):
            continue
        st, tn = g(r, "st").lower(), rec["tn_type"].strip().lower()
        flags = {"port": "p", "new": "n"}.get(tn, "u") + ("b" if C.is_byod(rec) else "") + ("x" if "cancel" in st else "") + ("d" if "disconnect" in st else "")
        out[(g(r, "own").split("[")[0].strip(), g(r, "rep"))].append(
            "%s.%s.%s.%s%s" % (day(sold), day(_parse_date(g(r, "act"))), day(_parse_date(g(r, "on"))) if "disconnect" in st else "", flags, g(r, "tier").strip()))
    return out


def entry(args: Sequence[str]) -> int:
    from automations.nds_metrics.dnq_pages import rows_of
    from automations.nds_metrics.orderlog_lines import daily_exports, own_tab
    files = daily_exports()
    if not files:
        print("[fit] no order log on this machine")
        return 1
    print("[fit] daily order logs here: %s" % ", ".join(d.strftime("%m/%d") for d, _p in files))
    log = lines(files[-1][1])
    hist, now = {}, {}
    for pat, into in (("TieredBonusDNQ_DNQ_by_Rep_Historicals_*.csv", hist), ("TieredBonusDNQ_DNQ_Metrics_*.csv", now)):
        got = sorted((OUT_DIR / "dnq").glob(pat))
        if not got:
            print("[fit] %s is not here -- run --dnq-pages first" % pat)
            return 1
        rows, own = rows_of(got[-1]), ""
        for r in rows:
            if len(r) > 2 and r[1]:
                own = r[0] or own
                into.setdefault((own.upper(), r[1].upper()), []).append(r[2:])
        print("[fit] %s: %d rows, first %s" % (got[-1].name, len(rows), " | ".join(rows[1][2:]) if len(rows) > 1 else "-"))
    # the log's owner reads 'CARLOS HIDALGO TX [...]', the page's 'Carlos Hidalgo'
    names = sorted({k[0] for k in log})
    out, n, seen = [["no", "rep", "weeks", "today", "lines"]], 0, 0
    for own in sorted({k[0] for k in hist} | {k[0] for k in now}):
        mine = [x for x in names if x.upper().startswith(own)]
        for rep in sorted({k[1] for k in list(hist) + list(now) if k[0] == own}):
            got = [ln for x in mine for (o, rp), v in log.items() if o == x and rp.upper() == rep for ln in v]
            n += 1
            seen += bool(got)
            out.append([str(n), rep if own.startswith("CARLOS HIDALGO") else "", " ## ".join("|".join(v) for v in hist.get((own, rep), [])),
                        " ## ".join("|".join(v) for v in now.get((own, rep), [])), " ".join(got)[:49000]])
    print("[fit] %d rep(s) on the page, %d with lines on the log" % (n, seen))
    tab = own_tab(len(out) + 5, 5, log=print)
    if tab is not None:
        for i in range(0, len(out), 400):
            tab.update(out[i:i + 400], "A%d" % (i + 1), value_input_option="RAW")
    print("=== done ===", flush=True)
    return 0
