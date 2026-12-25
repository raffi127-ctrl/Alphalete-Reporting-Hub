"""Carlos's own Blue Ink sign-in on the relay machine. SENDS NOTHING.

Learned from automations/blueink_docs/auto_login.py, copied and kept apart.
One try per run: a wrong password typed again and again locks the account.
"""
try:
    from carlos_sterling import signin as S
except ImportError:            # run by hand from its own folder
    import signin as S

URL = "https://secure.blueink.com/"
CREDS = S.HOME / "blueink-login.json"
PROFILE = S.HOME / "chrome-profile-blueink"
STAGE = "probe-carlos-blueink"
EMAIL_BOX = "#loginForm-email, input[name='email'], input[type='email']"
PASSWORD_BOX = "input[type='password'], input[name='password']"
GO = "button[type='submit']"


def signed_in(page):
    """Two looks, 3s apart: it passes through /dashboard while signed OUT."""
    for look in range(2):
        if look:
            page.wait_for_timeout(3000)
        url = page.url or ""
        if "/dashboard" not in url or "/auth/" in url:
            return False
    return True


def wait_signed_in(page, seconds):
    for _ in range(max(1, seconds // 3)):
        page.wait_for_timeout(3000)
        if signed_in(page):
            return True
    return False


def type_login(page, d):
    page.fill(EMAIL_BOX, d["username"], timeout=S.STEP_MS)
    page.click(GO)
    try:
        page.wait_for_selector(PASSWORD_BOX, timeout=S.STEP_MS)
    except Exception:  # noqa: BLE001
        raise S.Stop("Blue Ink never asked for a password (is that email right?)")
    page.fill(PASSWORD_BOX, d["password"])
    page.click(GO)


def open_browser(p, hidden):
    PROFILE.mkdir(parents=True, exist_ok=True)
    ctx = p.chromium.launch_persistent_context(
        str(PROFILE), headless=hidden, viewport={"width": 1440, "height": 1000},
        args=["--window-size=1440,1000", "--disable-sync"])
    return ctx, (ctx.pages[0] if ctx.pages else ctx.new_page())


def setup():
    """Returns the words for the summary."""
    how = S._dialog(
        "display dialog %s with title \"Carlos Setup\" buttons "
        "{\"Google\", \"Email and password\"} default button 2\n"
        "return button returned of result" % S._quote(
            "Blue Ink: use YOUR OWN account, not Raf's.\n\n"
            "How do you sign in to it?"))
    d = {}
    if how != "Google":
        d = {"username": S.ask("The email for your Blue Ink account:").strip(),
             "password": S.ask("Your Blue Ink password. It is saved on this "
                               "computer only:", hidden=True)}
        if not (d["username"] and d["password"]):
            raise S.Stop("the email or password was left blank")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx, page = open_browser(p, hidden=False)
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            if wait_signed_in(page, 6):
                # Whoever is in there was not proved by this login: start clean.
                ctx.clear_cookies()
                page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
                page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            if d:
                type_login(page, d)
                if not wait_signed_in(page, 45):
                    raise S.Stop("Blue Ink did not accept the login (tried once)")
            else:
                S.say("  Sign in to Blue Ink in the window. Take your time...")
                if not wait_signed_in(page, 600):
                    raise S.Stop("nobody finished signing in to Blue Ink")
        finally:
            ctx.close()
        # The proof: closed, reopened hidden, still signed in.
        ctx, page = open_browser(p, hidden=True)
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            kept = wait_signed_in(page, 30)
        finally:
            ctx.close()
    if d:
        S.save_creds(d, CREDS)
        return "password saved" + ("" if kept else ", but the session was not kept")
    if not kept:
        raise S.Stop("signed in with Google, but the sign-in was not kept")
    return "signed in with Google (has to be redone when it runs out)"
