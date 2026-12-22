"""AT&T's own order status (and FedEx's / UPS's) for every NDS line still
open -> the NDS Order Log tab's Shipping Status and Tracking Number columns.

Since 2026-12-10 (Carlos: "lets just remove the shipping notes column") the
sentence per order is no longer on the tab. The job still needs it -- which
order was checked longest ago, and the carrier's last real word when FedEx
walls a run -- so it lives in NOTES_FILE on the machine that runs this;
with_notes() lays it over the tab's rows. The history below is from when it
was a column.

Carlos 2026-11-11 pm: "we need a shipping notes column right next to the ship
date for all of these sales that say shipped ... whenever something is
shipped, you're always checking the status updates once a day and updating
it on here." So: every line in Shipped with no Delivered date, every morning,
whatever its age; the cell is REPLACED with today's reading.

Carlos 2026-11-11: "If it's been shipped for more than 3 days and it's still
in shipped status, go ahead and look up the order on AT&T's site and put in
the notes what you see." The SaraPlus feed shows nothing past the ship date
(Rajeshkanna Chandrakasan's order read "Shipped - InTransit" from 10/21 to
11/11), so the answer has to come from AT&T: att.com/orders/checkmyorder
takes the order number and ZIP, then asks for the e-mail address on the
order (both on the tab since 11/11: Zip off the Tableau export, Email off
the SaraPlus customer card) and shows the order's status and tracking.

Per order with at least one line Shipped for STALE_DAYS or more and no
Delivered date: look it up, keep the status / tracking / delivery lines of
what AT&T shows, and write "MM/DD AT&T: ..." in front of Notes on each of
those lines. A status AT&T already gave yesterday (same words) is not
written again; a lookup that fails writes nothing and says why in the log
(a screenshot lands in output/nds_metrics/att_<order>.png).

    python -m automations.nds_metrics.att_order_status            # plan + what AT&T shows, tab untouched
    python -m automations.nds_metrics.att_order_status --live     # writes the notes
    python -m automations.nds_metrics.att_order_status --limit 2 --order 99-717053512695236

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from automations.nds_metrics.run import OUT_DIR, REPO_ROOT

CHECK_URL = "https://www.att.com/orders/checkmyorder"
# The details page itself takes the three values in its address (seen 11/11
# after a lookup by hand): no form, no e-mail dialog, no overlays to fight.
DETAILS_URL = "https://www.att.com/acctmgmt/order/details?emailAddress={email}&orderId={order}&zipCode={zip}"
# FedEx's public tracking page: AT&T's page names the carrier and number, and
# FedEx says what AT&T's "Shipped" hides (11/11, Rajeshkanna: "couldn't be
# delivered and is returning to the shipper", three weeks in)
FEDEX_URL = "https://www.fedex.com/fedextrack/?trknbr={n}"
FEDEX_KEEP_RE = re.compile(r"deliver|on the way|return|currently in|exception|held|pick ?up|delay|"
                           r"label created|scheduled|new tracking|signature required|"
                           r"\b\d{1,2}/\d{1,2}/\d{4}\b|(january|february|march|april|may|june|july|august|"
                           r"september|october|november|december) \d{1,2}", re.I)
# the status sentence itself, ahead of anything else on the page
FEDEX_NOT_FOUND_RE = re.compile(r"can.t find that tracking number|no record of this tracking number|"
                                r"tracking number cannot be found", re.I)
FEDEX_STATUS_RE = re.compile(r"couldn.t be delivered|returning to the shipper|still on the way|is on the way|"
                             r"has been delivered|was delivered|^delivered\b|out for delivery|in transit|"
                             r"delivery exception|shipment exception|unable to deliver|ready for pickup|"
                             r"held at|new delivery date|label created|picked up|at local fedex", re.I)
FEDEX_NOISE_RE = re.compile(r"delivery manager|register or log in|view more details|get status updates|"
                            r"^#|^label created$|^on the way$|^delivered$|^delivery updated$|^returning to shipper$|"
                            r"we'll need someone|if you're not home|\?|^view |^how |^get |^manage |^track |"
                            r"^sign |^print|proof of delivery|photo", re.I)
PROFILE_DIR = REPO_ROOT / "automations" / "uploaded" / ".att_profile"
STALE_DAYS = 0                   # every Shipped line, every day (was 3 until 11/11 pm)
NOTE_TAG = "AT&T:"
COL_OUT = "Shipping Notes"       # the job's own memory, NOT a tab column since 12/10 (with_notes)
NOTES_FILE = Path.home() / ".config" / "recruiting-report" / "nds_att_order_notes.json"
COL_TRACK = "Tracking Number"    # the full number(s), linked (12/10)
FILL_MINUTES = 10                # the daily run's time for orders with no number yet
COL_STATUS = "Shipping Status"   # one carrier word per line, left of the notes (11/12 pm)
NAV_TIMEOUT_MS = 60_000
KEEP_RE = re.compile(r"shipp|deliver|transit|track|arriv|estimat|carrier|\bups\b|fedex|usps|"
                     r"status|on its way|out for|label|cancel|ordered on", re.I)
NOISE_RE = re.compile(r"cookie|privacy|feedback|sign in|skip navigation|chat|cart|search or|"
                      r"look up another order|shipping address|device protection|shop again|back up your device|"
                      r"^order status\s*\|?|number of items|^ordered$|^shipped$|^delivered$|"
                      r"check my status|confirm the status for orders|search as a guest|"
                      r"find an order or claim|view all my orders|order or claim$|zip code$|"
                      r"start search|let.s verify your info|please enter the email|email address$",
                      re.I)
# still on the lookup form (or back on it): nothing was looked up
LANDING_RE = re.compile(r"search as a guest|find an order or claim|let.s verify your info", re.I)
SHOT_TAB = "ATT Shot"
_FEDEX_SHOT_SENT = False            # the last lookup's page, base64-chunked on the control sheet
FAIL_RE = re.compile(r"couldn.t find|can.t find|unable to|doesn.t match|does not match|"
                     r"no (?:matching )?order|try again|something went wrong|not found", re.I)
TRACK_RE = re.compile(r"\b(1Z[0-9A-Z]{16}|\d{12,22})\b")
EMAIL_PROMPT_RE = re.compile(r"let.s verify your info|email address", re.I)


def _parse_date(v) -> Optional[dt.date]:
    s = str(v or "").strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _norm(s) -> str:
    return " ".join(str(s or "").split()).strip()


# --- what to look up ----------------------------------------------------------------

def _hdr(header: Sequence[str]) -> Dict[str, int]:
    return {_norm(h).lower(): i for i, h in enumerate(header)}


def _cell(row: Sequence[str], cols: Dict[str, int], name: str) -> str:
    i = cols.get(name.lower())
    return _norm(row[i]) if i is not None and i < len(row) else ""


JOB_NOTE_RE = re.compile(r"^\d\d/\d\d(?: AT&T)?: ")     # "12/10: Delivered Dec 9 · FedEx …": this job's words


def load_notes() -> Dict[str, str]:
    """{"<Wireless Order #>|<Line>": last reading}; {} when there is none yet."""
    try:
        return dict(json.loads(NOTES_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def save_notes(new: Dict[str, str]) -> None:
    """Merge `new` into the file (written whole, then swapped in)."""
    if not new:
        return
    notes = load_notes()
    notes.update(new)
    NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = NOTES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(notes, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(NOTES_FILE)


def with_notes(values: Sequence[Sequence[str]], notes: Optional[Dict[str, str]] = None) -> List[List[str]]:
    """The tab's values (header first) with the remembered Shipping Notes laid
    on as a last column -- in memory only. A tab that still has the column is
    returned as it is."""
    if not values:
        return []
    cols = _hdr(values[0])
    if COL_OUT.lower() in cols:
        return [list(r) for r in values]
    notes = load_notes() if notes is None else notes
    width = len(values[0])
    out = [list(values[0]) + [COL_OUT]]
    for r in values[1:]:
        r = list(r) + [""] * (width - len(r))
        out.append(r + [notes.get(note_key(_cell(r, cols, "Wireless Order #"), _cell(r, cols, "Line")), "")])
    return out


def note_key(order: str, line: str) -> str:
    return "%s|%s" % (_norm(order), _norm(line))


def notes_on_tab(values: Sequence[Sequence[str]]) -> Dict[str, str]:
    """This job's readings off a tab that still has the column, for the file."""
    cols = _hdr(values[0]) if values else {}
    if COL_OUT.lower() not in cols:
        return {}
    return {note_key(_cell(r, cols, "Wireless Order #"), _cell(r, cols, "Line")): _cell(r, cols, COL_OUT)
            for r in values[1:]
            if _cell(r, cols, "Wireless Order #") and JOB_NOTE_RE.match(_cell(r, cols, COL_OUT))}


# 11/27, Carlos: "lets check the status of all orders until they're marked
# delivered. On column Z you need to mark that column with one of these
# Status" -- then: "once its active the shipping status doesnt matter so if
# its marked delivered or active on tableau then it doesnt need to keep
# checking. Cancelled or disconnected same thing". So every line whose Line
# Status is still open (Shipped, Pending, Backordered, BYOD, Port..., blank)
# and whose Shipping Status is not Delivered; the one checked longest ago first.
DONE_LINE_STATUS = ("active", "delivered", "cancelled", "canceled", "disconnected", "returned")
RUN_MINUTES = 60                 # stop starting new orders after this; the rest go first tomorrow
RETRY_MINUTES = 12               # ... then up to this long re-asking FedEx about its "can't find" numbers


def _checked_on(notes: str, today: dt.date) -> dt.date:
    """The day the Shipping Notes cell was last written ('11/20: ...'),
    date.min when never."""
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})\b", notes or "")
    if not m:
        return dt.date.min
    try:
        d = dt.date(today.year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return dt.date.min
    return d if d <= today else d.replace(year=d.year - 1)


NOT_LEFT = ("backordered", "pending")             # Line Status: this phone has not left yet
DID_SHIP = ("shipped", "delivered", "active")     # ...and this line's box has


def _order_id(row: Sequence[str], cols: Dict[str, int]) -> str:
    return _cell(row, cols, "Wireless Order #") or _cell(row, cols, "DSI #")


def boxes_that_left(rows: Sequence[Sequence[str]], cols: Dict[str, int]) -> Set[Tuple[str, str]]:
    """(order, tracking number) of every package a shipped line is in."""
    return {(_order_id(r, cols), n) for r in rows
            if _cell(r, cols, "Line Status").lower() in DID_SHIP
            for n in split_numbers(_cell(r, cols, COL_TRACK))}


def not_in_box(row: Sequence[str], cols: Dict[str, int], boxes: Set[Tuple[str, str]]) -> List[str]:
    """The tracking numbers on this line that belong to the order's other
    phones: the line is still Backordered / Pending and a line that did ship
    has the same number. [] when none does -- then the feed is just behind."""
    if not _cell(row, cols, "Line Status").lower().startswith(NOT_LEFT):
        return []
    return [n for n in split_numbers(_cell(row, cols, COL_TRACK)) if (_order_id(row, cols), n) in boxes]


def known_delivered(header: Sequence[str], rows: Sequence[Sequence[str]], today: dt.date) -> Dict[str, str]:
    """{number: "FedEx 386…: Delivered 12/17/2026"} for packages the tab
    already shows delivered, so an order looked up again for a phone that has
    not shipped asks no carrier about the box that came. Only a single number
    with one clean, recent date that every line carrying it agrees on."""
    cols = _hdr(header)
    if COL_TRACK.lower() not in cols:
        return {}
    said: Dict[str, Set[str]] = {}
    boxes = boxes_that_left(rows, cols)
    for r in rows:
        nums = split_numbers(_cell(r, cols, COL_TRACK))
        if len(nums) == 1 and not not_in_box(r, cols, boxes):
            said.setdefault(nums[0], set()).add(_cell(r, cols, COL_STATUS))
    out = {}
    for n, words in said.items():
        m = re.match(r"Delivered ([A-Z][a-z]{2} \d{1,2})$", next(iter(words)))
        if len(words) != 1 or not m:
            continue
        d = _date_key(m.group(1), today)
        if 0 <= (today - d).days <= 60:
            out[n] = "%s %s: Delivered %d/%d/%d" % (carrier_of(n), n, d.month, d.day, d.year)
    return out


def stale_orders(header: Sequence[str], rows: Sequence[Sequence[str]], *, today: dt.date,
                 days: int = STALE_DAYS, any_status: bool = False,
                 until_delivered: bool = False) -> List[Dict]:
    """One entry per order with a line Shipped `days`+ days ago and no
    Delivered date: {order, zip, email, customer, rep, lines: [{row, line,
    ship_date, notes}]}. Orders without a ZIP or an e-mail are listed too,
    with 'why' set, so the log says what blocks them."""
    cols = _hdr(header)
    for need in ("Line Status", "Ship Date", "Delivered", "Wireless Order #",
                 "Zip", "Email", COL_OUT, COL_STATUS, "Customer", "Line", "Phone #"):
        if need.lower() not in cols:
            raise RuntimeError("NDS Order Log tab has no %r column -- header: %r"
                               % (need, list(header)))
    cutoff = today - dt.timedelta(days=days)
    by_order: Dict[str, Dict] = {}
    boxes = boxes_that_left(rows, cols)
    for n, r in enumerate(rows, start=2):           # sheet row numbers, header is 1
        sd = _parse_date(_cell(r, cols, "Ship Date"))
        if until_delivered and not any_status:
            if _cell(r, cols, "Line Status").strip().lower() in DONE_LINE_STATUS:
                continue
            if _parse_date(_cell(r, cols, "Delivered")):
                continue
            if _cell(r, cols, COL_STATUS).lower().startswith("delivered") \
                    and not not_in_box(r, cols, boxes):
                continue
        elif not any_status:
            if _cell(r, cols, "Line Status").lower() != "shipped":
                continue
            if _parse_date(_cell(r, cols, "Delivered")):
                continue
            # a Shipped line with no ship date at all is looked up too (11/11:
            # six of them a week old); with days > 0 only dated, old ones are
            if days > 0 and (sd is None or sd > cutoff):
                continue
        order = _cell(r, cols, "Wireless Order #")
        if not order:
            continue
        o = by_order.setdefault(order, {
            "order": order, "zip": _cell(r, cols, "Zip").lstrip("'"),
            "email": _cell(r, cols, "Email"), "customer": _cell(r, cols, "Customer"),
            "rep": _cell(r, cols, "Rep"), "lines": [], "why": "",
            "checked": dt.date.max})
        o["checked"] = min(o["checked"], _checked_on(_cell(r, cols, COL_OUT), today))
        o["lines"].append({"row": n, "line": _cell(r, cols, "Line"), "ship_date": _fmt(sd),
                           "notes": _cell(r, cols, COL_OUT), "status": _cell(r, cols, COL_STATUS),
                           "phone": _cell(r, cols, "Phone #"), "track": _cell(r, cols, COL_TRACK)})
    out = []
    for o in by_order.values():
        missing = [k for k in ("zip", "email") if not o[k]]
        o["why"] = ("no %s on the tab" % " / ".join(missing)) if missing else ""
        out.append(o)
    if until_delivered:
        out.sort(key=lambda o: (o["why"] != "", o["checked"], o["customer"]))
    else:
        out.sort(key=lambda o: (o["why"] != "", o["customer"]))
    return out


def delivered_from_column(header: Sequence[str], rows: Sequence[Sequence[str]]) -> List[Dict[str, object]]:
    """Lines the order log already dates in its Delivered column but whose
    Shipping Status does not say so yet: 'Delivered Nov 25', no lookup."""
    cols = _hdr(header)
    if "delivered" not in cols or COL_STATUS.lower() not in cols:
        return []
    names = {v: k for k, v in MONTHS.items()}
    out = []
    for n, r in enumerate(rows, start=2):
        d = _parse_date(_cell(r, cols, "Delivered"))
        cur = _cell(r, cols, COL_STATUS)
        if d and not cur.lower().startswith("delivered"):
            out.append({"row": n, "status": "Delivered %s %d" % (names[d.month], d.day)})
    return out


def _fmt(d: Optional[dt.date]) -> str:
    return d.strftime("%m/%d/%Y") if d else ""


# --- AT&T ------------------------------------------------------------------------------

def summarize(text: str) -> Dict[str, object]:
    """What AT&T's status page says, boiled down: the status/shipping lines
    (at most 6, each trimmed) and any tracking number."""
    lines = []
    seen = set()
    for raw in (text or "").splitlines():
        ln = _norm(raw)
        if not ln or len(ln) > 160 or NOISE_RE.search(ln) or not KEEP_RE.search(ln):
            continue
        key = ln.lower()
        if key in seen:
            continue
        seen.add(key)
        lines.append(ln[:110])
        if len(lines) >= 6:
            break
    tracking = ""
    trackings: List[str] = []
    for m in TRACK_RE.finditer(text or ""):
        at = text.rfind("\n", 0, m.start())
        ctx = text[max(0, at - 80): m.end() + 40].lower()
        if ("track" in ctx or m.group(1).startswith("1Z")) and m.group(1) not in trackings:
            trackings.append(m.group(1))
    tracking = trackings[0] if trackings else ""
    landing = bool(LANDING_RE.search(text or ""))
    failed = (bool(FAIL_RE.search(text or "")) and not lines) or landing
    if landing:
        lines = []
    return {"lines": lines, "tracking": tracking, "trackings": trackings, "failed": failed,
            "landing": landing}


SHIP_ON_RE = re.compile(r"^(shipped|delivered|ordered) on:\s*(.*)$", re.I)
CARRIER_RE = re.compile(r"^(fedex|ups|usps)\s+tracking:\s*([0-9A-Z]+)$", re.I)


def _short_date(s: str) -> str:
    """'Wed, Oct 21, 2026' -> 'Oct 21'."""
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", s or "")
    return "%s %s" % (m.group(1), m.group(2)) if m else _norm(s)


def shipments(text: str) -> List[Dict[str, str]]:
    """AT&T's details page as shipment blocks: each 'Shipped on:' /
    'Delivered on:' (or a lone 'Ordered on:') opens a block that gathers its
    status line and its carrier tracking numbers."""
    out: List[Dict[str, object]] = []
    cur: Optional[Dict[str, object]] = None
    lines = [_norm(l) for l in (text or "").splitlines()]
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = SHIP_ON_RE.match(ln)
        if m:
            kind, when = m.group(1).lower(), m.group(2).strip()
            if not when and i + 1 < len(lines) and re.match(r"^[A-Z][a-z]{2}, ", lines[i + 1]):
                when = lines[i + 1]
                i += 1
            cur = {"kind": kind, "date": _short_date(when), "status": "", "tracking": [], "lines": []}
            out.append(cur)
        elif cur is not None:
            lm = re.match(r"^Line \d+:\s*(?:x{3}\.x{3}\.|\D*)(\d{4})\s*$", ln, re.I)
            if lm:
                # a package reads: its lines, then its number. A line named
                # below the number opens a block of its own with no "Shipped
                # on:" head (12/19: a pending phone read as delivered with the
                # box above it) -- a package only if a number follows
                if cur["tracking"]:
                    cur = {"kind": "ordered", "date": next((b["date"] for b in out if b["kind"] == "ordered"), cur["date"]),
                           "status": "", "tracking": [], "lines": []}
                    out.append(cur)
                cur["lines"].append(lm.group(1))
                i += 1
                continue
            c = CARRIER_RE.match(ln)
            if c:
                cur["tracking"].append("%s %s" % (c.group(1).upper() if c.group(1).lower() != "fedex" else "FedEx", c.group(2)))
            elif not cur["status"] and re.search(r"on the way|arrived|delivered|cancel|return|delay|held|pick", ln, re.I) \
                    and not NOISE_RE.search(ln) and len(ln) < 120:
                cur["status"] = ln
        i += 1
    # 'Ordered on:' heads every page; it only counts as a block of its own
    # when nothing has shipped yet (its tracking numbers then belong to it),
    # or when it names a line and that line's number (12/19: a phone UPS was
    # already sending back still sat under "Ordered on:")
    if any(b["kind"] != "ordered" for b in out):
        out = [b for b in out if b["kind"] != "ordered" or (b["tracking"] and b["lines"])]
    return out


def waiting_lines(text: str) -> Set[str]:
    """The lines (last four digits) AT&T's page names outside every package
    while something else on the order has shipped: still backordered or
    pending. Empty when nothing shipped yet, or the page names no lines."""
    boxes = [b for b in shipments(text) if b["kind"] != "ordered" or b["tracking"]]
    inside = {n for b in boxes for n in b["lines"]}
    if not inside:
        return set()
    named = {m.group(1) for l in (text or "").splitlines()
             for m in [re.match(r"^Line \d+:\s*(?:x{3}\.x{3}\.|\D*)(\d{4})\s*$", _norm(l), re.I)] if m}
    return named - inside


def _last4(phone) -> str:
    return "".join(ch for ch in str(phone or "") if ch.isdigit())[-4:]


OUTLINE_RE = re.compile(r"^(shipped|delivered|ordered) on:|^line \d+:|tracking:|back ?order|pending|"
                        r"on the way|arrived|iphone|galaxy|pixel", re.I)


def page_outline(text: str) -> List[str]:
    """The details page as package heads, the lines named under them, devices
    and numbers, for --probe: which phone AT&T says is in which box."""
    return [l[:90] for l in (_norm(x) for x in (text or "").splitlines())
            if l and "@" not in l and OUTLINE_RE.search(l)][:60]


ADDRESS_HEAD_RE = re.compile(r"^shipping address\b|^ship(ping)? to\b", re.I)
ADDRESS_STOP_RE = re.compile(r"^(billing|payment|order summary|items?|line \d+|device|shipped|delivered|"
                             r"ordered|tracking|need help|questions)", re.I)


def shipping_address(text: str) -> List[str]:
    """--probe: the lines under the details page's "Shipping address" heading
    (Carlos 12/21: "give me the address for <customer>" -- no pull keeps it)."""
    lines = [_norm(x) for x in (text or "").splitlines()]
    lines = [l for l in lines if l]
    for i, l in enumerate(lines):
        if ADDRESS_HEAD_RE.search(l):
            rest = l[ADDRESS_HEAD_RE.search(l).end():].strip(" :")
            out = [rest] if rest else []
            for nxt in lines[i + 1:i + 7]:
                if ADDRESS_STOP_RE.search(nxt) or ADDRESS_HEAD_RE.search(nxt):
                    break
                out.append(nxt)
            if out:
                return out[:5]
    return []


def _status_word(s: str) -> str:
    low = (s or "").lower()
    if "attempt" in low or "unable to deliver" in low:
        # UPS 12/6: "Final Delivery Attempt Made" -- signature needed, the
        # package goes back to AT&T unless someone acts
        return "delivery attempt failed"
    if "return" in low:
        return "returning to shipper"
    if "arrived" in low or "was delivered" in low or low.startswith("delivered"):
        return "delivered"
    if "delay" in low or "new delivery date" in low:
        return "delayed"
    if "on the way" in low or "on its way" in low:
        return "on the way"
    if "cancel" in low:
        return "cancelled"
    if "held" in low or "pick" in low:
        return "held for pickup"
    if "no record" in low:
        return "no record at fedex yet"
    return _norm(s)[:40]


def shipment_trackings(text: str) -> List[str]:
    """Every "FedEx 879…" / "UPS 1Z…" on the page, carrier and number."""
    out: List[str] = []
    for sh in shipments(text):
        for t in sh["tracking"]:
            if t not in out:
                out.append(t)
    return out


MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug",
                                     "Sep", "Oct", "Nov", "Dec"), start=1)}
FEDEX_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})|"
                           r"(January|February|March|April|May|June|July|August|September|October|"
                           r"November|December) (\d{1,2}),? (\d{4})", re.I)


def _fedex_date(fx: str) -> str:
    """The date on FedEx's status, as 'Nov 3' (the page shows it as
    'Tuesday 11/3/2026' or 'November 3, 2026'); '' when none is shown."""
    m = FEDEX_DATE_RE.search(fx or "")
    if not m:
        return ""
    if m.group(1):
        mo, d = int(m.group(1)), int(m.group(2))
    else:
        mo, d = MONTHS.get(m.group(4)[:3].title(), 0), int(m.group(5))
    names = {v: k for k, v in MONTHS.items()}
    return "%s %d" % (names.get(mo, "?"), d)


def _date_key(label: str, today: dt.date) -> dt.date:
    """'Nov 3' -> a date (the year that puts it in the past year), for sorting."""
    m = re.match(r"([A-Z][a-z]{2}) (\d{1,2})", label or "")
    if not m or m.group(1) not in MONTHS:
        return dt.date.min
    d = dt.date(today.year, MONTHS[m.group(1)], int(m.group(2)))
    return d if d <= today + dt.timedelta(days=7) else dt.date(today.year - 1, d.month, d.day)


def package_lines(text: str, today: dt.date, carrier: Sequence[str] = ()) -> List[Dict[str, object]]:
    """One line per package, the carrier's word first (Carlos 11/12 on
    Christopher Cardinal: AT&T still said "on the way" for a package FedEx
    had delivered on 11/3). Each: {text, when, label} where `when` is the
    date of the status for sorting newest first."""
    fx = {}
    for c in carrier or ():
        m = re.match(r"(?:FedEx|UPS) (\w+): (.*)", c or "")    # UPS too since 12/6
        if m:
            fx[m.group(1)] = m.group(2)
    out = []
    for sh in shipments(text):
        labels = ["%s …%s" % (t.split()[0], t.split()[-1][-4:]) for t in sh["tracking"]]
        numbers = [t.split()[-1] for t in sh["tracking"]]
        label = ", ".join(labels)
        fx_text = next((fx[n] for n in numbers if n in fx and fx[n]), "")
        ship = str(sh["date"])
        if fx_text:
            word = _status_word(fx_text.split(" / ")[0])
            when = _fedex_date(fx_text)
            if word == "delivered":
                head, key = "Delivered %s" % (when or "(date not shown)"), when or ship
            elif word == "returning to shipper":
                head, key = "Returning to shipper, could not be delivered", when or ship
            elif word == "delayed":
                head, key = "Delayed, shipped %s" % ship, ship
            elif word == "delivery attempt failed":
                head, key = "Delivery attempt failed, shipped %s" % ship, ship
            elif word == "held for pickup":
                head, key = "Held for pickup, shipped %s" % ship, ship
            elif word == "on the way":
                head, key = "In transit, shipped %s" % ship, ship
            elif word == "no record at fedex yet":
                head, key = ("Shipped %s, FedEx has no record yet" % ship) if sh["kind"] == "shipped" \
                    else ("Ordered %s, label not scanned yet" % ship), ship
            else:
                head, key = "%s, shipped %s" % (word[:1].upper() + word[1:], ship), ship
            src = "carrier"
        else:
            kind = sh["kind"]
            if kind == "delivered":
                head, key, src = "Delivered %s" % ship, ship, "AT&T"
            elif kind == "shipped":
                carrier_name = labels[0].split()[0] if labels else ""
                head, key = "Shipped %s, %s not checked" % (ship, carrier_name or "carrier"), ship
                src = "AT&T"
            else:
                head, key, src = "Ordered %s, not shipped yet" % ship, ship, "AT&T"
        txt = head + ((" · " + label) if label else "")
        if src == "AT&T" and sh["kind"] != "ordered" and label:
            txt += " (per AT&T)"
        # the Shipping Status cell: the carrier's word alone (Carlos 11/12:
        # "only based off of what we get from the tracking number")
        if fx_text:
            status = {"delivered": "Delivered %s" % (when or ""), "returning to shipper": "Returning to shipper",
                      "delayed": "Delayed", "held for pickup": "Held for pickup", "on the way": "In transit",
                      "delivery attempt failed": "Delivery attempt failed",
                      "no record at fedex yet": "No record yet"}.get(word, word[:1].upper() + word[1:])
        else:
            status = "Not checked"
        out.append({"text": txt, "when": _date_key(key, today), "label": label,
                    "status": status.strip(), "lines": list(sh.get("lines") or [])})
    out.sort(key=lambda x: x["when"], reverse=True)
    return out


def status_from_clause(clause: str) -> str:
    """The Shipping Status word for one package line of the notes cell, so
    the status column always agrees with what the notes say after
    keep_fedex_from kept yesterday's real reading: 'Delivered Nov 3 · FedEx
    …8080 (as of 11/11)' -> 'Delivered Nov 3 (as of 11/11)'."""
    c = _norm(clause)
    asof = re.search(r"\((as of \d\d/\d\d)\)", c)
    tail = (" (%s)" % asof.group(1)) if asof else ""
    low = c.lower()
    if low.startswith("delivered"):
        m = re.match(r"delivered ([A-Z][a-z]{2} \d{1,2})", c, re.I)
        return ("Delivered %s" % m.group(1) if m else "Delivered") + tail
    m = re.match(r"(\d{1,2})/(\d{1,2})/\d{4}", c)          # 11/12's early form: the date line itself
    if m:
        names = {v: k for k, v in MONTHS.items()}
        return "Delivered %s %d%s" % (names.get(int(m.group(1)), "?"), int(m.group(2)), tail)
    if low.startswith("returning"):
        return "Returning to shipper" + tail
    if low.startswith("delayed"):
        return "Delayed" + tail
    if low.startswith("delivery attempt failed"):
        return "Delivery attempt failed" + tail
    if low.startswith("held"):
        return "Held for pickup" + tail
    if low.startswith("in transit"):
        return "In transit" + tail
    if "no record" in low or "label not scanned" in low:
        return "No record yet"
    if "not checked" in low:
        return "Not checked"
    if low.startswith(("ordered", "not shipped")):
        return NOT_SHIPPED_YET
    # 11/29: an order sitting at "Out for delivery, shipped Nov 27" kept a
    # blank status -- these two had no word of their own
    # (after the no-record / not-checked words, which outrank them)
    if low.startswith("out for delivery"):
        return "Out for delivery" + tail
    if low.startswith("shipped"):
        return "Shipped" + tail
    return ""


def status_for_line(body: str, packages: Sequence[Dict[str, object]], phone: str) -> str:
    """The status column for a tab line, read off the FINAL notes cell: the
    clause whose label matches the line's own package (AT&T names the lines
    in each package), else the first (newest) clause."""
    m = re.match(r"\d\d/\d\d: (.*)$", body or "")
    if not m:
        return ""
    clauses = m.group(1).split(" | ")
    last4 = "".join(ch for ch in str(phone or "") if ch.isdigit())[-4:]
    label = ""
    for pk in packages:
        if last4 and last4 in (pk.get("lines") or []):
            label = str(pk.get("label") or "")
            break
    pick = next((c for c in clauses if label and label.split(",")[0].strip() in c), clauses[0] if clauses else "")
    return status_from_clause(pick)


def line_status(packages: Sequence[Dict[str, object]], phone: str) -> str:
    """The Shipping Status for one tab line: the package AT&T names that line
    in (by the number's last four digits); when AT&T names none, the newest
    package's word; '' when nothing was read."""
    last4 = "".join(ch for ch in str(phone or "") if ch.isdigit())[-4:]
    for pk in packages:
        if last4 and last4 in (pk.get("lines") or []):
            return str(pk.get("status") or "")
    return str(packages[0].get("status") or "") if packages else ""


def short_text(text: str, today: dt.date, carrier: Sequence[str] = ()) -> str:
    """The cell: one line per package, newest status first, today's date in
    front. 'Delivered Nov 3 · FedEx …2830' / 'In transit, shipped Nov 9 ·
    FedEx …4300' / 'Shipped Nov 9, UPS not checked · UPS …4036 (per AT&T)'."""
    lines = package_lines(text, today, carrier)
    if not lines:
        return ""
    return "%s: %s" % (today.strftime("%m/%d"), " | ".join(l["text"] for l in lines))


TRACK_URLS = {
    "FedEx": "https://www.fedex.com/fedextrack/?trknbr={n}",
    "UPS": "https://www.ups.com/track?loc=en_US&tracknum={n}",
    "USPS": "https://tools.usps.com/go/TrackConfirmAction?tLabels={n}",
}


def carrier_of(number: str) -> str:
    """UPS numbers start 1Z; USPS's are 20+ digits starting 9; the rest of
    what AT&T ships with is FedEx."""
    n = str(number or "").upper()
    if n.startswith("1Z"):
        return "UPS"
    return "USPS" if len(n) >= 20 and n.startswith("9") else "FedEx"


def split_numbers(cell: str) -> List[str]:
    """The full numbers in a Tracking Number cell ('879…, 1Z…'), once each."""
    out: List[str] = []
    for m in TRACK_RE.finditer(str(cell or "")):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def tracking_cell(numbers: Sequence[str]) -> dict:
    """The Tracking Number cell: the full number(s), each a link that opens on
    the carrier's own page (Carlos 2026-12-10)."""
    text = ", ".join(numbers or ())
    if not text:
        return {}
    blue = {"red": 0.07, "green": 0.33, "blue": 0.8}
    runs, at = [], 0
    for n in numbers:
        runs.append({"startIndex": at, "format": {
            "link": {"uri": TRACK_URLS[carrier_of(n)].format(n=n)},
            "foregroundColor": blue, "underline": True}})
        at += len(n)
        if at < len(text):                  # a run may not start at the end
            runs.append({"startIndex": at, "format": {}})
        at += 2
    return {"userEnteredValue": {"stringValue": text}, "textFormatRuns": runs}


def numbers_for_line(text: str, phone: str) -> List[str]:
    """The tracking number(s) for one line: the package(s) AT&T's page names
    the line in (last four digits of its phone number), none for a line it
    names as not shipped, else every package on the order."""
    last4 = _last4(phone)
    if last4 in waiting_lines(text):
        return []
    ships = shipments(text)
    mine = [sh for sh in ships if last4 and last4 in (sh.get("lines") or [])]
    out: List[str] = []
    for sh in mine or ships:
        for t in sh["tracking"]:
            n = t.split()[-1]
            if n not in out:
                out.append(n)
    return out


def keep_fedex_from(body: str, prev: str) -> str:
    """When today's line for a package says the carrier was not checked but
    yesterday's cell had the carrier's word for the same package, yesterday's
    line stays, marked with its date: FedEx walls a long run and would
    otherwise turn "Delivered Nov 3" back into "Shipped Nov 2, FedEx not
    checked" (Rajeshkanna, 11/11 evening; Christopher Cardinal, 11/12)."""
    if not body or not prev:
        return body
    m = re.match(r"(\d\d/\d\d): (.*)$", body)
    pm = re.match(r"(\d\d/\d\d): (.*)$", prev)
    if not m or not pm:
        return body
    weak = ("not checked", "no record yet", "label not scanned")
    prev_by_pkg = {}
    for clause in pm.group(2).split(" | "):
        k = re.search(r"((?:FedEx|UPS|USPS) …\w+)", clause)
        if k and not any(w in clause for w in weak) and "(per AT&T)" not in clause:
            prev_by_pkg[k.group(1)] = clause
    out = []
    for clause in m.group(2).split(" | "):
        k = re.search(r"((?:FedEx|UPS|USPS) …\w+)", clause)
        if k and any(w in clause for w in weak) and k.group(1) in prev_by_pkg:
            old = prev_by_pkg[k.group(1)]
            out.append(old if "(as of " in old else old + " (as of %s)" % pm.group(1))
        else:
            out.append(clause)
    return "%s: %s" % (m.group(1), " | ".join(out))


def note_text(summary: Dict[str, object], today: dt.date, carrier: Sequence[str] = ()) -> str:
    parts = [l for l in (summary.get("lines") or []) if not l.lower().startswith("fedex tracking")]
    for n in (summary.get("trackings") or ([summary["tracking"]] if summary.get("tracking") else [])):
        parts.append("tracking %s" % n)
    parts.extend(c for c in carrier if c)
    return "%s %s %s" % (today.strftime("%m/%d"), NOTE_TAG, "; ".join(parts))


def _dismiss_overlays(page, log=print) -> None:
    """The cookie banner and the "Andi" assistant panel sit over the page
    (seen in the 11/11 page shot); their close / opt-out controls are
    clicked when present so nothing covers the form."""
    import re as _re
    for name in (_re.compile(r"^close$", _re.I), _re.compile(r"opt out|reject|decline", _re.I)):
        try:
            btns = page.get_by_role("button", name=name)
            n = btns.count()
            for i in range(min(n, 3)):
                b = btns.nth(i)
                if b.is_visible():
                    b.click(timeout=3_000)
                    page.wait_for_timeout(600)
        except Exception:  # noqa: BLE001
            continue


def _dismiss_fedex_cookies(page) -> None:
    """FedEx's cookie banner sits over the bottom of the page; the privacy
    choice is taken once per session so it stops covering anything."""
    import re as _re
    try:
        b = page.get_by_role("button", name=_re.compile(r"reject optional cookies", _re.I))
        if b.count() and b.first.is_visible():
            b.first.click(timeout=3_000)
            page.wait_for_timeout(500)
    except Exception:  # noqa: BLE001
        pass


def fedex_status(page, number: str, log=print) -> str:
    """What FedEx's tracking page says about one package, in a line or two.
    FedEx fills the result in by script and only in a VISIBLE browser (a
    headless one gets the empty frame, 11/11); the first visit of a run is
    slow, so a page that shows no status is loaded once more."""
    text = ""
    for attempt in (1, 2):
        try:
            page.goto(FEDEX_URL.format(n=number), wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            try:
                # the page is script-built: wait for its status words (or its
                # "can't find" notice), not for the network
                page.wait_for_function(
                    """() => /currently in|on the way|delivered|returning|label created|signature|exception|"""
                    """can.t find that tracking number/i.test(document.body ? document.body.innerText : '')""",
                    timeout=30_000 if attempt == 1 else 20_000)
            except Exception:  # noqa: BLE001
                pass
            _dismiss_fedex_cookies(page)
            page.wait_for_timeout(1500)
            text = page.evaluate("() => (document.body.innerText || '')")
        except Exception as e:  # noqa: BLE001
            log("    (FedEx %s: page failed: %s)" % (number, type(e).__name__))
            return ""
        if FEDEX_NOT_FOUND_RE.search(text or ""):
            # AT&T lists the number before FedEx has scanned the label: an
            # answer, not a blank (11/12: every "blank" page of a full pass
            # was this notice, and the six-blank stop then skipped the rest).
            # FedEx serves the SAME notice when it throttles (a number found
            # at 12:41 was "not found" at 12:49), so it is asked once more
            # after a pause, and a real reading from an earlier day outranks
            # it on the tab (keep_fedex_from).
            if attempt == 1:
                log("    (FedEx %s: 'can't find' -- asking once more in 15s)" % number)
                page.wait_for_timeout(15_000)
                continue
            log("    (FedEx %s: no record at FedEx yet)" % number)
            return "FedEx %s: No record at FedEx yet (label not scanned)" % number
        if FEDEX_KEEP_RE.search(text or "") and len(text or "") > 800:
            break
        log("    (FedEx %s: nothing yet on try %d)" % (number, attempt))
    lines = [_norm(l) for l in (text or "").splitlines()]
    lines = [l for l in lines if l and len(l) <= 170 and not FEDEX_NOISE_RE.search(l)]
    kept, seen = [], set()
    # FedEx shows a delivered package as the word "Delivered" over a date
    # line ("Tuesday 11/3/2026 at 2:48 pm") and a "Signed for by" line; the
    # bare word is also the rail's step label (noise), so the state is read
    # off that shape and put first (Christopher Cardinal 11/12: the cell read
    # "11/03/2026 at 2:48 pm, shipped Nov 2")
    m = re.search(r"\bDelivered\b[^\n]*\n\s*((?:[A-Za-z]+,?\s+)?\d{1,2}/\d{1,2}/\d{4}[^\n]*|"
                  r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                  r"\s+\d{1,2},?\s+\d{4}[^\n]*)", text or "")
    if m or re.search(r"signed for by", text or "", re.I):
        kept.append(("Delivered " + _norm(m.group(1))) if m else "Delivered")
        seen.add(kept[0].lower())
    # the status sentence first ("The package couldn't be delivered and is
    # returning to the shipper"), then "Currently in X" and the rest
    for pick in (lambda l: FEDEX_STATUS_RE.search(l), lambda l: l.lower().startswith("currently in"),
                 lambda l: FEDEX_KEEP_RE.search(l)):
        for ln in lines:
            if ln.lower() in seen or not pick(ln):
                continue
            seen.add(ln.lower())
            kept.append(ln[:120])
            if len(kept) >= 3:
                break
        if len(kept) >= 3:
            break
    if not kept:
        # what FedEx's page did show, so a wall (consent, "enable JavaScript",
        # a bot check) is visible in the log -- 683 chars and no status on
        # every package on 11/11
        shown = " / ".join(_norm(l) for l in (text or "").splitlines() if _norm(l))[:400]
        log("    (FedEx %s: no status read -- %d chars: %s)" % (number, len(text or ""), shown))
        try:
            png = page.screenshot(full_page=True)
            (OUT_DIR / ("fedex_%s.png" % number)).write_bytes(png)
            # the first blank page of a run goes to the control sheet so the
            # wall FedEx puts up can be looked at (11/12: every full pass
            # read blanks from its first FedEx number on, single runs work)
            global _FEDEX_SHOT_SENT
            if not _FEDEX_SHOT_SENT:
                from automations.rc_contact_sync.status_probe import _upload_shot
                _upload_shot(png, "FedEx Shot", log=log)
                _FEDEX_SHOT_SENT = True
        except Exception as e:  # noqa: BLE001
            log("    (FedEx page shot failed: %s)" % type(e).__name__)
        return ""
    return "FedEx %s: %s" % (number, " / ".join(kept))


UPS_URL = "https://www.ups.com/track?loc=en_US&tracknum={n}&requester=ST/trackdetails"
UPS_DAY_RE = re.compile(r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+"
                        r"(January|February|March|April|May|June|July|August|September|October|"
                        r"November|December)\s+(\d{1,2})$", re.I)


def parse_ups(text: str, number: str, today: Optional[dt.date] = None) -> str:
    """UPS's tracking page, boiled down the way fedex_status does FedEx:
    'UPS 1Z…: Delivered 12/5/2026 / Left at the Residential' or 'UPS 1Z…:
    Final Delivery Attempt Made / We were unable to deliver … / Last location
    ARLINGTON, TX …'. UPS puts the state as the line right above the number
    ('Delivered check_circle'); '' when the page shows none. Until 12/6 UPS
    numbers were never looked up and the tab kept AT&T's "not shipped yet"
    for a package UPS had out for delivery (Carlos)."""
    today = today or dt.date.today()
    lines = [_norm(l) for l in (text or "").splitlines()]
    lines = [l for l in lines if l]
    try:
        i = next(k for k, l in enumerate(lines) if l.upper() == number.upper())
    except StopIteration:
        return ""
    if i == 0:
        return ""
    head = re.sub(r"(\s+[a-z]+(?:_[a-z]+)+|\s+check_circle)$", "", lines[i - 1]).strip()
    if not head or head.lower().startswith("tracking no"):
        return ""
    kept = []
    if head.lower().startswith("delivered"):
        when, how = "", ""
        for k in range(i + 1, min(i + 12, len(lines))):
            m = UPS_DAY_RE.match(lines[k])
            if m:
                d = dt.date(today.year, MONTHS[m.group(1)[:3].title()], int(m.group(2)))
                if d > today + dt.timedelta(days=7):
                    d = dt.date(today.year - 1, d.month, d.day)
                when = "%d/%d/%d" % (d.month, d.day, d.year)
                nxt = lines[k + 1] if k + 1 < len(lines) else ""
                how = nxt if nxt.lower() not in ("at", "delivered to") else ""
                break
        kept.append(("Delivered " + when).strip())
        if how:
            kept.append(how[:120])
    else:
        kept.append(head)
        for label in ("latest update", "estimated delivery", "last location:"):
            k = next((k for k, l in enumerate(lines) if l.lower().startswith(label)), None)
            if k is None:
                continue
            rest = lines[k][len(label):].strip(" :")
            val = rest or (lines[k + 1] if k + 1 < len(lines) else "")
            if val:
                kept.append(("Last location " + val if label.startswith("last") else val)[:120])
    return "UPS %s: %s" % (number, " / ".join(kept))


def ups_status(page, number: str, log=print) -> str:
    """What UPS's tracking page says about one package ('' when unread)."""
    try:
        page.goto(UPS_URL.format(n=number), wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        try:
            page.wait_for_function(
                "n => (document.body ? document.body.innerText : '').indexOf(n) >= 0",
                arg=number, timeout=30_000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(2500)
        text = page.evaluate("() => ((document.querySelector('main') || document.body).innerText || '')")
    except Exception as e:  # noqa: BLE001
        log("    (UPS %s: page failed: %s)" % (number, type(e).__name__))
        return ""
    got = parse_ups(text, number)
    if not got:
        shown = " / ".join(_norm(l) for l in (text or "").splitlines() if _norm(l))[:300]
        log("    (UPS %s: no status read -- %d chars: %s)" % (number, len(text or ""), shown))
    return got


def lookup(page, order: str, zip_code: str, email: str, log=print) -> Dict[str, object]:
    """One guest lookup on AT&T's page; returns summarize()'s dict plus
    'text' (the page) and 'error' (why it could not be read). The details
    address is opened straight away; the form is the fallback when that
    lands back on the lookup page."""
    import re as _re
    from urllib.parse import quote
    try:
        page.goto(DETAILS_URL.format(email=quote(email), order=quote(order), zip=quote(zip_code)),
                  wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        try:
            page.wait_for_load_state("networkidle", timeout=12_000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(2500)
        text = page.evaluate("() => (document.querySelector('main') || document.body).innerText || ''")
        s = summarize(text)
        if s["lines"] and not s["failed"] and shipments(text):
            s["text"] = text
            s["error"] = ""
            return s
        log("    (details address did not show a status -- trying the form)")
    except Exception as e:  # noqa: BLE001
        log("    (details address failed: %s -- trying the form)" % type(e).__name__)
    page.goto(CHECK_URL, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    try:
        page.wait_for_load_state("networkidle", timeout=20_000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    _dismiss_overlays(page, log)
    try:
        page.get_by_role("textbox", name=_re.compile(r"order", _re.I)).first.fill(order, timeout=15_000)
        zipbox = page.get_by_role("textbox", name=_re.compile(r"zip", _re.I)).first
        zipbox.fill(zip_code, timeout=15_000)
        page.get_by_role("button", name=_re.compile(r"start search|search", _re.I)).first.click(timeout=15_000)
    except Exception as e:  # noqa: BLE001
        return {"lines": [], "tracking": "", "failed": True, "text": "",
                "error": "lookup form not usable: %s: %s" % (type(e).__name__, str(e)[:140])}
    page.wait_for_timeout(2500)
    # the e-mail step ("Let's verify your info"). 11/11 on Lucy 2 (headless):
    # the form stayed put after the click -- the screenshot showed the order
    # and ZIP filled and nothing else -- so Enter in the ZIP box is tried too.
    box = page.get_by_role("textbox", name=_re.compile(r"e-?mail", _re.I)).first
    prompted = False
    for attempt in ("click", "enter"):
        try:
            box.wait_for(timeout=12_000)
            prompted = True
            break
        except Exception:  # noqa: BLE001
            if attempt == "click":
                log("    (no e-mail prompt after the click -- pressing Enter in the ZIP box)")
                try:
                    zipbox.press("Enter", timeout=5_000)
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(2500)
    if prompted:
        try:
            box.fill(email, timeout=10_000)
            page.get_by_role("button", name=_re.compile(r"see details|continue|submit", _re.I)).first.click(timeout=10_000)
        except Exception as e:  # noqa: BLE001
            log("    (e-mail prompt could not be answered: %s)" % type(e).__name__)
    else:
        log("    (no e-mail prompt: the search never returned)")
    try:
        page.wait_for_load_state("networkidle", timeout=30_000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(4000)
    try:
        text = page.evaluate("() => (document.querySelector('main') || document.body).innerText || ''")
    except Exception as e:  # noqa: BLE001
        text = ""
        log("    (page text unreadable: %s)" % type(e).__name__)
    s = summarize(text)
    s["text"] = text
    s["error"] = ""
    if not s["failed"] and s["lines"] and not shipments(text):
        s["failed"] = True                  # words like "Check status" with no order on the page
    if s["failed"] or not s["lines"]:
        m = FAIL_RE.search(text or "")
        if s.get("landing"):
            s["error"] = "still on the lookup form -- the search never returned a status (%s)" % (
                "e-mail prompt seen" if EMAIL_PROMPT_RE.search(text or "") else "no e-mail prompt")
        elif m:
            s["error"] = "AT&T: %s" % _norm(text[max(0, m.start() - 40): m.end() + 80])
        else:
            s["error"] = "no status lines on the page (%d chars)" % len(text or "")
        log("    page said: %s" % " / ".join(
            _norm(l) for l in (text or "").splitlines() if _norm(l) and not NOISE_RE.search(l))[:600])
    return s


WEAK_STATUS = ("", "Not checked", "No record yet")
NOT_SHIPPED_YET = "Not shipped yet"


def note_for_line(body: str, packages: Sequence[Dict[str, object]], phone: str, waiting: Set[str]) -> str:
    """The remembered note of one line: its own package first (status_sync
    reads the first one the next morning), or that it has not shipped."""
    m = re.match(r"(\d\d/\d\d): (.*)$", body or "")
    last4 = _last4(phone)
    if not m or not last4:
        return body
    if last4 in waiting:
        return "%s: %s" % (m.group(1), NOT_SHIPPED_YET)
    label = next((str(pk.get("label") or "") for pk in packages if last4 in (pk.get("lines") or [])), "")
    key = label.split(",")[0].strip()
    clauses = m.group(2).split(" | ")
    if key:
        clauses.sort(key=lambda c: key not in c)
    return "%s: %s" % (m.group(1), " | ".join(clauses))


def status_sync(header: Sequence[str], rows: Sequence[Sequence[str]]) -> List[Dict[str, object]]:
    """Lines whose Shipping Status should follow their Shipping Notes: a
    line that left Shipped (delivered, activated) keeps yesterday's note and
    is never looked up again, so its status stayed blank (25 lines on 11/12
    pm), and a weak status beside a note that holds a real reading. Returns
    [{row, status}] -- no browser, no lookup, the cell's own words."""
    cols = _hdr(header)
    i_n, i_s = cols.get(COL_OUT.lower()), cols.get(COL_STATUS.lower())
    if i_n is None or i_s is None:
        return []
    out = []
    for n, r in enumerate(rows, start=2):
        notes = r[i_n] if i_n < len(r) else ""
        cur = (r[i_s] if i_s < len(r) else "").strip()
        if not notes.strip():
            continue
        m = re.match(r"\d\d/\d\d(?: AT&T)?: (.*)$", notes.strip())
        if not m:
            continue
        want = status_from_clause(m.group(1).split(" | ")[0])
        if not want or want == cur:
            continue
        if cur.lower().startswith("delivered") and _parse_date(_cell(r, cols, "Delivered")):
            continue                      # the Delivered column said so (delivered_from_column); an older
                                          # note would flip it back and forth, one run to the next
        if want == NOT_SHIPPED_YET and cur not in WEAK_STATUS:
            continue                      # an old "not shipped" never undoes what came after it
        if cur not in WEAK_STATUS and want.split(" (")[0] in WEAK_STATUS:
            continue                      # a real word is never downgraded
        out.append({"row": n, "status": want})
    return out


def needs_fedex_recheck(o: Dict[str, object]) -> bool:
    """An order the morning pass left on FedEx's "no record" for any line."""
    return any("fedex has no record" in (ln.get("notes") or "").lower()
               or (ln.get("status") or "").strip() == "No record yet"
               for ln in o.get("lines") or [])


# 12/14: the run sat ~15 minutes on ONE order until the 75-minute stop killed
# it. Page loads have time limits, but reading a page's text has none, so a
# browser that stops answering there waits forever. Every page step now has a
# limit: past it this run's own browsers are closed, the order is left for the
# next run, and the pass goes on in new windows.
LOOKUP_MAX_S = 300
CARRIER_MAX_S = 240


class StuckPage(RuntimeError):
    """A page step went past its limit and its browser was closed."""


def own_browser_pids(ps_text: str, me: int) -> List[int]:
    """Browser processes started by process `me`, children of children too,
    out of `ps -axo pid=,ppid=,command=`. Nobody else's browser is listed."""
    kids: Dict[int, List[int]] = {}
    cmd: Dict[int, str] = {}
    for line in (ps_text or "").splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            continue
        pid, ppid = int(parts[0]), int(parts[1])
        kids.setdefault(ppid, []).append(pid)
        cmd[pid] = parts[2]
    out, todo, seen = [], [me], {me}
    while todo:
        for pid in kids.get(todo.pop(), []):
            if pid in seen:
                continue
            seen.add(pid)
            todo.append(pid)
            if re.search(r"--(?:user-data-dir|type)=", cmd[pid]):
                out.append(pid)
    return out


def _close_own_browsers() -> int:
    """Kill this run's browsers from outside; a hung one ignores close().
    0 on Windows (no ps), where the step just keeps waiting as before."""
    if os.name == "nt":
        return 0
    ps = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, timeout=20)
    n = 0
    for pid in own_browser_pids(ps.stdout.decode("utf-8", "replace"), os.getpid()):
        try:
            os.kill(pid, signal.SIGKILL)
            n += 1
        except OSError:
            pass
    return n


@contextlib.contextmanager
def page_limit(seconds: float, what: str, log=print, close=_close_own_browsers):
    """Give one page step `seconds`; past that, close the browsers and raise
    StuckPage once the step lets go (also when the step swallowed the error)."""
    fired = threading.Event()

    def _fire():
        fired.set()
        try:
            n = close()
            log("    (%s: no answer in %ds -- closed this run's browser, %d process(es))" % (what, seconds, n))
        except Exception as e:  # noqa: BLE001
            log("    (%s: no answer in %ds, and the browser could not be closed: %s)"
                % (what, seconds, type(e).__name__))
    t = threading.Timer(seconds, _fire)
    t.daemon = True
    t.start()
    try:
        yield
    except Exception as e:  # noqa: BLE001
        if fired.is_set():
            raise StuckPage(what) from e
        raise
    finally:
        t.cancel()
    if fired.is_set():
        raise StuckPage(what)


def _private_fedex(p, headless: bool, log=print):
    """A PRIVATE window for FedEx -- no saved cookies or history (Carlos
    2026-12-04: "try opening up like a Chrome site in private"). The AT&T
    pages keep the saved profile; FedEx walled that profile on 12/4, every
    lookup "can't find" even for packages it had delivered, and reopening the
    profile brought the same cookies back. Real Chrome when the machine has
    it, else the bundled browser. Returns (browser, context, page)."""
    try:
        b = p.chromium.launch(channel="chrome", headless=headless)
    except Exception as e:  # noqa: BLE001 -- no Chrome installed
        log("    (FedEx private window: no Chrome (%s) -- bundled browser)" % type(e).__name__)
        b = p.chromium.launch(headless=headless)
    c = b.new_context(viewport={"width": 1400, "height": 1000})
    return b, c, c.new_page()


def fedex_test(numbers: Sequence[str], *, headless: bool = True, fresh_each: bool = False, log=print) -> int:
    """READ-ONLY: read FedEx numbers in a fresh private window, 20 s apart,
    and print what FedEx says -- to tell a wall from a real "no record"."""
    from patchright.sync_api import sync_playwright
    got = 0
    with sync_playwright() as p:
        b, c, page = _private_fedex(p, headless, log=log)
        try:
            for i, n in enumerate(numbers):
                if i:
                    page.wait_for_timeout(20_000)
                    if fresh_each:
                        # the only real reading on 12/4 was the FIRST number of
                        # a brand-new window -- so: a new window per number
                        c.close()
                        c = b.new_context(viewport={"width": 1400, "height": 1000})
                        page = c.new_page()
                # a UPS number (1Z…) is read on UPS's page (12/6)
                r = ups_status(page, n, log=log) if n.upper().startswith("1Z") else fedex_status(page, n, log=log)
                real = bool(r) and "no record at fedex" not in r.lower()
                got += real
                log("  %s  %s" % ("✓" if real else "✗", r or "FedEx %s: (blank page)" % n))
        finally:
            b.close()
    log("[fedex] private window%s: %d of %d number(s) gave a real reading"
        % (" (new one per number)" if fresh_each else "", got, len(numbers)))
    return 0


def run(today: Optional[dt.date] = None, *, live: bool = False, limit: Optional[int] = None,
        only: Sequence[str] = (), days: int = STALE_DAYS, headless: bool = True,
        status_only: bool = False, probe: bool = False, shipped_only: bool = False,
        minutes: Optional[float] = RUN_MINUTES, recheck: bool = False, log=print) -> int:
    from patchright.sync_api import sync_playwright
    from automations.nds_metrics import order_log_tab as T
    from automations.recruiting_report.fill import open_by_key, _retry

    today = today or dt.date.today()
    sh = open_by_key(T.VANTURA_SHEET_ID)
    ws = sh.worksheet(T.TAB)
    rows = _retry(lambda: ws.get_all_values())
    if not rows:
        log("[att] the NDS Order Log tab is empty")
        return 0
    if live:
        save_notes(notes_on_tab(rows))      # a tab from before 12/10 still has the column
    rows = with_notes(rows)
    header = rows[0]
    # the status column follows the notes first (lines no longer in Shipped
    # keep their last note; a weak status beside a real reading is lifted)
    if probe:
        # 11/20, Carlos: "Is it still showing pending shipment for him? ... I
        # think he already got the phone" -- look the named orders up whatever
        # their Line Status says, and write NOTHING (the wrapper's --live loses)
        live = False
        if not only:
            log("[att] --probe needs --order")
            return 1
    fixes = [] if probe else status_sync(header, rows[1:])
    if not probe and not shipped_only:
        by_col = delivered_from_column(header, rows[1:])
        done_rows = {f["row"] for f in by_col}
        fixes = by_col + [f for f in fixes if f["row"] not in done_rows]
        log("[att] %d line(s) already dated in the Delivered column" % len(by_col))
    log("[att] status from notes: %d line(s) to set" % len(fixes))
    if fixes and live:
        import gspread
        i_status0 = _hdr(header)[COL_STATUS.lower()]
        _retry(lambda: ws.update_cells([gspread.cell.Cell(f["row"], i_status0 + 1, f["status"]) for f in fixes],
                                       value_input_option="RAW"))
    if status_only:
        if not live:
            log("[att] dry run -- nothing written (pass --live)")
        return 0
    until = not shipped_only
    orders = stale_orders(header, rows[1:], today=today, days=days, any_status=probe,
                          until_delivered=until)
    if only:
        keep = {_norm(x) for x in only}
        orders = [o for o in orders if o["order"] in keep]
    if recheck:
        # Carlos 2026-12-04: "if FedEx is blocking us ... later in the day,
        # check on it" -- the afternoon pass asks again ONLY about orders the
        # morning left on FedEx's "no record" (a wall, not a missing package)
        orders = [o for o in orders if needs_fedex_recheck(o)]
        log("[att] afternoon re-check: %d order(s) FedEx said it had no record of" % len(orders))
    log("[att] %d order(s) %s%s"
        % (len(orders), "not marked Delivered yet" if until else "with a line in Shipped and no Delivered date",
           (" (shipped %d+ days ago)" % days) if days and not until else ""))
    blocked = [o for o in orders if o["why"]]
    for o in blocked:
        log("  – %-26s %s  %s" % (o["customer"][:26], o["order"], o["why"]))
    # 11/27: column Z is never left blank -- a line we cannot look up says so
    unchecked = [ln["row"] for o in blocked for ln in o["lines"] if not ln["status"].strip()]
    if until and unchecked and live and not probe:
        import gspread
        i_z = _hdr(header)[COL_STATUS.lower()]
        _retry(lambda: ws.update_cells([gspread.cell.Cell(n, i_z + 1, "Not checked") for n in unchecked],
                                       value_input_option="RAW"))
        log("[att] %d line(s) with no ZIP / e-mail marked Not checked" % len(unchecked))
    todo = [o for o in orders if not o["why"]]
    if limit:
        todo = todo[:limit]
    if not todo:
        log("[att] nothing to look up")
        return 0
    cols = _hdr(header)
    i_status = cols[COL_STATUS.lower()]
    i_track = cols.get(COL_TRACK.lower())       # None until the tab's next rewrite adds it
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    known = known_delivered(header, rows[1:], today)
    fedex_seen: Dict[str, str] = {n: w for n, w in known.items() if w.startswith("FedEx ")}
    ups_seen: Dict[str, str] = {n: w for n, w in known.items() if w.startswith("UPS ")}
    fedex_blank = 0
    written = write_failed = 0
    read = failed = unchanged = 0
    with sync_playwright() as p:
        def _open():
            c = p.chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=headless, args=["--disable-sync"],
                viewport={"width": 1400, "height": 1000})
            return c, (c.pages[0] if c.pages else c.new_page())
        ctx, page = _open()
        fx = []                          # [browser, context, page] once FedEx is first asked

        def _fx_page(fresh: bool = False):
            if fx and fresh:
                try:
                    fx[1].close()
                except Exception:  # noqa: BLE001
                    pass
                fx[1] = fx[0].new_context(viewport={"width": 1400, "height": 1000})
                fx[2] = fx[1].new_page()
            if not fx:
                fx.extend(_private_fedex(p, headless, log=log))
            return fx[2]
        reopened = 0
        t0 = time.monotonic()
        try:
            # 11/27, Carlos: "theres some that show no record but when i look
            # them up they show delivered" -- FedEx answers "can't find" when it
            # throttles a long pass (one package read "not scanned" on
            # 11/26, delivered 11/25). An order with a no-record FedEx number
            # goes to the back of the line once and is read again at the end,
            # in a fresh browser session after a pause.
            queue = [(o, False) for o in todo]
            fresh_for_retries = False
            k = 0
            while k < len(queue):
                o, is_retry = queue[k]
                elapsed = time.monotonic() - t0
                if not is_retry and minutes and elapsed > minutes * 60:
                    left = sum(1 for _, r in queue[k:] if not r)
                    log("[att] %d-minute budget used -- %d order(s) left for the next run (checked first then)"
                        % (minutes, left))
                    queue = queue[:k] + [q for q in queue[k:] if q[1]]
                    continue
                if is_retry and minutes and elapsed > (minutes + RETRY_MINUTES) * 60:
                    log("[att] no time left to re-ask FedEx for %d order(s)" % (len(queue) - k))
                    break
                k += 1
                if is_retry:
                    if not fresh_for_retries:
                        log("[att] re-asking FedEx for %d order(s) it said it had no record of"
                            % sum(1 for _, r in queue if r))
                        try:
                            ctx.close()
                        except Exception:  # noqa: BLE001
                            pass
                        ctx, page = _open()
                        _fx_page(fresh=True)
                        page.wait_for_timeout(60_000)
                        fresh_for_retries = True
                    for n in o.get("_no_record", ()):
                        fedex_seen.pop(n, None)
                    fedex_blank = 0
                log("• %s%s  %s  zip %s  %s" % ("(again) " if is_retry else "", o["customer"], o["order"],
                                               o["zip"], o["email"]))
                try:
                    with page_limit(LOOKUP_MAX_S, "AT&T page", log):
                        s = lookup(page, o["order"], o["zip"], o["email"], log=log)
                    if s["error"]:
                        try:
                            from automations.rc_contact_sync.status_probe import _upload_shot
                            _upload_shot(page.screenshot(full_page=True), SHOT_TAB, log=log)
                        except Exception as e:  # noqa: BLE001
                            log("    (page shot not uploaded: %s)" % type(e).__name__)
                        failed += 1
                        log("    ✗ %s" % s["error"])
                        try:
                            png = OUT_DIR / ("att_%s.png" % re.sub(r"\W", "", o["order"]))
                            page.screenshot(path=str(png), full_page=True)
                            log("    screenshot -> %s" % png.name)
                        except Exception:  # noqa: BLE001
                            pass
                        continue
                    read += 1
                    carrier = []
                    for n in (s.get("trackings") or [])[:3]:
                        if n.startswith("1Z"):
                            # 12/6: UPS is read too (it did not wall a run of
                            # lookups the way FedEx does), in the private window
                            if n not in ups_seen:
                                with page_limit(CARRIER_MAX_S, "UPS page", log):
                                    ups_seen[n] = ups_status(_fx_page(), n, log=log)
                                log("    %s" % (ups_seen[n] or "(UPS %s: unread)" % n))
                            if ups_seen[n]:
                                carrier.append(ups_seen[n])
                            continue
                        if n not in fedex_seen:
                            if fedex_blank >= 3 and reopened < 2:
                                # FedEx walls the session, not the machine: single
                                # runs read fine while a long pass went blank from
                                # its first number (11/12) -- a fresh browser
                                # session, twice per run at most
                                log("    (FedEx: 3 blank pages in a row -- opening a new private window)")
                                _fx_page(fresh=True)
                                reopened += 1
                                fedex_blank = 0
                            if fedex_blank >= 6:
                                log("    (FedEx %s: skipped -- 6 blank pages in a row, FedEx has walled this run)" % n)
                                fedex_seen[n] = ""
                            else:
                                # a NEW private window per number (12/4 test: 3 of 6 read
                                # that way, 1 of 8 when one window asked about all of them,
                                # 0 in the morning's saved profile), and once more in
                                # another new window when FedEx says blank / no record
                                with page_limit(CARRIER_MAX_S, "FedEx page", log):
                                    fpage = _fx_page(fresh=True)
                                    fpage.wait_for_timeout(20_000)       # FedEx throttles a quick run (8s still did)
                                    fedex_seen[n] = fedex_status(fpage, n, log=log)
                                if not fedex_seen[n] or "no record at fedex" in fedex_seen[n].lower():
                                    with page_limit(CARRIER_MAX_S, "FedEx page", log):
                                        fpage = _fx_page(fresh=True)
                                        fpage.wait_for_timeout(10_000)
                                        again = fedex_status(fpage, n, log=log)
                                    if again and ("no record at fedex" not in again.lower() or not fedex_seen[n]):
                                        fedex_seen[n] = again
                                fedex_blank = 0 if fedex_seen[n] else fedex_blank + 1
                        if fedex_seen[n]:
                            carrier.append(fedex_seen[n])
                    no_record = [n for n in (s.get("trackings") or [])[:3]
                                 if "no record at fedex" in (fedex_seen.get(n) or "").lower()]
                    if no_record and not is_retry:
                        o["_no_record"] = no_record
                        queue.append((o, True))
                    packages = package_lines(s.get("text", ""), today, carrier)
                    if probe:
                        for ln in page_outline(s.get("text", "")):
                            log("    page> %s" % ln)
                        for ln in shipping_address(s.get("text", "")):
                            log("    ship to> %s" % ln)
                        log("    tab> %s" % ", ".join("line %s …%s" % (
                            x["line"], "".join(c for c in str(x["phone"]) if c.isdigit())[-4:]) for x in o["lines"]))
                    body = short_text(s.get("text", ""), today, carrier) or note_text(s, today, carrier)
                    waiting = waiting_lines(s.get("text", ""))
                    body = keep_fedex_from(body, next((x["notes"] for x in o["lines"] if "…" in x["notes"]), ""))
                    log("    %s" % body)
                    reqs = []
                    for ln in o["lines"]:
                        # the Shipping Status cell, per line; a weak word today
                        # ("Not checked", "No record yet") never replaces a real one
                        left = _last4(ln["phone"]) not in waiting
                        st = (status_for_line(body, packages, ln["phone"]) or line_status(packages, ln["phone"])) \
                            if left else NOT_SHIPPED_YET
                        if st in ("Not checked", "No record yet") and ln["status"].strip() \
                                and ln["status"].strip() not in ("Not checked", "No record yet"):
                            st = ln["status"].strip()
                        if st and st != ln["status"].strip():
                            reqs.append({"updateCells": {
                                "start": {"sheetId": ws.id, "rowIndex": ln["row"] - 1, "columnIndex": i_status},
                                "rows": [{"values": [{"userEnteredValue": {"stringValue": st}}]}],
                                "fields": "userEnteredValue"}})
                        nums = numbers_for_line(s.get("text", ""), ln["phone"])
                        if (nums or (not left and ln["track"])) and i_track is not None:
                            reqs.append({"updateCells": {
                                "start": {"sheetId": ws.id, "rowIndex": ln["row"] - 1, "columnIndex": i_track},
                                "rows": [{"values": [tracking_cell(nums)]}],
                                "fields": "userEnteredValue,textFormatRuns"}})
                        if ln["notes"].strip() == note_for_line(body, packages, ln["phone"], waiting):
                            unchanged += 1
                    # written as it goes: ~40 orders x (AT&T + FedEx pages) runs
                    # long, and a run cut off by its timeout must keep what it read
                    if live:
                        save_notes({note_key(o["order"], ln["line"]): note_for_line(body, packages, ln["phone"], waiting)
                                    for ln in o["lines"]})
                        if reqs:
                            try:
                                _retry(lambda: sh.batch_update({"requests": reqs}))
                                written += len(o["lines"])
                            except Exception as e:  # noqa: BLE001
                                log("    (write failed: %s)" % str(e)[:160])
                                write_failed += 1
                except StuckPage as e:
                    # nothing is written for it, so it goes first next run
                    failed += 1
                    log("    ✗ %s stopped answering -- left for the next run" % e)
                    try:
                        ctx.close()
                    except Exception:  # noqa: BLE001
                        pass
                    fx.clear()
                    ctx, page = _open()
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001 -- already closed by page_limit
                pass
            if fx:
                try:
                    fx[0].close()
                except Exception:  # noqa: BLE001
                    pass
    log("[att] %d order(s) read, %d failed (%d line(s) already said this)" % (read, failed, unchanged))
    if not live:
        log("[att] dry run -- nothing written (pass --live)")
        return 0
    log("[att] %s / %s written on %d line(s), %d order(s) not written"
        % (COL_STATUS, COL_TRACK, written, write_failed))
    # the same notes -> status pass as at the start, on what this run just
    # wrote: a FedEx page that came back blank keeps yesterday's "Delivered
    # Nov 24" in the notes (keep_fedex_from) while the line's status read
    # "No record yet" -- Carlos 2026-11-29 found an order sitting like that
    # for a day ("why does it having a shipping update on the shipping notes
    # but not the shipping status").
    try:
        import gspread
        after = with_notes(_retry(lambda: ws.get_all_values()))
        i_st = _hdr(after[0])[COL_STATUS.lower()]
        # only a weak status ("", Not checked, No record yet) is upgraded here
        late = [f for f in status_sync(after[0], after[1:])
                if (after[f["row"] - 1][i_st] if i_st < len(after[f["row"] - 1]) else "").strip() in WEAK_STATUS]
        if late:
            _retry(lambda: ws.update_cells([gspread.cell.Cell(f["row"], i_st + 1, f["status"]) for f in late],
                                           value_input_option="RAW"))
        log("[att] status from notes after the run: %d line(s) set" % len(late))
    except Exception as e:  # noqa: BLE001
        log("[att] status from notes after the run failed: %s" % type(e).__name__)
    return 0


def missing_numbers(header: Sequence[str], rows: Sequence[Sequence[str]]) -> List[Dict[str, str]]:
    """Orders that shipped (a Ship Date, or a carrier label in Shipping Notes)
    with a line that has no Tracking Number: [{order, zip, email, customer}],
    newest order first. Orders with no ZIP / e-mail cannot be looked up."""
    cols = _hdr(header)
    if COL_TRACK.lower() not in cols:
        return []
    out: Dict[str, Dict[str, object]] = {}
    for r in rows:
        order = _cell(r, cols, "Wireless Order #")
        if not order or _cell(r, cols, COL_TRACK):
            continue
        if not (_cell(r, cols, "Ship Date") or re.search(r"(FedEx|UPS|USPS) …", _cell(r, cols, COL_OUT))):
            continue
        zip_code, email = _cell(r, cols, "Zip").lstrip("'"), _cell(r, cols, "Email")
        if zip_code and email:
            out.setdefault(order, {"order": order, "zip": zip_code, "email": email,
                                   "customer": _cell(r, cols, "Customer"),
                                   "day": _parse_date(_cell(r, cols, "Order Date")) or dt.date.min})
    return sorted(out.values(), key=lambda o: o["day"], reverse=True)


def fill_tracking(*, live: bool = False, limit: Optional[int] = None, only: Sequence[str] = (),
                  minutes: Optional[float] = None, headless: bool = True,
                  log=print) -> int:
    """Only the Tracking Number column, for shipped orders without one: AT&T's
    page alone, no carrier lookups. The tab is read again before every write,
    so a rewrite in between never puts a number on the wrong row."""
    from patchright.sync_api import sync_playwright
    from automations.nds_metrics import order_log_tab as T
    from automations.recruiting_report.fill import open_by_key, _retry
    sh = open_by_key(T.VANTURA_SHEET_ID)
    ws = sh.worksheet(T.TAB)
    rows = with_notes(_retry(lambda: ws.get_all_values()))
    if COL_TRACK.lower() not in _hdr(rows[0]):
        log("[att] the tab has no %s column yet -- nothing filled" % COL_TRACK)
        return 0
    todo = [o for o in missing_numbers(rows[0], rows[1:])
            if not only or o["order"] in set(only)]
    log("[att] %d shipped order(s) with no %s" % (len(todo), COL_TRACK))
    todo = todo[:limit] if limit else todo
    if not todo:
        return 0
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    done = {"orders": 0, "lines": 0, "none": 0, "failed": 0}
    found: Dict[str, str] = {}

    def _flush():
        if not found:
            return
        vals = _retry(lambda: ws.get_all_values())
        cols = _hdr(vals[0])
        i_t = cols.get(COL_TRACK.lower())
        if i_t is None:
            log("[att] the %s column is gone from the tab -- stopping" % COL_TRACK)
            raise RuntimeError("no %s column" % COL_TRACK)
        reqs = []
        for n, r in enumerate(vals[1:], start=1):
            text = found.get(_cell(r, cols, "Wireless Order #"))
            nums = numbers_for_line(text, _cell(r, cols, "Phone #")) if text else []
            if not nums or _cell(r, cols, COL_TRACK):
                continue
            reqs.append({"updateCells": {"start": {"sheetId": ws.id, "rowIndex": n, "columnIndex": i_t},
                                         "rows": [{"values": [tracking_cell(nums)]}],
                                         "fields": "userEnteredValue,textFormatRuns"}})
        if reqs and live:
            _retry(lambda: sh.batch_update({"requests": reqs}))
        done["lines"] += len(reqs)
        found.clear()
    t0 = time.monotonic()
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE_DIR), headless=headless, args=["--disable-sync"],
            viewport={"width": 1400, "height": 1000})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            for k, o in enumerate(todo):
                if minutes and time.monotonic() - t0 > minutes * 60:
                    log("[att] %g-minute budget used -- %d order(s) left for the next run" % (minutes, len(todo) - k))
                    break
                try:
                    with page_limit(LOOKUP_MAX_S, "AT&T page", log):
                        s = lookup(page, o["order"], o["zip"], o["email"], log=lambda *_a: None)
                except StuckPage:
                    log("[att] AT&T stopped answering -- %d order(s) left for the next run" % (len(todo) - k))
                    break
                nums = [] if s["error"] else shipment_trackings(s.get("text", ""))
                if s["error"]:
                    done["failed"] += 1
                elif not nums:
                    done["none"] += 1
                else:
                    done["orders"] += 1
                    found[o["order"]] = s["text"]
                log("  %-26s %s  %s" % (str(o["customer"])[:26], o["order"],
                                         s["error"] or ", ".join(nums) or "no tracking number on AT&T's page"))
                if len(found) >= 5:
                    _flush()
            _flush()
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001 -- already closed by page_limit
                pass
    log("[att] %s: %d order(s) read, %d line(s) %s, %d with no number at AT&T, %d failed"
        % (COL_TRACK, done["orders"], done["lines"], "filled" if live else "to fill (dry run)",
           done["none"], done["failed"]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nds_att_order_status",
                                 description="AT&T + FedEx status for every order not marked Delivered yet -> NDS Order Log Shipping Status / Tracking Number")
    ap.add_argument("--live", action="store_true", help="write the notes (default: dry run)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--order", action="append", default=[], help="only this Wireless Order # (repeatable)")
    ap.add_argument("--days", type=int, default=STALE_DAYS,
                    help="only lines shipped at least this many days ago (default 0: every Shipped line)")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--probe", action="store_true",
                    help="READ-ONLY: look up the --order(s) whatever their Line Status, print what "
                         "AT&T and FedEx say, write nothing (beats --live)")
    ap.add_argument("--status-only", action="store_true",
                    help="only set Shipping Status from the readings already saved (no lookups)")
    ap.add_argument("--shipped-only", action="store_true",
                    help="the old rule: only lines in Shipped with no Delivered date")
    ap.add_argument("--minutes", type=float, default=RUN_MINUTES,
                    help="stop starting new orders after this many minutes (0: no limit)")
    ap.add_argument("--today", default=None, help="YYYY-MM-DD (default: today)")
    ap.add_argument("--fedex", nargs="+", default=None, metavar="NUMBER",
                    help="READ-ONLY: just read these FedEx (or UPS 1Z…) numbers in a private window and print what the carrier says")
    ap.add_argument("--recheck", action="store_true",
                    help="only the orders whose FedEx number said 'no record' (the afternoon pass)")
    ap.add_argument("--fill-tracking", action="store_true",
                    help="only fill Tracking Number on shipped orders without one (AT&T's page, no carrier lookups)")
    ap.add_argument("--fresh-each", action="store_true", help="with --fedex: a new private window per number")
    a = ap.parse_args(argv)
    if a.fedex:
        rc = fedex_test(a.fedex, headless=not a.headed, fresh_each=a.fresh_each)
        print("=== done ===", flush=True)
        return rc
    if a.fill_tracking:
        rc = fill_tracking(live=a.live, limit=a.limit, only=a.order, minutes=a.minutes, headless=not a.headed)
        print("=== done ===", flush=True)
        return rc
    today = dt.datetime.strptime(a.today, "%Y-%m-%d").date() if a.today else dt.date.today()
    started = time.monotonic()
    rc = run(today, live=a.live, limit=a.limit, only=a.order, days=a.days, headless=not a.headed, probe=a.probe,
             status_only=a.status_only, shipped_only=a.shipped_only, minutes=a.minutes,
             recheck=a.recheck)
    # an order delivered before its first lookup never gets one, so its number
    # is picked up here (12/10); the daily full run only, never a narrowed one
    if a.live and not (a.order or a.limit or a.probe or a.status_only or a.recheck or a.shipped_only):
        try:
            # the job is stopped at 75 minutes: only what is left of 70
            left = min(FILL_MINUTES, 70 - (time.monotonic() - started) / 60)
            if left >= 2:
                fill_tracking(live=True, minutes=left, headless=not a.headed)
        except Exception as e:  # noqa: BLE001 -- the notes are already written
            print("[att] %s fill failed: %s: %s" % (COL_TRACK, type(e).__name__, str(e)[:160]), flush=True)
    print("=== done ===", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
