"""2nd rounds each owner did THEMSELVES, ranked inside one captainship (Raf
2026-12-27: "make this report for the captainship emails, so all the captains have
only their captainship in a ranking of how many 2nd rds the owner did").

Same numbers, same look and same week (Monday .. yesterday; on a Monday, all of last
week) as the scorecard in the LUCY recordings email:
automations/lucy_recordings_sheet/owner_second_rounds.py, which documents the source.

  WHO    the captainship's block on the Org Sales Board (knock_dispo_images.owner_names).
  OFFICE OwnerVille's own 1:1s owner list (prototypes.cfc?method=getOrgDirectory): it
         has the B2B and new offices our AppStream list lacks, and today's number for
         an office that changed. office-mapping.json only for an owner not in it.

One OwnerVille read serves every captain of the run. An owner whose office this login
can't open gets dashes, never a 0; a read that FAILED raises (the pending note).

    python -m automations.captainship_drafts.owner_second_rounds rafael [out_dir]
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

READ_ATTEMPTS = 2       # per run, not per captain: 14 captains must not wait 14 times

_DIRECTORY_JS = """async (rqst) => {
  const r = await fetch(`/components/prototypes/prototypes.cfc?method=getOrgDirectory&rqst=${rqst}`,
                        {credentials: 'include', signal: AbortSignal.timeout(60000)});
  const e = await r.json(), d = (e.data || {}).data || e.data || e;
  return (d.orgs || []).flatMap(o => o.offices || []).map(f => [String(f.officeId), String(f.ownerName || '')]);
}"""

_cache: dict = {}


def offices_of(names: List[str], directory: list, confirmed: list, canon) -> Dict[str, list]:
    """{name: [office ids]} - OwnerVille's owner list first, then the Focus Report's."""
    listed, mapped = defaultdict(set), defaultdict(set)
    for oid, owner in directory:
        if owner:
            listed[canon(owner)].add(str(oid))
    for e in confirmed:
        for n in (e.get("sheet_tab"), e.get("as_owner")):
            if n and e.get("office_id"):
                mapped[canon(n)].add(str(e["office_id"]))
    return {n: sorted(listed.get(canon(n)) or mapped.get(canon(n)) or []) for n in names}


def rows(names: List[str], offices: Dict[str, list], raw: dict, canon) -> list:
    """The scorecard's rows; owners we can't open go last, all dashes."""
    from automations.lucy_recordings_sheet import owner_second_rounds as osr
    seen, unseen, taken = [], [], set()
    for n in names:
        ids = [x for x in offices.get(n) or [] if "error" not in raw.get(x, {"error": ""})]
        if ids and taken & set(ids):
            continue                    # the same office under two spellings
        taken.update(ids)
        seen.append((n, ids)) if ids else unseen.append(n)
    totals = {x: len(raw[x]["held"]) for _n, ids in seen for x in ids}
    return osr.table(seen, totals, raw, canon) + [[n, None, None, None, None, 0]
                                                  for n in sorted(unseen)]


def roster(captain_key: str) -> List[str]:
    from automations.captainship_drafts import knock_dispo_images
    return knock_dispo_images.owner_names(captain_key)


def _read(days: list, first_key: str, logfn=print) -> tuple:
    """(offices, raw, canon) for every live captain's owners - one session."""
    from automations.b2b_dispositions.capture import capture_rqst
    from automations.captainship_drafts import config
    from automations.lucy_recordings_sheet import owner_second_rounds as osr
    from automations.lucy_recordings_sheet.run import _alias_canon, _confirmed_offices
    from automations.shared.tableau_patchright import ownerville_session
    names = set(roster(first_key))
    for c in config.CAPTAINS:
        try:
            names.update(roster(c.key))
        except Exception as e:  # noqa: BLE001 - that captain says so in their own section
            logfn(f"    2nd rounds: no roster for {c.key} ({type(e).__name__}: {e})")
    canon = _alias_canon()
    with ownerville_session(headless=True, session_wait_s=osr.SESSION_WAIT_S) as page:
        rqst = capture_rqst(page)
        directory = page.evaluate(_DIRECTORY_JS, rqst)
        if not directory:
            raise RuntimeError("OwnerVille's 1:1s owner list came back empty")
        offices = offices_of(sorted(names), directory, _confirmed_offices(), canon)
        ids = sorted({x for v in offices.values() for x in v})
        raw = page.evaluate(osr._JS, [ids, rqst, days[0].isoformat(), days[-1].isoformat()])
    logfn(f"    2nd rounds: {len(names)} owners, {len(ids)} offices read")
    return offices, raw, canon


def _read_once(days: list, key: str, logfn=print) -> tuple:
    slot = _cache.setdefault(days[-1], {"tries": 0, "data": None, "error": None})
    if slot["data"] is None:
        if slot["tries"] >= READ_ATTEMPTS:
            raise RuntimeError(slot["error"])
        slot["tries"] += 1
        try:
            slot["data"] = _read(days, key, logfn)
        except Exception as e:
            slot["error"] = f"OwnerVille 2nd rounds not read: {type(e).__name__}: {str(e)[:200]}"
            raise RuntimeError(slot["error"]) from e
    return slot["data"]


def captain_png(captain, today: dt.date, out_dir: Path, *, logfn=print) -> Optional[Path]:
    """The ranking as a picture. None = no owner of this captainship is visible in
    OwnerVille (a grey note, nothing to fix). Raises when the read failed."""
    from automations.captainship_drafts import config
    from automations.lucy_recordings_sheet import owner_second_rounds as osr
    from automations.lucy_recordings_sheet.owner_threads import render_png
    from automations.lucy_recordings_sheet.run import email_week
    days = email_week(today - dt.timedelta(days=1))
    names = roster(captain.key)
    offices, raw, canon = _read_once(days, captain.key, logfn)
    # Boarded for their knocks only, without an office of their own (Shealey Miller
    # runs Angel Padilla's): not an owner to rank.
    extra = set(config.EXTRA_KNOCK_OWNERS.get(captain.key, ()))
    names = [n for n in names if offices.get(n) or n not in extra]
    failed = {x: raw[x]["error"] for n in names for x in offices.get(n) or []
              if "error" in raw.get(x, {}) and osr.NO_ACCESS not in raw[x]["error"]}
    if failed:
        raise RuntimeError(f"2nd rounds not read for office(s) {failed}")
    table = rows(names, offices, raw, canon)
    for r in table:
        logfn("    %-28s owner=%-4s office=%-4s afternoon=%-4s not marked=%s" % tuple(
            "-" if v is None else v for v in (r[0], r[1], r[2], r[4], r[5])))
    if not any(r[2] is not None for r in table):
        return None
    out = Path(out_dir).resolve() / f"{captain.key}_owner_second_rounds.png"
    png = render_png(osr.html(table, days, f"{captain.display_name}'s Captainship · "
                                           "2nd Rounds Done by the Owner"), out, osr.WIDTH_PX)
    if png is None:
        raise RuntimeError("no Chrome to draw the 2nd rounds table")
    return Path(png)


if __name__ == "__main__":
    import sys
    from automations.captainship_drafts import config as _c
    dest = Path(sys.argv[2] if len(sys.argv) > 2 else "output/captainship_2nd_rounds")
    keys = [c.key for c in _c.CAPTAINS] if sys.argv[1] == "all" else sys.argv[1].split(",")
    for k in keys:
        print("==", k)
        print(captain_png(_c.BY_KEY[k], dt.date.today(), dest))
