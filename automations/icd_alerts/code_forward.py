"""Set up the SaraPlus code forward with the owner, during setup.

WHY (Megan 2026-10-29: "We should build this into the installer to do it with
them on the Zoom if possible"). Lucy can type SaraPlus's emailed code herself
(sara_code + code_answer) -- but only for an office that forwards those code
mails to the reporting inbox, and whose address is on the 'SaraPlus Code Mail'
tab. Asking for that afterwards meant a message to every owner. The moment
SaraPlus first asks THIS computer for a code is the moment the owner is sitting
there with us, so that is when it is asked.

ONLY WHERE SARAPLUS WANTS A CODE. Most accounts sign in without one; they are
never shown this. It is offered by setup when the check hits the code screen,
by finish_setup when this machine has hit it since, and at the end of the
sara-signin line (offer_after_signin): the owner who just typed a code by hand
is the one person sitting at this computer who wants this.

ONLY SARAPLUS'S CODE MAILS, NEVER THE INBOX (Eve 2026-11-02). Gmail's forwarding
screen has a second switch, "Forward a copy of incoming mail", that would send
the owner's whole inbox to ours -- the steps say so in as many words, because
adding the address is on that same screen. The filter is the only thing that
forwards. code_answer.check_forward_scope watches for it going wrong anyway.

THE ADDRESS GOES HOME DELIBERATELY. relay.report_fault scrubs every email
address out of a fault, as it should. This is the one message whose whole point
is an address the owner typed for us, so it is sent with relay.report_forward,
which says so. It lands on the private ICD Faults tab and code_answer (Lucy 1)
moves it onto 'SaraPlus Code Mail' -- never the repo, which is public.

DONE MEANS GMAIL SAID SO (Eve 2026-11-03). Pressing OK used to mark this computer
as set up, whether or not anything had happened in Gmail. Isaiah, Jamis and Trang
all pressed it with no confirmation mail ever reaching us: the owner was told
"Thanks", the offer never came back, and the line went straight to a filter
screen that could not list our address. Now the mark is written only after Lucy 1
has confirmed the forward and the filter step has been shown. The mark has a NEW
FILE NAME so that the old premature ones (sara-code-forward.txt) count for nothing,
which is what brings those offices back at their next hand sign-in.

THE FILTER IS ONLY DONE WHEN A CODE ARRIVES (Eve 2026-11-03). Gmail tells us when
an address is confirmed, but nothing tells us a filter was saved, so OK on the
filter box proved nothing: Luke's address was confirmed, his 11/3 code never came,
and a press of OK would have stopped the asking for good. The mark is now written
only once Lucy 1 has seen a forwarded code (_already_working). Until then every
hand sign-in shows the filter step again. New file name again, so the marks
written on an OK count for nothing.

LUCY MAKES THE FILTER (Megan 2026-11-12). The owner clicks Allow once on a
Google page; Lucy creates the filter through Gmail's API, reads Gmail's filters
back to check it is there, and throws the permission away (gmail_filters). That
read-back IS the proof the filter was saved, so it writes the mark. No Allow, or
Google says no: the hand-built filter box opens, exactly as before.

OFF SINCE 2026-11-16 (Eve: Megan's way, tried live with Milly on 11/12). The
Google page reads as an error ("hasn't verified this app", then a small
"unsafe" link), and owners stop there. Gmail now opens on the filter box from
the start: its own "Add forwarding address" link adds ours, and once Gmail
confirms, Lucy reopens the same box to save it. LUCY_MAKES_FILTER brings the
Allow back.

LUCY CLICKS THROUGH GMAIL (Eve 2026-11-17). 7 of 18 offices never finished,
Kash three times. Tried end to end on a real Gmail: after "Next" Google shows a
NUMBER to tap on the owner's phone, and saving a forwarding filter asks for it
AGAIN -- none of which our steps said. Owners can't be kept on a call, so now
Lucy opens her own Gmail window (gmail_browser): the owner signs in and taps
the number on their phone, Lucy presses everything else, and the filter is
read back from Gmail. LUCY_CLICKS_GMAIL turns it off.

NO HAND STEPS WHEN IT FAILS (Eve 2026-11-17: the hand steps are the ones 7 of
18 owners never finished). Lucy tries once more by herself; if it still fails
the owner is told nothing is needed now and it comes back at the next code,
and we get a "codeforward" fault saying where Gmail stopped -- ours to fix
once, for every office. An owner who didn't sign in or didn't tap the phone is
not a fault: they are just asked again next time. The steps below are only
for a computer with no Lucy browser at all.
"""
from __future__ import annotations

import datetime as dt
import time

from automations.icd_alerts import config as C

REPORTING_INBOX = "alphaletereporting@gmail.com"
SARAPLUS_SENDER = "security.info@saraplus.com"
MARK_PATH = C.APP_DIR / "sara-code-forward-working.txt"

STEPS = (
    "Almost done! Let's forward SaraPlus's code emails to %s.\n\n"
    "Gmail just opened a filter box. Please make sure you're in the %s "
    "account: check the picture at the top right, and switch if it's a "
    "different one.\n\n"
    "1. Click Create filter.\n"
    "2. Click Add forwarding address (blue, next to Forward it to).\n"
    "3. Click Add a forwarding address and PASTE into the box (hold Command "
    "and tap V). We already copied our address for you.\n"
    "4. Click Next. If Google shows a number, tap the same number on your "
    "phone. Then click Proceed and OK.\n\n"
    "Please leave \"Disable forwarding\" selected. \"Forward a copy of incoming "
    "mail\" would send your whole inbox, and we don't want that.\n\n"
    "Click OK here when you're done. Then give Lucy up to 3 minutes to check. "
    "The last step opens by itself.")

# THE WAIT WAS WHERE IT LOOKED FINISHED (Eve 2026-11-04): up to 3 minutes with
# no window and one Terminal line, right before the filter. Close it there and
# the filter never opens.
HOLD_ON = ("Almost done! Please don't close anything.\n\n"
           "Lucy is checking with Gmail. The last step opens by itself.")
OFFER = ("One last thing.\n\n"
         "This lets Lucy type SaraPlus's codes for you from now on. Only "
         "SaraPlus's code emails get forwarded to us. The rest of your inbox "
         "stays private.\n\n")
NOT_ARRIVED = (
    "We haven't heard from Gmail yet, so let's try once more.\n\n"
    "Gmail just opened again. Please check:\n"
    "1. The account at the top right is %s\n"
    "2. Click Create filter, then Add forwarding address, and paste %s (we "
    "copied it again for you). Click Next. If Google shows a number, tap the "
    "same number on your phone. Then Proceed and OK.\n\n"
    "Click OK here when that's done.")
ALL_SET = ("All set! From now on, Lucy types SaraPlus's codes for you.\n\n"
           "Only SaraPlus's code emails are forwarded. The rest of your inbox "
           "stays private.")
TRY_LATER = ("No problem, there's nothing to do right now.\n\n"
             "Lucy couldn't finish this today. She'll try again by herself the "
             "next time SaraPlus asks for a code. We've been told, so we'll "
             "look into it too.")
# NOT "NO PROBLEM" ANY MORE (Eve 2026-12-18). Dana had one step left since 12/9
# and every time she skipped it the box said there was nothing to do.
NUDGE = ("SaraPlus logged Lucy out, so your sales stopped updating.\n\n"
         "Sign in to Gmail now so this stops happening. It takes 1 minute:\n\n"
         "1. Click Open Gmail and sign in to %s.\n"
         "2. If your phone shows a number, tap the same number.\n\n"
         "Lucy does the rest and closes the window by herself.")
MISSING = ("One step is still missing: %s\n\n"
           "Until it's done, your sales stop every time SaraPlus asks for a code, "
           "until someone types it by hand.\n\n"
           "It takes 1 minute, and you only do it once.")
STILL_MISSING = ("That step is still missing.\n\n"
                 "Lucy will open Gmail again the next time SaraPlus asks for a "
                 "code. Please sign in then, so your sales don't stop.")
OPEN_GMAIL = "Open Gmail"
AGAIN = "Open Gmail again"
NOT_NOW = "Remind me later"
NUDGE_S = 300              # nobody at the desk: the box closes by itself
NUDGE_PATH = C.APP_DIR / "sara-forward-nudge.txt"      # the day it was answered
FAULT_STAGE = "codeforward"
LEFT_OPEN = ("Your sign-in worked and Lucy is running, so nothing is broken.\n\n"
             "This last step isn't finished yet. No problem: you'll see it "
             "again the next time SaraPlus asks for a code.")
FORWARD_PAGE = ("https://raffi127-ctrl.github.io/Alphalete-Reporting-Hub/"
                "sara-forward.html")

CONFIRM_WAIT_S = 180
CONFIRM_POLL_S = 15
TRIES = 2

YES = "Yes, that one"
OTHER = "No, a different address"
LATER = "Skip for now"


def already_set_up() -> bool:
    return MARK_PATH.exists()


def _login_email() -> str:
    try:
        return mailbox_of(str(C.creds().get("email") or "").strip())
    except Exception:  # noqa: BLE001 -- no login saved yet
        return ""


def mailbox_of(login: str) -> str:
    """The Gmail box behind a SaraPlus LOGIN. SaraPlus usernames carry a
    campaign prefix -- D2D_owner@gmail.com, b2b_owner@gmail.com --
    and a Gmail address can never hold "_", so that box does not exist. One owner
    pressed "Yes, that one" on it (2026-11-10) and Gmail's confirmation could
    never reach us. Only gmail.com is cut: other domains may use "_"."""
    local, at, domain = login.partition("@")
    if at and domain.lower() in ("gmail.com", "googlemail.com") and "_" in local:
        return local.rsplit("_", 1)[-1] + "@" + domain
    return login


def _copy(text: str, say=print) -> None:
    """Put our address on the clipboard. THE DIALOG THAT SHOWS IT CLOSES ON OK,
    and its text can't be relied on to copy, so an owner who reached Gmail's box
    had to have memorized it (Eve 2026-11-02). Never raises: the steps name it."""
    import subprocess
    import sys
    tool = "clip" if sys.platform == "win32" else "pbcopy"
    try:
        subprocess.run([tool], input=text.encode("utf-8"), timeout=5, check=True)
    except Exception:  # noqa: BLE001
        say("      our address is %s" % text)


def _mark(address: str) -> None:
    try:
        MARK_PATH.parent.mkdir(parents=True, exist_ok=True)
        MARK_PATH.write_text("%s %s\n" % (dt.datetime.now().isoformat(timespec="seconds"),
                                          address))
    except OSError:
        pass


def _wait_for_gmail(office_key: str, say=print, sleep=time.sleep,
                    clock=time.time) -> bool:
    """Has Lucy 1 confirmed this office's forward? Asks for CONFIRM_WAIT_S."""
    from automations.icd_alerts import relay as R
    say("      Checking with Lucy -- this takes up to 3 minutes...")
    deadline = clock() + CONFIRM_WAIT_S
    while True:
        if R.forward_confirmed(office_key):
            return True
        if clock() >= deadline:
            return False
        sleep(CONFIRM_POLL_S)


def holding(ask):
    """What _wait_for_gmail sleeps with: the wait, with a box up the whole time.
    Whoever clicks it away gets the rest of that pause without it."""
    def pause(seconds):
        started = time.time()
        hold = getattr(ask, "hold", None)
        if hold:
            hold(HOLD_ON, seconds)
        left = seconds - (time.time() - started)
        if left > 0:
            time.sleep(left)
    return pause


STEP_STAGE = "probe-code-forward-step"


def _step(office_key: str, word: str) -> None:
    """Where this owner got to, one row in ICD Faults per step. Until 2026-11-04
    we could only guess where people stopped. Probes are filed, never posted."""
    from automations.icd_alerts import relay as R
    R.report_fault(STEP_STAGE, "Code forward %s: %s"
                   % (dt.datetime.now().strftime("%H:%M"), word),
                   office_key=office_key)


# Megan's way first (Eve 2026-11-16): no Google Allow page, see the top.
LUCY_MAKES_FILTER = False
# Lucy's own Gmail window does the clicks (Eve 2026-11-17), see the top.
LUCY_CLICKS_GMAIL = True


def _lucy_clicks() -> bool:
    if not LUCY_CLICKS_GMAIL:
        return False
    from automations.icd_alerts import gmail_browser as GB
    return GB.available()


def _finish(ask, say=print, address: str = "", office_key: str = "",
            lucy: bool = True) -> str:
    """The forward is confirmed: the filter is all that is left.

    First Lucy offers to make it herself (one Google Allow). Read back from
    Gmail, that is proof, so it marks. Otherwise the hand-built box, with no
    mark: OK on that box does not prove the filter was saved, and
    _already_working marks this computer once a code has really arrived."""
    if lucy and _lucy_clicks():
        from automations.icd_alerts import gmail_browser as GB
        heard = []

        def say_and_keep(m=""):
            heard.append(str(m))
            say(m)
        made, tries, asked = GB.STUCK, 0, None
        while tries < 2:
            made = GB.make_filter(ask, address, say_and_keep)
            _step(office_key, "lucy's gmail filter: %s" % made)
            if made == GB.MADE:
                _mark(REPORTING_INBOX)
                ask.message(ALL_SET)
                return "done"
            if made == GB.NO_BROWSER:
                break
            if made in _owners_part():
                if asked is None:
                    asked = _wants_again(ask, made, address)
                    if asked:
                        continue
                break
            tries += 1
        if made != GB.NO_BROWSER:
            return _not_today(ask, office_key, made, heard, told=asked is False)
    if LUCY_MAKES_FILTER:
        from automations.icd_alerts import gmail_filters as G
        made = G.set_up(ask, address, [FILTER], say)
        _step(office_key, "lucy's filter: %s" % made)
        if made == G.MADE:
            _mark(REPORTING_INBOX)
            return "done"
        if made == G.NOT_ACCEPTED:
            say("      Gmail hasn't accepted our address yet -- showing the filter box.")
    if not open_filter(ask, say, address):
        _step(office_key, "filter not shown")
        return "filter not shown"
    _step(office_key, "filter box closed with OK")
    return "done"


def _already_working(office_key: str, say=print) -> bool:
    """Lucy 1 has seen this office's codes arrive: nothing left to ask, and in
    particular no filter to save a second time (Eve 2026-11-03)."""
    from automations.icd_alerts import relay as R
    if not R.forward_working(office_key):
        return False
    _mark(REPORTING_INBOX)
    say("      SaraPlus's codes already reach Lucy. Nothing to do here.")
    return True


def walk_through(ask, say=print, office_key: str = "", can_skip: bool = True,
                 address: str = "") -> str:
    """Ask which address SaraPlus mails, show the steps, send it home, and do
    not call it done until Gmail has confirmed it.

    Returns a word for the setup summary. Never raises: this is a courtesy on
    top of a working install, not a condition of one.

    can_skip=False takes the skip buttons away, for the owner who just typed a
    code by hand (offer_after_signin).
    """
    from automations.icd_alerts import relay as R

    if _already_working(office_key, say):
        return "done"
    # ALREADY CONFIRMED (the address was added before, or one of us clicked the
    # mail): the only thing left is the filter, so nobody redoes step 1.
    if R.forward_confirmed(office_key):
        return _finish(ask, say, address.strip() if "@" in address
                       else _login_email(), office_key)
    try:
        # ALREADY KNOWN (Eve 2026-11-10): an owner who stopped halfway already
        # picked the box. The resume line carries it, so they go straight to
        # Gmail instead of being asked again as if nothing had happened.
        login = address.strip() if "@" in address else _login_email()
        if "@" in address:
            pick = YES
        elif login:
            # ONE BOX, NOT TWO: the owner who just signed in gets the reason and
            # the question together (Eve 2026-11-03, fewer clicks).
            # LOUD, NO CANCEL (Eve 2026-12-11): Dana closed this box 3 times.
            pick = getattr(ask, "buttons", ask.choose)(("" if can_skip else OFFER)
                              + "Are your SaraPlus codes emailed to %s?" % login,
                              [YES, OTHER] + ([LATER] if can_skip else []))
        else:
            pick = OTHER
        if pick == LATER:
            return "skipped for now"
        address = login if pick == YES else ask.text(
            "The email address SaraPlus sends your codes to:").strip()
        if "@" not in address:
            say("      that did not look like an email address -- skipped")
            return "skipped for now"
        # GMAIL OPENS ON THE RIGHT SCREEN (Megan 2026-10-29), now AFTER the
        # address, so the steps can name the account to be in: /u/0 is whichever
        # account this browser calls its first, not necessarily that one.
        if _lucy_clicks():
            said = _lucy_adds(ask, say, address, office_key)
            if said:
                return said
        _copy(REPORTING_INBOX, say)
        _open(for_account(ADD_URL, address), say)
        ask.message(STEPS % (REPORTING_INBOX, address))
        _step(office_key, "gmail steps closed with OK")
        if not R.report_forward(address, office_key=office_key):
            say("      could not reach the reporting team -- tell them %s" % address)
            return "address not sent"
        for attempt in range(TRIES):
            if _wait_for_gmail(office_key, say, sleep=holding(ask)):
                _step(office_key, "gmail confirmed, filter next")
                return _finish(ask, say, address, office_key)
            _step(office_key, "gmail did not confirm in time")
            if attempt + 1 < TRIES:
                _copy(REPORTING_INBOX, say)
                _open(for_account(ADD_URL, address), say)
                ask.message(NOT_ARRIVED % (address, REPORTING_INBOX))
        ask.message(LEFT_OPEN)
        return "not confirmed yet"
    except ask.Cancelled:
        _step(office_key, "window cancelled")
        return "skipped for now"
    except Exception as e:  # noqa: BLE001
        say("      could not show the code-forward steps: %s" % type(e).__name__)
        return "skipped for now"


def _lucy_adds(ask, say, address: str, office_key: str) -> str:
    """Lucy's Gmail window does it all, in ONE window: our address, the wait
    for Lucy 1, the filter. Tried twice; then the owner is told it comes back
    and we are told where it stopped (_not_today). "" only for a computer with
    no Lucy browser, which gets the hand-built steps."""
    from automations.icd_alerts import gmail_browser as GB
    from automations.icd_alerts import relay as R

    heard = []

    def say_and_keep(m=""):
        heard.append(str(m))
        say(m)

    def confirmed():
        if not R.report_forward(address, office_key=office_key):
            say("      could not reach the reporting team -- tell them %s" % address)
            return NOT_SENT
        for _ in range(TRIES):
            if _wait_for_gmail(office_key, say, sleep=holding(ask)):
                _step(office_key, "gmail confirmed, filter next")
                return True
            _step(office_key, "gmail did not confirm in time")
        return NOT_YET

    what, tries, asked, first = GB.STUCK, 0, None, True
    while tries < 2:
        added, made = GB.add_and_filter(ask, address, confirmed, say_and_keep,
                                        introduce=first)
        first = False
        _step(office_key, "lucy's gmail: %s / filter: %s" % (added, made))
        if added == GB.NO_BROWSER:
            return ""
        if added in (GB.ADDED, GB.ALREADY):
            if made == GB.MADE:
                _mark(REPORTING_INBOX)
                ask.message(ALL_SET)
                return "done"
            if made == NOT_SENT:
                return made
            if made in (NOT_YET, None):
                ask.message(LEFT_OPEN)
                return NOT_YET
            what = made
        else:
            what = added
        if what in _owners_part():
            if asked is None:
                asked = _wants_again(ask, what, address)
                if asked:
                    continue
            break
        tries += 1
    return _not_today(ask, office_key, what, heard, told=asked is False)


def _missing(what: str, address: str) -> str:
    from automations.icd_alerts import gmail_browser as GB
    return MISSING % {
        GB.NO_TAP: "the number on your phone wasn't tapped.",
        GB.WRONG_ACCOUNT: "Gmail opened with another account. It has to be %s." % address,
        GB.CLOSED: "the Gmail window was closed before Lucy finished.",
    }.get(what, "nobody signed in to Gmail.")


def _wants_again(ask, what: str, address: str) -> bool:
    """The owner's part was left out: say so, with a button that opens Gmail
    again. Asked once per sitting, and there is always a way out."""
    return getattr(ask, "buttons", ask.choose)(
        _missing(what, address), [AGAIN, NOT_NOW]) == AGAIN


def _not_today(ask, office_key: str, what: str, heard, told: bool = False) -> str:
    """Lucy's window didn't make it. The owner's part: it comes back (told =
    they just chose "later", no second box). Ours: a fault naming where Gmail
    stopped."""
    from automations.icd_alerts import gmail_browser as GB
    from automations.icd_alerts import relay as R
    if what in _owners_part():
        if not told:
            ask.message(STILL_MISSING)
    else:
        where = next((h.strip() for h in reversed(heard) if "gmail" in h.lower()), "")
        R.report_fault(FAULT_STAGE,
                       "SaraPlus code forward: Lucy's Gmail window stopped (%s). "
                       "Last step: %s -- ours to fix" % (what, where or "none"),
                       office_key=office_key)
        ask.message(TRY_LATER)
    _step(office_key, "not today: %s" % what)
    return NOT_TODAY


def _owners_part():
    """Not ours to fix: the owner didn't sign in, didn't tap the phone, or
    closed the window."""
    from automations.icd_alerts import gmail_browser as GB
    return (GB.NO_SIGNIN, GB.WRONG_ACCOUNT, GB.NO_TAP, GB.CLOSED)


NOT_TODAY = "not done yet"


NOT_SENT = "address not sent"
NOT_YET = "not confirmed yet"


def offer_after_signin(ask=None, say=print) -> str:
    """Offered once SaraPlus has let this computer in, by hand. Never raises:
    the sign-in already worked, and nothing here may read as if it had not.

    Not for an office whose codes come by text (sms_code): a mail forward does
    nothing for those, and they have their own road.

    NO "NOT NOW" (Eve 2026-11-02). Nobody finished the forward when it was
    optional, and every office left out keeps getting asked for codes by hand.
    The dialogs' own Cancel still exists; whoever uses it gets this again on
    the next hand sign-in.
    """
    try:
        from automations.icd_alerts import sms_code as T
        office_key = str(C.install().get("office_key") or "")
        if already_set_up() or T.wants_text(office_key):
            return "not asked"
        if ask is None:
            from automations.icd_alerts import dialogs as ask
        return walk_through(ask, say, can_skip=False)
    except Exception as e:  # noqa: BLE001 -- includes the dialog being cancelled
        say("      code forwarding skipped: %s" % type(e).__name__)
        return "skipped"


# --- the one line an office pastes (docs/sara-forward.html) -----------------
# Megan 2026-10-29: "a code they can just run in their terminal", like the
# sara-signin page. Gmail will not let a script turn forwarding on for a
# personal account, so this does everything around the two clicks that only
# the owner can make: opens Gmail on the right screen, asks the address, sends
# it home, waits for the confirmation, opens the filter. Stopped halfway, the SAME
# line picks up from wherever Gmail says it is.
FORWARDING_URL = "https://mail.google.com/mail/u/0/#settings/fwdandpop"
# #create-filter opens Gmail's filter box with SaraPlus's address already in it
# (opened by hand on a real inbox, 2026-11-02), so nobody hunts for the icon.
FILTER_URL = ("https://mail.google.com/mail/u/0/#create-filter/from="
              + SARAPLUS_SENDER.replace("@", "%40"))
# START ON THE FILTER, NOT ON FORWARDING (Megan's way, Eve 2026-11-12 with
# Milly): the filter box's own "Add forwarding address" link takes them to add
# ours, and the box already says SaraPlus, so there is no settings tab to hunt
# for. Sterling keeps FORWARDING_URL.
ADD_URL = FILTER_URL

FILTER_STEPS = (
    "Last step! Gmail just opened a box with %s already filled in.\n\n"
    "1. Click Create filter.\n"
    "2. Check Forward it to.\n"
    "3. Pick %s.\n"
    "4. Click Create filter again. If Google asks to verify it's you, click "
    "Continue and tap the number on your phone.\n\n"
    "Only SaraPlus's emails get forwarded. If our address isn't in the list yet, "
    "wait a minute and reload the page.\n\n"
    "Click OK here when you're done. Already saved it? Just click OK."
    % (SARAPLUS_SENDER, REPORTING_INBOX))


def _filter():
    from automations.icd_alerts import gmail_filters as G
    return G.Want(REPORTING_INBOX, "SaraPlus codes", **{"from": SARAPLUS_SENDER})


FILTER = _filter()


def for_account(url: str, address: str) -> str:
    """The same Gmail screen, in THAT account. /u/0 is whichever account this
    browser calls its first: on Trang's office Mac the steps went by with nothing
    reaching us, and Eve's link naming the account worked the first time (2026-11-04,
    the only evidence, the wrong account was never seen). No address: /u/0 as before."""
    from urllib.parse import quote
    if not address:
        return url
    return url.replace("/mail/u/0/#", "/mail/?authuser=%s#" % quote(address, safe="@"))


def _open(url: str, say=print) -> None:
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 -- the steps say where to go anyway
        say("      open %s" % url)


def only_filter_missing(office_key: str = "") -> bool:
    """Gmail confirmed our address, no code has ever come through, and this
    computer can finish it: all that is left is the filter."""
    from automations.icd_alerts import relay as R
    from automations.icd_alerts import sms_code as T
    if already_set_up() or T.wants_text(office_key) or not _lucy_clicks():
        return False
    if "@" not in _login_email():
        return False
    return R.forward_confirmed(office_key) and not R.forward_working(office_key)


def _nudged_today() -> bool:
    try:
        return NUDGE_PATH.read_text().strip() == dt.date.today().isoformat()
    except Exception:  # noqa: BLE001 -- never shown yet
        return False


def _nudge_done() -> None:
    try:
        NUDGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        NUDGE_PATH.write_text(dt.date.today().isoformat() + "\n")
    except Exception:  # noqa: BLE001 -- worst case it is shown again
        pass


def _hold_autoprompt() -> None:
    """Restart autoprompt's 20 minutes: a second window on top of this one
    would fight over the same browser."""
    try:
        from automations.icd_alerts import autoprompt as A
        A._remember("saraplus_forward")
    except Exception:  # noqa: BLE001
        pass


def by_itself(office_key: str = "", say=print, ask=None) -> int:
    """Lucy's Gmail window, opened by autoprompt: nobody ran a line.

    ONE LOUD BOX A DAY BEFORE IT, and one after if it was left undone (Eve
    2026-12-18: the window alone came and went for days). This opens about every
    half hour while somebody is at the screen, so both boxes close by themselves
    -- an owner away from the desk never comes back to a pile -- and once the day's
    box was answered the rest of the day is the window alone, as before."""
    from automations.icd_alerts import gmail_browser as GB
    from automations.icd_alerts import relay as R
    if ask is None:
        from automations.icd_alerts import dialogs as ask
    if not only_filter_missing(office_key):
        say("      nothing to finish in Gmail")
        return 0
    heard = []

    def say_and_keep(m=""):
        heard.append(str(m))
        say(m)
    address = _login_email()
    boxed = False
    if not _nudged_today():
        got = ask.nudge(NUDGE % address, [OPEN_GMAIL], NUDGE_S)
        if got == "":
            _step(office_key, "the box before gmail: nobody pressed it")
            return 1
        boxed = got == OPEN_GMAIL
        if boxed:
            _nudge_done()
    made = GB.make_filter(ask, address, say_and_keep)
    _step(office_key, "lucy's gmail filter, opened by itself: %s" % made)
    if boxed and made in _owners_part() and ask.nudge(
            _missing(made, address), [AGAIN, NOT_NOW], NUDGE_S) == AGAIN:
        _hold_autoprompt()
        made = GB.make_filter(ask, address, say_and_keep)
        _step(office_key, "lucy's gmail filter, opened again: %s" % made)
    if made != GB.MADE:
        if made not in _owners_part() and made != GB.NO_BROWSER:
            where = next((h.strip() for h in reversed(heard) if "gmail" in h.lower()), "")
            R.report_fault(FAULT_STAGE,
                           "SaraPlus code forward: Lucy's Gmail window stopped (%s). "
                           "Last step: %s -- ours to fix" % (made, where or "none"),
                           office_key=office_key)
        return 1
    _mark(REPORTING_INBOX)
    # BEFORE THE BOX, which waits for a click: sales come back either way.
    _ask_for_a_code_now(office_key, say)
    try:
        ask.message(ALL_SET)
    except Exception:  # noqa: BLE001 -- saved and proven; the box is a courtesy
        pass
    return 0


def _ask_for_a_code_now(office_key: str = "", say=print) -> None:
    """The filter only forwards NEW mail, and the next try is up to an hour
    away. If the code wall is what SaraPlus is held on, try again now."""
    try:
        from automations.icd_alerts import sara_code as SC
        from automations.icd_alerts import sara_read as SR
        if SR.SARA_HOLD_PATH.exists():
            SC.launch(office_key, log=say)
    except Exception:  # noqa: BLE001 -- the next sweep tries anyway
        pass


def open_filter(ask, say=print, address: str = "") -> bool:
    """True once the owner has been through the filter step's dialog."""
    _open(for_account(FILTER_URL, address), say)
    try:
        ask.message(FILTER_STEPS)
        return True
    except Exception:  # noqa: BLE001 -- includes the dialog being cancelled
        say("  " + FILTER_STEPS)
        return False


def main(argv=None) -> int:
    from automations.icd_alerts import dialogs as ask

    def say(m=""):
        print(m, flush=True)

    args = list(argv or [])
    if "--by-itself" in args:
        return by_itself(args[args.index("--office") + 1]
                         if "--office" in args[:-1] else "", say)
    if already_set_up() or _already_working("", say):
        say("")
        say("  ALL SET. From now on, Lucy types SaraPlus's codes for you.")
        return 0
    # --address <box>: the resume line for an owner who stopped halfway.
    address = args[args.index("--address") + 1] if "--address" in args[:-1] else ""
    said = walk_through(ask, say, address=address)
    say("")
    if said != "done":
        say("  NOT YET -- run this same line again when you are ready.")
        return 1
    if already_set_up():
        _ask_for_a_code_now("", say)
        say("  ALL SET. From now on, Lucy types SaraPlus's codes for you.")
        return 0
    say("  ALL SET once that filter is saved. From now on, Lucy types")
    say("  SaraPlus's codes for you.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
