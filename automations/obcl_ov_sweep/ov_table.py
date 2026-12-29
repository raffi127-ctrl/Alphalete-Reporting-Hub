"""Read OwnerVille's Onboard → View Progress table — every rep, one page.

Megan's screenshot 2026-09-21 (Marqoun Holland): each step column holds a pill
plus a date stamp —
    done        green ✓ pill + "09/21/26 11:00 AM"
    UID         green "Requested" pill + date
    in flight   yellow "Pending", no date
    not done    red ✗ (per the 8/25 walkthrough) or, for Owner Submit, BLANK

So "done" = the cell carries a date stamp and is neither Pending nor red.
The date is the load-bearing part: `_photo_pill` in headshots is the standing
warning that ✓ and ✗ pills can render the same inner_text, and a date only
appears once OwnerVille has recorded the step.
"""
from __future__ import annotations

import re
from html import unescape as _html_unescape
from typing import Dict, List

from automations.obcl_ov_sweep import config

DATE_RE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
# Markup that means a red / not-done pill. Checked on the cell's HTML because
# the text alone cannot tell ✓ from ✗.
RED_MARKERS = ("danger", "bg-red", "text-red", "fa-times", "fa-xmark",
               "fa-x ", "badge-error", "btn-danger")

# OBCL column -> the View Progress headers that must ALL be done.
# Headers are matched case/space-insensitively and by prefix, so
# "AT&T Compliance – 2023" survives the dash spelling.
TABLE_COLUMNS = {
    "Digi Docs": ("onboarding documents",),
    "Onboarding Quizzes": ("ftc directv compliance training",
                           "at&t protective advantage course",
                           "at&t broadband facts",
                           "at&t protecting cpni",
                           "at&t compliance",
                           "2024 consent decree"),
    "UID Request": ("at&t uid request",),
    "Owner Submit": ("owner submit",),
    # Megan 2026-09-21: catch headshots uploaded BY HAND too. Upload Documents
    # shows a "✓ Photo" pill, green when uploaded — judged by photo_uploaded.
    "Headshot Photo": ("upload documents",),
    # THE GATES THAT HELD OWNER SUBMIT WITH NO COLUMN TO SAY SO (Megan,
    # 2026-11-24). Each is already in READY_FOR_OWNER_SUBMIT below, so the
    # sweep has always read them -- it just had nowhere on the board to put
    # the answer. "background check" is NOT here: the board carries it as
    # `OV BG Status` via `bg_status_text`, and a second column for one cell is
    # worse than the gap.
    "Login Created": ("login created",),
    "Drug Test": ("drug test",),
    "Service": ("service",),
}

# Everything OwnerVille needs before an owner can submit (Megan 2026-09-21:
# "for someone to be owner submitted, they must have all the other things
# completed"). The View Progress columns left of Owner Submit. Supplement is
# left out: it was blank on Marqoun Holland's otherwise-finished row, so it is
# not a step every rep gets. Badge / SARA Plus come AFTER the submit.
READY_FOR_OWNER_SUBMIT = (
    "login created", "onboarding documents", "background check", "drug test",
    *TABLE_COLUMNS["Onboarding Quizzes"],
    "upload documents", "at&t uid request", "service",
)


def _h(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip().lower()


def cell_done(text: str, html: str = "") -> bool:
    t = (text or "").lower()
    if "pending" in t or not DATE_RE.search(t):
        return False
    h = (html or "").lower()
    return not any(m in h for m in RED_MARKERS)


def photo_uploaded(text: str, html: str = "") -> bool:
    """Upload Documents: green "✓ Photo" pill = uploaded. The ✓ is an ICON, so
    both states read plain "Photo" (headshots/ov_upload._photo_pill, 2026-08-24)
    — decide on the pill's CLASS, same rule that code proved: success/green =
    uploaded, danger/warning/orange/red = missing, else an icon means uploaded."""
    t = (text or "").lower()
    h = (html or "").lower()
    if "photo" not in t:
        return False
    if re.search(r"success|green", h):
        return True
    if re.search(r"danger|warning|orange|red", h):
        return False
    return bool(re.search(r"<(i|svg)\b|fa-|glyphicon", h)) or "✓" in t


def owner_submitted_cell(text: str, html: str = "") -> bool:
    """Owner Submit is DONE once it reads "Review in Progress" (submitted,
    waiting on the campaign) or Approved — Megan 2026-09-22: all four "blue"
    people were already in review. The review pill has no date, so the plain
    date rule called it not done."""
    t = (text or "").lower()
    if "review in progress" in t or "approved" in t:
        return True
    return cell_done(text, html)


# AT&T UID REQUEST holds one of two different answers, and the plain date
# rule cannot tell them apart (Megan 2026-11-20). OwnerVille writes a date
# either way, so `cell_done` ticked both of these:
#
#     Jaime Molina        "Requested"  11/17/26 10:51 AM   <- no UID yet
#     Alexandria Mccrobie "AN9948"     11/14/26 07:30 AM   <- AT&T answered
#
# The number IS the UID. Until it arrives the rep has only submitted the
# portal form and the request has not been sent to AT&T (uid_request's
# docstring: the send fires off SaraPlus activation, and AT&T can take 30
# days). Ticking on "Requested" tells a leader the step is finished when the
# thing it is waiting for has not happened.
#
# So: a UID number -> done. The bare word "Requested" -> RQ, which the board
# prints instead of a tick, because "waiting on AT&T" is a real third state
# and flattening it to done-or-blank loses the only bit worth reading.
UID_REQUESTED = "RQ"
# 'AN9948' — AT&T's own shape: letters then digits. Deliberately not \w+,
# which would match the word "Requested" itself.
_UID_RE = re.compile(r"\b[A-Za-z]{2,4}\d{3,}\b")


def uid_cell(text: str, html: str = ""):
    """True once AT&T returned a UID, UID_REQUESTED while only requested."""
    t = text or ""
    if any(m in (html or "").lower() for m in RED_MARKERS):
        return False
    if _UID_RE.search(t):
        return True                       # the number is the answer
    if "requested" in t.lower():
        return UID_REQUESTED
    return cell_done(text, html)


def _judge(header: str):
    if header == "upload documents":
        return photo_uploaded
    if header == "owner submit":
        return owner_submitted_cell
    if header == "at&t uid request":
        return uid_cell
    return cell_done


def cell_filled(text: str, html: str = "") -> bool:
    """Looser than cell_done, for the readiness check only: Upload Documents
    shows a green "✓ Photo" pill with NO date, so a date cannot be required.
    Filled, not Pending, not red."""
    t = (text or "").strip().lower()
    if not t or "pending" in t:
        return False
    h = (html or "").lower()
    return not any(m in h for m in RED_MARKERS)


# The only readiness column judged without a date ("✓ Photo" carries none).
# Everything else — BACKGROUND CHECK above all — must be green WITH a date:
# nobody can be owner-submitted without a PASSED background check (Megan
# 2026-09-21), and a Pending / red / undated BG cell is not a pass.
_NO_DATE_OK = ("upload documents",)


def ready_for_owner_submit(headers: List[str], cells: List[dict]):
    """True when every step before Owner Submit is green; None if a header is
    missing (unread — never paint on a guess)."""
    for w in READY_FOR_OWNER_SUBMIT:
        i = header_index(headers, w)
        if i is None or i >= len(cells):
            return None
        if not _judge(w)(cells[i].get("text", ""), cells[i].get("html", "")):
            return False
    return True


def missing_for_owner_submit(headers: List[str], cells: List[dict]):
    """The required steps that are NOT green, in View Progress order.

    [] means ready. None means a header could not be read — never guess from a
    short read. This is the "why not" behind `ready_for_owner_submit`, and it
    exists because the sweep could say a person was not ready without saying
    what they were waiting on: the log read "nothing new" and the question
    "why hasn't <name> been owner submitted?" could only be answered by opening
    OwnerVille by hand (Megan asked exactly that on 2026-09-28).

    Worth knowing when reading the answer: FOUR of these steps have no column on
    the OBCL tab at all -- login created, background check, drug test and
    service -- so a row whose every checkbox is TRUE can still be correctly held
    back. And the tab's "BG Status : Last Checked" is NOT this "background
    check": that column comes from Sterling's emails via bg_check_sync, while
    this one is OwnerVille's own attestation. Sterling passing somebody does not
    turn this step green.
    """
    out = []
    for w in READY_FOR_OWNER_SUBMIT:
        i = header_index(headers, w)
        if i is None or i >= len(cells):
            return None
        if not _judge(w)(cells[i].get("text", ""), cells[i].get("html", "")):
            out.append(w)
    return out


def owner_submit_state(headers: List[str], cells: List[dict]):
    """'ready' — every step before Owner Submit is done (BLUE);
    'bg_pending' — all done except Background Check, which is still Pending
                   in OwnerVille (YELLOW; Megan 2026-09-21, Faith Moss);
    None — a header is missing, never paint on a guess; '' — anything else."""
    ready = ready_for_owner_submit(headers, cells)
    if ready is None:
        return None
    if ready:
        return "ready"
    others = [w for w in READY_FOR_OWNER_SUBMIT if w != "background check"]
    for w in others:
        i = header_index(headers, w)
        if not _judge(w)(cells[i].get("text", ""), cells[i].get("html", "")):
            return ""
    i = header_index(headers, "background check")
    bg = (cells[i].get("text") or "").lower()
    return "bg_pending" if "pending" in bg else ""


def bg_status_text(headers: List[str], cells: List[dict], *,
                   charter: bool = False):
    """WHAT OWNERVILLE'S OWN "Background Check" COLUMN SAYS, for the board's
    OV BG Status column (Megan, 2026-11-11: "the BGstatus is the BG check
    column and what it says").

    Worded in Sterling's vocabulary so the two columns sit side by side and
    can be compared at a glance -- which is the whole reason the board carries
    both. They disagree for a while: Sterling is the truth and onboarding
    carries on from its Passed, while this one is what actually un-greys the
    Owner Submit button, and it follows later.

    THIS IS NOT STERLING'S ANSWER. OwnerVille's cell is its own attestation;
    Sterling passing somebody does not turn it green. Mixing them up is the
    mistake `missing_for_owner_submit` already warns about.

    Returns "" when the header cannot be read -- unread is never "nothing has
    happened" -- and the cell's OWN WORDS when they are not a state we know,
    so a status nobody has seen before is shown rather than squeezed into the
    nearest familiar one.
    """
    i = header_index(headers, "background check")
    if i is None or i >= len(cells):
        return ""
    cell = cells[i] or {}
    text = (cell.get("text") or "").strip()
    html = (cell.get("html") or "").lower()
    if not text and not html:
        return ""
    low = text.lower()
    if "pending" in low:
        return "Taken - Pending"
    if any(m in html for m in RED_MARKERS):
        return "Failed"
    if DATE_RE.search(text):
        # CHARTER'S GREEN CHECK IS ONLY "STARTED" -- the same correction
        # `ov_bg_word` carries, in Sterling's words. It goes green the moment
        # the Background Check Started box is ticked and has no pending state
        # of its own, so on Charter OwnerVille's own pass is the UPLOADED
        # REPORT (Megan, 2026-12-01: "Ownerville will not pass if there's no
        # Sterling report"). Reading it as Passed had three people on Raf's
        # 11/30 reading passed with no report in.
        if charter and not bg_report_uploaded(headers, cells):
            return "Taken - Pending"
        return "Passed"
    # Something else entirely. Say what it says.
    return text


# THE OBCL's "OV BG Status" COLUMN (Megan 2026-12-01: "add in a column that
# says 'OV BG Status' because it's not always the same as Sterling and causes
# delay"). OwnerVille's own words, so the cell can be checked against the page.
# THREE WORDS (Megan 2026-12-01: "it should be NA-white / Pending-yellow /
# Passed-green"). NA is nothing there -- a blank cell, or a rep the
# programme's roster does not hold. Failed only for a red cell, never seen yet.
OV_PASSED, OV_PENDING, OV_NA, OV_FAILED = "Passed", "Pending", "NA", "Failed"


# Owner Submit words that mean OwnerVille HAS the submit. "Accepted" is what
# Charter shows (Alayla Coleman, 2026-12-01); AT&T shows Approved / Review in
# Progress. Only these words count -- never a bare date or icon, so a pill we
# have not seen can't turn a Pending into Passed. Rejected never counts.
_SUBMITTED_WORDS = ("review in progress", "approved", "accepted")


def _submitted_pill(cell) -> bool:
    cell = cell or {}
    t = (cell.get("text") or "").lower()
    h = (cell.get("html") or "").lower()
    if "rejected" in t or any(m in h for m in RED_MARKERS):
        return False
    return any(w in t for w in _SUBMITTED_WORDS)


SENT_BACK_WORDS = ("rejected", "correctable", "denied", "resubmit")


def owner_submit_rejected(cell) -> bool:
    """OwnerVille sent this Owner Submit back: the cell's own word is
    "Rejected", or since 2026-12-02 "Correctable" (Charter: label-danger,
    fa-ban; the modal's box then reads "Resubmit"). The word, never a colour."""
    t = ((cell or {}).get("text") or "").lower()
    return any(w in t for w in SENT_BACK_WORDS)


def ov_bg_word(headers: List[str], cells: List[dict], *, charter: bool = False):
    """What OwnerVille says about the background check, as one word for the
    OBCL: NA / Pending / Passed. None when the column can't be read -- never
    written.

    Read off both programmes on 2026-12-01 (getStatus, 203 AT&T rows, 84
    Charter rows):
      RES-AT&T  green check + date    -> Passed       (104)
                "Pending" (+ a date)  -> Pending       (49)
                empty                 -> NA            (50)  the attestation
                                         was never ticked -- Daniel Tubman's
                                         and Addison Ragosino's that day
      Charter   empty                 -> NA             (6)
                green check + date    -> Pending, until Upload Documents'
                                         "Background Check" pill is green
                                         (the Sterling report is in) -> Passed
    CHARTER'S GREEN CHECK IS ONLY "STARTED". It goes green the moment the
    "Background Check Started" box is ticked -- Lucy ticked all of them on
    11/30 between 9:20 and 10:05 -- and has no pending/passed state of its
    own. Reading it as Passed made Megan read Anthony Johnson, Jonathan Gomez
    and Proc Sanders as passed in OwnerVille with no report uploaded (2026-12-01:
    "Ownerville will not pass if there's no Sterling report"), when Sterling
    still said Sent / Taken - Pending. On Charter, OwnerVille's own pass is the
    uploaded report, so that is what Passed means there."""
    i = header_index(headers, "background check")
    if i is None or i >= len(cells):
        return None
    # OWNER SUBMITTED MEANS PASSED (Megan 2026-12-01: "The ownerville
    # background status can't be pending if they've been owner submitted").
    # OwnerVille takes no Owner Submit until the background check has passed,
    # so a row it shows as submitted -- Review in Progress, Accepted, Approved
    # -- is Passed whatever the BG cell's own pill shows. Rejected is not
    # submitted: it falls through to the BG cell.
    j = header_index(headers, "owner submit")
    if j is not None and j < len(cells) and _submitted_pill(cells[j]):
        return OV_PASSED
    cell = cells[i] or {}
    text = (cell.get("text") or "").strip()
    html = (cell.get("html") or "").lower()
    low = text.lower()
    if not text and not re.search(r"label|fa-", html):
        return OV_NA
    if "pending" in low:
        return OV_PENDING
    if any(m in html for m in RED_MARKERS):
        return OV_FAILED
    if DATE_RE.search(text):
        if not charter:
            return OV_PASSED
        return OV_PASSED if bg_report_uploaded(headers, cells) else OV_PENDING
    # Something we have not seen. Say what it says (an icon with no words is
    # no answer at all -- left as it is).
    return re.sub(r"\s+", " ", text) or None



# THE ATTESTATIONS A HAND-SENT BUNDLE NEVER GOT (Megan 2026-12-01). Asked of
# View Progress, not the modal: a bundle is out (Onboarding Documents shows
# anything -- signed or still pending), and one of these three is still empty.
ATTEST_STEPS = ("background check", "drug test", "service")


def _blank(cell: dict) -> bool:
    text = (cell.get("text") or "").strip()
    return not text and not re.search(r"label|fa-", (cell.get("html") or "").lower())


def attest_owed(headers: List[str], cells: List[dict]) -> List[str]:
    """Which of ATTEST_STEPS are still empty for a rep whose bundle is out.
    [] when nothing is owed, the bundle is not out yet (digi_docs' own send
    ticks them), or a column cannot be read (never act on a guess)."""
    d = header_index(headers, "onboarding documents")
    if d is None or d >= len(cells) or _blank(cells[d]):
        return []
    owed = []
    for step in ATTEST_STEPS:
        i = header_index(headers, step)
        if i is None or i >= len(cells):
            return []
        if _blank(cells[i]):
            owed.append(step)
    return owed


# A document pill on Charter's Upload Documents cell, AS OWNERVILLE SERVES IT:
#   <div class="label label-success label-document"> <i class="fa fa-check"></i>
#   Background Check </div>
# THE ICON SITS INSIDE THE PILL, before the words. The first version of this
# read only text that came straight after the class's ">", so it never saw a
# label at all -- every uploaded report read "not uploaded" and 14 owner-
# submitted Spectrum reps read Pending on 2026-12-01 (Megan: "The ownerville
# background status can't be pending if they've been owner submitted"). The
# test fixture had no icon, which is why the tests passed. Now: the pill is the
# div whose class carries "label", up to its </div>, every tag stripped.
_PILL_RE = re.compile(
    r"""<div\b[^>]*\bclass\s*=\s*['"]([^'"]*\blabel\b[^'"]*)['"][^>]*>(.*?)</div>""",
    re.I | re.S)


def _pills(html: str) -> List[tuple]:
    """[(class, label)] for every pill in a cell, label with tags stripped."""
    out = []
    for cls, inner in _PILL_RE.findall(html or ""):
        label = " ".join(_html_unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        out.append((cls, label))
    return out


def charter_box_done(headers: List[str], cells: List[dict], how: str,
                     what: str):
    """True/False for one config.CHARTER_BOXES entry, None when OwnerVille's
    table has no such column or pill (never a tick off a guess).
    "pill": the Upload Documents pill named `what` -- green (or the yellow
    flag Government ID carries once it is up) is uploaded; red/grey is not.
    "col": the column whose header starts with `what`, done by cell_done."""
    if how == "pill":
        i = header_index(headers, "upload documents")
        if i is None or i >= len(cells):
            return None
        for cls, label in _pills((cells[i] or {}).get("html") or ""):
            if label.strip().lower() == what:
                c = cls.lower()
                return (("success" in c or "warning" in c)
                        and not any(m in c for m in ("danger", "default")))
        return None
    i = header_index(headers, what)
    if i is None or i >= len(cells):
        return None
    cell = cells[i] or {}
    return cell_done(cell.get("text", ""), cell.get("html", ""))


def red_documents(headers: List[str], cells: List[dict]) -> List[str]:
    """Upload Documents pills still red, in OwnerVille's words -- so "why not
    submitted" names the document, not just the section."""
    i = header_index(headers, "upload documents")
    if i is None or i >= len(cells):
        return []
    return [label for cls, label in _pills((cells[i] or {}).get("html") or "")
            if "danger" in cls.lower()]


def bg_report_uploaded(headers: List[str], cells: List[dict]) -> bool:
    """True only when Upload Documents shows the Background Check pill GREEN
    -- the Sterling report is in OwnerVille. Anything else, or a column that
    can't be read, is False: never Passed on a guess."""
    i = header_index(headers, "upload documents")
    if i is None or i >= len(cells):
        return False
    html = (cells[i] or {}).get("html") or ""
    for cls, label in _pills(html):
        if label.strip().lower() == "background check":
            c = cls.lower()
            return "success" in c and not any(m in c for m in ("danger", "default", "warning"))
    return False

def header_index(headers: List[str], want: str):
    hs = [_h(x) for x in headers]
    for i, h in enumerate(hs):
        if h == want:
            return i
    for i, h in enumerate(hs):
        if h.startswith(want):
            return i
    return None


def done_columns(headers: List[str], cells: List[dict]) -> Dict[str, object]:
    """{OBCL column: True/False, or None when a header is missing}.

    `cells` = [{"text":..., "html":...}] in table order."""
    out: Dict[str, object] = {}
    for col, wants in TABLE_COLUMNS.items():
        ok = True
        for w in wants:
            i = header_index(headers, w)
            if i is None or i >= len(cells):
                ok = None
                break
            said = _judge(w)(cells[i].get("text", ""),
                             cells[i].get("html", ""))
            # A judge may answer with a WORD, not a yes/no -- UID Request
            # says "RQ" for requested-but-not-granted. It is not done, so it
            # must never read as True, and it is not nothing either.
            if isinstance(said, str):
                ok = said
                break
            if not said:
                ok = False
        out[col] = ok
    return out


#: WHAT CHARTER'S VIEW PROGRESS ANSWERS FOR, board column -> how to read it.
#: TABLE_COLUMNS' mirror image: a Spectrum rep is on Charter's roster, whose
#: table has none of AT&T's quizzes or UID request and seven boxes of its own.
#:
#: Built FROM `config.CHARTER_BOXES` rather than repeating it -- that dict is
#: what the chart's sweep already ticks off this same page, and two lists of
#: the same eight boxes would drift the first time Charter renamed one.
#:
#: Digi Docs is 4B here, never AT&T's Onboarding Documents (2026-11-30: "Digi
#: docs and 4B are the same thing"). Login Created / Drug Test / Service are
#: deliberately absent: they are not on Charter's table, and `charter_box_done`
#: answers None for a column it cannot find, so they are left alone rather
#: than read as not-done.
CHARTER_TABLE_COLUMNS: Dict[str, tuple] = dict(
    {"Digi Docs": ("col", "4b compliance"),
     "Owner Submit": ("col", "owner submit")},
    **config.CHARTER_BOXES)


def charter_done_columns(headers: List[str],
                         cells: List[dict]) -> Dict[str, object]:
    """{board column: True/False, or None when Charter's table has no such
    column or pill}.

    None IS NOT FALSE, and that is the whole safety of this: a header Charter
    renames, or a pill a row simply has not got, reads as "no answer" and the
    cell is left exactly as it is -- never ticked and never cleared off a
    guess ([[feedback_empty_means_proven_zero]])."""
    out: Dict[str, object] = {}
    for col, (how, what) in CHARTER_TABLE_COLUMNS.items():
        if col == "Owner Submit":
            i = header_index(headers, what)
            if i is None or i >= len(cells):
                out[col] = None
                continue
            cell = cells[i] or {}
            # Rejected is NOT submitted: `sent_back_note` picks that up and
            # Final Status says so. Never a tick.
            out[col] = (False if owner_submit_rejected(cell)
                        else owner_submitted_cell(cell.get("text", ""),
                                                  cell.get("html", "")))
            continue
        out[col] = charter_box_done(headers, cells, how, what)
    return out


def sent_back_note(headers: List[str], cells: List[dict]) -> str:
    """What Charter said when they sent it back, or "" when they have not.

    The Owner Submit cell's own words. "" for a row that was never submitted
    and for one that is still in review -- only a REJECTED cell has a note,
    and a row whose note cannot be read says nothing rather than something
    vague, because this one column is what stops the office chasing them."""
    i = header_index(headers, "owner submit")
    if i is None or i >= len(cells):
        return ""
    cell = cells[i] or {}
    if not owner_submit_rejected(cell):
        return ""
    return re.sub(r"\s+", " ", (cell.get("text") or "")).strip()


# One evaluate for the whole table: 100+ rows x 20 cells as locator calls is
# thousands of round trips.
# VISIBLE table only: the page carries hidden copies, and reading those is the
# 2026-09-21 "read 24, table says 144" under-read (digi_docs_roster_probe).
_READ_JS = """() => {
  const vis = e => !!(e.offsetParent || e.getClientRects().length);
  const tables = [...document.querySelectorAll('table')].filter(vis);
  const t = tables.sort((a, b) =>
    b.querySelectorAll('tbody tr').length - a.querySelectorAll('tbody tr').length)[0];
  if (!t) return {heads: [], rows: []};
  const heads = [...t.querySelectorAll('thead th')].map(th => th.innerText);
  const rows = [...t.querySelectorAll('tbody tr')].map(tr =>
    [...tr.querySelectorAll('td')].map(td => ({
      text: td.innerText,
      html: td.innerHTML.slice(0, 600)})));
  const box = t.closest('.dataTables_wrapper');
  const info = box ? (box.querySelector('.dataTables_info') || {}).innerText : '';
  return {heads, rows, info: info || ''};
}"""


_INFO_JS = """() => {
  const vis = e => !!(e.offsetParent || e.getClientRects().length);
  const i = [...document.querySelectorAll('.dataTables_info')].filter(vis)[0];
  const n = document.querySelectorAll('table tbody tr').length;
  return (i ? i.innerText : '') + '|' + n;
}"""


def read_table(page, *, verbose: bool = True, campaign: str = None) -> tuple:
    """(headers, {ov name: cells}, complete). Show All, every entry.

    `campaign` is the programme to read, defaulting to Alphalete's RES-AT&T.
    ICDs are in DIFFERENT PROGRAMMES (Megan, 2026-11-09: "ICDs are in different
    programs so it won't always be RES for these"), so an office tells this
    which one it is rather than inheriting Alphalete's.

    `complete` compares what we read against DataTables' own "of N entries"
    (digi_docs.ownerville.snapshot's lesson: page sizes are not rosters). A
    person missing from an incomplete read is "not read", never "not done".
    """
    from automations.b2b_dispositions.capture import capture_rqst
    from automations.digi_docs import ownerville as dov
    from automations.headshots.ov_upload import (
        VIEW_PROGRESS_P, _campaign_select, _show_all)

    rqst = capture_rqst(page)
    page.set_default_navigation_timeout(90000)
    page.goto(f"https://v2.ownerville.com/index.cfm?p={VIEW_PROGRESS_P}"
              f"&rqst={rqst}", wait_until="domcontentloaded")
    _settle(page)
    want = campaign or config.CAMPAIGN
    sel = _campaign_select(page)
    # A campaign the dropdown does not have selects NOTHING and the table then
    # reads empty -- which looks exactly like "nobody has done anything"
    # ([[reference_campaign_picks_the_workbook]]: every board blank = wrong
    # campaign). Say so, and say what the dropdown actually offers.
    options = [o.strip() for o in sel.evaluate(
        "s => [...s.options].map(o => o.textContent)") if o and o.strip()]
    if want not in options:
        raise RuntimeError(
            "OwnerVille has no %r programme on this login. It offers: %s"
            % (want, ", ".join(options) or "nothing"))
    # ONLY IF IT IS NOT ALREADY THE ONE. Re-selecting the campaign the page is
    # already showing fires its change handler, and the handler EMPTIES the
    # grid: measured 2026-11-09 on Raf's View Progress -- 26 rows on load, 1
    # row after re-picking RES-AT&T, 26 again after a plain reload. The read
    # then finds nobody and nobody is ticked, which looks exactly like an
    # office where nothing has been done.
    current = (sel.evaluate(
        "s => (s.options[s.selectedIndex] || {}).text || ''") or "").strip()

    # THE WHOLE ROSTER, FROM THE REQUEST THAT FILLS THE TABLE, AND BEFORE ANY
    # OF THE WORK THE RENDERED TABLE NEEDS. The rendered table hands back one
    # page -- 24 rows where it says 139 -- and sometimes 0; the endpoint
    # behind it carries every row. ov_json has the evidence.
    #
    # WHY IT GOES FIRST. Everything below it exists to coax the TABLE into
    # showing more: Show All reloads a three-quarter-megabyte page, and the
    # length menu is prodded twice more, each with a settle. None of it
    # changes what getStatus answers, and on 2026-11-21 an office's step
    # still took 8m32s with the per-person search already skipped -- the time
    # was all in here. The columns array is per programme, so the page is
    # re-fetched with the chosen bid when it is not the one already showing;
    # that is one cheap navigation instead of the reload.
    #
    # The scrape stays as the fallback: if OwnerVille changes that endpoint,
    # a short read is still better than no read.
    try:
        from automations.obcl_ov_sweep import ov_json
        bid = ov_json.bid_for(page, want)
        if current != want:
            page.goto(f"https://v2.ownerville.com/index.cfm?p={VIEW_PROGRESS_P}"
                      f"&rqst={rqst}&bid={bid}", wait_until="domcontentloaded")
            _settle(page)
        return ov_json.read(page, bid=bid, page_html=page.content(),
                            verbose=verbose)
    except Exception as e:                                  # noqa: BLE001
        # ALWAYS SAID, even when the caller asked for quiet. The fallback
        # costs ~20s per missing person and reads a couple of dozen rows out
        # of a hundred-odd, so it is never a detail: on 2026-11-21 a caller
        # passing verbose=False took the fallback silently and looked exactly
        # like the old behaviour, which is how it went unnoticed for a run.
        print("  getStatus unusable (%s: %s) -- falling back to reading the "
              "rendered table, which only ever shows page one"
              % (type(e).__name__, str(e)[:200]), flush=True)

    # ONLY THE FALLBACK NEEDS ANY OF THIS, which is why it sits here now.
    # Re-picking the campaign the page is ALREADY showing fires its change
    # handler, and the handler EMPTIES the grid: measured 2026-11-09 on Raf's
    # View Progress -- 26 rows on load, 1 row after re-picking RES-AT&T, 26
    # again after a plain reload. The read then finds nobody and nobody is
    # ticked, which looks exactly like an office where nothing has been done.
    # The goto above may have moved us, so ask the page again rather than
    # trusting `current` from before it.
    sel = _campaign_select(page)
    showing = (sel.evaluate(
        "s => (s.options[s.selectedIndex] || {}).text || ''") or "").strip()
    if showing != want:
        sel.select_option(label=want)
        _settle(page)
    _show_all(page)
    _settle(page)
    _largest_page_length(page) or dov._show_all_entries(page)
    _settle(page)

    got = page.evaluate(_READ_JS)
    heads = got.get("heads") or []
    reps: Dict[str, list] = {}
    _collect(got, heads, reps)
    m = re.search(r"of\s+([\d,]+)\s+entries", got.get("info") or "", re.I)
    claimed = int(m.group(1).replace(",", "")) if m else dov._entries_total(page)
    complete = claimed is None or len(reps) >= claimed
    if verbose:
        print(f"  View Progress ({want}, Show All): read "
              f"{len(reps)}, table says {claimed if claimed is not None else '?'}"
              f"{'' if complete else '  ⛔ INCOMPLETE'}", flush=True)
    return heads, reps, complete


def _collect(got: dict, heads: List[str], reps: Dict[str, list]) -> int:
    """Add each table row to reps under its OV name. Returns rows added."""
    name_i = header_index(heads, "name")
    added = 0
    for cells in got.get("rows") or []:
        if name_i is None or name_i >= len(cells):
            continue
        # Name cell reads "Marqoun Holland\n(9502292)\nEdit\nAction".
        first_line = (cells[name_i].get("text") or "").strip().split("\n")[0]
        if first_line and "no data" not in first_line.lower():
            if first_line.strip() not in reps:
                added += 1
            reps.setdefault(first_line.strip(), cells)
    return added


def search_fill(page, heads: List[str], reps: Dict[str, list],
                surnames: List[str], *, verbose: bool = True) -> int:
    """Look up each surname through DataTables' search box and add whatever
    rows it shows. The fallback for when the one-page read comes up short
    (Lucy 3, 2026-09-21: 50 of 58 "not found" — the table never left page 1).
    Search filters client-side, so the person's row is on page 1 by
    construction; this is the same box headshots' find_rep has used daily."""
    from automations.headshots.ov_upload import OV_TABLE_SEARCH
    _settle(page)
    found, failed = 0, 0
    for term in surnames:
        try:
            # Fresh locator each time: a stale one survives a reload silently.
            box = page.locator(OV_TABLE_SEARCH).first
            box.wait_for(state="visible", timeout=20000)
            box.fill("")
            box.press_sequentially(term, delay=20)
            got = _wait_for_results(page, term)
            if not heads:
                heads[:] = got.get("heads") or []
            found += _collect(got, heads, reps)
        except Exception as e:                              # noqa: BLE001
            failed += 1
            if verbose:
                print(f"    search {term!r} failed: {type(e).__name__}")
    try:
        page.locator(OV_TABLE_SEARCH).first.fill("")
    except Exception:                                       # noqa: BLE001
        pass
    if verbose:
        print(f"  search fallback: {len(surnames)} name(s) looked up, "
              f"{found} more row(s) read, {failed} search(es) errored",
              flush=True)
    return found


def _wait_for_results(page, term: str, before: str = "",
                      timeout_ms: int = 10000) -> dict:
    """The table AFTER the server answers the search. View Progress is
    serverSide DataTables (digi_docs_roster_probe, 2026-09-21), so a fixed
    pause can read the rows from before the search. Poll until a row carries
    the term, or the table says no match, or time runs out."""
    t = term.lower()
    waited = 0
    got = {}
    while waited <= timeout_ms:
        try:
            got = page.evaluate(_READ_JS)
            info = page.evaluate(_INFO_JS)
        except Exception:                                   # noqa: BLE001
            page.wait_for_timeout(300)                      # mid-redraw
            waited += 300
            continue
        texts = [" ".join(c.get("text", "") for c in r).lower()
                 for r in got.get("rows") or []]
        if any(t in x for x in texts):
            return got
        # "No matching" only counts once the table has actually ANSWERED this
        # search — its info line changes from what it said before we typed.
        # The 7:01pm pass took a mid-reload "no data" for a real no-match on
        # all 47 names and finished in a minute having found nobody.
        if info != before and any("no matching" in x for x in texts):
            return got
        page.wait_for_timeout(300)
        waited += 300
    return got


def lookup_person(page, name: str, heads: List[str],
                  reps: Dict[str, list]) -> bool:
    """Find ONE person through the server-side search and add their row(s).

    Same loop as digi_docs.roster_check.count_matches, which found 15 of 15 on
    2026-09-21 where this module's bulk search found none: probe with the
    surname, a 4-letter prefix, then the first name; after each, POLL every
    0.5s for up to 8s until a row carrying this WHOLE name appears — the server
    answers a second or more after the last key, and anything read sooner is
    the previous search's rows. Every row seen is kept either way, so a name
    spelled differently in OwnerVille can still be matched by namematch."""
    from automations.headshots.ov_upload import _search_box, _search_probes
    parts = [p for p in name.split() if p]
    if not parts:
        return False
    pat = re.compile(r"\s+".join(re.escape(p) for p in parts), re.I)
    for probe in _search_probes(name):
        box = _search_box(page)
        box.fill("")
        box.press_sequentially(probe, delay=40)     # keyup-driven filter
        hit = False
        for _ in range(16):
            page.wait_for_timeout(500)
            if page.locator("tbody tr").filter(has_text=pat).count():
                page.wait_for_timeout(800)          # a second row, if any
                hit = True
                break
        got = page.evaluate(_READ_JS)
        if not heads:
            heads[:] = got.get("heads") or []
        _collect(got, heads, reps)
        if hit:
            return True
    return False


def _largest_page_length(page) -> int:
    """Set the VISIBLE DataTables length menu to its biggest option ("All" is
    -1). digi_docs' _show_all_entries takes `.first` without :visible, which
    can resize a hidden table and leave the real one at 25 rows."""
    sel = page.locator("div.dataTables_length select:visible, "
                       "div[id$='_length'] select:visible, "
                       "select[name$='_length']:visible").first
    try:
        if not sel.count():
            return 0
        vals = sel.evaluate("el => [...el.options].map(o => o.value)")
    except Exception:                                       # noqa: BLE001
        return 0

    def size(v):
        try:
            n = int(v)
        except (TypeError, ValueError):
            return 0
        return 10 ** 9 if n < 0 else n

    best = max(range(len(vals)), key=lambda i: size(vals[i]), default=None)
    if best is None or size(vals[best]) <= 0:
        return 0
    try:
        sel.select_option(index=best)
    except Exception:                                       # noqa: BLE001
        return 0
    page.wait_for_timeout(1500)
    return size(vals[best])


def _settle(page):
    """Wait until the page has LOADED and the table has STOPPED CHANGING.

    Not "networkidle": OwnerVille keeps a background connection open, so that
    can never arrive and each wait burned its full 60s. But "a table row is
    visible" is not enough either — changing the campaign or the date filter
    reloads the page, and the OLD table is still visible while it does. The
    7:01pm pass on 2026-09-21 typed its searches into a page being replaced and
    came back 47 not found. So: page load, then the table's own "Showing … of
    N entries" line reading the same twice in a row."""
    try:
        page.wait_for_load_state("load", timeout=30000)
    except Exception:                                       # noqa: BLE001
        pass
    try:
        page.locator("table tbody tr").first.wait_for(state="visible",
                                                      timeout=20000)
    except Exception:                                       # noqa: BLE001
        pass
    last, same = None, 0
    for _ in range(20):                                     # ~12s cap
        try:
            info = page.evaluate(_INFO_JS)
        except Exception:                                   # noqa: BLE001
            info = None                                     # mid-navigation
        if info and info == last:
            same += 1
            if same >= 2:
                return
        else:
            same = 0
        last = info
        page.wait_for_timeout(600)


# CHARTER'S OWN CHECKLIST (Spectrum, OwnerVille bid 316 -- mapped 2026-11-30,
# resources/charter-onboarding-map.md). Every step left of Owner Submit; Badge
# comes after, as on AT&T. Upload Documents is done when none of its REQUIRED
# pills (Photo, Background Check, Government ID, Privacy Notice) is red -- the
# optional ones render grey and never count.
CHARTER_READY = ("4b compliance", "background check", "upload documents",
                 "phone verify", "email verify", "charter communications",
                 "data security and integrity training")


def charter_ready(headers: List[str], cells: List[dict]) -> tuple:
    """(state, gaps) for one Charter View Progress row.

    state: 'already' (Owner Submit reads Review in Progress / Approved),
    'rejected' (the campaign sent it back -- a person's job), 'ready' (every
    step in CHARTER_READY is done), 'not_ready' (gaps names what is open), or
    'unknown' (a column could not be found -- no opinion, never a press)."""
    heads = [_h(x) for x in headers]

    def col(want):
        for i, h in enumerate(heads):
            if h.startswith(want):
                return i
        return None

    o = col("owner submit")
    if o is not None and o < len(cells):
        t, h = cells[o].get("text", ""), cells[o].get("html", "")
        if owner_submit_rejected(cells[o]):
            return "rejected", ["Owner Submit was sent back: " + (t or "").strip()]
        if owner_submitted_cell(t, h):
            return "already", []
    gaps = []
    for want in CHARTER_READY:
        i = col(want)
        if i is None or i >= len(cells):
            return "unknown", [f"{want} (column not found)"]
        t, h = cells[i].get("text", ""), cells[i].get("html", "")
        if want == "upload documents":
            ok = "label-danger" not in (h or "").lower() and "photo" in (t or "").lower()
        else:
            ok = cell_done(t, h)
        if not ok:
            gaps.append(headers[i].replace("\n", " ").strip())
    return ("ready", []) if not gaps else ("not_ready", gaps)

