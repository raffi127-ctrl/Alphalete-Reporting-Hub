"""Ringover: the recruiters' phone system, and the other half of the audit.

WHY THIS EXISTS. The text audit can already see that the call is where
these recruiters lose people -- across the four accounts, bookings agreed
on a call show up at 14% against 47% when they are agreed by text, and the
gap holds at every booking lead time. The texts are readable, so they get
coached; the calls are not, so the single biggest leak gets a sentence of
inference. This reads the calls.

NOT RingCentral. automations/rc_contact_sync talks to RingCentral, which is
a different vendor doing a different job (B2B customer contacts on Taylor's
line). Ringover is what the recruiters log into -- the ARS doc lists it in
Day 1 homework beside Applicant Stream, Slack and Skool. The two share no
credentials, no base URL and no phone numbers. Do not reach for the RC
client here.

AUTH is one API key in a header, no OAuth dance:

    curl --header "Authorization: <key>" https://public-api.ringover.com/v2/calls

Megan makes it at Dashboard > Developer > API key, and the Rights chosen
at creation decide what this module can see. A key with no recording right
authenticates perfectly well and returns calls with no recording on them --
which reads exactly like a team that records nothing. probe() is what tells
the two apart, and it is why the first thing to run is a probe and not a
pull.

READ-ONLY. Every call here is a GET.
"""
from __future__ import annotations  # Lucy runs Python 3.9 -- keep lazy

import argparse
import json
import os
import re
import sys
from pathlib import Path

import requests

# THE KEY'S PREFIX PICKS THE HOST. Ringover is regional and the region
# lives in a SUBDOMAIN, not a TLD: a key beginning "US_" only works
# against public-api-us.ringover.com. Sent to the global host it
# authenticates far enough to be parsed and then fails with
# 401 {"error":"Invalid user"} — which reads like a permissions
# problem and is not one. Cost a day and a support ticket on
# 2026-10-08/09; Ringover support found it.
BASE = "https://public-api.ringover.com/v2"
REGION_HOSTS = {"US": "https://public-api-us.ringover.com/v2"}


def base_for(key):
    """The host this key belongs to, read off its prefix."""
    prefix = (key or "").split("_", 1)[0].upper()
    return REGION_HOSTS.get(prefix, BASE)
CREDS_PATH = (Path.home() / ".config" / "recruiting-report"
              / "ringover-key.json")
TIMEOUT_S = 45


class RingoverError(RuntimeError):
    pass


def key_path(slot=None):
    """Where a key lives. No slot = this machine's own team's key; a slot
    (e.g. "11280") is a second account's key kept beside it, so putting
    another office's key on a machine never replaces the first one
    (Carlos 2026-12-23: Raf's team's calls audited from Carlos's Mac)."""
    if not slot:
        return CREDS_PATH
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(slot))
    if not safe:
        raise RingoverError("slot {!r} has no usable characters".format(slot))
    return CREDS_PATH.with_name("ringover-key-{}.json".format(safe))


def api_key(slot=None):
    """The key, from the environment or the 600-mode file. A slot always
    reads its own file -- the environment key is the default team's."""
    env = os.environ.get("RINGOVER_API_KEY")
    if env and not slot:
        return env.strip()
    path = key_path(slot)
    if not path.exists():
        raise RingoverError(
            "no Ringover API key at {}. Make one at Dashboard > Developer > "
            "API key with the call and recording rights, then put it on this "
            "machine with `python -m automations.sms_audit.set_ringover_key{}` "
            "(hidden prompt -- it never reaches shell history or a log)."
            .format(path, " --slot " + str(slot) if slot else ""))
    data = json.loads(path.read_text(encoding="utf-8"))
    key = (data.get("api_key") or "").strip()
    if not key:
        raise RingoverError("{} has no 'api_key' in it".format(path))
    return key


def norm_phone(v):
    """Last 10 digits -- the only part two systems agree on.

    The same convention the rest of the audit uses, so a Ringover call and
    an AppStream applicant can be matched on it."""
    digits = re.sub(r"\D", "", str(v or ""))
    return digits[-10:] if len(digits) >= 10 else digits


def _get(path, params=None, key=None):
    key = key or api_key()
    r = requests.get(base_for(key) + path, params=params or {},
                     headers={"Authorization": key},
                     timeout=TIMEOUT_S)
    if r.status_code == 401:
        raise RingoverError(
            "Ringover rejected the key (401) on {}: {}. \"Invalid user\" "
            "here usually means the key belongs to another region — the "
            "prefix before the underscore picks the host, and only US_ is "
            "mapped so far. Anything else falls back to the global host."
            .format(base_for(key), (r.text or "").strip()[:120]))
    if r.status_code == 403:
        raise RingoverError(
            "the key authenticated but is not allowed {} (403). Its Rights "
            "were set when it was created; make a new one with the call and "
            "recording rights.".format(path))
    if r.status_code == 404:
        return None
    if r.status_code >= 400:
        raise RingoverError("Ringover {} on {}: {}".format(
            r.status_code, path, (r.text or "")[:300]))
    if not r.content:
        return None
    return r.json()


def calls(start_iso, end_iso, limit=50, key=None):
    """Calls in a window. [] means none in it -- never 'we could not look'.

    A failure raises; an empty window returns an empty list. The two must
    stay distinguishable or a dark key reads as a quiet week."""
    got = _get("/calls", {"start_date": start_iso, "end_date": end_iso,
                          "limit_count": limit}, key=key)
    if not got:
        return []
    return got.get("call_list") or []


def _first(d, *names):
    for n in names:
        v = d.get(n)
        if v:
            return v
    return None


# --- Empower: Ringover's own transcription -----------------------------------
# NOT LICENSED ON THIS ACCOUNT. Ringover support, 2026-10-13: "As of now,
# there are no licences of Empower on your side." So every route below
# returns 403 "insufficient permissions" and will keep doing so until
# somebody buys it. Left in place because the code is right and the day it
# is licensed it works, but DO NOT debug the 403 again — it is a product
# we do not own, not a setting.
#
# The documented flow is also not the one below: channel_id from /calls,
# POST public/empower/platform/:name/channel/:channelID to get the
# calluuid, then GET public/empower/call/:calluuid. uuid_of()'s trick of
# reading the uuid out of the recording URL was a workaround for not
# having that POST.
#
# We transcribe the recordings ourselves instead, for nothing:
# automations/sms_audit/call_transcribe.py --------------------------------
# Seen on Megan's screen 2026-10-08: a call detail panel carrying an AI
# Summary, a Recording player, and a speaker-separated Transcript with
# timestamps ("(313) 550-9905: Come on!" / "RH Alphalete Marketing: Hello,
# this is Josh from Educor Cole"). That is Empower, and it means we never
# transcribe audio ourselves -- we read what Ringover already wrote.
#
# These take the call's UUID, not its numeric call_id.

def empower_transcript(uuid, key=None):
    """Speaker-separated transcript, or None when the call has none."""
    return _get("/empower/call/{}".format(uuid), key=key)


def empower_summary(uuid, key=None):
    """Ringover's written summary of the call, or None."""
    return _get("/empower/call/{}/summary".format(uuid), key=key)


def empower_moments(uuid, key=None):
    """Ringover's 'key moments' for the call, or None."""
    return _get("/empower/call/{}/moments".format(uuid), key=key)


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
                   r"-[0-9a-f]{12}", re.I)


def uuid_of(call):
    """The id the Empower routes want, which is NOT on the call row.

    /calls returns call_id, cdr_id and channel_id — all numeric, all
    rejected by /empower/call/ with "expected string to be RFC 4122
    uuid". The real UUID is only ever seen embedded in the recording
    URL:

      https://cdn-us.ringover.com/records/1584209/
        ba127b5f-a5b1-4f48-a2e7-a10714cd8412-09-10-26-17h26-1469....mp3

    So a call with no recording has no Empower id either, and returns
    None rather than a numeric field that would 400."""
    for field in ("cdr_uuid", "call_uuid", "uuid"):
        v = call.get(field)
        if v and _UUID.match(str(v)):
            return str(v)
    rec = _first(call, "record", "recording", "record_url")
    found = _UUID.search(str(rec or ""))
    return found.group(0) if found else None


def describe(call):
    """What one call row actually carries, in the audit's own words."""
    rec = _first(call, "record", "recording", "record_url")
    return {
        "id": _first(call, "call_id", "id", "cdr_id"),
        "when": _first(call, "start_time", "date", "created_at"),
        "direction": _first(call, "direction", "type"),
        "seconds": call.get("total_duration") or call.get("duration"),
        "user": ((call.get("user") or {}).get("concat_name")
                 if isinstance(call.get("user"), dict) else call.get("user")),
        "their_number": norm_phone(
            _first(call, "to_number", "from_number", "contact_number") or ""),
        "recording": rec,
        # Ringover's own AI add-on. If their plan has it the transcript
        # arrives with the call and we never transcribe anything ourselves,
        # which is the difference between a cheap build and an expensive one.
        "transcript": _first(call, "transcription", "transcript",
                             "ai_transcription"),
    }


def probe(key=None, days=7, limit=25):
    """One round trip that answers every question the build depends on.

    Megan 2026-10-08 wants call recordings in the audit. Four things decide
    how that is built and none of them can be guessed from outside: whether
    the key can read calls at all, whether recordings come back on them,
    whether Ringover is already transcribing (their Empower add-on), and
    which users the key can see. Asking the API beats four rounds of me
    guessing at it -- the same reason probe_calls.py exists for AppStream."""
    import datetime as dt
    end = dt.datetime.utcnow()
    start = end - dt.timedelta(days=days)
    fmt = "%Y-%m-%dT%H:%M:%S.000Z"
    out = {"ok": False, "window_days": days}
    rows = calls(start.strftime(fmt), end.strftime(fmt), limit=limit, key=key)
    out["ok"] = True
    out["calls_seen"] = len(rows)
    if not rows:
        out["why"] = ("the key works but no calls came back for the last {} "
                      "days. Either nobody called, or this key's Rights do "
                      "not cover the team's users.".format(days))
        return out
    seen = [describe(c) for c in rows]
    out["fields_on_a_call"] = sorted(rows[0].keys())
    out["with_recording"] = sum(1 for s in seen if s["recording"])
    out["with_transcript"] = sum(1 for s in seen if s["transcript"])
    out["users"] = sorted({s["user"] for s in seen if s["user"]})
    out["sample"] = {k: v for k, v in seen[0].items() if k != "recording"}
    out["sample_has_recording"] = bool(seen[0]["recording"])

    # Empower is the whole cost question, so the probe answers it rather
    # than leaving it to be discovered mid-build. Try the longest call --
    # a 9-second one is not transcribed on any plan.
    longest = max(rows, key=lambda c: (c.get("total_duration")
                                       or c.get("duration") or 0))
    uid = uuid_of(longest)
    out["empower"] = {"tried_uuid": uid,
                      "seconds_of_that_call": (longest.get("total_duration")
                                               or longest.get("duration"))}
    if not uid:
        out["empower"]["why"] = (
            "no UUID on the call row, so the Empower routes cannot be "
            "addressed. The field names are in fields_on_a_call.")
        return out
    for name, fn in (("transcript", empower_transcript),
                     ("summary", empower_summary),
                     ("moments", empower_moments)):
        try:
            got = fn(uid, key=key)
        except RingoverError as e:
            out["empower"][name] = "FAILED: {}".format(e)
            continue
        out["empower"][name] = "nothing returned" if not got else got
    return out


def who(days=14, key=None, now=None, slot=None):
    """Whose calls this machine's key can see -- COUNTS ONLY.

    Carlos 2026-12-23: one of the Lucy machines should hold Raf's Ringover
    key, so his admins' calls can get the same audit Carlos's got. This
    answers which machine, and whose team the key covers, without printing
    the key, a phone number or a word anyone said -- safe for a queue
    result cell. Per user: calls in the window and how many are recorded."""
    import datetime as dt
    if key:
        src = "given"
    elif os.environ.get("RINGOVER_API_KEY") and not slot:
        src = "env"
    elif key_path(slot).exists():
        src = "file" + (":" + str(slot) if slot else "")
    else:
        return {"key": "none", "path": str(key_path(slot))}
    key = key or api_key(slot)
    head = key.split("_", 1)[0] if "_" in key else ""
    out = {"key": src, "region": head.upper() if 0 < len(head) <= 4 else "global"}
    days = max(1, min(int(days), 15))   # /calls refuses a window over 15 days
    end = now or dt.datetime.utcnow()
    start = end - dt.timedelta(days=days)
    fmt = "%Y-%m-%dT%H:%M:%S.000Z"
    users, total, off = {}, 0, 0
    while True:
        got = _get("/calls", {"start_date": start.strftime(fmt),
                              "end_date": end.strftime(fmt),
                              "limit_count": 1000, "limit_offset": off},
                   key=key) or {}
        rows = got.get("call_list") or []
        for c in rows:
            d = describe(c)
            u = users.setdefault(d["user"] or "(no user)", [0, 0])
            u[0] += 1
            u[1] += 1 if d["recording"] else 0
        total += len(rows)
        if len(rows) < 1000 or off >= 50000:
            break
        off += 1000
    out["window_days"] = days
    out["calls"] = total
    out["users"] = {n: {"calls": a, "recorded": b} for n, (a, b) in
                    sorted(users.items(), key=lambda kv: -kv[1][0])}
    return out


def who_line(got):
    """One line for the result cell: key, then the busiest users."""
    if got.get("key") == "none":
        return "WHO no Ringover key on this machine ({})".format(got.get("path"))
    top = ", ".join("{} {}/{}".format(n, v["calls"], v["recorded"])
                    for n, v in list(got.get("users", {}).items())[:6])
    return "WHO key={} region={} last {}d: {} calls. calls/recorded: {}".format(
        got["key"], got["region"], got["window_days"], got["calls"], top or "-")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--probe", action="store_true",
                    help="report what this key can actually see, and stop")
    ap.add_argument("--who", action="store_true",
                    help="counts only: does this machine have a key, and "
                         "whose calls it sees (no numbers, no words)")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--slot", default=None,
                    help="read a second account's key (set_ringover_key "
                         "--slot NAME), e.g. 11280")
    a = ap.parse_args(argv)
    if a.who:
        try:
            got = who(days=a.days, slot=a.slot)
        except RingoverError as e:
            print("WHO key present but Ringover refused it: {}".format(
                str(e)[:200]))
            return 1
        print(json.dumps(got, indent=2, default=str))
        print(who_line(got))
        return 0
    if not a.probe:
        ap.error("nothing to do yet -- run with --probe or --who")
    try:
        got = probe(key=api_key(a.slot), days=a.days)
    except RingoverError as e:
        print("[ringover] {}".format(e), file=sys.stderr)
        return 1
    print(json.dumps(got, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
