"""Interviewer appearance check (Megan 2026-12-01).

Lucy looks at the interviewer on each day's 1st-round Zoom screenshots
(background, name on Zoom, presentation, professional look). When something
is off, Lucy posts in #interviewers-compliance (config.APPEARANCE_CHANNEL),
inside that office's own thread (Eve 12/2): "you may want to talk to
<interviewer> about their professional look" (Eve 12/1: not "appearance"), with what's off and the interviewer's own tile attached.

The criteria live in appearance_rules.md, plus the example pictures in
appearance_refs/ (good_*.png / bad_*.png). Camila supplies them, and Lucy
re-reads both on every run.

- When: 10:15 and 14:15 Central (the agent ticks every 15 min). As soon as the day's 1st
  Rounds thread has screenshots, each interviewer's first unchecked one is
  checked, and again whenever new ones are uploaded (Eve 12/2). Checked file
  ids are kept per office per day in the state (`_appearance_seen`). The model
  is the cropper's (crop.MODEL).
- An interviewer gets at most one warning per APPEARANCE_QUIET_DAYS (1 = a day).
- If the interviewer's tile can't be found (the label doesn't match, or their
  camera isn't on the shot), nothing is sent and the run log says so.
- Off until config.APPEARANCE_OFFICES names an office (Eve's OK after
  Camila's parameters). Test by hand: `--appearance --test-dm` posts in the
  same channel/thread and ignores the once-a-week lock.

Python 3.9-safe (runs on the mini).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.ad_photo_threads import collect, config, crop, post

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / "appearance_rules.md"
REFS_DIR = HERE / "appearance_refs"
CACHE_DIR = crop.REPO / "output" / "ad_photo_threads" / "appearance"
EVE = "U088E2KJEV8"

_SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "label_seen": {"type": "string"},
        "x0": {"type": "integer"}, "y0": {"type": "integer"},
        "x1": {"type": "integer"}, "y1": {"type": "integer"},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item": {"type": "string"},
                    "ok": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["item", "ok", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["found", "label_seen", "x0", "y0", "x1", "y1", "checks"],
    "additionalProperties": False,
}


def rules() -> str:
    """The criteria, without the <!-- notes --> meant for us."""
    text = RULES_PATH.read_text(encoding="utf-8")
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


# Seasonal official backgrounds: december_*.jpg are the approved Christmas
# versions (Eve 2026-12-03). They count as official ONLY in December; the rest
# of the year they are not even shown to the model, so a Christmas background
# in January gets flagged like any other non-official one.
SEASONAL = {"december": 12}


def refs(today: Optional[dt.date] = None) -> List[Tuple[str, bytes, str, str, str]]:
    """[(good|bad, bytes, media type, interviewer tile)] -- Camila's example
    pictures. File name: good_<n>_<Tile-Name>.png; the part after the number
    tells the model which tile is the interviewer (the candidate is also in
    the shot and is never judged). Optional "__why" at the end of the name
    (bad_5_EVA-HR__poor-lighting.png) says what the example is about."""
    out = []
    if REFS_DIR.is_dir():
        for p in sorted(REFS_DIR.iterdir()):
            kind = p.name.split("_", 1)[0].lower()
            mt = {".png": "image/png", ".jpg": "image/jpeg",
                  ".jpeg": "image/jpeg"}.get(p.suffix.lower())
            if kind in SEASONAL:
                if (today or dt.date.today()).month != SEASONAL[kind]:
                    continue
            if kind in ("good", "bad", "official", *SEASONAL) and mt:
                stem, _, why = p.stem.partition("__")
                parts = stem.split("_")
                who = (parts[-1] if len(parts) > 1 else "").replace("-", " ")
                out.append((kind, p.read_bytes(), mt, who,
                            why.replace("-", " ")))
    return out


def _system() -> str:
    return (
        "You review screenshots of group Zoom job interviews for a sales "
        "company. Each participant is a tile with their display name on it. "
        "You are told the INTERVIEWER's name. Find the interviewer's tile "
        "(match the name leniently: first or last name alone, a missing accent "
        "or a typo is fine; a host badge or the presenter position may help; "
        "if no tile carries their name but one has a generic label such as "
        "'Hiring Manager', 'HR', 'Recruiter', 'ARS ZOOM 5' or a room/computer "
        "name, or only a company name ('Peak Management, Inc.'), that tile IS "
        "the interviewer; 'Hiring Manager' or a company name is an OK name, "
        "the other generic labels are a problem under the name rule) "
        "and return its rectangle in pixels of the screenshot as given "
        "(x0,y0 top-left, x1,y1 bottom-right). Then check ONLY that tile "
        "against the rules below: one entry in `checks` per numbered rule, "
        "`item` = the rule's short name, `ok` = true unless you can clearly see "
        "a problem, `reason` = what you see, in a few plain English words. "
        "`label_seen` = the name exactly as written on the tile you picked. "
        "NEVER pick a tile just by its position: a tile with someone else's "
        "name is a CANDIDATE. "
        "If you can't tell which tile is the interviewer, set found=false and "
        "return no checks.\n\nRULES:\n" + rules())


def _ask(img: bytes, size: Tuple[int, int], interviewer: str, client=None,
         model: Optional[str] = None) -> dict:
    import anthropic
    if client is None:
        from automations.brand_audit import credentials
        client = credentials.anthropic_client()
    content: list = []
    for kind, data, mt, who, why in refs():
        if kind == "official":
            content += [
                {"type": "text", "text": "One of the OFFICIAL virtual "
                 "backgrounds (the interviewer's background must be one of "
                 "these; it may look cropped, zoomed or partly hidden behind "
                 "them):"},
                {"type": "image", "source": {"type": "base64", "media_type": mt,
                 "data": base64.standard_b64encode(data).decode("ascii")}}]
            continue
        if kind in SEASONAL:
            content += [
                {"type": "text", "text": "One of the OFFICIAL virtual "
                 "backgrounds, approved Christmas version (garland, tree, "
                 "gifts, lights added to an official office). It is fully "
                 "official and fine this month; Christmas decor is NOT a "
                 "problem (it may look cropped, zoomed or partly hidden):"},
                {"type": "image", "source": {"type": "base64", "media_type": mt,
                 "data": base64.standard_b64encode(data).decode("ascii")}}]
            continue
        tile = (f" (the interviewer is the tile labelled '{who}'; ignore the "
                "candidate)") if who and who != kind else ""
        if why:
            tile += f" -- why: {why}"
        content += [
            {"type": "text", "text": "Example of an interviewer who is "
             + ("FINE" if kind == "good" else "NOT fine") + tile + ":"},
            {"type": "image", "source": {"type": "base64", "media_type": mt,
             "data": base64.standard_b64encode(data).decode("ascii")}}]
    # Cache marker on the last example picture (Megan 2026-12-18, the AI cost):
    # the rules and Camila's ~29 example pictures are the same on every call,
    # so after the first check of a run they're billed at the cheap cached
    # price. What the model reads is unchanged, so the answers are too.
    if content:
        content[-1]["cache_control"] = {"type": "ephemeral"}
    w, h = size
    content += [
        {"type": "text", "text": "The screenshot to check:"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
         "data": base64.standard_b64encode(img).decode("ascii")}},
        {"type": "text", "text": f"Image size: {w} x {h} pixels.\n"
         f"Interviewer: {interviewer}"
         + ("\nThis interviewer's video is always MIRRORED: the logo and text "
            "on their wall read backwards (Verizon reads 'nozirev', often cut "
            "to a few letters such as 'vno'). Compare the background with the "
            "official ones flipped left to right."
            if _is_mirrored(interviewer) else "")}]
    # 16000, not 4000 (12/18): George's afternoon check died with "model
    # stopped: max_tokens", same as crop._ask on 9/30.
    resp = client.messages.create(
        model=model or crop.MODEL, max_tokens=16000, system=_system(),
        output_config={"format": {"type": "json_schema", "schema": _SCHEMA}},
        messages=[{"role": "user", "content": content}])
    if resp.stop_reason != "end_turn":
        raise RuntimeError(f"model stopped: {resp.stop_reason}")
    return json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))


def _rules_hash() -> str:
    h = hashlib.sha1(rules().encode())
    for kind, data, _, _who, _why in refs():
        h.update(kind.encode() + data)
    return h.hexdigest()[:10]


def _globe_as_hat(item: str, reason: str) -> bool:
    """The model keeps reading the blue-and-white AT&T globe of the official
    background, right behind the head, as a striped hat or headwrap (Ludmila,
    12/2, flagged twice after the rule said not to). A head-covering call
    described in the globe's colours/stripes is dropped (Eve 12/2)."""
    t = f"{item} {reason}".lower()
    covering = any(w in t for w in ("hat", "headwrap", "head wrap", "cap", "beanie",
                                     "turban", "scarf", "covered", "covering"))
    globe = "blue" in t or "stripe" in t or "globe" in t or "at&t" in t
    return covering and globe


def _official_room_as_other(item: str, reason: str) -> bool:
    """The official AT&T room IS a white wall with plants. The model called
    it "plain white wall with a plant, no AT&T logo" while the globe showed
    right above her head (Lucia, Nii 23275, 12/7). A background call that
    describes that room is dropped (Eve 12/7)."""
    t = f"{item} {reason}".lower()
    return ("background" in t and "white" in t and "wall" in t
            and any(w in t for w in ("plant", "window", "sofa", "couch")))


def _mirrored_logo(item: str, reason: str) -> bool:
    """A mirrored Zoom shows the official logo backwards, and the model reads
    it as "an unfamiliar logo / a generic branded room" (Nicole Paz, Joshua
    24119, 12/7; Camila 12/8: her Zoom is mirrored). A background call that
    only says the logo is unfamiliar, reversed or mirrored is dropped."""
    t = f"{item} {reason}".lower()
    return "background" in t and any(w in t for w in (
        "unfamiliar logo", "unrecognized logo", "unrecognised logo",
        "mirror", "reversed", "backwards", "flipped"))


def _is_mirrored(who: str) -> bool:
    """config.APPEARANCE_MIRRORED, however the sheet writes her: "Nicole",
    "Nicole Garcia", "Nicole Paz". The first name has to be there."""
    words = set(_norm(who).split())
    for name in config.APPEARANCE_MIRRORED:
        full = _norm(name).split()
        if full[0] in words and words <= set(full):
            return True
    return False


_NO_LOGO = re.compile(r"\b(no|without)\b[^,;.]*\blogo")
_REAL_ROOM = re.compile(r"\b(bed|bedroom|living room|kitchen|closet|couch|car|outside|outdoors)\b")


def _mirrored_person_logo(who: str, item: str, reason: str) -> bool:
    """For someone whose video is always mirrored, a background call about
    WHAT the logo on the wall says is dropped: "wall shows a 'vno' logo with
    red checkmark" was Verizon backwards (Nicole Garcia, 12/22). No logo at
    all, or a real room, is still a problem."""
    t = f"{item} {reason}".lower()
    return (_is_mirrored(who) and "background" in t and "logo" in t
            and not _NO_LOGO.search(t) and not _REAL_ROOM.search(t))


_GENERIC_TILE = re.compile(
    r"^(hr|recruit(er|ing)?|interviewer|host|ars\s*(zoom)?\s*\d*|"
    r"zoom(\s*user)?|meeting|room\s*\d*|.*\b(iphone|ipad|android|galaxy|pixel|"
    r"desktop|laptop|macbook|pc)\b.*|[\d\s()+-]+)$", re.I)


def _name_is_fine(item: str, label: str) -> bool:
    """A Zoom-name call is kept ONLY when the tile carries no name of its own
    (ARS ZOOM 5, a phone/computer, a number). "Hiring Manager" is fine
    (Camila 12/4). A real name on
    the tile is fine even if the sheet spells the interviewer differently
    (Eve 12/2: "Ludmila | Alphalete Marketing | HR" flagged against "Owner")."""
    if "name" not in item.lower():
        return False
    core = re.split(r"[|\-]", label or "")[0].strip()
    core = re.sub(r"\bhr\b", "", core, flags=re.I).strip()
    return bool(core) and not _GENERIC_TILE.match(core) and not _GENERIC_TILE.match(label.strip())


def _company(s: str) -> str:
    s = re.sub(r"\(.*?\)", " ", s or "")
    return " ".join(w for w in _norm(s).split() if w not in ("inc", "llc", "hr"))


def _is_company(label: str) -> bool:
    """The tile says only the name of one of OUR companies (any office's:
    interviewers rotate). Offices whose stream is the owner's own name don't
    count -- "Samuel Acay" on a tile is the owner, not Sharon."""
    lab = _company(label)
    owners = {_company(o.get("owner", "")) for o in config.OFFICES}
    names = {_company(n) for n in config.APPEARANCE_COMPANIES}
    names |= {_company(x.get("stream", "")) for o in config.OFFICES
              for x in o.get("sources") or []}
    return bool(lab) and lab in names - owners


def _nickname_hr(label: str, interviewer: str) -> bool:
    """"EVA HR" = Evangelina: the tile says HR and its name is the start of
    the interviewer's. The HR is needed: a plain "Eva" can be a candidate."""
    words = _norm(label).split()
    if "hr" not in words:
        return False
    return any(len(t) >= 3 and w.startswith(t)
               for t in words if t != "hr" for w in _norm(interviewer).split())


def _tile_is_theirs(label: str, interviewer: str) -> bool:
    """The tile the model picked must carry the interviewer's name (lenient:
    any word close enough, so typos/accents pass) or a generic label (Hiring
    Manager, HR, ARS ZOOM 5, ARS 24...), our company's name or a nickname
    with HR (Eve 12/29). A tile with another person's name is a
    candidate: Camila 12/4, Vincent's Angela -- Lucy flagged a candidate's
    tile as the interviewer."""
    import difflib
    lab = _norm(re.sub(r"\bhr\b", " ", label or "", flags=re.I))
    if not lab or _GENERIC_TILE.match(lab) or "hiring manager" in lab:
        return True
    if _is_company(label) or _nickname_hr(label, interviewer):
        return True
    words = [w for w in _norm(interviewer).split() if len(w) > 1]
    if not words:
        return True
    return any(difflib.SequenceMatcher(None, w, t).ratio() >= 0.75
               for w in words for t in lab.split())


# Sheet "interviewer" values that are not a person: nothing to look for.
_NOT_A_PERSON = {"owner", "n/a", "na", "-", "tbd", "none", "unknown"}


def _skip(name: str, owner: str = "") -> bool:
    """Not someone to check: a placeholder, or the office's OWNER by name
    (Eve 12/8: Drew Tepper interviewed in his own office and got flagged --
    the owner is never audited, same as a row that says "Owner"). Every word
    on the sheet has to be a word of the owner's name, so "Drew" and
    "Drew Tepper" skip but "Andrea" doesn't."""
    k = _norm(name)
    if not k or k in _NOT_A_PERSON:
        return True
    own = set(_norm(owner).split())
    return bool(own) and set(k.split()) <= own


def check_shot(data: bytes, interviewer: str, file_id: str = "", client=None,
               use_cache: bool = True) -> dict:
    """{"found", "label_seen", "problems": [(item, reason)], "tile": PNG bytes}.
    Cached per (screenshot, interviewer, rules), so new criteria re-check."""
    from PIL import Image
    # "names2": bump when what counts as the interviewer's tile changes, or a
    # cached "not found" outlives the fix.
    key = hashlib.sha1(f"names2|{file_id}|{_norm(interviewer)}|{_rules_hash()}"
                       .encode()).hexdigest()[:16]
    jp, tp = CACHE_DIR / f"{key}.json", CACHE_DIR / f"{key}.png"
    if use_cache and file_id and jp.exists():
        got = json.loads(jp.read_text(encoding="utf-8"))
        got["tile"] = tp.read_bytes() if tp.exists() else b""
        return got
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    scale = min(1.0, crop.MAX_EDGE / max(img.size))
    small = img if scale >= 1.0 else img.resize(
        (round(img.width * scale), round(img.height * scale)))
    buf = io.BytesIO()
    small.save(buf, "PNG")
    raw = _ask(buf.getvalue(), small.size, interviewer, client)
    got = {"found": bool(raw.get("found")), "label_seen": raw.get("label_seen", ""),
           "problems": [(c.get("item", ""), c.get("reason", ""))
                        for c in raw.get("checks") or [] if not c.get("ok", True)
                        and not _globe_as_hat(c.get("item", ""), c.get("reason", ""))
                        and not _official_room_as_other(c.get("item", ""), c.get("reason", ""))
                        and not _mirrored_logo(c.get("item", ""), c.get("reason", ""))
                        and not _mirrored_person_logo(interviewer, c.get("item", ""), c.get("reason", ""))
                        and not _name_is_fine(c.get("item", ""), raw.get("label_seen", ""))]}
    if got["found"] and not _tile_is_theirs(got["label_seen"], interviewer):
        print(f"  appearance: tile {got['label_seen']!r} is not {interviewer!r}: skipped")
        got["found"] = False
    tile = b""
    box = crop._box(raw, small.width, small.height) if got["found"] else None
    if box:
        out = io.BytesIO()
        img.crop(tuple(round(v / scale) for v in box)).save(out, "PNG")
        tile = out.getvalue()
    if not got["found"]:
        got["problems"] = []
    if file_id and use_cache:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(got), encoding="utf-8")
        if tile:
            tp.write_bytes(tile)
    got["tile"] = tile
    return got


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z ]", " ", s.lower()).split())


def first_shots(rep: collect.DayReport, owner: str = "") -> Dict[str, dict]:
    """{interviewer as the sheet spells it: first Slack file of their day}.
    Interviewers spelled differently on the sheet ("Candela" / "candela ")
    count as one person."""
    out: Dict[str, dict] = {}
    seen = set()
    for c in rep.candidates:
        k = _norm(c.interviewer)
        if _skip(c.interviewer, owner) or k in seen or not c.images:
            continue
        seen.add(k)
        out[c.interviewer.strip()] = c.images[0]
    return out


def new_shots(rep: collect.DayReport, seen_ids, owner: str = "") -> Dict[str, dict]:
    """{interviewer: their first Slack file of the day NOT checked yet}. The
    live run checks one new screenshot per interviewer per tick, so a fresh
    upload to the 1st Rounds thread gets looked at on the next tick."""
    out: Dict[str, dict] = {}
    for c in rep.candidates:
        k = c.interviewer.strip()
        if _skip(k, owner) or any(_norm(k) == _norm(w) for w in out):
            continue
        f = next((i for i in c.images if i.get("id") not in seen_ids), None)
        if f:
            out[k] = f
    return out


def every_shot(rep: collect.DayReport, owner: str = "") -> List[Tuple[str, dict]]:
    """[(interviewer, Slack file)] for ALL the day's screenshots: a day
    checked again by hand after a failure (12/18, George)."""
    return [(c.interviewer.strip(), f) for c in rep.candidates
            if not _skip(c.interviewer, owner) for f in c.images]


def block(day: dt.date, flagged: List[Tuple[str, dict]], ok: List[str]) -> str:
    """The day header, posted ONCE a day per thread (Eve 12/2): ruled date +
    how many to talk to. A later check that day adds its interviewers right
    under it, no header, no "update N" (Eve 12/3: one fluid list a day)."""
    rule = "━━━━━━━━━━━━━━━━━━━━"
    head = f":calendar: *{day.strftime('%A').upper()} {day.month}/{day.day}*"
    n = len(flagged)
    lines = [rule, head, rule,
             f":warning: {n} interviewer{'s' if n != 1 else ''} to talk to "
             "about their professional look", ""]
    return "\n".join(lines).rstrip()


def item(i: int, who: str, got: dict, day: dt.date) -> str:
    """One interviewer = one message under the day header, with ONLY their
    photo, so the picture sits right under its text (Eve 12/2: two photos
    side by side were hard to follow)."""
    label = got.get("label_seen", "")
    line = f"*{i}. {who}*  ·  _{day.month}/{day.day}_"
    # Eve 12/2: a correct Zoom name is just a check; a wrong one a cross + it.
    bad_name = any("name" in k.lower() for k, _ in got["problems"])
    if bad_name:
        line += f"  ·  Zoom name: :x: _\"{label}\"_" if label else "  ·  Zoom name: :x:"
    else:
        line += "  ·  Zoom name: :white_check_mark:"
    return "\n".join([line] + [f"> *{k}:* {r}" for k, r in got["problems"]])


def message(owner: str, interviewer: str, day: dt.date,
            problems: List[Tuple[str, str]], label: str = "") -> str:
    """One interviewer alone (the --dm preview and the logs)."""
    got = {"problems": problems, "label_seen": label}
    return block(day, [(interviewer, got)], []) + "\n" + item(1, interviewer, got, day)


# ---- once a week per interviewer --------------------------------------------
def _warned(state: dict, office: str, who: str) -> Optional[dt.date]:
    d = state.get("_appearance", {}).get(office, {}).get(_norm(who))
    return dt.date.fromisoformat(d) if d else None


def _quiet(state: dict, office: str, who: str, day: dt.date) -> bool:
    last = _warned(state, office, who)
    return bool(last and (day - last).days < config.APPEARANCE_QUIET_DAYS)


def _office_ids(o: dict) -> str:
    return ", ".join(s["office_id"] for s in o.get("sources", []) if s.get("office_id"))


def _thread(cl, o: dict, day: dt.date) -> str:
    """The office's thread for `day`'s week in #interviewers-compliance, like
    the Indeed ad threads: one per office per week, "... WE 12.6" (Eve 12/2).
    Its opening message tags Perla + Camila; the warnings inside never tag.
    The new week's thread is pinned and last week's unpinned.
    Inside, each check of a day is ONE block (block()), like the ad threads."""
    monday = day - dt.timedelta(days=day.weekday())
    key = f"{o['key']}|{monday.isoformat()}"
    state = post._load_state()
    threads = state.setdefault("_appearance_threads", {})
    if key in threads:
        return threads[key]
    ids = _office_ids(o)
    we = monday + dt.timedelta(days=6)
    head = (f":office: *{o['owner']}" + (f" - {ids}" if ids else "")
            + f" - interviewer professional look WE {we.month}.{we.day}*"
            + "".join(f" <@{u}>" for u in config.APPEARANCE_TAG))
    ts = cl.chat_postMessage(channel=config.APPEARANCE_CHANNEL, text=head,
                             unfurl_links=False)["ts"]
    # The new week's thread is pinned, the office's older ones unpinned (they
    # stay in the channel) -- Eve 12/2. A pin error never costs the warning.
    for k, old_ts in threads.items():
        if k.split("|")[0] == o["key"] and k != key:
            post._pin(cl, config.APPEARANCE_CHANNEL, old_ts, add=False)
    err = post._pin(cl, config.APPEARANCE_CHANNEL, ts, add=True)
    if err:
        print(f"  appearance: pin failed: {err}")
    state = post._load_state()
    t = state.setdefault("_appearance_threads", {})
    t[key] = ts
    for k in sorted(t)[:-60]:              # keep ~a year of office-weeks
        del t[k]
    post._save_state(state)
    return ts


def _already_listed(thread: str, day: dt.date, adding: int) -> int:
    """How many interviewers this thread already listed that day (0 = the
    day's header still has to go out); counts `adding` in for next time, so
    a later check keeps numbering 3., 4., ... under the same day."""
    key = f"{thread}|{day.isoformat()}"
    state = post._load_state()
    listed = state.setdefault("_appearance_listed", {})
    before = listed.get(key, 0)
    listed[key] = before + adding
    for k in list(listed)[:-200]:
        del listed[k]
    post._save_state(state)
    return before


def _posted_key(o: dict, who: str, day: dt.date) -> str:
    return f"{o['key']}|{day.isoformat()}|{_norm(who)}"


def _posted(state: dict, o: dict, who: str, day: dt.date) -> bool:
    """Already in the channel for that day: an interviewer is never posted
    twice for the SAME day, test runs included (Eve 12/2: Valentina went up
    twice). Another day is posted again -- it shows the look still isn't
    fixed."""
    return _posted_key(o, who, day) in state.get("_appearance_posted", [])


def _mark_posted(o: dict, who: str, day: dt.date, rules=()) -> None:
    state = post._load_state()
    done = state.setdefault("_appearance_posted", [])
    done.append(_posted_key(o, who, day))
    del done[:-500]
    said = state.setdefault("_appearance_said", {})
    k = _posted_key(o, who, day)
    said[k] = sorted(set(said.get(k, [])) | set(rules))
    for old in list(said)[:-500]:
        del said[old]
    post._save_state(state)


# The model names the same rule differently from shot to shot ("Skin
# coverage", "Not too much skin"), so each problem is folded into one of the
# 8 rules of appearance_rules.md before comparing (Eve 12/8).
_RULE_WORDS = (
    ("name", ("name",)),
    ("background", ("background", "backdrop", "virtual")),
    ("lighting", ("light", "lit ", "bright", "exposure")),
    ("skin", ("skin", "shoulder", "strap", "cleavage", "chest", "neckline", "cover")),
    ("hair", ("hair", "hat", "cap", "ponytail")),
    ("face", ("face", "makeup", "make-up", "groom")),
    ("clothes", ("cloth", "outfit", "attire", "pattern", "print", "dress", "shirt")),
    ("framing", ("fram", "center", "centre", "posture", "position", "camera")),
)


def _rule(item: str) -> str:
    t = f" {_norm(item)} "
    for rule, words in _RULE_WORDS:
        if any(w in t for w in words):
            return rule
    return _norm(item)


def _exempt(who: str) -> set:
    """Rules config.APPEARANCE_EXEMPT says are never posted for this
    interviewer. The sheet may write just her first name ("Emilia"): every
    word the sheet gives must be in the exempt full name."""
    words = set(_norm(who).split())
    if not words:
        return set()
    for name, rules in config.APPEARANCE_EXEMPT.items():
        if words <= set(_norm(name).split()):
            return set(rules)
    return set()


def _said(state: dict, o: dict, who: str, day: dt.date) -> set:
    """The rules this interviewer was already warned about that day, or that a
    ✅ said were fine (Eve 12/8): a later shot that day is posted only for a
    NEW problem (she changed background at her 2nd interview), never again for
    the same one. "*" = the whole day is cleared."""
    k = _posted_key(o, who, day)
    said = state.get("_appearance_said", {})
    out = set(said.get(k, []))
    if k not in said and k in state.get("_appearance_posted", []):
        out.add("*")                      # posted before rules were kept
    ok = state.get("_appearance_ok", {})
    if isinstance(ok, list):              # first 12/8 version: whole day
        out |= {"*"} if k in ok else set()
    else:
        out |= set(ok.get(k, []))
    if k in config.APPEARANCE_CLEARED:
        out.add("*")
    return out


def redo_day(o: dict, day: dt.date, cl=None) -> int:
    """Take `day`'s posts out of the office's week thread so the day can be
    posted again in the current format (Eve 12/2: "edit today's post"). Only
    Lucy's own replies for that day: the old date line, the old one-per-
    interviewer warnings "(Owner, M/D)" and the new day blocks. Then forgets
    that the day was posted. Returns how many messages were deleted."""
    cl = cl or collect._client()
    monday = day - dt.timedelta(days=day.weekday())
    state = post._load_state()
    thread = state.get("_appearance_threads", {}).get(f"{o['key']}|{monday.isoformat()}")
    if not thread:
        return 0
    me = cl.auth_test()["user_id"]
    md = f"{day.month}/{day.day}"
    marks = (f"*{day:%A} {md}*", f"{day.strftime('%A').upper()} {md}*",
             f"({o['owner']}, {md})", f"·  _{md}_")
    gone, cursor = 0, None
    while True:
        page = cl.conversations_replies(channel=config.APPEARANCE_CHANNEL, ts=thread,
                                        cursor=cursor, limit=200)
        for m in page.get("messages", []):
            if m.get("ts") == thread or m.get("user") != me:
                continue
            if any(k in (m.get("text") or "") for k in marks):
                cl.chat_delete(channel=config.APPEARANCE_CHANNEL, ts=m["ts"])
                gone += 1
        cursor = (page.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    state = post._load_state()
    pre = f"{o['key']}|{day.isoformat()}|"
    state["_appearance_posted"] = [k for k in state.get("_appearance_posted", [])
                                   if not k.startswith(pre)]
    for k in [k for k in state.get("_appearance_said", {}) if k.startswith(pre)]:
        del state["_appearance_said"][k]    # a ✅ (_appearance_ok) stays
    state.get("_appearance_blocks", {}).pop(f"{thread}|{day.isoformat()}", None)
    state.get("_appearance_listed", {}).pop(f"{thread}|{day.isoformat()}", None)
    post._save_state(state)
    return gone


_ITEM = re.compile(r"\*(\d+)\. (.+?)\*\s+·\s+_(\d{1,2})/(\d{1,2})_")
_PROBLEM = re.compile(r"^>\s*\*(.+?):\*", re.M)


def _items_with_rules(text: str) -> List[Tuple[str, int, int, set]]:
    """[(name, month, day, rules flagged)] of each warning in a message (an old
    message can hold two)."""
    hits = list(_ITEM.finditer(text))
    out = []
    for n, h in enumerate(hits):
        part = text[h.start():hits[n + 1].start() if n + 1 < len(hits) else len(text)]
        rules = {_rule(p) for p in _PROBLEM.findall(part)}
        if "Zoom name: :x:" in part:
            rules.add("name")
        out.append((h.group(2), int(h.group(3)), int(h.group(4)), rules or {"*"}))
    return out


def _approved(m: dict) -> bool:
    for rx in m.get("reactions") or []:
        if rx.get("name") in config.APPEARANCE_OK_EMOJI and any(
                u in config.APPEARANCE_APPROVERS for u in rx.get("users") or []):
            return True
    return False


def _had_warnings(thread: str) -> bool:
    """Lucy posted at least one day's block in this thread (`_appearance_listed`)."""
    listed = post._load_state().get("_appearance_listed", {})
    return any(k.startswith(f"{thread}|") and n for k, n in listed.items())


def _forget_thread(key: str, thread: str) -> None:
    state = post._load_state()
    if state.get("_appearance_threads", {}).get(key) == thread:
        del state["_appearance_threads"][key]
    listed = state.get("_appearance_listed", {})
    for k in [k for k in listed if k.startswith(f"{thread}|")]:
        del listed[k]
    post._save_state(state)


def _header_text(day: dt.date, n: int) -> str:
    return block(day, [None] * n, [])


def unpin_old_weeks(cl=None, today: Optional[dt.date] = None) -> List[str]:
    """Eve 12/9: every office's thread from a past week gets unpinned, even if
    the office has no warning this week. _thread() only unpinned when it
    opened the new week's thread, so Frank/Omar/Vincent's WE 12.6 stayed
    pinned. Each old thread is tried once (state `_appearance_unpinned`)."""
    today = today or dt.date.today()
    monday = (today - dt.timedelta(days=today.weekday())).isoformat()
    state = post._load_state()
    done = set(state.get("_appearance_unpinned", []))
    old = {k: ts for k, ts in state.get("_appearance_threads", {}).items()
           if k.split("|")[-1] < monday and ts not in done}
    if not old:
        return []
    cl = cl or collect._client()
    out = []
    for k, ts in old.items():
        err = post._pin(cl, config.APPEARANCE_CHANNEL, ts, add=False)
        if err:
            print(f"  appearance: unpin {k} failed: {err}")
            continue
        out.append(k)
        done.add(ts)
    state = post._load_state()
    state["_appearance_unpinned"] = sorted(done)[-200:]
    post._save_state(state)
    return out


def sweep_ok(cl=None, today: Optional[dt.date] = None) -> List[str]:
    """Eve 12/8: a ✅ (by APPEARANCE_APPROVERS) on one of Lucy's warnings in
    #interviewers-compliance = that interviewer is fine. Lucy deletes the
    message from the thread, remembers "office|day|name" + the rules that
    message flagged in state (`_appearance_ok`), so the SAME problem is never
    posted again that day (a --redo-day included) but a new one is, and fixes the day header's count; no warnings left that day =
    the header goes too. Looks at the last two weeks' threads. Returns the
    keys it cleared."""
    cl = cl or collect._client()
    today = today or dt.date.today()
    oldest = (today - dt.timedelta(days=today.weekday() + 7)).isoformat()
    threads = {k: ts for k, ts in post._load_state().get("_appearance_threads", {}).items()
               if k.split("|")[-1] >= oldest}
    if not threads:
        return []
    me = cl.auth_test()["user_id"]
    cleared: List[str] = []
    ok_rules: Dict[str, set] = {}
    for key, thread in threads.items():
        office, monday = key.split("|")[0], dt.date.fromisoformat(key.split("|")[-1])
        week = {(d.month, d.day): d for d in (monday + dt.timedelta(days=i) for i in range(7))}
        msgs, cursor = [], None
        try:
            while True:
                page = cl.conversations_replies(channel=config.APPEARANCE_CHANNEL, ts=thread,
                                                cursor=cursor, limit=200)
                msgs += page.get("messages", [])
                cursor = (page.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
        except Exception as e:                # noqa: BLE001 -- 12/9: one bad thread
            # (deleted/unreadable) stopped every other office's ✅ from clearing.
            err = getattr(getattr(e, "response", None), "data", None) or {}
            code = err.get("error") if isinstance(err, dict) else None
            print(f"  appearance: ok-sweep skipped {key} ({thread}): {code} {type(e).__name__}")
            if code == "thread_not_found":     # deleted by hand (Drew 12/7): forget
                state = post._load_state()     # it, so the next warning opens a new one
                if state.get("_appearance_threads", {}).get(key) == thread:
                    del state["_appearance_threads"][key]
                    post._save_state(state)
            continue
        mine = [m for m in msgs if m.get("ts") != thread and m.get("user") == me]
        touched = set()
        for m in mine:
            items = _ITEM.findall(m.get("text") or "")
            if not items or not _approved(m):
                continue
            cl.chat_delete(channel=config.APPEARANCE_CHANNEL, ts=m["ts"])
            m["_gone"] = True
            for who, mo, da, rules in _items_with_rules(m.get("text") or ""):
                day = week.get((mo, da))
                if not day:
                    continue
                k = f"{office}|{day.isoformat()}|{_norm(who)}"
                cleared.append(k)
                ok_rules.setdefault(k, set()).update(rules)
                touched.add(day)
            print(f"  appearance: ok-reaction cleared {[w for _, w, _, _ in items]} ({office})")
        for day in touched:
            left = sum(1 for m in mine if not m.get("_gone")
                       for _, _, mo, da in _ITEM.findall(m.get("text") or "")
                       if (int(mo), int(da)) == (day.month, day.day))
            mark = f"{day.strftime('%A').upper()} {day.month}/{day.day}*"
            for m in mine:
                t = m.get("text") or ""
                # Only a header-only message (from 12/8 on); an older one that
                # also carries warnings was either deleted above or is left be.
                if m.get("_gone") or mark not in t or _ITEM.search(t):
                    continue
                if left:
                    cl.chat_update(channel=config.APPEARANCE_CHANNEL, ts=m["ts"],
                                   text=_header_text(day, left))
                else:
                    cl.chat_delete(channel=config.APPEARANCE_CHANNEL, ts=m["ts"])
                    m["_gone"] = True
        # Eve 12/16: nothing left inside the thread (no warning, no header, no
        # one's reply) = the thread itself goes too. Only a thread that once
        # had warnings (cleared now, or listed in state): a brand-new opener
        # is never touched. Forgotten in state, so a later warning that week
        # opens (and pins) a new one.
        left_in_thread = [m for m in msgs if m.get("ts") != thread and not m.get("_gone")]
        if not left_in_thread and (touched or _had_warnings(thread)):
            try:
                cl.chat_delete(channel=config.APPEARANCE_CHANNEL, ts=thread)
            except Exception as e:            # noqa: BLE001 -- the ✅s already cleared
                print(f"  appearance: empty thread {key} not deleted: {type(e).__name__}")
                continue
            _forget_thread(key, thread)
            print(f"  appearance: empty thread deleted ({key})")
    if cleared:
        state = post._load_state()
        ok = state.get("_appearance_ok")
        if not isinstance(ok, dict):          # first 12/8 version kept a list
            ok = {k: ["*"] for k in (ok or [])}
        for k, rules in ok_rules.items():
            ok[k] = sorted(set(ok.get(k, [])) | rules)
        for old in list(ok)[:-500]:
            del ok[old]
        state["_appearance_ok"] = ok
        post._save_state(state)
    return cleared


class ReadFailed(RuntimeError):
    """The office's sheet or Slack threads couldn't be read: nothing was
    checked and nothing was posted, so the same slot can safely run again."""


def run(o: dict, day: dt.date, *, to: Optional[str] = None, cl=None,
        rep: Optional[collect.DayReport] = None, check=None,
        download=None, preview_to: Optional[List[str]] = None,
        all_shots: bool = False) -> Dict[str, object]:
    """Check `day` for office `o`. to=None: print only (dry run).
    to="live": into the office's thread in #interviewers-compliance
    (config.APPEARANCE_CHANNEL), and the once-a-week lock is set.
    to="test": same place, no lock (a test run by hand).
    to="preview": a DM to `preview_to` only, no lock.
    all_shots: every screenshot of the day, not one per interviewer.
    A screenshot that can't be checked goes to counts["failed"] and the rest
    of the office carries on."""
    check = check or check_shot
    if download is None:
        from automations.sara_down.run import _download_image as download
    cl = cl or collect._client()
    config.use(o)
    if rep is None:
        try:
            rep = collect.build(day, cl=cl)
        except Exception as e:                # noqa: BLE001
            raise ReadFailed(f"couldn't read the day's interviews "
                             f"({type(e).__name__}: {str(e)[:120]})") from e
    state = post._load_state()
    counts = {"interviewers": 0, "checked": 0, "not_found": 0, "warned": 0,
              "quiet": 0, "ok": 0, "failed": [],
              # For the tick's "something's off" DM to Eve (12/8): screenshots
              # in Slack but no sheet rows for the day = the reader is blind.
              "rows": len(rep.candidates),
              "shots": (sum(len(c.images) for c in rep.candidates)
                        + sum(len(u.get("images") or []) for u in rep.unpaired))}
    where = thread = None
    flagged: List[Tuple[str, dict]] = []
    ok_names: List[str] = []
    seen_key = f"{o['key']}|{day.isoformat()}"
    seen = set(state.get("_appearance_seen", {}).get(seen_key, []))
    shots = (new_shots(rep, seen, o.get("owner", "")) if to == "live"
             else first_shots(rep, o.get("owner", "")))
    todo = every_shot(rep, o.get("owner", "")) if all_shots else list(shots.items())
    for who, f in todo:
        counts["interviewers"] += 1
        # Eve 12/8: the same interviewer the same day is checked again on a
        # later shot, but only a NEW problem gets posted (below, by rule).
        said = _said(state, o, who, day) if to in ("live", "test") else set()
        if "*" in said:
            counts["quiet"] += 1
            continue
        # One bad screenshot used to kill the whole office, and the warnings
        # already found in that pass were lost with it (George 12/18). It is
        # not marked as seen, so the day's next slot tries it again.
        try:
            data, _ = download(f)
            got = check(data, who, f.get("id", ""))
        except Exception as e:                # noqa: BLE001
            counts["failed"].append((who, f"{type(e).__name__}: {str(e)[:150]}"))
            print(f"  appearance: {who}: check FAILED on {f.get('id', '')}: "
                  f"{type(e).__name__}: {str(e)[:300]}")
            continue
        counts["checked"] += 1
        if to == "live":
            state = post._load_state()
            all_seen = state.setdefault("_appearance_seen", {})
            for k in [k for k in all_seen if k.split("|")[-1] < (day - dt.timedelta(days=7)).isoformat()]:
                del all_seen[k]
            all_seen.setdefault(seen_key, []).append(f.get("id", ""))
            post._save_state(state)
        if not got["found"]:
            counts["not_found"] += 1
            print(f"  appearance: {who!r} not found on {f.get('id', '')} "
                  f"(label seen: {got.get('label_seen') or '-'})")
            continue
        if _posted_key(o, who, day) in config.APPEARANCE_CLEARED:
            got = dict(got, problems=[])
        said = _said(post._load_state(), o, who, day) if to in ("live", "test") else set()
        said = said | _exempt(who)
        mine = next((g for w, g in flagged if _norm(w) == _norm(who)), None)
        if mine:                              # flagged on an earlier shot of this run
            said = said | {_rule(k) for k, _ in mine["problems"]}
        new = [(k, r) for k, r in got["problems"] if _rule(k) not in said]
        if got["problems"] and not new:
            counts["quiet"] += 1
            print(f"  appearance: {who}: same as already posted/cleared today")
            continue
        got = dict(got, problems=new)
        if not got["problems"]:
            counts["ok"] += 1
            ok_names.append(who)
            print(f"  appearance: {who}: OK")
            continue
        # Not the message itself: its bullet killed a Windows console once.
        print(f"  appearance: {who}: WARN - " + "; ".join(i for i, _ in got['problems']))
        if mine:
            mine["problems"] = mine["problems"] + new
        else:
            flagged.append((who, got))
    counts["warned"] = len(flagged)
    if not to or not flagged:
        return counts
    if to == "preview":
        where = cl.conversations_open(users=",".join(preview_to or []))["channel"]["id"]
        before = 0
    else:
        where, thread = config.APPEARANCE_CHANNEL, _thread(cl, o, day)
        before = _already_listed(thread, day, len(flagged))
    extra = {"thread_ts": thread} if thread else {}
    # The day header is its own message, then ONE interviewer (one photo) per
    # message (Eve 12/8): a ✅ on a message then clears exactly one person
    # (sweep_ok), and the header's count can follow.
    head_ts = None
    if not before:
        head_ts = cl.chat_postMessage(channel=where, text=block(day, flagged, ok_names),
                                      unfurl_links=False, **extra).get("ts")
    sent = 0
    try:
        for i, (w, g) in enumerate(flagged, before + 1):
            text = item(i, w, g, day)
            if g.get("tile"):
                post.upload_with_retry(cl, channel=where, initial_comment=text,
                                       file_uploads=[{"content": g["tile"],
                                                      "filename": f"{w}.png"}], **extra)
            else:
                cl.chat_postMessage(channel=where, text=text, unfurl_links=False, **extra)
            sent += 1
    except Exception:
        # Eve 12/22 (Jairo 12/21): the header went out, the warning under it
        # timed out, and the thread sat there saying "1 interviewer" with
        # nobody below. Never leave a header that promises more than landed.
        _undo_unsent(cl, where, thread, day, head_ts, before, sent)
        for who, g in flagged[:sent]:
            if thread:
                _mark_posted(o, who, day, {_rule(k) for k, _ in g["problems"]})
        raise
    for who, g in flagged:
        if thread:
            _mark_posted(o, who, day, {_rule(k) for k, _ in g["problems"]})
        if to == "live":
            state = post._load_state()
            state.setdefault("_appearance", {}).setdefault(o["key"], {})[
                _norm(who)] = day.isoformat()
            post._save_state(state)
    return counts


def _undo_unsent(cl, where: str, thread: Optional[str], day: dt.date,
                 head_ts: Optional[str], before: int, sent: int) -> None:
    """A warning failed to post: take back what it promised. Nothing of the
    day landed -> the header this run posted is deleted. Some landed -> the
    header's count is set to what did. The day's listed count drops back so
    the next check numbers (and posts a header) correctly. Its own failures
    are printed, never raised: the original error is the one that matters."""
    if thread:
        key = f"{thread}|{day.isoformat()}"
        state = post._load_state()
        listed = state.setdefault("_appearance_listed", {})
        if before + sent:
            listed[key] = before + sent
        else:
            listed.pop(key, None)
        post._save_state(state)
    if not head_ts:
        return
    try:
        if sent:
            cl.chat_update(channel=where, ts=head_ts, text=_header_text(day, sent))
        else:
            cl.chat_delete(channel=where, ts=head_ts)
            print(f"  appearance: warning didn't post, empty day header deleted ({day})")
    except Exception as e:  # noqa: BLE001
        print(f"  appearance: couldn't fix the day header {head_ts}: "
              f"{type(e).__name__}: {str(e)[:160]}")


ALERT_TO = "U088E2KJEV8"   # Eve (resources/owner-slack-ids.md)


def reminder_due(now: dt.datetime) -> bool:
    """Eve's daily nudge (Eve 12/8): True once per weekday, on the first tick
    between APPEARANCE_REMINDER_CT and APPEARANCE_REMINDER_UNTIL_CT (Central).
    Marks the day as sent in state, so a second tick that day says False."""
    from zoneinfo import ZoneInfo
    ct = ZoneInfo("America/Chicago")
    now_ct = now.astimezone(ct) if now.tzinfo else now.replace(tzinfo=ct)
    if now_ct.weekday() not in config.POST_WEEKDAYS:
        return False
    hm = (now_ct.hour, now_ct.minute)
    if not (config.APPEARANCE_REMINDER_CT <= hm < config.APPEARANCE_REMINDER_UNTIL_CT):
        return False
    state = post._load_state()
    day = now_ct.date().isoformat()
    if state.get("_appearance_reminder") == day:
        return False
    state["_appearance_reminder"] = day
    post._save_state(state)
    return True


def tick_alert(ran: Dict[str, Dict[str, object]], errors: List[Tuple[str, str]]) -> str:
    """Eve 12/8 ("la próxima mandame un aviso"): the slot's DM to Eve when the
    check broke -- an office errored, or Slack had the day's screenshots but
    NO office read a single sheet row (12/8: the ARS web's ISO dates left all
    33 offices at 0 and nothing said so). '' = all fine, no DM."""
    lines = []
    shots = sum(int(c.get("shots") or 0) for c in ran.values())
    rows = sum(int(c.get("rows") or 0) for c in ran.values())
    if ran and shots and not rows:
        lines.append(f"• Read 0 interviewers in all {len(ran)} offices, but Slack has "
                     f"{shots} 1st-round screenshots today. The sheet rows aren't being read.")
    for key, c in ran.items():
        for who, err in c.get("failed") or []:
            lines.append(f"• {key}, {who}: {err} (the rest of the office was checked)")
    for key, err in errors:
        lines.append(f"• {key}: {err}")
    if not lines:
        return ""
    return (":warning: *Interviewer look check (#interviewers-compliance) didn't run "
            "right*\n" + "\n".join(lines))


# Rafael 12/28: Slack timed out reading his thread at 14:15, the slot was
# already marked as done, and his afternoon was never checked. A slot that
# fails while READING is given back this many times (the next 15-min ticks);
# only when they all fail does Eve get the alert.
READ_RETRIES = 2


def if_due(o: dict, now: dt.datetime) -> Optional[Dict[str, object]]:
    """At 10:15 and 14:15 Central (APPEARANCE_SLOTS_CT, Eve 12/2): as
    soon as the day's 1st Rounds thread has screenshots, each interviewer's
    newest unchecked one is checked, and again whenever new ones are uploaded.
    An interviewer gets at most one warning a day (APPEARANCE_QUIET_DAYS).
    Nothing (and no API cost) unless the office is on."""
    if not config.appearance_on(o["key"]):
        return None
    if now.weekday() not in config.POST_WEEKDAYS:
        return None
    # Twice a day at fixed Central times (Eve 12/2: 10:15 and 14:15 CT). The
    # agent ticks every 15 min; each slot runs once, on the first tick after it.
    from zoneinfo import ZoneInfo
    ct = ZoneInfo("America/Chicago")
    now_ct = now.astimezone(ct) if now.tzinfo else now.replace(tzinfo=ct)
    due = [f"{h:02d}:{m:02d}" for h, m in config.APPEARANCE_SLOTS_CT
           if (now_ct.hour, now_ct.minute) >= (h, m)]
    if not due:
        return None
    mark = f"{now_ct.date().isoformat()} {due[-1]}"
    state = post._load_state()
    if state.get("_appearance_slot", {}).get(o["key"]) == mark:
        return None
    state.setdefault("_appearance_slot", {})[o["key"]] = mark
    post._save_state(state)
    try:
        return run(o, now_ct.date(), to="live")
    except ReadFailed as e:
        state = post._load_state()
        tries = state.setdefault("_appearance_read_tries", {})
        last = tries.get(o["key"]) or {}
        n = (last.get("n", 0) if last.get("slot") == mark else 0) + 1
        tries[o["key"]] = {"slot": mark, "n": n}
        if n <= READ_RETRIES:
            state.get("_appearance_slot", {}).pop(o["key"], None)
        post._save_state(state)
        if n > READ_RETRIES:
            raise
        print(f"  appearance: {o['key']}: {e}; trying again on the next tick "
              f"({n}/{READ_RETRIES})")
        return None
