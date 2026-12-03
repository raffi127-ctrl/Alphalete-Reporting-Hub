"""Is every open ad's applicant mail reaching ApplicantStream?

WHY (Carlos 2026-12-01). Hawk's 'AT&T Sales Representative' (Dallas 75211,
posted 11/30) took 21 applicants on Indeed and not one reached ApplicantStream.
It was spotted by eye a day and $100 later. Carlos: "can you send a message to
Maddie Buck and I on Slack together when something like this happens".

WHAT IT COMPARES, per open ad on the newest block of 'carlos' live ads':

  Indeed's side          'Ad Ledger' (applicants on the jobs list, read 3x a
                         day) and 'Ad Daily' (applies per posting per day)
  ApplicantStream's side the tracker's own Ad Pull, and the per-day pull on
                         'Ad Sales Data' (columns AC..AI, Monday..Sunday)

TWO WAYS AN AD IS BROKEN:

  never   Indeed has NEW_MIN or more applicants, the ad is over NEW_HOURS old,
          and ApplicantStream has none at all.
  stopped ApplicantStream had some, then a whole day went by -- DAY_MIN or
          more applies on Indeed yesterday -- with none yesterday and none so
          far today.

Both compare an OLDER Indeed number with a NEWER ApplicantStream number (the
ledger reads Indeed at 6:15 / 2:15 / 9:15; the board refreshes every half hour
7:05am-9:35pm), so the lag between them can only hide a problem for a few
hours, never invent one. Run it after the ledger, not before.

WHO SAYS IT. Lucy, in ONE GROUP MESSAGE with Carlos and Maddie Buck -- the
same way the billing check writes to Megan, Eve and Carlos. The first cut sent
it from Carlos's own Slack to a second, unused "Maddie Buck" account; Carlos,
the same hour: "wrong maddie. and i dont want it coming from me. i want it
from you in a group message like you send to megan eve and i". So it runs
where Lucy's Slack sign-in is: the last step of Carlos's half-hourly board
pass on Lucy 2 (deploy/ad_sales_board_carlos.sh), right after the board has
re-read ApplicantStream.

    python -m automations.ad_ledger.intake_watch            # print only (JSON)
    python -m automations.ad_ledger.intake_watch --send     # Lucy sends, then remembers
    python -m automations.ad_ledger.intake_watch --told KEY [KEY ...]

An ad is told once when it is first seen broken, once each following day while
it still is, and once when it comes back or is closed. Nothing is sent before
SEND_FROM_HOUR; whatever is found earlier waits for the first pass after it.
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import json
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

from automations.ad_ledger import store

TRACKER_TAB, DATA_TAB = "carlos' live ads", "Ad Sales Data"
NEW_MIN = 5          # applicants on Indeed before "none arrived" means something
NEW_HOURS = 3        # ...and the ad has to be at least this old when Indeed was read
DAY_MIN = 5          # applies on Indeed in one day before "none that day" means something
STALE_HOURS = 12     # an Indeed read older than this is not judged against (the sweeps are 4am, 2:30pm, 8pm: 10.5 h apart at most)
DAY_COL0 = 28        # 'Ad Sales Data' column AC = Monday's pull; AI = Sunday's
SEND_FROM_HOUR = 8   # the board's first pass is 7:05am; nobody is pinged before 8
# THE GROUP: Carlos and Maddie Buck. There are TWO Slack accounts named Maddie
# Buck. U09HN07PPU5 is the one she uses (and the one ad_photo_threads already
# writes to); U0AN0E5LQ92 is a second, silent one -- do not "correct" this id
# from a name search, which returns only the silent one.
PEOPLE = ("U046G04P5LG", "U09HN07PPU5")


def state_path():
    return store.root() / "output" / "ad_ledger" / "intake_watch.json"


def _int(v) -> int:
    s = re.sub(r"[^0-9.\-]", "", str(v if v is not None else ""))
    try:
        return int(float(s)) if s else 0
    except ValueError:
        return 0


def _when(v) -> Optional[dt.datetime]:
    s = str(v or "").strip()
    for f in ("%m/%d/%Y %I:%M %p", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, f)
        except ValueError:
            pass
    return None


def _cell(row: List, i: int) -> str:
    return str(row[i]).strip() if len(row) > i and row[i] is not None else ""


def _same_account(a: str, b: str) -> bool:
    """'Hawk Specialized Marketing' and the inbox name 'Hawkspecialized
    Marketing' / 'ironsalesteam' vs 'Iron Sales Group': the first five letters
    agree. (Five, not four: 'Haus...' and 'Hawk...' share three.)"""
    x, y = [q[3:] if q.startswith("new") and len(q) > 6 else q
            for q in (store.squeeze(a), store.squeeze(b))]
    n = min(len(x), len(y), 5)
    return n >= 4 and x[:n] == y[:n]


def open_ads(tracker: List[List]) -> Tuple[List[Dict], bool]:
    """(open ads on the newest week block, settled?). settled is False while
    the tracker's computed columns are still loading -- nothing is judged then."""
    rows = [r for r in tracker[1:] if _cell(r, 5)]
    if not rows:
        return [], False
    # the newest Week Ending wherever it sits -- Carlos sorts this tab himself
    week = max((_when(_cell(r, 0)) or dt.datetime.min, _cell(r, 0)) for r in rows)[1]
    out, settled = [], True
    for r in rows:
        if _cell(r, 0) != week:
            continue
        pull = _cell(r, 10)
        if pull.startswith("#") or pull.startswith("Loading"):
            settled = False
        if _cell(r, 2):                       # closed
            continue
        loc = _cell(r, 8)
        z = re.search(r"(\d{5})\s*$", loc)
        out.append({"account": _cell(r, 3), "title": _cell(r, 5), "location": loc,
                    "city": loc.split(",")[0].strip(), "zip": z.group(1) if z else "",
                    "posted": _when(_cell(r, 1)), "posted_text": _cell(r, 1), "pull": _int(pull)})
    return out, settled


def ledger_posting(ad: Dict, ledger: List[List]) -> Optional[Dict]:
    """The OPEN posting on 'Ad Ledger' this tracker row is: same title, zip and
    account; the newest when it was reposted."""
    best = None
    for r in ledger[1:]:
        if (store.squeeze(_cell(r, 2)) != store.squeeze(ad["title"]) or _cell(r, 4) != ad["zip"]
                or store.squeeze(_cell(r, 1)) != store.squeeze(ad["account"]) or _cell(r, 6) != "Open"):
            continue
        if best is None or _cell(r, 5) > best["posted"]:
            best = {"key": _cell(r, 0), "posted": _cell(r, 5),
                    "indeed": max(_int(_cell(r, 9)), _int(_cell(r, 13))), "read": _when(_cell(r, 20))}
    return best


def indeed_day(key: str, day: dt.date, daily: List[List]) -> Optional[int]:
    """Applies Indeed counted for this posting on `day`; None when the ledger
    has no row for that day (not read, or the ad did not run)."""
    iso = day.isoformat()
    for r in daily[1:]:
        if _cell(r, 0) == key and _cell(r, 1) == iso:
            return _int(_cell(r, 9))
    return None


def stream_day(ad: Dict, day: dt.date, data: List[List]) -> Optional[int]:
    """ApplicantStream's pull for this ad on `day`; 0 when that week's block is
    there and the ad is not in it; None when the block itself is missing."""
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    block = [r for r in data[1:] if _cell(r, 10) == monday]
    if not block:
        return None
    n = 0
    for r in block:
        if (store.squeeze(_cell(r, 4)) == store.squeeze(ad["title"])
                and _cell(r, 5).split(",")[0].strip().lower() == ad["city"].lower()
                and _same_account(_cell(r, 2), ad["account"])):
            n += _int(_cell(r, DAY_COL0 + day.weekday()))
    return n


def stream_ever(ad: Dict, data: List[List]) -> int:
    """This ad's pull over every week on 'Ad Sales Data'. 0 while the tracker
    shows a pull means the two spell the ad differently -- then a quiet day
    there proves nothing."""
    return sum(_int(_cell(r, 6)) for r in data[1:]
               if store.squeeze(_cell(r, 4)) == store.squeeze(ad["title"])
               and _cell(r, 5).split(",")[0].strip().lower() == ad["city"].lower()
               and _same_account(_cell(r, 2), ad["account"]))


def account_week(ad: Dict, day: dt.date, data: List[List]) -> Optional[int]:
    """Everything ApplicantStream got from this ACCOUNT this week, any title --
    tells 'the inbox is dead' from 'this one posting is pointed elsewhere'."""
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    block = [r for r in data[1:] if _cell(r, 10) == monday]
    if not block:
        return None
    return sum(_int(_cell(r, 6)) for r in block if _cell(r, 2) and _same_account(_cell(r, 2), ad["account"]))


def _esc(v) -> str:
    """Slack reads & < > as markup: 'AT&T' has to travel as 'AT&amp;T'."""
    return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _clock(d: dt.datetime) -> str:
    return d.strftime("%a %m/%d %I:%M %p").replace(" 0", " ")


def _text(ad: Dict, kind: str, lines: List[str], day_no: int, check: str) -> str:
    head = {"never": "Applicants on this ad are not reaching ApplicantStream:",
            "stopped": "Applicants on this ad stopped reaching ApplicantStream:"}[kind]
    if day_no > 1:
        head = "Still broken (day %d). %s" % (day_no, head)
    body = ["• *Ad:* %s" % _esc(ad["title"]), "• *Account:* %s" % _esc(ad["account"]),
            "• *Location:* %s" % _esc(ad["location"]), "• *Posted:* %s" % _esc(ad["posted_text"])] + lines
    return ":rotating_light: *Ad alert*\n%s\n%s\n\n%s" % (head, "\n".join(body), check)


def judge(tracker: List[List], ledger: List[List], daily: List[List], data: List[List],
          state: Dict, now: dt.datetime) -> Dict:
    """Pure: the sheets as rows + what was already told -> what to say now.
    Returns {checked, alerts[{key, kind, text}], recovered[{key, text}],
    skipped[...], note}. Changes nothing; `told()` is what remembers."""
    out = {"checked": 0, "alerts": [], "recovered": [], "skipped": [], "note": ""}
    ads, settled = open_ads(tracker)
    if not ads:
        out["note"] = "the tracker read empty -- nothing judged"
        return out
    if not settled:
        out["note"] = "the tracker's Ad Pull column is still loading -- nothing judged"
        return out
    if len(ads) >= 3 and not any(a["pull"] for a in ads):
        # 2026-12-03 9:17am: for three minutes the feed came through with its
        # ad names and none of its numbers, and EVERY ad read 0. Three or more
        # open ads all at zero is the feed reloading, not every inbox dead.
        out["note"] = "every open ad reads 0 pull -- the feed is reloading, nothing judged"
        return out
    today, yday = now.date(), now.date() - dt.timedelta(days=1)
    if stream_day(ads[0], today, data) is None:
        out["note"] = "'Ad Sales Data' has no block for this week -- nothing judged"
        return out
    broken, fine = {}, set()
    for ad in ads:
        name = "%s (%s, %s)" % (ad["title"], ad["account"], ad["location"])
        p = ledger_posting(ad, ledger)
        if p is None:
            out["skipped"].append("%s: not on the ledger yet" % name)
            continue
        if p["read"] is None or (now - p["read"]).total_seconds() > STALE_HOURS * 3600:
            out["skipped"].append("%s: Indeed was last read over %d hours ago" % (name, STALE_HOURS))
            continue
        out["checked"] += 1
        kind, lines, check = "", [], ""
        if ad["pull"] == 0:
            age = (p["read"] - ad["posted"]).total_seconds() / 3600 if ad["posted"] else NEW_HOURS
            if p["indeed"] >= NEW_MIN and age >= NEW_HOURS:
                kind = "never"
                rest = account_week(ad, today, data)
                lines = ["• *Indeed:* %d applicants as of %s" % (p["indeed"], _clock(p["read"])),
                         "• *ApplicantStream:* 0 for this ad" + (
                             "; %d from this account's other ads this week" % rest if rest
                             else "; 0 from this account this week")]
                check = "First thing to check: where this posting sends its applications."
        elif stream_ever(ad, data) == 0:
            out["skipped"].append("%s: the tracker shows a pull but 'Ad Sales Data' has no line for it" % name)
            continue
        else:
            was, got_y, got_t = indeed_day(p["key"], yday, daily), stream_day(ad, yday, data), stream_day(ad, today, data)
            if was is not None and was >= DAY_MIN and got_y == 0 and got_t == 0:
                kind = "stopped"
                lines = ["• *Indeed:* %d applicants yesterday (%s)" % (was, yday.strftime("%a %m/%d")),
                         "• *ApplicantStream:* 0 yesterday and 0 so far today (%d before that)" % ad["pull"]]
                check = "First thing to check: whether this account's inbox is still feeding ApplicantStream."
        if not kind:
            fine.add(p["key"])
            continue
        seen = state.get(p["key"]) or {}
        first = seen.get("first") or today.isoformat()
        broken[p["key"]] = name
        if seen.get("told") == today.isoformat():
            continue
        day_no = (today - dt.date.fromisoformat(first)).days + 1
        out["alerts"].append({"key": p["key"], "kind": kind, "first": first,
                              "text": _text(ad, kind, lines, day_no, check)})
    for key, seen in state.items():
        if key in broken or not seen.get("told"):
            continue
        if key in fine:
            why = "is reaching ApplicantStream again."
        elif not out["skipped"]:        # every open ad was judged and this one is not among them
            why = "is no longer open, so this alert is closed."
        else:
            continue                    # could not look at everything: say nothing yet
        out["recovered"].append({"key": key, "text": ":white_check_mark: *Ad alert cleared*\n%s %s"
                                 % (_esc(seen.get("name") or key), why)})
    out["names"] = broken
    return out


def told(state: Dict, result: Dict, keys: List[str], today: dt.date) -> Dict:
    """Remember that these keys' messages went out today."""
    first = {a["key"]: a["first"] for a in result.get("alerts", [])}
    for k in keys:
        if k in first:
            state[k] = {"first": first[k], "told": today.isoformat(), "name": (result.get("names") or {}).get(k, k)}
        elif k in state and any(r["key"] == k for r in result.get("recovered", [])):
            del state[k]
    return state


def _lucy_group(text: str) -> None:
    """One group message from Lucy to PEOPLE. Refuses (SystemExit) on a machine
    whose Slack sign-in is not Lucy's -- it must never go out under a person's name."""
    from automations.icd_alerts import post as P
    P._group_dm(list(PEOPLE), text)


def send(state: Dict, result: Dict, now: dt.datetime, say=None, log=print) -> Dict:
    """Send what `judge` found and remember each one AS it goes, so a failure
    half way leaves the rest for the next pass instead of repeating the first."""
    todo = list(result.get("alerts", [])) + list(result.get("recovered", []))
    if not todo:
        return state
    if now.hour < SEND_FROM_HOUR:
        log("intake watch: %d message(s) held until %d:00" % (len(todo), SEND_FROM_HOUR))
        return state
    for item in todo:
        try:
            (say or _lucy_group)(item["text"])
        except (Exception, SystemExit) as e:  # noqa: BLE001 -- not sent = not remembered = tried again next pass
            log("intake watch: NOT sent (%s: %s) -- %s" % (type(e).__name__, str(e).split("\n")[0][:140], item["key"]))
            continue
        told(state, result, [item["key"]], now.date())
        log("intake watch: sent -- %s" % item["key"])
    return state


def read_sheets():
    from automations.recruiting_report.fill import open_by_key
    van = open_by_key(store.BOOK_ID)
    get = lambda tab, rng: van.worksheet(tab).get(rng) or []   # noqa: E731 -- formatted values, as Carlos sees them
    return (get(TRACKER_TAB, "A1:O400"), get(store.LEDGER_TAB, "A1:U400"),
            get(store.DAILY_TAB, "A1:L6000"), get(DATA_TAB, "A1:AI600"))


def _load() -> Dict:
    try:
        return json.loads(state_path().read_text())
    except (OSError, ValueError):
        return {}


def _save(st: Dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=0, sort_keys=True))
    os.replace(tmp, p)


def _requested_picture() -> None:
    """A live-ads picture Carlos asked for rides on this pass: it is the one
    job of his that runs often on a machine holding Lucy's Slack token (see
    live_ads_post.py). First, and inside its own try: a bad tracker read or a
    Slack refusal there must never cost the watch its pass, nor the reverse."""
    stamp = lambda m: print("%s  %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), m), flush=True)   # noqa: E731
    try:
        from automations.ad_ledger import live_ads_post
        live_ads_post.deliver_if_asked(log=stamp)
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- SystemExit: this machine does not post as Lucy
        stamp("live ads picture: NOT sent (%s: %s)" % (type(e).__name__, str(e).split("\n")[0][:160]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="Lucy sends each message to the group, then remembers it")
    ap.add_argument("--told", nargs="*", default=None, metavar="KEY",
                    help="these keys' messages were sent: do not repeat them today")
    a = ap.parse_args(argv)
    if a.send:
        _requested_picture()
    now, state = dt.datetime.now(), _load()
    try:
        result = judge(*read_sheets(), state, now)
    except Exception as e:  # noqa: BLE001 -- a Google hiccup must read as "not checked", never as "all fine"
        print(json.dumps({"error": "could not read the sheets: %s" % str(e).split("\n")[0][:160]}))
        return 1
    if a.told is not None:
        _save(told(state, result, a.told, now.date()))
        print(json.dumps({"remembered": a.told}))
        return 0
    if a.send:
        stamp = lambda m: print("%s  %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), m), flush=True)   # noqa: E731
        stamp("intake watch: %d ad(s) judged, %d broken to say, %d cleared to say%s%s" % (
            result["checked"], len(result["alerts"]), len(result["recovered"]),
            "; not judged: " + " | ".join(result["skipped"]) if result["skipped"] else "",
            "; " + result["note"] if result["note"] else ""))
        _save(send(state, result, now, log=stamp))
        return 0
    result.pop("names", None)
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
