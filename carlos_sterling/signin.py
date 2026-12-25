"""Carlos's own Sterling sign-in, on his office computer (the relay machine).

SEPARATE FROM automations/icd_alerts/sterling_* ON PURPOSE (Carlos 2026-12-25):
its own folder on the Mac, its own saved login, its own browser profile. This
file and status.py ride along in agent_files.txt so they reach his Mac with
nobody there; office_jobs only ever calls them for his office. The click path
was learned from sterling_send.py and is copied here, not imported, so a change
to one never changes the other.

    signin.py --setup    a person is at the Mac: asks for the login, signs in
    signin.py --check    nobody is there: hidden sign-in with the saved login

SENDS NOTHING. It signs in, says whether it worked, and closes.

ONE SESSION PER USERNAME. Sterling offers to disconnect whoever is already
signed in. --setup asks the person first; --check always leaves them alone.

The login is saved on this Mac only (0600) and never printed or reported.
Python 3.9-safe.
"""
import argparse
import datetime as dt
import email
import email.utils
import imaplib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home() / ".carlos-sterling"
CREDS = HOME / "login.json"
PROFILE = HOME / "chrome-profile"
SNAPS = HOME / "snapshots"
LUCY_APP = Path.home() / ".lucy-reports" / "app"

LOGIN_URL = ("https://auth.sterlingcheck.app/oauth2/login"
             "?client_id=15smt5dkm826r0lbofg6c67loq")
PORTALS = ("secure.sterlingdirect.com", "sterlingcheck.app/dashboard")
CODE_SCREEN = "we just sent you a verification code"
IN_USE = "multiple user alert"
SENDER, SUBJECT = "noreply@us.fadv.co", "Authentication Request"
STEP_MS = 30000
CODE_WAIT_S = 180
STAGE = "probe-carlos-sterling"


class Stop(RuntimeError):
    """Could not go on. The message is what the person reads."""


class Cancelled(Exception):
    """They pressed Cancel."""


def say(msg=""):
    print(msg, flush=True)


# --- questions on the screen -------------------------------------------------
def _quote(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def _dialog(body):
    p = subprocess.run(
        ["osascript", "-e", "with timeout of 86400 seconds\n"
         'tell application "System Events"\nactivate\n%s\nend tell\nend timeout' % body],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        err = p.stderr.decode("utf-8", "replace")
        if "-128" in err:
            raise Cancelled()
        raise Stop("could not show a question box: %s" % err.strip()[:200])
    return p.stdout.decode("utf-8", "replace").rstrip("\n")


def ask(prompt, hidden=False):
    return _dialog('display dialog %s default answer "" with title "Carlos Setup" '
                   'buttons {"Cancel", "OK"} default button "OK"%s\n'
                   "return text returned of result"
                   % (_quote(prompt), " with hidden answer" if hidden else ""))


def yes_no(prompt, yes, no):
    return _dialog('display dialog %s with title "Carlos Setup" buttons {%s, %s} '
                   "default button 1\nreturn button returned of result"
                   % (_quote(prompt), _quote(no), _quote(yes))) == yes


def tell(msg):
    """A box with only OK. Waits until it is pressed."""
    _dialog('display dialog %s with title "Carlos Setup" buttons {"OK"} default button 1'
            % _quote(msg))


# --- the saved login ---------------------------------------------------------
def load_creds(path=None):
    try:
        d = json.loads((path or CREDS).read_text())
    except (OSError, ValueError):
        return {}
    return d if d.get("username") and d.get("password") else {}


def save_creds(d, path=None):
    path = path or CREDS
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.unlink(missing_ok=True)
    # Private from the first byte: created 0600, never chmod'ed afterwards.
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    os.replace(str(tmp), str(path))


def ask_creds():
    d = {"username": ask("Your Sterling User ID (the one you sign in with):").strip()}
    d["password"] = ask("Your Sterling password. It is saved on this computer only:",
                        hidden=True)
    if not (d["username"] and d["password"]):
        raise Stop("the User ID or password was left blank")
    if yes_no("Can this computer read Sterling's login codes from your Gmail by itself?\n\n"
              "It needs a Gmail app password (16 letters, from "
              "myaccount.google.com/apppasswords). Choose Later to type the code "
              "yourself today.", "Yes, I have one", "Later"):
        d.update(ask_gmail())
    return d


def ask_gmail():
    """Checked with Gmail before Sterling opens. {} = type codes by hand."""
    while True:
        address = ask("The Gmail address Sterling sends codes to:").strip()
        # Google shows it as 4 groups, and copies odd spaces along with them.
        word = re.sub(r"\s", "", ask(
            "The 16-letter Gmail app password.\n\nNot your normal Gmail password:",
            hidden=True))
        if not re.fullmatch(r"[A-Za-z]{16}", word):
            why = "An app password is exactly 16 letters. That was something else."
        else:
            box = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
            try:
                box.login(address, word)
                return {"gmail": address, "gmail_app_password": word}
            except imaplib.IMAP4.error:
                why = ("Gmail did not accept that. The app password has to be made "
                       "while signed in to that same Gmail address.")
            finally:
                try:
                    box.logout()
                except Exception:  # noqa: BLE001
                    pass
        if not yes_no(why, "Try again", "Type codes myself"):
            return {}


# --- the emailed code --------------------------------------------------------
def code_in(raw, since):
    """The six digits in one raw code email, or "" if it is older than since."""
    m = email.message_from_bytes(raw)
    try:
        sent = email.utils.parsedate_to_datetime(m.get("Date", ""))
    except (TypeError, ValueError):
        return ""
    if sent is None or sent.tzinfo is None or sent < since:
        return ""
    if email.utils.parseaddr(m.get("From", ""))[1].lower() != SENDER:
        return ""
    for part in m.walk():
        if part.get_content_maintype() != "text":
            continue
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        hit = re.search(r"authentication code is\D{0,40}?(\d{6})\b", re.sub(r"<[^>]+>", " ", text))
        if hit:
            return hit.group(1)
    return ""


def gmail_code(address, app_password, since, wait_s=CODE_WAIT_S):
    """Newest Sterling code sent since `since`. Read-only: marks nothing read."""
    since = since.replace(microsecond=0) - dt.timedelta(seconds=5)
    end = time.time() + wait_s
    while True:
        box = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
        try:
            box.login(address, app_password)
            # ALL MAIL, not INBOX: his filter files Sterling's mail past the inbox.
            _, folders = box.list()
            every = [f.decode().split(' "/" ')[-1] for f in folders if b"\\All" in f]
            box.select(every[0] if every else "INBOX", readonly=True)
            day = (since - dt.timedelta(days=1)).strftime("%d-%b-%Y")
            _, ids = box.search(None, "FROM", '"%s"' % SENDER,
                                "SUBJECT", '"%s"' % SUBJECT, "SINCE", day)
            for i in reversed(ids[0].split()[-5:]):
                _, got = box.fetch(i, "(BODY.PEEK[])")
                code = code_in(got[0][1], since)
                if code:
                    return code
        finally:
            try:
                box.logout()
            except Exception:  # noqa: BLE001
                pass
        if time.time() > end:
            raise Stop("Sterling's code never showed up in Gmail")
        time.sleep(8)


# --- the browser -------------------------------------------------------------
def on_portal(url):
    host_path = re.sub(r"^https?://", "", url or "").split("?")[0]
    return any(host_path.startswith(p) for p in PORTALS)


def body(page):
    try:
        return (page.inner_text("body") or "").lower()
    except Exception:  # noqa: BLE001 -- mid-navigation
        return ""


def snap(page, step):
    """A picture of where it stopped. Never of the login page: it has the login."""
    if "auth.sterlingcheck.app" in page.url:
        return
    try:
        SNAPS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SNAPS / ("%s-%s.png" % (time.strftime("%Y%m%d-%H%M%S"), step))))
    except Exception:  # noqa: BLE001
        pass


def open_login(page):
    page.goto(LOGIN_URL, timeout=STEP_MS)
    page.wait_for_timeout(2500)
    deny = page.get_by_role("button", name="Deny Non-Essential")
    if deny.count() and deny.first.is_visible():
        deny.first.click()


def enter_login(page, creds):
    user = page.get_by_label("User ID / Email")
    user.wait_for(timeout=STEP_MS)
    page.wait_for_timeout(1000)
    if user.is_enabled():
        user.fill(creds["username"])
        page.get_by_role("button", name="Continue").click()
    elif (user.input_value() or "").strip().lower() != creds["username"].lower():
        raise Stop("Sterling remembers a different user on this computer")
    page.get_by_label("Password").fill(creds["password"], timeout=STEP_MS)
    page.get_by_role("button", name="Sign In").click()


def enter_code(page, code):
    boxes = page.locator("input:visible")
    if not boxes.count():
        raise Stop("Sterling's code boxes did not show")
    boxes.first.click()
    page.keyboard.type(code, delay=80)
    page.get_by_role("button", name="Continue").click()


def handle_in_use(page, attended):
    for _ in range(8):
        if IN_USE in body(page):
            break
        page.wait_for_timeout(1000)
    else:
        return
    if not (attended and yes_no("Someone is already signed in to Sterling with this User ID. "
                                "Signing in here will sign them out. Go ahead?",
                                "Sign them out", "Stop")):
        raise Stop("someone else is signed in with this User ID -- left them alone")
    page.get_by_role("button", name="Yes", exact=True).first.click()
    page.wait_for_timeout(4000)
    if IN_USE in body(page):
        raise Stop("Sterling still says the User ID is in use")


def sign_in(page, creds, attended):
    open_login(page)
    if not on_portal(page.url):
        since = dt.datetime.now(dt.timezone.utc)
        enter_login(page, creds)
        for _ in range(60):
            page.wait_for_timeout(500)
            if on_portal(page.url) or CODE_SCREEN in body(page):
                break
        else:
            raise Stop("Sterling did not accept the login (wrong User ID or password?)")
        if not on_portal(page.url):
            if creds.get("gmail_app_password"):
                say("  Getting the code from Gmail...")
                try:
                    code = gmail_code(creds["gmail"], creds["gmail_app_password"], since)
                except Exception as e:  # noqa: BLE001
                    if not attended:
                        raise Stop("could not get the code from Gmail (%s)" % type(e).__name__)
                    code = ask("Gmail didn't give up the code. Type the 6 digits "
                               "Sterling emailed you:").strip()
            elif attended:
                code = ask("Sterling just emailed you a 6-digit code. Type it here:").strip()
            else:
                raise Stop("Sterling wants a code and no Gmail app password is saved")
            enter_code(page, code)
            try:
                page.wait_for_url(on_portal, timeout=STEP_MS)
            except Exception:  # noqa: BLE001
                raise Stop("Sterling did not accept the code")
    handle_in_use(page, attended)
    if not on_portal(page.url):
        raise Stop("signed in, but Sterling's home page did not open")


def run(creds, attended):
    from patchright.sync_api import sync_playwright
    PROFILE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), headless=not attended, args=["--disable-sync"])
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            sign_in(page, creds, attended)
        except Exception:
            snap(page, "stopped")
            raise
        finally:
            ctx.close()


# --- telling Carlos's Claude how it went -------------------------------------
def report(summary, stage=STAGE):
    """One line on the sheet this Mac already reports to. No login, no names."""
    try:
        sys.path.insert(0, str(LUCY_APP))
        from automations.icd_alerts import config, relay
        mine = [r["office_key"] for r in config.enrollments()
                if str(r["office_key"]).lower() in ("carlos", "carlos-b2batt")]
        return bool(mine) and relay.report_fault(stage, summary, office_key=mine[0])
    except Exception:  # noqa: BLE001 -- the sign-in result matters, not the note
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Carlos's Sterling sign-in. Sends nothing.")
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--setup", action="store_true")
    how.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.setup:
            creds = ask_creds()
            say("  Opening Sterling. Please don't click in that window...")
            run(creds, attended=True)
            save_creds(creds)          # only a login that worked is kept
        else:
            creds = load_creds()
            if not creds:
                raise Stop("no Sterling login is saved here yet")
            run(creds, attended=False)
    except Cancelled:
        say("  Stopped. Nothing was saved.")
        return 1
    except Exception as e:  # noqa: BLE001
        # A browser error can quote what was being typed: only our words go out.
        why = str(e) if isinstance(e, Stop) else "unexpected %s" % type(e).__name__
        say("  NOT SIGNED IN: %s" % why)
        report("sterling sign-in failed (%s): %s" % ("setup" if a.setup else "check", why))
        return 1
    say("  ALL SET. This computer can sign in to your Sterling. Nothing was sent.")
    auto = "gmail codes on" if creds.get("gmail_app_password") else "codes typed by hand"
    if not report("sterling sign-in ok (%s), %s" % ("setup" if a.setup else "check", auto)):
        say("  (It couldn't report back, so let Claude know it worked.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
