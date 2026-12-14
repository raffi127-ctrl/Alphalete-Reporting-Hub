"""Drive Apex (apex.herbjoyent.com) to add one new start, from a real session.

THE SIGN-IN. On an office's own computer (eco_run, `auto_login=True`) Lucy
signs in by herself with the owner's saved login and authenticator key --
icd_alerts.apex_login, the same sign-in the PNL uses, set up once by the owner
with apex_2fa_setup (2026-12-10). Everywhere else this opens a browser and
WAITS for a person to sign in, exactly like `blueink_docs.session --login`:
their password is never typed or read, and none is ever set.

WHY IT DOESN'T COPY THE EVERYDAY CHROME PROFILE (the way apex_payroll does).
Tried that first, 2026-09-03, and it cannot work for this app. Apex's login is
carried in `ApexSession` / `ApexSession.RefreshToken`, and both are
NON-PERSISTENT cookies -- they live in the running browser's memory. Copying a
profile out from under a live Chrome gets whatever stale session was last
flushed to disk, which on Megan's machine was an expired one Apex answers by
redirecting every single page to 'change your password before you continue'.
Enabling session restore didn't recover it either. Meanwhile her own tab was
working fine, because her real session had never touched the disk.

So the session is made HERE, in a browser this module owns, and the run does
its work inside that one browser session. `Identity.TwoFactorRememberMe` IS a
persistent cookie, so once the device is remembered the sign-in is a password
and nothing else -- no code to chase.

WHY THE FIELDS ARE FOUND BY LABEL. Nobody had a logged-in Apex screen in front
of them when this was written, and hard-coding selectors from a screenshot is
how you type a birthday into a hire-date box. So every field is located by the
LABEL a person reads next to it -- 'Last Name', 'Zip', 'Birth Date' -- with the
wordings Apex might use listed as alternatives. Two consequences on purpose:

  * `--explore` writes the real screen's inventory to `apex_screen.json`, so
    the first logged-in run turns guesses into facts.
  * Anything not matched with confidence is NOT typed. It is reported, and the
    person is left for a human to finish. Half a record that says so beats a
    full record that is quietly wrong.

ISOLATION. The browser profile lives at `.apex_profile` inside this module --
under `automations/`, which is one of the paths `day_orchestrator.chrome_guard`
recognises as ours and will not kill as a stray human window. It shares nothing
with apex_payroll's copied CDP profile, so the two can run without colliding.
"""
from __future__ import annotations

import json
import re
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

APEX_URL = "https://apex.herbjoyent.com/"
ROSTER_URL = "https://apex.herbjoyent.com/roster"
# Our own browser profile, not a copy of anybody's. Gitignored by the
# .*_profile rule, same as the other patchright profiles in this repo.
PROFILE_DIR = Path(__file__).resolve().parent / ".apex_profile"

# THE SIGN-IN, KEPT BETWEEN RUNS. Apex's auth cookie is a SESSION cookie: it
# dies when the browser closes, so a persistent profile is not enough and every
# run came up logged out. Megan, 2026-11-10, after signing in five times in one
# evening: "I can't keep signing in." An hourly unattended run on an ICD's
# machine could never have worked at all.
#
# Same answer the rest of the fleet already uses for AppStream and OwnerVille:
# save the storage state, put it back next time. Kept beside the other ECO
# credentials rather than in the repo -- a `git pull` replaces the repo copy,
# and the ICD app may be installed where the user cannot write.
STATE_PATH = Path.home() / ".config" / "lucy-reports" / "apex-state.json"
SCREEN_PATH = Path(__file__).resolve().parent / "apex_screen.json"

# The labels a person reads beside each box. ALL of the stage-one wordings are
# CONFIRMED off the live screen (Megan's screenshots of the whole form,
# 2026-09-03), and four of the guesses they replaced were wrong in ways that
# would have mattered:
#
#   guessed 'state'      real 'State Working In' -- 'state' would ALSO match the
#                        home-address state on the employee's own page, and the
#                        two are different facts: Texas is where they work, their
#                        address can say anything.
#   guessed 'rate'       real 'Rate of Pay' -- and 'Salary' sits directly under
#                        it, taking a number just the same.
#   guessed 'job title'  real 'Position'
#   nothing              real 'Department' -- required, and nobody had mentioned
#                        it until the form was seen end to end.
#
# STAGE TWO IS NOT ON THIS PAGE. Confirmed by seeing all of it: the form ends at
# Security Roles / Module Admin and carries no address, date of birth or Social
# anywhere. Those live on the employee's own record after the first Save, a page
# still nobody has captured.
LABELS: Dict[str, tuple] = {
    # --- Apex User Account --------------------------------------------------
    "first": ("first name",),
    "middle": ("middle name",),
    "last": ("last name",),
    "username": ("user name",),
    "account_email": ("account email",),
    # --- Employment Record --------------------------------------------------
    "hire_date": ("hire date",),
    "pay_frequency": ("pay frequency",),
    "position": ("position",),
    "pay_basis": ("basis of pay",),
    "pay_state": ("state working in",),
    "rate": ("rate of pay",),
    "department": ("department",),
    # --- stage two: 'User Profile & Account' on the employee's record -------
    # Confirmed off a real record (Andrea Herrera, 2026-09-03). Note that
    # 'Street Address' and 'Street Address 2' are separate boxes AND so is
    # 'Apt/PO Box' -- three of them, which is why matching is exact-first.
    "dob": ("date of birth",),
    "gender": ("gender",),
    "address1": ("street address",),
    "apt": ("apt/po box",),
    "address2": ("street address 2",),
    "city": ("city",),
    "state": ("state",),
    "zip": ("zip code",),
    "country": ("country",),
    "home_phone": ("home phone",),
    "mobile_phone": ("mobile phone",),
    # --- stage three: 'Tax & Bank Information' ------------------------------
    # Confirmed 2026-09-05 off /employees/<id>/edit/bank-info.
    # Apex spells it "Claim Dependants" -- with an A. Spelled the usual way it
    # matches nothing, silently, forever.
    "claim_dependents": ("claim dependants", "claim dependents"),
    "marital_status": ("marital status",),
    "tax_state": ("state to be taxed in",),
}

# STAGE TWO lives behind the 'User Profile & Account' tab of a saved employee.
# The record has three tabs: Employment Record, User Profile & Account, and Tax
# & Bank Information -- and the Social is on that THIRD one, which nobody has
# captured and which this report would not type into anyway.
STAGE_TWO_TAB = "User Profile & Account"

# WHICH PHONE BOX. The record has Home Phone and Mobile Phone, and the I-9 asks
# for one number without saying which it is. The existing rows put it in Home
# Phone (Andrea Herrera's reads there), so this follows the office's own habit
# rather than inventing a second convention -- one line to flip if Megan wants
# these in Mobile instead.
PHONE_FIELD = "home_phone"

# The I-9 writes a two-letter state ('TX'); this dropdown holds full names
# ('Texas'). Selecting 'TX' would select nothing at all.
STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida",
    "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
    "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}

# Boxes on that form this report leaves exactly as it finds them:
#   Office        pre-filled text, not an input -- it is the office you are in.
#   Status        already 'Pending', which is what a new start is.
#   Salary        optional, and these people are hourly + commission.
#   Time Clock    both ticked by default; changing either is a policy decision
#   Require Break about how somebody is paid, not a fact off their I-9.
#   Divisions     already holds 'General', and the form's own note says a
#                 division is what puts them on the payroll -- already right.
LEAVE_ALONE = ("office", "status", "salary", "time clock", "require break",
               "divisions",
               # stage two:
               "user name",        # read-only text on the saved record
               "override the user's password",   # a checkbox, and a password
               "send password reset")            # a button that MAILS someone

# WHAT THIS OFFICE PUTS IN THE BOXES THAT NO FORM ANSWERS (Megan, 2026-09-03).
# The same for every new start, so they are settings, not data: a new hire's I-9
# cannot tell you what they are paid or what they are called here. Every one of
# these lands in a SELECT except the rate, so the value has to read EXACTLY as
# the option does -- '400 Sales' picks an option, '400' picks nothing.
DEFAULTS = {
    # ON THE CREATE FORM ONLY, and it is why Save stayed disabled on
    # 2026-12-14: Apex would not accept "user name, status, rate of pay", and
    # Status had never been set because it was not in filler's field list.
    # An existing Pending record already carries one, so this never
    # overwrites anybody's.
    "status": "Active",
    "position": "Sales Rep",
    "rate": "10.00",              # $10/hr, into 'Rate of Pay' (NOT 'Salary')
    "pay_state": "Texas",         # 'State Working In' -- where they WORK, not
                                  # the state on their I-9 address.
    "pay_basis": "Commissions",
    "pay_frequency": "Weekly",
    # The dropdown reads '100 Owner / 200 Admin / 400 Sales / 750 Chips /
    # 900 1099' -- department numbers, and the option text carries the number.
    "department": "400 Sales",
    # Required on the profile page and empty on a Pending record -- it is NOT
    # pre-filled the way an existing employee's is.
    "country": "United States",
}

# The tax tab's own settings, kept apart from DEFAULTS because they are filled
# on a DIFFERENT PAGE. Mixing them would have every stage-one fill report
# 'tax_state: no field matched' -- noise that trains people to ignore the
# warnings that matter.
TAX_DEFAULTS = {
    "tax_state": "Texas",       # 'State to be taxed in' -- same answer as
                                # 'State Working In' on the employment record.
}

# SECURITY ROLE. Required radio group -- Office Admin / ICD Payroll Admin /
# Sales Rep / Owner -- and Megan's answer is Sales Rep (2026-09-03). It is set
# by `set_security_role`, not by the ordinary fill: it is a radio, and radios
# are in NON_TEXT_TYPES precisely so nothing can ever be typed into one.
#
# Matched on the label's EXACT text. A substring match is not safe here when the
# options are 'Office Admin', 'ICD Payroll Admin' and 'Owner': this decides what
# somebody can SEE inside a payroll system, and the difference between Sales Rep
# and ICD Payroll Admin is the difference between their own numbers and
# everyone's.
SECURITY_ROLE = "Sales Rep"

# Nothing on stage one is unanswered any more (Megan settled Department and the
# security role, 2026-09-03). Kept, empty, because the machinery that reports
# unanswered fields is what should carry the NEXT one -- stage two is not
# captured yet, and its fields will land here first.
# Nothing is unanswered any more: Megan added a Gender column to the board's
# New Starts box (2026-09-03) rather than leave the one field Apex requires and
# no form asks for. Kept, empty, because it is the machinery that will carry the
# next unanswerable field if one turns up.
UNANSWERED = ()

# USER NAME. Their email WITHOUT the domain (Megan, 2026-09-09):
# aundrebrowder22@gmail.com -> aundrebrowder22.
#
# The whole email was tried first, because that is what every existing roster
# row shows. Apex refused it on the live form: "This username is not available
# as it is currently being used under another Apex account" -- usernames are
# unique across ALL of Apex, not just this company, so a Gmail address another
# Apex customer has already used is taken. The local part collides far less and
# still reads as the person.
USERNAME_FROM_EMAIL_LOCAL_PART = True

# Saving stage one sends mail: 'Send this user a password reset to their
# Account Email' is TICKED by default on that form. Nothing here unticks it or
# ticks it -- the operator sees the box and decides, because that is an email
# to a real new hire and not this report's call to make.
PASSWORD_RESET_CHECKBOX = ("send this user a password reset",)

# Never typed by this runner, on purpose -- see run.py's SENSITIVE note. Listed
# here so a stray entry in LABELS can never resurrect one.
NEVER_TYPE = ("ssn", "social security", "social", "routing", "account number",
              "bank")

# What must be matched on the ADD ROSTER EMPLOYEE screen before the run types
# anything. Every one of these is marked required by the form itself, and all of
# them are fillable from the I-9 + the board + DEFAULTS.
#
# The address, date of birth and Social are NOT here, and that is the point: they
# are not on this page at all (see LABELS). An earlier version listed them, which
# would have skipped every single person as 'missing required field' on a form
# that never had those boxes.
REQUIRED = ("first", "last", "username", "account_email", "hire_date",
            "pay_frequency", "position", "pay_basis", "pay_state", "rate",
            "department")


def _sync_api():
    """patchright if present (stealth), else plain playwright."""
    try:
        from patchright.sync_api import sync_playwright
        return sync_playwright
    except ImportError:
        from playwright.sync_api import sync_playwright
        return sync_playwright


def _interactive() -> bool:
    """Is somebody at a keyboard? Waiting for a sign-in that can never come is
    worse than failing with a message that says what to do."""
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except Exception:  # noqa: BLE001
        return False


def have_session() -> bool:
    return PROFILE_DIR.exists() and any(PROFILE_DIR.iterdir())


# Any sign-in / account screen, under either prefix Apex serves them from:
#   /Identity/Account/Login      /Account/SendCode
#   /Identity/Account/ChangePassword
_AUTH_PATH = re.compile(r"/(?:identity/)?account/")

# THE CHANGE-PASSWORD PAGE IS NOT A SIGN-IN SCREEN, and it is not a wall.
# Megan, 2026-11-10: "apex ALWAYS goes to reset pw -- you have to use the NAV
# on the left." Every signed-in session lands there, and the prompt never needs
# actioning ([[reference_apex_password_prompt]]). It only looks like a login
# because it has password boxes on it.
# Apex serves this under several prefixes -- the live one on 2026-11-10 was
# /Identity/Account/Manage/ChangePassword (screenshot from Megan). A pattern
# written for /Account/ChangePassword missed the "Manage" segment and read a
# signed-in session as the login page all over again, so this matches
# ChangePassword ANYWHERE under /account/.
_PW_CHANGE = re.compile(r"/(?:identity/)?account/(?:[a-z]+/)*changepassword")


class ApexSession:
    """A browser sitting on Apex, signed in -- waiting for a person if it isn't.

    VISIBLE ONLY WHEN SOMEBODY IS WATCHING. The supervised rehearsal shows
    the window because the person at the keyboard presses Save in it. An
    unattended run on an office machine must not: Lucy ECO runs in the
    background, and an owner's screen is not ours to use (Megan, 2026-11-13 --
    "they almost don't even know Lucy is running on their machine").

    So `visible` is the caller's to state. It stays True by default because
    the only caller today is the watched run, and a run that opens a window
    nobody expected is worse than one that opens none. `eco_run` passes
    False. If this ever ships to offices it also needs a line in
    icd_alerts/visible_windows.ALLOWED, and the sign-in -- which really does
    need a person -- is already there as apex_signin.py.
    """

    def __init__(self, log=print, *, login_timeout_s: int = 600,
                 visible: bool = True, auto_login: bool = False):
        self.log = log
        self.visible = visible
        self.login_timeout_s = login_timeout_s
        # LUCY SIGNS IN BY HERSELF, with the owner's authenticator key
        # (icd_alerts.apex_login, set up once by apex_2fa_setup). Megan,
        # 2026-12-10: "shouldn't raf's eco machine auto login to apex since we
        # set up the authenticator" -- it should, and only the PNL did.
        #
        # OFF BY DEFAULT, ON ONLY FOR THE OFFICE'S OWN RUN (eco_run). The saved
        # login belongs to whichever owner set it up on that machine, so a
        # watched run on one of OUR machines must never pick it up and sign
        # into somebody else's Apex: those keep waiting for a person.
        self.auto_login = auto_login
        self._pw = None
        self.ctx = None
        self.page = None

    def __enter__(self):
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        self._pw = _sync_api()().start()
        try:
            self.ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR), headless=not self.visible,
            no_viewport=True,
            # NO channel="chrome" on purpose. macOS allows one primary Google
            # Chrome instance, so launching the real Chrome while somebody has
            # their own open gets our launch adopted into theirs -- blank
            # about:blank tabs, the failure that broke every browser report on
            # 2026-07-01. The bundled browser is its own process and cannot
            # collide, and Apex is a plain ASP.NET app with no bot-detection to
            # dodge (unlike Tableau, which is why the other modules pay that
            # price).
            args=["--window-size=1500,1000", "--window-position=0,0",
                  # The profile is ours and empty of any human's Google
                  # account, but sync stays off on principle -- these tabs
                  # must never turn up on somebody's other devices.
                  "--disable-sync", "--no-first-run",
                      "--no-default-browser-check", "--disable-infobars"])
        except Exception as e:  # noqa: BLE001
            self._pw.stop()
            self._pw = None
            if "existing browser session" in str(e):
                # One profile, one browser. A second run adopts the first one's
                # window instead of getting its own, and then drives a page
                # nobody is looking at. Say which run is in the way rather than
                # printing thirty lines of patchright stack.
                raise ProfileInUse(
                    "Another run of this report already has the Apex window "
                    "open (the browser profile can only be used once at a "
                    "time). Stop that run with Ctrl+C and close its window, "
                    "then start this one again. Nothing was typed.")
            raise
        self._restore_state()
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.goto(ROSTER_URL, wait_until="domcontentloaded", timeout=60000)
        self.page.wait_for_timeout(2500)
        return self

    def __exit__(self, *exc):
        # Closed gracefully so Chrome writes what it can -- and the session
        # cookie, which Chrome will NOT write, is saved separately.
        try:
            self._save_state()
        except Exception:      # noqa: BLE001 — never fail a run over the cache
            pass
        try:
            if self.ctx:
                self.ctx.close()
        finally:
            if self._pw:
                self._pw.stop()
        return False

    def on_signin_step(self) -> str:
        """Which sign-in screen is showing, for a log line that helps."""
        url = (self.page.url or "").lower()
        # changepassword is deliberately NOT here: it is where a finished
        # sign-in lands, so reporting it as a step still to go had the wait
        # loop announcing progress backwards.
        if _PW_CHANGE.search(url):
            return ""
        for tag, name in (("account/login", "the password page"),
                          ("sendcode", "the 2FA code page"),
                          ("verifycode", "the 2FA code page")):
            if tag in url:
                return name
        return "the sign-in" if _AUTH_PATH.search(url) else ""

    def _say_standing_prompt(self) -> None:
        """Apex's standing change-password page, named so a log reads right.

        Said rather than raised: the session is good, and the only thing this
        page changes is that getting anywhere has to be done IN-APP.
        """
        self.log("  Apex is signed in, sitting on its standing "
                 "change-password prompt — that never needs actioning.")
        self.log("  (navigate with the left-hand nav, not by URL: a URL load "
                 "from this page redirects straight back to it)")

    def password_gate(self) -> bool:
        """Is the standing change-password prompt what is on screen?

        NOT A FAILURE, and nothing raises on it any more. Every signed-in Apex
        session lands here and the prompt never needs actioning (Megan,
        2026-11-10: "apex ALWAYS goes to reset pw -- you have to use the NAV on
        the left").

        It still has to be ASKED, because it changes how you get anywhere: a
        `page.goto('/roster')` from this page redirects straight back to it, so
        navigation has to be in-app -- clicking ROSTER -> Employees -- which is
        what `resources/apex-form-controls.md` says and what run.py's menu
        fallback does.

        The earlier docstring here said this was "seen on a STALE copied
        session -- a freshly signed-in one has never shown it". That was wrong:
        a fresh sign-in on 2026-11-10 went password -> 2FA -> change-password.
        """
        return bool(_PW_CHANGE.search((self.page.url or "").lower()))

    def _restore_state(self) -> None:
        """Put a saved sign-in back, if there is one.

        Cookies only: localStorage is per-origin and Chrome already keeps it in
        the profile. A cookie that has expired is handed over anyway and simply
        does not work -- Apex then shows the login page and the usual wait
        takes over, which is the right outcome and needs no check here.
        """
        try:
            body = json.loads(STATE_PATH.read_text())
        except Exception:      # noqa: BLE001 — no state yet, or unreadable
            return
        cookies = body.get("cookies") or []
        if not cookies:
            return
        try:
            self.ctx.add_cookies(cookies)
            self.log("  (restored a saved Apex sign-in — %d cookie(s))"
                     % len(cookies))
        except Exception as e:  # noqa: BLE001
            self.log("  (saved Apex sign-in could not be restored: %s)"
                     % type(e).__name__)

    def _save_state(self) -> None:
        """Keep this sign-in for the next run. Only when there IS one.

        Saving a logged-out state would overwrite a good one with nothing, so
        the page has to be somewhere real first -- the standing
        change-password prompt counts, since that is where a finished sign-in
        lands.
        """
        if not self.ctx or not self.page:
            return
        if not self.signed_in():
            return
        state = self.ctx.storage_state()
        if not (state.get("cookies") or []):
            return
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps({"cookies": state["cookies"]}))
        try:
            STATE_PATH.chmod(0o600)   # it IS the sign-in; owner only
        except OSError:
            pass
        self.log("  (saved this Apex sign-in for next time)")

    def _adopt_signed_in_page(self) -> bool:
        """Follow the sign-in to whichever TAB it finished in.

        `__enter__` keeps `self.page = ctx.pages[0]`, and Apex's sign-in can
        land somewhere else -- it opens tabs of its own, and a person who
        signed in perfectly well may have used a second one. The old page then
        sits on the login URL for ever while the real session is one tab away,
        which on 2026-11-10 had a run reporting "you're on the password page"
        after Megan had signed in, in the right window.

        Returns True if it moved to a signed-in page.
        """
        try:
            pages = list(self.ctx.pages) if self.ctx else []
        except Exception:      # noqa: BLE001
            return False
        for page in pages:
            if page is self.page:
                continue
            try:
                url = (page.url or "").lower()
            except Exception:  # noqa: BLE001 — a closing tab
                continue
            if "herbjoyent.com" not in url:
                continue
            if _AUTH_PATH.search(url) and not _PW_CHANGE.search(url):
                continue
            self.log("  (the sign-in finished in another tab — following it)")
            self.page = page
            return True
        return False

    def signed_in(self) -> bool:
        """On a real Apex page -- not anywhere in the sign-in flow.

        This used to look only for the LOGIN url, and a live run walked
        straight past a half-finished sign-in: Apex was sitting on
        /Identity/Account/SendCode (the 2FA code screen, ReturnUrl=/roster) and
        this called it signed in, then went hunting for an 'Add Employee'
        button on a page that has never had one.

        So the test is inverted: the sign-in screens are named, and being
        signed in means being somewhere that isn't one of them.

        And they are served under TWO prefixes, which caught this a second
        time. The password page is /Identity/Account/Login, but after it Apex
        sent the 2FA step to a bare /Account/SendCode -- no /Identity -- and a
        check written for the first spelling waved it straight through.
        """
        url = (self.page.url or "").lower()
        if "herbjoyent.com" not in url:
            return False
        if _PW_CHANGE.search(url):
            # Signed in, standing on Apex's own standing prompt. Treating this
            # as logged-out made every session read as a failure: `check_apex`
            # printed "❌ Apex" on a perfectly good login, and require_login
            # raised before run.py could reach the in-app menu fallback that
            # actually works.
            return True
        return not _AUTH_PATH.search(url)

    def require_login(self) -> None:
        """Get to a signed-in Apex: Lucy's own sign-in where the caller turned
        it on (`auto_login`, the office's run), else a person, however long
        their 2FA takes.

        A person's sign-in is never typed for them and their password is never
        read. A hidden window with no sign-in raises rather than waiting for
        somebody who cannot see it.
        """
        if self.signed_in():
            self.log(f"Apex is signed in — {self.page.url}")
            return
        if self._adopt_signed_in_page():
            if self.password_gate():
                self._say_standing_prompt()
            else:
                self.log(f"Apex is signed in — {self.page.url}")
            return
        if self.password_gate():
            self._say_standing_prompt()
            return
        if self.auto_login:
            why = self._sign_in_herself()
            if why is None:
                return
            if not self.visible:
                # Nobody can see a hidden window, so waiting ten minutes for a
                # person to sign in there would only delay the same answer.
                raise NotLoggedIn(
                    "Apex is signed out and Lucy's own sign-in %s. "
                    "Nothing was typed." % why)
            self.log("  (Lucy's own sign-in %s -- waiting for a person)" % why)
        # No tty is NOT a reason to refuse. The wait is already bounded by
        # login_timeout_s, and the person who needs to sign in is looking at
        # the window, not at whichever shell launched it -- refusing outright
        # meant the run died instantly when driven from anywhere but a
        # terminal, which is most of the ways it actually gets started.
        if not _interactive():
            self.log("  (no terminal here — waiting for the sign-in anyway, "
                     f"up to {self.login_timeout_s // 60} minutes)")
        self.log("")
        self.log("  Apex wants a sign-in. The window is open — sign in there.")
        self.log("  Nothing is typed for you and no password is read; this")
        self.log("  waits until the ROSTER loads — through the 2FA code too,")
        self.log("  so take as long as you need.")
        deadline = time.time() + self.login_timeout_s
        said = ""
        while time.time() < deadline:
            self.page.wait_for_timeout(2000)
            step = self.on_signin_step()
            if step and step != said:
                self.log(f"  ...waiting — you're on {step}")
                said = step
            if self.password_gate():
                self._say_standing_prompt()
                return
            if self.signed_in() and "herbjoyent" in (self.page.url or ""):
                self.log(f"  signed in — {self.page.url}")
                return
            # The tab this started on may not be the tab they finished in.
            if self._adopt_signed_in_page():
                if self.password_gate():
                    self._say_standing_prompt()
                else:
                    self.log(f"  signed in — {self.page.url}")
                return
        raise NotLoggedIn(
            f"Nobody signed in within {self.login_timeout_s // 60} minutes. "
            "Nothing was typed.")


    def _sign_in_herself(self) -> Optional[str]:
        """Sign in with the owner's saved login + authenticator code.

        None when it worked; otherwise a few words on why not -- never a
        value. The same one-try, stop-after-MAX_FAILS rule as the PNL's
        sign-in (they share apex_login's count), so a wrong password is never
        tried over and over until Apex locks the owner out.

        NOT UNDER apex_guard. The PNL signs in inside the read-only lock
        because it only ever reads; this run's whole job is to save new
        employee records, so the lock would stop the very thing it is for.
        The sign-in itself is the same two forms either way.
        """
        try:
            from automations.icd_alerts import apex_login as L
        except Exception as e:  # noqa: BLE001
            return "could not load (%s)" % type(e).__name__
        login = L.creds()
        if not login:
            return ("is not set up on this computer (the owner runs "
                    "apex_2fa_setup once)")
        if L.stopped():
            return ("stopped after %d failed tries in a row -- a person has "
                    "to sign in once" % L.MAX_FAILS)
        self.log("  Apex is signed out -- Lucy is signing in with the "
                 "owner's authenticator")
        if L.mfa_on_but_bounced(self.page):
            ok, step = L.sign_in_again(self.page, login, log=self.log)
        else:
            ok, step = L.sign_in(self.page, login, log=self.log)
        if not ok:
            return step
        if self.signed_in() or self._adopt_signed_in_page():
            self.log("  signed in by Lucy -- %s" % self.page.url)
            if self.password_gate():
                self._say_standing_prompt()
            return None
        return "ended on %s" % L.where(self.page)


class NotLoggedIn(RuntimeError):
    pass


class ProfileInUse(RuntimeError):
    """A second run tried to open a browser the first one already has."""


class PasswordChangeRequired(RuntimeError):
    """NO LONGER RAISED. Kept so the existing `except` clauses still import.

    It was raised whenever Apex showed its change-password page, on the
    understanding that the page meant the account was held. It does not: every
    signed-in session lands there and the prompt never needs actioning (Megan,
    2026-11-10: "apex ALWAYS goes to reset pw -- you have to use the NAV on the
    left"). So `check_apex` printed "❌ Apex" on a good login and the supervised
    fill exited with the page in front of the person.

    What it got right, and what `_say_standing_prompt` keeps: that page is NOT
    a login page, however many password boxes are on it, and nobody should be
    sent off to sign in again over it.

    Nobody but the account holder can clear this. This automation does not set
    passwords, so it stops here every time and names the screen.
    """


# ------------------------------------------------------------- field finding

# Label matching runs in TWO passes: exact first, then substring. Stage two
# forced this. 'Street Address' and 'Street Address 2' sit one above the other,
# so a substring match on 'street address' hits both, reads as ambiguous, and
# fills neither -- while an exact match on the label's text (asterisk and
# padding stripped) lands on exactly one. The substring pass is still there
# underneath for labels we only half know.
_FIND_JS = r"""(args) => {
  const labels = args.labels, exact = args.exact;
  const out = [];
  const seen = new Set();
  const vis = el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const push = (el, how, text) => {
    if (!el || seen.has(el)) return;
    seen.add(el);
    out.push({how, text, tag: el.tagName.toLowerCase(),
              type: el.getAttribute('type') || '',
              name: el.getAttribute('name') || '',
              id: el.id || '', visible: vis(el),
              readonly: el.hasAttribute('readonly') || el.disabled === true});
  };
  const norm = t => t.replace(/\*/g, '').replace(/\s+/g, ' ').trim().toLowerCase();
  const hit = t => exact ? labels.some(l => norm(t) === l)
                         : labels.some(l => norm(t).includes(l));
  for (const el of document.querySelectorAll('label')) {
    const t = (el.innerText || '').trim().toLowerCase();
    if (!t) continue;
    if (!hit(t)) continue;
    let f = el.htmlFor ? document.getElementById(el.htmlFor) : null;
    if (!f) f = el.querySelector('input,select,textarea');
    if (!f) {                       // label above/beside its box
      let n = el.nextElementSibling;
      for (let i = 0; i < 3 && n; i++, n = n.nextElementSibling) {
        const c = n.matches('input,select,textarea') ? n
                : n.querySelector('input,select,textarea');
        if (c) { f = c; break; }
      }
    }
    if (f) push(f, 'label', t);
  }
  if (!exact) {
    for (const el of document.querySelectorAll('input,select,textarea')) {
      const attrs = [el.getAttribute('aria-label'), el.getAttribute('placeholder'),
                     el.getAttribute('name'), el.id].filter(Boolean)
                    .join(' ').toLowerCase();
      if (labels.some(l => attrs.includes(l.replace(/ /g, '')) || attrs.includes(l)))
        push(el, 'attr', attrs.slice(0, 60));
    }
  }
  return out;
}"""


# Input types that can never hold one of our values. A checkbox is not where a
# name goes, and excluding them is not just tidiness: on the real Add Employee
# screen the label 'Send this user a password reset to their Account Email'
# CONTAINS the words 'Account Email', so the account-email lookup matched both
# that checkbox and the actual box, called it ambiguous, and refused to fill a
# required field. Dropping non-text controls leaves exactly one answer -- and
# keeps that checkbox, which mails a real new hire, permanently out of reach.
NON_TEXT_TYPES = {"checkbox", "radio", "button", "submit", "reset", "hidden",
                  "file", "image"}


def _evaluate(page, script, arg):
    """page.evaluate, but a navigation mid-call is retried instead of fatal.

    Apex redirects while these lookups run -- an unfinished sign-in bounces
    every page -- and 'Execution context was destroyed' took down a whole run
    of 24 people at person one. A destroyed context means the page moved, so
    the answer is to let it settle and ask again, once.
    """
    try:
        return page.evaluate(script, arg)
    except Exception as e:  # noqa: BLE001
        if "context was destroyed" not in str(e).lower():
            raise
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1500)
        return page.evaluate(script, arg)


def find_field(page, semantic: str) -> Optional[dict]:
    """The one input that means `semantic`, or None if it isn't unambiguous.

    Ambiguity is a refusal, not a coin toss. 'Address' matching both 'Address 1'
    and 'Address 2' means we do not know which is which, so nothing is typed and
    the caller reports it -- the alternative is putting a home address in an
    apartment box on somebody's payroll record.
    """
    for exact in (True, False):
        for label in LABELS.get(semantic, ()):
            hits = [h for h in _evaluate(
                        page, _FIND_JS, {"labels": [label], "exact": exact})
                    if h["visible"] and not h["readonly"]
                    and not (h["tag"] == "input"
                             and (h["type"] or "").lower() in NON_TEXT_TYPES)]
            # A more specific later label ('address 2') can also match an
            # earlier broad one; take the first wording landing on ONE box.
            if len(hits) == 1:
                hit = dict(hits[0])
                hit["semantic"] = semantic
                hit["matched_label"] = label
                hit["exact"] = exact
                return hit
    return None


def _selector(hit: dict) -> str:
    if hit.get("id"):
        return f"#{hit['id']}"
    if hit.get("name"):
        return f"{hit['tag']}[name=\"{hit['name']}\"]"
    raise RuntimeError(f"Apex field {hit.get('semantic')} has neither an id nor "
                       "a name attribute — can't address it safely.")


def plan_fill(page, values: Dict[str, str]) -> tuple:
    """(matched, unmatched) without typing a thing.

    `matched` is [(semantic, value, hit)]; `unmatched` is [(semantic, why)].
    This is what --preview prints and what --live types, so what you approve is
    exactly what happens.
    """
    matched, unmatched = [], []
    for semantic, value in values.items():
        if any(bad in semantic for bad in NEVER_TYPE):
            unmatched.append((semantic, "never auto-typed — enter by hand"))
            continue
        hit = find_field(page, semantic)
        if not hit:
            unmatched.append((semantic, "no field on this screen matched "
                                        f"{'/'.join(LABELS.get(semantic, ()))}"))
            continue
        matched.append((semantic, value, hit))
    return matched, unmatched


def _option_like(page, sel: str, want: str) -> Optional[str]:
    """The dropdown option that means `want`, or None.

    Exact first, then a looser match, because the wording we carry and the
    wording Apex shows are written by different people. The filing statuses are
    the live case: the W-4 says 'Married filing jointly or Qualifying surviving
    spouse' and Apex's list may just say 'Married filing jointly'.

    Returning None is the important half. Handing a select a value it does not
    have selects NOTHING, silently -- the bug that would have left every state
    blank until 'TX' was turned into 'Texas'. A miss here is reported instead.
    """
    options = page.locator(f"{sel} option").all_text_contents()
    def fold(t):
        return " ".join(str(t or "").split()).strip().lower()
    w = fold(want)
    for opt in options:
        if fold(opt) == w:
            return opt.strip()
    for opt in options:
        o = fold(opt)
        if o and (o.startswith(w) or w.startswith(o)):
            return opt.strip()
    for opt in options:
        o = fold(opt)
        if o and (o in w or w in o):
            return opt.strip()
    return None


def apply_fill(page, matched: List[tuple], log=print) -> tuple:
    """Type the approved values. Returns (filled, problems).

    Nothing is submitted here -- saving is the caller's explicit step, so a bad
    match is still recoverable on screen. A dropdown with no matching option is
    left alone and reported rather than silently staying on 'Select'.
    """
    done, problems = 0, []
    for semantic, value, hit in matched:
        sel = _selector(hit)
        el = page.locator(sel).first
        if hit["tag"] == "select":
            option = _option_like(page, sel, value)
            if option is None:
                problems.append(
                    (semantic, f"{value!r} isn't one of the options on "
                               f"{hit['matched_label']!r} — left unset"))
                continue
            el.select_option(label=option, timeout=8000)
            log(f"    {semantic:9} -> {hit['matched_label']!r} = {option!r}")
        else:
            el.fill("", timeout=8000)
            el.type(value, delay=25)
            log(f"    {semantic:9} -> {hit['matched_label']!r} ({sel})")
        done += 1
    return done, problems


# The Social's boxes, looked up SEPARATELY from LABELS on purpose. Keeping them
# out of LABELS means plan_fill -- the path every ordinary value travels -- has
# no way to reach them even by accident; the only thing that can put a number
# here is `fill_ssn`, which takes a Secret a person typed.
#
# CONFIRMED off the real screen (2026-09-05, /employees/<id>/edit/bank-info).
# There are TWO boxes, not one: the page shows the existing number masked
# ('***-**-7663') and then asks for 'Change SSN' and 'Confirm SSN'. Filling one
# and not the other saves nothing, so this fills both or neither.
# W-4 Step 1(c), all three boxes, settled 2026-09-09. Exactly one is ticked on
# every one of 30 signed packets, so the keys were certain from the data -- but
# WHICH was which was not, and the two available signals disagreed. By placement
# order chk004 looked like Married Filing Jointly; by dependents it looked like
# Head of Household (2 of 2 of its people claimed dependents, against 1 of 4 of
# 6471's). Megan opened the two forms and the DEPENDENTS signal was right:
# Ashari Evans (chk004) is Head of household, Michael Moore (6471) is Married
# filing jointly. Placement order would have swapped them onto a real tax
# record, which is why neither was guessed.
# APEX'S WORDING, not the W-4's. The W-4 calls the middle one "Married filing
# jointly or Qualifying surviving spouse" and that is the string that was being
# sent -- no row in Apex's list carries it. Everybody on Single went in; the
# only two that failed were the jointly ones, which is exactly what a value
# that is not on the list looks like.
#
# Apex's own rows, off the open dropdown (Megan, 2026-09-17), include both
# "Married filing jointly" and a longer "Married Filing Jointly or Surviving
# Spouse" -- note: no "Qualifying". The short form is what is sent, because it
# matches the first exactly and is a prefix of the second, and it cannot
# collide with "Married Filing Joint, both spouses working" or ", one spouse
# working", which are different statuses entirely.
MARITAL_BY_FLAG = {
    "filing_single": "Single or Married filing separately",
    "filing_mfj": "Married filing jointly",
    "filing_hoh": "Head of household",
}
MARITAL_SINGLE = MARITAL_BY_FLAG["filing_single"]

SSN_CHANGE_LABELS = ("change ssn", "social security number", "ssn")
SSN_CONFIRM_LABELS = ("confirm ssn", "confirm social security number")

# The Social lives on the employee's third tab. Its URL is the record's own with
# /edit/bank-info on the end, which is how the run gets there without hunting
# for a tab by name.
BANK_INFO_SUFFIX = "/edit/bank-info"


def _one_field(page, labels):
    """The single visible box matching any of `labels`, or None."""
    for exact in (True, False):
        for label in labels:
            hits = [h for h in _evaluate(
                        page, _FIND_JS, {"labels": [label], "exact": exact})
                    if h["visible"] and not h["readonly"]
                    and not (h["tag"] == "input"
                             and (h["type"] or "").lower() in NON_TEXT_TYPES)]
            if len(hits) == 1:
                hit = dict(hits[0])
                hit["matched_label"] = label
                return hit
    return None


def fill_ssn(page, secret) -> bool:
    """Type ONE Social into BOTH boxes, from a Secret the operator typed.

    All-or-nothing: if either box is missing, nothing is typed anywhere. A
    Social in 'Change SSN' with 'Confirm SSN' left empty does not save, and a
    Social typed into some other box on a payroll page is worse than a failure
    that says so.

    The value is revealed for exactly as long as it takes to type it, and it is
    never returned, logged or stored.
    """
    change = _one_field(page, SSN_CHANGE_LABELS)
    confirm = _one_field(page, SSN_CONFIRM_LABELS)
    if not change or not confirm or change["id"] == confirm["id"]:
        return False
    for hit in (change, confirm):
        el = page.locator(_selector(hit)).first
        el.fill("", timeout=8000)
        el.type(secret.reveal(), delay=20)
    return True


def set_security_role(page, role: str = SECURITY_ROLE) -> bool:
    """Tick the Security Roles radio whose label reads exactly `role`.

    Returns False and clicks NOTHING if that label isn't on the page or if more
    than one matches. The wrong radio here is not a typo -- it is somebody
    seeing the whole office's payroll instead of their own.
    """
    hits = page.evaluate("""(want) => {
      const out = [];
      for (const el of document.querySelectorAll('input[type="radio"]')) {
        let text = '';
        const lab = el.closest('label')
          || (el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null);
        if (lab) text = (lab.innerText || '').trim();
        if (text.toLowerCase() === want.toLowerCase())
          out.push({id: el.id || '', name: el.getAttribute('name') || '', text});
      }
      return out;
    }""", role)
    if len(hits) != 1:
        return False
    hit = hits[0]
    sel = f"#{hit['id']}" if hit["id"] else f'input[type="radio"][name="{hit["name"]}"]'
    page.locator(sel).first.check(timeout=8000)
    return True


# ---------------------------------------------------------------- explore

def explore(session: "ApexSession") -> dict:
    """Inventory the screen that is open, and save it.

    Read-only. Run it once on a logged-in machine with the Add Employee form
    open and `apex_screen.json` turns every guess in LABELS into a fact -- and
    tells you the exact wording for anything that didn't match.
    """
    page = session.page
    inv = page.evaluate("""() => {
      const f = [];
      for (const el of document.querySelectorAll('input,select,textarea')) {
        const r = el.getBoundingClientRect();
        let lab = '';
        if (el.id) {
          const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
          if (l) lab = (l.innerText || '').trim();
        }
        f.push({tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '',
                name: el.getAttribute('name') || '', id: el.id || '',
                placeholder: el.getAttribute('placeholder') || '',
                aria: el.getAttribute('aria-label') || '', label: lab,
                visible: r.width > 0 && r.height > 0});
      }
      return {url: location.href, title: document.title, fields: f};
    }""")
    resolved = {}
    for semantic in LABELS:
        hit = find_field(page, semantic)
        resolved[semantic] = (f"{hit['matched_label']} -> "
                              f"{hit.get('id') or hit.get('name')}") if hit else None
    inv["resolved"] = resolved
    SCREEN_PATH.write_text(json.dumps(inv, indent=2) + "\n")
    return inv
