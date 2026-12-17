"""What goes into Apex for each rep -- pure logic, no browser, no Sheets.

Rules (Maud 2026-11-25 .. 2026-12-03, memory "Raf THU Apex Payroll"):
  * Commission Adjustment (Apex ManualCommissionAmount)
        = RH payout "Final Pay" - |"Clawback"|
  * RH "Bonus" (RAF PNL bonus)        -> Apex Bonus (CommissionBonus), separate
  * RH "NPA"                          -> Apex Net Pay Addition, reason in Comments
                                         (the Extra Payouts note; "." if none).
                                         No NPA -> the field stays BLANK, never $0.
  * Net Pay Deduction: never touched; clawbacks come out of Commission Adjustment.
  * NEVER paid in Apex, even when on the sheet and the PNL: Amjad Malhas,
    Jay (James) Turnage.
  * A rep whose Commission Adjustment would be below $0 (only a clawback, no pay)
    is left out and reported -- Maud carries the clawback to a later week.
  * Reps on the sheet but not in this Apex pay period are reported, never guessed.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Maud 2026-11-26 / 2026-12-03: never paid in Apex.
NEVER_PAY = {"amjad malhas", "jay turnage", "james turnage"}

# RH sheet name -> the name Apex shows (both lower-case, accents dropped).
APEX_NAME = {
    "bas el hassan": "basil elhassan",
    "justin carlos avila": "justin avila",
    "nick whitehead": "nicholas whitehead",
    "jay turnage": "james turnage",
    "jeny madrid pineda": "jeny madrid",            # WE 12.13: Apex has no 2nd last name
    "rayner ramirez delgado": "rayner ramire",      # WE 12.13: spelled this way in Apex
}

CENT = 0.005


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z ]+", " ", s.lower().replace("'", "").replace("-", " "))
    return re.sub(r"\s+", " ", s).strip()


def money(v) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    try:
        x = float(s.strip("()") or 0)
    except ValueError:
        return 0.0
    return -x if neg else x


@dataclass
class SheetRep:
    name: str
    final_pay: float = 0.0
    bonus: float = 0.0
    npa: float = 0.0
    clawback: float = 0.0
    npa_note: str = ""

    @property
    def commission_adjustment(self) -> float:
        return round(self.final_pay - abs(self.clawback), 2)


@dataclass
class Change:
    sheet_name: str
    apex_name: str
    pay_period_id: int
    target: Dict[str, object]          # Apex field -> new value
    before: Dict[str, object]          # Apex field -> value now


@dataclass
class Plan:
    changes: List[Change] = field(default_factory=list)     # needs a save
    already: List[str] = field(default_factory=list)        # Apex already matches
    never_pay: List[str] = field(default_factory=list)      # Amjad / Jay
    below_zero: List[str] = field(default_factory=list)     # clawback only
    not_in_apex: List[str] = field(default_factory=list)    # on the sheet, not in Apex
    apex_only: List[str] = field(default_factory=list)      # pay in Apex, not on sheet
    expected_total: float = 0.0                              # Sales Rep Payroll Total after

    def lines(self) -> List[str]:
        out = [f"to save: {len(self.changes)} reps; already right: {len(self.already)}",
               f"expected Sales Rep Payroll Total: ${self.expected_total:,.2f}"]
        if self.never_pay:
            out.append("left at $0 on purpose (never paid in Apex): " + ", ".join(self.never_pay))
        if self.below_zero:
            out.append("left out, clawback only (pay would be below $0): " + ", ".join(self.below_zero))
        if self.not_in_apex:
            out.append("NOT in this Apex pay period -- add them in Apex, then run again: "
                       + ", ".join(self.not_in_apex))
        if self.apex_only:
            out.append("have pay in Apex but are not on the sheet (left as is): "
                       + ", ".join(self.apex_only))
        return out


def apex_full_name(e: dict) -> str:
    return f"{(e.get('EmployeeFirstName') or '').strip()} {(e.get('EmployeeLastName') or '').strip()}".strip()


def match(sheet_name: str, entries: List[dict]) -> Optional[dict]:
    """The Apex line for this sheet name: exact (after APEX_NAME), else the one
    line with the same first + last word. Never a guess between two."""
    want = norm(sheet_name)
    want = APEX_NAME.get(want, want)
    exact = [e for e in entries if norm(apex_full_name(e)) == want]
    if not exact:
        # same letters, different spacing / punctuation: "Robbins-Reyes" vs
        # "RobbinsReyes", "Ron'Nae" vs "Ron`Nae" (WE 12.13)
        squash = want.replace(" ", "")
        exact = [e for e in entries if norm(apex_full_name(e)).replace(" ", "") == squash]
    if exact:
        active = [e for e in exact if str(e.get("EmployeeStatusID", "")).lower() == "active"]
        return (active or exact)[0]
    w = want.split()
    if len(w) < 2:
        return None
    loose = [e for e in entries
             if (n := norm(apex_full_name(e)).split()) and len(n) >= 2
             and n[0] == w[0] and n[-1] == w[-1]]
    return loose[0] if len(loose) == 1 else None


def _num(v) -> float:
    return round(float(v or 0), 2)


def same_value(field_name: str, have, want) -> bool:
    """Is Apex's value already what we want? None = blank in Apex, which is
    NOT the same as $0 (Maud 2026-12-10: never put $0 in Net Pay Addition)."""
    if want is None:
        return have is None or str(have).strip() == ""
    if field_name == "Comments":
        return str(have or "").strip() == str(want).strip()
    if have is None or str(have).strip() == "":
        return abs(_num(want)) < CENT and field_name != "NetPayAddition"
    return abs(_num(have) - _num(want)) < CENT


def build(sheet: List[SheetRep], entries: List[dict]) -> Plan:
    """entries = the pay period's SalesPayrollEntries from GET payrolls/<id>."""
    plan = Plan()
    used = set()
    target_by_pp: Dict[int, Dict[str, object]] = {}
    for r in sheet:
        ca, bonus, npa = r.commission_adjustment, round(r.bonus, 2), round(r.npa, 2)
        if norm(r.name) in NEVER_PAY or APEX_NAME.get(norm(r.name)) in NEVER_PAY:
            plan.never_pay.append(r.name)
            continue
        if abs(ca) < CENT and abs(bonus) < CENT and abs(npa) < CENT:
            continue
        if ca < -CENT:
            plan.below_zero.append(r.name)
            continue
        e = match(r.name, entries)
        if e is None:
            plan.not_in_apex.append(r.name)
            continue
        pp = int(e["PayPeriodID"])
        used.add(pp)
        # Net Pay Addition only when there is one -- a $0 NPA stays BLANK in
        # Apex, never "$0.00" (Maud 2026-12-10)
        target = {"ManualCommissionAmount": ca, "CommissionBonus": bonus,
                  "NetPayAddition": npa if npa > CENT else None}
        if npa > CENT and not str(e.get("Comments") or "").strip():
            # a comment already in Apex (typed by Maud) is never overwritten
            target["Comments"] = r.npa_note.strip() or "."
        target_by_pp[pp] = target
        before = {k: e.get(k) for k in target}
        same = all(same_value(k, before[k], v) for k, v in target.items())
        if same:
            plan.already.append(r.name)
        else:
            plan.changes.append(Change(r.name, apex_full_name(e), pp, target, before))

    total = 0.0
    for e in entries:
        pp = int(e["PayPeriodID"])
        t = target_by_pp.get(pp)
        ca = _num(t["ManualCommissionAmount"]) if t else _num(e.get("ManualCommissionAmount"))
        bo = _num(t["CommissionBonus"]) if t else _num(e.get("CommissionBonus"))
        total += ca + bo
        if pp not in used and (abs(ca) > CENT or abs(bo) > CENT):
            plan.apex_only.append(apex_full_name(e))
    plan.expected_total = round(total, 2)
    return plan


# What Apex's own Save sends for one line (PayrollService.savePayrollEntry,
# read from Apex's page code 2026-12-03). Built from the line Apex just gave
# us, so every field we do not set goes back exactly as it was.
def entry_body(e: dict, target: Dict[str, object]) -> dict:
    x = dict(e)
    x.update(target)
    sal = None if x.get("Salary") == x.get("DefaultSalary") else x.get("Salary")
    cp = None if x.get("ContractorPayment") == x.get("DefaultContractorPayment") else x.get("ContractorPayment")
    keys = ["PayPeriodID", "IsPaidGuaranteed", "IsPaidCommission", "ExtraHoursWorked",
            "ManualCommissionAmount", "CommissionThreshold", "Bonus", "CommissionBonus",
            "VolumeBonus", "TravelAllowance", "CellAllowance", "Tip", "SickPay",
            "SplitTime", "ReportingTime", "MealPeriodPremiumTime", "HolidayPay",
            "Chargeback", "TrainingPayHours", "NetPayAddition", "NetPayDeduction",
            "Comments", "CommissionPieces"]
    body = {k: x.get(k) for k in keys}
    body["Salary"] = sal
    body["ContractorPayment"] = cp
    return body
