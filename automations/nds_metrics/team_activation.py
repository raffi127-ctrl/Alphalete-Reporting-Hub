"""NDS Activation Rate by Week Ending -- by TEAM.

Carlos 2026-12-14, over the 'Teams -- Last Week' picture: "Do a 6 week
activation board by teams and post on the nDS metrics thread".

The crew's activation-by-week counting, rolled up from reps to the teams of
the NDS Sales Board:
  * the lines: every line on his owner on the NDS-SN order log (the Revenue
    Board's lines, not only the roster), with payroll's sold-under moves
    (run.sold_under_lines) -- a sale rung under someone else's login counts
    for its real seller, and so for that seller's team.
  * activated = posted by AT&T, or Active in SaraPlus when AT&T has not posted
    it yet; a line that disconnected after activating still counts
    (owner_weeks.live_lines, the owners' table's rule); cancels count as sold.
    Wireless lines by sp.Order Date week (activation_by_week.aggregate_tableau).
  * the team: each rep's Team on the NDS Sales Board today (a rep who has left
    counts under the team the board still shows them on). A rep with no team
    there, or no longer on the board, is 'Unaccounted For' (the Teams box's
    own name for it): in the total row and the log, never a row of the picture
    (Carlos 2026-12-11 on the Teams picture: the Unaccounted For row "can stay
    on the board, not in the screenshot").
The last 6 weeks, the newest on the far left, like every activation board.

    lucy rerun nds_metrics --only activation_by_team     # build + post in today's thread
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import collections
import datetime as dt
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

BOARD_TAB = "NDS Sales Board"
UNACCOUNTED = "Unaccounted For"
TOTAL_LABEL = "AT&T NDS (all reps)"
TITLE = "NDS — ACTIVATION RATE BY WEEK ENDING, BY TEAM"


def teams_from_grid(g: Sequence[Sequence[str]]) -> Dict[str, str]:
    """{rep name: Team} off the board's rep rows -- the header row naming Rep
    and Team down to the totals block (blank Team = no team)."""
    from automations.sales_boards import teams_box as TB
    from automations.vantura_slack_sales import run as VS
    rh = next((i for i, row in enumerate(g)
               if len(row) > 1 and TB._norm(row[1]) == "rep"
               and any(TB._norm(c) == "team" for c in row)), None)
    if rh is None:
        raise RuntimeError("the %s has no rep header with a Team column" % BOARD_TAB)
    i_team = TB._col_of(g[rh], "Team")
    try:
        end = VS.totals_row(g)              # 1-based: the totals block's first row
    except SystemExit as e:                 # never let a board read end the whole run
        raise RuntimeError(str(e))
    out: Dict[str, str] = {}
    for row in g[rh + 1:end - 1]:
        row = list(row) + [""] * (i_team + 1)
        name = str(row[VS.NAME_COL - 1]).strip()
        if name:
            out[name] = str(row[i_team]).strip()
    return out


def board_teams(log=print) -> Dict[str, str]:
    """teams_from_grid off the live NDS Sales Board (read only)."""
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sales_boards import teams_box as TB
    ws = open_by_key(TB.SHEET_ID).worksheet(BOARD_TAB)
    teams = teams_from_grid(_retry(lambda: ws.get("A1:AT220")))
    log("[nds] act-team: %d rep(s) on the %s, %d team(s)"
        % (len(teams), BOARD_TAB, len({t for t in teams.values() if t})))
    return teams


def team_of(rep: str, teams: Dict[str, str]) -> str:
    """The rep's team: their board name (revenue_extras.match_rep -- the same
    name, else the words in order, first name anchored) -> its Team cell."""
    from automations.nds_metrics.revenue_extras import match_rep
    m = match_rep(rep, list(teams))
    return (teams.get(m) or UNACCOUNTED) if m else UNACCOUNTED


def by_team(data: dict, teams: Dict[str, str]) -> Tuple[dict, Dict[str, List[str]]]:
    """{rep | TOTAL: {we: Counter}} -> ({team | TOTAL: {we: Counter}}, {team: [reps]})."""
    from automations.nds_metrics import activation_by_week as AW
    out: Dict[str, Dict[dt.date, collections.Counter]] = {AW.TOTAL: data.get(AW.TOTAL, {})}
    members: Dict[str, List[str]] = collections.defaultdict(list)
    for rep in sorted((k for k in data if k != AW.TOTAL), key=str.lower):
        team = team_of(rep, teams)
        members[team].append(rep)
        dest = out.setdefault(team, {})
        for we, c in data[rep].items():
            dest.setdefault(we, collections.Counter()).update(c)
    return out, dict(members)


def team_order(data: dict, weeks: Sequence[dt.date], unaccounted: bool = True) -> List[str]:
    """Teams by lines sold in the weeks shown, most first; Unaccounted For last
    (left off with unaccounted=False: the picture)."""
    from automations.nds_metrics import activation_by_week as AW

    def sold(k):
        return sum((data[k].get(we) or {}).get("lines", 0) for we in weeks)
    teams = sorted((k for k in data if k not in (AW.TOTAL, UNACCOUNTED)),
                   key=lambda k: (-sold(k), k.lower()))
    if unaccounted and UNACCOUNTED in data and sold(UNACCOUNTED):
        teams.append(UNACCOUNTED)
    return teams


def render(all_weeks: Sequence[dt.date], data: dict, out: Path, *, today: dt.date,
           pulled_at=None) -> Path:
    from automations.b2b_metrics.rep_boards import render_table_png
    from automations.nds_metrics import activation_by_week as AW
    weeks = AW.newest_first(all_weeks)
    this_we = AW.week_ending(today)
    columns = []
    for we in weeks:
        t = data[AW.TOTAL].get(we) or collections.Counter()
        columns.append("WE %s%s (%d sales)" % (we.strftime("%-m/%-d"),
                                              "*" if we >= this_we else "", t["orders"]))
    col_of = dict(zip(weeks, columns))
    rows = [(TOTAL_LABEL, "", True, AW.cells_for(data[AW.TOTAL], weeks, col_of, today))]
    for team in team_order(data, weeks, unaccounted=False):
        rows.append((team, "", False, AW.cells_for(data[team], weeks, col_of, today)))
    sub = ("Carlos's crew by team — %s (of the sales made each Mon–Sun week: activated/sold "
           "wireless lines + rate off Tableau's NDS-SN order log; activated = posted by AT&T, or Active in "
           "SaraPlus when AT&T has not posted it yet; a line that disconnected after activating still counts; "
           "cancels count as sold; each rep counts under their Team on the NDS Sales Board today; "
           "reps with no team there or no longer on the board count in the total only; sales moved on "
           "Payroll Transfers count for the real seller; * = week in progress; last %d weeks, newest on "
           "the left; export pulled %s)"
           % (today.strftime("%B %d, %Y"), len(weeks),
              pulled_at.strftime("%m/%d %H:%M") if pulled_at else "n/a"))
    return render_table_png(TITLE, sub, columns, rows, out)


def build(cols, crew, today: dt.date, out: Path, *, pulled_at=None, log=print,
          teams: Optional[Dict[str, str]] = None) -> Path:
    from automations.nds_metrics import activation_by_week as AW
    from automations.nds_metrics import owner_weeks as OW
    from automations.nds_metrics import run as R
    lines = getattr(cols, "owner_lines", None) or crew
    _crew, lines, _rules = R.sold_under_lines(cols, crew, lines, log=log)
    lines, _moved = OW.live_lines(cols, lines, log=log, label="Carlos's crew")
    all_weeks, data = AW.aggregate_tableau(cols, lines, today)
    if not all_weeks:
        raise RuntimeError("activation by team: no NDS-era wireless lines on the export")
    teams = board_teams(log=log) if teams is None else teams
    tdata, members = by_team(data, teams)
    for team in team_order(tdata, all_weeks) or []:
        log("[nds] act-team %s: %s -- %s"
            % (team, ", ".join("WE %s %d/%d" % (we.strftime("%m/%d"),
                                                (tdata[team].get(we) or {}).get("activated", 0),
                                                (tdata[team].get(we) or {}).get("lines", 0))
                               for we in AW.newest_first(all_weeks)),
               "; ".join(members.get(team, []))))
    render(all_weeks, tdata, out, today=today, pulled_at=pulled_at)
    log("[nds] activation rate by week ending, by team (%d team row(s))"
        % len(team_order(tdata, all_weeks)))
    return out
