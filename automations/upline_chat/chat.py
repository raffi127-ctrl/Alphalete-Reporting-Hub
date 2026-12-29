"""Open, name and leave one upline chat in Lucy 1's Messages.

THREE STEPS, three different tools, because Messages' AppleScript can do
almost none of this (pair_chat.py has the full story):

  1. OPEN   -- the "Alphalete Group Text" Shortcut (already built and proven on
               Lucy 1 for the Saturday Raf+leader groups). Its Send Message
               action is the only scriptable multi-recipient send on macOS;
               sending the first message is what creates the group.
  2. NAME   -- Messages' `chat` class has `name` read-only (Messages.sdef:
               access="r"), so the rename is UI clicks through System Events:
               select the conversation, Conversation > Show Details, the
               name button, type, Return. Then READ the chat's name back
               through AppleScript -- a rename is only "done" when Messages
               itself says the chat is called that.
  3. LEAVE  -- the same details panel's "Leave this Conversation" (Raf: "Lucy
               can remove herself right afterwards"). Best effort: Lucy staying
               in a chat hurts nobody, so a failed leave is reported, not
               retried.

Lucy 1 is OUR machine, not an office's, so the ECO no-visible-windows rule
does not apply here [[feedback_eco_runs_in_background]]; Messages has to be in
front for System Events clicks to land.

THE SAFETY CHECK BEFORE ANY CLICK THAT CHANGES SOMETHING: the open details
panel must show the NEW START'S number. The conversation is picked by its
preview ("Welcome to the team, <first>!"); two Daniels in one week share that
preview, and renaming the wrong one would be worse than renaming none. No
number in the panel -> nothing is clicked, and the run says "name it by hand".

UI LABELS ARE NOT YET SEEN ON LUCY 1 (2026-12-05). They are matched loosely
(RENAME_LABELS, LEAVE_LABELS). If a first run cannot find one, `--probe-ui`
writes the whole details panel's element list to output/upline_chat/ so the
labels can be made exact.

Python 3.9-safe (the runner is 3.9).
"""
from __future__ import annotations

import datetime as dt
import platform
import re
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional

from automations.new_start_followup import pair_chat

REPO_ROOT = Path(__file__).resolve().parents[2]
DUMP_DIR = REPO_ROOT / "output" / "upline_chat"

RENAME_LABELS = ("change name and photo", "change group name", "change name",
                 "add group name", "group name", "name and photo")
LEAVE_LABELS = ("leave this conversation", "leave conversation",
                "leave this group", "leave")
CONFIRM_LEAVE = ("leave",)
FIND_WAIT_S = 90          # how long a new group may take to show in the chat list
UI_PAUSE = 1.2


class UIError(RuntimeError):
    pass


class NoAccessibility(UIError):
    """The process running this has no Accessibility grant on this Mac."""


# --------------------------------------------------------------------------
# Plain Messages AppleScript (no UI)
# --------------------------------------------------------------------------

def find_chat(phones: List[str], chats: Optional[List[Dict]] = None
              ) -> Optional[Dict]:
    """The chat whose OTHER participants are exactly `phones` (Lucy's own
    handle is never listed). Set equality, as pair_chat.find_pair."""
    return pair_chat.find_pair(phones, chats=chats)


def wait_for_chat(phones: List[str], timeout_s: int = FIND_WAIT_S
                  ) -> Optional[Dict]:
    end = time.time() + timeout_s
    while True:
        chat = find_chat(phones)
        if chat or time.time() > end:
            return chat
        time.sleep(5)


def _plain(name: str) -> str:
    """Messages curls apostrophes: "D'Ana" comes back with a curly one."""
    return (name or "").replace("\u2019", "'").replace("\u2018", "'").strip()


def same_name(got: str, wanted: str) -> bool:
    return bool(got) and _plain(got) == _plain(wanted)


def usable_name(got: str) -> bool:
    """A real '<someone> Upline Chat', even if not the exact one asked for."""
    return bool(re.match(r"\S.* Upline Chat$", _plain(got)))


def chat_name(chat_id: str) -> str:
    cid = chat_id.replace("\\", "\\\\").replace('"', '\\"')
    try:
        out = pair_chat._osascript(
            'tell application "Messages"\n'
            '  set n to name of chat id "%s"\n'
            '  if n is missing value then return ""\n'
            '  return n\n'
            'end tell' % cid, timeout=30)
    except pair_chat.PairChatError:
        return ""
    return "" if out == "missing value" else out


def open_group(phones: List[str], first_message: str) -> None:
    """Create the group by sending its first message through the Shortcut."""
    if not pair_chat.find_shortcut():
        raise pair_chat.PairChatError(
            "the '%s' Shortcut isn't on this Mac -- it is what opens a new "
            "group. Build steps: new_start_followup/pair_chat.SHORTCUT_SETUP"
            % pair_chat.SHORTCUT_NAME)
    pair_chat._create_via_shortcut(phones, first_message)


def send(chat_id: str, text: str) -> None:
    pair_chat._send_to_chat(chat_id, text)


# --------------------------------------------------------------------------
# UI (System Events)
# --------------------------------------------------------------------------

_DUMP = r'''
on run argv
  tell application "Messages" to activate
  delay 0.6
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    set out to ""
    -- EVERY top-level element (windows, sheets, popovers), not just window 1:
    -- on Lucy 1 (2026-12-09) Show Details left window 1 unchanged. The menu
    -- bar is skipped (thousands of menu items). Item 1 of each top is the top
    -- itself, so _ACT can address it the same way.
    set tops to UI elements
    repeat with w from 1 to (count of tops)
      set t to item w of tops
      set tr to ""
      try
        set tr to (role of t) as text
      end try
      if tr is not "AXMenuBar" then
        set els to {t}
        try
          set els to {t} & (entire contents of t)
        end try
        -- Walk by index (2026-12-09: `repeat with e in (entire contents
        -- ...)` gave 399 rows with every label blank). The first rows keep
        -- the error text, so a blank dump says WHY.
        repeat with i from 1 to (count of els)
          set e to item i of els
          set r to ""
          set n to ""
          set d to ""
          set v to ""
          try
            set r to (role of e) as text
          on error m
            if i < 4 then set r to "ERR " & m
          end try
          try
            set n to (name of e) as text
          end try
          try
            set d to (description of e) as text
          end try
          try
            set v to (value of e) as text
          end try
          set out to out & w & tab & i & tab & r & tab & n & tab & d & tab & v & linefeed
        end repeat
      end if
    end repeat
    return out
  end tell
end run
'''

_ACT = r'''
on run argv
  set w to (item 1 of argv) as integer
  set i to (item 2 of argv) as integer
  set how to item 3 of argv
  set txt to ""
  if (count of argv) > 3 then set txt to item 4 of argv
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    set t to UI element w
    set els to {t} & (entire contents of t)
    set e to item i of els
    if how is "press" then
      perform action "AXPress" of e
    else if how is "click" then
      click e
    else if how is "select" then
      set selected of e to true
    else if how is "settext" then
      set focused of e to true
      set value of e to txt
      delay 0.3
      key code 36
    end if
  end tell
  return "ok"
end run
'''

_PROCS = r'''
on run argv
  -- Every process that has a window right now, with its window names. Read-only.
  tell application "System Events"
    set out to ""
    repeat with p in (every process)
      try
        set c to count of windows of p
        if c > 0 then
          set nm to name of p
          set wn to ""
          repeat with k from 1 to c
            try
              set wn to wn & (name of window k of p) & " | "
            end try
          end repeat
          set out to out & nm & tab & c & tab & wn & linefeed
        end if
      end try
    end repeat
    return out
  end tell
end run
'''

_DUMP_PROC = r'''
on run argv
  -- Every element of every window of ONE process (by name). Read-only.
  tell application "System Events" to tell process (item 1 of argv)
    set out to ""
    repeat with w from 1 to (count of windows)
      set els to {window w}
      try
        set els to {window w} & (entire contents of window w)
      end try
      repeat with i from 1 to (count of els)
        if i > 400 then exit repeat
        set e to item i of els
        set r to ""
        set n to ""
        set d to ""
        try
          set r to (role of e) as text
        end try
        try
          set n to (name of e) as text
        end try
        try
          set d to (description of e) as text
        end try
        set out to out & w & tab & i & tab & r & tab & n & tab & d & linefeed
      end repeat
    end repeat
    return out
  end tell
end run
'''

_TYPE = r'''
on run argv
  tell application "Messages" to activate
  delay 0.3
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    keystroke (item 1 of argv)
  end tell
  return "ok"
end run
'''

_MENU_ITEMS = r'''
on run argv
  tell application "Messages" to activate
  delay 0.4
  tell application "System Events" to tell process "Messages"
    set out to ""
    set ms to menu items of menu (item 1 of argv) of menu bar 1
    repeat with k from 1 to (count of ms)
      try
        set nm to name of (item k of ms)
        -- separators have no name (missing value): skip them
        if nm is not missing value then set out to out & nm & linefeed
      end try
    end repeat
    return out
  end tell
end run
'''

_MENU = r'''
on run argv
  tell application "Messages" to activate
  delay 0.4
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    click menu item (item 2 of argv) of menu (item 1 of argv) of menu bar 1
  end tell
  return "ok"
end run
'''

_KEY = r'''
on run argv
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    key code ((item 1 of argv) as integer)
  end tell
  return "ok"
end run
'''


def _run(script: str, args: List[str], timeout: int = 45) -> str:
    if platform.system() != "Darwin":
        raise UIError("Messages only exists on macOS.")
    try:
        proc = subprocess.run(["osascript", "-e", script] + list(args),
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # Seen on Lucy 1 2026-12-05: the FIRST System Events call hung until
        # the timeout. That is macOS holding a one-time "allow ... to control
        # System Events / Accessibility" box on the screen for a person to
        # click -- it never answers no, it just waits. Treat it exactly like a
        # refusal, so a live run stops trying to click and keeps making chats.
        raise NoAccessibility(
            "Lucy 1 didn't answer a click within %ds -- macOS is most likely "
            "showing a one-time permission box on Lucy 1's screen (allow "
            "Python to control System Events / Accessibility). Someone has to "
            "click Allow there once." % timeout)
    if proc.returncode != 0:
        err = (proc.stderr or "osascript failed").strip()
        # NOT a bare -1719: that is also "Invalid index" (window 1 missing),
        # which stopped the 12/9 catch-up as a fake permission block.
        if ("assistive access" in err or "-25211" in err
                or "not allowed to send keystrokes" in err):
            raise NoAccessibility(
                "this Mac won't let Lucy click in Messages -- the python that "
                "runs Lucy needs System Settings > Privacy & Security > "
                "Accessibility (one-time, at the machine). " + err[:160])
        raise UIError(err[:300])
    return (proc.stdout or "").strip()


def dump() -> List[Dict]:
    """Every element of every Messages window:
    [{w, i, role, name, desc, value}] -- (w, i) is what _act clicks."""
    out = []
    for line in _run(_DUMP, [], timeout=120).splitlines():
        parts = (line.split("\t") + [""] * 6)[:6]
        if not (parts[0].strip().isdigit() and parts[1].strip().isdigit()):
            continue
        vals = ["" if p == "missing value" else p for p in parts[2:]]
        out.append({"w": int(parts[0]), "i": int(parts[1]), "role": vals[0],
                    "name": vals[1], "desc": vals[2], "value": vals[3]})
    return out


def _text(e: Dict) -> str:
    return " ".join([e["name"], e["desc"], e["value"]]).lower()


def _find(els: List[Dict], labels, roles=("AXButton", "AXMenuItem", "AXCell",
                                         "AXStaticText", "AXGroup")
          ) -> Optional[Dict]:
    """First element whose label CONTAINS one of `labels`, best label first."""
    for lab in labels:
        for e in els:
            if e["role"] in roles and lab in _text(e):
                return e
    return None


def _act(e: Dict, how: str, text: str = "") -> None:
    _run(_ACT, [str(e.get("w", 1)), str(e["i"]), how] + ([text] if text else []))
    time.sleep(UI_PAUSE)


def _menu(menu: str, item: str, timeout: int = 45) -> None:
    _run(_MENU, [menu, item], timeout=timeout)
    time.sleep(UI_PAUSE)


def _escape() -> None:
    try:
        _run(_KEY, ["53"])
    except UIError:
        pass


def _shows_number(els: List[Dict], phone: str) -> bool:
    want = re.sub(r"\D", "", phone)[-10:]
    for e in els:
        digits = re.sub(r"\D", "", _text(e))
        if want and want in digits:
            return True
    return False


def write_dump(els: List[Dict], tag: str) -> Path:
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    path = DUMP_DIR / "ui_{}_{}.tsv".format(
        tag, dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    # ax.walk() rows carry no w/i/name (only the System Events dump does):
    # the bare **e format raised KeyError 'i' on Lucy 1 (2026-12-16), which
    # turned every failed trainer add into "stopped on this chat" -- no
    # leaders message, Lucy never left. A dump must never stop the run.
    rows = []
    for n, e in enumerate(els, 1):
        rows.append("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in (
            e.get("w", 1), e.get("i", n), e.get("role", ""),
            e.get("name") or e.get("title", ""), e.get("desc", ""),
            e.get("value", ""), e.get("id", ""))))
    path.write_text("\n".join(rows), encoding="utf-8")
    return path


def select_conversation(preview: str) -> Dict:
    """Click the sidebar row whose text holds `preview` (the newest first)."""
    els = dump()
    want = preview.lower()[:40]
    rows = [e for e in els if want in _text(e)
            and e["role"] in ("AXCell", "AXRow", "AXGroup", "AXButton",
                              "AXStaticText")]
    if not rows:
        raise UIError("no conversation in the list shows %r" % preview[:40])
    target = rows[0]
    for how in ("select", "press", "click"):
        try:
            _act(target, how)
            return target
        except UIError:
            continue
    raise UIError("could not select the conversation showing %r" % preview[:40])


def name_and_leave(chat_id: str, preview: str, new_start_phone: str,
                   wanted_name: str, leave: bool = True) -> Dict:
    """Rename the chat to `wanted_name`, then leave it. Never raises for a UI
    miss: returns {renamed, left, note, dump} so the run can say which step a
    person has to finish."""
    res = {"renamed": False, "left": False, "note": "", "dump": ""}
    if chat_name(chat_id) == wanted_name:
        res["renamed"] = True
    try:
        if not res["renamed"]:
            select_conversation(preview)
            _menu("Conversation", "Show Details")
            els = dump()
            if not _shows_number(els, new_start_phone):
                res["dump"] = str(write_dump(els, "no-number"))
                res["note"] = ("the open conversation didn't show the new "
                               "start's number -- clicked nothing")
                _escape()
                return res
            btn = _find(els, RENAME_LABELS)
            if not btn:
                res["dump"] = str(write_dump(els, "no-rename"))
                res["note"] = "no rename button found in the details panel"
                _escape()
                return res
            _act(btn, "press")
            els = dump()
            field = next((e for e in els if e["role"] in
                          ("AXTextField", "AXTextArea")
                          and not _text(e).startswith("search")), None)
            if not field:
                res["dump"] = str(write_dump(els, "no-field"))
                res["note"] = "no name box after pressing rename"
                _escape()
                return res
            _act(field, "settext", wanted_name)
            time.sleep(2)
            res["renamed"] = chat_name(chat_id) == wanted_name
            if not res["renamed"]:
                res["note"] = "typed the name but Messages still calls it %r" % (
                    chat_name(chat_id) or "(no name)")
                _escape()
                return res
        if not leave:
            _escape()
            return res
        els = dump()
        if not _find(els, LEAVE_LABELS, roles=("AXButton", "AXCell",
                                               "AXStaticText")):
            # The rename may have closed the panel: open it again.
            _menu("Conversation", "Show Details")
            els = dump()
        if not _shows_number(els, new_start_phone):
            res["note"] = "details panel no longer shows the new start -- did not leave"
            _escape()
            return res
        btn = _find(els, LEAVE_LABELS, roles=("AXButton", "AXCell",
                                              "AXStaticText"))
        if not btn:
            res["dump"] = str(write_dump(els, "no-leave"))
            res["note"] = "no Leave button found -- Lucy is still in the chat"
            _escape()
            return res
        _act(btn, "press")
        els = dump()
        ok = next((e for e in els if e["role"] == "AXButton"
                   and e["name"].strip().lower() in CONFIRM_LEAVE), None)
        if ok:
            _act(ok, "press")
        res["left"] = True
        _escape()
    except NoAccessibility:
        raise
    except Exception as exc:  # noqa: BLE001
        res["note"] = "UI step failed: %s" % str(exc)[:200]
        _escape()
    return res


def _probe_search_number() -> str:
    """A new start's number from this week's made chats, read on this Mac
    (state file + Messages), so no phone number travels through the queue."""
    import json
    from automations.upline_chat import config as C
    from automations.upline_chat import people as P
    try:
        state = json.loads(C.STATE_PATH.read_text(encoding="utf-8"))
        week = sorted(state)[-1]
        ids = [v.get("chat_id") for v in state[week].values() if v.get("chat_id")]
        ups = {pair_chat.last10(v) for v in P.load_upline_phones(C.PHONES_PATH).values()}
        for c in pair_chat.list_chats():
            if c.get("id") in ids:
                for h in c.get("handles", []):
                    if pair_chat.last10(h) not in ups:
                        return pair_chat.last10(h)
    except Exception:  # noqa: BLE001 -- the probe just skips the search
        return ""
    return ""


def probe(tag: str = "probe") -> Path:
    """READ-ONLY: open the details panel and read it through the direct
    accessibility API (ax.py) -- System Events can't see that panel on
    macOS 26 (Lucy 1, 2026-12-09). Presses the panel's Edit button to see
    where Rename lives, and types one new start's number into the sidebar
    SEARCH box to see how a chat can be found; types nothing anywhere else,
    sends nothing, clears the search after."""
    from automations.upline_chat import ax
    lines = []
    # 4 minutes, not 45s: the probe is what a PERSON stands at Lucy 1 for, to
    # click the one-time permission box -- 45s closed on Megan 2026-12-09.
    items = _run(_MENU_ITEMS, ["Conversation"], timeout=240)
    lines += ["MENU\t" + x for x in items.splitlines() if x.strip()]
    if "Show Details" in items.splitlines():
        _menu("Conversation", "Show Details")
        time.sleep(2)
    try:
        lines += walk_probe_lines()
    except Exception as exc:  # noqa: BLE001 -- a probe reports, never dies here
        lines.append("G\tERR\t%s: %s" % (type(exc).__name__, str(exc)[:200]))
    _escape()
    _escape()
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    path = DUMP_DIR / "ui_{}_{}.tsv".format(
        tag, dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# Name + leave through the direct accessibility API (macOS 26 Messages)
# --------------------------------------------------------------------------
# Mapped on Lucy 1 2026-12-09 (probe files output/upline_chat/ui_probe_*):
#   details panel   Conversation > Show Details (menu says "Hide Details" once
#                   open; the panel stays open across chats)
#   members         AXButton, id "AvatarView-GroupParticipant-…", desc = number
#                   (or the contact's name)
#   rename          toolbar AXMenuButton "Edit" -> AXMenuItem id
#                   "edit_name_&_photo" -> AXSheet with one AXTextField (the
#                   current name) + "Cancel" / "Done"
#   leave           AXButton "Leave this Conversation" (+ a confirm "Leave")
# System Events can't see ANY of the panel; ax.py can.

_SELECT_ALL = r'''
on run argv
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    keystroke "a" using command down
  end tell
  return "ok"
end run
'''


_KEYS = r'''
on run argv
  tell application "System Events" to tell process "Messages"
    keystroke (item 1 of argv)
  end tell
  return "ok"
end run
'''


_REOPEN = r'''
on run argv
  tell application "Messages"
    reopen
    activate
  end tell
  return "ok"
end run
'''


def _ensure_window():
    """Messages' main window, reopened if it was closed (seen 12/9: window 1
    gone mid-run). Returns (app element, window element)."""
    from automations.upline_chat import ax
    a = ax.app(ax.messages_pid())
    win = ax.front_window(a)
    if win is None:
        _run(_REOPEN, [])
        time.sleep(2)
        a = ax.app(ax.messages_pid())
        win = ax.front_window(a)
    if win is None:
        raise UIError("Messages has no window, even after reopening it")
    return a, win


def _details_open() -> None:
    items = _run(_MENU_ITEMS, ["Conversation"]).splitlines()
    if "Show Details" in items:
        _menu("Conversation", "Show Details")
        time.sleep(1.5)


def _members(els: List[Dict]) -> List[Dict]:
    return [d for d in els if "AvatarView-GroupParticipant" in d["id"]]


def wrong_chat_reason(els: List[Dict], handles: List[str], new_start,
                      first: str = "") -> str:
    """'' when the open details panel is THIS chat: as many people as the
    chat, no number that isn't in the chat, and the new start in it (by
    number -- `new_start` is one handle or the list of non-upline handles --
    or, when Lucy 1 has them in Contacts, by first name). Members Lucy 1 has
    in Contacts show as NAMES (two uplines, 12/9): allowed as long as the
    numbers + names add up exactly. Anything else names the mismatch -- and
    nothing gets clicked."""
    members = _members(els)
    want = {pair_chat.last10(h) for h in handles}
    nums, by_name = [], []
    for d in members:
        digits = re.sub(r"\D", "", d["desc"])
        if len(digits) >= 10:
            nums.append(digits[-10:])
        else:
            by_name.append(d["desc"])
    anchors = [new_start] if isinstance(new_start, str) else list(new_start)
    anchors = {pair_chat.last10(h) for h in anchors if h}
    named_new_start = (len(first) >= 3
                       and any(first.lower() in n.lower() for n in by_name))
    if not (anchors & set(nums)) and not named_new_start:
        return "the open chat doesn't have the new start's number in it"
    if len(members) != len(want):
        return "the open chat has %d people, this chat has %d" % (len(members), len(want))
    stray = [n for n in nums if n not in want]
    if stray:
        return "the open chat has %d number(s) this chat doesn't" % len(stray)
    if len(set(nums)) != len(nums) or len(want - set(nums)) != len(by_name):
        return "the open chat's numbers + names don't add up to this chat"
    return ""


def rename_open_chat(chat_id: str, wanted: str) -> str:
    """Edit > Edit Name & Photo > type the name > Done. '' when Messages then
    calls the chat `wanted`, else why not."""
    from automations.upline_chat import ax
    a = ax.app(ax.messages_pid())
    els = ax.walk(ax.front_window(a))
    edit = ax.find(els, role="AXMenuButton", label="edit", exact=True)
    if not edit:
        return "no Edit button on the details panel"
    ax.press(edit[0]["el"])
    time.sleep(1.2)
    item = ax.find(ax.walk(ax.front_window(a)), role="AXMenuItem", ident="edit_name")
    if not item:
        _escape()
        return "no 'Edit Name & Photo' in the Edit menu"
    ax.press(item[0]["el"])
    time.sleep(2)
    win = ax.walk(ax.front_window(a))
    sheet = ax.find(win, role="AXSheet")
    if not sheet:
        return "the name box didn't open"
    in_sheet = ax.walk(sheet[0]["el"], cap=400)
    field = ax.find(in_sheet, role="AXTextField")
    done = ax.find(in_sheet, role="AXButton", label="done", exact=True)
    cancel = ax.find(in_sheet, role="AXButton", label="cancel", exact=True)
    if not field or not done:
        if cancel:
            ax.press(cancel[0]["el"])
        return "the name box has no name field / Done button"
    # Lucy 1 2026-12-09: focus + typing lost the first letters ("Zakire U")
    # and the group got named "Pline Chat". Now: a REAL click in the box,
    # select all, type -- and the box must read EXACTLY the name before Done
    # is pressed; else set it directly; else Cancel (no rename at all).
    fel = field[0]["el"]
    pos, size = ax.point(fel, "AXPosition"), ax.point(fel, "AXSize")
    if pos and size:
        _run(_CLICK_AT, [str(int(pos[0] + size[0] / 2)), str(int(pos[1] + size[1] / 2))])
    else:
        ax.set_true(fel, "AXFocused")
    time.sleep(0.6)
    _run(_SELECT_ALL, [])
    time.sleep(0.3)
    _run(_KEYS, [wanted])
    time.sleep(0.6)
    if ax.text_attr(fel, "AXValue").strip() != wanted:
        ax.set_text(fel, wanted)
        time.sleep(0.6)
    typed = ax.text_attr(fel, "AXValue").strip()
    if typed != wanted:
        if cancel:
            ax.press(cancel[0]["el"])
        return "the name box read %r, not the name -- cancelled, nothing renamed" % typed
    ax.press(done[0]["el"])
    _clear_stray_draft(wanted)
    for _ in range(10):
        time.sleep(1)
        if same_name(chat_name(chat_id), wanted):
            return ""
    return "pressed Done but Messages calls it %r" % (chat_name(chat_id) or "(no name)")


def _clear_stray_draft(wanted: str) -> None:
    """Typing that missed the name box lands in the chat's message box (seen
    2026-12-09: 'Zakire U'). Clear it -- only when it is a piece of the name,
    never anything else someone could have typed."""
    from automations.upline_chat import ax
    a = ax.app(ax.messages_pid())
    box = ax.find(ax.walk(ax.front_window(a)), ident="messageBodyField")
    if not box:
        return
    v = ax.text_attr(box[0]["el"], "AXValue").strip()
    if v and v.lower() in wanted.lower():
        ax.set_text(box[0]["el"], "")


def _leave_btn(els: List[Dict]) -> List[Dict]:
    from automations.upline_chat import ax
    return ax.find(els, role="AXButton", label="leave this conversation", exact=True)


def _said_left(els: List[Dict]) -> bool:
    return any("left the conversation" in (d["desc"] + d["value"] + d["title"]).lower()
               for d in els)


def _confirm_pools(a) -> List[List[Dict]]:
    from automations.upline_chat import ax
    pools = []
    for m in ax.children(a):
        if ax.text_attr(m, "AXRole") in ("AXWindow", "AXSheet"):
            pools.append(ax.walk(m, cap=600))
    return pools


def _confirm_btn(a):
    """The alert's confirm button. Lucy 1 (12/9): an AXSheet 'alert' with
    'Leave Conversation' + 'Cancel' -- NOT 'Leave', which is why every
    earlier leave silently didn't happen."""
    from automations.upline_chat import ax
    for pool in _confirm_pools(a):
        for label in ("leave conversation", "leave"):
            ok = ax.find(pool, role="AXButton", label=label, exact=True)
            if ok:
                return ok[0]
    return None


def _still_in(els: List[Dict]) -> bool:
    """The details panel offers an ENABLED 'Leave this Conversation'."""
    from automations.upline_chat import ax
    btn = _leave_btn(els)
    return bool(btn) and ax.bool_attr(btn[0]["el"], "AXEnabled") is not False


def leave_open_chat(log=print) -> str:
    """Leave this Conversation + confirm ('Leave Conversation'). '' only when
    Lucy is out: the confirm box closed AND the Leave button gone or greyed
    out. Members already matched, so no (enabled) Leave button = Lucy left
    this one before."""
    from automations.upline_chat import ax
    a, win = _ensure_window()
    els = ax.walk(win)
    if not _still_in(els):
        log("      (no Leave button to press: already out%s)"
            % ("; Messages says so" if _said_left(els) else ""))
        return ""
    ax.press(_leave_btn(els)[0]["el"])
    time.sleep(1.5)
    confirm = _confirm_btn(a)
    if confirm is None:
        seen = []
        for pool in _confirm_pools(a):
            for d in pool:
                if d["role"] in ("AXButton", "AXSheet", "AXDialog", "AXWindow") \
                        and not re.search(r"\d{3}", d["title"] + d["desc"]):
                    seen.append("%s:%s" % (d["role"][2:], (d["title"] or d["desc"])[:24]))
        log("      on screen after Leave: %s" % " | ".join(seen[-25:]))
        _escape()
        return "pressed Leave but no confirm box came up -- still in the chat"
    how = "press(%d)" % ax.press(confirm["el"])
    time.sleep(2)
    again = _confirm_btn(a)
    if again is not None:
        # The box is still up: AXPress didn't take. A real click does.
        pos, size = ax.point(again["el"], "AXPosition"), ax.point(again["el"], "AXSize")
        if pos and size:
            _run(_CLICK_AT, [str(int(pos[0] + size[0] / 2)), str(int(pos[1] + size[1] / 2))])
            how += " + real click"
    box, lb, en = True, [], None
    for _ in range(8):
        time.sleep(1)
        a, win = _ensure_window()
        els = ax.walk(win)
        box = _confirm_btn(a) is not None
        lb = _leave_btn(els)
        en = ax.bool_attr(lb[0]["el"], "AXEnabled") if lb else None
        if not box and (not lb or en is False):
            log("      left via %s; Leave button %s%s" % (
                how, "greyed out" if lb else "gone",
                "; Messages says 'left'" if _said_left(els) else ""))
            return ""
    log("      after Leave (%s): confirm box %s, Leave button %s (enabled=%s), "
        "'left' line %s" % (how, "OPEN" if box else "closed",
                            "there" if lb else "gone", en, _said_left(els)))
    if box:
        _escape()
    return "pressed Leave + confirm but Lucy still looks to be in the chat"


def _member_nums(els: List[Dict]) -> set:
    return {re.sub(r"\D", "", d["desc"])[-10:] for d in _members(els)
            if len(re.sub(r"\D", "", d["desc"])) >= 10}


def _panel_add_btn(els: List[Dict]) -> Optional[Dict]:
    """The details panel's plain 'Add' button (Lucy 1, 12/16: the label is
    'Add', not 'Add Member'). The message bar has an 'add' button too (the
    attachments +), so only an 'add' that sits AFTER the last member and
    BEFORE 'Leave this Conversation' in the panel counts -- never the one by
    the message box."""
    from automations.upline_chat import ax
    pos = {id(d): n for n, d in enumerate(els)}
    members = _members(els)
    leave = _leave_btn(els)
    if not members or not leave:
        return None
    lo = max(pos[id(m)] for m in members)
    hi = pos[id(leave[0])]
    hits = [d for d in ax.find(els, role="AXButton", label="add", exact=True)
            if lo < pos[id(d)] < hi]
    return hits[0] if len(hits) == 1 else None


def add_member_open_chat(phone: str, log=print) -> str:
    """Add `phone` to the chat whose details panel is open. '' only when the
    panel then shows one more member (or their number). NOT YET RUN ON LUCY 1
    (2026-12-11): every miss saves the panel's layout to output/upline_chat/
    so the labels can be made exact, and presses nothing it can't name.

    Never types into the MESSAGE box: the number goes only into a box that
    has focus and isn't the message field, and Return is pressed only when
    that box reads the number -- a stray Return there would text the group a
    phone number."""
    from automations.upline_chat import ax
    from automations.upline_chat import config as C
    want = pair_chat.last10(phone)
    a, win = _ensure_window()
    els = ax.walk(win)
    if want in _member_nums(els):
        return ""
    before = len(_members(els))
    btn = None
    for lab in C.ADD_LABELS:
        hit = ax.find(els, role="AXButton", label=lab, exact=True)
        if hit:
            btn = hit[0]
            break
    if btn is None:
        btn = _panel_add_btn(els)
    if btn is None:
        return "no Add Member button on the details panel (layout saved: %s)" \
            % write_dump(els, "no-add")
    ax.press(btn["el"])
    time.sleep(1.5)
    a, win = _ensure_window()
    els = []
    for pool in [ax.walk(win)] + _confirm_pools(a):
        els.extend(pool)
    boxes = [d for d in els if d["role"] in ("AXTextField", "AXTextArea")
             and "messageBodyField" not in d["id"]
             # Lucy 1's message box reads desc 'Message' (12/16 layout); the
             # id alone isn't proof, so never type into anything called that.
             and (d["desc"] + d["title"]).strip().lower() not in ("message", "imessage")
             and "search" not in (d["desc"] + d["title"] + d["id"]).lower()]
    if not boxes:
        path = write_dump(els, "add-no-box")
        _escape()
        return "pressed Add Member but no box to type into (layout saved: %s)" % path
    fel = boxes[0]["el"]
    pos, size = ax.point(fel, "AXPosition"), ax.point(fel, "AXSize")
    if pos and size:
        _run(_CLICK_AT, [str(int(pos[0] + size[0] / 2)), str(int(pos[1] + size[1] / 2))])
    else:
        ax.set_true(fel, "AXFocused")
    time.sleep(0.6)
    if ax.bool_attr(fel, "AXFocused") is False:
        path = write_dump(els, "add-no-focus")
        _escape()
        return "the add box wouldn't take focus -- typed nothing (layout saved: %s)" % path
    _run(_KEYS, [want])
    time.sleep(1.5)
    if want not in re.sub(r"\D", "", ax.text_attr(fel, "AXValue")):
        _run(_SELECT_ALL, [])
        _run(_KEY, ["51"])        # delete what landed
        _escape()
        return "the add box didn't read the number -- nothing added"
    _run(_KEY, ["36"])            # Return
    time.sleep(2)
    for pool in _confirm_pools(a):
        hit = (ax.find(pool, role="AXButton", label="add", exact=True)
               or ax.find(pool, role="AXButton", label="done", exact=True))
        if hit:
            ax.press(hit[0]["el"])
            time.sleep(1.5)
            break
    for _ in range(10):
        time.sleep(1)
        a, win = _ensure_window()
        els = ax.walk(win)
        if want in _member_nums(els) or len(_members(els)) == before + 1:
            log("      added %s" % pair_chat.last10(phone)[-4:].rjust(10, "*"))
            return ""
    path = write_dump(els, "add-not-shown")
    _escape()
    return "typed the number but the chat doesn't show them (layout saved: %s)" % path


_DOWN = r"""
on run argv
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    key code 125
  end tell
  return "ok"
end run
"""


def pending_chats() -> List[Dict]:
    """This week's made-but-unfinished chats: [{name, chat_id, chat_name,
    handles, new_start}] -- handles from Messages itself (the truth), the new
    start = the one handle that is neither an upline nor the trainer slot."""
    import json
    from automations.upline_chat import config as C
    from automations.upline_chat import people as P
    state = json.loads(C.STATE_PATH.read_text(encoding="utf-8"))
    week = sorted(state)[-1]
    ups = {pair_chat.last10(v) for v in P.load_upline_phones(C.PHONES_PATH).values()}
    by_id = {c["id"]: c["handles"] for c in pair_chat.list_chats()}
    out = []
    for name, v in state[week].items():
        cid = v.get("chat_id")
        # 'left' in the state is NOT trusted (12/9: 17 chats marked left still
        # had Lucy in them) -- every chat made this week is re-checked.
        if not cid or cid not in by_id or v.get("skip"):
            continue
        others = [h for h in by_id[cid] if pair_chat.last10(h) not in ups]
        out.append({"name": name, "chat_id": cid, "chat_name": v.get("chat_name", ""),
                    "handles": by_id[cid], "others": others})
    return out


_CLICK_AT = r"""
on run argv
  tell application "Messages" to activate
  delay 0.3
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    try
      perform action "AXRaise" of window 1
    end try
    click at {(item 1 of argv) as integer, (item 2 of argv) as integer}
  end tell
  return "ok"
end run
"""

_NEXT_ITEM: List[str] = []


def _next_item() -> str:
    """The Window-menu item that moves to the next conversation, if any."""
    if not _NEXT_ITEM:
        try:
            items = _run(_MENU_ITEMS, ["Window"]).splitlines()
        except UIError:
            items = []
        hit = [x for x in items if "next conversation" in x.lower()]
        _NEXT_ITEM.append(hit[0] if hit else "")
    return _NEXT_ITEM[0]


_CTRL_TAB = r"""
on run argv
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    key code 48 using control down
  end tell
  return "ok"
end run
"""

# How to move to the next chat, best first. Lucy 1 2026-12-09: the Window
# menu LISTED "Go to Next Conversation" but clicking it failed (-1728) once a
# chat was open -- so each way falls through to the next when it errors or
# stops moving (finish_pending calls rotate_step()).
_STEP_MODES = ["menu", "ctrl-tab", "arrow"]
_step_mode = [0]


def step_mode() -> str:
    return _STEP_MODES[_step_mode[0]]


def rotate_step() -> bool:
    """Next way to step; False when none is left."""
    if _step_mode[0] + 1 >= len(_STEP_MODES):
        return False
    _step_mode[0] += 1
    return True


def _step_next() -> None:
    while True:
        mode = step_mode()
        try:
            if mode == "menu":
                item = _next_item()
                if not item:
                    raise UIError("no next-conversation menu item")
                _menu("Window", item)
            elif mode == "ctrl-tab":
                _run(_CTRL_TAB, [])
            else:
                _run(_DOWN, [])
            return
        except NoAccessibility:
            raise
        except UIError:
            if not rotate_step():
                raise


def _select_first_row() -> str:
    """Click (a real click) the top chat in the list. Returns how."""
    from automations.upline_chat import ax
    a = ax.app(ax.messages_pid())
    els = ax.walk(ax.front_window(a))
    wpos = ax.point(ax.front_window(a), "AXPosition") or (0, 0)
    rows = [d for d in els if d["role"] == "AXStaticText"
            and d.get("depth", 0) == 7 and ", " in d["desc"]]
    # Skip a row scrolled half under the toolbar (Lucy 1 clicked y=5 once).
    low = [d for d in rows
           if (ax.point(d["el"], "AXPosition") or (0, 0))[1] > wpos[1] + 60]
    rows = low or rows
    if not rows:
        return "no rows"
    pos, size = ax.point(rows[0]["el"], "AXPosition"), ax.point(rows[0]["el"], "AXSize")
    if not pos or not size:
        return "row has no position"
    x, y = int(pos[0] + size[0] / 2), int(pos[1] + size[1] / 2)
    _run(_CLICK_AT, [str(x), str(y)])
    return "clicked %d,%d" % (x, y)


def walk_probe_lines(steps: int = 40) -> List[str]:
    """READ-ONLY: step down the conversation list with the arrow key and, at
    each chat, read the details panel's title + members and say whether it
    matches one of this week's unfinished upline chats. Clicks nothing else."""
    from automations.upline_chat import ax
    lines = []
    try:
        pend = pending_chats()
    except Exception as exc:  # noqa: BLE001
        return ["N\tERR\tpending: %s" % str(exc)[:160]]
    lines.append("N\tpending\t%d" % len(pend))
    a = ax.app(ax.messages_pid())
    els = ax.walk(ax.front_window(a))
    rows = [d for d in els if d["role"] == "AXStaticText"
            and d.get("depth", 0) == 7 and ", " in d["desc"]]
    lines.append("N\trows visible\t%d" % len(rows))
    lines.append("N\tnext item\t%s" % (_next_item() or "(none: arrow key)"))
    lines.append("N\tfirst row\t%s" % _select_first_row())
    time.sleep(1.5)
    for k in range(steps):
        els = ax.walk(ax.front_window(a))
        title = ax.find(els, ident="DetailsHeaderTitle")
        members = _members(els)
        nums = {re.sub(r"\D", "", d["desc"])[-10:] for d in members}
        hit = ""
        for c in pend:
            if c["others"] and not wrong_chat_reason(els, c["handles"], c["others"],
                                                     first=c["name"].split()[0]):
                hit = c["name"]
        lines.append("N\t%d\t%s\tmembers=%d\t%s" % (
            k, title[0]["desc"][:40] if title else "(no title)", len(members),
            ("MATCH " + hit) if hit else ""))
        _step_next()
        time.sleep(0.8)
    return lines


def _signature(els: List[Dict]) -> tuple:
    """Where Lucy is: the details panel AND the chat-list rows on screen.
    Details alone repeat (12/9: passes 'ended' at chat 51 and 103 of ~160)."""
    title = [d["desc"] for d in els if "DetailsHeaderTitle" in d["id"]]
    rows = [d["desc"] for d in els if d["role"] == "AXStaticText"
            and d.get("depth", 0) == 7 and ", " in d["desc"]]
    return (tuple(title), tuple(sorted(d["desc"] for d in _members(els))),
            tuple(rows))


_STEPS = r"""
on run argv
  set n to (item 1 of argv) as integer
  set itemName to item 2 of argv
  set goUp to (item 3 of argv) is "prev"
  tell application "System Events" to tell process "Messages"
    set frontmost to true
    repeat n times
      try
        click menu item itemName of menu "Window" of menu bar 1
      on error
        if goUp then
          key code 48 using {control down, shift down}
        else
          key code 48 using control down
        end if
      end try
      delay 0.12
    end repeat
  end tell
  return "ok"
end run
"""


_WIN_ITEMS: Dict[str, str] = {}


def _window_item(word: str) -> str:
    if word in _WIN_ITEMS:
        return _WIN_ITEMS[word]
    try:
        items = _run(_MENU_ITEMS, ["Window"]).splitlines()
    except UIError:
        items = []
    hit = [x for x in items if ("%s conversation" % word) in x.lower()]
    _WIN_ITEMS[word] = hit[0] if hit else "Go to %s Conversation" % word.title()
    return _WIN_ITEMS[word]


def _steps(n: int, back: bool = False) -> None:
    """n moves down (or up) the chat list in ONE call: the Window menu's
    Next/Previous Conversation, falling back to ctrl-(shift-)tab."""
    if n <= 0:
        return
    _run(_STEPS, [str(n), _window_item("previous" if back else "next"),
                  "prev" if back else "next"], timeout=60 + n)
    time.sleep(0.6)


def _to_top(a, ax) -> None:
    """Up the list until 60 more steps up change nothing (the rows on screen
    included): the first chat is selected."""
    for _ in range(12):
        _, win = _ensure_window()
        before = _signature(ax.walk(win))
        _steps(60, back=True)
        _, win = _ensure_window()
        if _signature(ax.walk(win)) == before:
            return


END_SAME = 15   # unchanged steps in a row = the end of the list (13 rows show)


def finish_pending(only: str = "", leave: bool = True, click: bool = True,
                   max_steps: int = 1500, passes: int = 5, log=print,
                   on_done=None, act=None, names=None) -> Dict[str, Dict]:
    """Walk Messages' chat list from the TOP, and at every chat whose members
    are EXACTLY one of this week's unfinished upline chats, name it and leave
    it. click=False = rehearsal: find them, touch nothing.

    Passes: 5 (was 2). One walk down the list misses chats -- 12/15 pass 1
    saw 14 of the week's 30 and pass 2 the rest; on 12/16, with posts and
    leaves moving chats around, 2 passes left 18 of 29 "not found". A pass
    stops as soon as nothing is left to do, so extra passes cost nothing on
    a good day.

    Position bookkeeping: a rename (and a leave) posts a line in the chat,
    which can move it to the top of the list. Either way the next unread chat
    is index k+1 counted from the top, so after finishing the chat at k Lucy
    goes to the top and moves k+1. Chats that jump around because people are
    texting get a second pass. Nothing is ever clicked without the member
    check (wrong_chat_reason).
    Returns {board name: {renamed, left, note, found}} for every pending
    chat; on_done(name, result) runs after each one (so a stop mid-run keeps
    what was done).

    act(name, chat) -> '' or why: Wednesday's step (add the trainer, post the
    leaders), run on the open chat after it is named and BEFORE Lucy leaves.
    A non-empty answer keeps Lucy in the chat. `names` limits the walk to
    those board names."""
    from automations.upline_chat import ax
    pend = pending_chats()
    if names is not None:
        pend = [c for c in pend if c["name"] in names]
    if only:
        # One word is enough (the queue splits arguments on spaces): every
        # word of `only` has to be in the board name.
        words = only.lower().split()
        pend = [c for c in pend if all(w in c["name"].lower() for w in words)]
        if len(pend) > 1:
            log("--only %r matches %d people -- doing none" % (only, len(pend)))
            return {}
    left_to_do = {c["name"]: c for c in pend}
    done: Dict[str, Dict] = {}
    log("Upline chats to check this week: %d" % len(pend))
    for c in pend:
        odd = [h for h in c["handles"] if len(re.sub(r"\D", "", h)) < 10]
        if odd or not c["others"]:
            log("  note: %s -- %d people, %d not phone numbers, %d non-upline"
                % (c["name"], len(c["handles"]), len(odd), len(c["others"])))
    if not pend:
        return done
    a, _ = _ensure_window()
    _details_open()
    log("  start: %s" % _select_first_row())
    time.sleep(1.5)
    steps = 0
    census = set()
    for pass_no in range(1, passes + 1):
        if not left_to_do:
            break
        _to_top(a, ax)
        idx, last, same = 0, None, 0
        while left_to_do and steps < max_steps:
            steps += 1
            a, win = _ensure_window()
            els = ax.walk(win)
            sig = _signature(els)
            same = same + 1 if sig == last else 0
            last = sig
            if same >= END_SAME:
                log("  pass %d: end of the chat list at chat %d" % (pass_no, idx - same))
                break
            title = sig[0][0] if sig[0] else ""
            if title.lower().endswith("upline chat") and title not in census:
                census.add(title)
                log("  seen: %-26s Lucy %s" % (title[:26], "STILL IN" if _still_in(els)
                                                else "out"))
            hits = []
            for name, c in left_to_do.items():
                if not c["others"]:
                    continue
                why = wrong_chat_reason(els, c["handles"], c["others"],
                                        first=name.split()[0])
                if not why:
                    hits.append((name, c))
                elif "new start's number" not in why:
                    log("  near miss at chat %d for %s: %s" % (idx, name, why))
            if len(hits) > 1:
                log("  chat %d matches %d people (%s) -- touched none"
                    % (idx, len(hits), ", ".join(n for n, _ in hits)))
                hits = []
            if not hits:
                _steps(1)
                idx += 1
                continue
            same = 0
            name, c = hits[0]
            res = {"renamed": same_name(chat_name(c["chat_id"]), c["chat_name"]),
                   "left": False, "note": ""}
            untouched = res["renamed"] and not (leave and _still_in(els))
            if untouched:
                # Named, and Lucy is already out: nothing to click, so the
                # list didn't move -- just step on.
                res["left"] = leave
                res["note"] = ("Lucy was already out of the chat -- couldn't "
                               "post in it" if act is not None else "")
                res["found"] = True
                done[name] = res
                del left_to_do[name]
                if on_done:
                    on_done(name, res)
                log("  %-28s already named, Lucy already out" % name[:28])
                _steps(1)
                idx += 1
                continue
            if not click:
                res["note"] = "found at chat %d (rehearsal -- nothing clicked)" % idx
            else:
                try:
                    if not res["renamed"]:
                        why = rename_open_chat(c["chat_id"], c["chat_name"])
                        res["renamed"] = not why
                        res["note"] = why
                    # The members already proved this is the right chat, so on
                    # Wednesday a name only a little off (first letter
                    # lost, 2026-12-29) must not cost them their leaders.
                    ok = res["renamed"]
                    if not ok and act is not None and usable_name(
                            chat_name(c["chat_id"])):
                        ok, res["note"] = True, ""
                    if ok and act is not None:
                        why = act(name, c)
                        res["acted"] = not why
                        res["note"] = why
                    if ok and leave and not res["note"]:
                        why = leave_open_chat(log=log)
                        res["left"] = not why
                        res["note"] = why
                except NoAccessibility:
                    raise
                except Exception as exc:  # noqa: BLE001 -- next chat still runs
                    res["note"] = "stopped on this chat: %s" % str(exc)[:160]
                    _escape()
                    _ensure_window()
            log("  %-28s %s%s%s" % (name[:28], "named" if res["renamed"] else "NOT named",
                                    ", left" if res["left"] else "",
                                    (" -- " + res["note"]) if res["note"] else ""))
            res["found"] = True
            done[name] = res
            del left_to_do[name]
            if on_done:
                on_done(name, res)
            if click:
                a, _ = _ensure_window()
                _details_open()
                _to_top(a, ax)
                _steps(idx + 1)
            else:
                _steps(1)
            idx += 1
    for name in left_to_do:
        log("  %-28s not found in the chat list" % name[:28])
        done[name] = {"renamed": False, "left": False, "found": False,
                      "note": "not found in Lucy's chat list"}
    return done
