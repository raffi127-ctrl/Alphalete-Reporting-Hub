"""ONE-TIME: let Lucy sign into one of Raf's Apex accounts by herself.

    python -m automations.raf_admin_pay.setup admins          # then: os
    python -m automations.raf_admin_pay.setup admins --finish # only if Apex then
                                                              # shows "Select a 2FA option"

Runs the owner-PNL setup (icd_alerts.apex_2fa_setup) against THIS account's
files (accounts.use_account):
  1. a box asks the Apex user name, then the password -- typed by a PERSON
     (Raf or Maud), never by Claude; saved on this computer only;
  2. Apex texts Raf a code -- he types it in the Apex window (or reads it out);
  3. Lucy opens "Configure authenticator app", types the code; the person
     presses Verify (that turns the app option on for Raf's account -- his
     text-message option stays);
  4. photo of the backup codes; then Lucy proves she can sign in alone.

When it worked, the login is sent on to the Thursday runner (Lucy 1) through
mini_control's push_cred_file (--no-push to skip; `--push-only` re-sends).
"""
from __future__ import annotations

import sys

from automations.raf_admin_pay.accounts import ACCOUNTS, use_account


RUNNER = "Lucy 1"          # the Thursday run's machine (schedule_config: no "machine" key)


def push(key: str, target: str = RUNNER) -> str:
    """Carry this account's saved login to the runner (mini_control's queue)."""
    from automations.day_orchestrator import mini_control as MC
    ok, msg = MC._action_push_cred_file(f"raf-apex-{key} {target}")
    return ("Sent to %s: %s" if ok else "NOT sent to %s: %s") % (target, msg)


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    keys = [a for a in args if not a.startswith("-")]
    if len(keys) != 1 or keys[0] not in ACCOUNTS:
        print(f"usage: python -m automations.raf_admin_pay.setup <{'|'.join(ACCOUNTS)}> [--finish]")
        return 2
    key = keys[0]
    name = ACCOUNTS[key]["name"]
    if "--push-only" in args:
        print(push(key))
        return 0
    from automations.icd_alerts import apex_2fa_setup as S

    def tell(what, log=print, detail=""):            # no fleet fault DMs for this
        log(f"  Apex setup ({name}): {what}")

    old = (S.ASK_USER, S.tell_us)
    S.ASK_USER = (f"Lucy will read Raf's Apex account \"{name}\" every Thursday "
                  "for the admin pay sheet.\n\nApex user name for THAT account:")
    S.tell_us = tell
    try:
        with use_account(key) as p:
            rc = S.finish() if "--finish" in args else S.run()
            from automations.icd_alerts import apex_login as L
            if rc == 0 and L.creds() and "--no-push" not in args:
                print(f"\nSaved for {name}. " + push(key))
            return rc
    finally:
        S.ASK_USER, S.tell_us = old


if __name__ == "__main__":
    sys.exit(main())
