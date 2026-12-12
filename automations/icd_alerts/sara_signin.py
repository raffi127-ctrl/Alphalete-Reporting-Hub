"""Open Lucy's own browser so the office can clear SaraPlus's passcode wall.

WHY A NORMAL BROWSER WILL NOT DO -- the same reason box_signin exists. Lucy
keeps her own Chrome profile, and SaraPlus's `/Security/` challenge trusts a
BROWSER, not an account. Francia signed into SaraPlus on Khalil's Mac and in
her own browser on 2026-09-17 and nothing changed for the agent, because the
agent has never been that browser. She could have done it ten more times.

WHAT THIS IS ACTUALLY FOR, and it is not a password. SaraPlus answered
Khalil's sign-in with:

    /e/(S(qvxtpep3hkijen2pmu1hwdge))/Security/VerifyPasscode.aspx

There is a SESSION ID in that url, which is the proof the password was already
accepted -- SaraPlus is saying "new location or browser", not "wrong
password". Read as a password problem it costs a password change that fixes
nothing; our own notes record two of those.

AND WHY THE AGENT CANNOT HEAL THIS ONE ITSELF. _heal_and_login answers the
Change Password page by throwing the Chrome profile away and retrying, which
is right when the profile is wedged. Against the passcode wall it is exactly
wrong: a brand-new profile is a brand-new BROWSER, so the retry earns a fresh
challenge, and "the wall survived a new profile" then reads as proof the
account expired. It is not proof. It is the heal feeding the wall.

So this opens the profile the sweep really uses, in front of a person, and
waits while they type the code SaraPlus emails them. One person, once per
machine, and the trust cookie stays in the profile afterwards.

LUCY TYPES THE LOGIN (Eve 2026-11-03), because this computer already has it
and the only thing that truly needs a person is the code. ONLY WHEN SOMEBODY
RAN THE LINE. The window autoprompt opens by itself passes --no-fill: it opens
on any unlocked screen, about every half hour, so filling it would mail the
owner a code each time, at a desk nobody may be sitting at.

    python -m automations.icd_alerts.sara_signin

IT VERIFIES, because a closed window is not a signed-in one, and "looks done"
is how an office waits a day for numbers that were never coming.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import signal
import subprocess
import sys
import time
from typing import Dict, List, Optional

from automations.icd_alerts import config as C
from automations.shared import saraplus as S

SETTLE_SECONDS = 10
WAIT_SECONDS = 600          # the email is the slow part, not the typing
POLL_SECONDS = 5
# HOW LONG A PERSON WAITS FOR LUCY'S OWN HIDDEN BROWSER before it is closed for
# them. It normally lets go by itself: her automatic code try took 82 seconds
# on Valeria's Mac (2026-11-02).
PROFILE_BUSY_WAIT_SECONDS = 120
PROFILE_BUSY_POLL_SECONDS = 5


def _signed_in(url: str) -> bool:
    """On the Hub, rather than merely off the login page.

    Deliberately NOT "no password field": SaraPlus's own security pages have
    no password field either, so that test calls the passcode wall a success
    and sends somebody away from the one screen they needed to finish.
    """
    u = (url or "").lower()
    if S.SECURITY_PATH in u:
        return False
    return "dealerpages/" in u or "reports/" in u


def _mask_session(url: str) -> str:
    """The address without the session id, which is a live login."""
    return re.sub(r"\(S\([^)]*\)\)", "(S(...))", str(url or ""))[:160]


def _where_it_ended(last_urls, closed: bool, waited: int) -> str:
    return "window %s after %ds, last on: %s" % (
        "closed by hand" if closed else "waited out", waited,
        ", ".join(_mask_session(u) for u in (last_urls or [])) or "no page seen")


def _still_challenged(url: str) -> bool:
    return S.SECURITY_PATH in (url or "").lower()


def _session_root(url: str) -> str:
    """'https://www.saraplus.com/e/(S(abc))/DealerPages/x.aspx' ->
    'https://www.saraplus.com/e/(S(abc))/' -- the root the reader resumes."""
    for marker in ("DealerPages/", "Reports/"):
        i = (url or "").find(marker)
        if i > 0:
            return url[:i]
    return ""


def _hand_session_to_the_reader(urls, log=print) -> None:
    """THE WINDOW'S SESSION IS THE READER'S SESSION. Eveliz, 2026-10-05: she
    signed in and typed the code; the window was trusted; the hidden read,
    presenting the identical browser, was challenged again -- and her photo
    was the only record. SaraPlus keeps the session in the URL
    (/e/(S(id))/), so the hidden reader does not need the trust the window
    earned: it resumes the SAME session (saraplus.resume_session proves the
    report page opens) and no login, and so no challenge, happens at all.
    The reader forgets it on the first failed read, as always."""
    for u in urls or []:
        root = _session_root(u)
        if root:
            try:
                from automations.icd_alerts import sara_read as _SR
                _SR._remember_session(root)
                log("  Passing this sign-in over to Lucy.")
                _LAST_VERDICT.append("session handed to the reader: %s" % root)
            except Exception as e:  # noqa: BLE001 -- never cost the person their sign-in
                _LAST_VERDICT.append("could not hand the session over: %s" % type(e).__name__)
            return
    _LAST_VERDICT.append("no session root in the window's urls: %s" % ", ".join(urls or [])[:300])


# Set by main: did a person run this, or did autoprompt open it? See the top.
_FILL = [False]


def _fill_for_the_owner(page, log=print) -> None:
    """Type the saved login and ask SaraPlus for the code. Never raises.

    ANYTHING GOING WRONG LEAVES THE WINDOW WORKING BY HAND, as it always did: a
    saved password that is out of date just puts the form in front of them."""
    try:
        cr = C.creds()
    except Exception:  # noqa: BLE001 -- no login saved here
        cr = {}
    if not (cr.get("email") and cr.get("password")):
        return
    try:
        from automations.icd_alerts import sms_code as T
        from automations.shared import sara_passcode as SP
        try:
            S._login(page, cr["email"], cr["password"],
                     creds_hint="the SaraPlus login saved on this computer", log=log)
            return      # no code wanted: the wait in _window sees it signed in
        except S.SaraPasscodeWall:
            pass
        text = T.wants_text(str(C.install().get("office_key") or ""))
        SP._request_code(page, log=log, destination="mobile" if text else "email")
        log("")
        log("  Lucy filled in your login and asked for the code. Check your %s,"
            % ("phone" if text else "email"))
        log("  and type the NEWEST code into the SaraPlus window.")
    except Exception as e:  # noqa: BLE001
        _LAST_VERDICT.append("could not fill the login: %s" % type(e).__name__)
        log("")
        log("  Please sign in with your usual password in the SaraPlus window.")
        _show_login_form(page, log=log)


def run(log=print) -> int:
    from patchright.sync_api import sync_playwright
    # SARAPLUS PAUSED ON THIS MACHINE (config.SARA_PAUSED_KEYS): no window,
    # no code, nothing that touches the owner's login -- even from a sweep
    # that was still running the code from before the pause.
    if C.sara_paused_here():
        log("SaraPlus is paused for this office -- not opening SaraPlus")
        return 0

    try:
        cr = C.creds()
    except Exception:  # noqa: BLE001 — no creds saved is not fatal here
        cr = {}

    log("")
    log("  Opening SaraPlus in Lucy's browser.")
    log("")
    if _FILL[0]:
        log("  Lucy signs in for you. You only type the code SaraPlus sends you.")
    else:
        log("  Sign in there, then type the code SaraPlus sends you.")
    log("  It has to be in THIS window: your own browser can't reach Lucy.")
    if cr.get("email"):
        log("")
        log("  The account is %s." % cr["email"])
    log("")
    log("  Your password stays the same.")
    log("")

    C.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    _hold_lock()
    try:
        rc = _window(log=log)
    finally:
        try:
            C.SARA_SIGNIN_LOCK.unlink()
        except OSError:
            pass
    if rc != 0:
        _tell_upstream("window closed or not signed in (rc %d)" % rc,
                       detail="\n".join(_LAST_VERDICT), log=log)
        return rc
    # THE WINDOW IS NOT THE THING THAT HAS TO WORK. Every sweep runs its own,
    # hidden browser, and on 2026-09-21 Khalil's visible window was trusted at
    # 9:24 while the hidden reads were still asked for the code at 10:05.
    # So before anyone is told "done", do one real hidden read -- the exact
    # thing the schedule does -- and say which way it went. Megan: "isn't
    # there something she can run now to make sure it's working before people
    # actually hit the field today??"
    rc = verify_hidden_read(log=log)
    _tell_upstream("done -- hidden read passed" if rc == 0
                   else "signed in, but the hidden read is still challenged (rc %d)" % rc,
                   detail="\n".join(_LAST_VERDICT), log=log)
    if rc == 0:
        # A PROVEN SIGN-IN SWITCHES SARAPLUS ON for an office that enrolled
        # before its account existed (config.SARA_WAITING_KEYS) -- here, not by
        # somebody editing the list later. Nigel 2026-11-06: his install-time
        # sign-in passed at 14:25 while his key sat paused in the code.
        try:
            from automations.icd_alerts import config as _C
            if any(str(e.get("office_key", "")).lower() in _C.SARA_WAITING_KEYS
                   for e in _C.enrollments()):
                _C.mark_sara_activated("sara_signin hidden read passed")
                log("SaraPlus is now switched ON for this office.")
        except Exception:  # noqa: BLE001 -- never fail a proven sign-in over a marker
            pass
        # THE PERSON'S FIX IS TRIED AT ONCE. hold_sara() stands the sweeps
        # down for 30 minutes after a wall; a code typed here at 11:45 that
        # left the hold in place had Rashad's first row waiting on the clock
        # until 12:11 (2026-10-01). The verified read above IS the proof the
        # wall is gone, so the hold has nothing left to protect.
        try:
            from automations.icd_alerts import sara_read as SR
            SR.clear_sara_hold()
        except Exception:  # noqa: BLE001 -- never turn "done" into a failure
            pass
        # THE ONE MOMENT THE OWNER IS AT THIS COMPUTER, code in hand (Eve/Megan
        # 2026-11-02). Eleven offices hit the wall in two weeks and only setup
        # ever offered the forward, so offices already installed never saw it.
        try:
            from automations.icd_alerts import code_forward as CF
            CF.offer_after_signin(say=log)
        except Exception:  # noqa: BLE001 -- same rule
            pass
        # LAST, AFTER THE WINDOWS (Eve 2026-11-04). It used to print before the
        # forward was offered, so an owner read ALL SET and closed everything
        # with the filter still to do.
        log("")
        log("  ALL SET. Lucy can get into SaraPlus on her own, so your")
        log("  sales will start coming through.")
    return rc


# WHAT THE WINDOW DECIDED, FILED WHERE WE CAN READ IT. 2026-10-05: Rashad and
# Eveliz both said they ran the link; both machines hit the wall again within
# the hour, and the only record of what the window saw was on their screens.
# A probe- stage is kept out of the channels (post.notify_faults skips them)
# but lands on the ICD Faults tab with its detail.
_LAST_VERDICT: list = []


def _tell_upstream(verdict: str, detail: str = "", log=print) -> None:
    try:
        from automations.icd_alerts import relay as RL
        try:
            from automations.icd_alerts import selfupdate as SU
            release = SU.applied_release() or "?"
        except Exception:  # noqa: BLE001
            release = "?"
        # STAMPED, so every run is its own row with its own detail: the
        # relay folds same-summary rows together and keeps the FIRST detail,
        # which is how Eveliz's third run read like her first (2026-10-05).
        stamp = dt.datetime.now().strftime("%H:%M")
        RL.report_fault("probe-signin-saraplus",
                        "SaraPlus sign-in window %s (release %s): %s" % (stamp, release, verdict),
                        detail=detail, log=None)
    except Exception:  # noqa: BLE001 -- telling us must never cost the person
        pass


CHECKING = ("Almost done! Please don't close anything.\n\n"
            "Lucy is checking that she can get in on her own. "
            "This takes about a minute.")


def verify_hidden_read(log=print) -> int:
    """One real scheduled-style SaraPlus sign-in, hidden, and a plain verdict."""
    from automations.icd_alerts import sara_read as SR
    log("")
    log("  Now checking that Lucy can get in on her own (about a minute)...")
    said: list = []
    from automations.icd_alerts import dialogs
    try:
        # NOTHING ELSE IS ON SCREEN FOR THIS MINUTE (Eve 2026-11-04): the SaraPlus
        # window has closed and the check is hidden. Close the Terminal here and
        # the code forward is never offered.
        with dialogs.holding(CHECKING):
            got = SR.check_account(headless=True,
                                   log=lambda *a: said.append(" ".join(str(x) for x in a)[:200]))
    except SR.AccountProblem as e:
        _LAST_VERDICT.extend(["hidden log: " + l for l in said[-12:]])
        _LAST_VERDICT.extend([str(e)[:300]] + ["hidden: " + l for l in (getattr(e, "presented", None) or [])])
        log("")
        log("  NOT YET. Lucy was stopped here:")
        for line in str(e).splitlines()[:3]:
            if line.strip():
                log("    " + line.strip())
        if getattr(e, "presented", None):
            log("")
            log("  The hidden read presents:")
            for line in e.presented:
                log("    " + line)
        log("")
        log("  Please send the reporting team a photo of this window.")
        return 1
    except Exception as e:  # noqa: BLE001 -- any failure is a "not yet"
        log("")
        log("  Could not finish the check (%s). Please send the reporting "
            "team a photo of this window." % type(e).__name__)
        return 1
    if got.get("ok"):
        log("")
        log("  Lucy got in. Please don't close anything yet.")
        return 0
    log("")
    log("  Signed in, but landed somewhere unexpected (%s). Please send the "
        "reporting team a photo of this window." % (got.get("landed") or "?"))
    return 1


def _live_urls(ctx) -> list:
    """Where every open tab ACTUALLY is right now, asked of the page itself.

    NOT page.url. In the sync API that is a cached value refreshed by protocol
    events, and events are only processed while a Playwright call is running.
    The loop below used to wait with time.sleep, which runs none -- so page.url
    stayed frozen on the address the window opened on, forever. Francia signed
    in, typed the emailed code, reached the Hub on 2026-09-18 AND again on
    2026-09-21, and the Terminal never noticed either time. box_signin never
    had this bug only by accident: it asks the page a question every tick.

    EVERY TAB, because a sign-in that opens its result in a new tab would
    otherwise be watched in the old one.
    """
    out = []
    for pg in list(getattr(ctx, "pages", []) or []):
        try:
            out.append(pg.evaluate("() => location.href") or pg.url)
        except Exception:  # noqa: BLE001 -- a tab mid-navigation or closed
            try:
                out.append(pg.url)
            except Exception:  # noqa: BLE001
                pass
    return out


def _show_login_form(page, log=print) -> None:
    """Take the person past SaraPlus's home page to the form they have to fill.

    ui.saraplus.com is a marketing page: the username box is one LOGIN click
    away. The hidden read makes that click (saraplus._open_login_form), this
    window did not, so it opened on an advert and sat there waiting. Jamis,
    2026-11-02: "nothing happens", and no code ever came, because SaraPlus only
    sends one after the password goes in. If the click fails, say where the
    button is: the window still works by hand, and must not be lost over this.
    """
    try:
        S._open_login_form(page)
    except Exception:  # noqa: BLE001 -- a person can still click it themselves
        log("  If you see SaraPlus's home page, click LOGIN at the top right.")


def _hold_lock() -> None:
    """Tell the sweeps to stand back. Not being able to say so must not stop
    anyone signing in."""
    try:
        C.SARA_SIGNIN_LOCK.parent.mkdir(parents=True, exist_ok=True)
        C.SARA_SIGNIN_LOCK.write_text(dt.datetime.now().isoformat())
    except OSError:
        pass


class ProfileStuck(RuntimeError):
    """The profile would not come free, even after closing what held it."""


def _profile_busy(error) -> bool:
    """Chrome's words for "another browser has this profile"."""
    text = str(error).lower()
    return ("processsingleton" in text
            or "existing browser session" in text
            or "profile is already in use" in text)


def _browsers_on_profile(profile_dir=None, ps_output: Optional[str] = None) -> List[int]:
    """Chromes running on exactly this profile.

    EXACTLY: chrome-profile is also the start of chrome-profile-as, -ov and
    -sc, which are other logins and are none of this window's business."""
    if ps_output is None:
        try:
            ps_output = subprocess.run(["ps", "-axo", "pid=,command="],
                                       capture_output=True, text=True,
                                       timeout=10).stdout
        except Exception:  # noqa: BLE001 -- no ps (Windows): nothing to name
            return []
    flag = re.compile(r"--user-data-dir=%s(\s|$)"
                      % re.escape(str(profile_dir or C.PROFILE_DIR)))
    pids = []
    for line in ps_output.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit() and flag.search(command):
            pids.append(int(pid))
    return pids


def _free_profile(sleep=time.sleep) -> None:
    """Close Lucy's hidden browser, or clear the note a dead one left behind."""
    pids = _browsers_on_profile()
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        if not pids:
            break
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        sleep(3)
        pids = _browsers_on_profile()
    if not pids:
        # NOBODY HOLDS IT, so these are left over from a browser that died
        # without cleaning up, a power cut being the obvious way.
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                (C.PROFILE_DIR / name).unlink()
            except OSError:
                pass


def _open_browser(chromium, kw, log=print, sleep=time.sleep, clock=time.monotonic):
    """Open the window, waiting out Lucy's own hidden browser if it is in there.

    WHY (Valeria, 2026-11-02): the sweep hit the code screen at 16:26 and started
    its automatic code try, in a hidden browser on this profile. She ran the
    sign-in at 16:26:55. Chrome allows one browser per profile, so all she got
    was a wall of red text with "profile is already in use" in it, and that
    browser let go by itself under a minute later. The person always wins: wait
    a moment, then close the hidden browser for them."""
    started, said, freed = clock(), False, False
    while True:
        try:
            ctx = chromium.launch_persistent_context(str(C.PROFILE_DIR), **kw)
        except Exception as e:  # noqa: BLE001 -- anything else is re-raised
            if not _profile_busy(e):
                raise
            if freed:
                raise ProfileStuck(str(e)[:300])
            if not said:
                said = True
                log("  Lucy is using her browser for a moment. The SaraPlus")
                log("  window opens as soon as she is done. Please wait here.")
                _LAST_VERDICT.append("profile busy: %s"
                                     % (_browsers_on_profile() or "no browser found"))
            if clock() - started < PROFILE_BUSY_WAIT_SECONDS:
                sleep(PROFILE_BUSY_POLL_SECONDS)
                continue
            freed = True
            _LAST_VERDICT.append("closed what held the profile after %ds"
                                 % PROFILE_BUSY_WAIT_SECONDS)
            _free_profile(sleep=sleep)
            continue
        if said:
            _LAST_VERDICT.append("profile came free after %ds" % (clock() - started))
        # Lucy's code try removes the sign-in lock when it finishes, and this
        # window may have been waiting on exactly that.
        _hold_lock()
        return ctx


def _window(log=print) -> int:
    from patchright.sync_api import sync_playwright

    with sync_playwright() as p:
        from automations.icd_alerts import sara_read as _SR
        kw = {"headless": False, "args": ["--disable-sync"]}
        if _SR.browser_id():
            kw["user_agent"] = _SR.browser_id()
        try:
            ctx = _open_browser(p.chromium, kw, log=log)
        except ProfileStuck as e:
            _LAST_VERDICT.append("profile stuck: %s" % e)
            log("")
            log("  The SaraPlus window could not open because something on this")
            log("  computer is still holding Lucy's browser. Restart the computer")
            log("  and run this again. If it does the same, tell Megan or Eve.")
            return 1
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(S.LOGIN_URL, timeout=60000)
            _show_login_form(page, log=log)
            if any(_signed_in(u) for u in _live_urls(ctx)):
                # Only THIS window. The hidden read is checked next -- and it
                # must present the identity this window was trusted as, so
                # record it here too, not only after a fresh sign-in.
                try:
                    _SR.remember_browser_id(
                        page.evaluate("() => navigator.userAgent"), log=log)
                except Exception:  # noqa: BLE001
                    pass
                log("  This window is already signed in.")
                _hand_session_to_the_reader(_live_urls(ctx), log=log)
                return 0
            if _FILL[0]:
                _fill_for_the_owner(page, log=log)

            waited, said, url = 0, False, ""
            last_urls, closed = [], False
            while waited < WAIT_SECONDS:
                # wait_for_timeout, NOT time.sleep: it keeps the connection to
                # the browser running, so the page's address actually updates.
                try:
                    page.wait_for_timeout(POLL_SECONDS * 1000)
                except Exception:  # noqa: BLE001 — the tab we held was closed
                    time.sleep(POLL_SECONDS)
                waited += POLL_SECONDS
                urls = _live_urls(ctx)
                if not urls:
                    closed = True
                    break                     # they closed the window
                last_urls = urls
                if any(_signed_in(u) for u in urls):
                    # THE IDENTITY THAT WAS JUST TRUSTED is the one the hidden
                    # reads must present from now on.
                    try:
                        _SR.remember_browser_id(
                            page.evaluate("() => navigator.userAgent"), log=log)
                    except Exception:  # noqa: BLE001
                        pass
                    log("")
                    log("  Signed in. Lucy can read your sales again within a")
                    log("  few minutes.")
                    _hand_session_to_the_reader(urls, log=log)
                    # LET SARAPLUS FINISH. The window used to close the
                    # instant the address changed -- before any "remember
                    # this device" cookie set after landing could be written
                    # to the profile. Ten seconds on the page, then say what
                    # this window is presenting, for the photo.
                    try:
                        page.wait_for_timeout(SETTLE_SECONDS * 1000)
                        log("")
                        log("  This window presents:")
                        seen = _SR.what_saraplus_sees(ctx, page)
                        _LAST_VERDICT[:] = ["window: " + l for l in seen]
                        for line in seen:
                            log("    " + line)
                    except Exception:  # noqa: BLE001
                        pass
                    return 0
                url = urls[0]
                if any(_still_challenged(u) for u in urls) and not said:
                    said = True
                    log("  SaraPlus is asking for the code. That's this step, so")
                    log("  nothing is wrong with your password. Type it there.")
            # WHERE IT ENDED, for us. Megan signed in on Raf's Mac on
            # 2026-12-12 and "it got into SaraPlus" -- six windows in a row
            # were filed "closed or not signed in" with nothing to say which
            # page she was looking at, so nobody could tell a window closed
            # early from a landing page this does not recognise.
            _LAST_VERDICT.append(_where_it_ended(last_urls, closed, waited))
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass

    if _still_challenged(url):
        log("")
        log("  Still on SaraPlus's security screen, so nothing changed. The")
        log("  code has to be entered in THAT window before it closes.")
    else:
        log("")
        log("  Did not reach the SaraPlus Hub, so this is not done yet.")
    log("  Paste the same line again when you have the code.")
    return 1


def main(argv=None) -> int:
    _FILL[0] = "--no-fill" not in (sys.argv[1:] if argv is None else argv)
    return run()


if __name__ == "__main__":
    sys.exit(main())
