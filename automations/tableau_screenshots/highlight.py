"""Highlight each owner's own row on the tracker images we send to THEM.

Rafael 2026-11-12 ("Highlighted trackers"): "When we post a tracker on these
guys' Slacks, can we also get their names highlighted on whatever tracker that
they're on?" First scoped to Lucy Eco owners; Megan 2026-11-12 widened it:
"we can do it for all 38 ICDs we post to" (Eve: "Yes!").

HOW IT WORKS (no OCR install needed — runs the same on Mac and Windows):
  1. rows_of(png)  — Tableau tables draw a grey rule under every row, so the
     row bands come straight off the pixels: a horizontal run of grey that is
     long and unbroken is a rule, a run of text is not.
  2. the image goes to Claude ONCE per tracker per day with a small red number
     drawn in the left margin of every band. Claude answers "which numbered
     band has each of these names" and quotes the text it read there.
  3. the quoted text must match the owner (letters only, or an alias) or the
     answer is thrown away. A wrong row is worse than no row.
  3b. the slices that had answers go to Claude AGAIN with red LETTER codes
     instead of numbers (no total on a board reads 'CK'). A row both passes
     name is painted; a row only one pass named is cut out alone and painted
     only if Claude reads the person's name in it (Carlos 2026-12-01).
  4. highlighted copy = the band tinted yellow (multiply, so the numbers stay
     readable), written next to the original as <name>__hl_<key>.png.

NEVER BLOCKS A POST. Any failure — no API key, Claude down, name not on the
board, ambiguous match — returns the ORIGINAL png and the post goes out exactly
as it did before this file existed. A failure costs ITS board only: boards
already read keep their highlights in every channel after it (Highlighter).

Who gets it: EVERY owner row in onboarded_trackers.json — their Slack
channel, or their email for the rows delivered by mail. Shared channels
(#alphalete-sales, org channels) never get a highlight: no one owner.

  python -m automations.tableau_screenshots.highlight <png> "Starr Rodenhurst"
      -> writes the highlighted copy, prints where. Preview tool.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

MODEL = "claude-sonnet-5"
# The model thinks before it answers unless told not to, and its thinking counts
# against this limit. It was 4000 until 2026-12-17, when the answer for one slice
# of B2B D2D Consolidated stopped in the middle of a name.
MAX_TOKENS = 16000

# LIVE since 2026-11-12: Eve saw the Starr preview ("se ve ok, roll out para
# todos!"). Set False to stop; --highlight (run.py) still forces it for a
# preview while it is off.
LIVE = True
FORCE = False            # set by run.py --highlight


# Row-rule detection. A rule is grey (not white, not black text) and long.
_GREY_MAX = 248          # lighter than this is background (Quantum/VZ rules are ~242)
_GREY_MIN = 90           # darker than this is text, not a rule
_MIN_RULE_PX = 180       # a solid grey run at least this wide is a rule
_INK = 110                # darker than this is text
_RULE_RUN = 40           # ink wider than this in one stroke is a rule
_RULE_INK = 215          # rules are drawn lighter than text
_MIN_TEXT_PX = 5         # shorter ink runs are rules / specks
_MAX_TEXT_PX = 16        # one line of text is never taller than this
_MAX_CELL_PX = 60        # two-line cells (NDS: name + [city], ~50px on the 2600px board, Megan 11/13) — taller is a title bar/logo
_EDGE = 5                # how much darker than above/below a rule is
_GAP = 3                 # off-grey pixels a rule may cross (cell borders)
_MIN_BAND_PX = 8         # rows shorter than this are double rules, not rows
_MAX_BAND_PX = 40        # taller than this is a header / chart, not a row
_MARGIN = 34             # white strip added on the left for the band numbers
_API_EDGE = 1400         # the API shrinks images to ~1568px on the long edge
_MIN_TILE_PX = 1000      # a slice is at least this tall (narrow boards)

HL_COLOR = (255, 236, 64)   # highlighter yellow
ORG_COLOR = (178, 214, 255)  # light blue: the rest of the org (Raf 11/15)

# Band labels for the LETTER pass (Carlos 2026-12-01 pm, after the orange-Total
# misread: "Tomorrow make sure the correct one is posted"). A board prints
# numbers everywhere (totals, counts, ranks), so a red band NUMBER can be mixed
# up with one, and the band-range check only catches that when the number falls
# outside the slice. A red LETTER code can't be: no total reads 'CK'. I, O and
# Q are left out because they read as 1 / 0 when small.
_CODE_ABC = "ABCDEFGHJKLMNPRSTUVWXYZ"


def band_code(n: int) -> str:
    """Band n's letter label: 1 -> A, 23 -> Z, 24 -> AA, 25 -> AB ..."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, len(_CODE_ABC))
        s = _CODE_ABC[r] + s
    return s


def norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


# --------------------------------------------------------------------------- rows
def _rules(im) -> list:
    """[(y, [(x0, x1), ...])] — every horizontal grey rule and the segments it
    spans (two tables side by side = two segments). Adjacent y's merged."""
    g = im.convert("L")
    W, H = g.size
    px = g.load()
    hits = []
    for y in range(H):
        # A rule is crossed by the dark vertical cell borders every column, so
        # a few off-grey pixels do not end it; a gap wider than _GAP does.
        # Text rows also chain grey anti-aliasing, so a run must be DENSE
        # (>= 90% grey) to count — a rule is solid, a line of text is not.
        segs = []
        start = last = -1
        n = 0

        def close():
            if start >= 0 and last - start + 1 >= _MIN_RULE_PX                     and n >= 0.9 * (last - start + 1):
                segs.append((start, last))
        up, dn = max(0, y - 2), min(H - 1, y + 3)
        for x in range(W):
            v = px[x, y]
            # A RULE is thin: darker than the pixels 2 above and 3 below (a
            # 1-2px line). Plain light-grey row shading is not, so banded
            # tables do not read as one solid block.
            if (_GREY_MIN <= v <= _GREY_MAX and v <= px[x, up] - _EDGE
                    and v <= px[x, dn] - _EDGE):
                if start < 0 or x - last > _GAP:
                    close()
                    start, n = x, 0
                last = x
                n += 1
        close()
        if segs:
            hits.append((y, segs))
    merged = []
    for y, segs in hits:
        if merged and y - merged[-1][0] <= 2:
            merged[-1] = (y, _union(merged[-1][1] + segs))
        else:
            merged.append((y, segs))
    return merged


def _union(segs: list) -> list:
    out = []
    for a, b in sorted(segs):
        if out and a <= out[-1][1] + _GAP:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _overlap(top: list, bot: list) -> list:
    """Segments present in BOTH rules — the cells this row actually has."""
    out = []
    for a0, a1 in top:
        for b0, b1 in bot:
            lo, hi = max(a0, b0), min(a1, b1)
            if hi - lo >= _MIN_RULE_PX // 2:
                out.append((lo, hi))
    return out


def rows_of(im) -> list:
    """[(top, bottom, [(x0, x1)])] — one band per LINE OF TEXT, top to bottom.

    Text lines, not grid rules: every tracker prints its names as dark text,
    but the rules differ per board (solid grey, ~242 near-white on Quantum,
    none at all on the Fios/VZ board). A line of text is a run of y's that
    have dark pixels; the band reaches halfway into the gap on each side so
    the yellow covers the whole cell."""
    import numpy as np
    a = np.asarray(im.convert("L")) < _INK
    H, W = a.shape
    # Vertical cell borders are ink on every y of a table and would glue all
    # rows into one. Drop any ink that is part of a vertical run taller than
    # a line of text could be.
    run = np.zeros_like(a, dtype=np.int32)
    for y in range(H):
        run[y] = np.where(a[y], (run[y - 1] + 1) if y else 1, 0)
    tall = np.zeros_like(a)
    for y in range(H - 1, -1, -1):
        nxt = tall[y + 1] if y + 1 < H else np.zeros(W, dtype=bool)
        tall[y] = a[y] & ((run[y] > _MAX_TEXT_PX) | nxt)
    # Same for HORIZONTAL rules: on tight boards the rule under a row is
    # dark enough in places to read as ink and glues it to the next row. A
    # rule is a THIN, long grey stroke: _RULE_RUN+ px of not-white on one y
    # with mostly white just above or just below. Letters are never that.
    g = np.asarray(im.convert("L"))
    loose = g < _RULE_INK
    wide = np.zeros_like(a)
    for y in range(H):
        row = loose[y]
        if row.sum() < _RULE_RUN:
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        for x0, x1 in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            if x1 - x0 < _RULE_RUN:
                continue
            above = loose[max(0, y - 1), x0:x1].mean()
            below = loose[min(H - 1, y + 1), x0:x1].mean()
            if min(above, below) < 0.5:
                wide[y, x0:x1] = True
    a &= ~(tall | wide)
    ink = []
    for y in range(H):
        xs = np.flatnonzero(a[y])
        ink.append((int(xs[0]), int(xs[-1])) if len(xs) >= 2 else None)
    runs, y = [], 0
    while y < H:
        if ink[y] is None:
            y += 1
            continue
        y0 = y
        while y < H and ink[y] is not None:
            y += 1
        runs.append((y0, y - 1))
    out = []
    for i, (t, b) in enumerate(runs):
        h = b - t + 1
        if not (_MIN_TEXT_PX <= h <= _MAX_CELL_PX):
            continue
        prev_b = runs[i - 1][1] if i else max(0, t - 4)
        next_t = runs[i + 1][0] if i + 1 < len(runs) else min(H - 1, b + 4)
        top = max(t - 4, (prev_b + t + 1) // 2)
        bot = min(b + 4, (b + next_t) // 2)
        x0 = min(ink[yy][0] for yy in range(t, b + 1))
        x1 = max(ink[yy][1] for yy in range(t, b + 1))
        out.append((top, bot, [(max(0, x0 - 6), min(W - 1, x1 + 6))]))
    return out


def numbered(im, bands: list, first: int = 1, label=str):
    """Copy with a white margin on BOTH sides, the band number in each, and a
    thin red line between bands across the whole width.

    The lines + right-hand numbers matter: on a wide board the API shrinks the
    image ~2x, rows sit 15px apart and a left-only number got read one row
    off (Tre Mitchell came back as Stergios's band, 2026-11-12). The numbers
    also grow with the image so they survive that shrink."""
    from PIL import Image, ImageDraw, ImageFont
    W, H = im.size
    size = max(11, round(11 * W / _API_EDGE))
    margin = max(_MARGIN, size * 3)
    canvas = Image.new("RGB", (W + 2 * margin, H), "white")
    canvas.paste(im.convert("RGB"), (margin, 0))
    d = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:          # Pillow < 10.1
        font = ImageFont.load_default()
    line = max(1, size // 10)
    for i, (top, bot, _segs) in enumerate(bands, first):
        d.line([(0, top), (W + 2 * margin, top)], fill=(255, 90, 90), width=line)
        y = top + max(0, (bot - top - size) // 2)
        d.text((2, y), label(i), fill=(220, 0, 0), font=font)
        d.text((W + margin + 2, y), label(i), fill=(220, 0, 0), font=font)
    if bands:
        bot = bands[-1][1]
        d.line([(0, bot), (W + 2 * margin, bot)], fill=(255, 90, 90), width=line)
    return canvas


def tiles(im, bands: list) -> list:
    """[(y0, y1, start, end)] — bands[start:end] in each of the slices of the board, each no taller than
    it is wide (min _MIN_TILE_PX). A 3400x6700 board sent whole is shrunk ~4x
    by the API and every name blurs; sliced, each piece keeps its rows legible.
    Bands are never cut in half."""
    W, H = im.size
    cap = max(W, _MIN_TILE_PX)
    out, start = [], 0
    for i in range(1, len(bands) + 1):
        if i == len(bands) or bands[i][1] - bands[start][0] > cap:
            out.append((max(0, bands[start][0] - 4),
                        min(H, bands[i - 1][1] + 4), start, i))
            start = i
    return out


def paint(im, band, color=HL_COLOR):
    """The image with one band tinted (default highlighter-yellow; multiply,
    so the text stays readable)."""
    from PIL import Image, ImageChops
    top, bot, segs = band
    out = im.convert("RGB").copy()
    for x0, x1 in segs:
        region = out.crop((x0, top, x1 + 1, bot))
        tint = Image.new("RGB", region.size, color)
        out.paste(ImageChops.multiply(region, tint), (x0, top))
    return out


# ------------------------------------------------------------------------ claude
_SCHEMA = {
    "type": "object",
    "properties": {"found": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"},
                       "band": {"type": "integer"},
                       "text_read": {"type": "string"}},
        "required": ["name", "band", "text_read"],
        "additionalProperties": False}}},
    "required": ["found"], "additionalProperties": False}

_PROMPT = """This is a sales tracker table. Thin red lines split it into rows, and
every row has a RED number in BOTH margins, level with that row (the band
number). Read the number between the same two red lines as the name. For each person below, find the row whose
owner / ICD name column shows that person, and return its red band number and
the name text exactly as printed in that row. Names are often ALL CAPS and may
be shortened. Only return a person if you are sure; leave them out otherwise.
If a person appears in more than one table, return each row.
{range_note}
People:
{people}"""

# Carlos 2026-12-01 ("Our name wasn't highlighted in any of the trackers"): on
# the NDS Tracker's LAST slice Claude answered with the orange Total printed
# next to each name (Carlos 14, George Delgado 9, Maxamad Aden 9, two more 8
# and 6) instead of the red band numbers (73-96 there). The names it quoted
# were right, so the text check passed and the yellow / blue landed on rows
# 6-14 at the TOP of the board. Every slice now says which band numbers it
# carries, and an answer outside them is asked again once, then dropped.
_RANGE_NOTE = ("In this image the red band numbers run from {lo} to {hi}; no other band "
               "exists here. Every other number on the board (totals, counts, ranks, "
               "percentages) is table data, never a band number.\n")
_RETRY_NOTE = ("Your last answer gave {bad}, but those are not band numbers in this "
               "image: they look like numbers printed inside the table. For those "
               "people, read the RED number in the white margin level with their name.\n")


class BadAnswer(ValueError):
    """Claude answered, but not with a whole answer."""


def _whole(resp) -> dict:
    """The JSON of a FINISHED answer, else ValueError. An answer cut off before
    it wrote anything used to come back as {}: 'nobody is on this board'."""
    if resp.stop_reason != "end_turn":
        raise BadAnswer(f"it stopped early: {resp.stop_reason}")
    out = next((b.text for b in resp.content if b.type == "text"), "")
    if not out.strip():
        raise BadAnswer("it was empty")
    return json.loads(out)


def _claude(img, text: str, schema: dict) -> dict:
    """One image + one question to Claude; the structured answer as a dict. An
    answer that can't be used (cut off, torn) is asked for once more. Raises
    when that one is no better, or when Claude can't be reached - each caller
    decides what a failure means."""
    import anthropic
    from automations.brand_audit import credentials
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    # Short leash, because the posts wait on this. Streamed, so it is how long
    # Claude may go SILENT, not how long a whole answer may take.
    client = credentials.anthropic_client(timeout=90, max_retries=1)
    ask = dict(
        model=MODEL, max_tokens=MAX_TOKENS,
        # effort low (Megan 2026-12-19): on the 12/18 boards it picked the same
        # rows as today's setting (94/96 owners, 80/80 orgs, never someone
        # else's row) for ~19% less.
        output_config={"format": {"type": "json_schema", "schema": schema}, "effort": "low"},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": base64.standard_b64encode(buf.getvalue()).decode()}},
            {"type": "text", "text": text}]}])
    for last in (False, True):
        with client.messages.stream(**ask) as stream:
            resp = stream.get_final_message()
        try:
            return _whole(resp)
        except ValueError as e:      # BadAnswer, or JSON that doesn't parse
            if last:
                raise
            print(f"   highlight: Claude's answer can't be used ({e}) - asking again",
                  flush=True)


def _ask(img, people: dict, lo: int | None = None, hi: int | None = None,
         note: str = "") -> list:
    """One slice to Claude: [{name, band, text_read}]. `lo`..`hi` = the band
    numbers drawn on this slice (named in the prompt); `note` = the retry's
    correction (_RETRY_NOTE)."""
    plist = "\n".join(f"- {k}: {', '.join(v)}" for k, v in people.items())
    range_note = (_RANGE_NOTE.format(lo=lo, hi=hi) if lo and hi else "") + (note or "")
    return _claude(img, _PROMPT.format(people=plist, range_note=range_note),
                   _SCHEMA).get("found", [])


# ------------------------------------------------------------- letter check
_CODE_SCHEMA = {
    "type": "object",
    "properties": {"found": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"},
                       "code": {"type": "string"},
                       "text_read": {"type": "string"}},
        "required": ["name", "code", "text_read"],
        "additionalProperties": False}}},
    "required": ["found"], "additionalProperties": False}

_CODE_PROMPT = """This is a sales tracker table. Thin red lines split it into rows, and
every row has a RED LETTER CODE in BOTH white margins, level with that row. In this
image the codes run from {lo} to {hi}, top to bottom (A, B, C ... Z, then AA, AB ...;
the letters I, O and Q are never used). Every number on the board is table data,
never a code. For each person below, find the row whose owner / ICD name column
shows that person, and return the red letter code between the same two red lines
as the name, plus the name text exactly as printed in that row. Names are often
ALL CAPS and may be shortened. Only return a person if you are sure; leave them
out otherwise. If a person appears in more than one table, return each row.
People:
{people}"""

_STRIP_SCHEMA = {
    "type": "object",
    "properties": {"names": {"type": "array", "items": {"type": "string"}}},
    "required": ["names"], "additionalProperties": False}

_STRIP_PROMPT = """This image is ONE row cut out of a sales tracker table (a wide row is
cut into pieces stacked top to bottom). List every person's name printed in it,
exactly as printed (often ALL CAPS, maybe shortened), without any city or other
text. Return an empty list when the row shows no person's name (a header, a
total, a date)."""


def _strip(im, band, width: int = 1200, overlap: int = 200):
    """One band cut out of the board as a small, legible image of its own: a
    wide band is cut into overlapping pieces stacked top to bottom (the API
    would shrink a 3400px-wide row until it can't be read), and a short row is
    scaled up 2x."""
    from PIL import Image
    top, bot, _segs = band
    W = im.size[0]
    pieces, x = [], 0
    while True:
        x1 = min(W, x + width)
        pieces.append(im.crop((x, top, x1, bot + 1)).convert("RGB"))
        if x1 >= W:
            break
        x = x1 - overlap
    gap = 12
    out = Image.new("RGB", (max(p.size[0] for p in pieces),
                            sum(p.size[1] + gap for p in pieces)), "white")
    y = 0
    for piece in pieces:
        out.paste(piece, (0, y))
        y += piece.size[1] + gap
    if bot - top < 30:
        out = out.resize((out.size[0] * 2, out.size[1] * 2))
    return out


def _strip_shows(im, band, spellings: list):
    """Does this band, cut out ALONE (no labels at all, so nothing to mix up),
    print the person's name? True / False; None when Claude couldn't be asked."""
    try:
        names = _claude(_strip(im, band), _STRIP_PROMPT,
                        _STRIP_SCHEMA).get("names", [])
    except Exception as e:   # noqa: BLE001
        print(f"   highlight: row check failed ({type(e).__name__}: {e})", flush=True)
        return None
    for n in names:
        if _matches(n, spellings):
            return True
        # 'GEORGE DELGADO FORT MYERS FL' - the name with its city run on
        t = norm(re.sub(r"\[[^\]]*\]?", "", n or ""))
        if any(len(norm(sp)) >= 8 and t.startswith(norm(sp)) for sp in spellings):
            return True
    return False


def _key_for(f: dict, people: dict, keys: dict) -> str:
    """The `people` key an answer is about, or ''. Claude echoes the name the
    way the board prints it ('TRE MITCHELL'), not the way we asked - match on
    letters only; a cut-off 'CARLOS HIDAL..' goes to the ONE person it fits."""
    k = keys.get(norm(f.get("name", "")), "")
    if not k:
        fits = [p for p in people if _matches(f.get("name", ""), people[p])]
        k = fits[0] if len(fits) == 1 else ""
    return k


def _letter_check(crop, part: list, lo: int, im, bands: list, people: dict,
                  got: dict) -> tuple:
    """`got` = {key: {band numbers}} from the number pass on one slice. The
    SAME slice goes to Claude again with red letter codes instead of numbers.
    A band both passes name is painted. A band only ONE pass named is cut out
    alone and painted only if that row shows the person's name. If the letter
    pass can't run at all, the number answers stand (the behaviour before this
    check existed). Returns (the bands to paint, counts for the log line)."""
    hi = lo + len(part) - 1
    who = {k: people[k] for k in got}
    info = {"agreed": 0, "alone": 0, "alone_painted": 0, "skipped": 0}
    try:
        img = numbered(crop, part, lo, label=band_code)
        plist = "\n".join(f"- {k}: {', '.join(v)}" for k, v in who.items())
        answers = _claude(img, _CODE_PROMPT.format(
            lo=band_code(lo), hi=band_code(hi), people=plist),
            _CODE_SCHEMA).get("found", [])
    except Exception as e:   # noqa: BLE001
        print(f"   highlight: letter check skipped on bands {lo}-{hi} "
              f"({type(e).__name__}: {e}) - number answers kept", flush=True)
        return got, dict(info, skipped=1)
    valid = {band_code(i): i for i in range(lo, hi + 1)}
    keys = {norm(k): k for k in who}
    letters: dict = {}
    for f in answers:
        k = _key_for(f, who, keys)
        c = re.sub(r"[^A-Z]", "", (f.get("code") or "").upper())
        if k in who and c in valid and _matches(f.get("text_read", ""), who[k]):
            letters.setdefault(k, set()).add(valid[c])
    out: dict = {}
    for k, nums in got.items():
        mine = letters.get(k, set())
        keep = nums & mine
        info["agreed"] += len(keep)
        for i in sorted(nums ^ mine):
            shown = _strip_shows(im, bands[i - 1], who[k])
            info["alone"] += 1
            if shown:
                keep.add(i)
                info["alone_painted"] += 1
            said = "number" if i in nums else "letter"
            seen = {True: "shows", False: "does not show",
                    None: "could not be checked for"}[shown]
            print(f"   highlight: {k} band {i} - only the {said} pass named it; "
                  f"that row {seen} the name - "
                  f"{'painted' if shown else 'left unpainted'}", flush=True)
        if keep:
            out[k] = keep
    return out, info


def _letter_check_safe(crop, part, lo, im, bands, people, got) -> tuple:
    """_letter_check that can never turn the highlights off: any surprise
    keeps the number answers, exactly as before the check existed."""
    try:
        return _letter_check(crop, part, lo, im, bands, people, got)
    except Exception as e:   # noqa: BLE001
        print(f"   highlight: letter check error on bands {lo}+ "
              f"({type(e).__name__}: {e}) - number answers kept", flush=True)
        return got, {"skipped": 1}


def _matches(text_read: str, spellings: list) -> bool:
    # NDS cells print the city under the name: 'GEORGE DELGADO [Fort Myers, FL]'.
    t = norm(re.sub(r"\[[^\]]*\]?", "", text_read or ""))
    if not t:
        return False
    for s in spellings:
        n = norm(s)
        # Tableau truncates long names ('CHRISTOPHER HU..'), so a read that is
        # a clean prefix of 8+ letters of the full name also counts.
        if t == n or (len(t) >= 8 and n.startswith(t)):
            return True
        # A one-word owner row ('Haytham') against the board's full name
        # ('HAYTHAM NAGI').
        if " " not in s.strip() and len(n) >= 5 and t.startswith(n):
            return True
    return False


def _band_no(f: dict) -> int:
    try:
        return int(f.get("band") or 0)
    except (TypeError, ValueError):
        return 0


def _ask_slice(img, people: dict, lo: int, hi: int) -> list:
    """The answers for one slice whose bands are numbered lo..hi. A band
    outside lo..hi cannot be where that name is (2026-12-01: the orange
    Total read as the band): those people are asked about once more with a
    correction, and an answer still outside is dropped - no highlight beats
    a wrong row."""
    got = _ask(img, people, lo, hi)
    bad = [f for f in got if not (lo <= _band_no(f) <= hi)]
    if not bad:
        return got
    keep = [f for f in got if lo <= _band_no(f) <= hi]
    names = {norm(f.get("name", "")) for f in bad}
    said = ", ".join("%s %s" % (f.get("name"), f.get("band")) for f in bad)
    print(f"   highlight: band(s) outside {lo}-{hi} on this slice ({said}) - asking again",
          flush=True)
    again = _ask(img, people, lo, hi, note=_RETRY_NOTE.format(bad=said))
    fixed = [f for f in again if norm(f.get("name", "")) in names
             and lo <= _band_no(f) <= hi]
    left = names - {norm(f.get("name", "")) for f in fixed}
    if left:
        print(f"   highlight: still no band in {lo}-{hi} for "
              f"{', '.join(sorted(left))} - left unpainted", flush=True)
    return keep + fixed


def locate(png: Path, people: dict, cache_dir: Path | None = None) -> dict:
    """{key: [band, ...]} for every person found on this image.

    `people` = {key: [spellings]}. One Claude call per slice of the board
    (tiles) for all of them at once, then the letter check on every slice that
    had answers (side by side, so a board costs one extra round trip); the
    answer is cached next to the image (keyed by the image bytes) so a retry or
    a --replace run never pays twice."""
    from PIL import Image
    im = Image.open(png)
    bands = rows_of(im)
    if not bands or not people:
        return {}
    im.load()        # the letter checks crop it from several threads
    digest = hashlib.sha1(Path(png).read_bytes()).hexdigest()[:16]
    want = hashlib.sha1(json.dumps(people, sort_keys=True).encode()).hexdigest()[:8]
    # 'v3': answers cached before the letter check (2026-12-01 pm) are not reused
    cache = (cache_dir or Path(png).parent) / f".hl3_{Path(png).stem}_{digest}_{want}.json"
    if cache.exists():
        try:
            raw = json.loads(cache.read_text(encoding="utf-8"))
            return {k: [(t, b, [tuple(x) for x in sg]) for t, b, sg in v]
                    for k, v in raw.items()}
        except Exception:   # noqa: BLE001
            pass
    keys = {norm(k): k for k in people}
    work = []
    for y0, y1, start, end in tiles(im, bands):
        crop = im.crop((0, y0, im.size[0], y1))
        part = [(t - y0, b - y0, sg) for t, b, sg in bands[start:end]]
        got: dict = {}
        for f in _ask_slice(numbered(crop, part, start + 1), people, start + 1, end):
            k, i = _key_for(f, people, keys), _band_no(f)
            if k not in people or not (1 <= i <= len(bands)):
                continue
            if not _matches(f.get("text_read", ""), people[k]):
                print(f"   highlight: {k} -> band {i} read "
                      f"{f.get('text_read')!r}, not a match - skipped", flush=True)
                continue
            got.setdefault(k, set()).add(i)
        if got:
            work.append((crop, part, start + 1, got))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        checked = list(pool.map(
            lambda w: _letter_check_safe(w[0], w[1], w[2], im, bands, people, w[3]),
            work))
    out: dict = {}
    tot = {"agreed": 0, "alone": 0, "alone_painted": 0, "skipped": 0}
    for got, info in checked:
        for k, v in info.items():
            tot[k] = tot.get(k, 0) + v
        for k, nums in got.items():
            for i in sorted(nums):
                if bands[i - 1] not in out.setdefault(k, []):
                    out[k].append(bands[i - 1])
    if work:
        # One line per board, so a morning log shows the check ran and held.
        print(f"   highlight: {Path(png).stem}: letter check - {tot['agreed']} row(s) "
              f"both reads agree on, {tot['alone']} named by one read only "
              f"({tot['alone_painted']} painted after the row check)"
              + (f", {tot['skipped']} slice(s) NOT checked" if tot["skipped"] else ""),
              flush=True)
    try:
        cache.write_text(json.dumps(out), encoding="utf-8")
    except Exception:   # noqa: BLE001
        pass
    return out


def highlighted(png: Path, key: str, bands: list, blue: list = ()) -> Path:
    """Write and return the copy of `png` with `bands` yellow and `blue` (the
    rest of the org) light blue."""
    from PIL import Image
    png = Path(png)
    dest = png.with_name(f"{png.stem}__hl_{key}{png.suffix}")
    im = Image.open(png)
    for b in blue:
        im = paint(im, b, ORG_COLOR)
    for b in bands:
        im = paint(im, b)
    im.save(dest)
    return dest


# ------------------------------------------------------------------ who gets it
_ALIASES = None


def _aliases() -> dict:
    """The ICD Aliases sheet, read ONCE per process. Every owner channel gets a
    highlight now (38 owners): one Sheet read each would hit the 60-reads/min
    cap and stall the run on 429 retries."""
    global _ALIASES
    if _ALIASES is None:
        try:
            from automations.focus_office_att import aliases as A
            # The mirror every alias read leaves behind: under a day old, use
            # it. A Sheet read on a 429-throttled account waited ~3 min on
            # retries (2026-11-12) and the post sat behind it.
            m = Path(A.CACHE_PATH)
            if m.exists() and time.time() - m.stat().st_mtime < 86400:
                _ALIASES = json.loads(m.read_text(encoding="utf-8")) or {}
            else:
                _ALIASES = A.load_aliases() or {}
        except Exception:   # noqa: BLE001
            _ALIASES = {}
    return _ALIASES


def spellings(owner: str) -> list:
    """The owner's name plus every alias the ICD Aliases sheet knows."""
    out = [owner]
    try:
        for canon, als in _aliases().items():
            als = [als] if isinstance(als, str) else list(als or [])
            if norm(owner) in {norm(canon), *map(norm, als)}:
                out += [canon, *als]
    except Exception:   # noqa: BLE001
        pass
    seen, uniq = set(), []
    for s in out:
        if s and norm(s) not in seen:
            seen.add(norm(s))
            uniq.append(s)
    return uniq


# Org channels that belong to ONE owner get that owner's row too (Megan
# 2026-11-13: "Raf hidalgo's trackers" weren't highlighted - his trackers go to
# the Alphalete org channels, which were skipped as shared). Owner = the ICD
# whose office the board shows for that org (Palace Acq.. -> Kash Rai, ...).
# a_players is left out (stopped). carlos_gp has TWO owners: CHANNEL_OWNERS.
ORG_OWNERS = {
    "alphalete":   "Rafael Hidalgo",
    "elevate":     "Rashad Reed",
    "indelible":   "Aya Al-Khafaji",
    "palace":      "Kash Rai",
    "elite_prime": "Hammad Haque",
    "ambient_1":   "Cyrus Wade",
    "aeon":        "Cody Cannon",
    "domin8":      "Atef Choudhury",       # Domin8 Acquisitions (Megan 11/13)
}

# Channels where MORE than one owner's row is painted.
CHANNEL_OWNERS = {
    "C07J46MQNUX": ("Carlos Hidalgo", "Nico Murrugarra"), # #alphalete-gp-sales
}

# #top-leaders-alphalete-org = everyone on the RC/NC path (Megan 2026-11-13:
# "should highlight all those here on the RC/NC path"). Read from the Up and
# Coming RCs and NCs report's own list, so someone joining the path there is
# highlighted here with no second edit.
TOP_LEADERS_CHANNEL = "C067TTGFEFR"
_RC_NC_FALLBACK = ("Rafael Hidalgo", "Colten Wright", "Carlos Hidalgo",
                   "Jairo Ruiz", "Eveliz Wright", "Khalil Mansour",
                   "Salik Mallick", "Hammad Haque")


def rc_nc_path() -> tuple:
    try:
        from automations.override_bulletin.rcs_ncs_data import LEADERS
        names = tuple(l["name"] for l in LEADERS if l.get("name"))
        return names or _RC_NC_FALLBACK
    except Exception:   # noqa: BLE001
        return _RC_NC_FALLBACK


def org_channel_owners() -> dict:
    """{channel_id: owner} for the ORG_OWNERS orgs' channels. {} on error."""
    try:
        from automations.tableau_screenshots.slack_post import ORG_CHANNELS
    except Exception:   # noqa: BLE001
        return {}
    out = {c: owner for org, owner in ORG_OWNERS.items()
           for c in ORG_CHANNELS.get(org) or []}
    out.update(CHANNEL_OWNERS)
    out[TOP_LEADERS_CHANNEL] = rc_nc_path()
    return out


def channel_owners(rows: list, orgs: dict | None = None) -> dict:
    """{channel_id: owner} for every Slack row in onboarded_trackers, plus the
    single-owner org channels (`orgs`, default org_channel_owners())."""
    out = dict(org_channel_owners() if orgs is None else orgs)
    for r in rows:
        owner = (r.get("owner") or "").strip()
        if not owner:
            continue
        for c in r.get("channel_ids") or []:
            out[c] = owner
    return out


# When Claude can't be reached, boards not read yet go out plain and it is tried
# again this much later, this many times in all. A blip costs the channels posted
# during it, not the run; and nine boards never each wait out the same timeout.
DOWN_WAIT_S = 120
DOWN_TRIES = 3


class Highlighter:
    """One per run: decides per channel which png to upload. Never raises."""

    def __init__(self, rows: list | None = None):
        self._by_channel: dict | None = None
        self._owners: set = set()
        self._rows = rows
        self._located: dict = {}   # png path -> {owner: bands}
        self._down = 0             # times Claude could not be reached
        self._ask_from = 0.0       # no new board is asked about before this

    def _channels(self) -> dict:
        if self._by_channel is None and not (LIVE or FORCE):
            self._by_channel = {}
        if self._by_channel is None:
            try:
                rows = self._rows
                if rows is None:
                    p = Path(__file__).with_name("onboarded_trackers.json")
                    rows = json.loads(p.read_text(encoding="utf-8"))
                self._rows = rows
                self._by_channel = channel_owners(rows)
                self._owners = {(r.get("owner") or "").strip() for r in rows
                                if (r.get("owner") or "").strip()}
                for v in self._by_channel.values():
                    self._owners |= {v} if isinstance(v, str) else set(v)
                print(f"   highlight: on for {len(self._owners)} owner(s)",
                      flush=True)
            except Exception as e:   # noqa: BLE001
                print(f"   highlight: off ({type(e).__name__}: {e})", flush=True)
                self._by_channel = {}
        return self._by_channel

    def owner_for_org(self, org: str) -> str:
        """The owner behind an onboarded org key ('starr'), or ''."""
        rows = self._rows
        if rows is None:
            try:
                p = Path(__file__).with_name("onboarded_trackers.json")
                rows = json.loads(p.read_text(encoding="utf-8"))
            except Exception:   # noqa: BLE001
                return ""
        self._channels()
        if org in ORG_OWNERS and ORG_OWNERS[org] in self._owners:
            return ORG_OWNERS[org]
        for r in rows:
            if r.get("key") == org and r.get("owner") in self._owners:
                return r["owner"]
        return ""

    def _rows_on(self, png, org: list) -> dict:
        """{person: bands} on this board, read once a run for every channel.

        2026-12-17: one cut-off answer on the 6th board switched the highlights
        off for the run, and 47 of 48 channels got every board plain - five of
        them already read (Carlos: "On the tracker posted no one is
        highlighted"). Now a failure costs its own board, and what was read
        before it stays."""
        key = str(png)
        if key in self._located:
            return self._located[key]
        if self._down >= DOWN_TRIES or time.monotonic() < self._ask_from:
            return {}
        people = {o: spellings(o) for o in sorted(set(self._owners) | set(org))}
        try:
            self._located[key] = locate(Path(png), people)
        except (ValueError, OSError) as e:
            # The answer was no good twice over, or the picture won't open: this
            # board's trouble, so it is not asked about for every channel after.
            self._located[key] = {}
            print(f"   highlight: {Path(png).stem} NOT READ ({type(e).__name__}: {e})"
                  f" - that board goes out plain", flush=True)
        except Exception as e:   # noqa: BLE001 -- no key, no network, Claude down
            self._down += 1
            self._ask_from = time.monotonic() + DOWN_WAIT_S
            print(f"   highlight: can't reach Claude ({type(e).__name__}: {e}) - "
                  + (f"boards not read yet go out plain, trying again in {DOWN_WAIT_S}s"
                     if self._down < DOWN_TRIES else
                     "boards not read yet go out plain for the rest of this run"),
                  flush=True)
        return self._located.get(key) or {}

    def png_for(self, channel: str, png, spec: dict | None = None):
        return self.png_for_owner(self._channels().get(channel, ""), png, spec)

    def png_for_owner(self, owner, png, spec: dict | None = None):
        """`owner` = one name, or a tuple of names (CHANNEL_OWNERS) whose rows
        are all painted on the same copy."""
        if not owner or self._by_channel == {}:
            return png
        try:
            org = org_members() if (ORG_BLUE or FORCE) else []
            hits = self._rows_on(png, org)
            names = (owner,) if isinstance(owner, str) else tuple(owner)
            # One paint per row: two spellings of one person ('Max Aden' and
            # 'Maxamad Aden', 12/1) both found the same row and the multiply
            # tint went on twice - a darker band than everyone else's.
            # The owner's row may be filed under another spelling of them: the
            # Org Tree's 'Nicolas Murrugarra' for this list's 'Nico'. Until
            # 2026-12-17 that row was found and left plain, not even blue.
            bands, seen = [], set()
            for b in (b for o in names for who, bs in hits.items()
                      if same_person(who, o) for b in bs):
                if (b[0], b[1]) not in seen:
                    seen.add((b[0], b[1]))
                    bands.append(b)
            blue = []
            if org and any(in_org(o, org) for o in names):
                for who, bs in hits.items():
                    if any(same_person(who, o) for o in names):
                        continue
                    if not in_org(who, org):
                        continue
                    for b in bs:
                        if (b[0], b[1]) not in seen:
                            seen.add((b[0], b[1]))
                            blue.append(b)
            if not bands and not blue:
                return png
            out = highlighted(Path(png), "_".join(norm(o) for o in names),
                              bands, blue)
            owner = " + ".join(names)
            print(f"   highlight: {owner} on {(spec or {}).get('id', Path(png).name)}"
                  f" ({len(bands)} yellow, {len(blue)} blue)", flush=True)
            return out
        except Exception as e:   # noqa: BLE001 -- this copy could not be painted
            print(f"   highlight: {owner} skipped on {Path(png).name} "
                  f"({type(e).__name__}: {e}) - plain for this channel", flush=True)
            return png


# ------------------------------------------------------------ the whole org
# Raf 2026-11-15 (#lucy-projects "Trackers highlighting the org"): "highlight
# blue the whole org ... where's the rest of the org at?" Megan, same day: each
# owner's channel keeps THEIR row yellow and paints the rest of our org blue;
# an owner who is NOT in our org keeps only their own yellow row. The owners'
# iMessage PDF is built from #alphalete-sales' images, so it inherits it.
# LIVE since Megan OKed the preview 2026-11-15 ("looks good, roll out").
ORG_BLUE = True

_ORG = None
_ORG_MIRROR = Path(__file__).resolve().parents[2] / "output" / ".org_tree_cache.json"


def org_members() -> list:
    """Every name on the Org Tree tab (the RCs and NCs report's source), read
    once per process. A mirror under a day old is used first; the Sheet when
    it is older; the old mirror when the Sheet is down; [] if all fail
    (= nobody blue, yellow highlights unchanged)."""
    global _ORG
    if _ORG is not None:
        return _ORG
    vals = None
    try:
        if _ORG_MIRROR.exists() and time.time() - _ORG_MIRROR.stat().st_mtime < 86400:
            vals = json.loads(_ORG_MIRROR.read_text(encoding="utf-8"))
    except Exception:   # noqa: BLE001
        vals = None
    if vals is None:
        try:
            from automations.override_bulletin import dd_data as D
            from automations.override_bulletin import rcs_ncs_data as R
            from automations.recruiting_report import fill as F
            sh = F._client().open_by_key(D.WORKBOOK_ID)
            ws = next(w for w in sh.worksheets() if w.id == R.ORG_TREE_GID)
            vals = ws.get_all_values()
            try:
                _ORG_MIRROR.parent.mkdir(parents=True, exist_ok=True)
                _ORG_MIRROR.write_text(json.dumps(vals), encoding="utf-8")
            except Exception:   # noqa: BLE001
                pass
        except Exception as e:   # noqa: BLE001
            try:
                vals = json.loads(_ORG_MIRROR.read_text(encoding="utf-8"))
                print(f"   highlight: Org Tree unreachable ({type(e).__name__})"
                      f" - using the last copy", flush=True)
            except Exception:   # noqa: BLE001
                print(f"   highlight: Org Tree unreachable ({type(e).__name__})"
                      f" - no blue this run", flush=True)
                vals = []
    try:
        from automations.override_bulletin import rcs_ncs_data as R
        names = [n["name"] for n in R._parse_tree(vals)]
    except Exception:   # noqa: BLE001
        names = []
    seen, out = set(), []
    for n in names:
        if norm(n) and norm(n) not in seen:
            seen.add(norm(n))
            out.append(n)
    _ORG = out
    return out


def same_person(a: str, b: str) -> bool:
    """Loose name match between the tracker owner list and the Org Tree:
    'Nico Murrugarra' = 'Nicolas Murrugarra', 'Haytham' = 'Haytham Nagi',
    'Salik Mallick' = 'Salik Malick', plus ICD Aliases."""
    sa = {norm(x) for x in spellings(a)}
    sb = {norm(x) for x in spellings(b)}
    if sa & sb:
        return True
    pa, pb = (a or "").lower().split(), (b or "").lower().split()
    if not pa or not pb:
        return False
    fa, fb = norm(pa[0]), norm(pb[0])
    first = fa and fb and (fa.startswith(fb) or fb.startswith(fa))
    if len(pa) == 1 or len(pb) == 1:          # one-word owner row ('Haytham')
        return bool(first) and min(len(fa), len(fb)) >= 4
    la, lb = norm(pa[-1]), norm(pb[-1])
    # one letter apart ('mallick' / 'malick') still the same last name
    import difflib
    last = la == lb or (min(len(la), len(lb)) >= 5 and
                        difflib.SequenceMatcher(None, la, lb).ratio() >= 0.85)
    return bool(first and last)


def in_org(owner: str, members: list | None = None) -> bool:
    members = org_members() if members is None else members
    return any(same_person(owner, m) for m in members)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__)
        return 2
    png, names = Path(argv[0]), argv[1:]
    people = {n: spellings(n) for n in names}
    hits = locate(png, people)
    for n in names:
        if hits.get(n):
            print(f"{n}: rows {hits[n]} -> {highlighted(png, norm(n), hits[n])}")
        else:
            print(f"{n}: not found on {png.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
