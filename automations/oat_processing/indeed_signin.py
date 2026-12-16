"""Sign one Indeed account back in, inside its own Octo profile, the way its
owner does it: indeed.com -> Employers -> Sign in -> Continue with Google ->
the Google account that profile is already signed in to.

WHY (Carlos 2026-12-16: "just start grabbing all the emails and the phone
numbers from the Octo browser accounts ... starting at 1 a.m. ... every
hour"). Sixteen of seventeen accounts were on Indeed's sign-in page at the
4am sweep that day, so the lookup had nobody to read. Done by hand the day
before, this same road brought every account back in under a minute each.

WHAT IT NEVER DOES. It types nothing: no password, no code, no email. It
clicks only the Google button, the profile's own account tile and Google's
plain "Continue". It stops on a password box, a code, a CAPTCHA or any
"wants access" screen, never clicks a "Verify you are human" box, and never
picks between two Google accounts unless one is this profile's own domain.
The answer then starts with "NEEDS A PERSON"."""
from __future__ import annotations  # the office machines run Python 3.9

import re
from typing import Dict, List, Optional

# Whose accounts may be signed back in unattended. His own office only.
AUTO_SIGNIN_OFFICES = {"11580"}
NEEDS = "NEEDS A PERSON"

JOBS = "https://employers.indeed.com/jobs"
STOP = re.compile(r"enter your password|verify it.s you|2-step|verification code|captcha|not a robot|"
                  r"wants to access your google account|wants additional access|couldn.t sign you in", re.I)

_FIND_EMPLOYERS = """() => { const a=[...document.querySelectorAll('a')]
  .find(a=>/^employers/i.test((a.innerText||'').trim())); return a ? a.href : ''; }"""
_FIND_SIGN_IN = """() => { const a=[...document.querySelectorAll('a')]
  .find(a=>/^sign in$/i.test((a.innerText||'').trim()) && a.href); return a ? a.href : ''; }"""


def pick_tile(idents: List[str], domains: List[str]) -> Optional[int]:
    """Which Google account tile is this profile's. One tile: that one.
    Several: the one on the profile's own domain; otherwise None, because
    guessing would sign somebody else's account in."""
    if len(idents) == 1:
        return 0
    want = {d.strip().lower() for d in domains or [] if d}
    hits = [i for i, e in enumerate(idents) if "@" in (e or "") and e.split("@")[-1].strip().lower() in want]
    return hits[0] if len(hits) == 1 else None


def is_in(page, O) -> bool:
    u = page.url or ""
    return "employers.indeed.com" in u and "/hire" not in u and not O.signed_out(page)


def ensure_signed_in(ctx, prof: Dict, log, O=None) -> str:
    """'already in', 'signed in', or why not. Own tab, closed after. Never raises."""
    if O is None:
        from automations.oat_processing import octo_lookup as O
    page = None
    title = str(prof.get("title") or "?")
    try:
        page = ctx.new_page()
        try:
            page.set_viewport_size({"width": 1300, "height": 950})
        except Exception:  # noqa: BLE001
            pass
        out = _sign_in(ctx, page, prof, log, O)
    except Exception as e:  # noqa: BLE001 -- one account, never the run
        out = "error: " + (str(e).split("\n")[0][:120] or type(e).__name__)
    finally:
        try:
            # kept for the person when one is needed: it is the page they have to finish
            if page and not out.startswith(NEEDS) and len(ctx.pages) > 1:
                page.close()
        except Exception:  # noqa: BLE001
            pass
    if out != "already in":
        log("    %-28s sign-in: %s" % (title, out))
    return out


def _sign_in(ctx, page, prof: Dict, log, O) -> str:
    page.goto(JOBS, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(6000)
    if O.walled(page) and not O.wait_clear(page, log):
        return "verify wall did not pass (never clicked)"
    if is_in(page, O):
        return "already in"
    page.goto("https://www.indeed.com/", wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(4000)
    emp = page.evaluate(_FIND_EMPLOYERS)
    page.goto(emp or "https://www.indeed.com/hire?co=US&hl=en", wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(5000)
    href = page.evaluate(_FIND_SIGN_IN)
    if not href:
        return "no Sign in link on Indeed's Employers page"
    page.goto(href, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(6000)
    if O.walled(page) and not O.wait_clear(page, log):
        return "verify wall did not pass (never clicked)"
    btn = None
    try:
        cand = page.frame_locator("iframe[src*='accounts.google.com/gsi']").locator("[role=button]").first
        cand.wait_for(timeout=10000)
        btn = cand
    except Exception:  # noqa: BLE001
        alt = page.locator("button, a").filter(has_text=re.compile(r"google", re.I)).first
        if alt.count():
            btn = alt
    if btn is None:
        return "no Continue with Google button"
    popup = None
    try:
        with ctx.expect_page(timeout=8000) as pi:
            btn.click(timeout=10000)
        popup = pi.value
    except Exception:  # noqa: BLE001 -- signed in on this very tab, no pop-up
        pass
    why = _google(popup or page, prof)
    if why:
        return why
    page.wait_for_timeout(5000)
    page.goto(JOBS, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(7000)
    return "signed in" if is_in(page, O) else NEEDS + ": still on Indeed's sign-in page after Google"


def _google(gp, prof: Dict) -> str:
    """Walk Google's screens. '' = through (or nothing was asked)."""
    for _ in range(6):
        gp.wait_for_timeout(4000)
        if gp.is_closed():
            return ""
        u = gp.url or ""
        if "indeed.com" in u and "secure.indeed.com/auth" not in u:
            return ""
        try:
            text = gp.evaluate("() => document.body ? document.body.innerText : ''") or ""
        except Exception:  # noqa: BLE001 -- closing as we read it
            text = ""
        if STOP.search(text) or gp.locator("input[type=password]:visible").count():
            return NEEDS + ": Google asked for a password, a code or a permission"
        if "accounts.google.com" in u:
            tiles = gp.locator("[data-identifier]")
            n = tiles.count()
            if n:
                idents = [tiles.nth(i).get_attribute("data-identifier") or "" for i in range(min(n, 12))]
                at = pick_tile(idents, prof.get("domains") or ([prof["domain"]] if prof.get("domain") else []))
                if at is None:
                    return NEEDS + ": more than one Google account offered"
                tiles.nth(at).click(timeout=10000)
                continue
            cont = gp.get_by_role("button", name=re.compile(r"^(Continue|Next)$", re.I)).first
            if cont.count() and re.search(r"indeed", text, re.I):
                cont.click(timeout=10000)
                continue
            return NEEDS + ": a Google screen it does not know"
    return ""
