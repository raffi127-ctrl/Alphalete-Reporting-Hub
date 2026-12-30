"""What the Lucy screens read: the org's sales and ICDs with an ECO problem.

Apart from new_year.py on purpose: that file only DRAWS and ships to Raf's Mac
(icd_alerts/sales_screen.py); this one needs our Google login and never does.
"""
import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[2]
SALES_CACHE = REPO / "output" / "lucy_screens" / "sales.json"
SALES_EVERY = 300        # seconds between reads: the Lucys share one Sheets login
LAST_WEEK_CACHE = REPO / "output" / "lucy_screens" / "last_week.json"
ECO_CACHE = REPO / "output" / "lucy_screens" / "eco_problems.json"
COUNT_CACHE = REPO / "output" / "lucy_screens" / "eco_count.json"
ECO_EVERY = 900          # about 28 sheet reads each time


def read_sales(day: dt.date) -> Dict[str, int]:
    """{owner: sales today}: the same list and TOTAL as the "Alphalete Owner Sales
    Today" text. 'Lucy Access App' -> 'ICD Relay' -> 'Sales JSON', kept to the
    owners on the Org Sales Board's top boxes, plus Raf's Spectrum."""
    from automations.icd_alerts import offices as O
    from automations.icd_sales_board import relay_read as R
    from automations.owner_sales_hourly import config as cfg
    from automations.owner_sales_hourly import run as H
    offices = O.all_offices()
    everyone = H.owner_totals(R.read_all(), offices, day)
    if not everyone:
        return {}
    everyone = H.add_spectrum(everyone, offices, H.spectrum_units(day, save=True))
    org = H.read_org_owners()
    if not org:
        raise RuntimeError("Org Sales Board top boxes read empty")
    kept, _ = H.only_org(everyone, org)
    return {cfg.DISPLAY_NAMES.get(n, n): v for n, v in kept.items()}


def _cached(path: Path, every: int, now: float, read) -> Optional[dict]:
    """{"day", "at", "got"} for today, or None when today was never read. A failed
    read keeps today's last good answer and its time, never an empty one."""
    today = dt.date.fromtimestamp(now)
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last.get("day") != today.isoformat():
        last = {}
    if last and now - last["at"] < every:
        return last
    try:
        last = {"day": today.isoformat(), "at": now, "got": read(today)}
    except Exception as e:  # noqa: BLE001 -- keep the last good answer
        print(f"{path.stem} read failed: {type(e).__name__}: {str(e)[:120]}")
        return last or None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(last), encoding="utf-8")
    return last


def sales(now: float, read=read_sales) -> Optional[dict]:
    return _cached(SALES_CACHE, SALES_EVERY, now, read)


def last_week(now: float, read=read_sales) -> Optional[int]:
    """The org's total on this same weekday last week, read once a day."""
    def total(day: dt.date) -> int:
        n = sum(read(day - dt.timedelta(days=7)).values())
        if not n:
            raise RuntimeError("last week came back with no sales")
        return n
    got = _cached(LAST_WEEK_CACHE, 86400, now, total)
    return got and got["got"]


def read_eco_problems(day: dt.date) -> List[dict]:
    """Offices on Lucy ECO with something wrong right now, in the LucyEco page's
    own words ("Sara login needed"). Read live, not from the page's saved copy,
    which can be half a day old."""
    from automations.icd_sales_board import enrollment as EN
    rows = EN.rows()
    if not rows:
        raise RuntimeError("no offices came back")
    out = []
    for r in rows:
        lines = str(r.get("Last reading") or "").split("\n")
        issue = next((x for x in lines if x in EN.ISSUES), "")
        if issue:
            out.append({"icd": r.get("ICD") or "", "issue": issue,
                        "last": "" if lines[0] in EN.ISSUES else lines[0]})
    return out


def eco_problems(now: float, read=read_eco_problems) -> Optional[dict]:
    return _cached(ECO_CACHE, ECO_EVERY, now, read)


def read_eco_count(day: dt.date) -> int:
    """How many ICDs are switched on for Lucy ECO: 'Lucy Access App' sign-ups plus
    the code table. An ICD signed up for several campaigns counts once."""
    from automations.icd_alerts import offices as O
    if not O.sheet_offices():
        raise RuntimeError("the sign-up tab came back empty")
    return len({o.owner.strip().lower() for o in O.all_offices().values() if o.active})


def eco_count(now: float, read=read_eco_count) -> Optional[dict]:
    return _cached(COUNT_CACHE, ECO_EVERY, now, read)
