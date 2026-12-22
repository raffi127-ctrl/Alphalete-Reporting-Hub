"""1st Round Scorecards -- the daily post.

Once a day, after the last 1st round slot: every interview Fathom recorded
today is graded, and each interviewer gets ONE thread in #ars-recruiting-numbers
('Valentina's 1st Round Scorecards -- September 29th 2026') with one reply per
interview (Rafael / Eve, 2026-09-29).

A re-run never posts the same interview twice: what landed is kept in
output/first_round_scorecards/posted.json on the machine that posts, and the
day's thread is found again instead of opened twice.

MUST POST FROM THE MINI: on Eve's Windows the Slack token is Evelyn's own.

    python -m automations.first_round_scorecards.run                  # dry-run: grade + print, no Slack
    python -m automations.first_round_scorecards.run --no-grade       # just list today's recordings
    python -m automations.first_round_scorecards.run --preview-to-eve --post   # the post, in Eve's DM
    python -m automations.first_round_scorecards.run --post           # LIVE: the channel
    python -m automations.first_round_scorecards.run --due --post     # the scheduled tick
    ... --date 2026-09-28                                             # another day
    ... --date 2026-09-29 --post --refresh     # re-grade a day already posted: EDITS
                                               # the same replies + docs, no new post
    ... --date 2026-10-27 --post --refresh --owner "Andre Burton"   # just that office

--refresh is for a change to the scorecard itself: the replies people already
have open show the new version, instead of a second reply to pick between.

    ... --date 2026-09-22 --post --docs-only   # a past day: ONLY the audit docs
                                               # (Drive), nothing in Slack

--docs-only is for days before the bot posted (the Sep 17-24 manual pilot):
their docs land in <interviewer>/<date> in the current format, no thread is
opened for an old day (Eve, 2026-09-30).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.first_round_scorecards import appstream, day_pdf, doc, fathom, grade, names, zooms

CHANNEL_ID = "C0C42793AKS"          # #ars-recruiting-numbers (Eve, 2026-09-29)
EVE_USER_ID = "U088E2KJEV8"         # preview DMs
# A score of this or less gets a 🔔 line in that interview's reply, so the low
# ones stand out among every interview of the day (Camila via Eve, 2026-09-30;
# Eve: "50 o menos"). No @ anymore: Camila + Perla read every thread anyway
# (Camila, #ars-recruiting-numbers 2026-10-08: "lo que sí le sacaría es el
# etiquetarnos").
FLAG_AT = 50
# The daily reply in the board's weekly thread lists who averaged under this
# for the day (Eve, 2026-10-05: "49 o menos").
BOARD_LOW_UNDER = 50
# Fathom account (the Zoom login that records) -> who interviews on it.
# A new recording account = its key in fathom-creds.json + a line here; an
# account missing here shows under its Zoom name until someone adds it.
INTERVIEWERS: Dict[str, str] = {}
# Offices with one interviewer, whose name Fathom mishears (Hasan's: Candela came
# out as Gonzela / Camila / Candela in one day, Eve 2026-11-04). A second
# interviewer in that office = take the line out.
OFFICE_INTERVIEWER: Dict[str, str] = {"Hasan Salame": "Candela"}
# Every Zoom in Camila's ZOOMS INFO tab is shared too: interviewers rotate
# between them, the tab only says whose OFFICE each one serves (zooms.py).
# Accounts SEVERAL interviewers share, one per slot (Rafael, 2026-09-29: the
# main funnel). Who ran each interview is read from the recording itself --
# the script opens with "My name is ___, I'm one of the hiring managers" --
# so each person still gets their own thread. One who never said her name
# lands in the account's thread (the label here) instead of being lost.
SHARED_ACCOUNTS = {
    "arszoomp@gmail.com": "Valentina",      # ARS ZOOM 12 (Rafael's funnel pilot, only her until 10/1)
}
# Zoom rooms Camila gave a person (Megan 2026-12-16: "Are we able to get the
# Zoom 15/19/4/6 rooms claimed by actual people?"; Camila 2026-12-17). Used only
# when the tracker and the intro don't say who ran it -- mostly recordings that
# start after the intro, which used to land under "ZOOM 19" -- or when the
# heard name is that person's short form / a mishearing (Eva, Vitoria). Someone
# else who says their own name still gets their own thread (ZOOM 4 had another
# interviewer on 12/15). Names as the tracker's 'Interviewers' tab shows them.
ROOM_INTERVIEWER = {
    "ZOOM 15": "Francesca",
    "ZOOM 19": "Victoria Green",
    "ZOOM 4": "Evangelina",
    "ZOOM 6": "Priscilla",
}
# Megan, 2026-12-09: each interviewer's thread opens with her day as ONE PDF
# (overall grade, her top 3 to focus on tomorrow, a page per interview) so she
# can start working on her 3 focus points. DAY_PDF_ONLY = the PDF replaces the
# per-interview replies; False = the replies still follow it. No PDF (Chromium
# failed) = the replies go out as before, either way.
DAY_PDF = True
DAY_PDF_ONLY = True        # Megan, 2026-12-09: "PDF only"
# Megan, 2026-12-11: ONE thread for the whole day (like her #ars-team-random
# post "1st Round Scorecards — Thu 12/10 · find your name in the thread"),
# whose first reply is a "Tap your name" list linking each interviewer's own
# reply (like the Pending Orders thread), instead of a thread per interviewer.
# Megan, 2026-12-11: "no preview needed - push it" (--one-thread forces it in
# a preview while this is off).
ONE_THREAD = True
MEGAN_USER_ID = "U04G5HJBGFN"       # previews go to Megan's DM (resources/owner-slack-ids.md)
PREVIEW_TO = ""                     # set by --preview-to-megan; "" = Eve's DM
# Grading one interview takes ~a minute; ~100 a day with every Zoom on.
GRADE_WORKERS = 6
# Megan 2026-12-18 (the AI cost): a random PER_PERSON a day per interviewer is
# graded, drawn at the end of the day, in a half-price batch (same model). Off =
# every recording is graded one by one, as before.
SAMPLE = True                           # Eve 2026-12-18: on for Fathom and the uploads
PER_PERSON = 5
BATCH_MINUTES = 60                      # then the batch is stopped and the rest graded directly
GRADE_FAILED: List = []                 # recording ids whose grading errored this run
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards"
LEDGER = OUT_DIR / "posted.json"
# One-day "did it get audited?" DMs to Eve after that day's channel post,
# {Zoom login: (what to call it, YYYY-MM-DD)}. Sent once (ledger
# "_watch_sent"), also when the Zoom recorded nothing -- that's the news.
# Carlos' new Zoom (Camila 2026-10-05, first 1st rounds 10/6): Eve wants to
# hear it worked without going to look in the channel.
WATCH = {
    "carlosoffice@arsinterviewsservice.com": ("la Zoom nueva de Carlos", "2026-10-06"),
}
MIN_TRANSCRIPT_LINES = 20           # under this it's a test / empty room, not an interview
# The scheduled tick (every 30 min, deploy/first_round_scorecards.sh) posts the
# day once, after the last 1st round slot (3:45 PM CT, Camila 2026-09-22) is
# over. Mon-Fri: no 1st rounds on Saturday (Rafael, 2026-09-23). The clock gate
# is here, not in the plist: launchd's cached zone has fired calendar jobs +2h
# on this fleet.
POST_AFTER = dt.time(18, 0)
WEEKDAYS = range(0, 5)


def interviewer(m: Dict, result: Optional[Dict] = None, tracker=None) -> str:
    """Whose thread this interview goes in. A one-person account = that
    person; else who the ARS Interview Tracker has for these applicants, or
    the name she introduced herself with (names.py, Megan 2026-12-09)."""
    rb = m.get("recorded_by") or {}
    email = (rb.get("email") or "").lower()
    if email in INTERVIEWERS:
        return INTERVIEWERS[email]
    if m.get("owner") in OFFICE_INTERVIEWER:
        return OFFICE_INTERVIEWER[m["owner"]]
    said = " ".join((result or {}).get("interviewer_name", "").split()[:1]).strip(" .,")
    if tracker is not None and result:
        who = tracker.resolve(fathom.start_ct(m).date().isoformat(), m.get("owner") or "",
                              said, result.get("applicants") or [])
        if who:
            return who
    room = ROOM_INTERVIEWER.get(" ".join((zooms.zoom_of(m).get("zoom") or "").upper().split()), "")
    if said:
        return room if room and _same_first(said, room) else said.title()
    return (room or SHARED_ACCOUNTS.get(email) or zooms.zoom_of(m).get("zoom")
            or rb.get("name") or "Unknown")


def _same_first(said: str, person: str) -> bool:
    """'Eva' / 'Vitoria' heard for Evangelina / Victoria Green: the same person."""
    from automations.first_round_scorecards import names
    heard, first = names.fold(said), (names.fold(person).split() or [""])[0]
    if not heard or not first:
        return False
    return (heard == first or (len(heard) >= 3 and first.startswith(heard))
            or names._off_by_one(heard, first))


def thread_title(name: str) -> str:
    return f"{name}'s 1st Round Scorecards"


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")          # no %-I: it breaks on Windows


def emoji(score: int) -> str:
    return "🟢" if score >= 90 else ("🟡" if score >= 70 else "🔴")


def reply_text(m: Dict, result: Optional[Dict], *, skipped: str = "",
               doc_link: str = "") -> str:
    """One interview = one reply. Short on purpose: the score, what was missed,
    the coaching, then the full audit (a Google Doc) and the recording."""
    head = f"*Started {_clock(fathom.start_ct(m))} CT*"
    if m.get("owner"):
        head = f"*{m['owner']}'s office* · {head}"
    if appstream.scheduled_text(m):
        head += f" · scheduled {appstream.scheduled_text(m)}"
    head += f" · {fathom.minutes(m)} min"
    link = f"<{m.get('share_url') or m.get('url')}|Watch the recording>"
    if doc_link:
        link = f"📄 <{doc_link}|Full audit>  ·  {link}"
    if skipped:
        return f"{head}\n⚪ Not scored — {skipped}\n{link}"
    s = grade.score(result)
    who = ", ".join(a for a in result.get("applicants") or [] if a.strip())
    lines = [f"{head}{f' · {who}' if who else ''}"]
    if appstream.early_by(m):
        lines.append(f"⚠️ Started {appstream.early_by(m)} min before the scheduled time")
    lines += [f"*Score: {s['score']}/100* {emoji(s['score'])}",
              f"🚩 Red flags: {s['red_hit']} of {s['n_red']}  ·  ✅ Must-dos: "
              f"{s['musts_done']} of {s['n_must']}"]
    if s["score"] <= FLAG_AT:
        lines.append(f"🔔 {FLAG_AT} pts or under")
    kind = {key: k for key, _, k in grade.items_for(result)}
    red = [grade.SHORT[k] for k in s["missed"] if kind[k] == "red"]
    miss = [grade.SHORT[k] for k in s["missed"] if kind[k] == "must"]
    if red:
        lines.append(f"🚩 {' · '.join(red)}")
    if miss:
        lines.append(f"❌ Missed: {' · '.join(miss)}")
    gaps = grade.skipped(result)
    if gaps:
        # the script line itself, copied from grade.PORTIONS (Rafael 9/30)
        lines.append(f"⏭️ *Skipped portions: {len(gaps)}*")
        lines += [f"• _\"{line}\"_" for _, line, _ in gaps]
    wrong = grade.verbiage(result)
    if wrong:
        # what was said next to the script line; each one cost points
        lines.append(f"✏️ *Incorrect verbiage: {len(wrong)}* (-{grade.VERBIAGE_COST:g} item each)")
        lines += [f"• You said: {day_pdf._you(note)}\n    Script: _\"{line}\"_" for _, line, note in wrong]
    coaching = [c.strip() for c in result.get("coaching") or [] if c.strip()][:3]
    if coaching:
        lines.append("*Coaching:*")
        lines += [f"• {day_pdf._you(c)}" for c in coaching]
    lines.append(link)
    return "\n".join(lines)


def _ledger() -> Dict:
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: Dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _remember(rec_id, day: dt.date, where: str, ts: str) -> None:
    data = _ledger()
    data[str(rec_id)] = {"date": day.isoformat(), "channel": where, "ts": ts}
    _save(data)


def _mark_day_done(day: dt.date) -> None:
    data = _ledger()
    data.setdefault("_days_done", [])
    if day.isoformat() not in data["_days_done"]:
        data["_days_done"] = (data["_days_done"] + [day.isoformat()])[-60:]
    _save(data)


def watch_text(day: dt.date, graded: Dict[str, List], email: str, label: str,
               earlier: int = 0) -> str:
    """`earlier` = that Zoom's interviews an EARLIER tick of the day already
    posted: `graded` only holds what this run did, so a later retry tick
    (21:39 on 10/6) saw none of Carlos' and said "0 entrevistas"."""
    rows = [(m, r) for rs in graded.values() for m, r, _ in rs
            if ((m.get("recorded_by") or {}).get("email") or "").lower() == email]
    audited = sum(1 for _, r in rows if r) + earlier
    when = f"{day.month}/{day.day}"
    if audited:
        return (f"✅ {label[:1].upper() + label[1:]} ({when}): {audited} entrevista(s) auditada(s), "
                f"en #ars-recruiting-numbers.")
    if rows:
        return (f"⚠️ {label[:1].upper() + label[1:]} ({when}): {len(rows)} grabación(es) pero "
                "ninguna auditada (muy cortas o no eran entrevistas). Revisar.")
    return (f"⚠️ {label[:1].upper() + label[1:]} ({when}): 0 entrevistas. Fathom no trajo nada "
            "de esa cuenta. Revisar con Camila si se grabó.")


def _posted_earlier(day: dt.date, graded: Dict[str, List], email: str) -> int:
    """That Zoom's interviews of `day` already in the ledger, not in `graded`."""
    data = _ledger()
    posted = {k for k, v in data.items() if isinstance(v, dict) and v.get("date") == day.isoformat()}
    if not posted:
        return 0
    here = {str(m.get("recording_id")) for rs in graded.values() for m, _, _ in rs}
    try:
        meetings = fathom.meetings_on(day)
    except Exception as exc:  # noqa: BLE001
        print(f"WATCH: couldn't re-list the day ({type(exc).__name__}: {exc})")
        return 0
    return sum(1 for m in meetings
               if ((m.get("recorded_by") or {}).get("email") or "").lower() == email
               and str(m.get("recording_id")) in posted - here
               and len(m.get("transcript") or []) >= MIN_TRANSCRIPT_LINES)


def _watch_dm(day: dt.date, graded: Dict[str, List]) -> None:
    """Eve's one-time DM for each WATCH Zoom whose day this is."""
    sent = _ledger().get("_watch_sent", [])
    for email, (label, on) in WATCH.items():
        tag = f"{email} {on}"
        if on != day.isoformat() or tag in sent:
            continue
        text = watch_text(day, graded, email, label, _posted_earlier(day, graded, email))
        try:
            from automations.shared import slack_metrics_post as smp
            client = smp._client()
            client.chat_postMessage(channel=_dm_channel(client), text=text)
        except Exception as exc:  # noqa: BLE001
            print(f"WATCH DM FAILED {type(exc).__name__}: {exc}")
            continue
        print(f"WATCH DM: {text}")
        data = _ledger()
        data["_watch_sent"] = (data.get("_watch_sent", []) + [tag])[-60:]
        _save(data)


def low_scorers(rows: List[Dict], day: dt.date) -> List[tuple]:
    """[(interviewer, day average, interviews)] for those under BOARD_LOW_UNDER
    that day, lowest first -- the same average the board shows. `rows` =
    board.LAST_ROWS (every audit doc of the week)."""
    by: Dict[str, List[int]] = {}
    for r in rows:
        if r.get("date") == day.isoformat() and r.get("score") is not None:
            by.setdefault(r["interviewer"], []).append(int(r["score"]))
    out = [(n, round(sum(p) / len(p)), len(p)) for n, p in by.items()]
    return sorted([x for x in out if x[1] < BOARD_LOW_UNDER], key=lambda x: (x[1], x[0]))


def board_week_text(day: dt.date, link: str) -> str:
    monday = day - dt.timedelta(days=day.weekday())
    return (f"📊 *1st Round Scorecards Board — week of {monday:%b} {monday.day}*\n"
            f"Names, scores and red flags of every interviewer: <{link}|Open the board>\n"
            "_Each day Lucy adds a reply here once that day's interviews are audited._")


def board_day_text(day: dt.date, rows: List[Dict]) -> str:
    when = f"{day:%a} {day.month}/{day.day}"
    low = low_scorers(rows, day)
    lines = [f"✅ {when}: " + (f"up to {PER_PERSON} random interviews per person are audited and on the board"
                              if SAMPLE else "every interview is audited and on the board")]
    if low:
        lines.append(f"*Interviewers at {BOARD_LOW_UNDER - 1} pts or under:*")
        lines += [f"• {n} — {avg} pts ({k} interview{'s' if k > 1 else ''})" for n, avg, k in low]
    else:
        lines.append(f"Nobody at {BOARD_LOW_UNDER - 1} pts or under today.")
    return "\n".join(lines)


def _board_post(day: dt.date, link: str, rows: List[Dict]) -> None:
    """The board lives in Drive only (Eve, 2026-10-05: not a new post every
    day with the same link). One pinned thread per week with the board link;
    each day one reply in it once the day is audited, with who scored low.
    No @ since 2026-10-08 (Camila)."""
    data = _ledger()
    if not link or day.isoformat() in data.get("_board_posted", []):
        return
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    week = (day - dt.timedelta(days=day.weekday())).isoformat()
    weeks = data.get("_board_weeks", {})
    try:
        ts = weeks.get(week)
        if not ts:
            ts = client.chat_postMessage(channel=CHANNEL_ID, text=board_week_text(day, link),
                                         unfurl_links=False, unfurl_media=False).get("ts")
            if not ts:
                print("BOARD THREAD FAILED")
                return
            # the pin is a nicety: a token without pins:write still posts
            for old in weeks.values():
                try:
                    client.pins_remove(channel=CHANNEL_ID, timestamp=old)
                except Exception:  # noqa: BLE001
                    pass
            try:
                client.pins_add(channel=CHANNEL_ID, timestamp=ts)
            except Exception as exc:  # noqa: BLE001
                print(f"BOARD PIN FAILED {type(exc).__name__}: {exc}")
            weeks = {**weeks, week: ts}
            data = _ledger()
            data["_board_weeks"] = dict(sorted(weeks.items())[-8:])
            _save(data)
        resp = client.chat_postMessage(channel=CHANNEL_ID, thread_ts=ts,
                                       text=board_day_text(day, rows))
    except Exception as exc:  # noqa: BLE001
        print(f"BOARD POST FAILED {type(exc).__name__}: {exc}")
        return
    if not resp.get("ok"):
        print("BOARD POST FAILED")
        return
    print("BOARD POST: day reply in the week's thread")
    data = _ledger()
    data["_board_posted"] = (data.get("_board_posted", []) + [day.isoformat()])[-60:]
    _save(data)


def due(now: dt.datetime) -> bool:
    """The tick's gate: a weekday, past POST_AFTER, and today not done yet."""
    return (now.weekday() in WEEKDAYS and now.time() >= POST_AFTER
            and now.date().isoformat() not in _ledger().get("_days_done", []))


def _known(m: Dict) -> str:
    """Who ran it when the account or the office says so, else ''."""
    email = ((m.get("recorded_by") or {}).get("email") or "").lower()
    return INTERVIEWERS.get(email) or OFFICE_INTERVIEWER.get(m.get("owner") or "", "")


def people(meetings: List[Dict], tracker=None) -> List[str]:
    """Who ran each recording, as well as it can be told before the AI reads it
    (one name per meeting, folded). The same person is ONE name in every room
    and office: on 12/18 a name per room + intro gave some of them 10 and 11.
    The intro's "my name is" is sometimes the APPLICANT's, or not recorded at
    all: a name the ARS Interview Tracker doesn't know counts as whoever else
    ran that Zoom for that office that day."""
    from collections import Counter
    who, rooms = [], {}
    for m in meetings:
        rb = m.get("recorded_by") or {}
        room = ((rb.get("email") or rb.get("name") or "").lower(), m.get("owner") or "")
        name = _known(m)
        if not name:
            said = grade.named_in(fathom.transcript_text(m))
            if tracker is not None and said:
                got = tracker.heard(fathom.start_ct(m).date().isoformat(), m.get("owner") or "", said)
                said = tracker.display(got) if got else ""
            name = said
        name = names.fold(name)
        who.append((name, room))
        if name:
            rooms.setdefault(room, Counter())[name] += 1
    return [name or (rooms[room].most_common(1)[0][0] if room in rooms
                     else names.fold(interviewer(m)) or "|".join(room))
            for m, (name, room) in zip(meetings, who)]


def drawn(rec_id) -> str:
    """Sort by this = a random order that is the same on every retry of the day."""
    import hashlib
    return hashlib.sha256(str(rec_id).encode("utf-8")).hexdigest()


def draw(meetings: List[Dict], done=(), tracker=None) -> tuple:
    """(graded now, spare per person, {recording id: person}): PER_PERSON random
    recordings for each interviewer, counting the ones already posted (done)."""
    per: Dict[str, List[Dict]] = {}
    real = [m for m in meetings if len(m.get("transcript") or []) >= MIN_TRANSCRIPT_LINES]
    who = people(real, tracker)
    for name, m in zip(who, real):
        per.setdefault(name, []).append(m)
    now, spare = [], {}
    for name, mine in per.items():
        left = [m for m in mine if str(m.get("recording_id")) not in done]
        left.sort(key=lambda m: drawn(m.get("recording_id")))
        n = max(0, PER_PERSON - (len(mine) - len(left)))
        now += left[:n]
        spare[name] = left[n:] if n else []
    return now, spare, {str(m.get("recording_id")): name for name, m in zip(who, real)}


def cap(graded: Dict[str, List], saved: Dict[str, Dict]) -> Dict[str, List]:
    """The hard limit (Eve 2026-12-19: "si o si"): never more than PER_PERSON
    scored interviews a day under one name, counting what was posted before
    (saved = the day's saved grades, Fathom and uploads). The draw only GUESSES
    who ran each one; here the grade has said it. Unscored rows don't count."""
    out: Dict[str, List] = {}
    for name, rows in graded.items():
        ids = {i for i, v in saved.items()
               if names.fold(v.get("name") or "") == names.fold(name) and v["row"][1]}
        new = [r for r in rows if r[1] and str(r[0].get("recording_id")) not in ids]
        new.sort(key=lambda r: drawn(r[0].get("recording_id")))
        over = {str(r[0].get("recording_id")) for r in new[max(0, PER_PERSON - len(ids)):]}
        if over:
            print(f"  {name}: {len(over)} over {PER_PERSON} a day - left out")
        keep = [r for r in rows if str(r[0].get("recording_id")) not in over]
        if keep:
            out[name] = keep
    return out


def _batch(meetings: List[Dict]) -> Dict[str, Dict]:
    """{recording id: first grade} from one half-price batch. Whatever it
    didn't do (slow, refused, API down) is missing here and graded directly."""
    import time
    args = {str(m["recording_id"]): {
        "owner": m.get("owner") or "",
        "script": grade.script_for(_known(m) or grade.named_in(fathom.transcript_text(m)))}
        for m in meetings}
    if not args:
        return {}
    out: Dict[str, Dict] = {}
    try:
        sent = grade.batch_send({str(m["recording_id"]): grade.ask(
            fathom.transcript_text(m),
            interviewer_speaker=(m.get("recorded_by") or {}).get("name") or "",
            **args[str(m["recording_id"])]) for m in meetings})
        print(f"batch {sent}: {len(args)} interview(s) sent to be graded", flush=True)
        got = grade.batch_read(sent, time.time() + BATCH_MINUTES * 60)
        if got is None:
            print(f"batch {sent} not done in {BATCH_MINUTES} min - stopped, the rest go directly")
            grade.batch_stop(sent)
            got = grade.batch_read(sent, time.time() + 600) or {}
    except Exception as exc:  # noqa: BLE001
        print(f"BATCH FAILED {type(exc).__name__}: {str(exc)[:200]} - graded directly")
        return {}
    for k, msg in got.items():
        if msg is not None:
            try:
                out[k] = grade.answer(msg, **args[k])
            except Exception as exc:  # noqa: BLE001
                print(f"  {k}: batch answer unusable ({exc})")
    return out


def _grade_sample(meetings: List[Dict], done, tracker, saved=None) -> List[tuple]:
    """build()'s rows for the day's random draw. One that turns out not to be
    an interview gives its place to another of the same person (two rounds).
    cap() then holds the limit on the names the grades gave."""
    from concurrent.futures import ThreadPoolExecutor
    todo, spare, who = draw(meetings, done, tracker)
    print(f"random sample: {len(todo)} of {len(meetings)} recording(s), up to {PER_PERSON} per person")
    short = [m for m in meetings if str(m.get("recording_id")) not in done
             and len(m.get("transcript") or []) < MIN_TRANSCRIPT_LINES]
    rows = [(m, _grade_one(m, True, tracker)) for m in short]
    for _ in range(3):
        if not todo:
            break
        first = _batch(todo)
        with ThreadPoolExecutor(max_workers=GRADE_WORKERS) as pool:
            got = list(pool.map(lambda m: _grade_one(
                m, True, tracker, first.get(str(m["recording_id"]))), todo))
        rows += zip(todo, got)
        again = []
        for m, (_, row) in zip(todo, got):
            mine = spare.get(who.get(str(m.get("recording_id"))))
            if row and row[1] is None and mine:
                again.append(mine.pop(0))
        todo = again
    rows.sort(key=lambda r: fathom.start_ct(r[0]))
    by_name: Dict[str, List] = {}
    for _, (name, row) in rows:
        if row:
            by_name.setdefault(name, []).append(row)
    return [(name, row) for name, mine in cap(by_name, saved or {}).items() for row in mine]


def build(day: dt.date, *, do_grade: bool, skip=(), sample: bool = False, only=None,
          with_sheet: bool = fathom.SHEET_KEYS_LIVE, owners=()) -> Dict[str, List]:
    """{interviewer: [(meeting, result or None, skipped reason)]}, oldest first.
    Recordings in `skip` (already posted) are left out, so a retry after a
    failed post doesn't pay to grade them again. `owners` = only those
    owners' recordings (a Zoom whose key came late, back-filled alone).
    sample = only the day's random draw is graded (see SAMPLE); only = just
    these recordings (a re-grade must not grade what was never drawn)."""
    from concurrent.futures import ThreadPoolExecutor
    meetings = [m for m in fathom.meetings_on(day, with_sheet=with_sheet)
                if (sample or str(m.get("recording_id")) not in skip)
                and (only is None or str(m.get("recording_id")) in only)]
    for m in meetings:
        m["owner"] = zooms.owner(m, fathom.start_ct(m))
    if owners:
        meetings = [m for m in meetings if m["owner"] in owners]
    # one read of the ARS Interview Tracker for the whole day (None = names
    # from the recordings only, as before)
    tracker = names.load_safe(day) if do_grade and meetings else None
    if sample and do_grade:
        rows = _grade_sample(meetings, skip, tracker, _saved(day))
    else:
        with ThreadPoolExecutor(max_workers=GRADE_WORKERS) as pool:
            rows = list(pool.map(lambda m: _grade_one(m, do_grade, tracker), meetings))
    out: Dict[str, List] = {}
    for name, row in rows:                # meetings came oldest first
        if row:
            out.setdefault(name, []).append(row)
    if do_grade:
        _add_scheduled(day, out)
    return out


def _grade_one(m: Dict, do_grade: bool, tracker=None, first: Optional[Dict] = None):
    """(thread name, (meeting, result or None, skipped reason)) for one recording.
    first = its grade from the batch, if that has it."""
    name = interviewer(m)            # a shared account's is refined after grading
    n_lines = len(m.get("transcript") or [])
    print(f"{_clock(fathom.start_ct(m))} CT  {name:<12} {fathom.minutes(m):>3} min  "
          f"{n_lines} transcript lines  {m.get('share_url')}")
    if n_lines < MIN_TRANSCRIPT_LINES:
        return name, (m, None, "the recording has almost no transcript")
    if not do_grade:
        return name, (m, None, "(not graded: --no-grade)")
    speaker = (m.get("recorded_by") or {}).get("name") or ""
    known = _known(m)
    try:
        # Valentina is graded on the new script (Megan 2026-12-14), everyone
        # else on their office's: picked by who ran it, re-checked once the
        # grade says whose interview it was
        result = grade.grade_checked(fathom.transcript_text(m), interviewer_speaker=speaker,
                                     owner=m.get("owner") or "", known=known,
                                     who=lambda r: interviewer(m, r, tracker), first=first)
    except Exception as exc:  # noqa: BLE001
        # one bad grade must not sink the other ~100: it's left out (not
        # posted, so not in the ledger) and the next tick grades it again
        print(f"  grading FAILED {_clock(fathom.start_ct(m))} {name}: {type(exc).__name__}: {exc}")
        GRADE_FAILED.append(m.get("recording_id"))
        return name, None
    if not result.get("is_interview", True):
        return name, (m, None, result.get("not_interview_reason") or "not a 1st round interview")
    return interviewer(m, result, tracker), (m, result, "")


def _add_scheduled(day: dt.date, graded: Dict[str, List]) -> None:
    """Put each graded interview's AppStream slot on its meeting (scheduled_ct).
    AppStream down = the replies go out without it (logged), never held back:
    the score is the point of the post."""
    rows = [(m, r) for rs in graded.values() for m, r, _ in rs if r]
    if not rows:
        return
    try:
        bookings = appstream.booked(day)
    except Exception as exc:  # noqa: BLE001
        print(f"AppStream not read ({type(exc).__name__}: {exc}) - no scheduled times")
        return
    print(f"AppStream: {len(bookings)} 1st rounds booked on {day}")
    for m, r in rows:
        m["scheduled_ct"] = appstream.scheduled_for(
            r.get("applicants") or [], bookings, fathom.start_ct(m),
            own=appstream.own_offices(m.get("owner") or "") or None) or ""
    # not in Raf's three funnels (Carlos' office books in 11580): every other
    # office, read only when something is still unplaced
    if any(not m["scheduled_ct"] for m, _ in rows):
        try:
            bookings = appstream.booked(day, appstream.other_offices())
        except Exception as exc:  # noqa: BLE001
            print(f"AppStream other offices not read ({type(exc).__name__}: {exc})")
            return
        print(f"AppStream other offices: {len(bookings)} 1st rounds booked on {day}")
        for m, r in rows:
            if not m["scheduled_ct"]:
                m["scheduled_ct"] = appstream.scheduled_for(
                    r.get("applicants") or [], bookings, fathom.start_ct(m),
                    own=appstream.own_offices(m.get("owner") or "")) or ""


def _dm_channel(client) -> str:
    return client.conversations_open(users=PREVIEW_TO or EVE_USER_ID)["channel"]["id"]


def _name_order(name: str) -> tuple:
    """A-Z like her #ars-team-random post; an unnamed Zoom goes last."""
    from automations.first_round_scorecards import board
    return (bool(board._NOT_A_PERSON.match(name)), name.lower())


def day_title(day: dt.date) -> str:
    return f"📋 *1st Round Scorecards — {day:%a} {day.month}/{day.day}*"


# Slack refuses a message over 4,000 characters (msg_too_long). Fri 12/11 the
# list was 34 names = 4,208 characters, so it stayed "(names loading...)" and
# the parent never linked to it (Megan 12/14: "something is broken here"). A
# long list goes out in pieces, each well under the cap.
INDEX_LIMIT = 3500
NAMES_PER_PIECE = 28            # how many "loading" replies to hold up front


def _short_link(url: str) -> str:
    """A reply's permalink without its '&cid=...' (the channel is already in
    the path): ~17 characters a name."""
    return url.split("&cid=")[0] if url else url


def index_pieces(links: Dict[str, str]) -> List[str]:
    """The thread's first reply (or replies): every interviewer's name, a link
    to her reply, A-Z, cut on whole lines so no piece passes INDEX_LIMIT."""
    lines = [f"• <{_short_link(links[n])}|{n}>" if links[n] else f"• {n}"
             for n in sorted(links, key=_name_order)]
    pieces, cur = [], "👉 *Tap your name:*"
    for ln in lines:
        if len(cur) + 1 + len(ln) > INDEX_LIMIT and "\n" in cur:
            pieces.append(cur)
            cur = ln
        else:
            cur += "\n" + ln
    pieces.append(cur)
    return pieces


def index_text(links: Dict[str, str]) -> str:
    """The whole list as one text (a preview / a test); the post uses index_pieces."""
    return "\n".join(index_pieces(links))


def _day_state(day: dt.date, preview: bool, mem: Dict) -> Dict:
    """The day thread: {"ts", "index", "names": {name: her reply ts}}. Live =
    the ledger (a later tick adds to the same thread); a preview = this run only."""
    if preview:
        return mem
    return (_ledger().get("_day_thread") or {}).get(day.isoformat()) or {}


def _put_day_state(day: dt.date, preview: bool, state: Dict, mem: Dict) -> None:
    if preview:
        mem.update(state)
        return
    data = _ledger()
    days = data.get("_day_thread") or {}
    days[day.isoformat()] = state
    data["_day_thread"] = dict(sorted(days.items())[-30:])
    _save(data)


def _open_day_thread(client, channel: str, day: dt.date, *, preview: bool, mem: Dict,
                     expected: int = 1) -> str:
    """The day's ONE thread (opened once), its first reply the name list
    (a long day holds a second "loading" reply right under it)."""
    state = _day_state(day, preview, mem)
    if state.get("ts"):
        return state["ts"]
    note = "  _(preview — only you see this)_" if preview else ""
    ts = client.chat_postMessage(channel=channel, text=f"{day_title(day)}{note}\n"
                                 "Open the thread 👇 and tap your name",
                                 unfurl_links=False, unfurl_media=False).get("ts")
    if not ts:
        return ""
    # the index is the FIRST reply; its links point at replies that don't exist
    # yet, so it goes up as a placeholder and is filled once they're posted
    index = client.chat_postMessage(channel=channel, thread_ts=ts,
                                    text="👉 *Tap your name:* (names loading...)").get("ts")
    more = []
    for _ in range(1, max(1, -(-expected // NAMES_PER_PIECE))):
        more.append(client.chat_postMessage(channel=channel, thread_ts=ts,
                                            text="(more names loading...)").get("ts") or "")
    _put_day_state(day, preview, {"ts": ts, "index": index or "", "index_more": more,
                                  "names": {}}, mem)
    return ts


def _name_reply(day: dt.date, name: str, reply_ts: str, *, preview: bool, mem: Dict,
                replace: bool = False) -> None:
    """Remember the reply her name links to (the first one, or a swapped PDF)."""
    state = _day_state(day, preview, mem)
    names = state.setdefault("names", {})
    if name not in names or (reply_ts and (replace or not names[name])):
        names[name] = reply_ts or names.get(name, "")     # "" = listed, not linked
        _put_day_state(day, preview, state, mem)


def _fill_index(client, channel: str, day: dt.date, *, preview: bool, mem: Dict) -> bool:
    """Every name in the list, linked; the parent points straight at the list
    (Slack opens a thread at a different spot depending on what's unread).
    True = the list and the parent are filled in."""
    state = _day_state(day, preview, mem)
    if not state.get("ts") or not state.get("names"):
        return False

    def link(ts: str) -> str:
        try:
            return client.chat_getPermalink(channel=channel, message_ts=ts)["permalink"]
        except Exception:  # noqa: BLE001
            return ""
    pieces = index_pieces({n: link(ts) if ts else "" for n, ts in state["names"].items()})
    slots = [state.get("index") or ""] + list(state.get("index_more") or [])
    try:
        for i, text in enumerate(pieces):
            if i < len(slots) and slots[i]:
                client.chat_update(channel=channel, ts=slots[i], text=text)
            else:        # more names than held up front: the extra piece goes last
                new = client.chat_postMessage(channel=channel, thread_ts=state["ts"],
                                              text=text).get("ts") or ""
                if i < len(slots):
                    slots[i] = new
                else:
                    slots.append(new)
        for ts in slots[len(pieces):]:          # a "loading" reply nothing went into
            if ts:
                try:
                    client.chat_delete(channel=channel, ts=ts)
                except Exception:  # noqa: BLE001
                    pass
        state["index"], state["index_more"] = slots[0], slots[1:len(pieces)]
        _put_day_state(day, preview, state, mem)
    except Exception as exc:  # noqa: BLE001
        print(f"  NAME LIST NOT FILLED ({type(exc).__name__}: {exc}) - the next tick retries")
        return False
    note = "  _(preview — only you see this)_" if preview else ""
    to_index = link(state["index"]) if state.get("index") else ""
    if to_index:
        try:
            client.chat_update(channel=channel, ts=state["ts"],
                               text=f"{day_title(day)}{note}\n👉 <{_short_link(to_index)}|Find your name here>")
        except Exception as exc:  # noqa: BLE001
            print(f"  PARENT NOT LINKED to the list ({type(exc).__name__}: {exc}) - the next tick retries")
            return False
    state["filled"] = True
    _put_day_state(day, preview, state, mem)
    print(f"  name list: {len(state['names'])} name(s) in {len(pieces)} "
          f"repl{'y' if len(pieces) == 1 else 'ies'}")
    return True


HEAL_DAYS = 7


def heal_lists(today: dt.date) -> None:
    """A tick's cheap check (no Fathom, no AI): a recent day thread whose name
    list didn't take (Fri 12/11: too long for Slack) is filled in now."""
    days = _ledger().get("_day_thread") or {}
    todo = [d for d, st in days.items()
            if st.get("ts") and st.get("names") and not st.get("filled")
            and 0 <= (today - dt.date.fromisoformat(d)).days <= HEAL_DAYS]
    if not todo:
        return
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    for d in sorted(todo):
        print(f"name list for {d} was never filled - filling it")
        _fill_index(client, CHANNEL_ID, dt.date.fromisoformat(d), preview=False, mem={})


def _one_thread_day(day: dt.date, preview: bool) -> bool:
    """ONE_THREAD for a new day. A day already posted as a thread per
    interviewer stays that way: a --refresh / regrade of an older day must edit
    those threads, never open a day thread beside them."""
    if preview:
        return ONE_THREAD
    data = _ledger()
    if (data.get("_day_thread") or {}).get(day.isoformat()):
        return True
    old = any(isinstance(v, dict) and v.get("date") == day.isoformat() for v in data.values())
    return ONE_THREAD and not old


def post(day: dt.date, graded: Dict[str, List], *, preview: bool,
         refresh: bool = False, one_thread: Optional[bool] = None,
         write_docs: bool = True) -> int:
    """one_thread None = ONE_THREAD. write_docs False = a preview rebuilt from
    the saved grades: the audit docs are already in Drive, leave them."""
    from automations.shared import slack_metrics_post as smp
    if SAMPLE and not preview and not refresh:
        graded = cap(graded, _saved(day))      # Fathom and the uploads both post here
    client = smp._client()
    channel = _dm_channel(client) if preview else CHANNEL_ID
    one = _one_thread_day(day, preview) if one_thread is None else one_thread
    mem: Dict = {}
    touched = False
    done = _ledger()
    failed = 0
    order = sorted(graded, key=_name_order) if one else list(graded)
    for name in order:
        rows = graded[name]
        todo = [r for r in rows if preview or refresh
                or str(r[0].get("recording_id")) not in done]
        if not todo:
            print(f"  {name}: all {len(rows)} already posted")
            continue
        if one:
            ts = _open_day_thread(client, channel, day, preview=preview, mem=mem,
                                  expected=len(order))
        elif preview:
            first = (f"*{thread_title(name)} — {day.strftime('%B')} {smp._ordinal(day.day)} "
                     f"{day.year}*  _(preview — only you see this)_")
            ts = client.chat_postMessage(channel=channel, text=first).get("ts")
        else:
            ts = smp.ensure_named_thread(thread_title(name), day, channel_id=channel).get("thread_ts")
        if not ts:
            print(f"  {name}: FAILED - no thread")
            failed += 1
            continue
        pdf_ok = _post_day_pdf(client, channel, ts, day, name, rows,
                               preview=preview, refresh=refresh,
                               mem=mem if one else None)
        first_text = one and not pdf_ok
        touched = True
        for m, result, skipped in todo:
            doc_link = ""
            if result and write_docs:
                # the full audit first: a reply without its doc would be marked
                # posted and never get one, so a failed upload skips the reply
                # and the next tick retries it
                try:
                    doc_link = doc.upload(m, name, result)
                except Exception as exc:  # noqa: BLE001
                    print(f"  {name} {_clock(fathom.start_ct(m))}: audit doc FAILED "
                          f"{type(exc).__name__}: {exc} - not posted")
                    failed += 1
                    continue
            if pdf_ok and DAY_PDF_ONLY:
                # the PDF is her reply; the audit doc above still gets written
                # (the board and its Week over Week tab read scores from it)
                if not preview:
                    _remember(m.get("recording_id"), day, channel, pdf_ok)
                continue
            text = reply_text(m, result, skipped=skipped, doc_link=doc_link)
            if first_text:
                # no PDF in the shared thread: her name on top of her first reply
                text = f"*{name}*\n{text}"
            was = done.get(str(m.get("recording_id"))) if refresh and not preview else None
            if was:
                # already in the thread: edit that reply, don't add a second one
                try:
                    resp = client.chat_update(channel=was["channel"], ts=was["ts"], text=text)
                except Exception as exc:  # noqa: BLE001
                    print(f"  {name} {_clock(fathom.start_ct(m))}: EDIT FAILED "
                          f"{type(exc).__name__}: {exc}")
                    failed += 1
                    continue
                print(f"  {name} {_clock(fathom.start_ct(m))}: "
                      f"{'edited in place' if resp.get('ok') else 'EDIT FAILED'}")
                failed += 0 if resp.get("ok") else 1
                continue
            try:
                resp = client.chat_postMessage(channel=channel, thread_ts=ts, text=text,
                                               unfurl_links=False, unfurl_media=False)
            except Exception as exc:  # noqa: BLE001
                print(f"  {name} {_clock(fathom.start_ct(m))}: FAILED {type(exc).__name__}: {exc}")
                failed += 1
                continue
            if not resp.get("ok"):
                failed += 1
                continue
            if not preview:
                _remember(m.get("recording_id"), day, channel, resp.get("ts"))
            if first_text:
                _name_reply(day, name, resp.get("ts"), preview=preview, mem=mem)
                first_text = False
            print(f"  {name} {_clock(fathom.start_ct(m))}: posted")
    if one and touched:
        _fill_index(client, channel, day, preview=preview, mem=mem)
    return 1 if failed else 0


def _prev_rows(day: dt.date, name: str, back: int = 14):
    """(her last earlier day with a grade, its rows) from the saved grades, for
    the PDF's "Most improved" (Megan 12/14: "focus on progression"); None =
    nothing saved yet."""
    for i in range(1, back + 1):
        d = day - dt.timedelta(days=i)
        try:
            rows = _day_rows(d, name, [], keep=False)
        except Exception:  # noqa: BLE001
            continue
        if any(r and not why for _, r, why in rows):
            return d, rows
    return None


def _rows_path(day: dt.date) -> Path:
    return OUT_DIR / "day_rows" / f"{day.isoformat()}.json"      # each posted grade


def _saved(day: dt.date) -> Dict[str, Dict]:
    """{recording id: {"name", "row"}} of the grades this machine saved that day."""
    try:
        return json.loads(_rows_path(day).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _day_rows(day: dt.date, name: str, rows, *, keep: bool) -> List:
    """This interviewer's whole day: the grades saved by earlier ticks, with
    these rows on top (a re-grade replaces the old one). keep = save these."""
    path, saved = _rows_path(day), _saved(day)
    for m, result, why in rows:
        m = {k: v for k, v in m.items() if k != "transcript"}      # the big part
        if isinstance(m.get("scheduled_ct"), dt.datetime):
            m["scheduled_ct"] = m["scheduled_ct"].isoformat()
        saved[str(m.get("recording_id"))] = {"name": name, "row": [m, result, why]}
    if keep:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(saved, default=str), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  day rows not saved ({type(exc).__name__}: {exc})")
    out = []
    for v in saved.values():
        if v.get("name") != name:
            continue
        m, result, why = v["row"]
        if isinstance(m.get("scheduled_ct"), str) and m["scheduled_ct"]:
            try:
                m["scheduled_ct"] = dt.datetime.fromisoformat(m["scheduled_ct"])
            except ValueError:
                pass
        out.append((m, result, why))
    return out


def cached_day(day: dt.date) -> Dict[str, List]:
    """{interviewer: her rows} from the grades this machine saved for `day`
    (_day_rows), oldest first: a preview of a posted day without re-grading."""
    path = OUT_DIR / "day_rows" / f"{day.isoformat()}.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        print(f"no saved grades for {day} on this machine ({path})")
        return {}
    out: Dict[str, List] = {}
    for name in {v.get("name") for v in saved.values() if v.get("name")}:
        out[name] = sorted(_day_rows(day, name, [], keep=False),
                           key=lambda r: r[0].get("recording_start_time") or "")
    return out


def pdf_comment(day: dt.date) -> str:
    # Megan, 2026-12-09: the note says what to DO with it
    # (a download tip on a second line was tried and dropped: "keep it like I had it")
    return f"📄 *Review your top 3 focus points before {day_pdf._next_day(day)}.*"


def _share_ts(client, channel: str, thread_ts: str, file_id: str, wait_s: float = 30) -> str:
    """The reply Slack made for an uploaded file. It shows once Slack has
    processed the file, so wait for it (activations_today does the same)."""
    import time
    deadline = time.monotonic() + wait_s
    while file_id:
        try:
            for m in client.conversations_replies(channel=channel, ts=thread_ts,
                                                  limit=200).get("messages") or []:
                if any(f.get("id") == file_id for f in m.get("files") or []):
                    return m["ts"]
        except Exception:  # noqa: BLE001
            pass
        if time.monotonic() >= deadline:
            break
        time.sleep(1)
    return ""


def _post_day_pdf(client, channel: str, ts: str, day: dt.date, name: str, rows,
                  *, preview: bool, refresh: bool, mem: Optional[Dict] = None) -> str:
    """The interviewer's day PDF as a reply in her thread. Returns the reply's ts
    ("" = none posted). Posted once per interviewer per day; a --refresh swaps
    it (the old file is deleted, so there's never two to pick between).
    mem not None = the day's ONE thread: her name tops the reply, and the
    name list learns where it is."""
    if not DAY_PDF or not any(r for _, r, why in rows if r and not why):
        return ""
    # a later tick has only its new interviews: the PDF is always the whole day
    rows = _day_rows(day, name, rows, keep=not preview)
    ids = sorted(str(m.get("recording_id")) for m, _, _ in rows)
    key = f"{day.isoformat()}|{name}"
    data = _ledger()
    was = (data.get("_day_pdf") or {}).get(key)
    if was and not refresh and not preview and set(ids) <= set(was.get("ids") or ()):
        print(f"  {name}: day PDF already posted")
        return was.get("ts") or ""
    path = day_pdf.make(name, day, rows, prev=_prev_rows(day, name))
    if not path:
        return ""
    one = mem is not None
    comment = f"*{name}*\n{pdf_comment(day)}" if one else pdf_comment(day)
    try:
        resp = client.files_upload_v2(channel=channel, thread_ts=ts, file=str(path),
                                      filename=path.name,
                                      title=f"{name} · 1st Round Scorecard · {day:%b} {day.day}",
                                      initial_comment=comment)
    except Exception as exc:  # noqa: BLE001
        print(f"  {name}: day PDF upload FAILED {type(exc).__name__}: {exc}")
        return ""
    if not resp.get("ok"):
        print(f"  {name}: day PDF upload FAILED")
        return ""
    from automations.shared import slack_metrics_post as smp
    file_id = smp._uploaded_file_id(resp)
    print(f"  {name}: day PDF posted")
    reply = _share_ts(client, channel, ts, file_id) if one else ""
    if one:
        if not reply:
            print(f"  {name}: day PDF not seen in the thread - her name won't link")
        _name_reply(day, name, reply, preview=preview, mem=mem, replace=True)
    if preview:
        return ts
    if was and was.get("file") and was.get("file") != file_id:
        try:
            client.files_delete(file=was["file"])
        except Exception as exc:  # noqa: BLE001
            print(f"  {name}: old day PDF not deleted ({type(exc).__name__}: {exc})")
        if was.get("reply") and was.get("reply") != reply:
            try:                     # her old name line, so the thread has one of her
                client.chat_delete(channel=channel, ts=was["reply"])
            except Exception:  # noqa: BLE001
                pass
    data = _ledger()
    data.setdefault("_day_pdf", {})[key] = {"file": file_id, "ts": ts, "channel": channel,
                                            "ids": ids, "reply": reply}
    _save(data)
    return ts


def docs_only(graded: Dict[str, List]) -> int:
    """Write each graded interview's audit doc, nothing in Slack."""
    failed = 0
    for name, rows in graded.items():
        for m, result, skipped in rows:
            if not result:
                print(f"  {name} {_clock(fathom.start_ct(m))}: no doc ({skipped})")
                continue
            try:
                print(f"  {name} {_clock(fathom.start_ct(m))}: {doc.upload(m, name, result)}")
            except Exception as exc:  # noqa: BLE001
                print(f"  {name} {_clock(fathom.start_ct(m))}: audit doc FAILED "
                      f"{type(exc).__name__}: {exc}")
                failed += 1
    return 1 if failed else 0


REGRADE_DAYS = 14


def regrade_first_read(day: dt.date, offices: List[str]) -> None:
    """An office that was on Rafael's script until today's check read its own
    (Andre, Frank, Nicolas, Hasan -- Eve 2026-10-29): its interviews of the
    last two weeks were graded on Rafael's pay, so re-grade them in place
    (--refresh --owner: same replies + docs, nothing new posted) and DM Eve
    what was fixed. Never holds the day's post."""
    since = (day - dt.timedelta(days=REGRADE_DAYS)).isoformat()
    days = sorted({v["date"] for v in _ledger().values()
                   if isinstance(v, dict) and since <= v.get("date", "") < day.isoformat()})
    lines = []
    for office in offices:
        bad = []
        for d in days:
            try:
                if main(["--date", d, "--post", "--refresh", "--owner", office]) != 0:
                    bad.append(d)
            except Exception as exc:  # noqa: BLE001
                print(f"REGRADE {office} {d} FAILED {type(exc).__name__}: {exc}")
                bad.append(d)
        lines.append(f"• {office}: auditorías del {since[5:]} al {day.isoformat()[5:]} "
                     + ("corregidas con su script" if not bad else
                        f"corregidas, menos {', '.join(bad)} (falló, revisar)"))
    try:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        client.chat_postMessage(channel=_dm_channel(client), text=(
            "✅ 1st rounds: estas oficinas ahora se auditan con SU script (antes con el "
            "de Raf). Corregí las auditorías ya hechas, mismos mensajes y docs:\n"
            + "\n".join(lines)))
    except Exception as exc:  # noqa: BLE001
        print(f"REGRADE DM FAILED {type(exc).__name__}: {exc}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.run")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--post", action="store_true", help="actually post (default: dry-run)")
    ap.add_argument("--preview-to-eve", action="store_true",
                    help="post in Eve's DM instead of the channel")
    ap.add_argument("--refresh", action="store_true",
                    help="re-grade interviews already posted that day and EDIT their "
                         "replies + docs in place (same links, no new post)")
    ap.add_argument("--docs-only", action="store_true",
                    help="with --post: write the audit docs only, no Slack (a past day)")
    ap.add_argument("--owner", action="append", default=[],
                    help="with --docs-only or --refresh: only this owner's recordings "
                         "(repeatable) -- a Zoom whose Fathom key came late (Jennifer/Mercy, "
                         "Eve 10/22), an office graded on the wrong script (Andre, 10/29)")
    ap.add_argument("--no-grade", action="store_true", help="list the recordings only, no AI")
    ap.add_argument("--due", action="store_true",
                    help="scheduled tick: only on a weekday after 6 PM CT, once a day")
    ap.add_argument("--preview-to-megan", action="store_true",
                    help="a preview in Megan's DM instead (implies the preview)")
    ap.add_argument("--one-thread", action="store_true",
                    help="preview only: the day as ONE thread + a 'Tap your name' list")
    ap.add_argument("--from-cache", action="store_true",
                    help="preview only: rebuild --date from the grades this machine saved "
                         "(no re-grading, no audit docs written)")
    args = ap.parse_args(argv)
    global PREVIEW_TO
    if args.preview_to_megan:
        PREVIEW_TO, args.preview_to_eve = MEGAN_USER_ID, True
    if (args.one_thread or args.from_cache) and not args.preview_to_eve:
        ap.error("--one-thread / --from-cache are for a preview (--preview-to-megan or "
                 "--preview-to-eve)")
    if args.owner and args.post and not (args.docs_only or args.refresh):
        ap.error("--owner is for --docs-only / --refresh: a live post must never leave "
                 "interviews out")
    if args.from_cache:
        day = dt.date.fromisoformat(args.date) if args.date else \
            dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT).date()
        graded = cached_day(day)
        print(f"1st Round Scorecards for {day:%a %b %d, %Y} from the saved grades: "
              f"{len(graded)} interviewer(s)")
        if not graded:
            return 1
        if not args.post:
            print("\n".join(sorted(graded, key=_name_order)))
            print("DRY-RUN: nothing posted")
            return 0
        return post(day, graded, preview=True, one_thread=args.one_thread or None,
                    write_docs=False)
    now = dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT)
    if args.due and args.post:
        # 4:45 PM CT: who interviewed and didn't upload -> tagged in
        # #ars-team-announcements (Camila 12/7); never holds the 6 PM post
        from automations.first_round_scorecards import uploads
        if uploads.LIVE and uploads.due(now):
            try:
                uploads.run(now.date(), post=True)
            except Exception as exc:  # noqa: BLE001
                print(f"UPLOADS CHECK FAILED {type(exc).__name__}: {exc}")
    if args.due and args.post:
        # a recent day whose name list didn't take is filled in (Megan 12/14)
        try:
            heal_lists(now.date())
        except Exception as exc:  # noqa: BLE001
            print(f"NAME LIST CHECK FAILED {type(exc).__name__}: {exc}")
    if args.due and args.post:
        # the recordings Fathom doesn't have, graded overnight on Lucy 3
        # (Megan 12/17): into the thread of the day they're from
        from automations.first_round_scorecards import uploaded
        try:
            uploaded.post_ready(now.date())
        except Exception as exc:  # noqa: BLE001
            print(f"UPLOADED RECORDINGS FAILED {type(exc).__name__}: {exc}")
        # ... and in each office's own thread, like everyone's (Eve 12/21)
        from automations.first_round_scorecards import office_post
        try:
            if office_post.LIVE:
                office_post.post_uploads(now)
        except Exception as exc:  # noqa: BLE001
            print(f"UPLOADS IN THE OFFICE THREADS FAILED {type(exc).__name__}: {exc}")
    if args.due and not due(now):
        if args.post and now.time() >= POST_AFTER:
            # the day is posted: her PDF also goes under the New Script
            # Tracker's 7 PM post, once it's up (Megan 12/14)
            from automations.first_round_scorecards import tracker_reply
            tracker_reply.run_tick(now.date())
        return 0
    day = dt.date.fromisoformat(args.date) if args.date else now.date()
    live = args.post and not args.preview_to_eve and not args.no_grade and not args.docs_only

    print(f"1st Round Scorecards for {day:%a %b %d, %Y}")
    first_read: List[str] = []
    if live and not args.date:
        # a script Camila changed in Slack today is graded on today (Camila,
        # 2026-10-12); a failure here never holds the post
        from automations.first_round_scorecards import script_watch
        try:
            script_watch.check(today=day)
            first_read = list(script_watch.FIRST_READ)
        except Exception as exc:  # noqa: BLE001
            print(f"SCRIPT WATCH FAILED {type(exc).__name__}: {exc}")
    # every Zoom in Camila's sheet: dry-runs + Eve's preview always, the
    # channel while fathom.SHEET_KEYS_LIVE is on
    graded = build(day, do_grade=not args.no_grade,
                   skip=set(_ledger()) if live and not args.refresh else (),
                   sample=SAMPLE and live and not args.refresh,
                   only=set(_ledger()) if SAMPLE and live and args.refresh else None,
                   with_sheet=fathom.SHEET_KEYS_LIVE or not live, owners=set(args.owner))
    if not graded:
        print("no 1st round to post (none recorded, or all already posted)")
        if live:
            _mark_day_done(day)
            _watch_dm(day, {})
        return 0
    for name, rows in graded.items():
        print(f"\n=== {thread_title(name)} ({len(rows)}) ===")
        for m, result, skipped in rows:
            print(reply_text(m, result, skipped=skipped))
            if result and not args.post:
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                page = OUT_DIR / f"{day}_{fathom.start_ct(m):%H%M}_{name}.html"
                page.write_text(doc.build_html(m, name, result), encoding="utf-8")
                print(f"    full audit (dry-run copy): {page}")
            if result:
                for key, q, _ in grade.items_for(result):
                    it = result["items"][key]
                    print(f"    {'YES' if it['happened'] else 'NO ':<3} {q}  -- {it['note']}")
            print()
    if not args.post or args.no_grade:
        print("DRY-RUN: nothing posted")
        return 0
    if args.docs_only:
        print("AUDIT DOCS ONLY (nothing in Slack)")
        return docs_only(graded)
    where = (("Megan's" if PREVIEW_TO else "Eve's") + " DM (preview)") if args.preview_to_eve \
        else "#ars-recruiting-numbers"
    print(f"POSTING to {where}")
    if args.owner and args.refresh and live:
        # one office re-graded (Andre on his own script, 2026-10-29): EDIT the
        # replies already in the threads + their docs, rebuild the board --
        # nothing new posted, the day's other posts already went out
        done = _ledger()
        graded = {n: [r for r in rows if str(r[0].get("recording_id")) in done]
                  for n, rows in graded.items()}
        graded = {n: rows for n, rows in graded.items() if rows}
        rc = post(day, graded, preview=False, refresh=True) if graded else 0
        from automations.first_round_scorecards import board
        try:
            print(f"BOARD: {board.update(day)}")
        except Exception as exc:  # noqa: BLE001
            print(f"BOARD FAILED {type(exc).__name__}: {exc}")
        return 1 if rc or GRADE_FAILED else 0
    rc = post(day, graded, preview=args.preview_to_eve, refresh=args.refresh,
              one_thread=True if args.one_thread else None)
    if GRADE_FAILED:
        print(f"{len(GRADE_FAILED)} interview(s) not graded (AI error) - the next tick retries them")
        rc = 1
    if live and rc == 0:
        _mark_day_done(day)
        _watch_dm(day, graded)
    if live:
        from automations.first_round_scorecards import tracker_reply
        tracker_reply.run_tick(day)
    if live:
        # the week's board reads the docs just written; a board failure must
        # not hold the post (it's rebuilt whole on the next run)
        from automations.first_round_scorecards import board
        try:
            link = board.update(day)
            print(f"BOARD: {link}")
        except Exception as exc:  # noqa: BLE001
            print(f"BOARD FAILED {type(exc).__name__}: {exc}")
        else:
            if rc == 0:      # the day is fully audited
                _board_post(day, link, board.LAST_ROWS)
                # each office's scorecard in its own recruiting channel
                # (Rafael via Camila, 2026-10-07), once the sample is OK'd
                from automations.first_round_scorecards import office_post
                if office_post.LIVE:
                    try:
                        office_post.post_day(board.LAST_ROWS, day, sample=False)
                        office_post.post_summary(board.LAST_ROWS, day, sample=False)
                    except Exception as exc:  # noqa: BLE001
                        print(f"OFFICE POSTS FAILED {type(exc).__name__}: {exc}")
    if first_read:
        regrade_first_read(day, first_read)
    if live and rc == 0 and not args.date:
        # Lucy's audit checker (Eve 10/22): a Zoom that silently stopped being
        # audited -> a thread tagging Camila; never holds the post
        from automations.first_round_scorecards import checker
        if checker.LIVE:
            done = _ledger()
            missed: Dict[str, int] = {}
            for rows in graded.values():
                for m, _, _ in rows:
                    if str(m.get("recording_id")) not in done and m.get("owner"):
                        missed[m["owner"]] = missed.get(m["owner"], 0) + 1
            try:
                checker.run(day, post=True, preview=False, missed=missed)
            except Exception as exc:  # noqa: BLE001
                print(f"AUDIT CHECKER FAILED {type(exc).__name__}: {exc}")
        # 1st Round Recordings Check (Eve 12/2): every slot AppStream says
        # happened vs what Fathom recorded -> the week's pinned thread
        from automations.first_round_scorecards import coverage
        if coverage.LIVE:
            try:
                coverage.run(day, post=True, preview=False)
            except Exception as exc:  # noqa: BLE001
                print(f"RECORDINGS CHECK FAILED {type(exc).__name__}: {exc}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
