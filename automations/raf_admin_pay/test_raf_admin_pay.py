"""Raf admin pay: Carlos's Apex sign-in is never touched (Maud 2026-12-01: "make
sure Carlos Apex logins don't get kicked off"), logins swap back, TSV shape."""
from __future__ import annotations

import json
from pathlib import Path

from automations.raf_admin_pay import accounts as A
from automations.raf_admin_pay import pull as P

ROOT = Path(__file__).resolve().parents[1]


def test_use_account_restores_lucys_own_apex_paths():
    from automations.icd_alerts import apex_login as L
    from automations.icd_alerts import apex_signin as AS
    before = (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK)
    with A.use_account("admins") as p:
        assert L.CREDS_PATH == p["creds"] and "raf-apex-admins" in str(L.CREDS_PATH)
        assert AS.APEX_PROFILE_DIR == p["profile"]
    assert (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK) == before


def test_profiles_never_collide_with_carlos_apex():
    from automations.carlos_payroll_pull import run as CP
    from automations.apex_payroll import run as AP
    for key in A.ACCOUNTS:
        prof = str(A._paths(key)["profile"])
        assert prof != CP.CDP_PROFILE and prof != AP.CDP_PROFILE
        # Carlos's jobs pkill by these patterns -- ours must never match them
        assert "apex_cdp_profile" not in prof and "carlos" not in prof.lower()


def test_runs_off_lucy_2_where_carlos_session_lives():
    cfg = json.loads((ROOT / "day_orchestrator" / "schedule_config.json").read_text())
    job = cfg["reports"]["raf_admin_pay"]
    assert job["machine"] == "Lucy 4"                # Maud 2026-12-01; never Lucy 2
    assert job["cadence"]["weekdays"] == [3]          # Thursday


def test_no_authentication_is_ever_added():
    """Maud 2026-12-01: 'Do not add the authentication'. Password-only logins,
    and nothing here goes near Apex's 2-step setup or its auto-pressing sign-in."""
    import inspect
    from automations.raf_admin_pay import setup as S
    for mod in (A, P, S):
        src = inspect.getsource(mod)
        assert "apex_2fa_setup" not in src.replace("NOT touch", "")
        assert "L.sign_in(" not in src and "totp" not in src.lower()


def test_login_file_is_password_only(tmp_path, monkeypatch=None):
    old = A.CONF
    A.CONF = tmp_path
    try:
        A.save_login("os", "u", "p")
        assert A.load_login("os") == {"username": "u", "password": "p"}
        assert A.load_login("admins") == {}
    finally:
        A.CONF = old


def test_tsv_shape_matches_builder():
    d = {"acct": "Alphalete Marketing Inc. (OS)",
         "per": [["2026-11-09", "2026-11-15", True, 100, 0, 100, 1],
                 ["2026-11-16", "2026-11-22", False, 0, 0, 0, 0]],
         "rows": [["2026-11-15", "Ian", "Rodriguez"] + [""] * 2 + [100, None, None, 50]
                  + [None] * 10 + [100, 0, 0, "a\tb", "Active", 7]]}
    assert P.latest_complete(d) == "2026-11-15"
    t = P.to_tsv(d)
    lines = t.splitlines()
    assert lines[0] == "#ACCT\tAlphalete Marketing Inc. (OS)"
    assert lines[2].split("\t")[2] == "true"
    hdr = [l for l in lines if l.startswith("#HDR")][0].split("\t")[1:]
    row = lines[-1].split("\t")
    assert len(row) == len(hdr) and row[hdr.index("Comments")] == "a b"


def test_newest_finished_week_with_pay_not_complete_flag():
    """Maud 2026-12-03: WE 11/29 belongs on Thursday's sheet even though Apex
    has not marked it Complete; the running week (pre-filled) stays out."""
    d = {"per": [["2026-11-17", "2026-11-23", True, 1, 0, 1, 1],
                 ["2026-11-24", "2026-11-30", False, 1, 0, 1, 1],
                 ["2026-12-01", "2026-12-07", False, 1, 0, 1, 1]],
         "rows": [["2026-11-23", "A", "B"], ["2026-11-30", "A", "B"], ["2026-12-07", "A", "B"]]}
    assert P.latest_complete(d) == "2026-11-23"
    assert P.latest_paid(d, "2026-12-03") == "2026-11-30"
    assert P.latest_paid(d) == "2026-12-07"


def test_loan_paybacks_are_added_back_not_counted_as_pay_cuts():
    """Maud 2026-12-07: loan repayments are not pay cuts. Taken from Apex's NPD
    first, else Salary goes back -- never above the nearest normal weeks."""
    import datetime as dt
    from automations.raf_admin_pay import extras as X
    vals = [["Pat ($200 per week)", "", "$900", "$400", "$500"],
            ["Loan", "11/1/26", "$900"],
            ["NPD", "11/13/26", "", "$200.00"],     # -> WE 11/8, Apex NPD
            ["NPD", "11/20/26", "", "$200.00"],     # -> WE 11/15, salary cut
            ["Zelle", "11/20/26", "", "$50.00"],    # not out of a paycheck
            [],
            ["Sam ($100 per week)", "", "$1", "$1", "$0"],
            ["NPD", "11/20/26", "", "$100.00"]]
    pb = X.loan_paybacks(vals, {"Pat": "Pat Lee"})
    assert pb == [("Pat Lee", dt.date(2026, 11, 8), 200.0), ("Pat Lee", dt.date(2026, 11, 15), 200.0)]
    W = lambda m, d: dt.date(2026, m, d)  # noqa: E731
    line = lambda we, sal, ded=0: {"we": we, "acct": "A", "name": "Pat Lee", "salary": sal,  # noqa: E731
                                   "bonus": 0, "gross": sal, "add": 0, "ded": ded}
    data = [line(W(11, 1), 1200), line(W(11, 8), 1200, 200), line(W(11, 15), 1000), line(W(11, 22), 1200)]
    out = {d["we"]: d["net"] for d in X.make_adjust({}, pb, log=lambda m: None)(data)}
    assert out == {W(11, 1): 1200, W(11, 8): 1200, W(11, 15): 1200, W(11, 22): 1200}
    data = [line(W(11, 1), 1000), line(W(11, 15), 1000), line(W(11, 22), 1000)]   # pay was NOT cut
    assert X.make_adjust({}, pb, log=lambda m: None)(data)[1]["net"] == 1000


def test_fix_sheet_people_and_fixed_pay():
    import datetime as dt
    from automations.raf_admin_pay import extras as X
    d = [{"we": dt.date(2026, 7, 12), "acct": "A", "name": "Pat Lee", "salary": 1500, "bonus": 0,
          "gross": 1500, "add": 9171.21, "ded": 0}]
    fx = {"fixes": [{"name": "Pat Lee", "we": "2026-07-12", "set": {"add": 1071.21}}]}
    assert round(X.make_adjust(fx, [], log=lambda m: None)(d)[0]["net"], 2) == 2571.21
    vals = [["", "", "", "", "", "", "WE 12/28", "", "", "WE 1/4", ""], ["hdr"],
            ["", "Y", "Robin", "", "", "OM", "", "$450.00", "", "", "$500.00"]]
    rows = X.sheet_people_rows(vals, {"first_year": 2025, "tab": "T", "people": {"Robin": "Robin"}})
    assert [r[:2] + r[4:5] for r in rows] == [["2025-12-28", "Robin", 450.0], ["2026-01-04", "Robin", 500.0]]
    fp = X.fixed_pay_rows({"name": "Pat Lee", "from": "2026-11-15", "amount": 800}, dt.date(2026, 11, 30))
    assert [r[0] for r in fp] == ["2026-11-15", "2026-11-22", "2026-11-29"]
    assert X.week_of_payday(dt.date(2026, 12, 4)) == dt.date(2026, 11, 29)


def test_bonuses_tab_keeps_typed_row_and_pulls_apex_fields(tmp_path):
    import datetime as dt
    from openpyxl import Workbook
    from automations.raf_admin_pay import build as B
    W = lambda m, d: dt.date(2026, m, d)  # noqa: E731
    cfg = {"since": "2026-11-01", "people": [{"name": "Pat Lee", "from": "manual"},
                                             {"name": "Sam Roe", "from": "bonus"},
                                             {"name": "Kim Fox", "from": "add"}]}
    data = [{"we": W(11, 8), "name": "Sam Roe", "bonus": 300, "add": 99},
            {"we": W(11, 8), "name": "Kim Fox", "bonus": 0, "add": 150},
            {"we": W(11, 15), "name": "Kim Fox", "bonus": 0, "add": 50}]
    wb = Workbook()
    wb.create_sheet("x"); wb.create_sheet("y")
    manual = {"Pat Lee": {W(11, 8): 250.0, W(11, 29): 75.0}}       # 11/29 typed ahead of Apex
    amt = B.bonus_tab(wb, data, cfg, manual, W(11, 15))
    assert amt["Sam Roe"] == {W(11, 8): 300} and amt["Kim Fox"] == {W(11, 8): 150, W(11, 15): 50}
    bt = wb["Bonuses"]                       # newest week high -> low, ties by YTD
    assert [bt.cell(r, 1).value for r in range(5, 8)] == ["Kim Fox", "Pat Lee", "Sam Roe"]
    p = tmp_path / "b.xlsx"
    wb.save(p)
    assert B.read_manual(p.read_bytes(), cfg) == manual              # round trip keeps typed amounts


def test_bonus_push_shifts_a_week_and_only_writes_differences():
    import datetime as dt
    from automations.raf_admin_pay import bonus_push as BP
    cfg = {"name": "Pat Lee", "base": 1000, "weeks_back": 3,
           "ars": {"sheet": "A", "tab": "ARS", "row": "Pat", "first_year": 2026},
           "hidalgo": {"sheet": "H", "tab": "Hid", "header": "Fixed Expenses", "row": "Bonus (Pat)"}}
    ars = [["", "", "", "WE 11/22", "", "", "WE 11/29", "", "", "WE 12/6", "", ""],
           ["", "", "", "Brought In", "Got Paid", "P/L", "Brought In", "Got Paid", "P/L", "Brought In", "Got Paid", "P/L"],
           ["", "", "Pat", "", "$1,500.00", "", "", "$1,000.00", "", "", "$1,000.00", ""]]
    hid = [["Fixed Expenses", " WE 12.6 ", " WE 11.29 ", " WE 11.22 "],
           ["Bonus (Pat)", " $ -   ", " $ -   ", " $ (500.00)"]]
    bonus = {dt.date(2026, 11, 15): 500, dt.date(2026, 11, 22): 200}   # Apex weeks
    todo = BP.plan(cfg, bonus, dt.date(2026, 11, 29), ars, hid)
    got = {(t[0], t[2]): t[4] for t in todo}
    # Apex 11/22 -> sheets' WE 11/29; Apex 11/29 (no bonus) -> WE 12/6 stays 1000 / 0
    assert got == {("A", "H3"): 1200.0, ("H", "C2"): -200.0}


def test_monthly_bonus_goes_on_first_week_of_month():
    import datetime as dt
    from automations.raf_admin_pay import extras as X
    vals = [["Years", "Months", "Amounts"], ["2026", "December", ""], ["", "November"],
            ["", "July", "$1,060.49"], ["", "June", "$0.00"], ["2025", "March", "$1,462.76"]]
    assert X.monthly_bonus(vals) == {dt.date(2026, 7, 5): 1060.49, dt.date(2025, 3, 2): 1462.76}


def test_bonus_paid_outside_apex_is_added_once():
    import datetime as dt
    from automations.raf_admin_pay import extras as X
    W = dt.date(2026, 12, 6)
    d = [{"we": W, "acct": a, "name": "Pat Lee", "salary": 600, "bonus": 0, "gross": 600, "add": 0, "ded": 0}
         for a in ("A", "B")]
    fx = {"fixes": [{"name": "Pat Lee", "we": "2026-12-06", "add_to": {"bonus": 1000, "gross": 1000}}]}
    out = X.make_adjust(fx, [], log=lambda m: None)(d)
    assert sum(x["bonus"] for x in out) == 1000 and sum(x["net"] for x in out) == 2200


def test_owner_draw_is_read_from_the_apex_note():
    from automations.raf_admin_pay.build import owner_draw as od
    assert od("$4,000 Owner's Draw, $1,740 Road Trip, $1,750 Office Material", 7490) == 4000
    assert od("$252.63 Road Trip, $5,000 Owner's Draw", 5252.63) == 5000      # draw listed last
    assert od("2,000 Owners Draw, $1,824 Road Trip", 3824) == 2000
    assert od("$2,000 nOwner's Draw, $50 Upset Customer", 2050) == 2000        # Apex typo
    assert od("$1,300 Owner\u2019s Pay, $265.99 Road Trip", 1565.99) == 1300
    assert od("Owners' Draw", 1993) == 1993                                    # no amount = all of it
    assert od("$100 for a customer, $1,000 for a Road Trip", 1100) == 0
    assert od("", 0) == 0
    assert od("", 500) is None                                                 # can't tell -> flagged
    assert od("Owner's Draw, $100 Road Trip", 600) is None
    assert od("$5,000 Owner's Draw", 500) is None


def test_owner_pay_counts_salary_plus_draw_only(tmp_path):
    import datetime as dt
    from openpyxl import load_workbook
    from automations.raf_admin_pay import build as B
    hdr = ["End", "First", "Last", "Department", "Salary", "GrossPay", "NetPayAddition",
           "Comments", "EmployeeStatusID"]
    rows = [["2026-12-06", "Pat", "Lee", "Owner", "1000", "1000", "900", "$600 Owner's Draw, $300 Road Trip", "Active"],
            ["2026-11-29", "Pat", "Lee", "Owner", "0", "0", "80", "Team Night", "Active"],      # payback only
            ["2026-12-06", "Sam", "Roe", "Office Admin", "500", "500", "90", "$90 Road Trip", "Active"]]
    f = tmp_path / "a.tsv"
    f.write_text("\n".join(["#ACCT\tTest", "#HDR\t" + "\t".join(hdr), "#ROWS"] + ["\t".join(r) for r in rows]),
                 encoding="utf-8")
    out = tmp_path / "o.xlsx"
    B.build([f], out, dt.date(2026, 12, 6), dt.date(2026, 12, 11), log=lambda *_: None)
    ws = load_workbook(out)["Admin Pay by Week"]
    got = {(r[2], r[0].date().isoformat()): (r[5], r[6]) for r in ws.iter_rows(min_row=2, values_only=True) if r[2]}
    assert got == {("Pat Lee (Owner)", "2026-12-06"): (1000, 600), ("Sam Roe", "2026-12-06"): (500, 90)}
