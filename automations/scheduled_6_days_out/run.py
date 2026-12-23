"""Scheduled 6 days out — daily run.

For each captainship (Raf, Starr): pull the Order Log custom view for YESTERDAY
(Central time), keep installs scheduled 6+ days out, overwrite that team's tab
(sorted by Owner, each Owner group its own family-gradient color), and save a
high-quality PNG of the full table to the machine's Downloads folder.

Raf only: also render a PNG filtered to Owner = 'Rafael Hidalgo' (his Local
Office) and post it in today's #alphalete-sales Metrics thread with a :calendar:
reaction. Starr is a silent sheet update (no Slack).

After the run, each captainship's full PNG is emailed from
alphaletereporting@gmail.com to that team (see email_send.py).

This report OVERWRITES prior data each run — it's a daily snapshot, no history.

Outward actions are OFF by default while building:
  --post-slack       actually post Raf's Local Office image to the Metrics thread
  --send-email       actually email both captainships their full PNG
  --email-test-to A  email for real but ONLY to address A (safe live test)
Sheet writes go to the production 'VAs' Data' Sheet (see fill.SHEET_ID).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path

# Force UTF-8 console output. Shared Tableau code (opt_phase) prints arrows/
# emoji; on a Windows cp1252 console (e.g. launched outside the Hub) those
# raise UnicodeEncodeError mid-run. errors='replace' keeps any odd glyph from
# ever crashing the pull.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from automations.scheduled_6_days_out import email_send, fill, pull, render
from automations.recruiting_report import fill as rfill
from automations.shared import slack_metrics_post
from automations.shared.tableau_patchright import tableau_session

LOCAL_OFFICE_OWNER = "Rafael Hidalgo"

# Subject line per captainship. {date} is filled with yesterday in M/D/YYYY.
_SUBJECTS = {
    "raf": "{date} Scheduled 6+ Days out, Rafael Hidalgo: Captainship",
    "starr": "{date} Scheduled 6+ Days out, Starr Rodenhurst: Captainship",
}


def downloads_dir() -> Path:
    d = Path.home() / "Downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _date_tag(day: dt.date) -> str:
    return day.strftime("%Y-%m-%d")


def _subject_date(day: dt.date) -> str:
    # M/D with no year, no leading zeros (cross-platform — avoid %-m, Mac-only).
    return f"{day.month}/{day.day}"


def _email_team(team: str, png_path: Path, day: dt.date, *,
                send_email: bool, test_to: str | None) -> None:
    subject = _SUBJECTS[team].format(date=_subject_date(day))
    try:
        if test_to:
            res = email_send.send(team, png_path, subject, test_to=test_to)
            mode = f"TEST→{test_to}"
        elif send_email:
            res = email_send.send(team, png_path, subject)
            mode = "LIVE"
        else:
            res = email_send.send(team, png_path, subject, dry_run=True)
            mode = "DRY-RUN"
        print(f"  ✓ Email {team} ({mode}): {res}")
    except email_send.EmailSendError as e:
        print(f"  ⚠ Email {team} failed: {e}")


NONE_TEXT = "📅 No Sales Scheduled 6+ Days Out"


HOLD_LABEL = "📅 Sales Scheduled 6+ Days Out"


def _post_none_or_refuse(csv_path: Path, who: str, *, do_post: bool) -> int:
    """No 6+ rows for this owner. Never post the empty table (Megan's standing
    rule: no blank boards in Slack). Post the one-line 'none' — same shape as
    '🚫 No New Canceled Orders' — ONLY when the export proves the day loaded
    (it holds orders for the day, just none 6+ out). Otherwise the zero may be
    missing data: post nothing and exit 1 so the runner's retry + failure alert
    handle it instead of a false 'none'."""
    n = pull.orders_in_export(csv_path)
    if n == 0:
        print(f"✗ {who}: 0 rows AND the export holds no orders for the day at "
              "all — can't tell a real zero from data that hasn't loaded. "
              "Posting NOTHING.")
        from automations.shared import order_log_hold as _olh
        if _olh.enabled():
            return _olh.hold(HOLD_LABEL, None, None, post=do_post)
        return 1
    print(f"  ✓ real zero: export has {n} order(s) for the day, none 6+ days "
          f"out for {who}")
    try:
        res = slack_metrics_post.post_reply_text_only(
            NONE_TEXT, react_emoji="calendar",
            today=pull.central_today(), dry_run=not do_post)
        print(f"  ✓ Slack ({'LIVE' if do_post else 'DRY-RUN'}): {res}")
        if not res.get("dry_run") and not res.get("ok", True):
            print("✗ Slack post FAILED.")
            return 1
    except slack_metrics_post.SlackPostError as e:
        print(f"  ⚠ Slack post failed: {e}")
        return 1
    print("=== done ===")
    return 0


def _md(day: dt.date) -> str:
    return f"{day.month}/{day.day}"


def _day_label(day: dt.date, *, fad_ready: bool) -> str:
    base = f"Sales from {day:%A} {_md(day)}"
    return base if fad_ready else (
        base + "  (AT&T loads the first available date the day after the sale)")


def _previous_day(day: dt.date, fetch, owner=None):
    """(label, rows) for the day before `day`, whose First Available Date AT&T
    has loaded by now. An extra: any problem pulling it is printed and the post
    goes out with yesterday only, exactly as before."""
    prev = day - dt.timedelta(days=1)
    try:
        rows = pull.parse_and_filter(fetch(prev), owner=owner)
    except Exception as e:  # noqa: BLE001 — never costs the post
        print(f"  ⚠ {prev} (first available dates) skipped: "
              f"{type(e).__name__}: {str(e)[:160]}")
        return None
    print(f"  ✓ day before ({prev}): {len(rows)} rows, "
          f"{sum(1 for r in rows if r.get(pull.FAD))} with a first available date")
    return _day_label(prev, fad_ready=True), rows


def _run_single_owner(owner: str, day: dt.date, *,
                      post_slack: bool, dry_run: bool) -> int:
    """One-office cut: pull the org-wide ALLREPS Order Log, filter to a SINGLE
    owner (+ Days to Appointment >= 6, New Internet), render + post that one
    image to the Metrics thread. No Sheet writes, no captainship tabs, no email.

    Used by automations/rashad_metrics — the channel is whatever
    slack_metrics_post resolves (METRICS_CHANNEL_ID). Default multi-tab flow
    is untouched.
    """
    tag = _date_tag(day)
    do_post = post_slack and not dry_run
    print(f"=== Scheduled 6 days out — single owner: {owner} — "
          f"data day {day.isoformat()} (Central) ===")
    print("Step 1: Tableau ALLREPS Order Log pull (org-wide, 1-day)…")
    # BEHIND = HELD (Raf 2026-09-29) -- see shared/order_log_hold.py. A one-day
    # pull for a day the extract hasn't loaded fails with only 'Last Refresh'
    # in the Crosstab dialog (the view hides its sheet on an empty match): that
    # is missing data, so hold with a notice rather than fail as "view changed".
    from automations.shared import order_log_hold as _olh
    try:
        csv_path = pull.fetch_crosstab_allreps(day, verbose=True)
    except RuntimeError as e:
        if _olh.enabled() and _olh.empty_day_error(e):
            return _olh.hold(HOLD_LABEL, None, day, post=do_post)
        raise
    print(f"  ✓ {csv_path}")

    print(f"Step 2: Parse + filter (Days to Appointment >= 6, Owner = {owner})…")
    rows = pull.parse_and_filter(csv_path, owner=owner)
    print(f"  ✓ {owner}: {len(rows)} rows")

    # Read yesterday's export BEFORE the second pull: both save to one temp name.
    loaded = pull.orders_in_export(csv_path)
    previous = None
    if rows or loaded:
        previous = _previous_day(
            day, lambda d: pull.fetch_crosstab_allreps(
                d, out_path=Path(tempfile.gettempdir())
                / "scheduled_6days_allreps_prev.csv", verbose=True), owner=owner)
    # Nothing in either day → the one-line 'none' (or the hold), as always.
    if not rows and not (previous and previous[1]):
        return _post_none_or_refuse(csv_path, owner, do_post=do_post)

    print("Step 3: Render PNG…")
    img = Path(tempfile.gettempdir()) / f"scheduled_6days_single_{tag}.png"
    render.render(rows, img,
                  title=f"Scheduled 6 days out — {owner} ({tag})",
                  color_by="Rep", previous=previous,
                  label=_day_label(day, fad_ready=False))
    print(f"  ✓ {img}")

    print("Step 4: Slack post to today's Metrics thread…")
    try:
        res = slack_metrics_post.post_reply_with_image(
            img, comment="📅 Scheduled 6 days out", react_emoji="calendar",
            today=pull.central_today(), dry_run=not do_post)
        print(f"  ✓ Slack ({'LIVE' if do_post else 'DRY-RUN'}): {res}")
        if not res.get("dry_run") and not res.get("ok", True):
            print("✗ Slack post FAILED.")
            return 1
    except slack_metrics_post.SlackPostError as e:
        print(f"  ⚠ Slack post failed: {e}")
        return 1
    print("=== done ===")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="scheduled_6_days_out")
    p.add_argument("--dry-run", action="store_true",
                   help="Don't write to the Sheet (still pulls + renders PNGs).")
    p.add_argument("--owner", default=None,
                   help="Single-owner mode: pull the org-wide ALLREPS Order Log, "
                        "filter to just this owner, post that one image (no Sheet "
                        "writes, no captainship tabs, no email). Used by "
                        "rashad_metrics.")
    p.add_argument("--post-slack", action="store_true",
                   help="Actually post Raf's Local Office image to the Metrics "
                        "thread. Off by default (logs what it WOULD post).")
    p.add_argument("--send-email", action="store_true",
                   help="Actually email both captainships their full PNG. Off "
                        "by default (writes a .eml + logs, doesn't send).")
    p.add_argument("--email-test-to", default=None,
                   help="Send the emails for REAL but only to this one address "
                        "(safe live test before emailing the whole group).")
    p.add_argument("--day", default=None,
                   help="Override the data day (YYYY-MM-DD). Default = yesterday "
                        "(Central time).")
    args = p.parse_args(argv)

    day = (dt.date.fromisoformat(args.day) if args.day
           else pull.yesterday_central())

    if args.owner:
        return _run_single_owner(args.owner, day,
                                 post_slack=args.post_slack,
                                 dry_run=args.dry_run)

    tag = _date_tag(day)
    dl = downloads_dir()
    slack_dry = not args.post_slack

    print(f"=== Scheduled 6 days out — data day {day.isoformat()} "
          f"(Central) ===")

    # 1) Pull both custom views in ONE Tableau session (avoids relaunching
    #    Chrome twice). load_view_url raises a clear error if views.json is
    #    missing — surface it before opening the browser.
    raf_url = pull.load_view_url("raf")
    starr_url = pull.load_view_url("starr")
    print(f"  Raf view:   {raf_url[:70]}…")
    print(f"  Starr view: {starr_url[:70]}…")

    print("Step 1: Tableau Order Log pull (Raf + Starr, 1-day range)…")
    with tableau_session(verbose=True) as page:
        raf_csv = pull.fetch_crosstab("raf", day, page=page, verbose=True)
        starr_csv = pull.fetch_crosstab("starr", day, page=page, verbose=True)
        tmp = Path(tempfile.gettempdir())
        raf_prev, starr_prev = (
            _previous_day(day, lambda d, t=team: pull.fetch_crosstab(
                t, d, out_path=tmp / f"scheduled_6days_{t}_prev.csv",
                page=page, verbose=True))
            for team in ("raf", "starr"))
    print(f"  ✓ {raf_csv}\n  ✓ {starr_csv}")

    print("Step 2: Parse + filter (Days to Appointment >= 6, sort by Owner)…")
    raf_rows = pull.parse_and_filter(raf_csv)
    starr_rows = pull.parse_and_filter(starr_csv)
    print(f"  ✓ Raf: {len(raf_rows)} rows   Starr: {len(starr_rows)} rows")

    print("Step 3: Overwrite tabs + color Owner groups…")
    sh = rfill.open_by_key(fill.SHEET_ID)
    r1 = fill.write_tab(sh, fill.TAB_RAF, raf_rows, dry_run=args.dry_run)
    r2 = fill.write_tab(sh, fill.TAB_STARR, starr_rows, dry_run=args.dry_run)
    print(f"  ✓ Raf tab:   {r1}")
    print(f"  ✓ Starr tab: {r2}")

    print("Step 4: Render full-team PNGs → Downloads…")
    raf_png = dl / f"Scheduled 6 days out - Raf - {tag}.png"
    starr_png = dl / f"Scheduled 6 days out - Starr - {tag}.png"
    render.render(raf_rows, raf_png,
                  title=f"Scheduled 6 days out — Raf's Captainship ({tag})",
                  label=_day_label(day, fad_ready=False), previous=raf_prev)
    render.render(starr_rows, starr_png,
                  title=f"Scheduled 6 days out — Starr's Captainship ({tag})",
                  label=_day_label(day, fad_ready=False), previous=starr_prev)
    print(f"  ✓ {raf_png}\n  ✓ {starr_png}")

    print("Step 5: Raf Local Office (Owner = Rafael Hidalgo) → Metrics thread…")
    local_rows = [r for r in raf_rows
                  if r.get("Owner Name", "").strip().casefold()
                  == LOCAL_OFFICE_OWNER.casefold()]
    local_prev = raf_prev and (raf_prev[0], [
        r for r in raf_prev[1] if r.get("Owner Name", "").strip().casefold()
        == LOCAL_OFFICE_OWNER.casefold()])
    # Yesterday's zero only counts when yesterday loaded (see the refuse rule).
    local_any = bool(local_rows) or bool(
        local_prev and local_prev[1] and pull.orders_in_export(raf_csv))
    local_png = Path(tempfile.gettempdir()) / f"scheduled_6days_local_{tag}.png"
    render.render(local_rows, local_png,
                  title=f"Scheduled 6 days out — Rafael Hidalgo (Local Office) "
                        f"({tag})",
                  color_by="Rep", previous=local_prev,
                  label=_day_label(day, fad_ready=False))
    # Also keep a copy in Downloads for the record.
    render.render(local_rows, dl / f"Scheduled 6 days out - Local Office - "
                                   f"{tag}.png",
                  title=f"Scheduled 6 days out — Rafael Hidalgo (Local Office) "
                        f"({tag})",
                  color_by="Rep", previous=local_prev,
                  label=_day_label(day, fad_ready=False))
    # An empty Local Office cut never goes out as an empty table: the 'none'
    # line when the export proves the day loaded, nothing (and exit 1 after the
    # emails) when it can't — see _post_none_or_refuse.
    rc = 0
    if not local_any:
        rc = _post_none_or_refuse(raf_csv, "Rafael Hidalgo (Local Office)",
                                  do_post=not slack_dry)
    else:
        try:
            res = slack_metrics_post.post_reply_with_image(
                local_png,
                comment="📅 Scheduled 6 days out",
                react_emoji="calendar",
                today=pull.central_today(),
                dry_run=slack_dry,
            )
            print(f"  ✓ Slack ({'DRY-RUN' if slack_dry else 'LIVE'}): {res}")
        except slack_metrics_post.SlackPostError as e:
            print(f"  ⚠ Slack post failed: {e}")

    print("Step 6: Email each captainship its full PNG…")
    _email_team("raf", raf_png, day,
                send_email=args.send_email, test_to=args.email_test_to)
    _email_team("starr", starr_png, day,
                send_email=args.send_email, test_to=args.email_test_to)

    print("=== done ===")
    return rc


if __name__ == "__main__":
    sys.exit(main())
