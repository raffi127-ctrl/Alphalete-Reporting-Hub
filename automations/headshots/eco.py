"""Lucy 3's half of the LucyEco headshot hand-over.

An ICD's OwnerVille login sees only that ICD's reps, so for every office but
Raf's the upload happens on the office's OWN computer
(automations/icd_alerts/headshot_jobs.py). This module is the other end:

  enqueue()       hand a finished headshot to the relay for one office
  results()       what the office computers have answered
  post_results()  reply in each office's thread with how the upload went,
                  then tell the relay it was posted (which also bins the photo)

Everything goes through the relay web app with the ADMIN key -- Lucy 3 needs
no access to the relay workbook or its Drive. The key lives in the relay's
Script Properties as LUCY_ADMIN_KEY and, on Lucy 3, in
~/.config/headshots/relay-admin-key (or env HEADSHOTS_RELAY_ADMIN_KEY).

    # read-only test of one office's computer (finds the person, reads their
    # Photo pill, uploads NOTHING):
    python -m automations.headshots.eco --test-job --office omar \\
        --name "First Last" --file photo.png

    # what has come back (and clear the test answers):
    python -m automations.headshots.eco --results
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

ADMIN_KEY_PATH = Path.home() / ".config" / "headshots" / "relay-admin-key"


class EcoError(RuntimeError):
    pass


# The relay is ONE Apps Script shared by every Lucy (headshots, office jobs,
# LucyECO Social). When two ask at once, Apps Script's lock makes one wait and
# can give up on it ("Lock timeout: another process was holding the lock for
# too long"). Nothing is wrong with the office: the next tick asks again.
_BUSY_SIGNS = ("lock timeout", "didn't answer in")


def is_busy(e: BaseException) -> bool:
    """True when `e` only means the relay was busy this time (the shared
    lock, or our own wall-clock deadline) -- a "try again next tick", not a
    failure. LucyECO Social's card went red twice a night on 11/16 and 11/17
    for exactly this on raf's office."""
    msg = str(e).lower()
    return isinstance(e, EcoError) and any(s in msg for s in _BUSY_SIGNS)


def _admin_key() -> str:
    k = os.environ.get("HEADSHOTS_RELAY_ADMIN_KEY", "").strip()
    if not k and ADMIN_KEY_PATH.exists():
        k = ADMIN_KEY_PATH.read_text(encoding="utf-8-sig").strip()
    if not k:
        raise EcoError(
            "No relay admin key on this machine. Save the LUCY_ADMIN_KEY value "
            "from the relay's Script Properties to %s." % ADMIN_KEY_PATH)
    return k


RELAY_DEADLINE_SECONDS = 90


def _post_with_deadline(post, url: str, data: bytes) -> str:
    """The relay call, with a WALL-CLOCK limit.

    relay._post's 30s timeout is per socket read, so a reply that trickles in
    (or an SSL read that never returns) can block forever. On 2026-11-11 that
    hung Lucy 3's headshot tick for hours: Raf's photos waited behind Omar's
    relay check. Past the deadline we give up; the next tick asks again."""
    import threading
    box: Dict = {}

    def _go():
        try:
            box["raw"] = post(url, data)
        except Exception as e:  # noqa: BLE001 -- re-raised below
            box["err"] = e

    t = threading.Thread(target=_go, daemon=True)
    t.start()
    t.join(RELAY_DEADLINE_SECONDS)
    if t.is_alive():
        raise EcoError("relay didn't answer in %ds -- trying again next tick"
                       % RELAY_DEADLINE_SECONDS)
    if "err" in box:
        raise EcoError("relay call failed: %s" % type(box["err"]).__name__)
    return box["raw"]


def _call(extra: Dict) -> Dict:
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import relay as R
    body = {"admin_key": _admin_key()}
    body.update(extra)
    raw = _post_with_deadline(R._post, O.RELAY_URL,
                              json.dumps(body).encode("utf-8"))
    try:
        out = json.loads(raw)
    except ValueError:
        raise EcoError("relay answered a web page, not JSON -- is the new "
                       "relay version deployed? (%s)" % " ".join(raw.split())[:120])
    if not out.get("ok"):
        raise EcoError("relay refused: %s" % (out.get("error") or "no reason"))
    return out


def enqueue(eco_key: str, name: str, photo: Path, *, mode: str,
            channel: str = "", thread_ts: str = "",
            replace: bool = False, campaign: str = "") -> str:
    """Queue one headshot for one office's computer. Returns the job id.

    `replace` is for run.py --redo only: the office computer uploads OVER a
    photo already on the profile instead of leaving it alone.

    `campaign` (the OBCL's, run._eco_campaign) pins the office computer's
    search to that campaign only. Without it the computer walks RES-AT&T
    first, so a Spectrum rep who ALSO has an AT&T profile got the photo on
    the wrong one (Aimar Welsh, 2026-12-07). An older relay drops the field
    and the job runs as before."""
    if not eco_key:
        raise EcoError("this office has no LucyEco key yet (config.OFFICES)")
    out = _call({"headshot_enqueue": {
        "office": eco_key, "name": name, "mode": mode,
        "png_b64": base64.b64encode(Path(photo).read_bytes()).decode("ascii"),
        "channel": channel, "thread_ts": thread_ts,
        "replace": bool(replace), "campaign": campaign or ""}})
    return str(out.get("job_id") or "")


def results() -> List[Dict]:
    return list(_call({"headshot_results": True}).get("results") or [])


def mark_posted(job_ids: List[str]) -> int:
    if not job_ids:
        return 0
    return int(_call({"headshot_posted": list(job_ids)}).get("marked") or 0)


def queued_line(mode: str, replace: bool = False) -> str:
    """The OwnerVille line on the headshot post, before the office answers."""
    # Short, and REPLACED in place by the answer when it comes back
    # (run._edit_photo_post) -- one message per person (Megan 2026-11-30).
    if mode == "live" and replace:
        return "\nOwnerVille: replacing the photo from your office computer…"
    if mode == "live":
        return "\nOwnerVille: uploading from your office computer…"
    return ""


def manual_line(replace: bool = False) -> str:
    """An office that is live before its computer is enrolled on LucyEco."""
    if replace:
        return ("\nOwnerVille: please swap their photo by hand for now (only "
                "if they haven't been Owner Submitted yet)")
    return ("\nOwnerVille: please upload this one by hand for now — your "
            "office computer takes this over once it's set up on Lucy")


def status_line(res: Dict) -> str:
    """The OwnerVille outcome alone: uploaded or not, one short line
    (Megan 2026-11-30: "too much being posted"). A forgiven typo stays
    visible."""
    st = res.get("status")
    as_who = (" (matched to *%s*)" % res["matched_as"]
              if res.get("matched_as") else "")
    if st == "uploaded":
        ok = "" if res.get("verified") else " (double-check it)"
        what = "photo replaced" if res.get("replaced") else "uploaded"
        return "OwnerVille: %s ✅%s%s" % (what, ok, as_who)
    if st == "already_uploaded":
        return "OwnerVille: already uploaded ✅%s" % as_who
    if st in ("owner_submitted", "owner_submit_unknown"):
        return ("⚠ OwnerVille: not replaced (Owner Submitted) — swap it by "
                "hand if needed")
    if st == "dry_run_found":
        return ("OwnerVille (test, nothing uploaded): found, Photo pill is "
                "%s%s" % (res.get("pill") or "?", as_who))
    return "⚠ OwnerVille: not uploaded — please upload by hand"


def result_line(r: Dict) -> str:
    """One thread reply for one answer from an office computer."""
    name = r.get("name") or "this person"
    line = status_line(r.get("result") or {})
    if line.startswith("⚠ "):
        return "⚠ *%s* — %s" % (name, line[2:])
    return "*%s* — %s" % (name, line)


def post_results(cl, *, dry_run: bool = True, log=print, tags=None,
                 edit=None, on_result=None) -> int:
    """Put each office computer's answer in its thread. Answers with no
    thread (a --test-job) are left for `--results` to show.

    `edit(r, status_line)` swaps the answer onto the photo post itself; a
    good upload then adds NO message. A reply still goes out when the edit
    can't be made, or when a person has to act (an edited @mention doesn't
    notify anyone). `on_result(r)` runs first (Raf's OBCL tick); it must be
    safe to repeat -- an answer whose reply fails is offered again."""
    try:
        got = results()
    except EcoError as e:
        log("  headshot results not read: %s" % e)
        return 0
    posted = []
    for r in got:
        if not (r.get("channel") and r.get("thread_ts")):
            continue
        line = result_line(r)
        needs_person = "by hand" in line.lower()
        if needs_person:             # the thread stays short; the why is here
            res = r.get("result") or {}
            log("  %s not uploaded: %s %s" % (
                r.get("name"), res.get("status"),
                res.get("error") or res.get("ids") or res.get("tried") or ""))
        if tags:
            line += tags(r)          # submitter + admin when it needs a person
        if dry_run:
            log("  WOULD reply in %s: %s" % (r["channel"], line))
            continue
        try:
            if on_result:
                try:
                    on_result(r)
                except Exception as e:  # noqa: BLE001 -- never blocks the post
                    log("  after-upload step failed for %s: %s"
                        % (r.get("name"), type(e).__name__))
            edited = False
            if edit:
                try:
                    edited = bool(edit(r, status_line(r.get("result") or {})))
                except Exception:  # noqa: BLE001
                    edited = False
            if needs_person or not edited:
                cl.chat_postMessage(channel=r["channel"],
                                    thread_ts=r["thread_ts"], text=line)
            posted.append(r["job_id"])
        except Exception as e:  # noqa: BLE001 -- retried next tick
            log("  could not reply for %s: %s" % (r.get("name"),
                                                 type(e).__name__))
    if posted:
        try:
            mark_posted(posted)
        except EcoError as e:   # rare: the reply may post once more next tick
            log("  headshot results not marked posted: %s" % e)
    return len(posted)


def main(argv: Optional[List[str]] = None) -> int:
    from automations.headshots import config
    ap = argparse.ArgumentParser(description="LucyEco headshot hand-over.")
    ap.add_argument("--test-job", action="store_true",
                    help="queue a READ-ONLY job for one office's computer")
    ap.add_argument("--office", help="office row in headshots config.OFFICES")
    ap.add_argument("--name", help='"First Last" of someone in their OwnerVille')
    ap.add_argument("--file", help="any headshot PNG (nothing is uploaded)")
    ap.add_argument("--results", action="store_true",
                    help="show what the office computers answered, and clear "
                         "the test answers")
    args = ap.parse_args(argv)

    if args.test_job:
        off = config.OFFICES.get((args.office or "").lower())
        if not off or off.uploader != "eco":
            ap.error("--office must be a LucyEco office in config.OFFICES")
        if not (args.name and args.file):
            ap.error("--test-job needs --name and --file")
        job = enqueue(off.eco_key, args.name, Path(args.file), mode="dry")
        print("queued read-only job %s for %s (%s). Their computer picks it up "
              "within ~10 min during office hours; then run --results."
              % (job, off.owner, off.eco_key))
        return 0

    if args.results:
        got = results()
        if not got:
            print("No answers waiting.")
            return 0
        tests = []
        for r in got:
            print("%-12s %-24s %s" % (r.get("office"), r.get("name"),
                                      json.dumps(r.get("result"))))
            if not r.get("thread_ts"):
                tests.append(r["job_id"])
        if tests:
            mark_posted(tests)
            print("(cleared %d test answer(s))" % len(tests))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
