"""Playwright driver for ApplicantStream.

WHY PLAYWRIGHT: ApplicantStream is a private site behind Cloudflare with no
public API, so Python has to drive a real browser.

STRUCTURE CONFIRMED FROM THE LIVE SITE (2026-07-21):
  * ColdFusion app. Every page is a URL:
        https://applicantstream.com/index.cfm?rqst=<TOKEN>&p=<PAGE>
    <TOKEN> is a per-session id in every link; we capture it once after login.
  * Page numbers:  Calendar 102 | Call List 501 | Retention Details 701
  * Office picker = jQuery UI autocomplete input #searchMC. Typing an office id
    shows a .ui-autocomplete dropdown whose item reads:
        "<officeId>\n<Owner Name>\n<Company>"   e.g. "11280 / Rafael Hidalgo /
    ALPHALETE MARKETING, INC." -- so we also read the OWNER NAME from it.
  * On the Retention Details report (p=701, weekly grid), each numeric cell is a
    link to a detail page:
        index.cfm?p=715&rqst=<TOKEN>&count=<n>&dt=<serial>&accId=<officeInternalId>
                 &id=<Row_Id>&...
    Row ids seen: "Sent_to_Call_List", "Total_Second_Interviews".
    So we don't fight a modal -- we grab the cell's <a href> and navigate to it.
  * The detail page (p=715) is a plain table:
        col 0 = row number, then the data columns, then a trailing action col.
        "Sent to Call List"        data cols: First Name, Last Name, Email,
                                   Phone, Job Board, Date and Time, Ad  (7)
        "Total Second Interviews"  data cols: First Name, Last Name, Email,
                                   Phone, Done By 1st, Done By 2nd, Job Board,
                                   Date and Time, Ad  (9)
    Detail header text: "For Date: <Weekday>, <Mon d, yyyy> | Total Apps: <n>".
    "Export to CSV" button = #btnCSV_popup (client-side download).

STILL VERIFY (Calendar workflows only): the calendar day-view (p=102) is an
interactive grid with per-applicant dropdowns (Offer Position / Done By /
Follow Up) and an Action column showing e.g. "Brought on Board (Jul 27)".
Reading those statuses is marked `# >>> VERIFY` in confirm_first_day.py /
update_second_round.py.

CLOUDFLARE / SESSION: persistent context in USER_DATA_DIR. First run headed
(HEADLESS=0) you clear Cloudflare + log in once; the session is reused after.
"""
from __future__ import annotations  # Lucy 2 / mini run Python 3.9

import datetime as dt
import re
from contextlib import contextmanager
# NEITHER DRIVER IS REQUIRED TO IMPORT THIS MODULE. `session()` binds to the
# warm console, which hands back a PATCHRIGHT page; plain playwright is used
# only by `start()`, the one-time headed-login helper. A hard import of it
# meant that on a box with patchright and no playwright -- Lucy 3 -- merely
# importing this file raised ModuleNotFoundError, and the onboarding board's
# seed step died there on 2026-11-10 without ever reaching AppStream.
try:
    from playwright.sync_api import sync_playwright
    from playwright.sync_api import TimeoutError as _PWTimeoutP
except Exception:  # noqa: BLE001 — runner with patchright only
    sync_playwright = None

    class _PWTimeoutP(Exception):
        """Stand-in so `except PWTimeout` still parses where playwright is not
        installed. Nothing raises it; the patchright class below does."""

# The warm session (appstream_direct_session) yields a PATCHRIGHT page, whose
# TimeoutError is a DIFFERENT class than playwright's. Catch both, or the
# office-select retry / login guards silently miss a real timeout.
try:
    from patchright.sync_api import TimeoutError as _PWTimeoutPatch
    PWTimeout = (_PWTimeoutP, _PWTimeoutPatch)
except Exception:  # noqa: BLE001 — patchright not installed (laptop) → playwright only
    PWTimeout = _PWTimeoutP

from . import config

BASE = "https://applicantstream.com/index.cfm"
PAGES = {"calendar": 102, "call_list": 501, "retention_details": 701}

# Every locator/navigation gets an explicit ceiling, set on the page in
# session(). Playwright's 30s default is per-call, and one office makes ~6 of
# them, so an office of nothing-but-timeouts used to be able to outlive its
# whole slice. These keep a single wedged page well inside run.OFFICE_BUDGET_S.
DEFAULT_TIMEOUT_MS = 20_000
NAV_TIMEOUT_MS = 30_000
# A p=715 detail page is a plain server-rendered table, so waiting for the
# table itself is both faster and stricter than any load-state wait.
DETAIL_TABLE_TIMEOUT_MS = 20_000
# The Retention Details report (p=701) is computed server-side over the whole
# office, so a big office's load runs past NAV_TIMEOUT_MS while every other
# page is quick. 2026-11-11: Rafael Hidalgo's 11280 (~780 sent-to-call-list a
# week) timed out at 30s on every try; probe_office, with no 30s cap, loaded
# the same page in about a minute. Only this one load gets the longer wait.
RETENTION_NAV_TIMEOUT_MS = 90_000


class OfficeNotAvailable(Exception):
    """The office picker answered, but this login has no such office.

    A roster/access gap, not a flaky page — so it is never retried, and it reads
    as "get access or drop the id" instead of a bare TimeoutError.
    """


class ApplicantStream:
    def __init__(self, headless: bool | None = None):
        self.headless = config.HEADLESS if headless is None else headless
        self._pw = None
        self.ctx = None
        self.page = None
        self.token = None            # per-session 'rqst' id
        self.current_owner = None    # owner name of the last-selected office

    # ---- lifecycle -------------------------------------------------------
    def start(self):
        if sync_playwright is None:
            raise RuntimeError(
                "start() needs plain playwright, which is not installed here. "
                "Scheduled runs do not use it -- session() binds to the warm "
                "console instead. This is only the one-time headed login.")
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=config.USER_DATA_DIR,
            headless=self.headless,
            viewport={"width": 1600, "height": 950},
            accept_downloads=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        return self

    def close(self):
        if self.ctx:
            self.ctx.close()
        if self._pw:
            self._pw.stop()

    # ---- auth ------------------------------------------------------------
    # Two-step ownerville login form (ApplicantStream shares the ownerville
    # login). Selectors mirror the proven, in-production
    # automations.shared.tableau_patchright._drive_login_form — the original
    # get_by_label("Username")/single-page "Log in" guesses were wrong for this
    # username→NEXT→password→submit flow, which is why the first headless login
    # failed with "Could not find session token".
    _USER_SEL = ('input[type="email"], input[name="username"], '
                 'input[name="email"], input[type="text"]')
    _PASS_SEL = 'input[type="password"]'
    _NEXT_NAME = re.compile(r"^\s*next\s*$", re.I)
    _SUBMIT_NAME = re.compile(r"sign\s*in|log\s*in|submit|continue|enter", re.I)

    def login(self, attempts: int = 3):
        """Log in, retrying the whole flow on an intermittent token miss. The
        two-step submit fires a Cloudflare→SSO redirect chain that occasionally
        lands without an rqst link (esp. under load / a stale profile session),
        surfacing as 'Could not find session token' — a retry from a clean nav
        clears it. (Recruiting sidesteps this by attaching to a warm held
        session; a retry is the low-risk fix here.)"""
        last = None
        for i in range(max(1, attempts)):
            try:
                self._login_once()
                return
            except Exception as e:  # noqa: BLE001 — incl. the no-token RuntimeError
                last = e
                if i + 1 < attempts:
                    print(f"  ~ login attempt {i + 1}/{attempts} failed "
                          f"({type(e).__name__}); retrying", flush=True)
                    self.page.wait_for_timeout(2500)
        raise last

    def _login_once(self):
        # Go to the app (index.cfm). Authenticated → it serves the app with rqst
        # links; unauthenticated → it serves the ownerville login form.
        self.page.goto(BASE, wait_until="domcontentloaded")
        self._wait_for_cloudflare()

        already = ("rqst=" in (self.page.url or "")
                   or self.page.get_by_role(
                       "link", name=re.compile("log ?out", re.I)).count() > 0)
        if not already:
            # IMPORTED HERE, NOT AT THE TOP. `sheets` opens the credentials
            # tab with gspread, and an office machine has no Google access at
            # all -- it reaches everything through the relay. At module level
            # this import took the whole module down on an office box with
            # "cannot import name 'sheets'", which is how the seed and the
            # no-shows walk both failed there (2026-12-01). Only this branch
            # needs it, and only on a Lucy: a box that has been told its own
            # AppStream login never reaches this line.
            from . import sheets
            username, password = sheets.read_as_credentials()  # README B1/B2
            try:
                self.page.wait_for_selector(self._USER_SEL, timeout=15000)
                self.page.fill(self._USER_SEL, username)
                self.page.get_by_role("button", name=self._NEXT_NAME).first.click()
                self.page.wait_for_selector(self._PASS_SEL, timeout=60000)
                self._wait_for_cloudflare()
                self.page.wait_for_timeout(1500)
                self.page.fill(self._PASS_SEL, password)
                self.page.wait_for_timeout(1500)
                # Submit fires a Cloudflare→SSO redirect chain that can outlast
                # Playwright's post-click nav auto-wait; no_wait_after skips it,
                # the explicit waits below settle it.
                try:
                    self.page.get_by_role(
                        "button", name=self._SUBMIT_NAME).first.click(
                            no_wait_after=True)
                except PWTimeout:
                    pass
                self.page.wait_for_load_state("domcontentloaded")
                self.page.wait_for_timeout(5000)
                self._wait_for_cloudflare()
                # Land on a page that actually carries rqst links before capture —
                # the post-submit landing sometimes has none yet.
                self.page.goto(BASE, wait_until="domcontentloaded")
                self._wait_for_cloudflare()
                self.page.wait_for_timeout(1500)
            except PWTimeout:
                pass
        self._capture_token()

    def _capture_token(self):
        href = self.page.evaluate(
            "() => (document.querySelector('a[href*=\"rqst=\"]')||{}).href || location.href"
        )
        m = re.search(r"rqst=([A-F0-9-]+)", href, re.I)
        if not m:
            raise RuntimeError("Could not find session token (rqst=...). Are we logged in?")
        self.token = m.group(1)

    def _wait_for_cloudflare(self, timeout_ms: int = 45000):
        try:
            self.page.wait_for_function(
                "!document.title.toLowerCase().includes('just a moment')", timeout=timeout_ms
            )
        except PWTimeout:
            pass

    # ---- navigation ------------------------------------------------------
    def goto_page(self, page_num: int, timeout_ms: int | None = None):
        # domcontentloaded, NOT networkidle: the report/console page (p=701) keeps
        # a socket.io connection open, so 'networkidle' never settles and every
        # console load 30s-times-out. Mirrors recruiting's fetch_office.
        kw = {"timeout": timeout_ms} if timeout_ms else {}
        self.page.goto(f"{BASE}?rqst={self.token}&p={page_num}",
                       wait_until="domcontentloaded", **kw)
        self.page.wait_for_timeout(1200)  # let jQuery-UI wire up #searchMC

    def select_office(self, office_id: str, attempts: int = 3) -> str:
        """Select an office in #searchMC, retrying transient timeouts. Under
        browser-resource contention (several headless reports at once) the
        picker's click actionability check can hit the 30s timeout — a full
        17-office run saw many of these mid-day. Retry from a clean report page
        so one slow click doesn't drop the whole office. Returns the owner name.

        An OfficeNotAvailable is NOT retried: the picker answered, this account
        just can't see that office. Retrying an access gap only turns a clear
        answer into a slow, misleading timeout."""
        last = None
        for i in range(max(1, attempts)):
            try:
                return self._select_office_once(office_id)
            except OfficeNotAvailable:
                raise                      # permanent — don't burn the retries
            except PWTimeout as e:
                last = e
                print(f"  ~ [{office_id}] select timeout, retry {i + 1}/{attempts}",
                      flush=True)
                try:
                    self.open_retention_details()  # reset to a page with #searchMC
                except Exception:  # noqa: BLE001
                    pass
                self.page.wait_for_timeout(1500)
        raise last  # exhausted retries — the caller's per-office guard logs + skips

    def _focus_search_box(self) -> bool:
        """Click into #searchMC so we can type. A hover menu can re-open over it
        and intercept the click, so fall back to a force-click — both bounded to
        8s so a genuinely-missing box fails FAST instead of burning the default
        30s. Returns False when the box isn't on the page (caller reloads the
        console). Mirrors recruiting's fetch_office._focus_search_box."""
        if self.page.locator("#searchMC").count() == 0:
            return False
        try:
            self.page.locator("#searchMC").click(timeout=8000)
            return True
        except Exception:  # noqa: BLE001
            try:
                self.page.locator("#searchMC").click(force=True, timeout=8000)
                return True
            except Exception:  # noqa: BLE001
                return False

    def _reload_console(self) -> None:
        """Re-navigate to a page that carries the #searchMC switcher, reusing the
        session's rqst token. Used when the switcher has gone missing (the page
        drifted off the console). WITHOUT this, ONE missing switcher 30s-timed-out
        and cascaded into every later office — the exact 16/17-office failure."""
        m = re.search(r"rqst=([A-Z0-9-]+)", self.page.url or "", re.I)
        rqst = m.group(1) if m else self.token
        if rqst:
            self.page.goto(f"{BASE}?rqst={rqst}&p={PAGES['retention_details']}",
                           wait_until="domcontentloaded")
        else:
            self.page.goto(BASE, wait_until="domcontentloaded")
        self.page.wait_for_timeout(1500)

    def _select_office_once(self, office_id: str) -> str:
        # Get into #searchMC; if it's absent the page drifted off the console —
        # reload it once (reusing the rqst token) and retry before giving up.
        if not self._focus_search_box():
            self._reload_console()
            if not self._focus_search_box():
                raise PWTimeout("#searchMC not present even after a console reload")
        box = self.page.locator("#searchMC")
        box.fill("")
        box.type(str(office_id), delay=60)  # real keystrokes drive jQuery UI
        item = self.page.locator("ul.ui-autocomplete li", has_text=str(office_id)).first
        try:
            item.wait_for(timeout=10000)
        except PWTimeout:
            # Two very different failures look identical here. If the dropdown
            # rendered but holds no row for this id, the picker DID answer and
            # this login simply has no such office — an access/roster gap that
            # will never resolve by waiting (e.g. an office belonging to another
            # company). Only a picker that never responded at all is transient.
            if self._autocomplete_responded():
                raise OfficeNotAvailable(
                    f"office {office_id} is not in this account's office picker "
                    "— check the login has access, or drop it from OFFICE_IDS")
            raise
        # item text is "<id>\n<owner>\n<company>" -- second line is the owner
        parts = [p.strip() for p in item.inner_text().split("\n") if p.strip()]
        self.current_owner = parts[1] if len(parts) >= 2 else str(office_id)
        # The office switch IS a navigation; wait for a ready DOM instead of
        # 'networkidle' — the report page keeps a socket.io connection open, so
        # networkidle/'load' never settles and 30s-times-out every switch.
        #
        # A STALE ROW MUST NOT EAT THE CLICK (2026-11-11, office 11280 — Rafael
        # Hidalgo — failed every try today with "Locator.click: Timeout 20000ms
        # exceeded" while probe_office switched into it fine). The dropdown can
        # re-render between finding the row and clicking it, so the row held is
        # detached and click() waits out its whole budget. Same fix as
        # recruiting's fetch_office._switch_office (10/20 + 10/21): a short
        # click with no_wait_after (expect_navigation owns the reload wait),
        # then ONE retype and a click on the FRESH visible row for this exact id.
        try:
            with self.page.expect_navigation(timeout=30000,
                                             wait_until="domcontentloaded"):
                item.click(timeout=8000, no_wait_after=True)
            return self.current_owner
        except PWTimeout:
            print(f"  ~ [{office_id}] dropdown row went stale before the click "
                  "— retyping once", flush=True)
        box.fill("")
        box.type(str(office_id), delay=60)
        fresh = self.page.locator("ul.ui-autocomplete li:visible",
                                  has_text=str(office_id)).first
        fresh.wait_for(state="visible", timeout=8000)
        with self.page.expect_navigation(timeout=30000, wait_until="domcontentloaded"):
            fresh.click(timeout=8000, no_wait_after=True)
        return self.current_owner

    def _autocomplete_responded(self) -> bool:
        """True if the picker rendered a dropdown with at least one row — i.e.
        it answered our keystrokes, it just had no row matching the office."""
        try:
            return self.page.locator("ul.ui-autocomplete li").count() > 0
        except Exception:  # noqa: BLE001 — a probe must never mask the real error
            return False

    def open_retention_details(self):
        self.goto_page(PAGES["retention_details"],
                       timeout_ms=RETENTION_NAV_TIMEOUT_MS)

    def open_calendar(self):
        self.goto_page(PAGES["calendar"])

    # ---- retention report -> detail page --------------------------------
    def open_detail_page(self, row_label: str, date_header: str):
        """On the retention report (p=701), find the cell where `row_label` meets
        the column whose header contains `date_header` (e.g. 'Jul 21, 2026'),
        read its link, and navigate to that detail page (p=715).

        Returns True if opened, False if the number was 0 / no link (nothing to do)."""
        href = self.page.evaluate(
            """([label, dateStr]) => {
                const norm = s => (s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const trs = [...document.querySelectorAll('tr')];
                // locate the date column index from the header row
                const headerCells = [...document.querySelectorAll('tr')]
                    .map(tr => [...tr.children])
                    .find(cells => cells.some(c => norm(c.innerText).includes(norm(dateStr))));
                if (!headerCells) return null;
                let col = headerCells.findIndex(c => norm(c.innerText).includes(norm(dateStr)));
                // find the data row by its first-cell label
                const row = trs.find(tr => {
                    const f = tr.querySelector('td,th');
                    return f && norm(f.innerText).startsWith(norm(label));
                });
                if (!row) return null;
                const a = row.children[col] && row.children[col].querySelector('a');
                return a ? a.getAttribute('href') : null;
            }""",
            [row_label, date_header],
        )
        if not href:
            return False
        self._goto_detail(href)
        return True

    def _goto_detail(self, href: str) -> None:
        """Open a p=715 detail page and wait for its TABLE, not for the network.

        `networkidle` was the original wait here and it is the wrong one on this
        site: ApplicantStream holds a socket.io connection open, so the network
        never goes idle and every detail load rode its navigation timeout to the
        end (goto_page was already fixed for exactly this reason, the three
        detail loads were missed). domcontentloaded + an explicit wait for the
        table is both faster and a real readiness check."""
        if not href.startswith("http"):
            href = "https://applicantstream.com/" + href.lstrip("/")
        self.page.goto(href, wait_until="domcontentloaded")
        try:
            self.page.wait_for_selector("table tr",
                                        timeout=DETAIL_TABLE_TIMEOUT_MS)
        except PWTimeout:
            # No table at all: an empty/erroring detail page. Let the scrape
            # return [] rather than raising — the caller logs "no rows".
            pass

    def scrape_detail_table(self, n_data_cols: int) -> list[list[str]]:
        """Scrape the p=715 detail table: skip col 0 (row number) and the trailing
        action col, returning the `n_data_cols` data columns for every row."""
        return self.page.evaluate(
            """(nCols) => {
                const tables = [...document.querySelectorAll('table')];
                let best=null, n=0;
                tables.forEach(t => { const r=t.querySelectorAll('tr').length; if(r>n){n=r;best=t;} });
                if (!best) return [];
                const rows = [...best.querySelectorAll('tr')];
                const out = [];
                for (let i=1; i<rows.length; i++) {           // skip header row
                    const tds = [...rows[i].querySelectorAll('td')];
                    if (!tds.length) continue;
                    const data = tds.slice(1, 1+nCols).map(td => td.innerText.trim());
                    if (data.some(x => x)) out.push(data);
                }
                return out;
            }""",
            n_data_cols,
        )

    def export_detail_csv(self, download_dir: str = "downloads") -> str:
        """Click #btnCSV_popup on the detail page and save the download."""
        import os
        os.makedirs(download_dir, exist_ok=True)
        with self.page.expect_download() as dl:
            self.page.locator("#btnCSV_popup").click()
        download = dl.value
        path = os.path.join(download_dir, download.suggested_filename)
        download.save_as(path)
        return path

    # ---- detail-list helpers (for status cross-referencing) --------------
    def detail_href(self, row_label: str, date_header: str) -> str | None:
        """On the retention report, return the detail-page href for the cell where
        `row_label` meets the `date_header` column (or None if the number is 0)."""
        return self.page.evaluate(
            """([label, dateStr]) => {
                const norm = s => (s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                const trs = [...document.querySelectorAll('tr')];
                const headerCells = trs.map(tr => [...tr.children])
                    .find(cells => cells.some(c => norm(c.innerText).includes(norm(dateStr))));
                if (!headerCells) return null;
                const col = headerCells.findIndex(c => norm(c.innerText).includes(norm(dateStr)));
                const row = trs.find(tr => {
                    const f = tr.querySelector('td,th');
                    return f && norm(f.innerText).startsWith(norm(label));
                });
                if (!row) return null;
                const a = row.children[col] && row.children[col].querySelector('a');
                return a ? a.getAttribute('href') : null;
            }""",
            [row_label, date_header],
        )

    def detail_names_for(self, row_label: str, date_header: str) -> set[str]:
        """Load the detail page for (row_label, date) and return a set of the
        applicants' full names ("First Last"). Empty set if there's no link.
        NOTE: navigates away from the report -- reload it before the next call,
        or gather all hrefs first with detail_href()."""
        href = self.detail_href(row_label, date_header)
        if not href:
            return set()
        self._goto_detail(href)
        rows = self.scrape_detail_table(2)  # first two data cols = First, Last
        return {f"{r[0]} {r[1]}".strip() for r in rows if len(r) >= 2}

    def scrape_at(self, href: str, n_data_cols: int) -> list[list[str]]:
        """Navigate to an already-collected detail href and scrape its table.
        Lets a caller gather ALL of an office's detail hrefs from ONE loaded
        retention report (detail_href doesn't navigate), then visit each — far
        fewer page loads than reloading the report before every metric."""
        if not href:
            return []
        self._goto_detail(href)
        return self.scrape_detail_table(n_data_cols)

    def names_at(self, href: str) -> set[str]:
        """Full names ('First Last') from an already-collected detail href."""
        rows = self.scrape_at(href, 2)  # first two data cols = First, Last
        return {f"{r[0]} {r[1]}".strip() for r in rows if len(r) >= 2}

    # ---- calendar helpers ------------------------------------------------
    def open_calendar_for(self, date: dt.date) -> bool:
        """Open the calendar day view for a date. BEST-EFFORT: it drives the
        calendar through jQuery/window.cal, INVISIBLE to patchright\'s
        isolated-world page.evaluate — so on the warm session this can\'t move
        the calendar and returns False (the caller skips BOB dates, leaving 2R
        Notes(J) blank rather than failing the office). No networkidle wait: the
        calendar holds a socket.io connection that would never settle."""
        try:
            self.open_calendar()
            ok = self.page.evaluate(
                """(mmddyyyy) => {
                    const $ = window.jQuery;
                    if (!$ && !window.cal) return false;
                    if ($) $("#topLevelDatePicker").val(mmddyyyy);
                    if (window.cal) { cal.currentDate = mmddyyyy; cal.currentDateLocale = mmddyyyy; cal.navigate(); }
                    return true;
                }""",
                date.strftime("%m/%d/%Y"),
            )
            self.page.wait_for_timeout(1200)  # cal.navigate re-renders async
            return bool(ok)
        except Exception:  # noqa: BLE001 — calendar is a nice-to-have, never fatal
            return False

    def scrape_calendar_bob_dates(self) -> dict[str, str]:
        """From the currently-shown calendar day, return {full_name_lower: bob_date}
        for every applicant whose row shows 'Brought on Board (<date>)'. BEST-EFFORT:
        returns {} if the calendar couldn't be driven/read (patchright / no data)."""
        try:
            pairs = self.page.evaluate(
            """() => {
                const out = [];
                document.querySelectorAll('tr').forEach(tr => {
                    const m = (tr.innerText||'').match(/Brought on Board\\s*\\(([^)]+)\\)/i);
                    if (!m) return;
                    let name = '';
                    for (const td of tr.children) {
                        const t = td.innerText || '';
                        if (/Phone:/i.test(t)) { name = t.split('\\n').map(s=>s.trim()).filter(Boolean)[0]; break; }
                    }
                    if (name) out.push([name, m[1].trim()]);
                });
                return out;
            }"""
            )
        except Exception:  # noqa: BLE001 — calendar read is a nice-to-have
            return {}
        return {name.strip().lower(): date for name, date in pairs}


@contextmanager
def session(headless: bool | None = None):
    """Bind the driver to the WARM rcaptain console recruiting keeps alive
    (automations.shared.tableau_patchright.appstream_direct_session) instead of a
    fresh login. The report's own 2-step login was the glitch: it intermittently
    landed with no rqst link ("Could not find session token") and the scheduled
    launchd runs hung at startup; manual dry-runs only worked because they reused
    a still-valid CACHED session, which hid it. appstream_direct_session is the
    self-healing, in-production session daily_focus drives across 40+ offices
    (reuses the saved session or re-logs-in unattended, Cloudflare + profile
    locking handled). Patchright page -> isolated-world evaluate, so
    window.jQuery/window.cal are invisible; only the calendar BOB-date scrape
    degrades (open_calendar_for is best-effort). start()/login() are now dead
    (kept only for the one-time headed-login helper)."""
    # GUARDED, AND IT SAYS WHERE TO GO INSTEAD. `shared.tableau_patchright`
    # does not ship to an office box -- it pulls in `recruiting_report.opt_phase`
    # and the Hub behind it -- and this function is reachable from two files
    # that DO ship: `office_admin.fdot.main` (a hand CLI) and
    # `office_admin.wk3.find`, whose `session=None` default falls through to
    # here. No scheduled path on a box takes either today, so the crash is
    # latent rather than live; the next shipped caller of `wk3.find(office)`
    # would have met a bare ModuleNotFoundError naming a module they have
    # never heard of.
    #
    # The ship-list guard (`test_resume_walk_ships`) has been red on main over
    # exactly this, so it was protecting nothing. Registering `session` as an
    # unreachable entry point would have turned it green by asserting
    # something untrue.
    try:
        from automations.shared.tableau_patchright import appstream_direct_session
    except ImportError as e:
        raise RuntimeError(
            "ApplicantStream cannot be opened this way on this computer. "
            "`session()` binds to the warm console `shared.tableau_patchright` "
            "keeps alive on our own machines, and that module is not on an "
            "office box. The office-side session is "
            "`icd_onboarding.eco_steps.appstream_here`, and "
            "`icd_onboarding.sessions.appstream_anywhere` is the call that "
            "picks between the two -- a step should ask for that one rather "
            "than this. (%s)" % e) from None
    with appstream_direct_session(verbose=True) as page:   # headed, like daily_focus
        app = ApplicantStream(headless=headless)
        app.page = page
        # Ceilings for everything that follows — see DEFAULT_TIMEOUT_MS.
        try:
            page.set_default_timeout(DEFAULT_TIMEOUT_MS)
            page.set_default_navigation_timeout(NAV_TIMEOUT_MS)
        except Exception:  # noqa: BLE001 — a page that can't take them still runs
            pass
        app._capture_token()            # rqst already in the console URL
        # Fail FAST on a restored-but-dead session. appstream_direct_session
        # already checks #searchMC before it hands the page over, so this is the
        # second line of defence: a console that's logged out answers every
        # office select with a timeout, which reads as 17 broken offices instead
        # of one expired login.
        if page.locator("#searchMC").count() == 0:
            raise RuntimeError(
                "AppStream session expired — the console came back without the "
                "office switcher (#searchMC), so no office can be selected. "
                "Re-auth once with:\n"
                "    PYTHONPATH=. .venv/bin/python -m "
                "automations.shared.tableau_patchright --appstream-login")
        yield app                       # the session cm owns the page — don't close


if __name__ == "__main__":
    # One-time HEADED login. Open the site and let a human clear Cloudflare +
    # sign in, THEN capture the token. We pause BEFORE capturing so a fresh
    # profile (no saved session yet) doesn't crash on the missing token — the
    # old code called login() -> _capture_token() up front, which raised and
    # exited before the human ever saw the page. The session is saved to the
    # persistent profile either way once you've logged in.
    app = ApplicantStream(headless=False).start()
    app.page.goto(config.AS_URL, wait_until="domcontentloaded")
    app._wait_for_cloudflare()
    print("Log in if prompted (creds are in the tracker sheet's README tab, "
          "B1/B2). When you're logged in, close the Playwright Inspector to save "
          "the session.")
    app.page.pause()
    try:
        app._capture_token()
        print(f"Logged in. Session token = {app.token}")
    except Exception as e:  # noqa: BLE001
        print(f"(couldn't read a session token: {e}. If you logged in, the "
              "session is still saved to the profile and reports will reuse it.)")
    app.close()
