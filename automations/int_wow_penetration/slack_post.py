"""Post a one-line 'report updated' note to the Penetration Reports thread.

Channel #level10-alphalete. Each week's note is a reply in a persistent thread.
Posts as the same Slack user the other reports use (reuses slack_metrics_post's
token + client). Best-effort: a Slack failure is logged but NEVER fails the run
— the sheet fill is what matters (Eve 2026-06-02).

Which thread (Eve 2026-12-08):
  * weeks ending in 2026 -> the existing 'Penetration Reports 2026' thread.
  * from 2027 on, one thread per half year:
      'Penetration Reports 2027 (Jan through June)'
      'Penetration Reports 2027 (July through Dec)'
    Lucy opens it herself on the first week of the half. The parent message is
    the title ONLY — no @mentions. (The 2026 thread kept pinging Rafael, Maud
    and Jolie on every reply because they were subscribed to it; a fresh,
    untagged thread is the only fix — the code can't unsubscribe anyone.)

The half is picked by the week-ending SUNDAY, not the run date: WE 12.27
(posted Tue 12/29) still goes to the 2026 thread; WE 1.3 opens the Jan thread.
The parent is found again by reading the channel (so every Lucy finds the same
thread); a local cache in output/ is the fallback when that read fails, so a
missing history scope can't open a new thread every week.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional

from automations.shared import slack_metrics_post as _smp

CHANNEL_ID = "C075PCEL92M"          # #level10-alphalete (private)
THREAD_TS = "1770832092.278019"     # 'Penetration Reports 2026' parent message
CACHE = (Path(__file__).resolve().parents[2] / "output"
         / "int_wow_penetration_threads.json")


def thread_title(week_end: dt.date) -> Optional[str]:
    """Title of the thread this week belongs to; None = the 2026 thread."""
    if week_end.year <= 2026:
        return None
    half = "Jan through June" if week_end.month <= 6 else "July through Dec"
    return f"Penetration Reports {week_end.year} ({half})"


def _half_start(week_end: dt.date) -> dt.date:
    return dt.date(week_end.year, 1 if week_end.month <= 6 else 7, 1)


def _clean(text: str) -> str:
    return (text or "").strip().strip("*").strip()


def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — missing/corrupt cache = empty
        return {}


def _save_cache(title: str, ts: str) -> None:
    try:
        data = _load_cache()
        data[title] = ts
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001 — cache is a fallback only
        pass


def find_parent(client, title: str, since: dt.date) -> Optional[str]:
    """ts of a top-level message in the channel whose text is `title`, posted
    on/after `since`. Raises if the channel can't be read."""
    oldest = dt.datetime(since.year, since.month, since.day).timestamp() - 86400
    cursor = None
    for _ in range(30):
        kw = {"channel": CHANNEL_ID, "oldest": str(oldest), "limit": 200}
        if cursor:
            kw["cursor"] = cursor
        resp = client.conversations_history(**kw)
        for m in resp.get("messages") or []:
            if _clean(m.get("text")) == title and \
                    m.get("thread_ts", m.get("ts")) == m.get("ts"):
                return m.get("ts")
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not resp.get("has_more") or not cursor:
            break
    return None


def resolve_thread(client, week_end: dt.date) -> tuple:
    """(thread_ts, created) for this week; opens the half's thread if needed."""
    title = thread_title(week_end)
    if title is None:
        return THREAD_TS, False
    try:
        ts = find_parent(client, title, _half_start(week_end))
    except Exception:  # noqa: BLE001 — can't read channel: trust the cache
        ts = _load_cache().get(title)
    if ts:
        _save_cache(title, ts)
        return ts, False
    resp = client.chat_postMessage(channel=CHANNEL_ID, text=f"*{title}*")
    ts = resp.get("ts")
    if not ts:
        raise RuntimeError(f"could not open thread {title!r}: {resp}")
    _save_cache(title, ts)
    return ts, True


def post_update(label: str, week_end: Optional[dt.date] = None,
                dry_run: bool = False) -> dict:
    """Reply in this week's Penetration Reports thread that the week is done.
    `label` is the column header, e.g. 'WE 5.31'; `week_end` its Sunday
    (picks the thread). Returns a result dict and never raises."""
    text = f"📶 Penetration % — {label} ready ✅"
    week_end = week_end or dt.date.today()
    title = thread_title(week_end) or "Penetration Reports 2026"
    if dry_run:
        print(f"  [dry-run] would post to #level10-alphalete thread "
              f"{title!r}: {text!r}")
        return {"dry_run": True, "text": text, "thread": title}
    try:
        client = _smp._client()
        thread_ts, created = resolve_thread(client, week_end)
        resp = client.chat_postMessage(channel=CHANNEL_ID, thread_ts=thread_ts,
                                       text=text)
        return {"ok": resp.get("ok"), "ts": resp.get("ts"), "text": text,
                "thread": title, "thread_created": created}
    except Exception as e:                      # noqa: BLE001 — best-effort
        return {"ok": False, "error": str(e), "text": text, "thread": title}
