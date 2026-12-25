"""Sale transfers -- the Sales Board's last step of the day.

WHY. A new rep often has no SaraPlus login of their own for the first week or
two, so they sell under somebody else's. SaraPlus -- and so the 5-minute sweep
-- credits that sale to the LOGIN, not to the rep who made it. The rep then
fills the "ATT Sales Transfers" form, and this moves exactly those sales on the
board: minus on the login owner's row, plus on the rep's. Only the sales on the
form -- the login owner usually has sales of their own on the same day, so a
row is never moved wholesale (Eve 2026-09-18).

SOURCE, spelled out:
  workbook  'All in One Local Office - Raf' (1Ez-mbRO…ML6DVB4)
  tab       'ATT Sales Transfers' (the form's responses)
  col B     "Your Name (That's getting the sale transferred to)"  -> TO
  col C     "Name that the Sale is under"                         -> FROM
  col D     "Date of Sale"  -- ONLY rows equal to the day being closed
  col E     "Type of Product Sold" (a row can carry several, comma-separated)
  col J     "Notes"         -- read only for a line count ("4 Lines")
  "Quantity for each Product"  (Eve 2026-09-25) -- "New Int - 3 | Upg - 2 |
            DTV - 1 | NL - 1": how many of each ticked product to move. When
            filled it WINS over the one-each / Notes count; it must cover
            exactly the ticked products, or the row is left for a person.
            Old rows have it blank and read as before.
Columns are found by their header text, never by letter.

TARGET: the same cells the sweep writes -- 'Sales Board WE <m>.<d>' -> the
day's block -> Int / Int Up / DTV / NL on each rep's row (and the SANDBOX twin
while it exists, so the two keep agreeing).

    New Internet -> Int      Upgrade -> Int Up      DTV -> DTV
    New Line     -> NL  (x the number of lines in Notes, else 1)
    BYOD         -> NL  (bring-your-own-device lines ARE new lines, Eve
                         2026-10-09: Bryan Castillo <- Jordan Ruiz, 10/2)
    Other        -> whatever the quantity answer names ('Other' + "BYOD - 4"
                    is 4 NL); with no quantity answer it is left for a person

WHAT IT WILL NOT DO -- every one of these is REPORTED instead, for a person:
  * move a sale the FROM row does not have (moving it anyway would invent a
    sale on one row and a negative on the other);
  * guess a name: a TO or FROM that matches no row, or several, is left alone;
  * touch a TO day carrying a roll-call status other than a plain 'X'
    ('T', 'RT', ...). An 'X' on the TO's day is WRITTEN OVER (Eve
    2026-09-27, Amjad Malhas <- Hayden Wilson 9/26): the X is cleared and the
    sale goes in -- the person the sale belongs to was working after all;
  * move half a form row: all of its products move, or none do;
  * act on a "Your Name" that is not a person -- 'bonus', '$50', 'owners pay'
    are bonus entries, not transfers, and are skipped silently;
  * act on a row whose Date of Sale is not the closed day -- UNLESS it is a
    CATCH-UP (below). The rest are listed as LATE so nobody assumes they were
    handled.

CATCH-UP (Eve 2026-09-25). A rep who fills the form a day or more late used to
be stranded: MJ Malhas sent 9/23's three Internet sales on 9/24 at 19:23, the
run that closes 9/23 had gone at 05:00-08:00 that morning, and the next day's
run only looks at 9/24. So a row up to 7 days old is moved too, on its own
day's block (last week's tab if it falls there) -- but ONLY when it was
SUBMITTED after that day's last closing slot (08:00 the next morning). A row
submitted in time was already moved by the closing run on Lucy 1, even if this
machine's record does not show it (Ana Griffin 9/23, submitted 21:54 the same
night). Same guard as always: the login owner must have the sale on the board,
and only the form's sales come off -- the owner's own sales stay.

LOOK-BACK (Eve 2026-12-24). Every run also retries the form rows of the EARLIER
DAYS OF THE SAME WEEK that are still not moved: a TO who was not on the board
yet, or a Spectrum day Raf had not typed yet (Brandon Childs <- Gage Schemet
12/23). Besides the morning slots, the Alphalete Production watcher
(alphalete_production/watch.py) runs this when it sees Raf changed yesterday's
sales. A problem already posted is not posted again.

SPECTRUM IS TYPED BY HAND, often straight onto the rep who made the sale. So on
a Spectrum row, and on any look-back row, TO's own cells are read first:
  * TO already has it and FROM does not (Spectrum) -> it was typed onto TO:
    recorded as done, nothing written;
  * TO has it and FROM has it too -> it could be either: left for a person;
  * FROM's day is still empty -> waiting for the day to be typed; only a
    look-back run (a day later) reports it.

NO MINUS, ONLY THE PLUS, in two cases -- both where the sweep never put the
sale on any row, so there is nothing to take back:
  * FROM is the sales manager (config.EXCLUDE_REPS, e.g. Joshua / "JD"
    Mascorro), whose login the sweep keeps off the board;
  * FROM's day carries a roll-call status ('x' -- the login owner did not work
    that day; Rhea McKee on 9/16, Safiya Mahmoud on 9/14). The sweep never
    writes over a status, so the sale landed nowhere.

ONCE ONLY. Every moved form row is recorded in STATE_PATH, and a second run
skips it -- a rerun must not move the same sale twice. The state is per machine,
which is why the scheduled run is pinned to Lucy 1 like the sweep.
MOVED BY HAND (or from another machine): list the sale's key in HAND_DONE_PATH
(checked in, so every machine reads it) and no run will move it again. 9/17:
Eve moved Ana Griffin's three by hand before the 05:00 run got to them.
ALSO: the sweep's own `--date <past day> --force` rewrites a day straight from
SaraPlus and would put the FROM sales back. Re-run this with --force after it.

WHEN. After the day is closed: the sweep's last tick is 21:30 (17:00 Sat), and
most forms come in overnight. The orchestrator runs it every morning for
YESTERDAY.

    python -m automations.alphalete_sales_board.sale_transfers              # preview, yesterday
    python -m automations.alphalete_sales_board.sale_transfers --apply
    python -m automations.alphalete_sales_board.sale_transfers --date 2026-09-16

Python 3.9-safe (Lucy runtime). Cross-platform.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.alphalete_sales_board import calc, config as C, fill
from automations.rep_sales_fill import board as B
from automations.shared.workbooks import ALL_IN_ONE_RAF

FORM_SHEET_ID = ALL_IN_ONE_RAF
FORM_TAB = "ATT Sales Transfers"
STATE_PATH = Path.home() / ".config" / "recruiting-report" / "sale_transfers_state.json"
HAND_DONE_PATH = Path(__file__).with_name("sale_transfers_hand_done.json")

# Header text (lower-case, contains) -> field. Found by label, not by letter.
HEADERS = {
    "stamp": "timestamp",
    "to": "your name",
    "from": "name that the sale is under",
    "date": "date of sale",
    "product": "type of product",
    "customer": "customers name",
    "spm": "spm",
    "notes": "notes",
    "qty": "quantity for each",
    "kind": "is this sales transfer",
}


def is_split(t: Dict) -> bool:
    """'Splitting 50% of commission with New start / Trainer': the sale stays
    where it is. Half an internet can't go on two rows, and the new start
    has no sales row of their own -- the split is pay only. On 12/3 all 7
    split rows already sat on the seller's/trainer's row (Danneh, Aric, Leo,
    Mohammad); moving them paged Eve for nothing (form rows 345-351)."""
    return "split" in _clean(t.get("kind", "")).lower()

def is_self(t: Dict) -> bool:
    """Same person in both name boxes: the sale is already under their own
    name, so there is nothing to transfer, whatever the quantity says. The
    rep filled in the wrong form (Brandon Childs, 12/24, form row 458). A
    Spectrum one is still a sale nobody else told us about -- see
    own_spectrum()."""
    return bool(_norm(t["to"])) and _norm(t["to"]) == _norm(t["from"])

# Product wording on the form -> board column. Checked in order, first hit wins.
PRODUCTS = (
    ("upgrade", "Int Up"),
    ("internet", "Int"),
    ("fiber", "Int"),
    ("dtv", "DTV"),
    ("directv", "DTV"),
    ("line", "NL"),
    ("wireless", "NL"),
    ("byod", "NL"),
    # 'Spectrum - TV' is the Spectrum campaign's video sale -- the board's
    # DTV column (Zyon Wells <- Jay Turnage 12/4, form row 354).
    ("tv", "DTV"),
)

# Ticked on the form but says nothing by itself -- the quantity answer names
# the product ('Other' + "BYOD - 4").
VAGUE = ("other",)

# The last closing slot of a sale day: 08:00 the next morning (deploy/
# sale_transfers.sh runs 05:00, 06:00, 08:00). A form submitted after it was
# never seen by a closing run -- see CATCH-UP in the docstring.
LAST_SLOT = dt.time(8, 0)
CATCHUP_DAYS = 7

# Not a person: bonus lines ('$20 bonus', 'owners pay') and test submissions.
_BONUS_WORDS = ("bonus", "owner", "pay", "spiff", "$", "(test)")


# --- reading the form -------------------------------------------------------
def _clean(s) -> str:
    return " ".join(str(s or "").replace("﻿", "").split())


def _norm(s: str) -> str:
    return B._norm_name(_clean(s))


def parse_date(s: str) -> Optional[dt.date]:
    s = _clean(s)
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def parse_stamp(s: str) -> Optional[dt.datetime]:
    s = _clean(s)
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def missed_by_close(t: Dict) -> bool:
    """Submitted after the last run that closes its Date of Sale."""
    stamp = t.get("stamp")
    if stamp is None or t.get("date") is None:
        return False
    return stamp > dt.datetime.combine(t["date"] + dt.timedelta(days=1), LAST_SLOT)


def is_spectrum(t: Dict) -> bool:
    """A Spectrum sale: no sweep writes it, Raf types it on the board."""
    return "spectrum" in _clean(t.get("product", "")).lower()


def is_bonus(name: str) -> bool:
    """'bonus', '$50', 'Owners Pay' ... -- anything that is not a person."""
    n = _clean(name).lower()
    if not n:
        return True
    return (any(w in n for w in _BONUS_WORDS) or any(ch.isdigit() for ch in n)
            or not re.search(r"[a-z]", n))


def line_count(notes: str) -> int:
    """'It was 1 internet 1 DTV 4 Lines' -> 4; '2 ported lines' -> 2; else 1."""
    m = re.search(r"(\d+)\s*(?:[a-z]+\s+)?lines?\b", _clean(notes).lower())
    return max(int(m.group(1)), 1) if m else 1


def products(kind: str, notes: str) -> Tuple[Dict[str, int], List[str]]:
    """({metric: qty}, [unknown product words])."""
    out: Dict[str, int] = {}
    unknown: List[str] = []
    # The campaign is not a product: 'Spectrum - INT' is an internet sale
    # (form row 335, 2026-12-02).
    text = re.sub(r"\b(?:spectrum|at&t|att)\b", " ", _clean(kind).lower())
    for part in re.split(r"[,/&+]| and | - ", text):
        part = part.strip(" -")
        if not part:
            continue
        metric = next((m for word, m in PRODUCTS if word in part), None)
        if metric is None and re.search(r"\bint\b", part):
            metric = "Int"
        if metric is None:
            unknown.append(part)
            continue
        qty = line_count(notes) if metric == "NL" else 1
        out[metric] = max(out.get(metric, 0), qty)
    return out, unknown


# Words in the "Quantity for each Product" answer -> board column, checked in
# order on whole words ("upg int" is an upgrade, "new int" is internet).
QTY_WORDS = (
    (r"upg\w*|up", "Int Up"),
    (r"int\w*|fiber", "Int"),
    (r"dtv|directv|tv|video", "DTV"),
    (r"nl|lines?|phones?|wireless|byod", "NL"),
)


# Lines the sweep never puts on the board -- watches, wearables, tablets are
# not sales (Megan 2026-10-26, Raf 2026-10-27; sara.py drops them). A quantity
# part naming one is read but moves nothing: 'NL-4 NL wearable -2' moves 4 NL,
# not 6 (Milandi <- Ana Griffin, 11/12, form row 279).
NOT_A_SALE = r"\b(?:wearables?|watch(?:es)?|tablets?|ipads?)\b"


def _by_number(part: str) -> List[str]:
    """'new int 1 dtv 1' -> ['new int 1', 'dtv 1']; '1 int 2 dtv' ->
    ['1 int', '2 dtv']. With no comma/bar between products, each number
    closes its product (or opens it, when the answer starts with a number)."""
    if len(re.findall(r"\d+", part)) < 2:
        return [part]
    if re.match(r"\s*\d", part):
        return [c for c in re.split(r"(?=\b\d+\b)", part) if c.strip()]
    chunks = re.findall(r"\D*\d+", part)
    chunks[-1] += part[sum(map(len, chunks)):]   # words after the last number
    return chunks


def quantities(text: str, ticked: Dict[str, int], vague: bool = False
               ) -> Tuple[Dict[str, int], str]:
    """({metric: qty}, problem) from the quantity answer. problem != '' means
    it could not be read for sure -- the row is then not moved at all.
    vague: 'Other' was ticked too, so the answer may name products beyond the
    ticked ones (it must still cover every ticked one)."""
    raw = _clean(text)
    low = re.sub(r"\d+\s*gig\w*", " ", raw.lower())   # '1 gig' is a plan, not a count
    if re.fullmatch(r"\d+", low.strip()):
        if len(ticked) == 1 and not vague:
            return {next(iter(ticked)): int(low)}, ""
        return {}, "quantity %r does not say which product" % raw
    out: Dict[str, int] = {}
    covered = set()
    for part in (c for p in re.split(r"[|,;/\n]+", low) for c in _by_number(p)):
        if not part.strip():
            continue
        metric = next((m for w, m in QTY_WORDS
                       if re.search(r"\b(?:%s)\b" % w, part)), None)
        nums = re.findall(r"\d+", part)
        not_sale = re.search(NOT_A_SALE, part)
        if not_sale and len(nums) == 1:
            # 'NL wearable - 2': read, but moves nothing -- see NOT_A_SALE.
            covered.add(metric or "NL")
            continue
        if not nums and metric in ("Int", "Int Up", "DTV") and re.fullmatch(
                r"(?:new\s+)?(?:int\w*|fiber|dtv|directv|upg\w*(?:\s+int\w*)?)",
                part.strip(" -")):
            # 'New internet' with no number is one -- internet/DTV are one per
            # sale; lines with no count stay unread (form row 335, 2026-12-02).
            nums = ["1"]
        if metric is None or len(nums) != 1:
            return {}, "quantity %r: cannot read %r" % (raw, part.strip())
        covered.add(metric)
        if int(nums[0]):
            out[metric] = out.get(metric, 0) + int(nums[0])
    if (not set(ticked) <= covered) if vague else covered != set(ticked):
        return {}, ("quantity %r does not match the products ticked (%s)"
                    % (raw, ", ".join(sorted(ticked))))
    return out, ""


def form_metrics(t: Dict) -> Tuple[Dict[str, int], str]:
    """({metric: qty}, problem) for one form row: the ticked products, with
    the quantity answer when there is one."""
    m, unknown = products(t["product"], t["notes"])
    vague = any(u in VAGUE for u in unknown)
    unknown = [u for u in unknown if u not in VAGUE]
    if vague and t.get("qty") and not unknown:
        out, problem = quantities(t["qty"], m, vague=True)
        if problem or not out:
            return {}, "product %r: %s" % (t["product"], problem or "quantity names nothing")
        return out, ""
    if unknown or not m:
        return {}, "product %r not understood" % t["product"]
    if t.get("qty"):
        return quantities(t["qty"], m)
    return m, ""


def header_map(header: List[str]) -> Dict[str, int]:
    """{field: 0-based index}. Raises naming the header it could not find."""
    low = [_clean(h).lower() for h in header]
    out = {}
    for field, needle in HEADERS.items():
        idx = next((i for i, h in enumerate(low) if h.startswith(needle)), None)
        if idx is None:
            idx = next((i for i, h in enumerate(low) if needle in h), None)
        if idx is None and field in ("to", "from", "date", "product"):
            raise RuntimeError("the %r tab has no %r column any more -- headers "
                               "are: %s" % (FORM_TAB, needle, header))
        if idx is not None:
            out[field] = idx
    return out


def read_form(values: List[List[str]]) -> List[Dict]:
    """Every response as a dict, with its sheet row number."""
    if not values:
        return []
    hm = header_map(values[0])
    out = []
    for r, row in enumerate(values[1:], start=2):
        def get(f):
            i = hm.get(f)
            return _clean(row[i]) if i is not None and i < len(row) else ""
        if not any(_clean(v) for v in row):
            continue
        out.append({"row": r, "stamp": parse_stamp(get("stamp")), "to": get("to"), "from": get("from"),
                    "date_raw": get("date"), "date": parse_date(get("date")),
                    "product": get("product"), "customer": get("customer"),
                    "spm": get("spm"), "notes": get("notes"),
                    "qty": get("qty"), "kind": get("kind")})
    return out


def key(t: Dict) -> str:
    """Identity of ONE sale on the form. The timestamp is left out on purpose,
    so the same sale submitted twice is one sale, not two."""
    return "|".join([_norm(t["to"]), _norm(t["from"]), str(t["date"]),
                     _clean(t["product"]).lower(), _clean(t["spm"]).lower(),
                     _clean(t["customer"]).lower()])


def select(responses: List[Dict], day: dt.date, done: Dict[str, str],
           lookback: bool = False) -> Tuple[List[Dict], List[str], List[Dict]]:
    """(transfers to move, notes, late rows) for the closed day.

    A late row that is a CATCH-UP comes back in `late` with catchup=True and
    its metrics filled in, ready for plan() on its own day. With `lookback`,
    so does a row of an earlier day of `day`'s week that was sent in on time and
    never moved -- marked retry=True."""
    monday = day - dt.timedelta(days=day.weekday())
    todo, notes, late, seen = [], [], [], set()
    for t in responses:
        if is_bonus(t["to"]) or is_split(t) or is_self(t):
            continue
        if t["date"] is None:
            notes.append("form row %d: Date of Sale %r unreadable -- skipped"
                         % (t["row"], t["date_raw"]))
            continue
        k = key(t)
        if t["date"] != day:
            if (t["date"] < day and k not in done
                    and day - t["date"] <= dt.timedelta(days=CATCHUP_DAYS)):
                t = dict(t, key=k, catchup=False)
                retry = (lookback and t["date"] >= monday
                         and not missed_by_close(t))
                if (missed_by_close(t) or retry) and k not in seen:
                    seen.add(k)
                    t["retry"] = retry
                    t["metrics"], t["problem"] = form_metrics(t)
                    t["catchup"] = bool(t["metrics"]) and not t["problem"]
                late.append(t)
            continue
        if k in done:
            continue
        if k in seen:
            notes.append("form row %d: same sale as an earlier row (%s, %s, %s) "
                         "-- counted once" % (t["row"], t["to"], t["product"], t["spm"]))
            continue
        seen.add(k)
        t = dict(t, key=k)
        t["metrics"], problem = form_metrics(t)
        if problem or not t["metrics"]:
            notes.append("form row %d: %s -- not moved"
                         % (t["row"], problem or "nothing to move"))
            continue
        todo.append(t)
    return todo, notes, late


def own_spectrum(responses: List[Dict], day: dt.date,
                 done: Dict[str, str]) -> List[Dict]:
    """Spectrum rows a rep sent in for their OWN sale, sold earlier in `day`'s
    week. `day` itself is left out: Raf types Spectrum by hand and may not have
    got to it yet."""
    monday = day - dt.timedelta(days=day.weekday())
    return [t for t in responses
            if t["date"] is not None and monday <= t["date"] < day
            and is_self(t) and is_spectrum(t) and not is_bonus(t["to"])
            and not is_split(t) and key(t) not in done]


def own_missing(grid, day: dt.date, rows: List[Dict],
                alias_map: Optional[Dict[str, str]] = None) -> List[str]:
    """A note for each own_spectrum() row whose rep has nothing on the board
    that day. Never typed in from here: Raf could type it as well."""
    cols = B.day_blocks(grid).get(day.strftime("%A")) or {}
    names = fill.board_names(grid)
    notes = []
    for t in rows:
        r, _why = _row_for(grid, t["to"], names, alias_map)
        if r is not None and any(_num(B.cell(grid, r, c)) for c in cols.values()):
            continue
        notes.append("form row %d: %s sent in their OWN Spectrum sale (%s, sold %s) "
                     "on the transfers form, and it is not on the board -- nothing "
                     "to transfer, but the sale has to be typed in"
                     % (t["row"], t["to"], t["product"], day.strftime("%m/%d")))
    return notes


# --- planning the board -----------------------------------------------------
def _is_manager(name: str) -> bool:
    """FROM is a login the sweep never puts on the board (EXCLUDE_REPS).
    'JD Mascorro' is Joshua Mascorro: same last name, same first initial."""
    toks = _norm(name).split()
    if not toks:
        return False
    for ex in C.EXCLUDE_REPS:
        et = ex.lower().split()
        if et and et[-1] == toks[-1] and et[0][:1] == toks[0][:1]:
            return True
    return False


def _spelling_match(name: str, names: List[str]) -> Optional[str]:
    """The ONE board name that is the same name typed badly -- 'Pranish
    shresta' / 'kelvinton scar bough' -- judged with the spaces taken out.
    0.85 is the bar fill.near_matches uses for 'a typo or a missing letter';
    two candidates, or a runner-up close behind, is a guess and returns None."""
    import difflib
    want = _norm(name).replace(" ", "")
    if not want:
        return None
    scored = sorted(((difflib.SequenceMatcher(None, want, _norm(b).replace(" ", "")).ratio(), b)
                     for b in names), reverse=True)
    if not scored or scored[0][0] < 0.85:
        return None
    if len(scored) > 1 and scored[1][0] >= 0.85:
        return None
    return scored[0][1]


def _row_for(grid, name: str, names: List[str], alias_map) -> Tuple[Optional[int], str]:
    board_name, note = calc.match_name(name, names, alias_map)
    if not board_name:
        fixed = _spelling_match(name, names)
        if not fixed:
            return None, note
        board_name, note = fixed, "spelling %r read as %r" % (name, fixed)
    row, note2 = B.find_rep_row(grid, board_name)
    return row, note2 or note


def _num(v: str) -> Optional[int]:
    v = str(v or "").strip()
    if not v:
        return 0
    try:
        return int(float(v))
    except ValueError:
        return None


def plan(grid, day: dt.date, transfers: List[Dict],
         alias_map: Optional[Dict[str, str]] = None,
         prior: Optional[List[Dict]] = None
         ) -> Tuple[List[Dict], List[Dict], List[str]]:
    """(cell updates, moved transfers, notes). All-or-nothing per form row.

    `prior` = this day's form rows already moved by an earlier run: what they
    put on TO is not counted as "TO already has it". A row found already typed
    onto TO comes back in `moved` with already=True and no cell update."""
    cols = B.day_blocks(grid).get(day.strftime("%A"))
    if not cols:
        return [], [], ["no %s block on this tab -- nothing moved"
                        % day.strftime("%A")]
    names = fill.board_names(grid)
    cur: Dict[Tuple[int, int], Optional[int]] = {}

    def off(r) -> bool:
        # Roll call is judged per DAY: the 'X' sits in one cell of the block
        # (usually Int), and the whole day is a status day.
        return any(B.is_status(B.cell(grid, r, c)) for c in cols.values())

    def x_day(r) -> bool:
        # Only a plain 'X' is written over; any other status still blocks.
        found = [B.cell(grid, r, c).strip().upper() for c in cols.values()
                 if B.is_status(B.cell(grid, r, c))]
        return bool(found) and all(v == "X" for v in found)

    def clear_x(r):
        # TO's X day becomes a working day: every X in the block goes blank,
        # the other cells keep what they hold.
        for c in cols.values():
            if (r, c) in cur and cur[(r, c)] is not None:
                continue
            raw = B.cell(grid, r, c)
            cur[(r, c)] = 0 if raw.strip().upper() == "X" else _num(raw)

    def value(r, c):
        if (r, c) not in cur:
            raw = B.cell(grid, r, c)
            cur[(r, c)] = None if off(r) else _num(raw)
        return cur[(r, c)]

    # (row, metric) -> how much of the cell came from other transfers
    credit: Dict[Tuple[int, str], int] = {}
    for p in prior or []:
        r, _why = _row_for(grid, p["to"], names, alias_map)
        for m, qty in (p.get("metrics") or {}).items():
            if r is not None:
                credit[(r, m)] = credit.get((r, m), 0) + qty

    moved, notes = [], []
    for t in transfers:
        label = "row %d %s <- %s (%s)" % (t["row"], t["to"], t["from"], t["product"])
        to_row, why = _row_for(grid, t["to"], names, alias_map)
        if to_row is None:
            notes.append("%s: TO not on the board -- %s" % (label, why))
            continue
        manager = _is_manager(t["from"])
        from_row = None
        if not manager:
            from_row, why = _row_for(grid, t["from"], names, alias_map)
            if from_row is None:
                notes.append("%s: FROM not on the board -- %s" % (label, why))
                continue
            if from_row == to_row:
                notes.append("%s: TO and FROM are the same row -- nothing to move"
                             % label)
                continue

        if ((is_spectrum(t) or t.get("retry")) and from_row is not None
                and all(m in cols for m in t["metrics"])):
            on_to = all((value(to_row, cols[m]) or 0) - credit.get((to_row, m), 0) >= q
                        for m, q in t["metrics"].items())
            on_from = all((value(from_row, cols[m]) or 0) >= q
                          for m, q in t["metrics"].items())
            to_name = B.cell(grid, to_row, B.NAME_COL).strip()
            from_name = B.cell(grid, from_row, B.NAME_COL).strip()
            if on_to and on_from:
                notes.append("%s: NOT moved -- both %s and %s have it that day, "
                             "it may already be on %s"
                             % (label, to_name, from_name, to_name))
                continue
            if on_to and is_spectrum(t):
                for m, q in t["metrics"].items():
                    credit[(to_row, m)] = credit.get((to_row, m), 0) + q
                moved.append(dict(t, already=True, from_board=from_name,
                                  to_board=to_name))
                continue
            if (is_spectrum(t) and not t.get("retry") and not off(from_row)
                    and not any(value(from_row, c) for c in cols.values())):
                notes.append("%s: waiting -- %s's %s is not typed on the board yet"
                             % (label, from_name, day.strftime("%A")))
                continue

        problem = ""
        from_status = False
        to_x = False
        for m, qty in t["metrics"].items():
            c = cols.get(m)
            if not c:
                problem = "no %s column in the day block" % m
                break
            if value(to_row, c) is None:
                if not x_day(to_row):
                    problem = "%s's day carries a roll-call status" % t["to"]
                    break
                to_x = True
            if from_row is not None:
                have = value(from_row, c)
                if have is None:
                    # FROM did not work that day: the sweep skipped the row, so
                    # the sale is on nobody's -- plus only (see the docstring).
                    from_status = True
                    continue
                if have < qty:
                    problem = ("%s has %d %s on the board, the form moves %d"
                               % (B.cell(grid, from_row, B.NAME_COL).strip(),
                                  have, m, qty))
                    break
        if problem:
            notes.append("%s: NOT moved -- %s" % (label, problem))
            continue

        if from_status:
            from_row = None
        if to_x:
            clear_x(to_row)
        for m, qty in t["metrics"].items():
            c = cols[m]
            cur[(to_row, c)] = value(to_row, c) + qty
            credit[(to_row, m)] = credit.get((to_row, m), 0) + qty
            if from_row is not None:
                cur[(from_row, c)] = value(from_row, c) - qty
        if manager:
            src = "%s (manager login, not on the board)" % t["from"]
        elif from_status:
            src = "%s (off that day -- sale was on no row)" % t["from"]
        else:
            src = B.cell(grid, from_row, B.NAME_COL).strip()
        if to_x:
            notes.append("%s: moved -- wrote over %s's X" % (label, t["to"]))
        moved.append(dict(t, from_board=src,
                          to_board=B.cell(grid, to_row, B.NAME_COL).strip()))

    updates = []
    for (r, c), v in sorted(cur.items()):
        if v is None:
            continue
        new = str(v) if v else ""
        if new != B.cell(grid, r, c).strip():
            updates.append({"range": fill._a1(r, c), "values": [[new]]})
    return updates, moved, notes


# --- state ------------------------------------------------------------------
def load_state(path: Path = STATE_PATH) -> Dict[str, str]:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("done", {})
    except (OSError, ValueError):
        return {}


def load_hand_done(path: Path = HAND_DONE_PATH) -> Dict[str, str]:
    """Sales a person already moved on the board -- same shape as the state."""
    return load_state(path)


def save_state(done: Dict[str, str], path: Path = STATE_PATH) -> None:
    # Keep ~2 months: enough to never re-move a sale, small enough to read.
    cutoff = (dt.date.today() - dt.timedelta(days=60)).isoformat()
    done = {k: v for k, v in done.items() if v >= cutoff}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"done": done}, indent=1, sort_keys=True),
                    encoding="utf-8")


@contextlib.contextmanager
def board_lock(wait_s: float = 180, stale_s: float = 900):
    """One writer at a time: the morning slot and the watcher must not both read
    the same "before" and move a sale twice."""
    path = STATE_PATH.with_name("sale_transfers.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    until = time.time() + wait_s
    while True:
        try:
            os.close(os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > stale_s:
                    path.unlink()       # left behind by a run that died
                    continue
            except FileNotFoundError:
                continue
            if time.time() > until:
                raise RuntimeError("another sale_transfers run is still going")
            time.sleep(2)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


# --- alert ------------------------------------------------------------------
# A form row the run could not move goes to #claudecorrections-and-requests
# with Eve tagged (Eve 2026-09-25) -- a CHECK line in a log nobody opens is how
# 'Bas <- Paris' sat for a week. ONE THREAD PER WEEK (Mon-Sun, the board's
# week): the first problem opens it, every later one is a reply in it that tags
# Eve again, so none gets lost in a status line. Once per problem: ALERTED_PATH
# remembers what was already posted. Only from Lucy: anything in that channel
# goes out as Lucy, and a run from Windows would post as Evelyn.
EVE = "U088E2KJEV8"            # Evelyn Sobrino
INCIDENT_PREFIX = "sale_transfers_check_we"
ALERTED_PATH = STATE_PATH.with_name("sale_transfers_alerted.json")


def needs_person(note: str) -> bool:
    """A note about one form row that a person has to act on."""
    return ("row " in note and "[sandbox]" not in note
            and "counted once" not in note and "nothing to move" not in note
            and "wrote over" not in note and ": waiting -- " not in note)


def alert(problems: List[str], dry_run: bool = False) -> None:
    try:
        seen = json.loads(ALERTED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    new = [p for p in problems if p not in seen]
    if not new:
        return
    today = dt.date.today()
    sunday = today + dt.timedelta(days=(6 - today.weekday()))
    key = INCIDENT_PREFIX + sunday.strftime("%m%d")
    head = ("<@%s> Sales Board: %d sale transfer(s) from the form could not be "
            "moved -- please check" % (EVE, len(new)))
    body = ["- " + p for p in new] + [
        "", "Fix the form row (or the board), then: "
        "`python -m automations.alphalete_sales_board.sale_transfers "
        "--date <day of the sale> --apply`"]
    try:
        from automations.shared import incident_thread as inc
        if not dry_run and not inc.is_lucy():
            print("(alert NOT posted: this machine is not Lucy)\n  " + head)
            return
        got = inc.open_or_followup(
            key=key, title=head, body=body, label="Sale transfers",
            channel_line=("Sales Board: sale transfers that could not be moved "
                          "-- week ending %s" % sunday.strftime("%m/%d")),
            max_age_days=7, max_followups=1000, dry_run=dry_run)
        if got and not got.get("new"):
            # Same week, new problem: its own reply, Eve tagged again.
            if dry_run:
                print("[alert] DRY-RUN reply in %s:\n%s" % (got["ts"], "\n".join([head] + body)))
            else:
                inc._send(inc._client(), inc.CHANNEL, [head] + body,
                          thread_ts=got["ts"])
    except Exception as e:  # noqa: BLE001 -- an alert must never break the move
        print("alert failed: %s: %s" % (type(e).__name__, str(e)[:120]))
        return
    if dry_run:
        return
    stamp = dt.date.today().isoformat()
    seen.update({p: stamp for p in new})
    cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    ALERTED_PATH.parent.mkdir(parents=True, exist_ok=True)
    ALERTED_PATH.write_text(json.dumps(seen, indent=1, sort_keys=True),
                            encoding="utf-8")


# --- CLI --------------------------------------------------------------------
def _metrics_txt(m: Dict[str, int]) -> str:
    return ", ".join("%d %s" % (q, k) for k, q in m.items())


def _central_today() -> dt.date:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo("America/Chicago")).date()


def moved_into_closed_week(moved: List[Dict], today: Optional[dt.date] = None) -> bool:
    """A sale moved on a day before this week's Monday: last week's tab changed
    after the new tab copied its history."""
    today = today or _central_today()
    monday = today - dt.timedelta(days=today.weekday())
    return any(t.get("date") and t["date"] < monday for t in moved)


def sync_new_week() -> None:
    """EVERY correction to last week reaches the new week's tab too -- its
    history line, TOTALS and Last Week cells (Eve 2026-11-16). The Monday
    08:00 run did this already (deploy/sale_transfers.sh); a catch-up or a
    rerun on any other day did not. Re-reading is idempotent."""
    print("\nlast week's tab changed -- re-reading it into the new week's tab:")
    try:
        from automations.alphalete_sales_board import week_roll
        week_roll.main(["--sync-closed-week", "--apply"])
    except Exception as e:  # noqa: BLE001 -- the move itself already happened
        print("closed-week sync failed: %s: %s" % (type(e).__name__, str(e)[:200]))


def _move_day(gc, day: dt.date, todo: List[Dict], alias_map, apply: bool,
              prior: Optional[List[Dict]] = None) -> Tuple[List[Dict], List[str]]:
    """Plan (and with apply, write + record) one sale day's transfers."""
    live = fill.open_tab(day, gc)
    updates, moved, notes = plan(live.get_all_values(), day, todo, alias_map, prior)
    print("tab %r, %s: %d cell(s) to change"
          % (live.title, day.strftime("%A"), len(updates)))
    twin = fill.sandbox_twin(live, gc)
    twin_updates = []
    if twin is not None:
        twin_updates, _m, tnotes = plan(twin.get_all_values(), day,
                                        [t for t in todo if t["key"] in
                                         {x["key"] for x in moved}], alias_map, prior)
        notes += ["[sandbox] " + n for n in tnotes]
    if apply and updates:
        fill.apply(live, updates)
        if twin is not None and twin_updates:
            fill.apply(twin, twin_updates)
            print("mirrored %d cell(s) to %r" % (len(twin_updates), twin.title))
    if apply and moved:
        stamp = dt.date.today().isoformat()
        done = load_state()
        done.update({t["key"]: stamp for t in moved})
        save_state(done)
    return moved, notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="the day to close (YYYY-MM-DD); default yesterday")
    ap.add_argument("--apply", action="store_true", help="write the board")
    ap.add_argument("--force", action="store_true",
                    help="ignore the already-moved record (after a sweep --force)")
    a = ap.parse_args(argv)

    day = (dt.date.fromisoformat(a.date) if a.date
           else dt.date.today() - dt.timedelta(days=1))
    with (board_lock() if a.apply else contextlib.nullcontext()):
        return _run(day, a)


def _run(day: dt.date, a) -> int:
    from automations.recruiting_report.fill import _client
    gc = _client()

    # --force also drops the hand list: it follows a sweep --force, which
    # rewrote the day from SaraPlus and wiped the hand moves too.
    done = {} if a.force else dict(load_hand_done(), **load_state())
    form = gc.open_by_key(FORM_SHEET_ID).worksheet(FORM_TAB).get_all_values()
    responses = read_form(form)
    todo, notes, late = select(responses, day, done, lookback=True)

    def prior(d: dt.date) -> List[Dict]:
        """The form rows of day `d` an earlier run already moved."""
        return [dict(t, metrics=form_metrics(t)[0]) for t in responses
                if t["date"] == d and not is_bonus(t["to"]) and key(t) in done]

    print("Sale transfers for %s (%s): %d to move from the form"
          % (day.isoformat(), day.strftime("%A"), len(todo)))

    catchup = [t for t in late if t.get("catchup")]
    late = [t for t in late if not t.get("catchup")]
    own = own_spectrum(responses, day, done)
    alias_map: Dict[str, str] = {}
    if todo or catchup or own:
        try:
            from automations.alphalete_sales_board import aliases
            alias_map = aliases.load()
        except Exception as e:  # noqa: BLE001 -- the aliases tab is a nicety
            print("(aliases tab unreadable: %s -- config.NAME_MAP only)" % e)

    moved: List[Dict] = []
    if todo:
        m, n = _move_day(gc, day, todo, alias_map, a.apply, prior(day))
        moved += m
        notes += n
    # Catch-ups, each on its own day's block (and tab, if it was last week).
    for d, retry in sorted({(t["date"], bool(t.get("retry"))) for t in catchup}):
        rows = [t for t in catchup
                if (t["date"], bool(t.get("retry"))) == (d, retry)]
        print("%s %s (%s): %d form row(s) %s"
              % ("LOOK-BACK" if retry else "CATCH-UP", d.isoformat(),
                 d.strftime("%A"), len(rows),
                 "still not moved" if retry else "sent in after that day closed"))
        # What this same run already moved that day counts as moved too.
        before = prior(d) + [t for t in moved if t["date"] == d]
        try:
            m, n = _move_day(gc, d, rows, alias_map, a.apply, before)
        except RuntimeError as e:  # e.g. last week's tab is gone
            notes.append("catch-up %s: %s" % (d.isoformat(), e))
            continue
        moved += m
        # A look-back note keeps its first wording, so alert() knows it.
        notes += n if retry else ["[catch-up %s] %s" % (d.strftime("%m/%d"), x)
                                  for x in n]

    for d in sorted({t["date"] for t in own}):
        try:
            grid = fill.open_tab(d, gc).get_all_values()
        except RuntimeError as e:
            notes.append("own Spectrum sales %s: %s" % (d.isoformat(), e))
            continue
        notes += own_missing(grid, d, [t for t in own if t["date"] == d], alias_map)

    for t in moved:
        if t.get("already"):
            print("  DONE   form row %d: already typed on %s, nothing to move"
                  % (t["row"], t["to_board"]))
            continue
        print("  MOVED  %s: %s -> %s  [form row %d, %s, sold %s]"
              % (_metrics_txt(t["metrics"]), t["from_board"], t["to_board"],
                 t["row"], t["spm"] or "no SPM", t["date"].strftime("%m/%d")))
    problems = [n for n in notes if needs_person(n)]
    problems += ["form row %d: %s <- %s (sold %s): %s -- not moved"
                 % (t["row"], t["to"], t["from"], t["date_raw"], t["problem"])
                 for t in late if missed_by_close(t) and t.get("problem")]
    for n in notes:
        print("  CHECK  " + n)
    for t in late:
        why = ("%s -- NOT moved" % (t.get("problem") or "nothing to move")
               if missed_by_close(t) else
               # NOT "moved it": a row still missing from the record was
               # NOT moved -- the closing run CHECKed it (row 218, 10/16-18).
               "sent in before that day closed; the closing run handled it "
               "(see that day's CHECK lines if it is still not moved)")
        print("  LATE   form row %d: %s <- %s, %s on %s -- %s"
              % (t["row"], t["to"], t["from"], t["product"], t["date_raw"], why))
    if problems:
        alert(problems, dry_run=not a.apply)
    if a.apply and moved_into_closed_week([t for t in moved if not t.get("already")]):
        sync_new_week()
    if not a.apply:
        print("\npreview only -- re-run with --apply to write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
