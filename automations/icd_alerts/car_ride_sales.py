"""The car rides picture that follows Carlos's AT&T sales text.

Carlos 2026-12-23: "recreate this car ride screenshot. On the far right, add in
the sales, and every time someone is on the board, highlight them green. The far
right should just have the total of sales from that car ride. Whenever someone
makes a sale and you send out that text that shows how many sales the office is
at, also send out right after that a screenshot with an updated car ride and how
many sales the car ride is at. Send it on the New A Players text chain and the
AT&T B2B leaders text chain."

Source: the car-ride box on the Vantura master's 'Stations' tab (Territory
Leader + Rep #1..#n), found by label (shared.vantura_stations), read with its
cell colours so the picture looks like the sheet. A person with a sale today
turns green; the new 'Sales' column is the car ride's units today, counted the
way the text's TOTALS counts them (Air + new lines, no upgrades). SaraPlus
names meet car-ride names the way the NDS Sales Board fill matches them
(vantura_nds_sara.run.board_key: aliases, legal names, sold-under swaps).

Fail-soft: any problem = no picture, the sales text still goes.

    python -m automations.icd_alerts.car_ride_sales            # draw from a sample, print the path
    python -m automations.icd_alerts.car_ride_sales --now      # today's real sales, dry run
    python -m automations.icd_alerts.car_ride_sales --now --send   # ...and text it (Lucy 1)
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

OFFICE_KEYS = frozenset({"carlos-b2batt"})
# Only these chats get the picture (both already get the sales text).
GROUPS = ("new a players", "att b2b leaders")

TAB = "Stations"
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "car_ride_sales"

GREEN = (147, 196, 125)          # Sheets "light green 1"
HEADER_BG = (207, 226, 243)      # the box's own header blue
TITLE_BG = (17, 85, 204)
GRID = (60, 60, 60)
WHITE = (255, 255, 255)


def wanted(key: str, group: str) -> bool:
    g = " ".join(str(group or "").lower().split())
    return key in OFFICE_KEYS and any(n in g for n in GROUPS)


# ----------------------------------------------------------------- read --
def _rgb(fmt: Dict) -> Optional[Tuple[int, int, int]]:
    c = ((fmt or {}).get("effectiveFormat") or {}).get("backgroundColor") or {}
    if not c:
        return None
    rgb = tuple(int(round(float(c.get(k, 0) or 0) * 255)) for k in ("red", "green", "blue"))
    return None if rgb == (255, 255, 255) else rgb


def box_from_grid(cells: List[List[Tuple[str, Optional[tuple]]]]):
    """(header labels, rides) off [[(text, bg)]]; rides = [[(name, bg)]] with
    the leader first, empty rides left out. Same box ride_grid reads."""
    from automations.shared import vantura_stations as ST
    values = [[t for t, _bg in row] for row in cells]
    span = ST.ride_box_span(values)
    if not span:
        return [], []
    i, k = span
    hdr = values[i]
    cols = [next(c for c, h in enumerate(hdr) if ST._LEADER.search(h))]
    cols += [c for c, h in enumerate(hdr) if ST._RIDER.search(h)]
    labels = [hdr[c].strip() for c in cols]
    rides = []
    for row in cells[i + 1:k]:
        ride = [((row[c][0] if c < len(row) else "").strip(),
                 row[c][1] if c < len(row) else None) for c in cols]
        if any(n for n, _ in ride):
            rides.append(ride)
    # A Rep # column nobody is in today is left out (Carlos 2026-12-23: "dont
    # include rep 3 column because its all empty"). The leader always stays.
    keep = [0] + [c for c in range(1, len(labels)) if any(r[c][0] for r in rides)]
    return [labels[c] for c in keep], [[r[c] for c in keep] for r in rides]


def read_box(log=print):
    """(labels, rides) off the live tab: ONE read, values and colours."""
    from automations.icd_alerts import vantura_teams as VT
    from automations.recruiting_report.fill import _retry, open_by_key
    from automations.shared import vantura_stations as ST
    sh = open_by_key(VT.SHEET_ID)
    meta = _retry(lambda: sh.fetch_sheet_metadata(params={
        "includeGridData": "true",
        "ranges": "'%s'!%s" % (TAB, ST.READ_RANGE),
        "fields": "sheets.data.rowData.values(formattedValue,effectiveFormat.backgroundColor)",
    }))
    rows = (((meta.get("sheets") or [{}])[0].get("data") or [{}])[0].get("rowData")) or []
    cells = [[(str(v.get("formattedValue", "") or ""), _rgb(v))
              for v in (r.get("values") or [])] for r in rows]
    return box_from_grid(cells)


# ---------------------------------------------------------------- count --
def units_by_login(sales: Dict) -> Dict[str, int]:
    """{SaraPlus login: Air + NL} -- what the text's TOTALS counts (NDS)."""
    out = {}
    for rep, m in (sales or {}).items():
        m = m or {}
        n = int(m.get("Air", 0) or 0) + int(m.get("NL", 0) or 0)
        if n > 0:
            out[rep] = n
    return out


def tally(rides, sales: Dict, day: dt.date) -> Tuple[Dict[str, int], List[int]]:
    """({car-ride name: units today}, [units per ride]). A login nobody in the
    car rides matches counts nowhere here (it is still in the text)."""
    from automations.vantura_nds_sara import run as NS
    from automations.vantura_slack_sales import run as R
    names = {R._norm(n): n for ride in rides for n, _ in ride if n}
    per: Dict[str, int] = {}
    for login, n in units_by_login(sales).items():
        key = NS.board_key(login, {k: 0 for k in names}, day)
        if key:
            per[names[key]] = per.get(names[key], 0) + n
    totals = [sum(per.get(n, 0) for n, _ in ride if n) for ride in rides]
    return per, totals


# ----------------------------------------------------------------- draw --
def render(labels: Sequence[str], rides, per: Dict[str, int], totals: Sequence[int],
           day: dt.date, out: Path, now: Optional[dt.datetime] = None) -> Path:
    from PIL import Image, ImageDraw
    from automations.total_knocks.render import _font
    now = now or dt.datetime.now()
    f_cell, f_head, f_title = _font(30, True), _font(30, True), _font(34, True)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def tw(text, font):
        return int(probe.textlength(text, font=font))

    heads = list(labels) + ["Sales"]
    widths = []
    for c, h in enumerate(heads):
        if c < len(labels):
            texts = [h] + [r[c][0] for r in rides]
        else:
            texts = [h] + [str(t) for t in totals]
        widths.append(max(tw(t, f_cell) for t in texts) + 60)
    widths[-1] = max(widths[-1], 150)
    row_h, title_h, pad = 58, 66, 2
    w = sum(widths) + pad * 2
    h = title_h + row_h * (len(rides) + 1) + pad * 2
    img = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(img)

    title = "CAR RIDES - %s %d/%d" % (day.strftime("%a"), day.month, day.day)
    d.rectangle([0, 0, w, title_h], fill=TITLE_BG)
    d.text(((w - tw(title, f_title)) // 2, (title_h - 34) // 2 - 2), title,
           font=f_title, fill=WHITE)
    stamp = "as of %s" % now.strftime("%-I:%M %p").lower()
    f_small = _font(20, False)
    d.text((w - tw(stamp, f_small) - 14, title_h - 28), stamp, font=f_small, fill=WHITE)

    def cell(x, y, cw, text, font, bg, bold_line=False):
        d.rectangle([x, y, x + cw, y + row_h], fill=bg, outline=GRID, width=2)
        d.text((x + (cw - tw(text, font)) // 2, y + (row_h - 30) // 2 - 2), text,
               font=font, fill=(0, 0, 0))

    y = title_h + pad
    x = pad
    for c, hd in enumerate(heads):
        cell(x, y, widths[c], hd, f_head, HEADER_BG)
        x += widths[c]
    for ride, total in zip(rides, totals):
        y += row_h
        x = pad
        for c, (name, bg) in enumerate(ride):
            fill = GREEN if name and per.get(name) else (bg or WHITE)
            cell(x, y, widths[c], name, f_cell, fill)
            x += widths[c]
        cell(x, y, widths[-1], str(total), f_cell, GREEN if total else WHITE)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def picture_for(key: str, day: dt.date, sales: Dict, log=print) -> Optional[Path]:
    """The car rides PNG for this sale's text, or None. Never raises."""
    if key not in OFFICE_KEYS:
        return None
    try:
        labels, rides = read_box(log=log)
        if not rides:
            log("%-10s car rides picture skipped: no car rides on %s" % (key, TAB))
            return None
        per, totals = tally(rides, sales, day)
        now = dt.datetime.now()
        out = OUT_DIR / day.isoformat() / ("car_rides_%s.png" % now.strftime("%H%M%S"))
        render(labels, rides, per, totals, day, out, now)
        log("%-10s car rides picture: %d ride(s), %d unit(s) in cars, %d green -> %s"
            % (key, len(rides), sum(totals), len(per), out.name))
        return out
    except Exception as e:  # noqa: BLE001 -- the picture, never the text
        log("%-10s car rides picture skipped: %s: %s" % (key, type(e).__name__, str(e)[:160]))
        return None


def todays_sales(key: str, day: dt.date) -> Dict:
    """The day's sales the last text showed (the relay row's high-water)."""
    from automations.icd_alerts import post as P
    from automations.icd_alerts import offices as O
    tab = P._relay_tab()
    for _rownum, row in P._rows_for(day, tab):
        if (row[P.COL_OFFICE] or "").strip().lower() != key:
            continue
        sales = P._loads(row[P.COL_SALES] if len(row) > P.COL_SALES else "") or {}
        last = P._loads(row[P.COL_LAST_POSTED_SALES]
                        if len(row) > P.COL_LAST_POSTED_SALES else "")
        return P.decide_sales(sales, last, O.get(key).campaign)[1]
    return {}


def send_now(key: str = "carlos-b2batt", *, send: bool = False, log=print) -> int:
    """One picture off today's real sales to the chats the sales text goes to,
    right now (a person asked; `rerun car_ride_sales` on Lucy 1)."""
    from automations.b2b_dispositions import text_post as tp
    from automations.icd_alerts import post as P
    day = dt.date.today()
    sales = todays_sales(key, day)
    log("%s: %d login(s) with sales today" % (key, len(units_by_login(sales))))
    png = picture_for(key, day, sales, log=log)
    if not png:
        return 1
    groups = [t for t in (P.approved_texts(P._relay_tab().spreadsheet).get(key) or [])
              if wanted(key, t.get("channel_name") or "")]
    if not groups:
        log("no NEW A Players / ATT B2B Leaders text group approved for %s" % key)
        return 1
    for t in groups:
        g = t.get("channel_name") or ""
        res = tp.send_to_group(g, "", [png], dry_run=not send, dest=t, sale_post=True)
        log("car rides picture -> %r%s (%s)" % (g, "" if send else "  (dry run)",
                                                res.get("resolved_name")))
    return 0


if __name__ == "__main__":
    import sys
    day = dt.date.today()
    if "--now" in sys.argv:
        sys.exit(send_now(send="--send" in sys.argv))
    if "--live" in sys.argv:
        labels, rides = read_box()
    else:
        labels = ["Territory Leader", "Rep #1", "Rep #2", "Rep #3"]
        Y = (255, 229, 153)
        rides = [[("Cinthya Reyes", None), ("Anairt Triana", None),
                  ("Stacy Larissa Perez", None), ("Rowan Hope Valimont", Y)],
                 [("Nathaly Benitez", None), ("Stefany Zaldivar", None), ("", None), ("", None)],
                 [("Annett Michell Climaco", None), ("Tacey Lynn Smith", Y), ("", None), ("", None)]]
    per = {rides[0][1][0]: 2, rides[1][0][0]: 3} if len(rides) > 1 else {}
    totals = [sum(per.get(n, 0) for n, _ in r if n) for r in rides]
    print(render(labels, rides, per, totals, day,
                 OUT_DIR / "sample" / "car_rides_sample.png"))
