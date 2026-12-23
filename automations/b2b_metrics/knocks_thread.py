"""The morning "Daily Knocks + Weekly Knocks" thread for a B2B office that is
NOT on Lucy ECO.

An ECO office gets this thread from icd_alerts.knocks_morning, off the rows its
own computer relays. An office without a computer has nothing to relay, so this
reads ownerville through our own login (Office Access) and posts the same two
boards: yesterday's, and the week so far (Sunday and Monday: the finished
Mon-Sat week).

WHY IT IS NOT THE 'knocks' SECTION OF THE METRICS THREAD: that thread runs on
Lucy 2, which signs in to ownerville as Carlos. Darius Sessions approved Office
Access for RAF's login (2026-12-14), so this runs on a Lucy signed in as Raf,
and his metrics row carries knocks_off.

NOTHING TO SHOW = NOTHING POSTED. A failed pull posts nothing and exits 1.

WHEN THE OFFICE GETS ITS LUCY ECO COMPUTER: switch its <key>_knocks schedule
entry off -- knocks_morning takes over by itself and this refuses to double it.

  python -m automations.b2b_metrics.knocks_thread --office darius           # dry run
  python -m automations.b2b_metrics.knocks_thread --office darius --live
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

OUT_DIR = Path("output") / "b2b_knocks_thread"


def _log(m) -> None:
    print(m, flush=True)


def _label(d: dt.date) -> str:
    return "%s %d" % (d.strftime("%b"), d.day)


def _add_consumer(o, day: dt.date, rows: list) -> list:
    """The consumer doors, folded in like Jamis's boards. Saved with the day,
    so the week never asks ownerville for the same day twice."""
    from automations.b2b_metrics.runner import _with_consumer
    from automations.knocks_request import service as S
    from automations.total_knocks.render import consumer_end_columns
    if not rows or consumer_end_columns(rows):
        return rows
    rows = _with_consumer(o, day, rows, _log)
    if consumer_end_columns(rows):
        S.save_rows(S.resolve_office(o.owner), day, rows)
    return rows


def build(o, today: dt.date, out_dir: Path) -> list:
    """[(piece, text, [pictures])] to post; [] when nobody knocked."""
    from automations.knocks_running_week import run as KW, week as W
    from automations.total_knocks import render as TR
    from automations.weekly_knock_dispositions import board as B, pull as P
    monday, n = W.window(today)
    yesterday = today - dt.timedelta(days=1)
    days = [monday + dt.timedelta(days=i) for i in range(n)]
    got = W.days_for([o.owner], days, log=_log)[o.owner]
    short = [d for d in days if d not in got]
    if short:
        raise RuntimeError("no knocks reading for " + ", ".join(
            _label(d) for d in short))
    got = {d: _add_consumer(o, d, rows) for d, rows in got.items()}
    out_dir.mkdir(parents=True, exist_ok=True)
    pieces = []
    if got.get(yesterday):
        pngs, shape = TR.render_knocks_boards(
            yesterday, rows=got[yesterday], out_dir=out_dir,
            title_suffix=o.owner)
        _log("[b2b-knocks] %s: %d rep(s), %s board" % (
            yesterday, len(got[yesterday]), shape))
        pieces.append(("day", "🚪 Total Knocks — %s" % _label(yesterday),
                       [Path(p) for p in pngs]))
    rows = W.build_rows({d: TR.combine_consumer(r)[0]
                         for d, r in got.items() if r}, monday)
    if not rows:
        return pieces
    gaps_only = B.is_gaps_only(rows)
    png = B.render(o.owner, monday, monday + dt.timedelta(days=5),
                   B.compute_rows(rows, None, [], days=n), out_dir,
                   gaps_only=gaps_only, no_apps=not gaps_only, days=n,
                   no_gaps=not any(P.K_GAP_MIN in r for r in rows))
    pieces.append(("week", "%s — %s%s" % (
        KW.LABEL, KW.span_text(monday, n),
        " (week so far)" if n < W.DAYS else ""), [Path(png)]))
    return pieces


def post(o, today: dt.date, pieces: list, state: Path) -> None:
    """Each piece once a day: `state` is written after every upload, so a retry
    sends only what did not go out."""
    from automations.shared import slack_metrics_post as smp
    try:
        done = json.loads(state.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 -- first run of the day
        done = []
    todo = [p for p in pieces if p[0] not in done]
    if not todo:
        _log("[b2b-knocks] already posted today — nothing to do")
        return
    ts = smp.ensure_named_thread(
        smp.KNOCKS_THREAD_TITLE, today, lines=smp.KNOCKS_THREAD_LINES,
        channel_id=o.channel_id)["thread_ts"]
    client = smp._client()
    for piece, text, pngs in todo:
        client.files_upload_v2(
            channel=o.channel_id, thread_ts=ts, initial_comment=text,
            file_uploads=[{"file": str(p), "filename": p.name} for p in pngs])
        done.append(piece)
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps(done), encoding="utf-8")
        _log("[b2b-knocks] ✅ posted %s" % text)


def run(key: str, today: "dt.date | None" = None, *, live: bool = False) -> int:
    from automations.b2b_metrics import offices
    from automations.b2b_metrics.runner import _own_knocks_thread
    from automations.shared.run_manifest import write_manifest
    from automations.total_knocks.pull import central_today
    today = today or central_today()
    o = offices.get(key)
    # knocks_off blanks knocks_office on the row; this is who it reads.
    o = dataclasses.replace(o, knocks_office=o.knocks_office or o.owner)
    report_id = "%s_knocks" % key
    if live and not o.channel_id.startswith(("C", "G")):
        _log("[b2b-knocks] ❌ %s has no Slack channel yet" % key)
        return 1
    if _own_knocks_thread(key):
        _log("[b2b-knocks] %s is on Lucy ECO now — its own computer's boards "
             "make this thread. Switch %s off." % (key, report_id))
        if live:
            write_manifest(report_id, succeeded=["on Lucy ECO"], ok=True)
        return 0
    folder = OUT_DIR / key / today.isoformat()
    try:
        pieces = build(o, today, folder)
        for _piece, text, pngs in pieces:
            _log("[b2b-knocks] %s: %s -> %s" % (
                "posting" if live else "dry run, would post", text,
                ", ".join(str(p) for p in pngs)))
        if not pieces:
            _log("[b2b-knocks] nobody knocked this week — nothing to post")
        elif live:
            post(o, today, pieces, folder / "posted.json")
    except Exception as e:  # noqa: BLE001
        _log("[b2b-knocks] ❌ %s: %s" % (type(e).__name__, str(e)[:300]))
        if live:
            write_manifest(report_id, failed=["knocks"],
                           note=str(e)[:300], ok=False)
        return 1
    if live:
        write_manifest(report_id, ok=True,
                       succeeded=[p[0] for p in pieces] or ["no knocks"])
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="b2b_metrics.knocks_thread")
    ap.add_argument("--office", required=True, help="b2b_metrics office key")
    ap.add_argument("--date", help="run as of this day (YYYY-MM-DD)")
    ap.add_argument("--live", action="store_true", help="POST to Slack")
    ap.add_argument("--dry-run", action="store_true", help="the default")
    a = ap.parse_args(argv)
    return run(a.office, dt.date.fromisoformat(a.date) if a.date else None,
               live=a.live and not a.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
