"""Where one ICD install keeps its credential, its state and its browser.

EVERYTHING IS UNDER THE USER'S HOME, never under the repo. The ICD app may be
installed somewhere the user cannot write, and the repo copy gets replaced on
every update -- a Chrome profile parked inside it would be destroyed by a
`git pull`, and losing the profile is what re-triggers SaraPlus's "new location
or browser" passcode challenge. The profile surviving updates is the whole
reason the challenge fires once instead of every week.

ITS OWN CHROME PROFILE, not the user's. Pointing a launch at the ICD's real
Chrome profile would fight their own browsing, and a profile already held by a
running Chrome blocks the launch outright.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Dict, List, Optional

APP_DIR = Path.home() / ".config" / "lucy-reports"
CREDS_PATH = APP_DIR / "saraplus-creds.json"
OV_CREDS_PATH = APP_DIR / "ownerville-creds.json"
# Set by ov_read when signing in is on hold (failed / locked login).
OV_HOLD_PATH = APP_DIR / "ownerville-login-hold.json"
# A SaraPlus login Lucy has stopped trying (sara_read._sign_in_stop).
SARA_STOP_PATH = APP_DIR / "sara-sign-in-stop.json"
# Present while the OwnerVille password box is checking a new login, so the
# scheduled knocks read does not open the same browser profile at once.
OV_SIGNIN_LOCK = APP_DIR / "ownerville-signin-in-progress"
# My Service Cloud: what a Box office uses for sales, as AT&T uses SaraPlus.
# Same contract as the other two -- written on the office's own machine, never
# sent anywhere.
SC_CREDS_PATH = APP_DIR / "servicecloud-creds.json"
# AppStream: only for an office that has Lucy push its resumes from this
# computer (Carlos 2026-10-05). THEIR login, which sees only their own
# office -- and a push can only reach what the account can see.
AS_CREDS_PATH = APP_DIR / "appstream-creds.json"
# Sterling (First Advantage): only for an office whose admin sends background
# checks from the office admin page (Megan 2026-11-04). The ICD's OWN Sterling
# login, typed once on this computer (sterling_setup) -- never sent anywhere.
STERLING_CREDS_PATH = APP_DIR / "sterling-creds.json"
# ITS OWN PROFILE, and one that must NEVER be rotated away automatically.
# sara_read throws a wedged SaraPlus profile out and signs in again, because a
# SaraPlus login needs only an email and a password. This profile IS the
# two-factor session: discarding it does not cost a retry, it costs the office
# owner standing at their Mac with an authenticator. A dead session here has
# to ASK, not self-heal.
SC_PROFILE_DIR = APP_DIR / "chrome-profile-sc"
# HELD WHILE SOMEBODY IS SIGNING IN AT THE KEYBOARD.
#
# Chromium will not open one profile twice, and the sweep opens this exact
# directory every two minutes. So a sign-in window sitting open while its
# owner finds their phone and types six digits is racing the sweep -- and
# whichever loses, the office is told nothing useful. Carlos ran the link on
# 2026-09-16 and his session still came back signed out.
#
# The sweep is the one that yields: it runs again in two minutes and has
# nothing to lose, whereas the person at the keyboard has an authenticator
# code that expires.
SC_SIGNIN_LOCK = APP_DIR / "sc-signin.lock"

# THE SAME FOR SARAPLUS. Its Chrome profile is opened by the sweep every
# couple of minutes, and Chromium will not open one profile twice -- so a
# person part-way through a passcode challenge is racing a background job
# for the profile they are typing into.
SARA_SIGNIN_LOCK = APP_DIR / "sara-signin.lock"
# Long enough for a phone to be found and a code typed, short enough that a
# crashed sign-in cannot mute the sweep for the afternoon.
SC_SIGNIN_LOCK_MINUTES = 10
SARA_SIGNIN_LOCK_MINUTES = 15   # a passcode has to arrive by email first
# Optix (optixtogo.verizon.com): a Verizon office's knocks, as OwnerVille is
# AT&T's. Its own profile for the same reason as Service Cloud's: the profile
# IS the Verizon SSO session (Nico Murrugarra, 2026-11-06).
OPTIX_CREDS_PATH = APP_DIR / "optix-creds.json"
OPTIX_PROFILE_DIR = APP_DIR / "chrome-profile-optix"
OPTIX_SIGNIN_LOCK = APP_DIR / "optix-signin.lock"
OPTIX_SIGNIN_LOCK_MINUTES = 10
# The Optix read opens a VISIBLE window on the office's machine (Megan
# 2026-11-06), so it runs every 10 minutes, not every 2-minute sweep -- 30
# pop-ups an hour on the owner's screen would be a cost they feel. Still 4x
# Nico's own 40-minute posts, and the knock board posts every 15-30.
OPTIX_EVERY_MINUTES = 10
OPTIX_LAST_READ = APP_DIR / "optix-last-read"
INSTALL_PATH = APP_DIR / "install.json"
STATE_PATH = APP_DIR / "state.json"
PROFILE_DIR = APP_DIR / "chrome-profile"
# A SEPARATE profile from SaraPlus's, so the two never fight over a locked
# profile directory. Note this is NOT a separate OwnerVille session -- that
# lives on the server, one per machine -- which is fine here precisely because
# this read never impersonates: an owner reading their own office cannot
# retarget anybody's session, including their own if they are signed in in
# their normal browser at the same time.
OV_PROFILE_DIR = APP_DIR / "chrome-profile-ov"
# Its own profile too: the resume push holds a browser open for minutes, and
# it must never lock the profile a knocks read or a SaraPlus sweep needs.
AS_PROFILE_DIR = APP_DIR / "chrome-profile-as"
# Sterling's own profile: its "Remember me" lives here, so a remembered
# computer is not asked for an emailed code on every run.
STERLING_PROFILE_DIR = APP_DIR / "chrome-profile-sterling"
LOG_PATH = APP_DIR / "agent.log"

# The service filter and grid that carry credit checks. Imported rather than
# retyped so a SaraPlus change is fixed in ONE place for every report here.
from automations.shared.saraplus import (  # noqa: E402
    AGENT_ROW_INTERNET, COL_INTERNET, GRID_INTERNET,
)

SERVICE_INTERNET = "AT&T Internet"


def campaign() -> str:
    """This office's campaign, from install.json. Defaults to AT&T.

    An office enrolled before campaigns existed has no campaign recorded and
    IS on AT&T -- every one of them was. Defaulting the other way would take
    Kash's and Cyrus's credit checks away the moment they updated.
    """
    try:
        return str(install().get("campaign") or "att").strip().lower()
    except Exception:  # noqa: BLE001
        return "att"


# The OwnerVille campaign ids, matching disposition_signup.CAMPAIGNS. These
# are what `invD2DClientId` takes; the campaign KEY is ours, the id is theirs.
CAMPAIGN_IDS = {"att": "3", "energy": "40", "nds": "1",
                "b2b_att": "2", "b2b_box": "16", "nds_oof": "1",
                "quantum": "7", "tmobile": "9"}

# KNOCKS ONLY: offices whose reps knock a different campaign than the one the
# office is enrolled as. Sales, credit checks, alerts and texts keep the
# enrolled campaign; only the OwnerVille knocks read changes.
#   nigel -- enrolled AT&T, his reps moved to NDS. From 12/07 his AT&T grid is
#            empty and NDS had 17 reps on 12/21 (Eve, 2026-12-22). His OWN
#            login is not offered NDS, only "RES AT&T" and "RES-ATT-Quantum
#            Fiber": pinned to NDS his page drew no grid all of 12/23. Quantum
#            (7) returns the same reps as NDS (probed 12/23), and he has it.
KNOCKS_CAMPAIGN = {"nigel": "quantum"}


# KNOCKS ONLY, READ AS WELL: the office's reps are split between campaigns and
# its board is all of them together. Mirrors knocks_pull.ALSO_KNOCKS.
#   aya -- 12/23 had 11 reps on T-Mobile and two still on AT&T (Eve, 12/28).
ALSO_KNOCKS = {"aya": ("tmobile",)}


def also_knocks(rec: Optional[Dict]) -> tuple:
    """The other campaigns whose knocks go on this enrollment's board."""
    return ALSO_KNOCKS.get(str((rec or {}).get("office_key") or "").strip().lower(), ())


def knocks_campaign(rec: Optional[Dict]) -> str:
    """The campaign this enrollment's KNOCKS are read under."""
    rec = rec or {}
    key = str(rec.get("office_key") or "").strip().lower()
    return KNOCKS_CAMPAIGN.get(key) or str(rec.get("campaign") or "att")


def campaign_id() -> str:
    """The invD2DClientId to pin, or "" when we do not know one.

    Empty means read unpinned, which is what every office did before today and
    is right for an owner who runs exactly one campaign -- there is nothing
    for the session to be sticky ABOUT.
    """
    return CAMPAIGN_IDS.get(campaign(), "")


# NDS IS AT&T (Megan, 2026-09-15), so it has a SaraPlus account like any
# other AT&T campaign. It sat here because it is not the fiber campaign, and
# "not fiber" got read as "not AT&T" -- its own Tableau workbook is called
# NDS-SNRES-ATT-OOFWorkbook and its board is "ATT NDS Team". An NDS office
# enrolling was never asked for a SaraPlus login and could never have had a
# credit check or a sale read, with nothing reporting a fault.
NO_SARAPLUS = ("energy", "b2b_box", "verizon")

# WHO READS KNOCKS FROM VERIZON OPTIX INSTEAD OF OWNERVILLE (Megan 2026-11-06).
# These offices have no OwnerVille login at all -- asking for one is how an
# install dies at step 6.
OPTIX_CAMPAIGNS = ("verizon",)


def uses_optix() -> bool:
    """Does ANY active campaign on this machine read Optix?"""
    rows = active_enrollments() if enrollments() else []
    if not rows:
        return campaign() in OPTIX_CAMPAIGNS
    return any(str(r.get("campaign") or "att").strip().lower()
               in OPTIX_CAMPAIGNS for r in rows)

# WHO USES MY SERVICE CLOUD. Box only, for now -- Megan 2026-09-15, from
# Ryan's own screenshot. Energy Wells and NDS are still board-only, and
# guessing them in here would ask two offices for a login they do not have,
# which is the mistake that cost Carlos his SaraPlus question.
SERVICECLOUD_CAMPAIGNS = ("b2b_box",)

# WHO SELLS TO BUSINESSES. Megan 2026-10-01: "any B2B enrollment regardless
# of campaign should get B2B wording" -- the call-outs say owners, gatekeepers
# and storefronts instead of doors and neighborhoods for every one of these.
# A campaign key starting with "b2b" counts even if it is not listed yet.
B2B_CAMPAIGNS = ("b2b_att", "b2b_box")


def is_b2b_campaign(campaign) -> bool:
    key = str(campaign or "").strip().lower()
    return key in B2B_CAMPAIGNS or key in SERVICECLOUD_CAMPAIGNS or key.startswith("b2b")


def uses_servicecloud() -> bool:
    """Does ANY campaign on this machine sign into My Service Cloud?

    Any, not the first: install() returns rows[0], and a machine running two
    campaigns answered for the wrong one until 2026-09-15.
    """
    rows = enrollments()
    if not rows:
        return campaign() in SERVICECLOUD_CAMPAIGNS
    rows = active_enrollments()
    return any(str(r.get("campaign") or "att").strip().lower()
               in SERVICECLOUD_CAMPAIGNS for r in rows)


def sc_creds() -> Dict[str, str]:
    """This machine's My Service Cloud login, or {} if it has none."""
    if not SC_CREDS_PATH.exists():
        return {}
    try:
        return json.loads(SC_CREDS_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_sc_creds(email: str, password: str) -> "Path":
    SC_CREDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SC_CREDS_PATH.write_text(json.dumps({"email": email,
                                         "password": password}))
    try:
        SC_CREDS_PATH.chmod(0o600)   # no-op on Windows, and that is fine
    except OSError:
        pass
    return SC_CREDS_PATH


def uses_saraplus() -> bool:
    """Does this office have a SaraPlus account at all?

    AT&T is the only campaign on SaraPlus (Megan 2026-09-15). A Box or Energy
    Wells office has no account to sign into, so the whole credit-check and
    sales half of the agent does not apply to them -- it is not switched off,
    it was never theirs.
    """
    # ANY ENROLLMENT, not the first one. install() returns rows[0], so on a
    # machine running two campaigns this asked the wrong record: Carlos's Box
    # campaign was first, so his B2B AT&T install was told this office has no
    # SaraPlus, never asked for his login, and his credit checks could never
    # be read (2026-09-15). A machine "uses SaraPlus" if anything on it does.
    rows = enrollments()
    if not rows:
        return campaign() not in NO_SARAPLUS
    return any(str(r.get("campaign") or "att").strip().lower() not in NO_SARAPLUS
               for r in rows)
LOGIN_URL = "https://ui.saraplus.com"


def app_dir() -> Path:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    return APP_DIR


def creds() -> Dict[str, str]:
    """{'email', 'password'} typed in by the ICD on this machine.

    Raises with the fix in plain English -- a non-technical owner reads this
    error, not us.
    """
    env_user = os.environ.get("SARA_PLUS_EMAIL")
    env_pass = os.environ.get("SARA_PLUS_PASSWORD")
    if env_user and env_pass:
        return {"email": env_user, "password": env_pass}
    if not CREDS_PATH.exists():
        raise RuntimeError(
            "No SaraPlus login saved yet on this computer. Open the alerts app "
            "and enter your SaraPlus email and password.")
    data = json.loads(CREDS_PATH.read_text())
    missing = [k for k in ("email", "password") if not data.get(k)]
    if missing:
        raise RuntimeError(
            "The saved SaraPlus login is incomplete (missing %s). Open the "
            "alerts app and enter it again." % ", ".join(missing))
    return {"email": data["email"], "password": data["password"]}


def save_creds(email: str, password: str) -> Path:
    """Write the login this machine will use. 0600 where the OS supports it.

    The password stays on this machine and is never relayed: the whole reason
    the read happens here is so it never has to travel.
    """
    app_dir()
    CREDS_PATH.write_text(json.dumps({"email": email, "password": password}))
    try:
        CREDS_PATH.chmod(0o600)      # no-op on Windows, and that is fine
    except OSError:
        pass
    # A person just typed it: try it, even if it is the same password.
    try:
        SARA_STOP_PATH.unlink()
    except OSError:
        pass
    return CREDS_PATH


def ownerville_creds() -> Dict[str, str]:
    """{'username', 'password'} for this owner's OWN OwnerVille login.

    THEIR login, never ours. An owner's account sees their own office natively,
    so the knocks read needs no impersonation at all -- which deletes the
    single flakiest step in the knocks stack (the one that once returned
    Calvin's seven reps under Kash's heading, and the read-only probe that
    stranded a session and fed Raf an impersonated board twice in one
    afternoon). Two machines on one OwnerVille login do not evict each other;
    the one-session rule is per box, across processes.
    """
    env_user = os.environ.get("OWNERVILLE_USERNAME")
    env_pass = os.environ.get("OWNERVILLE_PASSWORD")
    if env_user and env_pass:
        return {"username": env_user, "password": env_pass}
    if not OV_CREDS_PATH.exists():
        raise RuntimeError(
            "No OwnerVille login saved yet on this computer. Open the alerts "
            "app and enter your OwnerVille username and password.")
    data = json.loads(OV_CREDS_PATH.read_text())
    missing = [k for k in ("username", "password") if not data.get(k)]
    if missing:
        raise RuntimeError(
            "The saved OwnerVille login is incomplete (missing %s). Open the "
            "alerts app and enter it again." % ", ".join(missing))
    return {"username": data["username"], "password": data["password"]}


def ov_refused_path() -> Path:
    """Which saved login OwnerVille refused when a person typed it."""
    return OV_HOLD_PATH.with_name("ownerville-refused.txt")


def save_ownerville_creds(username: str, password: str) -> Path:
    """Saved beside the SaraPlus one, and just as local. Neither is relayed."""
    app_dir()
    OV_CREDS_PATH.write_text(json.dumps({"username": username,
                                         "password": password}))
    try:
        OV_CREDS_PATH.chmod(0o600)
    except OSError:
        pass
    # A person just entered the login: try it now, even if it is the same
    # password -- that is what they do after OwnerVille unlocks the account.
    for path in (OV_HOLD_PATH, ov_refused_path()):
        try:
            path.unlink()
        except OSError:
            pass
    return OV_CREDS_PATH


def appstream_creds() -> Dict[str, str]:
    """{'username', 'password'} for this office's OWN AppStream login, or {}.

    Empty is a normal answer: most offices do not push resumes from here.
    """
    if not AS_CREDS_PATH.exists():
        return {}
    try:
        data = json.loads(AS_CREDS_PATH.read_text())
    except (OSError, ValueError):
        return {}
    if not (data.get("username") and data.get("password")):
        return {}
    return {"username": data["username"], "password": data["password"]}


def save_appstream_creds(username: str, password: str) -> Path:
    app_dir()
    AS_CREDS_PATH.write_text(json.dumps({"username": username,
                                         "password": password}))
    try:
        AS_CREDS_PATH.chmod(0o600)
    except OSError:
        pass
    return AS_CREDS_PATH


def sterling_creds() -> Dict[str, str]:
    """{'username', 'password'} for this office's Sterling login, or {}."""
    if not STERLING_CREDS_PATH.exists():
        return {}
    try:
        data = json.loads(STERLING_CREDS_PATH.read_text())
    except (OSError, ValueError):
        return {}
    if not (data.get("username") and data.get("password")):
        return {}
    return {"username": data["username"], "password": data["password"]}


def save_sterling_creds(username: str, password: str) -> Path:
    app_dir()
    STERLING_CREDS_PATH.write_text(json.dumps({"username": username,
                                               "password": password}))
    try:
        STERLING_CREDS_PATH.chmod(0o600)
    except OSError:
        pass
    return STERLING_CREDS_PATH


def install() -> Dict:
    """THE FIRST enrollment on this machine. Kept for everything that still
    thinks one computer means one office -- which was true until an ICD ran
    two campaigns."""
    rows = enrollments()
    return rows[0] if rows else {}


def _install_raw() -> Dict:
    if not INSTALL_PATH.exists():
        return {}
    try:
        return json.loads(INSTALL_PATH.read_text())
    except (OSError, ValueError):
        return {}


# KEYS PAUSED FROM OUR SIDE. The enrollment stays on their disk (so turning
# it back on is deleting a line here + a release), but the sweep skips it:
# no sign-in, no read, no window popping up asking for a login. Ships with
# the self-update, so it reaches a machine we cannot touch.
#   jamis10 -- Jamis's Box key. He has not launched Box yet and Lucy kept
#              trying to sign into his My Service Cloud (Jamis to Megan,
#              2026-10-20). His AT&T key `jamis` keeps running.
#   carlos  -- Carlos's Box key. He is done selling Box (Megan, 2026-10-22)
#              and his machine kept asking for the My Service Cloud login.
#              His AT&T B2B key `carlos-b2batt` keeps running.
PAUSED_KEYS = frozenset({"jamis10", "carlos"})

# SARAPLUS ONLY, knocks stay. SaraPlus allows ONE login per account at a time,
# and Tre (2026-11-02, Raf: "tell LUCY to log off of his sara moving forward")
# needs his own login free to sell -- every Lucy sign-in bumps him. A key here
# is never read, signed into, kept alive overnight or probed on SaraPlus; its
# OwnerVille knocks board and texts carry on. Not PAUSED_KEYS: that would stop
# his TeleMapper board too, which he asked to keep.
# Aya (Megan, 2027-01-01): the office moved to T-Mobile, which SaraPlus does not
# carry. Her knocks (T-Mobile + AT&T) and texts stay on.
SARA_PAUSED_KEYS = frozenset({"tre", "aya"})

# WAITING FOR SARAPLUS, not opted out: offices enrolled before their SaraPlus
# account existed (Nigel 2026-11-06: "we're still waiting on Sara to activate
# so we just need OV"). Paused exactly like the list above -- UNTIL the owner
# runs the SaraPlus walkthrough (docs/sara-first-login.html -> `run
# --set-login`) and it proves the login: that writes SARA_ACTIVATED_PATH on
# the machine and the pause lifts itself. Nobody edits this file at that
# moment (Megan: "this needs to be auto ran as much as possible").
SARA_WAITING_KEYS = frozenset()  # nigel lifted 2026-11-06 15:25: his install-time sign-in passed (hidden read)
SARA_ACTIVATED_PATH = APP_DIR / "sara-activated.txt"


def sara_activated_here() -> bool:
    return SARA_ACTIVATED_PATH.exists()


def mark_sara_activated(note: str = "") -> Path:
    app_dir()
    SARA_ACTIVATED_PATH.write_text(note or "set-login proved the SaraPlus login")
    return SARA_ACTIVATED_PATH


def sara_paused(key) -> bool:
    k = str(key or "").strip().lower()
    if k in SARA_PAUSED_KEYS:
        return True
    return k in SARA_WAITING_KEYS and not sara_activated_here()


def sara_paused_here() -> bool:
    """True when ANY enrollment on this machine is in SARA_PAUSED_KEYS: the
    SaraPlus login is one per machine, so one paused office pauses it all."""
    try:
        return any(sara_paused(r.get("office_key")) for r in enrollments())
    except Exception:  # noqa: BLE001
        return False

# OFFICES ON THE THREE CREDIT-CHECK ALERTS (Carlos 2026-10-22, option A):
# "got someone on the tablet" / "got a credit check" / "got a passed credit
# check", failed checks never posted. OPT-IN: each owner answered YES to
# Lucy's DM; an office that did not answer keeps today's single line. ONE
# list for both halves -- the laptop reads the extra 'Wireless' pass only for
# these (every other office's sweep stays as fast as it was), and the poster
# switches the wording only for these.
CREDIT_TIER_KEYS = frozenset({
    "carlos-b2batt", "jairo15", "drew", "jacob", "tre", "jamis", "eveliz",
    "valeria", "colten",                        # YES 2026-10-22
    "maxamad", "kash",                          # YES 2026-10-23
    "jennifer", "jennifer-att",                 # YES 2026-10-23 (her form minted both keys)
    "aya",                                      # YES 2026-10-26
})


def credit_tiers_wanted(office_key: str) -> bool:
    return str(office_key or "").strip().lower() in CREDIT_TIER_KEYS


# Offices whose group text also lists the reps on a zero BY NAME. Opt-in: it
# calls people out in front of their group, so only the owner who asked gets it.
ZERO_NAMES_KEYS = frozenset({
    "ryan",                                     # asked 2026-11-04
})


def zero_names_wanted(office_key: str) -> bool:
    return str(office_key or "").strip().lower() in ZERO_NAMES_KEYS


# Offices whose text-group standings ALSO post to their Slack channel, every
# N sales (each time TOTALS crosses the next multiple). Opt-in per office.
SLACK_STANDINGS_EVERY = {
    "jairo15": 3,                               # Jairo, asked 2026-11-12
}


def slack_standings_every(office_key: str) -> int:
    return int(SLACK_STANDINGS_EVERY.get(str(office_key or "").strip().lower(), 0))


def credit_tiers_here() -> bool:
    """Does any office this machine relays for want the three alerts?"""
    return any(credit_tiers_wanted(r.get("office_key"))
               for r in active_enrollments())


def nds_here() -> bool:
    """Does this machine relay an NDS office? Those count their lines off the
    Wireless grid (Carlos 2026-10-22)."""
    return any(str(r.get("campaign") or "").strip().lower() == "nds"
               for r in active_enrollments())


# WHO COUNTS LINES OFF THE WIRELESS GRID. NDS first (Carlos 2026-10-22); B2B
# AT&T joined 2026-10-23 (Sebastian Avellaneda: Rodolfo Bazan's "2 NL" was 1
# port + 1 upgrade, and Jorge Hernandez's "1 Up" was an Internet Air). The
# office key backs up the campaign: carlos-b2batt is the room that asked, and
# it must not depend on what his install form wrote in the campaign field.
WIRELESS_LINE_CAMPAIGNS = ("nds", "b2b_att")
WIRELESS_LINE_KEYS = frozenset({"carlos-b2batt"})


def wireless_lines_wanted(rec: Optional[Dict]) -> bool:
    rec = rec or {}
    return (str(rec.get("campaign") or "").strip().lower() in WIRELESS_LINE_CAMPAIGNS
            or str(rec.get("office_key") or "").strip().lower() in WIRELESS_LINE_KEYS)


def wireless_lines_here() -> bool:
    """Does any office this machine relays for count lines off Wireless?"""
    return any(wireless_lines_wanted(r) for r in active_enrollments())


def active_enrollments() -> "List[Dict]":
    """enrollments() minus PAUSED_KEYS -- what the sweep should walk.

    A SEPARATE CALL, not a filter inside enrollments(): save/drop rewrite the
    install file from enrollments(), and a filtered list there would delete a
    paused key from their disk for good.
    """
    return [r for r in enrollments()
            if str(r.get("office_key", "")).strip().lower() not in PAUSED_KEYS]


def base_office_key(key: str) -> str:
    """The OFFICE an enrolment key belongs to, whichever way its campaign is
    spelt. "" when there is nothing to reduce.

    AN OFFICE CAN RUN MORE THAN ONE CAMPAIGN and each is its own enrolment
    key, but some things belong to the OFFICE and not to the campaign -- the
    onboarding board most of all: one office, one board, whichever campaign a
    new start is hired under.

    THE SUFFIX IS SPELT TWO WAYS, and that is the whole reason this exists:

        carlos-b2batt   jennifer-att   khalil-nds      a dash
        jamis10                                        trailing digits

    `key.split("-")[0]` was the rule, which handles the first shape and not
    the second -- so a machine enrolled for `jamis10` asked for an onboarding
    board under that name, there is no workbook by it, and the board read as
    EMPTY. Silence, not an error: a board with nobody on it looks exactly like
    an office with nothing to do, which is how this package has already lost
    three columns for a week ([[feedback_empty_means_proven_zero]]).

    THE BASE IS ALWAYS LETTERS. `enroll.office_key_for` mints it as
    `re.sub(r"[^a-z]", "", first.lower())` -- the owner's first name, letters
    only -- so the leading run of lowercase letters IS the office, and nothing
    legitimate is a bare number. A key that starts with something else is left
    alone rather than guessed at: reducing it to "" would read some other
    office's board, and the one thing worse than no answer is a confident
    wrong one.
    """
    import re
    said = str(key or "").strip().lower()
    m = re.match(r"[a-z]+", said)
    return m.group(0) if m else said


def enrollments() -> "List[Dict]":
    """Every campaign this machine relays, one record each.

    AN OFFICE CAN RUN MORE THAN ONE CAMPAIGN and enrol them independently
    (Megan 2026-09-15). Each is its own reporting unit: its own relay key, its
    own channels, its own cadence, its own board -- so each is its own record
    here, and the sweep walks them.

    TWO SHAPES ON DISK, because Kash and Cyrus already have the old one. A
    plain object is a single enrollment and reads as a list of one; a list is
    the multi-campaign shape. Nothing has to be migrated, and an office that
    never runs a second campaign never grows the second shape.
    """
    raw = _install_raw()
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict) and r.get("office_key")]
    if isinstance(raw, dict) and raw.get("office_key"):
        return [raw]
    return []


def enrollment_for(office_key: str) -> Dict:
    key = (office_key or "").strip().lower()
    return next((r for r in enrollments()
                 if str(r.get("office_key", "")).strip().lower() == key), {})


def add_enrollment(rec: Dict) -> Path:
    """Add or REPLACE one campaign's enrollment, keeping the others.

    Replace-by-office-key on purpose: re-running the installer with the same
    code is how somebody fixes a bad answer, and it must update that campaign
    rather than give the machine two of it.
    """
    app_dir()
    key = str(rec.get("office_key", "")).strip().lower()
    rows = [r for r in enrollments()
            if str(r.get("office_key", "")).strip().lower() != key]
    rows.append(rec)
    INSTALL_PATH.write_text(json.dumps(rows, indent=2))
    return INSTALL_PATH


def drop_enrollment(office_key: str) -> bool:
    """Stop relaying one campaign, keep the rest.

    Carlos is switching campaigns (Megan 2026-09-15), so an office losing one
    has to be ordinary rather than a reinstall.
    """
    key = (office_key or "").strip().lower()
    rows = enrollments()
    keep = [r for r in rows
            if str(r.get("office_key", "")).strip().lower() != key]
    if len(keep) == len(rows):
        return False
    INSTALL_PATH.write_text(json.dumps(keep, indent=2))
    return True


def save_install(office_key: str, owner: str) -> Path:
    app_dir()
    rec = dict(install())
    rec.update({"office_key": office_key, "owner": owner})
    INSTALL_PATH.write_text(json.dumps(rec, indent=2))
    return INSTALL_PATH


def save_requested_channels(channels) -> Path:
    """Remember where this office asked their alerts to go.

    A REQUEST, not a setting, and a LIST: nothing on this machine can put a
    message in a Slack channel, and an office can want the pings in more than
    one room. Stored here so re-running the installer is how an owner changes
    the answer.
    """
    app_dir()
    rec = dict(install())
    rec["requested_channels"] = [str(c).strip() for c in (channels or [])
                                 if str(c).strip()]
    INSTALL_PATH.write_text(json.dumps(rec, indent=2))
    return INSTALL_PATH


# --- when this office is worth reading ------------------------------------
# THE LAPTOP'S OWN CLOCK IS THE RIGHT ONE. An ICD's machine sits in their
# office, so local time IS office time -- unlike OwnerVille, whose timezone
# field describes the LOGIN and not the office. No timezone has to be
# configured, and nobody has to be asked which one they are in.
#
# SaraPlus is cumulative within a day, so a late start loses nothing: the first
# sweep of the day reads the whole day so far. That makes a narrow window cheap
# and a wide one wasteful -- the Alphalete sweep spent 36 logins before anyone
# knocked a door until its start moved to 10:00.
DAY_START_HHMM = (10, 0)
DAY_END_HHMM = (21, 30)
SATURDAY_END_HHMM = (17, 0)
SELLING_DAYS = (0, 1, 2, 3, 4, 5)      # Mon-Sat; Sunday is not a selling day


# THE SALES BOARD'S HOURS (Megan 2026-09-22): "run them all for their sales
# boards 12-12 with a 2am final catch up sweep", "every day - 7 days a week".
# The selling window above was built for credit-check alerts and ended at
# 17:00 on Saturday, so every Saturday evening was missing from the live
# boards — the morning check caught it: Cyrus 1 live vs 15 settled, Kash 20
# vs 35, Aya 7 vs 15. Sales now read noon to midnight, Sunday included, and a
# close-out after 2am re-reads the finished day (see sales_closeout.py).
#
# Credit-check ALERTS keep the selling window: during the extra hours the
# agent relays fresh sales and the day's last-seen credit checks, so nothing
# new is announced at 11pm or on a Sunday that was not announced before.
SALES_START_HHMM = (12, 0)
SALES_END_HHMM = (23, 59)
SALES_CATCHUP_AFTER_HHMM = (2, 0)

# AFTER MIDNIGHT, KEEP READING THE DAY THAT JUST ENDED (Samuel Acay
# 2026-12-05: "Lucy stopped recording the last lines that the guys made after
# 12 o'clock"). His reps' lines keep landing on the finished day after
# midnight -- Fri 12/4 read 49 at 11:47 PM and 53 at the 2am re-read -- and
# nothing read between the two. For these offices the day just ended is read
# again every NIGHT_READ_EVERY_MIN from midnight until the 2am final, so the
# text group gets the late lines that night (Megan: "he wants it at night").
# Resume-only like the 2am read: no sign-in with nobody at the computer.
# Read off this machine's enrollments, so only an office listed here changes.
LATE_NIGHT_OFFICES = frozenset({"samuel"})
NIGHT_READ_EVERY_MIN = 10


def reads_late_night() -> bool:
    try:
        return any(str(r.get("office_key") or "").strip().lower()
                   in LATE_NIGHT_OFFICES for r in active_enrollments())
    except Exception:  # noqa: BLE001 -- an unreadable install.json reads nothing extra
        return False


# PER-OFFICE EARLIER STARTS, by Python weekday (Mon=0 .. Sun=6). Carlos
# 2026-10-24: "sales alerts can start at 10:30 for NDS" on Saturdays -- his
# AT&T (NDS) office key. Read off this machine's enrollments, so only the
# office that asked is affected; everyone else keeps noon.
SALES_START_OVERRIDES = {"carlos-b2batt": {5: (10, 30)}}


def _sales_start(now: dt.datetime):
    start = SALES_START_HHMM
    try:
        for r in enrollments():
            key = str(r.get("office_key") or "").strip().lower()
            ov = (SALES_START_OVERRIDES.get(key) or {}).get(now.weekday())
            if ov and ov < start:
                start = ov
    except Exception:  # noqa: BLE001 -- an unreadable install.json keeps noon
        pass
    return start


def in_sales_window(now: Optional[dt.datetime] = None) -> bool:
    """Noon to midnight, every day of the week (earlier where an office asked
    -- SALES_START_OVERRIDES)."""
    now = now or dt.datetime.now()
    sh, sm = _sales_start(now)
    start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now.replace(hour=SALES_END_HHMM[0], minute=SALES_END_HHMM[1],
                      second=59, microsecond=999999)
    return start <= now <= end


# PER-OFFICE LATER ENDS for the credit-check (selling) window, by Python
# weekday. Read off this machine's enrollments like the earlier starts above,
# so only the office that asked is affected; everyone else keeps 5pm Saturday.
#   carlos-b2batt -- Carlos 2026-10-24: "have credit checks and sales check
#                    until 11pm on saturdays" (his AT&T / NDS office).
#   steve         -- Steve McElwee, #luxe-chat 2026-10-24: "extend Lucy until
#                    8:30 pm on Saturdays as well".
SELLING_END_OVERRIDES = {"carlos-b2batt": {5: (23, 0)},
                         "steve": {5: (20, 30)},
                         # Omar's reps were still closing at 22:20 ET on
                         # 2026-10-28, an hour after the default end; Megan
                         # was watching sales land with no alert. Mon-Sat.
                         "omar": {d: (23, 0) for d in range(6)},
                         # Raf's own machine (enrolled 2026-11-03): his sales
                         # board on Lucy 1 announced sales until midnight, and
                         # Megan wants nothing to change for him on timing.
                         "raf": {d: (23, 59) for d in range(6)}}


def _selling_end(now: dt.datetime):
    end = SATURDAY_END_HHMM if now.weekday() == 5 else DAY_END_HHMM
    try:
        for r in enrollments():
            key = str(r.get("office_key") or "").strip().lower()
            # A one-off day's own end wins outright: it is the time the owner
            # gave for that date, earlier or later than the usual one.
            once = (EXTRA_SELLING_END.get(key) or {}).get(now.date().isoformat())
            if once:
                return once
            ov = (SELLING_END_OVERRIDES.get(key) or {}).get(now.weekday())
            if ov and ov > end:
                end = ov
    except Exception:  # noqa: BLE001 -- an unreadable install.json keeps the default
        pass
    return end


# ONE-OFF SELLING DAYS, per office key -> ISO dates. That date gets the alert
# hours on the weekday clock (DAY_START to DAY_END, or the office's own
# overrides above), so the sweep may sign SaraPlus back in and the tablet /
# credit-check alerts run. Read off this machine's enrollments like the
# overrides above: only the office that asked is affected. Safe to leave old
# dates here.
#   carlos-b2batt -- Carlos 2026-11-22 (a Sunday, his crew selling): credit
#                    checks on Slack today. His Mac's SaraPlus session had
#                    lapsed overnight, and on a normal Sunday the sweep only
#                    resumes a session (never signs in), so nothing relayed.
#   raf           -- Raf 2026-12-20 (a Sunday, via Megan): "his lucy turned on
#                    today for knock boards / sales until 7:30" Central. The
#                    boards' half of this is offices.EXTRA_FIELD_DAYS.
EXTRA_SELLING_DATES = {"carlos-b2batt": {"2026-11-22", "2026-12-27"},
                       "raf": {"2026-12-20"}}
# When a one-off day STOPS, per office key -> ISO date -> (hour, minute). Left
# out, the date runs to the weekday end. After it the machine goes back to
# reading sales quietly, the same as any evening.
EXTRA_SELLING_END = {"raf": {"2026-12-20": (19, 30)},
                     "carlos-b2batt": {"2026-12-27": (17, 0)}}   # Carlos: "the end time can be 5"


def _extra_selling_day(now: dt.datetime) -> bool:
    return _enrolled_for(EXTRA_SELLING_DATES, now)


def _enrolled_for(table: dict, now: dt.datetime) -> bool:
    """Is any office enrolled on THIS machine listed in `table` for now's date?"""
    day = now.date().isoformat()
    try:
        return any(day in (table.get(
                       str(r.get("office_key") or "").strip().lower()) or ())
                   for r in enrollments())
    except Exception:  # noqa: BLE001 -- an unreadable install.json keeps the default
        return False


# ONE-OFF KNOCKS DAYS, per office key -> ISO dates: the knocks read + relay
# runs that date even outside the alert hours (a Sunday). Nothing POSTS from
# it -- every knocks board and call-out keeps its own field hours, and those
# are off on Sunday -- it only puts the day's rows on the 'ICD Knocks' relay.
#   raf -- Carlos 2026-11-22: his reps knocking on Raf's Ownerville today
#          (the '... GP' names) belong on the NDS knocks board, which reads
#          them off Raf's relay row. Raf's rooms get nothing new.
EXTRA_KNOCKS_DATES = {"raf": {"2026-11-22", "2026-12-27"}}   # 12/27: GP reps onto the NDS board


def extra_knocks_day(now: Optional[dt.datetime] = None) -> bool:
    return _enrolled_for(EXTRA_KNOCKS_DATES, now or dt.datetime.now())


# HOLIDAY KNOCK READS (Megan 2026-12-31: "i want this to be hands off. We
# should follow the hours they want"). Three days before a holiday Lucy asks
# each owner for that day's hours (automations/holiday_hours_ask) and her
# boards follow the answer -- but a board can only draw what THIS computer
# read, and knocks are read in the selling window: from 10:00, Monday to
# Saturday. An owner who said "8 to 12", or who works the 4th on a Sunday,
# got a confirmed answer and a silent board.
#
# So on those dates, and only those, the knocks read runs from
# HOLIDAY_READ_START to HOLIDAY_READ_END, Sunday included. Like
# EXTRA_KNOCKS_DATES it only READS and relays: no SaraPlus sign-in, no credit
# check, no alert. What POSTS is decided on our side, by the hours the owner
# gave. Every office, and no list to keep: the dates are worked out from the
# calendar, the same ones holiday_hours_ask.holidays() asks about
# (holiday_hours_ask/test_answers holds the two together).
HOLIDAY_READ_START_HHMM = (7, 0)
HOLIDAY_READ_END_HHMM = (22, 0)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    """The n-th `weekday` (Mon=0) of a month; n=-1 is the last one."""
    if n > 0:
        first = dt.date(year, month, 1)
        return first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = (dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1))
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def holiday_dates(year: int) -> set:
    """The holiday dates that fall in `year`."""
    thanks = _nth_weekday(year, 11, 3, 4)
    return {dt.date(year, 1, 1), _nth_weekday(year, 5, 0, -1), dt.date(year, 7, 4),
            _nth_weekday(year, 9, 0, 1), thanks, thanks + dt.timedelta(days=1),
            dt.date(year, 12, 24), dt.date(year, 12, 25), dt.date(year, 12, 31)}


def holiday_knocks_now(now: Optional[dt.datetime] = None) -> bool:
    """Is this a holiday date, inside the hours the knocks read stays open?"""
    now = now or dt.datetime.now()
    try:
        return (now.date() in holiday_dates(now.year)
                and HOLIDAY_READ_START_HHMM <= (now.hour, now.minute) <= HOLIDAY_READ_END_HHMM)
    except Exception:  # noqa: BLE001 -- never lose a tick to a calendar sum
        return False


def in_selling_window(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    if now.weekday() not in SELLING_DAYS and not _extra_selling_day(now):
        return False
    start = now.replace(hour=DAY_START_HHMM[0], minute=DAY_START_HHMM[1],
                        second=0, microsecond=0)
    end_h, end_m = _selling_end(now)
    end = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    return start <= now <= end


def today() -> dt.date:
    """The ICD's LOCAL day. SaraPlus reports the day the office is selling, and
    that office is not necessarily in Central -- reading Megan's day here would
    ask for the wrong date in a different timezone with no error anywhere."""
    return dt.date.today()
