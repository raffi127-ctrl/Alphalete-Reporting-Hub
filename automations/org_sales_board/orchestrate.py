"""Daily-run orchestrator for the Alphalete ORG Sales Board.

Runs the daily sections in the FASTEST order (sources.run_order):
  Stage 1  HTTP pulls    — cheap (~1-2s), one shared requests.Session,
                           cookies lifted ONCE; sections sharing a pull
                           (Retail NL + Retail Internet) pull together.
  Stage 2  CROSSTAB pulls — expensive UI (~60-90s), one reused patchright
                           browser session, no re-auth between pulls.
  Stage 3  MANUAL         — Frontier only (hand-keyed; filled from a supplied
                           dict, otherwise left for manual entry). Retail JE is
                           now AUTOMATED via je_pull (2026-06-07), pulled in
                           Stage 2's session.

Auth is PATCHRIGHT ONLY, like every other report ([[project_recruiting_
cdp_fragile]]): ONE tableau_session() patchright page for the whole run.
HTTP pulls reuse its cookies via requests_session_from_page(); crosstab
pulls reuse the same page. No CDP / debug-Chrome.

Each source group resolves to an ADAPTER that returns the engine's input
shape {owner_norm: {metric: {date: value}}}. Onboarding a section = wire
its adapter here once its view's per-day columns are confirmed live. Only
`sara_retail` is implemented + verified today; the rest log a clear
"needs live column confirm" and are skipped so the run still completes and
fills everything it can ([[feedback_fill_but_flag]]).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable, Dict, Optional

from automations.org_sales_board import data_gate as _dg
from automations.org_sales_board import fill_section as fs
from automations.org_sales_board import sources as src

PullDict = Dict[str, Dict[str, Dict[dt.date, int]]]


class AdapterContext:
    """Shared state passed to every adapter so they reuse the ONE patchright
    session (page for crosstabs, lifted cookies for HTTP) and a single grid
    read."""
    def __init__(self, *, today, out_dir: Path, from_csv: Optional[Path],
                 page, logfn: Callable[[str], None]):
        self.today = today
        self.out_dir = out_dir
        self.from_csv = from_csv
        self.page = page                # patchright Page (None in offline mode)
        self.logfn = logfn
        self._http_session = None       # lazy requests.Session (cookies once)

    def http_session(self):
        """requests.Session carrying the patchright context's Tableau
        cookies — same bridge opt_nds/opt_retail use for HTTP .csv pulls."""
        if self._http_session is None:
            from automations.shared.tableau_patchright import (
                requests_session_from_page,
            )
            self._http_session = requests_session_from_page(self.page)
        return self._http_session


# ----------------------------------------------------------- adapters

def _adapter_sara_retail(ctx: AdapterContext) -> PullDict:
    """Retail NL + Retail Internet — ONE SARA pull, two metrics.

    Uses the Download → Crosstab worksheet (Eve 2026-06-04): the old View-Data
    scroll-scrape intermittently couldn't activate the worksheet and silently
    dropped a day (Wednesday). The crosstab reads the worksheet directly — the
    same reliable path B2B / NDS / Fiber already use — and the by-day crosstab
    carries every weekday column."""
    from automations.org_sales_board import sara_pull
    from automations.org_sales_board import section_pull
    if ctx.from_csv:
        csv_path = ctx.from_csv
        ctx.logfn(f"  [sara_retail] offline CSV {csv_path}")
    else:
        try:
            return sara_pull.pull_retail_byday(
                ctx.out_dir, ctx.page, today=ctx.today, logfn=ctx.logfn)
        except RuntimeError as e:
            # A WEEK NOBODY SOLD RETAIL IN. Retail is three ICDs, so an empty
            # week is a normal outcome, and Tableau answers an empty view by
            # leaving the sales worksheet out of the Crosstab dialog — the
            # dialog comes up carrying only the workbook's 'Z_Last Refresh'
            # utility sheet. That read as a broken pull: on Tue 2026-09-08 both
            # retail sections were skipped, went out BLANK in the review link
            # on a day whose real answer was 0, and #claudecorrections got a
            # dropped-section alert for a board that was working perfectly.
            #
            # A dialog listing any DATA sheet still raises — that is a rename
            # or a changed view, and it must keep shouting.
            if not section_pull.is_empty_crosstab_dialog(e):
                raise
            ctx.logfn(
                "  ⚠ SARA's pinned week has NO rows — Tableau's Crosstab "
                "dialog lists only the workbook's utility sheet. Nobody sold "
                "retail this week: filling Retail NL + Retail Internet with 0 "
                "for every completed day (an answer, not a failed pull).")
            return fs.EmptyPull()
    return sara_pull.parse_sara_crosstab_byday(csv_path, today=ctx.today)


def _adapter_je_retail(ctx: AdapterContext) -> PullDict:
    """Just Energy retail production (Retail JE section).

    Pulls 'Daily Sales by ICD' (Total Sales per ICD per day) from JE's
    'Thisweek' custom view. fetch() DRIVES the 'Sales Week Ending' dropdown to
    the current reporting week every run (the saved view's pinned week is
    unreliable — it silently sticks on a stale week; see je_pull docstring).
    STALENESS GUARD: at a week's start JE runs a day behind, so if JE hasn't
    posted the current week yet (the date isn't in the dropdown), fill NOTHING
    and flag — never write last week's numbers."""
    from automations.org_sales_board import je_pull
    if ctx.from_csv:
        csv_path = ctx.from_csv
        ctx.logfn(f"  [je] offline CSV {csv_path}")
    else:
        je_pull.clear_empty()
        try:
            csv_path = je_pull.fetch(page=ctx.page, today=ctx.today, verbose=True)
        except je_pull.WeekNotPosted as e:
            # The dropdown itself says JE hasn't posted the week. Early in the
            # week that is JE's day-behind wait (same window as the stale-week
            # check below); later it is JE frozen — fail loud.
            from automations.org_sales_board import week as _wk
            if len(_wk.completed_days(ctx.today or dt.date.today())) >= 3:
                je_pull.note_empty(ctx.today or dt.date.today())
                raise
            ctx.logfn(f"  ⚠ {e} — a day behind; skipping JE fill. Self-heals "
                      f"on the next run once JE posts the week.")
            return {}
        except Exception as e:  # noqa: BLE001 — re-raised unless it's the empty week
            if not je_pull.empty_week_dialog(e, ctx.today):
                if je_pull.view_is_empty(e):
                    je_pull.note_empty(ctx.today or dt.date.today())
                raise
            ctx.logfn(
                f"  ⚠ JE's view is empty for this week — JE hasn't posted it "
                f"yet (a day behind); skipping JE fill. Self-heals on the next "
                f"run once JE posts the week. Dialog said: {str(e)[:200]}")
            return {}
    parsed = je_pull.parse(csv_path, today=ctx.today)
    we = parsed.get("week_ending")
    if not parsed.get("is_current_week"):
        # "A day behind" only ever explains LAST week, and only at the week's
        # start. Anything else is our pull stuck on the saved view's own week
        # (WE 10.18: the week box went unfound and the view sat on 7/5/2026
        # for six days, each run logging this "self-heals" line and the
        # summary still listing Retail JE as filled). Fail the pull so the
        # section is reported skipped — loud — instead of quietly blank.
        from automations.org_sales_board import week as _wk
        _today = ctx.today or dt.date.today()
        _want = _wk.reporting_sunday(_today)
        if (we is None or we < _want - dt.timedelta(days=7)
                or len(_wk.completed_days(_today)) >= 3):
            raise RuntimeError(
                f"JE crosstab shows week ending {we}, expected {_want} — not "
                f"JE running a day behind; the week filter was not driven "
                f"(see the [je] lines above). Retail JE NOT filled.")
        ctx.logfn(
            f"  ⚠ JE shows week ending {we}, NOT the current week — JE hasn't "
            f"posted this week yet; skipping JE fill so stale numbers aren't "
            f"written. Self-heals on the next run once JE posts the week.")
        return {}
    ctx.logfn(f"  [je] week ending {we} (current) — {len(parsed['reps'])} ICD(s)")
    return je_pull.to_board_pull(parsed)


def _make_section_adapter(spec_key: str):
    """Build an adapter for a single-metric scraped section (Fiber/NDS/B2B)
    off its ScrapeSpec. One scrape → engine shape via section_pull."""
    def _adapter(ctx: AdapterContext) -> PullDict:
        from automations.org_sales_board import section_pull
        # NDS reads 'Thisweekandlast' on the daily fill (WIRELESS rows only —
        # proven identical to WIRELESSONLY, 50 owners / 97 cells, 2026-09-30) so
        # the same download also feeds Colten's Southshore Org board. See
        # section_pull.NDS_BOARD_SPEC.
        spec = (section_pull.NDS_BOARD_SPEC if spec_key == "nds"
                else section_pull.SPECS[spec_key])
        today = ctx.today or dt.date.today()
        if ctx.from_csv:
            csv_path = ctx.from_csv
            ctx.logfn(f"  [{spec_key}] offline CSV {csv_path}")
        else:
            try:
                csv_path = section_pull.pull_section_byday(
                    spec, ctx.out_dir, ctx.page, logfn=ctx.logfn, today=today)
            except RuntimeError as e:
                # NDS: the workbook stays the source, Sara fills in when it fails.
                if spec_key == "nds":
                    from automations.org_sales_board import nds_fallback
                    try:
                        pulled = nds_fallback.section_shape(
                            nds_fallback.pull(ctx.page, today, ctx.out_dir,
                                              ctx.logfn), metric=spec.metric)
                    except Exception as fb:  # noqa: BLE001 -- report the first error
                        ctx.logfn(f"  ⚠ Sara fallback for NDS failed too "
                                  f"({type(fb).__name__}: {str(fb)[:80]})")
                    else:
                        nds_fallback.mark_used(today)
                        return pulled
                # A day-behind source whose week hasn't published yet returns an
                # EMPTY view, and Tableau answers an empty view with an empty
                # Crosstab dialog ("saw 0 thumb(s)"). That is a wait, not a
                # breakage — same shape as JE / Frontier above, which return {}
                # when their week isn't posted. Anything else (a dialog that
                # listed OTHER sheets, any other error, or an empty one past
                # noon) still raises and is reported as a dropped section.
                # A dialog listing only the OTHER sheets (Tue 2026-09-29:
                # 5 BOX siblings) is the same wait during that window — see
                # section_pull.is_missing_sheet_dialog.
                no_sheet = (section_pull.is_empty_crosstab_dialog(e)
                            or section_pull.is_missing_sheet_dialog(e))
                if no_sheet and section_pull.empty_week_late(spec, today):
                    # Late, not broken: named as late Tableau, never silent.
                    ctx.logfn(f"  ⚠ {spec.section_label}: this week is still "
                              f"empty in Tableau. Dialog said: {str(e)[:300]}")
                    section_pull.note_lag(spec, {}, today, logfn=ctx.logfn)
                    return {}
                if not (no_sheet
                        and section_pull.empty_week_expected(spec, today)):
                    raise
                ctx.logfn(
                    f"  ⚠ {spec.section_label} hasn't published this week yet "
                    f"(day behind) — the pinned view is empty, so Tableau's "
                    f"Crosstab dialog has no {spec.crosstab_sheet!r}. Not "
                    f"filling it; the 14:30 board-catchup pulls it (and fails "
                    f"loudly if it's still missing then). Dialog said: "
                    f"{str(e)[:300]}")
                return {}
        # Colten's Southshore Org board is built from THIS download — no pull
        # of its own (Megan 2026-09-30: "it shouldn't be an extra pull or extra
        # time added"). Hand it today's NDS + B2B files. Never fatal: the
        # board's fill is this job's real work, and a missed hand-off fails
        # loudly on the Southshore side instead.
        if spec_key == "nds" and not ctx.from_csv:
            from automations.org_sales_board import nds_fallback
            nds_fallback.clear(today)      # the workbook answered this run
        if spec_key in ("nds", "b2b") and not ctx.from_csv:
            try:
                from automations.southshore_org_board import data as _sso
                _sso.adopt(spec_key, csv_path, today)
                ctx.logfn(f"  [{spec_key}] handed to southshore_org_board")
            except Exception as e:  # noqa: BLE001
                ctx.logfn(f"  ⚠ [{spec_key}] couldn't hand the file to "
                          f"southshore_org_board: {type(e).__name__}: {e}")
        # The ICD sales-board site needs SETTLED per-day numbers, and this
        # pull already has them — the fiber crosstab is one row per owner per
        # product with a column per weekday. Storing them here costs no extra
        # Tableau session and no second login. Never fatal: filling the org
        # board is this job's real work.
        if spec_key == "fiber":
            from automations.icd_sales_board import tableau_days
            from automations.org_sales_board import week as _wk
            # THE WEEK THAT WAS PINNED, not the run date. The crosstab has
            # weekday names and no dates, so handing in `today` dated every
            # column backwards from a Tuesday or a Thursday and overwrote the
            # right rows with the wrong ones every morning (2026-09-22).
            pinned = _wk.reporting_sunday(today)
            tableau_days.log_days(csv_path, week_ending=pinned,
                                  log=ctx.logfn)
            # The per-REP view is a second crosstab off the SAME workbook and
            # the same live session, so it costs a download and no extra
            # login. It is what lets every office have a rep-level board
            # without the agent being installed there.
            try:
                rep_csv = tableau_days.pull_reps_with(
                    ctx.page, week_ending=pinned, out_dir=ctx.out_dir,
                    log=ctx.logfn)
                tableau_days.log_rep_days(rep_csv, week_ending=pinned,
                                          log=ctx.logfn)
            except Exception as e:   # noqa: BLE001 — never fatal
                ctx.logfn(f"  board rep days: SKIPPED ({type(e).__name__}: {e})")
            # THE MORNING CHECK, here and nowhere else: this is the moment
            # yesterday has just been settled, so comparing it with what the
            # ECO relay reported live costs no pull and cannot run too early
            # (Megan 2026-09-22). Never fatal, like everything in this block.
            try:
                from automations.icd_sales_board import reconcile
                reconcile.run(days=1, log=ctx.logfn)
            except Exception as e:   # noqa: BLE001
                ctx.logfn(f"  board check: SKIPPED ({type(e).__name__}: {e})")
        parsed = section_pull.parse_byday(spec, csv_path, today)
        # A day-behind source (BOX) that is behind even for a day-behind source
        # says so where the board emails' late-Tableau rule can read it — its
        # crosstab has no date column, so the shared freshness check can't
        # (2026-10-25: Org email for 10/24 held for a Box extract stuck at
        # Thu 10/22). Live pulls only: an offline CSV is somebody's old file.
        if spec.day_behind and not ctx.from_csv:
            section_pull.note_lag(spec, parsed, today, logfn=ctx.logfn)
        # BOX, B2B AND NDS TOO. This job already pulls those campaigns'
        # workbooks;
        # storing their office totals lets the LucyECO boards for those
        # offices be checked against Tableau like the fiber ones, with no
        # extra pull and no extra login (2026-09-22). The check re-runs so a
        # row settled by THIS pull replaces the earlier one. Never fatal.
        if spec_key in ("b2b", "box", "nds"):
            try:
                from automations.icd_sales_board import (reconcile,
                                                         tableau_days as _td)
                _td.log_office_days(parsed, spec_key, log=ctx.logfn)
                reconcile.run(days=1, log=ctx.logfn)
            except Exception as e:   # noqa: BLE001
                ctx.logfn(f"  board office days ({spec_key}): SKIPPED "
                          f"({type(e).__name__}: {e})")
        return parsed
    return _adapter


def _adapter_frontier(ctx: AdapterContext) -> PullDict:
    """Frontier daily production (Frontier section, 1 ICD: Abel Draper).

    Automated 2026-07-07 (was hand-keyed): pulls the emailed Credico 'Daily
    Sales - Frontier - Events by Store' PDF via frontier_pull — NOT Tableau, so
    ctx.page is unused. Day-behind like JE (Sunday posts Monday); to_board_pull
    returns the CURRENT Frontier week only, so a not-yet-posted week never writes
    a stale week's numbers into this week's Sun-Sat columns."""
    from automations.org_sales_board import frontier_pull
    pdf = ctx.from_csv or frontier_pull.fetch(ctx.out_dir)
    if not pdf:
        ctx.logfn("  ⚠ Frontier by-store PDF not in the inbox yet — skipping.")
        return {}
    pull = frontier_pull.to_board_pull(frontier_pull.parse(pdf, today=ctx.today))
    if not pull:
        ctx.logfn("  ⚠ Frontier current week not posted yet (day behind) — "
                  "skipping so no stale week is written.")
    else:
        ctx.logfn("  [frontier] Abel Draper daily filled from the emailed PDF.")
    return pull


def _adapter_verizon(ctx: AdapterContext) -> PullDict:
    """Verizon daily production (Verizon section, 1 ICD: Nicolas Murrugarra).

    Added 2026-10-27 (Carlos asked, Maud confirmed): read from Credico's
    emailed 'Verizon Wireless - Daily Sales Scorecard (SCI) - Wireless Only'
    PDF via verizon_pull — NOT Tableau, so ctx.page is unused. It reaches us
    only through Carlos's forward (~9:31am CT), so the morning fill is two days
    behind and the 14:30 catch-up brings yesterday. Every value carries its
    date, so the fill writes only this board week's days."""
    from automations.org_sales_board import verizon_pull
    pdf = verizon_pull.fetch(ctx.out_dir)
    if not pdf:
        ctx.logfn("  ⚠ Verizon Wireless scorecard PDF not in the inbox — skipping "
                  "(it only arrives through Carlos's forward).")
        return {}
    pull = verizon_pull.to_board_pull(verizon_pull.parse(pdf))
    if not pull:
        ctx.logfn(f"  ⚠ {verizon_pull.ICD} not in {Path(pdf).name} — skipping.")
    else:
        ctx.logfn(f"  [verizon] {verizon_pull.ICD} daily filled from {Path(pdf).name}.")
    return pull


def _adapter_spectrum(ctx: AdapterContext) -> PullDict:
    """Spectrum for Rafael Hidalgo. Off his own Sales Board since 2026-12-14
    (Raf: Charter's tracker runs late); spectrum_pull.SOURCE puts Charter back.
    ctx.page is unused either way."""
    from automations.org_sales_board import spectrum_pull
    days, through = spectrum_pull.load(ctx.today)
    if not through:
        ctx.logfn("  ⚠ no Spectrum sales read — skipping.")
    return spectrum_pull.to_board_pull(days, through)


# shared_key -> adapter. Unlisted keys are not yet implemented.
ADAPTERS: Dict[str, Callable[[AdapterContext], PullDict]] = {
    "sara_retail": _adapter_sara_retail,
    "je": _adapter_je_retail,
    "frontier": _adapter_frontier,
    "verizon": _adapter_verizon,
    "spectrum": _adapter_spectrum,
    "fiber": _make_section_adapter("fiber"),
    "nds": _make_section_adapter("nds"),
    "b2b": _make_section_adapter("b2b"),
    "box": _make_section_adapter("box"),
}


# ----------------------------------------------------------- orchestration

def run_daily(ws, *, dry_run: bool = True, today=None,
              from_csv: Optional[Path] = None,
              only: Optional[list[str]] = None,
              include_captainships: bool = False,
              captainship_programs: Optional[list[str]] = None,
              logfn: Callable[[str], None] = print) -> dict:
    """Execute the daily sections in fastest order under ONE patchright
    session. Returns a summary {filled, skipped, manual}. `only` restricts
    to specific section labels; `from_csv` feeds the SARA adapter offline
    (no browser opened) for engine validation. `include_captainships` runs
    the 10 captainship leaderboards in the SAME session after the sections
    (one login for the whole board) — always needs a live pull."""
    # Does this run actually need a live pull? (Offline if from_csv covers
    # everything, or only manual sections were requested.) Captainships
    # always pull live, so they force the session open.
    needs_pull = include_captainships or (from_csv is None and any(
        s.method != src.MANUAL and src.shared_groups().get(s.shared_key)
        and (not only or s.label in only)
        and s.shared_key in ADAPTERS
        for s in src.DAILY_SOURCES))

    if not needs_pull:
        return _run_daily_inner(ws, page=None, dry_run=dry_run, today=today,
                                from_csv=from_csv, only=only, logfn=logfn,
                                include_captainships=include_captainships,
                                captainship_programs=captainship_programs)

    from automations.shared.tableau_patchright import tableau_session
    with tableau_session(verbose=False) as page:
        return _run_daily_inner(ws, page=page, dry_run=dry_run, today=today,
                                from_csv=from_csv, only=only, logfn=logfn,
                                include_captainships=include_captainships,
                                captainship_programs=captainship_programs)


def _run_daily_inner(ws, *, page, dry_run, today, from_csv, only,
                     logfn, include_captainships=False,
                     captainship_programs=None) -> dict:
    grid = ws.get_all_values()
    raw_aliases = fs.load_aliases()
    ctx = AdapterContext(today=today, out_dir=Path("output"),
                         from_csv=from_csv, page=page, logfn=logfn)
    summary = {"filled": [], "skipped": [], "manual": [], "dropped_days": []}
    _owner_names: set = set()  # every owner/ICD name pulled — for the terminated check
    # {section label: (pull, metric)} for the sections that really pulled this
    # run — handed to the New Owners hook below so it can tell "started selling"
    # from "we never looked today". A section that failed/was skipped is simply
    # absent, and its bank rows keep waiting.
    _pulls_by_label: Dict[str, tuple] = {}

    stage_names = ["Tableau scrape (one session)", "MANUAL"]
    for stage_idx, group in enumerate(src.run_order()):
        if not group:
            continue
        name = stage_names[stage_idx] if stage_idx < len(stage_names) else "?"
        logfn(f"--- Stage {stage_idx + 1}: {name} ---")
        for source in group:
            if only and source.label not in only:
                continue
            sections = src.shared_groups().get(source.shared_key, [source])
            labels = [s.label for s in sections]

            if source.method == src.MANUAL:
                logfn(f"  {labels}: MANUAL — hand-key (rollover still freezes "
                      f"its weekly total)")
                summary["manual"].extend(labels)
                continue

            adapter = ADAPTERS.get(source.shared_key)
            if adapter is None:
                logfn(f"  {labels}: SKIP — adapter not wired yet "
                      f"(needs live column confirm of "
                      f"{source.workbook}/{source.view})")
                summary["skipped"].extend(labels)
                continue

            try:
                pull = adapter(ctx)
            except Exception as e:
                logfn(f"  {labels}: pull FAILED — {type(e).__name__}: {e}")
                summary["skipped"].extend(labels)
                continue
            logfn(f"  {labels}: parsed {len(pull)} owner(s)")
            try:
                _owner_names.update(pull.keys())
            except Exception:  # pull isn't a name-keyed mapping — skip
                pass

            for sec in sections:
                spec = fs.SectionSpec(label=sec.label, metric=sec.metric,
                                      day_behind=_dg.is_lagging(sec.label))
                # A section whose box was DELETED from the board must not take
                # the whole run down with it. find_daily_section raises
                # ValueError when no col-A header row carries 'RUNNING WEEK
                # TOTALS' (fill_section.py:111-114); unguarded, that aborted the
                # daily fill mid-way — sections already written, but
                # captainships, sort, elapsed_totals, the VA compare and the run
                # manifest all skipped, and the Hub reported FAILED. Treat a
                # missing box like a failed pull instead: log it, count it as
                # skipped so run.py reports INCOMPLETE, and keep filling.
                try:
                    plan = fs.plan_section_fill(grid, spec, pull,
                                                raw_aliases=raw_aliases,
                                                today=today)
                except ValueError as e:
                    logfn(f"  ⚠ section {sec.label!r} NOT ON THE BOARD — "
                          f"skipped ({e}). Its pulled production is NOT "
                          f"written anywhere; re-add the box or drop the "
                          f"source from sources.py.")
                    summary["skipped"].append(sec.label)
                    continue
                # A completed day with no column in this box is DROPPED, not
                # late: the day-number row is a `=<prev>+1` chain and a number
                # typed over one cell freezes that day and every day after it
                # on last week's dates (Eve 2026-08-09 — Frontier's Saturday
                # header still read '1' from the week of Aug 1). The fill logs
                # a ⚠ and carries on, so without this the run closes green.
                _stale = fs.missing_day_columns(
                    fs.find_daily_section(grid, sec.label), today)
                if _stale:
                    days = [d.isoformat() for d in _stale]
                    logfn(f"  ⚠ section {sec.label!r}: {len(days)} completed "
                          f"day(s) have NO column — DROPPED: {days}. Its "
                          f"day-number row does not match real dates; run "
                          f"`python -m automations.org_sales_board."
                          f"daynum_repair --apply`, then re-run the section.")
                    summary["dropped_days"].append(f"{sec.label}: {days}")
                # A plan with NO writes means the pull parsed nobody — the
                # source did not answer (fill_section zero-fills a real "nobody
                # sold" day off the sheet, so that case now has writes). For a
                # day-behind section that is the documented wait the adapters
                # above return {} for, and the 14:30 catchup owns it. For
                # anything else it is missing data, and counting it as FILLED
                # is how Retail NL + Retail Internet went out blank on
                # 2026-09-08 with a green run behind them.
                if not plan.updates and not _dg.is_lagging(sec.label):
                    logfn(f"  ⚠ section {sec.label!r}: the pull parsed no "
                          f"owners at all — NOTHING was written and the "
                          f"section keeps whatever was already in it. Treating "
                          f"it as missing data (INCOMPLETE), not as a day with "
                          f"no sales.")
                    summary["skipped"].append(sec.label)
                    continue
                fs.apply_plan(ws, plan, dry_run=dry_run, logfn=logfn)
                summary["filled"].append(sec.label)
                _pulls_by_label[sec.label] = (pull, sec.metric)

    logfn(f"=== daily summary: filled={summary['filled']} "
          f"skipped={summary['skipped']} manual={summary['manual']} "
          f"dropped_days={summary['dropped_days'] or 'none'} ===")

    # NEW OWNERS — the waiting list walks onto the board by itself. Runs HERE,
    # after every section is filled and while the pulls are still in memory: the
    # pull is what proves someone started selling, and inserting a row earlier
    # would shift the rows under the section fills (they're all planned off ONE
    # grid read). Sections that gained a row are re-filled from the same pull
    # inside the hook. Advisory: the board is already correct without it, so a
    # failure here logs and moves on. [[project_new_owners]]
    if _pulls_by_label:
        try:
            from automations.new_owners import hook as _nw
            logfn("--- New Owners (bank -> board) ---")
            summary["new_owners"] = _nw.run(
                ws, _pulls_by_label, today=today, dry_run=dry_run,
                aliases=raw_aliases, logfn=logfn)
        except Exception as e:  # noqa: BLE001 — must never break the board fill
            import traceback as _tb
            logfn(f"  ⚠ new-owners step skipped ({type(e).__name__}: "
                  f"{str(e)[:120]}) — the board fill itself is unaffected.")
            logfn("  new-owners traceback:\n" + _tb.format_exc())

    # Captainship leaderboards reuse THIS session's page — one login for the
    # whole board instead of a second --step captainships pass.
    if include_captainships:
        if page is None:
            logfn("  captainships SKIPPED — no live session (offline run)")
        else:
            from automations.org_sales_board import captainship
            logfn("--- Captainships (same session) ---")
            # BROAD GUARD: the whole captainships phase must NEVER crash the
            # board — the daily sections already filled. Any exception here
            # (setup, program pulls, discover, fill) is caught + LOGGED with its
            # real message + traceback, and flagged so run.py reports INCOMPLETE
            # (retry: --step captainships). (glitch 2026-07-01: an exception
            # early in the captainships phase — before the per-captain fill
            # loop — exited the run.)
            try:
                cap = captainship.run_captainships(ws, page, today=today,
                                                   dry_run=dry_run,
                                                   programs=captainship_programs,
                                                   logfn=logfn)
            except Exception as e:  # noqa: BLE001 — never crash the board on captainships
                import traceback as _tb
                logfn(f"  ⚠ CAPTAINSHIPS PHASE FAILED ({type(e).__name__}: "
                      f"{str(e)[:200]}) — daily sections still filled; "
                      f"re-run --step captainships to retry.")
                logfn("  captainships traceback:\n" + _tb.format_exc())
                cap = {"filled": [], "missing": {}, "failed_programs": [],
                       "failed_captainships": [f"(phase error: {type(e).__name__}: {str(e)[:80]})"]}
            summary["captainships"] = cap
            try:
                _owner_names.update(cap.get("filled", []))
                _owner_names.update((cap.get("missing") or {}).keys())
            except Exception:
                pass

    summary["owners"] = sorted(_owner_names)
    return summary
