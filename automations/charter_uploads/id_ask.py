"""A refused ID goes to the people who can get a new one.

Megan 2026-12-29: "that alert should go to the recruiting channel not Eve & I."
Her shape: the channel gets one line, "ID needed: <name> @Alisson", and the
reply is one super simple explanation that says to upload it MANUALLY (an
emailed ID is only picked up the day its batch comes in).

One post per person per week however many looks Lucy takes, and a check mark on
it once "ID Uploaded" is ticked. Alerts to Megan and Eve stay for real
breakdowns -- including this post not going out.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from automations.charter_uploads import config as C
from automations.shared.new_start_steps import SLACK_CHANNEL_ID as CHANNEL

ALISSON = "U0BBG374GE9"      # Alisson Rodriguez, who emails the ID batch


def _file(name: str, day: dt.date) -> Path:
    y, w, _ = day.isocalendar()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return C.OUT_DIR / "asked" / f"{y}-{w:02d}-{slug}.json"


def header(name: str) -> str:
    return f"ID needed: {name} <@{ALISSON}>"


def reply(why: str, kind: str = "") -> str:
    """One or two plain sentences: what is wrong, and what to do."""
    k, w = (kind or "").lower(), (why or "").lower()
    what = ("license photo" if "license" in k else
            "passport photo" if "passport" in k else "ID photo")
    new = "a new one showing all four edges"
    if "runs off" in w or "cuts off" in w:
        wrong = "is cut off"
    elif "another document" in w:
        wrong = "has another document showing in it"
        new = "a new one with only that ID in it"
    elif "crop reads" in w:
        wrong = "doesn't match the name on the OBCL"
        new = "the right one"
    else:
        wrong = "isn't clear enough to use"
    return (f"The {what} {wrong}. Please get {new}, MANUALLY upload it to "
            f"Charter, then tick \"ID Uploaded\" on the OBCL.")


def asked(name: str, day: dt.date) -> bool:
    return _file(name, day).exists()


def _client():
    from automations.shared import slack_metrics_post as smp
    return smp._client()


def ask(name: str, why: str, kind: str, day: dt.date, *, live: bool,
        client=None, log=print) -> bool:
    """Post it once. True when recruiting has it (now or from before)."""
    if not live:
        log(f"  would post to recruiting: {header(name)} / {reply(why, kind)}")
        return False
    p = _file(name, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        # The file is the claim: a hand-run beside a tick can't post twice.
        with p.open("x") as f:
            f.write("{}")
    except FileExistsError:
        return True
    try:
        cli = client or _client()
        ts = cli.chat_postMessage(channel=CHANNEL, text=header(name))["ts"]
    except Exception as e:                                  # noqa: BLE001
        p.unlink(missing_ok=True)
        log(f"  {name}: could not post to recruiting "
            f"({type(e).__name__}: {str(e)[:120]})")
        return False
    p.write_text(json.dumps({"name": name, "ts": ts, "why": why}))
    try:
        cli.chat_postMessage(channel=CHANNEL, thread_ts=ts,
                             text=reply(why, kind))
    except Exception as e:                                  # noqa: BLE001
        log(f"  {name}: posted, but the reply failed ({type(e).__name__})")
        return False
    log(f"  {name}: asked recruiting for a new one ({ts})")
    return True


def check_off(people, day: dt.date, *, live: bool, client=None,
              log=print) -> int:
    """A check mark on each post whose person now has "ID Uploaded" ticked."""
    n = 0
    for person in people:
        p = _file(person.name, day)
        if not (person.id_done and p.exists()):
            continue
        st = json.loads(p.read_text() or "{}")
        if not st.get("ts") or st.get("done"):
            continue
        if live:
            try:
                (client or _client()).reactions_add(
                    channel=CHANNEL, timestamp=st["ts"],
                    name="white_check_mark")
            except Exception as e:                          # noqa: BLE001
                if "already_reacted" not in str(e):
                    log(f"  {person.name}: check mark failed "
                        f"({type(e).__name__})")
                    continue
            p.write_text(json.dumps({**st, "done": True}))
        n += 1
    return n
