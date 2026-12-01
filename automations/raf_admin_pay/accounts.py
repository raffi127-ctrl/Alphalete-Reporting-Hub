"""Raf's Apex accounts for the admin-pay workbook, and their saved logins.

WHY (Maud 2026-12-01): "update it every week on Thursday mornings ... Lucy should
be able to access [Raf's Admins + OS] apex without me". Lucy signs in by herself the way the owner PNL does
(icd_alerts.apex_login: password + authenticator-app code, made on the Mac),
but with ONE LOGIN PER ACCOUNT, each in its own file:

    ~/.config/recruiting-report/raf-apex-<key>.json   {username, password, totp_key}

Never in the repo (it is public). Made once on Maud's Mac by
`python -m automations.raf_admin_pay.setup <key>` (Raf's text code, Raf/Maud
type the password -- never Claude), then carried to the runner with
mini_control push_cred_file raf-apex-<key> "Lucy 1".

use_account() points apex_login / apex_signin / apex_2fa_setup at that
account's files for the length of a `with` block, so their sign-in, the lock
(apex_guard "block") and the setup flow are reused unchanged.

The third account, Alphalete Marketing Inc. (corp 109136), is not read any
more: nobody current has been paid there since Oct 2026, so its history is a
frozen file on Drive (run.py).
"""
from __future__ import annotations

import contextlib
from pathlib import Path

CONF = Path.home() / ".config" / "recruiting-report"

# key -> Apex company id + the company name Apex reports for it
ACCOUNTS = {
    "admins": {"corp": 111359, "name": "Alphalete Marketing Inc. (Admins)"},
    "os": {"corp": 111631, "name": "Alphalete Marketing Inc. (OS)"},
}


def creds_path(key: str) -> Path:
    return CONF / f"raf-apex-{key}.json"


def _paths(key: str) -> dict:
    return {
        "creds": creds_path(key),
        "state": CONF / f"raf-apex-{key}-state.json",
        "profile": CONF / f"raf-apex-{key}-profile",
        "lock": CONF / f"raf-apex-{key}.lock",
        "told": CONF / f"raf-apex-{key}-told.json",
    }


@contextlib.contextmanager
def use_account(key: str):
    """Swap Lucy's single Apex login for this account's, then put it back."""
    if key not in ACCOUNTS:
        raise KeyError(f"unknown account {key!r} -- one of {', '.join(ACCOUNTS)}")
    from automations.icd_alerts import apex_login as L
    from automations.icd_alerts import apex_signin as AS
    from automations.icd_alerts import apex_2fa_setup as S

    p = _paths(key)
    CONF.mkdir(parents=True, exist_ok=True)
    saved = (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR,
             AS.APEX_SIGNIN_LOCK, S._TOLD_PATH)
    L.CREDS_PATH, L.STATE_PATH = p["creds"], p["state"]
    AS.APEX_PROFILE_DIR, AS.APEX_SIGNIN_LOCK = p["profile"], p["lock"]
    S._TOLD_PATH = p["told"]
    try:
        yield p
    finally:
        (L.CREDS_PATH, L.STATE_PATH, AS.APEX_PROFILE_DIR,
         AS.APEX_SIGNIN_LOCK, S._TOLD_PATH) = saved
