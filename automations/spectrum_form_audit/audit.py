"""Pure logic: read the board grid + the form rows, compare, write the reply.

No Sheets/Slack calls here, so the tests can feed plain lists.

BOARD  'Alphalete SALES BOARD 2025' → tab 'Sales Board WE m.d' → row 1 day
       names (MON..SUN) → the first 'Apps' and 'Int' columns at/after each
       day's header (row 3) → one row per rep (col C) between the '#' header row and the
       'TOTALS' row → only reps whose 'Campaign' column says Spectrum.
FORM   same workbook → tab 'Spectrum Sales' (the Google Form responses) →
       'Sale Date' + 'Rep First and Last Name' + 'Account Number'.

INTERNET ONLY (Twaddle 2026-12-14): owed = the board's 'Int' count, against
the forms whose "What all did you sell" has INT. Phones/TV never owe a form.

A form that IS there but slightly off is not "missing" (12/14: 4 of 9 were):
  - dated the next morning (sent before 10am with that day's date), or one day
    off from the same rep's gap
  - filed under a teammate: the teammate has one form too many that day, and it
    was sold under a code the short rep also sells under → listed apart

Every column is found by its header text, never by index.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

DAY_NAMES = ["MON", "TUES", "WED", "THU", "FRI", "SAT", "SUN"]

_PARENS = re.compile(r"\([^)]*\)")
_NONALNUM = re.compile(r"[^a-z0-9 ]+")

# First names reps type on the form vs how the board spells them. Both sides
# are folded to the same canonical key.
NICKNAMES = {
    "nick": "nicholas", "nic": "nicholas", "nicolas": "nicholas",
    "mike": "michael", "chris": "christopher", "matt": "matthew",
    "alex": "alexander", "tony": "anthony", "jon": "jonathan",
    "dan": "daniel", "danny": "daniel", "will": "william", "bill": "william",
    "joe": "joseph", "josh": "joshua", "jake": "jacob", "mo": "mohammad",
    "mohammed": "mohammad", "muhammad": "mohammad", "mohamed": "mohammad",
}


def norm(name: str) -> str:
    s = _PARENS.sub(" ", str(name or "").replace("\xa0", " ").lower())
    s = _NONALNUM.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _first_last(name: str) -> Tuple[str, str]:
    toks = norm(name).split()
    if not toks:
        return "", ""
    first = NICKNAMES.get(toks[0], toks[0])
    return first, (toks[-1] if len(toks) > 1 else "")


def _firsts_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 3 and long_.startswith(short)


def match_rep(form_name: str, board_names: Iterable[str]) -> Optional[str]:
    """The board spelling `form_name` refers to, or None.

    1. same last name + same first name (nicknames folded, 'Moh' ~ 'Mohammad')
    2. same first name + the last name is any of the other's surnames
       ('Rayner Ramirez' ~ 'Rayner Ramirez Delgado'), only ONE board rep fits
    3. same last name and only ONE board rep has it
    4. a one-word form name that is exactly one rep's first name
    """
    board_names = list(board_names)
    f_first, f_last = _first_last(form_name)
    if not f_first:
        return None
    parsed = [(b, *_first_last(b)) for b in board_names]
    if f_last:
        hits = [b for b, fi, la in parsed
                if la == f_last and _firsts_match(fi, f_first)]
        if len(hits) == 1:
            return hits[0]
        f_sur = set(norm(form_name).split()[1:])
        hits = [b for b, fi, la in parsed
                if la and _firsts_match(fi, f_first)
                and (f_last in norm(b).split()[1:] or la in f_sur)]
        if len(hits) == 1:
            return hits[0]
        same_last = [b for b, _fi, la in parsed if la == f_last]
        if len(same_last) == 1:
            return same_last[0]
        return None
    hits = [b for b, fi, _la in parsed if fi == f_first]
    return hits[0] if len(hits) == 1 else None


def parse_date(s) -> Optional[dt.date]:
    s = str(s or "").strip().split(" ")[0]
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _num(v) -> int:
    try:
        return int(round(float(str(v).replace(",", "").strip())))
    except ValueError:
        return 0                     # 'X' (off), blank, text


# ---------------------------------------------------------------- the board

@dataclass
class Board:
    week_ending: dt.date
    # rep (board spelling) -> {date: apps}
    apps: Dict[str, Dict[dt.date, int]] = field(default_factory=dict)
    other_reps: List[str] = field(default_factory=list)   # non-Spectrum
    # rep (board spelling) -> {date: internet sales}
    ints: Dict[str, Dict[dt.date, int]] = field(default_factory=dict)

    def owed(self, rep: str, day: dt.date) -> int:
        """Forms this rep owes that day: one per internet sale."""
        return self.ints.get(rep, {}).get(day, 0)


def _hdr(cell) -> str:
    return str(cell or "").replace("\n", " ").strip().lower()


def read_board(grid: List[List[str]], week_ending: dt.date,
               campaign: str = "spectrum") -> Board:
    if not grid:
        raise RuntimeError("the Sales Board week tab came back empty")
    width = max(len(r) for r in grid)
    g = [list(r) + [""] * (width - len(r)) for r in grid]

    camp_col = next((j for j, c in enumerate(g[0]) if _hdr(c) == "campaign"),
                    None)
    hdr = next((i for i, r in enumerate(g[:8]) if str(r[1]).strip() == "#"),
               None)
    totals = next((i for i, r in enumerate(g)
                   if str(r[2]).strip().upper() == "TOTALS"), None)
    if camp_col is None or hdr is None or totals is None:
        raise RuntimeError(
            "couldn't find the board's landmarks (Campaign col=%s, '#' row=%s,"
            " TOTALS row=%s) — refusing to guess" % (camp_col, hdr, totals))

    monday = week_ending - dt.timedelta(days=6)
    day_cols: Dict[dt.date, int] = {}
    int_cols: Dict[dt.date, int] = {}
    for k, name in enumerate(DAY_NAMES):
        start = next((j for j, c in enumerate(g[0])
                      if str(c).strip().upper() == name), None)
        if start is None:
            continue
        col = next((j for j in range(start, min(start + 4, width))
                    if _hdr(g[hdr][j]) == "apps"), None)
        icol = next((j for j in range(start, min(start + 4, width))
                     if _hdr(g[hdr][j]) == "int"), None)
        if col is not None and icol is not None:
            day_cols[monday + dt.timedelta(days=k)] = col
            int_cols[monday + dt.timedelta(days=k)] = icol
    if len(day_cols) != 7:
        raise RuntimeError("found Apps + Int columns for %d of 7 days — the "
                           "tab layout changed" % len(day_cols))

    b = Board(week_ending=week_ending)
    for i in range(hdr + 1, totals):
        row = g[i]
        name = str(row[2]).strip()
        if not name:
            continue
        if str(row[camp_col]).strip().lower() != campaign:
            b.other_reps.append(name)
            continue
        b.apps[name] = {d: _num(row[c]) for d, c in day_cols.items()}
        b.ints[name] = {d: _num(row[c]) for d, c in int_cols.items()}
    return b


# ----------------------------------------------------------------- the form

@dataclass
class FormRow:
    sale_date: dt.date
    rep: str
    customer: str
    account: str
    sold: str = ""                # 'INT, Phones' ('' = form didn't ask)
    code: str = ""                # whose code it was sold under
    sent: Optional[dt.datetime] = None

    @property
    def internet(self) -> bool:
        return not self.sold or "INT" in re.findall(r"[A-Z]+", self.sold.upper())


def _sent_at(s) -> Optional[dt.datetime]:
    try:
        return dt.datetime.strptime(str(s or "").strip(), "%m/%d/%Y %H:%M:%S")
    except ValueError:
        return None


def read_form(grid: List[List[str]]) -> List[FormRow]:
    if not grid:
        return []
    head = [_hdr(c) for c in grid[0]]

    def col(*want):
        return next((j for j, h in enumerate(head)
                     if any(h.startswith(w) for w in want)), None)

    c_date = col("sale date")
    # The rep column was 'Rep First and Last Name' until 12/2026, when the
    # form question became "Who's name should this sale go to for the sales
    # board? ..." (a separate "Who's CODE was this sale written under?"
    # column came in too — that one is NOT who the board credits).
    c_rep = col("rep first")
    if c_rep is None:
        c_rep = next((j for j, h in enumerate(head)
                      if "sale go to" in h and "sales board" in h), None)
    c_cust, c_acct = col("customer"), col("account")
    c_sold, c_sent = col("what all did you sell"), col("timestamp")
    c_code = next((j for j, h in enumerate(head) if "code was this sale" in h),
                  None)
    if c_date is None or c_rep is None:
        raise RuntimeError("form tab: no 'Sale Date' / 'Rep First and Last "
                           "Name' header — the form changed")
    out = []
    for r in grid[1:]:
        r = list(r) + [""] * (len(head) - len(r))
        d = parse_date(r[c_date])
        rep = str(r[c_rep]).strip()
        if not d or not rep:
            continue                    # notes typed under the responses
        get = lambda c: str(r[c]).strip() if c is not None else ""  # noqa: E731
        out.append(FormRow(d, rep, get(c_cust), get(c_acct), get(c_sold),
                           get(c_code), _sent_at(get(c_sent))))
    return out


def _sale_key(row: FormRow) -> str:
    """One sale = one account. A rep who submits the same account twice (it
    happens — Mohammad 11/24) counts once."""
    digits = re.sub(r"\D", "", row.account)
    return digits if len(digits) >= 6 else "cust:" + norm(row.customer)


# --------------------------------------------------------------- comparison

@dataclass
class Gap:
    rep: str
    day: dt.date
    board: int                    # internet sales on the board
    forms: int
    repeats: int = 0              # same account submitted again that day


@dataclass
class Swap:
    """A form that looks filed under the wrong rep."""
    rep: str                      # short one form
    day: dt.date
    filed_under: str              # has one too many


@dataclass
class Result:
    days: List[dt.date]
    missing: List[Gap]            # owed > forms → the rep owes a form
    extra: List[Gap]              # forms > board → board needs updating
    unmatched: Dict[str, List[dt.date]]   # form name we can't place
    board_total: int
    form_total: int
    swaps: List[Swap] = field(default_factory=list)


MORNING = 10        # a form sent before 10am is about the day before


def compare(board: Board, form_rows: List[FormRow],
            days: List[dt.date]) -> Result:
    dayset = set(days)
    one = dt.timedelta(days=1)
    spectrum = list(board.apps)
    everyone = spectrum + board.other_reps
    # (rep, day) -> {sale key: code it was sold under}
    forms: Dict[Tuple[str, dt.date], Dict[str, str]] = defaultdict(dict)
    early: Dict[Tuple[str, dt.date], set] = defaultdict(set)
    repeats: Dict[Tuple[str, dt.date], int] = defaultdict(int)
    codes: Dict[str, set] = defaultdict(set)   # rep -> codes they sell under
    unmatched: Dict[str, set] = defaultdict(set)
    for r in form_rows:
        if not r.internet or not (r.sale_date in dayset
                                  or r.sale_date - one in dayset):
            continue
        who = match_rep(r.rep, spectrum) or match_rep(r.rep, everyone)
        if who is None:
            if r.sale_date in dayset:
                unmatched[r.rep.strip().title()].add(r.sale_date)
            continue
        slot, key = (who, r.sale_date), _sale_key(r)
        code = (match_rep(r.code, everyone) or norm(r.code)) if r.code else ""
        if code:
            codes[who].add(code)
        if key in forms[slot]:
            repeats[slot] += 1
        forms[slot][key] = code
        if r.sent and r.sent.date() == r.sale_date and r.sent.hour < MORNING:
            early[slot].add(key)

    reps = sorted(set(spectrum) | {w for w, _d in forms})

    def spare(rep, d) -> int:                # + too many forms, - short
        return len(forms.get((rep, d), ())) - board.owed(rep, d)

    def move(rep, src, dst, keys) -> None:
        for key in sorted(keys):
            if spare(rep, dst) >= 0:
                return
            forms[rep, dst][key] = forms[rep, src].pop(key)

    for rep in reps:
        for d in days:                       # sent next morning, dated that day
            move(rep, d + one, d, early.get((rep, d + one), ()))
        for d in days:                       # one day off, both days checked
            for near in (d - one, d + one):
                if near in dayset and spare(rep, near) > 0:
                    move(rep, near, d, list(forms[rep, near])[:spare(rep, near)])

    missing, extra, swaps = [], [], []
    board_total = sum(board.owed(rep, d) for rep in reps for d in days)
    form_total = sum(len(v) for (_r, d), v in forms.items() if d in dayset)
    for d in days:
        left = {rep: spare(rep, d) for rep in reps}
        for rep in reps:
            for mate in reps:
                shared = codes[rep] & set(forms.get((mate, d), {}).values())
                while left[rep] < 0 < left[mate] and shared:
                    left[rep] += 1
                    left[mate] -= 1
                    swaps.append(Swap(rep, d, mate))
            if left[rep] < 0:
                b = board.owed(rep, d)
                missing.append(Gap(rep, d, b, b + left[rep],
                                   repeats.get((rep, d), 0)))
        for rep in reps:
            if left[rep] > 0:
                b = board.owed(rep, d)
                extra.append(Gap(rep, d, b, b + left[rep]))
    order = lambda g: (g.rep, g.day)         # noqa: E731
    return Result(days, sorted(missing, key=order), sorted(extra, key=order),
                  {k: sorted(v) for k, v in unmatched.items()},
                  board_total, form_total, sorted(swaps, key=order))


# -------------------------------------------------------------------- text

def clean_name(board_name: str) -> str:
    return re.sub(r"\s+", " ", _PARENS.sub(" ", board_name)).strip()


def _d(d: dt.date) -> str:
    return "%s %d/%d" % (d.strftime("%a"), d.month, d.day)


def _span(days: List[dt.date]) -> str:
    if len(days) == 1:
        return _d(days[0])
    return "%s – %s" % (_d(days[0]), _d(days[-1]))


def render(res: Result, *, tags: Dict[str, str], watchers: List[str],
           form_url: str, night: bool = False,
           fixed_since_morning: Iterable[str] = ()) -> str:
    """The Slack reply. `tags`: clean rep name -> Slack id (missing ones are
    shown in bold instead). `watchers`: ids tagged at the bottom (Raf, Twaddle).
    """
    lines: List[str] = []
    when = "Night check" if night else "Morning check"
    lines.append("*%s — %s*  (internet sales on the board %d · internet forms %d)"
                 % (when, _span(res.days), res.board_total, res.form_total))

    fixed = sorted(set(fixed_since_morning))
    if night and fixed:
        lines.append(":white_check_mark: Submitted since this morning: "
                     + ", ".join(fixed))

    if not (res.missing or res.extra or res.unmatched or res.swaps):
        lines.append(":white_check_mark: Every Spectrum internet on the "
                     "Sales Board has a web form. We're good.")
    if res.missing:
        total = sum(g.board - g.forms for g in res.missing)
        lines.append("")
        lines.append(":rotating_light: *%s %d web form%s* (internet on the "
                     "Sales Board, no form):"
                     % ("Still missing" if night else "Missing", total,
                        "" if total == 1 else "s"))
        by_rep: Dict[str, List[Gap]] = defaultdict(list)
        for g in res.missing:
            by_rep[clean_name(g.rep)].append(g)
        for rep in sorted(by_rep):
            gaps = by_rep[rep]
            owed = sum(g.board - g.forms for g in gaps)
            who = "<@%s>" % tags[rep] if tags.get(rep) else "*%s*" % rep
            detail = ", ".join("%s (%d sold, %d form%s%s)"
                               % (_d(g.day), g.board, g.forms,
                                  "" if g.forms == 1 else "s",
                                  ", same account sent twice" if g.repeats
                                  else "") for g in gaps)
            lines.append("• %s — missing *%d* — %s" % (who, owed, detail))
        lines.append("Submit one form per internet sale: %s" % form_url)
    if res.swaps:
        lines.append("")
        lines.append(":busts_in_silhouette: *Form looks filed under the wrong "
                     "rep* (not counted as missing):")
        for w in res.swaps:
            lines.append("• %s — %s: the form is under %s"
                         % (clean_name(w.rep), _d(w.day),
                            clean_name(w.filed_under)))
    if res.extra:
        lines.append("")
        lines.append(":clipboard: *On the form, not on the Sales Board yet* "
                     "(board needs updating):")
        for g in sorted(res.extra, key=lambda g: (clean_name(g.rep), g.day)):
            lines.append("• %s — %s: %d form%s, board shows %d"
                         % (clean_name(g.rep), _d(g.day), g.forms,
                            "" if g.forms == 1 else "s", g.board))
    if res.unmatched:
        lines.append("")
        lines.append(":grey_question: *Form names not on this week's board:* "
                     + "; ".join("%s (%s)" % (n, ", ".join(_d(d) for d in ds))
                                 for n, ds in sorted(res.unmatched.items())))
    if watchers:
        lines.append("")
        lines.append(" ".join("<@%s>" % w for w in watchers))
    return "\n".join(lines)
