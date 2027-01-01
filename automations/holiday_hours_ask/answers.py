"""Reading an owner's answer to the Holiday Hours Check: words -> hours.

parse() is pure: text in, what it says out. It NEVER guesses. Anything it
cannot read exactly comes back "unclear" and a person sets it (Megan
2026-12-31: Lucy sets the hours when the answer is clear and hands it to
Megan and Eve when it is not).

    parse("12 to 8", days)                 -> every day 12:00-20:00
    parse("off both days", days)           -> every day off
    parse("Eve 10-4, closed Christmas")    -> one each
    parse("no change")                     -> usual hours
    parse("starting at 11")                -> start only; the usual end stays
    parse("maybe a half day?")             -> unclear
    parse("logged back in, thanks")        -> None (not an answer at all)
"""
import datetime as dt
import re
from typing import Dict, List, Optional, Tuple

Day = Tuple[dt.date, str]

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december")

# What people call each day. Longest first, so "christmas eve" is taken before
# "christmas" and "day after thanksgiving" before "thanksgiving".
_NAMES = {
    "Memorial Day": ("memorial day",),
    "the 4th of July": ("4th of july", "fourth of july", "july 4th", "july 4",
                        "independence day", "the 4th", "the fourth"),
    "Labor Day": ("labor day",),
    "Thanksgiving": ("thanksgiving day", "thanksgiving", "turkey day"),
    "the day after Thanksgiving": ("day after thanksgiving", "the day after", "day after",
                                   "black friday"),
    "Christmas Eve": ("christmas eve", "xmas eve", "the eve", "eve"),
    "Christmas Day": ("christmas day", "xmas day", "christmas", "xmas"),
    "New Year's Eve": ("new year's eve", "new years eve", "nye", "the eve", "eve"),
    "New Year's Day": ("new year's day", "new years day", "new year's", "new years", "nyd"),
}
_ALL_DAYS = ("both days", "both of them", "both", "each day", "either day", "all days",
             "the whole time", "all of it")

_T = r"(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?|a|p)?(?![a-z0-9])"
_RANGE = re.compile(_T + r"\s*(?:-|to|til|till|until|through|thru)\s*" + _T)
_START = re.compile(r"(?:start(?:ing|s)?|begin(?:ning|s)?|open(?:ing|s)?|(?:go|head)(?:ing)? out|"
                    r"kick(?:ing)? off|out)\s*(?:early|late|the day)?\s*(?:at|by|around|@)?\s*" + _T)
_END = re.compile(r"(?:done|end(?:ing|s)?|finish(?:ing|ed)?|wrap(?:ping)?(?: it)?(?: up)?|"
                  r"stop(?:ping)?|off|back|clos(?:e|ing)|leav(?:e|ing)|cut(?:ting)?(?: it)? off)"
                  r"\s*(?:early|late|the day)?\s*(?:at|by|around|@)\s*" + _T)
_OFF = re.compile(r"\b(?:off|closed|close|not working|no work|day off|not (?:going )?out|"
                  r"staying home|no field)\b")
_SAME = re.compile(r"\b(?:no changes?|not changing|nothing(?:'s| is)? chang\w+|same(?: hours| schedule| time| as usual)?|"
                   r"normal(?: hours| schedule| day)?|regular(?: hours| schedule)?|usual(?: hours)?|"
                   r"business as usual|as usual)\b|^\s*(?:no|nope|nah)\b[\s.!]*$")
_ABOUT_HOURS = re.compile(r"\b(?:hours?|early|earlier|late|later|half day|half-day|short day|"
                          r"start\w*|clos\w*|open\w*|schedule|shift)\b|\d")


def _aliases(days: List[Day]) -> List[Tuple[str, dt.date]]:
    out: List[Tuple[str, dt.date]] = []
    for d, name in days:
        words = list(_NAMES.get(name, (name.lower(),)))
        words += [_WEEKDAYS[d.weekday()], _WEEKDAYS[d.weekday()][:3] + "s", _WEEKDAYS[d.weekday()][:3]]
        mon = _MONTHS[d.month - 1]
        words += ["%s %d" % (mon, d.day), "%s %d" % (mon[:3], d.day),
                  "%d/%d" % (d.month, d.day), "the %d%s" % (d.day, _th(d.day)),
                  "%d%s" % (d.day, _th(d.day))]
        out += [(w, d) for w in words]
    # a word two days share ("eve" never does within one ask, "friday" could) names neither
    seen: Dict[str, set] = {}
    for w, d in out:
        seen.setdefault(w, set()).add(d)
    out = [(w, d) for w, d in out if len(seen[w]) == 1]
    return sorted(set(out), key=lambda x: -len(x[0]))


def _th(n: int) -> str:
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def _clock(h: int, m: int, ap: Optional[str], role: str) -> Optional[Tuple[int, int]]:
    """An hour somebody typed -> 24h. A bare number is read the only way a
    field day allows: it starts 7-11 in the morning or 12-5 after noon, and it
    ends after noon."""
    if m > 59 or h > 23:
        return None
    ap = (ap or "").replace(".", "")[:1]
    if h >= 13 or h == 0:
        return (h, m) if not ap else None
    if ap == "a":
        return (0 if h == 12 else h, m)
    if ap == "p":
        return (12 if h == 12 else h + 12, m)
    if role == "start":
        return (h, m) if 7 <= h <= 12 else ((h + 12, m) if h <= 5 else None)
    return (12, m) if h == 12 else (h + 12, m)


def _fmt(t: Tuple[int, int]) -> str:
    return "%02d:%02d" % t


def _ok_window(s: Tuple[int, int], e: Tuple[int, int]) -> bool:
    return (6, 0) <= s <= (18, 0) and e <= (22, 30) and (e[0] * 60 + e[1]) - (s[0] * 60 + s[1]) >= 60


def _value(clause: str) -> Tuple[Optional[dict], bool]:
    """What one clause says, and whether it is readable. ({..}, True) = a
    value; (None, True) = says nothing; (None, False) = says something about
    hours that cannot be read exactly."""
    ranges = list(_RANGE.finditer(clause))
    rest = _RANGE.sub(" ", clause)
    starts, ends = list(_START.finditer(rest)), list(_END.finditer(rest))
    rest = _END.sub(" ", _START.sub(" ", rest))
    off, same = bool(_OFF.search(rest)), bool(_SAME.search(rest))
    stray_number = bool(re.search(r"\d", rest))
    if len(ranges) > 1 or len(starts) > 1 or len(ends) > 1 or stray_number:
        return None, False
    got: dict = {}
    if ranges:
        g = ranges[0].groups()
        s = _clock(int(g[0]), int(g[1] or 0), g[2], "start")
        e = _clock(int(g[3]), int(g[4] or 0), g[5], "end")
        if not s or not e or not _ok_window(s, e):
            return None, False
        got["start"], got["end"] = _fmt(s), _fmt(e)
    if starts:
        g = starts[0].groups()
        s = _clock(int(g[0]), int(g[1] or 0), g[2], "start")
        if not s or "start" in got:
            return None, False
        got["start"] = _fmt(s)
    if ends:
        g = ends[0].groups()
        e = _clock(int(g[0]), int(g[1] or 0), g[2], "end")
        if not e or "end" in got:
            return None, False
        got["end"] = _fmt(e)
    if got:
        return (got, True) if not (off or same) else (None, False)
    if off and same:
        return None, False
    if off:
        return {"off": True}, True
    if same:
        return {"usual": True}, True
    return None, not _ABOUT_HOURS.search(rest)


def parse(text: str, days: List[Day]) -> Optional[dict]:
    """None = not an answer. {"unclear": True} = an answer nobody should guess
    at. Otherwise {date: {"off": True} | {"usual": True} | {"start": "HH:MM",
    "end": "HH:MM"} (either or both)}."""
    t = (text or "").lower()
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u2013", "-"), ("\u2014", "-"),
                 ("noon", "12pm"), ("midday", "12pm")):
        t = t.replace(a, b)
    t = re.sub(r"<@[a-z0-9]+>|<[^>]*>|(?<![0-9]):[a-z+\-][a-z0-9_+\-]*:", " ", t)
    marks: List[Tuple[int, object]] = []

    def take(word, what):
        nonlocal t
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9/])")
        for m in list(pat.finditer(t)):
            marks.append((m.start(), what))
            t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]

    for w in _ALL_DAYS:
        take(w, "all")
    for w, d in _aliases(days):
        take(w, d)
    every = [d for d, _n in days]
    out: Dict[dt.date, dict] = {}
    pending: List[dt.date] = []
    said_anything = unclear = False
    pos = 0
    for clause in re.split(r"[.;!?\n,]|\band\b|\bbut\b|\bthen\b", t):
        span = (pos, pos + len(clause)); pos += len(clause) + 1
        named: List[dt.date] = []
        for at, what in marks:
            if span[0] <= at < span[1] + 4:      # +4: the splitter itself ("and")
                named += every if what == "all" else [what]
        value, readable = _value(clause)
        if not readable:
            unclear = True
            continue
        if value is None:
            if named:
                pending = pending + [d for d in named if d not in pending]
            continue
        said_anything = True
        for d in (pending + [x for x in named if x not in pending]) or every:
            have = out.setdefault(d, {})
            clash = (set(have) & set(value)) or (("off" in have or "usual" in have) and value) \
                if have else False
            if have and (clash or "off" in value or "usual" in value):
                if have != value:
                    unclear = True
            have.update(value)
        pending = []
    marks_in_text = bool(marks)
    if unclear or (pending and said_anything):
        return {"unclear": True}
    if not said_anything:
        return {"unclear": True} if marks_in_text and _ABOUT_HOURS.search(t) else None
    for v in out.values():
        if "start" in v and "end" in v:
            s, e = [tuple(int(x) for x in v[k].split(":")) for k in ("start", "end")]
            if not _ok_window(s, e):
                return {"unclear": True}
    return out


def settle(parsed: Dict[dt.date, dict], offices: list, usual) -> Optional[List[Tuple[str, str, str, str]]]:
    """Parsed answer -> rows (office key, day, start, end) for the hours tab.
    "off" -> ("off", ""); usual -> ("", ""). A start with no end borrows that
    office's usual end (and the other way round); with no usual hours for that
    day there is nothing to borrow, so the answer is not settled: None."""
    rows = []
    for d in sorted(parsed):
        v = parsed[d]
        for o in offices:
            if "off" in v:
                rows.append((o.key, d.isoformat(), "off", ""))
            elif "usual" in v:
                rows.append((o.key, d.isoformat(), "", ""))
            else:
                have = usual(o, d)
                s, e = v.get("start") or (have and have[0]), v.get("end") or (have and have[1])
                if not s or not e:
                    return None
                a, b = [tuple(int(x) for x in t.split(":")) for t in (s, e)]
                if not _ok_window(a, b):
                    return None
                rows.append((o.key, d.isoformat(), s, e))
    return rows
