"""Arm or disarm one office's own onboarding board, from here.

THE SWITCH LIVES ON THE BOX and always will: `eco_job.switched_on()` reads a
marker file on the office's own computer, and the Hub-side runner stands down
for an office whose machine reports it armed (`runs_itself`). That is the
right place for it -- one source of truth, no window where both run and no
gap where neither does.

WHAT WAS MISSING IS A WAY TO REACH IT. `eco_job --on` has to be typed on the
office's computer, so today arming Raf means standing at Raf's Mac, and so
does UNARMING him. The two are not equals: arming can wait for somebody to
visit, but if a board starts writing the wrong thing at 8am, "drive over" is
not an off switch. At forty offices it is not even arming that breaks, it is
the forty visits.

So the switch is flipped by a relay job, the same lane and the same admin key
as the Sterling invites and the Apex weeks (`icd_alerts/office_jobs.py`). The
box still owns the switch; this just knocks on the door.

ADMIN ONLY, and that matters more here than for a send. An office's own relay
key can queue its own sends -- that is the admin page's whole job -- but the
onboarding switch decides WHO RUNS THE BOARD, so a key that lives on an
office computer must not be able to turn its own board on and the Hub's off.
`OJ_ADMIN_ONLY` in the relay script refuses it over the office key.

ONE STEP AT A TIME. Megan, 2026-12-01: "start on step 2 and make sure it's
running then we move over step 3 .. so that we can check to make sure each one
goes through and not all at once where there are a 100 glitches and I get
lost". So the switch names STEPS, not a yes/no: a box takes `ownerville`,
that one step stops running on the Lucys, and the other five carry on here
untouched until they are named too.

DRY IS THE DEFAULT, as everywhere else: a dry job reports the switch's
current state and changes nothing, which is also the only way to ASK a box
what it thinks it is. `--live` is what actually flips it.

    python -m automations.icd_onboarding.arm raf --status
    python -m automations.icd_onboarding.arm raf --add ownerville --live
    python -m automations.icd_onboarding.arm raf --drop ownerville --live
    python -m automations.icd_onboarding.arm raf --off --live
"""
from __future__ import annotations

import argparse
import time
from typing import Dict, Optional

KIND = "onboarding_switch"
PASS_KIND = "onboarding_pass"
CHROME_KIND = "chrome_state"


# HOW MANY TIMES A RELAY CALL IS TRIED, and why it is not one. The relay
# errored on 2 of 24 calls on the afternoon of 2026-12-03 -- often enough that
# most commands hit it, and every one of them read as the WORK having failed.
# `wait` was hardened that day for the read loop; the very next command died on
# the ENQUEUE instead, at a line that had never been retried, and reported
# "arming failed" for a job that was never sent at all.
RELAY_TRIES = 3
RELAY_PAUSE_S = 4.0


def _call(extra: Dict, *, tries: int = 1, log=None) -> Dict:
    """One relay call. `tries` > 1 retries a FAILED CALL -- see `RELAY_TRIES`.

    THE DEFAULT IS ONE ON PURPOSE. A call that failed may still have reached
    the relay, with only its answer lost, so a blind retry can mean the job
    runs twice. That is harmless for a call that states a desired state (a
    switch names the steps it wants armed; arming `no_shows` twice is the same
    office either way) and NOT harmless for one that starts work -- a pass
    queued twice runs the board on that office twice. So each caller opts in,
    and `run_pass` deliberately does not.
    """
    from automations.headshots import eco
    last = None
    for n in range(max(1, int(tries))):
        try:
            return eco._call(extra)
        except Exception as e:      # noqa: BLE001 -- a blip, not an answer
            last = e
            if n + 1 < max(1, int(tries)):
                if log:
                    log("  (the relay would not answer just now: %s -- "
                        "trying again)" % type(e).__name__)
                time.sleep(RELAY_PAUSE_S)
    raise last


def queue(office: str, *, on: Optional[bool], live: bool, why: str = "",
          add=None, drop=None, writes: Optional[bool] = None) -> str:
    """Queue the switch job for `office`. `on=None` with no steps only asks.

    `add`/`drop` name STEPS, and are what moves one thing at a time. They are
    a CHANGE and not a list, deliberately: sending the whole list would mean
    that two people arming two steps an hour apart would have the second quietly
    undo the first.
    """
    payload: Dict = {"why": why or "asked from the Hub"}
    if add:
        payload["add"] = sorted(set(add))
    if drop:
        payload["drop"] = sorted(set(drop))
    if on is not None:
        payload["on"] = bool(on)
    # WHETHER IT WRITES, which is not the same question as which steps it
    # runs. A box can be armed for the whole board and held to reads, which is
    # how an office is shaken down before any of it touches a cell -- the
    # alternative, disarming steps to stop them writing, loses the thing you
    # wanted to test.
    if writes is not None:
        payload["writes"] = bool(writes)
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": KIND,
        "mode": "live" if live else "dry", "payload": payload}},
        tries=RELAY_TRIES)
    if not out.get("ok"):
        raise RuntimeError("relay refused the switch job: %s" % out.get("error"))
    return str(out["job_id"])


def run_pass(office: str, *, steps=None, live: bool = False, week: str = "") -> str:
    """Ask the office's box to RUN its board steps now and report back.

    The only proof from here that a step works there: a pass writes cells and
    nothing else, so one with nothing to write looks exactly like one that
    never ran. Dry reads the source for real and writes no cell.
    """
    payload: Dict = {}
    if steps:
        payload["steps"] = sorted(set(steps))
    if week:
        payload["week"] = week
    # NO RETRY HERE, alone among the enqueues. A failed call may have
    # reached the relay anyway, and a pass queued twice runs the board on that
    # office twice -- see `_call`. A blip here is reported and re-run by hand.
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": PASS_KIND,
        "mode": "live" if live else "dry", "payload": payload}})
    if not out.get("ok"):
        raise RuntimeError("relay refused the pass job: %s" % out.get("error"))
    return str(out["job_id"])


def open_setup(office: str, *, live: bool = False, reception: str = "",
               oauth_client: bool = False, prompts: bool = True) -> str:
    """Ask the box to OPEN its onboarding setup for a person standing there.

    Two of the things a box still needs cannot be done from here at all: a
    Blue Ink password has to be typed on that machine, and the Google contacts
    token is minted by a browser sign-in on it. So the useful thing from here
    is to raise the prompts and say which account to use.

    `reception` is saved on the box first when given -- it is not a secret and
    the Hub knows it, so that is one less prompt for whoever is standing
    there. No password or token is ever sent.
    """
    # WITHOUT THE PROMPTS, when a setup is ALREADY open on that Mac. The
    # Contacts step runs after Blue Ink, so a file landing while somebody is
    # still on the first prompt is found by the window already in front of
    # them -- where opening a second set would just be two of everything to
    # choose between (Raf's Mac, 2026-12-02).
    payload: Dict = {"why": "opened from the Hub"}
    if prompts:
        payload["open_setup"] = True
    if reception:
        payload["reception_email"] = reception
    if oauth_client:
        # GOOGLE'S DESKTOP OAUTH CLIENT, the one thing a person at that Mac
        # cannot provide: the Contacts sign-in cannot open Google's consent
        # screen without it, and it is ours, not the office's. Read off THIS
        # machine and sent as base64 on an admin-key-only job.
        #
        # It is a client id and secret that identify the APPLICATION. It
        # grants nothing by itself -- somebody still signs in to the account
        # in a browser and approves the permission. A password or a session
        # token never goes this way.
        import base64
        import pathlib as _pl
        from automations.fiber_owners_distro import contacts_write as CW
        here = _pl.Path(CW.OAUTH_CLIENT_PATH)
        if not here.exists():
            raise RuntimeError(
                "there is no OAuth client file on this machine either (%s) "
                "-- nothing to send" % here)
        payload["oauth_client_b64"] = base64.b64encode(
            here.read_bytes()).decode("ascii")
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": KIND,
        "mode": "live" if live else "dry", "payload": payload}},
        tries=RELAY_TRIES)
    if not out.get("ok"):
        raise RuntimeError("relay refused the setup job: %s" % out.get("error"))
    return str(out["job_id"])


def disk(office: str) -> str:
    """Ask the box what is filling its disk (icd_alerts.disk_look). Sizes only."""
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": CHROME_KIND,
        "mode": "dry", "payload": {"disk": True}}}, tries=RELAY_TRIES)
    if not out.get("ok"):
        raise RuntimeError("relay refused the disk look: %s" % out.get("error"))
    return str(out["job_id"])


def disk_clear(office: str, *, live: bool = False) -> str:
    """Lucy's own leftovers on that box (icd_alerts.disk_clear): list or clear."""
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": CHROME_KIND,
        "mode": "dry", "payload": {"disk_clear": "clear" if live else "list"}}},
        tries=RELAY_TRIES)
    if not out.get("ok"):
        raise RuntimeError("relay refused the disk clear: %s" % out.get("error"))
    return str(out["job_id"])


def chrome_state(office: str, *, attach: bool = False) -> str:
    """Ask the box whether its Chrome is answering. Read-only.

    `attach=True` also has it TAKE HOLD of that Chrome and time its first
    three calls (`office_jobs.attach_probe`). That is the one thing the
    read-only probe cannot answer -- "Chrome is there" is not "Playwright can
    hold it" -- and the seed dies between the two. It is off by default
    because it really does drive the browser.
    """
    out = _call({"office_job_enqueue": {
        "office": (office or "").strip().lower(), "kind": CHROME_KIND,
        "mode": "dry", "payload": ({"attach": True} if attach else {})}},
        tries=RELAY_TRIES)
    if not out.get("ok"):
        raise RuntimeError("relay refused the probe: %s" % out.get("error"))
    return str(out["job_id"])


def answer(job_id: str) -> Optional[Dict]:
    """The box's answer, or None while it has not asked yet."""
    for r in (_call({"office_job_results": True}).get("results") or []):
        if str(r.get("job_id")) == str(job_id) and r.get("answered"):
            return r
    return None


def wait(job_id: str, *, minutes: float = 35.0, log=print) -> Optional[Dict]:
    """Wait for the box. A machine with nothing set up asks every 30 minutes
    (`office_jobs.IDLE_ASK_MINUTES`), so a shorter wait proves nothing.

    A FAILED READ IS NOT AN ANSWER, and until 2026-12-03 it ended the wait.
    One `RelayError` out of the relay raised straight out of here, so the
    command died with a traceback -- while the job it had just queued sat
    there, queued, on its way to the box. Twice in a row that read as "arming
    Raf's box failed" when the arming was fine and a read had blipped; the
    relay errored on 2 of 24 reads that afternoon, which is often enough to
    hit most waits.

    So a read that fails is retried, and how many failed is SAID at the end
    rather than swallowed -- a relay erroring half the time is worth knowing
    about even when the answer eventually arrives.
    """
    until = time.time() + minutes * 60
    errs = 0
    while time.time() < until:
        try:
            got = answer(job_id)
        except Exception as e:      # noqa: BLE001 -- a blip, not an answer
            errs += 1
            if errs == 1:
                log("  (the relay would not answer just now: %s -- still "
                    "waiting; the job is queued)" % type(e).__name__)
            time.sleep(20)
            continue
        if got:
            if errs:
                log("  (%d relay read(s) failed while waiting)" % errs)
            return got
        time.sleep(30)
    log("  (no answer yet -- the box asks the relay every 3-30 min%s)"
        % ("; %d relay read(s) failed while waiting" % errs if errs else ""))
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Arm/disarm an office's own onboarding board.")
    ap.add_argument("office")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--add", nargs="+", metavar="STEP",
                   help="the office's box takes over these steps (and keeps the ones it has)")
    g.add_argument("--drop", nargs="+", metavar="STEP",
                   help="these steps come back to the Hub side")
    g.add_argument("--on", action="store_true",
                   help="the box takes over EVERY step it can (rarely what you want)")
    g.add_argument("--off", action="store_true", help="the Hub side runs all of it again")
    g.add_argument("--status", action="store_true", help="ask the box, change nothing")
    g.add_argument("--hold-dry", action="store_true", dest="hold_dry",
                   help="the box keeps running every armed step and writes "
                        "NOTHING (a shakedown). Needs --live to take effect.")
    g.add_argument("--let-write", action="store_true", dest="let_write",
                   help="undo --hold-dry: the box's board writes again")
    g.add_argument("--disk", action="store_true",
                   help="what is filling that computer's disk (sizes only)")
    g.add_argument("--disk-clear", action="store_true", dest="disk_clear",
                   help="list LUCY'S OWN leftovers there; with --live, clear them")
    g.add_argument("--chrome", action="store_true",
                   help="ask the box whether its Chrome is answering")
    g.add_argument("--open-setup", action="store_true", dest="open_setup",
                   help="open the onboarding setup ON THAT MAC for somebody "
                        "standing there to finish (the Blue Ink password and "
                        "the Google sign-in cannot be done from here)")
    g.add_argument("--run", nargs="*", metavar="STEP",
                   help="run the board on the box NOW and report what each step did; "
                        "no names means every step it is armed for")
    ap.add_argument("--attach", action="store_true",
                    help="with --chrome: also take hold of that Chrome and time "
                         "its first three calls (it drives the browser)")
    ap.add_argument("--live", action="store_true",
                    help="actually flip it (without this it reports and changes nothing)")
    ap.add_argument("--no-prompts", action="store_true", dest="no_prompts",
                    help="with --open-setup: send the files and do NOT raise "
                         "the prompts, for when a setup is already open on "
                         "that Mac")
    ap.add_argument("--send-oauth-client", action="store_true",
                    dest="send_oauth_client",
                    help="with --open-setup: also send Google's desktop OAuth "
                         "client file from this machine, which the Contacts "
                         "sign-in needs before it can open at all")
    ap.add_argument("--reception", default="", metavar="EMAIL",
                    help="with --open-setup: save this reception address on "
                         "the box first, so that prompt is already answered")
    ap.add_argument("--why", default="")
    ap.add_argument("--wait", type=float, default=35.0, metavar="MIN")
    args = ap.parse_args(argv)

    if args.hold_dry or args.let_write:
        want = bool(args.let_write)
        jid = queue(args.office, on=None, live=args.live, why=args.why,
                    writes=want)
        print("queued %s for %s (%s) -- job %s"
              % (KIND, args.office, "live" if args.live else "dry", jid))
        got = wait(jid, minutes=args.wait)
        if not got:
            return 1
        res = got.get("result") or {}
        print("  answered by release %s" % (res.get("release") or "?"))
        for k in ("writes", "would_be", "steps", "error"):
            if k in res:
                print("  %-10s %s" % (k, res[k]))
        # AN OLD BOX IGNORES THIS SILENTLY, which is the one answer that must
        # not read as success. A release before 2026.12.06.3 has no `writes`
        # branch: it takes the job, finds no on/add/drop, and answers with the
        # step list alone -- so "held dry" would be believed of a box still
        # writing every cell. The absent key is the proof, not the release
        # string, because that is what the handler actually did.
        if "writes" not in res:
            print("  !! this box's release does not understand --hold-dry, so")
            print("     NOTHING CHANGED. It is still writing. Let it take the")
            print("     update first (2026.12.06.3 or later), then ask again.")
            return 1
        if not args.live:
            print("  (nothing changed -- no --live)")
        return 0 if res.get("status") in ("ok", "dry_run") else 1

    if args.open_setup:
        jid = open_setup(args.office, live=args.live,
                         reception=args.reception,
                         oauth_client=args.send_oauth_client,
                         prompts=not args.no_prompts)
        print("queued %s for %s (%s) -- job %s"
              % (KIND, args.office, "live" if args.live else "dry", jid))
        got = wait(jid, minutes=args.wait)
        if not got:
            return 1
        res = got.get("result") or {}
        print("  answered by release %s" % (res.get("release") or "?"))
        for k in ("would", "oauth_client", "reception_email", "opened",
                  "pid", "exited", "note", "error"):
            if k in res:
                print("  %-16s %s" % (k, res[k]))
        for l in (res.get("said") or []):
            print("      | %s" % l)
        return 0 if res.get("status") in ("ok", "dry_run") else 1

    if args.disk:
        jid = disk(args.office)
        print("queued the disk look for %s -- job %s" % (args.office, jid))
        got = wait(jid, minutes=args.wait)
        res = (got or {}).get("result") or {}
        if "sizes" not in res:
            print("  no sizes came back: %s" % (res.get("error") or "no answer, "
                  "or an agent from before the disk look"))
            return 1
        from automations.icd_alerts.disk_look import lines
        print("\n".join("  " + ln for ln in lines(res)))
        return 0

    if args.disk_clear:
        jid = disk_clear(args.office, live=bool(args.live))
        print("queued the leftovers %s for %s -- job %s"
              % ("clear" if args.live else "list", args.office, jid))
        res = (wait(jid, minutes=args.wait) or {}).get("result") or {}
        if "cleared" not in res:
            print("  no answer, or an agent from before this: %s" % res.get("error"))
            return 1
        from automations.icd_alerts.disk_clear import lines
        print("\n".join("  " + ln for ln in lines(res)))
        return 0

    if args.chrome:
        jid = chrome_state(args.office, attach=args.attach)
        print("queued %s for %s -- job %s" % (CHROME_KIND, args.office, jid))
        got = wait(jid, minutes=args.wait)
        if not got:
            return 1
        res = got.get("result") or {}
        print("  answered by     : release %s" % (res.get("release") or "?"))
        print("  chrome answering : %s (port %s)"
              % (res.get("alive"), res.get("port")))
        print("  pages open      : %s" % res.get("pages"))
        for u in (res.get("urls") or []):
            print("    - %s" % u)
        print("  steps armed     : %s" % (", ".join(res.get("armed") or []) or "none"))
        print("  pass running    : %s%s"
              % (res.get("pass_running"),
                 ("  (%s min, pid %s)" % (res.get("pass_age_min"), res.get("pass_pid")))
                 if res.get("pass_running") else ""))
        setup = res.get("setup")
        if setup:
            print("  still needs on that Mac:")
            for k in ("blueink_login", "blueink_key", "reception_email",
                      "google_oauth_client", "google_oauth_client_path",
                      "contacts_token", "blueink"):
                if k in setup:
                    print("    %-22s %s" % (k, setup[k] if setup[k] != "" else
                                            "(not set)"))
        att = res.get("attach")
        if att:
            print("  attach:")
            for k in ("connect_s", "connected", "contexts", "pages", "url",
                      "note", "error", "failed_after_s"):
                if k in att:
                    print("    %-14s %s" % (k, att[k]))
            for k in ("evaluate", "title", "searchMC_count"):
                got = att.get(k)
                if not got:
                    continue
                print("    %-14s %s" % (k, "ok %ss -> %s" % (got.get("s"), got.get("got"))
                                        if got.get("ok") else
                                        "FAILED after %ss: %s (still connected: %s)"
                                        % (got.get("s"), got.get("error"),
                                           got.get("still_connected"))))
        via = res.get("via_connect")
        if via:
            print("  via _connect (the way a step gets there):")
            for k, v in via.items():
                if isinstance(v, dict):
                    v = ("ok %ss -> %s" % (v.get("s"), v.get("got"))
                         if v.get("ok") else
                         "FAILED after %ss: %s" % (v.get("s"), v.get("error")))
                print("    %-24s %s" % (k, v))
        for l in (res.get("last_log") or []):
            print("    | %s" % l[:150])
        if res.get("error"):
            print("  error: %s" % res["error"])
            return 1
        return 0

    if args.run is not None:
        jid = run_pass(args.office, steps=args.run, live=args.live)
        print("queued %s for %s (%s) -- job %s"
              % (PASS_KIND, args.office, "live" if args.live else "dry", jid))
        got = wait(jid, minutes=args.wait)
        if not got:
            return 1
        res = got.get("result") or {}
        # WHICH CODE RAN IT. A box self-updates on its own tick, so a pass
        # queued just after a release is usually answered by the one before.
        print("  answered by release %s" % (res.get("release") or "?"))
        for name, info in sorted((res.get("steps") or {}).items()):
            if info.get("error"):
                print("  %-13s FAILED  %s" % (name, info["error"]))
                # THE FRAMES, not just the sentence. See `eco_steps._trace`.
                for l in (info.get("trace") or "").splitlines():
                    print("      %s" % l[:160])
            elif info.get("skipped"):
                # NOT "ok 0 cells". The source was never read, so there is
                # nothing to conclude from the zero (`eco_steps.StepNotHere`).
                print("  %-13s NOT HERE  %s" % (name, info["skipped"]))
            else:
                print("  %-13s ok      %s cell(s)%s"
                      % (name, info.get("wrote"),
                         "" if args.live else " it would write"))
                # WHICH ZERO IT IS. A step hands back one number, and `0`
                # carries no reason with it -- "nothing left to do" and "read
                # the source and recognised none of it" print the same line.
                # A step that can tell them apart leaves a note
                # (`eco_steps.note`), and this is where it gets read: on an
                # office's own Mac the step's log is on somebody else's desk.
                if info.get("note"):
                    print("                %s" % info["note"])
        if res.get("ran_but_not_armed"):
            print("  (ran dry, still run by the Lucys: %s)"
                  % ", ".join(res["ran_but_not_armed"]))
        if res.get("refused"):
            print("  this box does not have: %s" % ", ".join(res["refused"]))
        if res.get("error"):
            print("  %s" % res["error"])
            return 1
        return 0

    want = True if args.on else (False if args.off else None)
    live = args.live and (want is not None or args.add or args.drop)
    jid = queue(args.office, on=want, live=live, why=args.why,
                add=args.add, drop=args.drop)
    print("queued %s for %s (%s) -- job %s"
          % (KIND, args.office, "live" if live else "dry", jid))
    got = wait(jid, minutes=args.wait)
    if not got:
        return 1
    res = got.get("result") or {}
    print("  %s now runs these itself: %s%s"
          % (args.office, ", ".join(res.get("steps") or []) or "nothing",
             "" if live else " (nothing changed -- no --live)"))
    if res.get("error"):
        print("  error: %s" % res["error"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
