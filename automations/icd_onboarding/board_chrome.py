"""The onboarding board's OWN browser on an office's computer.

WHY THERE ARE TWO BROWSERS ON A BOX NOW. The board used to read
ApplicantStream through the Chrome `icd_alerts.resume_push` owns, on the
reasoning in `eco_steps.appstream_here`: that browser already holds this
office's AppStream sign-in, and a sign-in proven in some other browser proves
nothing about the one the scheduled reads use (`as_signin`).

That reasoning was right about the login and wrong about the browser. One
Chrome, two owners: `resume_push._connect` keeps `ctx.pages[0]` and CLOSES
EVERY OTHER TAB -- correct for a single runner, and the push was the only
runner until an office started running its own board (2026-12-01). From then
on whichever connected second took the other's page, and the loser reported

    TargetClosedError: Locator.count: Target page, context or browser has
    been closed

on a browser every probe showed perfectly healthy, before and after. The seed
and the no-shows walk failed that way on Raf's box for three days.

THIRTEEN FIXES WERE TRIED AND THE SYMPTOM NEVER MOVED. Session sharing, a dead
browser, a closed tab, the scheduled pass racing, the push quitting Chrome,
two Playwright lifetimes, two sessions at once, the CDP attach, `_connect`,
`minimize`, the new-tab handler, a crashed renderer, a dead shared session --
each plausible, most of them measured and eliminated rather than argued away,
and the last evidence said `browser.is_connected()` is True and the very next
statement finds the context closed. Nothing retries past that. A lock makes
the two take turns, which is not the same as not colliding: it costs the board
a six-minute wait, costs the push a tick, and leaves the collision available
to every teardown that outlives the lock.

SO THEY GET A BROWSER EACH (Megan, 2026-12-03: *"yes, we need it running on
the eco machine"*). This is the same rule the fleet already keeps between
machines -- [[feedback_machines_never_depend_on_each_other]] -- applied to two
jobs on one machine.

WHAT IT COSTS, stated plainly because it was the thing weighed: a second
AppStream sign-in per office. The board's profile starts empty, so its first
read signs itself in with the office's own saved login. NOBODY TYPES ANYTHING:
`resume_push.sign_in` is the same unattended sign-in the push does several
times an hour, and `resources/lucy-login-standard.md` is the standard it keeps.

BACKGROUND, ALWAYS, like everything else on an owner's computer
([[feedback_eco_runs_in_background]]). This is not in
`icd_alerts.visible_windows` and must never be.
"""
from __future__ import annotations

from automations.icd_alerts import config as C

# ITS OWN FOLDER AND ITS OWN PORT, which is the whole mechanism. `pgrep` on
# the profile folder is how the push finds its processes to hide, minimize and
# quit (`resume_push._lucy_pids`), so a different folder means the push's quit
# path cannot reach this browser and this one's cannot reach the push's --
# without either of them having to remember to check.
PROFILE_DIR = C.APP_DIR / "chrome-profile-board"
PORT = 9248


def pids() -> list:
    """This browser's processes. Empty when it is not running."""
    from automations.icd_alerts import resume_push as RP
    return RP._lucy_pids(PROFILE_DIR)


def running() -> bool:
    from automations.icd_alerts import resume_push as RP
    return RP._port_alive(PORT)


def targets() -> str:
    """What this browser says it has open, by type, over plain HTTP.

    Asked over HTTP rather than through the driver on purpose: this is read
    when the CDP attach is the thing that failed.
    """
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % PORT, timeout=5) as r:
            got = json.loads(r.read())
    except Exception as e:      # noqa: BLE001
        return ("could not ask the board's browser what it has open (%s)"
                % type(e).__name__)
    counts: dict = {}
    for t in got:
        key = str(t.get("type") or "?")
        counts[key] = counts.get(key, 0) + 1
    return "board browser targets: %s" % (", ".join(
        "%d %s" % (n, k) for k, n in sorted(counts.items())) or "none at all")


def connect(p, url: str = "", log=print):
    """(browser, ctx, page) on the BOARD's Chrome, starting it if needed.

    Always background: `_connect` minimizes the window it gets and re-minimizes
    every new tab, and this function never offers a way to ask for a visible
    one. A debugging flag must not be able to put a browser on an owner's
    screen.
    """
    from automations.icd_alerts import resume_push as RP
    return RP._connect(p, background=True, url=url or RP.AS_BASE,
                       profile=PROFILE_DIR, port=PORT)


def sign_in(page, ctx, log=print) -> bool:
    """Sign THIS browser in to AppStream, as the office's own account."""
    from automations.icd_alerts import resume_push as RP
    return RP.sign_in(page, ctx, log=log, profile=PROFILE_DIR)


def quit_it() -> int:
    """Stop the board's browser. Returns how many processes were asked to.

    Only ever its own: it finds them by this module's profile folder, so the
    push's Chrome is not reachable from here even by mistake.
    """
    import os
    import time
    got = pids()
    for pid in got:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    if got:
        time.sleep(3)
    for pid in pids():
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    return len(got)
