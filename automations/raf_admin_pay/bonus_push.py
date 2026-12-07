"""Copy one admin's Apex bonus into Raf's two sheets (Maud's Loom 2026-12-07).

Everything person-specific (who, base pay, which sheets / tabs / row labels) lives in the
PRIVATE settings JSON on Drive under "bonus_push" -- this repo is public:

  "bonus_push": {"name": <name on the Bonuses tab>, "base": <weekly pay>, "weeks_back": 4,
                 "ars":     {"sheet": <id>, "tab": <tab>, "row": <col C name>, "first_year": 2025},
                 "hidalgo": {"sheet": <id>, "tab": <tab>, "header": "Fixed Expenses", "row": <label>}}

Rule (checked against both sheets back to WE 10/11/2026): the bonus Apex pays for week X
goes in the sheets' WE X+7 column.
  - ARS sheet, "Got Paid" for that person = base + bonus.
  - Hidalgo's finances, the bonus row = -bonus (0 when there was none).
Every run re-checks the last `weeks_back` Apex weeks, so a bonus entered in Apex after
Thursday's run lands the next Thursday. A week whose column isn't there yet (Hidalgo's is
added on Fridays) is skipped and picked up next time. Only cells that differ are written.
"""
from __future__ import annotations

import datetime as dt
import re

from . import extras as X


def _ars_cols(head: list, first_year: int) -> dict:
    """{week_ending: column index of 'Got Paid'} from the ARS tab's first row."""
    year, prev, out = int(first_year), None, {}
    for j, t in enumerate(head):
        m = re.match(r"^WE\s*(\d{1,2})/(\d{1,2})", str(t))
        if not m:
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        if prev and mo < prev:
            year += 1
        prev = mo
        out[dt.date(year, mo, da)] = j + 1
    return out


def _near_year(mo: int, da: int, near: dt.date) -> dt.date | None:
    best = None
    for y in (near.year - 1, near.year, near.year + 1):
        try:
            d = dt.date(y, mo, da)
        except ValueError:
            continue
        if best is None or abs((d - near).days) < abs((best - near).days):
            best = d
    return best


def _hidalgo_cols(head: list, near: dt.date) -> dict:
    """{week_ending: column index} from a header row like ' WE 12.6 '."""
    out = {}
    for j, t in enumerate(head):
        m = re.match(r"^\s*WE\s*(\d{1,2})\.(\d{1,2})\s*$", str(t))
        if m:
            out[_near_year(int(m.group(1)), int(m.group(2)), near)] = j
    return out


def _a1(j: int) -> str:
    out, j = "", j + 1
    while j:
        j, r = divmod(j - 1, 26)
        out = chr(65 + r) + out
    return out


def plan(cfg: dict, bonus: dict, last_we: dt.date, ars_vals: list, hid_vals: list) -> list:
    """-> [(sheet, tab, a1, old, new, what)] for cells that need changing. Pure (testable).
    bonus = {apex_week_ending: amount} for the person."""
    shift = dt.timedelta(days=7)
    apex_weeks = [last_we - dt.timedelta(days=7 * k) for k in range(int(cfg.get("weeks_back", 4)))]
    out = []

    a = cfg["ars"]
    cols = _ars_cols(ars_vals[0] if ars_vals else [], a["first_year"])
    r = next((i for i, row in enumerate(ars_vals) if i >= 2 and len(row) > 2
              and str(row[2]).strip() == a["row"]), None)
    if r is None:
        raise LookupError(f"no row {a['row']!r} in column C of {a['tab']!r}")
    for we in apex_weeks:
        j = cols.get(we + shift)
        if j is None:
            continue
        sub = (ars_vals[1] + [""] * (j + 1))[j] if len(ars_vals) > 1 else ""
        if str(sub).strip() != "Got Paid":
            raise LookupError(f"{a['tab']!r} WE {we + shift}: expected 'Got Paid' under it, found {sub!r}")
        old = (ars_vals[r] + [""] * (j + 1))[j]
        if str(old).strip() == "" and not bonus.get(we):
            continue                      # blank and no bonus: not a week she was paid here
        new = round(float(cfg["base"]) + bonus.get(we, 0.0), 2)
        if abs(X.money(old) - new) > 0.004 or str(old).strip() == "":
            out.append((a["sheet"], a["tab"], f"{_a1(j)}{r + 1}", old, new, f"ARS WE {we + shift:%m/%d}"))

    h = cfg["hidalgo"]
    hr = next((i for i, row in enumerate(hid_vals) if row and str(row[0]).strip() == h["header"]), None)
    if hr is None:
        raise LookupError(f"no {h['header']!r} header row on {h['tab']!r}")
    r = next((i for i in range(hr + 1, len(hid_vals))
              if hid_vals[i] and str(hid_vals[i][0]).strip() == h["row"]), None)
    if r is None:
        raise LookupError(f"no row {h['row']!r} under {h['header']!r} on {h['tab']!r}")
    cols = _hidalgo_cols(hid_vals[hr], last_we)
    for we in apex_weeks:
        j = cols.get(we + shift)
        if j is None:
            continue
        old = (hid_vals[r] + [""] * (j + 1))[j]
        if str(old).startswith("="):
            continue
        if str(old).strip() == "" and not bonus.get(we):
            continue
        new = -round(bonus.get(we, 0.0), 2) or 0.0
        if abs(_acct(old) - new) > 0.004 or str(old).strip() == "":
            out.append((h["sheet"], h["tab"], f"{_a1(j)}{r + 1}", old, new, f"Hidalgo WE {we + shift:%m/%d}"))
    return out


def _acct(v) -> float:
    """' $ (500.00)' -> -500; ' $ -   ' -> 0."""
    s = str(v or "").strip()
    neg = "(" in s or s.lstrip("$ ").startswith("-") and re.search(r"\d", s)
    n = X.money(s.replace("(", "").replace(")", "").replace("-", ""))
    return -n if neg else n


def push(svc, cfg: dict, bonus: dict, last_we: dt.date, log=print, write: bool = True) -> int:
    sh = X._sheets(svc)
    ars = X._values(sh, cfg["ars"]["sheet"], cfg["ars"]["tab"])
    hid = X._values(sh, cfg["hidalgo"]["sheet"], cfg["hidalgo"]["tab"])
    todo = plan(cfg, bonus, last_we, ars, hid)
    if not todo:
        log(f"bonus push: last {cfg.get('weeks_back', 4)} weeks already match Apex -- nothing written")
        return 0
    for sheet, tab, a1, old, new, what in todo:
        log(f"bonus push: {what} {a1}: {str(old).strip() or '(blank)'} -> {new:,.2f}"
            + ("" if write else "  (dry run)"))
    if write:
        by_sheet = {}
        for sheet, tab, a1, old, new, _ in todo:
            by_sheet.setdefault(sheet, []).append({"range": f"'{tab}'!{a1}", "values": [[new]]})
        for sheet, data in by_sheet.items():
            sh.spreadsheets().values().batchUpdate(
                spreadsheetId=sheet, body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    return len(todo)


def from_workbook(apex_we: dt.date):
    """For the Friday Hidalgo fill: (row label, -bonus) for Apex week `apex_we`, read from the
    Bonuses tab of the Drive workbook Lucy rebuilt on Thursday. (label, None) if the workbook
    doesn't reach that week yet; None if no bonus_push is set up."""
    from automations.raf_admin_pay import build as B
    from automations.raf_admin_pay import run as R
    svc = R._drive()
    cfg = R.load_settings(svc).get("bonus_push")
    if not cfg:
        return None
    got = B.read_bonus_rows(R._download(svc, R.XLSX_ID), {cfg["name"]})
    label = cfg["hidalgo"]["row"]
    if apex_we not in got.get("_weeks", set()):
        return label, None
    return label, (-round(got.get(cfg["name"], {}).get(apex_we, 0.0), 2) or 0.0)
