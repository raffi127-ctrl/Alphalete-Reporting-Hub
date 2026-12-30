"""Lucy shoutouts for the 1st-round recruiters (Camila + Eve, 2026-12-02).

ONLY things the recruiter controls (Camila 12/2: call-center numbers are out).
Every number comes from the ARS REPORT workbooks before 11/30 and from
Camila's ARS web from 11/30 on (12/8 the team went 100% web, see
automations/shared/ars_web_rows.py). One row per candidate; we read four
columns by HEADER label: Date 1st Rd, 1st Round Interviewer, Full Name, Qualify,
Star Rating.

Qualified retention (QR) = Qualify / (Qualify + Disqualify + Declined), exactly
the formula of the sheet's own QUALIFIED RETENTION box. GREEN = the sheet's own
colour rule on the QR column (read 12/2): green 60%-79.9%, grey 55-59.9%, red
<=54.9%, >=80% uncoloured -- but Camila 12/2: 80%+ COUNTS AS GREEN, so green = 60%+.
NOT the 50% in cell Q1 (that is a different goal). A recruiter's rows are summed across every
office tab they interview for.

Shoutouts (for the day D, default = last weekday before today):
  1. Top 3 QR of the day                    (Camila)
  2. Everyone else who hit green that day   (Camila)
  3. 5-star candidate interviewed           (Camila; picture of the candidate: TODO)
  4. Green streak: N workdays in a row green (Eve 12/2)
  5. Personal best week (sent on the week's last workday)   (Eve 12/2)
  6. Sheet up to date: every row of D has Qualify + Stars   (Eve 12/2)
  7. General reminder to record every interview             (Eve 12/2)

  python -m automations.recruiter_shoutouts.run --dry-run
  python -m automations.recruiter_shoutouts.run --day 2026-12-01 --dry-run
  python -m automations.recruiter_shoutouts.run --send-sample   # group DM Perla+Camila+Eve
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from automations.first_to_second_below_mark.ars_reports import ARS_WORKBOOKS
from automations.icd_sales_board.ars import star

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "output" / "recruiter_shoutouts" / "ars_rows.json"

COLS = {"date": "Date 1st Rd", "who": "1st Round Interviewer",
        "name": "Full Name", "qualify": "Qualify", "star": "Star Rating",
        # SHOWED UP RETENTION (the Top 3, Perla/Camila 12/2) = the sheet's own
        # '2ND RD SHOWED RETENTION' box: per 1st-round interviewer, per Date
        # 2nd Rd, Showed / Booked. Green there = 50%.
        "booked": "Booked to 2nd Rd", "date2": "Date 2nd Rd",
        "showed": "Showed Up to 2nd Round"}
GOAL_DEFAULT = 0.5
MIN_GRADED = 5          # a day needs >= 5 graded interviews to rank / count green
GREEN_LO, GREEN_HI = 0.60, 9.99   # green = 60%+ (Camila 12/2: 80%+ counts as green too)
MIN_BOOKED = 3          # 2nd rounds booked that day to enter the Top 3
MIN_WEEK = 10           # a week needs >= 10 graded interviews for a personal best
RECORD_LOOKBACK = 8     # weeks compared for the personal best
STREAK_EVERY = 5       # announce a streak at 5, 10, 15... days (not every day)

# Sample goes to this group DM (Eve 12/2). resources/owner-slack-ids.md
PERLA, CAMILA, EVE = "U07R68ZGHT6", "U07FWSYP3NV", "U088E2KJEV8"
SAMPLE_USERS = [PERLA, CAMILA, EVE]
# Live channel (Eve 12/2, from Camila): #ars-team-random. NOT posting there yet:
# needs the times + Eve's go-live OK, and must post as Lucy from the mini.
CHANNEL = "C0CNRMYQE6A"


# ------------------------------------------------------------------ reading
def _parse_date(s: str):
    s = (s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def pull_rows(logfn=print) -> dict:
    """Every candidate row of every office tab, plus the goal cell."""
    from automations.recruiting_report import fill
    rows, goal = [], None
    for title, key in ARS_WORKBOOKS.items():
        sh = fill.open_by_key(key)
        ranges, tabs = [], []
        for ws in sh.worksheets():
            if "TEMPLATE" in ws.title.upper():
                continue
            tabs.append(ws.title)
            ranges.append(f"'{ws.title}'!A1:Q")
        if not ranges:
            continue
        got = sh.values_batch_get(ranges)["valueRanges"]
        n0 = len(rows)
        for tab, vr in zip(tabs, got):
            vals = vr.get("values", [])
            if not vals:
                continue
            head = [h.strip() for h in vals[0]]
            idx = {k: head.index(lbl) for k, lbl in COLS.items() if lbl in head}
            if "date" not in idx or "who" not in idx or "qualify" not in idx:
                continue                      # not an office tab (Ad Groups...)
            if goal is None and len(head) > 16 and head[16].endswith("%"):
                try:
                    goal = float(head[16].rstrip("%")) / 100
                except ValueError:
                    pass
            for r in vals[1:]:
                g = lambda k: (r[idx[k]].strip() if k in idx and len(r) > idx[k] else "")
                if not g("date") or not g("who"):
                    continue
                rows.append({"office": tab, "date": g("date"), "who": g("who"),
                             "name": g("name"), "qualify": g("qualify"),
                             "star": g("star"), "booked": g("booked"),
                             "date2": g("date2"), "showed": g("showed")})
        logfn(f"  {title}: {len(rows) - n0} rows")
    rows = merge_web(rows, logfn)
    data = {"pulled": dt.datetime.now().isoformat(timespec="seconds"),
            "goal": goal or GOAL_DEFAULT, "rows": rows}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def merge_web(ars_rows: list, logfn=print, web: list = None) -> list:
    """12/8 the team stopped typing the ARS books ("switch 100% to the web",
    Camila). History before ars_web_rows.CUTOFF stays from ARS; from CUTOFF on
    every row comes from the web, the interviewer renamed to the ARS spelling
    so streaks and records carry over. See automations/shared/ars_web_rows.py."""
    from automations.shared import ars_web_rows as W
    web = W.read_web() if web is None else web
    names = W.learn_names(ars_rows, web)
    out = W.split(ars_rows, "date", before=True)
    n_web = 0
    for r in W.split(web, W.DATE, before=False):
        who = r.get(W.WHO, "")
        if not who:
            continue
        who = names.get(W.norm(who), who)
        out.append({"office": r.get("office", ""), "date": r[W.DATE], "who": who,
                    "name": r.get(COLS["name"], ""), "qualify": r.get(COLS["qualify"], ""),
                    "star": r.get(COLS["star"], ""), "booked": r.get(COLS["booked"], ""),
                    "date2": r.get(COLS["date2"], ""), "showed": r.get(COLS["showed"], "")})
        n_web += 1
    logfn(f"  web (from {W.CUTOFF:%m/%d}): {n_web} rows, {len(names)} names matched to ARS")
    return out


# ------------------------------------------------------------------ numbers
def _key(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def _outcome(q: str):
    q = q.strip().lower()
    if q == "qualify":
        return "Q"
    if q.startswith("disqualify - declined") or q == "declined":
        return "De"
    if q.startswith("disqualify"):
        return "Di"
    return None                                 # blank = not graded yet


class Day:
    def __init__(self):
        self.Q = self.Di = self.De = 0
        self.rows = 0
        self.missing = 0                         # rows without Qualify, or qualified without stars
        self.five = []                           # candidate names rated 5
        self.B = self.S = 0                      # 2nd rounds booked / showed ON this day (Date 2nd Rd)
        self.R = 0                               # booked ones with a result typed (Showed / No Show / ...)

    @property
    def graded(self):
        return self.Q + self.Di + self.De

    @property
    def qr(self):
        return self.Q / self.graded if self.graded else 0.0

    @property
    def sr(self):
        return self.S / self.B if self.B else 0.0


def recruiters_only(people: dict) -> dict:
    """people minus the rows the office owner interviewed: no "Owner" in the
    5 PM rankings (Eve 12/21, it showed in Best week on 12/18)."""
    return {k: v for k, v in people.items() if k not in NOT_RECRUITERS}


def by_person_day(rows):
    """{person key: {date: Day}} and {person key: display name}."""
    out = collections.defaultdict(lambda: collections.defaultdict(Day))
    names = {}
    for r in rows:
        d = _parse_date(r["date"])
        if not d:
            continue
        k = _key(r["who"])
        names.setdefault(k, r["who"].strip())
        day = out[k][d]
        day.rows += 1
        o = _outcome(r["qualify"])
        if o:
            setattr(day, o, getattr(day, o) + 1)
        st = star(r["star"])
        # Complete = Qualify on every row + stars on every QUALIFIED row. Stars
        # only go to qualified candidates (since 11/16: 5,059 of 5,248
        # qualified rated vs 88 of 3,548 disqualified) -- Eve 12/2.
        if not o or (o == "Q" and st is None):
            day.missing += 1
        if st == 5 and r["name"].strip():
            day.five.append(r["name"])
        # 2nd round on its OWN date, same formula as the sheet's box:
        # B = 'Booked' in Booked to 2nd Rd, S = 'Showed' in Showed Up.
        d2 = _parse_date(r.get("date2", ""))
        if d2 and r.get("booked", "").strip().lower() == "booked":
            day2 = out[k][d2]
            day2.B += 1
            if r.get("showed", "").strip():
                day2.R += 1
            if r.get("showed", "").strip().lower() == "showed":
                day2.S += 1
    return out, names


def _short(full: str) -> str:
    p = full.split()
    return f"{p[0]} {p[-1][0]}." if len(p) > 1 else (full or "a candidate")


def _week_start(d):
    return d - dt.timedelta(days=d.weekday())


def week_qr(days: dict, monday):
    q = g = 0
    for i in range(6):
        x = days.get(monday + dt.timedelta(days=i))
        if x:
            q += x.Q
            g += x.graded
    return (q / g if g else 0.0), g


def is_green(x) -> bool:
    return x.graded >= MIN_GRADED and GREEN_LO <= x.qr < GREEN_HI


# BONUS (Megan 12/3: "announce when people are close to making bonuses or
# achieved a bonus"). Tiers from Perla + Camila, 12/3 group DM: a recruiter's
# WEEKLY 2nd round showed retention earns a bonus at 65% / 75% / 85%. That is
# the sheet's own 2ND RD SHOWED RETENTION box: Showed / Booked by Date 2nd Rd,
# Mon-Sat, under the 1st-round interviewer (every office summed, like the rest
# of this file). Lucy names the LEVEL, never a dollar amount.
# Camila's bonus tracker (claude.ai artifact, read 12/3): levels are INCLUSIVE
# (65.0% counts); Profits + SSO have their own flat levels, 60 / 65 / 70%;
# month 0-1 (under one FULL month from the start date) is training, no bonus.
BONUS_TIERS = (85, 75, 65)
PROFITS_TIERS = (70, 65, 60)
PROFITS_AGENCIES = {"profits", "sso"}
NOT_RECRUITERS = {"owner"}              # rows the office owner interviewed
TRAINEE_DAYS = 30                       # fallback for someone NOT on the team list
MIN_BONUS_BOOKED = 10   # 2nd rounds counted this week before Lucy says anything (2 of 2 = 100% is noise)

# TEAM LIST = Camila's tracker, tab "Equipo": full name, agency, start date,
# status (Megan 12/3). The GitHub repo is PUBLIC, so start dates never go in
# it: Lucy reads a private Google Sheet filled from the tracker's "Descargar
# lista de interviewers" Excel. Columns found by header on any row:
# Nombre completo | Agencia | Start date | Estado ("Activa" / "Offboarded ...").
# The last good read is kept in STATE/team.json, so a Sheets blip changes nothing.
TEAM_SHEET_ID = "1_UWvETZ_OmTDq6K9YIxlYsb70drlGY8-Fndif-J-w8o"   # "Recruiter Team List" (owner alphaletereporting@, Megan can edit)
# ARS name -> name on Camila's list where the short name can't say it alone.
# Inferred 12/3 from the offices they interview for (Jessica + Sofia only in
# Profits/SSO offices) and nicknames; "Gabriela M" and "Gabriela MT" are one
# person typed two ways. Names only -- no dates -- so fine in the public repo.
TEAM_ALIASES = {"eva": "evangelina roca", "jessica": "jess seinfeld", "sofia": "sofia schilder",
                "gabriela m": "gabriela munoz toro", "gabriela mt": "gabriela munoz toro"}


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", _key(name)).split())


def read_team_rows(values: list) -> list:
    """The tracker's table (Sheet or Excel rows) -> [{name, agency, start, active}]."""
    for i, row in enumerate(values):
        head = [str(c).strip().lower() for c in row]
        if "nombre completo" in head:
            break
    else:
        return []
    col = {h: j for j, h in enumerate(head)}
    get = lambda r, h: str(r[col[h]]).strip() if h in col and col[h] < len(r) else ""
    out = []
    for r in values[i + 1:]:
        name = get(r, "nombre completo")
        if not name:
            continue
        out.append({"name": name, "agency": get(r, "agencia"),
                    "start": _parse_date(get(r, "start date")),
                    "active": not get(r, "estado").lower().startswith("offboarded")})
    return out


def load_team() -> list:
    cache = STATE / "team.json"
    if TEAM_SHEET_ID:
        try:
            from automations.recruiting_report import fill
            team = read_team_rows(fill.open_by_key(TEAM_SHEET_ID).sheet1.get_all_values())
            if team:
                STATE.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps([dict(p, start=p["start"] and p["start"].isoformat())
                                             for p in team], ensure_ascii=False), encoding="utf-8")
                return team
        except Exception as exc:  # noqa: BLE001 -- keep the last good list
            print(f"  team list: couldn't read the sheet ({exc}); using the last copy")
    try:
        return [dict(p, start=p["start"] and dt.date.fromisoformat(p["start"]))
                for p in json.loads(cache.read_text(encoding="utf-8"))]
    except (FileNotFoundError, ValueError):
        return []


def _ars_aliases() -> dict:
    """{ARS short name: full name} from the AppStream name list (Mavi, Maru...)."""
    try:
        f = ROOT / "automations" / "interviewer_retention" / "interviewer_names.json"
        data = json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    out = {_norm(short): _norm(full) for office, m in data.items() if isinstance(m, dict)
           for full, short in m.items() if short}
    out.update(TEAM_ALIASES)
    return out


def match_team(names: dict, team: list) -> dict:
    """{person key: team row} for ARS names that point to exactly ONE person.
    'Camila P' = first name + a later name starting with P; 'Gabriela MT' =
    initials; nicknames come from the AppStream name list; a first name off by
    a typo ('Francesa') still matches. A bare first name that a more specific
    ARS name also claims ('Daniela' vs 'Daniela C.') is left out -- unmatched
    names fall back to the first-interview guess."""
    import difflib
    aliases = _ars_aliases()
    full = [(_norm(p["name"]).split(), p) for p in team]
    firsts = sorted({t[0] for t, _ in full if t})
    out = {}
    for k, disp in names.items():
        toks = _norm(disp).split()
        if not toks:
            continue
        al = aliases.get(" ".join(toks))
        hit = [p for t, p in full if al and " ".join(t) == al]
        if not hit:
            first = toks[0] if toks[0] in firsts else next(iter(
                difflib.get_close_matches(toks[0], firsts, n=1, cutoff=0.88)), None)
            hit = [p for t, p in full if t and t[0] == first]
            if len(toks) > 1:
                want = "".join(toks[1:])
                hit = [p for t, p in full if t and t[0] == first and (
                    any(w.startswith(want) for w in t[1:]) or "".join(w[0] for w in t[1:]).startswith(want))]
        if len(hit) == 1:
            out[k] = hit[0]
    # One person, several ARS names: an alias or a name with an initial is a
    # spelling of them ("Gabriela M" / "Gabriela MT"); a BARE first name next
    # to those is someone else, so it goes.
    claimed = collections.defaultdict(list)
    for k, p in out.items():
        claimed[id(p)].append(k)
    for ks in claimed.values():
        sure = [k for k in ks if _norm(names[k]) in aliases or len(_norm(names[k]).split()) > 1]
        if len(ks) > 1:
            for k in ks:
                if k not in sure:
                    out.pop(k)
    return out


def full_months(start: dt.date, D: dt.date) -> int:
    """Full months from start to D (Camila's tenure: 10/06 -> 12/03 = 1)."""
    return (D.year - start.year) * 12 + D.month - start.month - (D.day < start.day)


def first_seen(rows) -> dict:
    """{person key: first Date 1st Rd in the ARS sheets}."""
    out = {}
    for r in rows:
        d = _parse_date(r["date"])
        if d:
            k = _key(r["who"])
            if k not in out or d < out[k]:
                out[k] = d
    return out


def week_showed(days: dict, D: dt.date, final: bool = False):
    """(showed, booked) for D's week so far, Monday..D (Mon-Sat). Earlier days
    count every booked 2nd round, like the sheet; D itself only the ones with a
    result typed -- a 2nd round later today is not a no-show yet. final=True
    (a finished week) counts every booked one, like the sheet's box."""
    mon = _week_start(D)
    S = B = 0
    for i in range(min((D - mon).days, 5) + 1):
        day = mon + dt.timedelta(days=i)
        x = days.get(day)
        if x:
            S += x.S
            B += x.R if (day == D and not final) else x.B
    return S, B


def bonus_tier(S: int, B: int, tiers=BONUS_TIERS):
    """Highest bonus level S of B reaches (inclusive), else None."""
    for t in tiers:
        if B and S * 100 >= t * B:
            return t
    return None


def bonus_status(rows, D: dt.date, final: bool = False, team: list = None) -> dict:
    """{person key: (name, showed, booked, level now or None, level ONE more
    show would reach or None, their levels)} for everyone eligible, D's week
    so far. Eligible = on Camila's team list, active, one full month in; their
    agency picks the levels. Not on the list: the first-interview guess."""
    people, names = by_person_day(rows)
    start = first_seen(rows)
    team = load_team() if team is None else team
    on_list = match_team(names, team)
    out = {}
    for k, days in people.items():
        if k in NOT_RECRUITERS:
            continue
        p = on_list.get(k)
        if team and not p:
            continue                           # not on Camila's bonus list: no bonus call-outs
        if p and not p["active"]:
            continue
        if p and p["start"]:
            if full_months(p["start"], D) < 1:
                continue
        elif (D - start.get(k, D)).days < TRAINEE_DAYS:
            continue
        S, B = week_showed(days, D, final)
        if B < MIN_BONUS_BOOKED:
            continue
        tiers = PROFITS_TIERS if p and _norm(p["agency"]) in PROFITS_AGENCIES else BONUS_TIERS
        t, t1 = bonus_tier(S, B, tiers), bonus_tier(S + 1, B + 1, tiers)
        out[k] = (names[k], S, B, t, t1 if t1 and (t is None or t1 > t) else None, tiers)
    return out


def bonus_keys(rows, D: dt.date, team: list = None) -> dict:
    """{key: (kind, person key, name, level)}: 'zone' for every level reached
    this week, 'close' for the level one show away. Keys carry the week, so
    each posts once a week."""
    wk = _week_key(D)
    out = {}
    for k, (name, S, B, t, close, tiers) in bonus_status(rows, D, team=team).items():
        for x in tiers:
            if t and x <= t:
                out[f"bonus|{wk}|{k}|{x}"] = ("zone", k, name, x)
        if close:
            out[f"close|{wk}|{k}|{close}"] = ("close", k, name, close)
    return out


# Megan 12/3: the midweek line must not read like a guaranteed bonus --
# "x just hit the 65% mark to qualify this week! Keep it up to maintain".
SHOWUPS = "2nd round show-ups"
# Megan 12/4: this team does the 1st rounds on Zoom; the 2nd round is in person
# at an office in the States. A candidate only shows up if the 1st round was a
# great interview, presented the right way -- that is what the bonus grades,
# so the lines credit their 1st rounds for the show-ups.
FLOW_CREDIT = [
    "Those 1st rounds are landing 🎯",
    "Great 1st rounds = candidates who show up 🎯",
    "That's what a great 1st round does 🙌",
    "Your candidates are making it to the office 🏢",
]
HOLD_TAILS = ["¡a mantenerlo!", "¡a sostenerlo!", "¡que no se escape!",
              "¡a cuidarlo!", "¡así se hace!"]
# Megan 12/3: money / cash / bag emojis on everything about money, rotating.
MONEY = ["💰", "💵", "🤑", "💸"]
# Megan 12/3: someone at the TOP level of their scale (85%, or 70% on Profits/SSO)
# gets a joke instead -- "you buying me lunch this week?". Each works for one
# person or several.
TOP_LEVELS = {BONUS_TIERS[0], PROFITS_TIERS[0]}
BIG_BONUS_JOKES = [
    "You buying me lunch this week? 😏",
    "Facturas for the whole team are on you, right? 🥐",
    "I accept payment in mate and medialunas 🧉",
    "Asado's on you this weekend? 🥩",
    "Don't forget who cheered you on 😌",
    # Eve 12/4: some in Spanish, kept low-key -- friendly, never "go treat
    # yourself" or anything that makes someone uncomfortable about the money.
    "Con ese bono, ¿las medialunas para el mate las traen ustedes? 🧉",
    # Megan's facturas + asado, also fully in Spanish and half-and-half (Eve 12/4)
    "Las facturas para todo el equipo corren por cuenta de ustedes, ¿no? 🥐",
    "Facturas on you? 🥐",                                  # Megan 12/4: shorter
    "¿El asado del finde lo ponen ustedes? 🥩",
    "Asado this weekend… ¿on you? 🥩",
    "Esto se festeja con un mate bien cebado 🧉",
    "Lucy aplaude de pie 👏",
    "¡Qué semanón! 😎",
]
# Eve 12/4: jokes only when SEVERAL people hit the top level together (feels
# collective); one person alone gets plain encouragement, never singled out.
# And at most ONE joke per post: when several bonus lines go out together the
# rest get encouragement too, so it never reads like jokes all the time.
TOP_CHEERS = [
    "Great work 👏",
    "Lucy is proud of you 💜",
    "¡Muy bien! 🙌",
    "¡Qué buen trabajo! 🌟",
    "Well done 💪",
]
# Megan 12/3: "we're using vamos a lot" -- none here, and the close line rotates.
CLOSE_TAILS = ["¡ya casi!", "¡a un pasito!", "¡dale que se puede!",
               "¡ahí nomás!", "¡falta poquito!"]


def bonus_message(new: dict, D: dt.date, salt: int = 0):
    """ONE block for the bonus news of this pass, or None. Per person only the
    highest new level; people on the same level share a line.
    Megan 12/3 ("what if it's Wednesday and they're in the % but go below once
    Friday wraps up?"): midweek Lucy only ever says ON TRACK -- the bonus is
    EARNED in Monday's morning post, from the whole week (last_week_bonus_line).
    Someone who slips back under a level they were on track for can still get
    the positive '1 show away' nudge; Lucy never says anyone dropped."""
    zone, close = {}, {}
    for kind, k, name, t in new.values():
        if kind == "zone":
            zone[name] = max(zone.get(name, 0), t)
        else:
            close[name] = t
    lines, joked = [], False
    for i, t in enumerate(sorted(set(BONUS_TIERS) | set(PROFITS_TIERS), reverse=True)):
        ns = sorted(n for n, x in zone.items() if x == t)
        if ns:
            # Perla 12/4: "the 65% mark to qualify" read like QUALIFIED
            # retention -- the bonus is 2nd round show-ups, so every line says so.
            credit = FLOW_CREDIT[(D.toordinal() + salt + i) % len(FLOW_CREDIT)]
            head = (f"{MONEY[(D.toordinal() + salt + i) % len(MONEY)]} {join_names(ns)}: {t}% of your "
                    f"candidates showed up to their 2nd round this week — bonus range! {credit} ")
            if t in TOP_LEVELS:
                pool = BIG_BONUS_JOKES if len(ns) > 1 and not joked else TOP_CHEERS
                joked = joked or pool is BIG_BONUS_JOKES
                joke = pool[(D.toordinal() + salt + i) % len(pool)]
                lines.append(head + f"Keep it up through the end of the week. {joke}")
            else:
                tail = HOLD_TAILS[(D.toordinal() + salt + i) % len(HOLD_TAILS)]
                lines.append(head + f"Keep it up through the end of the week, {tail}")
    for t in sorted(set(BONUS_TIERS) | set(PROFITS_TIERS), reverse=True):
        ns = sorted(n for n, x in close.items() if x == t)   # always above their zone level
        if ns:
            tail = CLOSE_TAILS[(D.toordinal() + salt + t) % len(CLOSE_TAILS)]
            money = MONEY[(D.toordinal() + salt + t + 1) % len(MONEY)]
            lines.append(f"{money} {join_names(ns)}: 1 more candidate showing up to their 2nd round "
                         f"puts you at {t}% this week — bonus range, {tail}")
    return "\n".join(lines) or None


def last_week_bonus_line(rows, D: dt.date, team: list = None):
    """Monday morning: the bonuses EARNED last week, from the whole week
    (Mon-Sat, every booked 2nd round) -- the midweek posts only say 'on track'.
    None when nobody earned one."""
    sat = _week_start(D) - dt.timedelta(days=2)
    st = bonus_status(rows, sat, final=True, team=team)
    bits = []                                      # Megan 12/3: a bulleted list, one level per line
    for t in sorted(set(BONUS_TIERS) | set(PROFITS_TIERS), reverse=True):
        ns = sorted(n for n, S, B, x, *_ in st.values() if x == t)
        if ns:
            bits.append(f"💵 *{t}%:* " + ", ".join(ns))         # cash bullets (Megan 12/3)
    return f"💰 *Last week's bonuses ({SHOWUPS}):*\n" + "\n".join(bits) if bits else None


# RACES (Megan 12/3: "spark some competition -- if 2 people are close to
# hitting the same metric, call it out and ask who's gonna win"). Same metric
# = anything Lucy celebrates live: a qualified step (5, 10, 15...), the 3rd
# five-star of the day, a bonus mark. Close = ONE away. A race is called once
# (each person once per goal per day -- per week for bonus marks); the first
# racer to get there wins it, and the winner line replaces their usual line.
# Megan 12/3: "we're using 'wins the race' a lot", then "like 15 variations
# that we roll through so it's not always the same thing over and over".
# Each pool rolls like the wellness lines: no repeats until all 15 went out,
# a new mixed order after that, and each workday starts further along.
# No gendered words (Lucy can't know who's who): "crack", never "ganadora".
WIN_LINES = [
    "*{who}* got to {goal} first — ¡ganó! 👑",
    "*{who}* takes it! First to {goal} 🥇",
    "And the winner is… *{who}*! First to {goal} 🎉",
    "*{who}* crossed the line first — {goal} 💨",
    "¡Primer puesto para *{who}*! First to {goal} 🥇",
    "Photo finish? Nope — *{who}* got to {goal} first 📸",
    "*{who}* said \"permiso\" and got to {goal} first 😎",
    "Gold medal goes to *{who}*: first to {goal} 🏅",
    "*{who}* didn't even lag on Zoom — first to {goal} ⚡",
    "¡Qué crack! *{who}* got to {goal} first 🎊",
    "*{who}* wins this round — first to {goal} 🔔",
    "Checkered flag for *{who}*: first to {goal} 🏎️",
    "*{who}* left everyone on mute — first to {goal} 🔇",
    "Speed run! *{who}* got to {goal} first 🏃",
    "*{who}* came, saw, and got to {goal} first 😌",
]
RACE_ASKS = [
    # Megan 12/4: "place your bets" alone wasn't clear -- every ask says
    # what the race is: who gets there FIRST.
    "Who will get there first? Place your bets! 🍿",
    "¿Quién llega primero? 👀",
    "Who's getting there first? 🔥",
    "First one there wins — who's it gonna be? 🏆",
    "Popcorn ready 🍿 who gets there first?",
    "May the best interviewer win — who gets there first? 😎",
    "¿Quién llega primero? Hagan sus apuestas 🎲",
    "Lucy's on the edge of her seat 😬 who gets there first?",
    "Ready, set… who gets there first? 🚦",
    "It's a race! Who crosses the line first? 🏃",
    "Lucy is watching 👀 who gets there first?",
    "This is getting good 😏 who gets there first?",
    "The next Zoom could decide it 🎥 who gets there first?",
    "Who gets there first? Lucy has her popcorn 🍿",
    "First to get there gets the shout-out — who's it gonna be? 📣",
]
TIE_LINES = [
    "{names} hit {goal} at the same time — ¡empate! Lucy loves {n} winners 💜",
    "Tie! {names} got to {goal} together — Lucy loves {n} winners 💜",
    "¡Empate! {names} got to {goal} at once — {n} winners, {n}x the fun 🎉",
    "{names} crossed the line together at {goal} — Lucy loves {n} winners 💜",
    "Photo finish! {names} hit {goal} together 📸 Lucy can't pick, so everybody wins 💜",
    "{names}: same Zoom, same time, {goal} 🎥 ¡empate!",
    "Nobody blinked — {names} hit {goal} together 👀 ¡empate!",
    "{names} share the podium at {goal} 🥇",
    "It's a tie at {goal}! {names} — Lucy loves {n} winners 💜",
    "{names} tied at {goal} — ¡qué parejo! ⚖️",
    "Same finish line, {n} winners: {names} at {goal} 🎉",
    "{names} hit {goal} at the exact same time — Lucy loves {n} winners 💜",
    "Split decision! {names} tie at {goal} ⚖️",
    "{names} got to {goal} together — teamwork makes the dream work 🙌",
    "Can't choose, won't choose: {names} hit {goal} together — Lucy loves {n} winners 💜",
]


# Megan 12/3: the ones who didn't win get a nudge on the same line --
# "there's still time or there's tomorrow". later = "tomorrow" / "next week".
def _keep_going(later: str) -> list:
    period = "week" if "week" in later else "day"
    return [
        "there's still time 💪",
        f"there's always {later} 😉",
        "¡todavía hay tiempo! ⏳",
        "your turn is coming 🔜",
        f"the {period} isn't over yet 👀",
        "next one's yours 😉",
        "¡a la próxima! 💪",
        "Lucy's still betting on you 🍀",
        f"rematch {later}? 😏",
        "keep those Zooms rolling 🎥",
        "so close — you've got this 🙌",
        "¡a no aflojar! 💪",
        "the comeback starts now 🚀",
        f"{later}'s yours ☀️",
        "almost! keep going 🔥",
    ]


def _rolled(pool: list, D: dt.date, seed: str, used: int) -> str:
    """The next line of `pool` -- no repeats until all went out (see
    wellness_line); each workday starts 4 further along, `used` counts the
    race lines already out today/this week."""
    return wellness_line(D, pool, seed=seed, k=workday_number(D) * 4 + used)


def _nraces(keys) -> int:
    return sum(1 for x in keys if x.startswith(("racegrp|", "racewon|")))


def races(kind: str, racers: dict, reached: dict, seen: set, D: dt.date,
          call_goal, win_goal, away: str = "1 away from", call_emoji: str = "🏁",
          win_emoji: str = "🏆", later: str = "tomorrow", offset: int = 0, plain: bool = False):
    """racers {goal: [(key, name)]} = one away NOW; reached {goal: [(key, name)]}
    = got there in THIS pass; seen = keys remembered. Returns (lines, new keys,
    winners {(goal, key)}). `kind` has no '|' (it goes inside the keys).
    offset = race lines out in the OTHER kinds (Megan 12/4: a bonus race and a
    qualified race both opened with "Place your bets" -- each counted from 0)."""
    lines, keys, winners = [], set(), set()
    used = lambda: offset + _nraces(seen | keys)
    for g in sorted(x for x in seen if x.startswith(f"racegrp|{kind}|")):
        if f"racewon|{g}" in seen:
            continue
        _, _, goal, members = g.split("|", 3)
        goal, members = int(goal), members.split(",")
        won = sorted((n, k) for k, n in reached.get(goal, []) if k in members)
        if not won:
            continue
        keys.add(f"racewon|{g}")
        winners |= {(goal, k) for _, k in won}
        if plain:                              # Eve 12/4: busy post -> just the fact
            lines.append(f"{win_emoji} *{won[0][0]}* got to {win_goal(goal)} first" if len(won) == 1
                         else f"🤝 {join_names([n for n, _ in won])} tied at {win_goal(goal)}")
            continue
        if len(won) == 1:
            line = f"{win_emoji} " + _rolled(WIN_LINES, D, "race-win", used()).format(
                who=won[0][0], goal=win_goal(goal))
        else:
            line = "🤝 " + _rolled(TIE_LINES, D, "race-tie", used()).format(
                names=join_names([n for n, _ in won]), goal=win_goal(goal), n=len(won))
        # the rest of the race, by the name they had when it was called
        names_now = {k: n for rs in racers.values() for k, n in rs}
        rest = sorted(names_now[k] for k in members if k in names_now and (goal, k) not in winners)
        if rest:
            nudge = _rolled(_keep_going(later), D, "race-nudge", used())
            line += f" {join_names(rest)}, {nudge}"
        lines.append(line)
    for i, (goal, rs) in enumerate(sorted(racers.items(), reverse=True)):
        fresh = [k for k, _ in rs if f"race|{kind}|{goal}|{k}" not in seen]
        if len(rs) < 2 or len(fresh) < 2:
            continue
        keys |= {f"race|{kind}|{goal}|{k}" for k, _ in rs}
        keys.add(f"racegrp|{kind}|{goal}|" + ",".join(sorted(k for k, _ in rs)))
        if plain:
            lines.append(f"{call_emoji} {join_names(sorted(n for _, n in rs))}: {away} {call_goal(goal)}")
            continue
        both = "both" if len(rs) == 2 else "all"
        ask = _rolled(RACE_ASKS, D, "race-ask", used())
        lines.append(f"{call_emoji} {join_names(sorted(n for _, n in rs))} are {both} {away} "
                     f"{call_goal(goal)} — {ask}")
    return lines, keys, winners


def group_by_pct(rows, names):
    """[(k, Day)] high->low -> [('85%', ['Priscilla', 'Natalia T']), ...]
    (Eve 12/2: one line per %, names together, so the list is not 22 lines)."""
    out = []
    for k, x in rows:
        p = f"{round(x.qr * 100)}%"
        if out and out[-1][0] == p:
            out[-1][1].append(names[k])
        else:
            out.append((p, [names[k]]))
    return out


def to_blocks(msgs: list) -> list:
    """Slack Block Kit: each shoutout its own section with a real divider line
    between them (Eve 12/2: blank lines collapse and the sections ran together)."""
    blocks = []
    for i, m in enumerate(msgs):
        if i:
            blocks.append({"type": "divider"})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": m[:3000]}})
    return blocks


IDS_FILE = Path(__file__).with_name("slack_ids.json")


def load_slack_ids() -> dict:
    """{_key(interviewer): Slack id} from slack_ids.json (Camila 12/16: tag them)."""
    try:
        raw = json.loads(IDS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return {_key(k): v for k, v in raw.items() if not k.startswith("_")}


def who(name: str, ids: dict) -> str:
    """'<@U...>' when we know her Slack id, else the bold name as before."""
    uid = ids.get(_key(name))
    return f"<@{uid}>" if uid else f"*{name}*"


def build(data: dict, D: dt.date, sample: bool = False) -> list:
    """Return the shoutout messages (Slack mrkdwn) for day D, in post order."""
    people, names = by_person_day(data["rows"])
    ranked_people = recruiters_only(people)   # Eve 12/21: "Owner" is no recruiter
    pct = lambda x: f"{round(x * 100)}%"
    day_lbl = f"{D.strftime('%a')} {D.month}/{D.day}"
    msgs = []
    # Camila 12/16: @-tag the names in the 5 PM post ("más interacción").
    # The sample DM keeps plain bold names (no pings from a test).
    ids = {} if sample else load_slack_ids()

    # 1. Top 3 SHOWED UP retention (2nd rounds that day: showed / booked).
    #    Perla 12/2: the Top 3 is show-up, the green list is qualified.
    shown = sorted(((k, d[D]) for k, d in ranked_people.items()
                    if D in d and d[D].B >= MIN_BOOKED),
                   key=lambda kv: (-kv[1].sr, -kv[1].S))
    # Megan 12/3: "I don't like how bulky her posts are", then "still really
    # bulky". The 5 PM post is now just: Top 3 on ONE line + the team total
    # (+ a streak / best-week line on the days there is one). Everything else
    # was already celebrated live during the day; the green / zero-declines
    # NAMES still go in the thread reply (names_reply), with no pointer line;
    # the sheet count lives in the separate sheet reminder.
    if shown:
        medals = ["🥇", "🥈", "🥉"]
        msgs.append(f"🏆 *Top 3 showed up retention — {day_lbl}* {pick(TITLES['top'], D)}\n" + " · ".join(
            f"{medals[i]} {who(names[k], ids)} {pct(x.sr)}" for i, (k, x) in enumerate(shown[:3])))
    n_q = sum(d[D].Q for d in people.values() if D in d)
    if n_q:
        msgs.append(f"✅ *{n_q}* qualified today as a team")
    # 4. Green streak — days without interviews are skipped (don't break it);
    #    announced only at 5, 10, 15... so it is news, not a daily list.
    streaks = []
    for k, d in ranked_people.items():
        if D not in d or not is_green(d[D]):
            continue
        n, day = 0, D
        for _ in range(90):
            x = d.get(day)
            if x and x.graded >= MIN_GRADED:
                if not is_green(x):
                    break
                n += 1
            day -= dt.timedelta(days=1)
        if n and (n % STREAK_EVERY == 0 or (sample and n >= STREAK_EVERY)):
            streaks.append((n, k))
    if sample:
        streaks = sorted(streaks, reverse=True)[:3]   # sample: just show the look
    if streaks:
        msgs.append("🔥 *Green streak:* " + " · ".join(
            f"{who(names[k], ids)} {n} days" for n, k in sorted(streaks, reverse=True)))
    # 5. Personal best week — sent on Fridays for the week just ending.
    #    In the sample (not a Friday) it shows last week, labelled as such.
    if D.weekday() == 4 or sample:
        mon = _week_start(D) if D.weekday() == 4 else _week_start(D) - dt.timedelta(weeks=1)
        bests = []
        for k, d in ranked_people.items():
            this, g = week_qr(d, mon)
            if g < MIN_WEEK or not (GREEN_LO <= this < GREEN_HI):
                continue
            past = [week_qr(d, mon - dt.timedelta(weeks=i)) for i in range(1, RECORD_LOOKBACK + 1)]
            past = [q for q, gg in past if gg >= MIN_WEEK and q < GREEN_HI]
            if len(past) >= 3 and this > max(past):
                bests.append((this, k))
        if bests:
            msgs.append(f"📈 *Best week in {RECORD_LOOKBACK} weeks:* " + " · ".join(
                f"{who(names[k], ids)} {pct(q)}" for q, k in sorted(bests, reverse=True)))
    # The everyday sign-off line is gone (Megan 12/3: bulky; the title's
    # "¡Qué nivel!" carries Lucy's voice). Only the 2 days after Christmas
    # keep theirs -- it's the point of those days.
    i = after_xmas_index(D)
    if msgs and i is not None:
        msgs.append(AFTER_XMAS_CLOSERS[i])
    return ["\n".join(msgs)] if msgs else []


def sheet_reminder(data: dict, D: dt.date):
    """Separate message under the shoutouts when not everyone closed the sheet
    (Eve 12/2). Never names anyone. None when everyone is complete."""
    people, _ = by_person_day(data["rows"])
    if any(d[D].missing for d in people.values() if D in d):
        return pick(SHEET_REMINDERS, D)
    return None


def names_reply(data: dict, D: dt.date):
    """The names behind the 5 PM summary line, as a reply IN THE THREAD of that
    post (Eve 12/2: the post stays short, the names are one tap away).
    None when nobody is in the green and nobody had zero declines."""
    people, names = by_person_day(data["rows"])
    day_lbl = f"{D.strftime('%a')} {D.month}/{D.day}"
    ranked = sorted(((k, d[D]) for k, d in recruiters_only(people).items()
                     if D in d and d[D].graded >= MIN_GRADED),
                    key=lambda kv: (-kv[1].qr, -kv[1].Q))
    out = []
    green = [(k, x) for k, x in ranked if is_green(x)]
    if green:
        out.append(f"🟢 *Qualified retention in the green (60%+) — {day_lbl}* {pick(TITLES['green'], D)}\n" +
                   "\n".join(f"*{p}*: " + ", ".join(ns) for p, ns in group_by_pct(green, names)))
    zero = sorted(names[k] for k, x in ranked if x.De == 0)
    if zero:
        out.append(f"🙅 *Zero declines — {day_lbl}* {pick(TITLES['zero'], D)}\n"
                   + ", ".join(f"*{n}*" for n in zero))
    return out or None


# LUCY'S VOICE: English with a few Spanish phrases riding along, never full
# Spanish sentences -- same rule as the sales channels (Megan 2026-10-06, see
# icd_alerts/gap_callouts.py). Eve 12/2: "mixear espanol e ingles como Lucy".
# Every pool rotates by date (same day = same line, so a rerun repeats it).
CLOSERS = [
    "¡Eso es! 🙌", "¡Qué equipo! 💪", "¡Dale! 🔥", "Keep it up, ¡cracks! 🚀",
    "¡Bien ahí! 👏", "That's how it's done, ¡felicidades! 🎉", "¡Grande, equipo! 🙌",
    "Proud of you all — ¡a seguir así! 💜", "Another great day, ¡bravo! 👏",
]
MORNING = [
    "☀️ ¡Buenos días, team! Let's rock today's interviews! 🎤",
    "☀️ New day, new candidates — ¡con todo! 💪",
    "☀️ ¡Arriba, equipo! Let's find some stars today ⭐",
    "☀️ Coffee ready? ☕ Let's make today's interviews count 🚀",
    "☀️ ¡Buenos días! Every interview is a chance to find the next top rep 💼",
    "☀️ Good morning, ¡cracks! Let's make today a green day 🟢",
    "☀️ ¡Dale, team! Bring your best energy to every call today 🔥",
    "☀️ ¡Buen día, team! Respiren hondo, agarren el cafecito y let's have a good one ☕",
    "🌤️ ¡Buen día, equipo! Tranqui, sin apuro — one interview at a time 😊",
    "☀️ ¡Hola, equipo! Ojalá hayan descansado — hoy va a ser un lindo día 💜",
    "🌻 ¡Buen día! Arrancamos con buena onda y lindas charlas hoy ✨",
    "☀️ ¡Buen día! Pongan musiquita, pónganse cómodos and let's meet some great people today 🎶",
    "🌞 ¡Buenos días, team! Disfruten las entrevistas de hoy — enjoy every conversation 😊",
]
RECORDING_LINES = [
    "🎥 Friendly reminder: record every 1st round interview and upload it, ¡no te olvides!",
    "🎥 Don't forget to record and upload your interviews — ¡gracias, team!",
    "🎥 Record every interview today, ¡porfa! It helps us coach and celebrate your best calls.",
    "🎥 Recordatorio cortito: no se olviden de grabar antes de cada entrevista, ¡gracias!",
    "🎥 Cámaras listas y a grabar — no se olviden de grabar hoy, ¡porfa! 🙏",
    "🎥 Record every interview today y súbanlas cuando terminen 😊",
]
# Eve 12/3: all-in-one mornings (greeting + recording in one line), mixed into
# the rotation. Every line MUST say "no se olviden de grabar" or "Don't forget
# to record": that's how already_posted() (MARK) knows the morning went out.
MORNING_ALL_IN_ONE = [
    "🧉 Mientras se preparan un mate, no se olviden de grabar — get those cameras ready! "
    "¡Buena jornada, team!",
    "☕ ¡Energícense con un buen café! And don't forget to record 🎥 "
    "¡Buena jornada, team!",
    "💪 ¡A full, equipo! Go get 'em — no se olviden de grabar cada entrevista 🎥",
    "🌟 You've got this! ¡Confíen en ustedes! Y no se olviden de grabar cada entrevista 🎥",
    "🚀 ¡Arrancamos! Camera ready, smile ready — no se olviden de grabar 🎥",
    "☀️ ¡Buenos días, cracks! Go crush it today — and don't forget to record 🎥",
    # Megan 12/3: they interview on Zoom all day -- make the chat fun, build culture
    "💡 Ring light on, mic checked, cafecito in hand — ¡a romperla! No se olviden de grabar 🎥",
    "💻 Before the first Zoom: check your mic, your background y que no haya ropa colgada atrás 😂 Don't forget to record 🎥",
    "🎧 Auriculares puestos, wifi rezando, let's do this — no se olviden de grabar 🎥",
]
# 11:20 AM CT, once a day, NO @channel (Eve 12/3): the interviewers' break --
# no 1st-round slots between the 10:45 and the 12:15 (ARS Doc, Zoom confirmation calls). Every line MUST carry one of MARK["wellness"]'s words
# (Slack hands emoji back as :shortcodes:, so match words, never emoji).
WELLNESS_LINES = [
    # Eve 12/11: "estás repitiendo muchas frases" -> ONE idea per line (agua, ojos,
    # snack, cuello...), never the same "break + agua + estiren" combo twice.
    "💧 Break time! Llenen la botella y tómense medio vaso ya, antes de la próxima entrevista 🥤",
    "👀 Take a break de la pantalla: miren algo lejos 20 segundos y parpadeen. Your eyes say gracias 💛",
    "🙆 Break time: hombros abajo, espalda derecha, tres respiraciones profundas. Ahhh, mucho mejor 🫂",
    "🍌 ¿Hace cuánto no comen algo? Take a break, un snack rico y seguimos — ¡a cuidar la máquina! 💪",
    "🎶 Mini break time: pongan una canción que les guste y bailen un poquito. Nadie los ve 😂",
    "🚶 Take 5: levántense de la silla y caminen un toque por la casa. Your best interviews come from a rested you 💜",
    "🧉 Tomate un break: un mate, un tecito o un cafecito. Cuidarse también es parte del trabajo 🤗",
    "📵 Zoom fatigue is real: take a break, cámara off 5 minutos y nada de pantallas 😌",
    "😵‍💫 Take 5 lejos del Zoom: your eyes have been staring at little squares all morning. Miren por la ventana un ratito 🌤️",
    "🌿 Take 5, team: abran la ventana o salgan un minuto al aire libre. Un poquito de sol hace magia ☀️",
    "🖐️ Take 5 para las manos: abran y cierren los puños, giren las muñecas. Tanto mouse y teclado también cansa 💚",
    "🧘 Break time: inhalen 4 segundos, aguanten 4, suelten 4. Tres veces y listo, reseteados 💙",
    "😂 Take a break y mándenle un meme a alguien del equipo. Reírse también recarga 🧡",
    "🦵 Take 5: diez sentadillas o una vuelta por la escalera. Wake those legs up! 💪",
    "🙇 Break time para el cuello: oreja al hombro, despacito, de un lado y del otro 🫂",
    "✨ Take 5: ordenen un poco el escritorio. Escritorio limpio, cabeza limpia 💜",
    "💬 Tomate un break y escribile algo lindo a alguien del equipo. Good vibes are contagious 🤗",
    "🍎 Friendly nudge: ¿almorzaron? Take a break y coman tranqui, lejos de la compu 🧡",
    "🙌 Take a break: párense y estírense bien alto, como recién levantados. We all need a boost 💚",
    "😌 Take 5 con los ojos cerrados: un minuto sin pantalla, sin notificaciones. Just breathe 💛",
]
def workday_number(D: dt.date) -> int:
    """Mon-Fri counter: consecutive workdays get consecutive numbers."""
    week, wd = divmod(D.toordinal() - 1, 7)       # ordinal 1 is a Monday
    return week * 5 + min(wd, 4)


def wellness_line(D: dt.date, lines: list = None, seed: str = "wellness", k: int = None) -> str:
    """A different line every workday; once all of them went out, a NEW mixed
    order starts, and the next round never opens with the line that closed the
    last one (Eve 12/3). Deterministic (no state file): workday number ->
    round + position, each round shuffled with its own seed. Add lines freely:
    adding reshuffles the current round, nothing else breaks."""
    import random
    lines = lines or WELLNESS_LINES
    n = len(lines)
    wd = workday_number(D) if k is None else k
    rnd, pos = divmod(wd, n)

    def order(k):
        o = list(range(n))
        random.Random(f"{seed}-{k}").shuffle(o)
        if k > 0 and n > 2:                       # don't open with the last round's closer
            prev = list(range(n))
            random.Random(f"{seed}-{k - 1}").shuffle(prev)
            if o[0] == prev[-1]:
                o[0], o[1] = o[1], o[0]
        return o

    return lines[order(rnd)[pos]]



def _wellness_words(text: str) -> set:
    """Plain words of a post: no emoji, no Slack :shortcodes:, no <!channel> tag."""
    text = re.sub(r":[a-z0-9_+'-]+:|<[^>]*>", " ", text.lower())
    return set(re.findall(r"[a-z0-9áéíóúñü']+", text))


def wellness_history(cl, channel: str, D: dt.date, days: int = 60) -> list:
    """Lucy's break posts in the channel, newest first (as word sets).
    Unreadable channel -> None (the caller falls back to the date rotation)."""
    start = dt.datetime.combine(D - dt.timedelta(days=days), dt.time(0)).timestamp()
    end = dt.datetime.combine(D, dt.time(0)).timestamp()
    pat = re.compile(MARK["wellness"], re.I)
    out, cursor = [], None
    try:
        me = cl.auth_test()["user_id"]
        for _ in range(15):                              # ~1000 msgs: the channel is busy
            # no oldest=: it has come back EMPTY before (memory 10/14) -- page back, cut by ts
            kw = dict(channel=channel, limit=200)
            if cursor:
                kw["cursor"] = cursor
            h = cl.conversations_history(**kw)
            msgs = h.get("messages", [])
            out += [m for m in msgs
                    if start <= float(m.get("ts", 0)) < end
                    and m.get("user") == me and pat.search(m.get("text", ""))]
            cursor = (h.get("response_metadata") or {}).get("next_cursor")
            if not cursor or (msgs and float(msgs[-1].get("ts", 0)) < start):
                break
    except Exception as exc:  # noqa: BLE001 -- can't read: rotate by date instead
        print(f"  (could not read break history: {exc}; rotating by date)")
        return None
    out.sort(key=lambda m: float(m.get("ts", 0)), reverse=True)
    return [_wellness_words(m.get("text", "")) for m in out]


def pick_wellness(D: dt.date, history, lines: list = None) -> str:
    """Eve 12/11: the line Lucy used LONGEST ago (never-used first). Reads what
    really went out, so adding/editing lines never brings back a recent one.
    A post 'is' a line when they share 60%+ of their words (survives edits)."""
    import random
    lines = lines or WELLNESS_LINES
    if history is None:
        return wellness_line(D, lines)

    def last_used(line):
        w = _wellness_words(line)
        for i, h in enumerate(history):
            if w and len(w & h) >= 0.6 * min(len(w), len(h) or 1):
                return i                                  # 0 = yesterday's
        return len(history) + 1                           # never used: first in line

    age = {ln: last_used(ln) for ln in lines}
    oldest = max(age.values())
    pool = [ln for ln in lines if age[ln] == oldest]
    return random.Random(f"wellness-{D.isoformat()}").choice(pool)


# ICE BREAKERS (Camila + Eve 12/3): ONE a day, Mon-Fri, 12:20 PM CT, @channel.
# (Eve 12/3: one hour after the wellness break, before the 2nd shift starts,
# so people have time to answer.)
# Workdays alternate: a question (answers in the thread) / a poll (3 options,
# Lucy adds the 3 emoji herself so voting is one click). Each list rotates
# like the wellness lines: no repeats until all went out. Add freely.
ICE_FROM = dt.date(2026, 12, 4)
ICE_QUESTIONS = [                       # in list order (Eve 12/10); add new ones at the END
    # slot 0 was Spotify Wrapped (went out 12/11, the team had already talked about it);
    # replaced IN PLACE so the order of everything after it stays the same
    "🎬 ¿Cuál fue la última película que vieron?",
    # slot 1 was the mic-on-mute question (went out 12/15, Eve: "muy mala") -> replaced IN PLACE
    "😴 ¿Son team siesta? ¿Cuánto dura la suya?",
    "🎂 ¿Cuál es su comida favorita de las fiestas?",
    "📺 ¿Qué serie están mirando?",
    "☕ ¿Qué están tomando ahora mismo?",
    "🐶 ¿Quién tuvo un cameo en su Zoom hoy: perro, gato, hijo o mamá?",
    "🍕 Si hoy pudieran pedir delivery de lo que quieran, ¿qué sería?",
    "🎧 ¿Qué música escuchan entre entrevistas?",
    "😂 ¿La respuesta más rara que les dio un candidato? (sin nombres)",
    "📶 ¿Su peor momento de 'se te congeló la pantalla'?",
    "🐶 ¿Tienen mascota? ¡Foto en el hilo!",
    "🧉 ¿Mate dulce o amargo?",
    # Megan 12/3: they interview on Zoom all day -- make the chat fun, build culture
    "🖼️ ¿El fondo de Zoom más original que vieron?",
    "✈️ ¿Próximo viaje soñado?",                  # went out 12/7 -> last
]
# (question, [(emoji, slack shortcode, option), x3])
# Served IN LIST ORDER (Eve 12/10: the band poll came back 12/4 -> 12/10 with
# the old shuffle). No repeat until every poll went out; add new ones at the
# END so nothing already scheduled moves. Already used: band 12/4, perro/gato 12/8.
ICE_POLLS = [
    ("¿Dulce o salado?",
     [("🍫", "chocolate_bar", "Dulce"), ("🧀", "cheese_wedge", "Salado"), ("🍿", "popcorn", "Los dos")]),
    ("¿Superpoder para el trabajo?",
     [("⏳", "hourglass_flowing_sand", "Pausar el tiempo"), ("🧠", "brain", "Leer mentes"),
      ("📶", "signal_strength", "Wifi que nunca se corta")]),
    ("¿Con qué arrancan el día?",
     [("☕", "coffee", "Café"), ("🧉", "mate_drink", "Mate"), ("🥤", "cup_with_straw", "Energizante")]),
    ("¿Audio, texto o llamada?",
     [("🎙️", "studio_microphone", "Audio"), ("💬", "speech_balloon", "Texto"),
      ("📞", "telephone_receiver", "Llamada")]),
    ("¿Postre favorito?",
     [("🍦", "icecream", "Helado"), ("🍰", "cake", "Torta"), ("🍮", "custard", "Flan")]),
    ("¿Son de mañana o de noche?",
     [("🌅", "sunrise", "De mañana"), ("🌙", "crescent_moon", "De noche"), ("😴", "sleeping", "Ninguna")]),
    ("¿Calor o frío?",
     [("🥵", "hot_face", "Calor"), ("🥶", "cold_face", "Frío"), ("🌧️", "rain_cloud", "Lluvia y mantita")]),
    ("¿Qué comida gana?",
     [("🍕", "pizza", "Pizza"), ("🍔", "hamburger", "Hamburguesa"), ("🥟", "dumpling", "Empanadas")]),
    ("¿Fin de semana ideal?",
     [("🛋️", "couch_and_lamp", "Sillón y series"), ("🎉", "tada", "Salir"),
      ("🌳", "deciduous_tree", "Aire libre")]),
    ("¿Película para esta noche?",
     [("😂", "joy", "Comedia"), ("😱", "scream", "Terror"), ("💘", "cupid", "Romántica")]),
    ("¿Vacaciones soñadas?",
     [("🏖️", "beach_with_umbrella", "Playa"), ("🏔️", "snow_capped_mountain", "Montaña"),
      ("🏙️", "cityscape", "Ciudad")]),
    ("¿Cómo se organizan?",
     [("📝", "memo", "Lista en papel"), ("📅", "calendar", "Calendario"), ("🧠", "brain", "Todo en la cabeza")]),
    ("¿Desayuno ideal?",
     [("🥐", "croissant", "Medialunas"), ("🥞", "pancakes", "Panqueques"), ("🍳", "fried_egg", "Huevos")]),
    # Megan 12/3: they interview on Zoom all day -- make the chat fun, build culture.
    # (No Zoom-background poll: the official background is mandatory, Eve 12/4.)
    ("¿Con qué entrevistan?",
     [("🎧", "headphones", "Vincha grande"), ("🎵", "musical_note", "AirPods"),
      ("🔊", "loud_sound", "Sin auriculares")]),
    ("¿Viaje en el tiempo?",
     [("⏪", "rewind", "Al pasado"), ("⏩", "fast_forward", "Al futuro"), ("🙅", "no_good", "Me quedo acá")]),
    ("¿Qué música para arrancar?",
     [("🎸", "guitar", "Rock"), ("💃", "dancer", "Cumbia / reggaetón"), ("🎤", "microphone", "Pop")]),
    # already went out -> last
    ("¿Team perro o team gato?",
     [("🐶", "dog", "Perro"), ("🐱", "cat", "Gato"), ("🐠", "tropical_fish", "Ninguno")]),
    ("¿La mejor banda de la historia?",
     [("🎸", "guitar", "Queen"), ("🪲", "beetle", "The Beatles"), ("🇦🇷", "flag-ar", "Soda Stereo")]),
]
# PHOTO OF THE WEEK (Megan 12/3: loved "show us in the thread" -- "not daily,
# just once a week a post a photo in the thread ask: pets / coffee / plants /
# etc"). Wednesdays the 12:20 ice breaker is "Foto de la semana"; the other
# days stay question / poll. During the holidays it's the festive one, in this
# order (the arbolito first). Never about candidates.
PHOTO_DAY = 2                           # Wednesday
# Megan 12/3: the Wednesday ENGAGEMENT post is a photo ask OR a question
# ("any weekend plans", "favorite book", "favorite song right now - lucy needs
# to add to her playlist"). (kind, text); kind "photo" or "ask".
ICE_PHOTOS = [
    ("photo", "Pets of ARS: show us who's keeping you company today 🐾"),
    ("photo", "Show us your coffee (o tu mate) de hoy ☕"),
    ("photo", "Show us your lunch! Lucy is judging (with love) 😋"),
    ("photo", "Plant people: show us your plants 🪴"),
    ("ask", "Any weekend plans? ¿Qué hacen este finde? 🙌"),
    ("ask", "Favorite book? Lucy is building a reading list 📖"),
    ("photo", "Show us your desk setup! ¿Quién tiene el escritorio más lindo? 🖥️"),
    ("ask", "Favorite song right now? Lucy needs to add it to her playlist 🎧"),
    ("photo", "Show us the view from your window right now 🪟"),
    ("photo", "Show us your Zoom gear: headset, mic, ring light 🎧"),
    ("photo", "Show us your snack stash. No judgment… bueno, un poquito 🍫"),
    ("photo", "Show us the best sunset (or sunrise) from your week 🌅"),
    ("photo", "Show us something on your desk that makes you smile 😊"),
    ("photo", "Show us your favorite photo from last weekend 📸"),
]
XMAS_PHOTOS = [
    ("photo", "Is the arbolito up yet? Show us — Lucy wants to see the best one 🎄"),
    ("photo", "Festive Zoom outfit check! Show us your most Christmas-y look 🧦"),
    ("photo", "Show us your desk decorations! Who's the most festive recruiter? 🖥️"),
    ("photo", "Show us your Christmas mug (o el mate con gorrito navideño) ☕"),
    ("photo", "Baking anything for the holidays? Show us, Lucy needs to see it 🍪"),
]
NY_PHOTOS = [
    ("photo", "Where are you spending New Year's? Playa, campo o casa — show us 🎆"),
    ("photo", "Show us your favorite photo from this year 📸"),
]


def photo_of_the_week(D: dt.date) -> tuple:
    if HOLIDAY_FROM <= D <= HOLIDAY_TO:
        ny = (D.month, D.day) >= (12, 26) or D.month == 1
        pool, d0 = (NY_PHOTOS, dt.date(HOLIDAY_FROM.year, 12, 26)) if ny else (XMAS_PHOTOS, HOLIDAY_FROM)
        return pool[min(((D - d0).days) // 7, len(pool) - 1)]
    # in list order, pets / coffee / plants first (Megan 12/3), then around again
    return ICE_PHOTOS[abs((D - HOLIDAY_TO).days) // 7 % len(ICE_PHOTOS)]


# Festive polls go out on THEIR day (not inside the rotation, so they never
# show up in July). (month, day) -> poll.
ICE_DATED_POLLS = {
    (12, 21): ("¿Qué no puede faltar en Navidad?",
               [("🍖", "meat_on_bone", "Asado"), ("🍗", "poultry_leg", "Vitel toné"),
                ("🍞", "bread", "Pan dulce")]),
    (12, 24): ("¿Cuándo abren los regalos?",
               [("🕛", "clock12", "A las 12"), ("🌅", "sunrise", "El 25 a la mañana"),
                ("🎁", "gift", "¡Ya los abrí!")]),
    (12, 31): ("¿Cómo reciben el Año Nuevo?",
               [("🎆", "fireworks", "Fuegos artificiales"), ("🥂", "clinking_glasses", "Brindis en familia"),
                ("😴", "sleeping", "Dormido antes de las 12")]),
}
# Rotation restarts here (Eve 12/10): today = 1st poll. Mon/Thu poll, Tue/Fri
# question, Wed photo (days off and dated polls don't use up a slot).
ICE_ROTATION_FROM = dt.date(2026, 12, 10)


def _ice_slot(D: dt.date) -> int:
    """Index of D among the ordinary (non-Wednesday, non-off, non-dated)
    workdays from ICE_ROTATION_FROM: even = poll, odd = question."""
    n, d = 0, ICE_ROTATION_FROM
    while d < D:
        if (d.weekday() < 5 and d.weekday() != PHOTO_DAY and (d.month, d.day) not in DAYS_OFF
                and (d.month, d.day) not in ICE_DATED_POLLS):
            n += 1
        d += dt.timedelta(days=1)
    return n


def _poll_text(title, opts):
    body = "\n".join(f"{e} {o}" for e, _, o in opts)
    return (f"{TAG} 🗳️ *Encuesta del día:* {title}\n\n{body}\n\n_Voten con el emoji_ 👇",
            [c for _, c, _ in opts])


def icebreaker(D: dt.date):
    """(text, [shortcodes to add as reactions]) for day D."""
    if D.weekday() == PHOTO_DAY:                # Megan 12/3: the weekly engagement post
        kind, text = photo_of_the_week(D)
        if kind == "photo":
            return f"{TAG} 📸 *Foto de la semana:* {text} ¡Fotos en el hilo! 👇", []
        return f"{TAG} 💬 *Pregunta de la semana:* {text} ¡Cuenten en el hilo! 👇", []
    if (D.month, D.day) in ICE_DATED_POLLS:
        return _poll_text(*ICE_DATED_POLLS[(D.month, D.day)])
    slot = _ice_slot(D)
    if slot % 2:
        q = ICE_QUESTIONS[(slot // 2) % len(ICE_QUESTIONS)]
        return f"{TAG} 💬 *Pregunta del día:* {q} ¡Cuenten en el hilo! 👇", []
    return _poll_text(*ICE_POLLS[(slot // 2) % len(ICE_POLLS)])

# Fridays only (Eve 12/3).
FRIDAY_MORNING = [
    "🎉 TGIF, team! ¡Rómpanla hoy que el finde se descansa! No se olviden de grabar 🎥",
    "🙌 ¡Viernes! Last push of the week — finish strong. Don't forget to record 🎥 "
    "¡Buena jornada!",
    "😎 TGIF! ¡Un último esfuerzo y a disfrutar el finde! No se olviden de grabar 🎥",
]
SHEET_REMINDERS = [
    "⏰ Quick reminder: please close your ARS sheet before you log off today — result on every interview "
    "and stars on every qualified one. ¡Gracias! 🙏",
    "⏰ ¡Ojo, team! Some ARS rows are still open. Please finish yours: Qualify on every "
    "interview + stars on every qualified candidate. Please close them before you log off today 📝",
    "⏰ Don't leave rows open, ¡porfa! ARS 100% complete before you log off today = you're in tomorrow's "
    "shoutout 📝",
]
TITLES = {
    "top": ["¡Las mejores del día!", "¡Qué nivel!", "¡Fuego! 🔥", "¡Increíbles!"],
    "green": ["¡Muy bien!", "¡Bien ahí!", "¡Así se hace!", "¡Excelente!"],
    "five": ["¡qué ojo! 👀", "¡joyitas! 💎", "¡buenísimos!", "¡estrellas! 🌟"],
    "streak": ["¡imparables!", "¡on fire! 🔥", "¡qué constancia!"],
    "zero": ["¡nadie dijo que no!", "¡perfecto!", "¡impecable!", "¡crack!"],
}


# CHRISTMAS (Eve 12/3): Dec 8-25 (then New Year's week, below) every pool below swaps for its Christmas twin.
# Same rules as the normal pools: morning/recording lines carry the MARK words
# ("Don't forget to record" / "no se olviden de grabar"), live lines keep
# "a 5-star candidate" + {who}, milestone lines keep {who} + {n}.
XMAS_FROM, XMAS_TO = (12, 7), (12, 25)    # Eve 12/3: from Monday 12/7
XMAS_MORNING = [
    "🎄 ¡Buenos días, team! Christmas season is here — let's find some stars for the tree today ⭐",
    "🎄 ¡Buen día, equipo! Cafecito, villancicos y let's rock today's interviews 🎶",
    "🎅 Ho ho ho, ¡buenos días! Santa's checking who's having a great interview day 👀",
    "✨ Good morning, ¡cracks! Let's make today as bright as a Christmas tree 🎄✨",
    "🎁 ¡Buen día! Every great candidate is a little gift — let's unwrap some today 🎁",
    "🦌 ¡Arriba, equipo! Rudolph is leading the way — let's have a great day 🔴",
]
XMAS_RECORDING = [
    "🎥🎄 Friendly reminder: Don't forget to record every interview — ¡es el mejor regalo para el equipo! 🎁",
    "🎅 Santa is making a list… Don't forget to record your interviews, ¡gracias! 🎥",
    "🎥 Don't forget to record and upload your interviews — ¡felices fiestas, team! 🎄",
]
XMAS_ALL_IN_ONE = [
    "🎄 ¡Buenos días, team! Luces prendidas, cámaras también — no se olviden de grabar 🎥",
    "🧉🎅 Mate y pan dulce en mano, and Don't forget to record 🎥 ¡Buena jornada, team!",
    "☕🎅 Cafecito y pan dulce en mano — no se olviden de grabar 🎥 ¡Buena jornada, team!",
    "🎁 ¡Dale, equipo! Let's wrap up some great interviews — no se olviden de grabar 🎥",
    "✨ ¡Arrancamos! Camera ready, Christmas spirit ready — Don't forget to record 🎥",
]
XMAS_FRIDAY = [
    "🎄 TGIF, team! ¡Último empujón de la semana! Christmas is around the corner — no se olviden de grabar 🎥",
    "🎅 ¡Viernes! Finish strong, Santa is watching 👀 Don't forget to record 🎥",
]
# Eve 12/3: "holiday weekend" only makes sense the Friday of Christmas weekend.
XMAS_WEEKEND_FRIDAY = [
    "🎅 ¡Viernes! Finish strong and go enjoy the holiday weekend — Don't forget to record 🎥",
]
XMAS_SHEET = [
    "🎅 You don't want to be on Santa's naughty list… ¡porfa, cierren todas sus planillas! "
    "Qualify on every interview + stars on every qualified candidate. Please close them before you log off today 📝",
    "🎄 Santa is checking his list twice ✅✅ ¡Cierren sus planillas, porfa! ARS 100% complete "
    "before you log off today 📝",
    "🎁 Best gift for the team? A closed ARS sheet 😉 ¡Cierren todas sus planillas! "
    "Qualify + stars on every qualified candidate. Please close them before you log off today 📝",
]
XMAS_CLOSERS = [
    "¡Felices fiestas, equipo! 🎄", "Santa approves, ¡cracks! 🎅", "¡Qué regalazo de día! 🎁",
    "Ho ho ho, ¡bravo! 🎄👏", "¡Brillan más que el arbolito! ✨🎄", "Merry everything, ¡qué equipo! 💜🎄",
]
XMAS_LIVE = [
    "🎁 *{who}* just unwrapped a 5-star candidate! ⭐",
    "🎄 ¡Mirá eso! *{who}* just found a 5-star candidate for the top of the tree ⭐",
    "🎅 Santa's list just got longer — *{who}* interviewed a 5-star candidate! ⭐",
    "✨ ¡Regalito! *{who}* just found a 5-star candidate 🎁",
    "🦌 *{who}* is flying like Rudolph — just interviewed a 5-star candidate! ⭐",
    "✨ ¡Crack! *{who}* just spotted a 5-star candidate — Christmas came early 🎄",
]
XMAS_QUAL = [
    "🎄 *{who}* just hit *{n} qualified* candidates today! ¡Ho ho ho!",
    "🎁 *{who}*: *{n} qualified* today — ¡qué regalazo!",
    "🎅 ¡Eso es! *{who}* is at *{n} qualified* today — straight to Santa's nice list",
    "✨ *{n} qualified* today for *{who}* — ¡brillando como el arbolito! 🎄",
]


# NEW YEAR'S WEEK (Eve 12/3): Dec 26 - Jan 1, same idea, its own twins.
NY_MORNING = [
    "🥂 ¡Buenos días, team! Last week of the year — let's close it with a bang 💥",
    "🎆 ¡Buen día, equipo! One more push before the new year — let's rock today's interviews 🎤",
    "✨ Good morning, ¡cracks! Let's find the first great reps of the new year today 🚀",
    "🗓️ ¡Buen día! Year-end energy: tranqui, con buena onda, one interview at a time 😊",
]
NY_RECORDING = [
    "🎥🥂 Friendly reminder: Don't forget to record every interview — ¡cerremos el año prolijos!",
    "🎥 Don't forget to record and upload your interviews — ¡feliz fin de año, team! 🎆",
]
NY_ALL_IN_ONE = [
    "🥂 ¡Brindemos por un gran cierre de año! And Don't forget to record 🎥",
    "🎆 ¡Con todo, equipo! Last interviews of the year — no se olviden de grabar 🎥",
    "✨ New year, new stars ⭐ ¡Arrancamos! No se olviden de grabar 🎥",
]
NY_FRIDAY = [
    "🎆 TGIF! Last Friday of the year, ¡a cerrarlo con todo! No se olviden de grabar 🎥",
]
# Jan 1 is a day off (Eve 12/3): nothing posts on it. Lucy greets the team at
# MIDNIGHT ARGENTINA (00:00 ART = 21:00 CT the night before), once each:
# Christmas (12/25 -- family time, nothing religious, Eve 12/3) and New Year.
DAYS_OFF = {(12, 25), (1, 1)}       # Eve 12/3: nobody works either day
# Morning of the last workday before each day off (Eve 12/3: "holiday weekend"
# only makes sense right before the holiday).
HOLIDAY_EVE = {
    (12, 24): "🎅 ¡Último día antes de Navidad! Finish strong and go enjoy the holiday weekend — "
              "Don't forget to record 🎥",
    (12, 31): "🥂 ¡Último día del año! Finish strong and enjoy the long weekend — "
              "Don't forget to record 🎥",
}
XMAS_GREETING = (
    "🎄✨ ¡FELIZ NAVIDAD, team! Merry Christmas! 🎁\n"
    "Hoy es para desconectar y disfrutar con la familia y la gente que quieren 💜 "
    "¡A comer rico, abrazarse mucho y pasarla lindo! 🥂"
)
# Megan 2026-12-30: the recruiters get the same midnight message the sales
# channels do (automations/new_year_post), "but that team isn't doing sales so
# we'd need to adapt" -- interviews, candidates and sheets instead of doors and
# the board. She approves every word. Before this it was Eve's 12/3 greeting:
# "Gracias por todo lo que dieron este año -- every interview, every star,
# every qualified candidate. ¡Que el {year} venga con todo! Rest up, enjoy,
# and see you back on Monday". "FELIZ AÑO NUEVO" has to stay in it: that is
# how a second Lucy knows it already went out (MARK["newyear"]).
# Megan 12/30, on the English draft: "post it all in spanish for them" -- this
# ONE message is whole sentences of Spanish on her say-so; Lucy's everyday
# lines here stay English with Spanish phrases.
NEW_YEAR_GREETING = (
    "🎆 *¡FELIZ AÑO NUEVO, equipo!* 🎆\n"
    "\n"
    "Antes de que se vaya el {old}, les digo la verdad: *los quiero un montón.* "
    "Sí, incluso cuando los persigo para que graben 🎥❤️\n"
    "\n"
    "Los veo a cada uno de ustedes. Cada entrevista, cada candidato en el que "
    "creyeron, cada vez que alguien no se presentó y siguieron con el próximo. "
    "Les insisto con las planillas porque creo en ustedes. Cada estrella que "
    "encontraron este año me llenó de orgullo ⭐\n"
    "\n"
    "El crecimiento que tuvimos en {old} no fue casualidad. Cada rep que hoy está "
    "en la calle empezó con un \"sí\" de ustedes. Esto lo construyeron juntos, y "
    "yo lo vi todo desde la primera fila 👀\n"
    "\n"
    "El {year} va a ser nuestro mejor año. *10X PBNS* 🚀 Voy a estar acá, "
    "alentando más fuerte que nadie. Y sí, sigo mirando las planillas.\n"
    "\n"
    "Gracias por todo. Estoy muy agradecida por cada uno de ustedes ❤️❤️❤️\n"
    "\n"
    "Ahora a disfrutar la noche, ¡cracks! Descansen 💜\n"
    "\n"
    "Con todo mi cariño,\n"
    "Lucy"
)
NY_CLOSERS = [
    "¡Qué manera de cerrar el año! 🥂", "Cheers to you, ¡cracks! 🥂", "¡Feliz fin de año, equipo! 🎆",
    "Ending the year on top, ¡bravo! 🏆", "¡Brindamos por ustedes! 🍾",
]
NY_LIVE = [
    "🎆 *{who}* just found a 5-star candidate — ¡fuegos artificiales! ⭐",
    "🥂 ¡Salud! *{who}* just interviewed a 5-star candidate ⭐",
    "🍾 Pop the champagne — *{who}* just found a 5-star candidate! ⭐",
    "✨ ¡Mirá eso! *{who}* is ending the year with a 5-star candidate ⭐",
]
NY_QUAL = [
    "🎆 *{who}* just hit *{n} qualified* candidates today! ¡Qué cierre de año!",
    "🥂 *{who}*: *{n} qualified* today — ¡salud!",
    "🍾 ¡Eso es! *{who}* is at *{n} qualified* today — finishing the year strong",
]
NY_SHEET = [
    "🥂 Don't take open rows into the new year 😉 ¡Cierren todas sus planillas! Qualify on every "
    "interview + stars on every qualified candidate. Please close them before you log off today 📝",
    "🎆 New year's resolution: ARS 100% complete before you log off today 📝 ¡Cierren sus planillas, porfa!",
]


# THE REST OF THE YEAR'S SEASONS (Megan 2026-12-30): "lucy is also in the ARS
# recruiting chat channel -- we should adopt the same holiday verbiage for it
# ... but that team isn't doing sales so we'd need to adapt". Same seasons and
# dates as the sales rooms (automations/shared/sale_hype.py), about interviews,
# candidates, stars and sheets instead of doors and the board. No March
# Madness here: US college basketball means nothing to a team in Argentina.
# Like Christmas, these MIX into the usual lines (season_pool), they don't
# replace them. She approves every line; the ones she cut stay cut. Rules the
# posting code relies on: recording / all-in-one / Friday lines carry a MARK
# phrase, a 5-star line says "a 5-star candidate" with {who}, a qualified
# line has {who} and {n}. No drinks, and Lucy talks TO them.
# Megan marked all 70 on her checklist 2026-12-30: 69 kept, 1 cut ("New year,
# same cracks"). A NEW line goes to her first; turn this off to hold them all.
SEASONS_APPROVED = True
SEASONS = {
    "new_year_week": {      # Jan 2 - 7
        "morning": [
            "🎆 ¡Feliz año, team! First interviews of the year. I missed you, ¡dale! 💜",
            "☀️ Good morning, ¡cracks! My resolution: brag about this team every single day 📣",
        ],
        "recording": ["🎥 Friendly reminder: resolution number one is hitting record 😉 ¡Gracias, team!"],
        "all_in_one": ["🎆 ¡Arrancamos el año! Camera ready, mate ready. Don't forget to record 🎥"],
        "friday": ["🎉 First TGIF of the year! ¡A cerrarla con todo! No se olviden de grabar 🎥"],
        "closers": ["¡Qué manera de arrancar el año! 🎆"],
        "live": [
            "🎆 *{who}* just found a 5-star candidate — ¡el año arranca con todo! ⭐",
            "⭐ New year, new stars: *{who}* just interviewed a 5-star candidate 🌟",
        ],
        "qual": [
            "🎆 *{who}* is at *{n} qualified* today — ¡así se arranca el año!",
            "🚀 *{n} qualified* today for *{who}*. Lucy's first favorite of the year 💜",
        ],
        "sheet": [
            "📝 New year, clean sheets ✨ Please close your ARS before you log off today: result on "
            "every interview + stars on every qualified candidate. ¡Gracias! 🙏",
        ],
    },
    "january": {            # Jan 8 - 31
        "morning": [
            "☀️ ¡Buen día, team! January is for building. One great interview at a time 🧱",
            "☀️ Good morning, ¡cracks! The new year energy is still on. Let's find today's stars ⭐",
        ],
        "recording": ["🎥 Friendly reminder: the best habit of the year is hitting record 😉 ¡Porfa, team!"],
        "all_in_one": ["💪 ¡Con todo, equipo! Fresh year, fresh candidates. Don't forget to record 🎥"],
        "friday": ["🎉 TGIF, team! Another strong January week. ¡Último empujón! No se olviden de grabar 🎥"],
        "closers": ["¡Así se arranca el año! 🚀", "Lucy's proud. Just saying 💜"],
        "live": [
            "⭐ *{who}* just found a 5-star candidate — ¡enero arrancó con todo! 🚀",
            "🌟 Another star for the new year: *{who}* just interviewed a 5-star candidate ⭐",
        ],
        "qual": [
            "🚀 *{who}* is at *{n} qualified* today — ¡qué arranque de año!",
            "💪 *{n} qualified* today for *{who}*. Lucy's keeping score, and it's looking good 👀",
        ],
    },
    "valentines": {         # Feb 1 - 14
        "morning": [
            "💘 ¡Buen día, team! Lucy's looking for a valentine. Hint: it's whoever finds a star today ⭐",
            "❤️ Good morning, ¡cracks! Go fall in love with a great candidate today 💌",
        ],
        "recording": ["🎥💘 Friendly reminder: Lucy loves a recorded interview. Record every one, ¡porfa!"],
        "all_in_one": ["💌 ¡Arrancamos con amor! Be my valentine and Don't forget to record 🎥"],
        "friday": ["💘 TGIF, team! ¡Último empujón, con mucho amor! No se olviden de grabar 🎥"],
        "closers": ["Lucy's valentines, all of you ❤️", "¡Los quiero, equipo! 💘"],
        "live": [
            "💘 *{who}* just found a 5-star candidate — Lucy's valentine today ⭐",
            "❤️ Love at first interview: *{who}* just found a 5-star candidate ⭐",
        ],
        "qual": [
            "💘 *{who}* is at *{n} qualified* today — ¡qué amor de día!",
            "❤️ *{n} qualified* today for *{who}*. Lucy's heart is full 💌",
        ],
        "sheet": [
            "💌 Show your sheet some love before you log off today: result on every interview + "
            "stars on every qualified candidate. ¡Gracias! 📝",
        ],
    },
    "st_patricks": {        # Mar 1 - 17
        "morning": [
            "🍀 ¡Buen día, team! Feeling lucky? Lucy is. Let's find some gold today ⭐",
            "☘️ Good morning, ¡cracks! This team doesn't need luck. ¡Dale! 💪",
        ],
        "recording": ["🎥🍀 Friendly reminder: don't leave it to luck. Record every interview, ¡porfa!"],
        "all_in_one": ["🍀 ¡Suerte, equipo! (You won't need it.) Don't forget to record 🎥"],
        "friday": ["☘️ TGIF, team! ¡Viernes con suerte! Finish strong. No se olviden de grabar 🎥"],
        "closers": ["Pure gold, ¡equipo! 🍀", "Not luck. Just you 💚"],
        "live": [
            "🍀 *{who}* just found a 5-star candidate — ¡oro puro! ⭐",
            "🌈 Pot of gold: *{who}* just interviewed a 5-star candidate ⭐",
        ],
        "qual": [
            "🍀 *{who}* is at *{n} qualified* today. That's not luck, ¡crack!",
            "💚 *{n} qualified* today for *{who}*. Lucy's lucky charm 🍀",
        ],
        "sheet": [
            "🍀 Don't leave your sheet to luck: result on every interview + stars on every "
            "qualified candidate before you log off today. ¡Gracias! 📝",
        ],
    },
    "easter": {             # the Thursday before Easter through Easter Sunday
        "morning": [
            "🐣 ¡Buen día, team! Egg hunt today: the stars are hiding in your interviews ⭐",
            "🐇 Good morning, ¡cracks! Lucy's looking for the white rabbit. Help me find it? 👀",
        ],
        "recording": ["🎥🐰 Friendly reminder: record every interview before you hop to the next one, ¡porfa!"],
        "all_in_one": ["🥚 ¡Felices Pascuas, equipo! Save Lucy a huevo de chocolate. And Don't forget to record 🎥"],
        "friday": ["🐣 TGIF, team! ¡Felices Pascuas! Finish strong and enjoy the weekend. "
                   "No se olviden de grabar 🎥"],
        "closers": ["¡Felices Pascuas, equipo! 🐣", "Sweeter than a huevo de Pascua 🍫💜"],
        "live": [
            "🐇 Found the white rabbit: *{who}* just interviewed a 5-star candidate ⭐",
            "🥚 Golden egg! *{who}* just found a 5-star candidate ⭐",
        ],
        "qual": [
            "🧺 *{who}* is at *{n} qualified* today. The basket's filling up!",
            "🐣 *{n} qualified* today for *{who}*, ¡qué canasta! 🧺",
        ],
    },
    "april_fools": {        # Apr 1
        "morning": ["😜 ¡Buen día, team! No interviews today, everybody go home. April Fools! "
                    "¡Dale, a entrevistar! 🎤"],
        "recording": ["🎥 Friendly reminder, and this one's not a joke: record every interview today 😉"],
        "all_in_one": ["😜 Lucy's taking the day off. April Fools! I'm right here. Don't forget to record 🎥"],
        "closers": ["No joke, ¡qué equipo! 😄"],
        "live": ["⭐ Not an April Fools joke: *{who}* just found a 5-star candidate 👀"],
        "qual": ["😄 No joke: *{who}* is at *{n} qualified* today"],
    },
    "cinco_de_mayo": {      # May 5
        "morning": ["🌮 ¡Feliz Cinco de Mayo, team! Lucy's saving a taco for everyone who finds a star today ⭐"],
        "recording": ["🎥🌮 Friendly reminder: record every interview. Lucy's holding your tacos till you do 😉"],
        "all_in_one": ["🎉 ¡Cinco de Mayo! Tacos with Lucy after the interviews. Don't forget to record 🎥"],
        "closers": ["Tacos with Lucy, ¡se los ganaron! 🌮"],
        "live": ["🌮 *{who}* just found a 5-star candidate — Lucy's saving you a taco ⭐"],
        "qual": ["🎉 *{who}* is at *{n} qualified* today, ¡fiesta! 🌮"],
    },
}


def season_name(D: dt.date):
    """Which of SEASONS is on for day D, or None. The dates are the sales
    rooms' own (sale_hype), so the two never drift apart."""
    from automations.shared import sale_hype as H
    m, d = D.month, D.day
    if m == 1:
        if d == 1:
            return None                     # Jan 1 is NY_POOLS' (and a day off)
        return "new_year_week" if d <= H.NEW_YEAR_LAST_DAY else "january"
    if m == 2 and d <= 14:
        return "valentines"
    if m == 3 and d <= 17:
        return "st_patricks"
    if 0 <= (H._easter(D.year) - dt.date(D.year, m, d)).days <= 3:
        return "easter"                     # before April Fools': some years they meet
    if (m, d) == (4, 1):
        return "april_fools"
    if (m, d) == (5, 5):
        return "cinco_de_mayo"
    return None


def is_newyear(D: dt.date) -> bool:
    return (D.month, D.day) >= (12, 26) or (D.month, D.day) == (1, 1)


def is_xmas(D: dt.date) -> bool:
    return XMAS_FROM <= (D.month, D.day) <= XMAS_TO


def season_pool(pool: list, D: dt.date) -> list:
    """Holiday seasons MIX their lines into the usual ones (Eve 12/3: not every
    post has to be Christmas / New Year)."""
    if is_xmas(D):
        return pool + XMAS_POOLS.get(id(pool), [])
    if is_newyear(D):
        return pool + NY_POOLS.get(id(pool), [])
    name = season_name(D) if SEASONS_APPROVED else None
    if name:
        return pool + SEASONS[name].get(SEASON_KEYS.get(id(pool), ""), [])
    return pool


def pick(pool: list, D: dt.date, salt: int = 0) -> str:
    pool = season_pool(pool, D)
    return pool[(D.toordinal() + salt) % len(pool)]


# First 2 workdays after Christmas (Eve 12/3): everyone is still full and a bit
# scattered -- laugh about it together, positive reinforcement + bonding.
AFTER_XMAS_MORNING = [
    "🍗🍰 ¡Buenos días, team! ¿Quién sigue rodando de tanto vitel toné y pan dulce? 🙋 "
    "Totally normal to feel a little slow today — de a poquito y juntos we get back in rhythm 💜 "
    "No se olviden de grabar 🎥",
    "🥘 ¡Volvimos! Still digesting the holidays? Same here 😅 Hoy vamos tranqui, one interview at "
    "a time, y nos damos una mano entre todos 🤝 Don't forget to record 🎥",
]
AFTER_XMAS_CLOSERS = [
    "Full bellies and still crushing it — ¡qué equipo! 🍰💜",
    "Entre turrones y sobremesas, you showed up for each other. ¡Gracias, team! 🤝🎄",
]


def after_xmas_index(D: dt.date):
    """0 / 1 on the first / second workday after 12/25, else None."""
    d, n = dt.date(D.year, 12, 25), 0
    while n < 2:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and (d.month, d.day) not in DAYS_OFF:
            if d == D:
                return n
            n += 1
    return None


def morning_message(D: dt.date) -> str:
    """Mon-Fri morning, before interviews start: pep talk + recording reminder.
    Fridays: a TGIF line. Other days alternate the classic two-liner with an
    all-in-one line (greeting + recording together) -- Eve 12/3."""
    i = after_xmas_index(D)
    if i is not None:
        return AFTER_XMAS_MORNING[i]
    if (D.month, D.day) in HOLIDAY_EVE:
        return HOLIDAY_EVE[(D.month, D.day)]
    if D.weekday() == 4:
        return pick(FRIDAY_MORNING, D)
    if D.toordinal() % 2:
        return pick(MORNING_ALL_IN_ONE, D)
    return pick(MORNING, D) + "\n" + pick(RECORDING_LINES, D, 1)


def last_workday(today: dt.date) -> dt.date:
    d = today - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


LATE_MORNING_HOUR = 10      # after 10 AM CT interviews have started: no pep talk, reminder only (Eve 12/2)


def _ct_now() -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Chicago"))
    except Exception:  # noqa: BLE001 -- no tz database: the minis run on CT anyway
        return dt.datetime.now()


def _art_now() -> dt.datetime:
    """Argentina time (no DST): the New Year greeting fires at their midnight."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires"))
    except Exception:  # noqa: BLE001 -- no tz database: ART = UTC-3 all year
        return dt.datetime.utcnow() - dt.timedelta(hours=3)


def greeting_for(now_art: dt.datetime):
    """(key, text) in the first 3 hours of 12/25 or 1/1 in Argentina
    (= 9 PM-midnight CT the night before), else None."""
    if now_art.hour >= 3:
        return None
    md = (now_art.month, now_art.day)
    if md == (12, 25):
        return "xmas", XMAS_GREETING
    if md == (1, 1):
        return "newyear", NEW_YEAR_GREETING.format(year=now_art.year, old=now_art.year - 1)
    return None


def new_year_window(now_art: dt.datetime) -> bool:
    g = greeting_for(now_art)
    return bool(g) and g[0] == "newyear"


# HOLIDAY POSTS (Megan 12/3: "for the next month ... random little Lucy posts
# -- maybe she's singing popular Argentinian Christmas songs or saying funny
# things about people on Zoom looking for jobs near the holidays"). ONE short
# post a workday, NO @channel, at a different afternoon time each day.
# Lucy SINGS (Megan 12/3: 'like "Fa la la la la... let's close these
# interviews" or something funny'): twists on carols that are centuries old
# and public domain -- Deck the Halls, Jingle Bells, Silent Night / Noche de
# paz, Joy to the World, O Come All Ye Faithful, We Wish You a Merry
# Christmas, Auld Lang Syne, the villancicos Campana sobre campana and Los
# peces en el río. NEVER a line from a modern, copyrighted song (Feliz
# Navidad, Rudolph, Mariah...).
# Candidate jokes stay warm -- never making fun of anyone who's interviewing.
HOLIDAY_FROM, HOLIDAY_TO = dt.date(2026, 12, 4), dt.date(2027, 1, 2)
HOLIDAY_SLOTS = [(h, m) for h in (13, 14, 15, 16) for m in (0, 15, 30, 45)
                 if (13, 30) <= (h, m) <= (16, 0)]   # Eve 12/21: 1 h before the 5 PM close
HOLIDAY_XMAS = [
    "🎶 Fa la la la la… let's close these interviews 🎄",
    "🎶 Jingle bells, jingle bells… book that 2nd round all the way 🔔",
    "🎶 We wish you a merry Christmas… and a 5-star candidate 🎁",
    "🎶 Deck the halls with qualified candidates, fa la la la la, la la la la 🎄",
    "🎶 Silent night… except for the candidate who forgot to mute 🔇",
    "🎶 Joy to the world, the 2nd round showed up! 🙌",
    "🎶 Campana sobre campana… y sobre campana, ¡un 5 estrellas! ⭐",
    "🎶 Pero mirá cómo bookean los recruiters en Zoom… 🐟",
    "🎶 Jingle bells, jingle bells… you're on mute again 🔇",
    "🎶 Fa la la la la… one more Zoom and then pan dulce 🍞",
    "🎶 Noche de paz, noche de amor… y planillas cerradas a las 5 📝",
    "🎶 Dashing through the Zooms, with the ring light on full glow 💡",
    "🎶 O come all ye candidates, joyful and qualified ⭐",
    "☀️ Fun fact for the US offices: our Christmas is 35°, pileta y sidra. Theirs is snow and sweaters. ¿Quién gana? 😎",
    "🎅 New holiday trend: candidates showing up to Zoom in a Santa hat. Respect 🎄",
    "🎁 Job hunting in December takes guts. Those candidates are real go-getters, treat them like a gift 🎁",
    "🍞 Quick question from Lucy: ¿cuánto pan dulce llevan esta semana? Lucy is at 3 and not stopping 🤫",
    "🍞 Candidate: \"Can I start after the holidays?\" Lucy: \"Can I finish this pan dulce first?\" 😂",
    "🎁 Amigo invisible ideas: a ring light, a better mic, a mute button that actually works 🎤",
]
HOLIDAY_NY = [
    "🎶 Fa la la la la… last Zooms of the year! 🎆",
    "🎶 Should old candidates be forgot? Never. We follow up 📞",
    "🥂 Lucy's resolution for {year}: fewer \"you're on mute\", more 5-stars ⭐",
    "🍾 Sidra in the fridge, Zooms on the calendar. {year}, here we come 🎆",
    "😌 \"Año nuevo, vida nueva\": every candidate this week is living it. Let's help them get there 💜",
    "🎇 Candidates interviewing between Christmas and New Year's? That's commitment. Lucy salutes them 🫡",
    "🗓️ New calendar, same crack team. Lucy is ready for {year} if you are 💪",
]


def holiday_slot(D: dt.date):
    """This day's posting time (CT): a different afternoon slot each day."""
    import random
    return HOLIDAY_SLOTS[random.Random(f"holiday-slot-{D.isoformat()}").randrange(len(HOLIDAY_SLOTS))]


def holiday_line(D: dt.date) -> str:
    """Christmas lines through 12/24, New Year's after; no repeats all season."""
    ny = (D.month, D.day) >= (12, 26) or D.month == 1
    pool = HOLIDAY_NY if ny else HOLIDAY_XMAS
    d = dt.date(HOLIDAY_FROM.year, 12, 26) if ny else HOLIDAY_FROM
    k = 0                                       # posting days before D in this set
    while d < D:
        k += d.weekday() < 5 and (d.month, d.day) not in DAYS_OFF
        d += dt.timedelta(days=1)
    return wellness_line(D, pool, seed="holiday-ny" if ny else "holiday-xmas", k=k).format(
        year=HOLIDAY_TO.year)


def _mark_words(line: str) -> str:
    """First words of a line, emoji-free (Slack hands emoji back as :codes:)."""
    return r"\W+".join(re.escape(w) for w in re.findall(r"\w+", line)[:4])


TAG = "<!channel>"          # Camila 12/2: tag the channel so everyone gets notified
MARK = {"wellness": "take a break|tomate un break|take 5|break time",
        "newyear": "FELIZ AÑO NUEVO", "xmas": "FELIZ NAVIDAD",
        "morning": "Friendly reminder|Don't forget to record|Record every interview|no se olviden de grabar",
        "recording": "Friendly reminder|Don't forget to record|Record every interview",
        "evening": "qualified retention in the green|showed up retention —",
        "icebreaker": "Pregunta del día|Encuesta del día|Foto de la semana|Pregunta de la semana",
        "holiday": "|".join(_mark_words(l.format(year=HOLIDAY_TO.year)) for l in HOLIDAY_XMAS + HOLIDAY_NY)}


def already_posted(cl, channel: str, mode: str, D: dt.date) -> bool:
    """True if Lucy already posted this mode today in the channel. The schedule
    can fire on any Lucy, and a hand rerun on another one must not double it."""
    import re
    import time
    start = dt.datetime.combine(D, dt.time(0)).timestamp()
    try:
        hist = cl.conversations_history(channel=channel, oldest=str(start), limit=100)
    except Exception as exc:  # noqa: BLE001 -- can't read: better to post than to stay silent
        print(f"  (could not read channel history: {exc}; posting anyway)")
        return False
    me = cl.auth_test()["user_id"]
    pat = re.compile(MARK[mode], re.I)
    for m in hist.get("messages", []):
        if m.get("user") == me and pat.search(m.get("text", "")):
            return True
    return False


def post(mode: str, data, D: dt.date, channel: str, force: bool = False,
         first_line: str = "") -> None:
    from automations.shared.slack_metrics_post import _client
    cl = _client()
    if not force and already_posted(cl, channel, mode, D):
        print(f"{mode}: already posted today in {channel} — skipping")
        return
    if mode == "icebreaker":                    # Camila 12/3: @channel, 1 a day
        text, emojis = icebreaker(D)
        r = cl.chat_postMessage(channel=channel, text=text)
        for e in emojis:                         # Lucy seeds the 3 votes
            try:
                cl.reactions_add(channel=channel, timestamp=r["ts"], name=e)
            except Exception as exc:  # noqa: BLE001 -- a missing emoji never kills the post
                print(f"  icebreaker: couldn't add :{e}: ({exc})")
        print(f"icebreaker: posted to {channel}")
        return
    if mode == "holiday":                       # Megan 12/3: no @channel, just Lucy being Lucy
        cl.chat_postMessage(channel=channel, text=holiday_line(D))
        print(f"holiday: posted to {channel}")
        return
    if mode == "wellness":                      # Eve 12/4 (option A): the break IS tagged
        line = pick_wellness(D, wellness_history(cl, channel, D))
        cl.chat_postMessage(channel=channel, text=f"{TAG} {line}")
        print(f"wellness: posted to {channel}")
        return
    if mode in ("morning", "recording"):
        text = f"{TAG} " + (morning_message(D) if mode == "morning"
                            else pick(RECORDING_LINES, D, 1))
        if D.weekday() == 0:                       # Megan 12/3: last week's bonuses
            try:
                line = last_week_bonus_line((data or pull_rows())["rows"], D)
            except Exception as exc:  # noqa: BLE001 -- never let it block the morning post
                print(f"  bonus line skipped: {exc}")
                line = None
            if line:
                text += "\n" + line
        cl.chat_postMessage(channel=channel, text=text)
        print(f"morning: posted to {channel}")
        return
    msgs = build(data, D)
    if not msgs:
        print("evening: no interviews graded today — nothing to post")
        return
    if first_line:                              # the comeback line opens the close
        msgs = [first_line] + msgs
    blocks = to_blocks(msgs)
    blocks[0]["text"]["text"] = f"{TAG} " + blocks[0]["text"]["text"]
    res = cl.chat_postMessage(channel=channel, text=f"{TAG} " + "\n\n".join(msgs), blocks=blocks)
    who = names_reply(data, D)
    if who and res.get("ts"):
        cl.chat_postMessage(channel=channel, thread_ts=res["ts"], text="\n\n".join(who),
                            blocks=to_blocks(who))
    reminder = sheet_reminder(data, D)
    if reminder:
        # Eve 12/4: the open-rows reminder tags the channel too
        cl.chat_postMessage(channel=channel, text=f"{TAG} {reminder}")
    print(f"evening: posted to {channel}" + (" + sheet reminder" if reminder else ""))


# THE REAL CLOCK = deploy/com.alphalete.recruiter-shoutouts.plist on ONE Lucy
# (Lucy 3), firing at :00, :15, :20, :30, :45 and :50 of every hour on the local clock. --scheduled
# decides from the CENTRAL time, so the Mac's own zone doesn't matter:
#   7:50-11:19 CT -> morning (after 10 it is the recording reminder only)
#   11:20-11:59 CT -> wellness (interviewers' break; launchd also fires at :20)
#   12:20-12:59 CT -> icebreaker (question / poll, from 12/4; launchd fires at :20)
#   17:00-19:59 CT -> end of day
# once per mode per day (flag file + the channel check). Mon-Fri only.
# output/recruiter_shoutouts/PAUSED stops both.
STATE = ROOT / "output" / "recruiter_shoutouts"
PAUSED = STATE / "PAUSED"
# Recruiters' birthdays (automations/recruiter_birthdays) ride on the morning pass.
# ON since 12/3 (Eve: "si, prendelo").
BIRTHDAYS_ON = True


def scheduled_mode(now_ct: dt.datetime):
    if now_ct.weekday() >= 5:
        return None
    hm = (now_ct.hour, now_ct.minute)
    if (7, 50) <= hm < (11, 20):    # 7:50 CT (Eve 12/4; was 8:15)
        return "morning"
    if (11, 20) <= hm < (12, 0):
        return "wellness"
    if (12, 20) <= hm < (13, 0) and now_ct.date() >= ICE_FROM:
        return "icebreaker"
    if HOLIDAY_FROM <= now_ct.date() <= HOLIDAY_TO and holiday_slot(now_ct.date()) <= hm < (17, 0):
        return "holiday"
    if (17, 0) <= hm < (20, 0):
        return "evening"
    return None


def live_window(now_ct: dt.datetime) -> bool:
    """LIVE 5-star announcements (Eve 12/2): every 15-min pass, 8:15 AM to 5 PM
    CT, Mon-Fri. After 5 the wrap-up line in the evening post covers the rest."""
    # Every 15 min again (Megan 12/3: "I want more real time recognition" --
    # smaller posts closer to the moment, not a pile every half hour). The
    # agent fires at :00 :15 :30 :45 (+ :20 for the break / ice breaker,
    # which live skips). Starts 8:30 so the 7:50 morning post stands alone.
    # Megan picked option A (Eve 12/4): every 20 min -> the :00 :20 :40 fires.
    # Camila 12/10: "muy juntos, nadie les da bola" -> every 40 min from 8:40
    # (8:40 9:20 10:00 10:40 ... 16:40), still on the :00 :20 :40 fires.
    # Eve 12/21: every post in the channel at least 1 hour apart. Fixed
    # slots, an hour after each other and an hour clear of the fixed posts
    # (7:50 morning, 11:20 break, 12:20 ice breaker, 5 PM close). 10:50 and
    # 16:20 are dropped: they'd land 30-40 min before the break / the close.
    # Holiday season: a slot within an hour of that day's holiday post is
    # skipped too. All slots are on existing launchd fires (:20 / :50).
    if now_ct.weekday() >= 5:
        return False
    hm = now_ct.hour * 60 + now_ct.minute
    slot = next((h * 60 + m for h, m in LIVE_SLOTS if 0 <= hm - (h * 60 + m) < 5), None)
    if slot is None:
        return False
    D = now_ct.date()
    if HOLIDAY_FROM <= D <= HOLIDAY_TO:
        hh, hmn = holiday_slot(D)
        if abs(slot - (hh * 60 + hmn)) < 60:
            return False
    return True


LIVE_SLOTS = [(8, 50), (9, 50), (13, 20), (14, 20), (15, 20)]   # CT (Eve 12/21: 1 h apart)
# Camila 12/10: no 5-star lines in the live posts ("no depende de ellos" --
# the candidate's rating isn't the recruiter's doing). The rows are still
# recorded as seen, so turning it back on never dumps the day. The 5 PM
# wrap-up keeps its count.
LIVE_FIVE_STARS = False


LIVE_LINES = [
    "🎤 Britney escribió 'Oops!... I Did It Again', pero *{who}* la resignificó: ¡otra 5 estrellas! ⭐",
    "⭐ *{who}* just interviewed a 5-star candidate! 👀",
    "⭐ ¡Mirá eso! *{who}* just found a 5-star candidate 🌟",
    "⭐ 5-star alert! *{who}* — ¡qué ojo! 👀",
    "⭐ *{who}* just landed a 5-star interview, ¡bravo! 👏",
    "🔥 *{who}* is on fire — just interviewed a 5-star candidate! ⭐",
    "⭐ ¡Golazo! *{who}* just found a 5-star candidate ⚽",
    "💎 Hidden gem alert! *{who}* just interviewed a 5-star candidate ⭐",
    "⭐ ¡Crack! *{who}* just spotted a 5-star candidate 🙌",
    "🚀 *{who}* keeps raising the bar — a 5-star candidate just came through! ⭐",
    "⭐ ¡Eso es! *{who}* just interviewed a 5-star candidate 💪",
    "🕺 ¡Pero qué cancheeer! *{who}* just interviewed a 5-star candidate ⭐",
    "⭐ *{who}* just brought a 5-star candidate — in da house! 🏠",
    "🌠 ¡Barrilete cósmico! *{who}* just found a 5-star candidate ⭐",
    "⭐ *{who}* just interviewed a 5-star candidate — solo te falta cerrar el estadio, los genios hacen eso 🏟️",
    "⭐ *{who}* is THE ONE! Just interviewed a 5-star candidate 🙌",
    "⭐ *{who}* just found a 5-star candidate. {El} que puede, puede; {el} que no, critica 👑",   # Eve 12/3
    # Megan 12/3: they interview on Zoom all day -- make the chat fun, build culture
    "🎥 *{who}*'s Zoom room just produced a 5-star candidate ⭐",
    "⭐ *{who}* just found a 5-star candidate — worth every \"can you hear me?\" today 😂",
    # Eve 12/4: Colombia + Honduras
    "😎 ¡Qué bacano! *{who}* just found a 5-star candidate ⭐",
    "🔥 ¡Qué macizo! *{who}* just interviewed a 5-star candidate ⭐",
    "🪩 Madonna said strike a pose! *{who}* just interviewed a 5-star candidate ⭐",   # Eve 12/4
    "🤝 ¡Eso, {alero}! *{who}* just found a 5-star candidate ⭐",   # Eve 12/7: alero/alera by SLAY_MEN
]


def five_star_keys(rows, D: dt.date) -> dict:
    """{row key: recruiter} for every 5-star row dated D. The key is office +
    recruiter + candidate, so the same candidate is announced once."""
    out = {}
    for r in rows:
        if _parse_date(r["date"]) == D and star(r["star"]) == 5 and r["name"].strip():
            out[f"{r['office']}|{_key(r['who'])}|{_key(r['name'])}"] = r["who"].strip()
    return out


# Eve 12/2: the movie quote goes out ONCE, the first time 2+ recruiters land in
# the same pass -- a test to see how the team takes it. This file on the Lucy
# holds the ISO week it last went out (max once a week each, Eve 12/3).
RAVIOLES_DONE = STATE / "ravioles-posted"
RAVIOLES = "🍝 Yo hago ravioles, ella hace ravioles 😂"
# Eve 12/3: a second one, same rule (once, the NEXT time 2+ land together
# after the ravioles one was used). Its own mark file.
PUCHERO_DONE = STATE / "puchero-posted"
PUCHERO = "Yo hago puchero, ella hace puchero 🍲"   # Eve 12/7: one phrase, never two glued
# Eve 12/3: NOT specials -- these rotate freely (no weekly cap). They close a
# 2+ recruiter message whenever no special is left this week.
EXTRA_QUOTES = [
    # NO FLAG EMOJIS in posts (Eve 12/4) -- only when the content itself is from
    # that country (e.g. the Soda Stereo poll option). Latin American references
    # so the whole team feels included: not everyone is Argentine.
    # Argentina, Colombia, Honduras and both, MIXED (Eve 12/4: so nobody feels
    # left out). Neutral, office-safe register only: NO berraquera, púchica,
    # mi llave, chimba, chilero, "¡Eso, catrachos!" (Eve 12/4). "parce" IS fine. Never name a nationality (colombiano, hondureño, catracho...): generic, so everyone feels part of it (Eve 12/4). Add freely, keep the mix.
    ("roll", "😎 See? That's just the way we roll!"),
    ("chevere", "🙌 ¡Qué chévere!"),
    ("vallenato", "🪗 ¡Eso merece un vallenato!"),
    ("calidad", "💯 ¡Qué calidad!"),
    ("imparables", "🚀 ¡Imparables!"),
    ("baleadas", "🌮 ¡Eso merece unas baleadas!"),
    ("esoparce", "🙌 ¡Eso, parce!"),
    ("golazo", "⚽ ¡Golazo de mitad de cancha!"),
    ("acordeon", "🪗 ¡Que suene el acordeón!"),
    ("lujo", "✨ ¡Eso está de lujo!"),
    ("sepasaron", "🙌 ¡Se pasaron!"),
    ("punta", "💃 ¡Que suene la punta!"),
    ("messi", "🐐 Messi estaría orgulloso"),
    ("nivel", "📈 ¡A otro nivel!"),
    ("arepitas", "🫓 ¡Hoy celebramos con arepitas!"),
    ("barbaro", "👏 ¡Qué bárbaro!"),
    ("rompiendo", "🔥 ¡La están rompiendo!"),
    ("park", "⚾ Knocked it out of the park!"),
    ("contoda", "💪 ¡Con toda, equipo!"),
    ("tinto", "☕ ¡Ese logro merece un buen tinto!"),
    ("dale", "🔥 ¡Dale con todo!"),
    ("equipazo", "💪 ¡Qué equipazo!"),
    ("baleadascasa", "🌮 ¡Hoy las baleadas van por cuenta de la casa!"),
    ("nivelparce", "🔝 ¡Qué nivel, parce!"),
    ("scaloneta", "⚽ ¡Pero la Scaloneta un poroto, mirá!"),     # Eve 12/3
    ("asisehace", "👏 ¡Así se hace!"),
    ("talento", "✨ ¡Puro talento!"),
    ("latam", "🌎 ¡Puro talento latinoamericano!"),
    ("bacano", "😎 ¡Qué bacano, equipo!"),
    ("contodoeq", "💪 ¡Con todo, equipo!"),
    ("energiatinto", "¡Con más energía que un buen tinto! ☕"),
    ("sumando", "📈 ¡A seguir sumando!"),
    ("bacanoparce", "😎 ¡Qué bacano, parce!"),
    ("esopues", "🙌 ¡Eso, pues!"),
    ("cafecitoparces", "☕ ¡A celebrar con un buen cafecito, mis parces!"),
    ("asimero", "🎯 ¡Así mero!"),
    ("cumbia", "💃 ¡Que suene la cumbia!"),
    ("ritmo", "🥁 ¡Con ese ritmo, quién los para!"),
    ("camello", "💼 ¡Qué buen camello!"),
    ("sopacaracol", "🎶 ¡Que suene Sopa de Caracol!"),
    ("macizo", "🔥 ¡Qué macizo, equipo!"),
    ("liga", "🏆 ¡Eso es jugar en otra liga!"),
    ("saborco", "💃 ¡Con todo el sabor latino!"),
    ("lucieronparceros", "🌟 ¡Se lucieron, parceros!"),
    ("lucieron", "🌟 ¡Se lucieron!"),
    ("orgullohn", "🌎 ¡Orgullo latino!"),
    ("buentrabajo", "👏 ¡Qué buen trabajo, pues!"),
    ("tremendo", "👏 ¡Tremendo trabajo!"),
    ("todaparce", "💪 ¡Con toda, parce!"),
    ("vamos", "🚀 ¡Vamos con toda!"),
    ("volando", "✈️ ¡Sigan así, que van volando!"),
    ("vanvolando", "🚀 ¡Van volando!"),
    ("notaeq", "🎶 ¡Qué nota de equipo!"),
    ("chivo", "😎 ¡Qué chivo! Va pues, sigan así"),
    ("pilas", "⚡ ¡Eso es estar pilas!"),
    ("niveleq", "🏆 ¡Qué nivel de equipo!"),
    ("vamosparceros", "🚀 ¡Vamos, parceros!"),
    ("maquina", "⚙️ ¡Una máquina!"),
    ("perronegro", "¡Vamo' a celebrarlo en perro negro! 💃"),   # Eve 12/7
    # Eve 12/7: alero/a + cuate, for more variety
    ("aleros", "🤝 ¡Así se hace, aleros!"),
    ("cuates", "🙌 ¡Bien ahí, cuates!"),
    ("cuatesnivel", "🔥 ¡Qué nivel, mis cuates!"),
    # Eve 12/8: more Argentine ones -- the mix had ~6 AR vs ~30 CO/CA
    ("capos", "👏 ¡Son unos capos!"),
    ("cracks", "⭐ ¡Qué cracks!"),
    ("joya", "🙌 ¡Joya, equipo!"),
    ("dediez", "🔟 ¡De diez!"),
    ("unamasa", "💪 ¡Son una masa!"),
    ("vamosquevamos", "🚀 ¡Vamos que vamos!"),
    ("afull", "⚡ ¡A full, equipo!"),
    ("bienahi", "👏 ¡Bien ahí, equipo!"),
    ("mate", "🧉 ¡Esto se festeja con unos mates!"),
    ("genios", "🧠 ¡Qué genios!"),
]

# Eve 12/8: "puros mensajes con muletillas hondureñas, ninguna argentina" --
# the closer was EXTRA_QUOTES[slot % 71] and most of the list is CO/CA. Now
# each pass takes the next REGION in REGION_CYCLE, then the next quote of that
# region: Argentina 2 of every 6, Colombia 1, Central America 1, neutral 2.
AR_KEYS = {"scaloneta", "messi", "barbaro", "rompiendo", "dale", "golazo", "capos",
           "cracks", "joya", "dediez", "unamasa", "vamosquevamos", "afull",
           "bienahi", "mate", "genios"}
CO_KEYS = {"chevere", "vallenato", "esoparce", "acordeon", "arepitas", "tinto",
           "nivelparce", "bacano", "energiatinto", "bacanoparce", "esopues",
           "cafecitoparces", "cumbia", "camello", "lucieronparceros", "todaparce",
           "vamosparceros", "pilas", "notaeq", "buentrabajo"}
CA_KEYS = {"aleros", "chivo", "macizo", "baleadas", "baleadascasa", "punta",
           "sopacaracol", "asimero", "cuates", "cuatesnivel", "perronegro"}
REGION_CYCLE = ("ar", "neutral", "co", "ar", "ca", "neutral")


def region_of(key: str) -> str:
    return ("ar" if key in AR_KEYS else "co" if key in CO_KEYS
            else "ca" if key in CA_KEYS else "neutral")


def mixed_quote(slot: int) -> str:
    """The closer for pass number `slot` (20-min passes): region by
    REGION_CYCLE, then that region's quotes in turn."""
    region = REGION_CYCLE[slot % len(REGION_CYCLE)]
    pool = [q for k, q in EXTRA_QUOTES if region_of(k) == region]
    pos = slot % len(REGION_CYCLE)
    turn = (slot // len(REGION_CYCLE)) * REGION_CYCLE.count(region) + REGION_CYCLE[:pos].count(region)
    return pool[turn % len(pool)]


# Eve 12/7: the Honduran / Salvadoran ones (no nationality named). On a day in
# HN_SV_DAYS one of them is sure to go out in a live post (appended if the
# post had no closer), so the team sees they're in it too. Once that day.
HN_SV_KEYS = ("aleros", "chivo", "macizo", "baleadas", "baleadascasa", "punta", "sopacaracol", "asimero")
HN_SV_DAYS = {dt.date(2026, 12, 7)}
HN_SV_DONE = "hn-sv-day"                 # file in STATE: the date it went out

# Eve 12/7: "¡Eso, catracha!" -- ONLY on a live post that names one of the two
# Hondurans on the team (first name as the ARS sheets write it), and NOT every
# time: at most once a week, and even then a coin flip per post.
CATRACHAS = {"carmen", "estefanny"}
CATRACHA_DONE = "catracha-week"          # file in STATE: the ISO week it last went out
CATRACHA_ODDS = 0.5


def hn_sv_quote(D: dt.date, salt: int = 0):
    """The day's forced Honduran/Salvadoran line, or None (not a forced day,
    or it already went out today)."""
    if D not in HN_SV_DAYS:
        return None
    if (STATE / HN_SV_DONE).exists() and (STATE / HN_SV_DONE).read_text(encoding="utf-8").strip() == D.isoformat():
        return None
    pool = [q for k, q in EXTRA_QUOTES if k in HN_SV_KEYS]
    return pool[(D.toordinal() + salt) % len(pool)]


def catracha_line(line: str, D: dt.date, roll: float, post: str = ""):
    """`line` with "¡Eso, catracha!" added when it names Carmen or Estefanny,
    the week's one hasn't gone out and the coin flip says yes. None otherwise."""
    used = (STATE / CATRACHA_DONE).read_text(encoding="utf-8").strip() if (STATE / CATRACHA_DONE).exists() else ""
    if used == _week_key(D) or roll >= CATRACHA_ODDS:
        return None
    names = {w.strip("*,:!.()").lower() for w in line.split()}
    hits = names & CATRACHAS
    if not hits:
        return None
    phrase = "¡Eso, catrachas!" if len(hits) > 1 else "¡Eso, catracha!"
    # Eve 12/8: ONE phrase per message -- "¡Eso, alera! ... ¡Eso, catracha!" was
    # two. If the line already has its own "¡...!", catracha takes its place;
    # if another line of the post has one, this post gets no catracha.
    if _PHRASE.search(line):
        return _PHRASE.sub(phrase, line, count=1)
    if post and _PHRASE.search(post):
        return None
    return add_closer(line, phrase)


_PHRASE = re.compile(r"¡[^!¡]*!")


def add_closer(line: str, closer: str) -> str:
    """`closer` at the end of `line`, same shape as the live closers: the
    line's own end emoji goes after the closer (one emoji, not two), and the
    line ends in "!" before it."""
    w = line.rstrip().split(" ")
    tail = w.pop() if len(w) > 1 and _is_emoji_token(w[-1]) else ""
    c = closer.split(" ")
    if tail and len(c) > 1 and _is_emoji_token(c[0]):
        c.pop(0)                                   # the closer's own emoji goes
    if tail and len(c) > 1 and _is_emoji_token(c[-1]):
        c.pop()
    if not tail and len(c) > 1 and _is_emoji_token(c[0]):
        c.append(c.pop(0))                         # its emoji at the END, never mid-line
    base = " ".join(w)
    base = base if base.endswith("!") else base.rstrip(".") + "!"
    return " ".join(x for x in (base, " ".join(c), tail) if x)


def _week_key(D: dt.date) -> str:
    y, w, _ = D.isocalendar()
    return f"{y}-W{w:02d}"


def next_quote(D: dt.date):
    """Eve 12/3: the quotes are part of the regular lines now, but each one
    at most ONCE A WEEK. Its mark file holds the week it last went out.
    Returns (mark file, quote) for the first one not used this week, or None."""
    wk = _week_key(D)
    for done, quote in ((RAVIOLES_DONE, RAVIOLES), (PUCHERO_DONE, PUCHERO)):
        used = done.read_text(encoding="utf-8").strip() if done.exists() else ""
        if used != wk:
            return done, quote
    return None


# LIVE MILESTONES (Megan 12/2: "consistent uplifts throughout the day instead
# of a mass thing at the end"). Only COUNTS that can't go down are announced
# live -- a % can drop 10 min later when more interviews load, a "5 qualified
# today" stays true. Percentages stay in the 5 PM post (Eve 12/2).
QUAL_STEPS = (10, 15, 20, 25, 30)          # qualified today, per recruiter (5 out, Camila 12/4: "no es un logro"; 3 out, Eve 12/4)
TEAM_STEPS = (250, 500)                    # qualified today, whole team (Eve 12/3: 250 + 500 only)
QUAL_LINES = [
    "🙌 *{who}* just hit *{n} qualified* candidates today! ¡Grande!",
    "🔥 *{who}*: *{n} qualified* today and counting — ¡imparable!",
    "💪 ¡Eso es! *{who}* is at *{n} qualified* today",
    "🚀 *{who}* reached *{n} qualified* candidates today, ¡crack!",
    "👏 *{n} qualified* today for *{who}* — ¡bien ahí!",
    # Eve 12/3: more, short; a few more "special" ones are fine
    "*{who}* is at *{n} qualified* today. ¡Qué cancheeer! 🕺",
    "🌠 ¡Barrilete cósmico! *{who}* ya va *{n} qualified* today",
    "🏟️ *{who}*: *{n} qualified* today. Tenés que cerrar el estadio, solo los genios hacen eso",
    "🪢 *{who}* la tiene atada: *{n} qualified* today",
    "👀 Watch out for *{who}*, que ya llegó a *{n} qualified*!",
    "🦁 You roar, *{who}*! *{n} qualified* today",
    "SLAY {slay} *{who}*: *{n} qualified* today",
    # Eve 12/4: Colombia + Honduras
    "🎶 *{who}* ya va *{n} qualified* today. ¡De una, qué nota!",
    "😎 *{who}*: *{n} qualified* today. ¡Qué chivo!",
    "🎯 *{who}* no falla: *{n} qualified* y contando",
    "⚡ *{who}* está en modo turbo — *{n} qualified* today",
    "🔝 *{n} qualified* for *{who}* — ¡qué nivel!",
    "🏆 *{who}*: *{n} qualified* today, ¡de otro planeta! 🪐",
    "🧉 *{who}* ya va *{n} qualified*… ¡y sin despeinarse!",
    # Megan 12/3: Zoom life
    "🎥 *{who}*: *{n} qualified* today — that's a lot of \"you're on mute\" 😂",
    "💻 *{who}* is at *{n} qualified* today. Zoom fatigue? Never heard of it 😎",
    # Eve 12/3: {el} = el/la by SLAY_MEN
    "👑 *{who}*: *{n} qualified* today. {El} que puede, puede; {el} que no, critica",
    "🤝 *{who}*: *{n} qualified* today. ¡Bien ahí, {alero}!",   # Eve 12/7
]
# The SLAY line's emoji (Eve 12/3): 💅 for everyone, 🤠 for the two men on
# the team (Eve: "solo dos, Camilo Ovalle y Gonzalo"). Matched on the first name
# as the ARS sheets write it.
SLAY_MEN = {"camilo", "gonzalo"}


def slay_emoji(who: str) -> str:
    first = (who or "").strip().split(" ")[0].lower().strip(".")
    return "🤠" if first in SLAY_MEN else "💅"


def article(who: str) -> str:
    """el / la for the recruiter (Eve 12/3: the men are SLAY_MEN)."""
    first = (who or "").strip().split(" ")[0].lower().strip(".")
    return "el" if first in SLAY_MEN else "la"


def qual_line(who: str, n: int, D: dt.date, salt: int, used: dict = None) -> str:
    """Eve 12/3: never the same line twice in a day, and spread over the week.
    `used` = this week's record {"counts": {line: n}, "days": {date: [lines]}}
    (run_live keeps it in STATE); it is updated in place. Without it, the plain
    date rotation."""
    pool = QUAL_LINES
    if is_xmas(D):
        pool = pool + XMAS_QUAL
    elif is_newyear(D):
        pool = pool + NY_QUAL
    start = (D.toordinal() + salt) % len(pool)
    order = pool[start:] + pool[:start]
    if used is not None:
        today = set(used.setdefault("days", {}).setdefault(D.isoformat(), []))
        counts = used.setdefault("counts", {})
        fresh = [l for l in order if l not in today] or order
        line = min(fresh, key=lambda l: counts.get(l, 0))   # min keeps rotation order on ties
        counts[line] = counts.get(line, 0) + 1
        used["days"][D.isoformat()].append(line)
    else:
        line = order[0]
    el = article(who)
    return line.format(who=who, n=n, slay=slay_emoji(who), el=el, El=el.capitalize(),
                       alero="alero" if el == "el" else "alera")


def _qual_used_file(D: dt.date):
    return STATE / f"qual-lines-{_week_key(D)}.json"


TEAM_LINES = {
    250: [
        "🎉 *TEAM:* 250 qualified candidates today — ¡qué equipo!",
        "🎉 *TEAM:* 250 qualified candidates today — ¡E-QUI-PA-ZO!",
        "🎉 ¡Ya llegamos a *250*! En un abrir y cerrar de ojos podemos estar en 500, ¡dale que se puede! 🚀",
        "🎉 ¡Bravo, team! We just passed *250 qualified* today 🚀",
        "🎉 *250 qualified* today as a team — keep it rolling, ¡cracks!",
        "🎉 *250* qualified y contando… ¡a por los 500! 💪",
    ],
    # the last step: no next goal -> "vamos por más" (Eve 12/3: 750 is too much)
    500: [
        "🎉 *TEAM:* 500 qualified candidates today — ¡vamos por más! 🔥",
        "🎉 *500 qualified* today, team — proud but never satisfied 💪",
        "🎉 ¡*500*! ¡E-QUI-PA-ZO! ¡Y por más! 🚀",
    ],
}


# normal pool -> its Christmas twin (looked up by pick() Dec 8-25)
XMAS_POOLS = {id(MORNING): XMAS_MORNING, id(RECORDING_LINES): XMAS_RECORDING,
              id(MORNING_ALL_IN_ONE): XMAS_ALL_IN_ONE, id(FRIDAY_MORNING): XMAS_FRIDAY,
              id(CLOSERS): XMAS_CLOSERS, id(SHEET_REMINDERS): XMAS_SHEET, id(LIVE_LINES): XMAS_LIVE, id(QUAL_LINES): XMAS_QUAL}

NY_POOLS = {id(MORNING): NY_MORNING, id(RECORDING_LINES): NY_RECORDING,
            id(MORNING_ALL_IN_ONE): NY_ALL_IN_ONE, id(FRIDAY_MORNING): NY_FRIDAY,
            id(CLOSERS): NY_CLOSERS, id(SHEET_REMINDERS): NY_SHEET, id(LIVE_LINES): NY_LIVE,
            id(QUAL_LINES): NY_QUAL}

# normal pool -> its key in SEASONS (every season after New Year's week)
SEASON_KEYS = {id(MORNING): "morning", id(RECORDING_LINES): "recording",
               id(MORNING_ALL_IN_ONE): "all_in_one", id(FRIDAY_MORNING): "friday",
               id(CLOSERS): "closers", id(SHEET_REMINDERS): "sheet", id(LIVE_LINES): "live",
               id(QUAL_LINES): "qual"}

# marker in the day's live file: milestones are tracked in it
MS_ON = "_milestones"
# same idea for the 3-qualified step added 12/3: the day it starts, the 3s
# already reached are marked seen, never dumped
MS3_ON = "_milestones3"


def milestone_keys(rows, D: dt.date) -> dict:
    """{key: (kind, who, n)} for every milestone already reached on day D.
    Keys are stable ('q|<person>|10', 'team|200') so each one posts once."""
    people, names = by_person_day(rows)
    out, total = {}, 0
    for k, d in people.items():
        q = d[D].Q if D in d else 0
        total += q
        for n in QUAL_STEPS:
            if q >= n:
                out[f"q|{k}|{n}"] = ("q", names[k], n)
    for n in TEAM_STEPS:
        if total >= n:
            out[f"team|{n}"] = ("team", "", n)
    return out


# Eve 12/3: when 2+ recruiters hit the SAME count in one pass they share ONE
# line and ONE closer at the end ("*A*, *B* y *C*: *5 qualified* today — ...").
# Emoji first, then the closer text. Never repeated in a day, like qual_line.
QUAL_GROUP_TAILS = [
    ("🔥", "¡imparables!"),
    ("🕺", "¡Qué cancheeer!"),
    ("🌠", "¡barrilete cósmico!"),
    ("🏟️", "tienen que cerrar el estadio, solo los genios hacen eso"),
    ("🪢", "la tienen atada"),
    ("🦁", "you roar!"),
    ("🎯", "no fallan"),
    ("⚡", "en modo turbo"),
    ("🔝", "¡qué nivel!"),
    ("🪐", "¡de otro planeta!"),
    ("🧉", "¡y sin despeinarse!"),
    ("👏", "¡bien ahí!"),
    ("💪", "¡eso es!"),
    ("✨", "sharp!!"),
    # Megan 12/3: Zoom life
    ("🎥", "¡reyes y reinas del Zoom!"),
]


def qual_group_line(names: list, n: int, D: dt.date, salt: int, used: dict = None) -> str:
    start = (D.toordinal() + salt) % len(QUAL_GROUP_TAILS)
    order = QUAL_GROUP_TAILS[start:] + QUAL_GROUP_TAILS[:start]
    if used is not None:
        key = lambda t: "group|" + t[1]
        today = set(used.setdefault("days", {}).setdefault(D.isoformat(), []))
        counts = used.setdefault("counts", {})
        # also skip a tail whose emoji a single line already used today
        # (e.g. 🌠 barrilete cósmico), so the same joke never shows twice
        fresh = [t for t in order if key(t) not in today
                 and not any(t[0] in l for l in today)] or order
        tail = min(fresh, key=lambda t: counts.get(key(t), 0))
        counts[key(tail)] = counts.get(key(tail), 0) + 1
        used["days"][D.isoformat()].append(key(tail))
    else:
        tail = order[0]
    return f"{tail[0]} {join_names(names)}: *{n} qualified* today — {tail[1]}"


# Eve 12/3: muletillas only land when 1-2 people are announced. With MANY
# (BUSY_LINES+ qualified lines in one pass) the lines go plain and ONE
# general closer ends the block. Never the same closer twice in a day.
BUSY_LINES = 3
# Eve 12/3: plain lines looked bland -- one emoji at the END of each, by step
STEP_EMOJI = {30: "🐐", 25: "👑", 20: "🏆", 15: "⚡", 10: "💪", 5: "👏", 3: "🎸"}   # not 🔥: "on fire" closer
BUSY_CLOSERS = [
    "⚽ ¡Pero la Scaloneta un poroto, mirá!",
    "🙌 ¡Qué equipazo!",
    "😎 See? That's just the way we roll!",
    "🔥 ¡Están on fire!",
    "🚀 ¡Imparables, sigan así!",
    "⚽ ¡Golazo de mitad de cancha!",
    # Megan 12/3: Zoom life
    "🔇 You're on mute… just kidding, you're on fire!",
    "📶 El wifi aguanta y el equipo también 💪",
]


def busy_closer(D: dt.date, used: dict = None, avoid: str = "") -> str:
    start = D.toordinal() % len(BUSY_CLOSERS)
    order = [c for c in BUSY_CLOSERS[start:] + BUSY_CLOSERS[:start] if c != avoid]
    if used is None:
        return order[0]
    today = used.setdefault("days", {}).setdefault(D.isoformat(), [])
    counts = used.setdefault("counts", {})
    fresh = [c for c in order if "busy|" + c not in today] or order
    c = min(fresh, key=lambda c: counts.get("busy|" + c, 0))
    counts["busy|" + c] = counts.get("busy|" + c, 0) + 1
    today.append("busy|" + c)
    return c


def milestone_message(new: dict, D: dt.date, used: dict = None, avoid: str = ""):
    """ONE message for the milestones new in this pass: per recruiter only the
    highest new step (someone jumping 5 -> 10 between passes gets "10"),
    recruiters on the same step grouped in one line (Eve 12/3), team line
    last. Busy pass (BUSY_LINES+ lines): plain lines + one general closer.
    None when nothing is new."""
    best, team = {}, 0
    for kind, who, n in new.values():
        if kind == "team":
            team = max(team, n)
        else:
            best[who] = max(best.get(who, 0), n)
    groups = collections.defaultdict(list)
    for w, n in best.items():
        groups[n].append(w)
    steps = sorted(groups, reverse=True)
    busy = len(steps) >= BUSY_LINES
    lines = []
    for i, n in enumerate(steps):
        names = sorted(groups[n])
        if busy:
            lines.append(f"{join_names(names)}: {n} qualified today {STEP_EMOJI.get(n, '✨')}")
        elif len(names) == 1:
            lines.append(qual_line(names[0], n, D, i + n // 5, used))
        else:
            lines.append(qual_group_line(names, n, D, i + n // 5, used))
    # Eve 12/3: the team line already closes the post -- no second closer
    # (and no "team" twice in a row)
    if busy and not team:
        lines.append(busy_closer(D, used, avoid))   # never the 5-star closer again
    if team:
        lines.append(pick(TEAM_LINES[team], D, 0))
    return "\n".join(tidy(l, i % 2 == 0) for i, l in enumerate(lines)) or None


# Eve 12/3: the pass where someone goes from 2 to 3 five-star candidates today.
# Eve 12/4: also the closer of a live post that names exactly 3 recruiters.
THIRD_STAR = "Mejor que 2 son 3 🎸 👏"
# Eve 12/3: not every time -- once every THIRD_EVERY workdays, to the first one
# who gets there. Other days a 3rd star posts without it and the 3-qualified
# step stays silent (it only exists for this line). File = date it last went out.
THIRD_EVERY = 3
THIRD_DONE = STATE / "third-last"


def third_due(D: dt.date) -> bool:
    try:
        last = dt.date.fromisoformat(THIRD_DONE.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return True
    return workday_number(D) - workday_number(last) >= THIRD_EVERY


def _is_emoji_token(tok: str) -> bool:
    return bool(tok) and not any(ch.isalnum() or ch in "*¡¿@<" for ch in tok)


def _words(text: str) -> str:
    """Text without its emojis: tidy() moves them, so "is this line in the
    post" is checked on the words only."""
    return " ".join(w for w in text.split() if not _is_emoji_token(w))


def tidy(line: str, lead: bool = False) -> str:
    """Eve 12/3: ONE emoji per line, alternating -- lead=True puts it at the
    START, False at the END (no line with one at both ends), so the post
    reads balanced, not loaded. Only the names stay bold ('*10 qualified*'
    -> '10 qualified'). Emojis inside the text (the star, SLAY) stay."""
    line = re.sub(r"\*(\d+(?: five-star)? qualified)\*", r"\1", line)
    line = re.sub(r"\*(\d+)\*", r"\1", line).replace("*TEAM:*", "Team:")
    words = line.split(" ")
    head = words.pop(0) if len(words) > 1 and _is_emoji_token(words[0]) else ""
    tail = words.pop() if len(words) > 1 and _is_emoji_token(words[-1]) else ""
    emoji, body = (head or tail) if lead else (tail or head), " ".join(words)
    if not emoji:
        return body
    return f"{emoji} {body}" if lead else f"{body} {emoji}"


def join_names(names) -> str:
    """'*A*', '*A* y *B*', '*A*, *B* y *C*' -- 'e' before an i-sound (Isabella)."""
    names = [f"*{n}*" for n in names]
    if len(names) < 2:
        return "".join(names)
    last = names[-1].strip("*").lower()
    y = "e" if (last.startswith("i") or last.startswith("hi")) and not last.startswith("hie") else "y"
    return f"{', '.join(names[:-1])} {y} {names[-1]}"


def live_message(new: dict, D: dt.date, ravioles=False, third: set = frozenset(), start: int = 0):
    """ONE message for everything new in this pass. None when nothing is new.
    Eve 12/3: one recruiter alone -> her own line (LIVE_LINES); 2+ with the
    same count -> ONE line naming them all and ONE closer at the end
    (the ravioles/quote passed in `ravioles`), not a muletilla each --
    otherwise the post gets long and burns every line at once."""
    if not new:
        return None
    per = collections.Counter(new.values())
    groups = collections.defaultdict(list)          # count -> [who]
    for who, n in per.items():
        groups[n].append(who)
    lines, closer_used, closer_at = [], False, None
    # Eve 12/4: 2+ recruiters in the SAME post (any counts) -> plain lines and
    # ONE closer for the whole post, never a muletilla on each line.
    busy = len(per) > 1
    for i, n in enumerate(sorted(groups)):
        names = sorted(groups[n])
        if len(names) == 1 and not busy:
            who = names[0]
            el = article(who)
            # Megan 12/4: one line per DAY meant every solo post said "worth
            # every 'can you hear me?'". start = 5-stars already out today,
            # so each post takes the next line (no repeats until all went out).
            pool = season_pool(LIVE_LINES, D)      # each day = its own shuffled round
            line = wellness_line(D, pool, seed="live-star",
                                 k=workday_number(D) * len(pool) + start + i
                                 ).format(who=who, el=el, El=el.capitalize(),
                                          alero="alero" if el == "el" else "alera")
            if n > 1:
                line = line.replace("a 5-star candidate", f"{n} five-star candidates")
                line += f" (×{n})" if f"{n} five-star" not in line else ""
        else:
            what = "un 5-star candidate" if n == 1 else f"{n} five-star candidates"
            verb = "sumaron" if len(names) > 1 else "sumó"
            line = f"⭐ {join_names(names)} {verb} {what}!"
        lines.append(line)
    if busy and len(per) == 3 and third_due(D):       # Eve 12/4: 3 people at once; 12/7: same once-per-3-days cap
        closer_at = (len(lines) - 1, tidy(THIRD_STAR))
    elif busy and ravioles and not closer_used:       # one closer, on the last line
        closer_at = (len(lines) - 1, tidy(ravioles if isinstance(ravioles, str) else RAVIOLES))
        closer_used = True
    for who in sorted(third):
        if who in per:
            lines.append(f"*{who}* ya va 3 five-star hoy. {THIRD_STAR}")
    out = [tidy(l, i % 2 == 0) for i, l in enumerate(lines)]
    if closer_at:
        i, closer = closer_at
        w = out[i].split(" ")
        if len(w) > 1 and _is_emoji_token(w[-1]):      # the closer brings its own emoji
            w.pop()
        base = " ".join(w)
        out[i] = f"{base} {closer}" if base.endswith("!") else f"{base.rstrip('!')}! {closer}"
    return "\n".join(out)


MAX_LIVE_LINES = 4      # Eve 12/4 (option A): a live post never runs longer
TAG_AT_QUALIFIED = 20   # @channel when someone reaches this many qualified in a day


def big_news(new_m: dict, new_b: dict) -> bool:
    """Eve 12/4 (option A): the live post tags @channel only for a team step,
    someone at TAG_AT_QUALIFIED+ qualified, or someone entering a bonus range."""
    return (any(k == "team" or (k == "q" and n >= TAG_AT_QUALIFIED) for k, _, n in new_m.values())
            or any(v[0] == "zone" for v in new_b.values()))


def plain_post(new: dict, new_m: dict, new_b: dict, race_lines: list, D: dt.date,
               closer: str, used: dict = None) -> str:
    """Eve 12/4: a pass with 2+ news = plain lines (who + what), at most
    MAX_LIVE_LINES, and ONE muletilla at the very end. Order = what matters
    most; races and "1 away" nudges are the first to go when it's too long."""
    top, low = [], []
    best, team = {}, 0
    for kind, who, n in new_m.values():
        if kind == "team":
            team = max(team, n)
        else:
            best[who] = max(best.get(who, 0), n)
    steps = collections.defaultdict(list)
    for w, n in best.items():
        steps[n].append(w)
    for n in sorted(steps, reverse=True):
        top.append(f"{STEP_EMOJI.get(n, '✨')} {join_names(sorted(steps[n]))}: {n} qualified today")
    per = collections.Counter(new.values())
    if per:
        top.append("⭐ 5-star: " + ", ".join(
            f"*{w}*" + (f" (×{c})" if c > 1 else "") for w, c in sorted(per.items())))
    zone, close = {}, {}
    for kind, _, name, t in new_b.values():
        if kind == "zone":
            zone[name] = max(zone.get(name, 0), t)
        else:
            close[name] = t
    for t in sorted(set(zone.values()), reverse=True):
        top.append(f"💰 {join_names(sorted(n for n, x in zone.items() if x == t))}: "
                   f"{t}% on {SHOWUPS} this week — bonus range")
    low += race_lines
    for t in sorted(set(close.values()), reverse=True):
        low.append(f"💸 {join_names(sorted(n for n, x in close.items() if x == t))}: "
                   f"1 more 2nd round show-up away from {t}%")
    room = MAX_LIVE_LINES - (1 if team else 0)
    lines = (top + low)[:max(room, len(top))]       # what matters is never cut
    people = set(best) | set(per) | set(zone) | set(close)
    if team:                                         # the team line closes the post
        lines.append(pick(TEAM_LINES[team], D, 0))
        return "\n".join(lines)
    end = THIRD_STAR if len(people) == 3 and third_due(D) else (closer or busy_closer(D, used))   # Eve 12/7: not every time
    w = lines[-1].split(" ")
    if len(w) > 1 and _is_emoji_token(w[-1]):
        w.pop()
    lines[-1] = " ".join(w).rstrip("!") + " — " + tidy(end)
    return "\n".join(lines)


def run_live(channel: str, now: dt.datetime, data=None) -> None:
    """Announce the 5-star rows that appeared since the last pass. State per day
    on THIS Lucy. If the day's state does not exist yet and it is already past
    9 AM CT (the agent was off / just installed), the rows so far are only
    recorded, never dumped on the channel at once."""
    D = now.date()
    f = STATE / f"five-stars-{D.isoformat()}.json"
    data = data or pull_rows()
    found = five_star_keys(data["rows"], D)
    marks = milestone_keys(data["rows"], D)
    if not f.exists():
        STATE.mkdir(parents=True, exist_ok=True)
        if now.hour >= 9:
            f.write_text(json.dumps(sorted(set(found) | set(marks) | {MS_ON, MS3_ON})), encoding="utf-8")
            print(f"[{now:%H:%M} CT] live: first pass of the day after 9 — seeded {len(found) + len(marks)}, posted nothing")
            return
        seen = set()
    else:
        seen = set(json.loads(f.read_text(encoding="utf-8")))
    # The day's file was started before milestones existed (the day they go
    # live): count the milestones reached so far as seen, never dump them.
    if MS_ON not in seen and now.hour >= 9:
        seen |= set(marks)
    seen.add(MS_ON)
    if MS3_ON not in seen and now.hour >= 9:
        seen |= {k for k in marks if k.endswith("|3")}
    seen.add(MS3_ON)
    new = {k: v for k, v in found.items() if k not in seen} if LIVE_FIVE_STARS else {}
    new_m = {k: v for k, v in marks.items() if k not in seen}
    quote = next_quote(D)
    hn_sv = hn_sv_quote(D, int(now.timestamp() // 900))
    text = hn_sv or (quote[1] if quote else mixed_quote(int(now.timestamp() // 1200)))
    if hn_sv:
        quote = None
    uf = _qual_used_file(D)
    try:
        used = json.loads(uf.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        used = {}
    had = collections.Counter(v for k, v in found.items() if k in seen)
    now_n = collections.Counter(found.values())
    third = {w for w in now_n if had[w] < 3 <= now_n[w] and w in new.values()}
    threes = sorted(k for k in new_m if k.startswith("q|") and k.endswith("|3"))
    due = third_due(D)
    keep3 = set()
    if due and third:
        third = {sorted(third)[0]}                # one per turn
    elif due and threes:
        third, keep3 = set(), {threes[0]}
    else:
        third = set()
    for k in threes:                              # the rest of the 3s: seen, not posted
        if k not in keep3:
            new_m.pop(k)
            seen.add(k)
    # BONUS (Megan 12/3): state per WEEK, since the levels are weekly. A pass
    # that finds no file for the week only records what is already true --
    # never dumps the week so far on the channel (e.g. the day it goes live).
    bf = STATE / f"bonus-{_week_key(D)}.json"
    team = load_team()                         # Camila's list, read once per pass
    bmarks = bonus_keys(data["rows"], D, team)
    bseen = set(json.loads(bf.read_text(encoding="utf-8"))) if bf.exists() else set(bmarks)
    new_b = {k: v for k, v in bmarks.items() if k not in bseen}
    # RACES (Megan 12/3). Qualified + 5-star races live in the day's file,
    # bonus-mark races in the week's.
    people, pnames = by_person_day(data["rows"])
    q_racers, q_reached = collections.defaultdict(list), collections.defaultdict(list)
    for k, d in people.items():
        q = d[D].Q if D in d else 0
        nxt = next((n for n in QUAL_STEPS if n > q), None)
        if nxt and nxt >= 5 and q == nxt - 1:          # 3 is the "mejor que 2 son 3" step
            q_racers[nxt].append((k, pnames[k]))
    for key, (_, who, n) in new_m.items():
        if key.startswith("q|"):
            q_reached[n].append((key.split("|")[1], who))
    s_racers = {3: [(w, w) for w, c in now_n.items() if c == 2]} if LIVE_FIVE_STARS else {}
    s_reached = {3: [(w, w) for w in now_n if had[w] < 3 <= now_n[w]]} if LIVE_FIVE_STARS else {}
    b_racers, b_reached = collections.defaultdict(list), collections.defaultdict(list)
    for k, (name, S, B, t, close, tiers) in bonus_status(data["rows"], D, team=team).items():
        if close:
            b_racers[close].append((k, name))
    for key, (kind, k, name, x) in new_b.items():
        if kind == "zone":
            b_reached[x].append((k, name))
    q_lines, q_keys, q_won = races("q", q_racers, q_reached, seen, D,
                                   lambda n: f"{n} qualified today", lambda n: f"{n} qualified",
                                   offset=_nraces(bseen))
    s_lines, s_keys, _ = races("s", s_racers, s_reached, seen, D,
                               lambda n: f"{n} five-star candidates today", lambda n: f"{n} five-stars",
                               offset=_nraces(bseen) + _nraces(q_keys))
    wk = _week_key(D).replace("|", "")
    b_lines, b_keys, b_won = races(f"b{wk}", b_racers, b_reached, bseen, D,
                                   lambda t: f"the {t}% bonus range this week",
                                   lambda t: f"{t}% on {SHOWUPS}",
                                   away="1 more 2nd round show-up away from", call_emoji="💸", win_emoji="🤑",
                                   later="next week",
                                   offset=_nraces(seen | q_keys | s_keys))
    seen |= q_keys | s_keys
    bseen |= b_keys
    for n, k in q_won:                         # the winner line replaces their milestone line
        new_m.pop(f"q|{k}|{n}", None)
    for t, k in b_won:                         # ... and their bonus line
        new_b.pop(f"bonus|{_week_key(D)}|{k}|{t}", None)
    called = {k for key in b_keys if key.startswith("race|") for k in [key.split("|")[3]]}
    for key in [x for x, v in new_b.items() if v[0] == "close" and v[1] in called]:
        new_b.pop(key)                         # a called race says it already
    race_msg = "\n".join(q_lines + s_lines + b_lines) or None
    parts = [m for m in (live_message(new, D, ravioles=text, third=third, start=sum(had.values())),
                         milestone_message(new_m, D, used, avoid=text),
                         bonus_message(new_b, D), race_msg) if m]
    if sum(len(p.splitlines()) for p in parts) > 1:
        # Eve 12/4: 2+ news in one pass -> plain lines + ONE muletilla for the
        # whole post (it had one per topic: 5 in a single post).
        rq = races("q", q_racers, q_reached, seen - q_keys, D, lambda n: f"{n} qualified today",
                   lambda n: f"{n} qualified", plain=True)[0]
        rs_ = races("s", s_racers, s_reached, seen - s_keys, D, lambda n: f"{n} five-stars today",
                    lambda n: f"{n} five-stars", plain=True)[0]
        rb = races(f"b{wk}", b_racers, b_reached, bseen - b_keys, D, lambda t: f"{t}% this week",
                   lambda t: f"{t}% on {SHOWUPS}", away="1 more 2nd round show-up away from",
                   call_emoji="💸", win_emoji="🤑", plain=True)[0]
        parts = [plain_post(new, new_m, new_b, rq + rs_ + rb, D, text, used)]
    if parts and hn_sv and _words(hn_sv) not in _words("\n".join(parts)):
        # Eve 12/7: today it goes out for sure -- a solo post has no closer
        last = parts[-1].split("\n")
        last[-1] = add_closer(last[-1], hn_sv)
        parts[-1] = "\n".join(last)
    import random
    catracha, roll = False, random.random()
    for i, p in enumerate(parts):
        lines = p.split("\n")
        for j, l in enumerate(lines):
            new_l = catracha_line(l, D, roll, "\n".join(parts))
            if new_l:
                lines[j], catracha = new_l, True
                break
        if catracha:
            parts[i] = "\n".join(lines)
            break
    msg = "\n".join(parts)
    if msg:
        from automations.shared.slack_metrics_post import _client
        # Eve 12/4 (option A): @channel only for the big ones -- a team step,
        # someone at 20+ qualified, someone entering a bonus range.
        tag = big_news(new_m, new_b)
        if tag:
            parts[0] = f"{TAG} {parts[0]}"
        _client().chat_postMessage(channel=channel, text=(f"{TAG} " if tag else "") + msg,
                                   blocks=to_blocks(parts) + [{"type": "divider"}])
        print(f"[{now:%H:%M} CT] live: posted {len(new)} new 5-star, {len(new_m)} milestones, "
              f"{len(new_b)} bonus, {len(q_lines + s_lines + b_lines)} race lines")
        if new_m:
            STATE.mkdir(parents=True, exist_ok=True)
            uf.write_text(json.dumps(used, ensure_ascii=False), encoding="utf-8")
        if _words(THIRD_STAR) in _words(msg):
            STATE.mkdir(parents=True, exist_ok=True)
            THIRD_DONE.write_text(D.isoformat(), encoding="utf-8")
        if hn_sv and _words(hn_sv) in _words(msg):
            STATE.mkdir(parents=True, exist_ok=True)
            (STATE / HN_SV_DONE).write_text(D.isoformat(), encoding="utf-8")
        if catracha:
            STATE.mkdir(parents=True, exist_ok=True)
            (STATE / CATRACHA_DONE).write_text(_week_key(D), encoding="utf-8")
        if quote and _words(quote[1]) in _words(msg):
            quote[0].parent.mkdir(parents=True, exist_ok=True)
            quote[0].write_text(_week_key(D), encoding="utf-8")
    else:
        print(f"[{now:%H:%M} CT] live: nothing new")
    f.write_text(json.dumps(sorted(seen | set(found) | set(marks))), encoding="utf-8")
    STATE.mkdir(parents=True, exist_ok=True)
    bf.write_text(json.dumps(sorted(bseen | set(bmarks))), encoding="utf-8")


# ------------------------------------------------------------ team record (Messi)
# Eve 12/3: when the WHOLE TEAM qualifies more candidates in one day than on
# any day of the previous 6 weeks (all 6 ARS workbooks, by Date 1st Rd), Lucy posts Messi:
# a GIF / photo of him, alternating. Once a day at most. The bar is
# the best day of the last 6 weeks (Eve 12/3: not the all-time max) -- it slides on its own.
RECORD_WEEKS = 6
# Eve 12/3: ON -- Camila and Perla said yes (12/3). False = no Messi post and
# no comeback line (the team counts are still saved every pass).
CELEBRATIONS_ON = True
MESSI_DONE = STATE / "messi-record"          # holds the date it last went out
# Eve 12/3: images only, no quotes. Alternate. 'Qué mirás bobo' GIF dropped (off-context). Checked frame by frame 12/3 -- all are the footballer.
_HERE = Path(__file__).parent
# The record post's image. Eve 12/3: Messi + 2 of Moria (Susana y Moria), mixed in
# so it doesn't feel like the same post. Each record takes the NEXT one in this
# order (counter in STATE/messi-next), so two records in a row never repeat.
# Local files are uploaded with the post.
MESSI_GIFS = [
    ("https://media.tenor.com/cFvGMZhAE5UAAAAd/clapping-lionel-messi.gif", "Messi clapping"),
    (str(_HERE / "moria-me-siento-bella.gif"), "Moria Casán: me siento bella"),
    ("https://media.tenor.com/U88X4g1tddQAAAAd/lionel-messi.gif", "Messi with a shy smile"),
    (str(_HERE / "messi-mira-vos.jpg"), "Messi: mirá vos"),
    (str(_HERE / "susana-moria-bailando.gif"), "Susana y Moria bailando"),
    ("https://media1.giphy.com/media/ltzvNoivI1TvBXuiZq/giphy.gif", "Messi clapping from the bench"),
    (str(_HERE / "messi-shy-2010.gif"), "Messi shy, 2010 interview"),
    (str(_HERE / "ricardo-fort-jurado.gif"), "Ricardo Fort raising a 10"),
    # Eve 12/4: la tricolor dancing after a goal (2014), ESPN scoreboard cropped off
    (str(_HERE / "tricolor-baile-gol.gif"), "Team dancing to celebrate a goal"),
    (str(_HERE / "messi-smile.gif"), "Messi smiling"),
    (str(_HERE / "messi-kiss-cup.gif"), "Messi kissing the World Cup"),
]
MESSI_NEXT = STATE / "messi-next"


def next_image_index() -> int:
    try:
        return int(MESSI_NEXT.read_text(encoding="utf-8").strip()) % len(MESSI_GIFS)
    except (FileNotFoundError, ValueError):
        return 0


def bump_image_index(used: int) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    MESSI_NEXT.write_text(str((used + 1) % len(MESSI_GIFS)), encoding="utf-8")


def qualified_by_day(rows) -> collections.Counter:
    out = collections.Counter()
    for r in rows:
        d = _parse_date(r["date"])
        if d and _outcome(r["qualify"]) == "Q":
            out[d] += 1
    return out


def team_record(rows, D: dt.date):
    """(today, previous best, its date) when D beats every day of the previous
    RECORD_WEEKS weeks, else None."""
    q = qualified_by_day(rows)
    since = D - dt.timedelta(weeks=RECORD_WEEKS)
    past = {d: n for d, n in q.items() if since <= d < D}
    if not past or q[D] <= max(past.values()):
        return None
    best_day = max(past, key=lambda d: (past[d], d))
    return q[D], past[best_day], best_day


def messi_message(today: int, prev: int, prev_day: dt.date, D: dt.date, idx: int | None = None):
    """(text, blocks, local file). idx = which image (default: by day). A web GIF
    goes in the blocks; a local photo/GIF comes back as the file to upload."""
    url, alt = MESSI_GIFS[(D.toordinal() if idx is None else idx) % len(MESSI_GIFS)]
    stats = (f"{today} qualified today — the best day in {RECORD_WEEKS} weeks "
             f"(last best: {prev} on {prev_day.month}/{prev_day.day}).")
    # Eve 12/3: the goat is Messi's -- each Moria GIF gets its own line instead.
    if "ricardo-fort" in url.lower():           # Eve 12/3
        text = f"{TAG} 🔟 *NEW TEAM RECORD!* {stats} El jurado dice... ¡Excelente CHICOS! 🔟"
    elif "tricolor" in url.lower():             # Eve 12/4: no flag, no nationality
        text = f"{TAG} 💃 *NEW TEAM RECORD!* {stats} ¡Esto se celebra bailando! ⚽"
    elif "susana-moria" in url.lower():
        text = f"{TAG} 💅 *NEW TEAM RECORD, mi amoooooor!* {stats} 💅"
    elif "moria" in url.lower():
        text = f"{TAG} 💃 *NEW TEAM RECORD!* {stats} ¡Pero mirá mamita qué equipo que tenemos! 🏆"
    else:
        text = f"{TAG} 🐐 *NEW TEAM RECORD!* {stats} ¡Histórico, equipo! 🏆"
    if not url.startswith("http"):              # local photo: posted as a file upload
        return text, None, url
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": text}},
              {"type": "image", "image_url": url, "alt_text": alt}]
    return text, blocks, None


def _post_with_image(channel: str, text: str, blocks, photo) -> None:
    from automations.shared.slack_metrics_post import _client
    cl = _client()
    if photo:
        cl.files_upload_v2(channel=channel, file=photo, filename=Path(photo).name,
                           initial_comment=text)
    else:
        cl.chat_postMessage(channel=channel, text=text, blocks=blocks)


def _done_today(mark: Path, D: dt.date) -> bool:
    return mark.exists() and mark.read_text(encoding="utf-8").strip() == D.isoformat()


# ------------------------------------------------------------ comeback (remontada)
# Eve 12/3: the day starts slow and then shoots up -> "¡Háblame de remontada
# histórica!". NOT its own post (Eve: don't overload the channel): it is the
# FIRST LINE of the 5 PM close. Every pass saves the team's qualified count so
# far; the NOON count is compared with other days' noon counts (so the usual
# "sheet loads late" lag is already in the comparison). A comeback is:
#   - a normal noon vs today's noon: today 25%+ below the usual noon, AND
#   - a normal close vs today's close: today 20%+ ABOVE the usual full day
#     (an extraordinary close, not just an average one).
# Usual = average of the last 6 weeks (weekdays). Needs >= 8 days of noon
# snapshots before it can fire (they start 12/3).
COMEBACK_SLOW = 0.75           # noon below 75% of the usual noon = bad start
COMEBACK_STRONG = 1.20         # close 20%+ above the usual full day = extraordinary
COMEBACK_MIN_DAYS = 8
NOON = "12:00"


def _snap_file(D: dt.date) -> Path:
    return STATE / f"team-qualified-{D.isoformat()}.json"


def save_snapshot(D: dt.date, now: dt.datetime, count: int) -> dict:
    f = _snap_file(D)
    snaps = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    snaps.setdefault(f"{now:%H:%M}", count)
    STATE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(snaps, sort_keys=True), encoding="utf-8")
    return snaps


def noon_count(snaps: dict):
    """The first snapshot taken at or after 12:00 (and before 1 PM)."""
    keys = sorted(k for k in snaps if NOON <= k < "13:00")
    return snaps[keys[0]] if keys else None


def comeback(rows, D: dt.date, now: dt.datetime, snaps: dict, past_noons: list):
    """(noon count, count now) when today is a comeback, else None."""
    if now.hour < 15 or len(past_noons) < COMEBACK_MIN_DAYS:
        return None
    noon = noon_count(snaps)
    if noon is None or noon >= COMEBACK_SLOW * (sum(past_noons) / len(past_noons)):
        return None
    q = qualified_by_day(rows)
    since = D - dt.timedelta(weeks=RECORD_WEEKS)
    full = [n for d, n in q.items() if since <= d < D and d.weekday() < 5 and n]
    if not full or q[D] < COMEBACK_STRONG * (sum(full) / len(full)):
        return None
    return noon, q[D]


def past_noon_counts(D: dt.date) -> list:
    out = []
    for i in range(1, RECORD_WEEKS * 7 + 1):
        f = _snap_file(D - dt.timedelta(days=i))
        if f.exists():
            n = noon_count(json.loads(f.read_text(encoding="utf-8")))
            if n is not None:
                out.append(n)
    return out


def comeback_line(noon: int, now_n: int) -> str:
    return (f"🔥 *¡Háblame de remontada histórica!* Arrancamos el día con {noon} "
            f"qualified at noon y cerramos con *{now_n}* 🚀")


def comeback_today(data, D: dt.date, now: dt.datetime) -> str:
    """The comeback line for the close, or "" (never breaks the close)."""
    try:
        f = _snap_file(D)
        snaps = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        cb = comeback(data["rows"], D, now, snaps, past_noon_counts(D))
        return comeback_line(*cb) if cb else ""
    except Exception as e:
        print(f"comeback check failed: {e}")
        return ""


def run_record(channel: str, now: dt.datetime, data) -> None:
    D = now.date()
    q_today = qualified_by_day(data["rows"])[D]
    save_snapshot(D, now, q_today)
    if CELEBRATIONS_ON and not _done_today(MESSI_DONE, D):
        rec = team_record(data["rows"], D)
        if rec:
            idx = next_image_index()
            _post_with_image(channel, *messi_message(*rec, D, idx=idx))
            bump_image_index(idx)
            STATE.mkdir(parents=True, exist_ok=True)
            MESSI_DONE.write_text(D.isoformat(), encoding="utf-8")
            print(f"[{now:%H:%M} CT] record: {rec[0]} qualified beats {rec[1]} — Messi posted")


def record_window(now_ct: dt.datetime) -> bool:
    """Mon-Fri 8:15 AM - 8 PM CT, on the :00 and :30 fires (the sheet keeps
    loading after 5 PM, so this runs past the live 5-star window)."""
    return (now_ct.weekday() < 5 and (8, 15) <= (now_ct.hour, now_ct.minute) < (20, 0)
            and now_ct.minute % 30 < 15)


def run_scheduled(channel: str) -> None:
    now = _ct_now()
    if PAUSED.exists():
        print(f"[{now:%H:%M} CT] PAUSED file present — nothing sent")
        return
    D = now.date()
    art = _art_now()
    greet = greeting_for(art)
    if greet:
        key, text = greet
        flag = STATE / f"sent-{key}-{art.year}"
        if not flag.exists():
            from automations.shared.slack_metrics_post import _client
            cl = _client()
            if not already_posted(cl, channel, key, D):
                cl.chat_postMessage(channel=channel, text=f"{TAG} " + text)
                print(f"[{now:%H:%M} CT] {key} greeting posted to {channel}")
            STATE.mkdir(parents=True, exist_ok=True)
            flag.write_text(now.isoformat(), encoding="utf-8")
    if (D.month, D.day) in DAYS_OFF:
        print(f"[{now:%H:%M} CT] day off — nothing sent")
        return
    mode = scheduled_mode(now)
    data = None
    if mode == "morning" and BIRTHDAYS_ON:
        try:                                    # Camila 12/3: recruiters' birthdays (PTO web)
            from automations.recruiter_birthdays.run import post_today
            post_today(D, channel)
        except Exception as e:                  # never let a birthday break the shoutouts
            print(f"[{now:%H:%M} CT] birthdays failed: {e}")
    if mode:
        flag = STATE / f"sent-{mode}-{D.isoformat()}"
        if flag.exists():
            print(f"[{now:%H:%M} CT] {mode} already sent today")
        else:
            if mode in ("wellness", "icebreaker", "holiday"):
                post(mode, None, D, channel)
            elif mode == "morning":
                post("recording" if now.hour >= LATE_MORNING_HOUR else "morning", None, D, channel)
            else:
                data = pull_rows()
                save_snapshot(D, now, qualified_by_day(data["rows"])[D])
                post("evening", data, D, channel, first_line=comeback_today(data, D, now) if CELEBRATIONS_ON else "")
            STATE.mkdir(parents=True, exist_ok=True)
            flag.write_text(now.isoformat(), encoding="utf-8")
    if live_window(now):
        data = data or pull_rows()
        run_live(channel, now, data)
    if record_window(now):
        try:
            run_record(channel, now, data or pull_rows())
        except Exception as e:                  # never let Messi break the shoutouts
            print(f"[{now:%H:%M} CT] record check failed: {e}")
    if not live_window(now) and not mode:
        print(f"[{now:%H:%M} CT] not a send window")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--morning", action="store_true", help="7:50 AM CT pep talk + recording reminder")
    ap.add_argument("--icebreaker", action="store_true", help="12:20 PM CT question / poll, now")
    ap.add_argument("--wellness", action="store_true", help="11:20 AM CT take-a-break note, now")
    ap.add_argument("--holiday", action="store_true", help="today's holiday post (12/4-1/2), now")
    ap.add_argument("--evening", action="store_true", help="5 PM CT shoutouts for TODAY")
    ap.add_argument("--day", help="YYYY-MM-DD (default: today for --morning/--evening, "
                                  "last weekday otherwise)")
    ap.add_argument("--dry-run", action="store_true", help="print only")
    ap.add_argument("--cached", action="store_true", help="reuse the last pull")
    ap.add_argument("--recording-only", action="store_true",
                    help="with --morning: only the recording reminder (late start)")
    ap.add_argument("--force", action="store_true", help="post even if already posted today")
    ap.add_argument("--channel", default=CHANNEL)
    ap.add_argument("--scheduled", action="store_true",
                    help="the LaunchAgent pass: decides morning/evening from the CT clock")
    ap.add_argument("--send-sample", action="store_true",
                    help="post to the Perla + Camila + Eve group DM")
    a = ap.parse_args(argv)
    if a.scheduled:
        run_scheduled(a.channel)
        return

    today = _ct_now().date()
    if a.day:
        D = dt.date.fromisoformat(a.day)
    else:
        D = today if (a.morning or a.evening) else last_workday(today)
    if (a.morning or a.evening) and D.weekday() >= 5:
        print("weekend — nothing to post")
        return

    if a.icebreaker:
        print(icebreaker(today)[0])
        if not a.dry_run and today.weekday() < 5:
            post("icebreaker", None, today, a.channel, a.force)
        return

    if a.holiday:
        print(f"{holiday_slot(today)[0]}:{holiday_slot(today)[1]:02d} CT  " + holiday_line(today))
        if not a.dry_run and today.weekday() < 5:
            post("holiday", None, today, a.channel, a.force)
        return

    if a.wellness:
        print(wellness_line(today))
        if not a.dry_run and today.weekday() < 5:
            post("wellness", None, today, a.channel, a.force)
        return

    if a.morning:
        # --recording-only: just the recording reminder, no pep talk (Eve 12/2:
        # on a day it goes out after interviews already started).
        mode = "recording" if (a.recording_only or _ct_now().hour >= LATE_MORNING_HOUR) else "morning"
        print(f"{TAG} " + (morning_message(D) if mode == "morning" else pick(RECORDING_LINES, D, 1)))
        if D.weekday() == 0 and a.dry_run:
            print(last_week_bonus_line(pull_rows()["rows"], D) or "(no bonuses last week)")
        if not a.dry_run:
            post(mode, None, D, a.channel, a.force)
        return

    data = (json.loads(CACHE.read_text(encoding="utf-8")) if a.cached and CACHE.exists()
            else pull_rows())
    msgs = build(data, D, sample=a.send_sample)
    print(f"\nday {D}  rows {len(data['rows'])}\n")
    print("\n\n".join(msgs))
    rem = sheet_reminder(data, D)
    if rem:
        print("\n--- separate message ---\n" + rem)
    if a.evening and not a.dry_run:
        post("evening", data, D, a.channel, a.force)
    elif a.send_sample and not a.dry_run:
        from automations.shared.slack_metrics_post import _client
        cl = _client()
        ch = cl.conversations_open(users=",".join(SAMPLE_USERS))["channel"]["id"]
        cl.chat_postMessage(channel=ch, text="\n\n".join(msgs), blocks=to_blocks(msgs))
        print(f"sample sent to {ch}")


if __name__ == "__main__":
    main()
