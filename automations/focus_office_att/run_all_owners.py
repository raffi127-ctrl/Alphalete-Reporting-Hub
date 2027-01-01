"""Scrape Time Tracker + Disposition for every owner tab in the Sheet.

Uses a SINGLE persistent Playwright session for the whole batch — no
subprocess per owner. Master rqst is captured once at start and reused
to bounce back to Office Access between owners (the master "Office
Access" nav link is hidden from impersonated owner portals, so direct
URL navigation is the only reliable path).

Per owner: navigate to Office Access → search owner by name → grab
officeId → call confirmImpersonate via AJAX → navigate to Time Tracker
+ Disposition per day → scrape → fill the Sheet tab.

An error on one owner doesn't stop the rest. Summary printed at end.

If a run is interrupted (Chrome dropped, Stop button, crash), the next
normal run resumes — owners already scraped today are skipped. See
CHECKPOINT_FILE below.

No prereq: launches its own patchright Chrome window via
tableau_patchright.ownerville_session() and logs into ownerville
unattended (persistent profile keeps Cloudflare/login warm between runs).

Run:
    .venv/bin/python -m automations.focus_office_att.run_all_owners
    .venv/bin/python -m automations.focus_office_att.run_all_owners --only "Cody Cannon,Sam Park"
    .venv/bin/python -m automations.focus_office_att.run_all_owners --skip "Cody Cannon"
    .venv/bin/python -m automations.focus_office_att.run_all_owners --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import signal
import sys
import time
import traceback
from pathlib import Path

from automations.recruiting_report import fill as _fill
from automations.focus_office_att.aliases import (
    load_aliases,
    get_search_candidates,
    save_alias,
)
from automations.focus_office_att.apply_data_border import apply_bold_border
from automations.focus_office_att.auto_collapse import update_collapse_states
from automations.focus_office_att.autosize_rep_col import autosize_all_data_cols
from automations.focus_office_att.columns import resolve_layout
from automations.focus_office_att.step5_fill_one_owner import (
    TT_FIELD_TO_CANONICAL,
    DISP_FIELD_TO_CANONICAL,
    _merge_rep_records,
    _frozen_rep_rows,
    backfill_lastweek_block,
    design_cosmetic_ops,
    fill_owner_tab,
    page_rqst,
    refresh_frozen_office_totals_apps,
    scrape_day,
    scrape_disposition_day,
    write_per_day_total_apps_formulas,
    write_weekly_formulas,
)

DEST_SPREADSHEET_ID = "1xgVE_e8bZimACgPdqcdNCr1qo4sedWect_zzEcUgEJY"
TIME_TRACKER_PAGE = "p=510"

# Owner tabs that DON'T live as sub-offices in the impersonation table —
# their data sits at the master/admin level (Alphalete Marketing,
# officeId 11280). For these, skip the Office Access search +
# confirmImpersonate steps entirely; just use the current master rqst
# to scrape ?p=510 + ?p=89 directly. Per Megan: Raf is the master
# admin, so 'his dashboard' IS the master view.
NO_IMPERSONATE_OWNERS = {"Rafael Hidalgo"}

# Cap the TOTAL wall-clock ONE owner's scrape may take. The per-op 60s timeout
# (set_default_timeout below) bounds any single browser call, but an owner doing
# many slowish ops — or one wedged in a way the op-timeout doesn't catch — could
# still eat huge chunks of the 60-min Phase-2 budget and time out the whole
# report (2026-07-06: one owner hung, killed the phase at 22/28). This deadline
# skips such an owner so the rest finish; a skipped owner isn't checkpoint-marked
# done, so the next run (or a resume) retries it. Unix-only (SIGALRM); a Hub run
# on Windows falls back to just the per-op cap.
PER_OWNER_TIMEOUT_S = 300          # 5 min — well above a healthy owner (~1-3 min)
_HAS_ALARM = hasattr(signal, "SIGALRM")


class _OwnerTimeout(Exception):
    """Raised when one owner blows PER_OWNER_TIMEOUT_S — caught per-owner, skipped."""


# Per-owner timing (2026-09-21). That Monday owners averaged ~4.5 min against
# ~2.5 measured on 8/17 and Phase 2 hit its cap at owner 20 of 24 — and the log
# had no clock, so nobody could say WHERE the time went. _scrape_one_owner
# stamps each stage here; the owner loop prints one ⏱ line per owner (even on a
# timeout or exception), and any single design op over SLOW_OP_S gets its own.
_owner_marks: dict[str, float] = {}
SLOW_OP_S = 20


def _owner_timing_line(t0: float, marks: dict, now: float,
                       sheets: dict | None = None) -> str:
    """One-line breakdown of where an owner's time went. Stages that never
    started (e.g. impersonation failed) are left out rather than shown as 0.
    `sheets` is _ratelimit.take_stats() for this owner: how long the Sheets
    pacer held calls and how many 429s it waited out — the part of "design"
    that is Google's quota, not our work (2026-09-22: design 365s on one
    owner was ~9 silent 40s quota sleeps)."""
    start, write, design = marks.get("start"), marks.get("write"), marks.get("design")
    parts = []
    if start is not None:
        parts.append(f"impersonate/nav {start - t0:.0f}s")
        parts.append(f"scrape {(write or now) - start:.0f}s")
    if write is not None:
        parts.append(f"sheet write {(design or now) - write:.0f}s")
    if design is not None:
        parts.append(f"design {now - design:.0f}s")
    if sheets:
        if sheets.get("paced_s", 0) >= 1:
            parts.append(f"sheets paced {sheets['paced_s']:.0f}s")
        if sheets.get("quota_waits", 0):
            parts.append(f"429 waits {int(sheets['quota_waits'])} "
                         f"({sheets['quota_wait_s']:.0f}s)")
    return (f"  ⏱ {(now - t0) / 60:.1f} min" +
            (" — " + " · ".join(parts) if parts else ""))

# ----------------------------------------------------------------------
# Resume checkpoint
# ----------------------------------------------------------------------
# A full Phase-2 scrape is ~30 owners. If a run is interrupted partway
# (Chrome dropped, the Hub Stop button, a crash), a re-run shouldn't redo
# the owners that already finished. Each owner that scrapes OK is appended
# here; on the next run, owners listed under the SAME run_key are skipped.
# daily.py deletes this file after the Monday wipe and after a fully
# successful run — so a file that's still here always means "the last run
# was interrupted; resume it."
CHECKPOINT_FILE = (
    Path(__file__).resolve().parents[2] / "output" / "focus_office_run_checkpoint.json"
)

# A genuine crash-and-retry happens within minutes. If the checkpoint is
# older than this, it's a stale leftover (or a deliberate hours-later
# re-run) — ignore it and scrape fresh so today's data isn't skipped.
_CHECKPOINT_MAX_AGE_S = 2 * 3600


def _read_checkpoint() -> dict | None:
    try:
        if CHECKPOINT_FILE.exists():
            return json.loads(CHECKPOINT_FILE.read_text())
    except Exception:
        pass
    return None


def _checkpoint_fresh(cp: dict) -> bool:
    try:
        ts = dt.datetime.fromisoformat(cp.get("updated_at", ""))
        return (dt.datetime.now() - ts).total_seconds() <= _CHECKPOINT_MAX_AGE_S
    except Exception:
        return False


def _write_checkpoint(run_key: str, completed: list[str]) -> None:
    """Best-effort — a checkpoint write must never break the scrape."""
    try:
        CHECKPOINT_FILE.parent.mkdir(parents=True, exist_ok=True)
        CHECKPOINT_FILE.write_text(json.dumps({
            "run_key": run_key,
            "completed": completed,
            "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        }, indent=2))
    except Exception:
        pass


def _checkpoint_mark_done(run_key: str, owner: str) -> None:
    """Record `owner` as scraped OK in the checkpoint for this run."""
    cp = _read_checkpoint() or {}
    done = list(cp.get("completed", [])) if cp.get("run_key") == run_key else []
    if owner not in done:
        done.append(owner)
    _write_checkpoint(run_key, done)


def _prompt_for_unknown_owner(sheet_tab_name: str) -> str | None:
    """Ask the user what ownerville name to use for an unknown Sheet tab.
    Returns the typed name, or None to skip this owner.

    When stdin is not a TTY (background/cron run), auto-skips with a
    visible warning instead of blocking on input — Hub-button-triggered
    runs have no interactive terminal and would freeze otherwise.
    """
    if not sys.stdin.isatty():
        print(f"\n  ⚠ '{sheet_tab_name}' couldn't be found in ownerville under that name.")
        print(f"     [non-interactive mode — auto-skipping. Add an alias and re-run to backfill.]")
        return None
    print(f"\n  ⚠ '{sheet_tab_name}' couldn't be found in ownerville under that name.")
    print(f"     Open ownerville's Office Access table in your browser and look them up.")
    print(f"     What is their EXACT name in ownerville? (blank or 's' to skip)")
    try:
        ans = input(f"     > ").strip()
    except EOFError:
        return None
    if not ans or ans.lower() == "s":
        return None
    return ans


def _parse_csv(s: str) -> set[str]:
    return {x.strip() for x in (s or "").split(",") if x.strip()}


def _find_ownerville_page(browser):
    for ctx in browser.contexts:
        for pg in ctx.pages:
            if "ownerville" in pg.url:
                return pg
    return None


def _capture_master_rqst(page) -> str | None:
    """Navigate to root and read the rqst from the resulting master Welcome URL."""
    print("  → Resetting ownerville tab to master Welcome…")
    page.goto("https://v2.ownerville.com/", wait_until="domcontentloaded", timeout=25000)
    print(f"  ✓ Landed on {page.url}")
    m = re.search(r"rqst=([A-Fa-f0-9_]+)", page.url)
    return m.group(1) if m else None


def _navigate_to_office_access(page, timeout_ms: int = 25000) -> bool:
    """Get the ownerville tab onto the Office Access (?p=901) page.

    Each call re-establishes the master session by navigating to root, then
    follows up to ?p=901 with whatever fresh rqst the server hands back.
    The previously-captured master rqst becomes invalid once an impersonation
    happens, so we can't reuse it between owners — fresh per-iteration is the
    only reliable path.

    Returns True if we land on p=901.
    """
    # 1. Reset to master Welcome to get a fresh rqst.
    try:
        page.goto("https://v2.ownerville.com/", wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as e:
        print(f"  ⚠ Root nav errored: {type(e).__name__}: {str(e)[:120]}")
        return False
    m = re.search(r"rqst=([A-Fa-f0-9_]+)", page.url)
    if not m:
        print(f"  ❌ No rqst after root navigation: {page.url}")
        return False
    fresh_rqst = m.group(1)

    # 2. Navigate to Office Access using the fresh rqst.
    url = f"https://v2.ownerville.com/index.cfm?p=901&rqst={fresh_rqst}"
    try:
        page.goto(url, wait_until="domcontentloaded",
                  timeout=max(20000, timeout_ms - 5000))
    except Exception as e:
        print(f"  ⚠ Direct ?p=901 nav errored: {type(e).__name__}: {str(e)[:120]}")
        return False

    if "p=901" in page.url:
        return True

    # Last resort: server bounced; click the nav link from wherever we are.
    print(f"  → Bounced to {page.url}; trying side-nav click…")
    try:
        page.locator("a[href*='p=901']").first.click(timeout=8000)
        page.wait_for_url("**p=901*", timeout=10000)
    except Exception as e:
        print(f"  ❌ Side-nav click also failed: {type(e).__name__}: {str(e)[:120]}")
        return False
    return "p=901" in page.url


def _exit_impersonation(page) -> bool:
    """Call exitImpersonate AJAX to release the current impersonation.

    Bypasses the SweetAlert confirmation modal — same trick as
    confirmImpersonate. Once this returns ok, the server's session goes back
    to master/admin mode and the previously-captured master rqst is valid
    again for ?p=901 access.

    Returns True on success. Safe to call even if not currently impersonating
    (the server returns ok=false and we just move on).
    """
    rqst = page_rqst(page)
    if not rqst:
        print("  ⚠ exit-impersonate: no rqst token on page")
        return False
    try:
        # Vanilla fetch (no jQuery `$`) so it works under patchright's
        # isolated evaluate world. fetch is a browser builtin; same-origin
        # cookies ride along automatically. Headers match what $.ajax sent
        # (X-Requested-With + form-urlencoded) so the ColdFusion endpoint
        # treats it identically.
        result = page.evaluate(
            """async (rqst) => {
                try {
                    const resp = await fetch("components/promotions/promotions.cfc", {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                            "X-Requested-With": "XMLHttpRequest"
                        },
                        body: new URLSearchParams({rqst: rqst, method: "exitImpersonate"}).toString()
                    });
                    const text = await resp.text();
                    let parsed; try { parsed = JSON.parse(text); } catch (e) { parsed = null; }
                    return {ok: !!(parsed && parsed.data && parsed.data.success)};
                } catch (e) {
                    return {ok: false, error: String(e)};
                }
            }""",
            rqst,
        )
        return bool(result.get("ok"))
    except Exception as e:
        print(f"  ⚠ exit-impersonate call errored: {type(e).__name__}: {str(e)[:120]}")
        return False


# The Office-Access offices table (#promotingOffices) fills its rows via a
# DataTables AJAX call that intermittently stalls past 20s. A single stalled wait
# used to bubble a raw patchright TimeoutError straight out of impersonation and
# kill BOTH knocks metrics (Total Knocks + Time Gaps) for that office with no
# auto-retry — 2026-07-21: 4 of 7 offices (Aya/Cyrus/Salik/Cody) lost both to it
# in one morning. Retry the load, reloading the page to re-kick the AJAX between
# tries, with a longer per-try timeout, before giving up.
_OFFICE_TABLE_READY_JS = """() => {
    const rows = document.querySelectorAll('table#promotingOffices tbody tr');
    if (rows.length < 2) return false;
    const firstCellText = rows[0].textContent || '';
    return !firstCellText.toLowerCase().includes('loading');
}"""


def _wait_office_table_loaded(page, attempts: int = 3,
                              timeout_ms: int = 30000) -> None:
    """Wait for the Office-Access offices table to finish its AJAX load, retrying
    (with a page reload between tries) so a transient stall self-heals instead of
    crashing impersonation. Raises RuntimeError with an actionable message only if
    every attempt times out — never the raw patchright TimeoutError.

    EACH TRY WAITS LONGER (2027-01-01). A reload throws away a request that was
    still on its way and starts it again, so three equal 30s waits can never
    read a list that takes 40s, which is what OwnerVille gives us at 8 PM CT."""
    last_err = None
    for attempt in range(1, attempts + 1):
        wait_ms = timeout_ms * (attempt + 1) // 2        # 30s, 45s, 60s
        try:
            page.locator("table#promotingOffices").wait_for(
                state="visible", timeout=10000)
            page.wait_for_function(_OFFICE_TABLE_READY_JS, timeout=wait_ms)
            return
        except Exception as e:  # noqa: BLE001 — patchright TimeoutError et al.
            last_err = e
            print(f"  ⚠ Office-Access table not loaded (attempt "
                  f"{attempt}/{attempts}, {wait_ms}ms): {type(e).__name__}",
                  flush=True)
            if attempt < attempts:
                try:
                    page.reload(wait_until="networkidle", timeout=25000)
                except Exception:  # noqa: BLE001 — reload is best-effort
                    pass
                time.sleep(2)
    raise RuntimeError(
        "ownerville Office-Access offices table never finished loading after "
        f"{attempts} attempts (up to {wait_ms}ms each) — the DataTables AJAX "
        f"stalled (last: {type(last_err).__name__ if last_err else 'unknown'})")


def _near_matches(try_search, sheet_tab_name: str, cap: int = 4) -> list:
    """What ownerville DOES list for this person's surname, when the full-name
    search found nothing.

    The match has to be exact (`name_text == cand_lower`), and the filter is a
    substring search, so a full name that isn't ownerville's label returns an
    EMPTY table — the failure tells you the name is unknown and nothing else.
    Searching just the surname turns that dead end into the answer: the row
    ownerville really carries, label and all.

    Why it matters (Eve 2026-08-24): the first Daily Knocks run left 16 owners
    with 'name not found in ownerville' and no way to tell a missing alias from
    an office nobody granted access to — every one of them needed a human to go
    look. Several ownerville labels carry the company ahead of the person
    ("Next Horizon Group, Inc. Nii Tagoe"), which can never match a bare name.
    """
    surname = (sheet_tab_name or "").split()[-1] if sheet_tab_name.split() else ""
    if len(surname) < 3:
        return []
    try:
        _row, visible = try_search(surname)
    except Exception:  # noqa: BLE001 — diagnosis must never break the run
        return []
    seen = {" ".join((sheet_tab_name or "").lower().split())}
    out = []
    for name in visible:
        if name and name not in seen:
            seen.add(name)
            out.append(name)
        if len(out) >= cap:
            break
    return out


def _prune_results(merged: dict, live_tabs, is_terminated) -> dict:
    """Keep only owners the daily report still EXPECTS to scrape: a live tab AND
    not on the Terminated ICDs list. A terminated owner is skipped before the
    scrape (tab kept, data frozen), so they never get a fresh status — without
    this, the merge carries their last pre-termination miss forever and the daily
    manifest re-opens INCOMPLETE every morning (Eric Martinez, terminated
    2026-09-10, flagged 2026-09-11 with his stale 'name not found')."""
    return {o: s for o, s in merged.items()
            if o in live_tabs and not is_terminated(o)}


def _not_found_reason(near: list, account: str = "") -> str:
    """The 'name not found' reason, carrying the near-matches when there are
    any — the caller writes it verbatim into scrape_results.json and the
    captainship email's note, so the report itself says what to alias.

    `account`: the office's onboarded ownerville account number, when we have
    one and it was ALSO not on the Office Access list. That changes what the
    reason means and what fixes it (Megan 2026-11-16). An account number
    cannot be misspelled, so a search for it that comes back empty is not a
    spelling drift — that office is not on this login's Office Access list as
    this session sees it, and no alias will ever bring it back. Eveliz
    Wright's and Valeria Tristan's B2B knocks had been failing on Lucy 2 since
    2026-11-15 and the red ticket said "add an alias and re-run to backfill"
    every morning, which nobody could act on. Two things can put a row out of
    reach and this wording covers both: the office really is off that login's
    list (request Office Access for it in ownerville, exactly like a row that
    reads 'Request Sent'), or the session is only half-authorized — Lucy 2's
    `refresh_ownerville` that afternoon ended "ownerville login did NOT reach
    a live session", while cookies kept some offices resolving. So check the
    login before chasing the access: see
    [[reference_ownerville_dead_session]].
    """
    if account:
        return ("not on this login's ownerville Office Access list — office "
                "%s is not listed, so this is access, not a spelling: request "
                "Office Access for it in ownerville" % account)
    if not near:
        return "name not found in ownerville"
    return ("name not found in ownerville — it lists: "
            + "; ".join(repr(n) for n in near))


def _find_owner_and_impersonate(page, sheet_tab_name: str, aliases_raw: dict) -> tuple[str | None, str]:
    """On the Office Access page, search for the owner (trying canonical name
    plus any known aliases), grab their officeId, and call confirmImpersonate.

    Returns (rqstValue, "ok") on success.
    Returns (None, reason) on failure where reason is one of:
      - "name not found in ownerville"  — alias missing / name drifted
      - "no ov access (impersonate denied)"  — the real access denial
      - "ov page error: missing officeId"  — site DOM unexpected
    The reason is written verbatim to scrape_results.json so the Sheet
    banner can show an actionable hint instead of a generic 'failed'.
    """
    # Wait for the DataTables AJAX load — retried + reloaded so a transient
    # stall self-heals instead of killing impersonation (see helper above).
    _wait_office_table_loaded(page)

    table = page.locator("table#promotingOffices")
    sb = page.locator("#promotingOffices_filter input").first
    skip_numbers: set = set()

    def _try_search(cand: str) -> tuple:
        """Run the filter for `cand`; return (matching_row_or_None, visible_names_list)."""
        try:
            sb.fill(cand)
            page.wait_for_timeout(800)
        except Exception as e:
            print(f"  ⚠ Search box unusable: {e}")
            return None, []
        rows = table.locator("tbody tr").all()
        cand_lower = " ".join(cand.lower().split())
        visible = []
        for tr in rows:
            cells = tr.locator("td").all()
            if len(cells) < 3:
                continue
            # The owner's not-yet-granted new office: same name, "Request Sent".
            if skip_numbers and cells[0].inner_text().strip() in skip_numbers:
                continue
            name_text = " ".join(cells[2].inner_text().lower().split())
            visible.append(name_text)
            if name_text == cand_lower:
                return tr, visible
        return None, visible

    # A board pinned to ONE office (shared.ownerville_office_pins) is found by
    # its office number, never by name: Shealey Miller is Angel Padilla's
    # 23858, and a name search would take whichever of his two rows is first.
    from automations.shared.ownerville_office_pins import (
        account_fallback, pinned_office, preferred_office)

    def _row_by_number(number: str):
        try:
            sb.fill(number)
            page.wait_for_timeout(800)
            for tr in table.locator("tbody tr").all():
                cells = tr.locator("td").all()
                if cells and cells[0].inner_text().strip() == number:
                    return tr
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Search box unusable: {e}")
        return None

    pin = pinned_office(sheet_tab_name)
    if pin:
        owner_row = _row_by_number(pin)
        if owner_row is None:
            print(f"  ❌ Office {pin} (pinned for '{sheet_tab_name}') is not on "
                  "the Office Access list.")
            return None, f"name not found in ownerville — office {pin} not listed"
        print(f"  ✓ '{sheet_tab_name}' → office {pin} (pinned)")
        candidates = []
    else:
        candidates = get_search_candidates(sheet_tab_name, aliases_raw)
        owner_row = None
        # An office the owner MOVED to, used as soon as it is granted; until
        # then (missing / "Request Sent") the name search below runs as before.
        preferred = preferred_office(sheet_tab_name)
        if preferred:
            row = _row_by_number(preferred)
            state = ""
            if row is not None:
                try:
                    state = (row.locator("td").last.inner_text(timeout=4000)
                             or "").strip().lower()
                except Exception:  # noqa: BLE001
                    state = "unreadable"
            if row is not None and "request" not in state and state != "unreadable":
                print(f"  ✓ '{sheet_tab_name}' → office {preferred} (preferred, granted)")
                owner_row = row
                candidates = []
            else:
                skip_numbers.add(preferred)
                print(f"  ⏳ Preferred office {preferred} for '{sheet_tab_name}' "
                      f"not granted yet ({state or 'not listed'}) — using the name search.")
    last_visible_names: list[str] = []

    for cand in candidates:
        owner_row, last_visible_names = _try_search(cand)
        if owner_row is not None:
            if cand != sheet_tab_name:
                print(f"  ✓ Matched via known alias '{cand}' (Sheet tab: '{sheet_tab_name}')")
            break

    # Every spelling missed: an ONBOARDED office still has its account number
    # (ownerville_office_pins.account_fallback — Omar 10/26 was "Mohammad" in
    # our config, "Mohamad" in ownerville). The number cannot be misspelled.
    unlisted_account = ""
    if owner_row is None and not pin:
        acct = account_fallback(sheet_tab_name)
        if acct:
            owner_row = _row_by_number(acct)
            if owner_row is not None:
                print(f"  ✓ '{sheet_tab_name}' not found by name — matched "
                      f"onboarded account {acct}. Fix the spelling in its "
                      "onboarding row (or add an ICD alias).")
            else:
                # The number missed too — see _not_found_reason(account=…):
                # this is an Office Access gap, not a spelling one.
                unlisted_account = acct
                print(f"  ❌ Office {acct} ('{sheet_tab_name}'s onboarded "
                      "ownerville account) is not on this login's Office "
                      "Access list either — an alias cannot fix this; the "
                      "office needs Office Access requested in ownerville.")

    # Fall back: interactively prompt for an unknown name, save it as an alias.
    if owner_row is None:
        print(f"  ❌ Couldn't find '{sheet_tab_name}' in ownerville. Tried: {candidates}")
        near = _near_matches(_try_search, sheet_tab_name)
        if near:
            print(f"     ownerville shows, searching just the surname: {near}")
        new_alias = _prompt_for_unknown_owner(sheet_tab_name)
        if not new_alias:
            return None, _not_found_reason(near, unlisted_account)
        owner_row, last_visible_names = _try_search(new_alias)
        if owner_row is None:
            print(f"  ❌ '{new_alias}' also not found — skipping {sheet_tab_name}.")
            return None, _not_found_reason(_near_matches(_try_search,
                                                         sheet_tab_name),
                                           unlisted_account)
        save_alias(sheet_tab_name, new_alias)
        # Refresh local map so subsequent searches in this run pick it up.
        aliases_raw.setdefault(sheet_tab_name, []).append(new_alias)

    # Grab officeId from the action button. The action cell can be in
    # one of THREE states for a row we can see:
    #   (a) clickable button with data-officeid  → normal, impersonate
    #   (b) text 'Request Sent' (no button)      → access request in flight,
    #       not yet approved
    #   (c) some other non-clickable text        → office disabled / odd state
    # Read the cell text FIRST (fast) so we can return a specific status
    # for case (b) without paying a 30s Playwright timeout.
    action_cell = owner_row.locator("td").last
    try:
        cell_text = (action_cell.inner_text(timeout=4000) or "").strip().lower()
    except Exception:
        cell_text = ""
    if "request sent" in cell_text or "request pending" in cell_text:
        print(f"  ⏳ Action cell shows 'Request Sent' — access pending in OV.")
        return None, "ov access request pending (request sent in office access table)"

    action_btn = action_cell.locator("button, a").first
    try:
        office_id = action_btn.get_attribute("data-officeid", timeout=4000) or ""
    except Exception:
        # No clickable element in the cell AND no 'Request Sent' text matched.
        # Most likely the office is in some other non-normal state.
        print(f"  ❌ Action button not clickable — office may be disabled / suspended. "
              f"Cell text: {cell_text!r}")
        return None, "ov row has no impersonate button (office may be disabled)"
    if not office_id:
        print(f"  ❌ Action button missing data-officeid attribute.")
        return None, "ov page error: missing officeId"

    rqst = page_rqst(page)
    if not rqst:
        print(f"  ❌ confirmImpersonate: no rqst token on page")
        return None, "ov page error: missing rqst token"

    # Call the impersonate AJAX endpoint directly (bypasses the SweetAlert).
    # Vanilla fetch (no jQuery `$`) so it survives patchright's isolated
    # evaluate world — the old `$.ajax` path saw `$` as undefined and failed
    # for every owner. Headers mirror $.ajax (X-Requested-With + form body).
    result = page.evaluate(
        """({officeId, rqst}) => (async () => {
            try {
                const resp = await fetch("components/promotions/promotions.cfc", {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: new URLSearchParams({rqst: rqst, officeid: officeId, method: "confirmImpersonate"}).toString()
                });
                const text = await resp.text();
                let parsed; try { parsed = JSON.parse(text); } catch (e) { parsed = null; }
                if (parsed && parsed.data && parsed.data.success) {
                    return {ok: true, redirect: 'index.cfm?p=2&rqst=' + rqst};
                }
                return {ok: false, response: JSON.stringify(parsed).slice(0, 200)};
            } catch (e) {
                return {ok: false, error: String(e)};
            }
        })()""",
        {"officeId": office_id, "rqst": rqst},
    )
    if not result.get("ok"):
        print(f"  ❌ confirmImpersonate failed: {result}")
        return None, "no ov access (impersonate denied)"

    # Navigate to the impersonated portal and read the new rqst token (the
    # server hands back a fresh one for the impersonated session).
    # RETRIED (2026-10-21): this was the one ownerville load in the flow with a
    # single 20s try. The impersonated Welcome page stalled for Sahil and
    # Colten in the same 5:31 captainship run and both daily boards went
    # yellow, though the switch itself had already succeeded — a reload is
    # all it needed. Raises after the last try, same as before.
    url = f"https://v2.ownerville.com/{result['redirect']}"
    for attempt in range(1, 4):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            break
        except Exception as e:  # noqa: BLE001 — patchright TimeoutError et al.
            print(f"  ⚠ impersonated Welcome load stalled (try {attempt}/3): "
                  f"{type(e).__name__}")
            if attempt == 3:
                raise
            page.wait_for_timeout(3000)
    new_rqst = page_rqst(page)
    return new_rqst, "ok"


def _scrape_one_owner(page, ws, days: list[dt.date], rqst: str,
                      backfill_lastweek: bool = False) -> dict:
    """Scrape Time Tracker + Disposition for one owner across the given days,
    fill the Sheet tab, run post-fill ops. Returns stats dict.

    When backfill_lastweek=True the scraped days are written into the FROZEN
    'LAST WEEK' block (by rep name) instead of the live current-week block,
    and the expensive design pass is skipped (the frozen block is already
    styled). Used to recover a last week that was down at the time."""
    _owner_marks["start"] = time.monotonic()
    metrics = (
        list(TT_FIELD_TO_CANONICAL.values())
        + list(DISP_FIELD_TO_CANONICAL.values())
        + ["Total Apps", "New INT", "Upgrades", "DTV", "New Lines"]
    )
    layout = resolve_layout(ws, metrics=metrics, interactive=False)

    # Time Tracker per-day scrape. Some owner portals load slowly, so we
    # retry the initial Time Tracker nav once before giving up.
    tt_url = f"https://v2.ownerville.com/index.cfm?p=510&rqst={rqst}"
    for attempt in (1, 2):
        try:
            page.goto(tt_url, wait_until="domcontentloaded", timeout=45000)
            break
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  ⚠ Time Tracker nav attempt {attempt} timed out; retrying…")
    tt_by_date: dict = {}
    for d in days:
        tt_by_date[d] = scrape_day(page, d)

    # Disposition per-day scrape (uses URL date param, so navigation per day).
    disp_by_date: dict = {}
    for d in days:
        disp_by_date[d] = scrape_disposition_day(page, d, rqst)

    # Merge by (date, rep) → one record per rep per day.
    scraped_by_date: dict = {}
    for d in days:
        by_name: dict = {}
        for r in tt_by_date.get(d, []):
            key = r["name"].lower().strip()
            by_name[key] = {**by_name.get(key, {}), **r}
        for r in disp_by_date.get(d, []):
            key = r["name"].lower().strip()
            by_name[key] = _merge_rep_records(by_name.get(key, {"name": r["name"]}), r)
        scraped_by_date[d] = list(by_name.values())

    if backfill_lastweek:
        # Write into the FROZEN block by name; refresh that block's weekly
        # totals. No design pass — the frozen block is already styled.
        _owner_marks["write"] = time.monotonic()
        bstats = backfill_lastweek_block(ws, scraped_by_date, layout)
        try:
            # Refresh the FROZEN block's derived totals — NOT the top zone.
            # backfill_lastweek_block only writes the raw per-day sale metrics;
            # the per-day "Total Apps" roll-up and the weekly SUM/AVG cells must
            # be recomputed on the frozen rows or they stay stale (Megan
            # 2026-07-06: "Total apps for last week aren't summing"). Order
            # matters: per-day Total Apps first, then the weekly SUM that sums it.
            frozen_rows = _frozen_rep_rows(ws.col_values(layout.rep_name_col))
            if frozen_rows:
                write_per_day_total_apps_formulas(
                    ws, layout, rep_rows=frozen_rows, clear_future=False)
                write_weekly_formulas(ws, layout, rep_rows=frozen_rows)
                # The OFFICE TOTALS row's Total Apps cells froze as 0 too (per-rep
                # was blank at freeze); recompute them now that per-rep is filled.
                refresh_frozen_office_totals_apps(ws, layout, frozen_rows)
        except Exception as e:
            print(f"  ⚠ frozen weekly-formula refresh failed: {e}")
        return {
            "tt_counts": {d.isoformat(): len(tt_by_date[d]) for d in days},
            "disp_counts": {d.isoformat(): len(disp_by_date[d]) for d in days},
            "written": bstats.get("written_cells", 0),
            "skipped": 0,
            "new_reps": [],
        }

    _owner_marks["write"] = time.monotonic()
    stats = fill_owner_tab(ws, scraped_by_date, layout)

    # Cosmetic ops are EXPENSIVE (each = 1-3 Sheets API calls). Skip the
    # whole design pass if fill_owner_tab made no changes — re-applying
    # the same design to an unchanged tab is pure waste.
    if stats["written_cells"] == 0 and not stats["new_reps"]:
        # The 0/x empty-cell defaults MUST still run even when nothing new was
        # written: fill_owner_tab leaves a completed day a rep had zero activity
        # BLANK, and most daily runs write no NEW cells for an owner (the cells
        # already exist), so this pass was always skipped and those blanks never
        # became 0 — the recurring 0-backfill bug. Run just that one op here; the
        # other (cosmetic) design ops are genuinely safe to skip on no changes.
        print(f"  → no new cells — running 0/x empty-cell defaults only")
        for _label, _fn in design_cosmetic_ops(ws, layout):
            if _label == "apply_empty_cell_defaults":
                try:
                    _fn()
                except Exception as e:
                    print(f"  ⚠ apply_empty_cell_defaults failed (ignoring): "
                          f"{type(e).__name__}: {e}")
                break
        return {
            "tt_counts": {d.isoformat(): len(tt_by_date[d]) for d in days},
            "disp_counts": {d.isoformat(): len(disp_by_date[d]) for d in days},
            "written": stats["written_cells"],
            "skipped": stats["skipped_cells"],
            "new_reps": stats["new_reps"],
        }

    # Apply the full owner-tab design. design_cosmetic_ops is the single
    # source of truth (shared with Phase 3) so a run reproduces the WHOLE
    # design. Each op is wrapped — a transient Sheets hiccup on one
    # cosmetic step shouldn't invalidate the owner's data write.
    _owner_marks["design"] = time.monotonic()
    for label, fn in design_cosmetic_ops(ws, layout):
        _op_t0 = time.monotonic()
        try:
            fn()
        except Exception as e:
            print(f"  ⚠ {label} failed (cosmetic, ignoring): {type(e).__name__}: {e}")
        _op_s = time.monotonic() - _op_t0
        if _op_s > SLOW_OP_S:
            print(f"  ⏱ slow design op: {label} took {_op_s:.0f}s")

    # Collapse the blank rows between this week's last rep and the frozen LAST
    # WEEK block so the two charts sit adjacent (the freeze hides this headroom
    # on Monday, but adding reps mid-week un-hides it — Megan 2026-07-06). Runs
    # AFTER the fill+design so reps are already written; safe no-op on an empty
    # top zone.
    try:
        from automations.focus_office_att.daily import hide_top_block_headroom
        hide_top_block_headroom(ws)
    except Exception as e:
        print(f"  ⚠ headroom collapse failed (cosmetic, ignoring): {type(e).__name__}: {e}")

    return {
        "tt_counts": {d.isoformat(): len(tt_by_date[d]) for d in days},
        "disp_counts": {d.isoformat(): len(disp_by_date[d]) for d in days},
        "written": stats["written_cells"],
        "skipped": stats["skipped_cells"],
        "new_reps": stats["new_reps"],
    }



def daily_window_days(today: dt.date) -> list:
    """The days a --daily-window run scrapes: yesterday only (lucy-cleanup,
    2026-12-02). Today is incomplete and the report never shows it."""
    return [today - dt.timedelta(days=1)]

def main() -> int:
    # Pace Sheets calls under Google's quota — the per-owner design pass
    # is read-heavy; without this a full run 429-storms.
    from automations.focus_office_att._ratelimit import install as _install_pacing
    _install_pacing()
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="",
                    help="Comma-separated owner tab names to scrape (rest skipped).")
    ap.add_argument("--skip", default="",
                    help="Comma-separated owner tab names to skip.")
    ap.add_argument("--dry-run", action="store_true",
                    help="List the planned owner-order without scraping.")
    ap.add_argument("--week-start", default=None,
                    help="Monday of week to scrape (YYYY-MM-DD); defaults to current week.")
    ap.add_argument("--daily-window", action="store_true",
                    help="Scrape yesterday only (fast incremental path for "
                         "mid-week daily runs): the day is complete, so its "
                         "numbers are final. Today is not scraped; the report "
                         "only shows completed days.")
    ap.add_argument("--backfill-lastweek", default=None, metavar="MONDAY",
                    help="Backfill the FROZEN 'LAST WEEK' block for the week "
                         "whose Monday is MONDAY (YYYY-MM-DD). Scrapes Fri/Sat/Sun "
                         "of that week and writes them into the LAST WEEK block "
                         "(matched by rep name), NEVER the current week. For "
                         "recovering a last week that was down at the time.")
    args = ap.parse_args()

    only = _parse_csv(args.only)
    skip = _parse_csv(args.skip)

    sh = _fill._client().open_by_key(DEST_SPREADSHEET_ID)
    all_tabs = {t.title: t for t in sh.worksheets()}
    owner_tabs = [t for t in all_tabs if t != "Template"]
    if only:
        owner_tabs = [t for t in owner_tabs if t in only]
    if skip:
        owner_tabs = [t for t in owner_tabs if t not in skip]

    # Skip TERMINATED ICDs — their tab stays (data frozen, per the 'flag, never
    # delete' policy), but we don't waste an impersonation + scrape on an office
    # that no longer exists (e.g. Edgar Muniz II, terminated 2026-07-22, who kept
    # timing out the whole run). An explicit --only overrides, in case a terminated
    # owner's last week still needs a one-off backfill.
    if not only:
        try:
            from automations.shared import terminated_icds as _ti
            _is_terminated = _ti.terminated_lookup()
            _term = [t for t in owner_tabs if _is_terminated(t)]
            if _term:
                owner_tabs = [t for t in owner_tabs if t not in _term]
                print(f"  ⏭ Skipping {len(_term)} terminated ICD(s) "
                      f"(tab kept, not scraped): {', '.join(_term)}")
        except Exception as e:  # noqa: BLE001 — advisory skip must never break a run
            print(f"  ⚠ terminated-ICD skip check skipped ({e})", flush=True)

    today = dt.date.today()
    backfill_lastweek = bool(args.backfill_lastweek)
    if backfill_lastweek:
        # Frozen LAST WEEK recovery: scrape Tue–Sun of the given week and write
        # them into the frozen block. Mon is filled by Monday's run (rarely the
        # one that fails). Widened from Fri/Sat/Sun-only 2026-06-29: a full-week
        # session outage left Tue–Thu empty too, not just the weekend tail.
        # Fills ownerville metrics; production (Tableau) is back-filled separately.
        bf_monday = dt.datetime.strptime(args.backfill_lastweek, "%Y-%m-%d").date()
        days = [bf_monday + dt.timedelta(days=i) for i in (1, 2, 3, 4, 5, 6)]  # Tue–Sun
    elif args.daily_window:
        # Mid-week fast path: scrape YESTERDAY only, now complete and final.
        # Days before it don't change. Today used to be scraped too "for an
        # early read", but daily.py's clear_incomplete_current_days strips
        # today's partial column straight back out after the fill (Megan
        # 2026-06-27: only the completed day before shows), so that was two
        # ownerville page loads per owner thrown away on Lucy 3, the busiest
        # ownerville box (lucy-cleanup, 2026-12-02). The clear stays as a
        # safety net.
        days = daily_window_days(today)
    else:
        if args.week_start:
            monday = dt.datetime.strptime(args.week_start, "%Y-%m-%d").date()
        else:
            monday = today - dt.timedelta(days=today.weekday())
        days = [monday + dt.timedelta(days=i) for i in range(7)
                if monday + dt.timedelta(days=i) <= today]

    # Resume: skip owners already scraped OK in an interrupted run earlier
    # today. Only normal full / daily runs use the checkpoint — targeted
    # --only / --skip / --week-start / --dry-run runs always scrape fresh.
    # --week-start runs (the rebuild's full-week scrapes) DO get the checkpoint
    # now — they're the longest, most interruptible scrapes, so resume matters
    # most there (Megan 2026-06-25: the rebuild restarted from owner 1 every
    # time). run_key includes the week so the last-week (6/15) and this-week
    # (6/22) scrapes never share a checkpoint. --only/--skip/--dry-run and the
    # frozen-block backfill mode still always scrape fresh.
    checkpoint_active = not (only or skip or args.dry_run or backfill_lastweek)
    run_key = (f"{today.isoformat()}|{args.week_start or 'cur'}|"
               f"{'daily' if args.daily_window else 'full'}")
    resumed: list[str] = []
    if checkpoint_active:
        cp = _read_checkpoint()
        if cp and cp.get("run_key") == run_key and _checkpoint_fresh(cp):
            resumed = [o for o in cp.get("completed", []) if o in owner_tabs]
            if resumed:
                _done = set(resumed)
                owner_tabs = [t for t in owner_tabs if t not in _done]
                print(f"↻ Resuming an interrupted run — {len(resumed)} owner(s) "
                      f"already scraped today, {len(owner_tabs)} left.")
        else:
            # No usable checkpoint — start a clean one for this run.
            _write_checkpoint(run_key, [])

    print(f"Plan: scrape {len(owner_tabs)} owner(s); days: {[d.strftime('%a %m/%d') for d in days]}")
    for i, t in enumerate(owner_tabs, 1):
        print(f"  {i:>2}. {t}")
    if args.dry_run:
        print("\n[DRY-RUN] no scraping performed.")
        return 0

    # Owners carried over from an interrupted run already scraped OK.
    results: dict[str, str] = {o: "ok" for o in resumed}
    # Unattended ownerville login via patchright — replaces the debug-Chrome
    # CDP attach (broken on Chrome 148). Megan 2026-05-25.
    from automations.shared.tableau_patchright import ownerville_session
    with ownerville_session(verbose=True) as page:
        print(f"✓ Ownerville session ready. URL: {page.url}")

        # Bound EVERY patchright op so one stuck owner can't hang the whole
        # run. Without this, an unbounded call (e.g. a goto whose networkidle
        # never settles) froze the scrape indefinitely on a single owner
        # (Cody, 2026-06-15). With a cap, the call raises TimeoutError instead,
        # the per-owner except below catches it, and that owner is skipped so
        # the rest of the run finishes. 60s is well above any healthy op.
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)

        aliases_raw = load_aliases()
        if aliases_raw:
            total = sum(len(v) for v in aliases_raw.values())
            print(f"  Loaded {total} owner alias(es) for {len(aliases_raw)} ICD(s) from Sheet")

        # Clear any pre-existing impersonation lock. If Megan's Chrome was
        # left in an impersonated state from a previous (interrupted) run,
        # the server bounces ?p=901 → ?p=2&bounce=990 until exitImpersonate
        # is called. Always safe — returns ok=false if not currently impersonating.
        if _exit_impersonation(page):
            print("  ✓ Cleared lingering impersonation from prior session")

        # Arm the per-owner deadline (SIGALRM fires _on_owner_alarm in the main
        # thread; each owner sets alarm() at the top of its try + cancels in finally).
        if _HAS_ALARM:
            def _on_owner_alarm(signum, frame):
                raise _OwnerTimeout(
                    f"exceeded the {PER_OWNER_TIMEOUT_S // 60}-min per-owner budget")
            signal.signal(signal.SIGALRM, _on_owner_alarm)

        from automations.focus_office_att._ratelimit import take_stats as _sheets_stats
        _sheets_stats()   # drop the pre-loop setup's counters
        for i, owner in enumerate(owner_tabs, 1):
            print(f"\n[{i}/{len(owner_tabs)}] === {owner} ===")
            _owner_marks.clear()
            owner_t0 = time.monotonic()
            scraped_ok = False
            is_master = owner in NO_IMPERSONATE_OWNERS
            try:
                if _HAS_ALARM:
                    signal.alarm(PER_OWNER_TIMEOUT_S)   # start this owner's deadline
                if is_master:
                    # Master-level owner (e.g. Raf) — no impersonation. Get a
                    # fresh master rqst by navigating to root, then scrape
                    # ?p=510 + ?p=89 directly with that rqst.
                    print(f"  → Master-level owner — skipping impersonation")
                    rqst = _capture_master_rqst(page)
                    if not rqst:
                        results[owner] = "no master rqst"
                        continue
                    ws = all_tabs[owner]
                    stats = _scrape_one_owner(page, ws, days, rqst,
                                              backfill_lastweek=backfill_lastweek)
                    scraped_ok = True
                    results[owner] = "ok"
                    if checkpoint_active:
                        _checkpoint_mark_done(run_key, owner)
                    tt = sum(stats["tt_counts"].values())
                    disp = sum(stats["disp_counts"].values())
                    print(f"  ✓ wrote {stats['written']} cell(s); TT={tt} rep-days, "
                          f"Disp={disp} rep-days; +{len(stats['new_reps'])} new rep(s)")
                    continue

                # _navigate_to_office_access navigates the ownerville tab to
                # root + then ?p=901. Works on iteration 1 (no impersonation
                # yet); works on iterations 2+ because we exit_impersonation
                # at the end of each previous iteration, releasing the server
                # lock that would otherwise bounce ?p=901 to ?p=2.
                if not _navigate_to_office_access(page):
                    results[owner] = "couldn't reach Office Access"
                    continue
                rqst, reason = _find_owner_and_impersonate(page, owner, aliases_raw)
                if not rqst:
                    results[owner] = reason
                    continue
                print(f"  ✓ Impersonated; rqst={rqst[:8]}…")
                ws = all_tabs[owner]
                stats = _scrape_one_owner(page, ws, days, rqst,
                                          backfill_lastweek=backfill_lastweek)
                scraped_ok = True
                results[owner] = "ok"
                if checkpoint_active:
                    _checkpoint_mark_done(run_key, owner)
                tt = sum(stats["tt_counts"].values())
                disp = sum(stats["disp_counts"].values())
                print(f"  ✓ wrote {stats['written']} cell(s); TT={tt} rep-days, Disp={disp} rep-days; "
                      f"+{len(stats['new_reps'])} new rep(s)")
            except Exception as e:
                results[owner] = f"exception: {type(e).__name__}: {str(e)[:120]}"
                print(f"  ✗ {results[owner]}")
                traceback.print_exc()
            finally:
                if _HAS_ALARM:
                    signal.alarm(0)     # clear this owner's deadline (success or not)
                print(_owner_timing_line(owner_t0, _owner_marks, time.monotonic(),
                                         _sheets_stats()))
                if is_master:
                    # No impersonation to exit; nothing to do.
                    continue
                # ALWAYS exit impersonation between owners so the master
                # rqst is valid for the next iteration's ?p=901 navigation.
                # Safe even if we didn't successfully impersonate — returns
                # ok=false in that case and we just continue.
                if _exit_impersonation(page):
                    print(f"  ✓ Exited impersonation")
                elif scraped_ok:
                    print(f"  ⚠ Exit-impersonation call didn't succeed; next owner may fail")
    # (ownerville_session closes the browser on exit — no manual teardown)

    print("\n=== SUMMARY ===")
    ok = [o for o, s in results.items() if s == "ok"]
    bad = [(o, s) for o, s in results.items() if s != "ok"]
    print(f"  ✓ {len(ok)} owner(s) scraped OK")
    for o, s in bad:
        print(f"  ✗ {o}: {s}")

    # Persist per-owner results so the daily entrypoint can color tabs
    # (owners that didn't scrape OK = pending OV access → amber).
    #
    # MERGE semantics — when --only is used (e.g. retry just Steve),
    # we MUST NOT wipe out the other owners' statuses from the previous
    # full run. We read the existing file, overlay this run's results
    # on top, and write back. For a full run (no --only filter) we get
    # the same end state as before because every owner appears in
    # `results` anyway.
    try:
        results_path = Path(__file__).resolve().parents[2] / "output" / "focus_office_scrape_results.json"
        results_path.parent.mkdir(parents=True, exist_ok=True)
        merged: dict = {}
        if results_path.exists():
            try:
                prev = json.loads(results_path.read_text())
                merged = dict(prev.get("results", {}) or {})
            except Exception:
                merged = {}
        merged.update(results)   # current run overlays previous
        # Prune owners whose Sheet tab no longer exists. The merge above keeps
        # prior-run statuses (so a scoped --only run doesn't wipe the others),
        # but that also RESURRECTS a removed owner's stale status forever: once
        # a terminated ICD's tab is pulled they drop out of `results`, yet their
        # old "name not found" would linger here and keep tripping the daily
        # INCOMPLETE alarm every run. Removing the tab IS the intended fix for a
        # terminated ICD (commit 1538ea0), so honor it — drop anyone with no live
        # tab (Megan 2026-07-23: Edgar Muniz II removed but still flagged). all_tabs
        # is the full live tab set, so scoped --only runs still keep every present owner.
        # Terminated owners are pruned too: their tab STAYS (flag, never delete),
        # so the tab check alone let their stale miss linger.
        try:
            from automations.shared import terminated_icds as _ti
            _is_term = _ti.terminated_lookup()
        except Exception:  # noqa: BLE001 — never let the prune break the write
            _is_term = lambda _o: False
        merged = _prune_results(merged, all_tabs, _is_term)
        results_path.write_text(json.dumps({
            "run_at": dt.datetime.now().isoformat(timespec="seconds"),
            "results": merged,
        }, indent=2))
    except Exception as e:
        print(f"  ⚠ couldn't write scrape-results file: {e}")

    # Per-owner flagged skips (not in OV / no access) are SURFACED — scrape_results
    # + this SUMMARY + per-tab banners + the daily manifest — and must NOT abort a
    # run that otherwise worked: the rebuild/daily still has to freeze the owners
    # that DID scrape (Megan 2026-06-25: Melik-not-in-OV aborted a clean 27/28
    # rebuild right before the freeze). Fail the run only on a SESSION-level
    # failure (the ownerville rqst died, so owners couldn't reach the console) or
    # if NOTHING scraped at all.
    session_dead = [o for o, s in bad if s.startswith("no master rqst")]
    return 1 if (not ok or session_dead) else 0


if __name__ == "__main__":
    sys.exit(main())
