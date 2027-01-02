"""Run the bookmarklet's own code from Python, in a driven Apex page.

Megan, 2026-11-10: *"we need it to do both like it does now for raf — look at
pending and complete if existing or create if not on there yet."*

`filler.py` ALREADY DOES BOTH, and has been doing Raf's weeks since September:
`runPerson` completes the three tabs of somebody on Pending, `addMissing`
creates the ones Apex has never heard of, behind an All Employees check so a
create never lands on an existing payroll record. What it cannot do is run
without a person pasting a bookmarklet.

`eco_run` is the other end -- headless, per office, on the ICD's own machine --
and it only ever learned to fill the create form. So the gap is not "what
should it do"; it is "that logic is in a browser and this is Python".

THIS LOADS THAT LOGIC RATHER THAN RE-IMPLEMENTING IT. `_JS` is an ordinary
script that installs its entry points on `window`, so a driven page can
evaluate it and then call them. Writing a third filler against a page this
session cannot see is exactly how the first two came to disagree.

WHAT IS DELIBERATELY NOT HERE: any decision about who is in the week, any
Social, and any Save of its own. The script saves as it always has; this only
starts it and reads back what it said.
"""
from __future__ import annotations

import re

import json
import json as _json
from typing import Dict, List, Optional

from automations.apex_new_starts import filler as F

# Installed by the script on load. Checked by name rather than assumed, because
# a script that half-evaluates leaves some of these and not others, and calling
# a missing one reads as "Apex refused it".
ENTRY_POINTS = ("__ansAddMissing", "__ansOpen", "__ansDoPage", "__ansRoster",
                "__ansRunPerson", "__ansExistsAnywhere", "__ansGoSpa")


def script(people: Optional[List[Dict]] = None, week: str = "") -> str:
    """The bookmarklet's body, as plain evaluatable JavaScript.

    NOT `build_js`: that minifies to one line and wraps it in `javascript:` for
    an href, and `_guard` rejects HTML entities that only matter inside one.
    Evaluated directly, neither applies -- and keeping the newlines means a
    stack trace from it still names a line.
    """
    return F._JS % {
        "data": json.dumps(people, separators=(",", ":")) if people is not None else "null",
        "week": str(week).replace("'", ""),
        "build": F._now_stamp().replace("'", ""),
        "notice": "null",
        "start": "",
        "built_at": str(int(F._now_ms())),
        "role": json.dumps(F.SECURITY_ROLE_LABEL.lower()),
    }


def load(page, people: Optional[List[Dict]] = None, week: str = "",
         log=print) -> List[str]:
    """Evaluate the script in `page`; return the entry points that appeared.

    Raises nothing on a partial load -- the caller decides, because "three of
    four" is a different problem from "none", and a missing one must never be
    called and read back as Apex refusing something.
    """
    # REMEMBER WHAT WAS INJECTED. A reload drops every entry point, and the
    # run then stands on a page with no engine: to_roster loses its SPA hop,
    # falls back to the nav link and cannot move, which is what the create
    # form looked like for five rounds (probe_create, 2026-12-14 -- the
    # reload itself took 0.1s; it was the empty page after it that stuck).
    src = script(people, week)
    try:
        page._ans_script = src           # noqa: SLF001 -- our own attribute
    except Exception:                    # noqa: BLE001
        pass
    page.evaluate(src)
    got = page.evaluate(
        "(names) => names.filter(n => typeof window[n] !== 'undefined')",
        list(ENTRY_POINTS))
    missing = [n for n in ENTRY_POINTS if n not in got]
    if missing:
        log("  the Apex script loaded only partly — missing %s"
            % ", ".join(missing))
    else:
        log("  Apex script loaded (%d entry points)" % len(got))
    return list(got)



def in_page_world(page, body_js, arg=None):
    """Run `body_js` in the PAGE's own world and return what it gives back.

    WHY THIS EXISTS. The machine drives Chrome with patchright, the stealth
    fork, and its `evaluate` runs in an ISOLATED world on purpose. The DOM is
    shared, so typing and clicking work and a plain text box fills -- which is
    why the first two tabs of a record save perfectly. But `window.angular`,
    jQuery and Kendo all belong to the page, and from the isolated world they
    are simply undefined. The tax tab's two pickers are Kendo comboboxes and
    its Social is a custom `apex-masked-secret` directive, so every one of
    them needs the page's own objects to commit a value to Angular's model.
    That is the whole reason this tab filled, read back correct, reported
    valid, fired its submit and still never posted: the boxes had the text,
    Angular's model never did, and its handler had nothing to send.

    A <script> element appended to the document always executes in the page's
    world, whatever world created it, and the DOM is the shared channel back.
    So the body runs there and leaves JSON on an attribute this side reads.
    """
    # BUILT ENTIRELY HERE, NOT INSIDE ANOTHER JS STRING. The first version
    # of this assembled the injected source inside the evaluate, nesting
    # quotes three deep, and shipped a script with a syntax error: every
    # field came back "could not reach the page's world" and a whole run was
    # spent on it. Python does the quoting now, and the evaluate only hands
    # the finished text to a script element.
    src = (
        "try{"
        " const arg = %s;"
        " const r = (function(){ %s })();"
        " document.documentElement.setAttribute('data-ans-out',"
        "   JSON.stringify(r === undefined ? null : r));"
        "}catch(e){"
        " document.documentElement.setAttribute('data-ans-out',"
        "   JSON.stringify('threw: ' + e.message));"
        "}" % (_json.dumps(arg), body_js))
    wrapped = (
        "(text) => {"
        " const d = document.documentElement;"
        " d.removeAttribute('data-ans-out');"
        " const s = document.createElement('script');"
        " s.textContent = text;"
        " d.appendChild(s);"
        " s.remove();"
        " const out = d.getAttribute('data-ans-out');"
        " d.removeAttribute('data-ans-out');"
        " return out;"
        "}")
    try:
        raw = page.evaluate(wrapped, src)
    except Exception as exc:       # noqa: BLE001 -- never fatal
        return {"error": "could not reach the page's world: %s" % exc}
    if raw is None:
        return {"error": "the page's world returned nothing"}
    try:
        return _json.loads(raw)
    except Exception:              # noqa: BLE001
        return {"error": "unreadable answer: %s" % str(raw)[:120]}


# The body that commits one field the way the page's own code would: a Kendo
# combobox through its widget, anything else through Angular's own model
# controller. Both are reached with jQuery's data, which only the page has.
_COMMIT_JS = """
const g = (n) => [...document.querySelectorAll('input,select')]
  .find(e => (e.getAttribute('name') || e.id) === n);
const el = g(arg.name);
if (!el) return {name: arg.name, did: 'absent'};
// When fromBox is set the value is already in the box -- typed by the
// keyboard, which is the only thing that ever holds a Social. Read it from
// there so nothing secret has to travel.
const val = arg.fromBox ? String(el.value || '') : String(arg.value);
if (arg.fromBox && !val) return {name: arg.name, did: 'the box is empty'};
const $ = window.jQuery;
if (!$) return {name: arg.name, did: 'no jQuery even here'};
const data = $(el).data() || {};
let did = 'nothing';
// A KENDO WIDGET OWNS ITS OWN MODEL. Select the row whose text matches and
// the widget writes its value field -- MaritalStatusID, the "4" Apex wants
// -- and raises the change its ngModel listens for. Writing the model by
// hand afterwards put the DISPLAY TEXT where that id belongs: the first
// version of this left MaritalStatus reading "Single or Married filing"
// instead of "4", which is the wrong value in a payroll field. So the two
// routes are exclusive: the widget's, or Angular's, never both.
const w = data.kendoComboBox || data.kendoDropDownList;
if (w) {
  let took = false;
  try {
    const items = (w.dataSource && w.dataSource.view) ? w.dataSource.view() : [];
    for (let i = 0; i < items.length; i++) {
      const t = String(w.options.dataTextField ? items[i][w.options.dataTextField]
                                               : items[i]);
      if (t && t.toLowerCase() === String(val).toLowerCase()) {
        w.select(i); took = true; break;
      }
    }
  } catch (e) {}
  if (!took) { w.value(val); }
  w.trigger('change');
  did = took ? "by picking its own row" : "through its Kendo widget";
  return {name: arg.name, did: did,
          nowShows: arg.secret ? (String(el.value || '').length + ' characters')
                               : String(el.value || ''),
          valid: !/ng-invalid/.test(el.className)};
}
const ctl = data.$ngModelController;
if (ctl) {
  ctl.$setViewValue(val);
  ctl.$render();
  ctl.$setDirty();
  ctl.$setTouched();
  did = did === 'nothing' ? "through Angular's own model"
                          : did + " and Angular's model";
  const sc = ctl.$$scope || (ctl.$$parentForm && ctl.$$parentForm.$$scope);
  try { if (sc && sc.$applyAsync) sc.$applyAsync(); } catch (e) {}
}
return {name: arg.name, did: did,
        nowShows: arg.secret ? (String(el.value || '').length + ' characters')
                             : String(el.value || ''),
        valid: !/ng-invalid/.test(el.className)};
"""



# WHAT APEX'S OWN MODEL HOLDS, read from inside the page. Every
# "(no ng-model)" line in this report's logs came from the isolated world
# and meant only that Angular was unreachable, never that the model was
# empty -- a whole night was spent reasoning from it. Debug info is off on
# this build so `.scope()` gives nothing, but an ngModelController carries
# `$$scope`, and from the page's world that is a real way in.
#
# NO SOCIAL IS EVER REPORTED, not the typed one and not the one already on
# the record: a Social in a log is a Social in the relay's result and on
# anyone's screen. Both are reported as presence or a count, never a value,
# masked or otherwise.
_MODEL_JS = """
const g = (n) => [...document.querySelectorAll('input,select')]
  .find(e => (e.getAttribute('name') || e.id) === n);
const $ = window.jQuery;
if (!$) return 'no jQuery even in the page';
let vm = null;
for (const n of ['MaritalStatus', 'StateToBeTaxedIn', 'SSN']) {
  const el = g(n);
  if (!el) continue;
  const ctl = ($(el).data() || {}).$ngModelController;
  const sc = ctl && ctl.$$scope;
  if (sc && sc.vm) { vm = sc.vm; break; }
}
if (!vm) return 'no controller reachable from any of the three';
const b = vm.employeeBankInfo;
if (!b) return 'the controller has no employeeBankInfo';
const shown = {};
for (const k of ['MaritalStatusID', 'MaritalStatus', 'StateToBeTaxedIn',
                 'ClaimDependants', 'CountryID', 'StateWorkingIn',
                 'StateAbbrevation', 'EmployeeID']) {
  if (k in b) shown[k] = (b[k] === null || b[k] === undefined) ? null
                                                              : String(b[k]);
}
shown.CurrentSSN = b.CurrentSSN ? 'one on file' : 'none on file';
shown.SSN = b.SSN ? (String(b.SSN).length + ' characters') : 'EMPTY';
shown.ConfirmSSN = b.ConfirmSSN ? (String(b.ConfirmSSN).length + ' characters')
                                : 'EMPTY';
return shown;
"""


def model_in_page(page, log=print):
    """Say what Apex's own view model holds, from inside the page."""
    got = in_page_world(page, _MODEL_JS)
    if isinstance(got, dict) and got.get("error"):
        log("    could not read Apex's model: %s" % got["error"])
    elif isinstance(got, str):
        log("    Apex's own model: %s" % got)
    elif isinstance(got, dict):
        log("    Apex's own model holds: %s"
            % ", ".join("%s=%s" % (k, v) for k, v in sorted(got.items())))
    return got


# THE CONFIRMATION NEVER REACHED THE MODEL. Read from inside the page on
# 1/2, after everything else had been made to work:
#
#   MaritalStatusID=4, SSN=9 characters, ConfirmSSN=EMPTY
#
# The box held eleven characters and read valid, and Apex's own model had
# nothing in it. A tab whose two Socials do not match is a tab its handler
# refuses, and it refuses the way we have been watching all along: the
# submit fires, nothing posts, no error anywhere.
#
# The Social is already in the model, put there by the keyboard through
# Apex's own masked-secret directive, which is why SSN reads nine digits
# rather than the eleven-character display. So the confirmation is filled
# FROM THE MODEL, inside the page: the same digits the person's own second
# typing would have produced. Nothing secret crosses the boundary in either
# direction, and nothing is logged but whether it matched afterwards.
_CONFIRM_JS = """
const g = (n) => [...document.querySelectorAll('input,select')]
  .find(e => (e.getAttribute('name') || e.id) === n);
const $ = window.jQuery;
if (!$) return 'no jQuery even in the page';
const el = g('SSN');
const ctl = el ? (($(el).data() || {}).$ngModelController) : null;
const sc = ctl && ctl.$$scope;
const b = sc && sc.vm && sc.vm.employeeBankInfo;
if (!b) return 'no model reachable';
if (!b.SSN) return 'the model has no Social to confirm';
if (b.ConfirmSSN && String(b.ConfirmSSN) === String(b.SSN))
  return 'the confirmation already matched';
// THROUGH THE CONTROL, NOT THE MODEL OBJECT. Writing b.ConfirmSSN
// directly leaves the control in the form's $error.required: the value is
// in the model, the form still counts the box as empty, and Apex's
// onSubmit checks vm.editForm.$valid and returns without sending. Proved
// on a live record 1/2: a model write left the control in $error.required,
// $setViewValue cleared it.
const cel = g('ConfirmSSN');
const cctl = cel ? (($(cel).data() || {}).$ngModelController) : null;
if (!cctl) return 'the confirmation box has no controller';
cctl.$setViewValue(String(b.SSN));
cctl.$render();
try { cctl.$validate(); } catch (e) {}
cctl.$setDirty(); cctl.$setTouched();
try { if (sc.$applyAsync) sc.$applyAsync(); } catch (e) {}
return (String(b.ConfirmSSN) === String(b.SSN))
  ? 'the confirmation now matches the Social'
  : 'the confirmation still does not match';
"""


def confirm_the_social(page, log=print):
    """Make Apex's model hold the same Social twice, from inside the page."""
    got = in_page_world(page, _CONFIRM_JS)
    if isinstance(got, dict) and got.get("error"):
        log("    could not confirm the Social: %s" % got["error"])
        return False
    log("    %s" % got)
    return "now matches" in str(got) or "already matched" in str(got)


# THE TAX STATE LANDS IN THE WRONG HALF OF THE MODEL. Read from inside the
# page on 1/2, with the confirmation already fixed:
#
#   StateToBeTaxedIn=0, StateWorkingIn=45
#
# Picking "Texas" in the State to be Taxed In combobox writes StateWorking-
# In and leaves StateToBeTaxedIn at 0. A record Apex HAS accepted was read
# the same way to see what it should be, rather than guessing a value into
# a payroll field: on an Active record both halves hold 45, with
# StateAbbrevation TX. So the one that stayed 0 is filled from the one that
# was set, which is the state the run asked for in the first place.
_TAXSTATE_JS = """
const g = (n) => [...document.querySelectorAll('input,select')]
  .find(e => (e.getAttribute('name') || e.id) === n);
const $ = window.jQuery;
if (!$) return 'no jQuery even in the page';
let vm = null;
for (const n of ['StateToBeTaxedIn', 'MaritalStatus', 'SSN']) {
  const el = g(n);
  if (!el) continue;
  const c = ($(el).data() || {}).$ngModelController;
  const sc = c && c.$$scope;
  if (sc && sc.vm) { vm = sc.vm; break; }
}
if (!vm) return 'no model reachable';
const b = vm.employeeBankInfo;
if (!b) return 'the controller has no employeeBankInfo';
const taxed = String(b.StateToBeTaxedIn === null ||
                     b.StateToBeTaxedIn === undefined ? '' : b.StateToBeTaxedIn);
const working = String(b.StateWorkingIn === null ||
                       b.StateWorkingIn === undefined ? '' : b.StateWorkingIn);
if (taxed && taxed !== '0') return 'the tax state was already ' + taxed;
if (!working || working === '0') return 'neither half of the tax state is set';
// THROUGH THE CONTROL (see the confirmation above): a model write does
// not clear the form's $error.required, and an invalid form is a save
// Apex never sends.
const el = g('StateToBeTaxedIn');
const ctl = el ? (($(el).data() || {}).$ngModelController) : null;
if (!ctl) return 'the tax state box has no controller';
ctl.$setViewValue(String(working));
ctl.$render();
try { ctl.$validate(); } catch (e) {}
ctl.$setDirty(); ctl.$setTouched();
try {
  const sc2 = ctl.$$scope;
  if (sc2 && sc2.$applyAsync) sc2.$applyAsync();
} catch (e) {}
return 'the tax state was 0 and is now ' + String(b.StateToBeTaxedIn);
"""


def set_tax_state(page, log=print):
    """Fill StateToBeTaxedIn when the pick only wrote StateWorkingIn."""
    got = in_page_world(page, _TAXSTATE_JS)
    if isinstance(got, dict) and got.get("error"):
        log("    could not set the tax state: %s" % got["error"])
        return False
    log("    %s" % got)
    return "now" in str(got) or "already" in str(got)


# WHAT APEX ITSELF THINKS OF THE FORM, before the Save is pressed. Angular's
# verdict lives on the form CONTROLLER ($valid, $error), not in the CSS
# classes this report has been reading: the classes said ng-valid on a form
# whose controller said $error.required, because a value written onto the
# model object never updates the control. Apex's onSubmit checks the
# controller, finds it invalid and returns WITHOUT SENDING -- the exact
# silence that cost days: the click lands, the submit fires, nothing posts,
# no error anywhere.
#
# It names the controls that are failing, so the answer to "why did it not
# save" is in the log instead of in the next theory.
_FORMVALID_JS = """
const $ = window.jQuery;
if (!$) return 'no jQuery even in the page';
const fo = [...document.querySelectorAll('form')]
  .find(f => (f.getAttribute('name') || '') === 'vm.editForm');
if (!fo) return 'no vm.editForm on this page';
const fc = $(fo).data('$formController');
if (!fc) return 'vm.editForm has no controller';
if (fc.$valid) return 'Apex calls the form valid';
const out = [];
for (const key of Object.keys(fc.$error || {})) {
  const who = (fc.$error[key] || []).map(c => c.$name || '(unnamed)');
  out.push(key + ': ' + who.join(', '));
}
return 'APEX CALLS THE FORM INVALID -- ' + (out.join(' | ') || 'no detail');
"""


def form_is_valid(page, log=print) -> bool:
    """Say whether Apex will send this form, and why not when it will not."""
    got = in_page_world(page, _FORMVALID_JS)
    if isinstance(got, dict) and got.get("error"):
        log("    could not read the form's verdict: %s" % got["error"])
        return True  # never block a save on a failed read
    log("    %s" % got)
    return "invalid" not in str(got).lower()

def commit_in_page(page, name, value, log=print, secret=False):
    """Put `value` into the field called `name` the way the page itself would.

    `secret` is for the Social: the value is never logged and never returned,
    only how many characters landed. It goes into Apex's own field in the
    page's own world and nowhere else -- not into this log, not into the run's
    output, not into the relay's result.
    """
    # A SECRET IS NEVER HANDED ACROSS. `Secret.reveal` has exactly one call
    # site in this report -- the keyboard -- and a second one here would put
    # a Social into an argument, a JSON string and a crash message. It is not
    # needed: the Social is already IN the box by the time this runs, so the
    # page's own code reads it out of the box and pushes that into the model.
    # Nothing secret crosses the boundary, in either direction.
    got = in_page_world(
        page, _COMMIT_JS,
        {"name": name,
         "value": None if value is None else str(value),
         "fromBox": value is None, "secret": bool(secret)})
    if isinstance(got, dict) and got.get("error"):
        log("    %s: %s" % (name, got["error"]))
        return False
    if isinstance(got, dict):
        log("    %s: committed %s (the box now reads %r, %s)"
            % (name, got.get("did"), got.get("nowShows"),
               "valid" if got.get("valid") else "still marked invalid"))
        return got.get("did") not in (None, "nothing", "absent")
    return False

def ready(page) -> bool:
    """Every entry point is there."""
    try:
        got = page.evaluate(
            "(names) => names.filter(n => typeof window[n] !== 'undefined')",
            list(ENTRY_POINTS))
    except Exception:          # noqa: BLE001
        return False
    return len(got) == len(ENTRY_POINTS)


def fresh_tab(page, log=print):
    """A NEW TAB IN THE SAME BROWSER, with the engine on it. Returns the new
    page, or None.

    The last resort, and the only escape that cannot be held by the tab it is
    escaping. The probe measured all three on the real site: reload 0.2s,
    typed URL 0.4s, new tab 2.3s with all 7 entry points -- and yet the run
    timed out on the same reload, on the same release. The difference is the
    tab itself: the run's has been driven by the engine for twenty minutes by
    then, the probe's is a minute old. A tab that does not exist yet cannot
    carry any of that (2026-12-14).

    Same context, so the same sign-in: nothing is typed again and nobody
    signs in twice. The stuck tab is closed, because leaving it open leaves
    its unsaved form to raise prompts at whatever acts next.
    """
    src = getattr(page, "_ans_script", None)
    try:
        ctx = page.context
        nt = ctx.new_page()
    except Exception as e:               # noqa: BLE001
        log("  could not open a fresh tab: %s" % type(e).__name__)
        return None
    try:
        nt.goto("https://apex.herbjoyent.com/roster",
                wait_until="domcontentloaded", timeout=30000)
        nt.wait_for_timeout(2500)
    except Exception as e:               # noqa: BLE001
        log("  the fresh tab could not reach the roster: %s" % type(e).__name__)
        try:
            nt.close()
        except Exception:                # noqa: BLE001
            pass
        return None
    if src:
        try:
            nt._ans_script = src         # noqa: SLF001 -- our own attribute
            nt.evaluate(src)
        except Exception as e:           # noqa: BLE001
            log("  fresh tab, but the engine would not load: %s"
                % type(e).__name__)
    # CLOSE THE OLD ONE. Its unsaved form would otherwise go on raising
    # prompts at whatever acts next.
    try:
        page.close()
    except Exception:                    # noqa: BLE001
        pass
    log("  opened a fresh tab on the roster -- the stuck one is closed")
    return nt


def reinject(page, log=print) -> bool:
    """Put the engine back after a reload. Returns whether it is there now.

    A page that never had `load` called on it has nothing to put back: that
    is False, not an exception, because the caller's next move is the same
    either way -- it cannot drive this page.
    """
    src = getattr(page, "_ans_script", None)
    if not src:
        return False
    try:
        page.evaluate(src)
    except Exception as e:               # noqa: BLE001
        log("  could not put the Apex script back: %s" % type(e).__name__)
        return False
    return ready(page)


def _plain(value) -> str:
    """The ONE place a Secret is unwrapped. Both the engine path and the
    driven path come through here, so `reveal()` stays countable: the wrapper
    is worth nothing the moment it is called in two places that each think
    they are the only one."""
    return (value.reveal() if hasattr(value, "reveal") else str(value or ""))


def hand_over(page, *, genders=None, socials=None, log=print) -> dict:
    """Put the two things only a PERSON ever supplied into the driven page.

    The engine reads a Gender out of `window.__ansGender` and a Social out of
    `window.__ansSSN`, keyed by its own `norm(name)`. In the extension a person
    types both into the panel. Driven, nobody is sitting there, so they have to
    arrive another way -- Gender off the office's onboarding board, the Social
    out of the signed Blue Ink packet.

    NOTHING IS LOGGED BUT COUNTS. A Social reaches this page and no further: it
    is written straight into the map the engine reads and never returned,
    echoed or put in a message. Unwrapping goes through `_plain`, the one
    `reveal()` call site in this module, which is the point of the wrapper.

    Returns {"genders": n, "socials": n} -- how many landed, never which.
    """
    pairs_g = {str(k): str(v) for k, v in (genders or {}).items() if str(v or "").strip()}
    pairs_s = {}
    for k, v in (socials or {}).items():
        raw = _plain(v)
        digits = "".join(c for c in raw if c.isdigit())
        # Nine digits or nothing. A short one would be typed into a payroll
        # record as a real Social and Apex would take it.
        if len(digits) == 9:
            pairs_s[str(k)] = digits
    page.evaluate(
        """([g, s]) => {
             const norm = x => (x || '').replace(/\\s+/g, ' ').trim().toLowerCase();
             window.__ansGender = window.__ansGender || {};
             window.__ansSSN = window.__ansSSN || {};
             for (const k in g) window.__ansGender[norm(k)] = g[k];
             for (const k in s) window.__ansSSN[norm(k)] = s[k];
           }""",
        [pairs_g, pairs_s])
    log("  handed the page %d gender(s) and %d Social(s)"
        % (len(pairs_g), len(pairs_s)))
    return {"genders": len(pairs_g), "socials": len(pairs_s)}


# What a person needs from Apex, decided BEFORE anything is typed.
COMPLETE = "complete"      # already on Pending — fill the three tabs
ADD = "add"                # Apex has never heard of them — create the record
BY_HAND = "by_hand"        # in Apex but not on Pending, or we could not tell
ALREADY = "already done"   # on Active: the record exists and is finished


# PAGES WE HAVE ASKED TO LEAVE. guard_unsaved() dismisses the leave-confirm so
# that a half-typed tab is never thrown away, and it is installed once per
# person and never taken off -- so by the eleventh person eleven dismissing
# handlers sit on the page. Playwright calls EVERY dialog listener in the
# order they were registered, and the first one to answer wins: the guard,
# always, because it was there first.
#
# That is why leaving a create form never worked. The reload, the address bar
# and the nav link were each blamed and each "fixed"; what actually happened
# every time was our own guard dismissing the beforeunload, cancelling the
# navigation, and leaving the page wedged -- reload timing out, goto raising.
# The isolated probe measured 0.1s because no guard was installed in it
# (2026-12-15).
#
# So a deliberate leave says so, and the guard accepts for that page alone.
# Nothing else changes: an unsaved TAB is still held, which is the whole
# point of the guard -- a create form we are abandoning has nothing worth
# keeping, and a tab mid-fill has everything.
_LEAVING_ON_PURPOSE: set = set()


def to_roster(page, log=print) -> bool:
    """Get to Roster -> Employees, the way the engine does.

    EVERY SIGNED-IN APEX SESSION LANDS ON THE CHANGE-PASSWORD PAGE, and that
    page has no roster on it -- a triage run straight from there was told the
    page offers "log off, support, feedback" and correctly refused everybody
    (2026-11-11). A page.goto redirects back to it, which is why this moves
    through the app's own router instead of the address bar.
    """
    # Already there.
    if "/roster" in (page.url or "").lower():
        return True

    # AN UNFINISHED CREATE FORM HOLDS THE PAGE. Apex guards /employees/new
    # with a leave-confirmation, and Playwright DISMISSES a dialog nobody
    # handles -- which cancels the navigation. A live run sat on
    # /employees/new and said "the Roster link did not land" for every person
    # after the first create, nine of them in one go (2026-12-12).
    #
    # REGISTERED BEFORE THE FIRST NAVIGATION, not after. The first try at
    # this put the handler in after the nav link was already clicked, so the
    # dialog had come and gone by then and the run stayed stuck -- the fix
    # shipped and changed nothing (2026-12-12, second time).
    #
    # Taken off again on the way out: a handler that accepts every dialog
    # for the life of the page would also accept one nobody here has thought
    # about. It covers leaving a page, and only that.
    def _leave(d):
        try:
            d.accept()
        except Exception:      # noqa: BLE001
            pass

    try:
        page.on("dialog", _leave)
    except Exception:          # noqa: BLE001
        _leave = None

    # ON A CREATE FORM, RELOAD FIRST -- it is the one thing measured to work.
    # The probe did exactly this on the real site: dirty the form, register a
    # handler, reload. 0.1s, one beforeunload accepted, page clean. The run
    # did it LAST instead -- SPA hop, nav-link click, then wait_for_url for
    # 12s on a URL that never changes -- and by then the reload timed out at
    # 45s. Same page, same code, different order; the order is what was
    # wrong (2026-12-14).
    if "/employees/new" in (page.url or "").lower():
        log("  on a create form -- reloading first, which is what works here")
        # SAY SO, so our own unsaved-guard lets the navigation through.
        _LEAVING_ON_PURPOSE.add(id(page))
        for how, ms in (("commit", 25000), ("domcontentloaded", 15000)):
            try:
                page.reload(wait_until=how, timeout=ms)
                break
            except Exception as e:       # noqa: BLE001
                log("  reload (%s) failed: %s" % (how, type(e).__name__))
        page.wait_for_timeout(2500)
        if reinject(page, log=log):
            try:
                page.evaluate(
                    "() => window.__ansGoSpa && window.__ansGoSpa('/roster')")
                page.wait_for_url("**/roster**", timeout=12000)
            except Exception:            # noqa: BLE001
                pass
        else:
            log("  the engine did not come back after the reload")
        if "/roster" in (page.url or "").lower():
            log("  left the create form and landed on the roster")
            _LEAVING_ON_PURPOSE.discard(id(page))
            if _leave is not None:
                try:
                    page.remove_listener("dialog", _leave)
                except Exception:        # noqa: BLE001
                    pass
            return True

    def _done(ok):
        _LEAVING_ON_PURPOSE.discard(id(page))
        if _leave is not None:
            try:
                page.remove_listener("dialog", _leave)
            except Exception:  # noqa: BLE001
                pass
        return ok

    # 1. The app's own router, which only exists INSIDE the Angular app. From
    #    the change-password page there is no injector to reach, so this
    #    quietly returns false there rather than erroring (2026-11-11).
    try:
        if page.evaluate("async () => await window.__ansGoSpa('/roster')"):
            page.wait_for_timeout(1200)
            return _done(True)
    except Exception:          # noqa: BLE001
        pass

    # 2. THE LEFT-HAND NAV. Apex lands every session on an ASP.NET Identity
    #    page that is not the Angular app at all -- no router to call, and a
    #    typed URL redirects straight back to it. The nav link is a real link
    #    and the only way across, which is why the instructions have always
    #    said to use it.
    try:
        went = page.evaluate(r"""() => {
            const want = [...document.querySelectorAll('a[href]')];
            const byHref = want.find(a => /[/]roster\b/i.test(a.getAttribute('href') || ''));
            const byText = want.find(a =>
                (a.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase() === 'employees');
            const hit = byHref || byText;
            if (!hit) return '';
            hit.click();
            return hit.getAttribute('href') || 'clicked';
        }""")
    except Exception as e:      # noqa: BLE001
        log("  could not reach the roster: %s" % type(e).__name__)
        return _done(False)
    if not went:
        log("  no Roster link on %s" % (page.url or "?"))
        return _done(False)
    try:
        page.wait_for_url("**/roster**", timeout=20000)
    except Exception:          # noqa: BLE001
        page.wait_for_timeout(2500)
    if "/roster" not in (page.url or "").lower():
        # THE GUARD MAY NOT BE A BROWSER DIALOG AT ALL. `page.on("dialog")`
        # above covers a native beforeunload box, and it was registered
        # before the first navigation precisely so it could not be missed --
        # and the page still sat on /employees/new for every person after a
        # create (2026-12-14). An Angular CanDeactivate guard renders its
        # "discard changes?" as a COMPONENT, in the DOM, so no dialog event
        # ever fires and nothing accepts it: the router resolves false, the
        # nav link's click is swallowed, and both routes out look like "the
        # link did not land".
        #
        # So: answer the modal in the page, then try the nav link once more.
        # Only a button whose whole label is one of these words -- never a
        # substring, because "Save and leave" is not "leave" and would file
        # a half-typed record.
        try:
            said = page.evaluate(r"""() => {
                const WORDS = /^(yes|leave|discard|ok|okay|continue|confirm|leave page|don't save|dont save)$/i;
                const seen = [];
                const boxes = [...document.querySelectorAll(
                    '[role=dialog], .modal, .k-dialog, .k-window, .ui-dialog, '
                    + '.mat-dialog-container, .cdk-overlay-pane')];
                for (const box of boxes) {
                    if (!box.offsetParent && box.offsetHeight === 0) continue;
                    for (const b of box.querySelectorAll(
                            'button, a[role=button], input[type=button], input[type=submit]')) {
                        const t = (b.textContent || b.value || '')
                                    .replace(/\s+/g, ' ').trim();
                        if (!t) continue;
                        seen.push(t);
                        if (WORDS.test(t)) { b.click(); return 'clicked: ' + t; }
                    }
                }
                return seen.length ? 'no word matched, the modal offers: '
                                     + seen.slice(0, 12).join(' | ')
                                   : '';
            }""")
        except Exception:      # noqa: BLE001
            said = ''
        if not said:
            # NO DIALOG, NO MODAL, AND THE LINK IS FOUND AND CLICKED -- the
            # URL simply does not change (2026-12-14, with the modal answer
            # shipped and silent). That is a CanDeactivate guard returning
            # false on its own: Angular asks the component "may I leave?",
            # the half-filled form says no, and the route is cancelled with
            # nothing drawn and nothing to answer.
            #
            # Nothing in the page will talk us out of it, so stop trying to:
            # reload. A reload is not a route -- the guard does not run -- and
            # the beforeunload box it does raise is the one kind we have
            # always been able to accept, by the handler registered above.
            # The form comes back empty, nothing is dirty, and the nav link
            # works the way it does on any other page.
            log("  nothing in the page was holding it -- reloading to drop "
                "the half-filled form")
            # SAY SO FIRST. Our own guard dismisses the beforeunload, and it
            # answers before any handler added later, so a reload that is meant
            # was told to stay and timed out -- three times over, leaving the
            # run parked on one record and every person after it untried
            # (2026-12-15). The create-form path already says so; this one,
            # reached after a save that did not take, never did.
            _LEAVING_ON_PURPOSE.add(id(page))
            #
            # "commit", NOT "domcontentloaded". The first reload timed out at
            # 30s and left the run exactly where it was (2026-12-14): Apex's
            # create form is a heavy Angular boot, and waiting for the DOM to
            # finish is waiting for the thing we do not care about. What
            # matters is that the navigation HAPPENED -- at commit the old
            # document, and its dirty form with it, is already gone.
            done = False
            for how, ms in (("commit", 45000), ("domcontentloaded", 20000)):
                try:
                    page.reload(wait_until=how, timeout=ms)
                    done = True
                    break
                except Exception as e:   # noqa: BLE001
                    log("  reload (%s) failed: %s" % (how, type(e).__name__))
            if done:
                page.wait_for_timeout(2500)
                # THE PAGE IS CLEAN AND EMPTY-HANDED. The reload drops every
                # entry point the run drives Apex with, so the nav link is all
                # that is left and the nav link is what did not work -- the
                # probe measured exactly this: reload ok in 0.1s, then still
                # on /employees/new. Put the engine back, then ask it to move,
                # which is the hop that works inside this app.
                if reinject(page, log=log):
                    log("  engine back after the reload")
                    try:
                        page.evaluate(
                            "() => window.__ansGoSpa && window.__ansGoSpa('/roster')")
                        page.wait_for_url("**/roster**", timeout=12000)
                    except Exception:    # noqa: BLE001
                        pass
                else:
                    log("  the engine did not come back after the reload")
        if said:
            log("  a page modal was holding it -- %s" % said)
            page.wait_for_timeout(900)
        # ONE MORE GO AT THE LINK, whichever of the two cleared the way.
        if "/roster" not in (page.url or "").lower():
            try:
                page.evaluate(r"""() => {
                    const a = [...document.querySelectorAll('a[href]')].find(
                        x => /[/]roster\b/i.test(x.getAttribute('href') || ''));
                    if (a) a.click();
                }""")
                page.wait_for_url("**/roster**", timeout=12000)
            except Exception:  # noqa: BLE001
                pass
    if "/roster" not in (page.url or "").lower():
        log("  the Roster link did not land: still on %s" % (page.url or "?"))
        return _done(False)
    page.wait_for_timeout(1200)
    return _done(True)


def keep_loaded(page, people=None, week: str = "", log=print) -> bool:
    """Put the engine back if the page has moved out from under it.

    CROSSING FROM THE IDENTITY PAGE INTO THE APP IS A FULL PAGE LOAD. Apex
    lands every session on /Identity/Account/Manage/ChangePassword, which is
    not the Angular app, and the only way across is its nav link -- a real
    link, so everything on `window` goes with it, this script included. The
    first complete rehearsal reached the roster, lost the engine on the way,
    and then could not open anybody's record (2026-11-11).

    Idempotent and cheap: it checks first and only re-evaluates when something
    is actually missing.
    """
    if ready(page):
        return True
    load(page, people, week, log=log)
    return ready(page)


def on_roster(page) -> bool:
    """Can we actually SEE a roster right now?

    THE GUARD THAT WAS MISSING. On 2026-11-14 the roster came up as Apex's
    change-password page with no nav at all, so the Pending lookup found
    nobody and the All-Employees check found nobody -- and triage called that
    "not in Apex at all" for somebody whose employment record it had saved
    twenty minutes earlier. Absence routes to the CREATE form, and a create
    on an existing person is a second payroll record for a real employee.

    A lookup that could not run is not a lookup that found nothing
    ([[feedback_empty_means_proven_zero]]).

    IT IS THE TAB STRIP THAT SAYS SO, NOT THE ROWS. Apex's roster shows no
    rows at all until a filter is applied: `tbody tr` is 0 on a perfectly
    good page, and the 8 `tr` it does have are the headings and the filter
    line (probe_roster, 2026-11-15). Requiring rows made this refuse the LIVE
    roster. The four tabs are rendered DOM and a page that never loaded has
    none of them, so the guard keeps its teeth.

    THE SCRIPT CARRIES NO COMMENTS. With an explanatory /* */ block inside
    it this returned False against a page where the very same expressions,
    run from a probe moments earlier, returned True (2026-11-15). Whatever
    the cause, the fix is to keep injected scripts bare and put the
    reasoning here, where it belongs.
    """
    try:
        return bool(page.evaluate(
            r"""() => {
                 const t = (document.body.innerText || '');
                 if (/change your password/i.test(t) && !/Pending/i.test(t))
                   return false;
                 return /Active/i.test(t) && /Pending/i.test(t)
                     && /All Employees/i.test(t); }"""))
    except Exception as e:  # noqa: BLE001 -- mid-navigation is not proof either
        # NEVER SILENT. A swallowed error here looks exactly like "this is
        # not the roster", and the guard then refuses every real person with
        # no way to tell why (2026-11-15).
        on_roster.last_error = "%s: %s" % (type(e).__name__, str(e)[:160])
        return False


def wait_for_roster(page, *, seconds: int = 25, log=print) -> bool:
    """Wait for the roster to finish arriving, THEN judge it.

    on_roster was right to refuse a page it could not read, and wrong to ask
    only once: the first run after it shipped landed on /roster -- the right
    URL -- and checked before the rows had rendered, so a real employee came
    back "UNKNOWN" and the run stopped (2026-11-15).

    Refusing is still the answer when the page never arrives. This only stops
    it being the answer when the page was merely slow.
    """
    for i in range(max(1, seconds * 2)):
        if on_roster(page):
            if i:
                log("    (the roster finished arriving after %.1fs)" % (i * 0.5))
            return True
        page.wait_for_timeout(500)
    return False


def _named(text) -> str:
    """One spelling of a name, for comparing what a person typed with a row.

    Case and punctuation only. Deliberately NOT board.name_keys: this is
    somebody naming one person on purpose, and a fuzzy match here would let
    an override meant for one human create a record for another.
    """
    import re as _re
    return _re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def triage(page, people, log=print, create_new=()) -> Dict[str, dict]:
    """{name: {"need": COMPLETE|ADD|BY_HAND, "why": str}} for the whole week.

    Megan, 2026-11-11: "Lucy Eco Machine needs to be able to know if they need
    added or if they just need the user profile completed because they're
    already on the pending. So we have to build it to recognize either."

    Both of this week's checks landed on somebody ALREADY on Pending (David
    Flores, Victoria Newsom) -- an ICD's people arrive there by themselves once
    they are in OwnerVille, so completing is the common case and creating is
    the rare one. Guessing from a failed run gets that backwards.

    THE ORDER MATTERS. Pending first, because that is the cheap in-page
    lookup; All Employees only for the ones it did not find, because that one
    clicks a tab and waits. And a person who is in Apex but NOT on Pending is
    neither: creating them duplicates a real payroll record and completing
    them has nowhere to start, so they are named for a person.

    "COULD NOT TELL" IS NEVER "NOT THERE". The engine returns a string when it
    cannot read the All Employees tab, and that string becomes BY_HAND.
    """
    # NOTHING IS DECIDED FROM A PAGE THAT IS NOT THE ROSTER -- see on_roster.
    if not wait_for_roster(page, log=log):
        if getattr(on_roster, "last_error", ""):
            log("  (the roster check itself failed: %s)" % on_roster.last_error)
        log("  NOT ON THE ROSTER (%s) -- nobody is triaged from this page."
            % (getattr(page, "url", None) or "?"))
        return {str((p or {}).get("name") or "").strip():
                {"need": BY_HAND,
                 "why": "could not reach the roster, so whether they are "
                        "already in Apex is UNKNOWN -- never create from this"}
                for p in (people or []) if (p or {}).get("name")}

    # THE PENDING TAB HAS TO BE THE ONE SHOWING. __ansOpen reads the rows the
    # roster is currently displaying, so on a roster that opened to any other
    # tab it finds nobody -- and "not on Pending" then routes 25 people to a
    # person. Apex's own panel says so in as many words: "Open Roster ->
    # Employees and click the Pending tab, then click this button again."
    #
    # Every supervised run so far worked only because the browser profile
    # still had Pending selected from the last one. The batch pass opened a
    # fresh session, landed on the default tab, and reported all 25 as
    # by_hand (2026-11-23).
    if not open_roster_tab(page, "Pending", log=log):
        log("    (could not open the Pending tab -- the lookup below reads "
            "whatever tab is showing)")

    # ONE READ OF THE WHOLE ROSTER, before anybody is looked up. Searching
    # per person -- type a surname, press Apply, wait, read -- is what spent
    # a 41-person week's whole 110 minutes and got it stopped by the clock
    # with the work unfinished (2026-12-17). The account only ever sees its
    # own office, so Pending and Active together are a handful of pages and
    # answer for everybody at once.
    #
    # A MISS HERE CHANGES NOTHING. Anybody not in it falls through to the
    # per-person All Employees search exactly as before, which is what keeps
    # somebody whose only record is terminated from looking like a stranger
    # and getting a second payroll record.
    try:
        snap = roster_snapshot(page, log=log)
    except Exception as e:      # noqa: BLE001 -- a failed read is not a miss
        log("  the roster read failed (%s) -- looking people up one at a "
            "time instead" % type(e).__name__)
        snap = {}
        roster_snapshot.read_failed = True
    # A ROSTER THAT READ BACK EMPTY CANNOT CLEAR ANYBODY TO BE CREATED.
    # The per-person search below reads the same roster, so when the whole
    # of it came back with nobody on it, that search is just as blind -- and
    # "not found" from a blind search is what sends a person who is already
    # on Pending to the create form.
    blind = bool(getattr(roster_snapshot, "read_failed", False))
    if blind:
        log("  the roster read back empty, so NOBODY is created from this "
            "pass -- anyone not matched is named for a person instead.")

    out: Dict[str, dict] = {}
    for p in people or []:
        name = str((p or {}).get("name") or "").strip()
        if not name:
            continue
        # THE ROSTER READ ALREADY ANSWERED for most people.
        row = snap.get(_named(name)) if snap else None
        if row and _named(name) not in {_named(n) for n in (create_new or ())}:
            if row.get("status") == "active":
                log("    %s: ACTIVE already -- not touching the record" % name)
                out[name] = {"need": ALREADY, "why": "already Active in Apex",
                             "id": row.get("id") or ""}
                continue
            if row.get("status") == "pending" and row.get("id"):
                out[name] = {"need": COMPLETE,
                             "why": "on Pending (from the roster read)",
                             "id": row["id"]}
                continue
        # AN ADMIN SAID THIS IS A NEW PERSON, so the name match that would
        # otherwise find somebody is the wrong answer.
        #
        # Apex holds years of records and a name is not a person. On
        # 2026-12-16 a week-2 starter was matched to a record hired
        # 09/22/2025 and the run filled that record with the new person's
        # address, birthday and Social -- a different human being's payroll
        # record. The triage had no way to tell "terminated during their
        # start week", which must still be completed so the days worked get
        # paid, from "a different person entirely".
        #
        # Until it can, a human can say so. Deliberately per-name and never
        # a blanket flag: the whole reason the search exists is that a create
        # on somebody already in Apex is a second payroll record, and this
        # skips that search. It is logged loudly for the same reason.
        if _named(name) in {_named(n) for n in (create_new or ())}:
            log("    %s: an admin said this is a NEW person -- creating "
                "rather than matching an existing record" % name)
            out[name] = {"need": ADD, "why": "an admin said this is a new "
                                             "person, not the record a name "
                                             "search finds"}
            continue
        # THE ENGINE FINDS PEOPLE ON PENDING, because it does. Kyle, Stacy
        # and Alexandria were all found and completed this way. Replacing it
        # with a roster search of my own broke what worked and sent a real
        # employee down the create path four times (2026-11-15) -- the search
        # is the unproven thing here, not the lookup.
        surname = str(p.get("find") or name.split()[-1])
        given = name.split()[0] if name.split() else ""
        try:
            # `find` IS WHAT THE ENGINE SEARCHES ON. __ansOpen is handed this
            # whole dict and looks people up by it; a dict carrying only a
            # name gives it nothing to search, so it finds nobody and every
            # person routes to by_hand. The supervised run always passed it
            # and the batch pass never did -- which is why one found people
            # on Pending and the other reported all 26 as needing a person
            # (2026-11-23). Filled in here rather than at each caller, so
            # the next one cannot forget it.
            asked = dict(p)
            asked.setdefault("find", surname)
            found = page.evaluate(
                "async (p) => { const id = await window.__ansOpen(p);"
                " return id ? String(id) : ''; }", asked)
        except Exception as e:      # noqa: BLE001
            out[name] = {"need": BY_HAND,
                         "why": "could not look on Pending (%s)"
                                % type(e).__name__}
            continue
        if not found:
            # APEX'S ENGINE GAVE UP -- LOOK ON PENDING OURSELVES. A name is
            # not a person, and Apex holds years of them: a week-2 starter
            # sat on Pending while an older, terminated record of the same
            # name sat on the same roster, and __ansOpen answered with
            # nothing rather than pick between them. Reported as "in Apex
            # but not on Pending", which sent somebody who WAS on Pending
            # to by_hand three runs running (2026-12-16).
            #
            # So the Pending tab is read directly, and the one row that is
            # actually Pending wins. Deliberately narrow: ONE pending row,
            # or this gives up again. Two live records under one name is
            # exactly the case nobody should guess at.
            found = _only_pending_row(page, surname, given, log=log) or ""
        if found:
            # KEEP THE ID. Completing somebody means going to
            # /employees/<id>/edit/..., so throwing it away here means looking
            # them up all over again -- or, worse, filling whatever page
            # happens to be showing (2026-11-11: the first complete rehearsal
            # filled nothing, on the roster).
            out[name] = {"need": COMPLETE, "why": "on Pending", "id": found}
            continue
        # NOT ON PENDING -- so before ever offering to CREATE them, search
        # All Employees for real. "Not on Pending" has never meant "not in
        # Apex", and a create on somebody already there is a second payroll
        # record. This search is run from out here with real clicks: the
        # roster lists nobody until Apply Filters is pressed, and the engine
        # cannot press it (probe_filter, 2026-11-15).
        if not open_roster_tab(page, "All Employees", log=log):
            out[name] = {"need": BY_HAND,
                         "why": "could not open All Employees, so whether "
                                "they are in Apex is UNKNOWN"}
            continue
        there = search_roster(page, surname, given, log=log)
        if there == 0 and given:
            # THE SURNAME IN APEX MAY BE WRONG -- ours sometimes put it there.
            # Alexandria was saved as "McCrob" instead of "McCrobie" by a run
            # that typed into a form still rendering, so every search for her
            # surname found nobody and the run offered to CREATE her
            # (2026-11-15). A first-name search finds her anyway, and finding
            # somebody is what stops a duplicate payroll record.
            again = search_roster(page, "", given, log=log)
            if again:
                # IT HAS TO LOOK LIKE THEM. See `_close_surname`: accepting
                # any row a first-name search returned is what blocked
                # Luis Frias's create on a different Luis (2026-11-24).
                saw = roster_surnames(page)
                near = [s for s in saw if _close_surname(surname, s)]
                if near:
                    log("    found by FIRST name, not surname -- Apex has "
                        "%r where we have %r" % (near[0], surname.lower()))
                    there = again
                else:
                    log("    a first-name search for %r found %d row(s), but "
                        "no surname near %r -- a different person, so not "
                        "treated as a match" % (given, again, surname))
        if there is None:
            out[name] = {"need": BY_HAND,
                         "why": "the All Employees search could not be run, "
                                "so whether they are in Apex is UNKNOWN"}
            continue
        if there:
            # THE ROW ITSELF SAYS PENDING. The Pending TAB does not filter --
            # clicking it leaves the same grid showing, Active rows and all
            # (watched on the real roster, 2026-12-17) -- so the lookup that
            # reads that tab finds nothing and this used to report "in Apex
            # but not on Pending" about somebody whose own matched row reads
            # Pending. Eleven of one week's people were sent to by_hand that
            # way, with the evidence printed one line above the verdict.
            #
            # So the verdict is taken from the row. Narrow, like the tab
            # lookup it replaces: exactly ONE Pending row for the name, and
            # the id comes off that row's own Edit link.
            onp = _pending_in_view(page, surname, given, log=log)
            if onp:
                out[name] = {"need": COMPLETE,
                             "why": "on Pending (read off the roster row)",
                             "id": onp}
                continue
            out[name] = {"need": BY_HAND,
                         "why": "in Apex but not on Pending — find them on "
                                "All Employees"}
        elif not on_roster(page):
            # The page drifted while we were looking. "Not found" on a page
            # that is no longer the roster proves nothing at all.
            out[name] = {"need": BY_HAND,
                         "why": "the roster went away mid-check, so whether "
                                "they are in Apex is UNKNOWN"}
        elif blind:
            # NOT FOUND BY A BLIND SEARCH IS NOT "NOT THERE". The whole
            # roster read back empty, so this per-person search read the
            # same empty roster. Creating from it is how somebody already on
            # Pending gets a second payroll record.
            out[name] = {"need": BY_HAND,
                         "why": "the roster read back EMPTY, so whether they "
                                "are already in Apex is UNKNOWN -- never "
                                "create from this"}
        else:
            out[name] = {"need": ADD, "why": "not in Apex at all"}
    # ON PENDING IS NOT THE SAME AS STILL PENDING (2026-11-23). Alena
    # Guerrero was ACTIVE, and the Pending lookup found her anyway and said
    # "on Pending" -- so a finished payroll record was about to have all
    # three of its tabs typed over again. Megan saw it on the screen and
    # stopped it; nothing in here would have.
    #
    # The roster has an Active tab and this has never looked at it. So the
    # ones found on Pending are checked against Active ONCE, as a single
    # pass, rather than a tab click each -- the cost the per-person check
    # was avoiding -- and anybody on both is already done.
    _rule_out_the_active(page, out, log=log)

    tally = {}
    for v in out.values():
        tally[v["need"]] = tally.get(v["need"], 0) + 1
    log("  triage: %s" % (", ".join("%d to %s" % (n, k)
                                    for k, n in sorted(tally.items())) or "nobody"))
    return out


def roster_statuses(page, surname: str) -> list:
    """The Status cell of every roster row naming `surname`, lowercased.

    WHY THE CELL AND NOT THE TAB. `_rule_out_the_active` opened the Active
    tab and then trusted a ROW COUNT. A count cannot tell a freshly filtered
    table from the previous tab's rows still on screen -- and that is exactly
    what happened to Luis Frias on 2026-11-24: he was created, the check
    counted him, and the run reported "on Active already -- the record is
    finished" about somebody whose Status cell said **Pending**. It then
    refused to fill his other two tabs.

    Reading the Status cell is a direct observation of the thing being
    claimed, so a stale table cannot pass for a verdict.

    "Inactive" contains "active", so the cell is compared whole, never
    searched.
    """
    try:
        return page.evaluate(
            r"""(want) => {
                 const norm = s => (s || '').replace(/\s+/g, ' ').trim()
                                            .toLowerCase();
                 const WORDS = ['terminated', 'inactive', 'pending', 'active'];
                 const w = String(want || '').toLowerCase();
                 const out = [];
                 for (const tr of (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')) {
                   const cells = [...tr.querySelectorAll('td')];
                   if (!cells.length) continue;
                   const text = cells.map(c => norm(c.innerText));
                   if (!text.some(c => c.includes(w))) continue;
                   /* THE WHOLE CELL FIRST. A Status column holds one word.
                      Apex also renders it as a badge inside the cell, so the
                      cell's own text is read, then any span inside it -- the
                      first version looked only at the cell and came back
                      empty on the Active tab (Luis Frias, 2026-11-24),
                      which left the guard permanently silent. */
                   let st = text.find(c => WORDS.includes(c));
                   if (!st) {
                     for (const c of cells) {
                       for (const sp of c.querySelectorAll('span, div, td')) {
                         const t = norm(sp.innerText);
                         if (WORDS.includes(t)) { st = t; break; }
                       }
                       if (st) break;
                     }
                   }
                   /* LAST, A WHOLE-WORD MATCH inside a cell that says more
                      than the word. "inactive" is checked before "active"
                      and matched on a boundary, so one never reads as the
                      other. */
                   if (!st) {
                     for (const c of text) {
                       const hit = WORDS.find(
                         x => new RegExp('(^|[^a-z])' + x + '([^a-z]|$)')
                                .test(c));
                       if (hit) { st = hit; break; }
                     }
                   }
                   out.push(st || '');
                 }
                 return out; }""", str(surname or ""))
    except Exception:          # noqa: BLE001
        return []


def roster_rows(page, surname: str) -> list:
    """Every matching roster row as {name, status} -- WHOSE row it is.

    `roster_statuses` answers with bare words and no names, and that is not
    enough to act on. On 2026-12-28 it reported 16 of 25 new starts as
    terminated and there was no way to tell, from the answer, whether those
    were OUR people or namesakes out of Apex's history: it keeps a row when
    ANY cell contains the surname, so a city, an email or an older employee
    matches just as well as the person being asked about. Every name also
    came back with its status listed exactly twice, which is either a
    duplicate render or a second record for the same person -- and the bare
    words cannot tell those apart either (one new start really did turn out
    to have a second, duplicate Pending record).

    So this reports the row's own name text beside the word. Reading it is
    how a caller tells its person from somebody else's row.
    """
    try:
        return page.evaluate(
            r"""(want) => {
                 const norm = s => (s || '').replace(/\s+/g, ' ').trim();
                 const WORDS = ['terminated', 'inactive', 'pending', 'active'];
                 const w = String(want || '').toLowerCase();
                 const out = [];
                 for (const tr of (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')) {
                   const cells = [...tr.querySelectorAll('td')];
                   if (!cells.length) continue;
                   const text = cells.map(c => norm(c.innerText));
                   const low = text.map(c => c.toLowerCase());
                   if (!low.some(c => c.includes(w))) continue;
                   let st = low.find(c => WORDS.includes(c)) || '';
                   if (!st) {
                     for (const c of cells) {
                       for (const sp of c.querySelectorAll('span, div, td')) {
                         const t = norm(sp.innerText).toLowerCase();
                         if (WORDS.includes(t)) { st = t; break; }
                       }
                       if (st) break;
                     }
                   }
                   /* THE NAME CELL: the longest cell that carries the
                      surname and is not the status word itself. The roster
                      puts the name first, but a column order is a guess and
                      a guess is what this function exists to replace. */
                   let name = '';
                   for (let i = 0; i < text.length; i++) {
                     if (!low[i].includes(w)) continue;
                     if (WORDS.includes(low[i])) continue;
                     if (text[i].length > name.length) name = text[i];
                   }
                   out.push({name: name, status: st});
                 }
                 return out; }""", str(surname or ""))
    except Exception:          # noqa: BLE001
        return []


def _rule_out_the_active(page, out: Dict[str, dict], log=print) -> None:
    """Anybody the Pending lookup found who is ALSO on Active is done.

    A CONTRADICTION IS NOT A TIE-BREAK. Active wins because the two verdicts
    are not symmetrical: treating a finished employee as pending types over a
    live payroll record, and treating a pending one as finished leaves a row
    for a person to pick up. The first cannot be noticed afterwards.

    AND IF ACTIVE CANNOT BE READ, NOBODY IS CLEARED BY IT. An unreadable tab
    says nothing about anybody, so every verdict stands as it was and the run
    says the check did not happen -- rather than silently going back to the
    behaviour that typed over Alena.
    """
    pending = [n for n, v in out.items() if v.get("need") == COMPLETE]
    if not pending:
        return
    # BACK TO THE ROSTER FIRST. The Pending lookup OPENS the person it finds,
    # so by the time this runs the page is on an employee record, which has
    # no roster tabs at all -- the first cut reported "no 'Active' tab on
    # this page" for exactly that reason (2026-11-23) and, correctly, cleared
    # nobody.
    if not to_roster(page, log=log):
        log("    (could not get back to the roster, so nobody was ruled out)")
        return
    if not open_roster_tab(page, "Active", log=log):
        log("    (could not open Active, so nobody was ruled out by it)")
        return
    for name in pending:
        parts = name.split()
        surname = parts[-1] if parts else ""
        given = parts[0] if parts else ""
        there = search_roster(page, surname, given, log=log)
        if there is None:
            log("    %s: the Active search could not be run -- left as %s"
                % (name, COMPLETE))
            continue
        if not there:
            continue
        # THE ROW HAS TO SAY SO. A count on this tab was enough to call Luis
        # Frias finished while his Status cell read "Pending" (2026-11-24);
        # the rows on screen were not the ones the count was being read as.
        says = roster_statuses(page, surname)
        if not says or not any(says):
            # NOT SILENT. This is the guard that stops a finished payroll
            # record being typed over (Alena Guerrero, 2026-11-23), so a run
            # that could not check says it could not check -- in the words a
            # person reads, not as a line that looks like a result.
            log("    %s: found %d row(s) on Active and COULD NOT READ their "
                "Status. The finished-record check did not happen for them "
                "-- look at the roster yourself before saving." % (name, there))
            continue
        if "active" not in says:
            log("    %s: on this tab but its Status cell reads %s -- NOT "
                "ruled out" % (name, ", ".join(sorted(set(says))) or "blank"))
            continue
        out[name] = {"need": ALREADY,
                     "why": "on Active already — the Pending row is "
                            "stale, and the record is finished",
                     "id": out[name].get("id", "")}
        log("    %s: ACTIVE already — not touching the record" % name)


def _filter_to(page, value: str, log=print) -> bool:
    """Type into an OPEN filtering combobox until its row exists, then click it.

    Kendo renders a filterable list a page at a time. For a long list the row
    wanted is not in the DOM at all, so clicking it by its words can never
    work -- it has to be typed for first.

    The caller has already opened the widget; this types into whichever input
    the widget put the caret in and waits for the row to appear.
    """
    try:
        box = page.evaluate(
            """() => { const sp = document.querySelector('[data-ans-pick="1"]');
                 if (!sp) return '';
                 const vis = [...sp.querySelectorAll('input')]
                   .filter(i => i.offsetParent && i.type !== 'hidden');
                 const inp = vis[0]
                   || document.querySelector('.k-list-container input.k-textbox');
                 if (!inp) return '';
                 inp.setAttribute('data-ans-filter', '1');
                 return '1'; }""")
        if not box:
            return False
        page.fill("[data-ans-filter='1']", "")
        page.type("[data-ans-filter='1']", value, delay=40)
        page.wait_for_timeout(900)
        # SAME OVERLAP AS set_dropdown. Apex draws the list over its own
        # input, so a row sitting under the box cannot be clicked and this
        # falls through to the one-row branch below -- or, where the words
        # do not match exactly, to nothing at all.
        try:
            page.locator("ul.k-list li:text-is(%r)" % value).first \
                .scroll_into_view_if_needed(timeout=2500)
            page.wait_for_timeout(150)
        except Exception:      # noqa: BLE001
            pass
        try:
            page.click("ul.k-list li:text-is(%r)" % value, timeout=4000)
        except Exception:      # noqa: BLE001
            # Typed in full, the list is usually one row. Take it only when
            # its words really are the value -- never a near miss, because
            # this is a payroll position.
            first = (page.evaluate(
                """() => { const li = document.querySelector('ul.k-list li');
                     return li ? (li.innerText || '').trim() : ''; }""") or "")
            if first.strip().lower() != value.strip().lower():
                log("    (filtered to %r, which is not %r)" % (first[:40], value))
                return False
            page.click("ul.k-list li", timeout=3000)
        # AND COMMIT IT WITH THE KEYBOARD, because typing alone does not.
        # Kendo keeps the typed words in the visible box and leaves the
        # hidden input empty unless a ROW is taken; on blur it then throws
        # the unmatched text away. That is why a tax tab could report every
        # value set and still press Save into silence: at the press both
        # MaritalStatus and MaritalStatus_input read empty, the browser
        # refused the submit without a word, and the digest repainted the
        # boxes (1/1, eleven people). ArrowDown highlights the filtered row
        # and Enter takes it, which is the same commit a person's click
        # makes -- and it is real keyboard input, so it works on a machine
        # where scripted events reach nothing.
        # ENTER ALONE. Kendo already highlights the row the typing filtered
        # to, so ArrowDown moves OFF it onto the next one: asked for
        # 'Single or Married filing separately', it committed 'Married
        # filing jointly' -- value 5 where 4 was wanted, silently, on a tab
        # that then reported itself set (1/1). Enter takes what is already
        # highlighted, which is the row the words chose.
        try:
            page.keyboard.press("Enter")
            page.wait_for_timeout(250)
        except Exception:      # noqa: BLE001 -- the click above may have done it
            pass
        log("    (found %r by typing for it, then took the highlighted row "
            "with Enter)" % value)
        return True
    except Exception as e:     # noqa: BLE001
        log("    (typing for %r raised %s)" % (value, type(e).__name__))
        return False
    finally:
        try:
            page.evaluate("() => document.querySelectorAll('[data-ans-filter]')"
                          ".forEach(e => e.removeAttribute('data-ans-filter'))")
        except Exception:      # noqa: BLE001
            pass


# HOW A DROPDOWN IS FOUND, shared by the read and the click below so the two
# can never disagree about which widget they are talking about.
#
# BY NAME AS WELL AS BY LABEL. The two tax pickers carry NO <label> at all --
# read off the live page on 12/31 -- so __ansFieldFor could never find them
# and every pick reported "no box or no dropdown beside it".
#
# AND THE WIDGET THE INPUT SITS IN, not only the parent's descendants. Kendo
# wraps the input in span.k-combobox, so the widget IS the parent: asking the
# parent for a .k-combobox *inside* it finds nothing. The employment record's
# five dropdowns are built the other way round, which is why only the tax tab
# ever failed this way.
_PICK_JS = r"""
const _field = (L) => {
  let el = null;
  try { el = window.__ansFieldFor ? window.__ansFieldFor(L) : null; }
  catch (e) { el = null; }
  if (el) return el;
  const want = String(L).toLowerCase();
  return [...document.querySelectorAll('input, select')]
    .find(e => (e.name || e.id || '').toLowerCase() === want) || null;
};
const _numeric = (sp) => !!sp && (sp.matches('.k-numerictextbox')
  || !!sp.querySelector('[role=spinbutton]'));
/* WHAT THE WIDGET IS SHOWING. A k-dropdown paints its text into a span, so
   innerText reads it. A COMBOBOX paints it into an <input>, and the
   innerText of a span wrapping an input is always '' -- which is how the
   two tax pickers reported "clicked, but it shows ''" on a pick that had
   in fact landed (12/31). One false miss fails the whole tab, because
   save_tab refuses to save a tab with anything in `missed`. */
const _shown = (sp) => {
  if (!sp) return '';
  const box = sp.querySelector('input.k-input, input.k-textbox, input');
  const v = box ? String(box.value || '') : '';
  if (v.trim()) return v.replace(/\s+/g, ' ').trim();
  return (sp.innerText || '').replace(/\s+/g, ' ').trim();
};
const _widget = (el) => {
  /* NOT the numeric box -- see the note in _mark_by_name. Clicking a
     numeric widget's arrow spins its value. */
  let sp = el.parentElement
    && el.parentElement.querySelector('.k-combobox, .k-dropdown');
  if (!sp) sp = el.closest('.k-combobox, .k-dropdown');
  if (!sp) {
    const g = el.closest('.form-group');
    if (g) sp = g.querySelector('.k-combobox, .k-dropdown');
  }
  if (!sp) {
    const loose = (el.parentElement
                   && el.parentElement.querySelector('.k-widget'))
                  || el.closest('.k-widget');
    sp = _numeric(loose) ? null : loose;
  }
  return _numeric(sp) ? null : sp;
};
"""


def set_dropdown(page, label: str, value: str, log=print) -> bool:
    """Set one of Apex's dropdowns with a REAL browser click.

    THE ENGINE CANNOT DO THIS ANY MORE, and that is the whole reason this
    exists. Since the Beta rewrite its in-page clicks do nothing at all to
    these widgets: a probe on 2026-11-12 drove Position, Basis of Pay and Pay
    Frequency both ways on the same live record -- the engine's synthetic
    click left the box showing nothing, and a driver click showed the right
    value every time. Browsers mark JavaScript-made events untrusted, and
    whatever Apex now binds these to ignores them.

    So a bookmarklet can never fill these fields again. Only something driving
    the browser from outside can, which is this.

    The hidden ...ID stays empty for a moment afterwards -- Apex writes it on
    blur or submit -- so this checks what the widget DISPLAYS, not the id.
    """
    # PUT THE LAST LIST AWAY FIRST -- see settle_popups. The five dropdowns
    # on the employment tab are set one after another, so each one opens on
    # top of the one before it.
    settle_popups(page)
    # ALREADY RIGHT IS ALREADY SET. Measured on a real Pending record,
    # 2026-12-31: Pay Frequency displayed "Weekly", its ng-model held the
    # matching id, and the employment form read valid -- the value was on the
    # record, saved. The run still reported "could not: Pay Frequency", and
    # because save_tab refuses a tab with anything in `missed`, it declared
    # the whole employment tab NOT SAVED and stopped before the tax tab was
    # ever opened. So the one page that really was incomplete never got
    # filled, and the person stayed on Pending.
    #
    # Re-picking a value a combobox already holds is what fails: the row is
    # the selected one, and the click closes the list without a change event.
    # Reading first costs one evaluate and skips the click entirely.
    try:
        already = page.evaluate(
            _PICK_JS + """(L) => { const el = _field(L);
                 if (!el) return '';
                 return _shown(_widget(el)); }""", label)
    except Exception:          # noqa: BLE001 -- a read, never fatal
        already = ""
    if already and str(value).strip().lower() in already.lower():
        log("    %s: already shows %r -- left as it is" % (label, already[:40]))
        return True
    box = page.evaluate(
        _PICK_JS + """(L) => { const el = _field(L);
             if (!el) return '';
             const sp = _widget(el);
             if (!sp) return '';
             sp.setAttribute('data-ans-pick', '1');
             return el.id || el.name || 'x'; }""", label)
    if not box:
        # Never silent. A failure that prints nothing is indistinguishable
        # from not having run at all, which cost a whole live run to notice.
        log("    %s: no box or no dropdown beside it" % label)
        return False
    try:
        page.click("[data-ans-pick='1']", timeout=5000, force=True)
        page.wait_for_timeout(700)
        # SCROLL THE ROW CLEAR OF THE BOX BEFORE CLICKING IT. Apex draws
        # this list OVERLAPPING its own input: the first option sits under
        # the combobox, measured on the live page on 1/1. A covered element
        # is not clickable, so the click below times out and the run falls
        # through to typing -- which fills the box, sets the hidden input,
        # and never commits the selection. That is the whole reason a tax
        # tab reported every value set and valid and then saved nothing:
        # "(found 'Single or Married filing separately' by typing for it)"
        # is a FAILURE message wearing a success's clothes, and Marital
        # Status's first option is exactly the one Apex covers.
        #
        # Scrolled into view and clicked properly, the same page answered
        # at once with PUT /employees/bankinfo/<id> and the person went
        # Active.
        try:
            row = page.locator("ul.k-list li:text-is(%r)" % value).first
            row.scroll_into_view_if_needed(timeout=2500)
            page.wait_for_timeout(150)
        except Exception:      # noqa: BLE001
            pass               # a list with no such row is handled below
        # the row, by its exact words
        try:
            page.click("ul.k-list li:text-is(%r)" % value, timeout=4000)
        except Exception:      # noqa: BLE001
            try:
                page.click("li:text-is(%r)" % value, timeout=3000)
            except Exception:  # noqa: BLE001
                # TYPE TO NARROW IT. Position is a FILTERING combobox: its
                # list arrives a page at a time, so 'Sales Rep' is simply not
                # in the DOM to be clicked and both selectors above time out
                # -- every person on the 2026-12-15 run died on this one
                # field, which left the employment tab unsaved and therefore
                # all three tabs unsaved, and the record on Pending.
                #
                # The other four dropdowns are short enough that their rows
                # are all present, which is why only this one ever failed.
                if not _filter_to(page, value, log=log):
                    raise
        page.wait_for_timeout(700)
    except Exception as e:     # noqa: BLE001
        log("    %s: could not pick %r (%s)" % (label, value, type(e).__name__))
        page.evaluate("() => document.querySelectorAll('[data-ans-pick]')"
                      ".forEach(e => e.removeAttribute('data-ans-pick'))")
        settle_popups(page)
        # THE LIST IS NOT THE ONLY WAY IN. A dropdown whose list never opens
        # can still be set through its own Kendo widget, which is the route
        # the page itself uses. Tried only after the clicking has failed, so
        # nothing changes for the four dropdowns that open normally.
        return _set_through_widget(page, label, value, log=log)
    # NOT settle_popups: its Escape reverts a combobox and undoes the pick.
    close_list(page)
    shown = page.evaluate(
        _PICK_JS + """(L) => { const el = _field(L);
             return el ? _shown(_widget(el)) : ''; }""",
        label)
    page.evaluate("() => document.querySelectorAll('[data-ans-pick]')"
                  ".forEach(e => e.removeAttribute('data-ans-pick'))")
    ok = bool(shown) and value.lower() in shown.lower()
    if not ok:
        # LOOK TWICE BEFORE CALLING IT A MISS. The widget repaints after the
        # list closes, so a read taken too early sees the old text or none at
        # all -- and a single wrong miss here fails the whole tab, because
        # save_tab refuses to save a tab with anything in `missed`.
        page.wait_for_timeout(600)
        try:
            shown = page.evaluate(
                _PICK_JS + """(L) => { const el = _field(L);
                     return el ? _shown(_widget(el)) : ''; }""", label)
        except Exception:      # noqa: BLE001 -- a read, never fatal
            pass
        ok = bool(shown) and value.lower() in shown.lower()
    if ok:
        # THE WORDS IN THE BOX ARE NOT THE PICK. Typing fills the box and
        # leaves Angular's field empty, so this read passed while the model
        # held nothing -- eleven people on 1/1 reported every value "set"
        # and valid, then the press sent nothing and the read-back showed
        # 5 of 5 fields empty. The display agreeing is exactly what a
        # failed pick looks like, so the field behind it has to be read.
        #
        # Twice, with a wait: Apex writes the id on blur or submit, so one
        # read taken too early sees an empty field on a pick that did land.
        held = ""
        for _ in range(2):
            try:
                held = page.evaluate(
                    """(L) => { const base = String(L).replace(/_input$/, '');
                         const el = [...document.querySelectorAll(
                                      'input, select')]
                           .find(x => (x.getAttribute('name') || x.id || '')
                                      === base);
                         if (!el) return '(no field)';
                         /* ANGULAR'S MODEL, NOT THE INPUT'S value. The
                            engine writes .value from an isolated world,
                            where window.angular is undefined -- so the box
                            looks full while Angular's model never heard a
                            thing, vm.onSubmit() posts nothing, and the
                            digest repaints the boxes empty. Reading .value
                            here is reading the engine's own handiwork, so
                            this check passed on every person it was meant
                            to catch. */
                         const jq = window.jQuery || window.$;
                         const c = jq ? (jq(el).data() || {})
                                          .$ngModelController : null;
                         if (c) {
                           const v = c.$modelValue;
                           return (v === undefined || v === null || v === '')
                                  ? '' : String(v).trim();
                         }
                         return String(el.value || '').trim(); }""",
                    label)
            except Exception:      # noqa: BLE001 -- a read, never fatal
                held = "(unreadable)"
            if held:
                break
            page.wait_for_timeout(700)
        if held == "":
            log("    %s: the box shows %r but the field behind it is still "
                "empty -- typing never commits a pick, so going in through "
                "the widget" % (label, shown))
            return _set_through_widget(page, label, value, log=log)
    if not ok:
        log("    %s: clicked, but it shows %r" % (label, shown))
    return ok


def _set_through_widget(page, label, value, log=print) -> bool:
    """Set a dropdown through its Kendo widget when the list will not open.

    WHY THIS EXISTS. Pay Frequency failed with a TimeoutError on every run:
    its list never appears, so neither `li:text-is(...)` nor the type-to-
    narrow fallback can click a row. The other four dropdowns on the tab open
    normally. One miss is fatal -- save_tab refuses a tab with anything in
    `missed` -- so the employment tab was declared NOT SAVED and the run
    stopped before the tax tab, which was the page actually incomplete.

    WHAT THE PAGE ACTUALLY HOLDS, measured on a real record 2026-12-31:
    the widget is NOT on the named field. `PayFrequencyID_93` is a hidden
    input carrying only an `$ngModelController`; the widget is a
    kendoDropDownList on a `<select>` with no name or id at all, next to it
    under the same `.form-group`. So this looks for the widget beside the
    field rather than on it.

    `widget.value(id)` then `trigger('change')` is Kendo's own API, and the
    change is what the ng-model binding listens for -- the same route that
    fixed the tax page's comboboxes. It matches the option by its TEXT and
    writes the id behind it, so the record gets the id Apex stores, never the
    label.
    """
    try:
        got = page.evaluate(
            _PICK_JS + r"""(a) => {
                 /* KENDO IS THE WAY IN, NOT jQuery's GLOBAL. "no widget
                    route (no-jquery)" stopped this on 12/31 -- on a page
                    where the list had just opened and State to be Taxed In
                    had been picked from it. Kendo cannot run without
                    jQuery, so jQuery was plainly there: Apex takes the
                    globals away (jQuery.noConflict(true)) and Kendo keeps
                    its own reference. kendo.jQuery is that reference, and
                    kendo.widgetInstance reads a widget without any of it. */
                 const K = window.kendo;
                 const jq = window.jQuery || window.$ || (K && K.jQuery);
                 if (!jq && !(K && K.widgetInstance)) return 'no-kendo';
                 const el = _field(a.label);
                 if (!el) return 'no-field';
                 const box = el.closest('.form-group') || el.parentElement;
                 if (!box) return 'no-box';
                 const KINDS = ['kendoDropDownList', 'kendoComboBox',
                                'kendoAutoComplete'];
                 const widgetOn = (cand) => {
                   if (jq) {
                     const d = jq(cand).data() || {};
                     const k = KINDS.find(x => d[x]);
                     if (k) return d[k];
                   }
                   if (K && K.widgetInstance) {
                     try {
                       const w2 = K.widgetInstance(cand, K.ui);
                       /* a spinner is never a dropdown: setting one writes
                          a number onto a rate of pay */
                       if (w2 && typeof w2.value === 'function'
                           && !/NumericTextBox/i.test(
                                (w2.options && w2.options.name) || ''))
                         return w2;
                     } catch (e) { /* try the next candidate */ }
                   }
                   return null;
                 };
                 let w = null, host = null;
                 for (const cand of [...box.querySelectorAll('select, input')]) {
                   const found = widgetOn(cand);
                   /* never a numeric box: setting one writes a number */
                   if (found) { w = found; host = cand; break; }
                 }
                 if (!w) return 'no-widget';
                 /* THE ID COMES FROM THE OPTION, NOT A GUESSED KEY. Measured
                    2026-12-31: the widget sits on a <select> whose options are
                    Weekly=1, BiWeekly=2, Monthly=3, while its data items are
                    objects keyed PayFrequencyID + Name -- so looking for
                    Value/Id/ID finds nothing. Reading the option the text
                    matches gives the id Apex actually stores, whatever the
                    field is called. */
                 if (host && host.tagName === 'SELECT') {
                   const want0 = String(a.value).trim().toLowerCase();
                   const opt = [...host.options].find(
                     o => (o.text || '').trim().toLowerCase() === want0);
                   if (opt && String(opt.value).trim() !== '') {
                     try {
                       w.value(opt.value);
                       w.trigger('change');
                     } catch (e) { return 'set-threw:' + e.name; }
                     /* THE DISPLAY IS NOT THE PROOF. filler.py gave up
                        filling these very dropdowns because Apex's Beta
                        rewrite ignores in-page clicks, and the failure it
                        names is a widget showing the right words while the
                        bound id was never filled -- "display was right, the
                        save was wrong". So this reads the ID ANGULAR HOLDS,
                        which is what the form submits.

                        Not the hidden input's .value either: measured
                        2026-12-31, PayFrequencyID_93 reads '' in the DOM
                        while its $modelValue is 1. Only the ng-model
                        controller tells the truth here. */
                     let bound = '';
                     try {
                       const c = jq(el).data('$ngModelController');
                       const mv = c ? c.$modelValue : undefined;
                       bound = (mv === undefined || mv === null)
                               ? '' : String(mv);
                     } catch (e) { bound = ''; }
                     if (bound.trim() === '') return 'id-never-took';
                     if (bound.trim() !== String(opt.value).trim())
                       return 'id-is:' + bound;
                     return 'ok-id:' + bound;
                   }
                 }
                 let items = [];
                 try { items = (w.dataSource && w.dataSource.data()) || []; }
                 catch (e) { items = []; }
                 const want = String(a.value).trim().toLowerCase();
                 const textOf = (o) => String(
                   (o && (o.Text || o.text || o.Name || o.name)) || o || '');
                 let hit = items.find(o => textOf(o).trim().toLowerCase() === want);
                 if (!hit) hit = items.find(
                   o => textOf(o).trim().toLowerCase().indexOf(want) === 0);
                 if (!hit) return 'no-option:' + items.length;
                 /* a data item's id key is named after the field, e.g.
                    PayFrequencyID -- so take the first key ending in ID
                    that holds a primitive, before the generic names. */
                 const idOf = (o) => {
                   if (!o || typeof o !== 'object') return undefined;
                   if (o.Value !== undefined) return o.Value;
                   if (o.Id !== undefined) return o.Id;
                   if (o.ID !== undefined) return o.ID;
                   for (const k of Object.keys(o)) {
                     if (!/id$/i.test(k)) continue;
                     const v = o[k];
                     if (v === null || typeof v === 'object') continue;
                     return v;
                   }
                   return undefined;
                 };
                 const id = idOf(hit);
                 try {
                   if (id !== undefined && id !== null) w.value(id);
                   else w.text(textOf(hit));
                   w.trigger('change');
                 } catch (e) { return 'set-threw:' + e.name; }
                 /* read back what the widget now reports */
                 let now = '';
                 try { now = String(w.text ? w.text() : w.value()); }
                 catch (e) { now = ''; }
                 return 'ok:' + now; }""",
            {"label": label, "value": str(value)})
    except Exception as e:     # noqa: BLE001
        log("    %s: the widget route raised (%s)" % (label, type(e).__name__))
        return False
    if isinstance(got, str) and got.startswith("ok-id:"):
        log("    %s: set through its widget, bound id %s"
            % (label, got[6:][:12]))
        return True
    if got == "id-never-took":
        # The widget may well be SHOWING the right words. That is the exact
        # failure filler.py stopped trying to survive, so it is a miss.
        log("    %s: the widget took the words but no id was bound -- "
            "NOT counting that as set" % label)
        return False
    if isinstance(got, str) and got.startswith("id-is:"):
        log("    %s: the widget bound a different id (%s) -- NOT set"
            % (label, got[6:][:12]))
        return False
    if isinstance(got, str) and got.startswith("ok:"):
        shown = got[3:]
        if str(value).strip().lower() in shown.lower():
            log("    %s: set through its widget -> %r" % (label, shown[:40]))
            return True
        log("    %s: widget took it but shows %r" % (label, shown[:40]))
        return False
    log("    %s: no widget route (%s)" % (label, got))
    return False


def set_dropdowns(page, pairs, log=print) -> dict:
    """{label: value} -> {"set": [...], "missed": [...]}."""
    done, missed = [], []
    for label, value in (pairs or {}).items():
        if not str(value or "").strip():
            continue
        (done if set_dropdown(page, label, value, log=log) else missed).append(label)
    log("    set by click: %s%s"
        % (", ".join(done) or "nothing",
           ("  |  could not: " + ", ".join(missed)) if missed else ""))
    return {"set": done, "missed": missed}


def type_into(page, label: str, value: str, log=print) -> bool:
    """Type into a box with real keystrokes.

    Rate of Pay is a Kendo numeric widget and ignores a JavaScript-set value
    exactly as the dropdowns ignore a JavaScript click: the engine reported it
    filled and Apex said "Rate of Pay is required" on save (2026-11-12).
    Typed through the driver, the keystrokes are trusted and it takes.
    """
    # THE BOX A PERSON TYPES IN, not the one the form submits. A Kendo
    # numeric widget is a visible input over a hidden one, and fieldFor hands
    # back the hidden one -- which the driver rightly refuses to type into,
    # because it is invisible (TimeoutError, 2026-11-12).
    found = page.evaluate(
        """(L) => { const el = window.__ansFieldFor(L);
             if (!el) return '';
             let box = el;
             if (el.type === 'hidden' || !el.offsetParent) {
               const w = el.parentElement;
               const vis = w ? [...w.querySelectorAll('input')]
                 .filter(i => i.offsetParent && i.type !== 'hidden') : [];
               if (vis.length) box = vis[0];
             }
             if (!box.offsetParent) return '';
             box.setAttribute('data-ans-type', '1');
             return box.id || box.name || 'x'; }""", label)
    if not found:
        log("    %s: no box" % label)
        return False
    got = ""
    # TYPE IT, CHECK IT, TYPE IT AGAIN. A Kendo numeric box reformats as you
    # go: `fill("")` does not empty it, an empty one shows 0.00 of its own
    # accord, and keystrokes can land on top of that -- which is how a rate
    # came out $10.10 one day (2026-11-12) and $0.00 the next (2026-11-15).
    # One attempt was never enough; what makes it right is checking.
    mark_js = """(L) => { const el = window.__ansFieldFor(L);
             if (!el) return '';
             let box = el;
             if (el.type === 'hidden' || !el.offsetParent) {
               const w = el.parentElement;
               const vis = w ? [...w.querySelectorAll('input')]
                 .filter(i => i.offsetParent && i.type !== 'hidden') : [];
               if (vis.length) box = vis[0];
             }
             if (!box.offsetParent) return '';
             document.querySelectorAll('[data-ans-type]')
               .forEach(e => e.removeAttribute('data-ans-type'));
             box.setAttribute('data-ans-type', '1');
             return box.id || box.name || 'x'; }"""
    for attempt in range(3):
        try:
            # RE-MARK EVERY TIME. A Kendo numeric widget re-renders when it
            # reformats, so the element marked on the first pass is detached
            # by the second and the retry could not find it at all
            # (TimeoutError, 2026-11-15).
            if attempt and not page.evaluate(mark_js, label):
                log("    %s: the box went away between tries" % label)
                break
            page.click("[data-ans-type='1']", timeout=5000, force=True)
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.press("Delete")
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.press("Backspace")
            page.type("[data-ans-type='1']", str(value), delay=60)
            # BLUR FOR REAL. A JavaScript-made blur is untrusted, and
            # this rewrite ignores events JavaScript makes -- the same
            # finding as the dropdowns and as Rate of Pay. So the box
            # showed the digits while Angular's own model stayed empty,
            # Angular held its submit, and the tab reported "pressed
            # Save and nothing was posted" (2026-12-15). Tab is what a
            # person presses, and it is trusted.
            page.keyboard.press("Tab")
            page.wait_for_timeout(600)
            got = page.evaluate(
                "() => { const e = document.querySelector('[data-ans-type]');"
                " return e ? (e.value || '') : ''; }")
        except Exception as e:     # noqa: BLE001
            log("    %s: could not type (%s)" % (label, type(e).__name__))
            got = ""
        if same_value(value, got):
            break
        if attempt < 2:
            log("    %s: read back %r, typing it again" % (label, got))
            page.wait_for_timeout(400)
    page.evaluate("() => document.querySelectorAll('[data-ans-type]')"
                  ".forEach(e => e.removeAttribute('data-ans-type'))")
    ok = same_value(value, got)
    log("    %s: typed %r -> %r%s"
        % (label, value, got,
           "" if ok else ("  STILL EMPTY" if not str(got).strip()
                          else "  WRONG -- DO NOT SAVE")))
    return ok


def same_value(want, got) -> bool:
    """Is what the box shows the value we asked for?

    Anything non-empty used to count, which let Rate of Pay report success
    showing $10.10 when the rate is $10.00. A box holding the WRONG number is
    the one outcome nobody would see was wrong, so it has to be checked.

    Money and dates come back decorated -- "$10.00", "12/11/1976" -- so the
    comparison is on the characters that carry meaning, and numerically when
    both sides are numbers.
    """
    w, g = str(want or "").strip(), str(got or "").strip()
    if not g:
        return False
    try:
        return abs(float(re.sub(r"[^0-9.\-]", "", w))
                   - float(re.sub(r"[^0-9.\-]", "", g))) < 0.005
    except (TypeError, ValueError):
        pass
    fold = lambda t: re.sub(r"[^0-9a-z]", "", t.lower())   # noqa: E731
    return fold(w) == fold(g) if fold(w) else False


def wait_for_field(page, label: str, *, seconds: int = 25, people=None,
                   log=print) -> bool:
    """Wait until the engine can actually FIND a named box on this page.

    Waiting for "Loading ... data" to disappear is not enough: the employment
    tab clears that message before its fields exist, so a run that had just
    filled everything correctly found nothing at all on the next attempt
    (2026-11-12). The only honest ready signal is the box itself.

    Re-loads the engine as it goes, because the thing that most often makes
    fieldFor return nothing is the script having gone with a page load.
    """
    for i in range(max(1, seconds * 2)):
        if not ready(page):
            load(page, people, "", log=lambda *a: None)
        try:
            if page.evaluate("(L) => !!window.__ansFieldFor(L)", label):
                if i:
                    log("    (%s appeared after %.1fs)" % (label, i * 0.5))
                return True
        except Exception:      # noqa: BLE001 — mid-navigation; try again
            pass
        page.wait_for_timeout(500)
    log("    %s never appeared on %s" % (label, page.url or "?"))
    return False


# --------------------------------------------------------------- by NAME
# The tax tab cannot be driven by label: Apex puts "Fed. Tax Exempt" on the
# Marital Status box and gives the two Social boxes no label at all. Their
# `name` attributes are clean, so these take a name instead (2026-11-12).

_MARK = "data-ans-box"


def _mark_by_name(page, name: str) -> str:
    """Tag the element with this name, and hand back the one a person uses.

    A Kendo widget is a visible box over a hidden one; the hidden one is what
    submits and the visible one is what you type into or click.
    """
    return page.evaluate(
        """([n, mark]) => {
             /* BOTH MARKS. Clearing only [mark] left every previous
                [mark-widget] in place, so the second pick on a tab matched
                two elements and the click failed -- which is why Country
                died right after State on the profile tab, and why Gender
                being skipped made no difference (2026-11-12). */
             document.querySelectorAll('[' + mark + '], [' + mark + '-widget]')
               .forEach(e => { e.removeAttribute(mark);
                               e.removeAttribute(mark + '-widget'); });
             const el = document.querySelector('[name="' + n + '"]')
                      || document.getElementById(n);
             if (!el) return '';
             let box = el;
             if (el.type === 'hidden' || !el.offsetParent) {
               const w = el.parentElement;
               const vis = w ? [...w.querySelectorAll('input')]
                 .filter(i => i.offsetParent && i.type !== 'hidden') : [];
               if (vis.length) box = vis[0];
             }
             box.setAttribute(mark, '1');
             /* UPWARDS, not just the parent's children. Gender is a Kendo
                COMBOBOX: its input sits inside a .k-dropdown-wrap, so the
                widget span is a GRANDparent and a parentElement lookup found
                nothing at all -- the click then had no target and timed out.
                closest() finds it whichever shape the widget is. */
             /* A NUMERIC BOX IS NOT A DROPDOWN. Kendo gives its
                numeric textbox `k-widget` too, so a lookup for "the widget
                near this label" could land on Rate of Pay -- and then the
                arrow click that opens a list is the SPIN-UP arrow instead.
                That is where $10.10 came from for a $10.00 rate: one step of
                0.1, twice onto a real payroll record (2026-11-13). The box
                announces itself as role="spinbutton"; nothing here may treat
                one as a list. */
             const PICKY = '.k-combobox, .k-dropdown';
             const isNum = e => !!(e && (e.matches('.k-numerictextbox')
                                 || e.querySelector('[role=spinbutton]')));
             let sp = el.closest(PICKY) || box.closest(PICKY)
                   || (el.parentElement
                       ? el.parentElement.querySelector(PICKY) : null);
             if (!sp) {
               const loose = el.closest('.k-widget')
                 || (el.parentElement
                     ? el.parentElement.querySelector('.k-widget') : null);
               sp = isNum(loose) ? null : loose;
             }
             if (isNum(sp)) sp = null;
             if (sp) sp.setAttribute(mark + '-widget', '1');
             return box.offsetParent ? 'visible' : 'hidden';
           }""", [name, _MARK])


def settle_popups(page, *, seconds: float = 4.0) -> bool:
    """Close any dropdown list still on screen, and wait for it to go.

    MEASURED, not guessed (2026-11-12). Country timed out picking 'United
    States' while a probe that opened the same dropdown on its own read the
    list fine -- `['Canada', 'United States']`, the exact text it was looking
    for. The difference was what came just before: in the real run State is
    picked immediately beforehand, and ITS popup was still on screen. The
    driver waits for the next widget to be able to receive a click, the stale
    overlay is over it, and the wait runs out.

    So every pick ends by putting the list away. Escape, then wait for the
    container to actually be gone -- a popup mid-animation still swallows a
    click.
    """
    try:
        page.keyboard.press("Escape")
    except Exception:      # noqa: BLE001
        pass
    for _ in range(max(1, int(seconds * 10))):
        try:
            open_now = page.evaluate(
                """() => [...document.querySelectorAll(
                     '.k-animation-container, .k-list-container')]
                     .filter(e => e.offsetParent).length""")
        except Exception:  # noqa: BLE001 -- mid-navigation
            return True
        if not open_now:
            return True
        page.wait_for_timeout(100)
    return False


def _type_then_pick(page, name: str, value: str, rows, log=print) -> bool:
    """Filter a long list by typing, then click the row it leaves.

    Only reached when the row was not in the list as opened. Typing is what
    filler.py means by "a combobox takes typing", but it is NOT the first
    move: typing filters, and a filtered list may no longer hold the row.
    """
    try:
        if not page.evaluate(
                "(m) => { const b = document.querySelector('[' + m + ']');"
                " return !!(b && b.tagName === 'INPUT' && b.type !== 'hidden'"
                " && !b.readOnly); }", _MARK):
            log("    %s: and it cannot be typed into either" % name)
            return False
        page.fill("[%s]" % _MARK, "")
        page.type("[%s]" % _MARK, value, delay=40)
        page.wait_for_timeout(800)
        page.click(rows or ("ul.k-list:visible li:text-is(%r)" % value),
                   timeout=4000)
        page.wait_for_timeout(600)
        return True
    except Exception as e:     # noqa: BLE001
        log("    %s: typing did not find it either (%s)"
            % (name, type(e).__name__))
        return False


def close_list(page, *, seconds: float = 3.0) -> bool:
    """Put a dropdown's list away WITHOUT undoing the pick.

    Escape reverts a Kendo COMBOBOX. That is the whole Gender bug: the row
    was clicked, the box read `Male`, and then settle_popups pressed Escape
    and put it back to empty -- so the check read '' and called it a miss
    (measured with probe_gender, 2026-11-13; all three ways of picking set
    the box, and all three were undone).

    A blur closes the list and KEEPS the choice -- and it is also what makes
    Apex write the hidden ...ID, which it does on blur or submit.
    """
    # A REAL TAB, NOT A DISPATCHED ONE. Everything below used to be a
    # JS-made `change` plus `b.blur()`, and the Beta rewrite IGNORES events
    # JavaScript makes -- the same rule that made the dropdowns need real
    # clicks and Rate of Pay need real keystrokes. So the row was clicked,
    # the box showed the word, and Angular's model stayed empty: Apex then
    # refused the tab's submit with nothing marked invalid and no request
    # sent, which read here as "pressed Save and nothing was posted".
    #
    # Watched by hand on Apex's own create form (2026-12-16): a real Tab
    # commits the pick and fills the hidden ...ID; the dispatched pair does
    # not. Escape still must not be used -- it reverts a combobox.
    try:
        page.focus("[%s]" % _MARK)
        page.keyboard.press("Tab")
        page.wait_for_timeout(250)
    except Exception:      # noqa: BLE001 -- not focusable, or mid-navigation
        pass
    try:
        page.evaluate(
            """(m) => { const b = document.querySelector('[' + m + ']');
                 if (b) { b.dispatchEvent(new Event('change', {bubbles: true}));
                          b.blur && b.blur(); }
                 document.body && document.body.click &&
                   document.body.focus && document.body.focus(); }""", _MARK)
    except Exception:      # noqa: BLE001 -- mid-navigation
        return True
    for _ in range(max(1, int(seconds * 10))):
        try:
            if not page.evaluate(
                    """() => [...document.querySelectorAll(
                         '.k-animation-container, .k-list-container')]
                         .filter(e => e.offsetParent).length"""):
                return True
        except Exception:  # noqa: BLE001
            return True
        page.wait_for_timeout(100)
    return False


def _model_half_is_empty(page, base: str) -> bool:
    """Is the hidden half of a Kendo pair still empty?

    `base` is the pair's name without the `_input` suffix. True only when the
    hidden input exists AND holds nothing: a widget with no hidden half at all
    cannot be judged this way, so it is left alone.
    """
    try:
        return bool(page.evaluate(
            """(s) => {
                 const hid = [...document.querySelectorAll('input')]
                   .find(e => (e.name || e.id || '').toLowerCase()
                                === s.toLowerCase());
                 if (!hid) return false;          // no pair: nothing to judge
                 return String(hid.value || '').trim() === ''; }""", base))
    except Exception:      # noqa: BLE001 -- mid-navigation; let the save speak
        return False


def set_dropdown_by_name(page, name: str, value: str, log=print) -> bool:
    """Pick `value` in the dropdown whose input is called `name`."""
    # PUT THE LAST LIST AWAY FIRST. A popup still on screen covers this
    # widget and the click times out -- that is what broke Country.
    settle_popups(page)
    if not _mark_by_name(page, name):
        log("    %s: no box" % name)
        return False
    # NEVER A BARE TIMEOUT. "could not pick (TimeoutError)" is what a missing
    # widget looked like for two runs, and it reads like a slow page rather
    # than a thing that was never found.
    if not page.evaluate("(m) => !!document.querySelector('[' + m + '-widget]')",
                         _MARK):
        log("    %s: found the box but no dropdown around it" % name)
        return False
    # A COMBOBOX DOES NOT OPEN FROM ITS WRAPPER. Every failure on these two
    # tabs was a name ending in `_input` -- Gender_input, MaritalStatus_input,
    # StateToBeTaxedIn_input -- while the plain ids (StateProvinceID,
    # CountryID) went in first time (2026-11-13). Those are Kendo COMBOBOXES:
    # the wrapper click that opens a DropDownList does nothing to them, and
    # filler.py has said so all along ("a combobox takes typing; a dropdown
    # list does not"). So this tries the arrow, then the wrapper, then the
    # input itself -- and SAYS which one worked, so the next person does not
    # have to guess the way I did twice.
    # TWICE, IF NEED BE. The FIRST dropdown touched after a tab loads is the
    # one that flakes: Marital Status opened fine on one run and "nothing
    # opened its list" on the next, with State To Be Taxed In -- the very
    # next control -- working both times (2026-11-15). The page is still
    # settling, so a second attempt costs a second and saves a whole run.
    opened = ""
    for attempt in (1, 2):
        for how, sel in (("arrow", "[%s-widget] .k-select" % _MARK),
                         ("arrow icon", "[%s-widget] .k-icon" % _MARK),
                         ("wrapper", "[%s-widget]" % _MARK),
                         ("the box itself", "[%s]" % _MARK)):
            try:
                page.click(sel, timeout=2500)
            except Exception:      # noqa: BLE001 -- try the next way in
                continue
            page.wait_for_timeout(700)
            if page.evaluate("""() => [...document.querySelectorAll(
                     'ul.k-list, .k-animation-container, .k-list-container')]
                     .some(e => e.offsetParent)"""):
                opened = how
                break
            settle_popups(page, seconds=1.0)
        if opened:
            break
        if attempt == 1:
            page.wait_for_timeout(1200)
            _mark_by_name(page, name)
    if not opened:
        log("    %s: nothing opened its list" % name)
        return False

    # THE ROW IN *THIS* WIDGET'S LIST. Megan watched it type "male" into
    # Gender and the value still did not stick: "it looks like you have to
    # actually click the word in the dropdown" (2026-11-13). The click was
    # not raising, so it was landing somewhere -- and every one of these
    # pages carries several `ul.k-list`, one per dropdown plus the nav. A
    # row clicked in somebody else's list throws no error and does nothing,
    # which is exactly what was seen. Kendo names the list its widget owns
    # through aria-owns / aria-controls, so that is what gets clicked.
    owned = page.evaluate(
        """(m) => {
             const w = document.querySelector('[' + m + '-widget]');
             const b = document.querySelector('[' + m + ']');
             for (const e of [w, b]) {
               const id = e && (e.getAttribute('aria-owns')
                             || e.getAttribute('aria-controls'));
               if (id && document.getElementById(id)) return id;
             }
             return ''; }""", _MARK)
    # BY ATTRIBUTE, NOT BY #id. Apex's aria-owns carries a literal,
    # un-rendered Angular template -- `StateProvince_{{::$id}}_listbox` -- and
    # Kendo really does create the list under that id. Braces and colons are
    # illegal in a CSS #id selector, so `#...` threw and broke State and
    # Country, which had been working (2026-11-13). An attribute selector
    # takes the id exactly as it is spelled, whatever is in it.
    rows = ('[id=%s] li:text-is(%r)' % (json.dumps(owned), value)) if owned else None
    try:
        if rows:
            page.click(rows, timeout=4000)
        else:
            # No aria link: fall back to the only list actually on screen,
            # and say so -- a page with two open lists is not guessable.
            page.click("ul.k-list:visible li:text-is(%r)" % value, timeout=4000)
        page.wait_for_timeout(600)
    except Exception as e:     # noqa: BLE001
        # THE ROW FIRST, TYPING ONLY IF IT IS NOT THERE. Megan described
        # what a person does -- "you have to actually click the word in the
        # dropdown" -- and that is a click, with no typing at all. Typing
        # first filters the list, so the row being looked for may no longer
        # be in it, which is how Gender ended up opening fine and setting
        # nothing three runs running (2026-11-13). Now the word is clicked
        # the way a person clicks it, and typing is the fallback for a list
        # too long to show the row.
        log("    %s: %r not in its list (%s) -- trying to type it"
            % (name, value, type(e).__name__))
        if not _type_then_pick(page, name, value, rows, log=log):
            settle_popups(page)
            return False
    # NOT settle_popups HERE EITHER: its Escape reverts a combobox, which is
    # exactly what undid Gender, Marital Status and Tax State -- the three
    # comboboxes, and the only three that ever failed. A blur keeps the
    # choice and is also what makes Apex write the hidden ...ID.
    close_list(page)
    # WHAT IT SHOWS, wherever that lives. A DropDownList puts the chosen text
    # in the wrapper; a COMBOBOX keeps it in an <input value=...>, which has
    # no innerText at all -- so this read '' for Gender while the screen
    # plainly said "Not Specified" (2026-11-13).
    shown = page.evaluate(
        r"""(m) => { const box = document.querySelector('[' + m + ']');
             if (box && 'value' in box && box.value) return String(box.value).trim();
             const e = document.querySelector('[' + m + '-widget]');
             const t = e ? (e.innerText || '').replace(/\s+/g, ' ').trim() : '';
             if (t) return t;
             const vis = e ? [...e.querySelectorAll('input')]
               .filter(i => i.offsetParent) : [];
             return vis.length ? String(vis[0].value || '').trim() : ''; }""",
        _MARK)
    ok = bool(shown) and value.lower() in shown.lower()
    if not ok:
        log("    %s: shows %r via %s" % (name, shown, opened))
        return False
    # AND THE HALF THE FORM ACTUALLY SUBMITS. What is above reads only what a
    # person can see. A Kendo pair is two inputs -- `<name>_input`, the box on
    # screen, and `<name>`, the hidden one that is posted -- and on the tax
    # tab clicking the row fills the first and leaves the second empty. Apex
    # then posts NOTHING: no error, no red box, no request, and the page
    # comes back blank. That is the "pressed Save, nothing posted and the
    # record still reads empty" that held eleven people on 2026-12-18, with
    # the read-back naming all five boxes -- the visible ones included,
    # because the form had re-rendered empty by then.
    #
    # filler.py has warned about exactly this since 2026-11-12: "an empty id
    # under a display showing the right words ... nothing readable on the
    # page tells them apart". It stopped forgiving it; this function never
    # started. Typed and committed with Return, both halves fill.
    base = name[:-6] if name.lower().endswith("_input") else name
    if _model_half_is_empty(page, base):
        log("    %s: the box reads %r but the hidden half is empty -- typing "
            "it instead" % (name, value))
        typed = _type_and_enter(page, base, value, log=log)
        if not typed or _model_half_is_empty(page, base):
            # SAID, NOT REFUSED. Being strict here turned two profile fields
            # that had been saving perfectly well into refusals and cost a
            # whole run (2026-12-18): some widgets fill their hidden half
            # only at submit, so empty-now is not the same as empty-then.
            # The read-back after Save is the judge that can tell; this line
            # is what makes a quiet failure legible when it is not.
            log("    %s: the box reads %r and the hidden half is still "
                "empty -- letting Save decide, and the read-back will say"
                % (name, value))
    log("    %s: set via %s" % (name, opened))
    return True


def type_by_name(page, name: str, value, log=print, *, secret: bool = False) -> bool:
    """Type into the box called `name`, with real keystrokes.

    `secret` keeps the value out of the log -- it is a Social, and the whole
    point of the Secret wrapper is that it never reaches a terminal.
    """
    raw = _plain(value)
    if not raw:
        return False
    if not _mark_by_name(page, name):
        log("    %s: no box" % name)
        return False
    try:
        page.fill("[%s]" % _MARK, "")
        # A MASKED BOX DROPS KEYSTROKES AT SPEED. Megan watched the Social go
        # in correctly on the first box and ONE DIGIT SHORT on the second
        # (2026-11-13) -- the confirm box reformats as you type and swallowed
        # a character at 30ms. A Social that does not match its confirmation
        # is refused by Apex anyway, so this is typed slowly and counted.
        if secret:
            # ONE DIGIT AT A TIME, CHECKED AS IT GOES. A masked box swallows
            # keystrokes however slowly they are sent -- 120ms still lost one
            # (2026-11-15) -- so each digit is typed and counted, and a lost
            # one is typed again rather than discovered at the end.
            for want in range(1, len(raw) + 1):
                for _try in range(3):
                    got_n = page.evaluate(
                        r"""(m) => { const e = document.querySelector(
                                 '[' + m + ']');
                             return e ? String(e.value)
                               .replace(/[-\s().\/_]/g, '').length : -1; }""",
                        _MARK)
                    if got_n >= want:
                        break
                    page.type("[%s]" % _MARK, raw[want - 1], delay=0)
                    page.wait_for_timeout(90)
        else:
            page.type("[%s]" % _MARK, raw, delay=30)
        # BLUR FOR REAL -- see the note in type_into. A JavaScript blur is
        # untrusted, so a Social could sit in the box with Angular's model
        # still empty and the Save silently held.
        page.keyboard.press("Tab")
        page.wait_for_timeout(400)
        got = page.evaluate("(m) => { const e = document.querySelector('[' + m + ']');"
                            " return e ? (e.value || '') : ''; }", _MARK)
    except Exception as e:     # noqa: BLE001
        log("    %s: could not type (%s)" % (name, type(e).__name__))
        return False
    # THE VALUE, not just "something". A box holding the wrong value is the
    # one outcome nobody would see was wrong -- see same_value.
    #
    # EXCEPT A MASKED BOX. The two Social fields read back as dots, not
    # digits, so comparing them to what was typed called a correct entry
    # WRONG and refused the tab (2026-11-13). A masked box is checked by
    # LENGTH, which is all it will tell anybody -- and the comparison still
    # never logs either side.
    if secret:
        # ASK THE PAGE, DON'T COUNT. A masked Social shows dots AND a
        # placeholder underscore for the digits still missing, so
        # "...-915_" counts the same as a full one -- which is how an
        # EIGHT digit Social was reported as set (2026-11-15, seen on
        # screen, outlined red by Apex itself).
        #
        # Apex marks the box invalid the moment it is short. That is the
        # page saying so directly, which beats any counting of a field
        # designed not to be read.
        state = page.evaluate(
            r"""([n, m]) => {
                 const seen = [document.querySelector('[' + m + ']')];
                 for (const e of document.querySelectorAll('[name="' + n + '"]'))
                   seen.push(e);
                 for (const e of seen) {
                   if (!e || e.value === undefined) continue;
                   const cls = e.className || '';
                   const bad = /ng-invalid|is-invalid|has-error/.test(cls)
                            || e.getAttribute('aria-invalid') === 'true';
                   const v = String(e.value);
                   const filled = v.replace(/[-\s().\/_]/g, '').length;
                   const blanks = (v.match(/_/g) || []).length;
                   return {bad: bad, filled: filled, blanks: blanks};
                 }
                 return null; }""", [name, _MARK])
        if not isinstance(state, dict):
            log("    %s: cannot be read back at all -- NOT SAVED" % name)
            return False
        # COUNT THE SAME THING ON BOTH SIDES. `filled` has had the mask's
        # own punctuation stripped out of it, so a Social typed as
        # 123-45-6789 is eleven characters here and nine there: a CORRECT
        # entry read back as "holds 9 of 11" and the tab was refused, which
        # is what held the last records on Pending after Position was fixed
        # (2026-12-15). Nothing about either value is logged, as before.
        want = len([c for c in raw if c.isdigit()])
        ok = (not state["bad"]) and state["blanks"] == 0 \
            and state["filled"] == want
        if ok:
            log("    %s: set" % name)
        elif state["blanks"]:
            log("    %s: %d of %d typed -- the box still shows blanks, "
                "NOT SAVED" % (name, state["filled"], want))
        elif state["bad"]:
            log("    %s: Apex marks it invalid -- NOT SAVED" % name)
        else:
            log("    %s: holds %d of %d -- NOT SAVED"
                % (name, state["filled"], want))
        return ok
    ok = same_value(raw, got)
    log("    %s: %r -> %r%s" % (name, raw, got,
                                    "" if ok else "  WRONG -- DO NOT SAVE"))
    return ok


def password_email_off(page, log=print) -> None:
    """Untick "Override the user's password with a temporary password".

    It moved to the profile tab in the rewrite and it is the same hazard as
    the create form's: saving with it on emails the person. Set, never left
    as found.
    """
    state = page.evaluate(
        """() => {
             const lab = [...document.querySelectorAll('label')]
               .find(l => /override .*password/i.test(l.innerText || ''));
             if (!lab) return 'absent';
             const box = lab.querySelector('input[type=checkbox]')
               || (lab.htmlFor ? document.getElementById(lab.htmlFor) : null)
               || (lab.parentElement
                   ? lab.parentElement.querySelector('input[type=checkbox]') : null);
             if (!box) return 'no box';
             if (!box.checked) return 'already off';
             box.setAttribute('data-ans-pw', '1');
             return 'ON';
           }""")
    if state == "ON":
        # A DRIVER CLICK, not box.click(). The rewrite's controls ignore
        # events JavaScript makes -- that is the whole finding of 2026-11-12 --
        # and this is the one tick whose state emails a real person.
        try:
            page.click("[data-ans-pw]", timeout=4000, force=True)
            page.wait_for_timeout(300)
        except Exception as e:     # noqa: BLE001
            log("    password email: STILL ON -- could not untick (%s)"
                % type(e).__name__)
            return
        still = page.evaluate(
            "() => { const b = document.querySelector('[data-ans-pw]');"
            " return b ? !!b.checked : false; }")
        state = "STILL ON -- do not save" if still else "was ON, now off"
    log("    password email: %s" % state)


# What each tab holds, as Apex names it now. Read off a live record on
# 2026-11-12 (resources/apex-after-the-beta-rewrite.md). Labels for the
# employment tab, NAMES for the other two -- see the note above.
PROFILE_TEXT = (("FirstName", "first"), ("MiddleName", "middle"),
                ("LastName", "last"), ("EmailAddress", "account_email"),
                ("BirthDay", "dob"), ("StreetLine1", "address1"),
                ("AptNum", "apt"), ("StreetLine2", "address2"),
                ("City", "city"), ("PostalCode", "zip"),
                ("PhoneNumber", "home_phone"))
PROFILE_PICKS = (("Gender_input", "gender"), ("StateProvinceID", "state"),
                 ("CountryID", "country"))
TAX_PICKS = (("MaritalStatus_input", "marital_status"),
             ("StateToBeTaxedIn_input", "tax_state"))
# Claim Dependants has NO name attribute, so it is the one field on the tax
# tab that has to go by label -- and Apex refuses the tab without it. Apex
# spells it with an A, which is why filler.LABEL_FOR does too.
TAX_BY_LABEL = (("Claim Dependants", "claim_dependents"),)

# Every key the three tabs can fill, so a caller can say what it is NOT
# filling. Checked against filler.PAGE_OF by the tests -- the two maps
# disagreeing is how a value would quietly stop being typed.
FILLS = (tuple(k for _n, k in PROFILE_TEXT + PROFILE_PICKS)
         + tuple(k for _n, k in TAX_PICKS)
         + tuple(k for _l, k in TAX_BY_LABEL))


# The starred boxes. Apex refuses the tab when one of these is blank, and the
# refusal names only the first -- so a run that is missing three of them looks
# like three separate failures. Reported up front instead.
PROFILE_REQUIRED = ("first", "last", "account_email", "dob", "gender",
                    "address1", "city", "state", "zip", "country")
TAX_REQUIRED = ("marital_status", "claim_dependents", "tax_state")


def absent(values, required) -> list:
    """Which starred boxes this person has no value for."""
    return [k for k in required if not str(values.get(k) or "").strip()]


def wait_for_all_named(page, names, *, seconds: int = 25, people=None,
                      log=print) -> bool:
    """Wait until EVERY box a tab is about to fill exists, then settle.

    Waiting for one field was not enough. Alexandria's profile tab was saved
    after 24 seconds -- fast -- and the next tab was still being built when
    the fill started: LastName took 'McCrob' instead of 'McCrobie', BirthDay
    came out empty, and Street, City, Zip and Phone reported "no box" for
    boxes that plainly exist (2026-11-14). Angular was still replacing the
    form underneath it.

    Kyle's run looked fine only because that save took 136 seconds, which
    gave the page time. A race that depends on how fast somebody clicks is
    not a thing to leave in.
    """
    want = [n for n in names if n]
    for i in range(max(1, seconds * 2)):
        if not ready(page):
            load(page, people, "", log=lambda *a: None)
        try:
            missing = page.evaluate(
                """(ns) => ns.filter(n =>
                     !document.querySelector('[name="' + n + '"]')
                     && !document.getElementById(n))""", want)
        except Exception:      # noqa: BLE001 -- mid-navigation; try again
            page.wait_for_timeout(500)
            continue
        if not missing:
            # AND A BEAT MORE. Existing is not the same as settled: the form
            # can still be re-bound for a moment after the last box appears.
            page.wait_for_timeout(1200)
            if i:
                log("    (the form finished arriving after %.1fs)" % (i * 0.5))
            return True
        page.wait_for_timeout(500)
    log("    these never arrived: %s" % ", ".join(missing or want))
    return False


def fill_profile(page, values, log=print) -> dict:
    """The User Profile & Account tab. Never presses Save."""
    wait_for_all_named(page, [n for n, _k in PROFILE_TEXT + PROFILE_PICKS],
                       log=log)
    set_, miss = [], []
    for name, key in PROFILE_PICKS:
        v = values.get(key)
        if v and set_dropdown_by_name(page, name, v, log=log):
            set_.append(name)
        elif v:
            miss.append(name)
    for name, key in PROFILE_TEXT:
        v = values.get(key)
        if v and type_by_name(page, name, v, log=log):
            set_.append(name)
        elif v:
            miss.append(name)
    gaps = absent(values, PROFILE_REQUIRED)
    if gaps:
        log("    NO VALUE FOR (Apex requires these): %s" % ", ".join(gaps))
    # ALWAYS, and last: a save with this on emails the person.
    password_email_off(page, log=log)
    return {"set": set_, "missed": miss, "absent": gaps}


def _ssn_boxes_agree(page) -> bool:
    """Do SSN and ConfirmSSN show the same thing?

    Compared as the page shows them -- both are masked the same way, so this
    says whether Apex will accept the pair WITHOUT reading the Social. It
    never returns the values and never logs them.

    False when either box cannot be read: an unanswerable question about a
    Social is not a yes.
    """
    try:
        return bool(page.evaluate(
            r"""() => { const g = n => { const e =
                     document.querySelector('[name="' + n + '"]');
                     return e ? String(e.value) : null; };
                 const a = g('SSN'), b = g('ConfirmSSN');
                 return a !== null && b !== null && a !== '' && a === b; }"""))
    except Exception:      # noqa: BLE001
        return False


def _model_truth(page) -> str:
    """What Angular's model holds for this tab's five fields, as one line.

    THE INPUT'S value IS NOT EVIDENCE. The engine writes values from an
    isolated world, where `window.angular` is undefined -- it says so in its
    own line on every run -- so a box can read full while Angular's model is
    empty. That is indistinguishable from a real fill by every check that
    reads `.value`, and it is the state in which vm.onSubmit() posts nothing
    and the digest then repaints the boxes empty. This reads the
    $ngModelController instead, from the main world, where angular IS
    defined, so a run says plainly which of the two it is in.
    """
    try:
        return page.evaluate(
            """() => {
                 const jq = window.jQuery || window.$;
                 const names = ['MaritalStatus', 'StateToBeTaxedIn',
                                'ClaimDependants', 'SSN', 'ConfirmSSN'];
                 return names.map(n => {
                   const el = [...document.querySelectorAll('input, select')]
                     .find(x => (x.getAttribute('name') || x.id || '') === n);
                   if (!el) return n + '=(absent)';
                   const c = jq ? (jq(el).data() || {}).$ngModelController
                                : null;
                   if (!c) return n + '=(no ng-model)';
                   const v = c.$modelValue;
                   const shown = (v === undefined || v === null || v === '')
                                 ? 'EMPTY' : 'set';
                   /* never the Social itself, only whether it is there */
                   return n + '=' + shown;
                 }).join(' ');
            }""")
    except Exception as e:     # noqa: BLE001 -- a look is never fatal
        return "could not read (%s)" % type(e).__name__


def wait_until_wired(page, log=print, seconds: int = 5) -> bool:
    """Say whether Angular is reachable from here. NEVER block, never reload.

    THIS LOOK IS NOT A GATE, AND IT MUST NOT BECOME ONE AGAIN. As a gate it
    made the run strictly worse: on the office machine `window.angular` is
    undefined on EVERY look, 30s and a reload included, because the page is
    driven through an extension and everything read here runs in its
    isolated world -- the page's own globals are not visible from it, and
    no amount of waiting changes that. Twenty-three people who had been
    failing at "did not save tax & bank" turned into "Error while filling"
    instead, and nobody was added at all.

    So it reports and returns. A false answer here means only "not visible
    from this world", never "the page is broken".
    """
    try:
        seen = page.evaluate(
            """() => (typeof window.angular === 'object' && window.angular)
                      ? 'angular visible' : 'angular not visible here'""")
    except Exception:          # noqa: BLE001 -- a look is never fatal
        seen = "could not look"
    log("    %s" % seen)
    return seen == "angular visible"


def fill_tax(page, values, social=None, log=print) -> dict:
    """The Tax & Bank Information tab, Social included. Never presses Save.

    The Social is typed and never logged -- `type_by_name(secret=True)` says
    only whether a box took it.
    """
    wait_for_all_named(page, [n for n, _k in TAX_PICKS]
                       + ["SSN", "ConfirmSSN"], log=log)
    wait_until_wired(page, log=log)
    set_, miss = [], []
    # THE SOCIAL FIRST, AND THE PICKERS AFTER IT. Typing into the Social
    # pair is what empties this tab. The old order set Marital Status and
    # the tax state, typed the Social, and then found
    # "THE FORM WENT BLANK before Save: MaritalStatus_input" -- every time,
    # on run after run. The picks were reaching Angular's scope perfectly
    # well: a real list click on this page gives
    # `ng-dirty ng-valid-parse`, and the box's own log shows the same
    # classes. They were being set correctly and then wiped by what came
    # next.
    #
    # Nothing reads the Social back and nothing can: it is typed with
    # secret=True and verified by counting characters. So it goes first,
    # where a re-render costs nothing, and the two pickers go last, where
    # nothing follows them to blank them out.
    if social is not None:
        ok1 = type_by_name(page, "SSN", social, log=log, secret=True)
        ok2 = type_by_name(page, "ConfirmSSN", social, log=log, secret=True)
        # AND THE TWO BOXES HAVE TO AGREE (2026-11-23). type_by_name verifies
        # a masked box by COUNTING characters, because the value comes back
        # masked and the digits cannot be read. A digit that lands wrong but
        # keeps the length is therefore invisible to it -- which is what Apex
        # refused on one person: both boxes nine long, "Confirm SSN" in
        # red, and the run sat waiting for a Save that could never succeed.
        #
        # The boxes mask IDENTICALLY, so they can be compared to each other
        # without ever reading the Social. That is a real check on the thing
        # Apex is actually testing, and it costs nothing.
        if ok1 and ok2 and not _ssn_boxes_agree(page):
            log("    the two Social boxes do not match -- retyping the "
                "confirmation")
            ok2 = type_by_name(page, "ConfirmSSN", social, log=log, secret=True)
            if not _ssn_boxes_agree(page):
                log("    they still do not match. Apex will refuse this tab, "
                    "so it is reported rather than left for a Save that "
                    "cannot work.")
                ok2 = False
        (set_ if (ok1 and ok2) else miss).append("Social")
    for name, key in TAX_PICKS:
        v = values.get(key)
        if not v:
            continue
        # TYPED FIRST ON THIS TAB, and not as a fallback. Every tax save of
        # 12/17 and 12/18 read back with ALL FIVE boxes empty -- the visible
        # ones, and a plain text field that had typed cleanly a moment
        # earlier. A form that blanks a box nobody touched is Angular
        # re-rendering from its own scope, which the fill never reached: the
        # DOM values and the hidden inputs were written, the digest ran on
        # the Save click, and it painted its empty model back over all of it.
        #
        # So the hidden input holding a value proves nothing here, and a
        # check on it passes while the save still posts nothing. Real
        # keystrokes are what reach the scope -- the same rule that made the
        # dropdowns need real clicks and Rate of Pay real typing.
        base = name[:-6] if name.lower().endswith("_input") else name
        # PICKED FROM THE LIST FIRST, BECAUSE TYPING NEVER SAVES. Megan
        # filled this tab by hand on 12/31 while the page was watched, and
        # the save went out at once:
        #
        #   PUT https://apexapi.herbjoyent.com/employees/bankinfo/<id>
        #   errors: (none)
        #
        # Our own press, on a form reading ng-valid with the hidden
        # MaritalStatus holding "4", sent NOTHING AT ALL. The difference is
        # the pick: a real click on the list item is what puts the value in
        # the scope vm.onSubmit() reads, and typing the display half only
        # looks like it did. set_dropdown is the same real-click route that
        # drives the four dropdowns on the employment record, so the tab
        # that would not save now uses what already works. Typing stays
        # underneath for a widget with no list to open.
        # BY NAME. These two have no label on the page, and set_dropdown
        # now resolves a name as readily as a label.
        if set_dropdown(page, name, v, log=log):
            set_.append(name)
            continue
        if _type_and_enter(page, base, v, log=log):
            set_.append(name)
        elif set_dropdown_by_name(page, name, v, log=log):
            set_.append(name)
        else:
            miss.append(name)
    for label, key in TAX_BY_LABEL:
        v = values.get(key)
        if v and type_into(page, label, v, log=log):
            set_.append(label)
        elif v:
            miss.append(label)
    gaps = absent(values, TAX_REQUIRED)
    if gaps:
        log("    NO VALUE FOR (Apex requires these): %s" % ", ".join(gaps))
    # NOW COMMIT THE SAME VALUES IN THE PAGE'S OWN WORLD. Everything above
    # typed and clicked from patchright's ISOLATED world: the DOM is shared
    # so the boxes take the text, but jQuery, Kendo and Angular belong to
    # the page and are undefined over there. That is why this tab read back
    # correct, reported valid, fired its submit and still posted nothing --
    # the boxes had the values and Angular's model never did, so its own
    # handler had nothing to send. The other two tabs are plain inputs,
    # which is exactly why they have been saving all along.
    #
    # This does not replace the typing: the typing is what a person does,
    # and it stays. This puts the same value through the widget's own API
    # afterwards, so the model agrees with the box.
    for _name, _key in TAX_PICKS:
        _want = values.get(_key)
        if _want:
            commit_in_page(page, _name.replace('_input', ''), _want, log=log)
    # AND THE SOCIAL, THE SAME WAY. It is not a plain box either: it carries
    # Apex's own `apex-masked-secret` directive, so what sits in `.value` is
    # the mask and the real digits reach the model through the page's own
    # code. Committed here with secret=True, which logs a count and never a
    # digit -- the Social goes into Apex's field and nowhere else.
    if social:
        for _box in ("SSN", "ConfirmSSN"):
            commit_in_page(page, _box, None, log=log, secret=True)

    # LOOK AT THE FORM BEFORE ANYONE PRESSES SAVE. If the boxes have gone
    # blank between filling them and now, the page has re-rendered and a Save
    # would post an empty record -- or post nothing at all and leave the
    # person Pending, which is what happened thirteen times on 12/18. Saying
    # so here names the state while it is still readable, instead of leaving
    # the Save to fail silently.
    if social:
        confirm_the_social(page, log=log)
    set_tax_state(page, log=log)
    model_in_page(page, log=log)
    form_is_valid(page, log=log)
    blank = _boxes_that_went_blank(page, [n for n, _k in TAX_PICKS
                                          if values.get(_k)])
    if blank:
        log("    THE FORM WENT BLANK before Save: %s. Nothing was posted."
            % ", ".join(blank))
        # PUT IT BACK THROUGH THE WIDGET, WHICH IS THE ROUTE THAT REACHES
        # THE MODEL. The 12/31 runs put the order beyond doubt: Marital
        # Status is picked first, State to be Taxed In second, and it is the
        # FIRST that comes back blank. Angular repaints a widget from its own
        # model when the next pick runs a digest, so a display the click
        # filled and a model it did not reach end up disagreeing -- and the
        # repaint wins. _set_through_widget sets the id through the widget's
        # own Kendo API and proves it by reading the bound $modelValue back,
        # which is the one route measured to land on this page (ok-id:4).
        for b in list(blank):
            key = next((k for n, k in TAX_PICKS if n == b), None)
            v = values.get(key) if key else None
            # CLICKED, NOT SCRIPTED. .17 answered 'no-kendo' where .16 said
            # 'no-jquery', on a page whose widgets plainly work -- the list
            # opens and a row picks. window.angular, window.jQuery and
            # window.kendo are ALL missing at once, which no real page does:
            # our JavaScript runs in an isolated context on this machine and
            # cannot see the page's globals. That single fact is behind every
            # "no jQuery", "window.angular is undefined" and "nothing written
            # to the view model" in today's runs. Real clicks and keystrokes
            # are unaffected, being input rather than script, so the put-back
            # goes through the same real-click route that sets the other
            # seven dropdowns. The widget route stays after it for a machine
            # where the globals ARE visible.
            if v and (set_dropdown(page, b, v, log=log)
                      or _set_through_widget(page, b, v, log=log)):
                log("    %s: put back" % b)
                blank.remove(b)
                if b not in set_:
                    set_.append(b)
                # AND SHUT THE LIST BEHIND IT. This put-back is the LAST
                # thing before Save, and an open Kendo list is drawn over
                # the page: the Save click goes through force=True, which
                # clicks whatever is on top rather than refusing to click a
                # covered button. On .18 every box read set and valid --
                # MaritalStatus "4", StateToBeTaxedIn "45" -- and the press
                # still posted nothing, which a popup eating the click
                # explains. close_list, not settle_popups: its Escape
                # reverts a combobox and undoes the pick.
                close_list(page)
        for b in blank:
            if b in set_:
                set_.remove(b)
            if b not in miss:
                miss.append(b)
    # WHAT THE VIEW MODEL SHOULD HOLD, by the names the record uses. Carried
    # to save_tab so that a Save which posts nothing has something to hand
    # Angular directly: `vm.onSubmit()` reads the model, not the boxes.
    # No Social: that is typed into its box and goes nowhere near here.
    model = {}
    for name, key in TAX_PICKS:
        v = values.get(key)
        if v:
            model[name[:-6] if name.lower().endswith("_input") else name] = v
    if values.get("claim_dependents"):
        model["ClaimDependants"] = values.get("claim_dependents")
    # AND SET THEM THROUGH KENDO BEFORE ANYBODY PRESSES SAVE. Typing fills
    # the boxes but not the widget objects behind them, and `vm.onSubmit()`
    # reads the model. Doing it here means the FIRST Save has a filled model
    # instead of discovering an empty one and costing a second trip.
    if model:
        # KENDO FIRST IF IT IS THERE, THEN THE VIEW MODEL. The 12/20 run
        # settled that there is no jQuery and no Kendo on this tab, so the
        # second one is what does the work -- reaching the scope through the
        # injector, because Apex ships AngularJS with debug info off and
        # element.scope() therefore returns undefined.
        tax_bindings(page, log=log)
        # NOT _set_through_ng_model. Writing the view model by hand is what
        # STOPS this tab saving. The display halves are filled above and
        # Apex's own widget resolves each one into the ...ID the record
        # holds; writing over those bindings afterwards left Save posting
        # nothing at all, run after run. With this step gone a parallel
        # session saw PUT /employees/bankinfo/<id> come back 200 and the
        # record read back filled (2026-12-23). Leave Apex's own plumbing
        # alone -- and note that skipping only the ID field was not enough,
        # the whole step has to go.
        # THE STEP ITSELF IS GONE NOW, as the note above always said it had
        # to be. The run on .20 clicked it AFTER the boxes were filled and
        # every field read empty on the next line:
        #     clicked Apex's own "Use the employee's address ..."
        #     still wanting: MaritalStatus=empty ... StateToBeTaxedIn=empty
        # The button rebuilds the bank-info form, so it throws away whatever
        # was filled before it and leaves Save with nothing to post. We no
        # longer need it: the state is picked from its own list by clicking,
        # and reads back as StateToBeTaxedIn "45" [ng-valid-required].
        # AND WHAT ANGULAR MAKES OF IT, before anybody presses Save. The
        # Socials are named here too: they are typed with real keystrokes
        # and still read back empty, so whatever is happening is not about
        # how a value is written.
        seen = _did_angular_see_it(
            page, dict(list(model.items())
                       + [("SSN", 1), ("ConfirmSSN", 1)]), log=log)
        # DO NOT TOUCH A FORM THAT IS ALREADY RIGHT. The note above says
        # writing the view model by hand is what stops this tab saving, and
        # that the whole step has to go -- but these two setters still ran
        # after it, every time. a single-name run on 12/31 caught
        # what that costs:
        #
        #   MaritalStatus: "4" [... ng-valid ng-valid-required]
        #   StateToBeTaxedIn: "45" [... ng-valid]
        #   the form itself is [... ng-valid ng-valid-required]
        #   no jQuery on the page, so there are no Kendo widgets to set
        #   nothing written to the view model (reached it, wrote nothing)
        #   (read back: 5 field(s), 5 empty, 5 invalid)
        #
        # Filled and valid, then empty, with only these two calls in
        # between. Reaching the scope re-renders the inputs from a model
        # that does not hold the typed values, which blanks them -- so the
        # fallback that exists for a form nothing else could fill was
        # wiping the form that was already filled.
        log("    what Angular's own model holds: %s" % _model_truth(page))
        if _reads_filled_and_valid(seen, model):
            log("    every box reads set and Angular calls the form valid "
                "-- leaving it alone (writing the view model here is what "
                "stops this tab saving)")
        else:
            _set_through_kendo(page, model, log=log)
            _set_through_angular(page, model, log=log)
    return {"set": set_, "missed": miss, "absent": gaps, "model": model}


def _reads_filled_and_valid(seen, model) -> bool:
    """Does every box this tab needs already read set, with a valid form?

    `seen` is what _did_angular_see_it returned: one line per field, shaped
    `Name: "value" [ng-classes]`, and the form's own classes. A field counts
    as set when its line carries a value -- quoted text, or for a Social the
    `(holds N characters)` note, never `(empty)` -- and nothing in it is
    ng-invalid. The form counts as valid when it says ng-valid and not
    ng-invalid.

    Used to leave a good form alone. When anything is missing or invalid the
    answer is False and the setters still run, so a form nothing else could
    fill is no worse off than before.
    """
    if not isinstance(seen, dict):
        return False
    lines = list(seen.get("fields") or [])
    if not lines or not model:
        return False
    form = str(seen.get("form") or "")
    if "ng-invalid" in form or "ng-valid" not in form:
        return False
    for key in list(model.keys()) + ["SSN", "ConfirmSSN"]:
        low = str(key).lower()
        line = next((x for x in lines
                     if str(x).lower().startswith(low + ":")), None)
        if line is None:
            return False
        if "no such control" in line or "(empty)" in line:
            return False
        if "ng-invalid" in line:
            return False
        body = line.split(":", 1)[1].split("[", 1)[0].strip()
        if not body or body in ('""', "''"):
            return False
    return True


def _boxes_that_went_blank(page, names) -> list:
    """Of these boxes, which read empty right now?

    Called after a tab is filled and before it is saved. A box that was set a
    moment ago and reads empty now was not cleared by anybody: the page
    re-rendered over it.
    """
    try:
        return list(page.evaluate(
            """(ns) => {
                 const all = [...document.querySelectorAll('input')];
                 return ns.filter(n => {
                   const e = all.find(x => (x.name || x.id || '')
                                   .toLowerCase() === String(n).toLowerCase());
                   return e && String(e.value || '').trim() === ''; }); }""",
            list(names or [])) or [])
    except Exception:      # noqa: BLE001 -- mid-navigation; let Save speak
        return []


def wait_for_field_named(page, name: str, *, seconds: int = 25, people=None,
                         log=print) -> bool:
    """wait_for_field, by `name` rather than by label.

    The profile and tax tabs are full page loads of their own, and each one
    clears "Loading ... data" before its boxes exist -- the same trap the
    employment tab set. Neither tab can be waited on by label (Apex labels
    its tax fields wrongly), so this waits on the name attribute.
    """
    for i in range(max(1, seconds * 2)):
        if not ready(page):
            load(page, people, "", log=lambda *a: None)
        try:
            if page.evaluate(
                    "(n) => !!document.querySelector('[name=\"' + n + '\"]')",
                    name):
                if i:
                    log("    (%s appeared after %.1fs)" % (name, i * 0.5))
                return True
        except Exception:      # noqa: BLE001 — mid-navigation; try again
            pass
        page.wait_for_timeout(500)
    log("    %s never appeared on %s" % (name, page.url or "?"))
    return False


# ------------------------------------------------- all three tabs, in order
TABS = (
    # (what to call it, the path, the box that proves the tab is ready)
    ("employment record", "employment-record", None),
    ("user profile", "user-profile", "Gender_input"),
    ("tax & bank", "bank-info", "MaritalStatus_input"),
)


def open_from_roster(page, people=None, log=print) -> bool:
    """Open a person's record from the roster by pressing their Edit button.

    WHY THIS STEP EXISTS. `go_tab` moves between an employee's three tabs by
    clicking a tab link -- but there is no tab link on the ROSTER, which is
    where the triage leaves the page. The roster offers one control per row,
    a blue Edit button, and nothing was pressing it: the walk reported "no
    link to employment-record on this page" and stopped with nothing filled
    (Luis Frias, 2026-11-24).

    THE ROW HAS TO BE THEIRS. It matches on BOTH names, because one name is
    how a first-name search for "Luis" matched a different Luis earlier the
    same day -- and this one does not merely misreport, it opens somebody
    else's payroll record.
    """
    who = (people or [{}])[0] or {}
    name = str(who.get("name") or "")
    parts = name.split()
    if len(parts) < 2:
        log("    no full name to find on the roster")
        return False
    given, surname = parts[0], parts[-1]

    def _mark() -> str:
        return page.evaluate(_FIND_EDIT_ROW,
                             {"given": given.lower(),
                              "surname": surname.lower()})

    def _find_here() -> str:
        """Filter this tab to them, then look for their row.

        SURNAME ONLY. This searched last AND first, and came back with no row
        for somebody whose row a surname-only search finds at once, Edit link
        and all (probe, 2026-12-29). Apex's First Name box does not filter the
        name the roster prints -- so the second box turned a hit into a miss,
        and 1 of 1 went to by_hand on 12/29 reading "in Apex but not on
        Pending" with its own log printing the Pending row one line above.

        NOTHING IS LOOSENED BY THIS. The row still has to carry BOTH names
        before it is opened -- that is `_FIND_EDIT_ROW`, unchanged, and it is
        what stops a first-name search for "Luis" opening a different Luis's
        payroll record. The search box only decides which rows are on screen
        to be matched; the match itself is as strict as it ever was.
        """
        rows = search_roster(page, surname, log=log)
        if rows is None:
            # No filter box on this page. Not a reason to give up: the rows
            # already on screen may be theirs.
            log("    (could not filter this tab; looking at what is on it)")
        page.wait_for_timeout(600)
        return _mark()

    # SEARCH FIRST. THE ROSTER SHOWS NOBODY UNTIL IT IS FILTERED -- that is
    # `search_roster`'s own first line, and this function never did it. So
    # the rows on screen were whatever the triage's last search had left
    # behind, and the one person who went in on 12/12 was the one whose row
    # happened to still be showing. Everybody else: "no Edit button on a row"
    # and a walk that stopped with all three tabs untouched, 19 of 26.
    #
    # AND THE TAB MATTERS TOO. The triage ends on Active and a new start is
    # still on Pending, so the row can be on a tab that is not open. Pending
    # first, because that is where a new start is.
    #
    # The two-name match is unchanged, so neither searching nor changing tab
    # can open somebody else's payroll record: both only decide which rows
    # are on screen to be matched.
    marked = _find_here()
    if not marked:
        for tab in ("Pending", "Active"):
            log("    not found here — trying the %s tab" % tab)
            if not open_roster_tab(page, tab, log=log):
                continue
            page.wait_for_timeout(1200)
            marked = _find_here()
            if marked:
                break
    if not marked:
        log("    no Edit button on a row for %s" % name)
        return False
    log("    opening %s from the roster (%s)" % (name, marked))
    return _press_edit(page, log=log)


_FIND_EDIT_ROW = r"""(p) => {
             document.querySelectorAll('[data-ans-edit]')
               .forEach(e => e.removeAttribute('data-ans-edit'));
             const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
             /* THE VISIBLE TAB ONLY. Apex keeps all four roster tabs
                (Active, Pending, Terminated, All Employees) in the page at
                once -- four tables, four filter rows, 24 filter boxes, only
                one pane shown (measured on the live roster, 2026-12-30).
                Searching `document` reaches rows in three panes nobody can
                see, and marking an Edit button in a hidden one gives a
                control that cannot be clicked: that is "no Edit button on a
                row" followed by a navigation that raises. It is also why
                one person came back as two "identical" rows -- the same row
                from two panes, not a double-render. */
             const pane = document.querySelector('.tab-pane.active') ||
                          document;
             for (const tr of pane.querySelectorAll('table tr')) {
               const t = norm(tr.innerText);
               if (!t) continue;
               if (t.indexOf(p.given) < 0 || t.indexOf(p.surname) < 0) continue;
               const b = [...tr.querySelectorAll('a, button')]
                 .find(x => norm(x.innerText).indexOf('edit') >= 0);
               if (b) { b.setAttribute('data-ans-edit', '1');
                        return norm(tr.innerText).slice(0, 60); }
             }
             return ''; }"""


def _press_edit(page, log=print) -> bool:
    """Press the Edit button this run has marked, and prove it left the roster.

    THREE WAYS, AND THE URL DECIDES. Neither a plain click nor a forced one
    got off the roster: the first timed out on actionability, the second
    raised while waiting for a load that had already happened. So each way
    is tried, every failure is survivable, and the only thing that counts as
    success is the address bar (Luis Frias, 2026-11-24).
    """
    def _landed(seconds=10):
        for _ in range(seconds * 2):
            if "/employees/" in (page.url or ""):
                return True
            page.wait_for_timeout(500)
        return "/employees/" in (page.url or "")

    for how, press in (
        ("a click", lambda: page.click("[data-ans-edit]", timeout=5000,
                                       force=True)),
        ("a click from inside the page",
         lambda: page.evaluate(
             "() => { const e = document.querySelector('[data-ans-edit]');"
             " if (e) e.click(); }")),
    ):
        try:
            press()
        except Exception as e:     # noqa: BLE001
            log("    Edit: %s raised (%s)" % (how, type(e).__name__))
        if _landed():
            return True
        log("    Edit: %s did not leave the roster" % how)
    return False


def go_tab(page, apex_id, path: str, *, people=None, log=print) -> bool:
    """Move to one of an employee's three tabs, and come back loaded.

    EVERY TAB IS A FULL PAGE LOAD, so the injected script goes with it and has
    to be put back on the other side.

    A DRIVER CLICK ON THE TAB LINK, and nothing else. Measured on the live
    site 2026-11-12 (probe_nav):

      * there is NO Angular on a record at all -- `angular: False`, no
        injector, no $state. The `ui-sref=".userProfile"` on each tab link is
        a dead attribute with no handler, so the link is a plain anchor.
      * a driver click on it navigates, every time, on a CLEAN form.
      * a direct navigation does NOT work: the server answers 302 and sends
        the session to its change-password page. So no `page.goto`, and no
        `location.assign` either -- that was tried and bounced.

    A DIRTY FORM HOLDS THE PAGE. Apex raises a confirm() when you leave a tab
    with unsaved typing (probe_dirty, 2026-11-12). The dialog is DISMISSED,
    never accepted: accepting it throws away what was just typed. So a tab
    has to be saved before the next one can be opened -- see wait_for_save.
    """
    # A BARE PATH IS NOT A URL page.goto WILL TAKE. The 12/31 week run spent
    # its 100 minutes failing to open records, one per person:
    #
    #   direct navigation to '/employees/3479022/edit/employment-record'
    #   raised (Error: Page.goto: Protocol error (Page.navigate): Cannot
    #   navigate to invalid URL
    #
    # So the last-resort navigation could never work, and everybody whose
    # Edit button was not on the roster page still showing -- which is most
    # of them, because the paged roster read leaves it on the LAST page --
    # was reported as "did not save the pages" without the record ever
    # having been opened. `path` is kept relative for the `in page.url`
    # check below, which is what that comparison wants.
    where = "/employees/%s/edit/%s" % (apex_id, path)
    full = "https://apex.herbjoyent.com" + where
    if where in (page.url or ""):
        return keep_loaded(page, people, "", log=lambda *a: None)
    keep_loaded(page, people, "", log=lambda *a: None)
    try:
        page.evaluate("async (p) => await window.__ansGoSpa(p)", where)
    except Exception as e:     # noqa: BLE001
        log("    goSpa raised on %s (%s)" % (path, type(e).__name__))
    page.wait_for_timeout(1500)

    if where not in (page.url or ""):
        # A DRIVER CLICK ON THE TAB LINK. goSpa clicks the anchor from inside
        # the page, and that worked from the roster -- an ordinary link
        # navigates on a JS click. From ON a record it does nothing: the tab
        # strip is wired up, and this rewrite ignores untrusted events, which
        # is why the walk stopped dead after the employment tab
        # (2026-11-12). Clicked from out here, the event is trusted.
        marked = page.evaluate(
            """(w) => { document.querySelectorAll('[data-ans-tab]')
                 .forEach(e => e.removeAttribute('data-ans-tab'));
               const a = [...document.querySelectorAll('a[href]')]
                 .find(x => (x.getAttribute('href') || '').indexOf(w) >= 0);
               if (!a) return '';
               a.setAttribute('data-ans-tab', '1');
               return (a.innerText || 'link').trim().slice(0, 40); }""", where)
        if marked:
            try:
                page.click("[data-ans-tab]", timeout=6000, force=True)
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                page.wait_for_timeout(1200)
            except Exception as e:     # noqa: BLE001
                log("    could not click %r (%s)" % (marked, type(e).__name__))
        else:
            # STANDING ON SOMEBODY ELSE'S RECORD. A week is walked one person
            # after another, and the last thing the previous person's walk
            # did was save their LAST tab -- so the page is sitting on
            # /employees/<them>/edit/bank-info. The tab links there are
            # theirs, not this person's, so nothing matched, the page was not
            # the roster either, and the walk stopped: "no link to
            # employment-record on this page", for everybody after the third.
            #
            # Back to the roster, which is the one page every person can be
            # reached from. `open_from_roster` then filters it to them and
            # presses their own Edit button, so the record that opens is
            # matched on both their names -- never the one left on screen.
            if not on_roster(page) and "/employees/" in (page.url or ""):
                log("    standing on another record — back to the roster")
                to_roster(page, log=log)
            if on_roster(page):
                # THE ROSTER HAS NO TAB LINKS, only an Edit button per row. Open
                # the record first, then look for the tab link again.
                opened = open_from_roster(page, people, log=log)
                if not opened:
                    # LAST RESORT, and only now that the id is known. A direct
                    # navigation was ruled out on 2026-11-12 because the server
                    # 302s a session that has not changed its password -- but
                    # that was from the change-password page itself, and by here
                    # the run has already loaded the roster and a record id.
                    try:
                        page.goto(full, timeout=20000)
                        page.wait_for_timeout(1500)
                        opened = "/employees/" in (page.url or "")
                        log("    went straight to %s (%s)"
                            % (path, "landed" if opened else "bounced to %s"
                               % page.url))
                    except Exception as e:     # noqa: BLE001
                        # SAY WHICH URL AND WHY. "raised (Error)" cost most of
                        # 2026-12-31: the type alone cannot tell a bad id from
                        # a bounced session from a malformed address, so every
                        # guess needed another live run to test.
                        log("    direct navigation to %r raised (%s: %s)"
                            % (full, type(e).__name__,
                               str(e).replace("\n", " ")[:200]))
                if opened:
                    again = page.evaluate(
                        """(w) => { document.querySelectorAll('[data-ans-tab]')
                             .forEach(e => e.removeAttribute('data-ans-tab'));
                           const a = [...document.querySelectorAll('a[href]')]
                             .find(x => (x.getAttribute('href') || '').indexOf(w) >= 0);
                           if (!a) return '';
                           a.setAttribute('data-ans-tab', '1');
                           return 'ok'; }""", where)
                    if again:
                        try:
                            page.click("[data-ans-tab]", timeout=6000, force=True)
                            page.wait_for_load_state("domcontentloaded",
                                                     timeout=15000)
                            page.wait_for_timeout(1200)
                        except Exception as e:     # noqa: BLE001
                            log("    could not click the %s tab (%s)"
                                % (path, type(e).__name__))
            else:
                log("    no link to %s on this page" % path)
                # A CREATE FORM THAT WILL NOT LET GO IS NOT A DEAD END.
                #
                # Every route out of /employees/new goes through the Angular
                # router, and on a form Apex considers dirty the router's own
                # guard cancels them all: the reload times out, __ansGoSpa
                # does nothing, the nav link is swallowed. A live run of 26
                # (release .13) created six people and then said "the Roster
                # link did not land" for every one of them -- the page it had
                # to leave was the page it had just saved from.
                #
                # A full-page `goto` is not the router. It replaces the
                # document, so the guard has nothing to cancel: the
                # create-form probe on the real site measured this escape at
                # 0.4s while the reload beside it timed out. Reached only
                # here, AFTER the roster and its own Edit button have had
                # their turn -- on a held create form the roster cannot be
                # got to at all, which is the whole reason a typed address
                # is the one thing left. The id is already known by now, so
                # the 302-to-change-password that ruled a typed URL out in
                # November cannot apply.
                #
                # The beforeunload is answered for the length of this one
                # navigation and the handler taken straight off again, so
                # nothing later in the walk gets a dialog accepted for it.
                if where and "/employees/new" in (page.url or "").lower():
                    def _leaving(d):
                        try:
                            d.accept()
                        except Exception:          # noqa: BLE001
                            pass
                    try:
                        page.on("dialog", _leaving)
                    except Exception:              # noqa: BLE001
                        _leaving = None
                    # Our own unsaved-guard answers first and dismisses, so
                    # a handler added here never got to see the dialog. It
                    # has to be told this leave is meant (2026-12-15).
                    _LEAVING_ON_PURPOSE.add(id(page))
                    try:
                        page.goto(full, wait_until="commit", timeout=20000)
                        page.wait_for_timeout(1500)
                        log("    the create form would not let go -- went "
                            "straight to %s (%s)"
                            % (path, "landed" if where in (page.url or "")
                               else "still on %s" % page.url))
                    except Exception as e:         # noqa: BLE001
                        log("    leaving the create form by address raised "
                            "(%s)" % type(e).__name__)
                    finally:
                        _LEAVING_ON_PURPOSE.discard(id(page))
                        if _leaving is not None:
                            try:
                                page.remove_listener("dialog", _leaving)
                            except Exception:      # noqa: BLE001
                                pass
                    reinject(page, log=log)

    if where not in (page.url or ""):
        log("    did not land on %s (sitting on %s)" % (path, page.url))
        return False
    return keep_loaded(page, people, "", log=lambda *a: None)


def guard_unsaved(page, log=print) -> list:
    """Never let a confirm() throw away what was just typed.

    Apex asks "are you sure" when a tab with unsaved typing is left, and
    Playwright's default is to dismiss a dialog -- which is the SAFE answer
    here and the one we want, but only by accident. Made deliberate, and
    recorded, so a run can say "that tab is still unsaved" instead of looking
    like a click that did nothing (2026-11-12).

    Returns the list it appends to, so the caller can see them fire.
    """
    seen: list = []

    def _on(d):
        seen.append(d.type)
        try:
            if id(page) in _LEAVING_ON_PURPOSE:
                d.accept()     # WE asked to leave -- let the navigation go.
            else:
                d.dismiss()    # STAY. Accepting discards the fill.
        except Exception:      # noqa: BLE001 -- already handled elsewhere
            pass

    page.on("dialog", _on)
    return seen


def _same_site(url: str, page_url: str) -> bool:
    """Is this URL Apex's own, as the page's address defines "own"?

    NOT THE SAME HOST. Watched live on 2026-11-23: the page sits on
    apex.herbjoyent.com and every save posts to apexapi.herbjoyent.com --
    a different host entirely. A same-host rule would have matched none of
    them, and the only reason the first two tabs were ever seen is that
    their URL happened to carry the employee's id.

    So the scope is the last two labels of the host: apex and apexapi are
    both herbjoyent.com. Still a scope and not a free-for-all -- an
    analytics beacon on somebody else's domain is not a save, and calling
    one a save would be the worse bug, because a record reported saved that
    is not is a person nobody goes back to.
    """
    try:
        from urllib.parse import urlparse
        a, b = urlparse(url or ""), urlparse(page_url or "")
        if not a.netloc or not b.netloc:
            return False
        site = lambda h: ".".join(h.split(":")[0].lower().split(".")[-2:])
        return site(a.netloc) == site(b.netloc)
    except Exception:          # noqa: BLE001
        return False


def wait_for_save(page, apex_id, *, seconds: int = 2700, log=print) -> bool:
    """Wait until the person has saved the tab that is on screen.

    NOT a keypress in a terminal. The first version stopped and waited for
    Return, and Megan could not find the terminal (2026-11-12) -- a step
    somebody cannot find is a step that does not work.

    A save is a POST to this employee's own URL, so it can simply be watched
    for. That is a direct observation of the thing itself, not a guess from a
    page that looks different afterwards.

    FORTY-FIVE MINUTES, not fifteen. The person watching this is usually
    talking to somebody about what they are seeing, and a run that gives up
    mid-conversation throws away a filled tab and makes them start again
    (2026-11-13). Waiting costs nothing: nothing is saved until they save it.
    """
    done = []
    seen = []                      # every non-GET, for when nothing matches
    want = "/employees/%s" % apex_id

    def _on(res):
        try:
            if (res.request.method or "GET").upper() == "GET":
                return
            url = res.url or ""
            if not (200 <= res.status < 400):
                return
            seen.append("%s %s" % (res.request.method, url))
            # THE EMPLOYEE'S OWN URL IS NOT THE ONLY URL A SAVE POSTS TO.
            # On 2026-11-23 this caught the employment record (202s) and the
            # user profile (25s) and then sat through a tax & bank save that
            # Megan made in this very window -- the record went Active and
            # the run was still saying "I am watching for it". The last save
            # is the one that moves somebody off Pending, so it does not
            # have to post under /employees/<pending id> at all.
            #
            # So: anything this PAGE posts, to the host it is already on,
            # counts. Scoped to the host so a third-party beacon cannot pass
            # for a save, and the URL that matched is printed -- a watcher
            # that says only "saved" cannot be checked by the next person.
            # THE SITE CHECK IS NOT A FALLBACK, IT IS THE RULE. Matching the
            # employee's own path FIRST, as this did, means a URL shaped
            # like /employees/<id> counts no matter whose domain it is on.
            # `want` only decides which match is worth preferring in the
            # log; it never admits one on its own.
            if _same_site(url, page.url):
                done.insert(0, url) if want in url else done.append(url)
        except Exception:      # noqa: BLE001 -- the page may be navigating
            pass

    page.on("response", _on)
    try:
        for i in range(max(1, seconds * 2)):
            if done:
                log("    (saved after %.0fs — %s)" % (i * 0.5, done[0][:110]))
                page.wait_for_timeout(1500)
                return True
            page.wait_for_timeout(500)
    finally:
        try:
            page.remove_listener("response", _on)
        except Exception:      # noqa: BLE001
            pass
        # NAME WHAT WENT PAST. A wait that gives up having seen requests it
        # did not count is a different problem from one that saw nothing at
        # all, and only the first is a bug in this function.
        if not done and seen:
            log("    (no save seen; %d other request(s) went past, e.g. %s)"
                % (len(seen), seen[-1][:110]))
    log("    nobody saved this tab in %d minutes -- stopping here rather than "
        "leaving it" % (seconds // 60))
    return False


def why_read_only(page, log=print) -> dict:
    """Report WHY an employment record has no Status buttons. Reads only.

    Our run says "0 controls seen"; a parallel session reading the same page
    saw $ctrl.isReadOnly and a banner naming TeleMapper. Both cannot be the
    whole story, and the difference decides whether un-terminating somebody
    in OwnerVille would release the record or change an HR status for
    nothing. So this reads the page and says what is actually there.
    """
    out = page.evaluate(r"""() => {
      const body = String(document.body.innerText || '');
      const near = (word) => {
        const i = body.toLowerCase().indexOf(word);
        return i < 0 ? '' : body.slice(Math.max(0, i - 120), i + 240).trim();
      };
      const words = ['active', 'terminated', 'pending'];
      const txt = (e) => String(e.innerText || e.value || '').trim();
      const controls = [...document.querySelectorAll(
          'button, label, a, input, select')]
        .filter(e => words.includes(txt(e).toLowerCase()))
        .map(e => e.tagName.toLowerCase() + ' "' + txt(e) + '"');
      // The Status row as the page renders it, buttons or plain text.
      let statusRow = '';
      for (const e of document.querySelectorAll('div, tr, li, p, span')) {
        const t = txt(e);
        if (/^status\b/i.test(t) && t.length < 200) statusRow = t;
      }
      return {
        status_row: statusRow,
        controls: controls,
        telemapper: near('telemapper'),
        read_only_word: near('read-only') || near('read only'),
        maintained: near('maintained'),
      };
    }""") or {}
    log("    why read-only: Status row reads %r" % (out.get("status_row") or ""))
    log("      status controls on the page: %s"
        % (", ".join(out.get("controls") or []) or "(none)"))
    for k in ("telemapper", "read_only_word", "maintained"):
        if out.get(k):
            log("      %s -> %s" % (k, str(out[k])[:240].replace("\n", " / ")))
    if not any(out.get(k) for k in ("telemapper", "read_only_word", "maintained")):
        log("      the page says nothing about TeleMapper, read-only or "
            "being maintained elsewhere")
    return out


# PRESSING ACTIVE WIPES THE HIRE DATE. Apex clears the box the moment the
# status changes and writes "Please enter a new Hire Date" under it, so the
# save that follows dies on HireDate_93 -- with every other field correct and
# no sign of what is wrong. Megan saw it on the screen on 1/2 and said what
# the run had never been told: "If the profile is marked as terminated, you
# just need to click active, and then all 3 pages need to be filled out and
# then saved, and it'll remain active." Clicking Active is step one; putting
# the date back is the step nobody had written.
#
# THROUGH THE WIDGET, NOT THE BOX. The visible box is a Kendo date picker
# over a hidden input Angular actually binds. Typing into the display leaves
# the hidden one empty, which is exactly the shape that cost this report
# three days on the tax tab: the page shows the value, Angular's model does
# not have it, and onSubmit refuses without a word.
_HIREDATE_JS = r"""
  const $ = window.jQuery;
  if (!$) return {error: "jQuery is not on this page"};
  const box = [...document.querySelectorAll('input')]
    .find(e => /HireDatePicker/i.test(e.getAttribute('name') || e.id || ''));
  if (!box) return {error: "no hire date box on this page"};
  const hidden = [...document.querySelectorAll('input')]
    .find(e => /^HireDate_/i.test(e.getAttribute('name') || e.id || ''));
  const shown = String(box.value || '').trim();
  const held = hidden ? String(hidden.value || '').trim() : '';
  // NEVER OVERWRITE A DATE THAT IS ALREADY THERE. A person's real hire date
  // is payroll, not a field to correct on the way past.
  if (shown && held) return {left: shown};
  const w = ($(box).data() || {}).kendoDatePicker;
  if (!w) return {error: "the hire date has no Kendo widget"};
  const parts = String(arg || '').split('/');
  if (parts.length !== 3) return {error: "no usable hire date was handed in"};
  const d = new Date(Number(parts[2]), Number(parts[0]) - 1, Number(parts[1]));
  if (isNaN(d.getTime())) return {error: "the hire date handed in is not a date"};
  w.value(d);
  w.trigger('change');
  const ctl = hidden ? (($(hidden).data() || {}).$ngModelController) : null;
  if (ctl) { ctl.$setDirty(); ctl.$setTouched(); }
  return {wasEmpty: true, nowShown: String(box.value || ''),
          nowHeld: hidden ? String(hidden.value || '') : '(no hidden box)'};
"""


def put_hire_date_back(page, shown, log=print) -> bool:
    """Re-fill the Hire Date if pressing Active blanked it.

    Returns True when a date is in place afterwards, either because one was
    already there or because this put it back.
    """
    got = in_page_world(page, _HIREDATE_JS, shown)
    if not isinstance(got, dict):
        log("    could not read the hire date back: %r" % (got,))
        return False
    if got.get("error"):
        log("    could not put the hire date back: %s" % got["error"])
        return False
    if got.get("left"):
        return True
    log("    the status change blanked the Hire Date -- put %s back "
        "(Apex now holds %s)" % (got.get("nowShown"), got.get("nowHeld")))
    return bool(got.get("nowHeld"))


def set_status_active(page, log=print) -> str:
    """Press Active in the Employment Record's Status group. Returns what it
    now reads, or "" if the group was never found.

    WHY THIS EXISTS. Nothing in this module ever set a person's status. The
    walk filled and saved all three tabs and the record still read Terminated
    or Pending, so week after week people were "added" to Apex and still were
    not payable -- the one thing the whole run is for (Megan, 2026-12-22:
    "I need everyone on the list that I sent you to be ACTIVE").

    IT WAITS. The employment record is the one tab with no readiness box in
    TABS, so the walk arrives before Apex has drawn it: the first live run
    pressed nothing and reported "no Active/Terminated/Pending group" for
    everybody (2026-12-23). The three buttons ARE the readiness box.

    The controls are found by their own three words rather than by a class or
    a container, so a restyle does not silently stop it, and it REPORTS what
    it found either way.
    """
    # SOME RECORDS HAVE NO BUTTONS AT ALL, AND NO WAITING WILL DRAW THEM.
    # A rep terminated in OwnerVille comes back read-only: the status is
    # plain text and Apex says so itself -- "temporarily maintained through
    # TeleMapper ... change must be performed using your TeleMapper account".
    # Waiting ten seconds and reporting "never appeared" sends somebody
    # looking for a bug on a page that is working as Apex intends.
    # TERMINATED HERE IS USUALLY A LOCK, NOT A FIRING. Apex spells it out on
    # the record, in its own yellow box: "Status is locked as Terminated
    # until you have completed this employee's registration. Please enter
    # all remaining required fields on the next pages." The record carries a
    # termination date two days after the hire date and no reason, because
    # nobody terminated anybody -- the registration is simply unfinished,
    # and FINISHING THE THREE PAGES is what lifts it (Megan, 1/2: "they're
    # not terminated. We just need to complete all 3 pages and then they'll
    # go to active").
    #
    # This is checked BEFORE the TeleMapper banner because both appear on the
    # same page, and reading only the second one produced the verdict that
    # cost this report its worst day: "Apex is refusing, as it should". It
    # was not refusing. Four of the first seven people in a week's run sat
    # behind that sentence.
    locked = page.evaluate(r"""() => {
      const t = String(document.body.innerText || '').replace(/\s+/g, ' ');
      const m = t.match(/[^.]*locked as Terminated[^.]*\./i);
      return m ? m[0].trim().slice(0, 200) : '';
    }""") or ""
    if locked:
        log("    Status is LOCKED, not terminated -- Apex says: %s" % locked)
        log("    nobody terminated them: finishing the three pages is what "
            "lifts it, so the walk carries on")
        return "locked pending registration"
    held = page.evaluate(r"""() => {
      const t = String(document.body.innerText || '');
      const m = t.match(/[^.]*TeleMapper[^.]*\./);
      return m ? m[0].trim().slice(0, 200) : '';
    }""") or ""
    if held:
        log("    STATUS IS NOT APEX'S TO SET -- this record is read-only. "
            "Apex says: %s" % held)
        # AND WHICH STATUS IT IS READ-ONLY AT. "read-only (TeleMapper)" on
        # its own hid the one fact that mattered: a record that is read-only
        # at Terminated will not take a save at all. On 1/1 a person filled
        # correctly, the form read ng-valid, the right Save was pressed, all
        # three real routes sent nothing, and the record turned out to be
        # Terminated in Apex -- visible only under All Employees. Every
        # theory that fit that silence cost a live run to disprove. A
        # terminated record is not a bug to chase: Apex is refusing, as it
        # should.
        word = page.evaluate(r"""() => {
          const t = String(document.body.innerText || '');
          const m = t.match(/\b(Terminated|Active|Pending)\b/);
          return m ? m[1] : '';
        }""") or ""
        if word:
            log("    and the status it is held at is %s" % word)
            return "read-only (TeleMapper), %s" % word
        return "read-only (TeleMapper)"
    out = {}
    for _ in range(20):
        out = page.evaluate(r"""() => {
          const words = ['active', 'terminated', 'pending'];
          const txt = (e) => String(e.innerText || e.value || '').trim();
          // ANY control on the page whose whole label is one of the three.
          // Not a container search: the group is a container on one build and
          // bare labels on another, and the words are the stable part.
          const parts = [...document.querySelectorAll(
              'button, label, a, input[type=radio], input[type=button]')]
            .filter(e => words.includes(txt(e).toLowerCase()));
          if (parts.length < 2) return {found: false, seen: parts.length};
          const shape = parts.map(e => e.tagName.toLowerCase()
            + '[' + (e.type || '-') + '] "' + txt(e) + '"'
            + ' {' + (e.className || '') + '}').join(' ; ');
          const picked = (e) => {
            const c = (e.className || '') + ' '
                    + (e.getAttribute('aria-pressed') || '');
            return /(^|\s)(active|selected|checked)(\s|$)|true/i.test(c)
                   || (e.tagName === 'INPUT' && e.checked);
          };
          const before = parts.filter(picked).map(txt).join(',');
          const want = parts.find(e => txt(e).toLowerCase() === 'active');
          if (!want) return {found: false, shape: shape, seen: parts.length};
          const radio = want.tagName === 'INPUT' ? want
            : want.querySelector('input[type=radio], input[type=checkbox]');
          if (radio) { radio.checked = true;
            radio.dispatchEvent(new Event('change', {bubbles: true})); }
          want.click();
          const after = parts.filter(picked).map(txt).join(',');
          return {found: true, shape: shape, before: before, after: after};
        }""") or {}
        if out.get("found"):
            break
        page.wait_for_timeout(500)
    if not out.get("found"):
        why_read_only(page, log=log)
        log("    STATUS NOT SET -- the Active/Terminated/Pending buttons "
            "never appeared (%s control(s) seen in 10s)%s"
            % (out.get("seen", 0),
               (" | on the page: " + out["shape"]) if out.get("shape") else ""))
        return ""
    log("    Status: was %r, now %r" % (out.get("before") or "(none)",
                                        out.get("after") or "(none)"))
    if "active" not in str(out.get("after") or "").lower():
        log("    STATUS DID NOT TAKE -- the group reads %r. On the page: %s"
            % (out.get("after"), out.get("shape")))
    return str(out.get("after") or "")


def fill_employment(page, who, log=print) -> dict:
    """The employment record. Never presses Save.

    The dropdowns are set from HERE, by real click, because the engine's
    in-page clicks do nothing to them since the Beta rewrite. The engine then
    fills the plain text boxes, which it has never had trouble with.
    """
    pages = who.get("pages") or {}
    labels = pages.get("employment") or {}
    # FIRST, so this tab's own Save carries it out with everything else.
    status = set_status_active(page, log=log)
    # AND PUT THE HIRE DATE BACK, because pressing Active wipes it.
    hire = str(who.get("hire") or "").strip()
    if hire:
        put_hire_date_back(page, hire, log=log)
    picks = {k: v for k, v in labels.items()
             if k in ("Position", "Basis of Pay", "Pay Frequency",
                      "State Working In", "Department")}
    set_, miss = [], []
    if picks:
        got = set_dropdowns(page, picks, log=log)
        set_ += list(got.get("set") or [])
        miss += list(got.get("missed") or [])
    # Rate of Pay is a numeric widget and ignores a JS-set value the same way:
    # it read as filled and Apex refused the save for a missing rate.
    rate = labels.get("Rate of Pay")
    if rate:
        (set_ if type_into(page, "Rate of Pay", rate, log=log)
         else miss).append("Rate of Pay")
    # THE TEXT BOXES ONLY. The engine's in-page clicks cannot fill these
    # dropdowns on the Beta rewrite, and asking it about them afterwards gets
    # a false "missed" for all five -- the hidden ...ID is empty until Apex
    # writes it at submit. The display is what was checked above, by the code
    # that actually set them.
    text_only = dict(who)
    text_only["pages"] = dict(pages)
    text_only["pages"]["employment"] = {
        k: v for k, v in labels.items() if k not in picks and k != "Rate of Pay"}
    engine = page.evaluate(
        "async (p) => await window.__ansDoPage(p, 'employment')",
        text_only) or {}
    set_ += list(engine.get("done") or [])
    miss += list(engine.get("miss") or [])

    # RATE OF PAY IS CHECKED LAST, AFTER EVERYTHING ELSE HAS TOUCHED THE TAB.
    # It is a spinner, and a single stray arrow click moves it by 0.1 -- which
    # is how $10.10 reached a real payroll record for a $10.00 rate, twice
    # (2026-11-13). The cause is fixed, but this is the value nobody would see
    # was wrong, so it is read back once more at the end rather than trusted
    # from the moment it was typed.
    if rate:
        now = page.evaluate(
            r"""() => { const el = window.__ansFieldFor('Rate of Pay');
                 if (!el) return '';
                 const w = el.parentElement;
                 const vis = w ? [...w.querySelectorAll('input')]
                   .filter(i => i.type !== 'hidden') : [];
                 const box = vis.length ? vis[0] : el;
                 return String(box.value || box.getAttribute('title') || ''); }""")
        if not same_value(rate, now):
            log("    Rate of Pay DRIFTED to %r after the rest of the tab -- "
                "asked for %r" % (now, rate))
            if "Rate of Pay" in set_:
                set_.remove("Rate of Pay")
            if "Rate of Pay" not in miss:
                miss.append("Rate of Pay")
    # NOT in `missed`. save_tab refuses a tab that reports anything missed,
    # so putting Status there stopped the whole record saving when the button
    # was not found -- worse than the problem it was added for (2026-12-23).
    # It travels on its own key and eco_run holds the person back on it.
    if "active" in status.lower():
        set_.append("Status=Active")
    return {"set": set_, "missed": miss, "absent": [], "status": status}


def complete_person(page, who, apex_id, *, values=None, social=None,
                    save=None, log=print, tabs=None) -> dict:
    """Walk one person's three tabs, filling each. SAVING IS THE CALLER'S.

    `save` is called as save(tab, result) after each tab is filled and must
    return True to carry on. It gets that tab's result rather than having to
    wait for the return value, so a caller can report what Apex will refuse
    BEFORE the tab is saved.

    IT IS NOT OPTIONAL ANY MORE, AND HERE IS WHY. The first version filled
    all three tabs and left the saving to the end. Apex does not allow that:
    it raises a confirm() when a tab with unsaved typing is left, and the
    only way past is to accept it, which THROWS AWAY the fill (probe_dirty,
    2026-11-12). So each tab has to be saved before the next is opened, and
    `save` is where that happens -- by watching for the save with
    wait_for_save, or by pressing it, depending on the caller. Passing None
    fills the first tab and stops, because that is all that is possible
    without saving.

    Returns {tab: {"set", "missed", "absent", "saved"}} for the tabs it
    reached. A tab absent from the result was never filled, and `saved` says
    whether it actually went in -- "filled" and "saved" are different
    answers and this never conflates them.
    """
    values = values or who.get("_values") or {}
    # NEVER accept the unsaved-changes confirm: accepting it discards the
    # fill. Installed before the first tab is touched.
    rang = guard_unsaved(page, log=log)
    out = {}
    # `tabs` lets a caller walk a SUBSET. A brand-new record has just had its
    # employment tab saved on the create form, so re-opening it would be
    # typing over what was saved a second ago (Megan, 2026-11-24: "wouldn't
    # it be more time efficient on new adds to just do all 3 of their pages
    # at 1 time?").
    for tab, path, prove in (tabs or TABS):
        if not go_tab(page, apex_id, path, people=[who], log=log):
            log("  could not open the %s tab -- stopping." % tab)
            break
        log("  %s:" % tab)
        if prove is None:
            if not wait_for_field(page, "Position", people=[who], log=log):
                log("  the %s tab never finished loading -- nothing typed." % tab)
                break
        elif not wait_for_field_named(page, prove, people=[who], log=log):
            log("  the %s tab never finished loading -- nothing typed." % tab)
            break
        if tab.startswith("employment"):
            got = fill_employment(page, who, log=log)
        elif tab.startswith("user"):
            got = fill_profile(page, values, log=log)
        else:
            got = fill_tax(page, values, social, log=log)
        log("    set: %s" % (", ".join(got["set"]) or "nothing"))
        if got["missed"]:
            log("    NOT set: %s" % ", ".join(got["missed"]))
        if rang:
            log("    Apex asked about unsaved changes (%s) and was told to "
                "stay -- nothing was discarded." % ", ".join(rang))
            rang.clear()
        got["saved"] = False
        out[tab] = got
        if save is None:
            # Nothing may save, so nothing may move on: the next tab is
            # behind a confirm() that would discard this one.
            log("    (stopping here -- the next tab cannot be opened until "
                "this one is saved)")
            break
        # FILLED IS NOT SAVED. A run that timed out waiting for somebody
        # still printed "filled and saved" for that tab (2026-11-13) -- the
        # same mistake as calling an exit code a delivery, on a payroll
        # record. What happened is recorded, not assumed.
        got["saved"] = bool(save(tab, got))
        if not got["saved"]:
            break
    return out


# ------------------------------------------------------------ pressing Save
SAVE_WORDS = ("save", "submit", "update")


def find_save(page, belongs_to=None, log=None) -> str:
    """Mark the tab's own Save control. Returns what it says, or ''.

    `belongs_to` names a field we just filled. A tab can carry more than one
    form -- Tax & Bank Information carries the tax section and the bank
    section, each with its own Save -- and the first Save on the page is not
    necessarily the one that posts our work. Given a field, the Save inside
    THAT field's own form wins.

    2027-01-01, the run that made this necessary: on the tax tab all three
    real press routes sent nothing ("the click sent nothing", "the forced
    click sent nothing", "the Enter on the button sent nothing"), while the
    same three saved the other two tabs on the first click. The browser was
    happy with the form we asked about, the button was enabled and every box
    read ng-valid -- consistent with pressing a Save that had nothing to
    post, in a form we had not touched, and asking that same wrong form
    whether it was valid.
    """
    out = page.evaluate(
        """(a) => {
             const words = a.words, want = a.belongs_to;
             document.querySelectorAll('[data-ans-save]')
               .forEach(e => e.removeAttribute('data-ans-save'));
             const field = want ? [...document.querySelectorAll(
               'input, select, textarea')].find(
                 e => (e.name || e.id || '') === want) : null;
             const theirs = field && (field.form
                                      || field.closest('form'));
             const cands = [...document.querySelectorAll(
               'button, input[type=submit], a.btn')];
             const usable = cands.filter(e => {
               if (!e.offsetParent || e.disabled) return false;
               const t = ((e.innerText || e.value || '') + ' ' +
                          (e.getAttribute('aria-label') || ''))
                         .replace(/\\s+/g, ' ').trim().toLowerCase();
               return t.length < 24 && words.some(w => t === w || t.startsWith(w + ' '));
             });
             /* THE ONE IN OUR OWN FORM FIRST, then the page's first Save. */
             const mine = theirs
               ? usable.find(e => (e.form || e.closest('form')) === theirs)
               : null;
             const hit = mine || usable[0];
             const seen = usable.map(e => {
               const f = e.form || e.closest('form');
               return ((e.innerText || e.value || 'Save')
                        .replace(/\\s+/g, ' ').trim().slice(0, 18))
                      + (f === theirs ? ' [holds ' + want + ']' : '')
                      + (e === hit ? ' <- pressing this' : '');
             });
             if (!hit) return {said: '', seen: seen, matched: false};
             hit.setAttribute('data-ans-save', '1');
             return {said: ((hit.innerText || hit.value || 'Save')
                            .replace(/\\s+/g, ' ').trim().slice(0, 24)),
                     seen: seen, matched: !!mine,
                     forms: document.querySelectorAll('form').length}; }""",
        {"words": list(SAVE_WORDS), "belongs_to": belongs_to})
    if log and isinstance(out, dict):
        if (out.get("forms") or 0) > 1 or len(out.get("seen") or []) > 1:
            log("    %d form(s) here, Save controls: %s"
                % (out.get("forms") or 0, "; ".join(out.get("seen") or [])))
        if belongs_to and not out.get("matched"):
            log("    no Save inside %s's own form -- pressing the page's "
                "first one" % belongs_to)
    if isinstance(out, dict):
        return out.get("said") or ""
    return out or ""


def save_tab(page, apex_id, got=None, *, log=print, seconds: int = 60) -> bool:
    """Press Save on the tab that is on screen, and prove it went through.

    THE AUTOMATED HALF. The supervised run waits for a person to press this;
    an ICD machine has nobody to wait for, and Apex will not let a filled tab
    be left unsaved, so the code has to press it (Megan, 2026-11-12: "but we
    want this fully automated").

    IT REFUSES RATHER THAN SAVE SOMETHING WRONG. A tab with a required box
    nobody has a value for, or a box holding a value that is not the one we
    asked for, is not saved at all: Apex would refuse it anyway, and the one
    outcome that must never happen is a wrong number landing on a real
    payroll record.

    A save is only a save when the POST comes back, so this watches for it
    rather than trusting that the click looked fine.
    """
    got = got or {}
    # The view model this tab should end up holding, if the fill said so.
    model_values = dict(got.get("model") or {})
    if got.get("absent"):
        log("    NOT SAVED -- no value for: %s" % ", ".join(got["absent"]))
        return False
    if got.get("missed"):
        log("    NOT SAVED -- these did not take: %s" % ", ".join(got["missed"]))
        return False

    # WHICH SAVE IS OURS. `got` names the fields this tab just filled, so
    # the Save that belongs to them can be told from any other Save on the
    # page. A model-bound name is the best anchor: on the tax tab that is
    # MaritalStatus or StateToBeTaxedIn, which sit in the tax section's own
    # form, not the bank section's.
    mine = None
    if isinstance(got, dict):
        for source in (got.get("model") or {}, got.get("set") or []):
            for name in (source or []):
                if name and not str(name).endswith("_input"):
                    mine = str(name)
                    break
            if mine:
                break
    which = find_save(page, belongs_to=mine, log=log)
    if not which:
        log("    NOT SAVED -- no Save control on this tab")
        return False

    # WAIT FOR THE FORM TO BE VALID BEFORE PRESSING. Save is a plain
    # type=submit with no handler, so pressing it on a form Angular still
    # considers invalid does NOTHING AT ALL -- no error, no request, nothing
    # to see (probe_taxsave, 2026-11-15).
    #
    # And it is a RACE, not a wrong value: across four people the tax tab
    # saved on both runs where Rate of Pay typed cleanly first time, and
    # failed on both where it needed a retry -- the slow runs are the ones
    # that press too early.
    for _ in range(40):
        still = page.evaluate(
            r"""() => [...document.querySelectorAll(
                 'input.ng-invalid-required, select.ng-invalid-required,'
                 + ' .k-widget.ng-invalid-required')]
                 .filter(e => e.offsetParent || e.type === 'hidden').length""")
        if not still:
            break
        page.wait_for_timeout(250)
    else:
        names = page.evaluate(
            r"""() => [...document.querySelectorAll(
                 'input.ng-invalid-required, select.ng-invalid-required,'
                 + ' .k-widget.ng-invalid-required')]
                 .map(e => e.getAttribute('name') || e.getAttribute('ng-model')
                        || e.id || '?').slice(0, 6)""")
        log("    NOT SAVED -- Apex still wants: %s" % ", ".join(names or ["?"]))
        return False

    # AND THAT THE BOXES STILL HOLD WHAT WE PUT IN THEM. The loop above
    # waits for Angular to call the form valid, which is NOT the same as the
    # form being filled: on 1/1 one person reached this point with
    # MaritalStatus "4" and StateToBeTaxedIn "45" confirmed set and valid,
    # the one real Save pressed three ways -- and the read-back found all
    # five boxes EMPTY. Angular had redrawn the tab from its own model
    # between the fill and the press, and since our typing only ever reaches
    # the DOM (no window.angular, no jQuery, no Kendo: the page's JS context
    # is not ours), the redraw wiped it. The person who saved minutes earlier did so from an
    # identical state only because her record's load finished
    # BEFORE the fill rather than after it. That is the whole difference
    # between the two, and why this failure looked person-specific.
    #
    # So: press on a form that still reads filled, or put it back first.
    if model_values:
        for attempt in range(3):
            gone = page.evaluate(
                """(names) => names.filter(n => {
                     const e = [...document.querySelectorAll('input, select')]
                       .find(x => (x.getAttribute('name') || x.id || '') === n);
                     return e && !String(e.value || '').trim(); })""",
                sorted(model_values.keys()))
            if not gone:
                break
            log("    the form was wiped between the fill and the press: %s"
                % ", ".join(gone))
            for name in gone:
                v = model_values.get(name)
                if not v:
                    continue
                if (set_dropdown(page, name + "_input", v, log=log)
                        or set_dropdown(page, name, v, log=log)):
                    log("      %s: put back again" % name)
                    close_list(page)
            page.wait_for_timeout(600)
        else:
            log("    the form keeps being wiped -- pressing anyway, and the "
                "record read-back below is what decides")

    posted = []
    # EVERY NON-GET RESPONSE, matched or not. "nothing posted" has ended the
    # trail four times: it says no write of OURS landed, not whether the page
    # spoke at all. A press that sends nothing and a press whose write went
    # somewhere unexpected are different faults with different fixes, and
    # this is the line that tells them apart. Reported only on a failed save.
    heard: list = []
    want = "/employees/%s" % apex_id

    def _on(res):
        try:
            if (res.request.method or "GET").upper() == "GET":
                return
            url = res.url or ""
            if len(heard) < 14:
                heard.append("%s %s %s" % (
                    (res.request.method or "?").upper(), res.status,
                    url[:96]))
            if not (200 <= res.status < 400):
                return
            # THIS EMPLOYEE'S URL, OR ANY APEX WRITE. The tax tab posts
            # somewhere other than /employees/<id>, so watching only for that
            # reported a SAVED tab as "nothing was posted" -- Alexandria went
            # Active off a save this called a failure (2026-11-15). A false
            # negative is the safe direction, but it would make every tax tab
            # look broken.
            # THE API IS ON ITS OWN HOST. Apex's pages are served from
            # apex.herbjoyent.com but its writes go to apexapi.herbjoyent.com
            # -- and "apex.herbjoyent.com" is NOT a substring of that, so
            # every save on the tax tab was watched for on the wrong host and
            # reported "pressed Save and nothing was posted" on a tab that
            # had just been filled correctly (2026-12-15). Matching the
            # domain catches both.
            if want in url or "herbjoyent.com" in url:
                posted.append(res.status)
        except Exception:      # noqa: BLE001 -- mid-navigation
            pass

    # AND WHAT THE PAGE ITSELF SAYS WHILE IT IS PRESSED. "nothing posted"
    # has now ended the trail five times. A valid form whose model holds the
    # right values and still sends nothing means vm.onSubmit() did not finish
    # -- and a JS error there is silent: no dialog, no network, no trace in
    # the DOM. The 12/31 runs had the tax tab reading
    # MaritalStatus="4" [ng-valid] bound to vm.employeeBankInfo
    # .MaritalStatusID, the form [ng-valid], and Save sending NOTHING AT ALL.
    # Nothing in the page's own state can explain that; an exception can, so
    # this listens for one instead of guessing again.
    errs: list = []

    def _err(exc):
        try:
            if len(errs) < 6:
                errs.append(str(exc).replace("\n", " ")[:200])
        except Exception:      # noqa: BLE001 -- a listener never raises
            pass

    def _msg(m):
        try:
            if getattr(m, "type", "") in ("error", "warning") \
                    and len(errs) < 6:
                errs.append("console.%s: %s"
                            % (m.type, str(getattr(m, "text", ""))[:160]))
        except Exception:      # noqa: BLE001 -- a listener never raises
            pass

    page.on("response", _on)
    page.on("pageerror", _err)
    page.on("console", _msg)
    try:
        # ONE PRESS IS NOT A PRESS. Every route below is a real input event,
        # which is the only kind that works on this machine -- our JavaScript
        # runs outside the page's context there, so nothing scripted reaches
        # Angular. On .19 the tax tab read MaritalStatus "4" and
        # StateToBeTaxedIn "45", both ng-valid-required, the list was shut,
        # the button was enabled and nothing was thrown, and a single
        # force=True click still sent NOTHING AT ALL. force skips the
        # actionability checks, so it clicks a point whether or not the
        # button is really there to be clicked, and says nothing either way.
        # Megan's own press on the same record sent
        # PUT apexapi.herbjoyent.com/employees/bankinfo/<id> at once, so the
        # page is willing; this is about landing the press.
        #
        # So: the ordinary click first, which scrolls the button into view
        # and waits for it to be hittable, then the forced click, then the
        # keyboard on the button itself. Stops at the first one that makes
        # the page speak, and names it, so the next failure starts from
        # which routes were tried rather than from nothing.
        # WHAT THE BROWSER ITSELF THINKS OF THE FORM, before we press. The
        # tax tab's Save is a real submit button inside a form; the other two
        # tabs' buttons are click handlers, and both of those now save on the
        # ordinary click ("the page answered the click"). A submit button is
        # refused by the browser's own constraint validation without a word:
        # no request, no console error, nothing thrown -- exactly what the
        # tax tab does while every box we fill reads ng-valid. The field at
        # fault can be one we never touch and cannot see, so ask the form.
        try:
            bad = page.evaluate(
                """() => {
                     const b = document.querySelector('[data-ans-save]');
                     const f = b && (b.form || b.closest('form'));
                     if (!f) return null;
                     const ok = f.checkValidity();
                     const out = [...f.elements]
                       .filter(e => e.willValidate && !e.checkValidity())
                       .slice(0, 8)
                       .map(e => ((e.name || e.id || e.type) + ': '
                                  + (e.validationMessage || 'invalid')
                                  + (e.offsetParent ? '' : ' [not shown]')));
                     return {ok: ok, novalidate: f.noValidate, bad: out}; }""")
        except Exception:          # noqa: BLE001 -- a look never stops a save
            bad = None
        if bad and not bad.get("ok"):
            log("    the browser refuses this form: %s%s"
                % (", ".join(bad.get("bad") or ["(nothing named)"]),
                   "" if bad.get("novalidate") else
                   " -- and the form is not novalidate, so a submit button "
                   "is blocked silently"))
        elif bad:
            log("    the browser is happy with the form (novalidate=%s)"
                % bad.get("novalidate"))
        # AND WHAT ANGULAR THINKS, at the moment of the press. The browser's
        # own validation passing says nothing about Angular's: vm.onSubmit()
        # reads its form's validity and a handler that returns early is
        # silent -- no request, no error, nothing thrown, which is this tab's
        # exact signature while the other two save on the first click. This
        # reads the form's own ng- classes and every bound control's, the
        # SSN pair included, which no run has shown yet.
        try:
            ng = page.evaluate(
                """() => {
                     const b = document.querySelector('[data-ans-save]');
                     const f = b && (b.form || b.closest('form'));
                     if (!f) return null;
                     const cls = (e) => String(
                         (e && e.getAttribute && e.getAttribute('class')) || ''
                       ).split(/[ ]+/)
                        .filter(c => c.indexOf('ng-') === 0).join(' ');
                     const bad = [...f.elements]
                       .filter(e => (e.name || e.id)
                                    && /ng-invalid/.test(cls(e)))
                       .slice(0, 8)
                       .map(e => (e.name || e.id) + ' [' + cls(e) + ']');
                     return {form: cls(f), bad: bad,
                             fields: [...f.elements].length}; }""")
        except Exception as e:     # noqa: BLE001 -- a look never stops a save
            # BUT IT SAYS SO. On .3 this block printed nothing at all: not
            # the form, not a verdict, and the silence read exactly like a
            # clean result. A diagnostic that can fail without a word is the
            # same trap we are chasing in Apex itself.
            ng = None
            log("    could not read Angular's view of the form (%s: %s)"
                % (type(e).__name__, str(e).replace("\n", " ")[:120]))
        if ng is None:
            pass
        elif not ng:
            log("    Angular's view came back empty -- no form around the "
                "Save we marked")
        if ng:
            if ng.get("bad"):
                log("    ANGULAR IS UNHAPPY: %s" % "; ".join(ng["bad"]))
            log("    the form Angular sees: [%s] over %d control(s)"
                % (ng.get("form") or "(no ng- classes)", ng.get("fields") or 0))

        def _press_routes():
            yield ("click", lambda: page.click("[data-ans-save]",
                                               timeout=8000))
            yield ("forced click", lambda: page.click("[data-ans-save]",
                                                     timeout=8000,
                                                     force=True))

            def _keyboard():
                page.focus("[data-ans-save]")
                page.keyboard.press("Enter")
            yield ("Enter on the button", _keyboard)

        def _still_there() -> bool:
            """Is the button we marked still the page's Save?

            IT IS NOT ALWAYS. the second person reached the press in a state identical
            to the first's -- same single Save holding MaritalStatus, form
            ng-valid, every box set -- and all three routes sent nothing,
            where the first's opening click saved. Identical state, different
            outcome, so the cause is not state: Angular re-renders this tab
            as its fields change, and a marked button that has been replaced
            is a node outside the document. Clicking one does nothing at all,
            silently, and only sometimes -- which is this tab's whole history.
            """
            try:
                ok = page.evaluate(
                    """() => {
                         const b = document.querySelector('[data-ans-save]');
                         return !!(b && document.contains(b)
                                   && b.offsetParent && !b.disabled); }""")
            except Exception:      # noqa: BLE001
                return True        # never block a press on a failed look
            return bool(ok)

        log("    at the press, Angular's model holds: %s"
            % _model_truth(page))
        # LET THE TAB STOP MOVING FIRST. Two people reached this point in
        # states identical to the character -- same classes, same single
        # Save holding MaritalStatus, the browser happy with the form -- and
        # one saved on the opening click while the other's three routes all
        # sent nothing (two people, 1/1, same release, same code).
        # Identical state, different outcome, so the difference is not in
        # the state but in the timing: Angular re-renders this tab as its
        # fields change, and a click that lands mid-render hits a node on
        # its way out of the document, which does nothing at all and says
        # nothing. Waiting for the page to go quiet costs a second and
        # removes the race.
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:      # noqa: BLE001 -- a quiet page is a bonus
            pass
        page.wait_for_timeout(1200)
        # DO THE TWO SOCIAL BOXES AGREE? On a new record this tab wants
        # exactly four things -- the Social, its confirmation, Marital
        # Status and the tax state -- and the two pickers demonstrably
        # hold the right values at the press. That leaves the pair: if
        # Apex reads them as different its own handler stops before it
        # sends anything, which is this failure exactly. Lengths and
        # whether they match, never a digit of either.
        try:
            pair = page.evaluate(
                '() => {'
                '  const g = (n) => [...document.querySelectorAll("input")]'
                '    .find(e => (e.getAttribute("name") || e.id) === n);'
                '  const a = g("SSN"), b = g("ConfirmSSN");'
                '  if (!a || !b) return "one of the Social boxes is absent";'
                '  const av = String(a.value || ""), bv = String(b.value || "");'
                '  return "Social " + av.length + " characters, confirm " +'
                '    bv.length + ", " + (av === bv ? "the same" : "NOT THE SAME") +'
                '    (/ng-invalid/.test(a.className + b.className)'
                '      ? ", and Apex marks one of them invalid" : "");'
                '}')
            log("    %s" % pair)
        except Exception:      # noqa: BLE001 -- a look is never fatal
            pass
        # AND MARK THE SAVE AGAIN, NOW. The mark was put on a node before
        # the fields were filled; if the re-render replaced it, the routes
        # below click a node that is no longer the page's Save.
        again = find_save(page, belongs_to=mine, log=log)
        if not again:
            log("    the Save is not on the tab after it settled")
        # WHAT ACTUALLY HAPPENS WHEN WE CLICK. Three theories have each cost
        # a live run -- the pick, the model, the timing -- because "nothing
        # posted" is the same answer to three different questions: does the
        # click even land on the button, does a submit event follow it, and
        # does something cancel that submit. These listeners answer all
        # three at once. They only WATCH: nothing here presses anything, so
        # the routes below are still the real input they have to be.
        try:
            page.evaluate(
                """() => {
                     const b = document.querySelector('[data-ans-save]');
                     if (!b) return;
                     const f = b.form || b.closest('form');
                     window.__ansSeen = {click: 0, submit: 0, stopped: '',
                                         onTop: '', threw: ''};
                     // WHAT THE PAGE'S OWN SAVE THROWS. The click lands on
                     // the real Save and the form's submit fires, every
                     // route, every time -- so the page's handler runs and
                     // returns without posting. An error thrown inside it
                     // would do exactly that, and nothing else reports it.
                     window.addEventListener('error', (ev) => {
                       if (!window.__ansSeen.threw)
                         window.__ansSeen.threw = String(
                           (ev && ev.message) || 'an error with no message')
                           + ' @ ' + String((ev && ev.filename) || '?')
                             .split('/').pop() + ':' + String(
                               (ev && ev.lineno) || '?');
                     });
                     window.addEventListener('unhandledrejection', (ev) => {
                       if (!window.__ansSeen.threw)
                         window.__ansSeen.threw = 'a rejected promise: '
                           + String((ev && ev.reason && ev.reason.message)
                                    || (ev && ev.reason) || '?').slice(0, 120);
                     });
                     b.addEventListener('click', (e) => {
                       window.__ansSeen.click++;
                       const r = b.getBoundingClientRect();
                       const top = document.elementFromPoint(
                         r.left + r.width / 2, r.top + r.height / 2);
                       window.__ansSeen.onTop = top === b ? 'the Save itself'
                         : (top ? (top.tagName.toLowerCase() + '.'
                                   + String(top.className || '').slice(0, 40))
                                : 'nothing');
                     }, true);
                     if (f) f.addEventListener('submit', (e) => {
                       window.__ansSeen.submit++;
                       if (e.defaultPrevented)
                         window.__ansSeen.stopped = 'already prevented';
                     }, true);
                   }""")
        except Exception:      # noqa: BLE001 -- a watcher is never fatal
            pass
        for how, press in _press_routes():
            if posted:
                break
            if not _still_there():
                log("    the Save we marked is gone from the page -- "
                    "finding it again before the %s" % how)
                again = find_save(page, belongs_to=mine, log=log)
                if not again:
                    log("    and there is no Save on the tab now")
                    break
            try:
                press()
            except Exception as e:             # noqa: BLE001
                log("    %s: %s" % (how, type(e).__name__))
                continue
            for _ in range(max(1, (seconds * 2) // 3)):
                if posted:
                    break
                page.wait_for_timeout(500)
            if posted:
                log("    the page answered the %s" % how)
                break
            seen = {}
            try:
                seen = page.evaluate("() => window.__ansSeen || {}") or {}
            except Exception:  # noqa: BLE001
                seen = {}
            log("    the %s sent nothing -- the button saw %s click(s), the "
                "form saw %s submit(s)%s%s -- trying the next way in"
                % (how, seen.get("click", "?"), seen.get("submit", "?"),
                   (", on top of it: %s" % seen["onTop"])
                   if seen.get("onTop") else "",
                   (", %s" % seen["stopped"]) if seen.get("stopped") else "",
                   ))
            if seen.get("threw"):
                log("    the page's own Save threw: %s" % seen["threw"])
    except Exception as e:     # noqa: BLE001
        log("    NOT SAVED -- %r raised %s" % (which, type(e).__name__))
        return False
    finally:
        for what, fn in (("response", _on), ("pageerror", _err),
                         ("console", _msg)):
            try:
                page.remove_listener(what, fn)
            except Exception:  # noqa: BLE001
                pass
        if errs and not posted:
            log("    the page threw while Save was pressed: %s"
                % " | ".join(errs))

    if not posted:
        # NO REQUEST AT ALL MEANS ANGULAR BLOCKED THE SUBMIT. Save is a
        # plain type=submit with no handler, so an invalid form simply does
        # nothing -- no error, no post, nothing to see (probe_taxsave,
        # 2026-11-15). Saying "nothing was posted" left somebody with no
        # idea WHICH box Apex was unhappy about, so this asks.
        bad = page.evaluate(
            r"""() => [...document.querySelectorAll(
                 'input.ng-invalid, select.ng-invalid, .k-widget.ng-invalid')]
                 .map(e => e.getAttribute('name') || e.getAttribute('ng-model')
                        || e.id || e.className.split(' ')[0])
                 .filter(Boolean).slice(0, 8)""")
        if bad:
            log("    NOT SAVED -- Apex still wants: %s" % ", ".join(bad))
            return False
        # ASK THE RECORD, NOT THE WIRE. The tax tab's Save is a plain submit
        # on a form whose method is GET (read off Apex itself, 2026-12-15),
        # and a GET is skipped by the watcher above -- so a tab that saved
        # perfectly well was called "nothing was posted", reloaded, and the
        # person left on Pending. Watching the network is a guess about HOW
        # Apex saves; reading the record back is the thing itself.
        if _tab_reads_back_saved(page, log=log):
            log("    saved (read back from the record, no write seen)")
            return True
        # NAME THE CONTROL. Angular blocks its own submit silently, so
        # without this the log says only that nothing happened -- which is
        # what left this being diagnosed a day at a time.
        blockers = _angular_blockers(page)
        if blockers:
            log("    NOT SAVED -- Angular holds the submit: %s"
                % ", ".join(blockers))
            return False
        # SAY WHAT THE FORM IS, before giving up again. No write on the wire,
        # nothing marked invalid, no blocker, and the record reads empty --
        # four runs ended on exactly that and it names nothing anybody can
        # act on. The form's own method is the open question: this file
        # already records that the tax Save is a plain submit on a form whose
        # method is GET, and a GET submit cannot save anything, which would
        # mean the real control is another one.
        log("    the tax form, as the page has it: %s" % _describe_form(page))
        # AND TRY THE WAY ANGULAR LISTENS. An ng-submit fires on the form's
        # own submit event, which a click on a styled anchor never raises but
        # Return in a field does. Tried once, and only here, where the save
        # has already failed and the alternative is a person doing it by hand.
        # RETURN IS NOT TRIED ANY MORE. It has never once produced a save,
        # and 1/1 caught what it costs: the second person filled correctly, every
        # box ng-valid, and the line after "pressed Return in the form" was
        # "read back: 5 field(s), 5 empty, 5 invalid". It empties a form that
        # was right, exactly as Apex's own "Use the employee's address"
        # button did, and then the record reads blank to everything after it.
        # AND IF THE MODEL NEVER SAW IT, hand it over through Angular itself.
        # `vm.onSubmit()` reads the view model, not the boxes: values that
        # reached the screen and not the model are a save that turns back
        # with nothing to show, which is this tab's whole history. Tried once
        # and only here, with the record read back afterwards -- a save is
        # never called done on the strength of having written something.
        # THE RETRY NO LONGER TOUCHES THE FORM. All three steps that used to
        # live here are scripted, and our JavaScript runs outside the page's
        # context on that machine, so none of them can reach Angular: the
        # log says so in its own words, "no jQuery on the page, so there are
        # no Kendo widgets to set (kendo=False)" and "nothing written to the
        # view model (reached it, wrote nothing)". They were not merely
        # useless. The middle one clicked Apex's "Use the employee's
        # address ..." button, which rebuilds the form, so a retry emptied a
        # tab that had been filled correctly and then pressed Save on the
        # blank -- which is where "5 field(s), 5 empty, 5 invalid" came from
        # on .18, .19 and .20, long after the fill itself was right.
        # THE RECORD STILL DECIDES, not what we saw on the wire. A save is
        # never called done on the strength of having written something, and
        # never called failed without looking either.
        if _tab_reads_back_saved(page, log=log):
            log("    saved (the record reads back filled, though no write "
                "was seen going out)")
            return True
        log("    NOT SAVED -- pressed %r, nothing posted and the record "
            "still reads empty" % which)
        for line in heard:
            log("      the page did send: %s" % line)
        if not heard:
            log("      and the page sent NOTHING AT ALL while it was pressed "
                "-- not a rejected write, no write attempted")
        return False
    page.wait_for_timeout(1500)
    # AND APEX MUST NOT BE OBJECTING. A validation failure posts too, and a
    # run that calls that a save is the "green means delivered" mistake on a
    # payroll record.
    objects = page.evaluate(
        """() => [...document.querySelectorAll(
             '.validation-summary-errors, .field-validation-error, .alert-danger')]
             .map(e => (e.innerText || '').replace(/\\s+/g, ' ').trim())
             .filter(Boolean).slice(0, 4)""")
    if objects:
        log("    NOT SAVED -- Apex objects: %s" % "; ".join(objects))
        return False
    log("    saved (%r)" % which)
    return True


def _angular_blockers(page) -> list:
    """Which controls AngularJS itself considers invalid, by name.

    Apex's tabs are AngularJS forms (`ng-submit="vm.onSubmit()"`, read off
    the page 2026-12-15). Angular keeps its own validity, and a control it
    calls invalid stops the submit expression from ever running -- with no
    dialog, no error and no request, which is every "pressed Save and
    nothing was posted" in the log.

    Scanning CSS classes only sees what Angular chose to paint. Asking the
    form controller names the control and the rule it broke, which is what
    somebody needs to fix it.

    The model field is often a HIDDEN input beside the visible widget
    (MaritalStatus vs MaritalStatus_input), so the name reported here is the
    one Apex validates, not the one a person types in.
    """
    try:
        return page.evaluate(
            r"""() => {
                 if (!window.angular) return [];
                 const f = document.querySelector('form');
                 if (!f) return [];
                 const ctrl = window.angular.element(f).controller('form');
                 if (!ctrl || !ctrl.$error) return [];
                 const out = [];
                 for (const rule in ctrl.$error) {
                   const list = ctrl.$error[rule] || [];
                   for (const c of list) {
                     const n = (c && c.$name) ? c.$name : '?';
                     out.push(n + ' (' + rule + ')');
                   }
                 }
                 return out.slice(0, 8); }""") or []
    except Exception:          # noqa: BLE001
        return []


def _set_through_kendo(page, wanted: dict, log=print) -> bool:
    """Set each tax field through its own Kendo widget, Kendo's own API.

    WHY THE TYPED VALUE WAS NEVER SAVED. Every box on this tab filled and
    read back with both halves set, Save was pressed, and nothing posted --
    then the reload showed all five fields empty AND invalid. A form whose
    submit fires no request is a form Angular thinks is invalid, so the
    values had reached the DOM and never reached the model.

    They are Kendo widgets. The `<input name=MaritalStatus>` a fill writes is
    Kendo's own hidden input: Kendo keeps the value in its widget object and
    syncs the input FROM it, never the other way round. Writing the input
    tells neither Kendo nor the ng-model bound to it.

    `widget.value(x)` then `widget.trigger('change')` is Kendo's documented
    way to set one, and the change is what the ng-model binding listens for.
    That is the library's own API, not a faked event.

    Logs which widget each field turned out to be, so a run that still fails
    says what is actually on the page instead of leaving it to be guessed.
    """
    try:
        got = page.evaluate(
            r"""(want) => {
                 const jq = window.jQuery || window.$;
                 if (!jq) return {jquery: false, kendo: !!window.kendo};
                 const KINDS = ['kendoDropDownList', 'kendoComboBox',
                                'kendoAutoComplete', 'kendoNumericTextBox',
                                'kendoMaskedTextBox', 'kendoDatePicker'];
                 const found = [], set = [], missed = [];
                 /* THE WIDGET IS ON THE HIDDEN HALF, NOT THE ONE ON
                    SCREEN. Measured on a real Pending record, 2026-12-30:

                      MaritalStatus_input   visible, kendo widget: NONE
                      MaritalStatus         hidden,  kendoComboBox

                    TAX_PICKS names the display halves (`..._input`), because
                    those are what a person types into. Looking the widget up
                    under that exact name finds the box on screen, which
                    carries no widget at all -- so every run logged
                    "MaritalStatus_input:no-widget", set nothing, and the
                    later ng-model step skips MaritalStatus on purpose
                    (its model tail ends in `ID`). Marital Status and State
                    To Be Taxed In therefore stayed EMPTY on the tax page
                    while the run still reported the person as saved, and
                    Apex holds a record at Pending until that page is
                    complete -- which is why 24 people were added and never
                    went Active (Megan, 2026-12-30: "once all 3 pages are
                    fully complete they will go active").

                    So each key is tried as given and then as its partner
                    with `_input` stripped, and the first element that
                    actually carries a widget wins. */
                 const widgetFor = (key) => {
                   const names = [key];
                   if (/_input$/i.test(key))
                     names.push(key.replace(/_input$/i, ''));
                   else names.push(key + '_input');
                   const all = [...document.querySelectorAll('input, select')];
                   for (const n of names) {
                     const el = all.find(e => (e.name || e.id || '')
                                  .toLowerCase() === n.toLowerCase());
                     if (!el) continue;
                     const data = jq(el).data() || {};
                     const kind = KINDS.find(k => data[k]);
                     if (kind) return {el: el, data: data, kind: kind, as: n};
                   }
                   return null;
                 };
                 for (const key of Object.keys(want)) {
                   if (/ssn|social/i.test(key)) continue;
                   const hit = widgetFor(key);
                   if (!hit) { missed.push(key + ':no-widget'); continue; }
                   const el = hit.el, data = hit.data, kind = hit.kind;
                   found.push(key + '=' + kind.replace('kendo', '')
                              + (hit.as === key ? '' : ' (on ' + hit.as + ')'));
                   try {
                     const w = data[kind];
                     w.value(want[key]);
                     w.trigger('change');
                     set.push(key);
                   } catch (err) { missed.push(key + ':' + err.name); }
                 }
                 return {jquery: true, kendo: !!window.kendo,
                         found: found, set: set, missed: missed};
               }""", wanted)
    except Exception as e:      # noqa: BLE001 -- reported, never swallowed
        log("    could not reach the widgets: %s" % type(e).__name__)
        return False
    got = got or {}
    if not got.get("jquery"):
        log("    no jQuery on the page, so there are no Kendo widgets to "
            "set (kendo=%s)" % got.get("kendo"))
        return False
    if got.get("found"):
        log("    the widgets on this tab: %s" % ", ".join(got["found"]))
    if got.get("missed"):
        log("    not set through Kendo: %s" % ", ".join(got["missed"]))
    if got.get("set"):
        log("    set through Kendo's own API: %s" % ", ".join(got["set"]))
        return True
    return False


def _set_through_ng_model(page, wanted: dict, log=print) -> bool:
    """DO NOT CALL THIS. Kept for what it found out, not for what it does.

    NOTHING CALLS IT as of 2026-12-28, and nothing should. Writing the view
    model by hand is what STOPS an Apex form saving: the tax tab proved it
    (see `_use_the_employees_state`'s caller, 2026-12-23, where removing this
    step is what made the PUT come back 200) and the create form had the same
    disease for a week. Fill the display halves with real keystrokes, let
    Apex's own widget resolve each one, and leave its plumbing alone.

    What is worth keeping is below: it is the run that discovered
    `window.angular` is not on these pages at all, which is why every scope
    route returns nothing and why the ng-model attribute is the only honest
    way to find out what a control is bound to. `tax_bindings` does that
    reading, and reading is safe.

    Set each value on the element that carries its ng-model.

    THE WAY IN, now that the page has been read instead of guessed at.
    Four runs reported "nothing written to the view model"; the 12/21 run
    finally showed why -- `window.angular` IS NOT ON THIS PAGE. Every scope
    route (element.scope(), the injector, $rootScope, $apply) returns from
    its first line with nothing, and no amount of walking fixes a global
    that does not exist.

    What IS on the page is each control's ng-model attribute, which names
    the exact property `vm.onSubmit()` reads:

        MaritalStatus    -> vm.employeeBankInfo.MaritalStatusID
        ClaimDependants  -> vm.employeeBankInfo.ClaimDependants
        StateToBeTaxedIn -> vm.stateTaxedInFiller

    So the values go onto those elements and ngModel's own listener carries
    them into the model. Three things make that work where typing did not:

      * the match is by ng-model TAIL as well as by name, because the box
        we type into is the display half (`MaritalStatus_input`, reported
        as "(no ng-model)") and its partner is the one that is bound.
      * a <select> is set by its OPTION, picked on the option's text, so
        "Head of household" becomes the ID Apex stores without anybody
        hardcoding an ID.
      * an <input> is set through the NATIVE value setter before the event
        is dispatched. Assigning .value directly leaves Angular's own
        cached $viewValue in place and the write is discarded on the next
        digest -- the thing that makes a filled box read back empty.

    Never touches, reads or returns anything matching ssn or social.
    """
    if not wanted:
        return False
    try:
        done = page.evaluate(
            """(want) => {
                 const tail = (m) => String(m || '').split('.').pop();
                 const all = [...document.querySelectorAll('input, select')];
                 const findEl = (k) => {
                   const key = k.toLowerCase();
                   /* by name or id first */
                   let el = all.find(e => (e.name || e.id || '').toLowerCase()
                                            === key);
                   if (el && (el.getAttribute('ng-model')
                           || el.getAttribute('data-ng-model'))) return el;
                   /* then by the TAIL of the ng-model, so ClaimDependants
                      finds vm.employeeBankInfo.ClaimDependants and
                      MaritalStatus finds ...MaritalStatusID */
                   const bound = all.filter(e => e.getAttribute('ng-model')
                                              || e.getAttribute('data-ng-model'));
                   el = bound.find(e => tail(e.getAttribute('ng-model')
                            || e.getAttribute('data-ng-model')).toLowerCase()
                            === key);
                   if (el) return el;
                   el = bound.find(e => {
                     const t = tail(e.getAttribute('ng-model')
                            || e.getAttribute('data-ng-model')).toLowerCase();
                     return t === key + 'id' || t.replace(/id$/, '') === key;
                   });
                   if (el) return el;
                   /* last, the element whose own name is the display half's
                      partner: MaritalStatus_input -> MaritalStatus */
                   return bound.find(e => (e.name || e.id || '').toLowerCase()
                                            === key.replace(/_input$/, ''));
                 };
                 const fire = (el, names) => {
                   for (const n of names)
                     el.dispatchEvent(new Event(n, {bubbles: true}));
                 };
                 const set = [], missed = [], shapes = [];
                 for (const k of Object.keys(want)) {
                   if (/ssn|social/i.test(k)) continue;
                   const el = findEl(k);
                   if (!el) { missed.push(k + ':no bound control'); continue; }
                   const model = el.getAttribute('ng-model')
                              || el.getAttribute('data-ng-model') || '';
                   const want_s = String(want[k]).trim();
                   shapes.push(k + ' = <' + el.tagName.toLowerCase()
                     + (el.type ? ' ' + el.type : '')
                     + (el.tagName === 'SELECT'
                        ? ' ' + el.options.length + ' options' : '')
                     + '> ' + model);
                   /* AN ID FIELD TAKES THE ID, NEVER THE LABEL. This step
                      was written for a <select>, where picking the option by
                      its text yields the ID Apex stores. MaritalStatus is an
                      <input> bound to ...MaritalStatusID, so the same code
                      typed "Head of household" into the field that holds a
                      number -- undoing the ID the display half had already
                      resolved, and the save posted nothing at all. The
                      display half (MaritalStatus_input) is filled earlier and
                      Apex's own widget writes the ID; leave it alone. */
                   if (el.tagName === 'INPUT'
                       && /id$/i.test(tail(model))
                       && !/^[0-9]+$/.test(want_s)) {
                     set.push(k + ':left as Apex set it (an ID field)');
                     continue;
                   }
                   if (el.tagName === 'SELECT') {
                     const opt = [...el.options].find(o =>
                       (o.text || '').trim().toLowerCase()
                         === want_s.toLowerCase())
                       || [...el.options].find(o =>
                       (o.text || '').trim().toLowerCase()
                         .startsWith(want_s.toLowerCase()));
                     if (!opt) {
                       missed.push(k + ':no option "' + want_s + '"');
                       continue;
                     }
                     el.value = opt.value;
                     el.selectedIndex = opt.index;
                     fire(el, ['input', 'change']);
                     set.push(k + '=' + (opt.text || '').trim());
                     continue;
                   }
                   /* NATIVE SETTER, then the event. Assigning .value on its
                      own leaves ngModel's cached $viewValue untouched and
                      the next digest paints the old one back. */
                   const proto = el instanceof HTMLTextAreaElement
                     ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                   const d = Object.getOwnPropertyDescriptor(proto, 'value');
                   if (d && d.set) { d.set.call(el, want_s); }
                   else { el.value = want_s; }
                   fire(el, ['input', 'change', 'blur']);
                   set.push(k);
                 }
                 return {set: set, missed: missed, shapes: shapes,
                         angular: typeof window.angular}; }""",
            dict(wanted)) or {}
    except Exception as e:     # noqa: BLE001 -- mid-navigation
        log("    could not set the bound controls (%s)" % type(e).__name__)
        return False
    done = done if isinstance(done, dict) else {}
    for sh in (done.get("shapes") or []):
        log("      %s" % sh)
    missed = list(done.get("missed") or [])
    if missed:
        log("    not set on its bound control: %s" % ", ".join(
            str(m) for m in missed))
    wrote = list(done.get("set") or [])
    if not wrote:
        log("    nothing set on a bound control (window.angular is %s)"
            % (done.get("angular") or "undefined"))
        return False
    log("    set on the page's own bound controls: %s" % ", ".join(
        str(w) for w in wrote))
    return True


def _did_angular_see_it(page, wanted: dict, log=print) -> dict:
    """Read back what Angular thinks, right after the write. Never acts.

    THE ONE THING FOUR RUNS NEVER MEASURED. The write now reports success
    for all three controls and the record still reads back empty, so the
    question is no longer "did we write" but "did Angular hear it". There
    are exactly two ways to be here and they need opposite fixes:

      * Angular never saw the event -- the control keeps ng-pristine and
        stays ng-invalid. Then the event is wrong for this build (a
        bundled Angular with no window.angular may bind updateOn: blur, or
        listen on change alone) and the answer is the event, not the value.
      * Angular saw it and Save threw it away -- the control goes ng-dirty
        and ng-valid, and the record still comes back empty. Then the
        write is fine and something re-renders over it, which is a
        sequencing problem and nothing to do with how we set values.

    The classes say which, in one line, on the run that happens anyway.
    """
    try:
        got = page.evaluate(
            """(want) => {
                 const out = [];
                 const all = [...document.querySelectorAll('input, select')];
                 for (const k of Object.keys(want)) {
                   const el = all.find(e => (e.name || e.id || '').toLowerCase()
                                              === k.toLowerCase());
                   if (!el) { out.push(k + ': no such control'); continue; }
                   const cls = (el.className || '').split(/\\s+/)
                     .filter(c => /^ng-/.test(c)).join(' ');
                   /* A SOCIAL IS NEVER READ. Only whether the box holds
                      something, and what Angular makes of it. */
                   const secret = /ssn|social/i.test(k);
                   const shown = secret
                     ? (el.value ? '(holds ' + String(el.value).length
                                   + ' characters)' : '(empty)')
                     : JSON.stringify(String(el.value || '').slice(0, 24));
                   out.push(k + ': ' + shown + ' [' + (cls || 'no ng- class')
                            + ']');
                 }
                 const f = document.querySelector('form');
                 const fcls = f ? (f.className || '').split(/\\s+/)
                   .filter(c => /^ng-/.test(c)).join(' ') : '';
                 return {fields: out, form: fcls}; }""", dict(wanted)) or {}
    except Exception as e:     # noqa: BLE001 -- mid-navigation
        log("    could not read back what Angular thinks (%s)"
            % type(e).__name__)
        return {}
    for line in (got.get("fields") or []):
        log("      %s" % line)
    if got.get("form"):
        log("      the form itself is [%s]" % got["form"])
    return got


def _use_the_employees_state(page, log=print) -> bool:
    """Click Apex's own "Use the employee's ..." button for the tax state.

    StateToBeTaxedIn binds to `vm.stateTaxedInFiller`, not to the record,
    and the page carries a button whose ng-click copies the employee's own
    state into it. A real click on Apex's own control beats writing the
    property: it is the path the page was built for, and the profile tab
    has already saved the state it copies from.
    """
    try:
        hit = page.evaluate(
            """() => {
                 const b = [...document.querySelectorAll(
                     'a, button, input[type=button]')].find(e => {
                   const t = (e.innerText || e.value || '').trim();
                   const c = e.getAttribute('ng-click') || '';
                   return /use the employee/i.test(t)
                       || /stateTaxedInFiller\\s*=/.test(c);
                 });
                 if (!b) return '';
                 b.click();
                 return (b.innerText || b.value || 'the button').trim()
                          .slice(0, 60); }""")
    except Exception:          # noqa: BLE001
        return False
    if hit:
        page.wait_for_timeout(600)
        log("    clicked Apex's own %r to fill the taxed-in state" % hit)
        return True
    return False


def _set_through_angular(page, wanted: dict, log=print) -> bool:
    """Put the values into the view model through Angular's own $apply.

    THE LAST RESORT ON THIS TAB, and only after a Save has already posted
    nothing. Everything else here is a real click or a real keystroke,
    because the Beta rewrite ignores events JavaScript makes -- but this is
    not a faked event. `scope.$apply` is Angular's own API: the digest runs
    for real, `vm.onSubmit()` reads what it sets, and the page is left in a
    state it put itself into.

    Narrow on purpose:
      * only keys the model ALREADY HAS are written. A key the record does
        not carry is not invented here.
      * nothing matching ssn or social is touched, read or returned. Those
        boxes are typed by hand upstream and never pass through this.
      * it returns what it actually set, so a log can say so, and the save
        is still judged by reading the record back afterwards.
    """
    if not wanted:
        return False
    try:
        done = page.evaluate(
            """(want) => {
                 const f = document.querySelector('form');
                 const ng = window.angular;
                 if (!f || !ng) return [];
                 /* THE SCOPE, ON A BUILD WITH DEBUG INFO OFF. Apex runs
                    AngularJS the way production AngularJS ships it --
                    $compileProvider.debugInfoEnabled(false) -- and on such a
                    build angular.element(el).scope() returns UNDEFINED. That
                    is the whole of "model[(no scope)]": not a missing
                    framework, a switched-off convenience.
                    The injector is still reachable (jqLite keeps it on the
                    app root), so $rootScope is too, and the controller that
                    owns the record is found by walking the scope tree for
                    the one holding employeeBankInfo. */
                 const findScope = (f) => {
                   if (!ng) return null;
                   let sc = null;
                   try { sc = ng.element(f).scope() || null; } catch (e) { sc = null; }
                   if (sc) return sc;
                   let root = null;
                   for (const el of [f, document.body, document.documentElement]) {
                     try {
                       const inj = ng.element(el).injector();
                       if (inj) { root = inj.get('$rootScope'); break; }
                     } catch (e) { /* try the next one */ }
                   }
                   if (!root) return null;
                   const seen = [];
                   const walk = (n, d) => {
                     if (!n || d > 40) return;
                     seen.push(n);
                     walk(n.$$childHead, d + 1);
                     walk(n.$$nextSibling, d + 1);
                   };
                   walk(root, 0);
                   const owner = seen.find(n => n && n.vm
                       && Object.prototype.hasOwnProperty.call(n.vm,
                            'employeeBankInfo'));
                   return owner || seen.find(n => n && n.vm) || root;
                 };
                 const sc = findScope(f);
                 const vm = sc && (sc.vm || (sc.$parent && sc.$parent.vm));
                 /* THE PAGE SAYS WHERE EACH VALUE GOES. Guessing the
                    object was the mistake: the writer looked for
                    vm.employeeBankInfo, and if the tax fields bind to some
                    other object -- vm.employeeTaxInfo, vm.taxInfo, anything
                    -- it wrote nothing and said the model had none of those
                    fields. An input's ng-model is a plain HTML attribute, so
                    it survives debugInfoEnabled(false) and names the exact
                    path Save reads. Set THAT, not a guess. */
                 const paths = {};
                 for (const k of Object.keys(want)) {
                   if (/ssn|social/i.test(k)) continue;
                   const el = [...document.querySelectorAll('input, select')]
                     .find(e => (e.name || e.id || '').toLowerCase()
                                  === k.toLowerCase());
                   const m = el && (el.getAttribute('ng-model')
                                 || el.getAttribute('data-ng-model'));
                   if (m) paths[k] = m;
                 }
                 const bi = vm && (vm.employeeBankInfo || vm.employee);
                 if (!bi && !Object.keys(paths).length)
                   return {set: [], absent: [], had: [], paths: paths,
                   why: (!sc ? 'no scope, even through the injector'
                         : !vm ? 'a scope, but no vm on it'
                         : 'a vm, but no employeeBankInfo or employee')};
                 const set = [], absent = [];
                 const had = bi ? Object.keys(bi).filter(
                   k => !/ssn|social/i.test(k)).slice(0, 18) : [];
                 /* Walk a dotted path from the scope and set its last part.
                    `vm.employeeTaxInfo.MaritalStatus` on a scope whose vm
                    has no employeeTaxInfo yet gets the object made, because
                    a blank record is exactly the case being filled. */
                 const setPath = (expr, val) => {
                   const parts = String(expr).split('.');
                   let node = sc;
                   for (let i = 0; i < parts.length - 1; i++) {
                     const key = parts[i];
                     if (node[key] === null || node[key] === undefined)
                       node[key] = {};
                     node = node[key];
                     if (typeof node !== 'object') return false;
                   }
                   node[parts[parts.length - 1]] = val;
                   return true;
                 };
                 sc.$apply(() => {
                   for (const k of Object.keys(want)) {
                     if (/ssn|social/i.test(k)) continue;
                     /* NEVER INVENT A FIELD -- but a blank record does
                        not hold the key yet, and the form plainly has the
                        control for it. The page's own input is the proof,
                        not the state of an empty object. */
                     /* The page's own ng-model first -- it names the
                        exact property Save reads. */
                     if (paths[k]) {
                       if (setPath(paths[k], want[k])) { set.push(k); }
                       else { absent.push(k + ':path-blocked'); }
                       continue;
                     }
                     /* NEVER INVENT A FIELD -- but a blank record does
                        not hold the key yet, and the form plainly has the
                        control for it. The page's own input is the proof,
                        not the state of an empty object. */
                     if (!bi) { absent.push(k + ':no-record'); continue; }
                     if (!(k in bi) && !document.querySelector(
                           '[name="' + k + '"]')) { absent.push(k); continue; }
                     bi[k] = want[k];
                     set.push(k);
                   }
                 });
                 return {set: set, absent: absent, had: had,
                         paths: paths, why: ''}; }""", dict(wanted)) or {}
    except Exception as e:     # noqa: BLE001 -- no Angular, or mid-navigation
        log("    could not reach the view model (%s)" % type(e).__name__)
        return False
    done = done or {}
    wrote = list(done.get("set") or [])
    if not wrote:
        log("    nothing written to the view model (%s). The record held: "
            "%s; no control on the page for: %s"
            % (done.get("why") or "reached it, wrote nothing",
               ", ".join(str(x) for x in (done.get("had") or []))
               or "(nothing readable)",
               ", ".join(str(x) for x in (done.get("absent") or []))
               or "(none)"))
        return False
    paths = done.get("paths") or {}
    if paths:
        log("    the page binds these to: %s"
            % ", ".join("%s -> %s" % (k, v) for k, v in sorted(paths.items())))
    log("    put %s into the view model through Angular's own $apply"
        % ", ".join(sorted(wrote)))
    return True


def tax_bindings(page, log=print) -> dict:
    """What each tax control is bound to, read straight off the page.

    An ng-model is a plain HTML attribute: it survives
    debugInfoEnabled(false), needs no scope, no jQuery and no guessing, and
    it names the exact property `vm.onSubmit()` reads. Logged on every run,
    whether or not anything failed, so the next failure never has to be
    guessed at again.
    """
    try:
        got = page.evaluate(
            r"""() => {
                 const out = ['window.angular is ' + typeof window.angular];
                 for (const e of document.querySelectorAll('input, select')) {
                   const nm = e.name || e.id || '';
                   if (!nm || /ssn|social/i.test(nm)) continue;
                   const m = e.getAttribute('ng-model')
                          || e.getAttribute('data-ng-model') || '';
                   const shape = e.tagName.toLowerCase()
                     + (e.tagName === 'SELECT'
                        ? '[' + e.options.length + ' options]'
                        : e.type ? '[' + e.type + ']' : '');
                   out.push(nm + ' (' + shape + ')'
                     + (m ? ' -> ' + m : ' -> (no ng-model)'));
                 }
                 return out.slice(0, 26); }""")
    except Exception:      # noqa: BLE001 -- mid-navigation
        return {}
    if got:
        log("    this tab's controls bind to: %s" % "; ".join(got))
    return {"bindings": list(got or [])}


def _describe_form(page) -> str:
    """What the form on this tab actually is: method, action, its controls.

    Read, never acted on. Four tax runs ended with no write on the wire,
    nothing invalid and no blocker -- a state that names nothing. This says
    whether the form is a GET (which cannot save), and what else on it could
    be the real Save.
    """
    try:
        return str(page.evaluate(
            r"""() => {
                 const f = document.querySelector('form');
                 if (!f) return 'no form on the page';
                 const ctl = [...f.querySelectorAll(
                     'button, input[type=submit], a[ng-click], [ng-click]')]
                   .filter(e => e.offsetParent)
                   .slice(0, 6)
                   .map(e => (e.tagName || '?').toLowerCase()
                        + (e.type ? '[' + e.type + ']' : '')
                        + ' ' + JSON.stringify(
                            String(e.innerText || e.value || '').trim()
                              .slice(0, 18))
                        + (e.getAttribute('ng-click')
                             ? ' ng-click=' + e.getAttribute('ng-click')
                                 .slice(0, 30) : ''));
                 /* AND THE MODEL ITSELF. The form is a real Angular form
                    -- ng-submit=vm.onSubmit() on a button[type=submit] --
                    so a Save that posts nothing means vm.onSubmit turned
                    back, and the only thing that can tell us why is the view
                    model. The boxes read right and the record saves nothing:
                    this says whether Angular ever saw the values.

                    NOTHING ABOUT A SOCIAL. Every key matching ssn or social
                    is dropped before anything is returned -- the value never
                    leaves the page, not even as a length. */
                 let model = '(no scope)';
                 try {
                   const ng = window.angular;
                 /* THE SCOPE, ON A BUILD WITH DEBUG INFO OFF. Apex runs
                    AngularJS the way production AngularJS ships it --
                    $compileProvider.debugInfoEnabled(false) -- and on such a
                    build angular.element(el).scope() returns UNDEFINED. That
                    is the whole of "model[(no scope)]": not a missing
                    framework, a switched-off convenience.
                    The injector is still reachable (jqLite keeps it on the
                    app root), so $rootScope is too, and the controller that
                    owns the record is found by walking the scope tree for
                    the one holding employeeBankInfo. */
                 const findScope = (f) => {
                   if (!ng) return null;
                   let sc = null;
                   try { sc = ng.element(f).scope() || null; } catch (e) { sc = null; }
                   if (sc) return sc;
                   let root = null;
                   for (const el of [f, document.body, document.documentElement]) {
                     try {
                       const inj = ng.element(el).injector();
                       if (inj) { root = inj.get('$rootScope'); break; }
                     } catch (e) { /* try the next one */ }
                   }
                   if (!root) return null;
                   const seen = [];
                   const walk = (n, d) => {
                     if (!n || d > 40) return;
                     seen.push(n);
                     walk(n.$$childHead, d + 1);
                     walk(n.$$nextSibling, d + 1);
                   };
                   walk(root, 0);
                   const owner = seen.find(n => n && n.vm
                       && Object.prototype.hasOwnProperty.call(n.vm,
                            'employeeBankInfo'));
                   return owner || seen.find(n => n && n.vm) || root;
                 };
                   const sc = findScope(f);
                   const vm = sc && (sc.vm || sc.$parent && sc.$parent.vm);
                   const bi = vm && (vm.employeeBankInfo || vm.employee);
                   if (bi) {
                     model = Object.keys(bi)
                       .filter(k => !/ssn|social/i.test(k))
                       .slice(0, 14)
                       .map(k => k + '=' + JSON.stringify(
                              String(bi[k] === null || bi[k] === undefined
                                     ? '' : bi[k]).slice(0, 14)))
                       .join(' ');
                   } else if (vm) {
                     model = 'vm has no employeeBankInfo; keys: '
                           + Object.keys(vm).slice(0, 10).join(',');
                   }
                 } catch (err) { model = '(scope read raised)'; }
                 return 'model[' + model + '] '
                      + 'method=' + (f.getAttribute('method') || '(none)')
                      + ' action=' + String(f.getAttribute('action') || '(none)')
                          .slice(0, 40)
                      + ' ng-submit=' + (f.getAttribute('ng-submit') || '(none)')
                      + ' | ' + (ctl.join(' ; ') || 'no visible controls'); }"""))
    except Exception:      # noqa: BLE001 -- mid-navigation
        return "(could not be read)"


def _submit_by_return(page, log=print) -> bool:
    """Press Return in a field on the form, to raise its own submit event.

    An `ng-submit` listens for the form's submit event. A click on a styled
    anchor never raises one; Return in a text field does. This is the same
    rule as everywhere else here -- the Beta rewrite answers real input and
    ignores what JavaScript makes.
    """
    try:
        found = page.evaluate(
            """() => {
                 document.querySelectorAll('[data-ans-ret]')
                   .forEach(e => e.removeAttribute('data-ans-ret'));
                 const f = document.querySelector('form');
                 if (!f) return false;
                 const e = [...f.querySelectorAll(
                     'input[type=text], input:not([type])')]
                   .find(x => x.offsetParent
                           && !/ssn|social/i.test(x.name || x.id || ''));
                 if (!e) return false;
                 e.setAttribute('data-ans-ret', '1');
                 return true; }""")
        if not found:
            return False
        page.click("[data-ans-ret]", timeout=2500)
        page.keyboard.press("Enter")
        page.wait_for_timeout(800)
        log("    pressed Return in the form, to raise its own submit event")
        return True
    except Exception:      # noqa: BLE001 -- not typable, or mid-navigation
        return False


def _tab_reads_back_saved(page, log=print) -> bool:
    """Reload the tab and see whether what was typed is actually on it.

    The one check that does not depend on knowing how Apex saves. A field
    that comes back holding a value was written; one that comes back empty,
    or that Apex marks invalid, was not. Nothing about a Social is read,
    returned or logged -- only whether its box is empty.
    """
    try:
        _LEAVING_ON_PURPOSE.add(id(page))
        page.reload(wait_until="domcontentloaded", timeout=30000)
        # WAIT FOR THE RECORD, NOT A STOPWATCH. The tax form is
        # <form ng-if="vm.employeeBankInfo">, so until Angular has fetched
        # the record there is no form on the page at all -- and a read taken
        # then finds zero fields and calls a perfectly saved tab empty.
        # A fixed 2.5s pause was losing that race (2026-12-16).
        try:
            page.wait_for_selector(
                "[name=MaritalStatus], [name=StateToBeTaxedIn],"
                " [name=ClaimDependants]",
                state="attached", timeout=20000)
        except Exception:      # noqa: BLE001 -- reported by seen == 0 below
            pass
        page.wait_for_timeout(1200)
        state = page.evaluate(
            r"""() => {
                 /* A SOCIAL IS WRITE-ONLY. Apex never sends a stored one
                    back to the page: on a record that HAS saved, the SSN and
                    ConfirmSSN boxes are empty and no longer required
                    (ng-required="!vm.employeeBankInfo.CurrentSSN", read off
                    a saved record, 2026-12-15). Counting them made every
                    saved tax tab look unsaved. The fields that do read back
                    are the model ones -- MaritalStatus, ClaimDependants,
                    StateToBeTaxedIn -- and those are what is checked. */
                 const req = [...document.querySelectorAll('input, select')]
                   .filter(e => !/ssn|social/i.test(e.name || e.id || ''))
                   .filter(e => e.offsetParent || /^(MaritalStatus|ClaimDependants|StateToBeTaxedIn)$/.test(e.name || ''))
                   .filter(e => e.required
                       || /ng-invalid-required/.test(e.className || '')
                       || /^(MaritalStatus|ClaimDependants|StateToBeTaxedIn)$/.test(e.name || ''));
                 let empty = 0, bad = 0;
                 /* NAME THEM. A bare count of "5 empty, 5 invalid" is what
                    made the tax tab take three days: it says the save did not
                    land but not which box Apex is still waiting on, and the
                    answer decides whether this is a Kendo pair that never
                    committed, a value we never typed, or a box that is empty
                    BY DESIGN on a saved record. */
                 const who = [];
                 for (const e of req) {
                   const n = e.name || e.id || '(unnamed)';
                   const v = String(e.value || '').trim();
                   if (!v) { empty++; who.push(n + '=empty'); }
                   if (/ng-invalid/.test(e.className || '')) {
                     bad++;
                     if (v) who.push(n + '=invalid(' + v.slice(0, 18) + ')');
                   }
                 }
                 const errs = [...document.querySelectorAll(
                     '.field-validation-error, .validation-summary-errors,'
                     + ' .alert-danger')]
                   .map(e => (e.innerText || '').trim()).filter(Boolean);
                 return {empty: empty, bad: bad, errs: errs.length,
                         seen: req.length, who: who.slice(0, 12),
                         msgs: errs.slice(0, 3)}; }""")
    except Exception as e:     # noqa: BLE001
        log("    (could not read the tab back: %s)" % type(e).__name__)
        return False
    finally:
        _LEAVING_ON_PURPOSE.discard(id(page))
    if not isinstance(state, dict) or not state.get("seen"):
        # SAY SO. A silent False here is indistinguishable from a genuine
        # empty record, which is what made this take a day of runs.
        log("    (read the tab back and found no form on it -- "
            "the record had not loaded)")
        return False
    ok = (state["empty"] == 0 and state["bad"] == 0
          and state["errs"] == 0)
    log("    (read back: %d field(s), %d empty, %d invalid, %d error(s))"
        % (state["seen"], state["empty"], state["bad"], state["errs"]))
    if not ok:
        for line in (state.get("who") or []):
            log("      still wanting: %s" % line)
        for line in (state.get("msgs") or []):
            log("      Apex says: %s" % str(line)[:110])
    return ok


# ------------------------------------------------- searching the roster
ROSTER_TABS = ("Pending", "All Employees")


def _roster_rows(page) -> int:
    try:
        return int(page.evaluate(
            "() => (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr').length"))
    except Exception:      # noqa: BLE001
        return 0


def open_roster_tab(page, label: str, log=print,
                    _back_on_roster: bool = False) -> bool:
    """Click one of the roster's own tabs, for real.

    The engine clicks these from inside the page, and this rewrite ignores
    events JavaScript makes -- the same finding as the dropdowns. From out
    here the click is trusted.
    """
    # MARK IT IN JS, THEN CLICK THE MARK. Playwright's :text-is() would not
    # click these tabs in any shape -- a/li/[role=tab] all timed out, and a
    # selector naming two of them is refused as ambiguous anyway
    # (2026-11-15). Finding the element by its own text and clicking the mark
    # is what every other control in this file does, and it sidesteps
    # selector-text semantics entirely.
    found = page.evaluate(
        r"""(want) => {
             document.querySelectorAll('[data-ans-tabmark]')
               .forEach(e => e.removeAttribute('data-ans-tabmark'));
             const w = String(want).toLowerCase();
             const all = [...document.querySelectorAll(
               'a, li, button, [role=tab]')];
             const hit = all.filter(e => {
               const t = (e.innerText || '').replace(/\s+/g, ' ').trim()
                         .toLowerCase();
               return t === w && e.offsetParent;
             }).sort((a, b) => (a.innerText || '').length
                             - (b.innerText || '').length)[0];
             if (!hit) return '';
             hit.setAttribute('data-ans-tabmark', '1');
             return hit.tagName.toLowerCase(); }""", label)
    if not found:
        if not _back_on_roster:
            # GET BACK TO THE ROSTER AND LOOK AGAIN. These tabs exist only on
            # the roster, and a search leaves the page elsewhere -- so after
            # the first person or two the tab was simply not there, and every
            # name after them came back "whether they are in Apex is UNKNOWN":
            # no match found, and no create either, because creating blind is
            # how somebody ends up with a second payroll record. That was 25
            # of 31 on the 2026-12-15 run (Megan: "you should also be creating
            # from scratch if they aren't in there" -- this is what stopped
            # it).
            log("    no %r tab here -- back to the roster to look again"
                % label)
            if to_roster(page, log=log):
                return open_roster_tab(page, label, log=log,
                                       _back_on_roster=True)
        log("    no %r tab on this page" % label)
        return False
    try:
        page.click("[data-ans-tabmark]", timeout=6000, force=True)
        page.wait_for_timeout(1000)
        return True
    except Exception as e:     # noqa: BLE001
        log("    could not click the %r tab, a <%s> (%s)"
            % (label, found, type(e).__name__))
        return False


def _pending_in_view(page, surname: str, given: str = "", *, log=print) -> str:
    """The Apex id of the ONE Pending row for this name in the grid as shown.

    NOT a tab click and not a search: whatever the roster is displaying right
    now has a Status column, and a row that reads Pending is the answer. This
    exists because the Pending tab does not actually filter -- the grid stays
    as it was, so a lookup that trusts the tab reads Active rows and gives up.

    One Pending row or "". Two live records under one name is exactly the
    case nobody should guess at.
    """
    want = (surname or given or "").strip().lower()
    if not want:
        return ""
    try:
        ids = page.evaluate(
            r"""(w) => {
                 const want = String(w || '').toLowerCase();
                 const out = [];
                 for (const r of (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')) {
                   const cells = [...r.querySelectorAll('td')]
                     .map(c => (c.innerText || '').trim());
                   if (cells.length < 3) continue;
                   const t = cells.join(' ').toLowerCase();
                   if (!t.includes(want)) continue;
                   // The STATUS CELL, not the row text: a surname or an
                   // email can hold the word and an Edit link's title can
                   // too. Apex puts Status last of the plain cells.
                   const st = (cells.find(c => /^(active|pending|terminated)$/i
                                               .test(c)) || '').toLowerCase();
                   if (st !== 'pending') continue;
                   for (const a of r.querySelectorAll('a[href]')) {
                     /* THE EDIT LINK IS NOT /employees/<id>. Apex's roster
                        row links to User/EditUser/<id> -- the id is right
                        there, under a different path -- so this pattern
                        matched nothing, no id was recorded, and a person
                        sitting on Pending was reported "in Apex but not on
                        Pending". Read off a live row: the id list came
                        back empty while the row's own Edit link held it
                        (2026-12-29). The record
                        PAGE really is /employees/<id>, so the readers that
                        take the id from location.pathname are left alone. */
                     const m = (a.getAttribute('href') || '')
                       .match(/(?:employees|User\/EditUser)\/(\d+)/);
                     if (m) { out.push(m[1]); break; }
                   }
                 }
                 return [...new Set(out)]; }""", want)
    except Exception as e:      # noqa: BLE001 -- a failed look is not a miss
        log("    could not read the roster rows (%s)" % type(e).__name__)
        return ""
    # ONLY A LIST IS AN ANSWER. A page -- or a caller that stubbed the
    # evaluate -- can hand back a number or a string; iterating that either
    # explodes or walks it character by character, and neither is an id.
    if not isinstance(ids, (list, tuple)):
        return ""
    ids = [str(i) for i in ids if str(i).strip().isdigit()]
    if len(ids) == 1:
        return ids[0]
    if len(ids) > 1:
        log("    %d Pending rows for %r -- not guessing between them"
            % (len(ids), surname or given))
    return ""


def _only_pending_row(page, surname: str, given: str = "", *, log=print) -> str:
    """The Apex id of the ONE Pending row matching this name, or "".

    Reads the Pending tab itself, because Apex's engine answers with nothing
    when a name has more than one record -- which is every rehire, and every
    person whose old record was terminated.

    Narrow on purpose: one pending row or nothing. The id comes off the row's
    own Edit link, so it is Apex's id for THAT row and never a guess.
    """
    try:
        if not open_roster_tab(page, "Pending", log=log):
            return ""
        if not search_roster(page, surname, given, log=log):
            return ""
        ids = page.evaluate(
            r"""(w) => {
                 const want = String(w || '').toLowerCase();
                 const out = [];
                 for (const r of (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')) {
                   const t = (r.innerText || '').toLowerCase();
                   if (!want || !t.includes(want)) continue;
                   if (!/pending/.test(t)) continue;
                   for (const a of r.querySelectorAll('a[href]')) {
                     /* THE EDIT LINK IS NOT /employees/<id>. Apex's roster
                        row links to User/EditUser/<id> -- the id is right
                        there, under a different path -- so this pattern
                        matched nothing, no id was recorded, and a person
                        sitting on Pending was reported "in Apex but not on
                        Pending". Read off a live row: the id list came
                        back empty while the row's own Edit link held it
                        (2026-12-29). The record
                        PAGE really is /employees/<id>, so the readers that
                        take the id from location.pathname are left alone. */
                     const m = (a.getAttribute('href') || '')
                       .match(/(?:employees|User\/EditUser)\/(\d+)/);
                     if (m) { out.push(m[1]); break; }
                   }
                 }
                 return [...new Set(out)]; }""", surname or given)
    except Exception as e:      # noqa: BLE001 -- a failed look is not a miss
        log("    could not read the Pending tab (%s)" % type(e).__name__)
        return ""
    ids = [str(i) for i in (ids or [])]
    if len(ids) == 1:
        log("    found them on Pending by reading the tab (Apex's own "
            "lookup could not choose between records of that name)")
        return ids[0]
    if len(ids) > 1:
        log("    %d PENDING records share that name -- not guessing which "
            "one is this person" % len(ids))
    return ""


def _close_surname(want: str, saw: str) -> bool:
    """Is `saw` plausibly our `want`, mistyped or truncated?

    The first-name fallback exists for Alexandria McCrobie, saved as "McCrob"
    by a run that typed into a form still rendering (2026-11-15). It accepted
    ANY row a first-name search returned -- so for Luis Frias it found a
    different Luis on the roster, reported "in Apex but not on Pending", and
    refused a create that was genuinely needed (Megan, 2026-11-24: "Frias
    isn't in payroll at all"). A common first name is not an identity.

    So one surname has to be a prefix of the other, four letters or more:
    mccrob/mccrobie yes, rodriguez/frias no. Four because that is the length
    a truncation leaves, and short enough surnames are compared whole.
    """
    a = "".join(ch for ch in str(want or "").lower() if ch.isalpha())
    b = "".join(ch for ch in str(saw or "").lower() if ch.isalpha())
    if not a or not b:
        return False
    if a == b:
        return True
    shorter = min(len(a), len(b))
    if shorter < 4:
        return False
    return a.startswith(b) or b.startswith(a)


def _page_rows(page) -> list:
    """Every data row showing right now, as {name, status, id}.

    The id comes off the row's own Edit link, so it is Apex's id for THAT
    row. Status is taken from the cell that holds one, never from the row
    text -- an email or a link title can carry the word.
    """
    try:
        got = page.evaluate(
            r"""() => {
                 const out = [];
                 for (const r of (document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')) {
                   const c = [...r.querySelectorAll('td')]
                     .map(x => (x.innerText || '').trim());
                   if (c.length < 5) continue;
                   const st = (c.find(v => /^(active|pending|terminated)$/i
                                           .test(v)) || '').toLowerCase();
                   if (!st) continue;
                   let id = '';
                   for (const a of r.querySelectorAll('a[href]')) {
                     /* THE EDIT LINK IS NOT /employees/<id>. Apex's roster
                        row links to User/EditUser/<id> -- the id is right
                        there, under a different path -- so this pattern
                        matched nothing, no id was recorded, and a person
                        sitting on Pending was reported "in Apex but not on
                        Pending". Read off a live row: the id list came
                        back empty while the row's own Edit link held it
                        (2026-12-29). The record
                        PAGE really is /employees/<id>, so the readers that
                        take the id from location.pathname are left alone. */
                     const m = (a.getAttribute('href') || '')
                       .match(/(?:employees|User\/EditUser)\/(\d+)/);
                     if (m) { id = m[1]; break; }
                   }
                   out.push({name: (c[0] + ' ' + c[1]).trim(),
                             status: st, id: id});
                 }
                 return out; }""")
    except Exception:      # noqa: BLE001
        return []
    return [r for r in (got or []) if isinstance(r, dict) and r.get("name")]


def _next_page(page) -> bool:
    """Click the roster's Next, for real. False when there is no next page."""
    try:
        ok = page.evaluate(
            r"""() => {
                 document.querySelectorAll('[data-ans-next]')
                   .forEach(e => e.removeAttribute('data-ans-next'));
                 const a = [...document.querySelectorAll('a')].find(e =>
                   e.offsetParent &&
                   (e.innerText || '').trim().toLowerCase() === 'next');
                 if (!a) return false;
                 const li = a.closest('li');
                 if (li && /disabled/i.test(li.className || '')) return false;
                 a.setAttribute('data-ans-next', '1');
                 return true; }""")
    except Exception:      # noqa: BLE001
        return False
    if not ok:
        return False
    try:
        page.click("[data-ans-next]", timeout=8000)
    except Exception:      # noqa: BLE001
        return False
    page.wait_for_timeout(1200)
    return True


# HOW MANY PAGES IS ENOUGH. One office's Pending list ran to seven pages of
# fifteen on the day this was written; the cap is well past that and exists
# only so a roster that never stops paging cannot hold the run forever.
_MAX_PAGES = 40


def roster_snapshot(page, log=print) -> dict:
    """Everyone Apex shows as Pending or Active, by folded name.

    WHY THIS EXISTS. The run used to search the roster ONCE PER PERSON --
    type a surname, press Apply, wait, read -- so a 41-person week spent
    most of its 110 minutes looking people up and got stopped by the clock
    before it finished the work (2026-12-17). The whole office fits in a
    handful of pages, and the account only ever sees its own office, so one
    read answers for everybody.

    Deliberately NOT a replacement for the All Employees search: a name that
    is not in here still gets searched the old way before anybody is
    created. Terminated records are not collected, and somebody whose only
    record is terminated must never look like a stranger -- that is how a
    second payroll record gets written.
    """
    # Fresh every read: a previous run's failure is not this one's.
    roster_snapshot.read_failed = False
    out = {}
    for want in ("Pending", "Active"):
        if not open_roster_tab(page, "All Employees", log=log):
            log("  could not open All Employees for the roster read")
            return out
        if not _set_status_filter(page, want, log=log):
            log("  could not filter the roster to %s" % want)
            return out
        seen_pages = 0
        before = -1
        while seen_pages < _MAX_PAGES:
            for row in _page_rows(page):
                if row.get("status") != want.lower():
                    continue
                key = _named(row.get("name") or "")
                if key and key not in out:
                    out[key] = {"status": row.get("status"),
                                "id": str(row.get("id") or "")}
            seen_pages += 1
            # A PAGE THAT ADDS NOBODY is the end, whatever the pager says:
            # the last Next on this roster stays clickable and simply
            # redraws the same rows.
            if len(out) == before:
                break
            before = len(out)
            if not _next_page(page):
                break
        got = sum(1 for v in out.values() if v["status"] == want.lower())
        log("  roster read: %d on %s (%d page(s))" % (got, want, seen_pages))
        # NOBODY ON PENDING IS NOT AN ANSWER, it is a read that did not work.
        # Arlington alone had 102 on Pending an hour before a read came back
        # with 0 (2026-12-18) -- a filter the account still held, most likely,
        # since Apex remembers them per user and this account is driven from
        # more than one place. An empty answer taken at face value triages
        # every one of them as absent.
        #
        # Said out loud, and the per-person search still runs as the fallback
        # it was built to be, so a wrong-looking read costs time, never a
        # second payroll record.
        if got == 0:
            # SAID OUT LOUD *AND* CARRIED OUT. Logging it was not enough:
            # on 2026-12-31 both tabs read 0, this line printed, and triage
            # still returned "1 to add" for somebody already on Pending --
            # the run went to the create form and only Apex keeping Save
            # disabled stopped a second payroll record for a real person.
            # So the finding now travels with the answer.
            roster_snapshot.read_failed = True
            log("  nobody at all read back on %s -- treating that as a read "
                "that did not work, not as an empty tab. Each name is looked "
                "up on its own instead." % want)
    return out


def _set_status_filter(page, value: str, log=print) -> bool:
    """Put `value` in the roster's Status filter and press Apply, for real."""
    ok = page.evaluate(
        r"""() => {
             document.querySelectorAll('[data-ans-st],[data-ans-nm]')
               .forEach(e => e.removeAttribute('data-ans-st'));
             /* THE VISIBLE PANE'S BOXES. There are four filter rows in
                the page, one per roster tab, and this used to take whichever
                came first in the document -- the Active tab's. So a search
                run just after switching to Pending filtered the tab nobody
                was looking at, the Pending table stayed as it was, and the
                person's row was never on screen to be found (2026-12-30). */
             const pane = document.querySelector('.tab-pane.active') ||
                          document;
             const ins = [...pane.querySelectorAll('input')]
               .filter(i => i.offsetParent && i.type !== 'hidden');
             if (ins.length < 6) return false;
             // The filter row sits under the headings in column order:
             // First, Last, User Name, Job Title, Office, Status.
             ins[5].setAttribute('data-ans-st', '1');
             // EVERY OTHER BOX IN THE ROW, not just the two name ones.
             // Apex remembers a filter per ACCOUNT, and this account is
             // driven from more than one place: a Status left on Active in
             // somebody's browser is why a read came back with 0 on Pending
             // an hour after 102 were there (2026-12-18). An Office or Job
             // Title left behind cuts it the same way and says even less.
             for (let i = 0; i < 5; i++) {
               ins[i].setAttribute('data-ans-nm', String(i)); }
             return true; }""")
    if not ok:
        return False
    try:
        # CLEAR THE NAME BOXES. A surname left over from the last person
        # filters the snapshot down to one family (watched by hand,
        # 2026-12-18 -- "ArlingtonArlington" from typing into a box that
        # already held a value).
        for i in range(5):
            page.fill("[data-ans-nm='%d']" % i, "", timeout=6000)
        page.fill("[data-ans-st]", "", timeout=6000)
        page.type("[data-ans-st]", value, delay=35, timeout=8000)
    except Exception as e:      # noqa: BLE001
        log("  could not type the status filter (%s)" % type(e).__name__)
        return False
    # MARK AND PRESS APPLY, the same way `search_roster` does -- the roster
    # lists nobody until it is pressed, and an in-page click is ignored.
    hit = page.evaluate(
        r"""() => {
             document.querySelectorAll('[data-ans-apply]')
               .forEach(e => e.removeAttribute('data-ans-apply'));
             const all = [...document.querySelectorAll(
               'button, a, input[type=submit], [ng-click]')];
             const b = all.find(e => {
               if (!e.offsetParent) return false;
               const t = ((e.innerText || e.value || '')
                 .replace(/\s+/g, ' ').trim()).toLowerCase();
               const c = (e.getAttribute('ng-click') || '').toLowerCase();
               return t === 'apply filters' || c.includes('onchangefilters');
             });
             if (!b) return false;
             b.setAttribute('data-ans-apply', '1');
             return true; }""")
    if not hit:
        log("  no Apply Filters button on this page")
        return False
    try:
        page.click("[data-ans-apply]", timeout=8000, force=True)
    except Exception as e:      # noqa: BLE001
        log("  could not press Apply Filters (%s)" % type(e).__name__)
        return False
    page.wait_for_timeout(1800)
    return True


def roster_surnames(page) -> list:
    """The surnames showing on the roster right now, lowercased.

    Read off the same rows `search_roster` counts, so a count and the names
    behind it cannot disagree.
    """
    try:
        got = page.evaluate(
            r"""() => [...(document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')]
                 .map(r => (r.innerText || '').replace(/\s+/g, ' ').trim())
                 .filter(t => t)""")
    except Exception:      # noqa: BLE001
        return []
    out = []
    for line in got or []:
        for word in str(line).replace(",", " ").split():
            if any(ch.isalpha() for ch in word):
                out.append(word.lower())
    return out


def press_add_employee(page, log=print) -> bool:
    """Press "+ Add Employee" on the roster.

    WHY THIS IS OURS TO PRESS NOW. The supervised run used to poll for ten
    minutes while the operator navigated here by hand, on the grounds that
    clicking its own way to the form would walk past the All Employees
    duplicate check. That stopped being true when `triage` started running
    that check itself, with real clicks, and only routes to ADD after it comes
    back empty -- so the wait was asking a person to redo a check that had
    already been done and reported (Megan, 2026-11-24: "why wait 10 min?").

    Found the way every other control here is: marked in the page, then
    clicked by Playwright. `:text-is()` does not click Apex's Angular buttons.
    Tolerant of "+ Add Employee", "Add New Employee" and a nested span, the
    same spellings the extension's `addButton` allows for.
    """
    try:
        hit = page.evaluate(
            r"""() => {
                 document.querySelectorAll('[data-ans-add]')
                   .forEach(e => e.removeAttribute('data-ans-add'));
                 const all = [...document.querySelectorAll(
                   'button, a, input[type=submit], [ng-click]')];
                 const b = all.find(e => {
                   if (!e.offsetParent) return false;
                   const t = ((e.innerText || e.value || '')
                     .replace(/\s+/g, ' ').trim()).toLowerCase();
                   return t.includes('add') && t.includes('employee');
                 });
                 if (!b) return '';
                 b.setAttribute('data-ans-add', '1');
                 return 'ok'; }""")
    except Exception as e:      # noqa: BLE001
        log("    could not look for Add Employee (%s)" % type(e).__name__)
        return False
    if not hit:
        log("    no Add Employee button on this page")
        return False
    try:
        page.click("[data-ans-add]", timeout=5000, force=True)
    except Exception as e:      # noqa: BLE001
        log("    could not press Add Employee (%s)" % type(e).__name__)
        return False
    page.wait_for_timeout(2000)
    log("    pressed Add Employee")
    return True


def _type_and_enter(page, id_suffix: str, want_text: str, log=print) -> bool:
    """Type the choice into the visible box and press Return.

    A Kendo pair is two inputs: the one a person sees (`<name>_input`) and
    the hidden one the form actually submits (`<name>`). Clicking a row in
    the list fills the first; on the tax tab it does not fill the second, and
    Apex then posts nothing with no error anywhere -- the failure that read
    as "pressed Save, nothing posted and the record still reads empty" for
    eleven people on 12/18, with the read-back naming all five boxes empty.

    Typed and committed with Return, both halves fill. Verified here before
    returning True: the VISIBLE box must read the word back and the HIDDEN
    one must not be empty. Anything less is reported, never assumed.
    """
    try:
        found = page.evaluate(
            """(s) => {
                 document.querySelectorAll('[data-ans-typed]')
                   .forEach(e => e.removeAttribute('data-ans-typed'));
                 const all = [...document.querySelectorAll('input')];
                 const hid = all.find(e => (e.name || e.id || '')
                                 .toLowerCase() === s.toLowerCase());
                 let vis = all.find(e => (e.name || e.id || '')
                                 .toLowerCase() === (s + '_input').toLowerCase());
                 /* NOT EVERY PAIR NAMES ITS VISIBLE HALF. The tax tab's boxes
                    are `<name>_input`; the profile tab's State and Country
                    are a named hidden input beside an UNNAMED visible one.
                    Looking only for the _input name found nothing there and
                    reported two fields as refused that had been saving
                    perfectly well (2026-12-18). So fall back to the visible
                    input inside the same widget. */
                 if (!vis && hid) {
                   let box = hid, d = 0;
                   while (box && d < 5 && !box.querySelector(
                            '.k-widget, .k-dropdown, .k-combobox')) {
                     box = box.parentElement; d++; }
                   const w = box && box.querySelector(
                            '.k-widget, .k-dropdown, .k-combobox');
                   const cand = w ? [...w.querySelectorAll('input')]
                     .filter(i => i.offsetParent && i !== hid) : [];
                   vis = cand.length ? cand[0] : undefined;
                 }
                 if (!vis) return '';
                 vis.setAttribute('data-ans-typed', '1');
                 return hid ? 'pair' : 'visible-only'; }""", id_suffix)
    except Exception:      # noqa: BLE001 -- mid-navigation
        return False
    if not found:
        return False
    try:
        page.click("[data-ans-typed]", timeout=2500)
        page.keyboard.press("Control+a")
        page.keyboard.press("Meta+a")
        page.keyboard.type(str(want_text), delay=40)
        page.wait_for_timeout(400)
        # TAB, NEVER ENTER. The tax tab is one Angular form whose Save is a
        # button[type=submit], so Enter in ANY text box submits it -- half
        # filled. That is what the 12/19 log caught: MaritalStatus typed and
        # committed, and the very next line "StateToBeTaxedIn_input: no box",
        # then "Claim Dependants: no box", "SSN: no box". The boxes had not
        # moved; the form had submitted on the Return and re-rendered, so
        # every field after the first was gone. Kendo commits the highlighted
        # match on blur too, which is what Tab does, and Tab submits nothing.
        page.keyboard.press("Tab")
        page.wait_for_timeout(450)
    except Exception:      # noqa: BLE001 -- not typable here; the caller
        return False       # falls back to opening the list and clicking
    try:
        state = page.evaluate(
            """(s) => {
                 const all = [...document.querySelectorAll('input')];
                 const vis = document.querySelector('[data-ans-typed]');
                 const hid = all.find(e => (e.name || e.id || '')
                                 .toLowerCase() === s.toLowerCase());
                 return {seen: vis ? String(vis.value || '') : '',
                         model: hid ? String(hid.value || '') : '(no hidden)'};
               }""", id_suffix)
    except Exception:      # noqa: BLE001
        return False
    seen = str((state or {}).get("seen") or "").strip().lower()
    model = str((state or {}).get("model") or "").strip()
    if seen != str(want_text).strip().lower():
        return False
    if model == "":
        # ONE MORE TRY, STILL WITHOUT ENTER. A Kendo box that was typed into
        # but never opened its list has nothing highlighted to commit on
        # blur. ArrowDown highlights the first match; Tab then takes it.
        try:
            page.click("[data-ans-typed]", timeout=2500)
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(250)
            page.keyboard.press("Tab")
            page.wait_for_timeout(450)
            again = page.evaluate(
                """(s) => {
                     const all = [...document.querySelectorAll('input')];
                     const hid = all.find(e => (e.name || e.id || '')
                                     .toLowerCase() === s.toLowerCase());
                     return hid ? String(hid.value || '') : ''; }""",
                id_suffix)
        except Exception:      # noqa: BLE001 -- reported just below
            again = ""
        if str(again or "").strip():
            log("    %s: typed %r (both halves set, after highlighting it)"
                % (id_suffix, want_text))
            return True
        # THE HALF THAT MATTERS. Saying so out loud is the point: this is
        # exactly the state that used to be reported as a successful pick.
        log("    %s: the box reads %r but the hidden half is still empty"
            % (id_suffix, want_text))
        return False
    log("    %s: typed %r (both halves set)" % (id_suffix, want_text))
    return True


def pick_dropdown(page, id_suffix: str, want_text: str, log=print) -> bool:
    """Choose one Kendo dropdown the way a person does: open it, click the row.

    WHY CLICKS AND NOT A VALUE. The create form looked framework-free --
    window.jQuery, window.$, window.kendo and window.angular are all
    undefined on it -- so the fill set the hidden input and the <select> and
    dispatched events. Both took the value and the screen still read "Select"
    with "Position is required." under it (Megan, 2026-11-24: "this isn't
    filled").

    The markup says why. Angular and Kendo ARE there, just not as globals:
    the hidden input carries `ng-invalid-required`, the real <select> is
    `display: none`, and what a person sees is
    `<span class="k-widget k-dropdown"><span class="k-input">Select</span>`.
    Nothing we write to the DOM reaches a model we cannot address -- but a
    real click does, because then Kendo's own handler runs and tells Angular.

    Returns True only when the widget ITSELF reads back the chosen text AND
    the hidden half of the pair is no longer empty, so neither a click that
    opened nothing nor a word that only reached the screen can be mistaken
    for a choice.
    """
    # TYPED AND ENTERED FIRST, because that is the one way watched working on
    # the live site by hand (2026-12-16, Apex's own create form): with the
    # text typed into the visible box, Return commits it AND fills the hidden
    # half. Clicking the row sets what a person sees and, on the tax tab,
    # leaves the model empty -- which is why every tax save of 12/17 and
    # 12/18 posted nothing and read back with all five boxes blank, the
    # visible ones included.
    if _type_and_enter(page, id_suffix, want_text, log=log):
        return True
    marked = page.evaluate(
        r"""(suffix) => {
             document.querySelectorAll('[data-ans-dd], [data-ans-list]')
               .forEach(e => { e.removeAttribute('data-ans-dd');
                               e.removeAttribute('data-ans-list'); });
             const idEl = [...document.querySelectorAll('input[ng-model]')]
               .find(e => (e.getAttribute('ng-model') || '').endsWith(suffix));
             if (!idEl) return '';
             const g = idEl.closest('.form-group, .mb-3, .col, td, .row');
             const w = g && g.querySelector('.k-dropdown, .k-widget');
             if (!w) return '';
             w.setAttribute('data-ans-dd', '1');
             /* Kendo names its popup list on the widget itself. */
             const owns = w.getAttribute('aria-owns') || '';
             const list = owns ? document.getElementById(owns) : null;
             if (list) list.setAttribute('data-ans-list', '1');
             return owns || 'ok'; }""", id_suffix)
    if not marked:
        log("    %s: no dropdown widget on this page" % id_suffix)
        return False
    try:
        page.click("[data-ans-dd]", timeout=5000, force=True)
    except Exception as e:      # noqa: BLE001
        log("    %s: could not open the dropdown (%s)"
            % (id_suffix, type(e).__name__))
        return False
    page.wait_for_timeout(400)
    # THE LIST IS RENDERED OUTSIDE THE GROUP, at the end of <body>, so it is
    # found by the id the widget names rather than by looking near the field.
    hit = page.evaluate(
        r"""(want) => {
             const norm = s => (s || '').replace(/\s+/g, ' ').trim();
             const lists = [...document.querySelectorAll(
               '[data-ans-list], .k-animation-container ul, ul.k-list')]
                 .filter(l => l.offsetParent);
             for (const l of lists) {
               const rows = [...l.querySelectorAll('li')];
               let r = rows.find(x => norm(x.innerText).toLowerCase()
                                      === want.toLowerCase());
               if (!r) r = rows.find(x => norm(x.innerText).toLowerCase()
                                          .indexOf(want.toLowerCase()) === 0);
               if (r) { r.setAttribute('data-ans-opt', '1'); return 'ok'; }
             }
             return ''; }""", str(want_text))
    if not hit:
        page.keyboard.press("Escape")
        log("    %s: the open list has no %r" % (id_suffix, want_text))
        return False
    # FORCED, because Playwright's actionability check times out on these
    # rows: Kendo renders the list in a floating k-animation-container that
    # keeps moving while it opens, and three of five picks died waiting for
    # it to hold still (2026-11-24). The element was already found by text in
    # the open list, so there is nothing left for the check to protect.
    try:
        page.click("[data-ans-opt]", timeout=5000, force=True)
    except Exception as e:      # noqa: BLE001
        log("    %s: could not click %r (%s) — trying the keyboard"
            % (id_suffix, want_text, type(e).__name__))
        # Kendo's own type-to-select, which needs no element to be clickable.
        try:
            page.keyboard.type(str(want_text)[:12], delay=60)
            page.keyboard.press("Enter")
        except Exception:       # noqa: BLE001
            return False
    page.wait_for_timeout(400)
    shows = page.evaluate(
        r"""(suffix) => {
             const idEl = [...document.querySelectorAll('input[ng-model]')]
               .find(e => (e.getAttribute('ng-model') || '').endsWith(suffix));
             const g = idEl && idEl.closest('.form-group, .mb-3, .col, td, .row');
             const inp = g && g.querySelector('.k-input');
             return inp ? (inp.innerText || '').replace(/\s+/g, ' ').trim()
                        : ''; }""", id_suffix)
    if str(shows).strip().lower() != str(want_text).strip().lower():
        log("    %s: clicked %r but the box reads %r"
            % (id_suffix, want_text, shows))
        return False
    return True


def search_roster(page, surname: str, given: str = "", *, log=print):
    """Filter the roster to one person and say how many rows came back.

    WHY THIS EXISTS. Apex's roster lists NOBODY until a filter is applied,
    and the engine applies its filter with an in-page click -- which the Beta
    rewrite ignores. So the table stayed empty, both lookups searched nothing,
    and a real employee came back "not in Apex at all", which routes to the
    CREATE form and a second payroll record (2026-11-15).

    Returns the number of matching rows, or None when the search could not be
    performed at all. None is NOT zero: the caller must never read it as an
    absence.
    """
    boxes = page.evaluate(
        r"""() => {
             document.querySelectorAll('[data-ans-f]')
               .forEach(e => e.removeAttribute('data-ans-f'));
             /* THE VISIBLE PANE'S BOXES. There are four filter rows in
                the page, one per roster tab, and this used to take whichever
                came first in the document -- the Active tab's. So a search
                run just after switching to Pending filtered the tab nobody
                was looking at, the Pending table stayed as it was, and the
                person's row was never on screen to be found (2026-12-30). */
             const pane = document.querySelector('.tab-pane.active') ||
                          document;
             const ins = [...pane.querySelectorAll('input')]
               .filter(i => i.offsetParent && i.type !== 'hidden');
             const by = w => ins.find(i => (
               (i.getAttribute('placeholder') || '') + ' ' +
               (i.getAttribute('name') || '') + ' ' +
               (i.getAttribute('ng-model') || '')).toLowerCase().includes(w));
             const last = by('last'), first = by('first');
             if (last) last.setAttribute('data-ans-f', 'last');
             if (first) first.setAttribute('data-ans-f', 'first');
             return {last: !!last, first: !!first}; }""")
    if not isinstance(boxes, dict) or not boxes.get("last"):
        log("    no Last Name filter box on this page")
        return None

    # MARK APPLY BEFORE ANY TYPING. The in-page fallback below presses it in
    # the same evaluate() that sets the boxes, so it has to be findable first.
    hit = page.evaluate(
        r"""() => {
             document.querySelectorAll('[data-ans-apply]')
               .forEach(e => e.removeAttribute('data-ans-apply'));
             const all = [...document.querySelectorAll(
               'button, a, input[type=submit], [ng-click]')];
             const b = all.find(e => {
               if (!e.offsetParent) return false;
               const t = ((e.innerText || e.value || '')
                 .replace(/\s+/g, ' ').trim()).toLowerCase();
               const c = (e.getAttribute('ng-click') || '').toLowerCase();
               return t === 'apply filters' || c.includes('onchangefilters');
             });
             if (!b) return '';
             b.setAttribute('data-ans-apply', '1');
             return 'ok'; }""")
    if not hit:
        log("    no Apply Filters control on this page")
        return None
    if not boxes.get("first") and not surname:
        log("    no First Name box to search by instead")
        return None

    # THE SEARCH, FORCED, THEN FROM INSIDE THE PAGE. Playwright checks that
    # an element is visible, enabled and has stopped moving before it will
    # fill or click -- and on an office box every one of a week's 26 people
    # timed out on that check. The boxes were THERE (`offsetParent` found
    # them); Apex just never settles enough for Playwright to commit. So the
    # check is skipped with force=True, the way the Kendo list picker above
    # already has to (2026-11-24), and `fill` replaces fill-then-type: it
    # sets the value and dispatches the `input` ng-model listens for in one
    # go, with nothing for the keystroke timing to trip over.
    #
    # A timed-out search is not a miss. It returns None, the caller holds
    # the person, and nobody is routed to the CREATE form on the strength of
    # a search that never ran -- that is how a real employee gets a second
    # payroll record (2026-11-15).
    #
    # So when the polite path times out, the same work is done from inside
    # the page: set the value, dispatch `input` and `change` so ng-model
    # picks it up, then call the Apply button's own click(). The step that
    # failed is named either way -- "could not run the search" on its own
    # does not say which of the three it was, and that cost a day.
    _step = "fill"
    try:
        page.fill("[data-ans-f='last']", surname or "",
                  force=True, timeout=4000)
        if boxes.get("first"):
            page.fill("[data-ans-f='first']", given or "",
                      force=True, timeout=4000)
        _step = "apply"
        page.click("[data-ans-apply]", timeout=5000, force=True)
        page.wait_for_timeout(2000)
    except Exception as e:     # noqa: BLE001
        log("    the %s step would not run (%s) - searching from inside the "
            "page" % (_step, type(e).__name__))
        try:
            done = page.evaluate(
                r"""(v) => {
                     const set = (sel, val) => {
                       const el = document.querySelector(sel);
                       if (!el) return false;
                       try { el.focus(); } catch (_) {}
                       el.value = val;
                       el.dispatchEvent(new Event('input', {bubbles: true}));
                       el.dispatchEvent(new Event('change', {bubbles: true}));
                       return true;
                     };
                     if (!set("[data-ans-f='last']", v.last)) return '';
                     if (v.first !== null) set("[data-ans-f='first']", v.first);
                     const b = document.querySelector('[data-ans-apply]');
                     if (!b) return '';
                     b.click();
                     return 'ok'; }""",
                {"last": surname or "",
                 "first": (given or "") if boxes.get("first") else None})
            if not done:
                log("    could not search from inside the page either")
                return None
            page.wait_for_timeout(2000)
        except Exception as e2:     # noqa: BLE001
            log("    could not run the search (%s)" % type(e2).__name__)
            return None

    rows = page.evaluate(
        r"""(s) => {
             const want = String(s || '').toLowerCase();
             if (!want) return [];
             return [...(document.querySelector('.tab-pane.active')||document).querySelectorAll('table tr')]
               .filter(r => (r.innerText || '').toLowerCase().includes(want))
               .map(r => (r.innerText || '').replace(/\s+/g, ' ').trim()
                          .slice(0, 90)); }""", surname or given)
    # A COUNT IS STILL A COUNT. An older page -- or a caller that stubbed
    # the evaluate -- answers with a number rather than the rows; that is a
    # usable answer and must not become a TypeError, which would be read as
    # "the search could not be run" and send somebody to by_hand.
    if isinstance(rows, (int, float)) and not isinstance(rows, bool):
        return int(rows)
    rows = [str(r) for r in (rows or [])]
    # SAY WHAT WAS MATCHED, not just how many. A bare count turns into "in
    # Apex but not on Pending" for 28 of a 41-person week with nothing to
    # check it against (2026-12-17), and the count is a SUBSTRING of the
    # whole row -- a surname box that never got filled, or a filter that did
    # not take, matches every Johnson, Martin and Allen in the company. The
    # verdict is unchanged, because being wrong the other way writes a second
    # payroll record; this only makes it checkable.
    if rows:
        log("    roster match for %r: %s" % (surname or given,
                                             " | ".join(rows[:3])))
    return len(rows)


def open_create_form(page, log=print) -> bool:
    """Stand on Apex's Add Employee form, whatever page we are on now.

    The Add Employee link only exists on the roster, and leaving a half
    filled form raises Apex's own "leave this page?" prompt -- which the
    unsaved guard answers with "stay" unless it is told the leaving is
    meant. So it is told.
    """
    _LEAVING_ON_PURPOSE.add(id(page))
    try:
        page.goto("https://apex.herbjoyent.com/employees/new",
                  wait_until="domcontentloaded", timeout=45000)
    except Exception as e:     # noqa: BLE001
        log("      could not reach the create form (%s)" % type(e).__name__)
        return False
    finally:
        _LEAVING_ON_PURPOSE.discard(id(page))
    try:
        page.wait_for_selector("[name=FirstName]", state="attached",
                               timeout=25000)
    except Exception:          # noqa: BLE001
        return False
    page.wait_for_timeout(800)
    # PUT THE ENGINE BACK. `goto` is a real navigation, so every helper the
    # run injected on the roster is gone by the time this form appears --
    # including `__ansFieldFor`, which the pickers and the Save press below
    # all reach for. Six creates in a row died on
    # "window.__ansFieldFor is not a function" (2026-12-17), one per person,
    # each reported only as "not created: Error".
    #
    # Not fatal on its own: a form that fills without the helpers is better
    # than no attempt, and `create_person` says what it could not set.
    if not ready(page):
        reinject(page, log=log)
    return True


# ---------------------------------------------------------------- creating
# APEX'S OWN ENGINE CANNOT FILL ITS OWN CREATE FORM. Every run this week
# ended `created 0 of N`, refused on the same three boxes: user name, hire
# date, rate of pay. The reason is the one that has bitten every other tab --
# the Beta rewrite IGNORES events JavaScript makes -- and the create form is
# nothing but Kendo pairs: a visible box over the hidden one that submits.
# The engine sets the visible half, Angular's model stays empty, and Save
# stays disabled with nothing marked wrong.
#
# Watched by hand on Apex's own form (2026-12-16): typed with real
# keystrokes and picked with click-type-Enter, every box takes and the
# record saves. So the create is driven here, the same way a person does it.
CREATE_TEXT = (("FirstName", "first_name"),
               ("MiddleName", "middle_name"),
               ("LastName", "last_name"))
CREATE_PICKS = (("Pay Frequency", "pay_frequency"),
                ("Position", "position"),
                ("Basis of Pay", "pay_basis"),
                ("State Working In", "pay_state"),
                ("Department", "department"))


def _username_taken(page) -> bool:
    """Apex says so in words, under the box."""
    try:
        return bool(page.evaluate(
            "() => /not available as it is currently being used/i"
            ".test(document.body.innerText)"))
    except Exception:      # noqa: BLE001
        return False


def _house_username(values) -> str:
    """The form Apex itself suggests when an email is taken: name@company."""
    first = str(values.get("first_name") or "").strip().lower()
    last = str(values.get("last_name") or "").strip().lower()
    bare = "".join(c for c in (first + last) if c.isalnum())
    return "%s@alphalete" % bare if bare else ""


def pick_by_label(page, label: str, value: str, log=print) -> bool:
    """Set a Kendo dropdown that has no name -- click, type, Enter.

    Clicking the row in the list does NOT stick on this form (watched,
    2026-12-16): the list closes and the box goes back to Select. Typing the
    value and pressing Enter is what a person does and what Kendo commits.
    """
    try:
        ok = page.evaluate(
            """([L, m]) => {
                 document.querySelectorAll('[' + m + '], [' + m + '-widget]')
                   .forEach(e => { e.removeAttribute(m);
                                   e.removeAttribute(m + '-widget'); });
                 const el = window.__ansFieldFor(L);
                 if (!el) return '';
                 const w = el.closest('.k-widget')
                        || (el.parentElement
                            && el.parentElement.closest('.k-widget'));
                 if (!w) return '';
                 w.setAttribute(m + '-widget', '1');
                 return 'ok'; }""", [label, _MARK])
    except Exception as e:     # noqa: BLE001
        log("    %s: could not find its dropdown (%s)" % (label, type(e).__name__))
        return False
    if not ok:
        log("    %s: no dropdown" % label)
        return False
    try:
        page.click("[%s-widget]" % _MARK, timeout=4000)
        page.wait_for_timeout(500)
        page.keyboard.type(str(value), delay=25)
        page.wait_for_timeout(500)
        page.keyboard.press("Enter")
        page.wait_for_timeout(400)
    except Exception as e:     # noqa: BLE001
        log("    %s: could not pick %r (%s)" % (label, value, type(e).__name__))
        return False
    shown = page.evaluate(
        "(m) => { const w = document.querySelector('[' + m + '-widget]');"
        " return w ? (w.innerText || '').trim() : ''; }", _MARK)
    if not same_value(shown, value):
        box = page.evaluate(
            "(m) => { const w = document.querySelector('[' + m + '-widget]');"
            " const i = w && w.querySelector('input');"
            " return i ? (i.value || '') : ''; }", _MARK)
        if not same_value(box, value):
            log("    %s: still does not read %r" % (label, value))
            return False
    return True


def _invalid_now(page, when: str, log=print) -> list:
    """Which boxes Angular counts as invalid right now. Reads, never writes.

    A refusal that does not name the box is a day of guessing -- that is how
    the create form took a week. `_press_create_save` names them once Save is
    already grey; this says it at a chosen moment, so "typing alone was
    enough" and "something after the typing broke it" stop looking the same.
    """
    try:
        bad = page.evaluate(
            """() => [...document.querySelectorAll('.ng-invalid')]
                 .filter(e => e.tagName === 'INPUT' || e.tagName === 'SELECT')
                 .map(e => (e.name || e.id || e.type || '?'))
                 .slice(0, 12)""")
    except Exception as e:     # noqa: BLE001 -- a look is never fatal
        log("    could not read what Angular refuses (%s)" % type(e).__name__)
        return []
    log("    %s, Angular refuses: %s" % (when, ", ".join(bad) or "nothing"))
    return bad


def create_person(page, values, log=print) -> dict:
    """Fill and save Apex's Add Employee form for one person.

    Returns {"saved": bool, "id": str, "why": str}. Never touches a Social:
    the create form does not ask for one, and the tax tab fills it later.
    """
    set_, miss = [], []
    for name, key in CREATE_TEXT:
        v = str(values.get(key) or "").strip()
        if not v:
            continue
        (set_ if type_by_name(page, name, v, log=log) else miss).append(name)

    # USER NAME FIRST, THEN THE EMAIL. Apex copies the username into Account
    # Email as you type it, so an email typed first comes out doubled
    # (watched, 2026-12-16).
    email = str(values.get("email") or "").strip()
    user = email
    if not type_by_name(page, "UserName", user, log=log):
        miss.append("UserName")
    page.wait_for_timeout(1500)
    if _username_taken(page):
        house = _house_username(values)
        log("    Apex will not take %r as a user name -- it belongs to "
            "another Apex account. Trying %r, the form Apex itself "
            "suggests." % (user, house))
        if not house or not type_by_name(page, "UserName", house, log=log):
            return {"saved": False, "id": "",
                    "why": "Apex refused the user name and no other one "
                           "could be made"}
        user = house
        page.wait_for_timeout(1500)
        if _username_taken(page):
            return {"saved": False, "id": "",
                    "why": "Apex refused both %r and %r as user names"
                           % (email, house)}
    set_.append("UserName")
    if email and type_by_name(page, "EmailAddress", email, log=log):
        set_.append("EmailAddress")
    elif email:
        miss.append("EmailAddress")

    hire = values.get("hire_date")
    if hire:
        shown = hire.strftime("%m/%d/%Y") if hasattr(hire, "strftime") else str(hire)
        (set_ if type_into(page, "Hire Date", shown, log=log)
         else miss).append("Hire Date")
    for label, key in CREATE_PICKS:
        v = str(values.get(key) or "").strip()
        if not v:
            continue
        (set_ if pick_by_label(page, label, v, log=log) else miss).append(label)
    rate = str(values.get("rate") or "").strip()
    if rate:
        (set_ if type_into(page, "Rate of Pay", rate, log=log)
         else miss).append("Rate of Pay")
    # THE RADIO IS apex.set_security_role's JOB, and it refuses to click
    # anything when more than one label matches -- the wrong radio here is
    # somebody seeing the whole office's payroll instead of their own.
    from automations.apex_new_starts import apex as _apex
    try:
        ok_role = _apex.set_security_role(page)
    except Exception as e:     # noqa: BLE001
        log("    Sales Rep role: could not tick it (%s)" % type(e).__name__)
        ok_role = False
    (set_ if ok_role else miss).append("Sales Rep role")
    log("    filled: %s" % ", ".join(set_))
    if miss:
        log("    DID NOT TAKE: %s" % ", ".join(miss))
    # THE SAME CURE AS THE TAX TAB, which is the opposite of what was here.
    #
    # This used to hand-write the view model (`_set_through_ng_model`) after
    # the typing, because Apex named FirstName among the boxes it would not
    # accept -- a plain text box that had typed cleanly a moment before. The
    # tax tab chased that same symptom for a week and the answer turned out
    # to be the reverse: writing the view model by hand is what STOPS the
    # form saving. Fill the display halves, let Apex's own widget resolve
    # each one, and leave its plumbing alone. On the tax tab, with that step
    # gone, the PUT came back 200 and the record read back filled
    # (2026-12-23) -- and skipping only the ID field was not enough there,
    # the whole step had to go.
    #
    # So nothing is written here. `type_by_name` already types with real
    # keystrokes and blurs with a real Tab, which is what ngModel's own
    # listener needs; the invalid boxes were being reported AFTER the model
    # write, so the write is the first suspect and the cheapest to remove.
    #
    # WHAT THE PAGE SAYS, BEFORE ANYBODY PRESSES SAVE. Read-only. If Save is
    # still grey the next run says why with evidence instead of a guess:
    # which boxes Angular counts as invalid once the typing alone is done.
    tax_bindings(page, log=log)
    _invalid_now(page, "after typing, before Save", log=log)
    return _press_create_save(page, user, log=log)


def _press_create_save(page, user: str, log=print) -> dict:
    """Press Save on the create form and report what Apex did with it."""
    try:
        state = page.evaluate(
            """() => {
                 const b = [...document.querySelectorAll(
                   'button, input[type=submit]')]
                   .find(e => e.offsetParent
                              && /^save$/i.test((e.innerText || e.value || '')
                                 .trim()));
                 if (!b) return {no: 1};
                 if (b.disabled) return {off: 1};
                 b.setAttribute('data-ans-save', '1');
                 return {ok: 1}; }""")
    except Exception as e:     # noqa: BLE001
        return {"saved": False, "id": "",
                "why": "could not look for Save (%s)" % type(e).__name__}
    if state.get("no"):
        return {"saved": False, "id": "", "why": "no Save on the create form"}
    if state.get("off"):
        # WHICH BOXES, not just "disabled". A refusal that does not name the
        # box is a day of guessing -- that is how this took a week.
        bad = page.evaluate(
            """() => [...document.querySelectorAll('.ng-invalid')]
                 .filter(e => e.tagName === 'INPUT' || e.tagName === 'SELECT')
                 .map(e => (e.name || e.id || e.type || '?'))
                 .slice(0, 8)""")
        return {"saved": False, "id": "",
                "why": "Apex kept Save disabled. It will not accept: %s"
                       % (", ".join(bad) or "nothing it will name")}
    try:
        page.click("[data-ans-save]", timeout=8000)
    except Exception as e:     # noqa: BLE001
        return {"saved": False, "id": "",
                "why": "could not press Save (%s)" % type(e).__name__}
    # APEX GOES TO THE NEW RECORD, and its id is in the address. That is the
    # id to complete them with, and the only one that is certainly theirs.
    for _ in range(40):
        page.wait_for_timeout(500)
        url = str(page.url or "")
        m = re.search(r"/employees/(\d+)/", url)
        if m:
            log("    created and saved (%s)" % user)
            return {"saved": True, "id": m.group(1), "why": ""}
    return {"saved": False, "id": "",
            "why": "pressed Save and Apex never opened the new record"}
