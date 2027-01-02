"""New starts -> Apex on the office's own computer: the job, end to end.

Nothing here touches Apex, Blue Ink or ApplicantStream. What it tests is the
part that decides who goes onto a payroll record and what gets told back to the
relay -- which is where a mistake would be expensive and silent.

Four things it refuses to let through:

  * a board that could not be read reported as "nobody started";
  * somebody filled from a packet with holes in it;
  * a Social reaching the relay, which is a Google Sheet;
  * a dry run asking Blue Ink for a Social at all.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from automations.apex_new_starts import blueink_data as BID
from automations.apex_new_starts import eco_run
from automations.icd_onboarding import board as B
from automations.apex_new_starts.ssn_prompt import Secret

MONDAY = dt.date(2026, 11, 2)
NUMBER = "123-45-6789"


def _rows(*names):
    return [{"first_name": n.split()[0], "last_name": " ".join(n.split()[1:]),
             "email": "%s@example.com" % n.split()[0].lower(), "phone": "5550100001",
             "stage": "Showed up (first day of training)"} for n in names]


def _hire(name, *, packet=True, full=True, ssn=False):
    h = BID.NewHire(name=name, missing_packet=not packet)
    if packet:
        h.values = {"first": name.split()[0], "last": " ".join(name.split()[1:]),
                    "email": "%s@example.com" % name.split()[0].lower()}
        if full:
            h.values.update({"dob": "1/30/1990", "address1": "1 A St",
                             "city": "Dallas", "state": "TX", "zip": "75226"})
        h.has_ssn = True
        if ssn:
            h.ssn = Secret(NUMBER)
    return h


# ------------------------------------------------------ a week nobody can read

def test_an_unreadable_board_is_an_error_not_an_empty_week(monkeypatch):
    """"0 new starts" here would quietly leave real people off payroll."""
    monkeypatch.setattr(eco_run, "_board_rows",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("relay said no")))
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           log=lambda *a: None)
    assert res["status"] == "error"
    assert "onboarding board" in res["error"] and "relay said no" in res["error"]


def test_no_appstream_is_opened_for_the_week(monkeypatch):
    """Megan, 2026-12-10: "use the OBCL". The calendar walk lost its page at
    the first click six runs running on Raf's box; the board already says who
    turned up. Nothing here may reach for ApplicantStream again."""
    from automations.icd_onboarding import sessions as SES
    monkeypatch.setattr(SES, "appstream_anywhere", lambda *a, **k: pytest.fail(
        "the Apex job opened ApplicantStream"))
    _patch(monkeypatch, rows=[], hires={})
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           log=lambda *a: None)
    assert res["status"] == "none"


# ------------------------------------------------- who the board sends to Apex

def _board(first, last, showed="11/02/2026", removed="", why=""):
    return {"Name": first, "Last Name": last,
            "Email": "%s@example.com" % first.lower(),
            "Phone": "(555) 010-0001", B.SHOWED_UP: showed,
            B.TERMINATED_AT: removed, B.REMOVED_WHY: why}


def test_only_people_who_turned_up_go():
    """SHOWING UP IS WHAT DECIDES -- supersedes "only those NOT removed"
    (2026-11-11). Megan, 2026-12-16: "anyone who showed up to day 1 (marked
    yes in appstream) should be added", and 2026-12-12: "they could have got
    it terminated day 3 and they would still need paid for day 1 and 2".
    """
    rows = [_board("Ada", "Fournier"),
            _board("Bruno", "Castell", showed=""),
            _board("Cora", "Nilsen", showed=B.NO_SHOW),
            _board("Dev", "Rao", removed="11/03/2026", why="Quit")]
    got = eco_run.from_the_board(rows, log=lambda *a: None)
    assert [(r["first_name"], r["last_name"]) for r in got] == [
        ("Ada", "Fournier"), ("Dev", "Rao")], (
        "Dev turned up and quit after -- the day worked is still payable")


def test_a_board_row_comes_out_the_way_the_calendar_gave_it():
    """Plus the two days the row itself carries (2026-12-28): `started` is
    the person's own start day, blank here because this fixture has no
    Start cell, and `showed_up_on` is the day they were ticked in. The
    hire date still falls back to the week's Monday without a Start."""
    [r] = eco_run.from_the_board([_board("Ada", "Fournier")],
                                 log=lambda *a: None)
    assert r == {"first_name": "Ada", "last_name": "Fournier",
                 "email": "ada@example.com", "phone": "5550100001",
                 "started": None, "showed_up_on": dt.date(2026, 11, 2)}
    [p] = eco_run.starters([r], day=MONDAY)
    assert p.name == "Ada Fournier" and p.hire_date == MONDAY


def test_somebody_on_the_board_twice_goes_once():
    got = eco_run.from_the_board([_board("Ada", "Fournier"),
                                  _board("Ada", "Fournier", showed="11/04/2026")],
                                 log=lambda *a: None)
    assert len(got) == 1


def test_the_counts_are_said_out_loud():
    said = []
    eco_run.from_the_board([_board("Ada", "Fournier"),
                            _board("Bruno", "Castell", showed=""),
                            _board("Cora", "Nilsen", showed=B.NO_SHOW,
                                   removed="x")], log=said.append)
    # Cora never turned up, so her termination is just how that was written
    # down -- counted as the removal it is, not as somebody who worked.
    assert any("1 turned up" in l and "1 removed" in l and "1 not marked yet"
               in l for l in said), said


def test_a_genuinely_empty_week_says_none(monkeypatch):
    _patch(monkeypatch, rows=[], hires={})
    res = eco_run.run_week(MONDAY, office_appstream="11280", log=lambda *a: None)
    assert res["status"] == "none" and res["counted"] == 0


# ---------------------------------------------------------- who is held back

def test_no_blue_ink_packet_is_named_not_skipped(monkeypatch):
    _patch(monkeypatch, rows=_rows("Ada Fournier", "Bruno Castell"),
           hires={"Ada Fournier": _hire("Ada Fournier"),
                  "Bruno Castell": _hire("Bruno Castell", packet=False)})
    res = eco_run.run_week(MONDAY, office_appstream="11280", log=lambda *a: None)
    assert res["added"] == ["Ada Fournier"]
    held = {b["name"]: b["why"] for b in res["needs_hand"]}
    assert "Bruno Castell" in held
    assert "by hand" in held["Bruno Castell"]


def test_a_packet_with_holes_holds_the_person_back(monkeypatch):
    """Nothing is invented: a missing date of birth is reported, never filled
    with a placeholder that lands on somebody's payroll record."""
    _patch(monkeypatch, rows=_rows("Cora Nilsen"),
           hires={"Cora Nilsen": _hire("Cora Nilsen", full=False)})
    res = eco_run.run_week(MONDAY, office_appstream="11280", log=lambda *a: None)
    assert res["added"] == []
    assert "missing" in res["needs_hand"][0]["why"]


# ------------------------------------------------------------- the Social

def test_a_dry_run_never_even_asks_for_a_social(monkeypatch):
    asked = {}

    def fake_for_people(people, *a, **kw):
        asked["keep_ssn"] = kw.get("keep_ssn")
        return {p.name: _hire(p.name) for p in people}

    _patch(monkeypatch, rows=_rows("Ada Fournier"), hires=None,
           for_people=fake_for_people)
    eco_run.run_week(MONDAY, office_appstream="11280", live=False,
                     log=lambda *a: None)
    assert asked["keep_ssn"] is False


def test_a_live_run_asks_for_one(monkeypatch):
    asked = {}

    def fake_for_people(people, *a, **kw):
        asked["keep_ssn"] = kw.get("keep_ssn")
        return {p.name: _hire(p.name, ssn=True) for p in people}

    _patch(monkeypatch, rows=_rows("Ada Fournier"), hires=None,
           for_people=fake_for_people)
    eco_run.run_week(MONDAY, office_appstream="11280", live=True,
                     log=lambda *a: None)
    assert asked["keep_ssn"] is True


def test_the_result_that_goes_to_the_relay_carries_no_social(monkeypatch):
    """The relay is a Google Sheet. json.dumps must not only omit the number --
    it must be unable to carry one."""
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True)})
    res = eco_run.run_week(MONDAY, office_appstream="11280", live=False,
                           log=lambda *a: None)
    blob = json.dumps(res)                      # would raise on a Secret
    assert NUMBER not in blob and "ssn" not in blob.lower()


def _armed(monkeypatch, *, added=(), blocked=()):
    """Open the save gate and stand in for the driven engine.

    The gate is the real behaviour -- a live run refuses until somebody has
    watched one record save. These tests are about what happens AFTER that, so
    they arm it deliberately and never touch Apex.
    """
    monkeypatch.setenv("APEX_FILL_PROVEN", "1")
    monkeypatch.setattr(eco_run, "_genders_for",
                        lambda people, log=print: {})

    class _S:
        page = object()
        def require_login(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr(eco_run.apex, "ApexSession", lambda *a, **k: _S())
    monkeypatch.setattr(eco_run, "fill_week",
                        lambda page, ready, hires, week, genders=None, log=print, create_new=():
                        {"added": list(added), "blocked": [dict(b) for b in blocked]})


def test_one_person_apex_refuses_does_not_stop_the_rest(monkeypatch):
    _patch(monkeypatch, rows=_rows("Ada Fournier", "Dev Rao"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True),
                  "Dev Rao": _hire("Dev Rao", ssn=True)})

    _armed(monkeypatch, added=["Dev Rao"],
           blocked=[{"name": "Ada Fournier", "why": "employment: Apex refused it"}])
    res = eco_run.run_week(MONDAY, office_appstream="11280", live=True,
                           log=lambda *a: None)
    assert res["added"] == ["Dev Rao"]
    held = {b["name"]: b["why"] for b in res["needs_hand"]}
    assert "Ada Fournier" in held


# --------------------------------------------------------------- the week

def test_any_day_in_the_week_runs_that_week(monkeypatch):
    seen = {}

    def fake_board(office_key, monday, log=print):
        seen["monday"] = monday
        return []

    monkeypatch.setattr(eco_run, "_board_rows", fake_board)
    eco_run.run_week(dt.date(2026, 11, 6), office_appstream="11280",
                     office_key="raf", log=lambda *a: None)
    assert seen["monday"] == MONDAY


def test_the_training_date_becomes_the_start_date():
    people = eco_run.starters(_rows("Ada Fournier"), day=MONDAY)
    assert people[0].hire_date == MONDAY


# ------------------------------------------------- the office decides, not the job

def test_the_appstream_id_comes_from_our_table_not_the_job():
    """Whose applicants get read is not something the caller gets to say."""
    from automations.icd_alerts import office_jobs as OJ
    assert OJ._appstream_id("raf") == "11280"
    with pytest.raises(RuntimeError, match="no ApplicantStream id"):
        OJ._appstream_id("not-an-office")


def test_the_sweep_knows_the_kind():
    from automations.icd_alerts import office_jobs as OJ
    import inspect
    assert "apex_week" in inspect.getsource(OJ.work)


# ------------------------------------------------------------------ helpers

def _patch(monkeypatch, *, rows, hires, for_people=None, removed=(),
           genders=None):
    # THE BOARD, as the relay would hand it over: everybody in `rows` turned up,
    # and anybody whose folded name is in `removed` was taken off. The board
    # read is a GOOGLE SHEETS (or relay) call -- unpatched, every one of these
    # tests opened Raf's live onboarding board (noticed 2026-11-11).
    gone = set(removed)
    # `removed` MEANS NEVER TURNED UP, since 2026-12-16: a termination alone
    # no longer keeps anybody out -- somebody who worked day one is payroll
    # however short their stay -- so a fixture that only terminated them was
    # no longer testing anything.
    board = [{"Name": r["first_name"], "Last Name": r["last_name"],
              "Email": r.get("email", ""), "Phone": r.get("phone", ""),
              B.SHOWED_UP: (B.NO_SHOW if B._fold(
                  "%s %s" % (r["first_name"], r["last_name"])) in gone
                  else "11/02/2026"),
              B.TERMINATED_AT: ("11/03/2026" if B._fold(
                  "%s %s" % (r["first_name"], r["last_name"])) in gone
                  else "")}
             for r in rows]
    monkeypatch.setattr(eco_run, "_board_rows",
                        lambda office_key, monday, log=print: list(board))
    monkeypatch.setattr(BID, "for_people",
                        for_people or (lambda people, *a, **k: dict(hires or {})))
    monkeypatch.setattr(eco_run, "fill_one", lambda *a, **k: None)
    # The GENDER read is a Sheets call too, and it is read before the plan now
    # -- Apex refuses the profile tab without one. These people have one
    # unless a test says otherwise, because that is the ordinary case; the
    # test for a blank gender passes genders={}.
    if genders is None:
        genders = {("%s %s" % (r.get("first_name", ""),
                               r.get("last_name", ""))).strip(): "Female"
                   for r in rows}
    monkeypatch.setattr(eco_run, "_genders_for",
                        lambda people, log=print: dict(genders))


# ------------------------------------- the control map, read off the real form

def test_the_two_controls_nothing_may_write_are_named():
    """$ctrl.sendUserPassword emails a real person; Salary sits under Rate of
    Pay and is the wrong box for $10/hr. Named so they can be excluded
    outright, not just avoided by a label match."""
    assert "$ctrl.sendUserPassword" in eco_run.NEVER
    assert "$ctrl.employmentRecord.Salary" in eco_run.NEVER
    for model in eco_run.NEVER:
        assert model not in eco_run.BY_MODEL.values()
        assert model not in eco_run.BY_WIDGET_ID.values()


def test_every_dropdown_is_treated_as_an_id_not_a_label():
    """A dropdown's model carries the chosen ID. Typing a label into it puts a
    word where an id belongs -- the page looks right and the save is wrong.
    Each one lives in BY_WIDGET_ID, never in BY_MODEL."""
    for key, model in eco_run.BY_WIDGET_ID.items():
        assert key not in eco_run.BY_MODEL, "%s is a widget, not a text box" % key
    for model in eco_run.BY_MODEL.values():
        assert not model.endswith("ID"), (
            "%s carries an id — it belongs in BY_WIDGET_ID" % model)


def test_the_sales_rep_role_is_the_radio_value_we_read():
    assert (eco_run.ROLE_MODEL, eco_run.ROLE_VALUE) == ("$ctrl.roleID", "11")


def test_filling_needs_the_page_rather_than_guessing_at_one():
    """Filling itself is proven (live, 2026-11-08 — every validation error
    cleared). What is still unproven is SAVING, which has its own test."""
    with pytest.raises(RuntimeError, match="needs the Apex page"):
        eco_run.fill_one(eco_run.Starter(name="Test Person"), {}, None,
                         log=lambda *a: None)


# ------------------------------------- the fill, against the proven mechanism

def test_the_password_reset_is_set_deliberately_and_set_OFF():
    """It DEFAULTS TO TICKED on a fresh form (read live 2026-11-08), so saving
    would email a brand new rep a password reset. Leaving it as found is a
    decision too — this one is made on purpose."""
    spec = eco_run.fill_spec(eco_run.Starter(name="Ada Fournier"), {"first": "Ada"})
    assert spec["email_password_reset"] is False


def test_dropdowns_go_in_as_dropdowns_and_text_as_text():
    spec = eco_run.fill_spec(
        eco_run.Starter(name="Ada Fournier", hire_date=MONDAY),
        {"first": "Ada", "last": "Fournier", "position": "Sales Rep",
         "pay_state": "Texas", "rate": "10.00"})
    assert spec["text"]["$ctrl.user.FirstName"] == "Ada"
    assert spec["drops"]["JobTitleID"] == "Sales Rep"
    assert spec["drops"]["stateWorkingIn"] == "Texas"
    assert spec["rate"] == "10.00", "the numeric box, not a dropdown"
    assert spec["hire_date"] == "2026-11-02"
    assert spec["role_value"] == "11"


def test_salary_is_never_in_what_gets_filled():
    spec = eco_run.fill_spec(eco_run.Starter(name="Ada Fournier"),
                             {"first": "Ada", "rate": "10.00", "salary": "99999"})
    assert "salary" not in str(spec).lower() or "99999" not in str(spec)


def test_a_box_that_did_not_take_its_value_raises(monkeypatch):
    """The READ-BACK is the judge now. Apex's own validation stopped being
    one when the create form was rewritten: it leaves "User Name is
    required." on screen over a filled box, and that refused four correct
    fills in a row (Luis Frias, 2026-11-24)."""
    class Page:
        def evaluate(self, js, spec):
            return {"done": [], "missed": [], "errors": [],
                    "readback": {"$ctrl.user.FirstName": ""},
                    "salaryTouched": False, "passwordResetTicked": False}
    with pytest.raises(RuntimeError, match="did not take"):
        eco_run.fill_one(eco_run.Starter(name="Ada Fournier"),
                         {"first": "Ada"}, None,
                         log=lambda *a: None, page=Page())


def test_a_stale_message_over_a_filled_box_does_not_raise():
    said = []

    class Page:
        def evaluate(self, js, spec):
            return {"done": ["FirstName"], "missed": [],
                    "errors": ["User Name is required."],
                    "readback": {"$ctrl.user.FirstName": "Ada"},
                    "salaryTouched": False, "passwordResetTicked": False}
    got = eco_run.fill_one(eco_run.Starter(name="Ada Fournier"),
                           {"first": "Ada"}, None,
                           log=said.append, page=Page())
    assert got["done"] == ["FirstName"]
    assert any("every value IS in" in s for s in said), said


def test_writing_salary_stops_everything(monkeypatch):
    class Page:
        def evaluate(self, js, spec):
            return {"done": [], "missed": [], "errors": [],
                    "salaryTouched": True, "passwordResetTicked": False}
    with pytest.raises(RuntimeError, match="wrong box"):
        eco_run.fill_one(eco_run.Starter(name="Ada Fournier"), {}, None,
                         log=lambda *a: None, page=Page())


def test_a_clean_fill_does_not_save_by_default():
    class Page:
        def evaluate(self, js, spec):
            return {"done": ["FirstName", "JobTitle=Sales Rep"], "missed": [],
                    "errors": [], "salaryTouched": False, "passwordResetTicked": False}
    got = eco_run.fill_one(eco_run.Starter(name="Ada Fournier"), {}, None,
                           log=lambda *a: None, page=Page())
    assert got["errors"] == []


def test_saving_goes_through_save_tab_and_nothing_else(monkeypatch):
    """The APEX_FILL_PROVEN gate is cleared (Megan, 2026-11-24: "clear the
    gate") -- it asked for one watched save and got one. What replaces it is
    not nothing: `save_tab` is the only way a Save is pressed, and it refuses
    an incomplete tab, a wrong value, or a form Angular still calls invalid,
    and proves the save by watching for the POST."""
    pressed = []

    class Page:
        def evaluate(self, js, spec=None):
            return {"done": ["FirstName"], "missed": [], "errors": [],
                    "readback": {"$ctrl.user.FirstName": "Ada"},
                    "salaryTouched": False, "passwordResetTicked": False}

    from automations.apex_new_starts import drive
    monkeypatch.setattr(drive, "save_tab",
                        lambda *a, **k: pressed.append(a) or True)
    got = eco_run.fill_one(eco_run.Starter(name="Ada Fournier"),
                           {"first": "Ada"}, None,
                           log=lambda *a: None, page=Page(), save=True)
    assert got["saved"] is True
    assert len(pressed) == 1


def test_a_save_that_does_not_go_through_is_not_reported_as_one(monkeypatch):
    class Page:
        def evaluate(self, js, spec=None):
            return {"done": ["FirstName"], "missed": [], "errors": [],
                    "readback": {"$ctrl.user.FirstName": "Ada"},
                    "salaryTouched": False, "passwordResetTicked": False}

    from automations.apex_new_starts import drive
    monkeypatch.setattr(drive, "save_tab", lambda *a, **k: False)
    with pytest.raises(RuntimeError, match="would not save"):
        eco_run.fill_one(eco_run.Starter(name="Ada Fournier"),
                         {"first": "Ada"}, None,
                         log=lambda *a: None, page=Page(), save=True)


def test_save_is_still_off_by_default(monkeypatch):
    """Clearing the gate did not arm anything. `save` stays False unless a
    caller asks, and the supervised run never asks."""
    import inspect
    sig = inspect.signature(eco_run.fill_one)
    assert sig.parameters["save"].default is False
    from automations.apex_new_starts import supervised as SUP
    assert "save=False" in inspect.getsource(SUP)


# ------------------------------------------- only where it has been switched on

def test_apex_is_off_for_every_office_except_rafs():
    """Megan, 2026-11-08: "we should only test on Raf's". This job creates
    payroll records, so off is the default and switching an office on is a
    deliberate edit."""
    from automations.office_admin import config as OC
    on = {k: o.apex_mode for k, o in OC.OFFICES.items() if o.apex_mode != "off"}
    assert set(on) == {"raf"}, "only Raf's office may run this yet, got %r" % on
    # Live since 2026-12-10 (Megan: "Raf's -> live"), after the watched save
    # of 11/24. Still Raf ONLY -- the line above is what keeps it that way.
    assert on["raf"] in ("dry", "live"), "got %r" % on["raf"]


def test_an_office_that_is_off_refuses_the_job_rather_than_running_it():
    from automations.icd_alerts import office_jobs as OJ
    res = OJ.work({"kind": "apex_week", "mode": "dry",
                   "payload": {"week_start": "2026-11-02"}},
                  "omar", log=lambda *a: None)
    assert res["status"] == "error"
    assert "not switched on" in res["error"]


# ------------------------- the agent starts the job detached; it answers itself

def _spawn(monkeypatch, tmp_path=None, busy=None, fail=False):
    """Stand in for starting the detached eco_run: record its command line
    and how it was started. The board lock, the agent's state file and the
    Apex log are stood in for too, so nothing here reads or writes this Mac's
    real ones. `busy` means an earlier Apex press is still typing (its pid is
    this test's own, so it is alive); a busy BOARD is stood in for regardless,
    and must make no difference."""
    import pathlib
    import subprocess
    import tempfile
    from automations.icd_alerts import office_jobs as OJ
    from automations.icd_onboarding import eco_job as EJ
    from automations.icd_onboarding import office_steps as OS
    monkeypatch.setattr(OS, "uses_blueink", lambda key: True)
    import os
    import time
    seen = {"lock": [], "state": {}}
    if busy:
        seen["state"]["apex_run"] = {"pid": os.getpid(), "jid": "j0",
                                     "at": time.time() - 60}
    monkeypatch.setattr(EJ, "board_lock_held", lambda *a, **k: True)
    monkeypatch.setattr(EJ, "lock_owner", lambda: "the resume push")
    monkeypatch.setattr(EJ, "take_board_lock",
                        lambda owner="", pid=None:
                        seen["lock"].append(("take", owner, pid)))
    monkeypatch.setattr(EJ, "drop_board_lock",
                        lambda: seen["lock"].append(("drop",)))
    monkeypatch.setattr(OJ, "_load", lambda: json.loads(json.dumps(seen["state"])))
    monkeypatch.setattr(OJ, "_save", lambda st: seen.__setitem__("state", st))
    d = pathlib.Path(tmp_path or tempfile.mkdtemp())
    monkeypatch.setattr(OJ, "APEX_LOG", d / "apex-job.log")

    class Proc:
        pid = 4242

    def popen(cmd, **kw):
        if fail:
            raise OSError("no python here")
        seen["cmd"] = list(cmd)
        seen["kw"] = kw
        return Proc()

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail(
        "the job must not be run under the agent (subprocess.run)"))
    return seen


def _job(mode="live", job_id="j1", **payload):
    payload.setdefault("week_start", "2026-12-07")
    return {"job_id": job_id, "kind": "apex_week", "mode": mode,
            "payload": payload}


def test_the_agent_starts_the_apex_job_detached_like_the_board_pass(
        monkeypatch):
    """Under the agent the board's page went at the first click, every time
    (Raf's box, 2026-12-10, .5 and .6); the scheduled pass -- started detached
    -- read the same calendar in the same browser minutes later. So the job is
    started the way the pass is, and the agent does not wait for it."""
    import os
    import subprocess
    import sys
    from automations.icd_alerts import office_jobs as OJ
    monkeypatch.setattr(eco_run, "run_week", lambda *a, **k: pytest.fail(
        "run_week ran inside the agent's own process"))
    seen = _spawn(monkeypatch)
    res = OJ.work(_job("live", genders={"Ada Fournier": "Female"}),
                  "raf", log=lambda *a: None)
    cmd = seen["cmd"]
    assert cmd[:4] == [sys.executable, "-u", "-m",
                       "automations.apex_new_starts.eco_run"]
    assert cmd[cmd.index("--answer-job") + 1] == "j1"
    assert cmd[cmd.index("--office-key") + 1] == "raf"
    assert cmd[cmd.index("--week") + 1] == "2026-12-07"
    assert json.loads(cmd[cmd.index("--genders") + 1]) == {
        "Ada Fournier": "Female"}
    assert "--live" in cmd and "--preview" not in cmd
    assert seen["kw"]["stdin"] is subprocess.DEVNULL
    if os.name != "nt":
        assert seen["kw"]["start_new_session"] is True
    assert res["status"] == OJ.ANSWERS_ITSELF


def test_it_neither_waits_for_nor_takes_the_board_lock(monkeypatch):
    """It reads the OBCL now, not AppStream: a push holding the board lock is
    no reason to wait, and holding the lock through a week's typing would stop
    the push for as long (2026.12.10.9)."""
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch)          # the board lock reads as held
    res = OJ.work(_job("live"), "raf", log=lambda *a: None)
    assert res["status"] == OJ.ANSWERS_ITSELF
    assert seen["lock"] == []


def test_it_writes_down_who_is_typing(monkeypatch):
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch)
    OJ.work(_job("live"), "raf", log=lambda *a: None)
    run = seen["state"]["apex_run"]
    assert run["pid"] == 4242 and run["jid"] == "j1" and run["at"] > 0


def test_the_agent_does_not_answer_for_a_job_that_answers_itself(
        monkeypatch):
    from automations.icd_alerts import config as C
    from automations.icd_alerts import office_jobs as OJ
    monkeypatch.setattr(C, "active_enrollments", lambda: [
        {"office_key": "raf", "relay_url": "u", "relay_key": "k"}])
    monkeypatch.setattr(OJ, "fetch_jobs", lambda rec: [_job("live")])
    monkeypatch.setattr(OJ, "work", lambda j, k, log=print: {
        "status": OJ.ANSWERS_ITSELF})
    sent = []
    monkeypatch.setattr(OJ, "send_result", lambda *a: sent.append(a) or True)
    OJ.run_once(log=lambda *a: None)
    assert sent == [], "a second answer would be the agent guessing"


def test_a_dry_job_never_passes_live_and_a_preview_says_so(monkeypatch):
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch)
    OJ.work(_job("dry", preview=True), "raf", log=lambda *a: None)
    assert "--live" not in seen["cmd"]
    assert "--preview" in seen["cmd"]


def test_a_job_that_cannot_start_is_answered_and_takes_no_lock(monkeypatch):
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch, fail=True)
    res = OJ.work(_job("live"), "raf", log=lambda *a: None)
    assert res["status"] == "error" and "could not start" in res["error"]
    assert seen["lock"] == []


def test_an_earlier_press_still_typing_hands_the_job_back(monkeypatch):
    """The Apex profile opens once at a time. Busy is not an error:
    'deferred', and the relay queues it again."""
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch, busy=True)
    res = OJ.work(_job("live"), "raf", log=lambda *a: None)
    assert res["status"] == "deferred" and "Apex press" in res["busy"]
    assert "cmd" not in seen, "nothing may start while Apex is busy"
    assert "j1" in seen["state"]["apex_waiting"]


def test_a_job_handed_back_for_too_long_is_answered_not_bounced_all_night(
        monkeypatch):
    import time
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch, busy=True)
    seen["state"]["apex_waiting"] = {
        "j1": time.time() - OJ.APEX_WAIT_MAX_S - 60}
    res = OJ.work(_job("live"), "raf", log=lambda *a: None)
    assert res["status"] == "error"
    assert "Apex press" in res["error"] and "Nothing was opened" in res["error"]
    assert "j1" not in seen["state"]["apex_waiting"]
    assert "cmd" not in seen


def test_its_turn_comes_round_and_it_starts(monkeypatch):
    import time
    from automations.icd_alerts import office_jobs as OJ
    seen = _spawn(monkeypatch)
    seen["state"] = {"apex_waiting": {"j1": time.time() - 600}}
    res = OJ.work(_job("live"), "raf", log=lambda *a: None)
    assert res["status"] == OJ.ANSWERS_ITSELF
    assert "j1" not in seen["state"].get("apex_waiting", {})


def test_a_finished_or_stale_run_is_not_busy():
    import os
    import time
    from automations.icd_alerts import office_jobs as OJ
    now = time.time()
    assert OJ._apex_run_alive(None) == ""
    assert OJ._apex_run_alive({"pid": os.getpid(), "at": now - 60}, now)
    assert OJ._apex_run_alive(
        {"pid": os.getpid(), "at": now - OJ.APEX_RUN_MAX_S - 600}, now) == "", \
        "older than its own ceiling is over, whatever the pid says"
    if os.name != "nt":
        import subprocess
        import sys
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        assert OJ._apex_run_alive({"pid": gone.pid, "at": now - 60}, now) == ""


# ---------------------------------------------- the detached run answers itself

def _answering(monkeypatch, run=None, enrolled=True):
    """eco_run --answer-job with the relay, the enrolment and the lock stood
    in for. Returns what was sent and what happened to the lock."""
    import os
    from automations.icd_alerts import config as C
    from automations.icd_alerts import office_jobs as OJ
    got = {"sent": [], "dropped": 0}
    monkeypatch.setattr(C, "active_enrollments", lambda: (
        [{"office_key": "raf", "relay_url": "u", "relay_key": "k"}]
        if enrolled else []))
    monkeypatch.setattr(OJ, "send_result",
                        lambda rec, jid, res: got["sent"].append((jid, res))
                        or True)
    monkeypatch.setattr(eco_run, "_drop_our_lock",
                        lambda: got.__setitem__("dropped", got["dropped"] + 1))
    if run is not None:
        monkeypatch.setattr(eco_run, "run_week", run)
    return got


def test_the_detached_run_sends_its_own_answer_and_gives_the_lock_back(
        monkeypatch):
    got = _answering(monkeypatch, run=lambda start, **k: {
        "status": "filled", "added": ["Ada Fournier"], "needs_hand": []})
    code = eco_run.main(["--office", "11280", "--office-key", "raf",
                         "--week", "2026-12-07", "--answer-job", "j9"])
    assert code == 0
    [(jid, res)] = got["sent"]
    assert jid == "j9" and res["status"] == "filled"
    assert res["added"] == ["Ada Fournier"]
    assert "release" in res or "mode" in res, "stamped like every answer"
    assert got["dropped"] >= 1


def test_a_run_that_raises_still_answers(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("AppStream said no")
    got = _answering(monkeypatch, run=boom)
    eco_run.main(["--office", "11280", "--office-key", "raf",
                  "--answer-job", "j9"])
    [(jid, res)] = got["sent"]
    assert res["status"] == "error" and "AppStream said no" in res["error"]
    assert got["dropped"] >= 1


def test_a_refused_live_run_answers_the_refusal(monkeypatch):
    import dataclasses
    from automations.office_admin import config as OC
    dry_raf = dataclasses.replace(OC.office("raf"), apex_mode="dry")
    monkeypatch.setattr(OC, "office", lambda key: dry_raf)
    got = _answering(monkeypatch, run=lambda *a, **k: pytest.fail(
        "a refused --live opens nothing"))
    eco_run.main(["--office", "1", "--office-key", "raf", "--live",
                  "--answer-job", "j9"])
    [(jid, res)] = got["sent"]
    assert res["status"] == "error" and "not live" in res["error"]


def test_no_enrolment_here_runs_nothing(monkeypatch):
    got = _answering(monkeypatch, enrolled=False, run=lambda *a, **k:
                     pytest.fail("nowhere to answer, so nothing may run"))
    assert eco_run.main(["--office", "1", "--office-key", "raf",
                         "--answer-job", "j9"]) == 2
    assert got["sent"] == []


def test_it_gives_back_only_its_own_lock(monkeypatch, tmp_path):
    import os
    from automations.icd_onboarding import eco_job as EJ
    lock = tmp_path / "lock"
    monkeypatch.setattr(EJ, "lock_path", lambda: lock)
    dropped = []
    monkeypatch.setattr(EJ, "drop_board_lock", lambda: dropped.append(1))
    lock.write_text("%d %d the resume push" % (0, os.getpid() + 1))
    eco_run._drop_our_lock()
    assert dropped == [], "someone else's lock is not ours to give back"
    lock.write_text("%d %d new starts -> Apex" % (0, os.getpid()))
    eco_run._drop_our_lock()
    assert dropped == [1]


def test_the_command_line_refuses_live_for_an_office_not_switched_to_live(
        monkeypatch, capsys):
    """--live is asked again in eco_run itself, so the command line can never
    be the thing that arms an office."""
    from automations.office_admin import config as OC
    monkeypatch.setattr(eco_run, "run_week", lambda *a, **k: pytest.fail(
        "a refused --live must open nothing"))
    for key in ("omar", "no-such-office"):
        assert eco_run.main(["--office", "1", "--office-key", key,
                             "--live"]) == 2
    import dataclasses
    dry_raf = dataclasses.replace(OC.office("raf"), apex_mode="dry")
    monkeypatch.setattr(OC, "office", lambda key: dry_raf)
    assert eco_run.main(["--office", "1", "--office-key", "raf",
                         "--live"]) == 2
    assert "not live" in capsys.readouterr().out


def test_the_command_line_writes_its_answer_to_the_report(monkeypatch,
                                                          tmp_path):
    got = {}
    monkeypatch.setattr(eco_run, "run_week",
                        lambda start, **k: got.update(k, start=start)
                        or {"status": "dry_run", "people": []})
    rep = tmp_path / "r.json"
    assert eco_run.main(["--office", "11280", "--office-key", "raf",
                         "--week", "2026-12-07", "--preview",
                         "--genders", '{"Ada Fournier": "Female"}',
                         "--report", str(rep)]) == 0
    assert json.loads(rep.read_text()) == {"status": "dry_run", "people": []}
    assert got["live"] is False and got["preview"] is True
    assert got["genders"] == {"Ada Fournier": "Female"}
    assert got["start"] == dt.date(2026, 12, 7)


def test_the_office_package_ships_what_the_job_needs():
    """The sweep runs on office Macs, which only have the files package.py
    lists. A job whose import fails answers 'error' and looks like a bug in
    the report rather than a missing file."""
    import pathlib, re
    src = pathlib.Path("automations/icd_alerts/package.py").read_text()
    listed = set(re.findall(r'"(automations/[^"]+)"', src))
    for need in ("automations/apex_new_starts/eco_run.py",
                 "automations/apex_new_starts/values.py",
                 "automations/apex_new_starts/blueink_data.py",
                 "automations/office_admin/fdot.py",
                 "automations/blueink_docs/blueink.py",
                 "automations/applicant_tracker/applicantstream.py"):
        assert need in listed, "%s never reaches the office computers" % need
    assert "automations/apex_new_starts/run.py" not in listed, (
        "run.py pulls the sales board and Google Sheets — values.py exists so "
        "it does not have to ship")


# --------------------------------------- telling the board what it saved

def test_a_live_run_ticks_added_to_apex_for_whoever_it_saved(monkeypatch):
    """The run knows who it saved at the moment it saves them."""
    told = {}
    from automations.icd_onboarding import fillers as F
    monkeypatch.setattr(F, "tick",
                        lambda office, week, source, names, **kw:
                        told.update(office=office, source=source,
                                    names=list(names), dry=kw.get("dry_run")) or 0)
    _patch(monkeypatch, rows=_rows("Ada Fournier", "Dev Rao"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True),
                  "Dev Rao": _hire("Dev Rao", ssn=True)})
    _armed(monkeypatch, added=["Ada Fournier", "Dev Rao"])
    eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                     live=True, log=lambda *a: None)
    assert told["office"] == "raf" and told["source"] == "apex"
    assert sorted(told["names"]) == ["Ada Fournier", "Dev Rao"]
    assert told["dry"] is False, "a live run really ticks"


def test_a_dry_run_tells_the_board_nothing(monkeypatch):
    called = []
    from automations.icd_onboarding import fillers as F
    monkeypatch.setattr(F, "tick", lambda *a, **k: called.append(a) or 0)
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier")})
    eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                     live=False, log=lambda *a: None)
    assert called == [], "nothing happened, so there is nothing to say"


def test_a_board_that_cannot_be_ticked_never_fails_the_run(monkeypatch):
    """The payroll records are already saved. Raising here would report a
    failure for work that succeeded and send somebody looking for people who
    are in fact in Apex."""
    from automations.icd_onboarding import fillers as F
    monkeypatch.setattr(F, "tick",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no board")))
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True)})
    _armed(monkeypatch, added=["Ada Fournier"])
    said = []
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           live=True, log=said.append)
    assert res["status"] == "filled"
    assert res["added"] == ["Ada Fournier"]
    assert any("ARE saved" in s for s in said), "and it says so plainly"


def test_an_office_key_nobody_passed_is_simply_skipped(monkeypatch):
    from automations.icd_onboarding import fillers as F
    monkeypatch.setattr(F, "tick",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True)})
    eco_run.run_week(MONDAY, office_appstream="11280", live=True,
                     log=lambda *a: None)


def test_the_sweep_passes_the_office_key_through():
    import inspect
    from automations.icd_alerts import office_jobs as OJ
    assert "office_key=office_key" in inspect.getsource(OJ.work)


# ------------------------------- only people still on the onboarding checklist

def test_somebody_removed_who_never_turned_up_does_not_reach_apex(monkeypatch):
    """A removal only keeps somebody out when they never worked a day.

    Megan, 2026-11-11 was "only add those then NOT removed from the OBCL";
    2026-12-16 narrowed it to turning up: somebody who worked day one goes
    to Apex however short their stay, because the day has to be payable.
    What stays out is the person who was never there.
    """
    seen = []
    monkeypatch.setattr(eco_run, "plan",
                        lambda people, hires, log=print, office_key="":
                        seen.append([p.name for p in people])
                        or {"ready": [], "blocked": []})
    _patch(monkeypatch, rows=_rows("Ada Fournier", "Dev Rao"),
           hires={"Ada Fournier": _hire("Ada Fournier"),
                  "Dev Rao": _hire("Dev Rao")},
           removed=[B._fold("Dev Rao")])
    eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                     live=False, log=lambda *a: None)
    assert seen == [["Ada Fournier"]], seen


def test_a_board_that_cannot_be_read_refuses_rather_than_adding_everybody(monkeypatch):
    """"I could not look" must never pass for "nobody was removed" -- that is
    how somebody the ICD took off lands on payroll."""
    def _boom(*a, **k):
        raise RuntimeError("Sheets said no")
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier")})
    monkeypatch.setattr(eco_run, "_board_rows", _boom)
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           live=False, log=lambda *a: None)
    assert res["status"] == "error" and res["added"] == []
    assert "onboarding board" in res["error"], res["error"]


def test_everyone_removed_is_a_week_with_nobody_not_a_crash(monkeypatch):
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier")},
           removed=[B._fold("Ada Fournier")])
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           live=False, log=lambda *a: None)
    assert res["status"] == "none"


# --------------------------------------------- the gate, and what it stands for

def test_a_live_run_no_longer_stops_at_the_watched_save_gate(monkeypatch):
    """The gate is cleared. What still stands between a live run and a
    payroll record is `plan` (which holds anybody with a gap), the board's
    removals, and `save_tab`'s own refusals -- not a flag."""
    monkeypatch.delenv("APEX_FILL_PROVEN", raising=False)
    _patch(monkeypatch, rows=_rows("Ada Fournier"),
           hires={"Ada Fournier": _hire("Ada Fournier", ssn=True)})
    touched = []
    monkeypatch.setattr(eco_run, "fill_week",
                        lambda *a, **k: touched.append(a) or {"added": [], "blocked": []})
    res = eco_run.run_week(MONDAY, office_appstream="11280", office_key="raf",
                           live=True, log=lambda *a: None)
    assert res["status"] != "error" or "never been watched" not in (
        res.get("error") or "")


def test_a_live_run_is_still_off_for_every_office_but_rafs():
    """Clearing the gate did not switch anybody on. This is what keeps a
    live run from reaching anyone else's payroll."""
    from automations.office_admin import config as OC
    on = {k: o.apex_mode for k, o in OC.OFFICES.items() if o.apex_mode != "off"}
    assert set(on) == {"raf"}, "only Raf's office may run this, got %r" % on


def test_the_payload_is_built_with_the_engines_own_field_map():
    """Writing a second values-to-page mapping here is how the two copies of
    this would start disagreeing about which Apex box a value belongs in."""
    import inspect
    src = inspect.getsource(eco_run.payload_for)
    assert "rows_for" in src, "it has to use filler.rows_for"


def test_silence_about_a_person_is_never_a_save():
    """The engine reports per person. Somebody it said nothing about did not
    go in -- counting them as added would tick a board for a payroll record
    that does not exist."""
    got = eco_run._from_report(
        [{"name": "Ada Fournier", "ok": True}],
        ["Ada Fournier", "Dev Rao"], log=lambda *a: None)
    assert got["added"] == ["Ada Fournier"]
    assert [b["name"] for b in got["blocked"]] == ["Dev Rao"]


def test_a_report_that_came_back_empty_blocks_everybody():
    got = eco_run._from_report(None, ["Ada Fournier"], log=lambda *a: None)
    assert got["added"] == []
    assert got["blocked"][0]["name"] == "Ada Fournier"


def test_an_office_with_no_rate_holds_the_person_back(monkeypatch):
    """Apex REFUSES the save without a Rate of Pay -- the first completed
    record bounced on exactly that. And the rate is the office's own, so a
    missing one must hold the person back, not quietly pay them Alphalete's
    (Megan, 2026-11-12)."""
    from automations.apex_new_starts import values as V
    monkeypatch.setattr(V, "apex_values",
                        lambda c, hire, office_key="": {
                            "dob": "10/25/2002", "address1": "x",
                            "city": "Dallas", "zip": "75262",
                            "gender": "Female"})
    person = eco_run.Starter(name="Ada Fournier", email="a@b.c")
    got = eco_run.plan([person], {"Ada Fournier": _hire("Ada Fournier")},
                       log=lambda *a: None, office_key="someone")
    assert got["ready"] == []
    why = got["blocked"][0]["why"]
    assert "Rate of Pay" in why and "enrolment" in why, why


def test_a_rate_that_is_there_lets_them_through(monkeypatch):
    """The two state answers are in here because they hold too (2026-11-22):
    what lets somebody through is a COMPLETE set, not a rate on its own."""
    from automations.apex_new_starts import values as V
    monkeypatch.setattr(V, "apex_values",
                        lambda c, hire, office_key="": {
                            "dob": "10/25/2002", "address1": "x",
                            "city": "Dallas", "zip": "75262",
                            "rate": "12.00", "gender": "Female",
                            "pay_state": "Texas", "tax_state": "Texas"})
    person = eco_run.Starter(name="Ada Fournier", email="a@b.c")
    got = eco_run.plan([person], {"Ada Fournier": _hire("Ada Fournier")},
                       log=lambda *a: None, office_key="jacob")
    assert [p.name for p, _ in got["ready"]] == ["Ada Fournier"]


def test_nobody_without_a_gender_is_started():
    """Megan, 2026-11-13: "we need to only run on the ones I gave you genders
    for." Apex refuses the profile tab without one, so starting such a person
    does not fail early -- it saves the employment tab and THEN stops, leaving
    a part-filled record that looks half done. They are held before anything
    is typed, and nothing guesses a gender."""
    import datetime as dt
    from automations.apex_new_starts import blueink_data as BID
    from automations.apex_new_starts import eco_run as E

    who = E.Starter(name="Ada Fournier", hire_date=dt.date(2026, 11, 9))
    hire = BID.NewHire(name="Ada Fournier", values={
        "first": "Ada", "last": "Fournier", "dob": "01/02/1990",
        "address1": "1 Main St", "city": "Plano", "state": "TX",
        "zip": "75075", "filing_single": "True"})
    got = E.plan([who], {"Ada Fournier": hire}, log=lambda *a: None,
                 office_key="raf")
    assert got["ready"] == [], "no gender means not ready"
    assert len(got["blocked"]) == 1
    why = got["blocked"][0]["why"]
    assert "gender" in why.lower(), why
    assert "guess" in why.lower(), "and it says why nothing fills it"


def test_the_boards_gender_reaches_the_plan(monkeypatch):
    """It lives on the BOARD, and people are built from the training
    calendar, which has no such column. Without carrying it across, holding
    anybody without a gender would hold EVERYBODY -- including the ones
    somebody had just typed in (2026-11-13)."""
    _patch(monkeypatch, rows=_rows("Ada Fournier", "Bruno Castell"),
           hires={"Ada Fournier": _hire("Ada Fournier"),
                  "Bruno Castell": _hire("Bruno Castell")},
           genders={"Ada Fournier": "Female"})     # Bruno has none
    res = eco_run.run_week(MONDAY, office_appstream="11280",
                           log=lambda *a: None)
    assert res["added"] == ["Ada Fournier"], res
    held = {b["name"]: b["why"] for b in res["needs_hand"]}
    assert "Bruno Castell" in held
    assert "gender" in held["Bruno Castell"].lower(), held["Bruno Castell"]


def test_the_gender_is_worked_out_once_not_twice():
    """It was worked out a second time further down, after the gate, for the
    engine path -- the same answer twice. Off the board since 2026-11-24, so
    it is no longer a Sheets call, but doing it twice would still mean two
    different lists of "names it would not call" in one run's log."""
    import inspect
    src = inspect.getsource(eco_run.run_week)
    assert src.count("_genders_for(") == 1, src.count("_genders_for(")


def _answered(monkeypatch):
    """An office that HAS given its two state answers.

    The real `apex_values` drops pay_state and tax_state for an office that
    has not, and since 2026-11-22 that holds the person back -- correctly, but
    it would make every test below fail for a reason that is not what it is
    testing. 0 of 41 offices have answered them, so without this the name
    tests would only ever be testing the state hold.
    """
    from automations.icd_onboarding import office_steps as OS
    monkeypatch.setattr(OS, "apex_unanswered", lambda *a, **k: [])
    monkeypatch.setattr(OS, "apex_settings",
                        lambda *a, **k: {"pay_state": "Texas",
                                         "tax_state": "Texas"})
    monkeypatch.setattr(OS, "rate_of_pay", lambda *a, **k: "10.00")


def _chrisjen():
    """The packet and AppStream disagree about his surname."""
    import datetime as dt
    from automations.apex_new_starts import blueink_data as BID
    from automations.apex_new_starts import eco_run as E
    who = E.Starter(name="Chrisjen Davis", gender="Male",
                    hire_date=dt.date(2026, 11, 9))
    hire = BID.NewHire(name="Chrisjen Davis", values={
        "first": "Chrisjen", "last": "Dav", "dob": "09/28/2005",
        "address1": "3701 James Pitt rd", "city": "McKinney",
        "state": "TX", "zip": "75071", "filing_single": "True"})
    return who, hire


def test_a_disagreeing_name_travels_as_a_note_not_a_block(monkeypatch):
    """Chrisjen Davis wrote "Dav" in the Last Name box of his own I-9, so the
    packet said Chrisjen Dav while AppStream -- which seeds the board -- said
    Chrisjen Davis.

    THE PACKET WINS (Megan, 2026-12-12: "the packet will be truth since
    that's what the applicant actully fills out"). It rides along as a note
    so every run says the two sources disagree -- which is the only place a
    typo like "Dav" shows up -- and nothing gates on it.
    """
    from automations.apex_new_starts import eco_run as E
    _answered(monkeypatch)
    who, hire = _chrisjen()
    got = E.plan([who], {"Chrisjen Davis": hire}, log=lambda *a: None,
                 office_key="raf")
    assert [p.name for p, _ in got["ready"]] == ["Chrisjen Davis"], got
    said = got["ready"][0][1]["_name_note"]
    assert "Dav" in said and "Davis" in said, "say what each source claims"
    assert "_name_dispute" not in got["ready"][0][1], "the old key gated"
    # and the packet's spelling is what gets typed
    assert got["ready"][0][1]["last"] == "Dav"


def test_a_disputed_name_is_never_typed_into_the_form():
    """`values` is what gets typed. A marker in it must not reach a box, and
    must not be read out as a field in the before-the-browser printout."""
    import ast
    import inspect
    import pathlib
    from automations.apex_new_starts import drive as D
    from automations.apex_new_starts import supervised as S

    tree = ast.parse(pathlib.Path(D.__file__).read_text())
    keys = {n.slice.value for n in ast.walk(tree)
            if isinstance(n, ast.Subscript)
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)}
    assert "_name_note" not in keys, "drive must not type the marker"

    shown = S._describe({"first": "Chrisjen", "last": "Dav",
                         "_name_note": "packet says Dav"})
    assert not any("name_note" in line for line in shown), shown


def test_pending_does_not_overwrite_the_packet_with_appstreams_spelling():
    """It used to: found on Pending under AppStream's spelling, that spelling
    was written over the packet's on the way past. The packet is truth now
    (Megan, 2026-12-12), so `_complete` changes no name at all."""
    import ast
    import pathlib
    from automations.apex_new_starts import supervised as S

    src = pathlib.Path(S.__file__).read_text()
    body = ast.get_source_segment(src, next(
        n for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.FunctionDef) and n.name == "_complete"))
    code = "\n".join(l for l in body.splitlines()
                      if not l.strip().startswith("#"))
    assert '_name_dispute' not in code, "the gating key is gone"
    assert 'who["_values"]["first"]' not in code, "no name is overwritten"
    assert 'who["_values"]["last"]' not in code, "no name is overwritten"


def test_creating_somebody_whose_name_disagrees_is_no_longer_refused():
    """It used to return 1 and create nobody, which left two people of a
    live week uncreated on every single run (2026-12-12). The packet is
    truth, so they are created under it and the note is read out."""
    import ast
    import pathlib
    from automations.apex_new_starts import supervised as S

    src = pathlib.Path(S.__file__).read_text()
    body = ast.get_source_segment(src, next(
        n for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.FunctionDef) and n.name == "run"))
    code = [l for l in body.splitlines() if not l.strip().startswith("#")]
    where = [i for i, l in enumerate(code) if "_name_note" in l]
    assert where, "run() still says the two sources disagree"
    after = "\n".join(code[where[0]:where[0] + 8])
    assert "return 1" not in after, "it no longer refuses to create them"
    assert "_name_dispute" not in "\n".join(code), "the gating key is gone"


def test_the_same_name_spelled_differently_is_not_a_disagreement(monkeypatch):
    """"McCrobie" and "Mccrobie" are one name written two ways. Holding on
    that would stop everybody."""
    import datetime as dt
    from automations.apex_new_starts import blueink_data as BID
    from automations.apex_new_starts import eco_run as E

    _answered(monkeypatch)
    who = E.Starter(name="Alexandria Mccrobie", gender="Female",
                    hire_date=dt.date(2026, 11, 9))
    hire = BID.NewHire(name="Alexandria Mccrobie", values={
        "first": "Alexandria", "last": "McCrobie", "dob": "04/04/2007",
        "address1": "704 green coral Dr", "city": "Little elm",
        "state": "TX", "zip": "75068", "filing_single": "True"})
    got = E.plan([who], {"Alexandria Mccrobie": hire}, log=lambda *a: None,
                 office_key="raf")
    assert [p.name for p, _ in got["ready"]] == ["Alexandria Mccrobie"], got


def test_both_paths_type_the_packets_name_and_create_everybody():
    """The supervised rehearsal is not what the ECO run uses. Both have to
    treat a disagreeing name the same way, or the thing that runs by itself
    behaves differently from the thing that was watched working."""
    import ast
    import pathlib
    from automations.apex_new_starts import eco_run as E

    src = pathlib.Path(E.__file__).read_text()
    body = ast.get_source_segment(src, next(
        n for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.FunctionDef) and n.name == "fill_week"))
    code = [l for l in body.splitlines() if not l.strip().startswith("#")]
    joined = "\n".join(code)
    assert "_name_note" in joined, "fill_week still says it out loud"
    assert "_name_dispute" not in joined, "the gating key is gone"

    at = next(i for i, l in enumerate(code) if "to_add = [" in l)
    create = "\n".join(code[at:at + 4])
    assert "disputed" not in create, \
        "nobody is kept out of a new record over a spelling"


def test_the_create_form_probe_never_presses_save(monkeypatch):
    """IT LOOKS; IT DOES NOT FILE. The probe exists to answer what the create
    form is refusing -- if it could save, a look would put somebody on
    payroll."""
    import inspect
    src = inspect.getsource(eco_run.probe_create)
    for bad in ("saveHere", "__ansSave", "addMissing", "click()"):
        assert bad not in src, (
            "the probe is a look at the form: %r would make it act" % bad)


def test_the_probe_reports_the_form_and_what_blocks_leaving(monkeypatch):
    """One run, every answer: the fields AND the leave behaviour. Asking one
    question per release is what made this take days."""
    import inspect
    src = inspect.getsource(eco_run.probe_create)
    for want in ("__ansFormDump", "dialogs", "reload", "ProbeDirty"):
        assert want in src, "the probe must report %r" % want


def test_reading_a_stuck_record_never_types_or_saves():
    """_why_not_active opens a record and reads it. Nothing else.

    IT RUNS ON REAL PAYROLL RECORDS of people who are already in Apex, so
    the one thing it must not do is change one. It presses Edit to see the
    record and reads labels; a fill, a dropdown or a Save in here would be
    editing somebody's record to find out what is wrong with it.
    """
    import inspect
    src = inspect.getsource(eco_run._why_not_active)
    for banned in ("fill_one(", "set_dropdown(", "save_tab(", "find_save(",
                   "complete_person(", ".fill(", ".type(", "press("):
        assert banned not in src, "%s edits the record" % banned
    assert "open_from_roster(" in src, "it has to open the record to read it"
    assert "roster_statuses(" in src, "and read what the row says"


def test_the_dry_run_reads_the_records_it_cannot_place():
    """BY_HAND is where a dozen people a week stop; the dry run says why."""
    import inspect
    src = inspect.getsource(eco_run._apex_state)
    assert "_why_not_active(" in src
    assert "drive.ALREADY" in src, (
        "it reads everyone who is not active yet, not just BY_HAND -- "
        "'added' has never meant active")
    assert src.index("triage(") < src.index("_why_not_active("), (
        "triage decides who is stuck before any record is opened")


def test_a_guessed_gender_reaches_the_page_not_just_the_person():
    """Apex will not complete a profile tab without one."""
    import inspect
    src = inspect.getsource(eco_run.fill_week)
    assert "p.gender for p, _v in ready" in src, (
        "the guesser's answer has to travel to the page, not stop at the person")
    # A person's own answer still wins: applied after the guess.
    assert src.index("p.gender for p, _v in ready") < src.index("say.update(")


def test_somebody_who_showed_up_and_was_terminated_after_still_goes_to_apex():
    """Megan, 2026-12-16: "anyone who showed up to day 1 ... should be added".

    They worked the day; the day has to be payable.
    """
    from automations.icd_onboarding import board as B
    rows = [{"Name": "Ada", "Last Name": "Fournier",
             B.SHOWED_UP: "12/14/2026", B.TERMINATED_AT: "12/15/2026",
             "Email": "ada@example.com"}]
    got = eco_run.from_the_board(rows, log=lambda *a: None)
    assert [r["first_name"] for r in got] == ["Ada"], (
        "a day worked must still reach payroll")


def test_a_no_show_written_down_as_a_termination_is_still_a_no_show():
    from automations.icd_onboarding import board as B
    rows = [{"Name": "Bea", "Last Name": "Sample",
             B.SHOWED_UP: "No Show", B.TERMINATED_AT: "12/15/2026",
             "Email": "bea@example.com"}]
    assert eco_run.from_the_board(rows, log=lambda *a: None) == []


def test_showing_up_is_checked_before_termination():
    import inspect
    src = inspect.getsource(eco_run.from_the_board)
    assert src.index("showed_up_rank") < src.index("off the board"), (
        "a termination must not drop somebody before anyone looks at "
        "whether they worked")


def test_the_create_section_reads_no_name_it_never_set():
    """A run that does not create everybody must still be able to say why.

    The create loop replaced an engine call, and the block that drained
    that engine's words was left behind reading a local nobody sets any
    more. It only ran when `n < len(to_add)` -- so it survived every run
    that created everybody and blew up, with NameError, on the first run
    that had something to explain (2026-12-17). Nothing below looks for
    that one name: it walks the function and fails on ANY local that is
    read before it is ever assigned, which is the whole family.
    """
    import ast, io, builtins
    src = io.open(eco_run.__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "fill_week")

    known = set(dir(builtins)) | set(eco_run.__dict__)
    known |= {a.arg for a in fn.args.args + fn.args.kwonlyargs}
    if fn.args.vararg:
        known.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        known.add(fn.args.kwarg.arg)

    # Assignments anywhere in the function count as known: this is about a
    # name NOBODY sets, not about ordering inside branches.
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            known.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                known.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            known.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.Lambda)):
            for a in getattr(node.args, "args", []):
                known.add(a.arg)
        elif isinstance(node, (ast.comprehension,)):
            for t in ast.walk(node.target):
                if isinstance(t, ast.Name):
                    known.add(t.id)

    unset = sorted({n.id for n in ast.walk(fn)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                    and n.id not in known})
    assert not unset, "fill_week reads names nothing sets: %s" % unset


def test_a_run_that_hits_the_ceiling_still_says_what_it_did():
    """110 minutes of work must not be reported as one sentence.

    The ceiling answered with "some people may already be in Apex --
    check Apex before pressing again" and then `os._exit`, carrying no
    log at all, so a run that really had created and saved people named
    none of them (2026-12-17). Everything it said is already collected;
    the answer has to take it along.
    """
    import ast, io
    src = io.open(eco_run.__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "ceiling")
    sent = next(n for n in ast.walk(fn)
                if isinstance(n, ast.Call)
                and getattr(n.func, "id", "") == "answer")
    keys = {k.value for a in sent.args if isinstance(a, ast.Dict)
            for k in a.keys if isinstance(k, ast.Constant)}
    assert "log_tail" in keys, (
        "the ceiling answers without the log: %s" % sorted(keys))


def test_a_packet_that_contradicts_itself_about_a_surname_is_held():
    """'The packet wins' cannot settle a packet that disagrees with itself.

    One of the 12/14 week signed an I-9 whose Last Name box reads 'Name' --
    the field's own label typed into it -- while the W-4 on the same packet
    carries her real surname. The packet-vs-AppStream rule would have typed
    'Name' onto a payroll record.
    """
    from automations.apex_new_starts import eco_run as ER

    class _H:
        def __init__(self, vals):
            self.values = dict(vals)

    torn = ER._packet_contradicts_itself(_H({"last": "Name",
                                             "w4_last": "Heinz"}))
    assert torn, "a surname the packet gives two ways must hold the person"
    assert "I-9" in torn and "W-4" in torn, torn

    # and it fires on nothing else
    assert ER._packet_contradicts_itself(
        _H({"last": "Heinz", "w4_last": "heinz"})) == ""
    assert ER._packet_contradicts_itself(
        _H({"last": "McCrobie", "w4_last": "Mccrobie"})) == ""
    assert ER._packet_contradicts_itself(_H({"last": "Heinz"})) == ""
    assert ER._packet_contradicts_itself(_H({"w4_last": "Heinz"})) == ""
    assert ER._packet_contradicts_itself(None) == ""


def test_a_packet_with_two_different_socials_is_held():
    """The one field where being wrong is invisible until payday.

    A packet carries the Social twice -- once on the I-9, once on the W-4.
    Two of the 12/14 week have two DIFFERENT numbers on those pages, one
    digit apart, so whichever page a run read first would have decided what
    landed on payroll.
    """
    from automations.apex_new_starts import eco_run as ER

    class _H:
        def __init__(self, conflict):
            self.values = {"last": "Doe", "w4_last": "Doe"}
            self.ssn_conflict = conflict

    import inspect
    body = inspect.getsource(ER.plan)
    assert "ssn_conflict" in body, (
        "plan must hold a packet whose two pages carry different Socials")
    # and it must hold BEFORE anything is built from that packet
    held = body.index("ssn_conflict")
    built = body.index("apex_values")
    assert held < built, (
        "the Social check has to come before the values are built, or a "
        "packet that cannot be trusted has already been turned into a record")


def test_the_social_comparison_never_keeps_either_number():
    """Comparing two Socials must not store, log or pass one anywhere."""
    import inspect
    from automations.apex_new_starts import blueink_data as BID
    body = inspect.getsource(BID.extract)
    assert "sha256" in body, "compare them as a digest, never as the number"
    # the flag is a bool and nothing else
    assert "ssn_conflict = True" in body
    src = inspect.getsource(BID)
    assert "_ssn_seen: Dict[int, str]" in src, (
        "the store may hold digests only, never a Social")


def test_an_admin_can_say_the_i9s_social_is_the_right_one():
    """Per name, never a blanket rule.

    Megan, 2026-12-18, about one of the two conflicting packets: "Alex's I9
    has his correct socail on it". The other conflicting packet that week has
    an I-9 that is wrong in four other places, so "the I-9 always wins" would
    be the wrong lesson to draw from one person.
    """
    import inspect
    from automations.apex_new_starts import eco_run as ER
    body = inspect.getsource(ER.plan)
    assert "ssn_i9_ok" in body
    # it must be a per-name check, not a flag that lets everybody through
    assert "_folded(p.name) in" in body, (
        "the override has to be matched to one person's name")
    assert "blanket" in body.lower(), (
        "say in the code why this is not a blanket rule")
    # a name nobody listed is still held
    assert ER._folded("Alec Bereza") != ER._folded("Alexandria Hidalgo")


def test_the_kept_social_is_the_i9s_not_whichever_came_first():
    import inspect
    from automations.apex_new_starts import blueink_data as BID
    body = inspect.getsource(BID.extract)
    assert "ssn_from_i9" in body, (
        "which page's Social is kept must be decided, not left to API order")
    assert "ssn_doc" in body


def test_a_person_counts_as_added_only_when_every_tab_actually_saved():
    """`added` is what answers "did it work?", so it has to mean saved.

    It used to test membership in `walked`, which holds every tab the run
    reached -- a tab whose save came back NOT SAVED among them. Six people
    came back "added" twice over with an empty tax tab (2026-12-22).
    """
    import inspect
    src = inspect.getsource(eco_run.fill_week)
    assert '.get("saved")' in src, (
        "a walked tab is not a saved tab; check `saved`, as supervised does")
    assert "if t not in walked" not in src, (
        "membership in `walked` is back; that is the bug, not the test")


# --- the same-day add (Megan, 2026-12-28) -------------------------------

def test_board_day_reads_the_board_and_never_raises():
    assert eco_run._board_day("12/16/2026") == dt.date(2026, 12, 16)
    assert eco_run._board_day("2026-12-16") == dt.date(2026, 12, 16)
    assert eco_run._board_day("12/16/2026 9:00") == dt.date(2026, 12, 16)
    for junk in ("", None, "Yes", "No Show", "12/", "next week"):
        assert eco_run._board_day(junk) is None


def test_each_person_carries_their_own_start_day():
    """NOT THE WEEK'S MONDAY. A week holds people who start on different
    days, and the hire date used to be the Monday for all of them -- wrong
    on a payroll record with no undo for anybody who began later."""
    row = _board("Ada", "Fournier", showed="12/16/2026")
    row[B.START] = "12/16/2026"
    [got] = eco_run.from_the_board([row], log=lambda *a: None)
    assert got["started"] == dt.date(2026, 12, 16)
    [st] = eco_run.starters([got], day=dt.date(2026, 12, 14))
    assert st.hire_date == dt.date(2026, 12, 16)


def test_a_blank_start_cell_still_falls_back_to_the_monday():
    """A row with no Start is not a row with no hire date."""
    row = _board("Ada", "Fournier", showed="12/16/2026")
    [got] = eco_run.from_the_board([row], log=lambda *a: None)
    assert got["started"] is None
    [st] = eco_run.starters([got], day=dt.date(2026, 12, 14))
    assert st.hire_date == dt.date(2026, 12, 14)


def test_the_day_they_were_ticked_in_is_the_fallback_for_the_filter():
    """`Start` first, `Showed Up` second: a row whose Start cell is empty
    still started on the day somebody marked them here."""
    row = _board("Ada", "Fournier", showed="12/16/2026")
    [got] = eco_run.from_the_board([row], log=lambda *a: None)
    assert got["showed_up_on"] == dt.date(2026, 12, 16)


def test_showed_up_on_refuses_a_day_it_cannot_read():
    """A day nobody can read would narrow the week to NOBODY and then
    report a clean run with no one added."""
    import argparse
    args = argparse.Namespace(
        office="11280", office_key="raf", week="2026-12-14", live=False,
        genders="", preview=False, office_settings="", create_new="",
        only="", ssn_i9_ok="", probe_create=False, roster_status="",
        answer_job="", showed_up_on="tuesday-ish")
    out = eco_run._from_args(args, log=lambda *a, **k: None)
    assert out.get("refused") is True
    assert "--showed-up-on" in out.get("error", "")


def test_the_tick_is_what_picks_the_day_not_the_start_cell():
    """Megan, 2026-12-28: "we need to just get it where they get added the
    same day they show up". `Start` is what was PLANNED for somebody;
    `Showed Up` is what happened, and only what happened puts a person on
    payroll. The hire date is a separate question and still uses Start."""
    row = _board("Ada", "Fournier", showed="12/17/2026")
    row[B.START] = "12/15/2026"
    [got] = eco_run.from_the_board([row], log=lambda *a: None)
    assert got["showed_up_on"] == dt.date(2026, 12, 17)
    assert got["started"] == dt.date(2026, 12, 15)
    # the record still says the day they were hired for
    [st] = eco_run.starters([got], day=dt.date(2026, 12, 14))
    assert st.hire_date == dt.date(2026, 12, 15)


# --- the create form (2026-12-28) ---------------------------------------

def test_the_create_form_does_not_hand_write_the_view_model():
    """THE CURE IS THE OPPOSITE OF THE SYMPTOM. Apex named FirstName among
    the boxes it would not accept, so a view-model write was added after the
    typing to force it -- and that is precisely what stops an Apex form
    saving. The tax tab chased the same symptom for a week and removing the
    write is what made its PUT come back 200 (2026-12-23); skipping only the
    ID field was not enough there, the whole step had to go.
    """
    import inspect
    from automations.apex_new_starts import drive as D
    src = inspect.getsource(D.create_person)
    assert "_set_through_ng_model(" not in src, (
        "create_person is hand-writing the view model again -- that is what "
        "keeps Save grey. Type the display halves and leave Apex's own "
        "widget to resolve them.")


def test_nothing_calls_the_view_model_writer():
    """It is kept for what it found out, not for what it does."""
    import inspect
    from automations.apex_new_starts import drive as D
    src = inspect.getsource(D)
    calls = [l for l in src.splitlines()
             if "_set_through_ng_model(" in l
             and not l.lstrip().startswith(("#", "*", "def "))]
    assert calls == [], "a caller came back: %s" % calls


def test_the_create_form_says_what_angular_refuses():
    """A refusal that does not name the box is a day of guessing."""
    import inspect
    from automations.apex_new_starts import drive as D
    assert "_invalid_now(" in inspect.getsource(D.create_person)
    assert "ng-invalid" in inspect.getsource(D._invalid_now)


def test_apex_s_terminated_lock_does_not_hold_anybody_back():
    """TERMINATED HERE IS NOT A FIRING, and reading it as one cost 1/1.
    Apex says it on the record itself: "Status is locked as Terminated until
    you have completed this employee's registration. Please enter all
    remaining required fields on the next pages." The date is stamped two
    days after the hire date, with no reason. Finishing the pages is what
    lifts it, so skipping on it guaranteed it never lifted -- two people who
    turned up on 12/28 sat held all day behind a termination nobody made
    (Megan: "if they were marked as showed- we add them")."""
    import inspect
    from automations.apex_new_starts import eco_run
    src = inspect.getsource(eco_run)
    assert "if False" not in src, "dead code in eco_run"
    assert '\n        if "terminated" in status_now:\n' in src, (
        "the terminated status is no longer looked at at all")
    after = src.split('if "terminated" in status_now:', 1)[1][:600]
    assert "continue" not in after.split("\n\n", 1)[0], (
        "a record Apex has locked as Terminated is still skipped, so its "
        "pages never get finished and the lock never lifts")
    assert "Apex will not save a" not in src, (
        "eco_run still claims Apex refuses to save a terminated record")
    assert "lock" in after.lower(), (
        "the log line does not say this is a lock on an unfinished "
        "registration")


def test_a_stale_status_does_not_hold_back_a_record_whose_pages_all_saved():
    """The status is read while the FIRST tab is walked, before the other two
    save, and Apex flips a record to Active once all three pages are
    complete. Judging on that reading held back people who were in fact
    Active -- one person on 1/1 -- and made "did it work?" unanswerable."""
    import inspect
    from automations.apex_new_starts import eco_run
    src = inspect.getsource(eco_run)
    assert "THE TABS FIRST, THEN THE STATUS" in src
    i = src.index('short = [t for t, _p, _v in drive.TABS')
    j = src.index('if status_now and "active" not in status_now:')
    assert i < j, "the status is still judged before the tabs are"
    assert '"why": "saved, but the status is' not in src, (
        "a complete save is still reported as a hold")
    assert "if False" not in src, "dead code in eco_run"


def test_a_missing_packet_says_whether_they_were_ever_on_the_obcl(monkeypatch):
    """Never sent and never signed are different failures. The OBCL is what
    Blue Ink sends from and the record of who turned up, so a name missing
    there explains the missing packet instead of sending somebody off to
    type a record for a person who was never there."""
    people = [eco_run.Starter(name="A Person")]

    monkeypatch.setattr(eco_run, "_on_the_obcl", lambda _n: False)
    out = eco_run.plan(people, {}, log=lambda *_a: None)
    why = out["blocked"][0]["why"]
    assert "did not show" in why and "OBCL" in why, why
    assert "type this one by hand" not in why

    monkeypatch.setattr(eco_run, "_on_the_obcl", lambda _n: True)
    out = eco_run.plan(people, {}, log=lambda *_a: None)
    assert "type this one by hand" in out["blocked"][0]["why"]


def test_an_unreadable_obcl_never_reads_as_did_not_show(monkeypatch):
    """"We could not check" must never become "they did not show" -- that
    would drop a real person off payroll on a sheet outage."""
    import automations.apex_new_starts.eco_run as E

    def boom(*_a, **_k):
        raise RuntimeError("sheets is down")

    monkeypatch.setattr("automations.recruiting_report.fill._client", boom)
    assert E._on_the_obcl("Anybody At All") is True
