"""Raf Apex payroll: the rules (Final Pay - Clawback, Bonus apart, NPA + note,
never Amjad / Jay, clawback-only left out), name matching, and the lock --
only "save one line" may leave, never Submit Payroll."""
from __future__ import annotations

import json
from pathlib import Path

from automations.icd_alerts import apex_guard as G
from automations.raf_apex_payroll import plan as PL
from automations.raf_apex_payroll import sheet as S

ROOT = Path(__file__).resolve().parents[1]


def E(first, last, pp, ca=0, bonus=0, npa=None, comments=None, status="Active"):
    return {"EmployeeFirstName": first, "EmployeeLastName": last, "PayPeriodID": pp,
            "ManualCommissionAmount": ca, "CommissionBonus": bonus, "NetPayAddition": npa,
            "Comments": comments, "EmployeeStatusID": status, "Salary": 0, "DefaultSalary": 0}


def test_rules():
    reps = [PL.SheetRep("Algemar Kennel", 1000, 72.7),
            PL.SheetRep("Bill Hirwa", 792.45, clawback=-54),
            PL.SheetRep("Danneh Alpha", 93.2, npa=100, clawback=72, npa_note="From Willie"),
            PL.SheetRep("Amjad Malhas", 1000),
            PL.SheetRep("Jay Turnage", 917),
            PL.SheetRep("Samajai Hoy", 0, clawback=-15),
            PL.SheetRep("Mason Odonnell", 1264.2),
            PL.SheetRep("Bas El Hassan", 1000, 1539.56)]
    ents = [E("Algemar", "Kennel", 1), E("Bill", "Hirwa", 2), E("Danneh", "Alpha", 3),
            E("Amjad", "Malhas", 4), E("James", "Turnage", 5), E("Samajai", "Hoy", 6),
            E("Basil", "Elhassan", 7), E("Ana", "Griffin", 8, ca=50)]
    p = PL.build(reps, ents)
    t = {c.sheet_name: c.target for c in p.changes}
    assert t["Algemar Kennel"] == {"ManualCommissionAmount": 1000, "CommissionBonus": 72.7, "NetPayAddition": None}
    assert t["Bill Hirwa"]["ManualCommissionAmount"] == 738.45
    assert t["Danneh Alpha"] == {"ManualCommissionAmount": 21.2, "CommissionBonus": 0,
                                 "NetPayAddition": 100, "Comments": "From Willie"}
    assert t["Bas El Hassan"]["CommissionBonus"] == 1539.56
    assert p.never_pay == ["Amjad Malhas", "Jay Turnage"]
    assert p.below_zero == ["Samajai Hoy"]
    assert p.not_in_apex == ["Mason Odonnell"]
    assert p.apex_only == ["Ana Griffin"]
    assert "Amjad Malhas" not in t and "Jay Turnage" not in t
    assert p.expected_total == round(1072.7 + 738.45 + 21.2 + 2539.56 + 50, 2)


def test_already_right_is_not_saved_again():
    p = PL.build([PL.SheetRep("Hank Tran", 500)], [E("Hank", "Tran", 1, ca=500)])
    assert not p.changes and p.already == ["Hank Tran"]


def test_zero_npa_stays_blank_never_0():
    # Maud 2026-12-10: "We should never put $0 for Net Pay Addition"
    p = PL.build([PL.SheetRep("Hank Tran", 500)], [E("Hank", "Tran", 1, ca=500, npa=0)])
    assert p.changes and p.changes[0].target["NetPayAddition"] is None
    assert PL.entry_body(E("Hank", "Tran", 1, ca=500, npa=0), p.changes[0].target)["NetPayAddition"] is None
    p = PL.build([PL.SheetRep("Hank Tran", 500)], [E("Hank", "Tran", 1, ca=500, npa=None)])
    assert not p.changes


def test_npa_without_note_gets_a_dot():
    p = PL.build([PL.SheetRep("Hank Tran", 500, npa=20)], [E("Hank", "Tran", 1)])
    assert p.changes[0].target["Comments"] == "."


def test_comment_typed_in_apex_is_kept():
    p = PL.build([PL.SheetRep("Danneh Alpha", 21.2, npa=100, npa_note="from Willie")],
                 [E("Danneh", "Alpha", 3, ca=21.2, npa=100, comments="Road Trip")])
    assert not p.changes and p.already == ["Danneh Alpha"]


def test_match_prefers_exact_and_never_guesses():
    ents = [E("Maon", "Odonnell", 1), E("Mason", "Odonnell", 2)]
    assert PL.match("Mason Odonnell", ents)["PayPeriodID"] == 2
    two = [E("Alexis", "Justice", 1), E("Alexis", "Renteria", 2)]
    assert PL.match("Alexis Moore", two) is None
    assert PL.match("Cherish Mcgilvery", [E("Cherish", "McGilvery", 9)])["PayPeriodID"] == 9


def test_body_keeps_untouched_fields_and_resets_default_salary():
    e = dict(E("Hank", "Tran", 77, ca=1), Salary=5, DefaultSalary=5, TravelAllowance=12,
             CommissionPieces=[{"x": 1}])
    b = PL.entry_body(e, {"ManualCommissionAmount": 500.0})
    assert b["PayPeriodID"] == 77 and b["ManualCommissionAmount"] == 500.0
    assert b["TravelAllowance"] == 12 and b["CommissionPieces"] == [{"x": 1}]
    assert b["Salary"] is None
    assert "EmployeeFirstName" not in b


def test_sheet_parse_by_header():
    payout = [["Rep Name", "Team", "Final Pay", "Bonus", "NPA", "Clawback"],
              ["Danneh Alpha", "x", 93.2, "", 100, -72],
              ["TOTAL", "", 999, "", "", ""]]
    extra = [["Rep Name", "Type", "Amount", "Note"],
             ["Danneh Alpha", "NPA", 100, "From Willie Henderson"],
             ["Danneh Alpha", "Clawback", 72, "Jacket"]]
    (r,) = S.parse(payout, extra)
    assert (r.final_pay, r.npa, r.clawback, r.npa_note) == (93.2, 100, -72, "From Willie Henderson")


def test_lock_lets_only_one_line_saves_through():
    put = "https://apexapi.herbjoyent.com/payrolls/998497/entries/103996836"
    assert G.payroll_entry_write("PUT", put)
    assert G.payroll_entry_write("PUT", "https://apexapi.herbjoyent.com//payrolls/1/entries/2/")
    for m, u in [("PUT", "https://apexapi.herbjoyent.com/payrolls/998497/locked/true"),   # Submit
                 ("PUT", "https://apexapi.herbjoyent.com/payrolls/998497/memo"),
                 ("PUT", "https://apexapi.herbjoyent.com/payrolls/998497/pending/true"),
                 ("POST", put), ("DELETE", put),
                 ("PUT", "https://evil.example.com/payrolls/1/entries/2")]:
        assert not G.payroll_entry_write(m, u), (m, u)


def test_block_mode_still_stops_line_saves():
    class R:
        def __init__(self, m, u):
            self.request = type("Q", (), {"method": m, "url": u})()
            self.did = None
        def continue_(self): self.did = "continue"
        def abort(self, *_): self.did = "abort"
    put = "https://apexapi.herbjoyent.com/payrolls/1/entries/2"
    r = R("PUT", put); G.Guard("block").handle(r); assert r.did == "abort"
    r = R("PUT", put); G.Guard("payroll-entries").handle(r); assert r.did == "continue"
    r = R("PUT", "https://apexapi.herbjoyent.com/payrolls/1/locked/true")
    G.Guard("payroll-entries").handle(r); assert r.did == "abort"


def test_hand_run_only_never_scheduled():
    job = json.loads((ROOT / "day_orchestrator" / "schedule_config.json").read_text())["reports"]["raf_apex_payroll"]
    assert job["hand_run_only"] is True and job["on_scheduler"] is False
    assert job["cadence"]["weekdays"] == []
    assert job["machine"] == "Lucy 4"
    assert "--write" not in job["base_args"]   # plain rerun = dry run


def test_match_ignores_spacing_and_punctuation():
    ents = [E("Diego", "RobbinsReyes", 1), E("Ron`Nae", "Lavender", 2),
            E("Jeny", "Madrid", 3), E("Rayner", "Ramire", 4)]
    for name, pp in [("Diego Robbins-Reyes", 1), ("Ron'Nae Lavender", 2),
                     ("Jeny Madrid Pineda", 3), ("Rayner Ramirez Delgado", 4)]:
        assert PL.match(name, ents)["PayPeriodID"] == pp
