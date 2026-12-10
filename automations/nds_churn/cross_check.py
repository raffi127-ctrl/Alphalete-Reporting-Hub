"""READ-ONLY: our 0-30 day churn next to Tableau's two churn pages, and which
day each page is on.

Carlos 2026-12-10, after "Tableau shows I have 20 disconnects ... your reports
show 17": "when I look at the churn and activations report by rep on Tableau,
on there it shows my 0 to 30 day churn is a 6.8 ... worth looking into as a
tool to cross-reference sometimes." It is: that morning the two pages of the
same NDS workbook were a day apart on his login (7:16-7:59am Central):
  * Churn Rates (CHURNRATES, the page reconcile() reads) still counted through
    12/9: 20/196 Non-BYOD, 23/313 all phones.
  * Churn & Activation Rate (Rep) (ChurnActivationRateRep) already counted
    through 12/10: 0.067567568 = 20/296 all phones = the NDS CHURN tab's
    17/187 Non-BYOD + 3/109 BYOD.
The by-rep page shows rates only, no counts, so a match means our disconnects /
activations give the same rate (its .csv carries nine decimals).

  python -m automations.nds_churn.run --cross-check
  queue: rerun nds_churn --cross-check --dry-run

Writes nothing to any Sheet and posts nothing. Its pulls go to their own files:
the day's cached Churn Rates view stays the one the 06:00 run reconciled on.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.nds_churn import compute as C

WORKBOOK = "NDS-SNRES-ATT-OOFWorkbook"
REP_PAGE = "ChurnActivationRateRep"
REP_PAGE_NAME = "Churn & Activation Rate (Rep)"
BYOD_FIELD = "Non-BYOD or BYOD"                 # the page's own filter
KINDS = (("nonbyod", "Non-BYOD", ("wireless",)),
         ("byod", "BYOD", ("byod",)),
         ("all", "all phones", ("wireless", "byod")))
# our bucket -> (the by-rep page's measure, the Churn Rates page's period)
BUCKETS = (("0-30 Day", "0-30 day churn %", "0-30"), ("31-60 Day", "30 day churn %", "30"))
SAME = 1e-6

Pair = Tuple[int, int]                          # (disconnects, activations)


def counts(lines: List[dict], day: dt.date) -> Dict[str, Dict[str, Pair]]:
    """{kind: {bucket: (disconnects, activations)}} as the tab counts on `day`."""
    rc = C.rep_churn(lines, day)
    out: Dict[str, Dict[str, Pair]] = {}
    for kind, _label, classes in KINDS:
        out[kind] = {}
        for bucket, _m, _p in BUCKETS:
            cells = [(rc.get((cls, C.TOTAL)) or {}).get(bucket) or {} for cls in classes]
            out[kind][bucket] = (sum(c.get("disc", 0) for c in cells),
                                 sum(c.get("act", 0) for c in cells))
    return out


def _rate(text: str) -> Optional[float]:
    t = (text or "").strip()
    try:
        return float(t[:-1]) / 100 if t.endswith("%") else float(t)
    except ValueError:
        return None


def page_rates(rows: List[List[str]], owner: str) -> Dict[str, float]:
    """{bucket: rate} for one owner off the by-rep page's .csv export
    (Measure Names | Owner Name | Measure Values)."""
    want = {m: b for b, m, _p in BUCKETS}
    out: Dict[str, float] = {}
    for r in rows[1:]:
        if len(r) < 3 or " ".join(r[1].split()).lower() != owner.lower():
            continue
        bucket, rate = want.get(" ".join(r[0].split()).lower()), _rate(r[2])
        if bucket and rate is not None:
            out[bucket] = rate
    return out


def window_of(rate: Optional[float], today: Pair, yesterday: Pair) -> str:
    """Which day's count gives this Tableau rate."""
    if rate is None:
        return "no number"
    hit = [bool(act) and abs(disc / act - rate) < SAME for disc, act in (today, yesterday)]
    return ("either day" if all(hit) else "today" if hit[0] else "yesterday" if hit[1]
            else "NEITHER DAY")


def _show(pair: Pair) -> str:
    disc, act = pair
    return "%d/%d%s" % (disc, act, " = %.2f%%" % (100.0 * disc / act) if act else "")


def report(today: dt.date, ours: Dict[str, Dict[str, Pair]], before: Dict[str, Dict[str, Pair]],
           by_rep: Dict[str, Dict[str, float]], churn_rates: Dict[str, Pair]) -> List[str]:
    """The lines to print; the 0-30 day summary comes last (a queue Result
    keeps only the end of a log)."""
    out = []
    for bucket, _m, _p in reversed(BUCKETS):
        out.append("%s, counting through %s: %s" % (bucket, today.strftime("%m/%d"), "  ".join(
            "%s %s" % (label, _show(ours[k][bucket])) for k, label, _c in KINDS)))
        out.append("%s, counting through %s: %s" % (
            bucket, (today - dt.timedelta(days=1)).strftime("%m/%d"), "  ".join(
                "%s %s" % (label, _show(before[k][bucket])) for k, label, _c in KINDS)))
        parts = []
        for k, label, _c in KINDS:
            rate = (by_rep.get(k) or {}).get(bucket)
            # a link filter Tableau ignored comes back as the unfiltered page
            if k != "all" and by_rep.get(k) and by_rep.get(k) == by_rep.get("all"):
                parts.append("%s: the filter did not take" % label)
                continue
            parts.append("%s %s -> %s" % (label, "n/a" if rate is None else "%.2f%%" % (100 * rate),
                                          window_of(rate, ours[k][bucket], before[k][bucket])))
        out.append("Tableau %s: %s" % (REP_PAGE_NAME, "  ".join(parts)))
        pair = churn_rates.get(bucket)
        out.append("Tableau Churn Rates: %s" % (
            "n/a" if not pair else "all phones %s -> %s" % (_show(pair), (
                "either day" if pair == ours["all"][bucket] == before["all"][bucket]
                else "today" if pair == ours["all"][bucket]
                else "yesterday" if pair == before["all"][bucket] else "NEITHER DAY"))))
    return out


def run(lines: List[dict], today: dt.date, out_dir: Path, owner: str = "Carlos Hidalgo",
        log=print) -> int:
    from automations.alphalete_org_report import tableau_http
    from automations.office_metrics import nds_churn as NC
    from automations.shared.tableau_patchright import requests_session_from_page, tableau_session
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    by_rep: Dict[str, Dict[str, float]] = {}
    churn_rates: Dict[str, Pair] = {}
    try:
        with tableau_session(verbose=False) as page:
            session = requests_session_from_page(page)
            for kind, label, _classes in KINDS:
                path = out_dir / ("cross_check_by_rep_%s_%s.csv" % (kind, stamp))
                tableau_http.download_view_csv(
                    WORKBOOK, REP_PAGE, path, session=session,
                    params=None if kind == "all" else {BYOD_FIELD: label})
                by_rep[kind] = page_rates(tableau_http.parse_csv(path), owner)
    except Exception as e:  # noqa: BLE001 -- the other page still says something
        log("[cross-check] %s page unreadable (%s: %s)" % (REP_PAGE_NAME, type(e).__name__, str(e)[:160]))
    try:
        path = out_dir / ("cross_check_churn_rates_%s.csv" % stamp)
        NC._SLICE_OWNER = owner
        NC._fetch(path, verbose=False)
        tot = NC._parse(path).get("office_total") or {}
        for bucket, _m, period in BUCKETS:
            cell = tot.get(period) or {}
            if cell.get("denom") is not None:
                churn_rates[bucket] = (int(round(cell.get("num") or 0)), int(round(cell["denom"])))
    except Exception as e:  # noqa: BLE001
        log("[cross-check] Churn Rates page unreadable (%s: %s)" % (type(e).__name__, str(e)[:160]))
    log("[cross-check] %s, %s" % (owner, dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    for line in report(today, counts(lines, today), counts(lines, today - dt.timedelta(days=1)),
                       by_rep, churn_rates):
        log("[cross-check] " + line)
    return 0 if by_rep or churn_rates else 1
