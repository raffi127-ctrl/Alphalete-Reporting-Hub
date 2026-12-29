"""Pull one office's Mon–Sat week from Ownerville — ONE DAY AT A TIME.

Disposition by Rep (p=89) filters via URL ?startDate=&endDate= server-side.
We deliberately do NOT pull the whole week as one ranged table: the ranged
view's First/Last Knock are NOT averages — observed 2026-08-22, Last Knock
tracked the current afternoon clock across three same-day pulls (1:51 →
2:45 → ~3:03 PM), which no 6-day average can do; they're the window's
first and most-recent knock timestamps. (Raf's Loom guessed "average… I
think" — the guess doesn't survive contact.) So the week is SIX single-day
pulls in one session: counts sum across days, and each rep's First / Last
Knock become the true AVERAGE of their daily times, computed here.

Talk-to rule (verified against Raf's own worked spreadsheet, 2026-08-22):
EVERY disposition column counts EXCEPT 'No answer' and 'Inaccessible' —
nobody was talked to in either. The columns are discovered from the live
header row, never listed by position, so a new disposition type Ownerville
adds starts counting on its own (and the run log names the columns summed,
so a surprise addition is visible, not silent). TeleMapper metadata
columns (% Coverage, Device, …) are excluded from both.

Gaps come from the Time Tracker (p=510) JSON, also single-date — 6 calls,
summed per badge ID, riding the same per-day loop cadence.
"""
from __future__ import annotations

import datetime as dt

from automations.total_knocks import pull as knocks
from automations.total_knocks.pull import (
    COL_FIRST_KNOCK,
    COL_ID,
    COL_LAST_KNOCK,
    COL_REP,
    _norm,
    _to_int,
)
from automations.focus_office_att.run_all_owners import (
    _exit_impersonation,
    _find_owner_and_impersonate,
    _navigate_to_office_access,
)
from automations.focus_office_att.step5_fill_one_owner import page_rqst

# Computed / merged keys carried on each rep record next to the COL_* ones.
K_TALK_TO = "Total Talk To's"
K_GAP_MIN = "Gap Minutes"          # summed Time Tracker minutes, Mon–Sat
# Saturday's own knock times (Raf's mockup 2026-08-23: Saturday's schedule
# differs, so it leaves the averages and gets its own columns).
K_SAT_FIRST = "Sat First Knock"
K_SAT_LAST = "Sat Last Knock"
# Doors knocked, kept per DAY (Raf 2026-08-30: "average reps knocking … should
# only count reps that worked 6 days with 20+ knocks per day"). The board's
# rep-knocking test is a per-day one, so a single week total can't answer it —
# 300 doors on Monday and nothing after is not six days of work. K_DAILY_KNOCKS
# is Mon..Sat in order, a 0 for a day the rep never appeared, and the THRESHOLD
# lives in board.py: keeping the raw counts here means moving the bar is a
# re-render, never a re-pull.
K_DAILY_KNOCKS = "Daily Knocks"
K_TOTAL_KNOCKS = "Week Total Knocks"   # their sum — the doors-per-rep numerator
# Leads knocked, same treatment as the doors above: another of the table's own
# aggregates, carried but not drawn until Raf asked for it back 2026-08-30
# ("at the front can we also add Total leads knocked").
K_TOTAL_LEADS = "Week Total Leads Knocked"
# Time-Tracker gap minutes PER DAY, Mon..Sat in order (0 for a day with no
# record). The week's total alone cannot answer "how much of Saturday was gap"
# or "what is the Mon–Fri average", and 2026-08-30 the board needed both:
# Avg Hrs Knocking / Day was subtracting a Mon–SAT average gap from a Mon–FRI
# span, and Raf asked for Saturday's own gap and knocking hours as columns.
# Leads and talk-to's kept PER DAY, Mon..Sat in order — same treatment
# K_DAILY_KNOCKS already got, and for the same reason (Raf 2026-09-13, Loom
# "Adjusting Metrics for Weekdays and Saturday"): he asked for the leads,
# knocks, doors-per-day, talk-to's and %-talk-to's columns to read MON–FRI,
# because Saturday is a short shift on a different schedule and it drags every
# weekday average down. A week total cannot be split after the fact, so the
# per-day numbers are carried from the scrape.
#
# BOTH are additions, not replacements: K_TOTAL_LEADS / K_TALK_TO stay exactly
# as they were, because the columns Raf kept at Mon–Sat (Avg Talk To's / Day,
# Total Apps, Avg Talk To's per App) still read off the week total. A row
# pulled before 2026-09-13 has neither key, and board.py falls back to the
# week total rather than printing a Mon–Sat number under a Mon–Fri label.
K_DAILY_LEADS = "Daily Leads Knocked"
K_DAILY_TALK_TO = "Daily Talk To's"
K_DAILY_GAP_MIN = "Daily Gap Minutes"
# Each day's own knocking SPAN — last knock minus first knock, in minutes, 0
# for a day with no usable pair (Raf 2026-09-15: "for the weekly disposition
# NDS and Fiber are missing 'daily knocks per hour'"). The week only kept the
# AVERAGE first/last knock, and a rate built from averaged times is not the
# average of the daily rates the daily boards print — the kind of mismatch he
# already caught once between the weekly doors column and his dailies.
K_DAILY_SPAN_MIN = "Daily Knock Span Minutes"
# Which days the rep had a Time Tracker record AT ALL, Mon..Sat — 1 = clocked
# into TeleMapper that day. Raf 2026-08-30 (Loom, 12:59): "I should get a
# column that says reps clocked into TeleMapper on Saturday. Because Saturday,
# some of us really suck at our reps working, me included."
#
# It CANNOT be read off K_DAILY_GAP_MIN: that fills 0 for a day with no record,
# which is indistinguishable from a rep who clocked in and took no breaks. The
# presence of the day's row is the signal, so it is captured separately.
K_TT_DAYS = "Time Tracker Days"
# The scraped column those come from. It is one of the table's own aggregates
# (_AGGREGATES), so it stays OFF the board and out of the talk-to sum exactly
# as before — we only carry the number.
_DAY_KNOCKS = "_day_knocks"
_DAY_LEADS = "_day_leads"
COL_TOTAL_KNOCKS = "Total Knocks"
COL_TOTAL_LEADS = "Total Leads Knocked"


def _daily_list(entries, monday, n_days: int = 6):
    """[(day, minutes), …] → a Mon..Sat list, 0 for a day with no record.
    Positional, never packed, so a rep who missed Wednesday reads as a 0 there
    rather than as a shorter week."""
    out = [0] * n_days
    for d, m in entries:
        i = (d - monday).days
        if 0 <= i < n_days:
            out[i] = int(m or 0)
    return out


def _daily_spans(firsts, lasts, monday, n_days: int = 6):
    """[(day, first min)], [(day, last min)] → a Mon..Sat list of each day's
    knocking span in minutes (last − first), 0 for a day without both times or
    with last not after first. Positional like _daily_list. Pure."""
    first = {d: m for d, m in firsts}
    last = {d: m for d, m in lasts}
    out = [0] * n_days
    for d, f in first.items():
        l = last.get(d)
        i = (d - monday).days
        if l is not None and l > f and 0 <= i < n_days:
            out[i] = int(l - f)
    return out


def _avg_weekday(entries):
    """(day, minutes) list → 'h:mm AM/PM' average over Mon–Fri only (Raf's
    mockup 2026-08-23 — Saturday's later start skewed the average)."""
    wk = [m for d, m in entries if d.weekday() < 5]
    return _fmt_knock(round(sum(wk) / len(wk))) if wk else ""


def _sat_time(entries):
    """(day, minutes) list → Saturday's time (one Saturday per window)."""
    st = [m for d, m in entries if d.weekday() == 5]
    return _fmt_knock(st[-1]) if st else ""

# Identity columns — scraped as-is, never counted.
_IDENTITY = {_norm(c) for c in (COL_ID, COL_REP, COL_FIRST_KNOCK,
                                COL_LAST_KNOCK)}
# The table's own aggregates — off the board entirely (Raf 2026-08-22:
# "remove what's in red") and never talk-tos.
_AGGREGATES = {_norm(c) for c in (
    "Total Leads Knocked", "Total Knocks", "Total Scheduled",
)}
# Disposition columns that are NOT talk-tos (nobody answered / nobody
# reachable) — still SHOWN on the board (Raf's green columns include them),
# just excluded from the Total Talk To's sum.
# "Current Customer" is T-Mobile's; not a talk-to until Aya says it is (12/24).
_NO_CONTACT = {_norm(c) for c in ("No answer", "Inaccessible",
                                  "Current Customer")}
# TeleMapper metadata the live table carries that Raf's sheet doesn't
# (Megan 2026-08-22: "remove these ones") — never on the board, and NEVER
# in the talk-to sum: a numeric one ("Total Hours", a bare "% Coverage")
# would silently inflate it.
_METADATA = {_norm(c) for c in (
    "% Coverage", "Coverage", "Device", "TM Version", "Battery",
    "Total Hours", "Territory Name",
)}


def _knock_min(v: str) -> int | None:
    """'2:35 PM' → minutes since midnight; None when blank/unparsable.
    strptime %I (never %-I) so it runs on Windows too."""
    try:
        t = dt.datetime.strptime((v or "").strip(), "%I:%M %p")
        return t.hour * 60 + t.minute
    except ValueError:
        return None


def _fmt_knock(minutes: int) -> str:
    """Minutes since midnight → '2:35 PM' (leading zero stripped by hand)."""
    h24, mm = divmod(int(minutes), 60)
    ampm = "AM" if h24 < 12 else "PM"
    return f"{h24 % 12 or 12}:{mm:02d} {ampm}"


def _navigate_day(page, rqst: str, day: dt.date,
                  *, attempts: int = 3, verbose: bool = True) -> None:
    """Same grid-not-built guard as the daily pull's _navigate (DataTables
    builds from an AJAX call that fires AFTER networkidle).

    The goto is INSIDE the retry, not in front of it (2026-09-20): Colten
    Wright's weekly pull died on `Page.goto: Timeout 25000ms exceeded` with
    all three attempts unused, because a navigation timeout raised past a
    loop that only ever retried a stalled grid. Both halves of "the page did
    not come up" now cost one attempt, not the office — the last attempt
    still raises, so an ownerville that is really down keeps saying so."""
    mdy = day.strftime("%m/%d/%Y")
    url = (f"https://v2.ownerville.com/index.cfm?p=89&rqst={rqst}"
           f"&startDate={mdy}&endDate={mdy}")
    for attempt in range(1, attempts + 1):
        try:
            page.goto(url, wait_until="networkidle", timeout=25000)
        except Exception:  # noqa: BLE001 — slow ownerville, not a dead one
            if attempt == attempts:
                raise      # really down: keep the navigation error as the note
            if verbose:
                print(f"[wkd] ownerville did not finish loading "
                      f"(try {attempt}/{attempts}) — re-navigating", flush=True)
            continue
        try:
            page.wait_for_selector("#table-dispositions thead th",
                                   timeout=15000)
            break
        except Exception:  # noqa: BLE001 — stalled grid, not a fatal state
            if knocks.bounced_off_dispositions(page):
                # p=89 parked on the Welcome page: a permission, not a slow
                # grid (Ja Mosley, 2026-10-13 on) — see DispositionNotOpen.
                raise knocks.DispositionNotOpen(knocks.NOT_OPEN_MSG)
            if attempt == attempts:
                if verbose:
                    print(f"[wkd] grid never built after {attempts} "
                          "navigations — letting the scrape report it",
                          flush=True)
                break
            if verbose:
                print(f"[wkd] disposition grid not built yet "
                      f"(try {attempt}/{attempts}) — re-navigating",
                      flush=True)
    try:  # show all rows on one page where possible
        page.locator(
            "select[name='table-dispositions_length']").select_option("100")
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass


def _raw_headers(page) -> list[str]:
    """The live header row's display text, in table order."""
    return page.evaluate(
        """() => {
            const t = document.querySelector('#table-dispositions');
            if (!t) return [];
            return Array.from(t.querySelectorAll('thead th, thead td'))
                .map(th => (th.innerText||'').trim());
        }""") or []


def _scrape_day_rows(page, campaign_id: str | None = None
                     ) -> tuple[list[dict], list[str], list[str]]:
    """One record per rep from the CURRENT page's (single-day) table. Returns
    (rows, dispo_columns, talk_to_columns):

    * dispo_columns — every disposition column's LIVE display name in table
      order (identity + aggregate columns excluded). These all render on the
      board (Raf 2026-08-22: the green columns), and each record carries its
      count under that name.
    * talk_to_columns — the subset summed into K_TALK_TO (everything except
      No answer / Inaccessible), logged so the applied rule is visible."""
    raws = _raw_headers(page)
    idx = {_norm(h): i for i, h in enumerate(raws)}
    if not idx:
        # Zero headers = the grid never built (see _navigate's retries), not a
        # table shaped differently. Typed so it retries like every other
        # stalled-grid failure instead of reading as a data problem.
        raise knocks.KnocksPullFailed(
            "Disposition grid never rendered a header row (0 headers) — the "
            "scrape stalled, so nothing was read.")
    need = [COL_ID, COL_REP, COL_FIRST_KNOCK, COL_LAST_KNOCK]
    missing = [c for c in need if _norm(c) not in idx]
    if missing:
        raise RuntimeError(
            "Disposition table is missing required column(s): "
            + ", ".join(missing)
            + ". Live headers were: " + ", ".join(sorted(idx)) + ".")

    _knocks_i = idx.get(_norm(COL_TOTAL_KNOCKS))
    _leads_i = idx.get(_norm(COL_TOTAL_LEADS))
    dispo = [(h, i) for i, h in enumerate(raws)
             if h and _norm(h) not in _IDENTITY
             and _norm(h) not in _AGGREGATES
             and _norm(h) not in _METADATA]
    talk_to_cols = [h for h, _ in dispo if _norm(h) not in _NO_CONTACT]
    b2b = _b2b_talk_to_cols(idx, campaign_id, [h for h, _ in dispo])
    if b2b is not None:
        talk_to_cols = b2b

    try:
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#table-dispositions tbody tr').length >= 1",
            timeout=10000)
    except Exception:
        return [], [h for h, _ in dispo], talk_to_cols

    table = page.locator("table#table-dispositions")
    out: list[dict] = []
    seen_ids: set[str] = set()
    for _ in range(20):  # safety cap on pagination
        for tr in table.locator("tbody tr").all():
            cells = [c.inner_text().strip() for c in tr.locator("td").all()]
            if not cells or cells[0].lower().startswith("no data"):
                continue
            if max(idx.values()) >= len(cells):
                continue
            rec: dict = {
                COL_ID: cells[idx[_norm(COL_ID)]],
                COL_REP: cells[idx[_norm(COL_REP)]],
                COL_FIRST_KNOCK: cells[idx[_norm(COL_FIRST_KNOCK)]],
                COL_LAST_KNOCK: cells[idx[_norm(COL_LAST_KNOCK)]],
            }
            for h, i in dispo:
                rec[h] = _to_int(cells[i])
            rec[K_TALK_TO] = sum(rec[h] for h in talk_to_cols)
            # The aggregate the board never shows but the reps-knocking test
            # needs. Absent column = key absent = the board draws the two
            # columns blank rather than a count it couldn't take.
            if _knocks_i is not None and _knocks_i < len(cells):
                rec[_DAY_KNOCKS] = _to_int(cells[_knocks_i])
            if _leads_i is not None and _leads_i < len(cells):
                rec[_DAY_LEADS] = _to_int(cells[_leads_i])
            rid = str(rec[COL_ID]).strip()
            if rid and rid in seen_ids:
                continue
            if rid:
                seen_ids.add(rid)
            out.append(rec)
        nxt = page.locator("#table-dispositions_next").first
        if nxt.count() == 0 or "disabled" in (nxt.get_attribute("class") or ""):
            break
        nxt.click()
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
    return out, [h for h, _ in dispo], talk_to_cols


def _b2b_talk_to_cols(idx: dict, campaign_id: str | None,
                      dispo_names: list[str]) -> list[str] | None:
    """The talk-to columns for a B2B grid, or None when the grid isn't B2B.

    The house rule (every disposition but No answer / Inaccessible) is wrong
    for the two B2B grids (Carlos, 2026-09-28): it would count "None" (knocked,
    nothing recorded), "Inaccurate Lead" and the rest as conversations. They
    take the SAME parts the daily B2B boards sum
    (rashad_metrics.knocks_pull._B2B_*_TALK_TO_PARTS), so a rep's week is the
    sum of his days.

    Also the pin check the daily pull already has: a B2B campaign pinned but
    another grid on screen means every number belongs to another campaign —
    raise rather than draw it (assert_campaign_grid). Lazy import: that module
    is the daily scrape and must stay out of this one's import path."""
    from automations.rashad_metrics import knocks_pull as KP
    if campaign_id and str(campaign_id).strip() in ("2", "16"):
        KP.assert_campaign_grid(idx, campaign_id)
    if KP._is_b2b_att_dispo(idx):
        parts = KP._B2B_ATT_TALK_TO_PARTS
    elif KP._is_b2b_box_dispo(idx):
        parts = KP._B2B_BOX_TALK_TO_PARTS
    else:
        return None
    want = {_norm(p) for p in parts}
    return [h for h in dispo_names if _norm(h) in want]


def _week_tt(page, rqst: str, monday: dt.date, saturday: dt.date,
             verbose: bool = True) -> dict[str, dict]:
    """Time Tracker aggregates, Mon–Sat: {badge_id: {rep, first[], last[],
    gap_min}} — six p=510 calls (the endpoint has no range mode). Carries
    names + daily knock times so a WIRELESS office (no Disposition page at
    all) can still get a knock-times + gaps board."""
    out: dict[str, dict] = {}
    day = monday
    while day <= saturday:
        rows = knocks._scrape_time_tracker_rows(
            page, rqst, day.strftime("%m/%d/%Y"), verbose=False)
        for rec in rows:
            rid = str(rec.get(knocks.COL_ID, "")).strip()
            if not rid:
                continue
            a = out.setdefault(rid, {"rep": rec.get(knocks.COL_REP, ""),
                                     "first": [], "last": [], "gap_min": 0,
                                     "gaps": []})
            _g = int(rec.get(knocks.COL_TOTAL_GAPS) or 0)
            a["gap_min"] += _g
            a["gaps"].append((day, _g))
            a.setdefault("tt_days", []).append((day, 1))
            fm = _knock_min(str(rec.get(knocks.COL_FIRST_KNOCK, "")))
            lm = _knock_min(str(rec.get(knocks.COL_LAST_KNOCK, "")))
            if fm is not None:
                a["first"].append((day, fm))
            if lm is not None:
                a["last"].append((day, lm))
        day += dt.timedelta(days=1)
    if verbose:
        print(f"[wkd] Time Tracker: weekly data for {len(out)} rep(s)",
              flush=True)
    return out


def _pin_campaign(page, rqst: str, campaign_id: str,
                  verbose: bool = True) -> None:
    """Sticky-campaign guard: TeleMapper pages are scoped to whatever campaign
    the session last had selected — by anyone. Best-effort, same as the
    knocks pull's."""
    try:
        page.goto(f"https://v2.ownerville.com/index.cfm?p=88&rqst={rqst}"
                  f"&invD2DClientId={campaign_id}",
                  wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(1000)
        if verbose:
            print(f"[wkd]   pinned TeleMapper campaign "
                  f"(invD2DClientId={campaign_id})", flush=True)
    except Exception as e:  # noqa: BLE001
        if verbose:
            print(f"[wkd]   campaign pin failed ({type(e).__name__}) — "
                  "continuing with the session's current campaign", flush=True)


def _add_day(reads: dict, day: dt.date, got: tuple, where: str) -> None:
    """Add one campaign's day to what the campaigns before it returned."""
    from automations.shared.ownerville_knocks import (merge_campaign_rows,
                                                      same_read)
    rows, cols, talk = got
    if day not in reads:
        reads[day] = (rows, cols, talk)
        return
    rows0, cols0, talk0 = reads[day]
    if _same_day(same_read, rows0, rows):
        raise knocks.KnocksPullFailed(
            f"the second campaign returned the first one's rows ({where}) — "
            "the pin did not take, and adding them would double every rep.")
    reads[day] = (merge_campaign_rows(rows0, rows),
                  cols0 + [c for c in cols if c not in cols0],
                  talk0 + [c for c in talk if c not in talk0])


def _same_day(same_read, a: list, b: list) -> bool:
    """same_read, with this module's own name for the day's doors."""
    def named(rows):
        return [dict(r, **{"Total Knocks": r.get(_DAY_KNOCKS, "")}) for r in rows]
    return same_read(named(a), named(b))


def _add_tt(reads: dict, tt: dict) -> None:
    """Add one campaign's week of Time Tracker rows, rep by rep."""
    have = reads.setdefault("tt", {})
    for rid, a in tt.items():
        if rid not in have:
            have[rid] = a
            continue
        b = have[rid]
        # The tracker can follow the rep rather than the campaign: the same
        # figure on the same day is one figure (see _add_cell).
        gaps = dict(b["gaps"])
        for d, g in a["gaps"]:
            gaps[d] = g if gaps.get(d, g) == g else gaps[d] + g
        b["gaps"] = sorted(gaps.items())
        b["gap_min"] = sum(gaps.values())
        b["tt_days"] = sorted(set((b.get("tt_days") or [])
                                  + (a.get("tt_days") or [])))
        for k, pick in (("first", min), ("last", max)):
            days: dict = {}
            for d, m in list(b[k]) + list(a[k]):
                days[d] = pick(days[d], m) if d in days else m
            b[k] = sorted(days.items())


def pull_office_week(page, cfg: dict, aliases_raw, monday: dt.date,
                     saturday: dt.date, *, verbose: bool = True
                     ) -> tuple[list[dict], list[str]]:
    """One office's week on an already-open ownerville page, aggregated from
    six single-day pulls. For an "impersonate" office the impersonation is
    entered and ALWAYS exited, so the next office starts from master.
    Returns (rows, dispo_columns): rep records carrying COL_ID / COL_REP /
    K_TALK_TO / K_GAP_MIN (absent when the rep has no Time Tracker rows) +
    one summed count per dispo column name; COL_FIRST_KNOCK /
    COL_LAST_KNOCK are each rep's AVERAGE daily first/last knock time
    (days they knocked). dispo_columns is the column-name list in table
    order, for the board's dynamic columns."""
    page.set_default_timeout(60_000)
    page.set_default_navigation_timeout(60_000)

    impersonated = False
    if cfg.get("ov") == "impersonate":
        if _exit_impersonation(page) and verbose:
            print("[wkd]   cleared lingering impersonation", flush=True)
        if not _navigate_to_office_access(page):
            raise RuntimeError(
                "Couldn't reach the Office Access page (?p=901) to "
                f"impersonate {cfg['name']!r}.")
        rqst, reason = _find_owner_and_impersonate(page, cfg["name"],
                                                   aliases_raw)
        if not rqst:
            raise RuntimeError(
                f"Couldn't impersonate {cfg['name']!r}: {reason}")
        impersonated = True
        rqst = page_rqst(page) or rqst
    else:
        rqst = knocks._capture_rqst(page)
        if not rqst:
            raise RuntimeError("Couldn't capture ownerville rqst token from "
                               f"{page.url!r} after login.")

    try:
        # Empty = an office PROVEN to knock something else (none today) — see
        # knocks_pull.CAMPAIGN_OVERRIDES. It is no longer an NDS thing.
        # An office split between campaigns (Aya: AT&T + T-Mobile) is read once
        # per campaign, every day of the week, and the reads are added up.
        camps = [cfg.get("campaign_id")]
        if camps[0]:
            from automations.rashad_metrics.knocks_pull import campaigns_to_read
            camps = campaigns_to_read(cfg["name"], str(camps[0]))
        reads: dict = {}
        for cid in camps:
            if cid:
                _pin_campaign(page, rqst, str(cid), verbose=verbose)
            day = monday
            while day <= saturday and len(camps) > 1:
                _navigate_day(page, rqst, day, verbose=verbose)
                got = _scrape_day_rows(page, cid)
                knocks.tag_tmobile_sales(got[0], cid)
                _add_day(reads, day, got,
                         f"campaign {cid}, {cfg['name']}, {day}")
                day += dt.timedelta(days=1)
            if len(camps) > 1:
                _add_tt(reads, _week_tt(page, rqst, monday, saturday,
                                        verbose=verbose))
        if verbose:
            print(f"[wkd] Disposition by Rep {monday} → {saturday} "
                  f"({cfg['name']}) — day by day", flush=True)
        # SIX single-day pulls, aggregated here — counts sum; First/Last
        # Knock per rep = the AVERAGE of their daily times (see module
        # docstring: the ranged view's times are not averages).
        agg: dict[str, dict] = {}          # badge id → aggregate record
        first_t: dict[str, list[int]] = {}
        last_t: dict[str, list[int]] = {}
        dispo_cols: list[str] = []
        talk_to_cols: list[str] = []
        n_days = (saturday - monday).days + 1
        day = monday
        while day <= saturday:
            if day in reads:
                day_rows, day_cols, day_talk = reads[day]
            else:
                _navigate_day(page, rqst, day, verbose=verbose)
                day_rows, day_cols, day_talk = _scrape_day_rows(
                    page, cfg.get("campaign_id"))
            dispo_cols = day_cols or dispo_cols
            talk_to_cols = day_talk or talk_to_cols
            if verbose:
                print(f"[wkd]   {day} — {len(day_rows)} rep(s)", flush=True)
            for rec in day_rows:
                rid = (str(rec.get(COL_ID, "")).strip()
                       or str(rec.get(COL_REP, "")).strip())
                a = agg.setdefault(rid, {COL_ID: rec.get(COL_ID, ""),
                                         COL_REP: rec.get(COL_REP, "")})
                for c in day_cols:
                    a[c] = int(a.get(c) or 0) + int(rec.get(c) or 0)
                if knocks.COL_TMO_SALES in rec:
                    a[knocks.COL_TMO_SALES] = (
                        int(a.get(knocks.COL_TMO_SALES) or 0)
                        + int(rec.get(knocks.COL_TMO_SALES) or 0))
                if _DAY_LEADS in rec:
                    a[K_TOTAL_LEADS] = (int(a.get(K_TOTAL_LEADS) or 0)
                                        + int(rec.get(_DAY_LEADS) or 0))
                    # …and positionally, so the Mon–Fri columns can be taken
                    # without a second scrape. Same slotting rule as the doors
                    # below: a missed Wednesday is a 0 in Wednesday's slot.
                    a.setdefault(K_DAILY_LEADS, [0] * n_days)
                    _i = (day - monday).days
                    if 0 <= _i < n_days:
                        a[K_DAILY_LEADS][_i] = int(rec.get(_DAY_LEADS) or 0)
                if K_TALK_TO in rec:
                    a.setdefault(K_DAILY_TALK_TO, [0] * n_days)
                    _i = (day - monday).days
                    if 0 <= _i < n_days:
                        a[K_DAILY_TALK_TO][_i] = int(rec.get(K_TALK_TO) or 0)
                if _DAY_KNOCKS in rec:
                    # Slot the day's doors into its own Mon..Sat position, so
                    # a rep who missed Wednesday reads as a 0 there and not as
                    # a five-day week that happens to have five numbers.
                    a.setdefault(K_DAILY_KNOCKS, [0] * n_days)
                    i = (day - monday).days
                    if 0 <= i < n_days:
                        a[K_DAILY_KNOCKS][i] = int(rec.get(_DAY_KNOCKS) or 0)
                fm = _knock_min(str(rec.get(COL_FIRST_KNOCK, "")))
                lm = _knock_min(str(rec.get(COL_LAST_KNOCK, "")))
                if fm is not None:
                    first_t.setdefault(rid, []).append((day, fm))
                if lm is not None:
                    last_t.setdefault(rid, []).append((day, lm))
            day += dt.timedelta(days=1)
        rows = list(agg.values())
        for rid, a in agg.items():
            a[K_TALK_TO] = sum(int(a.get(c) or 0) for c in talk_to_cols)
            fs, ls = first_t.get(rid, []), last_t.get(rid, [])
            # Mon–Fri averages + Saturday's own times (Raf 2026-08-23).
            a[COL_FIRST_KNOCK] = _avg_weekday(fs)
            a[COL_LAST_KNOCK] = _avg_weekday(ls)
            a[K_SAT_FIRST] = _sat_time(fs)
            a[K_SAT_LAST] = _sat_time(ls)
            if K_DAILY_KNOCKS in a:
                a[K_TOTAL_KNOCKS] = sum(a[K_DAILY_KNOCKS])
                # Each day's first→last span, so the board can average the
                # DAILY knocks-per-hour rates (K_DAILY_SPAN_MIN).
                a[K_DAILY_SPAN_MIN] = _daily_spans(fs, ls, monday, n_days)
        if verbose:
            print(f"[wkd] {len(rows)} rep(s) across the week; talk-to = "
                  "sum of: " + ", ".join(talk_to_cols), flush=True)
        tt = (reads["tt"] if "tt" in reads else
              _week_tt(page, rqst, monday, saturday, verbose=verbose))
    finally:
        if impersonated:
            if _exit_impersonation(page):
                if verbose:
                    print("[wkd]   exited impersonation", flush=True)
            elif verbose:
                print("[wkd]   ⚠ exit-impersonation call didn't succeed",
                      flush=True)

    if not rows and tt:
        # WIRELESS / gaps-only office (no Disposition page): build the rep
        # rows straight from the Time Tracker — knock times + gaps are all
        # TeleMapper records for them. NO K_TALK_TO key on these records is
        # what tells the board to draw the reduced gaps-only column set.
        for rid, a in tt.items():
            rows.append({
                COL_ID: rid,
                COL_REP: a["rep"],
                COL_FIRST_KNOCK: _avg_weekday(a["first"]),
                COL_LAST_KNOCK: _avg_weekday(a["last"]),
                K_SAT_FIRST: _sat_time(a["first"]),
                K_SAT_LAST: _sat_time(a["last"]),
                K_GAP_MIN: a["gap_min"],
                K_DAILY_GAP_MIN: _daily_list(a.get("gaps") or [], monday,
                                             (saturday - monday).days + 1),
                K_TT_DAYS: _daily_list(a.get("tt_days") or [], monday,
                                       (saturday - monday).days + 1),
            })
        if verbose:
            print(f"[wkd] gaps-only office: {len(rows)} rep(s) from the "
                  "Time Tracker", flush=True)
        return rows, []

    matched = 0
    for rec in rows:
        rid = str(rec.get(COL_ID, "")).strip()
        if rid in tt:
            rec[K_GAP_MIN] = tt[rid]["gap_min"]
            rec[K_DAILY_GAP_MIN] = _daily_list(tt[rid].get("gaps") or [],
                                               monday, n_days)
            rec[K_TT_DAYS] = _daily_list(tt[rid].get("tt_days") or [],
                                         monday, n_days)
            matched += 1
    if verbose:
        print(f"[wkd] merged weekly gaps onto {matched}/{len(rows)} rep(s)",
              flush=True)
    return rows, dispo_cols
