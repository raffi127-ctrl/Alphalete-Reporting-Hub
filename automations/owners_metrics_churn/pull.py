"""Tableau pulls for the Owners Metrics Report churn tabs.

Each captainship gets ITS OWN pull (separate Tableau Crosstab download)
so the Grand Total row at the top of the Crosstab IS that
captainship's Captainship Avg. Pulling once with no captain filter and
splitting in Python would give a single combined Grand Total — not
useful.

All Fiber captainships share the same `ATTTRACKER2_1-D2D/CHURN`
workbook. B2B + NDS pull from different workbooks (TBD — Megan
sending URLs per phase).

Parser reuses the captainship_churn.pull.parse logic — data shape is
identical (per-ICD-owner rows + Grand Total office row).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

from automations.shared.tableau_patchright import download_crosstab_patchright as _dcp
from automations.shared import captainship_pins as _pins


def _dl(view_url, crosstab_sheet, out_path, verbose=False, page=None, pre_export=None):
    """Harvest cutover (DEFAULT-OFF): read the dated cache when HARVEST_MODE=on,
    else scrape live. A cache miss/stale/error falls through to the live pull, so
    with no env var behaviour is identical to today."""
    if os.environ.get("HARVEST_MODE", "off").strip().lower() == "on":
        from automations.harvest import adapter
        cached = adapter.try_cache_view(view_url, crosstab_sheet, out_path)
        if cached is not None:
            return cached
    return _dcp(view_url, crosstab_sheet, out_path,
                verbose=verbose, page=page, pre_export=pre_export)
from automations.captainship_churn import pull as _shared
from automations.new_internet_churn import pull as _ni_shared  # for _to_num
from automations.focus_office_att.aliases import alias_to_canonical


def _apply_alias(name: str, aliases: Optional[dict]) -> str:
    """Map a parsed rep name to its canonical sheet-tab name via the
    shared ICD Aliases sheet, if an aliases dict was provided.
    Returns the input unchanged when no aliases or no match.

    Megan 2026-05-29: Tableau pulled 'Mohammad Altom' on Khalil's tab
    while the sheet had 'Mohammed Altom' (spelling variant). Without
    alias resolution, the parser treats them as two different reps
    and the runner inserts a duplicate. Reading the aliases sheet at
    parse time bridges the two automatically.
    """
    if not aliases:
        return name
    return alias_to_canonical(name, aliases)

# ----- Fiber (Phase 1) -----------------------------------------------
# Custom views Megan saves in Tableau with Churn View = New Internet
# Churn View + Product Type = NEW INTERNET + Captain's Bonus Teams =
# <captain's team> baked in. Replace these GUIDs when she sends them.
FIBER_WAYNE_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "2ad705af-af9a-4ae6-89e8-75dc9f3e4707/WAYNESTEAMCHURN?:iid=1"  # re-saved 2026-06-05 (old view corrupted)
)
FIBER_STARR_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "ed79d85b-5a5d-45c6-9610-e7a3c3b29086/STARSTEAMCHURN?:iid=1"  # re-saved 2026-06-05 (old view corrupted)
)
FIBER_ARON_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "a1726231-fd1a-434a-8172-ede2567df3c0/ARONSTEAMCHURN?:iid=1"  # re-saved 2026-06-05 (old view corrupted)
)
FIBER_CHAN_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "42938560-8c7b-43c5-a897-2a851dda252e/CHANSTEAMCHURN?:iid=1"
)
FIBER_TONY_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "5115611a-86e9-4a5c-bab1-ccb5b85c546c/TONY%E2%80%99S%20TEAM%20CHURN?:iid=1"
)
FIBER_SAHIL_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "e8557aee-2a5b-4c68-a6ad-a1da1394e198/SAHIL%E2%80%99S%20TEAM%20CHURN?:iid=1"
)
# Pat y Jess (Eve, 2026-09-03). Hasta ese dia sus dos capitanias no tenian vista
# propia y el churn de New Internet era el UNICO de los cinco reportes que no se
# podia llenar: sus pestanas quedaron creadas y vacias esperando estas URLs.
FIBER_PAT_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "21834ed4-830f-4794-872c-da5e5dada5a6/PatsTeamNewInternetChurn?:iid=1"
)
FIBER_JESS_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "37b434f9-aee0-4331-83e6-99717ce36532/JessTeamNewInternetChurn?:iid=1"
)

# All-teams (org-wide) Fiber churn view — the base CHURN dashboard, which already
# defaults to 'New Internet Churn View' + Captain's Bonus Teams = All (Megan
# confirmed 2026-07-23), so it lists every Fiber rep across all teams. Used to
# backfill a rep on a captain's tab who's absent from that captain's own SAVED
# view: Blue Mendoza is a new rep on Starr's team who never got added to the
# STARSTEAMCHURN custom-view filter, so Starr's own pull dropped him. Same
# 'ICD Churn' worksheet + parse() as the per-captain Fiber pulls.
#
# VISTA GUARDADA 'AllTeamsNI' DESDE 2026-10-08 (Eve). El 10/6 el default de
# 'Churn View' de la vista pelada CHURN quedó en Wireless y la fila de Alex
# Touati (entra por acá, captainship_pins.ADOPTED) salió en las pestañas NI de
# Pat con sus números de WIRELESS. Fijar el parámetro en la URL no cargó
# ("saw 0 thumb(s)"), así que Eve guardó esta vista con Churn View = New
# Internet + Captain's Bonus Teams = (All). Si igual llega Wireless,
# run._export_is_wireless frena el relleno.
FIBER_ALLTEAM_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "64b2e285-d823-47db-8ba6-3c23ae9376b2/AllTeamsNI?:iid=1"
)

WORKSHEET = "ICD Churn"

PERIODS = _shared.PERIODS
fmt_units = _shared.fmt_units
parse = _shared.parse


# ----- Fiber WIRELESS (same captains, 'Wireless Churn - …' tabs) ------
# Eve 2026-07-28: the fiber captains wanted their WIRELESS churn filled the same
# way as their New Internet churn. There is NO per-captain wireless custom view
# in Tableau (Megan only ever saved per-captain NEW INTERNET views), so instead
# of asking her to build five more, we pull the ORG-WIDE wireless view ONCE and
# slice it per captainship in Python on the `Captain's Bonus Teams` column — the
# same SFDC team filter the per-captain NI views apply server-side.
#
# The view is AUTOMATION-WirelessChurn: the churn dashboard with
# `Churn View = Wireless Churn View` baked in (that parameter — not a
# Product Type override — is what drives the wireless formula; see
# wireless_churn/pull.py for the bug that taught us this). It is already proven
# in production by recruiting_report.opt_phase, which pulls it every week for
# the OPT wireless-churn rows, so we reuse its view id + worksheet rather than
# minting a sixth custom view.
#
# Its worksheet is "ICD Churn (Wireless)" — distinct from the "ICD Churn" sheet
# the New Internet views export — and it carries owner-level rows PLUS the
# `Captain's Bonus Teams` column we slice on.
FIBER_WIRELESS_ORG_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/CHURN/"
    "67ab7e84-5a66-43c9-a6e5-df2edcaf95e6/AUTOMATION-WirelessChurn?:iid=1"
)
WIRELESS_WORKSHEET = "ICD Churn (Wireless)"

# Report slug -> the `Captain's Bonus Teams` cell value for that captainship.
# Sourced from the live crosstab (2026-07-28), NOT guessed: the column carries
# "Wayne's Team" etc. with a curly-free apostrophe. Aron is absent (his tab is
# retired to 'x - Churn - Aron Corral'), so only the five active fiber captains
# are here — matching the five fiber entries in run.REPORTS.
FIBER_WIRELESS_TEAM = {
    "wayne": "Wayne's Team",
    "starr": "Starr's Team",
    "chan":  "Chan's Team",
    "tony":  "Tony's Team",
    "sahil": "Sahil's Team",
    "pat":   "Pat's Team",
    "jess":  "Jess's Team",
}

# One download per PROCESS, shared by all five wireless reports. run.py calls
# fetch_fn once per selected report; without this cache the identical org view
# would be scraped five times (~1 min each) for byte-identical bytes.
_WIRELESS_ORG_CSV: Optional[Path] = None


def fetch_fiber_wireless_org(out_path: Optional[Path] = None,
                             verbose: bool = False, page=None) -> Path:
    """Download the ORG-WIDE wireless churn crosstab (all captainships).

    Cached per process — the second..fifth caller gets the first pull's file.
    """
    global _WIRELESS_ORG_CSV
    out_path = out_path or (Path(tempfile.gettempdir())
                            / "owners_fiber_wireless_org.csv")
    if _WIRELESS_ORG_CSV is not None and _WIRELESS_ORG_CSV.exists():
        return _WIRELESS_ORG_CSV
    _dl(FIBER_WIRELESS_ORG_URL, WIRELESS_WORKSHEET, out_path,
        verbose=verbose, page=page)
    _WIRELESS_ORG_CSV = out_path
    return out_path


def _fmt_pct(num: float, denom: float, decimals: int = 2) -> Optional[str]:
    """Format a churn % the way Tableau's crosstab does: percentage to
    `decimals` places, round-half-up, trailing '%'. None when denom is 0."""
    from decimal import Decimal, ROUND_HALF_UP
    if not denom:
        return None
    pct = (Decimal(str(num)) / Decimal(str(denom))) * Decimal(100)
    q = pct.quantize(Decimal("1." + "0" * decimals) if decimals else Decimal("1"),
                     rounding=ROUND_HALF_UP)
    return f"{q}%"


def _team_col(header) -> int:
    """Index of the `Captain's Bonus Teams` column. Matched by PREFIX because
    the header carries a 'v2' suffix on some views and none on others."""
    return next(i for i, h in enumerate(header)
                if h.startswith("Captain's Bonus Teams"))


def parse_wireless_team(csv_path: Path, team_value: Optional[str] = None) -> dict:
    """Pivot the ORG-WIDE wireless crosstab, keeping only `team_value`'s rows.

    Same output shape as parse() so the shared fill helpers consume it unchanged.

    Two differences from the per-captain New Internet pulls:
      * The rows are sliced HERE (on the `Captain's Bonus Teams` column) instead
        of server-side by a saved view.
      * Tableau's own 'Grand Total' row is ORG-WIDE, so it is dropped and the
        Captainship Avg is RECOMPUTED from the sliced owners:
        num/denom = column sums, pct = num/denom in Tableau's format. Keeping
        Tableau's Grand Total would print the whole company's wireless churn on
        every captain's tab.

    team_value=None keeps every team (used for the moved-owner backfill, which
    looks a rep up by name regardless of which captainship she sits on now).
    """
    import csv as _csv
    with open(csv_path, "r", encoding="utf-16-le") as f:
        rows = list(_csv.reader(f, delimiter="\t"))
    if not rows:
        return {"office_total": {}, "reps": {}}

    header = [h.lstrip("﻿").strip() for h in rows[0]]
    rep_i = header.index("ICD Owner Name (rep)")
    team_i = _team_col(header)
    color_col = next((c for c in header if c.startswith("30-60 Color Churn")), None)
    if color_col is None:
        raise ValueError(f"No '30-60 Color Churn ...' column found in {header}.")
    color_i = header.index(color_col)
    metric_i = header.index("0-30 Day Churn") - 1
    period_cols = {p: header.index(f"{p} Day Churn") for p in PERIODS}

    reps: dict = {}
    matched_rows = 0

    for r in rows[1:]:
        if len(r) <= max(period_cols.values()):
            continue
        raw_name = r[rep_i].strip()
        if raw_name == "Grand Total":
            continue                       # org-wide total — recomputed below
        team = r[team_i].strip() if len(r) > team_i else ""
        # Route an adopted ICD onto their real captain's slice (the wireless
        # pull is org-wide and sliced here, so it can honour it; the per-captain
        # NEW INTERNET views filter server-side and cannot).
        # See captainship_pins.ADOPTED.
        team = _pins.route_team(team, raw_name)
        if team_value is not None and team != team_value:
            continue
        matched_rows += 1
        color = r[color_i].strip()
        metric = r[metric_i].strip()
        display_name = _shared._smart_title(raw_name)

        for period, col_i in period_cols.items():
            cell = r[col_i].strip()
            if not cell:
                continue
            slot = reps.setdefault(display_name, {}).setdefault(period, {})
            if color and color != "Total":
                slot.setdefault("color", color)
            # ACCUMULATE, never overwrite. One owner can appear under two
            # `Captain's Bonus Teams` values when his reps span captainships
            # (William Sassenberg sits on both Pat's and Starr's teams,
            # 2026-07-28). Within one team the color dimension also splits an
            # owner across rows, but each period lands in exactly one color row,
            # so a per-team slice never collides — only the all-teams parse
            # does, and overwriting there silently dropped his units.
            if metric == "Churn Rate (Unit vs Order)":
                if "pct" in slot:
                    slot["_multi"] = True   # two source rows → recompute below
                else:
                    slot["pct"] = cell
            elif metric == "Disconnect count (SPE/SP)":
                slot["num"] = (slot.get("num") or 0) + _ni_shared._to_num(cell)
            elif metric == "Activated SPE/SP":
                slot["denom"] = (slot.get("denom") or 0) + _ni_shared._to_num(cell)
            # Calculation1 (1) is a tableau normalizer — skip.

    # Any period fed by more than one source row needs its % recomputed from the
    # summed units; Tableau's per-row % only covers that row's slice.
    for periods_data in reps.values():
        for slot in periods_data.values():
            if slot.pop("_multi", False):
                recomputed = _fmt_pct(slot.get("num") or 0, slot.get("denom") or 0)
                if recomputed is not None:
                    slot["pct"] = recomputed

    if team_value is not None and not matched_rows:
        # A silent empty slice is the dangerous failure here: the fill would run
        # clean and write nothing. Almost always the team was renamed in SFDC
        # (e.g. "Wayne's Team" -> "Wayne's Team v2"), which FIBER_WIRELESS_TEAM
        # must then follow.
        raise ValueError(
            f"No rows for Captain's Bonus Teams == {team_value!r} in "
            f"{csv_path.name}. Teams present: "
            f"{sorted({(r[team_i] or '').strip() for r in rows[1:] if len(r) > team_i})}"
        )

    return {"office_total": _recompute_office_total(reps), "reps": reps}


def _recompute_office_total(reps: dict) -> dict:
    """Captainship Avg per period from the sliced owner rows: num/denom are
    column sums, pct is the Tableau-formatted ratio. Only emits a period some
    owner actually reports."""
    total: dict = {}
    for p in PERIODS:
        present = [d[p] for d in reps.values() if p in d]
        if not present:
            continue
        num = sum(c.get("num") or 0 for c in present)
        denom = sum(c.get("denom") or 0 for c in present)
        pct = _fmt_pct(num, denom)
        if pct is None:
            continue
        total[p] = {"num": num, "denom": denom, "pct": pct}
    return total


def make_wireless_parser(slug: str):
    """A parse_fn bound to one captainship's team value, for run.REPORTS."""
    team_value = FIBER_WIRELESS_TEAM[slug]

    def _parse(csv_path: Path) -> dict:
        return parse_wireless_team(csv_path, team_value)

    _parse.__name__ = f"parse_wireless_{slug}"
    _parse.is_wireless = True          # read by run._program_of
    return _parse


def parse_wireless_allteams(csv_path: Path) -> dict:
    """Every team's wireless rows — the moved-owner backfill source."""
    return parse_wireless_team(csv_path, None)


def fetch_fiber_wayne(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_wayne.csv"
    _dl(FIBER_WAYNE_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_fiber_starr(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_starr.csv"
    _dl(FIBER_STARR_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_fiber_aron(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_aron.csv"
    _dl(FIBER_ARON_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_fiber_chan(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_chan.csv"
    _dl(FIBER_CHAN_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_fiber_pat(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_pat.csv"
    _dl(FIBER_PAT_URL, WORKSHEET, out_path, verbose=verbose, page=page)
    return out_path


def fetch_fiber_jess(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_jess.csv"
    _dl(FIBER_JESS_URL, WORKSHEET, out_path, verbose=verbose, page=page)
    return out_path


def fetch_fiber_tony(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_tony.csv"
    _dl(FIBER_TONY_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_fiber_sahil(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_fiber_sahil.csv"
    _dl(FIBER_SAHIL_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


# ----- B2B (Phase 2) -------------------------------------------------
# Different Tableau workbook (ATTTRACKER-B2B/CHURNRATES) — 5-bucket
# (0-30 / 30 / 60 / 90 / 120 day) per-ICD churn shape. Total row
# labeled "Grand Total" in the Crosstab (megan called it "Total
# General" in the live view; the export label is "Grand Total").
#
# PRODUCT = WIRELESS ONLY (Eve 2026-08-19). Same views, same worksheet — the
# four B2B captainship tabs (Carlos / Eveliz / Luis / Atef) now report WIRELESS
# churn instead of whatever product mix each saved view opened on. The switch is
# a URL filter, not a new custom view: CHURNRATES matches
# `Product Type (Broken Out)` cleanly from the URL (proven in
# b2b_metrics.offices, which drives Carlos' and Atef's per-product churn posts
# off ONE saved view that way). A URL filter overrides the view's own product
# filter, so the saved views stay untouched and this stays reversible by
# dropping the param.
_B2B_PRODUCT_PARAM = "Product%20Type%20(Broken%20Out)=WIRELESS"


def _wireless(url: str) -> str:
    """Append the WIRELESS product filter to a CHURNRATES view URL."""
    return url + ("&" if "?" in url else "?") + _B2B_PRODUCT_PARAM


# RE-CREATED 2026-09-03 (Eve). The previous four B2B captainship custom views
# died on this workbook — Tableau itself said so, naming them in a banner the
# production pulls throw away: "An error occurred while loading the custom view
# Carlos Captainship. Re-create the custom view if this error persists." Carlos
# and Luis dropped three runs in a row that morning (06:24 / 06:49 / 07:12 CT,
# the initial pass plus both auto-retries) with an identical
# "Couldn't find the 'ICD Churn' sheet in the Crosstab dialog"; Eveliz's view
# survived, which is what ruled out the workbook. Third time this has happened
# (2026-08-13, and again here), so if a B2B churn pull fails this way, check the
# error banner before touching WORKSHEET — the sheet name is almost never what
# changed. Diagnostic: automations/owners_metrics_churn/probe_b2b_views.py
# (`lucy rerun b2b_views_probe`).
B2B_CARLOS_URL = _wireless(
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/"
    "0482736c-3d78-4c45-9e60-e8c2052030ec/B2BCarlos_Churn?:iid=1"
)
# Re-created by Eve 2026-09-03 as "B2BEveliz_Churn", replacing "EvelizWOVan"
# (867f88d3) when Carlos's and Luis's views on this workbook died — see
# B2B_CARLOS_URL. Hers was the one that never broke, so it is also the control
# that proves a pull failure is the view and not the workbook. FRAGILITY, still
# open from 2026-05-29: if her filter is a fixed include-list of names, an ICD
# added to her captainship in Tableau will NOT appear here until the view is
# re-saved; an exclude-list ("exclude Van") lets new ICDs flow through on their
# own.
B2B_EVELIZ_URL = _wireless(
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/"
    "07fa54fe-2921-47ab-9e15-80c557f73341/B2BEveliz_Churn?:iid=1"
)

# Luis Salazar — same B2B workbook, view filtered to his captainship team
# (added 2026-05-30 at Eve's request).
B2B_LUIS_URL = _wireless(
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/"
    "96ad6582-3f14-4874-a6cb-7175c6518ced/B2BLuis_Churn?:iid=1"
)

# All-teams B2B churn view (team filter = All) — every B2B owner regardless of
# captainship. Same CHURNRATES dashboard + "ICD Churn" crosstab as the per-captain
# B2B views above, so parse_b2b reads it unchanged. Used to BACKFILL an owner who
# moved captainships: reps change teams routinely (Megan 2026-07-09), and once a
# rep leaves a captain's SFDC team the per-captain pull no longer returns her even
# though her row is still on that captain's sheet tab — she'd silently go dark.
# Pulling her from here keeps the tab filling instead. (Proven view id — also used
# by recruiting_report.opt_phase_carlos.)
# WIRELESS (Eve 2026-08-19): swapped from ALLTEAMCHURN
# (429cb06d-a32e-4d0e-bf06-9acb77587afd, all products) to ALLTEAMWireless — the
# same CHURNRATES dashboard with WIRELESS baked in, which is what the four B2B
# captainship tabs report now. The product param is appended anyway so the pull
# does not depend on the saved view keeping its filter.
# RE-POINTED 2026-09-04, off a probe, not a guess. The GUID below replaces
# f800acd5-c7aa-4600-9a8c-522cd61af026 — same workbook, same view NAME, a
# different saved view, and the old one is DEAD. `lucy rerun allteam_guid_probe`
# loaded both as Raf on Lucy 1 and downloaded 'ICD Churn' off each:
#
#     f800acd5… (old):  1 owner,  Cruz Venegas ABSENT, Max Powell ABSENT
#                       + Tableau's own banner: "An error occurred while loading
#                         the custom view ALLTEAMWireless. Re-create the custom
#                         view if this error persists."
#     16d47259… (new): 93 owners, both PRESENT
#     in the OLD view only: 0 owners — so the new one is a strict SUPERSET and
#     no captainship loses anybody by this swap.
#
# One owner out of 93 is the same collapse the dead ALLTEAMSEXP view showed on
# 2026-09-03 (only Cody Lowery). This URL is the went-dark BACKFILL for all four
# B2B captainships, so while it was dead every backfill silently failed: a rep
# who moved captainships had no way back onto her old captain's tab, and her
# absence looked exactly like "she sells no wireless".
#
# THAT IS WHY CRUZ VENEGAS AND MAX POWELL WERE NOT PINNED. They were absent from
# Luis's view AND from this fallback, which is the textbook shape for a
# captainship_pins.NOT_IN_SOURCE entry — and the fallback was lying. A pin would
# have hidden a real bug permanently, for them and for whoever went dark next.
# Re-check Gary Whitaker II's pin (added 2026-09-03 on this same evidence).
#
# STILL A CUSTOM VIEW, so still mortal: this workbook has now killed its saved
# views three times (8/13, 9/3, and this). The durable fix is to hang the
# backfill off the BASE CHURNRATES view with a URL filter — what
# probe_b2b_views was written to test. Until that lands, a pull that suddenly
# returns ~1 owner means this GUID died too; run the probe before believing any
# went-dark finding built on it.
B2B_ALLTEAM_URL = _wireless(
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/"
    "16d47259-17b6-4ad0-8fd7-2de5081945b0/ALLTEAMWireless?:iid=1"
)


# Atef Choudhury, RE-CREATED 2026-09-03 (Eve) — his FIRST own view. Until now he
# had none (he was not in the Tableau captain dropdown), so his tab rode the
# all-teams pull narrowed to his three reps in Python, with the Captainship Avg
# recomputed from them because the file's Grand Total is the whole B2B org. With
# a real per-captain view that slicing is gone: parse_b2b reads his Grand Total
# as his captainship average directly, the way it does for the other three.
B2B_ATEF_URL = _wireless(
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/"
    "529e5c84-9f96-4de6-a1f7-e61537589ee7/B2BAtef_Churn?:iid=1"
)


# 2026-10-13: "Atef's Team" and "Carlos's Team" are GONE from the B2B
# Captain's Teams filter (Eve checked the dropdown: Blake, Cody, Devin, Eveliz,
# Luis, Luke, Ricky, Unassigned). Their saved views (B2B_ATEF_URL /
# B2B_CARLOS_URL) now load with nothing to filter on, so the crosstab lacks
# 'ICD Churn' and both tabs dropped. Eve chose to stop depending on the team
# filter: both now read the all-teams wireless view cut to their Org Sales
# Board block (make_b2b_board_roster_parser), the way Luke's does. Each to its
# own file so the three never race the moved-rep backfill's copy.
def fetch_b2b_atef(out_path=None, verbose: bool = False, page=None):
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_atef.csv",
        verbose=verbose, page=page)


def fetch_b2b_allteams(out_path: Optional[Path] = None,
                       verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_b2b_allteams.csv"
    _dl(B2B_ALLTEAM_URL, WORKSHEET, out_path,
                                 verbose=verbose, page=page)
    return out_path


B2B_PERIODS = ("0-30", "30", "60", "90", "120")


def fetch_b2b_luis(out_path: Optional[Path] = None,
                   verbose: bool = False, page=None) -> Path:
    """2026-11-03: "Luis's Team" stopped answering in Tableau the way Carlos's and
    Atef's did on 10/14: his saved view lost 'ICD Churn', and CaptainsTeam returns
    0 sheets for the team. He now reads the all-teams view cut to his Org Sales
    Board block (make_b2b_board_roster_parser), to its own file."""
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_luis.csv",
        verbose=verbose, page=page)


def fetch_b2b_carlos(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    """All-teams wireless view — see fetch_b2b_atef (2026-10-13)."""
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_carlos.csv",
        verbose=verbose, page=page)


def fetch_b2b_eveliz(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_b2b_eveliz.csv"
    _dl(B2B_EVELIZ_URL, WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def parse_b2b(csv_path: Path) -> dict:
    """Pivot the B2B Crosstab into office_total + per-ICD data.

    Differences from the Fiber/Captainship parse:
      * Owner column is 'Owner & Office'; the cell value is multi-line
        ('CAPTAIN NAME\\n [office]'). We split at the newline and
        title-case the name.
      * No 'Captain's Bonus Teams' column.
      * Five period columns: '0-30 Day' through '120 Day' (NO 'Churn'
        suffix).
      * Churn-rate metric row is labeled 'Churn Rate', not 'Churn
        Rate (Unit vs Order)'.
    """
    import csv as _csv
    with open(csv_path, "r", encoding="utf-16-le") as f:
        rows = list(_csv.reader(f, delimiter="\t"))
    if not rows:
        return {"office_total": {}, "reps": {}}

    header = [h.lstrip("﻿").strip() for h in rows[0]]
    rep_i = header.index("Owner & Office")
    color_col = next(
        (c for c in header if c.startswith("30-60 Color Churn")),
        None,
    )
    if color_col is None:
        raise ValueError(
            f"No '30-60 Color Churn ...' column found in {header}."
        )
    color_i = header.index(color_col)
    metric_i = header.index("0-30 Day") - 1
    period_cols = {p: header.index(f"{p} Day") for p in B2B_PERIODS}
    # SOME CHURNRATES views break the crosstab out by Rep as well as by owner.
    # ALLTEAMWireless does (~15.9k rows, one per owner x rep x metric); the
    # per-captain views do not (one row per owner x metric). With a Rep column,
    # plain assignment leaves the LAST rep's numbers standing as the owner's:
    # Atef's tab read 32.3% (10/31, one rep) on 2026-08-19/20 instead of 4.2%
    # (37/871, his ICD). Sum the rep rows and recompute the rate from the sums.
    by_rep = "Rep" in header

    office_total: dict = {}
    reps: dict = {}

    for r in rows[1:]:
        if len(r) <= max(period_cols.values()):
            continue
        raw_name = (r[rep_i] or "").strip()
        # 'CAPTAIN NAME\n [office]' → 'CAPTAIN NAME'
        bare_name = raw_name.split("\n")[0].strip()
        color = (r[color_i] or "").strip()
        metric = (r[metric_i] or "").strip()
        is_total = bare_name == "Grand Total"

        display_name = bare_name if is_total else _shared._smart_title(bare_name)

        for period, col_i in period_cols.items():
            cell = (r[col_i] or "").strip()
            if not cell:
                continue
            target = office_total if is_total else reps.setdefault(display_name, {})
            slot = target.setdefault(period, {})
            if not is_total and color and color != "Total":
                slot.setdefault("color", color)
            if metric == "Churn Rate":
                if by_rep:
                    slot.setdefault("_pcts", []).append(cell)
                else:
                    slot["pct"] = cell
            elif metric == "Disconnect count (SPE/SP)":
                val = _ni_shared._to_num(cell)
                if by_rep:
                    slot["num"] = (slot.get("num") or 0) + (val or 0)
                else:
                    slot["num"] = val
            elif metric == "Activated SPE/SP":
                val = _ni_shared._to_num(cell)
                if by_rep:
                    slot["denom"] = (slot.get("denom") or 0) + (val or 0)
                else:
                    slot["denom"] = val

    if by_rep:
        for bucket in list(reps.values()) + [office_total]:
            for slot in bucket.values():
                pcts = slot.pop("_pcts", None)
                denom = slot.get("denom")
                if denom:
                    slot["pct"] = "%.1f%%" % (100.0 * (slot.get("num") or 0) / denom)
                elif pcts and len(set(pcts)) == 1:
                    slot["pct"] = pcts[0]

    return {"office_total": office_total, "reps": reps}


def make_b2b_captainship_parser(roster):
    """parse_b2b narrowed to ONE captainship's roster, off the all-teams view.

    Why this exists (2026-08-18, Eve): Atef Choudhury got his own captainship,
    but he is not in the Tableau captain dropdown yet, so `CHURNRATES` has no
    `AtefCaptainship` custom view to point a per-captain pull at. His reps are
    "sueltos" — spread through the org-wide view. ALLTEAMCHURN already lists
    every B2B owner (it is the proven moved-rep backfill source), so read that
    and keep only his three.

    'Grand Total' from that file is the whole B2B org, which would print as his
    "Captainship Avg" — the one number on the tab nobody would catch as wrong.
    So office_total is RECOMPUTED from the roster's own disconnects over their
    own activations, which is what a captainship average is.

    Swap this for a plain per-captain fetch the day his view exists; the tab and
    everything downstream stay as they are.
    """
    want = {_ni_shared._norm_name(n) if hasattr(_ni_shared, "_norm_name")
            else " ".join(str(n).lower().split()) for n in roster}

    def _key(n):
        return " ".join(str(n or "").lower().split())

    def _parse(csv_path: Path) -> dict:
        parsed = parse_b2b(csv_path)
        reps = {n: d for n, d in parsed["reps"].items() if _key(n) in want}
        office: dict = {}
        for period in B2B_PERIODS:
            num = denom = 0
            seen = False
            for d in reps.values():
                slot = d.get(period) or {}
                if slot.get("num") is None and slot.get("denom") is None:
                    continue
                seen = True
                num += slot.get("num") or 0
                denom += slot.get("denom") or 0
            if not seen:
                continue
            office[period] = {
                "num": num, "denom": denom,
                "pct": ("%.2f%%" % (100.0 * num / denom)) if denom else "0.00%",
            }
        return {"office_total": office, "reps": reps}

    _parse.__name__ = "parse_b2b_captainship"
    # Read by run._program_of. Without it this closure is not `parse_b2b` by
    # identity, so it fell through to "fiber" and a went-dark rep on Atef's B2B
    # tab was looked for in the FIBER all-teams NEW INTERNET view — where a B2B
    # rep can never be, so she could never be backfilled (and a name that DID
    # collide would have printed NI churn on a B2B tab). Same trap the wireless
    # closures already dodge with `is_wireless` (Eve 2026-09-03).
    _parse.program = "b2b"
    return _parse


def make_b2b_board_roster_parser(captain: str):
    """make_b2b_captainship_parser, with the roster read from the captain's
    block on the Org Sales Board at PARSE time instead of typed here.

    For a B2B captainship that has no own CHURNRATES view yet — Luke Baldwin,
    2026-10-01 (Carlos asked for his captainship report; the board block is
    the roster of record, built by Eve). An owner added to or taken off the
    block lands on the tab the next morning with no code edit. Names are
    compared through the ICD Aliases sheet, so a board spelling ("Jeff Starr")
    still catches the Tableau one ("Jeffrey Starr").

    Raises if the block is missing or empty (board_roster refuses) — the runner
    skips this tab and flags it instead of filling it with the whole B2B org.
    The day his view exists, swap this for a plain fetch + parse_b2b, the way
    Atef's went on 2026-09-03."""
    def _parse(csv_path: Path) -> dict:
        from automations.carlos_captainship_headcount.roster import board_roster
        from automations.focus_office_att.aliases import load_aliases
        aliases = load_aliases()
        canon = lambda n: " ".join(  # noqa: E731
            str(alias_to_canonical(n, aliases) or n).lower().split())
        roster = {canon(n) for n in board_roster(captain)}
        keep = [n for n in parse_b2b(csv_path)["reps"] if canon(n) in roster]
        if not keep:
            raise RuntimeError(
                f"none of {captain}'s board owners are in the all-teams churn "
                f"file — a dead view or a spelling the ICD Aliases sheet "
                f"doesn't cover; NOT filling his tab with nothing")
        return make_b2b_captainship_parser(keep)(csv_path)

    _parse.__name__ = f"parse_b2b_board_{captain.lower()}"
    _parse.program = "b2b"
    return _parse


def fetch_b2b_luke(out_path: Optional[Path] = None,
                   verbose: bool = False, page=None) -> Path:
    """Luke has no own view: the all-teams wireless view, to its own file so it
    never races the moved-rep backfill's copy."""
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_luke.csv",
        verbose=verbose, page=page)


def fetch_b2b_blake(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    """Blake Welle, 2026-11-03: same as Luke, the all-teams wireless view cut to
    his Org Sales Board block, to its own file."""
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_blake.csv",
        verbose=verbose, page=page)


def fetch_b2b_jamis(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    """Jamis Garay, 2026-12-14: same as Blake, cut to his own board block."""
    return fetch_b2b_allteams(
        out_path or Path(tempfile.gettempdir()) / "owners_b2b_jamis.csv",
        verbose=verbose, page=page)


# ----- NDS (Phase 3) -------------------------------------------------
# Different Tableau workbook (NDS-SNRES-ATT-OOFWorkbook/CHURNRATES)
# AND a different worksheet name in the Crosstab dialog
# ('Churn Rates (ICD)' instead of 'ICD Churn'). Back to 4-bucket
# (0-30 / 30 / 60 / 90) shape like Fiber. Office row labeled
# 'Office/Organization Average' (not 'Grand Total'). Disconnect /
# activation metric labels also differ: 'Activated Wireless Lines'
# instead of 'Activated SPE/SP', plain 'Disconnect count' instead of
# 'Disconnect count (SPE/SP)'.
NDS_KHALIL_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES/"
    "5c5501aa-98b3-48c5-b260-a8b405a16412/KhalilsCaptainship?:iid=1"
)
NDS_COLTEN_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES/"
    "32daf35c-78ac-480e-b7b7-e9c24bdacba8/ColtensCaptainshipChurn?:iid=1"  # re-saved 2026-06-17 (old view 28f34b4b… returned Jairo's data)
)
NDS_JAIRO_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES/"
    "e20c59fb-dd0e-4c0e-af0b-ae803ccd1fc4/JairosCaptainship?:iid=1"
)
# All-teams (org-wide) NDS churn view — the UNFILTERED base CHURNRATES view (no
# per-captain custom-view suffix), so it lists every NDS rep across all teams.
# Used to backfill a rep who MOVED captainships (still on a captain's sheet tab
# but no longer in that captain's own pull): Jimmy Bonilla moved off Khalil's
# team to 'obsidian opulence, inc.' but stayed on Khalil's tab (Megan 2026-07-23).
# parse_nds strips the '[office]' suffix, so 'JIMMY BONILLA [obsidian opulence,
# inc.]' matches his sheet row 'Jimmy Bonilla'.
NDS_ALLTEAM_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES?:iid=1"
)
# Dana Iverson, 2026-12-08 (Rafael by mail, Eve): NDS captain, no saved custom
# view. "Dana's Team" exists in NDS Captain Teams (CaptainsTeam view, 12/8: Dana
# Iverson, David Robinson, Jayden Lewis, Kyle Campas, Mckinley Harris, Orlando
# Cantu, Steve McElwee), so the base CHURNRATES view takes it as a URL filter
# the same way nds_activation_rate does. make_nds_team_parser refuses a file
# with more owners than one team can have (the filter ignored = whole NDS site).
NDS_DANA_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES"
    "?NDS%20Captain%20Teams=Dana%27s%20Team&:iid=1"
)
NDS_WORKSHEET = "Churn Rates (ICD)"
NDS_PERIODS = ("0-30", "30", "60", "90")
# The view also publishes a '120 Day Churn' column since 2026-08; the three NDS
# tabs have no 120-day section, so it is read past on purpose.

# MATCH THE MEASURE ROWS ON A SET, NOT ONE LITERAL. On 2026-08-07 this view
# renamed both of them - 'Disconnect count' -> 'Disconnect Count Churn' and
# 'Activated Wireless Lines' -> 'Activated SPE/SP' - while 'Churn Rate' kept its
# name. That is the worst shape a source change can take: the % column kept
# filling, so all three NDS tabs read healthy, and the units column went blank
# for 13 days before anyone noticed (Eve 2026-08-19).
NDS_NUM_LABELS = {"disconnect count", "disconnect count churn",
                  "disconnect count (spe/sp)"}
NDS_DENOM_LABELS = {"activated wireless lines", "activated spe/sp"}


def fetch_nds_khalil(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_nds_khalil.csv"
    _dl(NDS_KHALIL_URL, NDS_WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_nds_colten(out_path: Optional[Path] = None,
                     verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_nds_colten.csv"
    _dl(NDS_COLTEN_URL, NDS_WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_nds_jairo(out_path: Optional[Path] = None,
                    verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_nds_jairo.csv"
    _dl(NDS_JAIRO_URL, NDS_WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def fetch_nds_dana(out_path: Optional[Path] = None,
                   verbose: bool = False, page=None) -> Path:
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_nds_dana.csv"
    _dl(NDS_DANA_URL, NDS_WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def _nds_office_from_reps(reps: dict) -> dict:
    """Captainship average = the kept owners' own disconnects over their own
    activations, per period (never an average of percentages)."""
    office: dict = {}
    for period in NDS_PERIODS:
        num = denom = 0
        seen = False
        for d in reps.values():
            slot = d.get(period) or {}
            if slot.get("num") is None and slot.get("denom") is None:
                continue
            seen = True
            num += slot.get("num") or 0
            denom += slot.get("denom") or 0
        if not seen:
            continue
        office[period] = {
            "num": num, "denom": denom,
            "pct": ("%.2f%%" % (100.0 * num / denom)) if denom else "0.00%",
        }
    return office


# One NDS captainship had 7-11 owners on 2026-12-08; the unfiltered view ~60.
NDS_TEAM_MAX_OWNERS = 25


def make_nds_team_parser(captain: str, max_owners: int = NDS_TEAM_MAX_OWNERS):
    """parse_nds for a download filtered by URL on NDS Captain Teams.

    If Tableau ignored the filter the file is the whole NDS site: more owners
    than max_owners -> raise, never fill a captain's tab with everyone. The
    office row is recomputed from the kept owners so it is the captainship's
    own average whatever the view's 'Office/Organization Average' covers."""
    def _parse(csv_path: Path) -> dict:
        parsed = parse_nds(csv_path)
        reps = parsed["reps"]
        if not reps:
            raise RuntimeError(f"{captain}'s NDS churn file has no owners — "
                               f"dead view or the team filter matched nobody")
        if len(reps) > max_owners:
            raise RuntimeError(
                f"{captain}'s NDS churn file has {len(reps)} owners (max "
                f"{max_owners}) — the 'NDS Captain Teams' URL filter was "
                f"ignored; NOT filling his/her tab with the whole site")
        return {"office_total": _nds_office_from_reps(reps), "reps": reps}

    _parse.__name__ = f"parse_nds_team_{captain.lower()}"
    _parse.program = "nds"
    return _parse


def fetch_nds_atef(out_path: Optional[Path] = None,
                   verbose: bool = False, page=None) -> Path:
    """Atef has no NDS captainship view: "Atef's Team" does not exist in NDS
    Captain Teams yet (Tableau has him under Khalil's Team, 2026-10-19). So the
    unfiltered all-teams CHURNRATES view, to its own file so it never races the
    moved-rep backfill's copy; make_nds_board_roster_parser cuts it down."""
    out_path = out_path or Path(tempfile.gettempdir()) / "owners_nds_atef.csv"
    _dl(NDS_ALLTEAM_URL, NDS_WORKSHEET, out_path,
                                  verbose=verbose, page=page)
    return out_path


def make_nds_board_roster_parser(captain: str):
    """parse_nds cut to the owners on the captain's Org Sales Board block — the
    NDS twin of make_b2b_board_roster_parser.

    Atef Choudhury, 2026-10-19 (Eve): his numbers are NDS now, but Sabrina
    Alicea and Dhyey Patel are still B2B and there is no "Atef's Team" in NDS.
    Reading his block means today's tab holds Atef alone, and each of the other
    two lands on it the morning Tableau moves them — no code edit. Owners on the
    block that the NDS view doesn't have are simply not there yet.

    The view's 'Office/Organization Average' is the whole NDS org, so
    office_total is RECOMPUTED from the kept owners' own disconnects over their
    own activations, same as the B2B roster parser."""
    def _parse(csv_path: Path) -> dict:
        from automations.carlos_captainship_headcount.roster import board_roster
        from automations.focus_office_att.aliases import load_aliases
        aliases = load_aliases()
        canon = lambda n: " ".join(  # noqa: E731
            str(alias_to_canonical(n, aliases) or n).lower().split())
        roster = {canon(n) for n in board_roster(captain)}
        parsed = parse_nds(csv_path)
        reps = {n: d for n, d in parsed["reps"].items() if canon(n) in roster}
        if not reps:
            raise RuntimeError(
                f"none of {captain}'s board owners are in the NDS all-teams "
                f"churn file — a dead view or a spelling the ICD Aliases sheet "
                f"doesn't cover; NOT filling his tab with nothing")
        office: dict = {}
        for period in NDS_PERIODS:
            num = denom = 0
            seen = False
            for d in reps.values():
                slot = d.get(period) or {}
                if slot.get("num") is None and slot.get("denom") is None:
                    continue
                seen = True
                num += slot.get("num") or 0
                denom += slot.get("denom") or 0
            if not seen:
                continue
            office[period] = {
                "num": num, "denom": denom,
                "pct": ("%.2f%%" % (100.0 * num / denom)) if denom else "0.00%",
            }
        return {"office_total": office, "reps": reps}

    _parse.__name__ = f"parse_nds_board_{captain.lower()}"
    _parse.program = "nds"
    return _parse


def parse_nds(csv_path: Path) -> dict:
    """Pivot the NDS Crosstab into office_total + per-ICD data.

    Differences from B2B parse:
      * No named header columns for owner/color/metric — they're
        positional (cols 0/1/2). The first labeled column is
        '0-30 Day Churn' at index 3.
      * Office row labeled 'Office/Organization Average' (NDS) vs
        'Grand Total' (Fiber/B2B).
      * Metric rows are matched against NDS_DENOM_LABELS (denom) +
        NDS_NUM_LABELS (num). Neither is matched as a single literal -
        this view has already renamed both of them once.
      * Owner cell is multi-line: 'NAME\\n[office]' (square brackets,
        no leading space) — split at newline.
    """
    import csv as _csv
    with open(csv_path, "r", encoding="utf-16-le") as f:
        rows = list(_csv.reader(f, delimiter="\t"))
    if not rows:
        return {"office_total": {}, "reps": {}}

    header = [h.lstrip("﻿").strip() for h in rows[0]]
    period_cols = {p: header.index(f"{p} Day Churn") for p in NDS_PERIODS}
    seen_metrics: set = set()

    office_total: dict = {}
    reps: dict = {}

    for r in rows[1:]:
        if len(r) <= max(period_cols.values()):
            continue
        raw_name = (r[0] or "").strip()
        bare_name = raw_name.split("\n")[0].strip()
        color = (r[1] or "").strip()
        metric = (r[2] or "").strip()
        metric_key = metric.casefold()
        seen_metrics.add(metric)
        is_total = bare_name == "Office/Organization Average"

        display_name = bare_name if is_total else _shared._smart_title(bare_name)

        for period, col_i in period_cols.items():
            cell = (r[col_i] or "").strip()
            if not cell:
                continue
            target = office_total if is_total else reps.setdefault(display_name, {})
            slot = target.setdefault(period, {})
            if not is_total and color and color != "Total":
                slot.setdefault("color", color)
            if metric == "Churn Rate":
                slot["pct"] = cell
            elif metric_key in NDS_NUM_LABELS:
                slot["num"] = _ni_shared._to_num(cell)
            elif metric_key in NDS_DENOM_LABELS:
                slot["denom"] = _ni_shared._to_num(cell)

    # A rename of either measure row must not pass silently again: with no units
    # the tabs still fill their % column and read perfectly healthy. Rep rows but
    # not one complete num/denom pair means the labels moved - say so, and name
    # what the view calls them now so the fix is one line.
    if reps and not any("num" in slot and "denom" in slot
                        for periods in reps.values()
                        for slot in periods.values()):
        raise ValueError(
            "NDS crosstab parsed rows but no units: no metric row matched "
            f"{sorted(NDS_NUM_LABELS)} (num) or {sorted(NDS_DENOM_LABELS)} "
            f"(denom). The view calls them {sorted(seen_metrics)} now - add "
            "the new spelling to those sets.")

    return {"office_total": office_total, "reps": reps}


# ----- All-teams churn sources (for backfilling reps who moved captainships) --
# program -> (all_teams_view_url, crosstab_worksheet, parse_fn). When an owner on
# a captain's churn tab is absent from that captain's own pull (she moved SFDC
# teams), the runner pulls the program's all-teams view here and re-fills her row
# from it. Only B2B has a proven all-teams churn view today; a moved Fiber/NDS
# owner still flags went-dark (unchanged) until their all-teams CHURN view id is
# added here.
ALLTEAMS_CHURN_SOURCE = {
    "b2b": (B2B_ALLTEAM_URL, WORKSHEET, parse_b2b),
    "fiber": (FIBER_ALLTEAM_URL, WORKSHEET, parse),      # wired 2026-07-23 (Blue Mendoza absent from Starr's saved view)
    "nds": (NDS_ALLTEAM_URL, NDS_WORKSHEET, parse_nds),   # wired 2026-07-23 (Jimmy Bonilla moved teams)
    # Fiber wireless already pulls org-wide and slices per team, so a rep who
    # moved captainships IS in the file — just under a different team value.
    # Re-reading it with no team filter finds her by name (2026-07-28).
    "fiber_wireless": (FIBER_WIRELESS_ORG_URL, WIRELESS_WORKSHEET,
                       parse_wireless_allteams),
}
