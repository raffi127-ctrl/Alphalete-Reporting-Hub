"""1st Round Recordings - Uploads: who interviewed today and didn't upload.

Ask (Camila, 2026-12-07): Lucy tags whoever didn't upload their recordings
that day. #ars-recruiting-numbers only has Camila + Perla, so this goes to
#ars-team-announcements, where every interviewer is (Camila 12/7).

    interviewed = names on today's rows of the ARS Interview Tracker
                  ('Date 1st Rd' + '1st Round Interviewer')
    must upload = Camila's list, tab 'Entrevistadores' of ARS Recordings, Activo = Sí
    uploaded    = a row today in tab 'Recordings' of ARS Recordings (the
                  upload web writes one row per upload: Fecha, Entrevistador/a)
    tagged      = interviewed AND must upload AND NOT uploaded

Deadline 4:45 PM CT (Camila 12/7): the 1st Round Scorecards tick (every 30
min) runs this on its first tick after 4:45 on a weekday, once a day. A day
nobody interviewed posts nothing. One thread per DAY (Eve 12/7): the post
that opens it tags Camila + Perla, the reply inside tags the interviewers.

    python -m automations.first_round_scorecards.uploads                 # dry-run, today
    python -m automations.first_round_scorecards.uploads --date 2026-12-04
    python -m automations.first_round_scorecards.uploads --preview-to-eve --post --to D087ZGE2B0F
    python -m automations.first_round_scorecards.uploads --post          # the channel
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

LIVE = True                         # the scheduled tick posts only when True (Eve's OK)
CHANNEL_ID = "C0CL2S54PH9"          # #ars-team-announcements (Camila 12/7)
CHECK_AT = dt.time(16, 45)          # deadline, Central (Camila 12/7)
WEEKDAYS = (0, 1, 2, 3, 4)
UPLOADS_SHEET = "1rIRfzijFs6PRTmQlpsslaMlNktVcuURPUGB1Utws6JM"   # "ARS Recordings" (camila@alphaletemarketing.com)
UPLOADS_TAB = "Recordings"          # Fecha | Entrevistador/a | Link | Subido
ROSTER_TAB = "Entrevistadores"      # Nombre | Activo
TRACKER_SHEET = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"   # ARS Interview Tracker - data
TRACKER_RANGE = "Interviews!C:D"    # Date 1st Rd | 1st Round Interviewer
STATE = Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "uploads.json"

# Tracker spelling -> Camila's list, where the name match below can't tell.
ALIASES = {"Nicole Garcia": "Nicole Paz"}       # Slack: Nicole Paz Garcia

# Interview but never upload (Camila 2026-12-07): not tagged, not reported.
NO_UPLOAD = {"Camila Paredes"}

# Camila's list -> Slack ID (Eve 2026-12-07, off #ars-team-announcements'
# members; first-name-only Slack profiles confirmed by their email).
# Not here = not found in Slack: shown in bold, no tag.
SLACK_IDS: Dict[str, str] = {
    "Agustina Gomez": "U09ML69603W",
    "Aldana Canosa": "U0C6YU99Q91",
    "Alejandra Vesga": "U09BP66A7UY",
    "Amy Bustillo": "U0B4PTE5S4D",
    "Angela Soriano": "U0B1N5DDNHK",
    "Belen Chiara Vazquez": "U0CE2CX4DP1",
    "Camila Geraci": "U09B9F26QD9",
    "Camilo Ovalle": "U08LYN1T9MW",
    "Candela Bloin": "U0B3MTH1EUR",
    "Carmen Molina": "U0B6BPSFKEY",
    "Carolina Plos": "U0C750L7VRQ",
    "Daniela Colorado": "U0BCGPNUT29",
    "Emilia Serrano": "U0AJ0A78X0Q",
    "Estefanny Zuares": "U0B1ZTTFW4A",
    "Evangelina Roca": "U0AQ4JE48TE",
    "Florencia Manzanelli": "U0C6ZS72QNR",
    "Francesca Oderda Subrini": "U0B685XDUUA",
    "Gabriela Salazar": "U0B3L2UHBM0",
    "Gabriela Muñoz Toro": "U0C36L2GXJB",
    "Gonzalo Serrano": "U0C11ASUY3V",      # Slack: Gonzalo Neri Serrano
    "Jess Seinfeld": "U0BF94X32PR",
    "Isabella Upegui": "U0BNDN2C3L5",
    "Leny Menjivar": "U0C5F3V2A1J",
    "Lucia Dominguez": "U0B2KRFJ0N4",
    "Luciana Garcia": "U0CE2CY1YH5",
    "Ludmila Alvarellos": "U095YHVB9RR",
    "Ludmila Abril": "U0CEKLXJ397",
    "Mafer Doblado": "U0B1JDZ95CP",
    "Miroslava Santos": "U09H3BZSH25",
    "Mavi Ferrero": "U0C78RZ5M8U",
    "Mariana Echeverry": "U0BJBRGFGA3",
    "Naiara Ruiz Diaz": "U0AH40AENBY",
    "Nicole Paz": "U0BSDRJHFC3",
    "Priscilla Feversani": "U0APXJAJQA1",
    "Rafaela Ali": "U0CCNG8MR60",
    "Romina Viadana": "U0AKLUAFWTY",
    "Sara Montenegro": "U0C3RLXD5B6",
    "Sharon Moran": "U0ANXG18Y7K",
    "Sofia Schilder": "U0B1ZUSQPRQ",
    "Sofia Rodriguez": "U0CEMF57Z0U",
    "Valentina Rusconi": "U07RSHACLHE",
    "Victoria Bustillo": "U08RS2JKQKA",
    "Victoria Green": "U0CFC5J71RN",
    "Violeta Bracamonte Lucca": "U0CEFR2E0PQ",
}


# ---- names ------------------------------------------------------------------
def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def _close(a: str, b: str) -> bool:
    """Same surname, spelling slips allowed ('Vazques' ~ 'Vazquez'), or an
    initial ('G' ~ 'Geraci')."""
    if len(a) == 1 or len(b) == 1:
        return a[0] == b[0]
    return a[:4] == b[:4]


def match(name: str, roster: Iterable[str]) -> Optional[str]:
    """The tracker's spelling -> the name on Camila's list (None = not on it).
    Same first name and a close surname (or no surname, if that first name is
    unique); else a unique close surname ('Francesa Oderda' -> Francesca)."""
    roster = list(roster)
    name = ALIASES.get(name.strip(), name)
    f = _fold(name)
    for r in roster:
        if _fold(r) == f:
            return r
    toks = f.split()
    if not toks:
        return None
    first, rest = toks[0], toks[1:]
    same = [r for r in roster if _fold(r).split()[0] == first]
    if not rest:
        return same[0] if len(same) == 1 else None
    hit = [r for r in same if any(_close(t, u) for t in rest for u in _fold(r).split()[1:])]
    if len(hit) == 1:
        return hit[0]
    if same:
        return None                 # 'Camila Paredes' is not 'Camila Geraci'
    # a first-name slip ('Francesa') still needs the first name close:
    # 'Gonzalo Serrano' is not 'Emilia Serrano'
    hit = [r for r in roster if len(first) >= 4 and _close(first, _fold(r).split()[0])
           and any(len(t) >= 4 and _close(t, u) for t in rest for u in _fold(r).split()[1:])]
    return hit[0] if len(hit) == 1 else None


# ---- the check (pure) --------------------------------------------------------
def check(day: dt.date, tracker: List[List[str]], roster: List[List[str]],
          uploads: List[List[str]]) -> Dict[str, List[str]]:
    """{'missing': [...], 'uploaded': [...], 'not_listed': [...]} for the day.
    tracker rows [date, interviewer], roster rows [name, activo],
    uploads rows [fecha, name, ...] (headers already dropped)."""
    iso = day.isoformat()
    active = [r[0].strip() for r in roster
              if r and r[0].strip() and (len(r) < 2 or _fold(r[1]) in ("si", "yes", ""))]
    interviewed, not_listed = [], []
    for row in tracker:
        if len(row) < 2 or row[0].strip() != iso or not row[1].strip():
            continue
        if match(row[1], NO_UPLOAD):
            continue
        m = match(row[1], active)
        if m:
            if m not in interviewed:
                interviewed.append(m)
        elif row[1].strip() not in not_listed:
            not_listed.append(row[1].strip())
    up = {match(r[1], active) or r[1].strip() for r in uploads
          if len(r) > 1 and r[0].strip()[:10] == iso}
    return {"missing": sorted((n for n in interviewed if n not in up), key=_fold),
            "uploaded": sorted((n for n in interviewed if n in up), key=_fold),
            "not_listed": sorted(not_listed, key=_fold)}


def _who(name: str, tag: bool) -> str:
    uid = SLACK_IDS.get(name)
    return f"<@{uid}>" if (uid and tag) else f"*{name}*"


def day_text(day: dt.date, res: Dict[str, List[str]], *, tag: bool = True) -> str:
    """The day's reply. tag=False writes names instead of @tags (previews)."""
    total = len(res["missing"]) + len(res["uploaded"])
    out = [f":calendar: *{day:%A} {day.month}/{day.day}* – recordings due by 4:45 PM CT"]
    if res["missing"]:
        out += ["", ":red_circle: *Interviewed today, recordings not uploaded*",
                " ".join(_who(n, tag) for n in res["missing"]),
                "", f"_{len(res['uploaded'])} of {total} uploaded – please upload yours to the recordings web today_"]
    else:
        out += ["", f":white_check_mark: Everyone who interviewed today uploaded ({total} of {total})"]
    return "\n".join(out)


def day_title(day: dt.date) -> str:
    return f":movie_camera: *1st Round Recordings – Uploads – {day:%A} {day.month}/{day.day}*"


# Camila + Perla, tagged on the post that opens each day's thread (Eve 12/7);
# the interviewers are tagged inside, on the reply.
TAG_ON_OPEN = ("U07FWSYP3NV", "U07R68ZGHT6")


def opening_text(day: dt.date, *, tag: bool = True) -> str:
    tags = "\n" + " ".join(f"<@{u}>" for u in TAG_ON_OPEN) if tag else ""
    return (day_title(day) + tags
            + "\nEvery weekday at 4:45 PM CT Lucy checks the recordings web. "
            "Whoever interviewed that day and hasn't uploaded gets tagged here.")


# ---- reading ----------------------------------------------------------------
def _values(sheet: str, rng: str) -> List[List[str]]:
    from googleapiclient.discovery import build
    from automations.first_round_scorecards import drive_auth
    sh = build("sheets", "v4", credentials=drive_auth.load_credentials(), cache_discovery=False)
    return sh.spreadsheets().values().get(spreadsheetId=sheet, range=rng).execute().get("values", [])


def gather(day: dt.date) -> Dict[str, List[str]]:
    tracker = _values(TRACKER_SHEET, TRACKER_RANGE)[1:]
    roster = _values(UPLOADS_SHEET, f"'{ROSTER_TAB}'!A:B")[1:]
    uploads = _values(UPLOADS_SHEET, f"'{UPLOADS_TAB}'!A:B")[1:]
    return check(day, tracker, roster, uploads)


# ---- posting ----------------------------------------------------------------
def _state() -> Dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: Dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def due(now: dt.datetime) -> bool:
    """The tick's gate: a weekday, past 4:45 PM CT, today not done yet."""
    return (now.weekday() in WEEKDAYS and now.time() >= CHECK_AT
            and now.date().isoformat() not in _state().get("days", []))


def _day_thread(cl, day: dt.date) -> str:
    """The day's own thread, opened once (a retry after a failed reply reuses it)."""
    key = day.isoformat()
    st = _state()
    threads = st.setdefault("threads", {})
    if key not in threads:
        threads[key] = cl.chat_postMessage(channel=CHANNEL_ID, text=opening_text(day),
                                           unfurl_links=False)["ts"]
        for k in sorted(threads)[:-60]:
            del threads[k]
        _save(st)
    return threads[key]


def _mark(day: dt.date) -> None:
    st = _state()
    st["days"] = (st.get("days", []) + [day.isoformat()])[-120:]
    _save(st)


def run(day: dt.date, *, post: bool, preview: bool = False, to: str = "") -> int:
    res = gather(day)
    print(f"{day}: interviewed+listed {len(res['missing']) + len(res['uploaded'])}, "
          f"uploaded {len(res['uploaded'])}, missing {len(res['missing'])}")
    if res["not_listed"]:
        print("interviewed but NOT on Camila's list (not tagged): " + ", ".join(res["not_listed"]))
    no_id = [n for n in res["missing"] if n not in SLACK_IDS]
    if no_id:
        print("no Slack ID (shown as a name): " + ", ".join(no_id))
    if not res["missing"] and not res["uploaded"]:
        print("nobody on the list interviewed this day - nothing to post")
        if post and not preview:
            _mark(day)
        return 0
    print(opening_text(day, tag=not preview) + "\n\n" + day_text(day, res, tag=not preview))
    if not post:
        print("\nDRY-RUN: nothing posted")
        return 0
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    if preview:
        from automations.first_round_scorecards import run as r
        ch = to or r._dm_channel(cl)
        parent = cl.chat_postMessage(channel=ch, text=opening_text(day, tag=False))["ts"]
        cl.chat_postMessage(channel=ch, thread_ts=parent, text=day_text(day, res, tag=False))
        print("posted to Eve (preview: names, no tags, no state)")
        return 0
    if day.isoformat() in _state().get("days", []):
        print(f"{day} already posted - nothing to do")
        return 0
    thread = _day_thread(cl, day)
    cl.chat_postMessage(channel=CHANNEL_ID, thread_ts=thread, text=day_text(day, res))
    _mark(day)
    print("posted to #ars-team-announcements")
    return 0


TITLE_START = ":movie_camera: *1st Round Recordings – Uploads – "


def retitle(day: dt.date, *, post: bool, ts: str = "") -> int:
    """Re-write the post that opened a day's thread with today's title (one
    thread per day, Eve 12/7; the 12/7 one went out titled 'WE 12.13'). Finds
    it among the day's posts in the channel unless --ts is given."""
    from automations.first_round_scorecards import fathom
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    if not ts:
        start = dt.datetime.combine(day, dt.time(0), tzinfo=fathom.CT).timestamp()
        msgs = cl.conversations_history(channel=CHANNEL_ID, oldest=str(start),
                                        latest=str(start + 86400), limit=200)["messages"]
        hits = [m["ts"] for m in msgs if (m.get("text") or "").startswith(TITLE_START)]
        if len(hits) != 1:
            print(f"{day}: {len(hits)} opening posts found - pass --ts")
            return 1
        ts = hits[0]
    text = opening_text(day)
    print(f"{day} ts {ts} ->\n{text}")
    if not post:
        print("\nDRY-RUN: nothing edited")
        return 0
    cl.chat_update(channel=CHANNEL_ID, ts=ts, text=text)
    st = _state()
    st.setdefault("threads", {})[day.isoformat()] = ts
    _save(st)
    print("edited")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="first_round_scorecards.uploads")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--post", action="store_true", help="actually post (default: dry-run)")
    ap.add_argument("--preview-to-eve", action="store_true",
                    help="post in Eve's DM, names instead of tags")
    ap.add_argument("--to", default="", help="with --preview-to-eve: this channel id instead")
    ap.add_argument("--retitle", action="store_true",
                    help="re-write the day's opening post with the day's title")
    ap.add_argument("--ts", default="", help="with --retitle: that post's ts")
    args = ap.parse_args(argv)
    from automations.first_round_scorecards import fathom
    now = dt.datetime.now(dt.timezone.utc).astimezone(fathom.CT)
    day = dt.date.fromisoformat(args.date) if args.date else now.date()
    if args.retitle:
        return retitle(day, post=args.post, ts=args.ts)
    return run(day, post=args.post, preview=args.preview_to_eve, to=args.to)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
