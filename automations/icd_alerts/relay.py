"""Hand this office's numbers to us. The laptop's only outbound call.

PLAIN HTTP TO A WEB APP, NOT THE SHEETS API, and that is the point. Writing to
the Sheet directly would mean a Google credential on every ICD laptop -- a
write key to our spreadsheets, on 52 machines we do not own, which is the exact
thing this whole design exists to avoid. Instead each office gets its OWN relay
key, it can do nothing but hand in that office's numbers, and revoking one is a
row on our side.

STDLIB ONLY (urllib). Every dependency is one more thing that can fail on a
Windows laptop during an install we cannot watch.

WHAT GOES OVER THE WIRE: the office key, the day, and {rep: credit checks so
far today}. No password, no session, no customer data, no addresses -- the
SaraPlus login stays on the laptop and never travels. That is worth keeping
true: it is what makes the answer to "what do you have of mine" short.

THE LAPTOP DOES NOT DECIDE WHAT IS NEW. It reports totals; we diff them and
choose what to post. So a laptop that loses its state file, gets restored from
a backup, or runs twice cannot announce anything twice -- the worst it can do
is tell us the same totals again, which changes nothing.
"""
from __future__ import annotations

import datetime as dt
import json
import platform
import re
import socket
import subprocess
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional

from automations.icd_alerts import config as C

TIMEOUT_SECONDS = 30
AGENT_VERSION = "icd_alerts/5"   # 2 = sales, 3 = names its machine,
                                 # 4 = reads Box sales at all,
                                 # 5 = sales noon-midnight 7 days + 2am catch-up
# THE VERSION IS HOW WE SEE WHO HAS UPDATED, from the relay row, without
# asking anybody. Kash sat on /1 for a day with no sales and it was only
# visible because somebody went looking at the right column.
# AT&T's four, kept as the name older code imports. The campaign's own shape
# is what payload() actually sends -- see _sale_metrics.
SALE_METRICS = ("Int", "Int Up", "DTV", "NL")


def _with_credit(sales: Dict, credit: Optional[Dict], rec: Optional[Dict]) -> Dict:
    """Ride the Wireless credit checks INSIDE each rep's sales.

    WHY THERE AND NOT A FIELD OF THEIR OWN: the relay script stores the sales
    JSON as it arrives, so this needs no redeploy of the Apps Script, and
    every reader of that JSON picks the metrics it knows by name (the sale
    alerts, the board, gap call-outs, reconcile) -- two extra keys change no
    number anywhere. Only offices on the three alerts (CREDIT_TIER_KEYS), and
    only when the pass was actually read: None adds nothing at all, so the
    poster never mistakes "not read" for "no credit checks".
    """
    from automations.icd_alerts import config as C
    from automations.shared import saraplus as S
    if credit is None or not C.credit_tiers_wanted((rec or {}).get("office_key")):
        return sales
    out = {k: dict(v) for k, v in sales.items()}
    for rep, got in sorted(credit.items()):
        row = out.setdefault(str(rep), {m: 0 for m in _sale_metrics(rec)})
        for lbl in S.CREDIT_LABELS:
            row[lbl] = int((got or {}).get(lbl, 0) or 0)
    return out


def _nds_lines(sales: Dict, lines: Optional[Dict], rec: Optional[Dict]) -> Dict:
    """Every SaraPlus office's lines off the Wireless grid, not SaraPlus's
    line count. NDS first (Carlos 2026-10-22: "Jacob at 11 lines. Seven of
    those are ported, four of those are upgrade lines" ... tablets and
    wearables "shouldn't be counted as the sales that we made"), then every
    AT&T office (Megan 2026-10-26: no scorecard counts watches or tablets;
    Raf 2026-10-27: "Att wireless upgrade does not count as a sale. Att fiber
    internet upgrade does count as a sale").

        NL     = New Lines + Port Lines - Tablets - Wearables
        NDS:   Int Up += Upgrade Lines   (its board's Upgrades section,
                                          outside TOTALS -- _Nds.total)
        else:  Upgrade Lines are dropped. "Int Up" there is INTERNET
               upgrades, which do count, so a wireless upgrade put in it
               would be counted as a sale.

    Line Count is New + Port + Upgrade, and Phones + Tablets + Wearables is the
    same lines split by device, so taking the devices off New + Port assumes a
    tablet or watch is never an upgrade. A rep missing from the grid sold no
    lines. None (not read) leaves the AT&T grid's count as it was.

    B2B AT&T, one more move (Sebastian Avellaneda 2026-10-23): an Internet Air
    is an INTERNET sale there, not an upgrade -- Jorge Hernandez's "1 Up" on
    the A Players text was an Air. So off the B2B AT&T board Air leaves Int Up
    for Int. NDS keeps Air inside Int Up: its board shows Air as its own
    section and takes it back out (post._nds_scoreboard).
    """
    from automations.icd_alerts import config as C
    nds = str((rec or {}).get("campaign") or "").strip().lower() == "nds"
    out = {k: dict(v) for k, v in (sales or {}).items()}
    if C.wireless_lines_wanted(rec) and not nds:
        # Even on a sweep whose Wireless pass failed: Air comes off the AT&T
        # grid, not this one.
        for row in out.values():
            air = min(int(row.get("Air", 0) or 0), int(row.get("Int Up", 0) or 0))
            row["Int"] = int(row.get("Int", 0) or 0) + air
            row["Int Up"] = int(row.get("Int Up", 0) or 0) - air
    if lines is None:
        return out
    for rep in set(out) | set(lines):
        got = lines.get(rep) or {}
        row = out.setdefault(str(rep), {m: 0 for m in _sale_metrics(rec)})
        row["NL"] = max(int(got.get("New Lines", 0)) + int(got.get("Port Lines", 0))
                        - int(got.get("Tablets", 0)) - int(got.get("Wearables", 0)), 0)
        if nds:
            row["Int Up"] = int(row.get("Int Up", 0) or 0) + int(got.get("Upgrade Lines", 0))
    return out


def _sale_metrics(rec: Optional[Dict] = None):
    """The metric names this enrollment's sales come in."""
    from automations.shared import sale_hype as H
    return H.shape((rec or {}).get("campaign")).metrics
MAX_REDIRECTS = 5


class _NoAutoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow redirects automatically, so `_post` can do it properly.

    urllib's default handler follows a 302 by issuing a GET -- which against an
    Apps Script web app lands on doGet and comes back "POST only", as though
    the relay had asked for the wrong thing. Worse, it does it INCONSISTENTLY:
    on 2026-09-11 the same four calls returned a mix of real answers, "POST
    only", and a 404 at the end of the redirect chain. A relay that works four
    times out of five is the worst possible kind of broken, because the
    failures read as an empty day.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _ssl_context() -> "ssl.SSLContext":
    """A context that can actually verify Google, on a machine we did not set up.

    A python.org Python on macOS ships with NO CA bundle until somebody runs
    `Install Certificates.command`, and nobody runs it. Every HTTPS call then
    dies with CERTIFICATE_VERIFY_FAILED -- which reads like the relay is
    broken, or like the office has no internet, and is neither. Caught on
    Megan's own Mac on 2026-09-11 the first time this endpoint was called.

    certifi rides along with patchright, so it is already on any machine that
    can drive the browser at all; the system store is the fallback for Windows,
    where it works. Verification is never turned off -- an ICD laptop posting
    over an unverified connection is not a trade worth making for a fix that
    exists.
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 -- no certifi: the system store may be fine
        return ssl.create_default_context()


class RelayError(RuntimeError):
    """Phrased for whoever is reading it on an ICD's laptop."""


def _endpoint(office_key: str = "") -> Dict[str, str]:
    """This machine's relay record -- for ONE campaign when named.

    A machine can now hold several enrollments, one per campaign, each with
    its own relay key. Naming none keeps the old behaviour (the first), which
    is what every single-campaign office is.
    """
    rec = C.enrollment_for(office_key) if office_key else C.install()
    missing = [k for k in ("office_key", "relay_url", "relay_key") if not rec.get(k)]
    if missing:
        raise RelayError(
            "This computer is not set up to send yet (missing %s). Run the "
            "setup step you were given, or ask the reporting team to re-send "
            "your setup code." % ", ".join(missing))
    return rec



# --- which computer this is --------------------------------------------------
# An office can install on two machines -- a back-office PC as a backup is a
# reasonable thing to do -- and until now the relay could not tell them apart.
# Both wrote the same office+day row, last writer winning, so a SECOND machine
# was invisible: if one died the office kept relaying, looked alive, and
# nobody was told that half its redundancy was gone (Megan 2026-09-13).
#
# The id is random and per INSTALL, not derived from anything about the
# computer. It only has to be stable and distinct; a hostname or a MAC address
# would be needlessly identifying for something whose entire job is "not the
# other one".
MACHINE_ID_PATH = C.APP_DIR / "machine-id.txt"


def machine_id() -> str:
    """This install's id, made once and kept. Never raises: a relay that could
    not name its machine is still worth far more than one that did not go."""
    try:
        existing = MACHINE_ID_PATH.read_text().strip()
        if existing:
            return existing[:36]
    except OSError:
        pass
    try:
        import uuid
        made = uuid.uuid4().hex[:12]
        MACHINE_ID_PATH.parent.mkdir(parents=True, exist_ok=True)
        MACHINE_ID_PATH.write_text(made)
        return made
    except Exception:  # noqa: BLE001 — read-only disk, odd permissions
        return ""


def is_desktop() -> bool:
    """True when this machine has NO battery -- so it is a desktop.

    THE ONE IMPLEMENTATION. The installer refuses a laptop using this same
    function rather than its own copy: two battery checks that could disagree
    is exactly how a rule ends up enforced at install and not in the reports,
    or the other way round.

    A battery and not hw.model, because Apple Silicon reports generic strings
    like "Mac14,7" for laptops AND desktops -- matching model names would
    refuse a brand-new iMac and accept a brand-new MacBook.

    Unknown counts as a desktop, matching the installer: refusing an office
    because a probe did not answer is worse than letting a laptop through.
    """
    import platform as _p
    if _p.system() == "Windows":
        return True                      # judged by its own rules over there

    # ASK THE MACHINE WHAT IT IS, FIRST. The battery probe can only answer by
    # ABSENCE, so anything that makes it look like a battery is present turns
    # a desktop away -- which is what happened to Carlos's Mac mini on
    # 2026-09-15, with the install refusing him at the very first step.
    # `system_profiler` prints a name a person would recognise ("Mac mini",
    # "MacBook Pro"), so a positive identification beats an inference.
    name = _model_name()
    if name:
        low = name.lower()
        if low.startswith("macbook"):
            return False                 # laptop, definitively
        for desktop in ("mac mini", "imac", "mac studio", "mac pro"):
            if desktop in low:
                return True              # desktop, definitively

    # Unrecognised model (a Hackintosh, a VM, something newer than this code):
    # fall back to the battery, which still catches the common case.
    try:
        import subprocess
        out = subprocess.run(["ioreg", "-rc", "AppleSmartBattery"],
                             capture_output=True, timeout=20)
        return b"AppleSmartBattery" not in (out.stdout or b"")
    except Exception:  # noqa: BLE001 — no ioreg, odd sandbox, slow disk
        return True


def _never_sleeps() -> Optional[bool]:
    """True/False, or None from an agent that cannot answer yet.

    None is not False. Every office installed before this existed would
    otherwise report as "sleeps", which is the same mistake the laptop check
    made: an office that was never asked must not look like an office that
    answered badly.
    """
    try:
        from automations.icd_alerts import stay_awake
        return bool(stay_awake.status().get("never_sleeps"))
    except Exception:  # noqa: BLE001 — older agent, odd machine, slow probe
        return None


def onboarding_on() -> "bool | None":
    """Is this office's onboarding board ARMED on this computer?

    WHY IT IS REPORTED. The board is moving off the Lucys and onto each
    office's own machine, and for one office there must be exactly ONE runner:
    both would walk the same OwnerVille and write the same board, which is the
    collision the profile lock exists to stop and worse, because they are on
    different computers. So the box says whether it is armed and the Hub side
    DEFERS to that -- one source of truth, no gap in the handover and no
    window where both run.

    None, NOT False, when nobody can say: an agent older than this function,
    or a copy where `eco_job` will not import. The Hub side treats None as
    "keep doing it", because "I could not look" must never read as "the office
    has it covered" -- that is the one mistake that leaves a board with no
    runner at all.
    """
    try:
        from automations.icd_onboarding import eco_job as J
    except Exception:       # noqa: BLE001 -- not an enrolled machine
        return None
    try:
        return bool(J.switched_on())
    except Exception:       # noqa: BLE001
        return None


def onboarding_steps() -> "str | None":
    """WHICH STEPS this computer is armed for, space-separated.

    Steps move one at a time (Megan, 2026-12-01: "start on step 2 and make
    sure it's running then we move over step 3"), so "armed" on its own is no
    longer enough for the Hub side to know what to stand down from.

    None when nobody can say, and "" when armed for nothing -- the Hub side
    must be able to tell those apart, because the first means "keep doing all
    of it" and the second means the same thing for a different reason.
    """
    try:
        from automations.icd_onboarding import eco_job as J
    except Exception:       # noqa: BLE001 -- not an enrolled machine
        return None
    try:
        return " ".join(sorted(J.armed_steps()))
    except Exception:       # noqa: BLE001
        return None


def agent_release() -> str:
    """WHICH RELEASE THIS OFFICE IS ACTUALLY RUNNING, as the machine sees it.

    `AGENT_VERSION` above was meant to answer this ("how we see who has
    updated, from the relay row") and cannot: it is a protocol number bumped
    by hand, stuck on /5 across months of releases. So the question that
    matters -- is the fix we shipped RUNNING on this office's computer? --
    had no answer anywhere. On 2026-11-19 a Sterling fix sat in main while an
    office kept failing, and the only way to reason about it was the absence
    of an update fault, which is an inference, not a reading.

    Empty string from an office that has never self-updated (it is on whatever
    its installer wrote) or an agent older than this function. Empty is not
    "current": it means nobody can say, which is the honest answer and reads
    differently from a release number that is simply behind.
    """
    try:
        from automations.icd_alerts import selfupdate
        return (selfupdate.applied_release() or "")[:40]
    except Exception:  # noqa: BLE001 — older agent, unreadable stamp
        return ""


def _auto_login() -> Optional[bool]:
    """Does this Mac log itself back in after a restart?

    THE FAILURE THIS MAKES VISIBLE. The agent installs as a LaunchAgent,
    which lives in the user's own folder and only starts once that user has a
    desktop session. A Mac that restarts overnight -- a macOS update, a power
    blip -- comes back to the LOGIN SCREEN: powered on, fans running, and
    nothing scheduled running at all. Kash's iMac went quiet at 21:31 and was
    still quiet at noon the next day, with no error, because there is nothing
    to error (2026-09-16).

    Megan, the same day: "He can't just have to login all the time and us
    never knowing it until no postings happen." So the machine answers this
    every relay, and we know which offices are one restart from going dark
    BEFORE it happens rather than after.

    FILEVAULT MAKES IT IMPOSSIBLE, not merely off. With the disk encrypted,
    the password at boot IS the login, and macOS will not auto-login at all --
    so an office that says "turn auto-login on" and cannot find the setting
    is not being careless. Reported separately so the advice can differ.

    None means "could not tell", never False: an office that was never asked
    must not look like one that answered badly.
    """
    if platform.system() != "Darwin":
        return None
    try:
        out = subprocess.run(
            ["defaults", "read", "/Library/Preferences/com.apple.loginwindow",
             "autoLoginUser"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        return bool((out.stdout or b"").strip())
    except Exception:  # noqa: BLE001
        return None


def _starts_itself() -> Optional[bool]:
    """Will the alerts come back on their own after this Mac restarts?

    THE QUESTION auto_login ONLY HALF ANSWERS. We never turn auto-login on --
    the boot job (boot_schedule) is how a Mac comes back with nobody at the
    keyboard -- so an office with FileVault on and the boot job installed
    reads auto_login=False and is perfectly safe. Either one is enough.

    "Installed" means loaded AND pointing at a Python that works: Khalil's
    was loaded and dying every two minutes (2026-09-16).

    Carlos's Mac went quiet at 11:01 on 2026-09-30 and stayed quiet all day,
    and nobody could say whether it would have come back from a restart,
    because the machine reported this and the relay threw it away.

    None = could not tell (Windows, an odd sandbox), never False.
    """
    if platform.system() != "Darwin":
        return None
    try:
        from automations.icd_alerts import boot_schedule
        if boot_schedule.loaded() and boot_schedule.runs_the_right_python():
            return True
    except Exception:  # noqa: BLE001 — older copy, odd machine
        return None
    return bool(_auto_login())


def _recovery_facts() -> dict:
    """Will this machine come back by itself? Three separate ways it won't.

      starts_itself  -- after a restart (boot job, or auto-login)
      sleep_off      -- sleep switched off for good, not only while logged in
      powers_back_on -- switches itself on after a power cut

    Each None when it cannot tell. Sent on BOTH calls, because a Box or NDS
    office only ever makes the knocks one.
    """
    out = {"starts_itself": _starts_itself(),
           "sleep_off": None, "powers_back_on": None}
    if platform.system() == "Darwin":
        try:
            from automations.icd_alerts import stay_awake
            out["sleep_off"] = bool(stay_awake.pmset_ok())
            out["powers_back_on"] = stay_awake.powers_back_on()
        except Exception:  # noqa: BLE001 — older copy, odd machine
            pass
    return out


def _filevault() -> Optional[bool]:
    """Is the disk encrypted? If so, auto-login cannot be turned on."""
    if platform.system() != "Darwin":
        return None
    try:
        out = subprocess.run(["fdesetup", "status"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10)
        return b"FileVault is On" in (out.stdout or b"")
    except Exception:  # noqa: BLE001
        return None


def battery_bytes() -> int:
    """How much the battery probe saw. For DIAGNOSTICS only.

    Exposed here rather than re-run by the installer: there is exactly one
    definition of a desktop in this codebase, and a second copy of the probe
    is how the installer and the reports end up disagreeing about what a
    laptop is. test_installer_parity pins that.
    """
    try:
        import subprocess
        out = subprocess.run(["ioreg", "-rc", "AppleSmartBattery"],
                             capture_output=True, timeout=20)
        return len(out.stdout or b"")
    except Exception:  # noqa: BLE001
        return -1


def _model_name() -> str:
    """"Mac mini", "MacBook Pro", "iMac" -- or "" if it cannot be read.

    NOT hw.model: Apple Silicon reports "Mac14,7" style identifiers for
    laptops AND desktops, so matching those would refuse a new iMac and
    accept a new MacBook. SPHardwareDataType carries the name Apple puts on
    the box.
    """
    try:
        import re
        import subprocess
        out = subprocess.run(["system_profiler", "SPHardwareDataType"],
                             capture_output=True, timeout=30)
        text = (out.stdout or b"").decode("utf-8", "replace")
        m = re.search(r"Model Name:\s*(.+)", text)
        return m.group(1).strip() if m else ""
    except Exception:  # noqa: BLE001
        return ""


def machine_label() -> str:
    """Something a person can recognise in a list. The computer's own name is
    what an owner would use to tell two of their machines apart, and it is not
    a secret -- it is already on their wifi."""
    try:
        import socket
        return socket.gethostname().split(".")[0][:40]
    except Exception:  # noqa: BLE001
        return ""


def payload(records: Dict[str, int], day: dt.date,
            rec: Optional[Dict] = None, sales: Optional[Dict] = None,
            credit: Optional[Dict] = None, lines: Optional[Dict] = None) -> Dict:
    rec = rec or _endpoint()
    sales = _nds_lines(sales or {}, lines, rec)
    body = {
        "office_key": rec["office_key"],
        "key": rec["relay_key"],
        "day": day.isoformat(),
        "records": {str(k): int(v) for k, v in sorted(records.items())},
        # {REP: {...}} -- the metric names THIS CAMPAIGN's sales come in. On
        # AT&T that is the same four the AO board keeps; on Box it is Sales
        # and Volume. Filtering to a fixed four was silently emptying every
        # Box payload: the reader found the sales, the wire threw them away,
        # and nothing anywhere reported a fault (2026-09-15).
        #
        # Sent as the totals so far today, like the credit checks: what is NEW
        # is worked out on our side, where the last-posted state lives.
        "sales": _with_credit(
            {str(k): {m: int(v.get(m, 0) or 0) for m in _sale_metrics(rec)}
             for k, v in sorted((sales or {}).items())}, credit, rec),
        "agent": AGENT_VERSION,
        # ...and which RELEASE that agent is on. See agent_release().
        "agent_release": agent_release(),
        # ...and whether the onboarding board is ARMED here, so the Hub side
        # can stand down for this office. See onboarding_on().
        "onboarding_on": onboarding_on(),
        "onboarding_steps": onboarding_steps(),
        # WHICH computer this came from. An older relay ignores the key, so an
        # office that has not updated simply stays as one unnamed machine.
        "machine": machine_id(),
        "machine_name": machine_label(),
        # Desktop or laptop. An office on a laptop is not refused after the
        # fact -- the installer already turns those away -- but the ones
        # installed BEFORE that rule existed are otherwise invisible, and a
        # laptop is the single most likely reason a channel goes quiet.
        "desktop": is_desktop(),
        # CAN THIS MACHINE STILL GO TO SLEEP? Asked of the machine on every
        # relay, not remembered from install day: a declined password, an MDM
        # profile that puts the sleep timer back, or somebody turning it off
        # in System Settings all look identical from here otherwise. False is
        # the single best predictor of a channel about to go quiet.
        "never_sleeps": _never_sleeps(),
        # Mac or Windows, answered by the machine rather than by an owner
        # ticking a box about their own office. Windows has never been
        # exercised for real, so the first office that is actually on one is
        # something we want to know WITHOUT having asked.
        "os": platform.system() or "",
        # The laptop's own clock, so a machine that has been asleep is visible
        # as a stale reading rather than looking like a quiet office.
        "local_time": dt.datetime.now().isoformat(timespec="seconds"),
        # WILL THIS MACHINE COME BACK BY ITSELF? A LaunchAgent needs a
        # desktop session, so a Mac that restarts and stops at the login
        # screen runs nothing and cannot say so. Answered every relay, so an
        # office one restart from going dark is known in advance.
        "auto_login": _auto_login(),
        "filevault": _filevault(),
    }
    body.update(_recovery_facts())
    # Where the owner ASKED for their alerts. Sent every sweep, not once, so
    # re-running the installer is how somebody changes their mind -- there is
    # no other route, and "run it again" is an instruction anyone can follow.
    # It is a request: nothing posts there until a human approves it.
    # A LIST. An office can want the pings in the owners' room and the rep
    # channel both; asking for one and making them come back for the second is
    # a worse conversation than asking once. An empty list is a real answer --
    # "I am not sure, ask me" -- and differs from never having been asked.
    _add_requests(body, rec)
    return body


def _add_requests(body: Dict, rec: Dict) -> Dict:
    """The office's own answers -- where their board goes, how they are spelled.

    SENT ON EVERY HAND-OVER, INCLUDING THE KNOCKS ONE. It used to ride only on
    the credit-check payload, and a Box, Energy Wells or NDS office never
    sends one of those -- it has no SaraPlus. So the offices whose ONLY
    product is the board were the ones that never told us where to put it.
    Carlos relayed all day on 2026-09-15 into an Office Channels row that had
    no destinations and no OwnerVille name.
    """
    if rec.get("requested_channels") is not None:
        body["requested_channels"] = rec["requested_channels"]
    # What they asked for on the knocks report. Same rule: a request, decided
    # by a person, and re-sent every sweep so re-running the installer is how
    # an owner changes their mind.
    # A LIST of destinations, each with its own cadence -- the owners' room
    # every 15 minutes and the rep channel once an hour is a normal answer, and
    # one shared cadence cannot express it. Each carries the LABEL for whoever
    # reads the sheet and the MINUTES for the code that builds a schedule;
    # sending only the sentence would mean parsing english on our side to
    # recover a number the installer already had. An empty list is a real
    # answer -- "no knocks board" -- and is different from never being asked.
    if rec.get("requested_knocks_destinations") is not None:
        body["requested_knocks_destinations"] = rec["requested_knocks_destinations"]
        body["requested_knocks_hours_note"] = rec.get("requested_knocks_hours_note", "")
    # THE TEXT GROUPS, re-sent like the rest so re-running the installer is
    # still how an owner changes their mind. This was the one answer the
    # sign-up form collected that never travelled: it sat on the sign-up tab,
    # never reached 'Office Channels', and so could not be approved from the
    # tab built for approving it. Aya asked to be texted on 2026-09-17 and the
    # installer asked her the same question again minutes later.
    if rec.get("requested_text_groups") is not None:
        body["requested_text_groups"] = rec["requested_text_groups"]
    if any(k in body for k in ("requested_channels",
                               "requested_knocks_destinations",
                               "requested_text_groups")):
        body["owner"] = rec.get("owner", "")
        # How OwnerVille spells them, in their own words. OwnerVille disagrees
        # with every other list we keep -- Kash Rai is "Akashdeep Rai" there --
        # and the only person who can settle it is the one looking at it.
        if rec.get("ov_name"):
            body["ov_name"] = rec["ov_name"]
    return body


def _is_result_url(url: str) -> bool:
    """True for the url Apps Script parks a finished response on."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host.endswith("googleusercontent.com")


_SLOW_RELAY = ("The reporting server took over %ds to answer. Nothing is "
               "lost -- the next run sends today's totals again.")


def _post(url: str, data: bytes) -> str:
    """POST, then follow Apps Script's redirect to the result BY HAND.

    An Apps Script web app answers /exec with a 302 to
    script.googleusercontent.com, where the actual response body lives, and it
    is fetched with a GET. That part is by design. What is not survivable is
    letting urllib do it: it turns the POST into a GET against /exec itself and
    the relay silently reads doGet's reply instead of doPost's.
    """
    opener = urllib.request.build_opener(
        _NoAutoRedirect, urllib.request.HTTPSHandler(context=_ssl_context()))
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"})

    for _ in range(MAX_REDIRECTS):
        try:
            with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
                return resp.read().decode("utf-8", "replace")
        except (socket.timeout, TimeoutError) as e:
            # A SLOW RELAY IS A RelayError, NOT A CRASH (2026-11-18). It used
            # to escape as a bare timeout, so run.main filed it as "crash" --
            # with a SECOND call to the same slow relay -- and the channel
            # read "the laptop timed out (slow internet)" for 42 offices at
            # once. Every caller already treats RelayError as "send again next
            # run", and _report deliberately files nothing for one.
            raise RelayError(_SLOW_RELAY % TIMEOUT_SECONDS) from e
        except urllib.error.HTTPError as e:
            location = e.headers.get("Location") if e.headers else None
            if e.code not in (301, 302, 303, 307, 308) or not location:
                raise
            nxt = urllib.parse.urljoin(req.full_url, location)
            # WHICH METHOD depends on WHERE it is sending us, and getting this
            # wrong is silent. A hop to script.googleusercontent.com is Apps
            # Script handing back the RESULT of the POST it already ran: fetch
            # it with a GET, because re-POSTing would submit the relay twice.
            # A hop back to /exec itself has not run anything yet -- GET it and
            # doGet answers "POST only", which is what made this look flaky
            # rather than broken (2026-09-11, one call in six).
            if _is_result_url(nxt):
                req = urllib.request.Request(nxt, method="GET")
            else:
                req = urllib.request.Request(
                    nxt, data=data, method="POST",
                    headers={"Content-Type": "application/json"})
        except urllib.error.URLError as e:
            # The same slow relay caught while CONNECTING, which urllib wraps
            # instead of raising bare. Anything else is not ours to soften.
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise RelayError(_SLOW_RELAY % TIMEOUT_SECONDS) from e
            raise
    raise RelayError(
        "The reporting server kept redirecting and never answered. Nothing is "
        "lost -- the next run sends today's totals again.")


# A Google Sheets cell holds 50,000 characters. A day of dispositions is far
# short of that -- 30 reps by 15 columns is a few KB -- but "far short" is not
# "guaranteed", and a silently truncated cell would read as a half-empty board.
MAX_KNOCKS_CHARS = 45_000


def send_knocks(rows, day: Optional[dt.date] = None, *, time_tracker=None,
                dry_run: bool = False, office_key: str = "",
                log=print) -> Dict:
    """Hand over one day of disposition rows, raw.

    Separate call, separate failure. A SaraPlus sweep that works must not be
    lost because OwnerVille was slow, and a knocks read that works must not be
    thrown away because a credit-check pass failed -- they are different
    sources with different outages.
    """
    day = day or C.today()
    rec = _endpoint(office_key)
    body = {
        "office_key": rec["office_key"],
        "key": rec["relay_key"],
        "day": day.isoformat(),
        "knocks_rows": rows,
        "knocks_time_tracker": time_tracker or [],
        "agent": AGENT_VERSION,
        # ...and which RELEASE that agent is on. See agent_release().
        "agent_release": agent_release(),
        # ...and whether the onboarding board is ARMED here, so the Hub side
        # can stand down for this office. See onboarding_on().
        "onboarding_on": onboarding_on(),
        "onboarding_steps": onboarding_steps(),
        "local_time": dt.datetime.now().isoformat(timespec="seconds"),
    }
    # THE SAME ANSWERS RIDE HERE TOO. For an office with no SaraPlus this is
    # the only call it ever makes, so leaving them off the knocks hand-over
    # meant its request reached us on no call at all.
    _add_requests(body, rec)
    # AND WHAT THIS MACHINE IS. Same reason: everything we know about an
    # office's computer -- which agent it runs, whether it is a laptop,
    # whether it can sleep -- rode only on the credit-check payload, so for a
    # Box, Energy Wells or NDS office we knew NOTHING. laptop_offices()
    # answered "none" while two such offices were entirely unexamined, which
    # is the same false all-clear that hid Cyrus's outage on 2026-09-15.
    body["machine"] = machine_id()
    body["machine_name"] = machine_label()
    body["desktop"] = is_desktop()
    body["os"] = platform.system() or ""
    body["never_sleeps"] = _never_sleeps()
    # And whether it comes back after a restart. Box/NDS offices only ever
    # make THIS call, so without it Carlos's answer had nowhere to ride.
    body["auto_login"] = _auto_login()
    body["filevault"] = _filevault()
    body.update(_recovery_facts())

    payload_json = json.dumps(body)
    if len(json.dumps(rows)) > MAX_KNOCKS_CHARS:
        raise RelayError(
            "Today's knocks are too large to send in one go (%d reps). Please "
            "tell the reporting team -- this needs splitting on our end."
            % len(rows))

    if dry_run:
        log("dry run -- would send %d knock row(s) for %s" % (len(rows), body["day"]))
        return {"ok": True, "dry_run": True}

    raw = _post(rec["relay_url"], payload_json.encode("utf-8"))
    try:
        out = json.loads(raw)
    except ValueError:
        snippet = " ".join(raw.split())[:120]
        raise RelayError(
            "The reporting server sent back a web page instead of a reply, "
            "which means it is not set up correctly on our end -- please tell "
            "the reporting team. Nothing is lost. (It said: %s)" % snippet)
    if not out.get("ok"):
        raise RelayError("The reporting server did not accept the knocks: %s"
                         % str(out.get("error") or "no reason given"))
    log("sent %d knock row(s) for %s" % (len(rows), body["day"]))
    return out


# --- telling us what broke, without a Zoom ---------------------------------
# An office that stops relaying shows up as SILENCE. We learn THAT it stopped
# from the quiet nudge, and nothing at all about WHY -- which on 2026-09-12
# meant working out Cyrus's outage by elimination while he sat on a call.
# Multiply that by office #12 and the rollout stops scaling.
#
# So the laptop reports its own faults up the same one-way pipe it already
# uses. Same key, same endpoint, same guarantee about what travels.

# Anything matching these is stripped before a fault leaves the machine. A
# crash message is the one place a password reliably turns up as plain text --
# patchright prints the arguments it was called with -- and a diagnostic that
# leaks the thing this whole design protects would be a bad trade.
_SECRET_KEYS = ("password", "passwd", "pwd", "secret", "token", "key")


def _scrub(text: str, rec: Optional[Dict] = None) -> str:
    """Remove this office's own secrets from a message before sending it."""
    out = str(text or "")
    try:
        cr = C.creds()
    except Exception:  # noqa: BLE001 — no creds saved yet is normal at install
        cr = {}
    secrets = [str(cr.get(k) or "") for k in ("password", "passwd")]
    secrets.append(str((rec or {}).get("relay_key") or ""))
    for s in secrets:
        if s and len(s) >= 4:
            out = out.replace(s, "[removed]")
    # The email is not a secret, but it is the account name and there is no
    # diagnostic value in it -- we already know whose office this is.
    email = str(cr.get("email") or "")
    if email and len(email) >= 4:
        out = out.replace(email, "[their login]")
    # ANY email address, not just theirs. A traceback can carry a customer's,
    # and "no customer data leaves the laptop" is a promise worth keeping
    # literally rather than approximately.
    out = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", out)
    # A belt-and-braces pass for anything that LOOKS like a credential in a
    # repr we did not anticipate: key=value where the key smells secret.
    for k in _SECRET_KEYS:
        out = re.sub(r"(?i)\b%s\b(\s*[=:]\s*)(\S+)" % re.escape(k),
                     r"%s\1[removed]" % k, out)
    # 6000, not 1500: Omar's sales grid (2026-10-28) needed the grid's own HTML
    # to be seen before anyone could say why it never loaded, and 1500 cut
    # the evidence off at the row list.
    return out[:6000]


FAULT_SUMMARY_MAX = 600


def report_fault(stage: str, summary: str, detail: str = "",
                 day: Optional[dt.date] = None, log=None,
                 office_key: str = "") -> bool:
    """Tell us something broke here. BEST EFFORT, and NEVER raises.

    This runs inside exception handlers and at the end of a failed install.
    A reporter that can itself throw would turn a diagnosable failure into a
    crash with no message at all -- so every path here swallows, including a
    missing config, an unreachable network and a malformed reply.

    `stage` is the coarse where: "install", "sweep", "knocks", "login".
    `summary` is one line we can read in a channel. `detail` is the traceback
    or command output, trimmed and scrubbed.

    Returns True only if the relay accepted it -- callers may use that to
    decide whether to also tell the person sitting there, but must not depend
    on it.
    """
    try:
        # WHOSE FAULT IS THIS? On a machine running two campaigns, _endpoint()
        # with no key returns the FIRST enrollment -- so Carlos's SaraPlus
        # failure was filed against his BOX office and posted as "carlos's
        # Local Office - something broke sales" (2026-09-16). Wrong office,
        # wrong product, and the one person who could act on it reading about
        # a campaign that has no SaraPlus at all.
        rec = _endpoint(office_key)
    except Exception:  # noqa: BLE001 — not enrolled yet; nothing to report to
        return False
    try:
        body = {
            "office_key": rec["office_key"],
            "key": rec["relay_key"],
            # THE DAY RIDES INSIDE THE FAULT, DELIBERATELY. A relay that has
            # not been redeployed yet does not know what a fault is, and would
            # fall through to its records branch and upsert an EMPTY {} over
            # this office's real day. Without a top-level `day` that older
            # script fails its own format check and does nothing at all, which
            # is exactly the right outcome: a fault report must never be able
            # to damage the numbers.
            "fault": {
                "day": (day or C.today()).isoformat(),
                "stage": str(stage or "")[:40],
                # 600, not 300: the passcode-wall message's second sentence
                # is the instruction ("Sign in THERE and type in the emailed
                # code") and 300 cut it mid-word in Rashad's channel
                # (2026-10-01 10:38). The traceback still rides in `detail`.
                "summary": _scrub(summary, rec)[:FAULT_SUMMARY_MAX],
                "detail": _scrub(detail, rec),
                "agent": AGENT_VERSION,
                "agent_release": agent_release(),
                "onboarding_on": onboarding_on(),
                "onboarding_steps": onboarding_steps(),
                "platform": "%s %s" % (platform.system(), platform.release()),
                "python": platform.python_version(),
            },
            "local_time": dt.datetime.now().isoformat(timespec="seconds"),
        }
        raw = _post(rec["relay_url"], json.dumps(body).encode("utf-8"))
        return bool(json.loads(raw).get("ok"))
    except Exception as e:  # noqa: BLE001 — see docstring
        if log:
            log("could not report the fault upstream: %s" % type(e).__name__)
        return False



# --- the SaraPlus code, from Lucy 1 (code_answer) ----------------------------
# The ask rides the fault road, which every relay already takes; the answer
# needs `code_poll`, which only a redeployed relay knows. An older one answers
# "bad day" -- read as UNSUPPORTED, so the Mac falls back to the DM it always
# sent instead of waiting nine minutes for nothing.
CODE_READY, CODE_WAITING, CODE_NONE, CODE_UNSUPPORTED = (
    "ready", "waiting", "none", "unsupported")


def request_code(since: dt.datetime, office_key: str = "", log=None,
                 service: str = "saraplus") -> bool:
    """Tell Lucy 1 this Mac is on a code screen (SaraPlus or Sterling),
    asked at `since`."""
    from automations.icd_alerts import code_answer as CA
    return report_fault(CA.REQUEST_STAGE, CA.summary_for(since, service),
                        log=log, office_key=office_key)


def poll_code(since: dt.datetime, office_key: str = "") -> Dict[str, str]:
    """{'status': ready|waiting|none|unsupported, 'code': ...}. Never raises:
    a network blip is a 'waiting', and the caller's clock decides when to
    stop."""
    try:
        rec = _endpoint(office_key)
        body = {"office_key": rec["office_key"], "key": rec["relay_key"],
                "code_poll": {"since": since.isoformat(timespec="seconds")}}
        out = json.loads(_post(rec["relay_url"], json.dumps(body).encode("utf-8")))
    except Exception:  # noqa: BLE001
        return {"status": CODE_WAITING, "code": ""}
    if not out.get("ok"):
        return {"status": CODE_UNSUPPORTED, "code": "",
                "error": str(out.get("error") or "")[:80]}
    status = str(out.get("status") or CODE_WAITING)
    return {"status": status, "code": str(out.get("code") or "")}


def forward_confirmed(office_key: str = "") -> bool:
    """Has Gmail's forward from this office been confirmed on our side?

    USES THE code_poll THE RELAY ALREADY HAS, so no relay redeploy: Lucy 1 keeps
    a 'Code Answers' row with this office, CA.FORWARD_STATE in place of a time,
    and no code. code_poll reads that as "taken"; no row is "waiting". Never
    raises: anything else means not confirmed, and the owner is just asked to
    check again."""
    from automations.icd_alerts import code_answer as CA
    return _state_row(CA.FORWARD_STATE, office_key)


def results_forward_confirmed(office_key: str = "") -> bool:
    """Has Gmail's forward of Sterling RESULTS (to the results inbox) been
    confirmed on our side? Same road as forward_confirmed. Never raises."""
    from automations.icd_alerts import code_answer as CA
    return _state_row(CA.RESULTS_FORWARD_STATE, office_key)


def forward_working(office_key: str = "") -> bool:
    """Have SaraPlus's codes already reached us from this office, so nothing is
    left for the owner to do? Same road as forward_confirmed. Never raises."""
    from automations.icd_alerts import code_answer as CA
    return _state_row(CA.FORWARD_WORKING_STATE, office_key)


def _state_row(state: str, office_key: str = "") -> bool:
    try:
        rec = _endpoint(office_key)
        body = {"office_key": rec["office_key"], "key": rec["relay_key"],
                "code_poll": {"since": state}}
        out = json.loads(_post(rec["relay_url"], json.dumps(body).encode("utf-8")))
    except Exception:  # noqa: BLE001
        return False
    return bool(out.get("ok")) and out.get("status") == "taken"


def report_forward(address: str, office_key: str = "", log=None,
                   service: str = "saraplus") -> bool:
    """Send home the address SaraPlus (or, with service="sterling", Sterling)
    mails this office's codes to.

    NOT report_fault, ON PURPOSE: that scrubs every email address, and this
    message is nothing but one -- typed by the owner during setup so Lucy 1
    can match their forwarded codes (code_forward, code_answer). The fault
    road is still the one used, so no relay redeploy is needed for it. Never
    raises."""
    from automations.icd_alerts import code_answer as CA
    try:
        rec = _endpoint(office_key)
    except Exception:  # noqa: BLE001 -- not enrolled yet
        return False
    try:
        body = {
            "office_key": rec["office_key"],
            "key": rec["relay_key"],
            "fault": {
                "day": C.today().isoformat(),
                "stage": CA.FORWARD_STAGE,
                "summary": CA.forward_summary(address, service),
                "detail": "",
                "agent": AGENT_VERSION,
                "agent_release": agent_release(),
                "onboarding_on": onboarding_on(),
                "onboarding_steps": onboarding_steps(),
                "platform": "%s %s" % (platform.system(), platform.release()),
                "python": platform.python_version(),
            },
            "local_time": dt.datetime.now().isoformat(timespec="seconds"),
        }
        raw = _post(rec["relay_url"], json.dumps(body).encode("utf-8"))
        return bool(json.loads(raw).get("ok"))
    except Exception as e:  # noqa: BLE001
        if log:
            log("could not send the code-forward address: %s" % type(e).__name__)
        return False

def send(records: Dict[str, int], day: Optional[dt.date] = None, *,
         sales: Optional[Dict] = None, dry_run: bool = False,
         office_key: str = "", log=print, credit: Optional[Dict] = None,
         lines: Optional[Dict] = None) -> Dict:
    """POST one sweep's totals. Returns the decoded reply, or raises RelayError
    with something an owner can act on."""
    day = day or C.today()
    rec = _endpoint(office_key)
    body = payload(records, day, rec, sales=sales, credit=credit, lines=lines)

    if dry_run:
        log("dry run -- would send %d rep(s) with credit checks and %d with "
            "sales for %s" % (len(body["records"]), len(body["sales"]),
                              body["day"]))
        return {"ok": True, "dry_run": True}

    data = json.dumps(body).encode("utf-8")
    try:
        raw = _post(rec["relay_url"], data)
    except ssl.SSLCertVerificationError:
        raise RelayError(
            "This computer cannot verify a secure connection, so it cannot "
            "send. On a Mac this is fixed by opening Applications > Python "
            "3.x and double-clicking 'Install Certificates.command'. Nothing "
            "is lost -- the next run sends today's totals again.")
    except urllib.error.HTTPError as e:
        raise RelayError(
            "The reporting server refused the update (error %s). Your alerts "
            "may be switched off -- ask the reporting team." % e.code)
    except urllib.error.URLError as e:
        # The ordinary case: no wifi, asleep, captive portal at a hotel.
        raise RelayError(
            "Could not reach the reporting server (%s). This usually means no "
            "internet connection. Nothing is lost -- the next run sends "
            "today's totals again." % getattr(e, "reason", e))

    try:
        out = json.loads(raw)
    except ValueError:
        # A web page instead of JSON means the relay is mis-deployed on OUR
        # side -- the wrong url, or a deployment made before the script was
        # saved (which answers "Script function not found"). Say so plainly:
        # it is not the office's fault and not something they can fix.
        snippet = " ".join(raw.split())[:120]
        raise RelayError(
            "The reporting server sent back a web page instead of a reply, "
            "which means it is not set up correctly on our end -- please tell "
            "the reporting team. Nothing is lost. (It said: %s)" % snippet)
    if not out.get("ok"):
        raise RelayError("The reporting server did not accept the update: %s"
                         % str(out.get("error") or "no reason given"))
    log("sent %d rep(s) with credit checks, %d with sales, for %s"
        % (len(body["records"]), len(body["sales"]), body["day"]))
    _remember_sales(rec["office_key"], body["day"], body["sales"])
    return out


# ---------------------------------------------------------------------------
# CREDIT CHECKS GO THE MOMENT THEY ARE READ (Megan, 2026-11-13: "how can we get
# these sara alerts to go quicker for everyone?").
#
# A sweep is four SaraPlus passes -- credit checks first, then three sales
# grids -- and until now nothing was sent until all four had finished. The
# credit checks were in hand after ~50 seconds and then waited on the slow
# half: across the 1,281 slow reads of 11/10-11/13 the AT&T sales grid averaged
# 144s against 51s for the credit pass, and a read that passed the 300s
# deadline was thrown away WITH the credit checks it had already read (George
# 4x on his first evening, Nigel 20x in three days).
#
# So the credit checks are sent as soon as their pass is done, and the full
# send still follows when the sales grids are in.
#
# THE RELAY OVERWRITES THE WHOLE ROW, sales included (`body.sales || {}`), and
# it is an Apps Script deployment this code cannot change. An early send with
# no sales would blank the office's sales for the minutes until the full send
# -- and every board and standings post reading the row in that window would
# see an office that had sold nothing. So the early send carries THE SALES
# EXACTLY AS LAST SENT, kept here. The row then differs from the last full
# send only in its credit checks, which is the point.
#
# AND ONLY WHILE THOSE SALES ARE RECENT. An office whose sales half has been
# failing for longer than EARLY_SALES_MAX_AGE_MIN stops sending early, so its
# row goes stale and the existing "this office has gone quiet" checks still
# fire. Otherwise a dead sales read would hide behind fresh credit checks.
# ---------------------------------------------------------------------------
EARLY_SALES_MAX_AGE_MIN = 20
_LAST_SALES_FILE = "last_sales_sent.json"


def _last_sales_path():
    return C.STATE_PATH.parent / _LAST_SALES_FILE


def _remember_sales(office_key: str, day_iso: str, sales: Dict,
                    now: Optional[dt.datetime] = None) -> None:
    """Keep what the full send just handed over. Never raises: a note that
    cannot be written costs the NEXT sweep its early send, nothing else."""
    try:
        C.app_dir()
        _last_sales_path().write_text(json.dumps({
            "office_key": str(office_key or ""), "day": str(day_iso),
            "at": (now or dt.datetime.now()).isoformat(timespec="seconds"),
            "sales": sales}))
    except Exception:  # noqa: BLE001
        pass


def _recent_sales(office_key: str, day_iso: str,
                  now: Optional[dt.datetime] = None) -> Optional[Dict]:
    """The sales last sent for this office TODAY, if recent enough to send
    again unchanged. None means "do not send early" -- first sweep of the day,
    another office's note, or a sales half that has been failing too long."""
    try:
        got = json.loads(_last_sales_path().read_text())
        if (str(got.get("office_key") or "") != str(office_key or "")
                or str(got.get("day") or "") != str(day_iso)):
            return None
        at = dt.datetime.fromisoformat(str(got.get("at") or ""))
        age = ((now or dt.datetime.now()) - at).total_seconds() / 60.0
        if age < 0 or age > EARLY_SALES_MAX_AGE_MIN:
            return None
        sales = got.get("sales")
        return sales if isinstance(sales, dict) else None
    except Exception:  # noqa: BLE001 -- no note, or an unreadable one
        return None


def send_records_early(records: Dict[str, int], day: Optional[dt.date] = None,
                       *, office_key: str = "", log=print,
                       now: Optional[dt.datetime] = None) -> bool:
    """Send the credit checks just read, with the sales as last sent.

    True when it went. False when there was nothing safe to send it with (see
    `_recent_sales`) or the POST did not land -- neither is an error: the full
    send at the end of the sweep hands everything over exactly as before.
    NEVER RAISES. This is a head start, and a head start must not be able to
    cost the read it is ahead of.
    """
    try:
        day = day or C.today()
        rec = _endpoint(office_key)
        sales = _recent_sales(rec["office_key"], day.isoformat(), now=now)
        if sales is None:
            return False
        body = payload(records, day, rec)
        body["sales"] = sales          # verbatim: already shaped by its send
        out = json.loads(_post(rec["relay_url"], json.dumps(body).encode("utf-8")))
        if not out.get("ok"):
            return False
        log("sent %d rep(s) with credit checks EARLY (sales follow)"
            % len(body["records"]))
        return True
    except Exception as e:  # noqa: BLE001
        log("early credit-check send skipped: %s" % type(e).__name__)
        return False
