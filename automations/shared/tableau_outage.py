"""One alert when Tableau is down, instead of one per report.

Megan 2026-12-31, after 12/15: Tableau was down from before 4am until about
5:20 PM and every report that needed it alerted by itself (109 posts that day,
a normal day has about 30).

  * DOWN  = this Lucy's own pulls (tableau_ledger) keep failing, across several
            reports, with not one good pull in between. 12/15 had 408 failed
            pulls on Lucy 1; 12/30, a normal day, had 4.
  * While down, a failure alert for a report that needs Tableau is NAMED in the
    one post's thread instead of opening its own. Everything else alerts as
    always: reports that don't use Tableau, findings, held emails, and anything
    marked as needing a person.
  * BACK  = good pulls again. The post closes, and RERUN_AFTER later any report
            that was named and still hasn't run clean gets listed in one post,
            so nothing that was folded in can be forgotten.

Every doubt goes to the normal alert: no proof of an outage, no Slack, any
error in here -> `fold` answers None and the report's own alert posts.
It re-runs nothing itself: these reports post to offices.

State: output/state/tableau_outage.jsonl, one line per event, per Lucy. Each
Lucy judges her own pulls; the post is shared, found by its key.

    python -m automations.shared.tableau_outage        # what it thinks now
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
STATE = REPO_ROOT / "output" / "state" / "tableau_outage.jsonl"

KEY = "tableau-outage"
LEFT_KEY = "tableau-outage-left"

WINDOW = dt.timedelta(hours=3)        # how far back a run of failures may reach
RECENT = dt.timedelta(minutes=45)     # ...and how fresh its last one must be
MIN_FAILS, MIN_REPORTS, MIN_VIEWS = 6, 2, 3
# ...and it must have gone on this long. Lucy 2 had two 10-13 minute bad patches
# (12/4 and 12/6) that cleared by themselves; 12/15 was at 30+ when called.
MIN_SPAN = dt.timedelta(minutes=20)
MIN_OK = 2                            # good pulls that prove it is back
RERUN_AFTER = dt.timedelta(minutes=90)
EPISODE_MAX = dt.timedelta(hours=36)

# Only these record a real success. A screenshot is logged before it loads, and
# the .csv path logs "ok" for the sign-in page too.
_PROOF_KINDS = ("crosstab", "viewdata")
_FAMILIES = ("failure-", "drop-", "standalone-")
# Ledger names that are a runner or a check, not a report.
_NOT_A_REPORT = ("day_orchestrator", "unknown", "session_proof_probes")


# ------------------------------------------------------------------ state ----

def _now() -> dt.datetime:
    return dt.datetime.now()


def _log(event: str, now: dt.datetime, **more) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(more, e=event, at=now.isoformat(
            timespec="seconds"))) + "\n")


def _episode(now: dt.datetime) -> List[dict]:
    """The events of the latest outage, oldest first; [] when there is none."""
    try:
        lines = STATE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: List[dict] = []
    for line in lines:
        try:
            ev = json.loads(line)
            ev["at"] = dt.datetime.fromisoformat(ev["at"])
        except (ValueError, KeyError, TypeError):
            continue
        if ev.get("e") == "down":
            out = []
        out.append(ev)
    if not out or out[0].get("e") != "down" or now - out[0]["at"] > EPISODE_MAX:
        return []
    return out


def _first(ep: List[dict], event: str) -> Optional[dict]:
    return next((e for e in ep if e["e"] == event), None)


def _waiting(ep: List[dict]) -> dict:
    """{report_id: label} of everything named in this outage."""
    return {e["report"]: e.get("label") or e["report"]
            for e in ep if e["e"] == "fold"}


# ------------------------------------------------------------- the verdict ----

def _pulls(now: dt.datetime, days: int = 2) -> List[dict]:
    from automations.shared import tableau_ledger
    out = []
    for r in tableau_ledger.load(days=days, end=now.date()):
        if r.get("kind") not in _PROOF_KINDS or r.get("cache") == "hit":
            continue
        try:
            out.append(dict(r, at=dt.datetime.fromisoformat(r["ts"])))
        except (ValueError, KeyError, TypeError):
            continue
    return sorted((r for r in out if r["at"] <= now), key=lambda r: r["at"])


def looks_down(pulls: List[dict], now: dt.datetime,
               since: Optional[dt.datetime] = None) -> Optional[dt.datetime]:
    """When the current run of failures began, or None if Tableau isn't down."""
    run = []
    for r in reversed(pulls):
        if r.get("ok") or now - r["at"] > WINDOW or (since and r["at"] <= since):
            break
        run.append(r)
    if (len(run) < MIN_FAILS or now - run[0]["at"] > RECENT
            or run[0]["at"] - run[-1]["at"] < MIN_SPAN
            or len({r.get("report") for r in run}) < MIN_REPORTS
            or len({r.get("view") for r in run}) < MIN_VIEWS):
        return None
    return run[-1]["at"]


# --------------------------------------------------------------- the post ----

def _machine() -> str:
    try:
        from automations.day_orchestrator import registry
        return registry.this_machine() or "This Lucy"
    except Exception:  # noqa: BLE001
        return "This Lucy"


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _post_down(since: dt.datetime, now: dt.datetime) -> bool:
    from automations.shared import incident_thread as inc
    who = _machine()
    got = inc.open_or_followup(
        key=KEY, title="*Tableau is down*",
        channel_line="*Tableau is down* — nothing has loaded for Lucy since %s"
                     % _clock(since),
        body=["No Tableau page has loaded on %s since %s."
              % (who, _clock(since)),
              "Reports that need Tableau are named in this thread instead of "
              "each posting its own alert.",
              "This closes itself when Tableau loads again. Any report that "
              "still hasn't run about 90 minutes later gets listed then.",
              "If only one Lucy is named here for a while, check that Lucy's "
              "Tableau sign-in first."],
        label=who, subjects=[who], day=now.date())
    return bool(got and got.get("ts"))


def _line(ep: List[dict]) -> str:
    names = sorted(set(_waiting(ep).values()), key=str.lower)
    return "*Waiting on Tableau, %s (%d):* %s" % (
        _machine(), len(names), ", ".join(names))


def _name_in_thread(ep: List[dict], now: dt.datetime) -> bool:
    """Write this Lucy's ONE list in the outage thread. False = the thread is
    closed or Slack refused, so the caller must alert the normal way."""
    from automations.shared import incident_thread as inc
    client = inc._client()
    live = inc.find_live(KEY, client=client, day=now.date())
    if not live or not live.get("ts"):
        return False
    text = _line(ep)
    mine = next((e for e in reversed(ep) if e["e"] == "line"
                 and e.get("parent") == live["ts"]), None)
    if mine:
        try:
            client.chat_update(channel=inc.CHANNEL, ts=mine["ts"], text=text)
            return True
        except Exception:  # noqa: BLE001 -- gone or refused: write a new one
            pass
    ts = inc._post(client, inc.CHANNEL, text, thread_ts=live["ts"])
    if not ts:
        return False
    _log("line", now, ts=ts, parent=live["ts"])
    return True


# ------------------------------------------------------------- the two hooks --

def _report_id(key: str) -> str:
    for p in _FAMILIES:
        if key.startswith(p):
            rid = key[len(p):]
            return rid[:-len("__watch")] if rid.endswith("__watch") else rid
    return ""


def _same(a: str, b: str) -> bool:
    return a.lower().replace("-", "_") == b.lower().replace("-", "_")


def _config_entry(rid: str) -> tuple:
    """(schedule id, entry) for a report id in either spelling."""
    from automations.day_orchestrator import registry
    for k, v in (registry.load_config().raw.get("reports") or {}).items():
        if _same(k, rid):
            return k, v
    return rid, {}


def _runs_as(key: str, rid: str, caller: str) -> tuple:
    """(schedule id, entry) of the run to repeat. A dropped section alerts from
    inside its own run, often under another name (an office, a manifest id), so
    the run's own id wins there."""
    if key.startswith("drop-") and caller not in _NOT_A_REPORT:
        sid, entry = _config_entry(caller)
        if entry:
            return sid, entry
    sid, entry = _config_entry(rid)
    if not entry:
        from automations.shared import incident_triage
        sid, entry = _config_entry(incident_triage.schedule_key(rid) or rid)
    return sid, entry


def _needs_tableau(rid: str, caller: str, pulls: List[dict],
                   since: dt.datetime) -> bool:
    """Is Tableau why this report failed? Its own pulls answer first; with none
    (it never got as far as pulling), what the schedule says it reads."""
    ids = [rid] + ([caller] if caller not in _NOT_A_REPORT else [])
    own = [r for r in pulls if r["at"] >= since
           and any(_same(str(r.get("report") or ""), i) for i in ids)]
    if own:
        return not own[-1].get("ok")
    entry = _runs_as("", rid, caller)[1]
    return (entry.get("source_type") == "tableau"
            or any(str(s).startswith("tableau")
                   for s in entry.get("data_sources") or []))


def _refresh(now: dt.datetime) -> tuple:
    """(events, pulls) after moving the state along: down -> back, or a new
    outage opened. events is [] unless an outage is on right now."""
    ep, pulls = _prepared(now), _pulls(now)
    back = _first(ep, "back")
    if ep and not back:
        good = [r for r in pulls if r.get("ok") and r["at"] > ep[0]["at"]]
        if len(good) < MIN_OK:
            if ep[-1]["at"].date() != now.date() and now.hour >= 4:
                _post_down(ep[0]["since_dt"], now)      # a new day's post
                _log("day", now)
                ep = _prepared(now)
            return ep, pulls
        _log("back", now, first_ok=good[0]["ts"])
        return [], pulls
    since = looks_down(pulls, now, back["at"] if back else None)
    if since and _post_down(since, now):
        _log("down", now, since=since.isoformat())
        return _prepared(now), pulls
    return [], pulls


def _prepared(now: dt.datetime) -> List[dict]:
    ep = _episode(now)
    if ep:
        try:
            ep[0]["since_dt"] = dt.datetime.fromisoformat(ep[0]["since"])
        except (KeyError, ValueError):
            ep[0]["since_dt"] = ep[0]["at"]
    return ep


def fold(key: str, *, label: str = "", needs_human: bool = False,
         now: Optional[dt.datetime] = None) -> Optional[dict]:
    """incident_thread asks before posting. A dict = it was named in the outage
    thread, post nothing. None = alert the normal way."""
    rid = _report_id(str(key or ""))
    if not rid or needs_human or _same(rid, "tableau_outage"):
        return None
    if rid.lower().replace("_", "-").startswith("tableau-stale"):
        return None                     # late numbers, not a failed pull
    try:
        from automations.shared import tableau_ledger
        now = now or _now()
        ep, pulls = _refresh(now)
        if not ep or not _needs_tableau(rid, tableau_ledger._caller_report(),
                                        pulls, ep[0]["since_dt"]):
            return None
        sid, entry = _runs_as(key, rid, tableau_ledger._caller_report())
        name = (entry.get("display_name") or "").strip() or sid
        if sid not in _waiting(ep):
            new = dict(e="fold", at=now, report=sid, label=name)
            if not _name_in_thread(ep + [new], now):
                return None
            _log("fold", now, report=sid, label=name)
        print("[incident] %s: named in the Tableau outage thread" % key,
              flush=True)
        # Same shape as a paused alert: nothing of its own to thread or edit.
        return {"ts": "", "new": False, "key": key, "text": "", "count": 0,
                "paused": True}
    except Exception as e:  # noqa: BLE001 -- never cost anybody an alert
        print("  ⚠ Tableau outage check failed (%s: %s) — alerting normally"
              % (type(e).__name__, str(e)[:100]), flush=True)
        return None


def _still_to_run(ep: List[dict], back: dt.datetime,
                  now: dt.datetime) -> List[tuple]:
    """Named in the outage and not clean since Tableau came back."""
    from automations.day_orchestrator import hub_publish
    out = []
    for rid, name in sorted(_waiting(ep).items()):
        entry = _config_entry(rid)[1]
        if not any(hub_publish.ran_ok_today(
                rid, day=d.isoformat(),
                report_name=entry.get("display_name") or "",
                after=back.isoformat(timespec="seconds"))
                for d in {back.date(), now.date()}):
            out.append((rid, name))
    return out


def tick(now: Optional[dt.datetime] = None) -> str:
    """Each Lucy's poll calls this: open, close, and the one follow-up post."""
    now = now or _now()
    from automations.shared import incident_thread as inc
    _refresh(now)
    ep = _episode(now)
    back = _first(ep, "back")
    if not ep:
        return "ok"
    if not back:
        return "down"
    if not _first(ep, "closed"):
        if not inc.ensure_closed(KEY, what="*Tableau* is loading again"):
            return "back"
        _log("closed", now)
    if _first(ep, "checked") or now - back["at"] < RERUN_AFTER:
        return "back"
    left = _still_to_run(ep, back["at"], now)
    if left:
        who = _machine()
        got = inc.open_or_followup(
            key=LEFT_KEY, title="*Tableau is back*",
            channel_line="*Tableau is back* — %d report%s still %s to run"
                         % (len(left), "" if len(left) == 1 else "s",
                            "needs" if len(left) == 1 else "need"),
            body=["These failed on %s while Tableau was down and haven't run "
                  "clean since:" % who]
                 + ["• %s: `lucy rerun %s`" % (n, r) for r, n in left],
            label=who, subjects=[n for _, n in left], needs_human=True,
            day=now.date())
        if not got:
            return "back"                       # Slack refused: next poll
    _log("checked", now, left=[r for r, _ in left])
    return "back"


def replay(pulls: List[dict]) -> List[tuple]:
    """(called at, down since, back at or None) for every outage this would have
    called over `pulls`. Posts nothing: it is how the limits are checked."""
    out, good, last_back = [], 0, None
    for i, r in enumerate(pulls):
        if out and out[-1][2] is None:
            good += bool(r.get("ok"))
            if good >= MIN_OK:
                last_back = r["at"]
                out[-1] = (out[-1][0], out[-1][1], last_back)
        elif not r.get("ok"):
            since = looks_down(pulls[:i + 1], r["at"], last_back)
            if since:
                out.append((r["at"], since, None))
                good = 0
    return out


def main() -> int:
    now = _now()
    ep, pulls = _episode(now), _pulls(now)
    today = [r for r in pulls if r["at"].date() == now.date()]
    print("Tableau pulls today: %d good, %d failed" % (
        sum(1 for r in today if r.get("ok")),
        sum(1 for r in today if not r.get("ok"))))
    since = looks_down(pulls, now)
    print("Looks down since %s" % _clock(since) if since else "Looks fine")
    for e in ep:
        print("  ", e["at"], e["e"], e.get("label") or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
