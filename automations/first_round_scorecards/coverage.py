"""1st Round Recordings Check -- was every 1st round that happened recorded?

Eve, 2026-12-02: the scorecards grade what Fathom recorded, but nothing says
what WASN'T recorded. Here, per day:

    happened  AppStream's Weekly Calendar: every slot of the owner's calendar
              with at least one applicant marked 'Interview Completed' (a
              slot where everyone was a No Show needs no recording). The 1st
              round is a group interview: ONE recording covers the slot, so
              this counts slots, not applicants.
    recorded  Fathom: a recording on the owner's Zoom (ZOOMS INFO) that
              starts between EARLY_MIN before and LATE_MIN after the slot.

A slot with no recording = missing. Each one goes to the interviewer whose
recording on that owner's Zoom is closest in time that day (the names come
from the day's audit docs, board.scores); no recording at all that day = the
line carries the Zoom's name instead.

Where: #ars-recruiting-numbers, ONE thread per week ("1st Round Recordings
Check - WE 12.6"), pinned (last week's unpinned), one reply per day in blocks:

    📅 Monday 12/1
    ⚠️ Valentina - 6 interviews · 4 recorded
       Missing: 10:15 AM, 2:45 PM
    ✅ Everyone else recorded all their interviews

Only Fathom for now. Interviewers who upload to Google Drive instead are
waiting on the girls' answer (Eve 12/2): until then their missing slots read
as missing.

    python -m automations.first_round_scorecards.coverage --date 2026-12-01            # dry-run: print
    python -m automations.first_round_scorecards.coverage --date 2026-12-01 --preview-to-eve --post
    python -m automations.first_round_scorecards.coverage --post                       # LIVE
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

# run.py runs it after the 6 PM post (live since Eve OKd the sample, 12/2).
LIVE = True
CHANNEL_ID = "C0C42793AKS"          # #ars-recruiting-numbers (Eve, 2026-12-02)
STATE = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "coverage.json"
EARLY_MIN = 15                      # a recording this early still covers the slot
LATE_MIN = 29                       # ... or this late (slots are 30 min apart)
COMPLETED = "interview completed"   # AppStream's status for who showed up
SHIFTS = (0, 1, -1, 2)              # office clock minus Central, in hours

# The owner (as ZOOMS INFO names it) -> the AppStream calendars their 1st
# rounds book on, where the other lists don't say it or say it differently.
# Raf's funnels: 11280 = his main one, 23965 = Algemar's, 24065 = the Zoom
# "RAF 3rd FUNNEL" (named "Rafael Hidalgo 2nd Funnel" in the sheet).
OWNER_OFFICES: Dict[str, List[str]] = {
    "Rafael Hidalgo": ["11280"],
    "Rafael Hidalgo 2nd Funnel": ["24065"],
    "Algemar Kennel": ["23965"],
    "Hasan Salame": ["24337", "24279"],
    "Max Amed": ["23066"],               # Maxamad Aden
    "José Velazquez": ["22434"],         # Jose Velasquez
    "Roshan Ahmad": ["19833"],           # Roshan Amin Ahmad
    # Andre Burton (22041) out 2026-12-09: office closed (Eve).
}
# Two spellings of one owner in ZOOMS INFO -> one line
ALIASES = {"Geoge Delgado": "George Delgado"}
# Owners whose 1st rounds are recorded outside Fathom (Camila 12/3: Jairo's
# "graban por su cuenta" -> Drive). Listed as not checked instead of red,
# until their Drive folder is shared and read.
OWN_RECORDING = {"Jairo Ruiz"}
# Tagged once, on the post that opens each week's thread (Eve, 2026-12-03):
# Camila Hornos Kraschinsky, Perla Falabella (resources/owner-slack-ids.md)
TAG_ON_OPEN = ("U07FWSYP3NV", "U07R68ZGHT6")


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(re.split(r"[^a-z]+", s.lower())).strip()


def offices_for(owner: str) -> List[str]:
    """The owner's AppStream calendars; [] = not known (that owner isn't checked)."""
    if owner in OWNER_OFFICES:
        return list(OWNER_OFFICES[owner])
    try:
        from automations.ad_photo_threads import config as ads
        for o in ads.OFFICES:
            if _fold(o.get("owner", "")) == _fold(owner):
                ids = [s["office_id"] for s in o.get("sources", []) if s.get("office_id")]
                if ids:
                    return ids
    except Exception:  # noqa: BLE001
        pass
    from automations.first_round_scorecards import appstream
    return sorted(appstream.own_offices(owner))


def served(accounts: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, object]]:
    """{owner: {zooms: [names], am: bool, pm: bool}} -- every owner a Zoom
    serves, and in which half of the day (a morning-only owner's afternoon
    1st rounds run somewhere else, so they aren't asked of this Zoom)."""
    from automations.first_round_scorecards import checker
    out: Dict[str, Dict[str, object]] = {}
    for a in accounts.values():
        for half, who in (("am", a.get("morning", "")), ("pm", a.get("afternoon", ""))):
            who = (who or "").strip()
            if who in checker._NO_OFFICE or who in checker.NOT_AUDITED:
                continue
            o = out.setdefault(who, {"zooms": [], "am": False, "pm": False})
            o[half] = True
            if a.get("zoom") and a["zoom"] not in o["zooms"]:
                o["zooms"].append(a["zoom"])
    return out


def _at(day: dt.date, t: dt.time) -> dt.datetime:
    from automations.first_round_scorecards import fathom
    return dt.datetime.combine(day, t, fathom.CT)


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _hit(slot_ct: dt.datetime, recs) -> bool:
    return any(-EARLY_MIN * 60 <= (s - slot_ct).total_seconds() <= LATE_MIN * 60 for s, _ in recs)


def check(day: dt.date, bookings: List[Dict], recordings: List[Tuple[str, dt.datetime, str]],
          owners: Dict[str, Dict[str, object]], offices: Dict[str, List[str]]):
    """Pure: (lines, unchecked).
    bookings   [{office, time 'H:MM AM', status}] off AppStream
    recordings [(owner, start CT, interviewer name or '')]
    lines      [{who, owner, slots, recorded, missing [datetime]}], one per
               interviewer (or Zoom) that had interviews
    unchecked  owners with no AppStream calendar on file"""
    from automations.first_round_scorecards import appstream, zooms
    merged: Dict[str, Dict[str, object]] = {}
    from automations.first_round_scorecards import checker
    for o, info in owners.items():
        if o in checker.NOT_AUDITED or o in OWN_RECORDING:
            continue
        m = merged.setdefault(ALIASES.get(o, o), {"zooms": [], "am": False, "pm": False})
        m["am"], m["pm"] = m["am"] or info["am"], m["pm"] or info["pm"]
        m["zooms"] += [z for z in info["zooms"] if z not in m["zooms"]]
    owners = merged
    recordings = [(ALIASES.get(o, o), s, n) for o, s, n in recordings]
    # An office Lucy can't open leaves AppStream on the office read before it,
    # so its rows come back as a copy of that one (Andre 22041 = Jairo 21270,
    # 12/1): a calendar identical to an earlier one is not read at all.
    seen, copies = {}, set()
    for off in dict.fromkeys(b.get("office") for b in bookings):
        sig = frozenset((b.get("time"), b.get("name")) for b in bookings if b.get("office") == off)
        if sig in seen:
            print(f"calendar {off} is a copy of {seen[sig]} (no access?) - not checked")
            copies.add(off)
        else:
            seen[sig] = off
    lines: Dict[Tuple[str, str], Dict] = {}
    unchecked = []
    for owner, info in sorted(owners.items()):
        offs = [x for x in (offices.get(owner) or offices.get(
            next((k for k, v in ALIASES.items() if v == owner), ""), []) or []) if x not in copies]
        if not offs:
            unchecked.append(owner)
            continue
        slots = set()
        for b in bookings:
            t = appstream.slot_time(b.get("time", ""))
            if (t and b.get("office") in offs
                    and (b.get("status") or "").strip().lower() == COMPLETED):
                pm = t >= zooms.AFTERNOON_FROM
                if (pm and info["pm"]) or (not pm and info["am"]):
                    slots.add(_at(day, t))
        if not slots:
            continue
        recs = [(s, n) for o, s, n in recordings if o == owner]
        named = [(s, n) for s, n in recs if n]
        fallback = " / ".join(info["zooms"]) or owner
        # AppStream shows the OFFICE's own clock (Samuel's Miami 4:15 PM is
        # 3:15 PM Central): the shift that lines the most slots up with the
        # recordings wins, no shift on a tie. Times shown stay AppStream's.
        shift = max(SHIFTS, key=lambda h: (sum(_hit(sl - dt.timedelta(hours=h), recs)
                                               for sl in slots), -abs(h)))
        for slot in sorted(slots):
            ct = slot - dt.timedelta(hours=shift)
            hit = _hit(ct, recs)
            who = (min(named, key=lambda r: abs((r[0] - ct).total_seconds()))[1]
                   if named else fallback)
            ln = lines.setdefault((who, owner), {"who": who, "owner": owner, "slots": 0,
                                                 "recorded": 0, "missing": [], "got": []})
            ln["slots"] += 1
            if hit:
                ln["recorded"] += 1
                ln.setdefault("got", []).append(slot)
            else:
                ln["missing"].append(slot)
    out = sorted(lines.values(), key=lambda l: (-len(l["missing"]), l["who"].lower()))
    return out, unchecked


MAX_TIMES = 5                       # more missing than this: just the count
ALMOST_FROM = 0.75                  # 3/4 or more of the slots missing = orange (Eve 12/3)
RED = ":red_circle: *Nothing recorded*"
YELLOW = ":large_yellow_circle: *Almost all recorded*"   # was 'Some missing' (Eve 12/3)
ORANGE = ":large_orange_circle: *Almost nothing recorded*"
OLD_TITLES = (":large_orange_circle: *A few missing*", ":large_yellow_circle: *Some missing*")   # posted 12/3 for a few minutes


def _almost(recorded: int, slots: int) -> bool:
    """Recorded something, but 3/4 or more of the slots are missing."""
    return slots > 0 and recorded > 0 and (slots - recorded) / slots >= ALMOST_FROM


def regroup(text: str) -> str:
    """A block already posted, its partly-recorded lines re-sorted into the
    current colours by the 'N of M' each line carries (no data needed) --
    for editing a post made before the orange group existed."""
    rows = text.split("\n")
    titles = (RED, ORANGE, YELLOW)
    first = next((i for i, r in enumerate(rows) if r in titles + OLD_TITLES), None)
    if first is None:
        return text
    last = max(i for i, r in enumerate(rows) if r.startswith("•"))
    head, body, tail = rows[:first], rows[first:last + 1], rows[last + 1:]
    if any(r.startswith("•") and not re.search(r"– \d+ of \d+", r) for r in body):
        return text          # grouped by slots (12/3 on): already current
    groups: Dict[str, List[Tuple[int, str]]] = {t: [] for t in titles}
    for r in body:
        m = re.search(r"– (\d+) of (\d+)", r)
        if not r.startswith("•") or not m:
            continue
        rec, slots = int(m.group(1)), int(m.group(2))
        t = RED if rec == 0 else ORANGE if _almost(rec, slots) else YELLOW
        groups[t].append((rec - slots, r))
    out = list(head)
    if out and out[-1] != "":
        out.append("")
    for t in titles:
        if groups[t]:
            if out and out[-1] != "":
                out.append("")
            out.append(t)
            # red keeps its order; the others most-missing first, as day_text
            out += [r for _, r in (groups[t] if t == RED else sorted(groups[t], key=lambda x: x[0]))]
    return "\n".join(out + tail)


def _short(t: dt.datetime) -> str:
    return t.strftime("%I:%M").lstrip("0")


def _label(l: Dict) -> str:
    """'Camilo (Khalil)'; a line with no interviewer name carries the Zoom and
    the owner's full name: 'Jairo's Zoom (Jairo Ruiz)'."""
    named = l["who"] != l["owner"] and not re.search(r"(?i)zoom|funnel", l["who"])
    return f"{l['who']} ({l['owner'].split()[0] if named else l['owner']})"


ORANGE_SUB = "(slots recorded, the rest are missing)"   # own line under the title (Eve 12/3)
YELLOW_SUB = "(missing slots)"


def same_slots(group: List[Dict], key: str) -> List[str]:
    """One bullet per identical set of slot times (l[key]):
    '• 9:15, 9:30 → Vicky (Rafael) 2 of 14 · Ludmila (Colten) 2 of 10'.
    Bullets ordered by the most missing in them, people inside likewise."""
    sets: Dict[Tuple[str, ...], List[Dict]] = {}
    for l in group:
        times = tuple(_short(t) for t in sorted(l.get(key) or []))
        sets.setdefault(times, []).append(l)
    rows = []
    for times, ls in sets.items():
        ls.sort(key=lambda l: (-len(l["missing"]), l["who"].lower()))
        who = " · ".join(f"{_label(l)} {l['recorded']} of {l['slots']}" for l in ls)
        rows.append((-len(ls[0]["missing"]), ", ".join(times) or "(times not saved)", who))
    rows.sort(key=lambda r: (r[0], r[2].lower()))
    return [f"• {t} → {w}" for _, t, w in rows]


def day_text(day: dt.date, lines: List[Dict], unchecked: Iterable[str] = ()) -> str:
    """The day's block, three groups (Eve 12/2, orange 12/3): nothing recorded /
    almost nothing recorded (3/4 or more missing) / almost all recorded."""
    out = [f":calendar: *{day:%A} {day.month}/{day.day}*"]
    red = sorted((l for l in lines if l["missing"] and not l["recorded"]),
                 key=lambda l: -l["slots"])
    part = [l for l in lines if l["missing"] and l["recorded"]]
    order = lambda l: (-len(l["missing"]), l["who"].lower())   # noqa: E731
    orange = sorted((l for l in part if _almost(l["recorded"], l["slots"])), key=order)
    yellow = sorted((l for l in part if not _almost(l["recorded"], l["slots"])), key=order)
    if red:
        out += ["", RED]
        out += [f"• {_label(l)} – 0 of {l['slots']}" for l in red]
    # Eve 12/3: orange names the slots that WERE recorded (the shorter list),
    # yellow the ones missing; people with the very same slots share a line;
    # lines and people most-missing first; '13 of 15' stays by every name.
    for title, sub, group, key in ((ORANGE, ORANGE_SUB, orange, "got"),
                                   (YELLOW, YELLOW_SUB, yellow, "missing")):
        if not group:
            continue
        out += ["", title, f"_{sub}_"]
        out += same_slots(group, key)
    out.append("")
    if not lines:
        out.append("No 1st rounds on AppStream for this day")
    elif red or part:
        out.append(":white_check_mark: Everyone else recorded all their interviews")
    else:
        out.append(":white_check_mark: Everyone recorded all their interviews")
    unchecked = list(unchecked)
    if unchecked:
        out.append(f"_Not checked (no AppStream calendar on file): {', '.join(unchecked)}_")
    if OWN_RECORDING:
        out.append(f"_Not checked (record on their own, not on Fathom): {', '.join(sorted(OWN_RECORDING))}_")
    return "\n".join(out)


def week_title(day: dt.date) -> str:
    sunday = day + dt.timedelta(days=6 - day.weekday())
    return f":movie_camera: *1st Round Recordings Check – WE {sunday.month}.{sunday.day}*"


# ---- reading ----------------------------------------------------------------
def _names(day: dt.date) -> List[Tuple[str, dt.datetime, str]]:
    """[(owner, start CT, interviewer)] off the day's audit docs ([] if unread)."""
    from automations.first_round_scorecards import board
    try:
        rows = board.scores(day - dt.timedelta(days=day.weekday()))
    except Exception as exc:  # noqa: BLE001 -- names are a nicety, the check still runs
        print(f"audit docs not read ({type(exc).__name__}: {exc}) - lines show the Zoom")
        return []
    out = []
    for r in rows:
        if r.get("date") != day.isoformat() or not r.get("time"):
            continue
        h, m = map(int, r["time"].split(":"))
        out.append((r.get("office") or "", _at(day, dt.time(h, m)), r["interviewer"]))
    return out


def _named(owner: str, start: dt.datetime, docs: List[Tuple[str, dt.datetime, str]]) -> str:
    """The interviewer of the audit doc for this recording (same owner, started
    within 2 minutes). A doc filed under a Zoom ('ZOOM 13') isn't a name."""
    for o, s, n in docs:
        if _fold(o) == _fold(owner) and abs((s - start).total_seconds()) <= 120:
            return "" if re.search(r"(?i)^(ars )?zoom\b|'s zoom$|funnel", n) else n
    return ""


def _raw_path(day: dt.date) -> Path:
    return STATE.parent / f"coverage-{day.isoformat()}.json"


def gather(day: dt.date, *, saved: bool = False):
    """Read Fathom + AppStream (+ the audit docs' names) and check. The raw
    reads are kept next to the state file; saved=True re-checks them
    without opening AppStream again."""
    from automations.first_round_scorecards import appstream, fathom, zooms
    if saved:
        raw = json.loads(_raw_path(day).read_text(encoding="utf-8"))
        recs = [(o, dt.datetime.fromisoformat(s), n) for o, s, n in raw["recordings"]]
        return check(day, raw["bookings"], recs, raw["owners"], raw["offices"])
    owners = served(zooms.accounts())
    offices = {o: offices_for(o) for o in owners}
    docs = _names(day)
    recordings = []
    for m in fathom.meetings_on(day):
        s = fathom.start_ct(m)
        o = zooms.owner(m, s)
        if o:
            recordings.append((o, s, _named(o, s, docs)))
    wanted = sorted({x for v in offices.values() for x in v})
    bookings = appstream.booked(day, wanted)
    print(f"{day}: {len(recordings)} recordings, {len(bookings)} bookings on {len(wanted)} calendars")
    _raw_path(day).parent.mkdir(parents=True, exist_ok=True)
    _raw_path(day).write_text(json.dumps({
        "owners": owners, "offices": offices, "bookings": bookings,
        "recordings": [(o, s.isoformat(), n) for o, s, n in recordings]}, indent=1),
        encoding="utf-8")
    return check(day, bookings, recordings, owners, offices)


# ---- posting ----------------------------------------------------------------
def _state() -> Dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: Dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _pin(cl, ts: str, add: bool) -> None:
    try:
        (cl.pins_add if add else cl.pins_remove)(channel=CHANNEL_ID, timestamp=ts)
    except Exception as exc:  # noqa: BLE001 -- a pin never costs the post
        if "already_pinned" not in str(exc) and "no_pin" not in str(exc):
            print(f"pin {'add' if add else 'remove'} failed: {str(exc).splitlines()[0][:160]}")


def opening_text(day: dt.date) -> str:
    """The post that opens the week's thread: title + one tag for the girls."""
    return week_title(day) + "\n" + " ".join(f"<@{u}>" for u in TAG_ON_OPEN)


def _week_thread(cl, day: dt.date) -> str:
    """This week's thread, opened (and pinned, last week's unpinned) once."""
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    st = _state()
    threads = st.setdefault("threads", {})
    if monday in threads:
        return threads[monday]
    ts = cl.chat_postMessage(channel=CHANNEL_ID, text=opening_text(day), unfurl_links=False)["ts"]
    for k, old in threads.items():
        _pin(cl, old, add=False)
    _pin(cl, ts, add=True)
    threads[monday] = ts
    for k in sorted(threads)[:-60]:
        del threads[k]
    _save(st)
    return ts


def run(day: dt.date, *, post: bool, preview: bool, saved: bool = False,
        to: str = "") -> int:
    lines, unchecked = gather(day, saved=saved)
    text = day_text(day, lines, unchecked)
    print(week_title(day) + "\n\n" + text)
    if not post:
        print("\nDRY-RUN: nothing posted")
        return 0
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    if preview:
        from automations.first_round_scorecards import run as r
        ch = to or r._dm_channel(cl)
        parent = cl.chat_postMessage(channel=ch, text=week_title(day))["ts"]
        cl.chat_postMessage(channel=ch, thread_ts=parent, text=text)
        print("posted to Eve's DM (preview: no pin, no state)")
        return 0
    st = _state()
    if day.isoformat() in st.get("days", []):
        print(f"{day} already posted - nothing to do")
        return 0
    thread = _week_thread(cl, day)
    cl.chat_postMessage(channel=CHANNEL_ID, thread_ts=thread, text=text)
    st = _state()
    st["days"] = (st.get("days", []) + [day.isoformat()])[-120:]
    _save(st)
    print("posted to #ars-recruiting-numbers")
    return 0


def drop_lines(text: str, owners: Iterable[str]) -> str:
    """The posted block minus the lines of offices no longer audited (a
    bullet naming the owner, full name or '(First)'); a group left empty
    loses its title too. Pure -- for editing a post that already went out."""
    keys = []
    for o in owners:
        keys += [o.lower(), "(%s)" % o.split()[0].lower()]
    rows = [r for r in text.split("\n")
            if not (r.startswith("•") and any(k in r.lower() for k in keys))]
    out = []
    for i, r in enumerate(rows):
        if r.startswith("_(") and not (out and out[-1].startswith(":large_")):
            continue                     # the sub line of a title just dropped
        # the line under a title may be its '(missing slots)' sub (Eve 12/3)
        nxt = rows[i + 2] if i + 2 < len(rows) and rows[i + 1].startswith("_(") else \
            rows[i + 1] if i + 1 < len(rows) else ""
        if r.startswith((":red_circle:", ":large_orange_circle:", ":large_yellow_circle:")) and \
                not nxt.startswith("•"):
            if out and out[-1] == "":
                out.pop()
            continue
        out.append(r)
    return "\n".join(out)


def rebuilt(day: dt.date) -> str:
    """The day's block written again in today's format (Eve 12/3: the edited
    12/2 post kept the old lines -- slot grouping and 'slots recorded' need
    the times, which the old text doesn't carry). The day's saved read if this
    Lucy has it, else Fathom + AppStream read again; '' if neither works (the
    caller then only re-sorts the posted text)."""
    for saved in (True, False):
        if saved and not _raw_path(day).exists():
            continue
        try:
            lines, unchecked = gather(day, saved=saved)
        except Exception as e:          # no Fathom key / AppStream login here
            print("could not re-read %s (%s): %s" % (day, "saved" if saved else "live", e))
            continue
        print("rebuilt from the %s read" % ("saved" if saved else "live"))
        return day_text(day, lines, unchecked)
    print("re-sorting the posted text only (times can't be added)")
    return ""


def edit_posted(day: dt.date, apply: bool) -> int:
    """Re-write the day's block already in this week's thread without the
    offices in checker.NOT_AUDITED (Eve 12/3: Tre on the 12/2 post). Reads the
    post itself -- needs no saved data, so any Lucy can run it."""
    from automations.first_round_scorecards import checker
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    thread = _state().get("threads", {}).get(monday)
    if not thread:
        title = week_title(day)
        for m in cl.conversations_history(channel=CHANNEL_ID, limit=200)["messages"]:
            # first line: the opening post also carries the girls' tag
            if (m.get("text") or "").strip().split("\n")[0] == title:
                thread = m["ts"]
                break
    if not thread:
        print("no week thread found for %s" % monday)
        return 1
    head = f":calendar: *{day:%A} {day.month}/{day.day}*"
    fresh = rebuilt(day)
    for m in cl.conversations_replies(channel=CHANNEL_ID, ts=thread, limit=200)["messages"]:
        txt = m.get("text") or ""
        if m["ts"] != thread and txt.startswith(head):
            new = fresh or regroup(drop_lines(txt, sorted(checker.NOT_AUDITED)))
            if new == txt:
                print("nothing to drop in the %s block" % day)
                return 0
            print(new)
            if apply:
                cl.chat_update(channel=CHANNEL_ID, ts=m["ts"], text=new)
                print("EDITED %s" % m["ts"])
            else:
                print("DRY-RUN: --post to edit")
            return 0
    print("no %s block in the thread" % day)
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.coverage")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--post", action="store_true", help="actually post (default: dry-run)")
    ap.add_argument("--preview-to-eve", action="store_true", help="post in Eve's DM")
    ap.add_argument("--saved", action="store_true",
                    help="re-check the day's last read (no AppStream/Fathom)")
    ap.add_argument("--to", default="", help="with --preview-to-eve: this channel id instead "
                    "(Windows: Eve's self-DM D087ZGE2B0F, the token has no im:write)")
    ap.add_argument("--edit", action="store_true",
                    help="re-write the day's block already posted, without the offices "
                         "no longer audited (checker.NOT_AUDITED); with --post it writes")
    a = ap.parse_args(argv)
    from automations.first_round_scorecards import fathom
    day = (dt.date.fromisoformat(a.date) if a.date
           else dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT).date())
    if a.edit:
        return edit_posted(day, a.post)
    return run(day, post=a.post, preview=a.preview_to_eve, saved=a.saved, to=a.to)


if __name__ == "__main__":
    sys.exit(main())
