"""
Order Log Report — single-file standalone version.

WHAT THIS DOES
  Logs into ownerville → navigates to the ATT Tracker 2.1 - D2D workbook
  in Tableau → opens the ORDER LOG tab → filters Owner Name to a single
  owner and Date Range to "last 1 month → today" → downloads the
  Crosstab CSV → cleans, sorts, color-codes the data → saves a polished
  .xlsx to your Downloads folder ready to drop in Slack.

HOW TO USE
  1. Fill in OWNERVILLE_USERNAME and OWNERVILLE_PASSWORD below.
  2. Install deps (one-time):
         pip install patchright pandas openpyxl python-dateutil
         patchright install chromium
  3. Run:
         python -m automations.order_log_report.run
     (or from inside the folder: `python run.py`)
  4. The .xlsx lands in ~/Downloads/.
"""

# ====================================================================
#  CONFIG — EDIT THIS SECTION
# ====================================================================

# Your ownerville.com login is read from a gitignored local file
# (automations.shared.creds -> ownerville-creds.json at the repo root), NOT
# hardcoded here — the repo was public, so the password must never live in
# source. See _validate_credentials().

# The mini runs Python 3.9, this laptop runs 3.14 — so `str | None` in an
# annotation imports fine here and dies on the mini with
# "TypeError: unsupported operand type(s) for |". That took Order Log off
# every metrics channel on 2026-07-18. This defers annotation evaluation so
# 3.10+ syntax stays legal on 3.9.
from __future__ import annotations

# Tableau coordinates.
WORKBOOK_NAME = "ATT Tracker 2.1 - D2D"
TAB_NAME = "ORDER LOG"
OWNER_NAME = "Rafael Hidalgo"

# Saved Tableau Custom View that already has Owner Name, Product Type and
# Captain's Bonus Teams v2 filtered correctly for the default owner. When the
# run is for OWNER_NAME we navigate straight to this view's URL and only adjust
# the date range; the manual filter steps stay as a fallback if the view can't
# be loaded. A non-default --owner skips it, since the view is owner-specific.
CUSTOM_VIEW_NAME = "Order Log - Rafael Hidalgo"
# Direct URL to the Custom View on the ORDER LOG sheet (per-user, lives under
# Rafael's account raffi127@gmail.com — the account the bot logs in as).
# Navigating to it loads the view with its filters already applied, which is
# simpler and more robust than driving the Manage Custom Views dialog.
CUSTOM_VIEW_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/ORDERLOG/c942259a-61b6-47f3-b16f-1ba634c04140/"
    "OrderLog-RafaelHidalgo?:iid=1"
)

# --- Shared crosstab path (storage_state, no Turnstile) ----------------------
# The DEFAULT download path (main(), unattended) pulls the crosstab straight
# from this view via tableau_patchright.download_crosstab_patchright, which
# authenticates by the exported ownerville storage_state — no Cloudflare
# Turnstile, no www/V2 sidebar nav. This is the path proven in
# output/_scratch_orderlog_publish.py.
#
# Re-saved Custom View with a RELATIVE 'Last 1 month' date range (new GUID after
# the re-save). NOTE: this path uses whatever range is baked into the view; it
# does NOT apply main()'s 'last month -> yesterday' override (the shared pull
# can't drive the date textareas the way the legacy filter path does).
CROSSTAB_VIEW_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/ORDERLOG/"
    "96696e4a-8aac-44da-9eff-87f17092435c/OrderLog-RafaelHidalgo?:iid=1"
)
# The worksheet inside the view to export (Tableau Crosstab "sheet" name).
CROSSTAB_SHEET = "A.Order Log"

# ====================================================================
#  Implementation — no changes needed below this line for normal use.
# ====================================================================

import asyncio
import json
import os
import re
import tempfile
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import AsyncIterator, Optional

import pandas as pd
from dateutil.relativedelta import relativedelta
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from patchright.async_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)


# === Date range — last 1 month → yesterday (calendar-month aware) ===
# End on yesterday, not today: the current day's orders are still landing /
# syncing in Tableau, so a today-bound pull captures a partial, churning
# last day (Eve 2026-05-31).
END_DATE = date.today() - timedelta(days=1)
START_DATE = END_DATE - relativedelta(months=1)


# === Output location =================================================
# Downloads folder works for any user on macOS or Windows.
OUTPUT_DIR = Path.home() / "Downloads"
# Repo root (automations/uploaded/order_log.py -> parents[2]). Used for the
# always-writable output/ dir the Rep Activations PNG renders into, so a
# TCC/lock guard on ~/Downloads can't silently drop the metric on the mini.
REPO_ROOT = Path(__file__).resolve().parents[2]

# Per-run screenshot folder (optional debugging aid). Set to None to disable.
SCREENSHOT_DIR = Path(__file__).resolve().parent / "screenshots"

# Persistent Chrome profile so Cloudflare / ownerville remember us
# between runs. Lives next to this script.
PROFILE_DIR = Path(__file__).resolve().parent / ".browser_profile"


# ====================================================================
#  Browser launcher (patchright + persistent profile)
# ====================================================================

@asynccontextmanager
async def launch_stealth_browser(headless: bool = False) -> AsyncIterator[Page]:
    """
    Yield an anti-detection Playwright Page backed by patchright.

    Patchright is a Playwright fork with stealth patches baked in —
    Cloudflare and similar bot detectors have a much harder time
    spotting it as automated. Using a persistent profile folder
    makes us look like a returning human, not a fresh bot session.
    """
    PROFILE_DIR.mkdir(exist_ok=True)
    async with async_playwright() as p:
        # Prefer the system Chrome binary - patchright's stealth patches
        # are tuned to it and Cloudflare-style detectors leave it alone
        # more often. If Chrome isn't installed on the machine (common
        # on a clean Windows install or in CI), fall back to patchright's
        # bundled Chromium so the run doesn't die at launch.
        try:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(PROFILE_DIR),
                channel="chrome",
                headless=headless,
                no_viewport=True,
            )
        except Exception as e:
            print(f"[order_log] system Chrome unavailable ({e!r}) — "
                  "falling back to bundled Chromium", flush=True)
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(PROFILE_DIR),
                headless=headless,
                no_viewport=True,
            )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            yield page
        finally:
            await context.close()


# ====================================================================
#  Ownerville login
# ====================================================================

LOGIN_URL = "https://ownerville.com"
# Timing knobs — overridable via env for a HEADED manual run where a human
# clears the Cloudflare 'verify you are human' check by hand. Defaults keep the
# automated/unattended behavior byte-identical.
CLOUDFLARE_WAIT_SECONDS = int(os.environ.get("ORDER_LOG_CLOUDFLARE_WAIT_S", "10"))
PRE_SUBMIT_PAUSE_SECONDS = 3
# Post-submit landing wait — ALSO where ownerville's post-login security check
# can surface, so a manual run extends it to give the human time to tilt it.
POST_LOGIN_WAIT_MS = int(os.environ.get("ORDER_LOG_POST_LOGIN_WAIT_S", "45")) * 1000

USERNAME_SELECTOR = (
    'input[type="email"], input[name="username"], input[name="email"], '
    'input[type="text"]'
)
PASSWORD_SELECTOR = 'input[type="password"]'
LOGIN_BUTTON_NAME = re.compile(r"log\s*in|sign\s*in", re.IGNORECASE)
NEXT_BUTTON_NAME = re.compile(r"^\s*next\s*$", re.IGNORECASE)
FINAL_SUBMIT_NAME = re.compile(
    r"sign\s*in|log\s*in|submit|continue|enter", re.IGNORECASE
)


def _validate_credentials() -> tuple[str, str]:
    """Read the ownerville login from the gitignored creds file (not source).
    creds.ownerville_*() raise a clear 'create ownerville-creds.json' error if
    the file/env var is missing."""
    from automations.shared import creds
    return creds.ownerville_username().strip(), creds.ownerville_password().strip()


async def _open_login_form(page: Page) -> None:
    """Click 'Log in' / 'Sign in' on the homepage if visible; otherwise no-op."""
    for role in ("link", "button"):
        candidate = page.get_by_role(role, name=LOGIN_BUTTON_NAME).first
        try:
            if await candidate.is_visible(timeout=2000):
                await candidate.click()
                return
        except PlaywrightTimeoutError:
            continue


async def _attempt_login(page: Page) -> None:
    """One login attempt: homepage -> username -> NEXT -> password -> submit
    -> wait for the post-login landing. Raises PlaywrightTimeoutError if the
    post-login page never renders (e.g. a stale 'Session expired' bounce)."""
    username, password = _validate_credentials()

    print(f"-> Navigating to {LOGIN_URL}")
    await page.goto(LOGIN_URL, wait_until="domcontentloaded")
    await _open_login_form(page)

    print("-> Filling username")
    await page.wait_for_selector(USERNAME_SELECTOR, timeout=15_000)
    await page.fill(USERNAME_SELECTOR, username)

    print("-> Clicking NEXT")
    await page.get_by_role("button", name=NEXT_BUTTON_NAME).first.click()

    await page.wait_for_selector(PASSWORD_SELECTOR, timeout=60_000)

    print(f"-> Letting Cloudflare run for {CLOUDFLARE_WAIT_SECONDS}s "
          "(don't touch the browser)...")
    await asyncio.sleep(CLOUDFLARE_WAIT_SECONDS)

    print("-> Filling password")
    await page.fill(PASSWORD_SELECTOR, password)

    print(f"-> Pausing {PRE_SUBMIT_PAUSE_SECONDS}s before final submit...")
    await asyncio.sleep(PRE_SUBMIT_PAUSE_SECONDS)

    print("-> Clicking final submit button")
    await page.get_by_role("button", name=FINAL_SUBMIT_NAME).first.click()

    print("-> Waiting for post-login page to render...")
    await page.wait_for_load_state("load")
    # Confirm the login landed. The control historically read "Logout", but
    # an exact-match regex (^\s*logout\s*$) silently misses "Log Out" (the
    # space breaks the token) — broaden it to allow an optional space, and
    # race it against the post-login sidebar nav (a.waves-effect) so a
    # cosmetic label change can't block an otherwise-successful login.
    # .first on the COMBINED locator — both match post-login, so racing
    # them without .first trips strict mode.
    logout = page.get_by_text(re.compile(r"^\s*log\s*out\s*$", re.IGNORECASE))
    sidebar = page.locator("a.waves-effect")
    await logout.or_(sidebar).first.wait_for(state="visible",
                                             timeout=POST_LOGIN_WAIT_MS)


async def _inject_ownerville_storage_state(page: Page) -> bool:
    """Seed the context with the manually-exported ownerville session so the
    fast-path 'Log Out' check below finds a live login WITHOUT driving the
    Turnstile form. Reuses tableau_patchright's storage_state file + path
    (imported, not duplicated). A missing/unreadable file is a no-op — the
    caller then fails fast. Returns True iff cookies were injected.

    Lazy import keeps order_log's async stack from pulling the sync patchright
    module at import time (and sidesteps any import cycle via opt_phase)."""
    from automations.shared.tableau_patchright import OWNERVILLE_STORAGE_STATE
    if not OWNERVILLE_STORAGE_STATE.exists():
        print(f"-> no storage_state at {OWNERVILLE_STORAGE_STATE.name}")
        return False
    try:
        state = json.loads(OWNERVILLE_STORAGE_STATE.read_text())
    except Exception as e:
        print(f"-> storage_state unreadable ({e!r}) — ignoring")
        return False
    cookies = state.get("cookies", [])
    if cookies:
        try:
            await page.context.add_cookies(cookies)
        except Exception as e:
            print(f"-> add_cookies failed ({e!r})")
            return False
    print(f"-> storage_state: {len(cookies)} cookie(s) injected")
    return True


async def login(page: Page, allow_form_login: bool = False) -> None:
    """Sign into Ownerville via the exported storage_state session.

    Default path (since 2026-06-17): inject the manually-exported ownerville
    cookies, then reuse them via the fast-path 'Log Out' check below — no login
    form is driven, because ownerville's Cloudflare 'verify you are human' check
    can't be cleared unattended. A missing/expired session FAILS FAST (re-export
    via output/_scratch_ownerville_export_state.py). allow_form_login=True
    re-enables the legacy two-step form-drive (interactive/debug ONLY — it hits
    the Turnstile and stalls unattended)."""
    # Seed the exported session first so the fast-path can reuse it without
    # touching the form.
    await _inject_ownerville_storage_state(page)

    # Fast path: confirm the injected cookies still mint a fresh `rqst` SSO
    # token at v2.ownerville.com — the SAME signal tableau_patchright's
    # _ownerville_session_valid uses (and that Telemapper Knocks/Raf's own
    # order_log path rely on). The old check loaded the public ownerville.com
    # root and waited 6s for the literal "Log Out" text, which the marketing
    # root may not render even when authenticated, and which timed out in
    # unattended runs (Rashad runner 2026-06-28). Same CFID/CFTOKEN cookies,
    # reliable question. On a genuinely dead session this falls through to the
    # same fail-fast RuntimeError below.
    from automations.shared.tableau_patchright import OWNERVILLE_V2_URL
    try:
        await page.goto(OWNERVILLE_V2_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)
        rqst = bool(re.search(r"rqst=([A-Za-z0-9_]+)", page.url or ""))
        if not rqst:
            href = await page.evaluate(
                "() => { const a=[...document.querySelectorAll('a')]"
                ".find(x=>/rqst=/.test(x.getAttribute('href')||'')); "
                "return a?a.getAttribute('href'):''; }")
            rqst = bool(re.search(r"rqst=([A-Za-z0-9_]+)", href or ""))
        if rqst:
            print("-> Already logged into Ownerville (reusing session) — "
                  "skipping login")
            return
    except PlaywrightTimeoutError:
        pass  # not logged in — fall through

    # Unattended default: never touch the Turnstile form. Fail fast + clear,
    # pointing at the same re-export helper the ownerville fail-fast names.
    if not allow_form_login:
        from automations.shared.tableau_patchright import OWNERVILLE_STORAGE_STATE
        raise RuntimeError(
            "ownerville session expired or missing — run "
            "output/_scratch_ownerville_export_state.py to re-export "
            f"{OWNERVILLE_STORAGE_STATE.name}. (storage_state reuse path; the "
            "login form is disabled because its Cloudflare 'verify you are "
            "human' check can't be cleared unattended.)")

    # Legacy opt-in form-drive — interactive/debug ONLY (hits the Turnstile).
    for attempt in (1, 2):
        try:
            await _attempt_login(page)
            print("-> Login complete")
            return
        except PlaywrightTimeoutError:
            try:
                body = (await page.inner_text("body"))[:300].replace("\n", " | ")
            except Exception:
                body = "(unreadable)"
            stale = "session" in body.lower() and "expired" in body.lower()
            if attempt == 1:
                print(f"   [login] attempt 1 did not land "
                      f"({'stale session detected' if stale else 'post-login timeout'})"
                      " — clearing cookies and retrying from a fresh session...")
                await page.context.clear_cookies()
                continue
            # Second failure — capture diagnostics, then give up.
            try:
                shot = SCREENSHOT_DIR / "order_log_login_stuck.png"
                await page.screenshot(path=str(shot))
                print(f"   [debug] stuck URL: {page.url}")
                print(f"   [debug] title:    {await page.title()}")
                print(f"   [debug] body[:400]: "
                      f"{(await page.inner_text('body'))[:400]}")
                print(f"   [debug] screenshot: {shot}")
            except Exception as _e:
                print(f"   [debug] could not capture page state: {_e}")
            raise RuntimeError(
                "Ownerville login did not complete after 2 attempts (cookies "
                "cleared before the retry). Check the credentials file / "
                "Cloudflare, or the post-login page layout changed."
            )


# ====================================================================
#  Tableau navigation
# ====================================================================

SIDEBAR_TABLEAU_PARENT_SELECTOR = 'a.waves-effect:has(i.fa-t)'
SIDEBAR_TABLEAU_SUB_ITEM_NAME = "Tableau"
LOGIN_TO_TABLEAU_TEXT = "Login to Tableau"
TABLEAU_SEARCH_SELECTOR = "#search-omnibox"
TABLEAU_VIZ_SELECTOR = (
    "div.tab-vizContainer, div.tabCanvas, iframe[src*='tableau']"
)

WORKBOOK_FOLDER_SLUGS = {
    "ATT Tracker 2.1 - D2D": "d2d_tracker",
}


def _slugify(text: str) -> str:
    text = re.sub(r'[^a-zA-Z0-9]+', '_', text.lower())
    return text.strip('_')


def _get_csv_save_path(workbook_name: str, tab_name: str, data_dir: Path) -> Path:
    folder_slug = WORKBOOK_FOLDER_SLUGS.get(
        workbook_name, _slugify(workbook_name)
    )
    folder = data_dir / folder_slug
    folder.mkdir(parents=True, exist_ok=True)
    tab_slug = _slugify(tab_name)
    today = date.today().isoformat()
    path = folder / f"{tab_slug}_{today}.csv"
    if path.exists():
        timestamp = datetime.now().strftime("%H%M%S")
        path = folder / f"{tab_slug}_{today}_{timestamp}.csv"
    return path


async def _shot(page: Page, screenshot_dir: Optional[Path], filename: str) -> None:
    if screenshot_dir is None:
        return
    screenshot_dir.mkdir(exist_ok=True)
    await page.screenshot(path=str(screenshot_dir / filename), full_page=True)


async def _resolve_toolbar_scope(page: Page):
    """
    Return the scope (page or iframe) holding the Tableau viz-viewer
    toolbar. Modern Tableau Cloud puts the toolbar inside an iframe.
    """
    iframes = page.locator("iframe")
    count = await iframes.count()
    for i in range(count):
        src = (await iframes.nth(i).get_attribute("src")) or ""
        if any(m in src.lower() for m in ("tableau", "/views/", "/embed/")):
            frame = page.frame_locator("iframe").nth(i)
            try:
                await frame.locator(
                    '[data-tb-test-id="viz-viewer-toolbar-button-download"], #download'
                ).first.wait_for(state="attached", timeout=2000)
                return frame
            except Exception:
                continue
    return page


async def _dismiss_tableau_announcement_modals(page: Page) -> None:
    """
    Dismiss any Tableau Cloud "Upgrade Coming Soon"-style modal that's
    blocking the page. Ticks "Do not show this notification again" so
    it stays gone across runs. No-op if no modal is on screen.
    """
    close_button = page.locator(
        '[data-tb-test-id="postlogin-footer-close-Button"]'
    ).first
    try:
        await close_button.wait_for(state="visible", timeout=2500)
    except Exception:
        try:
            await page.get_by_text(
                "Tableau Cloud Upgrade", exact=False
            ).first.wait_for(state="visible", timeout=1500)
        except Exception:
            return

    print("-> Dismissing Tableau postlogin announcement modal")

    suppress_strategies = [
        page.locator(
            '[data-tb-test-id*="do-not-show" i], '
            '[data-tb-test-id*="dont-show" i], '
            '[data-tb-test-id*="suppress" i]'
        ),
        page.get_by_label("Do not show this notification again"),
        page.get_by_text(
            "Do not show this notification again", exact=False
        ),
    ]
    for locator in suppress_strategies:
        try:
            target = locator.first
            await target.wait_for(state="visible", timeout=1500)
            try:
                if await target.is_checked():
                    break
            except Exception:
                pass
            await target.click()
            break
        except Exception:
            continue

    try:
        await close_button.click()
    except Exception:
        try:
            await page.get_by_role("button", name="Close").first.click()
        except Exception as exc:
            print(f"   (Close click failed: {exc})")

    await page.wait_for_timeout(600)


async def navigate_to_workbook(
    page: Page,
    workbook_name: str,
    tab_name: Optional[str] = None,
    screenshot_dir: Optional[Path] = None,
) -> Page:
    """
    From the post-login Ownerville page, navigate into Tableau and
    open the specified workbook + dashboard tab. Returns the Page
    where the viz renders (Tableau opens in a new browser tab).
    """
    print('-> Clicking sidebar Tableau parent')
    # login() only confirms SOME sidebar link (a.waves-effect) is visible — not
    # this Tableau-specific parent (:has(i.fa-t)), which can lag behind on a
    # stale/slow session (worked at 6am, went "not visible" by noon → the daily
    # run's failure point). Wait for THIS item; if it never paints, reload the
    # post-login page once to force a clean sidebar render, then click.
    parent = page.locator(SIDEBAR_TABLEAU_PARENT_SELECTOR).first
    try:
        await parent.wait_for(state="visible", timeout=15_000)
    except Exception:
        print('   Tableau sidebar item not visible — reloading to re-render')
        await page.reload(wait_until="load")
        await page.wait_for_timeout(1500)
        await parent.wait_for(state="visible", timeout=20_000)
    await parent.scroll_into_view_if_needed()
    await parent.click()
    await page.wait_for_timeout(800)

    print('-> Clicking sidebar Tableau sub-item')
    sub_links = page.get_by_role(
        "link", name=SIDEBAR_TABLEAU_SUB_ITEM_NAME, exact=True
    )
    count = await sub_links.count()
    clicked = False
    for i in range(count):
        candidate = sub_links.nth(i)
        if await candidate.is_visible():
            await candidate.click()
            clicked = True
            break
    if not clicked:
        raise RuntimeError("No visible 'Tableau' sub-link found.")

    await page.wait_for_load_state("domcontentloaded")
    await _shot(page, screenshot_dir, "01_sidebar_tableau_clicked.png")
    await _shot(page, screenshot_dir, "02_ownerville_tableau_page.png")

    print(f'-> Clicking "{LOGIN_TO_TABLEAU_TEXT}" — expecting a new tab')
    async with page.context.expect_page() as new_page_info:
        await page.get_by_role(
            "link", name=LOGIN_TO_TABLEAU_TEXT, exact=True
        ).first.click()
    tableau_page = await new_page_info.value
    await tableau_page.wait_for_load_state("domcontentloaded")
    print(f"-> New tab opened at {tableau_page.url}")
    await _shot(tableau_page, screenshot_dir, "03_tableau_landed.png")

    await _dismiss_tableau_announcement_modals(tableau_page)

    print(f'-> Searching Tableau for "{workbook_name}"')
    search_box = tableau_page.locator(TABLEAU_SEARCH_SELECTOR)
    await search_box.wait_for(state="visible", timeout=30_000)
    await search_box.fill(workbook_name)
    await search_box.press("Enter")
    await tableau_page.get_by_text(workbook_name, exact=False).first.wait_for(
        state="visible", timeout=30_000
    )
    await _shot(tableau_page, screenshot_dir, "04_search_results.png")

    await _dismiss_tableau_announcement_modals(tableau_page)

    print(f'-> Clicking workbook tile "{workbook_name}"')
    tile_strategies = [
        tableau_page.locator(
            f'a[data-tb-test-id="Thumbnail"][aria-label="{workbook_name}"]'
        ),
        tableau_page.locator(
            f'[data-tb-test-id="WorkbookCardName"]:has-text("{workbook_name}")'
        ),
        tableau_page.get_by_text(workbook_name, exact=False),
    ]
    tile_clicked = False
    for locator in tile_strategies:
        try:
            await locator.first.wait_for(state="visible", timeout=5000)
            await locator.first.click()
            tile_clicked = True
            break
        except Exception:
            continue
    if not tile_clicked:
        raise RuntimeError(
            f"Couldn't click the workbook tile for '{workbook_name}'."
        )

    print("-> Waiting for the workbook page to settle...")
    await tableau_page.wait_for_timeout(2500)
    if not tab_name:
        try:
            await tableau_page.wait_for_selector(
                TABLEAU_VIZ_SELECTOR, timeout=15_000
            )
        except Exception:
            pass

    await _shot(tableau_page, screenshot_dir, "05_workbook_loaded.png")

    if tab_name:
        print(f'-> Clicking tab/view "{tab_name}"')
        view_strategies = [
            tableau_page.locator(f'a[title="{tab_name}"]'),
            tableau_page.locator(
                f'[data-tb-test-id="name-cell"] a[title="{tab_name}"]'
            ),
            tableau_page.get_by_role("link",   name=tab_name, exact=False),
            tableau_page.get_by_role("option", name=tab_name, exact=False),
            tableau_page.locator("a").filter(has_text=tab_name),
            tableau_page.get_by_text(tab_name, exact=False),
        ]
        clicked = False
        for locator in view_strategies:
            try:
                await locator.first.wait_for(state="visible", timeout=10_000)
                await locator.first.click()
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            raise RuntimeError(
                f"Couldn't find a visible view tile for '{tab_name}'."
            )

        print("-> Waiting for the viz to render after tab click...")
        await tableau_page.wait_for_timeout(2000)
        try:
            await tableau_page.wait_for_selector(
                TABLEAU_VIZ_SELECTOR, timeout=45_000
            )
        except Exception:
            pass
        await _shot(tableau_page, screenshot_dir, "06_tab_loaded.png")

    print("-> Navigation complete")
    return tableau_page


# ====================================================================
#  Custom View (saved per-owner filter state)
# ====================================================================

async def apply_custom_view(page: Page, view_url: str, view_name: str) -> bool:
    """Load the saved Custom View by navigating straight to its Tableau URL.

    'Order Log - Rafael Hidalgo' is a per-user Custom View on the ORDER LOG
    sheet under Rafael's account (raffi127@gmail.com — the account the bot logs
    in as). Going directly to the view's URL loads it with its Owner Name /
    Product Type / Captain's Bonus Teams v2 filters already applied — simpler
    and more robust than driving the Manage Custom Views dialog (which didn't
    even list the view). Returns True if the view loaded, False otherwise, in
    which case the caller falls back to setting the filters manually."""
    print(f"-> Loading Custom View {view_name!r} via URL")

    # The current page (ORDER LOG sheet) and the custom-view URL share the same
    # origin+path and differ only in the hash fragment — and a hash-only goto
    # does NOT reload Tableau's single-page app. So navigate, then reload to
    # force the SPA to actually load the custom-view route.
    try:
        await page.goto(view_url, wait_until="domcontentloaded")
        await page.reload(wait_until="domcontentloaded")
    except Exception as e:
        print(f"   (navigation to the custom-view URL failed: {e} — "
              "falling back)")
        return False

    # Wait for the viz to come up.
    try:
        await page.wait_for_selector(TABLEAU_VIZ_SELECTOR, timeout=45_000)
    except Exception:
        pass
    viz = await _viz_scope(page)
    await _wait_for_viz_ready(viz, page)
    await page.wait_for_timeout(1500)

    # Verify the custom view actually applied: the toolbar's "View:" label
    # names the current view. If it still reads 'Original', the view didn't
    # load — fall back rather than silently pull the wrong (unfiltered) data.
    label = ""
    try:
        scope = await _resolve_toolbar_scope(page)
        label = (await scope.locator(
            '[data-tb-test-id="viz-viewer-toolbar-button-manage-customviews"]'
        ).first.inner_text()).strip()
        print(f"   toolbar view label: {label!r}")
    except Exception:
        pass
    if re.search(r"\boriginal\b", label, re.IGNORECASE):
        print("   (view label still 'Original' — custom view didn't load; "
              "falling back to manual filters)")
        return False

    print(f"   loaded custom view {view_name!r}")
    return True


# ====================================================================
#  Filter automation (Owner Name + Date Range)
# ====================================================================

def _fmt_date(d: date) -> str:
    """Tableau's date textareas accept M/D/YYYY with no leading zeros."""
    return f"{d.month}/{d.day}/{d.year}"


async def _viz_scope(page: Page):
    """
    Return the scope (page or iframe) holding the Tableau viz DOM.
    Filter widgets live wherever the viz lives.
    """
    iframes = page.locator("iframe")
    count = await iframes.count()
    print(f"   (probing {count} iframe(s) for the viz)")
    for i in range(count):
        src = (await iframes.nth(i).get_attribute("src")) or ""
        name = (await iframes.nth(i).get_attribute("name")) or ""
        if any(
            m in (src + name).lower()
            for m in ("tableau", "/views/", "/embed/", "viz")
        ):
            print(f"   (viz lives inside iframe #{i})")
            return page.frame_locator("iframe").nth(i)
    return page


async def _wait_for_viz_ready(viz, page: Page, timeout_ms: int = 60_000) -> None:
    """
    Block until no Tableau loading overlay is visible. `.tab-glass` is
    permanent (transparent click-capture), so we only wait for the
    real loading masks (`.wcGlassPane`, `#loadingGlassPane`).
    """
    glass = ".wcGlassPane:visible, #loadingGlassPane:visible"
    interval_ms, elapsed = 300, 0
    while elapsed < timeout_ms:
        try:
            count = await viz.locator(glass).count()
        except Exception:
            count = 0
        if count == 0:
            return
        await page.wait_for_timeout(interval_ms)
        elapsed += interval_ms
    print(f"   (warning: glass panes still visible after {timeout_ms}ms — proceeding)")


async def _toggle_filter_row(page: Page, row, label: str, want_checked: bool) -> None:
    """
    Toggle a Tableau categorical-filter row to a desired state.

    The outer `.FIItem` div carries `role="checkbox"` and `aria-checked`,
    but Tableau's Dojo widget wires its real click handler to inner
    elements. We try a few targets and verify after each click.
    """
    current = await row.get_attribute("aria-checked")
    wanted = "true" if want_checked else "false"
    if current == wanted:
        print(f'   "{label}" already {wanted} — no toggle needed')
        return

    print(f'   toggling "{label}": aria-checked {current} → {wanted}')
    targets = [
        ("FIText anchor",   "a.FIText"),
        ("fakeCheckBox",    "div.fakeCheckBox"),
        ("FICheckRadio",    "input.FICheckRadio"),
        ("facetOverflow",   "div.facetOverflow"),
        ("row itself",      None),
    ]
    for label_text, sub_selector in targets:
        target = row.locator(sub_selector).first if sub_selector else row
        try:
            await target.click(force=True, timeout=2000)
        except Exception:
            continue
        await page.wait_for_timeout(350)
        new_state = await row.get_attribute("aria-checked")
        if new_state == wanted:
            print(f"     after {label_text}: aria-checked={new_state}")
            return

    raise RuntimeError(
        f'Could not toggle "{label}" to aria-checked={wanted}.'
    )


async def set_owner_name_filter(page: Page, owner_name: str) -> None:
    """Restrict the Owner Name filter to a single owner."""
    print(f'-> Setting Owner Name filter to "{owner_name}"')
    viz = await _viz_scope(page)

    owner_filter = viz.locator(
        '.CategoricalFilter:has(h3.FilterTitle[title="Owner Name"])'
    )
    combobox = owner_filter.locator('[role="combobox"]').first
    await combobox.wait_for(state="visible", timeout=15_000)
    await combobox.click()
    await page.wait_for_timeout(800)

    all_item = viz.locator(".FIItem.all-item").first
    await all_item.wait_for(state="visible", timeout=5000)
    # Normalize to a clean slate before selecting the owner: SELECT (All) so
    # every value is checked, THEN deselect (All) so nothing is. This clears
    # whatever owner the shared dashboard loaded pre-selected — otherwise just
    # "deselect (All) + add Rafael" ADDS Rafael to a pinned subset and leaks
    # other offices' reps (Eve 2026-05-31). Each step no-ops when the row is
    # already in the target state.
    await _toggle_filter_row(page, all_item, "(All)", want_checked=True)
    await _toggle_filter_row(page, all_item, "(All)", want_checked=False)

    owner_row = viz.locator(
        f'.FIItem:has(a.FIText[title="{owner_name}"])'
    ).first
    await owner_row.wait_for(state="visible", timeout=5000)
    await owner_row.scroll_into_view_if_needed()
    await _toggle_filter_row(page, owner_row, owner_name, want_checked=True)

    print("   clicking Apply")
    enabled_apply = viz.locator(
        'button[title="Apply"]:not([disabled])'
    ).first
    await enabled_apply.wait_for(state="visible", timeout=10_000)
    await enabled_apply.click()

    print("   waiting for viz to finish reloading")
    await _wait_for_viz_ready(viz, page)
    await page.wait_for_timeout(1500)


async def reset_team_filter_to_all(page: Page) -> None:
    """Force the 'Captain's Bonus Teams v2' filter to (All).

    The shared ORDER LOG dashboard can load with this filter pinned to a
    specific team (e.g. 'Starr's Team'), which excludes the requested
    owner's orders and leaves the data table empty — the Crosstab dialog
    then only offers the 'Last Refresh' caption sheet, so the export has no
    data (Eve/Megan 2026-05-30). Resetting to (All) makes the pull immune to
    whatever the dashboard's saved filter state happens to be.

    The dashboard carries a legacy 'Captain's Bonus Teams' AND the current
    'Captain's Bonus Teams v2'; the bare 'Captain' prefix is ambiguous and can
    grab the wrong (hidden) one, so the dropdown never opens and the reset
    silently no-ops (Eve 2026-05-31). Pin the match to the 'v2' filter, retry
    the open (it sits far right and can load partially off-screen), and read
    back that (All) actually took so a stuck filter can't pass unnoticed."""
    print("-> Resetting 'Captain's Bonus Teams v2' filter to (All)")
    viz = await _viz_scope(page)

    team_filter = viz.locator(
        '.CategoricalFilter:has(h3.FilterTitle[title^="Captain"][title*="v2"])'
    ).first
    try:
        await team_filter.wait_for(state="visible", timeout=15_000)
    except PlaywrightTimeoutError:
        print("   (filter not found — skipping; dashboard layout may differ)")
        return

    combobox = team_filter.locator('[role="combobox"]').first

    # The filter sits far right and can load partially off-screen, so a single
    # force-click sometimes fails to open the dropdown — retry until the (All)
    # row is actually visible.
    all_item = viz.locator(".FIItem.all-item").first
    opened = False
    for attempt in (1, 2, 3):
        await combobox.scroll_into_view_if_needed()
        await combobox.click(force=True, timeout=10_000)
        await page.wait_for_timeout(800)
        try:
            await all_item.wait_for(state="visible", timeout=5000)
            opened = True
            break
        except PlaywrightTimeoutError:
            print(f"   (dropdown didn't open on attempt {attempt} — retrying)")

    if opened:
        try:
            await _toggle_filter_row(page, all_item, "(All)", want_checked=True)
        except Exception as e:
            print(f"   (could not select (All) on the team filter: {e})")
        # Read back so a stuck filter can't pass silently.
        state = await all_item.get_attribute("aria-checked")
        if state == "true":
            print("   verified: team filter '(All)' is selected")
        else:
            print(f"   WARNING: team filter '(All)' aria-checked={state!r} after "
                  "reset — it may still be pinned to a subset")
    else:
        print("   WARNING: could not open the team filter dropdown after 3 tries "
              "— it may still be pinned to a subset")

    # Commit + CLOSE the dropdown — otherwise the open overlay covers the
    # next filter's combobox. 'Show Apply button' filters expose an Apply
    # (scoped to this filter); 'apply immediately' filters have none and
    # commit on each click, so we just press Escape to close the list.
    applied = False
    apply = team_filter.locator('button[title="Apply"]:not([disabled])').first
    try:
        await apply.wait_for(state="visible", timeout=4000)
        await apply.click()
        applied = True
        print("   clicked Apply on team filter")
    except PlaywrightTimeoutError:
        pass
    if not applied:
        await page.keyboard.press("Escape")
        print("   closed team dropdown (apply-immediate)")

    await page.wait_for_timeout(500)
    await _wait_for_viz_ready(viz, page)
    await page.wait_for_timeout(1000)


async def reset_product_type_filter_to_all(page: Page) -> None:
    """Force the 'Product Type' filter to (All).

    The shared ORDER LOG dashboard loads with this filter pinned to a single
    product (observed: 'NEW INTERNET'), so an export silently contains only
    that product type even though the script applies no product filter
    (Eve 2026-05-31). Resetting to (All) makes the pull immune to whatever the
    dashboard's saved filter state happens to be. Matched by a title prefix so
    'Product Type' vs 'Product Type (Broken Out)' both resolve."""
    print("-> Resetting 'Product Type' filter to (All)")
    viz = await _viz_scope(page)

    product_filter = viz.locator(
        '.CategoricalFilter:has(h3.FilterTitle[title^="Product Type"])'
    ).first
    try:
        await product_filter.wait_for(state="visible", timeout=15_000)
    except PlaywrightTimeoutError:
        print("   (filter not found — skipping; dashboard layout may differ)")
        return

    combobox = product_filter.locator('[role="combobox"]').first
    # Like the team filter, this one can sit partially off-screen → scroll in
    # and force-click past Tableau's transparent click-capture.
    await combobox.scroll_into_view_if_needed()
    await combobox.click(force=True, timeout=10_000)
    await page.wait_for_timeout(800)

    all_item = viz.locator(".FIItem.all-item").first
    try:
        await all_item.wait_for(state="visible", timeout=5000)
        await _toggle_filter_row(page, all_item, "(All)", want_checked=True)
    except Exception as e:
        print(f"   (could not select (All) on the product type filter: {e})")

    # Commit + CLOSE the dropdown so its overlay doesn't cover the next widget.
    applied = False
    apply = product_filter.locator(
        'button[title="Apply"]:not([disabled])'
    ).first
    try:
        await apply.wait_for(state="visible", timeout=4000)
        await apply.click()
        applied = True
        print("   clicked Apply on product type filter")
    except PlaywrightTimeoutError:
        pass
    if not applied:
        await page.keyboard.press("Escape")
        print("   closed product type dropdown (apply-immediate)")

    await page.wait_for_timeout(500)
    await _wait_for_viz_ready(viz, page)
    await page.wait_for_timeout(1000)


async def set_date_range(page: Page, start_date: date, end_date: date) -> None:
    """Set the Start Date and End Date textareas at the top of the view."""
    print(
        f"-> Setting date range: {_fmt_date(start_date)} → {_fmt_date(end_date)}"
    )
    viz = await _viz_scope(page)

    for label, d in [("Start Date", start_date), ("End Date", end_date)]:
        await _wait_for_viz_ready(viz, page)
        box = viz.locator(f'textarea[aria-label="{label}"]').first
        await box.wait_for(state="visible", timeout=10_000)
        # force=True bypasses Tableau's permanent transparent click-capture.
        await box.click(force=True)
        await box.fill(_fmt_date(d))
        await box.press("Enter")

    await _wait_for_viz_ready(viz, page)


# ====================================================================
#  Download (Crosstab → CSV)
# ====================================================================

async def download_dashboard_csv(
    page: Page,
    workbook_name: str,
    tab_name: str,
    data_dir: Path,
) -> Path:
    """Trigger Download → Crosstab (CSV) and save to `data_dir`."""
    csv_path = _get_csv_save_path(workbook_name, tab_name, data_dir)
    scope = await _resolve_toolbar_scope(page)

    print('-> Opening Tableau Download menu')
    download_button = scope.locator(
        '[data-tb-test-id="viz-viewer-toolbar-button-download"], #download'
    ).first
    await download_button.wait_for(state="visible", timeout=15_000)
    await download_button.click()

    print('-> Clicking Crosstab option')
    crosstab_item = scope.locator(
        '[data-tb-test-id="download-flyout-TextMenuItem"]:has-text("Crosstab")'
    ).first
    await crosstab_item.wait_for(state="visible", timeout=10_000)
    await crosstab_item.click()
    await page.wait_for_timeout(1500)

    print('-> Selecting CSV format')
    # Click the label, not the input — label intercepts clicks.
    csv_label = scope.locator(
        '[data-tb-test-id="crosstab-options-dialog-radio-csv-Label"]'
    ).first
    await csv_label.wait_for(state="visible", timeout=10_000)
    await csv_label.click()

    print(f'-> Triggering download → {csv_path}')
    dialog_download = scope.locator(
        '[data-tb-test-id="export-crosstab-export-Button"]'
    ).first
    async with page.expect_download() as download_info:
        await dialog_download.click()

    download = await download_info.value
    await download.save_as(str(csv_path))
    print(f"-> Saved {csv_path}")
    return csv_path


def _set_order_log_dates_sync(start_date: date, end_date: date,
                              verbose: bool = True):
    """Build a sync `pre_export(page, viz)` hook that forces the ORDER LOG
    view's Start/End Date textareas to an EXACT window.

    The shared crosstab path navigates straight to CROSSTAB_VIEW_URL, whose
    baked 'Last 1 month' relative range ends on TODAY — so it drags in today's
    still-churning orders and lands one day past the intended 'last month →
    yesterday' window. Driving the textareas pins the export to the exact
    START_DATE → END_DATE regardless of the view's baked range. This is the
    sync twin of the async set_date_range() the legacy filter path uses; the
    shared pull is sync (sync-patchright), so it can't reuse that coroutine.

    The hook runs after the viz hydrates and on every retry attempt, so a
    re-navigation (which resets to the baked range) re-applies the dates."""
    def _hook(page, viz) -> None:
        if verbose:
            print(f"-> Forcing ORDER LOG date range: {_fmt_date(start_date)} "
                  f"→ {_fmt_date(end_date)}", flush=True)
        for label, d in (("Start Date", start_date), ("End Date", end_date)):
            box = viz.locator(f'textarea[aria-label="{label}"]').first
            box.wait_for(state="visible", timeout=15_000)
            # force=True bypasses Tableau's transparent click-capture overlay.
            box.click(force=True)
            box.fill(_fmt_date(d))
            box.press("Enter")
            page.wait_for_timeout(1200)
        # Let the viz recompute against the new window before the export reads
        # its data; the crosstab dialog's own sheet-poll tolerates the rest.
        page.wait_for_timeout(6000)
    return _hook


def download_order_log_crosstab(
    out_path: Path,
    *,
    allow_form_login: bool = False,
    verbose: bool = True,
) -> Path:
    """Pull the 'A.Order Log' crosstab via the SHARED Tableau storage_state
    session — the same path proven in output/_scratch_orderlog_publish.py, and
    the canonical helper that scratch now imports (so the two can't desync).

    Authenticates by the manually-exported ownerville storage_state: no
    Cloudflare Turnstile, no www/V2 sidebar nav. The date window is whatever
    relative range is baked into CROSSTAB_VIEW_URL ('Last 1 month'); this path
    can't drive the date textareas the legacy filter path used.

    SYNC (patchright sync API). Callers inside an asyncio loop MUST invoke this
    via asyncio.to_thread so sync_playwright doesn't trip the running loop.

    allow_form_login=True re-enables tableau_session's legacy ownerville
    form-drive (interactive/debug ONLY — it hits the Turnstile). Default off: a
    missing/expired session FAILS FAST inside tableau_session, pointing at
    output/_scratch_ownerville_export_state.py to re-export."""
    from automations.shared.tableau_patchright import (
        download_crosstab_patchright,
        tableau_session,
    )
    # Own the session so allow_form_login flows through; download_crosstab_
    # patchright reuses the page (and keeps its own 3x render-flake retry).
    with tableau_session(allow_form_login=allow_form_login,
                         verbose=verbose) as page:
        return download_crosstab_patchright(
            CROSSTAB_VIEW_URL, CROSSTAB_SHEET, out_path,
            verbose=verbose, page=page,
            # Pin the export to the exact 'last month → yesterday' window
            # instead of the view's baked 'Last 1 month' (which ends on today).
            pre_export=_set_order_log_dates_sync(START_DATE, END_DATE,
                                                 verbose=verbose),
        )


# --- Non-default owner: org-wide ALLREPS pull + Python-side owner filter ------
# The org-wide ALLREPS view exposes the SAME "A.Order Log" worksheet
# (CROSSTAB_SHEET) as the default path — just unfiltered by owner. It's the view
# canceled_orders / disconnects / scheduled_6_days_out already pull for their
# single-owner cuts, and it takes the date window via URL params (ISO dates).
ALLREPS_VIEW_URL_TMPL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/ORDERLOG/"
    "117748c0-9487-45e8-a5d4-c447093718d5/ALLREPS?:iid=1"
    "&Start%20Date={start}&End%20Date={end}"
)


def _filter_crosstab_by_owner(src: Path, dst: Path, owner_name: str) -> int:
    """Copy Tableau crosstab `src` → `dst`, keeping the caption+header lines but
    only the DATA rows whose 'Owner Name' cell matches `owner_name` (case-
    insensitive). Preserves the UTF-16 / tab format so _load_and_clean reads the
    result identically to a single-owner custom-view export. Returns rows kept.

    If the export has no 'Owner Name' header (empty/caption-only), it's written
    through unchanged so _load_and_clean's own empty handling takes over."""
    with open(src, "r", encoding="utf-16") as f:
        lines = f.readlines()
    header_idx = next(
        (i for i, ln in enumerate(lines)
         if "\t" in ln and any(c.strip().strip('"') == "Owner Name"
                               for c in ln.split("\t"))),
        None,
    )
    if header_idx is None:
        with open(dst, "w", encoding="utf-16", newline="") as f:
            f.writelines(lines)
        return 0
    header_cells = [c.strip().strip('"') for c in lines[header_idx].split("\t")]
    owner_i = header_cells.index("Owner Name")
    want = owner_name.strip().lower()
    kept = [ln for ln in lines[header_idx + 1:]
            if (cells := ln.split("\t")) and len(cells) > owner_i
            and cells[owner_i].strip().strip('"').lower() == want]
    with open(dst, "w", encoding="utf-16", newline="") as f:
        f.writelines(lines[: header_idx + 1])
        f.writelines(kept)
    return len(kept)


def _allreps_filtered_download(owner_name: str, tmp_dir: Path,
                               verbose: bool = True) -> Path:
    """Non-default-owner Order Log pull.

    Instead of driving the fragile ownerville sidebar-nav + manual 'Owner Name'
    filter (which silently returned an EMPTY crosstab for Rashad — confirmed
    2026-07-01, even though his office had orders), pull the org-wide ALLREPS
    'A.Order Log' crosstab through the SHARED storage_state session (no Turnstile,
    no sidebar nav) and filter to the owner Python-side — the same reliable
    pattern canceled_orders / disconnects / scheduled_6_days_out use. Returns a
    crosstab CSV in the single-owner shape the rest of the pipeline expects."""
    from automations.shared.tableau_patchright import download_crosstab_patchright
    raw = tmp_dir / "order_log_allreps.csv"
    url = ALLREPS_VIEW_URL_TMPL.format(start=START_DATE.isoformat(),
                                       end=END_DATE.isoformat())
    print(f"-> Downloading org-wide ALLREPS '{CROSSTAB_SHEET}' crosstab "
          f"({START_DATE} → {END_DATE}), then filtering to {owner_name!r}...")
    # Harvest-once seam (DEFAULT-OFF, fail-safe): all 8 office-metrics reports pull
    # this IDENTICAL raw ALLREPS crosstab and only differ in the owner filter below,
    # so when HARVEST_MODE=on and today's pull is already primed in the cache, serve
    # it byte-identically instead of re-scraping. Off / cache miss / stale / ANY
    # error → try_cache_view returns None → the live download runs exactly as before
    # (should_use_cache() is False by default, so this is inert). (Megan 2026-07-29)
    from automations.harvest import adapter as _hv
    if _hv.try_cache_view(url, CROSSTAB_SHEET, raw) is None:
        download_crosstab_patchright(url, CROSSTAB_SHEET, raw, verbose=verbose)
    # Remember every pending line's package org-wide before the owner filter —
    # Tableau blanks Package once a line goes Active (JD 2026-12-11).
    from automations.uploaded import package_memory as _pm
    _pm.learn_from_csv(raw)
    filtered = tmp_dir / "order_log_crosstab.csv"
    n = _filter_crosstab_by_owner(raw, filtered, owner_name)
    print(f"   ✓ {n} order-log row(s) for {owner_name}")
    return filtered


# ====================================================================
#  CSV → cleaned + color-coded .xlsx
# ====================================================================
#
# Translated 1:1 from the original Google Apps Script generateCleanedLog().
# Filter columns, drop empty-Rep rows, sort by Rep → Status order → Order
# Date, then write a formatted .xlsx with status-driven row colors.
# ====================================================================

# COLUMNS_TO_KEEP and FRIENDLY_HEADERS are positional twins — index N of one
# maps to index N of the other (df.columns = FRIENDLY_HEADERS in _load_and_clean).
# Keep them aligned when adding/moving a column.
COLUMNS_TO_KEEP = [
    "Rep",
    "sp.Order Date (copy)",
    "Customer Name",
    "sp.Customer Phone",
    "sp.SPM Number",
    "Product Type (Broken Out)",
    "Package",
    "spe.Phone",                    # the DEVICE sold on the line (wireless)
    "spe.Status",
    "spe.Install Date",
    "First Available Date",         # see _resolve_fad_column
    "Activatoin Date (order log)",  # typo matches source data
    "Tech Install",
    # Raf's Loom 2026-08-22 (payout clarity): both drive what a rep is paid.
    "Auto Bill Pay",
    "Next Up",
    # Raf 2026-08-22: tier bonus $ lands in the source "with FAI on Monday"
    # (Smart Circle) — OPTIONAL below, so it rides blank until it exists.
    "Rep Tier Bonus Amount",
]

FRIENDLY_HEADERS = [
    "Rep",
    "Order Date",
    "Customer Name",
    "Customer Phone",
    "SPM Number",
    "Product Type",
    "Package",
    "Device",
    "Status",
    "Install Date",
    "First Available Date",
    "Activation Date",
    "Tech Install",
    "Auto Bill Pay",
    "Next Up",
    "Tier Bonus $",
]

# Columns we KEEP if present but never REQUIRE — a view export that lacks one is
# backfilled blank rather than treated as an empty/caption-only export. Device
# (spe.Phone) is here so adding it can never blank a channel whose crosstab view
# doesn't carry it (e.g. if Raf's custom view differs from ALLREPS); Auto Bill
# Pay / Next Up ride the same guard.
OPTIONAL_RAW_COLUMNS = {"spe.Phone", "Auto Bill Pay", "Next Up",
                        "Rep Tier Bonus Amount", "First Available Date"}

STATUS_ORDER = [
    # NDS lines the rep must act on go FIRST in each rep's block, so they
    # don't blend into the other pendings (Colten 2026-11-10).
    "Pending Valid Payment",
    "Porting Issue",
    "Active",
    "Posted",           # NDS: the order posted (paid) — see nds_orderlog
    "Cancelled",
    "Delivered",
    "Disconnected",
    "Open",
    "Pending Shipment",
    "Scheduled",
    "Shipped",
    # SCI's 12/1/26 merged status: AT&T's in-flight word on a wireless line
    # (SaraPlus's finer word is gone from the export) — pending, like Shipped.
    "Confirmed",
    "",
]

STATUS_COLORS = {
    "Active":           "57BB8A",
    "Posted":           "57BB8A",
    "Cancelled":        "E67C73",
    "Disconnected":     "E67C73",
    "Scheduled":        "FFD666",
    "Open":             "FFD666",
    "Pending Shipment": "FFD666",
    "Shipped":          "FFD666",
    "Confirmed":        "FFD666",
    "Delivered":        "F6B26B",
    # NDS: plain "Pending" is in-flight (yellow); these two need the rep —
    # same light red as the Pending Orders board (Colten 2026-11-10).
    "Pending":               "FFD666",
    "Pending Valid Payment": "F8D7DA",
    "Porting Issue":         "F8D7DA",
}

STATUS_TEXT_COLORS = {
    "Cancelled":    "CC0000",
    "Disconnected": "CC0000",
    "Delivered":    "B45F06",
}

# Derived from FRIENDLY_HEADERS by label (1-based) so inserting/moving a column
# can't silently shift date formatting onto the wrong column.
DATE_COLUMN_NAMES = ("Order Date", "Install Date", "First Available Date",
                     "Activation Date")
DATE_COLUMN_INDEXES = tuple(
    FRIENDLY_HEADERS.index(name) + 1 for name in DATE_COLUMN_NAMES
)
# Raw columns read as TEXT, never inferred as numbers (set per build by
# column_profile; the house fiber log keeps none). A 12-digit account number
# inferred as a number lands in the .xlsx as 1.77E+11 on a narrow screen.
TEXT_RAW_COLUMNS: tuple = ()


def _status_sort_key(value) -> int:
    cleaned = str(value or "").strip()
    return STATUS_ORDER.index(cleaned) if cleaned in STATUS_ORDER else 999


# --- Payout-clarity display names (Raf's Loom 2026-08-22) --------------------
# The Package cell is what a rep reads to know what they sold and what they're
# paid on — the raw SKUs ("AT&T Extra 2.0", "Internet 1000 (Fiber 1 GIG)",
# "DIRECTV Streaming App CHOICE") made that a conversation. Display names line
# up with the commission sheet: Phone - <plan>, NEW INT <gig>, UPG INT <gig>,
# AIR, DTV <package>. Anything unrecognized passes through UNCHANGED — never
# hide what the source said.

def _pkg_speed(package_upper: str) -> str:
    for token, disp in (("5000", "5 GIG"), ("5 GIG", "5 GIG"),
                        ("1000", "1 GIG"), ("1 GIG", "1 GIG"),
                        ("500", "500"), ("300", "300")):
        if token in package_upper:
            return disp
    return ""


_NO_PACKAGE = "(no package in Tableau)"


def _blank_if_null(v) -> str:
    """'' for None / NaN / Tableau 'Null'. str(NaN) is 'nan' and NaN is
    truthy, so `str(v or '')` let a blank Tableau Package print as
    'NEW INT - nan' on every rep tab (JD, 2026-12-11)."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("nan", "null", "none") else s


def _display_package(product_type, package) -> str:
    pt = _blank_if_null(product_type).upper()
    pk = _blank_if_null(package)
    if not pk:
        # Say the source is missing it instead of a bare blank/'nan' — the
        # rep pays off this cell, so a hole has to read as a hole.
        lead = {"NEW INTERNET": "NEW INT", "UPGRADE INTERNET": "UPG INT"}.get(pt)
        return f"{lead} {_NO_PACKAGE}" if lead else ""
    up = pk.upper()
    if pt == "WIRELESS":
        plan = pk[5:] if up.startswith("AT&T ") else pk
        if plan.endswith(" 2.0"):
            plan = plan[:-4]
        return f"Phone - {plan.strip()}"
    if pt == "NEW INTERNET":
        s = _pkg_speed(up)
        return f"NEW INT {s}" if s else f"NEW INT - {pk}"
    if pt == "UPGRADE INTERNET":
        s = _pkg_speed(up)
        return f"UPG INT {s}" if s else f"UPG INT - {pk}"
    if pt == "AIR":
        s = _pkg_speed(up)
        return f"AIR {s}".strip()
    if pt == "VIDEO" and "DIRECTV" in up:
        # "DIRECTV Streaming App CHOICE" -> "DTV Choice" (matches the
        # commission sheet; there's only one DTV product, the package is
        # what matters).
        tail = pk[up.find("APP") + 3:].strip() if "APP" in up else ""
        return f"DTV {tail.title()}" if tail else pk
    return pk


def _display_next_up(product_type, next_up) -> str:
    """Wireless only — Next Up has nothing to do with internet (blank there).
    Source values are NEXT UP / OTHER."""
    if str(product_type or "").strip().upper() != "WIRELESS":
        return ""
    v = str(next_up or "").strip().upper()
    if not v:
        return ""
    return "Next Up" if v == "NEXT UP" else "No Next Up"


_TIER_BONUS_RAW = "Rep Tier Bonus Amount"


def _is_tier_bonus_header(name: str) -> bool:
    low = str(name).lower()
    return "bonus eligible" in low or ("tier" in low and "bonus" in low)


def _resolve_tier_bonus_column(df: pd.DataFrame) -> None:
    """Point whatever the source calls the tier bonus at _TIER_BONUS_RAW.

    Raf 2026-09-16: the Tier Bonus $ column rode blank on every Order Log
    because the Tableau field is "Bonus Eligible $" ($20 / $35 per line), not
    "Rep Tier Bonus Amount" — and an OPTIONAL column that isn't found is
    backfilled blank without a word. So match by meaning, blank Tableau's
    "Null", and when there is no such column say so with the headers we DID
    get."""
    if _TIER_BONUS_RAW not in df.columns:
        hits = [c for c in df.columns if _is_tier_bonus_header(c)]
        if hits:
            df.rename(columns={hits[0]: _TIER_BONUS_RAW}, inplace=True)
        else:
            if "Rep" in df.columns:
                print("  ⚠ no tier bonus column in this export — Tier Bonus $ "
                      f"will be blank. Headers: {list(df.columns)}")
            return
    col = df[_TIER_BONUS_RAW]
    df[_TIER_BONUS_RAW] = col.where(
        ~col.astype(str).str.strip().str.lower().isin({"null", "nan", ""}), "")


# First Available Date (Raf 2026-12-23): the first install date AT&T had open.
# SCI only keeps the FIRST value for sales from 12/22/2026 on; before that it
# was overwritten every time the order changed, so older sales stay blank.
_FAD_RAW = "First Available Date"
_FAD_FROM = date(2026, 12, 22)
_FAD_NO_DATES = "No open dates"     # AT&T's 12/31/2036 placeholder


def _resolve_fad_column(df: pd.DataFrame) -> None:
    """Point whatever the export calls it ('First available date', before 12/22
    'spe.dtr First Available Date') at _FAD_RAW, cleaned for display."""
    if "Rep" not in df.columns or "sp.Order Date (copy)" not in df.columns:
        return
    hit = next((c for c in df.columns if "first available" in c.lower()), None)
    if hit is None:
        print("  ⚠ no First Available Date column in this export — blank")
        return
    seen = pd.to_datetime(df[hit], errors="coerce")
    sold = pd.to_datetime(df["sp.Order Date (copy)"], errors="coerce")
    out = [None if pd.isna(f) or pd.isna(s) or s.date() < _FAD_FROM
           else _FAD_NO_DATES if f.year == 2036 else f
           for f, s in zip(seen, sold)]
    df.drop(columns=[hit], inplace=True)
    df[_FAD_RAW] = pd.Series(out, index=df.index, dtype=object)


# What the last _load_and_clean did with blank packages.
_LAST_PKG = {"filled": 0, "missing": 0, "internet": 0}


def _load_and_clean(csv_path: Path) -> pd.DataFrame:
    # Tableau exports UTF-16 LE with tab separators despite the .csv name.
    # 2026-05-30: the ORDER LOG view now prepends a title/caption line
    # ("Last Server Update… / Data Source Sales Date Range…") with no tabs,
    # which a naive read treats as the header. Find the real header row
    # dynamically — the first tab-separated line whose cells include "Rep" —
    # and parse from there, so a leading caption can't shift the columns.
    with open(csv_path, "r", encoding="utf-16") as f:
        lines = f.readlines()
    header_idx = next(
        (i for i, ln in enumerate(lines)
         if "\t" in ln and any(c.strip().strip('"') == "Rep"
                                for c in ln.split("\t"))),
        None,
    )
    # A caption-only export (no "Rep" header row) happens when the owner has
    # zero order-log rows in the window — common for a young office like
    # Rashad's. Tableau's Crosstab then offers only the "Last Refresh" caption
    # sheet, so the saved .csv has no data columns. Return an empty, correctly-
    # typed frame instead of crashing on df["Rep"] (KeyError) downstream.
    if header_idx is None:
        print(f"  (no 'Rep' header in {csv_path.name} — empty/caption-only "
              "export; owner likely has no orders in the window)")
        return pd.DataFrame(columns=FRIENDLY_HEADERS)

    df = pd.read_csv(csv_path, encoding="utf-16", sep="\t", skiprows=header_idx,
                     dtype={c: str for c in TEXT_RAW_COLUMNS} or None)
    # Tableau pads some header cells ("Next Up " with a trailing space in the
    # live ORDER LOG export) — normalize so name-based selection can't miss.
    df.columns = [str(c).strip() for c in df.columns]
    _resolve_tier_bonus_column(df)
    _resolve_fad_column(df)

    rep_blank = df["Rep"].isna() | (df["Rep"].astype(str).str.strip() == "")
    df = df.loc[~rep_blank].copy()
    # The crosstab appends a grand-total row (every cell literally "Total") —
    # it leaked into the Cleaned sheet AND spawned a phantom "Total" rep tab
    # (present in production copies through 2026-08-22). Drop it.
    df = df.loc[df["Rep"].astype(str).str.strip() != "Total"].copy()

    # Belt-and-suspenders: if the export has a "Rep" header but is missing some
    # expected columns (another sparse-export shape), don't KeyError on the
    # select — treat it as empty, same as the caption-only case above. OPTIONAL
    # columns (Device) don't count as missing: backfill them blank so a view
    # that lacks one still produces a full order log instead of an empty frame.
    missing = [c for c in COLUMNS_TO_KEEP
               if c not in df.columns and c not in OPTIONAL_RAW_COLUMNS]
    if missing:
        print(f"  (export missing column(s) {missing} — treating as empty)")
        return pd.DataFrame(columns=FRIENDLY_HEADERS)
    for opt in OPTIONAL_RAW_COLUMNS:
        if opt not in df.columns:
            df[opt] = ""
    # Tableau blanks Package once a line is Active: record what this pull
    # still shows, then give blank rows the package we saw while pending.
    from automations.uploaded import package_memory as _pm
    _pm.learn(df)
    _filled = _pm.fill_blanks(df)
    _LAST_PKG["filled"] = _filled
    if _filled:
        print(f"  -> {_filled} active line(s) got their package back from memory")
    df = df[COLUMNS_TO_KEEP].copy()

    for src_col in ("sp.Order Date (copy)", "spe.Install Date",
                    "Activatoin Date (order log)"):
        df[src_col] = pd.to_datetime(df[src_col], errors="coerce")

    df["_status_order"] = df["spe.Status"].map(_status_sort_key)
    df = df.sort_values(
        by=["Rep", "_status_order", "sp.Order Date (copy)"],
        kind="mergesort",
        na_position="last",
    ).drop(columns="_status_order")

    # Payout-clarity display names (fiber only — an alternate column profile
    # like the NDS log computes its own values and has no raw Product Type
    # column, so this block naturally skips it).
    if "Product Type (Broken Out)" in df.columns and "Package" in df.columns:
        df["Package"] = [
            _display_package(pt, pk)
            for pt, pk in zip(df["Product Type (Broken Out)"], df["Package"])]
        _net = df["Product Type (Broken Out)"].astype(str).str.upper(
            ).str.contains("INTERNET")
        _shown = df.loc[_net, "Package"].astype(str)
        _LAST_PKG["internet"] = int(_net.sum())
        _LAST_PKG["missing"] = int(_shown.str.contains(
            _NO_PACKAGE, regex=False).sum())
        print(f"  internet packages: {_LAST_PKG['internet']} line(s), "
              f"{_LAST_PKG['filled']} filled from memory, "
              f"{_LAST_PKG['missing']} still missing · shown as: "
              f"{dict(_shown.value_counts().head(8))}")
        if "Next Up" in df.columns:
            df["Next Up"] = [
                _display_next_up(pt, nu)
                for pt, nu in zip(df["Product Type (Broken Out)"], df["Next Up"])]

    df.columns = FRIENDLY_HEADERS
    return df


def _thin_border() -> Border:
    side = Side(border_style="thin", color="000000")
    return Border(left=side, right=side, top=side, bottom=side)


def _autosize_columns(ws, df: pd.DataFrame) -> None:
    """Column width comes from the DATA, not the header (Raf 2026-08-22:
    "cells too wide for the data") — the header wraps onto extra lines
    instead. A header word longer than the data still sets the floor so it
    never clips mid-word."""
    for col_idx, header in enumerate(FRIENDLY_HEADERS, start=1):
        col_series = df[header]
        # Use a defensive str() conversion per-cell. pandas's .astype(str)
        # leaves Arrow-backed nulls as `None`/NaN floats on newer pandas
        # versions, and .map(len) then trips on TypeError: 'float' has no
        # len. A plain generator + str() per value is bulletproof.
        data_len = max(
            (4,)
            + tuple(5 if hasattr(v, "to_pydatetime")
                    or isinstance(v, (date, datetime)) else len(str(v))
                    for v in col_series if v is not None
                    and not (isinstance(v, float) and pd.isna(v)))
        )
        longest_word = max((len(w) for w in header.split()), default=0)
        ws.column_dimensions[get_column_letter(col_idx)].width = (
            _ol_width(max(data_len, longest_word)))
    # Header cells wrap; give the row room for two lines.
    for cell in ws[1]:
        cell.alignment = _OL_CENTER_WRAP
    ws.row_dimensions[1].height = 34


def _owner_file_suffix(owner_name: str) -> str:
    """Filename suffix that stops a NON-default owner's Downloads artifacts from
    colliding with the default owner's same-day files. On the mini, Raf's daily
    run writes (and holds) `Order Log <date>.xlsx` / `Rep Activations <date>.png`;
    a non-default owner (e.g. Rashad) then hit `[Errno 1] Operation not permitted`
    overwriting the locked PNG, so Rep Activations silently dropped (2026-07-01).
    Empty for the default owner, so Raf's filenames are unchanged."""
    if owner_name == OWNER_NAME:
        return ""
    safe = "".join(c for c in owner_name if c.isalnum() or c in " -_").strip()
    return f" ({safe})" if safe else ""


# --------------------------------------------------------------------
#  Per-rep weekly breakdown tabs (Raf's "new order log")
#  For every rep in the (already owner-scoped) cleaned data, append:
#    - one "<Rep> <wk>-<wk> Paid <Fri>" tab per Sun-Sat week (ACTIVE sales)
#    - one "<Rep> P, D, C" tab (Pending / Disconnect / Cancel line items)
#  Pay date = the Friday AFTER the Saturday week-end (work week Sun-Sat).
#  Scopes itself automatically per channel because the frame is already
#  filtered to one owner upstream.
# --------------------------------------------------------------------
# Columns shown on each per-rep tab, in Raf's order (his mock, Loom
# 2026-08-22): payout-relevant fields (Package, install type, Auto Bill Pay,
# Next Up) up front with the customer's number; SPM at the end. Rep is in the
# tab name. The old Code column (A/P/D/C) is gone — the Status column and row
# colors already say it (Raf: "if it's nothing related to us, remove it").
_REP_TAB_COLUMNS = [
    "Order Date", "Customer Name", "Package", "Customer Phone",
    "Install Date", "First Available Date", "Activation Date", "Status",
    "Tech Install",
    "Auto Bill Pay", "Next Up", "Product Type", "Device", "SPM Number",
    "Tier Bonus $",
]
# Display-only header renames on the rep tabs (data keys stay canonical).
_REP_TAB_DISPLAY = {"Customer Phone": "Customer Number"}
_REP_FULL_HEADER = list(_REP_TAB_COLUMNS)
_REP_NCOL = len(_REP_FULL_HEADER)
_REP_TAB_DATE_COLS = {"Order Date", "Install Date", "First Available Date",
                      "Activation Date"}
_INVALID_SHEET_CHARS = str.maketrans({c: " " for c in r":\/?*[]"})

# House formatting for the whole order-log workbook (Megan 2026-07-17):
# Georgia 12pt bold, centered horizontally + vertically, borders on every
# filled cell, columns auto-fit. Georgia 12 renders ~1.3x wider than the
# width unit (Calibri 11), so autofit scales char count by _OL_WIDTH_FACTOR.
@contextmanager
def column_profile(columns_to_keep, friendly_headers, optional_raw=frozenset(),
                   rep_tab_columns=None, rep_tab_display=None, text_raw=()):
    """Swap the order-log column set for ONE build, then restore the house
    fiber layout — for a campaign whose lines have a different shape (the NDS
    wireless log). Everything the pipeline reads at call time is swapped
    together: the raw-column select, friendly headers, optional backfills, the
    date-format column indexes, and the per-rep-tab column list (derived the
    same way the house list is: drop Rep / Customer Phone / Tech Install).

    `rep_tab_columns` names the per-rep-tab columns outright (friendly names,
    in tab order) for an owner whose tabs differ from that derived list —
    Carlos's NDS crew tabs carry the line's number between Package and Status
    (2026-11-09). `rep_tab_display` is that build's header rename map; None
    keeps the house one.

    Date parsing in _load_and_clean keys off the house RAW names, so an
    alternate set must reuse them for its date columns ("sp.Order Date
    (copy)", "spe.Install Date", "Activatoin Date (order log)") — likewise
    "spe.Status" for the status sort/colors. When this isn't active the house
    globals are untouched, so every fiber office's log stays byte-identical."""
    # Validate BEFORE touching any global: a refused layout must leave the
    # house profile exactly as it was (there is no finally to restore it yet).
    friendly = list(friendly_headers)
    if rep_tab_columns is None:
        rep_cols = [h for h in friendly
                    if h not in ("Rep", "Customer Phone", "Tech Install")]
    else:
        unknown = [h for h in rep_tab_columns if h not in friendly]
        if unknown:
            raise ValueError(f"rep_tab_columns not in this profile's headers: "
                             f"{unknown}")
        rep_cols = list(rep_tab_columns)
    global COLUMNS_TO_KEEP, FRIENDLY_HEADERS, OPTIONAL_RAW_COLUMNS
    global DATE_COLUMN_INDEXES, _REP_TAB_COLUMNS, _REP_FULL_HEADER, _REP_NCOL
    global _REP_TAB_DISPLAY, TEXT_RAW_COLUMNS
    saved = (COLUMNS_TO_KEEP, FRIENDLY_HEADERS, OPTIONAL_RAW_COLUMNS,
             DATE_COLUMN_INDEXES, _REP_TAB_COLUMNS, _REP_FULL_HEADER, _REP_NCOL,
             _REP_TAB_DISPLAY, TEXT_RAW_COLUMNS)
    try:
        COLUMNS_TO_KEEP = list(columns_to_keep)
        TEXT_RAW_COLUMNS = tuple(text_raw)
        FRIENDLY_HEADERS = friendly
        OPTIONAL_RAW_COLUMNS = set(optional_raw)
        DATE_COLUMN_INDEXES = tuple(FRIENDLY_HEADERS.index(n) + 1
                                    for n in DATE_COLUMN_NAMES
                                    if n in FRIENDLY_HEADERS)
        _REP_TAB_COLUMNS = rep_cols
        _REP_FULL_HEADER = list(_REP_TAB_COLUMNS)
        _REP_NCOL = len(_REP_FULL_HEADER)
        if rep_tab_display is not None:
            _REP_TAB_DISPLAY = dict(rep_tab_display)
        yield
    finally:
        (COLUMNS_TO_KEEP, FRIENDLY_HEADERS, OPTIONAL_RAW_COLUMNS,
         DATE_COLUMN_INDEXES, _REP_TAB_COLUMNS, _REP_FULL_HEADER,
         _REP_NCOL, _REP_TAB_DISPLAY, TEXT_RAW_COLUMNS) = saved


_OL_FONT_NAME = "Georgia"
_OL_FONT_SIZE = 12
_OL_WIDTH_FACTOR = 1.3
_OL_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=False)
_OL_CENTER_WRAP = Alignment(horizontal="center", vertical="center",
                            wrap_text=True)


def _ol_font(color: str = "000000", italic: bool = False) -> Font:
    return Font(name=_OL_FONT_NAME, size=_OL_FONT_SIZE, bold=True,
                color=color, italic=italic)


def _ol_width(char_len: int) -> float:
    return min(char_len * _OL_WIDTH_FACTOR + 3, 80)


def _pdc_code(status) -> str | None:
    """Active/Posted -> None (belongs in a week tab); else P/D/C for the
    pendings tab."""
    s = str(status or "").strip()
    if s in ("Active", "Posted"):
        return None
    if s == "Cancelled":
        return "C"
    if s == "Disconnected":
        return "D"
    return "P"


def _week_bounds(d: date):
    """Sun-Sat week containing d -> (sunday, saturday, paid_friday)."""
    start = d - timedelta(days=(d.weekday() + 1) % 7)
    end = start + timedelta(days=6)
    return start, end, end + timedelta(days=6 + 7 * PAY_EXTRA_WEEKS)


# A campaign paid LATER than the house Friday-after: Verizon pays two weeks
# behind (Carlos 2026-11-07), so its log sets this to 1 for its own build
# (verizon_office.thread_boards). 0 = every other office, unchanged.
PAY_EXTRA_WEEKS = 0


# Raf 2026-09-16: a pay-period calendar on every Order Log — a few weeks back so
# reps can match what they were just paid, the rest forward.
PAY_PERIOD_WEEKS_BACK = 3
PAY_PERIOD_WEEKS = 10
PAY_PERIOD_TAB = "Pay Period"


def _pay_period_weeks(today: date, back: int = PAY_PERIOD_WEEKS_BACK,
                      total: int = PAY_PERIOD_WEEKS) -> list:
    """(sunday, saturday, paid_friday) for `total` weeks, starting `back` weeks
    before the week containing today."""
    from automations.shared.pay_period import pay_weeks
    return [(a, b, c + timedelta(weeks=PAY_EXTRA_WEEKS))
            for a, b, c in pay_weeks(today, back, total)]


def _write_pay_period_table(sh, top: int, left: int, today: date) -> tuple:
    """Draw the Activation/Pay Week table (Week Start Sunday / Week End Saturday
    / Pay Date Friday) with its top-left at (top, left). The running week is
    highlighted. Returns (next free row, rows that must not drive widths)."""
    border = _thin_border()
    title_fill = PatternFill("solid", fgColor="6D8FC9")
    head_fill = PatternFill("solid", fgColor="1F3864")
    band_fill = PatternFill("solid", fgColor="C9DAF8")
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    now_fill = PatternFill("solid", fgColor="FFE599")
    bold = Font(name=_OL_FONT_NAME, size=_OL_FONT_SIZE, bold=True)
    bold_white = Font(name=_OL_FONT_NAME, size=_OL_FONT_SIZE, bold=True,
                      color="FFFFFF")
    skip_rows = set()

    def _put(r, c, value, fill, font, fmt=None):
        cell = sh.cell(row=r, column=c, value=value)
        cell.fill, cell.font, cell.border = fill, font, border
        cell.alignment = _OL_CENTER
        if fmt:
            cell.number_format = fmt
        return cell

    r = top
    for c in range(left, left + 3):
        _put(r, c, None, title_fill, bold)
    sh.cell(row=r, column=left, value="Activation/Pay Week")
    sh.merge_cells(start_row=r, start_column=left, end_row=r,
                   end_column=left + 2)
    skip_rows.add(r); r += 1
    for heads in (("Week Start", "Week End", "Pay Date"),
                  ("Sunday", "Saturday", "Friday")):
        for i, h in enumerate(heads):
            _put(r, left + i, h, head_fill, bold_white)
        skip_rows.add(r); r += 1

    this_week = _week_bounds(today)
    for n, week in enumerate(_pay_period_weeks(today)):
        is_now = week == this_week
        fill = now_fill if is_now else (band_fill if n % 2 else white_fill)
        font = bold if is_now else _ol_font()
        for i, d in enumerate(week):
            _put(r, left + i, d, fill, font, "m/d/yy")
        r += 1
    note = sh.cell(row=r, column=left,
                   value="Highlighted = this week")
    note.font = _ol_font(italic=True)
    skip_rows.add(r)
    return r + 1, skip_rows


def _add_pay_period_tab(wb, today: date) -> None:
    """Its own 'Pay Period' tab, FIRST in the book (Raf 2026-09-19) — it's the
    calendar the whole office looks up, so the file opens on it."""
    sh = wb.create_sheet(PAY_PERIOD_TAB, index=0)
    _write_pay_period_table(sh, 1, 1, today)
    for c in "ABC":
        sh.column_dimensions[c].width = _ol_width(12)
    wb.active = 0                     # opens on the calendar, not on the log


def _md(d: date) -> str:
    return f"{d.month}.{d.day:02d}"


def _rep_short(rep: str) -> str:
    """First name + last initial, e.g. 'Ronnie Dufour' -> 'Ronnie D.'."""
    parts = str(rep).split()
    if not parts:
        return "Rep"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."


def _unique_sheet_title(base: str, used: set) -> str:
    """Excel sheet titles: <=31 chars, no : \\ / ? * [ ], and unique."""
    title = base.translate(_INVALID_SHEET_CHARS)[:31].rstrip()
    if title not in used:
        used.add(title)
        return title
    for n in range(2, 100):
        tag = f" {n}"
        title = (base.translate(_INVALID_SHEET_CHARS)[:31 - len(tag)].rstrip() + tag)
        if title not in used:
            used.add(title)
            return title
    used.add(base[:31])
    return base[:31]


def _as_date(v):
    """A cell's date, or None for blank/NaT/NaN."""
    if v is None:
        return None
    try:
        if pd.isna(v):              # covers NaT (pandas) and NaN, not plain dates
            return None
    except (TypeError, ValueError):
        pass
    return v.date() if hasattr(v, "date") else v


def _eff_date(order, install, activ):
    """Date that decides the pay week: activation, else install, else order."""
    for v in (activ, install, order):
        d = _as_date(v)
        if d is not None:
            return d
    return None


def _sale_recency(rec, today: date):
    """When this line last showed the rep working: its newest date that has
    already happened, or None if the line is all blanks/future.

    Dates in the future are ignored on purpose. Installs get scheduled weeks
    out, so the newest date in an Order Log is routinely an install that hasn't
    happened — counting it would drag the whole log's cutoff past today and
    drop the tabs of reps who sold this morning.
    """
    seen = [d for d in (_as_date(rec.get("Activation Date")),
                        _as_date(rec.get("Install Date")),
                        _as_date(rec.get("Order Date")))
            if d is not None and d <= today]
    return max(seen) if seen else None


def _write_rep_row(ws, row_idx: int, values: list, border, center_v,
                   bg: str, fc: str) -> None:
    fill = PatternFill("solid", fgColor=bg)
    font = _ol_font(fc)
    for col_idx, (header, value) in enumerate(values, start=1):
        is_date = header in _REP_TAB_DATE_COLS
        if not isinstance(value, str) and pd.isna(value):
            value = None
        elif is_date and hasattr(value, "to_pydatetime"):
            value = value.to_pydatetime()
        cell = ws.cell(row=row_idx, column=col_idx, value=value)
        cell.fill, cell.alignment, cell.border = fill, _OL_CENTER, border
        cell.font = font
        if is_date:
            cell.number_format = "m/d"


# The AUTOMATION MASTER workbook — where the self-serve Pay Structure editor
# saves each office's structure (one tab per office). The Order Log reads it live
# each run, so an overnight pricing change shows up the next morning. Set as an
# env default (setdefault) so a caller can still override; the mini reads it with
# the Hub OAuth token, no per-machine config needed beyond `lucy update`.
_PAY_STRUCTURE_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"


def _load_pay_grid(owner: str):
    """The office's pay structure for this owner, or None. Any failure disables
    the estimate silently — it must never break the Order Log itself."""
    if not owner:
        return None
    try:
        import os
        os.environ.setdefault("PAY_STRUCTURE_SHEET_ID", _PAY_STRUCTURE_SHEET_ID)
        from automations.pay_structure import offices as _po, store as _ps
        if not _ps.estimate_live():          # gated OFF until go-live (PAY_ESTIMATE_LIVE=1)
            return None
        office = _po.for_owner(owner)
        if not office:
            return None
        grid = _ps.load(office.key)
        # 'att_residential' is the campaign this (residential AT&T) log prices.
        if grid and "att_residential" in grid.rates:
            return grid
    except Exception:
        pass
    return None


def _sale_type_counts(recs) -> dict:
    """Tally a week's ACTIVE lines by exact sale type ('PRODUCT TYPE — Package'),
    the same key the pay editor prices against."""
    counts: dict = {}
    for rec in recs:
        pt = str(rec.get("Product Type", "") or "").strip()
        pk = str(rec.get("Package", "") or "").strip()
        if pt and pk:
            key = "{} — {}".format(pt, pk)
            counts[key] = counts.get(key, 0) + 1
    return counts


# Raf 2026-09-19: a rep with nothing sold in the last two activation weeks is
# most likely not selling any more — no tab for them.
REP_TAB_ACTIVE_WEEKS = 2

# Owners whose rep tabs show ONLY Pending / Disconnect / Cancel (+ the pay-week
# calendar): no "Paid Friday" week sections, no pay-level columns. Sahil
# 2026-11-05: he transfers sales between reps and runs the paycheck talk
# himself every Thursday, so Lucy's "paid" list would only confuse it.
NO_PAY_REP_TAB_OWNERS = {"Sahil Multani"}


def _rep_tab_cutoff(newest: date, weeks: int = REP_TAB_ACTIVE_WEEKS) -> date:
    """Earliest sale date that still earns a rep their own tab: the Sunday of
    the week `weeks - 1` back from the log's newest sale.

    Anchored to the newest sale in the FILE, not to today, so re-running an old
    export still writes the tabs it would have written that day instead of an
    empty workbook.
    """
    return _week_bounds(newest)[0] - timedelta(weeks=weeks - 1)


def _append_rep_breakdown_tabs(wb, df: pd.DataFrame, owner: str = "",
                               today=None) -> int:
    """Append ONE tab per rep: weeks stacked as sections (Active), then a
    Pending/Disconnect/Cancel section. Returns the number of tabs added.

    One tab per rep (not per rep-week) keeps the count sane for a big office
    (~150 reps) and lets a rep open their single tab and see everything.

    When the office has entered a pay structure (the self-serve Pay Structure
    link), each week section also gets a rough "Estimated pay by level" line —
    what that rep would earn at Level 1/2/3… from that week's active lines. No
    structure → nothing extra shows.
    """
    if df.empty or "Rep" not in df.columns:
        return 0
    today = today or date.today()

    hide_pay = owner in NO_PAY_REP_TAB_OWNERS
    pay_grid = None if hide_pay else _load_pay_grid(owner)
    # When the office has a pay structure, each rep tab gains one column per
    # leader level (after Activation Date) showing that product's pay, plus a
    # TOTAL row per week. No structure -> the tab is exactly as before.
    _levels = list(pay_grid.levels) if pay_grid else []
    _full_header = _REP_FULL_HEADER + _levels
    _ncol = len(_full_header)
    border = _thin_border()
    header_fill = PatternFill("solid", fgColor="434343")
    header_font = _ol_font("FFFFFF")
    week_fill = PatternFill("solid", fgColor="2563EB")
    pend_fill = PatternFill("solid", fgColor="C55A11")
    banner_font = _ol_font("FFFFFF")                 # week/pay-date banner
    legend_font = _ol_font(italic=True)
    center_v = _OL_CENTER
    used = {ws.title for ws in wb.worksheets}
    added = 0

    def _banner(sh, r, text, fill, font):
        cell = sh.cell(row=r, column=1, value=text)
        cell.fill, cell.font, cell.alignment, cell.border = fill, font, _OL_CENTER, border
        sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=_ncol)

    def _header(sh, r):
        for c, h in enumerate(_full_header, start=1):
            cell = sh.cell(row=r, column=c, value=_REP_TAB_DISPLAY.get(h, h))
            cell.font, cell.fill = header_font, header_fill
            cell.alignment, cell.border = _OL_CENTER, border

    def _week_key(rec):
        return _eff_date(rec["Order Date"], rec["Install Date"], rec["Activation Date"]) or date.min

    # One pass over the log, bucketed per rep. "latest" is that rep's newest
    # sale (P/D/C lines count — the order was still written) and decides
    # whether they get a tab at all.
    per_rep: dict = {}
    for row in df.itertuples(index=False, name=None):
        rec = dict(zip(FRIENDLY_HEADERS, row))
        raw_rep = rec.get("Rep")
        rep = "" if raw_rep is None or pd.isna(raw_rep) else str(raw_rep).strip()
        if not rep:                       # blank/NaN rep never got a tab
            continue
        bucket = per_rep.setdefault(rep, {"weeks": {}, "pdc": [], "latest": None})
        eff = _eff_date(rec["Order Date"], rec["Install Date"], rec["Activation Date"])
        seen = _sale_recency(rec, today)
        if seen and (bucket["latest"] is None or seen > bucket["latest"]):
            bucket["latest"] = seen
        code = _pdc_code(rec["Status"])
        if code is None:
            if eff is None:
                continue
            bucket["weeks"].setdefault(_week_bounds(eff), []).append(rec)
        else:
            bucket["pdc"].append((code, rec))

    newest = max((b["latest"] for b in per_rep.values() if b["latest"]),
                 default=None)
    cutoff = _rep_tab_cutoff(newest) if newest else None
    quiet = 0

    for rep, bucket in per_rep.items():
        weeks, pdc, latest = bucket["weeks"], bucket["pdc"], bucket["latest"]
        if hide_pay:
            weeks = {}
        if not weeks and not pdc:
            continue
        # No dated line at all -> can't tell they went quiet, so keep the tab.
        if cutoff and latest and latest < cutoff:
            quiet += 1
            continue

        sh = wb.create_sheet(_unique_sheet_title(rep, used))   # full name; tab per rep
        banner_rows: set = set()
        header_rows: set = set()
        r = 1

        # Week sections (Active), earliest first. A blank row between sections.
        for (ws_, we_, paid) in sorted(weeks):
            _banner(sh, r, f"Week {_md(ws_)} to {_md(we_)}  •  Paid Friday {_md(paid)}",
                    week_fill, banner_font)
            banner_rows.add(r); r += 1
            _header(sh, r); header_rows.add(r); r += 1
            for rec in sorted(weeks[(ws_, we_, paid)], key=_week_key):
                _write_rep_row(sh, r, [(h, rec[h]) for h in _REP_TAB_COLUMNS],
                               border, center_v, "57BB8A", "000000")
                if pay_grid:
                    _write_pay_cells(sh, r, rec, pay_grid, len(_REP_FULL_HEADER) + 1,
                                     "57BB8A", border, active=True)
                r += 1
            if pay_grid:
                r = _write_week_total(sh, r, weeks[(ws_, we_, paid)], pay_grid,
                                      len(_REP_FULL_HEADER), _ncol, border, banner_rows)
            r += 2   # spacer between sections

        # Pending / Disconnect / Cancel section. The old Code letters are gone
        # (Raf 2026-08-22) — the Status column + row colors say it; the legend
        # survives only to explain NYP when the office prices its sales.
        if pdc:
            _banner(sh, r, "Pending / Disconnect / Cancel", pend_fill, banner_font)
            banner_rows.add(r); r += 1
            if pay_grid:
                _legend = ("Legend:  NYP = Not Yet Priced (office hasn't set "
                           "a rate; not in the total)")
                _banner(sh, r, _legend, PatternFill("solid", fgColor="FFF2CC"),
                        legend_font)
                banner_rows.add(r); r += 1
            _header(sh, r); header_rows.add(r); r += 1
            for code, rec in sorted(pdc, key=lambda x: (_status_sort_key(x[1]["Status"]) > 1,
                                                       x[0], _week_key(x[1]))):
                bg = STATUS_COLORS.get(str(rec["Status"]).strip(), "FFD666")
                _write_rep_row(sh, r, [(h, rec[h]) for h in _REP_TAB_COLUMNS],
                               border, center_v, bg, "000000")
                if pay_grid:
                    _write_pay_cells(sh, r, rec, pay_grid, len(_REP_FULL_HEADER) + 1,
                                     bg, border, active=False)
                r += 1
            r += 2

        # Pay-period calendar under everything, same on every rep tab.
        _, pay_rows = _write_pay_period_table(sh, r, 1, today)
        banner_rows |= pay_rows

        _autosize_rep_tab(sh, banner_rows, header_rows)
        for c in range(1, 4):                 # room for the calendar's dates
            dim = sh.column_dimensions[get_column_letter(c)]
            dim.width = max(dim.width or 0, _ol_width(9))
        added += 1

    if quiet:
        print(f"  ({quiet} rep(s) with no sale since {cutoff:%m/%d}: no tab)")
    return added


_PAY_CAMPAIGN = "att_residential"        # the campaign the residential log prices
_MONEY_FMT = '"$"#,##0'


def _line_rates(rec, pay_grid):
    """(per-level rates for this line, is_unpriced). Unpriced = no rate at any
    level (the office hasn't set one) -> shown as NYP, excluded from the total."""
    key = "{} — {}".format(str(rec.get("Product Type", "") or "").strip(),
                           str(rec.get("Package", "") or "").strip())
    vals = [pay_grid.rate(_PAY_CAMPAIGN, key, lvl) for lvl in pay_grid.levels]
    return vals, (not any(vals))


def _write_pay_cells(sh, r, rec, pay_grid, start_col, bg, border, active):
    """Per-level pay cells for one line. Active lines show $ (or red NYP); a
    P/D/C line leaves them blank (it doesn't pay)."""
    fill = PatternFill("solid", fgColor=bg)
    vals, unpriced = _line_rates(rec, pay_grid)
    for i, _lvl in enumerate(pay_grid.levels):
        cell = sh.cell(row=r, column=start_col + i)
        cell.fill, cell.alignment, cell.border = fill, _OL_CENTER, border
        if not active:
            cell.font = _ol_font("000000")
            continue
        if unpriced:
            cell.value, cell.font = "NYP", _ol_font("CC0000")
        else:
            cell.value, cell.font = vals[i], _ol_font("000000")
            cell.number_format = _MONEY_FMT


def _write_week_total(sh, r, recs, pay_grid, base_ncol, ncol, border, banner_rows: set) -> int:
    """A TOTAL row under a week's active lines: label across the base columns,
    then the summed pay in each level column (office brand color)."""
    totals = [sum(_line_rates(rec, pay_grid)[0][i] for rec in recs)
              for i in range(len(pay_grid.levels))]
    accent = (pay_grid.accent or "#1F9D57").lstrip("#") or "1F9D57"
    label = sh.cell(row=r, column=1,
                    value="\U0001F4B5 TOTAL — estimated pay this week")
    label.fill = PatternFill("solid", fgColor="F2F2F2")
    label.font = _ol_font("333333")
    label.alignment = Alignment(horizontal="right", vertical="center")
    label.border = border
    sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=base_ncol)
    for i in range(len(pay_grid.levels)):
        cell = sh.cell(row=r, column=base_ncol + 1 + i, value=totals[i])
        cell.fill = PatternFill("solid", fgColor=accent)
        cell.font = _ol_font("FFFFFF")
        cell.alignment, cell.border = _OL_CENTER, border
        cell.number_format = _MONEY_FMT
    banner_rows.add(r)
    return r + 1


def _autosize_rep_tab(ws, banner_rows: set, header_rows: set = frozenset()) -> None:
    """Widths come from the DATA rows (Raf 2026-08-22) — header rows wrap
    onto two lines instead of stretching their columns. A header's longest
    single word still floors the width so nothing clips mid-word."""
    widths: dict = {}
    head_word: dict = {}
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column):
        for cell in row:
            if cell.row in banner_rows or cell.value in (None, ""):
                continue
            col = cell.column_letter
            if cell.row in header_rows:
                longest = max((len(w) for w in str(cell.value).split()),
                              default=0)
                head_word[col] = max(head_word.get(col, 0), longest)
                continue
            length = 5 if isinstance(cell.value, (date, datetime)) else len(str(cell.value))
            widths[col] = max(widths.get(col, 0), length)
    for col in set(widths) | set(head_word):
        ws.column_dimensions[col].width = _ol_width(
            max(widths.get(col, 0), head_word.get(col, 0), 4))
    for hr in header_rows:
        for cell in ws[hr]:
            if cell.value not in (None, ""):
                cell.alignment = _OL_CENTER_WRAP
        ws.row_dimensions[hr].height = 34


# Set by csv_to_xlsx when the per-rep breakdown tabs failed to build. The .xlsx
# still posts (base tab only); main() reads this to exit non-zero. Module-level
# rather than a return value so csv_to_xlsx's signature stays Path-returning for
# the Hub card and the standalone callers.
_TAB_ERROR: Optional[str] = None


def _phone_readable(wb) -> None:
    """Every office's single file reads like the letter files (Eve 2026-11-11,
    Natalia's log on her phone: the tabs have no names). Slack's phone preview
    never shows tab NAMES -- the pages just scroll by -- so each rep tab gets
    its name in a big black band on top, and the long Cleaned Order Log moves
    to the end so the reps' pages come first. Same helpers as the split."""
    from automations.uploaded import order_log_split as ols
    for name in wb.sheetnames:
        if name not in ols.NON_REP_TABS:
            ols._name_banner(wb[name], name)
    if ols.LOG_TAB in wb.sheetnames:
        wb.move_sheet(ols.LOG_TAB,
                      offset=len(wb.sheetnames) - 1 - wb.sheetnames.index(ols.LOG_TAB))


def csv_to_xlsx(csv_path: Path, output_dir: Path, name_suffix: str = "",
                owner: str = "") -> Path:
    """Build the cleaned, color-coded .xlsx ready for Slack.

    Sets the module-level _TAB_ERROR when the per-rep breakdown tabs failed to
    build: the .xlsx still ships (base tab only), but main() must exit non-zero
    so the miss reaches the manifest + summary email."""
    output_dir.mkdir(parents=True, exist_ok=True)
    df = _load_and_clean(csv_path)

    filename = f"Order Log {date.today():%m-%d-%Y}{name_suffix}.xlsx"
    out_path = output_dir / filename

    wb = Workbook()
    ws = wb.active
    ws.title = "Cleaned Order Log"

    border = _thin_border()
    header_fill = PatternFill("solid", fgColor="434343")
    header_font = _ol_font("FFFFFF")

    for col_idx, header in enumerate(FRIENDLY_HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = _OL_CENTER
        cell.border = border

    status_col_position = FRIENDLY_HEADERS.index("Status")

    for row_offset, row in enumerate(df.itertuples(index=False), start=2):
        status = str(row[status_col_position] or "").strip()
        bg = STATUS_COLORS.get(status, "FFFFFF")
        fill = PatternFill("solid", fgColor=bg)
        font = _ol_font("000000")   # font always black; status shown by fill color

        for col_idx, value in enumerate(row, start=1):
            if pd.isna(value):
                value = None
            elif col_idx in DATE_COLUMN_INDEXES and hasattr(value, "to_pydatetime"):
                value = value.to_pydatetime()

            cell = ws.cell(row=row_offset, column=col_idx, value=value)
            cell.fill = fill
            cell.font = font
            cell.alignment = _OL_CENTER
            cell.border = border
            if col_idx in DATE_COLUMN_INDEXES:
                cell.number_format = "m/d"

    _autosize_columns(ws, df)
    ws.freeze_panes = "A2"

    # Raf's "new order log": append per-rep weekly + P/D/C breakdown tabs. Scoped
    # automatically per channel — df is already filtered to one owner upstream.
    #
    # Guarded like the Rep Activations image is: a crash while building the
    # per-rep tabs must NOT take down the Order Log itself. Before this, the
    # whole tab-building path sat outside any try/except, so one bad cell would
    # kill csv_to_xlsx and the metric posted NOTHING — the opposite of the
    # intended "one failure doesn't take the other down". The base Cleaned Order
    # Log tab is already complete at this point, so we save and post it, and the
    # error rides out via _TAB_ERROR so the run exits non-zero instead of green.
    global _TAB_ERROR
    _TAB_ERROR = None
    try:
        n_tabs = _append_rep_breakdown_tabs(wb, df, owner)
        if n_tabs:
            print(f"  (added {n_tabs} per-rep breakdown tab(s))")
    except Exception as e:  # noqa: BLE001 — see above; base tab still ships
        _TAB_ERROR = f"{type(e).__name__}: {e}"
        print(f"  ⚠ per-rep breakdown tabs skipped: {e}")
    try:
        _add_pay_period_tab(wb, date.today())
    except Exception as e:  # noqa: BLE001 — a calendar never sinks the log
        print(f"  ⚠ Pay Period tab skipped: {e}")
    try:
        _phone_readable(wb)
    except Exception as e:  # noqa: BLE001 — layout polish never sinks the log
        print(f"  ⚠ rep name banners skipped: {e}")

    # Resilient save: if today's file is still open in Excel, Windows locks it
    # and wb.save() raises PermissionError. Fall back to a timestamped name so
    # the run still produces a deliverable instead of crashing (Eve 2026-06-01).
    try:
        wb.save(out_path)
    except PermissionError:
        timestamp = datetime.now().strftime("%H%M%S")
        out_path = output_dir / f"Order Log {date.today():%m-%d-%Y}{name_suffix} {timestamp}.xlsx"
        print(f"  (target .xlsx was locked — likely open in Excel; saving to "
              f"{out_path.name} instead)")
        wb.save(out_path)
    return out_path


# ====================================================================
#  Entry point
# ====================================================================

async def _legacy_filter_download(owner_name: str, tmp_dir: Path,
                                  allow_form_login: bool) -> Path:
    """Legacy download path — the original self-contained flow, preserved as a
    fallback. Drives ownerville login (form-drive only if allow_form_login;
    storage_state reuse otherwise), navigates Tableau, applies the per-owner
    Custom View or manual filters, sets the 'last month -> yesterday' date
    range, and downloads the Crosstab.

    Still the ONLY path that serves a non-default --owner, since the shared
    crosstab view (CROSSTAB_VIEW_URL) is Rafael-specific."""
    async with launch_stealth_browser() as page:
        await login(page, allow_form_login=allow_form_login)

        tableau_page = await navigate_to_workbook(
            page,
            workbook_name=WORKBOOK_NAME,
            tab_name=TAB_NAME,
            screenshot_dir=SCREENSHOT_DIR,
        )

        # Prefer the saved per-owner Custom View: it already has Owner Name,
        # Product Type and Captain's Bonus Teams v2 set correctly, so we
        # only adjust dates. The view is owner-specific, so try it only for
        # the default owner; any other --owner uses the manual filter path.
        # If the view can't be loaded, fall back to driving the filters by
        # hand (the original, self-contained path).
        view_applied = False
        if owner_name == OWNER_NAME:
            view_applied = await apply_custom_view(
                tableau_page, CUSTOM_VIEW_URL, CUSTOM_VIEW_NAME
            )

        if not view_applied:
            # Owner Name first — proves the filter panel has rendered, so
            # the team-filter reset below reliably finds its dropdown.
            await set_owner_name_filter(tableau_page, owner_name)
            await reset_team_filter_to_all(tableau_page)
            await reset_product_type_filter_to_all(tableau_page)

        # Dates always get set last — the Custom View may bake in its own
        # range, so we override regardless of which path ran above.
        await set_date_range(tableau_page, START_DATE, END_DATE)

        return await download_dashboard_csv(
            tableau_page,
            workbook_name=WORKBOOK_NAME,
            tab_name=TAB_NAME,
            data_dir=tmp_dir,
        )


def too_big_for_phone(xlsx_path: Path) -> bool:
    """An office's single file got too big for Slack's phone preview, so it
    gets Raf's letter posts instead (Eve 2026-11-01). If the check itself
    breaks, stay on the single file."""
    from automations.shared import metrics_email_capture
    from automations.uploaded import order_log_split as ols
    # An email office has no channel to post letters in: the split died on
    # channel_not_found and Christian's log never arrived (2026-11-02). The
    # single file is attached to the mail, where the phone preview doesn't apply.
    if metrics_email_capture.active():
        return False
    try:
        over, rows, tabs = ols.over_phone_limit(xlsx_path)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ Order Log size check failed ({e}) — keeping the single file")
        return False
    print(f"  Order Log size: {rows} rows, {tabs} rep tabs"
          + (" — too big for the phone preview, switching to letter posts" if over else ""))
    return over


def can_post_index() -> bool:
    """Every office with a Slack channel gets the tap-your-name thread (Eve
    2026-11-12: Raf disliked Haytham's bare one-file log). Email offices have
    no channel, so they keep the single attached file."""
    from automations.shared import metrics_email_capture
    return not metrics_email_capture.active()


def _post_letter_threads(xlsx_path: Path, today, failures: "list[str]",
                         channel: str = "C068PH3RFSM", split: bool = True) -> bool:
    """Raf's #alphalete-sales: the Order Log as THREE channel posts (reps
    A-F / G-M / N-Z), each thread = one reply per rep (name + their one-tab
    file) and a tap-your-name index as the FIRST reply. Lands right under the
    Metrics thread, before the Country Trackers (Raf + Eve 2026-10-31: the
    one-file log cut off at J in Slack's phone preview, and scrolling 69 tabs
    to find yourself was "too much friction").

    The posts sit under the Metrics group, not in its thread, so the group's
    list drops its 📋 Order Log line and the thread gets no pointer reply
    (Megan 2027-01-02: "if the order log is posted below this group then the
    group shouldn't say it's in that thread"). Until then a pointer line kept
    the checklist row answered (Raf + Eve 2026-10-31).
    Mirrors (#alphalete-lvl1-chat) get the same posts.
    Returns False if the split itself failed -> caller posts the single file
    the old way, so the log never goes missing."""
    from automations.uploaded import order_log_split as ols
    from automations.shared.slack_metrics_post import (
        _client, mirror_channels, unlist_from_header)
    try:
        # One folder per channel: several offices can split on the same day.
        out_dir = REPO_ROOT / "output" / "order_log_split" / f"{today:%Y-%m-%d}" / channel
        # Small office: one post with every rep, same index (Eve 2026-11-12).
        parts = ols.split(xlsx_path, out_dir) if split else [(ols.WHOLE, xlsx_path)]
        if not parts:
            raise RuntimeError("split produced no files")
    except Exception as e:  # noqa: BLE001 — fall back to the one-file post
        print(f"  ⚠ Order Log letter split failed ({e}) — posting the single file")
        return False
    stamp = f"{today:%m-%d-%Y}"
    client = _client()
    landed = False
    for ch in [channel] + mirror_channels(channel):
        try:
            ols.post_threads(client, ch, parts, out_dir, stamp)
            print(f"  ✓ Slack: Order Log letter posts in {ch}")
            landed = landed or ch == channel
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Order Log letter posts failed in {ch}: {e}")
            failures.append(f"📋 Order Log letter posts in {ch} ({e})")
    if landed:
        # Only once it IS below the group: a failed post keeps its line, so the
        # list still shows what the office is owed.
        unlist_from_header("Order Log", today, channel_id=channel)
    return True


def _post_order_log(xlsx_path: Path, rep_png: "Optional[Path]", *,
                    is_empty: bool, owner_name: str, today,
                    post_to_slack: bool) -> "list[str]":
    """Post Order Log + Rep Activations into today's Metrics thread.

    Returns the list of Slack posts that FAILED (empty = everything landed).
    Each SlackPostError is still caught so one failed upload doesn't skip the
    rest, but it is now REPORTED: main() exits non-zero on a non-empty list.
    Before this the errors were only printed, so a Slack outage produced a
    clean exit 0 — the runner showed ✅, the manifest said succeeded, and the
    metric silently never appeared. [[feedback_flag_unfilled_cells]]

    - Empty/no-orders day: post a 'No data available' note in place of the empty
      .xlsx (mirrors Total Knocks) so the metric still appears in the thread.
    - Rep Activations image posts whenever it rendered (even on an empty day).
    - Owner/channel gate: skip ONLY when a non-default owner would post into the
      SHARED #alphalete-sales thread. A scoped channel override (e.g. Rashad ->
      #elevate-sales via METRICS_CHANNEL_ID) is an intentional per-owner report,
      so we DO post there. A deliberate skip is NOT a failure — returns [].
    - post_to_slack=False (dry-run): DESCRIBE the planned posts, post nothing.
    """
    failures: "list[str]" = []
    import os as _os
    DEFAULT_METRICS_CHANNEL = "C068PH3RFSM"   # #alphalete-sales
    metrics_channel = _os.environ.get("METRICS_CHANNEL_ID", DEFAULT_METRICS_CHANNEL)
    if owner_name != OWNER_NAME and metrics_channel == DEFAULT_METRICS_CHANNEL:
        print(f"  (Skipping Slack post — non-default owner {owner_name!r} into the "
              f"shared thread; that thread is {OWNER_NAME!r}-only.)")
        return failures
    dry = not post_to_slack
    from automations.shared.slack_metrics_post import (
        post_reply_with_file, post_reply_with_image, post_reply_text_only,
        SlackPostError,
    )
    # Order Log: a 'No data' note on an empty day, else the .xlsx.
    if is_empty:
        note = f"📋 Order Log — {today.strftime('%b')} {today.day} — No data available"
        if dry:
            print(f"  --dry-run — would post Order Log note: {note!r}")
        else:
            try:
                post_reply_text_only(note, react_emoji="clipboard")
                print("  ✓ Slack: posted Order Log 'No data' note")
            except SlackPostError as e:
                print(f"  ⚠ Slack post failed (Order Log note): {e}")
                failures.append(f"Order Log 'No data' note ({e})")
    elif metrics_channel == DEFAULT_METRICS_CHANNEL and dry:
        print("  --dry-run — would post Order Log as A-F / G-M / N-Z channel "
              "posts (one reply per rep + name index); its line leaves the Metrics list")
    elif metrics_channel == DEFAULT_METRICS_CHANNEL and \
            _post_letter_threads(xlsx_path, today, failures):
        pass   # Raf's channel: A-F / G-M / N-Z posts with a name index
    elif metrics_channel != DEFAULT_METRICS_CHANNEL and too_big_for_phone(xlsx_path) and             (dry or _post_letter_threads(xlsx_path, today, failures, metrics_channel)):
        if dry:
            print("  --dry-run — would post Order Log as letter posts in this office's channel")
    elif metrics_channel != DEFAULT_METRICS_CHANNEL and can_post_index() and \
            (dry or _post_letter_threads(xlsx_path, today, failures, metrics_channel,
                                         split=False)):
        if dry:
            print("  --dry-run — would post Order Log as one channel post "
                  "(one reply per rep + name index)")
    else:
        slack_filename = f"Order Log {today:%m-%d-%Y}.xlsx"
        if dry:
            print(f"  --dry-run — would post Order Log file: {slack_filename}")
        else:
            try:
                result = post_reply_with_file(
                    xlsx_path, comment=("📋 Order Log — Pending / Cancels"
                                        if owner_name in NO_PAY_REP_TAB_OWNERS
                                        else "📋 Order Log (*NEW* - Track your paycheck)"),
                    react_emoji="clipboard", file_name=slack_filename)
                print(f"  ✓ Slack: posted Order Log (file={result.get('file')})")
            except SlackPostError as e:
                print(f"  ⚠ Slack post failed: {e}")
                print("    .xlsx is in Downloads — drag it into Slack manually.")
                failures.append(f"📋 Order Log .xlsx ({e})")
    # Rep Activations image (rendered even on empty days).
    if rep_png is not None:
        if dry:
            print(f"  --dry-run — would post Rep Activations image: {rep_png.name}")
        else:
            try:
                post_reply_with_image(
                    rep_png, comment="🆕 Rep Activations — Last & This Week",
                    react_emoji="new",
                    file_name=f"Rep Activations {today:%m-%d-%Y}.png")
                print("  ✓ Slack: posted Rep Activations summary")
            except SlackPostError as e:
                print(f"  ⚠ Slack post failed (Rep Activations): {e}")
                failures.append(f"🆕 Rep Activations image ({e})")
    else:
        print("  (Rep Activations image not rendered — nothing to post.)")
    return failures


async def main(owner_name: str = OWNER_NAME, post_to_slack: bool = True,
               allow_form_login: bool = False) -> int:
    """Returns an exit code: 0 = everything posted, 1 = the Order Log posted
    but the Rep Activations companion was skipped by an error (see rep_error).
    Non-zero so the caller/manifest/summary email name the miss instead of
    reporting a clean run."""
    # Intermediate CSV goes to a tempdir that auto-cleans on exit.
    # Final .xlsx is the only artifact left on disk (in Downloads).
    xlsx_path: Optional[Path] = None
    # Companion Rep Activations summary PNG (built from the same crosstab).
    rep_png: Optional[Path] = None
    # Set only when the Rep Activations build/render RAISED (a real failure).
    # A legitimately empty day leaves this None and still exits 0.
    rep_error: Optional[str] = None
    # Whether the cleaned export is empty (no orders) — drives a 'No data'
    # note in place of an empty .xlsx. Defaults False (post the .xlsx).
    is_empty: bool = False
    with tempfile.TemporaryDirectory(prefix="order_log_") as tmp:
        tmp_dir = Path(tmp)

        # Default (unattended) path: pull the crosstab through the SHARED
        # Tableau storage_state session — no Cloudflare Turnstile, no www/V2
        # sidebar nav. Used for the default owner (Rafael) when not explicitly
        # forcing the legacy form-drive. The legacy filter path is kept as a
        # fallback: it runs when allow_form_login is set OR for a non-default
        # --owner (the shared crosstab view is Rafael-specific).
        if owner_name == OWNER_NAME and not allow_form_login:
            csv_path = tmp_dir / "order_log_crosstab.csv"
            print("-> Downloading 'A.Order Log' crosstab via shared path "
                  "(storage_state auth, no Turnstile)...")
            # sync_playwright can't run inside this asyncio loop — offload the
            # sync shared pull to a worker thread.
            await asyncio.to_thread(
                download_order_log_crosstab, csv_path,
                allow_form_login=False,
            )
        elif owner_name != OWNER_NAME:
            # Non-default owner (e.g. Rashad): pull the org-wide ALLREPS crosstab
            # via the shared storage_state session and filter to this owner
            # Python-side. Replaces the fragile manual-filter sidebar path, which
            # silently returned empty for non-Rafael owners (2026-07-01). Sync
            # pull → offload to a worker thread like the shared path above.
            csv_path = await asyncio.to_thread(
                _allreps_filtered_download, owner_name, tmp_dir)
            # BEHIND = HELD (Raf 2026-09-29): an Order Log two days short posts
            # a fraction of the office's rows as if it were the whole day. Judge
            # the raw org-wide export (cache or download) and hold with a notice
            # instead. Office-metrics runs only (order_log_hold.ENV).
            from automations.shared import order_log_hold as _olh
            _held = _olh.hold_if_stale(tmp_dir / "order_log_allreps.csv",
                                       "📋 Order Log / 🆕 Rep Activations",
                                       post=post_to_slack)
            if _held is not None:
                return _held
        else:
            # Default owner WITH allow_form_login: keep the legacy form-drive
            # fallback (interactive/debug — hits the Turnstile).
            csv_path = await _legacy_filter_download(
                owner_name, tmp_dir, allow_form_login)

        # Owner-namespaced disk filenames for a non-default owner so a
        # non-default run can't collide with (or EPERM against) the default
        # owner's locked same-day files on the mini. Slack display names stay
        # clean (set separately in _post_order_log).
        _suffix = _owner_file_suffix(owner_name)
        xlsx_path = csv_to_xlsx(csv_path, OUTPUT_DIR, name_suffix=_suffix,
                                owner=owner_name)
        print(f"\n✓ Saved to Downloads: {xlsx_path.name}")
        # Tableau fixed Package 12/14; if it blanks it again, memory fills
        # what it can and Eve hears about it (Eve 2026-12-16).
        if post_to_slack:
            from automations.uploaded import package_memory as _pm
            _pm.warn_if_tableau_blanks(owner_name, _LAST_PKG["filled"],
                                       _LAST_PKG["missing"],
                                       _LAST_PKG["internet"])

        # Rep Activations summary — two Sun-Sat tables (last week + running
        # week) of Posted / Pending / Total / Canceled per rep, built from the
        # SAME crosstab. Rendered to Downloads (so it survives tempdir cleanup)
        # and posted as a 2nd image below the Order Log .xlsx. Never let a
        # summary hiccup take down the Order Log itself.
        try:
            from automations.rep_activations.aggregate import build_week_tables
            from automations.rep_activations.render import render as render_rep_tables
            _cleaned = _load_and_clean(csv_path)
            is_empty = bool(_cleaned.empty)
            summary = build_week_tables(_cleaned, date.today())
            # Write the Rep Activations PNG to the repo's output/ dir, NOT
            # ~/Downloads. On the mini (launchd) Downloads is TCC-protected and a
            # stale same-day PNG there EPERMs the overwrite — silently dropping
            # the metric even WITH the owner suffix (recurred for trang
            # 2026-08-06: "[Errno 1] Operation not permitted"). output/ is always
            # process-writable and still survives tempdir cleanup for the upload.
            _rep_dir = REPO_ROOT / "output" / "rep_activations"
            _rep_dir.mkdir(parents=True, exist_ok=True)
            rep_png = render_rep_tables(
                summary,
                _rep_dir / f"Rep Activations {date.today():%m-%d-%Y}{_suffix}.png",
            )
            print(f"✓ Saved Rep Activations image: {rep_png}")
        except Exception as e:
            rep_png = None
            # Record it. The Order Log still posts (below) — a summary hiccup
            # must not take that down — but the run must NOT report clean, or
            # the miss is invisible: the caller marks the metric ok, the
            # manifest says succeeded, and it never reaches the summary email.
            # Megan 2026-07-16: Cody's Rep Activations silently vanished
            # (Downloads write EPERM) while the metric still reported ✅; she
            # only caught it by eye. An EXCEPTION here is a real failure — a
            # legitimately empty day raises nothing and still exits clean.
            rep_error = f"{type(e).__name__}: {e}"
            print(f"  ⚠ Rep Activations summary skipped: {e}")

    # Slack post happens AFTER the browser context is torn down so a failing
    # Slack call can never strand a logged-in patchright session. The
    # owner/channel gate, empty-day 'No data' note, Rep Activations image, and
    # dry-run describe all live in _post_order_log.
    if xlsx_path is None:
        return 1 if rep_error else 0
    slack_failures = _post_order_log(xlsx_path, rep_png, is_empty=is_empty,
                                     owner_name=owner_name, today=date.today(),
                                     post_to_slack=post_to_slack)

    # Anything that didn't make it into the thread is reported LOUDLY and exits
    # non-zero — the caller records the metric as missed, so it lands in the
    # manifest + the orchestrator's summary email (and the orange partial pill)
    # instead of vanishing behind a green ✅. Three ways to be incomplete:
    #   * a Slack upload failed        (slack_failures — was silently swallowed)
    #   * the Rep Activations image errored while rendering (rep_error)
    #   * the per-rep breakdown tabs failed to build        (_TAB_ERROR)
    misses = list(slack_failures)
    if rep_error:
        misses.append(f"🆕 Rep Activations not rendered: {rep_error}")
    if _TAB_ERROR:
        misses.append(f"per-rep breakdown tabs missing from the .xlsx: {_TAB_ERROR}")
    if misses:
        print(f"\n✗ INCOMPLETE — {len(misses)} problem(s) in this Order Log run:")
        for m in misses:
            print(f"    • {m}")
        print("=== done ===")
        return 1
    return 0


if __name__ == "__main__":
    # `--owner "Carlos Hidalgo"` lets the same script back a separate
    # 'Carlos Order Log' Hub card without duplicating the codebase.
    # Defaults to OWNER_NAME (Rafael Hidalgo) so the existing Raf card
    # keeps working with no args.
    import argparse
    import sys
    _ap = argparse.ArgumentParser(description="Download a filtered Order Log")
    _ap.add_argument("--owner", default=OWNER_NAME,
                     help=f"Tableau 'Owner Name' filter value (default: {OWNER_NAME!r})")
    _ap.add_argument("--no-slack", "--no-post", "--dry-run", dest="no_slack",
                     action="store_true",
                     help="Skip the Slack post (just save the .xlsx to "
                          "Downloads). Aliases: --no-post, --dry-run.")
    _ap.add_argument("--allow-form-login", action="store_true",
                     help="Enable the legacy ownerville form-drive (HEADED manual "
                          "run ONLY — you clear the Cloudflare check by hand).")
    _args = _ap.parse_args()
    # Propagate main()'s exit code so a skipped Rep Activations surfaces as a
    # failed/partial run to every caller (office runner, daily_metrics, Hub
    # card) rather than a silent green.
    sys.exit(asyncio.run(main(_args.owner, post_to_slack=not _args.no_slack,
                              allow_form_login=_args.allow_form_login)))