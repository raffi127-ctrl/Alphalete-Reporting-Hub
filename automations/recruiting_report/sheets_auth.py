"""Sheets OAuth - the one-time interactive authorization that creates the
gspread token every recruiting/OPT report reads.

Why this exists as its own command: fill.py's runtime client is deliberately
NON-interactive - it never opens a browser (an unattended 4am batch that popped
a Chrome would stall every report, 2026-07-04). So the one-time consent lives
here instead. Run this ONCE on each machine that runs reports; it opens a
browser, you sign in, and it writes the token fill.py then reuses.

The token is authorized as alphaletereporting@gmail.com, scoped to spreadsheets
(Megan 2026-08-01: "just like everything else" - one service identity for every
report surface, rather than a per-machine human account).

HISTORY, because this reversed on purpose: until 2026-08-01 this said "sign in
as raffi127, NOT alphaletereporting", added with this file on 2026-07-06
(82e8c9b) on the reasoning that raffi127 holds the ~52 ICD tabs + the Tableau
Custom Views. That reasoning still has teeth - the recruiting/focus workbooks
are RESTRICTED (no link sharing) and several are owned by other people
(Alphaletemarketing, maudmiller4), so alphaletereporting only reaches them if
it has been shared in explicitly.

BEFORE re-authing a machine to this account, confirm alphaletereporting has
EDITOR (not just view - these reports write) on every sheet that machine
touches. The blocking one is the Mini Control queue sheet: a runner that can't
write its result row can no longer be driven remotely, and recovering that
needs someone physically at the machine. `lucy --machine "<name>" sheets_whoami`
reports what the machine's current token can actually open.

Token: ~/.config/recruiting-report/oauth-token.json  (gitignored, NEVER commit)
Reuses the same OAuth client (oauth-client.json) the installer drops in.

One-time authorization (interactive - opens a browser):

  python -m automations.recruiting_report.sheets_auth
"""
from __future__ import annotations

from pathlib import Path

# Mirror fill.py exactly (kept local so this script imports nothing heavy -
# fill.py pulls in gspread etc. and resolves the sheet config at import time).
# Kept in step with fill.SCOPES -- consented here, used there, so a scope
# in one and not the other is a token that passes this check and then 403s
# in a run. `drive.file` reaches only files this app made or somebody opened
# with it, never the rest of the Drive.
SHEETS_SCOPES = ["https://www.googleapis.com/auth/spreadsheets",
                 "https://www.googleapis.com/auth/drive.file"]
SHEETS_ACCOUNT = "alphaletereporting@gmail.com"   # the shared reporting identity
# The reception computer's browser only knows this one. It edits the sales
# board, the OBCL, the Hub activity log and AUTOMATION MASTER (Megan, 2026-12-24).
RECEPTION_ACCOUNT = "alphaletereception@gmail.com"

_CONFIG_DIR = Path.home() / ".config" / "recruiting-report"
OAUTH_CLIENT_PATH = _CONFIG_DIR / "oauth-client.json"
OAUTH_TOKEN_PATH = _CONFIG_DIR / "oauth-token.json"


WRONG_ACCOUNT = "WRONG_ACCOUNT: that Google account can't open the team's Sheets"
HUB_WAIT_SECONDS = 300


def sign_in_from_hub(check_sheet: str) -> tuple[bool, str]:
    """The Hub's Sign in to Google button: (worked, what to tell the person).

    Runs this module as its own process, so the port it listens on and the
    Google libraries never live inside the Hub's server."""
    import subprocess
    import sys
    try:
        p = subprocess.run(
            [sys.executable, "-m", "automations.recruiting_report.sheets_auth",
             "--timeout", str(HUB_WAIT_SECONDS), "--check-sheet", check_sheet,
             "--pick-account"],
            cwd=str(Path(__file__).resolve().parents[2]),
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=HUB_WAIT_SECONDS + 60)
    except subprocess.TimeoutExpired:
        return False, "The sign-in wasn't finished in time. Click the button to try again."
    if p.returncode == 0:
        return True, "Signed in to Google. Click Run Again."
    out = (p.stdout or "") + (p.stderr or "")
    if "WRONG_ACCOUNT" in out:
        return False, ("That Google account can't open the team's Sheets. Click "
                       f"the button again and choose {SHEETS_ACCOUNT} (or "
                       f"{RECEPTION_ACCOUNT} on the reception computer).")
    if "WSGITimeoutError" in out:
        return False, "The sign-in wasn't finished in time. Click the button to try again."
    if "access_denied" in out:
        return False, "Google access wasn't allowed. Click the button again, then click Allow."
    last = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip()), "no details")
    return False, f"The Google sign-in didn't work: {last}"


def authorize(timeout_seconds: int | None = None,
              check_sheet: str | None = None,
              pick_account: bool = False) -> None:
    """Run the one-time interactive OAuth flow and save the Sheets token.

    Opens the default browser; sign in as alphaletereporting@gmail.com and approve the
    spreadsheets scope. Writes the token to OAUTH_TOKEN_PATH so fill.py (and
    every report through it) can read/refresh it non-interactively afterward.

    `timeout_seconds` gives up on a page nobody finishes. `check_sheet` is a
    spreadsheet id the new sign-in must be able to open BEFORE it replaces the
    saved one, so picking the wrong Google account can't break a computer.
    `pick_account` shows Google's account list instead of suggesting one.
    """
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not OAUTH_CLIENT_PATH.exists():
        raise RuntimeError(
            f"OAuth client not found at {OAUTH_CLIENT_PATH}. The installer "
            "normally drops it in - re-run the installer, or ask Megan for "
            "oauth-client.json and save it there.")

    flow = InstalledAppFlow.from_client_secrets_file(
        str(OAUTH_CLIENT_PATH), SHEETS_SCOPES)
    # port=0 = pick a free loopback port (Desktop clients allow loopback).
    # login_hint pre-selects the account; prompt='consent' forces the grant so
    # a refresh_token is always issued (fill.py refreshes off it later).
    creds = flow.run_local_server(
        port=0,
        timeout_seconds=timeout_seconds,
        **({"prompt": "select_account consent"} if pick_account else
           {"prompt": "consent", "login_hint": SHEETS_ACCOUNT}),
        authorization_prompt_message=(
            "Opening your browser to authorize Google Sheets access.\n"
            f"-> Sign in as {SHEETS_ACCOUNT} and approve the Sheets scope.\n"
            "If it doesn't open, copy this URL into your browser:\n{url}"),
        success_message=(
            "Done - you can close this tab and go back to the Hub."),
    )

    granted = set(creds.scopes or [])
    if not granted.issuperset(SHEETS_SCOPES):
        raise RuntimeError(
            f"Authorization came back without the spreadsheets scope "
            f"(got {granted or 'none'}). Re-run and approve the Sheets permission.")

    if check_sheet:
        import gspread
        try:
            gspread.authorize(creds).open_by_key(check_sheet)
        except PermissionError as e:
            raise RuntimeError(WRONG_ACCOUNT) from e

    OAUTH_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    OAUTH_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    acct = getattr(creds, "account", "") or ""
    print(f"OK - Saved Sheets token to {OAUTH_TOKEN_PATH}"
          + (f"  (account: {acct})" if acct else ""))
    print("  Scopes:", ", ".join(sorted(granted)))
    print("  This machine can now run reports.")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Sign this computer in to Google Sheets.")
    ap.add_argument("--timeout", type=int, default=None)
    ap.add_argument("--check-sheet", default=None)
    ap.add_argument("--pick-account", action="store_true")
    a = ap.parse_args()
    authorize(timeout_seconds=a.timeout, check_sheet=a.check_sheet,
              pick_account=a.pick_account)
