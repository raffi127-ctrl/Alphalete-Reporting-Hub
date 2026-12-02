"""Lucy shoutouts for the 1st-round recruiters (Camila + Eve, 2026-12-02).

ONLY things the recruiter controls (Camila 12/2: call-center numbers are out).
Every number comes from the ARS REPORT workbooks (the Excels, not the web,
"until further notice" — Camila 12/2). One row per candidate; we read four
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
        "name": "Full Name", "qualify": "Qualify", "star": "Star Rating"}
GOAL_DEFAULT = 0.5
MIN_GRADED = 5          # a day needs >= 5 graded interviews to rank / count green
GREEN_LO, GREEN_HI = 0.60, 9.99   # green = 60%+ (Camila 12/2: 80%+ counts as green too)
MIN_WEEK = 10           # a week needs >= 10 graded interviews for a personal best
RECORD_LOOKBACK = 8     # weeks compared for the personal best
STREAK_EVERY = 5       # announce a streak at 5, 10, 15... days (not every day)

# Sample goes to this group DM (Eve 12/2). resources/owner-slack-ids.md
PERLA, CAMILA, EVE = "U07R68ZGHT6", "U07FWSYP3NV", "U088E2KJEV8"
SAMPLE_USERS = [PERLA, CAMILA, EVE]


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
                             "star": g("star")})
        logfn(f"  {title}: {len(rows) - n0} rows")
    data = {"pulled": dt.datetime.now().isoformat(timespec="seconds"),
            "goal": goal or GOAL_DEFAULT, "rows": rows}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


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
        self.missing = 0                         # rows without Qualify or Stars
        self.five = []                           # candidate names rated 5

    @property
    def graded(self):
        return self.Q + self.Di + self.De

    @property
    def qr(self):
        return self.Q / self.graded if self.graded else 0.0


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
        if not o or st is None:
            day.missing += 1
        if st == 5 and r["name"].strip():
            day.five.append(r["name"])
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


def build(data: dict, D: dt.date, sample: bool = False) -> list:
    """Return the shoutout messages (Slack mrkdwn) for day D, in post order."""
    people, names = by_person_day(data["rows"])
    pct = lambda x: f"{round(x * 100)}%"
    day_lbl = f"{D.strftime('%a')} {D.month}/{D.day}"
    msgs = []

    ranked = sorted(((k, d[D]) for k, d in people.items()
                     if D in d and d[D].graded >= MIN_GRADED),
                    key=lambda kv: (-kv[1].qr, -kv[1].Q))
    # 1. Top 3
    if ranked:
        medals = ["🥇", "🥈", "🥉"]
        msgs.append(f"🏆 *Top 3 qualified retention — {day_lbl}* ¡Las mejores del día!\n" + "\n".join(
            f"{medals[i]} *{names[k]}*: {pct(x.qr)} ({x.Q} of {x.graded} qualified)"
            for i, (k, x) in enumerate(ranked[:3])))
    # 2. Green (beyond the top 3)
    top = {k for k, _ in ranked[:3]}
    green = [(k, x) for k, x in ranked if k not in top and is_green(x)]
    if green:
        msgs.append(f"🟢 *In the green (60%+) — {day_lbl}* ¡Muy bien!\n" +
                    "\n".join(f"• *{names[k]}* ({pct(x.qr)})" for k, x in green))
    # 3. 5 stars, grouped per recruiter
    fives = sorted((k, d[D].five) for k, d in people.items() if D in d and d[D].five)
    if fives:
        msgs.append("⭐ *5-star candidates* — ¡qué ojo! 👀\n" + "\n".join(
            f"• *{names[k]}*: " + ", ".join(_short(n) for n in ns) for k, ns in fives))
    # 4. Green streak — days without interviews are skipped (don't break it);
    #    announced only at 5, 10, 15... so it is news, not a daily list.
    streaks = []
    for k, d in people.items():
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
        msgs.append("🔥 *Green streak* — ¡imparables!\n" + "\n".join(
            f"• *{names[k]}*: {n} interview days in a row in the green"
            for n, k in sorted(streaks, reverse=True)))
    # 5. Personal best week — sent on Fridays for the week just ending.
    #    In the sample (not a Friday) it shows last week, labelled as such.
    if D.weekday() == 4 or sample:
        mon = _week_start(D) if D.weekday() == 4 else _week_start(D) - dt.timedelta(weeks=1)
        bests = []
        for k, d in people.items():
            this, g = week_qr(d, mon)
            if g < MIN_WEEK or not (GREEN_LO <= this < GREEN_HI):
                continue
            past = [week_qr(d, mon - dt.timedelta(weeks=i)) for i in range(1, RECORD_LOOKBACK + 1)]
            past = [q for q, gg in past if gg >= MIN_WEEK and q < GREEN_HI]
            if len(past) >= 3 and this > max(past):
                bests.append((this, k))
        if bests:
            fri = mon + dt.timedelta(days=4)
            msgs.append(f"📈 *Personal best week* ¡Récord personal! ({mon.month}/{mon.day}–{fri.month}/{fri.day}, "
                        f"your best in {RECORD_LOOKBACK} weeks)\n" + "\n".join(
                f"• *{names[k]}*: {pct(q)}" for q, k in sorted(bests, reverse=True)))
    # 6. Sheet up to date
    tidy = sorted(names[k] for k, d in people.items()
                  if D in d and d[D].rows and d[D].missing == 0)
    if tidy:
        msgs.append(f"📝 *ARS sheet 100% complete for {day_lbl}* (Qualify + stars on every interview)\n"
                    + ", ".join(f"*{n}*" for n in tidy) + " — ¡gracias! 🙏")
    if msgs:
        msgs.append(pick(CLOSERS, D))
    return msgs


# LUCY'S VOICE: English with a few Spanish phrases riding along, never full
# Spanish sentences -- same rule as the sales channels (Megan 2026-10-06, see
# icd_alerts/gap_callouts.py). Eve 12/2: "mixear espanol e ingles como Lucy".
# One line per pool, picked by the date so a rerun of the same day says the same.
CLOSERS = [
    "¡Eso es! 🙌", "¡Qué equipo! 💪", "¡Vamos! 🔥", "Keep it up, ¡cracks! 🚀",
    "¡Bien ahí! 👏", "That's how it's done, ¡felicidades! 🎉",
]
MORNING = [
    "☀️ ¡Buenos días, team! Let's rock today's interviews! 🎤",
    "☀️ New day, new candidates — ¡vamos con todo! 💪",
    "☀️ ¡Arriba, equipo! Let's find some stars today ⭐",
    "☀️ Coffee ready? ☕ ¡A romperla! Let's make today's interviews count 🚀",
    "☀️ ¡Buenos días! Every interview is a chance to find the next top rep 💼",
]
RECORDING_LINE = ("🎥 Friendly reminder: record every 1st round interview and upload it, "
                  "¡no te olvides! It helps us coach and celebrate your best calls.")


def pick(pool: list, D: dt.date, salt: int = 0) -> str:
    return pool[(D.toordinal() + salt) % len(pool)]


def morning_message(D: dt.date) -> str:
    """Mon-Fri morning, before interviews start: pep talk + recording reminder."""
    return pick(MORNING, D) + "\n" + RECORDING_LINE


def last_workday(today: dt.date) -> dt.date:
    d = today - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="YYYY-MM-DD (default: last weekday)")
    ap.add_argument("--dry-run", action="store_true", help="print only")
    ap.add_argument("--cached", action="store_true", help="reuse the last pull")
    ap.add_argument("--send-sample", action="store_true",
                    help="post to the Perla + Camila + Eve group DM")
    a = ap.parse_args(argv)

    D = dt.date.fromisoformat(a.day) if a.day else last_workday(dt.date.today())
    data = (json.loads(CACHE.read_text(encoding="utf-8")) if a.cached and CACHE.exists()
            else pull_rows())
    msgs = build(data, D, sample=a.send_sample or a.dry_run)
    morning = morning_message(dt.date.today())
    evening = "\n\n".join(msgs)           # end of day = ONE Lucy message, all blocks
    print(f"\nday {D}  rows {len(data['rows'])}\n")
    print("--- MORNING (Mon-Fri) ---\n" + morning + "\n")
    print("--- END OF DAY (Mon-Fri) ---\n" + evening)
    if a.send_sample and not a.dry_run:
        from automations.shared.slack_metrics_post import _client
        cl = _client()
        ch = cl.conversations_open(users=",".join(SAMPLE_USERS))["channel"]["id"]
        head = (f"🧪 *SAMPLE — Lucy recruiter shoutouts* (real ARS data for "
                f"{D.strftime('%a')} {D.month}/{D.day}). Nothing posted to the channel yet. "
                "Lucy would send two messages a day:\n"
                "• Green = 60%+ qualified (Camila 12/2).\n"
                "• Streaks post only at 5, 10, 15… days. Personal best posts on Fridays.\n"
                "• 5-star: the candidate's picture comes next.")
        cl.chat_postMessage(channel=ch, text=head)
        cl.chat_postMessage(channel=ch, text="*1) Morning:*\n\n" + morning)
        cl.chat_postMessage(channel=ch, text="*2) End of day:*\n\n" + evening)
        print(f"sent 3 messages to {ch}")


if __name__ == "__main__":
    main()
