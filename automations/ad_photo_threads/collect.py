"""Build one day's photos-per-ad, READ-ONLY (sheet + Slack; nothing is written).

Spine = the sheet: every candidate row for the day gives name + ad title.
Slack gives the picture: the reply in the day's 1st-rounds thread that names
the candidate carries their Zoom screenshot(s).

Pairing a picture with a person, per reply:
  * 1 candidate named                 -> every image in the reply is theirs
  * N candidates and exactly N images -> paired in the order they're written
    (interviewers list the people and paste the shots in the same order)
  * fewer/more images than people     -> it's the slot's GROUP call (each reply
    is one time slot, 2-3 candidates on one Zoom): every image goes to every
    candidate named, flagged `shared` so the post can say "group call"
  * images but no sheet candidate named -> "check by hand"
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from automations.ad_photo_threads import config
from automations.ad_photo_threads.titles import TitleBook, norm

CENTRAL = ZoneInfo("America/Chicago")


def central_today() -> dt.date:
    return dt.datetime.now(CENTRAL).date()


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = s.replace("&amp;", "&").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9& ]+", " ", s)).strip()


def _parse_date(s: str) -> Optional[dt.date]:
    try:
        return dt.datetime.strptime((s or "").strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


@dataclass
class Candidate:
    name: str
    title_raw: str
    interviewer: str
    qualify: str
    stars: str
    source: str
    ad: Optional[str] = None          # TitleBook key; None = couldn't tell
    # Eve 11/4: this person's OTHER sheet row already has an ad (Jodens Hyacinthe
    # 10/27 + "Jodens Hyacinthie" 10/28): "date|ad" of that row. Not an orphan.
    already: str = ""
    images: List[dict] = field(default_factory=list)
    shared: bool = False              # images are the slot's group call
    reply_ts: Optional[str] = None
    # config.SLOT_REPLIES: the reply this person was read from. First names
    # only (two "Victoria"s a day), so they pair with that reply alone.
    slot_ts: Optional[str] = None
    # config.SLOTS_FROM_APPSTREAM: a full name off AppStream's calendar for the
    # reply's time slot -- so the Call List / AppStream ad lookups apply, and
    # the verdict is unknown (no ✅/❌ written), not a ❌.
    from_appstream: bool = False
    # config.UNRATED_OK: read off a reply with no check/X -- also unknown, not an X.
    unrated: bool = False
    # How Slack spelled them when it differs from the sheet (first-name match)
    # — the Zoom tile may carry that spelling, so the cropper looks for both.
    alt_names: List[str] = field(default_factory=list)
    # What the interviewer wrote about them in the 1st-rounds reply (Raf
    # 2026-09-22: "include the written description per candidate that the
    # interviewer writes"), with the name / stars / ✅ / ad title taken off.
    notes: List[str] = field(default_factory=list)
    unlisted: bool = False    # only in the thread, no sheet row (add_unlisted)


@dataclass
class DayReport:
    day: dt.date
    book: TitleBook
    candidates: List[Candidate] = field(default_factory=list)
    unpaired: List[dict] = field(default_factory=list)   # {source, names, images, ts}
    missing_threads: List[str] = field(default_factory=list)
    missing_tabs: List[str] = field(default_factory=list)

    def by_ad(self) -> Dict[Optional[str], List[Candidate]]:
        out: Dict[Optional[str], List[Candidate]] = {}
        for c in self.candidates:
            out.setdefault(c.ad, []).append(c)
        return out


# ---- sheet -------------------------------------------------------------------
def _read_tab(sh, tab: str, used: Optional[set] = None) -> List[Dict[str, str]]:
    """The office's ARS tab, one dict per row -- from 11/30 on the rows come
    from Camila's ARS web instead (12/8 the team stopped typing the tabs),
    laid under this tab's header. `used` keeps a web office from landing in
    two funnel tabs of the same office."""
    from automations.recruiting_report.fill import _retry
    rows = _retry(lambda: sh.worksheet(tab).get_all_values())
    head = [h.strip() for h in rows[0]]
    # Match our headers case-insensitively: 11/23 someone typed "full name"
    # (lowercase) into Jairo's blank name header and every nightly post died
    # on "no 'Full Name' header". Same column, same meaning.
    _canon = {c.lower(): c for c in (config.COL_DATE, config.COL_NAME,
                                      config.COL_TITLE, config.COL_INTERVIEWER)}
    head = [_canon.get(h.lower(), h) for h in head]
    # Jairo Ruiz's tab (10/8) has the names in the column after "1st Round
    # Interviewer" -- where every other South Shore tab says "Full Name" --
    # with its header left blank. Read a blank header there as Full Name
    # rather than editing someone else's tab.
    if config.COL_NAME not in head and config.COL_INTERVIEWER in head:
        i = head.index(config.COL_INTERVIEWER) + 1
        if i < len(head) and not head[i]:
            head[i] = config.COL_NAME
    # Colten's tab (12/29): the interviewers' column, the one before "Full
    # Name", is headed "Owner", so every row came out with no interviewer and
    # the look check read 0 of them. Only that column, only that header/blank.
    if config.COL_INTERVIEWER not in head and config.COL_NAME in head:
        i = head.index(config.COL_NAME) - 1
        if i >= 0 and head[i].lower() in ("", "owner"):
            head[i] = config.COL_INTERVIEWER
    from automations.shared import ars_web_rows as W
    rows = W.patch_owner_grid([head] + rows[1:], [tab], used=used)
    need = [config.COL_DATE, config.COL_NAME, config.COL_TITLE]
    for h in need:
        if h not in head:
            raise RuntimeError(f"tab {tab!r} has no {h!r} header — did the template change?")
    idx = {h: head.index(h) for h in head if h}
    out = []
    for r in rows[1:]:
        r = r + [""] * (len(head) - len(r))
        out.append({h: r[i].strip() for h, i in idx.items()})
    return out


# ---- slack -------------------------------------------------------------------
# slack_sdk's 30 s default is too short for a reply carrying a day's
# screenshots: 10/2 five of Khalil's 23 re-posted days died with "The read
# operation timed out" in files_upload_v2, part-posted.
SLACK_TIMEOUT_S = 180


def _client():
    from automations.shared import slack_metrics_post as smp
    cl = smp._client()
    cl.timeout = SLACK_TIMEOUT_S
    wait_when_limited(cl)
    return cl


# Christmas 2026: ~30 offices read in one evening pass, Slack answered
# "ratelimited" and 14 offices stopped before posting anything. A 429 means
# Slack did NOT process the call, so sending it again can't double-post.
RATE_LIMIT_TRIES = 6


def wait_when_limited(cl) -> None:
    """Wait the seconds Slack asks for (Retry-After) and send the call again.
    A new list, not an append: slack_metrics_post hands every client in the
    process the same one, and this patience is only for the ad photos."""
    from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler
    handlers = getattr(cl, "retry_handlers", None)
    if isinstance(handlers, list) and not any(
            isinstance(h, RateLimitErrorRetryHandler) for h in handlers):
        cl.retry_handlers = handlers + [
            RateLimitErrorRetryHandler(max_retry_count=RATE_LIMIT_TRIES)]


def _day_bounds(day: dt.date):
    start = dt.datetime.combine(day, dt.time(0), CENTRAL)
    return start.timestamp(), (start + dt.timedelta(days=1)).timestamp()


def source_channels() -> List[str]:
    """The office's recruiting channel(s). A list when the 1st rounds moved
    channel (Rashad 2026-09-23: from #rashad-reed-office-recruiting-23411 to
    #23411-elevate-specialized-acquisitions-inc-rashad-reed on 9/24), so old
    days are still found where they were posted."""
    ch = config.SOURCE_CHANNEL_ID
    return [ch] if isinstance(ch, str) else list(ch)


# How many days early a thread titled with its own date may go up.
THREAD_EARLY_DAYS = 5

_EOD_TITLE = re.compile(r"^\W*eod\b", re.I)


def find_thread(cl, thread_re, day: dt.date) -> Optional[dict]:
    """The day's parent post, matched on its wording and posted that day (CT),
    in whichever of the office's channels has it. Carries `_channel`."""
    lo, hi = _day_bounds(day)
    prev_lo, _ = _day_bounds(day - dt.timedelta(days=1))
    today, prev = [], []
    for ch in source_channels():
        resp = cl.conversations_history(channel=ch, oldest=str(prev_lo),
                                        latest=str(hi), limit=200)
        for m in resp.get("messages", []):
            if not thread_re.search(m.get("text", "") or ""):
                continue
            (today if float(m["ts"]) >= lo else prev).append(dict(m, _channel=ch))
    # Algemar 12/17: his pattern takes "EOD - 12/17 - ..." too (12/15 that WAS
    # the 1st-rounds thread), and the 4 PM recap won over the morning's
    # "December 17th - 1st Rounds" because only the recap's date is in mm/dd.
    # An EOD title counts only when nothing else that day does.
    today = [m for m in today if not _EOD_TITLE.search(m.get("text") or "")] or today
    # Jennifer 12/16: Carmen opens TOMORROW's thread the night before
    # ("... 1ST ROUNDS - 12/17" posted 12/16 6 PM). So a thread titled with
    # this day counts even if it went up the evening before, and one titled
    # with tomorrow's date is not today's. Any other date (a typo like
    # "11/16" on 12/16) still counts by the day it was posted.
    dated = [m for m in today + prev if _title_day(m, day) == day]
    if dated:
        return _with_twins(min(dated, key=lambda m: float(m["ts"])), today)
    ahead = {day + dt.timedelta(days=n) for n in range(1, THREAD_EARLY_DAYS + 1)}
    hits = [m for m in today if _title_day(m, day) not in ahead]
    if hits:
        return _with_twins(min(hits, key=lambda m: float(m["ts"])), today)
    # Jennifer 12/21 (Monday): its thread went up Friday 12/18 5 PM, so neither
    # that day nor the evening before had it and her 10 people were read as 0.
    # Further back only a title with exactly this day's date counts.
    early_lo, _ = _day_bounds(day - dt.timedelta(days=THREAD_EARLY_DAYS))
    early = []
    for ch in source_channels():
        resp = cl.conversations_history(channel=ch, oldest=str(early_lo),
                                        latest=str(prev_lo), limit=200)
        early += [dict(m, _channel=ch) for m in resp.get("messages", [])
                  if thread_re.search(m.get("text", "") or "") and _title_day(m, day) == day]
    return max(early, key=lambda m: float(m["ts"])) if early else None


def _title_key(msg: dict) -> str:
    """A thread title to compare: no emoji/markup/case, "21ST" = "21TH"."""
    first = ((msg.get("text") or "").strip().splitlines() or [""])[0].lower()
    first = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", re.sub(r":[a-z_]+:", " ", first))
    return re.sub(r"[^a-z0-9]+", "", first)


def _with_twins(parent: dict, today: List[dict]) -> dict:
    """Vincent 12/21: a second interviewer opened her own thread with the same
    title at noon and her 5 people went out as "no photo". `_also` = the day's
    other posts with that very title; day_replies reads them too. Never an EOD
    title: Algemar's recap can carry the morning thread's words (12/15)."""
    key = _title_key(parent)
    if key and not _EOD_TITLE.search(parent.get("text") or ""):
        parent["_also"] = [(m["ts"], m["_channel"]) for m in
                           sorted(today, key=lambda m: float(m["ts"]))
                           if m["ts"] != parent["ts"] and _title_key(m) == key]
    return parent


def _title_day(msg: dict, day: dt.date) -> Optional[dt.date]:
    """The mm/dd date in a thread title, in `day`'s year (Dec→Jan rolls over)."""
    m = re.search(r"\b(\d{1,2})/(\d{1,2})\b", msg.get("text", "") or "")
    if not m:
        return None
    try:
        got = dt.date(day.year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    if (got - day).days > 180:
        got = got.replace(year=day.year - 1)
    elif (day - got).days > 180:
        got = got.replace(year=day.year + 1)
    return got


def _print_day_posts(cl, day: dt.date) -> None:
    """Samuel 10/21: "no thread found" for days, and only Lucy (the mini) can
    read his channel -- so say what WAS posted that day, to see the new wording."""
    lo, hi = _day_bounds(day)
    for ch in source_channels():
        try:
            msgs = cl.conversations_history(channel=ch, oldest=str(lo), latest=str(hi),
                                            limit=50).get("messages", [])
        except Exception as e:                   # noqa: BLE001 — diagnostics only
            print(f"  !! {ch}: {type(e).__name__}: {str(e)[-80:]}")
            continue
        print(f"  !! {ch} on {day}: {len(msgs)} post(s); the pattern looks for "
              f"{[s['thread_re'].pattern for s in config.SOURCES]}")
        for m in msgs[:12]:
            text = " ".join((m.get("text") or "").split())[:90]
            print(f"  !!   {m.get('reply_count', 0)} replies | {text}")


def day_replies(cl, parent: dict) -> List[dict]:
    """The replies of find_thread's post, and of its same-title twins."""
    out = _replies(cl, parent["ts"], parent.get("_channel"))
    for ts, ch in parent.get("_also") or []:
        out = out + _replies(cl, ts, ch)
    return out


def _replies(cl, ts: str, channel: Optional[str] = None) -> List[dict]:
    channel = channel or source_channels()[0]
    out, cursor = [], None
    while True:
        r = cl.conversations_replies(channel=channel, ts=ts,
                                     limit=200, cursor=cursor)
        out += r.get("messages", [])
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return [m for m in out if m.get("ts") != ts]


def _images(msg: dict) -> List[dict]:
    return [f for f in (msg.get("files") or [])
            if str(f.get("mimetype", "")).startswith("image/")]


def _full_named(msg: dict, todays: List[Candidate]) -> List[tuple]:
    """(position, candidate) for every sheet name written out in full."""
    text = _fold(msg.get("text", ""))
    return [(text.find(_fold(c.name)), c) for c in todays
            if _fold(c.name) and _fold(c.name) in text]


def first_name_matches(msgs: List[dict], todays: List[Candidate],
                       book: TitleBook) -> Dict[int, List[tuple]]:
    """Sheet candidates NO reply names in full, found by first name instead:
    {message index: [(position, candidate)]}.

    9/21: the sheet had "Pedro Menendez", the interviewer wrote "Pedro Moreno"
    in Slack — same person, same ad, and he went out with no photo. Same
    night "Breija Smith" was "Breia Smith", so the LAST name is tried when
    the first doesn't settle it. Only taken when there's no doubt: exactly
    one line in the whole thread has that name AND names the candidate's
    ad, and no other unmatched candidate on that ad shares it."""
    full = {id(c) for m in msgs for _, c in _full_named(m, todays)}
    loose = [c for c in todays if id(c) not in full and c.ad and _fold(c.name).split()]
    out: Dict[int, List[tuple]] = {}
    for c in loose:
        hits = []
        for part in (0, -1):                       # first name, then last name
            word = _fold(c.name).split()[part]
            if len(word) < 3 or sum(1 for o in loose if o.ad == c.ad
                                    and _fold(o.name).split()[part] == word) > 1:
                continue
            hits = []
            for i, m in enumerate(msgs):
                text = _fold(m.get("text", ""))
                for ln in (m.get("text") or "").splitlines():
                    fl = _fold(ln)
                    if re.search(rf"\b{re.escape(word)}\b", fl) \
                            and book.find_in_text(ln) == c.ad:
                        hits.append((i, text.find(fl) if fl in text else 0, ln))
            if len(hits) == 1:
                break
        if len(hits) == 1:
            i, pos, ln = hits[0]
            out.setdefault(i, []).append((pos, c))
            spelled = re.split(r"\s[-–—]\s|:", ln.strip(" •*-\t"), maxsplit=1)[0].strip()
            if spelled and _fold(spelled) != _fold(c.name) and len(spelled) <= 40:
                c.alt_names.append(spelled)
    _no_ad_pass(msgs, todays, full, out)
    return out


_TIMES = re.compile(r"\b\d{1,2}[:.]\d{2}\b")


def _no_ad_pass(msgs: List[dict], todays: List[Candidate], full: set,
                out: Dict[int, List[tuple]]) -> None:
    """Second try, for replies that never name the ad (Drew 12/14: only a
    first name, or the full name misspelled, next to the time). The first
    or else the last name, as a whole word, and only with no doubt: the reply
    has a photo and names nobody else, the word belongs to ONE person still
    without a reply that day, and ONE such reply carries it."""
    taken = {id(c) for v in out.values() for _, c in v} | full
    free = [i for i, m in enumerate(msgs) if _images(m) and i not in out
            and not _full_named(m, todays)
            # Drew 12/10: "3:45 / <name> ... / <name>: 3:45" is TWO people in one
            # reply -- whose photo it is can't be told, so a reply with two
            # times in it is left alone.
            and len(_TIMES.findall(m.get("text") or "")) <= 1]
    loose = [c for c in todays if id(c) not in taken and _fold(c.name).split()]
    for c in loose:
        for part in (0, -1):
            word = _fold(c.name).split()[part]
            if len(word) < 3 or sum(1 for o in loose
                                    if word in _fold(o.name).split()) > 1:
                continue
            hits = [i for i in free
                    if re.search(rf"\b{re.escape(word)}\b", _fold(msgs[i].get("text", "")))]
            if len(hits) == 1:
                out[hits[0]] = [(0, c)]
                free.remove(hits[0])
                ln = next((ln for ln in (msgs[hits[0]].get("text") or "").splitlines()
                           if re.search(rf"\b{re.escape(word)}\b", _fold(ln))), "")
                spelled = re.split(r"\s[-–—]\s|:", ln.strip(" •*-\t"), maxsplit=1)[0].strip()
                if spelled and _fold(spelled) != _fold(c.name) and len(spelled) <= 40:
                    c.alt_names.append(spelled)     # the audit finds the ad under it
                break


# ---- the interviewer's description -----------------------------------------
NOTE_MAX = 400        # a runaway line (a whole reply on one line) gets cut
_STARS = re.compile(r"(\d\s*)?((:star:|⭐)\s*)+", re.I)
_STAR_WORDS = re.compile(r"\b[1-5]\s*stars?\b", re.I)
_SHORTCODE = re.compile(r":[a-z0-9_+'-]+:", re.I)
_EMOJI = re.compile("[☀-➿\U0001F300-\U0001FAFF️]")
_TAIL = re.compile(r"(\s*(\bapplied to\b|\bfor\b|\b[1-5]\b|[-–—,;:?|./]))+\s*$", re.I)


def _slack_plain(text: str) -> str:
    """Slack markup to plain words: <@U1|Jorge> -> @Jorge, <url|label> -> label,
    and no * _ ~ that would bold/italicize half of our own reply."""
    t = re.sub(r"<@[A-Z0-9]+\|([^>]+)>", r"@\1", text or "")
    t = re.sub(r"<[^>|]+\|([^>]+)>", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"[*_~`]", "", t)


def candidate_block(text: str, name: str) -> str:
    """The candidate's part of a Slack reply: the line with their name and
    the lines under it, up to the next "•" bullet. Khalil 10/21: the name sits
    alone on its line ("• Guadalupe Flores") and the ad is on the next one, so
    the name line alone found no ad for a blank sheet title."""
    lines = text.splitlines()
    i = next((i for i, ln in enumerate(lines) if _fold(name) in _fold(ln)), None)
    if i is None:
        return ""
    out = [lines[i]]
    for ln in lines[i + 1:]:
        if ln.lstrip().startswith("•"):
            break
        out.append(ln)
    return "\n".join(out)


def candidate_line(text: str, c: Candidate) -> str:
    """The line of a reply that is about `c` (sheet spelling or the one Slack
    used), "" if none."""
    for ln in (text or "").splitlines():
        fl = _fold(ln)
        if any(_fold(n) and _fold(n) in fl for n in [c.name] + c.alt_names):
            return ln
    return ""


def ad_in_reply(text: str, c: Candidate, book: TitleBook) -> Optional[str]:
    """The ad a reply gives for `c`: their own line first, only then the lines
    under it. Salik 12/14: a mangled title on his own line was fine, but the
    block runs on to the next people (no bullets there) and he got the ad of
    somebody three lines down."""
    return (book.find_in_text(candidate_line(text, c))
            or book.find_in_text(candidate_block(text or "", c.name)))


def note_from_line(line: str, c: Candidate, book: Optional[TitleBook] = None) -> str:
    """Just the description out of an interviewer's line. Every interviewer
    writes it their own way (9/21 thread):
        • Angie Barron  - Dallas, sales, ... - can start asap - 3 stars :star:- Entry Level Sales Manager ? Garland TX:white_check_mark:
        • Brandon Freeman: Nevada Tx, ..., can start next week :white_check_mark:3:star:Entry Level Assistant Manager, McKinney, TX
        Devon Patrick - customer service - november 1st :white_check_mark::star::star::star::star:- Entry Level ...
    so: drop the name up front, the stars and emoji, and everything from the
    ad title on (the thread is already that ad). A ❌ reason ("declined, not
    willing to relocate") stays — it's the part Raf wants most."""
    t = _slack_plain(line)
    t = _STARS.sub(" ", t)
    t = _SHORTCODE.sub(" ", t)
    t = _EMOJI.sub(" ", t)
    t = _STAR_WORDS.sub(" ", t)
    for n in [c.name] + c.alt_names:
        m = re.search(r"\s+".join(map(re.escape, n.split())), t, re.I) if n.split() else None
        if m:
            t = t[m.end():]
            break
    # A "Job Title:" / "job ad" label starts the ad, never the note -- Tre
    # 12/15: "• Name - Navy. Looking for a change. Job Title: X ✅ (3⭐)"
    # left "... change. Job Title" when the ad itself didn't match a key.
    t = _AD_LABEL.split(t, 1)[0]
    # The ad title: cut at the first word where the rest of the line starts
    # with an ad: this candidate's (the book's key or the sheet's own typing)
    # or any running ad — 9/21 Shane Patrick's sheet row named a different ad
    # than his Slack line did. First 3 words survive a cut-off paste.
    keys = [c.ad or "", norm(c.title_raw)] + list(book.ads if book else [])
    heads = {" ".join(k.split()[:3]) for k in keys if k}
    heads.discard("")
    for m in re.finditer(r"\S+", t):
        rest = norm(t[m.start():])
        if any(rest.startswith(h) for h in heads):
            t = t[:m.start()]
            break
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,;])", r"\1", t)
    t = re.sub(r"(\s*[-–—]\s*){2,}", " - ", t)
    t = _TAIL.sub("", t).strip(" \t•·:;,-–—|?")
    if len(t) > NOTE_MAX:
        t = t[:NOTE_MAX].rsplit(" ", 1)[0] + "…"
    return t


def is_question(msg: dict) -> bool:
    """Someone asking a teammate about a candidate, not describing one (Eve
    12/24: "@interviewer Which ad did <name> apply to?" in Salik's thread came
    out as that person's description). Tags somebody, has a "?", and carries
    neither a verdict nor a screenshot."""
    text = msg.get("text") or ""
    return bool(re.search(r"<@[UW][A-Z0-9]+", text) and "?" in text
                and not _VERDICT.search(text) and not _images(msg))


def _add_note(c: Candidate, text: str, book: Optional[TitleBook] = None) -> None:
    n = note_from_line(candidate_line(text, c), c, book)
    if n and n not in c.notes:
        c.notes.append(n)


# ---- rows off Slack (config.ROWS_FROM_SLACK) ---------------------------------
# Ana's reply in Valeria's thread (10/21), one per candidate:
#   "Devin Hyatt – AT&amp;T Team Member – YES – 1:15 – :star::star::star::star:☆ (4/5)"
# then the description. Before 10/15 there was no ad: "*Leeann Rolon – YES –
# 1:15 PM –* :star:..." -- that row has a blank title.
_DASH = re.compile(r"\s+[–—-]\s+")
_SLACK_ROWS: Dict[tuple, List[Dict[str, str]]] = {}


def slack_row(text: str, day: dt.date) -> Optional[Dict[str, str]]:
    """The sheet-shaped row for one candidate's reply, None if no line reads
    "Name – YES/NO – ..." or "Name – Ad – ..."."""
    for ln in (text or "").replace("&amp;", "&").replace("*", "").splitlines():
        parts = [p.strip() for p in _DASH.split(ln.strip(" •_"))]
        if len(parts) < 2 or not _fold(parts[0]):
            continue
        verdict = next((p for p in parts[1:] if _fold(p) in ("yes", "no")), "")
        title = parts[1] if _fold(parts[1]) not in ("yes", "no") else ""
        # Ivonne Zarate 10/20: "Name – Ad – 4:15 – :star:x3", the YES/NO left out.
        if not verdict and not (len(parts) >= 3 and re.match(r"[A-Za-z]", title)):
            continue
        out_of = re.search(r"\((\d)\s*/\s*5\)", ln)
        stars = out_of.group(1) if out_of else str(ln.count(":star:") or "")
        return {config.COL_DATE: day.strftime("%m/%d/%Y"), config.COL_NAME: parts[0],
                config.COL_TITLE: title, config.COL_INTERVIEWER: "",
                config.COL_QUALIFY: {"yes": "Qualify", "no": "Disqualify"}.get(_fold(verdict), ""),
                config.COL_STARS: stars}
    return None


# Salik's interviewers (10/23 on), several candidates per reply, one per line:
#   "• Carlos Rivas - customer service - can start ASAP - Qualified :white_check_mark: 5:star:|| _Entry Level Sales Representative -AT&T_"
#   "April Collins//Restaurant Manager//AT&T Sales Agent//:star:3//Start ASAP//Schedule:Yes"
#   ":white_check_mark:Natacha Nze- Accounting//AT&T Retail Sales Associate//:star::star:"
# Maddie 11/17: "make this into Salik's own indeed thread".
_AD_WORD = re.compile(r"at\s*&\s*t|sales|marketing|representative|associate|team member"
                      r"|assistant|manager|agent|trainee", re.I)
_NOT_AD = re.compile(r"\bstart\b|schedule|:?star|\basap\b|\bweeks?\b|\bmonth\b", re.I)
_NAME_CUT = re.compile(r"\s*-\s+|\s+-\s*|\s*\(|(?<=[a-z])-(?=[A-Z])")
_NO_INTERVIEW = re.compile(r"\bhop(?:ped)?\s*off\b|\breschedul", re.I)


def _row_stars(ln: str) -> str:
    m = (re.search(r"\((\d)\s*/\s*5\)", ln) or re.search(r"(\d)\s*:\s*<?star", ln)
         or re.search(r":star:\s*(\d)\b", ln))
    return m.group(1) if m else str(ln.count(":star:") or "")


_SURE_AD = re.compile(r"AT\s*&\s*_*T|entry\s*level|event\s*(?:sales|associate)", re.I)


def multi_slack_rows(text: str, day: dt.date) -> List[Dict[str, str]]:
    """One row per "Name//job//Ad//..." or "Name - notes || Ad" line."""
    out = []
    for raw in (text or "").replace("&amp;", "&").splitlines():
        ln = raw.replace("*", "").strip(" •·_\t")
        # Salik 11/20: "XX Jane Doe//Customer Service//" = turned down.
        crossed = re.match(r"(?i)x{2,}\s+(?=[a-z])", ln)
        if crossed:
            ln = ln[crossed.end():]
        if "//" in ln:
            parts = [p.strip(" _") for p in ln.split("//")]
            head = re.sub(r":[a-z_]+:", "", parts[0]).strip()
            name = _NAME_CUT.split(head, 1)[0].strip()
            # "Name-job//Ad//..." vs "Name//job//Ad//...": the job comes first.
            pool = parts[1:] if name != head else parts[2:]
            ads = [p for p in pool if _AD_WORD.search(p) and not _NOT_AD.search(p)]
            # Salik 12/1: "Jane Doe // 4:star://Medical Assistant // ASAP // ... //
            # Entry Level AT&T Team Member" -- their job reads like an ad too.
            title = next((p for p in ads if _SURE_AD.search(p)), ads[0] if ads else "")
        elif "||" in ln:
            left, _, right = ln.partition("||")
            head = re.sub(r":[a-z_]+:", "", left).strip()
            name = _NAME_CUT.split(head, 1)[0].strip()
            title = right.strip(" _")
        else:
            continue
        if not re.match(r"[A-Za-z]", name) or len(name.split()) < 2:
            continue
        # Eve 12/16: "Jane Doe//Hopped Off", "Jane Doe//Technical Difficulties//
        # Reschedule" -- no interview happened, so not a 1st round (they landed
        # on the "no ad" list and counted as "No screenshot").
        if _NO_INTERVIEW.search(ln):
            continue
        # "_A_T&T Retail ...", ":_Entry Level ...", "Qualified ... || Ad": Slack italics leftovers.
        title = title.split("||")[-1].replace("_", "").strip(" :")
        low = ln.lower()
        if crossed or ":x:" in low or "not a good fit" in low or re.search(r"schedule\W*no\b", low):
            verdict = "Disqualify"
        elif (":white_check_mark:" in low or "✅" in ln or "qualified" in low
              or re.search(r"schedule\W*yes\b", low)):
            verdict = "Qualify"
        else:
            verdict = ""
        out.append({config.COL_DATE: day.strftime("%m/%d/%Y"), config.COL_NAME: name,
                    config.COL_TITLE: title, config.COL_INTERVIEWER: "",
                    config.COL_QUALIFY: verdict, config.COL_STARS: _row_stars(ln)})
    return out


# Tre (Elexa, in-house since 12/1; his ARS tab stops 11/30), one line per
# candidate, the name before a colon, the ad (when typed) last or on the next
# line:
#   "Teg Anjan Hothi: exp trampoline park/full time/asap. :white_check_mark:2:star:. Entry Level Rep, Houston Tx"
#   "Jacob Baba::x:commute too far.  Customer Accoutn rep, Houston tx"
#   "Kaelob Rooney(late join): exp Truck Driver ..."   /   "Customer Service Agent ? Cypress TX"
_COLON_NAME = re.compile(r"^([A-Z][A-Za-z.'’-]*(?:\s+[A-Za-z][A-Za-z.'’-]*){1,3})\s*(?:\([^)]*\))?\s*:")
_COLON_AD = re.compile(r"^[A-Za-z&(][^:]*?\s*(?:,|\?)\s*[A-Za-z][A-Za-z .]*?\s(?:[A-Z]{2}|Tx|tx|Texas)\.?$")


def _colon_ad(rest: str) -> str:
    """The "Ad, City Tx" chunk at the end of a line (or the whole line), ""."""
    flat = re.sub(r":[a-z_]+:", "  ", rest)
    for chunk in reversed(re.split(r"[.:]\s+|\s{2,}", flat)):
        chunk = chunk.strip(" .,-–")
        if _COLON_AD.match(chunk):
            # "AT&T Sales Rep, Houston Tx" is the "AT&T Sales Representative ?
            # Houston TX" ad -- spelled out, so it joins that thread.
            return re.sub(r"\brep\b\.?", "Representative", chunk, flags=re.I)
    return ""


def colon_slack_rows(text: str, day: dt.date) -> List[Dict[str, str]]:
    """One row per "Name: notes :emoji: N:star:. Ad, City Tx" line."""
    out = []
    for raw in (text or "").replace("&amp;", "&").splitlines():
        ln = raw.replace("*", "").strip(" •·_\t")
        m = _COLON_NAME.match(ln)
        if not m:
            ad = _colon_ad(ln) if _COLON_AD.match(ln.strip(" .")) else ""
            if ad and out and not out[-1][config.COL_TITLE]:
                out[-1][config.COL_TITLE] = ad          # the ad on the next line
            continue
        rest, low = ln[m.end():], ln.lower()
        out.append({config.COL_DATE: day.strftime("%m/%d/%Y"), config.COL_NAME: m.group(1).strip(),
                    config.COL_TITLE: _colon_ad(rest), config.COL_INTERVIEWER: "",
                    config.COL_QUALIFY: ("Disqualify" if ":x:" in low or "❌" in ln else
                                         "Qualify" if ":white_check_mark:" in low or "✅" in ln else ""),
                    config.COL_STARS: _row_stars(ln)})
    return out


# Aya + Haytham (in-house interviews since November; Camila 11/24): one line
# per candidate with the ad behind a label.
#   Aya:     "Gus Green:white_check_mark:/retail/new/asap/2 star/job ad New application for AT&amp;T Representative, Carmel, IN,"
#   Haytham: "• Eli Jones - Owns Moving company, ASAP, Job Title: Event Marketing &amp; Sales Assistant:white_check_mark: (5:star:)"
# "job ad none" / "JOBAAD NO AD" = no ad (blank title).
_AD_LABEL = re.compile(r"\bjob\s*a+d\b|\bjob\s*title\b", re.I)
# Haytham 12/14: "Name - notes. Handshake / Business Management Trainee:white_check_mark:"
# -- the ad behind the job board's name, no label. Read as "Job Title:" it was
# cut at the "/" ("Handshake"); unlabeled it was a blank title, so the person
# went to "1st rounds with no ad" and the ad never got its thread.
_BOARD_AD = re.compile(r"\b(handshake|indeed|ziprecruiter|linkedin)\s*/\s*(.+?)\s*"
                       r"(?=:[a-z_]+:|[✅❌]|\(\d|$)", re.I)


def _board_ad(text: str) -> str:
    """ "Handshake / <title>" named in the line, or ""."""
    m = _BOARD_AD.search(text or "")
    if not m:
        return ""
    t = m.group(2).strip(" ,.:-")
    return f"{m.group(1).title()} / {t}" if t else ""
_LABELED_NAME = re.compile(r"^([A-Za-z][A-Za-z.' ]*?(?:-[A-Z][A-Za-z.']*)?)\s*(?=:[a-z_]+:|[-–:,/(]|$)")


def labeled_slack_rows(text: str, day: dt.date) -> List[Dict[str, str]]:
    """One row per "Name ... job ad <Ad>" / "Name - ... Job Title: <Ad>" line,
    plus Aya's "Name:emoji:/..." lines that left the ad out (blank title)."""
    out = []
    for raw in (text or "").replace("&amp;", "&").splitlines():
        ln = raw.replace("*", "").strip(" •·_\t")
        lab = _AD_LABEL.search(ln)
        aya_shape = re.match(r"[A-Za-z][A-Za-z.' -]*:(?:white_check_mark|x):\s*/", ln)
        # Haytham's "• Name - notes :x:" with the Job Title left out: a row
        # with a blank title, so the no-thread alert names them.
        bullet = (raw.lstrip().startswith("•") and re.match(r"[A-Za-z][A-Za-z.' ]+?\s*-", ln)
                  and re.search(r":(?:white_check_mark|x):", ln))
        if not lab and not aya_shape and not bullet:
            continue
        m = _LABELED_NAME.match(ln)
        name = m.group(1).strip() if m else ""
        if len(name.split()) < 2:
            continue
        title = _board_ad(ln[lab.end():] if lab else ln)
        if lab and not title:
            title = ln[lab.end():]
            title = re.split(r":[a-z_]+:|\(\d|\s/|/", title, 1)[0]
            title = re.sub(r"^[\s:.\-]*(new application for\s*)?", "", title, flags=re.I)
            title = title.strip(" ,.:-")
            if re.fullmatch(r"(no\s*ad|none|n/?a)?", title, re.I):
                title = ""
        low = ln.lower()
        verdict = ("Disqualify" if ":x:" in low else
                   "Qualify" if ":white_check_mark:" in low or "✅" in ln else "")
        st = re.search(r"(\d)\s*stars?\b", ln, re.I)
        out.append({config.COL_DATE: day.strftime("%m/%d/%Y"), config.COL_NAME: name,
                    config.COL_TITLE: title, config.COL_INTERVIEWER: "",
                    config.COL_QUALIFY: verdict,
                    config.COL_STARS: st.group(1) if st else _row_stars(ln)})
    return out


# Kash (Lucia, in-house since 11/6), one reply per time slot, first names:
#   "9am\nLindsey:x: Left Zoom early\nKaylee:white_check_mark:Child care, ..."
#   "11am\n...\nCamden(Acie) :x: wanting part time only"
# Maddie 12/7: plus a "Job ad: <title>" line. Above its people (header) or
# under them (trailer); one line for the whole reply covers everyone.
_SLOT_NAME = re.compile(r"^([A-Z][A-Za-z.'’-]*(?:\s+[A-Z][A-Za-z.'’-]*)?)\s*(?:\([^)]*\))?\s*"
                        r"(:(?:white_check_mark|heavy_check_mark|x):|✅|❌)")
_SLOT_AD = re.compile(r"\bjob\s*a+d\b|\bjob\s*title\b", re.I)


def _slot_title(text: str) -> str:
    m = _SLOT_AD.search(text)
    t = text[m.end():] if m else ""
    t = re.split(r":[a-z_]+:", t, maxsplit=1)[0]
    # Kash 12/7-12/11 (Lucia): she types it the way she was shown, in angle
    # brackets -- "Job ad: <AT&T Sales Representative position>" (Slack sends
    # &lt; &gt;). Read raw, each became its own "<...>" thread, "<Unknown>" too.
    t = t.replace("&lt;", "<").replace("&gt;", ">").replace("<", " ").replace(">", " ")
    t = t.strip(" \t:.-–—,_")
    t = re.sub(r"\s+position$", "", t, flags=re.I).strip(" \t:.-–—,_")
    return "" if re.fullmatch(r"(no\s*ad|none|n/?a|unknown|\?+)?", t, re.I) else t


def has_slot_ad(text: str) -> bool:
    return any(_SLOT_AD.search(ln) for ln in (text or "").splitlines())


def slot_slack_rows(text: str, day: dt.date, ts: str = "") -> List[Dict[str, str]]:
    """One row per "Name:emoji: notes" line of a time-slot reply, the ad from
    its "Job ad:" line (blank if the reply has none)."""
    out, open_rows, pending = [], [], ""
    lines = [raw.replace("*", "").strip(" •·_\t")
             for raw in (text or "").replace("&amp;", "&").splitlines()]
    # Kash 12/7 (Lucia): "Name / Job ad / Name / Job ad" -- once a reply puts
    # its first "Job ad:" under a person, every one there closes the people
    # above it; it never also carries on to the next person.
    first_name = next((i for i, ln in enumerate(lines) if _SLOT_NAME.match(ln)), None)
    first_ad = next((i for i, ln in enumerate(lines)
                     if not _SLOT_NAME.match(ln) and _SLOT_AD.search(ln)), None)
    trailers = first_name is not None and first_ad is not None and first_name < first_ad
    for ln in lines:
        m = _SLOT_NAME.match(ln)
        if not m:
            if _SLOT_AD.search(ln):
                title = _slot_title(ln)
                if open_rows:                  # trailer: the people just above
                    for r in open_rows:
                        r[config.COL_TITLE] = title
                    open_rows = []
                if not trailers:
                    pending = title            # header: the people below
            continue
        low = ln.lower()
        row = {config.COL_DATE: day.strftime("%m/%d/%Y"), config.COL_NAME: m.group(1).strip(),
               config.COL_TITLE: _slot_title(ln) if _SLOT_AD.search(ln) else pending,
               config.COL_INTERVIEWER: "",
               config.COL_QUALIFY: "Disqualify" if (":x:" in low or "❌" in ln) else "Qualify",
               config.COL_STARS: _row_stars(ln), "_ts": ts}
        if not row[config.COL_TITLE]:
            open_rows.append(row)
        out.append(row)
    return out


# Kash 12/8 (Violeta, new interviewer): full names in bold, the ad as a bare
# line right under each person, the verdict on either line:
#   "*8:00*\n*Bryan Mills:* customer service / Full time / 2 weeks notice.\n"
#   "AT&amp;T Entry Level Associate ? Newark TX:white_check_mark:2:star:"
# No "Job ad:" label, so the bold "*Name:*" is what turns the day on.
_BOLD_NAME = re.compile(r"^\s*[•·]?\s*\*([A-Z][A-Za-z.'’ -]{1,40}?)\s*(?:\(([^)]*)\))?\s*:\s*\*")
_SLOT_TIME = re.compile(r"^\W*\d{1,2}(:\d\d)?\s*(am|pm)?\W*$", re.I)


def _bare_ad(ln: str) -> str:
    t = re.split(r":[a-z_0-9]+:|✅|❌", ln.replace("*", ""), maxsplit=1)[0]
    t = re.sub(r"\s*\d\s*$", "", t).strip(" \t:.-–—,_")
    return t if _AD_WORD.search(t) and not _BOLD_NAME.match(ln) else ""


def has_bold_slot(text: str) -> bool:
    return any(_BOLD_NAME.match(ln) for ln in (text or "").splitlines())


def bold_slot_rows(text: str, day: dt.date, ts: str = "") -> List[Dict[str, str]]:
    """One row per "*Name:* notes" line; the ad is the bare line under it."""
    lines = [ln for ln in (text or "").replace("&amp;", "&").splitlines() if ln.strip()]
    out = []
    for i, ln in enumerate(lines):
        m = _BOLD_NAME.match(ln)
        if not m:
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        title = "" if (_BOLD_NAME.match(nxt) or _SLOT_TIME.match(nxt.replace("*", ""))) else _bare_ad(nxt)
        both = (ln + " " + nxt) if title else ln
        low = both.lower()
        name = " ".join(m.group(1).split())
        out.append({config.COL_DATE: day.strftime("%m/%d/%Y"),
                    config.COL_NAME: name,
                    config.COL_TITLE: title, config.COL_INTERVIEWER: "",
                    config.COL_QUALIFY: ("Disqualify" if (":x:" in low or "❌" in both)
                                         else "Qualify" if (":white_check_mark:" in low or "✅" in both)
                                         else ""),
                    config.COL_STARS: _row_stars(both), "_ts": ts,
                    "_alt": _nickname_alts(name, m.group(2))})
    return out


def _nickname_alts(name: str, nick: str) -> List[str]:
    """"*Kaydran Brown (alex):*" -> ["Alex Brown", "Alex"]: the name the person
    put on the Zoom, so the crop finds their tile (Kash 12/8)."""
    nick = " ".join((nick or "").split())
    if not re.fullmatch(r"[A-Za-z.'’ -]{2,30}", nick):
        return []
    nick = " ".join(w[:1].upper() + w[1:] for w in nick.split())
    if len(nick.split()) > 1:
        return [nick]
    last = name.split()[1:] and name.split()[-1]
    return [f"{nick} {last}", nick] if last else [nick]


# A reply that is only a time slot: "2pm", "2:40", "3 PM", "*10:20am*", and
# Tre's "2PM SLOT" (12/10) / "1:20 interviews" (12/11). "NO SHOW 3:20" isn't.
_ONLY_TIME = re.compile(r"^\W*(\d{1,2})(?::(\d\d))?\s*([ap])?\.?\s*m?\.?"
                        r"(?:\s+(?:time\s*)?(?:slots?|interviews?))?\W*$", re.I)
# AppStream statuses that mean the person wasn't interviewed in that slot.
_NOT_SEEN = re.compile(r"no\s*show|cancel|resched|declin", re.I)
_BOOKED: Dict[tuple, List[Dict]] = {}


def slot_minutes(text: str) -> Optional[int]:
    """Minutes after midnight of a reply that is ONLY a time, else None. No
    am/pm: 8-11 is morning, 12 and 1-7 afternoon (1st rounds run 8am-7pm)."""
    m = _ONLY_TIME.match(_slack_plain(text or "").strip())
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if not 1 <= h <= 12 or mi > 59:
        return None
    if ap == "p" or (not ap and (h == 12 or h <= 7)):
        h = h % 12 + 12
    elif h == 12:
        h = 0
    return h * 60 + mi


def _booked_minutes(t: str) -> Optional[int]:
    """AppStream's 'H:MM AM' -> minutes after midnight."""
    m = re.match(r"\s*(\d{1,2}):(\d\d)\s*([ap])", t or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return h * 60 + int(m.group(2))


def booked_first_rounds(day: dt.date, office_id: str) -> List[Dict]:
    """AppStream's 1st rounds booked on `day` for one office (read-only), once
    per process. [] when AppStream can't be read -- never costs the post."""
    key = (day, office_id)
    if key not in _BOOKED:
        try:
            from automations.first_round_scorecards import appstream as fra
            _BOOKED[key] = fra.booked(day, [office_id])
        except Exception as e:                 # noqa: BLE001
            print(f"  AppStream calendar not read for {office_id} {day}: "
                  f"{type(e).__name__}: {str(e)[:160]}")
            _BOOKED[key] = []
    return _BOOKED[key]


def appstream_slot_rows(day: dt.date, slots: List[tuple], office_id: str,
                        booked: Optional[List[Dict]] = None) -> List[Dict[str, str]]:
    """config.SLOTS_FROM_APPSTREAM: one row per person AppStream had booked at
    each (reply ts, minutes) slot, tied to that reply. No-shows left out."""
    if not slots or not office_id:
        return []
    booked = booked_first_rounds(day, office_id) if booked is None else booked
    out = []
    for ts, mins in slots:
        for b in booked:
            if _booked_minutes(b.get("time", "")) != mins or _NOT_SEEN.search(b.get("status") or ""):
                continue
            out.append({config.COL_DATE: day.strftime("%m/%d/%Y"),
                        config.COL_NAME: " ".join((b.get("name") or "").split()),
                        config.COL_TITLE: "", config.COL_INTERVIEWER: "",
                        config.COL_QUALIFY: "", config.COL_STARS: "",
                        "_ts": ts, "_appstream": True})
    return [r for r in out if r[config.COL_NAME]]


def slack_rows(cl=None, multi_only: bool = False) -> List[Dict[str, str]]:
    """Every candidate in the office's daily threads since THREADS_SINCE, as
    sheet rows. Read once per process per office. `multi_only`: just the
    "Name//job//..." lines (config.SLACK_ROWS_TOO), never a guessed row."""
    memo = (tuple(source_channels()), tuple(s["thread_re"].pattern for s in config.SOURCES),
            multi_only)
    if memo in _SLACK_ROWS:
        return _SLACK_ROWS[memo]
    cl = cl or _client()
    first = max(config.THREADS_SINCE, getattr(config, "SLACK_ROWS_SINCE", "") or "")
    since = dt.datetime.combine(dt.date.fromisoformat(first), dt.time(0), CENTRAL)
    rows: List[Dict[str, str]] = []
    for ch in source_channels():
        cursor = None
        while True:
            resp = cl.conversations_history(channel=ch, oldest=str(since.timestamp()),
                                            limit=200, cursor=cursor)
            for m in resp.get("messages", []):
                if not any(s["thread_re"].search(m.get("text", "") or "") for s in config.SOURCES):
                    continue
                day = dt.datetime.fromtimestamp(float(m["ts"]), CENTRAL).date()
                if getattr(config, "SLOT_REPLIES", False):
                    replies = _replies(cl, m["ts"], ch)
                    if any(has_slot_ad(r.get("text") or "") or has_bold_slot(r.get("text") or "")
                           for r in replies):
                        for r in replies:
                            t, rts = r.get("text") or "", r.get("ts", "")
                            rows += (slot_slack_rows(t, day, rts)
                                     or bold_slot_rows(t, day, rts))
                    continue
                named_before, slots = len(rows), []
                for reply in _replies(cl, m["ts"], ch):
                    many = multi_slack_rows(reply.get("text") or "", day)
                    if not many and getattr(config, "COLON_ROWS", False):
                        many = colon_slack_rows(reply.get("text") or "", day)
                    # Tre 12/15: "• Name - notes. Job Title: X ✅ (3⭐)" lines --
                    # labeled, so never a guess; read even with multi_only.
                    if not multi_only or getattr(config, "COLON_ROWS", False):
                        many = many or labeled_slack_rows(reply.get("text") or "", day)
                    row = None if many or multi_only else slack_row(reply.get("text") or "", day)
                    rows += many or ([row] if row else [])
                    mins = slot_minutes(reply.get("text") or "")
                    if mins is not None and _images(reply):
                        slots.append((reply.get("ts", ""), mins))
                # Not a guessed row (multi_only still gets them): AppStream's own names.
                if (getattr(config, "SLOTS_FROM_APPSTREAM", False)
                        and len(rows) == named_before and slots):
                    rows += appstream_slot_rows(day, slots, config.SOURCES[0].get("office_id", ""))
            cursor = (resp.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
    # Gianni Isom 11/6: "late join" at 10:15, interviewed at 2:45 -- one
    # person a day; the later line (the real interview) wins.
    # (Slot rows are first names: two "Victoria"s a day are two people.)
    def _who(r):
        return (r[config.COL_DATE], _fold(r[config.COL_NAME]), r.get("_ts", ""))
    last = {}
    for r in rows:
        last[_who(r)] = r
    rows = [r for r in rows if last[_who(r)] is r]
    _SLACK_ROWS[memo] = rows
    return rows


# ---- people the office's own thread doesn't settle ---------------------------
# Eve 12/16: two El Paso people (Algemar's interviewer)
# were ALSO typed on Raf's tab on 12/15; their screenshots are in Algemar's
# 1st-rounds thread, so Raf's channel listed them "no photo". Their photo is
# now taken from any other live office's thread that same day.
_OTHER_DAY_REPLIES: Dict[dt.date, List[dict]] = {}


def other_offices_replies(cl, day: dt.date) -> List[dict]:
    """Every live office's 1st-rounds replies that day, each with `_channel`
    (read once per day per process: the nightly loops all offices in one)."""
    if day not in _OTHER_DAY_REPLIES:
        lo, hi = _day_bounds(day)
        out, seen = [], set()
        for o in config.OFFICES:
            if not o.get("live"):
                continue
            chans = o.get("source_channel") or []
            for ch in ([chans] if isinstance(chans, str) else list(chans)):
                try:
                    msgs = cl.conversations_history(channel=ch, oldest=str(lo), latest=str(hi),
                                                    limit=200).get("messages", [])
                    for src in o.get("sources") or []:
                        hits = [m for m in msgs if src["thread_re"].search(m.get("text", "") or "")]
                        if not hits:
                            continue
                        parent = min(hits, key=lambda m: float(m["ts"]))
                        if (ch, parent["ts"]) in seen:
                            continue
                        seen.add((ch, parent["ts"]))
                        out += [dict(r, _channel=ch) for r in _replies(cl, parent["ts"], ch)]
                except Exception as e:           # noqa: BLE001 -- a room Lucy can't read
                    print(f"  other office {o['key']} {ch}: {type(e).__name__}: {str(e)[-80:]}")
        _OTHER_DAY_REPLIES[day] = out
    return _OTHER_DAY_REPLIES[day]


def photos_from_other_offices(cl, day: dt.date, rep: "DayReport") -> None:
    """Sheet people with no photo whose full name is in ANOTHER office's thread
    that day, in a reply with screenshots: that photo is theirs."""
    lost = [c for c in rep.candidates if not c.images and not c.slot_ts and _fold(c.name)]
    if not lost:
        return
    own = set(source_channels())
    for msg in other_offices_replies(cl, day):
        if msg.get("_channel") in own or not _images(msg):
            continue
        for _, c in _full_named(msg, [c for c in lost if not c.images]):
            imgs = _images(msg)
            c.images += imgs
            c.shared = len(imgs) > 1
            _add_note(c, msg.get("text", ""), rep.book)
            print(f"  photo from another office's thread: {c.name} ({msg['_channel']})")


# Eve 12/16: an Eveliz candidate (12/15) had a screenshot and a
# ✅ line in the thread but no sheet row -> he was left out. A screenshot
# reply that names nobody on the sheet, with ONE line carrying a ✅/❌, adds
# that person. No verdict = no row (reschedules "can we RR?", team chatter).
_VERDICT = re.compile(r":white_check_mark:|:heavy_check_mark:|✅|✔|:x:|❌|:no_entry:", re.I)
_NO_MARK = re.compile(r":x:|❌|:no_entry:", re.I)
_LEAD_TIME = re.compile(r"^[\W_]*(?:\d{1,2}(?:[:.]\d{2})?\s*(?:[ap]\.?\s*m\.?)?\b)?[\W_]*", re.I)
_PERSON = re.compile(r"^([A-Z][A-Za-z'’]+(?:(?: |-)[A-Z][A-Za-z'’]+){1,3})(?![A-Za-z])")
_NOT_A_NAME = re.compile(r"\b(no\s*show|resched|cancel|late\s*join|hopped|eod|end\s*of\s*day|"
                         r"good\s*morning|hey|hi|team|interview|slot|zoom)\b", re.I)


def unlisted_person(text: str) -> Optional[Dict[str, str]]:
    """{name, qualify, stars, line} of the one person a screenshot reply rates."""
    lines = [ln for ln in (text or "").splitlines() if _VERDICT.search(ln)]
    if len(lines) != 1:
        return None
    ln = lines[0]
    plain = _LEAD_TIME.sub("", re.sub(r"[*_~`]", "", ln).replace("•", " ").strip())
    m = _PERSON.match(plain)
    if not m or _NOT_A_NAME.search(m.group(1)):
        return None
    star = re.search(r"(\d)\s*:star:|:star:\s*(\d)|(\d)\s*stars?\b", ln, re.I)
    return {"name": m.group(1).strip(),
            "qualify": "Disqualify" if _NO_MARK.search(ln) else "Qualify",
            "stars": next((g for g in (star.groups() if star else ()) if g), ""),
            "line": ln}


_UNRATED_LINE = re.compile(r"^([A-Z][A-Za-z'’]+\.?(?:(?: |-)[A-Z][A-Za-z'’]+\.?){1,3})\s*[-–—]\s*\S")
_STAR_ICON = re.compile(r":star2?:|⭐|🌟")


def unrated_person(text: str) -> Optional[Dict[str, str]]:
    """config.UNRATED_OK: the one "NAME - ad ..." person of a reply that
    carries no check/X. Stars are the icons counted."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) != 1 or _VERDICT.search(lines[0]):
        return None
    ln = lines[0]
    m = _UNRATED_LINE.match(_LEAD_TIME.sub("", _slack_plain(ln).replace("•", " ").strip()))
    if not m or _NOT_A_NAME.search(m.group(1)):
        return None
    n = len(_STAR_ICON.findall(ln))
    return {"name": m.group(1).strip(), "qualify": "", "stars": str(n) if 1 <= n <= 5 else "",
            "line": ln}


def add_unlisted(rep: "DayReport", tabs: Optional[Dict[str, List[Dict[str, str]]]] = None) -> None:
    """Unpaired screenshot replies that rate one person not on the sheet.
    Not someone the sheet has on ANOTHER day within two weeks (Raf 12/14:
    a candidate typed 12/11, interviewed again 12/14) -- no double count."""
    near = set()
    for rows in (tabs or {}).values():
        for r in rows:
            d = _parse_date(r.get(config.COL_DATE, ""))
            if r.get(config.COL_NAME) and d and abs((d - rep.day).days) <= 14:
                near.add(_fold(r[config.COL_NAME]))
    keep = []
    for u in rep.unpaired:
        p = unlisted_person(u.get("text") or "")
        if not p and config.UNRATED_OK:
            p = unrated_person(u.get("text") or "")
        known = p and (_fold(p["name"]) in near
                       or any(_fold(c.name) == _fold(p["name"]) for c in rep.candidates))
        if not p or known or not u.get("images"):
            keep.append(u)
            continue
        c = Candidate(name=p["name"], title_raw="", interviewer="", qualify=p["qualify"],
                      stars=p["stars"], source=u["source"], images=list(u["images"]),
                      reply_ts=u.get("ts"), unrated=not p["qualify"], unlisted=True)
        c.ad = rep.book.find_in_text(p["line"])
        _add_note(c, u.get("text", ""), rep.book)
        rep.candidates.append(c)
        print(f"  in the thread, not on the sheet: {c.name} ({c.qualify or 'no mark'})")
    rep.unpaired = keep


# ---- the day -----------------------------------------------------------------
def read_tabs(sh, cache: Optional[dict] = None) -> Dict[str, List[Dict[str, str]]]:
    """The office's source tabs that exist, {tab: rows}. With `cache` (a dict
    kept by the caller) the sheet is read once for a whole week of days --
    the weekly layout builds Monday..today every evening (Sheets quota)."""
    if cache is not None and "_tabs" in cache:
        return cache["_tabs"]
    if config.ROWS_FROM_SLACK:
        tabs = {s["tab"]: slack_rows() for s in config.SOURCES}
        if cache is not None:
            cache["_tabs"] = tabs
        return tabs
    have = {w.title for w in sh.worksheets()}
    used: set = set()
    tabs = {s["tab"]: _read_tab(sh, s["tab"], used) for s in config.SOURCES if s["tab"] in have}
    if getattr(config, "SLACK_ROWS_TOO", False):
        for tab, rows in tabs.items():
            seen = {(_parse_date(r[config.COL_DATE]), _fold(r[config.COL_NAME])) for r in rows}
            rows += [r for r in slack_rows(multi_only=True)
                     if (_parse_date(r[config.COL_DATE]), _fold(r[config.COL_NAME])) not in seen]
    if cache is not None:
        cache["_tabs"] = tabs
    return tabs


def make_book(tabs: Dict[str, List[Dict[str, str]]], day: dt.date) -> TitleBook:
    """The ads as of `day`: every title typed in the last TITLE_LOOKBACK_DAYS."""
    since = day - dt.timedelta(days=config.TITLE_LOOKBACK_DAYS)
    return TitleBook(
        (r[config.COL_TITLE] for rows in tabs.values() for r in rows
         if (_parse_date(r[config.COL_DATE]) or dt.date.min) >= since),
        aliases=getattr(config, "TITLE_ALIASES", None),
        only=getattr(config, "TITLE_ONLY", None))


# ---- the ad AppStream saw ----------------------------------------------------
# Eve 10/24 ("no podes resolver vos antes de mandarlos?"): a blank Ad Title the
# Slack line didn't fill either is looked up on the Call List tab --
# applicant_tracker's morning import of AppStream, with the ad each applicant
# answered. Used only when it's ONE ad the office already has a thread for:
# checked against 10 offices' typed titles (10/24) it agreed 93-97% (Isaiah
# 72%: city-less vs city ads), and most misses were people who applied to two
# ads -- those stay in the channel note. Org offices only (applicant_tracker's
# OFFICE_IDS); Drew, Mercy, Jennifer... aren't imported, so they still get it.
CALL_LIST_DAYS = 60
# Typed as a placeholder, not an ad or a name (Aya's "-", George's "N/A").
_PLACEHOLDER = {"", "-", "--", "n/a", "na", "none", "?", "."}
_CALL_LIST: Optional[Dict[tuple, List[tuple]]] = None


def blank_title(s: str) -> bool:
    # Jairo 10/28: "-----" is a blank too. Nothing but punctuation is no ad,
    # so it gets the Call List + AppStream lookups like any other blank.
    t = (s or "").strip().lower()
    return t in _PLACEHOLDER or not re.search(r"\w", t)


def lookup_ok(c: "Candidate") -> bool:
    """Worth looking up before saying it has no ad (Eve 11/4: cross everything
    first, alert only after). A typed title that fits no ad counts too. A list
    office's typed title is a known ad off its list, so only its blanks do."""
    return blank_title(c.title_raw) or not getattr(config, "TITLE_ONLY", None)


# Same person typed twice: this close, within SAME_PERSON_DAYS.
SAME_PERSON_RATIO = 0.88
SAME_PERSON_DAYS = 14


def same_person_row(c: "Candidate", day: dt.date, tabs: Dict[str, List[Dict[str, str]]],
                    book: TitleBook) -> str:
    """ "date|ad" of another sheet row of this person that has an ad, else "". """
    import difflib
    me = _fold(c.name)
    if len(me.split()) < 2:
        return ""
    for rows in tabs.values():
        for r in rows:
            other = _fold(r.get(config.COL_NAME, ""))
            d = _parse_date(r.get(config.COL_DATE, ""))
            if not other or not d or abs((d - day).days) > SAME_PERSON_DAYS:
                continue
            if d == day and other == me:
                continue              # the row itself
            if other[:1] != me[:1] or difflib.SequenceMatcher(None, me, other).ratio() < SAME_PERSON_RATIO:
                continue
            ad = book.resolve(r.get(config.COL_TITLE, ""))
            if ad:
                return f"{d.isoformat()}|{ad}"
    return ""


def _call_list() -> Dict[tuple, List[tuple]]:
    """{(office id, folded full name): [(date, ad)]}. Read once per process."""
    global _CALL_LIST
    if _CALL_LIST is None:
        from automations.ad_sales_board import names
        from automations.funnel_board.roster import CAPTAINSHIP, ORG
        from automations.recruiting_report.fill import _retry, open_by_key
        oid: Dict[str, str] = {}
        for name, office_id, owner in list(ORG) + list(CAPTAINSHIP):
            oid[names._key(owner)] = oid[names._key(name)] = office_id
        for drift, name in names._ALIASES.items():
            oid[drift] = oid.get(names._key(name), "")
        ws = open_by_key(names.TRACKER_ID).worksheet("Call List")
        rows = _retry(lambda: ws.get("A2:I", value_render_option="UNFORMATTED_VALUE"))
        out: Dict[tuple, List[tuple]] = {}
        for r in rows:
            r = list(r) + [""] * (9 - len(r))
            d, o = names._serial_date(r[7]), oid.get(names._key(r[0]))
            if d and o:
                out.setdefault((o, _fold(f"{r[1]} {r[2]}")), []).append(
                    (d, names.strip_wrapper(str(r[8]))))
        _CALL_LIST = out
    return _CALL_LIST


def call_list_ad(c: Candidate, day: dt.date, office_ids, book: TitleBook,
                 seen: Optional[Dict[tuple, List[tuple]]] = None) -> Optional[str]:
    """The one running ad AppStream has `c` applying to by `day`, else None."""
    seen = _call_list() if seen is None else seen
    since = day - dt.timedelta(days=CALL_LIST_DAYS)
    keys = {book.resolve(ad) for o in office_ids
            for d, ad in seen.get((o, _fold(c.name)), []) if since <= d <= day}
    keys = {k for k in keys if k and book.running(k)}
    return keys.pop() if len(keys) == 1 else None



def _lone_photo(msg: dict, named: list) -> bool:
    """A reply that is only a screenshot: no names, no words."""
    return bool(_images(msg)) and not named \
        and not re.search(r"[A-Za-z]", _slack_plain(msg.get("text") or ""))


def pair_lone_photos(msgs: List[dict], names_at: List[list]) -> Dict[int, int]:
    """{photo-only reply index: the names reply it belongs to}.

    Jacob 12/10: from 12/4 his interviewer writes the names in one reply
    ("8:40 / Joshua Simpson // Dominoes // 3 :star: ...") and drops the
    Zoom screenshot as the NEXT reply, with no text -- so 0 of 21 people
    had a photo and every screenshot went to "check by hand". Some days
    the screenshot comes first instead (12/7, 12/8). A run of photo-only
    replies goes with the nearest reply, same person, that names people and
    has no photo of its own -- looking back ("names, then photo") or ahead
    ("photo, then names"), whichever pairs more of the thread's photos (a
    tie goes back). A thread with no photo-only reply is untouched."""
    lone = [i for i, m in enumerate(msgs) if _lone_photo(m, names_at[i])]
    if not lone:
        return {}
    lone_set = set(lone)

    def target(i: int, step: int) -> Optional[int]:
        j = i + step
        while 0 <= j < len(msgs) and j in lone_set:
            j += step
        if not (0 <= j < len(msgs)):
            return None
        m = msgs[j]
        if not names_at[j] or _images(m) or m.get("user") != msgs[i].get("user"):
            return None
        return j

    back = {i: target(i, -1) for i in lone}
    ahead = {i: target(i, +1) for i in lone}
    n_back = sum(1 for j in back.values() if j is not None)
    n_ahead = sum(1 for j in ahead.values() if j is not None)
    pick = back if n_back >= n_ahead else ahead
    return {i: j for i, j in pick.items() if j is not None}


def build(day: dt.date, *, sh=None, cl=None, cache: Optional[dict] = None,
          other_photos: bool = True) -> DayReport:
    """`other_photos` off = don't read every other office's thread for a
    missing photo (a run that only needs the ads)."""
    from automations.recruiting_report.fill import open_by_key
    if cache is not None and "_tabs" in cache:
        sh = sh or cache.get("_sh")
    if sh is None:
        from automations.ad_photo_threads import answers
        answers.ensure()              # the private tab (a test hands its own sh)
        sh = open_by_key(config.SHEET_ID)
    if cache is not None:
        cache["_sh"] = sh
    cl = cl or _client()

    tabs = read_tabs(sh, cache)
    have = set(tabs)
    sources = [s for s in config.SOURCES if s["tab"] in have]
    book = make_book(tabs, day)
    rep = DayReport(day=day, book=book)
    rep.missing_tabs = [s["label"] for s in config.SOURCES if s["tab"] not in have]

    for src in sources:
        todays = [Candidate(name=r[config.COL_NAME],
                            title_raw=r[config.COL_TITLE],
                            interviewer=r.get(config.COL_INTERVIEWER, ""),
                            qualify=r.get(config.COL_QUALIFY, ""),
                            stars=r.get(config.COL_STARS, ""),
                            source=src["label"],
                            slot_ts=r.get("_ts") or None,
                            from_appstream=bool(r.get("_appstream")),
                            alt_names=list(r.get("_alt") or []))
                  for r in tabs[src["tab"]]
                  if _parse_date(r[config.COL_DATE]) == day and r[config.COL_NAME]]
        rep.candidates += todays
        for c in todays:
            c.ad = book.resolve(c.title_raw)

        parent = find_thread(cl, src["thread_re"], day)
        if not parent:
            if todays:
                rep.missing_threads.append(src["label"])
                _print_day_posts(cl, day)
            continue

        msgs = day_replies(cl, parent)
        by_name = [c for c in todays if not c.slot_ts]
        loose = first_name_matches(msgs, by_name, book)
        names_at: List[List[Candidate]] = []
        for i, msg in enumerate(msgs):
            named = sorted(_full_named(msg, by_name) + loose.get(i, []),
                           key=lambda p: p[0])
            named = [c for _, c in named] + [c for c in todays if c.slot_ts == msg["ts"]]
            for c in named if not is_question(msg) else []:
                _add_note(c, msg.get("text", ""), book)
            for c in named:
                if c.ad is None:     # blank/unclear sheet title: try the Slack line
                    c.ad = ad_in_reply(msg.get("text") or "", c, book)
            names_at.append(named)
        lone_to = pair_lone_photos(msgs, names_at)
        extra: Dict[int, List[dict]] = {}
        for i, j in lone_to.items():
            extra.setdefault(j, []).extend(_images(msgs[i]))
        for i, msg in enumerate(msgs):
            if i in lone_to:
                continue             # its photo went with the names next to it
            named = names_at[i]
            imgs = _images(msg) + extra.get(i, [])
            if not imgs:
                continue
            if len(named) == 1:
                named[0].images += imgs
                named[0].reply_ts = msg["ts"]
            elif named and len(named) == len(imgs):
                for c, f in zip(named, imgs):
                    c.images.append(f)
                    c.reply_ts = msg["ts"]
            elif named:
                for c in named:
                    c.images += imgs
                    c.shared = True
                    c.reply_ts = msg["ts"]
            else:
                rep.unpaired.append({"source": src["label"],
                                     "names": [c.name for c in named],
                                     "images": imgs, "ts": msg["ts"],
                                     "text": msg.get("text", "")})

    add_unlisted(rep, tabs)
    if other_photos:
        photos_from_other_offices(cl, day, rep)
    from automations.ad_photo_threads import appstream_ads as _aa
    for c in rep.candidates:
        twin = config.NO_AD_SAME_PERSON.get(_aa.key(day, c.name))
        if c.ad is None and twin:
            c.already = f"same person as {twin}"
        elif c.ad is None:
            c.ad = answered_ad(c, day, book)
    for c in rep.candidates:
        if c.ad is None and not c.already and (not c.slot_ts or c.from_appstream):  # first names: too thin
            c.already = same_person_row(c, day, tabs, book)
    blank = [c for c in rep.candidates
             if c.ad is None and not c.already and lookup_ok(c)
             and (not c.slot_ts or c.from_appstream)]
    if blank:
        oids = {s["office_id"] for s in sources if s.get("office_id")}
        try:
            for c in blank:
                c.ad = call_list_ad(c, day, oids, book)
                if c.ad:
                    print(f"  ad from the Call List: {c.name} -> {c.ad}")
        except Exception as e:                # noqa: BLE001 -- never costs the post
            print(f"  call list ad lookup failed: {type(e).__name__}: {str(e)[:160]}")
        for c in blank:
            if c.ad is None:
                c.ad = appstream_ad(c, day, book)
    return rep


def answered_ad(c: Candidate, day: dt.date, book: TitleBook) -> Optional[str]:
    """The ad a person gave for `c` in the no-ad thread (config.NO_AD_ANSWERS)."""
    from automations.ad_photo_threads import appstream_ads
    ad = config.NO_AD_ANSWERS.get(appstream_ads.key(day, c.name))
    return book.resolve(ad) if ad else None


def appstream_ad(c: Candidate, day: dt.date, book: TitleBook,
                 found: Optional[Dict[str, str]] = None) -> Optional[str]:
    """The ad appstream_ads.py read off `c`'s AppStream record (kept in the
    state file), as an ad key. One ad per record, straight from Indeed's mail,
    so unlike the Call List it may start the ad's thread if it has none."""
    from automations.ad_photo_threads import appstream_ads
    if found is None:
        from automations.ad_photo_threads import post
        found = (post._load_state().get(config.LIVE_CHANNEL_ID) or {}).get("appstream_ads") or {}
    if appstream_ads.key(day, c.name) in config.APPSTREAM_AD_REJECTED:
        return None
    ad = found.get(appstream_ads.key(day, c.name))
    return book.resolve(ad) if ad else None
