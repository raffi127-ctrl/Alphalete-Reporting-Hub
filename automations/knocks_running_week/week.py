"""Build the weekly board's rows out of finished single days.

The Sunday board (weekly_knock_dispositions) pulls its six days from ownerville
in one go. The week-so-far board can't afford that for every office every
morning, and doesn't need to: each day was already pulled for that day's daily
board. So the days are read back from wherever they were kept, and ownerville
is only opened for a day nobody has.

Pure functions plus one reader (`days_for`); the arithmetic matches
weekly_knock_dispositions.pull.pull_office_week, so the board on Saturday and
the finished one on Sunday agree.
"""
from __future__ import annotations

import datetime as dt

from automations.total_knocks.aggregate import _rep_key
from automations.total_knocks.pull import (
    COL_FIRST_KNOCK, COL_ID, COL_INACCESSIBLE, COL_LAST_KNOCK, COL_NO_ANSWER,
    COL_REP, COL_TALK_TO_NI, COL_TMO_CURRENT, COL_TMO_SALES, COL_TOTAL_GAPS,
    COL_TOTAL_KNOCKS, COL_TOTAL_LEADS_KNOCKED, COL_TOTAL_TALK_TO)
from automations.total_knocks.render import (
    SHAPE_HOUSE, SHAPE_WIRELESS, knocks_shape)
from automations.weekly_knock_dispositions import pull as P

DAYS = 6          # Mon..Sat; the per-day lists are always this long

def window(today: dt.date) -> "tuple[dt.date, int]":
    """(monday, days so far) for a run on `today`: Monday through yesterday.
    Sunday and Monday answer with the finished Mon–Sat week."""
    yesterday = today - dt.timedelta(days=1)
    monday = yesterday - dt.timedelta(days=yesterday.weekday())
    return monday, min(yesterday.weekday() + 1, DAYS)


def _int(v) -> int:
    try:
        return int(float(str(v if v is not None else "").replace(",", "") or 0))
    except ValueError:
        return 0


def talk_tos(rec: dict) -> int:
    """Talk-to's the way the SUNDAY board counts them, so the running number
    doesn't jump the day the week closes.

    It is NOT the daily board's 'Total Talk to'. That one adds five
    dispositions; the weekly counts every door somebody answered (Raf's own
    worked sheet, 2026-08-22), so "Already has AT&T", "Bill payer not home",
    "Close"/"Credit check - Not Interested" and "Inaccurate" are in it too.
    Those columns don't survive into a saved day, but every lead has exactly
    one disposition, so leads − No answer − Inaccessible is the same number.
    Checked against the posted week 11/30–12/5: Raf 3,782, Cody 1,014, Aya
    2,778, Rashad 540, all exact.

    A B2B or Verizon grid keeps its own Total Talk to (its leads include doors
    with nothing recorded), which the weekly board uses for B2B as well.

    T-Mobile's "Current Customer" comes off too: not a talk-to until Aya says
    it is, the same as on the daily and the Sunday board."""
    if (knocks_shape([rec]) in (SHAPE_HOUSE, SHAPE_WIRELESS)
            and COL_NO_ANSWER in rec and COL_INACCESSIBLE in rec):
        return max(0, _int(rec.get(COL_TOTAL_LEADS_KNOCKED))
                   - _int(rec[COL_NO_ANSWER]) - _int(rec[COL_INACCESSIBLE])
                   - _int(rec.get(COL_TMO_CURRENT)))
    return _int(rec.get(COL_TOTAL_TALK_TO))


def build_rows(days: "dict[dt.date, list]", monday: dt.date) -> "list[dict]":
    """One weekly-board record per rep from {day: that day's rows}."""
    acc: dict = {}
    for day in sorted(days):
        i = (day - monday).days
        if not 0 <= i < DAYS:
            continue
        for rec in days[day] or []:
            a = acc.setdefault(_rep_key(rec), {
                "id": "", "rep": "", "knocks": None, "leads": [0] * DAYS,
                "talk": [0] * DAYS, "gaps": None, "tt": [0] * DAYS,
                "first": [], "last": [], "tmo": None})
            a["id"] = a["id"] or rec.get(COL_ID, "")
            a["rep"] = a["rep"] or rec.get(COL_REP, "")
            if COL_TMO_SALES in rec:
                a["tmo"] = (a["tmo"] or 0) + _int(rec[COL_TMO_SALES])
            if COL_TOTAL_KNOCKS in rec:      # absent = no Disposition page
                a["knocks"] = a["knocks"] or [0] * DAYS
                a["knocks"][i] = _int(rec[COL_TOTAL_KNOCKS])
                a["leads"][i] = _int(rec.get(COL_TOTAL_LEADS_KNOCKED))
                a["talk"][i] = talk_tos(rec)
            # Blank = the rep never clocked into TeleMapper that day, which is
            # not the same as a day with no gaps.
            if str(rec.get(COL_TOTAL_GAPS, "")).strip():
                a["gaps"] = a["gaps"] or [0] * DAYS
                a["gaps"][i] = _int(rec[COL_TOTAL_GAPS])
                a["tt"][i] = 1
            for col, into in ((COL_FIRST_KNOCK, "first"),
                              (COL_LAST_KNOCK, "last")):
                m = P._knock_min(str(rec.get(col, "")))
                if m is not None:
                    a[into].append((day, m))

    out = []
    for a in acc.values():
        row = {COL_ID: a["id"], COL_REP: a["rep"],
               COL_FIRST_KNOCK: P._avg_weekday(a["first"]),
               COL_LAST_KNOCK: P._avg_weekday(a["last"]),
               P.K_SAT_FIRST: P._sat_time(a["first"]),
               P.K_SAT_LAST: P._sat_time(a["last"])}
        if a["knocks"] is not None:
            row.update({P.K_TALK_TO: sum(a["talk"]),
                        P.K_DAILY_TALK_TO: a["talk"],
                        P.K_DAILY_KNOCKS: a["knocks"],
                        P.K_TOTAL_KNOCKS: sum(a["knocks"]),
                        P.K_DAILY_LEADS: a["leads"],
                        P.K_TOTAL_LEADS: sum(a["leads"]),
                        P.K_DAILY_SPAN_MIN: P._daily_spans(
                            a["first"], a["last"], monday, DAYS)})
        if a["tmo"] is not None:
            row[COL_TMO_SALES] = a["tmo"]
        if a["gaps"] is not None:
            row.update({P.K_GAP_MIN: sum(a["gaps"]),
                        P.K_DAILY_GAP_MIN: a["gaps"], P.K_TT_DAYS: a["tt"]})
        out.append(row)
    return out


def rows_from_log(grid: list, office: str, aliases: "dict | None" = None
                  ) -> "dict[dt.date, list]":
    """{day: rows} this office has on AUTOMATION MASTER → 'Knocks Daily'.

    FIBER GRIDS ONLY. The tab keeps the fiber columns, so an NDS office's own
    dispositions are not on it and its talk-to's would read zero; those days
    are left out and come from the next source. The office is matched on its
    exact spellings, and a rep listed twice on a day counts once."""
    from automations.icd_sales_board import knocks_log as K
    if not grid:
        return {}
    cols = [str(h).strip() for h in grid[0]]
    want = K._wanted(office, aliases)
    out: dict = {}
    seen: set = set()
    for r in grid[1:]:
        rec = dict(zip(cols, r))
        if (rec.get("Office") or "").strip().lower() not in want:
            continue
        try:
            day = dt.date.fromisoformat((rec.get("Date") or "").strip()[:10])
        except ValueError:
            continue
        key = (day, _rep_key(rec))
        if key in seen:
            continue
        seen.add(key)
        rec.pop("Date", None)
        rec.pop("Office", None)
        out.setdefault(day, []).append(rec)
    return {d: rows for d, rows in out.items()
            if any(str(x.get(COL_TALK_TO_NI, "")).strip() for x in rows)}


def whole(office: str, rows: "list | None") -> bool:
    """Whether a kept day has everything the week needs.

    An office read under two campaigns (Aya) also needs its T-Mobile sales and
    "Current Customer" kept apart. The log tab has only the fiber columns, so
    its copy of her day would put 0 apps back; that day is pulled instead."""
    from automations.rashad_metrics.knocks_pull import campaigns_to_read
    if not rows:
        return False
    return (len(campaigns_to_read(office)) == 1
            or all(COL_TMO_SALES in r for r in rows))


def days_for(offices: "list[str]", days: "list[dt.date]", *,
             live: bool = True, log=print) -> "dict[str, dict]":
    """{office: {day: rows}} for every office and day asked for.

    Cheapest first: this machine's saved day, the log tab, the office's own
    relay, then ONE ownerville session for whatever is left. An office whose
    live pull fails is returned without those days — the caller decides
    whether that costs the board (this office) or one line (Chan)."""
    from automations.icd_sales_board import knocks_log as K
    from automations.knocks_request import service as S
    from automations.rashad_metrics import knocks_relay
    from automations.recruiting_report.fill import _retry, open_by_key

    try:
        aliases = K._load_aliases()
        grid = _retry(open_by_key(K.SHEET_ID).worksheet(K.TAB).get_all_values)
    except Exception as e:  # noqa: BLE001 — the other sources still answer
        log(f"[week] ⚠ 'Knocks Daily' unreadable ({type(e).__name__})")
        aliases, grid = {}, []

    got: dict = {}
    jobs = []
    for office in offices:
        canonical = S.resolve_office(office)
        logged = rows_from_log(grid, office, aliases)
        mine = got.setdefault(office, {})
        need = []
        for d in days:
            rows, src = S.cached_rows(canonical, d)[0], "saved day"
            if not whole(canonical, rows):
                rows, src = logged.get(d), "Knocks Daily"
            if not whole(canonical, rows):
                rows, src = knocks_relay.relayed_rows(
                    knocks_relay.office_key_for(office) or "", office, d,
                    log=log), "its own machine"
            if whole(canonical, rows):
                mine[d] = rows
                log(f"[week] {office} {d}: {len(rows)} rep(s) ({src})")
            else:
                need.append(d)
        if need:
            jobs.append((office, need))
    if not jobs:
        return got
    log("[week] no saved copy: " + "; ".join(
        f"{o} {', '.join(str(d) for d in n)}" for o, n in jobs))
    if not live:
        return got
    from automations.rashad_metrics.knocks_pull import pull_offices_days
    for office, by_day, err in pull_offices_days(jobs):
        if err is not None:
            log(f"[week] ⚠ {office}: {type(err).__name__}: {str(err)[:160]}")
            continue
        for d, rows in by_day.items():
            got[office][d] = rows        # [] = a verified day with no knocks
            S.save_rows(S.resolve_office(office), d, rows)
    return got
