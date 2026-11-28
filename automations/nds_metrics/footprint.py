"""In footprint or out, for a rep's sale TODAY -- off where their KNOCKS are.

Carlos 2026-11-28: "can you go based off of where they're working / where
there knocks are coming from for the day? they are getting knocks under rafs
ownerville more than likely they are in foot print. if knocks are showing
under me then its out of foot print. youre always good to make that
assumption."

Why it matters: NDS pays a port line $213 out of footprint and $193 in
footprint ($188 / $168 for a BYOD). Tableau marks a line IF / OOF only a day
or so after the sale, so a price made the same day needs this guess.

THE RULE, per person, per day:
  * knocks on RAF's Ownerville  = the rows nds_oof's knocks board already
    lifts off Raf's relayed knocks for Carlos's people (nds_oof.run
    .borrowed_rows: the standing names, the car-ride members, and anyone
    tagged '... GP' / '... GP RT' / '... Carlos Road Trip'), tags taken off;
  * knocks on CARLOS's Ownerville = his own NDS office's relayed knocks
    (the 'ICD Knocks' tab, office carlos-b2batt);
  * more knocks on Raf's side than on Carlos's -> IN footprint; anything
    else (Carlos's side, a tie, no knocks found at all) -> OUT of footprint,
    the price every board uses until Tableau says otherwise.

WHO IS WHO: a knocks name and a SaraPlus login meet on the NDS Sales Board's
row (vantura_nds_sara.run.board_key -- aliases, legal first names, first +
paternal surname; a login carrying someone else's sales lands on the real
seller's row, so Esmeralda's login takes Jacob's side). A name with no board
row falls back to its first + last word.

Never raises: no knocks read = everyone out of footprint, logged.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
from typing import Dict, List, Optional, Tuple

IF, OOF = "IF", "OOF"
OWN_OFFICE = "carlos-b2batt"         # Carlos's NDS office on the ICD Knocks relay


def _words(s) -> List[str]:
    return "".join(ch if ch.isalnum() else " " for ch in str(s or "").lower()).split()


def person_key(name: str, rows: Optional[Dict[str, int]], day: Optional[dt.date] = None) -> str:
    """'row:<board key>' when the name lands on an NDS Sales Board row, else
    'name:<first> <last>'; '' for a blank name. `day` applies the board's
    sold-under swaps (pass it for a SaraPlus LOGIN, never for a knocks name)."""
    if rows:
        try:
            from automations.vantura_nds_sara.run import board_key
            key = board_key(str(name or ""), rows, day)
        except Exception:  # noqa: BLE001 -- the name fallback below
            key = None
        if key:
            return "row:" + key
    w = _words(name)
    if not w:
        return ""
    return "name:" + (w[0] if len(w) == 1 else "%s %s" % (w[0], w[-1]))


def decide(raf: List[Tuple[str, int]], own: List[Tuple[str, int]],
           rows: Optional[Dict[str, int]]) -> Dict[str, str]:
    """{person key: IF} for everyone with more knocks on Raf's side than on
    Carlos's; everyone else is OOF (not listed)."""
    rk: Dict[str, int] = collections.Counter()
    ok: Dict[str, int] = collections.Counter()
    for name, n in raf:
        k = person_key(name, rows)
        if k:
            rk[k] += int(n or 0)
    for name, n in own:
        k = person_key(name, rows)
        if k:
            ok[k] += int(n or 0)
    return {k: IF for k, n in rk.items() if n > 0 and n > ok.get(k, 0)}


def of(login: str, fps: Dict[str, str], rows: Optional[Dict[str, int]],
       day: Optional[dt.date]) -> str:
    """IF / OOF for a SaraPlus login on `day`."""
    return fps.get(person_key(login, rows, day), OOF)


# ------------------------------------------------------------------ reads --
def _rows_knocks(rows) -> List[Tuple[str, int]]:
    from automations.nds_oof import run as NO
    from automations.total_knocks import guests as G
    return [(str(G._rep(r) or "").strip(), NO._total_knocks(r)) for r in rows or []]


def raf_side(day: dt.date, log=print) -> List[Tuple[str, int]]:
    """[(name without its tag, knocks)] for Carlos's people on Raf's
    Ownerville today -- the knocks board's own borrowed rows."""
    from automations.nds_oof import config as NC
    from automations.nds_oof import run as NO
    host, guest = next(iter((getattr(NC, "BORROWED_TAGGED", None) or {}).values()),
                       ("Rafael Hidalgo", "Carlos Hidalgo"))
    out = []
    for name, n in _rows_knocks(NO.borrowed_rows(day, own=[])):
        out.append((NO._untagged(name, host, guest), n))
    return out


def own_side(day: dt.date, book=None, office: str = OWN_OFFICE) -> List[Tuple[str, int]]:
    """[(name, knocks)] off Carlos's own office's newest 'ICD Knocks' row for
    the day (the relay his office Mac writes)."""
    from automations.icd_alerts import knocks_map as KM, knocks_post as KP
    from automations.icd_alerts import post as P
    if book is None:
        from automations.owner_knocks_hourly import share as S
        book = S._book()
    best, best_at = None, ""
    for row in book.worksheet(KP.KNOCKS_TAB).get_all_values()[1:]:
        row = list(row) + [""] * (KP.KN_POSTED + 1 - len(row))
        if (row[KP.KN_OFFICE] or "").strip().lower() != office:
            continue
        try:
            dk = P._day_key(row[KP.KN_DAY])
        except Exception:  # noqa: BLE001
            dk = (row[KP.KN_DAY] or "").strip()
        if dk != day.isoformat():
            continue
        if best is None or str(row[KP.KN_RECEIVED]) >= best_at:
            best, best_at = row, str(row[KP.KN_RECEIVED])
    if best is None:
        return []
    raw = json.loads(best[KP.KN_ROWS] or "[]")
    tracker = json.loads(best[KP.KN_TRACKER] or "[]")
    return _rows_knocks(KM.to_rows(raw, tracker))


def today_footprints(day: dt.date, rows: Optional[Dict[str, int]], log=print) -> Dict[str, str]:
    """{person key: IF} for `day`. Never raises (nothing read = {})."""
    try:
        raf = raf_side(day, log=log)
    except Exception as e:  # noqa: BLE001
        log("[footprint] Raf's side not read (%s: %s) -- everyone out of footprint"
            % (type(e).__name__, str(e)[:100]))
        return {}
    try:
        own = own_side(day)
    except Exception as e:  # noqa: BLE001
        log("[footprint] Carlos's side not read (%s: %s) -- Raf-side knockers count as IF"
            % (type(e).__name__, str(e)[:100]))
        own = []
    fps = decide(raf, own, rows)
    log("[footprint] %s: %d on Raf's Ownerville (%s), %d on Carlos's -> in footprint: %s"
        % (day.isoformat(), len(raf), ", ".join("%s %d" % (n, k) for n, k in raf) or "none",
           len(own), ", ".join(sorted(k.split(":", 1)[1] for k in fps)) or "nobody"))
    return fps
