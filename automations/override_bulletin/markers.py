"""Period markers (P#-YYYY) for the late-arriving Special + Credico overrides.

The two annotation rows — "Credico Overrides" and "Special Overrides" — carry one
marker per period, in the week column that absorbed that period's payment, going
back to P11-2024. They do two jobs:

  1. a permanent PLACEMENT record (which week absorbed which period's money) —
     the only thing that explains a sudden Credico spike in one week;
  2. a pending flag: **red = the money hasn't arrived yet**, black = placed.

So the SHEET IS THE STATE — no state file. Reading the marker's text colour tells
us what's outstanding, and flipping red→black after placing is what stops a period
being added twice (Credico is ADDED into an owner's existing weekly cell).

Rules (Megan 2026-07-23):
  * Placement is NOT derived. The marker says which week a period belongs in. The
    spacing is period-based (4-5 weeks), NOT "last week of the month" — P1→1.25,
    P2→2.22, P3→3.29, P4→4.26, P5→5.31, P6→7.5 — so guessing would misplace money.
  * A period present in the ledger with NO marker is REPORTED, never placed.

Dry-run by default; writes refuse the live tab (same guard as fill/scaffold).
"""
from __future__ import annotations

import re

from automations.override_bulletin import fill as F
from automations.override_bulletin.sums import (
    Sum, cell, is_bot_sum, parts_of, replace_part)
from automations.override_bulletin.pulls import _norm_name, _num_locale

CREDICO = "credico"
SPECIAL = "special"
_ROW_LABELS = {CREDICO: "credico overrides", SPECIAL: "special overrides"}
_PERIOD = re.compile(r"^P(\d{1,2})-(\d{4})$")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")
_TOTAL_LABELS = ("total", "total general", "grand total", "totals")

# A placement bigger than this share of what the target week is ALREADY worth is
# refused and reported instead of written. Not a style rule — on 2026-08-28 the
# credico for P7-2026 landed $397,148.65 into 8.9.26, a week whose whole-org
# override was $152,607.90 (260%), inflating every Total-2026 on the bulletin by
# a third. Real placements are a fraction of a week: Colten's biggest special,
# $38,224.16 into 7.19.26, is ~25%. The money is never invented here, only
# copied from the ledger — so when the ledger hands back something this far out
# of scale the read is wrong, not the org.
MAX_PLACEMENT_SHARE = 0.5

# Whose Special comes from the LEDGER (Eve 2026-10-30): only Colten and Carlos.
# The ledger's 'P<n>-YYYY Special Override' lines also carry Rafael (his special
# is filled every week from its own view, so the ledger line is the period sum of
# money already on the tab) and owners with no Special row at all (Trang). On
# P10-2026 those two put $191,039 against a $127,674 week, the size guard held
# it, and Colten's $39,293.20 + Carlos's $343.85 never landed. Had it passed, it
# would have overwritten Rafael's weekly special with $116k.
SPECIAL_LEDGER_OWNERS = ("colten wright", "carlos hidalgo")

# Every Credico line says this (Eve 2026-10-30) — 'September 2026 Standard
# Overrides - Credico'. Lowercase, compared against the lowered explanation.
CREDICO_LABEL = "standard overrides - credico"

# Credico lands every 5 weeks (Eve 2026-10-30, and the marker row agrees since
# P5-2026: 5.31 -> 7.5 -> 8.9 -> 9.13 -> 10.18). Used to place the next marker.
CREDICO_EVERY_WEEKS = 5


def _is_red(cell):
    fg = (cell.get("effectiveFormat", {}).get("textFormat", {})
              .get("foregroundColor", {}) or {})
    r, g, b = fg.get("red", 0), fg.get("green", 0), fg.get("blue", 0)
    return r > 0.5 and g < 0.4 and b < 0.4


def read_markers(ws):
    """[{kind, period, week, row, col, pending}] for both annotation rows.

    Rows are located by their column-A label (never a hardcoded index) and the
    week by the row-1 header over the marker's column."""
    sh = ws.spreadsheet
    vals = ws.get_all_values()
    header = vals[0] if vals else []
    rows = {}
    for kind, label in _ROW_LABELS.items():
        # The label ALONE is ambiguous: "Special Overrides" is also Carlos's
        # special sub-row inside the captain block (row 56), and the section header
        # "CAPTAIN/SPECIAL OVERRIDES ONLY" contains it too. So among the rows whose
        # label matches, take the one that actually carries P#-YYYY markers — that
        # identifies the annotation row regardless of template changes.
        for i, r in enumerate(vals):
            if not r or " ".join((r[0] or "").split()).lower() != label:
                continue
            if any(_PERIOD.match((c or "").strip()) for c in r[1:]):
                rows[kind] = i + 1                     # 1-based
                break
    if not rows:
        return []
    # ZZ, not BZ: the week columns run back to 2024, and a short range silently
    # drops the oldest markers.
    kinds = list(rows)
    ranges = [f"'{ws.title}'!A{rows[k]}:ZZ{rows[k]}" for k in kinds]
    meta = sh.fetch_sheet_metadata({
        "includeGridData": True, "ranges": ranges,
        "fields": ("sheets.data.rowData.values(formattedValue,"
                   "effectiveFormat.textFormat.foregroundColor)")})
    # The API may return one `sheets` entry per range OR a single sheet holding one
    # `data` block per range. Flatten (sheet, data) pairs in request order and map
    # them to kinds positionally, so either shape is handled — keying off
    # sheets[idx] alone mislabels every marker with the first kind.
    blocks = [d for sheet in meta.get("sheets", []) for d in sheet.get("data", [])]
    out = []
    for idx, data in enumerate(blocks):
        kind = kinds[idx] if idx < len(kinds) else None
        if kind is None:
            continue
        for rowdata in data.get("rowData", []):
            for ci, cell in enumerate(rowdata.get("values", [])):
                v = (cell.get("formattedValue") or "").strip()
                if not _PERIOD.match(v):
                    continue
                out.append({
                    "kind": kind, "period": v, "row": rows[kind], "col": ci,
                    "week": (header[ci].strip() if ci < len(header) else ""),
                    "pending": _is_red(cell),
                })
    return out


def _annotation_row(vals, kind):
    """1-based row of the kind's annotation row, located by its column-A label and
    the presence of P#-YYYY markers (the label alone is ambiguous — see
    read_markers). Falls back to a bare label row if none carry markers yet."""
    label = _ROW_LABELS[kind]
    fallback = None
    for i, r in enumerate(vals):
        if not r or " ".join((r[0] or "").split()).lower() != label:
            continue
        if any(_PERIOD.match((c or "").strip()) for c in r[1:]):
            return i + 1
        fallback = fallback or (i + 1)
    return fallback


def has_marker(ws, kind, period):
    """True if a marker for (kind, period) already exists anywhere on the row."""
    return any(m["kind"] == kind and m["period"] == period
               for m in read_markers(ws))


def set_marker(ws, kind, period, col, *, dry_run=True):
    """Write a PENDING (red) P#-YYYY marker for `kind` at 0-based `col`.

    Red = the money hasn't been placed yet; the reconcile pass (plan_placements /
    apply_placements) turns it black when the ledger carries it. This is what the
    VA used to type by hand; auto-setting it on the first week of a new period lets
    the existing, tested placement machinery drop the special on the right week.
    Idempotent by contract — callers check has_marker() first."""
    vals = ws.get_all_values()
    row = _annotation_row(vals, kind)
    if row is None:
        raise RuntimeError("no {!r} annotation row on {!r}".format(
            _ROW_LABELS[kind], ws.title))
    # Accept the column letter too: write_week hands back "G", and a letter fed
    # to _col_letter dies on `"G" % 26` — which silently killed this marker on
    # every fill from 2026-08-01 to 2026-10-02 (run.py swallows the error).
    letter = col.strip().upper() if isinstance(col, str) else F._col_letter(col)
    a1 = "{}{}".format(letter, row)
    if dry_run:
        print("[dry-run] would set {} marker {} at {} (red/pending)".format(
            kind, period, a1))
        return a1
    if ws.title == F.LIVE_TAB:
        raise RuntimeError("refusing to write the live tab {!r} — sandbox only".format(
            F.LIVE_TAB))
    ws.update([[period]], a1, value_input_option="USER_ENTERED")
    ws.format(a1, {"textFormat": {"foregroundColor":
                                  {"red": 0.85, "green": 0, "blue": 0}}})
    return a1


def next_credico_marker(markers, weeks, week_mdy):
    """The Credico period whose marker belongs on `week_mdy`, or None.

    `weeks` is the sheet's week labels newest-first. The newest Credico marker
    P<n> sits at some week; CREDICO_EVERY_WEEKS newer than that is P<n+1> (Credico
    is monthly: P12 is followed by P1 of the next year)."""
    cred = [m for m in markers if m["kind"] == CREDICO and m["week"] in weeks]
    if not cred or week_mdy not in weeks:
        return None
    last = min(cred, key=lambda m: weeks.index(m["week"]))      # newest = leftmost
    if weeks.index(last["week"]) - weeks.index(week_mdy) != CREDICO_EVERY_WEEKS:
        return None
    n, year = (int(x) for x in _PERIOD.match(last["period"]).groups())
    return f"P1-{year + 1}" if n >= 12 else f"P{n + 1}-{year}"


def ledger_needles(kind, period):
    """Explanation substrings that identify this period's ledger rows.

    Special carries the period verbatim ('P6-2026 Special Override'), and it must
    ALSO say 'special override': the period label alone matches any other P<n>
    line on the ledger. On 2026-10-16 that placed $7,890.63 on Carlos as his
    P10-2026 Special while the real P10 Special wasn't even in Tableau yet (his
    Specials run $270-$420). Same test `_periods_in_ledger` already uses.
    Credico is MONTH-labelled ('June 2026 Standard Overrides - Credico'), so we
    map P<n> to month n and require BOTH the month-year and the full
    'standard overrides - credico' label — never just the period, which would
    also match that period's Special line."""
    m = _PERIOD.match(period)
    if not m:
        return []
    n, year = int(m.group(1)), m.group(2)
    if kind == SPECIAL:
        return [[period, "special override"]]
    month = _MONTHS[n - 1] if 1 <= n <= 12 else None
    cands = [[period, CREDICO_LABEL]]                   # in case it's period-labelled
    if month:
        cands.insert(0, [f"{month} {year}", CREDICO_LABEL])
    return cands


def amounts_for(rows, kind, period, *, owner_col, expl_col, amt_col):
    """{owner: amount} for one period, or None if the ledger has no such rows yet
    (=> still pending; leave the marker red)."""
    hdr = rows[0]
    from automations.override_bulletin.pulls import _hdr_col
    oc, ec, ac = (_hdr_col(hdr, c) for c in (owner_col, expl_col, amt_col))
    if None in (oc, ec, ac):
        return None
    for needles in ledger_needles(kind, period):
        out, cur = {}, None
        for r in rows[1:]:
            nm = (r[oc] or "").strip() if oc < len(r) else ""
            # Subtotal / grand-total rows are NOT money: the owner column carries
            # a label, and a blank owner on the row after one would otherwise be
            # charged to whoever came last. pulls.parse_override_summary has
            # skipped these from day one; this parser never did, and a crosstab
            # that grows a total row silently doubles somebody.
            if nm.lower() in _TOTAL_LABELS:
                cur = None
                continue
            if nm:
                cur = _norm_name(nm)
            expl = (r[ec] or "") if ec < len(r) else ""
            low = expl.lower()
            if cur and all(n.lower() in low for n in needles):
                v = _num_locale(r[ac]) if ac < len(r) else None
                if v is not None:
                    out[cur] = round(out.get(cur, 0) + v, 2)
        if out:
            return out
    return None


def _week_scale(vals, col):
    """What the target week is already worth org-wide: the section-1 `Total` row
    in that week's column. None when it can't be read (then the size guard stands
    down rather than blocking a placement on a reading failure)."""
    for r in vals:
        nm = " ".join((r[0] if r else "").split()).lower()
        if nm == "total":
            v = _num_locale(r[col]) if col < len(r) else None
            return v if v and v > 0 else None
    return None


def plan_placements(ws, ledger_rows, *, aliases=None, owner_col, expl_col, amt_col):
    """What to do about every marker.

    Returns (to_place, still_pending, orphans, held).

    to_place      — pending markers whose money has now landed
    still_pending — pending markers the ledger still doesn't carry
    orphans       — periods present in the ledger with NO marker (report, never
                    place: we don't know which week they belong to)
    held          — markers whose money LANDED but is out of scale for the week
                    (see MAX_PLACEMENT_SHARE). Left red so the next run retries;
                    a human has to look before this money goes in.
    """
    markers = read_markers(ws)
    vals = ws.get_all_values()
    to_place, still_pending, held = [], [], []
    for mk in markers:
        if not mk["pending"]:
            continue
        amts = amounts_for(ledger_rows, mk["kind"], mk["period"],
                           owner_col=owner_col, expl_col=expl_col, amt_col=amt_col)
        if amts and mk["kind"] == SPECIAL:
            amts = {k: v for k, v in (F.rekey(amts, aliases) if aliases else amts).items()
                    if k in SPECIAL_LEDGER_OWNERS}
        if amts:
            mk = {**mk, "amounts": F.rekey(amts, aliases) if aliases else amts}
            total = round(sum(amts.values()), 2)
            scale = _week_scale(vals, mk["col"])
            if scale and total > scale * MAX_PLACEMENT_SHARE:
                held.append({**mk, "total": total, "week_total": scale,
                             "share": total / scale})
                continue
            to_place.append(mk)
        else:
            still_pending.append(mk)
    known = {(m["kind"], m["period"]) for m in markers}
    orphans = []
    for kind in (CREDICO, SPECIAL):
        for per in sorted(_periods_in_ledger(ledger_rows, kind, expl_col=expl_col)):
            if (kind, per) not in known:
                orphans.append({"kind": kind, "period": per})
    return to_place, still_pending, orphans, held


def _periods_in_ledger(rows, kind, *, expl_col):
    """Period labels the ledger mentions for this kind (used to spot orphans)."""
    from automations.override_bulletin.pulls import _hdr_col
    ec = _hdr_col(rows[0], expl_col)
    found = set()
    if ec is None:
        return found
    for r in rows[1:]:
        expl = (r[ec] or "") if ec < len(r) else ""
        low = expl.lower()
        if kind == SPECIAL and "special override" in low:
            m = re.search(r"\bP(\d{1,2})-(\d{4})\b", expl)
            if m:
                found.add(f"P{int(m.group(1))}-{m.group(2)}")
        elif kind == CREDICO and CREDICO_LABEL in low:
            for i, mon in enumerate(_MONTHS, start=1):
                m = re.search(rf"\b{mon}\s+(\d{{4}})\b", expl)
                if m:
                    found.add(f"P{i}-{m.group(1)}")
    return found


def apply_placements(ws, to_place, *, roster, captains, dry_run=True):
    """Write each landed period into its marked week, then flip the marker black.

    Credico ADDS to the owner's existing weekly cell (it's part of the section-1
    regular component); Special sets the captain's Special-Override sub-row. The
    red->black flip is what makes this safe to re-run — a black marker is never
    reprocessed, so nothing is added twice."""
    if not dry_run and ws.title == F.LIVE_TAB:
        raise RuntimeError(f"refusing to write the live tab {F.LIVE_TAB!r} — sandbox only")
    vals = ws.get_all_values()
    forms = ws.get_values(value_render_option="FORMULA")
    updates, fmts, log = [], [], []
    amounts = {}        # (row, col) -> amounts now in the cell, kept across
                        # markers so two landing on one cell both count

    def _val(r, c):
        return (_num_locale(vals[r - 1][c]) or 0.0) if (
            r - 1 < len(vals) and c < len(vals[r - 1])) else 0.0

    def _parts(r, c):
        if (r, c) not in amounts:
            raw = forms[r - 1][c] if (
                r - 1 < len(forms) and c < len(forms[r - 1])) else ""
            amounts[(r, c)] = parts_of(raw, _val(r, c))
        return amounts[(r, c)]

    def _out(r, c, v):
        # A formula somebody typed stays in their style (no spaces), so the
        # backtrack keeps treating the cell as theirs.
        raw = forms[r - 1][c] if (
            r - 1 < len(forms) and c < len(forms[r - 1])) else ""
        t = cell(v)
        hand = str(raw).startswith("=") and not is_bot_sum(raw)
        return t.replace(" ", "") if hand and isinstance(t, str) else t
    for mk in to_place:
        col_letter = F._col_letter(mk["col"])
        for owner, amt in mk["amounts"].items():
            if mk["kind"] == CREDICO:
                hit = roster.get(owner)
                if not hit:
                    log.append(f"  ! {mk['period']} credico: {owner} not on the roster")
                    continue
                row = hit[0]
                cur = float(Sum(_parts(row, mk["col"])))
                amounts[(row, mk["col"])] = _parts(row, mk["col"]) + [amt]
                new = Sum(amounts[(row, mk["col"])])
                log.append(f"  {mk['period']} credico {owner}: {cur} + {amt} = {new}")
            else:
                caps = captains.get(owner) or {}
                row = caps.get("special")
                if not row:
                    log.append(f"  ! {mk['period']} special: no Special row for {owner}")
                    continue
                new = round(amt, 2)
                log.append(f"  {mk['period']} special {owner}: = {new}")
                # The ALL ORG cell carries regular + captain + special, so the
                # special goes there too — without it the bulletin's year total
                # stays short until a backtrack happens to rebuild that week
                # (P10-2026 sat $39,637.05 short, 2026-10-30). Added on top of
                # whatever special the sub-row already held, net of it.
                hit = roster.get(owner)
                if hit:
                    c = mk["col"]
                    prev = _val(row, c)
                    r1 = hit[0]
                    cur = float(Sum(_parts(r1, c)))
                    # captain + special is ONE amount in the ALL ORG cell
                    capt = _val(caps["captain"], c) if caps.get("captain") else 0.0
                    amounts[(r1, c)] = replace_part(
                        _parts(r1, c), capt + prev, capt + new)
                    s1 = Sum(amounts[(r1, c)])
                    log.append(f"  {mk['period']} ALL ORG {owner}: {cur} -> {s1}")
                    updates.append({"range": f"{col_letter}{r1}", "values": [[_out(r1, c, s1)]]})
            updates.append({"range": f"{col_letter}{row}", "values": [[_out(row, mk["col"], new)]]})
        # marker goes black once its money is placed
        fmts.append({"range": f"{col_letter}{mk['row']}",
                     "format": {"textFormat": {"foregroundColor":
                                               {"red": 0, "green": 0, "blue": 0}}}})
    if dry_run:
        print(f"[dry-run] would place {len(updates)} cell(s) and un-red "
              f"{len(fmts)} marker(s) on {ws.title!r}:")
        for line in log:
            print(line)
        return updates, fmts
    if updates:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
    for f in fmts:
        ws.format(f["range"], f["format"])
    for line in log:
        print(line)
    return updates, fmts
