"""Post the captured PNGs into their OWN dated thread in #alphalete-sales, as Lucy.

Layout mirrors the Tableau-trackers post + the Metrics thread: a bold dated parent
'\U0001F43A Alphalete Production MM/DD/YYYY' + one ':emoji: Section' line per section,
then every PNG as a threaded reply captioned '*Title MM/DD/YYYY*' (uniform date on all,
Megan 7/5), with each section's emoji reacted onto the parent.

Replaces Jolie Calinagan's two manual morning screenshot posts. Creates its OWN parent
each morning (find-or-create), no human dependency. Uses the shared Lucy user token
(slack_metrics_post._client) + files_upload_v2. Posts to #alphalete-sales AND, per
Raf 8/23, its own copy of the thread to #alphalete-lvl1-chat (smp.MIRROR_CHANNELS).
"""
from __future__ import annotations

import datetime as dt
import os
import time
from pathlib import Path

from automations.shared import slack_metrics_post as smp

_ALPHALETE_SALES = "C068PH3RFSM"
CHANNEL = os.environ.get("ALPHALETE_PRODUCTION_CHANNEL_ID", _ALPHALETE_SALES)

TITLE_PREFIX = "\U0001F43A Alphalete Production"     # wolf


def _date(today: dt.date) -> str:
    return today.strftime("%m/%d/%Y")


def header_title(today: dt.date) -> str:
    return f"{TITLE_PREFIX} {_date(today)}"


def header_text(sections: list, today: dt.date, captures: list | None = None) -> str:
    """Bold dated title + one ':emoji: Section' line per section (parent message).

    The Zero Streak line lists its depths like the B2B twin —
    ':no_entry_sign: Zero Streak 7.24 (1 Day, 2 Days, 3 Days)' — built from the
    rendered levels; falls back to the plain title if none were produced."""
    zmeta = sorted([m for m, _ in (captures or []) if m.get("kind") == "zeros"],
                   key=lambda m: m.get("level", 0))
    lines = [f"*{header_title(today)}*", ""]
    for s in sections:
        if s.get("kind") == "zeros" and zmeta:
            base = zmeta[0]["title"].split(" — ")[0]          # "Zero Streak 7.24"
            levels = ", ".join(m["title"].split(" — ")[1] for m in zmeta)
            lines.append(f":{s['react']}: {base} ({levels})")
        else:
            lines.append(f":{s['react']}: {s['title']}")
    return "\n".join(lines)


def reply_caption(meta: dict, today: dt.date) -> str:
    """'*Ceaseless Team Sales 07/05/2026*' -- bold, title (+team) + uniform date.
    Zero Streak captions follow the B2B twin instead: no redundant date (the
    depth already carries the anchor m.d), with the rep count appended."""
    if meta.get("no_date"):
        cap = f"*{meta['title']}*"
        reps = meta.get("reps")
        if reps is not None:
            cap += f"  —  {reps} rep{'' if reps == 1 else 's'}"
        return cap
    return f"*{meta['title']} {_date(today)}*"


def _reactions(sections: list) -> list:
    seen, out = set(), []
    for s in sections:                 # one reaction per distinct section emoji
        if s["react"] not in seen:
            seen.add(s["react"])
            out.append(s["react"])
    return out


def find_thread_ts(client, channel: str, today: dt.date):
    """Today's 🐺 parent thread ts. PAGINATE today's history — a busy channel blows
    past one 200-msg page, so a mid-day rerun otherwise can't see the 4am parent and
    spawns a duplicate thread (happened 7/14). Return the OLDEST match = the canonical
    morning thread, so reruns always APPEND to it."""
    # match the EMOJI-FREE title: Slack stores the 🐺 as the shortcode ':wolf:' in the
    # message text, so matching on the unicode 🐺 never hit -> every rerun duplicated.
    title = header_title(today).split(" ", 1)[1]        # "Alphalete Production MM/DD/YYYY"
    return _find_today(client, channel, today, title)


def _find_today(client, channel: str, today: dt.date, title: str):
    """ts of the OLDEST top-level-or-thread message today whose text contains
    `title` (None if none)."""
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    found, cursor = None, None
    for _ in range(20):                     # cap pages (~4000 msgs) so we never loop forever
        resp = client.conversations_history(
            channel=channel, oldest=str(oldest), limit=200,
            **({"cursor": cursor} if cursor else {}))
        for msg in resp.get("messages", []):        # newest-first within a page
            if title in (msg.get("text", "") or ""):
                found = msg.get("thread_ts") or msg.get("ts")   # overwrite -> ends at oldest match
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    return found


def _posted_captions(client, channel: str, ts: str) -> set:
    """Captions of the image replies already in this thread.

    WHY (2026-11-24). The 4am run posted all 18 images to #alphalete-sales, then
    the #alphalete-lvl1-chat copy died on image 6 (a Slack upload timeout). The
    only re-run on offer re-sent EVERY image to BOTH threads, so finishing the
    mirror meant 18 duplicates in the main channel. A re-run now appends only
    what each thread is missing."""
    seen, cursor = set(), None
    for _ in range(10):
        resp = client.conversations_replies(
            channel=channel, ts=ts, limit=200,
            **({"cursor": cursor} if cursor else {}))
        for m in resp.get("messages", [])[1:]:
            if m.get("files"):
                seen.add((m.get("text") or "").strip())
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    return seen


# A dropped connection mid-upload (2026-11-22 and 11-24: TLS handshake timed out
# on Slack's upload URL) killed the whole post. Those are network blips: wait and
# try again, after checking the image didn't land after all.
UPLOAD_TRIES = 3
UPLOAD_BACKOFF_S = (15, 45)


def _upload(client, channel: str, ts: str, png, caption: str):
    import socket
    import urllib.error
    for i in range(UPLOAD_TRIES):
        try:
            return client.files_upload_v2(
                channel=channel, thread_ts=ts, file=str(png),
                filename=Path(png).name, initial_comment=caption)
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                ConnectionError) as e:
            if i == UPLOAD_TRIES - 1:
                raise
            wait = UPLOAD_BACKOFF_S[min(i, len(UPLOAD_BACKOFF_S) - 1)]
            print(f"  upload of {Path(png).name} to {channel} failed "
                  f"({type(e).__name__}); retry in {wait}s", flush=True)
            time.sleep(wait)
            try:
                if caption.strip() in _posted_captions(client, channel, ts):
                    return {"ok": True}
            except Exception:                              # noqa: BLE001
                pass


def _share_ts(client, channel: str, resp, find) -> str:
    """ts of the channel message a files_upload_v2 call just made. Slack fills
    a file's `shares` a moment AFTER the upload returns, so poll files.info;
    last resort `find()` (a history search for the message text)."""
    files = resp.get("files") or []
    for f in files[:1]:                 # slack_sdk may already carry the shares
        for scope in ("public", "private"):
            hit = ((f.get("shares") or {}).get(scope) or {}).get(channel)
            if hit:
                return hit[0]["ts"]
    fids = [f.get("id") for f in files if f.get("id")]
    for i in range(10):
        for fid in fids[:1]:
            try:
                info = client.files_info(file=fid).get("file") or {}
            except Exception:                              # noqa: BLE001
                info = {}
            shares = info.get("shares") or {}
            for scope in ("public", "private"):
                hit = (shares.get(scope) or {}).get(channel)
                if hit:
                    return hit[0]["ts"]
        time.sleep(2)
    ts = find()
    if not ts:
        raise RuntimeError(f"posted images to {channel} but could not find the "
                           "message's ts to thread under")
    return ts


def _file_title(meta: dict, today: dt.date) -> str:
    return f"{meta['title']} {_date(today)}"


def _post_parent(client, channel: str, text: str, on_parent: list,
                 today: dt.date) -> str:
    """The 🐺 parent. Raf 11/29: Highrollers + Total Week Production ride ON
    the parent itself (one message: header text + those images), so they show
    in the channel without opening the thread. No such images -> plain text."""
    if not on_parent:
        return client.chat_postMessage(channel=channel, text=text)["ts"]
    resp = client.files_upload_v2(
        channel=channel, initial_comment=text,
        file_uploads=[{"file": str(p), "filename": Path(p).name,
                       "title": _file_title(m, today)} for m, p in on_parent])
    return _share_ts(client, channel, resp,
                     lambda: find_thread_ts(client, channel, today))


def _post_own(client, channel: str, captures: list, today: dt.date, *,
              banner: str = "", fresh: bool = False) -> list:
    """Raf 11/29: sections flagged own_post (Lanes, Spectrum) ALSO go out as
    their own top-level channel post -- '*Lanes MM/DD/YYYY*' + the image -- so
    everyone sees them without opening the thread. Find-or-create per caption,
    so a rerun never posts the same one twice."""
    out = []
    for meta, png in captures:
        if not meta.get("own_post"):
            continue
        caption = reply_caption(meta, today)
        if not fresh:
            try:
                if _find_today(client, channel, today, _file_title(meta, today)):
                    out.append({"id": meta.get("id"), "ok": True,
                                "skipped": "own post already in the channel"})
                    continue
            except Exception as e:                         # noqa: BLE001
                print(f"  could not check {channel} for {caption} "
                      f"({type(e).__name__}); posting", flush=True)
        up = client.files_upload_v2(
            channel=channel, file=str(png), filename=Path(png).name,
            title=_file_title(meta, today), initial_comment=banner + caption)
        out.append({"id": meta.get("id"), "ok": bool(up.get("ok"))})
        time.sleep(3)
    return out


def _post_thread(client, channel: str, captures: list, sections: list,
                 today: dt.date, *, banner: str = "") -> dict:
    # ALPHALETE_NEW_THREAD (run.py --new-thread): a fresh dated parent even
    # though today's already exists -- for a full repost after late sales were
    # added by hand, when replies buried under the 4am images go unseen
    # (Eve 2026-09-22).
    fresh = bool(banner) or os.environ.get("ALPHALETE_NEW_THREAD") == "1"
    ts = None if fresh else find_thread_ts(client, channel, today)
    created = ts is None
    if ts is None:
        ts = _post_parent(client, channel, banner + header_text(sections, today, captures),
                          [(m, p) for m, p in captures if m.get("on_parent")], today)
    own = _post_own(client, channel, captures, today, banner=banner, fresh=fresh)
    if not banner:                     # real post: react the section emojis onto parent
        for name in _reactions(sections):
            try:
                client.reactions_add(channel=channel, timestamp=ts, name=name)
            except Exception:
                pass
    already = set() if created else _posted_captions(client, channel, ts)
    posted = []
    for meta, png in captures:
        caption = reply_caption(meta, today)
        if caption.strip() in already:
            posted.append({"id": meta.get("id"), "title": meta["title"], "ok": True,
                           "skipped": "already in the thread"})
            continue
        up = _upload(client, channel, ts, png, caption)
        posted.append({"id": meta.get("id"), "title": meta["title"], "ok": up.get("ok")})
        time.sleep(3)                  # keep images in order (large files post late)
    return {"channel": channel, "thread_ts": ts, "created": created, "posted": posted,
            "own_posts": own,
            "ok": (all(p.get("ok") for p in posted + own) if posted else False)}


UPDATE_BANNER = ":rotating_light: *UPDATE* — the board changed since this morning's post\n"


def post_all(captures: list, sections: list, today: dt.date | None = None,
             *, dry_run: bool = False) -> dict:
    # Raf 8/23: the whole thread ALSO posts to #alphalete-lvl1-chat — its own
    # copy per channel (Slack can't share a thread), config in smp.MIRROR_CHANNELS.
    channels = [CHANNEL] + smp.mirror_channels(CHANNEL)
    today = today or dt.date.today()
    if dry_run:
        return {"dry_run": True, "channel": CHANNEL, "mirrors_to": channels[1:],
                "header": header_text(sections, today, captures),
                "on_parent": [Path(p).name for m, p in captures if m.get("on_parent")],
                "own_posts": [{"file": Path(p).name, "caption": reply_caption(m, today)}
                              for m, p in captures if m.get("own_post")],
                "replies": [{"file": Path(p).name, "caption": reply_caption(m, today)}
                            for m, p in captures]}
    client = smp._client()
    # run.py --update (watch.py, Eve 2026-12-02): the board changed after the
    # 4am post. Slack can't swap the image inside a message that's already up,
    # so it goes out again as a new post flagged UPDATE. The banner also makes
    # it a fresh parent + fresh own posts (see _post_thread).
    banner = UPDATE_BANNER if os.environ.get("ALPHALETE_UPDATE") == "1" else ""
    results = [_post_thread(client, ch, captures, sections, today, banner=banner)
               for ch in channels]
    out = dict(results[0])
    out["ok"] = all(r.get("ok") for r in results)
    if len(results) > 1:
        out["mirrors"] = results[1:]
    return out


def preview_dm(captures: list, sections: list, users: list,
               today: dt.date | None = None, *, dry_run: bool = False) -> dict:
    """DM the full thread to `users` for review; posts NOTHING to the channel."""
    today = today or dt.date.today()
    if dry_run:
        return {"dry_run": True, "to_users": users,
                "header": header_text(sections, today, captures),
                "replies": [{"file": Path(p).name, "caption": reply_caption(m, today)}
                            for m, p in captures]}
    banner = ("*(PREVIEW — this is what will post to #alphalete-sales; nothing "
              "has posted to the channel yet.)*\n\n")
    client = smp._client()
    uids = [smp._resolve_user_id(client, u) for u in users]
    try:
        ch = client.conversations_open(users=",".join(uids))["channel"]["id"]
        res = _post_thread(client, ch, captures, sections, today, banner=banner)
        return {"ok": res["ok"], "mode": "group_dm", **res}
    except Exception as e:
        print(f"  group DM unavailable ({type(e).__name__}) — DMing each.", flush=True)
        results = [_post_thread(client, client.conversations_open(users=u)["channel"]["id"],
                                captures, sections, today, banner=banner) for u in uids]
        return {"ok": all(r["ok"] for r in results), "mode": "individual", "results": results}
