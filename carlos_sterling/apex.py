"""Carlos's own Apex sign-in on the relay machine. CHANGES NOTHING IN APEX.

User name and password only: his Apex asks for no code (Carlos 2026-12-25), and
the authenticator is NOT turned on. After login Apex may land on its "set up
2FA" page; that still counts as signed in. The browser can only sign in and
read: anything that could change payroll or the account is stopped.
"""
import re
import time
from urllib.parse import urlsplit

try:
    from carlos_sterling import signin as S
except ImportError:            # run by hand from its own folder
    import signin as S

URL = "https://apex.herbjoyent.com/"
CREDS = S.HOME / "apex-login.json"
STAGE = "probe-carlos-apex"
TWO_FA = "identity/account/manage/twofactorauthentication"
CLOUDFLARE_S = 30      # its check clears itself if the form waits. Never shorten.
WAIT_S = 45

USER = ('input[name*="user" i]:visible, input[name*="email" i]:visible, '
        'input[type="email"]:visible, input[id*="user" i]:visible')
PASS = 'input[type="password"]:visible'
CODE = 'input[name*="code" i]:visible, input[autocomplete="one-time-code"]:visible'
SUBMIT = 'button[type="submit"]:visible, input[type="submit"]:visible'

SIGN_IN_POSTS = {("apexapi.herbjoyent.com", "/auth/token"),
                 ("apex.herbjoyent.com", "/identity/account/login")}


def allowed(method, url):
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    path = re.sub(r"/{2,}", "/", u.path or "/").rstrip("/").lower() or "/"
    read = method.upper() in ("GET", "HEAD", "OPTIONS")
    # Account pages can change the account just by opening. Login lands on one.
    if host.endswith("herbjoyent.com") and (path + "/").startswith(
            ("/identity/account/manage/", "/manage/")):
        return read and path == "/" + TWO_FA
    return (read or (host, path) in SIGN_IN_POSTS or host == "challenges.cloudflare.com"
            or (host.endswith("herbjoyent.com")
                and path.startswith("/cdn-cgi/challenge-platform/")))


def inside(page):
    try:
        return (TWO_FA in (page.url or "").lower()
                or page.locator('a[href="/payrolls"]').count() > 0)
    except Exception:  # noqa: BLE001 -- mid-navigation
        return False


def wants_code(page):
    try:
        return page.locator(CODE).count() > 0 or "/sendcode" in page.url.lower()
    except Exception:  # noqa: BLE001 -- mid-navigation
        return False


def sign_in(page, d):
    """One try: a wrong password typed again and again locks the account."""
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    user = page.locator(USER).first
    user.wait_for(state="visible", timeout=S.STEP_MS)
    user.fill(d["username"])
    page.locator(PASS).first.fill(d["password"])
    page.wait_for_timeout(CLOUDFLARE_S * 1000)
    page.locator(SUBMIT).first.click()
    end = time.time() + WAIT_S
    while time.time() < end:
        page.wait_for_timeout(1000)
        if inside(page):
            return
        if wants_code(page):
            raise S.Stop("Apex asked for a code")
    raise S.Stop("Apex did not accept the login (tried once)")


def setup():
    """Returns the words for the summary."""
    d = {"username": S.ask("Your Apex user name or email:").strip(),
         "password": S.ask("Your Apex password. It is saved on this computer only:",
                           hidden=True)}
    if not (d["username"] and d["password"]):
        raise S.Stop("the user name or password was left blank")
    S.say("  Signing in to Apex. Don't click in the window (about 40 seconds)...")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        try:
            ctx = browser.new_context(service_workers="block")
            ctx.route("**/*", lambda r: r.continue_()
                      if allowed(r.request.method, r.request.url)
                      else r.abort("blockedbyclient"))
            sign_in(ctx.new_page(), d)
        finally:
            browser.close()
    S.save_creds(d, CREDS)
    return "password saved"
