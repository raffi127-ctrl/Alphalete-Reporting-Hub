"""Maud's additions to the Apex numbers (2026-12-07), read fresh every run.

Everything person-specific lives in ONE private settings file on Drive, next to
the workbook (the repo is public -- no names or pay here):

    "Raf Admin Pay - Lucy settings (fixes, loans, extra people).json"
    {
      "apex_only":   {"maud": ["<name>", ...]},          # people from Maud's own Apex login
      "fixes":       [{"name": "...", "we": "YYYY-MM-DD", "set": {"add": 0.0}, "why": "..."}],
      "loans":       {"sheet": "<id>", "tab": "LOANS - current",
                      "people": {"<block title starts with>": "<name on the workbook>"}},
      "sheet_people": {"sheet": "<id>", "tab": "ARS PNL", "first_year": 2025,
                       "label": "ARS PNL sheet", "people": {"<row name>": "<name on the workbook>"}},
      "fixed_pay":   [{"name": "...", "from": "YYYY-MM-DD", "amount": 0, "label": "Set amount"}]
    }

What each does (Maud 2026-12-07):
  fixes        -- a wrong Apex line corrected outside Apex (a mistyped addition
                  fixed by hand): the named fields of that person's line that week
                  are replaced.
  loans        -- loan repayments are NOT pay cuts: every "NPD" / "Off Salary" row of
                  that person's block on the loans tab is added back to the week it
                  came out of (pay date -> the Sunday before). Taken from Apex's Net
                  Pay Deduction first; if Apex took it out of Salary instead, Salary is
                  put back, never above their salary in the nearest normal week before/after.
  sheet_people -- people paid outside Apex: the "Got Paid" column of their row on the
                  ARS PNL tab, past weeks only (the tab is filled weeks ahead).
  fixed_pay    -- a set amount every week from a start week.
The workbook's newest week still comes from Apex (run.py); these never push it out.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from automations.raf_admin_pay import pull as P

SETTINGS_TAG = ("raf_admin_pay", "settings")
SETTINGS_NAME = "Raf Admin Pay - Lucy settings (fixes, loans, extra people).json"
HDR = ["End", "First", "Last", "Department", "Salary", "GrossPay", "EmployeeStatusID"]
PAID_OUT = ("npd", "off salary")          # loan rows that came out of a paycheck


def money(v) -> float:
    s = re.sub(r"[^0-9.\-]", "", str(v or ""))
    try:
        return float(s) if s not in ("", "-", ".") else 0.0
    except ValueError:
        return 0.0


def us_date(v):
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*$", str(v or ""))
    if not m:
        return None
    y = int(m.group(3))
    return dt.date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2)))


def week_of_payday(d: dt.date) -> dt.date:
    """Friday 12/4 pays the week ending Sunday 11/29: the Sunday before the pay date."""
    back = (d.weekday() + 1) % 7 or 7
    return d - dt.timedelta(days=back)


def _sheets(svc):
    from googleapiclient.discovery import build
    return build("sheets", "v4", credentials=svc._http.credentials, cache_discovery=False)


def _values(sh, sheet: str, tab: str) -> list:
    return sh.spreadsheets().values().get(spreadsheetId=sheet, range=f"'{tab}'").execute().get("values", [])


def _tsv(label: str, rows: list) -> str:
    out = ["#ACCT\t" + label, "#PER", "#HDR\t" + "\t".join(HDR), "#ROWS"]
    out += ["\t".join(P._cell(x) for x in r) for r in rows]
    return "\n".join(out) + "\n"


def _split(name: str):
    first, _, last = name.partition(" ")
    return first, last


# ---------------------------------------------------------------- extra people
def sheet_people_rows(values: list, cfg: dict) -> list:
    """[End, First, Last, Dept, Salary, Gross, Status] for each person's paid weeks."""
    head = values[0] if values else []
    year, prev, cols = int(cfg["first_year"]), None, []
    for j, t in enumerate(head):
        m = re.match(r"^WE\s*(\d{1,2})/(\d{1,2})", str(t))
        if not m:
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        if prev and mo < prev:
            year += 1
        prev = mo
        cols.append((j + 1, dt.date(year, mo, da)))        # "Got Paid" = next column
    out = []
    for row_name, show in cfg["people"].items():
        hit = next((r for r in values[2:] if len(r) > 2 and str(r[2]).strip() == row_name), None)
        if hit is None:
            raise LookupError(f"no row named {row_name!r} on the {cfg['tab']} tab")
        first, last = _split(show)
        for j, we in cols:
            amt = money(hit[j]) if j < len(hit) else 0.0
            if amt:
                out.append([we.isoformat(), first, last, "Sheet", amt, amt, "Active"])
    return out


def fixed_pay_rows(cfg: dict, today: dt.date) -> list:
    first, last = _split(cfg["name"])
    we, out = dt.date.fromisoformat(cfg["from"]), []
    while we < today:
        out.append([we.isoformat(), first, last, "Set", cfg["amount"], cfg["amount"], "Active"])
        we += dt.timedelta(days=7)
    return out


# ---------------------------------------------------------------- loans
def loan_paybacks(values: list, people: dict) -> list:
    """[(name, week_ending, amount)] for every paycheck loan repayment."""
    out, who = [], None
    for r in values:
        r = list(r) + [""] * 5
        a, b = str(r[0]).strip(), str(r[1]).strip()
        if not any(str(x).strip() for x in r[:5]):
            who = None                                  # blank row ends a block
            continue
        if a and not b and not a.lower().startswith(("loan", "forgiven")):
            who = next((n for k, n in people.items() if a.lower().startswith(k.lower())), None)
            continue
        if who and a.lower().startswith(PAID_OUT):
            d, amt = us_date(b), money(r[3])
            if d and amt:
                out.append((who, week_of_payday(d), amt))
    return out


def make_adjust(settings: dict, paybacks: list, log=print):
    fixes = settings.get("fixes", [])

    def adjust(data: list) -> list:
        n_fix = 0
        for f in fixes:
            we = dt.date.fromisoformat(f["we"])
            added = False
            for d in data:
                if d["name"] == f["name"] and d["we"] == we:
                    d.update({k: float(v) for k, v in f.get("set", {}).items()})
                    if not added:          # "add_to": paid outside Apex, counted once (Maud 12/10)
                        for k, v in f.get("add_to", {}).items():
                            d[k] += float(v)
                        added = True
                    n_fix += 1
            if f.get("add_to") and not added:
                log(f"extras: no Apex line for a fix on WE {we} -- its amount is NOT counted")
        by = defaultdict(list)
        for d in data:
            by[(d["name"], d["we"])].append(d)
        loan_weeks = {(n, w) for n, w, _ in paybacks}
        back_npd = back_sal = skipped = 0
        for name, we, amt in paybacks:
            lines = by.get((name, we), [])
            if not lines:
                skipped += 1
                continue
            rest = amt
            for d in lines:                               # 1) Apex's net pay deduction
                x = min(d["ded"], rest)
                d["ded"] -= x
                rest -= x
                back_npd += x > 0
            if rest > 0.005:                              # 2) taken out of salary instead
                # usual salary = the nearest normal (no-loan) week before and after
                normal = sorted(w for (n, w) in by if n == name and (n, w) not in loan_weeks)
                near = [w for w in ([x for x in normal if x < we][-1:] + [x for x in normal if x > we][:1])]
                now = sum(d["salary"] for d in lines)
                usual = max((sum(x["salary"] for x in by[(name, w)]) for w in near), default=now)
                put = min(rest, usual - now)
                if put > 0.005:
                    top = max(lines, key=lambda d: d["salary"])
                    top["salary"] += put
                    top["gross"] += put
                    back_sal += 1
        for d in data:
            d["net"] = d["gross"] + d["add"] - d["ded"]
        log(f"extras: {n_fix} corrected line(s); loan paybacks {len(paybacks)} -- "
            f"{back_npd} from Net Pay Deduction, {back_sal} back into Salary, {skipped} with no Apex week")
        return data

    return adjust


# ---------------------------------------------------------------- run.py entry
def gather(svc, settings: dict, tmp, today: dt.date, log=print):
    """-> (extra TSV files, adjust function, Notes lines)."""
    sh = _sheets(svc)
    files, notes = [], []
    sp = settings.get("sheet_people")
    if sp:
        rows = sheet_people_rows(_values(sh, sp["sheet"], sp["tab"]), sp)
        f = tmp / "extra_sheet_people.tsv"
        f.write_text(_tsv(sp["label"], rows), encoding="utf-8")
        files.append(f)
        notes.append(f"{', '.join(sp['people'].values())}: paid outside Apex -- the 'Got Paid' column of "
                     f"their row on the {sp['tab']} tab (Apex Account column shows '{sp['label']}'), "
                     "past weeks only.")
    fp = settings.get("fixed_pay", [])
    if fp:
        f = tmp / "extra_fixed_pay.tsv"
        f.write_text(_tsv(fp[0].get("label", "Set amount"),
                          [r for c in fp for r in fixed_pay_rows(c, today)]), encoding="utf-8")
        files.append(f)
        for c in fp:
            notes.append(f"{c['name']}: set amount ${c['amount']:,.2f} every week from WE "
                         f"{dt.date.fromisoformat(c['from']):%m/%d/%Y} (not in Apex).")
    paybacks = []
    ln = settings.get("loans")
    if ln:
        paybacks = loan_paybacks(_values(sh, ln["sheet"], ln["tab"]), ln["people"])
        notes.append(f"Loan repayments are NOT counted as pay cuts for {', '.join(ln['people'].values())}: "
                     f"each NPD / Off Salary row on the '{ln['tab']}' tab is added back to the week it came "
                     "out of (pay date -> the Sunday before).")
    for fx in settings.get("fixes", []):
        notes.append(f"{fx['name']} WE {dt.date.fromisoformat(fx['we']):%m/%d/%Y}: corrected outside Apex "
                     f"({fx.get('why', 'Maud')}).")
    for key, names in settings.get("apex_only", {}).items():
        notes.append(f"{', '.join(names)}: from Maud's own Apex login (all sections, not just Office Admins).")
    return files, make_adjust(settings, paybacks, log), notes


# ---------------------------------------------------------------- monthly bonus sheet
def first_sunday(y: int, m: int) -> dt.date:
    d = dt.date(y, m, 1)
    return d + dt.timedelta(days=(6 - d.weekday()) % 7)


def monthly_bonus(values: list) -> dict:
    """Rows [Year (only on a year's first row), Month name, Amount] -> {first WE of month: amount}."""
    names = {dt.date(2000, k, 1).strftime("%B").lower(): k for k in range(1, 13)}
    out, year = {}, None
    for r in values[1:]:
        r = list(r) + ["", "", ""]
        if re.fullmatch(r"\s*\d{4}\s*", str(r[0])):
            year = int(r[0])
        mo = names.get(str(r[1]).strip().lower())
        amt = money(r[2])
        if year and mo and amt:
            out[first_sunday(year, mo)] = amt
    return out


def monthly_people(svc, cfg: dict) -> dict:
    """{name: {week_ending: amount}} for every "monthly" person on the Bonuses tab."""
    sh, out = _sheets(svc), {}
    for p in (cfg or {}).get("people", []):
        if p["from"] == "monthly":
            out[p["name"]] = monthly_bonus(_values(sh, p["sheet"], p["tab"]))
    return out
