"""Re-post Highrollers + the Spectrum Sales Board when Raf updates the board.

WHY (Eve 2026-12-02). The 4am post photographs yesterday's numbers, but Raf
fills in Spectrum sales later in the morning (12:23 on 12/2) and then has to
message Eve every day: "can you have Lucy rerun the high roller and the
spectrum sales board?". This watcher does that ask by itself.

How it works:
  * Every post that goes out live (run.py) saves a FINGERPRINT of yesterday's
    sales, rep by rep. Only sales count: roll call, cosmetic edits and fixes to
    earlier days never trigger an update (see board_fingerprint).
  * Every 15 minutes (06:00-15:59, deploy/alphalete_production_watch.sh) this
    reads the board once and compares.
  * A change must hold for TWO ticks in a row before it re-posts, so a
    half-typed update is never photographed.
  * Then it runs `run --update --only highrollers spectrum_sales`: the 4am post
    stays as it is, and a NEW post flagged ':rotating_light: UPDATE' goes out
    (Highrollers on a new parent + a new Spectrum Sales Board post) -- Slack
    can't replace the image inside a message already posted. At most
    MAX_REPOSTS a day.
  * No live post today (4am failed / not run yet) -> it does nothing.

SALE TRANSFERS TOO (Eve 2026-12-24). A Spectrum sale on the 'ATT Sales
Transfers' form can only be moved once Raf has typed that day, so the same
"board changed and held for two ticks" also runs alphalete_sales_board.
sale_transfers -- before the re-post, so the new picture has the sale on the
right rep. It keeps its own small state (TRANSFERS_PATH) and does not depend on
the 4am post or on MAX_REPOSTS.

THE ORG SALES BOARD TOO (Eve 2026-12-30). Spectrum on that board is copied off
this one at fixed times; Raf typed 12/29's 25 apps after the morning copies and
the board kept a 0. When yesterday's Spectrum total has held for two ticks and
the ORG board shows another number, it re-pulls Spectrum there (and All
Campaigns, which adds it up). It runs last: it takes minutes and must not delay
the re-post. A failed or skipped re-pull is tried again on the next tick.

    python -m automations.alphalete_production.watch --dry-run         # compare, post nothing
    python -m automations.alphalete_production.watch --preview-dm U..  # test: send to a DM
    python -m automations.alphalete_production.watch                   # live
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from automations.alphalete_production import capture

STATE_PATH = (Path(__file__).resolve().parents[2] / "output" / "alphalete_production"
              / "watch_state.json")
TRANSFERS_PATH = STATE_PATH.with_name("watch_transfers_state.json")
ORG_PATH = STATE_PATH.with_name("watch_org_board_state.json")
ORG_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "org_board_box_repull.sh"
REPOST_IDS = ("highrollers", "spectrum_sales")
# Per day. Was 1 until 2026-12-13: a 6:23 correction to two Friday numbers used
# it up, so the 34 Spectrum apps Raf typed an hour later were never re-posted.
MAX_REPOSTS = 3
# Bump when board_fingerprint() changes what it hashes: a baseline saved by the
# old code must not read as a board edit.
FP_VERSION = 3
SALES_HEADERS = {"apps", "int", "int up", "dtv", "nl"}
# ON since 2026-12-02: Rafael said yes ("yeah thats great!", 15:45). While
# False a live tick only logs; --dry-run and --preview-dm still work.
ENABLED = True


def _number(v: str) -> float:
    try:
        return float(v.strip().replace(",", ""))
    except ValueError:
        return 0.0


def board_fingerprint(grid, today: dt.date) -> str:
    """Hash of the SALES of the day `today`'s post reports (yesterday): every
    rep who sold, with their Apps / Int / Int Up / DTV / NL. Columns by label.

    Nothing else triggers an update (Eve 2026-12-13): not a roll call mark
    (X / T / O-NA reads as zero, like a blank), not knocks, not a moved row or
    a "(Wk 2)" tag, not a fix to an earlier day. Those show up corrected in
    the next update, but never use one up."""
    day = capture.last_completed_day(today)
    cols = [c for c in capture._day_block(grid, day).metrics
            if capture._cell(grid, 2, c).strip().lower() in SALES_HEADERS]
    rows = []
    for r in range(3, capture._totals_row(grid) - 1):
        name = capture._norm_name(capture._cell(grid, r, 2))
        sold = [_number(capture._cell(grid, r, c)) for c in cols]
        if name and any(sold):
            rows.append([name, sold])
    blob = json.dumps([str(day), sorted(rows)], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def record_posted(grid, today: dt.date) -> None:
    """Called by run.py after every LIVE post that went out ok: what the
    channel now shows becomes the new baseline. Never raises -- a fingerprint
    problem must not fail a post that already landed."""
    try:
        fp = board_fingerprint(grid, today)
    except Exception as e:                                 # noqa: BLE001
        print(f"[watch] could not fingerprint the board ({type(e).__name__}: {e})",
              flush=True)
        return
    state = load_state()
    day = state if state.get("date") == today.isoformat() else {
        "date": today.isoformat(), "reposts": 0}
    day.update(posted=fp, pending=None, fp_version=FP_VERSION)
    save_state(day)
    print(f"[watch] baseline for {today}: {fp}", flush=True)


def needs_rebaseline(state: dict, today: dt.date) -> bool:
    return bool(state.get("date") == today.isoformat() and state.get("posted")
                and state.get("fp_version") != FP_VERSION)


def decide(state: dict, today: dt.date, fp: str) -> tuple:
    """(action, new_state). action: 'none' | 'wait' | 'repost'. Pure."""
    if state.get("date") != today.isoformat() or not state.get("posted"):
        return "none: no live post today yet", state
    if fp == state["posted"]:
        return "none: board matches what was posted", dict(state, pending=None)
    if state.get("reposts", 0) >= MAX_REPOSTS:
        return "none: already re-posted the max for today", state
    if state.get("pending") != fp:
        return "wait: board changed, re-checking next tick", dict(state, pending=fp)
    return "repost", state


def decide_transfers(state: dict, today: dt.date, fp: str) -> tuple:
    """(run the transfers now?, new_state). Pure. Once per board version, after
    it has held for two ticks."""
    if state.get("date") != today.isoformat():
        state = {"date": today.isoformat()}
    if fp == state.get("ran"):
        return False, dict(state, pending=None)
    if state.get("pending") != fp:
        return False, dict(state, pending=fp)
    return True, dict(state, ran=fp, pending=None)


def run_transfers(today: dt.date, fp: str, dry_run: bool) -> bool:
    """True when the transfers ran, so the board must be read again. A failure
    is retried on the next tick and never stops the re-post."""
    try:
        state = json.loads(TRANSFERS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    go, new_state = decide_transfers(state, today, fp)
    print(f"[watch] sale transfers: {'run' if go else 'not now'}", flush=True)
    if dry_run:
        return False
    if go:
        rc = subprocess.call([sys.executable, "-m",
                              "automations.alphalete_sales_board.sale_transfers",
                              "--apply"])
        print(f"[watch] sale transfers exit={rc}", flush=True)
        if rc != 0:
            return True
    if new_state != state:
        TRANSFERS_PATH.parent.mkdir(parents=True, exist_ok=True)
        TRANSFERS_PATH.write_text(json.dumps(new_state, indent=2), encoding="utf-8")
    return go


def org_board_spectrum(rows, day: dt.date):
    """What the ORG board's daily Spectrum section shows for `day`'s weekday:
    a number, or None when the cell is blank. Found by labels."""
    from automations.org_sales_board import spectrum_pull as S
    name, col = day.strftime("%A").lower(), None
    for r in rows:
        cells = [str(c).strip() for c in r]
        low = [c.lower() for c in cells]
        if cells and cells[0] == S.SECTION and "monday" in low:
            col = low.index(name)
        elif col is not None and S.ICD in cells[:2]:
            v = cells[col] if col < len(cells) else ""
            return int(_number(v)) if v else None
    raise LookupError("no daily Spectrum row on the ORG Sales Board")


def refresh_org_board(grid, today: dt.date, dry_run: bool) -> None:
    """Never raises: this must not touch the re-post's exit code."""
    try:
        _refresh_org_board(grid, today, dry_run)
    except Exception as e:                                 # noqa: BLE001
        print(f"[watch] ORG board Spectrum check failed ({type(e).__name__}: {e})",
              flush=True)


def _refresh_org_board(grid, today: dt.date, dry_run: bool) -> None:
    from automations.org_sales_board import spectrum_pull as S
    from automations.org_sales_board import run as org
    if S.SOURCE != "board":
        return
    day = capture.last_completed_day(today)
    sunday = day + dt.timedelta(days=6 - day.weekday())
    n = S.count_board({sunday: grid}).get(day, 0)
    try:
        state = json.loads(ORG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    go, new_state = decide_transfers(state, today, f"{day}:{n}")
    if go:
        rows = capture.open_by_key(org.SHEET_ID).worksheet(org.SANDBOX_TAB).get("A1:J400")
        shown = org_board_spectrum(rows, day)
        go = shown != n
        print(f"[watch] Spectrum {day}: Sales Board {n}, ORG board {shown} -> "
              f"{'re-pull' if go else 'same'}", flush=True)
    if dry_run:
        return
    if go:
        rc = subprocess.call(["bash", str(ORG_SCRIPT)],
                             env=dict(os.environ, ORG_REPULL_SECTIONS="Spectrum"))
        print(f"[watch] ORG board Spectrum re-pull exit={rc}", flush=True)
        if rc != 0:
            return                                         # next tick tries again
    if new_state != state:
        ORG_PATH.parent.mkdir(parents=True, exist_ok=True)
        ORG_PATH.write_text(json.dumps(new_state, indent=2), encoding="utf-8")


def _run_post(extra: list) -> int:
    cmd = [sys.executable, "-m", "automations.alphalete_production.run",
           "--only", *REPOST_IDS, *extra]
    print("[watch] running: " + " ".join(cmd[1:]), flush=True)
    return subprocess.call(cmd)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="compare and print, post nothing, save nothing")
    ap.add_argument("--preview-dm", nargs="+", metavar="USER",
                    help="TEST: post the two images to these DMs right away, "
                         "state untouched")
    args = ap.parse_args()

    today = dt.date.today()
    if args.preview_dm:
        return _run_post(["--preview-dm", *args.preview_dm])

    ss = capture.open_by_key(capture.SHEET_ID)
    ws = capture.find_week_tab(ss, capture.last_completed_day(today))
    grid = ws.get_all_values()
    fp = board_fingerprint(grid, today)
    if run_transfers(today, fp, args.dry_run):
        grid = ws.get_all_values()
        fp = board_fingerprint(grid, today)
    try:
        return _repost_if_changed(ws.title, fp, today, args.dry_run)
    finally:
        refresh_org_board(grid, today, args.dry_run)


def _repost_if_changed(tab: str, fp: str, today: dt.date, dry_run: bool) -> int:
    state = load_state()
    if needs_rebaseline(state, today):
        print(f"[watch] {today} baseline is from an older version -> re-saved as "
              f"{fp}, nothing posted", flush=True)
        if not dry_run:
            save_state(dict(state, posted=fp, pending=None, fp_version=FP_VERSION))
        return 0
    action, new_state = decide(state, today, fp)
    print(f"[watch] {today} tab={tab} now={fp} posted={state.get('posted')} "
          f"-> {action}", flush=True)
    if dry_run:
        return 0
    if not ENABLED:
        print("[watch] OFF (watch.ENABLED = False) -- nothing posted", flush=True)
        return 0
    if action != "repost":
        if new_state != state:
            save_state(new_state)
        return 0
    rc = _run_post(["--update"])
    # A re-post that died halfway closes the day: it must not open yet another
    # new thread every 15 minutes. On success run.py has already saved the new
    # baseline (record_posted).
    st = load_state()
    st["reposts"] = st.get("reposts", 0) + 1 if rc == 0 else MAX_REPOSTS
    save_state(st)
    return rc


if __name__ == "__main__":
    sys.exit(main())
