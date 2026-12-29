"""Ad Photo Threads — preview a day's screenshots grouped by ad.

    # what today would post, as a page you can open (downloads the shots):
    python -m automations.ad_photo_threads.run --dry-run

    # a past day, text summary only (fast, no downloads):
    python -m automations.ad_photo_threads.run --dry-run --date 2026-09-18 --no-images

    # the exact Slack texts it would post, one per ad (no downloads):
    python -m automations.ad_photo_threads.run --dry-run --show-posts

    # LIVE, into a channel you name (test first; needs the mini — Windows'
    # Slack token can't download the screenshots):
    python -m automations.ad_photo_threads.run --post --channel C0XXXXXXX
    python -m automations.ad_photo_threads.run --post --test-dm --date 2026-09-18 --max-ads 2
    python -m automations.ad_photo_threads.run --post --dm U088E2KJEV8   # Eve alone

    # add a late photo to a thread that's already posted (one extra reply):
    python -m automations.ad_photo_threads.run --add-photo "Pedro Menendez" --date 2026-09-21

    # a day ALREADY posted: edit its replies to add the interviewers'
    # descriptions (same messages, no new posts; add --dry-run-notes to look first):
    python -m automations.ad_photo_threads.run --add-notes --date 2026-09-21

    # watch someone who went out as "No screenshot" (re-checked 3 nights):
    python -m automations.ad_photo_threads.run --watch "Christopher Franklin" --date 2026-09-21

    # another office (config.OFFICES key; default rafael):
    python -m automations.ad_photo_threads.run --office carlos --dry-run --no-images

    # delete one week's old weekly threads nobody wrote in (after moving
    # those days into the forever threads):
    python -m automations.ad_photo_threads.run --office rafael --retire-week 2026-09-14

    # Carlos 10/7: rewrite an office's threads in the weekly layout (one block
    # per week, Lucy's daily replies out, people's replies kept); the nightly
    # switches that channel to weekly when it finishes. --date = through
    # (default today), --since = first day (default the channel's first):
    python -m automations.ad_photo_threads.run --office carlos --redo-weekly

    # Raf 10/9: the ad scorecard (week + month, one row per ad). No --dm /
    # --channel = just the PNG in output/ad_photo_threads + the text:
    python -m automations.ad_photo_threads.run --office rafael --scorecard --dm U088E2KJEV8
    # 1st Round Audit (Raf 10/22): what is missing in the sheet / 1st-rounds thread
    python -m automations.ad_photo_threads.run --office aya --audit --date 2026-10-22
    python -m automations.ad_photo_threads.run --office aya --audit --dm U088E2KJEV8   # Eve preview
    # Megan 12/1: interviewer appearance check (prints; --dm = preview to one person)
    python -m automations.ad_photo_threads.run --office rafael --appearance --date 2026-11-30 --test-dm   # test into #interviewers-compliance
    # + write it into a tab of his All in One (the nightly does 'Ad Scorecard'):
    python -m automations.ad_photo_threads.run --office rafael --scorecard --sheet-tab "Ad Scorecard"

    # take this report's threads back out of a channel (moving channels):
    python -m automations.ad_photo_threads.run --retire-channel C0AUAS88FGW

Python 3.9-safe (runs on the mini): no runtime `X | Y`, no 3.10+ syntax.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import sys
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from automations.ad_photo_threads import collect

REPO = Path(__file__).resolve().parents[2]


def summary(rep: collect.DayReport) -> str:
    lines = [f"Ad photo threads — {rep.day:%a %m/%d/%Y}"]
    total = len(rep.candidates)
    shot = sum(1 for c in rep.candidates if c.images)
    lines.append(f"  {total} candidates on the sheet, {shot} with a screenshot, "
                 f"{len(rep.unpaired)} replies to check by hand")
    for label in rep.missing_tabs:
        lines.append(f"  !! '{label}' has no tab on the interviewers sheet yet — skipped")
    for label in rep.missing_threads:
        lines.append(f"  !! no '{label}' 1st-rounds thread found in Slack")
    groups = rep.by_ad()
    order = sorted((k for k in groups if k), key=lambda k: -len(groups[k]))
    for key in order + ([None] if None in groups else []):
        cs = groups[key]
        name = rep.book.display(key) if key else "?? Title not recognised"
        n_img = sum(len(c.images) for c in cs)
        lines.append(f"\n  {name}  ({len(cs)} people, {n_img} photos)")
        for c in cs:
            from automations.ad_photo_threads import post as _post
            mark = _post._mark(c)
            extra = "" if key else f"   sheet title: {c.title_raw!r}"
            lines.append(f"    {mark} {c.name:<28} {c.stars or '':<7} "
                         f"{len(c.images)} photo(s){' (group)' if c.shared else ''}  [{c.interviewer}]{extra}")
    for u in rep.unpaired:
        lines.append(f"\n  CHECK BY HAND ({u['source']}): {len(u['images'])} photos, "
                     f"names in reply: {', '.join(u['names']) or '(none on sheet)'}")
    return "\n".join(lines)


def _save_image(f: dict, out_dir: Path) -> str:
    from automations.sara_down.run import _download_image
    data, subtype = _download_image(f)
    name = f"{f.get('id', 'img')}.{subtype or 'png'}"
    (out_dir / name).write_bytes(data)
    return name


def preview_html(rep: collect.DayReport, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    e = html.escape
    parts = [f"<!doctype html><meta charset=utf-8><title>Ad photos {rep.day}</title>",
             "<style>body{font:15px system-ui;margin:24px;background:#fff;color:#111}"
             "h2{margin:28px 0 6px}.c{display:inline-block;width:300px;margin:6px;"
             "vertical-align:top}.c img{width:300px;border:1px solid #ccc}"
             ".x{color:#b00}</style>",
             f"<h1>Ad photo threads — {rep.day:%A %m/%d/%Y}</h1>"]
    groups = rep.by_ad()
    order = sorted((k for k in groups if k), key=lambda k: -len(groups[k]))
    for key in order + ([None] if None in groups else []):
        cs = groups[key]
        title = rep.book.display(key) if key else "Title not recognised"
        parts.append(f"<h2>{e(title)} <small>({len(cs)})</small></h2>")
        for c in cs:
            ok = c.qualify.lower().startswith("qualif")
            imgs = "".join(f"<img src='{e(_save_image(f, out_dir))}'>" for f in c.images) \
                or "<i>no screenshot</i>"
            parts.append(f"<div class=c><b>{'✅' if ok else '❌'} {e(c.name)}</b> "
                         f"{e(c.stars)}<br><small>{e(c.interviewer)}"
                         f"{'' if key else ' · sheet: ' + e(c.title_raw)}</small>"
                         f"<br>{imgs}</div>")
    if rep.unpaired:
        parts.append("<h2 class=x>Check by hand</h2>")
        for u in rep.unpaired:
            imgs = "".join(f"<img src='{e(_save_image(f, out_dir))}'>" for f in u["images"])
            parts.append(f"<div class=c><small>{e(u['text'][:300])}</small><br>{imgs}</div>")
    page = out_dir / "index.html"
    page.write_text("\n".join(parts), encoding="utf-8")
    return page


def nightly(day: Optional[dt.date] = None, explicit_date: bool = False,
            only: Optional[str] = None) -> int:
    """One tick of the 30-minute agent, for every live office (or just
    `only`). Each office is due at 4:30 PM on ITS clock (config.OFFICES), so
    one tick can post Eastern while Pacific is still interviewing. Cheap when
    there's nothing to do: the clock and the state file are checked BEFORE any
    Sheets/Slack read, so the idle ticks cost nothing against the Sheets quota.
    One office failing never stops the others; the tick exits 1 if any did."""
    from automations.ad_photo_threads import config
    offices = [config.office(only)] if only else \
        [o for o in config.OFFICES if o.get("live")]
    failed = []
    if not only and not explicit_date:
        try:
            _scheduled_merges()
        except Exception as e:                # noqa: BLE001 — never costs the posts
            failed.append("scheduled-merge")
            print(f"[scheduled merge] FAILED: {type(e).__name__}: {str(e)[:300]}")
    for o in offices:
        try:
            _nightly_office(o, day, explicit_date)
        except Exception as e:                # noqa: BLE001 — next office still runs
            failed.append(o["key"])
            print(f"[{o['key']}] FAILED: {type(e).__name__}: {str(e)[:300]}")
            _alert(o, day or dt.date.today(),
                   crash=f"{type(e).__name__}: {str(e)[:300]}")
        if not explicit_date:
            try:
                from automations.ad_photo_threads import audit
                audit.if_due(o, dt.datetime.now(ZoneInfo(config.office_zone(o))))
            except Exception as e:            # noqa: BLE001 — retried next tick
                failed.append(f"{o['key']}-audit")
                print(f"[{o['key']}] audit FAILED: {type(e).__name__}: {str(e)[:300]}")
    # Eve 12/8: long reloads wait for the night (config.SCHEDULED_REDOS).
    if not only and not explicit_date:
        try:
            now_ct = dt.datetime.now(collect.CENTRAL)
            if not _scheduled_redo(now_ct):
                _scheduled_weeks(now_ct)
        except Exception as e:                # noqa: BLE001 -- retried next tick
            failed.append("scheduled-redo")
            print(f"[scheduled redo] FAILED: {type(e).__name__}: {str(e)[:300]}")
    # Eve 12/8: every channel, the morning after -- DM to Eve (channel_audit).
    if not only and not explicit_date:
        try:
            from automations.ad_photo_threads import channel_audit
            channel_audit.if_due(dt.datetime.now(collect.CENTRAL))
        except Exception as e:                # noqa: BLE001 -- retried next tick
            failed.append("channel-audit")
            print(f"[channel audit] FAILED: {type(e).__name__}: {str(e)[:300]}")
    return 1 if failed else 0


REDO_BUDGET_MIN = 35


def _alert_key(o: dict) -> str:
    return f"ad_photo_threads:{o['key']}"


def _alert(o: dict, day: dt.date, *, failed=(), no_thread=(),
           crash: str = "") -> None:
    """Carlos 10/29: the nightly died two nights running and only its log on
    the mini knew -- he found the missing ads himself. Say it in
    #claudecorrections-and-requests, one thread per office (repeats from the
    30-minute ticks land in the same thread). Only Lucy posts there; from any
    other machine (a Windows test) it's just printed. Never raises."""
    who = f"{o['owner']}'s ad photo threads"
    lines = []
    if crash:
        lines.append(f"The evening post stopped before posting anything: `{crash}`")
    for title, why in failed:
        lines.append(f"• *{title}* didn't post: `{why}`")
    for title in no_thread:
        lines.append(f"• *{title}* had 1st rounds this week but has *no thread*")
    lines.append("Re-run (posts only what's missing):")
    lines.append(f"```lucy rerun ad_photo_threads --nightly --office {o['key']} "
                 f"--date {day.isoformat()}```")
    print(f"[{o['key']}] ALERT: " + " | ".join(lines))
    try:
        from automations.shared import incident_thread
        if not incident_thread.is_lucy():
            print("  (not Lucy -- the alert is printed, not posted)")
            return
        incident_thread.open_or_followup(
            key=_alert_key(o),
            title=f"{who}: ads missing from the channel ({day:%a %m/%d})",
            channel_line=f"*Ad photo threads* — {o['owner']}: ads missing",
            body=lines, label=f"Ad Photo Threads — {o['owner']}",
            subjects=[t for t, _ in failed] + list(no_thread))
    except Exception as e:                    # noqa: BLE001
        print(f"  couldn't post the alert ({type(e).__name__}: {str(e)[:120]})")


def _all_clear(o: dict, day: dt.date) -> None:
    """Every ad posted and has its thread: close this office's alert if one is
    open (free when none is)."""
    try:
        from automations.shared import incident_thread
        incident_thread.resolve_if_open(
            _alert_key(o), what=f"*{o['owner']}'s ad photo threads*",
            detail=f"Every ad with 1st rounds has its thread ({day:%m/%d}).")
    except Exception as e:                    # noqa: BLE001
        print(f"  couldn't close the alert ({type(e).__name__}: {str(e)[:120]})")


def redo_all(through: dt.date, crop: bool = True) -> int:
    """`--office all --redo-weekly` (Eve 10/7, after Carlos's): every live
    office still in the daily layout, one after another, as ONE queue job.
    An office already weekly is skipped, so a job that died is just queued
    again; one office failing never stops the next."""
    import time
    from automations.ad_photo_threads import config, weekly
    failed, left, t0 = [], [], time.monotonic()
    for o in [o for o in config.OFFICES if o.get("live")]:
        config.use(o)
        channel = config.LIVE_CHANNEL_ID
        if weekly.is_weekly(channel):
            print(f"[{o['key']}] already weekly")
            continue
        # The rerun's timeout (schedule_config, 75 min) must never cut an
        # office in half: past REDO_BUDGET_MIN no new office starts; queue
        # the job again for the rest.
        if time.monotonic() - t0 > REDO_BUDGET_MIN * 60:
            left.append(o["key"])
            continue
        print(f"[{o['key']}] redo weekly — {o['owner']} through {through}")
        try:
            got = weekly.redo_channel(channel, through, crop=crop)
        except Exception as e:                # noqa: BLE001 — next office still runs
            failed.append(o["key"])
            print(f"[{o['key']}] FAILED: {type(e).__name__}: {str(e)[:300]}")
            continue
        print(f"[{o['key']}] done: {got['weeks']} week(s), {got['blocks']} block(s), "
              f"{got['threads_new']} new thread(s), {len(got['untouched'])} untouched")
        for t in got["untouched"]:
            print(f"[{o['key']}]   untouched (old layout kept): {t}")
    if left:
        print(f"redo all: time's up, still daily: {', '.join(left)} -- queue it again")
    print(f"redo all: {'FAILED ' + ', '.join(failed) if failed else 'no failures'}")
    return 1 if failed else 0


def mark_all(day: dt.date, apply: bool, channel: Optional[str] = None) -> int:
    """`--mark-status`: the live ✅ / closed ❌ mark on the thread titles, and
    the pins to match (only ✅ threads stay pinned, Eve 10/20), now.
    `channel` = that one channel; None = every live office (`--office all`,
    Eve 10/20). Lists only unless `apply`."""
    from automations.ad_photo_threads import config, post, weekly
    if channel:
        targets = [("", channel)]
    else:
        targets = [(o["key"], o["live_channel"]) for o in config.OFFICES if o.get("live")]
    verb, failed = ("" if apply else "WOULD BE "), 0
    for key, ch in targets:
        if not weekly.is_weekly(ch):
            print(f"[{key or ch}] not weekly yet, skipped")
            continue
        got = weekly.mark_status(ch, day, dry_run=not apply)
        for t in got["live"]:
            print(f"[{key or ch}] {verb}✅ {t}")
        for t in got["closed"]:
            print(f"[{key or ch}] {verb}❌ {t}")
        for t in got["failed"]:
            print(f"[{key or ch}] FAILED {t}")
        failed += len(got["failed"])
        print(f"[{key or ch}] {len(got['live'])} to live, {len(got['closed'])} to closed")
        pins = post.reconcile_pins([ch], today=day, dry_run=not apply).get(ch) or {}
        print(f"[{key or ch}] pins: {verb}+{len(pins.get('pinned', []))} "
              f"/ -{len(pins.get('unpinned', []))}, {len(pins.get('failed', {}))} failed")
        failed += len(pins.get("failed", {}))
        if weekly.drop_live_board(ch, dry_run=not apply):
            print(f"[{key or ch}] {verb}removed the \"Live ads\" message")
    if not apply:
        print("Nothing changed -- add --apply.")
    return 1 if failed else 0


def in_redo_night(now: dt.datetime) -> bool:
    from automations.ad_photo_threads import config
    start, end = config.REDO_NIGHT
    hm = (now.hour, now.minute)
    return hm >= start or hm < end


def _scheduled_redo(now: dt.datetime) -> Optional[str]:
    """config.SCHEDULED_REDOS: at night (REDO_NIGHT, Central), the first one
    not done yet -- ONE per tick (the next tick finds the next). Through the
    last posting day, so tonight's post is already in it. Returns the key."""
    from automations.ad_photo_threads import config, post, weekly
    done = post._load_state().get("_scheduled_redos_done") or {}
    for key, when in (getattr(config, "SCHEDULED_REDOS", {}) or {}).items():
        # "YYYY-MM-DD" = at night (REDO_NIGHT). ("YYYY-MM-DD", "YYYY-MM-DD HH:MM")
        # = from that Central time on, any hour (Eve 12/10: Jacob at 6 PM CT,
        # after the 4:30 posts). The tag is still key:since.
        since, at = (when, None) if isinstance(when, str) else when
        tag = f"{key}:{since}"
        if done.get(tag):
            continue
        if at is None and not in_redo_night(now):
            continue
        if at is not None and now.replace(tzinfo=None) < dt.datetime.fromisoformat(at):
            continue
        o = config.office(key)
        config.use(o)
        through = now.date() if now.hour >= 12 else now.date() - dt.timedelta(days=1)
        print(f"[scheduled redo] {key}: {o['owner']} {since} -> {through}")
        got = weekly.redo_channel(o["live_channel"], through,
                                  since=dt.date.fromisoformat(since), crop=True)
        print(f"[scheduled redo] {key}:", {k: v for k, v in got.items() if k != "untouched"})
        if config.marks_on(key):
            mark_all(through, True, o["live_channel"])
        state = post._load_state()
        state.setdefault("_scheduled_redos_done", {})[tag] = dt.datetime.now(
            collect.CENTRAL).isoformat(timespec="minutes")
        post._save_state(state)
        return key
    return None


def _scheduled_weeks(now: dt.datetime) -> Optional[str]:
    """config.SCHEDULED_WEEKS: at night, the first past week not re-posted
    yet -- ONE per tick, oldest first. A week with a failed ad stays open, so
    the next tick retries just that ad. Returns "key:monday"."""
    from automations.ad_photo_threads import config, post, weekly
    if not in_redo_night(now):
        return None
    done = post._load_state().get("_scheduled_weeks_done") or {}
    for key, mondays in (getattr(config, "SCHEDULED_WEEKS", {}) or {}).items():
        for monday in mondays:
            tag = f"{key}:{monday}"
            if done.get(tag):
                continue
            o = config.office(key)
            config.use(o)
            print(f"[scheduled week] {tag}: {o['owner']}")
            got = weekly.refresh_week(dt.date.fromisoformat(monday), o["live_channel"])
            print(f"[scheduled week] {tag}: {got}")
            if config.marks_on(key):
                mark_all(now.date(), True, o["live_channel"])
            if not got["failed"]:
                state = post._load_state()
                state.setdefault("_scheduled_weeks_done", {})[tag] = dt.datetime.now(
                    collect.CENTRAL).isoformat(timespec="minutes")
                post._save_state(state)
            return tag
    return None


def _scheduled_merges() -> None:
    """config.SCHEDULED_MERGES, {office key: "YYYY-MM-DD"}: on the first tick
    on/after that date (Central), fold that office's duplicate threads once.
    Runs from the 30-minute agent, NOT the Mini Control queue, so it spends
    none of the queue's daily run limit (Eve 9/24: "encolalo para las 12am
    cuando se resetean las cargas")."""
    from automations.ad_photo_threads import config, post
    today = collect.central_today()
    state = post._load_state()
    done = state.get("_scheduled_merges_done") or {}
    for key, when in (getattr(config, "SCHEDULED_MERGES", {}) or {}).items():
        tag = f"{key}:{when}"
        if done.get(tag) or today.isoformat() < when:
            continue
        o = config.office(key)
        config.use(o)
        from automations.ad_photo_threads import weekly
        if weekly.is_weekly(o["live_channel"]):
            # merge_dups moves daily replies; a weekly channel folds a
            # duplicate with an alias + --redo-weekly instead.
            print(f"[scheduled merge] {key}: weekly channel, skipped (alias + --redo-weekly)")
            got = {}
        else:
            got = post.merge_dups(o["live_channel"], today)
        # One line per thread: `lucy logtail` cuts a long line before the
        # reason (Khalil 9/25: the whole dict on one line hid why one stayed).
        print(f"[scheduled merge] {key}: {len(got)} thread(s)")
        for name, what in got.items():
            print(f"[scheduled merge] {key} · {name}: {what}")
        state = post._load_state()
        state.setdefault("_scheduled_merges_done", {})[tag] = dt.datetime.now(
            collect.CENTRAL).isoformat(timespec="minutes")
        post._save_state(state)
        done = state["_scheduled_merges_done"]


SATURDAY_AT = 9                   # the office's own hour; the channel audit reads at 8
_SATURDAY_KEY = "_saturday_catchup_done"


def saturday_due(o: dict, now: dt.datetime, state: dict) -> bool:
    """Tre 12/11: his Friday slots run to ~5:45 PM, after the 4:30 post, and
    Monday's post starts a new week -- so Saturday morning the closed week is
    read once more. Only the offices whose people come off AppStream."""
    return (bool(o.get("slots_from_appstream")) and now.weekday() == 5
            and now.hour >= SATURDAY_AT
            and (state.get(_SATURDAY_KEY) or {}).get(o["key"]) != now.date().isoformat())


def _saturday_catchup(o: dict, day: dt.date) -> None:
    from automations.ad_photo_threads import appstream_ads, config, post
    config.use(o)
    print(f"[saturday catch-up] {o['key']}: the week through Friday again")
    try:
        print("AppStream ads:", appstream_ads.run(o["key"], day, apply=True, debug=False))
    except Exception as e:                    # noqa: BLE001 -- never costs the post
        print(f"appstream ad lookup failed: {type(e).__name__}: {str(e)[:160]}")
    _nightly_office(o, day, True)
    state = post._load_state()
    state.setdefault(_SATURDAY_KEY, {})[o["key"]] = day.isoformat()
    post._save_state(state)


def _nightly_office(o: dict, day: Optional[dt.date], explicit_date: bool) -> None:
    from automations.ad_photo_threads import config, post
    now = dt.datetime.now(ZoneInfo(config.office_zone(o)))
    day = day or now.date()
    if not explicit_date and o.get("slots_from_appstream") \
            and saturday_due(o, now, post._load_state()):
        _saturday_catchup(o, day)
        return
    if not explicit_date:
        if day.weekday() not in config.POST_WEEKDAYS:
            return
        if (now.hour, now.minute) < config.POST_AFTER_CT:
            return
        if day.isoformat() < (o.get("paused_before") or ""):
            return
    config.use(o)
    channel = config.LIVE_CHANNEL_ID
    if post.day_done(channel, day):
        if not explicit_date:
            _scorecard_if_due(o, channel, day)
            _scorecard_sheet_if_due(o, day)
            _disqualified_if_due(o, channel, day, now)
        return
    from automations.ad_photo_threads import weekly
    weekly_layout = weekly.is_weekly(channel)
    cache: dict = {}                          # weekly: the sheet read once
    # Eve 10/24: blank Ad Titles the sheet, Slack and the Call List left
    # unknown are read off AppStream before the post, so they land on their
    # thread instead of in the channel note. Once per candidate (state).
    if config.appstream_ads_on(o["key"]) and not explicit_date:
        try:
            from automations.ad_photo_threads import appstream_ads
            print("AppStream ads:", appstream_ads.run(o["key"], day, apply=True,
                                                      debug=False, cache=cache))
        except Exception as e:                # noqa: BLE001 — never costs the post
            print(f"appstream ad lookup failed: {type(e).__name__}: {str(e)[:160]}")
    rep = collect.build(day, cache=cache)
    print(f"[{now:%Y-%m-%d %H:%M} {now.tzname()}] nightly — {o['owner']}"
          + (" (weekly)" if weekly_layout else ""))
    print(summary(rep))
    if weekly_layout:
        counts = weekly.publish_nightly(day, channel, cache=cache,
                                        mark=config.marks_on(o["key"]))
    else:
        counts = post.publish(rep, channel)
    print("\nPosted:", counts)
    # Not on a backfill (`--nightly --date`, 10/21: Khalil's 10/18 load
    # @channel'd an old week) -- only the evening tick says it.
    if config.unthreaded_on(o["key"]) and not explicit_date:
        try:
            from automations.ad_photo_threads import unthreaded
            got = unthreaded.check(day, channel, title_only=bool(o.get("title_only")),
                                   cache=cache,
                                   lookup_on=config.appstream_ads_on(o["key"]))
            print(f"No-ad thread: {got['new']} added, {got['placed']} off the list, "
                  f"{got['waiting']} still being looked up")
            if config.PLACE_ORPHANS_NIGHTLY:
                for who, what in unthreaded.place_found(day, channel, apply=True, cache=cache).items():
                    print(f"  orphan {who}: {what}")
        except Exception as e:                # noqa: BLE001 — never costs the post
            print(f"no-thread note failed: {type(e).__name__}: {str(e)[:160]}")
    try:
        if post.send_pin_reminder(channel, day, counts):
            print("Pin reminder DM sent.")
    except Exception as e:                    # noqa: BLE001 — never costs the post
        print(f"pin reminder DM failed: {type(e).__name__}: {str(e)[:160]}")
    failed, no_thread = counts.get("failed") or [], counts.get("no_thread") or []
    if failed or no_thread:
        _alert(o, day, failed=failed, no_thread=no_thread)
    else:
        _all_clear(o, day)
    # Done only when the day actually had candidates; an empty sheet at 4:30 PM
    # (interviewers late to log) gets re-read on the next tick. Not when an ad
    # failed either: the next tick retries just that one.
    if rep.candidates and not failed:
        post.mark_day_done(channel, day)
        if not explicit_date:
            _scorecard_if_due(o, channel, day)
            _scorecard_sheet_if_due(o, day)
    if not failed and not explicit_date:
        _disqualified_if_due(o, channel, day, now, cache)
    try:
        # Weekly: tomorrow's refresh re-reads the whole week, so a late photo
        # gets in on its own -- retry_late would add a daily-style reply.
        late = {} if weekly_layout else post.retry_late(channel, day)
        if late:
            print("Late photos:", late)
    except Exception as e:                    # noqa: BLE001 — never costs the post
        print(f"late-photo check failed: {type(e).__name__}: {str(e)[:160]}")
    # Pins follow the ads: tonight's thread is pinned by publish(), and an ad
    # that has gone quiet for STALE_PIN_DAYS loses its pin here, so the channel
    # never accumulates a year of them. Costs a Slack call only when something
    # actually changes, which on most nights is nothing.
    try:
        got = post.reconcile_pins([channel], today=day, dry_run=False)
        r = got.get(channel) or {}
        if r.get("pinned") or r.get("unpinned"):
            print("Pins: +%d / -%d" % (len(r["pinned"]), len(r["unpinned"])))
    except Exception as e:                    # noqa: BLE001 — never costs the post
        print(f"pin reconcile failed: {type(e).__name__}: {str(e)[:160]}")


def _scorecard_if_due(o: dict, channel: str, day: dt.date) -> None:
    """Raf 10/9: the ad scorecard, after the evening threads (config
    SCORECARD_WEEKDAYS). Once per day; a failure is retried on the next tick
    and never costs the threads."""
    from automations.ad_photo_threads import scorecard
    if not scorecard.due(o, day) or scorecard.done(channel, day):
        return
    try:
        scorecard.publish(day, channel, o["owner"])
        print(f"Scorecard posted ({day}).")
    except Exception as e:                    # noqa: BLE001
        print(f"scorecard failed: {type(e).__name__}: {str(e)[:200]}")


def _disqualified_if_due(o: dict, channel: str, day: dt.date, now: dt.datetime,
                         cache: Optional[dict] = None) -> None:
    """Raf + Maddie 12/29: the day's disqualified, and Friday the week's. A
    failure is retried on the next tick and never costs the threads."""
    from automations.ad_photo_threads import disqualified
    try:
        for line in disqualified.if_due(o, channel, day, now, cache=cache):
            print(f"Disqualified posted ({day}) {line}")
    except Exception as e:                    # noqa: BLE001
        print(f"disqualified post failed: {type(e).__name__}: {str(e)[:200]}")


def _scorecard_sheet_if_due(o: dict, day: dt.date) -> None:
    """Raf 10/10: the scorecard as a tab in his All in One (config
    "scorecard_book" / SCORECARD_TAB), rewritten once every posting night.
    Not tied to the Slack post's days: the tab is always this week + month."""
    book = o.get("scorecard_book")
    if not book:
        return
    from automations.ad_photo_threads import config, scorecard
    tab = o.get("scorecard_tab") or config.SCORECARD_TAB
    if scorecard.sheet_done(book, day, tab):
        return
    try:
        url = scorecard.write_sheet(scorecard.build(day), o["owner"], book, tab)
        scorecard.mark_sheet_done(book, day, tab)
        print(f"Scorecard tab written ({day}): {url}")
    except Exception as e:                    # noqa: BLE001 — retried next tick
        print(f"scorecard tab failed: {type(e).__name__}: {str(e)[:200]}")


def main(argv=None) -> int:
    # This job runs every 30 min on the Lucys and pulls its own code first, so
    # it is the ride for a Lucy restarting its OWN stalled queue reader
    # (2026-10-20: Lucy 1's queue died at 17:56 and the fix needed a person).
    # Best-effort; never touches this report's own work.
    try:
        from automations.day_orchestrator.queue_selfheal import kick_if_stale
        kick_if_stale()
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--office", default=None,
                    help="Which office (config.OFFICES key: rafael, carlos, ...). "
                         "Default rafael; with --nightly, default every live office.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Preview only.")
    mode.add_argument("--post", action="store_true",
                      help="Post to Slack (needs --channel).")
    mode.add_argument("--add-photo", metavar="NAMES",
                      help="Comma-separated sheet names: add their photo to the "
                           "ad's thread already posted in the live channel.")
    mode.add_argument("--add-notes", action="store_true",
                      help="Edit the day's replies already posted in the live "
                           "channel to add the interviewers' descriptions.")
    mode.add_argument("--watch", metavar="NAMES",
                      help="Comma-separated sheet names to re-check for a late "
                           "photo on the next nights (days before the watch).")
    mode.add_argument("--retire-channel", metavar="CHANNEL_ID",
                      help="Delete the threads this report posted in CHANNEL_ID "
                           "(headers, Lucy's replies, their photos) and forget "
                           "that channel. People's own replies are kept.")
    mode.add_argument("--retire-week", metavar="MONDAY",
                      help="Delete that week's weekly threads in the live "
                           "channel (or --channel) that nobody else wrote in "
                           "and that aren't the ads' current threads. With "
                           "--dry-run-notes: say only.")
    mode.add_argument("--drop-thread", metavar="THREAD_TS",
                      help="Delete a thread Lucy opened by mistake (a typo "
                           "ad, folded into the real one with an alias) in the "
                           "live channel (or --channel) and forget it. Kept if "
                           "a person wrote in it. Several: comma-separated. "
                           "With --dry-run-notes: say only.")
    mode.add_argument("--compare-crop", metavar="USER_ID",
                      help="Trial: DM USER_ID the day's cached crops next to "
                           "the cheaper model's (crop.CHEAP_MODEL). --max-ads = "
                           "how many (default 15). Posts nothing in channels.")
    mode.add_argument("--unmerge", metavar="AD_TITLE",
                      help="Undo a wrong --merge-dups move of AD_TITLE: delete "
                           "the moved replies (--reply-ts) and post its days "
                           "again in a thread of its own.")
    mode.add_argument("--pins", "--pin-backfill", action="store_true",
                      dest="pins",
                      help="Make the pins match the ads we're running: pin a "
                           "thread that had a 1st round recently, unpin one "
                           "that has gone quiet (config.STALE_PIN_DAYS). "
                           "Unpinning never deletes the thread. Lists what it "
                           "would do and touches nothing unless you add "
                           "--apply.")
    mode.add_argument("--merge-dups", action="store_true",
                      help="Fold this week's duplicate threads (an ad title "
                           "pasted without its first words) into the real one "
                           "in the live channel. With --dry-run-notes: say only.")
    mode.add_argument("--weekly-sample", metavar="MONDAYS",
                      help="Carlos's weekly layout (10/5) as extra 'SAMPLE' "
                           "threads in the office's live channel (or --channel / "
                           "--dm): comma-separated Mondays, oldest first. "
                           "--max-ads = how many ads (default 3). Never pins.")
    mode.add_argument("--redo-weekly", action="store_true",
                      help="Rewrite the office's ad threads in the weekly layout "
                           "(Carlos 10/7): Lucy's daily replies out, one block per "
                           "week back in, same threads. --date = through, --since "
                           "= first day. The nightly goes weekly for that channel after.")
    mode.add_argument("--add-to-week", metavar="NAMES",
                      help="Comma-separated sheet names of --date, weekly layout: re-post "
                           "just that week's block in the thread their ad already has. "
                           "Never opens a thread. Lists only unless you add --apply.")
    mode.add_argument("--remember-ads", action="store_true",
                      help="Once per office (Eve 12/24): read every day from --since (default "
                           "the channel's first) to --date and keep the ad of the people the "
                           "sheet doesn't give one for, so the totals count them. Posts "
                           "nothing. Only counts unless --apply.")
    mode.add_argument("--fix-totals", action="store_true",
                      help="Correct the 'Total stats for this ad' numbers on this "
                           "week's posted messages, in place. Lists only unless --apply.")
    mode.add_argument("--mark-status", action="store_true",
                      help="Put the live ✅ / closed ❌ mark on every ad title in "
                           "the office's weekly channel now, and pin only the ✅ "
                           "threads (the nightly keeps "
                           "it up for config.STATUS_MARK_OFFICES). Lists only "
                           "unless you add --apply.")
    ap.add_argument("--since", help="With --redo-weekly: first day YYYY-MM-DD "
                                    "(default: the channel's first posted day).")
    mode.add_argument("--scorecard", action="store_true",
                      help="Raf 10/9: the ad scorecard PNG (week + month). Posts only "
                           "with --dm / --channel; otherwise saves it and prints the text.")
    ap.add_argument("--sheet-tab", metavar="TAB",
                    help="With --scorecard: also write it into this tab of the "
                         "office's scorecard_book (e.g. 'Ad Scorecard').")
    mode.add_argument("--disqualified", choices=("daily", "weekly"),
                      help="Raf 12/29: the disqualified of --date (or its week through "
                           "--date) for --office. Prints only; --dm / --channel posts a sample.")
    mode.add_argument("--audit", action="store_true",
                      help="1st Round Audit for --office on --date (default today): "
                           "prints what's missing; with --dm / --channel posts it.")
    mode.add_argument("--appearance-tick", action="store_true",
                      help="The interviewer appearance check's own hourly tick "
                           "(deploy/interviewer_appearance.sh on Lucy 3, NOT Lucy 1: "
                           "Megan asked for nothing more on Lucy 1). Every office "
                           "in config.APPEARANCE_OFFICES, new screenshots only.")
    mode.add_argument("--appearance", action="store_true",
                      help="Megan 12/1: interviewer appearance check for --office on "
                           "--date (appearance.py). Prints only; --test-dm posts it in "
                           "#interviewers-compliance (office thread); --dm USER(S) to whoever you name.")
    mode.add_argument("--appstream-ads", action="store_true",
                      help="Look up, on AppStream, the ad each blank-title 1st round "
                           "of --office applied to (appstream_ads.py). Prints only; "
                           "--apply keeps what it found for the threads.")
    ap.add_argument("--names", help="With --appstream-ads: only these sheet names (comma-separated).")
    ap.add_argument("--limit", type=int, help="With --appstream-ads: look up at most N.")
    ap.add_argument("--lookback", type=int, help="With --appstream-ads: days back (default 7).")
    ap.add_argument("--redo", action="store_true",
                    help="With --appstream-ads: look again at the ones already looked up and not found.")
    mode.add_argument("--retag-no-ad", action="store_true",
                      help="Once (Eve 11/5): say this office's open no-ad names again as one "
                           "reply tagging the channel. Lists only unless --apply.")
    mode.add_argument("--tidy-no-ad", action="store_true",
                      help="Once (Eve 11/5): take the crossed-out names off the pinned "
                           "no-ad threads. Lists only unless --apply.")
    mode.add_argument("--only-no-ad", metavar="REPLY_TS",
                      help="Edit ONE of Lucy's no-ad replies (--office) to show only "
                           "--names YYYY-MM-DD:name,... Prints only unless --apply.")
    mode.add_argument("--place-orphans", action="store_true",
                      help="Open names of the no-ad thread from a closed week whose ad is known "
                           "now: list them (--apply: post them in their thread, cross them out). "
                           "--office all = every live office.")
    mode.add_argument("--sweep-old-notes", action="store_true",
                      help="Once (Eve 10/30): the old @channel no-ad notes of --office "
                           "(or all): landed people into their thread, the rest into "
                           "the pinned no-ad thread, then the notes deleted. Prints "
                           "only; --apply does it. --since = first day (default 10/14).")
    mode.add_argument("--channel-audit", action="store_true",
                      help="The Indeed photos channel audit by hand, from Lucy: "
                           "prints the days marked sent, then DMs Eve the last "
                           "posting day (or --date) whether or not it's marked.")
    mode.add_argument("--nightly", action="store_true",
                      help="The scheduled tick: post today to the live channel "
                           "once it's past config.POST_AFTER_CT; otherwise no-op.")
    ap.add_argument("--dry-run-notes", action="store_true",
                    help="With --add-notes: say what would be edited, edit nothing.")
    ap.add_argument("--channel", help="Slack channel id to post into.")
    ap.add_argument("--apply", action="store_true",
                    help="With --pins: really pin/unpin. Without it the "
                         "pass only lists what it would change.")
    ap.add_argument("--reply-ts", help="With --unmerge: the moved replies' ts, comma-separated.")
    ap.add_argument("--redo-day", action="store_true",
                    help="with --appearance --test-dm: delete Lucy's posts of --date "
                         "in the office's #interviewers-compliance thread and post "
                         "the day again in the current format")
    ap.add_argument("--all-shots", action="store_true",
                    help="with --appearance: check every screenshot of --date, not "
                         "one per interviewer (a check that failed, run again)")
    ap.add_argument("--test-dm", action="store_true",
                    help="Post into the test group DM (config.TEST_DM_USERS + Lucy).")
    ap.add_argument("--dm", metavar="USER_IDS",
                    help="Preview into a DM with these Slack ids (comma-separated), "
                         "e.g. --dm U088E2KJEV8 for Eve alone. Tagged [PILOT].")
    ap.add_argument("--sample-name", default="SAMPLE",
                    help='With --weekly-sample: the thread header prefix, e.g. "SAMPLE 2".')
    ap.add_argument("--max-ads", type=int,
                    help="Post only the N biggest ads that have photos (a sample).")
    ap.add_argument("--crop-model",
                    help="With --compare-crop: the model to try (default "
                         "crop.CHEAP_MODEL), e.g. claude-sonnet-5.")
    ap.add_argument("--no-crop", action="store_true",
                    help="Post the screenshots whole instead of cut down to "
                         "the ad's own candidates.")
    ap.add_argument("--no-images", action="store_true",
                    help="Text summary only; skip downloading the screenshots.")
    ap.add_argument("--slots-from-appstream", action="store_true",
                    help="TRIAL (Tre 12/10): time+photo replies take their people "
                         "from AppStream's calendar. Use with --dry-run.")
    ap.add_argument("--linkedin", metavar="FILE",
                    help="LinkedIn call-list candidates' 1st-round photos in one "
                         "thread (linkedin.py). With --dry-run prints; with --post --dm (sample) or --channel posts.")
    ap.add_argument("--thread-ts",
                    help="With --linkedin --post: add the week as a new block "
                         "inside this existing thread instead of opening one.")
    ap.add_argument("--show-posts", action="store_true",
                    help="With --dry-run: print the exact Slack text per ad.")
    a = ap.parse_args(argv)
    if a.linkedin:
        from automations.ad_photo_threads import linkedin
        print("\nLinkedIn:", linkedin.run(
            a.linkedin, users=a.dm if a.post else None,
            channel=a.channel if a.post else None,
            thread_ts=a.thread_ts if a.post else None))
        return 0
    if a.post and not (a.channel or a.test_dm or a.dm):
        ap.error("--post needs --channel, --test-dm or --dm")
    if a.channel_audit:
        from automations.ad_photo_threads import channel_audit
        channel_audit.main(["--state"])
        return channel_audit.main((["--date", a.date] if a.date else []) + ["--dm"])
    if a.nightly:
        day = dt.date.fromisoformat(a.date) if a.date else None
        return nightly(day, explicit_date=bool(a.date), only=a.office)
    if a.appstream_ads:
        from automations.ad_photo_threads import appstream_ads, config
        day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()
        names = [n for n in (a.names or "").split(",") if n.strip()] or None
        # Eve 10/27: "--office all" = every live office in one pass (the
        # no-ad notes come from several channels, not one).
        keys = ([o["key"] for o in config.OFFICES if o.get("live")]
                if a.office == "all" else [a.office or "rafael"])
        for k in keys:
            try:
                print(appstream_ads.run(k, day, names=names, apply=a.apply,
                                        limit=a.limit, lookback=a.lookback, redo=a.redo))
            except Exception as e:            # noqa: BLE001 -- one office never stops the rest
                print(f"[appstream ads] {k}: failed: {type(e).__name__}: {str(e)[:200]}")
        return 0
    if a.retag_no_ad:
        from automations.ad_photo_threads import config, unthreaded
        day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()
        o = config.office(a.office)
        for ln in unthreaded.retag(day, o["live_channel"], apply=a.apply):
            print(f"[{a.office}] {ln}")
        print("retag done" + ("" if a.apply else " (nothing changed: no --apply)"))
        return 0
    if a.tidy_no_ad:
        from automations.ad_photo_threads import config, unthreaded
        keys = ([o["key"] for o in config.OFFICES if o.get("live")]
                if a.office in (None, "all") else [a.office])
        for k in keys:
            o = config.office(k)
            try:
                for rts, what in unthreaded.tidy(o["live_channel"], apply=a.apply).items():
                    print(f"[{k}] {rts}: {what}")
            except Exception as e:            # noqa: BLE001 -- one office never stops the rest
                print(f"[{k}] failed: {type(e).__name__}: {str(e)[:200]}")
        print("tidy done" + ("" if a.apply else " (nothing changed: no --apply)"))
        return 0
    if a.only_no_ad:
        from automations.ad_photo_threads import config, unthreaded
        o = config.office(a.office)
        config.use(o)
        keep = [n.strip().lower().replace(":", "|", 1)
                for n in (a.names or "").split(",") if n.strip()]
        if not keep:
            raise SystemExit("--only-no-ad needs --names YYYY-MM-DD:name,...")
        print(unthreaded.only(o["live_channel"], a.only_no_ad, keep, apply=a.apply))
        print("only-no-ad " + ("applied" if a.apply else "(nothing changed: no --apply)"))
        return 0
    if a.place_orphans:
        from automations.ad_photo_threads import config, unthreaded
        day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()
        keys = ([o["key"] for o in config.OFFICES if o.get("live")]
                if a.office in (None, "all") else [a.office])
        for k in keys:
            o = config.office(k)
            config.use(o)
            try:
                for who, what in unthreaded.place_found(day, o["live_channel"], apply=a.apply,
                                                        crop=not a.no_crop).items():
                    print(f"[{k}] {who}: {what}")
            except Exception as e:            # noqa: BLE001 -- one office never stops the rest
                print(f"[{k}] failed: {type(e).__name__}: {str(e)[:200]}")
        return 0
    if a.sweep_old_notes:
        from automations.ad_photo_threads import appstream_ads, config, unthreaded
        day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()
        since = dt.date.fromisoformat(a.since or "2026-10-14")
        keys = ([o["key"] for o in config.OFFICES if o.get("live")]
                if a.office in (None, "all") else [a.office])
        for k in keys:
            o = config.office(k)
            config.use(o)
            print(f"\n=== {o['owner']} ({k})")
            try:
                cache: dict = {}
                if a.apply and config.appstream_ads_on(k):
                    print(appstream_ads.run(k, day, apply=True, debug=False,
                                            lookback=(day - since).days,
                                            redo=True, cache=cache))
                    config.use(o)
                got = unthreaded.sweep_old(day, o["live_channel"],
                                           title_only=bool(o.get("title_only")),
                                           since=since, apply=a.apply, cache=cache)
                print(f"old notes: {got['notes']} | named in them: {got['named']}")
                for who, what in got["placed"].items():
                    print(f"  landed  {who}: {what}")
                for who in got["no_ad"]:
                    print(f"  no ad   {who}")
                if a.apply:
                    print(f"no-ad thread: {got['thread']['new']} added | "
                          f"notes deleted: {got['deleted']}")
            except Exception as e:            # noqa: BLE001 -- one office never stops the rest
                print(f"  failed: {type(e).__name__}: {str(e)[:200]}")
        return 0
    if a.redo_weekly and a.office == "all":
        return redo_all(dt.date.fromisoformat(a.date) if a.date else collect.central_today(),
                        crop=not a.no_crop)
    if a.mark_status and a.office == "all":
        day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()
        return mark_all(day, a.apply)
    from automations.ad_photo_threads import config
    # "all" = every office, only for --appearance --test-dm (each one is used below).
    config.SLOTS_TRIAL = bool(getattr(a, "slots_from_appstream", False))
    config.use(config.office("rafael" if a.office in (None, "all") else a.office))
    day = dt.date.fromisoformat(a.date) if a.date else collect.central_today()

    if a.audit:
        from automations.ad_photo_threads import audit
        o = config.office(a.office or "rafael")
        if a.dm or a.channel:
            to = a.channel or "preview"
            print("Posted to:", audit.if_due(o, dt.datetime.now(), force_day=day, to=to))
        else:
            print(audit.run(o, day)["text"] or "All done.")
        return 0
    if a.appearance_tick:
        from automations.ad_photo_threads import appearance
        failed = 0
        ran, errors = {}, []
        for o in config.OFFICES:
            # APPEARANCE_OFFICES alone decides (Camila 12/4): Miguel has no
            # Indeed photo threads (`live` False) but gets the look check.
            if not config.appearance_on(o["key"]):
                continue
            try:
                got = appearance.if_due(o, dt.datetime.now(ZoneInfo(config.office_zone(o))))
                print(f"[{o['key']}] appearance: {got}")
                if got is not None:
                    ran[o["key"]] = got
            except Exception as e:            # noqa: BLE001 -- next office still runs
                failed += 1
                errors.append((o["key"], f"{type(e).__name__}: {str(e)[:150]}"))
                print(f"[{o['key']}] appearance FAILED: {type(e).__name__}: {str(e)[:300]}")
        # Eve 12/8: every tick, a ✅ on a warning takes it out of the thread.
        try:
            print("appearance ok-reaction cleared:", appearance.sweep_ok())
        except Exception as e:                # noqa: BLE001
            print(f"appearance ok-reaction sweep FAILED: {type(e).__name__}: {str(e)[:200]}")
        # Eve 12/9: last week's threads come off the pins for EVERY office.
        try:
            print("appearance unpinned old weeks:", appearance.unpin_old_weeks())
        except Exception as e:                # noqa: BLE001
            print(f"appearance unpin FAILED: {type(e).__name__}: {str(e)[:200]}")
        if appearance.reminder_due(dt.datetime.now(ZoneInfo("America/Chicago"))):
            try:
                cl = collect._client()
                dm = cl.conversations_open(users=appearance.ALERT_TO)["channel"]["id"]
                cl.chat_postMessage(channel=dm, text=config.APPEARANCE_REMINDER_TEXT)
                print("reminder DM sent to Eve")
            except Exception as e:            # noqa: BLE001
                print(f"reminder DM FAILED: {type(e).__name__}: {str(e)[:200]}")
        msg = appearance.tick_alert(ran, errors)
        if msg:
            try:
                cl = collect._client()
                dm = cl.conversations_open(users=appearance.ALERT_TO)["channel"]["id"]
                cl.chat_postMessage(channel=dm, text=msg)
                print("alert DM sent to Eve")
            except Exception as e:            # noqa: BLE001
                print(f"alert DM FAILED: {type(e).__name__}: {str(e)[:200]}")
        return 1 if failed else 0
    if a.appearance:
        from automations.ad_photo_threads import appearance
        if a.office == "all" and a.test_dm:
            # Re-run a missed day for every office that's on (12/8: both slots
            # read 0 rows). Into each office's thread, no lock.
            for o in config.OFFICES:
                if not config.appearance_on(o["key"]):
                    continue
                try:
                    print(f"[{o['key']}]", appearance.run(o, day, to="test"))
                except Exception as e:        # noqa: BLE001
                    print(f"[{o['key']}] FAILED: {type(e).__name__}: {str(e)[:300]}")
            return 0
        o = config.office(a.office or "rafael")
        if a.redo_day:
            print(f"deleted {appearance.redo_day(o, day)} message(s) of {day}")
        print(appearance.run(o, day, to="preview" if a.dm else ("test" if a.test_dm else None),
                             preview_to=a.dm.split(",") if a.dm else None,
                             all_shots=a.all_shots))
        return 0
    if a.disqualified:
        from automations.ad_photo_threads import disqualified
        cl = collect._client()
        reports = disqualified.read(a.disqualified, day, cl=cl)
        if a.dm or a.channel:
            channel = a.channel or cl.conversations_open(users=a.dm)["channel"]["id"]
            print("Disqualified sample:", disqualified.publish(
                a.disqualified, day, reports, channel, cl=cl, crop=not a.no_crop,
                record=False))
        else:
            print(disqualified.preview(a.disqualified, day, reports))
        return 0
    if a.scorecard:
        from automations.ad_photo_threads import scorecard
        owner = config.office(a.office or "rafael")["owner"]
        if a.dm or a.channel:
            channel = a.channel or collect._client().conversations_open(
                users=a.dm)["channel"]["id"]
            print("Scorecard posted:", scorecard.publish(day, channel, owner, record=False))
        else:
            msg, png = scorecard.make(day, owner)
            print(msg)
            print("PNG:", png)
        if a.sheet_tab:
            book = config.office(a.office or "rafael").get("scorecard_book")
            if not book:
                print("This office has no scorecard_book in config.")
                return 1
            print("Tab:", scorecard.write_sheet(scorecard.build(day), owner, book,
                                                a.sheet_tab))
        return 0
    if a.weekly_sample:
        from automations.ad_photo_threads import weekly
        mondays = [dt.date.fromisoformat(m.strip())
                   for m in a.weekly_sample.split(",") if m.strip()]
        channel = a.channel or config.LIVE_CHANNEL_ID
        if a.dm:
            channel = collect._client().conversations_open(users=a.dm)["channel"]["id"]
        print("Weekly sample:", weekly.sample(
            mondays, channel, max_ads=a.max_ads or 3,
            crop=not a.no_crop, name=a.sample_name))
        return 0
    if a.remember_ads:
        from automations.ad_photo_threads import post, weekly
        channel = a.channel or config.LIVE_CHANNEL_ID
        since = dt.date.fromisoformat(
            a.since or (post._load_state().get(channel) or {}).get("since") or config.THREADS_SINCE)
        cl, cache = collect._client(), {}
        reports = [collect.build(d, cl=cl, cache=cache, other_photos=False)
                   for d in weekly.posting_days(since, day)]
        found = weekly.placed_ads(reports)
        print(f"{len(found)} people placed without a readable sheet title, {since} -> {day}")
        if a.apply:
            weekly.remember_ads(reports, channel)
        print("kept" if a.apply else "(nothing kept: no --apply)")
        return 0
    if a.add_to_week:
        from automations.ad_photo_threads import weekly
        channel = a.channel or config.LIVE_CHANNEL_ID
        if not weekly.is_weekly(channel):
            print("This channel is not in the weekly layout: use --add-photo.")
            return 1
        names = [n.strip() for n in a.add_to_week.split(",") if n.strip()]
        got = weekly.add_to_week(names, day, channel, apply=a.apply, crop=not a.no_crop)
        for name, what in got.items():
            print(f"{name}: {what}")
        return 1 if any(w.startswith("FAILED") for w in got.values()) else 0
    if a.redo_weekly:
        from automations.ad_photo_threads import weekly
        print(f"Redo weekly — {config.office(a.office or 'rafael')['owner']} through {day}")
        got = weekly.redo_channel(
            a.channel or config.LIVE_CHANNEL_ID, day,
            since=dt.date.fromisoformat(a.since) if a.since else None,
            crop=not a.no_crop)
        print("Redo weekly:", {k: v for k, v in got.items() if k != "untouched"})
        for t in got["untouched"]:
            print(f"  untouched (old layout kept): {t}")
        # Eve 10/22: a freshly loaded channel got its threads with no ✅/❌ —
        # the mark only came from the nightly, which skips offices not live yet.
        if config.marks_on(a.office or "rafael"):
            return mark_all(day, True, a.channel or config.LIVE_CHANNEL_ID)
        return 0
    if a.fix_totals:
        from automations.ad_photo_threads import weekly
        if a.office == "all":
            print("--fix-totals goes one office at a time.")
            return 1
        got = weekly.fix_totals(day, a.channel or config.LIVE_CHANNEL_ID, apply=a.apply)
        for title, what in got.items():
            print(f"  {title}: {what}")
        print(f"{len(got)} total(s) {'fixed' if a.apply else 'to fix -- add --apply'}")
        return 1 if any(w.startswith("FAILED") for w in got.values()) else 0
    if a.mark_status:
        return mark_all(day, a.apply, a.channel or config.LIVE_CHANNEL_ID)
    if a.add_photo or a.add_notes or a.unmerge or a.merge_dups or a.watch:
        from automations.ad_photo_threads import weekly
        if weekly.is_weekly(a.channel or config.LIVE_CHANNEL_ID):
            print("This channel is in the weekly layout: the evening refresh "
                  "re-posts the week (late photos and notes included). A "
                  "duplicate thread: add an alias, then --redo-weekly.")
            return 1
    if a.watch:
        from automations.ad_photo_threads import config, post
        names = [n.strip() for n in a.watch.split(",") if n.strip()]
        print("Watching:", post.watch(config.LIVE_CHANNEL_ID, day, names))
        return 0
    if a.retire_channel:
        from automations.ad_photo_threads import post
        print("Retired:", post.retire_channel(a.retire_channel))
        return 0
    if a.retire_week:
        from automations.ad_photo_threads import post
        print("Retired week:", post.retire_week(
            a.channel or config.LIVE_CHANNEL_ID,
            dt.date.fromisoformat(a.retire_week), dry_run=a.dry_run_notes))
        return 0
    if a.drop_thread:
        from automations.ad_photo_threads import post
        # Kash 12/11: several at once, comma-separated (one queue run).
        for ts in [t.strip() for t in a.drop_thread.split(",") if t.strip()]:
            print(f"Dropped thread {ts}:", post.drop_thread(
                a.channel or config.LIVE_CHANNEL_ID, ts,
                dry_run=a.dry_run_notes))
        return 0
    if a.unmerge:
        from automations.ad_photo_threads import config, post
        ts = [t.strip() for t in (a.reply_ts or "").split(",") if t.strip()]
        print("Unmerge:", post.unmerge(a.channel or config.LIVE_CHANNEL_ID,
                                       a.unmerge, ts))
        return 0
    if a.pins:
        from automations.ad_photo_threads import post
        got = post.reconcile_pins([a.channel] if a.channel else None,
                                  today=day, dry_run=not a.apply)
        verb = ("PINNED", "UNPINNED") if a.apply else ("WOULD PIN", "WOULD UNPIN")
        np = sum(len(r["pinned"]) for r in got.values())
        nu = sum(len(r["unpinned"]) for r in got.values())
        for ch, r in sorted(got.items()):
            if not (r["pinned"] or r["unpinned"] or r["failed"]):
                continue
            print("\n%s  [%s]" % (ch, r["bucket"] or "-"))
            for t in r["pinned"]:
                print("  %-11s %s" % (verb[0], t))
            for t in r["unpinned"]:
                print("  %-11s %s" % (verb[1], t))
            for t, err in sorted(r["failed"].items()):
                print("  %-11s %s: %s" % ("FAILED", t, err))
        print("\n%s: %d to pin, %d to unpin, across %d channel(s)"
              % ("Done" if a.apply else "Would change", np, nu, len(got)))
        if not np and not nu:
            print("Pins already match the ads that are running. Nothing to do.")
        elif not a.apply:
            print("Nothing was changed and nothing was saved. "
                  "Re-run with --pins --apply to do it.")
        return 0
    if a.merge_dups:
        from automations.ad_photo_threads import config, post
        got = post.merge_dups(a.channel or config.LIVE_CHANNEL_ID, day,
                              dry_run=a.dry_run_notes)
        print("Merge duplicates:", len(got) or "none this week")
        for name, what in got.items():
            print(f"  {name}: {what}")
        return 0
    rep = collect.build(day)
    print(summary(rep))
    if a.compare_crop:
        from automations.ad_photo_threads import crop
        print("Crop trial:", crop.compare(rep, a.compare_crop, limit=a.max_ads or 15,
                                          model=a.crop_model or crop.CHEAP_MODEL))
        return 0
    if a.add_photo:
        from automations.ad_photo_threads import config, post
        names = [n.strip() for n in a.add_photo.split(",") if n.strip()]
        print("\nAdd photo:", post.add_photos(rep, config.LIVE_CHANNEL_ID, names))
        return 0
    if a.add_notes:
        from automations.ad_photo_threads import config, post
        got = post.add_notes(rep, a.channel or config.LIVE_CHANNEL_ID,
                             dry_run=a.dry_run_notes)
        print("\nAdd notes:")
        for k, v in got.items():
            print(f"  {k}: {v}")
        return 0
    if a.post:
        from automations.ad_photo_threads import post
        channel = a.channel
        pilot = bool(a.test_dm or a.dm)
        if pilot:
            from automations.ad_photo_threads import config
            users = a.dm or ",".join(config.TEST_DM_USERS)
            r = collect._client().conversations_open(users=users)
            channel = r["channel"]["id"]
            post.forget_channel(channel)      # a preview always posts fresh
            print(f"\nPreview DM: {channel}")
        print("\nPosted:", post.publish(rep, channel, pilot=pilot,
                                         max_ads=a.max_ads))
        return 0
    if a.show_posts:
        from automations.ad_photo_threads import post
        for item in post.plan(rep):
            print(f"\n=== thread: {item['title']}  ({len(item['images'])} photos)")
            print(item["text"])
        return 0
    if not a.no_images:
        page = preview_html(rep, REPO / "output" / "ad_photo_threads" / day.isoformat())
        print(f"\nPreview: {page}")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
