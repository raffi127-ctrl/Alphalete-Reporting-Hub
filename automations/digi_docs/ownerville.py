"""The OwnerVille half: add a rep, then generate their document bundle.

Built on the paths headshots/ov_upload.py already proved on this exact page —
the campaign walk, the short-probe DataTables search, the Show All widen, the
Edit -> "<Name> - Set Status" modal, and _click_any's every-shape clicking. Those
are imported rather than re-written: they carry a year of live-run scar tissue
(the whole-name search that filters to zero, the radio whose label isn't its own
node, the DataTable that re-renders under the first read) and a second copy
would have to learn all of it again.

THE RULE THIS FILE ENCODES: nothing submits until a control literally says
"Generate Document". Three buttons on the way look like the submit and are not.
`Generate Bundle` reveals the bundle dropdown; choosing the bundle reveals the
commission checkboxes; `Get Documents for Selected Bundle` opens the
per-document form. So every step WAITS for its own control to appear rather
than assuming a static form — that shape is exactly what produces an automation
clicking a control that is not there yet and reporting success.

Verified: nothing here has met a live page. The structure and the guards are
settled; the selectors want a Lucy 3 dry run. Each step logs what it saw, so
the first run says which selector missed rather than only that something timed
out.
"""
from __future__ import annotations

import re

from pathlib import Path

from automations.digi_docs import config
from automations.headshots.ov_upload import (   # proven on this same page
    _campaign_select, _click_any, _rep_row, _search_box, _search_probes,
    _show_all, find_rep,
)

PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / config.BROWSER_PROFILE_DIRNAME)


class AttestationIncomplete(RuntimeError):
    """Some attestation boxes were ticked and saved; some were not.

    Carries BOTH lists, because the difference matters to a human: `ticked` is
    what the audit log can legitimately say we asserted, and `missed` is the
    short list an admin actually has to go and click. Before this existed the
    whole set was thrown away on the first timeout and the channel simply said
    "the attestation boxes were not ticked" — true, but it made four boxes of
    work out of one."""

    def __init__(self, msg, *, ticked=(), missed=()):
        super().__init__(msg)
        self.ticked = list(ticked)
        self.missed = list(missed)


class Refused(RuntimeError):
    """We stopped on purpose. Never a crash — a refusal names its reason so the
    run's summary can say who was skipped and why."""


def session(*, headless: bool = True, verbose: bool = True):
    """Our OWN browser profile, never a shared one. The headshots tick drives
    OwnerVille on this same box whenever photos are in the thread, and the
    2026-08-19 profile-lock wedge is what separate profiles prevent.

    priority="scheduled" (2026-11-16) — THIS IS AN ENROLLED JOB AND IT
    OUTRANKS A CROSSTAB. The reservation machinery already exists for exactly
    this call (OWNERVILLE_PRIORITY_FILE, Megan 2026-09-03: "the post should
    take priority over the individual request… We shouldn't just go blank for
    an enrolled service"), and this report never claimed it.

    What that cost on Lucy 3, 2026-11-16: captainship_drafts took the session
    at 10:18:39 and held it to 13:04, the 10:30 add pass fought it for the
    whole window, and 26 of 52 new starts failed — the Slack post read as 26
    people with no documents. A crosstab that lands twenty minutes later
    costs nobody anything. A bundle that misses its start time means somebody
    turns up to their first day without their paperwork, and generating a
    bundle is a send with no unsend, so it cannot simply be retried later in
    the day once the clock has passed.

    A RESERVATION, NOT PREEMPTION. It never interrupts a run already holding
    the session — yanking it out from under an impersonated pull is its own
    disaster — it just means this pass gets the session the moment that
    holder finishes, instead of losing a coin flip to whichever Tableau job
    polls first.
    """
    # GUARDED. This module ships to an office box; `tableau_patchright` does
    # not -- it pulls in `recruiting_report.opt_phase` and the Hub behind it.
    # No shipped caller reaches this function today (every caller of
    # `ov.session` is a Hub-only file), so the crash is latent -- but the
    # alternative way to satisfy the ship guard, listing `session` as an
    # unreachable entry point, would exempt the name everywhere and so undo
    # the same guard on `applicant_tracker.applicantstream.session`, which IS
    # reachable from a box. A sentence costs nothing and exempts nothing.
    try:
        from automations.shared.tableau_patchright import ownerville_session
    except ImportError as e:
        raise RuntimeError(
            "OwnerVille cannot be opened this way on this computer. This "
            "session is the one the Hub's machines share, and the module "
            "behind it is not on an office box. The office-side session is "
            "`icd_alerts.ov_session.ownerville_here`, and "
            "`icd_onboarding.sessions.session_anywhere` is the call that "
            "picks between the two. (%s)" % e) from None
    return ownerville_session(headless=headless, verbose=verbose,
                              profile_dir=PROFILE_DIR,
                              priority="scheduled")


# --- phase 2: add the reps ------------------------------------------------

def bundle_settings(settings=None):
    """This office's Digi Docs answers; Alphalete's when none were passed.

    ONE PLACE DECIDES. Every caller here used `config`'s four constants
    directly, which is correct for exactly one office -- the one they were
    written for. `office_config.for_office` refuses an office nobody has
    asked rather than defaulting, and that refusal is the whole point: a
    bundle is a contract, and the wrong one is mailed to a real person before
    anybody notices. So `None` means the HOUSE office explicitly, never
    "whatever the constants happen to say".
    """
    if settings is not None:
        return settings
    # GUARDED, AND IT REFUSES RATHER THAN GUESSING. `office_config` holds the
    # per-office list and does not ship to an office box, while this module
    # does -- and three call sites in this very file pass a `settings` that
    # may be None. On a box that was a bare
    # ModuleNotFoundError: automations.digi_docs.office_config.
    #
    # The answer is NOT to fall back to the constants: this function's whole
    # reason for existing is that the wrong bundle is mailed to a real person
    # before anybody notices, and Alphalete's is the wrong bundle for every
    # office but one ([[feedback_no_cross_icd_account_overlap]],
    # [[feedback_house_rules_per_office]]). So a box that reaches here is a
    # caller that forgot to pass the office's own answers, and it is told so.
    try:
        from automations.digi_docs import office_config as OC
    except ImportError as e:
        raise RuntimeError(
            "no Digi Docs settings were passed, and the per-office list "
            "(digi_docs.office_config) is not on this computer -- it is the "
            "Hub's. Defaulting to Alphalete's bundle here would mail one "
            "office's documents to another office's new start, so this "
            "refuses: pass this office's own settings. (%s)" % e) from None
    return OC.for_office(OC.HOUSE)


def add_sales_rep(page, name: str, *, dry_run: bool = True,
                  verbose: bool = True, employee_id: str | None = None,
                  known_absent: bool = False, settings=None) -> str:
    """`+ Add Sales Rep` on View Progress. Returns 'added' | 'exists' | 'dry'.

    ADDING MAILS THEM (Megan 2026-08-31). OwnerVille sends the new start their
    onboarding email for the campaign they land on, so every path in here is a
    send with no unsend — which is why the campaign is chosen explicitly below
    and why `known_absent` is gated the way it is.

    NO TEAM IS SELECTED (Megan 2026-08-25). That dropdown sits between the
    employee picker and the Activate Now box — both of which we DO touch — so it
    reads like a required field and is precisely the one an automation would
    helpfully fill in. Activate Now is checked by default; leave it alone too.

    `known_absent` skips the per-person find_rep because a roster_snapshot has
    already answered it for the whole cohort. ONLY pass it for a name read as
    missing from a roster that PROVED it was complete — a partial read reports
    real people as absent, and absent-when-wrong now means a duplicate welcome
    email. OwnerVille's own picker is the backstop (it does not offer someone
    already on the campaign), but it is a backstop, not the plan.
    """
    if not known_absent:
        # RES-AT&T ONLY. This is the "are they already here?" check, and here
        # the narrow search is not just a saving: a same-surname hit on another
        # campaign would return "exists" for someone who is NOT on ours, and
        # this person would never be added at all.
        row, _campaign, _matched = find_rep(
            page, name, verbose=False,
            campaigns=[bundle_settings(settings).campaign])
        if row is not None:
            if verbose:
                print(f"  {name}: already in OwnerVille")
            return "exists"
    if dry_run:
        if verbose:
            print(f"  {name}: WOULD add")
        return "dry"

    # ADD ON THE RIGHT CAMPAIGN, EXPLICITLY. Whatever the page is showing is
    # wherever find_rep's walk ENDED, which is the last option in the dropdown
    # — "Water - Primo / RSW B2B". A morning of new starts went in under it
    # before anyone noticed (2026-08-31), and the campaign is not cosmetic: the
    # bundle list is per campaign, so the wrong one means the wrong contract.
    _select_campaign(page, bundle_settings(settings).campaign,
                     verbose=verbose)
    # WAIT FOR THE BUTTON. _click_any skips whatever is not on the page at that
    # instant, so a slow campaign reload read as "no such button" (2026-12-28).
    try:
        page.locator("a:has-text('Add Sales Rep'), "
                     "button:has-text('Add Sales Rep')").first.wait_for(
            state="visible", timeout=30000)
    except Exception:                                       # noqa: BLE001
        pass                    # _click_any tries every shape and says why
    _click_any(page, "Add Sales Rep", page=page)
    modal = page.locator("div[role='dialog'], .modal:visible").filter(
        has_text="Add Sales Rep").first
    modal.wait_for(state="visible", timeout=20000)

    # The employee picker is the FIRST visible select in the modal; the team
    # picker is the second and stays on '-Select a Team-'.
    picker = modal.locator("select:visible").first
    picker.wait_for(state="visible", timeout=15000)
    _select_person(picker, name, employee_id=employee_id)

    _click_any(modal, "Add", page=page)
    page.wait_for_load_state("networkidle")
    if verbose:
        print(f"  {name}: added")
    return "added"


# --- the whole roster in one read (moved here from roster_check 2026-08-31) ---
# The add used to run a WHOLE-SITE SEARCH per person just to answer "is this
# person already here?" — reload View Progress, walk every campaign twice,
# type probes at 40ms a key. ~2 minutes each, so 54 people was 90 minutes of
# searching to do 54 modals, and two runs died on their timeout partway with
# the sends coming.
#
# Ask once instead. But the FIRST version of this read one page per campaign
# and called 24 rows a roster, which reported 29 real people as missing — so
# it now proves it read everything by comparing against DataTables' own "of N
# entries", and says so. An unproven roster is worth nothing here: since
# adding a rep MAILS them their onboarding email, "absent" being wrong is a
# duplicate welcome to a real person, not just noise.


def _norm_row(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def snapshot(page, *, verbose: bool = True) -> tuple:
    """(rows, complete) — every row on View Progress, and whether we PROVED it.

    2026-08-31, twice. The first version read `tbody tr` once per campaign and
    got 24, 1, 24 — page sizes, not rosters — and on that it reported 29 of 52
    people "not in OwnerVille", including two the add pass had logged as added
    the same morning. The second version tried to widen the length menu and walk
    Next, and reported the same 49 rows, so the pagination guess was wrong too.

    Guessing at pagination markup is what failed both times. So stop guessing
    and ask the table: DataTables prints "Showing 1 to 24 of 61 entries", and
    that N is the truth about how many rows exist. If what we read does not
    reach it, this run says INCOMPLETE and the caller must not claim anybody is
    missing — an under-read roster names real people as absent and invites
    adding them twice.
    """
    from automations.b2b_dispositions.capture import capture_rqst
    from automations.headshots.ov_upload import (
        VIEW_PROGRESS_P, _campaign_select, _show_all,
    )
    rqst = capture_rqst(page)
    page.set_default_navigation_timeout(90000)
    page.goto(f"https://v2.ownerville.com/index.cfm?p={VIEW_PROGRESS_P}"
              f"&rqst={rqst}", wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                       # noqa: BLE001
        pass
    sel = _campaign_select(page)
    rows_seen, complete = set(), True
    for opt in sel.locator("option").all_inner_texts():
        label = opt.strip()
        if not label:
            continue
        sel.select_option(label=label)
        try:
            page.wait_for_load_state("networkidle", timeout=60000)
        except Exception:                   # noqa: BLE001
            pass
        _show_all(page)
        try:
            page.wait_for_load_state("networkidle", timeout=60000)
        except Exception:                   # noqa: BLE001
            pass
        before = len(rows_seen)
        read = _read_pages(page, rows_seen)
        claimed = _entries_total(page)
        ok = claimed is None or read >= claimed
        complete = complete and ok
        if verbose:
            says = "?" if claimed is None else str(claimed)
            print(f"  {label}: read {read}, table says {says}"
                  f"{'' if ok else '  ⛔ INCOMPLETE'}"
                  f"  (+{len(rows_seen) - before} new)", flush=True)
    return rows_seen, complete


def _entries_total(page):
    """The N in DataTables' "Showing 1 to 24 of N entries". None if unreadable —
    unreadable is not zero, and the caller treats it as "cannot prove"."""
    try:
        txt = page.locator("div[id$='_info'], .dataTables_info").first.inner_text(
            timeout=4000)
    except Exception:                       # noqa: BLE001
        return None
    m = re.search(r"of\s+([\d,]+)\s+entries", txt or "", re.I)
    return int(m.group(1).replace(",", "")) if m else None


def _show_all_entries(page) -> int:
    """Put DataTables' length menu on its largest option ("All" where OV offers
    one) and return that option's size, 0 when the table has no such menu.

    WHY THIS EXISTS (2026-09-14). Clicking Next on this table has never once
    worked. Two earlier attempts guessed at the pagination markup and both came
    back with the same 49 rows; the third guess, the one below, re-read page ONE
    sixty times on RES-AT&T -- "read 1440, table says 117", with 24 distinct
    rows behind the 1440. The length menu is the one control that does not need
    the pagination markup to be right: put it on All and the whole roster is in
    the DOM at once, which makes the Next-walk a fallback instead of the plan.
    """
    sel = page.locator("div[id$='_length'] select, div.dataTables_length select, "
                       "select[name$='_length']").first
    try:
        if not sel.count():
            return 0
        values = [(v or "").strip() for v in
                  sel.evaluate("el => [...el.options].map(o => o.value)")]
    except Exception:                       # noqa: BLE001
        return 0
    if not values:
        return 0

    def _size(v: str) -> int:
        try:
            n = int(v)
        except ValueError:
            return 0
        # DataTables spells "All" as -1, which IS the biggest option, not the
        # smallest. Reading it as a number is how "All" loses to "10".
        return 10 ** 9 if n < 0 else n

    best = max(range(len(values)), key=lambda i: _size(values[i]))
    if _size(values[best]) <= 0:
        return 0
    try:
        sel.select_option(index=best)
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                       # noqa: BLE001
        return 0
    page.wait_for_timeout(1200)             # the All table is much bigger
    return _size(values[best])


def _read_pages(page, rows_seen: set) -> int:
    """Read every row of the campaign now showing. Returns how many DISTINCT
    rows THIS campaign contributed.

    DISTINCT, not rows-read (2026-09-14). `snapshot` compares this against
    DataTables' own "of N entries" to decide whether the roster can be trusted,
    and the old count re-counted the same row on every re-read of the same page.
    So RES-AT&T read its first 24 rows sixty times, reported 1440, and walked
    through a 117-entry check with 93 people never looked at -- the precise
    under-read that guard exists to catch, waved through by the guard itself.
    An under-read roster names real people as absent, and absent-when-wrong
    means adding someone twice, which mails them a second welcome.

    A page that contributes NOTHING new is also the signal that Next did not
    advance: stop on it instead of spending the remaining iterations re-reading
    the same page.
    """
    _show_all_entries(page)
    mine = set()
    for _ in range(60):                     # backstop, never a real page count
        rows = page.locator("tbody tr")
        n = rows.count()
        before = len(mine)
        for i in range(n):
            try:
                mine.add(_norm_row(rows.nth(i).inner_text(timeout=2000)))
            except Exception:               # noqa: BLE001
                continue
        if n and len(mine) == before:
            break                           # Next did not advance
        nxt = page.locator("a:has-text('Next'):visible, "
                           "li.next:visible a, a.paginate_button.next:visible"
                           ).first
        try:
            if not nxt.count():
                break
            klass = (nxt.get_attribute("class") or "") + " " + (
                nxt.evaluate("e => e.parentElement ? e.parentElement.className : ''")
                or "")
            if "disabled" in klass.lower():
                break
            nxt.click()
            page.wait_for_timeout(900)
        except Exception:                   # noqa: BLE001
            break
    rows_seen |= mine
    return len(mine)


def present(rows_seen: set, name: str) -> bool:
    """Every part of the name somewhere in one row, in order, whitespace-loose —
    the same shape ov_upload._rep_row matches with."""
    parts = [re.escape(p) for p in name.split() if p]
    if not parts:
        return False
    pat = re.compile(r"\s+".join(parts), re.I)
    return any(pat.search(r) for r in rows_seen)

def _select_campaign(page, want: str, *, verbose: bool = True) -> str:
    """Put the campaign dropdown on `want` and wait for the table to reload.

    Refuses unless exactly one option matches. Adding on the wrong campaign is
    silent — the rep lands somewhere real, just not where their contract lives —
    so this must never fall back to whatever is already selected."""
    sel = _campaign_select(page)
    options = [o.strip() for o in sel.locator("option").all_inner_texts()
               if o.strip()]
    hits = [o for o in options if want.lower() in o.lower()]
    if len(hits) != 1:
        raise Refused(f"campaign {want!r} matched {len(hits)} of "
                      f"{len(options)} options ({options[:6]}) — refusing to "
                      f"add on a campaign we cannot name exactly")
    sel.select_option(label=hits[0])
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                                       # noqa: BLE001
        pass
    if verbose:
        print(f"  campaign: {hits[0]}")
    return hits[0]


def _select_person(picker, name: str, *, employee_id: str | None = None) -> None:
    """Pick the employee by the closest option label, or by employee id.

    OV spells names its own way, so match on the last name plus a first-name
    prefix rather than the exact string — the same reason find_rep probes short.
    Two options that both match is a REFUSAL, never a guess: adding the wrong
    person is the start of mailing them somebody else's contract.

    THE NAME IS NOT ALWAYS ENOUGH (Megan 2026-08-31). The directory held two
    Nathan Sanchez — different people, different emails, four weeks apart in
    start date — and the dropdown renders both as the identical string "Nathan
    Sanchez". No amount of name matching separates those. `employee_id` is how
    a human answers the question the page cannot: it matches the option's VALUE
    (the id OV carries there) or an id shown in the label, and still refuses
    unless exactly one option matches. An id that matches nothing is a refusal
    too — never a silent fall back to the ambiguous name, which is the one
    outcome that could mail a contract to the wrong person.
    """
    opts = picker.locator("option")
    options = [o.strip() for o in opts.all_inner_texts()]
    values = []
    for i in range(len(options)):
        try:
            values.append((opts.nth(i).get_attribute("value") or "").strip())
        except Exception:                   # noqa: BLE001
            values.append("")

    if employee_id:
        eid = str(employee_id).strip()
        hits = [i for i, (lbl, val) in enumerate(zip(options, values))
                if eid == val or eid in re.findall(r"\d+", val)
                or eid in re.findall(r"\d+", lbl)]
        if not hits:
            raise Refused(f"{name}: employee id {eid} is not in the Add Sales "
                          f"Rep list (saw {len(options)} option(s))")
        if len(hits) > 1:
            raise Refused(f"{name}: employee id {eid} matched {len(hits)} "
                          f"options — refusing to guess")
        picker.select_option(index=hits[0])
        print(f"  {name}: picked employee id {eid}")
        return

    # AN EXACT NAME IS NOT AN AMBIGUITY (Megan 2026-09-14, holding up the
    # dropdown: "1 is juliet 1 is julian").
    #
    # The rule below matches the surname plus the FIRST FOUR LETTERS of the
    # first name, and "juli" is the first four letters of BOTH Juliet and
    # Julian. So 'Juliet Rodriguez' -- which is sitting in the list, spelled
    # exactly that way -- was reported as two employees matching, and refused
    # all afternoon while somebody was asked for an employee id that was never
    # needed. A prefix collision is a weakness of the rule, not a genuine
    # doubt about who the person is.
    #
    # THE REAL AMBIGUITY IS STILL REFUSED, and it looks different: two options
    # rendering the IDENTICAL string. That is the duplicate Nathan Sanchez
    # (2026-08-31) -- different people, different emails, one spelling -- and
    # no amount of matching separates those, which is what --employee-id is
    # for. One exact match is the strongest signal this page can give us; two
    # is the case where it can give us nothing.
    from automations.digi_docs import namematch as _nm
    exact = [o for o in options if _nm.norm(o) == _nm.norm(name)]
    if len(exact) == 1:
        picker.select_option(label=exact[0])
        return
    if len(exact) > 1:
        raise Refused(f"{name}: {len(exact)} employees are spelled EXACTLY "
                      f"this way — the page cannot tell them apart and nor "
                      f"can we. Re-run scoped with the employee id from the "
                      f"OV directory: --only \"{name}\" --employee-id <id>")

    parts = [p for p in name.split() if p]
    last = parts[-1].lower() if parts else ""
    first4 = parts[0][:4].lower() if len(parts) > 1 else ""
    # `surname_fits` too: this pick is the one that mails a contract, and the
    # raw "is it in there somewhere" test pairs a one-letter last name with
    # anybody (Raf's tab, 2026-12-22).
    fits = _nm.norm(last)
    hits = [o for o in options
            if last and last in o.lower() and (not first4 or first4 in o.lower())
            and _nm.surname_fits(fits, o)]
    if not hits:
        # SAY WHAT THE PAGE ACTUALLY OFFERED (2026-09-14). This line has two
        # opposite meanings -- already on the campaign, so OV stops offering
        # them, or not an employee at all -- and for fifteen people in one
        # morning it could not tell Raf's office which. The option COUNT splits
        # it on sight: 0 means the picker never loaded and nothing about these
        # people is known; a few hundred means the directory is there and this
        # name is not in it. The near-misses split it further, because the
        # match needs the surname AND the first four letters of the first name,
        # so Billy/William, Cortney/Courtney, Le'derius/Lederius and
        # Quinones/Quiñones all miss in silence. A spelling mismatch belongs in
        # the ICD Aliases sheet, not in a per-report patch -- but only if the
        # refusal says enough to recognise one.
        # THE SURNAME COUNT IS THE ANSWER; the fuzzy list is only colour.
        #
        # The first version of this hint asked difflib first and only fell back
        # to the surname when difflib came back empty. difflib scored 'Alysia
        # Garcia' against 'Billy Garvin' over its cutoff, so the surname was
        # never looked at at all -- and the refusal was read as proof that no
        # Garvin exists in the directory, which it never was. Ask BOTH, always,
        # and put the count first, because "0 of 584 share this surname" is the
        # sentence that actually decides whether this person is missing or
        # merely spelled differently. Normalised on both sides, so an accent or
        # an apostrophe cannot hide a real match the way it does in the strict
        # rule above.
        import difflib
        from automations.digi_docs import namematch as _nm
        _, last_n = _nm.parts(name)
        mates = [o for o in options if last_n and last_n in _nm.norm(o)]
        near = difflib.get_close_matches(name, options, n=3, cutoff=0.55)
        bits = [f"saw {len(options)} option(s)"]
        if last_n:
            same = (": " + ", ".join(repr(o) for o in mates[:4])) if mates else ""
            bits.append(f"{len(mates)} share the surname {last_n!r}{same}")
        if near:
            bits.append("closest: " + ", ".join(repr(o) for o in near))
        raise Refused(f"{name}: not in the Add Sales Rep employee list "
                      f"({'; '.join(bits)})")
    if len(hits) > 1:
        raise Refused(f"{name}: {len(hits)} employees match ({hits[:3]}) — "
                      "refusing to guess. Re-run scoped with the employee id "
                      f"from the OV directory: --only \"{name}\" "
                      f"--employee-id <id>")
    picker.select_option(label=hits[0])


# --- phase 3: generate the bundle ----------------------------------------

def open_set_status(page, name: str, *, verbose: bool = True,
                    campaign: str = ""):
    """Search the rep, click Edit, return (modal, matched_name).

    find_rep does the short probes and the Show All widen — a just-added rep is
    often outside the default 3-week activation window, which is exactly the
    case that widen exists for.

    THE CAMPAIGN IS PINNED TO EXACTLY ONE, never walked (Megan 2026-09-07).
    This is the path that goes on to generate a bundle and to owner-submit, so
    a hit on the wrong campaign would send the wrong person's documents or
    attest for somebody else's rep.

    `campaign` says WHICH one, and defaults to Alphalete's RES-AT&T so every
    caller written before this reads exactly as it did. An ICD is on its own
    campaign, so this had to become the caller's to name: hardcoding
    RES-AT&T here is what made the Owner Submit press Alphalete-only, and a
    silent fallback to it would have searched an ICD's new start on Alphalete's
    roster, found nobody, and called that "not in OwnerVille".
    Pass the office's own `ov_program`
    ([[reference_campaign_picks_the_workbook]] is the same lesson on Tableau).
    """
    row, campaign, matched = find_rep(
        page, name, verbose=verbose,
        campaigns=[campaign or config.ADD_CAMPAIGN])
    if row is None:
        raise Refused(f"{name}: not found in OwnerVille (tried {campaign})")
    _click_any(row, "Edit", page=page)
    modal = page.locator("div[role='dialog'], .modal:visible").filter(
        has_text="Set Status").first
    modal.wait_for(state="visible", timeout=20000)
    return modal, matched


_STATES = ("REQUIRED ACTION", "COMPLETED", "PENDING")


def _status_rows(modal, label: str):
    """Every element in the Set Status modal containing `label`, INNERMOST
    first.

    `filter(has_text=...)` returns DOM order, so ancestors come before
    descendants and `.first` is the outermost match -- which, since the whole
    modal contains the text, is the modal. That trap already cost this build
    one round in _expand; both callers now share this one ordering so it cannot
    be re-learned in a third place.
    """
    rows = modal.locator("div,li,tr").filter(has_text=label)
    try:
        n = rows.count()
    except Exception:                                       # noqa: BLE001
        return []
    return [rows.nth(i) for i in range(n - 1, -1, -1)]


def _row_state(modal, label: str, *, verbose: bool = True) -> str:
    """The state chip on ONE Set Status row: 'REQUIRED ACTION' / 'COMPLETED' /
    'PENDING', or '' when it can't be read.

    The row is identified by carrying EXACTLY ONE chip. Anything smaller than
    the row (the label's own span) carries none; anything larger carries
    several, because every other step has a chip too. Reading the outermost
    match instead -- the whole modal -- returns whichever chip appears first in
    it, which for a new rep is always REQUIRED ACTION whatever this row
    actually says. That is the 2026-08-25 probe's silent bug: docs_still_owed
    answered True for everyone, so reps who already HAD their documents were
    walked all the way to the portal, where OwnerVille offered no bundle and
    the run called it a refusal.
    """
    for row in _status_rows(modal, label):
        try:
            txt = (row.inner_text(timeout=3000) or "").upper()
        except Exception:                                   # noqa: BLE001
            continue
        counts = {s: txt.count(s) for s in _STATES}
        if sum(counts.values()) == 1:
            state = next(s for s, c in counts.items() if c)
            if verbose:
                print(f"    {label}: {state}")
            return state
    if verbose:
        print(f"    {label}: no state chip found")
    return ""


def docs_still_owed(modal) -> bool:
    """Is ONBOARDING DOCUMENTS still REQUIRED ACTION?

    OwnerVille refuses a second generate for the same rep, so this is NOT what
    prevents a double-send — the platform is. It keeps a re-run QUIET (a batch
    re-run would otherwise walk every already-done rep through the whole
    click-path to collect a refusal) and keeps that refusal MEANINGFUL: if we
    only generate for reps we believe still need it, a "won't allow" means our
    picture is wrong and is worth saying out loud.
    """
    return docs_row_state(modal) == config.DOCS_NEEDED_STATE


def docs_row_state(modal, row: str = "") -> str:
    """The ONBOARDING DOCUMENTS chip, for a caller that wants to SAY it.

    Probe 6 (2026-08-25) read 23 of 29 reps as PENDING and 6 as REQUIRED
    ACTION, and the skip line called all 23 "already has documents". PENDING
    and COMPLETED are not the same claim -- one is a bundle out and unsigned,
    the other is done -- and the Monday reader of that log should not have to
    know which one the code meant."""
    return _row_state(modal, row or config.DOCS_ROW)


def docs_generated(modal, page, row: str = "") -> tuple:
    """Has OwnerVille generated a bundle for this rep? (True/False/None, text)

    THE DISCRIMINATOR PENDING NEVER HAD (2026-10-05). The chip reads PENDING
    both for a packet that is out awaiting signature (Ossaid Abusroor, 9/07)
    and for one that never went (Megan's four the same day; Dolores Salgado,
    Jessica Nash, Edith Gonzalez, Kierra Smith, Nicholas Wonzer on 10/05). So
    the send pass reported every PENDING person and sent nobody.

    The expanded row says it in words: "Digital doc not yet generated." above
    the portal button when nothing has gone. That is OwnerVille's own answer
    from the documents side, which is what the 9/07 note said was needed.

      False -> the row SAYS not yet generated: safe to send.
      True  -> the row says "generated but ... not yet signed": a bundle exists.
      None  -> neither phrase, or the row would not open: report it.

    The text is returned so the log shows what was read either way.
    """
    label = row or config.DOCS_ROW
    _expand(modal, label, page, verbose=False)
    if not _revealed(modal, "Access Digital Doc Portal", ms=4000):
        return None, ""
    body = ""
    for r in _status_rows(modal, label):
        try:
            if not r.is_visible():
                continue
            txt = r.inner_text(timeout=3000) or ""
        except Exception:                                   # noqa: BLE001
            continue
        if "access digital doc portal" in txt.lower():
            body = " ".join(txt.split())
            break
    if config.DOCS_NOT_GENERATED.lower() in body.lower():
        return False, body
    try:
        if modal.get_by_text(config.DOCS_NOT_GENERATED,
                             exact=False).first.is_visible():
            return False, body
    except Exception:                                       # noqa: BLE001
        pass
    # POSITIVE PROOF ONLY (Megan's screenshot, Kierra Smith 2026-10-05): a sent
    # bundle reads "Digital doc generated but Sales Rep have not yet signed."
    # Anything else is a wording we have not seen -- report it, never silence.
    if config.DOCS_GENERATED.lower() in body.lower():
        return True, body
    return None, body


def open_docs_portal(page, modal, row: str = ""):
    """Expand ONBOARDING DOCUMENTS → gray `Access Digital Doc Portal`.

    It opens a NEW TAB, so the click is wrapped in expect_page(): the click
    returns before the page exists, and patchright's evaluate runs in an
    isolated world, so any "read the current page" shortcut quietly reads the
    OLD tab.
    """
    # Already open when docs_generated() just read it — clicking the row again
    # would COLLAPSE it and hide the button.
    if not _revealed(modal, "Access Digital Doc Portal", ms=500):
        _expand(modal, row or config.DOCS_ROW, page)
    with page.context.expect_page(timeout=30000) as popup:
        _click_any(modal, "Access Digital Doc Portal", page=page)
    tab = popup.value
    tab.wait_for_load_state("domcontentloaded", timeout=60000)
    return tab


def _expand(modal, label: str, page, *, reveals: str = "",
            verbose: bool = True) -> None:
    """Open one collapsible Set Status section and WAIT for its contents.

    Three traps, each one paid for by a probe run (2026-08-25):

    `filter(has_text=...).first` matches the OUTERMOST element containing the
    text -- and since the whole modal contains it, that is the modal. Clicking
    that expands nothing (run 3).

    `.last` is the innermost match, which is usually the row -- but on
    BACKGROUND CHECK it is a node inside the collapsed body, and the run died
    on it with "element is not visible / retrying scroll into view action"
    (run 5). So walk innermost outwards and take the first VISIBLE candidate
    rather than trusting either end of the list.

    And the click has to be FOLLOWED by a wait: these sections render their
    contents on expand, so looking immediately finds nothing even when the
    click worked.
    """
    marker = reveals or "Access Digital Doc Portal"
    # ALREADY OPEN IS DONE. OwnerVille expands whichever section needs action
    # first, and WHICH ONE that is differs per rep -- Patricia Yanez's modal
    # opened on OWNER SUBMIT, the next rep's opened on SERVICE. Clicking the
    # row of a section that is already open CLOSES it, and the run then looks
    # for a control it just hid: _tick_one times out on visibility, that one
    # box is missed, and the save still writes the others. That is how SERVICE
    # came out ticked on some people and not others (Megan, 2026-11-16) with
    # nothing in the log naming it, because _expand does not raise -- it prints
    # and returns, and the caller reports whatever it could not find.
    if _revealed(modal, marker, ms=1500):
        return
    target = None
    for row in _status_rows(modal, label):
        try:
            if row.is_visible():
                target = row
                break
        except Exception:                                   # noqa: BLE001
            continue
    if target is None:
        try:
            target = modal.get_by_text(label, exact=False).first
        except Exception:                                   # noqa: BLE001
            target = None
    if target is None:
        # SAY WHAT IS ACTUALLY THERE (2026-08-31). "DRUG TEST" stopped
        # expanding for every rep in the 12:04 run and the log could only
        # report that it had not — leaving the real section name unknowable
        # from the log, which is the one thing needed to fix it.
        try:
            seen = [t.strip()[:40] for t in
                    modal.locator("div,li,tr").all_inner_texts()[:40]
                    if t.strip() and len(t.strip()) < 60]
            print(f"    ({label}: not found. Sections visible: {seen[:12]})")
        except Exception:                                   # noqa: BLE001
            pass
        raise Refused(f"{label}: no such section in the Set Status modal")

    try:
        target.scroll_into_view_if_needed(timeout=8000)
    except Exception:                                       # noqa: BLE001
        # Not fatal on its own -- the click below may still land, and a section
        # already in view needs no scroll. Killing a 30-rep batch over it
        # (run 5) is the wrong trade.
        if verbose:
            print(f"    ({label}: couldn't scroll into view — clicking anyway)")
    try:
        target.click(timeout=10000)
    except Exception:                                       # noqa: BLE001
        if verbose:
            print(f"    ({label}: the row itself wasn't clickable)")
    try:
        modal.get_by_text(marker, exact=False).first.wait_for(
            state="visible", timeout=8000)
        return
    except Exception:                                       # noqa: BLE001
        pass
    # Some rows only respond on the chevron, not the label. Try the last
    # clickable thing on the row before giving up.
    if verbose:
        print(f"    ({label}: label click didn't reveal — trying the chevron)")
    try:
        target.locator("svg,i,button,span").last.click(timeout=6000)
        modal.get_by_text(marker, exact=False).first.wait_for(
            state="visible", timeout=8000)
        return
    except Exception:                                       # noqa: BLE001
        pass
    if _force_expand(modal, label, marker, verbose=verbose):
        return
    if verbose:
        print(f"    ({label}: still not expanded — the caller will say "
              f"what it could not find)")


def _revealed(modal, marker: str, ms: int = 2200) -> bool:
    try:
        modal.get_by_text(marker, exact=False).first.wait_for(
            state="visible", timeout=ms)
        return True
    except Exception:                                       # noqa: BLE001
        return False


def _force_expand(modal, label: str, marker: str, *,
                  verbose: bool = True) -> bool:
    """Last resort: work through every plausible toggle for this section.

    WHY (Megan 2026-08-31, "fix the drug test"). BACKGROUND CHECK opened on the
    first strategy all morning and DRUG TEST opened on none of them — the row
    was found, but `the row itself wasn't clickable`, the label click revealed
    nothing, and the chevron did not answer either. Every rep in two runs
    failed there, so nobody's attestation boxes got ticked.

    Guessing which single element is the real toggle is what failed three
    times. So stop guessing: walk the candidate rows innermost outwards and,
    for each, try a real click, a JS click (which ignores overlays and
    pointer-events, the usual reason a visible element "isn't clickable"), and
    the clickable descendants — checking after every attempt whether the
    section actually opened. Bounded and short-timeout throughout, so the worst
    case is a slow section rather than a hung batch.

    Also handles <details>, where there is no click to make at all: the section
    opens by setting the attribute.
    """
    tried = 0
    for row in list(_status_rows(modal, label))[:6]:
        # a <details> section opens by attribute, not by click
        try:
            row.evaluate("e => { const d = e.closest('details');"
                         "       if (d) d.open = true; }")
            if _revealed(modal, marker):
                if verbose:
                    print(f"    ({label}: opened as a <details>)")
                return True
        except Exception:                                   # noqa: BLE001
            pass
        for how, act in (
            ("force click", lambda r=row: r.click(timeout=4000, force=True)),
            ("js click", lambda r=row: r.evaluate("e => e.click()")),
        ):
            tried += 1
            try:
                act()
            except Exception:                               # noqa: BLE001
                continue
            if _revealed(modal, marker):
                if verbose:
                    print(f"    ({label}: opened on a {how})")
                return True
        for sel in ("button", "a", "[role='button']", "svg", "i", "span"):
            try:
                kids = row.locator(sel)
                for i in range(min(kids.count(), 3)):
                    tried += 1
                    try:
                        kids.nth(i).evaluate("e => e.click()")
                    except Exception:                       # noqa: BLE001
                        continue
                    if _revealed(modal, marker):
                        if verbose:
                            print(f"    ({label}: opened on a {sel} inside "
                                  f"the row)")
                        return True
            except Exception:                               # noqa: BLE001
                continue
    if verbose:
        print(f"    ({label}: {tried} toggle attempt(s), none opened it)")
    return False


def _choose_bundle_type(tab, label: str, *, verbose: bool = True) -> None:
    """Select the Bundle Type radio, then SAY whether it actually took.

    Prefer the INPUT associated with the label over the label's text: clicking
    text can land on a node that isn't wired to the control, leaving the radio
    unset -- and then `Generate Bundle` reveals nothing and step 2 gets blamed
    for step 1's failure.

    Run 4 (2026-08-25) is exactly that ambiguity: the log showed the click
    happening and the next control missing, with no way to tell which of the
    two had gone wrong. So the click is now followed by a read of the radio's
    checked state, and the answer goes in the log either way.
    """
    how = ""
    for name, attempt in (
            ("role=radio", lambda: tab.get_by_role("radio", name=label,
                                                   exact=False)),
            ("label>input", lambda: tab.locator("label", has_text=label
                                                ).locator("input[type='radio']")),
            ("label", lambda: tab.locator("label", has_text=label)),
            ("text", lambda: tab.get_by_text(label, exact=False))):
        try:
            loc = attempt().first
            loc.wait_for(state="visible", timeout=6000)
            loc.click(timeout=6000)
            how = name
            break
        except Exception:
            continue
    if not how:
        raise Refused(f"couldn't select bundle type {label!r}")
    if verbose:
        print(f"    bundle type via {how}: {_radio_state(tab, label)}")


def _radio_state(tab, label: str) -> str:
    """'CHECKED' / 'NOT checked' / 'unreadable' for the radio named `label`.

    The last two shapes _choose_bundle_type tries click TEXT, which can leave
    the radio untouched while the click itself reports success. This is the
    read that tells those apart."""
    for attempt in (
            lambda: tab.get_by_role("radio", name=label, exact=False),
            lambda: tab.locator("label", has_text=label
                                ).locator("input[type='radio']")):
        try:
            loc = attempt().first
            if loc.count():
                return "CHECKED" if loc.is_checked(timeout=3000) else "NOT checked"
        except Exception:
            continue
    return "unreadable"


_DUMP_JS = """() => {
  const vis = (el) => { const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0; };
  const cut = (s, n) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, n);
  const out = [];
  document.querySelectorAll('select').forEach((s) => {
    if (!vis(s)) return;
    const opts = Array.from(s.options).slice(0, 3)
                      .map((o) => cut(o.text, 20));
    const sel = (s.selectedIndex >= 0)
                ? cut(s.options[s.selectedIndex].text, 28) : '(none)';
    out.push('SEL ' + cut(s.name || s.id, 16) + ' n=' + s.options.length +
             ' SELECTED=' + sel + ' [' + opts.join(' / ') + ']');
  });
  document.querySelectorAll('input').forEach((i) => {
    if (i.type === 'hidden') return;
    const box = (i.type === 'radio' || i.type === 'checkbox');
    if (!vis(i) && !box) return;
    const lab = (i.labels && i.labels[0]) ? i.labels[0].innerText : '';
    out.push('IN ' + i.type + ' ' + cut(i.name || i.id, 16) +
             (box ? (i.checked ? ' CHECKED' : ' off') : '') +
             (vis(i) ? '' : ' offscreen') +
             ' "' + cut(box ? lab : i.value, 30) + '"');
  });
  document.querySelectorAll('button, input[type=submit], a.btn').forEach((b) => {
    if (!vis(b)) return;
    out.push('BTN "' + cut(b.innerText || b.value, 38) + '"');
  });
  return out;
}"""


def _dump_controls(tab, when: str, *, limit: int = 44) -> None:
    """Print every control this page renders, one short line each.

    This is the lesson of runs 3 and 4 (2026-08-25). Both failed the same way:
    the code decided a control was there, walked on, and timed out clicking a
    different one -- and the log could only name the selector that missed,
    never what the page actually contains. Two rounds went on guessing at the
    markup from that. One read ends it.

    Lines are prefixed `PG|<nn>|` and deliberately SHORT. The mini's result
    cell holds ~470 characters, so this gets read back a slice at a time
    (`lucy logtail <log> 'PG|0'`, then `'PG|1'`, ...); long lines would cost a
    whole round trip each.
    """
    try:
        rows = tab.evaluate(_DUMP_JS)
    except Exception as e:                                  # noqa: BLE001
        print(f"PG|--| {when}: dump failed: {str(e).splitlines()[0][:70]}")
        return
    try:
        print(f"PG|--| {when} @ {tab.url[:64]}")
    except Exception:                                       # noqa: BLE001
        print(f"PG|--| {when}")
    for i, row in enumerate(rows[:limit]):
        print(f"PG|{i:02d}| {row[:72]}")
    if len(rows) > limit:
        print(f"PG|--| ...and {len(rows) - limit} more")


def _bundle_dropdown(tab, wanted: str, *, timeout: int = 20000):
    """Find the Select Bundle control and return (kind, locator), or (None, None).

    It has to BE that control. The previous version accepted the first visible
    `<select>` on the page, and that is precisely how run 4 (2026-08-25)
    reported the dropdown present and then timed out clicking a placeholder
    that was never there -- some other control on the form matched, the guard
    that should have said "Generate Bundle revealed nothing" stayed quiet, and
    the diagnostic it guards never printed.

    So a candidate only counts if it NAMES the bundle: the placeholder text, or
    `wanted` among its options. Anything else is not this dropdown, whatever
    shape it has.
    """
    waited, step = 0, 1000
    while waited < timeout:
        try:
            loc = tab.locator("text=-Select a Bundle-").first
            if loc.count() and loc.is_visible():
                return "text", loc
        except Exception:                                   # noqa: BLE001
            pass
        try:
            sels = tab.locator("select:visible")
            for i in range(sels.count()):
                sel = sels.nth(i)
                opts = " | ".join(
                    o.strip() for o in sel.locator("option").all_inner_texts())
                low = opts.lower()
                if "select a bundle" in low or wanted.lower() in low:
                    return "select", sel
        except Exception:                                   # noqa: BLE001
            pass
        try:
            boxes = tab.locator("[role='combobox']")
            for i in range(boxes.count()):
                box = boxes.nth(i)
                if "bundle" in (box.inner_text(timeout=2000) or "").lower():
                    return "combobox", box
        except Exception:                                   # noqa: BLE001
            pass
        tab.wait_for_timeout(step)
        waited += step
    return None, None


def _bundle_options(tab, kind: str, control) -> list:
    """Every real option the bundle control offers, placeholder removed."""
    if kind == "select":
        opts = [o.strip() for o in control.locator("option").all_inner_texts()]
    else:
        opts = [o.strip() for o in
                tab.locator("li[role='option'], .select2-results__option"
                            ).all_inner_texts()]
    return [o for o in opts if o and not o.lower().startswith("-select")]


def _pick_typeahead(tab, wanted: str, *, kind: str, control,
                    expect_single: bool, verbose: bool = True) -> None:
    """Choose the bundle, whichever shape the control turned out to be.

    Megan's Loom shows a typeahead (a text input inside an open list), so
    `select_option` would never touch it -- but the run has to survive being
    wrong about that, because being wrong about it is what cost run 4. If the
    control IS a real `<select>`, use select_option; otherwise click it open,
    type, and click the option.

    REFUSAL, either shape: under this bundle type the list holds exactly ONE
    real option. If it ever holds more, the campaign or the plan changed, and
    taking row one of a list that quietly grew is how somebody gets mailed the
    wrong contract. Stop instead.
    """
    if kind != "select":
        control.click(timeout=15000)
        tab.wait_for_timeout(600)

    real = _bundle_options(tab, kind, control)
    if verbose:
        print(f"    bundle list ({kind}): {real[:4]}")
    if expect_single and len(real) > 1:
        raise Refused(
            f"Select Bundle offers {len(real)} options ({real[:4]}), expected "
            f"only {wanted!r} — the campaign or the plan changed. Refusing "
            "rather than picking one.")
    if not wanted:
        # AN OFFICE MAY LEAVE THE BUNDLE BLANK, which office_config spells
        # "read it off the page (single option)" -- under a bundle type the
        # dropdown holds exactly one real option, so asking an owner to retype
        # a string the page can read is input this codebase does not do. The
        # refusal above has already proved there is only one, so taking it is
        # not a guess. Nothing is assumed when the list is empty.
        if len(real) != 1:
            raise Refused(
                f"Select Bundle holds {len(real)} options ({real[:4]}) and "
                "this office has no Bundle answer, so there is nothing to "
                "read off the page. Refusing rather than picking one.")
        wanted = real[0]
        if verbose:
            print(f"    bundle read off the page: {wanted!r}")
    if wanted not in real:
        raise Refused(f"Select Bundle has no {wanted!r} (saw {real[:4]})")

    if kind == "select":
        control.select_option(label=wanted)
        return
    # Not a bare input[type='search']: OwnerVille's sidebar "Search menu" box
    # (11/18) is one too and comes first in the page, so `.first` would type
    # the bundle name into the menu. The dropdown's own search field only.
    box = tab.locator(".select2-container--open input[type='search'], "
                      ".select2-search__field:visible, "
                      "[role='combobox'] input:visible").first
    if box.count():
        box.press_sequentially(wanted[:12], delay=40)
        tab.wait_for_timeout(600)
    tab.locator("li[role='option'], .select2-results__option").filter(
        has_text=wanted).first.click(timeout=10000)


def _required_fields_filled(tab) -> tuple:
    """(ok, empties). Every required input on the per-document form must carry
    a value before we submit.

    Megan: "I don't think anything is hand typed" — they pre-fill. But that is a
    belief about a form nobody has watched populate itself, and being wrong
    means a contract mailed with a blank employee name on it. One read turns a
    bet into a refusal.
    """
    empties = []
    fields = tab.locator("input[required]:visible, "
                         "input[aria-required='true']:visible")
    for i in range(fields.count()):
        f = fields.nth(i)
        if not (f.input_value(timeout=3000) or "").strip():
            empties.append(f.get_attribute("name") or f"field #{i + 1}")
    return (not empties), empties


def generate_bundle(tab, name: str, *, dry_run: bool = True,
                    verbose: bool = True, settings=None) -> str:
    """The reveal chain. Each step waits for the control the previous revealed.

    bundle type -> `Generate Bundle` -> Select Bundle -> commission boxes ->
    `Get Documents for Selected Bundle` -> verify -> `Generate Document`.

    Only that last click sends anything, and it cannot be undone.
    """
    # 0. On a dry run, say what this page HAS before touching it. The probe
    #    exists to read the page, and a selector timeout on its own never says
    #    what was actually rendered — two rounds were spent guessing that.
    if dry_run:
        _dump_controls(tab, "portal opened")

    # 1. Bundle Type. It is a RADIO, so click the input rather than the text —
    #    a text click lands on the label's text node and can leave the radio
    #    unset, which then makes step 2 look like the broken one.
    s = bundle_settings(settings)
    _choose_bundle_type(tab, s.bundle_type, verbose=verbose)

    # 2. Reveals the bundle dropdown — it does NOT generate anything.
    _click_any(tab, "Generate Bundle", page=tab)
    kind, control = _bundle_dropdown(tab, s.bundle, timeout=20000)
    if control is None:
        _dump_controls(tab, "after Generate Bundle")
        raise Refused(
            f"{name}: 'Generate Bundle' revealed no bundle dropdown. Either the "
            f"bundle type {s.bundle_type!r} never got selected (the line "
            "above says whether its radio is CHECKED), or the dropdown renders "
            "differently than expected — the PG| lines list every control that "
            "IS on the page.")

    # 3. Reveals the commission checkboxes.
    _pick_typeahead(tab, s.bundle, kind=kind, control=control,
                    expect_single=config.BUNDLE_EXPECT_SINGLE_OPTION,
                    verbose=verbose)

    # 4. Tick ours, leave the others strictly alone. ONLY CLICK AN UNTICKED
    #    BOX (2026-11-30): a click toggles, so a box the page already ticked
    #    would be UN-ticked and the bundle would go without its commission
    #    grid. Then prove each one we want reads ticked.
    for label in s.commission:
        box = tab.locator("label", has_text=label).first
        box.wait_for(state="visible", timeout=20000)
        if _commission_ticked(tab, box) is not True:
            box.click(timeout=10000)
        if _commission_ticked(tab, box) is False:
            raise Refused(f"{name}: the {label!r} commission box would not "
                          f"tick — not sending a bundle without it")

    # 5. Opens the long per-document form. Still not the submit.
    _click_any(tab, "Get Documents for Selected Bundle", page=tab)
    tab.wait_for_load_state("networkidle", timeout=60000)
    if dry_run:
        _dump_controls(tab, "document form")

    # 6. Refuse rather than submit a half-filled contract.
    ok, empties = _required_fields_filled(tab)
    if not ok:
        raise Refused(f"{name}: {len(empties)} required field(s) empty on the "
                      f"document form ({empties[:3]}) — not submitting")

    if dry_run:
        if verbose:
            print(f"  {name}: form ready, required fields filled — STOPPING "
                  "(dry run)")
        return "dry"

    # 7. The only irreversible step in the whole run.
    btn = tab.get_by_role("button", name="Generate Document", exact=False).first
    btn.scroll_into_view_if_needed(timeout=10000)
    btn.click(timeout=20000)
    tab.wait_for_load_state("networkidle", timeout=90000)
    return "generated"


def _commission_ticked(tab, label_loc):
    """True/False for the checkbox a commission label belongs to; None when it
    cannot be read (then the old one-click behaviour stands)."""
    try:
        for_id = label_loc.get_attribute("for", timeout=3000)
        box = (tab.locator(f"input[id='{for_id}']").first if for_id
               else label_loc.locator("input[type='checkbox']").first)
        if not box.count():
            return None
        return bool(box.is_checked(timeout=3000))
    except Exception:                                       # noqa: BLE001
        return None


def confirm_generated(tab, name: str) -> bool:
    """Banner: "Successfully Added Document(s) for <Name>". OwnerVille emails
    the bundle from here — generating IS the send, there is no separate step."""
    try:
        tab.get_by_text("Successfully Added Document", exact=False).first \
           .wait_for(state="visible", timeout=30000)
        return True
    except Exception:
        return False


def why_not_generated(tab, name: str) -> str:
    """What the portal is showing when the success banner never came.

    Jalissa Lopez, 2026-09-21: "no success banner" twice, forty minutes apart,
    and the log could not say why -- it records every click and nothing the
    page said back. So read the page's own objections (alerts, error text,
    required-field messages) and keep a screenshot, and put both where the
    refusal will carry them. Best-effort: never raises.
    """
    import datetime as _dt
    import os
    bits = []
    try:
        texts = tab.locator(
            "[role='alert']:visible, .alert:visible, .error:visible, "
            ".text-danger:visible, .invalid-feedback:visible, "
            ".swal2-popup:visible, .toast:visible, .modal.show"
        ).all_inner_texts()
        bits = [" ".join(t.split())[:160] for t in texts if t.strip()][:4]
    except Exception:                                   # noqa: BLE001
        pass
    shot = ""
    try:
        os.makedirs("output/logs/digi-docs-shots", exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        shot = (f"output/logs/digi-docs-shots/{slug}-"
                f"{_dt.datetime.now():%Y%m%d-%H%M%S}.png")
        tab.screenshot(path=shot, full_page=True, timeout=15000)
    except Exception:                                   # noqa: BLE001
        shot = ""
    said = "; ".join(bits) if bits else "no error text on the page"
    # The screenshot path goes in the log, NOT the returned line: the line
    # becomes the alert, alerts are de-duplicated by their text, and a
    # timestamped path would re-post the same failure on every tick.
    if shot:
        print(f"  (screenshot of {name}'s portal: {shot})")
    return f"the page said: {said}"


def tick_attestations(page, modal, *, dry_run: bool = True,
                      verbose: bool = True) -> list:
    """BACKGROUND CHECK (1 box), DRUG TEST (2), SERVICE -> RES-ATT, Save Changes.

    Returns the labels actually ticked, and the caller logs them per rep. That
    log is the point: the second drug-test box states the company HAS REVIEWED
    the drug screen and confirmed it passes — an assertion to AT&T, not a status
    flag. Megan's call (2026-08-25) is to tick it, so we do what the hand
    process does; recording which reps we asserted it for is what keeps it
    auditable rather than invisible.
    """
    ticked, missed = [], []
    for section, labels in ((config.DOCS_ROW.replace("ONBOARDING DOCUMENTS",
                                                     "BACKGROUND CHECK"),
                             config.BG_CHECK_TICK),
                            ("DRUG TEST", config.DRUG_TEST_TICK)):
        try:
            _expand(modal, section, page, reveals=labels[0][:28])
        except Exception as e:                          # noqa: BLE001
            # A section that will not open costs ITS boxes, not the others'.
            missed.extend(f"{frag} ({section} did not open: "
                          f"{type(e).__name__})" for frag in labels)
            continue
        for frag in labels:
            (ticked if _tick_one(modal, frag, dry_run=dry_run)
             else missed).append(frag)

    try:
        _expand(modal, "SERVICE", page, reveals=config.SERVICE_RADIO)
        ok = _tick_one(modal, config.SERVICE_RADIO, dry_run=dry_run,
                       exact=True)
    except Exception as e:                              # noqa: BLE001
        ok = False
        missed.append(f"{config.SERVICE_RADIO} (SERVICE did not open: "
                      f"{type(e).__name__})")
    else:
        (ticked if ok else missed).append(config.SERVICE_RADIO)

    # SAVE WHATEVER GOT TICKED. This used to sit inside the SERVICE branch, so
    # ANY earlier box raising meant Save Changes was never clicked and NOTHING
    # persisted — the whole nine-box path thrown away over one 10s timeout.
    # That is how Lilia Olvera Lopez ended up with a bundle sent and zero boxes
    # ticked (2026-09-07). Three of four saved is three an admin does not have
    # to do by hand.
    if not dry_run and ticked:
        try:
            _click_any(modal, "Save Changes", page=page)
            page.wait_for_load_state("networkidle")
        except Exception as e:                          # noqa: BLE001
            # Nothing persisted, so nothing was ticked as far as anyone can see.
            raise AttestationIncomplete(
                f"Save Changes failed ({type(e).__name__}): nothing was saved",
                ticked=[], missed=ticked + missed)

    if verbose:
        print(f"  attestations {'WOULD be' if dry_run else ''} ticked: "
              f"{len(ticked)}"
              + (f" · MISSED {len(missed)}: {', '.join(missed)}" if missed
                 else ""))
    if missed:
        raise AttestationIncomplete(
            f"{len(missed)} of {len(ticked) + len(missed)} boxes not ticked: "
            f"{', '.join(missed)}", ticked=ticked, missed=missed)
    return ticked


def _tick_one(modal, frag: str, *, dry_run: bool, exact: bool = False) -> bool:
    """Tick ONE box, and do not give up on the first timeout.

    A plain click(timeout=10000) is a strict actionability wait — visible,
    stable, hit-testable — and OwnerVille's modal fails it transiently while a
    section it just expanded is still settling, or when the box has been
    revealed below the fold. Both are recoverable, and neither is a reason to
    leave a compliance box unticked: scroll it into view, then fall back to a
    forced click that skips the hit-test. Returns False rather than raising, so
    one stubborn box costs itself and not the other three."""
    try:
        # EXACT, where a fragment would match more than one control. SERVICE
        # offers "RES-ATT" and "RES-ATT-OOF", and a contains-match hits BOTH:
        # `.first` picks the right one only because RES-ATT happens to come
        # first in the DOM today. The day OwnerVille reorders those two radios,
        # every new start would quietly be marked out-of-footprint, and nothing
        # would say so. The compliance boxes keep the fragment match on purpose
        # -- their sentences are long and name the company twice.
        box = (modal.get_by_text(frag, exact=True).first if exact
               else modal.locator("label", has_text=frag).first)
        box.wait_for(state="visible", timeout=15000)
        if dry_run:
            return True
        for attempt in ("normal", "scrolled", "forced"):
            try:
                if attempt == "scrolled":
                    box.scroll_into_view_if_needed(timeout=5000)
                box.click(timeout=10000, force=(attempt == "forced"))
                return True
            except Exception:                           # noqa: BLE001
                continue
        return False
    except Exception:                                   # noqa: BLE001
        return False


# --- CAMPAIGN MOVES (Megan 2026-12-14) ---------------------------------------
# Scripted from the by-hand fixes of 12/7 (Johnny Mendoza) and 12/14 (Alisia
# Caldwell, Ingrid Mills). Each step reads OwnerVille back before it reports
# success, and each refuses rather than guesses when the page is not what it
# expects. See config.ALL_DOCS_P / ACTIVATE_P and run._move_pass.

def _v2(page, p: int, extra: str = "") -> None:
    from automations.b2b_dispositions.capture import capture_rqst
    rqst = capture_rqst(page)
    page.goto(f"https://v2.ownerville.com/index.cfm?p={p}&rqst={rqst}{extra}",
              wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                                       # noqa: BLE001
        pass


def _all_docs_rows(page, name: str) -> list:
    """[{id, row}] for every bundle All Docs lists under this exact name. The
    action <select> ids repeat in hidden responsive rows, so one per id."""
    first, _, last = name.strip().partition(" ")
    _v2(page, config.ALL_DOCS_P)
    page.wait_for_selector("#srchFirstName", timeout=60000)
    page.fill("#srchFirstName", first)
    page.fill("#srchLastName", last.strip())
    page.keyboard.press("Enter")
    # Server-side search: wait for the table to answer, not a fixed sleep.
    want = " ".join(name.lower().split())
    for _ in range(30):
        page.wait_for_timeout(1000)
        txt = (page.evaluate("() => document.body.innerText") or "").lower()
        if want in " ".join(txt.split()) or "no data available" in txt:
            break
    rows = page.evaluate("""() => [...document.querySelectorAll('select[id^=bundle_id_]')].map(s=>({
        id: s.id, row: ((s.closest('tr')||s.parentElement).innerText||'').replace(/\\s+/g,' '),
        grid: [...s.options].some(o=>o.value==='generatecommission')}))""")
    out = {}
    for r in rows:
        if want in " ".join(r["row"].lower().split()):
            out.setdefault(r["id"], r)
    return list(out.values())


def commission_grids(page, name: str) -> list:
    """The bundle names OwnerVille holds for this person (All Docs)."""
    names = set(config.COMMISSION_GRID.values()) | {config.BUNDLE}
    return sorted({n for r in _all_docs_rows(page, name) for n in names
                   if n in r["row"]})


def add_commission_grid(page, name: str, grid: str, *,
                        dry_run: bool = True) -> str:
    """Add `grid` to this person's General 1 bundle: All Docs -> the General 1
    row -> Action -> Generate Commission Grids -> tick `grid` ONLY -> Generate
    Bundle -> the prefilled form -> Generate Document. That last click emails
    them the documents. Returns "already" | "dry" | "added"."""
    rows = _all_docs_rows(page, name)
    if any(grid in r["row"] for r in rows):
        return "already"
    gen = [r for r in rows if config.BUNDLE in r["row"] and r["grid"]]
    if len(gen) != 1:
        raise Refused(f"{name}: {len(gen)} '{config.BUNDLE}' bundles to add "
                      f"the {grid} to in All Docs — needs a person")
    page.locator("#" + gen[0]["id"]).first.select_option("generatecommission")
    page.wait_for_timeout(5000)
    boxes = page.evaluate("""() => [...document.querySelectorAll('input[name=commbnldscheck]')].filter(x=>x.offsetParent).map(x=>{
        const l=document.querySelector('label[for="'+x.id+'"]'); let t=''; let n=x.nextSibling;
        while(n && t.trim().length<5){ t+=n.textContent||''; n=n.nextSibling; }
        return {id:x.id, text:(l?l.innerText:t).trim()}; })""")
    modal = page.evaluate("""() => { const m=[...document.querySelectorAll('.modal')].find(x=>x.classList.contains('in'));
        return m ? m.innerText : ''; }""") or ""
    if " ".join(name.lower().split()) not in " ".join(modal.lower().split()):
        raise Refused(f"{name}: the Generate Commission Grids window does not "
                      f"name them — not generating")
    hit = [b for b in boxes if grid in b["text"]]
    if len(hit) != 1:
        raise Refused(f"{name}: no single '{grid}' choice in Generate "
                      f"Commission Grids ({[b['text'] for b in boxes]})")
    if dry_run:
        return "dry"
    page.check(f"input[name=commbnldscheck][id='{hit[0]['id']}']")
    ticked = page.evaluate("() => [...document.querySelectorAll('input[name=commbnldscheck]')].filter(x=>x.checked).map(x=>x.id)")
    if ticked != [hit[0]["id"]]:
        raise Refused(f"{name}: more than the {grid} got ticked — not generating")
    n = page.evaluate("""() => { const m=[...document.querySelectorAll('.modal')].find(x=>x.classList.contains('in'));
        const b=[...(m||document).querySelectorAll('button,a,input[type=submit],input[type=button]')].filter(x=>x.offsetParent && /generate bundle/i.test(x.innerText||x.value||''));
        if (b.length===1) b[0].click(); return b.length; }""")
    if n != 1:
        raise Refused(f"{name}: {n} 'Generate Bundle' buttons — not generating")
    page.wait_for_timeout(10000)
    empty = page.evaluate("""() => [...document.querySelectorAll('input[required],select[required],textarea[required]')].filter(x=>x.offsetParent && !x.value).map(x=>x.name||x.id)""")
    if empty:
        raise Refused(f"{name}: the {grid} form has empty required fields "
                      f"({', '.join(empty[:4])}) — not generating")
    n = page.evaluate("""() => { const b=[...document.querySelectorAll('button,a,input[type=submit],input[type=button]')].filter(x=>x.offsetParent && /^\\s*generate document\\s*$/i.test(x.innerText||x.value||''));
        if (b.length===1) b[0].click(); return b.length; }""")
    if n != 1:
        raise Refused(f"{name}: {n} 'Generate Document' buttons — not generating")
    page.wait_for_timeout(12000)
    if not any(grid in r["row"] for r in _all_docs_rows(page, name)):
        raise Refused(f"{name}: clicked Generate Document but All Docs does "
                      f"not list the {grid} — check OwnerVille")
    return "added"


def _activate_button(page, name: str, bid: str):
    """The 'Active' button for this person on Activate Sales Rep (p=204) for
    campaign `bid`, or None when they are not active there."""
    _v2(page, config.ACTIVATE_P, f"&bid={bid}&showViewRange=0")
    page.wait_for_selector("#table-activate-status", timeout=60000)
    box = page.locator("#table-activate-status_filter input").first
    box.fill(name.strip().split()[-1])
    page.wait_for_timeout(6000)
    sel = (f"#table-activate-status button.ownerRepActivateAdjust"
           f"[data-bid='{bid}']")
    want = " ".join(name.lower().split())
    for i in range(page.locator(sel).count()):
        b = page.locator(sel).nth(i)
        if " ".join((b.get_attribute("data-name") or "").lower().split()) != want:
            continue
        cls = b.get_attribute("class") or ""
        return b if "btn-success" in cls else None
    return None


def _box_checked(modal, frag: str, *, exact: bool = False):
    """True/False for the input a Set Status label belongs to (label[for]),
    None when it cannot be read. Read on 2026-12-14 off Alisia Caldwell's
    profile: elite_background_check_chk1, att_drug_test_chk1/2 and the
    RES-ATT radio all hang off their label's `for`."""
    try:
        lab = (modal.get_by_text(frag, exact=True).first if exact
               else modal.locator("label", has_text=frag).first)
        lab.wait_for(state="visible", timeout=15000)
        return lab.evaluate("""(l) => { const i = l.htmlFor ?
            document.getElementById(l.htmlFor) : l.querySelector('input');
            return i ? !!i.checked : null; }""")
    except Exception:                                       # noqa: BLE001
        return None


def tick_missing_attestations(page, modal, *, dry_run: bool = True) -> dict:
    """The AT&T boxes for a CAMPAIGN MOVE, where somebody may already have
    ticked some by hand. tick_attestations clicks every label, and a click on
    a ticked checkbox UN-ticks it -- so here each box is read first and only
    an empty one is clicked. A box that cannot be read is not clicked (it is
    listed). Returns {"ticked": [...], "already": [...], "unread": [...]}."""
    out = {"ticked": [], "already": [], "unread": []}
    plan = ((config.DOCS_ROW.replace("ONBOARDING DOCUMENTS",
                                     "BACKGROUND CHECK"),
             config.BG_CHECK_TICK, False),
            ("DRUG TEST", config.DRUG_TEST_TICK, False),
            ("SERVICE", (config.SERVICE_RADIO,), True))
    for section, labels, exact in plan:
        try:
            _expand(modal, section, page, reveals=labels[0][:28])
        except Exception:                                   # noqa: BLE001
            out["unread"].extend(labels)
            continue
        for frag in labels:
            state = _box_checked(modal, frag, exact=exact)
            if state is True:
                out["already"].append(frag)
            elif state is None:
                out["unread"].append(frag)
            elif _tick_one(modal, frag, dry_run=dry_run, exact=exact):
                out["ticked"].append(frag)
            else:
                out["unread"].append(frag)
    if out["ticked"] and not dry_run:
        _click_any(modal, "Save Changes", page=page)
        page.wait_for_load_state("networkidle")
    if out["unread"]:
        raise AttestationIncomplete(
            f"{len(out['unread'])} AT&T box(es) not ticked: "
            f"{', '.join(out['unread'])}", ticked=out["ticked"],
            missed=out["unread"])
    return out


def campaign_active(page, name: str, bid: str) -> bool:
    return _activate_button(page, name, bid) is not None


def deactivate_campaign(page, name: str, bid: str, *,
                        dry_run: bool = True) -> str:
    """Take this person off ONE campaign: Activate Sales Rep (p=204) -> their
    green Active button -> "DEACTIVATE this Sales Rep?" -> Yes. Only that
    campaign's roadmap goes inactive; the login and the other campaign stay.
    Returns "not_on" | "dry" | "off"."""
    b = _activate_button(page, name, bid)
    if b is None:
        return "not_on"
    if dry_run:
        return "dry"
    b.click()
    page.wait_for_timeout(2500)
    clicked = page.evaluate("""(w) => {
        const vis = x => x.offsetParent || getComputedStyle(x).position === 'fixed';
        const dlg = [...document.querySelectorAll('.modal, .bootbox, .swal2-popup, .sweet-alert, [role=dialog]')]
            .filter(x => vis(x) && /deactivate/i.test(x.innerText||''));
        if (dlg.length !== 1) return 'dialogs:' + dlg.length;
        const yes = [...dlg[0].querySelectorAll('button,a,input[type=button],input[type=submit]')]
            .filter(x => /^\\s*(yes|confirm|ok)\\b/i.test(x.innerText||x.value||''));
        if (yes.length !== 1) return 'yes:' + yes.length;
        yes[0].click(); return 'ok'; }""", name)
    if clicked != "ok":
        raise Refused(f"{name}: the 'DEACTIVATE this Sales Rep?' box was not "
                      f"what we expected ({clicked}) — still on that campaign")
    page.wait_for_timeout(4000)
    if campaign_active(page, name, bid):
        raise Refused(f"{name}: clicked Yes but they still show Active on "
                      f"that campaign — check Activate Sales Rep")
    return "off"
