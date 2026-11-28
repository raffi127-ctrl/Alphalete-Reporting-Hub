"""$ per rep in Carlos's AT&T (NDS) sales text: "Anairt T. 6 (6 NL, $1,248)".

Carlos 2026-11-28: "instead of the revenue being posted on slack. i would want
it in the text chain in the a players and leaders text chain. i could be in
the () like this - (2NL, $800)".

Lucy 2 prices every order of the day off SaraPlus's wireless order report
every 2 minutes (nds_metrics.sale_revenue) and writes one row per SaraPlus
login to the hidden 'NDS Revenue Today' tab on the Vantura Master: its
footprint (where the rep knocks today -- Raf's Ownerville = in footprint),
the phone lines it priced and their $ (new phone / BYOD / new number /
upgrade / tablet, + the Premium / Extra add-on on port lines). This reads
that tab when the standings text is built and gives each row of the text:

    $ = the login's priced $
      + Port Rate x the text's NL the report has not shown yet
        (the text goes out ~2 minutes after a sale; the report is read every 2)
      + Air Rate x the text's Air (Air is not on that report)

A login the tab does not have yet gets the '*' row (out of footprint).

ON since Carlos's OK 2026-11-28 (ENABLED). FAIL-SOFT: any error and the text
goes out exactly as before, without the $. Read at most once a minute.
"""
from __future__ import annotations

import datetime as dt
import time
from typing import Callable, Dict, Optional, Tuple

SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master
TAB = "NDS Revenue Today"
OFFICE_KEYS = frozenset({"carlos-b2batt"})
ENABLED = True                        # Carlos 2026-11-28: "yes good to turn it on"
CACHE_SEC = 60
DEFAULT_PORT, DEFAULT_AIR = 213, 93   # out of footprint, when the tab has nothing

_CACHE: Dict[str, Tuple[float, object]] = {}


def _words(s) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in str(s or "").lower()).split())


def _num(v) -> float:
    try:
        return float(str(v).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def parse(values, day: dt.date) -> Tuple[Dict[str, dict], dict]:
    """The tab's cells -> ({login words: row}, the '*' row). Rows of another
    day are ignored (a tab Lucy 2 has not rewritten since yesterday)."""
    if not values:
        return {}, {}
    hdr = [str(h).strip().lower() for h in values[0]]

    def ix(name):
        return hdr.index(name) if name in hdr else None
    i = {k: ix(k) for k in ("day", "saraplus name", "footprint", "phone lines", "revenue",
                            "port rate", "air rate")}
    if i["day"] is None or i["saraplus name"] is None:
        return {}, {}
    rows, default = {}, {}
    for r in values[1:]:
        def g(k, r=r):
            j = i[k]
            return r[j] if j is not None and j < len(r) else ""
        if str(g("day")).strip() != day.isoformat():
            continue
        row = {"fp": str(g("footprint")).strip().upper() or "OOF",
               "phones": int(_num(g("phone lines"))), "revenue": _num(g("revenue")),
               "port": _num(g("port rate")) or DEFAULT_PORT, "air": _num(g("air rate")) or DEFAULT_AIR}
        name = str(g("saraplus name")).strip()
        if name == "*":
            default = row
        elif name:
            rows[_words(name)] = row
    return rows, default


def money_for(rows: Dict[str, dict], default: dict) -> Callable[[str, int, int], Optional[int]]:
    """The text's money(login, nl, air) -> whole dollars, or None for nothing."""
    base = default or {"fp": "OOF", "phones": 0, "revenue": 0.0, "port": DEFAULT_PORT, "air": DEFAULT_AIR}

    def money(login: str, nl: int, air: int) -> Optional[int]:
        row = rows.get(_words(login))
        r = row or base
        priced = (row or {}).get("phones", 0)
        amount = ((row or {}).get("revenue", 0.0)
                  + max(int(nl or 0) - priced, 0) * r["port"]
                  + int(air or 0) * r["air"])
        return int(round(amount)) if amount > 0 else None
    return money


def for_day(day: dt.date, log=print) -> Optional[Callable[[str, int, int], Optional[int]]]:
    """money(login, nl, air) for the day's text, or None (not enabled / the
    tab unreadable). Never raises."""
    if not ENABLED:
        return None
    key = day.isoformat()
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        from automations.recruiting_report.fill import open_by_key
        values = open_by_key(SHEET_ID).worksheet(TAB).get_all_values()
        rows, default = parse(values, day)
    except Exception as e:  # noqa: BLE001 -- the $, never the text
        log("vantura revenue: %r not read (%s) -- text without $" % (TAB, type(e).__name__))
        return None
    fn = money_for(rows, default)
    _CACHE.clear()
    _CACHE[key] = (time.time(), fn)
    log("vantura revenue: %r -> %d login(s) for %s" % (TAB, len(rows), key))
    return fn
