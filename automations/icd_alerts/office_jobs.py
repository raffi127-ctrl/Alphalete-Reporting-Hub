"""Do the work an office admin asked for, on this office's own computer.

The office admin page (automations/office_admin) lets one admin per office
press a button; Lucy 1 turns the press into a job on the relay's 'Office
Jobs' tab for THIS office, and this asks for it and does it -- with this
office's own logins, which live here and nowhere else.

    Lucy 1  -> relay   "bgc_send for office X: these people"  (admin key)
    here    -> relay   "any jobs for me?"                     (office key)
            <- relay   this office's jobs only, each handed out ONCE
    here    -> relay   "sent" / "dry_run" / "error" / ...     (office key)

KINDS
  bgc_send -- sign in to the office's Sterling account and send each person
              a background-check e-invite (sterling_send.py).
  charter_bg -- each Spectrum rep's PASSED Sterling report onto their Charter
              "Background Check" row in OwnerVille (charter_uploads.bg_job).
  bg_services -- open each still-pending background check in Sterling and
              say which searches inside it are at Review / Unperformable
              (sterling_status.py). Read-only.
  apex_week -- new starts into Apex for one week (apex_new_starts.eco_run).
  apex_status -- the Status cell Apex shows for each name. Read-only.
              The job says WHICH WEEK; who is in it is read here.
  zoho_signin / social_check / social_post -- online presence: this office's
              own Zoho (social_post.py).
  onboarding_switch -- arm/disarm THIS computer's onboarding board
              (icd_onboarding/eco_job). Admin key only, and dry only reports.
  chrome_state -- is this box's Chrome answering, and how many pages has it?
              Read-only; launches nothing, because a probe that starts a
              browser cannot say whether one was already running.
  onboarding_pass -- run the board steps this box is armed for, NOW, and
              answer with what each one did. The only way to prove from the
              Hub that a step works here: a pass writes cells and nothing
              else, so one that had nothing to write is indistinguishable
              from one that never ran. Dry reads for real and writes nothing.

A JOB IS NEVER DONE TWICE. The relay hands a job out once; this computer
answers it once. If the work cannot START (another browser has Lucy's
profile), it is handed back as 'deferred' -- untouched, so it is safe to
retry. Once sending has begun, whatever happens is answered as a result,
never deferred: a second run would send people a second invite.

THE MODE IS SET ON OUR SIDE (office_admin/config.OFFICES bgc_mode): "dry"
signs in and reports who it WOULD invite, sends nothing.

    python -m automations.icd_alerts.office_jobs      # one check, now
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import time
from typing import Dict, List, Optional

from automations.icd_alerts import config as C

# Admins press a button and wait for it, so ask often -- but the answer is
# almost always "nothing", which the relay gives without taking its lock.
ASK_EVERY_MINUTES = 3
IDLE_ASK_MINUTES = 30     # nothing set up here yet: still reachable for a first sign-in
HOURS = (7, 22)

_STATE = C.APP_DIR / "office-jobs.json"

# THE RELEASE THIS PROCESS LOADED, read once as the module is imported. Later
# reads answer for the disk, which a self-update changes under a process that
# goes on running the old code; this is the only value that answers for the
# code actually executing.
try:
    from automations.icd_alerts import selfupdate as _SU_AT_IMPORT
    _RELEASE_AT_IMPORT = _SU_AT_IMPORT.applied_release() or ""
except Exception:          # noqa: BLE001 -- never worth failing an import over
    _RELEASE_AT_IMPORT = ""

# A whole six-step pass on an office Mac: the OwnerVille read alone has
# taken 275 s there. Generous, because killing a pass half way through a
# live write is worse than waiting.
#
# BUT IT MUST BE UNDER THE TICK'S CEILING, which is the bug this number had
# until 2026-12-03. An on-demand pass runs BLOCKING, inside the agent tick, and
# `watchdog.arm_hard_ceiling` ends that tick at HARD_CEILING_SECONDS (20 min)
# with `os._exit` after SIGKILLing every child. At 1800 s this timeout could
# never fire: a pass between 20 and 30 minutes was killed by the ceiling first,
# so the `except` below never ran, the job was never answered, and the
# `finally` that drops the board lock never ran either -- leaving the lock held
# until it went stale, which blocks the SCHEDULED pass as well. From the Hub it
# looked like a box that took a job and went quiet (Raf's box, 2026-12-03).
#
# So it is kept a clear margin under the ceiling: the pass is stopped by its
# OWN timeout, which answers the job and releases the lock, rather than by the
# ceiling, which does neither.
# THIRTEEN, measured, not chosen. The seed on an office with TWO funnels
# reads each funnel's Retention Report and, since it survives the first
# funnel's page being closed under it, relaunches the board's Chrome in the
# middle -- a cold start on an empty profile. On Raf's box, 2026-12-05, the
# first clean run took ELEVEN minutes end to end and the next one was stopped
# at ten with the work still going. Ten was never a measurement; it was the
# budget before the step could finish at all.
#
# Thirteen still leaves PASS_TIMEOUT_MARGIN_S under the tick's hard ceiling,
# which a test asserts rather than trusts.
PASS_TIMEOUT_S = 13 * 60

# THE MARGIN that keeps the above true, asserted by a test rather than trusted.
# The rest of a tick (the update check, both close-outs, the other job kinds)
# has to fit in what is left.
PASS_TIMEOUT_MARGIN_S = 5 * 60

# HOW LONG NEW STARTS -> APEX KEEPS HANDING ITSELF BACK while something else is
# on this office's AppStream (the board lock). Raf's box, 2026-12-10 14:17: the
# job ran beside the scheduled board pass, each one quit the board's Chrome so
# it would "have it to itself", and both died -- nobody added. So the job takes
# its turn instead: handed back 'deferred', the relay queues it again and the
# next ask (3 minutes) tries again. The push holds the lock about 25 minutes
# in every 30 and the board pass runs half-hourly, so a turn comes round well
# inside this; past it the job is answered, never left bouncing all night.
# Longer than APEX_RUN_MAX_S, always: a job that gives up while a
# legitimate run is still typing reports a failure that is not one.
APEX_WAIT_MAX_S = 130 * 60

# A JOB THAT ANSWERS FOR ITSELF. `work` returns this for new starts -> Apex,
# which runs detached and sends its own answer (`eco_run --answer-job`), so
# `run_once` must not send one on its behalf.
ANSWERS_ITSELF = "answers_itself"

# Where the detached Apex run writes what it did, beside the board pass's log.
APEX_LOG = C.APP_DIR / "apex-job.log"

# HOW LONG THE DETACHED APEX RUN MAY GO before it stops and answers. Not the
# pass's 13 minutes: nothing waits on it now (the agent's tick moved on), and
# a live week fills every ready person in Apex one at a time. Past this it
# answers "stopped -- check Apex before pressing again" and frees the lock.
# 2026-12-14: raised from 40. The first run that actually walked people was
# stopped by this ceiling rather than by a fault -- every earlier one died in
# ~25 minutes because each person bailed at a stuck page, so 40 had never
# been reached by a run that was working. A week of 26 at a minute or two
# each does not fit in 40 minutes, and being stopped midway is the worst
# ending: some records exist, some do not, and nobody knows which without
# looking.
APEX_RUN_MAX_S = 110 * 60


def _apex_run_alive(rec, now: Optional[float] = None) -> str:
    """Who is still typing into Apex here, or '' when nobody is.

    `rec` is what the agent wrote when it started the last run: its pid, its
    job and when. A run older than its own ceiling (APEX_RUN_MAX_S, plus a
    margin) is over whatever the pid says -- a recycled pid must not hold Apex
    forever. On a Mac or Linux a pid that is gone is over too. Windows is
    answered by the clock alone: `os.kill(pid, 0)` there is not a question,
    it ends the process.
    """
    if not isinstance(rec, dict):
        return ""
    try:
        pid = int(rec.get("pid") or 0)
        at = float(rec.get("at") or 0)
    except (TypeError, ValueError):
        return ""
    now = time.time() if now is None else now
    if not pid or now - at > APEX_RUN_MAX_S + 120:
        return ""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return ""
        except Exception:       # noqa: BLE001 -- unknowable counts as running
            pass
    return "the Apex press started at %s" % time.strftime(
        "%H:%M", time.localtime(at))

# WHICH LINES OF A FAILED PASS'S OWN LOG COME BACK WITH IT.
#
# A STEP ERROR WITHOUT THE PASS'S LOG is how this board cost four releases of
# guessing. Every answer carried one line -- "Target page, context or browser
# has been closed" -- while the lines that say WHICH browser, whether it was
# started fresh, and which Chrome processes were alive sat in the subprocess's
# stdout and were thrown away. Same lesson as `eco_steps._trace`: a message is
# not a diagnosis, and the frames were there the whole time.
#
# Attached only when a step failed, and only these lines, so a clean pass
# still answers in a few hundred bytes instead of pushing a whole log through
# a Google Sheet row.
BROWSER_LOG_WORDS = (
    "board's own Chrome", "SAME CHROME", "CHROME WAS RESTARTED",
    "chrome pids", "page closed", "context pages", "browser connected",
    "signed in", "sign-in", "AppStream", "ApplicantStream session",
    "no longer usable", "attach", "dropped", "board's page", "switcher x",
)
BROWSER_LOG_LINES = 26


def browser_lines(stdout: str) -> List[str]:
    """The lines of a failed pass's own log that explain a browser failure.

    TWO RULES, NOT ONE, and the second is the one that was missing. A line
    that NAMES something (`BROWSER_LOG_WORDS`) is kept. And a line INDENTED
    UNDER a kept line that ends in a colon is kept too, because that is the
    shape this code hands a dump over in: a header saying what follows, then
    the measurements.

    `resume_push.describe_page` is exactly that shape -- "What her Chrome
    showed:" and then the url, the `#searchMC` count, whether there was a
    Cloudflare frame, how many session cookies there were, the opening text.
    Not one of those lines carries a keyword. So the keyword filter alone
    brought back the header that PROMISES the diagnosis and threw the
    diagnosis itself away, and a sign-in that would not take on Raf's box
    answered "signing in again did not take" with nothing after it
    (2026-12-07). Same lesson as the comment above this one, one layer in.
    """
    out: List[str] = []
    under: Optional[int] = None     # indent of the header we are inside
    for raw in (stdout or "").splitlines():
        if not raw.strip():
            under = None
            continue
        indent = len(raw) - len(raw.lstrip())
        if under is not None and indent > under:
            out.append(raw.strip())
            continue
        under = None
        if any(w in raw for w in BROWSER_LOG_WORDS):
            out.append(raw.strip())
            if raw.rstrip().endswith(":"):
                under = indent
    return out[-BROWSER_LOG_LINES:]

# AN ON-DEMAND PASS NO LONGER WAITS: it refuses at once and names who holds
# the office's AppStream account. It used to wait up to six minutes, bounded
# precisely because the wait blocks the agent's job loop and every other
# office job on the box queues behind it. On the busiest pushing machine the
# push holds that lock most of the afternoon, so the wait achieved nothing
# and cost the box its whole job lane for the duration.
#
# KEPT AS NAMES, both zero, because the agent on an office box is older than
# this change for as long as it takes a release to land, and a test or a
# reader that looks for them should find the answer rather than an
# AttributeError.
WAIT_FOR_CHROME_S = 0
WAIT_POLL_S = 0


def browser_state(port: int) -> Dict:
    """Whether a browser is answering on `port`, and what it has open.

    READ-ONLY AND OPENS NOTHING: it asks the debugging port, and never
    launches a browser, because a probe that starts one cannot say whether one
    was running.

    TAKES THE PORT because an ECO box runs two browsers since 2026-12-03 --
    the resume push's and the onboarding board's
    (`icd_onboarding.board_chrome`) -- and for three days every reading of
    "this box's Chrome" meant whichever one the reader assumed.
    """
    # IMPORTED IN HERE, not at the top: `resume_push` pulls in a browser
    # driver, and this module is imported on every relay tick.
    from automations.icd_alerts import resume_push as RP
    got: Dict = {"port": port, "alive": bool(RP._port_alive(port))}
    got["pages"] = int(RP._page_count(port)) if got["alive"] else 0
    # THE URLS, because "1 page open" does not say WHICH page. The attach
    # takes ctx.pages[0] and closes the rest, so a single page that is not
    # ApplicantStream is a different problem from no page at all -- and the
    # step that failed died ON that page, with Chrome still answering.
    if got["alive"]:
        import json as _json
        import urllib.request as _ur
        with _ur.urlopen("http://127.0.0.1:%d/json/list" % port,
                         timeout=5) as r:
            tabs = _json.loads(r.read())
        got["urls"] = [str(t.get("url") or "")[:120]
                       for t in tabs if t.get("type") == "page"]
    return got


def attach_probe() -> Dict:
    """Does ATTACHING to this box's Chrome survive its first call?

    A measurement, not a theory. The seed and the no-shows walk both die on
    their first read with

        TargetClosedError / "browser connected=False contexts=0"

    on a Chrome a read-only probe shows alive, on the right page, signed in.
    Seven explanations have been wrong, and every one of them was about what
    OUR code does around the attach. Nobody has yet measured the attach
    itself -- and there is already a note on the other side of it: `_trim_tabs`
    exists because on this same machine on 2026-11-30 `connect_over_cdp` hung
    180 seconds nine times, "ws connected, then nothing", and every crash quit
    Chrome.

    So this does the attach and nothing else, and times each step: connect,
    then a plain evaluate, then a title, then the exact locator count the seed
    dies on. Whichever one stops answering IS the diagnosis, and the ones
    before it rule out everything earlier in the chain.

    THE BOARD'S OWN BROWSER, not the push's, since 2026-12-03. The step moved
    to its own Chrome (`icd_onboarding.board_chrome`) and a probe left on the
    push's port would answer confidently about a browser the step never
    touches -- a measurement with somebody else's subject.

    NOT PART OF THE DEFAULT PROBE. It is behind `{"attach": true}` in the
    payload because, unlike reading the port over HTTP, this really does take
    control of the browser. The hourly seed already does exactly this;
    running it on purpose adds no risk the box is not already carrying, but
    it is not something to do by accident.
    """
    out: Dict = {}
    t0 = time.monotonic()
    try:
        from automations.icd_onboarding import board_chrome as BC
        try:
            from patchright.sync_api import sync_playwright
        except ImportError:         # noqa: F401 -- a box without patchright
            from playwright.sync_api import sync_playwright
        if not BC.running():
            return {"error": "the board's own Chrome is not answering on "
                             "port %d, so there was nothing to attach to"
                             % BC.PORT}
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(
                "http://127.0.0.1:%d" % BC.PORT)
            out["connect_s"] = round(time.monotonic() - t0, 1)
            out["connected"] = bool(browser.is_connected())
            out["contexts"] = len(browser.contexts)
            ctx = browser.contexts[0] if browser.contexts else None
            out["pages"] = len(ctx.pages) if ctx is not None else 0
            page = ctx.pages[0] if (ctx is not None and ctx.pages) else None
            if page is None:
                out["note"] = ("attached, but Chrome had no page to ask "
                               "anything of")
                return out
            out["url"] = (page.url or "")[:120]
            # IN THIS ORDER, cheapest first. `evaluate` needs only the page's
            # own JS; `title` needs the frame; the locator is the exact call
            # the seed dies on. The first one that fails says how far the
            # attach got.
            steps = (("evaluate", lambda: page.evaluate("1+1")),
                     ("title", lambda: page.title()),
                     ("searchMC_count", lambda: page.locator("#searchMC").count()))
            for name, call in steps:
                t = time.monotonic()
                try:
                    got = call()
                except Exception as e:  # noqa: BLE001 -- the answer, not a fault
                    rec = {"ok": False, "s": round(time.monotonic() - t, 1),
                           "error": "%s: %s" % (type(e).__name__, str(e)[:120])}
                    try:
                        rec["still_connected"] = bool(browser.is_connected())
                    except Exception:   # noqa: BLE001
                        rec["still_connected"] = "unreadable"
                    out[name] = rec
                    break
                out[name] = {"ok": True, "s": round(time.monotonic() - t, 1),
                             "got": str(got)[:60]}
    except Exception as e:  # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        out["failed_after_s"] = round(time.monotonic() - t0, 1)
    return out


def connect_probe() -> Dict:
    """The same three calls, but reached the way a STEP reaches them.

    A CONTROLLED COMPARISON, which is the only thing this symptom has not had.
    `attach_probe` connects over CDP itself and runs evaluate, title and the
    seed's own `#searchMC` count -- all fine on Raf's box, in the same minute
    that the no-shows walk died on that exact locator. The steps do not
    connect that way: they go through `resume_push._connect`, which also
    trims tabs, closes every page but the first, and -- with background=True
    and no focus guard, which is precisely the office path -- calls
    `minimize()`.

    `minimize` opens a raw CDP session on the page and asks Chrome to put the
    window in the Dock, and its exceptions are SWALLOWED ("a visible window is
    not a failure"). So if that is what takes the page down, nothing has ever
    said so.

    This runs the attach exactly as a step does and reports after each stage,
    so the two probes differ in one thing. Nine explanations have been offered
    for this symptom; this one is a measurement, not a tenth.

    ON THE BOARD'S OWN BROWSER since 2026-12-03, for the same reason
    `attach_probe` moved: a step's path is what this is supposed to copy, and
    the step's path is `board_chrome.connect`.
    """
    out: Dict = {}
    try:
        from automations.icd_onboarding import board_chrome as BC
        try:
            from patchright.sync_api import sync_playwright
        except ImportError:         # noqa: F401
            from playwright.sync_api import sync_playwright
        if not BC.running():
            return {"error": "the board's own Chrome is not answering on "
                             "port %d" % BC.PORT}
        with sync_playwright() as p:
            t = time.monotonic()
            browser, ctx, page = BC.connect(p)
            out["connect_s"] = round(time.monotonic() - t, 1)
            if page is None:
                out["note"] = "the attach gave back no page at all"
                return out
            for name, call in (("after_connect_connected",
                                lambda: browser.is_connected()),
                               ("after_connect_closed", lambda: page.is_closed()),
                               ("evaluate", lambda: page.evaluate("1+1")),
                               ("title", lambda: page.title()),
                               ("searchMC_count",
                                lambda: page.locator("#searchMC").count())):
                t = time.monotonic()
                try:
                    out[name] = {"ok": True, "s": round(time.monotonic() - t, 1),
                                 "got": str(call())[:60]}
                except Exception as e:  # noqa: BLE001 -- the answer
                    out[name] = {"ok": False,
                                 "s": round(time.monotonic() - t, 1),
                                 "error": "%s: %s" % (type(e).__name__,
                                                      str(e)[:120])}
                    break
            # AND WHETHER MINIMIZE IS THE ONE, asked directly rather than
            # inferred: it is the only thing `_connect` does on this path that
            # the working probe does not.
            try:
                RP.minimize(ctx, page)
                out["minimize_raised"] = False
            except Exception as e:      # noqa: BLE001
                out["minimize_raised"] = "%s: %s" % (type(e).__name__,
                                                     str(e)[:120])
            try:
                out["after_minimize_count"] = page.locator("#searchMC").count()
            except Exception as e:      # noqa: BLE001
                out["after_minimize_count"] = "%s: %s" % (type(e).__name__,
                                                          str(e)[:120])
            # THE STAGE THE FIRST TWO PROBES BOTH SKIPPED: opening a page.
            #
            # `_connect` registers `ctx.on("page", lambda pg: minimize(ctx, pg))`
            # on this path, so a NEW TAB makes Playwright call `minimize` from
            # inside its own event callback -- sync CDP calls driven from the
            # driver's loop, which is the family the earlier "Playwright Sync
            # API inside the asyncio loop" came from. Both probes registered
            # that handler and neither ever opened a tab, so neither fired it.
            #
            # AND THAT IS WHERE THE STEPS DIE. The seed reads the Retention
            # Report fine -- 92 scheduled, 55 showed up -- and falls over at
            # the training-calendar walk, which opens a tab per day; the
            # no-shows walk is that same seven-page walk and nothing else.
            try:
                extra = ctx.new_page()
                out["opened_a_tab"] = True
                try:
                    out["count_after_a_tab"] = page.locator("#searchMC").count()
                except Exception as e:  # noqa: BLE001 -- THE answer, if it is
                    out["count_after_a_tab"] = "%s: %s" % (type(e).__name__,
                                                           str(e)[:120])
                try:
                    extra.close()
                except Exception:       # noqa: BLE001
                    pass
            except Exception as e:      # noqa: BLE001
                out["opened_a_tab"] = "%s: %s" % (type(e).__name__,
                                                  str(e)[:120])
    except Exception as e:              # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    return out


def setup_state() -> Dict:
    """What this box still needs before its remaining board steps can run.

    BOOLEANS AND ONE ADDRESS, never a credential. The point is to answer
    "is a trip to that Mac going to fix this?" from here, because the two
    steps left on Raf's box -- Blue Ink and Contact Added -- both need a
    person AT the machine, and finding out WHICH files are missing after
    walking over is a wasted trip.

    Every lookup is its own try: an older copy of the agent, or a module that
    does not ship, must leave the rest of the answer readable.
    """
    out: Dict = {}
    try:
        from automations.icd_alerts import blueink_setup as BS
        out["blueink_login"] = bool(BS.have_login())
        out["blueink_key"] = bool(BS.have_key())
    except Exception as e:      # noqa: BLE001
        out["blueink"] = "cannot say (%s)" % type(e).__name__
    try:
        from automations.icd_alerts import onboarding_setup as OS
        out["reception_email"] = OS.reception_email() or ""
    except Exception as e:      # noqa: BLE001
        out["reception_email"] = "cannot say (%s)" % type(e).__name__
    try:
        from automations.fiber_owners_distro import contacts_write as CW
        out["google_oauth_client"] = bool(CW.OAUTH_CLIENT_PATH.exists())
        out["google_oauth_client_path"] = str(CW.OAUTH_CLIENT_PATH)
    except Exception:           # noqa: BLE001 -- does not ship to every box
        out["google_oauth_client"] = "not on this box"
    try:
        from automations.second_round_contacts import contacts as K
        acct = out.get("reception_email") or ""
        out["contacts_token"] = bool(acct and K.has_token(acct))
    except Exception:           # noqa: BLE001
        out["contacts_token"] = "cannot say"
    return out


def install_oauth_client(payload: Dict, log=print) -> Dict:
    """Put Google's desktop OAuth client file on this box. Megan said to.

    THE ONE THING A PERSON AT THAT MAC CANNOT PROVIDE. The Contacts sign-in
    needs this file before it can even open Google's consent screen, and it
    is ours, not the office's -- `onboarding_setup` says as much, telling
    whoever is standing there to "ask the reporting team to send it to this
    computer". This is that, without the asking.

    WHAT IT IS AND IS NOT. A desktop OAuth client: a client id and secret that
    identify the APPLICATION. It grants nothing on its own -- somebody still
    has to sign in to the account in a browser and approve the permission, and
    the token that comes out of that is what reads contacts. It is not a
    password and it is not a token.

    IT DOES SIT IN THE RELAY SHEET. The job lane is a Google Sheet, so the
    payload persists in that row; the lane is admin-key-only
    (OJ_ADMIN_ONLY), and Megan authorised this transport on 2026-12-02 after
    being told that. A password or a session token still never goes this way,
    and nothing here is ever logged.

    IT REFUSES TO OVERWRITE. A file already there may be a different client
    with tokens already minted against it, and replacing it would invalidate
    them silently.
    """
    out: Dict = {}
    try:
        from automations.fiber_owners_distro import contacts_write as CW
        path = CW.OAUTH_CLIENT_PATH
    except Exception as e:      # noqa: BLE001
        return {"oauth_client": "this box has no contacts module (%s)"
                                % type(e).__name__}
    if path.exists():
        return {"oauth_client": "already on this box -- left alone"}
    import base64 as _b64
    try:
        raw = _b64.b64decode(str(payload.get("oauth_client_b64") or ""),
                             validate=True)
    except Exception:           # noqa: BLE001
        return {"oauth_client": "not readable base64 -- nothing written"}
    # THE SHAPE, before anything is written. A truncated or wrong file here
    # fails later as "invalid_client" in a browser on somebody's desk, which
    # is a long way from the cause.
    # NARROW ON PURPOSE. This was `except Exception` around an alias that did
    # not exist, so a NameError came back as "not readable JSON" about a file
    # that was perfectly good -- a broad except turning my own bug into a
    # confident wrong answer about somebody else's data.
    try:
        got = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"oauth_client": "not readable JSON -- nothing written"}
    if not isinstance(got, dict) or not ({"installed", "web"} & set(got)):
        return {"oauth_client": "not a Google OAuth client file -- nothing "
                                "written"}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        out["oauth_client"] = "written to %s" % path
        log("office jobs: saved the Google OAuth client file")
    except Exception as e:      # noqa: BLE001
        out["oauth_client"] = "could not write it (%s)" % type(e).__name__
    return out


def save_reception(payload: Dict, log=print) -> Dict:
    """Record this office's reception Gmail. Not a secret, and not a window.

    LIFTED OUT OF `open_setup` ON PURPOSE. It used to live inside it, so
    `arm --open-setup --no-prompts --reception <addr>` -- the way a box is
    PREPARED without anything appearing on the owner's screen -- carried the
    address, never saved it, and said nothing about having ignored it. The
    address and the prompts are two different jobs: one is a line in a file,
    the other is a person standing at the Mac.

    It is what `onboarding_setup._contacts` and `eco_steps.reception_account`
    read, and with it set, the Contacts sign-in has one prompt fewer and no
    longer depends on the roster -- which is a Google Sheet and so is not
    readable from an office Mac at all.
    """
    out: Dict = {}
    said = str(payload.get("reception_email") or "").strip()
    if not said:
        return out
    if "@" not in said:
        out["reception_email"] = "not an address, ignored"
        return out
    try:
        from automations.icd_alerts import config as _C
        rows = _C.enrollments()
        rec = dict(rows[0]) if rows else {}
        if rec.get("office_key"):
            rec["reception_email"] = said
            _C.add_enrollment(rec)
            out["reception_email"] = "saved"
            log("office jobs: saved this office's reception address")
        else:
            out["reception_email"] = ("this computer has no enrolment to save "
                                      "it on")
    except Exception as e:      # noqa: BLE001
        out["reception_email"] = "could not save (%s)" % type(e).__name__
    return out


def open_setup(payload: Dict, log=print) -> Dict:
    """Open the onboarding setup ON THIS MACHINE for a person to finish.

    Megan, 2026-12-02: *"just open whatever is needed on raf's eco machine and
    what account I need to login to."* Two of the four things that box still
    needs cannot be done from the Hub at all -- a Blue Ink password has to be
    typed here, and the Google contacts token is minted by a browser sign-in
    here -- so the useful thing to do from there is OPEN them and say which
    account.

    A VISIBLE WINDOW, AND THIS IS THE CASE THAT ALLOWS ONE. The rule is that
    nothing on an office computer opens anything the owner can see
    ([[feedback_eco_runs_in_background]]) -- except where a PERSON has to act
    in it, which is a sign-in box and a password prompt exactly. It is in
    `icd_alerts.visible_windows` with that reason.

    DETACHED, NOT WAITED FOR. These prompts block until somebody answers
    them. Run inside the job handler they would hold the agent's tick for as
    long as the Mac sat unattended, and every other office job on this box
    behind it. So it is started and the job answers "opened"; what happened
    is read back afterwards with the setup probe.

    The reception address is saved FIRST and without asking, because it is not
    a secret and the Hub knows it -- one less prompt for whoever is standing
    there. A password or a token is never carried here.
    """
    out: Dict = {}
    import subprocess as _sp
    import sys as _sys
    import tempfile as _tf
    # ITS OUTPUT IS KEPT, and the first version threw it away. `stderr` went
    # to DEVNULL and `opened` was set to True because Popen had not raised --
    # which is not evidence that anything appeared on anybody's screen. Megan
    # stood at Raf's Mac and said "still nothing" twice while this answered
    # "opened True" ([[feedback_green_means_delivered]]: exit 0 is not green).
    #
    # THE LIKELY REASON IS WORTH KNOWING: the agent runs under launchd, which
    # has no access to the desktop session, so a GUI dialog started from here
    # may not be able to draw at all. That is a sentence somebody can act on,
    # and it was in the output that was being discarded.
    tail = pathlib.Path(_tf.mkdtemp()) / "setup.log"
    try:
        fh = open(str(tail), "wb")
        proc = _sp.Popen(
            [_sys.executable, "-u", "-m", "automations.icd_alerts.onboarding_setup"],
            cwd=str(pathlib.Path(__file__).resolve().parents[2]),
            stdout=fh, stderr=_sp.STDOUT, stdin=_sp.DEVNULL,
            start_new_session=True)
        out["pid"] = proc.pid
        # DID IT SURVIVE ITS OWN STARTUP? A dialog that cannot draw exits at
        # once, and the difference between "waiting for a person" and "gone
        # before it drew anything" is the whole answer.
        time.sleep(3)
        gone = proc.poll()
        out["opened"] = gone is None
        if gone is not None:
            out["exited"] = gone
            try:
                said = tail.read_text(errors="replace").strip().splitlines()
            except Exception:           # noqa: BLE001
                said = []
            out["said"] = [l[:200] for l in said[-8:]]
            out["note"] = ("it started and exited at once -- nothing is "
                           "waiting on screen. The agent runs under launchd, "
                           "which cannot reach the desktop session, so this "
                           "may have to be run in Terminal on that Mac.")
        log("office jobs: onboarding setup pid %s, %s"
            % (proc.pid, "running" if gone is None else "exited %s" % gone))
    except Exception as e:              # noqa: BLE001
        out["opened"] = False
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
    return out


def _stamp(res: Dict, live: bool) -> Dict:
    """The mode and the release on every answer, wherever it leaves `work`.

    WHICH CODE ANSWERED. A box self-updates on its own tick, so a job queued a
    minute after a release is often answered by the release before it -- and
    three readings on 2026-12-02 were "the fix did not work" when the fix was
    not on the machine yet. One field, and the question stops being askable.

    It is a function rather than two lines at the end because `work` has more
    than one exit, and the first one written after this went out missed both
    of them.
    """
    # A HANDLER THAT ALREADY SET ONE KEEPS IT: the Apex refusals answer with
    # the office's own apex_mode ("off", or whatever it is set to), which is
    # the useful thing to say there and not this job's live/dry.
    res.setdefault("mode", "live" if live else "dry")
    try:
        from automations.icd_alerts import selfupdate as SU
        on_disk = SU.applied_release() or "unknown"
        res["release"] = on_disk
        # AND WHICH RELEASE ACTUALLY RAN, which is not the same question.
        # applied_release() reads a FILE. This process imported its modules
        # once, at start, and a self-update since then rewrote that file
        # without reloading a line of code -- so a job answers with the
        # release on disk while running whatever it loaded hours ago. On
        # 1/1 that cost most of a day: five pushes, each answered "release
        # .16" by a box whose log still showed .13's behaviour, and every
        # reading of "the fix did not work" was really "the fix is not in
        # this process". Same trap as 2026-12-02, one level deeper.
        if _RELEASE_AT_IMPORT and _RELEASE_AT_IMPORT != on_disk:
            res["release"] = "%s RUNNING, %s on disk -- THIS PROCESS HAS NOT " \
                             "RELOADED, so a new fix is not in it yet" % (
                                 _RELEASE_AT_IMPORT, on_disk)
    except Exception:       # noqa: BLE001 -- never worth failing a job over
        pass
    return res


def _load() -> Dict:
    try:
        return json.loads(_STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(s: Dict) -> None:
    try:
        C.app_dir()
        _STATE.write_text(json.dumps(s), encoding="utf-8")
    except Exception:  # noqa: BLE001 -- only costs an extra ask
        pass


def _has_work() -> bool:
    """A login saved on this computer that office jobs use."""
    return bool(C.sterling_creds() or (C.APP_DIR / "zoho-profile").exists()
                or (C.APP_DIR / "google-reviews-token.json").exists()
                or (pathlib.Path.home() / ".carlos-sterling" / "login.json").exists())


def due(now: Optional[dt.datetime] = None, state: Optional[Dict] = None,
        every: float = ASK_EVERY_MINUTES) -> bool:
    now = now or dt.datetime.now()
    if not (HOURS[0] <= now.hour < HOURS[1]):
        return False
    last = (state if state is not None else _load()).get("last_ask", 0)
    return (time.time() - float(last or 0)) >= every * 60


def _call(rec: Dict, extra: Dict) -> Dict:
    from automations.icd_alerts import relay as R
    body = {"office_key": rec["office_key"], "key": rec["relay_key"]}
    body.update(extra)
    raw = R._post(rec["relay_url"], json.dumps(body).encode("utf-8"))
    out = json.loads(raw)
    if not isinstance(out, dict):
        raise ValueError("relay answered %r" % (raw[:80],))
    return out


def fetch_jobs(rec: Dict) -> List[Dict]:
    out = _call(rec, {"office_jobs": True})
    # An older relay does not know the call -- that is "no jobs", not a fault.
    if not out.get("ok"):
        return []
    return list(out.get("jobs") or [])


# WHAT THE RELAY CAN ACTUALLY CARRY. A job's answer lands in one cell of the
# relay sheet, and a cell holds about 50,000 characters. `_answer_job` keeps
# up to 1500 log lines of 600 characters each -- nine hundred thousand -- so a
# week with people held back can build an answer eighteen times too big to
# store. On 2026-12-27 a clean two-hour run on 25 people came back `filled`
# with an EMPTY result: the status fit, the detail did not, and the names of
# everyone it saved were lost. A run that worked must never report nothing.
RESULT_MAX_CHARS = 40000


def _fit_to_relay(payload: Dict) -> Dict:
    """Trim the answer until the relay can store it. Verdict first, log last.

    The order matters: `status`, `added` and `needs_hand` are the answer and
    are never dropped -- only `log_tail`, which is evidence, is shortened, and
    it says how much it lost rather than going quietly short.
    """
    try:
        if len(json.dumps(payload)) <= RESULT_MAX_CHARS:
            return payload
    except (TypeError, ValueError):
        return payload
    out = dict(payload)
    tail = list(out.get("log_tail") or [])
    while tail:
        # Halve from the FRONT: the end of a run names who it finished with.
        cut = max(1, len(tail) // 2)
        dropped = len(payload.get("log_tail") or []) - (len(tail) - cut)
        tail = tail[cut:]
        out["log_tail"] = (["… %d earlier line(s) left out, too big for the "
                            "relay …" % dropped] + tail)
        try:
            if len(json.dumps(out)) <= RESULT_MAX_CHARS:
                return out
        except (TypeError, ValueError):
            break
    out["log_tail"] = ["the log did not fit in the relay; the verdict above "
                       "is the whole answer"]
    try:
        if len(json.dumps(out)) <= RESULT_MAX_CHARS:
            return out
    except (TypeError, ValueError):
        pass
    # Still too big: the people themselves are long. Keep the verdict.
    keep = {k: out[k] for k in ("status", "week_start", "counted", "mode",
                               "error", "job_id") if k in out}
    keep["added"] = list(out.get("added") or [])
    keep["truncated"] = ("the full answer did not fit in the relay -- %d held "
                         "back, read them on the board"
                         % len(out.get("needs_hand") or []))
    return keep


def send_result(rec: Dict, job_id: str, res: Dict) -> bool:
    payload = _fit_to_relay(dict(res))
    payload["job_id"] = job_id
    # Retried a few times: a lost answer leaves the admin seeing
    # "unconfirmed" for work that was actually done.
    for _ in range(3):
        try:
            if _call(rec, {"office_job_result": payload}).get("ok"):
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(5)
    return False


def _appstream_id(office_key: str) -> str:
    """This office's ApplicantStream id, from the office table.

    Read from OUR table rather than from the job, for the same reason the
    background-check flow checks the account number on the calendar: the id
    decides whose applicants get read, so it is not something the caller gets
    to say.
    """
    from automations.office_admin import config as OC
    o = OC.office(office_key)
    if not o or not o.appstream_id:
        raise RuntimeError(
            "office %r has no ApplicantStream id in office_admin.config.OFFICES"
            % office_key)
    return o.appstream_id


def work(job: Dict, office_key: str, log=print) -> Dict:
    """One job -> its result dict. Never raises."""
    kind = job.get("kind")
    live = job.get("mode") == "live"
    try:
        if kind in ("bgc_send", "drug_send"):
            # ONE WALK, TWO ORDERS. The week-3 drug test (Raf, 2026-11-24) is
            # the same Sterling bulk upload with a different Position and
            # Screening Package, so it shares this path rather than growing a
            # second copy of the sign-in, the code mail and the upload. The
            # KIND is what picks the package -- never the payload, because a
            # list posted in from outside must not be able to choose what the
            # owner is billed for.
            from automations.icd_alerts import sterling_send
            payload = job.get("payload") or {}
            package = "drug" if kind == "drug_send" else "elite"
            res = sterling_send.send_invites(list(payload.get("people") or []), live=live,
                                             office_key=office_key, log=log,
                                             location=payload.get("location") or {},
                                             package=package)
        elif kind == "charter_bg":
            # CHARTER'S BACKGROUND CHECK ROW (Megan 2026-12-07). This box holds
            # the office's Sterling login and its own OwnerVille, so the
            # report goes from one to the other here: each PASSED report is
            # downloaded, checked, and put on the rep's Charter "Background
            # Check" row. Dry finds and checks everything, uploads nothing.
            from automations.charter_uploads import bg_job
            res = bg_job.run(job.get("payload") or {}, live=live,
                             office_key=office_key, log=log)
        elif kind == "bg_services":
            # INSIDE THE ORDER (Megan 2026-12-09: "if they get marked
            # unperformable or review we need to have that as the status on
            # the OBCL"). A search can sit at REVIEW inside a Pending order
            # with no email, so the BG sync asks this box -- which holds the
            # office's Sterling login -- to open each pending order and say
            # which searches are flagged. Read-only: live and dry are the
            # same walk; the Hub decides what, if anything, gets written.
            if office_key in ("carlos", "carlos-b2batt"):
                # Carlos's Sterling is his own, apart from this package's
                # (2026-12-25): his login, his folder. Looks only.
                from carlos_sterling import status as CS
                return _stamp(CS.run_job(job.get("payload") or {}, log=log), live)
            from automations.icd_alerts import sterling_status
            res = sterling_status.run(job.get("payload") or {},
                                      office_key=office_key, log=log)
        elif kind in ("apex_week", "apex_status"):
            # apex_status IS apex_week's read-only twin: same box, same login,
            # same browser, so it takes the same board lock and the same
            # switched-on check. It only ever READS -- see eco_run.roster_status
            # -- and exists because asking "who is active?" used to mean
            # running the whole week to find out (2026-12-27).
            #
            # TWO WAYS IN, ONE OF THEM TODAY'S. The relay keeps its OWN list of
            # job kinds (OJ_KINDS in resources/icd-alerts-relay.gs) and that
            # file is pasted into Apps Script BY HAND, so a brand new kind is
            # refused -- "missing office or unknown kind" -- until somebody
            # pastes it. `status_only` in the payload rides in on apex_week,
            # which the relay has always allowed, so the read works the day it
            # ships and keeps working if the paste never happens.
            # OFF unless this office has been switched on by hand. The job
            # creates payroll records, so a machine that was never meant to run
            # it refuses rather than discovering that at the save.
            from automations.office_admin import config as OC
            o = OC.office(office_key)
            mode = (o.apex_mode if o else "off") or "off"
            if mode == "off":
                return _stamp({"status": "error", "mode": "off",
                               "error": "new starts -> Apex is not switched on "
                                        "for %s (apex_mode is off in "
                                        "office_admin.config)." % office_key},
                              live)
            # NO BLUE INK, NO APEX. Every field Apex needs -- date of birth,
            # address, city, zip -- is read out of the signed packet, so an
            # office without an account would have every person blocked with
            # "no signed Blue Ink packet", every week. Said once, here, rather
            # than discovered one person at a time (Megan, 2026-11-09).
            from automations.icd_onboarding import office_steps as OS
            if OS.uses_blueink(office_key) is False:
                return _stamp({"status": "error", "mode": mode,
                               "error": "%s has no Blue Ink account, and Apex "
                                        "needs the date of birth and address "
                                        "off the signed packet. Those two "
                                        "steps are marked n/a on this "
                                        "office's board." % office_key}, live)
            live = live and mode == "live"
            # New starts -> Apex. The job carries a DATE and nothing else: who
            # is in the week is read here, off this office's own OBCL board,
            # so a list cannot be posted in from outside.
            payload = job.get("payload") or {}
            status_only = (kind == "apex_status"
                           or bool(payload.get("status_only")))
            # TWO SHAPES OF THE SAME JOB. `preview` opens nothing and
            # saves nothing: it returns the week's names and the gender that
            # would be used, which is what the person pressing Send is shown
            # before they press it (Megan, 2026-11-24). The send that follows
            # carries their answers back in `genders`, and those win over the
            # guesser -- see run_week. Who is IN the week is still read here,
            # off this office's own board; only the gender answers come from
            # outside, and a gender cannot add or remove anybody.
            #
            # IN A PROCESS OF ITS OWN: the Apex typing takes as long as a
            # week of people takes, and the agent's tick must not wait on it.
            week_start = dt.date.fromisoformat(
                str(payload.get("week_start"))).isoformat()
            # ONE APEX RUN AT A TIME -- AND NOTHING ELSE TO WAIT FOR. Until
            # 2026.12.10.9 this job read the office's AppStream calendar, so it
            # waited its turn behind the board pass and the resume push and
            # held the board lock while it ran. It reads the OBCL board now
            # (through the relay -- `eco_run.from_the_board`), opens no
            # AppStream and no board Chrome, so neither applies: waiting would
            # only queue it behind a push that holds the lock 25 minutes in
            # every 30, and holding the lock through a week's typing would stop
            # the push for as long. What it does share is the Apex profile,
            # which opens once at a time -- so an earlier press still typing
            # hands this one back ('deferred'; the relay queues it again).
            jid = str(job.get("job_id") or "")
            st = _load()
            who = _apex_run_alive(st.get("apex_run"))
            if who:
                waits = st.setdefault("apex_waiting", {})
                now_s = time.time()
                for k in [k for k, v in waits.items()
                          if now_s - float(v or 0) > 86400]:
                    waits.pop(k, None)      # a day old: never coming back
                first = float(waits.get(jid) or now_s)
                if now_s - first < APEX_WAIT_MAX_S:
                    waits[jid] = first
                    _save(st)
                    log("office jobs: new starts -> Apex waits -- %s is still "
                        "typing; handed back, the next ask tries again" % who)
                    return _stamp({"status": "deferred", "busy": who}, live)
                waits.pop(jid, None)
                _save(st)
                return _stamp({"status": "error", "busy": True, "mode": mode,
                               "error": "new starts -> Apex waited %d minutes "
                                        "for %s to finish and it was still "
                                        "going. Nothing was opened; check "
                                        "Apex, then press again."
                                        % (APEX_WAIT_MAX_S // 60, who)}, live)
            if jid in (st.get("apex_waiting") or {}):
                st["apex_waiting"].pop(jid, None)
                _save(st)
            # STARTED THE WAY THE SCHEDULED BOARD PASS IS STARTED, and left to
            # answer for itself. Raf's box, 2026-12-10, minutes apart on release
            # .6: this job, run under the agent (`subprocess.run`), lost the
            # board's page at the very first click after the hand-over -- twice
            # -- while the scheduled pass, started detached by `eco_job._start`,
            # switched office and read the Retention Report in the same
            # browser at 14:55. On-demand passes run under the agent have died
            # the same way on that box since 12/01; the detached pass is the one
            # shape that reads AppStream there. So: its own session, nothing on
            # stdin, its log in a file, and it answers the relay itself
            # (`eco_run --answer-job`). The agent's tick does not wait for it.
            import subprocess as _sp
            import sys as _sys
            args = ["--office", str(_appstream_id(office_key)),
                    "--office-key", office_key, "--week", week_start,
                    "--genders", json.dumps(dict(payload.get("genders") or {})),
                    # THIS OFFICE'S OWN ENROLMENT ANSWERS, which this machine
                    # cannot read: `office_steps` reads that tab with gspread
                    # and an office box has no Google access, so the read
                    # raised and every person was held back for a State
                    # Working In their office HAD answered. Carried with the
                    # job by whoever asked for it (the Hub can read the tab),
                    # the same way `genders` is -- and like a gender, none of
                    # these can add or remove a person from the week.
                    "--office-settings",
                    json.dumps(dict(payload.get("office_settings") or {})),
                    "--answer-job", jid]
            # REMEMBER THE OFFICE'S ANSWERS. This box cannot read the
            # enrolment tab -- no Google access at all -- but every apex_week
            # job carries that office's State Working In, State to be taxed
            # in and rate of pay. Keeping the last set is what lets the box
            # run the same-day add on its own clock instead of waiting for a
            # Lucy to read the tab and hand the names over
            # (Megan 2026-12-30: "only supposed to be running on Raf's eco
            # machine"). An empty delivery never erases what is known.
            try:
                from automations.apex_new_starts import same_day_local as SDL
                SDL.remember(payload.get("office_settings") or {})
            except Exception as e:      # noqa: BLE001 -- never lose the job
                log("office jobs: could not remember this office's Apex "
                    "answers (%s)" % type(e).__name__)
            if status_only:
                # READ ONLY: no --live, no week to fill, nothing to save.
                args = ["--office", str(_appstream_id(office_key)),
                        "--office-key", office_key, "--week", week_start,
                        "--office-settings", "{}",
                        "--roster-status",
                        json.dumps(_names(payload.get("only"), log=log)),
                        "--answer-job", jid]
                _log_line = "apex status: reading %d name(s), saving nothing"
                log(_log_line % len(_names(payload.get("only"), log=log)))
            if live and not status_only:
                args.append("--live")   # eco_run asks apex_mode again itself
            if payload.get("preview"):
                args.append("--preview")
            # NAMED BY A PERSON, one at a time: create these rather than
            # matching whatever record a name search turns up. Apex holds
            # years of people and a name is not a person -- see drive.triage.
            # ONE PERSON, WHEN ONE PERSON IS WHAT IS MISSING -- see
            # eco_run.run_week. Filters the week; never adds to it.
            only_names = _names(payload.get("only"), log=log)
            if only_names:
                args += ["--only", json.dumps(only_names)]
            # AN ADMIN HAS LOOKED at a packet whose two pages give different
            # Socials and said the I-9's is the right one. `args`, not `cmd`
            # -- this list is built as `args` here and the wrong name cost a
            # whole run with UnboundLocalError (2026-12-18).
            ssn_ok = _names(payload.get("ssn_i9_ok"), yes_means=only_names,
                            log=log)
            if ssn_ok:
                args += ["--ssn-i9-ok", json.dumps(ssn_ok)]
            fresh = _names(payload.get("create_new"), yes_means=only_names,
                           log=log)
            if fresh:
                args += ["--create-new", json.dumps(fresh)]
            # A LOOK AT THE CREATE FORM, not a week. Saves nothing and makes
            # no record: it opens the form, describes every field, and reports
            # what blocks leaving a half-filled one. Here because the form can
            # only be seen from an office box, and asking it one question per
            # release is what made this take days.
            if payload.get("probe_create"):
                args.append("--probe-create")
            # AND A LOOK AT THE TAX TAB'S SAVE, same reason: the press can
            # only be watched from an office box. Presses Save once on one
            # person and reports every non-GET response, which is how the
            # 12/29 finding -- a valid, filled form whose Save sends NO
            # request at all -- gets a cause instead of another guess.
            taxsave = str(payload.get("probe_taxsave") or "").strip()
            if taxsave:
                args += ["--probe-taxsave", taxsave]
            # AND A LOOK AT THE ROSTER ROW ITSELF. The run reads a row that
            # says Pending and then calls the person "not on Pending": the
            # same fault that sent eleven people to by_hand on 2026-12-17.
            # Prints the cells rather than guessing the selector again.
            rrow = str(payload.get("probe_roster_row") or "").strip()
            if rrow:
                args += ["--probe-roster-row", rrow]
            # THE SAME-DAY ADD: the day they SHOWED UP. Carried by the job so the caller
            # decides it, not the box's own clock: a run that starts at 23:58
            # and a box an hour off must still mean the day that was asked
            # for. "today" is accepted and resolved on the box, for a timer
            # that fires daily and has no day to put in (2026-12-28).
            showed_up_on = str(payload.get("showed_up_on") or "").strip()
            if showed_up_on:
                args += ["--showed-up-on", showed_up_on]
            root = pathlib.Path(__file__).resolve().parents[2]
            kw: Dict = {"cwd": str(root), "stdin": _sp.DEVNULL}
            if os.name == "nt":
                kw["creationflags"] = (
                    getattr(_sp, "DETACHED_PROCESS", 0x8)
                    | getattr(_sp, "CREATE_NEW_PROCESS_GROUP", 0x200)
                    | getattr(_sp, "CREATE_NO_WINDOW", 0x8000000))
            else:
                kw["start_new_session"] = True
            try:
                logp = APEX_LOG
                logp.parent.mkdir(parents=True, exist_ok=True)
                out = open(logp, "a", encoding="utf-8")
                out.write("\n[%s] job %s, week of %s\n"
                          % (dt.datetime.now().isoformat(timespec="seconds"),
                             jid, week_start))
                out.flush()
                proc = _sp.Popen([_sys.executable, "-u", "-m",
                                  "automations.apex_new_starts.eco_run"] + args,
                                 stdout=out, stderr=_sp.STDOUT, **kw)
            except Exception as e:      # noqa: BLE001 -- answered, not raised
                return _stamp({"status": "error", "mode": mode,
                               "error": "new starts -> Apex could not start "
                                        "here (%s). Nothing was opened."
                                        % type(e).__name__}, live)
            # WHO IS TYPING, so the next press waits for it (above). No board
            # lock: this run shares nothing with the board pass or the push.
            st = _load()
            st["apex_run"] = {"pid": proc.pid, "jid": jid, "at": time.time()}
            _save(st)
            log("office jobs: new starts -> Apex started on its own (pid %s); "
                "it answers when it is done" % proc.pid)
            return _stamp({"status": ANSWERS_ITSELF, "pid": proc.pid}, live)
        elif kind == "onboarding_switch":
            # WHO RUNS THIS OFFICE'S BOARD. The switch is a marker file on
            # THIS computer and stays that way -- one source of truth, which
            # is why the Hub side defers to it (icd_onboarding/runs_itself).
            # This is only a way to REACH it: `eco_job --on` has to be typed
            # here, so without this both arming an office and UNARMING it
            # mean standing at its Mac. Those two are not equals -- if a
            # board starts writing the wrong thing at 8am, "drive over" is
            # not an off switch.
            #
            # DRY REPORTS AND CHANGES NOTHING, which is also how we ask a box
            # what it thinks it is. Admin key only (OJ_ADMIN_ONLY in the
            # relay script): an office's own key must not be able to turn its
            # board on and the Hub's off.
            # ONE STEP AT A TIME (Megan, 2026-12-01: "start on step 2 and
            # make sure it's running then we move over step 3 .. not all at
            # once where there are a 100 glitches and I get lost"). `add` and
            # `drop` are a CHANGE to what this box has taken over, never the
            # whole list: two steps armed an hour apart must not have the
            # second quietly undo the first.
            from automations.icd_onboarding import eco_job as EJ
            payload = job.get("payload") or {}
            was = sorted(EJ.armed_steps())
            here = set(EJ.steps_here())
            # OPEN IT FOR A PERSON (`open_setup`). Handled before the switch
            # so one job can both set the address and raise the prompts.
            if (payload.get("open_setup") or payload.get("oauth_client_b64")
                    or payload.get("reception_email")):
                if not live:
                    would = []
                    if payload.get("reception_email"):
                        would.append("save the reception address")
                    if payload.get("oauth_client_b64"):
                        would.append("write Google's OAuth client file")
                    if payload.get("open_setup"):
                        would.append("open the onboarding setup on this "
                                     "computer for somebody to finish")
                    res = {"status": "dry_run",
                           "would": "; ".join(would) or "nothing",
                           "steps": sorted(EJ.armed_steps())}
                    return _stamp(res, live)
                res = {"status": "ok"}
                # THE FILE FIRST. The Contacts sign-in cannot open Google's
                # consent screen without it, so sending it after the prompts
                # were raised would mean raising them twice.
                # THE ADDRESS FIRST, prompts or no prompts: a box can be
                # prepared from here with nothing on the owner's screen.
                res.update(save_reception(payload, log=log))
                if payload.get("oauth_client_b64"):
                    res.update(install_oauth_client(payload, log=log))
                if payload.get("open_setup"):
                    res.update(open_setup(payload, log=log))
                return _stamp(res, live)
            # HELD DRY, OR LET WRITE. A box can run the whole board and
            # write nothing -- which is how an office is shaken down before
            # any of it touches a cell (Megan 2026-12-06, Raf's machine).
            # Separate from `on`/`add`/`drop` on purpose: arming decides WHICH
            # steps run here, this decides whether any of them writes, and
            # conflating them would mean disarming a step to stop it writing.
            wants_write = payload.get("writes")
            if wants_write is not None and not (payload.get("on") is not None
                                                or payload.get("add")
                                                or payload.get("drop")):
                if not live:
                    res = {"status": "dry_run", "writes": EJ.writes(),
                           "would_be": bool(wants_write),
                           "steps": was, "here": sorted(here)}
                else:
                    if wants_write:
                        EJ.let_write()
                    else:
                        EJ.hold_dry(str(payload.get("why") or ""))
                    res = {"status": "ok", "writes": EJ.writes(),
                           "steps": was}
                return _stamp(res, live)
            want = payload.get("on")
            add = {str(x) for x in (payload.get("add") or [])}
            drop = {str(x) for x in (payload.get("drop") or [])}
            # A STEP THIS COPY DOES NOT HAVE IS SAID, not silently dropped --
            # otherwise "armed" and "did nothing" look the same from the Hub.
            unknown = sorted((add | drop) - here)
            if want is None and not add and not drop:
                res = {"status": "ok", "steps": was, "here": sorted(here)}
            elif not live:
                res = {"status": "dry_run", "steps": was, "here": sorted(here),
                       "would_be": sorted(
                           (here if want else set())
                           if want is not None
                           else ((set(was) | (add & here)) - drop))}
            else:
                if want is False:
                    EJ.switch_off()
                else:
                    now = (here if want else (set(was) | (add & here)) - drop)
                    if now:
                        EJ.switch_on(str(payload.get("why") or "asked from the Hub"),
                                     steps=sorted(now))
                    else:
                        # Armed for nothing IS off: a marker naming no steps
                        # would read as the old "armed, didn't say" and hand
                        # the whole board over.
                        EJ.switch_off()
                res = {"status": "ok", "steps": sorted(EJ.armed_steps()),
                       "was": was}
            if unknown:
                res["unknown_steps"] = unknown
        elif kind == "onboarding_pass":
            # PROVE IT RAN, from here. Megan, 2026-12-01: "I want to make sure
            # step 2 is fully working on the ECO machine". A board pass writes
            # cells and nothing else, so a pass that ran and had nothing to
            # write looks exactly like a pass that never ran -- which is no
            # way to hand over six steps one at a time.
            #
            # So the box runs the step ON DEMAND and answers with what each
            # one did. Dry by default, like everything else here: a dry pass
            # reads OwnerVille for real and writes no cell, which is the whole
            # proof wanted and costs the board nothing.
            #
            # ONLY STEPS THIS BOX IS ARMED FOR -- WHEN IT WRITES. Running a
            # step the office has not taken over would write it from two
            # machines at once, which is the collision the switch exists to
            # prevent.
            #
            # A DRY PASS WRITES NOTHING, so that reason does not apply to it:
            # it signs in, reads the source, works out every cell and writes
            # none. Refusing a dry run of an unarmed step bought no safety
            # and cost the only way to find out whether a step WOULD work
            # before handing it over -- which turned a night of moving one
            # step into a night of finding one break at a time (Megan,
            # 2026-12-01: "I want to get more than one thing moved today").
            # So dry runs whatever is asked and says which of those the box
            # is not armed for; live still runs armed steps alone.
            import datetime as _dt
            from automations.icd_onboarding import eco_job as EJ
            from automations.icd_onboarding import eco_steps as ES
            from automations.shared.onboarding_week import week_start_of
            payload = job.get("payload") or {}
            armed = EJ.armed_steps()
            here = set(EJ.steps_here())
            asked = [str(x) for x in (payload.get("steps") or [])]
            allowed = here if not live else armed
            run = [n for n in (asked or sorted(allowed)) if n in allowed]
            # Named so a reader can tell "ran it, nobody has taken it over"
            # from "ran it, this is the office's now".
            refused = sorted(set(asked) - set(run))
            not_armed = sorted(set(run) - set(armed))
            week = (_dt.date.fromisoformat(str(payload["week"]))
                    if payload.get("week") else _dt.date.today())
            week = week_start_of(week)
            # NEVER BESIDE ANOTHER PASS, and it NO LONGER WAITS TO SAY SO.
            #
            # This used to sit here for up to six minutes. The reason was a
            # collision: the board read ApplicantStream through the Chrome the
            # resume push owns, `resume_push._connect` closes every tab but
            # the first, and whichever connected second lost its page --
            #
            #   TargetClosedError: Locator.count: Target page, context or
            #   browser has been closed
            #
            # -- which is what the seed and the no-shows walk answered for
            # three days on Raf's box while every probe showed Chrome alive
            # and signed in. THAT IS FIXED AT THE ROOT NOW: the board runs its
            # own browser (`icd_onboarding.board_chrome`, 2026-12-03), so
            # neither can reach the other's tabs at all.
            #
            # WHAT THE WAIT COST, which is why it goes. The comment that
            # bounded it at six minutes said the thing out loud: it "blocks
            # the agent's job loop while it waits, and every other office job
            # on this box queues behind it". On Raf's box -- the busiest
            # pushing machine we have -- the push holds that lock most of the
            # afternoon, so every on-demand pass spent six minutes achieving
            # nothing and took the box's whole job lane down with it. On
            # 2026-12-03 that lane went silent for most of an hour: 22 clean
            # reads of the relay, no answer to a job the box had already
            # taken.
            #
            # SO IT REFUSES AT ONCE AND SAYS WHO HAS IT. A person is waiting
            # on this answer, and "ask again in a few minutes" delivered
            # immediately is worth more than the same sentence delivered six
            # minutes later -- and it leaves every other job on the box
            # answerable in the meantime.
            #
            # THE LOCK ITSELF STAYS. What the two still share is the office's
            # ONE AppStream login, and nothing here can see the far side of
            # two sessions on it at once.
            # EXCEPT WHERE THE PASS OPENS NO BROWSER. The lock guards the
            # office's one AppStream login, and `contacts` is a Google People
            # read and a Sheets write -- it shares nothing with the push. On
            # Raf's box the push holds the lock 05:30-22:00, so without this
            # an on-demand pass of ANY step was unanswerable all day.
            # `NO_BROWSER_STEPS` is the list and it is deliberately short; an
            # older copy of eco_steps has no such list, and then nothing is
            # exempt, which is the behaviour we had.
            asked_steps = {str(x) for x in (payload.get("steps") or [])}
            try:
                from automations.icd_onboarding import eco_steps as _ES
                free = set(getattr(_ES, "NO_BROWSER_STEPS", ()) or ())
            except Exception:       # noqa: BLE001 -- treat as nothing exempt
                free = set()
            # ONLY when every step asked for is on the list, and never for a
            # pass that named no steps (that means "everything armed").
            needs_the_login = not (asked_steps and asked_steps <= free)
            if needs_the_login and EJ.board_lock_held():
                # SAY WHICH JOB, not which job it probably is. The resume
                # push takes this same lock for its whole Indeed walk since
                # 2026-12-02, so the old wording named the board pass for
                # refusals the board pass had nothing to do with.
                try:
                    who = EJ.lock_owner() or "another job"
                except Exception:   # noqa: BLE001 -- older copy
                    who = "another job"
                res = {"status": "error", "busy": True,
                       "error": "%s is on this office's AppStream account "
                                "right now, and both would be signed in to it "
                                "at once. Ask again in a few minutes." % who}
                # NOT an early return. Every other answer picks up its mode
                # and its release at the single exit below, and this one
                # skipped both -- so the one answer that says "ask again
                # later" was also the one that could not say which code it
                # came from, which is exactly backwards.
                return _stamp(res, live)
            # A pass that needs no browser does not take the lock either:
            # it would block the scheduled pass for nothing, and two of it at
            # once only re-tick ticks that never come off.
            took_lock = needs_the_login
            if took_lock:
                EJ.take_board_lock()
            out: Dict = {}
            # Beside `out` and not deeper: the answer reads it on every
            # path, including the ones that never start a subprocess.
            browser_log: list = []
            # try/finally, not a line at the end: a pass that raises must not
            # leave the lock held. It goes stale on its own after
            # STALE_LOCK_MINUTES, but that is a floor, not a plan -- it would
            # block the scheduled pass until then.
            try:
                # A SUBPROCESS, EXACTLY LIKE THE SCHEDULED PASS -- and this is
                # the whole reason the steps kept "failing" here while the
                # scheduled pass ran them fine.
                #
                # This job runs inside the AGENT process, which drives
                # Playwright of its own. A second sync_playwright context in
                # one process tears the first one down, and the step sees
                #
                #   page closed=True; context pages=0;
                #   browser connected=False contexts=0
                #
                # with Chrome still alive and signed in on the other side of
                # it -- which is exactly what a probe showed, before and
                # after, five times (Raf's box, 2026-12-01). Every "seed is
                # broken" reported from here was this, not the seed.
                #
                # So the work goes where it already works, and the answers
                # come back through a file (`eco_steps --report`), because a
                # subprocess can only hand back text and an exit code.
                if run:
                    # NOTHING TO RUN MEANS RUN NOTHING. `eco_steps` with no
                    # --only runs EVERY step, so spawning it here on an empty
                    # list would turn "that step is not one this box has" into a
                    # full pass -- a live one, if the job said live. Found by the
                    # test that asks for a step that does not exist.
                    # NOTHING TO RUN MEANS RUN NOTHING. `eco_steps` with no
                    # --only runs EVERY step, so starting it on an empty list
                    # would turn "this box has not got that step" into a full
                    # pass -- a live one, if the job said live. Found by the test
                    # that asks for a step which does not exist.
                    import json as _json
                    import subprocess as _sp
                    import sys as _sys
                    import tempfile as _tf
                    args = []
                    for n in run:
                        args += ["--only", n]
                    args += ["--office", office_key, "--week", week.isoformat()]
                    if live:
                        args.append("--write")
                    rep = pathlib.Path(_tf.mkdtemp()) / "pass.json"
                    args += ["--report", str(rep)]
                    root = pathlib.Path(__file__).resolve().parents[2]
                    # A TIMEOUT IS AN ANSWER, not an escape. `_sp.run` raises
                    # TimeoutExpired, and until 2026-12-03 that raised straight
                    # out of `work` -- past the json read below, through the
                    # `finally`, and out to run.py, which logged "office jobs
                    # skipped" and moved on. The job was left unanswered, so
                    # the Hub waited on a box that had already given up.
                    done = None
                    try:
                        done = _sp.run([_sys.executable, "-u", "-m",
                                        "automations.icd_onboarding.eco_steps"]
                                       + args,
                                       cwd=str(root), capture_output=True,
                                       text=True, timeout=PASS_TIMEOUT_S)
                    except _sp.TimeoutExpired:
                        pass        # answered just below, not raised
                    if done is None:
                        # STOPPED BY ITS OWN TIMEOUT. Whatever finished before
                        # that really did finish, so the report is read first
                        # and only the steps missing from it are called
                        # stopped -- a pass that wrote four steps and ran long
                        # on the fifth must not report all five as failed.
                        try:
                            out.update(_json.loads(
                                rep.read_text(encoding="utf-8")))
                        except Exception:   # noqa: BLE001 -- none written yet
                            pass
                        for n in run:
                            out.setdefault(n, {
                                "error": "this step was still going after %d "
                                         "minutes, so the pass was stopped. "
                                         "Nothing after it ran."
                                         % (PASS_TIMEOUT_S // 60)})
                    else:
                        try:
                            out.update(_json.loads(
                                rep.read_text(encoding="utf-8")))
                        except Exception:   # noqa: BLE001 -- died before the report
                            from automations.shared import log_excerpt as LE
                            tail = LE.error_tail(
                                (done.stdout or "").splitlines()
                                + (done.stderr or "").splitlines())
                            out = {n: {"error": "the pass ended without an "
                                                "answer (exit %s): %s"
                                                % (done.returncode,
                                                   " | ".join(tail[-4:])[:380])}
                                   for n in run}
                        else:
                            # The pass answered. If anything in it failed,
                            # its browser lines come back too -- see
                            # `BROWSER_LOG_WORDS`.
                            if any(isinstance(v, dict) and v.get("error")
                                   for v in out.values()):
                                browser_log = browser_lines(done.stdout)
            finally:
                if took_lock:
                    EJ.drop_board_lock()  # the scheduled pass may have its turn
            res = {"status": "ok" if out else "error", "steps": out,
                   "week": week.isoformat(), "ran": run}
            if browser_log:
                res["browser_log"] = browser_log
            if refused:
                res["refused"] = refused
            if not_armed:
                res["ran_but_not_armed"] = not_armed
            if not out:
                res["error"] = ("this box is not armed for %s"
                                % (", ".join(asked or ["any step"])))
        elif kind == "chrome_state" and (job.get("payload") or {}).get("sales_screen"):
            # RAF'S SALES TODAY PAGE (Megan 2026-12-29), riding on a kind the
            # relay already allows -- the same way in as `status_only` above.
            from automations.icd_alerts import sales_screen
            res = sales_screen.receive(job["payload"]["sales_screen"], office_key, log=log)
        elif kind == "chrome_state" and (job.get("payload") or {}).get("disk"):
            # WHAT IS FILLING THE DISK (Eveliz, 2026-12-31). Sizes only, opens
            # nothing; rides on this kind for the same reason as the one above.
            from automations.icd_alerts import disk_look
            res = dict(disk_look.look(log=log), status="ok")
        elif kind == "chrome_state" and (job.get("payload") or {}).get("disk_clear"):
            # LUCY'S OWN LEFTOVERS, and only when asked (Megan, 2027-01-01).
            # Anything but the word "clear" just lists them.
            from automations.icd_alerts import disk_clear
            res = dict(disk_clear.run(job["payload"]["disk_clear"] == "clear",
                                      log=log), status="ok")
        elif kind == "chrome_state":
            # WHAT THIS BOX'S CHROME IS DOING, because guessing it from here
            # cost two speculative fixes. The seed and the no-shows walk both
            # failed with "Target page, context or browser has been closed" at
            # the FIRST step, which rules out the session sharing they were
            # blamed on and points at the browser itself -- and nothing on the
            # Hub side can see a browser on somebody's desk.
            #
            # READ-ONLY AND OPENS NOTHING. It asks the port whether Chrome is
            # answering and how many pages it has; it never launches one,
            # because a probe that starts a browser cannot tell you whether
            # one was running.
            # TWO BROWSERS ON AN ECO BOX SINCE 2026-12-03, so both are
            # reported and each is named. The push walks Indeed in one and the
            # onboarding board reads ApplicantStream in the other
            # (`icd_onboarding.board_chrome`), and for three days every
            # reading of "this box's Chrome" meant whichever of them the
            # reader assumed. A probe that does not say which browser it
            # measured is how that happens.
            from automations.icd_alerts import resume_push as RP
            res = {"status": "ok"}

            try:
                from automations.icd_onboarding import board_chrome as BC
                board_port = BC.PORT
            except Exception:   # noqa: BLE001 -- an agent older than the board
                board_port = 0
            try:
                # THE BOARD'S FIRST, because this probe is read when a board
                # step failed. The push's stays under its own name so a reader
                # cannot mistake one for the other.
                if board_port:
                    res["board_browser"] = browser_state(board_port)
                res["push_browser"] = browser_state(RP.PORT)
                # KEPT FLAT AS WELL, for the push's browser, so an older
                # reader of this probe still finds the keys it knows.
                res.update({k: v for k, v in res["push_browser"].items()})
            except Exception as e:  # noqa: BLE001
                res = {"status": "error",
                       "error": "%s: %s" % (type(e).__name__, str(e)[:160])}
            # THE ATTACH ITSELF, when asked for. See `attach_probe`: the HTTP
            # read above says Chrome is there, which is not the same as saying
            # Playwright can hold it.
            if (job.get("payload") or {}).get("attach"):
                res["attach"] = attach_probe()
                # THE SAME CALLS, REACHED AS A STEP REACHES THEM. The two
                # differ in the attach, and that is the comparison.
                res["via_connect"] = connect_probe()
            # WHAT A TRIP TO THIS MAC WOULD HAVE TO FIX. Booleans and the
            # office's own reception address; never a credential.
            try:
                res["setup"] = setup_state()
            except Exception:   # noqa: BLE001 -- never worth failing a probe
                pass
            try:
                from automations.icd_onboarding import eco_job as EJ
                res["armed"] = sorted(EJ.armed_steps())
                # THE LOCK, because "a pass is running" and "a pass is hung"
                # look identical from the Hub: the pid is alive either way.
                # Its AGE is what tells them apart, so the probe reports it
                # rather than leaving somebody to guess from how many times
                # they have been told the box is busy ([[feedback_busy_is_not_frozen]]).
                res["pass_running"] = bool(EJ.board_lock_held())
                try:
                    raw = EJ.lock_path().read_text(encoding="utf-8").split()
                    if raw:
                        import time as _t
                        res["pass_age_min"] = round((_t.time() - float(raw[0])) / 60, 1)
                        if len(raw) > 1:
                            res["pass_pid"] = int(raw[1])
                except Exception:   # noqa: BLE001 -- no lock is not an error
                    pass
                try:
                    res["last_log"] = [
                        l.rstrip() for l in
                        EJ.log_path().read_text(errors="replace").splitlines()[-30:]]
                except Exception:   # noqa: BLE001
                    pass
            except Exception:       # noqa: BLE001 -- not fatal to the probe
                pass
        elif kind in ("zoho_signin", "social_check", "social_post"):
            # Online presence: this office's OWN Zoho, signed in here
            # (social_post.py). Lucy 3 sends only approved posts.
            from automations.icd_alerts import social_post
            payload = job.get("payload") or {}
            if kind == "zoho_signin":
                res = social_post.signin(payload, log=log)
            elif kind == "social_check":
                res = social_post.check(payload, log=log)
            else:
                res = social_post.post(payload, live, log=log)
        else:
            res = {"status": "error", "error": "this computer doesn't know job kind %r yet -- update Lucy" % kind}
    except Exception as e:  # noqa: BLE001
        res = {"status": "error", "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    return _stamp(res, live)


def run_once(log=print) -> int:
    answered = 0
    for rec in C.active_enrollments():
        if not rec.get("relay_url") or not rec.get("relay_key"):
            continue
        try:
            jobs = fetch_jobs(rec)
        except Exception as e:  # noqa: BLE001 -- offline; ask next time
            log("office jobs: could not ask the relay (%s)" % type(e).__name__)
            continue
        for j in jobs:
            log("office jobs: %s for %s" % (j.get("kind"), rec["office_key"]))
            res = work(j, rec["office_key"], log=log)
            log("office jobs: %s -> %s" % (j.get("kind"), res.get("status")))
            if res.get("status") == ANSWERS_ITSELF:
                continue        # it sends its own answer when it is done
            if send_result(rec, j["job_id"], res):
                answered += 1
    return answered


# WHY THIS COMPUTER IS NOT ASKING FOR WORK, said out loud where we can read
# it. 2026-12-26: Raf's box filed its push-health probe at 9:14, answered its
# Sterling probe at 9:05, and still had not been OFFERED an apex_week job
# queued at 9:17 -- `offered_at` empty, nothing dropped. From our side a box
# that never asks and a box that asks and is offered nothing look identical,
# and four explanations in a row were wrong (asleep, the board lock, the
# resume push, the hours gate) because every one of them was a guess about a
# machine we could not see. This probe ends that: it says, from inside the
# tick, whether the ask happened and what the ask decided. Quiet (never
# posted) -- read off the ICD Faults tab, like push health.
# A NAME LIST FROM A PAYLOAD, WHATEVER SHAPE IT ARRIVED IN. 2026-12-26: a
# week of new starts never ran because the payload carried `ssn_i9_ok: true`
# and this module did `list(True)` -- TypeError: 'bool' object is not
# iterable, raised while BUILDING the command, so the box took the job,
# answered `error`, and opened nothing. The names were fine; the run never
# started. A payroll week is too expensive to lose to the shape of one key,
# so the shapes a person actually sends are all read here:
#   ["A","B"]  a list, the ordinary case
#   "A, B"     one string, comma or newline separated
#   true       yes -- meaning the names this run was already scoped to by
#              `only`, never "everybody on the board", which would quietly
#              widen an admin's per-person say-so into a blanket one
#   false/None nothing
# Anything else is said out loud and treated as nothing, because a key we
# cannot read is not a reason to drop a week on the floor.
def _names(value, yes_means=(), log=print) -> list:
    """Names from a payload value. NEVER raises -- that is the whole point."""
    if value is None or value is False or value == "":
        return []
    if value is True:
        if not yes_means:
            log("  payload said yes with no names to apply it to -- ignored")
            return []
        return list(yes_means)
    if isinstance(value, str):
        parts = [p.strip() for p in value.replace("\n", ",").split(",")]
        return [p for p in parts if p]
    try:
        return [str(v).strip() for v in value if str(v).strip()]
    except TypeError:
        log("  payload carried a %s where names were expected -- ignored"
            % type(value).__name__)
        return []


ASK_STAGE = "probe-office-jobs"
ASK_HEALTH_EVERY_MINUTES = 15

# The lines worth carrying back out of the agent's own log. "skipped" is the
# one that matters: run.py wraps this module's tick in a bare `except` that
# logs "office jobs skipped: <type>" and swallows the rest, so a crash in here
# is invisible from our side -- which is exactly the hole being closed.
_LOG_KEYS = ("office jobs", "job", "skipped", "Error", "error", "Traceback",
             "apex", "relay")


def _agent_log_tail(n: int = 24) -> list:
    """The tail of THIS computer's agent log, filtered. Never raises."""
    try:
        lines = C.LOG_PATH.read_text(errors="replace").splitlines()[-600:]
    except Exception:  # noqa: BLE001
        return []
    keep = [l.strip() for l in lines if any(k in l for k in _LOG_KEYS)]
    return [l[:160] for l in keep[-n:]]


def _say_why(state: Dict, asked: bool, why: str, log=print,
             now: Optional[dt.datetime] = None, err: str = "") -> None:
    """File the quiet probe. BEST EFFORT -- never raises, never blocks a tick."""
    now = now or dt.datetime.now()
    try:
        last = dt.datetime.fromisoformat(state.get("ask_health_at") or "")
        if not err and (now - last) < dt.timedelta(
                minutes=ASK_HEALTH_EVERY_MINUTES):
            return
    except ValueError:
        pass
    last_ask = float(state.get("last_ask") or 0)
    body = {
        "asked": asked,
        "why": why,
        "has_work": _has_work(),
        "every_min": ASK_EVERY_MINUTES if _has_work() else IDLE_ASK_MINUTES,
        "since_last_ask_min": (round((time.time() - last_ask) / 60, 1)
                               if last_ask else None),
        "in_hours": HOURS[0] <= now.hour < HOURS[1],
        "hours": list(HOURS),
        "error": err,
        "log_tail": _agent_log_tail(),
    }
    state["ask_health_at"] = now.isoformat(timespec="seconds")
    _save(state)
    try:
        from automations.icd_alerts import relay as R
        R.report_fault(ASK_STAGE, "office jobs ask", json.dumps(body), log=log)
    except Exception:  # noqa: BLE001
        pass


def maybe_run(log=print) -> bool:
    """Called from every agent tick. Cheap when nothing is due."""
    if os.environ.get("LUCY_NO_OFFICE_JOBS"):
        return False
    # ONLY A COMPUTER THAT CAN DO THE WORK ASKS. Every enrolled computer
    # asking every 3 minutes would be thousands of extra calls a day on the
    # relay that carries every office's alerts; today the only job is
    # Sterling, so a computer with no Sterling login saved (sterling_setup)
    # never asks.
    # Since 2026-11-15 offices also get social + review jobs (Megan: "move
    # everything to the relay machine so we can offer EVERYTHING"). A
    # computer already doing that work asks every 3 min; one with nothing set
    # up yet asks every 30, so its FIRST sign-in job still reaches it without
    # every office hammering the relay.
    state = _load()
    if not due(state=state, every=ASK_EVERY_MINUTES if _has_work() else IDLE_ASK_MINUTES):
        _say_why(state, False, "not due yet", log=log)
        return False
    state["last_ask"] = time.time()
    _save(state)
    # THE ASK ITSELF, reported when it throws. run.py catches this module's
    # exceptions and logs only the type name to a file on the office's own
    # computer, so without this a crash in run_once is silence from our side.
    try:
        run_once(log=log)
    except BaseException as e:  # noqa: BLE001 -- reported, then re-raised
        import traceback
        _say_why(state, True, "the ask raised", log=log,
                 err="%s: %s | %s" % (type(e).__name__, str(e)[:200],
                                      " <- ".join(
                                          traceback.format_exc().splitlines()[-4:])[:400]))
        raise
    _say_why(state, True, "asked", log=log)
    # THE SAME-DAY ADD, ON THIS BOX'S OWN CLOCK. It used to be an hourly
    # LaunchAgent on Lucy 3 that read the board and handed the names over the
    # relay; the typing was always here. One machine waiting on another is
    # what the fleet is not supposed to do, so the whole pass runs here now
    # (Megan 2026-12-30). Cheap when nothing is due, and it never takes the
    # tick down with it: a payroll pass that raises must not stop this box
    # answering the relay.
    try:
        from automations.apex_new_starts import same_day_local as SDL
        SDL.tick(log=log)
    except BaseException as e:  # noqa: BLE001 -- said, never re-raised
        log("office jobs: the same-day Apex pass raised (%s: %s)"
            % (type(e).__name__, str(e)[:160]))
    return True


def main(argv=None) -> int:
    n = run_once()
    print("answered %d office job(s)" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
