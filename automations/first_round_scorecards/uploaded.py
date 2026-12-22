"""1st rounds Fathom never recorded: grade the files uploaded on the ARS Recordings web.

Megan, 2026-12-17: the nightly scorecards only grade Fathom, so anything an
interviewer records herself (breakout rooms, phone voice memos) and uploads is
never graded. This takes those uploads and puts them in the same day thread.

    ARS Recordings sheet, tab 'Recordings' (Fecha | Entrevistador/a | Link | Subido | Oficina)
      -> the Drive folder / file behind each non-Fathom link
      -> which DAY each recording is from (people keep one folder for weeks)
      -> skip the ones Fathom recorded too (a 90 s clip compared with that
         day's Fathom transcripts; only a doubtful one is compared whole)
      -> whisper (zoom_local) -> grade.py -> run.post(), like a Fathom one

The same file uploaded twice is graded once: its id here is Drive's md5.
Transcripts and grades are kept in output/first_round_scorecards/uploaded/, so
a second run pays for nothing again.

How it runs when LIVE, in two halves, because hearing a day takes hours
and Lucy 1 is the busy one:
    Lucy 3  night()       deploy/first_round_uploaded.sh, 7 PM CT: hears and grades,
                          leaves the grades in Drive
    Lucy 1  post_ready()  on run.py's own tick: puts them in the day's thread; from
                          8 AM office_post.post_uploads() adds them to each office's
LIVE = False turns both off.

    python -m automations.first_round_scorecards.uploaded --date 2026-12-16 --list   # files only, no AI
    python -m automations.first_round_scorecards.uploaded --date 2026-12-16 --post   # sample, Eve's DM
    ... --who Valentina        only that interviewer (repeatable)
    ... --speed-test --post    the Mac's graphics chip against the saved run; Eve's DM
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.first_round_scorecards import fathom, uploads, zoom_local

LIVE = True                      # Eve, 2026-12-18, with the random 5 a day per person
START = dt.date(2026, 12, 18)    # the first day graded: no backlog
NIGHT_FROM, NIGHT_UNTIL = dt.time(19, 0), dt.time(2, 30)   # CT; Lucy 3's 4 AM run comes after
HANDOFF = "Lucy - uploaded 1st round grades"
LOOKBACK_DAYS = 3                # live: uploads come in the same night or the next day
CACHE = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "uploaded"
FIELDS = "id,name,mimeType,size,createdTime,modifiedTime,md5Checksum"
FOLDER = "application/vnd.google-apps.folder"
CLIP_SECONDS = 90
MIN_MINUTES, MAX_MINUTES = 3, 45   # over 45: several interviews in one file (12/16, 64 min)
WORKERS = 4
MAX_PER_PERSON = 5               # graded per interviewer per day (Megan 2026-12-18, the AI cost)
SLOW = True                      # grade in a batch: same model, half the price, up to 24 h
BATCH_UNTIL = dt.time(6, 0)      # CT; how long the night waits for it (no load, just waiting)

_LINK = re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/)?folders/|file/d/|open\?id=)([\w-]+)")
_ZOOM = re.compile(r"^(?:audio|video)\d{6,}\.(?:m4a|mp4)$", re.I)
_WHATSAPP = re.compile(r"(\d{4})-(\d{2})-(\d{2}) at \d{1,2}\.\d{2}\.\d{2}", re.I)
_FOLDER_DAY = re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})(?!\d)")
_SLOT = re.compile(r"(?<![\d.])(\d{1,2})[:;](\d{2})(?!\d)")


# ---- which day (pure) --------------------------------------------------------
def _ct(stamp: str) -> dt.datetime:
    return fathom._utc(stamp).astimezone(fathom.CT)


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_day(f: Dict, row_days: List[dt.date]) -> dt.date:
    """The day a recording is from. In order: the date in its name (WhatsApp),
    its subfolder's ('12/16'), the moment Zoom saved it, else the upload: the
    last day this folder was registered for that isn't after the upload
    (a 12/15 upload registered on the morning of 12/16 is 12/15)."""
    m = _WHATSAPP.search(f["name"])
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    made = _ct(f["createdTime"]).date()
    m = _FOLDER_DAY.search(f.get("folder") or "")
    if m:
        try:
            d = dt.date(made.year, int(m.group(1)), int(m.group(2)))
            return d if d <= made else d.replace(year=made.year - 1)
        except ValueError:
            pass
    if _ZOOM.match(f["name"]):
        return _ct(f["modifiedTime"]).date()
    near = [d for d in row_days if dt.timedelta(0) <= made - d <= dt.timedelta(days=4)]
    return max(near) if near else made


def slot_start(name: str, day: dt.date) -> Optional[dt.datetime]:
    """'Slot 9:45.m4a' -> 9:45 AM that day; 1-6 is the afternoon."""
    m = None if _WHATSAPP.search(name) else _SLOT.search(name)
    if not m or not (1 <= int(m.group(1)) <= 12 and int(m.group(2)) < 60):
        return None
    h = int(m.group(1))
    return dt.datetime(day.year, day.month, day.day, h + 12 if h < 7 else h,
                       int(m.group(2)), tzinfo=fathom.CT)


def owner_of(office: str) -> str:
    """'ALPHALETE MARKETING (Irving) — Rafael Hidalgo' -> 'Rafael Hidalgo'."""
    return re.split(r"\s+[—–-]\s+", (office or "").strip())[-1].strip()


# ---- also on Fathom? (pure) ----------------------------------------------------
def _grams(text: str, n: int = 4) -> set:
    t = re.findall(r"[a-z']+", text.lower())
    return {tuple(t[i:i + n]) for i in range(len(t) - n + 1)}


class FathomDay:
    """The day's Fathom transcripts. Everyone reads the same script, so a phrase
    weighs by how FEW recordings have it: the applicant's words decide."""

    def __init__(self, meetings: List[Dict]):
        self.docs = [(m, _grams(" ".join(x.get("text") or "" for x in m.get("transcript") or [])))
                     for m in meetings]
        self.df = Counter(g for _, s in self.docs for g in s)

    def _weight(self, grams: set) -> float:
        n = len(self.docs) + 1
        return sum(math.log(n / (self.df[g] + 1)) + 0.05 for g in grams)

    def best(self, text: str) -> Tuple[float, float, Optional[Dict]]:
        """(closest score, second closest, the closest meeting)."""
        q = _grams(text)
        total = self._weight(q)
        if not total or not self.docs:
            return 0.0, 0.0, None
        got = sorted(((self._weight(q & s) / total, i) for i, (_, s) in enumerate(self.docs)),
                     reverse=True)
        return got[0][0], got[1][0] if len(got) > 1 else 0.0, self.docs[got[0][1]][0]


def verdict(top: float, second: float) -> str:
    """'new' / 'same' / 'unsure'. Measured on 12/16: recorded by Fathom too =
    0.64 and 0.83; not on Fathom = 0.02 to 0.23; but ANOTHER interview by the
    same person reached 0.61, so 'same' also has to stand out from the second."""
    if top < 0.35:
        return "new"
    return "same" if top >= 0.5 and top >= 1.25 * second else "unsure"


# ---- Drive -----------------------------------------------------------------------
def rows_for(days: List[dt.date], values: List[List[str]], who=()) -> List[Dict]:
    """One entry per (person, Drive link) registered on those days or the few
    after, with every day that link was ever registered for."""
    lo, hi = min(days), max(days) + dt.timedelta(days=LOOKBACK_DAYS)
    out: Dict[tuple, Dict] = {}
    seen: Dict[tuple, set] = {}
    for r in values:
        r = (list(r) + [""] * 5)[:5]
        m = _LINK.search(r[2])
        if not m or not r[1].strip():
            continue
        try:
            d = dt.date.fromisoformat(r[0].strip()[:10])
        except ValueError:
            continue
        if who and not any(uploads._fold(w) in uploads._fold(r[1]) for w in who):
            continue
        key = (r[1].strip(), m.group(1))
        seen.setdefault(key, set()).add(d)
        if lo <= d <= hi:
            out.setdefault(key, {"who": key[0], "id": key[1], "offices": {}})["offices"][d] = owner_of(r[4])
    for key, e in out.items():
        e["days"] = sorted(seen[key])
    return list(out.values())


def _files(entry: Dict) -> List[Dict]:
    """The recordings behind one link (a folder and its subfolders, or one file)."""
    from automations.first_round_scorecards import drive_auth
    svc = drive_auth.service()

    def walk(fid: str, folder: str, depth: int) -> List[Dict]:
        got, tok = [], None
        while True:
            r = svc.files().list(q=f"'{fid}' in parents and trashed=false",
                                 fields=f"nextPageToken,files({FIELDS})", pageSize=200,
                                 pageToken=tok, supportsAllDrives=True,
                                 includeItemsFromAllDrives=True).execute()
            got += r.get("files", [])
            tok = r.get("nextPageToken")
            if not tok:
                break
        out = [dict(f, folder=folder) for f in zoom_local.pick_audio(got)]
        if depth:
            for f in got:
                if f["mimeType"] == FOLDER:
                    out += walk(f["id"], f["name"], depth - 1)
        return out

    top = svc.files().get(fileId=entry["id"], fields=FIELDS, supportsAllDrives=True).execute()
    if top["mimeType"] == FOLDER:
        return walk(entry["id"], top["name"], 2)
    return [dict(f, folder="") for f in zoom_local.pick_audio([top])]


def find(days: List[dt.date], who=()) -> Tuple[List[Dict], List[str]]:
    """(recordings of those days, links that didn't open). One per md5."""
    values = uploads._values(uploads.UPLOADS_SHEET, f"'{uploads.UPLOADS_TAB}'!A:E")[1:]
    entries = rows_for(days, values, who)

    def one(e):
        try:
            return _files(e), ""
        except Exception as exc:  # noqa: BLE001 -- one private folder can't hold the rest
            return [], f"{e['who']} ({type(exc).__name__} {getattr(exc, 'status_code', '')})"

    out, closed, seen = [], [], set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for e, (files, err) in zip(entries, pool.map(one, entries)):
            if err:
                closed.append(err)
            for f in files:
                key = f.get("md5Checksum") or f["id"]
                day = file_day(f, e["days"])
                if day not in days or key in seen:
                    continue
                seen.add(key)
                # the office typed for that day, else the closest one for this link
                near = min(e["offices"], key=lambda d: abs((d - day).days))
                out.append(dict(f, key=key, day=day, who=e["who"], owner=e["offices"][near]))
    return out, closed


# ---- one recording ---------------------------------------------------------------
_HEAVY = threading.Semaphore(2)     # downloads are up to 300 MB each


def _download(file_id: str, path: Path) -> None:
    from googleapiclient.http import MediaIoBaseDownload
    from automations.first_round_scorecards import drive_auth
    with path.open("wb") as out:
        dl = MediaIoBaseDownload(out, drive_auth.service().files().get_media(
            fileId=file_id, supportsAllDrives=True), chunksize=32 * 1024 * 1024)
        done = False
        while not done:
            _, done = dl.next_chunk(num_retries=3)


def memo_start(path: Path) -> Optional[dt.datetime]:
    """When an iPhone voice memo STARTED (checked 12/16: the same minute as
    Fathom's). Zoom's and other apps' stamp is when the file was saved: no use."""
    import av
    with av.open(str(path)) as c:
        meta = dict(c.metadata)
    if "voice-memo-uuid" not in meta or not meta.get("creation_time"):
        return None
    return _ct(meta["creation_time"].split(".")[0].rstrip("Z") + "Z")


def _cache(key: str) -> Dict:
    try:
        return json.loads((CACHE / f"{key}.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _keep(key: str, data: Dict) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")


def listen(f: Dict, fday: FathomDay) -> Dict:
    """{minutes, start, lines, skip, match}: transcribed unless Fathom has it."""
    data = _cache(f["key"])
    if data.get("heard"):
        return data
    with _HEAVY, tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / ("in" + Path(f["name"]).suffix.lower())
        _download(f["id"], src)
        started = memo_start(src)
        audio = zoom_local._decode(src)
        data = {"heard": True, "minutes": round(len(audio) / 16000 / 60, 1), "skip": "",
                "start": started.isoformat() if started else "", "lines": []}
        if data["minutes"] < MIN_MINUTES:
            data["skip"] = f"under {MIN_MINUTES} minutes"
        elif data["minutes"] > MAX_MINUTES:
            data["skip"] = f"{data['minutes']:.0f} minutes: more than one interview in the same file"
        else:
            at = int(len(audio) * 0.35)
            clip = zoom_local.hear(audio[at:at + CLIP_SECONDS * 16000])
            top, second, _ = fday.best(" ".join(t for _, _, t in clip))
            kind = verdict(top, second)
            if kind != "same":
                cues = zoom_local.hear(audio)
                data["lines"] = [[zoom_local._stamp(a)[:8], t] for a, _, t in cues]
                if kind == "unsure":
                    top, second, _ = fday.best(" ".join(t for _, _, t in cues))
                    kind = verdict(top, second)
            data["match"] = [round(top, 2), round(second, 2), kind]
            if kind == "same":
                data["skip"] = "Fathom recorded it too"
    _keep(f["key"], data)
    return data


def meeting(f: Dict, heard: Dict, order: int = 0) -> Dict:
    """The upload in the shape run.py / day_pdf.py read a Fathom meeting in.
    No start time on the file = 8 AM + its place in the day (so they stay in
    order) and time_known False: the PDF never shows that clock as real."""
    start = dt.datetime.fromisoformat(heard["start"]) if heard.get("start") \
        else slot_start(f["name"], f["day"])
    known = start is not None
    if start is None:
        start = dt.datetime(f["day"].year, f["day"].month, f["day"].day, 8,
                            tzinfo=fathom.CT) + dt.timedelta(minutes=order)
    return {"recording_id": "upload-" + f["key"], "source": "upload", "time_known": known,
            "recording_start_time": _iso(start),
            "recording_end_time": _iso(start + dt.timedelta(minutes=heard["minutes"])),
            "share_url": f"https://drive.google.com/file/d/{f['id']}/view",
            "owner": f["owner"], "recorded_by": {"name": f["who"]},
            "transcript": [{"timestamp": s, "text": t, "speaker": {"display_name": "?"}}
                           for s, t in heard["lines"]]}


def use_slot(m: Dict) -> None:
    """No start time of its own: the slot AppStream has for that applicant."""
    if m["time_known"]:
        return
    sched = m.get("scheduled_ct")
    if not isinstance(sched, dt.datetime):
        m.pop("scheduled_ct", None)
        return
    length = fathom._utc(m["recording_end_time"]) - fathom._utc(m["recording_start_time"])
    m["recording_start_time"], m["recording_end_time"] = _iso(sched), _iso(sched + length)


def in_fathom(meetings: List[Dict], who: str, tracker=None) -> int:
    """How many of that day's Fathom interviews this person ran, in any office:
    the limit is per person, wherever it was recorded."""
    from automations.first_round_scorecards import names, run, zooms
    real = [m for m in meetings if len(m.get("transcript") or []) >= run.MIN_TRANSCRIPT_LINES]
    for m in real:
        m.setdefault("owner", zooms.owner(m, fathom.start_ct(m)))
    mine = {names.fold(who), (names.fold(who).split() or [""])[0]}
    if tracker is not None:
        mine = {names.fold(tracker.display(tracker._known(who)))}
    return sum(p in mine for p in run.people(real, tracker))


def _ask_args(f: Dict) -> Dict:
    from automations.first_round_scorecards import grade
    return {"owner": f["owner"], "script": grade.script_for(f["who"])}


def _grade_now(f: Dict, m: Dict) -> Dict:
    from automations.first_round_scorecards import grade
    return grade.grade(fathom.transcript_text(m), interviewer_speaker=zoom_local.UNLABELED,
                       **_ask_args(f))


def _grade_all(jobs: List[tuple], slow: bool, until: float) -> Dict[str, object]:
    """[(file, meeting, heard)] -> {key: the grade, "later" or the exception}.
    A batch still running at `until` is picked up by the next run (its id is
    kept, so it isn't paid twice); one the batch couldn't do is graded directly."""
    from automations.first_round_scorecards import grade
    out: Dict[str, object] = {f["key"]: h["result"] for f, _, h in jobs if h.get("result")}
    todo = {f["key"]: (f, m, h) for f, m, h in jobs if f["key"] not in out}
    if slow and todo:
        fresh = {k: v for k, v in todo.items() if not v[2].get("batch")}
        if fresh:
            sent = grade.batch_send({k: grade.ask(
                fathom.transcript_text(m), interviewer_speaker=zoom_local.UNLABELED, **_ask_args(f))
                for k, (f, m, _) in fresh.items()})
            print(f"batch {sent}: {len(fresh)} interview(s) sent to be graded", flush=True)
            for k, (_, _, h) in fresh.items():
                h["batch"] = sent
                _keep(k, h)
        for b in sorted({h["batch"] for _, _, h in todo.values()}):
            try:
                got = grade.batch_read(b, until)
            except Exception as exc:  # noqa: BLE001 -- graded directly below
                print(f"batch {b} not read ({type(exc).__name__}: {str(exc)[:200]})", flush=True)
                got = {}
            for k, (f, _, h) in todo.items():
                if h["batch"] != b:
                    continue
                if got is None:
                    out[k] = "later"
                elif got.get(k) is not None:
                    try:
                        out[k] = grade.answer(got[k], **_ask_args(f))
                    except Exception as exc:  # noqa: BLE001 -- graded directly below
                        print(f"  {f['who']} {f['name']}: batch answer unusable ({exc})", flush=True)
    left = [v for k, v in todo.items() if k not in out]

    def direct(job):
        try:
            return _grade_now(job[0], job[1])
        except Exception as exc:  # noqa: BLE001 -- left out, the next run retries it
            return exc
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for (f, _, _), got in zip(left, pool.map(direct, left)):
            out[f["key"]] = got
    for k, (_, _, h) in todo.items():
        if isinstance(out[k], dict):
            h["result"] = out[k]
            h.pop("batch", None)
            _keep(k, h)
    return out


def build(days: List[dt.date], *, who=(), skip=(), stop_at=None, until=None,
          used=None) -> Tuple[Dict[dt.date, Dict[str, List]], Dict]:
    """({day: {interviewer: [(meeting, result, why not)]}}, what happened).
    stop_at = no new recording is heard after it; until = how long to wait for
    the grades; used = {"day|who": graded on an earlier night}."""
    from automations.first_round_scorecards import names, run
    from automations.shared import pkg
    t0 = time.monotonic()
    files, closed = find(days, who)
    files = [f for f in files if "upload-" + f["key"] not in skip]
    files.sort(key=lambda f: (f["who"], f["day"], f["modifiedTime"], zoom_local._natural(f["name"])))
    note: Dict = {"files": len(files), "closed": closed, "fathom": [], "skipped": [],
                  "failed": [], "later": [], "over": 0, "used": Counter(used or {}),
                  "minutes": 0.0, "took": 0}
    print(f"{len(files)} uploaded recording(s); {len(closed)} link(s) that don't open")
    if not files:
        return {}, note
    pkg.ensure("faster_whisper", "faster-whisper")       # once, before the threads
    with ThreadPoolExecutor(max_workers=4) as pool:
        fday = dict(zip(days, pool.map(fathom.meetings_on, days)))
    compare = {d: FathomDay(ms) for d, ms in fday.items()}
    tracker = names.load_safe(max(days))
    order = {f["key"]: i for i, f in enumerate(files)}
    people: Dict[str, List[Dict]] = {}
    for f in files:
        people.setdefault(f"{f['day'].isoformat()}|{f['who']}", []).append(f)

    def one(pair):
        """One interviewer's day: heard until there are enough to grade."""
        person, mine = pair
        left = MAX_PER_PERSON - note["used"][person] - in_fathom(
            fday[mine[0]["day"]], mine[0]["who"], tracker)
        out = []
        for f in sorted(mine, key=lambda f: run.drawn(f["key"])):    # at random (Megan 12/18)
            tag = f"{f['who']} {f['day']:%m/%d} {f['name']}"
            if left <= 0:
                out.append((f, {}, None, "over"))
                continue
            if stop_at and time.time() >= stop_at:
                out.append((f, {}, None, "later"))
                continue
            try:
                heard = listen(f, compare[f["day"]])
                if heard.get("skip"):
                    why, m = heard["skip"], None
                else:
                    m = meeting(f, heard, order[f["key"]])
                    why = "" if len(m["transcript"]) >= run.MIN_TRANSCRIPT_LINES \
                        else "the recording has almost no talking"
                    left -= not why
                print(f"  {tag}: {why or 'heard'} {heard.get('match', '')}", flush=True)
                out.append((f, heard, m, why))
            except Exception as exc:  # noqa: BLE001 -- left out, the next run retries it
                print(f"  {tag}: FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)
                out.append((f, {}, None, None))
        return out

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = [r for got in pool.map(one, people.items()) for r in got]
    grades = _grade_all([(f, m, h) for f, h, m, why in rows if m and not why], SLOW,
                        until or time.time() + 3 * 3600)
    out: Dict[dt.date, Dict[str, List]] = {}
    for f, heard, m, why in rows:
        note["minutes"] += heard.get("minutes", 0)
        tag, result = f"{f['who']} {f['name']}", None
        if m and not why:
            got = grades[f["key"]]
            if isinstance(got, Exception):
                print(f"  {tag}: GRADE FAILED {type(got).__name__}: {str(got)[:200]}", flush=True)
                why = None
            elif got == "later":
                m, why = None, "later"
            elif got.get("is_interview", True):
                result = got
                note["used"][f"{f['day'].isoformat()}|{f['who']}"] += 1
            else:
                why = got.get("not_interview_reason") or "not a 1st round interview"
        if why is None:
            note["failed"].append(tag)
        elif why == "over":
            note["over"] += 1
        elif m is None:
            key = "later" if why == "later" else \
                "fathom" if why.startswith("Fathom") else "skipped"
            note[key].append(f"{tag} ({why})")
        else:
            name = tracker.display(tracker._known(f["who"])) if tracker else f["who"]
            day = fathom.start_ct(m).date()     # a voice memo knows its own day
            out.setdefault(day, {}).setdefault(name, []).append((m, result, why))
    for day, graded in out.items():
        run._add_scheduled(day, graded)
        for mine in graded.values():
            for m, _, _ in mine:
                use_slot(m)
            mine.sort(key=lambda r: fathom.start_ct(r[0]))
    note["took"] = round((time.monotonic() - t0) / 60)
    return out, note


def report(day: dt.date, graded: Dict[str, List], note: Dict) -> str:
    n = sum(1 for rows in graded.values() for _, r, _ in rows if r)
    out = [f":test_tube: *Sample – uploaded recordings, {day:%A} {day.month}/{day.day}* (only you see this)",
           f"• {note['files']} recordings uploaded · {note['minutes'] / 60:.1f} hours of audio",
           f"• {n} graded, {len(graded)} interviewers (next thread)",
           f"• {len(note['fathom'])} skipped: Fathom recorded them too"]
    if note["over"]:
        out.append(f"• {note['over']} left out: {MAX_PER_PERSON} a day per person")
    for label, key in (("not gradable", "skipped"), ("failed", "failed"),
                       ("left for the next night", "later"),
                       ("links Lucy can't open", "closed")):
        if note[key]:
            more = f" and {len(note[key]) - 8} more" if len(note[key]) > 8 else ""
            out.append(f"• {len(note[key])} {label}: " + "; ".join(note[key][:8]) + more)
    out.append(f"• Lucy took {note['took']} minutes")
    return "\n".join(out)


def count(day: dt.date, who=()) -> Tuple[str, int]:
    """(text, how many failed). How much of a day's uploads Fathom has too, from
    the 90 s clip alone: nothing graded, saved or posted. Minutes are the files'
    real length, so the text says how long the rest would take to hear."""
    from automations.shared import pkg
    files, closed = find([day], who)
    pkg.ensure("faster_whisper", "faster-whisper")
    fday = FathomDay(fathom.meetings_on(day))

    def one(f):
        try:
            with _HEAVY, tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / ("in" + Path(f["name"]).suffix.lower())
                _download(f["id"], src)
                audio = zoom_local._decode(src)
                mins = len(audio) / 16000 / 60
                at = int(len(audio) * 0.35)
                clip = audio[at:at + CLIP_SECONDS * 16000].copy()
                del audio
            if not MIN_MINUTES <= mins <= MAX_MINUTES:
                kind, got = "length", (0.0, 0.0)
            else:
                got = fday.best(" ".join(t for _, _, t in zoom_local.hear(clip)))[:2]
                kind = verdict(*got)
        except Exception as exc:  # noqa: BLE001 -- the count says how many it lacks
            print(f"  {f['who']} {f['name']}: FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            return f["who"], "failed", 0.0
        print(f"  {f['who']} {f['name']}: {mins:.1f} min {kind} {got[0]:.2f} {got[1]:.2f}", flush=True)
        return f["who"], kind, mins

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = list(pool.map(one, files))
    kinds = ("new", "same", "unsure", "length", "failed")
    out = [f"COUNT {day}: {len(rows)} uploads, {len(fday.docs)} Fathom recordings, "
           f"links that don't open: {len(closed)}"]
    for k in kinds:
        mine = [m for _, x, m in rows if x == k]
        out.append(f"COUNT {k}: {len(mine)} ({sum(mine) / 60:.1f} h)")
    for w in sorted({w for w, _, _ in rows}):
        out.append(f"COUNT {w}: " + ", ".join(
            f"{k} {n}" for k in kinds for n in [sum(1 for a, x, _ in rows if (a, x) == (w, k))] if n))
    return "\n".join(out), sum(1 for _, x, _ in rows if x == "failed")


def speed_test(day: dt.date, who=()) -> Tuple[str, int]:
    """(text, how many failed). The recordings this machine already did, heard
    again on the Mac's graphics chip (CTranslate2's "mps", experimental) and
    graded from that text: how fast, and does the score move? The saved
    transcripts and grades are only read. One recording is also timed the usual
    way, so both speeds come from the same machine on the same day."""
    import difflib
    from automations.first_round_scorecards import grade
    from automations.shared import pkg
    files = [f for f in find([day], who)[0] if _cache(f["key"]).get("result") and _cache(f["key"]).get("lines")]
    files.sort(key=lambda f: zoom_local._natural(f["name"]))
    if not files:
        return f"Speed test {day}: nothing from that day is graded on this machine", 1
    fw = pkg.ensure("faster_whisper", "faster-whisper")
    chip = fw.WhisperModel(zoom_local.WHISPER_SIZE, device="mps", compute_type="float16")
    rows, failed, usual = [], [], 0.0
    for f in files:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / ("in" + Path(f["name"]).suffix.lower())
                _download(f["id"], src)
                audio = zoom_local._decode(src)
            secs = len(audio) / 16000
            if not usual:
                zoom_local.hear(audio[:16000 * 5])       # loads the usual model off the clock
                t = time.monotonic()
                zoom_local.hear(audio)
                usual = secs / (time.monotonic() - t)
            t = time.monotonic()
            cues = zoom_local.hear(audio, chip)
            took = time.monotonic() - t
            old = _cache(f["key"])
            a, b = (re.findall(r"[a-z0-9']+", " ".join(x).lower())
                    for x in ([t for _, t in old["lines"]], [t for _, _, t in cues]))
            same = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
            rows.append({"f": f, "old": old, "secs": secs, "took": took, "same": same,
                         "heard": {"minutes": old["minutes"], "start": old.get("start"),
                                   "lines": [[zoom_local._stamp(s)[:8], t] for s, _, t in cues]}})
            print(f"  {f['name']}: {secs / 60:.1f} min in {took:.0f} s, same words {same:.0%}", flush=True)
        except Exception as exc:  # noqa: BLE001 -- the others still say something
            failed.append(f["name"])
            print(f"  {f['name']}: FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)

    def regrade(r):
        f = r["f"]
        try:
            new = grade.grade_checked(
                fathom.transcript_text(meeting(f, r["heard"])),
                interviewer_speaker=zoom_local.UNLABELED, owner=f["owner"], known=f["who"],
                who=lambda _: f["who"])
            return tuple(grade.score(x)["score"] if x.get("is_interview", True) else None
                         for x in (r["old"]["result"], new))
        except Exception as exc:  # noqa: BLE001
            failed.append(f["name"] + " (grade)")
            print(f"  {f['name']}: GRADE FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            return None, None

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        marks = list(pool.map(regrade, rows))
    out = [f":test_tube: *Prueba de velocidad – grabaciones del {day.day}/{day.month}* (solo la ves vos)"]
    if rows:
        fast = sum(r["secs"] for r in rows) / sum(r["took"] for r in rows)
        out += [f"• {len(rows)} entrevistas, {sum(r['secs'] for r in rows) / 3600:.1f} horas de audio",
                f"• Pasarlas a texto: {sum(r['took'] for r in rows) / 60:.0f} minutos",
                f"• Por cada minuto escucha {fast:.0f} minutos de audio; como hasta ahora, {usual:.0f}",
                "• Nota de hoy → nota nueva:"]
        out += [f"    {Path(r['f']['name']).stem}: {'–' if a is None else a} → {'–' if b is None else b}"
                f"  (mismo texto {r['same']:.0%})" for r, (a, b) in zip(rows, marks)]
    if failed:
        out.append(f"• Fallaron {len(failed)}: " + ", ".join(failed))
    return "\n".join(out), len(failed)


def slow_test(day: dt.date, who=()) -> Tuple[str, int]:
    """(text, how many failed). The interviews this machine already graded,
    graded again from the SAME transcript in a batch: does the score hold, and
    what does it really cost? The saved grades are only read."""
    from automations.first_round_scorecards import grade
    jobs = []
    for f in find([day], who)[0]:
        old = _cache(f["key"])
        if old.get("result") and old.get("lines"):
            jobs.append((f, old))
    jobs.sort(key=lambda j: zoom_local._natural(j[0]["name"]))
    if not jobs:
        return f"Slow mode test {day}: nothing from that day is graded on this machine", 1
    t0 = time.monotonic()
    sent = grade.batch_send({f["key"]: grade.ask(
        fathom.transcript_text(meeting(f, old)), interviewer_speaker=zoom_local.UNLABELED, **_ask_args(f))
        for f, old in jobs})
    print(f"batch {sent}: {len(jobs)} sent", flush=True)
    got = grade.batch_read(sent, time.time() + 8 * 3600)
    if got is None:
        return f"Slow mode test: batch {sent} still not done after 8 hours", 1
    took = round((time.monotonic() - t0) / 60)
    lines, gaps, failed, tin, tout = [], [], 0, 0, 0
    for f, old in jobs:
        stem = Path(f["name"]).stem
        try:
            msg = got[f["key"]]
            u = msg.usage           # a cached rule costs 1.25x to write, 0.05x to read
            tin += u.input_tokens + 1.25 * (u.cache_creation_input_tokens or 0)                 + 0.05 * (u.cache_read_input_tokens or 0)
            tout += u.output_tokens
            new = grade.answer(msg, **_ask_args(f))
            a, b = (grade.score(r)["score"] if r.get("is_interview", True) else None
                    for r in (old["result"], new))
            gaps += [b - a] if None not in (a, b) else []
            lines.append(f"    {stem}: {'–' if a is None else a} → {'–' if b is None else b}")
        except Exception as exc:  # noqa: BLE001 -- the others still say something
            failed += 1
            lines.append(f"    {stem}: falló ({type(exc).__name__}: {str(exc)[:80]})")
    out = [f":test_tube: *Prueba del modo lento – grabaciones del {day.day}/{day.month}* (solo la ves vos)",
           f"• {len(jobs)} entrevistas, misma IA y mismo texto; tardó {took} minutos",
           "• Nota de hoy → nota en modo lento:"] + lines
    if gaps:
        out.append(f"• Iguales: {gaps.count(0)} de {len(gaps)} · cambio promedio {sum(map(abs, gaps)) / len(gaps):.1f}"
                   f" puntos · el mayor {max(map(abs, gaps))}")
        each = (tin * 2 + tout * 10) / 1e6 / (len(jobs) - failed)     # Opus 5.5 batch, $ per token
        out.append(f"• Costo real: ${each:.3f} por entrevista en modo lento, ${2 * each:.3f} en modo normal")
    print(f"tokens in {tin:.0f} (full-price equivalent) out {tout}")
    return "\n".join(out), failed


# ---- live: Lucy 3 grades at night, Lucy 1 posts ---------------------------------
def night_of(now: dt.datetime) -> Optional[dt.date]:
    """The weekday whose night this is (7 PM to 2:30 AM CT), or None."""
    if now.time() >= NIGHT_FROM:
        day = now.date()
    elif now.time() < NIGHT_UNTIL:
        day = now.date() - dt.timedelta(days=1)
    else:
        return None
    return day if day.weekday() < 5 else None


def night_days(night: dt.date) -> List[dt.date]:
    """The days a night grades: its own and the few before (late uploads),
    weekdays only and never before START (no backlog on the first night)."""
    back = (night - dt.timedelta(days=k) for k in range(LOOKBACK_DAYS + 1))
    return [d for d in back if d.weekday() < 5 and d >= START]


def _pack(night: dt.date, graded: Dict[dt.date, Dict[str, List]]) -> str:
    return json.dumps({"night": night.isoformat(), "days": {
        d.isoformat(): {n: [[dict(m, scheduled_ct=m["scheduled_ct"].isoformat())
                             if isinstance(m.get("scheduled_ct"), dt.datetime) else m, r, why]
                            for m, r, why in rows] for n, rows in by.items()}
        for d, by in graded.items()}})


def _unpack(text: str) -> Dict[dt.date, Dict[str, List]]:
    out: Dict[dt.date, Dict[str, List]] = {}
    for d, by in json.loads(text)["days"].items():
        for name, rows in by.items():
            for m, r, why in rows:
                if m.get("scheduled_ct"):
                    m["scheduled_ct"] = dt.datetime.fromisoformat(m["scheduled_ct"])
                out.setdefault(dt.date.fromisoformat(d), {}).setdefault(name, []).append((m, r, why))
    return out


def _handoff(svc) -> str:
    """The Drive folder the grades travel through. Private to Lucy's Drive, and
    NOT inside the audit folder: board.py reads every folder there as a person."""
    from automations.first_round_scorecards import doc
    return doc._folder(svc, HANDOFF, "root")


def night(now: dt.datetime) -> int:
    """Lucy 3, every 30 min: once a night, grade the new uploads and leave the
    grades in Drive for Lucy 1. Posts nothing. Whatever is left at 2:30 AM, or
    failed, is done the next night (transcripts are kept)."""
    which = night_of(now)
    if not LIVE or which is None or which < START:
        return 0
    state = _cache("_night")
    if state.get("done") == which.isoformat():
        return 0
    sent = set(state.get("sent") or [])
    end = dt.datetime.combine(which + dt.timedelta(days=1), NIGHT_UNTIL, tzinfo=fathom.CT)
    days = night_days(which)
    wait = dt.datetime.combine(which + dt.timedelta(days=1), BATCH_UNTIL, tzinfo=fathom.CT)
    graded, note = build(days, skip=sent, stop_at=end.timestamp(), until=wait.timestamp(),
                         used=state.get("used"))
    graded = {d: by for d, by in graded.items() if d in days}
    print(report(which, {n: rows for by in graded.values() for n, rows in by.items()}, note))
    if graded:
        import io
        from googleapiclient.http import MediaIoBaseUpload
        from automations.first_round_scorecards import drive_auth
        svc = drive_auth.service()
        svc.files().create(body={"name": f"{which.isoformat()}.json", "parents": [_handoff(svc)]},
                           media_body=MediaIoBaseUpload(io.BytesIO(_pack(which, graded).encode("utf-8")),
                                                        mimetype="application/json"),
                           fields="id").execute()
    sent |= {m["recording_id"] for by in graded.values() for rows in by.values() for m, _, _ in rows}
    used = {k: n for k, n in note["used"].items()
            if k[:10] >= (which - dt.timedelta(days=14)).isoformat()}
    _keep("_night", {"done": which.isoformat(), "sent": sorted(sent)[-3000:], "used": used})
    return 1 if note["failed"] else 0


def post_ready(today: dt.date) -> int:
    """Lucy 1, on the scorecards' own tick: grades Lucy 3 left go into each
    day's thread (run.post adds only what its ledger doesn't have and swaps the
    person's PDF for one with the whole day). Nothing is heard or graded here."""
    if not LIVE:
        return 0
    from automations.first_round_scorecards import board, drive_auth, office_post, run
    svc = drive_auth.service()
    files = svc.files().list(q=f"'{_handoff(svc)}' in parents and trashed = false",
                             fields="files(id,name)", orderBy="name desc", pageSize=10).execute()["files"]
    worst = 0
    for f in sorted(files, key=lambda x: x["name"]):
        if f["id"] in run._ledger().get("_uploads_posted", []):
            continue
        graded = _unpack(svc.files().get_media(fileId=f["id"]).execute().decode("utf-8"))
        if today in graded and today.isoformat() not in run._ledger().get("_days_done", []):
            continue                    # tonight's Fathom post opens the thread first
        rc = 0
        for day in sorted(graded):
            print(f"uploaded recordings, {day}: {sum(map(len, graded[day].values()))}")
            rc = run.post(day, graded[day], preview=False) or rc
            board.update(day)
        worst = rc or worst
        if not rc:
            for day in sorted(graded):      # each office's own thread, in the morning
                office_post.queue_uploads(day, graded[day])
            data = run._ledger()
            data["_uploads_posted"] = (data.get("_uploads_posted", []) + [f["id"]])[-60:]
            run._save(data)
    return worst


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.uploaded")
    ap.add_argument("--date", help="YYYY-MM-DD")
    ap.add_argument("--night", action="store_true", help="Lucy 3's scheduled tick (see night)")
    ap.add_argument("--who", action="append", default=[], help="only this interviewer (repeatable)")
    ap.add_argument("--list", action="store_true", help="the files found, nothing transcribed")
    ap.add_argument("--post", action="store_true", help="send the sample to Eve's DM")
    ap.add_argument("--count", action="store_true",
                    help="how many Fathom has too; only prints, never posts (even with --post)")
    ap.add_argument("--slow-test", action="store_true",
                    help="grade again, in a batch, what this machine already graded and compare")
    ap.add_argument("--speed-test", action="store_true",
                    help="re-hear what this machine already graded on the graphics chip and compare")
    a = ap.parse_args(argv)
    if a.night:
        return night(dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT))
    if not a.date:
        ap.error("--date is needed")
    day = dt.date.fromisoformat(a.date)
    if a.list:
        files, closed = find([day], a.who)
        for w, n in sorted(Counter(f["who"] for f in files).items()):
            print(f"{w:<28}{n:>3}  {', '.join(f['name'] for f in files if f['who'] == w)[:120]}")
        print(f"{len(files)} recordings, {sum(int(f['size']) for f in files) / 1e9:.1f} GB; "
              f"links that don't open: {closed or 'none'}")
        return 0
    if a.count:
        text, bad = count(day, a.who)
        print(text)
        return 1 if bad else 0
    if a.speed_test or a.slow_test:
        text, bad = (slow_test if a.slow_test else speed_test)(day, a.who)
        print(text)
        if a.post:
            from automations.first_round_scorecards import run
            from automations.shared import slack_metrics_post as smp
            cl = smp._client()
            cl.chat_postMessage(channel=run._dm_channel(cl), text=text)
        return 1 if bad else 0
    by_day, note = build([day], who=a.who)
    graded = by_day.get(day, {})
    text = report(day, graded, note)
    print(text)
    if not a.post:
        print("DRY-RUN: nothing posted")
        return 0
    from automations.first_round_scorecards import run
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    cl.chat_postMessage(channel=run._dm_channel(cl), text=text)
    rc = run.post(day, graded, preview=True, one_thread=True, write_docs=False) if graded else 0
    return 1 if rc or note["failed"] else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
