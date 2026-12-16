"""Daily Update auditor — what happens AFTER the alert (Eve 2026-12-16).

The nightly alert goes to the owner + admin. Two "just in case" checks
follow it, and both report to EVE ONLY (never another message to the
office: "no queremos spammearla"):

  1. REPLIES — someone answered in the office's group DM (in the chat or in
     a thread under Lucy's alert). Lucy can't act on a reply, so it forwards
     the text to Eve. Each reply is forwarded once (replies_seen.json).
  2. RECHECK — two days after an alert, the same day is audited again
     (sheet vs AppStream). Eve hears which of the people Lucy flagged are
     still wrong; if everyone was fixed it's one "all fixed" line.

Both go in ONE DM to Eve per night, and only when there is something to
say. State lives next to sent.json in output/daily_update_audit/.
Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

RECHECK_AFTER_DAYS = 2
REPLY_WINDOW_DAYS = 10


# ---- state files --------------------------------------------------------

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


# ---- recheck ------------------------------------------------------------

def add_pending(pending: List[dict], office: str, day: dt.date,
                names: Iterable[str], posted_on: dt.date) -> None:
    """Remember an alert so it gets re-audited RECHECK_AFTER_DAYS later."""
    names = sorted({" ".join(n.split()) for n in names})
    for p in pending:
        if p["office"] == office and p["day"] == day.isoformat():
            p["names"] = sorted(set(p["names"]) | set(names))
            return
    pending.append({"office": office, "day": day.isoformat(),
                    "names": names, "posted_on": posted_on.isoformat()})


def seed_from_sent(sent: Dict[str, str], today: dt.date) -> List[dict]:
    """First run only (no pending.json yet): alerts already sent in the last
    few nights. The nightly pass always audits YESTERDAY, so day = sent - 1.
    Keys are 'office|kind|name' (run._key)."""
    pending: List[dict] = []
    for key, when in sent.items():
        try:
            office, _kind, name = key.split("|", 2)
            posted = dt.date.fromisoformat(when)
        except ValueError:
            continue
        if (today - posted).days > RECHECK_AFTER_DAYS + 1:
            continue
        add_pending(pending, office, posted - dt.timedelta(days=1),
                    [name.title()], posted)
    return pending


def due(pending: List[dict], today: dt.date) -> List[dict]:
    return [p for p in pending
            if (today - dt.date.fromisoformat(p["posted_on"])).days
            >= RECHECK_AFTER_DAYS]


def _n(s: str) -> str:
    return " ".join(str(s).lower().split())


def still_wrong(names: Iterable[str], findings) -> Dict[str, str]:
    """Flagged name -> today's detail, for those still in the findings."""
    now = {_n(f.name): f for f in findings}
    out = {}
    for name in names:
        f = now.get(_n(name))
        if f:
            out[name] = f.detail
    return out


def recheck_lines(owner: str, day: dt.date, names: List[str],
                  wrong: Dict[str, str]) -> List[str]:
    head = "*%s — Daily Update %s/%s* (alert sent 2 days ago)" % (
        owner, day.month, day.day)
    if not wrong:
        return [head, "✅ Fixed — the sheet matches AppStream now."]
    lines = [head, "Still not fixed:"]
    for name in names:
        if name in wrong:
            lines.append("• %s — %s" % (name, wrong[name]))
    fixed = [n for n in names if n not in wrong]
    if fixed:
        lines.append("Fixed: %s" % ", ".join(fixed))
    return lines


# ---- replies ------------------------------------------------------------

def human_replies(messages: List[dict], bot_user: str,
                  seen: Iterable[str]) -> List[dict]:
    """Messages a PERSON wrote (not Lucy, not another bot, not a join/leave
    notice) that haven't been forwarded yet."""
    seen = set(seen)
    out = []
    for m in messages:
        if m.get("bot_id") or m.get("subtype"):
            continue
        if not m.get("user") or m.get("user") == bot_user:
            continue
        if m.get("ts") in seen:
            continue
        out.append(m)
    return sorted(out, key=lambda m: float(m.get("ts", 0)))


def read_group(client, channel: str, oldest: float) -> List[dict]:
    """The group DM's messages since `oldest`, thread replies included."""
    hist = client.conversations_history(channel=channel, oldest=str(oldest),
                                        limit=200).get("messages", [])
    msgs = list(hist)
    for m in hist:
        if m.get("reply_count"):
            rep = client.conversations_replies(
                channel=channel, ts=m["ts"], limit=200).get("messages", [])
            msgs.extend(r for r in rep if r.get("ts") != m.get("ts"))
    return msgs


def reply_lines(owner: str, replies: List[dict],
                names: Optional[Dict[str, str]] = None) -> List[str]:
    names = names or {}
    lines = ["*%s — reply in the Daily Update group*" % owner]
    for m in replies:
        who = names.get(m.get("user", ""), "Someone")
        text = " ".join(str(m.get("text", "")).split())
        if len(text) > 400:
            text = text[:400] + "…"
        lines.append("• %s: %s" % (who, text or "(file / no text)"))
    return lines


def eve_message(blocks: List[List[str]]) -> str:
    """One DM to Eve for the night: replies first, then rechecks."""
    body = "\n\n".join("\n".join(b) for b in blocks if b)
    return ("*Daily Update auditor — follow-up*\n\n" + body) if body else ""
