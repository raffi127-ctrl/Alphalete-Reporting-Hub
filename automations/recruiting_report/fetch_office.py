"""Switch the attached AppStream Chrome to one office + week, scrape the
Retention Report, and extract the 13 funnel metrics we need.

Assumes Chrome is launched with --remote-debugging-port=9222 and you've
already logged into AppStream once. Reuses that session.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, Optional

from patchright.sync_api import sync_playwright, Page, TimeoutError as PWTimeout

from automations.recruiting_report import moved_offices

CDP_URL = "http://localhost:9222"
RETENTION_REPORT_PAGE = "p=701"

# Process-level flags. Once jQuery has been seen to never load (patchright
# stealth context appears to suppress it on AppStream), stop paying the
# wait timeout on every subsequent picker call.
_JQUERY_GIVE_UP = False
_FORM_DUMPED = False

# Map our canonical metric -> (AppStream row label, value type)
# Value types: 'count' (int), 'percent' (parsed from "44%" -> 44),
#              'derived' (computed from other metrics post-scrape)
METRICS: Dict[str, dict] = {
    "sent_to_call_list":          {"as_label": "Sent to Call List",                        "type": "count"},  # raw, used for derived only
    "first_booked":               {"as_label": "Total First Interviews",                   "type": "count"},
    "pct_apps_booked_first":      {"as_label": "Retention Call List",                      "type": "percent"},
    "first_showed":               {"as_label": "First Interviews Showed Up",               "type": "count"},
    "pct_first_retention":        {"as_label": "Retention First Interviews",               "type": "percent"},
    "second_booked":              {"as_label": "Total Second Interviews",                  "type": "count"},
    "second_showed":              {"as_label": "Second Interviews Showed Up",              "type": "count"},
    "pct_second_retention":       {"as_label": "Retention Second Interviews",              "type": "percent"},
    "job_offered":                {"as_label": "Offered Job From Second Round",            "type": "count"},
    "bob":                        {"as_label": "Total Daily Bob",                          "type": "count"},
    "new_starts_scheduled":       {"as_label": "Total New Starts Scheduled",               "type": "count"},
    "new_starts_showed":          {"as_label": "New Starts Showed Up",                     "type": "count"},
    "pct_new_start_retention":    {"as_label": "Retention New Starts Scheduled",           "type": "percent"},
    "removed_from_process_emails": {"as_label": "Removed From Process Emails",             "type": "count"},
    "emails_received":             {"as_label": "Emails Received",                          "type": "count"},
    "manual_apps_entry":           {"as_label": "Manual Apps Entry",                        "type": "count"},
    "pct_first_showed_booked_2nd": {"as_label": "Retention First Showed Up Booked Second",  "type": "percent"},
    # Derived (computed from above). Order matters — total_applies must
    # be computed before duplicate_pct since duplicate_pct depends on it.
    "pct_job_offered_retention":  {"derived": ("job_offered", "second_showed"),                       "type": "derived"},
    "pct_bob_conversion":         {"derived": ("bob", "job_offered"),                                 "type": "derived"},
    "pull":                       {"derived": "sum_sent_manual",                                       "type": "derived"},
    "total_applies":              {"derived": "sum_pull_removed",                                       "type": "derived"},
    "duplicate_pct":              {"derived": ("removed_from_process_emails", "pull"),                "type": "derived"},
}


def _attach() -> tuple:
    """Returns (browser, page) of the attached AppStream tab."""
    p = sync_playwright().start()
    browser = p.chromium.connect_over_cdp(CDP_URL)
    target = None
    for ctx in browser.contexts:
        for page in ctx.pages:
            if "applicantstream" in page.url:
                target = page
                break
        if target:
            break
    if not target:
        raise SystemExit("No applicantstream tab open in attached Chrome")
    return p, browser, target


def _dismiss_overlays(page: Page) -> None:
    """Close any open AppStream top-bar dropdowns (Settings, etc.) that would
    intercept clicks on #searchMC. Hovering the topBar opens menus that float
    over the office search input; Playwright then refuses the click.

    Press Escape, then click a neutral area near the page top-left, then
    move the mouse far away so no hover-menu is re-triggered."""
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    try:
        page.locator("body").click(position={"x": 5, "y": 5}, timeout=2000)
    except Exception:
        pass
    try:
        page.mouse.move(2000, 2000)
    except Exception:
        pass


def _focus_search_box(page: Page) -> bool:
    """Click into #searchMC so we can type into it. Returns False if the box
    isn't on the page (caller should reload the console). The force-click
    fallback is bounded to 8s so a genuinely-missing box fails fast instead of
    burning the default 30s (Eve, 2026-06-02)."""
    if page.locator("#searchMC").count() == 0:
        return False
    try:
        page.locator("#searchMC").click(timeout=8000)
        return True
    except Exception:
        # Hover-menu re-opened over it — force-click ignores the intercept.
        try:
            page.locator("#searchMC").click(force=True, timeout=8000)
            return True
        except Exception:
            return False


def _console_tokens(page: Page) -> list:
    """Every rqst SSO token that could re-key this session's console, best
    first: the one in the current URL, then the context's rqst_<TOKEN> cookies.

    THE URL IS NOT A SOURCE OF TRUTH FOR THE TOKEN (2026-09-18). "Get Report"
    POSTs to index.cfm, so from the first submitted week onward `page.url` is a
    bare https://applicantstream.com/index.cfm with no rqst= on it — and that is
    the state the page is in for nearly the whole run. Reading the token off the
    URL alone therefore finds it exactly when nothing needs it and misses it
    exactly when something does.

    The cookies are where the login keeps it: tableau_patchright's
    _reuse_appstream_storage_state re-keys a console off the same rqst_<TOKEN>
    cookie names. Asking them here is the same recovery that demonstrably works
    — it is why the NEXT captainship's fresh login healed the run every time
    this reload could not."""
    out = []
    m = re.search(r"rqst=([A-Z0-9-]+)", page.url or "", re.I)
    if m:
        out.append(m.group(1))
    try:
        for c in page.context.cookies():
            name = str(c.get("name") or "")
            if name.startswith("rqst_"):
                tok = name[len("rqst_"):]
                if tok and tok not in out:
                    out.append(tok)
    except Exception:  # noqa: BLE001 — a recovery probe must never raise
        pass
    return out


def _reload_console(page: Page) -> None:
    """Navigate back to a page that carries the #searchMC switcher, reusing the
    session's rqst token. Used when the switcher has gone missing (the page
    drifted off the AppStream console).

    Tries every token _console_tokens knows and keeps the first that actually
    paints #searchMC. A stale or missing rqst does not error — it quietly serves
    Login — so "the goto returned" is never the same fact as "the console is
    back", and only the selector settles it.

    WHY THIS MATTERS (2026-09-18). One "Get Report" click hung for its full 30s
    on Chan Park - LA's last week and left the page off the console. Every later
    office on that tab then landed here, found no rqst= in the post-submit URL,
    fell through to a bare index.cfm — Login, no switcher — and raised
    "#searchMC not present even after a console reload". So ONE flaked submit
    dropped Chan Park - LA, Chan Park - MS and COEL REIF out of the Daily Focus
    fill, and the tab only recovered when the next captainship logged in again.
    This function is the cascade stop: it has to be able to actually reload."""
    for tok in _console_tokens(page):
        try:
            page.goto(f"https://applicantstream.com/index.cfm?rqst={tok}&p=701",
                      wait_until="domcontentloaded")
            page.wait_for_selector("#searchMC", timeout=8_000)
            return
        except Exception:  # noqa: BLE001 — stale token; try the next one
            continue
    # Nothing re-keyed the console. Land on index.cfm anyway so the caller's own
    # "#searchMC not present" describes the page it is actually looking at.
    try:
        page.goto("https://applicantstream.com/index.cfm",
                  wait_until="domcontentloaded")
    except Exception:  # noqa: BLE001 — the caller reports the missing switcher
        pass
    page.wait_for_timeout(1500)


def _office_in_account(page: Page, office_id: str) -> Optional[bool]:
    """Does this AppStream account's own office list contain `office_id`?

    True/False when the switcher carries a PRELOADED source array — the same
    array list_all_offices scrapes, i.e. the account's own list of offices — so
    it answers the question without depending on the dropdown having painted.
    None when the autocomplete is server-side and there is no local list to ask.

    Read-only: never types, clicks or navigates."""
    try:
        ids = page.evaluate(
            """
            () => {
              if (typeof jQuery === 'undefined') return null;
              const inst = jQuery('#searchMC').autocomplete('instance');
              if (!inst) return null;
              const src = inst.options.source;
              if (!Array.isArray(src)) return null;
              return src.map(it => {
                if (it && typeof it === 'object') {
                  const id = it.id ?? it.value ?? it.label ?? '';
                  return String(id).split('
')[0].trim();
                }
                return String(it ?? '').split('
')[0].trim();
              });
            }
            """
        )
    except Exception:  # noqa: BLE001 — a probe must never break the switch
        return None
    if not ids:
        return None
    return str(office_id).strip() in {str(i).strip() for i in ids}


def _switch_office(page: Page, office_id: str, owner_hint: str = "",
                   *, confirm_denial: bool = False) -> bool:
    """Type into searchMC and select the matching office. Wait for page load.

    Returns False when the office is not reachable from the logged-in AppStream
    account — which the recruiting callers turn into "needs access".

    confirm_denial=True: never return False on a guess. The 2026-08-29 fix below
    made the dropdown WAIT instead of snapshotting it, which killed the common
    race — but it still returns False when the dropdown never answers at all,
    and "the account can't reach this office" is not the same fact as "nothing
    rendered in 16s". On 2026-09-01 that posted Frank Matos, Jose Velasquez and
    Joseph Delgado to #claudecorrections as "AppStream refused these — needs
    access"; all three had pulled clean the day before and carry a full previous
    week on Colten Wright's tab. daily_focus files a denial under `denied`,
    which is deliberately NEVER retried, so a false one costs the day's data and
    sends somebody off requesting access they already have.

    So under this flag a no-match is only reported as a denial when something
    actually says so — the account's own office list lacks the office, or a
    dropdown really did answer without it. Otherwise we raise, which the callers
    already read as transient and retry. Off by default so the single-office
    callers (resume_pushing, oat_processing, funnel_board, recruiter_retention)
    keep the plain True/False contract they were written against."""
    _dismiss_overlays(page)
    if not _focus_search_box(page):
        # #searchMC absent — the page drifted off the AppStream console. Reload
        # the console once (reusing the rqst token) and retry before giving up.
        # Without this, one missing switcher 30s-timed-out the whole run and the
        # dead tab cascaded into every later owner (Eve, 2026-06-02).
        _reload_console(page)
        _dismiss_overlays(page)
        if not _focus_search_box(page):
            raise PWTimeout("#searchMC not present even after a console reload")
    # Find the matching item in the autocomplete dropdown. Match strictly on
    # office_id — DO NOT fall back to the first item, because that would write
    # the wrong office's data to this tab.
    #
    # WAIT for the dropdown, don't snapshot it. The old fixed 800ms peek raced
    # AppStream's autocomplete: under load zero items had rendered yet, the
    # "not accessible" branch fired, and office 23411 failed every switch for a
    # whole afternoon (2026-08-29) on an account that plainly had it. Poll up to
    # ~8s, and retype once before giving up — only an ANSWERED dropdown with no
    # matching row means the office truly isn't on this account.
    target_item = None
    answered = False        # did the dropdown ever come back with ANY row?
    for attempt in range(2):
        page.locator("#searchMC").fill("")
        page.locator("#searchMC").type(office_id, delay=30)
        for _ in range(16):                     # up to ~8s per attempt
            page.wait_for_timeout(500)
            items = page.locator(".ui-autocomplete li, .ui-menu li").all()
            for item in items:
                try:
                    if office_id in item.inner_text():
                        target_item = item
                        break
                except Exception:  # noqa: BLE001 — item detached mid-read
                    continue
            if items:
                answered = True
            if target_item is not None or items:
                break
        if target_item is not None:
            break
    if not target_item:
        if not confirm_denial or answered:
            # The dropdown answered and held no row for this id — a real access
            # gap. (Callers without confirm_denial keep the old contract.)
            return False
        # It never answered. That is not the same fact, so ask the switcher's
        # own office list before letting anyone post "needs access".
        if _office_in_account(page, office_id) is False:
            return False
        raise PWTimeout(
            "office %s: the switcher never answered after 2 attempts — not "
            "reporting that as an access denial" % office_id)

    # Click the item — this triggers AppStream's office-switch (page reload).
    # 30s + domcontentloaded (was 15s + "load"): ApplicantStream's report page is
    # heavy (jQuery/select2/socket.io), so waiting for full "load" routinely blew
    # the 15s budget and surfaced as a per-ICD timeout every run (Megan 2026-06-25,
    # "running with no errors"). The office switch IS the navigation, so a ready
    # DOM is enough — the caller's week-set + table read wait on the data after.
    #
    # A STALE ITEM MUST NOT HANG THE RUN (2026-10-20). The dropdown can
    # re-render between finding the row and clicking it; the row we hold is
    # then detached/hidden and click() waited its full 30s on every office --
    # daily_focus ran out its 45-minute budget 5 times in two weeks on exactly
    # "Locator.click: Timeout 30000ms ... waiting for element to be visible".
    # Click with a short wait; if the row went stale, retype and click the
    # FRESH row for this exact office id (still never the first item).
    #
    # no_wait_after=True ON EVERY CLICK HERE (2026-10-21). Without it click()
    # also waits for the navigation it starts, inside ITS OWN 8s — and the
    # office switch IS a slow reload. 10/21 4am: "click action done — waiting
    # for scheduled navigations to finish" → Timeout 8000ms, on clicks that had
    # worked, dozens of times; German Lopez + JR Young lost last week's pull.
    # The click budget is for landing the click; expect_navigation (30s) owns
    # the reload wait.
    try:
        with page.expect_navigation(timeout=30000, wait_until="domcontentloaded"):
            target_item.click(timeout=8000, no_wait_after=True)
        return True
    except PWTimeout:
        print("[switch] office %s: dropdown row went stale before the click — "
              "retyping once" % office_id, flush=True)
    page.locator("#searchMC").fill("")
    page.locator("#searchMC").type(office_id, delay=30)
    fresh = page.locator(".ui-autocomplete li:visible, .ui-menu li:visible",
                         has_text=office_id).first
    try:
        fresh.wait_for(state="visible", timeout=8000)
        with page.expect_navigation(timeout=30000, wait_until="domcontentloaded"):
            fresh.click(timeout=8000, no_wait_after=True)
    except PWTimeout:
        raise PWTimeout("office %s: the switcher row would not take a click "
                        "after a retype — transient, retried by the caller"
                        % office_id)
    return True


def _set_week_and_submit(page: Page, week_start: dt.date,
                         _second_try: bool = False) -> None:
    """Set weekStart input to the target Sunday and submit the form.

    The input is a jQuery UI datepicker (readonly). To change its value we use
    the datepicker's setDate API rather than mutating the DOM, then submit."""
    global _JQUERY_GIVE_UP, _FORM_DUMPED
    formatted_dash = f"{week_start.month:02d}-{week_start.day:02d}-{week_start.year}"
    formatted_slash = f"{week_start.month:02d}/{week_start.day:02d}/{week_start.year}"
    current = page.locator("#weekStart").input_value()
    print(f"[picker] target={formatted_dash} BEFORE setDate: input_value={current!r}",
          flush=True)
    if current in (formatted_dash, formatted_slash):
        print("[picker] already on target week — skipping setDate", flush=True)
        return  # already on the right week

    # AppStream's datepicker is initialized by an async-loaded jQuery+UI bundle.
    # Under patchright stealth, the page reaches DOMContentLoaded before that
    # bundle finishes, so a setDate call here hits an undefined jQuery and
    # falls through to a no-op direct-value write — the form then submits
    # the server-rendered default week (Megan, 2026-05-26 diagnostic run).
    # Wait for jQuery+plugin once; if it genuinely never loads, give up on
    # the wait for the rest of the process so we don't eat 8s per call.
    if not _JQUERY_GIVE_UP:
        try:
            page.wait_for_function(
                "typeof jQuery !== 'undefined' && jQuery.fn && !!jQuery.fn.datepicker",
                timeout=8000,
            )
            print("[picker] jQuery+datepicker ready", flush=True)
        except PWTimeout:
            _JQUERY_GIVE_UP = True
            print("[picker] jQuery+datepicker never loaded after 8s — "
                  "giving up on wait for the rest of this process", flush=True)

    # Diagnostic: confirm jQuery + datepicker are actually present in this
    # context (patchright stealth has been suspected of stripping them).
    env = page.evaluate(
        """() => ({
          jq:      typeof jQuery !== 'undefined',
          dp:      typeof jQuery !== 'undefined' && !!jQuery.fn && !!jQuery.fn.datepicker,
          dpInstance: (typeof jQuery !== 'undefined' && jQuery('#weekStart').length)
                       ? !!jQuery('#weekStart').data('datepicker') : null,
        })"""
    )
    print(f"[picker] env: jQuery={env.get('jq')} datepicker={env.get('dp')} "
          f"#weekStart has datepicker instance={env.get('dpInstance')}", flush=True)

    # One-shot dump of the form's inputs when jQuery is genuinely missing.
    # If there's a hidden field the datepicker syncs to (separate from
    # #weekStart), we'll see it here and can set it directly.
    if not env.get("jq") and not _FORM_DUMPED:
        _FORM_DUMPED = True
        form_info = page.evaluate(
            """() => {
              const ws = document.getElementById('weekStart');
              const form = ws && ws.form;
              const inputs = form
                ? Array.from(form.querySelectorAll('input, select, textarea'))
                  .map(i => ({name: i.name, type: i.type, id: i.id,
                              value: (i.value || '').slice(0, 60)}))
                : [];
              return {
                action: form ? form.action : null,
                method: form ? form.method : null,
                inputs,
                scripts: Array.from(document.scripts)
                              .map(s => s.src || '<inline>')
                              .slice(0, 30),
              };
            }"""
        )
        print(f"[picker][form-dump] action={form_info.get('action')} "
              f"method={form_info.get('method')}", flush=True)
        for inp in form_info.get("inputs", []):
            print(f"[picker][form-dump]   input name={inp['name']!r} "
                  f"type={inp['type']!r} id={inp['id']!r} value={inp['value']!r}",
                  flush=True)
        for src in form_info.get("scripts", []):
            print(f"[picker][form-dump]   <script src={src!r}>", flush=True)

    # The server reads the HIDDEN #startDate2 input (slash format), NOT the
    # visible #weekStart text input. The jQuery UI datepicker normally syncs
    # both via setDate, but under patchright the plugin isn't always loaded
    # in time — so we set both inputs directly and skip the plugin entirely.
    # (Found via 2026-05-26 form-dump: both fields are part of the same
    # POST form to index.cfm; startDate2 is what the backend deserializes.)
    set_result = page.evaluate(
        """
        ({dash, slash}) => {
          const out = {tried: [], finalValues: {}};
          const visible = document.getElementById('weekStart');
          if (visible) {
            visible.removeAttribute('readonly');
            visible.value = dash;
            visible.dispatchEvent(new Event('change', {bubbles: true}));
            visible.dispatchEvent(new Event('blur',   {bubbles: true}));
            out.tried.push('#weekStart=' + dash);
            out.finalValues.weekStart = visible.value;
          }
          const hidden = document.getElementById('startDate2');
          if (hidden) {
            hidden.value = slash;
            hidden.dispatchEvent(new Event('change', {bubbles: true}));
            out.tried.push('#startDate2=' + slash);
            out.finalValues.startDate2 = hidden.value;
          } else {
            out.tried.push('NO #startDate2 hidden input on page');
          }
          return out;
        }
        """,
        {"dash": formatted_dash, "slash": formatted_slash},
    )
    print(f"[picker] setDate result: tried={set_result.get('tried')} "
          f"finalValues={set_result.get('finalValues')}",
          flush=True)
    after = page.locator("#weekStart").input_value()
    print(f"[picker] AFTER setDate, BEFORE submit: input_value={after!r}", flush=True)

    # Wait for domcontentloaded, not 'load': the Retention Report table is
    # server-rendered HTML (present at DOMContentLoaded), so waiting for every
    # sub-resource just invites a nav timeout on a slow AppStream evening — the
    # exact 'Timeout 15000ms … waiting for navigation until load' that skipped
    # Colten Wright + Rafael Hidalgo's last-week pulls (2026-07-01). 30s budget
    # matches the office-switch nav on _switch_office above. If the table isn't
    # ready, _scrape_metrics reads empty → the caller's retry/skip handles it.
    # THE SUBMIT CLICK MUST NOT HANG EITHER (2026-10-20). After the switch-
    # click fix, the 10/20 rerun still logged "Locator.click: Timeout 30000ms"
    # here, on Submit: a page not settled after the office switch (or a
    # left-open dropdown over the button) made click() wait its full 30s, office
    # after office. Short wait; on a miss, clear overlays, get back to the
    # report, redo the week + submit ONCE, then raise fast (callers retry).
    # no_wait_after=True: same trap as the switch click — see _switch_office.
    try:
        with page.expect_navigation(timeout=30000, wait_until="domcontentloaded"):
            page.locator('input[name="submit"][type="submit"]').first.click(
                timeout=10000, no_wait_after=True)
    except PWTimeout:
        if _second_try:
            raise PWTimeout("week %s: Submit would not take a click after a "
                            "retry — transient, retried by the caller"
                            % formatted_dash)
        print("[picker] Submit did not take the click — clearing overlays and "
              "redoing the week once", flush=True)
        _dismiss_overlays(page)
        _ensure_on_retention_report(page)
        return _set_week_and_submit(page, week_start, _second_try=True)
    post_nav = page.locator("#weekStart").input_value()
    print(f"[picker] AFTER submit/navigation: input_value={post_nav!r} url={page.url[:120]}",
          flush=True)


def _ensure_on_retention_report(page: Page) -> None:
    """If we got bumped off the retention report after switch, navigate back.

    Same token rule as _reload_console, for the same reason: the post-submit URL
    carries no rqst=, so this used to raise "Cannot find rqst token in URL" on
    the very pages it was written to rescue. The session cookies are asked too,
    and each candidate is kept only if it lands us back on p=701."""
    if RETENTION_REPORT_PAGE in page.url:
        return
    tokens = _console_tokens(page)
    if not tokens:
        raise RuntimeError(f"Cannot find rqst token in URL or cookies: {page.url}")
    for tok in tokens:
        page.goto(f"https://applicantstream.com/index.cfm?rqst={tok}&p=701",
                  wait_until="load")
        if RETENTION_REPORT_PAGE in page.url:
            return
    # No token put us back on the report. Fall through rather than raise: the
    # scrape below reads empty and the caller's existing retry/skip path handles
    # it, which is what happened before there was more than one token to try.


def _scrape_metrics(page: Page) -> Dict[str, Optional[float]]:
    """Read the Retention Report; return parsed values for every metric."""
    # The big retention table is index 1. The "View Details" tooltip data for
    # Removed-From-Process-Emails appears as separate small tables (1 row, 2
    # cells each) elsewhere on the page — we use them to compute Duplicate %.
    payload = page.evaluate(
        """
        () => {
          const tables = document.querySelectorAll('table');
          if (tables.length < 2) return null;

          // Main retention table: rows of [label, ..., weekly_total]
          const main = [];
          tables[1].querySelectorAll('tr').forEach(tr => {
            const cells = tr.querySelectorAll('th, td');
            if (cells.length < 2) return;
            const first = (cells[0].innerText || '').trim();
            const last  = (cells[cells.length - 1].innerText || '').trim();
            main.push([first, last]);
          });

          // Small 1-row reason-tooltip tables (skip the first 2 tables which
          // are header + main). Each "View Details" hover box is a run of these;
          // group them by the box that holds them so the Removed-From-Process
          // box can be told apart from the Removed-from-Call-List one.
          const reasons = [];
          const boxOf = (t) => {
            let el = t.parentElement;
            while (el && el !== document.body) {
              const txt = (el.textContent || '');
              if (/lock box/i.test(txt) || (el.id && el.tagName === 'DIV')) return el;
              el = el.parentElement;
            }
            return t.parentElement;
          };
          const boxes = [];
          tables.forEach((t, i) => {
            if (i < 2) return;
            if (tables[1].contains(t)) return;
            const trs = t.querySelectorAll('tr');
            if (trs.length !== 1) return;
            const cells = trs[0].querySelectorAll('td, th');
            if (cells.length !== 2) return;
            // One hover box can be several elements sharing ONE id (live page
            // 2026-11-11: three 'sticky_RmvFromProcessEmails', one per reason),
            // so group by the id, not the element.
            const box = boxOf(t);
            const key = box.id || box;
            let g = boxes.findIndex(b => (b.id || b) === key);
            if (g < 0) { boxes.push(box); g = boxes.length - 1; }
            reasons.push([
              (cells[0].innerText || '').trim(),
              (cells[1].innerText || '').trim(),
              g,
            ]);
          });

          // Which box belongs to the Removed From Process Emails row: the one
          // whose id the row's markup points at. Falls back to the first box
          // (it is the first "View Details" on the page).
          let processBox = boxes.length ? 0 : -1;
          tables[1].querySelectorAll('tr').forEach(tr => {
            const c0 = tr.querySelector('th, td');
            if (!c0 || !/^Removed From Process Emails/i.test((c0.innerText || '').trim())) return;
            const html = tr.outerHTML;
            const g = boxes.findIndex(b => b.id && html.includes(b.id));
            if (g >= 0) processBox = g;
          });
          // AppStream names it outright — trust that over everything above.
          const named = boxes.findIndex(b => /RmvFromProcessEmails/i.test(b.id || ''));
          if (named >= 0) processBox = named;
          const boxIds = boxes.map(b => (b.id || b.className || b.tagName));

          return {main, reasons, processBox, boxIds};
        }
        """
    )
    if payload is None:
        return {}

    label_to_value = {label: value for label, value in payload["main"] if label and value}

    def _lookup(needle: str) -> Optional[str]:
        """Find a value by row label. Tries exact match, then a startswith
        match (the AS report appends 'View Details' link text to some rows)."""
        if needle in label_to_value:
            return label_to_value[needle]
        for label, value in label_to_value.items():
            if label.startswith(needle):
                return value
        return None

    parsed: Dict[str, Optional[float]] = {}
    for metric_key, meta in METRICS.items():
        if meta["type"] == "derived":
            continue
        raw = _lookup(meta["as_label"])
        parsed[metric_key] = _parse_value(raw, meta["type"]) if raw is not None else None

    # Compute derived metrics. Dict iteration order respects insertion order
    # (Python 3.7+), so deps must be defined before dependents in METRICS.
    for metric_key, meta in METRICS.items():
        if meta["type"] != "derived":
            continue
        derived = meta["derived"]
        if isinstance(derived, tuple):
            num_key, den_key = derived
            n, d = parsed.get(num_key), parsed.get(den_key)
            if n is None or d is None:
                parsed[metric_key] = None
            elif not d:  # divide-by-zero — show 0% rather than blank
                parsed[metric_key] = 0
            else:
                parsed[metric_key] = round((n / d) * 100)
        elif derived == "sum_sent_manual":
            n, m = parsed.get("sent_to_call_list"), parsed.get("manual_apps_entry")
            parsed[metric_key] = int((n or 0) + (m or 0)) if (n is not None or m is not None) else None
        elif derived == "sum_pull_removed":
            p, r = parsed.get("pull"), parsed.get("removed_from_process_emails")
            parsed[metric_key] = int((p or 0) + (r or 0)) if (p is not None or r is not None) else None
        else:
            parsed[metric_key] = None
    parsed.update(_duplicate_metrics(payload, parsed))
    return parsed


DUPLICATE_REASON_RE = re.compile(r"duplicate", re.I)
LAST_DUPLICATE_DEBUG: dict = {}


def _duplicate_metrics(payload: dict, parsed: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Raf's Duplicate % (Loom 2026-11-10): hover "View Details" on Removed
    From Process Emails, take the Duplicate/Already Interviewed count, divide
    by Emails Received. Total Applies becomes Emails Received.

    Every reason in that box whose name says "duplicate" counts (some offices
    split it into "Duplicate", "Auto Process - Duplicate", "Duplicate /
    Already Interviewed"). No box on the page -> None, so nothing is written
    rather than a fake 0."""
    out: Dict[str, Optional[float]] = {
        "duplicates": None, "total_applies_v2": None, "duplicate_pct_v2": None}
    emails = parsed.get("emails_received")
    out["total_applies_v2"] = emails
    reasons = payload.get("reasons") or []
    box = payload.get("processBox", -1)
    global LAST_DUPLICATE_DEBUG
    LAST_DUPLICATE_DEBUG = {"processBox": box, "boxIds": payload.get("boxIds"),
                            "reasons": reasons}
    if box is None or box < 0 or not reasons:
        return out
    dup = 0
    for r in reasons:
        if len(r) >= 3 and r[2] == box and DUPLICATE_REASON_RE.search(r[0] or ""):
            dup += _parse_value(r[1], "count") or 0
    out["duplicates"] = int(dup)
    if emails is not None:
        out["duplicate_pct_v2"] = round(dup / emails * 100) if emails else 0
    return out


def _parse_value(raw: str, type_: str) -> Optional[float]:
    """Parse an AS cell. Empty / '-' / unparseable values are treated as 0
    rather than None, so the corresponding Sheet cell shows '0' / '0%' instead
    of staying blank. Use None only when truly unrecoverable (label missing)."""
    raw = raw.strip()
    if type_ == "percent":
        m = re.search(r"-?\d+(\.\d+)?", raw.replace(",", ""))
        return float(m.group()) if m else 0
    # count
    raw = raw.replace(",", "")
    if raw == "" or raw == "-":
        return 0
    try:
        return int(raw) if "." not in raw else float(raw)
    except ValueError:
        return 0


def fetch_one(page: Page, office_id: str, owner_hint: str, week_start: dt.date) -> Dict[str, Optional[float]]:
    """Switch to one office + week and return the 19 weekly-total metrics.
    An owner between two offices reads whichever has numbers (moved_offices)."""
    return moved_offices.read(
        office_id, lambda oid: _fetch_one(page, oid, owner_hint, week_start),
        label=f"{owner_hint} week {week_start}")


def _fetch_one(page: Page, office_id: str, owner_hint: str, week_start: dt.date) -> Dict[str, Optional[float]]:
    if not _switch_office(page, office_id, owner_hint, confirm_denial=True):
        return {}
    _ensure_on_retention_report(page)
    _set_week_and_submit(page, week_start)
    page.wait_for_timeout(500)
    return _scrape_metrics(page)


# Day index in the AS retention table (0-indexed within row cells).
# Cell 0 = label, cells 1-7 = Sun..Sat, cell 8 = Weekly Total.
AS_DAY_CELL_INDEX = {
    "sunday": 1, "monday": 2, "tuesday": 3, "wednesday": 4,
    "thursday": 5, "friday": 6, "saturday": 7,
}


def _scrape_metrics_per_day(page: Page) -> Dict[str, Dict[str, Optional[float]]]:
    """Scrape the AS Retention Report and return per-day values per metric.
    Returns {metric_key: {"monday": value, "tuesday": value, ...}}."""
    payload = page.evaluate(
        """
        () => {
          const tables = document.querySelectorAll('table');
          if (tables.length < 2) return null;
          const main = [];
          tables[1].querySelectorAll('tr').forEach(tr => {
            const cells = tr.querySelectorAll('th, td');
            if (cells.length < 2) return;
            main.push(Array.from(cells).map(c => (c.innerText || '').trim()));
          });
          return main;
        }
        """
    )
    if payload is None:
        return {}

    label_to_cells: Dict[str, list] = {}
    for row in payload:
        if not row:
            continue
        label = row[0]
        if label and label not in label_to_cells:
            label_to_cells[label] = row

    def _lookup(needle: str):
        if needle in label_to_cells:
            return label_to_cells[needle]
        for label, cells in label_to_cells.items():
            if label.startswith(needle):
                return cells
        return None

    result: Dict[str, Dict[str, Optional[float]]] = {}
    for metric_key, meta in METRICS.items():
        if meta["type"] == "derived":
            continue
        cells = _lookup(meta["as_label"])
        per_day: Dict[str, Optional[float]] = {}
        for day, idx in AS_DAY_CELL_INDEX.items():
            if cells and idx < len(cells):
                per_day[day] = _parse_value(cells[idx], meta["type"])
            else:
                per_day[day] = None
        result[metric_key] = per_day

    # Compute derived per-day from raw per-day values (same formulas as weekly)
    for metric_key, meta in METRICS.items():
        if meta["type"] != "derived":
            continue
        derived = meta["derived"]
        per_day = {}
        for day in AS_DAY_CELL_INDEX:
            if isinstance(derived, tuple):
                num_key, den_key = derived
                n = result.get(num_key, {}).get(day)
                d = result.get(den_key, {}).get(day)
                if n is None or d is None:
                    per_day[day] = None
                elif not d:
                    per_day[day] = 0
                else:
                    per_day[day] = round((n / d) * 100)
            elif derived == "sum_sent_manual":
                n = result.get("sent_to_call_list", {}).get(day)
                m = result.get("manual_apps_entry", {}).get(day)
                per_day[day] = int((n or 0) + (m or 0)) if (n is not None or m is not None) else None
            elif derived == "sum_pull_removed":
                p = result.get("pull", {}).get(day)
                r = result.get("removed_from_process_emails", {}).get(day)
                per_day[day] = int((p or 0) + (r or 0)) if (p is not None or r is not None) else None
            else:
                per_day[day] = None
        result[metric_key] = per_day
    return result


def fetch_one_daily(page: Page, office_id: str, owner_hint: str, week_start: dt.date):
    """Like fetch_one but returns per-day breakdown instead of weekly totals.
    Returns {} if the office is not accessible — a CONFIRMED denial (see
    _switch_office's confirm_denial), never a dropdown that stayed silent."""
    return moved_offices.read(
        office_id, lambda oid: _fetch_one_daily(page, oid, owner_hint, week_start),
        label=f"{owner_hint} week {week_start} (daily)")


def _fetch_one_daily(page: Page, office_id: str, owner_hint: str, week_start: dt.date):
    if not _switch_office(page, office_id, owner_hint, confirm_denial=True):
        return {}
    _ensure_on_retention_report(page)
    _set_week_and_submit(page, week_start)
    page.wait_for_timeout(500)
    return _scrape_metrics_per_day(page)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--office-id", required=True)
    ap.add_argument("--owner", default="", help="for log messages")
    ap.add_argument("--week-start", required=True, help="Sunday at start of week, YYYY-MM-DD")
    args = ap.parse_args()
    week_start = dt.date.fromisoformat(args.week_start)

    p, browser, page = _attach()
    try:
        result = fetch_one(page, args.office_id, args.owner, week_start)
    finally:
        p.stop()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
