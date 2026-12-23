"""Tableau pull for the per-captain workbook — ONE session per run.

Reuses Rafael's extractors + URL templates verbatim (automations.fiber_activations.pull),
just parametrized per captain. A single run gathers:

  COUNTRY (global, written into all 5 tabs' orange table):
    - country activations = sum of EVERY team's 'CB Activations (<team>)' Grand
      Total (auto-discovered, like Raf's report — the whole country, not just the
      5 captains).
    - country EOW sales  = PRODUCT SALES SUMMARY 4WK, all product types except
      UPGRADE INTERNET.

  PER CAPTAIN (violet table, one tab each):
    - activations  = that captain's 'CB Activations (<team>)' Grand Total
                     (REUSES the same crosstab already pulled for the country sum
                     — no second download).
    - churn / appr = 'CB Appr + Churn (<team>)' Grand Total row.
    - EOW sales    = PSS filtered Captain's Bonus Teams v2 = "<team>'s Team".

LOGIN BUDGET (Megan 2026-08-17/18): this used to open a fresh Tableau login per
download — 20 a day, the worst report in the org. Now 8. The 13 CaptainsBonus
pulls (8 activations + 5 appr/churn) share ONE login, each on its own fresh
page; the 6 PSS pulls keep their own. PROVEN on the mini 2026-08-18 via
`lucy rerun session_proof_captainship` (A/B/A' hash diff, all 13 byte-identical:
output/logs/rerun-2026-08-18-120623-session_proof_captainship.log).

The old "fresh session per download" rule came from a real 2026-05-27 bug, but
it is NARROWER than it looked: it strikes repeat pulls of the SAME worksheet
differing only by URL query-param filters. The 13 differ by WORKSHEET NAME and
are safe. The 6 PSS pulls are all `Sales By ICD (Weekly View)` differing only by
a team/product param — exactly the leaking case — so they must NOT be folded in.
"""
from __future__ import annotations

import csv
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from automations.fiber_activations import pull as P
from automations.fiber_activations import captains as C
from automations.shared import captainship_pins as pins
from automations.shared.tableau_patchright import (
    close_shared_session, download_crosstab_patchright, shared_page,
    tableau_session,
)


@dataclass
class CaptainPull:
    team: str
    activations: int                 # Grand Total (today's running cumulative)
    per_day: Dict[str, int]
    churn: str                       # raw string e.g. "5.23%"
    appr: str                        # raw string e.g. "81.8%"
    eow: int                         # PSS Sales Total, "<team>'s Team" filtered


@dataclass
class CaptainsRunPull:
    captains: Dict[str, CaptainPull] = field(default_factory=dict)  # by team
    country_activations: int = 0     # sum of ALL discovered teams' Grand Totals
    country_per_day: Dict[str, int] = field(default_factory=dict)
    country_eow: int = 0             # PSS Sales Total minus UPGRADE INTERNET
    missing: list = field(default_factory=list)  # captains the dashboard lacked


def _owner(cell: str) -> str:
    """Owner name of a crosstab cell ('SAM PARK\\n[office]' -> 'SAM PARK')."""
    return " ".join((cell or "").split("[")[0].split())


def _adopted_moves(rows: Dict[str, Dict[str, dict]]) -> list:
    """[(from team, to team, owner, numbers)] for the owners Tableau still files
    under one captain although they already moved to another
    (shared/captainship_pins.ADOPTED, the rule the other metrics reports use).

    `rows` is {team: {owner: numbers}}. A pinned-out owner nobody adopted is not
    touched here: there is no captain to hand the numbers to.
    """
    moves = []
    for team, owners in rows.items():
        for owner, nums in owners.items():
            to = pins.route_team(f"{team}'s Team", owner)
            if pins.captain_key(to) != pins.captain_key(team):
                moves.append((team, to[:-len("'s Team")], owner, nums))
    return moves


def _activation_owner_rows(path: Path) -> Dict[str, dict]:
    """{owner: {"total": n, <day>: n}} of one 'CB Activations (<team>)' file."""
    _, _, cols = P._read_crosstab(path)
    with open(path, "r", encoding="utf-16-le") as f:
        rows = list(csv.reader(f, delimiter="\t"))[1:]
    name_i = cols.get("ICD Owner Name")
    total_i = next((cols[c] for c in P._TOTAL_COL_CANDIDATES if c in cols), None)
    if name_i is None or total_i is None:
        return {}
    out: Dict[str, dict] = {}
    for r in rows:
        if len(r) <= max(name_i, total_i):
            continue
        owner = _owner(r[name_i])
        if not owner or owner.lower() == "total":
            continue
        out[owner] = {"total": P._parse_int(r[total_i]),
                      **{d: P._parse_int(r[cols[d]]) for d in P.DAYS if d in cols}}
    return out


def _sales_owner_rows(path: Path) -> Dict[str, dict]:
    """{owner: {"total": n}} of one PSS 'Sales By ICD (Weekly View)' file: the
    owner's own Total row (rep = Total, product = Total)."""
    with open(path, "r", encoding="utf-16-le") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    header = [h.lstrip("\ufeff").strip() for h in rows[0]]
    prod_i = header.index("Product Type (Broken Out)")
    out: Dict[str, dict] = {}
    for r in rows[2:]:                       # row 1 is the Sales Total row
        if len(r) < len(header) or r[prod_i].strip() != "Total":
            continue
        if any(c.strip() not in ("Total", "") for c in r[1:prod_i]):
            continue                         # a rep's subtotal, not the owner's
        out[_owner(r[0])] = {"total": P._parse_int(r[len(header) - 1])}
    return out


def pull_run(today, scratch_dir: Optional[Path] = None,
             verbose: bool = False) -> CaptainsRunPull:
    scratch = scratch_dir or (Path(tempfile.gettempdir()) / "fiber_captains")
    scratch.mkdir(parents=True, exist_ok=True)

    url = P.build_cb_url(today)
    result = CaptainsRunPull()

    # --- COUNTRY activations: discover + sum every team (one CB Activations
    #     download per team, reused below for the per-captain violet). ---
    teams = P.discover_teams(url, verbose=verbose)
    if not teams:
        raise RuntimeError(
            "No 'CB Activations (<team>)' sheets in the Captain's Bonus Crosstab "
            "dialog — the view may have changed; can't pull activations.")

    # === PHASE 1 — every CaptainsBonus pull, ONE shared login ==================
    # Grouped deliberately: the shared context holds the Chrome profile, and a
    # tableau_session() opened while it is alive would collide on that same
    # profile ("already in use by another instance"). So ALL shared-session work
    # happens here, then the context is closed before any PSS pull. This is also
    # the exact order session_proof_captainship validated: 8 activations, then
    # the 5 appr/churn.
    team_act: Dict[str, P.TeamActivations] = {}
    for team in teams:
        out = scratch / f"cb_act_{team.lower().replace(' ', '_')}.csv"
        with shared_page(verbose=verbose) as pg:
            download_crosstab_patchright(url, f"CB Activations ({team})", out,
                                         verbose=verbose, page=pg)
        team_act[team] = P._extract_team_activations(out, team)

    result.country_activations = sum(t.grand_total for t in team_act.values())
    per_day = {d: 0 for d in P.DAYS}
    for t in team_act.values():
        for d, v in t.per_day.items():
            per_day[d] = per_day.get(d, 0) + v
    result.country_per_day = per_day

    # Owners who already changed captain but Tableau still files under the old
    # one: AFTER the country sum, which must not change.
    act_rows = {t: _activation_owner_rows(
        scratch / f"cb_act_{t.lower().replace(' ', '_')}.csv") for t in team_act}
    for src, dst, owner, nums in _adopted_moves(act_rows):
        if dst not in team_act:
            print(f"  ⚠ {owner}: no 'CB Activations ({dst})' sheet, left on {src}")
            continue
        for team, sign in ((src, -1), (dst, 1)):
            t = team_act[team]
            team_act[team] = P.TeamActivations(
                team=team, grand_total=t.grand_total + sign * nums["total"],
                per_day={d: v + sign * nums.get(d, 0)
                         for d, v in t.per_day.items()})
        print(f"  {owner}: {nums['total']} activations {src} -> {dst}")

    churn_appr: Dict[str, tuple] = {}
    for cap in C.CAPTAINS:
        if team_act.get(cap.team) is None:
            # Captain has no section on the dashboard this run — flag, don't crash
            # (mirrors Raf's missing_teams behavior).
            result.missing.append(cap.team)
            continue
        out = scratch / f"cb_churn_{cap.team.lower()}.csv"
        with shared_page(verbose=verbose) as pg:
            download_crosstab_patchright(url, f"CB Appr + Churn ({cap.team})",
                                         out, verbose=verbose, page=pg)
        churn_appr[cap.team] = P._extract_appr_churn(out)

    close_shared_session()      # release the profile before any PSS pull

    # === PHASE 2 — PSS, a SEPARATE login each ================================
    # All of these hit the SAME worksheet and differ only by URL query-param
    # filters. Under one context the next pull inherits the previous filter and
    # returns a wrong number with NO error (proven on fiber 2026-08-17). Explicit
    # tableau_session() so the isolation holds regardless of what
    # TABLEAU_SHARED_SESSION is set to. Do NOT merge these into phase 1.
    we_sunday = P.cycle_sunday(today).isoformat()
    pss_base = P.PSS_VIEW_URL_TMPL.format(we_sunday=we_sunday)
    out = scratch / "pss_country.csv"
    with tableau_session(verbose=verbose) as pg:
        download_crosstab_patchright(pss_base + P.PSS_PT_NO_UPGRADE,
                                     P.PSS_WORKSHEET, out, verbose=verbose,
                                     page=pg)
    result.country_eow = P._extract_pss_sales_total(out, exclude_upgrade=False)

    for cap in C.CAPTAINS:
        ta = team_act.get(cap.team)
        if ta is None:
            continue                      # already flagged in result.missing
        team_param = f"&Captain%27s%20Bonus%20Teams%20v2={cap.team}%27s%20Team"
        out = scratch / f"pss_{cap.team.lower()}.csv"
        with tableau_session(verbose=verbose) as pg:
            download_crosstab_patchright(pss_base + P.PSS_PT_ALL + team_param,
                                         P.PSS_WORKSHEET, out, verbose=verbose,
                                         page=pg)
        eow = P._extract_pss_sales_total(out, exclude_upgrade=False)

        churn, appr = churn_appr[cap.team]
        result.captains[cap.team] = CaptainPull(
            team=cap.team, activations=ta.grand_total, per_day=ta.per_day,
            churn=churn, appr=appr, eow=eow)

    sales_rows = {t: _sales_owner_rows(scratch / f"pss_{t.lower()}.csv")
                  for t in result.captains}
    for src, dst, owner, nums in _adopted_moves(sales_rows):
        if dst not in result.captains:
            print(f"  ⚠ {owner}: {dst} not pulled this run, left on {src}")
            continue
        result.captains[src].eow -= nums["total"]
        result.captains[dst].eow += nums["total"]
        print(f"  {owner}: {nums['total']} sales {src} -> {dst}")

    return result
