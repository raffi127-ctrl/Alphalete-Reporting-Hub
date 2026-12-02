"""Put the Credico ARC login on this machine, without it passing through anything.

    python -m automations.commission_sheet.set_credico_login
    python -m automations.commission_sheet.set_credico_login --push "Lucy 4"

For the Wednesday Spectrum pull (Maud 2026-12-02): arc.credico.com's sign-in
lasts 14 days, so the job on the mini signs in by itself with this login.

Asks for the username (Enter keeps the one already on file), then the password
twice at a hidden prompt (a macOS dialog when there's no terminal), and writes
~/.config/recruiting-report/credico-creds.json at mode 600. The password is
never echoed, never an argument, never printed — not even its length — so it
never lands in shell history, a log, a sheet or a chat. --push hands the file
to a runner through mini_control's redacted transit (push_cred_file), the same
way as the SaraPlus login. The repo is public: the file is outside it.
"""
from __future__ import annotations

import argparse
import getpass
import json
import platform
import stat
import subprocess
import sys
from pathlib import Path

CREDS_PATH = Path.home() / ".config" / "recruiting-report" / "credico-creds.json"
CRED_KEY = "credico-creds"


def _ask_dialog(prompt: str, *, hidden: bool, default: str = "") -> str:
    script = (
        'set r to display dialog %s default answer %s%s '
        'with title "Credico login" buttons {"Cancel","OK"} default button "OK"\n'
        'return text returned of r'
    ) % (json.dumps(prompt), json.dumps(default),
         " with hidden answer" if hidden else "")
    try:
        out = subprocess.run(["/usr/bin/osascript", "-e", script],
                             capture_output=True, text=True, timeout=300)
    except Exception:  # noqa: BLE001
        return ""
    return out.stdout.rstrip("\n") if out.returncode == 0 else ""


def ask(prompt: str, *, hidden: bool, default: str = "") -> str:
    """Terminal prompt when there is a terminal, a dialog when there isn't."""
    try:
        tty = sys.stdin.isatty()
    except Exception:  # noqa: BLE001
        tty = False
    if tty:
        if hidden:
            return getpass.getpass(prompt + ": ")
        shown = "%s [%s]: " % (prompt, default) if default else prompt + ": "
        return input(shown).strip() or default
    if platform.system() == "Darwin":
        return _ask_dialog(prompt, hidden=hidden, default=default) or default
    raise RuntimeError("no terminal to ask on — run this in a Terminal window.")


def load():
    """(username, password) from the file, or (None, None)."""
    try:
        d = json.loads(CREDS_PATH.read_text(encoding="utf-8"))
        return d.get("username") or None, d.get("password") or None
    except Exception:  # noqa: BLE001 — no file / bad json: none
        return None, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--push", metavar="MACHINE",
                    help='queue it onto a runner afterwards, e.g. --push "Lucy 4"')
    args = ap.parse_args(argv)

    user = ask("Credico ARC username", hidden=False, default=load()[0] or "")
    if not user:
        print("no username given — nothing written.")
        return 1
    pw = ask("Credico ARC password for %s" % user, hidden=True)
    if not pw:
        print("no password given (cancelled?) — nothing written.")
        return 1
    if ask("Type it once more to be sure", hidden=True) != pw:
        print("the two didn't match — nothing written.")
        return 1

    CREDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CREDS_PATH.write_text(json.dumps({"username": user, "password": pw}), encoding="utf-8")
    try:
        CREDS_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)   # 0600, this user only
    except OSError:                                    # Windows: ACLs, not modes
        pass
    print("wrote %s for %s" % (CREDS_PATH, user))

    if args.push:
        from automations.day_orchestrator import mini_control as mc
        ok, msg = mc._action_push_cred_file("%s %s" % (CRED_KEY, args.push))
        print(("pushed: " if ok else "push FAILED: ") + msg)
        return 0 if ok else 1
    print('Next: lucy push_cred_file %s "Lucy 4"' % CRED_KEY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
