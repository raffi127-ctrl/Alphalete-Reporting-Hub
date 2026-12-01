"""Data-needs manifest — each report DECLARES the Tableau pulls it requires.

SHADOW-ONLY. Nothing on the live 4am path imports this. See README.md.

The morning harvest list is the UNION of the DataNeeds of today's scheduled
tableau reports (`scheduled_data_needs`). No human eyeballs Tableau each morning.

Why the needs live HERE (not inside each report's pull.py, yet): the hard
shadow constraint forbids touching any existing report file. So the declarations
are mirrored here as the shadow stand-in for the eventual per-report
`data_needs(target_date)` hook. Each entry is annotated with its source
file so the migration to in-report declarations is mechanical, and
`verify_registry_against_source()` cross-checks the mirror hasn't drifted.

This module imports NOTHING heavy (no patchright / browser stack), so manifest
derivation is cheap and safe to import anywhere.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional


# --------------------------------------------------------------------------
# DataNeed — one unique Tableau pull identity
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class DataNeed:
    workbook: str            # human label, e.g. "ATTTRACKER2_1-D2D/CHURN"
    view_url: str            # FULL url incl. the custom-view GUID
    crosstab_sheet: str      # worksheet name clicked in the Download->Crosstab dialog
    filters: Mapping = field(default_factory=dict)  # CANONICAL filter identity (see cache_key)
    pull_mode: str = "saved_view"    # "saved_view" | "url_params" | "pre_export"
    org_wide: bool = False   # True ONLY if org-scoped AND safe to slice across reports
    date_col: Optional[str] = None   # column the readiness probe scans (None = no date probe)
    min_rows: int = 1        # readiness floor
    label: str = ""          # short human label for logs / diff output

    def __post_init__(self):
        # frozen dataclass: normalize filters to a plain dict once, immutably.
        object.__setattr__(self, "filters", dict(self.filters or {}))


# --------------------------------------------------------------------------
# Cache key — the FULL filter identity, not just the view (CRITICAL, §3)
# --------------------------------------------------------------------------
# Volatile URL params that must NOT affect identity (they change per-open but
# not the underlying data): :iid (session index), :refresh, :embed, :toolbar…
_VOLATILE_PARAM = re.compile(r"[?&]:(?:iid|refresh|embed|toolbar|origin|display_count|showVizHome)=[^&]*")


def _normalize_url(url: str) -> str:
    """Strip volatile params so two opens of the same view hash identically.
    Keeps the site/workbook/view GUID/view-name path — that IS the identity for
    a saved custom view."""
    u = url.strip()
    u = _VOLATILE_PARAM.sub("", u)
    u = u.rstrip("?&")
    return u


def _canonical(filters: Mapping) -> Dict[str, str]:
    """Normalize a filter dict to a stable identity: sorted keys, ISO dates,
    upper-cased names. Empty for a saved view (identity is the URL)."""
    out: Dict[str, str] = {}
    for k in sorted(filters or {}):
        v = filters[k]
        if isinstance(v, (dt.date, dt.datetime)):
            v = v.isoformat()[:10]
        else:
            v = str(v).strip()
            # dates like 2026-07-12 or 07/12/2026 -> ISO
            m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", v)
            if not m:
                m2 = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", v)
                if m2:
                    mo, d, y = m2.groups()
                    v = f"{y}-{int(mo):02d}-{int(d):02d}"
            # name-ish values -> upper so "Rafael Hidalgo" == "RAFAEL HIDALGO"
            if re.search(r"[A-Za-z]", v) and not v.startswith("20"):
                v = v.upper()
        out[str(k)] = v
    return out


def cache_key(need: DataNeed) -> str:
    """Stable 16-hex sha256 over (normalized view_url, sheet, canonical filters,
    pull_mode) — NOT the view alone. Two reports wanting the same view at
    different weeks/owners never collide; a date-param report can never be
    silently served another week's rows."""
    payload = {
        "view_url": _normalize_url(need.view_url),
        "sheet": need.crosstab_sheet,
        "filters": _canonical(need.filters),
        "pull_mode": need.pull_mode,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def dedupe_by_cache_key(needs: List[DataNeed]) -> List[DataNeed]:
    """Collapse identical pulls (same cache_key) to one, preserving order."""
    seen: Dict[str, DataNeed] = {}
    for n in needs:
        seen.setdefault(cache_key(n), n)
    return list(seen.values())


# --------------------------------------------------------------------------
# The churn / daily-metrics cluster's declared needs (mirror of the real
# pull-module constants; source file cited on each entry).
# --------------------------------------------------------------------------
_T = "https://us-east-1.online.tableau.com/#/site/sci/views/"
_D2D = "ATTTRACKER2_1-D2D/CHURN"          # New-Internet + Wireless churn workbook
_B2B = "ATTTRACKER-B2B/CHURNRATES"        # B2B churn workbook (0-30/30/60/90/120)
_NDS = "NDS-SNRES-ATT-OOFWorkbook/CHURNRATES"  # NDS churn workbook
_ICD = "ICD Churn"                        # worksheet for D2D + B2B
_NDS_WS = "Churn Rates (ICD)"             # worksheet for NDS

# Local Office (Raf) — automations/{new_internet,wireless}_churn/pull.py
NEED_NI_LOCAL = DataNeed(_D2D, _T + _D2D + "/6a425046-e284-4e60-9ffa-7656aa7b9776/INTLocalOffice?:iid=2", _ICD, label="NI churn — Raf local office")
NEED_WL_LOCAL = DataNeed(_D2D, _T + _D2D + "/237d7959-bef0-40df-8697-8d879fe22560/WirelessLocalOffice?:iid=1", _ICD, label="WL churn — Raf local office")

# Captainship (Raf's team) — automations/captainship_churn/pull.py
NEED_NI_CAP = DataNeed(_D2D, _T + _D2D + "/6ec93f81-ef80-4604-ab2f-1b2fe55f8198/RAFSTEAMCHURN?:iid=1", _ICD, label="NI churn — Raf captainship")
NEED_WL_CAP = DataNeed(_D2D, _T + _D2D + "/5ac5e7e6-50e0-4965-b619-8031c65e96cd/RafWirelessTeam?:iid=1", _ICD, label="WL churn — Raf captainship")

# Owners Fiber — automations/owners_metrics_churn/pull.py (ARON view unused, omitted)
NEED_OWN_WAYNE = DataNeed(_D2D, _T + _D2D + "/2ad705af-af9a-4ae6-89e8-75dc9f3e4707/WAYNESTEAMCHURN?:iid=1", _ICD, label="Owners fiber — Wayne")
NEED_OWN_STARR = DataNeed(_D2D, _T + _D2D + "/ed79d85b-5a5d-45c6-9610-e7a3c3b29086/STARSTEAMCHURN?:iid=1", _ICD, label="Owners fiber — Starr")
NEED_OWN_CHAN = DataNeed(_D2D, _T + _D2D + "/42938560-8c7b-43c5-a897-2a851dda252e/CHANSTEAMCHURN?:iid=1", _ICD, label="Owners fiber — Chan")
NEED_OWN_TONY = DataNeed(_D2D, _T + _D2D + "/5115611a-86e9-4a5c-bab1-ccb5b85c546c/TONY%E2%80%99S%20TEAM%20CHURN?:iid=1", _ICD, label="Owners fiber — Tony")
NEED_OWN_SAHIL = DataNeed(_D2D, _T + _D2D + "/e8557aee-2a5b-4c68-a6ad-a1da1394e198/SAHIL%E2%80%99S%20TEAM%20CHURN?:iid=1", _ICD, label="Owners fiber — Sahil")

# Org-wide D2D + NDS churn (team/owner filter = All), saved by Megan 2026-07-12.
# Phase-2 collapse for the reports that scale with office count. NI covers fiber
# too (fiber owner churn IS New Internet churn — same '(copy)' color view).
NEED_D2D_NI_ALLTEAM = DataNeed(_D2D, _T + _D2D + "/907184c5-3782-4c32-92ff-919b63d5d402/INTAllTeams?:iid=1", _ICD, org_wide=True, label="D2D New Internet — ALL TEAMS (org-wide)")
NEED_D2D_WL_ALLTEAM = DataNeed(_D2D, _T + _D2D + "/66b10d0a-1bb2-441a-85b1-982977a9514e/WirelessAllTeams?:iid=1", _ICD, org_wide=True, label="D2D Wireless — ALL TEAMS (org-wide)")
NEED_NDS_ALLTEAM = DataNeed(_NDS, _T + _NDS + "/3c48ac2a-0ccf-4fa8-9a88-efb59f75e821/NDSAllTeamsChurn?:iid=1", _NDS_WS, org_wide=True, label="NDS — ALL TEAMS (org-wide)")

# Org-wide B2B churn (team filter = All — every B2B owner in ONE pull). The
# Phase-2 scaling lever: pull this once and slice per captainship in Python
# instead of N per-captain pulls. org_wide=True. Precedent: owners_metrics_churn
# already uses it (fetch_b2b_allteams) to backfill team-drifted reps.
NEED_B2B_ALLTEAM = DataNeed(_B2B, _T + _B2B + "/429cb06d-a32e-4d0e-bf06-9acb77587afd/ALLTEAMCHURN?:iid=1", _ICD, org_wide=True, label="Owners B2B — ALL TEAMS (org-wide)")

# Owners B2B (different workbook, 120-day bucket; Grand-Total row — hardest case)
NEED_OWN_CARLOS = DataNeed(_B2B, _T + _B2B + "/0482736c-3d78-4c45-9e60-e8c2052030ec/B2BCarlos_Churn?:iid=1", _ICD, label="Owners B2B — Carlos")
NEED_OWN_EVELIZ = DataNeed(_B2B, _T + _B2B + "/07fa54fe-2921-47ab-9e15-80c557f73341/B2BEveliz_Churn?:iid=1", _ICD, label="Owners B2B — Eveliz")
NEED_OWN_LUIS = DataNeed(_B2B, _T + _B2B + "/96ad6582-3f14-4874-a6cb-7175c6518ced/B2BLuis_Churn?:iid=1", _ICD, label="Owners B2B — Luis")
NEED_OWN_ATEF = DataNeed(_B2B, _T + _B2B + "/529e5c84-9f96-4de6-a1f7-e61537589ee7/B2BAtef_Churn?:iid=1", _ICD, label="Owners B2B — Atef")

# Owners NDS (different workbook AND worksheet)
NEED_OWN_KHALIL = DataNeed(_NDS, _T + _NDS + "/5c5501aa-98b3-48c5-b260-a8b405a16412/KhalilsCaptainship?:iid=1", _NDS_WS, label="Owners NDS — Khalil")
NEED_OWN_COLTEN = DataNeed(_NDS, _T + _NDS + "/32daf35c-78ac-480e-b7b7-e9c24bdacba8/ColtensCaptainshipChurn?:iid=1", _NDS_WS, label="Owners NDS — Colten")
NEED_OWN_JAIRO = DataNeed(_NDS, _T + _NDS + "/e20c59fb-dd0e-4c0e-af0b-ae803ccd1fc4/JairosCaptainship?:iid=1", _NDS_WS, label="Owners NDS — Jairo")

# Rashad (env-injected owner views into churn.run) — automations/rashad_metrics/run.py
NEED_NI_RASHAD = DataNeed(_D2D, _T + _D2D + "/39c6f9f5-77c8-4de6-909e-5db242f9ee4a/INTRashad?:iid=1", _ICD, label="NI churn — Rashad")
NEED_WL_RASHAD = DataNeed(_D2D, _T + _D2D + "/2a80ee2a-7471-47ae-a592-27832a6e0ff5/WirelessRashad?:iid=1", _ICD, label="WL churn — Rashad")

# Aya (env-injected owner views into churn.run) — automations/aya_metrics/run.py
NEED_NI_AYA = DataNeed(_D2D, _T + _D2D + "/d3238662-2bb4-4e1f-86d0-487f13cc320b/INTAYA?:iid=1", _ICD, label="NI churn — Aya")
NEED_WL_AYA = DataNeed(_D2D, _T + _D2D + "/43c24436-272f-444a-91b9-b7c467d19704/WirelessAYA?:iid=1", _ICD, label="WL churn — Aya")


# report_id (schedule_config.json) -> its declared needs.
# daily_metrics shells out to automations.churn.run (Raf local NI+WL).
REPORT_NEEDS: Dict[str, List[DataNeed]] = {
    "daily_metrics":         [NEED_NI_LOCAL, NEED_WL_LOCAL],
    "captainship_churn":     [NEED_NI_CAP, NEED_WL_CAP],
    # B2B DELIBERATELY ABSENT (Megan 2026-08-25) — see the note below.
    "owners_metrics_churn":  [NEED_OWN_WAYNE, NEED_OWN_STARR, NEED_OWN_CHAN,
                              NEED_OWN_TONY, NEED_OWN_SAHIL,
                              NEED_OWN_KHALIL, NEED_OWN_COLTEN, NEED_OWN_JAIRO],
    # office_metrics is THE case the harvest was built for (added 2026-08-25).
    # `offices.CHURN_USE_ALL_OFFICE` is True, so all 11 offices' churn metric
    # pulls the SAME two org-wide views and slices to its owner in Python. That
    # was 22 live pulls a day of 2 distinct views; harvested once at order 8 and
    # read by every office at order 27-36, it is 2. This is the multi-consumer
    # payoff — the opposite of the single-consumer views deliberately left out
    # below. Both constants already existed; they were simply never declared.
    "office_metrics":        [NEED_D2D_NI_ALLTEAM, NEED_D2D_WL_ALLTEAM],
    "rashad_metrics":        [NEED_NI_RASHAD, NEED_WL_RASHAD],
    "rashad_churn":          [NEED_NI_RASHAD, NEED_WL_RASHAD],
    "aya_metrics":           [NEED_NI_AYA, NEED_WL_AYA],
}

# WHAT DOES *NOT* BELONG IN THIS LIST, and why (Megan 2026-08-25, while cutting
# Tableau access after they flagged the account).
#
# THE RULE: everything in this list is pulled EVERY morning by harvest_prime
# whether or not anyone reads it. So —
#   * a view already in the list, still being scraped live by its report, is a
#     PURE DUPLICATE. Flipping that report to HARVEST_MODE=on halves it. Free.
#   * adding a NEW view whose only consumer pulls it ONCE saves NOTHING. It just
#     moves the same single pull from the report's slot to the harvest's. The
#     harvest only pays where a view has more than one consumer, or where the
#     pull is already being spent for somebody else.
#
# Dropped on that basis: owners_metrics_churn's three B2B captainship views.
# The report appends a WIRELESS product param to every B2B view (pull._wireless),
# so these URLs — declared before that param existed — hash to a different cache
# key than anything the report actually asks for. They were being pulled every
# morning and read by NOTHING: 3 accesses a day for nobody.
#
# Re-pointing them at the param-carrying URLs would cost MORE than it saves. A
# param-filtered need on a worksheet other needs share must be isolated onto its
# own login (harvester._isolation_groups — the fiber PSS pulls proved that state
# leaks between them), so those 3 pulls would go from riding a shared login to
# needing 3 extra sign-ins, to save 3 pulls the report makes exactly once.
#
# Not added for the same reason: owners_metrics_churn's ALLTEAM backfills
# (fiber / NDS / B2B) and its wireless-org view — one consumer, one pull each.
# And FIBER_ARON_URL is dead code: `aron` is not in run.REPORTS at all.
#
# NEED_OWN_CARLOS / _EVELIZ / _LUIS stay DEFINED above — proof.py and
# proof_orgwide.py reference them directly — they are just no longer harvested.

# The whole churn cluster, de-duplicated (18 distinct pulls).
CHURN_CLUSTER_NEEDS: List[DataNeed] = dedupe_by_cache_key(
    [n for needs in REPORT_NEEDS.values() for n in needs]
)


def _generated_needs() -> Dict[str, List[DataNeed]]:
    """Ledger-derived needs for every OTHER tableau report (Megan 2026-08-17).

    The hand-written REPORT_NEEDS above covers the churn cluster only. The rest
    of the ~92 tableau reports are generated from what they actually pulled —
    see automations/harvest/from_ledger.py. Absent until first generated, which
    is why this is a soft import: no ledger yet just means the 3am harvest
    covers the churn cluster and everything else live-scrapes as it does today.
    """
    try:
        from automations.harvest.needs_generated import REPORT_NEEDS_GENERATED
        return REPORT_NEEDS_GENERATED
    except Exception:
        return {}


def needs_for_report(report_id: str) -> List[DataNeed]:
    """Hand-written declarations win over generated ones — a curated entry
    carries filters/org_wide/date_col the ledger can't infer."""
    return REPORT_NEEDS.get(report_id) or _generated_needs().get(report_id, [])


_HERE = object()


def scheduled_data_needs(target_date: dt.date, cfg=None,
                         machine=_HERE) -> List[DataNeed]:
    """The morning harvest list = union of today's scheduled tableau reports'
    DataNeeds, de-duplicated by cache_key. Non-tableau reports declare nothing.

    Reads the SAME registry the orchestrator uses (registry.scheduled_today).
    Imports the registry lazily so this module stays browser-free.

    ONLY THIS BOX'S REPORTS by default (lucy-cleanup 3.1, 2026-12-01). The
    cache is a folder on the machine that pulled it, so a need whose report
    runs on another Lucy is a pull nobody can read. This used to union every
    machine (machine=None), and Lucy 1's 4am prime downloaded Rashad's and
    Aya's two churn views each morning for rashad_metrics / aya_metrics, which
    run on Lucy 4 -- and slice the all-office views there anyway
    (offices.CHURN_USE_ALL_OFFICE). Four Tableau pulls a day read by nothing.
    Pass machine=None for the old all-machine union.
    """
    from automations.day_orchestrator import registry
    cfg = cfg or registry.load_config()
    if machine is _HERE:
        machine = registry.this_machine()
    todays = registry.scheduled_today(cfg, target_date, machine=machine)
    needs: List[DataNeed] = []
    for r in todays:
        if r.source_type != "tableau":
            continue
        needs.extend(needs_for_report(r.report_id))
    return dedupe_by_cache_key(needs)


def all_known_needs() -> List[DataNeed]:
    """Every need we know about, scheduled today or not — what a 3am
    harvest-everything pass pulls. Used by `harvest.run --all`."""
    pool: List[DataNeed] = list(CHURN_CLUSTER_NEEDS)
    for needs in _generated_needs().values():
        pool.extend(needs)
    return dedupe_by_cache_key(pool)
