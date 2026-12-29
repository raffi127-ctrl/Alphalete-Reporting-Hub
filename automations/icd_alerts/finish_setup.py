"""One command that brings a machine fully up to date, whatever it is missing.

Megan, 2026-09-16: "I can't keep going back to all the owners and having them
run a million things."

She is right, and the shape of the problem is this: CODE reaches the machines
by itself -- selfupdate pulls it daily and nobody is asked anything. Anything
the INSTALLER does cannot, because setup.py is not shipped and half of what it
does needs either an administrator password or a person holding an
authenticator. So every such change has meant a new link, a new paste, and
another message to five owners.

THIS IS THE LAST LINK. It is the only one an office should ever be sent, and
it does whatever that machine is missing, today or in a year:

    python -m automations.icd_alerts.finish_setup

  * pulls the newest code first, so the steps below are the current ones
  * installs the boot job, if this Mac still starts only at login
  * takes a new SaraPlus password, if that account has rotated one
  * signs into My Service Cloud, if this office sells Box and the session
    has gone
  * sets up resume pushing, if this office wants Lucy to push from here

EVERY STEP IS SKIPPED WHEN IT IS ALREADY DONE, and says so. A machine that is
fully set up prints four lines and exits -- so it is safe to send to somebody
who has already run it, which is the whole point of having one link. Nobody
has to work out whether it applies to them.

WHEN SOMETHING NEW IS NEEDED, IT GOES HERE. Not a new page, not a new message
to five people: a step added to this function, which the next daily update
carries to every machine. The link on docs/setup.html never changes.
"""
from __future__ import annotations

import sys
from typing import List

from automations.icd_alerts import config as C


def _update(log) -> str:
    """Pull today's code before deciding what is missing.

    FIRST, ALWAYS. The steps below are only as current as the files on the
    machine, and a stale copy would either skip something it does not know
    about or run a version we have since fixed.
    """
    try:
        from automations.icd_alerts import selfupdate
        selfupdate.STAMP.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 — no stamp is the same as a cleared one
        pass
    try:
        from automations.icd_alerts import selfupdate
        selfupdate.run(log=lambda m: None)
        return "up to date"
    except Exception as e:  # noqa: BLE001 — offline is not fatal
        log("  (could not check for updates: %s)" % type(e).__name__)
        return "could not check"


def _boot_job(log) -> str:
    try:
        from automations.icd_alerts import boot_schedule
    except Exception:  # noqa: BLE001 — older copy, update failed
        return "not available yet"
    if boot_schedule.loaded() and boot_schedule.runs_the_right_python():
        boot_schedule.unload_login_agent()
        return "already done"
    if boot_schedule.loaded():
        # LOADED IS NOT WORKING. Khalil's boot job was installed, running
        # every two minutes, and dying every time because it named the system
        # Python that ran the installer instead of the venv. Treating "loaded"
        # as "done" would skip the very repair he ran this for.
        log("")
        log("  The startup job on this computer is pointing at the wrong")
        log("  Python, so it has not been able to run. Reinstalling it.")
    log("")
    log("  This computer only starts the reports once somebody logs in.")
    log("  Letting it start on its own means a restart can't quietly stop")
    log("  your numbers.")
    log("")
    log("  You'll see the normal Mac password box — the Mac handles it,")
    log("  nothing here sees what you type. Skipping is fine.")
    if boot_schedule.install(log=lambda m: log("  " + m.strip())):
        boot_schedule.unload_login_agent()
        return "done"
    return "skipped — someone will need to log in after a restart"


def is_passcode_wall(e) -> bool:
    """SaraPlus's 'confirm this computer' challenge, by its own message: the
    password was accepted and a code is wanted in the agent's browser."""
    return "code it emails" in str(e) or "emailed code" in str(e)


def _saraplus(log) -> str:
    """Only when this machine reads SaraPlus, and only when it cannot.

    WHY THIS IS HERE AT ALL. SaraPlus rotates passwords every few weeks, so
    this is not a setup-time question -- it is the thing an office hits months
    later when their alerts go quiet. Khalil hit it on his first afternoon
    (2026-09-16) and needed a SECOND command pasted after this link, which is
    exactly the "one more thing" this module exists to stop.

    IT ASKS ONLY WHEN THE ANSWER IS NO. Prompting a working office for a
    password is how somebody changes one that was fine -- and our own notes
    record two unnecessary password changes from precisely that.
    """
    try:
        if not C.uses_saraplus():
            return "not needed for this office"
    except Exception:  # noqa: BLE001
        return "not needed for this office"
    try:
        from automations.icd_alerts import run as _run, sara_read
    except Exception:  # noqa: BLE001
        return "not available yet"

    log("")
    log("  Checking your SaraPlus sign-in.")
    try:
        got = sara_read.check_account(headless=True, log=lambda *_a: None)
        if got.get("ok"):
            _code_forward(log)
            return "already working"
    except Exception as e:  # noqa: BLE001 — any failure means ASK
        log("  %s" % str(e)[:200])
        if is_passcode_wall(e):
            # THE PASSWORD IS FINE. SaraPlus accepted it and wants an emailed
            # code typed in THIS browser. Asking for the password here had
            # Rashad type his three times on 2026-10-01 and end on "that
            # password did not work either" -- for a password that worked.
            # The one thing that clears it is the window the code goes in.
            from automations.icd_alerts import sara_signin
            ok = sara_signin.run(log=log) == 0
            _code_forward(log, force=True)
            return ("done" if ok
                    else "still needs the emailed code typed in the SaraPlus window")

    log("")
    log("  SaraPlus is not letting this computer in. If you have just set a")
    log("  new password, enter it now and it will be checked for real.")
    return "done" if _run.cmd_set_login(headless=True) == 0 \
        else "still needs a working SaraPlus password"


def _code_forward(log, force: bool = False) -> None:
    """Offer the SaraPlus code forward (code_forward) to an account SaraPlus
    asks for codes: now (`force`, the code screen was just hit) or since --
    sara_code leaves its stamp the first time it has to clear one. Not asked
    again once a forwarded code has really reached us (code_forward)."""
    try:
        from automations.icd_alerts import code_forward as CF
        from automations.icd_alerts import sara_code as SC
        if CF.already_set_up() or not (force or SC.STAMP_PATH.exists()):
            return
        from automations.icd_alerts import dialogs as ask
        log("  SaraPlus asks this account for emailed codes -- setting up the")
        log("  forward so Lucy can enter them herself.")
        log("  code forwarding: %s" % CF.walk_through(ask, log))
    except Exception as e:  # noqa: BLE001 -- never costs the sign-in step
        log("  code forwarding skipped: %s" % type(e).__name__)


def _never_sleeps(log) -> str:
    """Sleep off for good, and back ON by itself after a power cut.

    The caffeinate helper only holds while somebody is logged in -- and the
    boot job exists precisely so nobody has to be. Without the real pmset
    setting, a Mac that restarts to the login screen can sleep there, and
    one that loses power stays off (Carlos, 2026-09-30: dark from 11:01 all
    day). One password box covers both. Asked only when the answer is no.
    """
    try:
        from automations.icd_alerts import stay_awake
    except Exception:  # noqa: BLE001 — older copy, update failed
        return "not available yet"
    import platform
    if platform.system() != "Darwin":
        return "not needed on this computer"
    if stay_awake.pmset_ok() and stay_awake.powers_back_on() is not False:
        return "already done"
    log("")
    log("  This computer can still go to sleep, or stay off after a power")
    log("  cut. You will see the normal Mac password box once.")
    if stay_awake.apply_pmset():
        return "done"
    return "skipped — needs the Mac password"


def _service_cloud(log) -> str:
    """Only for the offices that sell through it, and only when it is out."""
    try:
        if not C.uses_servicecloud():
            return "not needed for this office"
    except Exception:  # noqa: BLE001
        return "not needed for this office"
    try:
        from automations.icd_alerts import box_signin
    except Exception:  # noqa: BLE001
        return "not available yet"
    log("")
    log("  Checking your My Service Cloud sign-in.")
    # LOOK BEFORE ASKING (Megan 2026-11-10): only open the authenticator
    # sign-in when the session has really gone. "Can't tell" asks, as before.
    try:
        from automations.icd_alerts import box_read
        if box_read.session_alive(log=log) is True:
            return "already working"
    except Exception:  # noqa: BLE001 -- older copy: ask, as before
        pass
    return "done" if box_signin.run(log=log) == 0 else "still needs signing in"


def _ownerville(log) -> str:
    """Only when OwnerVille has refused Lucy twice or more in a row: ask for today's
    password, save it and try it (the same box Lucy opens by herself). A lock is not a sign-in problem
    and gets its own message; a clean record needs nothing.

    NOT FOR ONE FAILED TRY (Megan 2026-12-28, Roshan's office: a My Service
    Cloud sign-out must not ask for OwnerVille too -- "it's two separate
    things"). OwnerVille hiccups every few days and Lucy signs herself back in
    within the hour, but this used to open the window for any wait at all --
    so an office here for its Box login got a second login to do."""
    try:
        from automations.icd_alerts import ov_read, run as _run
        if ov_read.held_on_lock():
            return "account LOCKED by OwnerVille -- email onboarding@ownerville.com to unlock it; nothing to type"
        if not ov_read.ov_hold_message():
            return "nothing to do"
        if not ov_read.needs_password_box():
            return "nothing to do -- Lucy signs back in by herself"
    except Exception:  # noqa: BLE001
        return "not available yet"
    log("")
    log("  OwnerVille is not letting Lucy in. Type the password you use today")
    log("  in the box that opens.")
    return "done" if _run.cmd_set_ownerville_login() == 0 \
        else "still needs signing in"


def _resume_push(log) -> str:
    """Resume pushing from this computer (Carlos 2026-10-05). Asked ONCE per
    machine; a NO is remembered, a YES gets its login and sign-in checked
    every time this runs. Nothing to install: the push walks One App at a
    time and no longer needs the Resume Helper extension (2026-10-20)."""
    try:
        from automations.icd_alerts import resume_push as RP
        from automations.icd_alerts import dialogs as ask
    except Exception:  # noqa: BLE001 — older copy, update failed
        return "not available yet"
    rows = C.enrollments()
    if not rows:
        return "not needed for this office"
    if not RP.push_record():
        if all(r.get("push_resumes") is False for r in rows):
            return "not wanted"
        try:
            yes = ask.choose(
                "Do you want Lucy to push your resumes (send applicants to "
                "the AI call list) from this computer?\n\nIf yes, she needs "
                "your office's Lucy Resume login for AppStream.",
                ["Yes, push my resumes from this computer", "No"]
            ).startswith("Yes")
        except ask.Cancelled:
            return "skipped"
        for r in rows:
            r["push_resumes"] = yes if r is rows[0] else False
            C.add_enrollment(r)
        if not yes:
            return "not wanted"
    saved = C.appstream_creds()
    if saved:
        # A SAVED LOGIN THAT FAILS DOES NOT GET TO STAY (Ryan McSpadden,
        # 2026-12-07): his own username went in on a first run, before his
        # standard login existed, and from then on every run signed in as it
        # and failed. A saved login that is not the standard one is checked,
        # and on failure the standard one gets its turn.
        swap = _replace_failing_login(rows, saved, log)
        if swap == "done":
            return "done"
        if swap == "both failed":
            RP.report_setup_failure("neither the saved AppStream login (%s) "
                                    "nor the office's standard Lucy ECO login "
                                    "signed in" % saved["username"],
                                    getattr(RP, "LAST_SIGNIN_PAGE", ""), log=log)
            return "still needs signing in"
    if not C.appstream_creds():
        # THE STANDARD LOGIN FIRST (Megan 2026-11-06): every office's AppStream
        # admin is made BEFORE enrollment as 'Lucy ECO <Owner>' / LucyECO<First>
        # / <First>123! (appstream_admins), so this machine can derive it from
        # the owner's name and prove it — nobody has to type it. Only when that
        # sign-in fails does it fall back to asking.
        std = _standard_appstream_login(rows, log)
        if std == "done":
            return "done"
    if not C.appstream_creds():
        try:
            # The office's own LUCY RESUME login, not the owner's (Megan's
            # recap, 2026-10-20): see ask_for_appstream in dist/setup.py.
            user = ask.text("Your office's Lucy Resume login for AppStream "
                            "(the one the reporting team gave you -- not "
                            "your own). Username, typed exactly, spaces "
                            "and all:").strip()
            pwd = ask.password("Lucy Resume password:")
        except ask.Cancelled:
            return "skipped — needs your AppStream login"
        if not (user and pwd):
            return "skipped — needs your AppStream login"
        C.save_appstream_creds(user, pwd)
    log("")
    log("  Checking your AppStream sign-in (about a minute).")
    try:
        rc = RP.check_login(log=log)
    except Exception as e:  # noqa: BLE001 — said in full, and sent to us
        return _resume_push_crashed(RP, "signing in to AppStream", e, log)
    if rc == RP.NO_CHROME:
        RP.report_setup_failure("Lucy's Chrome would not open on this "
                                "computer, so the AppStream login was never "
                                "tried", log=log)
        return "still needs Lucy's Chrome to open"
    if rc != 0:
        RP.report_setup_failure("Lucy could not confirm the AppStream office "
                                "page after signing in (page details in the "
                                "thread)",
                                getattr(RP, "LAST_SIGNIN_PAGE", ""), log=log)
        return "still needs signing in"
    return "done"


def _eco_login(owner: str):
    """{'username','password'} of the office's standard 'Lucy ECO' login, or
    None. The same rule as appstream_provision.eco_login, kept HERE because
    that module is Hub-only and never reaches an office: importing it is what
    made the standard login quietly 'not available' on every office machine
    until 2026-12-07 (Ryan McSpadden)."""
    import re
    import unicodedata
    name = unicodedata.normalize("NFKD", owner or "")
    name = " ".join("".join(c for c in name
                            if not unicodedata.combining(c)).split())
    first = re.sub(r"[^A-Za-z]", "", name.split()[0]) if name else ""
    if not first:
        return None
    first = first[:1].upper() + first[1:]
    return {"username": "LucyECO" + first, "password": first + "123!"}


def _standard_appstream_login(rows, log) -> str:
    """Try the office's standard 'Lucy ECO' login (derived from the owner's
    name). 'done' = saved and signed in; anything else = not usable, and the
    creds file is left EMPTY so the caller asks instead."""
    try:
        from automations.icd_alerts import resume_push as RP
    except Exception:  # noqa: BLE001 — older copy
        return "not available"
    owner = next((str(r.get("owner") or "").strip() for r in rows
                  if r.get("owner")), "")
    if not owner:
        return "no owner on record"
    login = _eco_login(owner)
    if not login:
        return "owner name unusable"
    log("")
    log("  Trying the office's standard AppStream login (%s) — about a minute."
        % login["username"])
    C.save_appstream_creds(login["username"], login["password"])
    try:
        rc = RP.check_login(log=log)
    except Exception as e:  # noqa: BLE001
        rc = -1
        log("  could not check it: %s" % _short_reason(e))
    if rc == 0:
        log("  AppStream login works.")
        return "done"
    # not ours to keep: a wrong saved login would make every push 'still
    # needs signing in' forever
    try:
        C.AS_CREDS_PATH.unlink()
    except OSError:
        pass
    log("  the standard login did not sign in (it may not be created yet) — "
        "asking instead.")
    return "failed"


def _replace_failing_login(rows, saved, log) -> str:
    """A saved AppStream login that is NOT the office's standard one: check
    it, and if it fails, try the standard one.
    'keep'        = it is the standard one (or there is none): the normal
                    check below handles it
    'done'        = one of them signed in, and that one is saved
    'both failed' = neither did; the saved one is put back as it was."""
    try:
        from automations.icd_alerts import resume_push as RP
    except Exception:  # noqa: BLE001 — older copy
        return "keep"
    owner = next((str(r.get("owner") or "").strip() for r in rows
                  if r.get("owner")), "")
    std = _eco_login(owner)
    if not std or saved.get("username") == std["username"]:
        return "keep"
    log("")
    log("  Checking the saved AppStream login (%s) — about a minute."
        % saved["username"])
    try:
        rc = RP.check_login(log=log)
    except Exception as e:  # noqa: BLE001
        rc = -1
        log("  could not check it: %s" % _short_reason(e))
    if rc == 0:
        log("  AppStream login works.")
        return "done"
    if rc == RP.NO_CHROME:
        return "keep"   # nothing was tried; the check below says so
    log("  the saved login did not sign in — trying the office's standard one.")
    if _standard_appstream_login(rows, log) == "done":
        return "done"
    C.save_appstream_creds(saved["username"], saved["password"])
    return "both failed"


def _resume_push_crashed(RP, step: str, e: BaseException, log) -> str:
    """Say what really happened, and send it to us.

    "failed (Error)" was all Drew's screen said on 2026-10-06 -- the reason
    was in the exception's message, which nobody printed and nobody sent.
    """
    import traceback
    reason, hint = RP.explain_failure(e)
    log("")
    log("  Resume pushing stopped while %s:" % step)
    for line in (str(e).strip() or type(e).__name__).splitlines()[:12]:
        log("    " + line)
    if hint:
        log("  " + hint)
    RP.report_setup_failure("%s (while %s)" % (reason, step),
                            traceback.format_exc(), log=log)
    return "failed — %s" % reason


def _short_reason(e: BaseException) -> str:
    """The first line of what went wrong, not just its class name."""
    first = (str(e).strip().splitlines() or [""])[0].strip()
    return "%s: %s" % (type(e).__name__, first[:120]) if first \
        else type(e).__name__


def _service_cloud_deferred(log) -> str:
    """`--skip-box`: leave My Service Cloud for later, on purpose. Carlos's
    authenticator stopped matching the account (2026-10-20, "The One-Time
    Password was incorrect" on a code that is right) and the account side has
    to fix that; waiting on it would have held up resume pushing, which needs
    nothing from Service Cloud. Worded so the summary does not count it as
    something still owed -- the Box sweeps keep filing their own fault."""
    log("")
    log("  Box sales sign-in left for later (--skip-box). The Box sales read")
    log("  keeps asking for it on its own; run this again without the flag")
    log("  once the account's authenticator works.")
    return "left for later on purpose (--skip-box)"


def _leader_in_calendar(log) -> str:
    """Raf's trainer-calendar audit cannot say WHO ran an interview until the
    office records a leader against it, and that is one box on an admin page
    they would otherwise never open (Megan, 2026-11-23). Checks hidden first,
    so an office that already ticked it sees nothing."""
    from automations.icd_alerts import leader_in_calendar as LIC
    return LIC.run(log)


def _onboarding_board(log) -> str:
    """Set this machine up to run its own onboarding board, if it does onboarding.

    ONLY FOR AN OFFICE THAT HAS TAKEN IT ON. Megan, 2026-11-13, on George's
    install summary: "the main eco installer shouldn't ask for blue ink -
    that's for a sterling/bg enrollment anyways". A Sterling login on file is
    what says this office does onboarding, so an office that does not is never
    asked any of it and sees one skipped line.

    IT IS HERE AND NOT ONLY A SECOND LINK because this file is the only link
    an office is ever sent, and a step the installer never offers is a step
    that will not be tested on Raf's machine and will not reach anybody else
    ([[project_eco_onboarding_pilot]]). The sub-installer prints its own
    steps; this folds them into one word for the summary below.

    IT SWITCHES NOTHING ON. `onboarding_setup` leaves the hourly run off, and
    says so ([[feedback_onboarding_nothing_live_till_built]]).
    """
    try:
        if not C.sterling_creds():
            return "not needed for this office"
    except Exception:  # noqa: BLE001
        return "not needed for this office"
    try:
        from automations.icd_alerts import onboarding_setup as OS
    except Exception:  # noqa: BLE001 — older copy, update failed
        return "not available yet"
    return "done" if OS.run(log=log) == 0 \
        else "some of it still needs doing (see above)"


# AppStream's two checks. Both open a window, and neither has anything to do
# with a My Service Cloud sign-out.
_APPSTREAM_STEPS = ("Resume pushing", "Leader In Calendar")
_BOX_WAS_FINE = ("already working", "not needed", "not available",
                 "left for later")


def _only_here_for_box(results) -> bool:
    """This run had to open the My Service Cloud sign-in, on a computer whose
    AppStream login is already saved -- so a person came for that ONE login.

    Megan 2026-12-28: one sign-out, one pop-up. Roshan's office runs this link
    for every Box sign-out, and each time it also opened Lucy's Chrome for
    AppStream (11/25, 12/28) and ended on "something above still needs doing".
    A first install has no AppStream login saved yet and still gets every
    step; so does any run where Box was fine."""
    said = dict(results).get("Box sales sign-in")
    if said is None or said.startswith(_BOX_WAS_FINE):
        return False
    try:
        return bool(C.appstream_creds())
    except Exception:  # noqa: BLE001 -- unsure: do every step, as before
        return False


def run(log=print, skip_box: bool = False) -> int:
    log("")
    log("  Getting this computer fully set up. Anything already done is")
    log("  skipped — it is safe to run this whenever you like.")
    log("")

    steps: List = [("Latest version", _update),
                   ("Starts on its own", _boot_job),
                   ("Never sleeps", _never_sleeps),
                   ("SaraPlus sign-in", _saraplus),
                   ("Box sales sign-in",
                    _service_cloud_deferred if skip_box else _service_cloud),
                   ("OwnerVille sign-in", _ownerville),
                   ("Resume pushing", _resume_push),
                   ("Leader In Calendar", _leader_in_calendar),
                   ("Onboarding board", _onboarding_board)]
    # NOT HERE: Blue Ink and the onboarding-documents question. Both belong
    # to the Sterling / background-check enrolment (`sterling_setup`), which
    # an office runs when it takes on onboarding -- not to the main ECO
    # install, where every new owner saw "not available yet" for two things
    # they were never asked to have (Megan, 2026-11-13, on George's install
    # summary: "the main eco installer shouldn't ask for blue ink"; "this
    # should also only be on the sterling installer right now").
    results = []
    for name, fn in steps:
        if name in _APPSTREAM_STEPS and _only_here_for_box(results):
            results.append((name, "left alone this time"))
            continue
        try:
            results.append((name, fn(log)))
        except Exception as e:  # noqa: BLE001 — ONE STEP MUST NOT COST THE
            # OTHERS. A machine that needs two things fixed and gets one
            # would look fixed, and the second would be found the slow way.
            # THE MESSAGE, NOT JUST THE CLASS: "failed (Error)" told nobody
            # anything (Drew, 2026-10-06).
            log("")
            log("  %s stopped: %s" % (name, str(e).strip() or type(e).__name__))
            results.append((name, "failed — %s" % _short_reason(e)))

    log("")
    log("  " + "-" * 44)
    for name, said in results:
        log("  %-22s %s" % (name, said))
    log("  " + "-" * 44)
    log("")
    if any("needs" in s or "skipped" in s or "failed" in s
           for _n, s in results):
        log("  Something above still needs doing — run this again when you")
        log("  can, or send the reporting team this screen.")
        return 1
    log("  All set. Nothing else to do.")
    return 0


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        description="Get this computer fully set up for Lucy ECO.")
    ap.add_argument("--skip-box", action="store_true",
                    help="leave the My Service Cloud sign-in for later and "
                         "carry on with resume pushing (the Box sweeps keep "
                         "asking for the sign-in on their own)")
    args = ap.parse_args(argv)
    return run(skip_box=args.skip_box)


if __name__ == "__main__":
    sys.exit(main())
