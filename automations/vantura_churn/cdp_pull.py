"""Real-Chrome-over-CDP Tableau downloader for vantura_churn.

WHY: the B2B ORDERLOG view is a dashboard whose Download→Crosstab dialog
returns "No sheets to select" under patchright's stealth Chromium (proven
~11 ways). A REAL Google Chrome renders Tableau normally, so the crosstab
dialog enumerates the worksheet and the existing downloader works. This
mirrors the technique the resume-pushing module uses, but is COMPLETELY
SEPARATE from it: its own module, its own profile dir, its own debug port,
its own process. It never imports, runs, or affects resume_pushing.

Isolation invariants (do not change to collide with resume_pushing):
  * profile dir  /tmp/vantura_cdp_profile   (resume uses /tmp/rp_cdp_profile)
  * debug port   9246                        (resume uses 9245)
  * pkill filter matches ONLY 'vantura_cdp_profile'
  * FRESH profile — we do NOT copy Carlos's everyday Chrome profile; auth is
    seeded via the shared ownerville storage_state + SSO (works in real
    Chrome), so nothing of Carlos's own Chrome is touched.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import time
from pathlib import Path

CDP_PROFILE = "/tmp/vantura_cdp_profile"
CDP_PORT = "9246"

import contextlib as _contextlib
import os as _os
import tempfile as _tempfile
try:
    import fcntl as _fcntl
except ImportError:                       # non-Unix (Windows) — no CDP here anyway
    _fcntl = None

# One real cross-process lock for EVERY user of debug port 9246 (vantura_churn +
# att_order_log churn/orderlog + the freshness selftest). Previously they were
# only staggered by not_before clocks, so a long-running pull could still overlap
# and one's _kill_ours() would murder the other's Chrome mid-pull. The lock
# serialises them for real; the OS releases it automatically on process exit
# (even a crash), so there is no stale-lock risk. (2026-07-28)
_CDP_LOCK_FILE = _os.path.join(_tempfile.gettempdir(), "alphalete-cdp-9246.lock")


@_contextlib.contextmanager
def _cdp_lock(label: str = "", timeout: int = 1800, log=print):
    """Hold the CDP-9246 lock for the duration of a pull. Blocks up to `timeout`
    seconds for another pull to finish; no-op where fcntl is unavailable."""
    if _fcntl is None:
        yield
        return
    f = open(_CDP_LOCK_FILE, "w")
    start = time.monotonic()
    announced = False
    while True:
        try:
            _fcntl.flock(f.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() - start > timeout:
                f.close()
                raise TimeoutError(
                    "CDP port 9246 lock held >%ds (%s) — another pull stuck?"
                    % (timeout, label))
            if not announced:
                try:
                    log("[cdp-lock] port 9246 busy — waiting for the other CDP "
                        "pull to finish first…")
                except Exception:
                    pass
                announced = True
            time.sleep(3)
    try:
        yield
    finally:
        try:
            _fcntl.flock(f.fileno(), _fcntl.LOCK_UN)
        except Exception:
            pass
        f.close()
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _kill_ours() -> None:
    subprocess.run(["pkill", "-f", "vantura_cdp_profile"], capture_output=True)
    time.sleep(2)


def _copy_default_profile() -> str:
    """Copy Carlos's REAL everyday Chrome Default profile — which is logged
    into Tableau AS HIM (the identity that actually sees the Order Log rows,
    unlike the ownerville-SSO service identity) — to our own NON-default dir
    so Chrome honours the debug port (Chrome 136+ blocks it on the true
    default dir). READ-ONLY on the source: nothing of Carlos's own Chrome is
    modified. Separate dest dir from resume_pushing's, so the two never
    collide. Skips cache dirs for speed."""
    import os
    home = os.path.expanduser("~")
    src = f"{home}/Library/Application Support/Google/Chrome"
    dst = CDP_PROFILE
    _kill_ours()
    subprocess.run(["rm", "-rf", dst], capture_output=True)
    os.makedirs(f"{dst}/Default", exist_ok=True)
    subprocess.run(["rsync", "-a", f"{src}/Local State",
                    f"{dst}/Local State"], capture_output=True)
    subprocess.run(
        ["rsync", "-a",
         "--exclude", "Cache", "--exclude", "Code Cache", "--exclude", "GPUCache",
         "--exclude", "DawnCache", "--exclude", "GraphiteDawnCache",
         "--exclude", "Application Cache",
         "--exclude", "Service Worker/CacheStorage",
         f"{src}/Default/", f"{dst}/Default/"],
        capture_output=True)
    return dst


def _launch(url: str = "about:blank"):
    """Launch the REAL Google Chrome on a fresh dedicated profile with the
    debug port. Returns the Popen."""
    launch = [
        CHROME, f"--user-data-dir={CDP_PROFILE}",
        f"--remote-debugging-port={CDP_PORT}",
        # Profile is CLONED from real Chrome (may carry a sync-enabled Google
        # account); --disable-sync stops it reconnecting sync and broadcasting
        # bot tabs to someone's other devices (laptop leak, 2026-08-03).
        "--no-first-run", "--no-default-browser-check", "--disable-sync",
        "--restore-last-session=false", "--disable-session-crashed-bubble",
        "--disable-infobars", "--window-size=1600,1000", url,
    ]
    return subprocess.Popen(launch, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def _upload_png(png_bytes: bytes, tab="Vantura Shot") -> None:
    """base64-chunk a PNG into a sheet tab for remote viewing (decode locally
    with the mini's creds)."""
    import base64
    from automations.recruiting_report import fill as _fill
    b64 = base64.b64encode(png_bytes).decode()
    chunks = [b64[i:i + 45000] for i in range(0, len(b64), 45000)]
    sh = _fill._client().open_by_key(
        "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
    try:
        t = sh.worksheet(tab)
    except Exception:
        t = sh.add_worksheet(title=tab, rows=100, cols=1)
    t.clear()
    t.update([[c] for c in chunks], "A1")


def _select_worksheet(page, log) -> bool:
    """Give a dashboard worksheet focus so Download→Crosstab can enumerate it.
    CDP mouse clicks are TRUSTED events (unlike patchright's synthetic ones
    Tableau ignored), so clicking a data mark actually selects the sheet.
    Returns True once the Download→Data item enables (the focus signal)."""
    viz = page.frame_locator('iframe[title="Data Visualization"]')
    ifr = page.locator('iframe[title="Data Visualization"]').bounding_box()
    if not ifr:
        log("[select] no viz iframe"); return False

    def _data_enabled():
        try:
            page.keyboard.press("Escape"); page.wait_for_timeout(500)
            viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-'
                        'download"]').click(); page.wait_for_timeout(1000)
            di = viz.locator('[data-tb-test-id="download-flyout-'
                             'download-data-MenuItem"]')
            en = di.count() and di.get_attribute("aria-disabled") == "false"
            page.keyboard.press("Escape"); page.wait_for_timeout(300)
            return en
        except Exception:
            return False

    # Walk a grid of points across the viz body; trusted-click each until a
    # worksheet takes focus (Data enables).
    zone = viz.locator('.tabZone-viz').first
    zb = None
    try:
        zb = zone.bounding_box()
    except Exception:
        pass
    box = zb or {"x": 8, "y": 250, "width": ifr["width"] - 16,
                 "height": ifr["height"] - 260}
    for fy in (0.15, 0.35, 0.55, 0.75):
        for fx in (0.15, 0.45, 0.75):
            x = ifr["x"] + box["x"] + box["width"] * fx
            y = ifr["y"] + box["y"] + box["height"] * fy
            page.mouse.click(x, y)
            page.wait_for_timeout(500)
        if _data_enabled():
            log(f"[select] worksheet focused (row fy={fy})")
            return True
    log("[select] no worksheet took focus")
    return False


def _probe_exports(page, today, log) -> None:
    """Validate the direct-export path end-to-end (proven 2026-07-18: the
    plain dashboard .csv export returns 200 + 9.6MB with session cookies —
    only the date-window variant timed out at 90s, so this run gives it
    300s). Parses the CSV and checks the full compute contract: every
    compute.COLS caption present, row count, order-date span, Carlos rows.
    A PASS here means pull.py can swap to this and drop the UI dance."""
    import csv
    import io
    from automations.vantura_churn import compute
    host = "https://us-east-1.online.tableau.com"
    start = today - dt.timedelta(days=60)
    url = (f"{host}/t/sci/views/ATTTRACKER-B2B/ORDERLOG.csv?:refresh=yes"
           f"&Start%20Date={start.isoformat()}&End%20Date={today.isoformat()}")
    try:
        r = page.context.request.get(url, timeout=300_000)
        body = r.body() or b""
        log(f"[export dash+dates] status={r.status} bytes={len(body)}")
        if r.status != 200 or len(body) < 1000:
            log(f"[export] head={body[:180].decode('utf-8','replace')!r}")
            return
        rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig",
                                                       "replace"))))
        hdr = [h.strip() for h in rows[0]]
        log(f"[export] {len(rows)-1} data rows, {len(hdr)} columns")
        missing = [c for c in compute.COLS.values() if c not in hdr]
        log(f"[export] missing captions: {missing or 'NONE — contract OK'}")
        if missing:
            log(f"[export] header={hdr}")
            return
        oi = hdr.index(compute.COLS["owner"])
        odi = hdr.index(compute.COLS["order_date"])
        carlos = 0
        odates = []
        for row in rows[1:]:
            if len(row) <= max(oi, odi):
                continue
            if row[oi].strip().upper().startswith("CARLOS HIDALGO"):
                carlos += 1
            d = compute._parse_date(row[odi])
            if d:
                odates.append(d)
        log(f"[export] CARLOS rows {carlos}; order-date range "
            f"{min(odates) if odates else '?'} .. "
            f"{max(odates) if odates else '?'}")
        # v2 found EXACTLY 4x the crosstab's rows (232,224 vs 58,056) — some
        # column quadruplicates each logical line. Group by the COLS
        # projection and show which of the 47 columns actually varies inside
        # one duplicated group, so the swap dedups on evidence, not a guess.
        proj = [hdr.index(c) for c in compute.COLS.values()]
        groups = {}
        for row in rows[1:]:
            if len(row) < len(hdr):
                row = row + [""] * (len(hdr) - len(row))
            groups.setdefault(tuple(row[i] for i in proj), []).append(row)
        sizes = {}
        for g in groups.values():
            sizes[len(g)] = sizes.get(len(g), 0) + 1
        log(f"[dedup] group sizes histogram: {sorted(sizes.items())[:8]}")
        sample = next((g for g in groups.values() if len(g) == 4), None)
        if sample:
            for ci, cap in enumerate(hdr):
                vals = [r[ci] for r in sample]
                if len(set(vals)) > 1:
                    log(f"[dedup] varies: {cap!r} -> "
                        f"{[v[:40] for v in vals]}")
        else:
            log("[dedup] no 4-row group found (sizes above)")
    except Exception as ex:  # noqa: BLE001
        log(f"[export dash+dates] ERR {str(ex)[:150]}")


def _probe_custom_views(page, viz, log) -> None:
    """Open the toolbar's 'View: …' flyout and record the saved custom views.
    CHURNRATES already downloads via a custom-view URL, and the bare ORDERLOG
    Original view renders empty (several quick filters sit at '(None)'), so
    the daily manual flow very likely lives in a custom view whose URL slug
    this reveals. Text via the flyout DOM; screenshot as backup."""
    try:
        btn = viz.locator('[data-tb-test-id*="custom-view"], '
                          'button:has-text("View:")').first
        btn.click()
        page.wait_for_timeout(2500)
        texts = []
        for sel in ('[data-tb-test-id*="custom-view"]', '[role="dialog"]',
                    '[class*="flyout"]', '[class*="CustomView"]'):
            try:
                for el in viz.locator(sel).all()[:6]:
                    t = (el.inner_text(timeout=3000) or "").strip()
                    if t and t not in texts:
                        texts.append(t)
            except Exception:
                continue
        if texts:
            for t in texts:
                for ln in t.splitlines()[:25]:
                    if ln.strip():
                        log(f"[views] {ln.strip()[:120]}")
        else:
            log("[views] flyout text not found via DOM (see screenshot)")
        try:
            _upload_png(page.screenshot(full_page=False), tab="Vantura Shot")
            log("[views] flyout screenshot -> 'Vantura Shot'")
        except Exception:
            pass
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception as ex:  # noqa: BLE001
        log(f"[views] ERR {str(ex)[:120]}")


def probe(url, sheet, out, today, log=print) -> dict:
    """Diagnostics: load the BARE ORDER LOG, then (1) list its saved custom
    views, (2) try direct authenticated .csv exports (dashboard / sheet /
    known-good custom-view control), (3) attempt the default crosstab
    download. Findings → 'Vantura Diag' + 'Vantura Shot'."""
    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    from automations.vantura_churn import compute
    _kill_ours()
    proc = _launch()
    log(f"[cdp] real Chrome pid={proc.pid}; waiting 20s")
    time.sleep(20)
    info = {}
    bare = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
            "ATTTRACKER-B2B/ORDERLOG?:iid=1")
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            tp._ensure_tableau_authenticated(page, verbose=False,
                                             allow_form_login=True)
            page.goto(bare, wait_until="domcontentloaded")
            viz = page.frame_locator('iframe[title="Data Visualization"]')
            try:
                viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-'
                            'download"]').wait_for(state="visible", timeout=150_000)
            except Exception:
                pass
            page.wait_for_timeout(15_000)
            _probe_exports(page, today, log)
            _probe_custom_views(page, viz, log)
            dst = Path("/tmp/vantura_default.csv")
            try:
                drive_crosstab_dialog(page, bare, sheet, dst, verbose=False,
                                      skip_nav=True)
                log(f"downloaded default {dst.stat().st_size} bytes")
                grid = compute._load_grid(dst)
                hdr = [str(h or "").strip() for h in grid[0]]
                oi = hdr.index(compute.COLS["owner"]) if compute.COLS["owner"] in hdr else 0
                odi = hdr.index(compute.COLS["order_date"]) if compute.COLS["order_date"] in hdr else -1
                carlos = 0; odates = []
                for r in grid[1:]:
                    if len(r) <= oi: continue
                    if str(r[oi] or "").split(chr(10))[0].strip().upper().startswith("CARLOS HIDALGO"):
                        carlos += 1
                    if odi >= 0 and odi < len(r):
                        d = compute._parse_date(r[odi])
                        if d: odates.append(d)
                log(f"[default] total rows {len(grid)-1}  CARLOS {carlos}")
                if odates:
                    log(f"[default] order-date range {min(odates)} .. {max(odates)}")
            except Exception as ex:
                log(f"[default] download err {str(ex)[:100]}")
    except Exception as ex:
        import traceback
        log("ERR " + str(ex)[:120])
        for x in traceback.format_exc().splitlines()[-6:]:
            log(x[:150])
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        _kill_ours()
    return info


def _select_owner(page, owner_name, log):
    """Filter the Order Log to ONE owner via the Owner & Office quick-filter,
    then Apply — the field can DISPLAY an owner while no checkbox is actually
    ticked (so the filter is empty and the grid stays blank). Open the panel,
    tick the owner, click Apply. Keeping it to one owner also keeps the result
    small enough for the worksheet to render."""
    viz = page.frame_locator('iframe[title="Data Visualization"]')
    vp = page.evaluate("() => ({w:window.innerWidth,h:window.innerHeight})")
    W, H = vp["w"], vp["h"]
    # open the Owner & Office dropdown (caret in the 2nd filter row)
    page.mouse.click(W * 0.155, H * 0.327)
    page.wait_for_timeout(2500)
    # the rows are canvas — can't click by text. Use the panel's SEARCH box to
    # filter to just this owner, then click "(All)" (selects the filtered set =
    # the one owner), which is position-stable regardless of list order.
    page.mouse.click(W * 0.225, H * 0.356)          # search box
    page.wait_for_timeout(700)
    page.keyboard.type(owner_name, delay=40)
    page.wait_for_timeout(2500)
    page.mouse.click(W * 0.0987, H * 0.386)         # "(All)" checkbox (filtered)
    page.wait_for_timeout(1500)
    log(f"[owner] searched+selected {owner_name}")
    # click Apply (right button at the panel bottom)
    page.mouse.click(W * 0.29, H * 0.975)
    log("[owner] apply clicked; waiting for query")
    # If auto-updates got paused (observed 'Resume' in the toolbar), the
    # filter changes are queued but never rendered — resume + refresh so the
    # query actually runs.
    try:
        pb = viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-'
                         'pause-updates"]')
        lbl = pb.get_attribute("aria-label") or ""
        log(f"[owner] pause-btn label={lbl!r}")
        if "Resume" in lbl:
            pb.click()
            log("[owner] clicked Resume (auto-updates were paused)")
            page.wait_for_timeout(6000)
    except Exception as ex:
        log(f"[owner] resume err {str(ex)[:50]}")
    try:
        viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-'
                    'refresh"]').first.click()
    except Exception:
        pass
    _wait_query(page, viz, log)


def _wait_query(page, viz, log):
    """Wait for the 'Working on it / Computing models' overlay to APPEAR and
    then CLEAR — polling for absence alone races the query start (the loop can
    exit before the overlay even shows)."""
    msgs = ("Working on it", "Computing models", "Processing request",
            "Preparing result")
    appeared = False
    for _ in range(70):
        page.wait_for_timeout(3000)
        try:
            body = viz.locator("body").inner_text(timeout=8000)
        except Exception:
            continue
        busy = any(m in body for m in msgs)
        if busy:
            appeared = True
        elif appeared:
            log("[query] overlay cleared")
            break
    page.wait_for_timeout(8_000)


def _prime_orderlog(page, url, today, log):
    """The B2B ORDER LOG dashboard loads with an EMPTY worksheet until its date
    parameters actually CHANGE and re-query — so the crosstab dialog has no
    sheet to export. The URL pre-fills the date fields with the target values,
    so re-typing the SAME value is a no-op that never fires the query. Force a
    real change: type a throwaway date, Enter, then the correct date, Enter —
    for BOTH fields. That runs the 60-day query and populates the worksheet."""
    import datetime as _dt
    page.goto(url, wait_until="domcontentloaded")
    viz = page.frame_locator('iframe[title="Data Visualization"]')
    try:
        viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-'
                    'download"]').wait_for(state="visible", timeout=150_000)
    except Exception:
        pass
    page.wait_for_timeout(18_000)
    start = today - _dt.timedelta(days=60)
    start_s = f"{start.month}/{start.day}/{start.year}"
    end_s = f"{today.month}/{today.day}/{today.year}"
    vp = page.evaluate("() => ({w:window.innerWidth,h:window.innerHeight})")
    W, H = vp["w"], vp["h"]

    def _set_date(fx, val):
        # Escape first to kill any open calendar popup that would swallow the
        # click; then select-all + retype + Enter; Escape again to close the
        # calendar the edit re-opens.
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        page.mouse.click(W * fx, H * 0.255, click_count=3)
        page.wait_for_timeout(500)
        page.keyboard.press("Backspace")
        page.keyboard.type(val, delay=45)
        page.keyboard.press("Enter")
        page.wait_for_timeout(2000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)

    # Two rules make the edits stick: (1) ALTERNATE fields — two consecutive
    # writes to the SAME field leave the 2nd rejected, so never edit the same
    # field twice in a row; (2) keep start <= end at EVERY step — an inverted
    # range is rejected. Each field is bumped to a throwaway (real change) then
    # to its target, ending at exactly the 60-day window (small → renders).
    later = today + _dt.timedelta(days=31)
    earlier = start - _dt.timedelta(days=31)
    later_s = f"{later.month}/{later.day}/{later.year}"
    earlier_s = f"{earlier.month}/{earlier.day}/{earlier.year}"
    for fx, val in [(0.213, later_s),    # End → later  (start < later)
                    (0.13, earlier_s),   # Start → earlier (earlier < later)
                    (0.213, end_s),      # End → target (earlier < end)
                    (0.13, start_s)]:    # Start → target (start < end)
        try:
            _set_date(fx, val)
        except Exception as ex:
            log(f"[prime] date err {str(ex)[:50]}")
    # The date edits fire the query — WAIT for the "Working on it / Computing
    # models" overlay to clear before the worksheet is exportable. Poll up to
    # ~150s.
    for _ in range(50):
        page.wait_for_timeout(3000)
        try:
            body = viz.locator("body").inner_text(timeout=8000)
        except Exception:
            continue
        if not any(m in body for m in ("Working on it", "Computing models",
                                       "Processing request", "Preparing result")):
            break
    page.wait_for_timeout(4_000)


def _download_orderlog_direct(page, today, out, log) -> bool:
    """ORDER LOG via the direct authenticated export URL — no rendering, no
    crosstab dialog, no date-widget UI. Proven 2026-07-18 (probe v2/v3):
    GET .csv?:refresh=yes&Start%20Date=…&End%20Date=… returns the full
    60-day window with every compute.COLS caption; the export un-pivots
    measures ('Measure Names'), so keeping ONE measure yields exactly one
    row per crosstab line (232,224/4 = 58,056, matched to the row).
    Returns True when a validated CSV landed at `out`; False → caller falls
    back to the legacy render-and-dialog path."""
    import csv
    import io
    from automations.vantura_churn import compute
    host = "https://us-east-1.online.tableau.com"
    start = today - dt.timedelta(days=60)
    url = (f"{host}/t/sci/views/ATTTRACKER-B2B/ORDERLOG.csv?:refresh=yes"
           f"&Start%20Date={start.isoformat()}&End%20Date={today.isoformat()}")
    try:
        r = page.context.request.get(url, timeout=300_000)
        body = r.body() or b""
        # SCI's 12/1/26 Order Log layout -> old column names too (no-op otherwise).
        from automations.shared import order_log_columns as _olc
        body = _olc.translate_bytes(body)[0]
        if r.status != 200 or len(body) < 100_000:
            log(f"[direct] status={r.status} bytes={len(body)} — fallback")
            return False
        rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig",
                                                       "replace"))))
        hdr = [h.strip() for h in rows[0]]
        missing = [c for c in compute.COLS.values() if c not in hdr]
        if missing:
            log(f"[direct] missing captions {missing} — fallback")
            return False
        if "Measure Names" in hdr:
            mi = hdr.index("Measure Names")
            data = [r for r in rows[1:] if len(r) > mi
                    and r[mi] == "Unit Count"]
            if not data:  # measure renamed upstream — keep the first one seen
                first = next((r[mi] for r in rows[1:] if len(r) > mi), None)
                data = [r for r in rows[1:] if len(r) > mi and r[mi] == first]
                log(f"[direct] 'Unit Count' gone; deduped on {first!r}")
            rows = rows[0:1] + data
        odi = hdr.index(compute.COLS["order_date"])
        odates = [d for r in rows[1:] if len(r) > odi
                  for d in [compute._parse_date(r[odi])] if d]
        if (len(rows) - 1 < 1000 or not odates
                or max(odates) < today - dt.timedelta(days=3)
                or min(odates) > start + dt.timedelta(days=5)):
            log(f"[direct] validation failed: rows={len(rows)-1} span="
                f"{min(odates) if odates else '?'}.."
                f"{max(odates) if odates else '?'} — fallback")
            return False
        out = Path(out)
        # TAB-delimited on purpose: compute._load_grid's CSV branch parses
        # with delimiter="\t" only (the dialog's native format) — a comma
        # CSV collapses to one column and every caption goes "missing".
        with open(out, "w", newline="", encoding="utf-8") as f:
            csv.writer(f, delimiter="\t").writerows(rows)
        log(f"[direct] saved {len(rows)-1} rows → {out} "
            f"({out.stat().st_size:,} bytes)")
        return True
    except Exception as ex:  # noqa: BLE001 — any failure just falls back
        log(f"[direct] ERR {str(ex)[:120]} — fallback")
        return False


def _note_failure(failures, out, sheet, ex, log) -> None:
    """Record + explain an OPTIONAL download that didn't come through.

    The "Couldn't find the '<sheet>' sheet in the Crosstab dialog" wording is
    the signature of a BROKEN SAVED VIEW, not a renamed worksheet: Tableau
    silently falls back to the default dashboard, whose thumbnail list is the
    one the error prints. Say so here so the log names the human fix (re-create
    the custom view) instead of sending the next reader to the sheet-name
    constant. Same failure mode as the 2026-06-05 Wayne/Starr/Aron sweep.
    """
    msg = f"{type(ex).__name__}: {str(ex)[:200]}"
    if failures is not None:
        failures[str(out)] = msg
    log(f"[cdp] ⚠ optional view SKIPPED ({out.name}): {msg}")
    if "Crosstab dialog" in str(ex):
        log(f"[cdp]   ↳ '{sheet}' is missing from that view's crosstab list — "
            "usually the saved/custom view broke (a workbook republish kills "
            "them) and Tableau fell back to the default dashboard. Fix = "
            "re-create the saved view in Tableau, then update its GUID URL.")


def download_views(specs, today=None, verbose=True, log=print,
                   csv_fetches=None, failures=None):
    """Download each (view_url, crosstab_sheet, out_path) via one real-Chrome
    CDP session. Auth seeded once (ownerville storage_state → Tableau SSO).
    ORDER LOG views are primed first (see _prime_orderlog) so their worksheet
    has data before the crosstab export. Returns {out_path: Path}.

    OPTIONAL SPECS (2026-08-19). A spec may carry a 4th element
    `optional=True` (csv_fetches: a 3rd), meaning "this one costs CELLS, not
    the report". Those failures are logged, recorded in `failures`
    ({str(out_path): reason}) and skipped instead of raising, so one dead view
    can't take the whole run down with it. Why: Atef's ACTIVATIONRATES saved
    view stopped exposing the 'Activation Office' worksheet, and because every
    download shared one exception path, Carlos's and Jamis's churn — already
    downloaded and correct — never got written either. A required spec
    (Order Log, Churn Rates) still raises: that IS the report."""
    import datetime as _dt
    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.shared.tableau_patchright import download_crosstab_patchright
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog

    if today is None:
        today = _dt.date.today()
    # Mirror every log line to the 'Vantura Diag' tab so failures are visible
    # remotely (the mini-control Result cell truncates hard).
    _buf = []
    _orig_log = log

    def dlog(msg):
        _orig_log(msg)
        _buf.append(str(msg))
    log = dlog

    _kill_ours()
    proc = _launch()
    log(f"[cdp] launched real Chrome pid={proc.pid}; waiting 20s")
    time.sleep(20)
    results = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            # NB: do NOT set Browser.setDownloadBehavior — it makes Chrome save
            # the file directly and bypasses Playwright's expect_download, which
            # drive_crosstab_dialog uses to capture + save_as (→ 0-byte files).

            log("[cdp] authenticating (ownerville storage_state → Tableau SSO)…")
            tp._ensure_tableau_authenticated(page, verbose=verbose,
                                             allow_form_login=True)
            log("[cdp] auth OK; starting downloads")

            for spec in specs:
                url, sheet, out = spec[0], spec[1], spec[2]
                optional = bool(spec[3]) if len(spec) > 3 else False
                out = Path(out)
                try:
                    if "ATTTRACKER-B2B/ORDERLOG" in url:
                        # FIRST: the direct authenticated export (no rendering —
                        # see _download_orderlog_direct). Only when that fails,
                        # fall back to priming the worksheet + crosstab dialog,
                        # which depends on fragile remembered view state (it
                        # rendered EMPTY on 7/15, 7 days on 7/18).
                        if _download_orderlog_direct(page, today, out, log):
                            results[str(out)] = out
                            continue
                        last = None
                        for attempt in (1, 2):
                            log(f"[cdp] priming ORDER LOG {out.name} "
                                f"(try {attempt})…")
                            _prime_orderlog(page, url, today, log)
                            try:
                                drive_crosstab_dialog(page, url, sheet, out,
                                                      verbose=verbose,
                                                      skip_nav=True)
                                last = None
                                break
                            except Exception as ex:
                                last = ex
                                log(f"[cdp] export retry: {str(ex)[:90]}")
                        if last is not None:
                            raise last
                    else:
                        download_crosstab_patchright(url, sheet, out, page=page,
                                                     verbose=verbose)
                except Exception as ex:
                    if not optional:
                        raise
                    _note_failure(failures, out, sheet, ex, log)
                    continue
                results[str(out)] = out
                log(f"[cdp] saved {sheet} → {out} "
                    f"({out.stat().st_size:,} bytes)")

            # Direct authenticated .csv fetches in the SAME session — used for
            # the activation-rates office totals, whose numbers only exist on
            # the dashboard export (the worksheet download gives per-rep).
            for fetch in (csv_fetches or []):
                url, out = fetch[0], fetch[1]
                optional = bool(fetch[2]) if len(fetch) > 2 else False
                out = Path(out)
                try:
                    r = page.context.request.get(url, timeout=300_000)
                    body = r.body() or b""
                    if r.status != 200 or len(body) < 200:
                        raise RuntimeError(
                            f"csv fetch {url[:80]} → status {r.status}, "
                            f"{len(body)} bytes")
                    out.parent.mkdir(parents=True, exist_ok=True)
                    # SCI's 12/1/26 Order Log layout -> old names too (no-op otherwise).
                    from automations.shared import order_log_columns as _olc
                    out.write_bytes(_olc.translate_bytes(body)[0])
                except Exception as ex:
                    if not optional:
                        raise
                    _note_failure(failures, out, "csv", ex, log)
                    continue
                results[str(out)] = out
                log(f"[cdp] saved csv → {out} ({len(body):,} bytes)")
    except Exception:
        import traceback
        _buf.append("TRACEBACK:")
        _buf.extend(traceback.format_exc().splitlines()[-14:])
        raise
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        _kill_ours()
        try:
            _upload_lines(_buf, tab="Vantura Diag")
        except Exception:
            pass
    return results


def probe_activation_rates(log=print, view_url: str = None) -> dict:
    """Run activation_rates.probe() inside a real-Chrome session (Carlos's
    Tableau identity — the ownerville service identity can't see his rows).
    Findings → the 'Vantura Diag' tab, same channel as the Order Log probe.

    LUCY 2 ONLY: on any other machine _copy_default_profile picks up the
    WRONG Chrome profile and the export comes back as somebody else's data.
    """
    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import activation_rates

    buf: list[str] = []

    def rec(msg):
        log(msg)
        buf.append(str(msg))

    rec(f"activation-rates probe @ "
        f"{dt.datetime.now().isoformat(timespec='seconds')}")
    _kill_ours()
    proc = _launch()
    rec(f"[cdp] real Chrome pid={proc.pid}; waiting 20s")
    time.sleep(20)
    info = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            tp._ensure_tableau_authenticated(page, verbose=False,
                                             allow_form_login=True)
            rec("[cdp] auth OK")
            # Load the view once so the custom view is materialised before we
            # ask for its .csv (the export of a never-rendered custom view can
            # come back as the Original).
            url = view_url or activation_rates.VIEW_URL
            rec(f"[cdp] view: {url}")
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(20_000)
            # Worksheet-level probe first: it is the one that reveals whether
            # this view breaks out by Rep (the .csv dashboard export flattens
            # to Owner & Office only).
            info = {"sheets": activation_rates.probe_view(page, url, log=rec)}
            info["dashboard_csv"] = activation_rates.probe(page, log=rec)
    except Exception:  # noqa: BLE001
        import traceback
        buf.append("TRACEBACK:")
        for ln in traceback.format_exc().splitlines()[-12:]:
            rec(ln[:200])
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        _kill_ours()
        try:
            _upload_lines(buf, tab="Vantura Diag")
        except Exception as e:  # noqa: BLE001
            log(f"diag upload failed: {e}")
    return info


def _upload_lines(lines, tab="Vantura Diag"):
    from automations.recruiting_report import fill as _fill
    sh = _fill._client().open_by_key(
        "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
    try:
        t = sh.worksheet(tab)
    except Exception:
        t = sh.add_worksheet(title=tab, rows=400, cols=1)
    t.clear()
    t.update([[x[:900]] for x in (lines[-380:] or ["(empty)"])], "A1")
