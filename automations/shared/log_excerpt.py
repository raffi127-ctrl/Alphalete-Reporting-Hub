"""The part of a log that says WHY, instead of the last fifteen lines.

WHY THIS EXISTS. Omar's and Algemar's Daily Update failed on 2026-11-30 and
the alert Lucy posted carried this:

      - [pid=70681] exception while trying to kill process: Error: kill EPERM
      - [pid=70681] <gracefully close end>
    FutureWarning: You are using a Python version 3.9 past its end of life...
    NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+...

Not one word of the actual error. The wrappers post
`read_text().splitlines()[-15:]`, and on any run that drives a browser the
last fifteen lines are ALWAYS the same teardown noise -- patchright's pid
chatter, then Python's end-of-life warnings from the alert's own interpreter
starting up. The traceback sat 40 lines above the window.

It cost an hour of digging through Lucy 2's log by hand to read a message the
alert already had in the file. An alert that is reliably unreadable is worse
than no alert: it looks like it told you something.

WHAT IT DOES INSTEAD. Find the LAST traceback and show it from "Traceback"
to the end of the exception, which is where the answer is. No traceback? Fall
back to the tail, but with the known noise dropped so the window is spent on
lines that vary.

DROPS NOISE, NEVER DROPS THE ERROR. Every pattern here is something a healthy
run also prints. A line is only noise if it says nothing about THIS run --
when in doubt it is kept, because a cluttered alert still beats a silent one.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Sequence

# Lines a run prints whether it worked or not. Matched case-insensitively on a
# substring, so a new patchright pid line does not need a new pattern.
NOISE = (
    "futurewarning",
    "notopensslwarning",
    "warnings.warn(",
    "past its end of life",
    "only supports openssl",
    "<gracefully close",
    "<process did exit",
    "temporary directories cleanup",
    "exception while trying to kill process",
    "<will force kill>",
)

_TRACEBACK = re.compile(r"^\s*Traceback \(most recent call last\)", re.I)


def is_noise(line: str) -> bool:
    low = line.lower()
    return any(p in low for p in NOISE)


def error_tail(lines: Sequence[str], limit: int = 25) -> List[str]:
    """The most useful `limit` lines of a run's output.

    A traceback wins outright: it is shown from its own first line, trimmed to
    the last `limit` so a deep stack still ends on the exception -- which is
    the one line somebody reads.
    """
    kept = [ln.rstrip() for ln in lines if ln.strip()]
    if not kept:
        return []
    starts = [i for i, ln in enumerate(kept) if _TRACEBACK.match(ln)]
    if starts:
        block = [ln for ln in kept[starts[-1]:] if not is_noise(ln)]
        # END AT THE EXCEPTION, not at the end of the block.
        #
        # A traceback's frames are indented; the exception line is not. What
        # follows it ("Call log:", a browser's own chatter, the next command's
        # output) is not part of the error, and on a deep stack a plain
        # last-N window spends the whole budget on it and cuts the one line
        # somebody reads. Found by the test: with 30 frames the returned 25
        # ended on "Call log:" and the exception was gone.
        tail_start = 1 if len(block) > 1 else 0
        last_exc = max((i for i, ln in enumerate(block[tail_start:], tail_start)
                        if ln[:1].strip() and not _TRACEBACK.match(ln)),
                       default=len(block) - 1)
        block = block[:last_exc + 1]
        return block[-limit:] if len(block) > limit else block
    quiet = [ln for ln in kept if not is_noise(ln)]
    return (quiet or kept)[-limit:]


def from_file(path, limit: int = 25) -> List[str]:
    """`error_tail` of a log file. An unreadable file is said, not raised: the
    alert it feeds is already reporting a failure and must still go out."""
    try:
        text = Path(path).read_text(errors="replace")
    except OSError as e:
        return ["(could not read %s: %s)" % (path, e)]
    return error_tail(text.splitlines(), limit=limit)
