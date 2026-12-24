"""Read-only audit: which captainship ICDs are in the reporting account's
ownerville Office Access list, and which are not.

No impersonation, no Sheet write, no Slack, no mail. It reads two things:

  * each captainship's roster off the Org Sales Board (the same
    discover_captainships / find_captainship path the drafts use, so the audit
    can never disagree with the report about who is on a captainship), and
  * the Office Access table on `index.cfm?p=901` of the account the reports log
    in as (`rhidalgo` — automations.shared.creds).

Grown out of output/knocks_access_audit.py, the one-off that produced the
2026-08-24 list for Eve's boss. Same reads, same matching; what is new is that
it RETURNS a structure instead of printing, so run.py can diff two days and say
what changed.

ONE WARNING, and it is the reason run.py waits before calling any of this:
every job on this machine shares its ONE ownerville session, and navigating to
the site root to mint a fresh `rqst` RE-ESTABLISHES that session in master mode. Do that while
the knocks capture is impersonating an office and you pull the floor out from
under it — the capture's next scrape silently reads the master office instead.
Never call read_office_access() from a scheduled job without going through
run.py's wait.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

def _captains_with_knocks() -> Tuple[str, ...]:
    """The captainships whose reports actually carry knock sections.

    DERIVED, not listed. This was a hardcoded six, and on 2026-09-04 Pat's and
    Jess's captainship went live carrying the same knock sections (flavor
    `fiber`) without anyone adding it here. For a week the watcher was blind to
    exactly the offices it exists to watch: on 2026-09-10 three of Jess's
    owners — Jess Lieberman, Ozzy Centeno, Sheree Rodriguez — fell out of her
    report and nothing anywhere said so. A captainship now joins the audit the
    same day it joins the report, off the one fact that decides both.

    rafael stays FIRST: his access is complete, so he is the control — if HIS
    row shows gaps, the audit is broken (stale session, renamed table), not the
    access list.
    """
    from automations.captainship_drafts import config as _config
    # Captain.sections, not SECTION_KINDS: it leaves out a kind still in
    # config.PREVIEW_KINDS, which is in nobody's report yet, so its owners are
    # not audited yet either (b2b's weekly, 2026-09-28).
    keys = [c.key for c in _config.CAPTAINS
            if {"daily_knocks", "knock_dispo"}
            & {k for _h, k in c.sections}]
    return tuple(sorted(keys, key=lambda k: (k != "rafael", keys.index(k))))


CAPTAINS = _captains_with_knocks()

OFFICE_ACCESS_URL = "https://v2.ownerville.com/index.cfm?p=901"
_ROOT_URL = "https://v2.ownerville.com/"
_TABLE = "table#promotingOffices"
_NEXT = "#promotingOffices_next"
MAX_PAGES = 20

# What an owner row can say.
OK = "ok"              # listed and granted — the report can pull this office
PENDING = "pending"    # listed, but the row's action still reads "request"
MISSING = "missing"    # not on the list under any spelling we can search for
MASTER = "master"      # the login's OWN office — reachable without a grant


def rosters(grid=None, *, is_terminated=None
            ) -> Dict[str, Tuple[Optional[str], List[str]]]:
    """{captain key: (block title, [owner display names])} off the Org Sales
    Board, in board order.

    Names keep the BOARD's spelling — the same string the email sub-headings
    and the knock boards show, so a diff of this audit lines up with what Eve
    sees in the report rather than with a canonical she never reads.

    Terminated ICDs are removed through the SAME drop_terminated the knock
    boards use, so the watch never announces (or counts) an office the report
    won't carry — 2026-09-11 it posted "granted — chan/Eric Martinez" for an
    office that had closed the day before."""
    from automations.captainship_drafts import knock_dispo_images as KD
    from automations.captainship_drafts import sales_board as sb
    from automations.org_sales_board import captainship as cap
    from automations.icd_sales_board.board_read import clean_name
    if grid is None:
        grid = sb._values()
    out: Dict[str, Tuple[Optional[str], List[str]]] = {}
    for key in CAPTAINS:
        token = sb.CAPTAIN_TOKEN[key]
        title = next((t for t, _h in cap.discover_captainships(grid)
                      if token in cap._cap_key(t).lower()), None)
        if title is None:
            out[key] = (None, [])
            continue
        anchor = cap.find_captainship(grid, title)
        names: List[str] = []
        seen = set()
        for _row, raw in list(anchor.leaderboard) + list(anchor.daily):
            name, _tags = clean_name(raw)
            k = " ".join(name.lower().split())
            if not name or k in seen:
                continue
            seen.add(k)
            names.append(name)
        # Owners boarded with this captainship without being in its block
        # (config.EXTRA_KNOCK_OWNERS — Nuri Burgos under Raf, 2026-09-14).
        # The report pulls them, so the watch must say when their access lands.
        from automations.captainship_drafts import config as _cfg
        for extra in (getattr(_cfg, "EXTRA_KNOCK_OWNERS", {}) or {}).get(key, ()):
            k = " ".join(str(extra).lower().split())
            if k and k not in seen:
                seen.add(k)
                names.append(extra)
        out[key] = (title, KD.drop_terminated(names, is_terminated))
    return out


def read_office_access(page) -> List[List[str]]:
    """Every row of the Office Access table, as lists of cell text.

    `page` is an ALREADY-OPEN ownerville page: the caller owns the session, and
    owns having waited for it.

    The DataTable paginates at 25 rows and the account is well past that, so the
    length selector is pushed to its maximum first. A read that skipped it would
    report two thirds of the captainships as unreachable — indistinguishable
    from access being revoked overnight, which is why a suspiciously short read
    raises instead of returning.

    That maximum is 100, not "all": on 2026-12-23 the account passed 100 offices
    and everything after the 100th (by office name) read as access LOST --
    Natalia Gwarda, "Zora Industries". So every page is read, and a read that
    does not add up to the footer's own total raises."""
    page.goto(_ROOT_URL, wait_until="domcontentloaded", timeout=30000)
    m = re.search(r"rqst=([A-Fa-f0-9_]+)", page.url)
    if not m:
        raise RuntimeError(f"no rqst after root nav: {page.url}")
    page.goto(f"{OFFICE_ACCESS_URL}&rqst={m.group(1)}",
              wait_until="domcontentloaded", timeout=30000)
    if "p=901" not in page.url:
        raise RuntimeError(f"bounced off p=901 -> {page.url}")
    page.locator(_TABLE).wait_for(state="visible", timeout=20000)
    page.wait_for_function(
        "() => {const r=document.querySelectorAll("
        "'table#promotingOffices tbody tr');"
        "return r.length>1 && !(r[0].textContent||'')"
        ".toLowerCase().includes('loading');}",
        timeout=45000)
    try:
        sel = page.locator("#promotingOffices_length select").first
        vals = [o.get_attribute("value") for o in sel.locator("option").all()]
        pick = "-1" if "-1" in vals else max(vals, key=lambda v: int(v or 0))
        sel.select_option(pick)
        page.wait_for_timeout(2500)
    except Exception:  # noqa: BLE001 — the short-read guard below catches it
        pass
    rows = _visible_rows(page)
    total = _stated_total(page)
    for _ in range(MAX_PAGES):
        if total is None or len(rows) >= total:
            break
        before = _info_text(page)
        page.locator(_NEXT).first.click(timeout=8000)
        for _wait in range(40):
            if _info_text(page) != before:
                break
            page.wait_for_timeout(250)
        else:
            break               # the page never turned: the check below says so
        rows += _visible_rows(page)
    if total is not None and len(rows) != total:
        raise RuntimeError(
            f"Office Access says {total} offices but {len(rows)} were read -- "
            "refusing to report the rest as lost access")
    if len(rows) <= 25 and not _table_is_complete(page, len(rows)):
        raise RuntimeError(
            f"Office Access read came back with only {len(rows)} row(s) — 25 is "
            "the table's default page size, so this is a half-loaded table, not "
            "the access list. Refusing to report it as one")
    return rows


def _table_is_complete(page, shown: int) -> bool:
    """True when the DataTable's own footer says every entry is on screen.

    The short-read guard above was written for Raf's login, which is well past
    25 offices. A SMALL login (Carlos's on Lucy 2 lists 18) can never pass it,
    so a one-office campaign_scan from that machine refused to run at all
    (Jamis, 2026-10-06). The footer reads "Showing 1 to 18 of 18 entries": when
    the total it states equals the rows we counted, the table is whole."""
    return _stated_total(page) == shown


def _visible_rows(page) -> List[List[str]]:
    out: List[List[str]] = []
    for tr in page.locator(f"{_TABLE} tbody tr").all():
        cells = tr.locator("td").all()
        if len(cells) >= 3:
            out.append([c.inner_text().strip() for c in cells])
    return out


def _info_text(page) -> str:
    try:
        return page.locator("#promotingOffices_info").first.inner_text(timeout=3000) or ""
    except Exception:  # noqa: BLE001 — no footer, no proof
        return ""


def _stated_total(page) -> Optional[int]:
    """The total in the table's footer, "Showing 1 to 100 of 123 entries"."""
    m = re.search(r"of\s+([\d,]+)\s+entries", _info_text(page))
    return int(m.group(1).replace(",", "")) if m else None


def classify(rosters_map, office_rows, aliases=None) -> dict:
    """{captain key: {"title": …, "owners": [{display, canonical, status, …}]}}

    Matching goes through the ICD Aliases sheet's own candidate list
    (get_search_candidates) — the same one the ownerville impersonation search
    uses. So "listed" here means "the report's own lookup would find this
    office", not "some string matched somewhere". An office present under a
    spelling the report cannot search for is NOT reachable and must not read as
    ok, or the watcher would announce an access that the build then fails on.

    An unmatched owner carries `near`: rows whose company/owner text contains
    their surname. That is what turns "not listed" into an actionable line —
    the 2026-08-24 audit is how we learned ownerville calls Wayne Rude "Floyd
    Rude" and Andre Burton "Andre Burton Jr"."""
    from automations.focus_office_att.aliases import (
        load_aliases, alias_to_canonical, get_search_candidates)
    aliases = load_aliases() if aliases is None else aliases
    listed = {" ".join((r[2] or "").lower().split()): r for r in office_rows}

    def find(display):
        for cand in get_search_candidates(display, aliases):
            row = listed.get(" ".join(cand.lower().split()))
            if row is not None:
                return cand, row
        return None, None

    from automations.focus_office_att.aliases import _norm_name
    from automations.weekly_knock_dispositions.offices import RAF as _RAF
    master = _norm_name(_RAF["name"])

    report = {}
    for key, (title, names) in rosters_map.items():
        owners = []
        for display in names:
            try:
                canonical = alias_to_canonical(display, aliases)
            except Exception:  # noqa: BLE001 — a broken alias sheet ≠ no audit
                canonical = display
            if _norm_name(canonical) == master:
                # The MASTER office never appears in its own Office Access
                # list: the login IS that office (11280), so the pull skips
                # impersonation entirely (knock_dispo_images.owner_cfgs draws
                # the same distinction, against the same RAF row, so the audit
                # and the build can't disagree about who the master is).
                # Without this, the watcher reported Raf as an access gap on
                # his own captainship — 12 of 13 when the truth is 13 of 13 —
                # and the one number that proves the audit is healthy would
                # have read as the first thing to go fix (2026-08-25).
                owners.append({"display": display, "canonical": canonical,
                               "status": MASTER, "matched": canonical,
                               "office": "", "company": "", "action": ""})
                continue
            cand, row = find(display)
            if row is None:
                surname = (display.split() or [""])[-1].lower()
                # Office number included on purpose: an owner can hold TWO
                # offices and have access to only one of them (Wayne Rude,
                # 19910 vs 21570 — the second was granted, the first errored,
                # 2026-08-25). Without the number the hint cannot tell you
                # WHICH office you actually got.
                # The ACTION column rides along too: a near-miss is only worth
                # an alias row if that office is actually granted. Otherwise
                # you would add the alias, the build would find the office, and
                # the impersonation would still fail — an alias papering over a
                # permission, which is the exact confusion of 2026-08-24.
                near = [f"{r[2]} (#{r[0]}"
                        + (f", {r[-1].strip()}" if (r[-1] or "").strip()
                           else ", granted") + ")"
                        for r in office_rows
                        if len(surname) > 2 and surname in (r[2] or "").lower()]
                owners.append({"display": display, "canonical": canonical,
                               "status": MISSING, "near": near[:4]})
                continue
            action = (row[-1] or "").strip()
            owners.append({
                "display": display, "canonical": canonical,
                "status": PENDING if re.search(r"request", action, re.I) else OK,
                "matched": cand,
                "office": row[0] if len(row) > 0 else "",
                "company": row[1] if len(row) > 1 else "",
                "action": action,
            })
        report[key] = {"title": title, "owners": owners}
    return report


def statuses(report) -> Dict[str, str]:
    """Flat {"<captain>/<owner display>": status} — the shape run.py snapshots
    and diffs. Keyed by captain AND name because an owner can sit on two
    captainships, and losing access on one of them is still news."""
    return {f"{key}/{o['display']}": o["status"]
            for key, block in sorted(report.items())
            for o in block["owners"]}


def counts(report) -> Dict[str, Tuple[int, int]]:
    """{captain key: (reachable, roster size)} — what the report's summary
    boards will be able to cover."""
    return {key: (sum(1 for o in block["owners"]
                      if o["status"] in (OK, MASTER)),
                  len(block["owners"]))
            for key, block in report.items()}


def audit(page, grid=None) -> dict:
    """The whole read, on an already-open ownerville page."""
    rmap = rosters(grid)
    rows = read_office_access(page)
    return {"offices": rows, "report": classify(rmap, rows)}
