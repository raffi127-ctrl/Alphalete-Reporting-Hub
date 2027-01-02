"""Shared Slack-post utilities for reports that reply in the daily
'Metrics M/DD' thread in #alphalete-sales.

Each report:
  1. Finds today's parent thread (or fails with a friendly 'no header
     posted yet' error so the user knows what to do).
  2. Replies in that thread with an image + 'Report Name' comment.
  3. Adds a reaction emoji on the parent thread, matching Eve's
     manual flow (each metric has its own emoji on the parent post —
     e.g. 🔄 Ongoing Cancel, ❎ Disconnected New Internets).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import ssl
from typing import Optional
import time
from pathlib import Path

CHANNEL_ID = os.environ.get("METRICS_CHANNEL_ID", "C068PH3RFSM")  # default #alphalete-sales; override via METRICS_CHANNEL_ID (e.g. Rashad's private #elevate-sales) — read at import so subprocesses pick it up
# Optional per-office label appended to the Metrics header, e.g. "Salik Mallick".
# REQUIRED when two offices post to the SAME channel (Salik + Hammad both in
# #elite-prime-sales) so each gets its OWN thread and you can tell them apart —
# ensure_metrics_thread adds it to the header, find_metrics_thread_ts requires it
# so an office finds ITS thread, not the other's. Unset = original single-office
# behaviour, unchanged. Read at import so metric subprocesses inherit it.
HEADER_LABEL = os.environ.get("METRICS_HEADER_LABEL", "").strip()
# Raf 8/23 (Loom): everything that lands in #alphalete-sales ALSO lands in
# #alphalete-lvl1-chat — same parents, same replies, its own copy of each thread
# (Slack can't share a thread across channels). Keyed by the PRIMARY channel so
# other offices' channels (Rashad's via METRICS_CHANNEL_ID, per-office
# channel_id args, offices that swap smp.CHANNEL_ID) never mirror. Lucy must be
# a member of every mirror channel (lvl1 is private). Kill switch:
# ALPHALETE_MIRROR_OFF=1 turns all mirroring off without a code change.
MIRROR_CHANNELS = {
    "C068PH3RFSM": ["C09JG28CD27"],   # #alphalete-sales -> #alphalete-lvl1-chat
}


# RUN-TIME mirrors, on top of the table above: METRICS_MIRROR_CHANNELS (comma-
# separated channel ids) is set by office_metrics.runner from
# offices.EXTRA_CHANNEL_PLANS, and is how an office posts its daily thread into a
# SECOND channel without pulling Tableau twice. Megan 2026-09-15: trang's two
# FRESH SUCCESS channels were running as two full fan-out passes — 18 metric
# subprocesses, ~7 minutes, the same numbers pulled twice — when the second
# channel only ever wanted a copy of the first. The env list applies ONLY to the
# run's primary channel (METRICS_CHANNEL_ID), so a module that posts somewhere
# else on purpose can never mirror by accident. [[project_trang_fresh_success]]
def _env_mirror_channels(channel_id: str) -> list:
    ids = [c.strip() for c in
           os.environ.get("METRICS_MIRROR_CHANNELS", "").split(",") if c.strip()]
    if not ids:
        return []
    primary = (os.environ.get("METRICS_CHANNEL_ID") or CHANNEL_ID or "").strip()
    if (channel_id or CHANNEL_ID) != primary:
        return []
    return [c for c in ids if c != primary]


def mirror_channels(channel_id: str) -> list:
    """The channels `channel_id`'s posts must be copied into ([] for most)."""
    if os.environ.get("ALPHALETE_MIRROR_OFF", "") == "1":
        return []
    out = list(MIRROR_CHANNELS.get(channel_id or "", []))
    for cid in _env_mirror_channels(channel_id):
        if cid not in out:
            out.append(cid)
    return out
TOKEN_PATH = Path.home() / ".config" / "recruiting-report" / "slack-user-token"
# Token for the automated-reports identity 'Lucy' (alphaletereporting@gmail.com)
# used to DM finished reports so they come FROM Lucy, not the person running it.
BOT_TOKEN_PATH = Path.home() / ".config" / "recruiting-report" / "slack-bot-token"


class SlackPostError(RuntimeError):
    pass


def _load_token() -> str:
    """Read the xoxp- token from env var or file.

    Reads the file as utf-8-sig (auto-strips a leading BOM) because
    Windows Notepad + PowerShell 5.x's Set-Content default to writing
    UTF-8 *with* BOM. A BOM in the token corrupts the
    'Authorization: Bearer <token>' header — slack_sdk then crashes with
    'UnicodeEncodeError: latin-1 codec can't encode character \\ufeff'
    when urllib tries to send the request (Eve, 2026-05-28).
    """
    tok = os.environ.get("SLACK_USER_TOKEN")
    if tok:
        return tok.lstrip("﻿").strip()
    if TOKEN_PATH.exists():
        return TOKEN_PATH.read_text(encoding="utf-8-sig").strip()
    raise SlackPostError(
        f"No Slack user token found. Save it to {TOKEN_PATH} or set "
        f"SLACK_USER_TOKEN env var. See "
        f"automations/ongoing_cancel/SETUP.md for one-time install steps."
    )


# --------------------------------------------------------------------------
# Transient Slack reads
# --------------------------------------------------------------------------
# 2026-09-20: the Country board's review link never reached #revision-emails.
# Slack answered the gate's conversations.history with a body that stopped
# halfway — http.client.IncompleteRead(66316 bytes read, 115436 more expected)
# — and the report died AFTER the PDF was already built and in Drive. The
# slack_sdk client does retry connectivity errors out of the box, but a
# truncated BODY is not on its list (URLError / ConnectionResetError /
# RemoteDisconnected), so a half-read answer goes straight up as an exception.
#
# Only READS are retried, and that restriction is the whole point. An
# IncompleteRead means Slack already had the request and was answering it, so
# re-sending a chat.postMessage would post the message a second time — and for
# the review gates a duplicate post is worse than none: the checker reads the
# NEWEST post, so a checkmark left on the older one would silently never send.
_READ_ONLY_SUFFIXES = (".history", ".replies", ".list", ".info", ".members",
                       ".lookupByEmail", ".test")
_READ_ONLY_PREFIXES = ("search.",)


def _is_read_only_call(url: str) -> bool:
    """Is this Slack API url a call that changes nothing, and is therefore safe
    to send again? Matched on the API method (the last path segment), never on
    the whole url — a channel id or a cursor in the query string must not be
    able to make a posting call look like a reading one."""
    method = (url or "").rsplit("/", 1)[-1].split("?", 1)[0]
    return (method.endswith(_READ_ONLY_SUFFIXES)
            or method.startswith(_READ_ONLY_PREFIXES))


# 2026-09-21: cody_metrics lost Rep Activations + Sales 6+ Days Out at 08:15 —
# "_ssl.c:1112: The handshake operation timed out" on BOTH, one a read
# (conversations.history), one a write (files.completeUploadExternal). slack_sdk
# retries a URLError ONCE, and each try waits 30s for the handshake, so a blip
# a little over a minute long outlasts it. Lucy 1's logs show the same error on
# 17 of the last 18 days (rc-autoread, sara-down, org-board review, country board).
#
# A connection that never OPENED is safe to re-send even for a post: the TLS
# handshake (or DNS, or a refused connect) happens before a single byte of the
# request goes out, so Slack never saw it and nothing can double-post. That is
# the one exception to reads-only above, and it is matched narrowly — a timeout
# while SENDING or READING says "timed out"/"write operation", never "handshake".
def _never_reached_slack(error) -> bool:
    import socket
    from urllib.error import URLError
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
        return True
    if (isinstance(reason, (socket.timeout, TimeoutError, ssl.SSLError))
            and "handshake" in str(reason).lower()):
        return True
    return isinstance(reason, OSError) and _raised_before_sending(reason)


# Where the error was RAISED settles it when the message doesn't say. macOS can
# end a stalled handshake with a plain "[Errno 60] Operation timed out", no word
# "handshake" in it (Lucy 3, rep_knock_threads, 2026-12-20 4:09 PM: one blip, a
# FAILED alert, clean again ten minutes later). Raised inside ssl's do_handshake
# or socket's create_connection = before the first request byte. A timeout while
# sending or reading is raised from send/recv frames, never these.
_PRE_REQUEST_FRAMES = {("ssl.py", "do_handshake"), ("socket.py", "create_connection")}


def _raised_before_sending(exc) -> bool:
    tb = getattr(exc, "__traceback__", None)
    while tb is not None:
        code = tb.tb_frame.f_code
        if (os.path.basename(code.co_filename), code.co_name) in _PRE_REQUEST_FRAMES:
            return True
        tb = tb.tb_next
    return False


_RETRY_HANDLERS = None
UPLOAD_CONNECT_RETRIES = 4


def _retry_handlers():
    """slack_sdk's own handlers plus one for truncated read responses and one
    for connections that never opened."""
    global _RETRY_HANDLERS
    if _RETRY_HANDLERS is None:
        from http.client import IncompleteRead
        from slack_sdk.http_retry import RetryHandler, default_retry_handlers

        class _TruncatedReadRetryHandler(RetryHandler):
            def _can_retry(self, *, state, request, response=None, error=None):
                return (isinstance(error, IncompleteRead)
                        and _is_read_only_call(getattr(request, "url", "")))

        class _NeverConnectedRetryHandler(RetryHandler):
            def _can_retry(self, *, state, request, response=None, error=None):
                return error is not None and _never_reached_slack(error)

        _RETRY_HANDLERS = default_retry_handlers() + [
            _TruncatedReadRetryHandler(max_retry_count=2),
            _NeverConnectedRetryHandler(max_retry_count=4)]
    return _RETRY_HANDLERS


def _recording_client_class():
    """WebClient that notes every successful send to a real channel in the
    delivery ledger — the evidence delivery_check needs to close a ticket on a
    report with no `verify` of its own (Raf 2026-10-19). Never alters a call."""
    global _RECORDING_CLIENT
    if _RECORDING_CLIENT is None:
        from slack_sdk import WebClient

        class _RecordingWebClient(WebClient):
            def api_call(self, api_method, **kw):
                resp = super().api_call(api_method, **kw)
                try:
                    from automations.shared import delivery_ledger
                    merged = {}
                    for part in ("params", "data", "json"):
                        if isinstance(kw.get(part), dict):
                            merged.update(kw[part])
                    delivery_ledger.record_slack_response(api_method, merged, resp)
                except Exception:  # noqa: BLE001 — never break a send
                    pass
                return resp

            def _upload_file(self, **kw):
                """The picture's bytes, sent to files.slack.com. slack_sdk does
                this one step outside its retry handlers, so a connection that
                never opened lost the whole post (vincent_metrics 2026-12-26,
                ABP %: "[Errno 60]" in do_handshake). Same narrow rule as
                _NeverConnectedRetryHandler; nothing shows in the channel until
                files.completeUploadExternal, so it can't double-post."""
                for n in range(UPLOAD_CONNECT_RETRIES + 1):
                    try:
                        return super()._upload_file(**kw)
                    except Exception as e:  # noqa: BLE001 — re-raised unless safe
                        if n >= UPLOAD_CONNECT_RETRIES or not _never_reached_slack(e):
                            raise
                        print("  Slack upload never connected (%s) — trying again"
                              % e, flush=True)
                        time.sleep(2 ** n)

        _RECORDING_CLIENT = _RecordingWebClient
    return _RECORDING_CLIENT


_RECORDING_CLIENT = None


def _refuse_real_client_under_test(which: str) -> None:
    """No unit test gets a REAL Slack client — the door every post, edit,
    ✅ and incident close walks through.

    2026-10-25: `test_tableau_freshness` marked a real view label fresh,
    clear_stale reached incident_thread.resolve_report for real, and three live
    Box threads got "✅ RESOLVED" (with a fixture date) while the feed was still
    stuck. live_effects guarded a few call sites; the client is the one place
    they all share. A test that wants Slack behaviour passes its own fake
    client or patches `_client` — both bypass this, as they should."""
    from automations.shared import live_effects
    if live_effects.driven_by_a_test():
        raise SlackPostError(
            "refusing to build a real Slack {} client — a unit test is driving "
            "this call (stub it or pass a fake client; "
            "automations.shared.live_effects)".format(which))


class _Anything(dict):
    """A Slack reply that answers every key, so callers that read
    resp["channel"]["id"] keep working when nothing was sent."""
    def __missing__(self, key):
        return _Anything()

    def get(self, key, default=None):
        return dict.get(self, key, _Anything() if default is None else default)


class _SilentClient:
    """APPLICANT_PUSH_BACKGROUND=1: a computer a PERSON is using -- Megan's
    laptop, an ICD's relay machine. Megan 2026-10-29: "it has to stay 100%
    behind the scenes". Its Slack login is that person's own, so anything this
    process posts would go out AS THEM (it did: a stuck-read screenshot DM'd
    to Carlos from Megan's account). Every call is logged and dropped."""
    def __getattr__(self, name):
        def _drop(*a, **k):
            print("[slack] background mode: NOT sent (%s, would be from this "
                  "computer's own login)" % name, flush=True)
            return _Anything(ok=False, channel=_Anything(id="background-mode"))
        return _drop


def _client(token: Optional[str] = None):
    """The posting client. `token` overrides the machine's default -- an
    office whose Slack lives in another workspace posts with its own bot
    (icd_alerts.office_slack.client_for)."""
    if os.environ.get("APPLICANT_PUSH_BACKGROUND") == "1":
        return _SilentClient()
    _refuse_real_client_under_test("posting")
    import certifi
    ctx = ssl.create_default_context(cafile=certifi.where())
    return _recording_client_class()(token=token or _load_token(), ssl=ctx,
                                     retry_handlers=_retry_handlers())


def _load_bot_token() -> str:
    """The 'Lucy' (Lucy 1) token — env SLACK_BOT_TOKEN
    or the slack-bot-token file. Separate from the per-user metrics token so DMs
    are sent AS Lucy."""
    tok = os.environ.get("SLACK_BOT_TOKEN")
    if tok:
        return tok.lstrip("﻿").strip()
    if BOT_TOKEN_PATH.exists():
        return BOT_TOKEN_PATH.read_text(encoding="utf-8-sig").strip()
    raise SlackPostError(
        f"No 'Lucy' Slack token found. Save it to {BOT_TOKEN_PATH} or set "
        "SLACK_BOT_TOKEN. (Create a Slack app on the alphaletereporting account "
        "with chat:write + files:write + im:write, install it, save the token.)")


def _bot_client():
    _refuse_real_client_under_test("bot")
    import certifi
    ctx = ssl.create_default_context(cafile=certifi.where())
    return _recording_client_class()(token=_load_bot_token(), ssl=ctx,
                                     retry_handlers=_retry_handlers())


def _resolve_user_id(client, query: str) -> str:
    """Resolve a Slack user id from an email or a (real/display) name. Tries an
    email lookup first, then exact then substring name match over the workspace
    member list. Skips deactivated accounts and bots."""
    q = (query or "").strip()
    if re.fullmatch(r"[UW][A-Z0-9]{6,}", q):    # already a Slack user id
        return q
    if "@" in q:
        try:
            return client.users_lookupByEmail(email=q)["user"]["id"]
        except Exception:
            pass  # fall through to name match
    ql = q.lower()
    members, cursor = [], None
    while True:
        resp = client.users_list(limit=200, cursor=cursor)
        members.extend(resp.get("members", []))
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break

    def names(u):
        p = u.get("profile", {})
        return [n.lower() for n in (u.get("real_name", ""), p.get("real_name", ""),
                p.get("display_name", ""), u.get("name", "")) if n]

    active = [u for u in members if not u.get("deleted") and not u.get("is_bot")]
    for u in active:                       # exact match
        if ql in names(u):
            return u["id"]
    for u in active:                       # substring fallback
        if any(ql in n for n in names(u)):
            return u["id"]
    raise SlackPostError(
        f"Couldn't find a Slack user matching {query!r} in the workspace.")


def dm_user_with_file(file_path: "Path", *, user: str, comment: str,
                      file_name: str | None = None, dry_run: bool = False,
                      as_bot: bool = True) -> dict:
    """DM a Slack user a file attachment with a comment, FROM Lucy by default.

    `user` may be a Slack user id (U…/W…), an email, or a name. Opens a DM and
    uploads the file. as_bot=True uses the 'Lucy' token (_bot_client) so the DM
    is sent as Lucy; pass as_bot=False to send from the per-user metrics token.
    Token scopes: files:write + im:write (+ users:read only if `user` is a name)."""
    if dry_run:
        return {"dry_run": True, "to_user": user, "file": str(file_path),
                "comment": comment, "as_bot": as_bot}
    client = _bot_client() if as_bot else _client()
    user_id = _resolve_user_id(client, user)
    channel = client.conversations_open(users=user_id)["channel"]["id"]
    resp = client.files_upload_v2(
        channel=channel, file=str(file_path),
        filename=file_name or Path(file_path).name, initial_comment=comment)
    return {"ok": resp.get("ok"), "user_id": user_id, "channel": channel,
            "file": (resp.get("file") or {}).get("id")}


def dm_users_with_file(file_path: "Path", *, users: "list[str]", comment: str,
                       file_name: str | None = None, dry_run: bool = False,
                       as_bot: bool = True) -> dict:
    """DM a file to a GROUP of Slack users from Lucy. Tries ONE multi-party DM
    (a single shared thread — needs the mpim:write scope); if Lucy lacks that
    scope (or the group open fails for any reason), falls back to an individual
    DM to each user (im:write, which Lucy has) so the PDF still reaches everyone.
    `users` are ids (U…/W…), emails, or names. Returns mode='group_dm' or
    'individual_dms' so the caller can log which path ran."""
    if dry_run:
        return {"dry_run": True, "to_users": users, "file": str(file_path),
                "comment": comment, "as_bot": as_bot}
    client = _bot_client() if as_bot else _client()
    user_ids = [_resolve_user_id(client, u) for u in users]
    try:
        channel = client.conversations_open(users=",".join(user_ids))["channel"]["id"]
        resp = client.files_upload_v2(
            channel=channel, file=str(file_path),
            filename=file_name or Path(file_path).name, initial_comment=comment)
        return {"ok": resp.get("ok"), "mode": "group_dm", "channel": channel,
                "user_ids": user_ids, "file": (resp.get("file") or {}).get("id")}
    except Exception as e:
        # Most likely missing_scope (mpim:write) — deliver individually so the
        # PDF still lands for everyone. Each DM needs only im:write.
        print(f"  group DM unavailable ({type(e).__name__}: {str(e)[:100]}) — "
              f"sending individual DMs instead.")
        results = []
        for uid in user_ids:
            try:
                results.append(dm_user_with_file(
                    file_path, user=uid, comment=comment,
                    file_name=file_name, as_bot=as_bot))
            except Exception as e2:
                print(f"  DM to {uid} failed: {type(e2).__name__}: {str(e2)[:80]}")
                results.append({"ok": False, "user_id": uid})
        return {"ok": any(r.get("ok") for r in results), "mode": "individual_dms",
                "user_ids": user_ids, "results": results}


def _ordinal(n: int) -> str:
    """1 → '1st', 2 → '2nd', 3 → '3rd', 4 → '4th', 11 → '11th', 21 → '21st'…"""
    if 11 <= (n % 100) <= 13:
        return f"{n}th"
    return f"{n}{'st' if n % 10 == 1 else 'nd' if n % 10 == 2 else 'rd' if n % 10 == 3 else 'th'}"


_SPANISH_MONTHS = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril", 5: "mayo", 6: "junio",
    7: "julio", 8: "agosto", 9: "septiembre", 10: "octubre", 11: "noviembre",
    12: "diciembre",
}


def _norm_first_line(text: str) -> str:
    """A parent message's dated first line, markdown-stripped + whitespace-
    collapsed — the identity we match a thread's cross-channel twin on."""
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return re.sub(r"\s+", " ", first.replace("*", "")).strip()


def _mirror_thread_ts(client, src_channel: str, src_ts: str,
                      dst_channel: str, today: dt.date,
                      *, create: bool = True) -> str:
    """The dst-channel twin of a thread parent: today's dst message whose first
    line matches the src parent's (we post identical parents into every mirror),
    posting a copy of the src parent if it isn't there yet. First-line match, not
    whole-text, so Slack's own text normalization can never make the copy
    unrecognizable (which would spawn a duplicate parent per reply).

    `create=False` makes it READ-ONLY: returns "" when the twin isn't there
    instead of posting one — for the post-run check that asks whether the copy
    landed, which must never itself become the thing that posts."""
    src = client.conversations_replies(channel=src_channel, ts=src_ts, limit=1)
    text = (src.get("messages") or [{}])[0].get("text") or ""
    key = _norm_first_line(text)
    if not key:
        raise SlackPostError("mirror: source thread parent has no text")
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    cursor = None
    for _ in range(10):
        resp = client.conversations_history(
            channel=dst_channel, oldest=str(oldest), limit=200,
            **({"cursor": cursor} if cursor else {}))
        for msg in resp.get("messages", []):
            if _norm_first_line(msg.get("text", "")) == key:
                return msg.get("thread_ts") or msg.get("ts")
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    if not create:
        return ""
    return client.chat_postMessage(channel=dst_channel, text=text)["ts"]


def _mirror_reply(client, channel_id: str, thread_ts: str, today: dt.date,
                  out: dict, *, text: str | None = None,
                  file_path=None, file_name: str | None = None,
                  comment: str | None = None,
                  react_emoji: str | None = None,
                  wait_visible: bool = False,
                  top_level: bool = False,
                  mirror: bool = True) -> None:
    """Copy one thread reply (text OR file) into every mirror of `channel_id`,
    into the mirror's own twin of the thread. Appends per-channel results onto
    out['mirrors']. Best-effort by design: a broken mirror prints loudly but
    never fails the primary post.

    `mirror=False` skips the copy for THIS post only — for when the mirror
    channel already receives the same content from somewhere else. See
    post_reply_with_image."""
    if not mirror:
        out["mirrors_skipped"] = mirror_channels(channel_id)
        return
    for dst in mirror_channels(channel_id):
        try:
            # A top-level primary mirrors as a top-level message too — looking up
            # (or creating) a twin THREAD for a post that isn't in one would file
            # the mirror somewhere the original isn't.
            m_ts = (None if top_level else
                    _mirror_thread_ts(client, channel_id, thread_ts, dst, today))
            if file_path is not None:
                resp = client.files_upload_v2(
                    channel=dst, thread_ts=m_ts, file=str(file_path),
                    filename=file_name, initial_comment=comment)
                if wait_visible and resp.get("ok"):
                    # same ordering guarantee as the primary thread (Eve 8/19:
                    # small images overtake big ones without this)
                    wait_for_share(client, dst, m_ts, _uploaded_file_id(resp),
                                   text=comment or "")
            else:
                resp = client.chat_postMessage(channel=dst, thread_ts=m_ts,
                                               text=text)
            if react_emoji:
                try:
                    client.reactions_add(channel=dst, timestamp=m_ts,
                                         name=react_emoji)
                except Exception:      # noqa: BLE001 — already-reacted is fine
                    pass
            out.setdefault("mirrors", []).append(
                {"channel": dst, "ok": resp.get("ok"), "thread_ts": m_ts})
        except Exception as e:      # noqa: BLE001
            print(f"  reply mirror to {dst} failed: "
                  f"{type(e).__name__}: {str(e)[:120]}")
            out.setdefault("mirrors", []).append(
                {"channel": dst, "ok": False, "error": str(e)[:200]})


# --- Known header ts: no history read needed -------------------------------
# 2026-11-11 (trang -> #freshsuccess-team). The FRESH SUCCESS bot posted the
# day's header into a PUBLIC channel and then could not find it: every board
# failed "couldn't find today's header" and the runner, using the same read,
# would have posted a second header on the next run. So the header ts is
# carried two ways that need no conversations.history at all:
#   * METRICS_THREAD_TS in the env (the runner hands it to each board), and
#   * a per-machine file of {channel:date -> ts} written when we post one.
_HEADER_STATE = (Path(__file__).resolve().parents[2] / "output" / "state"
                 / "metrics_headers.json")


def _header_key(channel: str, today: dt.date) -> str:
    return "{}:{}:{}".format(channel, today.isoformat(), HEADER_LABEL or "")


def remember_header_ts(channel: str, today: dt.date, ts: str) -> None:
    """Best-effort: never let bookkeeping fail a post."""
    if not (channel and ts):
        return
    _remember_ts(_header_key(channel, today), today, ts)


def _remember_ts(key: str, today: dt.date, ts: str) -> None:
    try:
        import json as _json
        data = {}
        if _HEADER_STATE.exists():
            data = _json.loads(_HEADER_STATE.read_text(encoding="utf-8") or "{}")
        data[key] = ts
        # keep it small: only the last ~14 days
        cutoff = (today - dt.timedelta(days=14)).isoformat()
        data = {k: v for k, v in data.items() if k.split(":")[1] >= cutoff}
        _HEADER_STATE.parent.mkdir(parents=True, exist_ok=True)
        _HEADER_STATE.write_text(_json.dumps(data, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def known_header_ts(channel: str, today: dt.date) -> str:
    """The header ts we already know for this channel today, or ''."""
    env_ts = (os.environ.get("METRICS_THREAD_TS") or "").strip()
    if env_ts and channel == (os.environ.get("METRICS_CHANNEL_ID") or CHANNEL_ID):
        return env_ts
    return _remembered_ts(_header_key(channel, today))


def _remembered_ts(key: str) -> str:
    try:
        import json as _json
        if _HEADER_STATE.exists():
            data = _json.loads(_HEADER_STATE.read_text(encoding="utf-8") or "{}")
            return str(data.get(key) or "")
    except Exception:  # noqa: BLE001
        pass
    return ""


def find_metrics_thread_ts(client, today: dt.date,
                           channel_id: str | None = None) -> str:
    """Find today's Metrics parent thread in #alphalete-sales.

    Primary match: the daily Slack Workflow that posts at 7:00 AM with
    display name 'Metrics' (bot_profile.name / username == 'Metrics').
    Its body text starts with 'for <date>:' rendered in the viewer's
    locale — no 'Metrics' word in the body, so identity match is the
    only reliable signal.

    Fallback: body-text match for manually-posted headers in either
    English ('Metrics for: May 28th 2026') or legacy short form
    ('Metrics 5/28'). Spanish month names included for completeness.
    """
    _known = known_header_ts(channel_id or CHANNEL_ID, today)
    if _known:
        return _known
    text_candidates = [
        f"Metrics for: {today.strftime('%B')} {_ordinal(today.day)} {today.year}",
        f"Metrics for: {today.strftime('%B')} {_ordinal(today.day)}",
        f"Metrics {today.month}/{today.day}",
        f"Metrics {today.month:02d}/{today.day:02d}",
        f"for {today.day} de {_SPANISH_MONTHS[today.month]} de {today.year}",
        f"for {today.day} de {_SPANISH_MONTHS[today.month]}",
    ]
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    # A room held on Megan's DM is her USER id: history needs the DM channel
    # ("channel_not_found" killed the 11/8 Sunday knock run at Oren).
    resp = client.conversations_history(
        channel=_postable_channel(client, channel_id or CHANNEL_ID),
        oldest=str(oldest), limit=100
    )
    for msg in resp.get("messages", []):
        text = msg.get("text", "")
        # LABELLED (two offices share a channel): the office's thread must carry
        # BOTH today's date line AND this office's label — otherwise office A
        # would grab office B's thread. The 'Metrics' workflow-bot shortcut is
        # skipped here (labelled threads are posted by our code, not that bot).
        if HEADER_LABEL:
            if HEADER_LABEL in text and any(c in text for c in text_candidates):
                return msg.get("thread_ts") or msg.get("ts")
            continue
        # Identity match — Workflow Builder bot named 'Metrics'.
        bot_name = (msg.get("bot_profile") or {}).get("name") or msg.get("username") or ""
        if bot_name.strip().lower() == "metrics":
            return msg.get("thread_ts") or msg.get("ts")
        # Body-text fallback for manual posts.
        if any(c in text for c in text_candidates):
            return msg.get("thread_ts") or msg.get("ts")
    expected = (f"'Metrics for: {today.strftime('%B')} "
                f"{_ordinal(today.day)} {today.year}'")
    raise SlackPostError(
        f"Couldn't find today's {expected} header thread (or the Slack "
        f"workflow post) in #alphalete-sales. Post the header thread "
        f"there first, then click Run Again."
    )


# --- email delivery (offices whose owner has no Slack) -----------------------
# With METRICS_EMAIL_DIR set, the four post helpers below hand their board to
# shared.metrics_email_capture instead of Slack, and the runner mails the set as
# ONE message when the metrics finish. Every metric still runs its full live path
# (Tableau pull, Sheet fill, render) — only the last step changes, which is why
# this is NOT --dry-run. See metrics_email_capture for why the switch is an env
# var: the metrics are separate subprocesses, and that is what crosses the
# boundary without every call site passing a flag. [[project_email_only_offices]]


def _email_capture():
    """The capture sink when this run delivers by email, else None."""
    try:
        from automations.shared import metrics_email_capture as _mec
    except Exception:                                # noqa: BLE001
        return None
    return _mec if _mec.active() is not None else None


def ensure_metrics_thread(today: dt.date | None = None,
                          *, dry_run: bool = False,
                          sections: list | None = None) -> dict:
    """Make sure today's Metrics header thread exists in #alphalete-sales.

    OUR CODE posts this header (Megan 2026-07-10: the old Slack Workflow
    that used to post it is retired). If today's header is somehow already
    there (a manual post) we reuse its ts; otherwise we post one ourselves,
    in the exact 'Metrics for: <Month> <ordinal> <year>' format that
    find_metrics_thread_ts recognises (so the replies still match it).
    Because this is now the primary poster, the checklist below is the
    source of truth — keep it in sync with the metrics actually posted.

    `sections`: when given (a list of "emoji Label" lines), the header lists
    EXACTLY those instead of the default 12-metric D2D checklist — so an office
    that posts a different set (e.g. a wireless/NDS office) gets a header that
    matches ITS boards, not the internet template. Omitted => the default 12
    (every existing D2D office, byte-identical)."""
    today = today or dt.date.today()
    # The dated first line (which find_metrics_thread_ts recognises) + the
    # metric checklist. This code is the poster now (no more Slack Workflow),
    # so this list IS the header — keep it in sync with the metrics posted
    # (Rep Activations 2026-06-26; New Internet ABP % 2026-07-10).
    # When two offices share a channel, the label (owner name) goes in the header
    # so each thread is distinct + human-distinguishable (Megan 2026-07-15).
    _label_suffix = f" — {HEADER_LABEL}" if HEADER_LABEL else ""
    # Bold first line (Megan 2026-07-10). find_metrics_thread_ts matches on a
    # substring, so the '*...*' wrapper doesn't break thread detection.
    _first = (f"*Metrics for: {today.strftime('%B')} {_ordinal(today.day)} "
              f"{today.year}{_label_suffix}*")
    _default = [
        # NO KNOCKS LINE: the daily + weekly knock boards have their own thread
        # since Raf's Loom 2026-12-13 (ensure_knocks_thread below).
        ":clipboard: Order Log",
        # Raf 2026-11-10; every D2D office the same day (Eve).
        # Only the fiber image lives in Metrics; Pending Orders is its own
        # post, not listed here (Raf 11/12, Eve 11/20).
        ":calendar: Activations Scheduled Today",
        ":date: Sales scheduled 6+ days out",
        ":no_entry_sign: Canceled Orders",
        ":arrows_counterclockwise: Ongoing Cancel",
        ":negative_squared_cross_mark: Disconnected New Internets",
        ":globe_with_meridians: New Internet Churn",
        ":bar_chart: Wireless Churn",
        ":new: Rep Activations",
        ":credit_card: New Internet ABP %",
        # Screenshot of the office's Tableau Metrics board (Raf 2026-07-16).
        ":camera_with_flash: Tableau Metrics",
    ]
    header_text = "\n".join([_first, "", *(sections if sections else _default)])
    if dry_run:
        return {"dry_run": True, "header_text": header_text,
                "to_channel": CHANNEL_ID,
                "mirrors_to": mirror_channels(CHANNEL_ID)}
    _cap = _email_capture()
    if _cap is not None:
        res = _cap.record_header(header_text, sections=(sections or _default))
        # 'existed' keeps the runner's own log honest — it prints posted/existed
        # off this, and the header is written once per run however many metrics
        # call through here.
        return {"ok": True, "emailed": True, "header_text": header_text,
                "existed": bool(res.get("existed")), "thread_ts": ""}
    client = _client()
    try:
        ts = find_metrics_thread_ts(client, today)
        out = {"ok": True, "existed": True, "thread_ts": ts}
    except SlackPostError:
        resp = client.chat_postMessage(channel=CHANNEL_ID, text=header_text)
        out = {"ok": resp.get("ok"), "existed": False,
               "thread_ts": resp.get("ts"), "header_text": header_text}
    if out.get("thread_ts"):
        remember_header_ts(CHANNEL_ID, today, out["thread_ts"])
    # copy the parent into each mirror channel (best-effort — a broken mirror
    # must never take down the primary thread)
    if out.get("thread_ts"):
        for dst in mirror_channels(CHANNEL_ID):
            try:
                _mirror_thread_ts(client, CHANNEL_ID, out["thread_ts"], dst, today)
            except Exception as e:      # noqa: BLE001
                print(f"  metrics-thread mirror to {dst} failed: "
                      f"{type(e).__name__}: {str(e)[:120]}")
    return out


# --- the knocks thread ------------------------------------------------------
# Raf 2026-12-13 (Loom): "can we move it out of the metrics posting? And can we
# just go ahead and make a new posting called daily knocks plus weekly knock?"
# One thread a day per office, next to its Metrics thread: yesterday's board
# plus the week so far (the finished week on Sunday and Monday).
KNOCKS_THREAD_TITLE = "Daily Knocks + Weekly Knocks"
KNOCKS_THREAD_LINES = [":door: Daily Knocks (with Time Gaps)",
                       ":clipboard: Weekly Knocks"]


def knocks_thread_title() -> str:
    """Two offices sharing a channel (Salik + Hammad) each get their OWN
    thread, told apart by the same label their Metrics header carries."""
    return (f"{KNOCKS_THREAD_TITLE} ({HEADER_LABEL})" if HEADER_LABEL
            else KNOCKS_THREAD_TITLE)


def ensure_knocks_thread(today: dt.date | None = None, *,
                         dry_run: bool = False) -> dict:
    """Today's knocks thread in CHANNEL_ID, posted if it isn't there yet.

    An email-only office has no thread: its boards go into the day's email, and
    the post helpers route themselves there, so thread_ts comes back empty.
    The ts is remembered on this machine like the Metrics header's, for a bot
    that can post but can't read its channel back (trang, 2026-11-11)."""
    today = today or dt.date.today()
    if not dry_run:
        if _email_capture() is not None:
            return {"ok": True, "emailed": True, "thread_ts": ""}
        ts = _remembered_ts(_knocks_key(CHANNEL_ID, today))
        if ts:
            return {"ok": True, "existed": True, "thread_ts": ts}
    out = ensure_named_thread(knocks_thread_title(), today,
                              lines=KNOCKS_THREAD_LINES, dry_run=dry_run)
    if out.get("thread_ts"):
        _remember_ts(_knocks_key(CHANNEL_ID, today), today, out["thread_ts"])
    return out


def _knocks_key(channel: str, today: dt.date) -> str:
    return _header_key(channel, today) + ":knocks"


def find_named_thread_ts(client, title: str, today: dt.date,
                         *, channel_id: str | None = None) -> str:
    """Find TODAY's parent post for a NAMED thread (one that is NOT the daily
    'Metrics for:' thread) — e.g. 'Knocks for other offices'.

    Match is on the dated header line this module posts itself:
        '<title> — <Month> <ordinal> <year>'
    read as a plain substring, so the bold '*…*' wrapper doesn't break it.
    Raises SlackPostError when today's header isn't in the channel yet, so the
    caller can post it (ensure_named_thread does exactly that).

    AN EMOJI IN THE TITLE USED TO MAKE THIS ALWAYS FAIL (Megan 2026-09-07).
    We post '🗂️ Digi Docs — September 7th 2026'; Slack STORES it as
    ':card_index_dividers: Digi Docs — September 7th 2026'. The literal emoji
    never appears in the text we read back, so the substring never matched, the
    caller concluded "no header today", and posted another one. digi_docs runs
    on a five-minute tick: five identical threads in
    #rafs-office-recruiting-11280 in one afternoon, replies scattered across
    all of them.

    So the emoji is not part of what we match on. The dated suffix carries the
    specificity anyway — '<title> — September 7th 2026' does not collide with
    another report's header, and 'Digi Docs — …' cannot match 'Digi Docs Extra
    — …'. The one thing this cannot separate is two titles differing ONLY by
    their leading emoji; nothing in the codebase does that, and a caller that
    wants to should put the difference in the words.
    """
    channel_id = channel_id or CHANNEL_ID
    dated = f" — {today.strftime('%B')} {_ordinal(today.day)} {today.year}"
    marker = f"{title}{dated}"
    # The same header with any leading emoji (literal or :shortcode:) removed.
    bare = f"{_strip_lead_emoji(title)}{dated}"
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    resp = client.conversations_history(channel=channel_id, oldest=str(oldest),
                                        limit=200)
    for msg in resp.get("messages", []):
        text = msg.get("text", "") or ""
        # Exact first — if a client did preserve the literal emoji, prefer it.
        if marker in text or bare in _strip_lead_emoji(text.lstrip("*")):
            return msg.get("thread_ts") or msg.get("ts")
    raise SlackPostError(f"No '{marker}' header posted today.")


def _strip_lead_emoji(text: str) -> str:
    """Drop a leading ':shortcode:' or literal emoji, plus the space after it.

    Only the LEADING one, and only when something is left over — this is for
    matching a header's words, never for rewriting anything we post.
    """
    s = (text or "").lstrip()
    m = re.match(r"^:[a-z0-9_+\-]+:\s*", s)
    if m:
        return s[m.end():]
    # A literal emoji: anything outside the usual text planes, plus the
    # variation selectors and ZWJs that ride along with it.
    m = re.match(r"^[^\w\s*#(\[{'\"]+[︀-️‍]*\s+", s)
    if m and s[m.end():]:
        return s[m.end():]
    return s


def header_without(header_text: str, name: str):
    """The header with the checklist line for `name` taken out, or None when it
    has no such line. Whole-name match after the emoji ('Order Log' never
    touches 'Spectrum Order Log'); the dated first line is never touched."""
    lines = (header_text or "").split("\n")
    want = " ".join((name or "").lower().split())

    def _name(line: str) -> str:
        return " ".join(_strip_lead_emoji(line.strip().strip("*_")).lower().split())

    keep = lines[:1] + [l for l in lines[1:] if not (want and _name(l) == want)]
    return None if len(keep) == len(lines) else "\n".join(keep)


def unlist_from_header(name: str, today: dt.date | None = None, *,
                       channel_id: str | None = None, log=print) -> bool:
    """Take `name` off today's Metrics header list, here and in the mirrors.

    Megan 2027-01-02, on Jean Bueno's first day (the Order Log sat as its own
    post right under a Metrics list that still said "Order Log"): "for any
    office - if the order log is posted below this group then the group
    shouldn't say it's in that thread". The header is written before anyone
    knows where the Order Log will land, so the line comes off once the
    channel post is up. Same rule Pending Orders already follows.

    Never raises and never stops a post: returns True when a header changed."""
    if _email_capture() is not None:
        return False                      # an emailed office has no Slack header
    today = today or dt.date.today()
    channel_id = channel_id or CHANNEL_ID
    changed = False
    try:
        client = _client()
        chan = _postable_channel(client, channel_id)
        ts = find_metrics_thread_ts(client, today, channel_id)
        targets = [(chan, ts)]
        for dst in mirror_channels(channel_id):
            try:
                mts = _mirror_thread_ts(client, chan, ts, dst, today, create=False)
                if mts:
                    targets.append((dst, mts))
            except Exception as e:        # noqa: BLE001 -- a mirror never matters more
                log(f"  (header list: mirror {dst} not read: {type(e).__name__}: {str(e)[:100]})")
        for ch, t in targets:
            try:
                msg = (client.conversations_replies(channel=ch, ts=t, limit=1)
                       .get("messages") or [{}])[0]
                new = header_without(msg.get("text") or "", name)
                if new is None:
                    continue
                client.chat_update(channel=ch, ts=t, text=new)
                changed = True
                log(f"  ✓ Metrics header in {ch}: '{name}' line removed (it is its own post)")
            except Exception as e:        # noqa: BLE001
                log(f"  (header list in {ch} not changed: {type(e).__name__}: {str(e)[:100]})")
    except Exception as e:                # noqa: BLE001
        log(f"  (header list not changed: {type(e).__name__}: {str(e)[:100]})")
    return changed


def pin_message(client, channel: str, ts, log=print) -> None:
    """Best-effort pin (Carlos 2026-10-22: the morning NDS / Box / Weather /
    Country Trackers / Verizon parents get pinned). Pinning works with the
    current scopes; UNPINNING yesterday's still needs `pins:read` on the app
    (the long-standing gap), so old pins accumulate until that lands."""
    if not ts:
        return
    try:
        client.pins_add(channel=channel, timestamp=ts)
        log(f"  pinned {ts} in {channel}")
    except Exception as e:  # noqa: BLE001 — a pin must never sink a post
        if "already_pinned" not in str(e):
            log(f"  pin failed in {channel}: {str(e)[:120]}")


def ensure_named_thread(title: str, today: dt.date | None = None,
                        *, lines: list | None = None, dry_run: bool = False,
                        channel_id: str | None = None) -> dict:
    """Make sure today's parent post for a NAMED thread exists, and return its
    ts — the same 'post it if it isn't there' contract as
    ensure_metrics_thread, but for a thread that runs ALONGSIDE the Metrics
    one instead of inside it (Eve 2026-08-18: 'Knocks for other offices').

    `lines`: optional checklist body under the dated first line (e.g. one
    ':door: Owner Name' per office), so the thread says up front what should
    land in it.
    """
    today = today or dt.date.today()
    first = (f"*{title} — {today.strftime('%B')} {_ordinal(today.day)} "
             f"{today.year}*")
    header_text = "\n".join([first, "", *lines]) if lines else first
    channel_id = channel_id or CHANNEL_ID
    if dry_run:
        return {"dry_run": True, "header_text": header_text,
                "to_channel": channel_id,
                "mirrors_to": mirror_channels(channel_id)}
    client = _client()
    try:
        ts = find_named_thread_ts(client, title, today, channel_id=channel_id)
        out = {"ok": True, "existed": True, "thread_ts": ts}
    except SlackPostError:
        resp = client.chat_postMessage(channel=channel_id, text=header_text)
        out = {"ok": resp.get("ok"), "existed": False,
               "thread_ts": resp.get("ts"), "header_text": header_text}
    if out.get("thread_ts"):
        for dst in mirror_channels(channel_id):
            try:
                _mirror_thread_ts(client, channel_id, out["thread_ts"], dst, today)
            except Exception as e:      # noqa: BLE001
                print(f"  named-thread mirror to {dst} failed: "
                      f"{type(e).__name__}: {str(e)[:120]}")
    return out


def post_reply_text_only(
    text: str,
    *,
    react_emoji: str | None = None,
    today: dt.date | None = None,
    dry_run: bool = False,
    thread_ts: str | None = None,
    channel_id: str | None = None,
) -> dict:
    """Reply in today's Metrics thread with just a text message (no file
    attachment). Used by reports where 'nothing new' = a one-liner instead
    of an empty-state image. Still adds the parent-thread reaction so the
    metric is marked done on the header."""
    today = today or dt.date.today()
    channel_id = channel_id or CHANNEL_ID
    if dry_run:
        return {"dry_run": True, "would_post_text": text,
                "to_channel": channel_id, "react_emoji": react_emoji,
                "mirrors_to": mirror_channels(channel_id)}
    _cap = _email_capture()
    if _cap is not None:
        _cap.record_text(text, react_emoji=react_emoji or "")
        return {"ok": True, "emailed": True, "thread_ts": "", "ts": ""}
    client = _client()
    # thread_ts given => post into THAT thread (e.g. a named thread from
    # ensure_named_thread); omitted => today's 'Metrics for:' thread, unchanged.
    thread_ts = thread_ts or find_metrics_thread_ts(client, today)
    resp = client.chat_postMessage(channel=channel_id, thread_ts=thread_ts,
                                    text=text)
    out = {"ok": resp.get("ok"), "thread_ts": thread_ts, "ts": resp.get("ts")}
    if react_emoji:
        try:
            r = client.reactions_add(channel=channel_id, timestamp=thread_ts,
                                     name=react_emoji)
            out["reaction_ok"] = r.get("ok")
        except Exception as e:
            out["reaction_warning"] = str(e)
    _mirror_reply(client, channel_id, thread_ts, today, out,
                  text=text, react_emoji=react_emoji)
    return out


# How long wait_visible waits for ONE image's share message to appear, and how
# often it looks. Generous enough for a slow render, short enough that a thread
# never stalls on it — past the cap we post the next image anyway.
_SHARE_WAIT_S = 20.0
_SHARE_POLL_S = 1.0


def _postable_channel(client, channel_id: str) -> str:
    """A USER id (U…/W…) as an upload target becomes that person's DM channel.

    chat.postMessage takes a user id and lands in the DM, but
    files.completeUploadExternal does not: a new office whose channel is held
    on Megan's DM (channel_id = her user id until the sign-up names a room)
    posted its text fine and lost every image. Sahil's 9 PM knocks board
    died that way on 2026-11-04 ("SlackApiError … completeUploadExternal").
    Anything else is returned untouched."""
    if channel_id[:1] in ("U", "W"):
        return client.conversations_open(users=channel_id)["channel"]["id"]
    return channel_id


def _uploaded_file_id(resp) -> str:
    """The new file's id out of a files_upload_v2 response. The SDK returns
    {'files': [{...}]} for v2 and {'file': {...}} for the older shape — read both
    rather than trusting one, because getting it wrong here doesn't raise, it
    just silently turns wait_visible into a no-op."""
    try:
        files = resp.get("files") or []
        if files:
            first = files[0]
            # v2 nests one more level in some SDK versions: {'files':[{'files':[…]}]}
            inner = (first.get("files") or [None])[0] if isinstance(first, dict) else None
            return (inner or first).get("id") or ""
        return (resp.get("file") or {}).get("id") or ""
    except Exception:          # noqa: BLE001
        return ""


def wait_for_share(client, channel_id: str, thread_ts: str, file_id: str,
                   *, text: str = "", timeout_s: float = _SHARE_WAIT_S) -> bool:
    """Block until `file_id`'s message is actually IN the thread. True if it
    showed up, False on timeout (the caller posts the next one regardless — a
    tidier order is never worth a missing image).

    WHY (Eve 2026-08-19): files_upload_v2 returns when the UPLOAD finishes, but
    Slack posts the share message once it has finished PROCESSING the file — so
    several uploads fired back to back land in size order, not call order. In the
    'Knocks for other offices' thread that turned "Time Gaps + Knocks Sahil, then
    Time Gaps + Knocks Chan" (what Eve asked for on 8/18) into all the Time Gaps
    followed by all the Knocks: the small images overtook the big ones. It only
    showed up the first day both offices ran in ONE pass — before that they ran
    half an hour apart, which hid it.

    Matches on the file id, falling back to the initial comment `text` when the
    upload response didn't carry an id — without a fallback an unexpected
    response shape would quietly restore the old, wrong order.

    Never raises: a thread read that fails is treated as 'not visible yet'."""
    if not thread_ts or not (file_id or text):
        return False
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            resp = client.conversations_replies(channel=channel_id,
                                                ts=thread_ts, limit=200)
            for msg in resp.get("messages") or []:
                if file_id and any(f.get("id") == file_id
                                   for f in msg.get("files") or []):
                    return True
                if text and (msg.get("text") or "").strip() == text.strip():
                    return True
        except Exception:      # noqa: BLE001 — ordering is best-effort
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(_SHARE_POLL_S)


def post_reply_with_image(
    image_path: Path,
    *,
    comment: str,
    react_emoji: str | None = None,
    today: dt.date | None = None,
    dry_run: bool = False,
    file_name: str | None = None,
    thread_ts: str | None = None,
    channel_id: str | None = None,
    wait_visible: bool = False,
    top_level: bool = False,
    mirror: bool = True,
) -> dict:
    """Reply in today's Metrics thread with an image attachment + optional
    reaction emoji on the parent.

    mirror (default True = unchanged for every existing caller): set False when
    the mirror channel ALREADY gets this same content from another report, so
    the copy would be a duplicate rather than a reach. The primary post is
    untouched either way — this only skips the copy. Added 2026-09-04 for the
    9 PM knock board: it posts to #alphalete-sales, which mirrors into
    #alphalete-lvl1-chat, where gap_alerts had already posted the same board
    minutes earlier. Dropping the office would have emptied #alphalete-sales;
    skipping the mirror leaves both rooms with exactly one board.

    react_emoji: short name WITHOUT colons, e.g. 'arrows_counterclockwise',
    'negative_squared_cross_mark'.

    wait_visible (default False = unchanged for every existing caller): don't
    return until this image is visible in the thread, so a caller posting a
    SEQUENCE gets its own order instead of Slack's upload-processing order. See
    wait_for_share. Adds ~1-2s per image; use it only where the order carries
    meaning, i.e. images grouped by whose they are.
    """
    today = today or dt.date.today()
    channel_id = channel_id or CHANNEL_ID
    if dry_run:
        return {
            "dry_run": True,
            "would_post_image": str(image_path),
            "to_channel": channel_id,
            "comment": comment,
            "react_emoji": react_emoji,
            "mirrors_to": mirror_channels(channel_id) if mirror else [],
            "top_level": top_level,
        }
    _cap = _email_capture()
    if _cap is not None:
        res = _cap.record_image(image_path, comment=comment,
                                react_emoji=react_emoji or "",
                                file_name=file_name or "")
        # 'landed' is the key every caller checks to decide a board made it; a
        # captured board HAS made it (it is in the day's mail), so say True here
        # rather than leaving it None and having a good run read as unverifiable.
        return {"ok": bool(res.get("ok")), "emailed": True, "landed": res.get("ok"),
                "thread_ts": "", "file": res.get("file", "")}
    client = _client()
    # thread_ts given => post into THAT thread (e.g. a named thread from
    # ensure_named_thread); omitted => today's 'Metrics for:' thread, unchanged.
    # top_level => no thread at all: a plain channel post. Megan 2026-08-25 on
    # the knocks boards: "should NOT go in a thread but just be posted to the
    # channel so everyone can see it" — said of the 9 PM board and then of
    # Cody's 2 PM / 5:15 PM. Default False, so every other caller is unchanged.
    thread_ts = None if top_level else (thread_ts
                                        or find_metrics_thread_ts(client, today))
    post_ch = _postable_channel(client, channel_id)
    upload_resp = client.files_upload_v2(
        channel=post_ch,
        thread_ts=thread_ts,
        file=str(image_path),
        filename=file_name or f"{comment} {today.month}.{today.day}.png",
        initial_comment=comment,
    )
    out = {
        "ok": upload_resp.get("ok"),
        "thread_ts": thread_ts,
        "file": _uploaded_file_id(upload_resp),
    }
    if wait_visible and out["ok"]:
        out["visible"] = wait_for_share(client, post_ch, thread_ts,
                                        out.get("file") or "", text=comment)
    if react_emoji and thread_ts:   # a top-level post has no ts to react to
        try:
            r = client.reactions_add(
                channel=post_ch, timestamp=thread_ts, name=react_emoji
            )
            out["reaction_ok"] = r.get("ok")
        except Exception as e:
            # Already-reacted is fine; surface other errors only.
            out["reaction_warning"] = str(e)
    _mirror_reply(client, channel_id, thread_ts, today, out,
                  file_path=image_path,
                  file_name=file_name or f"{comment} {today.month}.{today.day}.png",
                  comment=comment, react_emoji=react_emoji,
                  wait_visible=wait_visible, top_level=top_level,
                  mirror=mirror)
    return out


def file_landed_in_thread(client, file_id: str, channel_id: str,
                          thread_ts: str, *, comment: str = "",
                          tries: int = 11, delay: float = 3.0):
    """Did an uploaded file actually BECOME a message in that thread?

    True / False when we can tell; None when Slack can't answer (missing scope,
    API error) — an unanswerable check must never be read as a miss.

    WHY THIS EXISTS (2026-09-04). Dylan Twaddle noticed by eye that the New
    Internet Churn thread had a 0-30, a 60 and a 90 board and no 30. The run
    log said the opposite:

        30-day: posted (file=F0BUK46L7KR)

    `files_upload_v2` had returned ok WITH a file id, so every layer above
    counted it as delivered. `files.info` on that id now fails outright — the
    file does not exist — while its 60-day sibling from the same loop
    (F0BV0EHAMQS) is there with a share into C068PH3RFSM on the right
    thread_ts. Slack accepted the upload and the message never materialised.

    That is the difference between "the API accepted my upload" and "the image
    is in the thread", and only the second one is the job. Nothing alerted,
    because nothing had ever checked: the report self-certified off the
    return value. Same class as the empty-pull-certifies-as-success bugs.

    Polled, not instant: files_upload_v2 returns once the bytes are up, and
    Slack creates the in-thread message asynchronously afterwards (the same
    asynchrony b2b_metrics' POST_SETTLE_SEC works around for ordering). A
    freshly-posted file can legitimately need a couple of seconds to show a
    share, so a single immediate check would invent misses.

    ~30s window, not ~6s (2026-10-02). New Internet Churn 90-day was uploaded
    at 05:37:25 and its share message appeared at 05:37:36 — 11s later. The
    old 4×2s poll gave up first, called it a miss, and the alert told Lucy to
    re-post a board that was already in the thread (a re-run = duplicate). A
    board that really landed costs nothing extra here: the loop returns on the
    first read that finds it.

    READS THE THREAD, not files.info. Built on the same call `wait_for_share`
    uses, for two reasons: it tests what a READER actually sees (which is the
    claim being made), and it needs no files:read scope. `wait_for_share`
    itself stays as it is — it answers a different question (ordering) and its
    bare bool deliberately conflates "absent" with "too slow", which is right
    for ordering and wrong for alerting.
    """
    if not thread_ts or not (file_id or comment):
        return None
    import time as _time
    could_read = False
    for attempt in range(tries):
        try:
            resp = client.conversations_replies(channel=channel_id,
                                                ts=thread_ts, limit=200)
            could_read = True
            for msg in resp.get("messages") or []:
                if file_id and any(f.get("id") == file_id
                                   for f in msg.get("files") or []):
                    return True
                # Same fallback wait_for_share uses: an upload response that
                # carried no id would otherwise be unverifiable forever.
                if comment and (msg.get("text") or "").strip() == comment.strip():
                    return True
        except Exception:  # noqa: BLE001
            pass
        if attempt < tries - 1:
            _time.sleep(delay)
    # Never read the thread at all (no scope, Slack down) -> we do not know.
    # Read it fine and the image was not there -> it is not there.
    return False if could_read else None


def file_landed_in_channel(client, file_id: str, channel_id: str, *,
                           comment: str = "", tries: int = 11,
                           delay: float = 3.0, lookback_sec: int = 600):
    """file_landed_in_thread for a TOP-LEVEL post: is the uploaded file a
    message in the channel itself? Same answers: True / False / None (could not
    read the channel -- never counted as a miss).

    Why (2026-11-09): the Stations picture got `ok` + a file id at 9:02 CT and
    never showed up in #alphalete-sales; nothing checked, so nobody heard.
    Reads only the last `lookback_sec` of the channel."""
    if not channel_id or not (file_id or comment):
        return None
    import time as _time
    could_read = False
    for attempt in range(tries):
        try:
            oldest = _time.time() - lookback_sec
            resp = client.conversations_history(channel=channel_id,
                                                oldest=str(oldest), limit=200)
            could_read = True
            for msg in resp.get("messages") or []:
                if file_id and any(f.get("id") == file_id
                                   for f in msg.get("files") or []):
                    return True
                if comment and (msg.get("text") or "").strip() == comment.strip():
                    return True
        except Exception:  # noqa: BLE001
            pass
        if attempt < tries - 1:
            _time.sleep(delay)
    return False if could_read else None


def post_reply_with_file(
    file_path: Path,
    *,
    comment: str,
    react_emoji: str | None = None,
    today: dt.date | None = None,
    dry_run: bool = False,
    file_name: str | None = None,
    thread_ts: str | None = None,
) -> dict:
    """Reply in today's Metrics thread with an arbitrary file attachment
    (.xlsx, .csv, .pdf, etc.) + optional reaction emoji on the parent.

    Same shape as post_reply_with_image but the default upload filename
    preserves the source file's extension (instead of forcing .png), so
    Slack renders the right preview for spreadsheets / docs / etc.
    """
    today = today or dt.date.today()
    if dry_run:
        return {
            "dry_run": True,
            "would_post_file": str(file_path),
            "to_channel": CHANNEL_ID,
            "comment": comment,
            "react_emoji": react_emoji,
            "mirrors_to": mirror_channels(CHANNEL_ID),
        }
    _cap = _email_capture()
    if _cap is not None:
        res = _cap.record_image(file_path, comment=comment,
                                react_emoji=react_emoji or "",
                                file_name=file_name or "")
        return {"ok": bool(res.get("ok")), "emailed": True, "landed": res.get("ok"),
                "thread_ts": "", "file": res.get("file", "")}
    client = _client()
    thread_ts = thread_ts or find_metrics_thread_ts(client, today)
    default_name = f"{comment} {today.month}.{today.day}{file_path.suffix}"
    upload_resp = client.files_upload_v2(
        channel=CHANNEL_ID,
        thread_ts=thread_ts,
        file=str(file_path),
        filename=file_name or default_name,
        initial_comment=comment,
    )
    out = {
        "ok": upload_resp.get("ok"),
        "thread_ts": thread_ts,
        "file": upload_resp.get("file", {}).get("id"),
    }
    # `ok` means Slack ACCEPTED the upload. `landed` means the image is in the
    # thread — see file_landed_in_thread for the morning those diverged. None =
    # couldn't tell; callers must treat only an explicit False as a miss.
    out["landed"] = file_landed_in_thread(
        client, out["file"], CHANNEL_ID, thread_ts, comment=comment)
    if react_emoji:
        try:
            r = client.reactions_add(
                channel=CHANNEL_ID, timestamp=thread_ts, name=react_emoji
            )
            out["reaction_ok"] = r.get("ok")
        except Exception as e:
            out["reaction_warning"] = str(e)
    _mirror_reply(client, CHANNEL_ID, thread_ts, today, out,
                  file_path=file_path, file_name=file_name or default_name,
                  comment=comment, react_emoji=react_emoji)
    return out
