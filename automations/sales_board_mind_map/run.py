"""Alphalete sales board mind map — daily 6:00am thread in #alphalete-lvl1-chat.

Raf's Loom (2026-09-20, l10-alphalete "MIND MAP"): *"Can we do a mind map just
based off of the sales board and have it posted every day? Especially with new
starts... we should try to make the colors what they are here. So if it's a
week one, the mind map should be this color... if it's terminated, obviously we
can just remove the person... let's have it posted for us and the level one
chat... let's do 7 a.m. every day."* Raf moved it up to 6:00 (via Maud, 2026-11-03).

Same shape as the B2B tree Carlos gets ([[automations/team_tree]]) — he was
pointing at that PNG in the Loom — with the two things he asked to change:

  * PARENT = the 'Trainer' column, exactly like Carlos's. Branch roots are the
    people trained by the office itself ('Raf & JD', 'Alphalete', blank, or a
    trainer name the board spells in a way nothing on the roster matches).
  * ROOTS are the MAIN TEAMS ('Se7en Sins', 'Ceaseless', 'Alphaletes',
    'Hashiras', 'Mindset Engine'), where Carlos's has one root per campaign.
    A team is the roof; who is IN it comes from the trainer chain, never from
    a rep's own Team cell (Megan 2026-09-20: "their trainer is their upline").
    A branch is filed under the team its HEAD is on — and a head with no row
    on the board (Al Kennel -> Se7en Sins, Bas -> Hashiras) inherits the team
    most of their branch sits on. The team bubble names its main leader when
    one head carries half the team or more; Alphaletes has several heads and
    so shows none, which is how Raf's office actually runs it.
  * EVERY BUBBLE CARRIES STRUCTURE — 'Name 2/5' is 2 first gens and 5 people
    in their whole team (Megan 2026-09-20).
  * COLOR = the rep's WEEK, not their leadership status, and the hexes are READ
    OFF THE BOARD (the background of their own name cell on col C) rather than
    kept in a palette here — Raf: "make the colors what they are here". Recolor
    the board and the map follows on the next run. WEEK_FALLBACK below is only
    for a week with nobody in it this week, or a format read that fails.
  * TERMINATED REPS ARE DROPPED, all three ways the board marks it, through
    `terminated_reps.board` — the one reader that knows all three
    ([[automations/gap_alerts/leaders.py]] explains why it must not be
    re-implemented here).
  * ONE SOURCE: THE SALES BOARD (Megan 2026-09-23, "you should only be reading
    the sales board not the OBCL"). Week ones are already roster rows — their
    week colour and "WK1 New Start" rank say so — and when their Trainer cell
    is still blank, the board's own New Starts/Classroom block names who trains
    them. The onboarding checklist used to be read as a second source and it
    put LAST week's people on the map with recruiters as their leaders
    (Raf, 9/23).

Everything is found by LABEL — row-1 titles for the per-rep columns, the
roster block through `board.find_layout` — because this board gains and loses
columns every week. [[feedback_no_hardcoded_columns]]

THE POST (Raf 2026-12-08): the channel message is the title alone; the thread
holds the tag line, one picture per team, then the Whole office card.

  python -m automations.sales_board_mind_map.run --dry-run   # build + render
  python -m automations.sales_board_mind_map.run --dm "Raf;Maud"  # preview
  python -m automations.sales_board_mind_map.run             # post for real
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.terminated_reps import board as BD

# --- sources ---------------------------------------------------------------
SHEET_ID = BD.SHEET_ID                    # 'Alphalete SALES BOARD 2025'

# --- where it posts --------------------------------------------------------
# THE LEVEL 1 CHAT, AND NOWHERE ELSE (Megan 2026-09-20: "it should NOT be
# posting here", about #alphalete-sales). Deliberately NOT #alphalete-sales:
# that channel is the one the central mirror table fans out FROM, so posting
# there would put a copy in this chat as well and a second one in front of the
# whole sales room. [[project_lvl1_chat_mirror]]
CHANNEL = ("#alphalete-lvl1-chat", "C09JG28CD27")

OUT_DIR = Path("output/sales_board_mind_map")

# Row-1 titles of the per-rep columns. Folded the way BD folds titles.
COL_TRAINER, COL_WEEK = "trainer", "field status"
COL_TEAM, COL_LEVEL = "team", "leadership status"
# Optional: the map still draws without it, the box just loses its split.
COL_CAMPAIGN = "campaign"

# The board's Campaign cell, folded to the two names the office uses. Order is
# the order the box lists them in. Charter IS Spectrum.
CAMPAIGNS = ("AT&T", "Spectrum")


def campaign_of(rep: "Rep") -> str:
    """'ATT' / 'AT&T' -> 'AT&T', 'Spectrum' / 'Charter' -> 'Spectrum', else ''."""
    c = re.sub(r"[^a-z]", "", str(getattr(rep, "campaign", "") or "").lower())
    if c.startswith("att"):
        return "AT&T"
    if c.startswith("spectrum") or c.startswith("charter"):
        return "Spectrum"
    return ""

# The office itself, as the Trainer cell spells it. A rep trained by one of
# these is a branch root, not somebody's child.
OFFICE_TRAINERS = {"raf & jd", "raf/jd", "raf and jd", "raf", "jd",
                   "alphalete", "alphaletes", "office", "raf & j.d."}

# Trainer cells are free-typed, so token matching bridges most of the drift
# ('Willie' -> 'Willie Henderson', 'Deavion' -> 'Deavion Allen'). Only pairs
# that share NO token belong here, and only when the board itself corroborates
# them — a wrong alias hands somebody's team to the wrong person.
#   keiah -> Lakeaih Gregory: the reps whose trainer cell says "Keiah" are on
#   Se7en Sins, which is her team (checked on WE 9.20).
ALIASES: Dict[str, str] = {
    "keiah": "Lakeaih Gregory",
    # Se7en Sins' leader. The board writes him "Algemar Kennel" on a rep's
    # Trainer cell and "AL" in the New Starts block; Megan calls him Al Kennel.
    "al": "Algemar Kennel",
    "al kennel": "Algemar Kennel",
    # Hashiras' leader. He has a row of his own now ("Basil Elhassan",
    # Mastermind) and the Trainer cells write him three ways — "Bas",
    # "Bas Elhassan", "Bas El Hassan". All of them are HIM: on WE 12.13 the
    # last two shared no token with his row, so the map drew Bas three times
    # (a roof head, a "Team leader" card and his own Mastermind card) — Raf,
    # 12/8: "its got bas as 2 different reps on here"; Megan: "bas is just the
    # leader of all of the team so he shouldn't also be on a card as a 1st gen
    # under it". One name means he goes on the roof and nowhere else.
    "bas": "Basil Elhassan",
    "bas elhassan": "Basil Elhassan",
    "bas el hassan": "Basil Elhassan",
    "basil el hassan": "Basil Elhassan",
    # Brenden Mendez's Trainer cell says "Justin Avilla"; his row is "Justin
    # Carlos Avila". Both on Se7en Sins (WE 10.25) — without this he came back
    # as a phantom team head of one.
    "justin avilla": "Justin Carlos Avila",
}

# A trainer the board writes as a first name only, and the name to show for
# them. Keyed the way the cell is typed; anything not in here is shown as
# typed. Only names somebody confirmed belong here — see ALIASES.
FULL_NAMES: Dict[str, str] = {
    "bas": "Basil Elhassan",
}

# Week label -> (rank, display). Rank orders the legend and the totals.
WEEKS: Dict[str, Tuple[int, str]] = {
    "1st wk": (1, "Week 1"), "2nd wk": (2, "Week 2"), "3rd wk": (3, "Week 3"),
    "4th wk": (4, "Week 4"), "5th wk+": (5, "Week 5+"), "rt": (6, "Road trip"),
}
# Only used when a week has nobody on the board this week (nothing to sample a
# colour from) — the hexes the board carried on WE 9.20.
WEEK_FALLBACK = {"1st wk": "#D9D2E9", "2nd wk": "#FFE599", "3rd wk": "#CFE2F3",
                 "4th wk": "#B45F06", "5th wk+": "#B6D7A8", "rt": "#00FFFF"}
# The bucket for week ones the New Starts block has not given a trainer yet.
# Named for what it IS, so the fix is obvious: fill in the Trainers column.
NO_TRAINER = "New starts · no trainer yet"
# Teams that NEVER have one main leader on the roof, however big one branch
# grows. Megan 2026-09-20: "Alphaletes has no main leader" — the over-half
# rule in `team_lead` reproduced that only while no branch held half the
# team. By WE 12.13 Jay Turnage's branch did, and the roof read "Alphaletes ·
# Jay Turnage"; Raf 2026-12-14: "Jay turnage is the leader of Amarea, Khalil,
# Nick Kaniyah etc, but it shows that Alphaletes is jay turnage, which isn't
# the case". Jay stays the head of his own branch.
NO_MAIN_LEADER = {"alphaletes"}
NEW_START_BG = "#F9BCD2"                  # onboarding, not on the board yet
UPLINE_BG = "#DCD8CE"                     # a team head with no row on the board

LEADER_LEVELS = {"level 1", "level 2", "level 3", "mastermind"}
# Level 3 arrived with Anthony Marchetti (WE 10.25). Left out, his row read as
# "not a person": he vanished and his four Level 1s hung straight off Al Kennel
# (Al, 10/20).
# What goes UNDER a name on the bubble. Raf's shorthand, not the board's
# wording: he never says "in training", and "Lvl 2" is what he asked for.
RANK_LABELS = {"mastermind": "Mastermind", "level 3": "Lvl 3", "level 2": "Lvl 2",
               "level 1": "Lvl 1", "entry level": "Entry Lvl",
               "in training": "WK1 New Start"}
# LEFT TO RIGHT, HIGHEST RANK FIRST (Raf 2026-09-23: "Entry lvls should go to
# the right side of the picture. Jacari and bo would be more toward the end").
# Size only breaks ties inside a rank.
RANK_ORDER = {"mastermind": 0, "level 3": 1, "level 2": 2, "level 1": 3,
              "entry level": 4, "in training": 5}


def _place(rep: "Rep"):
    """Sort key for a bubble on its row: rank, then the bigger team, then
    the name so the order never wobbles between runs."""
    if rep.terminated:
        return (9, 0, rep.display)         # the struck-through sit last
    rank = 5 if rep.new_start else RANK_ORDER.get(rep.level, 5)
    return (rank, -rep.size, rep.display)
TRAINING_LEVELS = {"in training"}
# The board's ladder (promotion_checkin.config.LADDER). A roster row that
# carries none of these is not a person: below the roster the same column
# holds a team summary, a leaders table and the new-starts box, all of which
# put text in the name column. Reading past them once turned a 76-rep roster
# into 153 "reps" including one called 'Alphaletes TOTALS'.
LADDER = LEADER_LEVELS | TRAINING_LEVELS | {"entry level"}


def _norm(s) -> str:
    return BD.norm_name(s)


def _base(s) -> str:
    return BD.base_name(s)


def _col_letter(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


class Rep:
    """One node of the map."""

    def __init__(self, name, week, team, level, trainer, *, new_start=False,
                 offboard=False, apps=0.0, internet=0.0, terminated=False,
                 campaign=""):
        self.name, self.week, self.team = name, week, team
        self.campaign = campaign            # the board's Campaign cell, as typed
        self.level, self.trainer = level, trainer
        # This week's RUNNING WEEK TOTALS for them, for the per-team averages
        # Raf asked for (2026-09-21 Loom).
        self.apps, self.internet = apps, internet
        # Terminated THIS WEEK: still drawn, struck through, and counted in
        # nothing but "Terminated this week" (Raf 2026-09-21).
        self.terminated = terminated
        self.new_start = new_start
        # An upline named in a Trainer cell who has no row on this board
        # (Algemar Kennel, Bas, Deavion). Drawn, so their team has a head to
        # hang off, but never counted — they are above the board, not on it.
        self.offboard = offboard
        self.bg = ""                       # filled from the board's own format
        self.children: List["Rep"] = []
        self._parent: Optional["Rep"] = None

    # -- tree helpers
    def subtree(self):
        yield self
        for c in self.children:
            yield from c.subtree()

    @property
    def size(self) -> int:
        return sum(1 for _ in self.subtree())

    @property
    def rank(self) -> str:
        """The leadership status as it goes UNDER the name on the bubble
        (Raf 2026-09-21: "can we put the leadership status under their name").
        A week-1 new start reads as that, not as "In Training" — the word Raf
        never uses."""
        if self.terminated:
            return "Terminated"
        if self.new_start or self.level in TRAINING_LEVELS:
            return "WK1 New Start"
        return RANK_LABELS.get(self.level, (self.level or "").title())

    @property
    def upline(self) -> "Rep":
        """The top of this person's trainer chain — their TEAM.

        Megan 2026-09-20: *"Team should be determined by trainer (their
        trainer is their upline)"*. The board's own 'Team' column is NOT used
        for this: it is typed per row and drifts from the trainer chain the
        moment somebody switches trainers."""
        node, seen = self, set()
        while node._parent is not None and id(node) not in seen:
            seen.add(id(node))
            node = node._parent
        return node

    @property
    def display(self) -> str:
        """'Aundre Browder  (Wk 2)' -> 'Aundre Browder'. The week is the
        colour now, so repeating it in the label is noise."""
        return re.sub(r"\s*\((?:wk\s*\d+|nc|rt)\)\s*$", "",
                      " ".join(str(self.name or "").split()), flags=re.I).strip()


# ---------------------------------------------------------------- the board
def _titles(grid) -> Dict[str, int]:
    return {BD._norm(v): i for i, v in enumerate(grid[0], 1) if BD._norm(v)}


def _need(titles: Dict[str, int], label: str) -> int:
    col = titles.get(label)
    if not col:
        raise BD.BoardLayoutError(
            "Row 1 has no %r column — the map can't be built without it. "
            "Found: %s" % (label, sorted(t for t in titles if t)[:25]))
    return col


def running_week_cols(grid) -> Dict[str, int]:
    """{'APPS': col, 'INT': col} for the RUNNING WEEK TOTALS block.

    By label on BOTH rows, because the same 'APPS'/'INT' sub-headers repeat
    under LAST WEEK'S and PRIOR WEEK'S totals — three identical pairs, and the
    wrong one would quietly report a week that is already over."""
    banners = [(c, str(v).strip().upper())
               for c, v in enumerate(grid[0], 1) if str(v).strip()]
    start = next((c for c, v in banners if v == "RUNNING WEEK TOTALS"), None)
    if start is None:
        raise BD.BoardLayoutError(
            "Row 1 has no 'RUNNING WEEK TOTALS' banner — can't tell this "
            "week's numbers from last week's.")
    end = next((c for c, _ in banners if c > start), len(grid[2]) + 1)
    out = {}
    for c in range(start, end):
        head = BD._norm(BD._cell(grid, 3, c)).upper()
        if head in ("APPS", "INT"):
            out.setdefault(head, c)
    return out


def _num(value) -> float:
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _week_monday(title: str, today: dt.date) -> Optional[dt.date]:
    """The Monday that opens the week a 'Sales Board WE m.d' tab covers."""
    m = re.search(r"WE\s*(\d{1,2})\.(\d{1,2})", title or "")
    if not m:
        return None
    sunday = BD._resolve_tab_date(int(m.group(1)), int(m.group(2)), today)
    return sunday - dt.timedelta(days=6) if sunday else None


def week_tab_for(sh, today: dt.date, *, logfn=print) -> str:
    """Which week's tab to draw.

    MONDAY READS THE WEEK THAT JUST CLOSED (Megan 2026-09-21: "Monday should
    post the full week prior anyways"). A Monday 6am post about the week that
    started six hours ago would be a roster with no production behind it —
    every average 0.0, every termination count zero. The finished week is the
    one worth looking at, and it is what the office is reviewing on Monday.

    Every other day reads its own week, in progress, which is what Raf watches.
    """
    if today.weekday() != 0:               # Mon = 0
        return BD.pick_tab(sh, today)
    closed = BD.week_sunday(today) - dt.timedelta(days=7)
    for when, title in sorted(BD.week_tabs(sh, today), reverse=True):
        if when <= closed:
            logfn("  Monday: reading the week that closed %s (%r)"
                  % (closed.isoformat(), title))
            return title
    return BD.pick_tab(sh, today)          # nothing older: take what there is


def read_board(today: dt.date, *, tab: Optional[str] = None, logfn=print):
    """(tab, [Rep], {week: hex}, {gone: (trainer, team)},
    Terminated-this-week reps come back IN the list, flagged, so they can be
    drawn struck through. EVERYTHING comes off the sales board — Megan
    2026-09-23: "you should only be reading the sales board not the OBCL".

    `gone` is every terminated row's OWN trainer. Dropping a terminated leader
    would otherwise strand their people under a name nothing resolves —
    Megan 2026-09-20: *"his team goes to his upline"*."""
    sh = BD.open_by_key(SHEET_ID)
    title = tab or week_tab_for(sh, today, logfn=logfn)
    ws = sh.worksheet(title)
    grid = ws.get_values(value_render_option="UNFORMATTED_VALUE")
    lay = BD.find_layout(grid)
    titles = _titles(grid)
    c_train, c_week = _need(titles, COL_TRAINER), _need(titles, COL_WEEK)
    c_team, c_level = _need(titles, COL_TEAM), _need(titles, COL_LEVEL)
    c_camp = titles.get(COL_CAMPAIGN, 0)

    prod = running_week_cols(grid)
    classroom = classroom_trainers(grid)
    week_start = _week_monday(title, today)
    reps, dropped, old = [], 0, 0
    gone: Dict[str, str] = {}
    rows: List[int] = []
    for r in lay.roster_rows:
        raw = str(BD._cell(grid, r, lay.name_col) or "").strip()
        if not raw:
            continue
        if BD._norm(raw).startswith("total"):
            break                          # the roster ends at its TOTALS row
        level = BD._norm(BD._cell(grid, r, c_level))
        if level not in LADDER:
            continue                       # a summary row, not a person
        # Terminated, all three ways the board says it — via the one reader
        # that knows all three. [[automations/gap_alerts/leaders.py]]
        term_date = BD.to_date(BD._cell(grid, r, lay.term_col))
        marked = bool(BD.day_marks(grid, r, lay.day_blocks))
        trainer = str(BD._cell(grid, r, c_train) or "").strip()
        team = str(BD._cell(grid, r, c_team) or "").strip()
        terminated = term_date is not None or marked
        if terminated:
            # Anyone they trained rolls up past them to THEIR upline, whether
            # or not they are drawn. [[project_sales_board_mind_map]]
            gone[_base(raw)] = (trainer, team)
            # KEPT, STRUCK THROUGH, for the week they left (Raf 2026-09-21:
            # "for anyone thats terminated for the week, lets have it do a
            # slash on their name") — this reverses his first "just remove
            # the person". A termination dated before this week is last
            # week's news and stays off the map.
            if not marked and week_start and term_date < week_start:
                old += 1
                continue
            dropped += 1
        reps.append(Rep(name=raw,
                        week=BD._norm(BD._cell(grid, r, c_week)),
                        team=team, level=level,
                        # A week one often has no Trainer cell yet — the
                        # board's own New Starts/Classroom block names who
                        # trains them. SAME SHEET, no second source.
                        trainer=trainer or classroom.get(_base(raw), ""),
                        apps=_num(BD._cell(grid, r, prod.get("APPS", 0))),
                        internet=_num(BD._cell(grid, r, prod.get("INT", 0))),
                        terminated=terminated,
                        campaign=str(BD._cell(grid, r, c_camp) or "").strip()
                        if c_camp else ""))
        rows.append(r)

    # THIS WEEK'S NEW STARTS, off the board's own New Starts/Classroom block:
    # the people who have no roster row yet, each with the trainer the block
    # names for them (Raf wanted new starts on the map; Megan 2026-09-23 wanted
    # the board to be the only source). No week colour of their own — they take
    # the week-1 colour the board uses for everyone else in their first week.
    # Everyone in the block, not only the ones whose trainer cell is filled
    # in: Juliette Ojeda had no trainer of her own and so never reached the
    # map, which left the new start SHE trains stranded on a "No team" island
    # (9/23).
    seen = {_base(r.name) for r in reps}
    for shown in classroom_names(grid):
        who = _base(shown)
        if not who or who in seen:
            continue
        seen.add(who)
        reps.append(Rep(name=shown, week="1st wk", team="", level="in training",
                        trainer=classroom.get(who, ""), new_start=True))
    logfn("  %d new start(s) from the board's New Starts block"
          % sum(1 for r in reps if r.new_start))

    palette = _read_week_colors(sh, title, lay.name_col, rows, reps, logfn=logfn)
    logfn("  %r: %d on the roster (%d terminated this week, struck through; "
          "%d older terminations left off)"
          % (title, sum(1 for r in reps if not r.new_start), dropped, old))
    return title, reps, palette, gone


def _read_week_colors(sh, title: str, name_col: int, rows: List[int],
                      reps: List[Rep], *, logfn=print) -> Dict[str, str]:
    """Colour every rep from the background of their OWN name cell, and return
    the week -> hex palette that fell out of it.

    Raf's rule is "the colours that are on the board", so the board is what we
    read. Best effort: a format read that fails leaves WEEK_FALLBACK in place
    and the map still goes out."""
    palette: Dict[str, str] = {}
    if not rows:
        return palette
    rng = "'%s'!%s%d:%s%d" % (title, _col_letter(name_col), min(rows),
                              _col_letter(name_col), max(rows))
    try:
        meta = sh.fetch_sheet_metadata({
            "includeGridData": True, "ranges": [rng],
            "fields": "sheets.data(rowData.values(effectiveFormat.backgroundColor))",
        })
        rowdata = meta["sheets"][0]["data"][0].get("rowData", [])
    except Exception as exc:  # noqa: BLE001 — the map is worth more than the hexes
        logfn("  (couldn't read the board's cell colours: %s — using the "
              "WE 9.20 palette)" % exc)
        rowdata = []

    first = min(rows) if rows else 0
    for rep, r in zip(reps, rows):
        i = r - first
        if i < 0 or i >= len(rowdata):
            continue
        vals = rowdata[i].get("values") or [{}]
        bg = (vals[0].get("effectiveFormat") or {}).get("backgroundColor")
        if not bg:
            continue
        hexed = "#%02X%02X%02X" % tuple(
            max(0, min(255, round(255 * float(bg.get(k, 0)))))
            for k in ("red", "green", "blue"))
        if hexed == "#FFFFFF":             # no fill is not a week colour
            continue
        rep.bg = hexed
        palette.setdefault(rep.week, hexed)
    return palette


def classroom_names(grid) -> List[str]:
    """The New Starts/Classroom block's names, spelled as the board spells
    them (the map shows these, `classroom_trainers` keys off folded ones)."""
    cols = _classroom_cols(grid)
    if not cols:
        return []
    hrow, name_col, _trainer_col = cols
    out = []
    for r in range(hrow + 1, len(grid) + 1):
        who = str(BD._cell(grid, r, name_col) or "").strip()
        if who:
            out.append(who)
    return out


def _classroom_cols(grid):
    """(header row, name col, trainer col) for the New Starts/Classroom block."""
    for r in range(1, len(grid) + 1):
        cells = [BD._norm(BD._cell(grid, r, c)) for c in range(1, 16)]
        if "classroom" in cells and "trainers" in cells:
            return r, cells.index("classroom") + 1, cells.index("trainers") + 1
    return None


def classroom_trainers(grid) -> Dict[str, str]:
    """{new start: their trainer} from the 'Classroom / Trainers' block under
    the roster.

    THE TRAINER IS WHOSE TEAM THEY ARE ON (Megan 2026-09-21, twice) — and for
    a week one whose Trainer cell is still blank, this block is where the board
    says it. Noe Rocha was interviewed by Safiya and trained by Benjamin
    Kushpit; the interviewer would have put him on the wrong team."""
    header = _classroom_cols(grid)
    if not header:
        return {}
    hrow, name_col, trainer_col = header
    out: Dict[str, str] = {}
    for r in range(hrow + 1, len(grid) + 1):
        who = str(BD._cell(grid, r, name_col) or "").strip()
        if not who:
            continue
        trainer = str(BD._cell(grid, r, trainer_col) or "").strip()
        if trainer:
            out.setdefault(_base(who), trainer)
    return out


# --------------------------------------------------- who a leaver reported to
# How many earlier week tabs to open looking for a trainer who is no longer on
# the board. Deavion Allen was last on WE 8.30 and Lemsy Vazquez's Trainer cell
# still said "Deavion" three weeks later, so one or two weeks back is not
# enough; six is where a name stops being worth chasing.
LOOKBACK_WEEKS = 6


def lookback_trainers(sh, today: dt.date, wanted, *, tab: str,
                      weeks: int = LOOKBACK_WEEKS, logfn=print):
    """{name: (the trainer they had, the team they were on)} for leavers.

    Reads earlier 'Sales Board WE' tabs newest-first and stops as soon as every
    wanted name is answered — usually one tab, and none at all on a week where
    nobody's trainer has left. Two thin reads per tab (row 1, then the name and
    trainer columns), never the whole grid."""
    wanted = {w for w in wanted if w}
    if not wanted:
        return {}
    found: Dict[str, str] = {}
    # EARLIER WEEKS ONLY, BY DATE — never "the next six titles". A tab name
    # has no year, so BD resolves it to the closest date to today, and from
    # about 12/7 last June's 'WE 6.7' / 'WE 6.14' land in NEXT June and sort as
    # the newest tabs on the board. On those, Algemar Kennel had a row whose
    # trainer was "Rashad", so the map decided Al had left and handed Se7en
    # Sins to Rashad (12/8-12/14). Megan, 12/14: "al kennel is 7 sins leader".
    dated = BD.week_tabs(sh, today)
    now = next((d for d, t in dated if t == tab), None)
    tabs = [t for d, t in sorted(dated, reverse=True)
            if t != tab and (now is None or
                             dt.timedelta(0) < now - d
                             <= dt.timedelta(weeks=weeks))][:weeks]
    for title in tabs:
        ws = sh.worksheet(title)
        head = ws.get("A1:IV1")
        row1 = head[0] if head else []
        c_train = next((i for i, v in enumerate(row1, 1)
                        if BD._norm(v) == COL_TRAINER), None)
        c_team = next((i for i, v in enumerate(row1, 1)
                       if BD._norm(v) == COL_TEAM), None)
        if not c_train:
            continue
        grid = ws.get_values(value_render_option="UNFORMATTED_VALUE")
        lay = BD.find_layout(grid)
        was = {}
        for r in lay.roster_rows:
            name = _base(BD._cell(grid, r, lay.name_col))
            if name:
                was[name] = (
                    str(BD._cell(grid, r, c_train) or "").strip(),
                    str(BD._cell(grid, r, c_team) or "").strip() if c_team else "")
        # Matched the same loose way the Trainer cells are typed: the cell says
        # "Deavion" and the roster said "Deavion Allen".
        for w in wanted - set(found):
            key = match_name(w, was)
            if key:
                found[w] = was[key]
        if len(found) == len(wanted):
            break
    for name, (trainer, team) in found.items():
        logfn("  %r has left the board — their people roll up to %r%s"
              % (name, trainer or "the office",
                 " (%s)" % team if team else ""))
    missing = wanted - set(found)
    if missing:
        logfn("  never on this board, kept as a team head: %s"
              % ", ".join(sorted(missing)))
    return found


# ------------------------------------------------------------- new starts
# ------------------------------------------------------------------- tree
def _words(name: str) -> set:
    """A name's comparable words, WITH whatever is in parentheses opened up.

    The board writes 'Amjad (MJ) Malhas' and the Trainer cells write 'MJ' —
    `base_name` drops parentheticals, so those two shared no word at all and
    the map grew a phantom team head called "Mj" (WE 9.21). The tenure markers
    still come off: '(Wk 2)' is not a nickname."""
    text = re.sub(r"\((?:\s*(?:wk|week|nc|rt)\s*\d*\s*)\)", " ",
                  str(name or ""), flags=re.I)
    text = text.replace("(", " ").replace(")", " ")
    return {w for w in _norm(text).split() if w}


def match_name(raw: str, keys, originals=None) -> Optional[str]:
    """The one key a free-typed name means, or None. Exact first, then a
    token-subset both ways so 'Willie' finds 'willie henderson', 'Deavion'
    finds 'deavion allen' and 'MJ' finds 'Amjad (MJ) Malhas'. Two candidates
    is a real question for a human, so it answers None rather than guessing."""
    n = _base(raw)
    if not n:
        return None
    if n in ALIASES:
        n = _base(ALIASES[n])
    if n in keys:
        return n
    toks = _words(raw if n == _base(raw) else ALIASES.get(_base(raw), raw))
    if not toks:
        return None
    hits = [k for k in keys
            if toks <= set(k.split()) or set(k.split()) <= toks]
    if len(hits) == 1:
        return hits[0]
    # Nobody matched on the plain name: try again with the nicknames opened up
    # on BOTH sides. `originals` carries the names as the ROSTER spells them,
    # parentheses and all, because the keys have already had them stripped —
    # 'mj' only meets 'Amjad (MJ) Malhas' there.
    originals = originals or {}
    hits = [k for k, words in ((k, _words(originals.get(k, k))) for k in keys)
            if toks <= words or words <= toks]
    return hits[0] if len(hits) == 1 else None


def _typo_match(raw: str, keys) -> Optional[str]:
    """The one key a Trainer cell means when its SURNAME has a slip in it.

    WE 12.13: "Willie Henderons" and "Ian Rodirguez" in a few Trainer cells
    matched nobody, so each became an off-board head that took the team's roof
    — and the real Willie Henderson / Ian Rodriguez were drawn as a card UNDER
    their own team, the very thing Megan ruled out for Bas on 12/8 ("he
    shouldn't also be on a card as a 1st gen under it"). Narrow on purpose:
    the FIRST name must be identical, the rest at least 80% alike, and only
    one person on the board may qualify — anything looser could hand
    somebody's team to the wrong person."""
    import difflib
    words = _base(raw).split()
    if len(words) < 2:
        return None
    first, rest = words[0], " ".join(words[1:])

    def alike(a: str, b: str) -> bool:
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8

    def same_rest(k: str) -> bool:
        # Against the whole rest of their name AND their surname alone, with
        # stray spaces closed up: WE 12.13's "Justin Av ila" is Justin Carlos
        # Avila, and it drew a phantom "Team leader" over two of his people.
        kw = k.split()
        return any(alike(rest, c) or alike(rest.replace(" ", ""),
                                          c.replace(" ", ""))
                   for c in (" ".join(kw[1:]), kw[-1]))

    hits = [k for k in keys
            if len(k.split()) >= 2 and k.split()[0] == first and same_rest(k)]
    return hits[0] if len(hits) == 1 else None


def _resolve(raw: str, by_name: Dict[str, Rep]) -> Optional[Rep]:
    key = (match_name(raw, by_name, {k: r.name for k, r in by_name.items()})
           or _typo_match(raw, by_name))
    return by_name[key] if key else None


def _ancestor_of(parent: Rep, child: Rep) -> bool:
    """True if hanging `child` under `parent` would close a loop."""
    seen = set()
    node = parent
    while node is not None and id(node) not in seen:
        if node is child:
            return True
        seen.add(id(node))
        node = getattr(node, "_parent", None)
    return False


def _attach(parent: Rep, child: Rep, *, logfn=print) -> bool:
    if parent is child or _ancestor_of(parent, child):
        logfn("  loop: %r trains %r and back — left as its own branch"
              % (parent.name, child.name))
        return False
    parent.children.append(child)
    child._parent = parent
    return True


def build_tree(reps: List[Rep], *, departed=None, logfn=print):
    """Hang everyone off their trainer — the trainer IS the upline, so the
    branch a person ends up in is their team (Megan 2026-09-20).

    `departed` is {name that has left the board: the trainer THEY had}. A rep
    whose trainer is gone rolls up to that person's upline, and again if that
    one is gone too — Megan 2026-09-20: *"his team goes to his upline"*.
    Without it a terminated leader comes BACK as a head node, which is the
    opposite of removing them.

    Returns the branch roots: the people the office itself trains, plus a head
    node for every upline the Trainer cells name who was never on this board.
    """
    departed = departed or {}
    # Only the LIVE can be somebody's trainer. A terminated rep is drawn as a
    # leaf under their own trainer, and anyone they trained rolls up past them
    # through `departed` — so a struck-through name never heads a branch.
    by_name = {_base(r.name): r for r in reps if not r.terminated}
    roots: List[Rep] = []
    offboard: Dict[str, Rep] = {}          # normalised upline name -> its node

    def upline_of(raw: str, who: str):
        """Follow a trainer name through however many leavers it takes to reach
        somebody still on the board. Returns (live Rep or None, the raw name to
        blame if nobody was found, the team the last leaver was on).

        That last team is what keeps somebody off a "No team" island when the
        trainer above them has left the board and their own Team cell is still
        blank (2026-09-21)."""
        first, seen, hops, team = str(raw).strip(), set(), 0, ""
        while raw and hops < 6:
            live = _resolve(raw, by_name)
            if live is not None:
                if hops:
                    logfn("  %s: trainer %r has left — rolled up to %r"
                          % (who, first, live.display))
                return live, raw, team
            # Matched loosely, like every other name here: `departed` may be
            # keyed by the Trainer cell's spelling ("Deavion") or the roster's
            # ("Deavion Allen"), and both have to find the same person.
            key = match_name(raw, departed)
            if key is None or key in seen:
                return None, raw, team
            seen.add(key)
            nxt, their_team = departed[key]
            team = team or their_team
            if not _base(nxt) or _base(nxt) in OFFICE_TRAINERS:
                logfn("  %s: trainer %r has left and reported to the office — "
                      "now a branch of their own%s"
                      % (who, first, " on %s" % team if team else ""))
                return None, "", team      # "" = the office trains them now
            raw, hops = nxt, hops + 1
        return None, raw, team

    def offboard_head(raw: str) -> Rep:
        """A trainer with no row here (Algemar Kennel, Bas, Deavion) still
        heads a team, so they get ONE node — case variants ('Bas' / 'BAS')
        share it instead of splitting the team in two."""
        # Through the alias table first: the board writes Se7en Sins' leader
        # "Algemar Kennel" on a rep's Trainer cell and "AL" in the New Starts
        # block, and two heads for one man split his team in two.
        alias = ALIASES.get(_base(raw))
        key = _base(alias or raw)
        node = offboard.get(key)
        if node is None:
            shown = (FULL_NAMES.get(_base(raw)) or FULL_NAMES.get(key)
                     or alias or " ".join(str(raw).split()).title())
            node = Rep(name=shown, week="", team="", level="", trainer="",
                       offboard=True)
            offboard[key] = node
            roots.append(node)
            reps.append(node)
        return node

    for r in list(reps):
        t = _base(r.trainer)
        if not t or t in OFFICE_TRAINERS or t == _base(r.name):
            roots.append(r)                # the office trains them directly
            continue
        live, blame, team_hint = upline_of(r.trainer, r.display)
        if live is None and not blame:
            r.team = r.team or team_hint
            roots.append(r)                # their whole line reported to Raf
            continue
        parent = live
        if parent is None:
            # A NEW START NEVER INVENTS A TEAM HEAD. An off-board head is a
            # real upline a ROSTER row points at (Al Kennel, Bas). The New
            # Starts block can name a recruiter who leads nobody, and turning
            # those into heads grew a "No team" section on the 9/23 map. They
            # may still JOIN a head the roster already put there.
            key = match_name(blame, offboard)
            if key is not None:
                parent = offboard[key]
            elif r.new_start:
                logfn("  new start %r: trainer %r is on nobody's row — own "
                      "branch" % (r.display, blame))
                roots.append(r)
                continue
            else:
                parent = offboard_head(blame)
        if not _attach(parent, r, logfn=logfn):
            roots.append(r)

    if offboard:
        logfn("  upline not on this board (drawn as the team head, not "
              "counted): %s"
              % ", ".join("%s (%d)" % (n.display, n.size - 1) for n in
                          sorted(offboard.values(), key=lambda n: -n.size)))
    return sorted(roots, key=lambda r: -r.size)


# ------------------------------------------------------------------ render
def _ink(bg: str) -> str:
    """Readable text for a given fill — the board's week-4 brown needs white,
    its pastels need near-black."""
    try:
        r, g, b = (int(bg[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:  # noqa: BLE001
        return "#2f2b25"
    return "#2f2b25" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#ffffff"


def _fill(rep: Rep, palette: Dict[str, str]) -> str:
    return rep.bg or palette.get(rep.week) or WEEK_FALLBACK.get(rep.week, "#E4E0D6")


def structure(rep: Rep) -> Tuple[int, int]:
    """(1st gens, whole team) for a bubble — Megan 2026-09-20: *"if someone
    has 2 1st gens and 5 people total on the team their bubble would be 'Name
    2/5'"*. Both counts are of REAL people: a team head with no row on the
    board is drawn but never counted."""
    direct = sum(1 for c in rep.children if not (c.offboard or c.terminated))
    total = sum(1 for r in rep.subtree()
                if r is not rep and not (r.offboard or r.terminated))
    return direct, total


def branch_team(head: Rep) -> str:
    """Which MAIN TEAM a trainer's branch belongs to.

    A head with a row on the board carries the team on that row. A head with no
    row (Algemar Kennel, Bas, Deavion) is read off the people under them — the
    team is whatever most of their branch is on, which is how Al Kennel lands
    on Se7en Sins and Bas on Hashiras (Megan 2026-09-20)."""
    if head.team:
        return head.team
    if head.new_start and not _base(head.trainer):
        return NO_TRAINER
    votes: Dict[str, int] = {}
    for r in head.subtree():
        if r is head or not r.team:
            continue
        votes[r.team] = votes.get(r.team, 0) + 1
    if not votes:
        return NO_TRAINER if head.new_start else "No team"
    return max(sorted(votes), key=lambda t: votes[t])


def team_people(branches: List[Rep]) -> int:
    """How many REAL people a team holds — the off-board head is a drawing,
    not a body, and a struck-through name has left, so neither swells a team
    past what the board carries."""
    return sum(1 for b in branches for r in b.subtree()
               if not (r.offboard or r.terminated))


def group_by_team(roots: List[Rep]):
    """[(team, [branch heads])], biggest team first, branches biggest first."""
    teams: Dict[str, List[Rep]] = {}
    for b in roots:
        teams.setdefault(branch_team(b), []).append(b)
    for branches in teams.values():
        branches.sort(key=_place)
    return sorted(teams.items(), key=lambda kv: -team_people(kv[1]))


def plan_teams(roots: List[Rep], reps: List[Rep]):
    """[(team, branches, lead Rep or None, lead name, 1st gens, members,
    1st-gen Reps)] — the last is who the box's "1st gen leaders" counts.

    THE TEAM LEADER IS DRAWN ONCE — on the roof. Their head node comes out of
    the map and their first gens become the branches on the team's rail, so
    "Mindset Engine 4/8 · Andrew Sanborn" is not followed by an Andrew Sanborn
    bubble saying the same thing (Megan 2026-09-20, first for the dashed
    off-board heads and then for Andrew). It is what Carlos's map does with the
    two who run his office.

    A leader with a row on the board is still a PERSON: they come out of the
    drawing, never out of `members`, so the totals keep counting them.
    """
    out = []
    for team, branches in group_by_team(roots):
        members = [r for b in branches for r in b.subtree() if not r.offboard]
        live = [r for r in members if not r.terminated]
        if team == NO_TRAINER or _norm(team) in NO_MAIN_LEADER:
            head = None
        else:
            head = (next((b for b in branches if b.offboard), None)
                    or team_lead(branches))
        if head is not None:
            first_gens = list(head.children)      # the count on the roof
            branches = ([b for b in branches if b is not head] + first_gens)
            if head.offboard and head in reps:
                reps.remove(head)          # never was a body on this board
            lead = None if head.offboard else head
            lead_name = head.display
            first = sum(1 for c in first_gens if not c.terminated)
        else:
            # No main leader (Alphaletes): count the separate lines it runs on.
            lead, lead_name = None, ""
            first_gens = list(branches)
            first = sum(1 for b in branches if not b.terminated)
        # Highest rank on the left, entry levels and week ones toward the end
        # (Raf 2026-09-23).
        branches.sort(key=_place)
        # members keeps the struck-through: the team box counts them as
        # "Terminated this week", and every other number skips them.
        out.append((team, branches, lead, lead_name, first, members,
                    first_gens))
    return out


def team_lead(branches: List[Rep]) -> Optional[Rep]:
    """The team's main leader — the one branch head who carries at least half
    the team. Alphaletes has several branch heads and no one big enough, which
    is exactly Megan's "Alphaletes has no main leader"."""
    if not branches:
        return None
    total = sum(b.size for b in branches)
    top = max(branches, key=lambda b: b.size)
    return top if total and top.size * 2 > total else None


def _count_chip(rep: Rep) -> str:
    direct, total = structure(rep)
    if not total:
        return ""                          # nobody under them yet
    return '<span class="count">%d/%d</span>' % (direct, total)


def _node(rep: Rep, palette) -> str:
    """A bubble: the name (with their structure) and their leadership status
    under it (Raf 2026-09-21)."""
    if rep.offboard:                       # an upline with no row on the board
        bg, cls = UPLINE_BG, " upline"
        rank = "Team leader"
    else:
        bg, cls = _fill(rep, palette), (" gone" if rep.terminated else "")
        rank = rep.rank
    tag = ('<span class="tag">NEW</span>'
           if rep.new_start and not rep.terminated else "")
    return ('<span class="node%s" style="--fill:%s;--tint:%s">'
            '<span class="nm">%s%s%s</span>'
            '<span class="rank">%s</span></span>'
            % (cls, bg, _ink(bg), html.escape(rep.display), tag,
               _count_chip(rep), html.escape(rank)))


def _kids(rep: Rep, palette) -> str:
    kids = sorted(rep.children, key=_place)
    return "".join("<li>%s%s</li>"
                   % (_node(c, palette),
                      ("<ul>%s</ul>" % _kids(c, palette)) if c.children else "")
                   for c in kids)


# One column per ~10 people under a head. A team of 18 in a single column is
# 18 rows of white space either side of it; three columns of six reads in one
# glance and keeps the PNG short enough for Slack to show it un-tapped.
_ROWS_PER_COLUMN = 10
_MAX_COLUMNS = 3


def _columns(rep: Rep) -> int:
    rows = rep.size - 1
    return max(1, min(_MAX_COLUMNS,
                      -(-rows // _ROWS_PER_COLUMN)))   # ceil


def _branch(rep: Rep, palette) -> str:
    if not rep.children:
        return ('<div class="branch"><div class="drop"></div>%s</div>'
                % _node(rep, palette))
    cols = _columns(rep)
    return ('<div class="branch"><div class="drop"></div>%s'
            '<ul style="--cols:%d">%s</ul></div>'
            % (_node(rep, palette), cols, _kids(rep, palette)))


def team_stats(members: List[Rep], terminated: Optional[int] = None,
               first_gens: Optional[List[Rep]] = None) -> Dict[str, object]:
    """The numbers Raf reads off a team (2026-09-21 Loom, his own words).

    His vocabulary, not the board's: he never says "in training", so a week one
    is a "Week 1 new start"; "total active" is everybody from week two up, i.e.
    the entry levels plus the leaders. Averages divide the TEAM's production by
    the count of the people expected to sell — so a team carried by one leader
    reads differently from one where the whole bench produces.
    """
    # The struck-through are counted ONCE, as terminations, and in nothing
    # else — they are on the page so the room can see who left, not on the
    # team. `terminated` overrides the count only for a caller that has it
    # from somewhere else.
    gone_now = sum(1 for r in members if r.terminated and not r.offboard)
    if terminated is None:
        terminated = gone_now
    people = [r for r in members if not (r.offboard or r.terminated)]
    leaders = [r for r in people if r.level in LEADER_LEVELS]
    entry = [r for r in people if r.level == "entry level"]
    week1 = [r for r in people if r.new_start or r.level in TRAINING_LEVELS]
    active = leaders + entry               # week 2 and up
    apps = sum(r.apps for r in people)
    internet = sum(r.internet for r in people)
    out = {
        "total": len(people), "active": len(active), "leaders": len(leaders),
        "entry": len(entry), "week1": len(week1), "terminated": terminated,
        "apps": apps, "internet": internet,
        "int_per_leader": _avg(internet, len(leaders)),
        "int_per_active": _avg(internet, len(active)),
        "apps_per_leader": _avg(apps, len(leaders)),
        "apps_per_active": _avg(apps, len(active)),
    }
    # 1ST GEN LEADERS (Raf 2026-12-08: "on the box of where people are at
    # leadership wise, how many 1st gen leaders"): the people the team leader
    # trained THEMSELVES who are Lvl 1 or up. A team box only — the office box
    # has no one leader to count from.
    if first_gens is not None:
        firsts = [r for r in first_gens if not (r.offboard or r.terminated)
                  and r.level in LEADER_LEVELS]
        out["first_leaders"] = len(firsts)
        # Split by campaign wherever the team works more than one — Raf asked
        # for it on Bas's (Hashiras, AT&T + Spectrum). Derived from the board,
        # never a name: a team that is all AT&T would just repeat the total.
        on = {campaign_of(r) for r in people} & set(CAMPAIGNS)
        if len(on) > 1:
            out["first_leaders_by_campaign"] = [
                (c, sum(1 for r in firsts if campaign_of(r) == c))
                for c in CAMPAIGNS if c in on]
    return out


def _avg(total: float, n: int) -> str:
    return "—" if not n else ("%.1f" % (total / n))


# The box reads as four bands, each its own colour, all one type size (Megan
# 2026-09-21): the head count, the week's terminations, then internet and apps
# averages. Order here IS the order on the card.
STAT_BANDS = (
    ("count", (("Total", "total"), ("Total active", "active"),
               ("Leaders", "leaders"), ("1st gen leaders", "first_leaders"),
               ("Entry Lvl", "entry"), ("WK1 New Starts", "week1"))),
    ("term", (("Terminated this week", "terminated"),)),
    ("int", (("New internet / leader", "int_per_leader"),
             ("New internet / entry+leaders", "int_per_active"))),
    ("apps", (("Apps / leader", "apps_per_leader"),
              ("Apps / entry+leaders", "apps_per_active"))),
)


def _stat_dl(members: List[Rep], terminated: Optional[int] = None,
             first_gens: Optional[List[Rep]] = None) -> str:
    st = team_stats(members, terminated, first_gens)
    out = []
    for band, rows in STAT_BANDS:
        for label, key in rows:
            if key not in st:
                continue                   # the office box: no 1st gen row
            out.append('<dt class="b-%s">%s</dt><dd class="b-%s">%s</dd>'
                       % (band, label, band, st[key]))
            if key == "first_leaders":
                for camp, n in st.get("first_leaders_by_campaign", ()):
                    out.append('<dt class="b-%s sub">on %s</dt>'
                               '<dd class="b-%s sub">%s</dd>'
                               % (band, html.escape(camp), band, n))
    return "<dl>%s</dl>" % "".join(out)


def render_html(week: str, reps: List[Rep], groups, palette,
                *, only_team: Optional[str] = None, office: bool = False,
                corrected: bool = False) -> str:
    """`groups` comes from plan_teams — one section per MAIN TEAM, biggest
    first, with the team's leader already lifted onto the roof.

    `only_team` renders ONE team on its own page, for the per-team shots that
    go in the thread (Raf 2026-09-21: "inside the thread, it's just per team").
    `office` renders the closing card of the thread: the header, the colour
    key and the Whole office box, no teams. Since 2026-12-08 the channel post
    is the title alone and every picture is in the thread (Raf: "make this
    post a thread, so same title it currently has but the picture in the
    thread" / "its too much to look at with all the teams in one"), so this
    card is where the key and the office numbers live now.
    """
    css = (Path(__file__).parent / "style.css").read_text()
    shown = ([] if office else
             [g for g in groups if only_team is None or g[0] == only_team])

    sections = []
    for (team, branches_in, lead, lead_name, first_gens, members,
         first_reps) in shown:
        headline = ('<span class="root-node">%s<span class="count">%d/%d</span>'
                    '%s</span>'
                    % (html.escape(team), first_gens,
                       sum(1 for r in members if not r.terminated),
                       ('<span class="lead">%s</span>' % html.escape(lead_name))
                       if lead_name else ""))

        # THE TEAM'S OWN NUMBERS SIT BESIDE THE TEAM (Megan 2026-09-21), where
        # the Lvl 2+ cards used to — they answer questions about the branch you
        # are looking at, so they belong next to it. The cards moved to the
        # bottom, where they read as the office's up-and-coming leaders.
        side = ('<aside class="team-side"><div class="office-box">'
                '<div class="title">%s</div>%s</div></aside>'
                % (html.escape(team),
                   _stat_dl(members, first_gens=first_reps)))

        sections.append(
            '<section><div class="team">%s<div class="root-stem"></div></div>'
            '<div class="body"><div class="map"><div class="rail"></div>'
            '<div class="branches">%s</div></div>%s</div></section>'
            % (headline,
               "".join(_branch(b, palette) for b in branches_in), side))

    # Legend: the weeks that actually exist on this page, in week order.
    on_page = [r for g in shown for r in g[5]] if only_team else reps
    chips = []
    for key in sorted({r.week for r in on_page if r.week},
                      key=lambda k: WEEKS.get(k, (9, k))[0]):
        bg = palette.get(key) or WEEK_FALLBACK.get(key, "#E4E0D6")
        chips.append('<span class="node" style="--fill:%s;--tint:%s">'
                     '<span class="nm">%s</span></span>'
                     % (bg, _ink(bg), html.escape(WEEKS.get(key, (9, key.title()))[1])))
    chips.append('<span class="node" style="--fill:%s;--tint:%s">'
                 '<span class="nm">Week 1 new start</span></span>'
                 % (NEW_START_BG, _ink(NEW_START_BG)))
    if any(r.terminated for r in on_page):
        chips.append('<span class="node gone" style="--fill:#E4E0D6;'
                     '--tint:#3a3630"><span class="nm">Terminated this week'
                     '</span></span>')

    # The office line only belongs on the whole-office page.
    # The office box closes the right-hand column the team boxes run down
    # (Megan 2026-09-21), and the Lvl 2+ cards are gone with it — every number
    # they held is already in a team box.
    totals = ""
    if only_team is None:
        totals = ('<section class="totals">'
                  '<div class="office-box whole"><div class="title">Whole '
                  'office</div>%s</div></section>'
                  % _stat_dl([r for r in reps if not r.offboard]))

    # A THREAD SHOT IS JUST THE TEAM (Raf, via Megan 2026-09-21): the same row
    # as on the big map — roof, branches, that team's box — with no title,
    # eyebrow or legend. A CORRECTED run still says so on every shot, so a
    # forwarded screenshot carries it (Megan 2026-09-24).
    header = ""
    if only_team is None:
        header = ("""<header>
  <h1>Alphalete Mind Map%s</h1>""" % (" — CORRECTED" if corrected else "") + """
  <p class="eyebrow">Pulled from the Sales Board WE %s</p>
  <p class="key">teams by trainer · bubble numbers are 1st gens / whole team</p>
  <div class="legend">%s</div>
</header>""" % (html.escape(week), "".join(chips)))
    elif corrected:
        header = '<p class="corrected">CORRECTED</p>'

    return """<meta charset="utf-8">
<title>Alphalete Sales Board Mind Map</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Nunito:wght@600;700;800&display=swap">
<style>%s</style>
%s
<main class="%s">
%s
%s
</main>""" % (css, header,
              "solo" if only_team else ("office" if office else ""),
              "".join(sections), totals)


# -------------------------------------------------------------------- post
def leader_tags(*, client=None, team_leads=(), tab: Optional[str] = None,
                logfn=print) -> str:
    """Every non-terminated leader on the board, as a mention line.

    Raf 2026-09-21: *"you can just tag every leader in the office from the
    sales board"*. Straight through `gap_alerts.leaders`, which already reads
    that board, honours the do-not-ping list, learns ids from hand-tags and
    NAMES anyone it cannot tag — a second implementation would drift from it
    and the drift would show up as @-pinging somebody who was let go."""
    # THE TEAM LEADERS GO FIRST, AND THEY ARE ADDED BY NAME. Al Kennel and Bas
    # lead Se7en Sins and Hashiras from ABOVE the board — no row, so no
    # Leadership Status for the board reader to find — and the 9/21 thread
    # tagged 31 leaders and neither of the two who run the biggest teams
    # (Megan). `resolve_tags` dedupes by Slack id, so a leader who is on the
    # board as well is still tagged once.
    try:
        from automations.gap_alerts import leaders as GL
        # The SAME tab the map drew. On a Monday the map reads the week that
        # closed while the board reader, left to itself, reads the new one —
        # on 9/21 they matched 31 for 31 by luck; a weekend promotion or
        # termination would have split them.
        found, _tab = GL.read_leaders(tab=tab, logfn=lambda *_a, **_k: None)
        names = [n for n in team_leads if n] + [l.name for l in found]
        ids, missing = GL.resolve_tags(names, client=client, logfn=logfn)
        logfn("  tagging %d leader(s)%s"
              % (len(ids), ", %d with no Slack account" % len(missing)
                 if missing else ""))
        return GL.tag_line(ids, missing)
    except Exception as exc:  # noqa: BLE001 — a tag line is never worth the post
        logfn("  leader tags unavailable (%s: %s) — posting without them"
              % (type(exc).__name__, str(exc)[:120]))
        return ""


def post_title(today: Optional[dt.date] = None, *, corrected: bool = False) -> str:
    """'Alphalete Mind Map : 12/8/26' — the whole channel post now."""
    # No %-m / %-d: Windows strftime has neither. [[feedback_cross_platform_reports]]
    today = today or dt.date.today()
    title = "Alphalete Mind Map : %d/%d/%s" % (today.month, today.day,
                                               today.strftime("%y"))
    if corrected:
        # Its OWN post and thread, not an edit of the morning's — the room has
        # already read that one, and a silent edit would not tell them the
        # numbers moved (Megan 2026-09-24, after the board had Anthony and
        # Coca terminated by mistake).
        title += "  —  *CORRECTED*"
    return title


def post_thread(client, channel: str, *, title: str, shots, week: str,
                tags: str = "", logfn=print) -> dict:
    """The title as the channel message, then INSIDE ITS THREAD: the tag line,
    one picture per team, and the Whole office card.

    Raf 2026-12-08: *"Can we make this post a thread, so same title it
    currently has but the picture in the thread"* and *"just do a screenshot
    per team? Its too much to look at with all the teams in one"*. The big
    all-teams picture is gone from the channel; the parent is the title alone
    ([[feedback_clean_parent_posts]]). A text parent also hands back its own
    ts, so the thread no longer waits on an upload to find what to hang off."""
    from automations.shared import slack_metrics_post as smp
    channel = smp._postable_channel(client, channel)
    parent = client.chat_postMessage(channel=channel, text=title).get("ts")
    if not parent:
        logfn("  %s: the title did not post — nothing else sent" % channel)
        return {"ok": False, "channel": channel, "thread": 0}
    if tags:
        try:
            client.chat_postMessage(channel=channel, thread_ts=parent, text=tags)
        except Exception as exc:  # noqa: BLE001
            logfn("  %s: tag line failed (%s)" % (channel, exc))
    n = post_team_shots(client, channel, parent, shots, week, logfn=logfn)
    return {"ok": True, "channel": channel, "parent_ts": parent, "thread": n}


def _preview_channel(client, who: str) -> str:
    """Where a --dm preview goes. A channel/DM id (C…/G…/D…) as is; otherwise
    ';'-separated people, opened as ONE conversation — two or more names give
    the group DM those people already share with whoever's token this is."""
    from automations.shared import slack_metrics_post as smp
    who = who.strip()
    if who[:1] in ("C", "G", "D") and who.isalnum() and who.upper() == who:
        return who
    ids = [smp._resolve_user_id(client, w.strip())
           for w in who.split(";") if w.strip()]
    return client.conversations_open(users=",".join(ids))["channel"]["id"]


def post(week: str, *, shots=(), team_leads=(), tab: Optional[str] = None,
         dm: Optional[str] = None, corrected: bool = False,
         dry_run: bool = False, logfn=print) -> dict:
    """Title in the level 1 chat (plus any mirror the central table carries
    for it — none today), everything else in its thread. ONE render, N posts.

    `dm` is a PREVIEW (Raf 2026-12-08: "Can we send the updates here between
    us before posting on the lvl 1 chat"): the same title and thread, minus the
    tag line — a preview must never ping thirty leaders."""
    from automations.shared import slack_metrics_post as smp
    title = post_title(corrected=corrected)
    if dry_run:
        return {"dry_run": True, "dm": dm, "title": title,
                "thread": [t for t, _ in shots]}
    client = smp._client()
    if dm:
        res = post_thread(client, _preview_channel(client, dm), title=title,
                          shots=shots, week=week, logfn=logfn)
        return {"preview": res}
    tags = leader_tags(client=client, team_leads=team_leads, tab=tab,
                       logfn=logfn)
    out = {}
    for ch in [CHANNEL[1]] + list(smp.mirror_channels(CHANNEL[1])):
        try:
            res = post_thread(client, ch, title=title, shots=shots, week=week,
                              tags=tags, logfn=logfn)
        except Exception as exc:  # noqa: BLE001
            # A mirror that fails must never take the primary post down with
            # it. [[project_lvl1_chat_mirror]]
            logfn("  post to %s FAILED: %s" % (ch, exc))
            if ch == CHANNEL[1]:
                raise
            out[ch] = False
            continue
        out[ch] = res["ok"]
        out["%s_parent_ts" % ch] = res.get("parent_ts")
        out["%s_thread" % ch] = res["thread"]
    return out

def post_team_shots(client, channel: str, parent: str, team_pngs, week: str,
                    *, logfn=print) -> int:
    """One shot per team under `parent`, IN ORDER. Returns how many landed.

    Each upload waits for its own share before the next one goes: Slack
    finishes small images first, so five uploads fired back to back arrive in
    size order, not team order (Eve 2026-08-19, the knocks thread).
    [[shared.slack_metrics_post.wait_for_share]]"""
    from automations.shared import slack_metrics_post as smp
    posted = 0
    for team, team_png in team_pngs:
        try:
            up = client.files_upload_v2(
                channel=channel, thread_ts=parent, file=str(team_png),
                filename="%s-%s.png" % (_slug(team), week or "week"),
                initial_comment="*%s*" % team)
            smp.wait_for_share(client, channel, parent,
                               smp._uploaded_file_id(up), text="*%s*" % team)
            posted += 1
        except Exception as exc:  # noqa: BLE001
            logfn("  %s: %r shot failed (%s)" % (channel, team, exc))
    return posted


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "team"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="build + render only, post nothing")
    ap.add_argument("--dm", metavar="WHO",
                    help="PREVIEW: post the title + thread (no tag line) to "
                         "this DM instead of the channel. ';'-separated names "
                         "make one group DM; a C/G/D id is used as is. Posts "
                         "as whoever's token runs it")
    ap.add_argument("--tab", help="read a specific 'Sales Board WE m.d' tab")
    ap.add_argument("--corrected", action="store_true",
                    help="post a fresh map headed CORRECTED, with its own "
                         "thread — for a day the sales board was wrong when "
                         "the morning's map ran")
    ap.add_argument("--tag-onto", metavar="TS",
                    help="tag ONLY the --names people under an existing post "
                         "in the level 1 chat — for leaders a day's tag line "
                         "missed, without re-pinging everyone it already got")
    ap.add_argument("--names", default="",
                    help="';'-separated names for --tag-onto (semicolons, not "
                         "commas: the queue sheet eats commas)")
    ap.add_argument("--retag", metavar="TS",
                    help="REWRITE an existing tag-line message (its own ts) "
                         "to today's full list — team leaders first, then the "
                         "board's leaders. An edit: nobody is pinged again")
    ap.add_argument("--thread-onto", metavar="TS",
                    help="post ONLY the thread (tag line + team shots) under "
                         "an existing map post in the level 1 chat — for a "
                         "day whose thread did not land")
    args = ap.parse_args(argv)

    if args.tag_onto:
        # 9/21: the tag line missed Al Kennel and Bas. Tag just them under that
        # morning's thread — re-running the whole tag line would ping the 31
        # people it already reached a second time.
        from automations.gap_alerts import leaders as GL
        from automations.shared import slack_metrics_post as smp
        names = [n.strip() for n in args.names.split(";") if n.strip()]
        if not names:
            print("  --tag-onto needs --names")
            return 2
        client = smp._client()
        ids, missing = GL.resolve_tags(names, client=client)
        line = GL.tag_line(ids, missing)
        if not ids:
            print("  nobody resolved — nothing posted (%s)" % ", ".join(missing))
            return 1
        client.chat_postMessage(channel=CHANNEL[1], thread_ts=args.tag_onto,
                                text=line)
        print("  tagged %d under %s%s" % (len(ids), args.tag_onto,
              " (no Slack account: %s)" % ", ".join(missing) if missing else ""))
        return 0

    today = dt.date.today()
    title, reps, palette, gone = read_board(today, tab=args.tab)

    # Trainer names nobody on this week's board answers to. The terminated rows
    # answer some of them for free; the rest are looked up on earlier weeks, so
    # somebody who left the roster hands their people to their own upline
    # instead of coming back as a head node.
    live = {_base(r.name): r for r in reps if not r.terminated}
    wanted = {_base(t) for t in [r.trainer for r in reps]
              if _base(t) and _base(t) not in OFFICE_TRAINERS
              and _resolve(t, live) is None}
    departed = dict(gone)
    still = {w for w in wanted if w not in departed}
    if still:
        departed.update(lookback_trainers(BD.open_by_key(SHEET_ID), today,
                                          still, tab=title))
    roots = build_tree(reps, departed=departed)
    groups = plan_teams(roots, reps)
    if args.retag:
        # 9/21: the morning's tag line missed Al Kennel and Bas. Edit it in
        # place so ONE message carries everyone (Megan) — chat.update, so the
        # 31 already tagged are not pinged a second time. Only the author can
        # edit, so this has to run as Lucy, on a Lucy.
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        tags = leader_tags(client=client, tab=title,
                           team_leads=[g[3] for g in groups if g[3]])
        if not tags:
            print("  no tag line built — nothing edited")
            return 1
        client.chat_update(channel=CHANNEL[1], ts=args.retag, text=tags)
        print("  tag line %s rewritten: %d mention(s)"
              % (args.retag, tags.count("<@")))
        return 0

    # 'Sales Board WE 9.20' -> '9.20'. The tab's own "WE" is the week label
    # everywhere else, but the header already says "Week ending".
    week = title.replace("Sales Board ", "").replace("WE ", "").strip()
    print("  %d people, %d teams (%s)"
          % (sum(1 for r in reps if not r.offboard), len(groups),
             ", ".join("%s %d%s" % (g[0], len(g[5]),
                                    " led by %s" % g[3] if g[3] else "")
                       for g in groups)))

    from automations.team_tree.run import render_png   # one screenshotter
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Clear last run's pictures first: a team that has since been renamed or
    # emptied would otherwise leave its old PNG on disk, one directory listing
    # away from being posted as if it were today's. (mind_map.* is the old
    # all-teams picture, no longer made — Raf 2026-12-08.)
    for stale in [*OUT_DIR.glob("team-*.*"), *OUT_DIR.glob("mind_map.*"),
                  *OUT_DIR.glob("whole-office.*")]:
        stale.unlink()

    # THE THREAD: one picture per team (Raf 2026-12-08: "just do a screenshot
    # per team? Its too much to look at with all the teams in one"), then the
    # Whole office card, which carries the colour key and the office box the
    # big picture used to. Each its own window: a single team is a fraction of
    # the office, and an office-sized apron would swallow it.
    shots = []
    pages = [(team, "team-%s" % _slug(team),
              dict(only_team=team), (2400, 2000)) for team, *_ in groups]
    pages.append(("Whole office", "whole-office", dict(office=True),
                  (1400, 1400)))
    for label, stem, mode, window in pages:
        page_html, page_png = OUT_DIR / (stem + ".html"), OUT_DIR / (stem + ".png")
        page_html.write_text(
            render_html(week, reps, groups, palette, corrected=args.corrected,
                        **mode), encoding="utf-8")
        began = time.time()
        render_png(page_html, page_png, window=window)
        print("  %s rendered in %.1fs" % (label, time.time() - began))
        shots.append((label, page_png))
    print("  %d picture(s) for the thread" % len(shots))

    if args.dry_run and not args.dm:
        print("  dry-run: not posting")
        return 0

    if args.thread_onto:
        # Backfill: the title is already up but its thread is not. Tag line +
        # pictures under IT, nothing new in the channel.
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        tags = leader_tags(client=client, tab=title,
                           team_leads=[g[3] for g in groups if g[3]])
        if tags:
            client.chat_postMessage(channel=CHANNEL[1],
                                    thread_ts=args.thread_onto, text=tags)
        n = post_team_shots(client, CHANNEL[1], args.thread_onto, shots, week)
        print("  thread backfilled under %s: tags=%s, %d/%d pictures"
              % (args.thread_onto, bool(tags), n, len(shots)))
        return 0 if n == len(shots) else 1

    out = post(week, shots=shots, team_leads=[g[3] for g in groups if g[3]],
               tab=title, dm=args.dm, corrected=args.corrected,
               dry_run=args.dry_run)
    print("  posted: %s" % out)
    if args.dry_run:
        return 0
    if args.dm:
        res = out.get("preview") or {}
        return 0 if res.get("ok") and res.get("thread") == len(shots) else 1
    # GREEN ONLY WHEN IT ALL LANDED: the title, and every picture in its
    # thread. The 9/21 7am run exited 0 with an empty thread, and the Hub pill
    # said it had delivered. [[feedback_green_means_delivered]]
    want = len(shots)
    short = [ch for ch in [CHANNEL[1]]
             if not out.get(ch) or out.get("%s_thread" % ch, 0) < want]
    if short:
        print("  INCOMPLETE: %s got the title but %s of %d pictures"
              % (", ".join(short),
                 ", ".join(str(out.get("%s_thread" % c, 0)) for c in short),
                 want))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
