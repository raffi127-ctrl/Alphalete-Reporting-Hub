"""Re-key an ICD's relayed rows into the vocabulary the knocks board is drawn in.

WHAT THIS IS NOT: a schema. The board renderer decides which board to draw by
looking at which KEYS a row has -- a wireless office has no Talk-To split, an
Energy Wells office has VL and Presentation, a B2B office has neither -- so
flattening every office onto one fixed set of fields would hand
`knocks_shape()` the wrong answer and draw a plausible-looking board with every
disposition blank. Only the columns the office's own grid actually had come
through, which is exactly what makes the routing work.

THE CANONICAL NAMES ARE THE LIVE HEADERS. `total_knocks.pull._resolve_columns`
matches `idx.get(_norm(col))` -- there is no alias table anywhere, because the
Sheet's column names were taken from the page in the first place. So this is
mostly a re-spelling: the agent relayed normalised header text, and this puts
back the exact canonical casing the renderer indexes by.

Total Talk To is CALCULATED, never scraped -- the same five buckets
total_knocks sums, and for the same reason: no office's page carries it.
"""
from __future__ import annotations

import re
from typing import Dict, List

from automations.total_knocks import pull as TP
from automations.shared import ownerville_knocks as K


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _int(v) -> int:
    try:
        return int(float(re.sub(r"[^\d.\-]", "", str(v)) or 0))
    except (TypeError, ValueError):
        return 0


# Every column the renderers know about, in every shape. Built from the pull
# module so a column added there reaches ICD offices without a second edit.
def _known_columns() -> List[str]:
    seen, out = set(), []
    for name in dir(TP):
        if not name.startswith("COL_"):
            continue
        value = getattr(TP, name)
        if isinstance(value, str) and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _gaps_count(value) -> int:
    """'3 gaps' -> 3. The endpoint has returned both a count and a phrase."""
    m = re.search(r"(\d+)", str(value or ""))
    return int(m.group(1)) if m else 0


def gaps_by_id(tracker: List[Dict]) -> Dict[str, Dict]:
    """{badge id: {Gaps, Total Gaps (min)}} from the Time Tracker rows."""
    out = {}
    for row in tracker or []:
        rid = str((row or {}).get("id", "")).strip()
        if not rid or rid == "0":
            continue
        out[rid] = {TP.COL_GAPS: _gaps_count(row.get("gaps")),
                    TP.COL_TOTAL_GAPS: _int(row.get("totalGapMinutes"))}
    return out


# Which disposition buckets add up to Total Talk To, per campaign.
#
# WHY THIS EXISTS (2026-09-15). This used to be a single `if COL_TALK_TO_NI in
# rec` test, which is fiber's signature -- so on the relay path EVERY OTHER
# campaign whose board draws the column got it blank. Ryan's B2B Box board
# showed an empty "Total Talk to" per rep and an OFFICE TOTAL line reading
# 0 / 0.0% / 0.0, which is the believable-wrong number the comment below warns
# about. The central AppStream path (rashad_metrics.knocks_pull) had always
# summed the right parts per campaign; only the ICD relay path had not.
#
# THE LISTS ARE IMPORTED, NOT RETYPED. knocks_pull owns them, they were read
# off the live grids, and test_b2b_shapes.py pins them -- a second copy here
# would drift the first time a bucket is added.
def _parts_by_shape() -> "Dict[str, list]":
    from automations.rashad_metrics import knocks_pull as KP
    from automations.total_knocks import render as R
    return {
        R.SHAPE_HOUSE:      list(TP.TALK_TO_PARTS),
        R.SHAPE_ENERGYWELL: list(KP._ENERGYWELL_TALK_TO_PARTS),
        R.SHAPE_B2B_ATT:    list(KP._B2B_ATT_TALK_TO_PARTS),
        R.SHAPE_B2B_BOX:    list(KP._B2B_BOX_TALK_TO_PARTS),
        R.SHAPE_VERIZON:    list(TP.VERIZON_TALK_TO_PARTS),
        # SHAPE_WIRELESS and SHAPE_GAPS_ONLY are deliberately absent: neither
        # board draws Total Talk to, and neither grid carries the parts.
    }


def talk_to_parts(rec: Dict) -> "list | None":
    """The buckets this row's campaign sums into Total Talk To, or None.

    None means "this shape has no talk-to number", which is a real answer for
    a wireless or gaps-only grid -- not a failure to recognise it.
    """
    from automations.total_knocks.render import knocks_shape, b2b_vocab
    from automations.total_knocks.render import SHAPE_B2B_ATT, SHAPE_B2B_BOX
    shape = knocks_shape([rec])
    vocab = (b2b_vocab([rec]) if shape in (SHAPE_B2B_ATT, SHAPE_B2B_BOX)
             else "")
    if vocab == "v3":
        from automations.rashad_metrics import knocks_pull as KP
        return list(KP._B2B_ATT_TALK_TO_PARTS_V3 if shape == SHAPE_B2B_ATT
                    else KP._B2B_BOX_TALK_TO_PARTS_V3)
    if shape in (SHAPE_B2B_ATT, SHAPE_B2B_BOX) and vocab == "v2":
        from automations.rashad_metrics import knocks_pull as KP
        return list(KP._B2B_ATT_TALK_TO_PARTS_V2 if shape == SHAPE_B2B_ATT
                    else KP._B2B_BOX_TALK_TO_PARTS_V2)
    return _parts_by_shape().get(shape)


def to_rows(raw: List[Dict[str, str]],
            tracker: "List[Dict] | None" = None) -> List[Dict]:
    """Relayed rows -> rows the board renderer can draw.

    Rows with no Rep are dropped: DataTables renders a 'no data available'
    row, and a totals line is not a person.
    """
    canonical = _known_columns()
    by_id = gaps_by_id(tracker)
    out = []
    for row in raw or []:
        row = {_norm(k): v for k, v in (row or {}).items()}
        rep = (row.get(_norm(TP.COL_REP)) or "").strip()
        if not rep or rep.lower() in ("total", "totals"):
            continue

        rec = {}
        for col in canonical:
            key = _norm(col)
            if key not in row:
                continue                      # absent here means absent THERE
            value = row[key]
            rec[col] = (_int(value) if col in TP.COUNT_COLUMNS
                        else (value or "").strip())

        rec[TP.COL_REP] = rep
        # Consumer tallies (B2B), attached to the row by the office's own
        # machine (ownerville_knocks.attach_consumer). Absent = that machine
        # did not send them; the board then simply has no consumer columns.
        for col, key in zip(K.CONSUMER_COLUMNS, K.CONSUMER_KEYS):
            if key in row:
                rec[col] = _int(row[key])
        # Calculated, exactly as the pull does it -- and for EVERY campaign
        # whose board draws the column, not just fiber's.
        #
        # ONLY FOR AN OFFICE WHOSE GRID CARRIES THAT CAMPAIGN'S PARTS. A
        # wireless grid has Come Back but none of the rest, so summing "the
        # parts that happen to be here" would publish a Total Talk To that is
        # simply wrong -- and wrong in the believable direction, which is the
        # kind nobody catches from the board. `talk_to_parts` returns None for
        # that shape, and the key stays absent.
        parts = talk_to_parts(rec)
        if parts:
            rec[TP.COL_TOTAL_TALK_TO] = sum(
                _int(rec.get(p, 0)) for p in parts) + TP.extra_talk_to(rec)

        # Gaps ride in from the Time Tracker, matched on badge id. A rep with
        # no tracker row keeps them BLANK rather than 0 -- "did not clock in"
        # and "stood still for zero minutes" are different facts, and the
        # board draws them differently.
        merged = by_id.get(str(rec.get(TP.COL_ID, "")).strip())
        if merged:
            rec.update(merged)
        out.append(rec)
    return out


def shape_of(rows: List[Dict]) -> str:
    """Which board these rows will be drawn as. Empty rows -> ''. """
    if not rows:
        return ""
    from automations.total_knocks.render import knocks_shape
    return knocks_shape(rows)
