"""Lucy wishes the recruiters a happy birthday in #ars-team-random.

Source (Camila, 2026-12-03): her "Solicitudes de PTO" web app has a
Cumpleaños tab where every recruiter types their own name + day + month (no
year). The app saves it in the Google Sheet "PTO" (owner Camila, shared read-only
with alphaletereporting) -> tab "Cumpleaños", columns fullName / month / day.
Found BY HEADER, never by index.

When: the morning pass of recruiter_shoutouts (Lucy 3, 8:15 CT, Mon-Fri) calls
post_today(). Saturday and Sunday birthdays are greeted on the MONDAY after, in the
past tense (Eve 12/3: "El sábado fue el cumple de..."). One post a day, never twice
(flag file + Lucy's own messages in the channel).

Tagging (Eve 12/3): the birthday person is @-tagged. Lucy's token has no
users:read, so names map to Slack ids in slack_ids.json (matched without accents
or case). A name that isn't there goes out as plain text, and Eve gets ONE DM per
new name so the id can be added.

Eve answers that DM in its thread with the id (Eve 12/3: "dale"): the next run
reads the thread, keeps the first U-id Eve typed (bare or as a @mention) in
output/recruiter_birthdays/learned_ids.json -- merged into slack_ids.json at load
-- and replies "Anotado" with the @mention so Eve sees it's the right person.
Read via conversations.replies on the DM (im:history on Lucy Reporting). A read
that fails just waits for the next run.

Run by hand:
    python -m automations.recruiter_birthdays.run --dry-run [--day YYYY-MM-DD]
    python -m automations.recruiter_birthdays.run --upcoming     # next 60 days
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "output" / "recruiter_birthdays"
IDS_FILE = Path(__file__).resolve().parent / "slack_ids.json"
LEARNED_FILE = STATE / "learned_ids.json"     # {name: id} from Eve's thread replies
ASKED_FILE = STATE / "asked.json"             # {norm name: {name, channel, ts}} open DMs
UID_RE = re.compile(r"\b(U[A-Z0-9]{8,12})\b")

SHEET_ID = "1IqKSeg7FZCzLPVwI5t8J0M7ovpyOXphKfNkwFEFdbfo"   # "PTO" (Camila)
TAB_KEY = "cumpleanos"                                        # matched without accents/case
COL_NAME, COL_MONTH, COL_DAY = "fullName", "month", "day"
COL_STAMP = ("editedAt", "createdAt")

CHANNEL = "C0CNRMYQE6A"      # #ars-team-random (same channel as the shoutouts)
TAG = "<!channel>"           # everyone sees it -> nobody misses the birthday (Camila's ask)
EVE = "U088E2KJEV8"
# Every post OPENS with the cake: that is the "already posted today" check.
# Slack can hand the text back as the shortcode, so both forms count.
CAKE = "🎂"
MARK_RE = re.compile(r"🎂|:birthday:")

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

# {n} = the name(s). Rotated by date, so the same line doesn't repeat day after day.
TODAY_ONE = [
    "¡Feliz cumple, {n}! Que tengas un día increíble 🥳",
    "¡Hoy es el día de {n}! Te deseamos lo mejor 🎉",
    "¡Hoy cumple {n}! Feliz cumple, que lo disfrutes un montón 🎈",
    "¡Feliz cumple, {n}! Todo el equipo te manda un abrazo enorme 🤗",
    "¡Que los cumplas feliz, {n}! Que este nuevo año venga con todo ✨",
    "¡Hoy se festeja! Feliz cumpleaños, {n} 🎉 Gracias por todo lo que le das al equipo 💛",
    "¡Feliz cumple, {n}! Que hoy te mimen mucho 🥰",
    "¡Arriba esas manos que hoy cumple {n}! 🙌 ¡Feliz cumple!",
]
TODAY_MANY = [
    "¡Hoy hay cumple doble! Feliz cumple {n} 🥳",
    "¡Hoy es el día de {n}! Les deseamos lo mejor 🎉",
    "¡Doble festejo hoy! Feliz cumple {n} 🎈 Que lo disfruten un montón",
    "¡Feliz cumple {n}! Todo el equipo les manda un abrazo enorme 🤗",
]
PAST_ONE = [
    "El {d} fue el cumple de {n}, ¡que hayas tenido un día maravilloso! 🎉",
    "¡Feliz cumple atrasado, {n}! ({d}) Esperamos que lo hayas pasado increíble 🥳",
    "El {d} cumplió {n} 🎈 ¡Feliz cumple! Que este nuevo año venga con todo",
    "Este finde ({d}) cumplió {n}, ¡felicidades! Todo el equipo te manda un abrazo 🤗",
]
PAST_MANY = [
    "Este finde hubo cumples: {n}. ¡Que hayan tenido un día maravilloso! 🎉",
    "¡Feliz cumple atrasado a {n}! Esperamos que lo hayan pasado increíble 🥳",
]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def nice_name(s: str) -> str:
    """'Francesca Oderda subrini' -> 'Francesca Oderda Subrini' (each word capped)."""
    return " ".join(w[:1].upper() + w[1:] for w in re.split(r"\s+", (s or "").strip()) if w)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_ids() -> dict:
    """slack_ids.json (repo) + ids Eve answered in the DM thread (this machine).
    The repo file wins if both have the name."""
    raw = dict(_read_json(LEARNED_FILE, {}))
    raw.update(_read_json(IDS_FILE, {}))
    return {_norm(k): v for k, v in raw.items() if not k.startswith("_")}


def id_in_reply(text: str) -> str:
    """'U0CEMF57Z0U' / '<@U0CEMF57Z0U>' / 'es U0CEMF57Z0U' -> the id; else ''."""
    m = UID_RE.search(text or "")
    return m.group(1) if m else ""


# ------------------------------------------------------------------ reading
def parse(values: list) -> list:
    """Rows of the Cumpleaños tab -> [{name, month, day}]. Bad rows are skipped;
    the same person typed twice keeps the LAST edit."""
    if not values:
        return []
    head = [h.strip() for h in values[0]]
    if COL_NAME not in head or COL_MONTH not in head or COL_DAY not in head:
        raise RuntimeError(f"Cumpleaños tab: expected {COL_NAME}/{COL_MONTH}/{COL_DAY} in row 1, got {head}")
    ix = {h: i for i, h in enumerate(head)}
    g = lambda r, k: (r[ix[k]].strip() if k in ix and len(r) > ix[k] else "")
    best = {}
    for r in values[1:]:
        name = nice_name(g(r, COL_NAME))
        try:
            m, d = int(g(r, COL_MONTH)), int(g(r, COL_DAY))
            dt.date(2024, m, d)                     # 2024 = leap year: 29/2 is valid
        except ValueError:
            continue
        if not name:
            continue
        stamp = max(g(r, c) for c in COL_STAMP)
        k = _norm(name)
        if k not in best or stamp >= best[k]["stamp"]:
            best[k] = {"name": name, "month": m, "day": d, "stamp": stamp}
    return [{"name": v["name"], "month": v["month"], "day": v["day"]} for v in best.values()]


def read_birthdays() -> list:
    from automations.recruiting_report import fill
    sh = fill.open_by_key(SHEET_ID)
    ws = next((w for w in sh.worksheets() if _norm(w.title) == TAB_KEY), None)
    if ws is None:
        raise RuntimeError(f"no 'Cumpleaños' tab in the PTO sheet {SHEET_ID}")
    return parse(ws.get_all_values())


# ------------------------------------------------------------------ who / what
def falls_on(b: dict, D: dt.date) -> bool:
    if (b["month"], b["day"]) == (D.month, D.day):
        return True
    # 29/2 in a non-leap year -> greet on 28/2
    leap = D.year % 4 == 0 and (D.year % 100 != 0 or D.year % 400 == 0)
    return (b["month"], b["day"]) == (2, 29) and not leap and (D.month, D.day) == (2, 28)


def due(bdays: list, D: dt.date):
    """(today, weekend) for the post on day D. weekend = [(name, date)] of the
    Saturday/Sunday just gone, only on Mondays."""
    today = sorted(b["name"] for b in bdays if falls_on(b, D))
    weekend = []
    if D.weekday() == 0:
        for k in (2, 1):                            # Saturday first, then Sunday
            W = D - dt.timedelta(days=k)
            weekend += [(b["name"], W) for b in sorted(bdays, key=lambda x: x["name"]) if falls_on(b, W)]
    return today, weekend


def _join(names: list) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " y " + names[-1]


def mention(name: str, ids: dict) -> str:
    uid = ids.get(_norm(name))
    return f"<@{uid}>" if uid else name


def message(today: list, weekend: list, D: dt.date, ids: dict | None = None) -> str:
    if not today and not weekend:
        return ""
    ids = ids or {}
    salt = D.toordinal()
    lines = []
    if today:
        pool = TODAY_ONE if len(today) == 1 else TODAY_MANY
        lines.append(pool[salt % len(pool)].format(n=_join([mention(n, ids) for n in today])))
    if weekend:
        if len(weekend) == 1:
            n, W = weekend[0]
            line = PAST_ONE[salt % len(PAST_ONE)].format(n=mention(n, ids), d=DIAS[W.weekday()])
        else:
            line = PAST_MANY[salt % len(PAST_MANY)].format(
                n=_join([f"{mention(n, ids)} ({DIAS[W.weekday()]})" for n, W in weekend]))
        lines.append(line)
    return f"{CAKE} {TAG} " + "\n".join(lines)


# ------------------------------------------------------------------ posting
def _already_posted(cl, channel: str, D: dt.date) -> bool:
    start = dt.datetime.combine(D, dt.time(0)).timestamp()
    try:
        hist = cl.conversations_history(channel=channel, oldest=str(start), limit=200)
    except Exception as exc:  # noqa: BLE001 -- can't read: the flag file still guards
        print(f"  (could not read channel history: {exc})")
        return False
    me = cl.auth_test()["user_id"]
    return any(m.get("user") == me and MARK_RE.search(m.get("text", "")) for m in hist.get("messages", []))


def _flag_unmapped(cl, names: list, ids: dict) -> None:
    """One DM to Eve per name that has no Slack id yet (one DM = one name, so
    her reply in its thread can only mean that person)."""
    seen_f = STATE / "unmapped-notified.json"
    seen = set(_read_json(seen_f, []))
    asked = _read_json(ASKED_FILE, {})
    for n in names:
        k = _norm(n)
        if k in ids or k in seen:
            continue
        try:
            r = cl.chat_postMessage(channel=EVE, text=(
                f"🎂 Cumples de recruiters: no tengo el Slack de {n}. La saludo sin "
                "etiquetar hasta tener su ID. Respondeme en este hilo con su ID de "
                "Slack (ej. U0ABC12345) y lo anoto solo."))
        except Exception as exc:  # noqa: BLE001
            print(f"  (could not DM Eve about {n}: {exc})")
            continue
        seen.add(k)
        asked[k] = {"name": n, "channel": r["channel"], "ts": r["ts"]}
        _write_json(seen_f, sorted(seen))
        _write_json(ASKED_FILE, asked)


def learn_from_replies(cl) -> dict:
    """Open DMs whose thread has Eve's reply with an id -> learned_ids.json.
    Returns {name: id} learned on this pass."""
    asked = _read_json(ASKED_FILE, {})
    if not asked:
        return {}
    learned = _read_json(LEARNED_FILE, {})
    got = {}
    for k, a in list(asked.items()):
        try:
            msgs = cl.conversations_replies(channel=a["channel"], ts=a["ts"], limit=50).get("messages", [])
        except Exception as exc:  # noqa: BLE001 -- try again next run
            print(f"  (could not read the DM thread for {a['name']}: {exc})")
            continue
        uid = next((id_in_reply(m.get("text", "")) for m in msgs[1:]
                    if m.get("user") == EVE and id_in_reply(m.get("text", ""))), "")
        if not uid:
            continue
        learned[a["name"]] = uid
        got[a["name"]] = uid
        del asked[k]
        _write_json(LEARNED_FILE, learned)
        _write_json(ASKED_FILE, asked)
        try:
            cl.chat_postMessage(channel=a["channel"], thread_ts=a["ts"],
                                text=f"✅ Anotado: {a['name']} → <@{uid}>. Desde ahora la etiqueto.")
        except Exception as exc:  # noqa: BLE001
            print(f"  (could not confirm {a['name']} in the thread: {exc})")
    if got:
        print(f"birthdays: learned Slack ids from Eve's replies: {got}")
    return got


def post_today(D: dt.date, channel: str = CHANNEL, dry_run: bool = False, force: bool = False) -> str:
    flag = STATE / f"sent-{D.isoformat()}"
    if flag.exists() and not force and not dry_run:
        print(f"birthdays: already posted {D}")
        return ""
    cl = None
    if not dry_run:
        from automations.shared.slack_metrics_post import _client
        cl = _client()
        learn_from_replies(cl)
    bdays, ids = read_birthdays(), load_ids()
    unmapped = [b["name"] for b in bdays if _norm(b["name"]) not in ids]
    if unmapped:
        print(f"birthdays: no Slack id for {unmapped}")
    today, weekend = due(bdays, D)
    text = message(today, weekend, D, ids)
    if dry_run:
        print(f"[dry-run] would post to {channel}:\n{text}" if text else f"birthdays: nobody on {D}")
        return text
    if unmapped:
        _flag_unmapped(cl, unmapped, ids)
    if not text:
        print(f"birthdays: nobody on {D}")
        return ""
    if not force and _already_posted(cl, channel, D):
        print(f"birthdays: already in {channel} today — skipping")
    else:
        cl.chat_postMessage(channel=channel, text=text)
        print(f"birthdays: posted to {channel}: {today + [n for n, _ in weekend]}")
    STATE.mkdir(parents=True, exist_ok=True)
    flag.write_text(D.isoformat(), encoding="utf-8")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="YYYY-MM-DD (default today)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--channel", default=CHANNEL)
    ap.add_argument("--upcoming", action="store_true", help="list the next 60 days and exit")
    a = ap.parse_args(argv)
    D = dt.date.fromisoformat(a.day) if a.day else dt.date.today()
    if a.upcoming:
        bdays, ids = read_birthdays(), load_ids()
        print(f"{len(bdays)} birthdays loaded")
        for k in range(60):
            W = D + dt.timedelta(days=k)
            for b in bdays:
                if falls_on(b, W):
                    print(f"  {W:%a %m/%d}  {b['name']}  {ids.get(_norm(b['name']), '(NO Slack id)')}")
        return
    post_today(D, a.channel, dry_run=a.dry_run, force=a.force)


if __name__ == "__main__":
    main()
