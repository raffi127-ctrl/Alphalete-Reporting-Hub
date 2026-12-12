"""Eve 10/21: a 1st round that lands on no ad thread is said out loud.

Khalil's Dallas/Frisco and Denton ads went two weeks without a thread and
nobody knew: his channel keeps only the ads on its list (config._TITLE_ONLY),
and a row with a blank Ad Title goes nowhere in any office.

Eve 10/29: no more @channel note. A blank Ad Title is first looked up on
AppStream for appstream_ads.MAX_TRIES evenings (appstream_ads.py); only the
ones still nowhere after that -- and the ones whose typed Ad Title matches no
ad -- go to ONE pinned thread per channel ("1st rounds with no ad",
state[channel]["unplaced"]), one reply per evening with that evening's new
names. Whoever knows where they go finds them there. Eve 11/5: a name that
later lands on its ad comes off its reply, so only the open ones show; a reply
with nobody left is deleted. Interviews from the last
LOOKBACK_DAYS (today left out: the sheet is still being filled in).
"""
import datetime as dt
from typing import Callable, Dict, List, Optional, Tuple

from automations.ad_photo_threads import collect, config, post

LOOKBACK_DAYS = 7
PLACE_DAYS = 45    # how far back place_found picks up an open name
_blank = collect.blank_title     # a blank title the Call List couldn't fill either

# Eve 10/29: each new reply in the "no ad" thread tags the recruiting team.
# Eve 11/17: only her, in every Indeed channel -- she tries to place the names
# herself first and only then asks Camila / Perla. Don't add them back.
TAG_USERS = [
    "U088E2KJEV8",   # Evelyn (Eve) Sobrino
]

HEADER = ("\U0001F4CC *1st rounds with no ad*\n"
          "Lucy couldn't place these 1st rounds on any ad thread (sheet, Slack, "
          "Call List and AppStream checked for {n} evenings). If you know where "
          "one goes, put the ad in the *Ad Title* column of the interviewers "
          "sheet. Names that later land on their ad come off this list.")


def find(day: dt.date, *, build: Optional[Callable] = None, cl=None,
         cache: Optional[dict] = None,
         lookback: Optional[int] = None,
         today: bool = False) -> List[Tuple[dt.date, "collect.Candidate"]]:
    """(day, candidate) for every interview in the window with no ad. `today`
    = `day` itself too (left out by default: the sheet is still being filled)."""
    build = build or collect.build
    cache = {} if cache is None else cache
    out = []
    for n in range(lookback or LOOKBACK_DAYS, -1 if today else 0, -1):
        d = day - dt.timedelta(days=n)
        if d.weekday() not in config.POST_WEEKDAYS:
            continue
        rep = build(d, cl=cl, cache=cache)
        out += [(d, c) for c in rep.candidates
                if c.ad is None and not c.already and not _blank(c.name)]
    return out


def _key(d: dt.date, c) -> str:
    return f"{d.isoformat()}|{c.name.strip().lower()}"


def still_trying(d: dt.date, c, ch_state: dict, lookup_on: bool) -> bool:
    """A blank Ad Title AppStream hasn't given up on yet: not said yet."""
    if not lookup_on or not collect.lookup_ok(c):
        return False
    from automations.ad_photo_threads import appstream_ads
    return not appstream_ads.gave_up(ch_state, appstream_ads.key(d, c.name))


def line(d: dt.date, c, title_only: bool) -> str:
    """One name in the pinned thread, with why it's there."""
    who = f"{c.name.strip()} ({d.month}/{d.day})"
    if _blank(c.title_raw):
        return f"• {who}: no Ad Title in the sheet, not found on AppStream"
    why = ("not one of this channel's ads (new ad?)" if title_only
           else "doesn't match a running ad (cut off or misspelled?)")
    return f"• {who}: Ad Title \"{c.title_raw.strip()}\" {why}"


def reply_text(day: dt.date, lines: List[str], channel: str = "") -> str:
    tags = ("<!channel>" if channel in config.NO_AD_TAG_CHANNEL
            else " ".join(f"<@{u}>" for u in TAG_USERS))
    return f"{tags} *{day.month}/{day.day}*\n" + "\n".join(lines)


def _struck(text: str) -> str:
    """A line marked as placed (once). Only in the state, no longer on Slack."""
    return text if text.startswith("~") else f"~{text}~ ✅ placed"


def _open_lines(rows: list) -> List[str]:
    return [r[1] for r in rows if not r[1].startswith("~")]


def _rewrite(cl, channel: str, rts: str, rows: list) -> str:
    """Make the reply show only its open names; nobody left, it goes."""
    left = _open_lines(rows)
    if left:
        cl.chat_update(channel=channel, ts=rts,
                       text=reply_text(dt.date.fromisoformat(rows[0][2]), left, channel))
        return "edited"
    try:
        cl.chat_delete(channel=channel, ts=rts)
    except Exception as e:                        # noqa: BLE001 -- already gone is fine
        if "message_not_found" not in str(e):
            raise
    return "deleted"


def _thread(cl, channel: str, slot: dict) -> str:
    """The pinned thread's ts, opening (and pinning) it if it's gone."""
    ts = slot.get("ts")
    if ts and post._thread_alive(cl, channel, ts):
        return ts
    from automations.ad_photo_threads import appstream_ads
    r = cl.chat_postMessage(channel=channel, text=HEADER.format(n=appstream_ads.MAX_TRIES))
    ts = r["ts"]
    err = post._pin(cl, channel, ts, True)
    if err:
        print(f"  no-ad thread: pin failed: {err}")
    slot.clear()
    slot.update({"ts": ts, "said": [], "replies": {}})
    return ts


def check(day: dt.date, channel: str, *, title_only: bool, cl=None, build=None,
          cache: Optional[dict] = None, apply: bool = True,
          lookup_on: bool = False, lookback: Optional[int] = None,
          force: bool = False) -> Dict[str, object]:
    """Add the new no-ad interviews to the channel's pinned thread (only
    with `apply`) and cross out the ones that have landed since. `force`
    (the old-notes sweep) says the ones AppStream is still trying too."""
    cl = cl or collect._client()
    lookback = lookback or LOOKBACK_DAYS
    missing = find(day, build=build, cl=cl, cache=cache, lookback=lookback)
    state = post._load_state()
    ch_state = state.get(channel, {})
    if lookup_on is None:
        lookup_on = config.appstream_ads_on(config.ACTIVE_KEY) if hasattr(config, "ACTIVE_KEY") \
            else bool(config.APPSTREAM_ADS_OFFICES)
    slot = ch_state.get("unplaced") or {}
    said = set(slot.get("said") or [])
    waiting = {_key(d, c) for d, c in missing
               if not force and still_trying(d, c, ch_state, lookup_on)}
    give_up = [(d, c) for d, c in missing if _key(d, c) not in waiting]
    new = [(d, c) for d, c in give_up if _key(d, c) not in said]
    lines = [line(d, c, title_only) for d, c in new]
    # Said, still in the window, no longer missing = it landed on its ad.
    # Only this week's: the evening refresh posts this week by itself. A closed
    # week's comes off in place_found, once it's really in its thread.
    cutoff = max(day - dt.timedelta(days=lookback), post.week_monday(day)).isoformat()
    now_missing = {_key(d, c) for d, c in missing}
    placed = [k for k in said if k >= cutoff and k not in now_missing]
    text = reply_text(day, lines, channel) if lines else ""
    out = {"missing": len(missing), "waiting": len(waiting), "new": len(new),
           "placed": len(placed), "text": text, "posted": False}
    if not apply or not (lines or placed):
        return out
    state = post._load_state()
    slot = state.setdefault(channel, {}).setdefault("unplaced", {})
    ts = _thread(cl, channel, slot)
    replies = slot.setdefault("replies", {})      # reply ts -> [[key, line], ...]
    _strike(cl, channel, slot, placed)
    if lines:
        r = cl.chat_postMessage(channel=channel, thread_ts=ts, text=text)
        replies[r["ts"]] = [[_key(d, c), ln, day.isoformat()] for (d, c), ln in zip(new, lines)]
        slot["said"] = sorted(set(slot.get("said") or []) | {_key(d, c) for d, c in new})
        out["posted"] = True
    # Keep the bookkeeping small: replies whose names are all out of the window.
    old = (day - dt.timedelta(days=lookback + 14)).isoformat()
    slot["replies"] = {k: v for k, v in replies.items() if any(r[0] >= old for r in v)}
    slot["said"] = [k for k in slot.get("said") or [] if k >= old]
    post._save_state(state)
    return out


def _strike(cl, channel: str, slot: dict, keys) -> None:
    """Take these keys off the replies that named them. A failed edit leaves
    the name open, so the next evening tries again."""
    for rts, rows in (slot.get("replies") or {}).items():
        hit = [r for r in rows if r[0] in keys and not r[1].startswith("~")]
        if not hit:
            continue
        was = [r[1] for r in hit]
        for r in hit:
            r[1] = _struck(r[1])
        try:
            _rewrite(cl, channel, rts, rows)
        except Exception as e:                    # noqa: BLE001 -- never costs the new names
            for r, text in zip(hit, was):
                r[1] = text
            print(f"  no-ad thread: edit failed: {type(e).__name__}: {str(e)[:120]}")


def retag(day: dt.date, channel: str, *, apply: bool = False, cl=None) -> List[str]:
    """Eve 11/5, once for an office moved to NO_AD_TAG_CHANNEL: the names still
    open are said again as one new reply tagging the channel (an edit notifies
    nobody) and the old replies go. Their open lines. Lists only unless `apply`."""
    state = post._load_state()
    slot = state.get(channel, {}).get("unplaced") or {}
    replies = slot.get("replies") or {}
    rows = [r for rs in replies.values() for r in rs if not r[1].startswith("~")]
    lines = [r[1] for r in rows]
    if not apply or not rows:
        return lines
    cl = cl or collect._client()
    new = cl.chat_postMessage(channel=channel, thread_ts=slot["ts"],
                              text=reply_text(day, lines, channel))["ts"]
    slot["replies"] = {new: [[r[0], r[1], day.isoformat()] for r in rows]}
    post._save_state(state)
    for rts in replies:
        try:
            cl.chat_delete(channel=channel, ts=rts)
        except Exception as e:                    # noqa: BLE001 -- the rest still go
            print(f"  no-ad thread: old reply {rts} not deleted: {str(e)[:120]}")
    return lines


def tidy(channel: str, *, apply: bool = False, cl=None) -> Dict[str, str]:
    """Eve 11/5, once: the replies that still show crossed-out names, and the
    pinned header. {reply ts: what it does}. Lists only unless `apply`."""
    from automations.ad_photo_threads import appstream_ads
    slot = post._load_state().get(channel, {}).get("unplaced") or {}
    todo = {rts: rows for rts, rows in (slot.get("replies") or {}).items()
            if any(r[1].startswith("~") for r in rows)}
    out = {rts: ("delete, nobody left" if not _open_lines(rows)
                 else f"edit, {len(_open_lines(rows))} left of {len(rows)}")
           for rts, rows in todo.items()}
    if not apply or not slot.get("ts"):
        return out
    cl = cl or collect._client()
    cl.chat_update(channel=channel, ts=slot["ts"], text=HEADER.format(n=appstream_ads.MAX_TRIES))
    for rts, rows in todo.items():
        _rewrite(cl, channel, rts, rows)
    return out


def only(channel: str, reply_ts: str, keep: List[str], *, apply: bool = False,
         cl=None) -> str:
    """Eve 12/11: leave ONE reply showing only `keep` (["YYYY-MM-DD|name"]), so
    a person can be asked right there. Its other names are marked placed and
    the kept ones count as said: the nightly neither brings the first back nor
    says the second twice. Returns the new text. The names come in as
    arguments, never from the code (the repo is public)."""
    state = post._load_state()
    slot = state.get(channel, {}).get("unplaced") or {}
    rows = (slot.get("replies") or {}).get(reply_ts)
    if not rows:
        raise SystemExit(f"{reply_ts} is not one of Lucy's no-ad replies in {channel}")
    said_on = rows[0][2]
    for r in rows:
        if r[0] not in keep:
            r[1] = _struck(r[1])
    have = {r[0] for r in rows}
    for k in keep:
        if k not in have:
            d, name = dt.date.fromisoformat(k[:10]), k[11:].title()
            rows.append([k, f"• {name} ({d.month}/{d.day}): no Ad Title in the sheet, "
                            "not found on AppStream", said_on])
    text = reply_text(dt.date.fromisoformat(said_on), _open_lines(rows), channel)
    if apply:
        (cl or collect._client()).chat_update(channel=channel, ts=reply_ts, text=text)
        slot["said"] = sorted(set(slot.get("said") or []) | set(keep))
        post._save_state(state)
    return text


def place_found(day: dt.date, channel: str, *, apply: bool = False, cl=None, build=None,
                cache: Optional[dict] = None, crop: bool = True) -> Dict[str, str]:
    """Eve 11/4: an open name from a CLOSED week whose ad is known by now. The
    nightly only posts the current week, so it goes into the thread its ad
    already has (weekly.add_to_week: never opens one) and only then comes off
    the list. Their other row already on an ad: just comes off. Lists only unless
    `apply`. {"date name": what happened}."""
    from automations.ad_photo_threads import weekly
    cl = cl or collect._client()
    build = build or collect.build
    cache = {} if cache is None else cache
    slot = post._load_state().get(channel, {}).get("unplaced") or {}
    monday = post.week_monday(day).isoformat()
    since = (day - dt.timedelta(days=PLACE_DAYS)).isoformat()
    by_day: Dict[str, List[str]] = {}
    for rows in (slot.get("replies") or {}).values():
        for r in rows:
            if since <= r[0][:10] < monday and not r[1].startswith("~"):
                by_day.setdefault(r[0][:10], []).append(r[0][11:])
    out: Dict[str, str] = {}
    done = set()
    is_weekly = weekly.is_weekly(channel)
    for d_iso, names in sorted(by_day.items()):
        d = dt.date.fromisoformat(d_iso)
        rep = build(d, cl=cl, cache=cache)
        people = {c.name.strip().lower(): c for c in rep.candidates}
        place = []
        for n in names:
            c = people.get(n)
            if c is None:
                out[f"{d_iso} {n}"] = "not on the sheet that day: stays open"
            elif c.already and not c.ad:
                out[f"{d_iso} {n}"] = f"already on its ad ({c.already}): only taken off the list"
                done.add(f"{d_iso}|{n}")
            elif c.ad:
                place.append(c.name.strip())
            else:
                out[f"{d_iso} {n}"] = "ad still unknown: stays open"
        if not place:
            continue
        if is_weekly:
            told = {n.lower() for n in place if f"{d_iso}|{n.lower()}" in config.NO_AD_ANSWERS}
            got = weekly.add_to_week(place, d, channel, apply=apply, cl=cl, crop=crop, open_for=told)
        elif apply:
            got = post.add_photos(rep, channel, place, cl=cl)
        else:
            got = {n: f"would add to its ad thread ({people[n.lower()].ad})" for n in place}
        for n, what in got.items():
            out[f"{d_iso} {n}"] = what
            if apply and what.startswith(("added", "Added")):
                done.add(f"{d_iso}|{n.strip().lower()}")
    if apply and done:
        state = post._load_state()
        fresh = state.setdefault(channel, {}).setdefault("unplaced", {})
        try:
            _strike(cl, channel, fresh, done)
        finally:
            post._save_state(state)
    return out


# ---------------------------------------------------------------------------
# Eve 10/30: the @channel notes from before 10/29 come down. Once, per
# channel: the people they named that have landed on an ad since go into
# its thread (daily layout; the weekly layout re-posts its week by itself),
# the ones still nowhere go to the pinned "no ad" thread (tagging
# TAG_USERS), then Lucy's notes are deleted. A person's reply under a note
# is left alone.
NOTE_MARK = "didn't land on any ad thread"


def old_notes(cl, channel: str, since: dt.date) -> List[str]:
    """ts of Lucy's own @channel notes in `channel` since `since`."""
    me = cl.auth_test()["user_id"]
    # No `oldest=`: it has come back empty for two weeks (10/14); newest
    # first, stop past `since`.
    oldest = dt.datetime.combine(since, dt.time()).timestamp()
    out, cursor = [], None
    while True:
        r = cl.conversations_history(channel=channel, limit=200, cursor=cursor)
        msgs = r.get("messages", [])
        out += [m["ts"] for m in msgs if float(m["ts"]) >= oldest
                and m.get("user") == me and NOTE_MARK in (m.get("text") or "")]
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor or not msgs or float(msgs[-1]["ts"]) < oldest:
            return sorted(out)


def sweep_old(day: dt.date, channel: str, *, title_only: bool, since: dt.date,
              apply: bool = False, cl=None, build=None,
              cache: Optional[dict] = None) -> Dict[str, object]:
    """Place / list / delete, as above. Without `apply` only says what it would do."""
    from automations.ad_photo_threads import weekly
    cl = cl or collect._client()
    build = build or collect.build
    cache = {} if cache is None else cache
    notes = old_notes(cl, channel, since)
    lookback = (day - since).days
    missing = find(day, build=build, cl=cl, cache=cache, lookback=lookback)
    now_missing = {_key(d, c) for d, c in missing}
    said = [k for k in post._load_state().get(channel, {}).get("unthreaded_said", [])
            if since.isoformat() <= k[:10] < day.isoformat()]
    landed = sorted(k for k in said if k not in now_missing)
    out: Dict[str, object] = {
        "notes": len(notes), "named": len(said), "landed": landed,
        "no_ad": [f"{d.isoformat()} {c.name.strip()}" for d, c in missing],
        "placed": {}}
    is_weekly = weekly.is_weekly(channel)
    by_day: Dict[str, List[str]] = {}
    for k in landed:
        by_day.setdefault(k[:10], []).append(k[11:])
    for d, names in sorted(by_day.items()):
        rep = build(dt.date.fromisoformat(d), cl=cl, cache=cache)
        real = [c.name.strip() for c in rep.candidates
                if c.name.strip().lower() in names]
        if is_weekly:
            for n in real:
                out["placed"][f"{d} {n}"] = "weekly layout: the evening refresh posts its week"
        elif not apply:
            for n in real:
                c = next(c for c in rep.candidates if c.name.strip() == n)
                out["placed"][f"{d} {n}"] = f"would add to its ad thread ({c.ad})"
        else:
            for n, what in post.add_photos(rep, channel, real, cl=cl).items():
                out["placed"][f"{d} {n}"] = what
    if not apply:
        return out
    out["thread"] = check(day, channel, title_only=title_only, cl=cl, build=build,
                          cache=cache, apply=True, lookback=lookback, force=True)
    deleted = 0
    for ts in notes:
        try:
            cl.chat_delete(channel=channel, ts=ts)
            deleted += 1
        except Exception as e:                    # noqa: BLE001 -- the rest still go
            if "message_not_found" not in str(e):
                print(f"  note {ts} not deleted: {type(e).__name__}: {str(e)[:120]}")
    out["deleted"] = deleted
    return out
