"""Put the sign-in window in front of whoever is at the Mac, by itself.

Megan, 2026-09-17: "We should make it where once someone is at the mac if we
need the PW it's auto popping up immediately on the screen for them."

WHAT IT REPLACES. A lost session sends a DM with a link; somebody has to find
the message, open the page, press Copy, open Terminal and paste. Every step is
a place it stops. Ryan lost 3.5 hours on 2026-09-16 and Carlos over 5, and
both machines knew within two minutes of the session dropping. The gap was
never detection.

RATE-LIMITED, HARD. The sweep runs every couple of minutes and a dead session
stays dead until a person acts, so without a cooldown this would open a window
every two minutes on top of whatever they are doing -- which is how somebody
force-quits the thing that is trying to help them, and then the sweep has no
browser at all.

IT NEVER FIGHTS THE SWEEP. Both sign-in helpers take the lock the readers
honour, so the window and the sweep cannot both hold one Chrome profile. This
only launches them; the locking is theirs.

DETACHED, ALWAYS. The helper waits up to ten minutes for a person to finish.
Waiting on that inside a sweep would blow through the next tick and every tick
after it.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
from typing import Optional

from automations.icd_alerts import config as C
from automations.icd_alerts import presence as PR

# Long enough that a person who walked away is not nagged, short enough that
# somebody arriving after lunch gets the window rather than a DM from 11am.
COOLDOWN_MINUTES = 20

SYSTEMS = {
    "servicecloud": {
        "module": "automations.icd_alerts.box_signin",
        "stamp": "box-autoprompt.txt",
        "name": "My Service Cloud",
    },
    "saraplus": {
        "module": "automations.icd_alerts.sara_signin",
        # Opened with nobody asking: never mail a code on the strength of an
        # unlocked screen (sara_signin, LUCY TYPES THE LOGIN).
        "args": ["--no-fill"],
        "stamp": "sara-autoprompt.txt",
        "name": "SaraPlus",
    },
    # THE GMAIL WINDOW, when the code forward is one filter short (Dana,
    # 2026-12-14: forward confirmed 12/9, no filter, and a dozen SaraPlus
    # windows opened by themselves that could not fix it). See offer_saraplus.
    "saraplus_forward": {
        "module": "automations.icd_alerts.code_forward",
        "args": ["--by-itself"],
        "stamp": "sara-forward-autoprompt.txt",
        "name": "Gmail (SaraPlus codes)",
    },
    # THE PASSWORD BOX, not the browser. When SaraPlus says "invalid
    # email/password" the sign-in window cannot help: a person signs in
    # there by hand and the machine keeps its wrong saved copy (Khalil,
    # 2026-09-22/23: Francia signed in twice, the sweep stayed refused). This
    # one pops the native "Your NEW SaraPlus password" box, saves, and proves
    # it against SaraPlus before saying done (run --set-login).
    "saraplus_password": {
        "module": "automations.icd_alerts.run",
        "args": ["--set-login"],
        "stamp": "sara-password-autoprompt.txt",
        "name": "SaraPlus password",
    },
    # Same box for OwnerVille. Jenny (Figspire) 2026-10-12: 134 failed
    # sign-ins in a day, a "locked" page on her screen every few minutes, and
    # a message telling her to "open Lucy Reports" -- which is not a thing
    # she can open. Offered only once ov_read has stopped trying.
    # The OwnerVille WINDOW (ov_signin): sign in by hand once in Lucy's
    # profile. Offered ahead of the password box since 2026-10-21 (Steve).
    "ownerville": {
        "module": "automations.icd_alerts.ov_signin",
        "stamp": "ov-autoprompt.txt",
        "name": "OwnerVille",
    },
    # The owner's PNL (pnl.py): sign into Apex once in Lucy's own profile,
    # so the payroll export runs on this Mac (Eve + Megan 2026-10-29).
    "apex": {
        "module": "automations.icd_alerts.apex_signin",
        "stamp": "apex-autoprompt.txt",
        "name": "Apex",
    },
    # Lucy signs into Apex BY HERSELF from then on (apex_2fa_setup, Eve +
    # Megan 2026-11-16): the owner sets the authenticator app up with her
    # once. Offered only to offices in pnl.APEX_SETUP_KEYS.
    "apex_2fa": {
        "module": "automations.icd_alerts.apex_2fa_setup",
        "stamp": "apex-2fa-autoprompt.txt",
        "name": "Apex code app",
    },
    # Apex's own "Select a 2FA option" page, pressed once by the owner after
    # the setup (Jairo 2026-11-24). Offered only to pnl.APEX_FINISH_KEYS.
    "apex_2fa_finish": {
        "module": "automations.icd_alerts.apex_2fa_setup",
        "args": ["--finish"],
        "stamp": "apex-2fa-finish-autoprompt.txt",
        "name": "Apex 2FA option",
    },
    # The weekly PNL goes to a sheet in the owner's own Google: he clicks
    # Allow once (pnl_sheet, 2026-12-07). Offered only to pnl.PNL_SHEET_KEYS.
    "pnl_google": {
        "module": "automations.icd_alerts.pnl_sheet",
        "args": ["--allow"],
        "stamp": "pnl-google-autoprompt.txt",
        "name": "PNL Google Sheet",
    },
    "ownerville_password": {
        "module": "automations.icd_alerts.run",
        "args": ["--set-ownerville-login"],
        "stamp": "ov-password-autoprompt.txt",
        "name": "OwnerVille password",
    },
}


def _stamp_path(system: str):
    return C.APP_DIR / SYSTEMS[system]["stamp"]


def recently_offered(system: str, now: Optional[dt.datetime] = None,
                     minutes: int = COOLDOWN_MINUTES) -> bool:
    now = now or dt.datetime.now()
    try:
        was = dt.datetime.fromisoformat(_stamp_path(system).read_text().strip())
    except (OSError, ValueError):
        return False
    return (now - was) < dt.timedelta(minutes=minutes)


def _remember(system: str) -> None:
    try:
        p = _stamp_path(system)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(dt.datetime.now().isoformat())
    except OSError:
        pass          # failing to remember must not stop the window opening


def offer_saraplus(office_key: str = "", log=print) -> bool:
    """The window that clears SaraPlus's code wall for THIS computer.

    Our address is already in the owner's Gmail and only the filter is missing:
    Lucy's Gmail window, which ends the codes for good. Anything else: the
    SaraPlus window, as always. ONE OR THE OTHER, never both: a second window on
    top of the one that fixes it is how both get closed."""
    try:
        from automations.icd_alerts import code_forward as CF
        only_filter = CF.only_filter_missing(office_key)
    except Exception:  # noqa: BLE001 -- can't tell: the window it always was
        only_filter = False
    if only_filter:
        return offer("saraplus_forward", log=log,
                     extra=["--office", office_key] if office_key else [])
    return offer("saraplus", log=log)


def offer(system: str, log=print, extra=(),
          cooldown_minutes: int = COOLDOWN_MINUTES) -> bool:
    """Open the sign-in window if -- and only if -- somebody can use it.

    Returns True when a window was launched. False is the ordinary answer and
    never an error: an empty office at 2am is exactly when this should do
    nothing at all.
    """
    spec = SYSTEMS.get(system)
    if not spec:
        return False
    if not PR.owner_is_there():
        # Nobody there, or a rep on the other Mac account: a window now is one
        # nobody who has the code will see. The DM still goes out.
        return False
    if recently_offered(system, minutes=cooldown_minutes):
        return False

    from automations.icd_alerts import boot_schedule as B
    root = B.app_root()
    if not root:
        return False
    args = PR.in_user_session(
        [str(B.venv_python(root)), "-m", spec["module"]] + list(spec.get("args") or [])
        + list(extra))
    try:
        subprocess.Popen(args, cwd=str(root), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001 — a failed launch still leaves the DM
        log("could not open the %s sign-in window: %s"
            % (spec["name"], type(e).__name__))
        return False
    _remember(system)
    log("opened the %s sign-in window for %s"
        % (spec["name"], PR.console_user()))
    return True


def main(argv=None) -> int:
    system = (argv or sys.argv[1:] or ["servicecloud"])[0]
    return 0 if offer(system) else 1


if __name__ == "__main__":
    sys.exit(main())
