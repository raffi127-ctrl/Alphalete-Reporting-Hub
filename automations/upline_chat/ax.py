"""Direct macOS Accessibility (AX) reads for Messages, via ctypes.

WHY THIS EXISTS (2026-12-09, Lucy 1). System Events' `entire contents` of
Messages' window never shows the details panel (where Rename and Leave live):
Megan watched the panel open, the Conversation menu switched to "Hide
Details", and the tree System Events walked stayed the same 279 elements.
Messages is a Mac Catalyst app; parts of its UI only show up to an assistive
app that (a) flips the app's AXEnhancedUserInterface / AXManualAccessibility
switch, (b) walks AXChildrenInNavigationOrder as well as AXChildren, or (c)
hit-tests points on screen (AXUIElementCopyElementAtPosition). This module
does all three with nothing but the system frameworks -- no pyobjc on the
Lucys.

Read-only except `press()` and `set_text()`, which the caller uses only after
it has checked the panel shows the right chat.
"""
from __future__ import annotations

import ctypes
import subprocess
from typing import Dict, List, Optional, Tuple

_AS = ctypes.cdll.LoadLibrary(
    "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_CF = ctypes.cdll.LoadLibrary(
    "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_vp = ctypes.c_void_p
_UTF8 = 0x08000100

_CF.CFStringCreateWithCString.restype = _vp
_CF.CFStringCreateWithCString.argtypes = [_vp, ctypes.c_char_p, ctypes.c_uint32]
_CF.CFGetTypeID.restype = ctypes.c_ulong
_CF.CFGetTypeID.argtypes = [_vp]
for _f in ("CFStringGetTypeID", "CFArrayGetTypeID", "CFBooleanGetTypeID",
           "CFNumberGetTypeID"):
    getattr(_CF, _f).restype = ctypes.c_ulong
    getattr(_CF, _f).argtypes = []
_CF.CFStringGetLength.restype = ctypes.c_long
_CF.CFStringGetLength.argtypes = [_vp]
_CF.CFStringGetCString.restype = ctypes.c_bool
_CF.CFStringGetCString.argtypes = [_vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
_CF.CFArrayGetCount.restype = ctypes.c_long
_CF.CFArrayGetCount.argtypes = [_vp]
_CF.CFArrayGetValueAtIndex.restype = _vp
_CF.CFArrayGetValueAtIndex.argtypes = [_vp, ctypes.c_long]
_CF.CFEqual.restype = ctypes.c_bool
_CF.CFEqual.argtypes = [_vp, _vp]
_CF.CFHash.restype = ctypes.c_ulong
_CF.CFHash.argtypes = [_vp]

_AS.AXIsProcessTrusted.restype = ctypes.c_bool
_AS.AXUIElementCreateApplication.restype = _vp
_AS.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
_AS.AXUIElementCopyAttributeValue.restype = ctypes.c_int32
_AS.AXUIElementCopyAttributeValue.argtypes = [_vp, _vp, ctypes.POINTER(_vp)]
_AS.AXUIElementSetAttributeValue.restype = ctypes.c_int32
_AS.AXUIElementSetAttributeValue.argtypes = [_vp, _vp, _vp]
_AS.AXUIElementPerformAction.restype = ctypes.c_int32
_AS.AXUIElementPerformAction.argtypes = [_vp, _vp]
_AS.AXUIElementCopyElementAtPosition.restype = ctypes.c_int32
_AS.AXUIElementCopyElementAtPosition.argtypes = [_vp, ctypes.c_float,
                                                 ctypes.c_float, ctypes.POINTER(_vp)]
_AS.AXValueGetTypeID.restype = ctypes.c_ulong
_AS.AXValueGetValue.restype = ctypes.c_bool
_AS.AXValueGetValue.argtypes = [_vp, ctypes.c_int, _vp]

_TRUE = _vp.in_dll(_CF, "kCFBooleanTrue")


class _Pt(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


_STR_CACHE: Dict[str, int] = {}


def _cfstr(s: str):
    if s not in _STR_CACHE:
        _STR_CACHE[s] = _CF.CFStringCreateWithCString(None, s.encode("utf-8"), _UTF8)
    return _STR_CACHE[s]


def _pystr(ref) -> str:
    if not ref or _CF.CFGetTypeID(ref) != _CF.CFStringGetTypeID():
        return ""
    n = _CF.CFStringGetLength(ref) * 4 + 1
    buf = ctypes.create_string_buffer(n)
    if _CF.CFStringGetCString(ref, buf, n, _UTF8):
        return buf.value.decode("utf-8", "replace")
    return ""


def trusted() -> bool:
    return bool(_AS.AXIsProcessTrusted())


def messages_pid() -> Optional[int]:
    out = subprocess.run(["pgrep", "-x", "Messages"], capture_output=True,
                         text=True).stdout.split()
    return int(out[0]) if out else None


def app(pid: int):
    return _AS.AXUIElementCreateApplication(pid)


def attr(el, name: str):
    out = _vp()
    err = _AS.AXUIElementCopyAttributeValue(el, _cfstr(name), ctypes.byref(out))
    return out.value if err == 0 else None


def text_attr(el, name: str) -> str:
    return _pystr(attr(el, name))


def bool_attr(el, name: str) -> Optional[bool]:
    """True/False for a boolean attribute (AXEnabled ...), None if unreadable."""
    v = attr(el, name)
    if v is None:
        return None
    return bool(_CF.CFEqual(v, _TRUE))


def children(el, which: str = "AXChildren") -> List[int]:
    arr = attr(el, which)
    if not arr or _CF.CFGetTypeID(arr) != _CF.CFArrayGetTypeID():
        return []
    return [_CF.CFArrayGetValueAtIndex(arr, i) for i in range(_CF.CFArrayGetCount(arr))]


def point(el, name: str = "AXPosition") -> Optional[Tuple[float, float]]:
    v = attr(el, name)
    if not v or _CF.CFGetTypeID(v) != _AS.AXValueGetTypeID():
        return None
    p = _Pt()
    # kAXValueCGPointType = 1, kAXValueCGSizeType = 2 (same two doubles)
    if _AS.AXValueGetValue(v, 1 if name == "AXPosition" else 2, ctypes.byref(p)):
        return (p.x, p.y)
    return None


def set_true(el, name: str) -> int:
    return _AS.AXUIElementSetAttributeValue(el, _cfstr(name), _TRUE)


def press(el) -> int:
    return _AS.AXUIElementPerformAction(el, _cfstr("AXPress"))


def set_text(el, text: str) -> int:
    _AS.AXUIElementSetAttributeValue(el, _cfstr("AXFocused"), _TRUE)
    return _AS.AXUIElementSetAttributeValue(el, _cfstr("AXValue"), _cfstr(text))


def describe(el) -> Dict:
    return {"role": text_attr(el, "AXRole"), "sub": text_attr(el, "AXSubrole"),
            "title": text_attr(el, "AXTitle"), "desc": text_attr(el, "AXDescription"),
            "value": text_attr(el, "AXValue")[:120], "id": text_attr(el, "AXIdentifier"),
            "help": text_attr(el, "AXHelp")[:80], "el": el}


def walk(root, cap: int = 4000) -> List[Dict]:
    """Every element under `root`, following AXChildren AND
    AXChildrenInNavigationOrder (System Events follows only the first)."""
    out, seen, stack = [], [], [(root, 0)]
    while stack and len(out) < cap:
        el, depth = stack.pop()
        if any(_CF.CFEqual(el, s) for s in seen[-400:]):
            continue
        seen.append(el)
        d = describe(el)
        d["depth"] = depth
        out.append(d)
        kids = children(el) + children(el, "AXChildrenInNavigationOrder")
        for k in reversed(kids):
            stack.append((k, depth + 1))
    return out


def hit_test(appel, win) -> List[Dict]:
    """Hit-test a grid over the window: finds elements a tree walk can miss."""
    pos, size = point(win, "AXPosition"), point(win, "AXSize")
    if not pos or not size:
        return []
    found, keys = [], set()
    x0, y0, w, h = pos[0], pos[1], size[0], size[1]
    step = 18
    y = y0 + 4
    while y < y0 + h:
        x = x0 + 4
        while x < x0 + w:
            out = _vp()
            if _AS.AXUIElementCopyElementAtPosition(appel, x, y, ctypes.byref(out)) == 0 \
                    and out.value:
                d = describe(out.value)
                key = (d["role"], d["title"], d["desc"], d["value"][:40])
                if key not in keys:
                    keys.add(key)
                    d["at"] = (int(x), int(y))
                    found.append(d)
            x += step
        y += step
    return found


def probe_lines() -> List[str]:
    """READ-ONLY report for chat.probe(): trust, then the tree walk and the
    hit-test before and after the accessibility switches."""
    lines = ["E\ttrusted\t%s" % trusted()]
    pid = messages_pid()
    if not pid:
        return lines + ["E\tERR\tMessages isn't running"]
    a = app(pid)

    def report(tag: str):
        wins = children(a, "AXWindows")
        lines.append("%s\twindows\t%d" % (tag, len(wins)))
        for wi, win in enumerate(wins, 1):
            els = walk(win)
            lines.append("%s\twalk\t%d\t%d elements" % (tag, wi, len(els)))
            for d in els:
                if not (d["title"] or d["desc"] or d["value"] or d["id"]) \
                        and d["role"] in ("AXGroup", "AXImage", ""):
                    continue
                lines.append("%s\tw%d\t%d\t%s\t%s\t%s\t%s\t%s\t%s" % (
                    tag, wi, d["depth"], d["role"], d["sub"], d["title"], d["desc"],
                    d["value"].replace("\n", " "), d["id"]))
            for d in hit_test(a, win):
                lines.append("%s\thit\t%s\t%s\t%s\t%s\t%s\t%s" % (
                    tag, d["at"], d["role"], d["title"], d["desc"],
                    d["value"].replace("\n", " "), d["id"]))

    report("E")
    lines.append("F\tset\tAXEnhancedUserInterface=%d AXManualAccessibility=%d" % (
        set_true(a, "AXEnhancedUserInterface"), set_true(a, "AXManualAccessibility")))
    import time
    time.sleep(1.5)
    report("F")
    return lines


# --------------------------------------------------------------------------
# Finding things in a walk
# --------------------------------------------------------------------------

def find(els: List[Dict], role: str = "", ident: str = "", label: str = "",
         exact: bool = False) -> List[Dict]:
    """Elements matching every given filter. `label` is matched against
    title + description (case-insensitive; contains, or equal if exact)."""
    out = []
    lab = label.lower()
    for d in els:
        if role and d["role"] != role:
            continue
        if ident and ident not in d["id"]:
            continue
        if lab:
            texts = [d["title"].strip().lower(), d["desc"].strip().lower()]
            if exact and lab not in texts:
                continue
            if not exact and not any(lab in t for t in texts):
                continue
        out.append(d)
    return out


def front_window(a):
    wins = children(a, "AXWindows")
    return wins[0] if wins else None


def _row(tag: str, d: Dict) -> str:
    return "%s\t%d\t%s\t%s\t%s\t%s\t%s\t%s" % (
        tag, d.get("depth", 0), d["role"], d["sub"], d["title"], d["desc"],
        d["value"].replace("\n", " "), d["id"])


def _labelled(els: List[Dict]) -> List[Dict]:
    return [d for d in els if (d["title"] or d["desc"] or d["value"] or d["id"])
            or d["role"] not in ("AXGroup", "AXImage", "")]


def probe2_lines(search_for: str = "", typer=None, terms=()) -> List[str]:
    """READ-ONLY (opens and closes things, types only into the sidebar
    search box, then clears it):
      G  press the details panel's "Edit" button and read what it opens
      H  type `search_for` (a new start's number) into the sidebar search and
         read the result rows
    """
    import time
    lines = ["G\ttrusted\t%s" % trusted()]
    pid = messages_pid()
    if not pid:
        return lines + ["G\tERR\tMessages isn't running"]
    a = app(pid)
    win = front_window(a)
    before = walk(win)
    edit = find(before, label="edit", exact=True)
    lines.append("G\tedit buttons\t%d" % len(edit))
    if edit:
        lines.append("G\tpress edit\t%d" % press(edit[0]["el"]))
        time.sleep(1.2)
        item = find(walk(front_window(a)), role="AXMenuItem", ident="edit_name")
        lines.append("G\tname items\t%d" % len(item))
        if item:
            old = {(d["role"], d["title"], d["desc"], d["id"])
                   for d in walk(front_window(a))}
            lines.append("G\tpress name item\t%d" % press(item[0]["el"]))
            time.sleep(2)
            # Opened, NOT typed in: list what the name editor shows, in the
            # window and anywhere else in the app, then cancel out.
            for d in _labelled(walk(front_window(a))):
                if (d["role"], d["title"], d["desc"], d["id"]) not in old:
                    lines.append(_row("G+", d))
            for m in children(a):
                r = text_attr(m, "AXRole")
                if r in ("AXWindow", "AXSheet", "AXMenu") and not _CF.CFEqual(
                        m, front_window(a)):
                    for d in _labelled(walk(m, cap=300)):
                        lines.append(_row("Gapp", d))
            for d in find(walk(front_window(a)), role="AXTextField"):
                lines.append(_row("Gtf", d))
            cancel = find(walk(front_window(a)), label="cancel", exact=True)
            lines.append("G\tcancel buttons\t%d" % len(cancel))
            if cancel:
                lines.append("G\tpress cancel\t%d" % press(cancel[0]["el"]))
                time.sleep(1)
    # H = the sidebar search, TYPED (setting the box's value shows no results:
    # Lucy 1 2026-12-09). Each term: focus the box, type, read the list, clear.
    for term in ([search_for] if search_for else []) + list(terms):
        els = walk(front_window(a))
        box = find(els, role="AXTextField", label="search")
        if not box:
            lines.append("H\tERR\tno search box")
            break
        set_text(box[0]["el"], "")
        _AS.AXUIElementSetAttributeValue(box[0]["el"], _cfstr("AXFocused"), _TRUE)
        time.sleep(0.5)
        if typer:
            typer(term)
        tag = "Hnum" if term == search_for else "Htxt"
        time.sleep(4)
        lst = find(walk(front_window(a)), ident="CKConversationListCollectionView")
        if lst:
            for d in _labelled(walk(lst[0]["el"], cap=600))[:150]:
                lines.append(_row(tag, d))
        clear = find(walk(front_window(a)), label="clear text", exact=True)
        if clear:
            press(clear[0]["el"])
        time.sleep(1)
    return lines
