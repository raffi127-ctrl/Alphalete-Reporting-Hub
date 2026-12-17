"""Warn the DAY BEFORE the Credico login runs out, so nothing fails.

    python -m automations.credico.login_watch            # check + alert/close
    python -m automations.credico.login_watch --dry-run  # print only

WHY (Megan 2026-10-18: "we should alert the day before the password expires so
that nothing fails"). Credico issues a 14-day token with no refresh
(session.py), and credico_fetch only runs on Thursdays. The fetch already
printed "RENEW NOW" a week ahead — into its own log, where nobody looked — so
every cycle the login died, one weekly Fee Report file was missed, and only
THEN did a ticket open (10/1, 10/15).

This runs every morning in Lucy 1's 4am flow and reads the saved state's
expiry (no browser, no Credico call):

  * expires within WARN_HOURS (or already gone) -> one post in
    #claudecorrections tagging Eve + Megan with the exact re-login steps;
    later mornings fold into the same thread.
  * otherwise -> closes that post if one is open (someone logged in again).

WARN_HOURS = 48 so the 4am pass the morning BEFORE the expiry day always
catches it, whatever hour of the day the token dies.

EVERY LOGIN, not just Carlos's (2026-12-17). credico_fetch walks every saved
login in session.ACCOUNTS (Carlos's, Nicolas Murrugarra's, Raf Hidalgo's), but
this only ever read Carlos's file. Raf's token ran out 12/17 15:16 UTC with no
warning; the Thursday fetch hit it 30 minutes later and his office went missing
from the run. Each login now gets its own post (its own incident key), naming
whose login it is and the exact `--account` command, so renewing one never
closes another's warning. Carlos's key and wording are unchanged.
"""
from __future__ import annotations

import argparse
import sys
from datetime import timezone
from typing import Optional

from automations.credico import session as S

WARN_HOURS = 48
INCIDENT = "credico-login-expiring"
EVE = "U088E2KJEV8"
MEGAN = "U04G5HJBGFN"


def _central(exp) -> str:
    try:
        from zoneinfo import ZoneInfo
        local = exp.astimezone(ZoneInfo("America/Chicago"))
        return local.strftime("%a %-m/%-d %-I:%M %p CT") if sys.platform != "win32" \
            else local.strftime("%a %m/%d %I:%M %p CT")
    except Exception:  # noqa: BLE001
        return exp.strftime("%Y-%m-%d %H:%M UTC")


def incident_key(account: str = S.DEFAULT_ACCOUNT) -> str:
    """One incident per login. Carlos's keeps the original key, so a post
    already open for him still closes when his new login lands."""
    return INCIDENT if account == S.DEFAULT_ACCOUNT else "{}-{}".format(
        INCIDENT, account)


def _whose(account: str) -> str:
    """"Carlos's", "Raf Hidalgo's" — the account label without " login"."""
    label = S.ACCOUNTS[account]["label"]
    return label[:-len(" login")] if label.endswith(" login") else label


def lines_for(exp, days_left: Optional[float],
              account: str = S.DEFAULT_ACCOUNT) -> list:
    default = account == S.DEFAULT_ACCOUNT
    who = _whose(account)
    what = "*Credico login*" if default else "*Credico login ({})*".format(who)
    flag = "" if default else " --account {}".format(account)
    state_name = S._account(account)["state"].name
    if exp is None:
        head = "{} — no saved login found on Lucy 1".format(what)
    elif days_left is not None and days_left < 0:
        head = "{} — ran out {}".format(what, _central(exp))
    else:
        head = "{} — runs out {}".format(what, _central(exp))
    return [
        head,
        "<@{}> <@{}> please log in again before then, or the Thursday Fee "
        "Report download fails. It takes about a minute, from any laptop:".format(
            EVE, MEGAN),
        "1. In the Hub folder, run `python -m automations.credico.session "
        "--login{}` and log in with {} Credico account. Wait for the "
        "dashboard.".format(flag, who),
        "2. Send it to Lucy 1: `lucy set_credico_state{}` with the contents of "
        "`automations/shared/{}` (or ask Claude to do both steps).".format(
            flag, state_name),
        "Credico logins last 14 days and cannot renew themselves. This post "
        "closes on its own the morning after a new login lands.",
    ]


def check_account(account: str, dry_run: bool = False) -> int:
    exp, days = S.session_expiry(account=account)
    hours = None if days is None else days * 24
    print("credico login ({}): {}".format(
        S.ACCOUNTS[account]["label"],
        S._expiry_note(exp, days) if exp else "no saved state"), flush=True)
    from automations.shared import incident_thread as inc
    key = incident_key(account)
    if exp is not None and hours is not None and hours > WARN_HOURS:
        print("  ok — more than {}h left; nothing to warn about".format(
            WARN_HOURS), flush=True)
        if not dry_run:
            what = ("*Credico login* renewed" if account == S.DEFAULT_ACCOUNT
                    else "*Credico login ({})* renewed".format(_whose(account)))
            inc.resolve_if_open(key, what=what,
                                detail="Good until {}.".format(_central(exp)))
        return 0
    lines = lines_for(exp, days, account)
    print("\n".join("  " + l for l in lines), flush=True)
    if dry_run:
        return 0
    inc.open_or_followup(key=key, title=lines[0], body=lines[1:],
                         needs_human=True)
    return 0


def check(dry_run: bool = False) -> int:
    """Every saved login credico_fetch replays (session.ACCOUNTS). One login's
    trouble never stops the others being checked — but a check that blew up
    still fails the run (exit 0 is this job's delivery)."""
    rc = 0
    for account, acct in S.ACCOUNTS.items():
        if acct.get("from_lucy4"):
            continue        # no saved sign-in: Lucy 4 signs in with the password
        try:
            check_account(account, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001
            print("  ✗ couldn't check {}: {}: {}".format(
                account, type(e).__name__, e), flush=True)
            rc = 1
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="credico.login_watch")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    return check(dry_run=a.dry_run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
