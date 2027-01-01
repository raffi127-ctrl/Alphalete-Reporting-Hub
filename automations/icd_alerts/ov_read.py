"""Read this office's own knocks out of OwnerVille, on this office's machine.

ONE DAY, ONE GRID, THEIR OWN LOGIN. No impersonation, no office picker, no
campaign pin -- an owner's account lands on their own office, which is the
entire reason this read is worth moving to their laptop rather than adding a
53rd impersonation to ours.

IT RELAYS ROWS, NOT A BOARD. What the rows are called, which columns matter,
how the card is drawn and when it is posted are all decided on our side. The
laptop's job is to be the thing that can authenticate, and nothing more.

THE SESSION IS REUSED. A persistent profile keeps the OwnerVille session alive
between runs, so most sweeps skip the login entirely -- which matters because
the login costs a full minute of deliberate waiting (see
shared/ownerville_knocks: the security box clears itself if you leave it
alone). Signing in every 15 minutes would be both slow and the kind of pattern
that earns a challenge.

THE LOGIN NEEDS A VISIBLE WINDOW; THE READS DO NOT. Proven against the live
site on 2026-09-11: headless, the password step comes back "Please complete the
security check" no matter how long you wait -- the box does not clear for a
headless browser. The same login headful sailed through and landed on the
office dashboard with an rqst. Once the session is in the profile, reads run
headless perfectly well (41 reps and 41 tracker rows, invisible).

So this opens headless, and only falls back to a window when the session has
actually lapsed -- which is rare. That window is why browser_banner exists: it
appears on somebody's screen unannounced, and the reasonable thing for them to
do with an unexplained browser is close it.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional

from automations.icd_alerts import config as C
from automations.shared import ownerville_knocks as K


# Bump with every release that changes what this module does or reports; it
# is what a KnocksProblem's summary carries (see the stamp note below).
CODE_RELEASE = "2026.12.28.1"


class KnocksProblem(RuntimeError):
    """Phrased for whoever is reading it on an owner's laptop."""


# What the campaigns are called in OwnerVille's own client picker, for the
# fallback when the option values are not the ids. Seen on Jamis's page
# (2026-10-06): "B2B AT&T SBS" (id 2) and "B2B-BOX-Energy" (id 16).
_CLIENT_WORDS = {"b2b_att": ("at&t", "att"), "att": ("at&t", "att"),
                 "nds": ("nds", "at&t"), "b2b_box": ("box",), "energy": ("energy",),
                 # An office offered BOTH "RES AT&T" and "RES AT&T OOF" (NDS):
                 # only the OOF one will do. Not found = nothing is clicked
                 # and the pin stands.
                 "nds_oof": ("at&t oof",),
                 "quantum": ("quantum",),
                 "tmobile": ("t-mobile", "tmobile", "t mobile")}
# Words that mark a DIFFERENT client whose name also contains ours. Nigel's
# page (2026-11-06) offered "RES AT&T" and "RES-ATT-Quantum Fiber": both say
# AT&T, only one is his AT&T campaign. Candidates carrying these lose.
# NOT "energy" for b2b_box (2026-12-10): the Box client's own name is
# "B2B-BOX-Energy", so that word threw out the one right answer. Ryan's page
# had no client <select>; the link pass dropped "B2B-BOX-Energy" and clicked
# the sidebar's "Daily Box Scores" instead -- every knocks read failed from
# Mon 12/07 ("grid never built after 3 navigations"). Another client that
# says energy but not box is never a candidate for a "box" search anyway.
_CLIENT_AVOID = {"att": ("quantum", "fiber", "box", "energy", "b2b"),
                 "b2b_att": ("quantum", "fiber", "box", "energy"),
                 "nds": ("quantum", "fiber", "box", "energy", "b2b"),
                 "b2b_box": ("at&t", "att"), "energy": ("at&t", "att", "box")}
# A client's FULL name, when we know it, beats every word match: a menu entry
# like "Daily Box Scores" says "box" too. Compared lowercased, spaces squeezed.
_CLIENT_NAMES = {"b2b_box": ("b2b-box-energy",), "b2b_att": ("b2b at&t sbs",),
                 "nds_oof": ("res at&t oof",),
                 "quantum": ("res-att-quantum fiber",),
                 # read off Aya's own menu, 2026-12-28
                 "tmobile": ("res-t-mobile-wireless/hsi",)}


def _is_v2(page) -> bool:
    """Is this the new OwnerVille interface? Its pages carry the client
    switcher `a.D2DClientDropdown` (seen on Jamis's build, 2026-10-06); the
    classic pages do not."""
    try:
        return bool(page.evaluate(
            "() => !!document.querySelector('.D2DClientDropdown, [data-current-id]')"))
    except Exception:  # noqa: BLE001
        return False


def _choose_client(page, cid: str, campaign: str, *, log=print) -> bool:
    """Pick this campaign in the page's own client <select>, if there is one.

    By option VALUE first (the ids OwnerVille uses everywhere else), then by
    the campaign's name words. Fires a change event so the page reloads its
    grid the way a click would. Returns False when nothing on the page could
    be picked -- the caller then raises the original error, with evidence."""
    words = list(_CLIENT_WORDS.get((campaign or "").strip().lower(), ()))
    avoid = list(_CLIENT_AVOID.get((campaign or "").strip().lower(), ()))
    names = list(_CLIENT_NAMES.get((campaign or "").strip().lower(), ()))
    try:
        # ONLY A SELECT THAT LISTS CLIENTS. Matching the id against EVERY
        # <select> picked "feedbackModules -> Promotions (3)" on Nigel's page
        # (2026-11-06): the modules menu happened to have an option valued 3,
        # the same number as his client id, and the grid never built because
        # the real client choice was never made. A client list names a client.
        picked = page.evaluate(
            """([cid, words, avoid]) => {
                const sels = Array.from(document.querySelectorAll('select'));
                const low = o => (o.text || '').toLowerCase();
                const clientish = s => /client|campaign|d2d/i.test((s.id || '') + ' ' + (s.name || ''))
                    || Array.from(s.options).some(o => words.some(w => low(o).includes(w)));
                const pick = (s, o) => {
                    s.value = o.value;
                    s.dispatchEvent(new Event('change', {bubbles: true}));
                    return (s.id || s.name || 'select') + ' -> ' + o.text.trim()
                        + ' (' + o.value + ')';
                };
                if (cid) for (const s of sels.filter(clientish)) {
                    const o = Array.from(s.options).find(o => o.value == cid);
                    if (o) return pick(s, o);
                }
                for (const s of sels) {
                    const opts = Array.from(s.options).filter(o => {
                        const t = low(o);
                        return t && !/choose/.test(t) && words.some(w => t.includes(w));
                    });
                    const o = opts.find(o => !avoid.some(a => low(o).includes(a))) || opts[0];
                    if (o) return pick(s, o);
                }
                return '';
            }""", [str(cid or ""), words, avoid])
    except Exception as e:  # noqa: BLE001 — no picker is an answer, not a crash
        log("client picker check failed: %s" % type(e).__name__)
        return False
    if not picked:
        # NOT A <select> ON HIS BUILD. Code .8/.9 evidence (Jamis): the body
        # shows "Choose a Client" with the two clients as LINKS, the header
        # dropdown already says the pinned client, and the page makes no
        # data call at all -- so the server wants the choice made through
        # its own link. Click the link whose text names this campaign,
        # preferring one that carries the id and one that is NOT inside the
        # header dropdown.
        try:
            picked = page.evaluate(
                """([cid, words, avoid, names]) => {
                    const all = Array.from(document.querySelectorAll('a, li, button, [onclick]'));
                    const txt = e => (e.innerText || e.textContent || '').trim().toLowerCase();
                    let cands = all.filter(e => {
                        const t = txt(e);
                        return t && t.length < 40 && !/choose/.test(t) && words.some(w => t.includes(w));
                    });
                    // The client's full name first, header or not: "Daily Box
                    // Scores" is a menu entry, "B2B-BOX-Energy" is the client.
                    const squeeze = t => t.replace(/\\s+/g, ' ');
                    let exact = cands.filter(e => names.includes(squeeze(txt(e))));
                    // the innermost one: the <a> itself, not the <li> around it
                    // (a click on the <li> never follows the link)
                    exact = exact.filter(e => !exact.some(o => o !== e && e.contains(o)));
                    if (exact.length) cands = exact;
                    // "RES AT&T" beats "RES-ATT-Quantum Fiber" for an AT&T office
                    const clean = cands.filter(e => !avoid.some(a => txt(e).includes(a)));
                    if (clean.length) cands = clean;
                    const tag = e => '<' + e.tagName.toLowerCase() + '#' + (e.id || '-') + '.' + (String(e.className) || '-')
                        + (e.href ? ' href=' + e.href.slice(0, 120) : '')
                        + (e.getAttribute('onclick') ? ' onclick=' + e.getAttribute('onclick').slice(0, 80) : '')
                        + '> ' + (e.innerText || '').trim().slice(0, 30);
                    const carries = e => cid && ((e.href || '') + (e.getAttribute('onclick') || '')).includes(cid);
                    const inHeader = e => !!e.closest('.D2DClientDropdown, .dropdown-menu, .navbar, nav, header');
                    const el = cands.find(e => carries(e) && !inHeader(e))
                        || cands.find(e => !inHeader(e))
                        || cands.find(carries) || cands[0];
                    if (!el) return '';
                    const d = 'link ' + tag(el);
                    el.click();
                    return d;
                }""", [str(cid or ""), words, avoid, names])
        except Exception as e:  # noqa: BLE001
            log("client link check failed: %s" % type(e).__name__)
            return False
    if not picked:
        log("no client picker or client link on the page")
        return False
    log("chose client in the page's own picker: %s" % picked)
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    return True


def _page_evidence(page, seen: List[str], wire: Optional[List[str]] = None) -> str:
    """The read's own log lines plus where the page ended up and what it says.

    Best effort on every line: this runs inside a failure, and a probe that
    itself throws would replace a diagnosable fault with a crash."""
    out = ["what the read saw:"] + ["  " + ln for ln in seen[-15:]]
    if wire:
        # Code .9 showed the whole wire for his page: index.cfm?p=89 200,
        # dashboard/wizard.cfc 200, releaseManagement.cfc 200, cdn-cgi/rum
        # 204 -- and NO data call. Keep only what is not that: failures,
        # anything under /telemapper/, console errors.
        odd = [w for w in wire if not w.startswith("200 ") or "/telemapper/" in w
               or w.startswith("console")]
        out.append("wire: %d call(s); of note: %s" % (len(wire), " ; ".join(odd[-8:]) or "none"))
    try:
        out.append("page url: %s" % page.url)
    except Exception:  # noqa: BLE001
        pass
    try:
        out.append("page title: %s" % page.title())
    except Exception:  # noqa: BLE001
        pass
    # WHAT IS ON THE PAGE WHERE THE GRID SHOULD BE. Release .3 showed only the
    # menu (400 chars of nav) and nothing of the content; Jamis's page title
    # was right ("MIDSPIRE INC (19592) - Disposition By Rep") and the grid
    # still never built. So: every table's id/class, every iframe (a grid
    # inside a frame is invisible to a document query), and the content text
    # with the navigation stripped out.
    try:
        shape = page.evaluate(
            """() => {
                const tables = Array.from(document.querySelectorAll('table'))
                    .map(t => '#' + (t.id || '-') + '.' + (t.className || '-'))
                    .slice(0, 12).join(' | ');
                const frames = Array.from(document.querySelectorAll('iframe'))
                    .map(f => f.id || f.name || f.src || '?').slice(0, 6).join(' | ');
                const selects = Array.from(document.querySelectorAll('select'))
                    .map(s => '#' + (s.id || s.name || '-') + '[' + Array.from(s.options)
                        .map(o => o.value + '=' + (o.text || '').trim()).slice(0, 6).join(',') + ']')
                    .slice(0, 6).join(' | ');
                const dlgs = Array.from(document.querySelectorAll(
                        '[role=dialog], .modal, .swal2-popup, .ui-dialog, dialog'))
                    .filter(d => d.offsetParent !== null || d.open)
                    .map(d => '<' + d.tagName.toLowerCase() + '#' + (d.id || '-') + '.'
                        + (d.className || '-') + '> ' + (d.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 160)
                        + ' clickables[' + Array.from(d.querySelectorAll('button, a, li, [onclick], input[type=radio], input[type=button]'))
                            .map(b => (b.tagName.toLowerCase() + '#' + (b.id || '-') + '.' + (b.className || '-') + ':' + (b.innerText || b.value || '').trim().slice(0, 30)))
                            .slice(0, 10).join(' ; ') + ']')
                    .slice(0, 3).join(' || ');
                // THE CLIENT SWITCHER AND THE V1/V2 TOGGLE, wherever they live.
                // Jamis's page (code .6 evidence): "no client picker" -- the
                // only <select> was the V2-feedback module list; "Choose a
                // Client / B2B AT&T SBS / B2B-BOX-Energy" is a menu of links or
                // list items, and the page is the NEW (V2) OwnerVille, whose
                // grid is not #table-dispositions (zero <table> elements).
                const want = /return to v1|back to v1|switch to v1|classic|choose a client|b2b at&t|b2b-box|at&t sbs|energy/i;
                const hits = Array.from(document.querySelectorAll('a, button, li, span, label, div[onclick], [data-client], [data-id]'))
                    .filter(e => { const t = (e.innerText || '').trim(); return t && t.length < 60 && want.test(t); })
                    .map(e => '<' + e.tagName.toLowerCase() + '#' + (e.id || '-') + '.' + (String(e.className) || '-')
                        + (e.href ? ' href=' + e.href.slice(0, 150) : '') + (e.getAttribute('onclick') ? ' onclick=' + e.getAttribute('onclick').slice(0, 120) : '')
                        + (e.dataset && Object.keys(e.dataset).length ? ' data=' + JSON.stringify(e.dataset).slice(0, 60) : '')
                        + '> ' + (e.innerText || '').trim().slice(0, 40))
                    .slice(0, 8).join(' ; ');
                const c = document.body ? document.body.cloneNode(true) : null;
                if (c) c.querySelectorAll(
                    'nav, header, footer, script, style, #sidebar, .sidebar, '
                    + '.navbar, .nav, .menu, #menu, .topbar, #header, #footer')
                    .forEach(e => e.remove());
                const text = (c ? (c.innerText || c.textContent || '') : '')
                    .replace(/\\s+/g, ' ').trim().slice(0, 120);
                return {tables, frames, selects, dlgs, hits, text};
            }""")
        out.append("tables: %s" % (shape.get("tables") or "none"))
        out.append("iframes: %s" % (shape.get("frames") or "none"))
        out.append("selects: %s" % (shape.get("selects") or "none"))
        out.append("dialogs: %s" % (shape.get("dlgs") or "none"))
        out.append("controls: %s" % (shape.get("hits") or "none"))
        out.append("content text: %s" % (shape.get("text") or ""))
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(out)


def _context(p, headless: bool, quiet: bool = False):
    """`quiet` = a real window that `quiet_window.Guard` keeps hidden; it gets
    the flags that stop Chrome slowing a window nobody can see."""
    C.OV_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    args = ["--disable-sync"]
    if quiet and not headless:
        from automations.icd_alerts import quiet_window as QW
        args += QW.FLAGS
    ctx = p.chromium.launch_persistent_context(
        str(C.OV_PROFILE_DIR), headless=headless, args=args)
    if not headless:
        from automations.shared import browser_banner
        browser_banner.attach(ctx)
    return ctx


# STOP SIGNING IN WHEN SIGNING IN IS WHAT HURTS. Jenny (Figspire) 2026-10-12:
# her saved login kept failing, the agent tried again every sweep, and
# Lucy's window landed on OwnerVille's "Account Permanently Locked -- Admin
# unlock required" page and kept opening it on her screen: 134 failed
# sign-ins that day. Yet Jenny herself could still sign in (Megan: "it's not
# locked for her") -- so the lock was this BROWSER's, not the account's, and
# the message must not tell her it is. Same lesson as
# sara_read.hold_sara (Khalil, 123 refused logins in a day).
#
# So: a failed sign-in holds the next one for an hour. A locked account is
# re-checked every few hours -- harmless, the lock shows on the password step
# and nothing is submitted -- so support's unlock gets noticed. Saving a new
# login (the OwnerVille password box, run --set-ownerville-login) clears any
# hold at once.
OV_RETRY_MINUTES = 60
OV_LOCKED_RECHECK_MINUTES = 180
# A SECOND FAILURE IS NOT PROOF OF A WRONG PASSWORD. It used to stop signing
# in for good until somebody retyped the password. Then OwnerVille itself
# bounced sign-ins back to its login page for a few hours (2026-11-30): a
# dozen offices failed once and got in on the hour's retry, but Starr's retry
# fell inside the outage too, and her board and gap list stopped for the
# day. Natalia's computer stopped the same way on 11/19 and no board went out
# for eleven days, because nobody walked over to retype a password that was
# never wrong. (Megan 2026-11-30: "yes, fix it".)
#
# So the 2nd and 3rd failures WAIT instead of stopping -- three hours, then a
# day -- and only the 4th stops until the password is re-entered. That is at
# most four failed sign-ins on one saved password, ever: two more than
# before, and nowhere near the 134 in a day that got Jenny locked. The
# password box still pops up during the waits, so a person can fix it sooner.
OV_SECOND_FAIL_WAIT_MINUTES = 3 * 60
OV_THIRD_FAIL_WAIT_MINUTES = 24 * 60
OV_MAX_FAILS = 4
# WHEN IT IS THE SAVED PASSWORD (Eve 2026-12-29). OwnerVille never says "wrong
# password": it just shows the login page again, which is also what a slow
# security check or an outage looks like. The difference is what Lucy did: the
# check had PASSED, the form was sent, and the login page still came back. Three
# of those in a row (about four hours, by the waits above) and the box opens.
# NOT TWO: on 12/21 and 12/28 offices bounced twice an hour apart and got in
# by themselves, and OwnerVille's 11/30 outage bounced a dozen -- a password
# box then asks for one that is fine. A failure where the form never went out
# says nothing about the password and is not counted at all (_note_unsent).
OV_REFUSED_BEFORE_BOX = 3
OV_BOX_COOLDOWN_MINUTES = 12 * 60     # twice a day at most, like SaraPlus
# Not seen yet from OwnerVille, but if it ever does say it, believe it at once.
_REFUSED_RE = re.compile(
    r"(?:invalid|incorrect|wrong)[^.\n]{0,40}(?:password|credentials|login)"
    r"|(?:password|credentials|login)[^.\n]{0,40}(?:invalid|incorrect|wrong)",
    re.IGNORECASE)
# SEEN LOCKED TWICE = THE LOCK IS OWNERVILLE'S, not this browser's. Jenny
# 2026-10-13: fresh cookies and a freshly typed password both landed on the
# same "Admin unlock required" page. Only OwnerVille support undoes that, so
# check once a day (the unlock gets noticed) and never ask for the password
# -- a password cannot fix a lock.
OV_LOCK_CONFIRMED_RECHECK_MINUTES = 24 * 60

# WHERE THE PASSWORD GOES. These used to say "open Lucy Reports and re-enter
# it" -- there is no such thing to open on an owner's Mac (Megan 2026-10-12:
# 'what is "open Lucy Reports"??'). The fix comes to them instead: once the
# sign-in is on hold, a box asking for the OwnerVille password pops up on
# that computer when somebody is at it (autoprompt "ownerville_password").
_PASSWORD_BOX = ("A box asking for your OwnerVille password will pop up on "
                 "this computer -- type it there and Lucy starts again.")
# KEEP "locked page" IN IT: post.py recognises this fault by those words on
# the mini to DM the office (450f0d0), so rewording it silently ends the DM.
_LOCKED_MSG = (
    "OwnerVille shows Lucy a LOCKED page for the login %s (too many failed "
    "sign-ins), so Lucy cannot read your knocks. Typing the password again will not fix it -- "
    "only OwnerVille can. Email onboarding@ownerville.com and ask them to "
    "unlock that login. Lucy has stopped trying and checks once a day, so "
    "the board comes back by itself after the unlock. (If your own browser "
    "still works, that is a sign-in from before the lock.)")
# KEEP "stopped trying" IN THE STOP AND OUT OF THE WAIT: post._signin_system
# DMs the office on those words (a stop needs a person), and leaves the wait
# in the calm thread (a wait tries again by itself).
_BAD_LOGIN_MSG = (
    "Lucy could not sign in to OwnerVille with the saved password %d times in "
    "a row, so she has stopped trying (more tries can lock the account). "
    + _PASSWORD_BOX)
_BAD_LOGIN_WAIT_MSG = (
    "Lucy could not sign in to OwnerVille with the saved password %d times in "
    "a row. She waits so the account does not get locked, and tries once more "
    "after %s.")


def needs_password_box() -> bool:
    """True while signing in is held and it looks like the saved password:
    OwnerVille turned it down three times in a row with the security check passed, or Lucy
    has stopped trying altogether.

    NOT for a lock: the box was offered for one on 2026-10-13 and Jenny typed
    her password into it twice for nothing -- the lock is OwnerVille's."""
    if not ov_hold_message():
        return False
    hold = _read_hold()
    return (hold.get("reason") != "locked"
            and (int(hold.get("refused") or 0) >= OV_REFUSED_BEFORE_BOX
                 or int(hold.get("fails") or 0) >= OV_MAX_FAILS))


def held_on_lock() -> bool:
    """True when the last sign-in stopped on OwnerVille's LOCKED page --
    the one failure a retyped password cannot fix."""
    return _read_hold().get("reason") == "locked"


def _creds_fp(cr: Dict[str, str]) -> str:
    import hashlib
    raw = ("%s\n%s" % (cr.get("username", ""), cr.get("password", "")))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _read_hold() -> Dict:
    import json
    try:
        return json.loads(C.OV_HOLD_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _write_hold(hold: Dict) -> None:
    import json
    try:
        C.OV_HOLD_PATH.parent.mkdir(parents=True, exist_ok=True)
        C.OV_HOLD_PATH.write_text(json.dumps(hold))
    except OSError:
        pass


def clear_ov_hold() -> None:
    try:
        C.OV_HOLD_PATH.unlink()
    except OSError:
        pass


def ov_hold_message() -> str:
    """Why signing in is on hold right now, or '' when it is not.

    A hold set against a different saved login is stale -- somebody entered
    a new password -- and is dropped here."""
    hold = _read_hold()
    if not hold:
        return ""
    try:
        cr = C.ownerville_creds()
    except RuntimeError:
        return ""
    if hold.get("fp") != _creds_fp(cr):
        clear_ov_hold()
        return ""
    fails = int(hold.get("fails") or 0)
    until = hold.get("until")
    if until:
        try:
            if dt.datetime.fromisoformat(until) <= dt.datetime.now():
                return ""
        except ValueError:
            return ""
    if hold.get("reason") == "locked":
        return _LOCKED_MSG % cr["username"]
    if not until:
        if hold.get("reason") == "bad_login" and fails < OV_MAX_FAILS:
            # LEFT BY THE OLD RULE, which stopped for good at two failures
            # (Natalia, stuck since 11/19). Under this rule it is a wait that
            # is already over: one more try now, then the new schedule.
            return ""
        return _BAD_LOGIN_MSG % max(fails, 2)
    at = dt.datetime.fromisoformat(until)
    when = at.strftime("%H:%M")
    if at.date() != dt.date.today():
        when = "tomorrow at " + when     # the day-long wait reads as today otherwise
    if hold.get("reason") == "bad_login":
        return (_BAD_LOGIN_WAIT_MSG % (fails, when)
                + (" " + _PASSWORD_BOX
                   if int(hold.get("refused") or 0) >= OV_REFUSED_BEFORE_BOX
                   else ""))
    return ("The last OwnerVille sign-in failed; Lucy will try once more "
            "after %s." % when)


def _note_failure(cr: Dict[str, str], locked: bool, log=print,
                  refused: int = 0) -> None:
    """REFUSED: how much this failure says about the password (see
    OV_REFUSED_BEFORE_BOX): 0 nothing, 1 sent and bounced, all of it when told so."""
    fp = _creds_fp(cr)
    prev = _read_hold()
    refused += int(prev.get("refused") or 0) if prev.get("fp") == fp else 0
    fails = (int(prev.get("fails", 0)) if prev.get("fp") == fp else 0) + 1
    now = dt.datetime.now()
    if locked:
        again = prev.get("fp") == fp and prev.get("reason") == "locked"
        until = now + dt.timedelta(minutes=OV_LOCK_CONFIRMED_RECHECK_MINUTES
                                   if again else OV_LOCKED_RECHECK_MINUTES)
        hold = {"fp": fp, "reason": "locked", "fails": fails,
                "until": until.isoformat(timespec="seconds")}
        log("OwnerVille says this account is locked; not trying until %s"
            % until.strftime("%H:%M"))
    elif fails >= OV_MAX_FAILS:
        hold = {"fp": fp, "reason": "bad_login", "fails": fails, "until": ""}
        log("OwnerVille sign-in failed %d times on this password; holding "
            "until it is re-entered" % fails)
    elif fails >= 2:
        wait = (OV_SECOND_FAIL_WAIT_MINUTES if fails == 2
                else OV_THIRD_FAIL_WAIT_MINUTES)
        until = now + dt.timedelta(minutes=wait)
        hold = {"fp": fp, "reason": "bad_login", "fails": fails,
                "until": until.isoformat(timespec="seconds")}
        log("OwnerVille sign-in failed %d times on this password; trying "
            "once more after %s" % (fails, until.strftime("%Y-%m-%d %H:%M")))
    else:
        until = now + dt.timedelta(minutes=OV_RETRY_MINUTES)
        hold = {"fp": fp, "reason": "failed", "fails": fails,
                "until": until.isoformat(timespec="seconds")}
        log("OwnerVille sign-in failed; not trying again until %s"
            % until.strftime("%H:%M"))
    hold["refused"] = refused
    _write_hold(hold)


def _note_unsent(cr: Dict[str, str], log=print,
                 minutes: int = OV_RETRY_MINUTES) -> None:
    """The form was never sent, or OwnerVille accepted it, so this is NOT a
    strike: wait the usual hour (a window every two minutes is the
    alternative) and leave the count of refused passwords as it was."""
    fp = _creds_fp(cr)
    prev = _read_hold()
    fails = int(prev.get("fails", 0)) if prev.get("fp") == fp else 0
    refused = int(prev.get("refused") or 0) if prev.get("fp") == fp else 0
    until = dt.datetime.now() + dt.timedelta(minutes=minutes)
    _write_hold({"fp": fp, "reason": "check", "fails": fails,
                 "refused": refused,
                 "until": until.isoformat(timespec="seconds")})
    log("OwnerVille sign-in not sent; not trying again until %s"
        % until.strftime("%H:%M"))


def stop_if_refused(log=print) -> bool:
    """After the password box: OwnerVille just refused what was typed, so Lucy
    never tries it by herself (Eve 2026-12-29: "no queremos tener problemas"
    with locked accounts). Only typing a password again brings it back. A
    check that did not pass or no internet says nothing, and changes nothing."""
    hold = _read_hold()
    if hold.get("reason") == "locked" or not int(hold.get("refused") or 0):
        return False
    try:
        C.ov_refused_path().write_text(str(hold.get("fp") or ""))
    except OSError:
        pass
    _write_stop(str(hold.get("fp") or ""))
    log("OwnerVille refused the typed password; not trying it again")
    return True


def _write_stop(fp: str) -> None:
    _write_hold({"fp": fp, "reason": "bad_login", "fails": OV_MAX_FAILS,
                 "refused": OV_REFUSED_BEFORE_BOX, "until": ""})


def _refused_when_typed(cr: Dict[str, str]) -> bool:
    try:
        return C.ov_refused_path().read_text().strip() == _creds_fp(cr)
    except OSError:
        return False


def _after_login_text(page) -> str:
    """The words on the page Login landed on, on one line. Never raises."""
    try:
        return " ".join(str(page.inner_text("body", timeout=5_000)).split())
    except Exception:  # noqa: BLE001
        return ""


# After Login, OwnerVille passes through a chain of redirects. K.login gives it
# 5 seconds; the next thing _session did was open another page, which throws an
# unfinished sign-in away. 12/29-12/31: 13 of 24 bounces were still on a BLANK
# page at that point, nearly all 7:40-8:30 PM when OwnerVille is slowest.
LANDING_WAIT_S = 20
# OwnerVille let her in and then dropped the session (Raf, 12/29 20:17: his own
# menu on screen, the login page a moment later). Not a password problem.
OV_DROPPED_RETRY_MINUTES = 20


def _wait_to_land(page) -> str:
    """The words on the page once Login has really finished. Never raises."""
    text = ""
    for _ in range(LANDING_WAIT_S // 2):
        text = _after_login_text(page)
        if _let_in(text) or _REFUSED_RE.search(text):
            break
        try:
            page.wait_for_timeout(2_000)
        except Exception:  # noqa: BLE001
            break
    return text


def _let_in(text: str) -> bool:
    """Only a signed-in OwnerVille page carries a Logout link."""
    return bool(re.search(r"\blog\s?out\b", text or "", re.IGNORECASE))


def _session(page, log=print) -> str:
    """An rqst token, signing in only if the profile's session has lapsed."""
    rqst = K.capture_rqst(page)
    if rqst:
        log("OwnerVille session still good")
        clear_ov_hold()
        return rqst

    try:
        cr = C.ownerville_creds()
    except RuntimeError as e:
        raise KnocksProblem(str(e))

    held = ov_hold_message()
    if held:
        raise KnocksProblem(held)

    # Somebody signed in by hand after the refusal and that session has ended:
    # the saved password is still the refused one, so ask, do not try.
    if _refused_when_typed(cr):
        _write_stop(_creds_fp(cr))
        raise KnocksProblem(ov_hold_message())

    log("OwnerVille session has lapsed — signing in")
    said: List[str] = []            # goes home with a failure: did the check pass?
    said += ["asked for the session: " + a for a in K.LAST_ASK]

    def _say(line) -> None:
        said.append(str(line))
        log(line)
    # NEVER AN EMPTY FORM (12/28: 14 offices bounced to the login page in one
    # day, three of them long enough to stop). The form went in on a fixed 60s
    # whether or not the security box had passed, and each bounce counted as a
    # refused password. Same wait the AppStream sign-in has had since 12/9.
    # ONE go only: a second fresh page would not fit the watchdog's 5 minutes.
    try:
        K.login(page, cr["username"], cr["password"], log=_say,
                wait_for_pass=True)
    except K.SecurityCheckPending:
        # THE SESSION MAY HAVE BEEN THERE ALL ALONG (capture_rqst). Nothing
        # was sent, so asking again costs a page load and can save the hour.
        # THE HOLD FIRST: a run cut off while asking must still be holding.
        _note_unsent(cr, log=log)
        seen = _page_evidence(page, said)        # before asking leaves the page
        rqst = K.capture_rqst(page)
        if rqst:
            log("OwnerVille session is good after all -- no sign-in needed")
            clear_ov_hold()
            return rqst
        problem = KnocksProblem(
            "OwnerVille's security check did not finish, so Lucy did not "
            "press Login. She waits an hour before trying again.")
        problem.seen = seen
        raise problem
    except K.AccountLocked:
        _note_failure(cr, locked=True, log=log)
        problem = KnocksProblem(_LOCKED_MSG % cr["username"])
        problem.seen = _page_evidence(page, [])
        # The lock lives with this browser (Jenny could sign in herself), so
        # the next try goes in as a browser OwnerVille has not seen fail.
        try:
            page.context.clear_cookies()
        except Exception:  # noqa: BLE001
            pass
        raise problem
    except Exception as e:  # noqa: BLE001
        # login() says "security check: ..." right before it presses Login.
        # Without that line the form never went out (no internet, a page that
        # did not load), so it is neither a strike nor a refused password.
        if any("security check:" in s for s in said):
            _note_failure(cr, locked=False, log=log)
        else:
            _note_unsent(cr, log=log)
        problem = KnocksProblem(
            "Could not sign in to OwnerVille (%s). Lucy waits an hour before "
            "trying again." % type(e).__name__)
        problem.seen = _page_evidence(page, said)
        raise problem
    except BaseException:
        # The watchdog cut the run off mid sign-in (SweepTimeout is not an
        # Exception). Without a hold the next tick opens the window again.
        _note_unsent(cr, log=log)
        raise

    # READ IT NOW: capture_rqst leaves this page, and with it any message.
    answer = _wait_to_land(page)
    rqst = K.capture_rqst(page)
    if not rqst:
        if _let_in(answer):
            said.append("signed in, then dropped: %s" % answer[:300])
            _note_unsent(cr, log=log, minutes=OV_DROPPED_RETRY_MINUTES)
            problem = KnocksProblem(
                "OwnerVille let Lucy in and then dropped the session. Lucy "
                "tries again in %d minutes." % OV_DROPPED_RETRY_MINUTES)
            problem.seen = _page_evidence(page, said)
            raise problem
        said.append("right after Login the page said: %s" % (answer[:300] or "nothing"))
        passed = any("security check: passed" in s for s in said)
        _note_failure(cr, locked=False, log=log,
                      refused=OV_REFUSED_BEFORE_BOX if _REFUSED_RE.search(answer)
                      else int(passed and bool(answer)))
        # WHAT THE SIGN-IN LANDED ON. 79 of these on Jenny's laptop
        # (2026-10-12) and not one said what the page showed.
        problem = KnocksProblem(
            "Signed in to OwnerVille but it did not open a working session. "
            "Lucy waits an hour before trying again.")
        problem.seen = _page_evidence(page, said)
        raise problem
    clear_ov_hold()
    return rqst


SESSION_RECHECK_MS = 15_000


def _has_session(p, log=print) -> bool:
    """Cheap headless probe: is the profile's OwnerVille session still live?

    A "no" is asked twice before it opens a sign-in window: OwnerVille's slow
    spells pass, and a window nobody needed is a security check that can
    stall. Once only while signing in is on hold -- no window would open."""
    ctx = _context(p, True)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if K.capture_rqst(page):
            return True
        if ov_hold_message():
            return False
        page.wait_for_timeout(SESSION_RECHECK_MS)
        return bool(K.capture_rqst(page))
    except Exception:  # noqa: BLE001
        return False
    finally:
        try:
            ctx.close()
        except Exception:  # noqa: BLE001
            pass


def read_knocks(day: Optional[dt.date] = None, *, headless: bool = True,
                campaign: str = "",
                log=print) -> Dict[str, List[Dict]]:
    """Today's grid AND time tracker for this office, both raw.

    {'rows': [...], 'time_tracker': [...]}. The gaps live in the second one --
    the disposition grid has no idea how long a rep stood still -- and a board
    without them reads as "nobody was idle" rather than "we did not look".
    """
    from patchright.sync_api import sync_playwright

    day = day or C.today()
    mdy = day.strftime("%m/%d/%Y")      # NOT %-m/%-d: that is not portable

    with sync_playwright() as p:
        # A window ONLY when one is actually needed. The security check on the
        # password step never clears for a headless browser, so a lapsed
        # session has to be re-established in a visible one -- but that is the
        # rare case, and making every sweep visible would put a browser on the
        # owner's screen four times an hour for no reason.
        show = headless and not _has_session(p, log=log)
        if show:
            # No window at all while signing in is on hold: the window IS
            # the popup the owner keeps closing (Jenny, 2026-10-12).
            held = ov_hold_message()
            if held:
                raise KnocksProblem(held)
        # IN THE BACKGROUND WHERE THAT IS ON TRIAL (Megan 2026-11-13: "they
        # almost don't even know that Lucy is running on their machine").
        # The window is still a real one -- the security check needs it --
        # but the guard hides it the moment it comes forward and puts back
        # what the owner was using. One office first; a computer whose hidden
        # sign-in ever fails goes back to the window in view by itself
        # (quiet_window).
        quiet, guard = False, None
        if show:
            try:
                from automations.icd_alerts import quiet_window as QW
                quiet = QW.use_quiet()
                if quiet:
                    guard = QW.Guard(C.OV_PROFILE_DIR).start()
            except Exception:  # noqa: BLE001 -- the old window is the fallback
                quiet, guard = False, None
        if show:
            log("OwnerVille needs signing in again — %s"
                % ("in the background" if quiet
                   else "opening a window briefly"))
        ctx = _context(p, headless and not show, quiet=quiet)
        # KEEP WHAT THE READ SAW. When the grid never appears, the traceback
        # says only that -- and from a laptop we cannot open, that was the
        # whole story. Jamis (2026-10-06): signed in, campaigns pinned, no
        # table, for four hours, while the same office impersonated from
        # Lucy 2 served its grid at once. The log lines, the URL the page
        # ended on and the first words of its body are the difference.
        seen: List[str] = []

        def _l(msg: str) -> None:
            seen.append(str(msg))
            log(msg)

        # WHAT THE PAGE ASKED THE SERVER FOR. On Jamis's new-UI account the
        # dispositions page lands on the right client (D2DClientDropdown
        # currentId = the pin) and still renders no grid; the grid is filled
        # by an AJAX call, so the calls and their statuses are the next thing
        # to read -- and the data call's URL is what would let this reader
        # fetch rows on either UI.
        wire: List[str] = []

        def _on_response(resp):
            try:
                url = resp.url
                if "ownerville" not in url or any(
                        url.split("?")[0].lower().endswith(x) for x in
                        (".js", ".css", ".png", ".gif", ".svg", ".woff", ".woff2",
                         ".ico", ".jpg", ".ttf", ".map")):
                    return
                wire.append("%s %s" % (resp.status, url[:150]))
            except Exception:  # noqa: BLE001
                pass

        def _on_console(msg):
            try:
                if msg.type in ("error", "warning"):
                    wire.append("console %s: %s" % (msg.type, msg.text[:140]))
            except Exception:  # noqa: BLE001
                pass

        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.on("response", _on_response)
            page.on("console", _on_console)
            try:
                rqst = _session(page, log=_l)
            except KnocksProblem as e:
                if quiet:
                    # ONE FAILED TRY ENDS THE TRIAL ON THIS COMPUTER. Whether
                    # the hidden window was the reason or not cannot be told
                    # from here, and a second failed sign-in is an hour's
                    # hold and one step nearer a locked account.
                    QW.note_failed(str(e))
                    QW.report(False, guard.hidden if guard else 0,
                              why="%s\n%s" % (e, "\n".join(seen[-12:])),
                              release=CODE_RELEASE)
                raise
            if quiet and any("has lapsed" in m for m in seen):
                # Only when a sign-in really happened: a session that turned
                # out to be good after all proves nothing about the window.
                QW.report(True, guard.hidden if guard else 0,
                          why="\n".join(seen[-12:]), release=CODE_RELEASE)
            # PIN THE CAMPAIGN FIRST. The campaign is a sticky session-global
            # in OwnerVille, so an unpinned read on a multi-campaign owner
            # returns whatever THEY last clicked. Whether the grid that
            # arrives really is that campaign's is checked on our side,
            # against the rows -- a pin can fail to take and still serve a
            # grid (Calvin, 2026-09-02).
            cid = C.CAMPAIGN_IDS.get((campaign or "").strip().lower()) \
                if campaign else C.campaign_id()
            if cid:
                K.pin_campaign(page, rqst, cid, log=_l)
            K.navigate(page, rqst, mdy, log=_l)
            # THE NEW OWNERVILLE (V2) IGNORES THE p=88 PIN SERVER-SIDE. Jamis
            # (2026-10-06) got no grid at all; Roshan (2026-10-08, pinned to
            # Box) got the AT&T grid and the poster withheld her board. On a
            # page that carries the V2 client switcher, choose the client
            # through the page's own control every read, then land again.
            if cid and _is_v2(page):
                _l("new-interface page: choosing the client through its own switcher")
                if _choose_client(page, cid, campaign, log=_l):
                    # THE SAME THREE TRIES AS THE FIRST LANDING. This one had
                    # a single 25s try, and it is the heavier load of the two
                    # (the grid again, now for the chosen client). Colten
                    # (2026-11-11): 126 knocks reads lost in six days, every
                    # one of them a timeout on this line; a slow Mac or a slow
                    # line never got a second go.
                    K.navigate(page, rqst, mdy, log=_l)
            try:
                try:
                    rows = K.read_rows(page, log=_l)
                except K.OwnervilleError:
                    # HIS OWNERVILLE ASKS ON THE PAGE. Jamis (2026-10-06):
                    # signed in, campaign pinned through p=88, and the page
                    # rendered "Choose a Client -- B2B AT&T SBS / B2B-BOX-
                    # Energy" with no table at all, for four hours. On that
                    # build the pin is not enough; the client has to be
                    # picked in the page's own selector. So pick it, land
                    # on the page once more, and read again.
                    if not _choose_client(page, cid, campaign, log=_l):
                        raise
                    K.navigate(page, rqst, mdy, log=_l)   # three tries, as above
                    rows = K.read_rows(page, log=_l)
            except K.OwnervilleError as e:
                # STAMPED WITH THE RELEASE: the relay folds same-summary
                # faults and keeps the FIRST detail, so a new release's
                # evidence would otherwise land under the old release's
                # cut-off text. One row per release, not one per sweep.
                # THE CODE'S OWN STAMP, not the release file on disk: twice
                # today (.4, .6) an update landed while a sweep was mid-read,
                # the stamp came from the new file and the evidence from the
                # old code, and the one row that release gets was spent on it.
                problem = KnocksProblem(
                    "%s (what the page showed is in the fault detail, "
                    "code %s)" % (e, CODE_RELEASE))
                problem.seen = _page_evidence(page, seen, wire)
                raise problem
            # Never fatal: the disposition half is still worth handing over,
            # and losing the whole board because the gaps endpoint blipped
            # would be the wrong trade.
            try:
                tracker = K.fetch_time_tracker(page, rqst, mdy, log=log)
            except Exception as e:  # noqa: BLE001
                log("time tracker failed (%s) — gaps will be blank"
                    % type(e).__name__)
                tracker = []
            # CONSUMER TALLIES, B2B only (Jamis 2026-11-14; Megan 2026-11-15:
            # every B2B board). One more same-origin call on the page we are
            # already on -- nothing opens, nothing is clicked. Never fatal:
            # the knocks still go if it fails, without the consumer columns.
            if cid in (C.CAMPAIGN_IDS["b2b_att"], C.CAMPAIGN_IDS["b2b_box"]):
                try:
                    tally = K.fetch_consumer_tally(page, rqst, day.isoformat(),
                                                   log=log)
                    if tally is not None:
                        K.attach_consumer(rows, tally, log=log)
                except Exception as e:  # noqa: BLE001
                    log("consumer tally failed (%s) — knocks go without it"
                        % type(e).__name__)
            return {"rows": rows, "time_tracker": tracker}
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass
            if guard:
                guard.stop()
