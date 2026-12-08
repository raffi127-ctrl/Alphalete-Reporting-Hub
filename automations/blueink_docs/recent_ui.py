"""Who already has a packet -- read off the WEB APP's own list.

Why not the API (recent.py): that path needs a private API key, and on
2026-08-24 no machine in the fleet had one -- Lucy 1, Lucy 2 and Lucy 3 all
answered "No such file: blueink-creds.json". API Access is an Enterprise-only
feature on this plan and both API send paths already 403, so leaning the
pre-send duplicate check on a credential nobody has is what turned the report
red on the day it shipped.

The web app is the route that demonstrably works: it is where the team's own
50-90 sends a week go, where this report's four 2026-08-24 packets went, and
Lucy 2 already holds a signed-in session for it. So this asks the same question
against the same screen a person would use.

THE SCREEN (mapped against the live app 2026-08-24)

  /dashboard/ is the list. /dashboard/bundles, /sent and /documents are all
  nub-notFound, and the sidebar is a router with no <a href> to follow.

  The search box is the one with placeholder "Search...". NOT
  `[data-tid=nub-listSearch] input` -- that wrapper holds the Date Range field
  too, and a selector ending in ` input` types into whichever comes first.

  Searched by email first, then -- only when the email came back clear -- by
  NAME, because the address on the sheet is not always the address the packet
  actually went to. Searching a signer's email narrows the list. Rows carry their own status as a
  prefix, e.g. "Sent8/24/26 Raf Documents AP". An address with nothing reads
  "No Envelopes" in every section and has no "Showing" anywhere:

    has a packet   Showing 2 of 2 Sent8/24/26 Raf Documents AP Sent8/24/26 Ange
    has none       No Envelopes Sent Sort:Sent No Envelopes Completed Sort:Sent

WHICH WAY TO BE WRONG. Over-blocking costs one person a same-day auto-send and
prints why; under-blocking mails somebody a second packet that cannot be
recalled. So anything this can't classify blocks.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List

from automations.blueink_docs import session as S
from automations.blueink_docs.roster import NewStart

APP_ROOT = "https://secure.blueink.com"
DASHBOARD = APP_ROOT + "/dashboard/"
SEARCH_SEL = "input[placeholder='Search...']"

NAV_TIMEOUT = 90_000
SEARCH_TIMEOUT = 45_000

# Same window the API check used: a packet from a previous WEEK shouldn't block
# this week's send, but "sent 3 days ago" always should. New starts run
# Monday-to-Monday, so a fortnight catches this cohort and still lets a rehire
# months later get docs.
LOOKBACK_DAYS = 14

# Row prefixes that mean "they have a live or finished packet". A draft was
# never delivered and a cancelled/declined/expired one genuinely needs
# replacing, so neither blocks.
BLOCKING = {"sent", "completed", "complete", "pending", "started", "new",
            "ready", "signed"}

_ROW_RE = re.compile(
    r"(Draft|Sent|Completed|Complete|Pending|Started|New|Ready|Signed|"
    r"Cancelled|Canceled|Declined|Expired|Failed|Voided)"
    r"(\d{1,2}/\d{1,2}/\d{2,4})")


def open_dashboard(page, *, timeout_ms: int = 45_000) -> None:
    """Load the dashboard and WAIT for it to settle. Raises if not signed in.

    The one definition of "is this session alive", because three copies of it
    disagreed. Each did `goto` then a fixed sleep then `if "/login" in
    page.url` -- 6 seconds in the probe, 12 in the completed sweep. The
    dashboard is a single-page app that routes through an auth check on the way
    in, so at 6 seconds the URL can still be a login route that is about to
    resolve. On 2026-09-09 that had the probe reporting a DEAD session on Lucy 2
    while the sweep on the same machine, with the same cookies, read Blue Ink
    perfectly. A diagnostic that cries wolf is worse than none: it was used as
    evidence the session had expired.

    So this POLLS for an outcome instead of guessing a duration -- the search
    box appearing means we're in, and only a URL that is STILL a login route
    once the page has stopped moving means we're out.
    """
    import time
    page.goto(DASHBOARD, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)
    deadline = time.time() + (timeout_ms / 1000.0)
    while time.time() < deadline:
        try:
            if page.query_selector(SEARCH_SEL):
                return                      # the list is up: we are signed in
        except Exception:                   # noqa: BLE001 — mid-navigation
            pass
        page.wait_for_timeout(1000)
    # Out of time. NOW the URL is worth believing.
    if "/login" in (page.url or "") or "/auth" in (page.url or ""):
        raise RuntimeError(
            "The Blue Ink session on this machine has expired. Queue "
            "`lucy blueink_login` for this machine from anywhere, then sign "
            "in on its screen.")
    raise RuntimeError(
        "Blue Ink loaded but never showed its list in %ds (url=%s). The app's "
        "layout may have changed -- rerun --probe-sent." % (
            timeout_ms // 1000, page.url))


def _search(page, term: str) -> str:
    """Type `term` into the list search and return the resulting body text.

    Clearing is page.fill(sel, "") -- pressing Meta+A/Control+A then Backspace
    did NOT clear the box, and the second search of the 2026-08-24 probe ran
    with 'zzz-nobody-has-this@example.invalidAngiep8k@gmail.com' in it. It
    happened to match nothing, so it happened to look right.

    The term is then TYPED, not filled: page.fill() sets the value without the
    keystrokes the app listens for, and the list never narrows.

    The selector is re-resolved on every call -- a search re-renders the list,
    so a handle held across searches is stale and throws.
    """
    # WAIT for the box, don't snap-check it. The list is rendered by the app
    # after load, so a query_selector the instant the page settles can miss it
    # -- which is exactly how the first live run reported "the app's layout
    # changed" against a layout that hadn't changed at all.
    try:
        page.wait_for_selector(SEARCH_SEL, timeout=SEARCH_TIMEOUT)
    except Exception:
        raise RuntimeError(
            "No search box on the Blue Ink dashboard after "
            + str(SEARCH_TIMEOUT // 1000) + "s -- the app's layout may have "
            "changed. Rerun `--probe-sent` and remap.")
    page.click(SEARCH_SEL)
    page.fill(SEARCH_SEL, "")
    page.type(SEARCH_SEL, term, delay=40)
    page.keyboard.press("Enter")
    # WAIT FOR THE COLUMNS TO FINISH, don't just sleep 6s. A column still
    # fetching renders "Loading envelopes...", and reading through that is a
    # silent under-block: the Sent column reads as neither a row nor "No
    # Envelopes", verdict() finds nothing in the way, and somebody gets a
    # second packet that cannot be recalled. A 2026-09-14 probe caught the
    # Draft column still loading at the 6s mark, so the window is real.
    page.wait_for_timeout(3000)
    for _ in range(12):                # up to 12 more seconds
        body = " ".join((page.inner_text("body") or "").split())
        if "Loading envelopes" not in body:
            return body
        page.wait_for_timeout(1000)
    # Still drawing. Hand back what we have -- every column that never settled
    # reads as unparseable, which blocks, which is the safe direction.
    return " ".join((page.inner_text("body") or "").split())


_DRAFT_COL_EMPTY = re.compile(r"Draft\s+No Envelopes")


def _only_a_draft(text: str) -> bool:
    """True when the only thing the search matched is a DRAFT envelope.

    A draft was never delivered -- BLOCKING already says so -- but a draft has
    no sent date, and _ROW_RE needs a status followed by one. So a draft
    parses as nothing, and the "Showing, but nothing parsed" safety net below
    blocks on it instead.

    That is the second half of what went wrong on 2026-09-14: Brianna
    Cornelius, Ariana Hernandez and Erick Pullins each timed out mid-wizard,
    each timeout LEFT a draft envelope behind, and the draft then blocked the
    rerun that would have sent their docs -- reported as "a packet this report
    couldn't classify", for a packet that had never been sent to anybody.

    Read off the dashboard's three columns. "Draft" is a permanent heading, so
    presence of the word proves nothing; the test is that the Draft column has
    CONTENT while Sent and Completed are both explicitly empty. An empty
    column renders the literal "No Envelopes", and a column still loading
    renders "Loading envelopes..." -- which matches neither, so a half-drawn
    page falls through to the block. That is the right way to be wrong.
    """
    t = text or ""
    if _DRAFT_COL_EMPTY.search(t):
        return False                   # the draft column is empty too
    return ("Sent Sort:Sent No Envelopes" in t
            and "Completed Sort:Sent No Envelopes" in t)


def _fresh(datestr: str, today: dt.date) -> bool:
    """Is this row inside the lookback window? An unparseable date counts as
    fresh -- see WHICH WAY TO BE WRONG."""
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):
        try:
            when = dt.datetime.strptime(datestr, fmt).date()
        except ValueError:
            continue
        return (today - when).days <= LOOKBACK_DAYS
    return True


def verdict(text: str, today: dt.date = None) -> str:
    """What the searched list says about this address: "" for nothing in the
    way, otherwise a short phrase naming what is blocking."""
    today = today or dt.date.today()
    rows = _ROW_RE.findall(text or "")
    for status, datestr in rows:
        if status.lower() in BLOCKING and _fresh(datestr, today):
            return status + " " + datestr
    if rows:
        return ""                      # only drafts / dead / stale rows
    # Nothing parsed. If the page still counted results, something matched that
    # this doesn't understand -- block rather than risk a duplicate.
    if "Showing" in (text or ""):
        if _only_a_draft(text):
            return ""                  # a draft mails nobody -- see above
        return "a packet this report couldn't classify"
    return ""


def found_rows(text: str) -> bool:
    """Did this search return ANY envelope row for the term it was given?

    The POSITIVE canary asks "does the search still FIND things", which is a
    different question from verdict()'s "is there something BLOCKING here".
    verdict() only counts a row that is inside LOOKBACK_DAYS, so a packet we
    really did send, that the search really did return, reads as clear once it
    is a fortnight old -- and using verdict() as the canary turned the AGE of
    the canary address into a hard failure.

    That is what stopped the 2026-09-14 07:30 send: the canary address was
    Angelica Pedroza (sent 2026-08-24, the first row in the ledger), 21 days
    old, so the search found her packet, verdict() correctly called it stale,
    and the canary read that as "the search can't find our own sends". 40
    people got no docs. Nothing was wrong with Blue Ink.

    A status+date row prefix ("Sent8/24/26") is the proof the list matched
    something. Deliberately NOT counting the word "Showing" too: on this side a
    false PASS weakens the duplicate check, so the strict test is the right one.
    """
    return bool(_ROW_RE.findall(text or ""))


ABSENT = "zzz-nobody-has-this@example.invalid"


def _canaries(page, known_sent: str, today: dt.date) -> None:
    """Prove the search still works BEFORE trusting a word it says.

    This reads a screen nobody versions, and it can break in two directions
    that both look like a clean run:

      it stops FILTERING  -- every search returns the whole list, so everyone
                             reads "already has a packet" and nobody is sent.
                             Annoying, visible, recoverable.
      it stops FINDING    -- every search returns nothing, so everyone reads
                             clear and the batch mails a second packet to
                             people who already have one. That cannot be undone,
                             and it is the exact failure this check exists to
                             prevent.

    So: an address that cannot exist must come back clear, and a packet WE sent
    and logged ourselves must come back blocked. Costs ~20s once per run.

    `known_sent` may be one address or several (best first). The positive
    check passes as soon as ONE of them is found: a single packet can vanish
    from Blue Ink's list for a reason that has nothing to do with the search
    (2026-12-08: the newest one went to a mistyped address that was then
    corrected, and every run after refused to send to anyone). A search that
    has really stopped finding things misses every one of them, so this is no
    weaker. The next address is only asked when the one before was missed.
    """
    if verdict(_search(page, ABSENT), today):
        raise RuntimeError(
            "Blue Ink's search isn't filtering -- an address that cannot exist "
            "came back with a packet. Everyone would look already-sent. "
            "Rerun `--probe-sent` and remap before trusting this.")
    known = [known_sent] if isinstance(known_sent, str) else list(known_sent or [])
    known = [k for k in known if k]
    if known:
        # found_rows, NOT verdict: "the search returned this address's packet"
        # is the claim being tested, and verdict() would answer no for a packet
        # that is merely OLD. See found_rows for the Monday that cost.
        for k in known:
            if found_rows(_search(page, k)):
                return
        raise RuntimeError(
            "Blue Ink's search can't find a packet this report sent itself "
            f"({', '.join(known)}, in the Blue Ink Log) -- so a clear result "
            "means nothing right now, and sending would duplicate. Rerun "
            "`--probe-sent` and remap.")


def screen(people: List[NewStart], headless: bool = True,
           known_sent=()) -> Dict[str, str]:
    """{lowercased email: what is blocking} for everyone who already has one.

    `known_sent` is an address (or a few, best first) this report has already
    sent and logged -- the positive canary. Pass one whenever the ledger has any; without it the only
    check on the search is the negative one, and a search that finds NOTHING
    would sail through.

    One browser for the whole roster -- relaunching per person would turn a
    ~7-minute check into an hour.
    """
    out: Dict[str, str] = {}
    todo = [p for p in people if (p.email or "").strip()]
    if not todo:
        return out
    today = dt.date.today()
    sync_playwright = S._sync_api()
    with sync_playwright() as p:
        browser, ctx = S.open_context(p, headless=headless)
        page = ctx.new_page()
        try:
            open_dashboard(page)
            _canaries(page, known_sent, today)
            for person in todo:
                email = person.email.strip()
                why = verdict(_search(page, email), today)
                if not why:
                    # The address on the sheet is clear -- but the sheet's
                    # address is not always the one the packet went to. Ignacio
                    # Lara was sent (and had already signed) as
                    # iamlara3333@gmail.com while row 10 said
                    # iamlara33@yahoo.com, so the email search saw nothing and
                    # he came back as "still to send" (2026-08-24). Sending
                    # would have mailed onboarding paperwork to whoever owns
                    # the address on the sheet, which is worse than a duplicate.
                    # So when the email is clear, ask the same question by NAME.
                    name = (person.name or "").strip()
                    if name:
                        hit = verdict(_search(page, name), today)
                        if hit:
                            why = ("same name already has " + hit +
                                   " (sent to a different address than the "
                                   "sheet's) -- check this is the same person")
                if why:
                    out[email.lower()] = why
        finally:
            browser.close()
    return out


# --- has this person SIGNED? ------------------------------------------------
# A different question from screen()'s. That one asks "is anything in the way
# of sending?" and treats Sent, Pending and Completed alike, because all three
# mean do not send again. The onboarding board wants only the FINISHED ones: a
# packet still out for signature has no answers in it, and a tick that cannot
# be un-ticked must never go on for somebody who has not signed.
#
# WHY IT IS HERE AND NOT ON THE API. Reading /bundles/ needs a private API key,
# and API Access is an ENTERPRISE-ONLY feature on this plan -- which is why no
# machine in the fleet had one on 2026-08-24 and this module exists at all.
# An ICD on a normal plan may not be able to create a key even if asked, so the
# board reads the same screen a person would (Megan, 2026-11-09, on asking an
# owner for an API key: "is it going to be hard for them?").
SIGNED = {"completed", "complete", "signed"}


def signed_rows(text: str) -> str:
    """The date a searched address FINISHED signing, or "".

    Freshness is deliberately not applied: screen() only cares about recent
    packets because an old one should not block a new send, while the board is
    asking whether this person ever signed theirs.
    """
    for status, datestr in _ROW_RE.findall(text or ""):
        if status.lower() in SIGNED:
            return datestr
    return ""


def signed(people: List[NewStart], headless: bool = True) -> Dict[str, str]:
    """{lowercased email: the date they finished} for everyone who has signed.

    One browser for the whole week, like screen() -- relaunching per person
    turns a few minutes into an hour.

    ONLY THE EMAIL IS SEARCHED. screen() falls back to the NAME because a
    duplicate send is worse than a false block; here the risk runs the other
    way, and a same-name hit would tick somebody's step off the strength of a
    different person's signature.
    """
    out: Dict[str, str] = {}
    todo = [p for p in people if (p.email or "").strip()]
    if not todo:
        return out
    sync_playwright = S._sync_api()
    with sync_playwright() as p:
        browser, ctx = S.open_context(p, headless=headless)
        page = ctx.new_page()
        try:
            open_dashboard(page)
            for person in todo:
                email = person.email.strip()
                when = signed_rows(_search(page, email))
                if when:
                    out[email.lower()] = when
        finally:
            browser.close()
    return out


# --- diagnostics ------------------------------------------------------------

def _tids(page, want: str = "", limit: int = 40) -> str:
    seen = []
    for el in page.query_selector_all("[data-tid]"):
        t = el.get_attribute("data-tid")
        if t and t not in seen and (not want or want in t.lower()):
            seen.append(t)
        if len(seen) >= limit:
            break
    return ",".join(seen)


def _chunks(label: str, text: str, size: int = 200, most: int = 4) -> None:
    """logtail hands back ~470 characters a call, so long text goes out in
    numbered pieces that can be grepped one at a time."""
    for i in range(0, min(len(text), size * most), size):
        print("PROBE " + label + str(i // size) + ": " + text[i:i + size])


def probe(email: str = "", headless: bool = True) -> int:
    """Show what the list says for a signer who HAS a packet and one who has
    none -- the check above is only meaningful if those read differently.

    ALWAYS returns 0. This hangs off a report card, and a non-zero exit
    publishes a FAILED run: the first two versions opened incidents against
    themselves on 2026-08-24 for a diagnostic that sends nothing.
    """
    try:
        return _probe(email, headless)
    except Exception as exc:
        print("PROBE crashed: " + type(exc).__name__ + ": "
              + str(exc).splitlines()[0][:200])
        return 0


def _probe(email: str, headless: bool) -> int:
    sync_playwright = S._sync_api()
    with sync_playwright() as p:
        browser, ctx = S.open_context(p, headless=headless)
        page = ctx.new_page()
        try:
            try:
                open_dashboard(page)
            except RuntimeError as exc:
                print("PROBE " + str(exc).splitlines()[0][:180])
                return 0
            print("PROBE session is GOOD")
            print("PROBE tids=" + _tids(page, "list", 8))
            known = email or "Angiep8k@gmail.com"
            miss = "zzz-nobody-has-this@example.invalid"
            for label, term in (("HAS", known), ("NONE", miss)):
                try:
                    text = _search(page, term)
                except Exception as exc:
                    print("PROBE " + label + " search failed: "
                          + str(exc).splitlines()[0][:120])
                    continue
                print("PROBE " + label + " term=" + term
                      + " len=" + str(len(text))
                      + " verdict=" + repr(verdict(text)))
                _chunks(label.lower() + "body", text, most=2)
        finally:
            browser.close()
    return 0
