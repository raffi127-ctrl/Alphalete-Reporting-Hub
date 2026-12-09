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
        if ("assistive access" in err or "-1719" in err or "-25211" in err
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
    path.write_text("\n".join("{w}\t{i}\t{role}\t{name}\t{desc}\t{value}".format(
                                  **dict({"w": 1}, **e))
                              for e in els), encoding="utf-8")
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


def probe(tag: str = "probe") -> Path:
    """READ-ONLY: open the selected conversation's details two ways and write
    what Messages shows to output/upline_chat/. Opens panels, closes them,
    types nothing, changes nothing in any chat.

    One file, three sections, because each round trip to Lucy 1 costs ~5 min:
      MENU    the Conversation menu's item names (is it "Show Details"?)
      A       every window after Conversation > Show Details
      B       every window after clicking the conversation's name at the top
    """
    lines = []
    # 4 minutes, not 45s: the probe is what a PERSON stands at Lucy 1 for, to
    # click the one-time permission box -- 45s closed on Megan 2026-12-09
    # before she could reach it.
    try:
        items = _run(_MENU_ITEMS, ["Conversation"], timeout=240)
        lines += ["MENU\t" + x for x in items.splitlines() if x.strip()]
    except NoAccessibility:
        raise
    except UIError as exc:
        lines.append("MENU\tERR\t%s" % str(exc)[:200])
    try:
        _menu("Conversation", "Show Details")
        time.sleep(2)
        lines += ["A\t{w}\t{i}\t{role}\t{name}\t{desc}\t{value}".format(**e)
                  for e in dump()]
    except NoAccessibility:
        raise
    except UIError as exc:
        lines.append("A\tERR\t%s" % str(exc)[:200])
    _escape()
    time.sleep(1)
    try:
        els = dump()
        photo = next((k for k, e in enumerate(els)
                      if e["role"] == "AXButton" and e["desc"] == "Contact photo"), None)
        head = None
        if photo is not None:
            head = next((e for e in els[photo + 1:photo + 4]
                         if e["role"] == "AXButton"), None)
        if head:
            # B = accessibility "press", C = a real mouse click on the same
            # name. On Lucy 1 (2026-12-09) the menu and the press both left
            # the window unchanged, so try the click too.
            for step, how in (("B", "press"), ("C", "click")):
                lines.append("%s\tclicked\t%s (%s)" % (step, head["desc"][:60], how))
                try:
                    _act(head, how)
                    time.sleep(2.5)
                    lines += [step + "\t{w}\t{i}\t{role}\t{name}\t{desc}\t{value}".format(**e)
                              for e in dump()]
                except NoAccessibility:
                    raise
                except UIError as exc:
                    lines.append("%s\tERR\t%s" % (step, str(exc)[:200]))
                _escape()
                time.sleep(1)
        else:
            lines.append("B\tERR\tno conversation-name button next to Contact photo")
    except NoAccessibility:
        raise
    except UIError as exc:
        lines.append("B\tERR\t%s" % str(exc)[:200])
    _escape()
    # D = which PROCESS draws the panel. On Lucy 1 (2026-12-09) Megan watched
    # the panel open while A/B/C read nothing new inside Messages: so it is
    # drawn by another (background) process. List every process with a window
    # while the panel is open, and read the windows of any that isn't Messages.
    try:
        try:
            _menu("Conversation", "Show Details")
        except NoAccessibility:
            raise
        except UIError:
            # The menu says "Hide Details" when the panel is already open
            # (seen on Lucy 1 2026-12-09 after B/C) -- that is what we want.
            lines.append("D\tnote\tShow Details not in the menu (panel already open?)")
        time.sleep(2)
        procs = _run(_PROCS, [], timeout=120)
        lines += ["D\tproc\t" + x for x in procs.splitlines() if x.strip()]
        skip = {"Messages", "Finder", "Dock", "SystemUIServer", "Control Center",
                "Window Server", "WindowManager", "Notification Center", "Spotlight",
                "Google Chrome", "Google Chrome for Testing", "Chromium", "Python",
                "python3", "Terminal", "Claude"}
        for x in procs.splitlines():
            name = x.split("\t")[0].strip()
            if not name or name in skip:
                continue
            try:
                for row in _run(_DUMP_PROC, [name], timeout=60).splitlines():
                    lines.append("D\t%s\t%s" % (name, row))
            except NoAccessibility:
                raise
            except UIError as exc:
                lines.append("D\t%s\tERR\t%s" % (name, str(exc)[:160]))
    except NoAccessibility:
        raise
    except UIError as exc:
        lines.append("D\tERR\t%s" % str(exc)[:200])
    # E/F = the direct AX read (automations/upline_chat/ax.py) with the
    # details panel still open: deeper tree walk + screen hit-test, before (E)
    # and after (F) switching on Messages' fuller accessibility mode.
    try:
        from automations.upline_chat import ax
        lines += ax.probe_lines()
    except Exception as exc:  # noqa: BLE001 -- a probe reports, never dies here
        lines.append("E\tERR\t%s: %s" % (type(exc).__name__, str(exc)[:200]))
    _escape()
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    path = DUMP_DIR / "ui_{}_{}.tsv".format(
        tag, dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
