"""Rashad's Knocks + Time Gaps — render & post the SAME two images Raf's
Total Knocks report posts, but for Rashad's office, WITHOUT writing any Sheet.

Flow:
  1. Pull Disposition by Rep + Time Tracker gaps for Rashad's office via
     `pull_office_knocks` (impersonates the office inside one ownerville
     session, scrapes, exits impersonation). Office is env-targetable
     (RASHAD_KNOCKS_OFFICE, default "Rashad Reed"), read by knocks_pull.
  2. Render the two PNGs straight from the in-memory rows — reusing Raf's
     `render_total_knocks` / `render_time_gaps` via their optional `rows=`
     param, so NO production Sheet is read or written. The images are
     identical to Raf's (same layout, same themes).
  3. Post to today's 'Daily Knocks + Weekly Knocks' thread (its own thread
     since Raf's Loom 2026-12-13) via slack_metrics_post, which honors
     METRICS_CHANNEL_ID — the rashad_metrics runner sets that to Rashad's
     private #elevate-sales, so these land there instead of #alphalete-sales.

Each post leads with the workflow emoji + Title Case title, EXACTLY matching
Raf's total_knocks.run posts:
    🚪 Total Knocks   (reaction: door)
    🕐 Time Gaps      (reaction: clock1)

CLI:
  --dry-run   pull + render the PNG file(s) to output/, NO Slack post
  --live      pull + render + POST to the Metrics thread (honors
              METRICS_CHANNEL_ID set by the parent runner)
  date        optional YYYY-MM-DD positional (default: yesterday, Central)

No-data days post ONE explicit 'No data available' one-liner (same as Raf's), so
the absence is visible. It was one per metric until 2026-08-25, when the
combined board absorbed the gap columns and a data day stopped sending a pair.

Standalone preview (no Sheet, no Slack):
    python -m automations.rashad_metrics.knocks_run --dry-run
    python -m automations.rashad_metrics.knocks_run --dry-run 2026-06-27
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

# Keep emoji / checkmarks safe on the Windows console (cp1252 default).
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import os

from automations.rashad_metrics.knocks_pull import (
    DEFAULT_OFFICE,
    pull_office_knocks,
    pull_offices_knocks,
)
from automations.rashad_metrics import knocks_relay
from automations.total_knocks import render as _render
from automations.total_knocks.pull import COL_TOTAL_KNOCKS, KnocksPullFailed
from automations.total_knocks.pull import _yesterday, central_today

# Same two posts, same order, same emoji+title strings as Raf's
# total_knocks.run (POST_TOTAL_KNOCKS / POST_TIME_GAPS): (comment label,
# reaction short-name). The comment leads with the workflow emoji + Title Case
# title; the same emoji is also added as a reaction on the parent.
POST_TOTAL_KNOCKS = ("🚪 Total Knocks", "door")
POST_TIME_GAPS    = ("🕐 Time Gaps", "clock1")

OUT_DIR = Path("output")

# Offices whose TOTAL line rides above this office's own on the fiber board
# (Raf 2026-08-23: "Chan's numbers on everyone's metric post"). Pulled in the
# SAME ownerville session as the office itself — one login covers both. The
# NDS runner entries set KNOCKS_EXTRA_TOTALS="" (a fiber totals row doesn't
# fit the wireless board); blank disables, comma-separated overrides.
EXTRA_TOTALS_OFFICES = [o.strip() for o in
                        os.environ.get("KNOCKS_EXTRA_TOTALS",
                                       "Chan Park").split(",") if o.strip()]


def run(target: dt.date | None = None, *, office_name: str | None = None,
        dry_run: bool = False) -> int:
    office_name = office_name or DEFAULT_OFFICE

    # 1. Pull (impersonate office → Disposition + Time Tracker gaps, merged).
    #    Extra-totals offices (Chan) ride in the same session; their failure
    #    or absence never blocks this office's post.
    extras = [o for o in EXTRA_TOTALS_OFFICES
              if o.strip().lower() != office_name.strip().lower()]
    try:
        rows, extra_totals, target = _pull(office_name, extras, target)
    except KnocksPullFailed as e:
        # A FAILED scrape, not a quiet day: post nothing (a "No data
        # available" line here would be a lie the thread can't tell from the
        # real thing) and exit non-zero so the runner's retry_on_fail fires
        # and the office lands in the manifest's failed list.
        print(f"[rashad_knocks] ❌ {office_name}: pull FAILED (not an empty "
              f"day) — {e}", flush=True)
        print("[rashad_knocks] Nothing posted; the runner's retry + failure "
              "alert take it from here.", flush=True)
        return 1
    print(f"[rashad_knocks] {office_name} — data date {target.isoformat()} — "
          f"{len(rows)} rep(s).", flush=True)

    # No-data day — VERIFIED empty (the scrape completed and the office
    # logged nothing). ONE 'No data available' line, not one per board.
    #
    # It used to post two — Total Knocks AND Time Gaps — from back when every
    # office posted two images. On a data day nobody does any more: fiber and
    # gaps-only send one board, so two no-data lines said the same thing twice
    # and implied a second board that was never coming.
    #
    # No shape hint is needed to decide this, and that is the point: empty
    # `rows` means BOTH the Disposition page and the Time Tracker came back
    # with nothing, so there is no knocks board and no Time Gaps board to
    # announce for ANY shape — including wireless, the one shape that still
    # posts a pair on a day with data.
    if not rows:
        print("[rashad_knocks] ⚠ No rows for that day (verified empty).",
              flush=True)
        label, emoji = POST_TOTAL_KNOCKS
        text = (f"{label} — {target.strftime('%b')} {target.day} "
                f"— No data available")
        if dry_run:
            print(f"[rashad_knocks] --dry-run — would post: {text}",
                  flush=True)
            print("[rashad_knocks] ✅ Finished (dry-run, no data).", flush=True)
            return 0
        from automations.shared.slack_metrics_post import (
            ensure_knocks_thread, post_reply_text_only)
        slack_today = central_today()   # post into TODAY's thread (Central)
        resp = post_reply_text_only(
            text, react_emoji=emoji, today=slack_today,
            thread_ts=ensure_knocks_thread(slack_today).get("thread_ts"))
        if resp.get("ok"):
            print(f"[rashad_knocks] ✅ Posted '{label}' no-data notice.",
                  flush=True)
        else:
            print(f"[rashad_knocks] ⚠ Slack response for '{label}': {resp}",
                  flush=True)
        print("[rashad_knocks] ✅ Finished (no data).", flush=True)
        return 0

    return _render_and_post(office_name, target, rows, extra_totals,
                            dry_run=dry_run)


def _pull(office_name: str, extras: list, target):
    """The pull half of run(): this office's rows + any extra offices' totals.
    Raises KnocksPullFailed when THIS office's scrape failed; an extra
    office's failure only costs its comparison line.

    THE OFFICE'S OWN MACHINE FIRST. An ECO-enrolled office has already relayed
    this exact pair of tables from its own laptop, so for those offices the
    ownerville impersonation -- the only one left in the whole metrics flow,
    and its flakiest step -- simply does not happen. knocks_relay answers None
    for every office and every day it cannot vouch for, and None means the
    scrape below runs exactly as it always did. Nothing is removed; a second,
    better source is tried first.
    """
    target = target or _yesterday()
    rows = knocks_relay.relayed_rows(_office_key(office_name), office_name,
                                     target)
    if rows is not None:
        # The comparison line still comes from ownerville, because Chan is not
        # an ECO office and has nothing to relay. It was never allowed to cost
        # this office its post and still is not -- but now a flake there
        # cannot cost the office its NUMBERS either, only the extra line.
        extra_totals = _extra_totals(extras, target)
        # AND THE DAY IS STILL LOGGED. Relayed rows are the same rows in the
        # same vocabulary, so the knocks log must not quietly stop gaining
        # days for exactly the offices that moved onto the better source.
        _log_day(target, office_name, rows)
        _save_day(target, office_name, rows)
        return rows, extra_totals, target

    if extras:
        # A FINISHED day's extras already in the cache are not pulled again
        # (lucy-cleanup, 2026-12-02): this branch used to re-impersonate Chan
        # inside every scraping office's session -- the same frozen day, once
        # per office, on top of the one pull that filled the file. Today is
        # still moving, so a hand-run for today always pulls fresh.
        cached = _read_extra_cache(target) if target < central_today() else {}
        have = [(n, cached[n]) for n in extras if cached.get(n)]
        missing = [n for n in extras if not cached.get(n)]
        if have:
            print(f"[rashad_knocks] totals for {', '.join(n for n, _ in have)} "
                  f"read from today's cache — not pulled again.", flush=True)
        target, pulled = pull_offices_knocks([office_name] + missing, target)
        _, rows, err0 = pulled[0]
        if err0 is not None:
            raise err0
        fresh = _fiber_totals(pulled[1:])
        # Warm the shared cache: an office that still scrapes pays for Chan
        # anyway, and every relay-backed office behind it now reads the file
        # instead of opening its own session.
        _write_extra_cache(target, fresh)
        got = dict(have + fresh)
        extra_totals = [(n, got[n]) for n in extras
                        if got.get(n) and COL_TOTAL_KNOCKS in got[n][0]]
    else:
        target, rows = pull_office_knocks(office_name, target)
        extra_totals = []

    _log_day(target, office_name, rows)
    _save_day(target, office_name, rows)
    return rows, extra_totals, target


def _save_day(target, office_name: str, rows: list) -> None:
    """Keep the day whole on this machine, for the week-so-far board that runs
    right after this one (knocks_running_week). The log tab can't serve an NDS
    office: it only has the fiber columns. Never fatal."""
    try:
        from automations.knocks_request import service
        service.save_rows(service.resolve_office(office_name), target, rows)
    except Exception as e:                        # noqa: BLE001
        print(f"   saved day: SKIPPED ({type(e).__name__}: {e})", flush=True)


def _log_day(target, office_name: str, rows: list) -> None:
    """Keep the day. This run is otherwise stateless — it renders the PNGs from
    these rows, posts them and forgets, so yesterday's numbers survive only as
    an image in Slack and nothing can be shown day over day. Writing the rows
    we ALREADY have costs no second pull and no extra ownerville session.
    Idempotent (a logged day is skipped) and never fatal: a logging failure
    must not take down a post that would otherwise go out."""
    if not rows:
        return
    try:
        from automations.icd_sales_board import knocks_log
        knocks_log.append_day(target, office_name, rows)
    except Exception as e:                        # noqa: BLE001
        print(f"   knocks log: SKIPPED ({type(e).__name__}: {e})", flush=True)


def _office_key(office_name: str) -> str:
    """The ECO/office_metrics key for the office we were told to pull.

    THE RUNNER SETS IT (KNOCKS_OFFICE_KEY), straight off the registry row that
    also supplied KNOCKS_OFFICE, so the two halves of the join come from one
    place and knocks_relay can ASSERT they still agree. The fallback is for a
    hand-run -- `python -m ... knocks_run` with only KNOCKS_OFFICE set -- and
    resolves the key by exact ownerville-name match against that same
    registry, which is the authoritative join rather than a guess at it.
    """
    return (os.environ.get("KNOCKS_OFFICE_KEY", "").strip()
            or knocks_relay.office_key_for(office_name) or "")


def _fiber_totals(pulled: list) -> list:
    """The extra offices' totals lines, from an already-done multi-office pull.
    A failure here costs a comparison line and nothing else."""
    out = []
    for name, x_rows, x_err in pulled:
        if x_err is not None:
            print(f"[rashad_knocks] ⚠ {name} totals pull failed "
                  f"({type(x_err).__name__}) — posting without it.",
                  flush=True)
        elif x_rows and COL_TOTAL_KNOCKS in x_rows[0]:
            out.append((name, x_rows))
        else:
            print(f"[rashad_knocks] ⚠ {name}: no fiber rows — posting "
                  "without that totals line.", flush=True)
    return out


# CHAN'S TOTALS, PULLED ONCE A DAY FOR THE WHOLE ORG.
#
# His line rides above every office's fiber board (Raf 2026-08-23), and it is
# the SAME line on all of them -- one office's numbers, not a per-office
# figure. On the scrape path that cost nothing extra: he was impersonated
# inside the session the office was already paying for.
#
# The relay path has no such session. Pulling him per office would have opened
# a fresh ownerville session for each one, which is a Lucy doing work we
# already have the answer to -- the exact thing moving knocks onto the ICD
# machines is meant to stop (Megan 2026-09-17: "our Lucys shouldn't be doing
# extra work if we have the relay machine's info").
#
# So: whichever office reaches him first pays, and every office after that
# reads the file. A COMPLETED day is frozen, so this can only ever return what
# the first pull returned -- the same reasoning as knock_week_cache, which
# caches completed weeks and deliberately does not cache live intraday days.
# The scrape path writes to it too, so an office that still scrapes warms the
# cache for the relay-backed ones behind it.
EXTRA_CACHE_DIR = Path("output") / "knocks_extra_totals"


def _extra_cache_path(target) -> Path:
    return EXTRA_CACHE_DIR / ("%s.json" % target.isoformat())


def _read_extra_cache(target) -> dict:
    """{office name: rows} already pulled for this day. Never raises."""
    try:
        import json
        return json.loads(_extra_cache_path(target).read_text())
    except Exception:                             # noqa: BLE001
        return {}


def _write_extra_cache(target, pairs: list) -> None:
    """Remember these offices' rows for the rest of the day. Never raises --
    a cache that cannot be written is a slower run, not a failed one."""
    if not pairs:
        return
    try:
        import json
        held = _read_extra_cache(target)
        held.update({name: rows for name, rows in pairs})
        EXTRA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _extra_cache_path(target).write_text(json.dumps(held))
    except Exception as e:                        # noqa: BLE001
        print(f"   extra totals cache: SKIPPED ({type(e).__name__}: {e})",
              flush=True)


def _extra_totals(extras: list, target) -> list:
    """Chan's totals line when this office's own rows came from the relay.

    NEVER RAISES, and never opens an ownerville session for a day it has
    already been told about. On the scrape path an extra office's failure was
    only ever worth a missing line; here the office's board is already in
    hand, so there is even less reason to let this take it down.
    """
    if not extras:
        return []
    cached = _read_extra_cache(target)
    have = [(n, cached[n]) for n in extras if cached.get(n)]
    missing = [n for n in extras if not cached.get(n)]
    if have:
        print(f"[rashad_knocks] totals for {', '.join(n for n, _ in have)} "
              f"read from today's cache — no ownerville session needed.",
              flush=True)
    if missing:
        try:
            _, pulled = pull_offices_knocks(missing, target)
        except Exception as e:                    # noqa: BLE001
            print(f"[rashad_knocks] ⚠ totals pull for {', '.join(missing)} "
                  f"failed ({type(e).__name__}) — posting without that line.",
                  flush=True)
            pulled = []
        fresh = _fiber_totals(pulled)
        have += fresh
        _write_extra_cache(target, fresh)
    return [(n, rows) for n, rows in have
            if rows and COL_TOTAL_KNOCKS in rows[0]]

def _render_and_post(office_name: str, target, rows: list, extra_totals: list,
                     *, dry_run: bool) -> int:
    """Render this office's board(s) from the in-memory rows and post them.
    Only reached with a non-empty, successfully-pulled `rows`."""
    # 2. Render straight from the in-memory rows — no Sheet read/write.
    #    Three Disposition shapes (Raf 2026-08-22: "telemapper knocks … should
    #    be on there for the NDS guys"):
    #      house    — the standard amber Total Knocks board;
    #      wireless — an NDS office's own disposition shape (one Not
    #                 Interested bucket, no Sale): REAL knock counts, rendered
    #                 as Total Knocks with the wireless columns;
    #      gaps-only — no disposition rows at all: the Total Knocks slot gets
    #                 the TELEMAPPER KNOCKS board (the ownerville Time Tracker
    #                 table — first/last knock, breaks, gaps, sales time,
    #                 sales), so the thread never silently drops the metric.
    shape = _render.knocks_shape(rows)
    wireless = shape == _render.SHAPE_WIRELESS
    gaps_only = shape == _render.SHAPE_GAPS_ONLY
    posts = []
    if wireless:
        img_tk = _render.render_wireless_total_knocks(target, rows=rows,
                                                      out_dir=OUT_DIR)
    elif gaps_only:
        img_tk = _render.render_telemapper_knocks(target, rows=rows,
                                                  out_dir=OUT_DIR)
    else:
        img_tk = _render.render_total_knocks(target, out_dir=OUT_DIR, rows=rows,
                                             extra_totals=extra_totals)
    posts.append((img_tk, POST_TOTAL_KNOCKS))
    # Fiber (house shape): the combined board CARRIES Gaps + Total Gaps now
    # (Raf's Loom 2026-08-22) — no separate Time Gaps post. The NDS shapes
    # keep their Time Gaps post: their knocks board is the Time Tracker
    # mirror / wireless dispositions, approved as a pair.
    # Only a shape whose board LACKS the gap columns still needs the extra
    # post — see render.needs_time_gaps. The TeleMapper board carries them,
    # so a gaps-only office posts ONE image, exactly like fiber does.
    if _render.needs_time_gaps(shape):
        img_tg = _render.render_time_gaps(target, out_dir=OUT_DIR, rows=rows)
        posts.append((img_tg, POST_TIME_GAPS))
    print(f"[rashad_knocks] Rendered {shape} -> "
          f"{'; '.join(str(p[0]) for p in posts)}", flush=True)

    if dry_run:
        print("[rashad_knocks] --dry-run — rendered only, NO Slack post.",
              flush=True)
        print("[rashad_knocks] ✅ Finished (dry-run).", flush=True)
        return 0

    # 3. Post to the Metrics thread (honors METRICS_CHANNEL_ID).
    from automations.shared.slack_metrics_post import (
        ensure_knocks_thread, post_reply_with_image)
    slack_today = central_today()   # post into TODAY's thread (Central)
    thread_ts = ensure_knocks_thread(slack_today).get("thread_ts")
    for img, (label, emoji) in posts:
        comment = f"{label} — {target.strftime('%b')} {target.day}"
        resp = post_reply_with_image(Path(img), comment=comment,
                                     react_emoji=emoji, today=slack_today,
                                     thread_ts=thread_ts)
        if resp.get("ok"):
            print(f"[rashad_knocks] ✅ Posted '{label}' "
                  f"(file {resp.get('file')}).", flush=True)
        else:
            print(f"[rashad_knocks] ⚠ Slack response for '{label}': {resp}",
                  flush=True)
    print("[rashad_knocks] ✅ Finished.", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="rashad_metrics.knocks_run",
        description="Render & post Rashad's Knocks + Time Gaps images.")
    ap.add_argument("date", nargs="?", default=None,
                    help="YYYY-MM-DD (default: yesterday, Central)")
    ap.add_argument("--dry-run", action="store_true",
                    help="pull + render the PNG file(s) to output/, NO Slack post")
    ap.add_argument("--live", action="store_true",
                    help="pull + render + POST to the Metrics thread "
                         "(honors METRICS_CHANNEL_ID)")
    args = ap.parse_args(argv)

    if args.live and args.dry_run:
        print("✗ --live and --dry-run are mutually exclusive.")
        return 2
    # Default to dry-run if neither given, so nothing posts unintentionally.
    dry_run = not args.live

    target = (dt.datetime.strptime(args.date, "%Y-%m-%d").date()
              if args.date else None)
    return run(target, dry_run=dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
