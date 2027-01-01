"""Write fetched funnel metrics into the mass-report Google Sheet.

Tab handling per office (driven by office-mapping.json):
  - confirmed:    write data; if tab is empty (no funnel structure), first
                  inject the Template Fiber tab's contents, then write data
                  for all historical weeks AS has data for.
  - needs_review: color the tab red so the user knows to map it; do NOT
                  overwrite any data.
  - skip:         ignore entirely (admin/template tabs).

Column header convention: the Sunday at the START of the AS week (the date
shown in AS's weekStart picker). Match by exact date string.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import gspread


def _retry(fn, *args, attempts: int = 6, base_delay: float = 1.5, **kwargs):
    """Retry a Sheets API call on transient errors with exponential backoff.
    Handles 5xx (server errors) and 429 (quota / rate limit). 429 uses a
    longer base wait since the per-minute quota window is 60s."""
    for i in range(attempts):
        try:
            return fn(*args, **kwargs)
        except gspread.exceptions.APIError as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status == 429 and i < attempts - 1:
                # Wait at least 30s for quota window to reset
                wait = max(30, base_delay * (2 ** i)) + random.uniform(0, 5)
                _say_waiting(status, wait, fn, i + 1, attempts)
                time.sleep(wait)
                continue
            # 409 "The operation was aborted": Google dropped the call because
            # another write hit the same sheet, so nothing was applied and it is
            # safe to send again (Lucy 1's poster, 2026-12-12 and 12-29).
            aborted = status == 409 and "aborted" in str(e).lower()
            if ((status and 500 <= status < 600) or aborted) and i < attempts - 1:
                wait = base_delay * (2 ** i) + random.uniform(0, 0.5)
                _say_waiting(status, wait, fn, i + 1, attempts)
                time.sleep(wait)
                continue
            raise


def _say_waiting(status, wait: float, fn, attempt: int, attempts: int) -> None:
    """One line on stderr per Google wait, so a run log shows where its minutes
    went (lucy-cleanup, 2026-12-02: ABP % took 13s for some offices and 80s or
    210s for others, with nothing in the log; these 30s+ quota waits were the
    whole difference). stderr, not stdout: some callers print JSON on stdout
    for a parent to parse. Never raises."""
    try:
        from automations.shared.sheets_retry import say_waiting
        say_waiting(status, wait, fn, attempt, attempts)
    except Exception:                                 # noqa: BLE001
        pass

# Sheet ID resolution order:
#   1. RECRUITING_REPORT_SHEET_ID env var (for ad-hoc overrides)
#   2. ~/.config/recruiting-report/config.json {"spreadsheet_id": "..."}
#   3. Hardcoded fallback below (Megan's test sheet)
import os as _os
_CONFIG_PATH = Path.home() / ".config" / "recruiting-report" / "config.json"

# CAPTAINSHIP — which leader's report this run targets. Default "Raf" keeps
# the existing pipeline byte-identical. Set CAPTAINSHIP=Carlos to switch
# the four config points (sheet ID, master tab, template tab, mapping file)
# to Carlos's B2B report. Only ONE captainship per process — each Hub
# button launches its own subprocess, so they never share module state.
CAPTAINSHIP = (_os.environ.get("CAPTAINSHIP") or "Raf").strip()

# Per-captainship config table. Adding a new captainship = add a row here
# + ship a new office-mapping-<name>.json file. The rest of the module
# reads these constants without caring which captainship is active.
_CAPTAINSHIP_CONFIG = {
    "Raf": {
        "sheet_id_fallback": "1w_KWAmlLfMR4kceaJmz_kyahnVslStTquVkVydysXTE",
        "master_tab":        "Raf Hidalgo",
        "template_tab":      "Template Fiber",
        "mapping_filename":  "office-mapping.json",
    },
    "Carlos": {
        "sheet_id_fallback": "1KLF8diMJ8pwIQWW9IqN7CL288t1l9VGUKxzBcMl8Of4",
        "master_tab":        "Carlos Hidalgo",
        "template_tab":      "B2B Template",
        "mapping_filename":  "office-mapping-carlos.json",
    },
    # Alphalete Org 1on1s - Focus Reports — combo sheet of NDS / B2B / BOX /
    # Retail / JE / Frontier rep tabs spanning both Raf's and Carlos's rosters.
    # No single master tab to sync (Org Recruiting auto-populates via cell
    # formulas). Template picked per-tab from the campaign suffix (NDS → 'NDS
    # Template', B2B → 'B2B Template'); template_tab below is just the default.
    "Alphalete-Org": {
        "sheet_id_fallback": "1C6BLttOSZhs_dREySac19XkxnMl-Ab_sYacNSl2l6AQ",
        "master_tab":        "Org Recruiting",   # formula-driven; runner won't write
        "template_tab":      "NDS Template",     # default; per-campaign selection TBD
        "mapping_filename":  "office-mapping-alphalete-org.json",
    },
    # NDS Program - Focus Report (Rafael 2026-09-22): one '<Owner> - NDS' tab
    # per owner in the NDS tracker, org or not. Recruiting only for the owners
    # whose office AppStream shows us; the rest sit in `skip` and carry a
    # 'No access to this office' note (A22). OPT comes from opt_nds
    # --sheet-id (registry id nds_program_focus), so always run with --no-opt.
    "NDS-Program": {
        "sheet_id_fallback": "1Vu_J7bcSpreIBcsYuAVEQMusL9-RaOSgB65DiKxrYtI",
        "master_tab":        "(no master tab)",  # none on this sheet -> fill_master_row skips
        "template_tab":      "NDS Template",
        "mapping_filename":  "office-mapping-nds-program.json",
    },
}
if CAPTAINSHIP not in _CAPTAINSHIP_CONFIG:
    raise SystemExit(
        f"Unknown CAPTAINSHIP={CAPTAINSHIP!r}; "
        f"valid choices: {sorted(_CAPTAINSHIP_CONFIG)}"
    )
_CFG = _CAPTAINSHIP_CONFIG[CAPTAINSHIP]


def captainship_sheet_id(captainship: str) -> str:
    """The spreadsheet id of ANOTHER captainship's report, resolved the same
    way as this process's own (config override first, shipped id as fallback).

    Exists so a module that fills one captainship's sheet can also write a tab
    that lives on a DIFFERENT one without re-hardcoding the id — the B2B OPT
    step fills Calvin Ribero's B2B tab on Raf's ATT Program - Focus Report
    while every other B2B ICD it serves is on the Alphalete Org sheet. The
    RECRUITING_REPORT_SHEET_ID env var is deliberately NOT honoured here: it
    overrides the ACTIVE captainship only, and letting it hijack a cross-
    captainship lookup would silently redirect the other sheet's writes.
    """
    cfg_entry = _CAPTAINSHIP_CONFIG.get(captainship)
    if cfg_entry is None:
        raise KeyError(
            f"unknown captainship {captainship!r}; "
            f"valid choices: {sorted(_CAPTAINSHIP_CONFIG)}")
    if _CONFIG_PATH.exists():
        try:
            cfg = json.loads(_CONFIG_PATH.read_text())
            cap_key = f"spreadsheet_id_{captainship.lower()}"
            if cfg.get(cap_key):
                return cfg[cap_key].strip()
            if captainship == "Raf" and cfg.get("spreadsheet_id"):
                return cfg["spreadsheet_id"].strip()
        except Exception:
            pass
    return cfg_entry["sheet_id_fallback"]


def _resolve_sheet_id() -> str:
    if env := _os.environ.get("RECRUITING_REPORT_SHEET_ID"):
        return env.strip()
    return captainship_sheet_id(CAPTAINSHIP)

SPREADSHEET_ID = _resolve_sheet_id()
OAUTH_CLIENT_PATH = Path.home() / ".config" / "recruiting-report" / "oauth-client.json"
OAUTH_TOKEN_PATH = Path.home() / ".config" / "recruiting-report" / "oauth-token.json"
# `drive.file` is NARROW on purpose: it reaches only files this app created
# or that somebody explicitly opened with it -- never the rest of Megan's
# Drive. It is here because creating a workbook is a Drive write, and the
# Sheets scope alone answers 403 "insufficient authentication scopes"
# (2026-11-21, making an ICD their own onboarding book). Every office
# enrolling in LucyECO Onboarding needs one, so this is not a one-off.
#
# ADDING A SCOPE INVALIDATES THE TOKEN. The saved one was consented to the
# old list, so it has to be re-authorised once, attended:
#     python -m automations.recruiting_report.sheets_auth
SCOPES = ["https://www.googleapis.com/auth/spreadsheets",
          "https://www.googleapis.com/auth/drive.file"]

MAPPING_PATH = Path(__file__).resolve().parent / _CFG["mapping_filename"]
ALL_OFFICES_PATH = Path(__file__).resolve().parent / "all-offices.json"
# Runner's office picks for tabs whose name matches >1 AppStream office.
# Per-captainship file so Raf's picks don't bleed into Carlos and vice versa.
OFFICE_CHOICES_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "output"
    / f"recruiting_office_choices{'' if CAPTAINSHIP == 'Raf' else '_' + CAPTAINSHIP.lower()}.json"
)
MASTER_TAB = _CFG["master_tab"]
TEMPLATE_TAB = _CFG["template_tab"]
NEEDS_REVIEW_COLOR = {"red": 1.0, "green": 0.0, "blue": 0.0}
UNCATEGORIZED_COLOR = {"red": 0.0, "green": 0.4, "blue": 1.0}

# Per-office tab structure:
#   - row 1 = headers ("OFFICE GOALS", "WE SUNDAY", then weekly Sunday dates from col 3 onward)
#   - col A = office-goals reference values
#   - col B = metric row labels
#   - col C+ = weekly data
# So: scan COLUMN B for labels; find Sunday columns in ROW 1.
LABEL_COLUMN = 2  # column B
HEADER_ROW = 1    # row 1 (1-indexed)

OFFICE_METRIC_TO_ROW_LABEL = {
    "pull":                       ["Sent To Call List - APPS / PULL", "APPS / PULL"],
    "pct_apps_booked_first":      "Retention to Call list",
    "first_booked":               "1ST BOOKED",
    "first_showed":               "1ST SHOWED",
    "pct_first_retention":        "1st Retention",
    "second_booked":              "2ND BOOKED",
    "second_showed":              "2ND SHOWED",
    "pct_second_retention":       "2ND Retention",
    "job_offered":                "Job Offered",
    "pct_job_offered_retention":  "Job Offered Retention",
    "bob":                        "BOB",
    "pct_bob_conversion":         "BOB Conversion",
    "new_starts_scheduled":       "New Starts Scheduled",
    "new_starts_showed":          "New Starts Showed",
    "pct_new_start_retention":    "New Start Retention",
    # Row is being renamed tab by tab (Raf, 2026-11-10): new name first so a
    # relabelled tab still matches; the old name until every tab is moved.
    "removed_from_process_emails": ["Duplicate/Already Interviewed",
                                    "Duplicate / Already Interviewed",
                                    "Removed From Process Emails"],
    "total_applies":              "Total Applies",
    "duplicate_pct":              "Duplicate %",
    "pct_first_showed_booked_2nd":["Retention 1st showed Booked for 2nd", "% of 1st Booked 2nd"],
}

# Master tab Table 6: canonical metric -> row-2 sub-header text within the
# date-block columns. Master tab has a 2-row header (row 1 = date, row 2 =
# metric name).
MASTER_METRIC_TO_HEADER = {
    "pull":                       "Pull",
    "first_booked":               "1st rds booked",
    "pct_apps_booked_first":      "% of apps booked for 1st rd",
    "first_showed":               "1st rds showed",
    "pct_first_retention":        "% 1st rd retention",
    "second_booked":              "2nd booked",
    "second_showed":              "2nd showed",
    "pct_second_retention":       "% 2nd rd retention",
    "job_offered":                "Job offered",
    "pct_job_offered_retention":  "% Job offered retention",
    "bob":                        "BOB",
    "pct_bob_conversion":         "% BOB Conversion",
    "new_starts_scheduled":       "New starts scheduled",
    "new_starts_showed":          "New starts showed",
    "pct_new_start_retention":    "% New start retention",
}

def _all_labels(value):
    """A value in OFFICE_METRIC_TO_ROW_LABEL may be a single string or a list."""
    return [value] if isinstance(value, str) else list(value)


PERCENT_METRICS = {
    k for k, val in OFFICE_METRIC_TO_ROW_LABEL.items()
    if any(
        "%" in label
        or "retention" in label.lower()
        or "conversion" in label.lower()
        or "booked for" in label.lower()
        for label in _all_labels(val)
    )
}


_global_retry_installed = False

# Google Sheets calls this process made, printed once at exit (lucy-cleanup
# step 39, 2026-12-02). With the per-wait lines from _say_waiting, a run log
# shows how many reads a report makes and how long Google made it wait, which
# says which report's reads to cut first. GET = read; anything else = write.
_CALLS = {"reads": 0, "writes": 0}
_calls_reported = False


def _count_call(method) -> None:
    global _calls_reported
    try:
        _CALLS["reads" if str(method).upper() == "GET" else "writes"] += 1
        if not _calls_reported:
            _calls_reported = True
            import atexit
            atexit.register(_report_calls)
    except Exception:                                 # noqa: BLE001
        pass


def _report_calls() -> None:
    """One stderr line at exit. stderr so stdout JSON callers are untouched."""
    try:
        if _CALLS["reads"] or _CALLS["writes"]:
            print("📊 Google Sheets this run: {} reads, {} writes".format(
                _CALLS["reads"], _CALLS["writes"]), file=sys.stderr, flush=True)
    except Exception:                                 # noqa: BLE001
        pass


def _install_global_retry() -> None:
    """Wrap gspread's single HTTP chokepoint so EVERY Sheets call — reads,
    writes, opens — retries transient 429/5xx, not just the calls explicitly
    routed through _retry(). A lone Google 503 ("service unavailable") mid-run
    otherwise crashes the whole report. Retry-only: never alters a request or
    response, no pacing/cache. Idempotent, and stands down if focus_office's
    fuller _ratelimit layer is already wrapping the same chokepoint."""
    global _global_retry_installed
    if _global_retry_installed:
        return
    import gspread.http_client as _hc
    if getattr(_hc.HTTPClient.request, "_sheets_retry_wrapped", False):
        _global_retry_installed = True  # _ratelimit already covers retry
        return
    _orig = _hc.HTTPClient.request

    def _wrapped(self, method, *args, **kwargs):
        # A dropped connection never reaches _retry's APIError branch -- it is
        # requests' ConnectionError/Timeout. On 2026-09-21 one 60s timeout
        # opening the OBCL sheet killed a Digi Docs tick and tagged three people
        # with nobody due. READS only: a write that timed out may have landed,
        # and re-sending an append would add the row twice.
        import requests
        _count_call(method)
        tries = 3 if str(method).upper() == "GET" else 1
        for i in range(tries):
            try:
                return _retry(_orig, self, method, *args, **kwargs)
            except (requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout):
                if i == tries - 1:
                    raise
                time.sleep(5 * (i + 1))

    _wrapped._sheets_retry_wrapped = True  # type: ignore[attr-defined]
    _hc.HTTPClient.request = _wrapped
    _global_retry_installed = True


def _client() -> gspread.Client:
    if not OAUTH_CLIENT_PATH.exists():
        # RuntimeError (not SystemExit) so try/except Exception blocks in
        # dashboard.py catch this gracefully. SystemExit inherits from
        # BaseException, bypasses normal exception handling, and silently
        # halts the Streamlit script — leaves teammates with a blank UI
        # instead of a clear "OAuth credentials missing" message.
        raise RuntimeError(
            f"OAuth client JSON not found at {OAUTH_CLIENT_PATH}. "
            "Ask Megan to share her oauth-client.json + save it there, "
            "then relaunch the hub."
        )
    _install_global_retry()
    # NON-INTERACTIVE auth. gspread.oauth() has a browser FALLBACK: when the
    # stored token can't be used (missing, or a transient refresh failure), it
    # silently pops a Chrome (run_local_server) and blocks forever waiting for a
    # sign-in — in the unattended 4am batch that's a "random Chrome" that stalls
    # every report (2026-07-04). Load + refresh + authorize ourselves instead, and
    # RAISE a clear error rather than open a browser (mirrors gmail/drive/contacts
    # token helpers). The one-time consent still uses gspread.oauth via setup.
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    if not OAUTH_TOKEN_PATH.exists():
        raise RuntimeError(
            f"No Sheets OAuth token at {OAUTH_TOKEN_PATH}. Run the one-time "
            "authorization on this machine (attended — opens a browser, never "
            "in a batch run):  python -m automations.recruiting_report.sheets_auth")
    creds = load_token_credentials()
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            OAUTH_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise RuntimeError(
                "Sheets OAuth token invalid and can't refresh — re-run the "
                "one-time authorization:  "
                "python -m automations.recruiting_report.sheets_auth")
    gc = gspread.authorize(creds)
    # gspread's default is NO timeout: a reply Google never sends blocks the
    # run forever. On 2026-10-01 a bg_check_sync rerun sat 11+ min in one
    # socket read with zero output — and launchd won't start the next hourly
    # run while it lives. 30s to connect, 180s to read: a stall now raises
    # Timeout, which _install_global_retry re-tries for reads.
    try:
        gc.http_client.set_timeout((30, 180))
    except AttributeError:  # older gspread — keep the old (no-timeout) behavior
        pass
    return gc


def load_token_credentials(path=None):
    """This machine's saved Sheets token, asking Google only for the scopes it
    was CONSENTED to.

    WHY (2026-11-21). 37e60f4 added `drive.file` to SCOPES and passed that list
    here. A refresh that asks for a scope the token never consented to is
    refused outright: RefreshError `invalid_scope` (proven against the live
    endpoint the same evening). So every Lucy whose token predates the change
    lost ALL Sheets access the next time its hourly access token expired:
    Lucy 2 and Lucy 4 went silent at 17:06-17:08, their queue pollers included,
    and Lucy 1 / Lucy 3 would have followed before the 4am batch.

    Loading with no scope list makes google-auth use the token's own `scopes`
    field: an old token keeps working with the Sheets scope it has, and one
    re-consented through sheets_auth (which still asks for SCOPES) gets
    drive.file too. Creating a workbook still needs that re-consent on the
    machine doing it, which is the correct, narrow failure.
    """
    from google.oauth2.credentials import Credentials
    return Credentials.from_authorized_user_file(str(path or OAUTH_TOKEN_PATH))


# Opened workbooks, by key. Each open costs a fetch_sheet_metadata round trip,
# and pages open the same few workbooks over and over: profiling one sales
# board render caught 21 of them, 229 seconds of a 267 second page, because
# Google's metadata endpoint was answering in ~11s. The handle is reusable —
# every actual READ still goes to the network — so the only thing cached is
# "which tabs does this workbook have", and a short TTL keeps a tab added
# mid-session from staying invisible for long.
_BOOK_TTL = 300
_BOOKS: dict = {}


def open_by_key(key, client=None):
    """Open a spreadsheet by key WITH 429/5xx retry, reusing a recent handle.

    The initial open fetches sheet metadata — a Sheets call that ISN'T
    otherwise wrapped in _retry, so a transient quota/rate-limit (429) at open
    time would crash the whole run (all Hubs share one Google account, so
    simultaneous runs can hit the per-minute read quota). Route every report's
    sheet-open through this."""
    import time

    if client is None:
        hit = _BOOKS.get(key)
        if hit and time.time() - hit[0] < _BOOK_TTL:
            return hit[1]
    sh = _retry((client or _client()).open_by_key, key)
    _memo_worksheets(sh)
    if client is None:
        _BOOKS[key] = (time.time(), sh)
    return sh


def _memo_worksheets(sh):
    """Resolve each tab title ONCE per workbook handle.

    gspread's Spreadsheet.worksheet(title) fetches the workbook's metadata
    every call to look the title up, so a page that touches six tabs pays six
    round trips just to name them. Only the LOOKUP is cached — the Worksheet
    object it returns still goes to the network for every read — and only
    successful lookups, so a tab created later can still be found.
    """
    if getattr(sh, "_memo_ws", None) is not None:
        return sh
    cache: dict = {}
    original = sh.worksheet

    def worksheet(title, *a, **k):
        if a or k:
            return original(title, *a, **k)
        if title not in cache:
            cache[title] = original(title)
        return cache[title]

    sh.worksheet = worksheet
    sh._memo_ws = cache
    return sh


def open_sheet():
    return open_by_key(SPREADSHEET_ID)


def worksheet_ci(sh, title: str):
    """Worksheet by title, TOLERANT of case + spacing — returns the real tab.

    gspread's `worksheet()` matches the title byte-for-byte, so a board whose
    tab reads 'Lucy Churn' raises WorksheetNotFound when config says
    'LUCY CHURN' (2026-08-01: Jamis's board, the whole reason this exists).
    Every office board is hand-made from a duplicate, so the casing drifts —
    matching exactly is a per-office landmine that only fires in the 4am run.

    Exact match wins (a board with BOTH spellings keeps today's behaviour);
    otherwise fall back to a case-insensitive, whitespace-collapsed compare and
    return the tab as the SHEET actually spells it. The error message lists the
    real tab names, so the next mismatch is one glance instead of a bisect."""
    try:
        return _retry(sh.worksheet, title)
    except gspread.exceptions.WorksheetNotFound:
        pass

    def _norm(s):
        return " ".join(str(s or "").strip().lower().split())

    want = _norm(title)
    for ws in _retry(sh.worksheets):
        if _norm(ws.title) == want:
            return ws
    raise gspread.exceptions.WorksheetNotFound(
        "no tab {!r} on {!r} (case-insensitive). Tabs: {}".format(
            title, sh.title, ", ".join(w.title for w in sh.worksheets())))


def load_mapping() -> dict:
    return json.loads(MAPPING_PATH.read_text())


# ---------- auto-onboarding new ICD tabs ----------

def _norm_name(s: str) -> str:
    """Lowercase, trim, collapse internal whitespace — for name matching."""
    return " ".join(str(s or "").strip().lower().split())


def _load_office_index() -> Dict[str, list]:
    """{normalized AppStream owner name: [office dict, ...]} from
    all-offices.json. A name maps to >1 office when an owner runs several."""
    index: Dict[str, list] = {}
    try:
        data = json.loads(ALL_OFFICES_PATH.read_text())
    except Exception:
        return index
    for office in data.get("offices", []):
        index.setdefault(_norm_name(office.get("owner", "")), []).append(office)
    return index


def match_tab_to_office(
    tab_name: str, office_index: Dict[str, list], aliases_map: dict
) -> Tuple[Optional[dict], str, list]:
    """Resolve a Sheet tab name to ONE AppStream office. Tries the tab name
    itself plus every alias for it — the alias list is the shared 'ICD
    Aliases' Sheet, which bridges the Sheet tab name and however the person
    is spelled in AppStream. All comparisons ignore case + extra whitespace.

    Returns (office, status, candidates):
      "ok"        -> (office_dict, "ok", [office_dict])
      "ambiguous" -> (None, "ambiguous", [office_a, office_b, ...])
      "no_match"  -> (None, "no_match", [])"""
    norm_tab = _norm_name(tab_name)
    # Candidate names, tab name first; then — for every alias group the tab
    # name belongs to — that group's canonical name + all of its aliases.
    candidate_names: List[str] = [tab_name]
    for canonical, aliases in aliases_map.items():
        group = [canonical] + list(aliases)
        if norm_tab in {_norm_name(g) for g in group}:
            candidate_names.extend(group)

    tried: set = set()
    for cand in candidate_names:
        key = _norm_name(cand)
        if not key or key in tried:
            continue
        tried.add(key)
        hits = office_index.get(key)
        if not hits:
            continue
        if len(hits) > 1:
            return None, "ambiguous", list(hits)
        return hits[0], "ok", list(hits)
    return None, "no_match", []


def load_office_choices() -> Dict[str, str]:
    """{sheet_tab: chosen office_id} — the runner's picks for tabs whose name
    matches more than one AppStream office."""
    try:
        return json.loads(OFFICE_CHOICES_PATH.read_text())
    except Exception:
        return {}


def save_office_choice(tab_name: str, office_id: str) -> None:
    """Persist the runner's office pick for a multi-office tab so the next
    run onboards that tab automatically."""
    choices = load_office_choices()
    choices[str(tab_name)] = str(office_id)
    OFFICE_CHOICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    OFFICE_CHOICES_PATH.write_text(json.dumps(choices, indent=2))


def auto_onboard_tabs(
    sh: gspread.Spreadsheet, mapping: dict, dry_run: bool = False
) -> Dict[str, list]:
    """Match every Sheet tab not yet in the mapping to an AppStream office
    (by name + the shared alias list). Confirmed matches are appended to the
    mapping's 'confirmed' bucket and office-mapping.json is rewritten so the
    match is permanent.

    A tab whose name matches >1 office is left for the runner to resolve in
    the Hub — unless they already picked one (recruiting_office_choices.json),
    in which case it onboards with that office.

    Returns {"onboarded": [entry, ...],
             "ambiguous": [{"tab": name, "candidates": [office, ...]}, ...],
             "unmatched": [tab, ...]}."""
    from automations.focus_office_att import aliases as _al

    categorized = (
        {c["sheet_tab"] for c in mapping["confirmed"]}
        | {n["sheet_tab"] for n in mapping["needs_review"]}
        | {s["sheet_tab"] for s in mapping["skip"]}
        | {s["sheet_tab"] for s in mapping.get("sales_only", [])}
    )
    office_index = _load_office_index()
    try:
        aliases_map = _al.load_aliases()
    except Exception:
        aliases_map = {}
    choices = load_office_choices()

    onboarded: list = []
    ambiguous: list = []
    unmatched: list = []
    for ws in sh.worksheets():
        if ws.title in categorized:
            continue
        office, status, candidates = match_tab_to_office(
            ws.title, office_index, aliases_map)
        if status == "ambiguous":
            # Honor a pick the runner already made in the Hub.
            chosen = str(choices.get(ws.title, ""))
            picked = next(
                (c for c in candidates
                 if str(c.get("office_id")) == chosen), None)
            if picked:
                office, status = picked, "ok"
            else:
                ambiguous.append({"tab": ws.title, "candidates": candidates})
                continue
        if status == "ok":
            entry = {
                "sheet_tab": ws.title,
                "office_id": office["office_id"],
                "as_owner": office.get("owner", ws.title),
                "as_company": office.get("company", ""),
                "confidence": 1.0,
                "auto_onboarded": True,
            }
            mapping["confirmed"].append(entry)
            onboarded.append(entry)
        else:
            unmatched.append(ws.title)

    if onboarded and not dry_run:
        mapping["confirmed_count"] = len(mapping["confirmed"])
        MAPPING_PATH.write_text(json.dumps(mapping, indent=2))
    return {"onboarded": onboarded, "ambiguous": ambiguous, "unmatched": unmatched}


def opt_source_tabs(mapping: dict, source: str) -> set:
    """Sheet tabs whose OPT block is filled by a pipeline OTHER than this
    captainship's own — marked `"opt_source": "<source>"` on their mapping
    entry, in whatever bucket they currently sit in.

    Calvin Ribero is the first: his tab on the ATT Program - Focus Report was
    cut from Carlos's 'B2B Template' and is filled by the B2B OPT step
    (alphalete_org_report.opt_b2b), whose six views are org-wide. Raf's OPT
    phase must leave it alone — the ATT/INT/Metrics crosstabs are residential
    and carry no B2B owner, so running it over that tab writes nothing and
    reports a bogus '[gap] … check the ICD Aliases sheet' every single week.
    """
    tabs = set()
    for bucket in ("confirmed", "sales_only", "needs_review", "skip"):
        for entry in mapping.get(bucket, []) or []:
            if (entry.get("opt_source") or "").strip().lower() == source:
                tabs.add(entry["sheet_tab"])
    return tabs


def promote_visible_sales_only(mapping: dict, dry_run: bool = False) -> List[dict]:
    """Move `sales_only` tabs that have BECOME visible in AppStream into
    `confirmed`, so their recruiting half starts filling on its own.

    A `sales_only` entry means "Tableau has this ICD but AppStream (under this
    login) does not", so only the OPT half of its tab fills and rows 2-23 stay
    blank. That is usually a PENDING VISIBILITY REQUEST, not a permanent state —
    Amos White Jr, 2026-08-17. Without this, the day Smart Circle / eStream grant
    the access nothing happens: `auto_onboard_tabs` only considers tabs that are
    in NO bucket, and `sales_only` counts as categorized, so the tab would sit
    there half-filled until a human noticed and edited the mapping by hand.

    OPT-IN per entry, via `"promote_when_visible": true`. Entries without the
    flag are left alone on purpose: Salik Mallick and Jesus Hawthorne are
    `sales_only` because they genuinely don't recruit, and silently flipping
    those the moment a name happens to match an office would be a surprise.

    Call this AFTER the office list has been refreshed live from AppStream — the
    point is to react to a NEW office, and `all-offices.json` is a cache
    (list_all_offices.refresh_offices_from_page, run.py step 2).

    Mutates `mapping` in place and rewrites the mapping file. Returns the
    promoted entries, each with `promoted_from_sales_only: True` so the caller
    knows to backfill their recruiting history rather than just this week."""
    pending = [e for e in mapping.get("sales_only", [])
               if e.get("promote_when_visible")]
    if not pending:
        return []
    from automations.focus_office_att import aliases as _al
    office_index = _load_office_index()
    try:
        aliases_map = _al.load_aliases()
    except Exception:
        aliases_map = {}

    promoted: List[dict] = []
    for entry in pending:
        tab = entry["sheet_tab"]
        # Try the tab title AND the recorded as_owner: for a sales_only entry
        # as_owner is the name TABLEAU uses, which is often exactly the spelling
        # AppStream will use too ('Amos White Jr.' vs the tab's 'Amos White Jr').
        office = None
        pinned = str(entry.get("promote_office_id") or "").strip()
        if pinned:
            # PINNED TO ONE OFFICE NUMBER (Christian Esposito, 2026-09-14): the
            # name already matches an office that is the WRONG one (23783, empty
            # since mid-August), so a name match would promote onto it again
            # every Monday and rewrite zeros. Wait for exactly this office id.
            office = next((o for offices in office_index.values() for o in offices
                           if str(o.get("office_id", "")).strip() == pinned), None)
        else:
            for cand in (tab, entry.get("as_owner", "")):
                if not cand:
                    continue
                found, status, _ = match_tab_to_office(cand, office_index, aliases_map)
                if status == "ok":
                    office = found
                    break
        if not office:
            continue
        new_entry = {
            "sheet_tab": tab,
            "office_id": office["office_id"],
            "as_owner": office.get("owner", tab),
            "as_company": office.get("company", ""),
            "confidence": 1.0,
            "promoted_from_sales_only": True,
            "was_sales_only_reason": entry.get("reason", ""),
        }
        # `opt_source` has to survive the promotion. It says which pipeline owns
        # the tab's OPT block (see opt_source_tabs) — getting AppStream access
        # changes the RECRUITING half only, and dropping the marker here would
        # quietly hand a B2B tab back to Raf's ATT crosstabs.
        if entry.get("opt_source"):
            new_entry["opt_source"] = entry["opt_source"]
        if entry.get("replace_zeros_only"):
            new_entry["replace_zeros_only"] = True
        promoted.append(new_entry)

    if not promoted:
        return []
    promoted_tabs = {p["sheet_tab"] for p in promoted}
    mapping["confirmed"].extend(promoted)
    mapping["sales_only"] = [e for e in mapping.get("sales_only", [])
                            if e["sheet_tab"] not in promoted_tabs]
    mapping["confirmed_count"] = len(mapping["confirmed"])
    mapping["sales_only_count"] = len(mapping.get("sales_only", []))
    if not dry_run:
        MAPPING_PATH.write_text(json.dumps(mapping, indent=2))
    return promoted


def prune_deleted_tabs(
    sh: gspread.Spreadsheet, mapping: dict, dry_run: bool = False
) -> List[str]:
    """Drop confirmed-mapping entries whose Sheet tab no longer exists — so a
    tab the runner has deleted stops erroring (and recurring as a data gap)
    on every run. Mutates `mapping` in place and rewrites office-mapping.json.
    Returns the removed tab names."""
    actual = {ws.title for ws in _retry(sh.worksheets)}
    removed = [c["sheet_tab"] for c in mapping["confirmed"]
               if c["sheet_tab"] not in actual]
    if removed:
        mapping["confirmed"] = [c for c in mapping["confirmed"]
                                if c["sheet_tab"] in actual]
        mapping["confirmed_count"] = len(mapping["confirmed"])
        if not dry_run:
            MAPPING_PATH.write_text(json.dumps(mapping, indent=2))
    return removed


def unresolved_ambiguous_tabs(sh: gspread.Spreadsheet) -> list:
    """For the Hub's office picker: Sheet tabs not yet in the mapping whose
    name matches >1 AppStream office AND have no saved pick yet. Read-only.

    Returns [{"tab": name, "candidates": [office, ...]}, ...]."""
    from automations.focus_office_att import aliases as _al

    mapping = load_mapping()
    categorized = (
        {c["sheet_tab"] for c in mapping["confirmed"]}
        | {n["sheet_tab"] for n in mapping["needs_review"]}
        | {s["sheet_tab"] for s in mapping["skip"]}
        | {s["sheet_tab"] for s in mapping.get("sales_only", [])}
    )
    office_index = _load_office_index()
    try:
        aliases_map = _al.load_aliases()
    except Exception:
        aliases_map = {}
    choices = load_office_choices()

    out: list = []
    for ws in sh.worksheets():
        if ws.title in categorized:
            continue
        _office, status, candidates = match_tab_to_office(
            ws.title, office_index, aliases_map)
        if status != "ambiguous":
            continue
        chosen = str(choices.get(ws.title, ""))
        if any(str(c.get("office_id")) == chosen for c in candidates):
            continue  # runner already resolved this one
        out.append({"tab": ws.title, "candidates": candidates})
    return out


# ---------- date helpers ----------

def format_sunday(d: dt.date) -> List[str]:
    """Possible string forms a column header may use for a Sunday date."""
    return [
        f"{d.month}/{d.day}/{d.year % 100}",     # 5/3/26
        f"{d.month}/{d.day}/{d.year}",           # 5/3/2026
        f"{d.month:02d}/{d.day:02d}/{d.year % 100}",  # 05/03/26
        f"{d.month:02d}/{d.day:02d}/{d.year}",   # 05/03/2026
    ]


def find_sunday_columns(values: List[List[str]], header_row_idx: int = 0) -> Dict[dt.date, int]:
    """Return {Sunday-date: 1-indexed column} for every column header that
    parses as a date in row `header_row_idx`."""
    result: Dict[dt.date, int] = {}
    if not values or header_row_idx >= len(values):
        return result
    for col_idx, raw in enumerate(values[header_row_idx], start=1):
        d = _try_parse_date(str(raw).strip())
        if d:
            result[d] = col_idx
    return result


def _try_parse_date(s: str) -> Optional[dt.date]:
    """Parse common date formats found in the Sheet's column headers."""
    if not s:
        return None
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):   # %m/%d already match unpadded 5/24/26
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# ---------- tab inspection ----------

def is_office_tab_populated(ws: gspread.Worksheet) -> bool:
    """Return True if this office tab already has the funnel structure.
    Check if we can find any of the expected metric rows in column B."""
    try:
        metric_rows = find_office_metric_rows(ws)
        return len(metric_rows) > 0
    except Exception:
        return False


def find_office_section_anchor(ws: gspread.Worksheet, office_id: str) -> Optional[int]:
    """Return the row at which this office_id's metric section starts.
    Searches column A for a cell containing the office_id (e.g.
    '22057 - Chan Park - Nola Management Group, Inc. 2nd'). Returns row+1
    so the caller starts looking for metric labels right after the header.
    Returns None if no anchor found (caller defaults to top of tab)."""
    col_a = _retry(ws.col_values, 1)
    for row_idx, val in enumerate(col_a, start=1):
        if val and str(office_id) in str(val):
            return row_idx + 1
    return None


def find_office_metric_rows(
    ws: gspread.Worksheet,
    anchor_row: int = 1,
    max_rows: int = 30,
) -> Dict[str, int]:
    """Map canonical metric -> 1-indexed row in this office tab. Returns only
    metrics whose row label was found in column B.

    Matching: case-insensitive — exact, prefix-then-separator (e.g. 'APPS / PULL'
    matches 'APPS / PULL Daily'), or suffix-then-separator (e.g. 'APPS / PULL'
    matches 'Jackson - APPS / PULL'). First occurrence wins.

    Section scoping: searches rows in [anchor_row, anchor_row + max_rows). Use
    anchor_row=1 for the primary section at the top of a tab; use the row
    AFTER a section header for sibling sections."""
    result: Dict[str, int] = {}
    col_b = _retry(ws.col_values, LABEL_COLUMN)
    # Build (label_lower, metric) pairs from all aliases, sorted by length DESC
    label_to_metric = []
    for m, val in OFFICE_METRIC_TO_ROW_LABEL.items():
        for label in _all_labels(val):
            label_to_metric.append((label.lower().strip(), m))
    label_to_metric.sort(key=lambda x: -len(x[0]))

    end_row = min(anchor_row + max_rows, len(col_b) + 1)
    for row_idx in range(anchor_row, end_row):
        if row_idx > len(col_b):
            break
        val = col_b[row_idx - 1]
        val_clean = (val or "").strip().lower()
        if not val_clean:
            continue
        for label_lower, metric in label_to_metric:
            if metric in result:
                continue
            if (val_clean == label_lower
                or val_clean.startswith(label_lower + " ")
                or val_clean.startswith(label_lower + "-")
                or val_clean.startswith(label_lower + ":")
                or val_clean.endswith(" " + label_lower)
                or val_clean.endswith("-" + label_lower)):
                result[metric] = row_idx
                break
    return result


# ---------- template injection ----------

def inject_template(sh: gspread.Spreadsheet, target_tab: str) -> None:
    """Copy all cell values from TEMPLATE_TAB into target_tab.

    Preserves the target tab (doesn't delete + recreate, so its position and
    name are unchanged). Note: this copies values only; for full formatting
    fidelity we'd need a Sheets API batchUpdate.
    """
    template = sh.worksheet(TEMPLATE_TAB)
    target = sh.worksheet(target_tab)
    template_values = _retry(template.get_all_values)
    if not template_values:
        return
    # Resize target to match
    rows = max(len(template_values), target.row_count)
    cols = max(max(len(r) for r in template_values), target.col_count)
    if target.row_count != rows or target.col_count != cols:
        _retry(target.resize, rows=rows, cols=cols)
    # Bulk write
    _retry(target.update, template_values, "A1", value_input_option="USER_ENTERED")


def duplicate_template_for_tab(sh: gspread.Spreadsheet, tab_name: str) -> None:
    """Replace an empty placeholder tab with a full, formatted copy of
    Template Fiber — colors, borders, and conditional formatting included.

    The WHOLE template tab is copied (every section, not just the funnel rows
    the report fills today), so the new tab is a complete template. The new
    tab keeps `tab_name` and the placeholder's position in the tab strip.
    """
    template = sh.worksheet(TEMPLATE_TAB)
    placeholder = sh.worksheet(tab_name)
    insert_index = placeholder.index
    # Delete the empty placeholder first so the duplicate can take its exact
    # name. Safe: the placeholder is, by definition, an unpopulated tab.
    _retry(sh.del_worksheet, placeholder)
    _retry(sh.batch_update, {
        "requests": [{
            "duplicateSheet": {
                "sourceSheetId": template.id,
                "insertSheetIndex": insert_index,
                "newSheetName": tab_name,
            }
        }]
    })


# ---------- formatting ----------

def _set_tab_color(ws: gspread.Worksheet, color: dict) -> None:
    try:
        _retry(ws.update_tab_color, color)
    except AttributeError:
        _retry(ws.spreadsheet.batch_update, {
            "requests": [{
                "updateSheetProperties": {
                    "properties": {"sheetId": ws.id, "tabColor": color},
                    "fields": "tabColor",
                }
            }]
        })


def mark_needs_review(ws: gspread.Worksheet) -> None:
    """Color tab red — flag for the user to fix the office mapping."""
    _set_tab_color(ws, NEEDS_REVIEW_COLOR)


def mark_uncategorized(ws: gspread.Worksheet) -> None:
    """Color tab blue — admin/template/notes tab not part of the office set."""
    _set_tab_color(ws, UNCATEGORIZED_COLOR)


# ---------- office tab fill ----------

def _format_value(metric: str, value) -> str:
    if value is None:
        return ""
    if metric in PERCENT_METRICS:
        return f"{int(round(float(value)))}%"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _is_blank_or_zero(cell) -> bool:
    s = str(cell if cell is not None else "").strip().replace("%", "")
    if not s:
        return True
    try:
        return float(s.replace(",", "")) == 0
    except ValueError:
        return False


def keep_blank_or_zero_cells(values: List[List[str]], metric_rows: Dict[str, int],
                             sunday_to_col: Dict[dt.date, int],
                             week_data: Dict[dt.date, Dict[str, Optional[float]]]
                             ) -> Dict[dt.date, Dict[str, Optional[float]]]:
    """week_data minus every metric whose cell already holds a real number.

    For a promotion with `replace_zeros_only` (Christian Esposito 2026-09-14):
    the weeks the wrong office wrote as 0 get the right office's numbers, and a
    week that already has real data is left exactly as it is. Pure."""
    out: Dict[dt.date, Dict[str, Optional[float]]] = {}
    for sunday, metrics in week_data.items():
        col = sunday_to_col.get(sunday)
        if col is None:
            continue
        kept = {}
        for key, val in metrics.items():
            row = metric_rows.get(key)
            if row is None:
                continue
            cur = values[row - 1][col - 1] if (len(values) >= row
                                               and len(values[row - 1]) >= col) else ""
            if _is_blank_or_zero(cur):
                kept[key] = val
        if kept:
            out[sunday] = kept
    return out


# ---------- Duplicate % (Raf's Loom, 2026-11-10) ----------
# Old: row "Removed From Process Emails" = every removal, Total Applies =
# pull + removed, Duplicate % = removed / pull (could pass 100%).
# New: row renamed "Duplicate/Already Interviewed" = only the duplicate
# reasons from AppStream's View Details box, Total Applies = Emails Received,
# Duplicate % = duplicates / Emails Received.
# Goes tab by tab: preview tab first, the rest after Eve says "roll out".
# Put "*" in the set to switch every tab.
DUPLICATE_V2_TABS = {"Marcellus Butler"}
# Rolled out 2026-11-11 (Eve: "roll out") to every tab of the ATT Program
# focus report — Raf's captainship. Carlos / NDS keep the old rows.
DUPLICATE_V2_CAPTAINSHIPS = {"Raf"}
DUPLICATE_ROW_LABEL = "Duplicate/Already Interviewed"
OLD_DUPLICATE_ROW_LABEL = "Removed From Process Emails"


def duplicate_v2_on(tab_name: str) -> bool:
    return (CAPTAINSHIP in DUPLICATE_V2_CAPTAINSHIPS
            or "*" in DUPLICATE_V2_TABS or tab_name in DUPLICATE_V2_TABS)


def apply_duplicate_v2(metrics: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Swap the three rows to the new definition. If the duplicate count could
    not be read, drop all three — never mix old and new numbers in a column."""
    out = dict(metrics)
    if metrics.get("duplicates") is None:
        for k in ("removed_from_process_emails", "total_applies", "duplicate_pct"):
            out.pop(k, None)
        return out
    out["removed_from_process_emails"] = metrics.get("duplicates")
    out["total_applies"] = metrics.get("total_applies_v2")
    out["duplicate_pct"] = metrics.get("duplicate_pct_v2")
    return out


def relabel_duplicate_row(ws: gspread.Worksheet, row: int, dry_run: bool) -> Optional[str]:
    """Rename the row's column-B label (keeps any 'Name - ' prefix on
    multi-office tabs). Returns a log line, or None when already renamed."""
    cell = gspread.utils.rowcol_to_a1(row, LABEL_COLUMN)
    current = str(_retry(ws.acell, cell).value or "")
    low = current.lower()
    i = low.find(OLD_DUPLICATE_ROW_LABEL.lower())
    if i < 0:
        return None
    new = current[:i] + DUPLICATE_ROW_LABEL + current[i + len(OLD_DUPLICATE_ROW_LABEL):]
    if dry_run:
        return f"    {cell} label: {current!r} -> {new!r} (dry-run)"
    _retry(ws.update_acell, cell, new)
    return f"    {cell} label: {current!r} -> {new!r}"


def fill_office_section(
    ws: gspread.Worksheet,
    metric_rows: Dict[str, int],
    sunday_to_col: Dict[dt.date, int],
    week_data: Dict[dt.date, Dict[str, Optional[float]]],
    dry_run: bool,
    label: str = "",
) -> List[str]:
    """Write data into one section of an office tab. Caller pre-computes
    metric_rows (which can be the primary section's rows or a sibling
    section's rows on a multi-office tab) and the date columns."""
    log: List[str] = []
    updates: List[Tuple[str, str]] = []
    tab_name = ws.title if getattr(ws, "title", None) else label.split(" (id ")[0]
    relabel_row = None
    if duplicate_v2_on(tab_name):
        week_data = {w: apply_duplicate_v2(m) for w, m in week_data.items()}
        # Renamed AFTER the numbers land, so a renamed label means the tab is
        # done (duplicate_backfill --skip-done relies on it).
        relabel_row = metric_rows.get("removed_from_process_emails")
    for sunday, metrics in week_data.items():
        col = sunday_to_col.get(sunday)
        if col is None:
            log.append(f"  [WARN] {label}: no column for week {sunday.isoformat()}")
            continue
        for metric_key, row in metric_rows.items():
            value = metrics.get(metric_key)
            if value is None:
                continue
            cell = gspread.utils.rowcol_to_a1(row, col)
            updates.append((cell, _format_value(metric_key, value)))

    if not updates:
        return log + [f"[SKIP] {label}: nothing to write"]

    if dry_run:
        log.append(f"[DRY-RUN] {label}: would write {len(updates)} cells across {len(week_data)} weeks")
        for cell, val in updates:
            log.append(f"    {cell} <- {val}")
    else:
        _retry(ws.batch_update, [
            {"range": cell, "values": [[val]]}
            for cell, val in updates
        ], value_input_option="USER_ENTERED")
        log.append(f"[OK] {label}: wrote {len(updates)} cells across {len(week_data)} weeks")
    if relabel_row:
        line = relabel_duplicate_row(ws, relabel_row, dry_run)
        if line:
            log.append(line)
    return log


def fill_office_tab(
    sh: gspread.Spreadsheet,
    tab_name: str,
    week_data: Dict[dt.date, Dict[str, Optional[float]]],
    dry_run: bool,
) -> List[str]:
    """Convenience wrapper: write data into the PRIMARY section (top of tab).
    For multi-office tabs, callers should iterate sections themselves and
    use fill_office_section() with per-section metric_rows."""
    log: List[str] = []
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        return [f"[SKIP] tab not found: {tab_name!r}"]

    if not is_office_tab_populated(ws):
        log.append(f"  {tab_name}: tab is empty; injecting Template Fiber…")
        if not dry_run:
            inject_template(sh, tab_name)
        ws = sh.worksheet(tab_name)

    metric_rows = find_office_metric_rows(ws)
    if not metric_rows:
        return log + [f"[SKIP] {tab_name}: no metric rows found"]

    values = _retry(ws.get_all_values)
    sunday_to_col = find_sunday_columns(values, header_row_idx=0)

    return log + fill_office_section(ws, metric_rows, sunday_to_col, week_data, dry_run, label=tab_name)


# ---------- master tab fill ----------

def fill_master_row(
    sh: gspread.Spreadsheet,
    office_name: str,
    sunday: dt.date,
    metrics: Dict[str, Optional[float]],
    dry_run: bool,
) -> List[str]:
    """Update the master Raf Hidalgo tab's row for one office, single week."""
    log: List[str] = []
    try:
        ws = sh.worksheet(MASTER_TAB)
    except gspread.WorksheetNotFound:
        return [f"[SKIP] master tab not found"]

    values = _retry(ws.get_all_values)
    if len(values) < 2:
        return [f"[SKIP] master tab too short"]

    targets = {t.strip() for t in format_sunday(sunday)}
    date_cols = [i for i, c in enumerate(values[0], start=1) if str(c).strip() in targets]
    if not date_cols:
        return [f"[SKIP] master: no row-1 column for week {sunday.isoformat()}"]

    header_to_col: Dict[str, int] = {}
    for col_idx in date_cols:
        if len(values[1]) >= col_idx:
            header = str(values[1][col_idx - 1]).strip().lower()
            header_to_col[header] = col_idx

    # Find the office's row by scanning column B (ICD Name)
    office_row: Optional[int] = None
    target_name_lower = office_name.strip().lower()
    for row_idx, row in enumerate(values, start=1):
        if len(row) >= 2 and (row[1] or "").strip().lower() == target_name_lower:
            office_row = row_idx
            break
    if office_row is None:
        return [f"[SKIP] master: office row not found for {office_name!r}"]

    updates: List[Tuple[str, str]] = []
    for metric_key, header in MASTER_METRIC_TO_HEADER.items():
        col = header_to_col.get(header.lower())
        value = metrics.get(metric_key)
        if col is None or value is None:
            continue
        cell = gspread.utils.rowcol_to_a1(office_row, col)
        updates.append((cell, _format_value(metric_key, value)))

    if not updates:
        return log + [f"[SKIP] master {office_name}: nothing to write"]

    if dry_run:
        log.append(f"[DRY-RUN] master {office_name} ({sunday}): would write {len(updates)} cells")
    else:
        ws.batch_update([
            {"range": cell, "values": [[val]]}
            for cell, val in updates
        ], value_input_option="USER_ENTERED")
        log.append(f"[OK] master {office_name} ({sunday}): wrote {len(updates)} cells")
    return log


# ---------- helpers for run.py ----------

def list_template_columns(sh: gspread.Spreadsheet) -> List[dt.date]:
    """Return all Sunday dates that exist as column headers in Template Fiber.
    Used to drive backfill on newly-injected office tabs."""
    template = sh.worksheet(TEMPLATE_TAB)
    cols = find_sunday_columns(_retry(template.get_all_values), header_row_idx=0)
    return sorted(cols.keys())


if __name__ == "__main__":
    print("This module is intended to be imported by run.py, not run directly.")
    sys.exit(1)
