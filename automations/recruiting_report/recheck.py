"""Second AppStream read for the Focus Report, and the audit DM to Eve.

2026-12-21 the Monday run asked AppStream for the right office and the right
week and still got wrong numbers back for two offices (Raf 720 booked instead
of 676, Angel Padilla 654 on the call list instead of 601). Nothing noticed
until Raf did (Eve 12/22: read twice, and send me an audit like the Indeed
one).

After every office is filled, each one is read again. The second read comes at
the END of the round, minutes after the first, because two reads in a row could
carry the same bad page. When they differ a third read decides:

  second == third   the sheet gets that number (the first read was wrong)
  first == third    the sheet stays as it is
  all different     the sheet stays as it is and Eve gets a red line

A move of a few units is normal (people mark late results) and is not reported.

3.9-safe — the mini runs Python 3.9.
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Dict, List, Optional

EVE = "U088E2KJEV8"
COUNTS = (
    ("pull", "sent to call list"), ("emails_received", "emails received"),
    ("first_booked", "1st booked"), ("first_showed", "1st showed"),
    ("second_booked", "2nd booked"), ("second_showed", "2nd showed"),
    ("job_offered", "job offered"), ("bob", "BOB"),
    ("new_starts_scheduled", "new starts scheduled"),
    ("new_starts_showed", "new starts showed"),
)
MIN_UNITS = 5          # a count has to move this much ...
MIN_SHARE = 0.03       # ... and this share of itself, to be a wrong read
ZERO_AFTER = 10        # 0 booked after a week with this many = suspicious
LIST_MAX = 12

SAME, KEPT, FIXED, UNSURE, UNREAD = "same", "kept", "fixed", "unsure", "unread"
GREW = "grew"          # the week in progress went up between reads: people booking


def differences(a: dict, b: dict) -> List[tuple]:
    """[(name, a, b)] for the counts too far apart to be late marks."""
    out = []
    for key, name in COUNTS:
        x, y = a.get(key), b.get(key)
        if x is None or y is None:
            continue
        gap = abs(x - y)
        if gap >= MIN_UNITS and gap > MIN_SHARE * max(abs(x), abs(y)):
            out.append((name, x, y))
    return out


def decide(first: dict, read: Callable[[], dict]) -> dict:
    """Read again (and once more when it differs). {"status", "use", "diff"};
    "use" is what the sheet should hold, None = leave it alone."""
    second = read()
    if not second:
        return {"status": UNREAD, "use": None, "diff": []}
    diff = differences(first, second)
    if not diff:
        return {"status": SAME, "use": None, "diff": []}
    third = read()
    if third and not differences(second, third):
        return {"status": FIXED, "use": third, "diff": differences(first, third) or diff}
    if third and not differences(first, third):
        return {"status": KEPT, "use": None, "diff": diff}
    return {"status": UNSURE, "use": None, "diff": diff}


def went_to_zero(now: dict, booked_before) -> bool:
    """Nobody booked after a normal week: usually the owner moved to another
    AppStream account (Algemar, 12/20)."""
    try:
        before = float(str(booked_before or "0").replace(",", ""))
    except ValueError:
        return False
    return not now.get("first_booked") and before >= ZERO_AFTER


def announced_break(office_id) -> Optional[tuple]:
    """(first day, last day) of the office's announced pause, else None. Same
    list as the Indeed photos audit (channel_audit.BREAKS): add it only there."""
    from automations.ad_photo_threads import channel_audit, config
    for o in config.OFFICES:
        if o["key"] in channel_audit.BREAKS and str(office_id) in {
                str(s.get("office_id")) for s in o.get("sources") or []}:
            first, last = channel_audit.BREAKS[o["key"]]
            return dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    return None


def zero_check(now: dict, booked_before, pause: Optional[tuple],
               today: dt.date) -> tuple:
    """(worth a look, back-from-pause date or None). Nii 12/30: 0 booked was an
    announced pause. Quiet until its last day, then judged again. The week
    before the return is 0 too, so in the return week any 0 counts, from the
    third day (Wednesday, for a Monday return) to the weekly run after it."""
    if pause:
        first, last = pause
        if first <= today <= last:
            return False, None
        if (3 <= (today - last).days <= 8 and booked_before is not None
                and not now.get("first_booked")):
            return True, last + dt.timedelta(days=1)
    return went_to_zero(now, booked_before), None


def check_all(reads: List[dict], fetch: Callable[[dict], dict],
              write: Callable[[dict, dict], None], log,
              today: Optional[dt.date] = None) -> List[dict]:
    """One result per section in `reads` ({"label", "metrics", "booked_before",
    ...}). One office failing never stops the others."""
    today = today or dt.date.today()
    out = []
    for r in reads:
        try:
            got = decide(r["metrics"], lambda: fetch(r))
            if got["status"] == FIXED:
                write(r, got["use"])
        except Exception as e:  # noqa: BLE001 — a check must not sink the run
            log.warning("  [second read] %s: %s: %s", r["label"], type(e).__name__, e)
            got = {"status": UNREAD, "use": None, "diff": []}
        final = got["use"] or r["metrics"]
        try:
            pause = announced_break(r.get("office") or r.get("id"))
        except Exception as e:  # noqa: BLE001 — without the list, judge as usual
            log.warning("  [second read] pauses not read: %s: %s", type(e).__name__, e)
            pause = None
        zero, back = zero_check(final, r.get("booked_before"), pause, today)
        got.update(label=r["label"], zero=zero, back=back,
                   booked_before=r.get("booked_before"))
        if got["status"] != SAME or got["zero"]:
            log.info("  [second read] %s: %s%s %s", r["label"], got["status"],
                     " + went to zero" if got["zero"] else "", got["diff"])
        out.append(got)
    return out


def week_totals(raw: dict) -> dict:
    """One office's per-day read as weekly counts, so the same rules apply."""
    out = {"_raw": raw}
    for key, _name in COUNTS:
        days = [v for v in (raw.get(key) or {}).values() if v is not None]
        out[key] = sum(days) if days else None
    return out


def check_daily(entries: List[dict], fetch: Callable[[str, str, dt.date], dict],
                write: Callable[[dict, dict], None], week: dt.date,
                today: dt.date, log) -> List[dict]:
    """The Daily Focus version. `entries`: {"icd", "office_id", "week", "raw",
    ...}, one per tab section and week. An office on several tabs is read once
    and corrected on all of them."""
    groups: Dict[tuple, List[dict]] = {}
    for e in entries:
        groups.setdefault((str(e["office_id"]), e["week"]), []).append(e)
    booked = {k: week_totals(g[0]["raw"]).get("first_booked") for k, g in groups.items()}
    reads = []
    for (office, wk), g in groups.items():
        current = wk == week
        # The current week is only judged from Wednesday on: a Monday 0 is normal.
        before = booked.get((office, wk - dt.timedelta(days=7)))
        reads.append({
            "label": g[0]["icd"] + ("" if current else " (last week)"),
            "metrics": week_totals(g[0]["raw"]), "group": g, "office": office, "wk": wk,
            "booked_before": before if current and today.weekday() >= 2 else None})

    def _again(r: dict) -> dict:
        raw = fetch(r["office"], r["group"][0]["icd"], r["wk"])
        return week_totals(raw) if raw else {}

    def _write(r: dict, metrics: dict) -> None:
        for e in r["group"]:
            write(e, metrics["_raw"])
    out = check_all(reads, _again, _write, log, today)
    # 12/22 1 PM test: three offices "read wrong" that were only booking more
    # people while we read. In the week in progress a count going UP is work,
    # not an error: the sheet keeps the newer number and Eve hears nothing.
    for r, got in zip(reads, out):
        if (r["wk"] == week and got["status"] in (FIXED, UNSURE)
                and all(b > a for _n, a, b in got["diff"])):
            got["status"] = GREW
    return out


def _moves(diff: List[tuple]) -> str:
    return ", ".join(f"{n} {a:g} → {b:g}" for n, a, b in diff[:3])


def message(book: str, week: dt.date, results: List[dict],
            not_filled: Optional[List[str]] = None, title: str = "") -> str:
    """The DM. Only the all-clear or the alerts, like the Indeed photos one."""
    by = {s: [r for r in results if r["status"] == s] for s in (FIXED, UNSURE, UNREAD)}
    red = [f"*{r['label']}* – AppStream gave different numbers each time, check by hand "
           f"({_moves(r['diff'])})" for r in by[UNSURE]]
    red += [f"*{r['label']}* – 0 booked, " + (
                f"and their pause ended: back since {r['back'].month}/{r['back'].day}. "
                if r.get("back") else f"last week {r['booked_before']}. ")
            + "Did they move to another AppStream account?" for r in results if r["zero"]]
    if not results:
        red.append("AppStream closed before the second read: nothing was checked")
    yellow = [f"*{r['label']}* – could not be read a second time" for r in by[UNREAD]]
    yellow += [f"*{n}* – recruiting not filled" for n in (not_filled or [])]
    fixed = [f"*{r['label']}* – {_moves(r['diff'])}" for r in by[FIXED]]
    title = title or f"Focus Report audit – {book}, WE {week.month}/{week.day}"
    lines = [f":bar_chart: *{title}* "
             f"({len(results)} read twice)"]
    if not (red or yellow or fixed):
        lines.append(":white_check_mark: All numbers match AppStream.")
    for icon, title, rows in (
            (":red_circle:", "need a look", red),
            (":large_yellow_circle:", "to watch", yellow),
            (":wrench:", "read wrong the first time, already corrected", fixed)):
        if rows:
            lines.append(f"\n{icon} *{len(rows)} {title}*")
            lines += [f"• {x}" for x in rows[:LIST_MAX]]
            if len(rows) > LIST_MAX:
                lines.append(f"• +{len(rows) - LIST_MAX} more")
    return "\n".join(lines)


def needs_a_look(text: str) -> bool:
    return ":white_check_mark:" not in text


def send(text: str, log) -> bool:
    """DM Eve, only as Lucy, and only when something was wrong (Eve 12/22: "si
    todo esta ok que no me llegue nada"). Never raises: the report is filled."""
    if not needs_a_look(text):
        log.info("[focus audit] all clear -- nothing sent")
        return False
    try:
        from automations.ad_photo_threads import collect
        from automations.shared import incident_thread
        if not incident_thread.is_lucy():
            log.warning("[focus audit] not sent -- this token isn't Lucy")
            return False
        cl = collect._client()
        where = cl.conversations_open(users=EVE)["channel"]["id"]
        cl.chat_postMessage(channel=where, text=text, unfurl_links=False)
        log.info("[focus audit] sent to Eve")
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("[focus audit] not sent: %s: %s", type(e).__name__, e)
        return False
