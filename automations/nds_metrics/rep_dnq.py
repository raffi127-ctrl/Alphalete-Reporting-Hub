"""Smart Circle's DNQ: a rep who gets no tier bonus on a week's sales, and why.

Carlos 2026-12-10: "If rep is dnq then yes, we should remove it. And what you
should do is understand what causes a rep to be D and Q, and look at Tableau
and see how you can find out what sales the rep is disqualified from getting
a tier bonus on."

WHICH SALES: every sale the rep made in a DNQ week, Monday-Sunday. The order
log marks each one ('Rep Tier Bonus Status': 0 / 30 / 50 / 75 / 110 / DNQ,
stamped the Tuesday after the week). Tableau's 'Rep Tier DNQ' page
(NDS-SNRES-ATT-OOFWorkbook/TieredBonusDNQ, Historical) is the same list by rep
and week, with the reason. On 12/10 the two agreed on all 3,140 rep-weeks of
every office, and every one of the 1,298 Sunday sales carried the status of
the week ENDING that Sunday -- the tier week is Mon-Sun, not Sun-Sat.

THE RULE, on the rep's own phones (ports and new numbers; no upgrades,
tablets or watches). The limits are on the page ('DNQ Flag': >7% / >25% /
<60%), the minimums in Sean Balderrama's 10/19 email:
  * churn -- 20+ phones activated in the last 30 days, and more than 7% of
    the ones that are not BYOD disconnected. A rep with more BYOD phones than
    others is judged on the BYOD ones instead, limit 25% (worked out from the
    page, neither place says it: holding everyone to both limits gets 26 of
    1,018 reps wrong);
  * activation rate -- 20+ phones sold 31-59 days ago, under 60% activated.
Checked 12/10: the page's Current status for all 914 reps whose counts line up
with the log.

WHEN: the numbers going INTO the week decide it, not that week's own -- the
log on the Sunday, Monday or Tuesday the week starts gives all 84 rep-weeks of
Carlos's office (11/2 - 12/6), any later day gets some wrong. Looking back
from today's log the cut is the Saturday before (weeks() below): again all of
ours, and all but 8 of every office's for the weeks of 11/23 and 11/30. So the
page's Current side is NOT this week's answer; what it shows on a Sunday is.

Smart Circle's stamp always wins. The rule only fills the week it has not
stamped yet. Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
from typing import Dict, List, Sequence, Tuple

CHURN_PCT, BYOD_PCT, MIN_ACTIVATED = 7.0, 25.0, 20
RATE_PCT, MIN_SOLD = 60.0, 20
ACT_DAYS, SOLD_DAYS = 30, (31, 59)


class Dnq(float):
    """$0 a line because the rep is DNQ: adds up like any $0, prints 'DNQ'."""


DNQ = Dnq(0.0)


def sale_week(d: dt.date) -> dt.date:
    """The MONDAY of the Mon-Sun sale week that holds d."""
    return d - dt.timedelta(days=d.weekday())


def is_dnq(status: str) -> bool:
    return str(status or "").strip().upper().startswith("DNQ")


def pct(part: int, whole: int) -> float:
    return 100.0 * part / whole if whole else 0.0


def lines_of(cols, rows: Sequence) -> Dict[str, List[dict]]:
    """{rep: [{sold, status, phone, byod, act, gone}]} for every wireless line, under the login it was sold on."""
    from automations.nds_churn import compute as C
    from automations.nds_metrics.run import _c, _parse_date
    i_rep, i_od = cols.need("rep", "rep"), cols.need("order date", "sp.order date (copy)", "sp.order date", "order date")
    i = {"st": cols.find("dtr status"), "sd": cols.find("dtr status date", "status date"), "act": cols.find("dtr active date"),
         "post": cols.find("spe.dtr posted date", "posted date"), "tn": cols.find("spe.tn type", "tn type"),
         "dev": cols.find("device description"), "wip": cols.find("wireless installment plan"), "pack": cols.find("package"),
         "wt": cols.find("spe.wireless type", "spe.wireless type 2"), "prod": cols.find("product type (broken out)", "product type"),
         "tier": cols.find("rep tier bonus status")}
    g = lambda r, k: _c(cols, r, i[k]) if i[k] is not None else ""   # noqa: E731
    out: Dict[str, List[dict]] = collections.defaultdict(list)
    for r in rows:
        rep, sold = _c(cols, r, i_rep), _parse_date(_c(cols, r, i_od))
        if not rep or sold is None or "WIRELESS" not in (g(r, "prod").upper() or "WIRELESS"):
            continue
        rec = {"device": g(r, "dev"), "wireless_ip": g(r, "wip"), "package": g(r, "pack"), "wireless_type": g(r, "wt"), "tn_type": g(r, "tn")}
        dead = "disconnect" in g(r, "st").lower()
        out[rep].append({"sold": sold, "status": g(r, "tier").strip(),
                         "phone": rec["tn_type"].strip().lower() in ("port", "new") and not C.is_non_phone(rec), "byod": C.is_byod(rec),
                         "act": _parse_date(g(r, "act")) or _parse_date(g(r, "post")), "gone": _parse_date(g(r, "sd")) if dead else None})
    return out


def tally(lines: Sequence[dict], known: dt.date) -> dict:
    """One rep's counts as the log stood with everything through `known`, looking from the day after:
    {'new' / 'byod': (disconnected, activated), 'sold': (activated, sold)}."""
    asof = known + dt.timedelta(days=1)
    n = {"new": [0, 0], "byod": [0, 0], "sold": [0, 0]}
    for x in lines:
        if not x["phone"]:
            continue
        on = x["act"] is not None and x["act"] <= known
        if on and (asof - x["act"]).days < ACT_DAYS:
            b = n["byod" if x["byod"] else "new"]
            b[0] += x["gone"] is not None and x["gone"] <= known
            b[1] += 1
        if SOLD_DAYS[0] <= (asof - x["sold"]).days <= SOLD_DAYS[1]:
            n["sold"][0] += on
            n["sold"][1] += 1
    return {k: tuple(v) for k, v in n.items()}


def why(n: dict) -> str:
    """'' = the rep qualifies; else the test(s) failed: 'churn 37% (10 of 27), limit 7%'."""
    (gone, new), (bgone, byod), (act, sold) = n["new"], n["byod"], n["sold"]
    out = []
    if new + byod >= MIN_ACTIVATED:
        if byod > new and pct(bgone, byod) > BYOD_PCT:
            out.append("BYOD churn %.0f%% (%d of %d), limit %.0f%%" % (pct(bgone, byod), bgone, byod, BYOD_PCT))
        elif byod <= new and pct(gone, new) > CHURN_PCT:
            out.append("churn %.0f%% (%d of %d), limit %.0f%%" % (pct(gone, new), gone, new, CHURN_PCT))
    if sold >= MIN_SOLD and pct(act, sold) < RATE_PCT:
        out.append("activation rate %.0f%% (%d of %d), needs %.0f%%" % (pct(act, sold), act, sold, RATE_PCT))
    return "; ".join(out)


def weeks(cols, rows: Sequence, log=None) -> Dict[Tuple[str, dt.date], str]:
    """{(rep, Monday of the sale week): why} for the DNQ weeks only. `rows` = the order log as Smart Circle sees it,
    one rep per LOGIN, before any sold-under move. A week Smart Circle has stamped goes by its stamp (`why` is '' when
    the rule does not see it); one it has not stamped for anybody yet goes by the rule."""
    reps = lines_of(cols, rows)
    stamped = {sale_week(x["sold"]) for v in reps.values() for x in v if x["status"]}
    out: Dict[Tuple[str, dt.date], str] = {}
    for rep, lines in reps.items():
        marks = collections.defaultdict(set)
        for x in lines:
            marks[sale_week(x["sold"])].add(x["status"])
        for monday, got in marks.items():
            reason = why(tally(lines, monday - dt.timedelta(days=2)))
            if any(is_dnq(s) for s in got) if monday in stamped else reason:
                out[(rep, monday)] = reason
    if log:
        for (rep, monday), reason in sorted(out.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            log("[nds] DNQ: %s, sales of %s-%s%s%s" % (rep, "%d/%d" % (monday.month, monday.day),
                                                       "%d/%d" % ((monday + dt.timedelta(days=6)).month, (monday + dt.timedelta(days=6)).day),
                                                       " -- " + reason if reason else "", "" if monday in stamped else " (not stamped yet)"))
    return out
