"""Capture functions for the B2B Metrics runner — one per item KIND.

Each returns a Path to the artifact (PNG, or the .xlsx for the order log), or
raises (the runner's continue-on-failure logs + skips). These are thin adapters
over modules that already exist, so the runner is orchestration only:

  tableau_image     -> owner-sliced Download->Image of a shared TEAM view (Lucy 2)
  order_log_workbook-> att_order_log.run pull + xlsx.build  (Tableau; Lucy 2)
  payout_image      -> att_order_log.payout + box_order_log.png  (Lucy 2 for data)

Sheet-order-log data (order_log + payout) is pulled ONCE and cached on the
office for the run, so the 120MB ORDERLOG export isn't fetched twice.

ALL Tableau items (#1/#2/#3-5/#8) go through the SAME path: load the shared team
view with ?Owner Name=<owner> appended, then apply the per-view sort/crop from
offices.VIEW_META. The sort click + crop-to-last-data-row are reused from
b2b_quality (the module that proved them); this runner no longer routes through
b2b_quality's Carlos-hardcoded SPECS, so the owner slice actually takes effect.
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from automations.b2b_metrics.offices import B2BOffice, OWNER_FIELD, VIEW_META

REPO_ROOT = Path(__file__).resolve().parents[2]


class BlankRender(Exception):
    """A section rendered with no content — refuse it and let it alert.

    WHY (Megan 2026-08-17, on the blank Out of Bounds): "I also should have been
    alerted." A section that comes back empty used to be indistinguishable from
    one that came back fine — the image posted, the run exited 0, the Hub card
    went green. For a CONFIDENTIAL report an empty post is worse than a gap: it
    reads as "nothing to report this week" when the truth was "we asked the wrong
    question". Raising puts the section in the run's `missed` list, which
    write_manifest already turns into a loud 🚨 in
    #claudecorrections-and-requests via shared.section_drop_alert.

    This OVERRIDES the old post_when_blank behaviour (Carlos's Loom: "if it shows
    nothing, we still want the screenshot"). His ask was for a week we had
    verified as genuinely empty; it was never for a blank nobody had checked.
    A verified-empty week still posts — see tableau_image."""


class WeekFilterNotApplied(Exception):
    """A week-pinned view rendered a week OTHER than the one we asked for.

    Tableau drops an unmatched URL filter in SILENCE and serves its own default
    window, so a wrong-week image looks exactly like a right-week one — except
    on the day the default week has no sales yet, when it looks like a clean
    'nothing to report'. That is precisely how Out of Bounds posted an empty
    confidential report on 2026-08-17. Raising here makes the runner SKIP the
    section and record it as missed (which alerts), instead of posting a blank
    whose week nobody can vouch for."""


# --- week pinning -----------------------------------------------------------
# The week rule lives in automations/shared/report_week.py so every week-scoped
# report answers "which week?" the same way — the Monday rollover is what put a
# blank confidential Out of Bounds in Carlos's thread on 2026-08-17. Re-exported
# here because this module's callers already import them from it.
from automations.shared.report_week import (          # noqa: E402
    completed_week_ending as report_week_ending,
    recent_week_endings,
    week_ending, week_value, week_value_variants,
)

# Order-date column in the raw ORDERLOG crosstab — the same one the freshness
# probe (att_order_log.freshness.DATE_COL) and sheet.py key on. Used by the
# --require-fresh gate below to read how far the extract reaches.
_ORDER_DATE_COL = "sp.Order Date (copy)"


class OrderLogNotFresh(Exception):
    """The ORDERLOG extract hasn't reached the prior completed day, so the two
    order-log sections (#8 Order Log, #9 Activation Report Overview) DEFER —
    posted later once it lands — instead of shipping a stale log. Mirrors
    box_order_log's 7:00 --require-fresh gate. Raised ONLY when B2B_REQUIRE_FRESH
    is set (the early/scheduled passes); the floor pass leaves it unset and posts
    whatever the extract has, so the sections are never permanently absent."""

    def __init__(self, maxd, need):
        self.maxd, self.need = maxd, need
        super().__init__(
            "ORDERLOG only through {} (need >= {})".format(maxd, need))


def _require_fresh_gate(lines, log=print) -> None:
    """DEFER the order-log sections unless the ORDERLOG data reaches yesterday.

    Reuses the lines the batch already pulled — NO extra Tableau call. A no-op
    unless B2B_REQUIRE_FRESH is set, so the default path (and the fail-open floor
    pass) is unchanged. 'need' is the prior completed day: same-day B2B orders
    don't finalize until business hours, so gating on today would defer all
    morning; the floor pass is the backstop for a genuine no-prior-day-data day."""
    if not os.environ.get("B2B_REQUIRE_FRESH"):
        return
    from automations.att_order_log.sheet import _parse_date
    dates = [d for d in (_parse_date(l.get(_ORDER_DATE_COL)) for l in lines) if d]
    maxd = max(dates) if dates else None
    need = dt.date.today() - dt.timedelta(days=1)
    if maxd is None or maxd < need:
        log("  [order-log] DEFER — ORDERLOG only through {} (need >= {}); "
            "waiting for a fresher extract".format(maxd, need))
        raise OrderLogNotFresh(maxd, need)
    log("  [order-log] fresh — ORDERLOG through {}".format(maxd))


# --- #6 / #7 : screenshots of the LUCY CHURN tab ---------------------------
def _rolloff_proven_zero(ws) -> bool:
    """A written board whose picked product has NO disconnects also shows a lone
    '#N/A': the list filters to that product and nothing matches. That is a real
    zero, not an unwritten board (Sabrina 2026-11-01: Wireless 77 activations, 0
    disconnects, 3 AIR rows, and #6 failed every retry). True only when the
    board's own row for the picked product proves it: activations > 0 AND
    disconnects exactly 0. Anything unreadable stays False, so the guard holds.
    Filter, header and product are all found by label."""
    grid = ws.get("A1:F14")
    picked = hdr = None
    for row in grid:
        label = str(row[0]).strip().lower() if row else ""
        if label == "filter:" and len(row) > 1:
            picked = str(row[1]).strip().lower()
        elif label == "product":
            hdr = [str(c).strip().lower() for c in row]
        elif hdr and picked and label == picked:
            if "activations" not in hdr or "disconnects" not in hdr:
                return False
            try:
                acts = int(row[hdr.index("activations")])
                discs = int(row[hdr.index("disconnects")])
            except (IndexError, ValueError):
                return False
            return acts > 0 and discs == 0
    return False


def _assert_rolloff_has_data(ws, o: B2BOffice) -> None:
    """#6's blank-guard — the twin of #7's 'no rep rows' check.

    A board whose churn tab has never been written renders the FULL template —
    title, tier legend, column headers — with an empty rolloff list and a lone
    '#N/A' under 'Days Left'. That posts as a confident-looking screenshot of
    nothing (Jamis's board, 2026-08-01), which is worse than a gap: it reads as
    'no churn this week'. #7 already refuses to post blank; #6 didn't.

    Row positions are read from the tab's OWN 'Days Left' header rather than
    hardcoded — these boards are hand-duplicated and drift.
    """
    col_a = ws.get("A1:A200")
    # EXACT match on the header cell, not 'contains': row 2's help text reads
    # "Days left = (Posted+30) - Today...", so a substring match anchors on the
    # caption and waves every blank board through.
    hdr = next((i for i, r in enumerate(col_a, 1)
                if r and str(r[0]).strip().lower() == "days left"), None)
    if hdr is None:
        return          # unknown layout — don't invent a reason to skip
    for r in col_a[hdr:]:
        v = str(r[0]).strip() if r else ""
        # '#N/A' / '#REF!' are the unwritten-board signature, not data.
        if v and not v.startswith("#"):
            return
    if _rolloff_proven_zero(ws):
        return
    raise ValueError(
        "customer_churn: no rolloff rows on {!r} (churn board not written yet "
        "— vantura_churn hasn't run for this office) — skip rather than post "
        "an empty template".format(ws.title))


# Offices whose #6 Customer Churn posts the rendered new-comp image instead
# of the raw tab shot. Carlos 2026-09-13: Jamis and Sabrina "should look
# exactly like mine, except for the cap[tain decelerator] section and below"
# — churn_byod_preview drops that block for non-captains, so adding them
# here gives them everything above it. Any render failure still falls back
# to the plain sheet screenshot.
NEW_COMP_CHURN_OFFICES = {"carlos", "atef", "jamis", "sabrina"}


def _a1_col(n: int) -> str:
    """1-based column index -> A1 letters (27 -> 'AA')."""
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _rep_list_anchor(ws) -> tuple:
    """(col, row) of the per-rep list's 'Rep Name' header — found by LABEL.

    WHY (2026-09-14): this block used to be read as a hardcoded AE14:AF{last}.
    On 2026-09-12 the rolloff list gained 'Lines on Acct' and a real
    'Disconnect Date' (commits e8e3581 / 5fdb2d7), which pushed the rep list two
    columns right, AE -> AG. The WRITER survived it — vantura_churn.fill
    .rep_list_col/.rep_list_row derive their position on purpose — but this
    reader did not. AE then held only the helper block's six rows, `last` came
    back <= the header row, and the blank-guard below fired: Jamis, Atef AND
    Sabrina silently lost #7 from their 4am thread on 9/13 and 9/14 while the
    numbers sat healthy on the board two columns over.

    So: never a column constant here again. The header label is the anchor
    (it is unique tab-wide on all four boards), and the row comes with it
    rather than being assumed to be 15.
    """
    grid = ws.get("A1:BZ80")
    for i, row in enumerate(grid, 1):
        for j, v in enumerate(row):
            if str(v).strip().lower() == "rep name":
                return j + 1, i
    raise ValueError(
        "activation_by_rep: no 'Rep Name' header on {!r} — the per-rep list "
        "is not on this tab (skip rather than screenshot the wrong columns)"
        .format(ws.title))


def churn_tab_image(o: B2BOffice, which: str, out_dir: Path, log=print) -> Path:
    """#6 customer_churn = the tab's main block (0-30 Day Rolloff List); #7
    activation_by_rep = the per-rep list, found by its "Rep Name" header (it
    MOVES — see _rep_list_anchor). Both via the Sheets export
    endpoint (vantura_churn.shot)."""
    from automations.recruiting_report.fill import open_by_key, worksheet_ci
    from automations.vantura_churn import shot

    # worksheet_ci, not .worksheet(): office boards are hand-duplicated and the
    # churn tab's casing drifts ('Lucy Churn' vs 'LUCY CHURN' — Jamis's board,
    # 2026-08-01). Match tolerantly so a new office doesn't fail at 4am.
    ws = worksheet_ci(open_by_key(o.sheet_id), o.churn_tab)
    if which == "customer_churn":
        _assert_rolloff_has_data(ws, o)
        out = out_dir / "customer_churn.png"
        # New-comp rendered image (BYOD/Non-BYOD tiers + captain decelerator,
        # Carlos 2026-09-01: "make sure Lucy2 does it like this ... have him
        # [Atef] do the exact same thing"). Falls back to the plain sheet
        # screenshot on ANY failure so the 7am thread never goes without #6.
        if o.key in NEW_COMP_CHURN_OFFICES:
            try:
                from automations.churn_byod_preview.run import render_office_png
                return render_office_png(o.sheet_id, ws.title, out,
                                         label=o.label, office_key=o.key, ws=ws)
            except Exception as e:  # noqa: BLE001
                log(f"  new-comp churn render failed ({str(e).splitlines()[0][:120]})"
                    " — falling back to sheet screenshot")
        rng = shot.visible_range(ws)
    elif which == "activation_by_rep":
        hdr_c, hdr_r = _rep_list_anchor(ws)
        name_col, rate_col = _a1_col(hdr_c), _a1_col(hdr_c + 1)
        col = ws.get("{c}1:{c}200".format(c=name_col))
        last = max((i for i, r in enumerate(col, 1) if r and r[0].strip()),
                   default=0)
        # Rep rows sit BELOW the "Rep Name" header. If there's nothing there,
        # the churn board hasn't been written yet — DON'T post a 2-row blank
        # (2026-07-22: that "posted" empty and read as missing). Raise so the
        # runner skips + flags it for a rerun instead. The guard compares
        # against the header's OWN row, not a hardcoded 15.
        if last <= hdr_r:
            raise ValueError(
                "activation_by_rep: no rep rows under {}{} on {!r} (churn "
                "board not written yet) — skip rather than post blank"
                .format(name_col, hdr_r, o.churn_tab))
        # One row above the header, same as before — it carries the block's
        # top border into the shot.
        rng = "{n}{top}:{r}{last}".format(n=name_col, r=rate_col,
                                          top=max(1, hdr_r - 1), last=last)
        out = out_dir / "activation_by_rep.png"
    else:
        raise ValueError("unknown churn image {!r}".format(which))
    shot.render(ws, out, rng=rng)
    return out


# --- shared order data (pulled once) ---------------------------------------
_LINE_CACHE: dict = {}


_CSV_ONCE: dict = {}   # date -> shared ORDERLOG csv (pulled ONCE for the batch)

# ACROSS PROCESSES, not just inside one batch (lucy-cleanup 3.4, 2026-12-01).
# Lucy 2 runs this file's ~120MB ORDERLOG pull from SIX separate processes each
# morning (b2b_metrics --all + jamis/luke/sabrina/eveliz/valeria --office), and
# _CSV_ONCE only lives as long as one of them: on 12/01 the pull ran 9 times
# between 4:24 and 8:31, ~15 min each, mostly back to back. A run that finds
# today's file on disk, finished within REUSE_MAX_AGE_S, reads it instead. Kept
# short on purpose: the 8:30 floor pass exists to get a NEWER extract, so a copy
# older than this is always pulled again, and one a --require-fresh gate calls
# behind is deleted so the next run pulls fresh (see _order_lines).
REUSE_MAX_AGE_S = 30 * 60


def _recent_shared(csv: Path):
    """Minutes since today's shared export finished, if it's reusable, else None."""
    import time
    try:
        st = csv.stat()
    except OSError:
        return None
    age = time.time() - st.st_mtime
    if st.st_size >= 1000 and 0 <= age < REUSE_MAX_AGE_S:
        return int(age // 60)
    return None


def _too_old_to_share(csv: Path) -> None:
    """Make _recent_shared() refuse this file from now on. Never raises."""
    import time
    try:
        old = time.time() - REUSE_MAX_AGE_S - 60
        os.utime(csv, (old, old))
    except OSError:
        pass


def _order_lines(o: B2BOffice, out_dir: Path, log=print):
    """The un-pivoted AT&T sales lines for this owner. The ORDERLOG export is the
    SAME all-reps pull for EVERY office (~120MB), so in an --all batch we download
    it ONCE and slice each office out of it (mirrors office_metrics' pull-once) —
    the pull costs the same whether it's 2 offices or 20. order_log + payout share
    the per-office sliced result."""
    if o.key in _LINE_CACHE:
        return _LINE_CACHE[o.key]
    from automations.att_order_log import clean, run as al_run
    today = dt.date.today()
    dkey = today.isoformat()
    csv = _CSV_ONCE.get(dkey)
    from_disk = False
    if csv is None:
        shared = REPO_ROOT / "output" / "b2b_metrics" / "_shared"
        shared.mkdir(parents=True, exist_ok=True)
        csv = shared / "orderlog_{}.csv".format(dkey)
        mins = _recent_shared(csv)
        if mins is not None:
            from_disk = True
            log("  [order-log] reusing today's export another run pulled "
                "{} min ago (no Tableau pull)".format(mins))
        else:
            # Pull to a side file and swap it in whole, so a run reading the
            # shared file can never see half of a 120MB download.
            part = shared / "orderlog_{}.part.csv".format(dkey)
            al_run._pull(today, part, log=log)
            os.replace(part, csv)
        _CSV_ONCE[dkey] = csv
    else:
        log("  [order-log] reusing this batch's export (pulled once)")
    lines = clean.load_rows(csv, owner_prefix=o.owner)   # slice per office
    # DEFER (raise) if --require-fresh and the extract is behind. Runs BEFORE the
    # cache write so payout's re-call re-checks (it reuses the cached CSV, so no
    # re-pull) and both order-log sections defer together.
    try:
        _require_fresh_gate(lines, log=log)
    except OrderLogNotFresh:
        # Behind: age the shared file past REUSE_MAX_AGE_S so the NEXT run
        # pulls fresh instead of borrowing the same stale copy for half an
        # hour. Not deleted: payout's re-call in THIS process still reads it
        # from the same path, exactly as before.
        _too_old_to_share(csv)
        raise
    _LINE_CACHE[o.key] = lines
    return lines


# Sections that draw only THIS Mon-Sun week's sales, so an office with none yet
# renders blank. Everything else blank is still a fault.
WEEK_SALES_SECTIONS = ("sales_metrics", "order_tiered_bonus")


def week_proven_empty(o: B2BOffice, out_dir: Path, log=print,
                      today: dt.date = None):
    """(monday, yesterday) when the order log PROVES this office has sold nothing
    this week, else None (Valeria 2026-12-30: 0 sales Mon + Tue, and both weekly
    pictures paged as broken two days running).

    Proof needs all three: the all-offices export reaches yesterday (so a late
    Tableau is never read as a zero), this office has OLDER orders in it (so a
    wrong owner spelling isn't either), and none dated this week. On a Monday
    there is no finished day yet to prove. Any doubt -> None, and it pages."""
    from automations.att_order_log import clean
    from automations.att_order_log.sheet import _parse_date
    today = today or dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    upto = today - dt.timedelta(days=1)
    if upto < monday:
        return None
    try:
        mine = [d for d in (_parse_date(l.get(_ORDER_DATE_COL))
                            for l in _order_lines(o, out_dir, log=log)) if d]
        if not mine or max(mine) >= monday:
            return None
        grid = clean.load_grid(_CSV_ONCE[dt.date.today().isoformat()])
        hdr = [clean._norm(h).lstrip("\ufeff") for h in grid[0]]
        col = hdr.index(_ORDER_DATE_COL)
        seen = {clean._norm(r[col]) for r in grid[1:] if len(r) > col}
        days = [d for d in (_parse_date(v) for v in seen) if d]
        if not days or max(days) < upto:
            log("   [order-log] can't prove a zero week: the export stops at "
                "{}".format(max(days) if days else None))
            return None
    except Exception as e:  # noqa: BLE001 -- no proof means it still pages
        log("   [order-log] can't prove a zero week ({}: {})".format(
            type(e).__name__, str(e)[:120]))
        return None
    return monday, upto


# --- SaraPlus-first for Carlos's order-log + activation sections ------------
# Carlos 2026-09-14: "have this replace the one that was being made through
# Tableau." His two order-log-family sections (#8 Order Log, #9 Activation
# Report Overview) now build from SaraPlus via sp_order_log — near-live data,
# one unit per LINE, each Active line dated by the flip tracker (verified
# 2026-09-14: settled-week Posted reconciles DD = Tableau = SaraPlus at 75).
# CARLOS ONLY: the SaraPlus login is his dealer; other offices keep Tableau.
# Tableau stays as the FALLBACK on any failure so the thread never goes
# without its sections (same pattern as the activation board's fallback).
_SP_ARTIFACTS: dict = {}


def _saraplus_artifacts(o: B2BOffice, out_dir: Path, log=print) -> dict:
    """{"xlsx": Path, "png": Path} from ONE SaraPlus pull per batch/day."""
    if o.key != "carlos":
        raise RuntimeError("SaraPlus source is Carlos's dealer login only")
    key = dt.date.today().isoformat()
    if key not in _SP_ARTIFACTS:
        from automations.sp_order_log import run as sp
        _SP_ARTIFACTS[key] = sp.build_artifacts(Path(out_dir), log=log)
    return _SP_ARTIFACTS[key]


# --- #6 : the order-log workbook -------------------------------------------
def order_log_workbook(o: B2BOffice, out_dir: Path, log=print) -> Path:
    if o.key == "carlos":
        try:
            path = _saraplus_artifacts(o, out_dir, log=log)["xlsx"]
            log("   ✓ order log [carlos]: SARAPLUS per-line (near-live)")
            return path
        except Exception as e:  # noqa: BLE001 — fall back, never drop the section
            log("   ⚠ SaraPlus order log failed ({}: {}) — falling back to "
                "Tableau".format(type(e).__name__, str(e)[:160]))
    from automations.att_order_log import xlsx
    lines = _order_lines(o, out_dir, log=log)
    # Pending-by-Rep tab is derived from the order-log lines themselves (in-flight
    # DTR status), NOT payroll (Carlos 2026-07-23). xlsx.build builds it in-book.
    out = out_dir / "ATT Order Log {}.xlsx".format(
        dt.date.today().strftime("%m-%d-%Y"))
    xlsx.build(lines, out, today=dt.date.today())
    return out


def revenue_board_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    """The Vantura B2B Revenue Board as the thread's OPENING section (Carlos
    2026-09-14: "let's make the revenue board number one"). Reuses
    vantura_revenue_board's own pull -> price -> render pipeline; the file
    and caption carry the same 'Revenue Board M.D' name its standalone 5:20
    agent dedups on, so that agent skips instead of double-posting. Raising
    here lets the runner skip+flag and retry on a later pass (the export can
    lack yesterday's rows on the earliest run)."""
    import time as _time
    from automations.vantura_revenue_board import run as rb
    upto = dt.date.today() - dt.timedelta(days=1)
    monday = rb.week_of(upto)
    src_csv = rb.OUT_DIR / "orderlog_{}_{}.csv".format(monday, upto)
    if not (src_csv.exists()
            and src_csv.stat().st_mtime > _time.time() - 3600):
        from automations.captainship_boards.run import pull_orderlog
        pull_orderlog(monday, upto, src_csv)
    # Carlos's board = Vantura's Sales Board reps; any other office (Jamis,
    # 2026-10-06: "he asked for the revenue board") = its own rows in the
    # same export, sliced on the owner name before the '['.
    owner_prefix = (None if o is None or o.key == "carlos" else
                    (o.owner_office or o.owner).split("[")[0].strip() or None)
    per_rep, _unpriced = rb.load_priced(src_csv, monday, upto,
                                        owner_prefix=owner_prefix)
    if not rb.att_day_ready(per_rep, upto):
        # A WAIT, not a failure (10/2 ticket): before 06:25 the export often
        # lacks yesterday's rows, and the 7:45 pass renders it fine. Raised as
        # OrderLogNotFresh so the runner DEFERS it and holds the alert until
        # after the floor pass, instead of paging for something that heals.
        days = [d for rec in per_rep.values() for d, v in rec["days"].items()
                if v]
        raise OrderLogNotFresh(max(days) if days else None, upto)
    # Tiers are CARLOS'S comp sheet. Other offices aren't on it (Jamis
    # 2026-10-06, Carlos: "we can just do the base comp for him") — base
    # line prices only, no Tier / Next Tier columns.
    tiered = owner_prefix is None
    rows, office = rb.build_rows(per_rep, monday, upto, tiered=tiered)
    out = Path(out_dir) / "Revenue Board {}.{}.png".format(upto.month,
                                                           upto.day)
    rb.render(rows, office, monday, upto, out, tiered=tiered)
    log("   \u2713 revenue board [{}]: priced + rendered for the thread"
        .format(o.key if o is not None else "carlos"))
    return out


def activation_revenue_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    """The Activation Overview's REVENUE TWIN (Carlos 2026-09-14, mirroring
    the Box thread's): same two week tables in dollars — units priced on the
    office comp, weekly tier bonus rolled in — from the SaraPlus artifacts.
    Carlos only, SaraPlus only: there is no Tableau fallback for this section
    on purpose (a fallback would price Tableau's stale week and post a wrong-
    looking dollar figure; a skipped section is honest)."""
    path = _saraplus_artifacts(o, out_dir, log=log).get("revenue")
    if not path:
        raise RuntimeError("SaraPlus artifacts carry no revenue image")
    log("   \u2713 activation revenue [carlos]: SARAPLUS priced + tier bonus")
    return path


def pending_orders_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    """Carlos only, SaraPlus only (2026-09-13: "like the Box Metrics thread
    ... pending orders on B2B AT&T, right after the activation rate by
    rep"). No Tableau fallback — the per-line in-flight statuses only exist
    in the SaraPlus pull; a skipped section is honest."""
    path = _saraplus_artifacts(o, out_dir, log=log).get("pending")
    if not path:
        raise RuntimeError("SaraPlus artifacts carry no pending image")
    log("   \u2713 pending orders [carlos]: SARAPLUS worklist")
    return path


# --- #7 : the Activation-report-overview image -----------------------------
def payout_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    """Two-week Activated/Cancelled/Still-Open per rep, rendered like BOX's
    payout image. Reuses box_order_log.png with the AT&T rows remapped to the
    keys that renderer expects."""
    from automations.att_order_log import payout as ap
    from automations.box_order_log import png as bpng

    if o.key == "carlos":
        try:
            path = _saraplus_artifacts(o, out_dir, log=log)["png"]
            log("   ✓ activation overview [carlos]: SARAPLUS per-line tracked")
            return path
        except Exception as e:  # noqa: BLE001 — fall back, never drop the section
            log("   ⚠ SaraPlus activation overview failed ({}: {}) — falling "
                "back to Tableau".format(type(e).__name__, str(e)[:160]))
    lines = _order_lines(o, out_dir, log=log)
    tables = ap.build_week_tables(lines, dt.date.today())
    # box png's rows use keys: rep / posted / canceled / pending. Map ours.
    for wk in ("last", "this"):
        for r in tables[wk]["rows"]:
            r["posted"] = r.pop("activated")
            r["pending"] = r.pop("open")
        # The renderer's TOTAL strip reads the table's own totals dict since
        # box png 31ddeb9d — its keys need the same remap or the render
        # KeyErrors on 'posted'.
        t = tables[wk].get("totals")
        if t and "activated" in t:
            t["posted"] = t.pop("activated")
            t["pending"] = t.pop("open")
    out = out_dir / "activation_overview.png"
    # Swap the box renderer's column HEADERS to AT&T's for this render — the
    # count key stays "posted" but the header reads "Posted" (Carlos 2026-07-20),
    # not BOX's "Accepted by Supplier". Restored after, so BOX's own report is
    # untouched.
    saved_cols = list(bpng.COLS)
    bpng.COLS[:] = [
        ("Rep Name", "rep", "left"),
        ("Posted", "posted", "center"),
        ("Cancelled", "canceled", "center"),
        ("Still Open", "pending", "center"),
    ]
    try:
        bpng.render(tables, out,
                    subtitle="Posted & Cancelled are for that posted week — pay "
                             "follows. Still Open = not yet posted, any week.")
    finally:
        bpng.COLS[:] = saved_cols
    return out


# --- #1 / #2 / #3-5 / #8 : Tableau Download->Image, owner-sliced ------------
def _sliced_url(o: B2BOffice, view_key: str, today: dt.date = None) -> str:
    """See _owner_url; an `all_teams` office also opens the B2B team filter."""
    url = _owner_url(o, view_key, today)
    if getattr(o, "all_teams", False):
        from automations.b2b_metrics.offices import with_all_teams
        url = with_all_teams(url)
    return url


def _owner_url(o: B2BOffice, view_key: str, today: dt.date = None) -> str:
    """The URL to capture. A per-office OVERRIDE view is a saved view already
    filtered to the owner — captured as-is, no slice appended. Otherwise it's the
    shared team view with ?<field>=<value> appended (drops :iid, a tab index),
    where the field is the view's own filter_field ("Owner Name" for Sales/OOB,
    "Owner & Office" for churn/activation) and the value is the office's matching
    slice value.

    EXCEPTION — slice_overrides: an override view listed there is a whole-workbook
    saved view (a different layout/expand state, NOT a pre-filtered slice), so it
    still needs the owner slice appended. Used for Carlos's Sales Metrics: his
    CarlosEXP view carries the per-rep EXPANDED layout, but both panels still scope
    to his office via ?Owner Name=<owner> exactly like the shared team view did.
    Re-slicing a view that already bakes the same owner filter is harmless (same
    value), so this is safe whether or not the saved view carries the filter.

    WEEK PIN: a view that names a `week_filter` in VIEW_META (Out of Bounds) also
    gets `&<week field>=<M/D/YYYY>` for the week holding the last completed sales
    day. Without it the view opens on ITS default week, which on a Monday is a
    week with no sales in it yet."""
    meta = VIEW_META.get(view_key, {})
    week_field = meta.get("week_filter")
    if o.is_override(view_key) and view_key not in o.slice_overrides:
        url = o.view_url(view_key)
        # An override view is captured as-is — but the week pin is about WHICH
        # week, not which owner, so a saved view still needs it (its saved week
        # is whatever was on screen the day it was saved).
        if week_field:
            url = _with_week(url, week_field, today,
                             meta.get("week_format", "mdy"),
                             meta.get("week_count", 1))
        return url
    from urllib.parse import quote
    field = meta.get("filter_field", OWNER_FIELD)
    value = _tableau_filter_value(o.slice_value(field))
    # KEEP the view URL's own filters, drop only `:iid` (2026-09-04).
    #
    # This used to be a bare `.split("?")[0]`, which threw away EVERY query
    # param. That was fine while a sliced view was always a bare TEAM url whose
    # only param was :iid — but it makes an all-team base view unusable as a
    # per-office override: CHURNRATES needs `Product Type (Broken Out)` in the
    # URL to say which product, and that param was being deleted a line before
    # the slice was appended, so the view drew whatever product it was saved on.
    #
    # Why that matters now: Jamis's churn renders BLANK because
    # CarlosTEAMWireless returns nothing for his Owner & Office (proven
    # 2026-09-04 — blank with the crop and blank without it, while his numbers
    # fill fine on Carlos's captainship tab from a different view). The fix is
    # the all-team view + a product param + his owner slice, and all three have
    # to survive into the final URL.
    #
    # `:iid` stays dropped on purpose — it is a tab index, not a filter, and
    # carrying a stale one lands the capture on the wrong dashboard tab.
    _raw = o.view_url(view_key)
    _base, _, _qs = _raw.partition("?")
    _keep = [p for p in _qs.split("&")
             if p and not p.startswith(":iid=")]
    # owner_dropdown views (churn since 2026-09-05): the Owner & Office URL
    # param is DEAD on that workbook — ANY value blanks every filter on the
    # view. The slice happens by drive_owner clicking the dropdown in
    # tableau_image's after_load instead, so no owner param is appended here
    # (the product params in _keep still ride along).
    if meta.get("owner_dropdown"):
        url = "{}?{}".format(_base, "&".join(_keep)) if _keep else _base
    else:
        url = "{}?{}{}={}".format(
            _base, ("&".join(_keep) + "&") if _keep else "",
            quote(field), quote(value, safe="\\"))
    if week_field:
        url = _with_week(url, week_field, today,
                         meta.get("week_format", "mdy"),
                         meta.get("week_count", 1))
    return url


def _with_week(url: str, week_field: str, today: dt.date = None,
               fmt: str = "mdy", count: int = 1) -> str:
    """Append the week pin to `url`. `count` > 1 pins the rolling window: a
    comma between values is Tableau's multi-value separator (the same rule
    _tableau_filter_value has to escape around).

    `fmt` because the two ATT week filters disagree: OutofBoundsReport takes ISO
    and ignores M/D/YYYY, while PRODUCTSALESSUMMARY4WK (rep_sales_fill) is the
    other way round and renders nothing at all on ISO. Each view names its own in
    VIEW_META["week_format"] rather than one of them being "the" house format.

    safe="" because quote() leaves '/' alone by default, and a raw-slashed
    '8/16/2026' in a query string is not the same parameter."""
    from urllib.parse import quote
    weeks = (recent_week_endings(today, count) if count > 1
             else [report_week_ending(today)])
    wv = ",".join(w.isoformat() if fmt == "iso" else week_value(w)
                  for w in weeks)
    sep = "&" if "?" in url else "?"
    return "{}{}{}={}".format(url, sep, quote(week_field), quote(wv, safe=""))


# A quick filter's option rows. 2026-12-14: Out of Bounds's week list came back
# as role="option" (it was role="checkbox"), so every aria-checked read said
# "off", no week would tick, the menu stayed open and Download timed out for
# all four offices. The row class and the state are read either way now.
_OPEN_ROWS = ('[role="checkbox"]:visible, .FIItem:visible, '
              '[role="option"][id^="FI_"]:visible')


def row_is_on(el) -> bool:
    """Is this filter row ticked, whichever attribute says so?"""
    for attr in ("aria-checked", "aria-selected"):
        v = el.get_attribute(attr)
        if v is not None:
            return v == "true"
    try:
        box = el.locator("input").first
        return bool(box.count()) and box.is_checked()
    except Exception:  # noqa: BLE001
        return False


def multi_week_landed(page) -> bool:
    """True when the week box reads "(Multiple values)": no box still shows a
    single date, and one shows several values. Read off the boxes themselves,
    so a date inside the table proves nothing either way."""
    import re

    from automations.b2b_quality.run import _IFRAME
    boxes = page.frame_locator(_IFRAME).locator(".tabComboBox")
    multi = False
    try:
        for i in range(min(boxes.count(), 12)):
            t = " ".join((boxes.nth(i).inner_text(timeout=8_000) or "").split())
            if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", t):
                return False
            multi = multi or "multiple value" in t.lower()
    except Exception:  # noqa: BLE001 -- unread is not landed
        return False
    return multi


def _dismiss_menus(page) -> None:
    """Close any open Tableau dropdown HARD, and VERIFY it closed.

    The menu lives INSIDE the viz iframe — so does the Download button
    _download_once clicks next. Three failed dismissal designs on 2026-09-05
    (selection ok, Download→Image timeout 3x, every time): Escape alone; a
    page-coordinate (8,8) click that landed OUTSIDE the iframe; a force-click
    on .tab-glass that evidently hit the wrong glass. So now: a real MOUSE
    click at the iframe's own origin + a few px (inside the frame, top-left
    dead space), then Escape — and loop until no visible checkbox menu items
    remain, up to 5 tries, logging if they survive (the Download click will
    then fail loudly anyway, which beats hiding it)."""
    from automations.b2b_quality.run import _IFRAME
    fr = page.frame_locator(_IFRAME)
    for _ in range(5):
        try:
            still_open = fr.locator(_OPEN_ROWS).count()
        except Exception:  # noqa: BLE001
            still_open = 0
        if not still_open:
            return
        try:
            bb = page.locator(_IFRAME).bounding_box()
            if bb:
                page.mouse.click(bb["x"] + 6, bb["y"] + 6)
        except Exception:  # noqa: BLE001
            pass
        page.keyboard.press("Escape")
        page.wait_for_timeout(1_500)
    print("   [owner] menu items STILL visible after 5 dismissal passes",
          flush=True)


def drive_owner(page, want: str, log=print) -> bool:
    """Open the dashboard's Owner & Office quick filter and leave ONLY the
    member containing `want` (case-insensitive) ticked.

    THE reason this exists (2026-09-05): Owner & Office URL slicing is dead on
    the restructured CHURNRATES workbook — any value, in any encoding (with
    CR, without, the exact member spelling read off this very dropdown),
    resets EVERY filter on the view to None and the board renders blank. The
    dropdown itself still works, so the slice is clicked the way a person
    does it.

    Modelled on _select_week: keyboard-only toggles (Tableau's click-capture
    overlay swallows .click() while leaving aria-checked untouched), tick the
    target FIRST (clearing the last ticked value makes Tableau re-select
    everything), then untick the rest. The box ids on this dashboard are
    EMPTY, so the owner box is found by CONTENT — the member list whose
    entries carry the ' [office]' suffix. Returns True when the wanted member
    ends up ticked."""
    from automations.b2b_quality.run import _IFRAME
    fr = page.frame_locator(_IFRAME)
    boxes = fr.locator(".tabComboBox")
    n_boxes = min(boxes.count(), 12)

    def _open(i):
        for osel in (".tabComboBox", ".tabComboBoxButton", ".tabComboBoxName"):
            try:
                fr.locator(osel).nth(i).click(timeout=10_000)
            except Exception:  # noqa: BLE001
                try:
                    fr.locator(osel).nth(i).focus()
                    page.keyboard.press("Enter")
                except Exception:  # noqa: BLE001
                    continue
            page.wait_for_timeout(2_500)
            for sel in ('[role="checkbox"]', ".QFCheckbox", "[role='option']",
                        ".tabMenuItemName"):
                try:
                    loc = fr.locator(sel)
                    n = min(loc.count(), 300)
                except Exception:  # noqa: BLE001
                    continue
                if not n:
                    continue
                texts, checked = [], []
                for j in range(n):
                    try:
                        texts.append(" ".join(
                            (loc.nth(j).inner_text(timeout=2_000) or "")
                            .split()).lstrip("✓").strip())
                        checked.append(
                            loc.nth(j).get_attribute("aria-checked") == "true")
                    except Exception:  # noqa: BLE001
                        texts.append("")
                        checked.append(False)
                if any(texts):
                    return loc, texts, checked
        return None

    for i in range(n_boxes):
        got = _open(i)
        if not got:
            continue
        loc, texts, checked = got
        if not any("[" in t for t in texts):
            _dismiss_menus(page)
            continue
        picks = [j for j, t in enumerate(texts)
                 if t and want.lower() in t.lower()]
        if not picks:
            log("   [owner] NO member contains {!r} among {} member(s)"
                .format(want, len([t for t in texts if t])))
            _dismiss_menus(page)
            return False
        pick = picks[0]

        def _set(j, on):
            el = loc.nth(j)
            try:
                if (el.get_attribute("aria-checked") == "true") == on:
                    return True
                el.focus()
                page.keyboard.press(" ")
                page.wait_for_timeout(800)
                return (el.get_attribute("aria-checked") == "true") == on
            except Exception:  # noqa: BLE001
                return False

        def _mouse(j):
            # A real mouse click at the row — what proved out on Lucy 2
            # 2026-10-06. (.click() is swallowed by the click-capture overlay;
            # the keyboard toggles flipped aria-checked but never armed Apply.)
            el = loc.nth(j)
            el.scroll_into_view_if_needed(timeout=5_000)
            bb = el.bounding_box()
            page.mouse.click(bb["x"] + 8, bb["y"] + bb["height"] / 2)
            page.wait_for_timeout(1_200)

        # Work on the OPEN menu only. `loc` above spans every checkbox in the
        # frame, including the hidden lists of boxes opened (and closed) while
        # hunting for the owner box — indexing into those clicked nothing on
        # 2026-10-06 and left the slice at "(All)". Re-read the visible rows.
        try:
            vis = fr.locator('[role="checkbox"]:visible')
            vtexts = [" ".join((vis.nth(j).inner_text(timeout=2_000) or "")
                               .split()).lstrip("✓").strip()
                      for j in range(min(vis.count(), 300))]
            vpick = next(j for j, t in enumerate(vtexts)
                         if t and want.lower() in t.lower())
            loc, texts, pick = vis, vtexts, vpick
        except Exception:  # noqa: BLE001 — keep the full-frame read
            pass
        all_idx = next((j for j, t in enumerate(texts) if t == "(All)"), None)
        try:
            # Clear everything via "(All)", then tick the one owner.
            if all_idx is not None and loc.nth(all_idx).get_attribute(
                    "aria-checked") == "true":
                _mouse(all_idx)
            if loc.nth(pick).get_attribute("aria-checked") != "true":
                _mouse(pick)
            ok = loc.nth(pick).get_attribute("aria-checked") == "true"
        except Exception as e:  # noqa: BLE001 — old keyboard path below
            log("   [owner] mouse toggle failed ({}); keyboard fallback"
                .format(e))
            ok = _set(pick, True)
            for j, t in enumerate(texts):
                if j != pick and t:
                    _set(j, False)
        # Tableau's Apply is NOT a <button> — it is
        # <div class="tab-button tab-widget apply"><span class="label">Apply
        # (probed on Lucy 2, 2026-10-06). The old `button:has-text('Apply')`
        # matched nothing, _dismiss_menus' Escape then CANCELLED the pending
        # ticks, and the box stayed "(All)": Jamis, Sabrina and Eveliz all
        # posted the whole-org churn board (Atef's block on top) while this
        # logged "ok". Click the real control.
        # Click the Apply of THIS menu. When an earlier box's menu refuses to
        # close (_dismiss_menus' "STILL visible"), two Apply buttons are on
        # screen and .first hit the other one (2026-10-06, Lucy 2) — so take
        # the visible Apply horizontally nearest the owner row we ticked.
        try:
            px = loc.nth(pick).bounding_box()["x"]
        except Exception:  # noqa: BLE001
            px = None
        for sel in (".tab-button.apply:not(.disabled):visible",
                    ".tab-button.apply:visible",
                    "button:has-text('Apply'):visible"):
            try:
                ap = fr.locator(sel)
                n_ap = ap.count()
                if not n_ap:
                    continue
                best = 0
                if px is not None and n_ap > 1:
                    best = min(range(n_ap), key=lambda k: abs(
                        (ap.nth(k).bounding_box() or {"x": 1e9})["x"] - px))
                ap.nth(best).click(timeout=5_000)
                break
            except Exception:  # noqa: BLE001
                continue
        _dismiss_menus(page)
        page.wait_for_timeout(12_000)          # let the viz redraw
        # VERIFY the slice took — the box's own caption must now name the
        # owner. aria-checked inside the open menu only proves the PENDING
        # tick, which Escape can still throw away.
        try:
            shown = " ".join((boxes.nth(i).inner_text(timeout=5_000) or "")
                             .split())
        except Exception:  # noqa: BLE001
            shown = ""
        applied = want.lower() in shown.lower()
        log("   [owner] dropdown -> {!r} (box now shows {!r}: {})".format(
            texts[pick], shown, "ok" if applied else "NOT APPLIED"))
        return ok and applied
    log("   [owner] no combo box offered an owner-style member list")
    return False


def _tableau_filter_value(value: str) -> str:
    """Make a dimension member safe to pass as a Tableau URL filter value.

    "Owner & Office" CAN be URL-sliced — the long-standing note that it can't
    (workflows/add-b2b-office.md) was wrong, and cost this project two hand-built
    saved views per office plus a run of blank captures. It needs TWO escapes,
    and it silently returns an EMPTY view when either is missing:

      1. the member carries an embedded CARRIAGE RETURN before the office suffix
         ("JAMIS GARAY\\r [atomic marketing, inc.]"), which must survive as %0D.
         Values recorded through the onboarding form lose it, so restore it.
      2. a COMMA inside the value is Tableau's multi-value SEPARATOR — an office
         like "[atomic marketing, inc.]" is otherwise read as two members, and
         neither matches. Escape it as "\\,".

    Proven live on ATTTRACKER-B2B/CHURNRATES/ALLTEAMSEXP, 2026-08-01: with only
    one of the two, every filter reads "(None)" and the table is empty; with both,
    the view scopes to that office's reps. Carlos's own office has no comma in
    its name, which is why this never surfaced until an office that did.
    """
    v = str(value or "")
    if not v:
        return v
    # Restore the CR the form drops: "NAME [office]" -> "NAME\r [office]".
    if "\r" not in v and " [" in v:
        v = v.replace(" [", "\r [", 1)
    return v.replace(",", "\\,")


# Which views need the sort/crop rep-table handling (Activation + Churn — one
# consolidated churn view since 2026-09-05). All views capture the same way
# (cdp_pull Download→Image — the path that reliably auths via Carlos's warm
# Chrome on Lucy 2); these just get the extra sort (Activation) +
# crop-to-last-rep afterward (churn no longer crops — no data_cols).
_REP_TABLE_VIEWS = ("activation_rate", "churn_wireless")

# DIAGNOSTIC 2026-07-21: churn came back as National-Average-only. Download→Image
# exports the WHOLE dashboard, so the rep table should be in the PNG — meaning the
# crop is trimming it off. `runner --no-crop` sets B2B_SKIP_CROP=1 (read at call
# time) to capture uncropped and confirm.
import os as _os


def _crop_to_last_colored_row(png: Path, leading: bool = False,
                              verbose: bool = False) -> bool:
    """Trim the image to END on the last rep row with data, cutting the empty gap
    + the uncoloured table below the rep list. Two modes (reports differ):

      leading=False (CHURN): last rep with a coloured cell in ANY period. Sparse
        products like INT have reps whose only activity is a later column — a
        leading-only rule would drop them (Megan 2026-07-21, Kendrick McClain).
      leading=True (ACTIVATION): last rep with data in the LEADING (0-7 Day)
        column only. The view is sorted 0-7 desc, so reps with no 0-7 activity
        sort to the bottom and should be trimmed (Megan 2026-07-21, end at Aylin).

    Best-effort: any doubt -> keep full."""
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        im = Image.open(png).convert("RGB")
        W, H = im.size
        px = im.load()

        def sat(p):
            return max(p) - min(p) > 45 and max(p) > 90

        if leading:
            # For each row, the x of its LEFTMOST coloured cell. Reps WITH
            # leading-column (0-7) data start their colour in that column; reps
            # without it (sorted to the bottom) start further right. The leading
            # column's x is the MODE of those leftmost-x values (most reps have
            # data there) — robust to the misaligned National-Average band (one
            # row, never the mode). Trim to the last row that starts at that x.
            from collections import Counter
            row_left = {}
            for y in range(0, H, 2):
                for x in range(0, W, 3):
                    if sat(px[x, y]):
                        row_left[y] = x
                        break
            if not row_left:
                return False
            buckets = Counter(round(x / 8) * 8 for x in row_left.values())
            x0 = buckets.most_common(1)[0][0]
            last = 0
            for y, lx in row_left.items():
                if abs(lx - x0) <= 12 and y > last:
                    last = y
        else:
            # Last row with a real RUN of coloured pixels (any column).
            last = 0
            for y in range(H):
                if sum(1 for x in range(0, W, 3) if sat(px[x, y])) > 8:
                    last = y
        if last <= 0:
            return False
        cut = min(H, last + 10)            # +10 keeps the cell's bottom border
        if cut >= H - 4:
            return False                    # nothing meaningful to trim
        im.crop((0, 0, W, cut)).save(png)
        if verbose:
            print("   ✂ cropped to last {} row ({} -> {}px)".format(
                "leading-col" if leading else "coloured", H, cut), flush=True)
        return True
    except Exception as e:  # noqa: BLE001 — a bad crop must never lose the image
        if verbose:
            print("   ⚠ crop failed ({}) — full length kept".format(
                type(e).__name__), flush=True)
        return False


def _collapse_blank_bands(png: Path, min_gap: int = 200, keep: int = 40,
                          verbose: bool = False) -> bool:
    """Shrink every all-white horizontal band taller than `min_gap` px to `keep`
    px — mid-image or trailing. Nothing with ink is ever removed.

    WHY (2026-10-09): a per-office SAVED churn view (Valeria's ValChurnEXP,
    Atef's AtefExp) exports the dashboard at its fixed height, so a short rep
    list leaves Tableau's empty pane in the PNG — 2,440px of white between
    Valeria's rep table and the Disconnect Reason table, 4,188px trailing on
    Atef's. The shared-pull boards (jamis/sabrina/eveliz/luke) have no such
    band, so this is a no-op for them. Best-effort: any doubt -> keep as is."""
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        im = Image.open(png).convert("RGB")
        W, H = im.size
        px = im.load()

        def blank(y):
            return all(min(px[x, y]) >= 245 for x in range(0, W, 2))

        bands, start = [], None
        for y in range(H + 1):
            b = y < H and blank(y)
            if b and start is None:
                start = y
            elif not b and start is not None:
                if y - start > min_gap:
                    bands.append((start, y))
                start = None
        if not bands:
            return False
        pieces, y0 = [], 0
        for s, e in bands:
            pieces.append(im.crop((0, y0, W, s + keep)))
            y0 = e if e < H else H
        if y0 < H:
            pieces.append(im.crop((0, y0, W, H)))
        out = Image.new("RGB", (W, sum(p.size[1] for p in pieces)), "white")
        y = 0
        for p in pieces:
            out.paste(p, (0, y))
            y += p.size[1]
        out.save(png)
        if verbose:
            print("   ✂ collapsed {} blank band(s) ({} -> {}px)".format(
                len(bands), H, out.size[1]), flush=True)
        return True
    except Exception as e:  # noqa: BLE001 — never lose the image over a trim
        if verbose:
            print("   ⚠ blank-band trim failed ({}) — kept as is".format(
                type(e).__name__), flush=True)
        return False


def _select_week(page, want, log=print) -> bool:
    """Drive the dashboard's week dropdown to `want`. Returns True if it moved.

    `want` is a date OR a list of dates (newest first). A list ticks EVERY week
    given and unticks every other date, so the view shows one multi-week window
    — Carlos's three-week Out of Bounds ask. A bare date behaves exactly as it
    always did, so the single-week views are untouched.

    WHY NOT THE URL. On OutofBoundsReport the `?Sale Date Week Ending
    (mon-sun)=` parameter is inert — proved 2026-08-17 against the live view
    with seven variants (plain, :revert=all, :refresh=yes, ISO, the caption
    without its suffix, week-only, and the .csv endpoint): every one still drew
    8/23/2026. The Owner Name slice on the SAME url applies fine, so it is this
    one field, whose datasource name evidently differs from the caption the
    dashboard prints. The dropdown itself is right there on the dashboard —
    Tableau renders it as a .tabComboBox — so we click it the way the person who
    files this report by hand does.

    Found positionally by CONTENT, not index: the box whose current value looks
    like a date. The dashboard has four quick filters ((All), the owner, the
    week, (All)) and their order is a layout detail that can change.
    """
    import re

    from automations.b2b_quality.run import _IFRAME
    fr = page.frame_locator(_IFRAME)
    wants = list(want) if isinstance(want, (list, tuple)) else [want]
    # Every spelling of every wanted week — what a menu item is matched against.
    targets = tuple(v for w in wants for v in week_value_variants(w))
    # The primary (newest) week, for the log lines and the single-week shortcut.
    targets_primary = week_value_variants(wants[0])

    boxes = fr.locator(".tabComboBox")
    idx, cur = None, ""
    for i in range(min(boxes.count(), 12)):
        try:
            t = " ".join((boxes.nth(i).inner_text(timeout=8_000) or "").split())
        except Exception:  # noqa: BLE001
            continue
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", t):
            idx, cur = i, t
            break
    if idx is None:
        log("   ⚠ week dropdown not found on the dashboard")
        return False
    # Single week only: if the control already reads it, there is nothing to do.
    # A multi-week window can NEVER short-circuit here — the control collapses to
    # "(Multiple values)" and never names the individual weeks, so the only
    # honest check is to open the menu and read the checkboxes.
    if len(wants) == 1 and cur in targets_primary:
        log("   week dropdown already on {}".format(cur))
        return True
    log("   week dropdown is on {} — selecting {}".format(
        cur, ", ".join(week_value(w) for w in wants)))
    # OPEN. A .tabComboBox is a composite: the value label, a name container and
    # the arrow button. Which of them actually opens the menu differs by Tableau
    # build, so try each, and stop as soon as menu items appear.
    openers = [(".tabComboBox", idx), (".tabComboBoxButton", idx),
               (".tabComboBoxName", idx)]
    item_sels = (".tabMenuItemName", ".tabComboBoxMenuItem", "[role='option']",
                 "[role='menuitem']", ".tabMenuItem", ".QFCheckbox",
                 "[role='checkbox']")

    # The week filter's own DOM token, so the checkbox list we toggle is THIS
    # dropdown's and not another quick filter's.
    #
    # WHY (2026-08-17): a frame-wide [role='checkbox'] search found a 117-item
    # date list, focus+Space flipped it, 8/23 genuinely unchecked — and the week
    # dropdown still read '8/23/2026' on every attempt. The dashboard carries
    # four quick filters and the list being toggled belonged to one of the
    # others. Tableau embeds the field name in each checkbox's id (the same
    # property box_order_log.window._all_item keys on), so scope by that.
    token = ""
    try:
        raw = boxes.nth(idx).get_attribute("id") or ""
        log("   [week] dropdown id={!r}".format(raw[:120]))
        # ids look like FI_federated.0brn…,none:<field>:nk98096…_<value>
        bits = [b for b in raw.split(":") if b and not b.startswith("FI_")]
        if bits:
            token = bits[0].strip().lstrip("﻿")
            log("   [week] scoping menu to id token {!r}".format(token))
    except Exception:  # noqa: BLE001
        pass

    def _menu_items():
        """(selector, texts) for whichever selector has the open menu's items."""
        sels = ([('[role="checkbox"][id*="{}"]'.format(token))] if token
                else []) + list(item_sels)
        for sel in sels:
            try:
                loc = fr.locator(sel)
                n = min(loc.count(), 300)
            except Exception:  # noqa: BLE001
                continue
            if not n:
                continue
            if sel is not sels[0]:
                log("   [week] falling back to {} (token scope empty)".format(sel))
            texts = []
            for j in range(n):
                try:
                    texts.append(" ".join(
                        (loc.nth(j).inner_text(timeout=3_000) or "").split()
                    ).lstrip("✓").strip())
                except Exception:  # noqa: BLE001
                    texts.append("")
            if any(t for t in texts):
                return sel, loc, texts
        return None, None, []

    for osel, oidx in openers:
        try:
            fr.locator(osel).nth(oidx).click(timeout=15_000)
        except Exception:  # noqa: BLE001
            try:
                fr.locator(osel).nth(oidx).focus()
                page.keyboard.press("Enter")
            except Exception:  # noqa: BLE001
                continue
        page.wait_for_timeout(3_000)
        sel, loc, texts = _menu_items()
        if not sel:
            log("   [week] {} -> no menu items appeared".format(osel))
            continue
        log("   [week] {} opened {} ({} items): {}".format(
            osel, sel, len(texts), " | ".join(t for t in texts[:20] if t)))
        # Ground truth for the next run if this one still misses: the ids the
        # items actually carry.
        for j in range(min(3, len(texts))):
            try:
                log("   [week] item[{}] {!r} id={!r}".format(
                    j, texts[j], (loc.nth(j).get_attribute("id") or "")[:120]))
            except Exception:  # noqa: BLE001
                pass
        picks = [j for j, t in enumerate(texts) if t in targets]
        if not picks:
            continue
        pick = picks[0]
        if len(picks) < len(wants):
            # Say which weeks the dropdown does not offer rather than quietly
            # rendering a narrower window than Carlos asked for.
            got = {texts[j] for j in picks}
            log("   [week] only {}/{} wanted week(s) offered — missing {}".format(
                len(picks), len(wants),
                ", ".join(week_value(w) for w in wants
                          if not any(v in got for v in week_value_variants(w)))))
        # This is a MULTI-SELECT checkbox list (it carries an "(All)" item), so
        # picking a week is two moves: check the one we want, then uncheck the
        # week it was on. Check FIRST — Tableau re-selects everything if the
        # last checked value is cleared.
        #
        # And the toggle is KEYBOARD ONLY. .click() (force or not) is swallowed
        # by Tableau's click-capture overlay and leaves aria-checked untouched —
        # which is why the previous pass reported "picked" and still rendered
        # 8/23. Same finding, same fix as box_order_log.window
        # .release_pinned_filters. [[reference_tableau_pinned_id_filters]]
        def _set(j: int, want: bool) -> bool:
            el = loc.nth(j)
            try:
                if row_is_on(el) == want:
                    return True
                el.focus()
                page.keyboard.press(" ")
                page.wait_for_timeout(6_000)
                if row_is_on(el) == want:
                    return True
                glyph = el.locator(".FICheckRadio").first
                if glyph.count():
                    glyph.click(timeout=10_000)
                    page.wait_for_timeout(6_000)
                return row_is_on(el) == want
            except Exception:  # noqa: BLE001
                return False

        # Check EVERY wanted week before unchecking anything (Tableau re-selects
        # the whole list if the last checked value is cleared).
        checked = []
        for j in picks:
            if _set(j, True):
                checked.append(j)
                log("   [week] checked {}".format(texts[j]))
            else:
                log("   ⚠ {} would not check".format(texts[j]))
        if not checked:
            # What the row really is, for the next fix; then shut the menu, or
            # it sits over the toolbar and Download times out.
            try:
                log("   [week] row html: {}".format(
                    (loc.nth(pick).evaluate("e => e.outerHTML") or "")[:700]))
            except Exception:  # noqa: BLE001
                pass
            _dismiss_menus(page)
            continue
        import re as _re
        keep = set(checked)
        for j, t in enumerate(texts):
            if j in keep or not _re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", t):
                continue
            try:
                if row_is_on(loc.nth(j)):
                    _set(j, False)
                    log("   [week] unchecked {}".format(t))
            except Exception:  # noqa: BLE001
                pass
        # APPLY. A multi-value quick filter can be set to "Apply" mode, where
        # toggling a checkbox stages the change and nothing requeries until the
        # apply control is pressed — which is exactly what the first keyboard
        # pass looked like: 8/23 unchecked in the DOM, the view still drawing
        # 8/23. Press it if it's there; harmless when it isn't.
        # The LABEL selectors matter most: this dropdown's apply control carries
        # no tabApplyButton class and no aria-label (proved 2026-08-19 — the
        # three-week pick staged correctly, nothing pressed apply, and the menu
        # stayed OPEN over the toolbar, so Download→Image then timed out three
        # times). Match the visible word, and CLICK it — unlike the checkboxes,
        # the apply control is a real button that takes a click.
        applied = False
        for asel in (".tabApplyButton", ".ApplyButton",
                     "[role='button'][aria-label*='Apply']",
                     "[role='button']:has-text('Apply')",
                     "button:has-text('Apply')",
                     "text=\"Apply\""):
            try:
                btn = fr.locator(asel).first
                if not btn.count():
                    continue
                try:
                    btn.click(timeout=10_000)
                except Exception:  # noqa: BLE001 — fall back to the keyboard
                    btn.focus()
                    page.keyboard.press("Enter")
                log("   [week] pressed apply ({})".format(asel))
                applied = True
                page.wait_for_timeout(8_000)
                break
            except Exception:  # noqa: BLE001
                continue
        if not applied:
            # Not fatal on a filter that commits per click, but on a staged one
            # it means nothing took — say so instead of reporting a clean pick.
            log("   ⚠ [week] no apply control found — if this filter stages its "
                "changes the selection has NOT committed")
        # CLOSE IT, AND PROVE IT CLOSED (2026-08-20). A single click at (8, 8)
        # did not reliably dismiss this menu, and an open menu sits ON TOP of the
        # viz toolbar — so the Download→Image click that follows hits the overlay
        # and times out. That is how out_of_bounds dropped from all four B2B
        # threads on 8/20: the pick itself was fine, the menu just never got out
        # of the way. Escape is safe HERE (apply already committed above) but not
        # before it, which is why the first attempt stays a plain click.
        # Order matters. Clicking the combo box AGAIN is what actually toggles a
        # Tableau quick-filter shut — the corner click and Escape both left it
        # open on 8/20, which is the whole reason this section stopped posting.
        # The click-outside has to land INSIDE THE IFRAME. page.mouse.click(8, 8)
        # and page.keyboard.press hit the OUTER document, which the menu never
        # sees — that is why both "worked" and left it open on 8/20. Click the
        # viz's own title bar (top-left of the frame body, well clear of the
        # filter row) and send Escape to an element inside the frame.
        def _closers():
            yield "click inside the frame", lambda: fr.locator("body").click(
                position={"x": 8, "y": 8}, timeout=5_000)
            yield "toggle the combo box", lambda: boxes.nth(idx).click(
                timeout=5_000, force=True)
            yield "Escape inside the frame", lambda: (
                fr.locator("body").press("Escape", timeout=5_000))
            yield "click the outer page", lambda: page.mouse.click(8, 8)

        for how, act in _closers():
            try:
                if not fr.locator(sel).first.is_visible(timeout=3_000):
                    break
            except Exception:  # noqa: BLE001 — gone/detached reads as closed
                break
            try:
                act()
                log("   [week] closing the menu — {}".format(how))
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(2_000)
        try:
            still_open = fr.locator(sel).first.is_visible(timeout=3_000)
        except Exception:  # noqa: BLE001
            still_open = False
        if still_open:
            # Say it plainly: the capture that follows is the thing that breaks,
            # and this is the reason it will.
            log("   ⚠ [week] the menu is STILL open over the toolbar — the "
                "Download→Image click will likely time out")
        else:
            log("   [week] menu closed")
        page.wait_for_timeout(20_000)           # let the viz requery
        # The control's OWN value is the honest read of whether it moved —
        # independent of the caption the dashboard prints.
        try:
            now = " ".join((boxes.nth(idx).inner_text(timeout=10_000)
                            or "").split())
        except Exception:  # noqa: BLE001
            now = "?"
        log("   ✓ picked {} from {} — dropdown now reads {!r}".format(
            ", ".join(texts[j] for j in checked), sel, now))
        return True
    log("   ⚠ {} not offered by the week dropdown".format(
        ", ".join(week_value(w) for w in wants)))
    return False


def _read_viz_text(page, log=print) -> str:
    """The rendered viz's own text (iframe body), or "" if it can't be read.

    Used to VERIFY a week-pinned view actually moved to the week we asked for —
    the header the image draws ("Sale Date Week Ending (mon-sun) 8/16/2026") is
    real DOM, so this reads the same string the screenshot shows. Best-effort by
    design: a read failure must not sink a capture that is otherwise fine, so the
    caller treats "" as 'could not verify' and says so out loud."""
    from automations.b2b_quality.run import _IFRAME
    try:
        return page.frame_locator(_IFRAME).locator("body").inner_text(
            timeout=30_000) or ""
    except Exception as e:  # noqa: BLE001
        log("   ⚠ could not read the viz text ({})".format(type(e).__name__))
        return ""


def _verify_week(view_key: str, text: str, want, log=print) -> None:
    """Refuse a week-pinned capture whose rendered header names another week.

    An unreadable viz ("" text) is NOT treated as a failure — the image itself
    may well be right, and failing every capture on a flaky inner_text would
    trade a rare wrong post for a daily missing one. It IS logged, so a run that
    never verifies is visible rather than assumed good."""
    if not text:
        log("   ⚠ [{}] week pin UNVERIFIED (viz text unreadable) — posting the "
            "image; check the week in the header".format(view_key))
        return
    wants = list(want) if isinstance(want, (list, tuple)) else [want]
    if len(wants) == 1:
        if any(v in text for v in week_value_variants(wants[0])):
            log("   ✓ [{}] week pin verified — showing week ending {}".format(
                view_key, week_value(wants[0])))
            return
    else:
        # MULTI-WEEK. Tableau collapses a multi-select quick filter's caption to
        # "(Multiple values)" — it stops naming the weeks — so requiring the
        # dates in the header would fail every correct three-week render. Accept
        # that caption, or the dates themselves on a workbook that still prints
        # them. What this can no longer catch is a window of the WRONG several
        # weeks; the selection loop logs each box it ticked, which is where that
        # would show.
        if "multiple value" in text.lower():
            log("   ✓ [{}] multi-week window verified — dropdown reports "
                "(Multiple values) for {}".format(
                    view_key, ", ".join(week_value(w) for w in wants)))
            return
        if all(any(v in text for v in week_value_variants(w)) for w in wants):
            log("   ✓ [{}] multi-week window verified — showing {}".format(
                view_key, ", ".join(week_value(w) for w in wants)))
            return
    # Name the week it DID render, so the log says what happened rather than
    # just that something did.
    import re
    shown = re.findall(r"\b\d{1,2}/\d{1,2}/\d{4}\b", text)
    raise WeekFilterNotApplied(
        "{}: asked for week ending {} but the view rendered {} — the URL week "
        "filter did not apply (Tableau drops an unmatched field caption in "
        "silence). Skipping rather than posting a report of an unknown week."
        .format(view_key, ", ".join(week_value(w) for w in wants),
                ", ".join(sorted(set(shown))[:4]) or "no dated header"))


# The viz's own furniture. inner_text on the iframe body starts with the Tableau
# toolbar and the workbook's sheet-tab strip, so an EMPTY board still reads back
# a dozen "lines" — which would tell a row-counting blank check that a report
# with nothing in it is full. Everything here is chrome, never data.
_VIZ_CHROME = {
    "undo", "redo", "revert", "refresh", "pause", "replay animation",
    "replay speed options", "accelerate", "view: original", "save custom view",
    "data guide", "watch", "download", "full screen", "share", "comment",
    "alert", "subscribe", "edit", "loading...", "(all)",
}


def viz_reports_no_data(page, log=print) -> bool:
    """True when TABLEAU ITSELF says the sheet is empty.

    The accessibility label on an empty text table ends with "No data to
    visualize with current filters." — which is the ground truth we spent a day
    inferring from pixels and row counts on 2026-08-17. Read it directly: it is
    unambiguous, it costs nothing, and it can't be fooled by the toolbar the way
    counting text lines can.

    Best-effort: an unreadable frame returns False so a flaky read never drops a
    section that was fine."""
    from automations.b2b_quality.run import _IFRAME
    try:
        return page.frame_locator(_IFRAME).locator(
            '[aria-label*="No data to visualize"]').count() > 0
    except Exception:  # noqa: BLE001
        return False


def read_table_rows(page, limit: int = 20, log=print) -> list:
    """The TABLE's own text lines — the section's actual rows.

    Reading the iframe body was never going to work for this: inner_text leads
    with the Tableau toolbar, then the workbook's sheet-tab strip (B2B 1-PAGERV3,
    ORDER LOG, …), so the first screenful of "rows" is furniture from two
    different chrome layers and the data is somewhere below it. The text table
    carries its own accessibility label, so address that element instead and the
    text that comes back is the table and nothing else.

    Best-effort: [] on any read failure, which callers treat as "unknown", never
    as "empty"."""
    from automations.b2b_quality.run import _IFRAME
    try:
        loc = page.frame_locator(_IFRAME).locator(
            '[aria-label*="Text Table chart"]')
        if not loc.count():
            return []
        txt = loc.first.inner_text(timeout=30_000) or ""
    except Exception as e:  # noqa: BLE001
        log("   ⚠ could not read the table text ({})".format(type(e).__name__))
        return []
    out = []
    for ln in txt.splitlines():
        s = " ".join(ln.split())
        if not s or s.lower() in _VIZ_CHROME:
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _row_summary(text: str, owner: str = "", limit: int = 12) -> list:
    """The viz's non-chrome text lines — what the section actually SHOWS. Used
    only for logging, so a human reading the run log can tell an empty week from
    a full one without opening the PNG.

    The header chrome (captions, the owner the view is sliced to, the week, the
    server-update stamp) is dropped: on a BLANK render those lines are ALL that
    is left, and counting them as content would report an empty week as two
    rows of data."""
    import re
    skip = ("sale date week ending", "owner name", "last server update",
            "data source sales date range", "out of bounds", "view:")
    own = " ".join((owner or "").split()).lower()
    out = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s or any(s.lower().startswith(k) for k in skip):
            continue
        if own and " ".join(s.split()).lower() == own:
            continue                       # the slice value, not a row
        if " ".join(s.split()).lower() in _VIZ_CHROME:
            continue                       # toolbar button, not a row
        if re.fullmatch(r"[\d/\-. ]+", s):
            continue                       # a bare date/number echo of a filter
        out.append(s)
        if len(out) >= limit:
            break
    return out


def image_is_blank(png: Path, max_extent: float = 0.15) -> bool:
    """True when the PNG is a HEADER AND NOTHING ELSE.

    Measured by VERTICAL EXTENT — how far down the export the last row of
    content reaches — not by how much ink there is. A blank Tableau board is not
    an empty file: it still draws the title, the filter captions and the
    'Data Source Sales Date Range' footer across the top, so an ink-quantity
    test can't tell it from a small table. Where the content STOPS separates
    them cleanly (measured on the 2026-08-17 shapes):

        header only          last content at  11% of the height
        6-row Out of Bounds  last content at  80%
        25-row churn table   last content at  97%

    Conservative on purpose. 15% is well below any real table, because wrongly
    calling a good board blank would DROP a section that was fine — the more
    expensive mistake of the two. Where a caller has the rendered DOM text (the
    week-pinned views do), that is the authoritative emptiness signal and this is
    only the backstop.

    Best-effort: any doubt returns False."""
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        im = Image.open(png).convert("RGB")
        W, H = im.size
        if W < 20 or H < 20:
            return True
        px = im.load()
        # Background = the corner colour (Tableau exports on white/near-white).
        bg = px[2, 2]

        def differs(p):
            return (abs(p[0] - bg[0]) + abs(p[1] - bg[1])
                    + abs(p[2] - bg[2])) > 40

        last = 0
        for y in range(0, H, 2):
            run = sum(1 for x in range(0, W, 4) if differs(px[x, y]))
            if run > max(3, W // 200):
                last = y
        if not last:
            return True                      # nothing on the page at all
        return (last / float(H)) < max_extent
    except Exception:  # noqa: BLE001 — a guard must never lose the image
        return False


def tableau_image(o: B2BOffice, view_key: str, out_dir: Path, log=print,
                  today: dt.date = None) -> Path:
    """Capture one Tableau view for this office (owner-sliced, or a per-office
    override view captured as-is). LUCY 2 — Carlos's login carries the views.

    Own Chrome per view (NOT a shared batch session): the ORDERLOG pull + other
    captures each run cdp_pull._kill_ours()/_launch() and their own
    sync_playwright, which killed a shared page and can't nest two playwrights in
    one thread (proven 2026-07-22). Sharing one Chrome needs every Chrome user in
    the batch to accept a passed page — a bigger refactor, deferred.

    Each view is captured under the shared CDP-9246 lock, so "own Chrome per
    view" never means "own Chrome AT THE SAME TIME as somebody else's"."""
    import time

    from patchright.sync_api import sync_playwright

    from automations.shared import tableau_patchright as tp
    from automations.tableau_screenshots.capture import capture_page
    from automations.vantura_churn import cdp_pull
    from automations.b2b_quality.run import apply_sort, _IFRAME

    meta = VIEW_META.get(view_key, {})
    url = _sliced_url(o, view_key, today)
    out = out_dir / "{}.png".format(view_key)
    spec = {"id": view_key, "title": view_key, "url": url}
    # Filled by after_load on the attempt that produced the saved image, so the
    # week check below reads the SAME render the PNG came from.
    probe = {"text": "", "nodata": False, "rows": []}

    def after_load(page):
        # owner_dropdown views (churn, 2026-09-05): the office slice happens
        # HERE, by clicking the Owner & Office dropdown — URL slicing blanks
        # this workbook (see drive_owner). Only when this office actually
        # needs slicing: a personal baked view (override NOT in
        # slice_overrides — Carlos, Atef) is already the office's board.
        if meta.get("owner_dropdown") and (
                not o.is_override(view_key) or view_key in o.slice_overrides):
            if not drive_owner(page, o.owner, log=log):
                log("   [owner] slice NOT applied — leaving the render to the "
                    "blank/emptiness guards rather than posting the whole org")
                raise RuntimeError(
                    "{}: owner dropdown slice failed for {!r}".format(
                        view_key, o.owner))
        # Week-pinned views: drive the dashboard's week dropdown, THEN read what
        # it drew. The URL carries the pin too (harmless, and it is the right
        # thing to send if the field is ever renamed to match its caption), but
        # the dropdown is what actually moves this view.
        # Tableau's OWN emptiness verdict, for every view — the blank guard's
        # primary signal (see viz_reports_no_data).
        probe["nodata"] = viz_reports_no_data(page, log=log)
        probe["rows"] = read_table_rows(page, log=log)
        if meta.get("week_filter"):
            # One date, or the rolling N-week window this view asked for.
            want = recent_week_endings(today, meta.get("week_count", 1))
            probe["text"] = _read_viz_text(page, log=log)
            # The URL pin is the fast path and now names the field Tableau
            # actually knows. Only if it didn't land do we fall back to driving
            # the dashboard's dropdown — which costs a couple of minutes and is
            # the brittle path, so it stays a backstop, not the plan.
            #
            # A MULTI-WEEK window rides the URL too since 2026-12-14 (values
            # joined by commas), and the week box reading "(Multiple values)"
            # is what says it landed. The dropdown is the backstop for both.
            multi = len(want) > 1
            if multi:
                landed = multi_week_landed(page)
                if landed:
                    log("   weeks set from the URL: {}".format(
                        ", ".join(week_value(w) for w in want)))
            else:
                landed = (probe["text"]
                          and any(v in probe["text"]
                                  for v in week_value_variants(want[0])))
            if not landed and (probe["text"] or multi):
                log("   {} — driving the dropdown".format(
                    "multi-week window ({})".format(
                        ", ".join(week_value(w) for w in want))
                    if multi else "week pin didn't land from the URL"))
                if _select_week(page, want, log=log):
                    probe["text"] = _read_viz_text(page, log=log)
        # Activation carries no saved sort; click its measure sort glyph high->low
        # before the shot. Churn's saved view sorts itself. Offices whose saved
        # view is ALREADY sorted (o.baked_sort_views, e.g. Atef's AtefEXP) must
        # NOT be clicked — a click toggles the baked sort back off.
        hdr = meta.get("sort_header")
        if not hdr or view_key in o.baked_sort_views:
            return
        # Wait for the rep table's sort column to RENDER before clicking — on a
        # cold load after_load fires before the viz hydrates, so the click misses
        # the header and the table shoots in default (alphabetical) order.
        try:
            page.frame_locator(_IFRAME).locator(
                'div.tab-vizHeader >> text="{}"'.format(hdr)).first.wait_for(
                state="visible", timeout=45_000)
            page.wait_for_timeout(1_500)   # let it settle before the click
        except Exception:  # noqa: BLE001 — apply_sort is still best-effort below
            pass
        apply_sort(page, hdr, clicks=meta.get("sort_clicks", 1), verbose=True)

    # SERIALISE on the shared CDP-9246 lock — the same one activation_board_image
    # below and EVERY att_order_log / vantura_churn entry point already take.
    # Without it the _kill_ours() on the next line is a bare
    # `pkill -f vantura_cdp_profile`: it murders another report's Chrome mid-pull,
    # and that report's own _kill_ours() murders ours right back. Both sides then
    # die with patchright TargetClosedError, which reads like a broken Tableau
    # view but is only two jobs fighting over one Chrome.
    #
    # This was the LAST unlocked user of port 9246, and it was the aggressor on
    # both sides of 2026-08-14: it dropped `carlos: order_tiered_bonus` from the
    # 4am thread (04:57-05:06) and it killed the 07:00 vantura-churn ORDERLOG
    # pull when the 07:45 backstop pass fired. tableau_image feeds 6 of the 11
    # sections (sales_metrics, the 3 churns, order_tiered_bonus, out_of_bounds),
    # so the exposure was most of the thread, not one card.
    with cdp_pull._cdp_lock(label="b2b {} {}".format(o.key, view_key), log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        try:
            with sync_playwright() as p:
                browser = None
                for attempt in range(10):
                    time.sleep(5)
                    try:
                        browser = p.chromium.connect_over_cdp(
                            "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                        break
                    except Exception:  # noqa: BLE001 — retry a not-yet-up port
                        if attempt == 9:
                            raise
                        log("  [cdp] port not up yet (try {}/10)".format(
                            attempt + 1))
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                capture_page(page, spec, out_dir, after_load=after_load,
                             verbose=False)
            _want_crop = (meta.get("data_cols")
                          or (view_key == "churn_wireless" and o.churn_crop))
            if _want_crop and not _os.environ.get("B2B_SKIP_CROP"):
                _crop_to_last_colored_row(
                    out, leading=(meta.get("crop_mode") == "leading"),
                    verbose=True)
            if view_key == "churn_wireless":
                _collapse_blank_bands(out, verbose=True)
            verified_week, dom_rows = False, None
            if meta.get("week_filter"):
                # Raises WeekFilterNotApplied -> the runner skips + flags the
                # section, so a blank of an unknown week never reaches Slack.
                _week_window = recent_week_endings(
                    today, meta.get("week_count", 1))
                _week_label = ", ".join(week_value(w) for w in _week_window)
                _verify_week(view_key, probe["text"], _week_window, log=log)
                verified_week = True
                rows = probe["rows"] or _row_summary(probe["text"],
                                                     owner=o.owner)
                if probe["text"]:
                    dom_rows = len(rows)     # authoritative emptiness signal
                if rows:
                    log("   [{}] shows {} line(s): {}".format(
                        view_key, len(rows), " | ".join(rows[:6])))
                elif probe["text"]:
                    log("   [{}] EMPTY for week(s) ending {} — no rows in the "
                        "verified window (a clean week, not a failed "
                        "pull)".format(view_key, _week_label))
            # BLANK GUARD — every Tableau section, not just the week-pinned one.
            # An empty render is now heard about (write_manifest -> the 🚨 in
            # #claudecorrections-and-requests) instead of posting as a
            # confident-looking screenshot of nothing.
            # Blank if Tableau says so, if the rendered rows are gone, or if
            # the exported image is a header and nothing else. Any one of the
            # three is enough — the cost of missing a blank (a confidential
            # report of nothing, posted) is worse than the cost of a false one
            # (a section skipped and flagged, which someone then re-runs).
            blank = (probe["nodata"] or image_is_blank(out)
                     or (dom_rows == 0 if dom_rows is not None else False))
            if blank:
                if verified_week:
                    # We KNOW which week this is and it is genuinely empty. Post
                    # it — that is Carlos's ask — but still say so out loud.
                    log("   ⚠ [{}] renders BLANK for the verified week(s) "
                        "ending {} — posting (genuinely empty), flagged".format(
                            view_key, _week_label))
                else:
                    raise BlankRender(
                        "{}: rendered BLANK (no content in the exported image) "
                        "— not posting an empty report. Check the view's own "
                        "filters; on a Monday the usual cause is a week that "
                        "hasn't started selling yet.".format(view_key))
            return out
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()


# --- week-pin probe ---------------------------------------------------------
# The pin did NOT take on the first live run (2026-08-17): the view still drew
# week ending 8/23 with the filter in the URL. Guessing one candidate per run
# costs ~6 minutes of queue each time, so this tries every candidate in ONE
# Chrome session and prints which one moves the week — the same reasoning
# rep_sales_fill.probe_filters was written on.
def _week_variants(o: B2BOffice, view_key: str, today: dt.date = None) -> list:
    from urllib.parse import quote
    from automations.b2b_metrics.offices import WEEK_FIELD
    meta = VIEW_META.get(view_key, {})
    base = o.view_url(view_key).split("?")[0]
    owner = "{}={}".format(
        quote(meta.get("filter_field", OWNER_FIELD)),
        quote(_tableau_filter_value(o.slice_value(
            meta.get("filter_field", OWNER_FIELD))), safe="\\"))
    we = report_week_ending(today)
    mdy = quote(week_value(we), safe="")
    iso = quote(we.isoformat(), safe="")
    wf = quote(WEEK_FIELD)
    wf_short = quote("Sale Date Week Ending")
    # The names the live filter DOM actually reports (probe-filters, 2026-08-17):
    #   owner -> 'Account.OwnerName'
    #   week  -> 'Sale Date Week Ending (copy)_1603000001376837642'
    # The bare '(copy)' and the printed '(mon-sun)' caption are both already
    # proven inert, so what is left to test is the SUFFIXED field name, and
    # whether this workbook wants field NAMES rather than captions at all (which
    # is what the owner filter answers).
    wf_full = quote("Sale Date Week Ending (copy)_1603000001376837642")
    owner_field_name = "{}={}".format(
        quote("Account.OwnerName"),
        quote(_tableau_filter_value(o.slice_value(OWNER_FIELD)), safe="\\"))
    return [
        ("control (owner only)", "{}?{}".format(base, owner)),
        ("suffixed field name", "{}?{}&{}={}".format(base, owner, wf_full, mdy)),
        ("suffixed + :revert=all", "{}?:revert=all&{}&{}={}".format(
            base, owner, wf_full, mdy)),
        ("suffixed, no owner", "{}?{}={}".format(base, wf_full, mdy)),
        ("field-name owner + suffixed week", "{}?{}&{}={}".format(
            base, owner_field_name, wf_full, mdy)),
        ("mdy bare (copy)", "{}?{}&{}={}".format(base, owner, wf, mdy)),
        ("iso suffixed", "{}?{}&{}={}".format(base, owner, wf_full, iso)),
    ]


def _dump_filters(page, url: str, log=print) -> None:
    """Map each quick filter on the dashboard to the checkbox list it owns.

    WHY (2026-08-17): toggling a frame-wide [role='checkbox'] date list flips
    aria-checked and changes nothing on screen, while the dropdown reading
    '8/23/2026' never moves. The dashboard has FOUR filters and two of them read
    '(All)' — so the 117-item list whose ids say 'Sale Date Week Ending (copy)'
    is very likely one of those (All) ones, and the week dropdown is a DIFFERENT
    field whose list we have never touched. This prints, per dropdown, the ids
    its options carry — which names the field to filter on and the list to
    drive. Tagged FLT| for logtail.
    """
    from automations.b2b_quality.run import _IFRAME
    page.goto("about:blank", wait_until="domcontentloaded", timeout=60_000)
    page.goto(url, wait_until="domcontentloaded", timeout=120_000)
    page.wait_for_timeout(35_000)
    fr = page.frame_locator(_IFRAME)
    boxes = fr.locator(".tabComboBox")
    n = min(boxes.count(), 8)
    log("FLT| {} combo box(es)".format(boxes.count()))
    for i in range(n):
        try:
            val = " ".join((boxes.nth(i).inner_text(timeout=8_000) or "").split())
        except Exception:  # noqa: BLE001
            val = "?"
        log("FLT| --- box[{}] reads {!r} ---".format(i, val))
        try:
            boxes.nth(i).click(timeout=15_000)
            page.wait_for_timeout(4_000)
        except Exception as e:  # noqa: BLE001
            log("FLT|   could not open ({})".format(type(e).__name__))
            continue
        try:
            cbs = fr.locator("[role='checkbox']")
            m = min(cbs.count(), 300)
        except Exception:  # noqa: BLE001
            continue
        groups = {}
        for j in range(m):
            try:
                cid = cbs.nth(j).get_attribute("id") or ""
                txt = " ".join((cbs.nth(j).inner_text(timeout=2_500)
                                or "").split()).lstrip("✓")
                chk = cbs.nth(j).get_attribute("aria-checked")
            except Exception:  # noqa: BLE001
                continue
            # The field name is the middle ':'-segment of the id.
            key = next((b for b in cid.split(":")
                        if b and not b.startswith("FI_")), cid[:40])
            g = groups.setdefault(key, {"n": 0, "checked": 0, "first": []})
            g["n"] += 1
            if chk == "true":
                g["checked"] += 1
            if len(g["first"]) < 4 and txt:
                g["first"].append(txt)
        for key, g in groups.items():
            log("FLT|   field={!r} items={} checked={} first={}".format(
                key[:70], g["n"], g["checked"], g["first"]))
        try:
            page.keyboard.press("Escape")
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1_500)


def _dump_view(page, url: str, log=print) -> None:
    """Print the loaded view's text + every labelled control, so the week
    control can be DRIVEN when it can't be URL-filtered.

    Every line is prefixed with a grep tag (TXT| LBL| SEL|) because the remote
    queue only shows a log's tail — the laptop pulls these back by tag with
    `lucy logtail <log> TXT|`."""
    from automations.b2b_quality.run import _IFRAME
    page.goto("about:blank", wait_until="domcontentloaded", timeout=60_000)
    page.goto(url, wait_until="domcontentloaded", timeout=120_000)
    page.wait_for_timeout(35_000)
    fr = page.frame_locator(_IFRAME)
    try:
        txt = fr.locator("body").inner_text(timeout=45_000) or ""
    except Exception as e:  # noqa: BLE001
        txt = ""
        log("TXT| read failed {}".format(type(e).__name__))
    for ln in txt.splitlines()[:120]:
        s = ln.strip()
        if s:
            log("TXT| " + s[:160])
    # Labelled controls — the quick filters live here when they exist.
    for scope_name, scope in (("viz", fr), ("page", page)):
        try:
            els = scope.locator("[aria-label]")
            n = min(els.count(), 250)
        except Exception as e:  # noqa: BLE001
            log("LBL| [{}] scope failed {}".format(scope_name, type(e).__name__))
            continue
        seen = set()
        for i in range(n):
            try:
                lab = els.nth(i).get_attribute("aria-label") or ""
            except Exception:  # noqa: BLE001
                continue
            if lab and lab not in seen:
                seen.add(lab)
                log("LBL| [{}] {}".format(scope_name, lab[:150]))
    # Tableau's own filter/parameter widget classes, plus anything carrying the
    # week text — one of these is the control to drive.
    for sel in (".tabComboBoxNameContainer", ".tabComboBox", ".QuickFilterBox",
                "[data-tb-test-id]", "[role='button']", "[role='combobox']"):
        try:
            loc = fr.locator(sel)
            n = loc.count()
            log("SEL| {} -> {}".format(sel, n))
            for i in range(min(n, 40)):
                try:
                    t = (loc.nth(i).inner_text(timeout=5_000) or "").strip()
                    tid = loc.nth(i).get_attribute("data-tb-test-id") or ""
                except Exception:  # noqa: BLE001
                    continue
                if t or tid:
                    log("SEL|   [{}] {!r} tid={!r}".format(
                        i, t.replace("\n", " ")[:70], tid[:50]))
        except Exception as e:  # noqa: BLE001
            log("SEL| {} failed {}".format(sel, type(e).__name__))


def _csv_view_url(view_key: str, owner: str, we: dt.date = None,
                  refresh: bool = True) -> str:
    """The DIRECT .csv endpoint for a view, owner-sliced and optionally
    week-pinned.

    This is the path att_order_log._csv_url already uses for ORDERLOG, and it is
    a different animal from the `#/site/…` viewer URL: it renders server-side
    from the query string, so it can't inherit the signed-in user's remembered
    view state — which is exactly what makes it the honest test of whether a
    filter applies at all."""
    from urllib.parse import quote
    from automations.b2b_metrics.offices import WEEK_FIELD
    base = ("https://us-east-1.online.tableau.com/t/sci/views/"
            "ATTTRACKER-B2B/{}.csv").format(view_key_to_view(view_key))
    parts = []
    if refresh:
        parts.append(":refresh=yes")
    if owner:
        parts.append("{}={}".format(quote(OWNER_FIELD),
                                    quote(_tableau_filter_value(owner), safe="\\")))
    if we is not None:
        parts.append("{}={}".format(quote(WEEK_FIELD),
                                    quote(week_value(we), safe="")))
    return base + ("?" + "&".join(parts) if parts else "")


def view_key_to_view(view_key: str) -> str:
    """The Tableau view NAME behind a registry key (the last path segment of the
    team URL, minus any saved-view GUID)."""
    from automations.b2b_metrics.offices import TEAM
    return TEAM[view_key].split("?")[0].rstrip("/").split("/")[-1]


def probe_urls(urls, needle: str = "", log=print) -> int:
    """DIAGNOSTIC, read-only: fetch each direct Tableau .csv URL and log its
    header, row count and the rows containing `needle` (case-insensitive) —
    to see which owner/team values a view really holds (2026-10-14: Carlos's
    Owner Name slice went blank once Tableau dropped "Carlos's Team")."""
    import time

    from patchright.sync_api import sync_playwright

    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull

    with cdp_pull._cdp_lock(label="b2b probe-urls", log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        time.sleep(20)
        try:
            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(
                    "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                for url in urls:
                    log("URL| {}".format(url))
                    try:
                        r = page.context.request.get(url, timeout=300_000)
                        body = (r.body() or b"").decode("utf-8-sig",
                                                        errors="replace")
                    except Exception as e:  # noqa: BLE001
                        log("URL| ERROR {}".format(type(e).__name__))
                        continue
                    lines = [l for l in body.splitlines() if l.strip()]
                    hits = [l for l in lines[1:]
                            if needle and needle.lower() in l.lower()]
                    log("URL| status={} rows={} hits={}".format(
                        r.status, max(0, len(lines) - 1), len(hits)))
                    if lines:
                        log("URL|   HDR " + lines[0][:200])
                    for l in hits[:8]:
                        log("URL|   HIT " + l[:200])
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()
    return 0


def probe_csv(o: B2BOffice, view_key: str = "out_of_bounds",
              today: dt.date = None, log=print) -> int:
    """Fetch the view's .csv for the target week, the week the viewer insists on,
    and no week at all — then diff them.

    THE CHEAP REGRESSION TEST this codebase already trusts (rep_sales_fill): ask
    for two far-apart periods and compare. Identical output means the filter is
    inert; different output means it applies and we can build the section from
    the data instead of fighting the viewer's remembered week."""
    import time

    from patchright.sync_api import sync_playwright

    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull

    want = report_week_ending(today)
    cases = [("no week", None), ("want {}".format(week_value(want)), want),
             ("next {}".format(week_value(want + dt.timedelta(days=7))),
              want + dt.timedelta(days=7)),
             ("prior {}".format(week_value(want - dt.timedelta(days=7))),
              want - dt.timedelta(days=7))]
    with cdp_pull._cdp_lock(label="b2b probe-csv {}".format(o.key), log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        time.sleep(20)
        try:
            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(
                    "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                summary = []
                for label, we in cases:
                    url = _csv_view_url(view_key, o.owner, we)
                    log("CSV| --- {} ---".format(label))
                    log("CSV| {}".format(url))
                    try:
                        r = page.context.request.get(url, timeout=300_000)
                        body = (r.body() or b"").decode("utf-8-sig",
                                                        errors="replace")
                        status = r.status
                    except Exception as e:  # noqa: BLE001
                        log("CSV| ERROR {}".format(type(e).__name__))
                        summary.append("{}=error".format(label))
                        continue
                    lines = [l for l in body.splitlines() if l.strip()]
                    log("CSV| status={} bytes={} lines={}".format(
                        status, len(body), len(lines)))
                    for l in lines[:12]:
                        log("CSV|   " + l[:200])
                    summary.append("{}={} row(s)".format(
                        label, max(0, len(lines) - 1)))
                log("PROBECSV " + " | ".join(summary))
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()
    return 0


def probe_week(o: B2BOffice, view_key: str = "out_of_bounds",
               today: dt.date = None, dump: bool = False, log=print) -> int:
    """Load `view_key` once per URL variant and report the week each one draws.

    Prints a one-line verdict LAST — the remote-control queue keeps only the
    tail of a log in its result cell, so a long listing is invisible from the
    laptop."""
    import re
    import time

    from patchright.sync_api import sync_playwright

    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull
    from automations.b2b_quality.run import _IFRAME

    want = report_week_ending(today)
    variants = _week_variants(o, view_key, today)
    results = []
    with cdp_pull._cdp_lock(label="b2b probe-week {}".format(o.key), log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        try:
            with sync_playwright() as p:
                browser = None
                for attempt in range(10):
                    time.sleep(5)
                    try:
                        browser = p.chromium.connect_over_cdp(
                            "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                        break
                    except Exception:  # noqa: BLE001
                        if attempt == 9:
                            raise
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                if dump == "filters":
                    _dump_filters(page, variants[0][1], log=log)
                    variants = []
                elif dump:
                    _dump_view(page, variants[0][1], log=log)
                    variants = []
                for label, url in variants:
                    try:
                        # about:blank between variants: these are hash URLs, so
                        # the SPA can treat a query-only change as no navigation
                        # at all and quietly re-show the previous render.
                        page.goto("about:blank", wait_until="domcontentloaded",
                                  timeout=60_000)
                        page.goto(url, wait_until="domcontentloaded",
                                  timeout=120_000)
                        page.wait_for_timeout(30_000)
                        txt = page.frame_locator(_IFRAME).locator(
                            "body").inner_text(timeout=45_000) or ""
                    except Exception as e:  # noqa: BLE001
                        log("  [{}] ERROR {}".format(label, type(e).__name__))
                        results.append((label, "error"))
                        continue
                    dates = sorted(set(re.findall(
                        r"\b\d{1,2}/\d{1,2}/\d{4}\b", txt)))
                    hit = any(v in txt for v in week_value_variants(want))
                    rows = _row_summary(txt, owner=o.owner, limit=4)
                    log("  [{}] week(s) drawn: {}  -> {}  rows={}".format(
                        label, ", ".join(dates[:4]) or "none",
                        "MATCH" if hit else "no", rows))
                    results.append((label, "MATCH" if hit else
                                    (dates[0] if dates else "blank")))
                # The real captions, so a wrong guess is named rather than
                # guessed again next run.
                try:
                    fr = page.frame_locator(_IFRAME)
                    els = fr.locator("[aria-label]")
                    labs = []
                    for i in range(min(els.count(), 200)):
                        lab = els.nth(i).get_attribute("aria-label") or ""
                        if "week" in lab.lower() and lab not in labs:
                            labs.append(lab[:90])
                    log("  captions with 'week': {}".format(
                        " | ".join(labs) or "none found"))
                except Exception as e:  # noqa: BLE001
                    log("  caption read failed ({})".format(type(e).__name__))
        finally:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            cdp_pull._kill_ours()
    log("PROBE want={} -> {}".format(
        week_value(want),
        " | ".join("{}={}".format(a, b) for a, b in results)))
    return 0


# Fiber CRU Activation Rate (Eveliz 2026-10-06: "also fiber CRU activation
# rate please"). The SAME recreated board, pulled with two plain-value URL
# filters on ACTIVATIONRATES — proven on Lucy 2 the same day: her rows came
# back narrowed to fiber CRU (31-60: 36/56) vs 81% unfiltered. Plain-value
# filters slice fine here; only "Owner & Office" ever needed the dropdown.
FIBER_CRU_FILTERS = "Product%20Type%20(Broken%20Out)=NEW%20INTERNET&CRU%2FIRU=CRU"


def fiber_cru_activation_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    return activation_board_image(
        o, out_dir, log=log, filters=FIBER_CRU_FILTERS,
        name="fiber_cru_activation", title="FIBER CRU ACTIVATION RATES",
        chips={"CRU/IRU": "CRU", "Product Type (..": "NEW INTERNET"})


def activation_board_image(o: B2BOffice, out_dir: Path, log=print,
                           filters: str = "", name: str = "activation_rate",
                           title: str = "", chips: dict = None) -> Path:
    """#2 Activation Rate — RECREATED full-height board (every rep), not Tableau's
    scroll-clipped Download→Image.

    Tableau renders the 'Activation Rates Owner (+/-) Rep' table in a fixed-height
    scroll zone, so the image export cuts it at the fold (Carlos: 45 reps, ~21
    shown). The zone can't be resized in the published view, so we DOWNLOAD the
    'Activation Office' crosstab (the same per-rep source vantura_churn pulls) and
    rebuild the board ourselves — every row, with Tableau's own Activation Color
    per cell so the green/yellow/red matches exactly.

    Office-parameterised: each office's per-office ACTIVATIONRATES view + owner
    prefix come from vantura_churn's _activation_cfg (carlos/atef/jamis…). An
    office with no cfg, or any pull/parse failure, FALLS BACK to the old
    Download→Image so the section still posts — logged loudly, since the fallback
    can be clipped."""
    out = out_dir / "{}.png".format(name)
    try:
        import datetime as _dt
        import csv as _csv
        from automations.vantura_churn import cdp_pull as _cdp, compute as _compute
        from automations.vantura_churn import activation_rates as _ar
        from automations.vantura_churn.run import _activation_cfg
        from automations.b2b_metrics import activation_board as _ab

        cfg = _activation_cfg().get(o.key)
        if not cfg:
            raise RuntimeError("no activation cfg for office {!r}".format(o.key))
        view_url, _cv, owner_prefix = cfg
        csv_url = _ar.CSV_URL
        if filters:
            view_url = view_url.split("?")[0] + "?" + filters
            csv_url = csv_url + ("&" if "?" in csv_url else "?") + filters
        sfx = "" if name == "activation_rate" else "_" + name
        grid_path = out_dir / "activation_office_{}{}.csv".format(o.key, sfx)
        totals_path = out_dir / "activation_totals_{}{}.csv".format(o.key, sfx)
        with _cdp._cdp_lock(label="b2b activation board {}".format(o.key), log=log):
            _cdp.download_views([(view_url, _ar.REP_SHEET, grid_path)],
                                today=_dt.date.today(), verbose=False, log=log,
                                csv_fetches=[(csv_url, totals_path)])
        board = _ab.parse_grid(_compute._load_grid(grid_path), owner_prefix)
        if title:
            board.title = title
        board.chips = dict(chips or {})
        with open(totals_path, encoding="utf-8-sig", errors="replace") as fh:
            totals = list(_csv.reader(fh))
        _ab.apply_office_colors(board, totals, owner_prefix)
        _ab.set_national(board, _ab.compute_national(totals))
        _ab.render_png(board, out)
        log("   ✓ activation board [{}]: {} reps (recreated, all rows)".format(
            o.key, len(board.reps)))
        return out
    except Exception as e:  # noqa: BLE001 — must still post SOMETHING
        if filters:
            # No Tableau-image fallback for a filtered board: the fallback
            # would be the UNFILTERED activation view under a fiber title.
            raise
        log("   ⚠ activation board [{}] failed ({}: {}) — falling back to "
            "Download→Image (MAY BE CLIPPED)".format(
                o.key, type(e).__name__, str(e).splitlines()[0][:120]))
        return tableau_image(o, "activation_rate", out_dir, log=log)


# ---------------------------------------------------------------------------
# Churn board from ONE shared pull (Megan 2026-10-06). Offices listed here get
# their Churn Rates section rebuilt from a saved CHURNRATES view instead of the
# Owner & Office dropdown click — see churn_board's docstring. Offices that
# share a view share one pull (eveliz/jamis/sabrina all ride Raf's 'lucyexp').
# Adding an office = tick its owner in lucyexp and re-save, OR save its own
# view and point its key at it here.
# ---------------------------------------------------------------------------
_CHURN_VIEWS = "https://us-east-1.online.tableau.com/#/site/sci/views/ATTTRACKER-B2B/CHURNRATES/"
# Saved wireless-only; the product filter brings AIR + NEW INTERNET back
# (plain-value URL filters work on this workbook — proven 2026-10-06).
_CHURN_PRODUCTS = "?Product%20Type%20(Broken%20Out)=AIR,AIR/AWB,WIRELESS,NEW%20INTERNET"
CHURN_BOARD_URL = (_CHURN_VIEWS + "7df57dae-9db2-4997-b2b8-25d746d3ec0c/lucyexp"
                   + _CHURN_PRODUCTS)
# office key -> (cache name, view url)
CHURN_BOARD_VIEWS = {
    "eveliz": ("lucyexp", CHURN_BOARD_URL),
    "jamis": ("lucyexp", CHURN_BOARD_URL),
    "sabrina": ("lucyexp", CHURN_BOARD_URL),
    # Luke (2026-10-07): his own 'lukeexp' (Megan) rather than a lucyexp tick.
    # Verified on Lucy 2 the same day: ICD Churn = LUKE BALDWIN only, 65 reps.
    "luke": ("lukeexp", _CHURN_VIEWS + "06ce4261-fc91-4bb8-b738-ebbd8c5cc40c/"
             "lukeexp" + _CHURN_PRODUCTS),
    # Darius (2026-12-24): his own 'DariusEXP', saved off lukeexp. The Owner &
    # Office dropdown could not be set to him in the 12/23 dry run.
    "darius": ("dariusexp", _CHURN_VIEWS + "06643ca5-4227-49de-b1ae-ba8c5a4a17f8/"
               "DariusEXP" + _CHURN_PRODUCTS),
}
CHURN_BOARD_OFFICES = set(CHURN_BOARD_VIEWS)
CHURN_REP_SHEET = "ICD Churn"
CHURN_NAT_SHEET = "Churn National Average"


def _churn_board_files(key: str, log=print):
    """Today's two crosstabs for this office's view, pulled ONCE per view and
    shared by every office on it (the first office to need them downloads; the
    rest read the cached files)."""
    import datetime as _dt
    from automations.vantura_churn import cdp_pull as _cdp
    name, url = CHURN_BOARD_VIEWS[key]
    # lucyexp keeps its original file names so a same-day cache still hits.
    tag = "" if name == "lucyexp" else name + "_"
    shared = REPO_ROOT / "output" / "b2b_metrics" / "_shared"
    shared.mkdir(parents=True, exist_ok=True)
    day = _dt.date.today().isoformat()
    rep_path = shared / "churn_icd_{}{}.csv".format(tag, day)
    nat_path = shared / "churn_national_{}{}.csv".format(tag, day)
    if not (rep_path.exists() and nat_path.exists()):
        with _cdp._cdp_lock(label="b2b churn board pull", log=log):
            _cdp.download_views(
                [(url, CHURN_REP_SHEET, rep_path),
                 (url, CHURN_NAT_SHEET, nat_path)],
                today=_dt.date.today(), verbose=False, log=log)
    else:
        log("   [churn board] reusing today's shared pull ({})".format(name))
    return rep_path, nat_path


def churn_board_image(o: B2BOffice, out_dir: Path, log=print) -> Path:
    """Churn Rates for a CHURN_BOARD_OFFICES office — its reps only, rebuilt
    from the shared pull. No Tableau-screenshot fallback: that path is the
    dropdown click this replaces, so a failure raises and the section is
    flagged as missing rather than posting another office's board."""
    from automations.vantura_churn import compute as _compute
    from automations.b2b_metrics import churn_board as _cb
    rep_path, nat_path = _churn_board_files(o.key, log=log)
    if not o.owner_office:
        raise RuntimeError("{}: churn board needs owner_office (the exact "
                           "'NAME [office]' member) — not guessing".format(o.key))
    grid = _compute._load_grid(rep_path)
    _cb.reconcile(grid)
    board = _cb.parse_office(grid, o.owner_office)
    # The board must hold this owner and nobody else.
    if " ".join(board.owner_office.split()).upper() != " ".join(
            o.owner_office.split()).upper():
        raise RuntimeError("{}: churn board owner {!r} != {!r}".format(
            o.key, board.owner_office, o.owner_office))
    board.national = _cb.parse_national(_compute._load_grid(nat_path))
    out = out_dir / "churn_wireless.png"
    _cb.render_png(board, out)
    log("   ✓ churn board [{}]: {} reps (one shared pull)".format(
        o.key, len(board.reps)))
    return out
