"""READ-ONLY: every disconnected line, SaraPlus next to Tableau.

Carlos 2026-12-10: "what customer disconnected that you see on Sarah Plus that
Tableau doesn't show? What's the sales date, the disconnect date, and how many
days until fall off from the 0 to 30 day? From Sarah Plus."

SaraPlus shows a line's status and never the day it changed. The day comes from
the feed Lucy saves every morning (~6:10, output/nds_metrics/nds_wireless_*.html):
the first one that says Disconnected, so "since 12/02" = it changed after the
12/01 pull. On a line Tableau still calls Posted, Tableau's Status Date is the
day it POSTED, never a disconnect date -- so it is printed as Tableau's, apart.
(On lines both have, Tableau's date runs 2-3 days before SaraPlus shows it:
the 11/29 probe, nds_metrics.order_log_tab.fill_dead_dates.)

  python -m automations.nds_churn.run --disconnects
  queue: rerun nds_churn --disconnects --dry-run

Reads today's cached export (SCI's own copy) and the cached feeds. No pull, no
write, no post. Prints customers and reps, never a phone number.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.nds_churn import compute as C

Key = Tuple[str, str]                        # (order id, ten digits of the number)
Change = Tuple[dt.date, str]                 # (first feed day with this status, status)
SIDES = ("SARAPLUS ONLY", "TABLEAU ONLY", "BOTH")


def _digits(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ""


def _order(v) -> str:
    return str(v or "").strip().upper()


def _dead(status: str) -> bool:
    return "disconnect" in (status or "").lower()


def status_history(days: Sequence[Tuple[dt.date, List[dict]]]
                   ) -> Tuple[Dict[Key, List[Change]], Dict[Key, dt.date]]:
    """({line: its status changes, oldest first}, {line: the last feed day it was
    on}) from one parsed feed per day (line_revenue.parse_feed's line dicts)."""
    hist: Dict[Key, List[Change]] = {}
    last: Dict[Key, dt.date] = {}
    for day, lines in sorted(days, key=lambda x: x[0]):
        for ln in lines:
            tn = _digits(ln.get("tn"))
            if not tn:
                continue
            key = (_order(ln.get("order_id")), tn)
            st = " ".join(str(ln.get("line_status") or "").split()) or "(blank)"
            h = hist.setdefault(key, [])
            if not h or h[-1][1].lower() != st.lower():
                h.append((day, st))
            last[key] = day
    return hist, last


def find(hist: Dict[Key, List[Change]], order_id, tn) -> Optional[Key]:
    """The feed line for an export line: same order and number, else the number
    alone when it sits on exactly one order."""
    n = _digits(tn)
    if not n:
        return None
    if (_order(order_id), n) in hist:
        return (_order(order_id), n)
    same = [k for k in hist if k[1] == n]
    return same[0] if len(same) == 1 else None


def compare(lines: List[dict], hist: Dict[Key, List[Change]], last: Dict[Key, dt.date],
            feed_days: Sequence[dt.date], today: dt.date) -> List[dict]:
    """One row per export line that either system calls Disconnected: which side
    says so, SaraPlus's first Disconnected day, and the 0-30 day fall-off
    (activation date + 30, the NDS CHURN tab's rule)."""
    out, seen = [], set()
    for ln in lines:
        k = C._line_key(ln)
        if k in seen:
            continue
        seen.add(k)
        key = find(hist, ln.get("spm"), ln.get("tn"))
        h = hist.get(key) or [] if key else []
        sara = bool(h) and _dead(h[-1][1])
        tableau = (ln.get("status") or "").lower() in C.DISCONNECTED
        if not (sara or tableau):
            continue
        since = h[-1][0] if sara else None
        before = max((d for d in feed_days if since and d < since), default=None)
        posted = ln.get("posted")
        falloff = posted + dt.timedelta(days=C.WINDOW_DAYS) if posted else None
        out.append({
            "side": SIDES[2] if sara and tableau else SIDES[0] if sara else SIDES[1],
            "customer": ln.get("customer") or "", "rep": ln.get("rep") or "",
            "device": ln.get("device") or ln.get("package") or "",
            "cls": C.box_class(ln), "sold": ln.get("order_date"), "posted": posted,
            "tableau_status": ln.get("status") or "(blank)",
            "tableau_date": ln.get("status_date_d"),
            "since": since, "before": before, "history": h,
            "last_seen": last.get(key) if key else None,
            "falloff": falloff, "days_left": (falloff - today).days if falloff else None,
        })
    return sorted(out, key=lambda r: (SIDES.index(r["side"]), r["falloff"] or dt.date.max, r["customer"]))


def _md(d: Optional[dt.date]) -> str:
    return d.strftime("%m/%d") if d else "-"


def line_text(r: dict) -> str:
    left = r["days_left"]
    when = ("no activation date" if left is None else "fell off %s" % _md(r["falloff"]) if left < 0
            else "falls off after %s (%d day%s left)" % (_md(r["falloff"]), left, "" if left == 1 else "s"))
    return " | ".join([
        r["side"], r["customer"], r["rep"], r["device"][:40],
        C.BOX_LABELS.get(r["cls"], "not counted (tablet / watch / upgrade)"),
        "sold %s" % _md(r["sold"]), "activated %s" % _md(r["posted"]),
        ("SaraPlus Disconnected since %s (not yet on %s)" % (_md(r["since"]), _md(r["before"])))
        if r["since"] else "SaraPlus never shows it Disconnected",
        "Tableau %s %s" % (r["tableau_status"], _md(r["tableau_date"])), when,
        "SaraPlus history: " + (" > ".join("%s %s" % (_md(d), s) for d, s in r["history"]) or "not on the feed")
        + (", last on the feed %s" % _md(r["last_seen"]) if r["last_seen"] else "")])


def summary(rows: List[dict]) -> List[str]:
    """Lines still inside the 0-30 window, per side and box row (the end of the
    log is all a queue Result shows)."""
    out = []
    for side in SIDES:
        live = [r for r in rows if r["side"] == side and r["days_left"] is not None and r["days_left"] >= 0]
        per = ["%s %d" % (label, sum(1 for r in live if r["cls"] == cls))
               for cls, label in C.BOX_LABELS.items() if any(r["cls"] == cls for r in live)]
        out.append("%s, 0-30 day: %d line(s)%s" % (side, len(live), " (" + ", ".join(per) + ")" if per else ""))
    return out


def parsed_feeds(feeds: Sequence[Tuple[dt.date, Path]], log=print) -> List[Tuple[dt.date, List[dict]]]:
    """line_revenue.cached_feeds() -> [(day, its lines)], the empty and unreadable ones left out."""
    from automations.nds_metrics import line_revenue as LR
    days = []
    for day, path in feeds:
        try:
            got = LR.parse_feed(Path(path).read_bytes())
        except Exception as e:  # noqa: BLE001 -- one bad morning never hides the rest
            log("[sara-lines] %s unreadable (%s) -- skipped" % (Path(path).name, type(e).__name__))
            continue
        if got:
            days.append((day, got))
    return days


def run(lines: List[dict], today: dt.date, feeds: Sequence[Tuple[dt.date, Path]], log=print) -> int:
    days = parsed_feeds(feeds, log=log)
    if not days:
        log("[sara-lines] no cached SaraPlus feed -- nothing to compare")
        return 1
    hist, last = status_history(days)
    feed_days = [d for d, _l in days]
    rows = compare(lines, hist, last, feed_days, today)
    log("[sara-lines] %d SaraPlus pull(s), %s to %s; %d disconnected line(s) in either system"
        % (len(days), _md(min(feed_days)), _md(max(feed_days)), len(rows)))
    for r in rows:
        log("[sara-lines] " + line_text(r))
    for s in summary(rows):
        log("[sara-lines] " + s)
    return 0
