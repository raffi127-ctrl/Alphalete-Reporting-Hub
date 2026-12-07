"""Blue Ink web session — seeded by a human once, replayed by the runner.

Why the UI at all: on the "Blueink Unlimited Annual" plan, ANY bundle the API
creates is billed as a **Bulk Envelope** and that allowance is 50 PER YEAR
(spent; resets 12/20/26). Both API paths were tested and both 403. Sends made
in the web app come out of the **Envelopes** bucket, which is unlimited and is
where the team's ~50-90/week already go. So this drives the same screens a
person does.

NOTHING HERE TYPES A PASSWORD. `--login` opens a real browser and waits for a
human to sign in (including Google SSO and any 2FA), then saves the resulting
cookies to a gitignored storage_state file. Every later run replays that file.
When it expires, a human re-seeds -- there is deliberately no automated
password path, because the repo is public and this session can SEND documents.

SUPERSEDED IN PART (2026-11-23 / 2026-12-06): this module still types nothing,
but auto_login.py does, from a gitignored file outside the repo's tracked
contents, and session_alert.heal() uses it so an expired session on Lucy 2
signs itself back in before anyone is paged. A person is only needed when no
password is saved on the machine or Blue Ink turns the saved one down.

    # once per machine, at the keyboard (or on ANY machine that then runs the
    # read-only sweep itself -- Blue Ink is one shared account, so unlike
    # ownerville/AppStream this session does not encode WHICH machine you are):
    python -m automations.blueink_docs.session --login

    # anytime, to see whether the runner still has a usable session:
    python -m automations.blueink_docs.session --check
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

APP_ROOT = "https://secure.blueink.com"
DASHBOARD = f"{APP_ROOT}/dashboard/"

# The ROOT, not "/login/" -- that path is a hard HTTP 404 (checked 2026-09-08,
# and it is what the first person to actually run --login saw: "page not
# found"). It had never been exercised: everything else here replays a session
# somebody seeded by hand, so the one URL nothing tested was the one that mints
# it. Blue Ink is a single-page app; unauthenticated, the root renders its own
# sign-in, the same way ownerville only logs in at its root domain. (The page
# it actually redirects to is /auth/login -- seen 2026-09-08 when a replayed
# session landed there. The root is what we open, so a future move of that
# path costs nothing.)
LOGIN_URL = f"{APP_ROOT}/"

# PER OFFICE SINCE 2026-11-09 (Megan: "each ICD will have their own blueink
# account"). On an ICD's computer the session is THEIRS and lives under their
# home with every other ECO credential; the repo copy is replaced on every
# update, and a profile parked inside it is destroyed by a `git pull` -- which
# costs a human sign-in, not just a retry. The home copy wins when the folder
# exists, so Alphalete's own machines keep the paths they have.
_ECO_DIR = Path.home() / ".config" / "lucy-reports"
_HERE = Path(__file__).resolve().parent

def _is_eco_machine() -> bool:
    """Does this machine belong to an office, rather than to us?"""
    try:
        from automations.icd_alerts import config as IC
        return bool(IC.install())
    except Exception:          # noqa: BLE001 -- not an ECO box
        return False


# WHERE THE SESSION LIVES. On an office machine it is theirs and sits with
# their other ECO credentials; on ours it stays beside this file.
#
# THE CREDS FILE IS NOT THE TEST ANY MORE (2026-11-23). This used to switch
# to the home folder the moment ~/.config/lucy-reports/blueink-creds.json
# existed -- and saving a Blue Ink PASSWORD creates exactly that file. So the
# installer's sign-in box silently moved where the SESSION was looked for,
# orphaned a working one, and the next run said "No Blue Ink session" on a
# machine that had one. Same shape as the API key the same morning.
#
# An office machine carries an enrollment. A profile that is already here is
# still honoured, so nothing moves under a machine that was working.
if _is_eco_machine() or (_ECO_DIR / ".blueink_profile").exists():
    STORAGE_STATE = _ECO_DIR / "blueink_storage_state.json"
    PROFILE_DIR = _ECO_DIR / ".blueink_profile"
else:
    STORAGE_STATE = _HERE / ".blueink_storage_state.json"
    PROFILE_DIR = _HERE / ".blueink_profile"


def _sync_api():
    """patchright if present (stealth), else plain playwright."""
    try:
        from patchright.sync_api import sync_playwright
        return sync_playwright
    except ImportError:
        from playwright.sync_api import sync_playwright
        return sync_playwright


# Where the app parks you when you are NOT signed in.
LOGGED_OUT = "/auth/"


def signed_in(page) -> bool:
    """Is this browser looking at the signed-in app right now?

    Every cheaper test was tried on 2026-09-08 and every one of them lied:

      url contains "/dashboard"   true within a second of opening, while the
                                  SPA is still on its way to /auth/login
      a blueink.com cookie        the site sets cookies before you log in (the
                                  saved "session" also carried a doubleclick
                                  one -- page-load junk, not a login)
      localStorage is non-empty   same problem, the app writes to it logged out

    So: the app decides, and it says so by ROUTING. Being on /dashboard and NOT
    on /auth is the thing every caller actually means, and it is what --check
    has always tested. Nothing here reports a session that --check would then
    call expired.
    """
    url = page.url or ""
    return "/dashboard" in url and LOGGED_OUT not in url


def have_session() -> bool:
    """Is there a SAVED session worth replaying?

    Not just "the file exists": an empty storage_state is a real file of 30
    bytes, and treating it as a session sends every later run off to fail
    somewhere less obvious (2026-09-08).
    """
    if not STORAGE_STATE.exists() or STORAGE_STATE.stat().st_size == 0:
        return False
    try:
        state = json.loads(STORAGE_STATE.read_text())
    except (ValueError, OSError):
        return False
    return bool(state.get("cookies")
                or any(o.get("localStorage") for o in state.get("origins") or []))


def _require_session() -> None:
    if not (have_session() or have_profile()):
        raise RuntimeError(
            "No Blue Ink session. At the keyboard on THIS machine run:\n"
            "    python -m automations.blueink_docs.session --login\n"
            "sign in as alphaletemarketing@gmail.com, and leave the browser "
            "open until it says saved.")


def whose_account() -> str:
    """Which Blue Ink account the person at THIS machine should sign in as.

    Alphalete's address was printed as an instruction on every machine. On an
    ICD's own computer that is the wrong account and a confident one: they
    have their own Blue Ink login, and signing in as ours would send their new
    starts our contract bundle. Same mistake as the bundle name, which was
    pre-filled with Alphalete's until 2026-11-22 (Megan: "no one will be like
    alphalete's").

    An office machine carries an enrollment; ours does not. We do not know
    their Blue Ink address -- the enrolment asks for the bundle, not the
    login -- so say "your own" rather than name one.
    """
    try:
        from automations.icd_alerts import config as C
        if C.install():
            # EXCEPT ALPHALETE'S OWN, which is enrolled like any other office
            # now. Raf's office IS Alphalete -- `office_steps.uses_blueink`
            # already treats that key as having our account -- so saying
            # "your own Blue Ink account" to somebody standing at that Mac
            # names nothing, and the account they want is the one this line
            # refuses to print (found 2026-12-02, opening that setup from the
            # Hub). For every other office the refusal stands: signing in as
            # ours would send their new starts our contract bundle.
            try:
                key = C.base_office_key(
                    (C.enrollments() or [{}])[0].get("office_key") or "")
            except Exception:                   # noqa: BLE001
                key = ""
            if str(key).strip().lower() not in ("raf", "alphalete"):
                return ""
    except Exception:                           # noqa: BLE001 -- not an ECO box
        pass
    return "alphaletemarketing@gmail.com"


def login(say=print) -> int:
    """Open a real browser, let a human sign in, save the session.

    `say` is where the words go. On an office machine there is no terminal in
    front of anybody, so blueink_signin passes a function that puts them in a
    window instead -- the one place this is allowed to show something.
    """
    sync_playwright = _sync_api()
    who = whose_account()
    say("Opening Blue Ink. Sign in as %s --\n"
        "Google SSO and 2FA are all fine, take as long as you need.\n"
        "This waits until it sees the dashboard, then saves the session.\n"
        % (who or "your own Blue Ink account"))
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), headless=False, no_viewport=True,
            args=["--window-size=1440,1000", "--window-position=0,0",
                  "--disable-sync"])          # never sync into a human's Chrome
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        say("waiting for sign-in...")
        # WHAT COUNTS AS SIGNED IN. Not the URL. The app routes itself to
        # /dashboard while still logged out (it renders the sign-in over that
        # route), so "is /dashboard in the url" is true within a second of
        # opening the browser and proves nothing -- it saved an EMPTY state
        # and reported success on 2026-09-08. The only honest test is that the
        # browser is actually holding a Blue Ink session: a cookie for this
        # host, or a token the app put in localStorage.
        deadline = time.time() + 600            # SSO + 2FA is not quick
        ok = False
        stable = 0
        while time.time() < deadline:
            try:
                # TWICE, three seconds apart. A single look catches the moment
                # the SPA is passing THROUGH /dashboard on its way to the login
                # screen, which is exactly how this reported success twice on
                # 2026-09-08 while nobody had signed in.
                stable = stable + 1 if signed_in(page) else 0
                if stable >= 2:
                    ok = True
                    break
            except Exception:                   # noqa: BLE001
                stable = 0                      # mid-navigation; look again
            page.wait_for_timeout(3000)
        if not ok:
            say("\nNo Blue Ink session appeared -- NOTHING was saved.\n"
                "The browser was left at: %s\n"
                "If that says 'page not found', the app moved and LOGIN_URL "
                "in this file needs updating. If you were still typing, just "
                "rerun it." % page.url)
            ctx.close()
            return 1
        ctx.storage_state(path=str(STORAGE_STATE))
        state = json.loads(STORAGE_STATE.read_text())
        cookies = len(state.get("cookies") or [])
        items = sum(len(o.get("localStorage") or [])
                    for o in state.get("origins") or [])
        # Refuse to leave an empty file behind. have_session() only asks
        # whether the file is there, so an empty one is WORSE than none: every
        # later run reads it as a good session and fails somewhere further in.
        if not cookies and not items:
            STORAGE_STATE.unlink(missing_ok=True)
            say("\nThe browser reported a session but saved nothing -- "
                "removed the empty file rather than leave a fake one. "
                "Rerun.")
            ctx.close()
            return 1
        STORAGE_STATE.chmod(0o600)
        ctx.close()
    # Saved FROM this profile, so there is nothing to adopt back into it.
    _stamp_adopted()
    say("\nSaved %d cookie(s) and %d stored item(s) to %s (owner-only). "
        "This machine can now read and send without anyone signing in again."
        % (cookies, items, STORAGE_STATE.name))
    return 0


# Stamped inside the profile once a storage_state file has been poured into it.
# A state NEWER than the stamp is one that arrived from elsewhere (push_cred_file
# blueink-session) and has not been adopted yet.
ADOPTED_MARK = ".adopted_storage_state"


def _state_is_new() -> bool:
    if not STORAGE_STATE.exists() or STORAGE_STATE.stat().st_size == 0:
        return False
    mark = PROFILE_DIR / ADOPTED_MARK
    return (not mark.exists()
            or STORAGE_STATE.stat().st_mtime > mark.stat().st_mtime)


def _stamp_adopted() -> None:
    try:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        (PROFILE_DIR / ADOPTED_MARK).write_text(str(time.time()))
    except OSError:
        pass


def adopt_state(ctx) -> None:
    """Pour the storage_state file's cookies + localStorage into a persistent
    profile, once.

    WHY (2026-11-08). Lucy 2's profile expired; Megan, in Corpus, signed in on
    her laptop and the session file was pushed over. open_context always
    preferred the PROFILE, so Lucy 2 kept replaying its own dead login and
    the good file sat unread -- "expired" while a fresh browser fed that same
    file landed on the dashboard (checked 11/8: Blue Ink's login is now
    cookies + localStorage 'auth'/stytch, nothing in IndexedDB or
    sessionStorage). The page used to write localStorage is a stub served by
    route, so the app's own scripts never run against a half-seeded origin."""
    state = json.loads(STORAGE_STATE.read_text())
    if state.get("cookies"):
        ctx.add_cookies(state["cookies"])
    page = ctx.new_page()
    try:
        for o in state.get("origins") or []:
            items = o.get("localStorage") or []
            if not items:
                continue
            stub = o["origin"].rstrip("/") + "/__lucy_seed__"
            page.route(stub, lambda r: r.fulfill(
                status=200, content_type="text/html", body="<html></html>"))
            page.goto(stub)
            page.evaluate("items => items.forEach(i => "
                          "localStorage.setItem(i.name, i.value))", items)
            page.unroute(stub)
    finally:
        page.close()
    _stamp_adopted()


def have_profile() -> bool:
    """Did a --login here leave a real browser profile behind?"""
    return PROFILE_DIR.is_dir() and any(PROFILE_DIR.iterdir())


def open_context(p, *, headless: bool = True):
    """A browser context already logged into Blue Ink. Raises if unseeded.

    THE PROFILE FIRST, the storage_state file only as a fallback. Replaying
    storage_state does not restore this app's login: --login on 2026-09-08
    saved 5 cookies and 4 localStorage items, and a --check that replayed them
    into a fresh browser still landed on /auth/login. storage_state carries
    cookies and localStorage and nothing else -- no IndexedDB, no
    sessionStorage -- so for an app that keeps its token anywhere else the file
    looks convincingly full and authenticates nothing. The profile directory is
    the whole browser and does not have that hole.

    The file is still written and still read, because it is what tells another
    machine (and have_session) that a login happened at all; it is just not the
    thing this replays when the profile is right here.

    Returns (closeable, context) either way. With a persistent profile those
    are the same object -- it has .close() and .new_page(), so every caller's
    `browser, ctx = open_context(...)` keeps working unchanged.
    """
    _require_session()
    if have_profile():
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), headless=headless,
            viewport={"width": 1440, "height": 1000},
            args=["--window-size=1440,1000", "--disable-sync"])
        if _state_is_new():
            adopt_state(ctx)
        return ctx, ctx
    browser = p.chromium.launch(
        headless=headless,
        args=["--window-size=1440,1000", "--disable-sync"])
    return browser, browser.new_context(storage_state=str(STORAGE_STATE),
                                        viewport={"width": 1440, "height": 1000})


def check(headless: bool = True) -> int:
    """Is the saved session still good? Loads the dashboard and looks."""
    if not (have_session() or have_profile()):
        print("No session here -- run --login first.")
        return 1
    sync_playwright = _sync_api()
    with sync_playwright() as p:
        browser, ctx = open_context(p, headless=headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # The 4th copy of "wait a fixed moment, then read the URL" lived
        # here. Same race, same wrong answer: the SPA routes through an auth
        # check on the way in, so a URL read too early calls a healthy
        # session EXPIRED. Imported locally -- recent_ui imports this module.
        from automations.blueink_docs.recent_ui import open_dashboard
        try:
            open_dashboard(page)
            ok = True
            print(f"landed on {page.url}")
            print("session is GOOD")
        except RuntimeError as exc:
            ok = False
            print(f"landed on {page.url}")
            print(str(exc).splitlines()[0])
        browser.close()
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--login", action="store_true",
                    help="open a browser so a human can sign in once")
    ap.add_argument("--check", action="store_true",
                    help="report whether the saved session still works")
    ap.add_argument("--headed", action="store_true",
                    help="show the browser during --check")
    args = ap.parse_args(argv)
    if args.login:
        return login()
    if args.check:
        return check(headless=not args.headed)
    ap.print_help()
    return 0


# --- shipping a session to a runner ---------------------------------------
#
# Megan can't get to Lucy 2, and a login can't be automated (Google SSO, and
# nothing here types a password). So the session has to travel FROM wherever a
# human did sign in.
#
# storage_state was tried first and does NOT work: it carries cookies and
# localStorage only, and this app keeps what it needs elsewhere (see
# open_context). The PROFILE is the real session -- but 57MB of it is caches,
# and the cred channel is one Google Sheet cell.
#
# These are the files that actually carry the login. Verified 2026-09-09: a
# profile holding ONLY these authenticates, and packs to ~39K of base64 --
# inside a cell's 50K limit. Everything else Chrome rebuilds by itself.
PROFILE_AUTH_PARTS = (
    "Local State",
    "Default/Cookies",
    "Default/Preferences",
    "Default/Local Storage",
    "Default/Session Storage",
)


def pack_profile() -> str:
    """This machine's profile auth files, as one base64 tar.gz string."""
    import base64
    import io
    import tarfile
    if not have_profile():
        raise RuntimeError(
            "No Blue Ink profile on this machine to pack. Sign in first: "
            "python -m automations.blueink_docs.session --login")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in PROFILE_AUTH_PARTS:
            src = PROFILE_DIR / rel
            if src.exists():
                tar.add(str(src), arcname=rel)
    return base64.b64encode(buf.getvalue()).decode()


def install_profile(b64: str) -> str:
    """Unpack a pushed profile over this machine's, keeping the old one."""
    import base64
    import io
    import shutil
    import tarfile
    blob = base64.b64decode(b64)
    tmp = PROFILE_DIR.parent / (PROFILE_DIR.name + ".incoming")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for m in tar.getmembers():
            # Refuse anything that would write outside the profile, or a link
            # pointing somewhere else. The blob arrives via a shared Sheet, so
            # it does not get the benefit of the doubt.
            dest = (tmp / m.name).resolve()
            if not str(dest).startswith(str(tmp.resolve())):
                raise RuntimeError(
                    "refusing tar member outside the profile: " + m.name)
            if m.issym() or m.islnk():
                raise RuntimeError(
                    "refusing a link in the profile archive: " + m.name)
        tar.extractall(str(tmp))
    if PROFILE_DIR.exists():
        old = PROFILE_DIR.parent / (PROFILE_DIR.name + ".replaced")
        shutil.rmtree(old, ignore_errors=True)
        # MOVED aside, not deleted: if the pushed session turns out to be stale
        # the machine still has whatever it had before.
        shutil.move(str(PROFILE_DIR), str(old))
    shutil.move(str(tmp), str(PROFILE_DIR))
    try:
        PROFILE_DIR.chmod(0o700)
    except Exception:                          # noqa: BLE001
        pass
    n = sum(1 for f in PROFILE_DIR.rglob("*") if f.is_file())
    return "%d file(s) installed into %s" % (n, PROFILE_DIR.name)


if __name__ == "__main__":
    sys.exit(main())
