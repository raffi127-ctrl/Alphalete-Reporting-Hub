"""Carlos's own Apex sign-in on the relay machine. CHANGES NO PAYROLL.

Learned from automations/icd_alerts/apex_2fa_setup.py + apex_login.py, copied
and kept apart. The one change to his account, turning on the authenticator
app, is pressed by CARLOS: "Use Authenticator", then "Verify".

NEVER RUN TWICE once it worked: Apex mints a new key and the old one, here and
on his phone, stops working. setup.py skips it when CREDS exists.
"""
import base64
import hashlib
import hmac
import re
import struct
import time
from urllib.parse import urlsplit

import signin as S

URL = "https://apex.herbjoyent.com/"
CREDS = S.HOME / "apex-login.json"
PENDING = S.HOME / "apex-login-unverified.json"
STAGE = "probe-carlos-apex"
TWO_FA = "identity/account/manage/twofactorauthentication"
CONFIGURE = "identity/account/manage/enableauthenticator"
CLOUDFLARE_S = 30      # its check clears itself if the form waits. Never shorten.
PERSON_S = 300

USER = ('input[name*="user" i]:visible, input[name*="email" i]:visible, '
        'input[type="email"]:visible, input[id*="user" i]:visible')
PASS = 'input[type="password"]:visible'
CODE = ('input[name*="code" i]:visible, input[autocomplete="one-time-code"]:visible, '
        'input[id*="code" i]:visible')
SUBMIT = 'button[type="submit"]:visible, input[type="submit"]:visible'

# What the computer's own sign-in may send. Everything else that is not a read
# is stopped, and so are the account pages, which change things when opened.
SIGN_IN_POSTS = {
    ("apexapi.herbjoyent.com", "/auth/token"),
    ("apex.herbjoyent.com", "/identity/account/login"),
    ("apex.herbjoyent.com", "/identity/account/loginwith2fa"),
    ("apex.herbjoyent.com", "/identity/account/sendcode"),
    ("apex.herbjoyent.com", "/identity/account/verifycode"),
    ("apex.herbjoyent.com", "/account/sendcode"),
    ("apex.herbjoyent.com", "/account/verifycode"),
}


def allowed(method, url):
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    path = re.sub(r"/{2,}", "/", u.path or "/").rstrip("/").lower() or "/"
    if host.endswith("herbjoyent.com") and (path + "/").startswith(
            ("/identity/account/manage/", "/manage/")):
        return False
    if method.upper() in ("GET", "HEAD", "OPTIONS"):
        return True
    return ((host, path) in SIGN_IN_POSTS or host == "challenges.cloudflare.com"
            or (host.endswith("herbjoyent.com")
                and path.startswith("/cdn-cgi/challenge-platform/")))


# --- the code ----------------------------------------------------------------
def clean_key(raw):
    k = re.sub(r"[\s-]", "", raw or "").upper().rstrip("=")
    if not re.fullmatch(r"[A-Z2-7]{16,}", k):
        raise S.Stop("Apex's setup key was not on the page")
    return k


def key_from_page(text):
    m = re.search(r"enter this key\s+(.+?)\s+into your", text or "", re.I | re.S)
    return clean_key(m.group(1) if m else "")


def totp(key, now=None):
    secret = base64.b32decode(key + "=" * (-len(key) % 8))
    count = int((time.time() if now is None else now) // 30)
    mac = hmac.new(secret, struct.pack(">Q", count), hashlib.sha1).digest()
    off = mac[-1] & 15
    return str((struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % 10**6).zfill(6)


def fresh_code(page, key):
    left = 30 - time.time() % 30
    if left < 6:
        page.wait_for_timeout(int(left * 1000) + 500)
    return totp(key)


# --- the page ----------------------------------------------------------------
def inside(page):
    try:
        return page.locator('a[href="/payrolls"]').count() > 0
    except Exception:  # noqa: BLE001 -- mid-navigation
        return False


def at(page, path):
    return path in (page.url or "").lower()


def until(page, test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        page.wait_for_timeout(1000)
    return test()


def type_login(page, d):
    user = page.locator(USER).first
    user.wait_for(state="visible", timeout=S.STEP_MS)
    user.fill(d["username"])
    pw = page.locator(PASS).first
    if not pw.count():
        page.locator(SUBMIT).first.click()
        pw.wait_for(state="visible", timeout=S.STEP_MS)
    pw.fill(d["password"])
    page.wait_for_timeout(CLOUDFLARE_S * 1000)
    page.locator(SUBMIT).first.click()


def pick_app(page):
    """On 'Select Verification Method': the app, never the text or email one."""
    for option in page.locator("select:visible option").all():
        label = option.inner_text()
        if re.search(r"auth|app|totp", label, re.I) and not re.search(
                r"sms|text|phone|mail|call", label, re.I):
            page.locator("select:visible").first.select_option(label=label)
            page.locator(SUBMIT).first.click()
            return
    link = page.get_by_text(re.compile(r"use authenticator|authenticator app", re.I))
    if link.count() and link.first.is_visible():
        link.first.click()


def sign_in_alone(page, d):
    """Password and app code, nobody helping. One try."""
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    type_login(page, d)
    ready = lambda: inside(page) or page.locator(CODE).count() > 0  # noqa: E731
    if not until(page, ready, 15):
        pick_app(page)
        if not until(page, ready, 30):
            raise S.Stop("Apex did not ask for the app code")
    if not inside(page):
        page.locator(CODE).first.fill(fresh_code(page, d["totp_key"]))
        page.locator(SUBMIT).first.click()
    if not until(page, lambda: inside(page), 40):
        raise S.Stop("Apex did not accept the app code")


def prove(p, d):
    """In an empty browser that can only sign in and read."""
    browser = p.chromium.launch(headless=False)
    try:
        ctx = browser.new_context(service_workers="block")
        ctx.route("**/*", lambda r: r.continue_() if allowed(r.request.method, r.request.url)
                  else r.abort("blockedbyclient"))
        sign_in_alone(ctx.new_page(), d)
    finally:
        browser.close()


def fill_configure(page, d, key):
    pw = page.locator(PASS).first
    if pw.count() and not pw.input_value():
        pw.fill(d["password"])
    page.locator(CODE).first.fill(fresh_code(page, key))


def turn_on_app(page, d):
    """Carlos presses the two buttons. Returns the key once Apex took it."""
    if not at(page, TWO_FA):
        page.goto(URL + TWO_FA, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2000)
    if "set up with multi-factor authentication" in S.body(page):
        raise S.Stop("this Apex account already has an authenticator on -- left it alone")
    S.tell("In the Apex window, press \"Use Authenticator\".\n\n"
           "Only that. Then wait for the next box.")
    if not until(page, lambda: at(page, CONFIGURE), PERSON_S):
        raise S.Stop("\"Use Authenticator\" was not pressed -- nothing changed")
    page.wait_for_timeout(2000)
    key = key_from_page(page.inner_text("body"))
    S.tell("Next, the code gets typed in for you.\n\n"
           "Press OK, wait for the numbers to appear, then press the blue "
           "\"Verify\" button in the Apex window.")
    # On disk BEFORE he presses Verify: once Apex takes it, a lost key locks him out.
    S.save_creds(dict(d, totp_key=key), PENDING)
    done = lambda: not at(page, CONFIGURE) and not at(page, "/account/login")  # noqa: E731
    end = time.time() + PERSON_S
    while time.time() < end and not done():
        try:
            fill_configure(page, d, key)      # a code only lives 30 seconds
        except Exception:  # noqa: BLE001 -- page moving on
            pass
        until(page, done, 20)
    if not done():
        raise S.Stop("\"Verify\" did not go through -- nothing saved")
    return key


def setup():
    """Returns the words for the summary."""
    if not S.yes_no("Apex: do you ALREADY use an authenticator app to sign in?",
                    "No", "Yes"):
        raise S.Stop("Apex already uses an authenticator -- left alone, tell Claude")
    if not S.yes_no(
            "This turns on Apex's authenticator app, so this computer can sign in "
            "by itself.\n\nFrom then on, YOU also need a 6-number code from an app "
            "on your phone to sign in to Apex, and so does anyone else who uses "
            "your login.\n\nHave your phone with you. About 5 minutes.",
            "Set it up", "Not now"):
        raise S.Cancelled()
    d = {"username": S.ask("Your Apex user name:").strip(),
         "password": S.ask("Your Apex password. It is saved on this computer only:",
                           hidden=True)}
    if not (d["username"] and d["password"]):
        raise S.Stop("the user name or password was left blank")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, args=["--start-maximized"])
        try:
            page = browser.new_context(no_viewport=True).new_page()
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            S.say("  Signing in to Apex. This part takes about 40 seconds...")
            type_login(page, d)
            page.wait_for_timeout(4000)
            if not (inside(page) or at(page, TWO_FA)):
                S.tell("If Apex asks for a code, choose the text message, type the "
                       "code from your phone in the Apex window, and press its "
                       "button. Then wait.")
            if not until(page, lambda: inside(page) or at(page, TWO_FA), PERSON_S):
                raise S.Stop("nobody finished signing in to Apex -- nothing changed")
            d["totp_key"] = turn_on_app(page, d)
            # Saved before anything else can go wrong: Apex shows the key once.
            S.save_creds(d, CREDS)
            PENDING.unlink()
            key = d["totp_key"]
            S.tell("Now your phone, so YOU can sign in too:\n\n"
                   "1. Get the free app Google Authenticator.\n"
                   "2. Tap +, then \"Enter a setup key\".\n"
                   "3. Name: Apex\n    Key: %s\n4. Save.\n\n"
                   "Press OK when it's in your phone. Don't send this key to anyone."
                   % " ".join(key[i:i + 4] for i in range(0, len(key), 4)))
            if "recovery code" in S.body(page):
                S.tell("Apex is showing backup codes. Take a photo of them with your "
                       "phone and keep it private. Then press OK.")
        finally:
            browser.close()
        S.say("  Testing Apex by itself. Don't touch the window (about a minute)...")
        try:
            prove(p, d)
        except Exception as e:  # noqa: BLE001 -- it IS saved; say what the test did
            why = str(e) if isinstance(e, S.Stop) else type(e).__name__
            return "app on and login saved, but its own test sign-in failed: %s" % why
    return "app on, login saved, signed in by itself"
