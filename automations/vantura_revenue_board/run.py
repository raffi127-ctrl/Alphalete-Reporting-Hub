"""Vantura B2B Revenue Board — daily image into the Vantura Production thread.

Carlos 2026-08-30: "Since you know how many sales they did for that week, you
should know what tier they're at and throw that into the total revenue ...
almost like a sales board — Monday, Tuesday, Wednesday, you update how much
revenue they did for that day, and on the far right the total they've
generated for the week. Monday through Sunday, sent in the Alphalete B2B
Slack, in the Vantura production thread that you send out at 5-ish."

What it does, every morning after the order-log data is fresh:
  1. Pulls the FULL 47-column ORDERLOG export for Monday-of-yesterday ->
     yesterday (captainship_boards.pull_orderlog — Carlos's Tableau session
     over the shared CDP Chrome; MUST RUN ON LUCY 2). On a Monday that is the
     whole completed Mon-Sun week.
  2. Prices every line on the office comp sheet eff 2026-08-24 with the
     add-ons (Auto Bill Pay, Next Up, Premium/Extra, internet/AIR ABP,
     baseline churn) — vantura_payout_estimate.price is the one pricer.
  3. Computes each rep's weekly Tiered Volume tier from their eligible count
     (ports/BYOD/new/AIR/internet; VoIP counts revenue but not tier) and adds
     the bonus (tier rate x payable units, IRU Air excluded) to the WEEK
     TOTAL column.
  4. Renders one board image — Rep | Mon..Sun | Tier | Week Total — and
     replies with it in the day's 'Vantura Production M/D/YYYY' thread in
     #a-players-b2b (A-Players ONLY to start — Carlos 2026-08-30).

TWO BOARDS, TWO CLOCKS. The agent runs 05:20 / 05:50 / 06:30 for the AT&T
board (it pulls its own export, so it only waits on the 05:10 thread) and
07:25 / 08:50 / 09:40 for the BOX board, which reads whatever csv
box_order_log left on disk at 7:00 / 8:30. Before 7:00 the BOX half is
SKIPPED, not held: the newest csv is yesterday's pull and can never carry the
target day, so holding there just published a `partial` run every morning.

LIVE passes skip the AT&T half entirely (2026-10-01): the B2B Metrics runner
posts that board from its own pull, so the early passes are no-ops that exit 0.
The AT&T half only renders for dry runs / --no-post / --dm.

HOLDS (exit 75, the LaunchAgent ladder retries): (preview only) export has no
rows for the target day yet, the BOX csv has not reached the day yet (until 9:35, after
which an empty day is a real zero — and on a MONDAY the day it must reach is
SATURDAY, because BOX sells to businesses and they are shut on Sunday), or
the Vantura Production thread hasn't been posted yet. Not included anywhere:
MCOE, road trip (not in the log).

  python -m automations.vantura_revenue_board.run                # dry: render only
  python -m automations.vantura_revenue_board.run --post         # post to thread
  python -m automations.vantura_revenue_board.run --date 2026-08-29 \
      --csv output/captainship_boards/orderlog_2026-08-24_2026-08-30.csv
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import sys
import time
from pathlib import Path

from automations.vantura_payout_estimate.run import (
    _n, board_b2b_reps, norm_name, price,
)

REPORT_ID = "vantura_revenue_board"             # schedule_config id
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "vantura_revenue_board"
# A-PLAYERS ONLY to start (Carlos 2026-08-30: "It shouldn't go on the GP
# sales. I want it on the A players' Slack to start.") — the thread exists
# in both channels; we reply to the one in #a-players-b2b.
CHANNEL = ("#a-players-b2b", "C0AJQA8P716")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

TIERS = ((12, "T5", 85), (9, "T4", 65), (7, "T3", 45), (5, "T2", 30),
         (4, "T1", 20), (0, "—", 0))

# BOX — New Compensation (B2B Vantura doc, 'Box Pay' tab, 2026-08-30).
# Payout per Electric sale = Base + Term + kWh + Volume bonus; Ancillary =
# Base + Term only. NO churn impact for now (Carlos 2026-08-30: "there is no
# churn tier impact at the moment").
BOX_BASE_ELECTRIC = {1: 300, 2: 275, 3: 210, 4: 190}
BOX_BASE_ANCILLARY = {1: 150, 2: 100, 3: 75, 4: 50}
BOX_KWH_BONUS = ((100_000, 450), (75_000, 400), (50_000, 350), (45_000, 300),
                 (40_000, 250), (35_000, 200), (30_000, 150), (25_000, 125),
                 (20_000, 100))
BOX_TIERS = ((13, "T4", 200), (10, "T3", 150), (7, "T2", 100), (4, "T1", 75),
             (0, "—", 0))


def box_tier_for(count: int):
    for floor, name, rate in BOX_TIERS:
        if count >= floor:
            return name, rate
    return "—", 0


def newest_box_csv(d: Path = None):
    """Carlos's newest BOX pull, by the DATE in the name.

    A plain name sort put 'box_order_log_all_2026-09-14.csv' (the org-wide
    pull other reports leave behind) after 'box_order_log_2026-09-16.csv' —
    '_a' sorts after '_2' — so the board priced a stale file on 2026-09-16
    and held for a day it already had. Newest date wins; on a tie, Carlos's
    own file beats the org-wide one."""
    import re
    d = d or Path(__file__).resolve().parents[2] / "output"
    best = None
    for p in d.glob("box_order_log_*.csv"):
        m = re.fullmatch(r"box_order_log_(all_)?(\d{4}-\d{2}-\d{2})\.csv",
                         p.name)
        if not m:
            continue
        key = (m.group(2), m.group(1) is None)
        if best is None or key > best[0]:
            best = (key, p)
    return best[1] if best else None


def board_box_reps():
    """The BOX roster — off its own "BOX Sales Board" tab since 2026-10-02
    (vantura_boards.read_board stops at the tab's totals label)."""
    from automations.recruiting_report.fill import open_by_key
    from automations.vantura_boards import board_ws, read_board
    from automations.vantura_payout_estimate.run import BOARD_ID
    sh = open_by_key(BOARD_ID)
    return {norm_name(r["name"])
            for r in read_board(board_ws(sh, "BOX"))
            if r["campaign"] == "BOX"}


def box_is_core(fields) -> bool:
    """Core vs Ancillary schedule. SCI pays every electric deal on one of
    two schedules; the export carries no flag and (per the 10/8 reconciles
    of Esmeralda AND Tara) no export field fully decides it — Tara has BF 1
    deals paid Ancillary at 6.8k, 1.8k and even 316k usage, a BF 4 paid
    Core, and SCI re-tiers deals vs the export. What held for BOTH reps:
    every under-10k-usage deal paid Ancillary, and the volume bonus went
    only to Core deals. So the gate is usage; the durable fix is pricing
    funded deals from the DD itself."""
    try:
        vol = float((fields.get("Sales (All) kWH+Therms") or "0")
                    .replace(",", ""))
    except ValueError:
        vol = 0.0
    return vol >= 10_000


def price_box(sale):
    """(amount, notes) per the BOX — New Compensation grid. The full (Core)
    schedule applies per box_is_core; Ancillary-schedule deals pay base +
    term only (SCI sometimes adds kWh money on them too, but its own usage
    figures differ from the export's, so that piece stays unmodeled)."""
    f = sale.fields
    try:
        vol = float((f.get("Sales (All) kWH+Therms") or "0").replace(",", ""))
    except ValueError:
        vol = 0.0
    import re as _re
    m = _re.search(r"(\d)", f.get("BF Tier") or "")
    bf = int(m.group(1)) if m else 4
    bf = bf if bf in (1, 2, 3, 4) else 4
    electric = box_is_core(f)
    amt = (BOX_BASE_ELECTRIC if electric else BOX_BASE_ANCILLARY)[bf]
    notes = [f"BF{bf}", "core" if electric else "anc"]
    m = _re.search(r"(\d+)", f.get("Term") or "")
    months = int(m.group(1)) if m else 0
    if months >= 36:
        amt += 200 if electric else 100
        notes.append("term36")
    elif months >= 24:
        amt += 50 if electric else 25
        notes.append("term24")
    if electric:
        for floor, b in BOX_KWH_BONUS:
            if vol >= floor:
                amt += b
                notes.append(f"kwh+{b}")
                break
    return amt, ",".join(notes)


# The OLD scale, for comparison only (Carlos 2026-08-30: "what would the
# payout have been for Box this week if they had used this payout scale?" —
# the TX Grid on the same Box Pay tab). 40k+ kWh: base 375/310/275/240,
# term 24mo +100 / 36+ +150; below 40k: base 325/275/210/190, term +50/+100;
# kWh bonus 40-45k 25 / 45-50k 50 / 50-55k 80 / 55-60k 120 / 60-80k 180 /
# 80-100k 250 / 100k+ 350; volume bonus 4-6 $100 / 7-9 $130 / 10-12 $165 /
# 13+ $210 per activation.
TX_BASE_40K = {1: 375, 2: 310, 3: 275, 4: 240}
TX_BASE_LOW = {1: 325, 2: 275, 3: 210, 4: 190}
TX_KWH = ((100_000, 350), (80_000, 250), (60_000, 180), (55_000, 120),
          (50_000, 80), (45_000, 50), (40_000, 25))
TX_TIERS = ((13, 210), (10, 165), (7, 130), (4, 100), (0, 0))


def price_box_tx(sale):
    import re as _re
    f = sale.fields
    try:
        vol = float((f.get("Sales (All) kWH+Therms") or "0").replace(",", ""))
    except ValueError:
        vol = 0.0
    m = _re.search(r"(\d)", f.get("BF Tier") or "")
    bf = int(m.group(1)) if m else 4
    bf = bf if bf in (1, 2, 3, 4) else 4
    big = vol >= 40_000
    amt = (TX_BASE_40K if big else TX_BASE_LOW)[bf]
    m = _re.search(r"(\d+)", f.get("Term") or "")
    months = int(m.group(1)) if m else 0
    if months >= 36:
        amt += 150 if big else 100
    elif months >= 24:
        amt += 100 if big else 50
    for floor, b in TX_KWH:
        if vol >= floor:
            amt += b
            break
    return amt


def box_scale_compare(csv_path: Path, monday: dt.date, upto: dt.date):
    """Both scales side by side, per rep — written to the Mini Control
    workbook tab 'Box Scale Compare'."""
    from automations.box_order_log import clean as bclean
    reps_ok = board_box_reps()
    agg = collections.defaultdict(lambda: {"n": 0, "tx": 0.0, "new": 0.0})
    sales, _ = bclean.load(csv_path)
    for s in sales:
        rep = _n(s.fields.get("Rep Name"))
        if not rep or norm_name(rep) not in reps_ok:
            continue
        if not s.sale_date or not (monday <= s.sale_date <= upto):
            continue
        if s.level in bclean.DEAD_LEVELS or not bclean._reached_tpv(s):
            continue
        a = agg[rep.title()]
        a["n"] += 1
        a["tx"] += price_box_tx(s)
        new_amt, _notes = price_box(s)
        a["new"] += new_amt
    lines = [["BOX — TX Grid vs New Compensation",
              f"week {monday} .. {upto}", str(csv_path.name)],
             ["REP", "SALES", "TX GRID (incl vol bonus)",
              "NEW COMP (incl vol bonus)", "DIFF new-tx"]]
    t_tx = t_new = 0.0
    for rep, a in sorted(agg.items(), key=lambda kv: -kv[1]["new"]):
        _tn, tx_rate = next(((n, r) for f, r in TX_TIERS
                             for n in [""] if a["n"] >= f), ("", 0))
        tx_rate = next(r for f, r in TX_TIERS if a["n"] >= f)
        _nm, new_rate = box_tier_for(a["n"])
        tx = a["tx"] + tx_rate * a["n"]
        new = a["new"] + new_rate * a["n"]
        t_tx += tx
        t_new += new
        lines.append([rep, a["n"], round(tx, 2), round(new, 2),
                      round(new - tx, 2)])
    lines.append(["OFFICE TOTAL", sum(a["n"] for a in agg.values()),
                  round(t_tx, 2), round(t_new, 2), round(t_new - t_tx, 2)])
    for row in lines:
        print("  " + "  |  ".join(str(c) for c in row))
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.vantura_payout_estimate.run import CONTROL_ID
    sh = open_by_key(CONTROL_ID)
    try:
        ws = sh.worksheet("Box Scale Compare")
        ws.clear()
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(title="Box Scale Compare", rows=40, cols=6)
    _retry(ws.update, values=lines, range_name="A1")
    print("written to 'Box Scale Compare' on the Mini Control workbook")


def load_box_priced(csv_path: Path, monday: dt.date, upto: dt.date):
    """-> per-rep {'days': {date: $}, 'elig': n, 'payable': n} for BOX. The
    count gate is the order-log one: reached TPV (or exempt) and not dead."""
    from automations.box_order_log import clean as bclean
    reps_ok = board_box_reps()
    out = collections.defaultdict(lambda: {"days": collections.defaultdict(float),
                                           "elig": 0.0, "payable": 0.0})
    sales, _stats = bclean.load(csv_path)
    for s in sales:
        rep = _n(s.fields.get("Rep Name"))
        if not rep or norm_name(rep) not in reps_ok:
            continue
        if not s.sale_date or not (monday <= s.sale_date <= upto):
            continue
        if s.level in bclean.DEAD_LEVELS or not bclean._reached_tpv(s):
            continue
        amt, _notes = price_box(s)
        rec = out[rep.title()]
        rec["days"][s.sale_date] += amt
        rec["elig"] += 1
        rec["payable"] += 1
    return out


def tier_for(count: int):
    for floor, name, rate in TIERS:
        if count >= floor:
            return name, rate
    return "—", 0


def week_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


# Before this, an empty target day means "the export hasn't loaded it yet";
# from it on, it means nobody sold. B2B AT&T sells to businesses, so a Sunday
# with no rows is ordinary (order log: 9/6 0 lines, 9/13 4, 9/20 0). The
# B2B Metrics runner's copy of this check had no cutoff at all, so on
# 2026-09-21 it held the Revenue Board at 7:45 AND 8:30 waiting for Sunday
# sales that never existed, and the section never posted. One rule, both paths.
ATT_EMPTY_DAY_IS_REAL_AFTER = dt.time(6, 25)


def att_day_ready(per_rep: dict, upto: dt.date,
                  now: dt.datetime | None = None) -> bool:
    """Can the AT&T board render for `upto`? Yes once any rep has a priced
    sale that day, or once it is late enough that an empty day is a real 0."""
    if any(rec["days"].get(upto) for rec in per_rep.values()):
        return True
    now = now or dt.datetime.now()
    return now.time() >= ATT_EMPTY_DAY_IS_REAL_AFTER


def load_priced(csv_path: Path, monday: dt.date, upto: dt.date,
                owner_prefix: str | None = None):
    """-> per-rep {'days': {date: $}, 'elig': n, 'payable': n}, unpriced.

    No owner_prefix = Vantura's board (reps on its Sales Board). With one
    (e.g. 'JAMIS GARAY', 2026-10-06) = that ICD's own office, every rep the
    export puts under it — his reps aren't on Vantura's Sales Board."""
    from automations.att_order_log import clean
    reps_ok = None if owner_prefix else board_b2b_reps()
    out = collections.defaultdict(lambda: {"days": collections.defaultdict(float),
                                           "elig": 0.0, "payable": 0.0})
    unpriced = collections.Counter()
    for r in clean.load_rows(str(csv_path), owner_prefix=owner_prefix):
        rep = _n(r.get("Rep"))
        if not rep or (reps_ok is not None and norm_name(rep) not in reps_ok):
            continue
        try:
            u = float(r.get("Unit Count") or 0)
        except (TypeError, ValueError):
            continue
        if not u:
            continue
        try:
            d = dt.datetime.strptime(_n(r.get("sp.Order Date (copy)")),
                                     "%m/%d/%Y").date()
        except ValueError:
            continue
        if not (monday <= d <= upto):
            continue
        amt, label, _notes = price(r)
        if amt is None:
            unpriced[label] += u
            continue
        rec = out[rep.title()]
        rec["days"][d] += amt * u
        prod = _n(r.get("Product Type (Broken Out)")).upper()
        cru = _n(r.get("CRU/IRU")).upper()
        if prod != "VOICE":
            rec["elig"] += u
            if not (prod in ("AIR/AWB", "AIR") and cru == "IRU"):
                rec["payable"] += u
    return out, unpriced


def build_rows(per_rep, monday: dt.date, upto: dt.date, tier_fn=tier_for,
               tiers=TIERS, tiered: bool = True):
    """tiered=False = BASE COMP ONLY: line prices, no Tiered Volume bonus and
    no Next Tier (Jamis 2026-10-06 — Carlos: "no [same comp sheet / tiers]
    ... we can just do the base comp for him")."""
    rows, office = [], {"days": collections.defaultdict(float), "bonus": 0.0,
                        "ntotal": 0.0}
    for rep, rec in per_rep.items():
        base = sum(rec["days"].values())
        tname, rate = (tier_fn(int(rec["elig"])) if tiered else ("", 0))
        bonus = rate * rec["payable"]
        # Next tier (Carlos 2026-09-05): what THIS WEEK'S units would pay at
        # the next tier's bonus rate — the carrot, not a forecast (the extra
        # sales needed to get there would add on top of this number).
        above = [t for t in tiers if t[0] > int(rec["elig"])]
        if not tiered:
            ntotal, nxt = base, ""
        elif above:
            nf, nn, nr = min(above, key=lambda t: t[0])
            need = nf - int(rec["elig"])
            ntotal = base + nr * rec["payable"]
            nxt = f"{nn} in {need} → ${ntotal:,.0f}"
        else:
            ntotal = base + bonus
            nxt = "MAX"
        row = {"rep": rep, "tier": tname, "total": base + bonus,
               "next": nxt, "ntotal": ntotal}
        for i, dcode in enumerate(DAYS):
            d = monday + dt.timedelta(days=i)
            v = rec["days"].get(d, 0.0)
            row[dcode] = v if d <= upto else None
            office["days"][dcode] += v
        office["bonus"] += bonus
        office["ntotal"] += ntotal
        rows.append(row)
    rows.sort(key=lambda r: -r["total"])
    return rows, office


# ------------------------------------------------------------------ image --
# Tier chip colours: grey -> blue -> green -> gold as the tier climbs, so the
# ladder reads at a glance (Carlos 2026-09-08 restyle).
_TIER_CHIP = {"T0": ("#eef1f4", "#5b6770"), "T1": ("#e8f0fb", "#1d4f91"),
              "T2": ("#dcebfa", "#174a8c"), "T3": ("#e7f4e8", "#1e7d32"),
              "T4": ("#d9efdb", "#176426"), "T5": ("#fdf3d7", "#8a6d1a")}


def render(rows, office, monday: dt.date, upto: dt.date, dest: Path,
           board_name: str = "Vantura B2B Revenue",
           tiered: bool = True, extra=None, note: str = "") -> Path:
    """Styled board (Carlos 2026-09-08: 'i want the revenue board to be easier
    to see', with his Daily Sales Board mock as the example): dark header,
    stat cards, tier chips, Mon-Sun day cells, office day totals in the
    footer. Falls back to the old PIL table if headless Chrome is unavailable
    — a plain board beats no board at 5:20am."""
    try:
        return _render_html(rows, office, monday, upto, dest, board_name,
                            tiered, extra=extra, note=note)
    except Exception as e:  # noqa: BLE001
        print(f"  styled render failed ({type(e).__name__}: "
              f"{str(e).splitlines()[0][:90]}) — falling back to the plain "
              "table", flush=True)
        return _render_pil(rows, office, monday, upto, dest, board_name,
                           tiered)


def _render_html(rows, office, monday: dt.date, upto: dt.date, dest: Path,
                 board_name: str, tiered: bool = True, extra=None,
                 note: str = "") -> Path:
    """`extra` (NDS, Carlos 2026-11-14): right-side columns after the day
    cells -- {"headers": [html, ...]} with each row carrying row["extra"] =
    [{"text", "cls"}, ...] in the same order; the page widens to fit.
    `note`: a line under the footer label."""
    extra_hdrs = list((extra or {}).get("headers") or [])
    n_extra = len(extra_hdrs)
    bd = (extra or {}).get("breakdown")          # {"header": html, "pos": "right" | "after_total" | "before_total"}
    show_next = tiered and not (extra or {}).get("no_next")     # the NEXT TIER column
    # `extra["tier_chip"]` (NDS, Carlos 2026-11-15: "I like how the Verizon
    # one shows what tier they're on right next to the rep's week total"):
    # the TIER chip column on a base-comp board too -- row["tier"] is the
    # chip text (_TIER_CHIP colours it), no bonus math behind it.
    show_chip = tiered or bool((extra or {}).get("tier_chip"))
    # The label over the title and in the footer, by board name. NDS since
    # 2026-11-14 (Carlos: "at the bottom it says b2b leaders idk why. were
    # nds now").
    kick = ("BOX LEADERS" if "box" in board_name.lower()
            else "VERIZON LEADERS" if "verizon" in board_name.lower()
            else "NDS LEADERS" if "nds" in board_name.lower()
            else "AT&T B2B LEADERS")
    week_total = sum(r["total"] for r in rows)
    next_total = sum(r.get("ntotal", 0) for r in rows)
    # Only the days that have HAPPENED get a column (Carlos 2026-09-08:
    # "every day when you send this it adds the day, and the days that
    # haven't happened don't show yet") — Monday's board is one day wide and
    # the table grows a column each morning.
    shown = [(c, monday + dt.timedelta(days=i))
             for i, c in enumerate(DAYS)
             if monday + dt.timedelta(days=i) <= upto]

    def money(v):
        return f"${v:,.0f}"

    trs = []
    for i, row in enumerate(rows, start=1):
        chip_bg, chip_fg = _TIER_CHIP.get(row["tier"],
                                          ("#eef1f4", "#5b6770"))
        days = []
        for dcode, d in shown:
            v = row.get(dcode)
            if not v:
                days.append('<td class="day zero">·</td>')
            else:
                days.append(f'<td class="day">{money(v)}</td>')
        nxt = row.get("next", "")
        nxt_cls = "max" if nxt == "MAX" else ""
        chip = (f'<td><span class="chip" style="background:{chip_bg};'
                f'color:{chip_fg}">{row["tier"]}</span></td>' if show_chip
                else "")
        xcells = "".join(
            f'<td class="xt"><span class="{c.get("cls", "")}">{c.get("text", "")}</span></td>'
            for c in (row.get("extra") or [{}] * n_extra)[:n_extra]) if n_extra else ""
        badge = (f' <span class="rb">{row["rep_badge"]}</span>'
                 if row.get("rep_badge") else "")
        # A STACKED rep cell (Verizon, Carlos 2026-11-15: "put the last name
        # under the first name, and we're going to want to see 4 orders, 15
        # lines ... 7 auto pay, 9 unlimited plus, 15 mobile protection"):
        # row["rep_lines"] = name lines, row["rep_tags"] = the add-on counts.
        bd = (extra or {}).get("breakdown")
        bd_cell = (f'<td class="bd">{row.get("breakdown", "")}</td>' if bd else "")
        if row.get("rep_lines"):
            name_html = "".join(f'<div class="rn">{ln.upper()}</div>' for ln in row["rep_lines"])
            tags = (f'<div class="rtag">{row["rep_tags"]}</div>' if row.get("rep_tags") else "")
            rep_cell = (f'<td class="rep stacked">{name_html}'
                        + (f'<div><span class="rb">{row["rep_badge"]}</span></div>' if row.get("rep_badge") else "")
                        + tags + "</td>")
        else:
            rep_cell = f'<td class="rep">{row["rep"].upper()}{badge}</td>'
        # row["near"] (NDS, Carlos 2026-12-20: "the whole row being highlighted
        # if they're one away from the next tier").
        trs.append(
            f'<tr{" class=near" if row.get("near") else ""}><td class="rk">{i}</td>'
            + rep_cell
            + (bd_cell if bd and bd.get("pos") == "before_total" else "")
            + f'<td class="tot">{money(row["total"])}</td>'
            + (bd_cell if bd and bd.get("pos") == "after_total" else "")
            + chip + "".join(days)
            + (f'<td class="nxt {nxt_cls}">{nxt}</td>' if show_next else "")
            + xcells
            + (bd_cell if bd and bd.get("pos") not in ("after_total", "before_total") else "")
            + '</tr>')

    # Office totals close the table (Carlos 2026-09-08: "the total at the
    # bottom of the monday list") — each day column sums at its foot.
    tot_days = "".join(
        f'<td class="day ttl">{money(office["days"].get(c, 0.0))}</td>'
        for c, _d in shown)
    # The totals row can carry the same badge / tag lines as a stacked rep
    # cell (NDS, Carlos 2026-11-15: "the office total ... should also have
    # the total amount of apps that we did in total").
    off_badge = (f' <span class="rb">{office["rep_badge"]}</span>'
                 if office.get("rep_badge") else "")
    off_tags = (f'<div class="rtag">{office["rep_tags"]}</div>'
                if office.get("rep_tags") else "")
    off_bd = f'<td class="bd">{office.get("breakdown", "")}</td>'     # NDS: the office's what-sold lines
    trs.append(
        '<tr class="totrow"><td class="rk"></td>'
        f'<td class="rep">OFFICE TOTAL{off_badge}{off_tags}</td>'
        + (off_bd if bd and bd.get("pos") == "before_total" else '')
        + f'<td class="tot">{money(week_total)}</td>'
        + (off_bd if bd and bd.get("pos") == "after_total" else '')
        + ('<td></td>' if show_chip else '')
        + tot_days + ('<td class="nxt"></td>' if show_next else '')
        + ('<td class="xt"></td>' * n_extra)
        + (off_bd if bd and bd.get("pos") not in ("after_total", "before_total") else '') + '</tr>')

    day_ths = "".join(
        f'<th class="dh{" cur" if d == upto else ""}">{c}<br>'
        f'<span class="dd">{d.month}/{d.day}</span></th>'
        for c, d in shown)

    # `extra["cards"]` (Verizon, Carlos 2026-11-15: "instead of where it says
    # 'Office at Next Tier', let's add ... the activation rate by week ending
    # for the last 4 weeks, and then a box that shows the 0-30-day churn"):
    # [(label, value html), ...] drawn in place of the next-tier card.
    # `extra["no_next"]`: drop the NEXT TIER column (the tier columns on the
    # right already say it).
    own_cards = (extra or {}).get("cards")
    if own_cards:
        next_card = "".join(
            f'<div class="card"><div class="clab">{lab}</div><div class="cval">{val}</div></div>'
            for lab, val in own_cards)
    else:
        next_card = ('<div class="card"><div class="clab">OFFICE AT NEXT TIER'
                     f'</div><div class="cval">{money(next_total)}</div></div>'
                     if tiered else "")
    show_next = tiered and not (extra or {}).get("no_next")
    tier_th = '<th style="text-align:left">TIER</th>' if show_chip else ""
    next_th = "<th>NEXT TIER</th>" if show_next else ""
    extra_th = "".join(f'<th class="xh">{h}</th>' for h in extra_hdrs)
    bd_th = f'<th class="xh">{bd["header"]}</th>' if bd else ""
    wrap_w = 1240 + 112 * n_extra + (230 if bd else 0)   # the page grows a column at a time
    tbl_w = wrap_w - 80
    foot_w = wrap_w - 120
    note_html = (f'<div style="color:#cfd6dc;font-size:12px;margin-top:6px">{note}</div>'
                 if note else "")

    # `extra["brand"]` (Verizon, Carlos 2026-11-15: "call it the Verizon
    # Revenue Board, center the title, get rid of the section at the bottom
    # ... add that to the top left ... make it red and add the Verizon logo"):
    # {"title", "color", "logo" (inline svg/html), "note_top": True} -- the
    # header takes the brand colour, the title is centred, the note rides
    # under the title, and there is NO footer. Other boards are untouched.
    brand = (extra or {}).get("brand") or {}
    hdr_bg = brand.get("color") or "#12181d"
    brand_fg = brand.get("fg") or "#fff"        # NDS 2026-11-15: "background black and the wording blue"
    if brand:
        # ONE row -- logo | title | date -- in a short band (Carlos: "too
        # much red ... slightly smaller, and the letters could be bigger"),
        # the note in a thin strip under it.
        hdr_html = (f'<div class="hdr brand" style="padding:16px 40px"><div class="hrow" style="align-items:center">'
                    f'<div style="flex:1">{brand.get("logo") or ""}</div>'
                    f'<h1 style="flex:2;text-align:center;margin:0;font-size:56px;color:{brand.get("fg") or "#fff"}">{brand.get("title") or board_name}</h1>'
                    f'<div class="date" style="flex:1;text-align:right">Week of {monday.strftime("%b")} {monday.day} — through '
                    f'{upto.strftime("%A, %b")} {upto.day}, {upto.year}</div></div></div>'
                    + (f'<div style="background:#12181d;color:#cfd6dc;font-size:12px;padding:7px 40px">{note}</div>' if note else ""))
        foot_html = ""
    else:
        hdr_html = (f'<div class="hdr"><div class="kick">{kick}</div>'
                    f'<div class="hrow"><h1>Revenue Board</h1>'
                    f'<div class="date">Week of {monday.strftime("%b")} {monday.day} — through '
                    f'{upto.strftime("%A, %b")} {upto.day}, {upto.year}</div></div></div>')
        foot_html = (f'<div class="foot"><div><span class="lab">{kick}</span>{note_html}</div>'
                     f'<div style="color:#cfd6dc;font-size:13px;white-space:nowrap;margin-left:16px">{len(rows)} reps on the board</div>'
                     '</div>')

    html = f"""<html><head><meta charset="utf-8"><style>
 body{{margin:0;font-family:'Helvetica Neue',Arial,sans-serif;background:#f4f6f8}}
 .wrap{{width:{wrap_w}px}}
 .hdr{{background:{hdr_bg};color:#fff;padding:30px 40px}}
 .hdr.brand .date{{color:rgba(255,255,255,.9)}}
 {"th.lh.repc,td.rep{text-align:center}" if brand else ""}
 .hdr.brand{{color:{brand_fg}}} .hdr.brand .date{{color:{brand_fg};opacity:.9}}
 .kick{{color:#f0b429;font-weight:700;letter-spacing:.08em;font-size:14px}}
 .hrow{{display:flex;justify-content:space-between;align-items:baseline}}
 h1{{margin:6px 0 0;font-size:46px}}
 .date{{color:#cfd6dc;font-size:17px}}
 .cards{{display:flex;gap:16px;padding:22px 40px 4px}}
 .card{{flex:1;background:#fff;border-radius:8px;padding:14px 18px;
        box-shadow:0 1px 3px rgba(0,0,0,.08);border-left:5px solid #2bb3a3}}
 .card:nth-child(2){{border-left-color:#3ba55d}}
 .card:nth-child(3){{border-left-color:#f0b429}}
 .clab{{color:#5b6770;font-size:13px;letter-spacing:.06em;font-weight:600}}
 .cval{{font-size:36px;font-weight:800;margin-top:2px}}
 table{{border-collapse:collapse;width:{tbl_w}px;margin:18px 40px;background:#fff;
        border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
 th{{background:#eef1f4;color:#3c4650;text-align:right;font-size:12px;
     letter-spacing:.04em;padding:9px 10px}}
 th.lh{{text-align:left}} .dd{{color:#8a95a0;font-weight:400}}
 th.cur{{background:#e2ecf7}}
 td{{padding:11px 10px;border-top:1px solid #eef1f4;font-size:15px;
     text-align:right}}
 .rk{{color:#2bb3a3;font-weight:700;width:26px;text-align:left}}
 .rep{{font-weight:700;text-align:left;white-space:nowrap}}
 .rep.stacked{{line-height:1.25;padding-top:8px;padding-bottom:8px}}
 .rn{{font-size:15px;font-weight:800}} .rep.stacked .rb{{margin-left:0;display:inline-block;margin-top:4px}}
 .rtag{{font-size:12px;color:#3c4650;font-weight:600;margin-top:4px;white-space:nowrap}}
 .bd{{font-size:12px;color:#3c4650;font-weight:600;white-space:nowrap;text-align:left;line-height:1.35}}
 .tot{{font-size:19px;font-weight:800}}
 .chip{{padding:4px 12px;border-radius:6px;font-weight:700;font-size:13px}}
 .day{{color:#3c4650;font-size:13px}}
 .day.zero{{color:#c3cad1}} .day.ttl{{font-weight:800;font-size:14px}}
 .totrow td{{background:#12181d;color:#fff;border-top:none}}
 .totrow .rep,.totrow .tot,.totrow .day{{color:#fff}}
 .totrow .day.ttl{{color:#f0b429}}
 .nxt{{font-size:12px;color:#5b6770;white-space:nowrap;text-align:right}}
 .nxt.max{{color:#1e7d32;font-weight:700}}
 .foot{{display:flex;justify-content:space-between;background:#12181d;
        color:#fff;margin:4px 40px 30px;padding:14px 20px;border-radius:6px;
        width:{foot_w}px}}
 th.xh{{text-align:center;background:#e8eef5;border-left:1px solid #d9e1ea}}
 .xt{{text-align:center;font-size:12px;white-space:nowrap;border-left:1px solid #eef1f4}}
 .xt span{{display:inline-block;padding:3px 8px;border-radius:6px}}
 .xt .now{{background:#e3f4e8;color:#1e7d32;font-weight:700}}
 .xt .ok{{color:#1e7d32;font-weight:700}}
 .xt .one{{background:#fff3c4;color:#7a5d00;font-weight:700}}
 .xt .far{{color:#5b6770}}
 tr.near td{{background:#ffeb99;border-top-color:#f3d25a}} tr.near + tr td{{border-top-color:#f3d25a}}
 tr.near .rk{{box-shadow:inset 6px 0 0 #f0a800;color:#12181d}} tr.near .xt{{border-left-color:#f3d25a}}
 tr.near .day,tr.near .bd,tr.near .xt .far{{color:#12181d}} tr.near .day.zero{{color:#b39a45}}
 tr.near .rb{{background:#fff}} tr.near .xt .one{{background:#f0a800;color:#12181d;font-weight:800}}
 .xt .ct{{color:#12181d;font-weight:700}}
 .totrow .xt{{border-left:none}}
 .totrow .rb{{background:#2a333b;color:#fff}} .totrow .rtag{{color:#cfd6dc}} .totrow .bd{{color:#cfd6dc}}
 .rb{{margin-left:8px;padding:2px 8px;border-radius:6px;background:#eef1f4;color:#3c4650;
      font-size:12px;font-weight:700;vertical-align:middle}}
 .foot .lab{{color:#f0b429;font-weight:700;margin-right:8px}}
 .mx{{margin-left:12px;color:#cfd6dc;font-size:13px}} .mx b{{color:#fff}}
</style></head><body><div class="wrap">
 {hdr_html}
 <div class="cards">
  <div class="card"><div class="clab">OFFICE WEEK TOTAL</div>
   <div class="cval">{money(week_total)}{(extra or {}).get("week_extra") or ""}</div></div>
  {"" if (extra or {}).get("hide_reps") else f'<div class="card"><div class="clab">REPS ON THE BOARD</div><div class="cval">{len(rows)}{(extra or {}).get("reps_extra") or ""}</div></div>'}
 {next_card}
 </div>
 <table><tr><th class="lh">#</th><th class="lh repc">REP</th>{bd_th if bd and bd.get("pos") == "before_total" else ""}<th>WEEK TOTAL</th>
 {bd_th if bd and bd.get("pos") == "after_total" else ""}{tier_th}{day_ths}{next_th}{extra_th}{bd_th if bd and bd.get("pos") not in ("after_total", "before_total") else ""}</tr>
 {''.join(trs)}</table>
 {foot_html}{'<div style="height:26px"></div>' if not foot_html else ''}</div></body></html>"""

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".html")
    tmp.write_text(html, encoding="utf-8")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(headless=True, **kw)
                break
            except Exception:  # noqa: BLE001
                continue
        if browser is None:
            raise RuntimeError("no headless Chrome/Chromium")
        try:
            page = browser.new_page(device_scale_factor=2,
                                    viewport={"width": wrap_w + 40, "height": 900})
            page.goto(tmp.as_uri(), wait_until="networkidle")
            page.query_selector(".wrap").screenshot(path=str(dest))
        finally:
            browser.close()
    return dest


def _render_pil(rows, office, monday: dt.date, upto: dt.date, dest: Path,
                board_name: str = "Vantura B2B Revenue",
                tiered: bool = True) -> Path:
    from PIL import Image, ImageDraw
    from automations.box_order_log.png import _font

    S = 2
    pad, row_h, head_h, title_h = 12 * S, 22 * S, 24 * S, 30 * S
    f = _font(11 * S)
    fb = _font(11 * S, bold=True)
    ft = _font(14 * S, bold=True)

    # Week Total rides right after the name (Carlos, first preview).
    cols = (["Rep", "Week Total"] + list(DAYS)
            + (["Tier", "Next Tier"] if tiered else []))

    def cell(row, c):
        if c == "Rep":
            return row["rep"]
        if c == "Tier":
            return row["tier"]
        if c == "Next Tier":
            return row.get("next", "")
        if c == "Week Total":
            return f"${row['total']:,.0f}"
        v = row.get(c)
        if v is None:
            return ""
        return f"${v:,.0f}" if v else "·"

    total_row = {"rep": "OFFICE", "tier": "",
                 "total": sum(r["total"] for r in rows),
                 "next": (f"${sum(r.get('ntotal', 0) for r in rows):,.0f}"
                          if any(r.get('ntotal') for r in rows) else "")}
    for dcode in DAYS:
        vals = [r.get(dcode) for r in rows]
        total_row[dcode] = (sum(v or 0 for v in vals)
                            if any(v is not None for v in vals) else None)

    probe = Image.new("RGB", (10, 10))
    dr = ImageDraw.Draw(probe)
    widths = []
    for c in cols:
        w = dr.textlength(c, font=fb)
        for row in rows + [total_row]:
            w = max(w, dr.textlength(cell(row, c), font=fb))
        widths.append(int(w) + 14 * S)

    W = sum(widths) + pad * 2
    H = title_h + head_h + row_h * (len(rows) + 1) + pad * 3
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)

    title = (f"{board_name} — Week of {monday.month}/{monday.day}  "
             f"(through {upto.strftime('%a')} {upto.month}/{upto.day})")
    d.text((pad, pad), title, font=ft, fill=(20, 20, 20))

    y = pad + title_h
    x = pad
    for c, w in zip(cols, widths):
        d.rectangle([x, y, x + w, y + head_h], fill=(0, 87, 184))
        d.text((x + 7 * S, y + 5 * S), c, font=fb, fill=(255, 255, 255))
        x += w
    y += head_h
    for i, row in enumerate(rows + [total_row]):
        is_total = row["rep"] == "OFFICE"
        bg = ((217, 234, 211) if is_total
              else (243, 246, 251) if i % 2 else (255, 255, 255))
        d.rectangle([pad, y, W - pad, y + row_h], fill=bg)
        x = pad
        for c, w in zip(cols, widths):
            txt = cell(row, c)
            font = fb if (is_total or c in ("Rep", "Week Total")) else f
            tx = x + 7 * S if c == "Rep" else x + w - 7 * S - d.textlength(txt, font=font)
            d.text((tx, y + 4 * S), txt, font=font,
                   fill=(20, 20, 20) if txt != "·" else (170, 170, 170))
            x += w
        y += row_h

    dest.parent.mkdir(parents=True, exist_ok=True)
    img = img.resize((W // S, H // S), Image.LANCZOS)
    img.save(dest)
    return dest


# ------------------------------------------------------------------ slack --
def post(png: Path, plain: str, caption: str, kind: str,
         dm_user: str = "") -> int:
    """kind='b2b' -> the day's B2B Metrics thread (created if absent — the
    5:10 sales_boards pass normally already did); kind='box' -> the day's BOX
    Order Log thread (never created here; missing = hold 75). Both channels
    (#alphalete-gp-sales + #a-players-b2b), per the 2026-08-30 restructure —
    the standalone Vantura Production thread is retired."""
    from automations.sales_boards.run import (TARGETS, _already_replied,
                                              box_thread_ts,
                                              open_b2b_metrics_thread)
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    today = dt.date.today()
    if dm_user:
        cid = client.conversations_open(users=dm_user)["channel"]["id"]
        client.files_upload_v2(channel=cid,
                               file_uploads=[{"file": str(png),
                                              "filename": f"{plain}.png"}],
                               initial_comment=caption)
        print(f"posted {plain!r} to DM {dm_user}")
        return 0
    held = False
    for name, cid, _wz in TARGETS:
        ts = (box_thread_ts(client, cid, today) if kind == "box"
              else open_b2b_metrics_thread(client, cid, today))
        if ts is None:
            print(f"HOLD: no BOX Order Log thread in {name} yet "
                  "(box_order_log posts it at 7:00) — retrying later")
            held = True
            continue
        if _already_replied(client, cid, ts, plain):
            print(f"'{plain}' already in the {name} thread — nothing to do")
            continue
        client.files_upload_v2(channel=cid, thread_ts=ts,
                               file_uploads=[{"file": str(png),
                                              "filename": f"{plain}.png"}],
                               initial_comment=caption)
        print(f"posted {plain!r} into {name} thread {ts}")
    return 75 if held else 0


def _record_delivery(boards) -> None:
    """Write today's run manifest — the PROOF of delivery
    shared/delivery_check looks for.

    2026-09-21: the 05:20 pass went `partial`, the 08:31 pass ran clean, and
    the ticket still stayed open — "ran clean, but nothing can confirm it
    DELIVERED" — because this report has no verify and wrote no manifest.

    Only when a live pass (not DM, not --no-post, no hold) has a board in the
    thread — posted now or already there. A pass that only renders the ATT
    board (the B2B Metrics runner posts it) delivered nothing of its own, so it
    writes nothing; neither does a hold (75) or crash. A later pass that
    doesn't deliver never writes, so it can't erase an earlier pass's proof.
    Never raises."""
    try:
        from automations.shared import run_manifest
        note = f"in the thread: {', '.join(boards)}"
        run_manifest.write_manifest(REPORT_ID, succeeded=list(boards),
                                    note=note)
        print(f"  manifest: {note}")
    except Exception as e:                                      # noqa: BLE001
        print(f"  ⚠ couldn't write the run manifest ({type(e).__name__}: {e}) "
              "— the board is posted, but a failure ticket won't close itself")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="target day YYYY-MM-DD (default yesterday)")
    ap.add_argument("--csv", help="price an existing ATT export instead of pulling")
    ap.add_argument("--box-csv", help="explicit BOX crosstab csv")
    ap.add_argument("--post", action="store_true",
                    help="post to the thread (default: render only)")
    ap.add_argument("--dm", metavar="USER_ID", help="post to a DM (test)")
    ap.add_argument("--no-post", action="store_true",
                    help="render only, even if --post was given (rerun always "
                         "appends the registry's --post; this is the override)")
    ap.add_argument("--only", choices=["att", "box"],
                    help="just one campaign's board")
    ap.add_argument("--tx-compare", action="store_true",
                    help="one-off: BOX week priced on the OLD TX Grid vs the "
                         "New Compensation, written to Mini Control; no post")
    a = ap.parse_args(argv)

    upto = (dt.date.fromisoformat(a.date) if a.date
            else dt.date.today() - dt.timedelta(days=1))
    monday = week_of(upto)
    now = dt.datetime.now()
    if a.tx_compare:
        box_csv = Path(a.box_csv) if a.box_csv else newest_box_csv()
        if not box_csv:
            print("no box csv on disk")
            return 1
        box_scale_compare(box_csv, monday, upto)
        return 0
    held = False
    boards = []          # (png, plain, caption)
    tag = f"{upto.month}.{upto.day}"

    # ---------------- AT&T ----------------
    # A LIVE pass never posts the ATT board — the B2B Metrics runner owns it
    # (see the skip below) and pulls/prices its own copy. So a live pass has
    # no reason to pull the export or wait on it: 2026-10-01 the 05:20 and
    # 05:50 passes HELD for 9/30 rows they were never going to post, went
    # `partial`, and the watcher opened a ticket with nothing wrong. Dry runs,
    # --no-post and --dm still render it (previews / tests).
    live = a.post and not a.dm and not a.no_post
    if a.only != "box" and live:
        print("ATT: skipped on a live pass — the B2B Metrics runner posts "
              "the ATT Revenue Board")
    elif a.only != "box":
        if a.csv:
            src_csv = Path(a.csv)
        else:
            from automations.captainship_boards.run import pull_orderlog
            src_csv = OUT_DIR / f"orderlog_{monday}_{upto}.csv"
            if not (src_csv.exists()
                    and src_csv.stat().st_mtime > time.time() - 3600):
                pull_orderlog(monday, upto, src_csv)
        print(f"ATT: pricing {src_csv}")
        per_rep, unpriced = load_priced(src_csv, monday, upto)
        if not att_day_ready(per_rep, upto, now):
            print(f"ATT HOLD: no rows for {upto} in the export yet")
            held = True
        else:
            rows, office = build_rows(per_rep, monday, upto)
            for r in rows:
                print(f"  {r['rep']:24} {r['tier']:>3} ${r['total']:>8,.0f}")
            print(f"  ATT OFFICE ${sum(r['total'] for r in rows):,.0f} "
                  f"(incl ${office['bonus']:,.0f} tier bonus)")
            if unpriced:
                print(f"  unpriced: {dict(unpriced)}")
            png = render(rows, office, monday, upto,
                         OUT_DIR / f"revenue_board_{upto}.png")
            boards.append((png, "b2b", f"Revenue Board {tag}",
                           f":moneybag: *Revenue Board {tag}* — per-day AT&T "
                           "revenue on the office comp sheet (incl. ABP / plan "
                           "add-ons; Week Total includes the Tiered Volume "
                           "bonus at the rep's current tier; Next Tier = this week's "
                           "units at the next tier's rate; baseline churn; "
                           "MCOE/road trip not included)"))

    # ---------------- BOX ----------------
    from automations.vantura_boards import board_on
    if a.only != "att" and not board_on("BOX"):
        print("BOX: board switched off (vantura_boards.OFF_BOARDS) — skipped")
    elif a.only != "att":
        box_csv = Path(a.box_csv) if a.box_csv else newest_box_csv()
        # BOX data only reaches this machine when box_order_log writes its csv
        # at 7:00 / 8:30 (same repo, same machine). Before 7:00 the newest file
        # on disk is YESTERDAY's pull, which cannot carry `upto` no matter what
        # — so the 05:20 / 05:50 / 06:30 passes are not HELD, it simply is not
        # the BOX board's turn yet. Holding there published a `partial` run
        # every single morning and machine_digest's watcher alerted on it
        # (2026-08-31, first scheduled day). The AT&T board is the one those
        # early passes exist for; BOX rides the 07:25 / 08:50 / 09:40 rungs.
        if not (a.date or a.box_csv) and now.hour < 7:
            print("BOX: not its turn yet — box_order_log writes the csv at "
                  "7:00/8:30; this pass is the AT&T board's")
        elif not box_csv or not box_csv.exists():
            print("BOX HOLD: no box_order_log csv on disk yet")
            held = True
        else:
            print(f"BOX: pricing {box_csv}")
            per_box = load_box_priced(box_csv, monday, upto)
            # BOX sells ENERGY TO BUSINESSES, and businesses are shut on
            # Sunday: on a MONDAY the newest day this export can carry is
            # SATURDAY, five Mondays out of six (the same fact behind
            # tableau_freshness.SUNDAY_QUIET_MARKERS). Asking for Sunday held
            # every Monday pass until the 9:35 fail-open, so Monday's board
            # landed 2h15m late for a week with nothing wrong with it.
            box_needs = upto - dt.timedelta(days=1) if upto.weekday() == 6 else upto
            box_ready = any(rec["days"].get(box_needs) for rec in per_box.values())
            # The BOX extract refreshes ~7am and box_order_log writes the csv
            # at 7:00/8:30 — before ~9:35 an empty target day means "not
            # posted yet", after it it means a real zero.
            if not box_ready and (now.hour < 9 or
                                  (now.hour == 9 and now.minute < 35)):
                print(f"BOX HOLD: csv has no {box_needs} sales yet "
                      "(extract refreshes ~7am)")
                held = True
            elif per_box:
                rows_b, office_b = build_rows(per_box, monday, upto,
                                              tier_fn=box_tier_for,
                                              tiers=BOX_TIERS)
                for r in rows_b:
                    print(f"  {r['rep']:24} {r['tier']:>3} ${r['total']:>8,.0f}")
                print(f"  BOX OFFICE ${sum(r['total'] for r in rows_b):,.0f} "
                      f"(incl ${office_b['bonus']:,.0f} volume bonus)")
                png_b = render(rows_b, office_b, monday, upto,
                               OUT_DIR / f"box_revenue_board_{upto}.png",
                               board_name="Vantura BOX Revenue")
                boards.append((png_b, "box", f"Box Revenue Board {tag}",
                               f":package: *Box Revenue Board {tag}* — per-day "
                               "BOX revenue on the New Compensation grid "
                               "(base by BF tier, Electric vs Ancillary + "
                               "term + kWh bonuses; Week Total includes the "
                               "Volume bonus at the rep's tier; no churn "
                               "impact for now)"))
            else:
                print("BOX: no counted sales this week — nothing to render")

    for png, _kind, _plain, _cap in boards:
        print(f"rendered {png}")
    if a.no_post:
        print("--no-post — not posting")
        return 75 if held else 0
    if a.post or a.dm:
        # The BOX SALES BOARD images ride this same pass (Carlos 2026-08-30:
        # they belong in the BOX Order Log thread, which exists from ~7:00 —
        # and by 7:25 the 7:15 order-log confirm has corrected the board, so
        # the images render right the first time). sales_boards routes
        # --program BOX there and dedups itself.
        if any(k == "box" for _p, k, _pl, _c in boards) and not a.dm:
            import subprocess
            r = subprocess.run(
                [sys.executable, "-m", "automations.sales_boards.run",
                 "--program", "BOX", "--post"],
                capture_output=True, text=True, timeout=900)
            for line in (r.stdout or "").splitlines()[-6:]:
                print(f"  sales_boards: {line}")
            held = held or r.returncode == 75
        delivered = []
        for png, kind, plain, caption in boards:
            # The ATT board is posted by the b2b_metrics runner as the
            # thread's #1 section (Carlos 2026-09-13: it double-posted; keep
            # only the runner's plain-titled one). Standalone still renders
            # it, and still DMs it for tests.
            if kind == "b2b" and not a.dm:
                print(f"skip live post of {plain!r} — the B2B Metrics runner "
                      "owns the ATT board now")
                continue
            rc = post(png, plain, caption, kind, dm_user=a.dm or "")
            held = held or rc == 75
            if rc == 0:
                delivered.append(plain)
        if not held and delivered and not a.dm:
            _record_delivery(delivered)
        return 75 if held else 0
    print("dry-run — --post to reply in the thread")
    return 75 if held else 0


if __name__ == "__main__":
    sys.exit(main())
