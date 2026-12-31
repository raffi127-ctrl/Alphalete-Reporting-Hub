"""Hourly watch on Taylor's RingCentral line while Taylor is away: who texted
or called, still has no answer, and needs one -> a Slack group DM (as Lucy)
to Carlos and Sebastian.

Carlos 2026-12-20: "Taylor is out on vacation right now for a week or so, so
for the next week, I want you to, every hour, be checking the messages. If
there's anyone that reaches out or missed phone calls, send us a Slack message
about it. And you only need to let us know about a call or a message if no
one's responded to it and it needs responding to. Make sure messages are
being left unread that you opened."

    lucy rerun rc_watch                       # preview: prints the Slack message, posts nothing
    lucy rerun rc_watch --post                # posts what is NEW since the last post
    lucy rerun rc_watch --post --since 2026-12-13 --all   # everything still waiting, new or not

What counts, per person (a contact's "<Name> - Line N" numbers are the same
person; a number not in Taylor's book is its own person):
  * REACHING OUT = a text from them to Taylor's line, or an inbound call that
    was not picked up (missed, voicemail).
  * ANSWERED = after it, a text typed from Taylor's line to any of their
    numbers (Lucy's own templates -- wrap-up, shipped, delivered, check-ins --
    are not answers), a rep writing in their group thread, a call we made to
    them, or a call from them that was picked up.
  * NEEDS A REPLY = something unanswered that is not just a closer: a bare
    ok / thanks / tapback / blank picture does not need one. A missed call
    always does.
  * A rep's own message in a customer's group thread is not a request to
    Taylor; it counts only when it is one-to-one with Taylor's line or names
    Taylor. A rep = a sender seen in 2+ customers' group threads.

Only what is NEW since the last post is sent (state file keyed by person and
their newest unanswered contact), so an hourly run is quiet when nothing
changed. Read-only on RingCentral: the unread guard puts back any text that
turned Read while this ran. Never writes to a Sheet.

Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from typing import Dict, List, Optional, Sequence

from automations.rc_contact_sync import config as C
from automations.rc_contact_sync import ringcentral as RC

REPORT_ID = "rc_watch"
STATE_PATH = C.CONFIG_DIR / "rc-watch-posted.json"
CARLOS = "U046G04P5LG"
SEBASTIAN = "U05LLCCSB2Q"
LOOKBACK_DAYS = 14
FIRST_HOUR, LAST_HOUR = 7, 22         # posts 7am-10pm; overnight ones go at 7
# Toll-free senders are businesses' robots (12/20: AT&T's "Thanks for requesting
# a callback!" from 855-419-7365), never a customer waiting on Taylor.
TOLL_FREE = ("800", "833", "844", "855", "866", "877", "888")
MAX_TEXTS = 3                         # newest unanswered texts quoted per person
ANSWERED_CALLS = ("accepted", "call connected", "answered", "received")


# --- pure helpers (tested without a login) ----------------------------------------

def _clip(s: str, n: int = 220) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# Short sign-offs needs_no_reply misses (first run 12/20: "Yes thanks", "Okay,
# I will do that", "don't worry i already talk to that text about the watches").
CLOSER_STARTS = ("ok", "okay", "yes", "yeah", "yep", "si ", "sí ", "perfect", "great", "got it",
                 "will do", "sounds good", "alright", "all set")
CLOSER_ANYWHERE = ("thank", "gracias", "don't worry", "dont worry", "no worries",
                   "never mind", "nevermind", "all set", "i'm all set", "im all set")


# ... unless the short text asks for something (12/25: "I'm available right now.
# Thank you" answered an offer to call, "Yeah I will need help activating" --
# both were hidden as sign-offs for the "thank" / "yeah" in them).
ASKING_RE = re.compile(
    r"\bavailable\b|\bhelp\b|\bneed\b|\bcall me\b|\bstill (?:not|no|don'?t|waiting|have)\b"
    r"|\bnot working\b|\bdisponible\b|\bayud\w*|\bnecesit\w*|\bll[aá]m[ae]\w*", re.I)
NOT_ASKING_RE = re.compile(
    r"\b(?:no|don'?t|do not|didn'?t|won'?t) (?:\w+ )?(?:need|help)\b"
    r"|\b(?:thanks?|thank you|gracias) (?:so much |a lot )?(?:for|por)\b[^.,!?]{0,20}\b(?:help|ayud\w*)"
    r"|\bno (?:\w+ )?(?:necesit|ayud)\w*", re.I)


def is_asking(body: str) -> bool:
    """The text wants something from us, whatever polite word it carries."""
    return bool(ASKING_RE.search(NOT_ASKING_RE.sub(" ", str(body or "").replace("\u2019", "'"))))


def is_closer(body: str) -> bool:
    """A text that needs no answer: blank / picture, a tapback, a bare ok,
    or a short sign-off with no question in it."""
    from automations.rc_contact_sync.followup import _TAPBACKS, needs_no_reply
    b = " ".join(str(body or "").lower().split())
    if not b.strip(" .!") or b.startswith(_TAPBACKS):
        return True
    if "?" in b:                  # "Ok but when does it ship?" is a question
        return False
    if is_asking(b):
        return False
    if needs_no_reply(body):
        return True
    if len(b) > 60:
        return False
    return b.startswith(CLOSER_STARTS) or any(n in b for n in CLOSER_ANYWHERE)


# A rep's own order summary pasted into the thread (first run 12/20: "D2D Wrap
# Up Old Account # ... Number Transfer Pin", "Welcome to Verizon ... Office
# Location Code"): never a request, never an answer.
WRAPUP_NEEDLES = ("old account #", "number transfer pin", "office location code",
                  "welcome to verizon", "order wrap-up", "order wrap up", "d2d wrap up",
                  "verizon port center", "payoff rebates")


def is_auto(body: str) -> bool:
    """One of Lucy's own texts, or a rep's pasted wrap-up: never an answer
    and never a request."""
    from automations.rc_contact_sync import inbox
    low = (body or "").lower()
    return (inbox.template_of(body) != "typed by a person (not a template)"
            or ("order #" in low and "ban" in low)
            or any(n in low for n in WRAPUP_NEEDLES))


def find_reps(msgs: Sequence[dict], ours: set) -> set:
    """Senders seen in group threads with 2+ different other people: reps."""
    from automations.rc_contact_sync.inbox import _recipients, _sender
    seen: Dict[str, set] = {}
    for m in msgs:
        if m.get("direction") != "Inbound":
            continue
        s = _sender(m)
        others = {n for n in _recipients(m) if n and n not in ours and n != s}
        if others:
            seen.setdefault(s, set()).update(others)
    return {s for s, o in seen.items() if len(o) >= 2}


PHOTO_ONLY = "[sent a photo, no text]"


def has_file(m: dict) -> bool:
    """The text carried a picture or PDF (its own words are a text/plain part)."""
    return any(not str(x.get("contentType") or "text/plain").startswith("text/")
               for x in m.get("attachments") or [])


def waiting(msgs: Sequence[dict], calls: Optional[Sequence[dict]], names: Dict[str, str],
            ours: set, reps: set) -> List[Dict]:
    """Everyone with unanswered contact that needs a reply, newest first:
    {who, numbers, since, newest, texts: [(when, body)], calls: [(when, result)]}."""
    from automations.rc_contact_sync.inbox import _base, _recipients, _sender, _when

    def who(n: str) -> str:
        return _base(names[n]) if n in names else RC.e164(n)

    events: Dict[str, List[tuple]] = {}      # who -> [(when, kind, detail, number)]

    def add(n, when, kind, detail=""):
        if n and n not in ours and len(n) == 10 and n[:3] not in TOLL_FREE:
            events.setdefault(who(n), []).append((when, kind, detail, n))

    for m in msgs:
        body = str(m.get("subject") or "")
        when = _when(m)
        s, to = _sender(m), [n for n in _recipients(m) if n]
        others = [n for n in to if n not in ours and n != s]
        if m.get("direction") == "Outbound":
            if not is_auto(body):
                for n in to:
                    add(n, when, "answer")
            continue
        if s in reps:
            # a rep in the thread answers the customers in it ...
            if not is_auto(body):
                for n in others:
                    add(n, when, "answer")
            # ... and is only asking Taylor when it is one-to-one or names Taylor
            if (not others or "taylor" in body.lower()) and not is_auto(body):
                add(s, when, "text", body)
            continue
        if not body.strip() and has_file(m):
            body = PHOTO_ONLY         # a picture with no words is not a sign-off
        if not is_auto(body):
            add(s, when, "text", body)
    for c in calls or []:
        when = c["when"].strftime("%Y-%m-%d %H:%M")
        if c["inbound"]:
            picked = (c.get("result") or "").lower() in ANSWERED_CALLS
            add(c["from"], when, "answer" if picked else "call", c.get("result") or "Missed")
        else:
            add(c["to"], when, "answer")

    out: List[Dict] = []
    for person, evs in events.items():
        evs.sort(key=lambda e: e[0])
        last_answer = max((e[0] for e in evs if e[1] == "answer"), default="")
        open_ = [e for e in evs if e[1] != "answer" and e[0] > last_answer]
        need = [e for e in open_ if e[1] == "call" or not is_closer(e[2])]
        # they had the last word and it was "ok, I see it" / "yes thanks": closed
        if not need or (open_[-1][1] == "text" and is_closer(open_[-1][2])):
            continue
        out.append({
            "who": person,
            "numbers": sorted({e[3] for e in open_}),
            "since": need[0][0], "newest": open_[-1][0],
            "texts": [(e[0], e[2]) for e in need if e[1] == "text"][-MAX_TEXTS:],
            "calls": [(e[0], e[2]) for e in need if e[1] == "call"],
            "answered_before": last_answer})
    return sorted(out, key=lambda w: w["newest"], reverse=True)


def new_since_post(items: Sequence[Dict], state: Dict[str, str]) -> List[Dict]:
    """Only people whose newest unanswered contact is newer than what was posted."""
    return [w for w in items if w["newest"] > state.get(w["who"], "")]


def _ago(when: str, now: dt.datetime) -> str:
    try:
        t = dt.datetime.strptime(when, "%Y-%m-%d %H:%M")
    except ValueError:
        return when
    day = "today" if t.date() == now.date() else (
        "yesterday" if t.date() == now.date() - dt.timedelta(days=1)
        else "%s %d/%d" % (t.strftime("%a"), t.month, t.day))
    return "%s %d:%02d%s" % (day, t.hour % 12 or 12, t.minute, "am" if t.hour < 12 else "pm")


def slack_text(items: Sequence[Dict], reps_of: Dict[str, str], now: dt.datetime,
               still: int = 0) -> str:
    lines = [":iphone: *Taylor's line: %d %s a reply*" % (
        len(items), "person needs" if len(items) == 1 else "people need")]
    for w in items:
        rep = next((reps_of[n] for n in w["numbers"] if reps_of.get(n)), "")
        nums = ", ".join("%s-%s-%s" % (n[:3], n[3:6], n[6:]) for n in w["numbers"])
        lines.append("")
        lines.append("• *%s*  %s%s  ·  waiting since %s" % (
            w["who"], nums, ("  ·  rep: %s" % rep) if rep else "", _ago(w["since"], now)))
        for when, res in w["calls"]:
            lines.append("    :telephone_receiver: missed call %s%s" % (
                _ago(when, now), " (%s)" % res if res and res.lower() not in ("missed",) else ""))
        for when, body in w["texts"]:
            lines.append("    > %s  _(%s)_" % (_clip(body) or "(picture / blank)", _ago(when, now)))
    if still:
        lines.append("")
        lines.append("_%d more from earlier still have no answer._" % still)
    lines.append("")
    lines.append("_Texts I read stay unread in RingCentral._")
    return "\n".join(lines)


def in_window(now: dt.datetime, until: dt.date) -> bool:
    return now.date() <= until and FIRST_HOUR <= now.hour <= LAST_HOUR


# --- the run ------------------------------------------------------------------------

def reps_by_phone(log=print) -> Dict[str, str]:
    """{phone: rep} off the NDS Order Log tab, so each person shows their rep."""
    try:
        from automations.nds_metrics import order_log_tab as T
        from automations.recruiting_report.fill import _retry, open_by_key
        rows = _retry(lambda: open_by_key(T.VANTURA_SHEET_ID).worksheet(T.TAB).get_all_values())
        h = [x.strip().lower() for x in rows[0]]
        ip, ir = h.index("phone #"), h.index("rep")
        return {RC.norm_phone(r[ip]): r[ir].strip() for r in rows[1:]
                if len(r) > max(ip, ir) and RC.norm_phone(r[ip])}
    except Exception as e:  # noqa: BLE001
        log("  (rep lookup off the NDS Order Log failed: %s: %s)" % (type(e).__name__, str(e)[:120]))
        return {}


def _load() -> Dict[str, str]:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def _save(state: Dict[str, str]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(STATE_PATH)


def post(text: str, log=print) -> None:
    from automations.icd_alerts.post import assert_posting_as_lucy
    from automations.shared import slack_metrics_post as smp
    assert_posting_as_lucy(log=log)
    client = smp._client()
    ch = client.conversations_open(users="%s,%s" % (CARLOS, SEBASTIAN))["channel"]["id"]
    client.chat_postMessage(channel=ch, text=text, unfurl_links=False, unfurl_media=False)
    log("✓ posted to Carlos + Sebastian as Lucy (%s)" % ch)


def run(*, live: bool, since: Optional[dt.date], everything: bool, until: dt.date,
        force: bool = False, log=print) -> int:
    from automations.rc_contact_sync import followup as F
    from automations.rc_contact_sync import inbox
    now = dt.datetime.now()
    if not force and not in_window(now, until):
        log("outside the watch window (%02d:00-%02d:59, through %s) -- nothing to do"
            % (FIRST_HOUR, LAST_HOUR, until))
        print("=== done ===", flush=True)
        return 0
    since = since or (now.date() - dt.timedelta(days=LOOKBACK_DAYS))
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    watch_token = RC.token(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else token
    watch_ext = str(creds["watch_extension_id"])
    names = inbox.name_map(RC.address_book(token, str(creds["contacts_extension_id"])))
    msgs = inbox._messages_since(watch_token, watch_ext, since)
    calls = F.call_log(watch_token, watch_ext, since, log=log)
    ours = {inbox._sender(m) for m in msgs if m.get("direction") == "Outbound"}
    reps = find_reps(msgs, ours)
    items = waiting(msgs, calls, names, ours, reps)
    log("%d text(s), %s call(s) since %s; %d people waiting on a reply%s"
        % (len(msgs), "?" if calls is None else len(calls), since, len(items),
           " (CALL LOG UNREADABLE: missed calls not checked)" if calls is None else ""))
    state = _load()
    fresh = list(items) if everything else new_since_post(items, state)
    for w in items:
        log("  %s %s  %s  since %s  texts %d  missed calls %d" % (
            "NEW" if w in fresh else "   ", w["who"], ",".join(w["numbers"]), w["since"],
            len(w["texts"]), len(w["calls"])))
    if not fresh:
        log("nothing new to send")
        print("=== done ===", flush=True)
        return 0
    text = slack_text(fresh, reps_by_phone(log=log), now, still=len(items) - len(fresh))
    log("---\n%s\n---" % text)
    if not live:
        log("PREVIEW -- nothing posted (pass --post)")
        print("=== done ===", flush=True)
        return 0
    post(text, log=log)
    for w in items:
        state[w["who"]] = max(state.get(w["who"], ""), w["newest"])
    _save(state)
    print("=== done ===", flush=True)
    return 0


# --- detail: everything on the line for a few numbers (read-only) ------------------

VM_WHISPER = "mlx-community/whisper-small-mlx"   # multilingual: callers leave Spanish voicemails


def _vm_transcript(token: str, m: dict, hear: bool = False) -> str:
    """A voicemail's transcription text. RingCentral's own when it has one;
    with hear=True and none there, the recording is downloaded and Whisper
    (on this Mac) hears it. '' when neither works."""
    import requests
    for a in m.get("attachments") or []:
        if a.get("type") == "AudioTranscription" and a.get("uri"):
            try:
                r = RC._authed(requests.get, a["uri"], token, timeout=25)
                if r.ok and r.text.strip():
                    return r.text.strip()
            except Exception:  # noqa: BLE001
                pass
    if not hear:
        return ""
    for a in m.get("attachments") or []:
        if a.get("type") == "AudioRecording" and a.get("uri"):
            import tempfile
            try:
                r = RC._authed(requests.get, a["uri"], token, timeout=60)
                if not r.ok:
                    return "(could not download the recording: %s)" % r.status_code
                ext = ".mp3" if "mpeg" in (a.get("contentType") or "") else ".wav"
                with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
                    f.write(r.content)
                import mlx_whisper
                got = mlx_whisper.transcribe(f.name, path_or_hf_repo=VM_WHISPER)
                return "[Whisper, %s] %s" % (got.get("language", "?"), (got.get("text") or "").strip())
            except Exception as e:  # noqa: BLE001
                return "(Whisper could not hear it: %s: %s)" % (type(e).__name__, str(e)[:150])
    return ""


def detail(numbers: Sequence[str], since: dt.date, hear: bool = False, save_vm: bool = False,
           save_files: bool = False, log=print) -> int:
    """Every text (both ways, group members, attachments), call and voicemail
    transcript touching these numbers since `since`. Reads only."""
    from automations.rc_contact_sync import followup as F
    from automations.rc_contact_sync import inbox
    want = [RC.norm_phone(n) for n in numbers if RC.norm_phone(n)]
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    watch_token = RC.token(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else token
    watch_ext = str(creds["watch_extension_id"])
    names = inbox.name_map(RC.address_book(token, str(creds["contacts_extension_id"])))
    msgs = inbox._messages_since(watch_token, watch_ext, since)
    calls = F.call_log(watch_token, watch_ext, since, log=log) or []
    vms = []
    start = dt.datetime.combine(since, dt.time.min).astimezone()
    try:
        vms = RC._get(watch_token, "/restapi/v1.0/account/~/extension/%s/message-store" % watch_ext,
                      {"messageType": "VoiceMail", "perPage": 250,
                       "dateFrom": start.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                      ).get("records", [])
    except RC.RCError as e:
        log("  voicemail NOT readable: %s" % str(e)[:200])

    def label(n: str) -> str:
        return "%s (%s)" % (names[n], n) if n in names else n

    vm_files: Dict[str, bytes] = {}

    for n in want:
        log("\n==================== %s ====================" % label(n))
        rows = []
        for m in msgs:
            s, to = inbox._sender(m), [x for x in inbox._recipients(m) if x]
            if n != s and n not in to:
                continue
            att = [a.get("contentType", "") for a in (m.get("attachments") or [])
                   if not str(a.get("contentType", "")).startswith("text/")]
            rows.append((inbox._when(m), "%s %s -> %s%s: %s" % (
                "OUT" if m.get("direction") == "Outbound" else "IN ",
                label(s), ", ".join(label(x) for x in to),
                ("  [attached: %s]" % ", ".join(att)) if att else "",
                str(m.get("subject") or "").replace("\n", " / "))))
        for c in calls:
            if n not in (c["from"], c["to"]):
                continue
            rows.append((c["when"].strftime("%Y-%m-%d %H:%M"), "CALL %s %s -> %s  result=%s  %ss" % (
                "IN " if c["inbound"] else "OUT", label(c["from"]), label(c["to"]),
                c.get("result"), c.get("seconds"))))
        for m in vms:
            if inbox._sender(m) != n:
                continue
            rows.append((inbox._when(m), "VOICEMAIL from %s: %s" % (
                label(n), _vm_transcript(watch_token, m, hear=hear) or "(no transcript)")))
        if save_vm:
            for m in vms:
                if inbox._sender(m) != n:
                    continue
                for a in m.get("attachments") or []:
                    if a.get("type") == "AudioRecording" and a.get("uri"):
                        import requests
                        r = RC._authed(requests.get, a["uri"], watch_token, timeout=60)
                        if r.ok:
                            ext = "mp3" if "mpeg" in (a.get("contentType") or "") else "wav"
                            vm_files["%s_%s.%s" % (n, inbox._when(m).replace(" ", "_").replace(":", ""), ext)] = r.content
        if save_files:
            # pictures / PDFs the texts carried, for a Mac to open
            import requests
            for m in msgs:
                s, to = inbox._sender(m), [x for x in inbox._recipients(m) if x]
                if n != s and n not in to:
                    continue
                for i, a in enumerate(m.get("attachments") or []):
                    ct = str(a.get("contentType", ""))
                    if ct.startswith("text/") or not a.get("uri"):
                        continue
                    r = RC._authed(requests.get, a["uri"], watch_token, timeout=60)
                    if r.ok:
                        ext = ct.split("/")[-1].split(";")[0] or "bin"
                        vm_files["%s_%s_%d.%s" % (n, inbox._when(m).replace(" ", "_").replace(":", ""), i, ext)] = r.content
        for when, line in sorted(rows):
            log("%s  %s" % (when, line))
        if not rows:
            log("(nothing since %s)" % since)
    if (save_vm or save_files) and vm_files:
        # the recordings go to the private 'file drop' tab, zipped, for a Mac
        # that can hear them (Whisper is not on every Lucy)
        import io
        import zipfile
        from automations.shared import lucy_send_file as L
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, data in vm_files.items():
                z.writestr(name, data)
        tmp = C.CONFIG_DIR / "rc-watch-voicemails.zip"
        tmp.write_bytes(buf.getvalue())
        try:
            log("%d file(s) -> the '%s' tab (%d chunk(s))"
                % (len(vm_files), L.TAB, L.drop(str(tmp), "rc files")))
        finally:
            tmp.unlink()
    print("=== done ===", flush=True)
    return 0


def matches(msgs: Sequence[dict], phrases: Sequence[str]) -> List[dict]:
    """The texts whose words hold any of the phrases (case ignored)."""
    want = [p.strip().lower() for p in phrases if p.strip()]
    return [m for m in msgs if any(p in str(m.get("subject") or "").lower() for p in want)]


def grep(phrases: Sequence[str], since: dt.date, log=print) -> int:
    """Every text on the line since `since` that says one of the phrases --
    how Taylor has answered a kind of question before. Reads only."""
    from automations.rc_contact_sync import inbox
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    watch_token = RC.token(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else token
    names = inbox.name_map(RC.address_book(token, str(creds["contacts_extension_id"])))
    msgs = inbox._messages_since(watch_token, str(creds["watch_extension_id"]), since)
    hits = sorted(matches(msgs, phrases), key=inbox._when)
    log("%d of %d text(s) since %s say one of %s" % (len(hits), len(msgs), since, list(phrases)))
    for m in hits:
        s, to = inbox._sender(m), [x for x in inbox._recipients(m) if x]
        log("%s  %s %s -> %s: %s" % (inbox._when(m), "OUT" if m.get("direction") == "Outbound" else "IN ",
                                     names.get(s, s), ", ".join(names.get(x, x) for x in to),
                                     str(m.get("subject") or "").replace("\n", " / ")))
    print("=== done ===", flush=True)
    return 0


def recording_summary(records: Sequence[dict]) -> Dict[str, object]:
    """Of these call-log records, which were answered and which RingCentral
    kept audio for. `recorded` holds (start, type, seconds, contentUri)."""
    answered = [r for r in records if (r.get("result") or "") in ("Accepted", "Call connected")]
    recorded = [(r.get("startTime") or "", (r.get("recording") or {}).get("type") or "?",
                 r.get("duration") or 0, (r.get("recording") or {}).get("contentUri") or "")
                for r in records if r.get("recording")]
    return {"calls": len(records), "answered": len(answered), "recorded": recorded}


def call_file_name(r: dict) -> str:
    """'2026-01-02_1322_IN_5550001111.mp3': the call's local start, its
    direction and the other side's number."""
    from automations.rc_contact_sync import followup as F
    inbound = (r.get("direction") or "").lower() == "inbound"
    other = RC.norm_phone((r.get("from" if inbound else "to") or {}).get("phoneNumber", ""))
    when = F._local(r.get("startTime") or "")
    return "%s_%s_%s.mp3" % (when.strftime("%Y-%m-%d_%H%M%S") if when else "no-time",
                             "IN" if inbound else "OUT", other or "unknown")


def zip_part(files: Sequence[tuple], part: int, size: int) -> tuple:
    """(bytes of part `part`, how many parts) of one zip holding these
    (name, data) pairs. The same files always give the same zip, so parts
    fetched by separate runs join back together."""
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files:
            z.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), data)
    whole = buf.getvalue()
    return whole[(part - 1) * size:part * size], (len(whole) + size - 1) // size


def save_calls(records: Sequence[dict], token: str, part: int, log=print) -> int:
    """The recorded calls' audio -> the private 'file drop' tab, for a Mac
    that can hear it. One drop holds ~2 MB, so ask for part 1, 2, ... in turn.
    Returns 1 when a recording could not be downloaded."""
    import time
    import requests
    from automations.shared import lucy_send_file as L
    files = []
    for r in sorted(records, key=lambda x: x.get("startTime") or ""):
        uri = (r.get("recording") or {}).get("contentUri")
        if not uri:
            continue
        got = RC._authed(requests.get, uri, token, timeout=90)
        if got.status_code == 429:
            time.sleep(61)
            got = RC._authed(requests.get, uri, token, timeout=90)
        if not got.ok:
            log("could not download a recording: %s" % got.status_code)
            return 1
        files.append((call_file_name(r), got.content))
    data, parts = zip_part(files, part, L.MAX_BYTES)
    if not data:
        log("no part %d: %d recording(s), %d part(s)" % (part, len(files), parts))
        return 0
    tmp = C.CONFIG_DIR / ("rc-calls.zip.part%d" % part)
    tmp.write_bytes(data)
    try:
        log("%d recording(s), part %d of %d -> the '%s' tab (%d chunk(s))"
            % (len(files), part, parts, L.TAB, L.drop(str(tmp), "rc calls %d/%d" % (part, parts))))
    finally:
        tmp.unlink()
    return 0


def recordings(since: dt.date, save_part: int = 0, log=print) -> int:
    """Can the line's calls be listened to? Counts the calls RingCentral kept
    a recording of and tries to open the newest one. No names, numbers or
    audio are printed or saved. Reads only. With save_part, that part of the
    audio goes to the private file-drop tab instead."""
    import requests
    creds = C.rc_creds()
    info = RC.token_info(creds)
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    watch_info = RC.token_info(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else info
    token = watch_info["access_token"]
    log("app permissions: %s" % (watch_info.get("scope") or "?"))
    start = dt.datetime.combine(since, dt.time.min).astimezone().astimezone(dt.timezone.utc)
    records: List[dict] = []
    page = 1
    while True:
        data = RC._get(token, "/restapi/v1.0/account/~/extension/%s/call-log" % creds["watch_extension_id"],
                       {"type": "Voice", "view": "Detailed", "perPage": 250, "page": page,
                        "dateFrom": start.strftime("%Y-%m-%dT%H:%M:%SZ")})
        records += data.get("records", [])
        if not data.get("navigation", {}).get("nextPage"):
            break
        page += 1
    got = recording_summary(records)
    log("%d call(s) since %s, %d answered, %d with a recording"
        % (got["calls"], since, got["answered"], len(got["recorded"])))
    for when, kind, secs, _uri in sorted(got["recorded"])[-20:]:
        log("  %s  %s  %ss" % (when, kind, secs))
    if save_part:
        rc = save_calls(records, token, save_part, log=log)
        print("=== done ===", flush=True)
        return rc
    uris = [x[3] for x in sorted(got["recorded"]) if x[3]]
    if uris:
        r = RC._authed(requests.get, uris[-1], token, timeout=60)
        log("opening the newest recording -> %s, %s, %d bytes%s" % (
            r.status_code, r.headers.get("Content-Type", "?"), len(r.content),
            "" if r.ok else ": " + r.text[:300]))
    try:
        import mlx_whisper  # noqa: F401
        log("Whisper is on this Mac")
    except ImportError:
        log("Whisper is NOT on this Mac")
    print("=== done ===", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rc_watch", description=__doc__.split("\n")[0])
    ap.add_argument("--post", action="store_true", help="post to Slack (default: preview)")
    ap.add_argument("--since", default=None, metavar="YYYY-MM-DD",
                    help="how far back to read (default: %d days)" % LOOKBACK_DAYS)
    ap.add_argument("--all", action="store_true", help="everyone still waiting, not just new ones")
    ap.add_argument("--until", default="2026-12-27", metavar="YYYY-MM-DD",
                    help="last day of the watch (Taylor back)")
    ap.add_argument("--any-hour", action="store_true", help="ignore the 7am-10pm window")
    ap.add_argument("--detail", default="", metavar="PHONE,PHONE",
                    help="instead: every text, call and voicemail for these numbers (reads only)")
    ap.add_argument("--save-vm", action="store_true",
                    help="with --detail: zip the voicemail recordings into the private file-drop tab")
    ap.add_argument("--hear", action="store_true",
                    help="with --detail: Whisper hears voicemails RingCentral did not transcribe")
    ap.add_argument("--save-files", action="store_true",
                    help="with --detail: zip the pictures/PDFs the texts carried into the file-drop tab")
    ap.add_argument("--grep", default="", metavar="WORDS|WORDS",
                    help="instead: every text since --since that says one of these (| between them)")
    ap.add_argument("--recordings", action="store_true",
                    help="instead: which of the line's calls have a recording, and can we open one (reads only)")
    ap.add_argument("--save-calls", type=int, default=0, metavar="PART",
                    help="with --recordings: the calls' audio into the private file-drop tab, part 1, 2, ... in turn")
    a = ap.parse_args(argv)
    if a.recordings:
        return recordings(dt.date.fromisoformat(a.since) if a.since
                          else dt.date.today() - dt.timedelta(days=LOOKBACK_DAYS), save_part=a.save_calls)
    if a.grep:
        return grep(a.grep.split("|"), dt.date.fromisoformat(a.since) if a.since
                    else dt.date.today() - dt.timedelta(days=LOOKBACK_DAYS))
    if a.detail:
        return detail(a.detail.split(","), dt.date.fromisoformat(a.since) if a.since
                      else dt.date.today() - dt.timedelta(days=LOOKBACK_DAYS), hear=a.hear, save_vm=a.save_vm,
                      save_files=a.save_files)
    return run(live=a.post, since=dt.date.fromisoformat(a.since) if a.since else None,
               everything=a.all, until=dt.date.fromisoformat(a.until), force=a.any_hour)


if __name__ == "__main__":
    import sys
    from automations.rc_contact_sync.unread_guard import guarded
    sys.exit(guarded(main))
