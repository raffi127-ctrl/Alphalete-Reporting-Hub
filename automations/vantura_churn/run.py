"""Vantura Master Sales Board — daily churn & activations update.

Flow (runbook 2026-07-13): pull each owner's 60-day Order Log + the Churn
Rates dashboard from Tableau → compute 0-30 bases/disconnects → RECONCILE
against the dashboard's 0-30 cell → only then write the live sheet
(Carlos: 'LUCY CHURN' + Activations tabs; Atef: Churn - Atef). If the derived
numbers don't match the dashboard, nothing is written and the run fails
loudly — that reconciliation is the whole safety story. The ONE exception is
a dashboard that hasn't rolled its 0-30 window forward yet, which reads as us
being wrong when we are the fresh side (_reconcile_stale_window).

  python -m automations.vantura_churn.run                # full daily run
  python -m automations.vantura_churn.run --dry-run      # compute + print only
  python -m automations.vantura_churn.run --owner carlos
  python -m automations.vantura_churn.run --from-files carlos=/path/a.xlsx atef=/path/b.xlsx
  python -m automations.vantura_churn.run --skip-reconcile   # only with --from-files
  python -m automations.vantura_churn.run --carlos-only --shot

Carlos's churn tab was PROMOTED 2026-07-19 from "Churn" to "LUCY CHURN" —
the rebuild carrying the activation-rate cells and the per-rep list. The old
"Churn" tab is no longer written; it stays in place for history and as a
back-out path.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path

from automations.recruiting_report import fill as _fill_shared
from automations.vantura_churn import compute, fill, pull

REPORT_ID = "vantura-churn"

# Atef's own board (Domin8) — his LUCY CHURN tab lives here, NOT on Carlos's
# sheet. Was writing to a "Churn - Atef" tab on Carlos's board (fill.SHEET_ID);
# 2026-07-21 each office now writes its OWN sheet's LUCY CHURN tab.
ATEF_SHEET_ID = "15YUHkAcG2AfiF6KRhCiOBKGDdS9nnjxdfvIXr7oRX30"

# Jamis Garay (Atomic Marketing) — onboarded 2026-07-31. His board's churn tab
# is spelled 'Lucy Churn'; tab lookup is case-tolerant now, but the name is
# recorded as the sheet actually spells it.
JAMIS_SHEET_ID = "1lDm-ZmV4OjAPipx-lbqQUrd1VifpULzRNP3klGqEZhU"

# Sabrina Alicea (Alisei Inc.) — onboarded 2026-08-26. Her board spells the tab
# 'Lucy Churn', same as Jamis's.
SABRINA_SHEET_ID = "1tR3Bhp-o0kxq6p39ilhdQck6FPwqlBjVOjIx5LMuiMk"

# Eveliz Wright (South Shore Consulting Group) -- onboarded 2026-10-05, her
# "Eveliz Wright - Metrics" board copied from the Master Metrics Templates,
# whose churn tab is 'Lucy Churn'.
EVELIZ_SHEET_ID = "1iDjxnqQm3l65XHefHFk8CIn3lx_Yz1mvI-60bCMRwBk"

# Luke Baldwin (Takeoff Enterprises) -- onboarded 2026-10-06, "Lucy Metrics
# (Takeoff Enterprises)" copied from the Master Metrics Templates ('Lucy Churn').
LUKE_SHEET_ID = "12duBXmNj-afp25DVt0nUZpE-XUCmEC0ty_Fp6-IxNkc"
# Valeria Tristan (Altura Marketing) -- onboarded 2026-10-08, "Lucy Metrics
# (Altura Marketing)" copied from the Master Metrics Templates ('Lucy Churn').
VALERIA_SHEET_ID = "1KYRIovo_Ava5-7MomkdoW7XK-0yHSCjlwtBSGXTfOtc"
# Darius Sessions (First Jump Management) -- onboarded 2026-12-23, "Darius
# Sessions - Lucy Metrics" copied from the Master Metrics Templates.
DARIUS_SHEET_ID = "1ZbRXI300k3XLdt3qXqfjl3Rhbe3FW9Y0NPO7a6sAz3U"

OWNER_CFG = [
    # (key, owner-name prefix in the crosstab, sheet id, churn tab, has-activations)
    ("carlos", "CARLOS HIDALGO", fill.SHEET_ID, fill.TAB_CHURN_CARLOS, True),
    ("atef", "ATEF CHOUDHURY", ATEF_SHEET_ID, "LUCY CHURN", False),
    ("jamis", "JAMIS GARAY", JAMIS_SHEET_ID, "Lucy Churn", False),
    ("sabrina", "SABRINA ALICEA", SABRINA_SHEET_ID, "Lucy Churn", False),
    ("eveliz", "EVELIZ WRIGHT", EVELIZ_SHEET_ID, "Lucy Churn", False),
    ("luke", "LUKE BALDWIN", LUKE_SHEET_ID, "Lucy Churn", False),
    ("valeria", "VALERIA TRISTAN", VALERIA_SHEET_ID, "Lucy Churn", False),
    ("darius", "DARIUS SESSIONS", DARIUS_SHEET_ID, "Lucy Churn", False),
]

# Offices NOT yet in the default `--owner both` daily run. They are fully
# configured and run on demand (`--owner <key>`), but stay out of the unattended
# batch until one clean verified run proves their numbers.
#
# WHY THIS EXISTS (2026-08-01): reconciliation is all-or-nothing — ONE office
# whose computed churn doesn't match the CHURN RATES dashboard sets `problems`,
# and the run then writes NOTHING for ANY office. So a brand-new office joining
# the 4am batch un-verified can silently zero out Carlos's and Atef's boards
# too. Staging costs one flag; the alternative costs everyone's data.
#
# TO PROMOTE: run `--owner jamis --dry-run` on Lucy 2 (needs Carlos's Tableau
# session), confirm it reconciles, then delete the key from this set.
#
# jamis was promoted 2026-08-01, the same day he was staged: a live
# `--owner jamis` run on Lucy 2 reconciled against the CHURN RATES dashboard and
# wrote his board (203/62/11 activations, 24 reps with 0-30 data), and
# reconcile_reps confirmed the per-rep rows sum to HIS office totals rather than
# the team's.
#
# sabrina (2026-08-27): onboarded 8/26 and staged on arrival — she is the office
# this mechanism was kept for. Her LUCY CHURN tab was never written because she
# had no OWNER_CFG row at all, which broke MORE than the two sections it feeds:
# b2b_metrics captures every section BEFORE posting any, so churn_tab_image
# raising "no rep rows on 'LUCY CHURN'" for activation_by_rep took the whole
# 08:49 rerun down and her thread got nothing, including the four churn boards
# whose data had just landed.
#
# sabrina was promoted 2026-08-27 (Megan), the morning after she was staged:
# `lucy rerun vantura_churn --owner sabrina --dry-run` on Lucy 2 closed exit 0
# with her per-rep grid populated and no reconcile mismatch (this module fails
# loudly on one), which is the gate this set exists to enforce. Promoted rather
# than left on a daily hand-run because STAGED only skips `--owner both`: her
# churn tab would be empty again at 04:00 tomorrow, and an empty tab does not
# cost her two sections, it costs the whole thread.
#
# eveliz (2026-10-05): staged on arrival, same as sabrina was. Promote after
# `--dump-rep-grid eveliz` shows her reps and `--owner eveliz` reconciles.
# eveliz was promoted 2026-10-05 (Eve), the day she was staged: on Lucy 2
# `--dump-rep-grid eveliz` listed EVELIZ WRIGHT off her EvelizEXP view and
# `--owner eveliz --dry-run` closed exit 0 with both activation files in.
# valeria (2026-10-08): staged on arrival. Promote after `--dump-rep-grid
# valeria` shows VALERIA TRISTAN off her Valexp view and `--owner valeria
# --dry-run` reconciles on Lucy 2.
# valeria was promoted 2026-10-08 (Eve), the evening she was staged: on Lucy 2
# `--owner valeria --dry-run` closed exit 0, computed 3/145 = 2.1% against the
# dashboard's base=145 rate=2.1%, and RATES came in for 13 reps (0-30
# 123/207, 31-60 94/134) with no warning.
# darius (2026-12-23): staged on arrival. Promote after `--owner darius
# --dry-run` reconciles on Lucy 2.
STAGED: set = {"darius"}


# Offices whose activation rates are NOT pulled (their churn tabs still are).
# carlos: moving to NDS (Megan 2026-10-18) — his B2B sales left ATT TRACKER -
# B2B ~10/7, so his ACTIVATION RATES rows have no 0-7 Days bucket and the
# section-drop alert fired every morning. Remove him to turn it back on.
# atef: same move — Eve 2026-10-19 "his numbers are nds now" (80f86b4). His
# AtefEXP2 view still downloads, but since 10/16 it carries only 8-14 / 15-30 /
# 31-60 Days (no B2B activations in the last week), so the rate is refused and
# the drop alert fired daily. His churn tabs still fill.
RATES_OFF = frozenset({"carlos", "atef"})

# Offices whose CHURN tab is no longer filled at all (skipped by `--owner both`;
# `--owner <key>` still runs one by hand). atef: fully NDS -- his last B2B order
# is 10/7, so his 60-day B2B book only shrinks (444 lines 10/27 -> 243 on 11/3)
# and on 11/3 it fell out of step with the day-late CHURN RATES dashboard and
# the drop alert fired (Megan 2026-11-03: "turn it off now"). Sabrina rides her
# own entry and is unaffected.
# carlos: his own B2B office wound down (Megan 2026-12-20). He moved to Fiber
# under Raf's codes in October and his b2b_metrics thread stopped 10/21; his
# CHURN RATES 0-30 base ran 9 (11/20) -> 3 -> 2 -> 1 -> 0 on 12/20, when the
# last activation aged out and the source-drop alert fired. His LUCY CHURN and
# Activations tabs keep their last numbers; nothing reads them any more.
CHURN_OFF = frozenset({"atef", "carlos"})


def _activation_cfg():
    """Per-office activation-rates source for E5/F5 + the AE:AF rep list.
    key -> (view_url, custom_view_name, owner_prefix). Each office's server-side
    ACTIVATIONRATES saved view exposes ONLY its own reps on the 'Activation
    Office' worksheet — Carlos's CARLOSLOCALEXPANDED excludes Atef — so the view
    URL must be per office. The office-totals .csv is the bare dashboard export
    filtered in code by owner_prefix (same as Carlos always did)."""
    from automations.vantura_churn import activation_rates as _ar
    return {
        "carlos": (_ar.VIEW_URL, _ar.CUSTOM_VIEW, _ar.OWNER_PREFIX),
        # AtefEXP2 (Eve, 2026-08-19) — REPLACES AtefEXP (9cfd3e6c…), which
        # stopped exposing the 'Activation Office' worksheet and took the whole
        # run down with it. Note how this one is built: there is still NO Atef
        # filter in "B2B Captain's Teams (SFDC)", so Eve selected his sellers
        # as individual OWNERS. That means the "Owner & Office" values in this
        # export may be the REPS, not 'ATEF CHOUDHURY' — if the owner_prefix
        # below matches nothing, read `--dump-rep-grid atef` on the Vantura
        # Diag tab and set the prefix(es) to what the export actually says.
        "atef": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "ATTTRACKER-B2B/ACTIVATIONRATES/"
                 "d30e7ebf-2f24-4c7f-9419-b2c713a50abb/AtefEXP2?:iid=1",
                 "Atef EXP 2", "ATEF CHOUDHURY"),
        # JAMIS — no Jamis-scoped saved view exists yet (his onboarding row has
        # per_office_views {}), and "Owner & Office" can NOT be URL-sliced, so
        # there is no way to hand Tableau an office-filtered view here. Use the
        # ALL-TEAM view and let the OWNER FILTER HAPPEN IN CODE: parse_rep_rates
        # and parse_rates both drop every row whose "Owner & Office" doesn't
        # start with the prefix, so isolation does not depend on the view. Two
        # guards back it: parse_rep_rates RAISES when the prefix matches no rows
        # (never silently posts the team), and reconcile_reps requires the rep
        # rows to add up to Jamis's own office totals.
        #
        # UNVERIFIED until a `--owner jamis --dry-run` on Lucy 2: whether this
        # team view exposes the 'Activation Office' worksheet the per-rep list
        # needs (Carlos's CARLOSLOCALEXPANDED was picked for exactly that). If
        # it doesn't, parse_rep_rates fails loudly naming the missing columns —
        # the fix is then Carlos saving a JamisEXPANDED view (add-b2b-office.md,
        # "What Carlos makes") and swapping the URL on this one line.
        # 2026-10-18 (Megan): Carlos Team View Expanded lost its 'Activation
        # Office' sheet ~10/13 (republish) — moved to the all-teams view.
        "jamis": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                  "ATTTRACKER-B2B/ACTIVATIONRATES/"
                  "5e6ceb67-1211-4814-97dd-4b35af67ad5f/"
                  "ALLTEAMSEXPANDEDB2B?:iid=1",
                  "ALL TEAMS EXPANDED B2B", "JAMIS GARAY"),
        # SABRINA (alisei) — onboarded 2026-08-26, activation cfg CORRECTED
        # 2026-08-27. She is in ATEF's captainship (split off Carlos's on
        # 2026-08-18: Atef + Sabrina Alicea + Dhyey Patel), so she rides ATEF's
        # saved view, not Carlos's. This entry first shipped pointed at
        # CarlosTeamViewExpanded on the assumption that an all-team view plus
        # the code-side owner filter was enough (the reasoning copied from
        # jamis, who IS on Carlos's team). It is not: `--dump-rep-grid sabrina`
        # on Lucy 2 showed that view carries only Carlos's 10 offices —
        # CARLOS HIDALGO, GEORGE HIPOLITO, JACKIE LEROY, JAMIS GARAY, JEFFREY
        # STARR, JOEY RAMIREZ, JOSHUA MURPHY, JUSTIN WOOD, KINSEY GUENTHER,
        # VINCENT SMITH — with no SABRINA ALICEA row to filter down to, so
        # parse_rep_rates raised every morning and her E5/F5 + AE:AF went stale.
        # VERIFIED on Lucy 2 2026-08-27 via `--dump-rep-grid atef`: AtefEXP2's
        # 'Activation Office' exposes exactly ATEF CHOUDHURY / DHYEY PATEL /
        # SABRINA ALICEA, her member reads 'SABRINA ALICEA\r [alisei, inc.]'
        # (so this prefix matches), and her 23 reps sum to her office totals
        # EXACTLY — 0-30 153/232 and 31-60 217/266, tol=0 — so reconcile_reps
        # passes. Office totals keep coming from the bare all-ICD dashboard
        # .csv, which always had her; only the per-rep grid needed this view.
        "sabrina": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                    "ATTTRACKER-B2B/ACTIVATIONRATES/"
                    "d30e7ebf-2f24-4c7f-9419-b2c713a50abb/AtefEXP2?:iid=1",
                    "Atef EXP 2", "SABRINA ALICEA"),
        # EVELIZ -- her own captainship ("Eveliz's Team" in B2B Captain's
        # Teams (SFDC), the same filter captainship_drafts slices her §2 on),
        # so neither Carlos's nor Atef's saved view carries her. EvelizEXP
        # (Eve, 2026-10-05, saved as Rafael) -- REPLACES the base
        # ACTIVATIONRATES view sliced by URL, which fell back to the default
        # dashboard with no 'Activation Office' worksheet and left her E5/F5 +
        # AE:AF blank on the first staged run. Eve confirmed EVELIZ WRIGHT shows
        # in the view's grid; other owners in her team are dropped in code by
        # the prefix. Still UNVERIFIED until `--dump-rep-grid eveliz` on Lucy 2.
        "eveliz": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                   "ATTTRACKER-B2B/ACTIVATIONRATES/"
                   "009740e6-6f85-4f81-b037-9e600fd82d25/EvelizEXP?:iid=1",
                   "EvelizEXP", "EVELIZ WRIGHT"),
        # LUKE (2026-10-07) -- Lukeexp, saved by Megan the day his first metrics
        # posted without it. VERIFIED on Lucy 2 the same day: 'Activation
        # Office' carries LUKE BALDWIN only (37 reps), grand total 0-7/8-14/
        # 15-30/31-60 = 35/93/189/362 of 137/145/275/470, matching his row in
        # the all-ICD totals .csv. No other saved view had him.
        "luke": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "ATTTRACKER-B2B/ACTIVATIONRATES/"
                 "413feb5a-63aa-4452-b332-fe84dd791f83/Lukeexp?:iid=1",
                 "Lukeexp", "LUKE BALDWIN"),
        # VALERIA (2026-10-08) -- Valexp, saved by Megan the day she enrolled.
        # UNVERIFIED until `--dump-rep-grid valeria` on Lucy 2 shows her
        # 'Activation Office' rows; the owner prefix is how the all-ICD .csv
        # and the grid are both narrowed to her.
        "valeria": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                    "ATTTRACKER-B2B/ACTIVATIONRATES/"
                    "df549f1a-d2d8-4ed5-a719-ce5b628e2bbd/Valexp?:iid=1",
                    "Valexp", "VALERIA TRISTAN"),
        # DARIUS (2026-12-23) -- the same all-teams view Jamis rides.
        # UNVERIFIED until `--dump-rep-grid darius` on Lucy 2 shows his rows.
        "darius": ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                   "ATTTRACKER-B2B/ACTIVATIONRATES/"
                   "5e6ceb67-1211-4814-97dd-4b35af67ad5f/"
                   "ALLTEAMSEXPANDEDB2B?:iid=1",
                   "ALL TEAMS EXPANDED B2B", "DARIUS SESSIONS"),
    }


# Reconciliation tolerances (Megan 2026-07-19).
#
# The gate used to demand EXACT equality on the base. It can't: the Order Log
# is live while CHURN RATES refreshes on its own cycle, so the two disagree by
# a few records at any given moment. On 2026-07-19 the 7am run was blocked by a
# ONE-record race (base 390 vs 391, disconnects 14 vs 15) and wrote nothing —
# the board silently kept the previous day's numbers.
#
# So: keep the CHURN RATE tight (that's the number people read) and let the
# base drift within a band that still catches every structural failure.
#   wrong owner            base off ~70%   -> caught
#   truncated/empty pull   base off >30%   -> caught
#   refresh race           base off <5%    -> tolerated, and LOGGED
#
# This table used to claim "a product type dropped -> base off ~14% -> caught".
# It no longer holds and was corrected 2026-08-25: Wireless has grown to 88% of
# CARLOS's base, so losing Air (7%) or Internet (5%) now lands INSIDE the ±10%
# band. Only Wireless still breaks it alone. `_vanished_products` covers that
# gap against the tab's own previous numbers instead of against a percentage.
BASE_TOL_PCT = 0.10        # relative band on the dashboard's own base
BASE_TOL_MIN = 10          # absolute floor, so small bases aren't hair-trigger
RATE_TOL_PP = 0.005        # 0.5 percentage points on the churn rate


def _reconcile(who: str, summary: dict, dash: dict, log,
               prev_summary: dict | None = None,
               prev2_summary: dict | None = None) -> list[str]:
    """Compare computed 0-30 numbers to the Churn Rates dashboard.
    Returns a list of mismatch descriptions (empty = reconciled).

    `prev_summary` is the SAME Order Log summarised against YESTERDAY's 0-30
    window (cutoff one day earlier). When today's window doesn't reconcile but
    yesterday's does, the disagreement is CHURNRATES not having rolled its
    window forward yet — see _reconcile_stale_window. `prev2_summary` (two days
    back) is diagnostic only: it never rescues a run, it just says so in the
    failure text.
    """
    problems = _compare(who, summary, dash, log)
    if not problems:
        return problems
    return _reconcile_stale_window(who, summary, dash, log, problems,
                                   prev_summary, prev2_summary)


def _reconcile_stale_window(who: str, summary: dict, dash: dict, log,
                            problems: list[str],
                            prev_summary: dict | None,
                            prev2_summary: dict | None) -> list[str]:
    """Rescue the ONE disagreement that is the dashboard's fault, not ours.

    Every day the 0-30 window drops the accounts posted 31 days ago, and that
    cohort is the MATURE end of the list — it carries a disproportionate share
    of the disconnects. So the morning CHURNRATES hasn't rolled its window
    forward yet, the dashboard still counts that cohort and reads HIGHER than
    we do on both the base and (much more visibly) the rate.

    2026-08-25 is the exact shape: CARLOS computed 22/383 = 5.74%, dashboard
    391 / 6.40%. The three missing disconnects were NORBERTO P (Air), Baibhav G
    and Rajendra J (Internet) — all posted 7/25, all sitting at the top of the
    tab's own roll-off helper the day before, all correctly dropped by us and
    still counted by the dashboard. Re-summarising the same Order Log against
    YESTERDAY's cutoff gave 25/390 vs the dashboard's base 391 / 6.40% — a
    textbook reconciliation (measured, not predicted: that is the line this
    branch logged on the run that finally wrote the board). Our numbers were
    right and the gate blocked the write anyway, so the board sat on Sunday's
    figures until 07:14.

    The rescue is deliberately narrow: only ONE day back, and the shifted
    numbers must clear the SAME tolerances — a genuine structural break (wrong
    owner, a dropped product type, a truncated pull) misses by far too much for
    a one-day shift to close it. Today's FRESH numbers are what gets written;
    the D-1 view is only ever used to decide who is behind.
    """
    if prev_summary is not None and not _compare(who, prev_summary, dash,
                                                 lambda *a: None):
        rate = (summary["disc_total"] / summary["base_total"]
                if summary["base_total"] else 0.0)
        log(f"    ↳ {who}: today's window does NOT match the dashboard, but "
            f"YESTERDAY's does ({prev_summary['disc_total']}/"
            f"{prev_summary['base_total']} vs base={dash['base']}) — "
            "CHURNRATES has not rolled its 0-30 window forward yet. Writing "
            f"today's numbers ({summary['disc_total']}/{summary['base_total']}"
            f" = {rate:.2%}); the dashboard is the stale side.")
        return []
    # Say what the shifted windows came to. Without it a failed rescue is a
    # black box: on 2026-10-26 CARLOS's dashboard (10/107) matched YESTERDAY's
    # run (10/106) and the D-1 rescue still refused, with no way to see why.
    for label, s in (("D-1", prev_summary), ("D-2", prev2_summary)):
        if s is not None:
            log(f"    ↳ {who}: {label} window = {s['disc_total']}/"
                f"{s['base_total']} vs dashboard base={dash['base']}")
    if prev2_summary is not None and not _compare(who, prev2_summary, dash,
                                                  lambda *a: None):
        problems.append(
            f"{who}: the dashboard matches our TWO-day-old window, so "
            "CHURNRATES is ≥2 days behind — that is a CHURNRATES refresh "
            "problem, not an Order Log one. Not auto-tolerated: check the "
            "workbook's extract schedule before re-running.")
    return problems


def _isolate_lone_mismatch(mismatches: dict, reconciled: int) -> tuple:
    """(isolated, still_blocking): does ONE office's mismatch cost only that office?

    Every office has its own Order Log download, so when one disagrees with
    CHURNRATES and at least two others reconcile off the same run, the pull and
    the dashboard are demonstrably fine and the problem belongs to that office.
    2026-11-03: ATEF (26/243 vs the dashboard's 12.17%, shrinking since his move
    to NDS) left CARLOS, JAMIS, SABRINA, EVELIZ, LUKE and VALERIA stale although
    all six reconciled. Two or more mismatches, or too few offices to compare
    against (a single `--owner` run), keep the all-or-nothing rule."""
    if len(mismatches) == 1 and reconciled >= 2:
        return dict(mismatches), {}
    return {}, dict(mismatches)


def _dashboard_behind(prev2_summary: dict | None, dash: dict) -> bool:
    """Does our D-2 window reconcile with the dashboard? Then the office's
    mismatch is CHURNRATES being ≥2 days behind for it, not a bad pull — the
    same test _reconcile_stale_window diagnoses with, asked as a yes/no."""
    return (prev2_summary is not None
            and not _compare("", prev2_summary, dash, lambda *a: None))


# A product that still had this many active accounts yesterday cannot honestly
# reach zero overnight: the 0-30 base is a 30-day rolling population, so an
# office that stops selling something decays through 8, 5, 2, 1 over weeks. A
# clean drop to 0 from a real number is a LABEL problem, not a sales one.
VANISH_FLOOR = 5


def _vanished_products(who: str, bases: dict, prev_bases: dict,
                       log) -> list[str]:
    """Catch a product type that stopped being recognised, which the base band
    can no longer see.

    The tolerance table above claims "a product type dropped -> base off ~14%
    -> caught". That stopped being true as Wireless grew: Internet is 19 of
    CARLOS's 383 units (5%) and Air 28 (7%), so PRODUCT_MAP failing to match
    either — Tableau renaming 'NEW INTERNET', a stray suffix, a new casing —
    lands well inside the ±10% band and writes a quietly wrong board. Only
    Wireless (88%) still breaks the band on its own.

    So compare against what the tab ALREADY says instead of against a
    percentage. No baseline (fresh tab, unreadable box) = no opinion.
    """
    if not prev_bases:
        return []
    gone = [(p, prev_bases[p]) for p in sorted(bases)
            if bases.get(p, 0) == 0 and prev_bases.get(p, 0) >= VANISH_FLOOR]
    if not gone:
        return []
    for p, was in gone:
        log(f"  ✗ {who}: {p} computed 0 units, but the tab still shows {was} "
            "from the last run")
    return [f"{who}: {p} went from {was} active accounts to 0 in one run — "
            f"the Order Log almost certainly renamed the '{p}' product label "
            "(check PRODUCT_MAP against the crosstab's 'Product Type (Broken "
            "Out)' values); a real wind-down decays over weeks, it does not "
            "drop to zero" for p, was in gone]


def _compare(who: str, summary: dict, dash: dict, log) -> list[str]:
    """The tolerance check itself — computed vs dashboard, no interpretation.

    Drift inside tolerance is REPORTED, not hidden — a run that passes with a
    visible gap should still look different in the log from an exact match.
    """
    problems = []
    rate = (summary["disc_total"] / summary["base_total"]
            if summary["base_total"] else 0.0)
    if dash["rate"] is None and dash["base"] is None:
        log(f"  {who}: computed {summary['disc_total']}/"
            f"{summary['base_total']} — dashboard cell unreadable: "
            f"{dash['raw']}")
        problems.append(f"{who}: could not read the dashboard 0-30 cell "
                        f"(raw: {dash['raw']})")
        return problems

    dash_rate = "?" if dash["rate"] is None else f"{dash['rate']:.1%}"
    log(f"  {who}: computed {summary['disc_total']}/{summary['base_total']}"
        f" = {rate:.1%}   dashboard says base={dash['base']} "
        f"rate={dash_rate}")

    if dash["base"] is not None:
        gap = abs(summary["base_total"] - dash["base"])
        tol = max(BASE_TOL_MIN, dash["base"] * BASE_TOL_PCT)
        if gap > tol:
            problems.append(
                f"{who}: base {summary['base_total']} vs dashboard "
                f"{dash['base']} — off by {gap} (tolerance {tol:.0f})")
        elif gap:
            log(f"    ↳ base drift {gap} record(s) within tolerance "
                f"{tol:.0f} — the Order Log and the dashboard refresh "
                "independently")
    if dash["rate"] is not None:
        gap = abs(rate - dash["rate"])
        # Never tighter than ONE disconnect. On a small base a single account
        # moves the rate by more than 0.5pp: CARLOS on 2026-10-26 (B2B wound
        # down, base ~106) was 9/106 on our D-1 window vs the stale dashboard's
        # 10/107 — the right rescue, refused over one account. On a ~400 base
        # 1/base is 0.25pp, so the big offices keep the 0.5pp band unchanged.
        tol = max(RATE_TOL_PP,
                  1 / summary["base_total"] if summary["base_total"] else 0)
        if gap > tol:
            problems.append(
                f"{who}: churn {rate:.2%} vs dashboard {dash['rate']:.2%} "
                f"— off by {gap * 100:.2f}pp (tolerance "
                f"{tol * 100:.2f}pp)")
        elif gap:
            log(f"    ↳ churn drift {gap * 100:.2f}pp within tolerance "
                f"{tol * 100:.2f}pp")
    return problems


CONTROL_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
DIAG_TAB = "Vantura Diag"


def _write_diag(lines: list[str]) -> None:
    """Full probe output → a diag tab on the control sheet (the queue's
    Result cell truncates at ~480 chars; this is the readable channel)."""
    try:
        from automations.recruiting_report.fill import _client
        sh = _client().open_by_key(CONTROL_SHEET_ID)
        try:
            ws = sh.worksheet(DIAG_TAB)
        except Exception:
            ws = sh.add_worksheet(title=DIAG_TAB, rows=300, cols=2)
        ws.clear()
        ws.batch_update([{"range": f"A1:A{len(lines)}",
                          "values": [[l[:2000]] for l in lines]}])
    except Exception as e:  # noqa: BLE001 — diag must never mask the probe
        print(f"diag write failed: {e}", flush=True)


def _dump_rep_grid(today: dt.date, log, key: str = "carlos") -> int:
    """DIAG: download one office's 'Activation Office' per-rep crosstab + the
    office totals CSV and dump BOTH raw to the 'Vantura Diag' tab (readable from
    any machine). Read-only w.r.t. report data.

    Takes an office key (default carlos) because a RE-CREATED saved view has to
    be inspected before it can be trusted: the export's own "Owner & Office"
    values decide the owner_prefix in _activation_cfg(), and a view built from
    individually-selected sellers may not carry the owner's name at all. The
    distinct owner values are listed first, before the raw rows."""
    from pathlib import Path as _P
    import csv as _csv
    from automations.vantura_churn import cdp_pull, compute
    from automations.vantura_churn import activation_rates as _ar

    cfg = _activation_cfg()
    if key not in cfg:
        log(f"--dump-rep-grid: unknown office {key!r}; have "
            + ", ".join(sorted(cfg)))
        return 1
    view_url, _cv, own = cfg[key]
    rp = _P(f"/tmp/_dump_activation_office_{key}.csv")
    op = _P(f"/tmp/_dump_activation_office_totals_{key}.csv")
    lines: list[str] = [f"dump-rep-grid @ {dt.datetime.now().isoformat(timespec='seconds')}",
                        f"view_url={view_url}", f"owner_prefix={own!r}", ""]
    try:
        with cdp_pull._cdp_lock(label="vantura dump-rep-grid", log=log):
            cdp_pull.download_views([(view_url, _ar.REP_SHEET, rp)], today=today,
                                    verbose=False, log=log,
                                    csv_fetches=[(_ar.CSV_URL, op)])
        grid = compute._load_grid(rp)
        seen = []
        for r in grid[1:]:
            v = _ar._owner_name(r[0]) if r else ""
            if v and v not in seen:
                seen.append(v)
        lines.append(f"=== distinct col-1 values ({len(seen)}) — this is what "
                     f"owner_prefix has to match ===")
        lines += ["  " + v for v in seen[:60]]
        lines.append("")
        lines.append(f"=== '{_ar.REP_SHEET}' grid: {len(grid)} rows ===")
        for r in grid:
            lines.append(" | ".join("" if c is None else str(c) for c in r))
        lines.append("")
        with open(op, encoding="utf-8-sig", errors="replace") as fh:
            totals = list(_csv.reader(fh))
        lines.append(f"=== office totals CSV: {len(totals)} rows ===")
        for r in totals:
            joined = " | ".join(str(c) for c in r)
            if own.upper() in joined.upper() or r is totals[0]:
                lines.append(joined)
        if len(lines) and not any(own.upper() in ln.upper() for ln in lines):
            lines.append(f"(NO row of the totals CSV contains {own!r} — the "
                         "owner_prefix in _activation_cfg() is wrong for this "
                         "view; use one of the distinct values listed above.)")
    except Exception as e:  # noqa: BLE001
        import traceback
        lines.append(f"DUMP ERROR: {str(e)[:200]}")
        lines += ["  " + ln[:200] for ln in traceback.format_exc().splitlines()[-6:]]
    _write_diag(lines)
    log(f"dump-rep-grid: wrote {len(lines)} lines to '{DIAG_TAB}'")
    return 0


def _probe(today: dt.date, log) -> int:
    """CDP probe: download Carlos's Order Log crosstab via REAL Chrome (the
    patchright-proof path) and report row counts. Findings → the 'Vantura Diag' tab."""
    lines: list[str] = []

    def rec(s):
        log(s)
        lines.append(str(s))

    rec(f"cdp-probe @ {dt.datetime.now().isoformat(timespec='seconds')}")
    try:
        from automations.vantura_churn import cdp_pull
        out = Path("/tmp/vantura_probe_carlos.xlsx")
        with cdp_pull._cdp_lock(label="vantura probe", log=rec):
            info = cdp_pull.probe(pull.orderlog_url("carlos", today),
                                  pull.ORDERLOG_SHEET, out, today, log=rec)
        rec(f"RESULT: {info}")
    except Exception as e:  # noqa: BLE001
        import traceback
        rec(f"CDP PROBE ERROR: {str(e)[:200]}")
        for ln in traceback.format_exc().splitlines()[-6:]:
            rec("  " + ln[:200])
    _write_diag(lines)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vantura_churn")
    ap.add_argument("--dry-run", action="store_true",
                    help="compute + reconcile + print; write nothing")
    ap.add_argument("--probe", action="store_true",
                    help="diagnostics only: load the filtered Order Log view "
                         "and dump what it shows to the control sheet")
    ap.add_argument("--probe-activations-url", default=None, metavar="URL",
                    help="probe THIS activation-rates view instead of the "
                         "default (use to compare custom views).")
    ap.add_argument("--probe-activations", action="store_true",
                    help="diagnostics only: dump what the ACTIVATION RATES "
                         "view exports (columns, bucket captions, Carlos's "
                         "rows) to the 'Vantura Diag' tab. LUCY 2 ONLY.")
    ap.add_argument("--dump-rep-grid", nargs="?", const="carlos", default=None,
                    metavar="OFFICE",
                    help="diagnostics only: dump one office's full 'Activation "
                         "Office' per-rep grid + office totals to the 'Vantura "
                         "Diag' tab, distinct owner values first (that is what "
                         "verifies a re-created saved view). Defaults to "
                         "carlos. LUCY 2 ONLY.")
    # Choices come from OWNER_CFG so adding an office is ONE table row, not a
    # row plus a literal here that silently rejects the new key.
    ap.add_argument("--owner", choices=tuple(["both"] + [k for k, *_ in OWNER_CFG]),
                    default="both")
    ap.add_argument("--today", default=None,
                    help="override 'today' (YYYY-MM-DD) — testing only")
    ap.add_argument("--from-files", nargs="*", default=None, metavar="KEY=XLSX",
                    help="skip Tableau; use existing Order Log downloads, "
                         "e.g. carlos=/path/a.xlsx atef=/path/b.xlsx")
    ap.add_argument("--skip-reconcile", action="store_true",
                    help="skip the dashboard check (only sensible with "
                         "--from-files; a live run should never skip it)")
    ap.add_argument("--skip-activations", action="store_true")
    ap.add_argument("--skip-rates", action="store_true",
                    help="skip the activation-rate cells + per-rep list")
    ap.add_argument("--no-post", action="store_true",
                    help="render the screenshots but DON'T send them to Slack "
                         "(resolve + report the target only)")
    ap.add_argument("--skip-post", action="store_true",
                    help="skip the screenshot step entirely")
    ap.add_argument("--post-only", action="store_true",
                    help="skip the whole data pull/write; just render from the "
                         "current sheet and post to the B2B Quality thread "
                         "(also refreshes the thread header). LUCY 2 to post "
                         "as Lucy.")
    ap.add_argument("--theme", action="store_true",
                    help="restyle Carlos's churn tab (header, tiers chart, "
                         "filter control) and exit. Aesthetic only — NOT part "
                         "of the daily run, so manual highlights survive.")
    ap.add_argument("--carlos-only", action="store_true",
                    help="Carlos's churn tab only — skip Atef + Activations.")
    args = ap.parse_args(argv)

    log = lambda *a: print(*a, flush=True)  # noqa: E731
    today = (dt.date.fromisoformat(args.today) if args.today
             else dt.date.today())
    if args.probe:
        return _probe(today, log)
    if args.probe_activations:
        from automations.vantura_churn import cdp_pull
        with cdp_pull._cdp_lock(label="vantura activation-rates", log=log):
            cdp_pull.probe_activation_rates(log=log,
                                            view_url=args.probe_activations_url)
        return 0
    if args.dump_rep_grid:
        return _dump_rep_grid(today, log, args.dump_rep_grid)
    if args.theme:
        ws = fill.open_sheet().worksheet(fill.TAB_CHURN_CARLOS)
        fill.apply_theme(ws, log=log)
        return 0
    if args.post_only:
        # Render + post from the sheet AS-IS: no Tableau pull, no reconcile,
        # no write. For re-posting or fixing the thread header without a full
        # data run. Reflects whatever is currently on the tab.
        from automations.vantura_churn import shot as _shot
        ws = fill.open_sheet().worksheet(fill.TAB_CHURN_CARLOS)
        r = _shot.post_report(ws, day=today, dry_run=args.no_post, log=log)
        log(f"post-only result: {r}")
        return 0
    # `--owner both` = the promoted offices only; naming an office explicitly
    # always runs it (that's how a STAGED office gets its verification run).
    owners = [o for o in OWNER_CFG
              if (o[0] == args.owner
                  or (args.owner == "both" and o[0] not in STAGED
                      and o[0] not in CHURN_OFF))]
    staged_skipped = [o[0] for o in OWNER_CFG
                      if args.owner == "both" and o[0] in STAGED]
    if staged_skipped:
        log("STAGED (not in the daily batch): " + ", ".join(staged_skipped)
            + " — run `--owner <key> --dry-run` to verify, then clear STAGED.")
    if args.carlos_only:
        owners = [(k, prefix, sid, tab, False)
                  for k, prefix, sid, tab, _act in owners if k == "carlos"]
        if not owners:
            log("--carlos-only conflicts with "
                f"--owner {args.owner}; nothing to do.")
            return 1

    # ---------------------------------------------------------- downloads
    files: dict[str, Path] = {}
    churnrates_path = None
    # Activation rates now run per office (each with its own saved view).
    _act_cfg = _activation_cfg()
    rate_keys = ([] if args.skip_rates
                 else [k for k, *_ in owners
                       if k in _act_cfg and k not in RATES_OFF])
    ar_paths: dict = {}   # office key -> (reps_csv, office_totals_csv)
    rate_source_down: dict = {}   # office key -> why its rates didn't download
    if args.from_files:
        for spec in args.from_files:
            k, _, p = spec.partition("=")
            files[k] = Path(p)
        if not args.skip_reconcile:
            log("NOTE: --from-files without --skip-reconcile still pulls "
                "the Churn Rates dashboard from Tableau.")
    need_tableau = (set(k for k, *_ in owners) - set(files)) or \
                   (not args.skip_reconcile)
    if need_tableau:
        # Downloads run through REAL Chrome over CDP (cdp_pull): the B2B
        # ORDERLOG dashboard won't export under patchright's stealth Chromium.
        # One session downloads every owner's Order Log + the Churn Rates
        # crosstab. Fully isolated from resume_pushing (own profile/port).
        from automations.vantura_churn import cdp_pull
        out_dir = Path(tempfile.gettempdir()) / "vantura_churn"
        out_dir.mkdir(exist_ok=True)
        specs = []
        for key, *_ in owners:
            if key in files:
                continue
            p_out = out_dir / f"orderlog_{key}.xlsx"
            files[key] = p_out
            specs.append((pull.orderlog_url(key, today),
                          pull.ORDERLOG_SHEET, p_out))
            log(f"▶ Order Log ({key}, {today - dt.timedelta(days=60)}..{today})")
        if not args.skip_reconcile:
            churnrates_path = out_dir / "churnrates.xlsx"
            specs.append((pull.CHURNRATES_URL, pull.CHURNRATES_SHEET,
                          churnrates_path))
            log("▶ Churn Rates dashboard…")
        csv_fetches = []
        if rate_keys:
            from automations.vantura_churn import activation_rates as _ar
            for k in rate_keys:
                view_url, _cv, _own = _act_cfg[k]
                rp = out_dir / f"activation_office_{k}.csv"
                op = out_dir / f"activation_office_totals_{k}.csv"
                # optional=True: an office's activation view is worth CELLS
                # (E5/F5 + the AE:AF rep list), not the report. 2026-08-19 —
                # Atef's AtefEXP view stopped offering the 'Activation Office'
                # worksheet and the raise took CARLOS's and JAMIS's churn down
                # with it, though both Order Logs had already downloaded fine.
                specs.append((view_url, _ar.REP_SHEET, rp, True))
                csv_fetches.append((_ar.CSV_URL, op, True))
                ar_paths[k] = (rp, op)
                log(f"▶ Activation Rates ({k}: per-rep + office totals)…")
        dl_failures: dict = {}
        with cdp_pull._cdp_lock(label="vantura download_views", log=log):
            cdp_pull.download_views(specs, today=today, verbose=False, log=log,
                                    csv_fetches=csv_fetches,
                                    failures=dl_failures)
        # An office whose activation source didn't come through is dropped from
        # the rates pass entirely — half a pair (reps without office totals)
        # can't be reconciled, and reconcile_reps would report it as a data
        # problem, which would then block the churn write for EVERY office.
        for k in list(ar_paths):
            rp, op = ar_paths[k]
            why = dl_failures.get(str(rp)) or dl_failures.get(str(op))
            if why:
                rate_source_down[k] = why
                ar_paths.pop(k)
                log(f"  ⚠ activation rates ({k}) SKIPPED — {why[:160]}")

    # ------------------------------------------------- compute + reconcile
    results = {}
    problems: list[str] = []
    # An office the CHURNRATES export no longer carries. NOT the same thing as
    # an office whose numbers disagree with it: there is nothing to disagree
    # with. See pull.OwnerNotInCrosstab — this office is dropped from the run
    # (its tabs keep yesterday's numbers) and pinged by manifest, while every
    # other office reconciles and writes exactly as it always did.
    #
    # This is NOT the split state the all-or-nothing rule below guards against.
    # That rule is about MISMATCHES, where one office disagreeing is evidence
    # the pull may be wrong for everyone, so nobody's numbers are trusted. A
    # missing owner is provably scoped to that owner — the rest of the crosstab
    # parsed and reconciled — and the module already takes exactly this line for
    # the activation rates a few blocks down ("one office's rep/office mismatch
    # is not a reason to leave three churn tabs stale").
    churn_source_down: dict = {}
    # An office whose numbers match the dashboard only on our TWO-day-old
    # window: CHURNRATES is behind for that office, our pull is not wrong.
    churn_dash_behind: dict = {}
    # Per-office mismatches, sorted out after the loop by _isolate_lone_mismatch.
    office_mismatches: dict = {}
    offices_reconciled = 0
    for key, prefix, _sid, tab, _has_act in owners:
        lines = compute.load_orderlog(files[key], prefix)
        summary = compute.churn_summary(lines, today)
        results[key] = {
            "lines": lines, "summary": summary,
            "helper": compute.helper_block(lines, today),
        }
        b, d = summary["base"], summary["disc"]
        log(f"{key.upper()}: bases W/A/I = {b['Wireless']}/{b['Air']}/"
            f"{b['Internet']}  disconnects = {d['Wireless']}/{d['Air']}/"
            f"{d['Internet']}  ({summary['disc_total']}/"
            f"{summary['base_total']})")
        other = compute.unmapped_products(lines, today)
        if other:
            log(f"  {key.upper()}: product types NOT counted (0-30): "
                + ", ".join(f"{k!r}={n}" for k, n in other.items()))
        if not args.skip_reconcile:
            try:
                dash = pull.parse_churnrates(churnrates_path, prefix)
            except pull.OwnerNotInCrosstab as e:
                # The dashboard lost this owner. Un-reconcilable, so this
                # office is skipped — but a re-run cannot fix it and the other
                # offices' numbers are unaffected, so it must not abort them.
                churn_source_down[key] = str(e)
                log(f"  ⚠ {key.upper()} CHURN SOURCE GAP — {e}")
                log(f"    {key} is skipped: its tabs keep yesterday's numbers "
                    "(stale, not wrong).")
                continue
            # Same Order Log, older 0-30 cutoffs: what the dashboard would say
            # if it were a day (or two) behind on rolling its window forward.
            # Only used to decide WHO is stale — never written.
            prev2 = compute.churn_summary(lines, today - dt.timedelta(days=2))
            office_problems = _reconcile(
                key.upper(), summary, dash, log,
                prev_summary=compute.churn_summary(
                    lines, today - dt.timedelta(days=1)),
                prev2_summary=prev2)
            if office_problems and _dashboard_behind(prev2, dash):
                # 2026-09-21: JAMIS matched the dashboard EXACTLY on our D-2
                # window, so our pull was right and CHURNRATES was behind for
                # him — and CARLOS, ATEF and SABRINA, all reconciled, stayed
                # stale all day behind it. Same line as the missing owner
                # above: provably scoped to this office, so it costs this
                # office's cells, not the other three boards.
                churn_dash_behind[key] = "; ".join(office_problems)
                log(f"    {key} is skipped: its tabs keep yesterday's numbers "
                    "(stale, not wrong); the other offices still write.")
                continue
            if office_problems:
                office_mismatches[key] = office_problems
            else:
                offices_reconciled += 1

    isolated, blocking = _isolate_lone_mismatch(office_mismatches,
                                                offices_reconciled)
    for office_problems in blocking.values():
        problems += office_problems
    churn_mismatch = {k: "; ".join(v) for k, v in isolated.items()}
    for key, why in churn_mismatch.items():
        log(f"    {key} is skipped: {why}")
        log(f"    {key}'s tabs keep yesterday's numbers; the "
            f"{offices_reconciled} offices that reconciled still write.")

    if churn_dash_behind and problems:
        # Another office has a REAL mismatch, so the all-or-nothing rule holds
        # and nothing writes; keep the behind office's diagnosis in the alert.
        problems += sorted(churn_dash_behind.values())
        churn_dash_behind = {}
    skipped = dict(churn_source_down, **churn_dash_behind, **churn_mismatch)
    if skipped:
        owners = [o for o in owners if o[0] not in skipped]
        ar_paths = {k: v for k, v in ar_paths.items()
                    if k not in skipped}
        if not owners and not churn_source_down:
            # EVERY office behind is the whole extract behind, not one office:
            # exactly the failure this report always raised for it.
            problems = sorted(churn_dash_behind.values())
            churn_dash_behind = {}
        elif not owners:
            # EVERY owner missing is not "the dashboard dropped an office" —
            # it is a broken pull (wrong view, an export that came back as the
            # default dashboard, a truncated download). Fail loudly: there is
            # nothing to write and nothing partial to protect.
            return _abort(
                sorted(churn_source_down.values()),
                "The CHURNRATES export carried NONE of the offices this report "
                "reconciles — that is a broken pull, not a source gap: "
                + "; ".join(f"{k}: {v}" for k, v in sorted(
                    churn_source_down.items())),
                log, args.dry_run,
                fix="A re-run will NOT clear this. Nothing is wrong with the "
                    "numbers — the export simply has no rows for any of our "
                    "offices, so there is nothing to reconcile against. Open "
                    "ATT TRACKER - B2B / CHURN RATES / ALLTEAMCHURN and put "
                    "the OWNER filter back to (All): the log line above names "
                    "the owner(s) the export does carry, and when that is one "
                    "unrelated name, someone saved the shared view filtered to "
                    "them. 2026-09-03 is the case — att_churn's ALLTEAMSEXP, "
                    "the sibling view in this same workbook, came back holding "
                    "exactly one owner, CODY LOWERY, and ALLTEAMCHURN lost "
                    "every one of ours the same morning (one fault, two "
                    "tickets; ALLTEAMCHURN also came back WITHOUT its "
                    "'Product Type (Broken Out)' column, which is the saved "
                    "view falling back to an older state). Check what a view "
                    "carries without opening Tableau with the READ-ONLY probe "
                    "on Lucy 2 — `lucy rerun att_churn --probe-owners "
                    "--dry-run --only wireless --url <view url>` — but note it "
                    "only reads views that carry a 'Rep Name' column, so it "
                    "fits ALLTEAMSEXP and not ALLTEAMCHURN. Re-run "
                    "vantura_churn once the owners are back; the boards are "
                    "stale, not wrong, meanwhile.")

    # ------------------------------------------- activation rates (per office)
    rates_by_office: dict = {}
    if ar_paths:
        import csv as _csv
        from automations.vantura_churn import activation_rates as _ar
        for k, (rp, op) in ar_paths.items():
            _vu, _cv, own = _act_cfg[k]
            # Parsing is inside the try for the same reason the download is:
            # parse_rates/parse_rep_rates RAISE when the owner prefix matches no
            # row (a re-created saved view can come back shaped differently —
            # AtefEXP2 is built from individually-selected sellers). That raise
            # used to escape main() and cost every office its churn write.
            try:
                with open(op, encoding="utf-8-sig", errors="replace") as fh:
                    office = _ar.parse_rates(list(_csv.reader(fh)),
                                             owner_prefix=own)
                reps = _ar.parse_rep_rates(compute._load_grid(rp),
                                           owner_prefix=own)
            except Exception as e:  # noqa: BLE001 — rates cost cells, not the run
                rate_source_down[k] = f"{type(e).__name__}: {str(e)[:200]}"
                log(f"  ⚠ activation rates ({k}) UNUSABLE — {e}")
                continue
            # The per-rep split is only trustworthy if it adds back up to the
            # office numbers — same contract as the churn reconciliation above.
            rate_problems = _ar.reconcile_reps(reps, office)
            o30, o60 = office["0-30"], office["31-60"]
            log(f"RATES ({k}): 0-30 {o30['activated']}/{o30['sold']} = "
                f"{o30['rate']:.1%}   31-60 {o60['activated']}/{o60['sold']} = "
                f"{o60['rate']:.1%}   ({len(reps)} reps)")
            if rate_problems:
                # NOT `problems`: that list aborts the whole run before ANY
                # write, and one office's rep/office mismatch is not a reason to
                # leave three churn tabs stale. It rides the source ping with
                # the rest, and the office simply keeps yesterday's rate cells.
                rate_source_down[k] = "; ".join(rate_problems)[:300]
                log(f"  ⚠ activation rates ({k}) DON'T RECONCILE — "
                    + "; ".join(rate_problems))
            else:
                rates_by_office[k] = (office, reps)

    if problems:
        return _abort(problems,
                      "Computed churn numbers do not match the Churn Rates "
                      "dashboard: " + "; ".join(problems), log, args.dry_run)

    if args.dry_run:
        for key, *_ in owners:
            log(f"\n[dry-run] {key} helper block "
                f"({len(results[key]['helper'])} rows):")
            for r in results[key]["helper"]:
                log("   " + " | ".join("" if v is None else str(v)
                                       for v in r))
        log("\n[dry-run] no writes performed.")
        return 0

    # ------------------------------------ resolve the tabs + structural check
    # Resolve every office's tab BEFORE writing any of them, and read back the
    # numbers already on it. Reconciliation is deliberately all-or-nothing (see
    # STAGED); a check that only fired on office #3 would leave #1 and #2
    # written and #3 stale — the split state the all-or-nothing rule exists to
    # prevent. The handles are reused below, so this costs no extra lookups.
    sheets = {}                 # office key -> (spreadsheet, worksheet)
    for key, prefix, sid, tab, has_act in owners:
        sh = fill.open_sheet(sid)   # each office writes its OWN board
        # Resolve the tab ONCE, case-tolerantly (a hand-duplicated board spells
        # it 'Lucy Churn', not 'LUCY CHURN' — Jamis, 2026-08-01), and reuse the
        # handle: 4 lookups per office was also 4 Sheets calls per office.
        ws = _fill_shared.worksheet_ci(sh, tab)
        sheets[key] = (sh, ws)
        problems += _vanished_products(key.upper(),
                                       results[key]["summary"]["base"],
                                       fill.read_product_bases(ws, log=log),
                                       log)
    if problems:
        return _abort(problems,
                      "A product type stopped being recognised, so nothing was "
                      "written: " + "; ".join(problems), log, args.dry_run)

    # ------------------------------------------------------------- writes
    churn_ws = {}               # office key -> its resolved churn worksheet
    act_problems: list = []     # offices whose activations tab couldn't be written
    for key, prefix, sid, tab, has_act in owners:
        sh, ws = sheets[key]
        churn_ws[key] = ws
        log(f"▶ updating '{ws.title}' on sheet {sid[:8]}…")
        # Self-heal the 'Viewing:' dropdown: editing the tab's headers can
        # leave the validation on one cell and the FILTER reading another,
        # which silently breaks product switching. No-op when they agree.
        try:
            fill.repair_viewing_dropdown(ws, log=log)
        except Exception as e:  # noqa: BLE001 — never block the daily write
            log(f"  ⚠ dropdown check skipped: {e}")
        # A duplicated churn tab doesn't inherit the hidden helper columns,
        # so R:AE sit in plain view next to the report. No-op once hidden.
        try:
            fill.hide_helper_columns(ws, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ helper-column hide skipped: {e}")
        fill.update_churn_tab(ws, results[key]["summary"]["base"],
                              results[key]["helper"], log=log)
        if rates_by_office.get(key):
            office, reps = rates_by_office[key]
            fill.update_activation_rates(ws, office, reps, log=log)
        if has_act and not args.skip_activations:
            log(f"▶ updating '{fill.TAB_ACTIVATIONS}'…")
            # The activations half must NOT be able to undo the churn half.
            # 2026-08-15: the tab was gone from Carlos's board and the bare
            # sh.worksheet() lookup raised WorksheetNotFound out of main() —
            # exit 1, no manifest, no Slack post, even though LUCY CHURN had
            # already been written correctly seconds earlier. Resolve the tab
            # by content (fill.activations_worksheet), and on failure record
            # it and carry on: the run finishes and reports activations as the
            # one broken piece.
            try:
                act_ws = fill.activations_worksheet(sh, log=log)
                act = compute.activations_rows(results[key]["lines"], today)
                fill.update_activations(act_ws, act, log=log)
            except Exception as e:  # noqa: BLE001 — churn already landed
                log(f"  ✗ activations NOT updated ({key}): {e}")
                act_problems.append(f"{key} — {e}")

    # ---------------------------------------------------- screenshot → Slack
    # Runs ONLY after the write above succeeds, so a stale/half-written board
    # is never posted. Replies the churn overview + rep breakdown into that
    # day's 'B2B Quality & Bonus' thread (Carlos's ask, Megan approved
    # 2026-07-20). Posting is LIVE by default in a full run; --no-post or
    # --dry-run holds it. Best-effort: a Slack hiccup must not fail a run that
    # already wrote the board correctly.
    if not args.skip_post:
        # CARLOS'S OWN worksheet — churn_ws[key], never `sh`. `sh` is whatever
        # board the write loop happened to end on, and every office board has a
        # churn tab by the same name, so `sh.worksheet(carlos_tab)` posted the
        # LAST office's tab into Carlos's thread (it was reading ATEF's board;
        # found 2026-08-01). Exactly the isolation failure that halted the jamis
        # trackers a day earlier — one office's numbers under another's name.
        carlos_ws = churn_ws.get("carlos")
        if carlos_ws:
            try:
                from automations.vantura_churn import shot as _shot
                _shot.post_report(carlos_ws, day=today,
                                  dry_run=args.dry_run or args.no_post,
                                  log=log)
            except Exception as e:  # noqa: BLE001 — never fail a good write
                log(f"  ⚠ screenshot post skipped: {e}")

    # ------------------------------------------------- partial-failure report
    # Churn wrote, activations didn't. Loud, not silent: the board looks fine
    # to anyone reading it, so nothing but a red manifest tells Megan that
    # half the report is stale. The manifest IS the alert — see the note on
    # the removed _email_failure below.
    if act_problems:
        log("\n✗ CHURN WROTE, ACTIVATIONS DID NOT:")
        for p in act_problems:
            log(f"   {p}")
        detail = ("Churn tabs updated normally, but the activations tab "
                  "could not be written: " + "; ".join(act_problems))
        _act_fail_manifest(detail)
        return 3

    # --------------------------------------- activation source down (a PING)
    # Eve's rule: a dead source that costs CELLS pings by manifest kind="source"
    # and the step still exits 0. Its OWN manifest id, never REPORT_ID — the
    # _ok_manifest() below marks that one clean and would erase this notice.
    # need_tableau guard: with --from-files and no reconcile nothing was
    # pulled at all, so neither a ping nor a clean-close would mean anything.
    if rate_keys and need_tableau and not args.dry_run:
        _rate_source_manifest(rate_source_down, log=log)

    # ------------------------------- churn source down (also a PING, not a fail)
    # Same rule, one level up: an office the dashboard no longer carries costs
    # that office's CELLS, not the report. Its own manifest id so a clean run
    # closes it by itself and _ok_manifest() can't erase it.
    if not args.skip_reconcile and need_tableau and not args.dry_run:
        _churn_source_manifest(churn_source_down, log=log,
                               behind=churn_dash_behind,
                               mismatch=churn_mismatch)

    _ok_manifest()
    log("✓ Vantura churn & activations update complete.")
    if churn_source_down:
        log("  ⚠ churn NOT refreshed for: "
            + ", ".join(sorted(churn_source_down))
            + " — not in the CHURNRATES export, so those tabs are stale, "
              "not wrong.")
    if churn_dash_behind:
        log("  ⚠ churn NOT refreshed for: "
            + ", ".join(sorted(churn_dash_behind))
            + " — CHURNRATES is ≥2 days behind for them, so those tabs are "
              "stale, not wrong.")
    if churn_mismatch:
        log("  ⚠ churn NOT refreshed for: "
            + ", ".join(sorted(churn_mismatch))
            + " — it does not match the dashboard, so those tabs keep the "
              "previous run's numbers.")
    if rate_source_down:
        log("  ⚠ activation rates NOT refreshed for: "
            + ", ".join(sorted(rate_source_down))
            + " — those cells are stale, not wrong.")
    return 0


# NO FAILURE EMAIL (Megan 2026-08-29). This used to mail Megan +
# alphaletereporting on every blocked run. It was written 2026-07-19 for a
# vantura_churn that ran on its OWN LaunchAgent outside the 4am batch, under a
# wrapper that exits 0 — so launchd never flagged it and nothing else would
# have said a word. Neither half of that is true now: the standalone agent was
# retired 2026-08-14 and the run is in Lucy 2's 4am flow, where the manifest
# written by _fail_manifest / _act_fail_manifest opens (and closes) an incident
# thread in #claudecorrections-and-requests. The email was a second copy of an
# alert that already lands in the channel — and because the orchestrator
# retries, one bad morning sent THREE of them (05:06 / 05:28 / 05:49 on
# 2026-08-29, the morning this came out). Alerts go to the channel only.
#
# If you ever restore an out-of-band schedule for this report, restore an
# alert with it — but make it a Slack post, not mail.


def _abort(problems: list[str], detail: str, log, dry_run: bool,
           fix: str | None = None) -> int:
    """One exit for every "we will not write" verdict: log the reasons, record
    the manifest, exit 2. Shared so the structural check can't drift into a
    quieter failure than the reconciliation one.

    `fix` overrides the remediation paragraph. The default one is written for a
    RECONCILIATION mismatch (tolerances, the roll-off race) and reads as noise
    on a caller whose failure is nothing like that — and the remediation text
    is what a human actually acts on in the incident thread."""
    log("\n✗ NOTHING WRITTEN:")
    for p in problems:
        log(f"   {p}")
    _fail_manifest(detail, fix=fix)
    return 2


def _fail_manifest(msg: str, fix: str | None = None) -> None:
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest(
            REPORT_ID, failed=["vantura_churn"], kind="report", note=msg,
            remediation=_rm.make_remediation(
                reason=msg,
                fix=fix or f"A re-run probably will NOT clear this. The gate already "
                    f"tolerates normal refresh drift (base ±{BASE_TOL_PCT:.0%},"
                    f" churn ±{RATE_TOL_PP * 100:.1f}pp) AND a CHURNRATES that "
                    "is one day behind on rolling its 0-30 window forward "
                    "(the common morning race — it makes the dashboard read "
                    "high because the cohort about to roll off carries most of "
                    "the disconnects). Reaching here means neither explains "
                    "it. Read the lines above this one: '≥2 days behind' is a "
                    "CHURNRATES extract problem, not ours — check the "
                    "workbook's refresh schedule. Otherwise check the Order "
                    "Log pull (owner filter applied? 60-day window? a product "
                    "type Tableau renamed?) and compare the dashboard's 0-30 "
                    "'Activated SPE/SP' with the computed base. The board is "
                    "stale, not wrong, meanwhile.",
                link="https://us-east-1.online.tableau.com/#/site/sci/views/"
                     "ATTTRACKER-B2B/CHURNRATES",
                message="Vantura churn update stopped before writing — "
                        "computed numbers didn't match the Churn Rates "
                        "dashboard."))
    except Exception:
        pass


def _act_fail_manifest(msg: str) -> None:
    """Half-failure: churn is current, activations is stale.

    Deliberately a different message from _fail_manifest — that one means
    NOTHING was written and the board is stale in full. Here the churn tabs
    are today's and only the activations tab is behind, and the fix is on the
    Sheet (restore/rename a tab), not in a re-run.
    """
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest(
            REPORT_ID, failed=["vantura_churn"], kind="report", note=msg,
            remediation=_rm.make_remediation(
                reason=msg,
                fix="The churn tabs ARE today's — only activations is stale. "
                    f"The run looks for a tab named '{fill.TAB_ACTIVATIONS}' "
                    "(any casing/spacing), then any tab with 'activation' in "
                    "its name, then a tab whose header row is Rep / Customer "
                    "Name / Total Apps / DTR Status / … — so a rename is "
                    "handled automatically and reaching here means the tab is "
                    "GONE. Restore it on the Vantura Master Sales Board with "
                    "File ▸ Version history ▸ Restore (or undelete the tab), "
                    f"or rename the replacement back to "
                    f"'{fill.TAB_ACTIVATIONS}'. Then re-run — a re-run alone "
                    "will not fix it.",
                link="https://docs.google.com/spreadsheets/d/"
                     f"{fill.SHEET_ID}/edit",
                message="Vantura churn wrote fine, but the Activations tab is "
                        "missing from the Master Sales Board — that half of "
                        "the report is stale."))
    except Exception:
        pass


RATES_SOURCE_ID = "vantura_churn_activation_rates"


def _rate_source_manifest(down: dict, log=print) -> None:
    """Ping (or clear) the activation-rates source notice.

    Separate from the report manifest on purpose: the churn half wrote fine, so
    the Hub card stays GREEN and the report is not "failed" — but the office's
    activation cells are stale and somebody has to know. A clean run closes the
    incident by itself (mark_clean), so nothing has to remember to."""
    try:
        from automations.shared import run_manifest as _rm
        if not down:
            _rm.mark_clean(RATES_SOURCE_ID, kind="source")
            return
        who = ", ".join(sorted(down))
        # Downloaded fine, but the reps don't add up to the office: the saved
        # view isn't broken, so don't send anyone to rebuild it.
        unmatched = all("reps sum to" in v for v in down.values())
        _rm.write_manifest(
            RATES_SOURCE_ID, failed=sorted(down), kind="source",
            note=(("Activation rates don't add up (reps vs office) for: "
                   if unmatched else
                   "Activation rates did not download for: ") + who + ". Their "
                  "churn tabs ARE today's — only the activation cells (E5/F5 "
                  "and the per-rep list) are stale."),
            remediation=_rm.make_remediation(
                reason="; ".join(f"{k}: {v[:160]}" for k, v in sorted(down.items())),
                fix="Re-run vantura_churn once. If it repeats, open that "
                    "office's saved view in ATT TRACKER - B2B / ACTIVATION "
                    "RATES and look for missing reps." if unmatched else
                    "A re-run will NOT fix a missing worksheet. In ATT TRACKER "
                    "- B2B / ACTIVATION RATES, open that office's saved view "
                    "and check it still shows the 'Activation Office' "
                    "worksheet: a workbook republish breaks saved views and "
                    "Tableau then falls back to the default dashboard, which "
                    "only has 'Activation Total' + 'zzz Last Refresh'. Have "
                    "the view re-created (as Rafael) and update its GUID URL "
                    "in `_activation_cfg()` in automations/vantura_churn/"
                    "run.py. Re-run after that.",
                link="https://us-east-1.online.tableau.com/#/site/sci/views/"
                     "ATTTRACKER-B2B/ACTIVATIONRATES",
                message="Vantura churn wrote fine, but the activation rates "
                        "for " + who + " couldn't be pulled — those cells are "
                        "stale."))
    except Exception as e:  # noqa: BLE001 — alerting never breaks a good run
        log(f"  ⚠ couldn't record the activation-source manifest "
            f"({type(e).__name__}: {str(e)[:120]})")


CHURN_SOURCE_ID = "vantura_churn_source"


def _churn_source_manifest(down: dict, log=print,
                           behind: dict | None = None,
                           mismatch: dict | None = None) -> None:
    """Ping (or clear) the notice for an office the CHURNRATES export dropped.

    2026-09-03 is why this exists. CARLOS HIDALGO stopped appearing in
    ATTTRACKER-B2B/CHURNRATES at all, `parse_churnrates` raised out of main(),
    and the run died at exit 1 — three times. Nothing was written for ATEF,
    JAMIS or SABRINA either, though their halves of the crosstab were fine.
    One office missing from a shared dashboard now costs exactly that office's
    cells — and b2b_metrics (depends_on: vantura_churn) gets a dependency that
    actually goes green.
    """
    try:
        from automations.shared import run_manifest as _rm
        if not down and not behind and not mismatch:
            _rm.mark_clean(CHURN_SOURCE_ID, kind="source")
            return
        if not down and not behind:
            _mismatch_manifest(_rm, mismatch)
            return
        if not down:
            _behind_manifest(_rm, behind, mismatch)
            return
        who = ", ".join(sorted(down))
        _rm.write_manifest(
            CHURN_SOURCE_ID,
            failed=sorted(set(down) | set(behind or {}) | set(mismatch or {})),
            kind="source",
            note=("The Churn Rates dashboard carries no rows for: " + who
                  + ". Those offices were skipped — their churn tabs hold the "
                    "previous run's numbers (stale, not wrong). Every other "
                    "office wrote normally."),
            remediation=_rm.make_remediation(
                reason="; ".join(f"{k}: {v[:200]}"
                                 for k, v in sorted(down.items())),
                fix="A re-run will NOT fix this — the office is not in the "
                    "export, so there is nothing to reconcile against. Open "
                    "ATTTRACKER-B2B / CHURN RATES / ALLTEAMCHURN and check the "
                    "owner filter: it has to be (All). A workbook republish "
                    "resets saved views to the default filter, which is how "
                    "an owner disappears overnight "
                    "([[project_broken-custom-view-failure-mode]]). The same "
                    "morning the same owner usually drops out of ALLTEAMSEXP "
                    "too, which is att_churn's source — one fault, two "
                    "tickets. That view CAN be checked without opening "
                    "Tableau, with the READ-ONLY probe on Lucy 2: `lucy rerun "
                    "att_churn --probe-owners --dry-run --only wireless --url "
                    "<view url>` (it needs a 'Rep Name' column, so it reads "
                    "ALLTEAMSEXP but not ALLTEAMCHURN). Re-run vantura_churn "
                    "once the owner is back.",
                link="https://us-east-1.online.tableau.com/#/site/sci/views/"
                     "ATTTRACKER-B2B/CHURNRATES",
                message="The B2B Churn Rates dashboard stopped showing " + who
                        + ". Could the owner filter on the CHURN RATES views "
                          "go back to (All)? Until it does, that office's "
                          "churn tab can't be refreshed."))
    except Exception as e:  # noqa: BLE001 — alerting never breaks a good run
        log(f"  ⚠ couldn't record the churn-source manifest "
            f"({type(e).__name__}: {str(e)[:120]})")


def _mismatch_manifest(_rm, mismatch: dict) -> None:
    """The source notice for one office whose numbers disagree with the dashboard
    while the others reconciled. Same id, so a clean run closes it by itself."""
    who = ", ".join(sorted(mismatch))
    _rm.write_manifest(
        CHURN_SOURCE_ID, failed=sorted(mismatch), kind="source",
        note=("Churn for " + who + " does not match the Churn Rates dashboard, "
              "so that office was skipped (its tab holds the previous run's "
              "numbers). Every other office reconciled and wrote normally."),
        remediation=_rm.make_remediation(
            reason="; ".join(f"{k}: {v[:200]}"
                             for k, v in sorted(mismatch.items())),
            fix="The other offices reconciled, so the pull and the dashboard "
                "are fine: compare this office's Order Log (owner filter, "
                "60-day window) with its 0-30 row on ATTTRACKER-B2B / CHURN "
                "RATES. A re-run closes this once the two agree.",
            link="https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "ATTTRACKER-B2B/CHURNRATES",
            message="Churn for " + who + " doesn't match the B2B Churn Rates "
                    "dashboard, so that office's churn tab wasn't refreshed "
                    "today. The other offices are current."))


def _behind_manifest(_rm, behind: dict, mismatch: dict | None = None) -> None:
    """The source notice for offices CHURNRATES is ≥2 days behind on (and none
    missing outright). Same id as the missing-owner notice, so one clean run
    closes either; its own words, because the fix is the extract schedule, not
    the owner filter."""
    who = ", ".join(sorted(behind))
    _rm.write_manifest(
        CHURN_SOURCE_ID, failed=sorted(set(behind) | set(mismatch or {})),
        kind="source",
        note=("The Churn Rates dashboard is ≥2 days behind for: " + who
              + " — it matches our two-day-old window. Those offices were "
                "skipped (their churn tabs hold the previous run's numbers: "
                "stale, not wrong). Every other office reconciled and wrote "
                "normally."),
        remediation=_rm.make_remediation(
            reason="; ".join(f"{k}: {v[:200]}" for k, v in sorted(
                dict(behind, **(mismatch or {})).items())),
            fix="Our Order Log pull is fine for this office — shifted two days "
                "it matches the dashboard. The CHURNRATES side has not "
                "refreshed for it: check the ATTTRACKER-B2B extract schedule "
                "(last refresh). Once the dashboard is current, re-run "
                "vantura_churn; a re-run before that will skip the office "
                "again.",
            link="https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "ATTTRACKER-B2B/CHURNRATES",
            message="The B2B Churn Rates dashboard is 2+ days behind for "
                    + who + ", so that office's churn tab wasn't refreshed "
                    "today. The other offices are current."))


def _ok_manifest() -> None:
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest(REPORT_ID, kind="report", ok=True,
                           note="Churn + Activations reconciled and written.")
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
