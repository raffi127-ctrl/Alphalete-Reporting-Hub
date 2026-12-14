"""Headshot bot — watch the Monday headshot threads, return finished headshots.

Raf's ask (2026-08-23, #l10-alphalete "Headshot Orientation posting"), shaped
by Megan 2026-08-23: weekly_thread.py starts a thread each Monday in
#rafs-office-recruiting-11280 asking people to reply with the
headshot photo AND the person's name. This side runs on a tick and:

  1. Finds this week's and last week's Monday threads (by their marker line —
     last week's still catches stragglers).
  2. For each unhandled reply that carries an image: the reply text is the
     person's name ("First Last" — capitalization is fixed automatically).
     Photo but no name -> ask once in the thread and retry next tick.
  3. Cut the background, put the person on pure white, crop to
     head-and-shoulders. No text on the photo — the name is the FILENAME.
  4. Post the finished image back in the thread and ✅ the reply.
     A copy is archived in output/headshots/ for the Roadmap upload —
     automating the Roadmap portal itself is Phase 2.
  5. Record the reply ts in a state file so nothing processes twice.
     (No go-live baseline needed: the threads only exist because WE post
     them, so every reply in them is real work.)

Safe by default: --dry-run (the default until Megan flips it live) processes
the photos and writes previews locally but posts NOTHING to Slack.

    # preview: process replies in the current threads, post nothing
    python -m automations.headshots.run --dry-run

    # one local file end-to-end, no Slack at all:
    python -m automations.headshots.run --file photo.jpg --name "First Last"

    # live (after Megan's go):
    python -m automations.headshots.run

Cross-platform: Slack API + Pillow + rembg; no Mac-only paths.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from automations.headshots import config
from automations.headshots import form as hs_form
from automations.shared.name_case import titlecase_name

_STATE = Path.home() / ".config" / "headshots" / "state.json"
_LOCK = Path.home() / ".config" / "headshots" / "headshots.lock"
_STALE_LOCK_SECONDS = 20 * 60


class HeadshotError(RuntimeError):
    pass


# ---- singleton lock / state (same idiom as sara_down) ------------------------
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
            # A healthy run takes a few minutes. One holding the lock longer
            # is hung (2026-11-11: a stuck model download held it for an hour
            # and every 5-min tick quietly skipped) -- end it and carry on.
            try:
                age = time.time() - _LOCK.stat().st_mtime
            except OSError:
                age = 0
            if age < _STALE_LOCK_SECONDS and not os.environ.get("HEADSHOTS_TAKE_LOCK"):
                return False
            print(f"  headshots lock held {int(age // 60)} min by pid {old} "
                  "-- ending the stuck run")
            try:
                os.kill(old, signal.SIGKILL)
            except OSError:
                pass
    _LOCK.write_text(str(os.getpid()))
    return True


def release_lock() -> None:
    try:
        if _LOCK.exists() and _LOCK.read_text().strip() == str(os.getpid()):
            _LOCK.unlink()
    except OSError:
        pass


def _load_state() -> dict:
    try:
        return json.loads(_STATE.read_text())
    except Exception:
        return {}


def _save_state(s: dict) -> None:
    _STATE.parent.mkdir(parents=True, exist_ok=True)
    _STATE.write_text(json.dumps(s, indent=2))


# ---- Slack plumbing (shared Lucy tokens; downloads verified like sara_down) --
def _client():
    from automations.shared import slack_metrics_post as smp
    return smp._client()


# iPhone camera files Slack labels application/octet-stream, not image/*.
# Zakire Williams' photo (2026-12-07) was an Apple ProRAW "IMG_2337.raw"
# (63 MB, really a DNG) and the tick skipped it as "no image" -- silently,
# because the caption WAS a name. process.decode already reads these: Pillow
# opens the full-size picture a ProRAW file carries.
_CAMERA_EXTS = ("dng", "raw", "heic", "heif")


def _image_files(msg: dict) -> list[dict]:
    def is_photo(f: dict) -> bool:
        if str(f.get("mimetype", "")).startswith("image/"):
            return True
        ext = str(f.get("name") or "").rsplit(".", 1)[-1].lower()
        return (str(f.get("filetype") or "").lower() in _CAMERA_EXTS
                or ext in _CAMERA_EXTS)
    return [f for f in (msg.get("files") or []) if is_photo(f)]


def _download_image(f: dict) -> bytes:
    """Download one Slack file, verified to be real image bytes (a token
    missing files:read gets an HTML sign-in page with HTTP 200 — the exact
    trap sara_down documents). Reuses its sniffer + token fallback."""
    from automations.sara_down.run import SaraDownError, _download_image as dl
    try:
        data, _subtype = dl(f)
    except SaraDownError as e:
        raise HeadshotError(str(e)) from e
    return data


# ---- the name comes from the caption ----------------------------------------
_MENTION = re.compile(r"<[@#!][^>]*>|<https?://[^>]*>|:[a-z0-9_+-]+:")

# Words that mean the caption is chatter, not a name. Keeps "headshot for
# roadmap pls" from becoming somebody called Headshot For Roadmap Pls.
_NOT_NAMES = {
    "headshot", "headshots", "photo", "photos", "pic", "picture", "picture.",
    "new", "hire", "hires", "start", "starts", "for", "the", "a", "an",
    "please", "pls", "plz", "here", "is", "this", "team", "roadmap", "and",
    "today", "orientation", "submission", "upload", "needs", "need", "asap",
}


def name_from_caption(text: str) -> str | None:
    """Pull "First Last" out of the post's caption, or None if it isn't one.

    Strips mentions/links/emoji, then accepts 2-4 capitalizable words that
    look like a name (letters, hyphens, apostrophes, a roman suffix). The
    admins' habit is to post the photo with just the name as the caption.
    """
    cleaned = _MENTION.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    # iPhones type a CURLY apostrophe: Alisson's "Ron’Nae Lavender"
    # (2026-11-30) got "who is it?" because ’ isn't '. Straighten them.
    cleaned = re.sub(r"[‘’ʼ`´]", "'", cleaned)
    # A hyphenated surname typed with spaces around the hyphen — JD posted
    # "Damarrion Hawkins - Brown" (2026-09-28) and the bare "-" made this a
    # 4-word caption with a non-name word in it, so the bot asked "who is
    # it?" about a caption that named him. The OBCL spells these the same
    # way ("Manuel Quiroz - Lebron"), so the spacing is house style, not a
    # typo. Joining is safe: _name_key flattens both spellings anyway.
    cleaned = re.sub(r"(?<=[A-Za-z])\s*[-\u2010-\u2015]\s*(?=[A-Za-z])",
                     "-", cleaned)
    words = cleaned.split()
    # A MIDDLE INITIAL is not the word "a": "Erik A Pena Garcia" (2026-12-07)
    # got "who is it?" because "A" hit the chatter list. A lone capital
    # letter between two other words is dropped -- OwnerVille and the OBCL
    # carry the name without it ("Erik Pena Garcia"). Lower-case "a" stays
    # chatter, so "headshot for a John" is still a question.
    if len(words) >= 3:
        words = [words[0]] + [w for w in words[1:-1]
                              if not re.fullmatch(r"[A-Z]\.?", w)] + [words[-1]]
        cleaned = " ".join(words)
    if not 2 <= len(words) <= 4:
        return None
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", w) for w in words):
        return None
    # Chatter check runs on each HYPHEN PART, so joining can't sneak a
    # non-name through ("headshot - John Smith" stays a question).
    parts = [q for w in words for q in w.split("-")]
    if any(q.lower().strip(".") in _NOT_NAMES for q in parts):
        return None
    return titlecase_name(cleaned)


# ---- outputs -----------------------------------------------------------------
def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _archive_dir() -> Path:
    d = _repo_root() / config.OUTPUT_DIR / datetime.now().strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 '-]", "", name).strip() or "headshot"


def process_one(data: bytes, name: str) -> Path:
    """Run the pipeline and archive the finished headshot, named for the
    person so the admins (and Phase 2) know whose it is."""
    from automations.headshots import process as P
    print(f"  making headshot: {name}", flush=True)
    out = P.process(data)
    path = _archive_dir() / f"{_safe_stem(name)} - Headshot.png"
    out.save(path)
    return path


# Our own posts, recognised WITHOUT trusting a single API call. The 5-min
# tick spent 2026-08-25 asking itself "who is this?" about every headshot it
# had already made: the only guard was `user == auth_test().user_id`, and
# auth_test() sits in a bare try/except — one failed call set `me` to None
# and the guard quietly became a no-op. A finished headshot is an image
# reply like any other, so the loop fed on its own output. Now ANY of these
# marks a message as ours, and no single failure can open the loop again.
_MAX_ASKS_PER_RUN = 3
_OURS_MARKERS = ("— headshot ready", "-- headshot ready", "headshot ready")


def _is_our_post(m: dict, me: str | None) -> bool:
    if m.get("bot_id"):                       # posted by an app (us)
        return True
    if m.get("subtype") == "bot_message":
        return True
    if me and m.get("user") == me:
        return True
    text = (m.get("text") or "").lower()
    if any(k in text for k in _OURS_MARKERS):
        return True
    # Our own output files are always "<Name> - Headshot.png".
    for f in (m.get("files") or []):
        if str(f.get("name", "")).lower().endswith(" - headshot.png"):
            return True
    return False


# ---- OwnerVille upload (Phase 2) ---------------------------------------------
def _ov_upload_note(name: str, photo, act: dict, *,
                    replace: bool = False) -> str:
    """Upload to the rep's OV profile; return the line to append to the
    thread reply. Never raises — an OV problem must not stop the photo post.

    `replace` is only ever set by redo(): a photo already on file is
    overwritten instead of left alone."""
    from automations.headshots import config as _cfg
    if not _cfg.OV_UPLOAD_ENABLED:
        return ""
    try:
        import time as _t

        from automations.headshots.ov_upload import upload
        # Back-to-back uploads in one tick share the persistent browser
        # profile, and Chromium's ProcessSingleton lock does not always clear
        # between them ("profile is already in use"). That threw on Luis
        # Valenzuela and Miley Aragon on 2026-08-31 and told the thread the
        # upload had failed when a plain retry worked — so settle, then retry
        # ONCE before believing it.
        _t.sleep(3)
        try:
            res = upload(name, photo, dry_run=False, headless=True,
                         verbose=True, replace=replace)
        except Exception as first:  # noqa: BLE001
            print(f"  OV attempt 1 failed for {name} ({type(first).__name__}:"
                  f" {str(first)[:100]}) — settling 20s and retrying once")
            _t.sleep(20)
            res = upload(name, photo, dry_run=False, headless=True,
                         verbose=True, replace=replace)
            print(f"  OV retry succeeded for {name}")
        act["ov"] = res
        # ONE short line: uploaded or not (Megan 2026-11-30: "too much being
        # posted - just needs to say uploaded or not"). The why — campaigns
        # walked, OBCL tick — goes to the run log, not the thread.
        # A forgiven typo stays VISIBLE — say whose profile it landed on.
        as_who = (f" (matched to *{res['matched_as']}*)"
                  if res.get("matched_as") else "")
        if res["status"] == "uploaded":
            _tick_obcl(name, act)
            ok = "" if res.get("verified") else " (double-check it)"
            what = "photo replaced" if res.get("replaced") else "uploaded"
            return f"\nOwnerVille: {what} ✅{ok}{as_who}"
        if res["status"] == "wrong_photo":
            # Never tick the OBCL on it (2026-12-02, Jeny Madrid Pineda).
            return ("\n:warning: OwnerVille: the photo now on their profile is "
                    "NOT this headshot -- please check it and fix it by hand")
        if res["status"] in ("owner_submitted", "owner_submit_unknown"):
            return ("\n⚠ OwnerVille: not replaced (Owner Submitted) — swap "
                    "it by hand if needed")
        if res["status"] == "already_uploaded":
            _tick_obcl(name, act)
            return f"\nOwnerVille: already uploaded ✅{as_who}"
        if res["status"] == "ambiguous":
            # Two profiles carry the name: never pick one (ov_upload.find_rep).
            print(f"  OV: {name} is more than one profile on "
                  f"{res.get('campaign')} ({', '.join(res.get('ids') or [])})"
                  f" — not uploaded; by hand, or ov_upload --employee-id")
            return NOT_UPLOADED
        print(f"  OV: couldn't find {name} {_looked_on(res)}")
        return NOT_UPLOADED
    except Exception as e:  # noqa: BLE001
        act["ov"] = {"status": "error", "error": str(e)[:200]}
        print(f"  ⚠ OV upload failed for {name}: {type(e).__name__}: "
              f"{str(e)[:150]}")
        return NOT_UPLOADED


NOT_UPLOADED = "\n⚠ OwnerVille: not uploaded — please upload by hand"


def _tick_obcl(name: str, act: dict) -> None:
    """Tick the OBCL box; its outcome goes to the run log only (2026-11-30 —
    the thread says uploaded or not, nothing else)."""
    note = _sheet_note(name, act).strip()
    if note:
        print(f"  OBCL: {note}")


def _looked_on(res: dict) -> str:
    """Name the campaigns the lookup actually walked.

    It used to say "tried every campaign" while the walk was pinned to
    RES-AT&T alone (Megan 2026-11-16) -- so James Turnage read as absent from
    OwnerVille when he had only not been looked for anywhere else
    (2026-11-17). A line that names what was searched can't lie about it."""
    tried = [str(t) for t in (res.get("tried") or []) if str(t).strip()]
    if not tried:
        return "(+ Show All)"
    shown = ", ".join(tried[:4])
    if len(tried) > 4:
        shown += f" +{len(tried) - 4} more"
    return f"(looked on {shown}, + Show All)"


def _sheet_note(name: str, act: dict) -> str:
    """Tick the rep's "Headshot Photo" box on the week's D2D OBCL tab and
    return the line for the thread reply. Never raises — the photo and the
    OV upload already happened; a sheet problem must not hide that.

    Only NEW STARTS have a row (the tab's Name/Last Name columns). Office
    staff submitting their own headshot have no row to tick, which is not an
    error — it is just reported quietly."""
    from automations.headshots import config as _cfg
    if not getattr(_cfg, "SHEET_LOG_ENABLED", True):
        return ""
    try:
        from automations.headshots.sheet_log import log_upload
        res = log_upload(name, verbose=True)
        act["sheet"] = res
        if res["status"] in ("marked", "already_marked"):
            # WHICH tab it landed on is part of the answer. On 2026-09-14 a
            # gap row hid 21 people on the week's tab, the mark went to the
            # rolling stack instead, and this line still said "✅ ticked" —
            # true, and useless. Say so when it isn't the week's tab.
            from automations.headshots.sheet_log import tab_date
            where = ("" if tab_date(res.get("tab", "")) else
                     f" (on the rolling *{res.get('tab', '')}* tab, not this "
                     "week's)")
            if res["status"] == "already_marked":
                return f"\nOBCL Sheet: already ticked{where}"
            as_who = (f" (as *{res['matched_as']}*)"
                      if res.get("matched_as", "").lower() != name.lower()
                      else "")
            return f"\nOBCL Sheet: Headshot Photo ✅ ticked{as_who}{where}"
        # Not on the tab (or too close to two names to be sure). One plain
        # line, Megan's wording (2026-08-24) — the admin just needs to know
        # to log this one by hand; the reason is in the run log.
        return "\nNot found on OBCL Sheet"
    except Exception as e:  # noqa: BLE001
        act["sheet"] = {"status": "error", "error": str(e)[:200]}
        print(f"  ⚠ sheet log failed for {name}: {type(e).__name__}: "
              f"{str(e)[:150]}")
        return "\n⚠ OBCL sheet: couldn't tick the Headshot Photo box"


# ---- the polled processor ----------------------------------------------------
def _week_anchors(cl, channel: str) -> list[dict]:
    """This week's and last week's Monday threads (last week's catches
    stragglers who reply over the weekend)."""
    import datetime as dt

    from automations.headshots import weekly_thread as wt
    anchors = []
    this_mon = wt.week_monday()
    for monday in (this_mon, this_mon - dt.timedelta(days=7)):
        a = wt.find_week_anchor(cl, channel, monday=monday)
        if a and all(a["ts"] != b["ts"] for b in anchors):
            anchors.append(a)
    return anchors


def _name_key_of(s: str) -> str:
    from automations.headshots.ov_upload import _name_key
    return _name_key(s or "")


# Our own finished-headshot post: "*First Last* — headshot ready/redone".
_ANSWERED = re.compile(r"\*([^*]+)\*\s*—\s*headshot (?:ready|redone)")


def _names_answered(replies: list, me: str | None) -> set:
    """Who this thread ALREADY shows a finished headshot for.

    When the 📸 form came off (Megan 2026-11-17) the plain replies that the
    form-only tick had brushed aside were readable again -- and most of them
    had since been sent through the form and answered, so a plain re-read
    would have posted a second headshot for a dozen people. A name this
    thread has already been answered for is skipped unless the reply says
    "redo", which is the one way to ask for a new one on purpose."""
    out = set()
    for m in replies:
        if not _is_our_post(m, me):
            continue
        for nm in _ANSWERED.findall(m.get("text") or ""):
            out |= _answer_keys(nm)
    out.discard("")
    return out


def _answer_keys(name: str) -> set:
    """Both spellings of one name: the whole thing, and first+last only.

    The same person comes in twice with a middle name one time and not the
    other -- "Toni Mckinzee Gabaldon" and "Toni Gabaldon" in the 11/16
    thread were the same headshot -- so first+last is matched too."""
    keys = {_name_key_of(name)}
    words = (name or "").split()
    if len(words) > 2:
        keys.add(_name_key_of(words[0] + " " + words[-1]))
    return {k for k in keys if k}


def redo(name: str, *, dry_run: bool = True,
         channel: str | None = None, office: str = "raf") -> dict:
    """Re-make ONE person's headshot from their ORIGINAL submitted photo.

    Megan 2026-09-28, after the bun bug cut Jordan Jones off at the eyes:
    "redo jordan's". Her reply is marked done and will never reprocess, and
    the archived PNG is the bad one — so this goes back to the photo she
    actually posted, runs it through the fixed pipeline, REPLACES the photo
    on her OwnerVille profile and posts the new headshot in the thread.

    Replacing is the point, so this is a named-person command only and is
    never part of the tick.

    `office` (2026-10-26) picks the row in config.OFFICES. For a LucyEco
    office the new headshot goes to the office's OWN computer as a REPLACE
    job -- the only job that may upload over a photo already on file -- and
    its answer comes back into the thread like any other.
    """
    off = config.OFFICES.get((office or "raf").strip().lower())
    if off is None:
        return {"status": "unknown_office", "name": name,
                "reason": f"no office {office!r} in headshots config.OFFICES"}
    channel = channel or off.channel
    cl = _client()
    me = None
    try:
        me = cl.auth_test().get("user_id")
    except Exception:
        pass

    want = _name_key_of(name)
    found = None                          # newest submission wins
    for anchor in _week_anchors(cl, channel):
        for m in cl.conversations_replies(
                channel=channel, ts=anchor["ts"],
                limit=200).get("messages", []):
            fm = hs_form.parse(m)
            if m.get("ts") == anchor["ts"] or (not fm and _is_our_post(m, me)):
                continue
            imgs = _image_files(m)
            if not imgs:
                continue
            # A form post's name, or (threads from before the form) a caption.
            got = fm[0] if fm else name_from_caption(m.get("text", ""))
            if got and _name_key_of(got) == want:
                if found is None or m["ts"] > found[0]["ts"]:
                    found = (m, imgs[0], anchor, got)
    if found is None:
        return {"status": "no_submission", "name": name,
                "reason": "no photo reply in this week's or last week's "
                          "thread"}

    m, img, anchor, got = found
    out_p = process_one(_download_image(img), got)
    if dry_run:
        return {"status": "would_redo", "name": got, "ts": m["ts"],
                "file": str(out_p)}

    act: dict = {}
    if off.uploader == "lucy" or _redo_on_lucy(off):
        ov = _ov_upload_note(got, out_p, act, replace=True)
    elif not off.eco_key or not config.ECO_REDO_READY:
        from automations.headshots import eco
        act["eco"] = {"status": "manual"}
        ov = eco.manual_line(replace=True)
    else:
        from automations.headshots import eco
        try:
            job = eco.enqueue(off.eco_key, got, out_p, mode=off.mode,
                              channel=channel, thread_ts=anchor["ts"],
                              replace=True, campaign=_eco_campaign(off, got))
            act["eco"] = {"status": "queued", "job": job, "replace": True}
            ov = eco.queued_line(off.mode, replace=True)
        except Exception as e:  # noqa: BLE001 -- the new photo still posts
            act["eco"] = {"status": "error", "error": str(e)[:200]}
            ov = ("\n⚠ OwnerVille: couldn't hand this to your office "
                  "computer — please replace the photo by hand")
    with open(out_p, "rb") as fh:
        cl.files_upload_v2(
            channel=channel, thread_ts=anchor["ts"], file=fh,
            filename=out_p.name,
            initial_comment=_answer_to(
                cl, channel, m, hs_form.submitter(m),
                f"*{got}* — headshot redone ⤵{ov}"
                + by_hand_tags(ov, hs_form.submitter(m), off.admin_slack_id,
                               already=(hs_form.submitter(m),))))
    return {"status": "redone", "name": got, "ts": m["ts"],
            "file": str(out_p), **act}


def scan(*, dry_run: bool = True, channel: str | None = None) -> list[dict]:
    """One tick over every LIVE office's threads (config.OFFICES).

    `channel` (the old --channel flag) watches just that channel the way Raf's
    is watched -- Lucy 3 uploads, OBCL sheet ticked."""
    if channel:
        offices = [config.Office(key="raf", owner="Rafael Hidalgo",
                                 channel=channel, uploader="lucy",
                                 mode="live", sheet_log=True)]
    else:
        offices = config.live_offices()
    if not offices:
        raise HeadshotError(
            "No channel to watch. Set config.OFFICES (or pass --channel / "
            "HEADSHOTS_CHANNEL_ID).")

    cl = _client()
    me = None            # Lucy's own user id — never process our own replies
    try:
        me = cl.auth_test().get("user_id")
    except Exception:
        pass

    state = _load_state()
    actions: list[dict] = []
    run = {"asked": 0}
    # ANSWERS FIRST, THEN NEW PHOTOS (Megan 2026-12-14: "headshot uploads
    # are taking a long time"). The office computer's "uploaded" used to be
    # put on the photo post only at the END of a tick -- after every new
    # photo in it was cut out and handed over. Bas's five were on their
    # OwnerVille profiles by 3:47 and still said "uploading…" until 4:02,
    # behind MJ's batch. Posting what has come back before starting on new
    # photos puts ✅ up within one tick of the upload; the second pass after
    # the scan catches anything that came back meanwhile.
    _post_eco_answers(cl, offices, state, dry_run=dry_run)
    for off in offices:
        try:
            _scan_office(cl, me, off, state, actions, run, dry_run=dry_run)
        except Exception as e:  # noqa: BLE001 -- one office never stops the rest
            print(f"  ⚠ {off.key}: {type(e).__name__}: {str(e)[:150]}")
            actions.append({"ts": "", "action": "office_failed",
                            "office": off.key, "error": str(e)[:200]})
    _post_eco_answers(cl, offices, state, dry_run=dry_run)
    return actions


def _post_eco_answers(cl, offices, state: dict, *, dry_run: bool) -> None:
    """LucyEco offices: their computers' answers go back into their threads.
    Never raises -- a relay hiccup must not stop the photos."""
    if not any(o.uploader == "eco" and o.eco_key for o in offices):
        return
    try:
        _post_eco_answers_now(cl, offices, state, dry_run=dry_run)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ office computer answers not posted this pass: "
              f"{type(e).__name__}: {str(e)[:150]}")


def _post_eco_answers_now(cl, offices, state: dict, *, dry_run: bool) -> None:
    from automations.headshots import eco
    admins = {o.eco_key: o.admin_slack_id for o in offices if o.eco_key}
    by_job = {v.get("job"): v.get("by", "") for v in state.values()
              if isinstance(v, dict) and v.get("job")}

    logs = {o.eco_key: o for o in offices if o.eco_key and o.sheet_log}

    def tags(r):
        return by_hand_tags(eco.result_line(r), by_job.get(r.get("job_id"), ""),
                            admins.get(str(r.get("office", "")).lower(), ""))

    def obcl(r):
        # Raf's OBCL box: ticked here once his computer says it's on the
        # profile (it used to tick right after Lucy 3's own upload).
        res = r.get("result") or {}
        if (str(r.get("office", "")).lower() in logs
                and res.get("mode") != "dry"
                and res.get("status") in ("uploaded", "already_uploaded")):
            _tick_obcl(str(r.get("name") or ""), {})

    eco.post_results(cl, dry_run=dry_run, tags=tags,
                     edit=lambda r, line: _edit_photo_post(cl, r, line),
                     on_result=obcl)


def _edit_photo_post(cl, r: dict, line: str) -> bool:
    """Put the office computer's answer ON the photo post, in place of its
    "OwnerVille: uploading…" line, instead of a second message per person
    (Megan 2026-11-30: "too much being posted"). False = couldn't (post not
    found, edit refused): the caller replies in the thread instead."""
    from automations.headshots import fix_note
    try:
        m = fix_note.find_post(cl, r["channel"], r["thread_ts"],
                               str(r.get("name") or ""))
        if not m:
            return False
        out, swapped = [], False
        for ln in (m.get("text") or "").splitlines():
            if not swapped and "ownerville" in ln.lower():
                out.append(line)
                swapped = True
            elif not ln.lower().startswith("↳ their photo:"):
                out.append(ln)
        if not swapped:
            out.append(line)
        cl.chat_update(channel=r["channel"], ts=m["ts"], text="\n".join(out))
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  could not edit the photo post for {r.get('name')}: "
              f"{type(e).__name__}")
        return False


def by_hand_tags(note: str, submitter: str, admin: str,
                 already: tuple = ()) -> str:
    """When a headshot has to be done by hand, tag who submitted it and the
    office's headshot admin (Megan 2026-11-10: "David needs done manually"
    sat there unseen). Returns "" when nothing needs a person.

    `already` = people the post already @-names (since 2026-11-17 it opens
    with the submitter), so nobody is tagged twice in one message."""
    low = (note or "").lower()
    if not any(k in low for k in ("by hand", "manually", "didn't go through")):
        return ""
    who = [u for u in dict.fromkeys([submitter, admin]) if u]
    tags = [u for u in who if u not in already]
    if not tags:
        return ""
    # Same line as the "please upload by hand" it answers (2026-11-30: one
    # line per post, not a second sentence repeating the first).
    return ", " + " ".join(f"<@{u}>" for u in tags)


def _state_key(off, ts: str) -> str:
    # Raf's keys stay bare ts -- the state file already holds months of them.
    return ts if off.key == "raf" else f"{off.key}:{ts}"


def _scan_office(cl, me, off, state: dict, actions: list, run: dict, *,
                 dry_run: bool) -> None:
    channel = off.channel
    anchors = _week_anchors(cl, channel)
    if not anchors:
        print(f"No Monday headshot thread up yet in {off.key}'s channel "
              "(weekly_thread posts it).")
        return

    for anchor in anchors:
        replies = cl.conversations_replies(
            channel=channel, ts=anchor["ts"], limit=200).get("messages", [])
        answered = _names_answered(replies, me)
        for m in sorted(replies, key=lambda x: x.get("ts", "")):
            if m.get("ts") == anchor["ts"]:
                continue
            # BACK TO A PLAIN REPLY (Megan 2026-11-17): photo + the person's
            # First Last name in the same reply, the way it worked before the
            # 📸 button. A form post from a thread that still has the button
            # is read too -- it is Jiraiya's, so it looks like "ours", which is
            # why it is read BEFORE that check.
            fm = hs_form.parse(m)
            if not fm and _is_our_post(m, me):
                continue
            imgs = _image_files(m)
            if not imgs and fm:
                continue
            if not imgs:
                # A text reply can be a "redo First Last" ask (Megan
                # 2026-10-29: leaders ask in the thread, nobody gets tagged).
                _maybe_redo_reply(cl, off, m, anchor, state, actions, run,
                                  dry_run=dry_run)
                continue
            ts = m["ts"]
            sk = _state_key(off, ts)
            st = state.get(sk, {})
            if st.get("done"):
                continue

            if fm:
                # A form post (threads that still carry the button): the name
                # is exactly what they typed, and the Redo box decides whether
                # the profile photo is replaced.
                name, is_redo = fm
            else:
                # "redo First Last" + a NEW photo = replace that person's
                # headshot (Megan 2026-10-29). Strip the word first, or "Redo"
                # reads as part of the name.
                text = m.get("text", "") or ""
                rm = _REDO_RE.match(text)
                is_redo = bool(rm)
                name = name_from_caption(rm.group(1) if rm else text)
            if not name:
                # Hard cap: however wrong we are about WHAT needs a name, a
                # single run can never storm the thread again (2026-08-25).
                if run["asked"] >= _MAX_ASKS_PER_RUN:
                    print(f"  ask cap reached ({_MAX_ASKS_PER_RUN}) — "
                          f"skipping the rest this run")
                    continue
                # Ask once; the reply retries every tick, so an edited reply
                # gets picked up without re-asking.
                if not st.get("asked"):
                    run["asked"] += 1
                    actions.append({"ts": ts, "action": "ask_name"})
                    if not dry_run:
                        try:
                            who = m.get("user", "")
                            cl.chat_postMessage(
                                channel=channel, thread_ts=anchor["ts"],
                                text=(f"<@{who}> got the photo — who is it? "
                                      "Edit your reply to include the "
                                      "person's *First Last* name and I'll "
                                      "make the headshot."))
                            state.setdefault(sk, {})["asked"] = True
                            _save_state(state)
                        except Exception:
                            pass
                continue
            if not is_redo and _answer_keys(name) & answered:
                # Already answered in this thread (see _names_answered).
                print(f"  already answered in this thread: {name} (ts={ts})")
                actions.append({"ts": ts, "action": "already_answered",
                                "name": name, "office": off.key})
                continue

            try:
                data = _download_image(imgs[0])
            except HeadshotError as e:
                print(f"  ⚠ SKIPPED ts={ts} — {e}")
                actions.append({"ts": ts, "action": "download_failed",
                                "error": str(e)})
                continue

            try:
                out_p = process_one(data, name)
            except Exception as e:  # noqa: BLE001
                # One photo the cutout can't read (a corrupt file, or a
                # format this machine has no plugin for) must not stop the
                # rest of the thread -- with plain replies back (Megan
                # 2026-11-17) anything can land here. Say so once.
                print(f"  ⚠ could not make {name}'s headshot: "
                      f"{type(e).__name__}: {str(e)[:150]}")
                actions.append({"ts": ts, "action": "photo_failed",
                                "name": name, "office": off.key,
                                "error": str(e)[:200]})
                if not dry_run and not st.get("asked"):
                    try:
                        cl.chat_postMessage(
                            channel=channel, thread_ts=anchor["ts"],
                            text=(f"<@{m.get('user', '')}> I couldn't open "
                                  f"that photo of *{name}* — reply with it "
                                  "again as a JPG or PNG and I'll make the "
                                  "headshot."))
                        state.setdefault(sk, {})["asked"] = True
                        _save_state(state)
                    except Exception:  # noqa: BLE001
                        pass
                continue
            act = {"ts": ts, "action": "processed", "name": name,
                   "file": str(out_p), "office": off.key}

            if dry_run:
                act["dry_run"] = True
                actions.append(act)
                continue

            # Phase 2: push the clean headshot onto the rep's OwnerVille
            # profile. Best-effort — the thread post below goes out either
            # way, carrying the OV outcome so a miss gets handled by hand.
            if off.uploader == "lucy" or (is_redo and _redo_on_lucy(off)):
                ov_note = _ov_upload_note(name, out_p, act, replace=is_redo)
            else:
                ov_note = _eco_handoff_note(off, name, out_p, anchor["ts"],
                                            state, sk, act, replace=is_redo)
            what = "headshot redone" if is_redo else "headshot ready"
            by = hs_form.submitter(m)
            state.setdefault(sk, {})["by"] = by
            ov_note += by_hand_tags(ov_note, by, off.admin_slack_id,
                                    already=(by,))

            # Post the finished image into the week's thread + ✅ the reply.
            with open(out_p, "rb") as fh:
                cl.files_upload_v2(
                    channel=channel, thread_ts=anchor["ts"], file=fh,
                    filename=out_p.name,
                    initial_comment=_answer_to(
                        cl, channel, m, by,
                        f"*{name}* — {what} ⤵{ov_note}"))
            state.setdefault(sk, {})["done"] = True
            state[sk]["name"] = name
            _save_state(state)
            try:
                cl.reactions_add(channel=channel, timestamp=ts,
                                 name="white_check_mark")
            except Exception:
                pass
            try:
                from automations.day_orchestrator.hub_publish import publish_done
                publish_done("headshots", "Headshot Bot", "success")
            except Exception:
                pass
            act["posted"] = True
            actions.append(act)


def _answer_to(cl, channel: str, m: dict, by: str, body: str) -> str:
    """Make the finished headshot read as an answer to the photo it came from:
    the post opens with whoever sent the photo (their message also gets the
    ✅ we already add).

    NO link to their photo (Megan 2026-11-30: "too much being posted — no
    link"). The 11/17 "↳ their photo: <permalink>" line is gone; don't bring
    it back."""
    head = f"<@{by}> " if by else ""
    return head + body


# "redo First Last" (also "Redo: First Last", "redo - First Last").
_REDO_RE = re.compile(r"^\s*redo\b[\s:,\-]*(.+)$", re.I | re.S)
_MAX_REDOS_PER_RUN = 3


def _maybe_redo_reply(cl, off, m: dict, anchor: dict, state: dict,
                      actions: list, run: dict, *, dry_run: bool) -> None:
    """A "redo First Last" reply with NO photo. Re-making the headshot from
    the same photo gives the same crop, so a redo needs a NEW photo: say so,
    once per reply (Megan 2026-10-29). The photo + "redo First Last" reply is
    handled in the main loop and REPLACES the profile photo. (`run.py --redo`
    stays for re-running an original photo after a code fix.)"""
    mt = _REDO_RE.match(m.get("text") or "")
    if not mt:
        return
    ts = m["ts"]
    sk = _state_key(off, ts)
    if state.get(sk, {}).get("done"):
        return
    if run.get("redos", 0) >= _MAX_REDOS_PER_RUN:
        return
    run["redos"] = run.get("redos", 0) + 1
    name = name_from_caption(mt.group(1)) or "them"
    actions.append({"ts": ts, "action": "redo_needs_photo", "name": name})
    if dry_run:
        return
    try:
        cl.chat_postMessage(
            channel=off.channel, thread_ts=anchor["ts"],
            text=(f"<@{m.get('user', '')}> to redo *{name}*, reply with a NEW "
                  f"photo and write *redo {name}* in the same reply."))
    except Exception:  # noqa: BLE001 -- asked again next tick
        return
    state.setdefault(sk, {})["done"] = True
    _save_state(state)


def _redo_on_lucy(off) -> bool:
    """Raf's redos stay on Lucy 3 (which still holds his OwnerVille login)
    until office computers can redo (config.ECO_REDO_READY)."""
    return bool(off.lucy_redo) and not config.ECO_REDO_READY


def _eco_campaign(off, name: str) -> str:
    """The campaign the office computer must upload under, off the OBCL --
    the same read Lucy 3's own uploads make (ov_upload._obcl_campaign). Only
    for an office whose reps are on Alphalete's OBCL (sheet_log); "" = not
    known, and the computer looks the old way."""
    if not getattr(off, "sheet_log", False):
        return ""
    try:
        from automations.headshots.ov_upload import _obcl_campaign
        got = _obcl_campaign(name)
    except Exception:  # noqa: BLE001 -- never blocks the hand-over
        return ""
    return got[0] if got else ""


# A BUSY RELAY IS NOT "UPLOAD BY HAND" (Megan 2026-12-14). Anthony Bruce,
# Creigton Johnson, Jonathan Campos and Tynovia Mickles were never handed to
# Raf's computer at all -- no job for any of them on the relay -- because the
# one hand-over call failed while the shared relay was busy, and the post
# went straight to "please upload by hand". The relay's lock frees up in
# seconds, so the hand-over is tried again here before anyone is tagged.
# Once a photo has used every try, the rest of this tick skips the waits
# (the relay is down, not busy) and the next tick starts fresh.
HANDOFF_WAITS = (15, 30)
_RELAY_DOWN_THIS_RUN = {"down": False}


def _retryable(e: BaseException) -> bool:
    from automations.headshots import eco
    return eco.is_busy(e) or "relay call failed" in str(e).lower()


def _enqueue_with_retries(off, name: str, photo, *, thread_ts: str,
                          replace: bool, campaign: str, sleep=None) -> str:
    import time
    from automations.headshots import eco
    sleep = sleep or time.sleep
    waits = () if _RELAY_DOWN_THIS_RUN["down"] else HANDOFF_WAITS
    for attempt in range(len(waits) + 1):
        try:
            return eco.enqueue(off.eco_key, name, photo, mode=off.mode,
                               channel=off.channel, thread_ts=thread_ts,
                               replace=replace, campaign=campaign)
        except Exception as e:  # noqa: BLE001
            if attempt >= len(waits) or not _retryable(e):
                if _retryable(e):
                    _RELAY_DOWN_THIS_RUN["down"] = True
                raise
            print(f"  relay busy handing over {name} ({str(e)[:80]}) -- "
                  f"trying again in {waits[attempt]}s")
            sleep(waits[attempt])
    raise AssertionError("unreachable")


def _eco_handoff_note(off, name: str, photo, thread_ts: str, state: dict,
                      sk: str, act: dict, replace: bool = False) -> str:
    """Hand the headshot to the office's own computer (LucyEco) and return the
    line for the thread post. Never raises -- the photo post goes out either
    way. Queued at most once per reply: the job id is saved BEFORE the post,
    so a post that fails and retries next tick cannot queue it twice."""
    from automations.headshots import eco
    if replace and not config.ECO_REDO_READY:
        # Their computer's uploader can't check Owner Submit yet (needs the
        # next agent release) -- so it doesn't get a replace job at all.
        act["eco"] = {"status": "manual", "why": "eco redo not ready"}
        return eco.manual_line(replace=True)
    if not off.eco_key:
        # Live before the office's computer is enrolled: nothing to hand to.
        act["eco"] = {"status": "manual"}
        return eco.manual_line(replace=replace)
    job = (state.get(sk) or {}).get("job")
    if not job:
        try:
            job = _enqueue_with_retries(
                off, name, photo, thread_ts=thread_ts, replace=replace,
                campaign=_eco_campaign(off, name))
        except Exception as e:  # noqa: BLE001
            act["eco"] = {"status": "error", "error": str(e)[:200]}
            print(f"  ⚠ could not queue {name} for {off.key}'s computer: {e}")
            return NOT_UPLOADED
        state.setdefault(sk, {})["job"] = job
        _save_state(state)
    act["eco"] = {"status": "queued", "job": job, "replace": replace}
    return eco.queued_line(off.mode, replace=replace)


def diag(channel: str | None = None) -> int:
    """READ-ONLY: say exactly what the tick sees and why it skips each reply.

    Added 2026-08-24 when two submissions sat unprocessed while the tick
    kept logging "No new headshot replies" — the per-reply decision was
    invisible. Touches nothing."""
    channel = channel or config.CHANNEL_ID
    cl = _client()
    try:
        me = cl.auth_test().get("user_id")
    except Exception:
        me = None
    print(f"channel: {channel}   this bot: {me}")
    anchors = _week_anchors(cl, channel)
    print(f"anchors found: {len(anchors)}")
    state = _load_state()
    print(f"state entries: {len(state)}  ({_STATE})")
    for a in anchors:
        print(f"\nanchor ts={a['ts']}  {(a.get('text') or '')[:60]!r}")
        replies = cl.conversations_replies(
            channel=channel, ts=a["ts"], limit=200).get("messages", [])
        print(f"  replies: {len(replies)}")
        for m in sorted(replies, key=lambda x: x.get("ts", "")):
            if m.get("ts") == a["ts"]:
                continue
            ts = m["ts"]
            st = state.get(ts, {})
            imgs = _image_files(m)
            why = []
            if m.get("subtype"):
                why.append(f"subtype={m['subtype']}")
            if _is_our_post(m, me):
                why.append("own message")
            if not imgs:
                why.append(f"no image (files={len(m.get('files') or [])})")
            if st.get("done"):
                why.append("state=DONE")
            nm = name_from_caption(m.get("text", ""))
            verdict = "SKIP: " + ", ".join(why) if why else (
                f"WOULD PROCESS as {nm!r}" if nm else "SKIP: name not parsed")
            print(f"    {ts} u={m.get('user')} "
                  f"txt={(m.get('text') or '')[:28]!r} -> {verdict}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # A run should finish in a few minutes. If it is still going after 4, write
    # every thread's stack into the log (and again every 4 min) so a hang
    # shows WHERE it is stuck -- 2026-11-11 ran blind for hours without it.
    import faulthandler
    faulthandler.dump_traceback_later(240, repeat=True, file=sys.stderr)
    ap = argparse.ArgumentParser(description="White-background headshot bot.")
    ap.add_argument("--dry-run", action="store_true",
                    help="process + save previews locally, post nothing")
    ap.add_argument("--channel", default=None,
                    help="channel id to watch (overrides config / env)")
    ap.add_argument("--diag", action="store_true",
                    help="READ-ONLY: show what the tick sees per reply")
    ap.add_argument("--file", default=None,
                    help="process ONE local photo instead of polling Slack")
    ap.add_argument("--name", default=None,
                    help="the person's name (with --file)")
    ap.add_argument("--office", default="raf",
                    help="with --redo: whose thread (a key in headshots "
                         "config.OFFICES, e.g. omar). Default raf.")
    ap.add_argument("--redo", default=None, metavar="FIRST LAST",
                    help="re-make ONE person's headshot from the photo they "
                         "posted and REPLACE it on their OwnerVille profile "
                         "(for one that came out wrong)")
    args = ap.parse_args(argv)

    if args.diag:
        return diag(channel=args.channel)

    if args.redo:
        res = redo(args.redo, dry_run=args.dry_run, channel=args.channel,
                   office=args.office)
        print(res)
        return 0 if res["status"] in ("redone", "would_redo") else 1

    if args.file:
        if not args.name:
            ap.error("--file needs --name \"First Last\"")
        out_p = process_one(Path(args.file).read_bytes(),
                            titlecase_name(args.name))
        print(f"headshot: {out_p}")
        return 0

    if not acquire_lock():
        print("Another headshots run is active — skipping this tick.")
        return 0
    if not args.dry_run:
        try:   # fetch the big cutout model in the background between photos
            from automations.headshots import process as P
            P.prefetch_model()
        except Exception:  # noqa: BLE001 -- the small model still works
            pass
    try:
        actions = scan(dry_run=args.dry_run, channel=args.channel)
    finally:
        release_lock()

    if not actions:
        print("No new headshot replies.")
        return 0
    for a in actions:
        if a["action"] == "ask_name":
            print(f"  needs a name (reply text wasn't one): ts={a['ts']}")
        elif a["action"] == "download_failed":
            print(f"  download failed: ts={a['ts']}")
        elif a["action"] == "redo_needs_photo":
            print(f"  redo asked without a photo: {a['name']}")
        elif a["action"] == "already_answered":
            print(f"  already answered in the thread: {a['name']}")
        elif a["action"] == "photo_failed":
            print(f"  photo wouldn't open: {a['name']} — {a['error']}")
        elif a["action"] == "office_failed":
            print(f"  office {a['office']} failed: {a['error']}")
        elif a.get("dry_run"):
            print(f"  WOULD post: {a['name']}  [{a['file']}]")
        else:
            print(f"  POSTED: {a['name']}")
    if any(a["action"] in ("download_failed", "office_failed")
           for a in actions):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
