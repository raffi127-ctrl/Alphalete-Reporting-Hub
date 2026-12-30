"""Disqualified posts for the Indeed photos channels (Raf + Maddie 2026-12-29:
"a 'disqualified' daily post on the 'indeed photos' channels + a 'weekly
disqualified' post thread so its easier for us to look through the
disqualified folks").

Same format as the ad threads (Eve 12/29): the header is just the title in
bold; inside, the people + photos, then the numbers.

  daily   after the evening threads: one post "Disqualified · Monday 12/28";
          inside its thread, one reply per ad.
  weekly  Friday, after that day's daily: "Weekly Disqualified · WE 1.3", the
          whole week in one thread, each person with their day. It re-reads the
          week, so someone marked late on Tuesday is in it.

Who: Qualify = "Disqualify" (we said no). "Disqualify - Declined" (they said
no) and people with no verdict stay out, the same split the ad threads count
as DQ vs Declined. A person whose ad isn't known is listed too, under
"Ad not known". Interviews but nobody disqualified: the post still goes up,
saying so (Eve 12/29). No interviews at all (a holiday): no post. Nobody with
a check or an X (an office that only gives stars): no post either, since "no
disqualifieds" would be a guess (Eve 12/30).

The sheet's Reasons column is left out on purpose. The interviewer's own note
is shown, as it already is in the ad threads.

Pins (Eve 12/29): the newest weekly and the two newest dailies stay pinned;
the one they push out is unpinned, never deleted (keep_pins).

State: state.json[channel]["disqualified"]["d:2026-12-28" / "w:2026-12-28"] =
{"ts", "done"}. The header's ts is saved before the photos go up, so a post
that died halfway is cleared and finished in the same thread, never doubled.

Python 3.9-safe (runs on the mini): no runtime `X | Y`, no 3.10+ syntax.
"""
from __future__ import annotations

import datetime as dt
import re
import tempfile
from typing import Dict, List, Optional, Tuple

from automations.ad_photo_threads import collect, config, post, weekly

DAILY, WEEKLY = "daily", "weekly"
NO_AD = "Ad not known"
PINNED = {DAILY: 2, WEEKLY: 1}
PIN_LOOKBACK_DAYS = 28        # how far back a pinned one is looked for
KEEP = 60                       # state entries kept per channel
# A Friday with no 1st rounds (a holiday) still closes its week, from this hour
# of the office's clock; before it, the sheet may just not be filled in yet.
EMPTY_FRIDAY_HOUR = 18
Pair = Tuple[dt.date, collect.Candidate]


# The thread only has a ❌, never "Disqualify - Declined": for someone read off
# Slack the note is what tells "they said no" from "we said no".
_THEY_LEFT = re.compile(r"\bdeclin|\bnot\s+interested\b|\bhop(?:ped)?\s*off\b", re.I)


def is_dq(c: collect.Candidate) -> bool:
    if not (c.qualify or "").strip().lower().startswith("disqual") or weekly.declined(c):
        return False
    off_slack = c.unlisted or c.slot_ts or config.ROWS_FROM_SLACK
    return not (off_slack and any(_THEY_LEFT.search(n) for n in c.notes))


def has_verdicts(reports: List[collect.DayReport]) -> bool:
    """Did the interviewers mark anyone, yes or no? Stars alone don't say."""
    return any((c.qualify or "").strip() for r in reports for c in r.candidates)


def by_ad(reports: List[collect.DayReport]) -> List[dict]:
    """The disqualified, one entry per ad, most people first, unknown ad last."""
    groups: Dict[str, List[Pair]] = {}
    titles: Dict[str, str] = {}
    for rep in reports:
        for c in rep.candidates:
            if is_dq(c):
                key = c.ad or ""
                groups.setdefault(key, []).append((rep.day, c))
                titles[key] = rep.book.display(key) if key else NO_AD
    keys = sorted(groups, key=lambda k: (not k, -len(groups[k])))
    return [{"title": titles[k], "pairs": groups[k],
             "cands": [c for _, c in groups[k]],
             "shots": post._shots([c for _, c in groups[k]])} for k in keys]


def _when(kind: str, day: dt.date) -> str:
    if kind == WEEKLY:
        return weekly.week_tag(post.week_monday(day))
    return f"{weekly.DAY_NAMES[day.weekday()]} {day.month}/{day.day}"


def header(kind: str, day: dt.date, nobody: bool = False) -> str:
    none = f" -- no disqualifieds {'this week' if kind == WEEKLY else 'today'}" if nobody else ""
    return f"*{'Weekly ' if kind == WEEKLY else ''}Disqualified · {_when(kind, day)}{none}*"


def stats_text(kind: str, day: dt.date, reports: List[collect.DayReport]) -> str:
    """The numbers that close the thread, like the ones under an ad's photos."""
    everyone = [c for rep in reports for c in rep.candidates]
    n = post.day_stats(everyone)["n"]
    dq = sum(1 for c in everyone if is_dq(c))
    return (f"*{'Week' if kind == WEEKLY else 'Day'} total · {_when(kind, day)}*\n"
            f"👥 People seen: *{n}*\n"
            f"❌ Disqualified: *{dq}*" + (f" ({100.0 * dq / n:.0f}%)" if n else ""))


def ad_text(item: dict, show_day: bool, missing: Optional[List[str]] = None) -> str:
    lines = [f"*{item['title']}* ({len(item['pairs'])})"]
    for d, c in item["pairs"]:
        bits = [c.name, post._stars(c.stars), c.interviewer,
                f"{d:%a} {d.month}/{d.day}" if show_day else ""]
        lines.append("❌ " + " · ".join(b for b in bits if b))
        lines += post.note_lines(c)
    no_shot = [c.name for c in item["cands"] if not c.images]
    if no_shot:
        lines.append(f"_No screenshot: {', '.join(no_shot)}_")
    for n in missing or []:
        lines.append(f"_No photo: {n} (name not visible on the Zoom)_")
    return "\n".join(lines)


def preview(kind: str, day: dt.date, reports: List[collect.DayReport]) -> str:
    items = by_ad(reports)
    if not any(r.candidates for r in reports):
        return "No 1st rounds: nothing would be posted."
    out = [header(kind, day, nobody=not items)]
    for i in items:
        out += ["", f"[reply, {len(i['shots'])} screenshot(s)]", ad_text(i, kind == WEEKLY)]
    return "\n".join(out + ["", stats_text(kind, day, reports)])


def _key(kind: str, day: dt.date) -> str:
    return f"w:{post.week_monday(day)}" if kind == WEEKLY else f"d:{day}"


def _entry(channel: str, key: str) -> dict:
    got = post._load_state().get(channel, {}).get("disqualified", {})
    return dict(got.get(key) or {})


def _remember(channel: str, key: str, **kw) -> None:
    state = post._load_state()                  # fresh: publish() saves in between
    book = state.setdefault(channel, {}).setdefault("disqualified", {})
    book.setdefault(key, {}).update(kw)
    for old in sorted(book, key=lambda k: k[2:])[:-KEEP]:
        del book[old]
    post._save_state(state)


def done(channel: str, kind: str, day: dt.date) -> bool:
    return bool(_entry(channel, _key(kind, day)).get("done"))


def publish(kind: str, day: dt.date, reports: List[collect.DayReport], channel: str, *,
            cl=None, crop: bool = True, record: bool = True) -> Dict[str, int]:
    """Post it. `record=False` (a sample): always a new thread, state untouched."""
    from automations.shared.slack_metrics_post import _uploaded_file_id, wait_for_share
    key = _key(kind, day)
    items = by_ad(reports)
    counts = {"people": sum(len(i["pairs"]) for i in items), "ads": len(items), "photos": 0}
    if not any(r.candidates for r in reports):
        if record:
            _remember(channel, key, done=True)
        return counts
    cl = cl or collect._client()
    text = header(kind, day, nobody=not items)
    ts = _entry(channel, key).get("ts") if record else None
    if ts and not post._thread_alive(cl, channel, ts):
        ts = None
    if ts:                                      # died halfway: same thread again
        me = cl.auth_test()["user_id"]
        weekly._delete(cl, channel, weekly._lucy_replies(cl, channel, ts, me))
        cl.chat_update(channel=channel, ts=ts, text=text)
    else:
        ts = cl.chat_postMessage(channel=channel, text=text)["ts"]
        if record:
            _remember(channel, key, ts=ts, done=False)
    for item in items:
        with tempfile.TemporaryDirectory() as tmp:
            uploads, missing = post._uploads(item, tmp, crop)
            body = ad_text(item, kind == WEEKLY, missing)
            if not uploads:
                cl.chat_postMessage(channel=channel, thread_ts=ts, text=body)
            chunks = range(0, len(uploads), post.MAX_FILES_PER_REPLY)
            for i, n in enumerate(chunks):
                comment = body if i == 0 else f"_{item['title']} · photos {i + 1}/{len(chunks)}_"
                r = post.upload_with_retry(
                    cl, channel=channel, thread_ts=ts, initial_comment=comment,
                    file_uploads=uploads[n:n + post.MAX_FILES_PER_REPLY])
                wait_for_share(cl, channel, ts, _uploaded_file_id(r), text=comment)
            counts["photos"] += len(uploads)
    cl.chat_postMessage(channel=channel, thread_ts=ts, text=stats_text(kind, day, reports))
    if record:
        _remember(channel, key, done=True)
    return counts


def keep_pins(channel: str, cl, now: dt.datetime) -> Dict[str, int]:
    """Pin the newest PINNED[kind] threads of each kind, unpin older ones. Read
    off the channel, not the state, so a thread posted by hand counts too. Only
    Lucy's own Disqualified headers are touched."""
    me = cl.auth_test()["user_id"]
    oldest = str((now - dt.timedelta(days=PIN_LOOKBACK_DAYS)).timestamp())
    heads: Dict[str, List[dict]] = {DAILY: [], WEEKLY: []}
    cursor = None
    while True:
        kw = {"channel": channel, "oldest": oldest, "limit": 200}
        if cursor:
            kw["cursor"] = cursor
        r = cl.conversations_history(**kw)
        for m in r.get("messages") or []:
            text = m.get("text") or ""
            if m.get("user") != me:
                continue
            if text.startswith("*Weekly Disqualified · "):
                heads[WEEKLY].append(m)
            elif text.startswith("*Disqualified · "):
                heads[DAILY].append(m)
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    out = {"pinned": 0, "unpinned": 0}
    for kind, msgs in heads.items():
        msgs.sort(key=lambda m: float(m["ts"]), reverse=True)
        for i, m in enumerate(msgs):
            want, is_on = i < PINNED[kind], channel in (m.get("pinned_to") or [])
            if want == is_on:
                continue
            err = post._pin(cl, channel, m["ts"], want)
            if err:
                print(f"  disqualified {'pin' if want else 'unpin'} failed: {err}")
            else:
                out["pinned" if want else "unpinned"] += 1
    return out


def read(kind: str, day: dt.date, *, cl=None, cache: Optional[dict] = None,
         build=None) -> List[collect.DayReport]:
    """The day, or its week through `day`."""
    build = build or collect.build
    cl = cl or collect._client()
    cache = {} if cache is None else cache
    days = weekly.week_days(post.week_monday(day), day) if kind == WEEKLY else [day]
    return [build(d, cl=cl, cache=cache) for d in days]


def if_due(o: dict, channel: str, day: dt.date, now: dt.datetime, *,
           cl=None, cache: Optional[dict] = None, build=None) -> List[str]:
    """The nightly's call, after the evening threads. Returns what it posted.
    A day whose sheet is still empty, or where nobody has a verdict yet, is left
    for the next tick."""
    if not config.disqualified_on(o["key"]):
        return []
    friday = day.weekday() == 4
    want = [k for k in (DAILY, WEEKLY)
            if (k == DAILY or friday) and not done(channel, k, day)]
    if not want:
        return []
    cl = cl or collect._client()
    cache = {} if cache is None else cache
    reports = read(WEEKLY if WEEKLY in want else DAILY, day, cl=cl, cache=cache, build=build)
    today = [r for r in reports if r.day == day]
    empty = not has_verdicts(today)
    unmarked_week = any(r.candidates for r in reports) and not has_verdicts(reports)
    out = []
    for kind in want:
        if unmarked_week or (empty and (kind == DAILY or now.hour < EMPTY_FRIDAY_HOUR)):
            continue
        got = publish(kind, day, today if kind == DAILY else reports, channel, cl=cl)
        out.append(f"{kind}: {got['people']} people, {got['photos']} photo(s)")
    if out:
        try:
            print(f"Disqualified pins: {keep_pins(channel, cl, now)}")
        except Exception as e:                   # noqa: BLE001 — never costs the post
            print(f"disqualified pins failed: {type(e).__name__}: {str(e)[:160]}")
    return out
