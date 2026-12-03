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
