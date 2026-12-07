"""Open the one ApplicantStream page where the office ticks "Leader In Calendar".

WHY (Megan, 2026-11-23, with the page circled): "this is the page that we
should open for them to make sure that the setting is checked. So it's
Settings, then Office level settings, then check marking Leader in Calendar.
And that's it. It auto saves from there. There's no submit button or
anything." It is for Raf's trainer-calendar audit -- the audit answers WHO
ran each interview, and nothing can answer that until the office records a
leader against them.

NOT THE SAME AS THE CALENDAR QUESTION ON THE ENROLMENT FORM. That one asks
whether their ApplicantStream calendar is on List view with Show Notes
ticked, which is a thing they look at. This is a setting on an admin page
they would otherwise never open, so we open it.

A WINDOW, BECAUSE A PERSON TICKS IT. Lucy holds the office's AppStream
session and could tick the box herself -- but ticking it also turns on
"Leader Is Required in First Round" and "in Second Round" underneath, which
changes what their recruiters are made to fill in. Megan asked for the page
to be OPENED for them, so the owner sees what is being switched on and does
it. That is the counted exception in visible_windows.py: a person acts.

IT SKIPS ITSELF WHEN THE BOX IS ALREADY TICKED, with no window at all --
finish_setup is a link an office may run a dozen times, and a step that
opens a browser every time is a step people stop running.

PICK THE OFFICE FIRST (fixed 2026-12-07, Ryan McSpadden's box). The
office's login is a call-center admin, so after sign-in AppStream shows
"(Office Not Selected)" and p=345 says "Office must be selected" -- no box,
which this step reported as "needs the ApplicantStream sign-in first" while
resume pushing on the same login said "done". Read live on Megan's session
12/7: opening `p=345&newOfficeId=<id>` picks the office AND opens the page in
one load (the switcher itself adds `newOfficeId` when used), and the box is
`input#iviewByInCal` inside its own <label>. Both 11280 and Ryan's 22820
already had it ticked, with "Leader Is Required in First/Second Round" off.

WHICH OFFICE: the one resume pushing works on this machine
(`resume_push.office_ids`), else the office config's AppStream id, else the
office this login's switcher finds under the owner's own name (Ryan's office
is in neither list: "McSpadden" -> 22820).

THE WINDOW USES THE PUSH'S OWN SESSION. AppStream's token lives in a
browser cookie (rqst_...), and since 12/3 the hidden check runs in the
board's own Chrome, so a token from there means nothing in the push's
Chrome. The window signs its own browser in and uses its own token.

    python -m automations.icd_alerts.leader_in_calendar
"""
from __future__ import annotations

import sys
from typing import List

# Settings -> Office Level Settings, from the URL in the screenshot
# (applicantstream.com/index.cfm?rqst=<token>&p=345).
OFFICE_LEVEL_SETTINGS_PAGE = 345

# The checkbox: by its id (read live 12/7), and by the words beside it as the
# fallback, since the label is what Megan pointed at.
LABEL = "Leader In Calendar"

BOX_ID = "iviewByInCal"          # the checkbox's id, read live 2026-12-07
MUST_PICK = "Office must be selected"   # p=345 with no office picked

WAIT_SECONDS = 300
POLL_SECONDS = 5
LOAD_SECONDS = 20


def _page_url(token: str, office_id: str = "") -> str:
    """Office Level Settings for a live rqst token, with the office picked.

    `newOfficeId` is what the office switcher adds when it is used, and it
    picks the office in the same load. `resume_push.AS_BASE` and not
    `tableau_patchright.APPSTREAM_BASE` -- the same URL, out of a module that
    SHIPS (that import once made this step answer ModuleNotFoundError on every
    office, 2026-11-24).
    """
    from automations.icd_alerts import resume_push as RP
    url = "%s?rqst=%s&p=%d" % (RP.AS_BASE, token, OFFICE_LEVEL_SETTINGS_PAGE)
    if office_id:
        url += "&newOfficeId=%s" % office_id
    return url


def _dedupe(ids) -> List[str]:
    out = []
    for i in ids:
        i = str(i or "").strip()
        if i and i not in out:
            out.append(i)
    return out


def known_offices() -> List[str]:
    """This machine's AppStream office ids from what it already knows:
    resume pushing's list, then the office config. [] when neither has it."""
    ids: List[str] = []
    try:
        from automations.icd_alerts import resume_push as RP
        ids += list(RP.office_ids())
    except Exception:                               # noqa: BLE001
        pass
    if not ids:
        try:
            from automations.icd_alerts import onboarding_setup as OS
            from automations.office_admin import config as OC
            o = OC.office(OS.office_key())
            if o and o.appstream_id:
                ids.append(o.appstream_id)
        except Exception:                           # noqa: BLE001
            pass
    return _dedupe(ids)


def owner_names() -> List[str]:
    """The owner name(s) this machine was enrolled under."""
    try:
        from automations.icd_alerts import config as C
        return _dedupe(r.get("owner") for r in C.enrollments()
                       if isinstance(r, dict))
    except Exception:                               # noqa: BLE001
        return []


def offices_for_owner(items: List[str], owner: str) -> List[str]:
    """Office ids out of the switcher's dropdown rows ("22820\nRyan McSpadden\n
    Highline ...") whose owner line is this owner. First AND last name must
    match, so a namesake's office is never taken."""
    want = [w for w in owner.lower().split() if w]
    if len(want) < 2:
        return []
    got = []
    for raw in items:
        parts = [x.strip() for x in (raw or "").split("\n") if x.strip()]
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        name = parts[1].lower().split()
        if want[0] in name and want[-1] in name:
            got.append(parts[0])
    return _dedupe(got)


def _search_owner(app, owner: str, log=print) -> List[str]:
    """Type the owner's last name into this login's office switcher and keep
    the rows that are theirs. Read-only: the dropdown is read, never clicked."""
    last = (owner.split() or [""])[-1]
    if not last or not app._focus_search_box():
        return []
    box = app.page.locator("#searchMC")
    try:
        box.fill("")
        box.type(last, delay=60)
        app.page.locator("ul.ui-autocomplete li").first.wait_for(timeout=10_000)
        app.page.wait_for_timeout(800)
        items = app.page.locator("ul.ui-autocomplete li").all_inner_texts()
    except Exception:                               # noqa: BLE001
        items = []
    finally:
        try:
            box.fill("")
        except Exception:                           # noqa: BLE001
            pass
    found = offices_for_owner(items, owner)
    log("  office switcher, %r: %s" % (last, ", ".join(found) or "nothing for %s" % owner))
    return found


def _load_box(page, seconds: int = LOAD_SECONDS) -> str:
    """'ok' once the box is on the page; 'no office' when AppStream asks for
    an office instead; '' when neither shows. Waits: the page settles after
    domcontentloaded, and the old instant count() read an empty page."""
    for _ in range(seconds * 2):
        try:
            if page.locator("#%s" % BOX_ID).count() or \
                    page.get_by_text(LABEL, exact=False).count():
                return "ok"
        except Exception:                           # noqa: BLE001
            pass
        page.wait_for_timeout(500)
    try:
        if page.get_by_text(MUST_PICK, exact=False).count():
            return "no office"
    except Exception:                               # noqa: BLE001
        pass
    return ""


def is_ticked(page) -> bool:
    """Is the box ticked right now?

    Asked of the checkbox itself (#iviewByInCal), then of the one its label
    belongs to. A box that cannot be found answers False -- NOT True:
    claiming a setting is on when the page could not be read is how the audit
    would quietly have no leaders and nobody would look again.
    """
    try:
        box = page.locator("#%s" % BOX_ID)
        if box.count():
            return bool(box.first.is_checked(timeout=5_000))
    except Exception:                               # noqa: BLE001
        pass
    try:
        box = page.locator(
            "xpath=//input[@type='checkbox']"
            "[following-sibling::text()[contains(., '%s')] or "
            " following::text()[1][contains(., '%s')]]" % (LABEL, LABEL)
        ).first
        return bool(box.is_checked(timeout=5_000))
    except Exception:                               # noqa: BLE001
        pass
    try:
        lab = page.get_by_text(LABEL, exact=False).first
        box = lab.locator("xpath=preceding::input[@type='checkbox'][1]")
        return bool(box.is_checked(timeout=5_000))
    except Exception:                               # noqa: BLE001
        return False


def _not_found(office_id: str, state: str) -> str:
    if state == "no office":
        return ("could not pick office %s in ApplicantStream (Office Level "
                "Settings still asks for an office)" % office_id)
    return ("could not find the Leader In Calendar box on office %s's Office "
            "Level Settings" % office_id)


def run(log=print, dialogs=None) -> str:
    """One line for finish_setup's summary.

    HIDDEN FIRST, in the board's own Chrome (`eco_steps.appstream_here`, the
    office's own login): every office this machine works is checked, and an
    office that has already ticked it never sees a browser
    ([[feedback_eco_runs_in_background]]).
    """
    from automations.icd_onboarding import eco_steps as ES

    todo: List[str] = []
    try:
        with ES.appstream_here(log=log) as app:
            token = app.token
            if not token:
                return "needs the ApplicantStream sign-in first"
            offices = known_offices()
            if not offices:
                for owner in owner_names():
                    offices += _search_owner(app, owner, log=log)
                offices = _dedupe(offices)
            if not offices:
                return ("could not tell which ApplicantStream office is this "
                        "one's (not in resume pushing or the office list, and "
                        "the switcher found nothing under %s)"
                        % (" / ".join(owner_names()) or "no owner name"))
            for oid in offices:
                app.page.goto(_page_url(token, oid),
                              wait_until="domcontentloaded", timeout=60_000)
                state = _load_box(app.page)
                if state != "ok":
                    return _not_found(oid, state)
                if is_ticked(app.page):
                    log("  Leader In Calendar is already ticked (office %s)." % oid)
                else:
                    todo.append(oid)
    except Exception as e:                          # noqa: BLE001
        first = (str(e).strip().splitlines() or [""])[0]
        return "could not check it (%s: %s)" % (type(e).__name__, first[:120])
    if not todo:
        return "already done"

    # NOW the window, because now a person is needed -- which is the one
    # reason an ECO box may show one (icd_alerts.visible_windows: "person").
    if dialogs is None:
        from automations.icd_alerts import dialogs as dialogs
    dialogs.message(
        "One box to tick in ApplicantStream.\n\n"
        "A window is about to open on your Office Level Settings. "
        "Under Calendar, tick \"Leader In Calendar\".\n\n"
        "It saves itself -- there is no Save button for that box. "
        "Close the window when you have ticked it.")

    import re
    from automations.icd_alerts import resume_push as RP
    try:
        from patchright.sync_api import sync_playwright
    except ImportError:
        from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        # background=False: they have to see this one. The push's own Chrome,
        # signed in with its own token (a token from the board's Chrome is a
        # cookie that browser does not have).
        browser, ctx, page = RP._connect(p, background=False, url=RP.AS_BASE)
        if page is None:
            return "needs Lucy's Chrome to open"
        if not RP._on_console(page, ctx) and not RP.sign_in(page, ctx, log=log):
            return "needs the ApplicantStream sign-in first"
        m = re.search(r"rqst=([^&#]+)", page.url or "")
        tok = m.group(1) if m else (RP._rqst_tokens(ctx) or [""])[0]
        if not tok:
            return "needs the ApplicantStream sign-in first"
        for oid in todo:
            page.goto(_page_url(tok, oid), wait_until="domcontentloaded",
                      timeout=60_000)
            state = _load_box(page)
            if state != "ok":
                return _not_found(oid, state)
            waited, done = 0, False
            while waited < WAIT_SECONDS:
                page.wait_for_timeout(POLL_SECONDS * 1000)
                waited += POLL_SECONDS
                try:
                    if is_ticked(page):
                        log("  Leader In Calendar ticked (office %s)." % oid)
                        done = True
                        break
                except Exception:                   # noqa: BLE001
                    return "needs Leader In Calendar ticked"   # they closed the window
            if not done:
                return "needs Leader In Calendar ticked"
        return "done"


def main(argv=None) -> int:
    said = run()
    print(said)
    return 0 if said in ("done", "already done") else 1


if __name__ == "__main__":
    sys.exit(main())
