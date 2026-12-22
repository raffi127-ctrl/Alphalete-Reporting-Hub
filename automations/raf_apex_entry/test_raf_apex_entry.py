"""Admin / owner lines: exact match only, nothing overwritten, read-back check,
nothing saved until every account has been checked."""
from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from automations.raf_apex_entry import run as R


def E(first, last, pp, **k):
    return {"EmployeeFirstName": first, "EmployeeLastName": last, "PayPeriodID": pp, "Salary": 1100,
            "DefaultSalary": 1100, "NetPayAddition": None, "CommissionBonus": 0, "Comments": None,
            "RegularHours": 40, "GrossPay": 1100, **k}


def L(name, sets, section="office", account="admins", note="Test note"):
    return {"account": account, "section": section, "name": name, "set": sets, "note": note}


class Fake:
    def __init__(self, office, owner=(), locked=False, wipe=False):
        self.d = {"OfficeAdminPayrollEntries": office, "OwnerPayrollEntries": list(owner)}
        self.locked, self.wipe, self.saves = locked, wipe, []
        self.page = type("P", (), {"evaluate": staticmethod(lambda js: [])})()

    def period(self, corp, we): return {"PayrollID": 1, "Locked": self.locked}
    def payroll(self, pid): return json.loads(json.dumps(self.d))

    def save_entry(self, pid, body):
        self.saves.append(body)
        for s in self.d.values():
            for e in s:
                if e["PayPeriodID"] == body["PayPeriodID"]:
                    e.update({k: v for k, v in body.items() if k in e and k != "Salary"})
                    e["Salary"] = e["DefaultSalary"] if body["Salary"] is None else body["Salary"]
                    if self.wipe:
                        e["RegularHours"] = 0
        return True, "200"


def go(monkeypatch, fakes, lines, write=True):
    @contextlib.contextmanager
    def session(write=False, headless=True, log=print, key=""):
        yield fakes[key]
    monkeypatch.setattr(R.A, "session", session)
    rep = {"saved": 0, "conflicts": 0, "lines": []}
    R.work({"week_ending": "2026-01-04", "lines": lines}, write, True, rep)
    return rep


def test_owner_and_office_same_name_stay_apart(monkeypatch):
    f = Fake([E("Pat", "Doe", 1)], [E("Pat", "Doe", 2)])
    go(monkeypatch, {"admins": f}, [L("Pat Doe", {"NetPayAddition": 50.5}, "owner")])
    assert [b["PayPeriodID"] for b in f.saves] == [2]
    assert f.saves[0]["Comments"] == "Test note" and f.saves[0]["NetPayAddition"] == 50.5


def test_salary_change_and_dry_run(monkeypatch):
    line = [L("Pat Doe", {"Salary": 900, "NetPayAddition": 10})]
    f = Fake([E("Pat", "Doe", 1)])
    go(monkeypatch, {"admins": f}, line, write=False)
    assert not f.saves
    assert go(monkeypatch, {"admins": f}, line)["saved"] == 1
    assert f.saves[0]["Salary"] == 900
    go(monkeypatch, {"admins": f}, line)          # second run: already right
    assert len(f.saves) == 1


def test_problem_in_second_account_saves_nothing_in_first(monkeypatch):
    a, o = Fake([E("Pat", "Doe", 1)]), Fake([E("Sam", "Roe", 2, CommissionBonus=75)])
    with pytest.raises(R.Stop):
        go(monkeypatch, {"admins": a, "os": o},
           [L("Pat Doe", {"NetPayAddition": 5}), L("Sam Roe", {"CommissionBonus": 20}, account="os", note="")])
    assert not a.saves and not o.saves


@pytest.mark.parametrize("fake", [Fake([]), Fake([E("Pat", "Doe", 1), E("Pat", "Doe", 2)]),
                                  Fake([E("Pat", "Doe", 1)], locked=True),
                                  Fake([E("Pat", "Doe", 1, Comments="Other")])])
def test_unsure_means_stop(monkeypatch, fake):
    with pytest.raises(R.Stop):
        go(monkeypatch, {"admins": fake}, [L("Pat Doe", {"NetPayAddition": 5})])
    assert not fake.saves


def test_a_wiped_field_stops_the_run(monkeypatch):
    f = Fake([E("Pat", "Doe", 1), E("Sam", "Roe", 2)], wipe=True)
    with pytest.raises(R.Stop, match="RegularHours"):
        go(monkeypatch, {"admins": f}, [L("Pat Doe", {"NetPayAddition": 5}), L("Sam Roe", {"NetPayAddition": 5})])
    assert len(f.saves) == 1


def test_hand_run_only_on_lucy_4():
    cfg = Path(__file__).resolve().parents[1] / "day_orchestrator" / "schedule_config.json"
    job = json.loads(cfg.read_text(encoding="utf-8"))["reports"]["raf_apex_entry"]
    assert job["on_scheduler"] is False and job["machine"] == "Lucy 4" and job["base_args"] == []
