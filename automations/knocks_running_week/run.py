"""Weekly Knocks, the week so far — one office, into today's knocks thread.

    python -m automations.knocks_running_week.run --office "Cody Cannon"         # dry-run
    python -m automations.knocks_running_week.run --office "Cody Cannon" --live  # post

Raf 2026-12-13 (Loom): "keep a running tab of what somebody's knocks look like
for that week. If I'm on Wednesday, I would get the knocking data of Monday and
Tuesday combined. What does my average knocking data look like for those two
days?" So Tuesday through Saturday this posts Monday..yesterday, in the same
format as the Sunday weekly board, with every average taken over the days so far.

Sunday and Monday the finished Mon–Sat week is already posted into the same
thread by weekly_knock_dispositions, so this posts nothing — except for an
office that gets its boards by email, which that report doesn't reach.

Runs right after the daily board as its own metric (daily_metrics for Raf,
office_metrics.runner for everyone else), so a failure retries on its own and
never costs the daily post.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.knocks_running_week import week as W
from automations.total_knocks.pull import central_today
from automations.weekly_knock_dispositions import board as B

OUT_DIR = Path("output") / "knocks_running_week"
LABEL = "📋 Weekly Knocks"
REACTION = "clipboard"


def _log(m) -> None:
    print(m, flush=True)


def office_cfg(name: str) -> dict:
    """This office's weekly-board row (its sales owner lives there)."""
    from automations.weekly_knock_dispositions.offices import all_offices
    for o in all_offices():
        if o["name"].lower() == name.strip().lower():
            return o
    return {"name": name, "pss_owner": None}


def span_text(monday: dt.date, days: int) -> str:
    end = monday + dt.timedelta(days=days - 1)
    first = f"{monday.strftime('%b')} {monday.day}"
    if days == 1:
        return first
    return f"{first}–" + (str(end.day) if end.month == monday.month
                          else f"{end.strftime('%b')} {end.day}")


def _has_sales(path: Path, day_name: str) -> bool:
    """Whether anyone in the org has a sale in that day's column."""
    from automations.weekly_knock_dispositions import apps as A
    grid = A._read_tsv(path)
    head = [h.strip() for h in grid[0]] if grid else []
    if day_name not in head:
        return False
    i = head.index(day_name)
    return any(A._count(r[i]) for r in grid[1:] if len(r) > i)


def load_apps(owners: "list[str]", monday: dt.date, days: int, today: dt.date
              ) -> "dict[str, dict] | None":
    """{owner: {rep: apps}} for the days so far, or None to leave the apps
    columns off. Off rather than short: if Tableau has nothing at all for
    yesterday, a total without it would read as a bad day."""
    from automations.focus_office_att.aliases import load_aliases
    from automations.weekly_knock_dispositions import apps as A
    try:
        we = monday + dt.timedelta(days=6)
        # Own file: /knocks reads pss_rep_<week>.csv as a FINISHED week.
        path = OUT_DIR / (
            f"pss_rep_{we.isoformat()}_on_{today.isoformat()}.csv")
        names = A.DAY_ORDER[:days]
        # One export covers every owner, so the first office of the morning
        # downloads it and the rest of this machine's batch reads that copy.
        if not (path.exists() and _has_sales(path, names[-1])):
            path.parent.mkdir(parents=True, exist_ok=True)
            path = A.download(we, out_path=path)
        if not _has_sales(path, names[-1]):
            _log(f"[week] apps: no {names[-1]} sales in Tableau yet — "
                 "apps columns left off")
            return None
        aliases = dict(load_aliases())
        return {o: A.rep_apps_for_owner(path, o, aliases, days=names)
                for o in owners}
    except Exception as e:  # noqa: BLE001 — the knock board is the answer
        _log(f"[week] apps unavailable ({type(e).__name__}: {str(e)[:160]}) — "
             "apps columns left off")
        return None


def build(name: str, today: dt.date, *, live_pull: bool = True,
          with_apps: bool = True, out_dir: "Path | None" = None
          ) -> "tuple[Path | None, dt.date, int]":
    """(png or None when nobody knocked all week, monday, days)."""
    from automations.total_knocks import guests as GUESTS
    from automations.weekly_knock_dispositions import teams as TEAMS
    from automations.weekly_knock_dispositions.apps import add_tmobile_sales
    from automations.weekly_knock_dispositions.offices import (
        CHAN, compare_targets)
    monday, n = W.window(today)
    dates = [monday + dt.timedelta(days=i) for i in range(n)]
    saturday = monday + dt.timedelta(days=5)
    cfg = office_cfg(name)
    others = [o for o in compare_targets(name) if o == CHAN["name"]]

    got = W.days_for([name] + others, dates, live=live_pull, log=_log)
    short = [d for d in dates if d not in got[name]]
    if short:
        raise RuntimeError(f"{name}: no knocks data for "
                           + ", ".join(str(d) for d in short))
    rows = W.build_rows(got[name], monday)
    rows, _guests = GUESTS.split(name, rows, logfn=_log)
    if not rows:
        return None, monday, n
    gaps_only = B.is_gaps_only(rows)

    # Chan's line only when it covers the same days as ours.
    theirs = {o: W.build_rows(got[o], monday) for o in others
              if not gaps_only and all(d in got[o] for d in dates)}
    apps = None
    if with_apps and cfg.get("pss_owner") and not gaps_only:
        apps = load_apps([cfg["pss_owner"], *theirs], monday, n, today)
    ours = (apps or {}).get(cfg.get("pss_owner")) if apps else None
    ours = add_tmobile_sales(rows, ours)

    compare = [B.totals_row(r, (apps or {}).get(o) if apps else None, [],
                            label=f"{o.upper()} TOTALS", days=n)
               for o, r in theirs.items() if r]
    book = TEAMS.load(name, saturday)
    board = (B.compute_rows_by_team(rows, ours, [], book, compare, days=n)
             if book else B.compute_rows(rows, ours, [], days=n))
    board[0:0] = [list(r) for r in compare]
    slug = "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")
    png = B.render("", monday, saturday, board, (out_dir or OUT_DIR) / slug,
                   gaps_only=gaps_only, n_compare_top=len(compare),
                   no_apps=ours is None and not gaps_only, days=n)
    return png, monday, n


def run(name: str, today: "dt.date | None" = None, *, live: bool = False,
        cache_only: bool = False, with_apps: bool = True) -> int:
    from automations.shared import slack_metrics_post as smp
    today = today or central_today()
    if live and today.weekday() in (6, 0) and smp._email_capture() is None:
        _log("[week] Sunday/Monday: weekly_knock_dispositions posts the "
             "finished week into this thread — nothing to do.")
        return 0
    try:
        png, monday, n = build(name, today, live_pull=not cache_only,
                               with_apps=with_apps)
    except Exception as e:  # noqa: BLE001 — nothing posted yet: safe to retry
        _log(f"[week] ❌ {type(e).__name__}: {str(e)[:300]}")
        return 1
    comment = f"{LABEL} — {span_text(monday, n)}" + (
        " (week so far)" if n < W.DAYS else "")
    if not live:
        _log(f"[week] dry-run — would post: {comment} -> "
             f"{png or 'No data available'}")
        return 0
    ts = smp.ensure_knocks_thread(today).get("thread_ts")
    if png is None:
        resp = smp.post_reply_text_only(f"{comment} — No data available",
                                        today=today, thread_ts=ts,
                                        react_emoji=REACTION)
    else:
        resp = smp.post_reply_with_image(png, comment=comment, today=today,
                                         thread_ts=ts, react_emoji=REACTION)
    _log(f"[week] {'✅ posted' if resp.get('ok') else '❌ Slack: ' + str(resp)}"
         f" {comment}")
    return 0 if resp.get("ok") else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="knocks_running_week")
    ap.add_argument("--office", default=os.environ.get("KNOCKS_OFFICE")
                    or "Rafael Hidalgo", help="ownerville office name")
    ap.add_argument("--date", help="run as of this day (YYYY-MM-DD)")
    ap.add_argument("--live", action="store_true", help="POST to Slack")
    ap.add_argument("--dry-run", action="store_true", help="the default")
    ap.add_argument("--cache-only", action="store_true",
                    help="never open ownerville")
    ap.add_argument("--no-apps", action="store_true",
                    help="skip the Tableau apps columns")
    a = ap.parse_args(argv)
    return run(a.office, dt.date.fromisoformat(a.date) if a.date else None,
               live=a.live and not a.dry_run, cache_only=a.cache_only,
               with_apps=not a.no_apps)


if __name__ == "__main__":
    raise SystemExit(main())
