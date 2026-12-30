"""Text each disposition posting into its campaign's iMessage group.

Runs on Lucy 2, where Messages is signed in as `alphletegp` — the same machine
and the same AppleScript path the mini_control `sendtext` action proved working
unattended on 2026-08-03.

Two things make this different from `sendtext`, and both matter:

1. It targets a GROUP, not a phone number. `sendtext` resolves a buddy from a
   number and has no group path at all. Groups are addressed by `chat id`.
2. It carries the IMAGE. Sending an image to a bare number is unsolved on macOS
   (see swag_welcome.imessage — the card auto-send is switched off for exactly
   that reason), but sending one to a GROUP works and is proven: Texas de Brazil
   delivered multi-page images with `send (POSIX file ...) to theChat`. So the
   group requirement is what makes the image requirement achievable.

THE RULE HERE: resolve the group by NAME on every single send, never store a
GUID. A group's chat id is regenerated whenever its membership changes, and a
stale id does not raise — Messages happily "sends" into a thread nobody can see.
That is precisely how the TdB texts went missing for weeks. Carlos is actively
adding people to these groups, so the ids are guaranteed to churn.

An ambiguous or missing name raises. It must never fall back to "pick the first
match" — texting an office's numbers into the wrong leaders' group is worse than
not texting at all.

Python 3.9-safe (Lucy 2's runtime).
"""
from __future__ import annotations

import platform
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from automations.b2b_dispositions import config as cfg
from automations.shared import messages_lock


# QUIET DAYS (Carlos 2026-11-26, Thanksgiving): "Stop the rest of the texts
# today on my text chains unless it's a sale post". On a listed day every text
# to the listed chats is skipped (reported ok + muted, so callers don't retry
# or raise a corrections ticket) unless the caller says it is a sale post --
# only icd_alerts' live sales standings pass sale_post=True. Slack is untouched.
MUTED_NON_SALE = {
    "2026-11-26": ("new a players", "att b2b leaders"),
}


def _muted(name: str, resolved: str = "", sale_post: bool = False,
           today: "Optional[str]" = None) -> bool:
    if sale_post:
        return False
    import datetime as _dt
    chats = MUTED_NON_SALE.get(today or _dt.date.today().isoformat())
    if not chats:
        return False
    names = {str(n or "").strip().lower() for n in (name, resolved)}
    return any(c in names for c in chats)


# ONE MESSAGE, NOT TWO (Carlos 2026-12-30): "when you send texts with
# screenshots it comes in as two texts messages. the title and the
# screenshot. moving forward on aplayers and the b2b leaders can you have it
# send as 1 message vs 2". Messages can't put a caption and a picture in one
# bubble over AppleScript, so for these chats the words are drawn as a band
# on top of the FIRST picture and the separate text is not sent. Nothing is
# dropped: every line of the text is on the picture. Text-only sends and
# every other chat are unchanged.
ONE_MESSAGE_CHATS = ("new a players", "att b2b leaders")


def _one_message_chat(name: str, resolved: str = "") -> bool:
    names = {str(n or "").strip().lower() for n in (name, resolved)}
    return any(c in names for c in ONE_MESSAGE_CHATS)


_BAND_FONTS = ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
               "/Library/Fonts/Arial Bold.ttf",
               "C:/Windows/Fonts/arialbd.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def caption_on_image(text: str, image: Path, out: Path) -> Path:
    """`image` with `text` drawn in a white band above it, saved to `out`.
    Sized off the picture's width so it reads the same on a phone whether
    the board is 1200 or 2500 px wide; long lines wrap, blank lines stay."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(image).convert("RGB")
    w = img.width
    size = max(28, int(w * 0.024))
    font = None
    for f in _BAND_FONTS:
        try:
            font = ImageFont.truetype(f, size)
            break
        except Exception:  # noqa: BLE001
            continue
    if font is None:
        font = ImageFont.load_default()
    pad = int(size * 0.8)
    probe = ImageDraw.Draw(img)

    def _wide(t: str) -> int:
        b = probe.textbbox((0, 0), t, font=font)
        return b[2] - b[0]

    lines: List[str] = []
    for raw in (text or "").replace("*", "").splitlines():
        words, cur = raw.split(" "), ""
        for wd in words:
            nxt = (cur + " " + wd) if cur else wd
            if cur and _wide(nxt) > w - 2 * pad:
                lines.append(cur)
                cur = wd
            else:
                cur = nxt
        lines.append(cur)
    while lines and not lines[-1].strip():
        lines.pop()
    line_h = int(size * 1.3)
    band = pad + line_h * max(len(lines), 1) + pad // 2
    canvas = Image.new("RGB", (w, band + img.height), "white")
    d = ImageDraw.Draw(canvas)
    y = pad
    for ln in lines:
        d.text((pad, y), ln, fill=(20, 20, 20), font=font)
        y += line_h
    canvas.paste(img, (0, band))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


class GroupTextError(RuntimeError):
    """Raised when a group can't be resolved, or Messages refuses the send."""


# Messages is a SANDBOXED app, and it silently drops an attachment it isn't
# allowed to read — the send returns success and the picture simply never
# appears. Proven on Lucy 2 2026-08-06: the identical PNG sent from the repo's
# output/ tree, the home folder, Downloads and /tmp all vanished, while the copy
# in ~/Pictures arrived. Nothing about the addressing, the image format or Full
# Disk Access mattered; only the directory did.
#
# So every attachment is copied into ~/Pictures before it is handed over. Keep
# this staging step — sending straight from output/ looks like it works and
# quietly delivers text with no picture.
STAGING_DIR = Path.home() / "Pictures" / "AlphaleteDispositions"


def _stage_for_messages(path: Path) -> Path:
    """Copy an image somewhere Messages is permitted to read it."""
    import shutil
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    dest = STAGING_DIR / path.name
    if path.resolve() != dest.resolve():
        shutil.copy(path, dest)
    return dest


def _osascript(script: str, timeout: int = 300) -> str:
    """One AppleScript against Messages.

    The wide default timeout is deliberate and load-bearing. Every Apple Event to
    Messages from a not-yet-authorized process pops the one-time macOS "… wants
    to control Messages" consent dialog and BLOCKS until a human answers it. A
    short timeout kills osascript and dismisses that dialog before anyone can
    click Allow — which is why the first `sendtext` attempts failed on a machine
    with nobody watching (commit 7dbbefb). 300s keeps it clickable.
    """
    if platform.system() != "Darwin":
        raise GroupTextError("iMessage sending needs macOS + Messages.app")
    try:
        proc = subprocess.run(["osascript", "-e", script],
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GroupTextError(
            "Messages did not answer in %ds — most likely the one-time "
            "'… wants to control Messages' dialog is sitting unanswered on this "
            "machine. A human at Lucy 2 has to click Allow once." % timeout)
    except Exception as e:  # noqa: BLE001
        raise GroupTextError("osascript failed to launch: %s" % str(e)[:160])
    if proc.returncode != 0:
        raise GroupTextError((proc.stderr or "osascript failed").strip()[:300])
    return (proc.stdout or "").strip()


def find_groups(name: str) -> List[Dict]:
    """Every chat whose display name contains `name`, as {id, name, participants}.

    Substring, not equality: the AT&T group's real name ends in a trailing space
    ("ATT B2B Leaders "), and Messages preserves it.
    """
    safe = (name or "").replace("\\", "\\\\").replace('"', '\\"')
    out = _osascript(
        'tell application "Messages"\n'
        '  set res to ""\n'
        '  try\n'
        '    set hits to (chats whose name contains "%s")\n'
        '  on error\n'
        '    set hits to {}\n'
        '    repeat with c in chats\n'
        '      set nm to ""\n'
        '      try\n'
        '        set nm to name of c as text\n'
        '      end try\n'
        '      if nm contains "%s" then set end of hits to c\n'
        '    end repeat\n'
        '  end try\n'
        '  repeat with c in hits\n'
        '    set nm to ""\n'
        '    try\n'
        '      set nm to name of c as text\n'
        '    end try\n'
        '    set pc to 0\n'
        '    try\n'
        '      set pc to count of participants of c\n'
        '    end try\n'
        '    set res to res & (id of c) & tab & nm & tab & pc & linefeed\n'
        '  end repeat\n'
        '  return res\n'
        'end tell' % (safe, safe))
    found = []
    for line in (out or "").splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].strip():
            continue
        found.append({"id": parts[0].strip(),
                      "name": parts[1] if len(parts) > 1 else "",
                      "participants": parts[2].strip() if len(parts) > 2 else "?"})
    return found


def resolve_group(name: str) -> Dict:
    """The ONE live chat matching `name`. Raises on 0 or 2+ — never guesses.

    Called fresh for every send; the returned id is used immediately and thrown
    away. Do not cache it, and do not put it in config: see the module docstring.
    """
    hits = find_groups(name)
    if not hits:
        raise GroupTextError(
            "no iMessage group named %r on this machine — either Lucy isn't a "
            "member (Carlos adds her), or the name changed. Check with "
            "`lucy find_group %s --machine \"Lucy 2\"`." % (name, name))
    if len(hits) > 1:
        # AN EXACT NAME IS NOT A GUESS. The lookup matches by "contains", so a
        # group called "Lucy Test" is ambiguous the moment somebody makes
        # "Indelible Lucy Test" -- which happened on 2026-09-21, and would have
        # made a send to the one Megan created refuse forever. When exactly one
        # of the matches has the name typed in full, that is the one meant.
        # Two exact matches, or none, still refuse.
        exact = [h for h in hits
                 if (h.get("name") or "").strip() == (name or "").strip()]
        if len(exact) == 1:
            return exact[0]
        raise GroupTextError(
            "%d chats match %r (%s) — refusing to guess which one. Narrow the "
            "name in config.TEXT_ROUTES." % (
                len(hits), name,
                ", ".join("%s/%s participants" % (h["name"], h["participants"])
                          for h in hits)))
    return hits[0]


# --- addressing a group whose NAME is not usable -----------------------------
# Cyrus's managing-partners group renames itself several times an hour: Raf
# watched it cycle "Ambient Managing Partners 🔥" -> "1️⃣🎉" -> "Ambient
# Partners" -> "1️⃣🎉" within minutes, and by the time it was looked up on the
# mini it was "1️⃣🐦‍🔥". Its members do it; nobody is going to stop.
#
# A NAME-KEYED DESTINATION BREAKS THREE WAYS THERE, and only the first is
# loud: resolve_group raises and nothing sends; the per-room cadence marker is
# the address string, so a rename mints a fresh marker, reads as "never
# posted" and fires a board INSTANTLY (a rename storm becomes a text storm);
# and the gap list's "who is newly over" state is keyed the same way, so the
# ⏰ quietly stops appearing.
#
# THE ANSWER IS NOT A STORED GUID EITHER, which is what the module rule above
# is about: a membership change mints a new chat id and a stale one does not
# raise. Megan/Raf chose the third key, 2026-09-24: PIN THE PARTICIPANTS. A
# chat is identified by the handles in it, the display name is never read, and
# a `chat_guid` only breaks a tie between two chats holding the same people.
# So a rename is invisible, and a reminted id self-heals instead of sending
# into a thread nobody can see.
#
# The required set is a SUBSET, not the whole roster: Raf adds people to these
# groups, and a destination that breaks when a ninth member joins is a
# destination that breaks.


def _norm_handle(handle: str) -> str:
    """A handle as something two spellings of it can be compared by.

    Messages hands back "+13195609495", "(319) 560-9495" and sometimes a bare
    "3195609495" for the same person, so phones compare on their last ten
    digits. An email handle compares lowercased.
    """
    text = str(handle or "").strip()
    if "@" in text:
        return text.lower()
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def list_chats() -> List[Dict]:
    """Every chat on this machine as {id, name, handles}.

    One AppleScript pass, because the alternative is a round trip per chat.
    Participants are what this is for -- the name comes back only so a log
    line can say which room was picked.
    """
    out = _osascript(
        'tell application "Messages"\n'
        '  set res to ""\n'
        '  repeat with c in chats\n'
        '    set nm to ""\n'
        '    try\n'
        '      set nm to name of c as text\n'
        '    end try\n'
        '    set hs to ""\n'
        '    try\n'
        '      repeat with p in participants of c\n'
        '        set hs to hs & (handle of p) & ","\n'
        '      end repeat\n'
        '    end try\n'
        '    set res to res & (id of c) & tab & nm & tab & hs & linefeed\n'
        '  end repeat\n'
        '  return res\n'
        'end tell')
    chats = []
    for line in (out or "").splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].strip():
            continue
        raw = parts[2] if len(parts) > 2 else ""
        chats.append({
            "id": parts[0].strip(),
            "name": parts[1] if len(parts) > 1 else "",
            "handles": [h for h in (raw or "").split(",") if h.strip()],
        })
    return chats


def find_group_by_handles(require: Sequence, guid: str = "") -> List[Dict]:
    """Every chat whose participants INCLUDE all of `require`."""
    need = set(_norm_handle(h) for h in (require or []) if _norm_handle(h))
    if not need:
        return []
    hits = []
    for chat in list_chats():
        have = set(_norm_handle(h) for h in chat.get("handles") or [])
        if need <= have:
            hit = dict(chat)
            hit["participants"] = str(len(chat.get("handles") or []))
            hit["guid_matches"] = bool(guid) and chat["id"] == guid
            hits.append(hit)
    return hits


# How long to wait before the second look in resolve_dest. Long enough for
# Messages to finish whatever it was doing, short enough to cost a tick nothing.
RELOOK_SECONDS = 4.0


def resolve_dest(dest: Dict) -> Dict:
    """The ONE live chat this destination means. Raises on 0 or 2+.

    A destination carrying `require_handles` is resolved by PARTICIPANTS and
    its display name is never consulted. Anything else is a name-keyed
    destination and goes down the original path unchanged -- the seven groups
    already live must not change behaviour because a new one needed this.
    """
    require = dest.get("require_handles") or []
    if not require:
        return resolve_group(dest.get("group") or dest.get("channel_name") or "")

    guid = str(dest.get("chat_guid") or "")
    hits = find_group_by_handles(require, guid)
    if not hits:
        # LOOK TWICE BEFORE SAYING SOMEBODY LEFT. list_chats reads every
        # chat's members in one AppleScript pass, with a `try` round each
        # chat so one bad chat cannot cost the rest -- which also means a
        # Messages hiccup part-way through a chat hands back a SHORT member
        # list, and a short list matches nothing. One miss is not evidence:
        # Jamis 11/09, Jacob 11/10 and Natalia 11/11 (her first day) each got
        # "those numbers left the group" from a single tick, with the group
        # untouched and the very next tick delivering. A group that is really
        # gone is still gone a few seconds later.
        time.sleep(RELOOK_SECONDS)
        hits = find_group_by_handles(require, guid)
    label = dest.get("group") or "(participant-pinned group)"
    if not hits:
        raise GroupTextError(
            "no chat on this machine holds all of %s (%s) — either Lucy was "
            "removed from the group, or those numbers left it. The display "
            "name is deliberately not used, so a rename is NOT the cause."
            % (", ".join(require), label))
    if len(hits) > 1:
        # A GUID BREAKS THE TIE AND NEVER DECIDES ALONE. If the configured id
        # is one of the matches it is the one meant; two chats holding the
        # same people and neither matching the id is a refusal, not a guess.
        exact = [h for h in hits if h.get("guid_matches")]
        if len(exact) == 1:
            return exact[0]
        raise GroupTextError(
            "%d chats hold %s (%s) — refusing to guess which. Set chat_guid "
            "on the destination to the right one: %s"
            % (len(hits), ", ".join(require), label,
               ", ".join("%s/%s participants" % (h["id"], h["participants"])
                         for h in hits)))
    # EXACTLY ONE, which is the answer whether or not the id still matches.
    # An id that has moved is the reminted-GUID case the module rule warns
    # about, and finding the group by its people is what heals it.
    return hits[0]


def _to_bundle(name: str, text: str, image_paths: Sequence,
               dry_run: bool) -> Optional[Dict]:
    """A route of "BUNDLE:<bundle>:<part>" is not a chat: the post joins
    today's PDF bundle instead of texting (automations.text_bundles, Carlos
    2026-11-27). None = a real chat name, send as usual."""
    if not str(name or "").startswith("BUNDLE:"):
        return None
    result = {"group": name, "text": text, "dry_run": dry_run, "bundle": True,
              "images": [str(p) for p in (image_paths or [])], "ok": True}
    if dry_run:
        from automations.text_bundles import store
        store.parse_token(name)                 # a typo'd token fails the dry run
        return result
    from automations.text_bundles import store
    result["dropped"] = store.drop(name, text, image_paths or [])
    print("text_post: %s -> bundle %s" % (str(text or "")[:40], name))
    return result


# --- a room that moved to Slack ----------------------------------------------
# Raf 2026-12-10 (#alphalete-sales-knocking-data, "Knocking data from text"):
# "Can we basically end all the text messages that come through here in this
# iMessage chat and just move it to the Slack channel, please?" Megan
# 2026-12-11: "functioning the exact same - just removed from text".
#
# So a send to a chat listed here posts to its Slack channel INSTEAD: same
# words, same pictures, same moment. Cadence and every "nothing changed" skip
# live in the callers, before this, so they carry over untouched. One table
# moves every report that texted the room (owner sales, the ECO scoreboard,
# gap alerts, line up, DD, GPS alerts, times of sales, end of day) on every
# Lucy at once, and a new report that names the room lands in Slack too.
# Nothing is ever texted to a chat listed here. Keys: lower-case, trimmed.
SLACK_INSTEAD = {
    "knocking chat a-players": "C0C8KBT065D",  # #alphalete-sales-knocking-data
}


def slack_instead_for(name: str, dest: Optional[Dict] = None) -> str:
    """The Slack channel id this chat moved to, or "" if it is still texted.
    Checks the name AND a pinned destination's group name."""
    for n in (name, (dest or {}).get("group")):
        ch = SLACK_INSTEAD.get(str(n or "").strip().lower())
        if ch:
            return ch
    return ""


def _slack_safe(text: str) -> str:
    """A text is plain; Slack reads & < > as markup. Escaped, a line arrives
    exactly as it was typed."""
    return ((text or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _to_slack(name: str, text: str, image_paths: Sequence, dry_run: bool,
              dest: Optional[Dict] = None,
              need_image: bool = False) -> Optional[Dict]:
    """Post to the Slack channel a chat moved to (SLACK_INSTEAD). None = the
    chat is still texted, send as usual. Same refusals as a text: never an
    empty post, and never a picture post without its picture."""
    channel = slack_instead_for(name, dest)
    if not channel:
        return None
    images = [Path(p) for p in (image_paths or [])]
    missing = [str(p) for p in images if not p.exists()]
    images = [p for p in images if p.exists()]
    result = {"group": name, "text": text, "dry_run": dry_run,
              "images": [str(p) for p in images], "missing": missing,
              "sent_images": [], "slack_instead": channel,
              "chat_id": "slack:" + channel,
              "resolved_name": "Slack " + channel, "participants": "slack",
              "ok": False}
    if dry_run:
        result["ok"] = True
        return result
    if need_image and not images:
        raise GroupTextError(
            "refusing to post %r (now Slack %s) with no image — the posting IS "
            "the image. missing=%s" % (name, channel, missing))
    if not images and not (text or "").strip():
        raise GroupTextError(
            "refusing to post %r (now Slack %s) with neither an image nor any "
            "text" % (name, channel))
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    body = _slack_safe(text).strip()
    if images:
        kw = {"initial_comment": body} if body else {}
        client.files_upload_v2(
            channel=channel,
            file_uploads=[{"file": str(p), "filename": p.name} for p in images],
            **kw)
        result["sent_images"] = [str(p) for p in images]
    else:
        client.chat_postMessage(channel=channel, text=body)
    result["sent_text"] = bool(body)
    result["ok"] = True
    print("text_post: %r is a Slack room now -> posted to %s" % (name, channel))
    return result


def _record_delivery(group: str, text: str) -> None:
    """Note a LIVE text to a group in the delivery ledger, so a text-only
    report can prove it delivered and close its own corrections ticket
    (2026-10-20: owner_chat_texts_board "ran clean, nothing can confirm" — the
    ledger saw Slack and email but never iMessage). Never breaks a send."""
    try:
        from automations.shared import delivery_ledger
        delivery_ledger.record("imessage", group, detail=(text or "")[:60])
    except Exception:  # noqa: BLE001
        pass


def send_to_group(name: str, text: str, image_paths: Sequence,
                  *, dry_run: bool = True,
                  allow_textonly: bool = False,
                  dest: Optional[Dict] = None,
                  sale_post: bool = False) -> Dict:
    """Send one posting — its Slack text, then its image(s) — to a named group.

    Text first so the images arrive under a labelled header, matching how Slack
    reads (bold title, images beneath).

    `allow_textonly` lifts the no-image refusal below for a caller whose
    message is genuinely text. OFF by default because for this module's own
    posting the image IS the post. gap_alerts is the exception: its "15 min of
    gaps — <office>" list is a text message that happens to travel under a
    board flyer, and when an office's board comes back empty the list is still
    the half somebody acts on (Megan 2026-09-02).
    """
    bundled = _to_bundle(name, text, image_paths, dry_run)
    if bundled is not None:
        return bundled
    slacked = _to_slack(name, text, image_paths, dry_run, dest,
                        need_image=not allow_textonly)
    if slacked is not None:
        return slacked
    images = [Path(p) for p in (image_paths or [])]
    missing = [str(p) for p in images if not p.exists()]
    images = [p for p in images if p.exists()]

    result = {"group": name, "text": text, "dry_run": dry_run,
              "images": [str(p) for p in images], "missing": missing,
              "sent_images": [], "ok": False}

    # Resolve even on a dry run: it's read-only, and it's the half most likely to
    # be wrong (membership churn). A dry run that skipped it would prove nothing.
    info = resolve_dest(dest) if dest else resolve_group(name)
    result["chat_id"] = info["id"]
    result["resolved_name"] = info["name"]
    result["participants"] = info["participants"]

    if dry_run:
        result["ok"] = True
        return result

    if _muted(name, info.get("name", ""), sale_post):
        result["ok"] = True
        result["muted"] = True
        print("text_post: MUTED today (non-sale) -> %r" % name)
        return result

    if not images and not allow_textonly:
        raise GroupTextError(
            "refusing to text %r with no image — the posting IS the image; a "
            "bare title would read as a broken send. missing=%s" % (name, missing))
    if not images and not (text or "").strip():
        # allow_textonly permits a message with no flyer, never a message with
        # nothing in it — an empty send is the blank post, by another route.
        raise GroupTextError(
            "refusing to text %r with neither an image nor any text" % name)

    cid = info["id"].replace("\\", "\\\\").replace('"', '\\"')

    def _to_chat(action: str, timeout: int = 300) -> None:
        _osascript('tell application "Messages"\n'
                   '  set theChat to a reference to chat id "%s"\n'
                   '  %s\n'
                   'end tell' % (cid, action), timeout=timeout)

    # One sender at a time per machine: the Mini Control text lane and a
    # report on the main lane can both text, and Messages drops images when
    # crowded. Held across the text AND its images so one post stays together.
    # One message for Carlos's two chats: the words ride on the first picture.
    if text and text.strip() and images and _one_message_chat(name, info.get("name", "")):
        try:
            first = images[0]
            images[0] = caption_on_image(
                text, first, STAGING_DIR / ("captioned_" + first.name))
            result["captioned"] = True
            text = ""
        except Exception as e:  # noqa: BLE001 -- never lose the send over the band
            print("text_post: caption band failed (%s) -- sending as 2" % type(e).__name__)

    with messages_lock.held("send_to_group %s" % name):
        if text:
            safe = text.replace("\\", "\\\\").replace('"', '\\"')
            _to_chat('send "%s" to theChat' % safe)
            result["sent_text"] = True

        for img in images:
            staged = _stage_for_messages(img)
            ip = str(staged).replace("\\", "\\\\").replace('"', '\\"')
            _to_chat('send (POSIX file "%s") to theChat' % ip)
            # Messages uploads asynchronously; crowding it drops images silently.
            time.sleep(cfg.IMAGE_SEND_DELAY_S)
            result["sent_images"].append(str(img))

    result["ok"] = True
    _record_delivery(name, result.get("text") or text)
    return result


def send_text_to_group(name: str, text: str, *, dry_run: bool = True,
                       dest: Optional[Dict] = None,
                       sale_post: bool = False) -> Dict:
    """Send a TEXT-ONLY message to a named group.

    send_to_group refuses image-less sends because for the disposition posts
    the image IS the content. The new-start reminders (new_start_followup) are
    the opposite — pure text plus a Slack link that iMessage unfurls on its
    own — so this is the text-only twin. Same rules as send_to_group: the
    group is resolved by NAME fresh on every send (never a stored GUID), and
    resolution runs even on a dry run because it's the half most likely to be
    wrong.
    """
    if not (text or "").strip():
        raise GroupTextError("refusing to send an empty text to %r" % name)
    bundled = _to_bundle(name, text, [], dry_run)
    if bundled is not None:
        return bundled
    slacked = _to_slack(name, text, [], dry_run, dest)
    if slacked is not None:
        return slacked

    result = {"group": name, "text": text, "dry_run": dry_run, "ok": False}
    info = resolve_dest(dest) if dest else resolve_group(name)
    result["chat_id"] = info["id"]
    result["resolved_name"] = info["name"]
    result["participants"] = info["participants"]
    if dry_run:
        result["ok"] = True
        return result
    if _muted(name, info.get("name", ""), sale_post):
        result["ok"] = True
        result["muted"] = True
        print("text_post: MUTED today (non-sale) -> %r" % name)
        return result

    cid = info["id"].replace("\\", "\\\\").replace('"', '\\"')
    # AppleScript 2.0 string literals understand \n, so newlines are escaped
    # rather than embedded — a raw newline inside the quoted literal is a
    # compile error.
    safe = (text.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n"))
    with messages_lock.held("send_text_to_group %s" % name):
        _osascript('tell application "Messages"\n'
                   '  set theChat to a reference to chat id "%s"\n'
                   '  send "%s" to theChat\n'
                   'end tell' % (cid, safe))
    result["ok"] = True
    _record_delivery(name, text)
    return result


def spec_has_routes(spec: Dict) -> bool:
    """True if ANY campaign in this spec still has somewhere to text.

    Emptying a pair in config.TEXT_ROUTES stops the send itself (send_specs
    skips it as "no route"), but the caller would still write a manifest and
    queue a `text_dispositions` row every run — work the poller picks up only to
    find nothing to do. Worse, the run log would keep printing "queued
    text_dispositions ...", which reads exactly like texting is still live. So
    the callers check here first and say plainly that texting is off.
    """
    kind = spec.get("kind") or ""
    return any(cfg.TEXT_ROUTES.get((campaign, kind))
               for campaign in (spec.get("by_campaign") or {}))


def send_specs(specs: List[Dict], *, dry_run: bool = True) -> Dict:
    """Route every captured spec to its group and send.

    Routing is keyed on (campaign, post-type) and reads the spec's per-campaign
    image map — NOT positional order. A stitch or stack failure changes how many
    images a campaign produces, and a positional read would then hand Box's
    numbers to the AT&T leaders. Attribution has to survive partial failure.

    One campaign's failure never blocks the others: each is reported on its own.
    """
    sent, errors, skipped = [], [], []
    for spec in specs:
        kind = spec.get("kind") or ""
        by_campaign = spec.get("by_campaign") or {}
        title = spec.get("title") or ""
        for campaign, paths in sorted(by_campaign.items()):
            groups = cfg.TEXT_ROUTES.get((campaign, kind)) or []
            if not groups:
                skipped.append("%s/%s (no route)" % (campaign, kind))
                continue
            # One campaign can land in several groups (each campaign's own
            # leaders plus the shared one). A failure in one must not stop the
            # rest — they're independent audiences.
            for group in groups:
                try:
                    if spec.get("text") and not paths:
                        # TYPED, no picture (BOX-3 gaps list, 2026-09-29).
                        res = send_to_group(group, spec["text"], [],
                                            dry_run=dry_run,
                                            allow_textonly=True)
                    else:
                        res = send_to_group(group, title, paths, dry_run=dry_run)
                    res["campaign"] = campaign
                    res["kind"] = kind
                    sent.append(res)
                except Exception as e:  # noqa: BLE001
                    errors.append("%s -> %s: %s: %s" % (
                        campaign, group, type(e).__name__, str(e)[:200]))
    return {"sent": sent, "errors": errors, "skipped": skipped,
            "dry_run": dry_run, "ok": not errors}


# --- handing the send to the process that already has permission --------------
# macOS grants "control Messages" per executable identity, and the two jobs on
# Lucy 2 are NOT the same one:
#   * mini_control poller  -> launchd runs .venv/bin/python directly
#   * b2b-dispositions     -> launchd runs /bin/bash on a wrapper script
# The poller earned the grant on 2026-08-03 when a human clicked Allow, and a
# subprocess of the poller inherits it — proven 2026-08-04, when the --text
# dry-run resolved both groups through Apple Events with no prompt. The scheduled
# dispositions agent has never been authorized, and nobody sits at Lucy 2 to
# authorize it: a prompt there would block for 5 minutes and then fail.
#
# So the scheduled job never touches Messages. It writes a manifest of what to
# text and drops a `text_dispositions` row on its own machine's control queue;
# the poller — the identity that already holds the grant — does the sending.
MANIFEST_PREFIX = "text_manifest"


def manifest_path(out_dir, kind: str, slot: str):
    """One manifest per (post-type, slot) so a re-run overwrites rather than
    piles up, and the filename alone says what it is."""
    safe_slot = "".join(ch if ch.isalnum() else "-" for ch in (slot or "")).strip("-")
    return Path(out_dir) / ("%s_%s_%s.json" % (MANIFEST_PREFIX, kind, safe_slot.lower()))


def write_manifest(spec: Dict, out_dir, slot: str):
    """Record exactly what should be texted, so the poller sends the same thing
    this run captured — no re-deriving titles or re-globbing for images."""
    import json
    p = manifest_path(out_dir, spec.get("kind") or "", slot)
    payload = {
        "kind": spec.get("kind"),
        "title": spec.get("title"),
        "text": spec.get("text") or "",
        "slot": slot,
        "by_campaign": {c: [str(x) for x in paths]
                        for c, paths in (spec.get("by_campaign") or {}).items()},
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return p


def send_manifest(path, *, dry_run: bool = True) -> Dict:
    """Send a manifest written by the capture run. Called BY THE POLLER.

    Idempotent: a `.sent` marker is dropped next to the manifest, because the
    control queue retries and an hourly cadence means a double-send would be a
    duplicate text to 20 leaders, not a harmless retry.
    """
    import json
    p = Path(path)
    if not p.exists():
        raise GroupTextError("no manifest at %s" % p)
    marker = p.with_suffix(".sent")

    def _spec() -> Dict:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {"kind": data.get("kind"), "title": data.get("title"),
                "text": data.get("text") or "",
                "by_campaign": data.get("by_campaign") or {}}

    if dry_run:
        return send_specs([_spec()], dry_run=True)
    # Marker check, send and marker write under ONE lock: two drainers (the
    # text lane and a main lane covering for it, or an old poller mid-rollout)
    # handed the same manifest must text it once, not twice.
    with messages_lock.held("send_manifest %s" % p.name):
        if marker.exists():
            return {"skipped": "already sent at %s" % marker.read_text().strip()[:40],
                    "ok": True, "sent": [], "errors": [], "skipped_routes": []}
        res = send_specs([_spec()], dry_run=False)
        if res.get("ok"):
            import datetime as _dt
            marker.write_text(_dt.datetime.now().isoformat(timespec="seconds"))
    return res


def describe(res: Dict) -> str:
    """Human-readable dry-run report: what would go where, with the LIVE id."""
    lines = []
    for s in res.get("sent", []):
        lines.append("  %s %s" % ("WOULD TEXT" if s.get("dry_run") else "TEXTED",
                                  s.get("group")))
        lines.append("    chat id     : %s (%s participants, name=%r)" % (
            s.get("chat_id"), s.get("participants"), s.get("resolved_name")))
        lines.append("    text        : %s" % (s.get("text") or "(none)"))
        for p in s.get("images", []):
            lines.append("    image       : %s" % p)
        for p in s.get("missing", []):
            lines.append("    MISSING FILE: %s" % p)
    for sk in res.get("skipped", []):
        lines.append("  skipped %s" % sk)
    for e in res.get("errors", []):
        lines.append("  ERROR %s" % e)
    return "\n".join(lines) if lines else "  (nothing to text)"
