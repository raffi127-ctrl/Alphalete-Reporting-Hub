"""NDS Activation Revenue off the Tableau order log: each line on the day AT&T activated it, priced the way the deposit pays.

Carlos 2026-12-10: "When I look at the revenue overview, it doesn't look like
the total for week ending 12/6 is what the direct deposit showed, so find out
where that discrepancy is." The board said $17,503, the deposit paid $19,915:
  * $2,224: two reps who sold and left the NDS Sales Board roster (Esmeralda
    Gonzalez 8 lines, Elisa Diaz-Garcia 1). The SaraPlus order history is cut
    to the roster, so their lines were never on the board.
  * $223: a line SaraPlus never dated (sold 11/6, activated 12/5).
  * $15: a Next Up add-on (SaraPlus does not show it; $90 more sat on
    Esmeralda's lines).
  * -$50: two watches the deposit does not pay.
The order log has all of it: AT&T's own activation day, IF/OOF, the plan, the
installment plan (Next Up), the device, SCI's own tier status per line, and
every rep. Off the corrected log the 12/6 deposit comes out to the dollar, in
every part (base 16,575 / plan 995 / Next Up 105 / tier 2,240).

THE RULES, each checked against the deposits 10/25 - 12/6 (Vantura RAW tab):
  * a line pays in the Mon-Sun week AT&T activated it; one that disconnected in
    that same week never pays (23 of 23 unpaid phones);
  * port $213, the customer's own phone $188, $20 less in-footprint, new-number
    $25, upgrade $30 and nothing on top; Extra $10 / Premium $15 and Next Up $15
    ride on a port line;
  * a tablet or watch AT&T sold pays $25, the customer's own one nothing, a
    hotspot nothing;
  * the rep tier is SCI's 'Rep Tier Bonus Status' (DNQ = $0); the sale week in
    progress has none yet, so there it is our own count of the rep's orders,
    $0 for a rep who went into the week DNQ (rep_dnq);
  * $25 'Wireless AIR Bundle' per out-of-footprint port line on an order that
    also has an Internet Air; Internet Air with auto bill pay $123 for sales
    through 11/11, $113 after (the 11/15 and 11/22 deposits).
  * once a deposit is in, its week is what it paid: a line with a cl.DD Date
    counts in that deposit's week (10 lines AT&T posted six days late for 11/7
    and 11/8 were paid on the 11/15 deposit, the only ones in eight weeks), and
    a line the closed deposit skipped is expected on the next one.
A line AT&T has not posted yet takes SaraPlus's day: the day's export is filled
by sara_fill before anything reads it.

Same result shape as line_revenue.compute ("tables" / "detail" / "stats" /
"weeks"), so the Revenue Board's LINES ACTIVATED column reads it unchanged.
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import re
from typing import Dict, List, Optional, Sequence

from automations.nds_metrics import line_revenue as LR
from automations.nds_metrics import rep_dnq
from automations.nds_metrics import revenue_extras as RX
from automations.nds_metrics.run import _c, _parse_date, sow_rates

OPEN_DAYS = 31            # Still Open $ = orders this recent (the SaraPlus board's order window)
LANDED = 5                # this many lines carrying a deposit's date = that deposit is in
AIR_ABP = ((dt.date(2026, 11, 12), 20.0),)      # sold on/after -> the auto-bill-pay part of an Air
RETAIL = re.compile(r"\d\s?(gb|tb|mm)\b", re.I)   # AT&T's own device names carry a size; the customer's own do not
HOTSPOT = ("hotspot", "router", "nighthawk")


def pretty(name: str) -> str:
    """'ROSEANNA JURADO' / 'Elisa diaz-garcia' -> 'Roseanna Jurado' / 'Elisa Diaz-Garcia'."""
    cap = lambda w: w[:1].upper() + w[1:].lower()   # noqa: E731
    return " ".join("-".join(cap(p) for p in w.split("-")) for w in str(name or "").split())


def device_pays(rec: dict) -> bool:
    """A tablet / watch line: paid only when AT&T sold the device (a size in its name). A pending line with
    no device yet is taken as one that will pay."""
    dev = str(rec.get("device") or "")
    hay = (dev + " " + str(rec.get("wireless_type") or "")).lower()
    if any(w in hay for w in HOTSPOT):
        return False
    return not dev.strip() or bool(RETAIL.search(dev))


def base_price(rec: dict, sold: Optional[dt.date], rates: dict) -> float:
    kind = RX.line_kind(rec)
    if kind == "device" and not device_pays(rec):
        return 0.0
    if kind == "air" and str(rec.get("abp") or "").strip().upper() == "Y":
        bonus = float(rates["internet_air"]["auto_bill_pay_bonus"])
        for since, b in AIR_ABP:
            if sold and sold >= since:
                bonus = b
        return float(rates["internet_air"]["activation"]) + bonus
    return RX.board_line_price(rec, rates)


def tier_counts(cols, rows: Sequence, rates: dict, double_days) -> Dict[tuple, int]:
    """{(rep, tier-week Monday): orders with a port line}, a double-tier day counting twice."""
    i_rep, i_od = cols.need("rep", "rep"), cols.need("order date", "sp.order date (copy)", "sp.order date", "order date")
    i_tn, i_spm = cols.find("spe.tn type", "tn type"), cols.find("sp.spm number", "spm number")
    i_prod = cols.find("product type (broken out)", "product type")
    dbl = set(double_days or rates["rep_tier"].get("double_days") or [])
    seen = {}
    for n, r in enumerate(rows):
        od = _parse_date(_c(cols, r, i_od))
        if od is None or _c(cols, r, i_tn).lower() != "port" or "WIRELESS" not in (_c(cols, r, i_prod).upper() or "WIRELESS"):
            continue
        spm = (_c(cols, r, i_spm) if i_spm is not None else "") or "row%d" % n
        seen[(_c(cols, r, i_rep), LR.tier_week(od), spm)] = 2 if od.isoformat() in dbl else 1
    out: Dict[tuple, int] = collections.Counter()
    for (rep, wk, _spm), k in seen.items():
        out[(rep, wk)] += k
    return out


def tier_dollars(status: str, rep: str, sold: Optional[dt.date], counts: Dict[tuple, int], rates: dict, dnq=(),
                 floor_weeks=()) -> float:
    """SCI's own $ for the line ('0' / '30' / '50' ...; DNQ = 0), else our count for the sale week -- $0 when
    (rep, its Monday) is in `dnq` (rep_dnq.weeks). `floor_weeks` = the tier-week Mondays that hold a double-tier
    day, for a line no deposit has paid yet: there SCI's number never goes below our own count, which counts the
    double day twice (Carlos 12/17: "Tableau may not reflect it right away ... any sales made today was technically
    double tiers"). A DNQ stamp is still $0, and a paid line is what the deposit paid."""
    week = LR.tier_week(sold) if sold is not None else None
    ours = None if week is None or (rep, week) in dnq else LR.tier_rate(counts.get((rep, week), 0), rates)
    s = (status or "").strip()
    if s:
        try:
            stamped = float(s.replace("$", ""))
        except ValueError:
            return 0.0                       # DNQ
        return max(stamped, ours) if ours is not None and week in floor_weeks else stamped
    return 0.0 if ours is None else ours


def floor_weeks_of(double_days) -> set:
    """The tier-week Mondays holding a double-tier day ('2026-12-17' -> Mon 12/14)."""
    out = set()
    for d in double_days or ():
        try:
            out.add(LR.tier_week(dt.date.fromisoformat(str(d)[:10])))
        except ValueError:
            continue
    return out


def pay_day(act: Optional[dt.date], dd: Optional[dt.date], base: float, landed) -> Optional[dt.date]:
    """The day whose Mon-Sun week the line's money belongs to: the deposit that paid it; else the day it
    activated, or the Monday after when that week's deposit is already in and left a paying line out."""
    if dd is not None:
        return act if act is not None and LR.week_bounds(act)[3] == dd else dd
    if act is not None and base > 0 and LR.week_bounds(act)[3] in landed:
        return LR.week_bounds(act)[3] + dt.timedelta(days=1)
    return act


def compute(cols, rows: Sequence, today: dt.date, rates: Optional[dict] = None, double_days=None,
            logins: Optional[Sequence] = None, protect: Optional[dict] = None) -> dict:
    """`rows` = every line on the owner, one per line (load_crew's owner_lines), sold-under moves applied.
    `logins` = the same rows before those moves: the tier is earned on the login a sale was rung under."""
    rates = rates or sow_rates()
    logins = logins if logins is not None and len(logins) == len(rows) else rows
    wk = LR.week_bounds(today)
    idx = RX.column_index(cols)
    i_rep, i_od = cols.need("rep", "rep"), cols.need("order date", "sp.order date (copy)", "sp.order date", "order date")
    i_st, i_sd = cols.need("status", "dtr status"), cols.find("dtr status date", "status date")
    i_act, i_post = cols.find("dtr active date"), cols.find("spe.dtr posted date", "posted date")
    i_dd, i_cu = cols.find("cl.dd date"), cols.find("customer name")
    i_tier, i_spm = cols.find("rep tier bonus status"), cols.find("sp.spm number", "spm number")
    g = lambda r, i: _c(cols, r, i) if i is not None else ""   # noqa: E731
    dead_word = lambda s: any(w in s.lower() for w in ("disconnect", "cancel")) and "pending" not in s.lower()   # noqa: E731
    counts = tier_counts(cols, logins, rates, double_days)
    floor = floor_weeks_of(double_days or rates["rep_tier"].get("double_days") or [])   # tier_counts' own days
    dnq = rep_dnq.weeks(cols, logins)
    closed = collections.Counter(_parse_date(g(r, i_dd)) for r in rows)
    landed = {d for d, n in closed.items() if d is not None and n >= LANDED}
    first: Dict[str, tuple] = {}             # order -> (first pay day, rep), for a protection plan
    with_air = {g(r, i_spm) for r in rows if g(r, i_spm) and RX.line_rec(cols, r, idx)["prod"] == "Air"}
    reps: Dict[str, dict] = {}
    detail: List[dict] = []
    stats = collections.Counter()
    for r, login in zip(rows, logins):
        rep_raw = g(r, i_rep)
        rec = RX.line_rec(cols, r, idx)
        if not rep_raw or rec["prod"] not in ("Wireless", "Air"):
            continue
        rep, sold, status = pretty(rep_raw), _parse_date(g(r, i_od)), g(r, i_st)
        a = reps.setdefault(rep, LR._fresh())
        kind = RX.line_kind(rec)
        port = rec["prod"] == "Wireless" and str(rec["tn_type"]).strip().lower() == "port" and kind in ("new phone", "byod")
        base = base_price(rec, sold, rates)
        act, dd = _parse_date(g(r, i_act)) or _parse_date(g(r, i_post)), _parse_date(g(r, i_dd))
        dead = _parse_date(g(r, i_sd)) if dead_word(status) else None
        plan = nu = tier = bundle = 0.0
        if port:
            plan = LR.addon_of(rec["package"], rates)
            nu = float(rates["addons"].get("next_up", 15)) if RX.has_next_up(rec) else 0.0
            tier = tier_dollars(g(r, i_tier), g(login, i_rep), sold, counts, rates, dnq,
                                floor if dd is None else ())        # unpaid: a lagging stamp can't undercount a double day
            oof = str(rec["if_oof"]).strip().upper() != "IF"
            bundle = float(rates["addons"].get("oof_bundle_with_internet_air", 25)) if oof and g(r, i_spm) in with_air else 0.0
        where = "open"
        if dead is not None:
            if act is not None and dd is None and LR.week_bounds(act)[2] == LR.week_bounds(dead)[2]:
                act = None                    # activated and gone the same week: never paid
            where = LR._bucket(a, "can", dead, base, wk)
            stats["dead"] += 1
        pays = pay_day(act, dd, base, landed)
        if pays is not None:
            spm = g(r, i_spm).upper()
            if spm and (spm not in first or pays < first[spm][0]):
                first[spm] = (pays, rep)
            where = LR._bucket(a, "posted", pays, base + plan + nu + tier + bundle, wk) + ("+can" if dead else "")
            stats["active"] += 1
            if where.startswith("posted_"):
                w = where.split("_")[1].split("+")[0]
                for k, v in (("base", base), ("plan", plan), ("nextup", nu), ("tier", tier), ("bundle", bundle)):
                    stats["%s_$_%s" % (k, w)] += v
                stats["lines_%s" % w] += 1
        elif dead is None and not dead_word(status):
            if sold and (today - sold).days <= OPEN_DAYS:
                a["open"] += base
                stats["open"] += 1
            else:
                where = "old"
        stats["lines"] += 1
        detail.append({
            "rep": rep, "customer": g(r, i_cu), "order_id": g(r, i_spm), "order_date": g(r, i_od),
            "line": "AIR" if kind == "air" else str(len(detail) + 1), "type": rec["tn_type"], "device_type": rec["wireless_type"],
            "device": rec["device"], "plan": rec["package"], "status": status, "first_active": "", "src": "log",
            "first_dead": "", "activation": act.isoformat() if act else "", "dead": dead.isoformat() if dead else "",
            "kind": kind, "base": base, "addon": plan + nu, "tier": tier, "bundle": bundle, "bucket": where})

    # Protection plans (the SaraPlus order grid): paid with the order's first activated line, at the sale day's rate.
    for oid, pr in (protect or {}).items():
        try:
            sold_n = int(float(pr.get("sold") or 0))
        except (TypeError, ValueError):
            sold_n = 0
        hit = first.get(str(oid).strip().upper())
        if sold_n <= 0 or hit is None:
            continue
        od = next((_parse_date(g(r, i_od)) for r in rows if g(r, i_spm).upper() == str(oid).strip().upper()), None)
        amt = sold_n * LR.protect_rate(pr.get("plan", ""), od, rates)
        where = LR._bucket(reps[hit[1]], "posted", hit[0], amt, wk)
        if where.startswith("posted_"):
            stats["protect_$_" + where.split("_")[1]] += amt
        detail.append({"rep": hit[1], "customer": pr.get("customer", ""), "order_id": oid, "order_date": str(od or ""),
                       "line": "PROTECT", "type": "protection", "device_type": "", "device": "", "plan": pr.get("plan", ""),
                       "status": pr.get("status", ""), "first_active": "", "src": "grid", "first_dead": "",
                       "activation": hit[0].isoformat(), "dead": "", "kind": "protect x%d" % sold_n, "base": amt, "addon": 0.0,
                       "tier": 0.0, "bundle": 0.0, "bucket": where})

    def table(start, end, pk, ck):
        out = [{"rep": rep, "posted": round(a[pk]), "pending": round(a["open"]), "canceled": round(a[ck])}
               for rep, a in reps.items() if round(a[pk]) or round(a["open"]) or round(a[ck])]
        out.sort(key=lambda x: (-x["posted"], x["rep"].lower()))
        return {"label": LR.label(start, end), "rows": out,
                "totals": {k: sum(x[k] for x in out) for k in ("posted", "pending", "canceled")}}
    ls, le, ts, te = wk
    return {"tables": {"last": table(ls, le, "posted_last", "can_last"), "this": table(ts, te, "posted_this", "can_this")},
            "detail": detail, "stats": stats, "weeks": wk, "source": "log"}


def count_tables(res: dict) -> Dict[str, dict]:
    """The $ tables' own lines, counted instead of priced: the Activation Report over the Revenue Overview (Carlos
    2026-12-10, its weeks: "Would Monday - Sunday be correct?" -- it was whole SaraPlus orders, Sun-Sat, and read 84
    for a week the deposit paid 87 lines). Posted = the lines that pay in that week, Cancelled = the ones that died in
    it, Still Open = not activated yet. A line that pays nothing (the customer's own watch, a hotspot) is not counted;
    a protection plan is not a line. Takes line_revenue.compute's result too (the SaraPlus backup)."""
    ls, le, ts, te = res["weeks"]
    reps: Dict[str, collections.Counter] = {}
    for d in res["detail"]:
        if d["line"] == "PROTECT" or not d["base"]:
            continue
        a, where, dead = reps.setdefault(d["rep"], collections.Counter()), d["bucket"], _parse_date(d.get("dead"))
        a[where.split("+")[0]] += 1                      # posted_last / posted_this / can_last / can_this / open
        if where.endswith("+can") and dead:              # paid in one week, gone in another: it is in both columns
            a["can_last" if ls <= dead <= le else "can_this" if ts <= dead <= te else "-"] += 1

    def table(start, end, w):
        rows = [{"rep": rep, "posted": a["posted_" + w], "pending": a["open"], "canceled": a["can_" + w]} for rep, a in reps.items()
                if a["posted_" + w] or a["open"] or a["can_" + w]]
        rows.sort(key=lambda x: (-x["posted"], -x["pending"], x["rep"].lower()))
        return {"label": LR.label(start, end), "rows": rows,
                "totals": {k: sum(x[k] for x in rows) for k in ("posted", "pending", "canceled")}}
    return {"last": table(ls, le, "last"), "this": table(ts, te, "this")}


def parts(stats, w: str) -> str:
    """'45 line(s): base $16,575 + plan $995 + Next Up $105 + tier $2,240 + Air bundle $0' for the log."""
    d = lambda k: format(int(round(stats.get("%s_$_%s" % (k, w), 0))), ",")   # noqa: E731
    return "%d line(s): base $%s + plan $%s + Next Up $%s + tier $%s + Air bundle $%s + Protect $%s" % (
        stats.get("lines_%s" % w, 0), d("base"), d("plan"), d("nextup"), d("tier"), d("bundle"), d("protect"))


COUNT_SUBTITLE = ("NDS -- lines by activation week, Mon-Sun like the deposit: every line it pays counts as one (%s).\n"
                  "Cancelled = canceled or disconnected that week. Still Open = not activated yet.")
SUBTITLE = ("NDS -- $ by activation week, Mon-Sun like the deposit. Each line on the day AT&T activated it (Tableau's order log).\n"
            "Plan add-ons, Next Up and the rep tier bonus are in. Every rep in the office is on it. Order log pulled %s.")


# ------------------------------------------------- against the deposit ----

SCOUTLY = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"       # the Vantura board; its RAW tab = the deposit detail
CAMPAIGNS = ("NDS Wireless", "RES-ATT-OOF")       # what the deposit calls it: through WE 11/15, and since


def money(v) -> float:
    s = str(v or "").replace("$", "").replace(",", "").strip()
    neg = s.startswith(("(", "-"))
    try:
        return float(s.strip("()-") or 0) * (-1 if neg else 1)
    except ValueError:
        return 0.0


def deposit_parts(values: Sequence[Sequence[str]]) -> Dict[str, dict]:
    """The RAW tab -> {'12.6': {'parts': Counter(base / plan / nextup / tier / bundle / protect / chargeback),
    'lines': n, 'reps': Counter({rep: $})}} for the NDS campaign."""
    ix = {str(h).strip(): i for i, h in enumerate(values[0])}
    g = lambda r, h: str(r[ix[h]]).strip() if h in ix and ix[h] < len(r) else ""   # noqa: E731
    out: Dict[str, dict] = {}
    for r in values[1:]:
        if g(r, "Campaign") not in CAMPAIGNS:
            continue
        w = out.setdefault(g(r, "Week Ending"), {"parts": collections.Counter(), "lines": 0, "reps": collections.Counter()})
        amt, prod, cat = money(g(r, "Total $ to ICD")), g(r, "Product"), g(r, "Category")
        is_base = g(r, "Commission Type") == "Base"
        k = ("chargeback" if amt < 0 else "base" if is_base else "tier" if "Volume" in cat + prod else "nextup" if "Next Up" in prod
             else "bundle" if "Bundle" in prod else "protect" if "rotect" in prod else "plan")
        w["parts"][k] += amt
        w["lines"] += bool(is_base and amt > 0)
        w["reps"][pretty(g(r, "Rep Name"))] += amt
    return out


def deposit_check(today: dt.date, log=print) -> int:
    """--deposit-check: what this module gives for every deposited week still on the order log, next to the deposit.
    Read-only: today's cached export, the RAW tab, the log."""
    from automations.nds_metrics import double_tier
    from automations.nds_metrics import run as R
    from automations.recruiting_report.fill import open_by_key
    cols, crew = R.load_crew(R.pull(today, log=log), log=lambda *_a, **_k: None)
    logins = getattr(cols, "owner_lines", None) or crew
    _c2, rows, _rules = R.sold_under_lines(cols, crew, logins, log=log)
    dbl = sorted(double_tier.days(sow_rates()["rep_tier"].get("double_days") or [], log=log))
    sh = open_by_key(SCOUTLY)
    raw = next(w for w in sh.worksheets() if w.title.strip().lower() == "raw")
    dep = deposit_parts(raw.get_all_values())
    i_dd = cols.find("cl.dd date")
    weeks = sorted({d for d in (_parse_date(_c(cols, r, i_dd)) for r in rows) if d and d.weekday() == 6})
    res = {}
    for sun in weeks:
        d = dep.get("%d.%d" % (sun.month, sun.day))
        if not d:
            continue
        res = compute(cols, rows, sun + dt.timedelta(days=3), double_days=dbl, logins=logins,
                      protect=LR.load_protect(today, log=lambda *_a, **_k: None))
        got, paid = res["tables"]["last"]["totals"]["posted"], sum(d["parts"].values())
        log("[deposit] WE %d/%d: board $%s, deposit $%s (%+d); board %s | deposit %d line(s): %s" % (
            sun.month, sun.day, format(got, ","), format(int(round(paid)), ","), round(got - paid), parts(res["stats"], "last"),
            d["lines"], ", ".join("%s $%s" % (k, format(int(round(v)), ",")) for k, v in d["parts"].most_common())))
    if res:
        sun = weeks[-1]
        d = dep.get("%d.%d" % (sun.month, sun.day)) or {"reps": {}}
        board = {r["rep"]: r["posted"] for r in res["tables"]["last"]["rows"]}
        for rep, amt in sorted(d["reps"].items(), key=lambda kv: -kv[1]):
            key = RX.match_rep(rep, list(board))
            b = board.pop(key, 0) if key else 0
            log("[deposit] WE %d/%d %-38s board $%6s  deposit $%6s%s" % (
                sun.month, sun.day, rep[:38], format(b, ","), format(int(round(amt)), ","), "" if abs(b - amt) < 1 else "   <- differs"))
        for rep, b in board.items():
            if b:
                log("[deposit] WE %d/%d %-38s board $%6s  deposit $     0   <- differs" % (sun.month, sun.day, rep[:38], format(b, ",")))
    print("=== done ===", flush=True)
    return 0
