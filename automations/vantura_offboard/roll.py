"""Who the Vantura Roll Call says is gone, minus anyone it ALSO says is here.

The Roll Call (Vantura Master Sales Board) has one row per person per stint:
A week ending, B Status, D Campaign, E name, N Date Gone. A person is a
candidate when a row says Terminated AND nothing else on the sheet says they
are still around:

  * no other row for the same person is Active / New Start / blank — a rehire
    keeps their old Terminated row (Aaron De La Torre on 12/13), and some
    people have a stale Terminated duplicate under a second spelling (Jaime
    Castillo Ii vs Jaime Jacob Castillo, 12/13);
  * they are not on the NDS or Verizon Sales Board without a T this week
    (this week's terminations stay on the board with T in the day cells);
  * the master's own 'Name Aliases' tab bridges spellings both ways.

Every mistake here has to land on the SAFE side: two different people with
similar names are treated as one, which can only make a terminated person
look active (skipped), never make an active person look gone.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master Sales Board
ROLL_TAB, ALIAS_TAB = "Roll Call", "Name Aliases"
# Sales placed under someone else's SaraPlus login (Customer | Sale Date |
# From Rep | To Rep | ...). A From Rep whose login others still sell under
# stays in OwnerVille: retiring them could shut the login off (Esmeralda
# Gonzalez, terminated 11/25, still Jacob's/Eduardo's/Rocco's login 12/13).
TRANSFERS_TAB = "Payroll Transfers"
BOARD_TABS = ("NDS Sales Board", "Verizon Sales Board")

# Roll Call headers (row 2), found by label: the bound script owns the layout.
H_WEEK, H_STATUS, H_CAMP, H_NAME, H_GONE = (
    "week ending", "status", "campaign", "roll call", "date gone")
# Sales Board: header row 4, reps from row 5, B = name, E:K = Mon..Sun,
# M = Trainer, N = Field Status.
BOARD_FIRST_ROW, BOARD_NAME_COL, BOARD_DAYS = 5, 1, slice(4, 11)
BOARD_TRAINER_COL, BOARD_FIELD_COL = 12, 13

_SUFFIX = {"jr", "sr", "ii", "iii", "iv"}


def toks(name: str) -> List[str]:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z ]+", " ", s.lower().replace("-", " ").replace("'", ""))
    return [t for t in s.split() if t not in _SUFFIX]


def same_person(a: str, b: str) -> bool:
    """Same first name, and one name's words all inside the other's (middle
    names, second surnames). Needs two words on the short side, so 'Jacob'
    alone never matches 'Jacob Ortega'."""
    ta, tb = toks(a), toks(b)
    if not ta or not tb or ta[0] != tb[0]:
        return False
    if ta == tb:
        return True
    sa, sb = set(ta), set(tb)
    short, long_ = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    return len(short) >= 2 and short <= long_


def parse_date(s) -> Optional[dt.date]:
    s = str(s or "").strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


@dataclass
class Gone:
    name: str
    campaign: str
    gone: Optional[dt.date]      # Date Gone; None when the row left it blank
    week: str
    row: int                     # 1-based sheet row, for the log

    @property
    def key(self) -> str:
        return " ".join(toks(self.name))


def _header(vals: List[list], labels: Iterable[str]) -> Tuple[int, Dict[str, int]]:
    for i, row in enumerate(vals[:6]):
        cols = {str(c).strip().lower(): j for j, c in enumerate(row)}
        if all(l in cols for l in labels):
            return i, {l: cols[l] for l in labels}
    raise RuntimeError(f"header not found (looking for {list(labels)})")


def _cell(row: list, j: int) -> str:
    return str(row[j]).strip() if j < len(row) else ""


DAY_LABELS = ("mon", "tue", "wed", "thu", "fri", "sat")


def day_cols(header: list) -> List[int]:
    """The Roll Call's Mon..Sat attendance columns, by header label."""
    return [j for j, h in enumerate(header) if str(h).strip().lower() in DAY_LABELS]


def all_names(roll_vals: List[list]) -> List[str]:
    """Every name on the Roll Call, any status, any week."""
    try:
        h, c = _header(roll_vals, (H_NAME,))
    except RuntimeError:
        return []
    return [n for n in dict.fromkeys(_cell(r, c[H_NAME]) for r in roll_vals[h + 1:]) if n]


def board_people(rows: List[list]) -> List[Tuple[str, bool]]:
    """(name, has a T this week) for the board's REP block only: row 5 down to
    the totals row ('AT&T NDS' / 'Verizon'), the first row with neither a
    Trainer (M) nor a Field Status (N). Every rep has one of the two (12/13).
    The blocks under it -- % on the Board, Teams, and the new starts' WEEK 1/2
    roll with its own Date Gone column -- are not "who's on the board": last
    week's terminations sit there and would look still around for a week."""
    out = []
    for r in rows[BOARD_FIRST_ROW - 1:]:
        name = _cell(r, BOARD_NAME_COL)
        if not name or not (_cell(r, BOARD_TRAINER_COL) or _cell(r, BOARD_FIELD_COL)):
            break
        days = [str(x).strip().upper() for x in r[BOARD_DAYS]]
        out.append((name, "T" in days))
    return out


def alias_pairs(vals: List[list]) -> List[Tuple[str, str]]:
    return [(r[0].strip(), r[1].strip()) for r in vals[1:]
            if len(r) > 1 and str(r[0]).strip() and str(r[1]).strip()]


def candidates(roll_vals: List[list], boards: Dict[str, List[list]],
               aliases: List[Tuple[str, str]] = (),
               since: Optional[dt.date] = None
               ) -> Tuple[List[Gone], List[Tuple[str, str]], List[str]]:
    """(gone, skipped [(name, why)], here_names).

    gone: one entry per person (latest Date Gone wins), newest first, rows with
    no Date Gone last. `since`: only Date Gone on/after it (blank dates out).
    here_names: everyone the sheet says is still around -- the OwnerVille and
    Slack side checks its matches against it too."""
    h, c = _header(roll_vals, (H_WEEK, H_STATUS, H_CAMP, H_NAME, H_GONE))
    days = day_cols(roll_vals[h])
    rows = []
    for i, r in enumerate(roll_vals[h + 1:], start=h + 2):
        name = _cell(r, c[H_NAME])
        if name:
            st = _cell(r, c[H_STATUS])
            # Carlos 12/13: "people marked T on our roll call". A T in the
            # week's attendance is a termination even before Status says so.
            if any(_cell(r, j).upper() == "T" for j in days):
                st = st if st.lower().startswith("term") else "Terminated (T)"
            rows.append((i, name, st, _cell(r, c[H_CAMP]),
                         _cell(r, c[H_WEEK]), parse_date(_cell(r, c[H_GONE]))))
    here = {name for _, name, st, *_ in rows if not st.lower().startswith("term")}
    for tab_rows in boards.values():
        here |= {n for n, has_t in board_people(tab_rows) if not has_t}
    # Aliases widen "here": an alias of someone here is here.
    for a, b in aliases:
        if any(same_person(a, x) for x in here):
            here.add(b)
        if any(same_person(b, x) for x in here):
            here.add(a)

    gone: List[Gone] = []
    skipped: List[Tuple[str, str]] = []
    for i, name, st, camp, week, gdate in rows:
        if not st.lower().startswith("term"):
            continue
        if since and (gdate is None or gdate < since):
            continue
        if len(toks(name)) < 2:
            skipped.append((name, "only one name on the Roll Call, too short to match"))
            continue
        twin = next((x for x in here if same_person(name, x)), None)
        if twin:
            skipped.append((name, f"still around as '{twin}'"))
            continue
        prev = next((g for g in gone if same_person(g.name, name)), None)
        if prev:
            if gdate and (prev.gone is None or gdate > prev.gone):
                prev.gone, prev.row, prev.week, prev.campaign = gdate, i, week, camp
            if len(toks(name)) > len(toks(prev.name)):
                prev.name = name            # keep the fuller spelling
            continue
        gone.append(Gone(name, camp, gdate, week, i))
    gone.sort(key=lambda g: (g.gone is None, -(g.gone.toordinal() if g.gone else 0)))
    return gone, skipped, sorted(here)


def login_owners(vals: List[list]) -> List[str]:
    """From Reps on Payroll Transfers whose login someone ELSE sells under
    (a row whose From and To are one person is a spelling fix, not a login)."""
    if not vals:
        return []
    try:
        h, c = _header(vals, ("from rep", "to rep"))
    except RuntimeError:
        return []
    out = []
    for r in vals[h + 1:]:
        fr, to = _cell(r, c["from rep"]), _cell(r, c["to rep"])
        if fr and to and not same_person(fr, to) and fr not in out:
            out.append(fr)
    return out


def read(sh) -> dict:
    """Every range candidates() needs, in one batch call. Only the Roll Call is
    required; a missing alias tab or board just means less protection data,
    so it is logged by the caller, never guessed around."""
    titles = {ws.title for ws in sh.worksheets()}
    if ROLL_TAB not in titles:
        raise RuntimeError(f"no '{ROLL_TAB}' tab in the Vantura master")
    want = ([(ROLL_TAB, "A1:P4000")] + [(t, "A1:P80") for t in BOARD_TABS]
            + [(ALIAS_TAB, "A1:B500"), (TRANSFERS_TAB, "A1:H500")])
    want = [(t, r) for t, r in want if t in titles]
    got = sh.values_batch_get([f"'{t}'!{r}" for t, r in want]).get("valueRanges", [])
    vals = {t: g.get("values", []) for (t, _), g in zip(want, got)}
    return {"roll": vals[ROLL_TAB],
            "boards": {t: vals[t] for t in BOARD_TABS if t in vals},
            "aliases": alias_pairs(vals.get(ALIAS_TAB, [])),
            "login_owners": login_owners(vals.get(TRANSFERS_TAB, [])),
            "missing": [t for t in (*BOARD_TABS, ALIAS_TAB, TRANSFERS_TAB) if t not in titles]}
