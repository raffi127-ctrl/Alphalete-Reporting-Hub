"""Read one week's RH commission sheet (the Wednesday drop, "RH m.d.yy") into
plan.SheetRep rows. Read-only.

Tab "Reps Name & Commission Payout": columns found by header -- "Rep Name",
"Final Pay", "Bonus", "NPA", "Clawback". Tab "Extra Payouts": the NPA notes
(Rep Name | Type | Amount | Note) go into Apex's Comments.
"""
from __future__ import annotations

import datetime as dt
from typing import List, Tuple

from automations.raf_apex_payroll.plan import SheetRep, money, norm

#: RH "Bonus" is "Partner Bonus" since 2026-12-11; older sheets say "Bonus"
NEED = ("Rep Name", "Final Pay", "Partner Bonus", "NPA", "Clawback")
BONUS = "Partner Bonus"


class SheetError(RuntimeError):
    pass


def find_sheet(week_end: dt.date) -> dict:
    """The RH sheet for this week-ending Sunday ({id, name})."""
    from automations.commission_sheet.drive_auth import service
    from automations.commission_sheet.weekly_drop import our_sheets
    for w, f in our_sheets(service()):
        if w == week_end:
            return f
    raise SheetError(f"no RH sheet for WE {week_end:%m/%d/%Y} in the Commission Sheets folder")


def parse(payout: List[list], extra: List[list]) -> List[SheetRep]:
    if not payout:
        raise SheetError("the payout tab is empty")
    head = [str(h).strip() for h in payout[0]]
    head = [BONUS if h == "Bonus" and BONUS not in payout[0] else h for h in head]
    missing = [h for h in NEED if h not in head]
    if missing:
        raise SheetError("payout tab has no column " + ", ".join(missing))
    col = {h: head.index(h) for h in NEED}
    col["Bonus"] = col[BONUS]
    notes = {}
    for r in extra[1:] if extra else []:
        r = list(r) + ["", "", "", ""]
        if str(r[1]).strip().upper() == "NPA" and str(r[0]).strip():
            k = norm(r[0])
            note = str(r[3]).strip()
            if note:
                notes[k] = (notes[k] + "; " + note) if k in notes else note
    reps = []
    for r in payout[1:]:
        r = list(r) + [""] * len(head)
        name = str(r[col["Rep Name"]]).strip()
        if not name or name.upper().startswith("TOTAL"):
            continue
        reps.append(SheetRep(
            name=name,
            final_pay=money(r[col["Final Pay"]]),
            bonus=money(r[col["Bonus"]]),
            npa=money(r[col["NPA"]]),
            clawback=money(r[col["Clawback"]]),
            npa_note=notes.get(norm(name), ""),
        ))
    return reps


def read(week_end: dt.date) -> Tuple[dict, List[SheetRep]]:
    from automations.commission_sheet import pct_payout as PP
    from automations.recruiting_report.fill import open_by_key
    f = find_sheet(week_end)
    sh = open_by_key(f["id"])
    payout = PP._payout_ws(sh).get_values(value_render_option="UNFORMATTED_VALUE")
    try:
        extra = sh.worksheet(PP.TAB_EXTRA).get_values("A1:D400", value_render_option="UNFORMATTED_VALUE")
    except Exception:  # noqa: BLE001 -- older sheets: no Extra tab, no notes
        extra = []
    return f, parse(payout, extra)
