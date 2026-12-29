"""SaraPlus mechanics, shared by every report that reads the Reporting Hub.

EVERY SARAPLUS IS THE SAME (Megan 2026-09-10) — same element ids, same grids,
same column indices, same row markers — so these live in ONE file and a site
change is one fix for every office and every report, not a hunt through
per-report copies.

NOTHING HERE KNOWS WHOSE ACCOUNT IT IS. No credentials, no profile directory,
no sheet, no channel: the caller passes a page and a login. That is not tidiness
— it is what lets `automations/icd_alerts` ship to an ICD's laptop without
carrying Alphalete's workbook id, Slack channel and iMessage groups along with
it, which importing `alphalete_sales_board.config` would do.

Lifted verbatim out of `alphalete_sales_board/sara.py` on 2026-09-10, comments
and all. Those comments are the expensive part — each one is a live-site failure
somebody already paid for (the Telerik date blob, the 404-that-looks-like-a-
changed-selector, domcontentloaded-not-networkidle). Read them before
"simplifying" anything here.

Python 3.9-safe and platform-neutral: this runs on the Lucys AND on ICD laptops,
which are not machines we set up.
"""
from __future__ import annotations

import re
import datetime as dt
import time
from typing import Dict, List, Optional

LOGIN_URL = "https://ui.saraplus.com"

HUB_PATH = "Reports/ReportingHub.aspx"

FIELD_START = "ctl00_MainContent_rdpOrderDashStartDate"
FIELD_END = "ctl00_MainContent_rdpOrderDashEndDate"
COMBO_INPUT = "#ctl00_MainContent_rcbOrderDashOptions_Input"
SUBMIT = "#MainContent_rbOrderDashSubmit"

GRID_ATT = "#ctl00_MainContent_rgOrderDashboard_ATT_ctl00"
GRID_ALL = "#ctl00_MainContent_rgOrderDashboard_ctl00"
GRID_INTERNET = "#ctl00_MainContent_rgOrderDash_ATT_Internet_ctl00"
# THE ONLY GRID WITH REAL CREDIT CHECKS. The 'AT&T Internet' Records above
# count everyone put on the tablet; 'Wireless' splits that into Credit Checked
# and Credit Passed (probe 2026-10-23, Carlos's three alerts). Its labels sit
# in a separate frozen-header table, '<grid>_Header'.
SERVICE_WIRELESS = "Wireless"
GRID_WIRELESS = "#ctl00_MainContent_rgOrderDashboard_Wireless_ctl00"
# Found BY LABEL, and these exact words are also the keys they travel under.
CREDIT_LABELS = ("Credit Checked", "Credit Passed")
# What an NDS line is made of (Carlos 2026-10-22: upgrades, tablets and
# wearables "shouldn't be counted as the sales that we made").
LINE_LABELS = ("New Lines", "Port Lines", "Upgrade Lines", "Tablets", "Wearables")

# 0-based column indices, per grid.
COL_ROWTYPE = 1
COL_ATT = {"name": 2, "internet_sales": 9, "internet_upgrades": 10,
           "aia_sales": 11, "wireless_lines_sold": 14}
COL_ALL = {"name": 2, "dtv": 4}
COL_INTERNET = {"name": 2, "records": 3}

# The row-type marker that means "this row is one rep". The AT&T Internet grid
# uses a DIFFERENT one -- 6_Agent, not 5_Agent -- and reading it with the wrong
# marker returns an empty result rather than a wrong one.
AGENT_ROW = "5_Agent"
AGENT_ROW_INTERNET = "6_Agent"

GRID_TIMEOUT_MS = 90_000
NAV_TIMEOUT_MS = 60_000


class SaraError(RuntimeError):
    pass


class SaraPasswordWall(SaraError):
    """SaraPlus served its Change Password page. Its OWN type because the
    caller has to do something specific about it -- retry on a fresh profile --
    and `except SaraError` must not swallow that decision."""
    pass


class SaraPasscodeWall(SaraError):
    """SaraPlus wants an emailed code to trust THIS BROWSER (/Security/, e.g.
    VerifyPasscode.aspx, with a session id in the url -- so the password was
    accepted). Deliberately NOT a SaraPasswordWall: the heal answers that one
    by throwing the profile away, and a brand-new profile is a brand-new
    browser, so against this page the heal earns a fresh challenge every time
    and then calls the account expired. Khalil's laptop, 2026-09-18: two
    "set a new password" alerts for a password that was fine. Needs a person
    to type the code into the profile the job actually uses."""
    pass


class SaraPasswordChangeRequired(SaraError):
    """The wall survived a brand-new profile, so SaraPlus really is demanding a
    new password. Megan 2026-09-12: 'sara asks every few weeks for a new PW
    update' -- so this is a NORMAL, RECURRING event, not a breakage. Needs a
    human: only a person can choose a password."""
    pass


# SARAPLUS'S SECURITY AREA -- the browser-verification wall, NOT a password
# problem. Everything under /Security/ on the dealer session root
# (https://www.saraplus.com/e/(S(<session>))/Security/...) is SaraPlus saying
# "it appears that this is a new location or browser" and refusing to serve
# the Hub until an emailed passcode clears. The session id in that url is the
# proof: the PASSWORD WAS ACCEPTED before we ever got here.
#
# 2026-09-12, read the wrong way twice: the sales board sweep failed 3 passes
# with only "landed somewhere unexpected" (reads like a moved page), and the
# first fix called it a forced password change (reads like an expired
# password). Megan: the SaraPlus password had not changed. Both wrong for the
# same reason -- the URL was never checked against what /Security/ means.
# rc_contact_sync already hit this wall on the B2B account on 2026-09-03 and
# built the passcode flow for it; the shared login never got one, so it walks
# into the challenge and gives up. [[reference_saraplus_reporting_hub]]
SECURITY_PATH = "/security/"

# THE RESET PAGE IS A PROFILE SYMPTOM, NOT AN ACCOUNT ONE. Proved on
# 2026-09-12 by running the SAME credential three ways within one minute:
#
#   Megan's incognito Chrome        -> DealerPages/SubmitOrders.aspx   OK
#   a brand NEW empty profile here  -> DealerPages/SubmitOrders.aspx   OK
#   the sweep's .saraplus_profile   -> Security/ResetPassword.aspx     STUCK
#
# Same account, same password file, same machine, same minute. The only
# variable was the Chrome profile, and moving it aside fixed the sweep on the
# very next tick after 30 straight failures.
#
# So do NOT read this page's words as truth about the account. It says "SARA
# Plus requires a reset of your SARA Password" and that sentence is a lie about
# everything except this browser -- it cost a whole day, two password changes
# Megan did not need to make, and three wrong diagnoses in a row:
#   "SaraPlus moved a page" -> "the password expired" -> "a passcode challenge"
# Megan said twice that the password had not changed. She was right twice.
#
# THE FIRST THING TO TRY IS ALWAYS THE PROFILE.
RESET_PATH = "/security/resetpassword.aspx"
RESET_WORDS = ("requires a reset of your sara password", "change password")


def _is_password_reset(page, url: str) -> bool:
    if RESET_PATH in (url or "").lower():
        return True
    try:
        body = (page.evaluate("() => (document.body.innerText || '')") or "").lower()
    except Exception:  # noqa: BLE001
        return False
    return any(w in body for w in RESET_WORDS)


def _stuck_profile_error(url: str, email: str, creds_hint: str,
                         profile_hint: str = "this report's Chrome profile") -> "SaraError":
    return SaraError(
        "SaraPlus served its Change Password page to %s (%s). READ THIS BEFORE "
        "TOUCHING THE PASSWORD: that page is almost always about THIS BROWSER "
        "PROFILE, not the account. On 2026-09-12 the identical credential went "
        "straight into DealerPages from an incognito window AND from a new "
        "empty profile, while this profile got stuck here for 30 passes. "
        "FIX, in order: (1) move %s aside -- it is only browser state and the "
        "next run recreates it; the sweep recovered on the very next tick. "
        "(2) ONLY if a brand-new empty profile ALSO lands here is the account "
        "really being asked to reset, in which case sign in at %s and set a "
        "new password (8-15 chars, 1 upper, 1 lower, 1 number, not the last 5, "
        "and no run of 3+ characters from the old one), then store it with "
        "set_credentials (%s). Nothing was read and nothing was written."
        % (email, url, profile_hint, LOGIN_URL, creds_hint))


def _int(v) -> int:
    try:
        return int(str(v).strip().replace(",", "") or 0)
    except (TypeError, ValueError):
        return 0


def strip_office(name: str) -> str:
    """'FIRST LAST (CODE)- COMPANY' -> 'FIRST LAST'. The 'All' grid decorates
    every name with the office code; the AT&T grid does not."""
    import re
    return re.sub(r"\s*\([^)]+\).*$", "", str(name or "")).strip().upper()


# --- browser ----------------------------------------------------------------
def _open_login_form(page) -> None:
    """Get from the landing page to the username form.

    The header LOGIN link is a plain <a href=".../servicepages/login.aspx">.
    On 2026-09-18 two ICD laptops (Kash 11:53, Cyrus 13:26) found the link but
    the click sat 30s and timed out -- the element was there, just not
    clickable yet -- and both recovered on the next tick. So: a short click,
    and if that stalls, go to the link's own href, which is all the click did.
    """
    link = page.locator('a:has-text("LOGIN")').first
    try:
        link.click(timeout=10000)
        return
    except Exception:  # noqa: BLE001 -- any stall here gets the same fallback
        # FIFTEEN SECONDS, not five. On 2026-09-19 Carlos's B2B machine waited
        # the full 10s click and then 5s more without the LOGIN link rendering
        # at all -- a slow page, not a broken one: it read fine two minutes
        # later, and three other offices were reading the whole time. Five
        # turned one slow load into a red alert in the corrections channel.
        href = link.get_attribute("href", timeout=15000)
        if not href:
            raise
    page.goto(href, wait_until="domcontentloaded")


# How long the post-submit redirect may take before "still on the login page"
# means it. Polled, so a fast login costs nothing extra.
LOGIN_SETTLE_MS = 20_000
LOGIN_POLL_MS = 500


_LAST_TYPED = "typed ?"


def _field_value(page):
    """What the password field holds right now, or None if it cannot be asked."""
    try:
        return page.evaluate(
            "() => (document.querySelector('#ctl00_MainContent_txtPassword') || {}).value")
    except Exception:  # noqa: BLE001
        return None


def _login_page_message(page) -> str:
    """Whatever the login page is telling the person -- 'Invalid login',
    'account locked' -- read off the usual ASP.NET message spots. "" when
    there is none, or when the page cannot be asked (a fake page in tests)."""
    try:
        text = page.evaluate(
            r"""() => {
                 const pick = sel => [...document.querySelectorAll(sel)]
                   .map(e => (e.innerText || '').trim())
                   .filter(t => t && t.length < 300 && !/\{1\}|##LOC/.test(t));
                 // Labels, validation summaries AND Telerik's RadWindow
                 // alert text -- SaraPlus says "invalid login" in a popup,
                 // not in a label (2026-09-22: a bounce read "no error
                 // shown" because only labels were asked).
                 const said = pick('[id*="Error"], [id*="Msg"], [id*="Message"],'
                   + ' [id*="lbl"], .validation-summary-errors, .alert, .error,'
                   + ' .rwDialogText, [class*="rwDialog"], .RadWindow');
                 const u = document.querySelector('#ctl00_MainContent_txtUserName');
                 const p = document.querySelector('#ctl00_MainContent_txtPassword');
                 const body = (document.body && document.body.innerText || '')
                   .replace(/\s+/g, ' ').trim().slice(0, 400);
                 // SaraPlus puts "You have entered an invalid email/password"
                 // in a plain span with no id or class (Khalil, 2026-09-22
                 // 10:56 -- the body carried it while every selector above
                 // came back empty). Read the sentence off the body itself.
                 const m = body.match(/[^.!?]*\b(invalid|incorrect|locked|expired|disabled|not recognized)\b[^.!?]*[.!?]?/i);
                 if (!said.length && m) said.push(m[0].trim());
                 // THE POPUP AFTER THE PASSWORD. On some accounts login.aspx
                 // opens a Telerik RadWindow ("rwRegisterType", loading
                 // RegisterType.aspx) once the password is accepted and
                 // waits for a choice -- a person clicks, the hidden read
                 // sits on the login page with no error (Khalil, 2026-09-22:
                 // .ASPXAUTH present, fields still filled, nothing said).
                 // Say whether it is open and what it offers.
                 let popup = 'popup: none';
                 try {
                   const win = document.getElementById('ctl00_MainContent_rwRegisterType');
                   const shown = win && getComputedStyle(win).display !== 'none';
                   const fr = win && win.querySelector('iframe');
                   let inside = '';
                   if (fr && fr.contentDocument) {
                     const d = fr.contentDocument;
                     inside = ' text: ' + (d.body && d.body.innerText || '').replace(/\s+/g,' ').trim().slice(0, 300)
                       + ' controls: ' + [...d.querySelectorAll('input,button,a,select')]
                         .map(e => (e.tagName + ' ' + (e.id || e.name || '') + ' ' + (e.value || e.textContent || '').trim().slice(0, 40)).trim())
                         .filter(t => !/__|_TSM|_TSSM|ClientState/.test(t)).slice(0, 12).join(' ; ');
                   }
                   popup = 'popup: ' + (shown ? 'OPEN' : 'closed') + (fr ? ' src=' + fr.src : '') + inside;
                 } catch (e) { popup = 'popup: could not read (' + e + ')'; }
                 // A PLAIN VERDICT, first. On 2026-09-23 the sentence sat in
                 // the body and the capture still said "nothing", so the box
                 // on Khalil's Mac told Francia the password was NOT rejected
                 // while SaraPlus was saying exactly that. Test, don't parse.
                 const rejected = /invalid (email|login|password|user)|incorrect (password|login)|account (is )?locked|too many attempts/i.test(body);
                 return (rejected ? 'REJECTED: ' + (body.match(/[^.]{0,60}(invalid|incorrect|locked|too many)[^.]{0,60}/i) || ['invalid login'])[0].trim() + ' | ' : '')
                   + (said.length ? said.join(' | ') : '')
                   + ' [title: ' + document.title + '; user field: '
                   + (u ? (u.value ? 'filled' : 'EMPTY') : 'missing')
                   + '; password field: '
                   + (p ? (p.value ? 'filled' : 'EMPTY') : 'missing')
                   + '; ' + popup + '; body: ' + body + ']';
               }""")
        text = " ".join(str(text or "").split())
        # "nothing" stays the marker _as_owner_problem keys on: no message
        # from the page itself, whatever the diagnostics after it say.
        if text.startswith("REJECTED:"):
            return text[:900]
        return (text if not text.startswith(" [") and not text.startswith("[")
                else "nothing -- no error shown" + text)[:900]
    except Exception:  # noqa: BLE001
        return ""


def _login(page, email: str, password: str, *, login_url: str = LOGIN_URL,
           creds_hint: str = "the saved SaraPlus login", log=print) -> str:
    """Sign in and return the DealerPages base url. Raises if we land back on
    the login page -- a silent bounce there is how a whole day of sweeps can
    read as 'no sales' instead of 'not logged in'."""
    page.goto(login_url, wait_until="networkidle")
    _open_login_form(page)
    page.fill("#ctl00_MainContent_txtUserName", email)
    page.wait_for_selector("#ctl00_MainContent_txtPassword", state="visible")
    # Typed character by character on purpose: the site is old ASP.NET and its
    # field handlers drop a value that arrives in one paste-like event.
    page.click("#ctl00_MainContent_txtPassword")
    field = page.locator("#ctl00_MainContent_txtPassword")
    # press_sequentially is the current name; older builds only have type().
    # The runner's patchright is not necessarily the laptop's, and a login is
    # the worst place to find that out.
    if hasattr(field, "press_sequentially"):
        field.press_sequentially(password, delay=50)
    else:
        field.type(password, delay=50)
    # DID THE FIELD TAKE IT? A password a person types by hand works while the
    # same one typed here is refused (Khalil, 2026-09-23) -- so read the field
    # back. Never the value itself; only whether it matches and how long it is.
    held = _field_value(page)
    if held is not None and held != password:
        try:
            page.fill("#ctl00_MainContent_txtPassword", password)
        except Exception:  # noqa: BLE001
            pass
        held = _field_value(page)
    global _LAST_TYPED
    _LAST_TYPED = ("typed %d chars, field holds %s%s"
                   % (len(password), "?" if held is None else len(held),
                      "" if held in (None, password) else " -- DIFFERENT"))
    with page.expect_navigation():
        page.click("#MainContent_btnLogin")
    # LET THE REDIRECT LAND. The login is an ASP.NET postback: the first
    # navigation after the click can be login.aspx itself, with the hop to
    # DealerPages/ still to come. Reading the url straight off the postback
    # called that "still on the login page" -- Khalil's machine, 123 times
    # between 12:30 and 21:29 on 2026-09-21, from the minute its hidden read
    # moved from the stripped headless browser to full Chrome (whose timing
    # differs) and while the password was demonstrably fine (it had cleared
    # the passcode wall an hour before). So: wait for the url to leave the
    # login page, up to LOGIN_SETTLE_MS, before calling it a failure.
    url = page.url
    waited = 0
    while "login" in url.lower() and waited < LOGIN_SETTLE_MS:
        page.wait_for_timeout(LOGIN_POLL_MS)
        waited += LOGIN_POLL_MS
        url = page.url
    if "login" in url.lower():
        # SAY WHAT THE PAGE SAYS. "Still on the login page" covers a wrong
        # password, a locked account and a redirect that never came, and
        # they need different people. The page's own message tells them
        # apart; no message at all is its own answer (see _as_owner_problem).
        said = _login_page_message(page)
        raise SaraError(
            "SaraPlus login failed -- still on the login page after submit "
            "(waited %ds; url %s; page says: %s; %s). Check the credentials in %s "
            "(a password change is the usual cause); nothing was written."
            % (waited // 1000, url, said or "nothing -- no error shown",
               _LAST_TYPED, creds_hint))
    # THE CHANGE PASSWORD PAGE, raised as its OWN type so the caller can run
    # the one test that tells a stuck profile from a real demand: try again on
    # a brand-new profile. See login_healing().
    if _is_password_reset(page, url):
        raise SaraPasswordWall(
            _stuck_profile_error(url, email, creds_hint).args[0])
    # TWO LANDING PAGES: a remembered browser lands on DealerPages/, some
    # logins land straight on Reports/ReportingHub.aspx. Splitting on
    # 'DealerPages/' alone called that second one "somewhere unexpected" and
    # threw away a login that had in fact just succeeded.
    if "DealerPages/" not in url and "Reports/" in url:
        return url.split("Reports/")[0]
    if SECURITY_PATH in url.lower():
        # NOT the Change Password page (that was caught above) -- the emailed
        # passcode. Its own type so no heal rotates the profile over it.
        raise SaraPasscodeWall(
            "SaraPlus accepted the password for %s but wants an emailed code "
            "to trust this browser (%s). The password is FINE -- do not change "
            "it, and do not move the Chrome profile aside (a new profile is a "
            "new browser and just gets asked again). A person has to sign in "
            "once in the profile this job uses and type the code SaraPlus "
            "emails. Nothing was read and nothing was written." % (email, url))
    if "DealerPages/" not in url:
        raise SaraError("logged in but landed somewhere unexpected: %s" % url)
    # The DEALER ROOT -- everything up to and including the session segment,
    # e.g. https://www.saraplus.com/e/(S(<session>))/ -- and deliberately NOT
    # .../DealerPages/. The Reporting Hub is a SIBLING of DealerPages, not a
    # child of it: the live Analytics menu is
    #     onclick="window.location.href='../Reports/ReportingHub.aspx'"
    # and that '..' is the whole story. Building base as ".../DealerPages/"
    # and appending "Reports/ReportingHub.aspx" gives
    # .../DealerPages/Reports/ReportingHub.aspx, which SaraPlus serves as
    # 404.aspx -- and a 404 then presents as a selector timeout on the Service
    # dropdown, which reads like a changed control rather than a wrong url
    # (2026-08-26; read off the nav by `run --probe`).
    return url.split("DealerPages/")[0]


def _set_telerik_date(page, field_id: str, day: dt.date) -> None:
    """Set one RadDatePicker's FOUR agreeing pieces. See the module docstring."""
    page.evaluate(
        """([id, iso, mdy, cal]) => {
             const raw = document.getElementById(id);
             if (raw) raw.value = iso;
             const disp = document.getElementById(id + '_dateInput');
             if (disp) disp.value = mdy;
             const cs = document.getElementById(id + '_dateInput_ClientState');
             if (cs) {
               let st = {};
               try { st = JSON.parse(cs.value || '{}'); } catch (e) { st = {}; }
               st.validationText = iso + '-00-00-00';
               st.valueAsString  = iso + '-00-00-00';
               st.lastSetTextBoxValue = mdy;
               cs.value = JSON.stringify(st);
             }
             const ad = document.getElementById(id + '_calendar_AD');
             if (ad) ad.value = cal;
           }""",
        [field_id, day.isoformat(),
         "%d/%d/%d" % (day.month, day.day, day.year),
         "[[1980,1,1],[2099,12,30],[%d,%d,%d]]" % (day.year, day.month, day.day)],
    )


def page_state(page) -> str:
    """A one-line description of where we actually are. Every "selector not
    found" failure is really "not on the page you think you are", and the URL
    plus which landmarks exist is what tells the two apart."""
    marks = {
        "service combo": COMBO_INPUT,
        "start date": "#" + FIELD_START,
        "submit": SUBMIT,
        "att grid": GRID_ATT,
        "login form": "#ctl00_MainContent_txtUserName",
    }
    found = []
    for name, sel in marks.items():
        try:
            if page.locator(sel).count():
                found.append(name)
        except Exception:  # noqa: BLE001
            pass
    try:
        title = page.title()
    except Exception:  # noqa: BLE001
        title = "?"
    return "url=%s | title=%r | found: %s" % (
        page.url, title, ", ".join(found) or "NONE of the expected landmarks")


def _assert_on_hub(page, base_url: str) -> None:
    """Fail with the URL, not 30s later with a missing selector.

    SaraPlus answers a bad dealer path with 404.aspx, a real page -- so the
    navigation "succeeds" and the first thing that notices is whichever control
    we reach for next. Saying so here turns a puzzling selector timeout into
    the sentence "we asked for the wrong url"."""
    try:
        title = page.title()
    except Exception:  # noqa: BLE001
        title = ""
    if "404" in title or "404.aspx" in page.url:
        raise SaraError(
            "%s is a 404 for this dealer (landed on %s). The Reporting Hub sits "
            "beside DealerPages/, not inside it -- check what the Analytics menu "
            "points at with `run --probe`."
            % (base_url + HUB_PATH, page.url))


def _select_service(page, label: str) -> None:
    """Pick a value in the Telerik RadComboBox by its visible text."""
    try:
        page.wait_for_selector(COMBO_INPUT, timeout=20_000)
    except Exception as e:  # noqa: BLE001
        raise SaraError(
            "the Service dropdown (%s) never appeared, so the page we are on is "
            "not the Order Dashboard. %s -- run `--probe` to dump the page's "
            "real controls. (%s)" % (COMBO_INPUT, page_state(page),
                                     type(e).__name__))
    page.click(COMBO_INPUT)
    page.wait_for_timeout(800)
    picked = page.evaluate(
        """(want) => {
             const items = document.querySelectorAll('.rcbList li, [class*="rcbItem"]');
             for (const el of items) {
               if ((el.textContent || '').trim() === want) { el.click(); return true; }
             }
             return false;
           }""", label)
    if not picked:
        raise SaraError("no %r option in the Service dropdown" % label)
    page.wait_for_timeout(500)


# --- where a slow read actually went ----------------------------------------
# A sweep that crosses 180s is reported as "this read took 208 seconds" and
# nothing more, so the diagnosis on 2026-09-24 could say WHICH office was slow
# and not WHICH of its three passes, nor whether a pass had been retried. The
# arithmetic pointed at one retried pass (a 90s GRID_TIMEOUT_MS + the retry on
# top of a ~60s baseline lands exactly in the 181-244s band every slow sweep
# across the fleet sits in) -- but that was inference, and the office laptops
# cannot be reached to read their logs.
#
# So each attempt records what it cost, and the slow-sweep fault carries the
# breakdown. It answers the question the next change needs: is GRID_TIMEOUT_MS
# the thing to lower, and to what.
#
# A LIST ON THE MODULE, deliberately: this is shared code and the reports that
# call it do not all have somewhere to thread a timing object through. Bounded
# so a long-running process cannot grow it, cleared per read by whoever cares.
_PASS_TIMINGS: List[Dict] = []
_PASS_TIMINGS_CAP = 24


def reset_pass_timings() -> None:
    """Start a fresh read. Safe to call from anywhere; never raises."""
    del _PASS_TIMINGS[:]


def pass_timings() -> List[Dict]:
    return list(_PASS_TIMINGS)


def pass_timings_summary() -> str:
    """'Internet 41s | AT&T 132s [attempt 1 failed 91s TimeoutError] | All 35s'

    Empty when nothing was recorded, so a caller can append it unconditionally
    and a read that predates this still reports exactly as it did.
    """
    if not _PASS_TIMINGS:
        return ""
    by_service: List[str] = []
    order: List[str] = []
    totals: Dict[str, float] = {}
    notes: Dict[str, List[str]] = {}
    for t in _PASS_TIMINGS:
        svc = str(t.get("service") or "?")
        if svc not in totals:
            totals[svc] = 0.0
            notes[svc] = []
            order.append(svc)
        totals[svc] += float(t.get("secs") or 0)
        if not t.get("ok"):
            notes[svc].append("attempt %s failed %.0fs %s"
                              % (t.get("attempt"), t.get("secs") or 0,
                                 t.get("err") or "?"))
    for svc in order:
        line = "%s %.0fs" % (svc, totals[svc])
        if notes[svc]:
            line += " [" + "; ".join(notes[svc]) + "]"
        by_service.append(line)
    return " | ".join(by_service)


def _record_pass(service: str, attempt: int, secs: float, ok: bool,
                 err: str = "") -> None:
    """Best effort. A timing that cannot be recorded must never cost a read."""
    try:
        if len(_PASS_TIMINGS) >= _PASS_TIMINGS_CAP:
            del _PASS_TIMINGS[0]
        _PASS_TIMINGS.append({"service": service, "attempt": attempt,
                              "secs": round(float(secs), 1), "ok": bool(ok),
                              "err": err})
    except Exception:  # noqa: BLE001
        pass


def _run_report(page, base_url: str, day: dt.date, service: str, grid: str,
                attempts: int = 3, log=print) -> List[List[str]]:
    """One report pass, RETRIED -- SaraPlus is intermittently slow.

    Measured on the first night live: three sweeps died on
    `wait_for_selector: Timeout 90000ms` and `click: Timeout 30000ms`. The grid
    simply had not rendered; nothing was wrong with the login or the session.

    A failed sweep posts NOTHING, so a sale then waits ~7 minutes for the next
    tick. Retrying the pass re-navigates to a fresh hub page and asks again --
    what a person would do -- and turns most of those into a sweep that lands on
    time. Only a pass that fails every attempt fails the sweep, which is worth
    failing on: that means SaraPlus is down, not slow.
    """
    for attempt in range(1, attempts + 1):
        started = time.time()
        try:
            rows = _run_report_once(page, base_url, day, service, grid)
            _record_pass(service, attempt, time.time() - started, True)
            log("  %r pass took %.0fs%s"
                % (service, time.time() - started,
                   "" if attempt == 1 else " (attempt %d)" % attempt))
            return rows
        except Exception as e:  # noqa: BLE001 — retry ANY per-pass failure
            took = time.time() - started
            _record_pass(service, attempt, took, False, type(e).__name__)
            if attempt == attempts:
                raise SaraError("the %r report failed %d times; last error %s: %s"
                                % (service, attempts, type(e).__name__, str(e)[:200]))
            log("  %r pass attempt %d/%d failed after %.0fs (%s) — retrying"
                % (service, attempt, attempts, took, type(e).__name__))
            try:
                page.wait_for_timeout(3000)
            except Exception:  # noqa: BLE001
                pass


def _run_report_once(page, base_url: str, day: dt.date, service: str,
                     grid: str) -> List[List[str]]:
    """Set the day + service, submit, and return the grid's rows as cell text."""
    # NOT networkidle. The ReportingHub is a Telerik page that keeps talking --
    # timers, keep-alives, partial postbacks -- so "no network for 500ms" may
    # never arrive and the navigation times out at 30s having actually loaded
    # the page fine (2026-08-26, the failure right after the url was fixed).
    # domcontentloaded plus an explicit wait for the control we need is both
    # faster and a truer test: it waits for the THING, not for silence.
    page.goto(base_url + HUB_PATH, wait_until="domcontentloaded",
              timeout=NAV_TIMEOUT_MS)
    page.wait_for_timeout(2000)
    _assert_on_hub(page, base_url)
    _set_telerik_date(page, FIELD_START, day)
    _set_telerik_date(page, FIELD_END, day)
    _select_service(page, service)
    _pick_company_if_asked(page)
    page.click(SUBMIT)
    page.wait_for_selector(grid, timeout=GRID_TIMEOUT_MS)
    page.wait_for_timeout(2000)
    rows = _grid_rows(page, grid)
    # "CLICK TO LOAD RECORDS." Omar's account (2026-10-26) renders the grid
    # with one placeholder row and loads the rows only when that text is
    # clicked -- every other account loads them on submit. Read as-is, that
    # is a day of zero checks for an office that is selling. Click it, wait
    # for the grid to change, read again -- and SAY what happened, because
    # the first version of this clicked in silence and his sales grid still
    # read as the placeholder two days later (2026-10-28).
    if needs_load_click(rows):
        rows = _click_load_records(page, grid, rows)
    return rows


# "SELECT COMPANY". Omar's Reporting Hub (2026-10-28) carries a company combo
# beside the Service one, and its dashboards stayed on "Click here to load
# records." through every click on the words AND on the real button, while
# the credit grid showed no reps on a day with four sales. A multi-company
# (dealer / parent) login needs a company picked before a dashboard has
# anything to load. Picked by preference words (the office's business name),
# else the only choice, else the first real choice -- and SAID in the note.
PREFERRED_COMPANY_WORDS: List[str] = []
LAST_COMPANY = {"note": ""}


def _pick_company_if_asked(page) -> None:
    try:
        # By id, OR by what it shows: Omar's combo is not named "company"
        # anywhere in its id (release .25 found "none on page" while the
        # page read "Select Company"), so the text it shows when unset --
        # its value, or the emptyMessage in its Telerik client state -- is
        # the match.
        combos = page.evaluate(
            """() => Array.from(document.querySelectorAll('input.rcbInput')).map(i => {
                 const st = document.getElementById(i.id + '_ClientState');
                 let empty = '';
                 try { empty = (JSON.parse((st && st.value) || '{}').emptyMessage || ''); } catch (e) {}
                 return {id: i.id, value: (i.value || '').trim(), empty: empty};
               }).filter(c => /compan/i.test(c.id) || /compan/i.test(c.value) || /compan/i.test(c.empty))"""
        )
    except Exception as e:  # noqa: BLE001
        LAST_COMPANY["note"] = "company combo: ? (%s)" % type(e).__name__
        return
    if not combos:
        LAST_COMPANY["note"] = "company combo: none on page"
        return
    c = combos[0]
    if c["value"] and not re.search(r"select", c["value"], re.I):
        LAST_COMPANY["note"] = "company combo %s already %r" % (c["id"], c["value"])
        return
    LAST_COMPANY["note"] = "company combo %s found (value %r, empty-message %r)" % (c["id"], c["value"], c.get("empty"))
    try:
        page.click("#" + c["id"])
        page.wait_for_timeout(800)
        items = page.evaluate(
            """() => Array.from(document.querySelectorAll('.rcbList li, [class*="rcbItem"]'))
                 .map(el => (el.textContent || '').trim()).filter(t => t)""")
    except Exception as e:  # noqa: BLE001
        LAST_COMPANY["note"] = "company combo %s: could not open (%s)" % (c["id"], type(e).__name__)
        return
    real = [t for t in items if not re.search(r"select", t, re.I)]
    want = None
    for t in real:
        if any(w in t.lower() for w in PREFERRED_COMPANY_WORDS):
            want = t
            break
    if want is None and real:
        want = real[0]
    if want is None:
        LAST_COMPANY["note"] = "company combo %s: no choices (%s)" % (c["id"], ", ".join(items)[:200])
        return
    try:
        picked = page.evaluate(
            """(want) => {
                 for (const el of document.querySelectorAll('.rcbList li, [class*="rcbItem"]')) {
                   if ((el.textContent || '').trim() === want) { el.click(); return true; }
                 }
                 return false;
               }""", want)
        page.wait_for_timeout(800)
    except Exception as e:  # noqa: BLE001
        picked = "error %s" % type(e).__name__
    LAST_COMPANY["note"] = ("company combo %s was %r; choices [%s]; picked %r (%s)"
                            % (c["id"], c["value"], ", ".join(real)[:300], want, picked))


def needs_load_click(rows: List[List[str]]) -> bool:
    return len(rows) == 1 and "load records" in " ".join(rows[0]).lower()


# What the last load-records click did, for the empty-read evidence.
LAST_LOAD_CLICK = {"note": ""}

# HOW LONG TO WAIT FOR THE BUTTON'S POSTBACK, in 1.5s polls. The first press
# on a page gets the full 45s. Once one has gone unanswered that long, every
# later press ON THE SAME PAGE gets 15s: Sahil's account (2026-12-25 on) left
# every grid on the placeholder, so one read paid 45s five times over, took
# ~285s of the 300s allowed, and anything slower was cut off mid-read (four
# 20-minute jams on the morning of 12/29). 15s, not 0 -- a grid that does
# answer still gets read. Kept as the page itself, so a new read (a new page)
# starts over with the full wait and nothing has to remember to reset it.
LOAD_POLLS_FULL = 30
LOAD_POLLS_AFTER_SILENCE = 10
_LOAD_SILENT = {"page": None}


def _click_load_records(page, grid: str, rows: List[List[str]]) -> List[List[str]]:
    note = []
    # THE PLACEHOLDER IS A BUTTON. Omar's evidence (2026-10-28, release .14):
    # the rgNoRecords row reads "Click [here] to load records." where "here"
    # is <input type=submit ... btnOrderDashEmptyRecordGetOrders
    # class=pseudoHyperLink> -- a submit styled as a link. A click on the
    # words around it, on the cell, the row or the table does nothing; only
    # the button posts back. It goes first; the text clicks stay as fallbacks
    # for a grid that words it differently.
    targets = ("%s input[id$='btnOrderDashEmptyRecordGetOrders']" % grid,
               "%s tr.rgNoRecords input[type='submit']" % grid,
               "%s input.pseudoHyperLink" % grid,
               "%s >> text=/load records/i" % grid,
               "text=/click\\s*to\\s*load records/i",
               "%s tbody tr" % grid)
    button_clicked = False
    # THE BUTTON IS A FULL POSTBACK. Mark the page before pressing it: when
    # the mark is gone the page has reloaded and what the grid shows then is
    # the answer -- rows, or the placeholder again (truly empty). Stop there.
    # Keep waiting only while the reload has not happened yet, up to 45s, so
    # an account whose grid takes 20-30s to come back (Omar, 2026-11-01:
    # "he has sales since Friday on that account") is read, while an empty
    # grid still costs only a few seconds.
    try:
        page.evaluate("window.__lucyLoadMark = 1")
    except Exception:  # noqa: BLE001
        pass
    for sel in targets:
        if button_clicked:
            # ONE press of the button is the test. The three button selectors
            # name the same element, and after the first press failed the
            # other two cost 45s each for the same answer -- on a page with
            # three placeholder grids that alone ran a sweep past the
            # 20-minute stop (Omar, 2026-10-28 23:06 ET).
            # The button WAS there and WAS pressed. The word / cell / row
            # clicks below it are proven no-ops on this markup, and each one
            # costs ~20s; three passes x three attempts of them is what pushed
            # Omar's sweeps past the 20-minute stop (2026-10-28).
            note.append("button pressed; skipping the text fallbacks")
            break
        try:
            loc = page.locator(sel).first
            loc.click(timeout=8_000)
            note.append("clicked %r" % sel)
            if "input" in sel:
                button_clicked = True
        except Exception as e:  # noqa: BLE001
            note.append("no click via %r (%s)" % (sel, type(e).__name__))
            continue
        # The rows arrive on a postback; poll instead of a fixed pause.
        # Reload-aware (2026-11-01): stop as soon as the page has come back
        # from the postback (the mark set above is gone) and settled -- rows
        # or not. Only an unanswered postback keeps us waiting, to 45s.
        reloaded_polls = 0
        polls = 7
        if "input" in sel:
            polls = (LOAD_POLLS_AFTER_SILENCE if _LOAD_SILENT["page"] is page
                     else LOAD_POLLS_FULL)
        for i in range(polls):
            page.wait_for_timeout(1500)
            try:
                rows = _grid_rows(page, grid)
            except Exception:  # noqa: BLE001
                rows = rows
            if not needs_load_click(rows):
                if "input" in sel:
                    _LOAD_SILENT["page"] = None   # it answers: full wait again
                note.append("rows after click: %d (%.0fs)" % (len(rows), 1.5 * (i + 1)))
                LAST_LOAD_CLICK["note"] = "; ".join(note)
                return rows
            if "input" in sel:
                try:
                    reloaded = page.evaluate(
                        "!window.__lucyLoadMark && document.readyState === 'complete'")
                except Exception:  # noqa: BLE001
                    reloaded = False
                reloaded_polls = reloaded_polls + 1 if reloaded else 0
                if reloaded_polls >= 2:
                    note.append("page came back from the postback still on the placeholder (%.0fs)" % (1.5 * (i + 1)))
                    break
        else:
            if "input" in sel:
                _LOAD_SILENT["page"] = page
            note.append("still the placeholder %.0fs after the click" % (1.5 * polls))
    # Playwright's click lands on the text; the handler may sit on an ancestor
    # that the browser's own click() reaches and a pointer event at the text
    # node does not (Omar 2026-10-28: three selector clicks, grid unchanged).
    # So: every element around the text gets a DOM click, then the grid's own
    # ASP.NET postback -- the thing a real click on a RadGrid ends up calling.
    if button_clicked:
        LAST_LOAD_CLICK["note"] = "; ".join(note)
        return rows
    js_passes = (
        ("dom-click", """() => {
             const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
             let n, did = 0;
             while ((n = walk.nextNode())) {
               if (!/load\\s*records/i.test(n.textContent || '')) continue;
               let el = n.parentElement;
               for (let d = 0; el && d < 4; d++, el = el.parentElement) { el.click(); did++; }
             }
             return did;
           }"""),
        ("postback", """(sel) => {
             const g = document.querySelector(sel);
             if (!g || typeof __doPostBack !== 'function') return 0;
             const uid = (g.id || '').replace(/_/g, '$');
             __doPostBack(uid, 'Rebind');
             return 1;
           }"""),
    )
    for name, js in js_passes:
        try:
            did = page.evaluate(js, grid) if name == "postback" else page.evaluate(js)
            note.append("%s: %s" % (name, did))
            if not did:
                continue
        except Exception as e:  # noqa: BLE001
            note.append("%s failed (%s)" % (name, type(e).__name__))
            continue
        for _ in range(7):
            page.wait_for_timeout(1500)
            try:
                rows = _grid_rows(page, grid)
            except Exception:  # noqa: BLE001
                rows = rows
            if not needs_load_click(rows):
                note.append("rows after %s: %d" % (name, len(rows)))
                LAST_LOAD_CLICK["note"] = "; ".join(note)
                return rows
        note.append("still the placeholder 10s after %s" % name)
    LAST_LOAD_CLICK["note"] = "; ".join(note)
    return rows


def _grid_rows(page, grid: str) -> List[List[str]]:
    return page.evaluate(
        """(sel) => {
             const g = document.querySelector(sel);
             if (!g) return [];
             return Array.from(g.querySelectorAll('tbody tr')).map(
               tr => Array.from(tr.querySelectorAll('td')).map(
                 td => (td.innerText || '').trim()));
           }""", grid)


# --- parsing (pure, unit-tested offline) ------------------------------------
def agent_rows(rows: List[List[str]], marker: str) -> List[List[str]]:
    """The rep rows -- the ones whose row-type column holds `marker`. Group and
    territory rows share the grid and would double-count every sale."""
    # THE NUMBER IS THE DEPTH, THE WORD IS THE KIND. "5_Agent" / "6_Agent" are
    # rep rows at one depth of one org tree; an office that sits one level
    # shallower or deeper in SaraPlus marks the same rep rows "4_Agent" or
    # "7_Agent", and an exact match reads the whole office as nobody (Steve
    # McElwee, 2026-10-21: 19 units sold on 10/20, 0 credit checks parsed).
    # Group / territory / location rows end in their own words, never Agent,
    # so matching on the word cannot double-count.
    out = []
    kind = marker.split("_", 1)[-1] if "_" in marker else marker
    for r in rows:
        if len(r) <= COL_ROWTYPE:
            continue
        cell = r[COL_ROWTYPE].strip()
        if cell == marker or cell.split("_", 1)[-1] == kind:
            out.append(r)
    return out


def parse_att(rows: List[List[str]]) -> List[Dict]:
    out = []
    for r in agent_rows(rows, AGENT_ROW):
        if len(r) <= max(COL_ATT.values()):
            continue
        out.append({
            "name": r[COL_ATT["name"]].strip(),
            "internet_sales": _int(r[COL_ATT["internet_sales"]]),
            "internet_upgrades": _int(r[COL_ATT["internet_upgrades"]]),
            "aia_sales": _int(r[COL_ATT["aia_sales"]]),
            "wireless_lines_sold": _int(r[COL_ATT["wireless_lines_sold"]]),
            "dtv_streaming": 0,
        })
    return out


def att_shape_problem(rows: List[List[str]]) -> str:
    """Why a grid that HAS rows yielded no reps. "" when there is no problem.

    EVERY SARAPLUS ACCOUNT HAS THE SAME LAYOUT (Megan, 2026-09-15), so this
    should never fire. It was written worrying that NDS -- AT&T, but wireless
    and phones rather than fiber -- might have a narrower dashboard than the
    fiber grid these fixed indices were read off. It does not. Khalil's
    account will parse like anyone's.

    IT IS WORTH KEEPING FOR THE OPPOSITE REASON. Because the layout is the
    same everywhere, a change to it is not one office's problem -- it is
    every office at once, silently. parse_att skips any row shorter than
    column 14 and returns [], which is indistinguishable from a day nobody
    sold anything; the whole company would read as quiet and nothing would
    say why.

    So: not an NDS check. A canary for the day SaraPlus moves a column. It
    cannot say WHICH column moved -- only a person looking at the dashboard
    can -- but it refuses to let "no reps parsed out of a grid full of reps"
    pass as a quiet day.
    """
    marker_rows = agent_rows(rows, AGENT_ROW)
    if not marker_rows:
        if not rows:
            return ""
        # Rows, but none of them are rep rows. Either the grid is genuinely
        # only groups and territories, or the marker itself has changed --
        # and the AT&T Internet grid already proves two markers exist
        # (6_Agent, not 5_Agent), so it is not a far-fetched thing to move.
        kinds = {r[COL_ROWTYPE].strip() for r in rows
                 if len(r) > COL_ROWTYPE and r[COL_ROWTYPE].strip()}
        # POSITIVE EVIDENCE, NOT JUST AN ABSENCE. "No agent rows" on its own
        # is the ordinary state of a morning before anybody has sold: the
        # grid still carries history rows from earlier orders, and Carlos's
        # fired four times in fourteen minutes on 2026-09-16 saying his sales
        # were unreadable when the honest answer was that he had not made one
        # yet.
        #
        # The grid is a hierarchy -- Company > Location > Lead Rep > Campaign
        # > Agent > History. A change to the AGENT marker shows up as those
        # OUTER levels being present and rendered while the agent level is
        # missing. That is a thing worth waking somebody for. History rows
        # with no hierarchy above them are not a layout at all; they are a
        # read that caught the page mid-render or a view we do not recognise,
        # and neither is worth an alarm that will land every quiet morning.
        structural = {"1_Company", "2_Location", "3_Lead Rep", "4_Campaign"}
        if kinds & structural and AGENT_ROW not in kinds:
            return ("the sales grid is fully drawn -- %s -- but nothing is "
                    "marked %r. The agent rows are where every sale is read "
                    "from, so none can be."
                    % (", ".join(sorted(kinds & structural)), AGENT_ROW))
        return ""
    widest = max(len(r) for r in marker_rows)
    if widest <= max(COL_ATT.values()):
        return ("the sales grid has %d rep row(s) but only %d column(s); the "
                "numbers are read from column %d. Every rep was skipped, so "
                "this reads as a day with no sales."
                % (len(marker_rows), widest, max(COL_ATT.values())))
    return ""


def parse_dtv(rows: List[List[str]]) -> Dict[str, int]:
    """{UPPERCASE NAME: dtv}. Keyed uppercase because this grid's names carry
    the office code and the AT&T grid's do not."""
    out = {}
    for r in agent_rows(rows, AGENT_ROW):
        if len(r) <= max(COL_ALL.values()):
            continue
        key = strip_office(r[COL_ALL["name"]])
        if key:
            out[key] = out.get(key, 0) + _int(r[COL_ALL["dtv"]])
    return out


def parse_records(rows: List[List[str]]) -> Dict[str, int]:
    """{UPPERCASE NAME: credit checks}."""
    out = {}
    for r in agent_rows(rows, AGENT_ROW_INTERNET):
        if len(r) <= max(COL_INTERNET.values()):
            continue
        key = strip_office(r[COL_INTERNET["name"]])
        if key:
            out[key] = out.get(key, 0) + _int(r[COL_INTERNET["records"]])
    return out


def parse_credit(headers: List[str], rows: List[List[str]]) -> Optional[Dict[str, Dict[str, int]]]:
    """{UPPERCASE NAME: {'Credit Checked': n, 'Credit Passed': n}}, reps with
    at least one credit check only.

    BY LABEL, read off the '<grid>_Header' table: this grid is new to us and
    we have one day of it, so a fixed index would be a guess. Body rows can
    carry a different number of leading cells than the header, so the two are
    aligned from the RIGHT, where the measure columns are. A grid whose labels
    are missing returns None, NOT {}: {} would say 'nobody ran a credit check'
    when the truth is that we could not read the grid."""
    return _by_label(headers, rows, CREDIT_LABELS)


def parse_lines(headers: List[str], rows: List[List[str]]) -> Optional[Dict[str, Dict[str, int]]]:
    """{UPPERCASE NAME: {'New Lines': n, 'Port Lines': n, 'Upgrade Lines': n,
    'Tablets': n, 'Wearables': n}}, reps with any of them only. Same rules as
    parse_credit: by label, None when the labels are not there."""
    return _by_label(headers, rows, LINE_LABELS)


def _by_label(headers, rows, labels) -> Optional[Dict[str, Dict[str, int]]]:
    want = {lbl: i for i, h in enumerate(headers or [])
            for lbl in labels if str(h).strip() == lbl}
    if len(want) < len(labels):
        return None
    out: Dict[str, Dict[str, int]] = {}
    for r in agent_rows(rows, AGENT_ROW):
        off = len(r) - len(headers)
        idx = {lbl: i + off for lbl, i in want.items()}
        if len(r) <= 2 or any(not (2 < j < len(r)) for j in idx.values()):
            continue
        key = strip_office(r[2])
        if not key:
            continue
        got = out.setdefault(key, {lbl: 0 for lbl in labels})
        for lbl, j in idx.items():
            got[lbl] += _int(r[j])
    return {k: v for k, v in out.items() if any(v.values())}


def grid_headers(page, grid: str) -> List[str]:
    """The labels of a grid whose header is frozen into its own table."""
    return page.evaluate(
        """(sel) => {
             const h = document.querySelector(sel + '_Header') || document.querySelector(sel);
             if (!h) return [];
             return Array.from(h.querySelectorAll('thead th')).map(
               th => (th.innerText || '').trim());
           }""", grid)


def merge_dtv(agents: List[Dict], dtv: Dict[str, int]) -> List[Dict]:
    for a in agents:
        a["dtv_streaming"] = dtv.get(strip_office(a["name"]), 0)
    return agents


def lines_sold(agents: List[Dict], lines: Optional[Dict[str, Dict[str, int]]]) -> List[Dict]:
    """Each rep's wireless lines off the Wireless grid: New + Port - Tablets -
    Wearables. Tablets and watches are not sales (Megan 2026-10-26), and
    neither is a wireless upgrade (Raf 2026-10-27) -- an INTERNET upgrade
    still is, and stays in internet_upgrades. `lines` is parse_lines(); None
    (not read) leaves every count as the AT&T grid had it, and a rep missing
    from the grid sold no lines."""
    if lines is None:
        return agents
    for a in agents:
        got = lines.get(strip_office(a["name"])) or {}
        a["wireless_lines_sold"] = max(
            int(got.get("New Lines", 0)) + int(got.get("Port Lines", 0))
            - int(got.get("Tablets", 0)) - int(got.get("Wearables", 0)), 0)
    return agents



# --- browser ----------------------------------------------------------------
def rotate_profile(profile_dir, log=print):
    """Move a stuck Chrome profile aside and return where it went.

    ONE SLOT, not a growing pile: each of these is ~480MB (measured on Lucy 1,
    2026-09-12), so a new rotation replaces the previous keepsake rather than
    stacking beside it. One is enough -- it exists so somebody can look at what
    went stale, and nobody needs six.
    """
    import shutil
    from pathlib import Path
    src = Path(profile_dir)
    if not src.exists():
        return None
    kept = src.with_name(src.name + ".stuck")
    if kept.exists():
        shutil.rmtree(str(kept), ignore_errors=True)
    src.rename(kept)
    log("  moved the stuck profile aside -> %s" % kept.name)
    return str(kept)


RESUME_PROOF_MS = 15_000


def resume_session(page, base: str, log=print):
    """Reopen a REMEMBERED dealer root without typing the password.

    Returns the base when SaraPlus still honours it, else None -- never
    raises. PROVEN on Lucy 1, 2026-10-01 (saraplus_probe --reuse): a profile
    that signed in, closed and reopened lands on
    .../e/(S(<session>))/DealerPages/ with no login form, while the generic
    login page just shows ui.saraplus.com again. The session id lives in the
    url, so the url is what has to be remembered.

    WHY (Kash, 2026-09-30): the ICD reader typed the password on every
    2-minute sweep -- ~30 logins an hour on his account -- and his own phone
    met "Only one login at a time is allowed", while every bounced session
    earned the reader a fresh "confirm this computer" wall. One held session,
    resumed each sweep, is one login.
    """
    if not base:
        return None
    url = base.rstrip("/")
    if not url.endswith("DealerPages"):
        url += "/DealerPages/"
    try:
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1500)
        landed = page.url or ""
    except Exception as e:  # noqa: BLE001 -- a failed resume is just "log in"
        log("SaraPlus session could not be resumed (%s) -- logging in" % type(e).__name__)
        return None
    low = landed.lower()
    if not ("dealerpages/" in low and "ui.saraplus.com" not in low
            and "login" not in low and SECURITY_PATH not in low):
        log("SaraPlus did not honour the remembered session (landed on %s) -- logging in" % landed[:90])
        return None
    # THE URL IS NOT PROOF. 2026-10-02: every office whose session had expired
    # overnight still landed on a .../DealerPages/ url, was called "resumed",
    # and then failed every report all day ("the Service dropdown never
    # appeared, so the page we are on is not the Order Dashboard") -- eight
    # offices dark until 1pm, and nothing ever logged in again because the
    # resume kept "working". A session is live only if the page the reports
    # run on actually opens, so open it and look for the control they need.
    root = base if base.endswith("/") else base + "/"
    try:
        page.goto(root + HUB_PATH, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector(COMBO_INPUT, timeout=RESUME_PROOF_MS)
    except Exception as e:  # noqa: BLE001 -- no dashboard = no session
        log("SaraPlus kept the url but not the session (%s) -- logging in" % type(e).__name__)
        return None
    log("SaraPlus session resumed -- no password typed")
    return base


def login_healing(playwright, profile_dir, email: str, password: str, *,
                  headless: bool = True,
                  creds_hint: str = "the saved SaraPlus login", log=print):
    """Open a context and log in, HEALING a stuck profile by itself.

    Returns (ctx, page, base_url). The caller owns ctx and must close it.

    THE ONE TEST THAT TELLS THE TWO APART. SaraPlus's Change Password page is
    usually a stuck profile and occasionally a real demand -- Megan 2026-09-12:
    "sara asks every few weeks for a new PW update" -- and from inside a single
    login they look identical. What separates them is cheap: throw the profile
    away and try once more on an empty one.

      wall -> fresh profile works  = the profile was stuck. Healed, nobody woken.
      wall -> fresh profile walls   = SaraPlus really is asking. Needs a human,
                                      because only a person can choose a password.

    Not doing this test cost a day on 2026-09-12: the page's own words were
    read as truth about the account, and the password was changed twice for a
    problem a 90-second retry would have disproved.
    """
    def _open_and_login():
        ctx = open_context(playwright, profile_dir, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            return ctx, page, _login(page, email, password,
                                     creds_hint=creds_hint, log=log)
        except Exception:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass
            raise

    try:
        return _open_and_login()
    except SaraPasswordWall as first:
        log("SaraPlus served its Change Password page -- testing whether it is "
            "this profile or the account")
        rotate_profile(profile_dir, log=log)
        try:
            ctx, page, base = _open_and_login()
        except SaraPasswordWall:
            raise SaraPasswordChangeRequired(
                "SaraPlus is genuinely asking %s for a new password. A "
                "BRAND-NEW empty Chrome profile landed on the same Change "
                "Password page, which is the one thing that rules out a stuck "
                "profile -- so this is the real every-few-weeks reset, not a "
                "browser problem. A human has to choose the password: sign in "
                "at %s, set a new one (8-15 chars, 1 upper, 1 lower, 1 number, "
                "not any of the last 5, and no run of 3+ characters from the "
                "old one), then store it with set_credentials (%s). Nothing "
                "was read and nothing was written." % (email, LOGIN_URL,
                                                       creds_hint)) from first
        log("  the profile was the problem, not the password -- healed, "
            "carrying on")
        return ctx, page, base


def open_context(playwright, profile_dir, *, headless: bool = True):
    """A persistent Chrome context on `profile_dir`.

    PERSISTENT ON PURPOSE. SaraPlus challenges a browser it does not recognise
    with an emailed passcode; the profile is what makes that a once-per-machine
    event instead of a once-per-run one. Callers own the directory, and they
    keep it somewhere a code update will not delete.
    """
    from pathlib import Path
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    return playwright.chromium.launch_persistent_context(
        str(profile_dir), headless=headless, args=["--disable-sync"])


# Public aliases. The originals are underscore-prefixed because they began life
# as one module's privates; they are this module's API now, and the underscore
# names stay so existing importers keep working.
login = _login
set_telerik_date = _set_telerik_date
assert_on_hub = _assert_on_hub
select_service = _select_service
run_report = _run_report
run_report_once = _run_report_once
