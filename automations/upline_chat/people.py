"""Who gets an upline chat this Tuesday, and every number that goes in it.

READ-ONLY. Three sources, all already read by other reports:

  * WHO      -- the 'New Starts/Raf' box on this week's 'Sales Board WE <m.d>'
               tab (apex_new_starts.board -- one parser for that box), Tuesday
               Roll Call = Here / Hwk1C (green) or Late (yellow).
  * NEW START'S NUMBER -- the OBCL Phone column ("All in One Local Office -
               Raf": the week's dated 'D2D OBCL <m.d>' tab, the rolling
               'D2D OBCL', 'OBCL - Funnel 2 (Tiff)', 'OBCL - Funnel 3
               (Maria)'). That column IS the new start's own number (Megan
               2026-08-23) -- it is built from the ApplicantStream record Raf
               means by "the individual that started ... and we marked yes".
  * TRAINER'S NUMBER -- the box's Trainers column, looked up in the leader
               phone overlay (leaders.json spellings) and in
               alphaletereception@'s Google Contacts by EXACT full name.
               Exactly one number across both = sure; anything else = not
               sure, and the group is told instead (Megan 2026-12-05).

Nothing is guessed: a person with no number, or two different numbers, is
reported by name and gets no chat. A wrong number puts a stranger in a group
with six managers; a missing one costs a manual add.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from automations.upline_chat import config as C

# Same rolling/funnel tabs the OBCL sweep keeps current, by gid -- they get
# renamed, the gid stays (obcl_ov_sweep.config.OV_BG_OTHER_TABS).
OBCL_EXTRA_TAB_GIDS = (344988760, 1607107784, 1397494961)


def _fold(s) -> str:
    return " ".join(str(s or "").replace("\xa0", " ").split()).lower()


def last10(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else d


def e164(raw: str) -> Optional[str]:
    from automations.swag_welcome.roster import normalize_phone
    out, _ = normalize_phone(raw)
    return out


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

_PAREN = re.compile(r"\(([^)]*)\)")


def strip_parens(name: str) -> str:
    """'Khalil Lofton (NC) (Wk 2)' -> 'Khalil Lofton'."""
    return " ".join(_PAREN.sub(" ", name or "").split())


def nickname(name: str) -> str:
    """'Katelin (Katie) Harvey' -> 'Katie'. Only a ONE-word name in brackets
    counts: '(NC)', '(Wk 2)' are tags, not names."""
    for inner in _PAREN.findall(name or ""):
        inner = inner.strip()
        if inner and " " not in inner and inner.upper() not in ("NC",) \
                and not inner[0].isdigit():
            return inner
    return ""


def chat_first(name: str) -> str:
    """The name the chat is titled with: the nickname they go by, else the
    first word. 'Donnell (Donney) Allen' -> 'Donney'."""
    nick = nickname(name)
    if nick:
        return nick
    parts = strip_parens(name).split()
    return parts[0] if parts else ""


def chat_names(names: List[str]) -> Dict[str, str]:
    """{board name: chat name}. Two new starts sharing a first name in one
    week (this week had two Daniels, two Seans, two Addisons) get their last
    initial, so nobody has to open a chat to know which Daniel it is."""
    firsts = {n: chat_first(n) for n in names}
    count: Dict[str, int] = {}
    for f in firsts.values():
        count[f.lower()] = count.get(f.lower(), 0) + 1
    out = {}
    for n, f in firsts.items():
        label = f
        if count[f.lower()] > 1:
            parts = strip_parens(n).split()
            if len(parts) > 1:
                label = "{} {}".format(f, parts[-1][0].upper())
        out[n] = C.CHAT_NAME.format(first=label)
    return out


def upline_for(trainer: str) -> Optional[str]:
    """The upline label a Trainers cell names ('Bas', 'AL'), or None."""
    want = {_fold(strip_parens(trainer))}
    nick = nickname(trainer)
    if nick:
        want.add(_fold(nick))
    for label, aliases in C.UPLINES:
        if want & set(aliases) or _fold(label) in want:
            return label
    return None


# --------------------------------------------------------------------------
# Numbers
# --------------------------------------------------------------------------

class MissingUplines(RuntimeError):
    pass


def load_upline_phones(path=None) -> Dict[str, str]:
    """{label: +1...} for all six uplines. Raises if any is missing: a group
    without one of them is exactly the manual fix this exists to remove, and
    nobody can add a member to an iMessage group from a script afterwards."""
    path = path or C.PHONES_PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise MissingUplines(
            "No upline number file at {} -- it ships to {} with "
            "set_cred_file upline-chat-phones.".format(path, C.MACHINE))
    out, missing = {}, []
    for label, _aliases in C.UPLINES:
        num = e164(str(raw.get(label) or ""))
        if num:
            out[label] = num
        else:
            missing.append(label)
    if missing:
        raise MissingUplines("No number for {} in {}".format(
            ", ".join(missing), path.name))
    return out


def obcl_phones(week_monday: dt.date, log=print) -> Dict[str, Set[str]]:
    """{'first|last' key: {+1...}} off this week's OBCL tabs."""
    from automations.apex_new_starts import obcl as AO
    from automations.blueink_docs import config as BC
    from automations.blueink_docs import roster as R
    from automations.recruiting_report.fill import open_by_key
    from automations.shared import obcl_tabs

    wb = open_by_key(BC.SHEET_ID)
    sheets = wb.worksheets()
    dated = obcl_tabs.in_week([w.title for w in sheets], week_monday)
    if not dated:
        # No %-m: Windows strftime has no '-' flag [[cross-platform]].
        log("  (no dated 'D2D OBCL' tab in the week of {}/{} -- reading the "
            "rolling and funnel tabs only)".format(week_monday.month,
                                                   week_monday.day))
    out: Dict[str, Set[str]] = {}
    for ws in sheets:
        if ws.title != dated and ws.id not in OBCL_EXTRA_TAB_GIDS:
            continue
        for p in R.parse_tab(ws.get_all_values(), ws.title):
            num = e164(p.phone)
            if num:
                out.setdefault(AO._key(p.first, p.last), set()).add(num)
    return out


def new_start_phone(name: str, book: Dict[str, Set[str]]
                    ) -> Tuple[Optional[str], str]:
    """(number, '') or (None, why). Tries the name as written, then without
    the bracketed nickname, then with the nickname as the first name."""
    from automations.apex_new_starts import obcl as AO
    tries = []
    plain = strip_parens(name)
    tries.append(AO.split_name(plain))
    nick = nickname(name)
    if nick:
        _f, last = AO.split_name(plain)
        tries.append((nick, last))
    nums: Set[str] = set()
    for first, last in tries:
        nums |= book.get(AO._key(first, last), set())
    if len(nums) == 1:
        return next(iter(nums)), ""
    if not nums:
        return None, "not on this week's OBCL with a phone number"
    return None, "two different numbers on the OBCL ({})".format(
        ", ".join(sorted(nums)))


@dataclass
class TrainerBook:
    """Trainer name -> numbers, from every source that stores leader numbers."""
    leaders: Dict[str, Set[str]] = field(default_factory=dict)
    contacts: Dict[str, str] = field(default_factory=dict)
    contacts_error: str = ""


def trainer_book(trainer_names: List[str], log=print) -> TrainerBook:
    from automations.new_start_followup import roster as roster_mod
    book = TrainerBook()
    try:
        ros = roster_mod.load()
        phones = roster_mod.load_phones()
        for leader in ros.leaders:
            num = e164(phones.get(leader.slack_id) or "")
            if not num:
                continue
            for key in leader.keys():
                book.leaders.setdefault(key, set()).add(num)
    except Exception as exc:  # noqa: BLE001
        log("  (leader phone list unreadable: {})".format(str(exc)[:120]))
    # Contacts: FULL names only. A one-word cell ('Pranish') is too thin to
    # call a contact match "sure" -- that one has to come from leaders.json.
    wanted = sorted({n for t in trainer_names for n in _trainer_variants(t)
                     if len(n.split()) >= 2})
    if wanted:
        try:
            from automations.new_start_followup import contacts_google as CG
            book.contacts = {k: v for k, v in CG.numbers_for(wanted).items()}
        except Exception as exc:  # noqa: BLE001
            book.contacts_error = str(exc).splitlines()[0][:160]
            log("  (reception Contacts unreadable: {})".format(
                book.contacts_error))
    return book


def _trainer_variants(trainer: str) -> List[str]:
    plain = strip_parens(trainer)
    out = [plain] if plain else []
    nick = nickname(trainer)
    if nick and plain:
        parts = plain.split()
        if len(parts) > 1:
            out.append("{} {}".format(nick, parts[-1]))
    return out


def trainer_phone(trainer: str, book: TrainerBook) -> Optional[str]:
    """The trainer's number only when every source that knows them agrees."""
    from automations.new_start_followup import roster as roster_mod
    nums: Set[str] = set()
    for variant in _trainer_variants(trainer):
        nums |= book.leaders.get(roster_mod._norm(variant), set())
        if variant in book.contacts:
            nums.add(book.contacts[variant])
    return next(iter(nums)) if len(nums) == 1 else None


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------

@dataclass
class Chat:
    name: str                     # as the board writes it
    row: int
    tab: str
    tuesday: str
    chat_name: str = ""
    phone: Optional[str] = None
    trainer: str = ""             # the board's Trainers cell, as written
    trainer_status: str = ""      # upline / added / unsure / blank
    trainer_phone: Optional[str] = None
    recipients: List[str] = field(default_factory=list)
    skip: str = ""                # "" = make it

    @property
    def first(self) -> str:
        return chat_first(self.name)

    def notes(self) -> List[str]:
        """Messages that go in after the welcome, in order."""
        if self.trainer_status == "unsure":
            return [C.TRAINER_UNSURE.format(trainer=strip_parens(self.trainer))]
        if self.trainer_status == "blank":
            return [C.TRAINER_BLANK]
        return []


def plan(people, uplines: Dict[str, str], book_obcl: Dict[str, Set[str]],
         book_trainers: TrainerBook) -> List[Chat]:
    """One Chat per person in the box. Everyone comes back, the skipped ones
    with a reason, so the run can name every person it did not make a chat
    for."""
    out: List[Chat] = []
    for p in people:
        tue = (p.roll.get(C.TUESDAY) or "").strip()
        c = Chat(name=p.name, row=p.row, tab=p.tab, tuesday=tue,
                 trainer=(p.trainer or "").strip())
        out.append(c)
        early = [v for d, v in p.roll.items() if d <= C.TUESDAY]
        if any("terminat" in _fold(v) or _fold(v) == "t" for v in early):
            c.skip = "terminated"
            continue
        if _fold(tue) not in C.HERE_MARKS:
            c.skip = ("Tuesday is blank" if not tue
                      else "Tuesday says {!r}".format(tue))
            continue
        c.phone, why = new_start_phone(p.name, book_obcl)
        if not c.phone:
            c.skip = why
            continue
        if not c.trainer:
            c.trainer_status = "blank"
        elif upline_for(c.trainer):
            c.trainer_status = "upline"
        else:
            c.trainer_phone = trainer_phone(c.trainer, book_trainers)
            c.trainer_status = "added" if c.trainer_phone else "unsure"
        seen, recips = set(), []
        for num in list(uplines.values()) + [c.phone, c.trainer_phone]:
            if num and last10(num) not in seen:
                seen.add(last10(num))
                recips.append(num)
        c.recipients = recips
    names = chat_names([c.name for c in out if not c.skip])
    for c in out:
        if not c.skip:
            c.chat_name = names[c.name]
    return out
