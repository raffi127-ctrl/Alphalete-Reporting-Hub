"""Combined runner for the Owners Metrics Report churn tabs.

Phase 1 (Fiber): pulls Wayne / Starr Rodenhurst / Chan Park /
Tony Chavez / Sahil Multani — one Tableau patchright session, five
Crosstab downloads, five sheet fills. Sheet-only (no Slack post).
All five tabs share the same column / section layout (CHURN TIERS at
rows 1-3, captain name at row 7, sections from row 8 with
0-30 / 30 / 60 / 90 buckets).

Phases 2 (B2B) and 3 (NDS) plug in as additional REPORTS entries
when megan sends those URLs.

  python -m automations.owners_metrics_churn.run
  python -m automations.owners_metrics_churn.run --force-insert
  python -m automations.owners_metrics_churn.run --dry-run
  python -m automations.owners_metrics_churn.run --skip-download
  python -m automations.owners_metrics_churn.run --only wayne
  python -m automations.owners_metrics_churn.run --only wayne,starr
  python -m automations.owners_metrics_churn.run --only wireless

Fiber WIRELESS (added 2026-07-28): the same five fiber captains also get their
WIRELESS churn on 'Wireless Churn - <captain> (ATT Fiber)' tabs in the same
workbook. Tableau has no per-captain wireless custom views, so all five share
ONE org-wide pull (AUTOMATION-WirelessChurn, Churn View = Wireless Churn View)
that is sliced per captainship in Python on the `Captain's Bonus Teams` column,
with the Captainship Avg recomputed from the sliced owners.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

from automations.shared.tableau_patchright import (
    tableau_session, download_crosstab_patchright)
from automations.owners_metrics_churn import pull, fill
from automations.shared import captainship_pins as _pins
from automations.shared import churn_mix_guard as _mix
from automations.new_internet_churn import pull as _ni_pull
from automations.focus_office_att.aliases import load_aliases, alias_to_canonical


def _reconcile(sections: dict, parsed: dict, *, logfn=print) -> dict:
    """Re-point a pulled name with no row onto the row the tab ALREADY has,
    when 'ICD Aliases' says the two spellings are one person.

    Delegates to `new_internet_churn.fill.reconcile_parsed_to_roster` — the
    shared guard against a REVERSED alias row (canonical typed as the
    ownerville variant, 'Carlos Hidalgo' → 'Carlos Hidalgo TX', 2026-07-31).
    A reversed row makes `_apply_aliases` rename every pulled name to a
    spelling the tab has never used, which breaks the tab two ways at once: a
    GHOST row is inserted and takes the day's numbers while the real row
    freezes.

    Called HERE, before detect_went_dark, and not only from inside
    insert_missing_reps: the runner decides went-dark FIRST, so a reconcile
    that happens later still leaves the run flagged INCOMPLETE for a rep whose
    row did in fact fill. That's how Carlos Hidalgo (B2B) held the report
    INCOMPLETE on 2026-07-31 after the alias row had already been corrected.

    Resolved lazily via getattr so this module keeps running against a checkout
    that predates the shared helper.
    """
    fn = getattr(fill, "reconcile_parsed_to_roster", None)
    if fn is None:
        return {}
    return fn(sections, parsed, logfn=logfn) or {}


def _apply_aliases(parsed: dict, aliases: dict) -> dict:
    """Post-process a parsed dict: map every rep name through the
    aliases sheet so the runner's downstream matching against the
    destination tab uses the canonical sheet-tab name.

    If two parsed names collapse to the same canonical (e.g. both
    'Mohammad' and 'Mohammed' map to 'Mohammad Altom'), merge their
    period slots. Megan 2026-05-29: 'Mohammed Altom' (sheet) vs
    'Mohammad Altom' (Tableau) created a duplicate insert on
    Khalil's NDS tab — wiring the alias dict here prevents it.
    """
    if not aliases:
        return parsed
    new_reps: dict = {}
    for name, periods in parsed.get("reps", {}).items():
        canonical = alias_to_canonical(name, aliases)
        if canonical in new_reps:
            # Merge same-period slots if both spellings carried data.
            for p, slot in periods.items():
                new_reps[canonical].setdefault(p, {}).update(slot)
        else:
            new_reps[canonical] = periods
    parsed["reps"] = new_reps
    return parsed


def _drop_aliased_present(went_dark: dict, parsed: dict, aliases: dict) -> dict:
    """Drop went-dark rows that are just a stale alias of a rep who IS filling.

    `parsed["reps"]` is already alias-canonicalized, so its keys are the
    canonical names present in today's pull. A dark row carries the tab's RAW
    display label (e.g. "Blue Mendoza"); resolve it through the same aliases and,
    if the canonical it points to is present, the rep isn't dark — she's filling
    under her correct name and this is an orphaned duplicate row (a cleanup, not
    a missing-data finding). Returns went_dark with those names removed; a period
    that empties out is dropped."""
    if not went_dark or not aliases:
        return went_dark
    present_canon = {alias_to_canonical(nm, aliases).lower()
                     for nm in parsed.get("reps", {})}
    out: dict = {}
    for period, names in went_dark.items():
        keep = [n for n in names
                if alias_to_canonical(n, aliases).lower() not in present_canon]
        if keep:
            out[period] = keep
    return out


REPORTS = [
    # (slug, label, fetch_fn, open_ws_fn, csv_filename, parse_fn, periods)
    # ----- ATT Fiber (Phase 1) -----
    ("wayne", "Wayne (ATT Fiber)",
     pull.fetch_fiber_wayne, fill.open_ws_fiber_wayne,
     "owners_fiber_wayne.csv", pull.parse, pull.PERIODS),
    ("starr", "Starr Rodenhurst (ATT Fiber)",
     pull.fetch_fiber_starr, fill.open_ws_fiber_starr,
     "owners_fiber_starr.csv", pull.parse, pull.PERIODS),
    ("chan", "Chan Park (ATT Fiber)",
     pull.fetch_fiber_chan, fill.open_ws_fiber_chan,
     "owners_fiber_chan.csv", pull.parse, pull.PERIODS),
    ("tony", "Tony Chavez (ATT Fiber)",
     pull.fetch_fiber_tony, fill.open_ws_fiber_tony,
     "owners_fiber_tony.csv", pull.parse, pull.PERIODS),
    ("sahil", "Sahil Multani (ATT Fiber)",
     pull.fetch_fiber_sahil, fill.open_ws_fiber_sahil,
     "owners_fiber_sahil.csv", pull.parse, pull.PERIODS),
    ("pat", "Pat Thompson (ATT Fiber)",
     pull.fetch_fiber_pat, fill.open_ws_fiber_pat,
     "owners_fiber_pat.csv", pull.parse, pull.PERIODS),
    ("jess", "Jess Lieberman (ATT Fiber)",
     pull.fetch_fiber_jess, fill.open_ws_fiber_jess,
     "owners_fiber_jess.csv", pull.parse, pull.PERIODS),
    # ----- ATT Fiber WIRELESS (2026-07-28) -----
    # Same five captains, their 'Wireless Churn - … (ATT Fiber)' tabs. All five
    # share ONE org-wide pull (fetch_fiber_wireless_org caches per process) and
    # are sliced apart in Python by the Captain's Bonus Teams column, because
    # Tableau has no per-captain WIRELESS custom views.
    ("wayne-wl", "Wayne (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_wayne,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("wayne"),
     pull.PERIODS),
    ("starr-wl", "Starr Rodenhurst (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_starr,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("starr"),
     pull.PERIODS),
    ("chan-wl", "Chan Park (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_chan,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("chan"),
     pull.PERIODS),
    ("tony-wl", "Tony Chavez (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_tony,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("tony"),
     pull.PERIODS),
    ("sahil-wl", "Sahil Multani (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_sahil,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("sahil"),
     pull.PERIODS),
    # Pat y Jess (2026-09-02). Solo el wireless: comparten el mismo pull
    # org-wide y se cortan por equipo. Sus tabs de NEW INTERNET existen pero
    # no se pueden llenar hasta que haya una vista custom de Tableau por
    # capitan, como la que tienen los otros cinco.
    ("pat-wl", "Pat Thompson (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_pat,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("pat"),
     pull.PERIODS),
    ("jess-wl", "Jess Lieberman (ATT Fiber) — Wireless",
     pull.fetch_fiber_wireless_org, fill.open_ws_wl_jess,
     "owners_fiber_wireless_org.csv", pull.make_wireless_parser("jess"),
     pull.PERIODS),
    # ----- B2B (Phase 2) -----
    # Carlos RETIRED 2026-10-20 (Eve): his captainship dissolved (his mail of
    # 10/18; "Carlos's Team" left Tableau's filter 10/14) and his box came off
    # the Org Sales Board, which is the roster this pull was cut to. His tab
    # stays as it was. To bring him back: restore this entry —
    # ("carlos", "Carlos Hidalgo (B2B)", pull.fetch_b2b_carlos,
    #  fill.open_ws_b2b_carlos, "owners_b2b_carlos.csv",
    #  pull.make_b2b_board_roster_parser("Carlos"), pull.B2B_PERIODS) —
    # and a CARLOS' CAPTAIN TEAM box on the board.
    ("eveliz", "Eveliz Wright (B2B)",
     pull.fetch_b2b_eveliz, fill.open_ws_b2b_eveliz,
     "owners_b2b_eveliz.csv", pull.parse_b2b, pull.B2B_PERIODS),
    # Luis RETIRED 2026-11-03: no longer a captain (Carlos, 11/3; "Luis's Team"
    # left Tableau's filter). His tab stays as it was. To bring him back: restore
    # ("luis", "Luis Salazar (B2B)", pull.fetch_b2b_luis, fill.open_ws_b2b_luis,
    #  "owners_b2b_luis.csv", pull.make_b2b_board_roster_parser("Luis"),
    #  pull.B2B_PERIODS).
    # Atef RETIRED 2026-10-28: no longer a captain (Carlos by mail, 10/27 —
    # see captainship_drafts 845acefe). His tab stays as it was. To bring him
    # back: restore this entry —
    # ("atef", "Atef Choudhury (B2B)", pull.fetch_b2b_atef,
    #  fill.open_ws_b2b_atef, "owners_b2b_atef.csv",
    #  pull.make_b2b_board_roster_parser("Atef"), pull.B2B_PERIODS) —
    # and the 'atef-nds' entry below.
    # Luke Baldwin (2026-10-01): no own view yet, so the all-teams wireless view
    # cut to the owners on his Org Sales Board block. No block yet → this tab
    # is skipped and flagged; the others fill as usual.
    ("luke", "Luke Baldwin (B2B)",
     pull.fetch_b2b_luke, fill.open_ws_b2b_luke,
     "owners_b2b_luke.csv", pull.make_b2b_board_roster_parser("Luke"),
     pull.B2B_PERIODS),
    # Blake Welle (2026-11-03, Rafael): same recipe as Luke.
    ("blake", "Blake Welle (B2B)",
     pull.fetch_b2b_blake, fill.open_ws_b2b_blake,
     "owners_b2b_blake.csv", pull.make_b2b_board_roster_parser("Blake"),
     pull.B2B_PERIODS),
    # Jamis Garay (2026-12-14, Eve): same recipe, his own board block.
    ("jamis", "Jamis Garay (B2B)",
     pull.fetch_b2b_jamis, fill.open_ws_b2b_jamis,
     "owners_b2b_jamis.csv", pull.make_b2b_board_roster_parser("Jamis"),
     pull.B2B_PERIODS),
    # ----- NDS (Phase 3) -----
    ("khalil", "Khalil Mansour (NDS)",
     pull.fetch_nds_khalil, fill.open_ws_nds_khalil,
     "owners_nds_khalil.csv", pull.parse_nds, pull.NDS_PERIODS),
    ("colten", "Colten Wright (NDS)",
     pull.fetch_nds_colten, fill.open_ws_nds_colten,
     "owners_nds_colten.csv", pull.parse_nds, pull.NDS_PERIODS),
    ("jairo", "Jairo Ruiz (NDS)",
     pull.fetch_nds_jairo, fill.open_ws_nds_jairo,
     "owners_nds_jairo.csv", pull.parse_nds, pull.NDS_PERIODS),
    # Dana Iverson, 2026-12-08 (Rafael/Eve): base CHURNRATES view filtered by
    # URL to "Dana's Team" (no saved custom view); the parser refuses a file
    # that ignored the filter.
    ("dana", "Dana Iverson (NDS)",
     pull.fetch_nds_dana, fill.open_ws_nds_dana,
     "owners_nds_dana.csv", pull.make_nds_team_parser("Dana"), pull.NDS_PERIODS),
    # Atef's NDS tab RETIRED 2026-10-28 with his B2B one (see above). To bring
    # it back: ("atef-nds", "Atef Choudhury (NDS)", pull.fetch_nds_atef,
    #  fill.open_ws_nds_atef, "owners_nds_atef.csv",
    #  pull.make_nds_board_roster_parser("Atef"), pull.NDS_PERIODS).
]


# Parsed all-teams churn view per program, pulled at most ONCE per run (reset each
# process). Reps who moved captainships are backfilled from here so their old
# captain's tab keeps filling instead of silently going dark.
_ALLTEAMS_PARSE_CACHE: dict = {}
# program -> did this run's all-teams backfill pull actually LOAD reps. Set by
# _backfill_moved_owners. False means the pull flaked to empty after every retry,
# so a rep left went-dark for that program can't be judged gone — a re-run usually
# refills her. True means the pull loaded fine, so a still-dark rep is genuinely
# absent from the view (a real Tableau filter/rename). Drives which remediation
# the run-manifest shows: re-run vs. fix the Tableau view.
_ALLTEAMS_PULL_OK: dict = {}
# The all-teams backfill crosstab is as flake-prone as any Tableau download; retry
# it so a transient flake doesn't falsely flag a moved rep as gone.
BACKFILL_PULL_TRIES = 3


def _program_of(parse_fn) -> str:
    """Map a REPORTS parse_fn to its program key for the all-teams source lookup."""
    # A parser built by a factory carries its program as an attribute — it is
    # not any of the module-level functions below, so identity comparison would
    # silently fall through to "fiber" and backfill from the wrong view.
    tagged = getattr(parse_fn, "program", None)
    if tagged:
        return tagged
    if parse_fn is pull.parse_b2b:
        return "b2b"
    if parse_fn is pull.parse_nds:
        return "nds"
    if getattr(parse_fn, "is_wireless", False):
        # Fiber WIRELESS parsers are per-captain closures, not a single shared
        # function, so they carry a flag instead of being compared by identity.
        # They must NOT fall through to "fiber": that would backfill a dark
        # wireless rep from the NEW INTERNET all-teams view and print her NI
        # churn on a wireless tab.
        return "fiber_wireless"
    return "fiber"


def _export_is_wireless(csv_path: Path) -> bool:
    """True when a churn crosstab export is the Wireless Churn View: its color
    column is '30-60 Color Churn (Wireless)' (NI: '... (copy)'). See
    new_internet_churn.pull.parse."""
    try:
        with open(csv_path, "r", encoding="utf-16-le") as f:
            header = f.readline()
    except (OSError, UnicodeError):
        return False
    return "Color Churn (Wireless)" in header


def _backfill_moved_owners(program: str, dark_names: list, aliases: dict) -> dict:
    """Return {display_name: periods} for went-dark owners found in the program's
    all-teams churn view — reps who moved SFDC captainships but are still on their
    old captain's sheet tab. Pulls the all-teams view at most once per run (cached).
    Empty when the program has no all-teams source wired or the owner is absent
    everywhere (genuinely gone → stays flagged)."""
    src = pull.ALLTEAMS_CHURN_SOURCE.get(program)
    if not src or not dark_names:
        return {}
    url, worksheet, parse_fn = src
    if program not in _ALLTEAMS_PARSE_CACHE:
        out = Path(tempfile.gettempdir()) / f"owners_{program}_allteams.csv"
        # RETRY the backfill pull: this all-teams crosstab is a second Tableau
        # download and just as flake-prone as the rest (needs 2-3 tries). A single
        # flake here used to silently drop a MOVED rep — she'd stay went-dark and
        # the run flagged INCOMPLETE even though her data was right there in the
        # all-teams view (Max Powell, moved Luis→Alex's team, 2026-07-09). Retry so
        # a transient flake no longer falsely flags a moved rep.
        parsed_all = {"reps": {}}
        for _try in range(1, BACKFILL_PULL_TRIES + 1):
            try:
                print(f"  ↻ pulling {program} all-teams churn (try {_try}/"
                      f"{BACKFILL_PULL_TRIES}) to backfill moved rep(s): "
                      f"{', '.join(dark_names)}")
                download_crosstab_patchright(url, worksheet, out, verbose=False)
                if program == "fiber" and _export_is_wireless(out):
                    # NI backfill que vino con la vista Wireless (Touati, 10/6-10/8):
                    # mejor la fila en blanco + went-dark que números de otra métrica.
                    print("  ⚠ fiber all-teams churn came back as the WIRELESS "
                          "view — not backfilling from it")
                    parsed_all = {"reps": {}}
                    break
                parsed_all = _apply_aliases(parse_fn(out), aliases)
                if parsed_all.get("reps"):
                    break   # got names — good pull, stop retrying
            except Exception as e:  # noqa: BLE001 — backfill is best-effort
                print(f"  (all-teams backfill pull try {_try} failed: "
                      f"{type(e).__name__}: {str(e).splitlines()[0][:80]})")
        _ALLTEAMS_PARSE_CACHE[program] = parsed_all
    allreps = _ALLTEAMS_PARSE_CACHE[program].get("reps", {})
    # Record whether the pull loaded so the manifest can tell a transient
    # backfill-pull flake (re-run clears it) apart from a rep genuinely gone
    # from the view (needs a Tableau fix). Empty reps here = all retries flaked.
    _ALLTEAMS_PULL_OK[program] = bool(allreps)
    low = {k.lower(): k for k in allreps}
    got: dict = {}
    for nm in dark_names:
        k = low.get(nm.lower())
        # Only accept a real hit — a name present with an actual pct somewhere.
        if k and any(isinstance(v, dict) and v.get("pct")
                     for v in allreps[k].values()):
            got[nm] = allreps[k]
    return got


def _wireless_mixed_slugs(parsed_by_slug: dict) -> set:
    """NI slugs whose captainship total is their '-wl' twin's in disguise —
    the NI view is serving the wireless numbers (see shared.churn_mix_guard).
    Needs both pulls in the same run; a lone NI or WL run can't be checked."""
    out = set()
    for slug, parsed in parsed_by_slug.items():
        twin = parsed_by_slug.get(f"{slug}-wl")
        if slug.endswith("-wl") or twin is None:
            continue
        if _mix.looks_like_wireless(parsed.get("office_total"),
                                    twin.get("office_total")):
            out.add(slug)
    return out


def _run_fill_phase(label: str, open_ws_fn, parsed: dict, periods: tuple,
                    today: dt.date, args, program: str = "fiber",
                    aliases: dict | None = None, slug: str = "") -> dict:
    """Fill one tab. Returns {period: [went_dark_rep, ...]} — reps on the tab +
    recently active but absent from today's pull (empty dict = clean)."""
    print(f"\n--- {label}: parse + fill ---")
    office = parsed["office_total"]
    reps = parsed["reps"]
    print(f"  ICDs with data: {len(reps)}")
    for p in periods:
        odata = office.get(p, {})
        units = pull.fmt_units(odata)
        print(f"    Captainship Avg {p:>4}-day: {odata.get('pct', '-'):>8}  "
              f"({units or '-'})")

    ws = open_ws_fn()
    sections = fill.find_sections(ws)
    for p, sect in sections.items():
        print(f"    {p:>4}-day: header row {sect['header_row']}, "
              f"{len(sect['rep_rows'])} existing ICDs")
    # An ICD on TWO rows in one section is invisible to the fill — only the
    # last row is written, the other shows a frozen value the daily B+C insert
    # copies forward. Report it; deleting a row stays a human call.
    if fill.warn_duplicate_rep_rows:
        fill.warn_duplicate_rep_rows(sections, ws.title)
    # Rows with values but no name in col A (ghosts) — see warn_nameless_data_rows.
    if fill.warn_nameless_data_rows:
        fill.warn_nameless_data_rows(sections, ws.title)

    # Read the grid ONCE and reuse it for the reconcile + both went-dark
    # checks below — nothing writes in between, so re-fetching only burns a
    # Sheets call.
    tab_values = ws.get_all_values()

    # A pulled name with no row that 'ICD Aliases' ties to a row the tab DOES
    # have is the same person under a second spelling — re-point it onto the
    # existing row FIRST. insert_missing_reps runs this too, but that's after
    # the went-dark verdict below, so on its own it fills the row correctly and
    # still leaves the run flagged INCOMPLETE (Carlos Hidalgo B2B, 2026-07-31).
    try:
        _reconcile(sections, parsed, logfn=print)
    except Exception as e:  # noqa: BLE001 — a guard must never break the fill
        print(f"  (roster reconcile skipped: {type(e).__name__}: {str(e)[:80]})")

    # Detect reps that WENT DARK — read the tab BEFORE inserting today's column
    # (so the recent-history columns + rep_rows indices are still valid). A rep on
    # the roster + recently active, but missing from today's pull, means she was
    # dropped from the Tableau view's filter or renamed past the alias (the
    # Eveliz-Roca case). Surfaced so the run flags INCOMPLETE, not a silent DONE.
    went_dark: dict = {}
    try:
        went_dark = fill.detect_went_dark(tab_values, sections, parsed)
        # An old-label row whose canonical (alias-resolved) name is ALREADY
        # filling under its correct name isn't dark — it's the same rep under a
        # stale label. E.g. a "Blue Mendoza" row left over after the rep was
        # aliased to "Audrey Mendoza": the pull relabels her data to Audrey, that
        # row fills, and the orphaned Blue row would otherwise flag went-dark
        # every run forever. The stale duplicate row is a cleanup, not a
        # missing-data finding — so don't flag it (and don't waste a backfill
        # pull chasing a rep who's already filling).
        went_dark = _drop_aliased_present(went_dark, parsed, aliases)
        # A rep who is really on this captainship but sells nothing THIS source
        # measures is absent from every pull of it, forever — blank rows that
        # match the source. Left in, the went-dark heuristic re-fires every
        # morning until their last numbers age out of the tab's recent window,
        # holding the report INCOMPLETE and the captain's draft back from the
        # send. Keyed by the FULL slug (the '-wl' wireless tabs are a different
        # source from the NI ones), and done here — before the backfill — so it
        # also saves an all-teams pull that could never find them.
        went_dark = _pins.drop_expected_absent(went_dark, slug, logfn=print)
        if went_dark:
            for p, names in went_dark.items():
                print(f"  ⚠ {p}-day WENT DARK (on tab + recent data, absent from "
                      f"today's pull): {', '.join(names)}")
    except Exception as e:  # noqa: BLE001 — detection must never break the fill
        print(f"  (went-dark detection skipped: {type(e).__name__}: {str(e)[:80]})")

    # A rep who WENT DARK because she moved captainships (still on THIS captain's
    # tab, but no longer returned by his SFDC-team pull) is backfilled from the
    # program's all-teams churn view so her row keeps filling — reps change teams
    # routinely (Megan 2026-07-09). Only reps genuinely absent everywhere (gone
    # from all teams) stay dark and get flagged as before.
    if went_dark:
        dark_names = sorted({n for names in went_dark.values() for n in names})
        backfilled = _backfill_moved_owners(program, dark_names, aliases or {})
        for nm, periods_data in backfilled.items():
            parsed["reps"][nm] = periods_data
            print(f"  ↳ backfilled {nm} from {program} all-teams churn "
                  f"(moved captainships — kept on this tab)")
        # An ADOPTED rep (captainship_pins.ADOPTED — Tableau still files them
        # under another captain) is not in this captain's Tableau Total row
        # either, so the tab's "Captainship Avg" would name them in a rep row
        # and leave them out of the average right above it. Churn is the one
        # metric where that is fixable exactly: the view exports the disconnect
        # count and the activation count per owner, so the captainship rate is
        # sum(num)/sum(denom) — an arithmetic identity, never an average of
        # averages. Recomputed only when every rep in the slice carries both
        # counts; otherwise Tableau's own total is left alone.
        adopted_back = [nm for nm in backfilled if _pins.adopted_from(slug, nm)]
        if adopted_back:
            recomputed = _ni_pull._recompute_office_total(parsed.get("reps", {}))
            if recomputed:
                was = {k: v.get("pct") for k, v in (parsed.get("office_total") or {}).items()}
                parsed["office_total"] = recomputed
                now = {k: v.get("pct") for k, v in recomputed.items()}
                print(f"  ↺ Captainship Avg recomputed to include adopted "
                      f"{', '.join(sorted(adopted_back))}: {was} -> {now}")
        if backfilled:
            # Re-detect: backfilled reps are now present in `parsed`, so they
            # clear. Re-apply _drop_aliased_present too — a raw re-detect puts
            # the stale-label rows straight back and undoes the filter above.
            went_dark = _pins.drop_expected_absent(
                _drop_aliased_present(
                    fill.detect_went_dark(tab_values, sections, parsed),
                    parsed, aliases),
                slug, logfn=print)

    already_filled = fill.today_already_filled(ws, sections, today)
    skip_insert = already_filled and not args.force_insert
    if skip_insert:
        print(f"  ⚠ '{fill._date_label(today)}' already in B+C — skipping "
              f"COLUMN insert (idempotent). insert_missing_reps + "
              f"write_today + cleanup still run so today's values get "
              f"refreshed from the latest pull.")
    # insert_missing_reps runs EVERY run, including same-day refreshes
    # (Megan 2026-06-04): a row that goes missing after the day's first
    # fill (Jairo Ruiz 60-day / Drew Tepper 90-day, deleted in a manual
    # dup cleanup) was never re-created because the insert only ran on
    # the first run of the day.
    added = fill.insert_missing_reps(ws, sections, parsed,
                                     dry_run=args.dry_run, logfn=print)
    if added:
        for p, names in added.items():
            print(f"  + {p}-day: added {len(names)} new ICD(s): "
                  f"{names[:5]}" + (" …" if len(names) > 5 else ""))
    else:
        print("  (no new ICDs to add)")
    if not skip_insert:
        if args.dry_run:
            print("  (dry-run, skipping column insert + merge)")
        else:
            fill.insert_two_cols_at_b(ws, sections)
            fill._merge_section_headers(ws, sections)

    print(f"  Write today ({fill._date_label(today)})...")
    summary = fill.write_today(ws, sections, today, parsed,
                               dry_run=args.dry_run, logfn=print)
    for p, s in summary.items():
        unmatched_str = (f", {len(s['unmatched'])} unmatched"
                         if s['unmatched'] else "")
        print(f"    {p:>4}-day: {s['filled']} filled{unmatched_str}")

    # Cleanup pipeline — same order as Captainship + Local Office.
    fill.unhide_all_rep_rows(ws, sections,
                             dry_run=args.dry_run, logfn=print)
    fill.sort_sections_via_sortrange(ws, sections,
                                     dry_run=args.dry_run, logfn=print)
    fill.apply_pct_direct_colors(ws, sections, parsed,
                                 dry_run=args.dry_run, logfn=print)
    fill.apply_units_white_override(ws, sections,
                                    dry_run=args.dry_run, logfn=print)
    hide_actions = fill.hide_blanks_today(ws, sections,
                                          dry_run=args.dry_run, logfn=print)
    if isinstance(hide_actions, dict) and "hidden" in hide_actions:
        print(f"  Hidden: {len(hide_actions['hidden'])}   "
              f"Unhidden: {len(hide_actions['unhidden'])}")
    fill.clear_empty_cell_backgrounds(ws, sections,
                                      dry_run=args.dry_run, logfn=print)
    fill.apply_rep_row_borders(ws, sections,
                               dry_run=args.dry_run, logfn=print)
    # hide_after_5_zero_pulls REMOVED (Megan 2026-06-04 visibility
    # rule): 0% is data — show the rep. Only reps with NO pct this
    # bucket stay hidden (hide_blanks_today).
    return went_dark


# Shorthand groups for --only, so nobody has to type five slugs.
# ("7-year-old-simple": one obvious word per set of tabs.)
ONLY_GROUPS = {
    "wireless": ["wayne-wl", "starr-wl", "chan-wl", "tony-wl", "sahil-wl"],
    "fiber":    ["wayne", "starr", "chan", "tony", "sahil"],
    "b2b":      ["eveliz", "luke", "blake", "jamis"],
    "nds":      ["khalil", "colten", "jairo", "dana"],
}


def _parse_only(arg: str | None) -> set[str] | None:
    if not arg:
        return None
    out: set[str] = set()
    for s in arg.split(","):
        s = s.strip().lower()
        if not s:
            continue
        out.update(ONLY_GROUPS.get(s, [s]))
    return out or None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="owners_metrics_churn")
    ap.add_argument("--date", default=None,
                    help="Override today's date (YYYY-MM-DD).")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would happen, but don't write.")
    ap.add_argument("--skip-download", action="store_true",
                    help="Reuse cached Tableau CSVs in the temp dir.")
    ap.add_argument("--force-insert", action="store_true",
                    help="Insert a NEW B+C column even if today's date "
                         "label is already present.")
    ap.add_argument("--only", default=None,
                    help="Comma-separated slugs to run. Fiber: wayne, "
                         "starr, chan, tony, sahil. Fiber wireless: "
                         "wayne-wl, starr-wl, chan-wl, tony-wl, sahil-wl. "
                         "B2B: carlos, eveliz, luis. NDS: khalil, colten, "
                         "jairo. Group shorthands: fiber, wireless, b2b, nds. "
                         "Defaults to all.")
    args = ap.parse_args(argv)

    # HARVEST CUTOVER (Megan 2026-08-25, after Tableau flagged the account for
    # over-use). harvest_prime already pulls all 19 churn views into the dated
    # cache at order 8; this report runs at order 20 and was re-scraping every
    # one of them. Reading the cache instead removes the same bytes being pulled
    # twice -- once for the whole batch instead of once per report. 11 of this
    # report's 16 views are in that primed registry today; the other 5
    # (FIBER/NDS/B2B ALLTEAM, FIBER_ARON, FIBER_WIRELESS_ORG) aren't declared
    # yet and keep pulling live until they are.
    #
    # This cannot change a number. pull._dl only consults the cache, and
    # adapter.try_cache_view returns None -- falling straight through to the
    # live scrape -- on a miss, a checksum mismatch, a wrong-date entry, or ANY
    # error. loader.load_harvest hard-fails rather than serving stale data. The
    # worst case is that we pull live exactly as we do today.
    #
    # setdefault, not assignment: HARVEST_MODE=off in the environment still
    # wins, so a rollback needs no code change or deploy.
    os.environ.setdefault("HARVEST_MODE", "on")
    os.environ.setdefault("HARVEST_VERBOSE", "1")

    today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    only = _parse_only(args.only)
    selected = [r for r in REPORTS if only is None or r[0] in only]
    if not selected:
        print(f"No reports match --only={args.only}. "
              f"Valid slugs: {[r[0] for r in REPORTS]}")
        return 1

    print(f"=== Owners Metrics Churn — {today.isoformat()} "
          f"({'DRY-RUN' if args.dry_run else 'LIVE'}) ===")
    print(f"Reports: {[r[1] for r in selected]}")
    print(f"  harvest cache: {os.environ.get('HARVEST_MODE')} "
          f"(a miss falls back to a live pull)")

    # --- Phase 1: pull each CSV (shared Tableau session) ---
    csvs: dict = {}
    failed: list = []
    if args.skip_download:
        for slug, label, _fetch_fn, _open_ws_fn, csv_name, _parse_fn, _periods in selected:
            default = Path(tempfile.gettempdir()) / csv_name
            if not default.exists():
                print(f"  ⚠ --skip-download set but no cached CSV at {default}")
                return 1
            csvs[slug] = default
            print(f"  ✓ {label}: cached {default}")
    else:
        print(f"\nPhase 1: one Tableau session, {len(selected)} Crosstab pull(s)...")
        with tableau_session(verbose=False) as page:
            for slug, label, fetch_fn, _open_ws_fn, _csv_name, _parse_fn, _periods in selected:
                print(f"  → pulling {label}...")
                # Resilient: one captain's pull failing must NOT kill the rest.
                # The pull self-heals a transient flake via the shared retry in
                # download_crosstab_patchright; a genuinely corrupted view still
                # fails both attempts → skip + flag here (Eve glitch 2026-06-05).
                try:
                    csvs[slug] = fetch_fn(verbose=False, page=page)
                    print(f"    ✓ {csvs[slug]}")
                except Exception as e:
                    msg = str(e).splitlines()[0][:160]
                    print(f"    ⚠ {label}: pull FAILED — skipping (the rest "
                          f"continue). {msg}")
                    failed.append(label)

    # --- Phase 2: parse + fill each ---
    # Load aliases once per run — applied to every parser's output so
    # name-spelling drift between Tableau + the sheet (Mohammad vs
    # Mohammed Altom etc.) doesn't insert duplicate ICDs.
    print("\nPhase 2: fill destination tabs")
    aliases = load_aliases()
    if aliases:
        print(f"  Loaded {sum(len(v) for v in aliases.values())} aliases "
              f"({len(aliases)} canonical names).")

    # Parse every pull BEFORE filling any tab: the New Internet tab of a fiber
    # captain fills before his '-wl' tab, and the wireless-mix guard below
    # needs both totals side by side.
    parsed_by_slug: dict = {}
    for slug, label, _fetch_fn, _open_ws_fn, _csv_name, parse_fn, _periods in selected:
        if slug not in csvs:
            continue   # pull failed/skipped above — already flagged
        try:
            parsed_by_slug[slug] = parse_fn(csvs[slug])
        except Exception as e:  # noqa: BLE001 — one tab must not kill the rest
            print(f"  ⚠ {label}: parse FAILED — skipping (the rest continue). "
                  f"{str(e).splitlines()[0][:160]}")
            failed.append(label)

    # 2026-10-06: every fiber NEW INTERNET view came back with the WIRELESS
    # numbers (Pat NI 40/1,235 = Pat Wireless 40/1,235, denominators ~1/3 of the
    # day before) — the saved views' 'Churn View' parameter had flipped in
    # Tableau. The run wrote them into the NI tabs and only flagged two
    # wireless-less reps as went-dark. An NI total identical to the same
    # captain's wireless total is never real data: don't write it.
    wireless_mix = _wireless_mixed_slugs(parsed_by_slug)
    wireless_mix_labels: list = []
    for slug, label, *_ in selected:
        if slug in wireless_mix:
            print(f"  ⚠ {label}: New Internet pull matches the wireless "
                  f"pull ({slug}-wl) — the Tableau view is showing Wireless. "
                  f"NOT writing it.")
            failed.append(label)
            wireless_mix_labels.append(label)

    all_reps: set = set()
    went_dark_all: dict = {}      # {tab label: {period: [rep names]}}
    went_dark_program: dict = {}  # {tab label: program} — for the manifest remediation
    # One cached read of the 'Terminated ICDs' tab; always-False if it won't open.
    from automations.shared import terminated_icds as _ti
    _is_terminated = _ti.terminated_lookup()
    for slug, label, _fetch_fn, open_ws_fn, _csv_name, parse_fn, periods in selected:
        if slug not in parsed_by_slug or slug in wireless_mix:
            continue   # failed/skipped above — already flagged
        parsed = parsed_by_slug[slug]
        _raw_names = sorted(parsed.get("reps", {}).keys())
        parsed = _apply_aliases(parsed, aliases)
        _aliased_names = sorted(parsed.get("reps", {}).keys())
        # DIAGNOSTIC (--only runs): dump the raw + aliased rep names the pull
        # returned to the 'Inspect Out' sheet, so a Tableau rename the alias
        # doesn't cover (a rep silently dropping off) is visible off-machine.
        if args.only:
            try:
                import gspread as _gs
                from automations.recruiting_report import fill as _dbg
                from automations.day_orchestrator.mini_control import CONTROL_SHEET_ID
                _sh = _dbg._client().open_by_key(CONTROL_SHEET_ID)
                try:
                    _ws = _sh.worksheet("Inspect Out")
                except _gs.WorksheetNotFound:
                    _ws = _sh.add_worksheet(title="Inspect Out", rows=50, cols=4)
                _ws.clear()
                _ws.update([["slug", "n", "raw_names (from Tableau)",
                             "aliased_names (after alias)"],
                            [slug, str(len(_raw_names)),
                             ", ".join(_raw_names), ", ".join(_aliased_names)]], "A1")
                print(f"  (diag: dumped {len(_raw_names)} raw rep name(s) to Inspect Out)")
            except Exception as _e:  # noqa: BLE001 — diag must never fail the run
                print(f"  (diag dump failed: {type(_e).__name__}: {str(_e)[:80]})")
        # Reps Tableau still files under a captain they are NOT on come out
        # HERE, before the fill — `insert_missing_reps` adds a row for every
        # owner the pull returns, so a row deleted by hand grows straight back
        # the next morning. Keyed by captain, so the same name stays legitimate
        # on another captain's tab. See automations/shared/captainship_pins.py.
        #
        # The slug is the captain key ('colten', 'wayne'); the fiber WIRELESS
        # tabs carry a '-wl' suffix for the same captain, so it is stripped —
        # a pin has to cover both of that captain's tabs, not just his NI one.
        parsed["reps"] = _pins.drop_reps(parsed.get("reps", {}),
                                         slug.split("-")[0], logfn=print,
                                         where=label)
        # Terminated ICDs come out here too, for the same reason: the alert
        # below said "remove them", but a row deleted by hand grows straight
        # back while Tableau still lists the owner (Eric Martinez, Kimberly
        # Rodriguez, Melik El Jaiez, 2026-10-28).
        _gone = sorted(n for n in parsed.get("reps", {}) if _is_terminated(n))
        if _gone:
            print(f"  skipping terminated ICD(s) on {label}: {', '.join(_gone)}")
            parsed["reps"] = {n: v for n, v in parsed["reps"].items()
                              if n not in _gone}
        _prog = _program_of(parse_fn)
        _wd = _run_fill_phase(label, open_ws_fn, parsed, periods, today, args,
                              program=_prog, aliases=aliases, slug=slug)
        if _wd:
            went_dark_all[label] = _wd
            went_dark_program[label] = _prog
        all_reps.update(parsed.get("reps", {}).keys())

    # No Slack post — sheet-only (matches existing Captainship pattern).

    # Cross-reference filled reps against the 'Terminated ICDs' tab + ALERT the
    # runner about anyone terminated still on a tab (advisory — prints to the run
    # output + log, never removes a row). Folded into the manifest note below.
    _term_note = None
    if not args.dry_run and not args.only:
        try:
            from automations.shared import terminated_icds as _ti
            _hits, _flag = _ti.alert_terminated(
                sorted(all_reps), report_label="the Owners Metrics Churn tabs")
            if _hits:
                _term_note = ("terminated ICD(s) still on the report (remove them): "
                              + ", ".join(h["report_name"] for h in _hits))
        except Exception:  # noqa: BLE001 — advisory must never fail the run
            pass

    # A rep that WENT DARK (dropped off a SUCCESSFUL pull) makes the run
    # INCOMPLETE even though every captainship pulled — the Eveliz-Roca case
    # (removed from the view's filter / renamed past the alias). Without this the
    # run read a silent green DONE while her row quietly stopped filling.
    _dark_note = None
    if went_dark_all:
        _bits = []
        for _lbl, _per in went_dark_all.items():
            _names = sorted({n for _ns in _per.values() for n in _ns})
            _bits.append(f"{_lbl} — {', '.join(_names)}")
        _dark_note = ("rep(s) on the tab stopped filling (recently active but "
                      "absent from today's pull): " + "; ".join(_bits))

    # Standard failure manifest → powers the Hub's "Retry failed only" button
    # (re-pull just the failed captainships via --only) + the failure-help
    # callout (why/fix/link/message). Only on a FULL run — an --only run is
    # itself the retry and shouldn't rewrite the full-run failure list.
    if not args.dry_run and not args.only:
        try:
            from automations.shared import run_manifest as _rm
            if failed:
                _slug_by_label = {label: slug for slug, label, *_ in selected}
                _fslugs = [_slug_by_label[l] for l in failed if l in _slug_by_label]
                # A wireless-mix retry has to re-pull the '-wl' twin too, or
                # the guard has nothing to compare against and lets it through.
                _fslugs += [f"{_slug_by_label[l]}-wl" for l in wireless_mix_labels
                            if l in _slug_by_label]
                _mix_note = ("New Internet view(s) showing the WIRELESS numbers "
                             "— not written: " + ", ".join(wireless_mix_labels)
                             if wireless_mix_labels else None)
                _rm.write_manifest(
                    "owners-metrics-churn", failed=list(failed),
                    retry_args=(["--only", ",".join(_fslugs)] if _fslugs else []),
                    kind="captainship",
                    note=f"{len(failed)} captainship churn pull(s) failed."
                         + (f" ⚠ {_mix_note}" if _mix_note else "")
                         + (f" ⚠ {_dark_note}" if _dark_note else "")
                         + (f" ⚠ {_term_note}" if _term_note else ""),
                    remediation=_rm.make_remediation(
                        reason=_mix_note + ". Each one's captainship total "
                               "matches that captain's wireless total.",
                        fix="Not a flaky pull — a re-run alone will NOT fix it. "
                            "Open each captain's saved New Internet churn view "
                            "in Tableau, set 'Churn View' back to New Internet, "
                            "re-save it under the same name, then re-run.",
                        link="https://us-east-1.online.tableau.com/#/site/sci/"
                             "views/ATTTRACKER2_1-D2D/CHURN",
                        message="The New Internet churn views in Tableau are "
                                "showing the Wireless numbers today: "
                                + ", ".join(wireless_mix_labels) + ". Can "
                                "someone set 'Churn View' back to New Internet "
                                "on those saved views?")
                    if wireless_mix_labels else _rm.make_remediation(
                        reason=f"{len(failed)} captainship churn pull(s) failed "
                               f"in Tableau: {', '.join(failed)}.",
                        fix="Usually a flaky/slow Tableau load (a re-run often "
                            "clears it) or a corrupted custom view (re-create it "
                            "in Tableau if it keeps failing). The healthy tabs "
                            "already filled — use 'Retry failed only' to re-pull "
                            "just these.",
                        link="https://us-east-1.online.tableau.com/#/site/sci/"
                             "views/ATTTRACKER2_1-D2D/CHURN",
                        message=f"The Owners Metrics Churn report couldn't pull "
                                f"these captainships from Tableau today: "
                                f"{', '.join(failed)}. Can someone check those "
                                f"churn views are loading? A re-run often clears "
                                f"a flaky load."))
            elif _dark_note:
                # Pull succeeded for every captainship, but a rep silently went
                # dark → INCOMPLETE, not clean. The RIGHT fix depends on WHY she's
                # dark: a rep whose only fill path is the all-teams backfill (she's
                # absent from her captain's own view) shows dark when THAT pull
                # flakes to empty — and a re-run refills her. But a rep dark while
                # the backfill pull loaded fine is genuinely gone from the view (a
                # real Tableau filter/rename) and a re-run won't help. Tell them
                # apart by whether any dark rep's program had a flaked backfill
                # pull this run, so the remediation doesn't send someone editing
                # Tableau when a re-run is all it needs.
                _backfill_flaked = any(
                    _ALLTEAMS_PULL_OK.get(went_dark_program.get(_lbl)) is False
                    for _lbl in went_dark_all)
                if _backfill_flaked:
                    _slug_by_label = {label: slug for slug, label, *_ in selected}
                    _dslugs = [_slug_by_label[l] for l in went_dark_all
                               if l in _slug_by_label]
                    _fix = ("A re-run almost always clears this. The rep's data "
                            "comes from the org-wide all-teams churn view (she's "
                            "not on her captain's own saved view), and that pull "
                            "didn't load today after every retry — a flaky Tableau "
                            "download, not a removed rep. Re-run the report. ONLY "
                            "if she's still dark after a clean re-run is it a real "
                            "Tableau change (removed from the view's filter, or "
                            "renamed — then re-add her / add the alias via "
                            "focus_office_att.aliases.save_alias).")
                    _msg = ("Heads up — the Owners Metrics Churn report filled "
                            "every captainship, but a rep didn't show up because "
                            "the all-teams churn view didn't load today: "
                            + _dark_note + ". This is usually a flaky Tableau "
                            "load — a re-run should refill her.")
                    _retry = (["--only", ",".join(_dslugs)] if _dslugs else [])
                else:
                    _fix = ("This is almost always a Tableau-side change, not a "
                            "flaky pull: the rep was removed from that view's "
                            "filter, or renamed so the pull no longer matches her "
                            "sheet row. Re-add her to the captain's view filter "
                            "(and, if renamed, add the alias via "
                            "focus_office_att.aliases.save_alias), then re-run.")
                    _msg = ("Heads up — the Owners Metrics Churn report filled "
                            "every captainship, but a rep stopped showing up: "
                            + _dark_note + ". Usually she was dropped from her "
                            "captain's Tableau view filter or renamed. Can "
                            "someone check the view?")
                    _retry = []
                _rm.write_manifest(
                    "owners-metrics-churn", failed=list(went_dark_all.keys()),
                    retry_args=_retry, kind="captainship",
                    note="⚠ " + _dark_note
                         + (f" ⚠ {_term_note}" if _term_note else ""),
                    remediation=_rm.make_remediation(
                        reason="A rep on a churn tab stopped filling while every "
                               "captainship pulled fine: " + _dark_note,
                        fix=_fix,
                        link="https://us-east-1.online.tableau.com/#/site/sci/"
                             "views/ATTTRACKER-B2B/CHURNRATES",
                        message=_msg))
            elif _term_note:
                _rm.write_manifest("owners-metrics-churn", failed=[],
                                   kind="captainship", note="⚠ " + _term_note)
            else:
                _rm.mark_clean("owners-metrics-churn", kind="captainship")
        except Exception:
            pass

    # EXIT-CODE CONTRACT (Megan 2026-07-23 — 3rd report of this class, after
    # tableau_screenshots 48d94af/19cce3c and vantura_board_audit 8fa4e2e).
    # The day-orchestrator reads ANY non-zero exit as a hard FAILED page and
    # fires the immediate failure email, short-circuiting the graceful
    # manifest -> reconcile -> INCOMPLETE path. So reserve non-zero for a
    # GENUINE crash: a scrape/auth/IO exception. A captainship whose Tableau
    # pull RAISED lands in `failed` (a real scrape exception, caught so the
    # healthy tabs still fill) -> that still exits 1. But a rep who WENT DARK on
    # otherwise-clean pulls is a data-quality FINDING (fill-but-flag), not a
    # crash — the fill completed, one rep is just absent from the view. That
    # exits 0 and surfaces as a SOFT INCOMPLETE through the run-manifest
    # (ok=False, already written above), which verify:manifest reads at the
    # checkpoint. The MANIFEST — not the exit code — is what keeps a
    # data-missing run from reading as a green DONE (Megan's 2026-06-08 rule).
    if failed:
        # A pull that RAISED = a genuine scrape/IO exception (caught so the rest
        # continue). NEVER say "done" when data is missing (Megan 2026-06-08: a
        # report must not read as completed on the Hub if it's missing data).
        # Avoid the word "done" entirely so the Hub's success markers don't trip.
        print(f"\n=== run INCOMPLETE — NOT marking complete. "
              f"{len(selected) - len(failed)}/{len(selected)} captainship(s) "
              f"filled; MISSING {len(failed)}: {failed} ===")
        print("  A skipped captainship is usually a flaky/slow Tableau load "
              "(often clears on a re-run) or a corrupted custom view (re-create "
              "it in Tableau if it keeps failing). The healthy tabs ARE filled.")
        return 1   # genuine scrape exception → hard FAILED page (a human needed)
    if went_dark_all and not args.only:
        # Every pull SUCCEEDED but a rep silently went dark — a data-quality
        # FINDING, not a crash (Megan 2026-07-05: this should be caught, not a
        # green DONE; 2026-07-23: but it should NOT hard-page as FAILED either —
        # the fill ran to completion). Exit 0; the ok=False manifest written
        # above already carries this as a SOFT INCOMPLETE note + remediation.
        print(f"\n=== run INCOMPLETE (finding) — a rep stopped filling despite "
              f"clean pulls. {_dark_note} ===")
        print("  Check that rep's Tableau view filter (she was likely removed) "
              "or add an alias if she was renamed, then re-run. (Recorded as a "
              "soft INCOMPLETE via the run-manifest — not a hard failure.)")
        return 0   # finding, not a crash → soft INCOMPLETE via manifest, no page
    print("\n=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
