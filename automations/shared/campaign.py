"""Which campaign a new start is being onboarded under, and what that changes.

ONE DEFINITION, TWO BOARDS. Spectrum onboarding arrived on the D2D OBCL
between 2026-11-30 and 2026-12-02 (`obcl_ov_sweep.config`): a `Campaign` cell
per row, AT&T-only columns greyed instead of left looking behind, and Owner
Submit never pressed under RES-AT&T for a Spectrum rep. The ICD Onboarding
Board (`icd_onboarding.board`) is a different workbook written by a different
machine and knew none of it, so the same person read as behind on one board
and fine on the other.

This module is the single answer both of them ask. It lives in `shared` for
the same reason `onboarding_week` does: the ECO board runs on an office's own
computer, which cannot import the sweep (it reads Google Sheets directly).

WHY THE CELL AND NOT THE FUNNEL. A funnel is who recruited them -- Raf's own
account, or Algemar Kennel El Paso. The campaign is what they were hired to
sell, and both campaigns recruit on the same funnel, so the funnel cannot
answer it. Nothing we read holds it either: it is somebody's own answer,
picked on the row ([[feedback_no_hardcoded_columns]] -- found by label).
"""
from __future__ import annotations

#: The column that carries the answer, on both boards.
COLUMN = "Campaign"


def says_spectrum(value):
    """The row's own Campaign cell. True Spectrum, False AT&T, None blank.

    None is not False: a blank cell is no answer at all, and a caller that
    treats it as AT&T would quietly onboard a Spectrum rep the AT&T way. The
    sweep falls back to its hand-kept classroom list for a blank; the ECO
    board leaves the row alone.
    """
    v = " ".join((value or "").split()).lower()
    if not v:
        return None
    return v.startswith("spectrum") or v.startswith("charter")


#: AT&T-ONLY STEPS. A Spectrum rep never does them, so they are not work that
#: is outstanding -- they read "doesn't apply" and are never ticked or
#: unticked off an AT&T read. A hand tick is left exactly as it is.
NA_STEPS = ("Onboarding Quizzes", "UID Request")

#: NEVER PRESSED **UNDER RES-AT&T** FOR A SPECTRUM REP -- which is not the
#: same as never submitted, and the difference matters (Megan, 2026-12-05:
#: "we still are supposed to be owner submitting these").
#:
#: They ARE submitted: on Charter's campaign, judged on Charter's own required
#: sections, as its own walk of its own roster
#: (`obcl_ov_sweep.run._charter_submit` on Lucy 3,
#: `icd_onboarding.presses.press_owner_submit` on an office's own machine).
#:
#: What this list forbids is the AT&T press. The confirm box attests to the
#: AT&T campaign and there is no unsubmit, and Digi Docs adds Charter reps to
#: RES-AT&T as well -- so they ARE found on that roster, and the "not found in
#: OwnerVille" refusal that protects everyone else does not protect them.
NO_SUBMIT = ("Owner Submit",)

#: Digi Docs on a Spectrum row comes from Charter's own 4B, never the AT&T
#: read (2026-11-30: "Digi docs and 4B are the same thing").
OWN_READ = ("Digi Docs",)

#: What a cell that doesn't apply says.
NA = "NA"


#: SPECTRUM-ONLY STEPS -- Charter's own tick boxes, which an AT&T rep never
#: does. The mirror image of NA_STEPS, and the reason this is safe where
#: `board.OV_GATES` was not: these are CAMPAIGN-SCOPED, so an AT&T rep's
#: "4 of 10 done" is untouched. A Spectrum rep counts out of their own list.
#:
#: Every name here is the column the D2D OBCL chart ALREADY carries
#: (`obcl_ov_sweep.config.CHARTER_BOXES`, live since 2026-12-02: "we should
#: still update the tick boxes if they go green in OV"). The board is
#: replacing that chart, so the names and what each means are settled -- these
#: are carried across, not invented.
#:
#: Headshot Photo is NOT here: every rep gets one, on either campaign. Its
#: Charter read is the same Upload Documents photo pill.
CHARTER_STEPS = (
    "ID Uploaded",
    "BG Report Uploaded",
    "Privacy Notice Signed",
    "Phone Verify",
    "Email Verify",
    "Charter D2D Course",
    "Data Security Course",
)

#: WHAT THE CAMPAIGN SENT BACK, in their words (Megan, 2026-12-02: "anytime
#: charter comes back with a request we should put what they say in the
#: 'final Status' column and not do anything more for them- it should also be
#: red"). The CHART has a Final Status column for this; the ECO board
#: deliberately has none (Megan, 2026-11-08: "I don't think that we need a
#: final status on this"), so there the note is an ask on Owner Submit -- the
#: step it actually blocks. Same words either way.
SENT_BACK_PREFIX = "Charter: "


def steps_for(all_steps, value):
    """The steps a row with this Campaign cell actually has, in board order.

    Spectrum: Charter's boxes instead of AT&T's quizzes and UID request.
    AT&T, or NOBODY HAS PICKED: exactly the list it has always been, so a
    blank cell changes nothing about a row ([[says_spectrum]] returns None).
    """
    spectrum = says_spectrum(value) is True
    drop = set(NA_STEPS if spectrum else CHARTER_STEPS)
    return [s for s in all_steps if s not in drop]
