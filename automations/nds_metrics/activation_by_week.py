"""NDS Activation Rate by Week Ending -- of every sale made in a Mon-Sun week,
how much has activated so far.

Carlos 2026-11-06: "activation rate by the week ending and i want look at the
last 5 weeks ... off all sales made on X WE date how many have activated /
whats the activation rate for that WE ... show each WE since ive been on NDS".

COUNTING (the rule the Activation Rate by Rep board already uses on Tableau,
here on SaraPlus so it is current):
  * a SALE = a wireless order on the Sales Order History, by ORDER date, in
    a Mon-Sun week (WE Sunday, the deposit's week); Air-only orders are not
    wireless sales and stay out.
  * its LINES come off the wireless report -- every line, cancelled ones
    included; an order the report does not carry counts its SOH line count
    and its order-level status (Active = all, Partial = one, dead = none).
  * a line is ACTIVATED when it is Active now, or was Active before it died
    (Disconnected, or the activation ledger saw it flip). Churned-after still
    counts as activated -- churn is a separate board.
  * Rate = activated lines / lines sold. "Sales w/ activation" = orders with
    at least one activated line.
  * a line still pending that Carlos marked NOT SAVEABLE on the NDS Order Log
    tab (Being worked on, col W: delivered or pending, never going to
    activate) leaves the pending count for its own "not saveable" row
    (Carlos 2026-11-15); the activation and cancel rates don't change. The
    marks come off the live tab (order_log_tab.not_saveable_marks) by
    (DSI #, Line) and by phone number; an order the feed has forgotten still
    gets its marked lines counted by DSI #. Only this SaraPlus board has the
    row, not the Tableau twin.
WHOSE SALES (Carlos 2026-12-17, over the by-team board: "Why is we 12/6
activation rate different on here than it is other reports", then "fix it
now"): every sale on his code, like the by-team board and the owners' table,
not only the logins on his rep list. The crew's two boards had 93 of 114 for
WE 12/6 where those had 93 of 119: Jacob's five lines sit under Esmeralda's
login, which is off the list. A sale under someone else's login counts for
its real seller (payroll's own moves: rep_order_log.sold_under_rules), and a
rep off the list counts in the total, with no row of their own.
The last WEEKS weeks since NDS_SINCE, NEWEST on the far left (Carlos
2026-12-06, like the owners' boards), a column per week, Crew
Total then a row per rep -- the same picture as "NDS Activation Rate by Rep"
(Carlos 2026-11-06: "looks like the other activation reports ... every morning
we get a screenshot"); cells colour on that board's bands.

    lucy rerun nds_metrics_probe --week-rates        # the numbers, no picture
    lucy rerun nds_metrics --only activation_by_week # build (+post, base_args)
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from automations.nds_metrics.run import NDS_SINCE, OUT_DIR, _parse_date, _soh_cell

# Carlos 2026-12-06 ("yes" to the crew's two boards matching the owners'
# table): the last 6 weeks, the newest on the far left (newest_first). Was 5,
# oldest first. aggregate()/aggregate_tableau() still return oldest first;
# only the pictures flip.
WEEKS = 6
DEAD_WORDS = ("disconnect", "cancel")
DNQ_RATE = 0.60


def newest_first(weeks) -> List[dt.date]:
    """Week endings newest first: the column order of the crew's boards and
    the owners' (owner_weeks.newest_first; Carlos 2026-12-01 / 12-06)."""
    return sorted(weeks, reverse=True)


def week_ending(d: dt.date) -> dt.date:
    """The Sunday closing d's Mon-Sun week."""
    return d + dt.timedelta(days=6 - d.weekday())


def _n(v) -> int:
    try:
        return max(0, int(float(v or 0)))
    except ValueError:
        return 0


TOTAL = "__TOTAL__"
# what the crew's boards say under the title about whose sales they count
EVERYONE = ("a sale under someone else's login counts for the real seller; reps not on the rep list count "
            "in the total only; ")


def is_marked(ln: dict, marks: dict) -> bool:
    """A feed line carries the tab's Not saveable mark: by (DSI #, Line) --
    the tab's own key, the feed's order id + line index -- or by the line's
    phone number."""
    from automations.nds_metrics.order_log_tab import LineIndex, _norm
    if (_norm(ln.get("order_id")), _norm(ln.get("line_idx"))) in marks.get("dsi_line", ()):
        return True
    ph = LineIndex.digits(ln.get("tn"))
    return bool(ph) and ph in marks.get("phone", ())


def marked_lines_of(oid: str, marks: dict) -> int:
    """How many of an order's lines the tab marks Not saveable, by DSI # --
    for an order the wireless feed no longer carries (past its window)."""
    from automations.nds_metrics.order_log_tab import _norm
    o = _norm(oid)
    return sum(1 for d, _l in marks.get("dsi_line", ()) if d == o) if o else 0


def seller_by(rules: Sequence[dict], names: Sequence[str]):
    """f(login, order date, customer) -> whose sale it is: the real seller when
    a sold-under rule moves it (spelled the way `names` spell them), else the
    login. None with no rules."""
    if not rules:
        return None
    from automations.nds_metrics import rep_order_log as ROL
    spelled = ROL.speller(names)

    def who(login: str, order_date, customer: str) -> str:
        to = ROL.real_seller(rules, login, order_date, customer)
        return spelled(to) if to else login
    return who


def aggregate(soh, lines: Sequence[dict], state: dict, today: dt.date,
              weeks: int = WEEKS, marks: Optional[dict] = None, seller=None):
    """-> (week endings oldest first, {rep | TOTAL: {we: Counter}}) with
    orders / orders_act / lines / activated / churned / pending / cancelled /
    not_saveable. `marks` = the NDS Order Log tab's Not saveable marks
    (order_log_tab.not_saveable_marks): a pending line that carries one counts
    as not_saveable instead of pending; None = nothing moves. `seller` =
    seller_by(): whose row an order goes on (the customer's name comes off the
    wireless report; SaraPlus's own export has none)."""
    from automations.sp_order_log import wireless_lines as WL
    ix, orders, _pulled = soh
    by_order: Dict[str, List[dict]] = collections.defaultdict(list)
    for ln in lines:
        if ln.get("order_id"):
            by_order[ln["order_id"]].append(ln)
    data: Dict[str, Dict[dt.date, collections.Counter]] = collections.defaultdict(dict)
    for r in orders:
        oid = _soh_cell(ix, r, "Order ID")
        od = _parse_date(_soh_cell(ix, r, "Order Date"))
        rep = _soh_cell(ix, r, "User Name") or "(no rep)"
        if not oid or od is None or od < NDS_SINCE:
            continue
        panel = by_order.get(oid) or []
        n_soh = _n(_soh_cell(ix, r, "Wireless Line Count"))
        if not panel and n_soh <= 0:
            continue                      # Air-only / nothing wireless
        if seller:
            rep = seller(rep, od, (panel[0].get("customer") or "") if panel else "")
        we = week_ending(od)
        a = collections.Counter()
        a["orders"] += 1
        order_act = False
        if panel:
            for ln in panel:
                st = (ln.get("line_status") or "").lower()
                rec = state.get(WL.line_key(ln)) or {}
                dead = any(w in st for w in DEAD_WORDS)
                activated = (st == "active"
                             or (dead and ("disconnect" in st or rec.get("first_active"))))
                a["lines"] += 1
                if activated:
                    a["activated"] += 1
                    order_act = True
                    if dead:
                        a["churned"] += 1
                elif dead:
                    a["cancelled"] += 1
                elif marks and is_marked(ln, marks):
                    a["not_saveable"] += 1      # Carlos 11/15: out of pending, its own row
                else:
                    a["pending"] += 1
        else:
            st = _soh_cell(ix, r, "Wireless Status").lower()
            a["lines"] += n_soh
            pend = 0
            if any(w in st for w in DEAD_WORDS) and "active" not in st:
                a["cancelled"] += n_soh
            elif st.startswith("active"):
                a["activated"] += n_soh
                order_act = True
                if "disconnect" in st:
                    a["churned"] += n_soh
            elif st.startswith("partial - active"):
                a["activated"] += 1
                pend = n_soh - 1
                order_act = True
            else:
                pend = n_soh
            if pend:
                # the feed has forgotten this order (past its 31-day window);
                # the tab still carries its lines and their marks, by DSI #
                ns = min(pend, marked_lines_of(oid, marks)) if marks else 0
                a["not_saveable"] += ns
                a["pending"] += pend - ns
        if order_act:
            a["orders_act"] += 1
        for key in (rep, TOTAL):
            c = data[key].setdefault(we, collections.Counter())
            c.update(a)
    all_weeks = sorted(data.get(TOTAL, {}))[-weeks:]
    return all_weeks, data


def rows_for(soh, lines: Sequence[dict], state: dict, today: dt.date,
             weeks: int = WEEKS, marks: Optional[dict] = None) -> List[dict]:
    """The crew totals: [{we, orders, orders_act, lines, activated, churned,
    pending, not_saveable, cancelled, rate, current}] oldest first, the last
    `weeks`."""
    all_weeks, data = aggregate(soh, lines, state, today, weeks, marks=marks)
    return rows_from(all_weeks, data, today)


def rows_from(all_weeks: Sequence[dt.date], data: dict, today: dt.date) -> List[dict]:
    """The crew-total rows off an aggregate (SaraPlus or Tableau alike)."""
    this_we = week_ending(today)
    out = []
    for we in all_weeks:
        a = data[TOTAL][we]
        out.append({"we": we, "orders": a["orders"], "orders_act": a["orders_act"],
                    "lines": a["lines"], "activated": a["activated"],
                    "churned": a["churned"], "pending": a["pending"],
                    "not_saveable": a["not_saveable"], "cancelled": a["cancelled"],
                    "rate": (a["activated"] / a["lines"]) if a["lines"] else 0.0,
                    "current": we >= this_we})
    return out


def log_rows(rows: Sequence[dict], log=print) -> None:
    for r in rows:
        log("[nds] act-week WE %s: %d sale(s) / %d line(s) -> %d activated (%.0f%%), "
            "%d pending, %d not saveable, %d cancelled, %d churned-after; %d/%d sales with an activation%s"
            % (r["we"].strftime("%m/%d"), r["orders"], r["lines"], r["activated"],
               r["rate"] * 100, r["pending"], r.get("not_saveable", 0), r["cancelled"], r["churned"],
               r["orders_act"], r["orders"], " (in progress)" if r["current"] else ""))


# --------------------------------------------------------------- render ----

def _color(we: dt.date, today: dt.date, rate: float) -> str:
    """The Activation Rate by Rep board's bands (vantura_churn.fill.BANDS):
    a week up to 30 days old is judged on the 0-30 scale, older on 31-60."""
    from automations.vantura_churn.fill import BANDS
    key = "0-30" if (today - we).days <= 30 else "31-60"
    for floor, name in BANDS[key]:
        if rate >= floor:
            return name.capitalize()
    return ""


def cells_for(per_week: dict, all_weeks: Sequence[dt.date], col_of: dict, today: dt.date) -> dict:
    """One row's cells: (activated/sold) + rate on the activation bands."""
    cells = {}
    for we in all_weeks:
        c = per_week.get(we)
        if not c or not c["lines"]:
            cells[col_of[we]] = {}
            continue
        rate = c["activated"] / c["lines"]
        cells[col_of[we]] = {"act": str(c["lines"]), "disc": str(c["activated"]),
                             "rate": "%s%%" % round(rate * 100, 1),
                             "color": _color(we, today, rate)}
    return cells


def crew_rows(all_weeks: Sequence[dt.date], data: dict, today: dt.date, col_of: dict, *,
              not_saveable_row: bool = False, marks_missing: bool = False,
              total_label: str = "Crew Total") -> list:
    """The Crew Total rows: activation rate, cancel rate, lines still pending
    and -- on the SaraPlus board only -- the Not saveable count (Carlos
    2026-11-15), as (label, "", bold, cells) for render_table_png.
    Carlos 2026-11-06: under the crew activation rate, the crew CANCEL rate
    (never-activated dead lines / sold; the Churn Rates board's colours) and
    how many lines are still PENDING; the rep rows stay activation only.
    `marks_missing` = the tab could not be read: the row stays blank."""
    def _crew_cancel() -> dict:
        cells = {}
        for we in all_weeks:
            c = data.get(TOTAL, {}).get(we)
            if not c or not c["lines"]:
                cells[col_of[we]] = {}
                continue
            rate = c["cancelled"] / c["lines"]
            cells[col_of[we]] = {"act": str(c["lines"]), "disc": str(c["cancelled"]),
                                 "rate": "%s%%" % round(rate * 100, 1),
                                 "color": ("Green" if rate < 0.04 else
                                           "Yellow" if rate < 0.06 else "Red")}
        return cells

    def _crew_pending() -> dict:
        cells = {}
        for we in all_weeks:
            c = data.get(TOTAL, {}).get(we)
            if not c or not c["lines"]:
                cells[col_of[we]] = {}
                continue
            cells[col_of[we]] = {"rate": "%d of %d" % (c["pending"], c["lines"]), "color": ""}
        return cells

    def _crew_not_saveable() -> dict:
        cells = {}
        for we in all_weeks:
            c = data.get(TOTAL, {}).get(we)
            if not c or not c["lines"] or marks_missing:
                cells[col_of[we]] = {}
                continue
            cells[col_of[we]] = {"rate": "%d" % c["not_saveable"], "color": ""}
        return cells

    rows = [("%s (all reps) \u2014 activation rate" % total_label, "", True,
             cells_for(data.get(TOTAL, {}), all_weeks, col_of, today)),
            ("%s \u2014 cancel rate" % total_label, "", True, _crew_cancel()),
            ("%s \u2014 lines still pending" % total_label, "", True, _crew_pending())]
    if not_saveable_row:
        # Carlos 2026-11-15: the lines he marked Not saveable on the NDS Order
        # Log tab (delivered or pending, never going to activate) leave the
        # pending line above and get their own count here
        rows.append(("%s \u2014 not saveable" % total_label, "", True, _crew_not_saveable()))
    return rows


def render(all_weeks: Sequence[dt.date], data: dict, out: Path, *,
           today: dt.date, pulled_at=None, feed_date: Optional[dt.date] = None,
           title: str = "NDS \u2014 ACTIVATION RATE BY WEEK ENDING",
           sub: Optional[str] = None, not_saveable_row: bool = False,
           marks_missing: bool = False, total_label: str = "Crew Total",
           active_reps_only: bool = False, on_list=None) -> Path:
    """Same picture as 'NDS Activation Rate by Rep' (b2b_metrics.rep_boards.
    render_table_png): Crew Total first, a row per rep, a column per week
    ending, each cell (activated/sold) + rate on the activation colour bands.
    `not_saveable_row` adds the Crew Total -- not saveable row (the SaraPlus
    board; the Tableau twin has none). `total_label` names the total rows
    ("Office Total" on another owner's board) and `active_reps_only` drops a
    rep with no line in the weeks shown (owner_weeks: a 60-day export carries
    reps who stopped selling before them). `on_list(rep)` False = no row of
    their own, the total has their lines (EVERYONE says so under the title)."""
    from automations.b2b_metrics.rep_boards import render_table_png
    this_we = week_ending(today)
    columns = []
    for we in all_weeks:
        t = data[TOTAL].get(we) or collections.Counter()
        columns.append("WE %s%s (%d sales)" % (we.strftime("%-m/%-d"),
                                              "*" if we >= this_we else "", t["orders"]))
    col_of = dict(zip(all_weeks, columns))

    rows = crew_rows(all_weeks, data, today, col_of, not_saveable_row=not_saveable_row,
                     marks_missing=marks_missing, total_label=total_label)
    for rep in sorted((k for k in data if k != TOTAL), key=str.lower):
        if on_list and not on_list(rep):
            continue
        if (active_reps_only or on_list) and not any((data[rep].get(we) or {}).get("lines")
                                                     for we in all_weeks):
            continue
        rows.append((rep, "", False, cells_for(data[rep], all_weeks, col_of, today)))
    if sub is None:
        sub = ("Carlos's crew on his own NDS code \u2014 %s (of the sales made each Mon\u2013Sun week: "
               "activated/sold lines + rate off SaraPlus per-line statuses; activated = went Active, "
               "churned-after included; cancel rate = cancelled-before-activating/sold; cancels count as sold; "
               "%s* = week in progress; last %d weeks, newest on the left; "
               "wireless report %s, SaraPlus %s)"
               % (today.strftime("%B %d, %Y"), EVERYONE if on_list else "", WEEKS,
                  (feed_date.strftime("%m/%d")
                   + ("" if feed_date >= today else
                      " -- YESTERDAY'S, today's pull was not in yet"))
                  if feed_date else "n/a",
                  pulled_at.strftime("%H:%M") if pulled_at else "n/a"))
    if not_saveable_row:
        sub += (" \u2014 not saveable = lines marked Not saveable on the NDS Order Log tab, "
                "taken out of pending")
    return render_table_png(title, sub, columns, rows, out)


def log_off_list(all_weeks: Sequence[dt.date], data: dict, on_list, log=print) -> None:
    """Who is in the total without a row, with their lines in the weeks shown."""
    off = {rep: sum((data[rep].get(we) or {}).get("lines", 0) for we in all_weeks)
           for rep in data if rep != TOTAL and on_list and not on_list(rep)}
    off = {rep: n for rep, n in off.items() if n}
    if off:
        log("[nds] act-week: off the rep list, in the total only: "
            + ", ".join("%s=%d" % kv for kv in sorted(off.items(), key=lambda kv: -kv[1])))


def build(soh, today: dt.date, out: Path, log=print, marks: Optional[dict] = None,
          rules: Optional[Sequence[dict]] = None, on_list=None) -> Path:
    """`marks` = order_log_tab.not_saveable_marks(): the tab's Not saveable
    lines leave the pending count for their own row; None = the tab could not
    be read (row blank, pending as the feed has it). `soh` = every rep's orders
    (run.load_soh_everyone), `rules` = the sold-under moves, `on_list` = who
    gets a row (run.load_crew's cols.on_list)."""
    from automations.nds_metrics import line_revenue as LR
    ix, orders, pulled_at = soh
    soh_active, _ = LR.soh_dates(ix, orders)
    state, feed_date, lines = LR.replay(LR.cached_feeds(), soh_active, log=log, save=False)
    seller = seller_by(rules or [], [_soh_cell(ix, r, "User Name") for r in orders])
    all_weeks, data = aggregate(soh, lines, state, today, marks=marks, seller=seller)
    if not all_weeks:
        raise RuntimeError("activation by week: no NDS-era wireless orders on the SOH")
    log_rows(rows_from(all_weeks, data, today), log=log)
    log_off_list(all_weeks, data, on_list, log=log)
    if marks is None:
        log("[nds] act-week: NOTE the NDS Order Log tab's Not saveable marks could not be read "
            "-- the not saveable row is blank, pending left as the feed has it")
    else:
        log("[nds] act-week: %d line(s) marked Not saveable on the tab -> %d counted off pending"
            % (marks.get("n", 0), sum(c["not_saveable"] for c in data.get(TOTAL, {}).values())))
    render(newest_first(all_weeks), data, out, today=today, pulled_at=pulled_at, feed_date=feed_date,
           not_saveable_row=True, marks_missing=marks is None, on_list=on_list)
    log("[nds] activation rate by week ending (SARAPLUS per line, %d rep row(s))"
        % (len(data) - 1))
    return out


# ---------------------------------------------------------------- Tableau twin ----
# Carlos 2026-11-13 ("are you sure this is updating properly? can you make a
# tableau version and post both always"): the same board off the Tableau
# NDS-SN order-log export, posted right after the SaraPlus one every morning.
# Same shape, same counting, different source: every WIRELESS line of the
# export by its sp.Order Date week (Air / Internet lines stay out, like the
# SaraPlus board's Air-only orders); activated = DTR Status Posted or
# Disconnected (was active before it fell -- the Activation Rate by Rep rule);
# cancelled = Canceled and never posted; the rest pending. Tablets, watches
# and upgrades count like on the SaraPlus board (every line), unlike the
# Activation Rate by Rep board. On 2026-11-13 the two sources agreed line for
# line on the live tab (58 / 61 / 50 / 8 activated per week).
POSTED_WORDS = ("posted",)


def aggregate_tableau(cols, crew: Sequence, today: dt.date, weeks: int = WEEKS,
                      since: Optional[dt.date] = None, wireless_only: bool = True):
    """-> (week endings oldest first, {rep | TOTAL: {we: Counter}}) in the
    SaraPlus aggregate's shape, off the crew's Tableau order-log lines (one
    row per line, as nds_metrics.run.load_crew returns them). `since` floors
    the order dates (default NDS_SINCE, the crew's NDS start; another
    owner's office passes its export window); `wireless_only=False` counts
    every product line (the D2D fiber log, owner_weeks)."""
    from automations.nds_metrics.run import _c
    i_od = cols.need("order date", "sp.order date (copy)", "sp.order date", "order date")
    i_st = cols.need("status", "dtr status", "spe.status")
    i_rep = cols.need("rep", "rep")
    i_prod = cols.find("product type (broken out)", "product type")
    i_spm = cols.find("sp.spm number", "spm number")
    i_spe = cols.find("spe.name")
    data: Dict[str, Dict[dt.date, collections.Counter]] = collections.defaultdict(dict)
    orders: Dict[tuple, set] = collections.defaultdict(set)      # (key, we) -> order ids
    orders_act: Dict[tuple, set] = collections.defaultdict(set)
    seen = set()
    floor = since or NDS_SINCE
    for r in crew:
        od = _parse_date(_c(cols, r, i_od))
        if od is None or od < floor:
            continue
        prod = _c(cols, r, i_prod).upper() if i_prod is not None else "WIRELESS"
        if wireless_only and prod and "WIRELESS" not in prod:
            continue                                   # Air / Internet lines are not wireless sales
        oid = _c(cols, r, i_spm) if i_spm is not None else ""
        line_id = (oid, _c(cols, r, i_spe) if i_spe is not None else "", _c(cols, r, i_rep), _c(cols, r, i_od))
        if i_spe is not None and _c(cols, r, i_spe):
            if line_id in seen:
                continue                               # a measure row that slipped the collapse
            seen.add(line_id)
        st = _c(cols, r, i_st).lower()
        activated = st in POSTED_WORDS or st == "disconnected"
        dead = ("cancel" in st) or st == "disconnected"
        we = week_ending(od)
        rep = _c(cols, r, i_rep) or "(no rep)"
        for key in (rep, TOTAL):
            c = data[key].setdefault(we, collections.Counter())
            c["lines"] += 1
            if activated:
                c["activated"] += 1
                if st == "disconnected":
                    c["churned"] += 1
            elif dead:
                c["cancelled"] += 1
            else:
                c["pending"] += 1
            if oid:
                orders[(key, we)].add(oid)
                if activated:
                    orders_act[(key, we)].add(oid)
    for (key, we), ids in orders.items():
        data[key][we]["orders"] = len(ids)
    for (key, we), ids in orders_act.items():
        data[key][we]["orders_act"] = len(ids)
    all_weeks = sorted(data.get(TOTAL, {}))[-weeks:]
    return all_weeks, data


def build_tableau(cols, lines: Sequence, today: dt.date, out: Path, *,
                  pulled_at=None, log=print, on_list=None) -> Path:
    """`lines` = every line on his code under its real seller, as the by-team
    board counts them (run.everyones_lines + owner_weeks.live_lines)."""
    all_weeks, data = aggregate_tableau(cols, lines, today)
    if not all_weeks:
        raise RuntimeError("activation by week (Tableau): no NDS-era wireless lines on the export")
    log_rows(rows_from(all_weeks, data, today), log=log)
    log_off_list(all_weeks, data, on_list, log=log)
    sub = ("Carlos's crew on his own NDS code \u2014 %s (of the sales made each Mon\u2013Sun week: "
           "activated/sold wireless lines + rate off the Tableau NDS-SN order log; activated = posted by AT&T, "
           "or Active in SaraPlus when AT&T has not posted it yet (churned-after included); cancel rate = "
           "Canceled-before-posting/sold; cancels count as sold; %s* = week in progress; last %d weeks, "
           "newest on the left; "
           "export pulled %s)"
           % (today.strftime("%B %d, %Y"), EVERYONE if on_list else "", WEEKS,
              pulled_at.strftime("%m/%d %H:%M") if pulled_at else "n/a"))
    render(newest_first(all_weeks), data, out, today=today, pulled_at=pulled_at,
           title="NDS \u2014 ACTIVATION RATE BY WEEK ENDING (TABLEAU)", sub=sub, on_list=on_list)
    log("[nds] activation rate by week ending (TABLEAU per line, %d rep row(s))" % (len(data) - 1))
    return out

