"""SCI's Order Log column changes (effective 2026-12-01) -> the names our code reads.

WHY (Megan, 2026-11-30): SCI emailed "Order Log updates, effective 12/1/26" for
the Res ATT Order Log Dashboard. Seven columns change at once:

    old                          new
    ---------------------------  ------------------------------------------------
    Install Date                 Original Install Date + Current Install Date
    Days to Appointment          Days to Original Install
    DTR Status + spe.Status      Status (DTR, else SaraPlus)   (one column)
    (none)                       Install Status (Order Log)    (internet/video)
    Customer Zip                 (removed -> Customer Zip Simple, 5-digit)
    Internet Availability        Fiber Available (Wireless)
    spe.Phone                    Device

About 25 report modules read those old headers by name (activations today,
scheduled 6 days out, canceled orders, disconnects, the per-rep order logs, the
NDS boards, the B2B captainship boards, ...). Patching each one is how one gets
missed. So this hangs off the SHARED download step instead, the same way
tableau_freshness does: after an export lands, if it carries the NEW headers,
the OLD header names are added back as extra columns, each right beside the
new column whose data it holds. Every reader keeps finding what it looked for; the new columns stay
in the file for anything that wants them.

RULES
  * Only touches an export that carries one of the NEW order-log headers
    (NEW_MARKERS). Every other Tableau view passes through byte-for-byte.
  * Never overwrites: an old name already in the file is left alone, so an
    export from before the change (or a view SCI didn't change) is untouched.
  * Each added column sits right after its source (see translate_rows for why).
  * Idempotent: running it twice adds nothing the second time.

THE TWO THAT AREN'T RENAMES: DTR Status and spe.Status
  Both are GONE, merged into 'Status (DTR, else SaraPlus)': AT&T's word once
  AT&T has the order, the SaraPlus word before that.
  * DTR Status (D2D, NDS) was AT&T only — blank until AT&T had the order. It is
    rebuilt by dtr_only_status: a SaraPlus-only word becomes blank again.
  * spe.Status was the SaraPlus word (Active / Cancelled / Delivered / ...).
    Rebuilt by saraplus_status: a SaraPlus word passes through; AT&T's 'Posted'
    is 'Active' (the house already treats them as the same: sp_order_log maps
    SaraPlus Active -> Posted); a cancel is 'Cancelled'; an in-flight AT&T word
    (Confirmed, ...) is read off 'Install Status (Order Log)' for internet/video
    and otherwise passed through unchanged, so nothing is invented.
  WHAT IS LOST FOR GOOD: once AT&T has a wireless order, SaraPlus's finer word
  (Pending Valid Payment, Porting Issue, Delivered) is no longer in the export —
  AT&T just says Confirmed / Shipped. Boards that flag PVP / Porting Issue from
  this export will mostly stop seeing them.
"""
from __future__ import annotations

import csv
import io
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- the mapping

NEW_STATUS = "Status (DTR, else SaraPlus)"
NEW_INSTALL_STATUS = "Install Status (Order Log)"
NEW_CURRENT_INSTALL = "Current Install Date"
NEW_ORIGINAL_INSTALL = "Original Install Date"
NEW_DAYS_TO_INSTALL = "Days to Original Install"
NEW_FIBER_AVAILABLE = "Fiber Available (Wireless)"
NEW_DEVICE = "Device"
ZIP_SIMPLE = "Customer Zip Simple"

# An export is an order log under the NEW layout iff it carries one of these.
# 'Device' and 'Customer Zip Simple' are NOT markers: both are generic enough
# to sit on unrelated views (Customer Zip Simple already rides the NDS export).
NEW_MARKERS = (NEW_STATUS, NEW_INSTALL_STATUS, NEW_CURRENT_INSTALL,
               NEW_ORIGINAL_INSTALL, NEW_DAYS_TO_INSTALL, NEW_FIBER_AVAILABLE)

# old header our code reads  <-  new header that now carries its data.
# Order matters only for readability; each old name is filled at most once.
OLD_FROM_NEW: Tuple[Tuple[str, str], ...] = (
    # Install date: the LIVE appointment is what every reader wanted (installs
    # today, scheduled N days out, cancels bucketed by install date).
    ("spe.Install Date", NEW_CURRENT_INSTALL),
    ("Install Date", NEW_CURRENT_INSTALL),
    ("Days to Appointment", NEW_DAYS_TO_INSTALL),
    # B2B / NDS spelling of the same sale -> install day count.
    ("Order date to Install Date Days", NEW_DAYS_TO_INSTALL),
    # B2B's 'DTR Status (enriched)' was already DTR-else-SaraPlus: a straight
    # copy. D2D/NDS 'DTR Status' was AT&T ONLY (blank until AT&T had the
    # order) — rebuilt by dtr_only_status, see _plan.
    ("DTR Status (enriched)", NEW_STATUS),
    ("Internet Availability", NEW_FIBER_AVAILABLE),
    ("spe.Phone", NEW_DEVICE),
    ("Customer Zip", ZIP_SIMPLE),
)
SPE_STATUS = "spe.Status"
DTR_STATUS = "DTR Status"

# SaraPlus's own status words. A combined-status value that is one of these IS
# the SaraPlus status (AT&T hadn't picked the order up yet).
# Taken from the real exports (NDS Aug 31-Oct 4, D2D ALLREPS): every spe.Status
# value seen. AT&T's DTR Status in the same files used only Posted, Posted BRE,
# Shipped, Confirmed, Canceled (one L), Disconnected, Pending Disconnect.
SARAPLUS_STATUSES = ("Active", "Backordered", "BYOD", "Cancelled", "Delivered",
                     "Disconnected", "Open", "Pending", "Pending Order Port",
                     "Pending Shipment", "Pending Valid Payment", "Port Approved",
                     "Porting Issue", "Scheduled", "Shipped")
_SARAPLUS_BY_KEY = {s.lower(): s for s in SARAPLUS_STATUSES}
# Words only SaraPlus uses. In the merged column one of these means "AT&T
# hasn't picked the order up yet" — exactly when the old DTR Status was blank.
# (Shipped / Disconnected are spelled the same by both, so they stay.)
_SARAPLUS_ONLY = {k for k in _SARAPLUS_BY_KEY if k not in ("shipped", "disconnected")}

# AT&T's word -> the SaraPlus word our readers compare against.
_DTR_TO_SARAPLUS = {
    "posted": "Active",
    "posted bre": "Active",
    "active": "Active",
    "canceled": "Cancelled",
    "cancelled": "Cancelled",
    "cancel": "Cancelled",
    "disconnected": "Disconnected",
    "disconnect": "Disconnected",
    # In the real D2D export SaraPlus already said Disconnected on 59 of the 61
    # lines AT&T still called Pending Disconnect.
    "pending disconnect": "Disconnected",
}

# Install Status (Order Log) -> SaraPlus word, for an internet/video line whose
# AT&T status is still in flight.
_INSTALL_TO_SARAPLUS = {
    "installed": "Active",
    "canceled": "Cancelled",
    "cancelled": "Cancelled",
    "on track": "Scheduled",
    "past due": "Scheduled",
    "rescheduled install": "Scheduled",
    "jep order": "Scheduled",
    "self install": "Shipped",
}


def _key(name: str) -> str:
    """Header compare key: case, spacing and punctuation don't matter, so
    'Status (DTR, else SaraPlus)' == 'Status (DTR else SaraPlus)'."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


_NEW_KEYS = {_key(m) for m in NEW_MARKERS}


def is_new_layout(header: Sequence[str]) -> bool:
    """True when this header row is an order log in SCI's 12/1/26 layout."""
    return any(_key(h) in _NEW_KEYS for h in header)


def saraplus_status(combined: str, install_status: str = "") -> str:
    """Rebuild the old spe.Status from 'Status (DTR, else SaraPlus)' (+ the
    line's 'Install Status (Order Log)'). Unknown values pass through as-is."""
    v = (combined or "").strip()
    k = v.lower()
    if k in _SARAPLUS_BY_KEY:
        return _SARAPLUS_BY_KEY[k]
    if k in _DTR_TO_SARAPLUS:
        return _DTR_TO_SARAPLUS[k]
    inst = _INSTALL_TO_SARAPLUS.get((install_status or "").strip().lower())
    if inst:
        return inst
    return v


def dtr_only_status(combined: str) -> str:
    """Rebuild the old (AT&T-only) DTR Status from the merged column: a
    SaraPlus-only word means AT&T hadn't picked the order up, which the old
    column showed as blank. Everything else is AT&T's own word, kept as-is."""
    v = (combined or "").strip()
    return "" if v.lower() in _SARAPLUS_ONLY else v


def _plan(header: Sequence[str]) -> List[Tuple[str, Optional[int], str]]:
    """[(old_name, source_index, kind)] for each old column to append.
    kind 'copy' copies the source cell; 'dtr' / 'spe' rebuild DTR Status /
    spe.Status from the merged status."""
    if not is_new_layout(header):
        return []
    idx: Dict[str, int] = {}
    for i, h in enumerate(header):
        idx.setdefault(_key(h), i)
    have = set(idx)
    out: List[Tuple[str, Optional[int], str]] = []
    for old, new in OLD_FROM_NEW:
        if _key(old) in have:
            continue                      # never overwrite a real old column
        src = idx.get(_key(new))
        if src is None:
            continue
        out.append((old, src, "copy"))
        have.add(_key(old))
    if _key(NEW_STATUS) in idx:
        for old, kind in ((DTR_STATUS, "dtr"), (SPE_STATUS, "spe")):
            if _key(old) not in have:
                out.append((old, idx[_key(NEW_STATUS)], kind))
                have.add(_key(old))
    return out


def translate_rows(header: List[str], rows: List[List[str]]
                   ) -> Tuple[List[str], List[List[str]], List[str]]:
    """(header, rows) -> (header + old names, rows + their cells, added names).
    Returns the inputs unchanged (added == []) for any non-order-log export."""
    plan = _plan(header)
    if not plan:
        return header, rows, []
    inst_i = None
    for i, h in enumerate(header):
        if _key(h) == _key(NEW_INSTALL_STATUS):
            inst_i = i
            break
    # Each old name goes RIGHT AFTER the column it copies. A crosstab blanks a
    # row-header cell on continuation rows and some readers back-fill by
    # POSITION ("everything left of the first non-blank cell repeats the row
    # above" — att_order_log.run._crosstab_to_long_csv). Sitting beside its
    # source, the copy is blank and back-filled exactly when the source is.
    after: Dict[int, List[Tuple[str, str]]] = {}
    for old, src, kind in plan:
        after.setdefault(src, []).append((old, kind))
    new_header: List[str] = []
    for i, h in enumerate(header):
        new_header.append(h)
        new_header.extend(old for old, _k in after.get(i, ()))

    def cell(r, i):
        return r[i] if i is not None and i < len(r) else ""

    new_rows = []
    for r in rows:
        out: List[str] = []
        for i in range(max(len(header), len(r))):
            v = cell(r, i)
            out.append(v)
            for _old, kind in after.get(i, ()):
                if kind == "spe":
                    out.append(saraplus_status(v, cell(r, inst_i)))
                elif kind == "dtr":
                    out.append(dtr_only_status(v))
                else:
                    out.append(v)
        new_rows.append(out)
    added = [p[0] for p in plan]
    return new_header, new_rows, added


# ------------------------------------------------------------- file + bytes

def _encoding(raw: bytes) -> str:
    """Download -> Crosstab saves UTF-16 (tab-separated); the .csv endpoint
    answers UTF-8 (comma-separated)."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    if raw[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    return "utf-8"


# Raf's ORDER LOG custom view prepends a caption line ("Last Server Update… /
# Data Source Sales Date Range…") above the header (uploaded/order_log.py
# _load_and_clean). Look a few lines down for the header, not just line 0.
_HEADER_SCAN_LINES = 10


def _find_header(text: str) -> Optional[Tuple[int, str]]:
    """(chars before the header line, delimiter) when one of the first lines is
    a new-layout order-log header; else None."""
    pos = 0
    for line in text.splitlines(keepends=True)[:_HEADER_SCAN_LINES]:
        delim = "\t" if line.count("\t") > line.count(",") else ","
        cells = next(csv.reader([line.rstrip("\r\n")], delimiter=delim), [])
        if is_new_layout(cells):
            return pos, delim
        pos += len(line)
    return None


def translate_bytes(raw: bytes) -> Tuple[bytes, List[str]]:
    """Same as translate_file, for an export held in memory. Returns
    (bytes, added names); the original bytes when nothing applies."""
    if not raw or raw[:2] == b"PK":       # empty, or an .xlsx fallback
        return raw, []
    enc = _encoding(raw)
    try:
        text = raw.decode(enc)
    except UnicodeDecodeError:
        return raw, []
    found = _find_header(text)
    if found is None:
        return raw, []
    start, delim = found
    caption, body_text = text[:start], text[start:]
    rows = list(csv.reader(io.StringIO(body_text, newline=""), delimiter=delim))
    if not rows:
        return raw, []
    header, body, added = translate_rows(rows[0], rows[1:])
    if not added:
        return raw, []
    buf = io.StringIO(newline="")
    buf.write(caption)                    # caption line(s) kept verbatim
    eol = "\r\n" if "\r\n" in body_text[:4096] else "\n"
    w = csv.writer(buf, delimiter=delim, lineterminator=eol)
    w.writerow(header)
    w.writerows(body)
    # utf-16 / utf-8-sig re-emit their BOM; plain utf-8 stays BOM-less.
    return buf.getvalue().encode(enc), added


def translate_file(path, verbose: bool = False) -> List[str]:
    """Rewrite a downloaded export in place so it ALSO carries the old order-log
    column names. Returns the names added ([] = file untouched). Never raises:
    a translation problem must not cost a report its pull."""
    try:
        p = Path(path)
        with open(p, "rb") as fh:
            head = fh.read(32768)
        if not head or head[:2] == b"PK":
            return []
        if _find_header(head.decode(_encoding(head), errors="ignore")) is None:
            return []                     # not the new layout: leave it alone
        new, added = translate_bytes(p.read_bytes())
        if not added:
            return []
        tmp = p.with_name(p.name + ".olcols.tmp")
        tmp.write_bytes(new)
        os.replace(tmp, p)
        if verbose:
            print(f"  order-log columns: SCI 12/1 layout -> added {', '.join(added)}",
                  flush=True)
        return added
    except Exception as e:  # noqa: BLE001 — never cost a report its pull
        if verbose:
            print(f"  ⚠ order-log column translate skipped ({e})", flush=True)
        return []


def translate_fields(fields: List[str], records: List[List[str]]
                     ) -> Tuple[List[str], List[List[str]]]:
    """For View Data scrapes that come back as (field names, records)."""
    try:
        h, r, _ = translate_rows(list(fields), [list(x) for x in records])
        return h, r
    except Exception:  # noqa: BLE001
        return fields, records
