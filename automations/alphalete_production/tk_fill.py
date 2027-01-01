"""TK + Talk-To's -- the per-day knock columns on the Alphalete SALES BOARD 2025.

An ADD-ON to the production batch, not a report of its own (Eve 2026-08-31):
no Hub card, no Slack post, no PDF. It writes TWO cells per rep per day.

WHERE THE COLUMNS ARE. Each day's block on 'Sales Board WE m.d' runs
Apps / Int / Int Up / DTV / NL / TK / Cx / Roll Call, and on the tabs that
carry Eve's Talk-To columns three more sit between TK and Cx:
`Total Talk-To's` / `% of TT's per knock` / `AVG app per TT`. That 'TK'
sub-header replaced 'EN' on the WE 9.6 tab -- so the columns are found the way
every other fill on this board finds one: the weekday label in row 1, then the
sub-header in row 3 UNDER it. Never an index; the blocks move every week, the
sub-headers get renamed (this one just was) and the block is 8 columns wide on
an old tab and 11 on a new one.

THE TWO DERIVED COLUMNS ARE FORMULAS, NOT OUR WRITES. `% of TT's per knock` and
`AVG app per TT` are laid in once per tab by
`alphalete_sales_board.talk_to_columns --formulas`, so they follow TK, Talk-To's
and Apps as those keep moving through the day. This fill never touches them.

WHERE THE NUMBERS COME FROM. Ownerville -> TeleMapper Leads -> Disposition by
Rep (p=89) for RAF'S LOCAL OFFICE, for TODAY in Central Time: column
'Total Knocks' for TK, and the calculated 'Total Talk to' (Talk To-Not
Interested + Presentation-Not Interested + Come Back + Sale + Do Not Knock)
for the Talk-To's column. Same scrape the daily Total Knocks board uses --
`total_knocks.pull` -- asked for today instead of yesterday.

TODAY IS A PARTIAL DAY, WHICH IS THE WHOLE POINT: reps knock all day and this
runs every 15 minutes, so every pass sees a bigger number than the last.

  * IT ONLY EVER RAISES. Same rule as the Energy fill and the Vantura board:
    a cell is written only when ownerville says MORE than it already holds.
    Knocks cannot go down within a day, so a pull that comes back short (a
    half-drawn table, a rep briefly missing) can never eat a real number.
  * A CELL SOMEBODY TYPED IN BY HAND IS NEVER TOUCHED. A non-numeric value in
    a TK cell is a human's mark, not our data -- it is left alone and named in
    the log.
  * A REP OWNERVILLE DOESN'T LIST IS LEFT BLANK, not zeroed. The page lists
    reps who knocked; absence at 9 AM means "not out yet", and writing 0 to
    sixty rows every quarter hour would bury the reps who are out.

THIS WRITES NOTHING ANY OTHER JOB READS. It touches only the two columns of the
current week's tab -- not the Total Knocks Sheet, not the /knocks cache, not
the captainship sidecar. Tomorrow morning's boards re-collect the day from
ownerville the way they always did.

AND THE SANDBOX TWIN, if there is one: a tab named 'SANDBOX — <the week's tab>'
gets the same two writes from the same pull, so the Talk-To columns can be
judged on live numbers before they ship (Eve, 2026-09-09). It never affects the
exit code and it cannot fail the run; delete that tab and this goes quiet.
`--no-sandbox` turns it off for one run.

WHERE IT RUNS. Lucy 3, from com.alphalete.production-tk (StartInterval 900).
Every job on one machine shares that machine's ONE OwnerVille session (its
saved storage state -- OWNERVILLE_SESSION_LOCK), so a pass that finds a knocks
pull or a captainship build already holding it on this box SKIPS rather than
fighting for it -- the next tick is 15 minutes away. Other machines signed in
to the same login are not affected (resources/lucy-login-standard.md, 1b).

  python -m automations.alphalete_production.tk_fill              # preview today
  python -m automations.alphalete_production.tk_fill --apply      # write
  python -m automations.alphalete_production.tk_fill --date 2026-08-31
  python -m automations.alphalete_production.tk_fill --sheet-id <sandbox>
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

# Board GEOMETRY is shared with the Energy fill on purpose: same workbook, same
# three header rows, same '(Wk 2)' / '(NC)' name tags. One place to fix when the
# template drifts. Only the sub-header we look for differs.
from automations.energy_slack_fill.run import (
    DAY_LABELS,
    DAY_ROW,
    PROD_SHEET_ID,
    SUB_ROW,
    _cell,
    _norm,
    last_rep_row,
    name_col,
    week_of,
)
from automations.total_knocks.pull import (
    COL_REP,
    COL_TOTAL_KNOCKS,
    COL_TOTAL_TALK_TO,
    KnocksPullFailed,
    central_today,
    pull_disposition_day,
)

CENTRAL = ZoneInfo("America/Chicago")

SHEET_ID = os.environ.get("TK_FILL_SHEET_ID", PROD_SHEET_ID)

# RAF'S OWN MACHINE FIRST (lucy-cleanup 3.8, Megan 2026-12-01). His MacBook is an
# ECO office ('raf') and relays his office's knocks through the day; compared
# with this fill's own ownerville scrape for 11/23-11/30 it matched on every
# rep, every day (172 rep-days, 0 differences). Reading it takes this 15-minute
# job off the box's one shared ownerville session. OFF until Megan OKs it:
# TK_FILL_RELAY=1 or --relay. A quiet or stale machine falls back to the
# scrape, so the worst case is today's behaviour.
RELAY_KEY, RELAY_OWNER = "raf", "Rafael Hidalgo"
USE_RELAY = os.environ.get("TK_FILL_RELAY", "").strip() == "1"
METRIC = "TK"          # the per-day sub-column Total Knocks lands in
# The Talk-To's column, on the tabs that have it. Older tabs do not, and that is
# not an error: the fill writes TK there and says the column is missing.
METRIC_TT = "Total Talk-To's"

# Quiet hours, Central. Every pass costs an ownerville browser session, and the
# heavy overnight jobs on this box (the 4am wave, the 07:15 captainship build)
# share the box's one OwnerVille session. Between these hours nobody is knocking, so the
# tick would rewrite the same number at the price of a session. --force ignores
# the window; TK_FILL_HOURS="5-23" moves it.
ACTIVE_HOURS = os.environ.get("TK_FILL_HOURS", "6-23")

# The SANDBOX TWIN of a week's tab: this in FRONT of the same name.
# 'Sales Board WE 9.13' -> 'SANDBOX — Sales Board WE 9.13'. Every pass
# writes both, from one pull, so the sandbox can be judged on live numbers
# instead of on whatever somebody last queued by hand. No tab by that name =
# nothing happens, which is also how this switches itself off the day the
# sandbox is deleted.
#
# IN FRONT, NOT BEHIND, and that is the whole point. Every reader on this board
# finds the week's tab with a PREFIX match ("sales board we 9.13..."), so a tab
# called '... WE 9.13 SANDBOX' matched them all: on 2026-09-09 the only thing
# keeping Texas de Brazil and the production screenshots off an 11-column
# sandbox was that the live tab happened to sit FIRST in the workbook. Drag the
# sandbox left and they would have read it instead. A leading marker cannot
# match, so the two can sit side by side for as long as the rollout takes.
SANDBOX_PREFIX = "SANDBOX — "


def _log(msg: str = "") -> None:
    print(msg, flush=True)


def _md(d: dt.date) -> str:
    """'Monday 8/31' -- %-m is glibc-only and this runs on Windows too."""
    return f"{d.strftime('%A')} {d.month}/{d.day}"


def in_active_window(now: dt.datetime) -> bool:
    try:
        lo, hi = (int(x) for x in ACTIVE_HOURS.split("-", 1))
    except Exception:  # noqa: BLE001 -- a bad override must not stop the fill
        return True
    return lo <= now.hour <= hi


# --------------------------------------------------------------- sheet ---
def day_block(g, day: dt.date):
    """(Apps column, TK column) for `day`'s block: the weekday's group in row
    1, then its sub-headers in row 3. Apps is the block's first column. Either
    may be None -- a tab still labelled 'EN' has no TK column, and stopping is
    the only safe answer there (guessing a neighbour writes knocks into
    somebody's DTV)."""
    for c in range(1, 120):
        lab = _cell(g, DAY_ROW, c).strip().upper()
        if lab in DAY_LABELS and DAY_LABELS[lab] == day.weekday():
            tk = next((cc for cc in range(c, c + 10)
                       if _cell(g, SUB_ROW, cc).strip().upper() == METRIC), None)
            return c, tk
    return None, None


def tk_col(g, day: dt.date):
    """Just the TK column -- see day_block."""
    return day_block(g, day)[1]


def tt_col(g, day: dt.date):
    """`day`'s 'Total Talk-To's' column, or None on a tab that predates it.

    Bounded by the NEXT weekday label rather than by a column count: the block
    is eight columns wide on the old tabs and eleven on the ones that carry
    these three, so a fixed span would either fall short or read into Monday.
    """
    want = METRIC_TT.strip().lower()
    for c in range(1, 200):
        lab = _cell(g, DAY_ROW, c).strip().upper()
        if lab not in DAY_LABELS or DAY_LABELS[lab] != day.weekday():
            continue
        for cc in range(c, c + 12):
            if cc > c and _cell(g, DAY_ROW, cc).strip().upper() in DAY_LABELS:
                break                               # next day started, no column
            if _cell(g, SUB_ROW, cc).strip().lower() == want:
                return cc
        return None
    return None


def _a1_col(n: int) -> str:
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def ensure_tk_total(ws, g, apps_c: int, tk_c: int, totals_row: int,
                    first: int, last: int, *, apply: bool):
    """Give the TOTALS row's TK cell the same total its neighbours get.

    Eve asked for a total of knocks at the foot of the column (2026-08-31),
    and the board does not reliably have one: on the WE 9.6 tab FOUR of the
    seven day blocks carried a hard-typed `0` in that slot while Wed/Thu/Sun
    already carried the real formula. A total that exists three days a week is
    worse than none, so the fill repairs it.

    THE FORMULA IS COPIED FROM THE APPS COLUMN OF THE SAME BLOCK, not written
    from scratch -- swap its column letter and nothing else. That way the row
    range and the `Field Status <> RT` exclusion always match the totals beside
    it (one TOTALS row, one population), and a template that changes either
    carries us along instead of leaving us behind.

    NEVER overwrites a formula that is already there -- only a blank or a
    hard-typed number, which is the exact shape of the bug. Returns a note or
    None. This does NOT reach Apps: the Apps total is its own SUMIF down its
    own column, never a sum across the TOTALS row.
    """
    tk_a1 = f"{_a1_col(tk_c)}{totals_row}"
    try:
        cur = str(ws.acell(tk_a1, value_render_option="FORMULA").value or "").strip()
        if cur.startswith("="):
            return None
        apps_f = str(ws.acell(f"{_a1_col(apps_c)}{totals_row}",
                              value_render_option="FORMULA").value or "").strip()
    except Exception:  # noqa: BLE001 -- never fail the fill over the total
        return None
    if not apps_f.startswith("="):
        return None
    want = apps_f.replace(f"{_a1_col(apps_c)}{first}:{_a1_col(apps_c)}{last}",
                          f"{_a1_col(tk_c)}{first}:{_a1_col(tk_c)}{last}")
    if want == apps_f:                      # the swap found nothing to swap
        return None
    if not apply:
        return f"{tk_a1} would get the column's total ({cur!r} -> {want})"
    ws.update_acell(tk_a1, want)
    return f"{tk_a1}: total repaired ({cur!r} was hard-typed)"


def apps_counts_tk(ws, apps_c: int, tk_c: int, row: int) -> bool:
    """Does that day's Apps formula ADD the TK cell into the rep's app count?

    THIS IS THE CHECK THIS MODULE EXISTS TO NOT NEED TWICE. The per-day Apps
    cell is =ARRAYFORMULA(IFS(..., (<Int>+<DTV>+<NL>+<6th>))) and that 6th term
    used to be EN -- an Energy SALE, rightly an app. When the sub-header was
    renamed to TK on 2026-08-31 the formula kept pointing at the same column,
    so the first knocks written landed in Apps: the board re-sorted itself by
    knocks and 'Reps that got on the Board' counted people who had sold
    nothing. A knock is not a sale. If the formula still adds us, we write
    NOTHING -- an empty TK column is a missing number, a poisoned Apps column
    is a wrong one, and only one of those is recoverable by the next tick.
    """
    a1 = f"{_a1_col(apps_c)}{row}"
    try:
        f = ws.acell(a1, value_render_option="FORMULA").value or ""
    except Exception:  # noqa: BLE001 -- a guard that crashes is worse than none
        return False
    return f"+{_a1_col(tk_c)}{row})" in str(f)


def roster(g) -> dict:
    """{row: board name} for EVERY rep on the tab -- the board carries two
    numbered sections (the '#' counter restarts partway down) and knocks are
    owed to both, so nothing here filters by Campaign or Team."""
    nc, last = name_col(g), last_rep_row(g)
    return {r: _cell(g, r, nc).strip()
            for r in range(SUB_ROW + 1, last + 1)
            if _cell(g, r, nc).strip()}


def _as_int(raw):
    """The cell as an int, or None when it holds something a human typed."""
    s = str(raw).strip().replace(",", "")
    if not s:
        return 0
    try:
        return int(float(s))
    except ValueError:
        return None


# --------------------------------------------------------------- match ---
# Ownerville hangs a STATUS TAG off the end of some rep names -- 'Edgar Camunez
# RT' -- the way the board hangs '(Wk 2)' / '(NC)' off its own. `_norm` strips
# the board's parenthetical tags; this strips ownerville's trailing one.
#
# Eve, 2026-09-08: an RT rep's knocks DO belong on the board. Until this, the tag
# cost them the match and the two reps who carry it (Edgar Camunez, Ibukunoluwa
# Olapade Ogunlola) had been left blank every day since 2026-08-31 -- 231 knocks
# between them on 9/3 alone. The board is what says whether a row counts (its
# TOTALS already exclude Field Status = RT); ownerville only reports who knocked.
_OV_TAGS = {"rt"}


def _ov_norm(name: str) -> str:
    """`_norm` plus ownerville's trailing status tag. Never strips past two
    words -- a name is a name, and 'RT' as somebody's actual surname would be a
    worse thing to get wrong than a tag left on."""
    parts = _norm(name).split()
    while len(parts) > 2 and parts[-1] in _OV_TAGS:
        parts.pop()
    return " ".join(parts)


def _ends(name: str) -> str:
    """First and last word of a normalised name -- 'justin carlos avila' and
    'justin avila' both collapse to 'justin avila'."""
    parts = _ov_norm(name).split()
    return f"{parts[0]} {parts[-1]}" if len(parts) > 1 else _ov_norm(name)


def match_rows(knocks: dict, rows: dict, aliases: dict = None):
    """Ownerville rep -> board row. Returns (matched, unmatched_ov, ambiguous).

    Matched on the normalised full name first; a nickname in parentheses
    ('Noemi (Ivette) Ontiveros') is stripped by _norm, which is why the board's
    own tags survive.

    THE MIDDLE NAME IS THE ORDINARY CASE, not an exception. Ownerville carries
    the legal name and the board carries what people are called: 'Justin Carlos
    Avila' vs 'Justin Avila' (2026-08-31, the first name this fill missed). So
    a full-name miss falls back to FIRST + LAST word, which reads the two as
    the same person from either direction -- the board is just as likely to be
    the longer one ('Charley Alan Perez').

    A name that lands on TWO rows either way is never guessed: it is reported,
    the same way the Energy fill leaves the doubt blank. That is also why the
    fallback is a second pass and not a looser first pass -- an exact full-name
    hit must never be lost to a first+last collision.
    
    A SPELLING NEITHER PASS CAN SEE ('ortensia martinez' vs the board's
    'Ortencia Denice Martinez', 'Tay'sja' vs 'Taysja') goes to the ICD Aliases
    sheet: `aliases` = focus_office_att.aliases.load_aliases(), consulted only
    for a name that missed, and the board's spelling is then matched the same
    two ways. Never a rename on the board -- Line Up and Stations read those
    names (Eve, 2026-10-26).
    """
    by_norm: dict = {}
    by_ends: dict = {}
    for r, nm in rows.items():
        by_norm.setdefault(_ov_norm(nm), []).append(r)
        by_ends.setdefault(_ends(nm), []).append(r)

    matched: dict = {}
    unmatched: list = []
    ambiguous: list = []
    for ov_name, count in knocks.items():
        hits = by_norm.get(_ov_norm(ov_name), [])
        if not hits:
            hits = by_ends.get(_ends(ov_name), [])
        if not hits and aliases:
            from automations.focus_office_att.aliases import alias_to_canonical
            canon = alias_to_canonical(ov_name, aliases)
            if canon != ov_name:
                hits = (by_norm.get(_ov_norm(canon), [])
                        or by_ends.get(_ends(canon), []))
        if len(hits) == 1:
            matched[hits[0]] = max(matched.get(hits[0], 0), count)
        elif not hits:
            unmatched.append(ov_name)
        else:
            ambiguous.append(ov_name)
    return matched, sorted(unmatched), sorted(ambiguous)


# ----------------------------------------------------------------- run ---
def build_plan(g, col: int, matched: dict, rows: dict):
    """[(rep, a1, current, new)] for the cells that would actually change,
    plus the ones held back because a human had written in them."""
    from gspread.utils import rowcol_to_a1

    plan, protected = [], []
    for r, count in sorted(matched.items()):
        cur_raw = _cell(g, r, col)
        cur = _as_int(cur_raw)
        if cur is None:
            protected.append((rows[r], rowcol_to_a1(r, col), cur_raw))
            continue
        if count > cur:
            plan.append((rows[r], rowcol_to_a1(r, col), cur, count))
    return plan, protected


def relay_records(day: dt.date, now: dt.datetime):
    """Today's rows from Raf's own machine, or None (= scrape). Only for TODAY:
    a back-dated --date run is a repair and goes to ownerville as always."""
    if day != now.date():
        return None
    try:
        from automations.rashad_metrics import knocks_relay as KR
        return KR.todays_rows(RELAY_KEY, RELAY_OWNER,
                              now=now.replace(tzinfo=None), log=_log)
    except Exception as e:  # noqa: BLE001 -- the relay is an extra, never the failure
        _log(f"relay read failed ({type(e).__name__}: {e}) -- scraping")
        return None


def with_spectrum(records: list, day: dt.date) -> list:
    """Raf's AT&T rows plus his Spectrum reps' doors (Raf 2027-01-01: "make it
    where the knocks get added to the sales board"). KNOCKS AND TALK-TO'S ONLY:
    Spectrum SALES stay off this sheet (spectrum_fill.FILL, his call 12/14).

    Same rows his combined knocks board draws, so the two agree. Spectrum
    unreadable = the AT&T rows as they came; the fill only ever raises, so a
    missed pass leaves the last Spectrum number standing, never a smaller one."""
    try:
        from automations.spectrum_knocks import combine as SC
        from automations.weekly_knock_dispositions import teams as TEAMS
        spectrum = SC.load(day, _log)
        if spectrum is None:
            return records
        out, only = SC.combine(records, spectrum, TEAMS.for_office(RELAY_OWNER, day))
        _log(f"spectrum: {len(spectrum)} rep(s) with doors, {len(only)} not on the AT&T list")
        return out
    except Exception as e:  # noqa: BLE001 -- Spectrum never costs the AT&T fill
        _log(f"spectrum knocks not added ({type(e).__name__}: {str(e)[:160]})")
        return records


def compare_relay(day: dt.date, now: dt.datetime) -> int:
    """Pull BOTH sources for today and print them rep by rep. Writes nothing.
    The evidence for switching: knocks only rise, so the relay may trail the
    scrape by up to one relay interval, never lead it."""
    rel = relay_records(day, now)
    try:
        pulled_day, scraped = pull_disposition_day(day, verbose=False)
    except KnocksPullFailed as e:
        _log(f"ownerville pull FAILED: {e}")
        return 75

    def _tk(recs):
        out = {}
        for r in recs or []:
            nm = str(r.get(COL_REP, "")).strip()
            if nm:
                out[nm] = (_as_int(r.get(COL_TOTAL_KNOCKS, 0)) or 0,
                           _as_int(r.get(COL_TOTAL_TALK_TO, 0)) or 0)
        return out
    a, b = _tk(rel), _tk(scraped)
    if rel is None:
        _log("relay: none usable (see the line above) -- nothing to compare")
        return 1
    same = sum(1 for k in a if a.get(k) == b.get(k))
    _log(f"compare {_md(day)}: relay {len(a)} reps {sum(v[0] for v in a.values())} "
         f"knocks · ownerville {len(b)} reps {sum(v[0] for v in b.values())} knocks "
         f"· identical {same}/{len(set(a) | set(b))}")
    for nm in sorted(set(a) | set(b)):
        if a.get(nm) != b.get(nm):
            _log(f"   {nm}: relay {a.get(nm)} vs ownerville {b.get(nm)}  (knocks, talk-to)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="the day to fill (YYYY-MM-DD); default today CT")
    ap.add_argument("--apply", action="store_true",
                    help="write to the Sheet (default is a preview)")
    ap.add_argument("--sheet-id", default=SHEET_ID,
                    help="override the workbook (point at a sandbox copy)")
    ap.add_argument("--tab",
                    help="write to THIS tab instead of the week's own — for a "
                         "sandbox copy like 'Sales Board WE 9.6 Eve Edits', "
                         "which lives in the same workbook and so cannot be "
                         "reached with --sheet-id")
    ap.add_argument("--force", action="store_true",
                    help="run outside the active hours, and don't defer to "
                         "another job holding the ownerville session")
    ap.add_argument("--no-sandbox", action="store_true",
                    help=f"skip the '{SANDBOX_PREFIX}<tab>' twin, which every "
                         "pass fills from the same pull")
    ap.add_argument("--relay", action="store_true",
                    help="read Raf's own machine's relayed knocks first (falls "
                         "back to ownerville when it is quiet); same as "
                         "TK_FILL_RELAY=1")
    ap.add_argument("--compare-relay", action="store_true",
                    help="pull BOTH Raf's relay and ownerville for today and "
                         "print them rep by rep. Writes nothing.")
    a = ap.parse_args(argv)

    day = dt.date.fromisoformat(a.date) if a.date else central_today()
    now = dt.datetime.now(CENTRAL)
    _log(f"TK fill -- {_md(day)}   (now {now:%H:%M} CT)")

    if not a.date and not a.force and not in_active_window(now):
        _log(f"outside the active window ({ACTIVE_HOURS} CT) -- nothing to do")
        return 0

    if a.compare_relay:
        return compare_relay(day, now)

    records = relay_records(day, now) if (USE_RELAY or a.relay) else None
    source = "Raf's machine (relay)" if records is not None else "ownerville"
    if records is not None:
        pulled_day = day
    else:
        # ONE ownerville session per MACHINE. A pass that would fight the
        # morning knocks pull or the captainship build steps aside; the next
        # tick is 15 minutes out and knocks only ever accumulate, so nothing
        # is lost.
        if not a.force:
            from automations.knocks_request.service import ownerville_busy
            busy = ownerville_busy()
            if busy:
                _log(f"ownerville is held by {', '.join(busy)} -- skipping this pass")
                return 0

        try:
            pulled_day, records = pull_disposition_day(day, verbose=True)
        except KnocksPullFailed as e:
            _log(f"ownerville pull FAILED: {e}")
            return 75
        if pulled_day != day:
            _log(f"ownerville answered for {pulled_day}, not {day} -- writing nothing")
            return 75

    # REPS WHO KNOCK UNDER THIS OFFICE BUT BELONG TO ANOTHER OWNER never reach
    # the board (Raf 2026-09-29: "carlos's reps that are selling in my code
    # don't get added to my sales board"). Knocks are the same claim as sales
    # here — this writes the TK and Talk-To columns of the very row his ask is
    # about, and Jorge Gramajo's 34 knocks were on it. Same roster the knock
    # boards and the SaraPlus sweep split on, so one edit moves all three.
    # Existing cells are left alone: this fill only ever raises.
    # Whose board this is, read from the ONE place that declares it — the
    # same workbook the SaraPlus sweep writes.
    from automations.alphalete_sales_board.config import GUEST_HOST
    from automations.total_knocks import guests as _guests
    all_records = list(records)        # the Roadtrips tab reads the unsplit pull
    records, _guested = _guests.split(GUEST_HOST, records, logfn=_log)
    records = with_spectrum(records, day)

    def _counts(column, recs=None):
        out = {}
        for rec in (records if recs is None else recs):
            nm = str(rec.get(COL_REP, "")).strip()
            if not nm:
                continue
            try:
                out[nm] = int(float(str(rec.get(column, "")).replace(",", "") or 0))
            except ValueError:
                continue
        return out

    knocks = _counts(COL_TOTAL_KNOCKS)
    talks = _counts(COL_TOTAL_TALK_TO)
    _log(f"{source}: {len(knocks)} rep(s) with knocks so far today "
         f"({sum(knocks.values())} knocks, {sum(talks.values())} talk-to's)")

    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.alphalete_production.capture import find_week_tab
    ss = open_by_key(a.sheet_id)
    ws = ss.worksheet(a.tab) if a.tab else find_week_tab(ss, day)
    _log(f"sheet: {ss.title!r}"
         f"{'' if a.sheet_id == PROD_SHEET_ID else '   (NOT the prod workbook)'}")

    code = fill_tab(ws, day, knocks, talks, apply=a.apply, retry=_retry)

    # THE SANDBOX TWIN, from the SAME pull. Eve, 2026-09-09: her boss evaluates
    # the Talk-To columns on the sandbox before they ship, and a sandbox that
    # only fills when somebody queues it by hand is not something you can judge.
    #
    # Same pass, not a second LaunchAgent: every job on this box shares its ONE
    # ownerville session, so a second job on the same 15-minute tick would spend its life
    # stepping aside for the first. One scrape, two destinations, and the two
    # tabs cannot disagree.
    #
    # IT CAN NEVER AFFECT PRODUCTION. Its exit code is logged and dropped, and
    # anything it raises is caught: a mirror for evaluation must not page anyone
    # or hold the day. And it disappears by itself -- delete the sandbox tab
    # after rollout and this goes quiet with no code change.
    if not a.tab and not a.no_sandbox:
        twin = SANDBOX_PREFIX + ws.title
        try:
            other = next((w for w in ss.worksheets() if w.title == twin), None)
            if other:
                _log("")
                _log(f"--- sandbox twin: {twin!r} (does not affect the exit code)")
                fill_tab(other, day, knocks, talks, apply=a.apply, retry=_retry)
        except Exception as e:  # noqa: BLE001 -- the twin must never fail the run
            _log(f"sandbox twin {twin!r} failed ({e}) -- production unaffected")

    # THE ROADTRIPS TAB, from the SAME pull (Eve 2026-11-30): Kareem's and
    # Oren's people knock on a guest pass in Raf's ownerville until 12/20.
    # Like the sandbox twin it can never cost the main board its exit code.
    if not a.tab and a.sheet_id == PROD_SHEET_ID:
        try:
            from automations.roadtrip_board import run as _roadtrip
            _log("")
            _log("--- roadtrips tab (does not affect the exit code)")
            _roadtrip.fill_knocks(ss, day, _counts(COL_TOTAL_KNOCKS, all_records),
                                  _counts(COL_TOTAL_TALK_TO, all_records),
                                  apply=a.apply, retry=_retry, logfn=_log)
        except BaseException as e:  # noqa: BLE001 -- incl. SystemExit from find_tab
            if isinstance(e, KeyboardInterrupt):
                raise
            _log(f"roadtrips tab failed ({type(e).__name__}: {e}) -- production unaffected")

    return code


def fill_tab(ws, day, knocks: dict, talks: dict, *, apply: bool, retry) -> int:
    """Write one day's TK + Talk-To's onto ONE tab, from an ownerville pull the
    caller already has. Returns the exit code that tab earned."""
    g = ws.get_all_values()
    _log(f"tab: {ws.title!r}")

    if not week_of(g, day):
        _log(f"{_md(day)} is not inside {ws.title!r}'s week -- writing nothing")
        return 75

    apps_c, col = day_block(g, day)
    if col is None:
        _log(f"no 'TK' sub-header under {day.strftime('%A').upper()} in row 3 of "
             f"{ws.title!r} -- the column was renamed or the block moved. "
             "Nothing written.")
        return 75

    rows = roster(g)
    totals_row = last_rep_row(g) + 1
    note = ensure_tk_total(ws, g, apps_c, col, totals_row,
                           SUB_ROW + 1, totals_row - 1, apply=apply)
    if note:
        _log(note)
    if rows and apps_counts_tk(ws, apps_c, col, min(rows)):
        _log(f"REFUSING TO WRITE: {ws.title!r}'s {day.strftime('%A')} Apps "
             f"formula still ADDS column {_a1_col(col)} (TK) into the rep's app "
             "count -- every knock would be counted as a sale and the board "
             "would re-sort on knocks. Take the '+TK' term out of the Apps "
             "formula on all seven day blocks first (it is a leftover from when "
             "that column was EN).")
        return 75
    matched, unmatched, ambiguous = match_rows(knocks, rows)
    aliases = None
    if unmatched:
        # Only a miss pays the Sheets read.
        try:
            from automations.focus_office_att.aliases import load_aliases
            aliases = load_aliases()
            matched, unmatched, ambiguous = match_rows(knocks, rows, aliases)
        except Exception as e:  # noqa: BLE001 -- aliases never cost the fill
            _log(f"ICD Aliases not read ({type(e).__name__}: {str(e)[:120]})")
    tt_c = tt_col(g, day)
    _log(f"board roster: {len(rows)} rep(s) - matched {len(matched)} - "
         f"TK column {col}"
         + (f", Talk-To's column {tt_c}" if tt_c else
            f" - no {METRIC_TT!r} column on this tab, knocks only"))

    plan, protected = build_plan(g, col, matched, rows)
    # The Talk-To's column rides the SAME pull and the same three rules: it only
    # ever rises, it never overwrites something a human typed, and a rep
    # ownerville does not list stays BLANK rather than being zeroed.
    tt_plan, tt_protected = ([], [])
    if tt_c:
        tt_matched, _u, _a = match_rows(talks, rows, aliases)
        tt_plan, tt_protected = build_plan(g, tt_c, tt_matched, rows)
    if not plan and not tt_plan:
        _log("nothing to write -- the board already holds today's numbers")
    for label, p in (("TK", plan), ("TT", tt_plan)):
        for rep, a1, cur, new in p:
            _log(f"  {label} {a1}  {rep:<36} {cur} -> {new}")
    protected = protected + tt_protected
    if protected:
        _log("")
        _log(f"LEFT ALONE -- {len(protected)} cell(s) hold something a human typed:")
        for rep, a1, raw in protected:
            _log(f"  {a1}  {rep:<36} {raw!r}")
    if unmatched:
        _log("")
        _log(f"NOT ON THE BOARD -- {len(unmatched)} ownerville rep(s) with knocks "
             "and no row (their knocks are not on the board):")
        for nm in unmatched:
            _log(f"  {nm}  ({knocks[nm]} knocks)")
        _log("  fix: add the rep to the tab, or the spelling to the ICD Aliases "
             "sheet -- never a patch here")
    if ambiguous:
        _log("")
        _log(f"AMBIGUOUS -- {len(ambiguous)} name(s) match TWO rows, left blank:")
        for nm in ambiguous:
            _log(f"  {nm}")

    writes = plan + tt_plan
    if writes and apply:
        retry(ws.batch_update,
               [{"range": a1, "values": [[new]]} for _rep, a1, _cur, new in writes])
        _log("")
        _log(f"wrote {len(plan)} TK + {len(tt_plan)} Talk-To cell(s) to {ws.title!r}")
    elif writes:
        _log("")
        _log("PREVIEW -- re-run with --apply to write")

    # 75 = EX_TEMPFAIL, the boards' hold code: the day is INCOMPLETE (a rep with
    # knocks has no row, or a name is ambiguous). What was sure went in, and the
    # next tick fills the rest -- the fill only ever raises.
    return 75 if (unmatched or ambiguous) else 0


if __name__ == "__main__":
    sys.exit(main())
