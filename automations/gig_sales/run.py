"""Gig Sales -- which internet speed each rep sold, by day (Raf, Loom 2026-12-24).

"a very very simple sales board ... Monday and then 300, 500, 1000 ... the rep
name, and whatever they sold that day for new internet on AT&T ... through
Saturday ... it can reset every week, or every Tuesday ... we only have to put
the names of the people that sell internet ... post it here [#alphalete-sales]
as another report with the picture."

Board:  'Alphalete SALES BOARD 2025' -> tab 'Gig Sales' (Raf made the tab and
        the layout: day on row 1, speeds on row 2, one rep per row).
Source: SaraPlus (Raf's login) -> Sales Order History, all reps -> the
        'Raf All Orders' tab rc_contact_sync_raf.pull_raf fills at 5 AM CT on
        Lucy 1 -> Order Type = New, 'Internet Package', by Order Date.

What counts: every new AT&T internet order the day it was sold, canceled later
or not. 5 GIG goes in the 1000 column. Internet Air has no speed, so it is out.
A sale moved 100% on the
'ATT Sales Transfers' form goes to the rep who got it, like on the Sales Board.
Carlos's reps under Raf's code are out, same rule as the Sales Board.
Before Monday, WEEK TOTAL is each rep's week by speed (Raf 2026-12-24: "how
much they've sold that week of each speed").

The week is the one holding YESTERDAY, so Monday still shows the finished week
and Tuesday starts the new one. Sunday sales are not on it (Raf: "through
Saturday").

  python -m automations.gig_sales.run                       # dry run: prints
  python -m automations.gig_sales.run --sheet ID --write    # fill + picture
  python -m automations.gig_sales.run --write --post        # ... and post it

--write needs --sheet or --live-sheet; nothing is ever written by default.

LIVE since 2026-12-25 (Raf OK'd the sample 12/24): every day on Lucy 6, right
after the Alphalete Production post, com.alphalete.gig-sales. Every run rebuilds
the whole week, so yesterday and the days before are re-checked each morning
(late orders, transfers). LIVE = False switches it off. Check it on a machine
without writing or posting: `lucy rerun gig_sales --dry-run --machine "Lucy 6"`.
Python 3.9-safe, Mac and Windows.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import io
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from automations.alphalete_sales_board import config as SB

LIVE = True                            # Raf approved the sample 2026-12-24
REPORT_ID = "gig_sales"
TAB = "Gig Sales"
SLACK_CHANNEL = "C068PH3RFSM"          # #alphalete-sales
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "gig_sales"

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
WEEK = len(DAYS)                       # key of the WEEK TOTAL block
BLOCKS = ((WEEK, "WEEK TOTAL"),) + tuple(enumerate(DAYS))   # left to right (Eve)
SPEEDS = (300, 500, 1000)
HEADS = ("300 MBPS", "500 MBPS", "1000 MBPS")
STATE_PATH = Path.home() / ".config" / "recruiting-report" / "gig_sales_posted.json"
FIRST_BLOCK_COL = 2                    # 0-based: col C
NCOLS = FIRST_BLOCK_COL + len(BLOCKS) * len(SPEEDS)

Counts = Dict[Tuple[int, int], int]    # {(weekday, speed): sold}


def today_ct() -> dt.date:
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Chicago")).date()
    except Exception:  # noqa: BLE001
        return dt.date.today()


def week_start(today: dt.date) -> dt.date:
    """Monday of the week holding yesterday."""
    y = today - dt.timedelta(days=1)
    return y - dt.timedelta(days=y.weekday())


def speed(package: str) -> Optional[int]:
    """300 / 500 / 1000 off 'Internet 1000 (Fiber 1 GIG)'; None = not one."""
    m = re.match(r"\s*internet\s+(\d+)", package or "", re.I)
    if not m:
        return None
    n = int(m.group(1))
    if n >= 1000:
        return 1000
    return n if n in SPEEDS else None


def tally(rows: List[Dict[str, str]], monday: dt.date, is_guest=lambda n: False,
          log=print) -> Dict[str, Counts]:
    """{SaraPlus rep: counts} for Monday..Saturday."""
    out: Dict[str, Counts] = {}
    skipped: Dict[str, int] = {}
    for r in rows:
        try:
            day = dt.datetime.strptime(r["Order Date"].split()[0], "%m/%d/%Y").date()
        except (ValueError, IndexError):
            log("unreadable Order Date %r -- left out" % r["Order Date"])
            continue
        off = (day - monday).days
        pkg = (r["Internet Package"] or "").strip()
        if not 0 <= off < len(DAYS) or not pkg:
            continue
        if r["Order Type"].strip().lower() != "new":
            continue
        rep = " ".join((r["User Name"] or "").split())
        sp = speed(pkg)
        if sp is None or is_guest(rep):
            why = "another office's rep" if sp else pkg
            skipped[why] = skipped.get(why, 0) + 1
            continue
        c = out.setdefault(rep.upper(), {})
        c[(off, sp)] = c.get((off, sp), 0) + 1
    for why, n in sorted(skipped.items()):
        log("not on the board: %d x %s" % (n, why))
    return out


def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def apply_transfers(rows: List[Dict[str, str]], form: List[List[str]],
                    log=print) -> int:
    """Put each 100%-transferred new internet under the rep who received it.
    The order is found by its order number, else the customer's phone, and must
    be under the rep the form names; a split stays with the seller."""
    from automations.rep_sales_fill.board import _norm_name
    heads = [" ".join(h.replace("\ufeff", " ").split()).lower() for h in form[0]]

    def col(start):
        return next(i for i, h in enumerate(heads) if h.startswith(start))

    to, frm, prod, phone, spm, kind = (col(h) for h in (
        "your name", "name that the sale", "type of product", "cx's number",
        "spm #", "is this sales transfer"))
    moved = 0
    for f in form[1:]:
        f = f + [""] * (len(heads) - len(f))
        if "att - new internet" not in f[prod].lower() or "100%" not in f[kind]:
            continue
        if not f[to].strip():
            continue
        for r in rows:
            if speed(r["Internet Package"]) is None \
                    or r["Order Type"].strip().lower() != "new" \
                    or _norm_name(r["User Name"]) != _norm_name(f[frm]):
                continue
            order, ph = _digits(r.get("Internet Order #")), _digits(r.get("Phone"))[-10:]
            if (order and order == _digits(f[spm])) or \
                    (len(ph) == 10 and ph == _digits(f[phone])[-10:]):
                log("transfer: %s -> %s (%s)" % (f[frm].strip(), f[to].strip(),
                                                 r["Order Date"].split()[0]))
                r["User Name"] = f[to].strip()
                moved += 1
                break
    return moved


def display_names(sara: List[str], board: List[str]) -> Dict[str, str]:
    """The Sales Board's spelling on an exact match, else title case."""
    from automations.rep_sales_fill.board import _norm_name
    from automations.shared.name_case import titlecase_name
    known = {_norm_name(b): re.sub(r"\s*\([^)]*\)\s*$", "", b).strip()
             for b in board}
    out = {}
    for s in sara:
        name = SB.NAME_MAP.get(s, s)
        out[s] = known.get(_norm_name(name)) or titlecase_name(name)
    return out


def grid(counts: Dict[str, Counts]) -> List[List]:
    """Everything on the tab: 2 header rows, reps (most sold first), TOTAL."""
    top, sub = ["Rep Name", "Total"], ["", ""]
    for _k, head in BLOCKS:
        top += [head, "", ""]
        sub += list(HEADS)
    cells = [(k, s) for k, _head in BLOCKS for s in SPEEDS]
    sold = {name: sum(c.values()) for name, c in counts.items()}
    counts = {name: {**c, **{(WEEK, s): n for s in SPEEDS
                             for n in [sum(c.get((d, s), 0) for d in range(WEEK))]
                             if n}}
              for name, c in counts.items()}

    def rank(item):
        name, c = item
        return (-sold[name], -c.get((WEEK, 1000), 0), name.lower())

    body = [[name, sold[name]] + [c.get(k, "") for k in cells]
            for name, c in sorted(counts.items(), key=rank)]
    total = ["TOTAL", sum(r[1] for r in body)] + [
        sum(c.get(k, 0) for c in counts.values()) or "" for k in cells]
    return [top, sub] + body + [total]


# ---- sheet ------------------------------------------------------------------

def _rgb(h: str) -> Dict[str, float]:
    return dict(zip(("red", "green", "blue"),
                    (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))))


BLUE, GREY, WHITE = "2E5496", "D9D9D9", "FFFFFF"
WEEK_HEAD = "000000"                   # WEEK TOTAL stands apart from the days (Eve)
BAND = "F3F3F3"                        # every other rep row (Eve)
SPEED_HEAD = {300: "F4B183", 500: "FFD966", 1000: "A9D18E"}
SPEED_CELL = {300: "FBE5D6", 500: "FFF2CC", 1000: "C6E0B4"}


def format_requests(sheet_id: int, g: List[List], old_rows: int) -> List[dict]:
    last = len(g)

    def rng(r0, r1, c0, c1):
        return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1,
                "startColumnIndex": c0, "endColumnIndex": c1}

    def paint(r, bg, fg="000000", bold=False, size=11, align="CENTER"):
        return {"repeatCell": {"range": r, "cell": {"userEnteredFormat": {
            "backgroundColor": _rgb(bg), "horizontalAlignment": align,
            "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP",
            "textFormat": {"foregroundColor": _rgb(fg), "bold": bold,
                           "fontSize": size}}},
            "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,"
                      "verticalAlignment,wrapStrategy,textFormat)"}}

    def band(c0, c1):
        return [{"repeatCell": {
            "range": rng(r, r + 1, c0, c1),
            "cell": {"userEnteredFormat": {"backgroundColor": _rgb(BAND)}},
            "fields": "userEnteredFormat.backgroundColor"}}
            for r in range(3, last - 1, 2)]

    def width(c0, c1, px):
        return {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                      "startIndex": c0, "endIndex": c1},
            "properties": {"pixelSize": px}, "fields": "pixelSize"}}

    whole = rng(0, max(old_rows, last), 0, NCOLS)
    reqs = [{"unmergeCells": {"range": whole}},
            {"repeatCell": {"range": whole, "cell": {},
                            "fields": "userEnteredFormat"}},
            paint(rng(0, 1, 0, NCOLS), BLUE, WHITE, True, 13),
            paint(rng(1, last, 0, 1), WHITE, bold=True, align="LEFT"),
            paint(rng(1, last, 1, 2), WHITE, bold=True, size=12),
            paint(rng(last - 1, last, 0, NCOLS), GREY, bold=True, size=12),
            paint(rng(0, 2, 0, 2), BLUE, WHITE, True, 13),
            width(0, 1, 190), width(1, 2, 60), width(2, NCOLS, 58)]
    reqs += band(0, 2)
    for c in (0, 1):
        reqs.append({"mergeCells": {"range": rng(0, 2, c, c + 1),
                                    "mergeType": "MERGE_ALL"}})
    for d, (key, _head) in enumerate(BLOCKS):
        c0 = FIRST_BLOCK_COL + d * 3
        fill = SPEED_HEAD if key == WEEK else SPEED_CELL
        if key == WEEK:
            reqs.append(paint(rng(0, 1, c0, c0 + 3), WEEK_HEAD, WHITE, True, 13))
        reqs.append({"mergeCells": {"range": rng(0, 1, c0, c0 + 3),
                                    "mergeType": "MERGE_ALL"}})
        for i, s in enumerate(SPEEDS):
            c = c0 + i
            reqs.append(paint(rng(1, 2, c, c + 1), SPEED_HEAD[s], bold=True, size=9))
            reqs.append(paint(rng(2, last - 1, c, c + 1), WHITE, bold=True, size=12))
            reqs += band(c, c + 1)
            for r in range(2, last - 1):
                if g[r][c] != "":
                    reqs.append(paint(rng(r, r + 1, c, c + 1), fill[s],
                                      bold=True, size=12))
    thin = {"style": "SOLID", "color": _rgb("BFBFBF")}
    thick = {"style": "SOLID_MEDIUM", "color": _rgb("000000")}
    reqs.append({"updateBorders": {"range": rng(0, last, 0, NCOLS),
                                   "innerHorizontal": thin, "innerVertical": thin}})
    for c0, c1 in [(0, 2)] + [(FIRST_BLOCK_COL + d * 3, FIRST_BLOCK_COL + d * 3 + 3)
                              for d in range(len(BLOCKS))]:
        reqs.append({"updateBorders": {"range": rng(0, last, c0, c1), "top": thick,
                                       "bottom": thick, "left": thick,
                                       "right": thick}})
    w0 = FIRST_BLOCK_COL + 3 * [k for k, _head in BLOCKS].index(WEEK)
    heavy = {"style": "SOLID_THICK", "color": _rgb("000000")}
    reqs.append({"updateBorders": {"range": rng(0, last, w0, w0 + 3), "top": heavy,
                                   "bottom": heavy, "left": heavy, "right": heavy}})
    return reqs


def write(ws, g: List[List]) -> None:
    """Replace the week on the tab (cols A:W only; it keeps no history)."""
    old = ws.row_count
    if ws.col_count < NCOLS:
        ws.add_cols(NCOLS - ws.col_count)
    pad = [[""] * NCOLS for _ in range(max(old - len(g), 0))]
    ws.spreadsheet.batch_update(
        {"requests": format_requests(ws.id, g, old)})
    ws.update(values=g + pad, range_name="A1", value_input_option="RAW")


# ---- source -----------------------------------------------------------------

def load_orders(today: dt.date) -> List[Dict[str, str]]:
    from automations.rc_contact_sync_raf import customers
    env = customers._fetch()
    if not env:
        raise SystemExit("Gig Sales: no SaraPlus pull on the control sheet")
    if str(env.get("pulled", ""))[:10] != today.isoformat():
        raise SystemExit("Gig Sales: the SaraPlus pull is from %s, not today -- "
                         "run rc_contact_sync_raf_pull on Lucy 1 first"
                         % env.get("pulled"))
    if str(env.get("start", "")) > week_start(today).isoformat():
        raise SystemExit("Gig Sales: the pull starts %s, after this week's Monday"
                         % env.get("start"))
    text = base64.b64decode(env["csv"]).decode("utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    need = ("Order Date", "Order Type", "User Name", "Internet Package")
    missing = [c for c in need if rows and c not in rows[0]]
    if missing:
        raise SystemExit("Gig Sales: SaraPlus export lost column(s) %s" % missing)
    print("SaraPlus pull %s: %d orders" % (env["pulled"], len(rows)))
    return rows


def transfer_form() -> List[List[str]]:
    from automations.alphalete_sales_board import sale_transfers as T
    from automations.recruiting_report.fill import open_by_key
    return open_by_key(T.FORM_SHEET_ID).worksheet(T.FORM_TAB).get_all_values()


def sales_board_names(day: dt.date) -> List[str]:
    """This week's roster spelling; [] (title case) when it can't be read."""
    try:
        from automations.alphalete_sales_board import fill
        return fill.board_names(fill.open_tab(day).get_all_values())
    except Exception as e:  # noqa: BLE001
        print("Sales Board names unreadable (%s) -- using SaraPlus spelling"
              % type(e).__name__)
        return []


def posted_on() -> str:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8")).get("day", "")
    except Exception:  # noqa: BLE001 -- no file yet
        return ""


def mark_posted(day: dt.date) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps({"day": day.isoformat()}), encoding="utf-8")


def _manifest(failed: List[str], note: str = "") -> None:
    """A failed live morning opens a ticket; a clean one closes it."""
    try:
        from automations.shared import run_manifest
        # Earlier passes stay quiet: the 06:15 one is the last chance.
        quiet = "%sT06:10:00" % today_ct().isoformat()
        run_manifest.write_manifest(REPORT_ID, failed=failed, kind="part",
                                    note=note[:160], dry_run=False,
                                    alert_after=quiet if failed else None)
    except Exception as e:  # noqa: BLE001
        print("(manifest not written: %s)" % type(e).__name__)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sheet", help="workbook id to write (a sandbox copy)")
    ap.add_argument("--live-sheet", action="store_true",
                    help="write the real Alphalete Sales Board")
    ap.add_argument("--write", action="store_true", help="fill the tab + picture")
    ap.add_argument("--post", action="store_true", help="post to #alphalete-sales")
    ap.add_argument("--force", action="store_true", help="post again today")
    ap.add_argument("--dry-run", action="store_true",
                    help="read everything and print; wins over every other flag")
    args = ap.parse_args(argv)
    if args.dry_run:
        args.write = args.post = args.live_sheet = False
        args.sheet = None
    if args.write and bool(args.sheet) == args.live_sheet:
        ap.error("--write needs either --sheet ID or --live-sheet")
    if args.post and not (args.write and args.live_sheet):
        ap.error("--post needs --write --live-sheet")

    if args.live_sheet and not LIVE:
        print("Gig Sales is not live yet (waiting for Raf's OK) -- nothing done")
        return 0
    if args.post and not args.force and posted_on() == today_ct().isoformat():
        print("already posted today -- nothing to do")
        return 0
    if not args.live_sheet:
        return build(args)
    try:
        rc = build(args)
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- reported, then raised
        _manifest(["gig sales"], str(e) or type(e).__name__)
        raise
    _manifest([])
    return rc


def build(args) -> int:
    from automations.total_knocks import guests
    today = today_ct()
    monday = week_start(today)
    orders = load_orders(today)
    apply_transfers(orders, transfer_form())
    counts = tally(orders, monday,
                   lambda n: bool(guests.guest_for(SB.GUEST_HOST, n)))
    names = display_names(list(counts), sales_board_names(monday) if counts else [])
    named: Dict[str, Counts] = {}
    for sara, c in counts.items():
        mine = named.setdefault(names[sara], {})
        for k, n in c.items():
            mine[k] = mine.get(k, 0) + n
    g = grid(named)
    print("week of %s: %d reps, %d internets" % (monday, len(named), g[-1][1]))
    for r in g:
        print(" | ".join(str(x) for x in r))
    if not args.write:
        print("(dry run -- nothing written)")
        return 0
    if not named:
        print("nobody sold internet yet this week -- tab left as it is")
        return 0

    from automations.pnl_office.run import _token
    from automations.recruiting_report.fill import open_by_key
    from automations.sales_boards.render import export
    book = args.sheet or SB.SPREADSHEET_ID
    ws = open_by_key(book).worksheet(TAB)
    write(ws, g)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    png = OUT_DIR / ("Gig Sales %s.png" % today.isoformat())
    export(book, ws.id, "A1:%s%d" % (chr(ord("A") + NCOLS - 1), len(g)),
           _token()).save(png)
    print("picture: %s" % png)
    if args.post:
        from automations.shared import slack_metrics_post as S
        res = S.post_reply_with_image(
            png, comment="*Gig Sales %s*" % today.strftime("%m/%d/%Y"),
            today=today, channel_id=SLACK_CHANNEL, top_level=True, mirror=False,
            file_name=png.name)
        if not res.get("ok"):
            raise SystemExit("Gig Sales: Slack did not take the picture: %r" % res)
        mark_posted(today)
        print("posted to #alphalete-sales")
    return 0


if __name__ == "__main__":
    sys.exit(main())
