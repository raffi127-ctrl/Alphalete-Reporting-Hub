"""Today's Metrics header lists every board in its thread.

Megan 2026-12-17, on Khalil's 6:36 AM header next to the Team Leaderboard
posted in its thread at 3:23 PM: "we need to add 'team leaderboard' to this if
it's in the thread".

The header is written once, when the day's first board goes up, and reused
after that -- so a board added later by an --only re-run sat in the thread with
no line in the list. sync() reads today's header and its replies and adds the
line for any of the office's boards that HAS a reply but no line, in the
office's board order. A board with no reply never gets a line; nothing is
removed or reworded.

Runs by itself at the end of every live --only run of an NDS office (runner),
or by hand:

    lucy rerun <key>_metrics --sync-header             # edits today's header
    lucy rerun <key>_metrics --sync-header --dry-run   # says what it would add

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import List, Optional, Sequence

# Leading emoji -- a :shortcode: (Slack stores most unicode emoji that way) or
# the unicode itself -- in front of a board's name.
_LEAD = re.compile(r"^(?::[a-z0-9_+\-']+:\s*|[^\w\s]+\s*)+")


def name_of(line: str) -> str:
    """':trophy: Team Leaderboard — Dec 17' / '🏆 Team Leaderboard' ->
    'team leaderboard — dec 17' / 'team leaderboard'."""
    s = (line or "").strip().strip("*_").strip()
    return " ".join(_LEAD.sub("", s).lower().split())


def _in_thread(name: str, reply_names: Sequence[str]) -> bool:
    return any(r == name or r.startswith(name + " ") for r in reply_names)


def with_missing(header_text: str, reply_texts: Sequence[str], labels: Sequence[str]
                 ) -> Optional[str]:
    """The header with a line added for each board in `labels` (the office's
    board order) that has a reply in the thread but no line yet; None when
    nothing is missing. The first line (the dated title) is never touched."""
    lines = (header_text or "").split("\n")
    have = {name_of(x) for x in lines[1:] if name_of(x)}
    replies = [name_of((t or "").split("\n", 1)[0]) for t in reply_texts]
    order = [name_of(x) for x in labels]
    add = [lab for lab in labels
           if name_of(lab) not in have and _in_thread(name_of(lab), replies)]
    if not add:
        return None
    out = list(lines)
    while len(out) > 1 and not out[-1].strip():
        out.pop()
    for lab in add:
        later = set(order[order.index(name_of(lab)) + 1:])
        at = next((i for i, x in enumerate(out) if i > 0 and name_of(x) in later), None)
        if at is None:
            out.append(lab)
        else:
            out.insert(at, lab)
    return "\n".join(out)


def _title(day: dt.date) -> str:
    from automations.shared.slack_metrics_post import _ordinal
    return "Metrics for: %s %s %d" % (day.strftime("%B"), _ordinal(day.day), day.year)


def find_header(client, channel: str, header_label: str, day: dt.date):
    """-> (history channel id, the header message) for today's Metrics header
    in `channel` carrying `header_label` (a shared channel has one per office),
    or (channel, None). Read from history, never a remembered ts: in a shared
    channel that can be the other office's thread."""
    from automations.shared import slack_metrics_post as smp
    chan = smp._postable_channel(client, channel)
    oldest = dt.datetime.combine(day, dt.time.min).timestamp()
    resp = client.conversations_history(channel=chan, oldest=str(oldest), limit=200)
    title = _title(day)
    for m in resp.get("messages", []) or []:
        text = m.get("text") or ""
        top_level = m.get("thread_ts") in (None, m.get("ts"))
        if top_level and title in text and (not header_label or header_label in text):
            return chan, m
    return chan, None


# A picture's reply shows up in the thread a few seconds AFTER its upload
# returns (Slack shares the file on its own clock): the 12/17 Colten/Jairo
# re-runs read the thread right after posting, found no Team Leaderboard reply
# yet, and added nothing. So a run that just posted boards (`expect`) re-reads
# until they show, up to TRIES x WAIT_S.
TRIES, WAIT_S = 8, 5.0


def _replies(client, chan: str, ts: str) -> List[str]:
    resp = client.conversations_replies(channel=chan, ts=ts, limit=200)
    return [r.get("text") or "" for r in resp.get("messages", []) or [] if r.get("ts") != ts]


def sync(channel: str, header_label: str, labels: Sequence[str], day: Optional[dt.date] = None,
         *, client=None, dry_run: bool = False, log=print, expect: Sequence[str] = (),
         sleep=None) -> str:
    """-> 'edited' / 'would-edit' / 'in-sync' / 'no-header'. Raises only on a Slack error.
    `expect` = boards this run just posted: wait (TRIES x WAIT_S) for their
    replies to show before deciding."""
    import time
    from automations.shared import slack_metrics_post as smp
    sleep = sleep or time.sleep
    day = day or dt.date.today()
    client = client or smp._client()
    chan, msg = find_header(client, channel, header_label, day)
    where = "%s%s" % (channel, (" / " + header_label) if header_label else "")
    if msg is None:
        log("  [header-sync] %s: no Metrics header today -- nothing to add to" % where)
        return "no-header"
    replies = _replies(client, chan, msg["ts"])
    want = [name_of(x) for x in expect]
    for _try in range(TRIES - 1):
        seen = [name_of(t.split("\n", 1)[0]) for t in replies]
        if all(_in_thread(n, seen) for n in want):
            break
        sleep(WAIT_S)
        replies = _replies(client, chan, msg["ts"])
    new = with_missing(msg.get("text") or "", replies, labels)
    if new is None:
        log("  [header-sync] %s: header already lists every board in the thread" % where)
        return "in-sync"
    added = [x for x in new.split("\n") if x not in (msg.get("text") or "").split("\n")]
    if dry_run:
        log("  [header-sync] %s: DRY -- would add %s" % (where, ", ".join(added)))
        return "would-edit"
    client.chat_update(channel=chan, ts=msg["ts"], text=new)
    log("  [header-sync] %s: added %s" % (where, ", ".join(added)))
    return "edited"


def sync_office(destinations: Sequence[dict], labels: Sequence[str], *, dry_run: bool = False,
                log=print, expect: Sequence[str] = ()) -> List[str]:
    """sync() for each of the office's channels. Best-effort: a failure is
    logged and never fails the run (the boards themselves are already in)."""
    out = []
    for d in destinations:
        try:
            out.append(sync(d["channel_id"], d.get("header_label") or "", labels,
                            dry_run=dry_run, log=log, expect=expect))
        except Exception as e:  # noqa: BLE001
            log("  [header-sync] %s: could not update the header (%s: %s)"
                % (d.get("channel_name") or d["channel_id"], type(e).__name__, str(e)[:160]))
            out.append("failed")
    return out
