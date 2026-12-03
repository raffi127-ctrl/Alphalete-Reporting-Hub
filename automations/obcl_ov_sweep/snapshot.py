"""The hourly OBCL picture for the ORIENTATION CREW group (Megan 2026-09-21).

After a live pass: draw this week's chart as a PNG and, ONLY IF something on it
changed since the last picture sent, queue it for the mini_control poller to
text to "ORIENTATION CREW - Real". "A change MUST have happened" — so the
comparison is on what the picture shows (every cell value + colour), and the
very first pass only records a baseline.

Who's in it: this week's chart, people with a Final Status of at least
"Showed Up To CR" (anything filled that isn't quit / no-show / etc.). It used to
need a Location too; that dropped an Owner-submitted rep (11/30).

Why the poller sends it and not this process: macOS grants "control Messages"
per responsible process. The Lucy 3 poller holds that grant; this job runs
from a launchd bash wrapper, which does not — sending from here would block on
a consent dialog nobody clicks (reference: Messages grant is per identity).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import List, Optional

from automations.obcl_ov_sweep import config, sweep
from automations.shared import obcl_charts as oc

GROUP = "ORIENTATION CREW - Real"


def destination(office_key: str = "") -> tuple:
    """(kind, where) for this office's OBCL update: the office's own answer.

    Megan, 2026-11-22: the channel "will need to be asked on the enrollment
    form", and "they also need an option here to send to a text group".

    Both destinations were Alphalete's and hardcoded -- this module's GROUP
    is an iMessage group name, and Raf's outstanding ask is a Slack thread
    instead. Neither was ever a per-office answer, so there was nothing an
    office could say.

    kind is "slack", "text" or "" -- and "" means NOT YET, which is a real
    answer and the default. An office that has not chosen gets nothing sent
    anywhere rather than landing in somebody else's group, which is what a
    fallback to GROUP would do.

    Alphalete itself keeps GROUP: it answered this before the form existed,
    by being the office the group was made for. Passing no key returns it,
    so every caller that has not been taught about offices behaves exactly
    as it did.
    """
    key = str(office_key or "").strip().lower()
    if not key:
        return ("text", GROUP)
    try:
        from automations.eco_onboarding import settings as ES
        from automations.icd_onboarding import office_steps as OS
        row = {}
        for r in OS._rows():
            if str(r.get(OS.COL_OFFICE, "")).strip().lower() == key:
                row = r
                break
        to = str(row.get(ES.COL_OBCL_TO, "") or "").strip()
        if to == ES.OBCL_SLACK:
            said = str(row.get(ES.COL_OBCL_CHANNEL, "") or "").strip()
            from automations.shared.onboarding_ui import normalize_channel_id
            return ("slack", normalize_channel_id(said)[0]) if said else ("", "")
        if to == ES.OBCL_TEXT:
            said = str(row.get(ES.COL_OBCL_GROUP, "") or "").strip()
            return ("text", said) if said else ("", "")
    except Exception:      # noqa: BLE001 -- unreadable is not somebody else's group
        return ("", "")
    return ("", "")
ROOT = Path(__file__).resolve().parents[2]
SHOT_DIR = ROOT / "output" / "obcl_ov_sweep" / "shots"
STATE = ROOT / "output" / "obcl_ov_sweep" / "last_shot_state.json"

# The AT&T picture -- unchanged since September, Megan 2026-11-30: "at&t is
# already correct".
# OV BG STATUS ON BOTH PICTURES (Megan 2026-12-03: "we added a column for
# 'OV BG Status' that should be shown in the texts for onboarding on all
# campaigns so that we know what the hold up is" -- Kylian Williams read ready
# for Owner Submit with Sterling Passed, while OwnerVille's own check still
# said Pending). It sits right after Sterling's BG Status so the two read
# side by side.
COLUMNS = ["Start Time", "Name", "Last Name", "Classroom", "Location",
           "Final Status", "BG Status : Last Checked", "OV BG Status",
           "Digi Docs",
           "Onboarding Quizzes", "Blue Ink", "Headshot Photo", "UID Request",
           "Owner Submit"]
# TWO CAMPAIGNS ON ONE OBCL (Megan 2026-11-30). The tab carries a "Campaign"
# column (Spectrum / AT&T) and Spectrum's own OwnerVille steps, and the text
# "would only show the boxes needed for that campaign". So a Spectrum person
# is drawn with Spectrum's steps (resources/charter-onboarding-map.md) and an
# AT&T person with AT&T's -- never one table with the other campaign's boxes
# sitting empty, which reads as "behind" when it means "doesn't apply".
# "Digi Docs" here IS 4B: the OBCL merged them into one "Digi Doc / 4 B"
# column (Megan 2026-11-30), and obcl_charts answers either name to it.
SPECTRUM_COLUMNS = ["Start Time", "Name", "Last Name", "Classroom", "Location",
                    "Final Status", "BG Status : Last Checked",
                    "OV BG Status", "Digi Docs",
                    "Blue Ink", "Headshot Photo", "ID Uploaded",
                    "BG Report Uploaded", "Privacy Notice Signed",
                    "Phone Verify", "Email Verify", "Charter D2D Course",
                    "Data Security Course", "Owner Submit"]
CAMPAIGNS = ("AT&T", "Spectrum")
LABELS = {"BG Status : Last Checked": "BG Status", "OV BG Status": "OV BG",
          "Onboarding Quizzes": "Quizzes", "Headshot Photo": "Headshot",
          "Digi Docs": "Digi Doc / 4B", "ID Uploaded": "ID",
          "BG Report Uploaded": "BG Report", "Privacy Notice Signed": "Privacy",
          "Phone Verify": "Phone", "Email Verify": "Email",
          "Charter D2D Course": "Charter Course",
          "Data Security Course": "Data Security"}
# The boxes start at Digi Docs on both pictures -- found by label, never a
# fixed position (a text column added before them must not become a box).
CHECKBOXES = (set(COLUMNS[COLUMNS.index("Digi Docs"):])
              | set(SPECTRUM_COLUMNS[SPECTRUM_COLUMNS.index("Digi Docs"):]))
# Everything read off the sheet: both campaigns' columns plus the picker.
READ = list(dict.fromkeys(COLUMNS + SPECTRUM_COLUMNS + ["Campaign"]))


def campaign_of(rec: dict) -> str:
    """"Spectrum" or "AT&T". A blank Campaign is AT&T -- every tab before
    2026-11-30 is AT&T-only and has no Campaign column at all."""
    v = ((rec.get("Campaign") or {}).get("v") or "").strip().lower()
    return "Spectrum" if v.startswith("spectrum") else "AT&T"


def columns_for(campaign: str) -> list:
    return SPECTRUM_COLUMNS if campaign == "Spectrum" else COLUMNS

# Final Status is a dropdown whose colours live on the CHIPS, and the Sheets
# API does not expose chip colours (it returns the option list only, and the
# cell background is plain white). So the picture carries its own palette,
# matched by eye to the OBCL's chips (Megan 2026-09-22: "missing the colors we
# need on final status"). (fill, text). Unknown status = plain white/black.
# Classroom is a dropdown chip too, so the API hands back plain white for it
# exactly as it does for Final Status. These are the chip colours sampled from
# Megan's own screenshot of the OBCL (2026-09-28), so the picture matches the
# sheet. A classroom not listed here draws plain, never a guessed colour.
#
# (chip fill, chip text). RE-SAMPLED 2026-11-30 off the live OBCL's own
# rendered grid -- the exact pixels Sheets draws, not a by-eye match -- after
# Megan: "our text should match the colors on the OBCL as well for everything
# even the classroom trainer names". Marchetti is the dark-blue chip with
# light-blue text (JD inverted), Tiffani hot pink, Raf red. Aimee and Safiya
# are the 9/28 samples (neither is on a chart now).
CLASSROOM_COLORS = {
    "aimee":     ((251, 230, 168), (0, 0, 0)),
    "al":        ((255, 207, 201), (177, 2, 2)),
    "bas":       ((255, 200, 170), (117, 56, 0)),
    "drew":      ((212, 237, 188), (17, 115, 75)),
    "jd":        ((191, 225, 246), (10, 83, 168)),
    "marchetti": ((10, 83, 168), (191, 224, 246)),
    "mj":        ((230, 207, 242), (90, 50, 134)),
    "raf":       ((227, 54, 54), (255, 255, 255)),
    "safiya":    ((85, 52, 129), (255, 255, 255)),
    "tiffani":   ((247, 26, 155), (71, 56, 33)),
    "willie":    ((17, 115, 75), (255, 255, 255)),
}

STATUS_COLORS = {
    # These two sampled off the live sheet 2026-11-30, like the classrooms.
    "showed up to cr":        ((17, 115, 75), (212, 237, 188)),
    "owner submitted":        ((196, 245, 117), (10, 12, 6)),
    "pending on ov":          ((201, 218, 233), (31, 60, 110)),
    "needs blueink":          ((17, 85, 204), (255, 255, 255)),
    "activations email sent": ((134, 72, 12), (255, 255, 255)),
    "missing id":             ((244, 204, 204), (153, 0, 0)),
    "waiting on bgc":         ((255, 229, 153), (0, 0, 0)),
    "sara+ received":         ((183, 225, 205), (0, 0, 0)),
    "roadmap?":               ((230, 230, 230), (0, 0, 0)),
}


def _start_key(s: str):
    """12:30 before 1:00 — these are all PM (digi_docs roster rule)."""
    m = re.match(r"\s*(\d{1,2}):(\d{2})", s or "")
    if not m:
        return (99, 0)
    h, mi = int(m.group(1)), int(m.group(2))
    if h < 12 and h <= 6:
        h += 12
    return (h, mi)


def this_weeks_chart(values):
    charts = oc.find_charts(values)
    if not charts:
        return None
    return max(charts, key=lambda c: (oc.chart_date(c) or dt.date.min,
                                      c["header_row"]))


def included(row_vals: dict) -> bool:
    """Anyone with a Final Status who has not quit / no-showed. Location is NOT
    required any more (Megan 2026-11-30: "i count a total of 32 for spectrum"
    -- the picture said 31, because Keiri Diaz was Owner submitted with her
    Location still blank). A blank Location is a gap on the sheet, not proof
    somebody never came."""
    fs = (row_vals.get("Final Status") or "").strip()
    return bool(fs and not sweep._gone(fs))


def collect(ws, values) -> List[dict]:
    """[{col: {"v": value, "bg": (r,g,b)}}] for each included person, sorted by
    start time. Colours are EFFECTIVE (conditional formatting included), so the
    picture matches what people see in the sheet."""
    ch = this_weeks_chart(values)
    if not ch:
        return []
    cols = ch["cols"]
    rows = []
    for r in range(ch["start_row"], ch["end_row"] + 1):
        row = values[r - 1] if r - 1 < len(values) else []
        vals = {c: (row[cols[c] - 1].strip() if c in cols
                    and cols[c] - 1 < len(row) else "") for c in READ}
        if vals.get("Name") and vals["Name"] != "Name" and included(vals):
            rows.append((r, vals))
    if not rows:
        return []
    first, last = rows[0][0], rows[-1][0]
    # As wide as the furthest column the picture reads. It was a fixed A:AF,
    # and a column pushed past AF silently lost its colour (Spectrum's steps
    # moved Owner Submit right on 2026-11-30).
    from gspread.utils import rowcol_to_a1
    right = rowcol_to_a1(last, max([32] + [cols[c] for c in READ if c in cols]))
    meta = ws.spreadsheet.fetch_sheet_metadata(params={
        "ranges": [f"'{ws.title}'!A{first}:{right}"], "includeGridData": "true",
        "fields": "sheets(data(rowData(values(effectiveFormat("
                  "backgroundColor,textFormat(foregroundColor))))))"})
    grid = meta["sheets"][0]["data"][0].get("rowData", [])
    out = []
    for r, vals in rows:
        cells = (grid[r - first].get("values", [])
                 if r - first < len(grid) else [])
        rec = {}
        for c in READ:
            bg = fg = None
            if c in cols and cols[c] - 1 < len(cells):
                ef = cells[cols[c] - 1].get("effectiveFormat") or {}
                b = ef.get("backgroundColor")
                if b:
                    bg = tuple(round(b.get(k, 0.0), 3)
                               for k in ("red", "green", "blue"))
                # The cell's TEXT colour too (Megan 2026-11-30: "our text
                # should match the colors on the OBCL as well for everything"):
                # magenta/purple names, green "Passed", green "RQ", and the
                # colour Sheets paints a checkbox in -- green ticked, red open.
                # An empty foregroundColor is Sheets' way of saying black.
                f = (ef.get("textFormat") or {}).get("foregroundColor")
                if f is not None:
                    fg = tuple(round(f.get(k, 0.0), 3)
                               for k in ("red", "green", "blue"))
            rec[c] = {"v": vals[c], "bg": bg, "fg": fg}
        out.append(rec)
    # Grouped by classroom (Megan 2026-09-28: "group them by that person"),
    # and by start time inside each group as before.
    out.sort(key=lambda x: (classroom_key(x["Classroom"]["v"]),
                            _start_key(x["Start Time"]["v"]),
                            x["Name"]["v"].lower()))
    return out


def fingerprint(recs: List[dict]) -> str:
    return hashlib.sha256(json.dumps(recs, sort_keys=True).encode()).hexdigest()


def changed(recs: List[dict]) -> Optional[bool]:
    """True/False vs the last recorded picture; None when there is no baseline
    yet (the first pass records one and sends nothing)."""
    try:
        prev = json.loads(STATE.read_text()).get("fingerprint")
    except Exception:                                       # noqa: BLE001
        return None
    return prev != fingerprint(recs)


def record(recs: List[dict]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"fingerprint": fingerprint(recs),
                                 "at": dt.datetime.now().isoformat(
                                     timespec="seconds")}))


# --- drawing ---------------------------------------------------------------

def _font(size: int, bold: bool = True):
    from PIL import ImageFont
    for p in ("/System/Library/Fonts/Supplemental/Georgia Bold.ttf" if bold
              else "/System/Library/Fonts/Supplemental/Georgia.ttf",
              "/Library/Fonts/Arial Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:                                   # noqa: BLE001
            continue
    return ImageFont.load_default()


def _rgb(bg, default=(255, 255, 255)):
    return tuple(int(round(x * 255)) for x in bg) if bg else default


def classroom_chip(name: str):
    """(fill, text) of the classroom's dropdown chip, or None when unknown."""
    return CLASSROOM_COLORS.get((name or "").strip().lower())


def classroom_fill(name: str):
    chip = classroom_chip(name)
    return chip[0] if chip else None


def classroom_key(name: str):
    """Sort key: the sheet's own order is alphabetical, and a person with no
    classroom yet goes last rather than first."""
    n = (name or "").strip()
    return (1, "") if not n else (0, n.lower())


def render(recs: List[dict], title: str, out: Path,
           columns: Optional[list] = None) -> Path:
    from PIL import Image, ImageDraw
    shown = columns or COLUMNS               # this picture's campaign
    f, fh = _font(22), _font(22)
    rh, hh, pad = 40, 64, 14
    heads = [LABELS.get(c, c) for c in shown]
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def w(t):
        return probe.textlength(t, font=f)

    widths = []
    for c, h in zip(shown, heads):
        if c in CHECKBOXES:
            widths.append(max(w(h) + 2 * pad, 90))
        else:
            widths.append(max([w(h)] + [w(r[c]["v"]) for r in recs]) + 2 * pad)
    widths = [int(x) for x in widths]
    W = sum(widths)
    H = 56 + hh + rh * len(recs)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 56], fill=(0, 0, 0))
    d.text((pad, 14), title, font=_font(26), fill="white")
    x = 0
    for c, h, cw in zip(shown, heads, widths):
        d.rectangle([x, 56, x + cw, 56 + hh], fill=(204, 204, 204),
                    outline=(120, 120, 120))
        d.text((x + cw / 2, 56 + hh / 2), h, font=fh, fill="black",
               anchor="mm")
        x += cw
    rules = []                 # y of each classroom change, drawn last
    for i, r in enumerate(recs):
        y = 56 + hh + i * rh
        x = 0
        if i and (classroom_key(r["Classroom"]["v"])
                  != classroom_key(recs[i - 1]["Classroom"]["v"])):
            rules.append(y)
        for c, cw in zip(shown, widths):
            cell = r[c]
            # EVERY colour is the sheet's own (Megan 2026-11-30: "our text
            # should match the colors on the OBCL as well for everything even
            # the classroom trainer names"): the cell's effective background
            # and text colour, conditional formatting included. Only the two
            # dropdown chips come from the palette above, because the API
            # never hands chip colours out.
            fill, ink = _rgb(cell["bg"]), _rgb(cell.get("fg"), (0, 0, 0))
            if c == "Final Status":
                fill, ink = STATUS_COLORS.get(cell["v"].strip().lower(),
                                              (fill, ink))
            elif c == "Classroom":
                chip = classroom_chip(cell["v"])
                if chip:
                    fill, ink = chip
            d.rectangle([x, y, x + cw, y + rh], fill=fill,
                        outline=(170, 170, 170))
            v = cell["v"].strip()
            is_box = c in CHECKBOXES and (not v or v.upper() in
                                          ("TRUE", "FALSE"))
            if is_box:
                ticked = v.lower() in config.TRUTHY
                s = 22
                bx, by = x + cw / 2 - s / 2, y + rh / 2 - s / 2
                if cell.get("fg") is not None and ink == fill:
                    pass        # the sheet's grey "doesn't apply": no box
                elif ticked:
                    d.rectangle([bx, by, bx + s, by + s], fill=ink)
                    d.line([bx + 5, by + 11, bx + 9, by + 16, bx + 17, by + 6],
                           fill="white", width=3)
                else:
                    d.rectangle([bx, by, bx + s, by + s], outline=ink,
                                width=2)
            else:
                # Text, in the cell's own colour -- including a word sitting
                # in a checkbox column, like UID's green "RQ".
                d.text((x + cw / 2, y + rh / 2), cell["v"], font=f,
                       fill=ink, anchor="mm")
            x += cw
    # AFTER the cells: a rule drawn inside the loop is painted over by the
    # next row's own rectangle.
    for y in rules:
        d.line([0, y, W, y], fill=(60, 60, 60), width=3)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


# --- the hourly step -------------------------------------------------------

def _is(bg, colour) -> bool:
    return bool(bg) and all(abs(bg[i] - colour[k]) < 0.01
                            for i, k in enumerate(("red", "green", "blue")))


GROUPS = ("Owner Submitted", "New Lucy Owner Submitted",
          "Waiting on BG / Still Missing Checks")


def _full(r: dict) -> str:
    from automations.digi_docs import namematch
    return namematch.norm(f"{r['Name']['v']} {r['Last Name']['v']}")


def split(recs: List[dict], lucy_new=()):
    """Three pictures (Megan 2026-09-22):
      1  Owner Submitted — every ticked box, INCLUDING the ones Lucy just did
         ("that 21 should include the 4 that Lucy did");
      2  New Lucy Owner Submitted — only the people Lucy submitted THIS pass
         (a subset of 1);
      3  everyone not submitted: waiting on BG, missing checks, or a submit
         Lucy couldn't do (those are also named on the ❌ line)."""
    from automations.digi_docs import namematch
    new = {namematch.norm(n) for n in lucy_new or ()}
    out = {g: [] for g in GROUPS}
    for r in recs:
        if r["Owner Submit"]["v"].strip().lower() in config.TRUTHY:
            out[GROUPS[0]].append(r)
            if _full(r) in new:
                out[GROUPS[1]].append(r)
        else:
            out[GROUPS[2]].append(r)
    return [(g, out[g]) for g in GROUPS]


# THE TEXT'S ORDER, AND HOW EACH CAMPAIGN IS WRITTEN IN IT (Megan 2026-11-30,
# her exact copy: "✅ 11/20 owner submitted For Spectrum / ✅ 5/20 owner
# submitted For At&t"). Spectrum first.
TEXT_ORDER = ("Spectrum", "AT&T")
TEXT_NAME = {"Spectrum": "Spectrum", "AT&T": "At&t"}
BOTH = "both"


def _stack(parts: list, out: Path) -> Path:
    """One PNG out of several, top to bottom, with a white gap -- so a line of
    the text that covers both campaigns is ONE picture, while each campaign's
    table keeps its own boxes."""
    from PIL import Image
    ims = [Image.open(p).convert("RGB") for p in parts]
    gap = 24
    W = max(i.width for i in ims)
    H = sum(i.height for i in ims) + gap * (len(ims) - 1)
    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    y = 0
    for im in ims:
        canvas.paste(im, (0, y))
        y += im.height + gap
    canvas.save(out)
    for p in parts:
        if Path(p) != Path(out):
            try:
                Path(p).unlink()
            except Exception:                               # noqa: BLE001
                pass
    return out


def draw_set(recs: List[dict], week: str, stamp: str, clock: str,
             lucy_new=()) -> list:
    """ONE PICTURE PER LINE OF THE TEXT (Megan 2026-11-30: "it should then have
    4 images (1 for each outline)"):
      1  Owner Submitted — Spectrum
      2  Owner Submitted — AT&T
      3  New Lucy Owner Submitted — both campaigns, stacked
      4  Waiting on BG / Still Missing Checks — both campaigns, stacked
    Each campaign's table is drawn with ITS campaign's boxes only; a stacked
    picture is the two tables one above the other. Returns
    [(group, campaign or BOTH, count, png)]. An empty one is skipped, never
    drawn as a blank picture."""
    groups = dict(split(recs, lucy_new))
    made, i = [], 0

    def table(rows, g, camp, out):
        return render(rows, f"{g} — {camp} ({len(rows)})  ·  New Starts "
                            f"{week}  ·  {clock}", out,
                      columns=columns_for(camp))

    g0 = GROUPS[0]
    for camp in TEXT_ORDER:
        mine = [r for r in groups[g0] if campaign_of(r) == camp]
        if mine:
            i += 1
            made.append((g0, camp, len(mine),
                         table(mine, g0, camp,
                               SHOT_DIR / f"obcl_{stamp}_{i}.png")))
    for g in GROUPS[1:]:
        parts, n = [], 0
        for camp in TEXT_ORDER:
            mine = [r for r in groups[g] if campaign_of(r) == camp]
            if mine:
                n += len(mine)
                parts.append(table(mine, g, camp, SHOT_DIR /
                                   f"obcl_{stamp}_{i + 1}_{camp[:4]}.png"))
        if parts:
            i += 1
            out = SHOT_DIR / f"obcl_{stamp}_{i}.png"
            made.append((g, BOTH, n, _stack(parts, out) if len(parts) > 1
                         else Path(parts[0]).rename(out)))
    return made


def caption(made, failures=(), alerted: bool = False,
            campaigns=("AT&T",), totals=None, charter_requests: int = 0) -> str:
    """Megan 2026-11-30 — exactly this shape:
        OBCL update
        ✅ 11/20 owner submitted For Spectrum
        ✅ 5/20 owner submitted For At&t
        ➡️ 6 New Lucy Owner Submitted          (this pass, both campaigns)
        ⚠️ 47/53 waiting on BG / still missing checks   (of everyone)
        ❌ 1 need owner submit by hand: Jane Doe
    One ✅ line per campaign on this week's chart (`campaigns`), Spectrum
    first; X/Y is submitted out of that campaign's people in the picture
    (`totals`). A week with no Spectrum class says nothing about Spectrum."""
    def n(group, camp=None):
        return sum(k for g, c, k, _ in made
                   if g == group and (camp is None or c == camp))
    totals = totals or {}
    out = ["OBCL update"]
    for c in TEXT_ORDER:
        if c in campaigns:
            done = n(GROUPS[0], c)
            of = totals.get(c)
            out.append(f"✅ {done}/{of if of is not None else done} owner "
                       f"submitted For {TEXT_NAME[c]}")
    # The ⚠️ line carries a total too (Megan 2026-11-30: "⚠️ 47/53 waiting on
    # BG / still missing checks ... so it shows a total"): out of EVERYONE in
    # the pictures, both campaigns.
    everyone = (sum(totals.values()) if totals
                else n(GROUPS[0]) + n(GROUPS[2]))
    out += [f"➡️ {n(GROUPS[1])} New Lucy Owner Submitted",
            f"⚠️ {n(GROUPS[2])}/{everyone} waiting on BG / still missing "
            f"checks"]
    # CHARTER'S SEND-BACKS (Megan 2026-12-02: "it should add like '4 reps have
    # update requests from Charter'"): the red "Charter: ..." Final Statuses in
    # the pictures. Said only when there is one.
    if charter_requests:
        out.append(f"🔴 {charter_requests} "
                   + ("rep has an update request" if charter_requests == 1
                      else "reps have update requests") + " from Charter")
    # SHORT (Megan 2026-09-22: "this text is way too long"): count + names only.
    # The reason lives in the alerts channel post, not here.
    if failures:
        who = ", ".join(n for n, _ in failures)
        tail = " (Eve & Megan notified)" if alerted else ""
        out.append(f"❌ {len(failures)} need owner submit by hand: {who}{tail}")
    return "\n".join(out)


def charter_requests(recs: List[dict]) -> int:
    """How many people in the pictures carry Charter's send-back note."""
    pre = config.SENT_BACK_PREFIX.strip().lower()
    return sum(1 for r in recs
               if ((r.get("Final Status") or {}).get("v") or "").strip()
               .lower().startswith(pre))


def after_pass(ws, values, *, live: bool, text: bool, failures=(),
               lucy_new=(), alerted: bool = False) -> str:
    """Called by run.py after a pass. Returns a one-line outcome for the log."""
    recs = collect(ws, values)
    if not recs:
        return "picture: nobody on this week's chart qualifies — nothing drawn"
    now = dt.datetime.now()
    stamp = now.strftime("%Y-%m-%d_%H%M")
    clock = f"{now.hour % 12 or 12}:{now.minute:02d} {'PM' if now.hour >= 12 else 'AM'}"
    ch = this_weeks_chart(values)
    made = draw_set(recs, ch.get("date_text") or ws.title, stamp, clock,
                    lucy_new)
    names = " ".join(m[-1].name for m in made)
    if made:  # the caption travels with the pictures, next to the first one
        present = {campaign_of(r) for r in recs}
        totals = {c: sum(1 for r in recs if campaign_of(r) == c)
                  for c in CAMPAIGNS}
        made[0][-1].with_suffix(".txt").write_text(
            caption(made, failures, alerted,
                    campaigns=[c for c in CAMPAIGNS if c in present],
                    totals=totals,
                    charter_requests=charter_requests(recs)))
    # A failed submit is part of what changed: fold it into the fingerprint,
    # so a NEW failure sends and the same one repeating next hour doesn't.
    recs = recs + [{"_submit_failures": sorted(failures)}] if failures else recs
    ch_ = changed(recs)
    if not (live and text):
        return f"pictures: {names} — not texting (dry)"
    if ch_ is None:
        record(recs)
        return f"pictures: {names} — first pass, baseline recorded, not sent"
    if not ch_:
        return f"pictures: {names} — nothing changed since last send, not sent"
    from automations.day_orchestrator import mini_control as mc
    from automations.day_orchestrator.registry import this_machine
    mc.enqueue("text_obcl", names, by="obcl_ov_sweep",
               machine=this_machine(), auto=True)
    record(recs)
    return f"pictures: {names} — CHANGED, queued text_obcl to {GROUP!r}"


def send(png_names, *, dry_run: bool = True, office_key: str = "") -> dict:
    """Called BY THE POLLER: one message, the caption then every picture.
    Idempotent via a .sent marker next to the FIRST picture.

    WHERE IT GOES IS THE OFFICE'S ANSWER (Megan, 2026-11-22). Raf's
    outstanding ask is this post in a Slack thread rather than iMessage, and
    an office may want either -- so the enrolment form asks, and this reads
    it. Passing no key is Alphalete, which keeps the iMessage group it has
    always used.

    AN OFFICE THAT HAS NOT ANSWERED GETS NOTHING SENT. Falling back to the
    group would put one office's board in another office's iMessage.
    """
    from automations.b2b_dispositions import text_post as tp
    # Accept one space-joined string OR a list whose items may themselves be
    # space-joined (2026-09-22: a quoted queue arg arrived as ONE name).
    if isinstance(png_names, str):
        png_names = [png_names]
    png_names = [n for item in png_names for n in str(item).split()]
    pngs = [SHOT_DIR / n for n in png_names]
    missing = [str(p) for p in pngs if not p.exists()]
    if missing or not pngs:
        raise FileNotFoundError(f"no picture(s) {missing or png_names}")
    marker = pngs[0].with_suffix(".sent")
    if marker.exists() and not dry_run:
        return {"skipped": marker.read_text().strip(), "ok": True}
    cap = pngs[0].with_suffix(".txt")
    text = cap.read_text().strip() if cap.exists() else "OBCL update"
    kind, where = destination(office_key)
    if not kind:
        return {"ok": False, "not_sent": "no OBCL update destination for %r "
                                         "— it is asked on the enrolment form"
                                         % (office_key or "(no office)")}
    if kind == "slack":
        res = _to_slack(where, text, pngs, dry_run=dry_run)
    else:
        res = tp.send_to_group(where, text, pngs, dry_run=dry_run)
    if res.get("ok") and not dry_run:
        marker.write_text(dt.datetime.now().isoformat(timespec="seconds"))
    return res


def _to_slack(channel_id: str, text: str, pngs, *, dry_run: bool) -> dict:
    """The same post, in a Slack channel. Raf's ask: a thread people can
    reply in, rather than a text nobody can search.

    ONE PARENT, THE PICTURES UNDER IT -- the house shape for a board post
    (parent = title/image only, detail in the thread). The caption rides the
    first image so the post is never a bare picture with no date on it.
    """
    from automations.shared import slack_metrics_post as SP

    if dry_run:
        return {"ok": True, "dry_run": True, "resolved_name": channel_id,
                "participants": "slack",
                "would_post": [p.name for p in pngs]}
    first = SP.post_reply_with_image(
        pngs[0], comment=text, channel_id=channel_id, top_level=True,
        file_name=pngs[0].name, wait_visible=True)
    thread_ts = first.get("ts") or first.get("thread_ts")
    for extra in pngs[1:]:
        SP.post_reply_with_image(
            extra, comment="", channel_id=channel_id, thread_ts=thread_ts,
            file_name=extra.name, wait_visible=True)
    return {"ok": bool(first.get("ok", True)), "resolved_name": channel_id,
            "participants": "slack", "ts": thread_ts}
