"""Lucy 5: "What They Tell Lucy" -- what people say to or about her in the last
7 days, across Slack, texts and email (Megan 2026-12-30: "I want all responses
to lucy showing especially the negative ones so we can correct anything needed").

READ ONLY: nothing here answers, posts, marks read or sends.

Texts take two steps, because macOS lets one program on Lucy 1 read Messages:
deploy/sales_text_read_chat.py writes the group lines naming Lucy to a file, and
Lucy 1's screen job (send_texts) puts a name and an office on each and passes
them to Lucy 5 on the control workbook. Phone numbers never leave Lucy 1.

Only groups and channels tied to an office show up, so the staff and owners'
chats never do."""
import datetime as dt
import html
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[2]
CACHE = REPO / "output" / "lucy_screens" / "replies.json"
SENT = REPO / "output" / "lucy_screens" / "replies_sent.json"
PEOPLE = REPO / "output" / "lucy_screens" / "replies_people.json"
MENTIONS = Path.home() / ".config" / "recruiting-report" / "lucy_mentions.json"
CLEARED = Path.home() / ".config" / "recruiting-report" / "lucy_replies_cleared.json"
# Megan went through every complaint up to here ("we can mark all of these as
# good", 2027-01-02): Cy's 6:54 PM one was the last. Anything later still shows.
REVIEWED = dt.datetime(2027, 1, 1, 18, 55).timestamp()
TAB = "Lucy Replies"
DAYS = 7
MAX_TEXT = 300      # longer is somebody's essay that mentions her, not a reply to her
MAX_ROWS = 400
TEXTS_EVERY, SLACK_EVERY, MAIL_EVERY = 300, 900, 900
THREAD_DAYS = 2     # how far back Lucy's own posts are checked for thread replies
THREAD_GAP = 1.5    # seconds between threads opened
MAX_THREADS = 60    # a pass; only the first one, reading a whole week, comes near it
MAIL_SUBJECTS = ("Daily Knocks", "Daily Metrics", "Org Bulletin", "Override Bulletin",
                 "Captainship Report")
# A sales chat with no sign-up row of its own.
GROUP_OFFICE = {"alphaleteateamchat": "Rafael Hidalgo"}

_TEAM = re.compile(r"hidalgo|sobrino", re.I)     # Raf, Megan, Eve
LUCY = re.compile(r"\blucy\b", re.I)
_BULLETIN = re.compile(r"TEAM KNOCKS|\b(TRACKER|BONUS) (JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)")
FIX = re.compile(
    r"updat|\bdown\b|glitch|wrong|slow|where|off today|wake|not true|drunk|lazy|catch up|hurry|"
    r"choke|\bno (put|working)|not working|broken|incorrect|missing|only (tracking|showing)|ahead|"
    r"(?:ain|did|has|does)n?.?t (?:post|count|show)|sleep|picks and|fix this|shut your|\bis off\b|:\(|not rn|poos|trippin|misspell|get off", re.I)
LOVE = re.compile(
    r"thank|finally|tell them|accountable|cookin|agree|animal|killer|top 5|juicy|\bhi lucy|hey lucy|love|"
    r"just fine|🔥|day off|loca|good job|great", re.I)
_NEVER_LOVE = re.compile(r"slow|updat|wrong|not working", re.I)
_EMOJI = {"smiling_imp": "😈", "people_hugging": "🫂", "fire": "🔥", "joy": "😂", "sob": "😭",
          "heart": "❤️", "pray": "🙏", "100": "💯", "rolling_on_the_floor_laughing": "🤣",
          "eyes": "👀", "skull": "💀", "raised_hands": "🙌", "clap": "👏", "+1": "👍", "-1": "👎"}


def _ten(s: str) -> str:
    return re.sub(r"\D", "", s or "")[-10:]


def _plain(s: str) -> str:
    return re.sub(r"\W", "", s or "").lower()


def tidy(text: str) -> str:
    """The words as typed, minus Slack's codes and anybody's phone number."""
    t = html.unescape(text or "").replace("\ufffc", "")
    t = re.sub(r"<(?:https?|mailto|tel):[^>|]*\|([^>]*)>", r"\1", t)
    t = re.sub(r"<[@#!][^>|]*\|([^>]*)>", r"\1", t)
    t = re.sub(r"<[^>]*>", "", t)
    t = re.sub(r":([\w+\-]+):", lambda m: _EMOJI.get(m.group(1), "") if not m.group(1).isdigit()
               or m.group(1) == "100" else m.group(0), t)
    t = re.sub(r"\+?\d?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}\b", "(phone number)", t)
    return " ".join(t.split())


def group_of(text: str) -> str:
    if LOVE.search(text) and not _NEVER_LOVE.search(text):
        return "love"
    return "fix" if FIX.search(text) else "talk"


# --- Lucy 1: name and place the texts, pass them on ---------------------------
def group_owner(guid: str, name: str, handles: List[str], groups: List[tuple]) -> str:
    """The one office a text group belongs to, or "" when it can't be told.
    groups = [(owner, approved group dict)]. Several offices have an "A Players",
    so the group itself decides, then its people; a bare name only when alone."""
    here = {_ten(h) for h in handles}
    found = set()
    for owner, g in groups:
        same = _plain(g.get("group")) == _plain(name)
        need = {_ten(h) for h in g.get("require_handles") or []}
        if g.get("chat_guid"):
            hit = g["chat_guid"][-8:] == guid[-8:] or (same and bool(need) and need <= here)
        elif need:
            hit = same and need <= here
        else:
            hit = same
        if hit:
            found.add(owner)
    if len(found) == 1:
        return found.pop()
    return "" if found else GROUP_OFFICE.get(_plain(name), "")


def place_texts(got: dict, groups: List[tuple], people: Dict[str, str]) -> List[dict]:
    out = []
    for m in got.get("messages", []):
        chat = got.get("groups", {}).get(m["guid"]) or {}
        icd = group_owner(m["guid"], chat.get("name", ""), chat.get("handles", []), groups)
        if icd:
            out.append({"kind": "text", "where": chat.get("name", ""), "icd": icd,
                        "who": people.get(_ten(m["phone"]), ""), "ts": m["ts"], "text": tidy(m["text"])})
    return out


def _people(now: float) -> Dict[str, str]:
    """{phone: name} from the reception contacts, read once a day."""
    try:
        last = json.loads(PEOPLE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last and now - last["at"] < 86400:
        return last["people"]
    try:
        from automations.applicant_contacts import contacts as K
        from automations.second_round_contacts import contacts as C
        last = {"at": now, "people": dict(K.existing_index(C.service("alphaletereception"))[0])}
        _save(PEOPLE, last)
    except Exception as e:  # noqa: BLE001 -- a name is a nicety; the text still shows
        print(f"contacts read failed: {type(e).__name__}: {str(e)[:120]}")
    return last.get("people", {})


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _ws():
    from automations.day_orchestrator.control_books import HEARTBEAT_BOOK
    from automations.recruiting_report.fill import open_by_key
    import gspread
    book = open_by_key(HEARTBEAT_BOOK)
    try:
        return book.worksheet(TAB)
    except gspread.WorksheetNotFound:
        return book.add_worksheet(TAB, rows=MAX_ROWS + 1, cols=1)


def send_texts(now: Optional[float] = None) -> None:
    """Lucy 1 only: once per fresh read of Messages."""
    now = now or time.time()
    got = json.loads(MENTIONS.read_text(encoding="utf-8"))
    try:
        if json.loads(SENT.read_text(encoding="utf-8"))["at"] == got["at"]:
            return
    except (OSError, ValueError, KeyError):
        pass
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import post as P
    groups = [(o.owner, g) for k, gs in P.approved_texts().items() for o in [O.get(k)] if o for g in gs]
    if not groups:
        raise RuntimeError("no approved text groups came back")
    rows = place_texts(got, groups, _people(now))[:MAX_ROWS]
    cells = [[json.dumps({"at": got["at"]})]] + [[json.dumps(r, ensure_ascii=False)] for r in rows]
    cells += [[""]] * (MAX_ROWS + 1 - len(cells))
    _ws().update(cells, f"A1:A{MAX_ROWS + 1}", value_input_option="RAW")
    _save(SENT, {"at": got["at"], "rows": len(rows)})


# --- Lucy 5: read all three ----------------------------------------------------
def read_texts(now: float, since: float) -> tuple:
    vals = [v for v in _ws().col_values(1) if v]
    if not vals:
        raise RuntimeError("no texts have come over from Lucy 1")
    return [json.loads(v) for v in vals[1:]], json.loads(vals[0])["at"]


def read_slack(now: float, since: float) -> tuple:
    """Lines naming Lucy in the offices' live channels, and every reply in the
    threads under her own posts. `since` = the last good read, so a normal pass
    opens only the threads where a person has replied since. Threads are opened
    one at a time, slowly: Slack's limit is shared with everything Lucy posts."""
    from concurrent.futures import ThreadPoolExecutor

    from automations.icd_alerts import gap_callouts as G
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import post as P
    from automations.shared import slack_metrics_post as smp
    c = smp._client()
    me = c.auth_test()["user_id"]
    rooms = {x.id: O.get(k).owner for k, cs in P.approved_channels().items()
             if cs and O.is_enrolled(k) for x in cs}
    if not rooms:
        raise RuntimeError("no approved channels came back")
    oldest = min(since - 3600, now - THREAD_DAYS * 86400)

    threads, seen = [], []

    def room(item):
        ch, owner = item
        found, cur = [], None
        try:
            for _ in range(10):
                r = c.conversations_history(channel=ch, oldest=str(oldest), limit=200,
                                            **({"cursor": cur} if cur else {}))
                seen.append(len(r["messages"]))
                for m in r["messages"]:
                    if not G._is_ours(m, me):
                        if m.get("user") and LUCY.search(m.get("text") or ""):
                            found.append((ch, owner, m))
                        continue
                    # Other bots post here too: "They STILL misspelled my last name"
                    # was said to Everforward's own bot, not to Lucy (12/30).
                    if m.get("user") == me and float(m.get("latest_reply") or 0) > since - 600:
                        threads.append((ch, owner, m))
                cur = (r.get("response_metadata") or {}).get("next_cursor")
                if not cur:
                    break
        except Exception as e:  # noqa: BLE001 -- one room she was removed from
            print(f"replies: a channel was skipped: {type(e).__name__}")
            return found, 1
        return found, 0

    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(room, rooms.items()))
    if sum(bad for _, bad in got) > len(rooms) / 2:
        raise RuntimeError("most channels could not be read")
    if not sum(seen):    # these channels are never silent for two days
        raise RuntimeError("every channel came back empty")
    lines = [x for found, _ in got for x in found]
    # Lucy fills most of her threads herself; only a person's reply is worth opening.
    threads = [x for x in threads if set(x[2].get("reply_users") or []) - {me}]
    print(f"replies: {len(threads)} Slack threads to open")
    for ch, owner, m in sorted(threads, key=lambda x: x[2]["ts"], reverse=True)[:MAX_THREADS]:
        time.sleep(THREAD_GAP)
        for x in c.conversations_replies(channel=ch, ts=m["ts"], limit=100)["messages"][1:]:
            if x.get("user") and not G._is_ours(x, me):
                lines.append((ch, owner, x))
    names, where, out = {}, {}, []
    for ch, owner, m in lines:
        text = tidy(m.get("text") or "")
        if not text or _BULLETIN.search(text):
            continue
        if m["user"] not in names:
            names[m["user"]] = c.users_info(user=m["user"])["user"].get("real_name") or ""
        if ch not in where:
            where[ch] = "#" + c.conversations_info(channel=ch)["channel"]["name"]
        out.append({"kind": "Slack", "where": where[ch], "icd": owner, "who": names[m["user"]],
                    "ts": float(m["ts"]), "text": text})
    return out, now


def mail_words(body: str) -> str:
    """What the person typed, without the report quoted under it."""
    return " ".join(re.split(r"\n\s*(?:On .{5,200}wrote:|From: |_____|>)", body, maxsplit=1,
                             flags=re.S)[0].split())


def read_mail(now: float, since: float) -> tuple:
    """Replies to the reports Lucy emails. The rest of that inbox (badging,
    payroll, Sara+) is private and never looked at."""
    import email
    import imaplib
    from email.header import decode_header, make_header
    from email.utils import parseaddr, parsedate_to_datetime

    from automations.shared import email_ingest as EI
    out, answered = [], {}
    box = imaplib.IMAP4_SSL(EI.IMAP_HOST, timeout=30)
    try:
        box.login(EI.ACCOUNT, EI._app_password())
        box.select('"[Gmail]/All Mail"', readonly=True)
        for subj in MAIL_SUBJECTS:
            _, d = box.search(None, "X-GM-RAW",
                              '"newer_than:%dd -from:me subject:re subject:\\"%s\\""' % (DAYS, subj))
            for i in d[0].split():
                _, r = box.fetch(i, "(X-GM-THRID BODY.PEEK[]<0.40000>)")
                m = email.message_from_bytes(r[0][1])
                thread = re.search(rb"X-GM-THRID (\d+)", r[0][0]).group(1).decode()
                at = parsedate_to_datetime(m["Date"]).timestamp()
                who = parseaddr(str(make_header(decode_header(m["From"]))))[0]
                if _TEAM.search(who):
                    answered[thread] = max(at, answered.get(thread, 0))
                    continue
                part = next((x for x in m.walk() if x.get_content_type() == "text/plain"), None)
                if part is None:
                    continue
                t = mail_words(part.get_payload(decode=True).decode(
                    part.get_content_charset() or "utf8", "ignore"))
                if not t or "reacted via Gmail" in t:
                    continue
                out.append({"kind": "email", "where": subj, "icd": who, "who": who,
                            "ts": at, "text": tidy(t), "thread": thread})
    finally:
        try:
            box.logout()
        except Exception:  # noqa: BLE001
            pass
    for x in out:
        x["answered"] = answered.get(x.pop("thread"), 0) > x["ts"]
    return out, now


SOURCES = (("texts", TEXTS_EVERY, read_texts), ("Slack", SLACK_EVERY, read_slack),
           ("email", MAIL_EVERY, read_mail))


def collect(now: float, sources=SOURCES) -> dict:
    """{source: {"at", "tried", "rows"}}. A read that fails keeps what was there
    and its time; the page says so."""
    try:
        have = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        have = {}
    start = now - DAYS * 86400
    for name, every, read in sources:
        was = have.get(name) or {"at": 0, "tried": 0, "rows": []}
        if now - was["tried"] < every:
            continue
        was["tried"] = now
        try:
            rows, at = read(now, max(was["at"], start))
            # Slack's pass is only what moved; the other two are the whole week.
            both = was["rows"] + rows if name == "Slack" else rows
            seen = {(r["ts"], r["where"], r["who"]): r for r in both if r["ts"] >= start}
            was.update(at=at, rows=list(seen.values()))
        except Exception as e:  # noqa: BLE001
            print(f"replies: {name} read failed: {type(e).__name__}: {str(e)[:120]}")
        have[name] = was
    _save(CACHE, have)
    return have


# --- clearing what has been reviewed ---------------------------------------------
def _id(r: dict) -> str:
    return f"{r['ts']}|{r['where']}|{r['who']}"


def _cleared() -> set:
    try:
        return set(json.loads(CLEARED.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def clear(now: float) -> int:
    """Take everything now in Needs a Look off the page (Megan 2026-12-30:
    "clear them all"). By name, not by time, so a complaint nobody has seen yet
    is never cleared with them. Run it on the Lucy that shows the page:
    python -m automations.lucy_screens.replies --clear"""
    have = json.loads(CACHE.read_text(encoding="utf-8"))
    rows = [r for s in have.values() for r in s["rows"] if r["ts"] >= now - DAYS * 86400]
    done = _cleared()
    new = {_id(r) for r in rows if _needs_look(r)} - done
    CLEARED.parent.mkdir(parents=True, exist_ok=True)
    _save(CLEARED, sorted((done & {_id(r) for r in rows}) | new))
    return len(new)


def _needs_look(r: dict) -> bool:
    # Raf, Megan or Eve already wrote back: nothing left to look at.
    return bool(r["text"]) and len(r["text"]) <= MAX_TEXT and group_of(r["text"]) == "fix" and not r.get("answered")


# --- the page ------------------------------------------------------------------
_CSS = """#stage>h1{font-size:58px;top:10px}#stage>h1 .hny{font-size:18px}
.w{position:absolute;left:24px;right:24px;top:122px;bottom:40px;display:flex;gap:16px}
.p{background:#fffdfa;border-radius:22px;overflow:hidden;box-sizing:border-box;display:flex;flex-direction:column;color:#4a372d;min-width:0;flex:none}
.p h2{margin:0;padding:0 20px 0 24px;height:78px;flex:none;display:flex;align-items:center;justify-content:space-between;gap:20px;color:#fffdfa;font:400 40px/1 Didot,"Bodoni 72",Georgia,serif;white-space:nowrap}
.p h2 b{font:700 30px/48px "Avenir Next",Avenir,Helvetica,sans-serif;min-width:48px;padding:0 12px;box-sizing:border-box;border-radius:24px;background:#fffdfa;text-align:center}
.l{flex:1;min-height:0;margin:14px 14px 8px;column-gap:12px;column-fill:auto;overflow:hidden}
.c{break-inside:avoid;border-radius:12px;padding:.36em .65em .4em;margin-bottom:10px}
.c p{margin:0;line-height:1.16;font-weight:700;overflow-wrap:anywhere}
.c small{display:block;font-size:.72em;line-height:1.25;margin-top:.16em;font-weight:500}
.fix h2{background:#c4122f}.fix h2 b{color:#c4122f}.fix .c{background:#fbdcdf;color:#6d0c1c}
.love h2{background:#2f7a3d}.love h2 b{color:#2f7a3d}.love .c{background:#d8eed8;color:#1f4a2f}
.talk h2{background:#8a6a2a}.talk h2 b{color:#8a6a2a}.talk .c{background:#f6ead0;color:#4f3c17}
.none{font-size:26px;margin:8px 6px}.note{bottom:6px;font-size:20px}"""

# Needs a Look is always the widest single column with the biggest words, and
# its title always has room (Megan 2027-01-02: "too mushed"). It grows to two
# columns on a bad week; the other two share what is left, in smaller type.
_FIT = """<script>(function(){var P=[].slice.call(document.querySelectorAll(".p")),W=1872,G=16;
function size(i,w,c,hi,lo){var p=P[i],l=p.querySelector(".l");p.style.width=w+"px";l.style.columnCount=c;
for(var f=hi;f>=lo;f-=.5){l.style.fontSize=f+"px";
if(l.scrollHeight<=l.clientHeight+1&&l.scrollWidth<=l.clientWidth+1)return f}return 0}
function most(i,w,cs,hi,lo){var b=0,n=cs[0];cs.forEach(function(c){var f=size(i,w,c,hi,lo);if(f>b){b=f;n=c}});
if(b)size(i,w,n,b,b);return b}
var a=450;if(!size(0,a,1,28,20)){a=800;if(!size(0,a,2,26,13))size(0,a,2,13,13)}
function rest(){var best=0,at=0;[340,600].forEach(function(b){var t=W-a-b-2*G;
var f=Math.min(most(1,b,b>400?[2]:[1],22,13),most(2,t,[1,2,3,4,5],22,13));if(f>best){best=f;at=b}});
if(!best)return false;most(1,at,at>400?[2]:[1],22,13);most(2,W-a-at-2*G,[1,2,3,4,5],22,13);return true}
var n=0,t=document.querySelector(".note");
while(!rest()){var c=document.querySelectorAll(".talk .c");if(!c.length)c=document.querySelectorAll(".love .c");
if(!c.length)break;c[c.length-1].remove();n++}
if(n)t.append(" \\u00b7 "+n+" older ones don't fit")})()</script>"""


def _card(r: dict) -> str:
    d = dt.datetime.fromtimestamp(r["ts"])
    e = html.escape
    text = re.sub(r"[*](\S[^*]*)[*]", r"\1", r["text"])     # Slack's bold marks
    who = re.sub(r" \(\w+\)", "", r["who"]).strip(" .")
    who = who.title() if who.islower() else who
    said = f"<b>{e(who)}</b> &middot; " if who else ""
    office = "" if _plain(who) == _plain(r["icd"]) else f"{e(r['icd'])}\u2019s office &middot; "
    where = " ".join(re.sub(r"[^\w#\-\s&]", "", r["where"]).split())
    when = f"{d:%a}&nbsp;{d.hour % 12 or 12}:{d:%M}"
    return (f'<div class="c"><p>{e(text)}</p><small>{said}{office}{r["kind"]} {e(where)} '
            f'&middot; {when}</small></div>')


def page(have: Optional[dict], now: float) -> str:
    from automations.lucy_screens import new_year as ny
    have = have or {}
    rows = [r for s in have.values() for r in s["rows"]
            if r["ts"] >= now - DAYS * 86400 and r["text"] and len(r["text"]) <= MAX_TEXT]
    rows.sort(key=lambda r: -r["ts"])
    sorted_ = {"fix": [], "love": [], "talk": []}
    done = _cleared()
    for r in rows:
        if _needs_look(r) and (_id(r) in done or r["ts"] < REVIEWED):
            continue
        kind = group_of(r["text"])
        sorted_["talk" if kind == "fix" and not _needs_look(r) else kind].append(_card(r))
    read = any(s["at"] for s in have.values())
    none = "Nothing this week" if read else "Can\u2019t read the replies right now"
    body = f'<h1>{ny.hny(now)}What They Tell Lucy</h1><div class="w">'
    for key, title in (("fix", "Needs a Look"), ("love", "Lucy Love"), ("talk", "Just Talking")):
        cards = sorted_[key]
        count = f"<b>{len(cards)}</b>" if read else ""
        body += (f'<div class="p {key}"><h2><span>{title}</span>{count}</h2><div class="l">'
                 + ("".join(cards) or f'<p class="none">{"All clear" if key == "fix" and read else none}</p>') + "</div></div>")
    late = [f"{n} not read since {ny.clock_text(s['at'])}" if s["at"] else f"{n} can\u2019t be read"
            for n, s in have.items() if now - s["at"] > 3600]
    note = " &middot; ".join([f"last {DAYS} days, newest first"] + late) + ny.stopped(now)
    return ny.shell("What They Tell Lucy", body + f'</div><div class="note">{note}</div>' + _FIT,
                    _CSS, behind=ny.greenery(now=now), now=now)


if __name__ == "__main__":
    import sys
    if "--clear" in sys.argv:
        print(f"cleared {clear(time.time())} from Needs a Look")
