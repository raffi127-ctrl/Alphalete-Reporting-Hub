"""Local text outbox — a sheet-free handoff from a capture job to the poller.

Why this exists (2026-10-26): text_dispositions rows ride the Mini Control
Google Sheet, and that workbook stopped answering (every read and write timed
out at 180s). Lucy 2's NDS/Box texts sat 'queued' for hours, and every nds_oof
tick spent ~9 minutes per enqueue, so the knocks boards posted 20-40 minutes
late. Slack never broke — it doesn't touch the sheet. This gives texts the
same property.

Both halves live on the same machine (the capture job and the poller), so a
directory is all the queue we need: the job drops a ticket naming the manifest,
the poller drains the directory every loop — before AND after the sheet poll —
and sends through _action_text_dispositions, the identity that holds the
macOS Messages grant. Sends are idempotent (text_post drops a .sent marker),
so a retry after a crash can't double-text.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import shutil
from pathlib import Path
from typing import Callable, List, Tuple

OUTBOX_DIR = Path.home() / ".config" / "recruiting-report" / "text_outbox"
#: Held for a whole drain. The Mini Control TEXT lane drains this; the main lane
#: drains it only while the text lane is down (mini_control._text_lane_live).
#: Two drainers would both send the oldest ticket — the manifest's .sent marker
#: (checked under the Messages lock) already stops a double text, and this
#: makes the second drainer step aside instead of even trying.
DRAIN_LOCK_NAME = "drain.lock"           # inside OUTBOX_DIR (not *.json)
MAX_ATTEMPTS = 30          # ~1h of 2-min polls before a ticket is parked
#: Knocks board / gaps texts go stale: a backed-up lane must not dump an hour of
#: old boards into the chats at once (Carlos 2026-12-31, the 5:00-6:00 boards
#: stuck behind "Too many open files"). Older than this -> parked, not sent.
STALE_AFTER_MIN = {"nds_oof": 25}
_Send = Callable[[str], Tuple[bool, str]]


def drop(manifest_path, by: str, day: str | None = None) -> Path:
    """Queue one manifest for the poller. Returns the ticket path."""
    p = Path(manifest_path)
    day = day or p.parent.name          # manifests live under <out>/<YYYY-MM-DD>/
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    ticket = OUTBOX_DIR / ("%s_%s.json" % (stamp, p.stem))
    ticket.write_text(json.dumps({
        "manifest": p.name, "day": day, "by": by,
        "queued_at": dt.datetime.now().isoformat(timespec="seconds"),
        "attempts": 0, "last_error": ""}, indent=1))
    return ticket


def pending() -> List[Path]:
    if not OUTBOX_DIR.is_dir():
        return []
    return sorted(p for p in OUTBOX_DIR.glob("*.json") if p.is_file())


@contextlib.contextmanager
def _drain_lock():
    """Yields True if this process may drain now, False if another one is."""
    try:
        import fcntl
    except ImportError:          # Windows: no flock, and no Messages to race
        yield True
        return
    try:
        OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(OUTBOX_DIR / DRAIN_LOCK_NAME),
                     os.O_CREAT | os.O_RDWR, 0o644)
    except Exception:  # noqa: BLE001 — a lock problem must not stop texts
        yield True
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        os.close(fd)             # closing releases the flock


def drain(send: _Send, *, log: Callable[[str], None] = print,
          max_attempts: int = MAX_ATTEMPTS) -> Tuple[int, int]:
    with _drain_lock() as mine:
        if not mine:
            n = len(pending())
            log("[outbox] another poller is draining — leaving %d ticket(s) to it" % n)
            return 0, n
        return _drain(send, log=log, max_attempts=max_attempts)


def _stale(info: dict, now: "dt.datetime | None" = None) -> bool:
    limit = STALE_AFTER_MIN.get(str(info.get("by") or ""))
    if not limit:
        return False
    try:
        at = dt.datetime.fromisoformat(str(info.get("queued_at") or ""))
    except ValueError:
        return False
    return ((now or dt.datetime.now()) - at).total_seconds() > limit * 60


def _drain(send: _Send, *, log: Callable[[str], None] = print,
           max_attempts: int = MAX_ATTEMPTS) -> Tuple[int, int]:
    """Send every pending ticket, oldest first. Returns (sent, still_pending).

    `send` is the poller's text_dispositions action: it takes "<manifest> <day>"
    and returns (ok, message). A ticket is removed on ok (including "already
    sent"); otherwise its attempt count is bumped and it is retried next loop,
    until max_attempts parks it under failed/ so a bad manifest can't block
    the ones behind it."""
    sent = left = 0
    for ticket in pending():
        try:
            info = json.loads(ticket.read_text())
        except Exception as e:  # noqa: BLE001 — a half-written ticket
            log("[outbox] %s unreadable (%s) — parked" % (ticket.name, type(e).__name__))
            _park(ticket)
            continue
        if _stale(info):
            log("[outbox] %s (by %s) queued %s -- too old, parked unsent"
                % (info.get("manifest"), info.get("by"), info.get("queued_at")))
            _park(ticket)
            continue
        args = "%s %s" % (info.get("manifest", ""), info.get("day", ""))
        try:
            ok, msg = send(args.strip())
        except Exception as e:  # noqa: BLE001
            ok, msg = False, "%s: %s" % (type(e).__name__, str(e)[:200])
        if ok:
            log("[outbox] %s (by %s): %s" % (info.get("manifest"), info.get("by"), msg))
            ticket.unlink(missing_ok=True)
            sent += 1
            _note_delivered(info, msg, log)
            continue
        info["attempts"] = int(info.get("attempts") or 0) + 1
        info["last_error"] = msg[:300]
        log("[outbox] %s attempt %d FAILED: %s" % (info.get("manifest"), info["attempts"], msg[:200]))
        if info["attempts"] >= max_attempts:
            ticket.write_text(json.dumps(info, indent=1))
            _park(ticket)
            log("[outbox] %s parked after %d attempts" % (info.get("manifest"), info["attempts"]))
            continue
        ticket.write_text(json.dumps(info, indent=1))
        left += 1
    return sent, left


#: Reports whose whole delivery IS the text this outbox sends, so the send
#: closes their open alert. The run itself exits minutes before the text
#: leaves -- it only drops a ticket -- so at exit nothing could confirm it and
#: the ticket sat open ("ran clean, but nothing can confirm it DELIVERED").
#: Megan 2026-12-17: "build a confirmation ... so these can get green checked
#: once they're out". Only reports listed here close on a send: for one that
#: texts several offices, one office's text is not the whole delivery.
CLOSE_ON_SEND = frozenset({"text_bundles"})


def _note_delivered(info: dict, msg: str, log: Callable[[str], None] = print) -> None:
    """A CLOSE_ON_SEND report's ticket just went out: note it in the delivery
    ledger (the proof delivery_check reads) and close its alert now. Any other
    report's ticket is left exactly as before. Best-effort: never stops the
    drain."""
    by = str(info.get("by") or "").strip()
    if by not in CLOSE_ON_SEND:
        return
    try:
        from automations.shared import delivery_ledger
        delivery_ledger.record("imessage", str(info.get("manifest") or "text"),
                               report_id=by, detail=str(msg or ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        from automations.day_orchestrator import hub_publish
        from automations.shared import delivery_check
        name = delivery_check._report(by).get("display_name") or by
        hub_publish._clear_failure(by, name)
    except Exception as e:  # noqa: BLE001
        log("[outbox] %s: sent, but its alert didn't close (%s)" % (by, type(e).__name__))


def _park(ticket: Path) -> None:
    failed = OUTBOX_DIR / "failed"
    failed.mkdir(parents=True, exist_ok=True)
    shutil.move(str(ticket), str(failed / ticket.name))
