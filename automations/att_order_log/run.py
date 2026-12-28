"""ATT B2B Order Log (Carlos) -> the 'Lucy At&t Order Log' tab.

Carlos's ATT counterpart to the BOX Order Log he already reads each morning
(requested 2026-07-19 via Loom + Slack). Pulls the ATTTRACKER-B2B ORDERLOG
crosstab, un-pivots the per-measure row fan-out into one row per real sale,
and writes a rep/period-filtered, status-coloured log into the Vantura Master
Sales Board.

DRY-RUN BY DEFAULT — pulls and reports, writes nothing. Add --sheet to write.

    python -m automations.att_order_log.run                 # pull + report only
    python -m automations.att_order_log.run --sheet         # write the tabs
    python -m automations.att_order_log.run --from-file X   # offline, no Tableau

RUNS ON LUCY 2. The pull rides Carlos's real-Chrome Tableau identity; on Lucy 1
the export is a different slice.

WHY THE PULL IS THE DIRECT .csv AND NOT cdp_pull.probe(): that helper ignores
its url/out arguments entirely (it hardcodes the bare ORDERLOG view and writes
/tmp/vantura_default.csv), which cost a run on 2026-07-19. The direct
authenticated .csv is the path that works: status=200, 47 columns, every
compute.COLS caption present.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import traceback
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 — py3.9 / non-tty
    pass

WINDOW_DAYS = 31          # Carlos 2026-07-22: "just show the last 31 days of
                          # sales" (by sale date). Was 60; churn keeps its own
                          # 60-day window in vantura_churn — this scopes ONLY the
                          # order-log pull (standalone + the b2b_metrics item).
OWNER_PREFIX = "CARLOS HIDALGO"

REPO_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = REPO_ROOT / "output" / "att_order_log"


def _csv_url(today: dt.date) -> str:
    start = today - dt.timedelta(days=WINDOW_DAYS)
    return ("https://us-east-1.online.tableau.com"
            "/t/sci/views/ATTTRACKER-B2B/ORDERLOG.csv?:refresh=yes"
            "&Start%20Date={}&End%20Date={}").format(
                start.isoformat(), today.isoformat())


# The ORDERLOG export is ~120MB and times out often enough that ONE attempt is a
# coin flip: 2026-08-13, 2026-08-14 and 2026-08-17 each lost exactly one B2B
# Metrics section for Carlos to it. The retry is INSIDE the authed session (no
# Chrome relaunch, no re-auth), so a second try costs only the download.
#
# WHY IT SHOWED UP AS A ONE-SECTION DROP (Eve 2026-08-17): b2b_metrics captures
# #8 Order Log and #9 Activation Report Overview from the SAME pull, and
# b2b_metrics.capture._order_lines caches only on SUCCESS. So a timeout killed #8
# and then #9's call re-pulled and succeeded — the thread looked 8-of-9 complete
# with no obvious reason. One retry here fixes both sections at once.
_CSV_ATTEMPTS = 3
_CSV_RETRY_WAIT = 20      # seconds between attempts
# Hard ceiling on the whole fetch: we hold the CDP port lock the entire time
# (cdp_pull.CDP_PORT is shared with every other Tableau report), and 3 × the 300s
# request timeout would sit on it for 15 minutes and starve the morning batch. So
# stop starting NEW attempts once we're past the budget.
_CSV_TIME_BUDGET = 480


def _fetch_csv(page, url: str, log=print) -> bytes:
    """The ORDERLOG export as comma-CSV bytes, in the direct-.csv shape.

    Since 2026-11-25 the bare ATTTRACKER-B2B/ORDERLOG.csv returns a different
    worksheet (see CROSSTAB_SHEET below), so a bare-ORDERLOG url is served from
    Download -> Crosstab instead and converted back to the shape every caller
    already parses (captainship_boards, b2b_captainship_activations, pull_b2b +
    its backfills, carlos_captainship_bonus). Any other url: unchanged GET."""
    if _is_bare_orderlog_csv(url):
        return _orderlog_csv_via_crosstab(page, url, log=log)
    # SCI's 12/1/26 Order Log layout -> old column names too (no-op otherwise;
    # the crosstab branch above already got it inside drive_crosstab_dialog).
    from automations.shared import order_log_columns
    body, added = order_log_columns.translate_bytes(_fetch_direct_csv(page, url, log=log))
    if added:
        log("  [csv] SCI 12/1 order-log layout -> added {}".format(", ".join(added)))
    return body


def _fetch_direct_csv(page, url: str, log=print) -> bytes:
    """GET the ORDERLOG export, retried in the SAME authed session.

    Raises the last error when every attempt failed, so the caller's behaviour on
    a genuine outage is unchanged — this only rescues a transient timeout.

    One exception to "the last error": if any attempt got Tableau's empty answer
    (200, tiny body), THAT is raised. On 2026-10-12 a Monday today-only window
    came back 200/1 byte twice, then a one-off 500 on the third try; raising the
    500 hid "no rows yet" from the callers' status=200 guards (pull_b2b,
    captainship_boards), and the SCI pass dropped every b2b value — closed week
    included. A 500 after Tableau already said "empty" is noise, not an outage."""
    import time

    started = time.time()
    last = None
    empty = None
    for attempt in range(1, _CSV_ATTEMPTS + 1):
        try:
            r = page.context.request.get(url, timeout=300_000)
            body = r.body() or b""
            log("  [csv] attempt {}/{}: status={} bytes={:,}".format(
                attempt, _CSV_ATTEMPTS, r.status, len(body)))
            if r.status == 200 and len(body) >= 1000:
                return body
            last = RuntimeError(
                "order-log export failed: status={} bytes={}".format(
                    r.status, len(body)))
            if r.status == 200:
                empty = last
        except Exception as e:  # noqa: BLE001 — retry, then re-raise the last one
            last = e
            log("  [csv] attempt {}/{} FAILED ({}: {})".format(
                attempt, _CSV_ATTEMPTS, type(e).__name__,
                (str(e).splitlines() or [""])[0][:140]))
        if attempt >= _CSV_ATTEMPTS:
            break
        if time.time() - started > _CSV_TIME_BUDGET:
            log("  [csv] {:.0f}s spent — not starting attempt {} (holding the "
                "CDP lock any longer starves the rest of the batch)".format(
                    time.time() - started, attempt + 1))
            break
        time.sleep(_CSV_RETRY_WAIT)
    raise empty or last


# 2026-11-25: the direct ORDERLOG.csv stopped returning the Order Log table. It
# answers 13,711 bytes = 32 rows of ONE other company's rep on ONE day (ALEX
# CENSI [power shift marketing]), whatever Start/End, :revert=all or owner URL
# filter we send — while the same view opened by hand in Carlos's account reads
# 'Vista: Original', every filter '(Todo)', every owner on screen. The .csv of a
# dashboard hands back one of its worksheets, and it is no longer this one.
# Download -> Crosstab -> 'Order Log' (the person's way) returns the real table:
# 31 days = 27,209 rows / 77 owners / dates honoured, measured on Lucy 2 that
# afternoon (att_order_log_probe --crosstab-check). clean.load_grid already reads
# the crosstab's tab-delimited UTF-16 shape, so nothing downstream changes.
CROSSTAB_SHEET = "Order Log"
# A link button on the same view, not the table. It is listed even when the
# window has no rows, and carries the table's name inside its own: on Monday
# 2026-12-28 that made an empty week read as an outage.
LINK_SHEET = "MCOE Order Log Link"


def _crosstab_ui_url(today: dt.date) -> str:
    start = today - dt.timedelta(days=WINDOW_DAYS)
    return ("https://us-east-1.online.tableau.com/#/site/sci/views/"
            "ATTTRACKER-B2B/ORDERLOG?:iid=1&Start%20Date={}&End%20Date={}").format(
                start.isoformat(), today.isoformat())


def _crosstab(page, today: dt.date, dest: Path, log=print) -> Path:
    """Download -> Crosstab -> 'Order Log' into dest, in the already-authed page."""
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog

    url = _crosstab_ui_url(today)
    log("  [crosstab] {}".format(url))
    drive_crosstab_dialog(page, url, CROSSTAB_SHEET, dest, verbose=False)
    size = dest.stat().st_size
    log("  [crosstab] {:,} bytes".format(size))
    if size < 1000:
        raise RuntimeError("order-log crosstab came back empty ({} bytes)".format(size))
    return dest


_BARE_ORDERLOG_CSV = "/t/sci/views/ATTTRACKER-B2B/ORDERLOG.csv"
# The four measures the direct .csv un-pivots into 'Measure Names' rows, spelled
# EXACTLY as that export did (note the double space — sheet.MEASURES keys on it).
# The crosstab carries them as columns; matched space-insensitively, emitted in
# this spelling.
_MEASURES = ("Unit Count", "Total Volume", "Total Activations",
             "Sales (All)  (non pmts) (60-120)")
# The callers' "no rows yet" guards key on this exact wording (captainship_boards
# _EMPTY_RE, pull_b2b's "status=200"): an empty Monday window must keep saying it.
_EMPTY_MSG = "order-log export failed: status=200 bytes=1 (crosstab: {})"


def _is_bare_orderlog_csv(url: str) -> bool:
    return _BARE_ORDERLOG_CSV + "?" in url


def _window_from_url(url: str):
    from urllib.parse import parse_qs, urlsplit
    q = parse_qs(urlsplit(url).query)
    start = dt.date.fromisoformat(q["Start Date"][0])
    end = dt.date.fromisoformat(q["End Date"][0])
    return start, end


def _crosstab_to_long_csv(grid) -> bytes:
    """Crosstab grid -> the direct-.csv shape: every row-header cell filled, and
    one row per (line, measure) with 'Measure Names' / 'Measure Values'.

    Back-fill: the crosstab blanks a row header on continuation rows (Owner,
    Rep, Lead Rep ID, Rep Number, Customer, Order Date/Time, SPM… — the left,
    nested block). A row's first non-blank column is where its group changed,
    so every column left of it repeats the row above. clean.load_grid fills the
    7 compute._GROUP_COLS; this also covers the ones it doesn't."""
    import csv
    import io

    if not grid:
        raise RuntimeError(_EMPTY_MSG.format("empty grid"))
    hdr = [str(h or "").strip().lstrip("﻿") for h in grid[0]]
    norm = [" ".join(h.split()) for h in hdr]
    canon = {" ".join(m.split()): m for m in _MEASURES}
    mcols = [i for i, h in enumerate(norm) if h in canon]
    if "Measure Names" in hdr:
        mcols = []                       # already long — pass through
    elif not mcols:
        raise RuntimeError("order-log crosstab: none of the measure columns "
                           "{} in header {}".format(_MEASURES, hdr))
    dcols = [i for i in range(len(hdr)) if i not in mcols]
    rows = []
    prev = None
    for r in grid[1:]:
        # Owner & Office carries a line break before "[company]", and in the
        # crosstab it can be a bare \r. csv.writer (lineterminator "\n") only
        # quotes \n, so a \r cell went out UNQUOTED and every reader split the
        # row in two — groups of 1 made clean._unpivot count each sale 4x
        # (2026-11-25 dry run: 119,600 "lines" for a 27k-row month). Normalise
        # every break to \n so the writer quotes it.
        r = [str(c if c is not None else "").replace("\r\n", "\n").replace("\r", "\n")
             for c in r]
        r += [""] * (len(hdr) - len(r))
        if not any(c.strip() for c in r):
            continue
        if prev is not None:
            k = next(i for i, c in enumerate(r) if c.strip())
            for i in range(k):
                r[i] = prev[i]
        prev = r
        rows.append(r)
    if not rows:
        raise RuntimeError(_EMPTY_MSG.format("no data rows"))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    if not mcols:
        w.writerow(hdr)
        w.writerows(rows)
    else:
        w.writerow([hdr[i] for i in dcols] + ["Measure Names", "Measure Values"])
        for r in rows:
            dims = [r[i] for i in dcols]
            for i in mcols:
                w.writerow(dims + [canon[norm[i]], r[i].replace(",", "")])
    return buf.getvalue().encode("utf-8")


def _orderlog_csv_via_crosstab(page, url: str, log=print) -> bytes:
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    from . import clean

    start, end = _window_from_url(url)
    ui = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
          "ATTTRACKER-B2B/ORDERLOG?:iid=1&Start%20Date={}&End%20Date={}").format(
              start.isoformat(), end.isoformat())
    dest = OUTPUT_DIR / "_crosstab" / "orderlog_{}_{}.csv".format(start, end)
    log("  [csv→crosstab] {} .. {}".format(start, end))
    try:
        drive_crosstab_dialog(page, ui, CROSSTAB_SHEET, dest, verbose=False)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        # A window with no rows renders no Order Log worksheet at all, so the
        # dialog lists only the other thumbs (9/29: "saw 1 thumb(s): ['Last
        # Refresh']"). That is the old 200/1-byte "empty", not an outage.
        listed = msg.split("saw", 1)[-1].replace(LINK_SHEET, "")
        if "thumb" in msg and CROSSTAB_SHEET not in listed:
            log("  [csv→crosstab] no Order Log sheet in the dialog — empty window")
            raise RuntimeError(_EMPTY_MSG.format("no rows in window")) from e
        raise
    body = _crosstab_to_long_csv(clean.load_grid(dest))
    log("  [csv→crosstab] {:,} bytes crosstab -> {:,} bytes csv".format(
        dest.stat().st_size, len(body)))
    return body


def _pull(today: dt.date, dest: Path, log=print) -> Path:
    """Download the order-log crosstab through Carlos's real-Chrome session."""
    import time

    from patchright.sync_api import sync_playwright

    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull

    with cdp_pull._cdp_lock(label="att_order_log orderlog", log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        log("  [cdp] real Chrome pid={}; waiting 20s".format(proc.pid))
        time.sleep(20)
        try:
            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(
                    "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                log("  [cdp] auth OK")
                _crosstab(page, today, dest, log=log)
                return dest
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()


def _report(lines, stats, log=print) -> None:
    from . import colors, sheet
    log("  {:>7,} real sales for {}".format(len(lines), OWNER_PREFIX))
    if stats.get("ragged"):
        log("  {:>7,} RAGGED groups (measure count not a clean multiple) — "
            "these were emitted once each; investigate if non-zero".format(
                stats["ragged"]))
    statuses = {}
    for ln in lines:
        s = (ln.get("DTR Status (enriched)") or "").strip()
        if s:
            statuses[s] = statuses.get(s, 0) + 1
    log("  status mix:")
    for s, n in sorted(statuses.items(), key=lambda kv: -kv[1]):
        log("    {:>6,}  {:<22} {}".format(n, s, colors.color_for(s) or "UNMAPPED"))
    unknown = colors.unmapped(statuses)
    if unknown:
        log("  !! UNMAPPED statuses would render uncoloured: {}".format(
            ", ".join(sorted(unknown))))
    missing = [h for h in sheet.DISPLAY_HEADERS
               if lines and h not in lines[0]]
    if missing:
        log("  !! DISPLAY columns absent from the export: {}".format(missing))


def _dm_file(path: Path, user: str, log=print) -> None:
    """DM a built file to ONE user for review. Rejects channel ids so a preview
    can't become a channel post (same guard as thread/metrics_shot)."""
    from automations.shared import slack_metrics_post as smp
    u = (user or "").strip()
    if not u.upper().startswith("U"):
        raise ValueError(
            "refusing: {!r} is not a user id — preview DMs an individual, "
            "channel ids (C…/G…) are rejected".format(u))
    smp.dm_user_with_file(
        path, user=u, file_name=path.name,
        comment="ATT B2B Order Log workbook — All Reps + Posted-by-Week + a "
                "tab per rep. Preview, not posted anywhere.")
    log("  DM'd workbook to {}".format(u))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="att_order_log")
    ap.add_argument("--reformat", action="store_true",
                    help="also re-apply the code's visual formatting (borders, "
                         "freeze, colours). OMIT for daily runs — Megan hand-"
                         "formats the tab and the default preserves it.")
    ap.add_argument("--sheet", action="store_true",
                    help="write the Sheet tabs (default: dry run, no writes)")
    ap.add_argument("--xlsx", action="store_true",
                    help="build the daily workbook: All Reps + Posted-by-Week "
                         "+ one tab per rep, grouped by paycheck weeks "
                         "(box_order_log-style, for the Slack thread)")
    ap.add_argument("--from-file", default=None, metavar="CSV",
                    help="parse an existing export instead of pulling")
    ap.add_argument("--dm", default=None, metavar="USER_ID",
                    help="DM the built --xlsx workbook to ONE user (U…) for "
                         "review. Rejects channel ids.")
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD")
    ap.add_argument("--owner", default=OWNER_PREFIX)
    ap.add_argument("--sheet-id", default=None, metavar="SHEET_ID",
                    help="write to THIS Google Sheet instead of Carlos's board "
                         "(e.g. another office's board). Pair with --owner.")
    args = ap.parse_args(argv)

    today = (dt.date.fromisoformat(args.today) if args.today
             else dt.date.today())
    log = print
    log("ATT B2B Order Log — {} (window {} days)".format(today, WINDOW_DAYS))

    try:
        if args.from_file:
            path = Path(args.from_file)
            log("  reading {}".format(path))
        else:
            path = OUTPUT_DIR / "orderlog_{}.csv".format(today.isoformat())
            _pull(today, path, log=log)

        from . import clean, sheet
        lines = clean.load_rows(path, owner_prefix=args.owner)
        stats = clean.stats(lines)
        _report(lines, stats, log=log)

        # Daily workbook (All Reps + Posted-by-Week + per-rep tabs). Separate
        # from --sheet; --xlsx writes a file to output/, no Sheet write.
        if args.xlsx:
            from . import xlsx
            out = OUTPUT_DIR / "ATT Order Log {}.xlsx".format(
                today.strftime("%m-%d-%Y"))
            xlsx.build(lines, out, today=today)
            reps = len({l.get("Rep", "") for l in lines if l.get("Rep")})
            log("  workbook: {} ({} sales, {} rep tabs)".format(
                out.name, len(lines), reps))
            if args.dm:
                _dm_file(out, args.dm, log=log)

        if not args.sheet:
            log("")
            log("  {} — no Sheet write. Add --sheet to write '{}'.".format(
                "WORKBOOK BUILT" if args.xlsx else "DRY RUN", sheet.TAB_VIEW))
            return 0

        log("")
        log("  writing the Sheet…")
        res = sheet.push(lines, today=today, reformat=args.reformat,
                         sheet_id=args.sheet_id, log=log)
        log("  done: {sales:,} sales, {reps} reps".format(**res))
        if res.get("unmapped"):
            log("  NOTE: unmapped statuses present: {}".format(
                ", ".join(res["unmapped"])))
        # Record a clean run so the orchestrator's manifest verifier confirms it
        # ACTUALLY completed (vs the old verify:null soft-pass). Only on a REAL
        # Sheet write (args.sheet) — a dry run must not mark the day clean.
        # Best-effort: manifest bookkeeping must never fail the report.
        try:
            from automations.shared import run_manifest
            run_manifest.mark_clean("att_order_log", kind="sheet")
        except Exception:  # noqa: BLE001
            pass
        return 0
    except Exception:  # noqa: BLE001 — report the failure, don't traceback-dump
        log("")
        log("FAILED:")
        for ln in traceback.format_exc().splitlines()[-14:]:
            log("  " + ln[:200])
        try:
            from automations.shared import run_manifest
            run_manifest.write_manifest(
                "att_order_log", failed=["sheet write"],
                retry_args=["--sheet"], kind="sheet",
                note="att_order_log run raised before completing the Sheet write")
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
