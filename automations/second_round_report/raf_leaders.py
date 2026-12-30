"""Raf's office (ApplicantStream 11280): the same "2nd rounds & new starts by
leader and by month" page Carlos's office gets every morning (Carlos 2026-12-30:
"Make me one of these for RAFs office and send to the aplayers", then "Don't
look for his daily update. Grab his info from applicant stream").

All numbers come from ApplicantStream 11280:
  BY LEADER   Retention Details' per-person lists (appstream_people.pull), the
              leader = each person's Done By 2nd:
                conducted  = Second Interviews Showed Up
                offered    = Offered Job From Second Round
                accepted   = Total Daily Bob (on the day it was booked)
                new starts = Total New Starts Scheduled / New Starts Showed Up,
                             start days that have come; the WE columns are the
                             starts booked for the weeks ahead
  BY MONTH    the funnel board's 'Daily Log' counts for 11280 (2nd Showed, Job
              Offered, BOB, NS Scheduled, NS Showed), summed by month.
One table: Raf's office is one team.

    lucy rerun second_round_report --raf-leaders                      # picture only
    lucy rerun second_round_report --raf-leaders --text-now aplayers  # NEW A Players

Reads only. Texts only with --text-now, and only the A Players chain (Carlos
12/30: "whenever you resend only resend on Aplayers"). Needs the ApplicantStream
session, so it runs on Lucy 2.
"""
from __future__ import annotations

import datetime as dt
import html
import re
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

RAF_OFFICE = "11280"
TEAM = "AT&T"
WEEKS_AHEAD = 3
ROSTER = "Total Second Interviews"
SHOWED, OFFERED, BOB_L = "Second Interviews Showed Up", "Offered Job From Second Round", "Total Daily Bob"
LOOK_BACK = 45        # days of 2nd rounds read before the window, to name the leader of an early start
NS, NS_SHOWED = "Total New Starts Scheduled", "New Starts Showed Up"
NO_LEADER = "(no Done By)"


def _log(msg: str) -> None:
    print("[raf 2nd] " + msg, flush=True)


def leader(name: str) -> str:
    n = " ".join(str(name or "").split())
    if not n or re.match(r"^\d{1,2}/\d{1,2}", n):          # a date in the leader cell is no leader
        return NO_LEADER
    return n.title() if n == n.upper() or any(w[:1].islower() for w in n.split()) else n


def weeks_ahead(through: dt.date, n: int = WEEKS_AHEAD) -> List[Dict]:
    """The rest of through's own Mon-Sun week (only if any day is left), then
    the next n weeks -- the same columns as Carlos's page."""
    sun = through + dt.timedelta(days=6 - through.weekday())
    out = []
    if through < sun:
        out.append({"lo": through + dt.timedelta(days=1), "hi": sun, "this_week": True})
    for i in range(n):
        lo = sun + dt.timedelta(days=1 + 7 * i)
        out.append({"lo": lo, "hi": lo + dt.timedelta(days=6), "this_week": False})
    return out


def _same(a: Dict, b: Dict) -> bool:
    if a.get("email") and a["email"] == b.get("email"):
        return True
    if a.get("phone") and a["phone"] == b.get("phone"):
        return True
    return bool(a.get("name")) and a["name"] == b.get("name")


def fill_leaders(people: List[Dict]) -> int:
    """Lists with no leader column (BOB, some new-start pages) take the leader
    of that person's latest 2nd round on or before the row's day. Returns how
    many rows still have none."""
    roster = sorted((p for p in people if p["label"] == ROSTER and p["who"]), key=lambda p: p["day"])
    left = 0
    for p in people:
        if p["who"] or p["label"] == ROSTER:
            continue
        hit = [q for q in roster if q["day"] <= p["day"] and _same(p, q)]
        if hit:
            p["who"] = hit[-1]["who"]
        else:
            left += 1
    return left


def cal_offered(c: Dict) -> bool:
    """A calendar second-interview row says the job was offered (Carlos 12/30:
    "You can see if they got offered the job on the calendar")."""
    o, f = (c.get("offer") or "").strip().lower(), (c.get("follow") or "").strip().lower()
    if o == "no":
        return False
    return (o == "yes" or f.startswith("bob -")
            or bool(re.match(r"\s*(brought on board|in training|declined)", c.get("outcome") or "", re.I)))


def mark_offered(people: List[Dict], cals: Dict[dt.date, List[Dict]]) -> Tuple[int, int]:
    """Set p['offered'] on every showed person: on that day's offered list, or
    their calendar row says offered. Returns (from the list, from the calendar only)."""
    by_list = by_cal = 0
    offered = [q for q in people if q["label"] == OFFERED]
    for p in people:
        if p["label"] != SHOWED:
            continue
        on_list = any(q["day"] == p["day"] and _same(p, q) for q in offered)
        cal = [c for c in cals.get(p["day"], [])
               if (p.get("phone") and c.get("phone") == p["phone"])
               or (p.get("name") and " ".join((c.get("name") or "").lower().split()) == p["name"])]
        on_cal = any(cal_offered(c) for c in cal)
        p["offered"] = on_list or on_cal
        by_list += on_list
        by_cal += (on_cal and not on_list)
    return by_list, by_cal


def read_calendars(days: List[dt.date]) -> Dict[dt.date, List[Dict]]:
    """Each day's calendar rows in 11280 (follow-up, Offer Position, outcome),
    read with the Daily Update fill's reader. Reads only."""
    from automations.applicant_tracker.applicantstream import session
    from automations.daily_update_fill import vantura as V
    out: Dict[dt.date, List[Dict]] = {}
    with session() as app:
        _log("calendar: office %s = %s" % (RAF_OFFICE, app.select_office(RAF_OFFICE)))
        for d in days:
            out[d] = V.read_calendar(app, d)
    return out


def summarize(people: List[Dict], first: dt.date, through: dt.date, ahead: List[Dict]) -> Dict:
    """people: dicts with day (date), label, who (Done By 2nd)."""
    inside = lambda p: first <= p["day"] <= through
    per: "OrderedDict[str, Counter]" = OrderedDict()
    tot = Counter()
    for p in people:
        k = {SHOWED: "sec", BOB_L: "acc", NS: "sch", NS_SHOWED: "sh"}.get(p["label"])
        if not k or not inside(p):
            continue
        per.setdefault(leader(p["who"]), Counter())[k] += 1
        tot[k] += 1
        if k == "sec" and p.get("offered"):      # offered = a showed person marked offered (mark_offered)
            per[leader(p["who"])]["off"] += 1
            tot["off"] += 1
    coming: Dict[str, List[int]] = {}
    coming_tot = [0] * len(ahead)
    for p in people:
        if p["label"] != NS or p["day"] <= through:
            continue
        for i, w in enumerate(ahead):
            if w["lo"] <= p["day"] <= w["hi"]:
                coming.setdefault(leader(p["who"]), [0] * len(ahead))[i] += 1
                per.setdefault(leader(p["who"]), Counter())
                coming_tot[i] += 1

    def blocks(c):
        b = {"conducted": c["sec"], "offered": c["off"], "accepted": c["acc"],
             "close_pct": c["acc"] / c["off"] if c["off"] else 0.0}     # Carlos 12/30: accepted / offered
        n = {"scheduled": c["sch"], "showed": c["sh"], "show_pct": c["sh"] / c["sch"] if c["sch"] else 0.0}
        return b, n
    ls = []
    for name, c in per.items():
        b, n = blocks(c)
        if b["conducted"] or b["offered"] or b["accepted"] or n["scheduled"] or any(coming.get(name, [])):
            ls.append((name, b, n, {}))
    ls.sort(key=lambda t: (-t[1]["conducted"], -t[1]["accepted"], t[0]))
    b, n = blocks(tot)
    return {"lo": first, "ahead": ahead,
            "teams": {TEAM: {"leaders": ls, "total": b, "ns": n, "ahead": coming, "ahead_total": coming_tot}}}


def daily_log(lo: dt.date, hi: dt.date) -> Dict[dt.date, Dict[str, int]]:
    from automations.second_round_report import run as R
    keep = R.OFFICE
    R.OFFICE = RAF_OFFICE
    try:
        return R.read_appstream(lo, hi)
    finally:
        R.OFFICE = keep


# ------------------------------------------------------------- render -----

def months_html(log: Dict[dt.date, Dict[str, int]], through: dt.date, goals: Dict[str, float]) -> str:
    from automations.second_round_report.months import band, BANDS
    out, tot = "", Counter()
    for m in range(1, through.month + 1):
        days = [d for d in log if d.year == through.year and d.month == m and d <= through]
        b = Counter()
        for d in days:
            b.update({"off": log[d].get("off", 0), "acc": log[d].get("bob", 0),
                      "sch": log[d].get("nss", 0), "sh": log[d].get("nsh", 0)})
        tot.update(b)
        last = (dt.date(through.year + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
        out += "<tr><td class='m'>%s%s</td>%s</tr>" % (dt.date(through.year, m, 1).strftime("%b"),
                                                       " so far" if last > through else "", _mcells(b, goals, band))
    out += "<tr class='tot'><td class='m'>%d so far</td>%s</tr>" % (through.year, _mcells(tot, goals, band))
    key = "".join("<i class='%s'>%s</i>" % (c, w) for c, _, w in BANDS)
    return ("<div class='sect'>%d BY MONTH <span>&nbsp;accept %% = accepted &divide; offered, show %% = showed "
            "&divide; scheduled</span></div><div class='stack' style='padding-top:8px'><table class='mon'>"
            "<tr><th class='m' rowspan='2'>Month</th><th class='a' colspan='6'>RAF'S OFFICE (11280)</th></tr><tr>"
            "<th class='a'>Offered</th><th class='a'>Accepted</th><th class='a'>Accept %%</th>"
            "<th class='a'>New starts<br>scheduled</th><th class='a'>New starts<br>showed</th><th class='a'>Show %%</th>"
            "</tr>%s</table></div><div class='key'>%s &nbsp;Goals: accept %d%%, show %d%%</div>"
            % (through.year, out, key, round(100 * goals["accept"]), round(100 * goals["show"])))


def _mcells(b, goals, band) -> str:
    if not (b["off"] or b["sch"]):
        return "<td class='na'>–</td>" * 6
    acc = b["acc"] / b["off"] if b["off"] else None
    sh = b["sh"] / b["sch"] if b["sch"] else None
    rate = lambda v, g: "<td class='p %s'>%s</td>" % (band(v, g), "–" if v is None else "%d%%" % round(100 * v))
    return ("<td>{:,}</td><td>{:,}</td>%s<td>{:,}</td><td>{:,}</td>%s" % (rate(acc, goals["accept"]), rate(sh, goals["show"]))
            ).format(b["off"], b["acc"], b["sch"], b["sh"])


def render(L: Dict, through: dt.date, weeks: int, months: str) -> str:
    from automations.second_round_report import run as R
    from automations.second_round_report.months import CSS as MONTHS_CSS
    ahead = L.get("ahead") or []
    n_next = sum(not w["this_week"] for w in ahead)
    T = L["teams"].get(TEAM) or {"leaders": [], "total": R.second_block([]), "ns": R.ns_block([])}
    none = [0] * len(ahead)
    coming = lambda ns: "".join("<td class='nx%s'>%d</td>" % ("" if n else " z", n) for n in ns)
    rows = ""
    for name, b, n, _k in T["leaders"]:
        rows += ("<tr><td class='nm'>%s</td><td>%d</td><td>%d</td><td>%d</td><td class='pc'>%s</td>"
                 "<td>%d</td><td>%d</td><td class='pc'>%s</td>%s</tr>"
                 % (html.escape(name), b["conducted"], b["offered"], b["accepted"],
                    R.pct(b["close_pct"]) if b["offered"] else "—", n["scheduled"], n["showed"],
                    R.pct(n["show_pct"]) if n["scheduled"] else "—", coming((T.get("ahead") or {}).get(name) or none)))
    b, n = T["total"], T["ns"]
    rows += ("<tr class='tot'><td class='nm'>Office total</td><td>%d</td><td>%d</td><td>%d</td><td class='pc'>%s</td>"
             "<td>%d</td><td>%d</td><td class='pc'>%s</td>%s</tr>"
             % (b["conducted"], b["offered"], b["accepted"], R.pct(b["close_pct"]), n["scheduled"], n["showed"],
                R.pct(n["show_pct"]), coming(T.get("ahead_total") or none)))
    head = "<tr class='th'><th class='nm' rowspan='2'>Leader</th><th class='grp' colspan='7'>LAST %d WEEKS</th>" % weeks
    if ahead:
        head += ("<th class='grp nx' colspan='%d'>NEW STARTS SCHEDULED<br>%sNEXT %d WEEKS</th>"
                 % (len(ahead), "THIS WEEK + " if len(ahead) > n_next else "", n_next))
    head += ("</tr><tr class='th'><th>2nd rounds<br>conducted</th><th>Offered</th><th>Accepted</th><th>Closing %%</th>"
             "<th>New starts<br>scheduled</th><th>New starts<br>showed</th><th>NS show %%</th>%s</tr>"
             % "".join("<th class='nx'>WE %d/%d%s</th>" % (w["hi"].month, w["hi"].day,
                                                          "<br>still to come" if w["this_week"] else "") for w in ahead))
    table = "<table class='att lead%s'>%s%s</table>" % (" four" if len(ahead) > 3 else "", head, rows)
    span = "%s – %s" % (L["lo"].strftime("%b %-d"), through.strftime("%b %-d, %Y"))
    body = ("<div class='band'><h1>RAF'S OFFICE <span>&middot; 2ND ROUNDS &amp; NEW STARTS BY LEADER</span></h1>"
            "<div class='wk'>Through %s</div></div>"
            "<div class='sect'>BY LEADER <span>&nbsp;%s</span></div>"
            "<div class='sub1'>Last %d weeks through %s, straight from ApplicantStream office 11280, by the leader in "
            "Done By 2nd. Offered = marked offered on the calendar (Offer Position Yes, a BOB follow-up, brought on board "
            "or declined) or on ApplicantStream's offered list. Accepted = BOB, on the day it was booked. "
            "Closing %% = accepted &divide; offered. "
            "New starts = ApplicantStream's new starts scheduled / showed up.%s</div><div class='stack'>%s</div>%s"
            % (through.strftime("%a %b %-d, %Y"), span, weeks, R._md(through),
               "<br>New starts scheduled = start days that have already come. WE columns = everyone scheduled to "
               "start that week." if ahead else "", table, months))
    return R._doc(body, MONTHS_CSS)


# ---------------------------------------------------------------- run -----

def main(text_now: Optional[str] = None, force: bool = False, out: Optional[str] = None, weeks: int = 4) -> int:
    from automations.second_round_report import run as R
    from automations.second_round_report import months as MO
    from automations.second_round_report import appstream_people as AP
    now = dt.datetime.now()
    through = now.date() - dt.timedelta(days=1)
    monday, first = R.week_window(through, weeks)
    ahead = weeks_ahead(through)
    end = ahead[-1]["hi"]
    start = first - dt.timedelta(days=LOOK_BACK)
    labels = lambda d: ([ROSTER] if d < first else [ROSTER, SHOWED, OFFERED, BOB_L, NS, NS_SHOWED] if d <= through
                        else [ROSTER, NS])
    raw = AP.pull(start, end, RAF_OFFICE, log=_log, labels_for=labels)
    people = [{"day": dt.date.fromisoformat(r[0]), "label": r[1],
               "who": "" if re.match(r"^\s*\d{1,2}/\d{1,2}", r[7] or "") else (r[7] or "").strip(),
               "name": " ".join(("%s %s" % (r[2], r[3])).lower().split()), "email": (r[4] or "").strip().lower(),
               "phone": re.sub(r"\D", "", r[5] or "")[-10:]} for r in raw]
    left = fill_leaders(people)
    days = sorted({p["day"] for p in people if p["label"] == SHOWED and first <= p["day"] <= through})
    by_list, by_cal = mark_offered(people, read_calendars(days))
    _log("offered: %d on ApplicantStream's offered list, %d more marked offered on the calendar" % (by_list, by_cal))
    got = Counter(p["label"] for p in people if first <= p["day"] <= through)
    _log("ApplicantStream 11280, %s .. %s: %s | starts ahead to %s: %d | rows with no leader found: %d"
         % (first, through, dict(got), end, sum(1 for p in people if p["label"] == NS and p["day"] > through), left))
    L = summarize(people, first, through, ahead)
    for name, b, n, _k in L["teams"][TEAM]["leaders"]:
        _log("  %-26s 2nd %3d off %3d acc %3d  NS %2d/%2d" % (name, b["conducted"], b["offered"], b["accepted"],
                                                            n["scheduled"], n["showed"]))
    try:
        goals = MO.read_goals(RAF_OFFICE)
    except Exception as e:  # noqa: BLE001
        goals = dict(MO.GOALS)
        _log("goals not read (%s) -- using %s" % (type(e).__name__, goals))
    log = daily_log(dt.date(through.year, 1, 1), through)
    page = render(L, through, weeks, months_html(log, through, goals))
    png = Path(out) if out else R.OUT_DIR / ("raf_second_rounds_leaders_%s.png" % through.isoformat())
    R.to_png(page, png)
    _log("picture: %s" % png)
    if text_now:
        if text_now != "aplayers":
            _log("only the A Players chain takes a resend (Carlos 12/30) -- not sent to %s" % text_now)
            return 1
        R.queue_text(png, "Raf's office — 2nd rounds & new starts by leader, through %s" % R._md(through),
                     "raf|now|%s|aplayers" % now.date().isoformat(), R.NOW_KINDS["aplayers"], now, force=force)
    return 0
