"""Review / Unperformable that Sterling never emails -- read off the portal.

Megan, 2026-12-09: "if they get marked unperformable or review we need to have
that as the status on the OBCL." Reception, the night before, had found them
by opening each order by hand.

WHY THE EMAILS ARE NOT ENOUGH. Sterling emails an ORDER's result. One search
inside a still-Pending order can sit at REVIEW for weeks with no email at all:
one 12/7 new start had State Search (Validator) at REVIEW from 11/25 while
the order read Pending, and this sync -- email only -- kept them at
"Taken - Pending". So for everybody still "Taken - Pending" on a current or
future week, the office's computer (which holds the Sterling login) opens the
order and says which searches are flagged: the `bg_services` office job,
automations/icd_alerts/sterling_status.py.

HOW IT FITS THE RUN. Asking is a relay job, answered within minutes by the
office's box, so a run COLLECTS what the last run asked and ASKS again at its
end -- the answer lands on the sheet one run later. The sync runs every hour
on the hour, 8am-9pm (deploy/com.alphalete.bg-check-sync.plist), and Megan
wants the BG status current every hour (2026-12-09), so EVERY run re-asks:
ASK_EVERY_H is 0.75, not 1, because runs land a few seconds under an hour
apart and a 1-hour cutoff would skip every other one. An answer older than
FRESH_H hours is not used.

WHAT IT MAY WRITE. Only forward, only from "Taken - Pending" (or anything
ranked below the flag): Review, or Unperformable. An email that says more --
a Score PASS, a FAIL -- always wins, because it is ranked at least as high and
decide() already chose it. Nothing here ever lowers a status.

OFF UNTIL MEGAN SAYS SO: with LIVE False a run asks, collects, and SAYS what
it would write ("[portal] would mark ..."), and writes nothing.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from automations.bg_check_sync import parse
from automations.bg_check_sync.parse import RANK

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "output" / "bg_check_sync" / "portal_jobs.json"

# The office whose box holds the Sterling login these orders live under.
OFFICE = "raf"
LIVE = True
ASK_EVERY_H = 0.75   # every hourly run (see the docstring)
FRESH_H = 30
JOB_KIND = "bg_services"

_FLAG_TO_STATUS = {"Review": parse.REVIEW, "Unperformable": parse.UNPERFORMABLE}


def _now() -> dt.datetime:
    return dt.datetime.now()


def _load(path: Path = STATE) -> Dict:
    try:
        return json.loads(path.read_text())
    except Exception:                                       # noqa: BLE001
        return {"jobs": [], "asked": {}, "verdicts": {}}


def _save(st: Dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, indent=1, sort_keys=True))


def _age_h(iso: str, now: dt.datetime) -> float:
    try:
        return (now - dt.datetime.fromisoformat(iso)).total_seconds() / 3600
    except Exception:                                       # noqa: BLE001
        return 1e9


def is_pending(status: str) -> bool:
    return (status or "").strip().lower() == parse.TAKEN_PENDING.lower()


# --- asking ------------------------------------------------------------------

def due(people: Iterable, st: Dict, now: dt.datetime) -> List:
    """The pending people not asked about in the last ASK_EVERY_H hours,
    each once."""
    seen, out = set(), []
    for p in people:
        if p.key in seen:
            continue
        seen.add(p.key)
        if _age_h(st.get("asked", {}).get(p.key, ""), now) >= ASK_EVERY_H:
            out.append(p)
    return out


def ask(people: Iterable, *, dry_run: bool, log=print, path: Path = STATE,
        request_job=None) -> Dict:
    """Hand the still-pending people to the office's box."""
    now = _now()
    st = _load(path)
    todo = due(people, st, now)
    if not todo:
        log("[portal] nobody pending is due a Sterling look")
        return {"asked": 0}
    names = [f"{p.first} {p.last}".strip() for p in todo]
    if dry_run:
        log(f"[portal] (dry-run) would ask Sterling about {len(todo)}: "
            + ", ".join(names))
        return {"asked": 0, "would": names}
    if request_job is None:
        from automations.office_admin import relay_client as RC
        request_job = RC.request_job
    payload = {"people": [{"first": p.first, "last": p.last} for p in todo]}
    jid = request_job(OFFICE, JOB_KIND, payload, mode="live")
    stamp = now.isoformat(timespec="seconds")
    st.setdefault("jobs", []).append({
        "job_id": jid, "queued": stamp,
        "people": [{"name": n, "key": p.key} for n, p in zip(names, todo)]})
    for p in todo:
        st.setdefault("asked", {})[p.key] = stamp
    st["jobs"] = st["jobs"][-50:]
    _save(st, path)
    log(f"[portal] asked Sterling (job {jid}) about {len(todo)}: " + ", ".join(names))
    return {"asked": len(todo), "job_id": jid}


# --- collecting --------------------------------------------------------------

def collect(*, log=print, path: Path = STATE, job_status=None) -> Dict[str, Dict]:
    """Read back every unanswered job; -> {person key: fresh answer}."""
    now = _now()
    st = _load(path)
    if job_status is None:
        from automations.office_admin import relay_client as RC
        job_status = RC.job_status
    for j in st.get("jobs", []):
        if j.get("collected"):
            continue
        try:
            s = job_status(OFFICE, j["job_id"])
        except Exception as e:                              # noqa: BLE001
            log(f"[portal] job {j['job_id']}: could not read ({type(e).__name__})")
            continue
        if not s.get("answered"):
            if _age_h(j["queued"], now) > FRESH_H:
                j["collected"] = now.isoformat(timespec="seconds")
                log(f"[portal] job {j['job_id']}: never answered -- given up")
            continue
        res = s.get("result") or {}
        if res.get("status") != "done":
            log(f"[portal] job {j['job_id']}: {res.get('status')} -- {res.get('error', '')}")
        by_name = {x["name"]: x["key"] for x in j.get("people", [])}
        for name, r in (res.get("people") or {}).items():
            key = by_name.get(name)
            if not key:
                continue
            st.setdefault("verdicts", {})[key] = {
                "name": name, "at": now.isoformat(timespec="seconds"),
                "status": r.get("status", ""), "verdict": r.get("verdict", ""),
                "flagged": list(r.get("flagged") or []), "why": r.get("why", "")}
        j["collected"] = now.isoformat(timespec="seconds")
    _save(st, path)
    fresh = {k: v for k, v in st.get("verdicts", {}).items()
             if _age_h(v.get("at", ""), now) <= FRESH_H}
    flagged = [v for v in fresh.values() if v.get("verdict") in _FLAG_TO_STATUS]
    if flagged:
        log("[portal] Sterling has flagged: " + "; ".join(
            f"{v['name']} -> {v['verdict']} ({', '.join(v['flagged'])})" for v in flagged))
    return fresh


# --- deciding ----------------------------------------------------------------

def overlay_one(decision, verdicts: Dict[str, Dict], *, live: bool = None,
                log=print) -> Optional[str]:
    """Raise this decision to the portal's flag when the emails say less.
    -> the status it would write, or None. Changes the decision only if live."""
    live = LIVE if live is None else live
    v = verdicts.get(decision.person.key)
    if not v or v.get("status") != "read":
        return None
    target = _FLAG_TO_STATUS.get(v.get("verdict", ""))
    if not target:
        return None
    proposed = decision.new_status or decision.person.current
    if RANK.get(target, 0) <= RANK.get(proposed, 0):
        return None                    # the sheet / the emails already say as much
    name = f"{decision.person.first} {decision.person.last}".strip()
    why = f"Sterling portal: {', '.join(v.get('flagged') or [])} at {v['verdict']}"
    if live:
        decision.new_status = target
        decision.reason = why
        log(f"[portal] {name}: {proposed or '(blank)'} -> {target} ({why})")
    else:
        log(f"[portal] would mark {name} {target} ({why}) -- portal writes are off")
    return target
