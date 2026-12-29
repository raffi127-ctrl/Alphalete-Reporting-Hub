"""Per-owner knock boards for the Captainship Report emails — BOTH sections:

  * knock_dispo   (Sun+Mon)  — the Weekly Knock Dispositions board per owner,
                               plus a captainship summary board first.
  * daily_knocks  (every day) — YESTERDAY's combined Total Knocks board per
                               owner (the amber board their metrics threads
                               get daily), plus a daily summary board first
                               with Chan Park's teal comparison row.

Raf's Loom 2026-08-23 brought the weekly section: the SAME per-rep Mon–Sat
board the Sunday Metrics threads get (automations/weekly_knock_dispositions/)
— once per OWNER in the captainship. His Slack ask the same evening added the
daily section ("add the daily knocks to everyones captainship emails … and
have Chan's comparison in there") and gated the weekly one to Sun+Mon
(config.SECTION_DAYS — Monday re-shows Sunday's completed week for
one-on-ones). Nothing here re-derives board logic: pull / compute / render are
the wkd + total_knocks + rashad_metrics modules used as libraries; this module
only decides WHO and hands email_build lists of (title, png-or-None).

WHO comes from the captainship roster on the Org Sales Board — the Sheet
roster is truth. The captain's block is found by its "<NAME> CAPTAIN(SHIP)
TEAM" label via org_sales_board.captainship (never a hardcoded row), against
the SAME tab this report's §1 already screenshots
(captainship_drafts.sales_board._values — one cached read per process, so the
roster costs no extra Sheets quota). Board name cells carry field tags
("(Wk 2)" / "(NC)" / "(BO)"); board_read.clean_name strips the known ones, and
the ownerville / PSS side resolves spelling drift through the ICD alias list
(alias_to_canonical) rather than per-report patches.

SESSION ECONOMY (Raf's captains are 6 of the 12 drafts since 2026-08-23):
capture_sections() does ONE roster lookup and opens ONE ownerville session per
captain, and both sections' pulls run inside that session's owner loop — the
weekly pull only even happens on Sun/Mon. Chan Park's comparison data is
pulled AT MOST ONCE per build: when he's an owner of the captain being built
(his own / Raf's captainship) his loop rows are reused, and either way the
rows land in a per-process cache the other captains' summaries read instead
of re-impersonating him.

The WEEKLY pull goes one step further, through shared/knock_week_cache.py: a
completed Mon–Sat week is frozen, so each (office, week) is pulled from
ownerville at most ONCE across every report and every day. That kills the two
duplications that made this build 1h40m+ on 2026-08-24 — the overlap with
Sunday's weekly_knock_dispositions run (order 36.5, same offices, same week),
and Monday's full re-pull of a week Sunday already fetched. The DAILY pull is
deliberately NOT cached: one day, cheap, and it changes intraday.

Per-owner isolation mirrors weekly_knock_dispositions/run.py: Raf is the
MASTER login (the rhidalgo session IS his office; everyone else is an
impersonation entered and exited around their pull), and one owner failing
records errors["<kind>:<owner>"] and yields (owner, None) — the email shows a
pending note under that owner's sub-heading while the rest still ship. One
owner must never kill a section.

Needs a warm ownerville session (the login is Turnstile-gated, so this can't
run cold on a laptop) — runs on Lucy 1, like the Sunday board itself. The
owner-list extraction, cfg-row building and summary aggregation are pure and
offline-testable; capture_sections() only touches a browser once those are
done.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.shared.report_week import week_ending
# The prefix that tells email_build "the source answered, it had nothing" —
# a grey 'no data available' note instead of the yellow capture-failed one.
from automations.captainship_drafts.email_build import NO_DATA_MARK

# Own Chrome profile — the shared .browser_profile is first-come-first-served
# and a Sunday-morning build overlaps other browser reports. Same escape hatch
# weekly_knock_dispositions/run.py and other_office_knocks use; login comes
# from the shared storage_state, so a fresh dir here needs no new seeding.
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / ".browser_profile_captainship_wkd")

# TeleMapper campaign pin for the pulls (sticky-campaign guard): "3" = RES
# AT&T, the default. owner_cfgs no longer hands every owner this literal: since
# NDS joined (2026-09-15) each owner's pin comes from
# knocks_pull.campaign_for_office — the ONE place that decides it, the same
# answer the daily pull and the Sunday weekly_knock_dispositions run already
# use — and this stays only as the fallback when that module can't import.
CAMPAIGN_ID = "3"

# The daily summary board's columns, left→right (Raf's Slack + Megan
# 2026-08-23: "a daily overall and then each ICD broken out below it").
# Display labels only — the data keys stay total_knocks.pull's canonical
# SHEET_COLUMNS names.
#
# "Talk To's per Rep" (Raf, 2026-08-25) sits right after the Total Talk To it
# divides: the ICD rows aggregate different-sized rosters, so the raw total
# says more about headcount than about the day. Per-rep is the comparable
# number — and it is only meaningful HERE, on the summary; the per-owner
# boards below already have one row per rep.
# "Total Apps" (Raf, 2026-08-26) closes the funnel the row already opens —
# leads knocked, knocks, talk-tos, then what came out of them. It is the ICD's
# apps for THAT DAY from the Tableau PRODUCT SALES SUMMARY (every product
# type), the same count and the same source as the weekly board's Total Apps
# and as the per-owner board right below this one, so the two never invite the
# question of which products are in. Blank — never 0 — when the crosstab
# didn't come down: a zero here reads as an ICD that sold nothing.
# "Average App per Rep" (Eve, 2026-08-27) sits right after the Total Apps it
# divides, for the same reason Talk To's per Rep sits after Total Talk To: an
# ICD row aggregates a whole roster, so the raw app count reads as headcount
# unless the comparable per-rep figure is next to it. Same divisor as Talk
# To's per Rep — the reps who WORKED that day, i.e. the rows this board got
# from ownerville — so the two per-rep columns are read against the same
# denominator. Blank (never 0) whenever Total Apps is blank.
# Column names, and the two derived ones added 2026-08-28 (Eve), are the SAME
# strings the per-owner boards under this one use (total_knocks.render) — the
# two land on one email in front of one reader, and a column that means the
# same thing has to be spelled the same way on both.
# The disposition breakdown (Rafael, Slack 2026-09-02: "can we add the same
# columns that the weekly disposition report has? Except for the rep
# dispositions, which would be these" — No answer / Talk To - Not Int /
# Presentation - Not Int / Come Back / Sale / Inaccessible / Do Not Knock).
#
# Read that "except" against his 2026-08-30 call, which is why the weekly
# board has NO disposition columns left to copy: "on the weekly report, let's
# go ahead and remove every column from 'no answer - Credit check' … it's a
# lot of un-needed data for the weekly. The daily one can still keep it."
# So the exception is a SUBSTITUTION, not an omission — the daily family keeps
# the breakdown, and the seven he listed are exactly the house set
# total_knocks.pull already scrapes (COL_NO_ANSWER … COL_DO_NOT_KNOCK), the
# same seven the per-owner DAILY boards under this summary have drawn since
# 2026-08-22. Nothing new is pulled; the summary simply never aggregated them.
#
# Pinning the set by name also drops the office-only buckets some Disposition
# pages carry ("Already has AT&T", "Bill payer not home", "Credit check") —
# the sprawl that got the breakdown thrown off the weekly in the first place.
# Names are the canonical pull keys, spelled as literals so this module keeps
# importing without the browser stack; test_knocks_partial asserts they still
# match total_knocks.pull, which is what catches drift.
DAILY_SUMMARY_DISPO = [
    "No answer", "Talk To - Not Interested",
    "Presentation – Not Interested", "Come Back", "Sale",
    "Inaccessible", "Do Not Knock",
]
# Display-only shortening — the SAME map the per-owner boards use
# (total_knocks.render.COMBINED_KNOCKS_DISPLAY), because the two boards land
# on ONE email in front of ONE reader and a column that means the same thing
# has to be spelled the same way on both. Data keys stay canonical.
DAILY_SUMMARY_DISPO_DISPLAY = {
    "Talk To - Not Interested": "Talk To - Not Int",
    "Presentation – Not Interested": "Pres - Not Int",
}

_SUMMARY_BASE_HEADERS = [
    "ICD", "Total # of Reps Knocking", "Total Leads Knocked", "Total Knocks",
    # "AVG knocks / HR" (Rafael 2026-09-03, on the mockup he had just approved:
    # "I think this is missing"). The per-owner DAILY boards right below this
    # one have carried it since 2026-08-28 (render.COL_KNOCKS_PER_HR) and only
    # the summary never aggregated it. Same name and same slot as there —
    # between Total Knocks and Avg Doors / Rep, so the row reads knocks → how
    # fast → how many each, and a column that means the same thing is spelled
    # and placed the same way on both boards of the one email.
    "Avg Knocks / Hr",
    # The weekly board's "Avg Doors / Day", in this board's own vocabulary
    # (Rafael 2026-09-02). Same position — right after Total Knocks — and the
    # same rule Raf corrected it to on 2026-08-30: only the QUALIFYING reps'
    # own doors over the qualifying reps. Dividing every rep's doors by the few
    # who cleared the bar is what once printed 4,511 doors per rep for a week,
    # and it made an office look better the fewer reps qualified. Named per REP
    # and not per Day because this board IS one day: "/ Day" here would read as
    # the Total Knocks two cells to its left.
    "Avg Doors / Rep",
    "Total Talk To", "% Talk To's per Knocks",
    "Talk To's per Rep", "Total Apps", "Average App per Rep",
    # "Avg Talk To's per App" (Rafael 2026-09-02) — the weekly board's own
    # column, same formula: TOTAL talk-to's ÷ TOTAL apps, the
    # how-many-conversations-it-took-to-write-one read (his correction
    # 2026-08-22: "should have been Total Too's / Total apps"). It closes the
    # apps block it belongs to, right after the Average App per Rep that
    # divides the same Total Apps. One decimal like the per-rep columns beside
    # it — this board's ratios all read to one place.
    "Avg Talk To's per App",
    "Avg First Knock", "Avg Last Knock", "Gaps", "Total Gaps",
    # The weekly's "Mon–Fri Avg Hrs Knocking / Day" for one day: (last knock
    # − first knock) − gaps, averaged over the ICD's reps who have a usable
    # span. Same name, same formula and same place (right after Total Gaps) as
    # the per-owner boards below, so an ICD's line here equals the OFFICE TOTAL
    # line on its own board.
    "Avg. Hrs Knocking",
]
DAILY_SUMMARY_HEADERS = _SUMMARY_BASE_HEADERS + [
    DAILY_SUMMARY_DISPO_DISPLAY.get(c, c) for c in DAILY_SUMMARY_DISPO]

# WIRELESS (NDS) offices answer with a different disposition vocabulary: ONE
# "Not Interested" bucket where the house table splits Talk To / Presentation,
# and no Sale (knocks_pull._WIRELESS_COLUMNS). NDS captainships joined these
# sections 2026-09-15, and one of them mixes the two (Isaiah Revelle knocks RES
# AT&T under Khalil). A summary that only knew the house seven would print
# zeros down the split columns for every wireless ICD and never show the bucket
# they actually use. So the column set follows the rows: the house seven,
# exactly as before, unless some ICD carries the wireless bucket — then every
# column any ICD carries, in this order. Spelled from DAILY_SUMMARY_DISPO so
# the en dash can't drift; test_knocks_nds pins the new name against the pull.
_WIRELESS_DISPO = "Not Interested"
_SUMMARY_DISPO_ORDER = (DAILY_SUMMARY_DISPO[:3] + [_WIRELESS_DISPO]
                        + DAILY_SUMMARY_DISPO[3:])


# A key only a B2B grid's rows carry (total_knocks.render.knocks_shape's test).
_B2B_SIGNATURES = ("Corp Franchise No Opp", "Owner Talked To", "Corp - No Opp")

# The summary's apps block. A B2B captainship has no sales source, so its
# summary drops these rather than print three blank columns.
SUMMARY_APPS_HEADERS = {"Total Apps", "Average App per Rep",
                        "Avg Talk To's per App"}


def summary_dispo(captured: list) -> List[str]:
    """The disposition columns the daily summary draws for `captured`
    ([(display, cfg, rows, …), …]). House-only captainships get
    DAILY_SUMMARY_DISPO untouched. Pure."""
    rows = [rec for it in captured for rec in it[2]]
    # B2B (2026-09-28): neither the house seven nor the wireless bucket is
    # their vocabulary (Corp Franchise, Owner Talked To, …), and two B2B grids
    # don't share one either. The summary keeps the knock/talk-to/time block;
    # each owner's own board right below carries the full breakdown.
    if any(k in r for r in rows for k in _B2B_SIGNATURES):
        return []
    if not any(_WIRELESS_DISPO in r for r in rows):
        return list(DAILY_SUMMARY_DISPO)
    return [c for c in _SUMMARY_DISPO_ORDER if any(c in r for r in rows)]


def summary_headers(dispo: List[str]) -> List[str]:
    """The summary board's header row for a given disposition set. Pure."""
    return _SUMMARY_BASE_HEADERS + [DAILY_SUMMARY_DISPO_DISPLAY.get(c, c)
                                    for c in dispo]
# NOT carried over from the weekly, on purpose: "Avg Talk To's / Day" and
# "Mon–Sat Avg Gap / Day" divide by the week's six days — on a ONE-DAY board
# they would just reprint the totals sitting next to them (and Talk To's per
# Rep already gives that block its comparable number) — and the whole Saturday
# block (Sat Clocked In / First / Last / Avg Hrs / Avg Gap) names a weekday
# this board usually isn't.

# Chan Park's yesterday rows, cached PER PROCESS keyed by the target date's
# ISO string. Six captains build in one run.py process; Chan's teal
# comparison row rides every daily summary, and this cache is what keeps
# that at ONE ownerville pull per build instead of one per captain. Failures
# are deliberately NOT cached, so a later captain's build retries.
_CHAN_DAILY_CACHE: Dict[str, list] = {}

# The same economy for Chan's WEEKLY rows, keyed by the Saturday. Cheaper than
# the daily one usually is: the shared week cache (shared/knock_week_cache.py)
# already holds most completed weeks, so this only ever pays for a live pull
# when captainship_drafts is the first report of the week to want him — and
# then it PUTS what it pulled, so Sunday's weekly_knock_dispositions run reads
# it free. Failures are not cached, so a later captain retries.
_CHAN_WEEKLY_CACHE: Dict[str, tuple] = {}


# The week's PSS crosstab, cached PER PROCESS keyed by the week-ending Sunday —
# same shape, and for the same reason, as _CHAN_DAILY_CACHE above (Eve,
# 2026-09-01). `capture()` runs once per CAPTAIN and six captains build in one
# run.py process, so the identical org-wide crosstab was downloaded SIX times
# per build. That is not just waste: a Tableau session dies after ~8 downloads
# and takes every later one with it (measured 2026-08-18), so the 6th pull of
# the same file is exactly what pushes a build over the edge. On 2026-09-01 two
# consecutive rebuilds came out 3 saved / 3 `TargetClosedError` and half the
# captains shipped with blank Total Apps columns.
#
# Failures are NOT cached, so a later captain still retries — same rule as
# _CHAN_DAILY_CACHE.
_PSS_CACHE: Dict[str, Path] = {}


def _pss_crosstab(we_sunday: dt.date, *, logfn=print) -> Optional[Path]:
    """The week's rep-level PSS crosstab: downloaded ONCE per process, with the
    file already on disk as the safety net.

    THE DISK FALLBACK, and why it is guarded: a download that dies mid-save
    leaves the PREVIOUS good copy at the same fixed path
    (output/weekly_knock_dispositions/pss_rep_<we_sunday>.csv), so a captain
    whose pull crashed can still read the copy an earlier captain in the same
    build downloaded — apps columns filled instead of blank.

    But that path is keyed by WEEK, not by day, and the daily board reads ONE
    weekday column out of it. A copy downloaded on an earlier day of the same
    week is missing the days after it: on Tuesday it would have no Monday
    column at all, and mid-week it would quietly under-report. So the fallback
    is accepted ONLY when the file was written TODAY. An older copy is ignored
    and the board goes blank-and-flagged, which is the honest outcome — a wrong
    apps number is worse than a visibly missing one.
    """
    from automations.weekly_knock_dispositions import apps as A

    key = we_sunday.isoformat()
    hit = _PSS_CACHE.get(key)
    if hit is not None and hit.exists():
        return hit
    try:
        path = Path(A.download(we_sunday))
    except Exception as e:  # noqa: BLE001
        path = A.OUT_DIR / f"pss_rep_{key}.csv"
        fresh = False
        try:
            fresh = (path.stat().st_size > 0
                     and dt.date.fromtimestamp(path.stat().st_mtime)
                     == dt.date.today())
        except OSError:
            fresh = False
        if fresh:
            logfn(f"  ↺ PSS crosstab pull failed ({type(e).__name__}) — "
                  f"using today's copy already on disk ({path.name})")
            _PSS_CACHE[key] = path
            return path
        logfn(f"  ⚠ PSS crosstab failed ({type(e).__name__}: "
              f"{str(e)[:160]}) — apps columns blank, boards flagged "
              "INCOMPLETE")
        return None
    _PSS_CACHE[key] = path
    return path


# The NDS captainships' crosstab (weekly_knock_dispositions.apps.download_nds),
# with the same per-process economy as _PSS_CACHE: one download serves every
# NDS captain in the build. Keyed by the download DAY — the view is "this week
# and last", so what it holds moves with the calendar, not with a week.
_NDS_PSS_CACHE: Dict[str, Path] = {}


def _nds_crosstab(today: dt.date, *, logfn=print) -> Optional[Path]:
    """The NDS rep-level crosstab, downloaded ONCE per process, with the copy
    already written TODAY as the safety net (same guard as _pss_crosstab: an
    older file holds other weeks, and a wrong apps number is worse than a
    visibly missing one). None = unavailable; the boards say INCOMPLETE."""
    from automations.weekly_knock_dispositions import apps as A

    day = dt.date.today()
    key = day.isoformat()
    hit = _NDS_PSS_CACHE.get(key)
    if hit is not None and hit.exists():
        return hit
    try:
        path = Path(A.download_nds(day))
    except Exception as e:  # noqa: BLE001
        path = A.OUT_DIR / f"nds_pss_rep_{key}.csv"
        try:
            fresh = path.stat().st_size > 0
        except OSError:
            fresh = False
        if fresh:
            logfn(f"  ↺ NDS crosstab pull failed ({type(e).__name__}) — using "
                  f"today's copy already on disk ({path.name})")
            _NDS_PSS_CACHE[key] = path
            return path
        logfn(f"  ⚠ NDS crosstab failed ({type(e).__name__}: {str(e)[:160]}) "
              "— NDS apps blank, boards flagged INCOMPLETE")
        return None
    _NDS_PSS_CACHE[key] = path
    return path


def merge_apps(*sources) -> Optional[dict]:
    """{rep: apps} summed across sources (None entries skipped), or None when
    EVERY source is None — blank, never a 0 nobody measured. A rep spelled
    with different case in two workbooks is one rep. Pure."""
    got = [s for s in sources if s is not None]
    if not got:
        return None
    out: dict = {}
    names: dict = {}
    for src in got:
        for rep, n in src.items():
            name = names.setdefault(" ".join(str(rep).lower().split()), rep)
            out[name] = out.get(name, 0) + int(n or 0)
    return out


# An owner on the captainship roster who has NO ownerville office at all —
# not a name-spelling drift an alias could fix (Megan checked Office Access
# on Raf's login for Michael Murphy, 2026-08-24: absent under his name, his
# nickname and his company). There is nothing to pull for that person, so
# the section must say ACCESS GAP, not show what reads as a failed run —
# the standing rule that a review email names the owners we can't scrape.
# Matched on the impersonation failure text rather than a hardcoded name
# list, so the next owner in this position is covered without a patch.
# "disposition by rep is not open" = total_knocks.pull.DispositionNotOpen:
# we CAN impersonate the office but ownerville bounces its Disposition page to
# Welcome (Ja Mosley from 2026-10-13). Same class of problem — a permission
# nobody fixes by re-running — so same treatment: left out, grey, autosend
# not held. Before this it read as a stalled scrape and held Fiber 3: Chan
# every day for a week.
_NO_OFFICE_MARKERS = ("not found in ownerville", "couldn't impersonate",
                      "couldnt impersonate", "disposition by rep is not open")


def is_access_gap(exc) -> bool:
    """True when this owner's pull failed because the reporting account has no
    Office Access to their office — a permission, not a run failure."""
    return any(m in str(exc).lower() for m in _NO_OFFICE_MARKERS)


def dropped_owners(raw=None, *, include_config: bool = True) -> set:
    """Owners to leave OUT of the email ON PURPOSE, normalised for comparison.

    Eve's standing rule (2026-09-03) is that a missing owner never holds a
    captainship's mail: "si falta alguien porque no tenemos acceso, descartado
    hasta que yo te avise, el mail sale igual con la gente que está". That rule
    already had a mechanism for the ACCESS case (is_access_gap), and none at
    all for the other one — an office we CAN reach whose board is genuinely
    broken. Francisco Castillo is the first: his disposition grid has never
    rendered a header row (his 2026-08-31 /knocks request failed the same way),
    so his pull raises KnocksPullFailed, which is a yellow pending note, which
    is what run.py's send guard refuses to mail. Without this lever the only
    ways past it were --allow-incomplete (mails the yellow hole — the exact
    thing Eve does not want) or editing the roster sheet (someone else's data).

    A dropped owner is treated EXACTLY like an access gap — grey note, left out
    of the sub-headings, still counted in the summary's "(N of M ICDs)" so the
    totals stay honest — but the reason it prints is its own, because "no
    Office Access" would be a lie about an office we can open.

    Tres fuentes que se SUMAN: config.DROP_KNOCK_OWNERS (la lista durable, la
    que hace que la corrida programada tambien los saltee), la variable de
    entorno CAPTAINSHIP_DROP_OWNERS (un descarte de un dia) y `raw` (lo que
    vino por --drop-owner). include_config=False deja solo `raw`, para tests."""
    import os
    from automations.focus_office_att.aliases import _norm_name
    # --drop-owner is action="append": "A,B" arrives as ONE list item, so the
    # comma split has to happen per item too (2026-11-12: "Karrington Moody,
    # Justin Fermin" matched nobody and Jairo's mail stayed blocked).
    items = [raw] if isinstance(raw, str) else list(raw or [])
    names = [n for it in items for n in str(it or "").split(",")]
    if include_config:
        # SUMA, nunca reemplazo. config.DROP_KNOCK_OWNERS es la lista DURABLE:
        # la corrida programada no pasa --drop-owner, asi que si un
        # --drop-owner suelto la pisara, arreglar una corrida a mano volveria a
        # romper la de las 06:15 — al reves de lo que uno cree estar haciendo.
        from automations.captainship_drafts import config as _cfg
        names += list(getattr(_cfg, "DROP_KNOCK_OWNERS", ()))
        names += os.environ.get("CAPTAINSHIP_DROP_OWNERS", "").split(",")
    return {_norm_name(x) for x in names if str(x).strip()}


DROP_NOTE = ("board excluded on purpose — its disposition grid does not "
             "render, so there is nothing to read; being fixed separately")


# How much of an owner's error reaches the log + the Slack note. Was 200,
# which cut the weekly refusal exactly at "Refusing to publish them." -- so the
# day ("reading 11/xx", 9718027) and the "Headers seen" list (eb00ed5) that
# say WHICH grid refused never reached anyone. Carlos Hidalgo's weekly board
# refused on 11/15, 11/16 and 11/22 and nobody could tell why (2026-11-22).
# Same ceiling as knocks_audit.NOTE_MAX.
ERR_NOTE_MAX = 700


def _owner_error_note(exc) -> str:
    """The errors[] note for a failed owner pull — an ACCESS GAP reads as
    one, anything else keeps its exception text for debugging.

    The access-gap note carries NO_DATA_MARK, so it renders as the GREY
    "no data available" box instead of the yellow pending one. That is the
    whole reason these sections can ship while the Office Access requests are
    still being granted (Eve 2026-08-25): the yellow box carries PENDING_MARK,
    and run.py's send guard refuses to mail ANY report that still shows one —
    so a single un-granted ICD used to hold its captain's entire email, and
    with sixteen of them, five captains got no email at all.

    Grey is the honest colour here, not a downgrade: the run did not fail and
    re-running fixes nothing. Someone has to grant Office Access on the
    reporting account. The owner still appears in the email under their own
    sub-heading with the reason spelled out, which is the standing rule — an
    office we cannot see must be VISIBLE, never silently dropped — and the
    summary board's "(N of M ICDs)" label says how many are missing from the
    totals."""
    text = f"{type(exc).__name__}: {str(exc)[:ERR_NOTE_MAX]}"
    if "disposition by rep is not open" in str(exc).lower():
        return (NO_DATA_MARK + "ownerville no longer opens this office's "
                "Disposition by Rep page for the reporting account (it "
                "redirects to Welcome) — nothing to pull until that is "
                "restored in ownerville (not a failed run; re-running "
                "changes nothing)")
    if any(m in str(exc).lower() for m in _NO_OFFICE_MARKERS):
        return (NO_DATA_MARK + "no ownerville office access for this owner on "
                "the reporting account — nothing can be pulled until access "
                "is granted (not a failed run; re-running changes nothing)")
    return text


def week_window(today: dt.date) -> Tuple[dt.date, dt.date, dt.date]:
    """(monday, saturday, we_sunday) — the completed Mon–Sat week for a run on
    `today`. Same math as weekly_knock_dispositions.run._week: the Sunday email
    build reports the week that just ended, and a Monday catch-up rerun still
    resolves to that same week, not the empty new one. This is also what makes
    the SECTION_DAYS Sun+Mon gate coherent: Monday's boards re-show Sunday's
    week (Raf: "Monday should re duplicate sundays post")."""
    sunday = week_ending(today - dt.timedelta(days=1))
    return sunday - dt.timedelta(days=6), sunday - dt.timedelta(days=1), sunday


def daily_target(today: dt.date) -> dt.date:
    """The day the daily_knocks section covers: YESTERDAY — the same today-1
    anchor every other section of this draft uses (email_build.reported_date),
    so a --date override moves the whole draft together. On the scheduled
    Lucy 1 run this equals yesterday-Central (the machine runs on Central
    time), matching the daily metrics-thread boards."""
    return today - dt.timedelta(days=1)


def _slug(name: str) -> str:
    """Filesystem-safe per-owner dir name (each board render's filename is
    fixed per date, so each owner renders into their OWN subdir)."""
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")


def drop_terminated(names: List[str], is_terminated=None, logfn=print
                    ) -> List[str]:
    """`names` minus the owners on the 'Terminated ICDs' tab, order kept.

    Eve 2026-09-11, after the access watch posted "Office Access granted —
    chan/Eric Martinez" a day after his office (20721) closed: a terminated
    ICD must not come back into the knock boards just because ownerville lists
    the office again. His board rows stay on the Org Sales Board on purpose
    (pulling a closed office mid-week drops the captain's totals), so the
    roster alone can't say he's gone — the terminated list does.

    Left out ENTIRELY, not like a dropped owner: no grey note, not counted in
    "(N of M ICDs)". A closed office is not a coverage gap.

    `is_terminated` is injectable for tests; None reads the tab once per
    process (terminated_icds.terminated_lookup), and any Sheet error keeps
    everyone — a hiccup there must never empty a captainship's email."""
    if is_terminated is None:
        try:
            from automations.shared import terminated_icds as _ti
            is_terminated = _ti.terminated_lookup()
        except Exception as e:  # noqa: BLE001 — advisory, never fails a build
            logfn(f"    ⚠ terminated check skipped ({type(e).__name__}: {e})")
            return list(names)
    keep: List[str] = []
    for name in names:
        try:
            gone = is_terminated(name)
        except Exception:  # noqa: BLE001
            gone = False
        if gone:
            logfn(f"    · {name}: on Terminated ICDs — left off the knock boards")
            continue
        keep.append(name)
    return keep


def owner_names(captain_key: str, grid: Optional[List[List[str]]] = None,
                *, is_terminated=None) -> List[str]:
    """The owner names in `captain_key`'s captainship block on the Org Sales
    Board, in board order (leaderboard first, then any daily-only stragglers),
    field tags stripped, de-duped case-insensitively, terminated ICDs removed
    (drop_terminated).

    `grid` is injectable for offline tests; None reads the live tab through
    sales_board's process cache. Lazy imports so importing THIS module stays
    light (config.py's _fiber_boxes rationale — a mid-refactor dependency must
    not take the whole drafts run down at import time)."""
    from automations.captainship_drafts import sales_board as sb
    from automations.org_sales_board import captainship as cap
    from automations.icd_sales_board.board_read import clean_name
    if grid is None:
        grid = sb._values()
    token = sb.CAPTAIN_TOKEN[captain_key]
    # discover_captainships reads every block title off the board; match ours
    # by the same captain token §1 anchors on (tolerant containment, like
    # sales_board._is_ps_header — "Raf's" and "RAF'S CAPTAINSHIP" both hit).
    title = next((t for t, _hint in cap.discover_captainships(grid)
                  if token in cap._cap_key(t).lower()), None)
    if title is None:
        raise RuntimeError(
            f"no captainship block for {captain_key!r} (token {token!r}) "
            "found on the Org Sales Board — the roster is the block's "
            "leaderboard, so without it there are no owners to board.")
    anchor = cap.find_captainship(grid, title)
    names: List[str] = []
    seen: set = set()
    # Leaderboard THEN daily: same people normally, but a rep present in only
    # one table still gets a board rather than silently dropping.
    for _row, raw in list(anchor.leaderboard) + list(anchor.daily):
        name, _tags = clean_name(raw)          # "Cody Cannon (Wk 2)" → "Cody Cannon"
        key = " ".join(name.lower().split())
        if not name or key in seen:
            continue
        seen.add(key)
        names.append(name)
    # Owners boarded with this captainship without being in its block
    # (config.EXTRA_KNOCK_OWNERS) — Nuri Burgos under Raf, 2026-09-14.
    from automations.captainship_drafts import config as _cfg
    for extra in (getattr(_cfg, "EXTRA_KNOCK_OWNERS", {}) or {}).get(captain_key, ()):
        key = " ".join(str(extra).lower().split())
        if key and key not in seen:
            seen.add(key)
            names.append(extra)
    return drop_terminated(names, is_terminated)


def owner_cfgs(names: List[str], aliases_raw: Dict[str, list], *,
               nds: bool = False, b2b: bool = False
               ) -> List[Tuple[str, dict]]:
    """[(display_name, pull cfg), …] — the cfg rows pull_office_week takes.

    display_name keeps the BOARD's spelling (that's what the email sub-heading
    and the image title show — the name the captainship knows the owner by);
    the cfg's "name" is the alias-resolved canonical, which is what the
    ownerville impersonation search and the PSS owner slice both match on.

    Raf is the one MASTER row (the login session IS his office — no
    impersonation); everyone else impersonates. Detected by canonical name
    against the wkd RAF row so the two reports can never disagree on who the
    master is.

    campaign_id comes from knocks_pull.campaign_for_office (through the wkd
    helper, which falls back to "3" if that stack can't import) — the same pin
    the daily pull already applies to itself, so the week and the day read the
    same campaign for an overridden office.

    `nds=True` (an NDS captainship) marks apps_source "nds": NDS sales live in
    the NDS workbook, not in the D2D PSS crosstab, so capture_sections also
    reads the NDS crosstab for these owners
    (weekly_knock_dispositions.apps.nds_rep_apps_for_owner, Eve 2026-09-15) and
    ADDS it to the D2D count — an NDS captainship can still hold reps whose
    orders are fiber (Joseph Delgado under Colten, 2026-09-14).

    `b2b=True` (a B2B captainship, weekly only since 2026-09-28) marks
    apps_source "none": B2B sales are in neither crosstab, so the board draws
    no apps columns at all instead of a column of zeros. Pure —
    offline-testable."""
    from automations.focus_office_att.aliases import alias_to_canonical, _norm_name
    from automations.weekly_knock_dispositions.offices import (
        RAF as _RAF, _campaign_for)
    out: List[Tuple[str, dict]] = []
    for display in names:
        try:
            canonical = alias_to_canonical(display, aliases_raw)
        except Exception:  # noqa: BLE001 — a broken alias sheet ≠ no boards
            canonical = display
        is_master = _norm_name(canonical) == _norm_name(_RAF["name"])
        out.append((display, {
            "name": canonical,
            "ov": "master" if is_master else "impersonate",
            "campaign_id": _campaign_for(canonical) or CAMPAIGN_ID,
            "pss_owner": canonical,
            "apps_source": ("none" if b2b else "nds" if nds else "d2d"),
        }))
    return out


def extra_campaign_pairs(captain_key: str, aliases_raw, *,
                         is_terminated=None, logfn=print, specs=None
                         ) -> List[Tuple[str, dict]]:
    """[(label, cfg), …] for config.EXTRA_CAMPAIGN_KNOCK_OWNERS[captain_key] —
    an owner's knocks in ANOTHER campaign than their normal pin, as a board of
    its own (Chan's Quantum Fiber boards, Rafael 2026-10-20).

    The label "<owner> (<tag>)" is also the cfg "key": every per-owner thing
    hangs off the display name (PNG dir, rows sidecar, errors, done sets) or
    the week-cache key, so it keeps this board apart from the same owner's
    normal one. cfg "name" stays the bare canonical — that is what ownerville
    impersonation searches. apps_source "none": the PSS apps are the normal
    campaign's, they don't belong on this board. Terminated owners drop on
    their bare name. Pure but for the terminated lookup — offline-testable.
    `specs` overrides the config lookup (the Lumen Owners mail adds owners
    that are not Chan's, 2026-10-25)."""
    from automations.captainship_drafts import config as _cfg
    if specs is None:
        specs = (getattr(_cfg, "EXTRA_CAMPAIGN_KNOCK_OWNERS", {}) or {}
                 ).get(captain_key, ())
    if not specs:
        return []
    alive = set(drop_terminated([s[0] for s in specs], is_terminated, logfn))
    out: List[Tuple[str, dict]] = []
    for name, campaign, tag in specs:
        if name not in alive:
            continue
        label = f"{name} ({tag})"
        (_d, cfg), = owner_cfgs([name], aliases_raw)
        cfg.update({"campaign_id": str(campaign), "key": label,
                    "apps_source": "none"})
        out.append((label, cfg))
    return out


# ---------------------------------------------------------------------------
# daily_knocks — YESTERDAY's boards (Raf's Slack ask, 2026-08-23 evening)
# ---------------------------------------------------------------------------

def _daily_rows_for_owner(page, cfg: dict, aliases_raw, target: dt.date
                          ) -> list:
    """One owner's yesterday knock rows (records keyed by total_knocks.pull
    SHEET_COLUMNS), on the already-open ownerville page.

    Impersonated owners ride rashad_metrics.knocks_pull.pull_office_on_page —
    the exact scrape the daily metrics-thread boards use (impersonate, pin
    campaign, Disposition + Time Tracker merged by badge id, exit
    impersonation). That helper impersonates UNCONDITIONALLY, so the MASTER
    (Raf — the rhidalgo login IS his office) can't go through it and takes
    knocks_pull.pull_master_on_page instead: the same scrape minus the office
    switch. Both live in knocks_pull now, so on-demand `/knocks` routes the
    master exactly the way this build does — the same master-vs-impersonate
    routing owner_cfgs decided for the weekly pull."""
    from automations.rashad_metrics import knocks_pull as KP
    if cfg.get("ov") == "master":
        # Was inline here; now knocks_pull.pull_master_on_page, so the
        # on-demand /knocks path runs the identical master scrape.
        return KP.pull_master_on_page(page, target)
    # Only an extra-campaign board (cfg "key", extra_campaign_pairs) forces its
    # campaign; everyone else keeps knocks_pull's own pin, exactly as before.
    _t, rows = KP.pull_office_on_page(
        page, cfg["name"], aliases_raw, target,
        campaign=cfg.get("campaign_id") if cfg.get("key") else None)
    return rows


def daily_apps_for_board(rows: list, office_apps: "dict | None"):
    """(rows to RENDER, {ov rep name: apps}, office total) for one office's
    daily board — Raf's "Total Apps" column, 2026-08-26.

    The two sides spell reps differently (ownerville vs Tableau), so the
    match runs through the weekly board's `match_apps` — the same matcher,
    so a rep who lines up on the weekly board lines up here. A rep who SOLD
    but has no knock row is appended as a row of their own with the knock
    cells blank, exactly as the weekly board does: the column has to add up
    to the office total, and an app that belongs to nobody visible is how a
    reader stops trusting the number.

    office_apps=None (crosstab never came down) returns the rows untouched
    and None, which leaves the column off that board entirely. Pure —
    offline-testable."""
    from automations.total_knocks import pull as knocks
    from automations.weekly_knock_dispositions import board as B
    if office_apps is None:
        return rows, None, None
    from automations.weekly_knock_dispositions.apps import add_tmobile_sales
    office_apps = add_tmobile_sales(rows, office_apps)
    ov_names = [str(r.get(knocks.COL_REP, "") or "") for r in rows]
    matched, consumed = B.match_apps(ov_names, office_apps)
    out_rows = list(rows)
    for rep, n in sorted(office_apps.items()):
        if B._norm_name(rep) in consumed or not n:
            continue
        name = B._display_name(rep)
        out_rows.append({knocks.COL_REP: name})
        matched[name] = n
    return out_rows, matched, sum(matched.values())


def render_owner_daily_board(target: dt.date, rows: list, board_rows: list,
                             out_dir, display: str, extra_totals=None,
                             apps: "dict | None" = None) -> Path:
    """One owner's DAILY board, drawn in the columns their rows actually have.

    Until NDS joined (2026-09-15) every captainship owner was a house (fiber)
    office and this was one render_total_knocks call. NDS offices come back in
    two other shapes — wireless (one Not Interested bucket, no Talk-To split)
    and gaps-only (no Disposition page, Time Tracker only) — and the house
    columns would draw them as a board of blanks. The shape is read off the
    ROWS (total_knocks.render.knocks_shape), never off the captain, so a
    house office inside an NDS captainship keeps its house board.

    Same boards /knocks and the metrics threads draw for these shapes
    (render_knocks_boards), with this report's "DAILY " title prefix kept on
    every shape that has a TOTAL KNOCKS title:
      * house  -> exactly the call this replaced (board_rows, apps, Chan line);
      * wireless / Energy Wells -> their column set, Chan's line on top, and
        Total Apps when there are apps (the NDS workbook's, 2026-09-15);
      * B2B    -> their column set, no Chan line (he is fiber: no columns);
      * gaps-only -> the TeleMapper board, which already carries the gaps.
    `rows` are the ownerville rows (what decides the shape); `board_rows` are
    the house board's rows with sales-only reps appended."""
    from automations.total_knocks import render as R
    shape = R.knocks_shape(rows)
    if shape == R.SHAPE_GAPS_ONLY:
        return R.render_telemapper_knocks(target, rows=rows,
                                          out_dir=Path(out_dir),
                                          title_suffix=display)
    cols = {
        R.SHAPE_WIRELESS: (R.WIRELESS_KNOCKS_COLUMNS,
                           R.WIRELESS_KNOCKS_HEADERS),
        R.SHAPE_ENERGYWELL: (R.ENERGYWELL_KNOCKS_COLUMNS,
                             R.ENERGYWELL_KNOCKS_HEADERS),
        R.SHAPE_B2B_ATT: R.b2b_columns(shape, rows),
        R.SHAPE_B2B_BOX: R.b2b_columns(shape, rows),
    }.get(shape)
    if cols is None:
        return R.render_total_knocks(
            target, rows=board_rows, out_dir=out_dir, title_suffix=display,
            # "DAILY TOTAL KNOCKS — …" (Eve 2026-08-25). Sun+Mon the weekly
            # board sits right under this one, and two boards headed the same
            # way is how someone reads a day's number as the week's.
            title_prefix="DAILY ", extra_totals=extra_totals, apps=apps)
    b2b = shape in (R.SHAPE_B2B_ATT, R.SHAPE_B2B_BOX)
    return R.render_total_knocks(
        target, rows=rows if b2b else board_rows, out_dir=out_dir,
        title_suffix=display, title_prefix="DAILY ",
        extra_totals=None if b2b else extra_totals,
        base_cols=cols[0], out_cols=cols[1],
        # Total Apps on the wireless boards too (Eve 2026-09-15 — the NDS
        # workbook's count). render_total_knocks puts the apps block at the end
        # when a board has no talk-to block. B2B stays the board it was.
        apps=None if b2b else apps)


def _avg_hrs(rows: list) -> str:
    """The ICD's 'Avg. Hrs Knocking' cell: each rep's (last − first) − gaps
    (total_knocks.aggregate.day_hours — the per-owner boards' formula, so an
    ICD's summary line matches the OFFICE TOTAL on its own board), averaged
    over the reps with a usable span and formatted 'Xh Ym'. Blank when no rep
    has one — nothing to average is not a zero. Pure."""
    from automations.total_knocks.aggregate import day_hours
    from automations.total_knocks.render import _fmt_hm
    hrs = [h for h in (day_hours(r) for r in rows) if h is not None]
    return _fmt_hm(str(round(sum(hrs) / len(hrs)))) if hrs else ""


def _avg_knocks_per_hr(rows: list) -> str:
    """The ICD's 'Avg Knocks / Hr' cell: the MEAN of its reps' OWN rates, over
    the reps that have one. That is exactly what the OFFICE TOTAL line of that
    office's own board prints (`render._insert_rate_columns` averages the rep
    rates), so an ICD's line here equals its board below — the same contract
    `_avg_hrs` keeps for the column beside it.

    A rep's rate is their knocks over the RAW span, first knock to last —
    NOT 'Avg. Hrs Knocking', which is that span minus gaps. Raf and Megan
    settled that on 2026-08-28: the raw span answers "over the stretch you
    were out, how fast did you knock", and the gap-adjusted one flatters a rep
    who took long breaks.

    NOT total knocks ÷ the ICD's average span. That shortcut is a bug that
    already shipped once: a summary row carries the AVERAGE of the reps' first
    and last knock, so early in the day the span is a couple of minutes and the
    rate explodes — Raf's 10:45 board read 480.0 next to reps of 40 (Megan
    2026-08-29, "not adding correctly").

    Blank, never '0.0', when no rep has a readable span: a rep with one knock
    has no rate. Pure."""
    from automations.total_knocks import pull as knocks
    from automations.total_knocks.render import _knock_time_key

    rates = []
    for rec in rows:
        first = _knock_time_key(str(rec.get(knocks.COL_FIRST_KNOCK) or ""))
        last = _knock_time_key(str(rec.get(knocks.COL_LAST_KNOCK) or ""))
        if first >= 24 * 60 or last >= 24 * 60 or last <= first:
            continue
        v = rec.get(knocks.COL_TOTAL_KNOCKS)
        n = v if isinstance(v, int) else knocks._to_int(str(v or ""))
        if not n:
            continue
        rates.append(n / ((last - first) / 60.0))
    return f"{sum(rates) / len(rates):.1f}" if rates else ""


def daily_summary_row(label: str, rows: list,
                      apps: Optional[int] = None,
                      dispo: Optional[List[str]] = None) -> List[str]:
    """One daily-summary board row aggregating `rows` (one owner's reps,
    records keyed by total_knocks.pull SHEET_COLUMNS): the count columns SUM;
    Talk To's per Rep and Average App per Rep divide by the row's reps
    KNOCKING (>= render.KNOCKING_MIN_KNOCKS doors), the count the row prints;
    First/Last Knock are the AVERAGE of the reps' times (the wkd board's
    _avg_knock — reps with a parsable time only); Gaps sums the gap counts;
    Total Gaps sums the minutes and formats 'Xh Ym' like the daily board
    (total_knocks.render._fmt_hm); `apps` is that row's app count, passed in
    because it comes from Tableau, not from these ownerville rows — None
    leaves the cell blank. `dispo` is the disposition column set
    (summary_dispo); None = the house seven.

    BLANK, NEVER 0, FOR WHAT THE ROWS DON'T CARRY (NDS, 2026-09-15). A
    gaps-only office has no Total Knocks key at all, so its knock columns are
    blank, not zero. A wireless office has no Total Talk to, so the talk-to
    block is blank — and on a TOTALS row that mixes the two shapes it is blank
    too, because a talk-to sum over only the house ICDs divided by everyone's
    knocks would read as a real rate. A disposition column no row carries is
    blank. House rows carry every key, so their rows are unchanged. Pure —
    offline-testable."""
    from automations.weekly_knock_dispositions.board import _avg_knock
    from automations.total_knocks import pull as knocks
    from automations.total_knocks.render import _fmt_hm
    dispo = DAILY_SUMMARY_DISPO if dispo is None else dispo
    knock_rows = [r for r in rows if knocks.COL_TOTAL_KNOCKS in r]
    has_knocks = bool(knock_rows)
    has_talk = has_knocks and all(knocks.COL_TOTAL_TALK_TO in r
                                  for r in knock_rows)

    def _i(rec: dict, col: str) -> int:
        v = rec.get(col)
        return v if isinstance(v, int) else knocks._to_int(str(v or ""))

    from automations.total_knocks.render import (
        KNOCKING_MIN_KNOCKS, _pct)

    talk_to = sum(_i(r, knocks.COL_TOTAL_TALK_TO) for r in rows)
    total_knocks = sum(_i(r, knocks.COL_TOTAL_KNOCKS) for r in rows)
    # Reps KNOCKING: 20 knocks or fewer is a walk-on, not a day of doors (Eve
    # 2026-08-28). It is the ICD's head count AND the divisor of both per-rep
    # columns further right (Rafael approved 2026-08-28) — one number, printed
    # on the same row it divides, so a reader can check the arithmetic without
    # being told what the denominator was. Same rule and same threshold as the
    # per-owner boards' `render._knockers`; the two boards must agree on an
    # office to the decimal.
    knocking = sum(1 for r in rows
                   if _i(r, knocks.COL_TOTAL_KNOCKS) >= KNOCKING_MIN_KNOCKS)
    return [
        label,
        (str(knocking) if has_knocks else ""),
        (str(sum(_i(r, knocks.COL_TOTAL_LEADS_KNOCKED) for r in rows))
         if has_knocks else ""),
        (str(total_knocks) if has_knocks else ""),
        # Avg Knocks / Hr — the mean of the reps' own rates, so this cell
        # equals the OFFICE TOTAL line on this ICD's own board below.
        _avg_knocks_per_hr(rows),
        # Avg Doors / Rep — the ICD's doors over the reps KNOCKING, the same
        # denominator Talk To's per Rep and Average App per Rep use two and
        # four cells to the right, and the very count printed two cells to the
        # LEFT. One divisor per row, in plain sight: a third per-rep column on
        # its own denominator is how a reader stops being able to check the
        # arithmetic. (The weekly's Mon–Fri Avg Doors / Day follows this same
        # rule summed over the week — its doors over the rep-days over 20 — so
        # it reads as the average of these five dailies, Raf 2026-09-14.)
        # Blank, never 0, when nobody cleared the bar.
        (f"{total_knocks / knocking:.1f}" if knocking else ""),
        (str(talk_to) if has_talk else ""),
        # The rate the ICD turned doors into conversations — summed talk-tos
        # over summed knocks, never an average of the reps' rates.
        (_pct(talk_to, total_knocks) if has_talk else ""),
        # BLANK, never "0", when nobody cleared the bar: on a washed-out day
        # the ICD still has talk-to's, and a 0.0 beside them says its reps had
        # none. Nothing to divide by is not a zero.
        (f"{talk_to / knocking:.1f}" if has_talk and knocking else ""),
        # None = the PSS crosstab never came down for this ICD; blank says so.
        ("" if apps is None else str(apps)),
        # Apps per rep — blank when there is nothing to divide (no apps
        # pulled, or nobody knocking), never a 0 the ICD didn't earn.
        ("" if apps is None or not knocking else f"{apps / knocking:.1f}"),
        # Talk-to's per app: how many conversations the ICD spent to write
        # one. Blank — never 0 — when there is nothing to divide by (apps
        # never came down, or the ICD wrote none): an ICD with talk-to's and
        # no apps did not average 0 conversations per app.
        ("" if not apps or not has_talk else f"{talk_to / apps:.1f}"),
        _avg_knock(rows, knocks.COL_FIRST_KNOCK),
        _avg_knock(rows, knocks.COL_LAST_KNOCK),
        str(sum(_i(r, knocks.COL_GAPS) for r in rows)),
        _fmt_hm(str(sum(_i(r, knocks.COL_TOTAL_GAPS) for r in rows))),
        # Averaged over the reps' own day spans, NOT the ICD's average first
        # and last knock re-subtracted: those two averages already hide the
        # reps who started late, and differencing them would hand every ICD a
        # longer day than anyone worked.
        _avg_hrs(rows),
    ] + [(str(sum(_i(r, c) for r in rows)) if any(c in r for r in rows)
          else "") for c in dispo]


def totals_label(n_covered: int, roster_n: Optional[int]) -> str:
    """The captainship TOTALS row's name — "(N of M ICDs)" whenever the row
    sums fewer offices than the captainship has.

    Why the count rides the label instead of a footnote (Eve 2026-08-25): the
    board is a PNG that gets forwarded on its own, and a totals row that says
    plain "CAPTAINSHIP TOTALS" while sixteen offices are still waiting on
    Office Access reads as the captainship's real number. It is not — it is
    the number for the offices we can see. Anyone comparing two captainships,
    or this week against last, has to be told that, on the image itself.

    n_covered counts the offices the totals actually SPEAK FOR, which is
    not the same as the offices that contributed rows: an ICD that answered
    with a real zero — nobody knocked — is fully represented by the total and
    must NOT read as missing, or every quiet Sunday would look like an access
    problem. Only an office we could not reach at all comes off the count.

    roster_n=None (or a complete pull) keeps the bare label, so Rafael's
    boards — 13 of 13 accessible — look exactly as they always have. Pure."""
    if roster_n and n_covered < roster_n:
        return f"CAPTAINSHIP TOTALS ({n_covered} of {roster_n} ICDs)"
    return "CAPTAINSHIP TOTALS"


def daily_summary_table(captured: list, chan_rows: Optional[list] = None,
                        roster_n: Optional[int] = None,
                        n_covered: Optional[int] = None,
                        chan_apps: Optional[int] = None,
                        dispo: Optional[List[str]] = None
                        ) -> Tuple[List[List[str]], list]:
    """The daily summary board's rows: the LEADING highlight block — a teal
    CHAN PARK comparison row (Raf: "have Chan's comparison in there"; teal =
    weekly_knock_dispositions' COMPARE_ROW_BG, so a guest row reads the same
    everywhere) and the amber CAPTAINSHIP TOTALS row — then one row per ICD of
    THIS captainship in roster order.

    The block LEADS the board (Megan's Loom 2026-09-13, "add Chan Park's
    numbers up here to the top, like the other reports"; Raf asked for the same
    thing on the night-knocks sample the night before). Every other knocks
    board in this family — each per-owner DAILY TOTAL KNOCKS board right below
    this one — already opens with the teal CHAN PARK TOTAL line and the
    office's own TOTAL under it, and the summary was the one board that made a
    reader scroll past forty ICDs to find the same two numbers. The rows they
    compare are unchanged: TOTALS still sums the captainship's own owners, and
    the ICDs are still numbered 1..N in roster order under it.

    `captured` is [(display, cfg, rows), …] per owner that produced daily
    rows — or [(display, cfg, rows, apps), …], where apps is that ICD's app
    count for the day (None when the PSS crosstab failed). A 3-tuple still
    works and renders the Total Apps column blank, which is what an older
    on-disk capture reused from a build before this column existed is. `chan_rows` is Chan Park's rep rows — when None, they're looked up
    IN `captured` (his own / Raf's captainship, where he is an owner); a
    captain whose roster doesn't carry him passes the extra data-only pull
    in. Either way the teal row just re-aggregates his reps, and TOTALS sums
    only the captainship's own owners (a data-only Chan is not one of them).
    No Chan data at all = no teal row, never a crash.

    Returns (table_rows, leading_bgs) — leading_bgs colors the leading
    highlight block for _draw's top_row_colors, teal row included, so its
    length is also the highlight_first_row count AND the number of rows the
    ICD numbering has to skip. Pure — offline-testable."""
    from automations.weekly_knock_dispositions.board import COMPARE_ROW_BG
    from automations.total_knocks.render import THEME_AMBER
    from automations.weekly_knock_dispositions.offices import CHAN as _CHAN
    from automations.focus_office_att.aliases import _norm_name
    def _apps_of(item) -> Optional[int]:
        return item[3] if len(item) > 3 else None

    # One disposition set for every row of the board, Chan's teal row included
    # — decided by the captainship's ICDs, never by the comparison office.
    dispo = summary_dispo(captured) if dispo is None else dispo
    body = [daily_summary_row(it[0], it[2], _apps_of(it), dispo)
            for it in captured]
    if chan_rows is None:
        chan_norm = _norm_name(_CHAN["name"])
        chan_rows = next((it[2] for it in captured
                          if _norm_name(it[1].get("name", "")) == chan_norm),
                         None)
    head: List[List[str]] = []
    bgs: list = []
    if chan_rows:
        head.append(daily_summary_row("CHAN PARK", chan_rows, chan_apps,
                                      dispo))
        bgs.append(COMPARE_ROW_BG)
    all_rows = [rec for it in captured for rec in it[2]]
    # TOTALS' apps = the sum of the ICD rows above it, so the column always
    # adds up on the image. All-blank (nothing pulled) stays blank rather
    # than becoming a 0 the captainship didn't earn.
    each = [_apps_of(it) for it in captured]
    tot_apps = (sum(a for a in each if a is not None)
                if any(a is not None for a in each) else None)
    # n_covered counts the ICDs that ANSWERED, zeros included; `captured`
    # only holds the ones with rows, so defaulting to it would flag a quiet
    # office as unreachable. See totals_label.
    covered = len(captured) if n_covered is None else n_covered
    head.append(daily_summary_row(totals_label(covered, roster_n), all_rows,
                                  tot_apps, dispo))
    # Burnt orange, the SAME totals colour the per-owner daily boards use —
    # this board is the daily family's summary, not the weekly's.
    bgs.append(THEME_AMBER["total_bg"])
    return head + body, bgs


# The name a captainship is CALLED on its boards and in its subject lines,
# when that is not simply the captain's first name. Rafael is "Raf" to
# everyone who reads these (Megan's Loom 2026-09-13 asked for the board to say
# "Raf's captainship", and captainship_night_knocks has addressed his mail
# that way since it shipped) — one map, so the board title and the subject
# line can never drift apart.
CAPTAIN_SHORT = {"rafael": "Raf"}


def captain_short(captain) -> str:
    """What the boards call this captainship's captain — 'Raf', 'Wayne', ….

    Takes a config.Captain, a captain key, or anything falsy (→ ""), so both
    callers hand over what they already have. Pure — offline-testable."""
    if not captain:
        return ""
    key = getattr(captain, "key", None) or str(captain)
    name = getattr(captain, "display_name", None) or str(key).title()
    return CAPTAIN_SHORT.get(str(key).lower(), name)


def render_daily_summary(captured: list, target: dt.date, out_dir,
                         chan_rows: Optional[list] = None,
                         roster_n: Optional[int] = None,
                         n_covered: Optional[int] = None,
                         chan_apps: Optional[int] = None,
                         captain=None, no_apps: bool = False) -> Path:
    """Draw the daily summary board PNG — AMBER theme, the same one the
    per-owner DAILY TOTAL KNOCKS boards right below it use.

    It was plum until 2026-08-27, matched to the weekly captainship summary so
    the two summaries read as siblings. Eve: that is the confusing pairing, not
    the helpful one. On Sunday and Monday the weekly boards land in the same
    email, and colour is what a reader sorts them by at a glance — plum = the
    WEEK, amber = the DAY. Same reason the per-owner boards carry the
    "DAILY " title prefix: two boards that look alike invite reading a day's
    number as the week's.

    `captain` (a config.Captain or a captain key) names the captainship in the
    title: "RAF'S CAPTAINSHIP DAILY KNOCKS SUMMARY" instead of the bare "DAILY
    KNOCKS SUMMARY" (Megan's Loom 2026-09-13 — "I always get confused, I just
    want to know that it's the captainship one"). Six captains' boards land in
    six inboxes and get forwarded on their own, so whose captainship a PNG
    speaks for has to be ON the PNG. None keeps the bare title rather than
    inventing a name — a missing display name must never cost the board.

    The leading block (teal Chan row + amber TOTALS) highlights via
    top_row_colors; note _draw only paints top_row_colors INSIDE the
    highlighted leading block, so highlight_first_row must count the TOTALS
    row too — not just the teal one."""
    from automations.total_knocks import render as knocks_render
    from automations.total_knocks.render import THEME_AMBER
    dispo = summary_dispo(captured)
    table, bgs = daily_summary_table(captured, chan_rows, roster_n,
                                     n_covered, chan_apps, dispo=dispo)
    # Same date line, weekday and all, as the per-owner boards under it.
    date_s = knocks_render._title_date(target)
    # The ICDs are numbered the way each owner's board numbers its reps (Eve,
    # 2026-08-28). Only the ICD rows: the leading block is a comparison office
    # and the captainship TOTALS, and a number on those would read as one more
    # ICD in the list. `bgs` is exactly that block, so its length is where the
    # numbering starts — same `first=` the per-owner boards pass for the same
    # two rows.
    cols = summary_headers(dispo)
    if no_apps:
        from automations.weekly_knock_dispositions.board import drop_columns
        cols, table = drop_columns(cols, table, SUMMARY_APPS_HEADERS)
    disp = list(cols)
    knocks_render.number_rows(cols, disp, table, first=len(bgs))
    who = captain_short(captain)
    title = (f"{who.upper()}'S CAPTAINSHIP DAILY KNOCKS SUMMARY — {date_s}"
             if who else f"DAILY KNOCKS SUMMARY — {date_s}")
    return knocks_render._draw(
        disp, table, title, THEME_AMBER,
        Path(out_dir) / f"daily_knocks_summary_{target.isoformat()}.png",
        name_col=1, wrap_headers=True,
        highlight_first_row=len(bgs), top_row_colors=bgs)


def compare_totals_for(display: str, chan_rows, chan_apps=None) -> list:
    """The `extra_totals` a per-owner daily board carries — the teal CHAN PARK
    TOTAL line above the office's own (Raf 2026-08-23, "add Chan's totals above
    ours daily"; Eve 2026-08-25 asked for it on EVERY owner's board in the
    Captainship Reports, the way the metrics-thread and /knocks boards already
    have it).

    Empty for Chan's OWN board: a comparison line identical to the TOTAL right
    under it is noise, and worse, it reads like the office was counted twice.
    Empty when the comparison pull failed too — the board goes out without the
    line rather than with a wrong one."""
    from automations.focus_office_att.aliases import _norm_name
    from automations.weekly_knock_dispositions.offices import CHAN as _CHAN
    if not chan_rows:
        return []
    if _norm_name(display) == _norm_name(_CHAN["name"]):
        return []
    # Third element = Chan's own {rep: apps}; render_total_knocks shows only
    # its SUM, on his comparison line. Left OFF when his apps weren't pulled,
    # so the entry keeps the plain (name, rows) shape every other board that
    # never asked for apps passes — and his cell stays blank rather than
    # showing a 0 he didn't earn.
    if chan_apps is None:
        return [(_CHAN["name"], chan_rows)]
    return [(_CHAN["name"], chan_rows, chan_apps)]


def _chan_weekly_rows(page, captured_weekly: list, aliases_raw,
                      monday: dt.date, saturday: dt.date, *, logfn=print):
    """Chan Park's rows + dispo columns for the WEEK — the captainship
    summary's teal comparison line (Raf 2026-08-30: "make sure Chan's numbers
    are at the top of this weekly disposition summary report. For mine and
    everyone else's").

    Cheapest source first, same ladder as the daily helper: (1) this captain's
    own weekly loop, when Chan is one of its owners; (2) the per-process cache
    an earlier captain in this build filled; (3) the shared week cache, which
    on Monday is always a hit because Sunday paid; (4) ONE data-only
    pull_office_week inside the already-open session, whose result is written
    BACK to the shared cache. None = unavailable, and the summary just goes
    out without the teal row — never a crash, never a fabricated line."""
    from automations.focus_office_att.aliases import (
        _norm_name, alias_to_canonical)
    from automations.weekly_knock_dispositions import pull as P
    from automations.weekly_knock_dispositions.offices import CHAN as _CHAN
    from automations.shared import knock_week_cache as KWC
    key = saturday.isoformat()
    chan_norm = _norm_name(_CHAN["name"])
    for _d, rows, _a, cols in captured_weekly:
        if _norm_name(_d) == chan_norm and rows:
            _CHAN_WEEKLY_CACHE[key] = (rows, cols)
            return rows, cols
    if key in _CHAN_WEEKLY_CACHE:
        return _CHAN_WEEKLY_CACHE[key]
    try:
        canonical = alias_to_canonical(_CHAN["name"], aliases_raw)
    except Exception:  # noqa: BLE001 — a broken alias sheet ≠ no row
        canonical = _CHAN["name"]
    hit = KWC.get(_CHAN["name"], saturday, aliases=aliases_raw)
    if hit is not None:
        _CHAN_WEEKLY_CACHE[key] = hit
        logfn("    Chan weekly comparison: from week cache")
        return hit
    if page is None:
        return None
    try:
        logfn(f"    Chan weekly comparison: extra data-only pull "
              f"({canonical})")
        # _CHAN as-is: pull_office_week resolves the spelling itself through
        # _find_owner_and_impersonate(name, aliases_raw), exactly as
        # weekly_knock_dispositions/run.py hands it over.
        rows, cols = P.pull_office_week(page, _CHAN, aliases_raw,
                                        monday, saturday)
        if not rows:
            return None
        KWC.put(_CHAN["name"], saturday, rows, cols, aliases=aliases_raw)
        _CHAN_WEEKLY_CACHE[key] = (rows, cols)
        return rows, cols
    except Exception as e:  # noqa: BLE001 — a nicety, never the section
        logfn(f"    ⚠ Chan weekly comparison pull failed ({type(e).__name__}: "
              f"{str(e)[:120]}) — summary omits the teal row")
        return None


def _chan_daily_rows(page, captured_daily: list, aliases_raw,
                     target: dt.date, *, logfn=print) -> Optional[list]:
    """Chan Park's yesterday rows for the summary's teal comparison row —
    cheapest source first: (1) this captain's own loop, when Chan is one of
    its owners; (2) the per-process cache, filled by an earlier captain in
    the same build; (3) ONE extra data-only impersonated pull inside the
    already-open session. (1) and (3) both fill the cache, which is what
    holds the whole build to at most one Chan pull. None = unavailable — the
    summary simply omits the teal row (logged, never fatal, never cached so
    the next captain retries)."""
    from automations.focus_office_att.aliases import (
        _norm_name, alias_to_canonical)
    from automations.weekly_knock_dispositions.offices import CHAN as _CHAN
    key = target.isoformat()
    chan_norm = _norm_name(_CHAN["name"])
    for _d, cfg, rows in captured_daily:
        if _norm_name(cfg.get("name", "")) == chan_norm:
            _CHAN_DAILY_CACHE[key] = rows
            return rows
    if key in _CHAN_DAILY_CACHE:
        return _CHAN_DAILY_CACHE[key]
    try:
        from automations.rashad_metrics import knocks_pull as KP
        try:
            canonical = alias_to_canonical(_CHAN["name"], aliases_raw)
        except Exception:  # noqa: BLE001 — a broken alias sheet ≠ no row
            canonical = _CHAN["name"]
        logfn(f"    Chan comparison: extra data-only pull ({canonical})")
        _t, rows = KP.pull_office_on_page(page, canonical, aliases_raw,
                                          target)
        _CHAN_DAILY_CACHE[key] = rows
        return rows
    except Exception as e:  # noqa: BLE001 — a nicety, never the section
        logfn(f"    ⚠ Chan comparison pull failed ({type(e).__name__}: "
              f"{str(e)[:120]}) — daily summary omits the teal row")
        return None


# ---------------------------------------------------------------------------
# capture — both sections, one roster lookup, one ownerville session
# ---------------------------------------------------------------------------

class _ReusedDaily(Exception):
    """This owner's daily board came off disk — skip the pull, keep the loop."""


def _owner_png(root: Path, display: str, stem: str, stamp: dt.date) -> Path:
    """Where one owner's board for `stamp` lands — the SAME path the render
    helpers write to, derived once so reuse and capture can never disagree."""
    return Path(root) / _slug(display) / f"{stem}_{stamp.isoformat()}.png"


def _owner_rows_file(png: Path) -> Path:
    """The pull's rows, parked next to the board they drew.

    The PNG alone is enough to re-show one owner's board, but NOT enough to
    rebuild the captainship SUMMARY, which aggregates every owner's rows —
    and, since it carries the pull's SCHEMA, it is also what says whether the
    board beside it still matches the columns the board draws today
    (_weekly_rows_are_current). A weekly PNG without one is re-pulled."""
    return png.parent / f"rows_{png.stem}.json"


def _read_rows(png: Path):
    try:
        f = _owner_rows_file(png)
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    except Exception:  # noqa: BLE001 — a bad sidecar = pull-quality summary
        return None


def _write_rows(png: Path, payload) -> None:
    try:
        _owner_rows_file(png).write_text(json.dumps(payload), encoding="utf-8")
    except Exception:  # noqa: BLE001 — best effort, never fails a capture
        pass


def _weekly_rows_are_current(prev) -> bool:
    """Can this on-disk weekly capture still fill TODAY's board?

    Only when it was written by a build whose pull carried the same fields the
    board now draws — the SAME test knock_week_cache.get() applies to its own
    entries, and for the same reason ("a miss costs one pull; a stale hit costs
    a wrong board"). The sidecar records it by carrying that module's SCHEMA.

    Why this exists: Sunday 2026-08-30's boards were drawn BEFORE
    pull_office_week started carrying per-day doors, Total Leads Knocked and
    the Time-Tracker day list. The week cache correctly refused those rows the
    next morning (schema 5) — but Monday's build never asked it, because the
    per-owner PNG reuse above sits in FRONT of the cache and had no such test.
    So the captainship summary drew every column added that afternoon blank
    (Leads, Knocks, Avg Doors / Day, Mon–Fri Hrs Knocking, the three Saturday
    ones) down every ICD row, while Chan Park's teal line — the one row that
    goes through the cache — drew complete. Eve caught it 2026-08-31.

    An unstamped sidecar is an OLDER build's by definition, so it fails too:
    the PNG beside it was drawn from the same short rows and re-showing it
    would put the same blank columns in front of the same reader."""
    from automations.shared import knock_week_cache as KWC
    if not isinstance(prev, dict):
        return False
    try:
        return int(prev.get("schema") or 0) >= KWC.SCHEMA
    except (TypeError, ValueError):
        return False


def _manifest_path(render_dir, captain_key: str, target: dt.date,
                   saturday: dt.date) -> Path:
    """One file per captain per DAY — the daily target and the week's Saturday
    both ride the name, so yesterday's manifest can never satisfy today's run
    and a Monday's can never satisfy a Tuesday's."""
    return (Path(render_dir) / f"knocks_manifest_{captain_key}_"
            f"{target.isoformat()}_{saturday.isoformat()}.json")


def _save_manifest(render_dir, captain_key: str, target: dt.date,
                   saturday: dt.date, wanted, out: dict, errors: dict,
                   logfn=print) -> None:
    """Record what this pull produced so a later build today can skip it.

    Best-effort: a manifest that fails to write costs a re-pull, never a
    wrong board."""
    try:
        payload = {
            "kinds": sorted(wanted),
            "items": {k: [[lab, (str(p) if p else None)]
                          for lab, p in out.get(k, [])] for k in wanted},
            "errors": {k: v for k, v in errors.items()
                       if k.split(":", 1)[0] in wanted},
        }
        p = _manifest_path(render_dir, captain_key, target, saturday)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        logfn(f"    ⚠ knocks manifest not saved: {type(e).__name__}: {e}")


def _load_manifest(render_dir, captain_key: str, target: dt.date,
                   saturday: dt.date, wanted, require_labels=()):
    """Today's capture for this captain, or None to pull it fresh.

    Refuses the manifest unless it covers EVERY kind this run wants (a
    daily-only Tuesday capture must not satisfy Monday's weekly section) and
    every PNG it names is still on disk — /tmp is swept, and half a section is
    worse than a slow one."""
    p = _manifest_path(render_dir, captain_key, target, saturday)
    try:
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        if not set(wanted).issubset(set(data.get("kinds") or [])):
            return None
        items = {}
        for kind in wanted:
            pairs = []
            for lab, path in data["items"][kind]:
                if path is None:
                    pairs.append((lab, None))
                    continue
                png = Path(path)
                if not png.exists() or png.stat().st_size == 0:
                    return None
                pairs.append((lab, png))
            items[kind] = pairs
        # A board added to the roster after this capture ran (an
        # extra-campaign owner, 2026-10-20) would otherwise never be pulled
        # today. Labels may carry an "— ⚠ INCOMPLETE" suffix.
        have = [lab for ps in items.values() for lab, _p in ps]
        for need in require_labels or ():
            if not any(lab == need or lab.startswith(need + " —")
                       for lab in have):
                return None
        return {"items": items, "errors": data.get("errors") or {}}
    except Exception:  # noqa: BLE001 — an unreadable manifest = pull fresh
        return None


def capture_sections(captain, today: dt.date, render_dir, *,
                     want_daily: bool = True, want_weekly: bool = True,
                     reuse: bool = True, drop_owners=None,
                     logfn=print, errors: Optional[dict] = None,
                     roster_out: Optional[list] = None) -> dict:
    """Both knock sections' images for `captain`, sharing ONE roster lookup
    and ONE ownerville session (run.py passes want_* from sections_on(today),
    so the weekly work simply doesn't happen Tue–Sat).

    Returns {"daily_knocks": […], "knock_dispo": […]} — each the
    [(title, png_path_or_None), …] shape email_build renders, summary board
    first, then the owners in roster order (empty when not wanted). A None
    path means that board could not be built; the reason sits in
    errors["<kind>:<title>"] and renders as that item's pending note. A
    roster/session-level failure records errors["<kind>"] for each wanted
    kind instead. Never raises for a single owner — mirror of the wkd
    runner's per-office try/except."""
    errors = {} if errors is None else errors
    out = {"daily_knocks": [], "knock_dispo": []}
    if not (want_daily or want_weekly):
        return out
    wanted = [k for k, w in (("daily_knocks", want_daily),
                             ("knock_dispo", want_weekly)) if w]

    monday, saturday, we_sunday = week_window(today)
    target = daily_target(today)
    if want_daily:
        logfn(f"  daily knocks boards: {target} ({captain.key})")
    if want_weekly:
        logfn(f"  knock dispo boards: {monday} → {saturday} ({captain.key})")

    try:
        names = owner_names(captain.key)
    except Exception as e:  # noqa: BLE001 — no roster = no section, not no draft
        logfn(f"  ⚠ captainship roster lookup failed: {type(e).__name__}: {e}")
        for k in wanted:
            errors[k] = f"{type(e).__name__}: {e}"
        return out
    if not names:
        for k in wanted:
            errors[k] = ("the captainship's Sales Board block has no "
                         "owner rows")
        return out
    logfn(f"    {len(names)} owner(s): {', '.join(names)}")
    # Hand the roster back to the caller rather than make it ask the Sales Board
    # for the same rows again — knocks_audit needs exactly this list to spot an
    # owner who came back as neither a board nor a note, and a second read per
    # captain is how section 1 lost its Sheets quota once already.
    # Extra-campaign boards (Chan's Quantum Fiber, 2026-10-20) ride the same
    # roster under their own label. Aliases load here only when there are any.
    extra_aliases = None
    extra_pairs: List[Tuple[str, dict]] = []
    from automations.captainship_drafts import config as _xcfg
    if (getattr(_xcfg, "EXTRA_CAMPAIGN_KNOCK_OWNERS", {}) or {}).get(captain.key):
        from automations.focus_office_att.aliases import load_aliases as _la
        extra_aliases = _la()
        extra_pairs = extra_campaign_pairs(captain.key, extra_aliases,
                                           logfn=logfn)
        if extra_pairs:
            logfn(f"    + {len(extra_pairs)} extra-campaign board(s): "
                  f"{', '.join(l for l, _c in extra_pairs)}")
    extra_labels = {l for l, _c in extra_pairs}
    if roster_out is not None:
        roster_out.extend(names)
        roster_out.extend(l for l, _c in extra_pairs)

    # Already captured today? Then this whole function is a no-op. THE reason
    # this exists (Eve 2026-08-24): the pull is ~2h — one ownerville session,
    # every ICD impersonated, scraped and un-impersonated in single file,
    # because impersonation is per-account server state and cannot be
    # parallelised. On 2026-08-24 that 2h sat between Eve and every other job
    # on the mini, and the day's second build paid it all over again for
    # images that were already on disk.
    #
    # The manifest is what makes reuse honest: labels (INCOMPLETE suffix and
    # all) and the errors map come back exactly as the pull left them, so a
    # reused build renders the same notes as the original — never a blank
    # board wearing a fresh face.
    # reuse=False (run.py --fresh-knocks) skips it: the manifest keys on the
    # DATE alone, so after a board's layout changes a same-day rebuild would
    # otherwise re-ship the morning's PNGs and look like the change never
    # landed (the "Talk To's per Rep" column, 2026-08-25).
    #
    # reuse also gates the PER-OWNER png reuse further down, which it did NOT
    # until 2026-08-25: skipping only the manifest still walked into each
    # owner's already-drawn board and shipped it, so --fresh-knocks re-pulled
    # nothing it could find on disk and a layout change stayed invisible for
    # the rest of the day — the exact symptom the flag exists to cure (the
    # "DAILY TOTAL KNOCKS" title). Same-day only: the filenames carry the
    # date, so tomorrow's run redraws regardless.
    cached = (_load_manifest(render_dir, captain.key, target, saturday, wanted,
                             require_labels=extra_labels)
              if reuse else None)
    if not reuse:
        logfn("    (--fresh-knocks) re-pulling; today's capture not reused")
    if cached is not None:
        for kind in wanted:
            out[kind] = cached["items"][kind]
        errors.update(cached["errors"])
        logfn(f"    ✓ reusing today's capture from {render_dir} "
              f"(no ownerville session needed)")
        return out

    from automations.focus_office_att.aliases import load_aliases
    aliases_raw = extra_aliases if extra_aliases is not None else load_aliases()
    try:
        aliases_map = dict(aliases_raw)
    except Exception:  # noqa: BLE001
        aliases_map = {}
    flavor = getattr(captain, "flavor", "")
    pairs = owner_cfgs(names, aliases_raw, nds=flavor == "nds",
                       b2b=flavor == "b2b")
    # B2B (Carlos's weekly, 2026-09-28): no apps source and no Chan line —
    # Chan is fiber, and his totals over a B2B grid compare nothing.
    no_apps = bool(pairs) and all(c.get("apps_source") == "none"
                                  for _d, c in pairs)
    # After no_apps on purpose: these boards carry no apps, the captain's do.
    pairs = pairs + extra_pairs

    # §1's login-free Sales Board renderer holds a LIVE sync playwright in this
    # thread, and a second sync start in the same thread dies with "you are
    # using Playwright Sync API inside the asyncio loop" — the exact failure
    # that silently killed every §2 Tableau shot until _tableau_shots learned
    # to close first. Same medicine here, best-effort: costs one browser
    # relaunch for the next captain's §1, buys a session that can open at all.
    #
    # This has to come BEFORE the PSS crosstab, not just before the ownerville
    # session: the crosstab download starts its own sync playwright too, so
    # closing after it meant the download never got the chance — every weekly
    # board came out with blank apps columns on 2026-08-24, the section's first
    # day, and the error read like a Tableau problem.
    try:
        from automations.captainship_drafts import sheet_render
        sheet_render.close_renderer()
    except Exception:  # noqa: BLE001
        pass

    # The org-wide rep-level PSS crosstab, ONCE PER PROCESS: _pss_crosstab
    # caches it across the captains this run builds (it used to be one download
    # per captain). BOTH sections read it since Raf's
    # "Total Apps" ask (2026-08-26): the weekly board sums Mon–Sat, the daily
    # board reads the single weekday column for `target`. One download covers
    # both because they are the same Mon–Sun week by construction — week_window
    # and daily_target both hang off yesterday, so week_ending(target) IS
    # we_sunday. Failure = apps columns blank / absent, boards flagged
    # INCOMPLETE in their sub-heading — fill-but-flag, never a dead section.
    from automations.weekly_knock_dispositions import apps as A
    pss_path = None if no_apps else _pss_crosstab(we_sunday, logfn=logfn)
    # NDS captainships read the NDS workbook's apps as well (owner_cfgs). Only
    # downloaded when this captain actually has such an owner.
    nds_path = (_nds_crosstab(today, logfn=logfn)
                if any(c.get("apps_source") == "nds" for _d, c in pairs)
                else None)
    # The daily board wants ONE weekday column out of that crosstab. Read it
    # once per office below; a crosstab that doesn't carry the day at all
    # (a period-boundary week, a view that stops at Saturday) is logged ONCE
    # and turns the column off rather than repeating itself per owner.
    daily_day = A.day_name(target)
    daily_apps_off = False

    from automations.weekly_knock_dispositions import board as B  # noqa: F401
    from automations.weekly_knock_dispositions import pull as P
    from automations.total_knocks import render as knocks_render
    from automations.shared import knock_week_cache as KWC
    from automations.shared.tableau_patchright import ownerville_session

    # SESSION ECONOMY, honestly bounded: the week cache can make every weekly
    # pull free, but it can NOT make the session unnecessary here. want_daily
    # is True on both days this section runs (run.py's sections_on gates the
    # weekly section to Sun+Mon; the daily one runs every day), and the daily
    # knocks pulls are deliberately un-cached — they're one day, cheap, and
    # change intraday. So on every real build there is daily work for the
    # session regardless, and the browser opens either way. Deferring the
    # session open for the weekly-only `capture()` entry point would mean
    # restructuring the loop that owns the per-owner error isolation, for a
    # path nothing schedules — not worth the risk. Left as-is on purpose.

    out_daily: List[Tuple[str, Optional[Path]]] = out["daily_knocks"]
    out_weekly: List[Tuple[str, Optional[Path]]] = out["knock_dispo"]
    # Owners already answered per kind (board OR pending) — what the
    # session-failure sweep below checks, kept separate from the label in
    # `out` because a weekly label can carry an INCOMPLETE suffix.
    done_daily: set = set()
    done_weekly: set = set()
    # Owners the totals SPEAK FOR: a board, a reused board, or a real zero.
    # An office we could not reach (no Office Access yet, a dead session) is
    # absent here, and that gap is what the summary's "(N of M ICDs)" label
    # reports. Kept apart from done_* — that one means "answered per kind,
    # don't sweep it as a session casualty", which a FAILED owner satisfies
    # too.
    answered_daily: set = set()
    answered_weekly: set = set()
    # Owners left OUT of the email entirely because we have no Office Access
    # to them yet. Eve 2026-08-25: "esas 12 oficinas no las vamos a incluir por
    # ahora aunque hayamos pedido los accesos" — the twelve pending requests
    # were turning each captain's knock section into a wall of grey notes about
    # offices nobody can act on from the email. They stay in the LOG and in the
    # summary board's "(N of M ICDs)" label, which is what keeps the totals
    # honest; what they lose is a sub-heading of their own.
    gapped_daily: List[str] = []
    gapped_weekly: List[str] = []
    # Owners dropped ON PURPOSE (see dropped_owners) — same treatment as a
    # gap, its own reason. Kept as separate lists so the log never files a
    # deliberate exclusion under "waiting on Office Access".
    dropped: set = dropped_owners(drop_owners)
    dropped_daily: List[str] = []
    dropped_weekly: List[str] = []
    # Everything each summary needs, kept as pulled.
    captured_daily: List[tuple] = []    # (display, cfg, rows, apps|None)
    captured_weekly: List[tuple] = []   # (display, ov_rows, apps, dispo_cols)
    chan_rows: Optional[list] = None
    chan_apps_by_rep: Optional[dict] = None   # Chan's {rep: apps} for the day
    chan_apps: Optional[int] = None           # …and its total, for the summary
    chan_weekly: Optional[tuple] = None       # (ov_rows, dispo_cols) for the week
    chan_weekly_apps: Optional[dict] = None   # Chan's {rep: apps} for the week
    # Set when a board was reused from disk WITHOUT its rows sidecar (drawn
    # before the sidecar existed). That owner's own board is intact; only the
    # captainship SUMMARY loses their line, and it says so rather than showing
    # a total that silently misses an office.
    daily_partial = False
    def _day_apps(cfg: dict):
        """(apps, complete) for one owner's DAILY board: the D2D count, plus
        the NDS workbook's count for an NDS captainship's owner (owner_cfgs).
        `complete` is False when a source this owner reads was unavailable —
        that board carries INCOMPLETE; apps is None only when NOTHING came
        down."""
        if cfg.get("apps_source") == "none":
            return None, True          # B2B: no sales source, not a failure
        d2d = _d2d_day_apps(cfg["pss_owner"])
        complete = d2d is not None
        if cfg.get("apps_source") != "nds":
            return d2d, complete
        nds = None
        if nds_path is not None:
            try:
                nds = A.nds_rep_apps_for_owner(
                    nds_path, cfg["pss_owner"], aliases_map,
                    week_ending(target), days=[daily_day])
            except Exception as e:  # noqa: BLE001
                logfn(f"    ⚠ NDS apps for {cfg['pss_owner']}: "
                      f"{type(e).__name__}: {str(e)[:160]}")
        return merge_apps(d2d, nds), complete and nds is not None

    def _d2d_day_apps(pss_owner: str):
        """That office's {rep: apps} for `target`, or None when unavailable.
        A missing weekday column is a crosstab-wide fact, so it turns the
        column off for the whole build after ONE log line; a per-owner failure
        (owner absent from the crosstab is NOT one — that's an empty dict)
        only costs that owner's column."""
        nonlocal daily_apps_off
        if not pss_owner or pss_path is None or daily_apps_off:
            return None
        try:
            return A.rep_apps_for_owner(pss_path, pss_owner, aliases_map,
                                        days=[daily_day])
        except Exception as e:  # noqa: BLE001
            if "column" in str(e).lower():
                daily_apps_off = True
                logfn(f"  ⚠ PSS crosstab has no {daily_day} column — daily "
                      "boards ship without Total Apps, flagged INCOMPLETE")
            else:
                logfn(f"    ⚠ apps for {pss_owner}: {type(e).__name__}: "
                      f"{str(e)[:120]}")
            return None

    daily_root = Path(render_dir) / f"daily_knocks_{captain.key}"
    weekly_root = Path(render_dir) / f"knock_dispo_{captain.key}"
    try:
        with ownerville_session(verbose=True, profile_dir=PROFILE_DIR) as page:
            # Chan's rows FIRST, because every owner's board carries them as
            # its comparison line — they have to exist before the first board
            # is drawn, not after the loop like when only the summary used
            # them. Costs nothing extra across a build: _CHAN_DAILY_CACHE is
            # per-process, so the first captain pays the one pull and the
            # other five read it.
            from automations.weekly_knock_dispositions.offices import (
                CHAN as CHAN_CFG)
            from automations.focus_office_att.aliases import _norm_name as _nn
            _CHAN_CFG = CHAN_CFG
            if want_weekly and not no_apps:
                # Same reasoning as the daily line below — the summary needs
                # it and the ladder inside makes it at most one pull per
                # build, usually none (Sunday's cache / Monday's hit).
                chan_weekly = _chan_weekly_rows(page, [], aliases_raw,
                                                monday, saturday, logfn=logfn)
                if chan_weekly and pss_path is not None:
                    try:
                        chan_weekly_apps = A.rep_apps_for_owner(
                            pss_path, _CHAN_CFG["pss_owner"], aliases_map)
                    except Exception as e:  # noqa: BLE001 — apps ≠ the row
                        logfn(f"    ⚠ Chan weekly apps: {type(e).__name__}: "
                              f"{str(e)[:120]}")
            if want_daily and not no_apps:
                chan_rows = _chan_daily_rows(page, [], aliases_raw, target,
                                             logfn=logfn)
                if chan_rows:
                    from automations.weekly_knock_dispositions.offices import (
                        CHAN as _CHAN)
                    _c_rows, chan_apps_by_rep, chan_apps = daily_apps_for_board(
                        chan_rows, _d2d_day_apps(_CHAN["name"]))
            for display, cfg in pairs:
                if _nn(display) in dropped:
                    # Skipped BEFORE the pull, not after it fails: the point is
                    # to stop asking for a board we already know does not
                    # render, and each attempt costs three navigations.
                    for _kind, _out, _drop, _done, _ans in (
                            ("daily_knocks", out_daily, dropped_daily,
                             done_daily, answered_daily),
                            ("knock_dispo", out_weekly, dropped_weekly,
                             done_weekly, answered_weekly)):
                        if _kind not in wanted:
                            continue
                        errors[f"{_kind}:{display}"] = NO_DATA_MARK + DROP_NOTE
                        _drop.append(display)
                        _done.add(display)
                        _ans.add(display)
                    logfn(f"    · dropped {display}: excluded on purpose")
                    continue
                if want_daily:
                    try:
                        # ALREADY DRAWN TODAY? Reuse it. Per OWNER, not per
                        # captain: on 2026-08-24 a rebuild had to re-pull all
                        # ~50 owner-slots to fix the handful that had failed,
                        # and the run that succeeded for the other forty had
                        # left their boards right here on disk.
                        done_png = _owner_png(daily_root, display,
                                              "total_knocks", target)
                        if (reuse and done_png.exists()
                                and done_png.stat().st_size):
                            out_daily.append((display, done_png))
                            prev = _read_rows(done_png)
                            if prev is not None:
                                # A sidecar written before the Total Apps
                                # column was a plain list of rows; that ICD's
                                # apps cell simply stays blank rather than
                                # forcing a re-pull.
                                p_rows, p_apps = ((prev, None)
                                                  if isinstance(prev, list)
                                                  else (prev.get("rows") or [],
                                                        prev.get("apps")))
                                captured_daily.append((display, cfg, p_rows,
                                                       p_apps))
                            else:
                                daily_partial = True
                            logfn(f"    · daily {display}: reusing "
                                  f"{done_png.name}")
                            done_daily.add(display)
                            answered_daily.add(display)
                            if not want_weekly:
                                continue
                            raise _ReusedDaily
                        rows = _daily_rows_for_owner(page, cfg, aliases_raw,
                                                     target)
                        if not rows:
                            # Visible absence, never a blank board (standing
                            # rule): the email says so under this owner.
                            errors[f"daily_knocks:{display}"] = (
                                NO_DATA_MARK + "no knocks recorded yesterday")
                            out_daily.append((display, None))
                            answered_daily.add(display)
                        else:
                            day_apps, apps_complete = _day_apps(cfg)
                            board_rows, apps_by_rep, apps_n = (
                                daily_apps_for_board(rows, day_apps))
                            # Columns follow the rows' shape (house / wireless
                            # / gaps-only) — see render_owner_daily_board.
                            png = render_owner_daily_board(
                                target, rows, board_rows,
                                daily_root / _slug(display), display,
                                extra_totals=compare_totals_for(
                                    display, chan_rows, chan_apps_by_rep),
                                apps=apps_by_rep)
                            # INCOMPLETE rides the sub-heading label, same as
                            # the weekly board's: the board is real, one
                            # column of it is missing, and the reader has to
                            # be told which — including when only ONE of an
                            # NDS owner's two apps sources came down.
                            out_daily.append((display if ((apps_by_rep is not None
                                                           or no_apps
                                                           or cfg.get("apps_source")
                                                           == "none")
                                                          and apps_complete)
                                              else f"{display} — ⚠ INCOMPLETE: "
                                                   "apps unavailable", png))
                            # captured_daily keeps the OWNERVILLE rows, not the
                            # rendered ones: the summary divides talk-tos by
                            # rep count, and a sales-only rep who never knocked
                            # must not dilute that denominator.
                            captured_daily.append((display, cfg, rows, apps_n))
                            _write_rows(png, {"rows": rows, "apps": apps_n})
                            answered_daily.add(display)
                            logfn(f"    ✓ daily {display}: {len(rows)} "
                                  f"rep(s) → {png.name}")
                    except _ReusedDaily:
                        pass          # reused above; the weekly half follows
                    except Exception as e:  # noqa: BLE001 — one owner ≠ section
                        logfn(f"    ✗ daily {display}: {type(e).__name__}: "
                              f"{str(e)[:ERR_NOTE_MAX]}")
                        errors[f"daily_knocks:{display}"] = _owner_error_note(e)
                        if is_access_gap(e):
                            gapped_daily.append(display)
                        else:
                            out_daily.append((display, None))
                    done_daily.add(display)
                if want_weekly:
                    try:
                        # Board already drawn today? Same reuse as the daily
                        # half — and it saves more, because a weekly pull is
                        # ~12 ownerville round-trips against the daily's one.
                        done_png = _owner_png(weekly_root, display,
                                              "weekly_knock_dispositions",
                                              saturday)
                        on_disk = (reuse and done_png.exists()
                                   and done_png.stat().st_size)
                        prev = _read_rows(done_png) if on_disk else None
                        if on_disk and _weekly_rows_are_current(prev):
                            out_weekly.append((display, done_png))
                            logfn(f"    · weekly {display}: reusing "
                                  f"{done_png.name}")
                            captured_weekly.append(
                                (display, prev.get("ov_rows") or [],
                                 prev.get("apps"),
                                 prev.get("dispo_cols") or []))
                            done_weekly.add(display)
                            answered_weekly.add(display)
                            continue
                        if on_disk:
                            # Drawn by a build whose pull carried fewer fields
                            # than this board draws — see
                            # _weekly_rows_are_current. Falls through to the
                            # week cache (which refuses the same rows) and
                            # then to a live pull, so the columns fill instead
                            # of the reader being shown a blank one.
                            logfn(f"    ↻ weekly {display}: board on disk "
                                  "predates the current pull fields — "
                                  "re-pulling")
                        # Shared week cache (shared/knock_week_cache.py): the
                        # completed Mon–Sat week is frozen, and Sunday's
                        # weekly_knock_dispositions run + MONDAY's re-build of
                        # this very section ask for the exact same window. A
                        # hit skips the ~12 ownerville round-trips entirely
                        # and is NOT a failure — it falls through to the same
                        # render below with the same (ov_rows, dispo_cols)
                        # shape. A miss just pulls, exactly as before, and the
                        # per-owner try/except around all of it is untouched.
                        # (An EMPTY pull is never cached — see that module:
                        # an owner with no rows is usually a failed
                        # impersonation, and must be retried, not frozen in.)
                        # B2B skips the READ: weeks cached before 2026-09-28
                        # summed B2B talk-tos with the house rule. It still
                        # writes, so Monday's re-show reads its own pull.
                        hit = (None if cfg.get("apps_source") == "none"
                               else KWC.get(cfg["name"], saturday,
                                            aliases=aliases_raw))
                        if hit is not None:
                            ov_rows, dispo_cols = hit
                            logfn(f"    ↺ weekly {display}: from week cache")
                        else:
                            ov_rows, dispo_cols = P.pull_office_week(
                                page, cfg, aliases_raw, monday, saturday)
                            # cfg "key": an extra-campaign board
                            # (extra_campaign_pairs) must not overwrite the
                            # same owner's normal-campaign week.
                            KWC.put(cfg.get("key") or cfg["name"], saturday,
                                    ov_rows, dispo_cols, aliases=aliases_raw)
                        office_apps = (
                            A.rep_apps_for_owner(pss_path, cfg["pss_owner"],
                                                 aliases_map)
                            if pss_path is not None
                            and cfg.get("apps_source") != "none" else None)
                        week_apps_complete = (pss_path is not None
                                              or cfg.get("apps_source")
                                              == "none")
                        if cfg.get("apps_source") == "nds":
                            # NDS captainship: the NDS workbook's count on top
                            # of the D2D one (owner_cfgs).
                            nds_week = None
                            if nds_path is not None:
                                try:
                                    nds_week = A.nds_rep_apps_for_owner(
                                        nds_path, cfg["pss_owner"],
                                        aliases_map, we_sunday)
                                except Exception as e:  # noqa: BLE001
                                    logfn(f"    ⚠ NDS weekly apps for "
                                          f"{cfg['pss_owner']}: "
                                          f"{type(e).__name__}: "
                                          f"{str(e)[:160]}")
                            office_apps = merge_apps(office_apps, nds_week)
                            week_apps_complete = (week_apps_complete
                                                  and nds_week is not None)
                        office_apps = A.add_tmobile_sales(ov_rows, office_apps)
                        if not ov_rows and not office_apps:
                            # Visible absence, never a blank board (standing
                            # rule): the email says so under this owner.
                            errors[f"knock_dispo:{display}"] = (
                                NO_DATA_MARK
                                + "no knocks or sales recorded this week")
                            out_weekly.append((display, None))
                            done_weekly.add(display)
                            answered_weekly.add(display)
                            continue
                        gaps_only = B.is_gaps_only(ov_rows)
                        rows = B.compute_rows(ov_rows, office_apps, dispo_cols)
                        # Chan's totals ride the TOP of EVERY owner's weekly
                        # board, not just the captainship summary (Raf
                        # 2026-08-30: "make sure chan's numbers are at the top
                        # of this weekly disposition summary report. For mine
                        # and everyone elses" — everyone else's BOARD, which is
                        # what the metrics-thread copies have carried all along
                        # and these did not). The daily boards next to them
                        # already do it via compare_totals_for; this is the
                        # weekly half catching up.
                        n_top = 0
                        if (chan_weekly and not gaps_only
                                and _nn(display) != _nn(CHAN_CFG["name"])):
                            # index 0: ABOVE this owner's own TOTALS row
                            # (Megan 2026-08-30, "under chan's row").
                            rows.insert(0, B.totals_row(
                                chan_weekly[0], chan_weekly_apps, dispo_cols,
                                label=f"{CHAN_CFG['name'].upper()} TOTALS"))
                            n_top = 1
                        # office=display puts the owner's name in the image
                        # title — many owners share one email, so every board
                        # must say whose it is (unlike the Metrics-thread
                        # post, where the channel already does).
                        png = B.render(display, monday, saturday, rows,
                                       weekly_root / _slug(display),
                                       dispo_cols, gaps_only=gaps_only,
                                       n_totals=1, n_compare_top=n_top,
                                       no_apps=no_apps)
                        # INCOMPLETE flag rides the display name so it lands
                        # in the sub-heading next to the board it qualifies.
                        label = (display if week_apps_complete
                                 else f"{display} — ⚠ INCOMPLETE: apps "
                                      "unavailable")
                        out_weekly.append((label, png))
                        captured_weekly.append((display, ov_rows, office_apps,
                                                dispo_cols))
                        # ov_rows only — the office's own reps. The Chan row
                        # is drawn ON the board, it is not this office's data,
                        # and a reuse that folded it in would double-count him
                        # into the captainship totals.
                        _write_rows(png, {"ov_rows": ov_rows,
                                          "apps": office_apps,
                                          "dispo_cols": dispo_cols,
                                          # What tomorrow's reuse checks.
                                          "schema": KWC.SCHEMA})
                        answered_weekly.add(display)
                        logfn(f"    ✓ weekly {display}: {len(ov_rows)} "
                              f"rep(s) → {png.name}")
                    except Exception as e:  # noqa: BLE001 — one owner ≠ section
                        logfn(f"    ✗ weekly {display}: {type(e).__name__}: "
                              f"{str(e)[:ERR_NOTE_MAX]}")
                        errors[f"knock_dispo:{display}"] = _owner_error_note(e)
                        if is_access_gap(e):
                            gapped_weekly.append(display)
                        else:
                            out_weekly.append((display, None))
                    done_weekly.add(display)
    except Exception as e:  # noqa: BLE001 — the session itself never opened
        logfn(f"  ⚠ ownerville session failed: {type(e).__name__}: "
              f"{str(e)[:ERR_NOTE_MAX]}")
        reason = (f"ownerville session failed: {type(e).__name__}: "
                  f"{str(e)[:ERR_NOTE_MAX]}")
        for kind, done, out_list in (
                ("daily_knocks", done_daily, out_daily),
                ("knock_dispo", done_weekly, out_weekly)):
            if kind not in wanted:
                continue
            errors[kind] = reason
            for display, _cfg in pairs:
                if display not in done:
                    errors.setdefault(f"{kind}:{display}",
                                      "ownerville session failed before this "
                                      "owner's pull")
                    out_list.append((display, None))

    # Raf's email reply 2026-08-23 ("1 report of each ICD's averages so the
    # captain can look at one report for his whole captainship") + Megan
    # ("put this combined overall view before the individual ones"): ONE
    # summary board FIRST — each owner as a single row of their week's
    # totals/averages (the same totals-row math their own board's bottom row
    # shows), with a CAPTAINSHIP TOTALS row under them. Built from the data
    # already pulled above — zero extra pulls; an owner whose pull failed has
    # no row here (their pending note below says why).
    wsummary_png = (weekly_root / "summary"
                    / f"knock_dispo_summary_{saturday.isoformat()}.png")
    # Extra-campaign boards stay OUT of the captainship summaries: another
    # campaign's knocks don't add into this one's totals or ICD count.
    if extra_labels:
        captured_daily = [c for c in captured_daily if c[0] not in extra_labels]
        captured_weekly = [c for c in captured_weekly
                           if c[0] not in extra_labels]
        answered_daily = {d for d in answered_daily if d not in extra_labels}
        answered_weekly = {d for d in answered_weekly
                           if d not in extra_labels}
        pairs = [p for p in pairs if p[0] not in extra_labels]
    if not captured_weekly and want_weekly and wsummary_png.exists():
        # Same reasoning as the daily summary above: reuse the board
        # the earlier run drew instead of showing none.
        out_weekly.insert(0, ("Captainship Summary", wsummary_png))
    if captured_weekly:
        try:
            from automations.weekly_knock_dispositions.board import (
                APPS_COLUMNS, COMPARE_ROW_BG, THEME_PLUM, drop_columns,
                headers_for, totals_row)
            from automations.focus_office_att.aliases import (
                _norm_name as _nn)
            from automations.weekly_knock_dispositions.offices import (
                CHAN as _CHAN)
            common_cols = next(
                (c for _d, _r, _a, c in captured_weekly if c), [])
            sum_rows = [totals_row(r, a, common_cols, label=d)
                        for d, r, a, _c in captured_weekly]
            all_rows = [rec for _d, r, _a, _c in captured_weekly for rec in r]
            merged_apps: dict = {}
            has_apps = False
            for _d, _r, a, _c in captured_weekly:
                if a:
                    has_apps = True
                    merged_apps.update(a)
            # CAPTAINSHIP TOTALS leads the summary, matching the per-owner
            # boards' new order (Megan 2026-08-30).
            sum_rows.insert(0, totals_row(
                all_rows, merged_apps if has_apps else None, common_cols,
                label=totals_label(len(answered_weekly), len(pairs))))
            # Chan Park's line, teal, at the TOP (Raf 2026-08-30: "make sure
            # chan's numbers are at the top of this weekly disposition summary
            # report. For mine and everyone elses"). Skipped on a captainship
            # that already lists him as an owner — a comparison line identical
            # to a row three inches above it reads like he was counted twice.
            n_top = 0
            if chan_weekly and not any(_nn(d) == _nn(_CHAN["name"])
                                       for d, _r, _a, _c in captured_weekly):
                _c_rows, _ = chan_weekly
                # Summed against the HOST board's column list, like every
                # other comparison row: his own live columns could differ and
                # the row has to stay aligned under these headers.
                sum_rows.insert(0, totals_row(
                    _c_rows, chan_weekly_apps, common_cols,
                    label=f"{_CHAN['name'].upper()} TOTALS"))
                n_top = 1
            span = (f"{monday.strftime('%b')} {monday.day} – "
                    f"{saturday.strftime('%b')} {saturday.day}, "
                    f"{saturday.year}")
            sum_hdr = headers_for(common_cols)
            if no_apps:
                sum_hdr, sum_rows = drop_columns(sum_hdr, sum_rows,
                                                 APPS_COLUMNS)
            png = knocks_render._draw(
                sum_hdr, sum_rows,
                f"CAPTAINSHIP SUMMARY — {span}", THEME_PLUM,
                weekly_root / "summary"
                / f"knock_dispo_summary_{saturday.isoformat()}.png",
                name_col=1, wrap_headers=True,
                # CAPTAINSHIP TOTALS plum, then Chan teal — one block, on top.
                highlight_first_row=1 + n_top,
                top_row_colors=[COMPARE_ROW_BG] * n_top
                + [THEME_PLUM["header_bg"]],
                highlight_last_row=0)
            out_weekly.insert(0, ("Captainship Summary", png))
            logfn(f"    ✓ captainship summary: {len(captured_weekly)} "
                  "owner row(s)")
        except Exception as e:  # noqa: BLE001 — summary ≠ the section
            errors["knock_dispo:Captainship Summary"] = (
                f"{type(e).__name__}: {str(e)[:ERR_NOTE_MAX]}")
            out_weekly.insert(0, ("Captainship Summary", None))
            logfn(f"    ✗ captainship summary: {type(e).__name__}: "
                  f"{str(e)[:160]}")

    # The daily counterpart (Megan: "a daily overall and then each ICD broken
    # out below it") — one row per ICD, teal Chan comparison row, plum
    # CAPTAINSHIP TOTALS. Same zero-extra-pulls economy (Chan's extra pull,
    # when it happened at all, happened once inside the session above).
    summary_png = (daily_root / "summary"
                   / f"daily_knocks_summary_{target.isoformat()}.png")
    if not captured_daily and want_daily and summary_png.exists():
        # Every owner came off disk and none carried rows, so there is nothing
        # to re-aggregate — but the summary this run would have drawn is
        # already sitting there from the run that drew them. Show that one
        # rather than dropping the board.
        out_daily.insert(0, (f"Daily Summary — {target.strftime('%b')} "
                             f"{target.day}", summary_png))
    if captured_daily:
        summary_label = f"Daily Summary — {target.strftime('%b')} {target.day}"
        try:
            png = render_daily_summary(captured_daily, target,
                                       daily_root / "summary",
                                       chan_rows=chan_rows,
                                       roster_n=len(pairs),
                                       n_covered=len(answered_daily),
                                       chan_apps=chan_apps,
                                       captain=captain, no_apps=no_apps)
            out_daily.insert(0, (summary_label + (
                " — ⚠ INCOMPLETE: some ICDs reused from an earlier run"
                if daily_partial else ""), png))
            logfn(f"    ✓ daily summary: {len(captured_daily)} ICD row(s)")
        except Exception as e:  # noqa: BLE001 — summary ≠ the section
            errors[f"daily_knocks:{summary_label}"] = (
                f"{type(e).__name__}: {str(e)[:ERR_NOTE_MAX]}")
            out_daily.insert(0, (summary_label, None))
            logfn(f"    ✗ daily summary: {type(e).__name__}: {str(e)[:160]}")
    # A captainship where EVERY office is still waiting on Office Access ends
    # up with nothing to show. email_build reads an empty list as "the roster or
    # the session died" and renders the yellow pending note — which carries
    # PENDING_MARK and would hold that captain's whole email, the exact trap
    # this partial mode exists to avoid. So say what actually happened, in grey.
    for kind, out_list, gapped, drop in (
            ("daily_knocks", out_daily, gapped_daily, dropped_daily),
            ("knock_dispo", out_weekly, gapped_weekly, dropped_weekly)):
        if kind in wanted and not out_list and (gapped or drop):
            bits = []
            if gapped:
                bits.append(f"{len(gapped)} still waiting on ownerville "
                            "Office Access")
            if drop:
                bits.append(f"{len(drop)} excluded on purpose")
            errors[kind] = (
                NO_DATA_MARK + "no office in this captainship has a board to "
                "show — " + ", ".join(bits))

    # Written LAST, so it only ever describes a finished pull: a run that dies
    # mid-session leaves no manifest and the next build pulls properly instead
    # of inheriting half a captainship.
    for kind, gapped in (("daily_knocks", gapped_daily),
                         ("knock_dispo", gapped_weekly)):
        if kind in wanted and gapped:
            logfn(f"    · {kind}: {len(gapped)} owner(s) left OUT of the email "
                  f"(no Office Access): {', '.join(gapped)}")
    for kind, drop in (("daily_knocks", dropped_daily),
                       ("knock_dispo", dropped_weekly)):
        if kind in wanted and drop:
            logfn(f"    · {kind}: {len(drop)} owner(s) DROPPED on purpose: "
                  f"{', '.join(drop)}")

    _save_manifest(render_dir, captain.key, target, saturday, wanted,
                   out, errors, logfn=logfn)
    return out


def capture(captain, today: dt.date, render_dir,
            *, logfn=print, errors: Optional[dict] = None
            ) -> List[Tuple[str, Optional[Path]]]:
    """The weekly boards alone — the original entry point, kept so a caller
    (or a scoped rerun) can still build just the Sunday section. run.py goes
    through capture_sections instead, which shares the roster lookup and the
    ownerville session between both sections."""
    return capture_sections(captain, today, render_dir, want_daily=False,
                            want_weekly=True, logfn=logfn,
                            errors=errors)["knock_dispo"]
