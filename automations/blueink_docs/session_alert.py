"""Say something when the Blue Ink session dies, instead of failing quietly.

Lucy 2's session expired some time after the 2026-09-07 07:30 send. Every
2-hourly sweep from then on opened a browser, found no session, and exited 2 in
eighteen seconds. That exit code was CORRECT and went nowhere: the sweep
deliberately doesn't publish to the Hub (seven fires a day would drown the
card's history and hide the Monday send), so a real, correctly-signalled
failure had no route to a human. Megan found it the next morning by noticing
checkboxes that hadn't been ticked, and had been ticking them by hand.

So a dead session now opens ONE post in #claudecorrections-and-requests naming
the machine and the exact command to fix it. Through incident_thread, not a
bare message, because:

  - it dedupes by key, so a fourteen-fires-a-day outage is one post, not
    fourteen; the repeats update a status line in the same thread.
  - it can be CLOSED. An alert posted directly can never get its ✅, because
    the tick is put on by the code when the thing next runs clean and only a
    post the machinery opened can be found again. [[project_corrections_slack_channel]]

LUCY 2 SIGNS ITSELF BACK IN FIRST (Megan, 2026-12-06). Blue Ink's sign-in is
an email and a password with no code (auto_login.py), so a dead session is no
longer a reason to page anyone: `heal()` types this machine's OWN saved login
(the gitignored blueink-creds.json beside its API key) and the caller checks
again. The post below goes out only when that cannot work -- no password saved
here, or Blue Ink turned the saved one down. Even then nobody walks to Lucy 2:
Megan does Blue Ink, not whoever sits at that laptop, and she signs in on hers
and the session is copied over (memory: project_blueink_new_start_docs).

A TURNED-DOWN PASSWORD IS TYPED ONCE, EVER. The sweep fires every two hours;
retyping a wrong password on that clock is how the account gets locked, which
stops paperwork for everyone. The refusal is remembered against a fingerprint
of the saved login, so a NEW password is tried, the same one never again.
"""
from __future__ import annotations

import hashlib
import socket

KEY = "blueink_session"
WHAT = "*Blue Ink* session on Lucy 2"

# What a dead session actually looks like coming out of recent_ui / completed.
# EXPIRED and MISSING both mean "a human has to sign in here", and both were
# not covered: the file simply being absent raises "No Blue Ink session ..."
# which matched none of these, so a fresh machine would have failed silently
# exactly the way an expired one did.
_DEAD_MARKERS = ("session on this machine has expired", "session is dead",
                 "no blue ink session", "no session here", "/login")


def looks_dead(exc: BaseException) -> bool:
    """Is this exception a dead session, rather than some other fault?

    Only a session problem should raise this alarm -- a Blue Ink outage or a
    moved search box is a different problem with a different fix, and crying
    "re-seed the session" at those would train everyone to ignore the alert.
    """
    text = str(exc or "").lower()
    return any(m in text for m in _DEAD_MARKERS)


def _machine() -> str:
    try:
        from automations.day_orchestrator.mini_control import _machine_profile
        name = (_machine_profile() or "").strip()
        if name:
            return name
    except Exception:                      # noqa: BLE001
        pass
    return socket.gethostname()


# What a dead session COSTS depends on which run found it. The sweep ticks over
# the API, so when only the send-readiness check fails the checkboxes are fine
# and it's Monday's packets that are at risk -- the old single sentence said
# the opposite (2026-09-23 post).
_STAKES_SWEEP = ("Nobody is missing a packet because of this -- the SEND "
                 "refuses to run without a session rather than risk "
                 "duplicates. What stops is the checkbox marking, so the "
                 "sheet goes stale.")
_STAKES_SEND = ("The checkboxes are still being marked (that goes through the "
                "API). What's at risk is the SEND: without a session it "
                "refuses to run rather than risk duplicates, so if nobody "
                "signs in before Monday 7:30am, that week's new starts get "
                "no packet.")


def _refused_path():
    """Where a turned-down password is remembered: beside the session file,
    under a name the `.blueink_storage_state.json*` ignore rule already covers
    (the repo is public)."""
    from automations.blueink_docs import session
    return session.STORAGE_STATE.with_name(session.STORAGE_STATE.name
                                           + ".refused")


def _fingerprint(creds: dict) -> str:
    """Which saved login was refused, without keeping the login itself."""
    raw = "%s\0%s" % (creds.get("email", ""), creds.get("password", ""))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def heal(log=print) -> tuple:
    """Sign this machine back in with its OWN saved Blue Ink login.

    Returns (signed_in, why_not). `why_not` is a plain sentence for the post
    when it could not. Never raises: a failed heal must fall through to the
    alert, not take the run down before the alert is sent.
    """
    try:
        from automations.blueink_docs import auto_login, config
        creds = config.login_creds()
        if not creds:
            return False, "no Blue Ink password is saved on %s" % _machine()
        mark = _refused_path()
        fp = _fingerprint(creds)
        try:
            if mark.read_text().strip() == fp:
                return False, ("Blue Ink turned down the saved password "
                               "before, so it is not being typed again until "
                               "it is changed")
        except OSError:
            pass
        try:
            code = auto_login.login(log=log)
        except auto_login.PasswordRefused:
            try:
                mark.write_text(fp)
            except OSError:
                pass
            return False, "Blue Ink turned down the saved password"
        except auto_login.NotSignedIn as exc:
            return False, str(exc)
        if code != 0:
            return False, "the automatic sign-in did not finish"
        try:
            mark.unlink()
        except OSError:
            pass
        log("  Blue Ink signed back in on %s with its own saved login -- "
            "nobody was asked." % _machine())
        return True, ""
    except Exception as exc:               # noqa: BLE001
        return False, "the automatic sign-in could not run (%s)" % (
            type(exc).__name__)


def alert_dead(exc: BaseException, *, what_failed: str,
               send_at_risk: bool = False,
               why_not_healed: str = "",
               dry_run: bool = False) -> None:
    """Open (or follow up) the one post that tells somebody to re-seed.

    Only after heal() has had its go: `why_not_healed` is what it said.
    Never raises -- an alert must not be able to break the run that earned it.
    """
    machine = _machine()
    try:
        from automations.shared import incident_thread
        incident_thread.open_or_followup(
            key=KEY,
            # Say it in the MARKER too, not only in the prose (2026-09-24).
            # The docstring above already explains that a human has to
            # re-seed, and the thread says it in as many words — but triage
            # reads neither. On 2026-09-24 it graded this post off the local
            # log (which, for a Lucy 2 incident, does not exist on the machine
            # doing the grading), came out "Lucy has this, she re-runs it
            # every 25 minutes", and put that under the reply saying the
            # opposite. Nothing re-runs a Google SSO sign-in.
            needs_human=True,
            title="Blue Ink session on %s has expired" % machine,
            channel_line="*Blue Ink* — the session on %s expired" % machine,
            body=[
                "%s can't read Blue Ink, so *%s is doing nothing* and will "
                "keep doing nothing until somebody signs in again." % (
                    machine, what_failed),
                _STAKES_SEND if send_at_risk else _STAKES_SWEEP,
            ],
            details=[
                # NOBODY GOES TO THE MACHINE (Megan, 2026-12-06: "carlos never
                # does the blueink I do"). The old line sent whoever was
                # nearest Lucy 2 -- Carlos's laptop -- to a Google sign-in.
                # Lucy has already tried her own saved login by the time this
                # posts; what is left is Megan's laptop, then a copy across.
                "Lucy tried to sign %s back in by itself and couldn't: %s."
                % (machine, why_not_healed or "no reason was given"),
                "*Fix — nobody has to go to %s:* paste this thread to Claude. "
                "It signs in to Blue Ink on Megan's laptop and copies that "
                "sign-in over to %s. The next sweep catches everyone up on "
                "its own." % (machine, machine),
            ],
            label="Blue Ink New Start Docs",
            dry_run=dry_run)
    except Exception as e:                 # noqa: BLE001
        print("  ⚠ couldn't raise the Blue Ink session alert (%s: %s)"
              % (type(e).__name__, str(e)[:120]))


def clear(*, dry_run: bool = False) -> None:
    """The session works — close the alert if one is open. Free when none is."""
    try:
        from automations.shared import incident_thread
        incident_thread.resolve_if_open(
            KEY, what=WHAT,
            detail="Signed in again on %s; the checkboxes are being marked "
                   "off as normal." % _machine(),
            dry_run=dry_run)
    except Exception as e:                 # noqa: BLE001
        print("  ⚠ couldn't close the Blue Ink session alert (%s: %s)"
              % (type(e).__name__, str(e)[:120]))
