"""Re-post Highrollers + the Spectrum Sales Board when Raf updates the board.

WHY (Eve 2026-12-02). The 4am post photographs yesterday's numbers, but Raf
fills in Spectrum sales later in the morning (12:23 on 12/2) and then has to
message Eve every day: "can you have Lucy rerun the high roller and the
spectrum sales board?". This watcher does that ask by itself.

How it works:
  * Every post that goes out live (run.py) saves a FINGERPRINT of exactly the
    cells those two images show: each rep's block for yesterday (Highrollers)
    and each Spectrum rep's day-Apps columns through yesterday. Running-week
    totals are left out on purpose -- the 5-minute sales sweep keeps adding
    TODAY's sales to them, which would read as an edit all day long.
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

    python -m automations.alphalete_production.watch --dry-run         # compare, post nothing
    python -m automations.alphalete_production.watch --preview-dm U..  # test: send to a DM
    python -m automations.alphalete_production.watch                   # live
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from automations.alphalete_production import capture
from automations.alphalete_production.pages import SECTIONS

STATE_PATH = (Path(__file__).resolve().parents[2] / "output" / "alphalete_production"
              / "watch_state.json")
REPOST_IDS = ("highrollers", "spectrum_sales")
# Per day. Was 1 until 2026-12-13: a 6:23 correction to two Friday numbers used
# it up, so the 34 Spectrum apps Raf typed an hour later were never re-posted.
MAX_REPOSTS = 3
# Bump when board_fingerprint() changes what it hashes: a baseline saved by the
# old code must not read as a board edit.
FP_VERSION = 2
# ON since 2026-12-02: Rafael said yes ("yeah thats great!", 15:45). While
# False a live tick only logs; --dry-run and --preview-dm still work.
ENABLED = True


def _spectrum_value() -> str:
    spec = next(s for s in SECTIONS if s["id"] == "spectrum_sales")
    return spec["campaign"]


def _number(v: str) -> float:
    try:
        return float(v.strip().replace(",", ""))
    except ValueError:
        return 0.0


def _sunday_col(grid):
    """Sunday's Apps column (the Spectrum photo hides reps marked F/T there)."""
    try:
        return capture._sun_apps_col(grid)
    except (StopIteration, RuntimeError):
        return None


def board_fingerprint(grid, today: dt.date) -> str:
    """Hash of what the Highrollers + Spectrum images show for `today`'s post.
    Rows/columns found by label, same lookups the renderer uses.

    ONLY what is visible in the photos counts (Eve 2026-12-13: "lucy no debe
    postear update si no ve que hubo cambios"): reps with no sale yesterday are
    not in Highrollers, F/T reps are not in Spectrum, and moving a row changes
    neither picture."""
    day = capture.last_completed_day(today)
    block = capture._day_block(grid, day).metrics
    day_apps = sorted(capture._day_apps_cols(grid, through=day))
    camp_col = capture._campaign_col(grid)
    want = _spectrum_value().strip().lower()
    tot = capture._totals_row(grid)                      # 1-based
    sun_col = _sunday_col(grid)
    high, spec = [], []
    for r in range(3, tot - 1):
        name = capture._cell(grid, r, 2).strip()
        if not name:
            continue
        hr = [capture._cell(grid, r, c).strip() for c in block]
        if _number(capture._cell(grid, r, block[0])) > 0:      # photo: Apps > 0
            high.append([name, hr])
        gone = (sun_col is not None
                and capture._cell(grid, r, sun_col).strip() in ("F", "T"))
        if capture._cell(grid, r, camp_col).strip().lower() == want and not gone:
            spec.append([name, [capture._cell(grid, r, c).strip() for c in day_apps]])
    rows = [sorted(high), sorted(spec)]      # the photo sorts; row order is not news
    blob = json.dumps([str(day), rows], ensure_ascii=False, sort_keys=True)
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
    fp = board_fingerprint(ws.get_all_values(), today)
    state = load_state()
    if needs_rebaseline(state, today):
        print(f"[watch] {today} baseline is from an older version -> re-saved as "
              f"{fp}, nothing posted", flush=True)
        if not args.dry_run:
            save_state(dict(state, posted=fp, pending=None, fp_version=FP_VERSION))
        return 0
    action, new_state = decide(state, today, fp)
    print(f"[watch] {today} tab={ws.title} now={fp} posted={state.get('posted')} "
          f"-> {action}", flush=True)
    if args.dry_run:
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
