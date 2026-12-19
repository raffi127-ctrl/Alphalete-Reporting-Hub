"""The months table under the by-leader tables: offers -> accepted and new
starts scheduled -> showed, month by month, AT&T beside Verizon.

Carlos 2026-12-19: "at the top what I want added is a table for all the months
of the year that show offered/accepted % and new starts scheduled/showed % and
you decide the color coding. Separate by att and Verizon. Box and b2b can both
count under att." Then, having seen it there: "add the months table below the
last 4 weeks tables."

Where each number comes from (Daily Update rows, run.read_du):
  month      = the 2nd round's month for offers, the start day's month for new
               starts. This month runs through the page's last day, so a start
               counts once its day has come (same rule as the leaders' tables).
  offered    = Offered Y, or a start day booked.
  accepted   = a start day booked. The BOB column alone will not do: it was
               blank until about 1/12/2026, and 47 rows (June / July mostly)
               read BOB with no start day and no campaign -- ApplicantStream has
               none of them, offered or booked, so they are left out. With this
               rule every month since February is within 3 of ApplicantStream's
               "Brought on Board", most are exact.
  showed     = Showed To CR; a blank on a past day = did not show (as there too).
  team       = the row's CAMPAIGN, not the interviewer's board: the leaders who
               run Verizon now were hiring for AT&T most of the year.
               VERIZON = Verizon; NDS, B2B ATT, Box, and the year's energy
               campaigns Just Energy and BASE = AT&T (Carlos 12/19, asked
               whether those two count there: "Yes"). Any other campaign is in
               neither column and is counted in the log.
               VERIZON on a row from before Verizon hiring began is someone who
               moved over later: AT&T hired them, so AT&T.
               No campaign typed = the campaign that interviewer was hiring for
               around that day.

Colours go by the office's own goals on the Recruiting Dashboard's Goals tab
(BOB Conversion, New Start Show %), so they move when he changes a goal.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

TEAMS = ("AT&T", "Verizon")
CAMPAIGNS = {"nds": "AT&T", "b2b att": "AT&T", "box": "AT&T", "just energy": "AT&T", "base": "AT&T", "verizon": "Verizon"}
VERIZON_FROM = dt.date(2026, 9, 1)      # the first month of Verizon second rounds
MONTHS = 12
#: accept % reads high here: offers that were turned down were not all typed in (until about 1/12
#: none were; February has 15 rows with Offered blank; March is 11 offers short of ApplicantStream)
THIN = {(2026, 1), (2026, 2), (2026, 3)}
NEAR_DAYS = 45                          # how far around a row to look for its interviewer's campaign
GOALS = {"accept": 0.55, "show": 0.50}  # the Goals tab on 2026-12-19, when it cannot be read
GOAL_COLS = {"accept": "BOB Conversion", "show": "New Start Show %"}
#: (css class, points over / under the goal it starts at, words) -- best first
BANDS = (("g2", 0.15, "15+ points over goal"), ("g1", 0.0, "at goal or better"),
         ("y", -0.10, "up to 10 points under"), ("r", -9.0, "more than 10 under"))


def _who(name: str) -> str:
    from automations.second_round_report.run import NICK, toks
    t = toks(name)
    return "%s %s" % (NICK.get(t[0], t[0]), t[-1]) if len(t) > 1 else ""


def booked(r: Dict) -> bool:
    """Accepted AND on the calendar: a start day is set."""
    return r["orient"] is not None


def offered(r: Dict) -> bool:
    return (r["offered"] and not (r["accepted"] and not booked(r))) or (booked(r) and r["date2"] is not None)


def assign(rows: List[Dict]) -> None:
    """r["mteam"] = AT&T / Verizon / "other" (another campaign) / None (nothing to go on)."""
    seen = defaultdict(list)
    for r in rows:
        if r["camp"] and r["date2"] and _who(r["who"]):
            seen[_who(r["who"])].append((r["date2"], CAMPAIGNS.get(r["camp"].lower(), "other")))
    for r in rows:
        day = r["date2"] or r["orient"]
        if r["camp"]:
            team = CAMPAIGNS.get(r["camp"].lower(), "other")
        else:
            near = sorted((abs((d - day).days), t) for d, t in seen.get(_who(r["who"]), [])) if day else []
            votes = Counter(t for n, t in near if n <= NEAR_DAYS) or Counter(t for _n, t in near[:5])
            team = votes.most_common(1)[0][0] if votes else None
        if team == "Verizon" and day and day < VERIZON_FROM:
            team = "AT&T"
        r["mteam"] = team


def month_list(through: dt.date, n: int = MONTHS) -> List[Tuple[int, int]]:
    """The n calendar months ending with `through`'s: in December the whole year,
    and in January last year's months stay up instead of an empty table."""
    y, m = through.year, through.month
    out = []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def _block(off: int, acc: int, sched: int, showed: int) -> Dict:
    return {"offered": off, "accepted": acc, "scheduled": sched, "showed": showed,
            "accept_pct": acc / off if off else None, "show_pct": showed / sched if sched else None}


def summarize(rows: List[Dict], through: dt.date, n: int = MONTHS) -> Dict:
    """{"months": [{"ym", "label", "partial", "AT&T": block, "Verizon": block}], "total": {...}, "left_out": Counter}"""
    assign(rows)
    want = month_list(through, n)
    one_year = len({y for y, _ in want}) == 1
    ym = lambda d: (d.year, d.month) if d and d <= through else None
    off, acc, sch, sho = (Counter() for _ in range(4))
    left = Counter()
    for r in rows:
        a, b = ym(r["date2"]), ym(r["orient"])
        t = r["mteam"]
        if a in want and offered(r):
            off[(a, t)] += 1
            acc[(a, t)] += booked(r)
            if t not in TEAMS:
                left[(r["camp"] or "no campaign", "offers")] += 1
        if b in want:
            sch[(b, t)] += 1
            sho[(b, t)] += bool(r["ns_showed"])
            if t not in TEAMS:
                left[(r["camp"] or "no campaign", "starts")] += 1
    out = {"months": [], "total": {}, "left_out": left, "one_year": one_year, "through": through}
    for k in want:
        d = dt.date(k[0], k[1], 1)
        nxt = dt.date(k[0] + k[1] // 12, k[1] % 12 + 1, 1)
        out["months"].append(dict({"ym": k, "label": d.strftime("%b") if one_year else d.strftime("%b '%y"),
                                   "partial": nxt - dt.timedelta(days=1) > through},
                                  **{t: _block(off[(k, t)], acc[(k, t)], sch[(k, t)], sho[(k, t)]) for t in TEAMS}))
    for t in TEAMS:
        out["total"][t] = _block(*(sum(c[(k, t)] for k in want) for c in (off, acc, sch, sho)))
    return out


def read_goals(office: str = "11580") -> Dict[str, float]:
    """The office's two goals off the Recruiting Dashboard's Goals tab; GOALS when
    the tab, the row or a number is not there (never a guess at which column)."""
    from automations.funnel_board.auth import session
    from automations.second_round_report.run import FUNNEL
    got = session().get("https://sheets.googleapis.com/v4/spreadsheets/%s/values/Goals!A1:AD200" % FUNNEL,
                        params={"valueRenderOption": "UNFORMATTED_VALUE"}, timeout=60)
    got.raise_for_status()
    return goals_from(got.json().get("values") or [], office)


def goals_from(vals: List[List], office: str) -> Dict[str, float]:
    out = dict(GOALS)
    hdr = [str(h).strip() for h in (vals[0] if vals else [])]
    row = next((r for r in vals[1:] if r and str(r[0]).replace(",", "").split(".")[0].strip() == office), None)
    for k, col in GOAL_COLS.items():
        if row is None or col not in hdr or hdr.index(col) >= len(row):
            continue
        x = row[hdr.index(col)]
        try:
            x = float(str(x).replace("%", "").strip()) / (100 if "%" in str(x) else 1)
        except ValueError:
            continue
        if 0 < x <= 1:
            out[k] = x
    return out


def band(value: Optional[float], goal: float) -> str:
    """The colour class for a rate, judged on the whole percent the cell shows."""
    if value is None:
        return "na"
    over = round(100 * value) - round(100 * goal)
    return next(c for c, at, _ in BANDS if over >= round(100 * at))


CSS = """
.sect { padding: 14px 28px 0; font-size: 20px; font-weight: 800; letter-spacing: .3px; }
.sect span { font-size: 15px; font-weight: 500; color: #555; letter-spacing: 0; }
table.mon { width: 100%; margin-bottom: 4px; table-layout: fixed; }
table.mon th, table.mon td { padding: 5px 4px; }
table.mon th { border-color: rgba(255,255,255,.45); color: #fff; font-size: 14px; }
table.mon th.m { background: #222; width: 118px; text-align: left; padding-left: 10px; } table.mon td.m { text-align: left; padding-left: 10px; font-weight: 700; }
table.mon th.a { background: #0B3A6E; } table.mon th.v { background: #B00000; }
table.mon .v0 { border-left: 3px solid #555; }
table.mon td.p { font-weight: 800; } table.mon td.na { color: #b9c0c7; font-weight: 400; }
table.mon tr.tot td { background: #eee; font-weight: 700; border-top: 2px solid #555; }
.g2, table.mon tr.tot td.g2 { background: #1E8E4E; color: #fff; } .g1, table.mon tr.tot td.g1 { background: #BFE5C8; color: #0d4a24; }
.y, table.mon tr.tot td.y { background: #FFE08A; color: #5c4300; } .r, table.mon tr.tot td.r { background: #F2A6A0; color: #6d0f09; }
.key { padding: 4px 28px 0; font-size: 14px; color: #444; line-height: 1.9; } .key i { font-style: normal; border-radius: 4px; padding: 2px 8px; margin-right: 5px; font-weight: 700; }
"""


def render(M: Dict, goals: Dict[str, float]) -> str:
    """The months section: a heading, the table, the colour key."""
    def cells(b: Dict, first: str, star: bool = False) -> str:
        if not (b["offered"] or b["scheduled"]):
            return "<td class='na %s'>–</td>" % first + "<td class='na'>–</td>" * 5
        rate = lambda v, g, s="": "<td class='p %s'>%s%s</td>" % (band(v, g), "–" if v is None else "%d%%" % round(100 * v), s)
        return ("<td class='%s'>{:,}</td><td>{:,}</td>%s<td>{:,}</td><td>{:,}</td>%s"
                % (first, rate(b["accept_pct"], goals["accept"], "*" if star else ""),
                   rate(b["show_pct"], goals["show"]))
                ).format(b["offered"], b["accepted"], b["scheduled"], b["showed"])
    body = "".join("<tr><td class='m'>%s%s</td>%s%s</tr>"
                   % (m["label"], " so far" if m["partial"] else "", cells(m["AT&T"], "", m["ym"] in THIN), cells(m["Verizon"], "v0"))
                   for m in M["months"])
    year = M["months"][-1]["ym"][0]
    body += ("<tr class='tot'><td class='m'>%s</td>%s%s</tr>"
             % ("%d so far" % year if M["one_year"] else "12 months", cells(M["total"]["AT&T"], ""), cells(M["total"]["Verizon"], "v0")))
    sub = lambda c: ("<th class='%s%s'>Offered</th><th class='%s'>Accepted</th><th class='%s'>Accept %%</th>"
                     "<th class='%s'>New starts<br>scheduled</th><th class='%s'>New starts<br>showed</th><th class='%s'>Show %%</th>"
                     % (c, " v0" if c == "v" else "", c, c, c, c, c))
    key = "".join("<i class='%s'>%s</i>" % (c, w) for c, _, w in BANDS)
    vz = "VERIZON" + (" (since %s)" % VERIZON_FROM.strftime("%B") if any(dt.date(*m["ym"], 1) < VERIZON_FROM for m in M["months"]) else "")
    return ("<div class='sect'>%s <span>&nbsp;accept %% = accepted &divide; offered, show %% = showed &divide; scheduled</span></div>"
            "<div class='stack' style='padding-top:8px'><table class='mon'>"
            "<tr><th class='m' rowspan='2'>Month</th><th class='a' colspan='6'>AT&amp;T (NDS, B2B, Box, Just Energy and Base)</th>"
            "<th class='v v0' colspan='6'>%s</th></tr><tr>%s%s</tr>%s</table></div>"
            "<div class='key'>%s &nbsp;Goals: accept %d%%, show %d%%%s</div>"
            % ("%d BY MONTH" % year if M["one_year"] else "LAST 12 MONTHS", vz, sub("a"), sub("v"), body, key,
               round(100 * goals["accept"]), round(100 * goals["show"]),
               "<br>* Runs high: not every turned-down offer was logged then." if any(m["ym"] in THIN for m in M["months"]) else ""))
