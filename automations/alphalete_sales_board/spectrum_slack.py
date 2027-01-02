"""Spectrum sales for the live scoreboard, counted off the reps' own Slack posts.

WHY SLACK. Spectrum (Charter) has no live sale tracking yet -- the Order Log
in Charter's Tableau only lands the next morning. So the day's Spectrum sales
are what the reps post in #alphalete-sales, and nowhere else (Megan
2026-12-14: "we'll just have to count the Slack postings").

THE POST. Every sale, the seller re-posts the room's running tally with their
own line added. It carries an AT&T (FIBER) section and a Spectrum section; the
newest post holds the whole day. Read across Mon 12/7 - Mon 12/14:

    :wireless:Spectrum Cats:wireless:      <- header; also "SPECTRUM",
                                              "*Spectrum CATS*:monkey:", "Spectrum"
    Erron:wireless:                        <- 1 Spectrum Internet
    Tori :wireless: :iphone: :iphone:      <- 1 Internet + 2 mobile lines
    Chloe/ Ronnaee :wireless::tv:          <- a shared sale (ride-along): one
                                              line, counted ONCE, both names shown
    Nik:wireless:(2gig)                    <- notes in brackets are ignored
    *Gage* :wireless::wireless:            <- bold names (Saturday's format)
    7/32                                   <- the room's own running count: ends
                                              the section, never used as the number

WHAT COUNTS (Megan 2026-12-14: "1 Spectrum internet for Erron, Gage, Khalil
and Tori. And then Tori also got 2 Spectrum lines"):
    :wireless:                    -> Spectrum INT
    :iphone: / :calling:          -> Spectrum NL (a mobile line)
    :tv:                          -> Spectrum TV
Nothing else: a home-phone (:phone:, :telephone_receiver:) is not in the room's
own count either, and the odd sticker on a name (:female_fairy:) is not a sale.
The room's "N/M" number is hand-kept and drifts by a sale or two (12/14: the
lines add to 6, the post says 7), so it is never the source.

NOT A SUM OF POSTS: each post is the whole day so far, and summing them would
count Erron once per post after his sale. Each LINE counts once, at the
highest it reached today -- see day_rows() for the stale copies and renamed
lines that rule is there for.

Never raises into a caller: no token, no channel, a Slack hiccup -> None, and
the scoreboard goes out without its Spectrum block rather than not at all.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Whose scoreboard carries it: Raf's office (icd_alerts.offices key), the only
# one whose reps sell Spectrum and post it in this channel.
OFFICE_KEYS = ("raf",)

CHANNEL_ID = "C068PH3RFSM"            # #alphalete-sales (where the reps post)
CHANNEL_NAME = "#alphalete-sales"
LUCY = "U0BCG8F9B5Z"                  # Lucy Reporting -- her own posts are not sales
TZ = "America/Chicago"

# Names reps post under that no board first name gives away: posted name
# (lowercase) -> the board's full name. A first name the board has only once
# needs no entry ('Tori' finds Tori Whetsel on her own). If the board name
# stops matching anyone, the posted name shows as typed, in Unassigned.
NICKNAMES = {
    "mo": "Mohammad Samandary",        # Megan 2026-12-14: "Mo is Mohammed"
    # Megan 2026-12-14, from the week's unplaced names (she flagged only Mike
    # and Alex as unknown; the board has two of each, so they need a person):
    "nik": "Nick Whitehead",
    "anu": "Anushree Natesh",
    "madhu": "Madhuchhanda Dash",
    "ronnae": "Ron Nae Lavender",
    "ronnaee": "Ron Nae Lavender",     # same rep, spelled both ways in one week
    "sky": "Skyler Castro",
    "carlos": "Justin Carlos Avila",   # posts under his middle name
    # The board has two Alexes and two Michaels, and Megan didn't know these
    # (2026-12-14), so they come from the week's posts: whose Slack account
    # posted each time the line went up.
    "alex": "Alexis Palma",            # 4 of 5 rises posted by alex.palma424
    "michael": "Michael Carroll Clark",  # posted his own "Michael" sale
    # "Mike" is never Carroll Clark: twice he and "Michael" were separate lines
    # in one post. The board's only other Michael; sells with Nik (same team).
    "mike": "Michael Lowing",
    # Jordy's line first appeared in a post from Jordan Ruiz's own account
    # (12/14 4:11 PM); the board's only Jordan.
    "jordy": "Jordan Ruiz",
    # Two Brandons on the board since 12/24: the initial tells them apart.
    "brandon a": "Brandon Allen",
    "brandon c": "Brandon Childs",
}

# A first name two reps share, told apart by who is on the line with them:
# (posted name, the other name on the line) -> the board's full name. Alone,
# the name stays as posted -- it could be either.
NICKNAMES_WITH = {
    # Brandon Childs posted the 'Gage/Brandon' lines himself (12/22, 12/23);
    # Lucy showed them as Brandon Allen, who was off both days (Eve 2026-12-24).
    ("brandon", "gage"): "Brandon Childs",
}

PRODUCTS = ("Int", "TV", "NL")
EMOJI = {
    "wireless": "Int",
    "signal_strength": "Int",          # the same 📶 under its other name
    "iphone": "NL",
    "calling": "NL",
    "mobile_phone": "NL",
    "tv": "TV",
}
_UNICODE = {"\U0001F4F6": "Int", "\U0001F4F1": "NL", "\U0001F4F2": "NL",
            "\U0001F4FA": "TV"}

_CODE = re.compile(r":([a-z0-9_+\-']+):")
# "7/32", "*28/54*", "*ATT: 28/54*", "2/39 (edited)", "1/30 (not sure ...)"
_TALLY = re.compile(r"^[\s*_~]*(?:[a-z&]+\s*:\s*)?\d+\s*/\s*(?:\d+|\?+)[\s*_~]*(?:\(.*\))?\s*$",
                    re.I)

STATE_PATH = (Path.home() / ".config" / "recruiting-report"
              / "spectrum_slack_seen.json")


# --- reading one post ---------------------------------------------------------
def _words(line: str) -> str:
    """The line's words only: emoji codes, markdown and punctuation gone."""
    s = _CODE.sub(" ", line or "")
    s = re.sub(r"[^A-Za-z ]+", " ", s)
    return " ".join(s.split()).lower()


def is_header(line: str) -> bool:
    """'Spectrum', 'SPECTRUM', 'Spectrum Cats', '*Spectrum CATS*:monkey:' --
    the word Spectrum and at most two more words. 'SPECTRUM 25 GOAL CRUSHED'
    and 'Sold 2 Gigs (spectrum)' are cheers, not a section."""
    w = _words(line).split()
    return bool(w) and w[0] == "spectrum" and len(w) <= 2


def is_other_header(line: str) -> bool:
    """The AT&T section's header -- ':wireless:FIBER:wireless:',
    ':money_with_wings::bat:FIBER:bat:...', 'FIBER/COAXE', 'ATT'. It can carry
    a :wireless: of its own, which must not read as somebody's sale."""
    w = _words(line).split()
    return bool(w) and len(w) <= 3 and any(x in ("fiber", "att") for x in w) \
        or _words(line) in ("at t",)


def units(line: str) -> Dict[str, int]:
    """{'Int': n, 'TV': n, 'NL': n} for the product marks on one line."""
    out = {k: 0 for k in PRODUCTS}
    for code in _CODE.findall(line or ""):
        p = EMOJI.get(code.lower())
        if p:
            out[p] += 1
    for ch, p in _UNICODE.items():
        out[p] += (line or "").count(ch)
    return out


def names_on(line: str) -> List[str]:
    """'Chloe/ Ronnaee :wireless:' -> ['Chloe', 'Ronnaee']; 'Ian/caden-' ->
    ['Ian', 'Caden']. Whatever comes before the first emoji, split on '/'."""
    head = re.split(r":[a-z0-9_+\-']+:|[\U0001F300-\U0001FAFF]", line or "",
                    maxsplit=1)[0]
    head = re.sub(r"\(.*?\)", " ", head)
    out = []
    for part in head.split("/"):
        nm = " ".join(re.sub(r"[^A-Za-z' ]+", " ", part).split()).strip(" '")
        if nm:
            out.append(nm[:1].upper() + nm[1:])
    return out


def parse_post(text: str) -> Optional[List[Dict]]:
    """The Spectrum lines of one post, or None when it has no Spectrum section.

    [{'names': ['Tori'], 'Int': 1, 'TV': 0, 'NL': 2}, ...] in posted order.
    The section runs from its header to the room's 'N/M' line, the next
    section's header (FIBER / ATT), or the end of the post. A line with no
    product mark is skipped (a shout-out, a sticker), never a zero row."""
    lines = (text or "").replace("\r", "").split("\n")
    start = next((i for i, l in enumerate(lines) if is_header(l)), None)
    if start is None:
        return None
    rows: List[Dict] = []
    for line in lines[start + 1:]:
        if _TALLY.match(line) or is_header(line) or is_other_header(line):
            break
        u = units(line)
        if not any(u.values()):
            continue
        nm = names_on(line)
        if not nm:
            continue
        rows.append(dict(names=nm, **u))
    return rows


def total(rows: Sequence[Dict]) -> int:
    return sum(int(r.get(k, 0)) for r in rows or () for k in PRODUCTS)


def _names_key(names) -> frozenset:
    return frozenset(n.lower() for n in names or ())


def day_rows(messages: Sequence[Dict]) -> Tuple[List[Dict], Optional[str]]:
    """(rows, ts of the newest Spectrum post) for one day's channel history.

    EVERY LINE SEEN TODAY, AT ITS HIGHEST COUNT -- not just the newest post.
    Two people selling in the same minute each re-post the copy they had, and
    one of them drops the other's line. Read 12/7-12/14: Fri 12/11 7:23 PM
    lost Jacob/Mo and Tori/Khalil for an hour; Thu 12/10 8:29 PM lost
    Milagros for good. A line's count only ever grows, so its highest is its
    count.

    A RENAMED LINE IS ONE SALE: 'Amarea/Troy' re-posted as 'Amarea' (Fri
    12/11) is folded into the later spelling when one name list holds the
    other and the two never sat in the same post. Two lines that DID share a
    post ('Khalil/Jordan' and 'Tori/Khalil') are two sales, always."""
    posts = []
    for m in sorted(messages or (), key=lambda m: float(m.get("ts") or 0)):
        if m.get("user") == LUCY or m.get("bot_id"):
            continue
        if m.get("subtype") not in (None, "thread_broadcast"):
            continue
        rows = parse_post(m.get("text") or "")
        if rows is not None:
            posts.append((m.get("ts"), rows))
    if not posts:
        return [], None

    best: Dict[frozenset, Dict] = {}      # line -> latest spelling, highest counts
    last: Dict[frozenset, int] = {}       # line -> index of the last post holding it
    together: Dict[frozenset, set] = {}   # line -> lines it shared a post with
    for i, (_ts, rows) in enumerate(posts):
        keys = [_names_key(r["names"]) for r in rows]
        for k, r in zip(keys, rows):
            old = best.get(k)
            best[k] = dict(names=list(r["names"]),
                           **{p: max(int(r.get(p, 0)), int((old or {}).get(p, 0)))
                              for p in PRODUCTS})
            last[k] = i
            together.setdefault(k, set()).update(keys)

    kept: List[frozenset] = []
    for k in sorted(best, key=lambda k: -last[k]):          # newest lines first
        into = next((j for j in kept if (k < j or j < k)
                     and j not in together.get(k, ())), None)
        if into is None:
            kept.append(k)
            continue
        for p in PRODUCTS:                                    # a rename: same sale
            best[into][p] = max(best[into][p], best[k][p])
    order = {k: n for n, k in enumerate(best)}                # first-posted order
    return [best[k] for k in sorted(kept, key=order.get)], posts[-1][0]


# --- who they are -------------------------------------------------------------
def board_name(posted: str, teams=None, line: Sequence[str] = ()) -> str:
    """The board's name for a posted name, '' if the board can't place it:
    a NICKNAMES_WITH / NICKNAMES entry first, then a first name only one rep on
    the board has. `line` = every name on the same line."""
    if teams is None:
        return ""
    me = str(posted or "").strip().lower()
    nick = next((NICKNAMES_WITH[(me, o)] for o in
                 (str(n or "").strip().lower() for n in line)
                 if (me, o) in NICKNAMES_WITH), None) or NICKNAMES.get(me)
    if nick:
        full = teams.first_name_match(nick)
        if full:
            return full
    return teams.first_name_match(posted)


def resolve(rows: Sequence[Dict], teams=None) -> List[Dict]:
    """Each row with the board's full names and the team it counts for.

    A posted first name becomes the board name when exactly one rep on the
    board has that first name ('Tori' -> 'Tori Whetsel'); otherwise it is
    shown as posted. A shared line counts for the first name the board can
    place on a team. [{'name': shown, 'team': team or '', 'Int', 'TV', 'NL'}]"""
    from automations.shared import name_case
    out = []
    for r in rows or ():
        shown, team = [], ""
        for nm in r.get("names") or []:
            full = board_name(nm, teams, r.get("names") or [])
            shown.append(name_case.titlecase_name(full) if full else nm)
            if not team and teams is not None and full:
                team = teams.team_for(full) or ""
        out.append(dict(name=" / ".join(shown), team=team, key=_key(r),
                        **{k: int(r.get(k, 0)) for k in PRODUCTS}))
    return out


# --- the headcount block --------------------------------------------------------
def _person(name: str) -> str:
    """'TORI WHETSEL', 'Tori Whetsel (Wk 2)', 'tori whetsel' -> 'tori whetsel';
    "Ron'Nae Lavender (Wk 3)" and 'ron nae lavender' -> 'ron lavender'. The
    team book's own flattening, so a sheet label, a SaraPlus name and a
    board_name() key all land on the same person."""
    from automations.weekly_knock_dispositions.teams import _plain
    parts = _plain(name).split()
    return "%s %s" % (parts[0], parts[-1]) if len(parts) > 1 else "".join(parts)


def sold_on_sheet(grid, day: dt.date) -> List[str]:
    """Col-C labels of the reps whose row ALREADY shows an app today (Int, DTV
    or a line). Once spectrum_fill has written a Spectrum seller onto the
    sheet, the sheet's own headcount counts them -- adding them again here
    would count them twice."""
    from automations.rep_sales_fill import board as B
    cols = B.day_blocks(grid).get(day.strftime("%A")) or {}
    out = []
    for r in range(B.SUB_ROW + 1, B.last_rep_row(grid) + 1):
        label = B.cell(grid, r, B.NAME_COL).strip()
        if not label:
            continue
        for m in ("Int", "DTV", "NL"):
            v = B.cell(grid, r, cols[m]).strip() if m in cols else ""
            if v.isdigit() and int(v) > 0:
                out.append(label)
                break
    return out


def sellers(rows: Sequence[Dict], teams=None) -> List[str]:
    """The people the day's Spectrum lines put on the board, one per line.

    A SHARED LINE IS ONE PERSON, not every name on it: 'Gage/Anu/MJ' is a
    sale, and counting three reps for it would say three people sold. The
    person is the first name the board can place ('Mo/Tori' -> Tori
    Whetsel), else the first name as posted. Same pick as the team credit."""
    out = []
    for r in rows or ():
        if not any(int(r.get(k, 0)) for k in PRODUCTS):
            continue
        names = list(r.get("names") or [])
        full = next((f for f in (board_name(n, teams, names) for n in names) if f), "")
        who = _person(full or (names[0] if names else ""))
        if who and who not in out:
            out.append(who)
    return out


def _fmt_pct(board: int, field: int, like: str) -> str:
    """board/field as a percent, with as many decimals as the sheet's cell."""
    if not field:
        return like
    dec = len(like.split(".", 1)[1].rstrip("%")) if "." in like else 0
    return "%.*f%%" % (dec, 100.0 * board / field)


def headcount(stats, rows, teams=None, att_on_board: Sequence[str] = (),
              on_sheet: Sequence[str] = ()):
    """The sales board's headcount block with Spectrum-only sellers counted
    as on the board (Megan 2026-12-14: "count spectrum-only reps as on the
    board too").

    The block is the SHEET's formulas, and the sheet gets Spectrum only when
    spectrum_fill writes it on the next 5-minute sweep (before 12/14: only
    when Raf typed it in, after the fact) -- until then a rep who sold only
    Spectrum reads as a zero there. Each such rep moves from "rolled a
    Zero" to "got on the Board", and the % follows. A rep with an AT&T app
    today (`att_on_board`: Int, DTV or a line -- an upgrade alone is not on
    the board, Raf's rule) is already counted and is not counted twice.
    Neither is a rep the sheet already shows selling today (`on_sheet`,
    sold_on_sheet): since 12/14 spectrum_fill writes Spectrum onto the sheet
    every sweep, so between sweeps only the newest sellers still need adding.

    "Total Reps in the Field" stays the board's roll call -- except on a day
    nobody took one (fill.no_roll_call_stats: field = who sold, no Zero or %
    line), where the Spectrum sellers join the field too. The per-rep
    averages are left as the board reads them. rows None or no stats ->
    stats unchanged."""
    if rows is None or not stats:
        return stats
    att = {_person(n) for n in list(att_on_board or ()) + list(on_sheet or ())}
    n = len([p for p in sellers(rows, teams) if p not in att])
    if not n:
        return stats

    def find(prefix):
        return next((i for i, (l, _v) in enumerate(stats)
                     if l.lower().startswith(prefix)), None)

    def num(i):
        try:
            return int(float(str(stats[i][1]).replace(",", "").strip()))
        except (TypeError, ValueError):
            return None

    out = list(stats)
    i_field, i_board = find("total reps in the field"), find("reps that got on the board")
    i_zero, i_pct = find("reps that rolled a zero"), find("% of reps")
    board = num(i_board) if i_board is not None else None
    if board is None:
        return stats
    board += n
    out[i_board] = (stats[i_board][0], str(board))
    field = num(i_field) if i_field is not None else None
    if i_zero is None and field is not None:          # no roll call today
        field += n
        out[i_field] = (stats[i_field][0], str(field))
    elif field is not None and board > field:         # sold, not marked in the field
        field = board
        out[i_field] = (stats[i_field][0], str(field))
    zero = num(i_zero) if i_zero is not None else None
    if zero is not None:
        out[i_zero] = (stats[i_zero][0], str(max(zero - n, 0)))
    if i_pct is not None and field:
        out[i_pct] = (stats[i_pct][0], _fmt_pct(board, field, str(stats[i_pct][1])))
    return out


# --- today's posts --------------------------------------------------------------
# A SELLING DAY RUNS 4 AM TO 4 AM, NOT MIDNIGHT TO MIDNIGHT. The room's last
# tally of the night is often posted after 12: on Sat 2027-01-02 Friday's final
# post (29 Spectrum) went up at 12:56 AM, was read as Saturday's, and the noon
# owners text showed Raf at 30 with 1 AT&T sale on the day (Raf: "That's for
# sure wrong"). Nobody is on a door between midnight and 4, so a post in those
# hours closes the day before -- and never opens the new one.
DAY_STARTS_HOUR = 4


def _day_start(day: dt.date) -> float:
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(TZ)
    except Exception:  # noqa: BLE001 -- no tz database: the machine's own clock
        tz = None
    start = dt.datetime.combine(day, dt.time(DAY_STARTS_HOUR, 0), tzinfo=tz)
    return start.timestamp()


def fetch(day: dt.date, client=None) -> List[Dict]:
    """The selling day's top-level posts in #alphalete-sales: 4 AM Central on
    `day` to 4 AM the next morning (DAY_STARTS_HOUR)."""
    if client is None:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
    oldest = _day_start(day)
    latest = _day_start(day + dt.timedelta(days=1))
    out, cursor = [], None
    for _ in range(20):                     # 4,000 posts: far past any real day
        kw = dict(channel=CHANNEL_ID, oldest="%.6f" % oldest,
                  latest="%.6f" % latest, limit=200)
        if cursor:
            kw["cursor"] = cursor
        resp = client.conversations_history(**kw)
        out += list(resp.get("messages") or [])
        cursor = ((resp.get("response_metadata") or {}).get("next_cursor") or "")
        if not cursor:
            break
    return out


def read_today(day: dt.date, client=None, log=print) -> Optional[List[Dict]]:
    """The day's Spectrum rows off the reps' posts, or None if Slack can't be
    read. [] = read fine, nobody has posted a Spectrum sale yet."""
    try:
        rows, ts = day_rows(fetch(day, client))
    except Exception as e:  # noqa: BLE001 -- the block, never the scoreboard
        log("spectrum (Slack) skipped: %s: %s" % (type(e).__name__, str(e)[:160]))
        return None
    log("spectrum (Slack): %d unit(s) on %d line(s)%s" % (
        total(rows), len(rows),
        " from %s post %s" % (CHANNEL_NAME, ts) if ts else " -- no Spectrum post yet"))
    return rows


# --- what moved since the last read -------------------------------------------
def _key(row: Dict) -> str:
    return "/".join(sorted(n.lower() for n in row.get("names") or []))


def moved(day: dt.date, rows: Optional[Sequence[Dict]], *, save: bool,
          path: Optional[Path] = None) -> List[str]:
    """Lines (spectrum_slack._key) whose count went UP since the last read today.

    The first read of a day records and reports nothing, like every other
    first read on this board -- a mid-day start must not flame the whole
    day's sellers. A count that drops is a correction, never news."""
    if rows is None:
        return []
    path = path or STATE_PATH
    try:
        seen = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    was = seen.get(day.isoformat())
    now = {_key(r): sum(int(r.get(k, 0)) for k in PRODUCTS) for r in rows}
    out = []
    if was is not None:
        out = [_key(r) for r in rows
               if now[_key(r)] > int(was.get(_key(r), 0) or 0)]
    if save:
        keep = {day.isoformat(): now}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(keep, indent=1, sort_keys=True))
        except OSError:
            pass
    return out


# --- Lucy cheers a Spectrum sale -----------------------------------------------
# LIKE AN AT&T SALE (Megan 2026-12-14: "have Lucy talk in the Slack for the
# Spectrum sales like she does AT&T ... we would read the Slack post by the
# rep. So it would be after it. That way we can still hype them up"). AT&T's
# cheer fires off SaraPlus; Spectrum has no live feed, so the cheer fires off
# the rep's own tally post -- a minute or two after it, in the same room
# (#alphalete-sales is where both the reps post and Lucy talks for Raf).
#
# THE SAME VOICE, NOT A SECOND ONE: the lines come out of shared/sale_hype
# under the same room key the AT&T cheers use, so a sentence the room heard
# for an AT&T sale is not repeated for a Spectrum one, and the first-sale and
# back-to-back lines work the same way. The :wireless: in front is the room's
# own Spectrum mark, so it reads as a Spectrum sale.
#
# OFF (Megan 2026-12-17, for Raf, who asked in #alphalete-sales: "Can we
# have LUCY stop posting spectrum hypes since she can technically only post
# it after the rep post?"). A cheer that lands after the rep's own post
# reads as an echo, not hype. The scoreboard still counts Spectrum off the
# posts; only the cheers are off. Turning them back on is Raf's call.
HYPE = False
HYPE_MARK = ":wireless: "
# MORE LINES THAN THIS GROWING IN ONE READ IS A BACKLOG, NOT NEWS. Two reps
# selling in the same minute is two lines; a pile means the read was dark for
# a while (Slack down, Lucy restarting), and a stack of cheers for sales made
# an hour ago is the flood AT&T's catch-up rule exists to stop.
HYPE_BACKLOG = 4
HYPE_STATE_PATH = (Path.home() / ".config" / "recruiting-report"
                   / "spectrum_hype_seen.json")


def _counts(row: Dict) -> Dict[str, int]:
    return {p: int(row.get(p, 0) or 0) for p in PRODUCTS}


def _was_for(key: str, names: Sequence[str], was: Dict, now_keys) -> Dict:
    """What this line stood at last read. A RENAMED line ('Amarea/Troy' re-
    posted as 'Amarea', which day_rows folds into the new spelling) is the
    same sale under a new key -- compared against the old spelling, it is not
    a new sale to cheer."""
    if key in was:
        return was[key] or {}
    mine = {n.lower() for n in names or ()}
    for old, counts in was.items():
        if old in now_keys:
            continue
        theirs = set(old.split("/"))
        if theirs and (theirs <= mine or mine <= theirs):
            return counts or {}
    return {}


def hype_moves(day: dt.date, rows: Optional[Sequence[Dict]], *, save: bool,
               path: Optional[Path] = None) -> Tuple[List[Tuple[Dict, Dict]], int]:
    """([(row, what it just added)], the day's Spectrum total at the last read).

    Product by product, so the cheer knows a line grew even when only its
    phone count did. The first read of a day records and cheers nothing, like
    moved(): a mid-day start must not cheer the whole day again. A count that
    drops is a correction, never news. Its own state file, so the scoreboard's
    moved() and this never consume each other's change."""
    if rows is None:
        return [], 0
    path = path or HYPE_STATE_PATH
    try:
        seen = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    was = seen.get(day.isoformat())
    now = {_key(r): _counts(r) for r in rows}
    out: List[Tuple[Dict, Dict]] = []
    before = 0
    if was is not None:
        before = sum(int(v or 0) for c in was.values() for v in (c or {}).values())
        for r in rows:
            k = _key(r)
            old = _was_for(k, r.get("names"), was, now)
            up = {p: max(now[k][p] - int(old.get(p, 0) or 0), 0) for p in PRODUCTS}
            if any(up.values()):
                out.append((r, up))
    if save:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({day.isoformat(): now}, indent=1,
                                       sort_keys=True))
        except OSError:
            pass
    return out, before


def _display(row: Dict) -> str:
    """The name as the room wrote it: 'Mo', 'Tori', a shared line 'Aric/Erron'."""
    return "/".join(n.strip() for n in row.get("names") or () if n.strip())


def hype_lines(day: dt.date, rows: Optional[Sequence[Dict]], *, room: str,
               save: bool, att_sold_today: int = 0,
               now: Optional[dt.datetime] = None, log=print,
               path: Optional[Path] = None) -> List[str]:
    """Lucy's cheer for each Spectrum line that grew since her last read.

    `att_sold_today`: AT&T units the office already has today. Nothing on
    either side before this read makes the first line the office's
    first-sale line. Never raises into the poster: a failure is logged and
    the read's AT&T news goes out as usual."""
    if not HYPE:
        return []
    try:
        moves, before = hype_moves(day, rows, save=save, path=path)
        if not moves:
            return []
        if len(moves) > HYPE_BACKLOG:
            log("spectrum cheer skipped: %d lines grew in one read -- a backlog, "
                "not news (%s)" % (len(moves), ", ".join(_display(r) for r, _ in moves)))
            return []
        from automations.shared import sale_hype as H
        reps = [_display(r) for r, _up in moves]
        # The board's metric names, so the AT&T tiers and gif bar read it:
        # a Spectrum TV is the board's DTV column.
        sales = {_display(r): {"Int": int(r.get("Int", 0) or 0),
                               "DTV": int(r.get("TV", 0) or 0),
                               "NL": int(r.get("NL", 0) or 0)}
                 for r, _up in moves}
        lines = H.hype_batch(reps, sales, day, "att", room=room,
                             office_first=(before == 0 and not att_sold_today),
                             now=now or dt.datetime.now())
        return [HYPE_MARK + l for l in lines]
    except Exception as e:  # noqa: BLE001 -- a cheer, never the poster
        log("spectrum cheer skipped: %s: %s" % (type(e).__name__, str(e)[:160]))
        return []
