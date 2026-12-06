"""Keep the 7 PM "Interviews booked" post honest after it goes out.

WHY (Raf, #rafs-office-recruiting-11280, 2026-12-05): "the screenshot of 2nd
interviews booked for the FULL AI funnel seems off." It wasn't -- Friday's
7:14 PM post read 21 AI 2nd rounds for Mon 12/7, all 8:30-10:00, and the 1st
rounds matched his own screenshot slot for slot. Then the 2nd rounds were
re-booked on Saturday (into afternoon slots Monday doesn't have), so by the
time he looked AppStream said 15. The post was a photo of 7 PM and nothing
said so, and nothing caught the off-schedule bookings either.

Three pieces, all pure here (no AppStream, no Slack -- run.py does the I/O):

  * as_of()          -- "Fri 7:14 PM", said on the post so it reads as a photo.
  * changes()        -- what moved between Friday's 7 PM snapshot and the
                        weekend re-read. The update posts ONLY when this is
                        non-empty: an unchanged weekend stays quiet.
  * schedule_issues()-- 2nd rounds in a slot the office's 2nd-round grid does
                        not have that weekday, or more people in a slot than
                        it holds (all of the office's grid funnels together).
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from automations.daily_focus_post import schedule


def as_of(when: dt.datetime) -> str:
    """'Fri 7:14 PM' -- built by hand, %-I is not Windows-safe."""
    h = when.hour % 12 or 12
    return "%s %d:%02d %s" % (when.strftime("%a"), h, when.minute,
                              "AM" if when.hour < 12 else "PM")


def _norm(slots: Dict[str, int]) -> Dict[str, int]:
    """Same slot spelled two ways ("9:00 AM" / "09:00 am") counts once; a
    zero is the same as absent."""
    out: Dict[str, int] = {}
    for t, n in (slots or {}).items():
        if not n:
            continue
        c = schedule._clock(t)
        key = "%d:%02d %s" % (c.hour % 12 or 12, c.minute,
                              "AM" if c.hour < 12 else "PM") if c else t
        out[key] = out.get(key, 0) + int(n)
    return out


def changes(before: Dict[str, Dict], after: Dict[str, Dict]) -> List[Dict]:
    """Per funnel and round, what moved between two reads.

    `before` / `after` = {office id: {"label", "first": {time: n},
    "second": {...}}}. Only funnels present in BOTH are compared -- a funnel
    the morning could not read is an error, not a "dropped to zero".

    Returns [{"office", "label", "round", "was", "now", "moved"}] where
    `moved` lists the slots that changed as (time, was, now). A round whose
    total is unchanged but whose times shifted still counts: that is exactly
    the Saturday re-book (people moved to the afternoon)."""
    out = []
    for oid, b in before.items():
        a = after.get(oid)
        if not a:
            continue
        for rnd in ("second", "first"):
            bs, as_ = _norm(b.get(rnd)), _norm(a.get(rnd))
            if bs == as_:
                continue
            moved = sorted(
                ((t, bs.get(t, 0), as_.get(t, 0))
                 for t in set(bs) | set(as_) if bs.get(t, 0) != as_.get(t, 0)),
                key=lambda x: schedule._sort_key(x[0]))
            out.append({"office": oid, "label": b.get("label") or a.get("label"),
                        "round": rnd, "was": sum(bs.values()),
                        "now": sum(as_.values()), "moved": moved})
    return out


def schedule_issues(day: dt.date, funnels: Sequence[Dict],
                    grid: Dict[int, Dict[str, Optional[int]]],
                    grid_from: Optional[dt.date] = None) -> List[Dict]:
    """2nd rounds that don't fit the office's 2nd-round grid on `day`.

    `funnels` = [{"office", "label", "second": {time: n}}] -- the funnels the
    grid covers, counted TOGETHER (one set of interviewers takes them all).
    `grid` = {weekday: {"8:30 AM": 8, "9:00 AM": None, ...}}; None = no cap.
    A weekday missing from the grid means no rule that day -- nothing flagged.

    Returns [{"time", "n", "cap", "by": [(label, n)], "kind"}], kind
    "no_slot" (the grid has no such slot that day) or "over" (more than the
    slot holds), in time order."""
    if grid_from and day < grid_from:
        return []
    slots = grid.get(day.weekday())
    if slots is None:
        return []
    allowed = _norm({t: 1 for t in slots})
    caps = {k: slots[t] for t in slots for k in _norm({t: 1})}
    total: Dict[str, int] = {}
    by: Dict[str, List[Tuple[str, int]]] = {}
    for f in funnels:
        for t, n in _norm(f.get("second")).items():
            total[t] = total.get(t, 0) + n
            by.setdefault(t, []).append((f.get("label", f.get("office", "")), n))
    out = []
    for t in sorted(total, key=schedule._sort_key):
        n = total[t]
        if t not in allowed:
            out.append({"time": t, "n": n, "cap": 0, "by": by[t],
                        "kind": "no_slot"})
        elif caps.get(t) is not None and n > caps[t]:
            out.append({"time": t, "n": n, "cap": caps[t], "by": by[t],
                        "kind": "over"})
    return out


def _who(by: Iterable[Tuple[str, int]]) -> str:
    return ", ".join("%s %d" % (lab, n) for lab, n in by)


def format_issues(day: dt.date, issues: Sequence[Dict]) -> str:
    """Neutral wording -- it says what is on the calendar, never who did it
    (Raf's channel, everyone reads it)."""
    if not issues:
        return ""
    lines = [":warning: *2nd rounds outside the %s schedule:*" % day.strftime("%A")]
    for i in issues:
        if i["kind"] == "no_slot":
            lines.append("• %s — %d booked, not a 2nd-round slot on "
                         "%ss (%s)" % (i["time"], i["n"], day.strftime("%A"),
                                       _who(i["by"])))
        else:
            lines.append("• %s — %d booked, slot holds %d (%s)"
                         % (i["time"], i["n"], i["cap"], _who(i["by"])))
    return "\n".join(lines)


ROUND = {"first": "1st", "second": "2nd"}


def format_update(day: dt.date, now: dt.datetime, posted_at: str,
                  chg: Sequence[Dict], issues_text: str = "") -> str:
    """The weekend reply. One line per funnel+round that moved, then the
    slots that moved under it."""
    dot = schedule.FUNNEL_DOT
    head = ("*Update %s — interviews for %s %d/%d* "
            "(changed since the %s post)"
            % (as_of(now), day.strftime("%a"), day.month, day.day, posted_at))
    lines = [head]
    for c in chg:
        lines.append("%s %s %s: *%d → %d*"
                     % (dot.get(c["label"], ":white_circle:"), c["label"],
                        ROUND[c["round"]], c["was"], c["now"]))
        # Slot detail for 2nd rounds only -- that is the schedule Raf reads;
        # 1st-round detail is a wall of numbers (the picture has it).
        bits = ["%s %d→%d" % (t, w, n) for t, w, n in c["moved"]]
        if bits and c["round"] == "second":
            lines.append("      " + " · ".join(bits))
    if issues_text:
        lines += ["", issues_text]
    return "\n".join(lines)
