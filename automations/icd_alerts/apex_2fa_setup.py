"""Set Apex up so Lucy can sign in by herself. ONCE, with the owner at the Mac.

    python -m automations.icd_alerts.apex_2fa_setup

WHAT THE OWNER DOES (about 5 minutes):
  1. types his Apex user name and password in two boxes (saved on this Mac
     only -- apex_login.CREDS_PATH, readable by this Mac's user only);
  2. types the text-message code Apex sends him, in Lucy's Apex window,
     like any sign-in;
  3. presses "Verify" on Apex's "Configure authenticator app" page, where
     Lucy has already typed the code in for him;
  4. adds Apex to Google Authenticator on his phone (Lucy shows him the key),
     so HE can still sign in by hand once the app code is on;
  5. takes a photo of the backup codes Apex shows, and keeps it.

WHAT LUCY DOES: opens that page, reads the key Apex prints on it (the same key
a phone app would scan), makes the code from it, and after Verify saves the
key with the login. Then she proves it in a separate, empty browser: signs in
alone, password + her own code, and says so.

The CHANGE to Apex (turning the app on) is pressed by the owner, not Lucy.
The window watches under the lock (apex_guard "watch"): nothing is stopped --
it is the owner's own hands -- but every request that is not a read is
written down, so the sign-in requests Lucy's own sign-in needs are on record.
The proof sign-in runs under the lock in "block" mode, like every Lucy run.
"""
from __future__ import annotations

import datetime as dt
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
from typing import Tuple

from automations.icd_alerts import apex_login as L

ENABLE_PATH = "Identity/Account/Manage/EnableAuthenticator"
SIGNIN_WAIT_S = 300
VERIFY_WAIT_S = 300

# The bar on top of the window says, at every moment, wait or act (Eve
# 2026-11-23: "que Lucy avise las esperas... lo más sencillo posible").
# RED = Lucy is working, hands off. GREEN = your turn, do exactly this.
WAIT = "WAIT -- DON'T TOUCH ANYTHING"
WAIT_DETAIL = ("Lucy is working. When it is your turn this bar turns green "
               "and tells you what to do.")
TURN_CODE = "YOUR TURN: TYPE THE CODE FROM YOUR PHONE"
TURN_CODE_DETAIL = ("Apex just texted it to you. Type it in the box below and "
                    "press the button. Then wait.")
TURN_VERIFY = "YOUR TURN: PRESS THE BLUE \"VERIFY\" BUTTON"
TURN_VERIFY_DETAIL = "Only that -- Lucy already typed the code. Then wait."
TURN_PHOTO = "YOUR TURN: TAKE A PHOTO OF THESE CODES"
TURN_PHOTO_DETAIL = "With your phone. Then press OK in Lucy's small box."
PROOF_DETAIL = ("Lucy is testing that she can sign in by herself. "
                "This window closes by itself in about a minute.")

ASK_USER = ("Lucy will sign into Apex by herself for your weekly PNL.\n\n"
            "Your Apex user name:")
ASK_PASSWORD = "Your Apex password (saved on this computer only):"
SAY_TEXT_CODE = ("Apex is sending you a text-message code.\n\n"
                 "Press OK, then type the code in the Apex window.")
SAY_VERIFY = ("Lucy already typed the code in.\n\n"
              "Press OK, then press the blue \"Verify\" button in the Apex window. "
              "Then wait.")
SAY_BACKUP = ("Apex is showing backup codes.\n\n"
              "Take a photo of them with your phone and keep it. "
              "Press OK when you have it.\n\n"
              "Then a new window opens for about a minute while Lucy tests "
              "her sign-in. Don't touch it -- it closes by itself.")
# THE OWNER NEEDS THE CODE TOO. Once the app code is on, Apex asks for it on
# EVERY sign-in, his included. Jairo 2026-12-01, the same afternoon his setup
# went through: "I now can only log into apex with an Authenticator, how can
# I have access to that code?" -- the key lived only in Lucy's file. So right
# after Verify, Lucy shows him the key to type into his phone. Same key, same
# codes: Lucy keeps working.
#     python -m automations.icd_alerts.apex_2fa_setup --phone
# shows the same box again (an owner who set up before this step, or a new
# phone).
TURN_PHONE = "YOUR TURN: ADD APEX TO YOUR PHONE"
TURN_PHONE_DETAIL = "Follow Lucy's small box. Then press OK in it."
SAY_PHONE = ("One more step, so YOU can sign into Apex too. "
             "You only do this once.\n\n"
             "1. On your phone, get the free app Google Authenticator "
             "(App Store or Play Store).\n"
             "2. In the app, tap +, then \"Enter a setup key\".\n"
             "3. Name: Apex\n"
             "    Key: %s\n"
             "4. Save.\n\n"
             "From now on, every time you sign into Apex: type your email and "
             "password like always, then Apex asks for a 6-number code -- "
             "open the app and type the numbers it shows next to \"Apex\".\n\n"
             "Press OK when it's in your phone.")
SAY_PHONE_NO_KEY = ("Apex is not set up on this computer yet, so there is no "
                    "key to show. Lucy's team will look at it.")


def phone_text(key: str) -> str:
    """The box with the key in groups of 4, easy to type on a phone."""
    k = L.clean_key(key).rstrip("=")
    return SAY_PHONE % " ".join(k[i:i + 4] for i in range(0, len(k), 4))


def show_phone_key(ask=None, wait_s=None) -> int:
    """--phone: the key box alone, from the saved login."""
    wait_s = BACKUP_WAIT_S if wait_s is None else wait_s
    if ask is None:
        from automations.icd_alerts import dialogs as ask
    login = L.creds()
    if not login:
        say(ask, SAY_PHONE_NO_KEY, error=True, wait_s=wait_s)
        return 1
    say(ask, phone_text(login["totp_key"]), wait_s=wait_s)
    return 0


SAY_DONE = "Done. Lucy signed into Apex by herself. Nothing else to do."
SAY_SAVED_NOT_PROVEN = ("Saved. Lucy could not prove the sign-in yet -- "
                        "she will try again later. Nothing else to do.")


def _verified(page) -> bool:
    """Off the configure page = Apex took the code (it moves on to the backup
    codes, or back to the 2-step page)."""
    try:
        return ENABLE_PATH.lower() not in page.url.lower()
    except Exception:  # noqa: BLE001
        return False


# Apex's own red text on the configure page ("Verification code is invalid.")
# -- ASP.NET Identity puts it in these.
_ERROR_TEXT = ('.validation-summary-errors, .text-danger:visible, '
               '[role="alert"]:visible, .alert-danger:visible')


def _verify_miss(guard, page) -> str:
    """Why Verify did not go through, for the alert: did HE press it (the
    watch guard writes down every POST to the configure page), and what red
    text Apex shows. Jairo 2026-12-01 09:10: 'Verify not pressed' could have
    been either, and only his Mac knew."""
    try:
        sent = sum(n for k, n in guard.stopped.items()
                   if k.startswith("POST ")
                   and ENABLE_PATH.lower() in k.lower())
    except Exception:  # noqa: BLE001
        sent = 0
    errs = []
    try:
        for t in page.locator(_ERROR_TEXT).all_inner_texts():
            t = " ".join(t.split())
            if t and t not in errs:
                errs.append(t)
    except Exception:  # noqa: BLE001
        pass
    if not sent:
        return "Verify not pressed in 5 min"
    note = "Verify pressed %d time%s but Apex did not take it" % (
        sent, "" if sent == 1 else "s")
    return note + (" -- Apex says: '%s'" % " / ".join(errs)[:200] if errs
                   else " -- no error text on the page")


def _screen(page) -> str:
    """What the owner's screen showed when it went wrong, as words for the
    alert: the page, its headings/buttons/boxes (L.where never reads what is
    typed) and Apex's red text. So nobody has to ask the owner for a
    screenshot (Eve 2026-12-01: Jairo's photo found the missing password in
    minutes, after a day of guessing). The 2FA key is never in it."""
    out = L.where(page, limit=260)
    try:
        red = []
        for t in page.locator(_ERROR_TEXT).all_inner_texts():
            t = " ".join(t.split())
            if t and t not in red:
                red.append(t)
        if red:
            out += "; red text: '%s'" % "' / '".join(red)[:160]
    except Exception:  # noqa: BLE001
        pass
    return out


def _add_screen(end, page) -> None:
    """On any ending but DONE, put the screen into the alert line. Never
    raises: the window still has to close."""
    try:
        if page is None or str(end[0]).startswith("DONE") or "[screen:" in end[0]:
            return
        end[0] = "%s [screen: %s]" % (end[0], _screen(page))
    except Exception:  # noqa: BLE001
        pass


def _fill_configure(page, pwd: str, key: str) -> None:
    """Type everything Apex's configure page asks for, so the owner only
    presses Verify. Apex's page has a "Current password" box above the code
    (Jairo's screenshot 2026-12-01 10:08: he pressed Verify and Apex said
    "Password is required." -- Lucy had typed only the code). The password box
    is filled only when the page has one, and again after a refused Verify
    reloads the page empty."""
    try:
        pw = page.locator(L._PASS).first
        if pw.count() and not pw.input_value():
            pw.fill(pwd)
    except Exception:  # noqa: BLE001 -- no password box on this page
        pass
    page.locator(L._CODE).first.fill(L.fresh_code(key, sleep=_waiter(page)))


def _waiter(page):
    """A sleep that keeps the guard answering (see the BIG_WINDOW note):
    fresh_code may wait a few seconds for the next code, and a time.sleep
    there would hold the owner's Verify click."""
    return lambda secs: page.wait_for_timeout(int(secs * 1000))


def _fill_user_pass(page, user: str, pwd: str, log=print) -> None:
    """Best effort: if the form is not what we expect, the owner types it."""
    try:
        u = page.locator(L._USER).first
        u.wait_for(state="visible", timeout=20_000)
        u.fill(user)
        pw = page.locator(L._PASS).first
        if not pw.count() or not pw.is_visible():
            L._submit(page, u)
            pw.wait_for(state="visible", timeout=20_000)
        pw.fill(pwd)
        page.wait_for_timeout(L.PRE_SUBMIT_WAIT_S * 1000)
        L._submit(page, pw)
    except Exception as e:  # noqa: BLE001
        log("  (could not fill the sign-in form: %s -- type it in the window)"
            % type(e).__name__)


def prove(p, login, log=print) -> bool:
    """Sign in alone in an EMPTY browser, under the lock."""
    from automations.icd_alerts import apex_guard as G
    browser = p.chromium.launch(headless=False)
    try:
        ctx = browser.new_context(**G.launch_args())
        guard = G.install(ctx, "block")
        from automations.shared import browser_banner
        browser_banner.attach(ctx, WAIT, PROOF_DETAIL)
        try:
            ok, step = L.sign_in(ctx.new_page(), login, log=log)
            log("  proof sign-in: %s" % step)
            return ok
        finally:
            guard.save()
    finally:
        browser.close()


# HOW EACH TRY ENDED, to Eve + Megan (Eve 2026-11-23: two setup windows
# opened for Jairo, nothing got done, and from here nobody could tell why --
# the answer sat in a log on his Mac). One line per try, as fault stage
# SETUP_STAGE; post.notify_faults DMs it to the approvers only, never the
# owner or a channel. The time is in the line so each try is its own row
# (the relay folds identical lines into one, already-posted row).
SETUP_STAGE = "apex-setup"


def _office_key() -> str:
    try:
        from automations.icd_alerts import config as C
        from automations.icd_alerts import pnl
        for rec in C.active_enrollments():
            if rec.get("office_key") in pnl.APEX_SETUP_KEYS:
                return rec["office_key"]
    except Exception:  # noqa: BLE001
        pass
    return ""


# NOT EVERY HOUR (Eve 2026-11-30: 'resultan spam... que si Jairo hace algo y
# progresa la situacion nos avise y sino que nos avise solo una vez al día o
# dos maximo'). pnl reopens the finish window every hour, and every try that
# ends the same way ("Use Authenticator" not pressed) used to DM again. Now:
# a DIFFERENT ending (progress, a crash, DONE) is told right away; the SAME
# ending again is told at most TOLD_PER_DAY times a day, TOLD_GAP_H apart.
TOLD_PER_DAY = 2
TOLD_GAP_H = 6
_TOLD_PATH = None   # set lazily: config.APP_DIR / "apex_setup_told.json"


def _told_path():
    if _TOLD_PATH is not None:
        return _TOLD_PATH
    from automations.icd_alerts import config as C
    return C.APP_DIR / "apex_setup_told.json"


def worth_telling(what: str, now=None) -> bool:
    """True when this ending should reach Eve + Megan, and writes it down.
    Never raises: unreadable state = tell."""
    import json
    now = now or dt.datetime.now()
    path = _told_path()
    try:
        s = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 -- first time, or a bad file
        s = {}
    today = now.date().isoformat()
    # the [screen: ...] tail can differ run to run; the ending is the part before
    base = lambda w: str(w or "").split(" [screen:")[0]
    same = base(s.get("what")) == base(what)
    if same:
        n = int(s.get("n_today") or 0) if s.get("day") == today else 0
        last = float(s.get("at") or 0)
        if n >= TOLD_PER_DAY or (now.timestamp() - last) < TOLD_GAP_H * 3600:
            return False
    else:
        n = 0
    s = {"what": what, "day": today, "n_today": n + 1,
         "at": now.timestamp()}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(s), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return True


def tell_us(what: str, log=print, detail: str = "") -> None:
    """Best effort, never raises: the telling is never the work."""
    try:
        if not worth_telling(what):
            if log:
                log("  (Apex setup: same ending as before -- not told again "
                    "yet: %s)" % what)
            return
        from automations.icd_alerts import relay as R
        R.report_fault(SETUP_STAGE, "Apex setup %s: %s"
                       % (dt.datetime.now().strftime("%H:%M"), what),
                       detail=detail, office_key=_office_key(), log=log)
    except Exception:  # noqa: BLE001
        pass


def crash_line(where: str, e: BaseException) -> Tuple[str, str]:
    """(summary, detail) for a crash. The summary carries the error's first
    line: "finish crashed (Error)" alone told us nothing (Jairo 2026-11-25,
    13:32) -- the helper runs with no console, so the traceback was gone."""
    first = (str(e).strip().splitlines() or [""])[0][:160]
    summary = "%s crashed (%s%s)" % (where, type(e).__name__,
                                     ": " + first if first else "")
    detail = "".join(traceback.format_exception(type(e), e, e.__traceback__))
    return summary, detail[-1500:]


# THE PROFILE CAN STILL BE BUSY. pnl's hourly check reads Apex headless in this
# same profile, closes it, and opens this window a second later -- Chrome can
# still be letting go of the profile then. Jairo's finish window crashed in 3
# seconds that way (2026-11-25 13:32), right after the check. Wait it out.
LAUNCH_TRIES = 4
LAUNCH_WAIT_S = 10


def _ancestors():
    """This process and its parents (the sudo/launchctl that started it carry
    the module name too -- ending one of those would end this window)."""
    mine, pid = {os.getpid()}, os.getppid()
    for _ in range(10):
        if pid <= 1 or pid in mine:
            break
        mine.add(pid)
        try:
            pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)],
                                     stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL,
                                     timeout=10).stdout.decode().strip() or 0)
        except Exception:  # noqa: BLE001
            break
    return mine


def _pgrep(pattern: str, skip=frozenset()):
    try:
        out = subprocess.run(["pgrep", "-f", "--", pattern],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=10).stdout.decode()
    except Exception:  # noqa: BLE001 -- no pgrep: nothing found
        return []
    return [int(x) for x in out.split() if x.isdigit() and int(x) not in skip]


def free_profile(profile_dir, log=print) -> int:
    """A window from an EARLIER try still holds the profile. Jairo's Mac,
    2026-11-25: the 12:27 finish window sat on a dialog nobody clicked, kept
    Chrome open, and the 13:32 and 14:37 windows crashed into it ("Opening
    in existing browser session"). pnl only offers a window when no live one
    is on file, so whatever holds the profile now is left over: end the old
    Lucy helper and the Chrome on this profile. Mac/Linux only."""
    if os.name == "nt":
        return 0
    skip = _ancestors()
    pids = sorted(set(_pgrep("automations.icd_alerts.apex_2fa_setup", skip)
                      + _pgrep("automations.icd_alerts.apex_signin", skip)
                      + _pgrep("user-data-dir=%s" % profile_dir, skip)))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if pids:
        log("apex window: ended %d leftover process(es) on the profile" % len(pids))
    return len(pids)


def launch_window(p, profile_dir, G, log=print, tries: int = LAUNCH_TRIES,
                  wait_s: float = LAUNCH_WAIT_S, free=None):
    last = None
    free = free_profile if free is None else free
    for i in range(tries):
        try:
            return p.chromium.launch_persistent_context(
                str(profile_dir), headless=False,
                args=["--disable-sync"] + BIG_WINDOW, no_viewport=True,
                **G.launch_args())
        except Exception as e:  # noqa: BLE001 -- profile still busy: retry
            last = e
            log("apex window: launch try %d failed: %s"
                % (i + 1, (str(e).splitlines() or [""])[0][:160]))
            if i == 0:
                free(profile_dir, log=log)
            if i + 1 < tries:
                time.sleep(wait_s)
    raise last


# A box must never hold the window open. The banner in the browser already
# says whose turn it is; the box is a second voice, so it does not wait --
# except the backup-codes photo, which gets up to ten minutes.
BACKUP_WAIT_S = 600


def say(ask, body: str, error: bool = False, wait_s: float = 0):
    kw = {"error": True} if error else {}
    t = threading.Thread(target=ask.message, args=(body,), kwargs=kw,
                         daemon=True)
    t.start()
    if wait_s:
        t.join(wait_s)
    return t


def run(log=print, ask=None) -> int:
    end = ["stopped before the end, no reason recorded"]
    detail = [""]
    try:
        return _run(log, ask, end)
    except BaseException as e:  # noqa: BLE001 -- said, then raised as before
        end[0], detail[0] = crash_line("Lucy's setup", e)
        raise
    finally:
        tell_us(end[0], log=log, detail=detail[0])


def _run(log, ask, end) -> int:
    from patchright.sync_api import sync_playwright
    from automations.carlos_payroll_pull import run as AP
    from automations.icd_alerts import apex_guard as G
    from automations.icd_alerts import apex_signin as AS
    from automations.shared import browser_banner

    if ask is None:
        from automations.icd_alerts import dialogs as ask
    try:
        user = ask.text(ASK_USER).strip()
        pwd = ask.password(ASK_PASSWORD) if user else ""
    except ask.Cancelled:
        log("  Apex setup: skipped for now")
        end[0] = ("the email/password box was closed or timed out -- "
                  "nothing typed")
        return 1
    if not (user and pwd):
        log("  Apex setup: skipped -- no user name or password")
        end[0] = "the email or password box was left empty"
        return 1

    AS.APEX_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        AS.mark_open()
    except OSError:
        pass
    try:
        with sync_playwright() as p:
            ctx = launch_window(p, AS.APEX_PROFILE_DIR, G, log=log)
            guard = G.install(ctx, "watch")
            browser_banner.attach(ctx, WAIT, WAIT_DETAIL)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                maximize(page)
                page.goto(AP.APEX_URL, wait_until="domcontentloaded",
                          timeout=60_000)
                page.wait_for_timeout(4000)

                # 1. signed in, with HIS text-message code
                if not L._past_login(page):
                    _fill_user_pass(page, user, pwd, log=log)
                    browser_banner.show(page, TURN_CODE, TURN_CODE_DETAIL,
                                        browser_banner.GREEN)
                    say(ask, SAY_TEXT_CODE)
                    deadline = time.time() + SIGNIN_WAIT_S
                    while time.time() < deadline and not L._past_login(page):
                        page.wait_for_timeout(3000)
                if not L._past_login(page):
                    log("  Apex setup: nobody finished signing in")
                    end[0] = ("email + password typed, but Apex sign-in was "
                              "not finished in 5 min (text code not entered, "
                              "or wrong password)")
                    say(ask, "Nobody signed in, so nothing changed. "
                                "Lucy will ask again another day.")
                    return 1
                browser_banner.show(page, WAIT, WAIT_DETAIL)

                # 2. the configure page: read the key, type the code
                page.goto(AP.APEX_URL + ENABLE_PATH,
                          wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(3000)
                try:
                    key = L.key_from_page(page.inner_text("body", timeout=10_000))
                except ValueError:
                    log("  Apex setup: no key on the configure page (%s)"
                        % page.url.split("?")[0])
                    end[0] = ("signed in, but Lucy found no setup key on "
                              "Apex's page (%s) -- needs us"
                              % page.url.split("?")[0])
                    say(ask, "Lucy could not find the setup key on that page, "
                                "so nothing changed. Lucy's team will look at it.",
                                error=True)
                    return 1
                _fill_configure(page, pwd, key)
                filled = time.time()
                browser_banner.show(page, TURN_VERIFY, TURN_VERIFY_DETAIL,
                                    browser_banner.GREEN)
                say(ask, SAY_VERIFY)

                # 3. he presses Verify; a code that went stale is replaced
                deadline = time.time() + VERIFY_WAIT_S
                while time.time() < deadline and not _verified(page):
                    page.wait_for_timeout(2000)
                    if time.time() - filled > 25 and not _verified(page):
                        try:
                            _fill_configure(page, pwd, key)
                            filled = time.time()
                        except Exception:  # noqa: BLE001 -- page moving on
                            pass
                if not _verified(page):
                    log("  Apex setup: Verify was not pressed")
                    end[0] = ("signed in, code typed by Lucy, but Verify was "
                              "not pressed in 5 min")
                    say(ask, "Verify was not pressed, so nothing changed. "
                                "Lucy will ask again another day.")
                    return 1

                # 4. saved only now that Apex took the code
                browser_banner.show(page, WAIT, WAIT_DETAIL)
                L.save_creds(user, pwd, key)
                log("  Apex setup: the app code is on; login saved on this computer")
                browser_banner.show(page, TURN_PHONE, TURN_PHONE_DETAIL,
                                    browser_banner.GREEN)
                say(ask, phone_text(key), wait_s=BACKUP_WAIT_S)
                browser_banner.show(page, WAIT, WAIT_DETAIL)
                page.wait_for_timeout(2000)
                if "recoverycodes" in page.url.lower().replace("-", ""):
                    browser_banner.show(page, TURN_PHOTO, TURN_PHOTO_DETAIL,
                                        browser_banner.GREEN)
                    say(ask, SAY_BACKUP, wait_s=BACKUP_WAIT_S)
                    browser_banner.show(page, WAIT, WAIT_DETAIL)
            finally:
                _add_screen(end, locals().get("page"))
                guard.save()
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001
                    pass

            # 5. the proof, in an empty browser
            ok = prove(p, L.creds(), log=log)
            end[0] = ("DONE -- code app on, login saved, Lucy signed in "
                      "by herself" if ok else
                      "code app on + login saved, but Lucy's own test "
                      "sign-in did not work yet (%s)"
                      % (L._state().get("last") or "no step recorded"))
        say(ask, SAY_DONE if ok else SAY_SAVED_NOT_PROVEN)
        return 0
    finally:
        try:
            AS.APEX_SIGNIN_LOCK.unlink()
        except OSError:
            pass


# --- FINISH: Apex's own "Select a 2FA option" (Jairo, 2026-11-24) ----------
# After the setup, Lucy signed in alone but every page -- even /payrolls --
# sent her to /Identity/Account/Manage/TwoFactorAuthentication, "Select a 2FA
# option: Use Authenticator / Use SMS". Apex wants that button pressed once on
# the account; the setup had gone straight to the configure page. Pressing it
# changes the OWNER's account, so HE presses it (Eve 2026-11-24, with Jairo
# there ~5 min). Lucy signs in with the saved login, opens that page, and if
# Apex then shows the configure page she types the code and he presses Verify;
# a key different from the saved one is saved only after Verify.
TWO_FA_PATH = "Identity/Account/Manage/TwoFactorAuthentication"
PICK_WAIT_S = 300
# Waits on an open window are page.wait_for_timeout, NEVER time.sleep: the
# guard's route handler only runs while Playwright is called, so a bare sleep
# held every request the owner's click made. Jairo pressed Use Authenticator
# all day 11/30, the page spun forever and we logged 'not pressed'.
# The owner has to SEE the button: the window fills the screen (maximized,
# never bigger -- a too-wide window hides the button off the edge) and the
# page fills the window.
BIG_WINDOW = ["--start-maximized"]


def maximize(page) -> None:
    """Maximize this browser window and bring it in front. Best effort."""
    try:
        cdp = page.context.new_cdp_session(page)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        cdp.send("Browser.setWindowBounds",
                 {"windowId": wid, "bounds": {"windowState": "maximized"}})
    except Exception:  # noqa: BLE001
        pass
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass
TURN_PICK = 'YOUR TURN: PRESS "USE AUTHENTICATOR"'
TURN_PICK_DETAIL = "Only that button. Then wait -- Lucy does the rest."
SAY_PICK = ("Apex wants one more click on your account.\n\n"
            'Press OK, then press "Use Authenticator" in the Apex window. '
            "Only that.")
SAY_FINISH_DONE = "Done. Lucy can open your payroll now. Nothing else to do."
SAY_FINISH_NOT = ("Thanks -- that is saved. Lucy still could not open the "
                  "payroll; her team will look at it. Nothing else to do.")


def _payroll_opens(page, login=None, log=print) -> bool:
    """The real proof, by the same route as the hourly pull (in-app Payroll
    link first: a page load by URL always lands on Apex's 2FA page). When
    Apex says 2FA is already on but still bounces, the session is from before
    it was on: Lucy signs in again with her code and tries once more."""
    from automations.icd_alerts import pnl
    try:
        pnl.to_payroll(page)
        return True
    except (Exception, SystemExit):  # noqa: BLE001 -- SystemExit = signed out
        pass
    if not (login and L.mfa_on_but_bounced(page)):
        return False
    ok, _ = L.sign_in_again(page, login, log=log)
    if not ok:
        return False
    try:
        pnl.to_payroll(page)
        return True
    except (Exception, SystemExit):  # noqa: BLE001 -- SystemExit = signed out
        return False


def finish(log=print, ask=None) -> int:
    end = ["finish stopped before the end, no reason recorded"]
    detail = [""]
    try:
        return _finish(log, ask, end)
    except BaseException as e:  # noqa: BLE001 -- said, then raised as before
        end[0], detail[0] = crash_line('finish', e)
        raise
    finally:
        tell_us(end[0], log=log, detail=detail[0])


def _finish(log, ask, end) -> int:
    from patchright.sync_api import sync_playwright
    from automations.carlos_payroll_pull import run as AP
    from automations.icd_alerts import apex_guard as G
    from automations.icd_alerts import apex_signin as AS
    from automations.shared import browser_banner

    if ask is None:
        from automations.icd_alerts import dialogs as ask
    login = L.creds()
    if not login:
        end[0] = "finish: no saved login on this computer -- needs the setup"
        return 1
    AS.APEX_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        AS.mark_open()
    except OSError:
        pass
    ok = False
    try:
        with sync_playwright() as p:
            ctx = launch_window(p, AS.APEX_PROFILE_DIR, G, log=log)
            guard = G.install(ctx, "watch")
            browser_banner.attach(ctx, WAIT, WAIT_DETAIL)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                maximize(page)
                # 1. Lucy signs in with the saved login + her own code
                signed, step = L.sign_in(page, login, log=log)
                if not signed:
                    end[0] = "finish: Lucy's sign-in %s" % step
                    say(ask, SAY_FINISH_NOT, error=True)
                    return 1
                if _payroll_opens(page, login, log=log):
                    end[0] = "finish: payroll already opens -- nothing to press"
                    ok = True
                else:
                    # 2. HE presses "Use Authenticator"
                    page.goto(AP.APEX_URL + TWO_FA_PATH,
                              wait_until="domcontentloaded", timeout=60_000)
                    page.wait_for_timeout(3000)
                    maximize(page)
                    browser_banner.show(page, TURN_PICK, TURN_PICK_DETAIL,
                                        browser_banner.GREEN)
                    say(ask, SAY_PICK)
                    deadline = time.time() + PICK_WAIT_S
                    while (time.time() < deadline
                           and TWO_FA_PATH.lower() in page.url.lower()):
                        page.wait_for_timeout(2000)
                    if TWO_FA_PATH.lower() in page.url.lower():
                        end[0] = 'finish: "Use Authenticator" not pressed in 5 min'
                        say(ask, "Nothing was pressed, so nothing changed.")
                        return 1
                    page.wait_for_timeout(3000)
                    browser_banner.show(page, WAIT, WAIT_DETAIL)
                    # 3. the configure page, if Apex shows it: code + his Verify
                    key_note = "no configure page"
                    if ENABLE_PATH.lower() in page.url.lower():
                        try:
                            key = L.key_from_page(page.inner_text("body", timeout=10_000))
                        except ValueError:
                            end[0] = ("finish: configure page without a key [%s]"
                                      % L.where(page))
                            say(ask, SAY_FINISH_NOT, error=True)
                            return 1
                        same = L.clean_key(key) == L.clean_key(login["totp_key"])
                        key_note = "same key" if same else "NEW key"
                        _fill_configure(page, login["password"], key)
                        filled = time.time()
                        browser_banner.show(page, TURN_VERIFY, TURN_VERIFY_DETAIL,
                                            browser_banner.GREEN)
                        say(ask, SAY_VERIFY)
                        deadline = time.time() + VERIFY_WAIT_S
                        while time.time() < deadline and not _verified(page):
                            page.wait_for_timeout(2000)
                            if time.time() - filled > 25 and not _verified(page):
                                try:
                                    _fill_configure(page, login["password"], key)
                                    filled = time.time()
                                except Exception:  # noqa: BLE001
                                    pass
                        if not _verified(page):
                            miss = _verify_miss(guard, page)
                            end[0] = ("finish: pressed Use Authenticator (%s), but "
                                      "%s" % (key_note, miss))
                            say(ask, ("Verify was not pressed. " if
                                      miss.startswith("Verify not") else
                                      "Apex did not take the code. ")
                                + "Lucy's team will look at it.", error=True)
                            return 1
                        if not same:
                            L.save_creds(login["username"], login["password"], key)
                        browser_banner.show(page, TURN_PHONE, TURN_PHONE_DETAIL,
                                            browser_banner.GREEN)
                        say(ask, phone_text(key), wait_s=BACKUP_WAIT_S)
                        browser_banner.show(page, WAIT, WAIT_DETAIL)
                        page.wait_for_timeout(2000)
                        if "recoverycodes" in page.url.lower().replace("-", ""):
                            browser_banner.show(page, TURN_PHOTO, TURN_PHOTO_DETAIL,
                                                browser_banner.GREEN)
                            say(ask, SAY_BACKUP, wait_s=BACKUP_WAIT_S)
                            browser_banner.show(page, WAIT, WAIT_DETAIL)
                    # 4. the real proof: the payroll page opens
                    ok = _payroll_opens(page, login, log=log)
                    end[0] = ("DONE (finish, %s) -- payroll opens" % key_note if ok
                              else "finish (%s): payroll still does not open [%s]"
                              % (key_note, L.where(page)))
            finally:
                _add_screen(end, locals().get("page"))
                guard.save()
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001
                    pass
        say(ask, SAY_FINISH_DONE if ok else SAY_FINISH_NOT)
        return 0 if ok else 1
    finally:
        try:
            AS.APEX_SIGNIN_LOCK.unlink()
        except OSError:
            pass


SAY_ALREADY_SET_UP = (
    "Apex is already set up on this computer.\n\n"
    "Lucy signs in by herself. There is nothing to do, and nothing was "
    "changed.\n\n"
    "To see the key again so you can add Apex to your phone, run this the "
    "same way with --phone on the end.")

SAY_AGAIN_REPLACES = (
    "This computer is already set up, and --again REPLACES it.\n\n"
    "The key Lucy signs in with stops working the moment the new one is "
    "verified, and so does the Apex entry on your phone. You will type a "
    "text-message code again, and add the new key to your phone again.")


def already_set_up(ask=None, wait_s=None) -> int:
    """--- THE GUARD. Say it is done, change nothing, and ask for nothing.

    `_run` opens with the user name and password boxes, and the step after
    the text-message code is pressing Verify on Apex's "Configure
    authenticator app" page. That page MINTS A NEW KEY: finishing it on a Mac
    that was already set up invalidates the key Lucy has been signing in with,
    and the matching entry on the owner's phone with it.

    Nothing about the old command said so. It looked idempotent and was not.
    Megan, 2026-12-11, part-way through a second run on Raf's machine: *"it's
    asking for a code from his phone but we set up the authenticator for lucy
    to use last week??"* -- caught at the code box, one step short. A real
    enrolment needs the owner stood at that Mac with his phone, so a wasted
    run costs somebody a trip, and a finished one costs a working login.

    What usually brings a person back here is wanting to see the key again,
    which is `--phone` and reads the saved login without touching Apex. So
    that is what this points at.
    """
    if ask is None:
        from automations.icd_alerts import dialogs as ask
    say(ask, SAY_ALREADY_SET_UP,
        wait_s=BACKUP_WAIT_S if wait_s is None else wait_s)
    return 0


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--phone" in args:
        return show_phone_key()
    if "--finish" in args:
        return finish()
    # ALREADY SET UP IS NOT A REASON TO ASK AGAIN. `L.creds()` answers {}
    # unless the user name, the password AND the authenticator key are all
    # saved, so a half-finished setup still falls through to `run` and
    # finishes properly.
    if "--again" not in args and L.creds():
        return already_set_up()
    if "--again" in args and L.creds():
        from automations.icd_alerts import dialogs as _ask
        say(_ask, SAY_AGAIN_REPLACES, wait_s=BACKUP_WAIT_S)
    return run()


if __name__ == "__main__":
    sys.exit(main())
