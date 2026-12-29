"""Card step 4.2: the side-by-side test week.

Megan 2026-11-27: "run it for the next week and make sure it matches before
taking it live", then "Lucy first" (a Lucy's AppStream login stays signed in;
the move to the offices' own computers comes at the end).

Each evening, Mon-Sat after 7:00 PM Central (the interviewers have typed the
day by then), once a day:
  1. fills the TEST COPY's week from AppStream (run.fill_week), so the copy
     always shows what the automation would have written;
  2. compares this week so far: AppStream vs what the interviewers typed in
     Camila's web tracker (tracker.py; read only). It was the real ARS tab
     until 12/11; they stopped typing there (Megan 12/28: "use her sheet");
  3. sends Megan, Camila and Perla a short summary in one Lucy group DM
     (Megan alone on 12/28; the other two back 12/29 on her word). It leads with
     what doesn't match and the biggest reasons why (12/1: "too hard to
     understand at a glance where the discrepancies are").
  4. in the thread under it: that day's people by name, grouped by what to
     fix and where (12/4 Megan: "I want it posted like this in the thread").

    python -m automations.interviewer_retention.parallel --office 11280            # print only
    python -m automations.interviewer_retention.parallel --office 11280 --dm       # and DM Megan
    python -m automations.interviewer_retention.parallel --office 11280 --due --dm # the timer's tick
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Dict, List
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import boxes as bx
from automations.interviewer_retention import check as ck
from automations.interviewer_retention import compare as cmp
from automations.interviewer_retention import read as rd
from automations.interviewer_retention import run as runner
from automations.interviewer_retention import write as wr

CENTRAL = ZoneInfo("America/Chicago")
AFTER = dt.time(19, 0)
MEGAN = "U04G5HJBGFN"                      # resources/owner-slack-ids.md
CAMILA = "U07FWSYP3NV"                     # Camila Hornos Kraschinsky (ARS reports)
PERLA = "U07R68ZGHT6"                      # Perla Falabella (Megan 12/1: "add perla to the DM")
TO = [MEGAN, CAMILA, PERLA]                # Camila + Perla back on 12/29 (Megan: "Yes, add them")
LEDGER = rd.OUT_DIR / "parallel_done.json"
COPY_URL = f"https://docs.google.com/spreadsheets/d/{wr.TEST_COPY}/edit"


def _done() -> List[str]:
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8")).get("days", [])
    except Exception:  # noqa: BLE001
        return []


def _mark(day: dt.date) -> None:
    rd.OUT_DIR.mkdir(parents=True, exist_ok=True)
    days = (_done() + [day.isoformat()])[-60:]
    LEDGER.write_text(json.dumps({"days": days}, indent=1), encoding="utf-8")


def due(now: dt.datetime) -> bool:
    return now.weekday() < 6 and now.time() >= AFTER and now.date().isoformat() not in _done()


# the box totals, in the order the DM lists them: (block, key, plain name)
LINES = [("qualified", "Q", "Qualified"), ("qualified", "Di", "Disqualified"), ("qualified", "De", "Declined"),
         ("answered", "A", "Answered"), ("answered", "B", "Booked to 2nd"),
         ("second", "B", "2nd rounds booked"), ("second", "S", "Showed"), ("second", "NS", "No Show"),
         ("second", "RR", "Reschedule"), ("second", "C", "Cancelled")]
# Differences-tab kinds counted as one reason each, said in plain words
# (12/1 Megan: "I still don't understand the reasons")
LUMP = {"Done By blank in AppStream": "have no interviewer in AppStream (Done By left blank)",
        "Not typed in the tracker": "are in AppStream but not typed in the tracker yet",
        "Not in AppStream as showing up that day": "are in the tracker but didn't show up in AppStream that day",
        "Star Rating": "have a different star rating", "Ad Title": "have a different ad title",
        "Date 1st Rd": "have a different 1st-round date",
        "Date 2nd Rd": "have a different 2nd-round date"}
# the Qualify patterns, in words
QUALIFY_WORDS = {
    # Camila 12/1: passed the 1st round, then said no to the 2nd = Qualify -> Answered ->
    # Not Booked; "everyone should use that one, if they are not, I'll talk with the team"
    # Camila 12/4: said no IN the 1st interview = Declined is right; then AppStream
    # needs the *Decline* click, not "Declined Next Round" (= a no when called back)
    ("Qualify", "Disqualify - Declined"): "are *Declined Next Round* in AppStream but *Declined* in the tracker. "
                                          "Said no in the interview = click *Decline* in AppStream",
    ("Disqualify", "Disqualify - Declined"): "AppStream says *Disqualified*, the tracker says *Declined*",
    ("Disqualify - Declined", "Disqualify"): "AppStream says *Declined*, the tracker says *Disqualified*",
    ("Qualify", "Disqualify"): "AppStream says *Qualified*, the tracker says *Disqualified*",
    ("Disqualify", "Qualify"): "AppStream says *Disqualified*, the tracker says *Qualified*",
}
ORDER = {label: i for i, (_, _, label) in enumerate(__import__(
    "automations.interviewer_retention.diffs", fromlist=["FIELDS"]).FIELDS)}   # the sheet's column order
QUIET_FLAGS = ("Not on the interviewer list", "interviews with Done By left blank")   # already a reason
# Megan 12/3: "can we pinpoint who isn't marking if they did the interview?" -- a blank
# Done By names the interviewer the tracker has; blank on BOTH sides is its own line
NOBODY = "have no interviewer anywhere: Done By blank in AppStream, and not typed in the tracker"


def _empty(v: str) -> bool:
    return v in ("", "(blank)", "-")


def _and(items: List[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _say(diffs: List[tuple]) -> str:
    """One person's differences -> one plain sentence."""
    parts, sheet_blank, app_blank = [], [], []
    q = next(((a, t) for w, a, t in diffs if w == "Qualify"), None)
    sheet_said_no = bool(q) and q[1].startswith("Disqualify")
    for w, a, t in diffs:
        if w == "Qualify":
            parts.append(QUALIFY_WORDS.get((a, t), f"AppStream says *{a}*, the tracker says *{t}*"))
        elif _empty(t):
            if not (sheet_said_no and w in ("Answer Call", "Booked to 2nd")):   # not asked after a No
                sheet_blank.append((w, a))
        elif _empty(a):
            app_blank.append(w)
        else:
            parts.append(f"{w}: AppStream says *{a}*, the tracker says *{t}*")
    if sheet_blank:
        if len(sheet_blank) == 1:
            w, a = sheet_blank[0]
            parts.append(f"AppStream says *{a}*, the tracker left {w} blank")
        else:
            parts.append(f"the tracker left {_and([w for w, _ in sheet_blank])} blank")
    if app_blank:
        parts.append(f"AppStream has no {_and(app_blank)}")
    return "; ".join(parts)


def reasons(drows: List[List], names: Dict[str, str], top: int = 5) -> List[str]:
    """The Differences tab boiled down: people grouped by the SAME set of
    differences, biggest group first, each said as one plain sentence."""
    from collections import defaultdict
    known = set(names) | set(names.values())
    lumps: Dict[str, set] = defaultdict(set)
    fields: Dict[tuple, list] = defaultdict(list)
    from collections import Counter
    from automations.interviewer_retention import from_calendar as fc
    typed_by: Counter = Counter()
    for r in drows:
        when, who, what, a, t = r[0], r[1], r[2], r[3], r[4]
        if what == "Not typed in the tracker" and len(r) > 5 and r[5] == fc.NOT_MARKED:
            lumps[NOBODY].add((when, who))
            continue
        if what == "Done By blank in AppStream":
            typed_by["(blank)" if _empty(t) else t] += 1
        if what in LUMP:
            lumps[LUMP[what]].add((when, who))
        elif what == "Interviewer" and a not in known:
            lumps[f"were interviewed by *{a}*, who isn't on our name list yet"
                  + (f" (the tracker calls them *{t}*)" if not _empty(t) else "")].add((when, who))
        else:
            fields[(when, who)].append((what, a, t))
    blank = LUMP["Done By blank in AppStream"]
    if blank in lumps and typed_by:                 # who the tracker says ran them
        lumps[blank + ". The tracker says: " + ", ".join(
            f"*{k} {v}*" if i == 0 else f"{k} {v}" for i, (k, v) in enumerate(typed_by.most_common()))
              ] = lumps.pop(blank)
    groups: Dict[str, set] = dict(lumps)
    for person, diffs in fields.items():
        said = _say(sorted(set(diffs), key=lambda d: ORDER.get(d[0], 99)))
        if said:
            groups.setdefault(said, set()).add(person)
    out = []
    verbs = ("are ", "have ", "were ", "said ")         # reads on from "8 people ..."
    one = {"are ": "is ", "have ": "has ", "were ": "was "}
    for text, people in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:top]:
        n = len(people)
        if text.startswith(verbs):
            if n == 1:
                text = next((one[v] + text[len(v):] for v in one if text.startswith(v)), text)
            out.append(f"*{n}* {'person' if n == 1 else 'people'} {text}")
        else:
            out.append(f"*{n}* {'person' if n == 1 else 'people'}: {text}")
    return out


def summary(office: str, owner: str, lo: dt.date, hi: dt.date, totals: Dict, drows: List[List],
            n: Dict[str, int], flags: List[str], names: Dict[str, str]) -> str:
    """totals = {block: (AppStream totals, typed totals)} as compare._tot gives them."""
    when = f"{lo:%a} {lo.month}/{lo.day}" + ("" if hi == lo else f" to {hi:%a} {hi.month}/{hi.day}")
    same = [label for b, k, label in LINES if totals[b][0][k] == totals[b][1][k]]
    off = [(label, totals[b][0][k], totals[b][1][k]) for b, k, label in LINES if totals[b][0][k] != totals[b][1][k]]
    off.sort(key=lambda x: -abs(x[1] - x[2]))
    both = n["both"]
    lines = [f":test_tube: *Interviewer Retention test* \u00b7 {owner} ({office}) \u00b7 {when}",
             f"*{n['same']} of {both} people match the tracker exactly.* {n['differ']} don't."]
    if off:
        lines.append("")
        lines.append(":x: *Different*  (AppStream vs Camila's tracker)")
        lines += [f"\u2022 {label}: *{a}* vs *{t}*" for label, a, t in off]
    if same:
        lines.append(":white_check_mark: *Same:* " + " \u00b7 ".join(same))
    why = reasons(drows, names)
    if why:
        lines.append("")
        lines.append(":mag: *Why they don't match*")
        lines += [f"{i}. {w}" for i, w in enumerate(why, 1)]
    extra = [f for f in flags if not f.startswith(QUIET_FLAGS) and QUIET_FLAGS[1] not in f]
    lines += [f":warning: {f}" for f in extra]
    lines.append("")
    lines.append(f"<{COPY_URL}|Every person: the 'Differences' tab>  (Camila's tracker is only read)")
    return "\n".join(lines)


# Megan 12/4: "I want it posted like this in the thread" -- under the nightly DM,
# the day's people by name, grouped by what has to be fixed and where.
DAY_HEADS = [("doneby", 'NOT Marked "Done By" in AppStream'),
             ("star", "NO star rating in AppStream (skip a duplicate AppStream won't let you save)"),
             ("fus", "NO Follow Up Status in AppStream"),
             ("round2", "NO 2nd-round result in AppStream"),
             ("declined", 'Said no IN the interview? Click "Decline" in AppStream '
                          '("Declined Next Round" = said no when we called back)'),
             ("missing", "Missing from the tracker"),
             ("which", "Which one is right?")]
WORD = {"Qualify": "Qualified", "Disqualify": "Disqualified", "Disqualify - Declined": "Declined"}
QUIET = ("Ad Title",)                       # wording only; stays on the Differences tab


def _missing_detail(dd: Dict[str, tuple], skip: tuple) -> List[str]:
    """What AppStream has that the tracker left blank, in a few words."""
    got = {k: a for k, (a, t) in dd.items() if k not in skip and not _empty(a) and _empty(t)}
    out = []
    if "Answer Call" in got:
        out.append(got["Answer Call"])
    if "Booked to 2nd" in got:
        b = got["Booked to 2nd"]
        out.append(f"booked {got['Date 2nd Rd']}" if b == "Booked" and "Date 2nd Rd" in got else b)
    elif "Date 2nd Rd" in got:
        out.append(f"2nd round {got['Date 2nd Rd']}")
    if "Showed Up 2nd" in got:
        out.append(f"2nd round: {got['Showed Up 2nd']}")
    if "Offered" in got:
        out.append("offered" if got["Offered"].strip().upper() == "YES" else f"offered: {got['Offered']}")
    if "BOB" in got:
        out.append(got["BOB"] if got["BOB"].strip().upper() == "BOB" else f"BOB: {got['BOB']}")
    if "Star Rating" in got:
        out.append(got["Star Rating"].lower())
    return out


def day_breakdown(drows: List[List], n: Dict[str, int], d: dt.date, names: Dict[str, str],
                  left_out: "List[str] | None" = None) -> str:
    """One day's Differences rows -> the thread reply Megan wrote by hand on 12/4."""
    from collections import Counter, OrderedDict, defaultdict
    from automations.interviewer_retention import from_calendar as fc
    total = n["both"] + n["not_typed"] + n["not_in_appstream"]
    if not total:
        return ""                                   # never post an empty day
    known = set(names) | set(names.values())
    people: "OrderedDict[str, Dict]" = OrderedDict()
    for r in drows:
        p = people.setdefault(r[1], {"dd": {}, "a_int": r[5], "t_int": r[6]})
        p["dd"][r[2]] = (r[3], r[4])
    sec = defaultdict(list)
    doneby, which = [], OrderedDict()               # which: question text -> [names]
    for name, p in people.items():
        dd, a_int, t_int = p["dd"], p["a_int"], p["t_int"]
        if "Not typed in the tracker" in dd:
            if a_int == fc.NOT_MARKED:
                doneby.append(("", name))
            else:
                sec["missing"].append(f"{name} ({a_int})")
            continue
        if "Not in AppStream as showing up that day" in dd:
            which.setdefault("in the tracker, but not in AppStream as showing up that day", []).append(name)
            continue
        who = t_int if not _empty(t_int) else ("" if a_int == fc.NOT_MARKED else a_int)
        tag = f" ({who})" if who else ""
        if "Done By blank in AppStream" in dd:
            doneby.append((who, name))
        q = dd.get("Qualify")
        said_no = q == ("Qualify", "Disqualify - Declined")
        skip = ("Answer Call", "Booked to 2nd") if said_no else ()
        if said_no:
            sec["declined"].append(f"{name}{tag}")
        asks, r2 = [], []
        if q and not said_no:
            asks.append(f"{WORD.get(q[0], q[0])} or {WORD.get(q[1], q[1])}?")
        for k, (a, t) in dd.items():
            if k in skip or k in QUIET or k in ("Qualify", "Done By blank in AppStream"):
                continue
            if k == "Interviewer":
                if a in known:                      # a name not on our list is ours to fix
                    asks.insert(0, f"{a} or {t}?")
                continue
            if _empty(t):
                continue                            # sheet blank: "Missing from the tracker" below
            if _empty(a):
                if k == "Star Rating":
                    sec["star"].append(f"{name}{tag}")
                elif k in ("Answer Call", "Booked to 2nd"):
                    if f"{name}{tag}" not in sec["fus"]:
                        sec["fus"].append(f"{name}{tag}")
                else:                               # a later step AppStream hasn't got yet
                    r2.append(_missing_detail({k: (t, "")}, ())[0] if k != "Date 2nd Rd" else f"2nd round {t}")
                continue
            if k == "Date 1st Rd":
                asks.append(f"1st round {a} or {t}?")
            elif k == "Date 2nd Rd":
                asks.append(f"2nd round {a} or {t}?")
            elif k in ("Answer Call", "Booked to 2nd", "Star Rating"):
                asks.append(f"{a} or {t}?")
            else:
                asks.append(f"{k}: {a} or {t}?")
        if asks:
            which.setdefault(" ".join(asks), []).append(name)
        if r2:
            sec["round2"].append(f"{name}{tag}: sheet says {', '.join(r2)}")
        missing = _missing_detail(dd, skip + QUIET)
        if missing:
            sec["missing"].append(f"{name}{tag}: {', '.join(missing)}")
    paired = {nm for _, nm in doneby}               # not counted, but still somebody's to mark (12/28)
    doneby += [("", nm) for nm in left_out or [] if nm not in paired]
    if doneby:                                      # biggest interviewer first, "who did it?" last
        count = Counter(w for w, _ in doneby if w)
        doneby.sort(key=lambda x: (not x[0], -count[x[0]], x[0]))
        sec["doneby"] = [f"{nm} ({w})" if w else f"{nm} (who did it?)" for w, nm in doneby]
    sec["which"] = [f"{', '.join(nms)}: {q}" for q, nms in which.items()]
    when = f"{d:%a} {d.month}/{d.day}"
    if n["same"] == total and not left_out:
        return f"*{when}:* all {total} interviews matched :white_check_mark:"
    lines = [f"*{when}:* {n['same']} of {total} interviews matched. Goal: 100% \U0001F64C",
             "Lucy only reads AppStream, so it all has to be marked there."]
    i = 0
    for key, head in DAY_HEADS:
        if sec.get(key):
            i += 1
            lines += ["", f"*_{i}. {head}_*"] + [f"• {x}" for x in sec[key]]
    return "\n".join(lines)


def dm_megan(text: str, reply: str = "") -> str:
    """One DM to everyone in TO; if Slack won't open the group,
    each gets her own DM (same text), so nobody silently misses it. `reply`
    goes in the thread under it (12/4: the day's names). A failed reply raises,
    so the run shows as failed instead of looking delivered."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    try:
        channel = client.conversations_open(users=",".join(TO))["channel"]["id"]
        ts = client.chat_postMessage(channel=channel, text=text).get("ts", "")
        posted = [(channel, ts)]
    except Exception as e:  # noqa: BLE001
        print(f"(group DM failed: {e}; sending one DM each)")
        posted = []
        for uid in TO:
            channel = client.conversations_open(users=uid)["channel"]["id"]
            posted.append((channel, client.chat_postMessage(channel=channel, text=text).get("ts", "")))
    for channel, ts in posted:
        if reply and ts:
            client.chat_postMessage(channel=channel, text=reply, thread_ts=ts)
    return posted[-1][1] if posted else ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.parallel")
    ap.add_argument("--office", default="11280")
    ap.add_argument("--date", default="", help="YYYY-MM-DD (default: today, Central)")
    ap.add_argument("--due", action="store_true", help="the timer's tick: only Mon-Sat after 7 PM CT, once a day")
    ap.add_argument("--dm", action="store_true", help="send the summary to Megan's DM")
    a = ap.parse_args(argv)
    now = dt.datetime.now(CENTRAL)
    if a.due and not due(now):
        return 0
    day = dt.date.fromisoformat(a.date) if a.date else now.date()
    try:
        _run(a, now, day)
    except Exception as e:  # noqa: BLE001 -- record it for the Hub + alert, then fail loudly
        if a.dm:            # the scheduled pass only; a hand run just prints its error
            _record(ok=False, note=f"{type(e).__name__}: {str(e)[:250]}", day=day)
        raise
    if a.dm:
        _record(ok=True, note="", day=day)
    return 0


REPORT_ID = "interviewer_retention_test"           # slug-matches the Hub card id
REPORT_NAME = "Interviewer Retention \u2014 test week"


def _record(*, ok: bool, note: str, day: dt.date) -> None:
    """Card step 4.5: the run's outcome for the Hub card + a failure alert in
    #claudecorrections-and-requests (run_manifest does the alert). Best effort:
    a broken record never hides the run's own result."""
    try:
        from automations.shared import run_manifest as rm
        if ok:
            rm.mark_clean(REPORT_ID, kind="step")
        else:
            rm.write_manifest(REPORT_ID, failed=["test week run"], kind="step", note=note,
                              remediation=rm.make_remediation(
                                  reason=f"The Interviewer Retention test run on Lucy 3 failed: {note}",
                                  fix=f"Re-run on Lucy 3: rerun interviewer_retention_test --date {day.isoformat()}"))
        from automations.day_orchestrator import hub_publish as hp
        hp.publish_done(REPORT_ID, REPORT_NAME, status="success" if ok else "failed")
    except Exception as e:  # noqa: BLE001
        print(f"(could not record the run for the Hub: {e})")


def _run(a, now: dt.datetime, day: dt.date) -> None:
    got = runner.fill_week(a.office, day, sheet=wr.TEST_COPY, dry_run=False, show=lambda *x: None)
    from automations.interviewer_retention import from_calendar as fc
    from automations.interviewer_retention import tracker as tr
    names = fc.load_names(a.office)
    grid = tr.grid(got["owner"], names)
    typed = ck.interviews(grid)
    theirs = bx.week(typed, got["anchor"])
    # Megan 11/29: "see what isn't the same" -- person by person, on our copy
    from automations.interviewer_retention import diffs as df
    lo, hi = got["anchor"] - dt.timedelta(days=6), min(day, got["anchor"] - dt.timedelta(days=1))
    drows, n = df.differences(got["people"], df.wide_rows(grid, lo, hi), lo, hi)
    df.write_tab(wr.TEST_COPY, drows, n,
                 f"{got['tab']}: AppStream vs Camila's tracker, Mon {lo.month}/{lo.day} to {hi:%a} {hi.month}/{hi.day}")
    totals = {b: (cmp._tot(got["boxes"][b], b), cmp._tot(theirs[b], b)) for b in ck.BLOCKS}
    text = summary(a.office, got["owner"], lo, hi, totals, drows, n, got["flags"], names)
    # 12/4 Megan: the day's names under the DM, grouped by what to fix
    day_rows, day_n = df.differences(got["people"], df.wide_rows(grid, hi, hi), hi, hi)
    reply = day_breakdown(day_rows, day_n, hi, names,
                          [p["name"] for p in got["left_out"] if p["date1"] == hi])
    print(text)
    print("\n--- thread ---\n" + reply)
    if a.dm:
        dm_megan(text, reply)
        print("sent to Megan, Camila and Perla (+ the day's names in the thread)")
    if a.due:
        _mark(now.date())


if __name__ == "__main__":
    raise SystemExit(main())
