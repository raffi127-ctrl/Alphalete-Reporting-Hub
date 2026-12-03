"""ONE-TIME: save one of Raf's Apex logins so Lucy can sign in by herself.

    python -m automations.raf_admin_pay.setup admins          # then: os
    python -m automations.raf_admin_pay.setup admins --push-only   # re-send to Lucy 1

These accounts sign in with user name + password only (Maud 2026-12-01: "No
codes are needed for those accounts" / "Do not add the authentication"). So
this does NOT touch Apex's 2-step settings -- no authenticator app, nothing
changed on Raf's account:
  1. a box asks the Apex user name, then the password -- typed by a PERSON
     (Raf or Maud), never by Claude; saved on this computer only
     (~/.config/recruiting-report/raf-apex-<key>.json, owner-only);
  2. Lucy proves it: signs in once in an empty browser under the Apex lock
     (reads only) and checks the login reads THIS account's Apex company;
  3. if it worked, the login is sent on to the Thursday runner (Lucy 4)
     through mini_control's push_cred_file (--no-push to skip).
"""
from __future__ import annotations

import sys

from automations.raf_admin_pay.accounts import ALL_ACCOUNTS as ACCOUNTS, load_login, save_login, use_account

RUNNER = "Lucy 4"          # the Thursday run's machine (schedule_config "machine")


def push(key: str, target: str = RUNNER) -> str:
    """Carry this account's saved login to the runner (mini_control's queue)."""
    from automations.day_orchestrator import mini_control as MC
    ok, msg = MC._action_push_cred_file(f"raf-apex-{key} {target}")
    return ("Sent to %s: %s" if ok else "NOT sent to %s: %s") % (target, msg)


def prove(key: str, log=print) -> bool:
    """One sign-in in an empty browser, under the lock, then a read of which
    Apex company this login sees -- it must be this account's."""
    from patchright.sync_api import sync_playwright
    from automations.icd_alerts import apex_guard as G
    from automations.icd_alerts import apex_login as L
    from automations.raf_admin_pay import pull as P
    corp = ACCOUNTS[key]["corp"]
    with use_account(key), sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = None
        try:
            ctx = browser.new_context(**G.launch_args())
            guard = G.install(ctx, "block")
            try:
                box = P.watch_token(ctx)
                page = ctx.new_page()
                ok, step = P.sign_in(page, load_login(key), log=log)
                log(f"  test sign-in: {step}")
                if not ok:
                    return False
                auth = P._open_app(page, box)
                if not P.sees_corp(page, corp, auth):
                    log(f"  this login does not see company {corp} -- wrong account's login?")
                    return False
                log(f"  reads company {corp}: ok")
                return True
            finally:
                guard.save()
        except BaseException as e:  # noqa: BLE001 -- SystemExit too
            where = L.where(page) if page is not None else "no page"
            log(f"  test stopped: {type(e).__name__}: {str(e)[:120]} [{where}]")
            return False
        finally:
            browser.close()


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    keys = [a for a in args if not a.startswith("-")]
    if len(keys) != 1 or keys[0] not in ACCOUNTS:
        print(f"usage: python -m automations.raf_admin_pay.setup <{'|'.join(ACCOUNTS)}> [--push-only|--no-push]")
        return 2
    key = keys[0]
    name = ACCOUNTS[key]["name"]
    if "--push-only" in args:
        print(push(key))
        return 0

    from automations.icd_alerts import dialogs as ask
    try:
        user = ask.text(f"Raf's Apex account \"{name}\"\n\nApex user name:").strip()
        pwd = ask.password(f"Apex password for {user}\n(saved on this computer only):") if user else ""
    except ask.Cancelled:
        print("Skipped -- nothing saved.")
        return 1
    if not (user and pwd):
        print("Skipped -- user name or password left empty, nothing saved.")
        return 1
    save_login(key, user, pwd)
    print(f"Saved the {name} login on this Mac. Testing one sign-in (about a minute) ...")
    if not prove(key):
        print("The test did NOT work (see the line above) -- nothing sent to Lucy 4.")
        return 1
    print("Lucy signed in by herself.")
    if "--no-push" not in args:
        print(push(key))
    return 0


if __name__ == "__main__":
    sys.exit(main())
