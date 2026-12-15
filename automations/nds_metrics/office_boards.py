"""The NDS Metrics activation and churn boards for ANY NDS office, as pictures.

Carlos 2026-12-15: "i want another office to use similar reports to these ... i want updates and automations through
the other machine". It runs on a Lucy (`lucy rerun nds_office_boards -- --owner "First Last"`, Lucy 1: its Tableau
login sees every NDS office). His own boards (run.py, nds_churn) are tied to his crew's roster, his Google Sheet and his Slack
thread. This builds the same ones for one owner's WHOLE office with none of that: one Tableau order-log export in,
pictures out. It writes no Google Sheet and sends nothing to anybody.

The guide: docs/NDS-REPORTS-FOR-ANOTHER-OFFICE.md (what each board counts, what is still to build for an office,
the SaraPlus board, posting, traps).

  python -m automations.nds_metrics.office_boards --owner "First Last"
  ... --tiers 3-3,4-3                        the office's OWN Churn Notice (Non-BYOD tier, BYOD tier): adds the
                                             payout charts. Left out without it, never another office's
  ... --owners "First Last;Second Owner"     the two owners' tables too (activation by week, wireless churn)
  ... --check                                0-30 day churn next to Smart Circle's own Churn Rates view
  ... --sara-files FOLDER                    the SaraPlus week board too, off the daily line files in FOLDER
  ... --from-file export.csv --today 2026-11-15     a saved export; nothing is pulled
  ... --out FOLDER                           default output/nds_office/<owner>

Boards and the ones they copy:
  activation_by_rep.png       'NDS Activation Rate by Rep'                     run.build_activation_png
  activation_by_week.png      'NDS Activation Rate by Week Ending (Tableau)'   activation_by_week / owner_weeks
  activation_by_week_sara.png 'NDS Activation Rate by Week Ending' (SaraPlus)  activation_by_week
  customer_churn.png          'NDS Customer Churn'                             the NDS CHURN tab (nds_churn), drawn here
  churn_by_rep.png            'NDS Churn by Rep'                               run.build_churn_by_rep_png
  owners_activation.png       'Owners — Activation Rate by Week Ending'        owner_weeks
  owners_churn.png            'Owners — Wireless Churn'                        owner_churn
Python 3.9-safe (Lucy runtime, and the Python a Mac comes with).
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import html
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_churn import comp
from automations.nds_churn import compute as C
from automations.nds_metrics import owner_churn as OC
from automations.nds_metrics import owner_weeks as OW
from automations.nds_metrics import run as R

Tiers = Tuple[str, str]                      # (Non-BYOD, BYOD), as a Churn Notice prints them: ("3-3", "4-3")
TIER_RE = re.compile(r"^[1-4]-[1-4]$")
# How far back a SaraPlus pull has to reach for six whole Mon-Sun weeks. Carlos's own goes back 31 days, so on
# 12/14/2026 his board's oldest week held 10 of its 30 sales.
SARA_DAYS = 50
SARA_COLS = ("Order", "Rep", "Order Date", "Line", "Line Status")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


# --------------------------------------------------------------- the data ----

def export(today: dt.date, out: Path, log=print) -> Path:
    """Today's NDS-SN order log: one file, every NDS office this Tableau login can see, 60 days of orders. Pulled
    once a day. Asked for by name (run.pull's `out`), so it stays the export as Smart Circle sent it: the daily file
    of Carlos's run is filled from his own SaraPlus."""
    path = out / ("nds_orderlog_%s.csv" % today.isoformat())
    if path.exists() and path.stat().st_size > 500:
        log("[office] today's export is already here: %s" % path)
        return path
    return R.pull(today, log=log, out=path)


def office_lines(path: Path, owner: str, log=print):
    """-> (Cols, the owner's lines, 'First Last'). Every rep in the office: no roster. Raises with the names on the
    export when `owner` is on it zero times or twice."""
    from automations.office_metrics import nds_orderlog as NO
    cols, data, i_owner = OW.load_export(NO._read_csv(Path(path)), log=log)
    rows, hit = OW.office_rows(cols, data, i_owner, owner)
    if len(hit) != 1:
        names = sorted({OW.owner_name(r[i_owner]) for r in data if len(r) > i_owner} - {"", "All"})
        raise RuntimeError("%r is %s on this export. This Tableau login sees: %s"
                           % (owner, "on %d offices" % len(hit) if hit else "not", "; ".join(names) or "nobody"))
    name = OW._label(owner, hit[0])
    log("[office] %s: %d line(s)" % (name, len(rows)))
    return cols, rows, name


def stamp(day: dt.date) -> str:
    return "%s %d, %d" % (day.strftime("%B"), day.day, day.year)


def _cell(top: int, bottom: int, color) -> dict:
    """(top/bottom) and the rate, the cell every one of these boards draws; {} = blank."""
    if not bottom:
        return {}
    rate = top / bottom
    return {"disc": str(top), "act": str(bottom), "rate": "%s%%" % round(rate * 100, 1), "color": color(rate)}


# ------------------------------------------------------------- activation ----

def activation_by_rep(cols, rows: list, name: str, today: dt.date, out: Path, log=print) -> Path:
    """Sold and activated by SALE date, 0-30 and 31-60 days back (run._activation_counts). A line SaraPlus shows
    Active before AT&T posts it counts as activated (owner_weeks.live_lines), like the week-ending board."""
    from automations.b2b_metrics.rep_boards import render_table_png
    from automations.vantura_churn.fill import BANDS
    live, _n = OW.live_lines(cols, rows, log=log, label=name)
    counts = R._activation_counts(cols, live, today)
    dropped = counts.pop("__EXCLUDED__", 0)

    def cells(d: dict) -> dict:
        return {b: _cell(d[b]["act"], d[b]["sold"], lambda rate, b=b: next(
            (n.capitalize() for floor, n in BANDS[R._BAND_KEY[b]] if rate >= floor), "")) for b in R.BUCKETS}
    table = [("Office Total (all reps)", "", True, cells(counts["__TOTAL__"]))] if "__TOTAL__" in counts else []
    table += [(rep, "", False, cells(counts[rep]))
              for rep in sorted((k for k in counts if k != "__TOTAL__"), key=str.lower)]
    log("[office] activation by rep: %d rep(s), %d tablet / watch / upgrade line(s) not counted"
        % (max(0, len(table) - 1), dropped))
    return render_table_png(
        "%s — ACTIVATION RATE BY REP" % name.upper(),
        "%s (activated/sold by sale date; phones, Air and Internet, no tablets, watches or upgrades; "
        "cancels count as sold)" % stamp(today),
        list(R.BUCKETS), table, out / "activation_by_rep.png")


def activation_by_week(path: Path, owner: str, today: dt.date, out: Path, log=print) -> Path:
    """The last 6 Mon-Sun weeks by sale date, newest on the left, a row per rep."""
    offices, _missing = OW.read_offices([owner], today, log=log, nds_path=path)
    if not offices:
        raise RuntimeError("%r has no wireless lines on the export" % owner)
    OW.log_office(offices[0], today, log=log)
    png = OW.owner_png(offices[0], today, out)
    return png.replace(out / "activation_by_week.png")


def activation_by_week_sara(folder: Path, name: str, today: dt.date, out: Path, log=print) -> Path:
    """The same weeks off the office's OWN SaraPlus, which runs ahead of Tableau: one sara_lines_<day>.csv a day in
    `folder`, a row per phone line on SaraPlus's Wireless Dashboard going SARA_DAYS back (SARA_COLS; Order is any id
    that stays the same from day to day). No customer is on it, so the office's computer can hand it over the relay.
    Keep every day's file: a line that went active and was canceled later is only known from the day it read Active."""
    from automations.nds_metrics import activation_by_week as AW
    from automations.sp_order_log import wireless_lines as WL
    files = sorted((day, p) for p in Path(folder).glob("sara_lines_*.csv")
                   for day in [R._parse_date(p.stem[-10:])] if day and day <= today)
    if not files or files[-1][0] != today:
        raise RuntimeError("no sara_lines_%s.csv in %s (newest: %s)" % (today, folder, files[-1][1].name if files else "none"))
    state: Dict[str, dict] = {}
    rows: List[dict] = []
    lines: List[dict] = []
    for day, path in files:
        with open(path, newline="", encoding="utf-8-sig") as f:
            read = csv.DictReader(f)
            short = [c for c in SARA_COLS if c not in (read.fieldnames or [])]
            if short:
                raise RuntimeError("%s has no %s column" % (path.name, " / ".join(short)))
            rows = [r for r in read if (r["Order"] or "").strip()]
        lines = [{"order_id": r["Order"], "line_idx": r["Line"], "line_status": r["Line Status"], "tn": ""} for r in rows]
        for ln in lines:
            if ln["line_status"].strip().lower() == "active":
                state.setdefault(WL.line_key(ln), {"first_active": day.isoformat()})
    ix = {"Order ID": 0, "User Name": 1, "Order Date": 2, "Wireless Status": 3, "Wireless Line Count": 4}
    orders = list({r["Order"]: [r["Order"], r["Rep"], r["Order Date"], "", "0"] for r in rows}.values())
    read_at = dt.datetime.fromtimestamp(files[-1][1].stat().st_mtime)
    weeks, data = AW.aggregate((ix, orders, read_at), lines, state, today)
    if not weeks:
        raise RuntimeError("no wireless orders on %s" % files[-1][1].name)
    AW.log_rows(AW.rows_from(weeks, data, today), log=log)
    first = min(d for d in (R._parse_date(o[2]) for o in orders) if d)
    log("[office] SaraPlus: %d order(s), %d line(s), the oldest sold %s" % (len(orders), len(lines), first))
    if len(weeks) == AW.WEEKS and first > weeks[0] - dt.timedelta(days=6):
        log("[office] NOTE: nothing before %s, so the week ending %s may be cut short. The pull has to go %d days back"
            % (first, weeks[0], SARA_DAYS))
    sub = ("%s (of the sales made each Mon–Sun week: activated/sold lines + rate off SaraPlus's own line statuses; "
           "churned-after still counts as activated; cancels count as sold; * = week in progress; newest on the left; "
           "SaraPlus read %s)" % (stamp(today), read_at.strftime("%H:%M")))
    return AW.render(AW.newest_first(weeks), data, out / "activation_by_week_sara.png", today=today, pulled_at=read_at,
                     feed_date=today, title="%s — ACTIVATION RATE BY WEEK ENDING (SARAPLUS)" % name.upper(), sub=sub,
                     total_label="Office Total")


# ------------------------------------------------------------------ churn ----

def churn_by_rep(lines: List[dict], name: str, today: dt.date, out: Path, log=print) -> Path:
    """Disconnected/activated by ACTIVATION date, per rep: Non-BYOD, BYOD, Air side by side, worst first."""
    from automations.b2b_metrics.rep_boards import render_sections_png
    by_class = C.rep_churn(lines, today)
    sections = []
    for (_key, heading), cls in zip(R.CHURN_SECTIONS, ("wireless", "byod", "air")):
        per_rep = {rep: d for (c, rep), d in by_class.items() if c == cls}
        total = per_rep.pop(C.TOTAL, None)

        def cells(d: dict) -> dict:
            return {b: _cell(d[b]["disc"], d[b]["act"], R._churn_band) for b in R.BUCKETS}
        if not total:
            sections.append((heading, [("Office Total — no activated lines", "", True, {})]))
            continue
        order = R.churn_rep_order({(rep, ""): d for rep, d in per_rep.items()})
        sections.append((heading, [("Office Total", "", True, cells(total))]
                         + [(rep, "", False, cells(per_rep[rep])) for rep, _p in order]))
        log("[office] churn by rep, %s: 0-30 %d/%d" % (cls, total["0-30 Day"]["disc"], total["0-30 Day"]["act"]))
    return render_sections_png(
        "%s — CHURN BY REP" % name.upper(),
        "%s (disconnected/activated by activation date; phones and Air; worst 0-30 day churn first)" % stamp(today),
        list(R.BUCKETS), [], sections, out / "churn_by_rep.png", layout="row")


@contextlib.contextmanager
def notice(tiers: Optional[Tiers]):
    """The office's own Churn Notice while its charts are drawn: comp.NOTICE is Carlos's."""
    if not tiers:
        yield
        return
    was = dict(comp.NOTICE)
    comp.NOTICE.update(non_byod=tiers[0], byod=tiers[1])
    try:
        yield
    finally:
        comp.NOTICE.clear()
        comp.NOTICE.update(was)


_CHURN_CSS = """
<style>
 .board{text-align:left}
 .top,.low{display:flex;gap:34px;align-items:flex-start;margin-top:14px}
 .top table,.low table{margin:0}
 th.grp{background:#3E6491;color:#fff;font-weight:700;font-size:14px}
 th.navy{background:#193C65;color:#fff;font-weight:700}
 td.b{font-weight:700;font-size:14px}
 td.l{text-align:left}
 tr.new td{background:#EA9999}
 tr.gap td{border:none;height:10px;padding:0}
 .band{background:#3E6491;color:#fff;font-weight:700;text-align:left;font-size:14px}
</style>"""


def customer_churn_html(lines: List[dict], name: str, today: dt.date, tiers: Optional[Tiers] = None) -> str:
    """The NDS CHURN tab as a page: the product box, the payout charts (only with the office's `tiers`), the three
    roll-off tables and each rep's 0-30 day activation rate. Carlos's is a Google Sheet tab; an office computer has
    no Google login on purpose, so this one needs none. Customers' names are on it: that office's room only."""
    from automations.b2b_metrics.rep_boards import _CSS
    from automations.nds_churn import sheet as S
    from automations.vantura_churn import fill as VF
    hue = {"green": VF.GREEN, "yellow": VF.AMBER, "red": VF.ROSE, "Green": VF.GREEN, "Yellow": VF.AMBER, "Red": VF.ROSE}
    box, rates = C.product_box(lines, today), C.box_activation_rates(lines, today)

    def rate_td(rate, bucket: str) -> str:
        if rate is None:
            return '<td class="b"></td>'
        return '<td class="b" style="background:%s">%.1f%%</td>' % (hue[VF.band_for(rate, bucket)], rate * 100)
    trs = ["<tr>%s</tr>" % "".join('<th class="navy">%s</th>' % h for h in S.BOX_HEADERS)]
    for key, label in S.BOX_ROWS:
        d = box[key]
        churn = '<td class="b"></td>'
        if d["act"]:
            r = d["disc"] / d["act"]
            churn = '<td class="b" style="background:%s">%.2f%%</td>' % (hue[R._churn_band(r)], r * 100)
        trs.append('<tr><td class="b">%s</td><td class="b">%d</td><td class="b">%d</td><td class="b">%d</td>%s%s</tr>'
                   % (label, d["disc"], d["act"], d["pend"], churn,
                      "".join(rate_td(rates[key][b]["rate"], b) for b in C.BUCKETS)))
    top = "<table>%s</table>" % "".join(trs)
    if tiers:
        with notice(tiers):
            live = C.tier_status(C.churn_summary(lines, today), today)["products"]
            top += OC.tier_chart_html(False, live["non_byod"]["tier"]) + OC.tier_chart_html(True, live["byod"]["tier"])

    body = []
    for t in C.class_tables(lines, today, box):
        heads = S.table_headers(t["cls"])
        body.append('<tr><td class="band" colspan="%d">%s</td></tr>' % (len(heads), html.escape(S.band_text(t))))
        body.append("<tr>%s</tr>" % "".join('<th class="navy">%s</th>' % html.escape(h) for h in heads))
        for row in t["rows"]:
            gone = C.parse_date(row[C.T_DISC_DATE])
            new = gone is not None and 0 <= (today - gone).days <= S.RECENT_DAYS
            tds = "".join("<td>%s</td>" % (("" if v is None else "%.2f%%" % (100 * v)) if i in (C.T_ALL_PCT, C.T_OWN_PCT)
                                           else html.escape(str("" if v is None else v))) for i, v in enumerate(row))
            body.append("<tr%s>%s</tr>" % (' class="new"' if new else "", tds))
        if not t["rows"]:
            body.append('<tr><td class="l" colspan="%d">%s</td></tr>' % (len(heads), S.NO_ROWS_TEXT))
        body.append('<tr class="gap"><td colspan="%d"></td></tr>' % len(heads))

    office, reps = C.activation_rates(lines, today)
    listed, _ranked, _bands = VF.activation_list_rows(office, reps, S.REP_TOTAL_LABEL)
    side = ["<tr>%s</tr>" % "".join('<th class="navy">%s</th>' % h for h in listed[0])]
    side += ['<tr><td class="%s">%s</td>%s</tr>' % ("b l" if i == 0 else "l", html.escape(rep),
                                                  rate_td(None if rate == "" else rate, "0-30"))
             for i, (rep, rate) in enumerate(listed[1:])]
    return ("<html><head><meta charset='utf-8'>%s%s</head><body><div class='board'>"
            "<div class='title'>%s — CUSTOMER CHURN — %s</div><div class='top'>%s</div>"
            "<div class='low'><table>%s</table><table>%s</table></div></div></body></html>"
            % (_CSS, _CHURN_CSS, html.escape(name.upper()), stamp(today).upper(), top, "".join(body), "".join(side)))


def customer_churn(lines: List[dict], name: str, today: dt.date, out: Path, tiers: Optional[Tiers] = None,
                   log=print) -> Path:
    from automations.b2b_metrics.rep_boards import _capture_board
    for key, d in C.product_box(lines, today).items():
        log("[office] churn box %-10s %3d disconnected of %4d activated, %d pending"
            % (key, d["disc"], d["act"], d["pend"]))
    if not tiers:
        log("[office] no --tiers: the payout charts are left out (they need this office's own Churn Notice)")
    return _capture_board(customer_churn_html(lines, name, today, tiers), out / "customer_churn.png", width=2600)


# ------------------------------------------------------ the owners' tables ----

def owners_tables(owners: Sequence[str], name: str, path: Path, today: dt.date, out: Path, *, live: bool,
                  tiers: Optional[Tiers] = None, log=print) -> Tuple[List[Path], List[str]]:
    """-> (the two pictures, owners left off). `live` = the churn off Smart Circle's own Churn Rates view, three pulls
    together (owner_churn); a saved export counts it off the order log, 60 days back, so 60 / 90 Day stay blank. An
    owner the Tableau login can't see is left off and named."""
    weeks, gone = OW.read_offices(owners, today, log=log, nds_path=path, lenient=True)
    made = [OW.summary_png(weeks, today, out, file_name="owners_activation.png", missing=gone)] if weeks else []
    churn, off = OC.offices_from_views(owners, today, log=log) if live else OC.read_offices(
        [o.label for o in weeks], today, log=log, nds_path=path)
    if not live:
        for o in churn:
            o.views = {kind: {b: {k: sum((o.per_cls.get(c, {}).get(b) or {}).get(k, 0) for c in classes)
                                  for k in ("act", "disc")} for b, _lo, _hi in OC.BUCKETS}
                       for kind, classes in (("nonbyod", ("wireless",)), ("byod", ("byod",)), ("phones", ("wireless", "byod")))}
    if churn:
        from automations.b2b_metrics.rep_boards import _capture_board
        ours, OC.OUR_OFFICE = OC.OUR_OFFICE, name
        try:
            with notice(tiers):
                page = OC.picture_html(churn, today, charts=bool(tiers))
        finally:
            OC.OUR_OFFICE = ours
        made.append(_capture_board(page, out / "owners_churn.png", width=2000))
    return made, sorted(set(gone) | set(off))


# ------------------------------------------------------------------ check ----

def check(lines: List[dict], name: str, today: dt.date, out: Path, log=print) -> Optional[bool]:
    """nds_churn's own gate for this office: 0-30 day disconnects equal Smart Circle's Churn Rates view and the base
    is within 2 lines. True / False / None (no rows for the office on the view). Post nothing on a False."""
    from automations.nds_churn import run as NR
    was = (NR.VIEW_OWNER, NR.OUT_DIR)
    NR.VIEW_OWNER, NR.OUT_DIR = name, out
    try:
        ok, detail = NR.reconcile(lines, today, C.churn_summary(lines, today), log)
    finally:
        NR.VIEW_OWNER, NR.OUT_DIR = was
    log("[office] CHECK %s -- %s" % ({True: "OK", False: "MISMATCH", None: "can't say"}[ok], detail))
    return ok


def parse_tiers(text: Optional[str]) -> Optional[Tiers]:
    if not text:
        return None
    t = [x.strip() for x in text.split(",")]
    if len(t) != 2 or not all(TIER_RE.match(x) for x in t):
        raise ValueError("--tiers takes the Churn Notice's two tiers, Non-BYOD then BYOD, like 3-3,4-3")
    return t[0], t[1]


def build(owner: str, today: dt.date, out: Path, *, path: Optional[Path] = None, owners: Sequence[str] = (),
          tiers: Optional[Tiers] = None, with_check: bool = False, sara_files: Optional[Path] = None,
          log=print) -> Tuple[List[Path], List[str]]:
    """-> (pictures made, what failed). One board failing never costs the others."""
    out.mkdir(parents=True, exist_ok=True)
    live = path is None
    path = path or export(today, out, log=log)
    cols, rows, name = office_lines(path, owner, log=log)
    lines = C.records_from_rows(cols.header, rows)
    made: List[Path] = []
    bad: List[str] = []

    def step(title: str, fn) -> None:
        try:
            got = fn()
            made.extend(got if isinstance(got, list) else [got])
        except Exception as e:  # noqa: BLE001 -- the other boards still get made
            bad.append("%s: %s: %s" % (title, type(e).__name__, str(e)[:200]))
            log("[office] %s FAILED: %s" % (title, bad[-1]))
    step("activation by rep", lambda: activation_by_rep(cols, rows, name, today, out, log=log))
    step("activation by week", lambda: activation_by_week(path, owner, today, out, log=log))
    if sara_files:
        step("activation by week, SaraPlus", lambda: activation_by_week_sara(sara_files, name, today, out, log=log))
    step("customer churn", lambda: customer_churn(lines, name, today, out, tiers, log=log))
    step("churn by rep", lambda: churn_by_rep(lines, name, today, out, log=log))
    if owners:
        def tables():
            got, off = owners_tables(owners, name, path, today, out, live=live, tiers=tiers, log=log)
            if off:
                bad.append("owners' tables: this Tableau login can't see %s" % ", ".join(off))
            return got
        step("owners' tables", tables)
    if with_check and check(lines, name, today, out, log=log) is False:
        bad.append("churn check: our 0-30 day churn is not Smart Circle's -- don't post it")
    return made, bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="office_boards", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--owner", required=True, help="the office's owner, first and last name as Tableau has them")
    ap.add_argument("--owners", default="", help="';'-separated owners for the two owners' tables")
    ap.add_argument("--tiers", default=None, help="this office's Churn Notice tiers, Non-BYOD,BYOD (3-3,4-3)")
    ap.add_argument("--check", action="store_true", help="compare the 0-30 day churn with Smart Circle's view")
    ap.add_argument("--sara-files", default=None, metavar="FOLDER",
                    help="the SaraPlus week board too, off the sara_lines_<day>.csv files here")
    ap.add_argument("--from-file", default=None, metavar="CSV", help="a saved export; nothing is pulled")
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD")
    ap.add_argument("--out", default=None, metavar="FOLDER")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    out = Path(a.out) if a.out else R.REPO_ROOT / "output" / "nds_office" / slug(a.owner)
    tiers = parse_tiers(a.tiers)
    made, bad = build(a.owner, today, out, path=Path(a.from_file) if a.from_file else None,
                      owners=[o.strip() for o in a.owners.split(";") if o.strip()], tiers=tiers,
                      with_check=a.check, sara_files=Path(a.sara_files) if a.sara_files else None)
    for p in made:
        print("[office] made %s" % p)
    for b in bad:
        print("[office] NOT RIGHT: %s" % b)
    print("[office] %d picture(s), nothing sent" % len(made))
    print("=== done ===", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError) as stop:
        # a login that isn't saved, an owner the export doesn't have, a Tableau that is down: said once, in words
        print("[office] STOPPED: %s" % stop, flush=True)
        sys.exit(1)
