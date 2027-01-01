"""Re-pull the Org Sales Board when captainship emails are held on half numbers.

WHY (Megan 2027-01-01). 12/29 and 12/30 the board filled ~05:20, before Tableau
had the whole day, so 16 and 12 captains were held at 08:00. Nothing pulls those
sections again until the next morning, so the emails waited until a person
noticed and re-pulled the board by hand (~09:30-09:45 both days). This queues
that same re-pull on Lucy 1; the normal check then rebuilds and sends.

Guards: only while a section is short AND its Tableau tracker is current (behind
= there is nothing new to pull), never while a build runs, at most MAX_PER_DAY a
day, MIN_GAP apart, never past the 12:00 CT cutoff.

`running` is the other half: a re-pull fills the campaign section first and the
captains' own blocks minutes later. A rebuild in between would picture the old
captain numbers under a section that already looks complete.
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Optional

MACHINE = "Lucy 1"
ARGS = ("org_sales_board --no-manifest --sections "
        "'ATT Fiber Team,ATT NDS Team,B2B'")
MAX_PER_DAY = 3
MIN_GAP = dt.timedelta(minutes=60)
# A row stuck "running" longer than this is a dead job, not a re-pull to wait for.
STUCK_AFTER = dt.timedelta(minutes=60)
REASON = "Tableau numbers incomplete: "


def _times(state: dict) -> list:
    out = []
    for s in state.get("board_repulls") or []:
        try:
            out.append(dt.datetime.fromisoformat(s))
        except (TypeError, ValueError):
            continue
    return out


def request(state: dict, now: dt.datetime, *,
            enqueue: Optional[Callable] = None) -> bool:
    """Queue one re-pull if the guards allow it. Notes it in `state`. Never
    raises: a queue that won't answer leaves the hold exactly as it was."""
    past = _times(state)
    if len(past) >= MAX_PER_DAY or (past and now - max(past) < MIN_GAP):
        return False
    try:
        if enqueue is None:
            from automations.day_orchestrator.mini_control import enqueue
        enqueue("rerun", ARGS, by="captainship_drafts", machine=MACHINE,
                auto=True, skip_if_waiting=True)
    except Exception as e:  # noqa: BLE001
        print(f"  board re-pull not queued ({type(e).__name__}: {e})",
              flush=True)
        return False
    state.setdefault("board_repulls", []).append(
        now.isoformat(timespec="seconds"))
    print(f"  board numbers are short: re-pull {len(past) + 1}/{MAX_PER_DAY} "
          f"queued on {MACHINE}", flush=True)
    return True


def _queue_rows() -> list:
    from automations.day_orchestrator import mini_control as M
    _state, ws = M._own_queue(MACHINE)
    if ws is None:
        raise RuntimeError(f"{MACHINE}'s queue could not be read")
    return ws.get_all_values()[1:]


def running(state: dict, now: dt.datetime, *,
            rows: Optional[Callable[[], list]] = None) -> bool:
    """Is a board re-pull we asked for today still waiting or running? Can't
    tell -> True until STUCK_AFTER: waiting one more check beats mailing a
    half-refreshed board."""
    past = _times(state)
    if not past or now - max(past) > STUCK_AFTER:
        return False
    try:
        got = (rows or _queue_rows)()
    except Exception as e:  # noqa: BLE001
        print(f"  board re-pull status unknown ({type(e).__name__}: {e}) — "
              f"waiting", flush=True)
        return True
    return any(len(r) > 4 and str(r[1]).strip().lower() == "rerun"
               and str(r[2]).strip() == ARGS
               and str(r[4]).strip().lower() in ("queued", "running")
               for r in got)
