"""Raf's Apex accounts for the admin-pay workbook, and their saved logins.

WHY (Maud 2026-12-01): "update it every week on Thursday mornings ... Lucy should
be able to access [Raf's Admins + OS] apex without me". Lucy signs in by herself the way the owner PNL does
(icd_alerts.apex_login: password + authenticator-app code, made on the Mac),
but with ONE LOGIN PER ACCOUNT, each in its own file, and with NO 2-step code:
these two accounts sign in with user name + password only, and Maud said not
to add one ("Do not add the authentication", 2026-12-01):

    ~/.config/recruiting-report/raf-apex-<key>.json   {username, password}

Never in the repo (it is public). Made once on Maud's Mac by
`python -m automations.raf_admin_pay.setup <key>` (Raf/Maud type the
password -- never Claude), then carried to the runner with
mini_control push_cred_file raf-apex-<key> "Lucy 4".

use_account() points apex_login / apex_signin at that account's files for the
length of a `with` block (their fail count and profile folder), so the lock
(apex_guard "block") and the stop-after-2-misses rule are reused unchanged.

The third account, Alphalete Marketing Inc. (corp 109136), is not read any
more: nobody current has been paid there since Oct 2026, so its history is a
frozen file on Drive (run.py).
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path

CONF = Path.home() / ".config" / "recruiting-report"

# key -> Apex company id + the company name Apex reports for it
ACCOUNTS = {
    "admins": {"corp": 111359, "name": "Alphalete Marketing Inc. (Admins)"},
    "os": {"corp": 111631, "name": "Alphalete Marketing Inc. (OS)"},
    # Maud 2026-12-07: "add Rafael Hidalgo (owner) from the rafael@alphaleteadmins account"
    # -> the Admins account's Owner section too (owners=True above, set below).
    # one person from "the MaudMiller account": Maud's own Apex login --
    # the SAME saved login raf_apex_payroll uses (login="payroll", so no second
    # setup), its own browser profile. Every company it sees (corp None), only
    # the people the Drive settings file names ("apex_only"), any section. Not
    # counted for the sheet's newest week (extra=True).
    "maud": {"corp": None, "name": "Maud Miller (Apex)", "extra": True, "login": "payroll"},
}
ACCOUNTS["admins"]["owners"] = True

# Not read by the admin-pay run (run.py loops over ACCOUNTS only): the login
# raf_apex_payroll uses to ENTER the Thursday sales-rep payroll (Maud's own
# Apex user, no 2-step code -- Maud 2026-12-03). Same files, same setup.
PAYROLL_ACCOUNTS = {
    "payroll": {"corp": 109136, "name": "Alphalete Marketing Inc."},
}
ALL_ACCOUNTS = {**ACCOUNTS, **PAYROLL_ACCOUNTS}


def _login_key(key: str) -> str:
    return ALL_ACCOUNTS.get(key, {}).get("login", key)


def creds_path(key: str) -> Path:
    return CONF / f"raf-apex-{_login_key(key)}.json"


def save_login(key: str, username: str, password: str) -> None:
    """Owner-only file on this Mac; a new login clears the fail count."""
    p = _paths(key)
    CONF.mkdir(parents=True, exist_ok=True)
    p["creds"].write_text(json.dumps({"username": username, "password": password}))
    try:
        p["creds"].chmod(0o600)
    except OSError:
        pass
    try:
        p["state"].unlink()
    except OSError:
        pass


def load_login(key: str) -> dict:
    try:
        d = json.loads(creds_path(key).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return d if d.get("username") and d.get("password") else {}


def _paths(key: str) -> dict:
    return {
        "creds": creds_path(key),
        "state": CONF / f"raf-apex-{_login_key(key)}-state.json",   # fail count goes with the login
        "profile": CONF / f"raf-apex-{key}-profile",
        "lock": CONF / f"raf-apex-{key}.lock",
    }


@contextlib.contextmanager
def use_account(key: str):
    """Swap Lucy's single Apex login for this account's, then put it back."""
    if key not in ALL_ACCOUNTS:
        raise KeyError(f"unknown account {key!r} -- one of {', '.join(ALL_ACCOUNTS)}")
    from automations.icd_alerts import apex_login as L
    from automations.icd_alerts import apex_signin as AS

    p = _paths(key)
    CONF.mkdir(parents=True, exist_ok=True)
    saved = (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK)
    L.CREDS_PATH, L.STATE_PATH = p["creds"], p["state"]
    AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK = p["profile"], p["lock"]
    try:
        yield p
    finally:
        (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK) = saved
