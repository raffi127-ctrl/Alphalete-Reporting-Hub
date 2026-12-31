"""Upload a finished headshot to the rep's OwnerVille profile.

Megan's click-path (2026-08-23, walked through with screenshots):
  v2.ownerville.com -> Onboard -> View Progress (index.cfm?p=201)
  -> campaign dropdown top-left (a rep lives under ONE campaign, so we try
     each option until the name matches)
  -> search bar top-right, search the name
  -> if no match: flip "Filter by Activation Date" to "Show All", search again
  -> Edit under the rep's name -> "<Name> - Set Status" modal
  -> UPLOAD DOCUMENTS section -> row "Photo / Image / Required: Yes"
  -> Upload (a file chooser; patchright feeds the file directly, no OS dialog)
  -> the Action cell flips to "Uploaded" (+ Remove) = success signal
  -> Save Changes (required — the upload alone isn't saved).

The progress table's "Upload Documents" column already shows a Photo pill:
green "✓ Photo" = a photo is on file (we SKIP those — never overwrite what an
admin uploaded), orange = missing. That pill is also the after-save verify.

Login: the shared ownerville storage_state via ownerville_session() — never a
fresh Turnstile login. Own browser profile so this never collides with the
tracker screenshots on Lucy 3 (separate profiles don't block each other).

    # find the rep, report the pill state, change NOTHING:
    python -m automations.headshots.ov_upload --name "Ahna Vanmeter" --dry-run

    # real upload (one rep, one file):
    python -m automations.headshots.ov_upload --name "First Last" --file out.png
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

# View Progress is p=201, but a bare p=<id> BOUNCES TO WELCOME — every OV
# page URL needs the session's rqst token appended (the trap b2b_dispositions/
# total_knocks/car_rides all document). find_rep builds the URL at runtime.
VIEW_PROGRESS_P = 201

# THE TABLE'S search box -- never `input[type='search']:visible` bare. By
# 11/18 evening OwnerVille had added a "Search menu" box to the sidebar
# (.ovui-navsearch-box), also type=search and FIRST in the page, so `.first`
# typed every name into the menu: Lucy 3's 11/19 passes searched 19 people and
# found none, and Raf's owner submit timed out. DataTables' own box is the one
# inside .dataTables_filter, carrying aria-controls=<table id>.
OV_TABLE_SEARCH = (".dataTables_filter input[type='search']:visible, "
                   "input[type='search'][aria-controls]:visible")

# Own profile — never the shared one (profile-lock wedge, 2026-08-19).
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / ".browser_profile_headshots")


class OVUploadError(RuntimeError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _campaign_select(page):
    """The campaign dropdown top-left (RES-AT&T, ...). The page also carries
    HIDDEN selects (e.g. an address-form select#state, which the first probe
    run grabbed and hung on) — so only a VISIBLE select counts."""
    # WAIT FOR THE RELOAD FIRST, same as the search box next door. Changing
    # campaign and Show All both reload the whole View Progress page, and on a
    # big office that reload outlasts 20s -- a page mid-reload has no select
    # yet, so the wait dies on "waiting for navigation to finish" rather than
    # on anything being wrong (2026-11-16, the evening eight of Raf's owner
    # submits were lost to exactly that sentence at the sibling call).
    #
    # NOT JUST THE FIRST VISIBLE SELECT (2026-11-23). OwnerVille added an
    # owner switcher ("Maxamad Aden (23066 - Maximal Management, Inc.)", 97
    # options) ABOVE the campaign dropdown -- same week as the sidebar search
    # box that broke _search_box on 11/19. `.first` grabbed it, and digi_docs
    # refused 12 new starts with "campaign 'RES-AT&T' matched 0 of 97".
    # Pick the visible select that LOOKS like the campaign list; skip the
    # owner switcher and DataTables' page-length box (10/25/50/100).
    _wait_loaded(page)
    page.locator("select:visible").first.wait_for(state="visible",
                                                  timeout=60000)
    sels = page.locator("select:visible")
    for i in range(sels.count()):
        cand = sels.nth(i)
        try:
            opts = cand.locator("option").all_inner_texts()
        except Exception:                                   # noqa: BLE001
            continue
        if _looks_like_campaigns(opts):
            return cand
    return sels.first        # nothing recognisable: old behaviour, and
                             # _select_campaign still refuses a bad match


_OWNER_OPTION = re.compile(r"\(\s*\d{3,}\s*-\s*")   # "Name (23066 - Co.)"


def _looks_like_campaigns(options) -> bool:
    """True for the campaign dropdown's options, False for the owner switcher
    or the page-length box. Plain text rules, no OV ids to go stale."""
    opts = [o.strip() for o in options if o and o.strip()]
    if not opts:
        return False
    if sum(1 for o in opts if _OWNER_OPTION.search(o)) * 2 > len(opts):
        return False                                    # owner switcher
    if all(o.isdigit() or o.lower() == "all" for o in opts):
        return False                                    # 10 / 25 / 50 / All
    return True


def _search_box(page):
    """DataTables' search input top-right of the progress table."""
    # A page MID-RELOAD has no search box yet. Show All and a campaign change
    # now reload the whole View Progress page (2026-11-16: "&showViewRange=0"),
    # and on a big office that reload outlasts 20s -- every new start in Raf's
    # owner submit died here with "waiting for navigation to finish". Let the
    # reload land first, then give the box a real wait.
    _wait_loaded(page)
    box = page.locator(OV_TABLE_SEARCH).first
    box.wait_for(state="visible", timeout=60000)
    return box


# THE TABLE HAS TO ANSWER BEFORE "NOT FOUND" MEANS ANYTHING (2026-11-30).
# View Progress is server-side DataTables. That morning it took 20-30s to draw
# its first rows and ~10-20s to answer each search, while find_rep gave every
# probe 8s. So it read an EMPTY table, called real people "not found", and the
# Digi Docs send pass "added" them again instead of sending -- 17 of Raf's
# showed-up new starts in one afternoon (Addison Ragosino among them, who had
# already SIGNED). These read the table's own draw state instead of guessing.
_TABLE_STATE_JS = """() => {
  const info = (document.querySelector('.dataTables_info') || {}).innerText || '';
  const proc = document.querySelector('.dataTables_processing');
  const busy = !!(proc && proc.offsetParent !== null
                  && getComputedStyle(proc).display !== 'none');
  let draw = -1, search = null, pending = false;
  try {
    const dt = jQuery(jQuery.fn.dataTable.tables()[0]).DataTable();
    const s = dt.settings()[0];
    draw = s.iDraw; search = dt.search();
    // serverSide: iDraw goes up when the request is SENT, so "answered" also
    // needs the request itself to have come back.
    pending = !!(s.jqXHR && s.jqXHR.readyState !== 4);
  } catch (e) {}
  return {info, busy: busy || pending, draw, search};
}"""

#: How long one search probe may take to come back. Generous on purpose: a
#: probe that answers early returns early, and only a real miss pays for it.
SEARCH_ANSWER_MS = 45000
#: How long the table may take to draw its first rows after a (re)load.
TABLE_READY_MS = 60000


def _table_state(page) -> dict:
    """The table's info line, busy flag, draw counter and search term. Runs in
    the PAGE's own context (isolated_context=False) because jQuery lives
    there. {} when it cannot be read -- the callers treat that as "not yet"."""
    try:
        return page.evaluate(_TABLE_STATE_JS, isolated_context=False) or {}
    except Exception:                                       # noqa: BLE001
        return {}


def _wait_table_ready(page, timeout_ms: int = TABLE_READY_MS) -> bool:
    """Wait until the progress table has drawn ("Showing ... entries"). A
    search typed before that is dropped or answered against nothing."""
    waited = 0
    while waited < timeout_ms:
        st = _table_state(page)
        if "entries" in (st.get("info") or "").lower() and not st.get("busy"):
            return True
        page.wait_for_timeout(500)
        waited += 500
    return False


def wait_table_answer(page, probe: str, before: dict,
                      timeout_ms: int = SEARCH_ANSWER_MS) -> bool:
    """True once the DataTable on this page has ANSWERED a search for `probe`
    (typed after `before = _table_state(page)` was read); False on timeout.
    Shared by every OwnerVille table search -- View Progress here, the Sales
    Reps list in bg_check_sync.ov_name_sync._search_rows."""
    waited = 0
    while waited <= timeout_ms:
        page.wait_for_timeout(500)
        waited += 500
        st = _table_state(page)
        if st.get("busy"):
            continue
        draw, was = st.get("draw", -1), before.get("draw", -1)
        if draw >= 0 and was >= 0:
            if (draw > was and (st.get("search") or "").strip().lower()
                    == probe.strip().lower()):
                page.wait_for_timeout(500)          # let the rows paint
                return True
        elif (st.get("info") and st.get("info") != before.get("info")
              and waited >= 8000):
            return True
    return False


def _wait_search_answered(page, name: str, probe: str, before: dict,
                          timeout_ms: int = SEARCH_ANSWER_MS, *,
                          employee_id: str | None = None,
                          why: dict | None = None):
    """This person's row, or None once the table has ANSWERED `probe`.

    Answered = the table's own search term is `probe`, a draw has happened
    since we typed, and it is not still fetching. Where jQuery cannot be read
    (draw stays -1), fall back to the info line changing -- weaker, so it
    still gets the full wait before a miss is believed."""
    waited = 0
    while waited <= timeout_ms:
        page.wait_for_timeout(500)
        waited += 500
        row = _rep_row(page, name, debug=False,
                       employee_id=employee_id, why=why)
        if row is not None:
            return row
        st = _table_state(page)
        if st.get("busy"):
            continue
        draw, was = st.get("draw", -1), before.get("draw", -1)
        if draw >= 0 and was >= 0:
            if (draw > was and (st.get("search") or "").strip().lower()
                    == probe.strip().lower()):
                page.wait_for_timeout(500)          # let the rows paint
                return _rep_row(page, name, debug=False,
                                employee_id=employee_id, why=why)
        elif (st.get("info") and st.get("info") != before.get("info")
              and waited >= 8000):
            return _rep_row(page, name, debug=False,
                            employee_id=employee_id, why=why)
    return None


def _wait_loaded(page, timeout: int = 120000) -> None:
    """Wait for the page's LOAD event -- not networkidle, which OwnerVille
    never reaches (it keeps a background connection open)."""
    try:
        page.wait_for_load_state("load", timeout=timeout)
    except Exception:                                       # noqa: BLE001
        pass


def _rep_row(page, name: str, *, debug: bool = False,
             employee_id: str | None = None, why: dict | None = None):
    """The table row containing `name` (case-insensitive, any cell).

    Probe #5 (2026-08-23) proved reading only the FIRST td misses real reps
    — DataTables likes a hidden control column up front. has_text matches
    the name anywhere in the row instead.

    WHITESPACE BETWEEN THE NAMES IS OPTIONAL (2026-11-17, James Turnage).
    The pattern used to demand at least one space between the parts. His
    Charter row renders the name as "James<br>Turnage", and a <br> puts
    NOTHING into the text this matches against — the row reads "JamesTurnage"
    — so the pattern could not hit him however many campaigns were walked.
    inner_text() DOES turn that <br> into a newline, which is why every debug
    line showed "james turnage" with a space while the match kept failing.
    Allowing ZERO spaces reads both shapes.

    TWO ROWS IS NOT A MATCH (Megan 2026-08-31). This used to return
    `rows.first` whenever anything matched, so two reps sharing a name meant
    the bot silently picked one — and what it picks a row for is opening Set
    Status and GENERATING A BUNDLE, which mails a nine-document contract and
    cannot be unsent. The directory really does hold twins: two Nathan Sanchez,
    different people, four weeks apart in start date. The add path already
    refused that case; this one quietly did not.

    So: exactly one match is a match. More than one is answered by
    `employee_id` — OV writes the id into the row as "Name (9447431)" — and
    without one it is a refusal, returning None so the caller reports a skip
    rather than acting on a guess. The refusal is also written into `why`
    (why["ambiguous"] = the rows' ids), so find_rep can STOP instead of
    reading "refused" as "not here" and walking on to another campaign.

    AN ID, WHEN GIVEN, IS REQUIRED — even of a lone row (2026-11-30, Jone
    Williams). A human names the id because the name alone went wrong; a single
    same-named row on some other campaign is exactly the wrong one.
    """
    parts = [p for p in name.split() if p]
    if not parts:
        return None
    pat = re.compile(r"\s*".join(re.escape(p) for p in parts), re.I)
    rows = page.locator("tbody tr").filter(has_text=pat)
    n = rows.count()
    if employee_id and n:
        eid = str(employee_id).strip()
        byid = rows.filter(has_text=re.compile(r"\b" + re.escape(eid) + r"\b"))
        if byid.count() == 1:
            if debug or n > 1:
                print(f"    {n} row(s) named {name!r} — took employee id {eid}")
            return byid.first
        if n > 1:
            _note_twins(rows, name, why,
                        f"employee id {eid} matched {byid.count()} of them")
        return None
    if n == 1:
        return rows.first
    if n > 1:
        _note_twins(rows, name, why, "no employee id was given")
        return None
    if debug:
        print(f"    (no row matched — {_sample_rows(page)})")
    return None


def _note_twins(rows, name: str, why: dict | None, detail: str) -> None:
    """Record (and say once) that `name` is more than one OwnerVille profile.

    The search loop calls _rep_row every half second, so the line is printed
    the first time only -- Jone Williams' run printed it 40 times."""
    first = why is None or "ambiguous" not in why
    if first:
        print(f"    AMBIGUOUS {name!r}: {rows.count()} rows share this name "
              f"and {detail} — refusing to guess")
    if why is None:
        return
    try:
        texts = rows.all_inner_texts()
    except Exception:                                       # noqa: BLE001
        texts = []
    ids = [m.group(1) for t in texts
           for m in [re.search(r"\((\d{5,})\)", t or "")] if m]
    why["ambiguous"] = ids or [f"{rows.count()} rows"]


# --- typo-tolerant name matching ----------------------------------------------
# Admins type these names by hand in Slack, so "Crenshawe" / "Thomes" happen.
# But a WRONG match uploads someone's face onto another rep's profile, and the
# table really does hold near-twins (Ana Gonzalez vs Ana Griffin). So: forgive
# typos, and REFUSE to guess when two candidates are close — an ambiguous case
# is reported for manual handling instead (Megan 2026-08-24).
_MIN_SCORE = 0.86        # below this, not the same person
_MIN_MARGIN = 0.06       # winner must beat the runner-up by this much
# A campaign the office does not work (the widened walk, see find_rep) gets a
# HIGHER bar: the person we want may not be in that table at all, so a near
# miss there is likelier to be a stranger than a typo. A real typo still
# lands ("James Turnag" for James Turnage scores 0.95); a different person
# does not ("James Turner", ~0.88).
_MIN_SCORE_OTHER = 0.93

# What the table calls each row's person. NOT "the row's first line": the
# columns are not the same on every campaign -- on Raf's Charter
# Communications - D2D the first line is the EMPLOYEE ID, so this read
# '9576433' as somebody's name and every score computed against it was
# meaningless (2026-11-17, James Turnage). Pick the first cell that looks like
# a person instead: has a letter, is not an id, not an email, not one of the
# table's own control words. Keep the WHOLE cell with its line breaks
# flattened to spaces -- that campaign writes the name as "James<br>Turnage",
# so a first-line read gives the bare first name.
_ROW_NAMES_JS = """() => {
    const JUNK = /^(edit|action|remove|uploaded|upload|photo|view|select|roadmap|yes|no|n\\/a|pending|submitted)$/i;
    const looksLikeName = t => /[A-Za-z]/.test(t) && !t.includes('@')
        && !/^[\\d().\\s-]+$/.test(t) && !JUNK.test(t.replace(/\\s+/g, ' ').trim());
    return [...document.querySelectorAll('tbody tr')].map(tr => {
        const flat = t => (t || '').replace(/\\s+/g, ' ').trim();
        const cells = [...tr.querySelectorAll('td')]
            .map(td => flat(td.innerText)).filter(Boolean);
        const pool = cells.length ? cells
            : (tr.innerText || '').split('\\n').map(flat).filter(Boolean);
        const named = pool.find(looksLikeName);
        return named || '';
    });
}"""


def _name_key(s: str) -> str:
    """Lowercase, drop punctuation/suffixes, collapse spaces."""
    s = re.sub(r"\(.*?\)", " ", s or "")            # strip the (9445955) id
    s = re.sub(r"[^A-Za-z ]", " ", s).lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _name_score(want: str, got: str) -> float:
    """0-1 similarity between a submitted name and a table name."""
    from difflib import SequenceMatcher
    a, b = _name_key(want), _name_key(got)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    at, bt = a.split(), b.split()
    # Every submitted token close to some table token (covers middle names
    # and extra surnames: "Raymond Carriere" vs "Raymond Joseph Carriere Jr").
    if at and all(
            any(SequenceMatcher(None, x, y).ratio() >= 0.88 for y in bt)
            for x in at):
        return 0.95
    # The other way round: a nickname or middle name in the CAPTION that the
    # table doesn't carry -- "Jesus Jay Ortiz" for OwnerVille's "Jesus Ortiz"
    # (2026-12-07, scored 0.85 and came back "not found"). Every table token
    # is in the caption AND first and last agree, so "Jay Ortiz" is not
    # forgiven as "Jesus Jay Ortiz". The margin rule still refuses twins.
    if len(bt) >= 2 and len(at) > len(bt) and \
            SequenceMatcher(None, at[0], bt[0]).ratio() >= 0.88 and \
            SequenceMatcher(None, at[-1], bt[-1]).ratio() >= 0.88 and \
            all(any(SequenceMatcher(None, y, x).ratio() >= 0.88 for x in at)
                for y in bt):
        return 0.94
    # Same tokens in a different order ("Crenshaw Thomas").
    if sorted(at) == sorted(bt):
        return 0.97
    return SequenceMatcher(None, a, b).ratio()


def _spelling_score(want: str, cell: str) -> float:
    """_name_score on the PERSON'S NAME in a table cell, for forgiving a typo.

    The RES-AT&T cell also holds the id and the row's action menu, and scoring
    that whole string sank a real typo: "Myrthala Hernandez" was the only row
    for "Hernandez" -- Myrathal Hernandez -- and still came back not found
    (2026-12-28). With the menu gone short names score high on their shared
    surname alone, so the first and the last name must EACH be a near spelling:
    Ana Cruz is not Diana Cruz, Maria Lopez is not Mario Lopez."""
    from difflib import SequenceMatcher
    got = _bare_name(cell)
    score = _name_score(want, got)
    a, b = _name_key(want).split(), _name_key(got).split()
    if not a or not b or any(
            max(SequenceMatcher(None, x, y).ratio() for y in b) < 0.85
            for x in (a[0], a[-1])):
        return min(score, 0.80)
    return score


def _fuzzy_row(page, name: str, *, verbose: bool = True,
               min_score: float = _MIN_SCORE, why: dict | None = None):
    """Best typo-tolerant row match, or None. Returns (row, matched_name).

    Refuses to return an ambiguous winner — two near-equal candidates mean
    a human decides, never the bot. `min_score` is raised by the caller on a
    campaign the office does not work (see _MIN_SCORE_OTHER)."""
    try:
        names = page.evaluate(_ROW_NAMES_JS)
    except Exception:
        return None, None
    scored = sorted(
        ((_spelling_score(name, n), i, n) for i, n in enumerate(names) if n),
        reverse=True)
    if not scored:
        return None, None
    best, idx, got = scored[0]
    runner = scored[1][0] if len(scored) > 1 else 0.0
    if best < min_score:
        if verbose and best >= 0.75:
            print(f"    closest on this campaign: {got!r} ({best:.2f}) — "
                  f"under the {min_score:.2f} bar, not treating it as them")
        return None, None
    if best - runner < _MIN_MARGIN:
        if verbose:
            print(f"    AMBIGUOUS {name!r}: {got!r} ({best:.2f}) vs "
                  f"{scored[1][2]!r} ({runner:.2f}) — refusing to guess")
        if why is not None:
            why.setdefault("ambiguous", [got, scored[1][2]])
        return None, None
    got = _bare_name(got)
    if verbose and best < 1.0:
        print(f"    fuzzy-matched {name!r} -> {got!r} ({best:.2f})")
    return page.locator("tbody tr").nth(idx), got


def _bare_name(t: str) -> str:
    """Just the person's name out of a table cell. RES-AT&T's name cell also
    holds the employee id and the row's action menu -- "Creighton Johnson
    (9615393) Edit Action Roadmap - Remove Sales Rep ..." -- and that whole
    string, used as the name, made the Set Status check refuse his own window
    (2026-12-14: typed "Creigton", matched by spelling, then stopped)."""
    import re as _re
    cut = _re.split(r"\s*\(\d+\)|\s+(?:Edit|Action)\b", t or "", maxsplit=1)[0]
    return " ".join(cut.split()) or (t or "")


def _row_name(row) -> str:
    """The person's own name on ONE table row, or ""."""
    try:
        js = _ROW_NAMES_JS.replace("[...document.querySelectorAll('tbody tr')]",
                                   "[row]").replace("() =>", "(row) =>", 1)
        return _bare_name(row.evaluate(js)[0])
    except Exception:                                       # noqa: BLE001
        return ""


def _full_name(row, typed: str) -> str:
    """The name OwnerVille has when `typed` is a shorter way of writing it.

    "Alan Avila" finds Alan Avila De La Cruz's row, and then his own Set Status
    window was refused for not being titled "Alan Avila" (2026-12-28, and
    Jonathan Sandall-Ramos the same afternoon). Only when every word typed is a
    whole word of the row's name, in order, starting with the same first name;
    anything else keeps the typed name, so the window check refuses it."""
    got = _row_name(row)
    want, have = _name_key(typed).split(), _name_key(got).split()
    if len(want) < 2 or len(have) <= len(want) or want[0] != have[0]:
        return typed
    left = iter(have)
    return got if all(w in left for w in want) else typed


def _sample_rows(page, limit: int = 3) -> str:
    """A short, SAFE description of what's in the table right now.

    Debug logging must never break a run: the first retry (2026-08-24) died
    inside the old dump when the table re-rendered and .nth(1) hung for 30s.
    Everything here is short-timeout and exception-swallowing."""
    try:
        rows = page.locator("tbody tr")
        n = rows.count()
    except Exception:
        return "couldn't count rows"
    out = []
    for i in range(min(limit, n)):
        try:
            out.append(_norm(rows.nth(i).inner_text(timeout=2000))[:50])
        except Exception:
            out.append("(unreadable)")
    return f"{n} row(s): " + " | ".join(out)


def _miss_rows(page, limit: int = 4) -> str:
    """Every narrowed row in full on a miss -- the 50-character cut landed
    exactly on the spelling in question (2026-11-17, "... edit james turnag"),
    which is the one place a debug line must not stop."""
    try:
        rows = page.locator("tbody tr")
        n = rows.count()
    except Exception:
        return ""
    out = []
    for i in range(min(limit, n)):
        try:
            out.append(_norm(rows.nth(i).inner_text(timeout=2000))[:250])
        except Exception:
            out.append("(unreadable)")
    return " | full: " + " || ".join(out) if out else ""


def _row_names(page, limit: int = 6) -> str:
    """What the table calls each row's person, in full.

    `_sample_rows` cuts at 50 characters of the whole row, which on a miss is
    the one thing it must not do: James Turnage's Charter row read
    "9576433 jamesturnage23@gmail.com edit james turnag" and the cut fell
    exactly where the spelling was in question (2026-11-17). Short-timeout
    and exception-swallowing like everything else in here."""
    try:
        names = [n for n in page.evaluate(_ROW_NAMES_JS) if n]
    except Exception:
        return ""
    if not names:
        return ""
    shown = "; ".join(repr(n) for n in names[:limit])
    if len(names) > limit:
        shown += f" +{len(names) - limit} more"
    return f" names: {shown}"


def _show_all(page) -> None:
    """Flip 'Filter by Activation Date' from Show Last 3 Weeks to Show All.

    The exact-text click missed on the mini (2026-08-23 probe — the label
    text isn't its own exact node), so: the filter is two visible radios,
    Show Last 3 Weeks first and Show All second — check the LAST one.
    Text click stays as the fallback."""
    radios = page.locator("input[type='radio']:visible")
    if radios.count() >= 2:
        target = radios.last
        try:
            already = target.is_checked()
        except Exception:                                   # noqa: BLE001
            already = False
        if not already:
            # ONE click. The radio now RELOADS the page (URL gains
            # "&showViewRange=0"), so check() -- which clicks and then reads
            # the box back -- loses the element to the reload and raises, and
            # the old fallbacks then clicked AGAIN and again, each click
            # restarting the slow Show All load (2026-11-16: 8 of Raf's owner
            # submits timed out "waiting for navigation to finish").
            try:
                target.click(force=True, timeout=5000, no_wait_after=True)
            except Exception:                               # noqa: BLE001
                # The input sits under a styled span -- raw JS as last resort.
                target.evaluate(
                    "el => { el.checked = true;"
                    " el.dispatchEvent(new Event('click',  {bubbles: true}));"
                    " el.dispatchEvent(new Event('change', {bubbles: true})); }")
    else:
        page.get_by_text("Show All").first.click(no_wait_after=True)
    page.wait_for_timeout(1000)     # let the reload START before waiting on it
    _wait_loaded(page)
    page.wait_for_timeout(1500)     # the Show All table is even bigger


def _photo_pill(row) -> str:
    """The row's Upload Documents state: 'uploaded', 'missing', 'unknown'.

    Text alone is NOT enough (2026-08-24): the green state's checkmark is an
    ICON, so inner_text() reads plain "Photo" for both states — which made
    every rep look like they needed a photo. Decide on the pill element's
    COLOR/CLASS instead (OV uses bootstrap-ish success/green vs
    danger/warning/orange), and only fall back to text."""
    try:
        state = row.evaluate(
            """el => {
                 const pills = [...el.querySelectorAll('span,div,button,td')]
                   .filter(n => /(^|\\s)photo(\\s|$)/i.test(
                       (n.textContent || '').trim()));
                 if (!pills.length) return 'unknown';
                 const p = pills[pills.length - 1];
                 const cls = (p.className || '') + ' ' +
                             ((p.parentElement || {}).className || '');
                 const bg = getComputedStyle(p).backgroundColor || '';
                 const m = bg.match(/\\d+/g) || [];
                 const [r, g, b] = m.map(Number);
                 const greenish = (r !== undefined) &&
                                  (g > r + 20) && (g > (b || 0) + 20);
                 const hasIcon = !!p.querySelector('i,svg,.fa,.fas,.glyphicon');
                 if (/success|green/i.test(cls) || greenish) return 'uploaded';
                 if (/danger|warning|orange|red/i.test(cls)) return 'missing';
                 return hasIcon ? 'uploaded' : 'missing';
               }""")
        if state in ("uploaded", "missing"):
            return state
    except Exception:
        pass
    try:
        txt = _norm(row.inner_text(timeout=3000))
    except Exception:
        return "unknown"
    if "✓ photo" in txt or "✓photo" in txt:
        return "uploaded"
    return "missing" if "photo" in txt else "unknown"


def owner_submitted(row) -> dict:
    """The row's "Owner Submit" cell: {'state': submitted|not_submitted|
    unknown, 'text', 'html'}.

    A REDO MAY ONLY REPLACE A PHOTO BEFORE THE OWNER SUBMITS (Megan
    2026-11-09): once the owner has submitted the person, the photo on file is
    the one that went in, and swapping it underneath is not ours to do. Found
    by the column's HEADER, never by position. Anything we can't read is
    'unknown', and a redo treats unknown as submitted -- it refuses."""
    try:
        got = row.evaluate(
            r"""el => {
                 const t = el.closest('table');
                 if (!t) return {state: 'unknown', why: 'no table'};
                 const heads = [...t.querySelectorAll('thead th')]
                   .map(h => (h.textContent || '').trim());
                 const i = heads.findIndex(h => /owner\s*submit/i.test(h));
                 if (i < 0) return {state: 'unknown', why: 'no Owner Submit column'};
                 const c = el.cells[i];
                 if (!c) return {state: 'unknown', why: 'no cell'};
                 const text = (c.textContent || '').trim();
                 const html = (c.innerHTML || '').trim().slice(0, 400);
                 const box = c.querySelector('input[type=checkbox]');
                 const cls = [...c.querySelectorAll('*')].map(n => n.className || '')
                   .join(' ') + ' ' + (c.className || '');
                 let state = 'unknown';
                 if (box) state = box.checked ? 'submitted' : 'not_submitted';
                 else if (/success|green|fa-check|glyphicon-ok/i.test(cls)
                          || /\b(yes|submitted|\d{1,2}\/\d{1,2}(\/\d{2,4})?)\b/i.test(text))
                   state = 'submitted';
                 else if (!text || /^(no|not submitted|pending|-|n\/a)$/i.test(text)
                          || /danger|warning|orange/i.test(cls))
                   state = 'not_submitted';
                 return {state, text, html};
               }""")
        if isinstance(got, dict) and got.get("state"):
            return got
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "why": type(e).__name__}
    return {"state": "unknown"}


def dump_pill(page, row, name: str) -> None:
    """Print the Upload Documents cell markup — the ground truth for how
    OV renders uploaded vs missing. Diagnostic only."""
    try:
        html = row.evaluate(
            """el => [...el.querySelectorAll('td')]
                 .map(td => td.innerHTML.trim())
                 .filter(h => /photo/i.test(h))
                 .join('\\n---\\n').slice(0, 1200)""")
        print(f"    [pill markup for {name}]\n{html or '(no photo cell)'}")
    except Exception as e:  # noqa: BLE001
        print(f"    (couldn't dump pill markup: {type(e).__name__})")


def _search_probes(name: str):
    """Short strings to type in the DataTables search, best first.

    Full names filter to zero, so probe with the last name, then 4-char
    prefixes of the last and first name — a typo in the tail ("Crenshawe")
    still narrows the table, and a typo in the last name is covered by the
    first-name prefix."""
    parts = [p for p in name.split() if p]
    if not parts:
        return []
    out, seen = [], set()
    for cand in ([parts[-1], parts[-1][:4]] +
                 ([parts[0], parts[0][:4]] if len(parts) > 1 else [])):
        c = cand.strip()
        if len(c) >= 3 and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def _lucy_rqst(page) -> str:
    """The session token, the way a Lucy reads it. An office's computer
    passes its own rqst instead and never calls this."""
    from automations.b2b_dispositions.capture import capture_rqst
    return capture_rqst(page)


# THE CAMPAIGN HEADSHOTS LOOKS ON (Megan, 2026-11-16: "we should just assume
# headshots are for at&t for now to speed it up").
#
# This used to walk EVERY campaign in the dropdown, because a rep needing a
# photo can legitimately sit on any of them. That cost one page load per
# campaign per person on a job that ticks every five minutes -- and Raf's
# office gained a third campaign on 2026-11-16 (Charter Communications D2D),
# so the walk got longer and gained a new way to match a different rep who
# shares a surname on a campaign this job has no business touching.
#
# An office may still name its own in `ov_program`; this is only the default
# where none is set. A rep genuinely on another campaign now comes back
# not_found, which is LOUD -- the Slack thread says so by name -- rather than
# quietly uploading somebody's photo onto the wrong person's profile.
HEADSHOT_CAMPAIGN = "RES-AT&T"


def _campaign_for(office_key: str = ""):
    """The campaign to look this office's rep up on, as find_rep wants it."""
    want = ""
    if office_key:
        try:
            from automations.office_admin import config as OC
            o = OC.office(office_key)
            want = (getattr(o, "ov_program", "") or "").strip() if o else ""
        except Exception:                                   # noqa: BLE001
            want = ""
    return [want or HEADSHOT_CAMPAIGN]


# ONE OBCL READ PER BATCH, NOT PER PHOTO (Megan 2026-12-14, "headshot uploads
# are taking a long time"). Every photo opened the whole OBCL workbook again
# (3 Sheets calls) just to read one Campaign cell, while Google was refusing
# calls for being too busy all afternoon. A batch of photos is handed over
# within a few minutes, so one read serves it; the copy is dropped after
# OBCL_REREAD_SECONDS so a campaign changed later is still seen.
OBCL_REREAD_SECONDS = 180
_OBCL_CACHE: dict = {}


def _obcl_people():
    import time
    from automations.obcl_ov_sweep import run as sw
    from automations.obcl_ov_sweep import sweep as swp
    got = _OBCL_CACHE.get("people")
    if got is not None and time.monotonic() - _OBCL_CACHE["at"] < OBCL_REREAD_SECONDS:
        return got
    _ws, values = sw._open_tab_alphalete("")
    people = swp.people(values)
    _OBCL_CACHE.update(people=people, at=time.monotonic())
    return people


def _obcl_campaign(name: str):
    """[campaign] for `name` off Alphalete's OBCL Campaign column, or None.

    Megan 2026-11-30 (Stephanie Romero): "we need to read the campaign before
    uploading the headshot". Her photo went up at 8:05 to RES-AT&T -- this
    job's only campaign -- while she is a Spectrum rep, so Charter never got
    it. A Spectrum row is uploaded under Charter, an AT&T (or blank) row under
    RES-AT&T. None -- not on the OBCL, two rows that disagree, or the sheet
    unreadable -- leaves the old behaviour alone."""
    try:
        from automations.digi_docs import namematch
        from automations.obcl_ov_sweep import config as swc
        from automations.obcl_ov_sweep import sweep as swp
        want = namematch.norm(name)
        people = _obcl_people()
        kinds = {p.charter for p in people if namematch.norm(p.name) == want}
        if not kinds:
            # Written another way in Slack than on the OBCL ("Alan Avila" for
            # Alan Avila De La Cruz, 2026-12-28). Same bars as the OwnerVille
            # table: a close name, and nobody else nearly as close.
            best = {}
            for p in people:
                k = namematch.norm(p.name)
                best[k] = max(best.get(k, 0.0), _spelling_score(name, p.name))
            top = sorted(best.items(), key=lambda kv: -kv[1])[:2]
            if top and top[0][1] >= _MIN_SCORE_OTHER and (
                    len(top) < 2 or top[0][1] - top[1][1] >= _MIN_MARGIN):
                kinds = {p.charter for p in people
                         if namematch.norm(p.name) == top[0][0]}
    except Exception:                                       # noqa: BLE001
        return None
    if len(kinds) != 1:
        return None
    return [swc.CHARTER_CAMPAIGN if kinds.pop() else HEADSHOT_CAMPAIGN]


def find_rep(page, name: str, *, verbose: bool = True, campaigns=None,
             rqst: str | None = None, then_rest: bool = False,
             employee_id: str | None = None, why: dict | None = None):
    """Locate the rep across campaigns/filters, tolerating typos.

    Returns (row, campaign, matched_name) or (None, tried_campaigns, None).
    matched_name is what the OV table actually calls them, which can differ
    from what was typed in Slack.

    TWO PROFILES WITH THE NAME STOPS THE WALK (2026-11-30, Jone Williams).
    RES-AT&T held her twice (9597161, 9596747); the refusal to pick one was
    read as "not here", the walk went on, found one "Jone Williams" on Charter
    Communications D2D - SCI and uploaded her photo THERE -- Slack said
    "uploaded ✅", her AT&T profile still had no photo, and the OBCL sweep
    un-ticked the box an hour later. A refusal is an answer, not a miss: the
    walk stops, `why` gets {"ambiguous": [...ids], "campaign": label}, and a
    person picks. `employee_id` (a human read it off OwnerVille) is how they
    pick.

    `campaigns` LIMITS the walk to the campaign labels given, instead of every
    option in the dropdown (Megan 2026-09-07: "we SHOULD only be sending res
    at&t and NOT trying any other campaign"). Default None keeps the full walk
    — headshots wants it, because a rep needing a photo can legitimately sit on
    any campaign.

    Digi Docs must not. It ADDS everyone under RES-AT&T, so that is the only
    campaign its people can be on, and a walk that continues into RES-ENERGYWELL
    and Water – Primo can only do two things: waste two page loads per person on
    a 5-minute tick, or — the real risk — match a DIFFERENT rep who shares a
    surname on a campaign this report has no business touching, and generate
    that person's bundle. Generating is sending; there is no unsend. Narrowing
    the search is what makes "not found" mean "not found where they belong".

    `then_rest` (Megan 2026-11-17, after James Turnage came back "not found"
    off RES-AT&T alone) walks the campaigns given FIRST and then every OTHER
    campaign in the owner's dropdown. The order is the point: the office's own
    campaign is nearly always a hit on the first page load, so the common run
    costs exactly what the pinned walk cost -- only a miss pays for the rest.
    On those extra campaigns a typo is still forgiven -- OwnerVille really
    does hold "James Turnag" for James Turnage -- but at a higher bar
    (_MIN_SCORE_OTHER), because the person we want may not be in that table at
    all, so a near miss there is likelier to be a stranger than a typo. The
    ambiguity guard in _fuzzy_row is unchanged and still refuses near-twins.

    `rqst` is for a caller that already holds the session token -- an ICD's
    own computer (automations/icd_alerts/headshot_jobs.py), which signs in
    with its own login and does not ship the b2b_dispositions reader."""
    why = why if why is not None else {}
    rqst = rqst or _lucy_rqst(page)
    # View Progress renders a huge DataTable (every rep + a pill per column)
    # — the default 30s goto timed out on the mini (2026-08-23 probe). Give
    # it 90s and one retry; the second load is usually warm.
    page.set_default_navigation_timeout(90000)
    url = (f"https://v2.ownerville.com/index.cfm?p={VIEW_PROGRESS_P}"
           f"&rqst={rqst}")
    for attempt in (1, 2):
        try:
            page.goto(url, wait_until="domcontentloaded")
            break
        except Exception:
            if attempt == 2:
                raise
            if verbose:
                print("  view-progress load timed out — retrying once")
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:
        pass                      # the select wait below is the real gate
    sel = _campaign_select(page)
    every = sel.locator("option").all_inner_texts()
    options = list(every)
    if campaigns:
        # Match on the DROPDOWN's own labels, never on the caller's string: the
        # option reads "Water – Primo / RSW B2B" with an en dash and a suffix,
        # and select_option(label=…) needs the label the page actually renders.
        want = {c.strip().lower() for c in campaigns}
        options = [o for o in options
                   if o.strip().lower() in want
                   or any(w in o.strip().lower() for w in want)]
        if not options:
            # Asked for a campaign this dropdown does not offer. Say so rather
            # than silently falling back to walking everything — a silent
            # fallback is how the wrong-campaign bug hid for a morning.
            return None, [f"{'/'.join(campaigns)} (not in this dropdown)"], None
    # (label, is this the office's own campaign?) -- see `then_rest`.
    walk = [(o.strip(), True) for o in options if o.strip()]
    if campaigns and then_rest:
        named = {lbl for lbl, _ in walk}
        walk += [(o.strip(), False) for o in every
                 if o.strip() and o.strip() not in named]
    tried = []
    for label, fuzzy_ok in walk:
        if not label:
            continue
        tried.append(label)
        sel.select_option(label=label)
        # NOT networkidle: OwnerVille never reaches it -- it keeps a background
        # connection open -- so this waited the full default 30s on every
        # campaign of every person and then carried on anyway. The load event
        # is the one that actually fires.
        _wait_loaded(page)
        for widen in (False, True):
            if widen:
                _show_all(page)
            # The table must have drawn before a search means anything.
            _wait_table_ready(page)
            for probe in _search_probes(name):
                box = _search_box(page)
                before = _table_state(page)
                box.fill("")
                # Search a SHORT probe, not the full name (probe #6: the
                # whole "First Last" string filters to zero — the searchable
                # field doesn't hold the display string). Prefixes also let
                # a typo'd tail still narrow the table. Key-by-key: old
                # DataTables filters on keyup, which fill() never fires.
                box.press_sequentially(probe, delay=40)
                # POLL for up to 8s, the loop obcl_ov_sweep.ov_table
                # .lookup_person uses (15 of 15 found, 2026-09-21). The table
                # answers a second or more after the last key, and anything
                # read sooner is the previous search's rows. A fixed 0.9s +
                # one 1.5s retry (the 2026-08-24 re-render fix) called 12 of
                # 14 of raf's new starts "not found in OwnerVille" on 11/18
                # 17:30 -- Mariah Gaines among them, whom the OBCL sweep found
                # at 18:00 -- and "not found" reads as "not ready", so
                # nothing alerted.
                # 8s WAS NOT ENOUGH EITHER (2026-11-30): wait for the table to
                # ANSWER this probe -- see _wait_search_answered.
                row = _wait_search_answered(page, name, probe, before,
                                            employee_id=employee_id, why=why)
                matched = name
                if row is None and not employee_id and not why.get("ambiguous"):
                    # Exact text failed — allow a typo, but never a guess
                    # between near-twins, and only a close one on a campaign
                    # the office does not work. Not with an employee id: the
                    # person was named exactly, a typo match proves nothing.
                    row, got = _fuzzy_row(
                        page, name, verbose=verbose,
                        min_score=_MIN_SCORE if fuzzy_ok else _MIN_SCORE_OTHER,
                        why=why)
                    if row is not None:
                        matched = got or name
                if row:
                    if verbose:
                        print(f"  found {matched!r} under {label}"
                              f"{' (Show All)' if widen else ''}")
                    return row, label, matched
                if why.get("ambiguous"):
                    why["campaign"] = label
                    if verbose:
                        print(f"  STOPPED: more than one {name!r} under "
                              f"{label} ({', '.join(why['ambiguous'])}) — not "
                              f"searching other campaigns; a person picks")
                    return None, tried, None
            if verbose:
                print(f"    ({label}{' / Show All' if widen else ''}: "
                      f"{_sample_rows(page)}{_row_names(page)}"
                      f"{_miss_rows(page)})")
    return None, tried, None


def _click_any(scope, label: str, *, page=None, timeout: int = 12000) -> None:
    """Click a control named `label` inside `scope`, trying every shape OV
    might render it as. The first live run (Thomas Crenshaw, 2026-08-24)
    died on a bare get_by_text click that never resolved — OV renders these
    as <button>/<input value=…>/<a> inconsistently, so try them all, then
    force, then raw JS. On total failure DUMP the scope's HTML so the log
    says what's actually there instead of only that a click timed out."""
    attempts = (
        ("role=button", lambda: scope.get_by_role("button", name=label,
                                                  exact=False)),
        ("role=link", lambda: scope.get_by_role("link", name=label,
                                                exact=False)),
        ("input[value]", lambda: scope.locator(
            f"input[value='{label}' i], input[type='button'][value*='{label}' i]")),
        ("text", lambda: scope.get_by_text(label, exact=True)),
        ("text-loose", lambda: scope.get_by_text(label, exact=False)),
        ("css-contains", lambda: scope.locator(
            f"button:has-text('{label}'), a:has-text('{label}')")),
    )
    for how, build in attempts:
        try:
            loc = build().first
            if not loc.count():
                continue
            try:
                loc.click(timeout=timeout)
            except Exception:
                loc.click(force=True, timeout=5000)
            print(f"    clicked {label!r} via {how}")
            return
        except Exception:
            continue
    # Nothing worked — show the markup so the next run is not a guess.
    try:
        html = scope.evaluate("el => el.outerHTML")[:1500]
    except Exception:
        html = "(couldn't read HTML)"
    print(f"    !! no clickable {label!r} found. Scope HTML:\n{html}")
    raise OVUploadError(f"couldn't click {label!r} — see the HTML dump above")


def upload(name: str, photo: Path | None, *, dry_run: bool = True,
           headless: bool = True, verbose: bool = True,
           replace: bool = False, employee_id: str | None = None) -> dict:
    """Find the rep and upload `photo` to their profile. Returns a result
    dict: {status: uploaded|already_uploaded|not_found|dry_run_found, ...}.

    Never overwrites: a rep whose pill is already green is reported and
    SKIPPED. dry_run stops after locating the rep + reading the pill.

    `replace=True` uploads over a green pill — for a photo that went up
    WRONG (Jordan Jones' crop, 2026-09-28) and has to be corrected. It is
    never the default and never automatic: a human asks for that person by
    name, because the guard is the only thing standing between a good photo
    already on file and whatever this run produces.
    """
    from automations.shared.tableau_patchright import ownerville_session
    campaigns = _obcl_campaign(name)
    if verbose and campaigns:
        print(f"  {name}: OBCL says {campaigns[0]} — uploading there only")
    with ownerville_session(headless=headless, verbose=verbose,
                            profile_dir=PROFILE_DIR) as page:
        return upload_on_page(page, name, photo, dry_run=dry_run,
                              verbose=verbose, replace=replace,
                              employee_id=employee_id, campaigns=campaigns)


def plain_named(photo: Path) -> Path:
    """The photo under a file name of plain letters, digits, spaces and
    hyphens -- a temp copy when its own name has anything else.

    Sa'Vonta Slaughter, 2026-11-30: "Sa'Vonta Slaughter - Headshot.png" went
    into the Upload box twice (tick + retry) and OwnerVille never showed
    "Uploaded" (the link stayed hidden); every name without an apostrophe
    uploaded that day. Office computers already send "<job id> -
    Headshot.png", so only Lucy 3's own uploads (Raf's redos) needed this."""
    stem = re.sub(r"[^A-Za-z0-9 ._-]+", "", photo.stem).strip() or "headshot"
    if stem == photo.stem:
        return photo
    import shutil
    import tempfile
    out = Path(tempfile.mkdtemp(prefix="hs-upload-")) / (stem + photo.suffix)
    shutil.copyfile(photo, out)
    return out


def upload_on_page(page, name: str, photo: Path | None, *,
                   dry_run: bool = True, verbose: bool = True,
                   replace: bool = False, rqst: str | None = None,
                   office_key: str = "",
                   employee_id: str | None = None,
                   campaigns: list | None = None) -> dict:
    """upload(), on a page that is already signed in to OwnerVille.

    `campaigns` (from the OBCL, see _obcl_campaign) pins the search to that
    campaign ONLY: a Spectrum rep not yet on Charter must come back not_found,
    never fall through to RES-AT&T and land there.

    Split out so an ICD's own computer can run the SAME click-path with its
    own login (icd_alerts/headshot_jobs.py) -- one uploader, not a copy: a
    fix here reaches every office machine on its next self-update."""
    why: dict = {}
    row, campaign, matched = find_rep(page, name, verbose=verbose,
                                      rqst=rqst, then_rest=campaigns is None,
                                      campaigns=(campaigns
                                                 or _campaign_for(office_key)),
                                      employee_id=employee_id, why=why)
    if row is None and why.get("ambiguous"):
        # Two profiles carry this name -- a person picks (see find_rep).
        return {"status": "ambiguous", "name": name, "tried": campaign,
                "campaign": why.get("campaign"), "ids": why["ambiguous"]}
    if row is None:
        return {"status": "not_found", "name": name, "tried": campaign}
    if (matched or name) == name and not employee_id:
        matched = _full_name(row, name)
    # What OV calls them, when a typo was forgiven — surfaced so the
    # Slack thread always shows WHO the photo actually went to.
    extra = {"matched_as": matched} if matched and matched != name else {}

    pill = _photo_pill(row)
    if dry_run:
        dump_pill(page, row, name)      # diagnostic on read-only runs
        sub = owner_submitted(row)
        print(f"    [Owner Submit for {name}] {sub}")
        return {"status": "already_uploaded" if pill == "uploaded"
                else "dry_run_found", "name": name,
                "campaign": campaign, "pill": pill,
                "owner_submit": sub.get("state"), **extra}
    if pill == "uploaded" and not replace:
        return {"status": "already_uploaded", "name": name,
                "campaign": campaign, **extra}
    if pill == "uploaded":
        # A redo: only while the owner hasn't submitted them (see
        # owner_submitted). Can't tell = don't touch it.
        sub = owner_submitted(row)
        if sub.get("state") != "not_submitted":
            return {"status": ("owner_submitted" if sub.get("state") == "submitted"
                               else "owner_submit_unknown"),
                    "name": name, "campaign": campaign,
                    "owner_submit": sub, **extra}
        if verbose:
            print(f"  {name}: a photo is already on file — REPLACING it")
    if photo is None or not Path(photo).exists():
        raise OVUploadError(f"photo file missing: {photo}")

    # Edit -> Set Status modal.
    _click_any(row, "Edit", page=page)
    modal = page.locator(".modal:visible, [role='dialog']:visible").filter(
        has_text="Set Status").first
    modal.wait_for(state="visible", timeout=20000)
    # THE WINDOW MUST BE THIS REP'S (2026-12-02, Jeny Madrid Pineda): Jonathan
    # Gomez's headshot ended up on her profile while her own correct headshot
    # never landed. Whatever window is open gets the file and the Save, so it
    # is read by its own title -- "<OV name> - Set Status" -- before anything
    # goes in.
    _require_own_window(modal, matched or name)

    # UPLOAD DOCUMENTS section — expand if collapsed (the Photo row's
    # Upload link is hidden until the section opens).
    photo_row = modal.locator("tr").filter(
        has_text=re.compile(r"\bPhoto\b", re.I)).first
    if not photo_row.is_visible():
        _click_any(modal, "UPLOAD DOCUMENTS", page=page)
        photo_row.wait_for(state="visible", timeout=15000)

    # Upload via the file chooser — never the OS dialog. An <input
    # type=file> in the row is the most direct path; fall back to the
    # chooser event when the input is script-driven.
    # A Photo row that ALREADY says "Uploaded" while the table's pill said it
    # wasn't is a window carrying someone else's upload: the "Uploaded" wait
    # below would pass on it at once and Save would keep their file.
    if not (replace and pill == "uploaded") and _row_says_uploaded(photo_row):
        raise OVUploadError(
            f"{name}: the Photo row already shows Uploaded before anything was "
            "sent -- not this rep's upload; stopped")
    send = plain_named(photo)
    try:
        file_input = photo_row.locator("input[type='file']")
        if file_input.count():
            file_input.first.set_input_files(str(send))
        else:
            with page.expect_file_chooser(timeout=20000) as fc:
                _click_any(photo_row, "Upload", page=page)
            fc.value.set_files(str(send))

        # Success = the Action cell flips to "Uploaded" (Megan's screenshot).
        photo_row.get_by_text("Uploaded", exact=False).first.wait_for(
            timeout=90000)
    finally:
        if send != photo:
            import shutil
            shutil.rmtree(send.parent, ignore_errors=True)
    if verbose:
        print(f"  {name}: photo uploaded — saving")

    _click_any(modal, "Save Changes", page=page)
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:
        pass
    time.sleep(2)

    # Verify: back on the table, the pill should now be green.
    # Verify on the campaign they were FOUND on, not the office default --
    # with the walk widened (then_rest) that is not always the same one.
    row2, _, _ = find_rep(page, name, verbose=False, rqst=rqst,
                          campaigns=[campaign], employee_id=employee_id)
    verified = row2 is not None and _photo_pill(row2) == "uploaded"
    # A GREEN PILL IS NOT THE RIGHT PHOTO (2026-12-02): Jeny's pill went green
    # with Jonathan's headshot behind it. Read back the photo now on the
    # profile and compare it, byte for byte, with the file sent.
    same = None
    if row2 is not None:
        try:
            same = photo_matches(page, row2, matched or name, photo)
        except Exception as e:                              # noqa: BLE001
            print(f"  {name}: photo read-back failed ({type(e).__name__})")
    if same is False:
        return {"status": "wrong_photo", "name": name, "campaign": campaign,
                **extra}
    return {"status": "uploaded", "name": name, "campaign": campaign,
            "verified": bool(verified and same), "replaced": bool(
                replace and pill == "uploaded"), **extra}


def _letters(s: str) -> str:
    """Letters only, lowercase: every way of writing an apostrophe (straight,
    curly, "&#39;", a backslash before it, or left out) reads the same."""
    import html
    return "".join(c for c in html.unescape(s or "").lower() if c.isalpha())


def _window_title(text: str) -> str:
    """The name in front of "- Set Status" on the window's title line, or ''."""
    m = re.search(r"^[^\S\n]*(\S[^\n]*?)\s*-\s*Set Status", text or "", re.I | re.M)
    return " ".join(m.group(1).split()) if m else ""


def _require_own_window(modal, who: str, timeout_s: float = 15) -> None:
    """Wait for the Set Status window to be titled for `who`; refuse if not.

    A name with an apostrophe (2026-12-28: a passed background report refused
    three times) also passes when the WHOLE title has exactly the same letters.
    A shorter, longer or different name is still refused, and the refusal now
    says what the title read."""
    who = _bare_name(who)
    want = re.compile(r"\s+".join(map(re.escape, who.split())) + r"\s*-\s*Set Status",
                      re.I)
    title = ""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            text = modal.inner_text() or ""
            if want.search(" ".join(text.split())):
                return
            title = _window_title(text)
            if _letters(who) and _letters(title) == _letters(who):
                return
        except Exception:                                   # noqa: BLE001
            pass
        time.sleep(0.5)
    # The title goes FIRST: an office's answer keeps only 120 characters.
    raise OVUploadError(f"window reads {title[:40]!r}: the Set Status window "
                        f"open is not {who}'s; stopped")


def _row_says_uploaded(photo_row) -> bool:
    try:
        up = photo_row.get_by_text("Uploaded", exact=True)
        return any(up.nth(i).is_visible() for i in range(up.count()))
    except Exception:                                       # noqa: BLE001
        return False


_DIGEST_JS = """async (href) => {
  const r = await fetch(href, {credentials: 'include'});
  const b = await r.arrayBuffer();
  const d = await crypto.subtle.digest('SHA-256', b);
  return [...new Uint8Array(d)].map(x => x.toString(16).padStart(2, '0')).join('');
}"""


def photo_matches(page, row, who: str, photo) -> bool | None:
    """Open `who`'s Set Status read-only, fetch the Photo on their profile and
    compare its SHA-256 with `photo`'s. True/False; None when it could not be
    read (never a guess). Closes the window without saving."""
    import hashlib
    want = hashlib.sha256(Path(photo).read_bytes()).hexdigest()
    _click_any(row, "Edit", page=page)
    modal = page.locator(".modal:visible, [role='dialog']:visible").filter(
        has_text="Set Status").first
    modal.wait_for(state="visible", timeout=20000)
    try:
        _require_own_window(modal, who)
        photo_row = modal.locator("tr").filter(
            has_text=re.compile(r"\bPhoto\b", re.I)).first
        if not photo_row.is_visible():
            _click_any(modal, "UPLOAD DOCUMENTS", page=page)
            photo_row.wait_for(state="visible", timeout=15000)
        link = photo_row.get_by_text("Uploaded", exact=True).first
        href = link.evaluate("a => a.href")
        if not href:
            return None
        got = page.evaluate(_DIGEST_JS, href)
        if got != want:
            print(f"  {who}: the photo on the profile is NOT the one sent "
                  f"({got[:12]} vs {want[:12]})")
        return got == want
    finally:
        try:
            modal.get_by_role("button", name="Close").last.click(timeout=5000)
        except Exception:                                   # noqa: BLE001
            try:
                page.keyboard.press("Escape")
            except Exception:                               # noqa: BLE001
                pass


def archived_headshot(name: str) -> Path | None:
    """The most recent processed headshot for `name` in output/headshots/.

    Lets the OV leg be retried on its own after a Slack reply has already
    been processed (that reply is marked done and never reprocesses, so the
    photo would otherwise have to be resubmitted)."""
    root = Path(__file__).resolve().parents[2] / "output" / "headshots"
    hits = sorted(root.glob(f"*/{_safe_name(name)} - Headshot.png"))
    return hits[-1] if hits else None


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 '-]", "", name).strip()


def announce(res: dict, *, dry_run: bool = False) -> str | None:
    """Post the outcome of a one-off OV retry into this week's headshot
    thread, so a stale "please upload this one manually" note never stands
    after the upload actually went through (Megan 2026-08-24).

    Posts as whoever this machine is — run it on Lucy 3 so it lands as
    Lucy, like every other message in the thread."""
    from automations.headshots import weekly_thread as wt
    name = res.get("name", "")
    as_who = (f" (matched to *{res['matched_as']}* in OwnerVille)"
              if res.get("matched_as") else "")
    if res.get("status") == "uploaded":
        text = (f":white_check_mark: *{name}* — sorted. The headshot is now "
                f"on their OwnerVille profile{as_who}. The earlier "
                "\u26a0\ufe0f note above is resolved.")
    elif res.get("status") == "already_uploaded":
        text = (f":white_check_mark: *{name}* — confirmed: the headshot is on "
                f"their OwnerVille profile{as_who}. The earlier "
                "\u26a0\ufe0f note above is resolved.")
    else:
        return None
    cl = wt._client()
    anchor = wt.find_week_anchor(cl, wt.CHANNEL_ID)
    if not anchor:
        print("  (no headshot thread this week — nothing to update)")
        return None
    if dry_run:
        print(f"  WOULD post in thread {anchor['ts']}:\n    {text}")
        return None
    cl.chat_postMessage(channel=wt.CHANNEL_ID, thread_ts=anchor["ts"],
                        text=text)
    print(f"  posted the correction in this week's thread ({anchor['ts']})")
    return anchor["ts"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Upload a headshot to OwnerVille.")
    ap.add_argument("--name", required=True, help='rep name, "First Last"')
    ap.add_argument("--file", default=None, help="processed headshot PNG")
    ap.add_argument("--from-archive", action="store_true",
                    help="use the newest processed headshot in output/headshots/ "
                         "for --name (retry the OV leg on its own)")
    ap.add_argument("--dry-run", action="store_true",
                    help="find the rep + report the photo pill, change nothing")
    ap.add_argument("--replace", action="store_true",
                    help="upload OVER a photo already on the profile — only "
                         "for correcting one that went up wrong")
    ap.add_argument("--employee-id", default=None,
                    help="OwnerVille id from the row, e.g. 9597161 -- picks one "
                         "of two same-named profiles (the bot never guesses)")
    ap.add_argument("--headed", action="store_true",
                    help="show the browser (debug)")
    ap.add_argument("--announce", action="store_true",
                    help="post the outcome in this week's headshot thread "
                         "(clears a stale 'upload manually' note)")
    ap.add_argument("--announce-dry", action="store_true",
                    help="print the thread message instead of posting it")
    args = ap.parse_args(argv)
    photo = Path(args.file) if args.file else None
    if photo is None and args.from_archive:
        photo = archived_headshot(args.name)
        if photo is None:
            print(f"no archived headshot for {args.name!r} in output/headshots/")
            return 1
        print(f"using archived headshot: {photo}")
    res = upload(args.name, photo, dry_run=args.dry_run,
                 headless=not args.headed, replace=args.replace,
                 employee_id=args.employee_id)
    print(res)
    if args.announce or args.announce_dry:
        announce(res, dry_run=args.announce_dry)
    if not args.dry_run:
        _record_delivery(res, args.name)
    return 0 if res["status"] in ("uploaded", "already_uploaded",
                                  "dry_run_found") else 1


ONE_REP_REPORT_ID = "headshots_ov_upload_one"
DELIVERED = ("uploaded", "already_uploaded")


def _record_delivery(res: dict, name: str) -> None:
    """Say whether the photo is ON the profile, so the on-demand run closes
    itself (schedule_config verify = manifest). Without it every retry ran
    clean and still sat open in #claudecorrections-and-requests as "nothing
    can confirm it delivered" (2026-12-14). Never breaks the run."""
    try:
        from automations.shared.run_manifest import write_manifest
        st = res.get("status", "")
        who = res.get("name") or name
        if st in DELIVERED:
            write_manifest(ONE_REP_REPORT_ID, ok=True, succeeded=[who],
                           note=f"{who}: photo on the OwnerVille profile ({st})")
        else:
            write_manifest(ONE_REP_REPORT_ID, failed=[who],
                           note=f"{who}: not uploaded ({st or 'no answer'})")
    except Exception as e:                                  # noqa: BLE001
        print(f"  (manifest not written: {type(e).__name__}: {str(e)[:100]})")


if __name__ == "__main__":
    sys.exit(main())
