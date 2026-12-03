"""Card step 4.2: the side-by-side test week.

Megan 2026-11-27: "run it for the next week and make sure it matches before
taking it live", then "Lucy first" (a Lucy's AppStream login stays signed in;
the move to the offices' own computers comes at the end).

Each evening, Mon-Sat after 7:00 PM Central (the interviewers have typed the
day by then), once a day:
  1. fills the TEST COPY's week from AppStream (run.fill_week), so the copy
     always shows what the automation would have written;
  2. compares this week so far: AppStream vs what the interviewers typed on
     the REAL ARS tab (read only, never written);
  3. sends Megan and Camila a short summary in one Lucy group DM (11/27:
     previews go to Megan alone, never a test channel; 12/1 Megan: "I also want
     that dm of discrepancies to be sent to both Camila and I"). It leads with
     what doesn't match and the biggest reasons why (12/1: "too hard to
     understand at a glance where the discrepancies are").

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
TO = [MEGAN, CAMILA, PERLA]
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
        "Not typed on the ARS tab": "are in AppStream but not typed on the sheet yet",
        "Not in AppStream as showing up that day": "are on the sheet but didn't show up in AppStream that day",
        "Star Rating": "have a different star rating", "Ad Title": "have a different ad title",
        "Date 2nd Rd": "have a different 2nd-round date"}
# the Qualify patterns, in words
QUALIFY_WORDS = {
    # Camila 12/1: passed the 1st round, then said no to the 2nd = Qualify -> Answered ->
    # Not Booked; "everyone should use that one, if they are not, I'll talk with the team"
    ("Qualify", "Disqualify - Declined"): "said no to the 2nd round, but the sheet says *Declined*. "
                                          "Should be *Qualify \u2192 Answered \u2192 Not Booked* (Camila 12/1)",
    ("Disqualify", "Disqualify - Declined"): "AppStream says *Disqualified*, the sheet says *Declined*",
    ("Disqualify - Declined", "Disqualify"): "AppStream says *Declined*, the sheet says *Disqualified*",
    ("Qualify", "Disqualify"): "AppStream says *Qualified*, the sheet says *Disqualified*",
    ("Disqualify", "Qualify"): "AppStream says *Disqualified*, the sheet says *Qualified*",
}
ORDER = {label: i for i, (_, _, label) in enumerate(__import__(
    "automations.interviewer_retention.diffs", fromlist=["FIELDS"]).FIELDS)}   # the sheet's column order
QUIET_FLAGS = ("Not on the interviewer list", "interviews with Done By left blank")   # already a reason
# Megan 12/3: "can we pinpoint who isn't marking if they did the interview?" -- a blank
# Done By names the interviewer the sheet has; blank on BOTH sides is its own line
NOBODY = "have no interviewer anywhere: Done By blank in AppStream, and not typed on the sheet"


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
            parts.append(QUALIFY_WORDS.get((a, t), f"AppStream says *{a}*, the sheet says *{t}*"))
        elif _empty(t):
            if not (sheet_said_no and w in ("Answer Call", "Booked to 2nd")):   # not asked after a No
                sheet_blank.append((w, a))
        elif _empty(a):
            app_blank.append(w)
        else:
            parts.append(f"{w}: AppStream says *{a}*, the sheet says *{t}*")
    if sheet_blank:
        if len(sheet_blank) == 1:
            w, a = sheet_blank[0]
            parts.append(f"AppStream says *{a}*, the sheet left {w} blank")
        else:
            parts.append(f"the sheet left {_and([w for w, _ in sheet_blank])} blank")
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
        if what == "Name spelled differently":     # moves no number; stays on the Differences tab
            continue
        if what == "Not typed on the ARS tab" and len(r) > 5 and r[5] == fc.NOT_MARKED:
            lumps[NOBODY].add((when, who))
            continue
        if what == "Done By blank in AppStream":
            typed_by["(blank)" if _empty(t) else t] += 1
        if what in LUMP:
            lumps[LUMP[what]].add((when, who))
        elif what == "Interviewer" and a not in known:
            lumps[f"were interviewed by *{a}*, who isn't on our name list yet"
                  + (f" (the sheet calls her *{t}*)" if not _empty(t) else "")].add((when, who))
        else:
            fields[(when, who)].append((what, a, t))
    blank = LUMP["Done By blank in AppStream"]
    if blank in lumps and typed_by:                 # who the sheet says ran them
        lumps[blank + ". The sheet says: " + ", ".join(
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
             f"*{n['same']} of {both} people match the sheet exactly.* {n['differ']} don't."]
    if off:
        lines.append("")
        lines.append(":x: *Different*  (AppStream vs sheet)")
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
    lines.append(f"<{COPY_URL}|Every person: the 'Differences' tab>  (the real ARS tab is not touched)")
    return "\n".join(lines)


def dm_megan(text: str) -> str:
    """One group DM with Megan, Camila and Perla; if Slack won't open the group,
    each gets her own DM (same text), so nobody silently misses it."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    try:
        channel = client.conversations_open(users=",".join(TO))["channel"]["id"]
        return client.chat_postMessage(channel=channel, text=text).get("ts", "")
    except Exception as e:  # noqa: BLE001
        print(f"(group DM failed: {e}; sending one DM each)")
    ts = ""
    for uid in TO:
        channel = client.conversations_open(users=uid)["channel"]["id"]
        ts = client.chat_postMessage(channel=channel, text=text).get("ts", "") or ts
    return ts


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
    from automations.recruiting_report.fill import _retry, open_by_key   # Lucy 3 hits the read quota
    real = _retry(_retry(open_by_key, got["wb_id"]).worksheet, got["tab"])
    grid = _retry(real.get_all_values, value_render_option="UNFORMATTED_VALUE")
    typed = ck.interviews(grid)
    theirs = bx.week(typed, got["anchor"])
    # Megan 11/29: "see what isn't the same" -- person by person, on our copy
    from automations.interviewer_retention import diffs as df
    from automations.interviewer_retention import from_calendar as fc
    lo, hi = got["anchor"] - dt.timedelta(days=6), min(day, got["anchor"] - dt.timedelta(days=1))
    drows, n = df.differences(got["people"], df.typed_rows(grid, lo, hi), lo, hi)
    df.write_tab(wr.TEST_COPY, drows, n,
                 f"{got['tab']}: AppStream vs typed, Mon {lo.month}/{lo.day} to {hi:%a} {hi.month}/{hi.day}")
    totals = {b: (cmp._tot(got["boxes"][b], b), cmp._tot(theirs[b], b)) for b in ck.BLOCKS}
    text = summary(a.office, got["owner"], lo, hi, totals, drows, n, got["flags"], fc.load_names(a.office))
    print(text)
    if a.dm:
        dm_megan(text)
        print("sent to Megan + Camila")
    if a.due:
        _mark(now.date())


if __name__ == "__main__":
    raise SystemExit(main())
