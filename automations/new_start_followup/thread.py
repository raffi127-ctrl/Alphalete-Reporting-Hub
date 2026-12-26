"""Find the week's new-start thread in #rafs-office-recruiting-11280 and read who sent.

Shape of the thread (Raf's existing manual flow):
  Fri ~4:54pm  Aisha  "*D2D Alphalete New Starts Scheduled for Monday*"   <- anchor
  Sat  8:00am  Aisha  "<@U…> <@U…> …"                                     <- roll call
  Sat  ...     leaders reply "Sent" / "sent x4" / "Sentttttt x3"          <- confirmations
  Sun  ~1pm    Raf    numbered ✅ checklist + tags the stragglers

As of 7/19/2026 Lucy posts the Saturday roll call instead of Aisha (Raf's call),
building it from OBCL column B so nobody with a new start gets left out -- Aisha's
hand-built list was missing 4 leaders the week this was written. Aisha's version
is still recognised so the transition week (and any manual re-post) still parses.

A leader counts as done when they post a reply matching /sent|done/i AFTER the
roll call. Only replies after it count -- Aisha's setup messages and Friday
chatter sit above it. With no roll call at all, everything under the anchor counts.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from typing import Dict, List, Optional

from automations.shared import slack_metrics_post as smp
from automations.shared import slack_retry
from automations.shared.new_start_steps import SLACK_CHANNEL_ID

# Moved from #rafs-office-recruiting (C06881A7WLV, retired) on 2026-08-21 — Aisha now
# posts the weekly thread in #rafs-office-recruiting-11280.
CHANNEL_ID = os.environ.get("NSF_SLACK_CHANNEL", SLACK_CHANNEL_ID)

# TWO FUNNELS since the week of 8/24 (Megan 2026-08-22: "apply this to
# tiffani's thread each week as well"). Each recruiter posts her own
# same-titled Friday thread and the report runs the full roll-call/nudge/
# checklist cycle in EACH. Anchors are told apart by AUTHOR, not order —
# ordering broke the day Tiffani's post shadowed Aisha's.
# `required`: a week where Aisha doesn't post is a failure; a week where
# Tiffani doesn't post just means no 2nd-funnel starts — skip quietly.
# `tag`: whether Lucy's roll call @-mentions the leaders. Tiffani hand-tags her
# own funnel, so Lucy's post there carries plain names + counts — the marker
# and the counts without re-pinging anyone (Megan 2026-08-22).
FUNNELS = [
    {"key": "main", "label": "Main funnel",
     "poster": "U083X5ZJWSH",           # Aisha Ceron
     "required": True, "tag": True, "snapshot": "roster_snapshot.json"},
    {"key": "second", "label": "2nd funnel (Tiffani)",
     "poster": "U0B9924FHCL",           # Tiffani Brown
     "required": False, "tag": False, "snapshot": "roster_snapshot_2nd.json"},
]


def funnel_by_key(key: str) -> dict:
    for f in FUNNELS:
        if f["key"] == key:
            return f
    raise KeyError("no funnel {!r} — known: {}".format(
        key, ", ".join(f["key"] for f in FUNNELS)))

# Aisha's Friday post. Matched loosely (case-insensitive substring on the
# de-formatted text) so bold markers or a trailing date don't break it.
# How many people a HAND-TYPED roll call has to tag before we believe it is
# one. A real roll call names the week's leaders (15-30 of them); a couple of
# mentions is a conversation.
MIN_HAND_ROLLCALL_MENTIONS = 5

ANCHOR_PATTERN = re.compile(r"new starts scheduled for monday", re.I)

# How many days BEFORE Friday the post may go up. A holiday Friday moves it
# earlier: Aisha posted on Thu 2026-12-24 because Friday was Christmas, the
# lookup only accepted Friday, and that Saturday's texts never went out. Three
# days reaches Tuesday -- the same window screenshot_roster reads the image
# from -- and can never reach last Friday's post, seven days back.
ANCHOR_DAYS_EARLY = 3

# "Sent", "sent x4", "Sentttttt x3", "Sent (Sosa)", "sent them all", plus the
# "Done" / "Done!" some leaders reply instead of "Sent" (Megan 2026-07-26: count
# those too -- Tiffani wrote "Done!" on the 7/27 week and got nudged again
# because Lucy didn't read it as a confirmation).
SENT_PATTERN = re.compile(r"\b(?:sen+t+|done)\b", re.I)
# Trailing multiplier: "x4", "X 4", "×4" — and the flipped "4x" / "5 x"
# (Pranish + Bill both wrote it that way on the 8/24 week).
COUNT_PATTERN = re.compile(r"[x×]\s*(\d+)|(\d+)\s*[x×]", re.I)

MENTION_PATTERN = re.compile(r"<@([UW][A-Z0-9]+)>")

# Stable marker in Lucy's own roll call. Used to (a) find the boundary for
# counting confirmations and (b) avoid posting a second roll call on a re-run,
# so idempotency lives in the thread itself rather than in a state file that
# can drift out of sync with Slack.
ROLLCALL_MARKER = "New-Start Texts — Roll Call"
# The Sunday checklist header. Distinct from the roll call's, whose text
# reads "New-Start Texts — Roll Call — week of ...", so this substring
# cannot match it.
CHECKLIST_MARKER = "New-Start Texts — week of"


class Confirmation:
    def __init__(self, slack_id: str, ts: str, text: str, claimed: Optional[int]):
        self.slack_id = slack_id
        self.ts = ts
        self.text = text
        self.claimed = claimed  # the N in "sent x4", or None if unqualified

    @property
    def when(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(float(self.ts))


def _strip(text: str) -> str:
    """Slack escapes &<> on the way out; compare against the unescaped form."""
    return (text or "").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")


def find_anchor(client, channel: str, friday: dt.date, lookback: int = 200,
                poster: Optional[str] = None) -> Optional[dict]:
    """The 'New Starts Scheduled for Monday' post for the week of `friday`.

    Friday's post wins. Only when there is none does an earlier one count, up
    to ANCHOR_DAYS_EARLY days back (a holiday week), nearest day to Friday first.

    Since the week of 8/24 there are TWO same-titled Friday posts — one per
    funnel (see FUNNELS). With `poster` given, only that author's post counts;
    without it, the EARLIEST match wins (Aisha posts before Tiffani), never
    the newest — ordering by newest broke the day Tiffani's post shadowed
    Aisha's.
    """
    # THE call that died at 09:30 on 2026-09-20, with a bare traceback. Retried
    # here rather than left to the client's slack_sdk handler, which that run
    # proved is not always reached. [[slack_retry]]
    resp = slack_retry.read_paged(client.conversations_history,
                                  channel=channel, limit=lookback, _log=print)
    matches = []
    for msg in resp.get("messages", []):
        if msg.get("subtype"):
            continue
        when = dt.datetime.fromtimestamp(float(msg["ts"])).date()
        if not 0 <= (friday - when).days <= ANCHOR_DAYS_EARLY:
            continue
        if poster and msg.get("user") != poster:
            continue
        if ANCHOR_PATTERN.search(_strip(msg.get("text", ""))):
            matches.append((friday - when, float(msg["ts"]), msg))
    if not matches:
        return None
    return min(matches, key=lambda m: m[:2])[2]


# Aisha's intro line above the copy/paste script.
_SCRIPT_INTRO = re.compile(r"copy and paste", re.I)


def find_script(replies: List[dict], anchor_ts: str) -> Optional[str]:
    """The copy/paste message Aisha posts for leaders to send their new starts.

    Structure she uses every week: an intro reply ("here is the message you want
    to send... copy and paste and make edits on the X markings") immediately
    followed by the script itself. So: find the intro, take the next reply from
    the same person.

    Worth pulling out because it lets the straggler texts CARRY the script.
    Otherwise the text has to offer to send it on request -- and nothing reads
    replies to Lucy's number, so that promise would never be kept.
    """
    ordered = sorted(replies, key=lambda m: float(m["ts"]))
    for i, msg in enumerate(ordered):
        if msg["ts"] == anchor_ts:
            continue
        if not _SCRIPT_INTRO.search(_strip(msg.get("text", ""))):
            continue
        author = msg.get("user")
        for nxt in ordered[i + 1:]:
            if nxt.get("user") != author or nxt.get("subtype"):
                continue
            body = _strip(nxt.get("text", "")).strip()
            if len(body) < 40 or MENTION_PATTERN.search(body):
                continue  # a stray one-liner or a tag list, not the script
            return body
        return None
    return None


def find_our_rollcall(replies: List[dict]) -> Optional[dict]:
    """Lucy's own roll call, if it's already been posted this week."""
    for msg in replies:
        if ROLLCALL_MARKER in _strip(msg.get("text", "")):
            return msg
    return None


def find_roll_call(replies: List[dict], anchor_ts: str) -> Optional[dict]:
    """The Saturday reply that kicks the leaders off — the EARLIEST roll call.

    A thread can hold both a hand-typed roll call (Tiffani tags her own funnel;
    Aisha did in the transition weeks) and Lucy's own. Confirmations count from
    the FIRST one — a leader who replied "Sent" right after the hand tags must
    not lose credit because Lucy's post landed later. A hand-typed roll call is
    the first reply that is essentially nothing but mentions, since the other
    replies are prose or image uploads.
    """
    candidates = []
    ours = find_our_rollcall(replies)
    if ours is not None:
        candidates.append(ours)

    # A hand-typed roll call happens on the SATURDAY, never on the Friday the
    # anchor goes up, and it tags the week's leaders — plural, most of them.
    # Both guards exist because of 2026-09-05: a 3-mention message Tiffani
    # posted in the main thread at Friday 17:29 was read as the roll call, and
    # since a hand-typed one BLOCKS Lucy's, her roll call never posted at all.
    # Nobody was tagged that week, and 22 leaders were then flagged "has new
    # starts but wasn't tagged" — including people who had already replied
    # Sent. Missing a real hand-typed roll call is the cheap failure (Lucy
    # posts her own); mistaking a stray tag for one silences the whole week.
    anchor_dt = dt.datetime.fromtimestamp(float(anchor_ts))
    # The Saturday AFTER the anchor, not "the next day": the anchor can go up
    # before Friday in a holiday week (ANCHOR_DAYS_EARLY).
    to_saturday = (5 - anchor_dt.weekday()) % 7 or 7
    saturday = dt.datetime.combine(
        anchor_dt.date() + dt.timedelta(days=to_saturday), dt.time.min)
    for msg in replies:
        if msg["ts"] == anchor_ts:
            continue
        if dt.datetime.fromtimestamp(float(msg["ts"])) < saturday:
            continue
        text = _strip(msg.get("text", "")).strip()
        ids = MENTION_PATTERN.findall(text)
        if len(ids) < MIN_HAND_ROLLCALL_MENTIONS:
            continue
        remainder = MENTION_PATTERN.sub("", text).strip()
        if len(remainder) > 40:  # mostly prose that happens to tag people
            continue
        candidates.append(msg)
        break
    if not candidates:
        return None
    return min(candidates, key=lambda m: float(m["ts"]))


def read_thread(friday: Optional[dt.date] = None, channel: str = CHANNEL_ID,
                client=None, poster: Optional[str] = None):
    """-> dict with the anchor, roll-call, tagged ids and confirmations.

    Raises if the anchor or roll call is missing -- posting a nudge against the
    wrong thread is worse than not posting.
    """
    client = client or smp._client()
    if friday is None:
        today = dt.date.today()
        friday = today - dt.timedelta(days=(today.weekday() - 4) % 7)

    anchor = find_anchor(client, channel, friday, poster=poster)
    if anchor is None:
        raise RuntimeError(
            "No 'New Starts Scheduled for Monday' post found in {} for Friday {} "
            "(or up to {} days before){}. It goes up Friday afternoon -- check the channel before "
            "re-running.".format(
                channel, friday.isoformat(), ANCHOR_DAYS_EARLY,
                " by <@{}>".format(poster) if poster else "")
        )

    replies = slack_retry.read_paged(
        client.conversations_replies,
        channel=channel, ts=anchor["ts"], limit=200, _log=print
    ).get("messages", [])

    # The roll call is optional now that Lucy posts it: on Saturday morning the
    # 8am job runs BEFORE one exists, and the expected-leader list comes from
    # OBCL either way. With no roll call, confirmations are counted from the
    # anchor down.
    roll = find_roll_call(replies, anchor["ts"])
    ours = find_our_rollcall(replies)
    boundary_ts = roll["ts"] if roll else anchor["ts"]
    # Tags come from every roll call in the thread (hand-typed AND Lucy's) —
    # in the no-tag funnel Lucy's post has no mentions, so the hand-typed one
    # is what says who got pinged.
    tagged = MENTION_PATTERN.findall(_strip(roll.get("text", ""))) if roll else []
    if ours is not None and roll is not None and ours["ts"] != roll["ts"]:
        for sid in MENTION_PATTERN.findall(_strip(ours.get("text", ""))):
            if sid not in tagged:
                tagged.append(sid)

    confirmations = {}  # type: Dict[str, Confirmation]
    for msg in replies:
        if float(msg["ts"]) <= float(boundary_ts):
            continue
        if msg.get("subtype"):
            continue
        user = msg.get("user")
        text = _strip(msg.get("text", ""))
        if not user or not SENT_PATTERN.search(text):
            continue
        m = COUNT_PATTERN.search(text)
        claimed = int(m.group(1) or m.group(2)) if m else None
        # Keep the FIRST confirmation -- that's when they actually did it.
        if user not in confirmations:
            confirmations[user] = Confirmation(user, msg["ts"], text, claimed)

    return {
        "channel": channel,
        "anchor_ts": anchor["ts"],
        "roll_call_ts": roll["ts"] if roll else None,
        "roll_call_at": dt.datetime.fromtimestamp(float(roll["ts"])) if roll else None,
        "roll_call_is_ours": roll is not None and ROLLCALL_MARKER in _strip(roll.get("text", "")),
        # Lucy's own roll call, independent of which one is the boundary —
        # the idempotency check ("did WE already post?") keys off this.
        "our_rollcall_ts": ours["ts"] if ours else None,
        "tagged": tagged,
        "confirmations": confirmations,
        "replies": replies,
        "script": find_script(replies, anchor["ts"]),
    }
