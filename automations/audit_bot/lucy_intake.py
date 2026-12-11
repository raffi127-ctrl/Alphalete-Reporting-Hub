"""Lucy -> 2nd Round Interview Auditor hand-off.

WHY (Megan, 2026-12-10). Reps record 2nd rounds in Voice Memos. Sending one to
the auditor meant: save it to Files, open Slack, find the Lucy Interview
Auditor chat, attach the file. Slack's share sheet (Voice Memos -> Share ->
Slack) skips app chats, so the auditor never shows up there. The plain "Lucy"
account (U0BCFGCR5PV, a real Slack user) does show up. Lucy Reporting
(U0BCG8F9B5Z), the account every report posts as, is an app and does NOT, which
Megan's first test proved (2026-12-10: her memo landed in her chat with
U0BCFGCR5PV). So reps share the memo straight to Lucy, and this job passes it
to the auditor:

  1. files.list on Lucy's token: audio a rep shared in a 1:1 chat with Lucy
     (conversations.open on the uploader gives Lucy's chat with them; the
     file must be in that chat).
  2. Download it (Lucy's token), post the auditor's usual "Got it - running
     the audit" in the rep's chat with the auditor bot.
  3. Queue it exactly the way the bot's own slack_watcher does: an entry in
     .runtime/slack_pending.json, then the file renamed into inbox/. From
     there the bot grades it and posts the scorecard in the rep's auditor
     chat - owner question, held scorecards, Raf's copy, B2B all unchanged.
  4. Lucy answers in her chat with the rep: scorecard is on its way.
  5. One line per hand-off in .runtime/lucy_intake.jsonl. scorecards.py
     reads it to credit the rep: the bot can't see files in Lucy's chats, so
     its files.list lookup would leave these audits on no one.

The scorecard stays private: it only ever goes to the rep's own auditor chat.

Runs every minute on Lucy 1 (where the bot lives) via the standalone
com.alphalete.lucy-audit-intake LaunchAgent. Pure Slack API + local files: no
browser, no window, no Sheet.

    python -m automations.audit_bot.lucy_intake --dry-run    # show, touch nothing
    python -m automations.audit_bot.lucy_intake               # live (Lucy 1)

First live run BASELINES (hands off nothing already sitting in Lucy's chats).
Reads with Lucy's OWN user token (xoxp, user scopes files:read + im:write +
chat:write; Slack app "Lucy Inbox" installed by that account), kept at
~/.config/recruiting-report/slack-lucy-inbox-token on Lucy 1 - installed with
`lucy set_cred_file slack-lucy-inbox-token <xoxp-...> --machine "Lucy 1"`.
No token file -> the tick logs that and does nothing. Any run refuses unless
the token is that Lucy (on anyone else's it would list THEIR files). Lucy's
chat list is never read - only her chat with the person who sent the file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

LUCY_USER_ID = "U0BCFGCR5PV"      # plain "Lucy" — the one in the share sheet
LUCY_TOKEN_PATH = Path.home() / ".config" / "recruiting-report" / "slack-lucy-inbox-token"
NEEDED_SCOPES = ("files:read", "im:write", "chat:write")

BOT_ROOT = Path.home() / "2nd-rd-audits"   # main (AO) instance on Lucy 1
RUNTIME = BOT_ROOT / ".runtime"
INBOX = BOT_ROOT / "inbox"
STAGING = BOT_ROOT / ".lucy_intake_staging"   # same disk as inbox/: rename is atomic
PENDING = RUNTIME / "slack_pending.json"
COMPLETIONS = RUNTIME / "completions.jsonl"
REJECTED = RUNTIME / "rejected"
LEDGER = RUNTIME / "lucy_intake.jsonl"

_DIR = Path.home() / ".config" / "lucy-audit-intake"
_STATE = _DIR / "state.json"
_LOCK = _DIR / "lucy_audit_intake.lock"

# Same list as the bot's slack_watcher.AUDIO_VIDEO_EXTS.
AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".amr", ".3gp",
              ".3gpp", ".mp4", ".mov", ".m4v", ".webm"}

CATCHUP_OVERLAP = 600            # re-read 10 min behind the watermark
MAX_CATCHUP = 3 * 86400          # never look back more than 3 days
MAX_TRIES = 3                    # ticks a download may fail before Lucy says so
GUARD_SECONDS = 90 * 60          # keep the queue entry alive this long
KEEP_SEEN_DAYS = 7

# Same words the bot uses when a rep uploads in its own chat.
ACK_TEXT = ":hourglass_flowing_sand: Got `{name}` — running the audit (~60-90 sec)…"
LUCY_RECEIPT = (":white_check_mark: Got your recording. Your scorecard will show up "
                "in your chat with *Lucy Interview Auditor*.")
LUCY_FAILED = (":warning: I couldn't open that recording. Please share it to me "
               "again from Voice Memos.")


# ---- small helpers ------------------------------------------------------------
def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def safe_stem(name: str) -> str:
    """Byte-for-byte the bot's slack_watcher.safe_stem."""
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def is_audio(f: dict) -> bool:
    ext = Path(f.get("name") or "").suffix.lower()
    mime = (f.get("mimetype") or "").lower()
    return ext in AUDIO_EXTS or mime.startswith("audio/") or mime.startswith("video/")


def prefix_for(f: dict) -> str:
    """'slack-<created>_<6 digits>' - the two-segment key audit.py and
    post_completion_to_slack parse. The 6 digits come from the file id, so a
    re-run maps the same file to the same key, and it can't collide with the
    bot's own keys (those use the message ts)."""
    created = int(float(f.get("created") or time.time()))
    tail = int(hashlib.sha1((f.get("id") or "").encode()).hexdigest(), 16) % 1_000_000
    return f"slack-{created}_{tail:06d}"


def inbox_name_for(f: dict) -> str:
    name = f"{prefix_for(f)}_{safe_stem(f.get('name') or 'audio')}"
    if not Path(name).suffix:
        mime = (f.get("mimetype") or "").lower()
        name += ".mp4" if mime.startswith("video/") else ".m4a"
    return name


def lucy_dm_of(f: dict, dm_with: Callable[[str], Optional[str]]) -> Optional[str]:
    """The 1:1 chat with Lucy this file was shared in by its uploader, or None.
    dm_with(user) -> Lucy's DM channel id with that user (None if unknown)."""
    uploader = f.get("user")
    ims = f.get("ims") or []
    if not uploader or uploader == LUCY_USER_ID or not ims:
        return None
    dm = dm_with(uploader)
    return dm if dm and dm in ims else None


# ---- lock + state -------------------------------------------------------------
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def acquire_lock() -> bool:
    _LOCK.parent.mkdir(parents=True, exist_ok=True)
    if _LOCK.exists():
        try:
            old = int(_LOCK.read_text().strip() or "0")
        except ValueError:
            old = 0
        if old and old != os.getpid() and _pid_alive(old):
            return False
    _LOCK.write_text(str(os.getpid()))
    return True


def release_lock() -> None:
    try:
        if _LOCK.read_text().strip() == str(os.getpid()):
            _LOCK.unlink()
    except OSError:
        pass


def load_state(path: Path = _STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: Path = _STATE) -> None:
    cutoff = time.time() - KEEP_SEEN_DAYS * 86400
    seen = state.get("seen") or {}
    state["seen"] = {k: v for k, v in seen.items() if (v.get("at") or 0) >= cutoff}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ---- the bot's queue file -------------------------------------------------------
# slack_watcher reads and rewrites slack_pending.json on its own (and returns {}
# when a read fails). So: never write after a failed read, and write atomically
# so it can never read half a file of ours.
def read_pending(path: Path = PENDING, tries: int = 5) -> Optional[dict]:
    for i in range(tries):
        try:
            if not path.exists():
                return {}
            return json.loads(path.read_text())
        except ValueError:
            time.sleep(0.2 * (i + 1))      # caught it mid-write: try again
        except OSError:
            time.sleep(0.2 * (i + 1))
    return None


def write_pending(data: dict, path: Path = PENDING) -> None:
    tmp = path.with_name(path.name + ".lucy-intake.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def ensure_pending(key: str, entry: dict, path: Path = PENDING) -> bool:
    """Put key in the queue file and read it back. False if the file can't be
    read cleanly (then nothing is written)."""
    for _ in range(3):
        data = read_pending(path)
        if data is None:
            return False
        if key in data:
            return True
        data[key] = entry
        write_pending(data, path)
        time.sleep(0.3)
        again = read_pending(path)
        if again is not None and key in again:
            return True
    return False


def completed_names(path: Path = COMPLETIONS) -> set:
    out = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.add(json.loads(line).get("audio_filename") or "")
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def read_ledger(path: Path = LEDGER) -> List[dict]:
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return rows


def guard_queue(now: float, *, ledger: Optional[List[dict]] = None,
                done: Optional[set] = None, pending_path: Path = PENDING,
                rejected_dir: Path = REJECTED) -> int:
    """If the bot rewrote slack_pending.json from a copy it read just before
    ours landed, our entry is gone and the scorecard would never post. Until
    the audit is recorded in completions.jsonl, put it back. Returns how many
    were restored."""
    ledger = read_ledger() if ledger is None else ledger
    done = completed_names() if done is None else done
    restored = 0
    for row in ledger:
        if now - (row.get("at") or 0) > GUARD_SECONDS:
            continue
        name = row.get("inbox_name") or ""
        if not name or name in done or (rejected_dir / name).exists():
            continue
        data = read_pending(pending_path)
        if data is None:
            return restored
        if row["prefix"] not in data:
            if ensure_pending(row["prefix"], row["pending"], pending_path):
                restored += 1
                log(f"restored queue entry {row['prefix']} ({row.get('original_name')})")
    return restored


# ---- Slack ---------------------------------------------------------------------
def lucy_token(path: Optional[Path] = None) -> Optional[str]:
    """Lucy's own xoxp token, or None when it isn't installed here."""
    path = path or LUCY_TOKEN_PATH
    try:
        tok = path.read_text(encoding="utf-8-sig").lstrip("\ufeff").strip()
    except OSError:
        return None
    return tok or None


def lucy_client(token: str):
    import ssl
    import certifi
    from slack_sdk import WebClient
    return WebClient(token=token, ssl=ssl.create_default_context(cafile=certifi.where()))


def bot_token(runtime: Path = RUNTIME) -> Optional[str]:
    """The auditor bot's xoxb- token from its own .env (never printed)."""
    env = runtime / ".env"
    try:
        for ln in env.read_text(encoding="utf-8").splitlines():
            if "=" not in ln:
                continue
            val = ln.split("=", 1)[1].strip().strip("'\"")
            if val.startswith("xoxb-"):
                return val
    except OSError:
        return None
    return None


def bot_client(token: str):
    import ssl
    import certifi
    from slack_sdk import WebClient
    return WebClient(token=token, ssl=ssl.create_default_context(cafile=certifi.where()))


def dm_finder(cl) -> Callable[[str], Optional[str]]:
    """user id -> Lucy's DM channel with them (conversations.open: im:write,
    returns the existing chat). Cached for the tick."""
    cache: Dict[str, Optional[str]] = {}

    def dm_with(user: str) -> Optional[str]:
        if user not in cache:
            try:
                cache[user] = cl.conversations_open(users=user)["channel"]["id"]
            except Exception as e:  # noqa: BLE001
                log(f"  couldn't open Lucy's chat with {user}: {type(e).__name__}: {e}")
                cache[user] = None
        return cache[user]
    return dm_with


MAX_PAGES = 50   # 100 files a page. Lucy sees every report picture posted in her
                 # channels (~11 a minute), so a 10-min tick is ~2 pages, but a
                 # --since catch-up of a couple of hours is well past 10 (12/10:
                 # a 10-page cap cut off Megan's 4:52 test memo).


def list_recent_files(cl, ts_from: int, max_pages: int = MAX_PAGES) -> List[dict]:
    """Every file Lucy can see created since ts_from, newest first. Slack
    returns newest first, so a cut-off listing loses the OLDEST files: say so
    in the log rather than skipping them quietly."""
    files, page, pages = [], 1, 1
    while page <= max_pages:
        r = cl.files_list(ts_from=ts_from, count=100, page=page)
        files += r.get("files") or []
        pages = (r.get("paging") or {}).get("pages") or 1
        if page >= pages:
            break
        page += 1
    if pages > max_pages:
        log(f"WARNING: {pages} pages of files since "
            f"{datetime.fromtimestamp(ts_from):%m/%d %H:%M}; read only {max_pages} "
            "- the oldest ones were not checked")
    return files


def download(url: str, token: str, dest: Path, expected: int = 0) -> Tuple[bool, str]:
    """Same checks as the bot's handle_file_shared: not an HTML login page, not
    a truncated file."""
    import requests
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {token}"},
                         timeout=300, stream=True)
        r.raise_for_status()
        ctype = (r.headers.get("content-type") or "").lower()
        if "text/html" in ctype or "text/plain" in ctype:
            return False, f"got {ctype}, not audio"
        with open(dest, "wb") as fh:
            for chunk in r.iter_content(chunk_size=64 * 1024):
                if chunk:
                    fh.write(chunk)
        with open(dest, "rb") as fh:
            head = fh.read(64)
        if head.lstrip().lower().startswith((b"<!doctype html", b"<html")):
            dest.unlink(missing_ok=True)
            return False, "body is HTML"
        size = dest.stat().st_size
        if expected and size < expected * 0.5 and size < 200 * 1024:
            dest.unlink(missing_ok=True)
            return False, f"only {size:,} of {expected:,} bytes"
        return True, f"{size:,} bytes"
    except Exception as e:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        return False, f"{type(e).__name__}: {e}"


# ---- one recording ----------------------------------------------------------------
def hand_off(f: dict, lucy_dm: str, *, lucy, bot, token: str, now: float,
             row: dict, downloader: Callable = download) -> Tuple[str, str]:
    """('done'|'retry', detail). Nothing reaches inbox/ until the queue entry
    is in place, so the bot can't grade a file it doesn't know where to answer.
    `row` is this file's state: a retry reuses the ack already posted."""
    rep = f["user"]
    name = f.get("name") or "audio"
    inbox_name = inbox_name_for(f)
    key = prefix_for(f)
    staged = STAGING / inbox_name

    ok, why = downloader(f.get("url_private_download") or f.get("url_private") or "",
                         token, staged, int(f.get("size") or 0))
    if not ok:
        return "retry", f"download: {why}"

    if not row.get("bot_dm"):
        row["bot_dm"] = bot.conversations_open(users=rep)["channel"]["id"]
    bot_dm = row["bot_dm"]
    if not row.get("ack_ts"):
        row["ack_ts"] = bot.chat_postMessage(
            channel=bot_dm, text=ACK_TEXT.format(name=name)).get("ts")
    entry = {"channel": bot_dm, "thread_ts": row["ack_ts"], "user": rep,
             "original_name": name, "received_at": datetime.now().isoformat(),
             "via": "lucy_dm"}
    if not ensure_pending(key, entry):
        return "retry", "couldn't write slack_pending.json cleanly"

    INBOX.mkdir(parents=True, exist_ok=True)
    os.replace(staged, INBOX / inbox_name)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now, "file_id": f.get("id"), "user": rep,
                             "original_name": name, "inbox_name": inbox_name,
                             "prefix": key, "bot_dm": bot_dm, "lucy_dm": lucy_dm,
                             "pending": entry}) + "\n")
    try:
        lucy.chat_postMessage(channel=lucy_dm, text=LUCY_RECEIPT)
    except Exception as e:  # noqa: BLE001 — the audit is queued; the receipt is a nicety
        log(f"  Lucy receipt failed (audit still queued): {type(e).__name__}: {e}")
    return "done", f"{inbox_name} -> auditor chat {bot_dm}"


# ---- the tick ------------------------------------------------------------------------
def pick(files: List[dict], dm_with: Callable[[str], Optional[str]],
         seen: dict) -> List[Tuple[dict, str]]:
    out = []
    for f in sorted(files, key=lambda x: x.get("created") or 0):
        if not is_audio(f):
            continue
        row = seen.get(f.get("id") or "")
        if row and row.get("status") in ("done", "gave_up"):
            continue
        dm = lucy_dm_of(f, dm_with)
        if dm:
            out.append((f, dm))
    return out


def run(dry_run: bool = False, since: Optional[float] = None) -> int:
    now = time.time()
    ltoken = lucy_token()
    if not ltoken:
        log(f"no Lucy token at {LUCY_TOKEN_PATH} yet — nothing to read "
            "(install: lucy set_cred_file slack-lucy-inbox-token <xoxp-...>)")
        return 0
    lucy = lucy_client(ltoken)
    who = lucy.auth_test()
    scopes = {s.strip() for s in (who.headers.get("x-oauth-scopes") or "").split(",")}
    missing = [s for s in NEEDED_SCOPES if s not in scopes]
    if missing:
        log(f"Lucy's Slack token is missing {', '.join(missing)} — nothing to do until "
            "they're added (OAuth & Permissions -> User Token Scopes -> Reinstall).")
        return 2
    if who.get("user_id") != LUCY_USER_ID:
        # Even a dry run: on anyone else's token it would list THEIR files.
        log(f"This machine's Slack token is {who.get('user')} ({who.get('user_id')}), "
            f"not Lucy ({LUCY_USER_ID}) — wrong token in {LUCY_TOKEN_PATH}.")
        return 2

    state = load_state()
    if "watermark" not in state and not dry_run:
        # Later ticks re-read CATCHUP_OVERLAP behind the watermark, so mark what
        # is already in that window as handled: nothing from before go-live.
        state["watermark"] = now
        state["seen"] = {f["id"]: {"status": "done", "detail": "baseline (before go-live)",
                                   "at": now}
                         for f in list_recent_files(lucy, int(now - 2 * CATCHUP_OVERLAP))
                         if f.get("id") and is_audio(f)}
        save_state(state)
        log(f"first run: baseline set ({len(state['seen'])} earlier recording(s) left alone)")
        return 0
    watermark = state.get("watermark", now - 3600)
    ts_from = int(max(watermark - CATCHUP_OVERLAP, now - MAX_CATCHUP))
    if since is not None:
        # One-off catch-up (e.g. recordings sent before Lucy's token was in place).
        # Still capped at MAX_CATCHUP; anything already handed off stays done.
        ts_from = int(max(since, now - MAX_CATCHUP))

    files = list_recent_files(lucy, ts_from)
    seen = state.setdefault("seen", {})
    todo = pick(files, dm_finder(lucy), seen)
    log(f"{len(files)} file(s) since {datetime.fromtimestamp(ts_from):%m/%d %H:%M}; "
        f"{len(todo)} recording(s) shared to Lucy to hand off")

    if dry_run:
        for f, dm in todo:
            log(f"  WOULD hand off: {f.get('name')} from {f.get('user')} "
                f"({int(f.get('size') or 0):,} bytes) -> {inbox_name_for(f)}")
        picked = {f.get("id") for f, _ in todo}
        for f in files:
            if is_audio(f) and f.get("id") not in picked:
                log(f"  skip: {f.get('name')} from {f.get('user')} ims={f.get('ims')} "
                    f"(not a rep's upload in a 1:1 chat with Lucy, or already done)")
        return 0

    token = bot_token()
    if not token:
        log(f"no xoxb- bot token in {RUNTIME / '.env'} — is the auditor on this machine?")
        return 2
    bot = bot_client(token)

    for f, dm in todo:
        fid = f.get("id") or ""
        row = seen.setdefault(fid, {"tries": 0})
        row["at"] = now
        try:
            status, detail = hand_off(f, dm, lucy=lucy, bot=bot, token=ltoken,
                                      now=now, row=row)
        except Exception as e:  # noqa: BLE001 — one bad file never stops the rest
            status, detail = "retry", f"{type(e).__name__}: {e}"
        if status == "retry":
            row["tries"] = row.get("tries", 0) + 1
            if row["tries"] >= MAX_TRIES:
                status = "gave_up"
                try:
                    lucy.chat_postMessage(channel=dm, text=LUCY_FAILED)
                except Exception:  # noqa: BLE001
                    pass
        row["status"] = status
        row["detail"] = detail
        log(f"  {status}: {f.get('name')} from {f.get('user')} — {detail}")
        save_state(state)

    guard_queue(now)
    state["watermark"] = now
    save_state(state)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="list what would be handed off; download, post and write nothing")
    ap.add_argument("--since", metavar="'YYYY-MM-DD HH:MM'",
                    help="one run only: also pick up recordings sent since this time "
                         "(this machine's clock), e.g. ones sent before the token was in")
    args = ap.parse_args(argv)
    since = None
    if args.since:
        since = datetime.strptime(args.since.strip(), "%Y-%m-%d %H:%M").timestamp()
    if not acquire_lock():
        log("another run is still going — skipping this tick")
        return 0
    try:
        return run(dry_run=args.dry_run, since=since)
    finally:
        release_lock()


if __name__ == "__main__":
    sys.exit(main())
