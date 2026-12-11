"""New Script Tracker -- is the new 1st round script getting 2nd rounds to show?

Megan, 2026-12-11: "I'm testing out a new script with Valentina [Rusconi]
specifically. She's starting today with it. I want to track her % now to see
if we can get her up to 80%. I want a slack update at the end of each day that
she does interviews, showing us day over day if we're getting better or worse."

WHAT IT COUNTS (Camila's ARS web, "ARS Interview Tracker - data" -> 'Interviews',
one row per candidate):
  * Only candidates whose 1st round she did ON OR AFTER the person's start
    date -- the ones who heard the new script. The ARS boxes count a 2nd round
    on the day it HAPPENS, so for the first days they are still old-script
    candidates; mixing them in would credit (or blame) the script for
    interviews it was never in.
  * A 2nd round counts on its own date (Date 2nd Rd), like the ARS boxes.
    Showed = 'Showed' in 'Showed Up to 2nd Round'; No Show / Cancelled /
    Reschedule Requested = didn't show.
  * A 2nd round whose result isn't typed yet is NOT counted as a no-show: it
    is left out and named ("1 not marked yet"), and counts the evening it is
    marked -- every post recounts from scratch.

WHEN: one Slack DM per person, ~7 PM Central, Mon-Sat, only on a day the
person did 1st rounds or had new-script 2nd rounds. Nothing on a quiet day
(no blank posts). Megan 12/11 (later): count her 1st rounds from 12/11 (first show-up results Mon 12/14),
before-the-script = 61% (her 4-week Excel line), an Excel-style chart of the
last 7 days in the post (chart.py), and a live sheet with every day
(sheet.py, config 'sheet_id'), rewritten on every 7 PM pass.

    python -m automations.new_script_tracker.run                     # print today's message, send nothing
    python -m automations.new_script_tracker.run --date 2026-12-14   # another day, send nothing
    python -m automations.new_script_tracker.run --send              # send today's now (asks nobody: hand runs only)
    python -m automations.new_script_tracker.run --scheduled --send  # the timer's pass (7 PM Central, once a day)
    python -m automations.new_script_tracker.run --baseline          # print each person's before-the-script %
    python -m automations.new_script_tracker.run --sheet             # update the live sheet, send nothing
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CONFIG = HERE / "config.json"
OUT_DIR = REPO / "output" / "new_script_tracker"
PAUSE_FLAG = OUT_DIR / "PAUSED"
REPORT_ID = "new_script_tracker"
REPORT_NAME = "New Script Tracker"
SEND_HOUR_CT = 19                       # 7 PM Central
SEND_WEEKDAYS = {0, 1, 2, 3, 4, 5}      # Mon-Sat (2nd rounds run Mon-Sat)
LUCY_USER_ID = "U0BCG8F9B5Z"              # "Lucy Reporting" (every Lucy's user token)

DATE1, WHO, BOOKED = "Date 1st Rd", "1st Round Interviewer", "Booked to 2nd Rd"
DATE2, SHOWED = "Date 2nd Rd", "Showed Up to 2nd Round"


# ------------------------------------------------------------------ helpers
def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def parse_date(s) -> Optional[dt.date]:
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
        except ValueError:
            pass
    return None


def day_label(d: dt.date) -> str:
    """'Fri 12/12' -- no %-d (Windows strftime has no '-' flag)."""
    return f"{d:%a} {d.month}/{d.day}"


def pct(showed: int, marked: int) -> Optional[float]:
    return showed / marked if marked else None


def fmt_pct(p: Optional[float]) -> str:
    return "-" if p is None else f"{round(p * 100)}%"


def arrow(now: Optional[float], before: Optional[float]) -> str:
    """Whole-percent compare, so 59.6% vs 60.1% (both shown as 60%) is 'same'."""
    if now is None or before is None:
        return ""
    a, b = round(now * 100), round(before * 100)
    return "⬆️" if a > b else ("⬇️" if a < b else "➡️")


def load_config(path: Path = CONFIG) -> List[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["people"]


def sheet_id(path: Path = CONFIG) -> str:
    return (json.loads(path.read_text(encoding="utf-8")).get("sheet_id") or "").strip()


# ------------------------------------------------------------------ counting
class Cand:
    """One candidate row of the web, reduced to what the tracker needs."""
    __slots__ = ("d1", "booked", "d2", "result")

    def __init__(self, row: dict):
        self.d1 = parse_date(row.get(DATE1))
        self.booked = norm(row.get(BOOKED)) == "booked"
        self.d2 = parse_date(row.get(DATE2)) if self.booked else None
        self.result = norm(row.get(SHOWED))          # '' = not marked yet

    @property
    def marked(self) -> bool:
        return bool(self.result)

    @property
    def showed(self) -> bool:
        return self.result == "showed"


def candidates(rows: Iterable[dict], name: str) -> List[Cand]:
    want = norm(name)
    out = []
    for r in rows:
        if norm(r.get(WHO)) == want:
            c = Cand(r)
            if c.d1 is not None:
                out.append(c)
    return out


def second_rounds(cands: Iterable[Cand], start: dt.date) -> List[Cand]:
    """New-script candidates (1st round on/after start) booked to a dated 2nd round."""
    return [c for c in cands if c.d1 >= start and c.booked and c.d2 is not None]


def tally(rounds: Iterable[Cand]) -> Dict[str, int]:
    rounds = list(rounds)
    return {"booked": len(rounds),
            "marked": sum(c.marked for c in rounds),
            "showed": sum(c.showed for c in rounds),
            "unmarked": sum(not c.marked for c in rounds)}


def baseline(cands: Iterable[Cand], start: dt.date, weeks: int = 4) -> dict:
    """Before the script: the person's own 1st rounds in the `weeks` weeks
    before `start`, booked to a 2nd round that has a result -- the same count
    the tracker uses afterwards."""
    lo = start - dt.timedelta(days=7 * weeks)
    old = [c for c in cands if lo <= c.d1 < start and c.booked and c.d2 is not None and c.marked]
    return {"from": lo.isoformat(), "to": (start - dt.timedelta(days=1)).isoformat(),
            "showed": sum(c.showed for c in old), "marked": len(old)}


def baseline_pct(person: dict) -> Optional[float]:
    """Before the script. A fixed 'pct' (Megan 12/11: 61%) wins; else counted."""
    b = person.get("baseline") or {}
    if b.get("pct") is not None:
        return float(b["pct"])
    return pct(b.get("showed", 0), b.get("marked", 0))


def history(cands: List[Cand], person: dict, upto: dt.date) -> List[dict]:
    """One row per day from the start date to `upto` on which the person did
    1st rounds or had new-script 2nd rounds -- the live sheet's rows and the
    chart's bars. 'since' = the running % through that day."""
    start = dt.date.fromisoformat(person["start"])
    rounds = second_rounds(cands, start)
    days = sorted({c.d2 for c in rounds if c.d2 <= upto} |
                  {c.d1 for c in cands if start <= c.d1 <= upto})
    out = []
    for d in days:
        t = tally(c for c in rounds if c.d2 == d)
        run_ = tally(c for c in rounds if c.d2 <= d)
        firsts = [c for c in cands if c.d1 == d]
        out.append({"day": d, **t, "pct": pct(t["showed"], t["marked"]),
                    "since": pct(run_["showed"], run_["marked"]),
                    "firsts": len(firsts), "firsts_booked": sum(c.booked for c in firsts)})
    return out


def day_stats(cands: List[Cand], person: dict, day: dt.date) -> dict:
    """Everything one evening's message needs, for `day`."""
    start = dt.date.fromisoformat(person["start"])
    rounds = second_rounds(cands, start)
    upto = [c for c in rounds if c.d2 <= day]
    today = tally(c for c in rounds if c.d2 == day)
    # The last earlier day with a marked new-script 2nd round = "yesterday".
    prev_days = sorted({c.d2 for c in upto if c.d2 < day and c.marked})
    prev_day = prev_days[-1] if prev_days else None
    prev = tally(c for c in rounds if prev_day and c.d2 == prev_day)
    total = tally(upto)
    total_prev = tally(c for c in upto if prev_day and c.d2 <= prev_day)
    firsts = [c for c in cands if c.d1 == day]
    return {
        "name": person["name"], "day": day, "start": start, "goal": person.get("goal"),
        "baseline": baseline_pct(person),
        "today": today, "today_pct": pct(today["showed"], today["marked"]),
        "prev_day": prev_day, "prev_pct": pct(prev["showed"], prev["marked"]),
        "total": total, "total_pct": pct(total["showed"], total["marked"]),
        "total_prev_pct": pct(total_prev["showed"], total_prev["marked"]) if prev_day else None,
        "firsts": len(firsts) if day >= start else 0,
        "firsts_booked": sum(c.booked for c in firsts) if day >= start else 0,
        "coming_up": sum(1 for c in rounds if c.d2 > day),
        "next_2nd": min((c.d2 for c in rounds if c.d2 > day), default=None),
    }


# ------------------------------------------------------------------ the message
def message(s: dict) -> Optional[str]:
    """The DM text, or None on a day with nothing to say (no 1st rounds, no
    new-script 2nd rounds): never a blank post."""
    t, tot = s["today"], s["total"]
    if not s["firsts"] and not t["booked"]:
        return None
    lines = [f"📈 *{s['name']} · New 1st Round Script* — {day_label(s['day'])}"]
    if t["marked"]:
        line = f"• *Today's 2nd rounds:* {t['showed']} of {t['marked']} showed — *{fmt_pct(s['today_pct'])}*"
        if s["prev_day"] is not None:
            line += (f" {arrow(s['today_pct'], s['prev_pct'])} "
                     f"from {fmt_pct(s['prev_pct'])} on {day_label(s['prev_day'])}")
        lines.append(line)
    elif t["booked"]:
        lines.append(f"• *Today's 2nd rounds:* {t['booked']} booked, none marked yet")
    if tot["marked"]:
        line = (f"• *Since {s['start'].month}/{s['start'].day}:* {tot['showed']} of "
                f"{tot['marked']} showed — *{fmt_pct(s['total_pct'])}*")
        if s["total_prev_pct"] is not None:
            line += f" {arrow(s['total_pct'], s['total_prev_pct'])} from {fmt_pct(s['total_prev_pct'])}"
        lines.append(line)
    goal = []
    if s["goal"] is not None:
        goal.append(f"Goal *{fmt_pct(s['goal'])}*")
    if s["baseline"] is not None:
        goal.append(f"{'b' if goal else 'B'}efore the script *{fmt_pct(s['baseline'])}*")
    if goal:
        lines.append("• " + " · ".join(goal))
    # Megan 12/11 trimmed the post to: title, (2nd round lines), goal line, the
    # live sheet link, then the chart -- no 1st rounds line, no "first results" line.
    if tot["unmarked"]:
        n = tot["unmarked"]
        lines.append(f"_{n} 2nd round{'s' if n != 1 else ''} not marked yet "
                     f"— counted once marked._")
    return "\n".join(lines)


# ------------------------------------------------------------------ sending
def scheduled_gate(now_ct: dt.datetime, sent_flag: Path) -> Optional[str]:
    """Why the timer's pass should NOT send, or None to go ahead. launchd fires
    hourly on the Mac's own clock; only the 7 PM Central fire sends, once."""
    if PAUSE_FLAG.exists():
        return f"PAUSED ({PAUSE_FLAG} exists; delete it to resume)"
    if now_ct.weekday() not in SEND_WEEKDAYS:
        return f"{now_ct:%A} is not a send day (Mon-Sat)"
    if now_ct.hour != SEND_HOUR_CT:
        return f"{now_ct:%H:%M} Central is not the {SEND_HOUR_CT}:00 send hour"
    if sent_flag.exists():
        return f"already done today ({sent_flag.name})"
    return None


def send(text: str, users: List[str], image: Optional[Path] = None) -> str:
    """One post from Lucy, with the chart attached when there is one. `users`
    = Slack user ids (Lucy opens that DM / group DM), or ONE conversation id
    (C/G...) of an existing group Lucy is a member of. Returns the channel id."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    me = client.auth_test().get("user_id")
    if me != LUCY_USER_ID:      # Megan's laptop token is HER: never DM "as Megan"
        raise SystemExit(f"refusing to send: this machine's Slack token is {me}, not Lucy "
                         f"({LUCY_USER_ID}). Send from a Lucy: lucy rerun {REPORT_ID} -- --send")
    if len(users) == 1 and users[0][:1] in ("C", "G"):
        channel = users[0]
        try:
            members = client.conversations_members(channel=channel, limit=200)["members"]
        except Exception as e:                      # noqa: BLE001 -- not_in_channel / channel_not_found
            members, why = [], e
        else:
            why = "not a member"
        if LUCY_USER_ID not in members:
            raise SystemExit(f"refusing to send: Lucy is not in conversation {channel} ({why}). "
                             f"Someone in it must add Lucy Reporting first.")
    else:
        channel = client.conversations_open(users=",".join(users))["channel"]["id"]
    if image is not None:
        client.files_upload_v2(channel=channel, file=str(image), filename=Path(image).name,
                               title="2nd Round Show-Up — last 7 days", initial_comment=text)
    else:
        client.chat_postMessage(channel=channel, text=text, unfurl_links=False, unfurl_media=False)
    return channel


def now_ct() -> dt.datetime:
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo("America/Chicago"))


def read_rows() -> List[dict]:
    from automations.shared import ars_web_rows
    return ars_web_rows.read_web()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--send", action="store_true", help="really send the DM (default: print only)")
    ap.add_argument("--scheduled", action="store_true", help="the timer's pass: 7 PM Central, Mon-Sat, once")
    ap.add_argument("--baseline", action="store_true", help="print each person's before-the-script %%")
    ap.add_argument("--sheet", action="store_true", help="also update the live sheet (the timer's pass always does)")
    a = ap.parse_args(argv)

    if (not a.send and not a.sheet) or a.baseline:
        # A print-only run delivers nothing: keep the Hub's hand-run hook from
        # marking the card as ran (automations/shared/hub_autopublish.py).
        try:
            from automations.shared import hub_autopublish
            hub_autopublish.nothing_to_report()
        except Exception:                           # noqa: BLE001
            pass
    now = now_ct()
    day = dt.date.fromisoformat(a.date) if a.date else now.date()
    flag = OUT_DIR / f"sent-{day.isoformat()}.txt"
    if a.scheduled:
        why = scheduled_gate(now, flag)
        if why:
            print(f"  scheduled pass: nothing to do -- {why}")
            return 0

    people = load_config()
    rows = read_rows()
    print(f"  ARS web 'Interviews': {len(rows)} rows")
    done = []
    for person in people:
        cands = candidates(rows, person["name"])
        if a.baseline:
            b = baseline(cands, dt.date.fromisoformat(person["start"]))
            print(f"  {person['name']}: before the script {b['showed']}/{b['marked']} = "
                  f"{fmt_pct(pct(b['showed'], b['marked']))} (1st rounds {b['from']} .. {b['to']})")
            continue
        s = day_stats(cands, person, day)
        text = message(s)
        print(f"  {person['name']}: {len(cands)} candidate rows; {day_label(day)}: "
              f"{s['firsts']} 1st rounds, new-script 2nd rounds today {s['today']}, since start {s['total']}")
        hist = history(cands, person, day)
        url = ""
        sid = sheet_id()
        if sid and (a.send or a.sheet):
            # The live sheet is rewritten on every timer pass, quiet days too, so a
            # 2nd round marked late fixes its day.
            from automations.new_script_tracker import sheet as live
            url = live.sync(sid, person, hist, person.get("goal"), baseline_pct(person), now)
        elif sid:
            url = f"https://docs.google.com/spreadsheets/d/{sid}/edit"
        if text is None:
            print("    no 1st rounds and no new-script 2nd rounds today -- nothing sent")
            continue
        if url:
            text += f"\n📊 <{url}|Live sheet>"
        from automations.new_script_tracker import chart
        png = chart.render(hist, name=person["name"], start=s["start"], goal=person.get("goal"),
                           before=baseline_pct(person),
                           path=OUT_DIR / f"{norm(person['name']).replace(' ', '-')}-{day.isoformat()}.png")
        print("    ---- message ----\n" + "\n".join("    " + l for l in text.splitlines()))
        print(f"    chart: {png or 'none (no 2nd round results yet)'}")
        if a.send:
            ch = send(text, person["send_to"], image=png)
            print(f"    sent to {', '.join(person['send_to'])} (channel {ch})")
            done.append(person["name"])
        else:
            print("    (print only -- add --send to send)")
    if a.scheduled and a.send:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        flag.write_text(f"{now.isoformat()} sent: {', '.join(done) or 'nothing (quiet day)'}\n",
                        encoding="utf-8")
        try:
            from automations.day_orchestrator import hub_publish
            hub_publish.publish_done(REPORT_ID, REPORT_NAME, "success")
        except Exception as e:                      # noqa: BLE001 -- the Hub is best-effort
            print(f"  note: Hub publish failed: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
