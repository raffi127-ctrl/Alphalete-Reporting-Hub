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

THE WEEK TABLES BY TEAM (Carlos 2026-12-14, over the Activation Report +
Revenue Overview picture: "lets do one like this by teams. make it and show me
first"): the same lines counted and priced (run.activation_lines ->
log_revenue), Last Week / This Week, Posted / Cancelled / Still Open, summed
by team -- build_week(). A row's colour is the team's AVERAGE per rep (head
count = the team's reps on the board, Terminated left out, like the Teams box)
on the reps' own colour bands; TOTAL is everyone's, reps with no team included
(named under the tables, no row of their own).

    lucy rerun nds_metrics --only team_activation_week --no-post   # build only
    lucy rerun preview_tab output/nds_metrics/nds_team_activation_week_<date>.png

EACH TEAM, REP BY REP (Carlos 2026-12-14, on the by-team picture: "i like it.
lets do a screen shot for each team and have it show their activations by rep
with the toals. if teams are small put them together"): the per-rep picture's
own tables cut to one team's reps, lines over $, TOTAL = the team, one
picture a team; teams of SMALL_TEAM reps or fewer share a picture (up to
GROUP_ROWS reps) -- build_team_pages(). Rows colour on the reps' bands, as on
the per-rep picture. Reps with no team on the board are on no team's picture.

    lucy rerun nds_metrics --only team_rep_activation --no-post     # build only
    lucy rerun preview_tab output/nds_metrics/nds_team_rep_activation_<date>_<n>.png --tab "Claude Preview <n>"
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


def roster_from_grid(g: Sequence[Sequence[str]]) -> Dict[str, Tuple[str, bool]]:
    """{rep name: (Team, terminated?)} off the board's rep rows -- the header
    row naming Rep and Team down to the totals block (blank Team = no team;
    Term? other than blank / 0 = terminated)."""
    from automations.sales_boards import teams_box as TB
    from automations.vantura_slack_sales import run as VS
    rh = next((i for i, row in enumerate(g)
               if len(row) > 1 and TB._norm(row[1]) == "rep"
               and any(TB._norm(c) == "team" for c in row)), None)
    if rh is None:
        raise RuntimeError("the %s has no rep header with a Team column" % BOARD_TAB)
    i_team, i_term = TB._col_of(g[rh], "Team"), TB._col_of(g[rh], "Term?")
    try:
        end = VS.totals_row(g)              # 1-based: the totals block's first row
    except SystemExit as e:                 # never let a board read end the whole run
        raise RuntimeError(str(e))
    out: Dict[str, Tuple[str, bool]] = {}
    for row in g[rh + 1:end - 1]:
        row = list(row) + [""] * (max(i_team, i_term or 0) + 1)
        name = str(row[VS.NAME_COL - 1]).strip()
        if name:
            term = i_term is not None and str(row[i_term]).strip() not in ("", "0")
            out[name] = (str(row[i_team]).strip(), term)
    return out


def teams_from_grid(g: Sequence[Sequence[str]]) -> Dict[str, str]:
    """{rep name: Team} (roster_from_grid without the Term? flag)."""
    return {name: team for name, (team, _term) in roster_from_grid(g).items()}


def head_counts(roster: Dict[str, Tuple[str, bool]]) -> Dict[str, int]:
    """{team: reps on it today}, Terminated left out -- the Teams box's head count."""
    return dict(collections.Counter(team for team, term in roster.values() if team and not term))


def board_roster(log=print) -> Dict[str, Tuple[str, bool]]:
    """roster_from_grid off the live NDS Sales Board (read only)."""
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sales_boards import teams_box as TB
    ws = open_by_key(TB.SHEET_ID).worksheet(BOARD_TAB)
    roster = roster_from_grid(_retry(lambda: ws.get("A1:AT220")))
    log("[nds] act-team: %d rep(s) on the %s, %d team(s)"
        % (len(roster), BOARD_TAB, len({t for t, _x in roster.values() if t})))
    return roster


def board_teams(log=print) -> Dict[str, str]:
    """{rep name: Team} off the live NDS Sales Board (read only)."""
    return {name: team for name, (team, _term) in board_roster(log=log).items()}


def nickname_match(rep: str, names: Sequence[str]) -> Optional[str]:
    """The board name for an order-log name the word match cannot bridge
    because the board uses a short first name (2026-12-14: the board's "Nick
    Smedra" is the log's "Nicholas Paul Smedra" -- last week's top seller fell
    out of his team): the first names start with the same 3 letters and a
    later word (the surname) is shared. Only when exactly one board name fits."""
    from automations.total_knocks import guests
    t = guests._tokens(rep)
    if len(t) < 2:
        return None
    hits = []
    for c in names:
        ct = guests._tokens(c)
        if len(ct) < 2 or min(len(t[0]), len(ct[0])) < 3 or t[0][:3] != ct[0][:3]:
            continue
        if set(t[1:]) & set(ct[1:]):
            hits.append(c)
    return hits[0] if len(hits) == 1 else None


def team_of(rep: str, teams: Dict[str, str]) -> str:
    """The rep's team: their board name (revenue_extras.match_rep -- the same
    name, else the words in order, first name anchored; then nickname_match)
    -> its Team cell."""
    from automations.nds_metrics.revenue_extras import match_rep
    m = match_rep(rep, list(teams)) or nickname_match(rep, list(teams))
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


# ---------------------------------------------- the week tables by team ----

WEEK_TITLE = "NDS Activation Report + Revenue Overview — by Team"
NO_TEAM_LABEL = "No team on the board (in TOTAL only)"
COUNT_SUB = ("NDS -- lines by activation week, BY TEAM, Mon-Sun like the deposit: every line it pays counts as one "
             "(Tableau's order log).\n"
             "Cancelled = canceled or disconnected that week. Still Open = not activated yet. Each rep under their "
             "Team on the NDS Sales Board today.\n"
             "Row colour = the team's average per rep (its reps on the board, Terminated left out) on the reps' colours.")
MONEY_SUB = ("NDS -- $ by activation week, BY TEAM, Mon-Sun like the deposit. Each line on the day AT&T activated it "
             "(Tableau's order log).\n"
             "Plan add-ons, Next Up and the rep tier bonus are in. Each rep under their Team on the NDS Sales Board "
             "today.\n"
             "Row colour = the team's average $ per rep on the reps' colours. Order log pulled %s.")


def team_week_tables(tables: dict, teams: Dict[str, str], heads: Dict[str, int]
                     ) -> Tuple[dict, List[str]]:
    """The per-rep week tables (log_revenue.compute's 'tables', or count_tables)
    -> the same shape by team: Posted / Cancelled / Still Open summed, every team
    with a line in either week in BOTH tables, 'band' = the team's average per
    rep (heads; a team nobody is left on counts as one), 'totals' = everyone's.
    -> (tables, the reps with no team -- in the totals, no row)."""
    keys = ("posted", "canceled", "pending")
    sums: Dict[str, Dict[str, collections.Counter]] = {}
    loose = set()
    for w in ("last", "this"):
        for r in tables[w]["rows"]:
            team = team_of(r["rep"], teams)
            if team == UNACCOUNTED:
                loose.add(r["rep"])
                continue
            a = sums.setdefault(team, {}).setdefault(w, collections.Counter())
            for k in keys:
                a[k] += r.get(k) or 0
    out = {}
    for w in ("last", "this"):
        t = tables[w]
        rows = []
        for team, by_w in sums.items():
            a = by_w.get(w) or collections.Counter()
            rows.append({"rep": team, "posted": a["posted"], "canceled": a["canceled"],
                         "pending": a["pending"], "band": a["posted"] / max(1, heads.get(team, 0))})
        rows.sort(key=lambda x: (-x["posted"], -x["pending"], x["rep"].lower()))
        totals = dict(t.get("totals") or {k: sum(r.get(k) or 0 for r in t["rows"]) for k in keys})
        out[w] = {"label": t["label"], "rows": rows, "totals": totals}
    return out, sorted(loose, key=str.lower)


def short_name(name: str) -> str:
    """'Valeria Yissel Barcenas Rodea' -> 'Valeria Rodea': the footer under the
    narrower lines table has room for first + last names only."""
    words = str(name or "").split()
    return " ".join(words[:1] + words[-1:]) if len(words) > 2 else " ".join(words)


def _draw_week(tables: dict, out: Path, *, money: bool, subtitle: str, loose: Sequence[str],
               first_col: str = "Team") -> Path:
    from automations.box_order_log import png as bpng
    cols = ([(first_col, "rep", "left"), ("Posted $", "posted", "center"),
             ("Cancelled $", "canceled", "center"), ("Still Open $", "pending", "center")] if money else
            [(first_col, "rep", "left"), ("Posted", "posted", "center"),
             ("Cancelled", "canceled", "center"), ("Still Open", "pending", "center")])
    saved = list(bpng.COLS)
    bpng.COLS[:] = cols
    try:
        return bpng.render(dict(tables, hidden=[short_name(n) for n in loose], hidden_label=NO_TEAM_LABEL), out,
                           money=money, subtitle=subtitle, full_size=True)
    finally:
        bpng.COLS[:] = saved


def build_week(res: dict, today: dt.date, out: Path, *, log_pulled=None, log=print,
               roster: Optional[Dict[str, Tuple[str, bool]]] = None) -> Path:
    """The Activation Report + Revenue Overview by team, one picture (lines over $),
    off run.activation_lines' result -- the per-rep picture's own lines and $."""
    from automations.nds_metrics import log_revenue as LV
    from automations.nds_metrics.run import stack_pictures
    roster = board_roster(log=log) if roster is None else roster
    teams = {name: team for name, (team, _term) in roster.items()}
    heads = head_counts(roster)
    counts, loose_c = team_week_tables(LV.count_tables(res), teams, heads)
    money, loose_m = team_week_tables(res["tables"], teams, heads)
    loose = sorted(set(loose_c) | set(loose_m), key=str.lower)
    for name, tb, unit in (("lines", counts, ""), ("$", money, "$")):
        for w in ("last", "this"):
            t = tb[w]
            log("[nds] team week %s %s %s: %s | TOTAL %s%s posted / %s%s cancelled / %s%s still open"
                % (name, w, t["label"], ", ".join("%s %s%s" % (r["rep"], unit, format(int(r["posted"]), ","))
                                               for r in t["rows"]),
                   unit, format(int(t["totals"]["posted"]), ","), unit, format(int(t["totals"]["canceled"]), ","),
                   unit, format(int(t["totals"]["pending"]), ",")))
    log("[nds] team week: head counts %s; no team (TOTAL only): %s"
        % (", ".join("%s %d" % kv for kv in sorted(heads.items())), "; ".join(loose) or "nobody"))
    when = log_pulled.strftime("%-m/%-d %-I:%M%p").lower() if log_pulled else "today"
    top = _draw_week(counts, out.with_name(out.stem + "_lines.png"), money=False, subtitle=COUNT_SUB,
                     loose=loose)
    bottom = _draw_week(money, out.with_name(out.stem + "_money.png"), money=True,
                        subtitle=MONEY_SUB % when, loose=loose)
    return stack_pictures([top, bottom], out, gap=48)


# ------------------------------------------- each team, rep by rep ----

SMALL_TEAM = 3        # a team with this many reps on its tables or fewer shares a picture...
GROUP_ROWS = 8        # ...with other small teams, up to this many reps a picture
REP_COUNT_SUB = ("%s -- lines by activation week, Mon-Sun like the deposit (Tableau's order log).\n"
                 "Every line it pays counts as one. Cancelled = canceled or disconnected that week.\n"
                 "Still Open = not activated yet. TOTAL = the team.")
REP_MONEY_SUB = ("%s -- $ by activation week, Mon-Sun like the deposit (Tableau's order log).\n"
                 "Each line on the day AT&T activated it; plan add-ons, Next Up and the rep tier bonus are in.\n"
                 "TOTAL = the team. Order log pulled %s.")


def team_rep_tables(tables: dict, teams: Dict[str, str]) -> Dict[str, dict]:
    """The per-rep week tables split by team: {team: {'last': {label, rows},
    'this': {label, rows}}} in the source's own row order; no 'totals', so the
    picture's TOTAL is the team's. Reps with no team are left out."""
    out: Dict[str, dict] = {}
    for w in ("last", "this"):
        for r in tables[w]["rows"]:
            team = team_of(r["rep"], teams)
            if team == UNACCOUNTED:
                continue
            d = out.setdefault(team, {k: {"label": tables[k]["label"], "rows": []} for k in ("last", "this")})
            d[w]["rows"].append(dict(r))
    return out


def group_teams(sizes: Dict[str, int], small: int = SMALL_TEAM, max_rows: int = GROUP_ROWS) -> List[List[str]]:
    """The pictures: teams biggest first, one each; a team of `small` reps or
    fewer goes in with the next small ones, up to `max_rows` reps a picture."""
    pages: List[List[str]] = []
    pack: List[str] = []
    n = 0
    for team in sorted(sizes, key=lambda t: (-sizes[t], t.lower())):
        if sizes[team] > small:
            pages.append([team])
            continue
        if pack and n + sizes[team] > max_rows:
            pages.append(pack)
            pack, n = [], 0
        pack.append(team)
        n += sizes[team]
    if pack:
        pages.append(pack)
    return pages


def _draw_team(tables: dict, out: Path, *, team: str, money: bool, subtitle: str) -> Path:
    from automations.box_order_log import png as bpng
    cols = ([("Rep Name", "rep", "left"), ("Posted $", "posted", "center"),
             ("Cancelled $", "canceled", "center"), ("Still Open $", "pending", "center")] if money else
            [("Rep Name", "rep", "left"), ("Posted", "posted", "center"),
             ("Cancelled", "canceled", "center"), ("Still Open", "pending", "center")])
    saved = list(bpng.COLS)
    bpng.COLS[:] = cols
    try:
        return bpng.render(dict(tables, titles=("%s · LAST WEEK" % team.upper(),
                                                "%s · THIS WEEK" % team.upper())),
                           out, money=money, subtitle=subtitle, full_size=True)
    finally:
        bpng.COLS[:] = saved


def build_team_pages(res: dict, today: dt.date, out_dir: Path, *, log_pulled=None, log=print,
                     roster: Optional[Dict[str, Tuple[str, bool]]] = None) -> List[Path]:
    """One picture a team (small teams together): each team's reps, lines over
    $, the per-rep picture's own numbers (run.activation_lines' result)."""
    import re
    from automations.nds_metrics import log_revenue as LV
    from automations.nds_metrics.run import stack_pictures
    roster = board_roster(log=log) if roster is None else roster
    teams = {name: team for name, (team, _term) in roster.items()}
    counts = team_rep_tables(LV.count_tables(res), teams)
    money = team_rep_tables(res["tables"], teams)
    sizes = {t: len({r["rep"] for src in (counts, money) for w in ("last", "this")
                     for r in (src.get(t) or {}).get(w, {}).get("rows", [])})
             for t in set(counts) | set(money)}
    when = log_pulled.strftime("%-m/%-d %-I:%M%p").lower() if log_pulled else "today"
    blank = {k: {"label": res["tables"][k]["label"], "rows": []} for k in ("last", "this")}
    pages = []
    for n, group in enumerate(group_teams(sizes), start=1):
        parts = []
        for team in group:
            slug = re.sub(r"[^a-z0-9]+", "_", team.lower()).strip("_")
            parts.append(_draw_team(counts.get(team) or blank, out_dir / ("_team_rep_%s_lines.png" % slug),
                                    team=team, money=False, subtitle=REP_COUNT_SUB % team.upper()))
            parts.append(_draw_team(money.get(team) or blank, out_dir / ("_team_rep_%s_money.png" % slug),
                                    team=team, money=True, subtitle=REP_MONEY_SUB % (team.upper(), when)))
        out = out_dir / ("nds_team_rep_activation_%s_%d.png" % (today.isoformat(), n))
        pages.append(stack_pictures(parts, out, gap=40))
        log("[nds] team page %d: %s (%d rep(s))" % (n, " + ".join(group), sum(sizes[t] for t in group)))
    return pages
