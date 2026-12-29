"""Add a new start to Apex the DAY THEY SHOW UP, not the Thursday after.

Megan, 2026-12-28: "we need to just get it where they get added the same day
they show up".

WHY THE DAY MATTERS. The add used to run Thursday or Friday of somebody's
first week (`run.GOOD_DAYS`). Anybody let go in between reached Apex already
terminated in OwnerVille -- and Apex keeps such a record read-only, maintained
through TeleMapper with no Status buttons at all -- so there was no setting
them Active from here afterwards. On the week of 2026-12-14 that left most of
a cohort sitting at terminated and nothing on our side could move them.
Adding on the day they turn up puts the record in before that can happen.

WHAT THIS DOES. It watches the OBCL board for today's arrivals and hands them
to the office's own box, which does the typing (`eco_run.run_week`). It opens
no browser and types nothing itself: one board read, one relay job.

NAMES IT HAS ALREADY HANDED OVER ARE NOT HANDED OVER AGAIN. The board is
ticked through the day -- somebody marked at 08:10 and somebody at 14:30 are
both "today" -- so this runs repeatedly and queues only the names that are
new since its last pass. A run with nothing new queues nothing, which is what
lets it be put on a short timer without filling the relay.

    python -m automations.apex_new_starts.same_day            # dry run
    python -m automations.apex_new_starts.same_day --live
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "output" / "apex_new_starts" / "same_day.json"

#: The office whose board is read. One for now; the enrolment list is what
#: widens this, not a second copy of the module.
OFFICE = "raf"

#: `apex_week` and not `apex_status`: this one TYPES. The relay allows the
#: kind already (OJ_KINDS), and `showed_up_on` in the payload is what narrows
#: the week to the day -- see icd_alerts.office_jobs.
JOB_KIND = "apex_week"


def _load(path: Path = STATE) -> Dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:          # noqa: BLE001 -- no state is an empty state
        return {}


def _save(st: Dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")


def showed_up_today(rows: List[Dict], today: dt.date, log=print) -> List[str]:
    """The people the board says turned up TODAY, by name.

    Reads through `from_the_board`, so the rules about who goes to Apex at
    all -- turned up, and a termination afterwards does not drop them -- are
    applied in exactly one place rather than restated here.
    """
    from automations.apex_new_starts import eco_run as E
    out = []
    for p in E.from_the_board(rows, log=lambda *a, **k: None):
        day = p.get("showed_up_on") or p.get("started")
        if day == today:
            name = ("%s %s" % (p.get("first_name") or "",
                               p.get("last_name") or "")).strip()
            if name:
                out.append(name)
    log("  the board says %d turned up on %s" % (len(out), today.isoformat()))
    return out


def run(*, live: bool = False, today: dt.date = None, office: str = OFFICE,
        log=print, path: Path = STATE, request_job=None,
        board_rows=None) -> Dict:
    """One pass. Returns what it did; never raises for correctness."""
    from automations.apex_new_starts import eco_run as E
    today = today or dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    reader = board_rows or E._board_rows
    # A BOARD THAT CANNOT BE READ IS NOT A DAY WITH NOBODY IN IT. "0 showed
    # up" here would quietly leave real people off payroll, so it is an error
    # and the next pass tries again.
    try:
        rows = reader(office, monday, log=log)
    except Exception as e:      # noqa: BLE001
        return {"status": "error",
                "error": "could not read the onboarding board: %s: %s"
                         % (type(e).__name__, str(e)[:200])}
    names = showed_up_today(rows, today, log=log)
    if not names:
        return {"status": "none", "day": today.isoformat(), "queued": []}

    st = _load(path)
    day_key = "%s/%s" % (office, today.isoformat())
    done = set(st.get("handed_over", {}).get(day_key) or [])
    fresh = [n for n in names if n not in done]
    if not fresh:
        log("  all %d were handed over already today" % len(names))
        return {"status": "none", "day": today.isoformat(), "queued": [],
                "already": sorted(done)}
    if not live:
        log("  (dry run) would hand over %d: %s" % (len(fresh),
                                                    ", ".join(fresh)))
        return {"status": "dry_run", "day": today.isoformat(), "would": fresh}

    if request_job is None:
        from automations.office_admin import relay_client as RC
        request_job = RC.request_job
    # BOTH, ON PURPOSE. `showed_up_on` narrows the week to the day and `only`
    # narrows it to these names: either alone would do, and a board that
    # changes between this read and the box's own read is why both go.
    # THE OFFICE'S OWN ANSWERS, CARRIED WITH THE JOB. An office computer has
    # NO GOOGLE ACCESS AT ALL, so it cannot read the enrolment tab where its
    # State Working In, State to be taxed in and rate of pay live -- the read
    # raises there, which `values.apex_values` can only treat as "nobody
    # answered", and every person is then held back for an answer the office
    # HAS given. That is not a guess: it happened to Raf's 12/12 send (26
    # counted, 0 ready) and again to this job's own 12/29 catch-up, where all
    # 42 held with "this office's enrolment has no State Working In" while the
    # office's row had said Texas for both since 11/24.
    #
    # A Lucy CAN read that tab, and this runs on one. Like `genders`, none of
    # these can add or remove a person from the week.
    #
    # UNREADABLE STAYS UNREADABLE: on failure the key is left off entirely
    # rather than sent empty, so the box falls back to its own read and a
    # person is still held back and named. A blank state must never be
    # mistaken for an answered one -- it lands on a tax record, where the
    # wrong state is both wrong and invisible.
    settings = {}
    try:
        from automations.icd_onboarding import office_steps as OS
        settings = {k: v for k, v in (OS.apex_settings(office) or {}).items()
                    if str(v or "").strip()}
        rate = OS.rate_of_pay(office)
        if str(rate or "").strip():
            settings["rate"] = str(rate).strip()
    except Exception as e:      # noqa: BLE001 -- a read we cannot do is not
        settings = {}           # a reason to lose the day
        log("  could not read this office's enrolment answers (%s) -- the box "
            "will try its own read" % type(e).__name__)
    payload = {"week_start": monday.isoformat(),
               "showed_up_on": today.isoformat(),
               "only": fresh}
    if settings:
        payload["office_settings"] = settings
        log("  carrying this office's answers: %s"
            % ", ".join(sorted(settings)))
    jid = request_job(office, JOB_KIND, payload, mode="live")
    st.setdefault("handed_over", {}).setdefault(day_key, [])
    st["handed_over"][day_key] = sorted(done | set(fresh))
    st.setdefault("jobs", []).append(
        {"job_id": jid, "day": today.isoformat(), "office": office,
         "names": fresh, "queued_at": dt.datetime.now().isoformat(
             timespec="seconds")})
    st["jobs"] = st["jobs"][-50:]
    # ONLY TODAY AND YESTERDAY ARE KEPT. The point of the record is "did this
    # pass already hand this person over"; a month of it is just a file.
    keep = {("%s/%s" % (office, (today - dt.timedelta(days=d)).isoformat()))
            for d in (0, 1)}
    st["handed_over"] = {k: v for k, v in st["handed_over"].items()
                         if k in keep}
    _save(st, path)
    log("  handed %d to %s (job %s): %s"
        % (len(fresh), office, jid, ", ".join(fresh)))
    return {"status": "queued", "day": today.isoformat(), "queued": fresh,
            "job_id": jid}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true",
                    help="actually hand today's arrivals to the office box. "
                         "Without it this only says who it would hand over.")
    ap.add_argument("--day", default="",
                    help="the day to treat as today (YYYY-MM-DD), for a "
                         "catch-up pass. Defaults to today.")
    ap.add_argument("--office", default=OFFICE)
    args = ap.parse_args(argv)
    day = None
    if args.day.strip():
        try:
            day = dt.date.fromisoformat(args.day.strip())
        except ValueError:
            print("refused: --day is not a date (YYYY-MM-DD)")
            return 2
    out = run(live=args.live, today=day, office=args.office)
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
