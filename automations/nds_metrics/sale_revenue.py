"""NDS sale revenue: every rep's $ for the day, for the live sales TEXT.

Carlos 2026-11-28: "Lucy post on slack when someone makes a sale. Are you able
to make her post the revenue generated?" ... "Yes build it with a sample
before going live". Then, after the sample: "instead of the revenue being
posted on slack. i would want it in the text chain in the a players and
leaders text chain. i could be in the () like this - (2NL, $800)" and "go
based off of where they're working / where there knocks are coming from for
the day" (footprint.py).

So nothing here posts any more. Every 2 minutes on LUCY 2 this reads the
day's orders off NDS SaraPlus's wireless order report (one row per line:
"Smartphone" = a new phone that ships, or BYOD; the plan; port / new number /
upgrade), prices every line the way the revenue board does, and writes one
row per SaraPlus login to the hidden 'NDS Revenue Today' tab on the Vantura
Master. Lucy 1's standings text (icd_alerts.vantura_revenue) reads that tab
and prints the rep's $ inside the parentheses:  "Anairt T. 6 (6 NL, $1,248)".

THE PRICE (sow_rates.json, the deposit's rates):
  * port with a new phone $213 out of footprint / $193 in; BYOD port $188 /
    $168; new number $25; upgrade $30; tablet / watch $25; + Premium $15 /
    Extra $10 on a PORT line only (rep_order_log.line_value);
  * in / out of footprint = where the rep's KNOCKS are today (footprint.py):
    more on Raf's Ownerville -> in footprint, else out;
  * cancelled lines $0; Internet Air is not on this report (the text adds
    the Air rate itself off its own Air count); the weekly tier bonus is not
    in the number.

THE TAB (A1:I<n>, rewritten whole each check): Day | SaraPlus Name |
Footprint | Phone Lines | Revenue | Orders | Port Rate | Air Rate | Updated.
'Phone Lines' = the port / BYOD / new-number lines priced, so the text can
add Port Rate for each NL the report does not show yet (a sale texts within
~2 minutes, this checks every 2). One row per login with an order today AND
per login on today's relay without one (its footprint, $0), plus a '*' row
with the out-of-footprint rates for anyone else.

Runs every 2 minutes on LUCY 2 (com.alphalete.nds-sale-revenue, StartInterval 120 --
Carlos 11/28 "every 2 minutes instead of 5"; a check takes ~1 minute and launchd
never starts one while another runs;
deploy/nds_sale_revenue.sh --publish); a check does nothing outside 10am-
12:20am. It keeps its own copy of the report (sale_revenue_feed.html), never
nds_wireless_<date>.html, which the revenue board replays as the morning feed.

    python -m automations.nds_metrics.sale_revenue --sample 2026-11-27  # that day off the cached morning feed; nothing pulled or written
    python -m automations.nds_metrics.sale_revenue                      # pull today's orders, print the totals (DRY)
    python -m automations.nds_metrics.sale_revenue --date 2026-11-27    # the same for another day (DRY)
    python -m automations.nds_metrics.sale_revenue --publish            # pull + write the tab
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

from automations.nds_metrics.run import NDS_SARA_PROFILE, OUT_DIR

OFFICE_KEY = "carlos-b2batt"        # the shout-outs' office: its sold-under swaps apply
SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master
TAB = "NDS Revenue Today"
HEADER = ["Day", "SaraPlus Name", "Footprint", "Phone Lines", "Revenue", "Orders",
          "Port Rate", "Air Rate", "Updated"]
TAB_ROWS = 80                       # the block written each check (blank-padded)
FEED = OUT_DIR / "sale_revenue_feed.html"
START = dt.time(10, 0)              # first check of the day
LATE = dt.time(0, 20)               # checks just after midnight close out the day before

# price_line's kinds -> the words in the sample, in this order
KINDS = (("port", "new phone", "new phones"),
         ("byod port", "BYOD", "BYOD"),
         ("new", "new number", "new numbers"),
         ("upgrade", "upgrade", "upgrades"),
         ("tablet", "tablet/watch", "tablets/watches"))
PHONE_KINDS = ("port", "byod port", "new")


def sale_day(now: dt.datetime) -> Optional[dt.date]:
    """The day this check is for: 10:00-23:59 -> today; 00:00-00:20 ->
    yesterday (a sale rung at 11:58pm still counts); else None."""
    t = now.time()
    if t >= START:
        return now.date()
    if t <= LATE:
        return now.date() - dt.timedelta(days=1)
    return None


def _date(text) -> Optional[dt.date]:
    try:
        return dt.datetime.strptime(str(text or "").strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def order_groups(lines: List[dict], day: dt.date) -> Dict[str, List[dict]]:
    """line_revenue.parse_feed lines -> {order number: its lines} for the
    orders dated `day`."""
    out: Dict[str, List[dict]] = {}
    for ln in lines:
        if _date(ln.get("order_date")) != day:
            continue
        oid = str(ln.get("order_id") or "").strip()
        if oid:
            out.setdefault(oid, []).append(ln)
    return out


def price(order_lines: List[dict], rates: Optional[dict] = None, infp: bool = False) -> dict:
    """One order -> {"total", "lines", "kinds": {kind: n}, "plans": {"Premium"/"Extra": n},
    "cancelled": n}. Every line the way the deposit pays it once active:
    base (price_line; `infp` = in footprint) + the plan add-on on a port line."""
    from automations.nds_metrics import line_revenue as LR
    rates = rates or LR.sow_rates()
    out = {"total": 0.0, "lines": 0, "kinds": {}, "plans": {}, "cancelled": 0}
    for ln in order_lines:
        if "cancel" in str(ln.get("line_status") or "").lower():
            out["cancelled"] += 1
            continue
        base, kind = LR.price_line(ln, rates, infp=infp)
        if kind.endswith(" IF"):
            kind = kind[:-3]            # price_line tags in-footprint ports "port IF"
        if kind == "air" or kind.startswith("unpriced"):
            continue                    # Air is priced off the SOH, never this report
        plan = str(ln.get("plan") or "").lower()
        port = kind in ("port", "byod port")
        out["total"] += base + (LR.addon_of(plan, rates) if port else 0.0)
        out["lines"] += 1
        out["kinds"][kind] = out["kinds"].get(kind, 0) + 1
        for word in ("Premium", "Extra"):
            if port and word.lower() in plan:
                out["plans"][word] = out["plans"].get(word, 0) + 1
                break
    return out


def describe(p: dict) -> str:
    """'6 new phones · Premium' / '3 new phones · 1 BYOD · 2 Premium · 2 Extra'."""
    parts = []
    for kind, one, many in KINDS:
        n = p["kinds"].get(kind, 0)
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    plans = p["plans"]
    ports = p["kinds"].get("port", 0) + p["kinds"].get("byod port", 0)
    if len(plans) == 1 and sum(plans.values()) == ports:
        parts.append(next(iter(plans)))         # every port line on it: just the name
    else:
        parts += [f"{n} {name}" for name, n in plans.items()]
    return " · ".join(parts)


def seller(sara_name: str, day: dt.date) -> str:
    """Who really sold: a sold-under swap (Esmeralda's login = Jacob, the
    shout-outs' rule) or the SaraPlus name itself."""
    try:
        from automations.icd_alerts import rep_names
        real = rep_names.sold_under_for(OFFICE_KEY, day, sara_name)
    except Exception:  # noqa: BLE001 -- the swap list is display sugar
        real = ""
    return real or sara_name


# ----------------------------------------------------------------- totals --
def login_totals(groups: Dict[str, List[dict]], fp_of: Callable[[str], str],
                 rates: Optional[dict] = None) -> Dict[str, dict]:
    """{SaraPlus login: {"fp", "phones", "total", "orders", "lines"}} for the
    day's orders, each order priced at its login's footprint."""
    from automations.nds_metrics import footprint as F
    out: Dict[str, dict] = {}
    for oid, ls in groups.items():
        login = str(ls[0].get("salesperson") or "").strip() or "?"
        fp = fp_of(login)
        p = price(ls, rates, infp=(fp == F.IF))
        if p["lines"] <= 0:
            continue
        t = out.setdefault(login, {"fp": fp, "phones": 0, "total": 0.0, "orders": 0, "lines": 0})
        t["phones"] += sum(p["kinds"].get(k, 0) for k in PHONE_KINDS)
        t["total"] += p["total"]
        t["orders"] += 1
        t["lines"] += p["lines"]
    return out


def tab_values(day: dt.date, totals: Dict[str, dict], others: Dict[str, str],
               rates: dict, now: dt.datetime) -> List[List]:
    """The block written to the tab: header, one row per login (priced logins
    first, then relay logins with no order yet), the '*' default row, blank
    padding to TAB_ROWS so an earlier, longer block is overwritten."""
    from automations.nds_metrics import footprint as F
    port = rates["wireless"]["port_nonbyod"]
    air = rates["internet_air"]["activation"]
    stamp = now.isoformat(timespec="seconds")
    vals: List[List] = [list(HEADER)]
    for login, t in sorted(totals.items(), key=lambda kv: (-kv[1]["total"], kv[0])):
        vals.append([day.isoformat(), login, t["fp"], t["phones"], int(round(t["total"])), t["orders"],
                     port["INFP" if t["fp"] == F.IF else "OOF"], air, stamp])
    have = {" ".join(F._words(k)) for k in totals}
    for login, fp in sorted(others.items()):
        if " ".join(F._words(login)) in have:
            continue
        vals.append([day.isoformat(), login, fp, 0, 0, 0, port["INFP" if fp == F.IF else "OOF"], air, stamp])
    vals.append([day.isoformat(), "*", F.OOF, 0, 0, 0, port["OOF"], air, stamp])
    while len(vals) < TAB_ROWS:
        vals.append([""] * len(HEADER))
    return vals[:max(TAB_ROWS, len(vals))]


def write_tab(vals: List[List], log=print) -> None:
    """Write the block to the hidden tab (made on first use)."""
    from automations.recruiting_report.fill import open_by_key, _retry
    import gspread
    sh = open_by_key(SHEET_ID)
    try:
        ws = sh.worksheet(TAB)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=TAB, rows=max(TAB_ROWS + 20, len(vals) + 20), cols=len(HEADER) + 1)
        sh.batch_update({"requests": [{"updateSheetProperties": {
            "properties": {"sheetId": ws.id, "hidden": True}, "fields": "hidden"}}]})
        log(f"[salerev] made the hidden '{TAB}' tab")
    last = chr(ord("A") + len(HEADER) - 1)
    _retry(ws.batch_update, [{"range": "A1:%s%d" % (last, len(vals)), "values": vals}])


def relay_logins(day: dt.date) -> List[str]:
    """Every SaraPlus login on today's relay for the office (credit checks
    count), so a rep's footprint is on the tab before their first order is."""
    from automations.vantura_nds_sara import run as VN
    snap = VN.latest_snapshot(VN.relay_rows(day), OFFICE_KEY)
    return sorted(str(k).strip() for k in ((snap or {}).get("sales") or {}) if str(k).strip())


def profile_busy(profile: Path = NDS_SARA_PROFILE) -> bool:
    """Chromium keeps a 'SingletonLock' link (-> 'host-PID') in a profile it
    has open and will not open it twice: True while that PID is alive (the
    morning pull or a hand rerun has it), so this check waits for the next."""
    try:
        target = os.readlink(str(Path(profile) / "SingletonLock"))
        pid = int(target.rsplit("-", 1)[-1])
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# -------------------------------------------------------------------- run --
def _board_rows():
    try:
        from automations.vantura_slack_sales import run as R
        _ws, g = R.board_grid("B2B")
        return R.campaign_rows(g, "B2B")
    except Exception:  # noqa: BLE001 -- names fall back to first + last
        return None


def summarize(day: dt.date, groups: Dict[str, List[dict]], log=print,
              rates: Optional[dict] = None, fps: Optional[Dict[str, str]] = None,
              rows=None, logins: Optional[List[str]] = None):
    """-> (totals, others) for the day, logged: one line per order, one per
    login. `fps` / `rows` / `logins` are read when not given."""
    from automations.nds_metrics import footprint as F
    from automations.nds_metrics import line_revenue as LR
    rates = rates or LR.sow_rates()
    rows = _board_rows() if rows is None else rows
    fps = F.today_footprints(day, rows, log=log) if fps is None else fps

    def fp_of(login):
        return F.of(login, fps, rows, day)
    totals = login_totals(groups, fp_of, rates)
    for oid in sorted(groups, key=lambda o: (str(groups[o][0].get("salesperson") or ""), o)):
        ls = groups[oid]
        login = str(ls[0].get("salesperson") or "?")
        fp = fp_of(login)
        p = price(ls, rates, infp=(fp == F.IF))
        if p["lines"]:
            log(f"    {seller(login, day)} ({fp}): ${p['total']:,.0f} · {describe(p)}")
    for login, t in sorted(totals.items()):
        log(f"[salerev] {login} -> {seller(login, day)}: {t['phones']} phone line(s), "
            f"${t['total']:,.0f}, {t['orders']} order(s), {t['fp']}")
    others = {}
    try:
        for login in (relay_logins(day) if logins is None else logins):
            others[login] = fp_of(login)
    except Exception as e:  # noqa: BLE001 -- priced logins still go out
        log(f"[salerev] relay logins not read ({type(e).__name__}) -- priced logins only")
    return totals, others


def check(now: dt.datetime, publish: bool = False, day: Optional[dt.date] = None,
          pull: Optional[Callable] = None, log=print, write: Optional[Callable] = None) -> int:
    from automations.nds_metrics import line_revenue as LR
    day = day or sale_day(now)
    if day is None:
        log("[salerev] outside 10am-12:20am -- nothing to do")
        return 0
    if pull is None:
        if profile_busy():
            log("[salerev] the SaraPlus profile is open in another job -- next check")
            return 0
        from automations.nds_metrics import wireless_pull as NW
        data = NW.pull(day, day, log=log)
        FEED.parent.mkdir(parents=True, exist_ok=True)
        FEED.write_bytes(data)
    else:
        data = pull(day)
    rates = LR.sow_rates()
    groups = order_groups(LR.parse_feed(data), day)
    log(f"[salerev] {day}: {len(groups)} order(s) on the report")
    totals, others = summarize(day, groups, log=log, rates=rates)
    vals = tab_values(day, totals, others, rates, now)
    if not publish:
        log(f"[salerev] DRY RUN -- '{TAB}' not written ({len(totals)} login(s) priced, "
            f"{len(others)} on the relay); --publish writes it")
        return 0
    (write or write_tab)(vals, log=log)
    log(f"[salerev] wrote '{TAB}': {len(totals)} priced login(s), "
        f"${sum(t['total'] for t in totals.values()):,.0f} for {day}")
    return 0


def sample(day: dt.date, log=print) -> int:
    """That day's prices off the newest cached morning feed (it holds the
    whole day), at the footprint that day's knocks give: nothing pulled or
    written."""
    from automations.nds_metrics import line_revenue as LR
    feeds = [p for d, p in LR.cached_feeds() if d >= day]
    if not feeds:
        log(f"[salerev] no cached feed on or after {day}")
        return 1
    groups = order_groups(LR.parse_feed(feeds[-1].read_bytes()), day)
    log(f"[salerev] SAMPLE {day} off {feeds[-1].name}: {len(groups)} order(s)")
    totals, _others = summarize(day, groups, log=log, logins=[])
    log(f"[salerev] SAMPLE total ${sum(t['total'] for t in totals.values()):,.0f}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nds_sale_revenue")
    ap.add_argument("--sample", metavar="YYYY-MM-DD")
    ap.add_argument("--date", metavar="YYYY-MM-DD")
    ap.add_argument("--publish", action="store_true", help="write the 'NDS Revenue Today' tab")
    ap.add_argument("--post", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.post:
        print("[salerev] --post is gone: the $ now rides the sales text (Carlos 11/28), "
              "not Slack -- use --publish")
        return 2
    if a.sample:
        return sample(dt.date.fromisoformat(a.sample))
    day = dt.date.fromisoformat(a.date) if a.date else None
    if day is not None and a.publish:
        print("[salerev] --date is for dry runs; --publish works on the clock's day")
        return 2
    return check(dt.datetime.now(), publish=a.publish, day=day)


if __name__ == "__main__":
    sys.exit(main())
