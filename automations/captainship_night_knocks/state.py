"""What one night already did — the file that makes a 5-minute tick safe.

The sender wakes ~170 times a night and must send each wave exactly once. Two
things have to survive between ticks: WHICH waves already went out (the marker
set `schedule.due` takes as `done`) and the THREAD each captain's night is
hanging off (a reply needs the first message's id, and the process that sent it
exited four hours ago). Both live here, one JSON file per knocking night.

THE FILE IS KEYED BY THE ICDs' OWN DATE, never the runner's. At 9 PM Eastern it
is already tomorrow in UTC and still today in Denver; "has this captain had his
Eastern wave tonight" is a question about their calendar. Same reason
`schedule.Due.marker` carries that date.

WRITES ARE WHOLE-FILE AND IMMEDIATE, right after each send. A tick that dies
between sending and recording would re-send that wave on the next pass — a
duplicate reply in a captain's thread — so the window between those two events
is kept as small as a write can make it.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

DIR = Path("output") / "night_knocks"


def path_for(local_date: dt.date) -> Path:
    return DIR / ("state_%s.json" % local_date.isoformat())


def load(local_date: dt.date) -> dict:
    try:
        raw = json.loads(path_for(local_date).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no file yet is the ordinary first tick
        raw = {}
    raw.setdefault("sent", {})
    raw.setdefault("threads", {})
    raw.setdefault("failures", [])
    raw.setdefault("notice", None)
    return raw


def save(local_date: dt.date, data: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    path_for(local_date).write_text(json.dumps(data, indent=2, sort_keys=True),
                                    encoding="utf-8")


def markers(data: dict) -> set:
    return set((data.get("sent") or {}).keys())


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def record_sent(data: dict, marker: str, message_id: str,
                captain_key: str, thread: dict) -> dict:
    data.setdefault("sent", {})[marker] = {"at": _now(),
                                           "message_id": message_id}
    data.setdefault("threads", {})[captain_key] = thread
    return data


def office_marker(office: str, local_date: dt.date) -> str:
    """One office's mail, once per night — whichever captainship lists it."""
    return "%s:%s" % (" ".join((office or "").lower().split()),
                      local_date.isoformat())


def office_sent(data: dict, office: str, local_date: dt.date) -> bool:
    return office_marker(office, local_date) in (data.get("offices") or {})


def record_office_sent(data: dict, office: str, local_date: dt.date,
                       message_id: str, captain_key: str,
                       to_addrs: List[str]) -> dict:
    """Written right after EACH office's send, so a tick that dies halfway
    through a wave re-sends nobody who already got theirs."""
    data.setdefault("offices", {})[office_marker(office, local_date)] = {
        "at": _now(), "message_id": message_id, "captain": captain_key,
        "to": list(to_addrs)}
    return data


def record_wave_done(data: dict, marker: str, captain_key: str,
                     n_sent: int) -> dict:
    """The wave's marker (what schedule.due skips). Per-office mails have no
    thread, so `sent` carries the count instead of a Message-ID."""
    data.setdefault("sent", {})[marker] = {"at": _now(), "offices": n_sent,
                                           "captain": captain_key}
    return data


def record_failure(data: dict, *, captain_key: str, label: str,
                   reason: str, kind: str = "wave") -> dict:
    """One line per thing that went wrong tonight. This is what the failure
    notice reads back: it must say WHY, not just that nothing arrived.

    kind="wave"   the whole email for that captain/wave did not go out.
    kind="office" the email went, but one office's board was missing from it
                  (Eve 2026-09-14: "necesitamos ser avisados para poder reparar
                  esa oficina aunque el resto se envíe")."""
    # THE SAME FAILURE TWICE IS ONE LINE. A wave whose capture dies stays
    # open and is retried every 5-minute tick until its grace runs out, so a
    # dead ownerville session used to append the identical line ~7 times per
    # captain: the 11/19 notice listed the Pacific wave 49 times for 7
    # captains, and every retry re-mailed Eve the same "NOT sent" alert.
    # Repeats now bump `repeats` on the first line; see is_new_failure.
    reason = reason[:600]
    for f in data.setdefault("failures", []):
        if (f.get("captain"), f.get("wave"), f.get("kind"),
                f.get("reason")) == (captain_key, label, kind, reason):
            f["repeats"] = int(f.get("repeats") or 0) + 1
            f["last_at"] = _now()
            return data
    data["failures"].append(
        {"at": _now(), "captain": captain_key, "wave": label,
         "reason": reason, "kind": kind})
    return data


def is_new_failure(data: dict, *, captain_key: str, label: str,
                   reason: str, kind: str = "wave") -> bool:
    """False when record_failure would only bump an existing line — the
    caller must not count it as a new failure (nor alert about it again)."""
    key = (captain_key, label, kind, reason[:600])
    return not any((f.get("captain"), f.get("wave"), f.get("kind"),
                    f.get("reason")) == key
                   for f in (data.get("failures") or []))


def _failure_office(f: dict) -> str:
    """The office an office failure is about: every reason starts with the
    office's display name and " — " (run.py capture_boards / send_wave)."""
    return " ".join((f.get("reason") or "").split(" — ", 1)[0].lower().split())


def office_failures(data: dict) -> List[Dict[str, str]]:
    """Office failures whose owner STILL has no mail tonight.

    A failure a later tick fixed is not one: on 12/15 Sebastian Gutierrez's
    board failed and Mercy Ohiokhai's send hit a DNS blip, the next tick
    mailed both, and the morning notice still told Eve they "got no email".
    The state file is one night's, so the office name alone identifies its
    sent marker."""
    sent = {m.rsplit(":", 1)[0] for m in (data.get("offices") or {})}
    return [f for f in (data.get("failures") or [])
            if f.get("kind") == "office" and _failure_office(f) not in sent]


def wave_failures(data: dict) -> List[Dict[str, str]]:
    return [f for f in (data.get("failures") or []) if f.get("kind") != "office"]


def thread_for(data: dict, captain_key: str) -> Optional[dict]:
    return (data.get("threads") or {}).get(captain_key)


def sent_captains(data: dict) -> List[str]:
    return sorted({m.split(":", 1)[0] for m in (data.get("sent") or {})})


def failures(data: dict) -> List[Dict[str, str]]:
    return list(data.get("failures") or [])


def notice_sent(data: dict) -> bool:
    return bool(data.get("notice"))


def record_notice(data: dict, message_id: str) -> dict:
    data["notice"] = {"at": _now(), "message_id": message_id}
    return data
