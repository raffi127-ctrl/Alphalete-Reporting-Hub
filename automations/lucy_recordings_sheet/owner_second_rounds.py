"""Owner 2nd rounds - how many 2nd rounds each owner did THEMSELVES, as its own
scorecard in the daily LUCY recordings email (Raf's Loom, 2026-12-27: "have a
scorecard of how many second rounds an owner has done").

SOURCE: OwnerVille -> Executive Dashboard -> 1:1s -> (owner) -> Week by week ->
2nd round -> the Owner column beside Showed. That column is one JSON call per
office, any office id, no impersonation:
    prototypes.cfc?method=getRecruitInterviewReps&officeId=<office>
        &weekStart=<first day>&dateTo=<last day>&includeOwner=1&rqst=<token>
    -> rows, one per candidate: in2Showed (the 2nd round was held),
       iv2By (who did it), in2ShowedOwner (the owner did it).
Its held 2nd rounds equal AppStream's "Second Interviews Showed Up" (checked
12/21-12/26: every office with an owner in OwnerVille).

AFTERNOON column (Raf, #lucy-projects 2026-12-27: "a column for second rounds done
in the afternoon ... look at how many second rounds we have in the afternoon"): the
OFFICE's held 2nd rounds that started at 12 PM or later, in the office's own time.
Ranked by how many the owner did; nothing about offers or closing (Raf, same thread).

WHO IS LISTED: the org - the recordings bot's owners plus every owner on the Focus
Report (office-mapping.json). The bot alone misses owners who never sent a recording
(Algemar Kennel did 31 of 32 the week this was built).

Same week as the email (Monday .. yesterday). Some offices don't pick who did the
2nd round: an owner with some of those gets a *, and an office that marks NOBODY gets
a dash, never a 0.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from html import escape

# Same column widths as the 7-column tables under it in the email (680px: Owner 26%, the
# other six even), so the columns sit close and line up; 5 columns make it narrower
# (Megan 2026-12-27).
OWNER_PX, COL_PX = 177, 84
WIDTH_PX = OWNER_PX + 4 * COL_PX

SESSION_WAIT_S = 600        # each try waits at most this long for OwnerVille
RETRY_PAUSES_S = (120, 300)  # wait before the 2nd and the 3rd try

# This job's own browser folder. On the shared one it waited 30 minutes behind another
# report on 2027-01-01, gave up, and ~56 people got the email with an empty chart.
PROFILE_NAME = ".browser_profile__lucy_recordings_sheet"

# Four offices at a time (91 offices took ~10 s); each call gets two tries, 45 s each.
# Only the interviewer and the owner flag leave the page, no candidate names.
_JS = """async ([ids, rqst, a, b]) => {
  const out = {}, queue = [...ids];
  async function one(id) {
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 45000);
    try {
      const r = await fetch('/components/prototypes/prototypes.cfc?method=getRecruitInterviewReps'
        + `&officeId=${id}&weekStart=${a}&dateTo=${b}&includeOwner=1&rqst=${rqst}`,
        {credentials: 'include', signal: ctl.signal});
      const e = await r.json(), d = e.data || e, rows = d.rows || e.rows;
      if (d.success === false || !Array.isArray(rows)) throw new Error(d.message || e.message || 'no rows');
      const own = d.owner || e.owner || {};
      return {owner: own.found ? String(own.name || '') : '',
              held: rows.filter(x => x.in2Showed).map(x => [String(x.iv2By || ''), !!x.in2ShowedOwner, String(x.iv2Time || '')])};
    } finally { clearTimeout(timer); }
  }
  async function worker() {
    while (queue.length) {
      const id = queue.shift();
      for (let i = 0; i < 2; i++) {
        try { out[id] = await one(id); break; }
        catch (err) { out[id] = {error: String(err).slice(0, 120)}; }
      }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
  return out;
}"""


def fetch(office_ids: list, days: list) -> dict:
    """{office id: {"owner", "held": [[done by, owner did it, "HH:MM"], ...]} or {"error"}}."""
    from automations.b2b_dispositions.capture import capture_rqst
    from automations.shared.tableau_patchright import PROFILE_DIR, ownerville_session
    with ownerville_session(headless=True, session_wait_s=SESSION_WAIT_S,
                            profile_dir=PROFILE_DIR.parent / PROFILE_NAME) as page:
        rqst = capture_rqst(page)
        return page.evaluate(_JS, [sorted(office_ids), rqst,
                                   days[0].isoformat(), days[-1].isoformat()])


def fetch_with_retries(office_ids: list, days: list, log) -> dict:
    """fetch(), tried again when it breaks or no office at all could be read."""
    for pause in RETRY_PAUSES_S + (None,):
        try:
            raw = fetch(office_ids, days)
            if any("error" not in r for r in raw.values()):
                return raw
            why = "no office could be read: %s" % next(
                (r["error"] for r in raw.values()), "empty answer")
        except Exception as e:  # noqa: BLE001
            why = "%s: %s" % (type(e).__name__, str(e)[:300])
        if pause is None:
            raise RuntimeError(why)
        log("owner 2nd rounds: try failed (%s) - again in %ds" % (why, pause))
        time.sleep(pause)


def is_afternoon(hhmm: str) -> bool:
    m = re.match(r"(\d{1,2}):\d{2}", hhmm or "")
    return bool(m) and int(m.group(1)) >= 12


def _busy(done: dict, days: list) -> dict:
    """{office id: 2nd rounds held on these days} - AppStream's count, same as the
    email's first table."""
    want = {d.isoformat() for d in days}
    out = defaultdict(int)
    for (day, oid), n in done.items():
        if day in want:
            out[oid] += n
    return out


def org_owners(owners: list, offices: dict, confirmed: list, owner_of: dict,
               totals: dict, canon) -> list:
    """[(name, [office ids])] - the bot's owners, then the Focus Report's, each once.

    An owner whose listed office held nothing this week is looked up by name in
    AppStream: offices get new numbers and the lists lag (Algemar Kennel 23965 ->
    24362, Vincent Dodson 24290 -> 24332). Never an office the Focus Report gives to
    somebody else."""
    claimed = defaultdict(set)
    for e in confirmed:
        for n in (e.get("sheet_tab"), e.get("as_owner")):
            if n and e.get("office_id"):
                claimed[str(e["office_id"])].add(canon(n))
    by_name = defaultdict(list)
    for oid, name in owner_of.items():
        by_name[canon(name)].append(oid)
    people = [(re.sub(r"^i['\u2019]?m the owner,?\s*", "", o.get("name", o["id"]), flags=re.I),
               [o.get("name", "")], offices.get(o["id"]) or []) for o in owners]
    people += [(re.sub(r"\s*\(.*\)$", "", e.get("sheet_tab") or e.get("as_owner") or ""),
                [e.get("as_owner") or ""], [str(e["office_id"])])
               for e in confirmed if e.get("office_id")]
    out, taken = [], set()
    for name, other, ids in people:
        ids = [x for x in ids if totals.get(x)]
        if not ids:
            keys = {canon(n) for n in [name] + other if n}
            ids = sorted({x for k in keys for x in by_name.get(k, []) if totals.get(x)
                          and (x not in claimed or claimed[x] & keys)})
        ids = [x for x in ids if x not in taken]
        if ids:
            taken.update(ids)
            out.append((name, ids))
    return out


def table(people: list, totals: dict, raw: dict, canon) -> list:
    """[owner, done by the owner (None = unknown), office 2nd rounds, % by owner,
    office afternoon ones (None = unknown), not marked], most done by the owner first.
    canon: name -> canonical (ICD Aliases), so an owner listed as interviewer under
    another spelling still counts once that spelling is in the sheet."""
    out = []
    for name, ids in people:
        total = sum(totals[x] for x in ids)
        own = unmarked = noon = 0
        unread = False
        for x in ids:
            r = raw.get(x) or {"error": "not read"}
            if "error" in r or not r["owner"]:      # no read, or no owner there: can't tell
                unread = True
                continue
            me = canon(r["owner"])
            for by, is_owner, time in r["held"]:
                noon += is_afternoon(time)
                if is_owner or (by and canon(by) == me):
                    own += 1
                elif not by:
                    unmarked += 1
        total = max(total, own + unmarked)
        if unread:
            own = noon = None
        elif total and not own and unmarked >= total:
            own = None
        out.append([name, own, total, None if own is None or not total else round(own / total, 4), noon, unmarked])
    out.sort(key=lambda r: (r[1] is None, -(r[1] or 0), -(r[3] or 0), r[0]))
    return out


def html(rows: list, days: list, title: str = "LUCY · 2nd Rounds Done by the Owner") -> str:
    """The email section, first in the email, same look as the recordings
    table under it (Megan 12/27).
    No rows -> nothing at all: an empty chart never goes out (Megan 2027-01-01);
    run.py alerts the corrections channel instead."""
    if not rows:
        return ""
    from automations.lucy_recordings_sheet.run import _cell_color, _pct, even_columns, week_label
    head = (
        '<div style="font-family:Roboto,Arial,sans-serif;max-width:%dpx;margin-bottom:26px">'
        '<div style="background:#1F2A44;color:#fff;padding:14px 16px;font-size:18px;font-weight:bold">'
        '%s</div>'
        '<div style="background:#FFF4CC;border-left:5px solid #E0B84C;padding:10px 14px;margin:6px 0">'
        '<span style="font-size:22px;font-weight:bold;color:#1F2A44">%s</span>'
        '<span style="font-size:14px;color:#5B6478;padding-left:8px">· Week to date</span></div>'
        % (WIDTH_PX, escape(title), week_label(days)))
    num = lambda v: "—" if v is None else str(v)
    known = [r for r in rows if r[1] is not None]
    own, of = sum(r[1] for r in known), sum(r[2] for r in known)
    cards = [("Done by Owners", own), ("Office 2nd Rounds", sum(r[2] or 0 for r in rows)),
             ("% by Owner", _pct(own / of if of else None)),
             ("Office Afternoon", sum(r[4] or 0 for r in rows))]
    card_html = "".join(
        '<td style="background:#EEF2FA;padding:12px 8px;text-align:center;width:25%%">'
        '<div style="font-size:11px;color:#7A8294;font-weight:bold">%s</div>'
        '<div style="font-size:24px;color:#1F2A44;font-weight:bold">%s</div></td>' % c for c in cards)
    td = '<td style="text-align:center%s">%s</td>'
    body = []
    for i, (name, o, total, pct, noon, unmarked) in enumerate(rows):
        bg = "#F6F8FC" if i % 2 else "#FFFFFF"
        star = "*" if o is not None and unmarked else ""
        body.append('<tr style="background:%s"><td style="padding:6px 10px">%s</td>%s%s%s%s</tr>' % (
            bg, escape(name), td % (";font-weight:bold", num(o) + star), td % ("", num(total)),
            td % (";background:" + (_cell_color(pct, (0.5, 0.25)) or bg), _pct(pct)),
            td % ("", num(noon))))
    notes = ["Afternoon = started at 12 PM or later, office time."]
    if any(r[5] and r[1] is not None for r in rows):
        notes.append("* Some 2nd rounds have no interviewer picked in AppStream, so this could be higher.")
    if any(r[2] is None for r in rows):
        notes.append("All dashes = we can't open that office in OwnerVille.")
    if any(r[1] is None and r[2] is not None for r in rows):
        notes.append("— = we can't tell who did them.")
    return head + even_columns(
        '<table style="width:100%%;border-collapse:separate;border-spacing:4px"><tr>%s</tr></table>'
        '<table style="width:100%%;border-collapse:collapse;font-size:13px;margin-top:10px">'
        '<tr style="background:#2E3E61;color:#fff"><th style="text-align:left;padding:8px 10px">Owner</th>'
        '<th>Done by Owner</th><th>Office 2nd Rounds</th><th>%% by Owner</th><th>Office Afternoon</th></tr>'
        '%s</table><p style="margin:12px 0;font-size:12px;color:#5B6478">%s</p></div>'
        % (card_html, "".join(body), "<br>".join(notes)), 100.0 * OWNER_PX / WIDTH_PX)


NO_ACCESS = "Not authorized"     # OwnerVille: this login can't open that office


def section(owners: list, offices: dict, confirmed: list, owner_of: dict, done: dict,
            days: list, canon, log) -> tuple:
    """(html, ok). Never raises: OwnerVille being down must not cost the org its email.
    ok is False when an office that should have been readable wasn't; an office the
    login has no access to is a dash every day, not a failed run."""
    try:
        totals = _busy(done, days)
        people = org_owners(owners, offices, confirmed, owner_of, totals, canon)
        if not people:
            log("owner 2nd rounds: no 2nd rounds yet for %s - section left out" % days[0])
            return "", True
        raw = fetch_with_retries([x for _n, ids in people for x in ids], days, log)
        errors = {x: r["error"] for x, r in raw.items() if "error" in r}
        bad = {x: e for x, e in errors.items() if NO_ACCESS not in e}
        log("owner 2nd rounds: %d owner(s), %d office(s) read, no access to %s, failed: %s" % (
            len(people), len(raw) - len(errors), ", ".join(sorted(set(errors) - set(bad))) or "none",
            bad or "none"))
        rows = table(people, totals, raw, canon)
        for r in rows:
            log("  %-32s owner=%-4s office=%-4s pct=%-6s afternoon=%-4s not marked=%s" % tuple(
                "—" if v is None else v for v in r))
        return html(rows, days), bool(rows) and not bad
    except Exception as e:  # noqa: BLE001
        log("owner 2nd rounds NOT read: %s: %s" % (type(e).__name__, str(e)[:300]))
        return "", False
