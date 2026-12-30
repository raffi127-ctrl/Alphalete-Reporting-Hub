"""Raf's office (ApplicantStream 11280): the same "2nd rounds & new starts by
leader and by month" page Carlos's office gets every morning, built off Raf's
own Daily Update sheet (Carlos 2026-12-30: "Make me one of these for RAFs office
and send to the aplayers").

Raf's sheet ("Daily Update & 2nd Round Retention 2026", one tab per month, one
row per 2nd-round candidate -- see raf_daily_update/layout.py) has no Offered
column, so:
  conducted  = a row whose Status is anything but NO SHOW (blank = not counted)
  offered    = BOB + Declined + still deciding (LM / LM2 / Letting me know)
  accepted   = BOB;  "Leader said no" = showed, not offered
  start day  = BOB Date;  showed = SHOWED TO DAY 1 = YES
Leaders are the "2nd Round Interviewer" as typed (one line per name, any case).
One table: every ad on the sheet is AT&T. The page stops at the last day the
sheet agrees with ApplicantStream 11280 (the funnel board's Daily Log), like
Carlos's page.

    lucy rerun second_round_report --raf-leaders                      # picture only
    lucy rerun second_round_report --raf-leaders --text-now aplayers  # NEW A Players

Read-only on every sheet. Texts only with --text-now, and only the A Players
chain (Carlos 12/30: "whenever you resend only resend on Aplayers").
"""
from __future__ import annotations

import datetime as dt
import html
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

RAF_SHEET = "1hMdhHAFjFX9QJnXkFzH216Ti6aPbrmiO8DjUU1gaTnw"
RAF_OFFICE = "11280"
TEAM = "AT&T"                       # the run.py summaries count one team; every ad here is AT&T
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
TAB_RE = re.compile(r"^\s*([a-z]+)\s*-\s*(\d{4})\s*$", re.I)


def _log(msg: str) -> None:
    print("[raf 2nd] " + msg, flush=True)


def _norm(s) -> str:
    return " ".join(str(s or "").split()).lower()


def tab_month(title: str):
    """'December-2026' / 'November -2026' / 'Febuary-2026' -> (2026, 12)."""
    m = TAB_RE.match(title or "")
    if not m:
        return None
    name = m.group(1).lower().replace("febuary", "february")
    return (int(m.group(2)), MONTHS.index(name) + 1) if name in MONTHS else None


def kind(status: str) -> str:
    s = _norm(status)
    if not s:
        return ""
    if s.startswith("no show"):
        return "noshow"
    if s.startswith("bob"):
        return "bob"
    if s.startswith("leader"):
        return "leader_no"
    if s.startswith("declin"):
        return "declined"
    if re.match(r"(lm\d*\b|letting)", s):
        return "waiting"
    return "other"


def _date(s, year: int, near: Optional[dt.date] = None) -> Optional[dt.date]:
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", str(s or ""))
    if not m:
        return None
    mo, da = int(m.group(1)), int(m.group(2))
    if m.group(3):
        y = int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return dt.date(y, mo, da)
        except ValueError:
            return None
    for y in ((near.year, near.year + 1) if near else (year,)):
        try:
            d = dt.date(y, mo, da)
        except ValueError:
            continue
        if near is None or d >= near - dt.timedelta(days=30):
            return d
    return None


def rows_from_tab(vals: List[List[str]], ym) -> List[Dict]:
    """One tab's rows in run.py's Daily Update shape (read_du), so its
    summaries and week logic work unchanged."""
    if not vals:
        return []
    hdr = [_norm(h) for h in vals[0]]

    def col(*starts):
        for i, h in enumerate(hdr):
            if any(h == s or h.startswith(s) for s in starts):
                return i
        return None
    c = {"date": col("date"), "who": col("2nd round"), "first": col("first name"), "last": col("last name"),
         "phone": col("phone"), "status": next((i for i, h in enumerate(hdr) if "status" in h), None),
         "bob": col("bob"), "email": col("email"), "day1": col("showed to day")}
    if c["date"] is None or c["status"] is None:
        return []
    out = []
    for i, r in enumerate(vals[1:], start=2):
        r = list(r) + [""] * (len(hdr) + 2)
        g = lambda k: str(r[c[k]] if c[k] is not None else "").strip()
        d2 = _date(g("date"), ym[0])
        k = kind(g("status"))
        if not d2 or not k:
            continue
        orient = _date(g("bob"), ym[0], near=d2) if k == "bob" else None
        day1 = _norm(g("day1"))
        out.append({"row": i, "cand": ("%s %s" % (g("first"), g("last"))).strip(), "camp": "", "who": g("who"),
                    "date2": d2, "orient": orient, "kind": k, "status": g("status"),
                    "showed": k not in ("noshow", "other"), "noshow": k == "noshow",
                    "offered": k in ("bob", "declined", "waiting"), "not_offered": k == "leader_no",
                    "accepted": k == "bob", "declined": k == "declined", "waiting": k == "waiting",
                    "ns_showed": day1.startswith("yes"), "ns_marked": day1.startswith(("yes", "no")),
                    "email": g("email").lower(), "phone": re.sub(r"\D", "", g("phone"))[-10:],
                    "team": TEAM, "how": "interviewer"})
    return out


def leader_names(rows: List[Dict]) -> None:
    """One line per leader however the name was typed ('zoria johnson' /
    'Zoria Johnson'): the spelling used most, title-cased if typed all lower."""
    seen: Dict[str, Counter] = {}
    for r in rows:
        if r["who"]:
            seen.setdefault(_norm(r["who"]), Counter())[" ".join(r["who"].split())] += 1
    best = {}
    for k, c in seen.items():
        name = c.most_common(1)[0][0]
        best[k] = name.title() if name == name.lower() else name
    for r in rows:
        r["shown"] = best.get(_norm(r["who"]), "(no interviewer typed)")


def read_raf() -> List[Dict]:
    from automations.recruiting_report.fill import open_by_key, _retry
    sh = _retry(lambda: open_by_key(RAF_SHEET))
    rows, other = [], Counter()
    for ws in sh.worksheets():
        ym = tab_month(ws.title)
        if not ym or ym < (2025, 12):
            continue
        tab = rows_from_tab(_retry(lambda: ws.get_values("A1:Z1500")), ym)
        rows += tab
        other.update(r["status"] for r in tab if r["kind"] == "other")
    if other:
        _log("statuses not counted as a 2nd round: %s" % dict(other.most_common(8)))
    leader_names(rows)
    return rows


def appstream(lo: dt.date, hi: dt.date) -> Dict[dt.date, Dict[str, int]]:
    from automations.second_round_report import run as R
    keep = R.OFFICE
    R.OFFICE = RAF_OFFICE
    try:
        return R.read_appstream(lo, hi)
    finally:
        R.OFFICE = keep


# ------------------------------------------------------------- render -----

def months_html(rows: List[Dict], through: dt.date, goals: Dict[str, float]) -> str:
    from automations.second_round_report import run as R
    from automations.second_round_report.months import band, BANDS
    out = ""
    tot = Counter()
    for m in range(1, through.month + 1):
        lo = dt.date(through.year, m, 1)
        hi = (dt.date(through.year + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
        hi_c = min(hi, through)
        sec = [r for r in rows if r["showed"] and lo <= r["date2"] <= hi_c]
        st = R.had_their_day(rows, lo, hi_c)
        b = {"off": sum(r["offered"] for r in sec), "acc": sum(r["accepted"] for r in sec),
             "sch": len(st), "sh": sum(r["ns_showed"] for r in st)}
        tot.update(b)
        out += "<tr><td class='m'>%s%s</td>%s</tr>" % (lo.strftime("%b"), " so far" if hi > through else "",
                                                       _mcells(b, goals, band))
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
                    R.pct(b["close_pct"]) if b["conducted"] else "—", n["scheduled"], n["showed"],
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
            "<div class='sub1'>Last %d weeks through %s, by the 2nd-round interviewer on Raf's Daily Update (office 11280). "
            "Offered = BOB + declined + still deciding (the sheet has no Offered column). Accepted = BOB. "
            "New starts showed = Showed to Day 1.%s</div><div class='stack'>%s</div>%s"
            % (through.strftime("%a %b %-d, %Y"), span, weeks, R._md(through),
               "<br>New starts scheduled = start days that have already come. WE columns = everyone scheduled to "
               "start that week." if ahead else "", table, months))
    return R._doc(body, MONTHS_CSS)


# ---------------------------------------------------------------- run -----

def main(text_now: Optional[str] = None, force: bool = False, out: Optional[str] = None, weeks: int = 4) -> int:
    from automations.second_round_report import run as R
    from automations.second_round_report import months as MO
    now = dt.datetime.now()
    asked = now.date() - dt.timedelta(days=1)
    rows = read_raf()
    through = R.caught_up_through(rows, appstream(asked - dt.timedelta(days=10), asked), asked)
    monday, first = R.week_window(through, weeks)
    _log("Raf's sheet: %d rows | %s .. %s (asked %s)" % (len(rows), first, through, asked))
    L = R.leaders_summary(rows, first, through, [], {})
    for name, b, n, _k in L["teams"][TEAM]["leaders"]:
        _log("  %-26s 2nd %3d off %3d acc %3d  NS %2d/%2d" % (name, b["conducted"], b["offered"], b["accepted"],
                                                            n["scheduled"], n["showed"]))
    try:
        goals = MO.read_goals(RAF_OFFICE)
    except Exception as e:  # noqa: BLE001
        goals = dict(MO.GOALS)
        _log("goals not read (%s) -- using %s" % (type(e).__name__, goals))
    page = render(L, through, weeks, months_html(rows, through, goals))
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
