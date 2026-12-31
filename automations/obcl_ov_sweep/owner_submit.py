"""Owner-submit a ready new start in OwnerVille (Megan 2026-09-22).

The click path, as Megan gave it:
    Onboard > View Progress > search name > Edit (Set Status form) >
    OWNER SUBMIT section (only available once every other section is
    completed) > tick "I confirm that this statement is accurate and true.
    Submit for Badging." > Save Changes > re-search the name and CONFIRM the
    step reads "Review in Progress" > only then tick Owner Submit on the OBCL.

THIS IS AN ATTESTATION TO THE CAMPAIGN, and there is no unsubmit: the box
states Alphalete "has reviewed a criminal history background check for this
individual and confirmed that it passes". So:
  * every other Set Status section must read COMPLETED first (Badge and SARA
    Plus come after the submit and are not required) — BACKGROUND CHECK above
    all;
  * a box that is ALREADY ticked is never clicked (clicking the label toggles
    it, which would un-submit);
  * success is only what the page says afterwards — "REVIEW IN PROGRESS" on a
    fresh re-open — never the click itself.
"""
from __future__ import annotations

import re

from automations.digi_docs import ownerville as ov

CONFIRM_TEXT = "I confirm that this statement is accurate and true"
# What OwnerVille shows TODAY in that section: a checkbox labelled "Submit",
# with the old sentence gone (2026-11-16). Matched EXACTLY -- see _confirm_box.
SUBMIT_LABEL = "Submit"
# The one required section a machine may finish by itself -- see
# _complete_service. Everything else that is not COMPLETED needs a person.
SERVICE_SECTION = "SERVICE"
SUBMITTED_STATES = ("REVIEW IN PROGRESS", "APPROVED", "COMPLETED")
# The sections that must read COMPLETED before a submit. An EXPLICIT list, not
# "everything except a few": an unsubmitted person's Owner Submit row carries
# the words "NOT SUBMITTED", which the old "every other line is a section" rule
# read as a section named NOT SUBMITTED and refused on (Marqoun Holland,
# 2026-09-22 — he was fully complete). SUPPLEMENT is left out for the same
# reason it is left out of the readiness check: not everyone gets one.
REQUIRED = ("LOGIN CREATED", "ONBOARDING DOCUMENTS", "BACKGROUND CHECK",
            "DRUG TEST", "FTC DIRECTV COMPLIANCE TRAINING",
            "AT&T PROTECTIVE ADVANTAGE COURSE", "AT&T BROADBAND FACTS",
            "AT&T PROTECTING CPNI", "AT&T COMPLIANCE",
            "2024 CONSENT DECREE MANUAL", "UPLOAD DOCUMENTS",
            "AT&T UID REQUEST", "SERVICE")
OTHER_SECTIONS = ("OWNER SUBMIT", "BADGE", "SARA PLUS", "SUPPLEMENT")
# CHARTER (Spectrum) HAS ITS OWN CHECKLIST (Megan 2026-11-30: "we need to make
# sure you can owner submit the charter people"). Read off the Charter
# Communications D2D - SCI Set Status modal that night -- see
# resources/charter-onboarding-map.md. Badge comes AFTER the submit, exactly as
# on AT&T, and none of AT&T's sections (Login Created, Drug Test, the six
# courses, UID, Service) exist there.
CHARTER_REQUIRED = ("4B COMPLIANCE", "BACKGROUND CHECK", "UPLOAD DOCUMENTS",
                    "PHONE VERIFY", "EMAIL VERIFY", "CHARTER COMMUNICATIONS",
                    "DATA SECURITY AND INTEGRITY TRAINING")
_KNOWN_SECTIONS = tuple(dict.fromkeys(REQUIRED + CHARTER_REQUIRED
                                      + OTHER_SECTIONS))
# "NOT SUBMITTED" is Owner Submit's own wording for "nobody has submitted yet".
STATES = ("COMPLETED", "REQUIRED ACTION", "PENDING", "REVIEW IN PROGRESS",
          "OPTIONAL", "APPROVED", "DENIED", "REJECTED", "IN PROGRESS",
          "NOT STARTED", "NOT SUBMITTED", "CORRECTABLE")
# SENT BACK BY THE CAMPAIGN. Charter shows "Correctable" (Donnell Allen
# 2026-12-02: "Resubmit Note: Please provide proof of SSN.") where it used to
# show "Rejected"; the box below it reads "Resubmit". None of these is ever
# pressed again by code -- a person fixes what the note asks, then resubmits.
SENT_BACK_STATES = ("REJECTED", "DENIED", "CORRECTABLE")
# In a refusal's detail: what follows is the campaign's own reason. It is how
# sent_back_ask tells a rejection (recruiting's) from a breakdown (ours).
SENT_BACK_MARK = "sent back, reason: "


def _section(line: str):
    """The known section this line names, or None. Prefix match so the dash in
    "AT&T COMPLIANCE – 2023" and the "/SPI" tail can't miss."""
    up = " ".join((line or "").upper().split())
    for known in _KNOWN_SECTIONS:
        if up.startswith(known):
            return known
    return None


def section_states(modal, states: tuple = STATES) -> dict:
    """{SECTION: STATE} off the Set Status modal's own text. A section is its
    label line; the next state word belongs to it. Lines that are neither
    (headings, the attestation paragraph, "Review is in progress.") are
    ignored, which is what keeps "NOT SUBMITTED" from becoming a section.

    `states` is the vocabulary of words that count as a state, and it defaults
    to this module's own. A caller reading a DIFFERENT section can widen it --
    uid_request does, because the UID row has wording of its own -- without
    changing what Owner Submit recognises. That matters: this press has been
    live since 22 September, and a word added to the shared vocabulary would
    change which sections `blockers` thinks it has seen.
    """
    out, current = {}, None
    for ln in (modal.inner_text() or "").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        sec = _section(ln)
        if sec:
            current = sec
            continue
        up = " ".join(ln.upper().split())
        if up in states and current and current not in out:
            out[current] = up
    return out


def section_words(modal, section: str = "OWNER SUBMIT") -> str:
    """Everything the modal prints under one section heading, on one line.

    For the refusal message only -- nothing is ever decided on it. A state
    word this module does not know reads as NO state, and the old message
    ("no confirm box") hid the one thing needed to teach it the word."""
    out, inside = [], False
    try:
        lines = (modal.inner_text() or "").splitlines()
    except Exception:                                       # noqa: BLE001
        return ""
    for ln in lines:
        ln = " ".join(ln.split())
        if not ln:
            continue
        sec = _section(ln)
        if sec:
            if inside:
                break
            inside = sec == section
            continue
        if inside:
            out.append(ln)
    return " / ".join(out)[:80]


def blockers(states: dict, required: tuple = REQUIRED) -> list:
    """Required sections that don't read COMPLETED — including any the modal
    never showed, which is not the same as done. `required` is the campaign's
    own list: AT&T's by default, CHARTER_REQUIRED for a Spectrum rep."""
    out = []
    for sec in required:
        got = states.get(sec)
        if got != "COMPLETED":
            out.append(f"{sec}={got or 'not shown'}")
    return out


def _confirm_box(modal):
    """The confirm checkbox INPUT in the Owner Submit section, or None.

    TWO WORDINGS, because OwnerVille changed this one under us (2026-11-16).
    It used to be a label carrying a whole sentence -- "I confirm that this
    statement is accurate and true" -- and is now a plain checkbox labelled
    "Submit". Nothing announced the change; what it looked like from here was
    "no confirm box in Owner Submit" on Sergio Bouquett and then Patricia
    Yanez, while the day's post read "0 New Lucy Owner Submitted" both times.
    It was never about those two people: Lucy could not submit ANYBODY.

    The old sentence is still tried FIRST and kept, not replaced. It costs one
    lookup, and if some office or campaign still renders the old attestation
    this keeps working there rather than trading one broken wording for
    another.

    "SUBMIT" IS MATCHED EXACTLY, and that matters more than it looks. The
    modal's own section heading is "OWNER SUBMIT" and its footer button is
    "Save Changes"; a loose contains-match would find the heading, which is
    always present whether the section is open or shut, and the run would
    believe it had found an attestation it had not. `exact=True` matches the
    label's own text and neither of those.
    """
    # COUNTED, NOT WAITED ON. The old sentence is gone from every rep's modal
    # now, so a wait here is four seconds burnt per person before the real
    # lookup -- two minutes across a thirty-rep sweep, spent proving a negative.
    lab = None
    try:
        old_lab = modal.locator("label", has_text=CONFIRM_TEXT).first
        if old_lab.count():
            lab = old_lab
    except Exception:                                       # noqa: BLE001
        lab = None
    if lab is None:
        try:
            lab = modal.get_by_text(SUBMIT_LABEL, exact=True).first
            lab.wait_for(state="attached", timeout=4000)
        except Exception:                                   # noqa: BLE001
            return None, None
    box = lab.locator("input[type='checkbox']").first
    if not box.count():
        fid = lab.get_attribute("for") or ""
        box = modal.locator(f"input[type='checkbox'][id='{fid}']").first \
            if fid else modal.locator("input[type='checkbox']").filter(
                has=lab).first
    if not box.count():
        # The new control puts the input BESIDE its text rather than wrapping
        # it, so walk out one level and look there. Scoped to the label's own
        # parent, never the whole modal: other sections carry checkboxes too,
        # and this one is an attestation that cannot be undone.
        try:
            box = lab.locator("xpath=..").locator(
                "input[type='checkbox']").first
        except Exception:                                   # noqa: BLE001
            box = None
    return lab, (box if (box is not None and box.count()) else None)


def _complete_service(page, modal, name: str, *, campaign: str = ""):
    """Pick the office's service and SAVE, then re-read the modal's states.

    Megan, 2026-11-16: *"res service isn't being checked - we built it where
    Lucy is supposed to check it and save."* It IS built -- `tick_attestations`
    does it -- but only on the digi docs SEND path. A rep whose bundle went out
    before that existed, or whose send died after the bundle was created, keeps
    SERVICE on REQUIRED ACTION forever, and this sweep could only ever refuse
    them. Refusing is right when something needs a person; SERVICE needs
    nobody, so the sweep does it and carries on.

    IT IS NOT AN ATTESTATION. It is which service the rep sells, and the
    office's answer is the same every time -- unlike the drug-screen boxes,
    which assert something about a person and stay on the send path where they
    are logged per rep.

    Returns the states as they read AFTER the save, from a fresh open: the
    click is not the evidence, the page is. On any failure it returns None and
    the caller refuses exactly as it did before.
    """
    try:
        ov._expand(modal, SERVICE_SECTION, page, reveals=ov.config.SERVICE_RADIO,
                   verbose=False)
        # EXACT: the section offers RES-ATT and RES-ATT-OOF, and a fragment
        # matches both.
        if not ov._tick_one(modal, ov.config.SERVICE_RADIO, dry_run=False,
                            exact=True):
            return None
        ov._click_any(modal, "Save Changes", page=page)
        page.wait_for_timeout(3000)
    except Exception:                                       # noqa: BLE001
        return None
    try:
        modal2, _ = ov.open_set_status(page, name, verbose=False,
                                       campaign=campaign)
    except Exception:                                       # noqa: BLE001
        return None
    return section_states(modal2), modal2


def _shown(loc) -> bool:
    try:
        return bool(loc is not None and loc.is_visible())
    except Exception:                                       # noqa: BLE001
        return False


def _section_toggle(modal):
    """The OWNER SUBMIT heading link -- the one thing that opens the section.

    OwnerVille's sections are a Bootstrap accordion: each heading is an
    `<a data-toggle="collapse">`, and opening one closes the others. The link
    is preferred; the innermost visible row is the fallback (what `_expand`
    clicks first)."""
    import re
    try:
        a = modal.locator("a[data-toggle='collapse']").filter(
            has_text=re.compile(r"owner\s+submit", re.I)).first
        if a.count() and _shown(a):
            return a
    except Exception:                                       # noqa: BLE001
        pass
    for row in ov._status_rows(modal, "OWNER SUBMIT"):
        if _shown(row):
            return row
    return None


def _open_owner_submit(modal, page) -> tuple:
    """(label, box, on_screen) for the confirm control, opening its section.

    NOT `ov._expand`. `_expand` proves a section opened by waiting for a text
    marker, and the marker for this section was the old attestation sentence,
    which OwnerVille deleted (2026-11-16). With no marker to find, `_expand`
    runs every fallback it has: the chevron (which shuts the section it had
    just opened), then `_force_expand`, which JS-clicks the buttons of the rows
    around it -- out to the modal itself, where the buttons are the X, Save
    Changes and Close. That is what happened to Emmanuel Holley (2026-11-17
    18:06): the form was CLOSED under the run, the box was ticked inside a
    closed form, and "Save Changes" was no longer on screen to press, so the
    run said "Save Changes failed" and he went to a person by hand.

    Here the proof is the control itself: the label on screen. One click on
    the heading opens a shut section; a second click undoes a first that shut
    an open one. Nothing else is ever clicked."""
    lab, box = _confirm_box(modal)
    if _shown(lab):
        return lab, box, True
    for _ in range(2):
        toggle = _section_toggle(modal)
        if toggle is None:
            break
        try:
            toggle.click(timeout=6000)
        except Exception:                                   # noqa: BLE001
            pass
        lab, box = _confirm_box(modal)
        try:
            if lab is not None:
                lab.wait_for(state="visible", timeout=5000)
        except Exception:                                   # noqa: BLE001
            pass
        if _shown(lab):
            return lab, box, True
    return lab, box, False


def _checked(box) -> bool:
    try:
        return bool(box is not None and box.is_checked())
    except Exception:                                       # noqa: BLE001
        return False


def _tick(lab, box) -> bool:
    """Tick the confirm box; True once the INPUT reads checked.

    Every attempt used to click the input itself. On a styled checkbox the
    real input is hidden behind its label, so all three clicks missed and the
    visible label was never tried (Emilee Bennett, 2026-11-17). Now: the
    label first, then the input, then a forced click, then a DOM click — and
    the box is re-read after EACH one, so a second click never runs on a box
    that's already ticked (a second click would un-tick it)."""
    if box is None:                         # nothing to read back: one click
        try:
            lab.scroll_into_view_if_needed(timeout=5000)
            lab.click(timeout=10000)
            return True
        except Exception:                                   # noqa: BLE001
            return False
    attempts = (
        lambda: lab.click(timeout=10000),
        lambda: box.click(timeout=10000),
        lambda: box.click(timeout=10000, force=True),
        lambda: box.evaluate("el => el.click()"),
    )
    for go in attempts:
        try:
            lab.scroll_into_view_if_needed(timeout=5000)
        except Exception:                                   # noqa: BLE001
            pass
        try:
            go()
        except Exception:                                   # noqa: BLE001
            pass
        try:
            box.page.wait_for_timeout(400)
        except Exception:                                   # noqa: BLE001
            pass
        if _checked(box):
            return True
    return False


def resubmit_note(text: str) -> str:
    """Charter's own words after "Resubmit Note:" in the Set Status modal's
    text, up to the next section ("Badge", "Notes", "Save Changes")."""
    t = " ".join((text or "").split())
    m = re.search(r"Resubmit Note:\s*(.*?)(?:\s+(?:Badge|Notes|Save Changes|Close)\b|$)",
                  t, re.I)
    return (m.group(1).strip() if m else "")[:300]


def rejection_reason(modal):
    """Why Owner Submit was sent back; "" when no reason is given; None when
    the section offers no "Resubmit".

    AT&T's wording (Myrathal Hernandez, 2026-12-31): the section reads "Action
    Required" with a "Resubmit" box, "Reason: Other" and "Note: *Rep photo must
    be ...". text_content, because the section may be shut by now. Only words
    for a refusal come from here -- nothing is ever pressed on it."""
    m = None
    for read in ("text_content", "inner_text"):
        try:
            t = " ".join((getattr(modal, read)() or "").split())
        except Exception:                                   # noqa: BLE001
            continue
        at = t.lower().rfind("owner submit")
        m = re.search(r"Resubmit(.*?)(?:Badge|Notes|Save Changes|$)",
                      t[at:] if at >= 0 else "")
        if m:
            break
    if not m:
        return None
    said = m.group(1)
    note = re.search(r"Note:\s*(.*)", said)
    why = re.search(r"Reason:\s*(.*?)\s*(?:Note:|$)", said)
    note = note.group(1).strip(" *") if note else ""
    why = why.group(1).strip(" *") if why else ""
    if why.lower() == "other":
        why = ""
    return " - ".join(x for x in (why, note) if x)[:400]


# {name asked for: file} -- the photo OwnerVille holds for a rep whose rejection
# is about the photo, for sent_back_ask to show (Megan 2026-12-31).
SENT_BACK_PHOTOS: dict = {}
PHOTO_WORDS = re.compile(r"photo|headshot|picture|headwear", re.I)
_PHOTO_JS = """async (href) => {
  const r = await fetch(href, {credentials: 'include'});
  if (!r.ok) return '';
  const b = new Uint8Array(await r.arrayBuffer());
  let s = '';
  for (let i = 0; i < b.length; i += 32768)
    s += String.fromCharCode(...b.subarray(i, i + 32768));
  return btoa(s);
}"""


def _keep_photo(page, modal, name: str, why: str) -> None:
    """Save the photo on this rep's own Set Status window, read-only. The one
    OwnerVille HOLDS, never our archive: that is what was rejected. Never
    raises -- the rejection goes out without a picture if this can't."""
    SENT_BACK_PHOTOS.pop(name, None)
    if not PHOTO_WORDS.search(why or ""):
        return
    try:
        import base64
        from pathlib import Path
        row = modal.locator("tr").filter(
            has_text=re.compile(r"\bPhoto\b", re.I)).first
        href = row.evaluate(
            "r => { const l = [...r.querySelectorAll('a[href]')].filter("
            "a => /^https?:/.test(a.href) && !a.href.endsWith('#'));"
            " return (l.find(a => /uploaded|view/i.test(a.textContent))"
            " || l[0] || {}).href || ''; }")
        data = base64.b64decode(page.evaluate(_PHOTO_JS, href)) if href else b""
        ext = (".jpg" if data[:3] == b"\xff\xd8\xff" else
               ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "")
        if not ext:                     # a login page, a PDF, nothing at all
            print(f"  {name}: no submitted photo to show", flush=True)
            return
        out = Path(__file__).resolve().parents[2] / "output" / "sent_back_photos"
        out.mkdir(parents=True, exist_ok=True)
        f = out / (re.sub(r"[^A-Za-z0-9 '-]", "", name).strip() + ext)
        f.write_bytes(data)
        SENT_BACK_PHOTOS[name] = f
    except Exception as e:                                  # noqa: BLE001
        print(f"  {name}: submitted photo not read ({type(e).__name__}: "
              f"{str(e)[:100]})", flush=True)


def sent_back_note(page, name: str, *, campaign: str = "") -> str:
    """Open the rep's Set Status window READ-ONLY and return Charter's
    resubmit note ("" when there is none). Never saves; closes the window.
    text_content, not inner_text: the note sits in a collapsed section."""
    modal, _matched = ov.open_set_status(page, name, verbose=False,
                                         campaign=campaign)
    try:
        return resubmit_note(modal.text_content() or "")
    finally:
        try:
            modal.get_by_role("button", name="Close").last.click(timeout=5000)
        except Exception:                                   # noqa: BLE001
            try:
                page.keyboard.press("Escape")
            except Exception:                               # noqa: BLE001
                pass


def submit_one(page, name: str, *, dry_run: bool = True,
               campaign: str = "", required: tuple = REQUIRED) -> tuple:
    """(outcome, detail). outcome: 'submitted' | 'would submit' | 'already' |
    'refused'. Only 'submitted' and 'already' mean OwnerVille shows it done.

    `campaign` is the OwnerVille campaign to look the person up on, and
    defaults to Alphalete's. An ICD's new start is on the office's own
    campaign, so an ICD caller passes its `ov_program` -- and it is passed to
    BOTH opens, the confirming re-open included: confirming on a different
    campaign would be reading a different roster.
    """
    try:
        modal, matched = ov.open_set_status(page, name, verbose=False,
                                           campaign=campaign)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"could not open {name}: {type(e).__name__}: {e}"
    st = section_states(modal)
    os_state = st.get("OWNER SUBMIT", "")
    if os_state in SUBMITTED_STATES:
        return "already", f"{matched}: Owner Submit already {os_state}"
    # REJECTED IS A PERSON'S JOB, NEVER A RESUBMIT (Charter rejected Yashica
    # Brown 2026-11 for a missing "Telecom D2D - Commission Grid" document).
    # The box then reads "Resubmit"; ticking it again without fixing what the
    # campaign asked for is the same attestation over the same gap.
    # An Owner Submit state we can't read, on a modal offering "Resubmit", is
    # a send-back too: never press a word we have not seen.
    try:
        _offers_resubmit = "resubmit" in (modal.inner_text() or "").lower()
    except Exception:                                       # noqa: BLE001
        _offers_resubmit = False
    if os_state in SENT_BACK_STATES or (not os_state and _offers_resubmit):
        why = rejection_reason(modal) or ""
        if not dry_run:
            _keep_photo(page, modal, name, why)
        return "refused", f"{matched}: Owner Submit was " \
                          f"{os_state or 'Action Required'} — " \
                          f"{SENT_BACK_MARK}{why}"
    bad = blockers(st, required)
    service_caught_up = False
    # SERVICE IS OURS TO FINISH, and only SERVICE. If it is the one thing in
    # the way, pick it, save, and read the page again -- a sweep that refused
    # on a radio nobody has to think about is a sweep that leaves people
    # unsubmitted for days (Megan, 2026-11-16).
    if bad and SERVICE_SECTION in required \
            and all(b.startswith("%s=" % SERVICE_SECTION) for b in bad) \
            and not dry_run:
        fixed = _complete_service(page, modal, name, campaign=campaign)
        if fixed is not None:
            st, modal = fixed
            bad = blockers(st, required)
            # SAY IT, EVERY TIME. SERVICE belongs to the digi docs SEND
            # (Megan, 2026-11-16: "when we send the digi docs is when the
            # service is supposed to be checked"); this is a catch-up for
            # people whose send missed it, not a second owner of the step.
            # A catch-up that stayed quiet would let the send path rot --
            # the sweep would paper over it person by person and the only
            # sign would be that it never stopped doing so.
            service_caught_up = True
            os_state = st.get("OWNER SUBMIT", "")
            if os_state in SUBMITTED_STATES:
                return "already", f"{matched}: Owner Submit already {os_state}"
    if bad:
        return "refused", f"{matched}: not every section is done — " \
                          f"{', '.join(bad)}"
    note = (" (SERVICE was still open — the digi docs send should have "
            "ticked it)" if service_caught_up else "")
    if st.get("BACKGROUND CHECK") != "COMPLETED":
        return "refused", f"{matched}: background check is not COMPLETED"
    # OPEN THE SECTION WITHOUT `_expand` -- see _open_owner_submit: with the old
    # sentence gone, `_expand`'s fallbacks clicked the form shut under us.
    lab, box, on_screen = _open_owner_submit(modal, page)
    if lab is None:
        why = rejection_reason(modal)
        if why is not None:
            if not dry_run:
                _keep_photo(page, modal, name, why)
            return "refused", f"{matched}: Owner Submit was Action Required " \
                              f"— {SENT_BACK_MARK}{why}"
        return "refused", f"{matched}: no confirm box in Owner Submit " \
                          f"(looked for {CONFIRM_TEXT[:28]!r} and an exact " \
                          f"{SUBMIT_LABEL!r}; the section reads " \
                          f"{section_words(modal) or 'nothing'!r})"
    if not on_screen or not _shown(modal):
        # Never tick a box nobody could see: a hidden box can still be ticked
        # by script, and that is how a closed form got an attestation in it.
        return "refused", f"{matched}: the Submit box is there but its " \
                          f"section never came on screen — nothing ticked"
    try:
        already_ticked = bool(box and box.is_checked())
    except Exception:                                       # noqa: BLE001
        already_ticked = False
    if dry_run:
        return "would submit", f"{matched}: all sections COMPLETED, confirm " \
                               f"box {'already ticked' if already_ticked else 'found'}"
    if not already_ticked and not _tick(lab, box):
        return "refused", f"{matched}: confirm box would not tick"
    # The form must still be OPEN to save it. If it shut, nothing was saved and
    # the tick goes with it; say exactly that rather than "Save failed".
    if not _shown(modal) or not _shown(
            modal.get_by_role("button", name="Save Changes").first):
        return "refused", f"{matched}: the Set Status form closed before " \
                          f"Save Changes — nothing was saved"
    try:
        ov._click_any(modal, "Save Changes", page=page)
        page.wait_for_timeout(3000)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"{matched}: Save Changes failed ({type(e).__name__})"
    # CONFIRM on a fresh open — the click is not the evidence, the page is.
    try:
        modal2, _ = ov.open_set_status(page, name, verbose=False,
                                       campaign=campaign)
        after = section_states(modal2).get("OWNER SUBMIT", "")
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"{matched}: saved, but could not re-open to " \
                          f"confirm ({type(e).__name__}) — CHECK BY HAND"
    if after in SUBMITTED_STATES:
        return "submitted", f"{matched}: Owner Submit now {after}{note}"
    return "refused", f"{matched}: saved, but Owner Submit reads " \
                      f"{after or 'nothing'} — CHECK BY HAND"


# CHARTER PHONE + EMAIL VERIFY ARE OURS TO TICK (Megan 2026-11-30: "for
# spectrum - we need to go in and check the verify phone and verify email -
# they are directly pulled from their resume so they are correct"). Each
# section holds the number/address OwnerVille already has and one "Verified"
# checkbox. Ticked only when the field beside it is filled in -- an empty
# number is nothing to verify.
VERIFY_BOXES = (("PHONE VERIFY", "#rep_phone_verify_val"),
                ("EMAIL VERIFY", "#rep_email_verify_val"))


def _section_heading(modal, section: str):
    try:
        return modal.locator("a").filter(
            has_text=__import__("re").compile(
                r"^\s*" + section.title(), __import__("re").I)).first
    except Exception:                                       # noqa: BLE001
        return None


def verify_contact(page, name: str, *, campaign: str,
                   dry_run: bool = True) -> tuple:
    """(outcome, detail): 'verified' | 'would verify' | 'already' | 'refused'.

    Opens the rep's Charter Set Status, ticks Phone Verify and Email Verify's
    "Verified" boxes where the field holds a value and the box is not ticked,
    saves, and confirms on a fresh open that both sections read COMPLETED."""
    try:
        modal, matched = ov.open_set_status(page, name, verbose=False,
                                           campaign=campaign)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"could not open {name}: {type(e).__name__}: {e}"
    st = section_states(modal)
    todo = [(sec, sel) for sec, sel in VERIFY_BOXES
            if st.get(sec) != "COMPLETED"]
    if not todo:
        return "already", f"{matched}: phone and email already verified"
    ticked = []
    for sec, sel in todo:
        box = modal.locator(sel).first
        if not box.count():
            return "refused", f"{matched}: no Verified box in {sec}"
        if not _shown(box):
            head = _section_heading(modal, sec)
            if head is not None and head.count():
                head.click(timeout=6000)
                page.wait_for_timeout(800)
        field = box.locator("xpath=ancestor::*[.//input[@type='text' or "
                            "@type='email' or @type='tel']][1]"
                            "//input[@type='text' or @type='email' or "
                            "@type='tel']").first
        try:
            value = (field.input_value(timeout=3000) or "").strip()
        except Exception:                                   # noqa: BLE001
            value = ""
        if not value:
            return "refused", f"{matched}: {sec} has no value to verify"
        if dry_run:
            ticked.append(sec)
            continue
        if not _checked(box):
            lab = modal.locator(f"label[for='{sel[1:]}']").first
            if not _tick(lab if lab.count() else box, box):
                return "refused", f"{matched}: {sec} box would not tick"
        ticked.append(sec)
    if dry_run:
        return "would verify", f"{matched}: would tick {', '.join(ticked)}"
    try:
        ov._click_any(modal, "Save Changes", page=page)
        page.wait_for_timeout(3000)
        modal2, _ = ov.open_set_status(page, name, verbose=False,
                                       campaign=campaign)
        st2 = section_states(modal2)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"{matched}: verify save/confirm failed " \
                          f"({type(e).__name__}) — CHECK BY HAND"
    left = [sec for sec, _ in VERIFY_BOXES if st2.get(sec) != "COMPLETED"]
    if left:
        return "refused", f"{matched}: saved, but {', '.join(left)} not " \
                          f"COMPLETED — CHECK BY HAND"
    return "verified", f"{matched}: {', '.join(ticked)} now COMPLETED"


# CHARTER'S BACKGROUND CHECK BOX (Megan 2026-11-30: "each time someone is
# added to charter - that this BG check gets ticked - that let's OV know to
# start 'scanning' sterling to get a passed result"). One checkbox in the
# Background Check section; ticked, its label reads "Background Check Started
# on <date>". Until it is ticked OwnerVille never looks for the Sterling result,
# so the rep sits red no matter what Sterling says.
BG_START_BOX = "#background_check_pending_started"


def start_bg_check(page, name: str, *, campaign: str,
                   dry_run: bool = True) -> tuple:
    """(outcome, detail): 'started' | 'would start' | 'already' | 'refused'.

    Opens the rep's Set Status on `campaign`, ticks the Background Check box
    when it is not ticked, saves, and confirms on a fresh open that the box
    reads ticked. An already-ticked box is never clicked -- a second click
    would un-tick it."""
    try:
        modal, matched = ov.open_set_status(page, name, verbose=False,
                                           campaign=campaign)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"could not open {name}: {type(e).__name__}: {e}"
    box = modal.locator(BG_START_BOX).first
    if not box.count():
        return "refused", f"{matched}: no Background Check box on {campaign}"
    if _checked(box):
        return "already", f"{matched}: Background Check already started"
    if dry_run:
        return "would start", f"{matched}: would tick Background Check"
    lab = modal.locator(f"label[for='{BG_START_BOX[1:]}']").first
    if not _shown(lab if lab.count() else box):
        head = _section_heading(modal, "BACKGROUND CHECK")
        if head is not None and head.count():
            head.click(timeout=6000)
            page.wait_for_timeout(800)
    if not _tick(lab if lab.count() else box, box):
        return "refused", f"{matched}: Background Check box would not tick"
    try:
        ov._click_any(modal, "Save Changes", page=page)
        page.wait_for_timeout(3000)
        modal2, _ = ov.open_set_status(page, name, verbose=False,
                                       campaign=campaign)
        ok = _checked(modal2.locator(BG_START_BOX).first)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"{matched}: Background Check save/confirm " \
                          f"failed ({type(e).__name__}) — CHECK BY HAND"
    if not ok:
        return "refused", f"{matched}: saved, but the Background Check box " \
                          f"is not ticked — CHECK BY HAND"
    return "started", f"{matched}: Background Check started"


# THE AT&T ATTESTATIONS FOR A BUNDLE SOMEBODY SENT BY HAND (Megan 2026-12-01,
# "Yes" to: "Should Lucy tick BG, drug test and service for reps whose Digi
# Docs were sent by hand?"). digi_docs ticks these right after ITS OWN send;
# a bundle generated by a person never reaches that step, so Background Check
# sat blank in OwnerVille while Sterling said Passed and Owner Submit could not
# open -- Daniel Tubman, Addison Ragosino, Monica Sarabia Reveles, Nathan
# Haskins on 11/30. Same boxes as digi_docs.ownerville.tick_attestations, with
# one difference that matters: these people may already have SOME ticked by
# hand, and a second click un-ticks. So every box is READ first and only an
# empty one is clicked.
ATT_ATTEST_SECTIONS = (("BACKGROUND CHECK", ov.config.BG_CHECK_TICK),
                       ("DRUG TEST", ov.config.DRUG_TEST_TICK))


def _input_for(modal, lab):
    """The checkbox / radio a label controls: inside it, named by its `for`,
    or beside it. None when it cannot be found -- and then it is never
    clicked, because a box whose state cannot be read might be ticked."""
    tries = (lambda: lab.locator("input").first,
             lambda: (modal.locator("input[id='%s']" % lab.get_attribute("for"))
                      .first if lab.get_attribute("for") else None),
             lambda: lab.locator("xpath=..").locator("input").first)
    for get in tries:
        try:
            box = get()
            if box is not None and box.count():
                return box
        except Exception:                                   # noqa: BLE001
            continue
    return None


def attest_hand_sent(page, name: str, *, dry_run: bool = True) -> tuple:
    """(outcome, detail, ticked): 'attested' | 'would attest' | 'already' |
    'refused'. RES-AT&T only (Charter has its own one box: start_bg_check).

    Opens the rep's Set Status, reads Background Check (1 box), Drug Test (2)
    and Service (RES-ATT), ticks ONLY the empty ones, saves, and re-opens to
    confirm each one reads ticked. A Service already set to anything else
    (RES-ATT-OOF) is somebody's choice and is left alone."""
    try:
        modal, matched = ov.open_set_status(page, name, verbose=False)
    except Exception as e:                                  # noqa: BLE001
        return "refused", f"could not open {name}: {type(e).__name__}: {e}", []
    todo, already, unread = [], [], []
    for section, frags in ATT_ATTEST_SECTIONS:
        try:
            ov._expand(modal, section, page, reveals=frags[0][:28],
                       verbose=False)
        except Exception as e:                              # noqa: BLE001
            unread += [f"{f} ({section} did not open: {type(e).__name__})"
                       for f in frags]
            continue
        for frag in frags:
            lab = modal.locator("label", has_text=frag).first
            box = _input_for(modal, lab) if lab.count() else None
            if box is None:
                unread.append(frag)
            elif _checked(box):
                already.append(frag)
            else:
                todo.append((frag, lab, box))
    svc = ov.config.SERVICE_RADIO
    try:
        ov._expand(modal, "SERVICE", page, reveals=svc, verbose=False)
        lab = modal.get_by_text(svc, exact=True).first
        box = _input_for(modal, lab) if lab.count() else None
        # Only the OTHER service option counts as "somebody chose": other
        # sections of the modal carry radios of their own.
        oof_lab = modal.get_by_text(svc + "-OOF", exact=True).first
        oof = _input_for(modal, oof_lab) if oof_lab.count() else None
        if box is None:
            unread.append(svc)
        elif _checked(box):
            already.append(svc)
        elif _checked(oof):
            already.append(f"{svc} (left alone: another service is chosen)")
        else:
            todo.append((svc, lab, box))
    except Exception as e:                                  # noqa: BLE001
        unread.append(f"{svc} (SERVICE did not open: {type(e).__name__})")
    if not todo:
        if unread:
            return ("refused", f"{matched}: could not read "
                    f"{', '.join(unread)} — CHECK BY HAND", [])
        return "already", f"{matched}: all attestations already ticked", []
    names = [f for f, _l, _b in todo]
    if dry_run:
        return "would attest", f"{matched}: would tick {', '.join(names)}", []
    ticked, missed = [], list(unread)
    for frag, lab, box in todo:
        (ticked if _tick(lab, box) else missed).append(frag)
    if not ticked:
        return "refused", f"{matched}: nothing would tick — CHECK BY HAND", []
    try:
        ov._click_any(modal, "Save Changes", page=page)
        page.wait_for_timeout(3000)
        modal2, _ = ov.open_set_status(page, name, verbose=False)
        for section, frags in ATT_ATTEST_SECTIONS:
            try:
                ov._expand(modal2, section, page, reveals=frags[0][:28],
                           verbose=False)
            except Exception:                               # noqa: BLE001
                pass
        if svc in ticked:
            try:
                ov._expand(modal2, "SERVICE", page, reveals=svc, verbose=False)
            except Exception:                               # noqa: BLE001
                pass
        held = []
        for frag in ticked:
            lab2 = (modal2.get_by_text(svc, exact=True).first if frag == svc
                    else modal2.locator("label", has_text=frag).first)
            box2 = _input_for(modal2, lab2) if lab2.count() else None
            (held if _checked(box2) else missed).append(frag)
    except Exception as e:                                  # noqa: BLE001
        return ("refused", f"{matched}: ticked {', '.join(ticked)} but the "
                f"save/confirm failed ({type(e).__name__}) — CHECK BY HAND",
                ticked)
    detail = f"{matched}: ticked {', '.join(held) or 'nothing'}"
    if missed:
        return "refused", detail + f"; NOT ticked: {', '.join(missed)} — " \
                                   f"CHECK BY HAND", held
    return "attested", detail, held
