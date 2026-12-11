"""NDS Activation Revenue, priced per LINE -- the way the direct deposit pays.

SINCE 2026-12-10 THE BOARD'S NUMBERS COME OFF THE ORDER LOG (log_revenue);
this SaraPlus count is the backup and the cross-check in the log (prepare()).

Carlos 2026-11-06, after the $6,153 board vs $6,311 deposit reconciliation
("you should price each individual line and add internet air"):

WHAT THE DEPOSIT DOES (Vantura RAW tab, Campaign 'NDS Wireless'): one Base
row per LINE, dated the day THAT line activated (Port Line $213 OOF / $193
IF, BYOD - Port $188); an Add On row per line for its plan (Unlimited Extra
$10 / Premium $15, Protect $15); one AIR row per Internet Air install ($93 +
$30 auto bill pay); a $25 'Wireless AIR Bundle' Campaign row per activated
OOF port/BYOD line when the order also has an Air install (WE 11.8: Elisa
2x, Smedra 3x); a $15 'Next Up' Add On row per enrolled line -- NOT MODELED:
'Next Up' appears nowhere in the SOH export or the wireless feed (probed
2026-11-11), so it is DD-only like the tier DNQ rule; plus the rep's monthly
Tier Volume Bonus rows. Its weeks run Monday..Sunday (WE 11.1 = 10/26..11/1).

WHAT THIS BOARD DOES: the same, from what SaraPlus shows today.
  * lines + statuses: the NDS Wireless Resolution Report (wireless_pull's
    daily cache, parsed by sp_order_log.wireless_lines) -- the per-line view
    Carlos means by "on sara plus ... you can see the status of each
    individual line". The Sales Order History (SOH) export is order-level:
    'Active' there only means the FIRST line activated.
  * a line's activation DAY: sp_order_log's activation tracker (the day a
    line FIRST showed Active). Every run replays ALL cached feeds oldest ->
    newest into it, so history survives a missed morning and does not
    depend on which order-log path ran. A flip seen by the 06:10 pull
    happened two days before (LIVE_FLIP_LAG_DAYS -- SaraPlus runs a day
    behind AT&T, the pull another); a line already Active the first time it
    was ever seen takes the order's SOH active date (src "order"), or its
    order date when the SOH has none (src "orderdate").
  * price: sow_rates.json at base comp -- port $213 / BYOD port $188 / new
    line $25 / upgrade $30 / tablet $25, OOF rates (no IF/OOF flag anywhere
    in SaraPlus); the plan's Unlimited Extra ($10) / Premium ($15) rides on
    an Active line; Internet Air $93 (+$30 when the order has ABP) from the
    SOH Internet columns, on its install date.
  * rep tier bonus (Sean Balderrama 10/19): the rep's ELIGIBLE ORDERS in
    the Mon-Sun SALE week (an order with a port line; double-tier days count
    twice) set a rate -- 4 orders $30, 5-6 $50, 7-8 $75, 9+ $110 -- paid on
    each of those orders' port lines when the line activates. Added to the
    line's posted $ in its activation week. DNQ is not modeled HERE (this is
    the SaraPlus backup); log_revenue, the order log's count, has it.
  * in-footprint: the Tableau NDS order log's IF/OOF column, joined to the
    feed line by phone number (Carlos 2026-11-06: "on the order log you can
    see if its in foot print") -> port $193 / BYOD $168 instead of $213 /
    $188. A number the order log has not seen yet prices OOF.
  * double-tier days: double_tier.py reads Sean's "Double Tier Bonus - <date>"
    emails off Raf's inbox every run (seed + cache in sow_rates / output).
  * Protect Advantage: the SaraPlus Sales Order History GRID (not its CSV
    export) shows 'Protection Plans Sold' / 'Protection Plan' / 'Plan Status'
    per order; run._grid_protect pages through it after the export into
    nds_protect_<date>.json, and each plan is priced ($25 / $75 for sales
    through 11/2, $15 / $50 from 11/3) with the order's first activated line.
  * NOT priced: the rep tier DNQ rule (rep_dnq.py; log_revenue applies it).
  * weeks: Monday..Sunday like the deposit -- "last week" is the week the
    Wednesday deposit pays.
  * Cancelled $: a line now Disconnected/Cancelled, in the week it died
    (the day the feed first showed it dead, else the order's cancel date).
    A line that was paid in an EARLIER week stays posted there as well --
    that is the chargeback coming.
  * Still Open $: every line not yet Active and not dead, whatever its week.
An order the feed does not carry (window edge, feed missing) is priced the
old way -- at order level on its SOH active date -- and the log counts them.

    lucy rerun nds_metrics --only activation_revenue              # dry
    lucy rerun nds_metrics_probe --line-calib   # lines vs the deposit
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_metrics.run import (OUT_DIR, _parse_date, _soh_cell,
                                         price_order, sow_rates)

# The feed is pulled ~06:10. Calibrated against the WE 11.1 deposit
# (probe --line-calib, 2026-11-06): with feeds on consecutive mornings, a
# line AT&T activated on day D shows Active in the pull of D+2 (SaraPlus
# itself runs a day behind AT&T) -- 8 of the 9 flips with back-to-back feeds
# sat exactly two mornings after the deposit's activation date, one sat one
# morning after. Two keeps every one of them in the deposit's week.
LIVE_FLIP_LAG_DAYS = 2
DEAD_WORDS = ("disconnect", "cancel")
FEED_RE = re.compile(r"^nds_wireless_(\d{4}-\d{2}-\d{2})\.html$")


# ---------------------------------------------------------------- weeks ----

def week_bounds(today: dt.date) -> Tuple[dt.date, dt.date, dt.date, dt.date]:
    """(last_start, last_end, this_start, this_end) as MONDAY..SUNDAY weeks
    -- the deposit's weeks (WE Sunday), unlike the Sun..Sat weeks the other
    boards use (att_order_log.payout.week_bounds)."""
    this_start = today - dt.timedelta(days=today.weekday())
    this_end = this_start + dt.timedelta(days=6)
    return (this_start - dt.timedelta(days=7),
            this_start - dt.timedelta(days=1), this_start, this_end)


def label(start: dt.date, end: dt.date) -> str:
    return "WE {}.{}: {}.{} - {}.{}".format(end.month, end.day, start.month,
                                           start.day, end.month, end.day)


def _iso(v) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


# ---------------------------------------------------------- feed + ledger ----

def cached_feeds(out_dir: Optional[Path] = None) -> List[Tuple[dt.date, Path]]:
    """Every cached wireless feed, oldest first."""
    out = []
    for p in (out_dir or OUT_DIR).glob("nds_wireless_*.html"):
        m = FEED_RE.match(p.name)
        if not m:
            continue
        d = _iso(m.group(1))
        if d is None or p.stat().st_size < 2000:
            continue
        out.append((d, p))
    return sorted(out)


def soh_dates(ix, orders) -> Tuple[Dict[str, str], Dict[str, Optional[dt.date]]]:
    """({order id: active date ISO} for the tracker's seed, {order id:
    cancel date}) off the SOH export."""
    active, cancel = {}, {}
    for r in orders:
        oid = _soh_cell(ix, r, "Order ID")
        if not oid:
            continue
        d = _parse_date(_soh_cell(ix, r, "Wireless Active Date"))
        if d:
            active[oid] = d.isoformat()
        cancel[oid] = _parse_date(_soh_cell(ix, r, "Wireless Cancel Date"))
    return active, cancel


def parse_feed(data: bytes) -> List[dict]:
    """A cached wireless feed -> sp_order_log-shaped line dicts (order_id,
    customer, order_date, salesperson, order_status, line_idx, line_type,
    device_type, tn, device, plan, line_status, ship_date, delivered,
    port_status), read with nds_metrics.wireless_pull.parse -- the parser the
    NDS Order Log tab uses. It reads BOTH shapes this dealer serves (the
    Excel export and the grid scrape the pull falls back to) and SPM orders;
    sp_order_log.wireless_lines.parse_wireless_xls returned nothing for the
    scrape days (10/31, 11/4-11/6 on the first calibration) and hung an SPM
    order's lines on the previous DSI order. Dedupes the nested-table
    double rendering by (order, line, number)."""
    import html as _html
    from automations.nds_metrics import wireless_pull as NW
    from automations.sp_order_log.wireless_lines import norm_tn
    _orders, lines = NW.parse(data, log=lambda *_a, **_k: None)
    out, seen = [], set()

    def u(v):
        return _html.unescape(str(v or "")).replace("\xa0", " ").strip()

    for ln in lines:
        idx = u(ln.get("line_no"))
        if not idx.isdigit():          # "Resolve Order" rows carry no number
            continue
        oid = u(ln.get("dsi"))
        tn = norm_tn(u(ln.get("device")))        # the Line Number cell
        key = (oid, idx, tn)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "order_id": oid, "customer": u(ln.get("customer")),
            "order_date": u(ln.get("order_date")),
            "salesperson": u(ln.get("rep")),
            "order_status": u(ln.get("order_status")),
            "line_idx": idx, "line_type": u(ln.get("line_type")),
            "device_type": u(ln.get("line_number")),  # the Device Type cell
            "tn": tn, "device": u(ln.get("line_phone")),   # the device model
            "plan": u(ln.get("plan")), "line_status": u(ln.get("line_status")),
            "ship_date": u(ln.get("ship_date")), "delivered": u(ln.get("delivered")),
            "port_status": u(ln.get("port_status")),
        })
    return out


def replay(feeds: Sequence[Tuple[dt.date, Path]], soh_active: Dict[str, str],
           log=print, save: bool = True):
    """Fold every cached feed, oldest first, into sp_order_log's activation
    tracker. first_active / first_dead never move once stamped, so a
    replay is idempotent -- the board no longer depends on which order-log
    path ran each morning. -> (state, newest feed date, its lines)."""
    from automations.sp_order_log import wireless_lines as WL
    state = WL.load_state()
    before = len(state)
    newest_date, newest_lines = None, []
    folded = []
    for d, p in feeds:
        try:
            lines = parse_feed(p.read_bytes())
        except Exception as e:  # noqa: BLE001
            log(f"[nds] feed {p.name} unreadable ({type(e).__name__}) -- skipped")
            continue
        if not lines:
            log(f"[nds] feed {p.name}: zero lines -- skipped")
            continue
        WL.update_state(state, lines, d, {}, soh_active,
                        log=lambda *_a, **_k: None)
        if not folded:
            # The EARLIEST feed: a line already Active on first sight with no
            # SOH active date to borrow (a Partial order) got stamped "live"
            # on this day, which is only "active on or before". Date it at
            # its ORDER date instead -- 2026-11-06: Yesenia Cordero's tablet
            # (order 10/20, paid 10/22) showed as a 10/28 activation.
            for ln in lines:
                rec = state.get(WL.line_key(ln))
                if (rec and rec.get("src") == "live"
                        and rec.get("first_active") == d.isoformat()):
                    od = _parse_date(ln.get("order_date", ""))
                    rec["first_active"] = (od or d).isoformat()
                    rec["src"] = "orderdate"
        folded.append(d)
        newest_date, newest_lines = d, lines
    if folded:
        log(f"[nds] line ledger: {len(folded)} feed day(s) replayed "
            f"{folded[0]}..{folded[-1]}, {len(state)} line(s) tracked "
            f"(was {before})")
        if save:
            WL.save_state(WL.prune_state(state, newest_date))
    else:
        log("[nds] line ledger: NO cached wireless feed -- order-level "
            "pricing for every order")
    return state, newest_date, newest_lines


# -------------------------------------------------------------- pricing ----

def activation_date(rec: Optional[dict],
                    floor: Optional[dt.date] = None) -> Optional[dt.date]:
    """The line's activation day: a live flip less the feed lag, never
    earlier than `floor` (the order's SOH active date = its FIRST line's
    activation, so no later line can precede it)."""
    if not rec:
        return None
    d = _iso(rec.get("first_active"))
    if d and rec.get("src") == "live":
        d -= dt.timedelta(days=LIVE_FLIP_LAG_DAYS)
        if floor and d < floor:
            d = floor
    return d


def dead_date(rec: Optional[dict], line_status: str,
              soh_cancel: Optional[dt.date]) -> Optional[dt.date]:
    if not any(w in (line_status or "").lower() for w in DEAD_WORDS):
        return None
    d = _iso((rec or {}).get("first_dead"))
    if d:
        return d - dt.timedelta(days=LIVE_FLIP_LAG_DAYS)
    return soh_cancel


def is_byod(ln: dict) -> bool:
    lt = (ln.get("line_type") or "").strip().lower()
    hay = " ".join(str(ln.get(k) or "") for k in
                   ("device_type", "device", "plan")).lower()
    return lt == "byod" or "byod" in hay


def price_line(ln: dict, rates: Optional[dict] = None,
               infp: bool = False) -> Tuple[float, str]:
    """-> (base $, kind) for one feed line. `infp` = the order log marks the
    number in-footprint (port $193 / BYOD $168 instead of $213 / $188). Air
    lines are $0 here: Internet Air is priced off the SOH's Internet columns
    (which carry the install date); an AIA line on the wireless report would
    double it."""
    sw = (rates or sow_rates())["wireless"]
    fp = "INFP" if infp else "OOF"
    lt = (ln.get("line_type") or "").strip().lower()
    hay = " ".join(str(ln.get(k) or "") for k in
                   ("device_type", "device")).lower()
    if lt == "aia" or "aia" in hay or "internet air" in hay:
        return 0.0, "air"
    if lt in ("tablet", "wearable") or "ipad" in hay or "tablet" in hay \
            or "watch" in hay:
        return float(sw["tablet_wearable_nonbyod"]), "tablet"
    if lt == "new":
        return float(sw["new_line"]), "new"
    if lt == "upgrade":
        return float(sw["upgrade_voice"]), "upgrade"
    if lt in ("port", "byod", ""):
        if is_byod(ln):
            return float(sw["port_byod"][fp]), "byod port" + (" IF" if infp else "")
        return float(sw["port_nonbyod"][fp]), "port" + (" IF" if infp else "")
    return 0.0, "unpriced:" + lt


def if_numbers(cols, rows, log=print) -> set:
    """Phone numbers the Tableau NDS order log marks in-footprint (its IF/OOF
    column), normalized like the feed's tn. The SaraPlus export carries no
    footprint flag; the order log does (Carlos 2026-11-06: "on the order log
    you can see if its in foot print")."""
    from automations.sp_order_log.wireless_lines import norm_tn
    i_f = cols.find("if/oof")
    i_tn = cols.find("spe.tn")
    if i_f is None or i_tn is None:
        log("[nds] order log: no IF/OOF or spe.TN column -- every line priced OOF")
        return set()
    vocab = collections.Counter()
    out = set()
    for r in rows:
        if len(r) <= max(i_f, i_tn):
            continue
        v = str(r[i_f]).strip().upper()
        vocab[v or "(blank)"] += 1
        tn = norm_tn(r[i_tn])
        if tn and (v in ("IF", "INFP", "IN FOOTPRINT", "IN-FOOTPRINT", "IN FOOT PRINT")
                   or v.startswith("INFP") or v.startswith("IF ")):
            out.add(tn)
    log("[nds] order log IF/OOF: " + ", ".join("%s=%d" % kv for kv in vocab.most_common(6))
        + "; %d in-footprint number(s)" % len(out))
    return out


def addon_of(plan: str, rates: Optional[dict] = None) -> float:
    ad = (rates or sow_rates())["addons"]
    p = (plan or "").lower()
    if "premium" in p:
        return float(ad["unlimited_premium"])
    if "extra" in p:
        return float(ad["unlimited_extra"])
    return 0.0


def assign_byod(order_lines: List[dict], n_byod: int) -> None:
    """The SOH counts the order's BYOD lines; when the feed's own words mark
    none of them, flag that many port lines as BYOD (unshipped ones first
    -- a BYOD line ships no phone) so the order prices at its SOH mix."""
    marked = sum(1 for ln in order_lines if is_byod(ln))
    if n_byod <= 0 or marked >= n_byod:
        return
    ports = [ln for ln in order_lines
             if (ln.get("line_type") or "").strip().lower() in ("port", "")
             and not is_byod(ln)]
    ports.sort(key=lambda ln: (bool((ln.get("ship_date") or "").strip()),
                               str(ln.get("line_idx") or "").zfill(3)))
    for ln in ports[:n_byod - marked]:
        ln["_byod_assumed"] = True
        ln["device_type"] = ((ln.get("device_type") or "") + " BYOD").strip()


# ------------------------------------------------------------- protect ----

def protect_rate(plan: str, sale_date: Optional[dt.date],
                 rates: Optional[dict] = None) -> float:
    """$ per protection plan: Protect Advantage for 4 (the plan text says 4 /
    four) vs for 1, at the rate in force on the SALE date ($25 / $75 through
    11/2, $15 / $50 from 11/3)."""
    periods = (rates or sow_rates()).get("protect_rates", {}).get("periods") or []
    cur = None
    for per in periods:
        if sale_date is None or sale_date >= dt.date.fromisoformat(per["from"]):
            cur = per
    if cur is None:
        return 0.0
    pa4 = bool(re.search(r"(?<!\d)4(?!\d)|four", (plan or "").lower()))
    return float(cur["pa4"] if pa4 else cur["pa1"])


def load_protect(today: dt.date, log=print) -> dict:
    """{order id: {sold, plan, status, ...}} off today's grid sidecar
    (run._grid_protect), else the newest one on disk."""
    import json as _json
    cands = sorted(OUT_DIR.glob("nds_protect_*.json"))
    want = OUT_DIR / f"nds_protect_{today.isoformat()}.json"
    path = want if want.exists() else (cands[-1] if cands else None)
    if path is None:
        log("[nds] protect: no grid sidecar on disk -- protection plans unpriced")
        return {}
    try:
        data = _json.loads(path.read_text())
    except Exception as e:  # noqa: BLE001
        log(f"[nds] protect: {path.name} unreadable ({type(e).__name__}) -- unpriced")
        return {}
    orders = data.get("orders") or {}
    n = sum(1 for o in orders.values() if (o.get("sold") or "0").strip() not in ("", "0", "0.0"))
    log(f"[nds] protect: {path.name}: {len(orders)} order(s), {n} with a plan")
    return orders


# ------------------------------------------------------- rep tier bonus ----

def tier_week(d: dt.date) -> dt.date:
    """The MONDAY starting the Mon..Sun sale week that holds d -- Smart
    Circle's week for the rep tier. Sun..Sat until 2026-12-10: Tableau's own
    'Rep Tier DNQ' page heads its columns 11/9 - 11/15, 11/16 - 11/22, and in
    570 of the 578 rep-weeks (every office) with a Sunday sale the Sunday
    carries the same tier as the Mon-Sat BEFORE it."""
    return d - dt.timedelta(days=d.weekday())


def tier_rate(n_orders: int, rates: Optional[dict] = None) -> float:
    """$ per activated port line for a rep with n eligible orders in the
    sale week: <4 $0, 4 $30, 5-6 $50, 7-8 $75, 9+ $110."""
    rate = 0.0
    for thr, amt in (rates or sow_rates())["rep_tier"]["bands"]:
        if n_orders >= int(thr):
            rate = float(amt)
    return rate


def tier_order_counts(ix, orders, rates: Optional[dict] = None,
                      double_days=None) -> Dict[tuple, int]:
    """{(rep, tier-week Monday): eligible orders}, an order = at least one
    port line (upgrade-only / Air-only orders do not count), a double-tier
    day counts twice (`double_days`: double_tier.days(); the sow_rates seed
    list when not given)."""
    rt = (rates or sow_rates())["rep_tier"]
    dbl = set(double_days) if double_days is not None else set(rt.get("double_days") or [])
    out: Dict[tuple, int] = collections.Counter()
    for r in orders:
        rep = _soh_cell(ix, r, "User Name")
        od = _parse_date(_soh_cell(ix, r, "Order Date"))
        try:
            ports = int(float(_soh_cell(ix, r, "Port Line Count") or 0))
        except ValueError:
            ports = 0
        if not rep or od is None or ports <= 0:
            continue
        out[(rep, tier_week(od))] += 2 if od.isoformat() in dbl else 1
    return out


# ------------------------------------------------------------- the board ----

def _bucket(a: dict, key: str, d: dt.date, amt: float, wk) -> str:
    ls, le, ts, te = wk
    if ls <= d <= le:
        a[key + "_last"] += amt
        return key + "_last"
    if ts <= d <= te:
        a[key + "_this"] += amt
        return key + "_this"
    return "older" if d < ls else "future"


def _fresh():
    return {"posted_last": 0.0, "posted_this": 0.0, "open": 0.0,
            "can_last": 0.0, "can_this": 0.0}


def compute(soh, today: dt.date, lines: Sequence[dict], state: dict,
            rates: Optional[dict] = None, log=print, if_tns=None,
            double_days=None, protect=None) -> dict:
    """The pure core: SOH (ix, orders, pulled_at) + feed lines + tracker
    state (+ the order log's in-footprint numbers, Sean's double-tier days)
    -> {"tables", "detail", "stats"}. No IO."""
    if_tns = set(if_tns or ())
    protect = protect or {}
    from automations.sp_order_log import wireless_lines as WL
    rates = rates or sow_rates()
    ix, orders, _pulled = soh
    wk = week_bounds(today)
    soh_active, soh_cancel = soh_dates(ix, orders)
    by_order = {}
    for r in orders:
        oid = _soh_cell(ix, r, "Order ID")
        if oid:
            by_order[oid] = r
    lines_by_order: Dict[str, List[dict]] = collections.defaultdict(list)
    for ln in lines:
        if ln.get("order_id") in by_order:
            lines_by_order[ln["order_id"]].append(dict(ln))
    reps: Dict[str, dict] = {}
    detail: List[dict] = []
    stats = collections.Counter()
    tier_counts = tier_order_counts(ix, orders, rates, double_days)
    tier_total = {"last": 0.0, "this": 0.0}

    def rep_of(r):
        return _soh_cell(ix, r, "User Name")

    def tier_for(rep, order_date_text):
        od = _parse_date(order_date_text)
        return tier_rate(tier_counts.get((rep, tier_week(od)), 0), rates) if od else 0.0

    for oid, r in by_order.items():
        rep = rep_of(r)
        if not rep:
            continue
        a = reps.setdefault(rep, _fresh())
        panel = lines_by_order.get(oid)
        first_act: Optional[dt.date] = None
        order_dead = any(w in _soh_cell(ix, r, "Wireless Status").lower() for w in DEAD_WORDS)
        # Wireless AIR Bundle: the WE 11.8 deposit pays a $25 'Wireless AIR
        # Bundle' Campaign row per activated OOF port/BYOD line on an order
        # that also has an Internet Air install (Elisa 2 ports + Air -> 2x,
        # Smedra 3 BYODs + Air -> 3x). The sow_rates key existed unwired.
        pkg = _soh_cell(ix, r, "Internet Package").lower()
        ist = _soh_cell(ix, r, "Internet Status").lower()
        air_on_order = ("air" in pkg
                        and not any(w in ist for w in DEAD_WORDS)
                        and bool(ist or _soh_cell(ix, r, "Internet Install Date")))
        if _soh_cell(ix, r, "Wireless Status") or _soh_cell(ix, r, "Wireless Line Count"):
            if panel:
                try:
                    n_byod = int(float(_soh_cell(ix, r, "BYOD Line Count") or 0))
                except ValueError:
                    n_byod = 0
                assign_byod(panel, n_byod)
                for ln in panel:
                    rec = state.get(WL.line_key(ln))
                    infp = bool(ln.get("tn")) and ln.get("tn") in if_tns
                    base, kind = price_line(ln, rates, infp)
                    if infp:
                        stats["if_lines"] += 1
                    act = activation_date(rec, _iso(soh_active.get(oid)))
                    dead = dead_date(rec, ln.get("line_status", ""),
                                     soh_cancel.get(oid))
                    addon = addon_of(ln.get("plan", ""), rates) if act else 0.0
                    tier = (tier_for(rep, _soh_cell(ix, r, "Order Date"))
                            if (act and kind.split(" IF")[0] in ("port", "byod port")) else 0.0)
                    bundle = (float(rates["addons"]["oof_bundle_with_internet_air"])
                              if (air_on_order and act and not infp
                                  and kind.split(" IF")[0] in ("port", "byod port"))
                              else 0.0)
                    amt = base + addon + tier + bundle
                    where = "open"
                    if dead is not None:
                        # SOW: activated-and-disconnected the same week is
                        # never paid -- cancelled only
                        if act is not None and week_bounds(act)[2] == week_bounds(dead)[2]:
                            act = None
                        where = _bucket(a, "can", dead, base, wk)
                        stats["dead"] += 1
                    if act is not None:
                        first_act = act if first_act is None else min(first_act, act)
                        where = _bucket(a, "posted", act, amt, wk) + ("+can" if dead else "")
                        stats["active"] += 1
                        if tier and where.startswith("posted_"):
                            tier_total[where.split("_")[1].split("+")[0]] += tier
                            stats["tier_lines"] += 1
                        if bundle and where.startswith("posted_"):
                            stats["bundle_lines"] += 1
                            stats["bundle_$_" + where.split("_")[1].split("+")[0]] += bundle
                    elif dead is None:
                        a["open"] += base
                        stats["open"] += 1
                    if kind == "air":
                        stats["air_lines_on_feed"] += 1
                    detail.append({
                        "rep": rep, "customer": ln.get("customer", ""),
                        "order_id": oid, "order_date": ln.get("order_date", ""),
                        "line": ln.get("line_idx", ""), "type": ln.get("line_type", ""),
                        "device_type": ln.get("device_type", ""),
                        "device": ln.get("device", ""), "plan": ln.get("plan", ""),
                        "status": ln.get("line_status", ""),
                        "first_active": (rec or {}).get("first_active", ""),
                        "src": (rec or {}).get("src", ""),
                        "first_dead": (rec or {}).get("first_dead", ""),
                        "activation": act.isoformat() if act else "",
                        "dead": dead.isoformat() if dead else "",
                        "kind": kind + (" (BYOD assumed)" if ln.get("_byod_assumed") else ""),
                        "base": base, "addon": addon, "tier": tier,
                        "bundle": bundle, "bucket": where})
                stats["lines"] += len(panel)
            else:
                # not on the wireless report: order-level, the old way
                amt = price_order(ix, r)
                st = _soh_cell(ix, r, "Wireless Status").lower()
                act = _parse_date(_soh_cell(ix, r, "Wireless Active Date"))
                where = "open"
                if any(w in st for w in DEAD_WORDS):
                    d = soh_cancel.get(oid) or act or today
                    where = _bucket(a, "can", d, amt, wk)
                elif act is None:
                    a["open"] += amt
                else:
                    where = _bucket(a, "posted", act, amt, wk)
                stats["orders_off_report"] += 1
                detail.append({
                    "rep": rep, "customer": "", "order_id": oid,
                    "order_date": _soh_cell(ix, r, "Order Date"), "line": "(order)",
                    "type": "order-level", "device_type": "", "device": "",
                    "plan": "", "status": _soh_cell(ix, r, "Wireless Status"),
                    "first_active": "", "src": "soh", "first_dead": "",
                    "activation": act.isoformat() if act else "",
                    "dead": "", "kind": "order", "base": amt, "addon": 0.0,
                    "tier": 0.0, "bucket": where})
        # Protection plans off the SaraPlus grid sidecar: paid with the
        # order's first activated line, at the rate of the sale date.
        pr = protect.get(oid)
        try:
            sold = int(float((pr or {}).get("sold") or 0))
        except ValueError:
            sold = 0
        if sold > 0:
            od = _parse_date(_soh_cell(ix, r, "Order Date"))
            rate = protect_rate((pr or {}).get("plan", ""), od, rates)
            amt = sold * rate
            act_p = first_act or _parse_date(_soh_cell(ix, r, "Wireless Active Date"))
            where = "open"
            if order_dead:
                where = _bucket(a, "can", soh_cancel.get(oid) or act_p or today, amt, wk)
            elif act_p is not None:
                where = _bucket(a, "posted", act_p, amt, wk)
                if where.startswith("posted_"):
                    stats["protect_$_" + where.split("_")[1]] += amt
            else:
                a["open"] += amt
            stats["protect_plans"] += sold
            detail.append({
                "rep": rep, "customer": (pr or {}).get("customer", ""), "order_id": oid,
                "order_date": _soh_cell(ix, r, "Order Date"), "line": "PROTECT",
                "type": "protection", "device_type": "", "device": "",
                "plan": (pr or {}).get("plan", ""), "status": (pr or {}).get("status", ""),
                "first_active": "", "src": "grid", "first_dead": "",
                "activation": act_p.isoformat() if act_p else "", "dead": "",
                "kind": "protect x%d" % sold, "base": amt, "addon": 0.0, "tier": 0.0,
                "bucket": where})
        # Internet Air off the SOH (install date = the deposit's activation);
        # pkg/ist were read at the top of the loop for the bundle check.
        if "air" in pkg and (ist or _soh_cell(ix, r, "Internet Install Date")):
            air = rates["internet_air"]
            amt = float(air["activation"]) + (
                float(air["auto_bill_pay_bonus"])
                if _soh_cell(ix, r, "ABP").upper() == "Y" else 0.0)
            inst = _parse_date(_soh_cell(ix, r, "Internet Install Date"))
            canc = _parse_date(_soh_cell(ix, r, "Internet Cancel Date"))
            where = "open"
            if any(w in ist for w in DEAD_WORDS):
                where = _bucket(a, "can", canc or inst or today, amt, wk)
            elif ist == "active" and inst:
                where = _bucket(a, "posted", inst, amt, wk)
            else:
                a["open"] += amt
            stats["air"] += 1
            detail.append({
                "rep": rep, "customer": "", "order_id": oid,
                "order_date": _soh_cell(ix, r, "Order Date"), "line": "AIR",
                "type": "internet air", "device_type": "", "device": "",
                "plan": _soh_cell(ix, r, "Internet Package"),
                "status": _soh_cell(ix, r, "Internet Status"),
                "first_active": "", "src": "soh", "first_dead": "",
                "activation": inst.isoformat() if inst else "",
                "dead": canc.isoformat() if canc else "", "kind": "air",
                "base": amt, "addon": 0.0, "tier": 0.0, "bucket": where})

    ls, le, ts, te = wk

    def _table(start, end, pk, ck):
        rows = [{"rep": rep, "posted": round(a[pk]),
                 "pending": round(a["open"]), "canceled": round(a[ck])}
                for rep, a in reps.items()]
        rows.sort(key=lambda x: (-x["posted"], x["rep"].lower()))
        totals = {k: sum(x[k] for x in rows)
                  for k in ("posted", "pending", "canceled")}
        return {"label": label(start, end), "rows": rows, "totals": totals}

    tables = {"last": _table(ls, le, "posted_last", "can_last"),
              "this": _table(ts, te, "posted_this", "can_this")}
    stats["tier_last"] = round(tier_total["last"])
    stats["tier_this"] = round(tier_total["this"])
    stats["protect_last"] = round(stats.get("protect_$_last", 0))
    stats["protect_this"] = round(stats.get("protect_$_this", 0))
    return {"tables": tables, "detail": detail, "stats": stats, "weeks": wk}


def log_tables(tables: dict, log=print) -> None:
    """The same grammar the order-level board logged (DD reconciliation
    visibility, Carlos 2026-10-28): act-rev <label>: posted / open /
    cancelled, then one line per rep."""
    for key in ("last", "this"):
        t = tables[key]
        log(f"[nds] act-rev {t['label']}: posted ${t['totals']['posted']:,}"
            f" / open ${t['totals']['pending']:,}"
            f" / cancelled ${t['totals']['canceled']:,}")
        for row in t["rows"]:
            if row["posted"]:
                log(f"[nds]   {key} {row['rep'][:26]}: ${row['posted']:,}")


def prepare(soh, today: dt.date, log=print, save: bool = True,
            tableau=None) -> dict:
    """IO wrapper. Since 2026-12-10 the numbers come off the order log
    (log_revenue, every line on the owner, AT&T's own days -- `tableau` =
    (Cols, rows) off nds_metrics.load_crew): it reproduces the deposits
    10/25 - 12/6 within $25 each, where the SaraPlus count below ran $2,412
    short on 12/6. SaraPlus still runs first: its ledger is saved, its total
    is logged beside the other, and it is the answer when the log can't be
    read (no rows handed in, a column gone)."""
    res = prepare_sara(soh, today, log=log, save=save, tableau=tableau) if soh else None
    if tableau:
        try:
            from automations.nds_metrics import double_tier, log_revenue
            cols, rows = tableau[0], tableau[1]
            dbl = (res or {}).get("double_days") or sorted(double_tier.days(
                sow_rates()["rep_tier"].get("double_days") or [], log=log))
            out = log_revenue.compute(cols, rows, today, double_days=dbl,
                                      logins=getattr(cols, "owner_lines", None),
                                      protect=load_protect(today, log=lambda *_a, **_k: None))
            out["double_days"], out["feed_date"] = dbl, (res or {}).get("feed_date")
            out["pulled_at"] = (res or {}).get("pulled_at")
            for w in ("last", "this"):
                t = out["tables"][w]
                log("[nds] act-rev %s off the order log: $%s = %s%s" % (
                    t["label"], format(t["totals"]["posted"], ","), log_revenue.parts(out["stats"], w),
                    "; SaraPlus count $%s" % format(res["tables"][w]["totals"]["posted"], ",") if res else ""))
            log_tables(out["tables"], log=log)
            return out
        except Exception as e:  # noqa: BLE001 -- the board still ships, off SaraPlus
            log(f"[nds] act-rev: NOTE the order log could not be priced ({type(e).__name__}: {str(e)[:160]})"
                " -- SaraPlus's count instead")
    if res is None:
        raise RuntimeError("no SaraPlus orders and no readable order log")
    log_tables(res["tables"], log=log)
    return res


def prepare_sara(soh, today: dt.date, log=print, save: bool = True,
                 tableau=None) -> dict:
    """The SaraPlus count: cached feeds -> replayed ledger -> the order log's
    in-footprint numbers (`tableau` = (Cols, rows) off nds_metrics.load_crew)
    -> Sean's double-tier days off the inbox -> compute()."""
    from automations.nds_metrics import double_tier
    ix, orders, pulled_at = soh
    rates = sow_rates()
    soh_active, _ = soh_dates(ix, orders)
    feeds = cached_feeds()
    state, feed_date, lines = replay(feeds, soh_active, log=log, save=save)
    if_tns = if_numbers(tableau[0], tableau[1], log=log) if tableau else set()
    if not tableau:
        log("[nds] no order log rows handed in -- every line priced OOF")
    dbl = double_tier.days(rates["rep_tier"].get("double_days") or [], log=log)
    protect = load_protect(today, log=log)
    res = compute(soh, today, lines, state, rates=rates, log=log,
                  if_tns=if_tns, double_days=dbl, protect=protect)
    res["double_days"] = sorted(dbl)
    res["feed_date"] = feed_date
    res["pulled_at"] = pulled_at
    s = res["stats"]
    log(f"[nds] act-rev lines: {s['lines']} on the wireless report "
        f"({s['active']} active, {s['open']} open, {s['dead']} dead), "
        f"{s['orders_off_report']} order(s) off the report priced at order "
        f"level, {s['air']} Internet Air, {s['if_lines']} in-footprint line(s), "
        f"rep tier bonus ${s['tier_last']:,} last / ${s['tier_this']:,} this on "
        f"{s['tier_lines']} line(s), protect {s['protect_plans']} plan(s) "
        f"${s['protect_last']:,} last / ${s['protect_this']:,} this")
    return res


def build_counts(res: dict, out: Path, log=print) -> Path:
    """The same result's lines counted instead of priced: the Activation Report (log_revenue.count_tables)."""
    from automations.box_order_log import png as bpng
    from automations.nds_metrics import log_revenue
    tables = log_revenue.count_tables(res)
    saved = list(bpng.COLS)
    bpng.COLS[:] = [("Rep Name", "rep", "left"), ("Posted", "posted", "center"),
                    ("Cancelled", "canceled", "center"), ("Still Open", "pending", "center")]
    try:
        bpng.render(tables, out, full_size=True, subtitle=log_revenue.COUNT_SUBTITLE % (
            "Tableau's order log" if res.get("source") == "log" else "SaraPlus: the order log could not be read"))
    finally:
        bpng.COLS[:] = saved
    for w in ("last", "this"):
        t = tables[w]
        log("[nds] activation report %s: %d posted, %d cancelled, %d still open" % (
            t["label"], t["totals"]["posted"], t["totals"]["canceled"], t["totals"]["pending"]))
    return out


def build(soh, today: dt.date, out: Path, log=print, tableau=None,
          log_pulled: Optional[dt.datetime] = None, res: Optional[dict] = None) -> Path:
    """The picture. `log_pulled` = when the day's order log was downloaded, `res` = prepare()'s result when the
    caller already has it."""
    from automations.box_order_log import png as bpng
    res = res or prepare(soh, today, log=log, tableau=tableau)
    if res.get("source") == "log":
        from automations.nds_metrics import log_revenue
        sub = log_revenue.SUBTITLE % (log_pulled.strftime("%-m/%-d %-I:%M%p").lower() if log_pulled else "today")
    else:
        fd = res["feed_date"]
        feed_note = (f"wireless report {fd:%m/%d}" if fd
                     else "NO wireless report -- every order priced at order level")
        sub = ("NDS -- $ by activation week, Mon-Sun like the deposit. The order log "
               f"could not be read: each line on the day SaraPlus shows it Active ({feed_note}).\n"
               f"SaraPlus pulled {res['pulled_at']:%H:%M}.")
    saved = list(bpng.COLS)
    bpng.COLS[:] = [("Rep Name", "rep", "left"),
                    ("Posted $", "posted", "center"),
                    ("Cancelled $", "canceled", "center"),
                    ("Still Open $", "pending", "center")]
    try:
        bpng.render(res["tables"], out, money=True, subtitle=sub, full_size=True)
    finally:
        bpng.COLS[:] = saved
    log("[nds] activation revenue (%s per line + SOW base comp)"
        % ("ORDER LOG" if res.get("source") == "log" else "SARAPLUS"))
    return out
