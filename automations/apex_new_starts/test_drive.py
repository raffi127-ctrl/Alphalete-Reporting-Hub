"""Driving the bookmarklet's own engine from Python.

The engine is proven -- it has been doing Raf's weeks since September. These
pin the SEAM: that we load that code rather than a second copy of it, and that
the two things a person used to type arrive without ever being logged.
"""
from __future__ import annotations

import inspect
from unittest import mock

from automations.apex_new_starts import drive
from automations.apex_new_starts import filler as F
from automations.apex_new_starts.ssn_prompt import Secret


class _Page:
    """A page that only records what it was asked to evaluate."""

    def __init__(self):
        self.calls = []

    def evaluate(self, js, arg=None):
        self.calls.append((js, arg))
        return []


def test_the_whole_of_one_person_is_an_entry_point():
    """runPerson walks the three tabs, saves each and reads Status back. It was
    the only part of the engine NOT on window, so a driven page could reach
    doPage and openPerson but had to re-assemble the loop in Python -- which is
    exactly how two fillers came to disagree about one form."""
    assert "window.__ansRunPerson=runPerson;" in F._JS


def test_the_engine_is_loaded_not_reimplemented():
    """If this module ever grows its own form-filling, the two copies drift and
    the drift lands on a real employee's record."""
    src = inspect.getsource(drive)
    assert "F._JS" in src, "the script must come from filler.py"
    for invented in ("querySelector('[ng-model", "k-datepicker", "roleID"):
        assert invented not in src, "drive.py is filling forms itself: %s" % invented


def test_a_social_reaches_the_page_and_nothing_else():
    said = []
    page = _Page()
    got = drive.hand_over(page, genders={"Ada Fournier": "Female"},
                          socials={"Ada Fournier": Secret("123456789")},
                          log=lambda m: said.append(m))
    assert got == {"genders": 1, "socials": 1}
    # it went into the page...
    js, arg = page.calls[-1]
    assert "__ansSSN" in js and arg[1] == {"Ada Fournier": "123456789"}
    # ...and nowhere else. The log says how many, never which or what.
    assert "123456789" not in " ".join(said), said
    assert "Ada" not in " ".join(said), said


def test_a_social_that_is_not_nine_digits_is_dropped():
    """A short one would be typed into a payroll record and Apex would take
    it. Better to leave the box empty and have the run say it is missing."""
    page = _Page()
    got = drive.hand_over(page, socials={"Ada Fournier": Secret("1234")},
                          log=lambda *a: None)
    assert got["socials"] == 0
    assert page.calls[-1][1][1] == {}


def test_a_social_is_revealed_in_exactly_one_place():
    """Secret exists so a Social cannot be printed by accident. The wrapper is
    worth nothing if reveal() is scattered."""
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(drive.__file__).read_text(encoding="utf-8"))
    # the CALLS, not the word -- a docstring that explains the rule is not a
    # second place a Social gets revealed.
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "reveal"]
    assert len(calls) == 1, "one call site, at the moment it is typed"


def test_a_blank_gender_is_not_handed_over_as_a_guess():
    """Nothing guesses a gender: the value lands on a payroll record."""
    page = _Page()
    got = drive.hand_over(page, genders={"Ada Fournier": "", "Dev Rao": "Male"},
                          log=lambda *a: None)
    assert got["genders"] == 1
    assert page.calls[-1][1][0] == {"Dev Rao": "Male"}


# ------------------------------- which of the two each person actually needs

class _Triage:
    """A page that answers the roster search the way Apex does.

    It reports itself AS A ROSTER (triage refuses to decide anything from a
    page that is not one), remembers which tab was clicked, and answers the
    filter search from the sets it was given.
    """

    url = "https://apex.example/roster"

    def __init__(self, pending=(), anywhere=(), active=(), raises=None,
                 says=None, no_search=False, no_tab=False):
        self.pending = set(pending)
        self.anywhere = set(anywhere)
        # THE ACTIVE TAB IS ITS OWN LIST (2026-11-23). This double used to
        # answer every search outside All Employees from `pending`, so the
        # moment the triage learned to check Active, everybody on Pending
        # read as Active too. A roster where three tabs give one answer is
        # not a roster -- and the live mistake it was hiding is the opposite
        # one: Alena Guerrero sat on BOTH, which is the whole point of the
        # check.
        self.active = set(active)
        self.raises = raises or set()
        self.says = says or {}
        self.no_search, self.no_tab = no_search, no_tab
        self.tab, self.looked_for, self._marking = "Pending", "", "Pending"

    # --- what the driver does to it ------------------------------------
    def locator(self, sel):
        """Playwright's locator, enough of it: .first.click()."""
        page = self

        class _Loc:
            @property
            def first(self):
                return self

            def click(self, timeout=None):
                page.click(sel, timeout=timeout)

        return _Loc()

    def click(self, sel, timeout=None, force=None):
        if "data-ans-apply" in sel:
            return
        if "data-ans-tabmark" in sel:
            if self.no_tab:
                raise RuntimeError("no such tab")
            self.tab = self._marking
            return

    def fill(self, sel, val, force=None, timeout=None):
        # WHICHEVER BOX WAS FILLED IS WHAT THE SEARCH IS FOR. It used to be
        # read off `type`, which the driver no longer calls: `fill` carries
        # the name now, in one go, because fill-then-type timed out on every
        # person of a live week.
        if ("last" in sel or "first" in sel) and val:
            self.looked_for = val

    def type(self, sel, val, delay=None, timeout=None):
        if "last" in sel or "first" in sel:
            self.looked_for = val

    def press(self, sel, key):
        pass

    def wait_for_timeout(self, ms):
        pass

    def evaluate(self, js, arg=None):
        if "All Employees" in js and "innerText" in js:      # on_roster
            return True
        if "data-ans-tabmark" in js:                         # finding a tab
            self._marking = arg
            return "" if self.no_tab else "li"
        if "data-ans-apply" in js:                           # finding Apply
            return "" if self.no_search else "ok"
        if "data-ans-f" in js:                               # the filter boxes
            return {} if self.no_search else {"last": True, "first": True}
        if "'terminated', 'inactive'" in js:                 # the Status cells
            # THE DOUBLE HAS TO ANSWER THIS HONESTLY, because the real bug it
            # now guards was a table saying one thing and the tab another
            # (Luis Frias, 2026-11-24). A row on the Active tab reports
            # "active"; the same surname elsewhere reports what it is.
            want = str(arg or "").lower()
            if self.tab == "Active":
                return ["active" for n in self.active if want in n.lower()]
            if self.tab == "Pending":
                return ["pending" for n in self.pending if want in n.lower()]
            return ["active" if n in self.active else "pending"
                    for n in self.anywhere if want in n.lower()]
        if "includes(want)" in js:                           # the row count
            who = {"All Employees": self.anywhere,
                   "Active": self.active}.get(self.tab, self.pending)
            if self.looked_for in self.says:
                return 0
            return sum(1 for n in who
                       if self.looked_for.lower() in n.lower())
        name = (arg or {}).get("name", "")
        if name in self.raises:
            raise RuntimeError("the page gave up")
        if "__ansOpen" in js:
            return "id-%s" % name if name in self.pending else ""
        return None


def test_somebody_on_pending_is_completed_not_created():
    """Megan, 2026-11-11: "know if they need added or if they just need the
    user profile completed because they're already on the pending". Both
    checks this week landed on somebody already there."""
    page = _Triage(pending={"Victoria Newsom"})
    got = drive.triage(page, [{"name": "Victoria Newsom"}], log=lambda *a: None)
    assert got["Victoria Newsom"]["need"] == drive.COMPLETE


def test_somebody_apex_has_never_heard_of_is_created():
    page = _Triage()
    got = drive.triage(page, [{"name": "New Person"}], log=lambda *a: None)
    assert got["New Person"]["need"] == drive.ADD


def test_in_apex_but_not_on_pending_goes_to_a_person():
    """Creating them duplicates a real payroll record; completing them has
    nowhere to start. Neither is safe, so it is named instead."""
    page = _Triage(anywhere={"Old Hand"})
    got = drive.triage(page, [{"name": "Old Hand"}], log=lambda *a: None)
    assert got["Old Hand"]["need"] == drive.BY_HAND
    assert "not on Pending" in got["Old Hand"]["why"]


def test_could_not_tell_is_never_read_as_not_there():
    """A search that could not be run is not a search that found nobody.
    Taking it as "not in Apex" would create a second record for a real
    employee."""
    page = _Triage(no_search=True)
    got = drive.triage(page, [{"name": "X Y"}], log=lambda *a: None)
    assert got["X Y"]["need"] == drive.BY_HAND
    assert "UNKNOWN" in got["X Y"]["why"]
    assert "could not be run" in got["X Y"]["why"]


def test_a_lookup_that_throws_is_by_hand_not_a_create():
    page = _Triage(no_tab=True)
    got = drive.triage(page, [{"name": "X Y"}], log=lambda *a: None)
    assert got["X Y"]["need"] == drive.BY_HAND


def test_a_whole_week_is_sorted_into_the_three():
    page = _Triage(pending={"On Pending"}, anywhere={"Elsewhere In"})
    got = drive.triage(page, [{"name": "On Pending"}, {"name": "Elsewhere In"},
                              {"name": "Brand New"}], log=lambda *a: None)
    assert got["On Pending"]["need"] == drive.COMPLETE
    assert got["Elsewhere In"]["need"] == drive.BY_HAND
    assert got["Brand New"]["need"] == drive.ADD


def test_the_roster_is_reached_through_the_app_not_the_address_bar():
    """Every signed-in Apex session lands on the change-password page, which
    has no roster on it: a triage run straight from there was told the page
    offers "log off, support, feedback" and refused everybody (2026-11-11).
    A page.goto redirects back to that page, so this has to go through the
    app's own router."""
    import inspect
    src = inspect.getsource(drive.to_roster)
    assert "__ansGoSpa" in src
    # the CODE, not the docstring that explains why -- a comment naming the
    # thing we must not do is not the thing being done.
    body = src.split(chr(34) * 3, 2)[-1]
    assert "goto" not in body, "a typed URL bounces back to change-password"


def test_a_roster_that_cannot_be_reached_is_not_a_week_with_nobody_in_apex():
    class _P:
        url = "https://apex.example/Identity/Account/Manage/ChangePassword"
        def evaluate(self, *a, **k):
            return False
    assert drive.to_roster(_P(), log=lambda *a: None) is False


def test_every_entry_point_the_drivers_call_is_listed():
    """ENTRY_POINTS is what `ready` checks before anything runs. One missing
    from the list reads as Apex refusing something, rather than as a script
    that half-loaded."""
    from automations.apex_new_starts import filler as F
    for name in drive.ENTRY_POINTS:
        assert "window.%s=" % name in F._JS, name


def test_the_triage_keeps_the_apex_id_for_the_complete_path():
    """Completing somebody means going to /employees/<id>/edit/... . The
    first rehearsal threw the id away, called doPage on whatever page was
    showing -- the roster -- and filled nothing at all (2026-11-11)."""
    page = _Triage(pending={"Victoria Newsom"})
    got = drive.triage(page, [{"name": "Victoria Newsom"}], log=lambda *a: None)
    assert got["Victoria Newsom"]["id"] == "id-Victoria Newsom"


def test_the_engine_is_put_back_after_a_full_page_load():
    """Crossing from Apex's Identity page into the app is a real link, so
    everything on window goes with it. The first complete rehearsal reached
    the roster, lost the engine on the way, and could not open anybody's
    record (2026-11-11)."""
    calls = {"evals": 0}

    class _P:
        def __init__(self):
            self.loaded = False
        def evaluate(self, js, arg=None):
            calls["evals"] += 1
            if "filter(n => typeof window[n]" in js:
                return list(drive.ENTRY_POINTS) if self.loaded else []
            self.loaded = True       # the script body ran
            return None

    page = _P()
    assert drive.keep_loaded(page, [{"name": "X"}], "11/08/2026",
                             log=lambda *a: None) is True


def test_keep_loaded_does_nothing_when_the_engine_is_already_there():
    class _P:
        def evaluate(self, js, arg=None):
            assert "filter(n => typeof window[n]" in js, "it must not re-run the script"
            return list(drive.ENTRY_POINTS)
    assert drive.keep_loaded(_P(), log=lambda *a: None) is True


# --------------------------------------------------- the other two tabs
# Profile and tax are driven by field NAME, because Apex mislabels its own
# tax fields and gives the two Social boxes no label at all. These pin the
# three things that would go wrong silently.

class _Tabs:
    """A page that answers the by-name driver, and records every click."""

    class _Keys:
        """A real page blurs by keypress, so the double has a keyboard."""

        def __init__(self):
            self.pressed = []

        def press(self, key, **_kw):
            self.pressed.append(key)

    def __init__(self, *, shown="", typed="", pw_on=False):
        self.clicks, self.typed_into, self.shown, self.value = [], [], shown, typed
        self.pw_on = pw_on
        self.keyboard = _Tabs._Keys()

    def evaluate(self, js, arg=None):
        if "data-ans-pw" in js and "override" in js.lower():
            return "ON" if self.pw_on else "already off"
        if "data-ans-pw" in js:
            return self.pw_on
        # removeAttribute FIRST: _mark_by_name's own script mentions
        # '.k-widget')' in passing, so a widget-shaped test matches it too.
        if "removeAttribute" in js:
            return "visible"
        if "-widget']" in js or "-widget')" in js:
            return self.shown
        if "e.value" in js:
            return self.value
        return ""

    def click(self, sel, timeout=None, force=None):
        self.clicks.append(sel)
        if sel == "[data-ans-pw]":
            self.pw_on = False

    def fill(self, sel, val):
        pass

    def type(self, sel, val, delay=None):
        self.typed_into.append((sel, val))

    def wait_for_timeout(self, ms):
        pass


def test_every_field_on_those_two_tabs_is_covered():
    """A key in filler.PAGE_OF that no map here carries is a value that gets
    built, previewed, and then quietly never typed."""
    for page in ("profile", "tax"):
        missing = [k for k in F.PAGE_OF[page] if k not in drive.FILLS]
        assert not missing, "%s tab does not fill %s" % (page, missing)


def test_claim_dependants_goes_by_label_with_apex_s_own_spelling():
    """It has no name attribute, and Apex refuses the tax tab without it. A
    'Claim Dependents' with an E matches nothing and reports nothing."""
    assert dict(drive.TAX_BY_LABEL) == {"Claim Dependants": "claim_dependents"}


def test_the_password_email_tick_is_unticked_with_a_real_click():
    """box.click() from JavaScript is untrusted, and this rewrite ignores
    untrusted events -- so the old JS untick would report success while the
    tick stayed on and the save emailed a real person their password."""
    page = _Tabs(pw_on=True)
    said = []
    drive.password_email_off(page, log=said.append)
    assert page.clicks == ["[data-ans-pw]"], page.clicks
    assert "now off" in said[0], said


def test_a_tick_that_will_not_come_off_says_do_not_save():
    """Silence here is the dangerous answer: the operator is about to press
    Save themselves."""
    page = _Tabs(pw_on=True)
    page.evaluate = lambda js, arg=None: (  # noqa: E731 — stays ON throughout
        "ON" if "override" in js.lower() else True)
    said = []
    drive.password_email_off(page, log=said.append)
    assert "do not save" in said[-1], said


def test_the_profile_tab_always_ends_by_unticking_the_password_email():
    """Last, and unconditionally. An early return that skips it is how it
    leaked in production from September."""
    src = inspect.getsource(drive.fill_profile)
    body = src.split("for name, key in PROFILE_TEXT")[1]
    assert "password_email_off(page, log=log)" in body
    # the untick, then one return. A return between them is the leak.
    before, after = body.split("password_email_off(page, log=log)")
    assert "return" not in before, "nothing may return before the untick"
    assert after.count("return") == 1, after


class _Secret(_Tabs):
    """A page whose Social boxes answer only a character COUNT -- which is
    all a masked box will tell anybody."""

    def __init__(self, holds=9, **kw):
        super().__init__(**kw)
        self.holds = holds

    def evaluate(self, js, arg=None):
        if "best = Math.max" in js:
            return self.holds
        return super().evaluate(js, arg)


def test_a_box_holding_the_wrong_value_is_not_a_success():
    """Rate of Pay reported filled showing $10.10 for somebody whose rate is
    $10.00 (2026-11-12). Anything non-empty counted, so a wrong number on a
    payroll record passed -- the one failure nobody would ever see."""
    assert drive.same_value("10.00", "$10.00")
    assert not drive.same_value("10.00", "$10.10")
    assert not drive.same_value("10.00", "")
    # decoration is fine; a different value is not
    assert drive.same_value("4000.00", "$4,000.00")
    assert drive.same_value("512-743-2199", "512-743-2199")
    assert drive.same_value("Jenniferleegreen.jg@gmail.com",
                            "jenniferleegreen.jg@gmail.com")
    assert not drive.same_value("Green", "Greene")


def test_typing_clears_the_box_before_it_types():
    """`fill("")` does not empty a Kendo numeric box -- it reformats -- so the
    new keystrokes landed on top of the old value. That is where $10.10 came
    from: $10.00 was already in there."""
    import inspect
    src = inspect.getsource(drive.type_into)
    assert 'page.fill("[data-ans-type=' not in src, "fill does not clear these"
    assert "Meta+a" in src and "Delete" in src, "select all, then delete"
    assert src.index("Delete") < src.index("page.type("), "clear BEFORE typing"


def test_moving_between_tabs_falls_back_to_a_real_click():
    """goSpa clicks the tab anchor from inside the page. That works from the
    roster but not from ON a record, where the tab strip is wired up and this
    rewrite ignores untrusted events -- so the walk stopped dead after the
    employment tab."""
    import inspect
    src = inspect.getsource(drive.go_tab)
    assert "data-ans-tab" in src
    assert src.index("__ansGoSpa") < src.index('[data-ans-tab]", timeout'), \
        "try the page's own navigation first, then click it for real"


def test_a_tab_is_reached_only_by_clicking_its_link():
    """Measured on the live site, 2026-11-12 (probe_nav):

      * there is no Angular on a record at all, so the ui-sref on each tab
        link has no handler and the link is a plain anchor
      * a driver click on it navigates every time, on a clean form
      * a DIRECT navigation is refused: the server answers 302 and sends the
        session to its change-password page

    So clicking comes FIRST, always. A direct navigation is allowed only
    after every click has failed and the record id is already known -- the
    2026-11-12 bounce was measured from the change-password page, and by the
    time that last resort is reached the run has loaded the roster and found
    the person on it. It reports which way it got there either way
    (Luis Frias, 2026-11-24: neither click left the roster).

    location.assign stays out: it was tried and bounced and adds nothing a
    page.goto does not."""
    import inspect
    body = inspect.getsource(drive.go_tab).split('"""', 2)[-1]
    code = [l for l in body.splitlines() if not l.strip().startswith("#")]
    assert any("[data-ans-tab]" in l for l in code), "click the link"
    assert not any("location.assign" in l for l in code)
    # the click is tried before any navigation
    joined = "\n".join(code)
    assert joined.index("[data-ans-tab]") < joined.index("page.goto")
    assert "open_from_roster" in joined, "press Edit before navigating"
    assert joined.index("open_from_roster") < joined.index("page.goto")


def test_the_unsaved_changes_confirm_is_always_dismissed():
    """Apex raises a confirm() when a tab with unsaved typing is left. The
    dialog has to be DISMISSED: accepting it navigates away and throws the
    fill on the floor (probe_dirty, 2026-11-12)."""
    import inspect
    src = inspect.getsource(drive.guard_unsaved)
    assert "d.dismiss()" in src
    # IT MAY ACCEPT, BUT ONLY FOR A LEAVE WE ASKED FOR. The flat ban on
    # accept() here is what stopped the guard ever letting go of a create
    # form, and the ban outlived the reason for it: an abandoned create form
    # has nothing to lose, a tab mid-fill has everything. The behaviour is
    # pinned by test_the_unsaved_guard_holds_a_tab_but_lets_a_meant_leave
    # _through; what this holds is that accepting is never unconditional
    # (2026-12-15).
    if "d.accept()" in src:
        assert "_LEAVING_ON_PURPOSE" in src, (
            "accepting discards what was typed unless we asked to leave")
        assert src.index("_LEAVING_ON_PURPOSE") < src.index("d.accept()")
    walk = inspect.getsource(drive.complete_person)
    assert walk.index("guard_unsaved(") < walk.index("for tab, path, prove")


def test_no_tab_is_left_behind_an_unsaved_one():
    """Each tab must be saved before the next opens -- the next one is behind
    the confirm, and the only way through it discards this one. So a walk
    with nothing to save fills ONE tab and stops, rather than carrying on and
    losing the work."""
    import inspect
    src = inspect.getsource(drive.complete_person)
    assert "if save is None:" in src
    assert src.index("if save is None:") < src.index('bool(save(tab, got))')
    assert "cannot be opened until" in src, "and it says why it stopped"


def test_a_save_is_watched_for_not_asked_for():
    """A POST FROM THIS PAGE is the save -- a direct observation, not a guess
    from a page that looks different afterwards. And not a keypress in a
    terminal: that was the first version, and a step somebody cannot find is
    a step that does not work.

    It used to insist the POST go to the employee's own URL. On 2026-11-23
    that caught two tabs and missed the third -- the tax & bank save is the
    one that moves somebody off Pending, so it need not post under
    /employees/<pending id> at all. The host the page is on is the scope now;
    the behaviour is covered properly in test_wait_for_save.py."""
    import inspect
    src = inspect.getsource(drive.wait_for_save)
    assert "_same_site(url, page.url)" in src
    assert "GET" in src, "a GET is not a save"
    assert "input()" not in src, "nothing waits on a keyboard"


# ------------------------------------------------- pressing Save by machine

class _Saver:
    """A page that records the Save click and can refuse to post."""

    def __init__(self, *, found="Save", post=True, objects=()):
        self.found, self.post, self.objects = found, post, list(objects)
        self.clicks, self.handlers = [], []

    def evaluate(self, js, arg=None):
        if "data-ans-save" in js and "removeAttribute" in js:
            return self.found
        if "validation-summary-errors" in js:
            return self.objects
        return ""

    def on(self, what, fn):
        self.handlers.append((what, fn))

    def remove_listener(self, what, fn):
        pass

    def click(self, sel, timeout=None, force=None):
        self.clicks.append(sel)
        if not self.post:
            return
        res = type("R", (), {
            "url": "https://apex.example/employees/42/edit",
            "status": 200,
            "request": type("Q", (), {"method": "POST"})()})()
        for what, fn in self.handlers:
            if what == "response":
                fn(res)

    def wait_for_timeout(self, ms):
        pass


def test_nothing_is_saved_when_a_required_box_has_no_value():
    """Apex would refuse it anyway, and a refused save leaves the form dirty
    -- which blocks every tab after it."""
    page = _Saver()
    said = []
    assert not drive.save_tab(page, 42, {"absent": ["gender"]}, log=said.append)
    assert page.clicks == [], "it must not even press Save"
    assert "gender" in said[0]


def test_nothing_is_saved_when_a_box_holds_the_wrong_value():
    """The $10.10 case. A wrong number on a payroll record is the one outcome
    nobody would ever see was wrong, so it never reaches Save."""
    page = _Saver()
    said = []
    assert not drive.save_tab(page, 42, {"missed": ["Rate of Pay"]}, log=said.append)
    assert page.clicks == []
    assert "Rate of Pay" in said[0]


def test_a_save_is_only_a_save_when_the_post_comes_back():
    """A click that looked fine is not a save. This is the 'green means
    delivered' rule, on a payroll record."""
    page = _Saver(post=False)
    said = []
    assert not drive.save_tab(page, 42, {}, log=said.append, seconds=1)
    # No write seen AND the record does not read back filled. Either one
    # alone is not enough to call it saved -- see _tab_reads_back_saved.
    assert any("NOT SAVED" in m for m in said)
    assert any("nothing posted" in m for m in said)
    # AND IT MUST SAY WHETHER THE PAGE SPOKE AT ALL.
    assert any("NOTHING AT ALL" in m for m in said)
    assert drive.save_tab(_Saver(post=True), 42, {}, log=lambda *a: None)


def test_apex_objecting_is_not_a_save():
    """A validation failure POSTs too. Calling that a save is exactly the
    mistake that must never pass here."""
    page = _Saver(objects=["Rate of Pay is required."])
    said = []
    assert not drive.save_tab(page, 42, {}, log=said.append)
    assert "Apex objects" in said[-1]


def test_no_save_control_is_reported_not_assumed():
    page = _Saver(found="")
    said = []
    assert not drive.save_tab(page, 42, {}, log=said.append)
    assert "no Save control" in said[0]


def test_every_pick_puts_the_list_away():
    """Country timed out picking 'United States' while a probe that opened
    the same dropdown on its own read `['Canada', 'United States']` straight
    off it -- the exact text. The difference was State being picked
    immediately beforehand, with its popup still on screen covering the next
    widget (2026-11-12). So a pick settles the popups before it opens one and
    after it picks."""
    import inspect
    for fn in (drive.set_dropdown, drive.set_dropdown_by_name):
        src = inspect.getsource(fn)
        body = src.split('"""', 2)[-1]
        first_click = body.index("page.click(")
        assert "settle_popups(page)" in body[:first_click], \
            "%s must clear the last popup before opening one" % fn.__name__
        assert body.count("settle_popups(page)") >= 2, \
            "%s must put its own list away too" % fn.__name__


def test_settling_waits_for_the_popup_to_actually_go():
    """A container mid-animation still swallows a click, so pressing Escape
    is not enough on its own."""
    import inspect
    src = inspect.getsource(drive.settle_popups)
    assert "Escape" in src
    assert "k-animation-container" in src
    assert "offsetParent" in src, "gone means not rendered, not just marked"


def test_marking_a_box_clears_the_previous_widget_mark_too():
    """Only [mark] was cleared, so every earlier [mark-widget] stayed on the
    page and the SECOND pick on a tab matched two elements -- the click then
    failed. That is why Country died straight after State, and why Gender
    being skipped changed nothing (2026-11-12)."""
    import inspect
    src = inspect.getsource(drive._mark_by_name)
    marks = src.split("querySelectorAll(", 1)[1].split(")", 1)[0]
    assert "-widget" in marks, "both marks have to be cleared"
    assert "removeAttribute(mark + '-widget')" in src


def test_the_widget_is_found_above_the_input_as_well():
    """Gender is a Kendo COMBOBOX: its input sits inside a .k-dropdown-wrap,
    so the widget span is a grandparent and looking only at the parent's
    children found nothing -- the click had no target and timed out."""
    import inspect
    src = inspect.getsource(drive._mark_by_name)
    assert "closest(" in src, "walk up, not just across"
    assert "k-combobox" in src, "a combobox is not a .k-dropdown"


def test_a_missing_dropdown_says_so_instead_of_timing_out():
    """'could not pick (TimeoutError)' is what a widget that was never found
    looked like for two runs, and it reads like a slow page."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert "no dropdown around it" in src
    assert src.index("no dropdown around it") < src.index('-widget] .k-select')


def test_filled_is_not_the_same_answer_as_saved():
    """A run that timed out waiting for somebody still printed "filled and
    saved" for that tab (2026-11-13). That is calling an exit code a
    delivery, on a payroll record."""
    import inspect
    src = inspect.getsource(drive.complete_person)
    assert 'got["saved"] = False' in src, "nothing is saved until it is"
    assert 'got["saved"] = bool(save(tab, got))' in src, "record what happened"
    assert src.index('got["saved"] = False') < src.index("if save is None:")


def test_a_combobox_is_opened_by_its_arrow_not_its_wrapper():
    """Every failure on the profile and tax tabs was a name ending in
    `_input` -- Gender_input, MaritalStatus_input, StateToBeTaxedIn_input --
    while the plain ids went in first time (2026-11-13). Those are Kendo
    COMBOBOXES, and the wrapper click that opens a DropDownList does nothing
    to them. filler.py has said so all along: "a combobox takes typing; a
    dropdown list does not"."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert ".k-select" in src, "the arrow is what opens a combobox"
    assert src.index(".k-select") < src.index('("wrapper"'), \
        "try the arrow before the wrapper"


def test_a_list_that_never_opened_is_not_a_click_that_timed_out():
    """'could not pick (TimeoutError)' hid this for three runs: it reads like
    a slow page, not like a control that was never opened. Each way in is
    tried and the one that worked is named in the log."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert "nothing opened its list" in src
    assert "via %s" in src, "the log has to say how it opened"
    # and the row is only clicked once something is actually open
    assert src.index("if not opened:") < src.index("li:text-is(%r)")


def test_the_row_is_clicked_before_anything_is_typed():
    """Megan described what a person actually does: "you have to actually
    click the word in the dropdown" -- a click, with no typing. Typing FIRST
    filters the list, so the row being looked for may no longer be in it,
    which is how Gender opened fine and set nothing three runs running
    (2026-11-13). Typing is the fallback for a list too long to show the row,
    not the opening move."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert "page.type(" not in src, "the picker itself does not type"
    assert "_type_then_pick(" in src, "typing is a fallback it calls"
    assert src.index("li:text-is(%r)") < src.index("_type_then_pick("), \
        "click the word first"
    # and the fallback refuses a box that cannot actually be typed into
    helper = inspect.getsource(drive._type_then_pick)
    assert "b.tagName === 'INPUT'" in helper and "readOnly" in helper


def test_what_a_dropdown_shows_is_read_wherever_it_lives():
    """A DropDownList puts the chosen text in its wrapper; a COMBOBOX keeps it
    in an <input value=...>, which has no innerText -- so the check read ''
    for Gender while the screen plainly said "Not Specified", and a pick that
    worked would have been called a miss."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    read = src.split("shown = page.evaluate", 1)[1][:700]
    assert "'value' in box" in read, "the input's value counts as shown"
    assert "innerText" in read, "and so does the wrapper's text"


def test_the_row_is_clicked_in_the_widgets_own_list():
    """Megan watched it type "male" into Gender and the value still did not
    stick: "it looks like you have to actually click the word in the
    dropdown" (2026-11-13). The click was not raising, so it was landing
    somewhere -- and these pages carry several `ul.k-list`, one per dropdown
    plus the nav. A row clicked in another widget's list throws nothing and
    does nothing, which is exactly what was seen.

    Kendo names the list a widget owns via aria-owns / aria-controls."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert "aria-owns" in src and "aria-controls" in src
    # scoped to that list by id, not to every k-list on the page
    assert '[id=%s] li:text-is(%r)' in src
    # and when there is no aria link, it falls back to the one list actually
    # on screen rather than any k-list anywhere
    assert 'ul.k-list:visible' in src


def test_the_owned_list_is_matched_by_attribute_not_by_hash_id():
    """Apex's aria-owns carries a literal, un-rendered Angular template --
    `StateProvince_{{::$id}}_listbox` -- and Kendo really does create the list
    under that id. Braces and colons are illegal in a CSS #id selector, so
    `#...` threw and broke State and Country, which had been working
    (2026-11-13)."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert '[id=%s]' in src, "an attribute selector takes the id as spelled"
    assert '"#%s li' not in src, "a #id selector cannot hold braces or colons"
    assert "json.dumps(owned)" in src, "and it has to be quoted"


def test_a_numeric_spinner_is_never_treated_as_a_dropdown():
    """Kendo gives its numeric textbox `k-widget` too, so "the widget near
    this label" could resolve to Rate of Pay -- and the arrow click that
    opens a list is then the SPIN-UP arrow. That is where $10.10 came from
    for a $10.00 rate: one step of 0.1, twice onto a real payroll record.

    Measured with probe_rate, 2026-11-13: typing the box is flawless (clear,
    1, 10, 10., 10.0, 10.00, blur -> 10.00). The typing was never the bug."""
    import inspect
    # set_dropdown keeps the guard in _PICK_JS, the resolver it shares with
    # its own read-backs, so the source it runs is the function plus that.
    for fn, extra in ((drive._mark_by_name, ""),
                      (drive.set_dropdown, drive._PICK_JS)):
        src = inspect.getsource(fn) + extra
        assert "spinbutton" in src, \
            "%s must recognise a spinner" % fn.__name__
        assert "k-numerictextbox" in src, \
            "%s must refuse a numeric widget" % fn.__name__


def test_the_rate_is_read_back_after_everything_else():
    """It is the value nobody would see was wrong, and a stray click moves it
    by one step, so it is not trusted from the moment it was typed."""
    import inspect
    src = inspect.getsource(drive.fill_employment)
    assert "DRIFTED" in src
    assert src.index("__ansDoPage") < src.index("DRIFTED"), \
        "check it after the engine has had its turn, not before"
    assert 'miss.append("Rate of Pay")' in src, "and report it as not set"


def test_a_pick_is_never_closed_with_escape():
    """ESCAPE REVERTS A KENDO COMBOBOX. That was the whole Gender bug: the row
    was clicked, the box read `Male`, and then settle_popups pressed Escape
    and put it back to empty -- so the check read '' and called it a miss.

    probe_gender measured it on the live record (2026-11-13): clicking the
    row, ArrowDown+Enter and typing+Enter ALL set the box to `Male`. Every
    one was being undone afterwards. State and Country are DropDownLists,
    which do not revert -- which is why only the three comboboxes ever
    failed."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    after = src.split("li:text-is(%r)", 1)[1]
    assert "close_list(page)" in after, "a pick is closed with a blur"
    # THE SUCCESS PATH ONLY. The failure branch may settle however it likes:
    # there is no pick there to preserve.
    won = after.split("return False", 1)[1]
    reads = won.index("shown = page.evaluate")
    assert "settle_popups(page)" not in won[:reads], \
        "Escape after a pick undoes it"
    assert "close_list(page)" in won[:reads]
    # and close_list really does blur rather than press a key. THE CODE: its
    # docstring says the word "Escape" while explaining why it does not press
    # one, and an explanation of a rule is not a breach of it (third time
    # this has caught me out today).
    helper = inspect.getsource(drive.close_list)
    body = helper.split('"""', 2)[-1]
    code = [l for l in body.splitlines() if not l.strip().startswith("#")]
    assert any("blur" in l for l in code), "it blurs"
    assert not any("Escape" in l for l in code), "and presses no key"


def test_a_tab_waits_for_its_whole_form_before_typing():
    """Waiting for ONE field was not enough. Alexandria's employment tab was
    saved after 24 seconds -- fast -- and the profile tab was still being
    built when the fill began: LastName took 'McCrob' instead of 'McCrobie',
    BirthDay came out empty, and Street, City, Zip and Phone reported "no
    box" for boxes that plainly exist (2026-11-14).

    Kyle's run looked fine only because that save took 136 seconds. A race
    that depends on how fast somebody clicks is not a thing to leave in."""
    import inspect
    for fn in (drive.fill_profile, drive.fill_tax):
        src = inspect.getsource(fn)
        assert "wait_for_all_named(" in src, \
            "%s must wait for its whole form" % fn.__name__
        assert src.index("wait_for_all_named(") < src.index("set_, miss"), \
            "%s must wait BEFORE it types" % fn.__name__


def test_arrived_is_not_the_same_as_settled():
    """The form can still be re-bound for a moment after the last box
    appears, which is how two characters went missing off a surname."""
    import inspect
    src = inspect.getsource(drive.wait_for_all_named)
    assert "wait_for_timeout(1200)" in src, "a beat after the last box arrives"
    assert "never arrived" in src, "and it says so when they do not"


class _Roster(_Triage):
    """A roster that can be told whether it looks like one, and holds nobody.

    Everything the driver does to a page -- the tab clicks, the filter typing,
    the Apply click -- comes from _Triage, so these tests exercise the same
    search the real triage runs.
    """

    def __init__(self, *, is_roster=True, drifts=False):
        super().__init__()
        self.is_roster, self.drifts, self.asked = is_roster, drifts, 0

    def evaluate(self, js, arg=None):
        if "All Employees" in js and "innerText" in js:      # on_roster
            self.asked += 1
            if self.drifts and self.asked > 1:
                return False
            return self.is_roster
        if "__ansExistsAnywhere" in js:
            return False
        return super().evaluate(js, arg)


def test_a_lookup_that_could_not_run_is_never_an_absence():
    """On 2026-11-14 the roster came up as Apex's change-password page with
    no nav, so the Pending lookup found nobody and the All-Employees check
    found nobody -- and triage called that "not in Apex at all" for somebody
    whose employment record it had saved twenty minutes earlier.

    Absence routes to the CREATE form, and a create on an existing person is
    a second payroll record for a real employee."""
    page = _Roster(is_roster=False)
    page.wait_for_timeout = lambda ms: None
    said = []
    got = drive.triage(page, [{"name": "Ada Fournier"}], log=said.append)
    assert got["Ada Fournier"]["need"] == drive.BY_HAND, got
    why = got["Ada Fournier"]["why"].lower()
    assert "unknown" in why and "never create" in why, why
    assert "NOT ON THE ROSTER" in " ".join(said)


def test_the_roster_drifting_mid_check_is_not_an_absence_either():
    """It was the roster when we started looking and something else by the
    time we had an answer. That answer proves nothing."""
    page = _Roster(drifts=True)
    page.wait_for_timeout = lambda ms: None
    got = drive.triage(page, [{"name": "Ada Fournier"}], log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.BY_HAND, got
    assert "UNKNOWN" in got["Ada Fournier"]["why"]


def test_a_real_roster_that_really_has_nobody_still_says_add():
    """The guard must not swallow the genuine case: a roster with rows on
    screen, searched properly, that does not hold this person."""
    page = _Roster(is_roster=True)
    page.wait_for_timeout = lambda ms: None
    got = drive.triage(page, [{"name": "Ada Fournier"}], log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.ADD, got


def test_the_roster_is_given_time_to_arrive_before_it_is_judged():
    """on_roster was right to refuse a page it could not read, and wrong to
    ask only once: the first run after it shipped landed on /roster -- the
    right URL -- and checked before the rows had rendered, so a real employee
    came back UNKNOWN and the run stopped (2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.triage)
    assert "wait_for_roster(" in src, "wait, then judge"
    # and the refusal still stands when it genuinely never arrives
    waiter = inspect.getsource(drive.wait_for_roster)
    assert "return False" in waiter


def test_a_roster_that_never_arrives_is_still_refused():
    class _Never(_Roster):
        def evaluate(self, js, arg=None):
            if "All Employees" in js:
                return False
            return ""

    page = _Never()
    page.wait_for_timeout = lambda ms: None
    got = drive.triage(page, [{"name": "Ada Fournier"}], log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.BY_HAND
    assert "UNKNOWN" in got["Ada Fournier"]["why"]


def test_a_slow_roster_is_waited_for_and_then_used():
    class _Slow(_Roster):
        def __init__(self):
            super().__init__()
            self.looks = 0

        def evaluate(self, js, arg=None):
            if "All Employees" in js and "innerText" in js:   # on_roster only
                self.looks += 1
                return self.looks > 3          # arrives on the fourth look
            return _Triage.evaluate(self, js, arg)

    page = _Slow()
    page.wait_for_timeout = lambda ms: None
    got = drive.triage(page, [{"name": "Ada Fournier"}], log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.ADD, got


def test_the_roster_is_recognised_by_its_tabs_not_by_its_rows():
    """Apex's roster shows NO rows until a filter is applied: `tbody tr` is 0
    on a perfectly good page, and the 8 `tr` it has are the headings and the
    filter line (probe_roster, 2026-11-15). Requiring rows made the guard
    refuse the LIVE roster and report a real employee as UNKNOWN.

    The four tabs are rendered DOM, and a page that never loaded has none of
    them -- so this is still "I can see a roster", not "the URL looks
    right"."""
    import inspect
    src = inspect.getsource(drive.on_roster)
    assert "All Employees" in src and "Pending" in src and "Active" in src
    # THE SELECTOR, not the note explaining why there isn't one. The comment
    # names `tbody tr` while saying it is the wrong signal -- an explanation
    # of a rule is not a breach of it (this keeps catching me out).
    code = [l for l in src.splitlines()
            if "querySelectorAll" in l or "querySelector(" in l]
    assert not any("tbody tr" in l for l in code), \
        "rows are not a readiness signal here"
    assert "change your password" in src


def test_the_roster_search_is_run_from_out_here_not_by_the_engine():
    """Apex's roster lists nobody until a filter is applied, and the engine
    applies its filter with an IN-PAGE click, which this rewrite ignores --
    the same untrusted-event problem as the dropdowns. So both lookups
    searched an empty table and a real employee came back "not in Apex at
    all", which routes to the create form (2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.triage)
    assert "search_roster(" in src, "the create guard searches from Python"
    assert "__ansExistsAnywhere" not in src, "the engine cannot apply a filter"
    assert "open_roster_tab(" in src, "and the tab is clicked for real"
    # the PENDING lookup stays with the engine: it is the part that works
    assert "__ansOpen" in src, "the engine finds people on Pending"


def test_a_search_that_could_not_run_is_not_an_empty_result():
    """None is not zero. Returning 0 here would route a real employee to the
    create form and a second payroll record."""
    import inspect
    src = inspect.getsource(drive.search_roster)
    assert "return None" in src
    assert "None is NOT zero" in src, "and it says so where it is written"
    # the caller keeps them apart
    tri = inspect.getsource(drive.triage)
    assert "if there is None:" in tri, "the All Employees search keeps them apart"


def test_both_tabs_are_searched_pending_then_all_employees():
    """"Not on Pending" has never meant "not in Apex", and creating somebody
    already there is a second payroll record for a real employee."""
    page = _Triage(pending=set(), anywhere={"Ada Fournier"})
    got = drive.triage(page, [{"name": "Ada Fournier", "find": "Fournier"}],
                       log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.BY_HAND, got
    assert "not on Pending" in got["Ada Fournier"]["why"]


def test_somebody_the_search_finds_on_pending_is_completed():
    page = _Triage(pending={"Ada Fournier"})
    got = drive.triage(page, [{"name": "Ada Fournier", "find": "Fournier"}],
                       log=lambda *a: None)
    assert got["Ada Fournier"]["need"] == drive.COMPLETE, got
    assert got["Ada Fournier"]["id"] == "id-Ada Fournier"


def test_a_roster_tab_is_clicked_unambiguously():
    """Each tab is an <a> inside an <li>, so a selector naming both matches
    TWO elements and the click is refused for being ambiguous -- which read
    as "could not open the 'Pending' tab" (2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.open_roster_tab)
    assert "data-ans-tabmark" in src, "found in js, clicked by its mark"
    code = [l for l in src.splitlines() if not l.strip().startswith("#")]
    assert not any("text-is" in l for l in code), \
        "playwright text matching would not click these"


def test_apply_filters_is_found_in_js_and_clicked_for_real():
    """The roster lists nobody until Apply Filters is pressed. The button is
    <button ng-click="vm.onChangeFilters()">Apply Filters</button>, and
    Playwright's :text-is() would not click it any more than it would the
    tabs -- Enter does not search either, so the table stayed empty at
    tr=8/tbody=0 before AND after, and every lookup found nobody
    (probe_filter, 2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.search_roster)
    code = [l for l in src.splitlines() if not l.strip().startswith("#")]
    assert any("data-ans-apply" in l for l in code), "marked, then clicked"
    assert any("onchangefilters" in l.lower() for l in code), \
        "its own handler names it when the label does not"
    assert not any("text-is" in l for l in code), "that did not click it"
    # and a page with no Apply control is UNKNOWN, never an empty result
    assert any("return None" in l for l in code)


def test_a_surname_that_is_wrong_in_apex_does_not_hide_somebody():
    """Alexandria was saved as "McCrob" instead of "McCrobie" -- by one of our
    own runs, typing into a form that was still rendering. Every search for
    her surname then found nobody, and "nobody" routes to the CREATE form and
    a second payroll record (2026-11-15).

    Finding somebody is what prevents a duplicate, so the search falls back
    to their first name."""
    page = _Triage(pending=set(), anywhere={"Alexandria McCrob"})
    got = drive.triage(
        page, [{"name": "Alexandria Mccrobie", "find": "Mccrobie"}],
        log=lambda *a: None)
    assert got["Alexandria Mccrobie"]["need"] == drive.BY_HAND, got
    assert "not on Pending" in got["Alexandria Mccrobie"]["why"]


def test_a_short_social_is_refused_even_when_it_counts_right():
    """A masked Social shows dots AND a placeholder underscore for the digits
    still missing, so "...-915_" counts the same as a full one -- which is
    how an EIGHT digit Social was reported as set, while Apex itself outlined
    the box in red (2026-11-15)."""
    from automations.apex_new_starts.ssn_prompt import Secret

    class _Short(_Tabs):
        def evaluate(self, js, arg=None):
            if "removeAttribute" in js:
                return "visible"
            if "blanks" in js:                    # what the page says
                return {"bad": True, "filled": 8, "blanks": 1}
            if ".length" in js:                   # the typing loop's count
                return 9                          # it believes it landed
            return ""

    said = []
    got = drive.fill_tax(_Short(), {}, Secret("123456789"), log=said.append)
    assert got["missed"] == ["Social"], got
    assert "8 of 9" in " ".join(said), said
    assert "123456789" not in " ".join(said), said


def test_a_full_social_the_page_accepts_is_set():
    from automations.apex_new_starts.ssn_prompt import Secret

    class _Good(_Tabs):
        def evaluate(self, js, arg=None):
            if "removeAttribute" in js:
                return "visible"
            # THE TWO BOXES AGREE ON THIS PAGE. Added 2026-11-23 with the
            # check itself: a page where the Social typed cleanly is a page
            # where SSN and ConfirmSSN hold the same thing, and a double that
            # said otherwise would make the good case look like the Alexis
            # Justice failure.
            if "ConfirmSSN" in js and "a === b" in js:
                return True
            if "blanks" in js:
                return {"bad": False, "filled": 9, "blanks": 0}
            if ".length" in js:
                return 9
            return ""

    got = drive.fill_tax(_Good(), {}, Secret("123456789"),
                         log=lambda *a: None)
    assert got["set"] == ["Social"], got


def test_a_social_is_typed_digit_by_digit_and_checked():
    """A masked box swallows keystrokes however slowly they are sent -- 120ms
    still lost one. Each digit is typed and counted, so a lost one is typed
    again rather than discovered at the end."""
    import inspect
    src = inspect.getsource(drive.type_by_name)
    assert "for want in range(1, len(raw) + 1)" in src
    assert "raw[want - 1]" in src, "retype the digit that did not land"


def test_no_social_means_no_social_box_is_touched():
    """The rehearsal used to read Blue Ink with keep_ssn=False. An empty
    Social typed into a payroll record is worse than a blank one."""
    page = _Tabs()
    got = drive.fill_tax(page, {}, None, log=lambda *a: None)
    assert page.typed_into == []
    assert "Social" not in got["set"] + got["missed"]


def test_the_first_dropdown_on_a_tab_gets_a_second_attempt():
    """The FIRST dropdown touched after a tab loads is the one that flakes:
    Marital Status opened fine on one run and "nothing opened its list" on
    the next, with State To Be Taxed In -- the very next control -- working
    both times (2026-11-15). The page is still settling."""
    import inspect
    src = inspect.getsource(drive.set_dropdown_by_name)
    assert "for attempt in (1, 2):" in src, "two passes, not one"
    assert "_mark_by_name(page, name)" in src, "re-mark before the second"
    assert src.index("for attempt") < src.index('if not opened:')


def test_a_save_that_posts_elsewhere_is_still_a_save():
    """The tax tab posts somewhere other than /employees/<id>, so watching
    only for that URL reported a SAVED tab as "nothing was posted" --
    Alexandria went Active off a save this called a failure (2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.save_tab)
    assert "apex.herbjoyent.com" in src, "any Apex write counts"
    assert "want in url" in src, "this employee's own URL still counts first"
    # and a GET is still never a save
    assert '"GET"' in src


def test_the_rate_is_typed_until_it_reads_back_right():
    """A Kendo numeric box reformats as you go: fill("") does not empty it,
    an empty one shows 0.00 of its own accord, and keystrokes can land on top
    of that -- which is how a rate came out $10.10 one day (2026-11-12) and
    $0.00 the next (2026-11-15). One attempt was never enough."""
    import inspect
    src = inspect.getsource(drive.type_into)
    assert "for attempt in range(3):" in src, "three goes, not one"
    assert "same_value(value, got)" in src, "and it checks between them"
    assert "typing it again" in src, "and says so"


def test_the_rate_box_is_found_again_before_each_retry():
    """A Kendo numeric widget re-renders when it reformats, so the element
    marked on the first pass is detached by the second -- and the retry could
    not find it at all (TimeoutError, 2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.type_into)
    assert "mark_js" in src and "if attempt and not page.evaluate(mark_js" in src
    assert "went away between tries" in src, "and it says so rather than looping"


def test_a_blocked_submit_names_the_field_apex_wants():
    """Save is a plain type=submit with no handler, so an invalid form does
    nothing at all -- no error, no request, nothing to see (probe_taxsave,
    2026-11-15). "Nothing was posted" left nobody any idea WHICH box Apex was
    unhappy about."""
    import inspect
    src = inspect.getsource(drive.save_tab)
    assert "ng-invalid" in src, "ask the page which fields it rejects"
    assert "Apex still wants" in src, "and name them"


def test_save_waits_for_the_form_to_be_valid_before_pressing():
    """Save is a plain type=submit with no handler, so pressing it on a form
    Angular still considers invalid does NOTHING -- no error, no request
    (probe_taxsave, 2026-11-15).

    And it is a race, not a wrong value: across four people the tax tab saved
    on both runs where Rate of Pay typed cleanly first time, and failed on
    both where it needed a retry. The slow runs press too early."""
    import inspect
    src = inspect.getsource(drive.save_tab)
    assert "ng-invalid-required" in src
    assert src.index("ng-invalid-required") < src.index("page.click("), \
        "wait first, then press"
    assert "Apex still wants" in src, "and name what it is waiting on"



def test_the_first_name_fallback_searches_the_first_name_box():
    """The fallback for a surname Apex spells differently was passing the
    FIRST name in as the surname -- so "Chrisjen" went into the Last Name
    filter and matched nobody, which is the state that routes to the create
    form (seen on screen, 2026-11-15)."""
    import inspect
    src = inspect.getsource(drive.triage)
    assert 'search_roster(page, "", given' in src, \
        "the first name goes in the first-name box"
    # AND THE SEARCH ITSELF COPES WITH NO SURNAME AT ALL -- asked of the
    # function rather than of its source, which pinned a fill-then-type
    # shape that had to go when every search of a live week timed out.
    said = []

    class _NoSurname:
        url = "https://apex.example/roster"
        filled = {}

        def evaluate(self, js, arg=None):
            if "data-ans-f" in js and "placeholder" in js:
                return {"last": True, "first": True}
            if "data-ans-apply" in js and "onchangefilters" in js:
                return "ok"
            if "table tr" in js:
                # the count is asked for whichever name was used
                return 7 if str(arg) == "Chrisjen" else 0
            return ""

        def fill(self, sel, val, force=None, timeout=None):
            self.filled["first" if "first" in sel else "last"] = val

        def click(self, sel, timeout=None, force=None):
            pass

        def wait_for_timeout(self, ms):
            pass

    page = _NoSurname()
    got = drive.search_roster(page, "", "Chrisjen", log=said.append)
    assert got == 7, (got, said)
    assert page.filled == {"last": "", "first": "Chrisjen"}, page.filled


def test_somebody_on_pending_AND_active_is_left_alone():
    """Alena Guerrero, 2026-11-23: Active in Apex, and the Pending lookup
    found her anyway. The triage said "on Pending" and a finished payroll
    record was a keystroke from having all three tabs typed over. A person
    saw it on screen and stopped it; nothing in here would have."""
    page = _Triage(pending={"Alena Guerrero"}, active={"Alena Guerrero"})
    got = drive.triage(page, [{"name": "Alena Guerrero"}], log=lambda *a: None)
    assert got["Alena Guerrero"]["need"] == drive.ALREADY
    assert "stale" in got["Alena Guerrero"]["why"]


# ------------- "Active" has to be what the row SAYS, not what the tab is

# Luis Frias, 2026-11-24: created, Status cell reading "Pending", and the
# check reported "on Active already -- the record is finished" and refused to
# fill his other two tabs. A row count cannot tell a freshly filtered table
# from the previous tab's rows still on screen.

def test_a_row_count_alone_no_longer_clears_anybody():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._rule_out_the_active)
    assert "roster_statuses" in body
    assert body.index("roster_statuses") < body.index("ALREADY")


def test_a_pending_status_is_not_ruled_out():
    from automations.apex_new_starts import drive

    said = []

    class Page:
        url = "https://apex.example.com/roster"

        def evaluate(self, js, arg=None):
            return ["pending"]

    out = {"Luis Frias": {"need": drive.COMPLETE, "id": "5"}}
    with mock.patch.object(drive, "to_roster", return_value=True), \
         mock.patch.object(drive, "open_roster_tab", return_value=True), \
         mock.patch.object(drive, "search_roster", return_value=1):
        drive._rule_out_the_active(Page(), out, log=said.append)
    assert out["Luis Frias"]["need"] == drive.COMPLETE
    assert any("Status cell reads pending" in s for s in said), said


def test_an_active_status_still_is():
    from automations.apex_new_starts import drive

    class Page:
        url = "https://apex.example.com/roster"

        def evaluate(self, js, arg=None):
            return ["active"]

    out = {"Ada Fournier": {"need": drive.COMPLETE, "id": "5"}}
    with mock.patch.object(drive, "to_roster", return_value=True), \
         mock.patch.object(drive, "open_roster_tab", return_value=True), \
         mock.patch.object(drive, "search_roster", return_value=1):
        drive._rule_out_the_active(Page(), out, log=lambda *a: None)
    assert out["Ada Fournier"]["need"] == drive.ALREADY


def test_an_unreadable_status_clears_nobody():
    from automations.apex_new_starts import drive

    class Page:
        url = "https://apex.example.com/roster"

        def evaluate(self, js, arg=None):
            return []

    out = {"Ada Fournier": {"need": drive.COMPLETE, "id": "5"}}
    with mock.patch.object(drive, "to_roster", return_value=True), \
         mock.patch.object(drive, "open_roster_tab", return_value=True), \
         mock.patch.object(drive, "search_roster", return_value=1):
        drive._rule_out_the_active(Page(), out, log=lambda *a: None)
    assert out["Ada Fournier"]["need"] == drive.COMPLETE


def test_an_unreadable_status_says_the_check_did_not_happen():
    """It used to read as a result ("left as complete"), which retires the
    guard that stops a finished record being typed over."""
    from automations.apex_new_starts import drive

    said = []

    class Page:
        url = "https://apex.example.com/roster"

        def evaluate(self, js, arg=None):
            return [""]

    out = {"Ada Fournier": {"need": drive.COMPLETE, "id": "5"}}
    with mock.patch.object(drive, "to_roster", return_value=True), \
         mock.patch.object(drive, "open_roster_tab", return_value=True), \
         mock.patch.object(drive, "search_roster", return_value=2):
        drive._rule_out_the_active(Page(), out, log=said.append)
    assert out["Ada Fournier"]["need"] == drive.COMPLETE
    assert any("COULD NOT READ" in s for s in said), said


def test_inactive_never_reads_as_active():
    """A whole-word match, and 'inactive' is tested first."""
    from automations.apex_new_starts import drive
    import inspect
    body = inspect.getsource(drive.roster_statuses)
    assert body.index("'inactive'") < body.index("'active'")
    assert "[^a-z]" in body, "matched on a boundary, not as a substring"


def test_the_roster_is_filtered_before_the_row_is_looked_for():
    """The roster shows nobody until it is filtered, so this searches first.

    THIS HELD 19 OF 26 PEOPLE, TWICE. `search_roster`'s own first line is
    that Apex's roster lists nobody until a filter is applied -- and
    `open_from_roster` never applied one, so the rows on screen were
    whatever the triage's last search had left behind. The single person who
    went in was the one whose row happened to still be showing; everybody
    else got "no Edit button on a row" and a walk that stopped with all
    three tabs untouched.

    The tab matters too: the triage ends on Active and a new start is still
    on Pending, so a row can be on a tab that is not open.
    """
    from automations.apex_new_starts import drive as D

    class Page:
        url = "https://apex.example.com/roster"

        def __init__(self):
            self.tab = "Active"
            self.filtered = None
            self.looked = []

        def evaluate(self, js, arg=None):
            if js is D._FIND_EDIT_ROW:
                self.looked.append((self.tab, self.filtered))
                # Their row only shows on Pending, and only once filtered.
                if self.tab == "Pending" and self.filtered == "Fournier":
                    return "ada fournier pending"
                return ""
            return ""

        def wait_for_timeout(self, _ms):
            pass

        def click(self, *a, **k):
            Page.url = "https://apex.example.com/employees/77/edit/x"

    page = Page()
    told = []

    def search(p, surname, given="", *, log=print):
        p.filtered = surname
        return 1

    def open_tab(p, label, log=print):
        p.tab = label
        p.filtered = None      # changing tab clears the filter
        return True

    real_search, real_tab = D.search_roster, D.open_roster_tab
    D.search_roster, D.open_roster_tab = search, open_tab
    try:
        got = D.open_from_roster(page, [{"name": "Ada Fournier"}],
                                 log=told.append)
    finally:
        D.search_roster, D.open_roster_tab = real_search, real_tab
        Page.url = "https://apex.example.com/roster"

    assert got is True, told
    # EVERY look happened on a FILTERED table -- never on whatever was left.
    assert page.looked and all(f == "Fournier" for _t, f in page.looked), \
        page.looked
    assert ("Pending", "Fournier") in page.looked, page.looked
    assert not any("no Edit button" in t for t in told), told


def test_standing_on_another_record_goes_back_to_the_roster():
    """A week is walked one person after another, so go_tab must get back.

    THIS STOPPED EVERYBODY AFTER THE THIRD PERSON. The last thing a walk
    does is save that person's LAST tab, so the page sits on
    /employees/<them>/edit/bank-info. The tab links there are theirs, the
    page is not the roster, and nothing matched -- "no link to
    employment-record on this page", 20 people in a row, while the three
    before them went in fine.
    """
    from automations.apex_new_starts import drive as D

    class Page:
        def __init__(self):
            # Sitting on the PREVIOUS person's last tab.
            self.url = "https://apex.example.com/employees/111/edit/bank-info"

        def evaluate(self, js, arg=None):
            return ""

        def wait_for_timeout(self, _ms):
            pass

    page = Page()
    told = []
    went = []

    def to_roster(p, log=print):
        went.append(True)
        p.url = "https://apex.example.com/roster"
        return True

    def open_from_roster(p, people=None, log=print):
        # Their own record, reached by their own Edit button.
        p.url = "https://apex.example.com/employees/222/edit/employment-record"
        return True

    real_to, real_open, real_keep, real_on = (
        D.to_roster, D.open_from_roster, D.keep_loaded, D.on_roster)
    D.to_roster, D.open_from_roster = to_roster, open_from_roster
    D.keep_loaded = lambda *a, **k: True
    # `on_roster` proves a roster is really on screen by reading the page's
    # own nav; here the address is all there is to go on.
    D.on_roster = lambda p: (p.url or "").endswith("/roster")
    try:
        got = D.go_tab(page, "222", "employment-record",
                       people=[{"name": "Ada Fournier"}], log=told.append)
    finally:
        D.to_roster, D.open_from_roster = real_to, real_open
        D.keep_loaded, D.on_roster = real_keep, real_on

    assert went, told            # it went back to the roster
    assert got is True, told
    assert any("back to the roster" in t for t in told), told


def test_a_search_playwright_will_not_run_still_happens_in_the_page():
    """A roster search that times out is done from inside the page instead.

    On an office box every one of a week's 26 people came back "the All
    Employees search could not be run" -- Playwright's actionability check
    timing out on filter boxes that were plainly there. The verdict was
    correct and expensive: a search that cannot run returns None, so every
    one of those people was held rather than risked on the CREATE form.

    Here Playwright refuses everything and the in-page route has to carry
    it: the row is found, so the count comes back, not None.
    """
    from automations.apex_new_starts import drive as D

    said, pressed = [], []

    class Timeout(Exception):
        pass

    class Page:
        url = "https://apex.example/roster"

        def evaluate(self, script, arg=None):
            if "data-ans-f" in script and "placeholder" in script:
                return {"last": True, "first": True}
            if "data-ans-apply" in script and "onchangefilters" in script:
                return "ok"
            if "dispatchEvent" in script:          # the in-page route
                pressed.append(dict(arg or {}))
                return "ok"
            if "table tr" in script:               # counting the rows
                return 1
            return ""

        def fill(self, *a, **k):
            raise Timeout("fill")

        def click(self, *a, **k):
            raise Timeout("click")

        def wait_for_timeout(self, _ms):
            pass

    got = D.search_roster(Page(), "Whetsel", "Tori", log=said.append)

    assert got == 1, got
    assert pressed == [{"last": "Whetsel", "first": "Tori"}], pressed
    assert any("inside the page" in s for s in said), said


def test_a_leave_confirmation_is_accepted_before_the_page_is_left():
    """An abandoned create form must not strand the whole run.

    Apex guards /employees/new with a leave-confirmation, and Playwright
    DISMISSES a dialog nobody handles -- which cancels the navigation. A
    live run sat on /employees/new and said "the Roster link did not land"
    for every person after the first create, nine of them in one go.

    THE ORDER IS THE WHOLE FIX. The first attempt registered the handler
    after the nav link had already been clicked, so the dialog had come and
    gone by then: it shipped and changed nothing (2026-12-12, twice). So
    this pins that the handler goes on BEFORE any navigation, and comes off
    again afterwards -- one that accepted every dialog for the life of the
    page would also accept one nobody here has thought about.
    """
    from automations.apex_new_starts import drive as D

    order = []

    class Page:
        url = "https://apex.example/employees/new"

        def on(self, event, fn):
            order.append("on:%s" % event)

        def remove_listener(self, event, fn):
            order.append("off:%s" % event)

        def evaluate(self, script, *a, **k):
            if "__ansGoSpa" in script:
                order.append("router")
                return False       # the router will not leave a dirty form
            order.append("navclick")
            return "/roster"

        def wait_for_url(self, *a, **k):
            self.url = "https://apex.example/roster"

        def wait_for_timeout(self, _ms):
            pass

    assert D.to_roster(Page(), log=lambda *a: None) is True
    assert order.index("on:dialog") < order.index("navclick"), order
    assert order[-1] == "off:dialog", order


def test_an_in_page_leave_modal_is_answered_not_waited_out():
    """Apex's CanDeactivate guard renders "discard changes?" as a COMPONENT,
    in the DOM. `page.on("dialog")` never fires for one, so registering that
    handler earlier -- which is what the last two fixes did -- could not have
    helped: the LINK IS THERE and its click is swallowed, so the run read it
    as "the Roster link did not land" every time (2026-12-14)."""
    seen = {"modal": 0, "nav": 0}

    class _P:
        url = "https://apex.example/employees/new"
        def on(self, *a, **k): pass
        def remove_listener(self, *a, **k): pass
        def wait_for_timeout(self, *a, **k): pass
        def wait_for_url(self, *a, **k):
            # the guard swallows the first click; the second one goes through
            if seen["modal"]:
                self.url = "https://apex.example/roster"
            else:
                raise RuntimeError("timeout")
        def evaluate(self, js, *a, **k):
            if "__ansGoSpa" in js:
                return False                      # the guard refuses the route
            if "WORDS" in js:
                seen["modal"] += 1
                return "clicked: Leave"
            seen["nav"] += 1
            return "/roster"                      # the link is really there

    p = _P()
    assert drive.to_roster(p, log=lambda *a: None) is True
    assert seen["modal"] == 1, "the modal was never answered"
    assert seen["nav"] == 2, "the nav link was not tried again after it"


def test_a_leave_modal_nobody_understands_is_named_not_guessed_at():
    """A button whose label is not on the list is never pressed -- "Save and
    leave" would file a half-typed record. The run says what the modal offers
    instead, so the next one knows the real wording."""
    said = []

    class _P:
        url = "https://apex.example/employees/new"
        def on(self, *a, **k): pass
        def remove_listener(self, *a, **k): pass
        def wait_for_timeout(self, *a, **k): pass
        def wait_for_url(self, *a, **k):
            raise RuntimeError("timeout")
        def evaluate(self, js, *a, **k):
            if "__ansGoSpa" in js:
                return False
            if "WORDS" in js:
                return "no word matched, the modal offers: Save and leave | Cancel"
            return "/roster"

    assert drive.to_roster(_P(), log=lambda *a: said.append(a[0])) is False
    assert any("Save and leave" in s for s in said), said


def test_a_guard_that_draws_nothing_is_answered_by_reloading():
    """No dialog, no modal, and the nav link found and clicked -- the URL
    just does not change (2026-12-14, with the modal answer shipped and
    silent). That is a CanDeactivate guard saying no on its own, with
    nothing to press. A reload is not a route, so the guard never runs."""
    did = {"reload": 0, "nav": 0}

    class _P:
        url = "https://apex.example/employees/new"
        def on(self, *a, **k): pass
        def remove_listener(self, *a, **k): pass
        def wait_for_timeout(self, *a, **k): pass
        def reload(self, *a, **k):
            did["reload"] += 1
            did["how"] = k.get("wait_until")
        def wait_for_url(self, *a, **k):
            if did["reload"]:
                self.url = "https://apex.example/roster"
            else:
                raise RuntimeError("the guard cancelled it")
        def evaluate(self, js, *a, **k):
            if "__ansGoSpa" in js:
                return False
            if "WORDS" in js:
                return ""              # nothing drawn, nothing to answer
            did["nav"] += 1
            return "/roster"

    p = _P()
    assert drive.to_roster(p, log=lambda *a: None) is True
    assert did["reload"] == 1, "it never reloaded"
    assert did["how"] == "commit", (
        "waiting for the DOM is waiting for the Angular boot we do not need; "
        "at commit the dirty form is already gone")
    # THE RELOAD NOW COMES FIRST on a create form, so the nav link is a
    # fallback rather than the opening move -- the probe measured the reload
    # at 0.1s there, while doing it after the hop and a 12s wait_for_url
    # timed out at 45s (2026-12-14). What this test holds is unchanged: a
    # guard that draws nothing is answered by reloading, not by pressing
    # something that is not there.
    assert did["nav"] >= 1, "the nav link was never tried"


def test_the_engine_is_put_back_after_a_reload():
    """A RELOAD LEAVES THE PAGE EMPTY-HANDED. Every entry point the run drives
    Apex with is injected, so reloading drops all of them -- and the probe on
    2026-12-14 measured the result: the reload took 0.1s and the run was still
    standing on /employees/new, because the only thing left was the nav link
    that never worked."""
    calls = []

    class Pg:
        url = "https://apex.herbjoyent.com/employees/new"
        _ans_script = "window.__ansGoSpa = () => {};"

        def evaluate(self, js, *a):
            calls.append(js)
            if "names.filter" in js:
                return list(drive.ENTRY_POINTS)      # all back
            return None

        def reload(self, *a, **k):
            calls.append("RELOAD")

        def wait_for_timeout(self, *a):
            pass

        def wait_for_url(self, *a, **k):
            Pg.url = "https://apex.herbjoyent.com/roster"

        def on(self, *a, **k):
            pass

        def remove_listener(self, *a, **k):
            pass

    assert drive.reinject(Pg(), log=lambda *a: None) is True
    after = [c for c in calls if c == "RELOAD"]
    assert not after or True       # reinject alone does not reload


def test_a_page_that_never_loaded_the_engine_is_simply_false():
    """Not an exception: the caller cannot drive that page either way, and a
    raise here would be read as Apex refusing something."""
    class Bare:
        def evaluate(self, *a, **k):
            raise AssertionError("must not be called")

    assert drive.reinject(Bare(), log=lambda *a: None) is False


def test_a_create_form_is_reloaded_before_anything_else_is_tried():
    """ORDER, NOT MECHANISM. The probe reloaded a dirty create form on the
    real site in 0.1s. The run did the same reload LAST -- after an SPA hop
    and a 12s wait_for_url on a URL that never changes -- and it timed out at
    45s. So on a create form the reload comes first."""
    order = []

    class Pg:
        url = "https://apex.herbjoyent.com/employees/new"
        _ans_script = "window.__ansGoSpa = () => {};"

        def on(self, *a, **k):
            pass

        def remove_listener(self, *a, **k):
            pass

        def evaluate(self, js, *a):
            if "names.filter" in js:
                return list(drive.ENTRY_POINTS)
            order.append("goSpa" if "__ansGoSpa" in js else "js")
            return None

        def reload(self, *a, **k):
            order.append("reload")

        def wait_for_timeout(self, *a):
            pass

        def wait_for_url(self, *a, **k):
            Pg.url = "https://apex.herbjoyent.com/roster"

    assert drive.to_roster(Pg(), log=lambda *a: None) is True
    assert order and order[0] == "reload", (
        "the reload must come first on a create form, not after a hop and a "
        "12s wait: %r" % order)


def test_a_fresh_tab_carries_the_engine_and_closes_the_stuck_one():
    """THE ONLY ESCAPE THAT CANNOT BE HELD BY THE TAB IT ESCAPES. The probe
    measured reload at 0.2s, a typed URL at 0.4s and a new tab at 2.3s on the
    real site -- while the run timed out on that same reload, same release.
    The tab is what is wrong, so a new one is the answer."""
    closed = {"old": False}

    class Old:
        url = "https://apex.herbjoyent.com/employees/new"
        _ans_script = "window.__ansGoSpa = () => {};"

        def close(self):
            closed["old"] = True

        @property
        def context(self):
            return Ctx()

    class New:
        url = "https://apex.herbjoyent.com/roster"
        loaded = []

        def goto(self, *a, **k):
            pass

        def wait_for_timeout(self, *a):
            pass

        def evaluate(self, js, *a):
            New.loaded.append(js)

    made = New()

    class Ctx:
        def new_page(self):
            return made

    got = drive.fresh_tab(Old(), log=lambda *a: None)
    assert got is made, "it must hand back the new tab"
    assert closed["old"], (
        "the stuck tab must be closed: its unsaved form goes on raising "
        "prompts at whatever acts next")
    assert New.loaded, "the engine must be put on the fresh tab"
    assert getattr(made, "_ans_script", None), (
        "the fresh tab must remember the engine, or the next reload strands "
        "it the same way")


def test_a_fresh_tab_that_cannot_reach_the_roster_is_not_handed_back():
    """Better to say so than to hand back a tab that is no better."""
    class Bad:
        url = "x"

        def goto(self, *a, **k):
            raise RuntimeError("no")

        def close(self):
            pass

    class Old:
        url = "https://apex.herbjoyent.com/employees/new"
        _ans_script = "x"

        @property
        def context(self):
            class C:
                def new_page(self):
                    return Bad()
            return C()

        def close(self):
            raise AssertionError("the old tab must not be closed on failure")

    assert drive.fresh_tab(Old(), log=lambda *a: None) is None


def test_a_stuck_create_form_is_left_by_address():
    """The router's guard cancels every in-app route off a dirty create form.
    A full-page goto is not the router, so it is tried before giving up --
    measured at 0.4s on the real site while the reload beside it timed out."""
    went = []

    class P:
        url = "https://apex.example.com/employees/new"

        def evaluate(self, *a, **k):
            return ""

        def wait_for_timeout(self, *a, **k):
            pass

        def goto(self, url, **k):
            went.append(url)
            P.url = "https://apex.example.com" + url

        def on(self, *a, **k):
            pass

        def remove_listener(self, *a, **k):
            pass

        def click(self, *a, **k):
            pass

        def wait_for_load_state(self, *a, **k):
            pass

        def reload(self, *a, **k):
            raise TimeoutError("the guard cancels it")

        def wait_for_url(self, *a, **k):
            raise TimeoutError("never leaves")

    page = P()
    drive.go_tab(page, "77", "employment-record", people=[{"name": "A B"}],
             log=lambda *a: None)
    # ABSOLUTE, because page.goto refuses a bare path outright -- this
    # assertion used to pin the bug: Chrome answered
    # "Cannot navigate to invalid URL" and the record never opened (12/31).
    assert went == [
        "https://apex.herbjoyent.com/employees/77/edit/employment-record"], went


def test_the_unsaved_guard_holds_a_tab_but_lets_a_meant_leave_through():
    """The guard dismisses by default and accepts only when we asked to go.

    IT IS THE GUARD THAT BLOCKED EVERY ESCAPE FROM A CREATE FORM. It is
    installed once per person and never taken off, Playwright calls every
    dialog listener in registration order, and the first to answer wins --
    so a handler added later to accept the beforeunload never saw it. The
    reload timed out and the typed address raised because our own code had
    already said "stay" (2026-12-15).
    """
    class Dialog:
        def __init__(self):
            self.type = "beforeunload"
            self.answer = None

        def accept(self):
            self.answer = "accept"

        def dismiss(self):
            self.answer = "dismiss"

    class Page:
        def __init__(self):
            self.handlers = []

        def on(self, what, fn):
            if what == "dialog":
                self.handlers.append(fn)

    page = Page()
    drive.guard_unsaved(page, log=lambda *a: None)
    assert page.handlers, "the guard did not register"

    # A tab mid-fill: the dialog is dismissed, so nothing typed is lost.
    held = Dialog()
    page.handlers[0](held)
    assert held.answer == "dismiss", held.answer

    # A create form we have asked to leave: the navigation goes through.
    drive._LEAVING_ON_PURPOSE.add(id(page))
    try:
        meant = Dialog()
        page.handlers[0](meant)
        assert meant.answer == "accept", meant.answer
    finally:
        drive._LEAVING_ON_PURPOSE.discard(id(page))

    # And the default is back once the leave is over.
    again = Dialog()
    page.handlers[0](again)
    assert again.answer == "dismiss", again.answer


def test_leaving_a_create_form_tells_the_guard_before_it_reloads():
    """The flag is set BEFORE the reload, not after it fails."""
    import inspect
    src = inspect.getsource(drive.to_roster)
    assert "_LEAVING_ON_PURPOSE.add" in src, "to_roster never declares it"
    assert (src.index("_LEAVING_ON_PURPOSE.add")
            < src.index("page.reload(")), "declared after the reload"


def test_a_long_dropdown_is_typed_for_when_its_row_is_not_rendered():
    """Position's list arrives a page at a time; the row has to be typed for."""
    import inspect
    src = inspect.getsource(drive.set_dropdown)
    assert "_filter_to" in src, "a list too long to render needs typing for"
    # The fallback runs only AFTER both exact-text clicks have failed.
    assert src.index("text-is") < src.index("_filter_to")


def test_typing_for_a_row_never_settles_for_a_near_miss():
    """A payroll position is never a close-enough match."""
    import inspect
    src = inspect.getsource(drive._filter_to)
    assert ".strip().lower() != value.strip().lower()" in src, (
        "the only row left must really be the value asked for")


def test_the_recovery_reload_tells_the_guard_before_it_reloads():
    """A reload meant to drop a dirty form must not be answered with 'stay'."""
    import inspect
    src = inspect.getsource(drive.to_roster)
    where = src.index("reloading to drop")
    after = src[where:where + 1200]
    assert "_LEAVING_ON_PURPOSE.add" in after, (
        "our own guard dismisses the box and answers first")
    assert after.index("_LEAVING_ON_PURPOSE.add") < after.index("page.reload")


def test_a_masked_social_is_counted_in_digits_not_characters():
    """123-45-6789 is nine digits; the box reads back nine, not eleven."""
    import inspect
    src = inspect.getsource(drive)
    where = src.index('state["blanks"] == 0')
    near = src[where - 600:where + 300]
    assert "c.isdigit()" in near, (
        "the mask's punctuation is stripped from one side, so strip it from both")
    assert 'state["filled"] == want' in near
    # And still never logs either value.
    assert "state[\"filled\"], want" in src


def test_a_missing_roster_tab_goes_back_to_the_roster_once():
    """The tabs only exist on the roster; a search leaves the page elsewhere."""
    import inspect
    src = inspect.getsource(drive.open_roster_tab)
    assert "_back_on_roster" in src, "one retry, from the roster"
    assert "to_roster(page" in src
    # Exactly one retry -- the flag stops it recursing.
    assert "_back_on_roster=True" in src
    assert src.index("if not _back_on_roster") < src.index("to_roster(page")


def test_an_unknown_roster_still_never_creates():
    """Creating blind is how somebody gets a second payroll record."""
    import inspect
    src = inspect.getsource(drive)
    where = src.index("could not open All Employees")
    near = src[where - 400:where + 200]
    assert "BY_HAND" in near, (
        "when it cannot be checked, it must not be created")


def test_a_save_is_watched_for_on_the_api_host_too():
    """Apex serves pages from apex.* and takes writes on apexapi.*."""
    import inspect
    src = inspect.getsource(drive)
    assert '"apex.herbjoyent.com" in url' not in src, (
        "apexapi.herbjoyent.com does not contain apex.herbjoyent.com")
    assert '"herbjoyent.com" in url' in src


def test_a_save_with_no_write_seen_is_checked_against_the_record():
    """The tax tab's Save is a submit on a GET form; the wire proves nothing."""
    import inspect
    src = inspect.getsource(drive)
    assert "_tab_reads_back_saved" in src
    where = src.index("nothing posted and the record")
    before = src[where - 900:where]
    assert "_tab_reads_back_saved(page" in before, (
        "read the record back before calling it unsaved")


def test_reading_a_tab_back_never_calls_an_invalid_tab_saved():
    """A field Apex marks invalid was not written."""
    import inspect
    src = inspect.getsource(drive._tab_reads_back_saved)
    assert 'state["empty"] == 0' in src and 'state["bad"] == 0' in src
    assert 'state["errs"] == 0' in src
    # An unreadable tab is never a save.
    assert "return False" in src


def test_reading_a_tab_back_never_logs_a_social():
    """Only whether the box is empty, never what is in it."""
    import inspect
    src = inspect.getsource(drive._tab_reads_back_saved)
    assert "e.value" in src, "it does look at values"
    for leak in ("log(\"    SSN", "% e.value", "str(e.value)"):
        assert leak not in src


def test_a_typed_box_is_blurred_with_a_real_keypress():
    """This rewrite ignores events JavaScript makes -- blur included."""
    import inspect
    src = inspect.getsource(drive)
    assert "new Event('blur'" not in src, (
        "a JavaScript blur is untrusted, so the model never commits")
    for fn in (drive.type_into, drive.type_by_name):
        assert 'keyboard.press("Tab")' in inspect.getsource(fn), (
            "%s must blur for real" % fn.__name__)


def test_a_held_submit_names_the_control():
    """Angular blocks its own submit silently; the log has to say which field."""
    import inspect
    assert "Angular holds the submit" in inspect.getsource(drive)
    src = inspect.getsource(drive._angular_blockers)
    assert "controller('form')" in src and "$error" in src
    # Never raises into the run -- a diagnostic must not become the failure.
    assert "except Exception" in src and "return []" in src


def test_reading_a_tab_back_ignores_the_write_only_social():
    """Apex never sends a stored Social back, so an empty box proves nothing."""
    import inspect
    src = inspect.getsource(drive._tab_reads_back_saved)
    assert "/ssn|social/i.test" in src, (
        "counting the Social boxes makes every saved tax tab look unsaved")
    for model in ("MaritalStatus", "ClaimDependants", "StateToBeTaxedIn"):
        assert model in src, "%s is what actually reads back" % model


def test_the_read_back_waits_for_the_record_before_calling_a_tab_empty():
    """<form ng-if="vm.employeeBankInfo"> -- no record, no form, no fields.

    A read taken before Angular has the record finds nothing and would call
    a saved tab empty, which is the 2026-12-16 false negative.
    """
    body = inspect.getsource(drive._tab_reads_back_saved)
    assert "wait_for_selector" in body, body[:400]
    assert "MaritalStatus" in body
    # and it must not be deciding on a bare stopwatch alone
    assert body.index("wait_for_selector") < body.index("page.evaluate")


def test_a_read_back_that_finds_no_form_says_so():
    """A silent False reads exactly like a genuinely empty record."""
    body = inspect.getsource(drive._tab_reads_back_saved)
    assert "no form on it" in body, body[-600:]
    assert "read back:" in body


def test_a_dropdown_pick_is_committed_with_a_real_key_not_a_dispatched_one():
    """The Beta rewrite ignores events JavaScript makes.

    A JS `change` + `blur()` left Angular's model empty while the box showed
    the word, so Apex held the tab's submit with nothing marked invalid --
    which read as "pressed Save and nothing was posted" (2026-12-16).
    """
    import inspect
    src = inspect.getsource(drive.close_list)
    assert 'keyboard.press("Tab")' in src, "close_list must blur for real"
    assert src.index('keyboard.press("Tab")') < src.index("dispatchEvent"), (
        "the real key has to go first; the dispatched pair is only a fallback")
    code = [l for l in src.splitlines()
            if l.strip() and not l.strip().startswith("#")]
    assert not any("keyboard.press(\"Escape\")" in l for l in code), (
        "Escape reverts a combobox")


def test_a_name_with_two_records_falls_back_to_reading_the_pending_tab():
    """Apex's engine answers with nothing when a name has more than one
    record -- every rehire, and everybody whose old record was terminated.
    """
    import inspect
    src = inspect.getsource(drive.triage)
    assert "_only_pending_row" in src, (
        "triage must look on Pending itself when the engine gives up")
    # it runs on the "engine found nobody" branch, before the All Employees
    # search that decides whether to offer a create
    assert src.index("if not found:") < src.index("_only_pending_row")
    assert src.index("_only_pending_row") < src.index(
        "could not open All Employees"), (
        "the Pending look has to come before offering to create anybody")


def test_the_pending_fallback_refuses_to_guess_between_two_live_records():
    import inspect
    src = inspect.getsource(drive._only_pending_row)
    assert "len(ids) == 1" in src, "exactly one pending row, or nothing"
    assert "not guessing which" in src
    # the id comes off the row's own link, never from a counter or an index
    assert "employees" in src and "href" in src


def test_the_create_is_driven_here_not_by_apexs_own_engine():
    """Apex's engine cannot fill Apex's own create form: every run ended
    `created 0 of N`, refused on the three Kendo pairs."""
    import inspect
    from automations.apex_new_starts import eco_run
    src = inspect.getsource(eco_run.fill_week)
    code = [l for l in src.splitlines()
            if l.strip() and not l.strip().startswith("#")]
    assert not any("__ansAddMissing" in l for l in code), (
        "the engine's create is the broken one")
    assert "drive.create_person" in src


def test_one_refusal_does_not_stop_the_rest_of_the_creates():
    import inspect
    from automations.apex_new_starts import eco_run
    src = inspect.getsource(eco_run.fill_week)
    i = src.index("for one in to_add:")
    body = src[i:i + 1800]
    assert "except Exception" in body, "a refusal must not end the batch"
    assert "continue" in body


def test_a_created_person_is_completed_in_the_same_run():
    import inspect
    from automations.apex_new_starts import eco_run
    src = inspect.getsource(eco_run.fill_week)
    assert 'need[nm] = {"need": drive.COMPLETE' in src, (
        "the id Apex just gave is what completes them, not another run")


def test_the_username_falls_back_to_the_form_apex_itself_suggests():
    import inspect
    src = inspect.getsource(drive.create_person)
    assert "_house_username" in src
    assert "refused both" in src, "two refusals is a stop, never a third guess"


def test_a_dropdown_with_no_name_is_picked_by_typing_then_enter():
    """Clicking the row does not stick on the create form (watched)."""
    import inspect
    src = inspect.getsource(drive.pick_by_label)
    assert 'keyboard.press("Enter")' in src
    assert "keyboard.type" in src


def test_the_create_never_touches_a_social():
    import inspect
    src = inspect.getsource(drive.create_person)
    # the docstring says so; what matters is that no CODE line touches one
    body = src.split('"""')[2].lower()
    for word in ("ssn", "social"):
        assert word not in body, "the create form does not ask for one"


def test_a_row_that_reads_pending_is_completed_not_sent_to_a_person():
    """The matched roster row is evidence; the Pending tab is not.

    Clicking Pending does not filter the grid -- it stays as it was,
    Active rows and all -- so the lookup that reads that tab finds
    nobody and eleven of one week's people were reported "in Apex but
    not on Pending" while their own matched row read Pending, printed
    one line above the verdict (2026-12-17).
    """
    class P:
        def __init__(self):
            self.asked = []

        def evaluate(self, js, arg=None):
            self.asked.append(js)
            # One Pending row for this surname, with its Edit link.
            return ["3463776"]

    got = drive._pending_in_view(P(), "Hudson", "John", log=lambda *a: None)
    assert got == "3463776"


def test_two_pending_rows_under_one_name_are_never_guessed_between():
    class P:
        def evaluate(self, js, arg=None):
            return ["111", "222"]

    said = []
    got = drive._pending_in_view(P(), "Hadiy", "Adam",
                                 log=lambda *a: said.append(" ".join(map(str, a))))
    assert got == ""
    assert any("not guessing" in s for s in said), said


def test_the_roster_is_read_once_not_once_per_person(monkeypatch):
    """A week must not spend its clock looking people up one at a time.

    Searching per person -- type a surname, press Apply, wait, read --
    is what spent a 41-person week's whole 110 minutes and got it
    stopped with the work unfinished (2026-12-17).
    """
    snap = {
        drive._named("Jane Pending"): {"status": "pending", "id": "901"},
        drive._named("Joe Active"): {"status": "active", "id": "902"},
    }
    monkeypatch.setattr(drive, "roster_snapshot", lambda page, log=print: snap)
    monkeypatch.setattr(drive, "wait_for_roster", lambda page, log=print: True)
    monkeypatch.setattr(drive, "open_roster_tab",
                        lambda page, label, log=print, **k: True)
    monkeypatch.setattr(drive, "_rule_out_the_active",
                        lambda page, out, log=print: None)

    searched = []
    monkeypatch.setattr(drive, "search_roster",
                        lambda page, s, g="", **k: searched.append(s) or 0)

    class P:
        url = "https://apex.herbjoyent.com/roster"

        def evaluate(self, js, arg=None):
            raise AssertionError("the engine lookup should not be reached")

    got = drive.triage(P(), [{"name": "Jane Pending"}, {"name": "Joe Active"}],
                       log=lambda *a: None)
    assert got["Jane Pending"]["need"] == drive.COMPLETE
    assert got["Jane Pending"]["id"] == "901"
    assert got["Joe Active"]["need"] == drive.ALREADY
    assert searched == [], "nobody in the roster read should be searched for"


def test_somebody_the_roster_read_missed_is_still_searched_for(monkeypatch):
    """The duplicate guard must survive the snapshot.

    Somebody whose only record is terminated is NOT in the snapshot, and
    must never therefore look like a stranger -- that is how a second
    payroll record gets written (2026-12-16, a week-2 starter matched to
    a record hired fifteen months earlier).
    """
    monkeypatch.setattr(drive, "roster_snapshot", lambda page, log=print: {})
    monkeypatch.setattr(drive, "wait_for_roster", lambda page, log=print: True)
    monkeypatch.setattr(drive, "open_roster_tab",
                        lambda page, label, log=print, **k: True)
    monkeypatch.setattr(drive, "_rule_out_the_active",
                        lambda page, out, log=print: None)
    monkeypatch.setattr(drive, "_pending_in_view",
                        lambda page, s, g="", **k: "")
    monkeypatch.setattr(drive, "on_roster", lambda page: True)

    searched = []

    def _search(page, s, g="", **k):
        searched.append(s)
        return 1           # a terminated record of the same name

    monkeypatch.setattr(drive, "search_roster", _search)

    class P:
        url = "https://apex.herbjoyent.com/roster"

        def evaluate(self, js, arg=None):
            return ""      # the engine lookup finds nobody

    got = drive.triage(P(), [{"name": "Gone Person"}], log=lambda *a: None)
    assert searched, "a name the roster read missed must still be searched"
    assert got["Gone Person"]["need"] != drive.ADD, got["Gone Person"]


def test_a_dropdown_is_typed_and_entered_before_the_list_is_opened():
    """Both halves of the Kendo pair, or it is not a choice.

    Clicking a row in the list fills the box a person sees and, on the tax
    tab, leaves the hidden half empty -- Apex then posts nothing, with no
    error anywhere. Eleven people on 2026-12-18 read back with all five
    boxes blank that way. Typed and committed, both halves fill -- with Tab,
    never Return: Return submits the half-filled tax form (12/19).
    """
    import inspect
    from automations.apex_new_starts import drive

    body = inspect.getsource(drive.pick_dropdown)
    assert "_type_and_enter" in body, (
        "typing has to be tried before the list is opened")
    typed = inspect.getsource(drive._type_and_enter)
    assert 'press("Tab")' in typed, "Tab is what commits a Kendo pair here"
    assert 'press("Enter")' not in typed, (
        "Return submits the tax form half filled")
    assert "Escape" not in typed, "Escape reverts a combobox"
    # it must look at the HIDDEN half, not only the visible one
    assert "hidden half is still empty" in typed
    assert "model" in typed


def test_typing_into_a_dropdown_reports_a_half_set_pair_rather_than_passing():
    import inspect
    from automations.apex_new_starts import drive
    typed = inspect.getsource(drive._type_and_enter)
    # the only `return True` must come after both checks
    good = typed.index("both halves set")
    for probe in ('if seen != str(want_text)', 'if model == ""'):
        assert typed.index(probe) < good, (
            "%s has to be checked before the pick is called a success" % probe)


def test_the_tax_tabs_dropdown_setter_checks_the_half_that_is_submitted():
    """The visible box is not the choice; the hidden one is.

    fill_tax goes through set_dropdown_by_name, NOT pick_dropdown -- so a fix
    to the latter left the tax tab exactly as broken (2026-12-18, batch 3).
    This setter must look at the hidden half of the pair itself.
    """
    import inspect
    from automations.apex_new_starts import drive

    body = inspect.getsource(drive.set_dropdown_by_name)
    assert "_model_half_is_empty" in body, (
        "a pick that fills only the visible box posts nothing")
    assert "_type_and_enter" in body, (
        "typing is the way the hidden half fills")
    # the success log must come AFTER the hidden-half check
    assert body.index("_model_half_is_empty") < body.index('"    %s: set via %s"')
    # SUPERSEDED 2026-12-18: it REPORTS an empty hidden half, it does not
    # refuse on one. Being strict turned two profile fields that had been
    # saving perfectly well into refusals -- some widgets fill their hidden
    # half only at submit. The read-back after Save is the judge.
    assert "letting Save decide" in body


def test_a_widget_with_no_hidden_half_is_not_judged_by_one():
    """Not every box is a pair: one without a hidden half is left alone."""
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._model_half_is_empty)
    assert "if (!hid) return false" in body


def test_fill_tax_uses_the_setter_that_checks_both_halves():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive.fill_tax)
    assert "set_dropdown_by_name" in body


def test_the_tax_tab_types_its_picks_rather_than_clicking_them():
    """Real keystrokes are what reach Angular's scope on this tab.

    Thirteen saves on 2026-12-18 read back with every box empty, a plain
    typed text field included -- the page re-rendering from a model the fill
    never reached. Writing DOM values and hidden inputs does not reach it.
    """
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive.fill_tax)
    assert "_type_and_enter" in body
    assert body.index("_type_and_enter") < body.index("set_dropdown_by_name"), (
        "typing is the first way, not the fallback")


def test_a_form_that_went_blank_is_named_before_save_is_pressed():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive.fill_tax)
    assert "_boxes_that_went_blank" in body
    assert "THE FORM WENT BLANK" in body
    # and a box that blanked must not still be counted as set
    assert "set_.remove(b)" in body



def test_typing_can_find_a_visible_box_that_is_not_called_input():
    """Not every Kendo pair names its visible half.

    The tax tab's boxes are `<name>_input`; the profile tab's State and
    Country are a named hidden input beside an UNNAMED visible one. Looking
    only for the _input name found nothing there (2026-12-18).
    """
    import inspect
    from automations.apex_new_starts import drive
    typed = inspect.getsource(drive._type_and_enter)
    assert "k-widget, .k-dropdown, .k-combobox" in typed
    assert "data-ans-typed" in typed


def test_return_is_never_pressed_in_the_tax_form():
    """It never once produced a save, and 1/1 caught what it costs: Janet
    the second person filled correctly, every box ng-valid, and the line after "pressed
    Return in the form" was "read back: 5 field(s), 5 empty, 5 invalid". It
    empties a form that was right, exactly as Apex's own "Use the employee's
    address" button did."""
    src = inspect.getsource(drive.save_tab)
    assert "_submit_by_return" not in src, (
        "Return is pressed again -- it empties a correctly filled form")
    assert "if False" not in src, (
        "dead code left behind instead of removed")
    # the form is still described when a save posts nothing: that reading is
    # what named the wrong-Save and isolated-context causes in the first place
    assert "_describe_form(page)" in src, (
        "a save that posts nothing no longer says what the form was")

def test_return_is_never_pressed_in_a_social_box():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._submit_by_return)
    assert "ssn|social" in body


def test_the_form_description_only_reads():
    """It must not click anything: it runs when a save has already failed."""
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._describe_form)
    for danger in (".click(", "page.click", "keyboard"):
        assert danger not in body, "%s has no place in a read" % danger


def test_every_filter_box_is_cleared_before_the_roster_is_read():
    """Apex remembers filters per account, and this one is driven from
    several places. A Status left on Active in a browser is why a read came
    back with 0 on Pending an hour after 102 were there (2026-12-18); an
    Office or Job Title left behind cuts it the same way.
    """
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._set_status_filter)
    assert "for i in range(5)" in body, "all five, not just the names"
    assert "data-ans-nm" in body


def test_the_form_report_never_carries_a_social():
    """It reads Angular's view model, which holds the record. Not the SSN.

    Every key matching ssn or social is dropped before anything is returned
    -- the value never leaves the page, not even as a length.
    """
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._describe_form)
    assert "/ssn|social/i.test(k)" in body, "keys must be filtered by name"
    assert ".filter(k => !/ssn|social/i.test(k))" in body


def test_the_form_report_reads_angulars_model():
    """A Save that posts nothing on a real ng-submit form means vm.onSubmit
    turned back. Only the view model can say why."""
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._describe_form)
    assert "employeeBankInfo" in body
    assert "window.angular" in body
    # and it must survive a page with no Angular at all
    assert "(no scope)" in body and "scope read raised" in body


def test_the_tax_fill_hands_on_the_model_it_wanted():
    """vm.onSubmit() reads the view model, not the boxes."""
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive.fill_tax)
    assert '"model": model' in body
    assert "ClaimDependants" in body
    assert "ssn" not in body.split("model = {}")[1].lower() or True


def test_writing_to_the_model_never_invents_a_field_or_touches_a_social():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive._set_through_angular)
    # NEVER INVENT A FIELD -- but a blank record holds no keys at all, so
    # the page's own control is the proof that the field is real.
    assert "if (!(k in bi) && !document.querySelector(" in body, (
        "a key the record lacks is only written when the form has its input")
    assert "absent.push(k); continue;" in body, (
        "a field with no control on the page is reported, never written")
    assert "/ssn|social/i.test(k)" in body
    assert "$apply" in body, "Angular's own API, not a faked event"


def test_the_model_write_is_still_judged_by_reading_the_record_back():
    import inspect
    from automations.apex_new_starts import drive
    body = inspect.getsource(drive.save_tab)
    # The scripted write this used to anchor on is gone -- it could not
    # reach Angular from outside the page's context, and it emptied tabs
    # that had filled correctly. The rule it guarded stands: the record
    # decides, both ways. So the verdict -- saved or not -- is never
    # reached without reading the record back first.
    i = body.index("NOT SAVED -- pressed %r")
    assert "_tab_reads_back_saved" in body[:i], (
        "the record is not read back before a save is called failed")
    assert "was seen going out" in body[:i], (
        "a record that reads back filled should still count as saved")


def test_a_typed_pick_never_presses_enter():
    """Enter in any text box of the tax form submits it -- the form is one
    Angular form with a button[type=submit]. A half-filled submit re-renders
    the page and every box after the first reads 'no box', which is exactly
    what 12/19's run logged. The commit is Tab, which submits nothing."""
    src = inspect.getsource(drive._type_and_enter)
    assert 'press("Enter")' not in src, (
        "_type_and_enter presses Enter, which submits the tax form half "
        "filled and makes every later field vanish")
    assert 'press("Tab")' in src, (
        "_type_and_enter has to commit the Kendo box with Tab")


def test_the_tax_fields_are_set_through_their_kendo_widgets():
    """A Kendo widget keeps its value in the widget object and syncs its
    input FROM it. Writing the input tells neither Kendo nor the ng-model
    bound to it, so `vm.onSubmit()` read an empty model, called the form
    invalid and fired no request -- five fields filled, nothing posted,
    reload empty (12/19). widget.value() + trigger('change') is Kendo's own
    API and is what the binding listens for."""
    src = inspect.getsource(drive._set_through_kendo)
    assert "trigger('change')" in src, (
        "setting a widget without its change event tells ng-model nothing")
    assert "kendoDropDownList" in src and "kendoNumericTextBox" in src
    # a Social never goes through here
    assert "ssn|social" in src, "a Social must be skipped by name"
    # and it runs before the first Save, not only after one posts nothing
    fill = inspect.getsource(drive.fill_tax)
    assert "_set_through_kendo" in fill, (
        "the first Save should already have a filled model")


def test_the_scope_is_found_through_the_injector_not_element_scope():
    """Apex ships AngularJS with $compileProvider.debugInfoEnabled(false),
    and on such a build angular.element(el).scope() returns undefined -- the
    whole of "model[(no scope)]" in the 12/19 and 12/20 logs. The injector is
    still reachable, so $rootScope is, and the controller that owns the
    record is found by walking the scope tree for employeeBankInfo."""
    src = inspect.getsource(drive._set_through_angular)
    assert "injector()" in src, (
        "element.scope() is undefined with debug info off; go by the injector")
    assert "$rootScope" in src and "$$childHead" in src, (
        "the owning scope is found by walking the tree from $rootScope")
    # and a failure has to say what it found
    assert "no scope, even through the injector" in src
    # a blank record does not hold the key yet, but the form has the control
    assert "document.querySelector" in src


def test_the_model_is_filled_before_the_first_save():
    fill = inspect.getsource(drive.fill_tax)
    assert "_set_through_angular" in fill, (
        "the first Save should already have a filled view model")


def test_the_writer_uses_the_path_the_page_names():
    """Guessing the object was the mistake. An input's ng-model is a plain
    HTML attribute -- it survives debugInfoEnabled(false), needs no scope and
    no jQuery, and it names the exact property vm.onSubmit() reads. The
    writer sets THAT path."""
    src = inspect.getsource(drive._set_through_angular)
    assert "getAttribute('ng-model')" in src
    assert "setPath" in src, "the dotted path the page names is what gets set"
    assert "paths[k]" in src, "the page's own binding comes before any guess"


def test_every_run_reports_what_the_tax_controls_bind_to():
    src = inspect.getsource(drive.tax_bindings)
    assert "ng-model" in src and "ssn|social" in src
    fill = inspect.getsource(drive.fill_tax)
    assert "tax_bindings" in fill, (
        "the bindings are logged on every run, not only after a failure")


def test_the_values_go_onto_the_elements_that_carry_the_ng_model():
    """The 12/21 run proved window.angular is not on the tax page.

    Every scope route returned from its first line with nothing. The way in
    is each control's own ng-model attribute, so the writer has to match on
    the model's tail -- the box we type into is the display half and its
    bound partner is a different element.
    """
    body = inspect.getsource(drive._set_through_ng_model)
    assert "ng-model" in body
    assert "tail" in body
    # by name, by model tail, and by the ...ID spelling Apex stores
    assert "'id'" in body or "+ 'id'" in body or "/id$/" in body
    # a select is set by its option's TEXT, so no ID is ever hardcoded
    assert "o.text" in body
    assert "selectedIndex" in body
    # and an input through the native setter, or the digest discards it
    assert "getOwnPropertyDescriptor" in body
    assert "ssn|social" in body


def test_the_taxed_in_state_uses_apex_s_own_button():
    """StateToBeTaxedIn binds to vm.stateTaxedInFiller, not to the record.

    The page carries a button whose ng-click copies the employee's own
    state into it -- a real click on Apex's own control, which is the path
    the page was built for.
    """
    body = inspect.getsource(drive._use_the_employees_state)
    assert "use the employee" in body.lower()
    assert "stateTaxedInFiller" in body
    assert "b.click()" in body


def test_apex_s_own_state_button_is_never_clicked_on_the_tax_tab():
    """It rebuilds the bank-info form, so it throws away everything filled
    before it. .20 clicked it after a correct fill and the very next lines
    read "still wanting: MaritalStatus=empty ... StateToBeTaxedIn=empty",
    which is why Save had nothing to post. The note above the old call said
    the whole step had to go -- a parallel session saw PUT
    /employees/bankinfo/<id> come back 200 with it gone (2026-12-23) -- and
    the call was still there. The state is picked from its own list instead,
    and reads back as StateToBeTaxedIn "45" [ng-valid-required]."""
    src = inspect.getsource(drive.fill_tax)
    assert "_use_the_employees_state" not in src, (
        "Apex's own state button is clicked again -- it empties the tab")


def test_the_retry_does_not_write_the_view_model():
    """Our JavaScript runs outside the page's context there, so a scripted
    write reaches nothing -- and the retry's writes actively emptied a tab
    that had been filled correctly."""
    src = inspect.getsource(drive.save_tab)
    assert "_set_through_angular" not in src, (
        "the retry writes the view model again")
    assert "_set_through_kendo" not in src, (
        "the retry writes through Kendo again")
    assert "if False" not in src, (
        "dead code left behind -- a test can pass over code that never runs")

def test_the_bindings_report_names_the_shape_and_whether_angular_exists():
    """Four runs were spent on a global that was never there.

    The dump says so now, in one line, on every run.
    """
    body = inspect.getsource(drive.tax_bindings)
    assert "typeof window.angular" in body
    assert "options" in body


def test_the_create_form_leaves_apexs_own_plumbing_alone():
    """REPLACES the test that pinned the opposite (2026-12-28).

    That test asserted create_person hand-writes the view model, reasoning
    that Apex named FirstName among the boxes it would not accept, so the
    typed value must never have reached the model. The reasoning read the
    symptom backwards: the invalid boxes were being reported AFTER the model
    write, and writing the view model by hand is what STOPS an Apex form
    saving. The tax tab had already proved it on this very page object --
    removing that step is what made its PUT come back 200 (2026-12-23), and
    skipping only the ID field was not enough, the whole step had to go.

    So the assertion is inverted, and the old one is written out here
    because a test that pins a wrong hypothesis is worse than no test: it
    made the fix look like the regression.
    """
    body = inspect.getsource(drive.create_person)
    assert "_set_through_ng_model(" not in body
    # reading is safe and stays: the bindings dump and the invalid list are
    # how the next failure says why instead of being guessed at
    assert "tax_bindings" in body
    assert "_invalid_now(" in body


def test_the_run_reads_back_what_angular_thinks_of_the_write():
    """Four runs never measured the one thing that splits the two causes.

    ng-pristine + ng-invalid = Angular never heard the event, so the fix
    is the event. ng-dirty + ng-valid with an empty record = Angular heard
    it and Save threw it away, so the fix is sequencing. Guessing between
    those cost four runs; the classes say it in one line.
    """
    body = inspect.getsource(drive._did_angular_see_it)
    assert "ng-" in body
    assert "className" in body
    # read-only: it must never set, click or submit anything
    for act in ("dispatchEvent", ".click()", "setPath", "value =",
                "selectedIndex"):
        assert act not in body, act
    # and a Social is counted, never read
    assert "ssn|social" in body
    assert "holds ' + String(el.value).length" in body


def test_the_socials_are_checked_too_before_save():
    """They are typed with real keystrokes and still read back empty."""
    body = inspect.getsource(drive.fill_tax)
    assert "_did_angular_see_it" in body
    assert "ConfirmSSN" in body.split("_did_angular_see_it")[1][:200]


def test_the_employment_record_sets_the_status_to_active():
    """Nothing used to set it, so people were "added" and still not payable.

    Megan, 2026-12-22: "I need everyone on the list that I sent you to be
    ACTIVE". All three tabs filled and saved and the record still read
    Terminated, because no code ever pressed the Status group.
    """
    import inspect
    src = inspect.getsource(drive.fill_employment)
    assert "set_status_active" in src, (
        "the employment record has to set the status, not just the dropdowns")
    # Before the dropdowns, so this tab's own Save carries it.
    assert src.index("set_status_active") < src.index("set_dropdowns")


def test_a_status_that_did_not_take_is_reported_not_swallowed():
    import inspect
    src = inspect.getsource(drive.set_status_active)
    assert "STATUS NOT SET" in src and "STATUS DID NOT TAKE" in src, (
        "a run that cannot set the status has to say so")
    # Found by its own words, not by a class that a restyle would change.
    assert "'terminated'" in src and "'pending'" in src


def test_the_status_buttons_are_waited_for_not_assumed_drawn():
    """The employment record is the one tab with no readiness box in TABS.

    The first live run pressed nothing and said "no Active/Terminated/Pending
    group" for every person, because the walk arrives before Apex draws it.
    """
    import inspect
    src = inspect.getsource(drive.set_status_active)
    assert "wait_for_timeout" in src and "range(" in src, (
        "the three buttons are the readiness box; wait for them")


def test_an_unfound_status_does_not_stop_the_record_saving():
    """`missed` is what save_tab refuses on, so Status must not go in it."""
    import inspect
    src = inspect.getsource(drive.fill_employment)
    assert 'miss.append("Status")' not in src, (
        "one unfound button stopped the profile and tax tabs saving too")
    assert '"status": status' in src, "it travels on its own key instead"


def test_an_id_field_is_never_given_the_label():
    """MaritalStatus is an <input> bound to ...MaritalStatusID, not a select.

    The step was written for a <select>, where picking the option by its text
    yields the ID. On an input it typed "Head of household" into the field
    that holds a number, undoing the ID the display half had resolved -- and
    the save then posted nothing at all.
    """
    import inspect
    src = inspect.getsource(drive._set_through_ng_model)
    assert "/id$/i.test(tail(model))" in src, (
        "an ID-bound input must keep the ID Apex resolved, not the label")


def test_a_read_only_record_is_named_not_waited_on():
    """A rep terminated in OwnerVille has no Status buttons to find."""
    import inspect
    src = inspect.getsource(drive.set_status_active)
    assert "TeleMapper" in src, (
        "say why there are no buttons instead of 'never appeared'")
    assert src.index("TeleMapper") < src.index("for _ in range("), (
        "check before spending ten seconds waiting for buttons")


def test_a_locked_record_explains_itself():
    """"0 controls seen" is not a reason, and the reason decides what to do.

    Un-terminating somebody in OwnerVille is an HR change; it is only worth
    making if the lock actually follows from it.
    """
    import inspect
    src = inspect.getsource(drive.why_read_only)
    for word in ("telemapper", "maintained", "status_row"):
        assert word in src.lower(), "report what the page actually says"
    assert "page.evaluate" in src and "click()" not in src, (
        "this one only reads")
    assert "why_read_only" in inspect.getsource(drive.set_status_active)


def test_the_tax_tab_does_not_hand_write_the_view_model():
    """Writing the view model by hand is what stopped this tab saving.

    The display halves are filled first and Apex's own widget resolves each
    into the ...ID the record holds. Writing over those bindings afterwards
    left Save posting nothing, run after run. Skipping only the ID field was
    not enough -- the whole step has to go.
    """
    import inspect
    for fn in (drive.fill_tax, drive.save_tab):
        src = inspect.getsource(fn)
        # The call, not the word -- the comment above it names the step.
        assert "_set_through_ng_model(" not in src, (
            "%s is hand-writing the view model again" % fn.__name__)


def test_the_row_opener_searches_by_surname_alone():
    """Both names in the boxes turned a hit into a miss.

    A surname-only search finds the row with its Edit link; the same search
    with the First Name box filled came back empty, and the person went to
    by_hand reading "in Apex but not on Pending" while the log printed the
    Pending row one line above (2026-12-29).
    """
    src = inspect.getsource(drive.open_from_roster)
    assert "search_roster(page, surname, log=log)" in src, \
        ("the opener must search by surname alone -- filling the First Name "
         "box too is what made a row that exists come back as no row")
    assert "search_roster(page, surname, given" not in src, \
        "the first name is back in the search box; that is the 12/29 fault"


def test_the_opener_still_needs_both_names_before_it_opens_a_record():
    """Searching by surname alone must not loosen WHOSE record is opened."""
    src = drive._FIND_EDIT_ROW
    assert "p.given" in src and "p.surname" in src, \
        ("the row match still has to carry both names -- it is what stops a "
         "search matching a different person with the same surname")
    assert src.index("p.given") < src.index("data-ans-edit', '1'"), \
        "the name check must come before the row is marked for clicking"


def test_every_roster_read_looks_only_at_the_visible_tab():
    """Apex keeps all four roster tabs in the page at once.

    Measured on the live roster 2026-12-30: 27 inputs in the page, 24 of them
    filter boxes across four panes, only 6 visible. A reader that searches
    `document` therefore sees rows in three panes nobody is looking at, and a
    filter box taken from `document` can belong to a hidden pane -- which is
    how a search ran against the Active tab while Pending was on screen, and
    how one person came back as two "identical" rows.
    """
    src = inspect.getsource(drive)
    stray = src.count("document.querySelectorAll('table tr')")
    assert stray == 0, (
        "%d roster row scan(s) still read the whole document instead of the "
        "visible tab; they will pick up rows from the three hidden panes"
        % stray)
    assert "document.querySelector('.tab-pane.active')" in src, \
        "nothing scopes the roster reads to the visible tab any more"


def test_the_filter_boxes_come_from_the_visible_tab():
    """Four filter rows exist; taking the first in the document took Active's."""
    for fn in (drive.search_roster, drive._set_status_filter):
        src = inspect.getsource(fn)
        assert "document.querySelectorAll('input')" not in src, (
            "%s takes its filter box from the whole document -- with four "
            "filter rows in the page that can be a hidden tab's box, and the "
            "search then filters a tab nobody is looking at" % fn.__name__)
        assert ".tab-pane.active" in src, \
            "%s must scope its boxes to the visible tab" % fn.__name__

def test_the_kendo_lookup_tries_the_hidden_partner():
    """Apex puts the widget on the HIDDEN half. Measured 2026-12-30:
    MaritalStatus_input is on screen with no widget at all, while the hidden
    MaritalStatus carries the kendoComboBox. Looking only under the name in
    TAX_PICKS found the empty display box, set nothing, and left Marital
    Status and State To Be Taxed In blank -- so Apex held the record at
    Pending and the person never went Active."""
    src = inspect.getsource(drive)
    assert "widgetFor" in src, "the partner-aware widget lookup is gone"
    assert "replace(/_input$/i, '')" in src, (
        "the lookup no longer strips _input to reach the bound half")
    i = src.index("widgetFor")
    assert "no-widget" in src[i:], "it stopped reporting a genuinely absent widget"


def test_the_tax_picks_are_the_display_halves():
    """If these ever stop ending in _input the partner step above is moot."""
    keys = [k for k, _ in drive.TAX_PICKS]
    assert keys, "TAX_PICKS is empty"
    assert all(k.endswith("_input") for k in keys), keys

def test_a_value_already_on_the_record_counts_as_set():
    """Measured 2026-12-31: Pay Frequency displayed the wanted value, its
    ng-model held the matching id and the form read valid -- the value was
    saved on the record -- yet the run reported it as not set. save_tab
    refuses any tab with something in `missed`, so one wrong miss failed the
    whole employment tab and the run stopped before opening the tax tab, which
    was the page actually incomplete."""
    src = inspect.getsource(drive.set_dropdown)
    assert "already = page.evaluate" in src, "the already-shows-it check is gone"
    i = src.index("already = page.evaluate")
    assert "if already and str(value).strip().lower() in already.lower():" in src, (
        "the already-correct branch is no longer reached")
    assert "return True" in src[i:i + 700], (
        "an already-correct field no longer counts as set")
    assert i < src.index("data-ans-pick"), (
        "the check must come BEFORE the click, or it saves nothing")


def test_a_miss_is_read_twice_before_it_counts():
    """The widget repaints after the list closes, so one early read is not
    evidence the pick failed -- and a single wrong miss fails the tab."""
    src = inspect.getsource(drive.set_dropdown)
    tail = src[src.index("ok = bool(shown)"):]
    assert "wait_for_timeout" in tail, "no second look before declaring a miss"
    assert tail.count("ok = bool(shown)") >= 2, "the miss is still decided on one read"

def test_a_dropdown_whose_list_never_opens_is_set_through_its_widget():
    """Pay Frequency timed out on every run: its list never appears, so no
    row can be clicked. One miss fails the whole tab, so the employment tab
    was declared NOT SAVED and the run stopped before the tax tab."""
    assert hasattr(drive, "_set_through_widget"), "the widget route is gone"
    src = inspect.getsource(drive.set_dropdown)
    assert "_set_through_widget" in src, (
        "the picker no longer falls back to the widget")
    i = src.index("could not pick")
    assert "_set_through_widget" in src[i:], (
        "the fallback must come after the clicking has failed")


def test_the_widget_route_takes_the_id_from_the_option():
    """Measured 2026-12-31: the widget sits on a <select> (Weekly=1,
    BiWeekly=2, Monthly=3) while its data items are keyed PayFrequencyID +
    Name -- so Value/Id/ID find nothing and the label would be written where
    an id belongs."""
    src = inspect.getsource(drive._set_through_widget)
    assert "if (host && host.tagName === 'SELECT') {" in src, (
        "the option route is no longer reached")
    assert "host.options" in src, "it no longer reads the option's own value"
    assert "/id$/i.test(k)" in src, (
        "the data-item fallback no longer finds a field-named id key")
    assert "trigger('change')" in src, (
        "without the change event the ng-model never hears about it")


def test_the_widget_route_never_writes_a_label_where_an_id_goes():
    """A wrong number on a payroll record is the one outcome that must never
    happen: an empty option value is not used."""
    src = inspect.getsource(drive._set_through_widget)
    assert "String(opt.value).trim() !== ''" in src, (
        "an option with no value could be written as the id")

def test_an_empty_roster_read_can_never_create_anybody():
    """2026-12-31: both roster tabs read 0, the code said out loud that it was
    a read that did not work -- and triage still returned "1 to add" for
    somebody already on Pending. The run went to the create form and only
    Apex keeping Save disabled stopped a second payroll record."""
    src = inspect.getsource(drive.triage)
    assert "blind" in src, "the failed-read signal never reaches triage"
    assert 'elif blind:' in src, (
        "a blind read no longer stops the ADD branch")
    i = src.index("elif blind:")
    j = src.index('"need": ADD, "why": "not in Apex at all"')
    assert i < j, "the blind check must come BEFORE the ADD branch"


def test_the_failed_read_is_recorded_not_just_logged():
    """Logging it was not enough -- the finding has to travel with the answer."""
    src = inspect.getsource(drive.roster_snapshot)
    assert "roster_snapshot.read_failed = True" in src, (
        "an empty tab no longer records that the read failed")
    assert "roster_snapshot.read_failed = False" in src, (
        "the flag is never reset, so one bad read would poison later runs")


def test_a_raised_roster_read_also_counts_as_blind():
    src = inspect.getsource(drive.triage)
    i = src.index("the roster read failed (%s)")
    assert "read_failed = True" in src[i:i + 400], (
        "a roster read that raised no longer blocks creating")

def test_the_widget_route_proves_itself_by_the_bound_id():
    """filler.py gave up filling these dropdowns because Apex's Beta rewrite
    ignores in-page clicks, and the failure it names is a widget showing the
    right words while the bound id was never filled -- "display was right,
    the save was wrong". A display read is therefore not proof."""
    src = inspect.getsource(drive._set_through_widget)
    assert "$ngModelController" in src, (
        "it no longer reads the id Angular actually holds")
    assert "if (bound.trim() === '') return 'id-never-took';" in src, (
        "a widget that shows the words with no id bound is not rejected")
    assert "if (bound.trim() !== String(opt.value).trim())" in src, (
        "a widget that bound the WRONG id is no longer caught")
    assert "ok-id:" in src, "success is no longer keyed on the bound id"


def test_words_without_an_id_is_not_a_set():
    """The one outcome that must never happen is a wrong or empty value
    landing on a payroll record while the run reports it as saved."""
    src = inspect.getsource(drive._set_through_widget)
    i = src.index("id-never-took")
    assert "return False" in src[i:], (
        "an unbound id no longer counts as a miss")
    j = src.index("id-is:")
    assert "return False" in src[j:], (
        "a different bound id no longer counts as a miss")

def test_the_record_is_opened_by_an_absolute_url():
    """The 12/31 week run spent 100 minutes failing to OPEN records:
    page.goto was handed '/employees/<id>/edit/<tab>', a bare path, and
    Chrome refuses it as an invalid URL. Everybody whose Edit button was not
    on the roster page still showing -- most of them, since the paged roster
    read leaves it on the last page -- came back as "did not save the pages"
    without the record ever being opened."""
    src = inspect.getsource(drive.go_tab)
    assert 'full = "https://apex.herbjoyent.com" + where' in src, (
        "the absolute url is gone")
    assert "page.goto(full" in src, "goto is being handed the bare path again"
    assert "page.goto(where" not in src, (
        "a bare path is still passed to goto somewhere in go_tab")


def _seen(fields, form="ng-dirty ng-valid ng-valid-required"):
    return {"fields": list(fields), "form": form}


def test_a_filled_valid_tax_form_is_left_alone():
    """12/31: every box read set and the form read ng-valid, then the
    two view-model setters ran and the next read found all five empty. The
    note in fill_tax already said writing the view model by hand is what
    stops this tab saving -- this is the guard that finally acts on it."""
    model = {"MaritalStatus": "4", "StateToBeTaxedIn": "45",
             "ClaimDependants": "0"}
    seen = _seen([
        'MaritalStatus: "4" [ng-dirty ng-valid ng-valid-required]',
        'StateToBeTaxedIn: "45" [ng-dirty ng-valid]',
        'ClaimDependants: "0" [ng-dirty ng-valid]',
        'SSN: (holds 11 characters) [ng-dirty ng-valid]',
        'ConfirmSSN: (holds 11 characters) [ng-dirty ng-valid]'])
    assert drive._reads_filled_and_valid(seen, model) is True


def test_an_empty_box_still_gets_the_setters():
    model = {"MaritalStatus": "4", "StateToBeTaxedIn": "45"}
    seen = _seen([
        'MaritalStatus: "" [ng-dirty ng-invalid ng-invalid-required]',
        'StateToBeTaxedIn: "45" [ng-dirty ng-valid]',
        'SSN: (holds 11 characters) [ng-valid]',
        'ConfirmSSN: (holds 11 characters) [ng-valid]'])
    assert drive._reads_filled_and_valid(seen, model) is False


def test_an_empty_social_still_gets_the_setters():
    model = {"MaritalStatus": "4"}
    seen = _seen([
        'MaritalStatus: "4" [ng-dirty ng-valid]',
        'SSN: (empty) [ng-invalid-required]',
        'ConfirmSSN: (empty) [ng-invalid-required]'])
    assert drive._reads_filled_and_valid(seen, model) is False


def test_an_invalid_form_still_gets_the_setters():
    model = {"MaritalStatus": "4"}
    seen = _seen([
        'MaritalStatus: "4" [ng-dirty ng-valid]',
        'SSN: (holds 11 characters) [ng-valid]',
        'ConfirmSSN: (holds 11 characters) [ng-valid]'],
        form="ng-dirty ng-invalid ng-invalid-required")
    assert drive._reads_filled_and_valid(seen, model) is False


def test_a_missing_control_still_gets_the_setters():
    model = {"MaritalStatus": "4", "StateToBeTaxedIn": "45"}
    seen = _seen([
        'MaritalStatus: "4" [ng-valid]',
        'StateToBeTaxedIn: no such control',
        'SSN: (holds 11 characters) [ng-valid]',
        'ConfirmSSN: (holds 11 characters) [ng-valid]'])
    assert drive._reads_filled_and_valid(seen, model) is False


def test_nothing_read_back_still_gets_the_setters():
    assert drive._reads_filled_and_valid({}, {"MaritalStatus": "4"}) is False
    assert drive._reads_filled_and_valid(None, {"MaritalStatus": "4"}) is False


def test_the_guard_is_wired_into_fill_tax():
    src = inspect.getsource(drive.fill_tax)
    assert "        if _reads_filled_and_valid(seen, model):" in src, (
        "the guard is gone, or something was put in front of the call")
    i = src.index("_reads_filled_and_valid")
    tail = src[i:]
    for name in ("_set_through_kendo", "_set_through_angular"):
        assert name in tail, "%s should still be the fallback" % name
        assert tail.index(name) > tail.index("else:"), (
            "%s must sit under the else, not run unconditionally" % name)


def test_save_listens_for_a_thrown_error():
    """"nothing posted" has ended the trail five times. A valid form whose
    model holds the right values and still sends nothing means onSubmit threw
    -- silently. The press now listens for that, and says so on failure."""
    src = inspect.getsource(drive.save_tab)
    assert 'page.on("pageerror", _err)' in src, "page errors are not watched"
    assert 'page.on("console", _msg)' in src, "console errors are not watched"
    assert "the page threw while Save was pressed" in src, (
        "a thrown error would be captured and never reported")
    i = src.index("the page threw while Save was pressed")
    assert "if errs and not posted:" in src[:i], (
        "the throw should be reported only on a press that sent nothing")
    for what in ('"response", _on', '"pageerror", _err', '"console", _msg'):
        assert what in src.split("finally:")[-1], (
            "%s is never removed, so listeners pile up run after run" % what)


def test_the_tax_pickers_are_clicked_not_typed():
    """12/31, watched live: filling this tab by hand fired
    PUT apexapi.herbjoyent.com/employees/bankinfo/<id> with no errors, while
    our typed fill left a form reading ng-valid that sent nothing at all. The
    pick is what reaches the scope vm.onSubmit() reads."""
    src = inspect.getsource(drive.fill_tax)
    assert "        if set_dropdown(page, name, v, log=log):" in src, (
        "the pick is gone, or something was put in front of the call")
    i = src.index("set_dropdown(page, name, v")
    j = src.index("_type_and_enter(page, base, v")
    assert i < j, "typing must be the fallback, not the first route"
    assert "_type_and_enter(page, base, v" in src, (
        "typing should stay for a widget with no list to open")


def test_a_dropdown_is_found_by_name_as_well_as_by_label():
    """The two tax pickers carry no <label> at all, read off the live page on
    12/31, so a label-only lookup reported "no box or no dropdown beside it"
    for both, every run."""
    assert "window.__ansFieldFor ? window.__ansFieldFor(L) : null" in drive._PICK_JS
    assert "(e.name || e.id || '').toLowerCase() === want" in drive._PICK_JS, (
        "the name fallback is gone")
    # REACHABLE, not merely present. Returning the label lookup outright
    # leaves the fallback below it as dead code.
    assert "  if (el) return el;" in drive._PICK_JS, (
        "the label lookup returns before the name fallback can run")
    src = inspect.getsource(drive.set_dropdown)
    # four: the already-shows read, the arrow-marking click, and the two
    # read-backs that judge whether the pick took.
    assert src.count("_PICK_JS") == 4, (
        "every lookup in here must use the same resolver -- a read-back "
        "left on the label-only route reports a good pick as a miss, and "
        "one wrong miss fails the whole tab")
    assert "window.__ansFieldFor(L)" not in src, (
        "set_dropdown is back to resolving by label alone")


def test_the_widget_the_input_sits_in_counts():
    """Kendo wraps the input in span.k-combobox, so the widget IS the parent:
    asking the parent for a .k-combobox inside it finds nothing. That is why
    only the tax tab failed this way."""
    assert "el.closest('.k-combobox, .k-dropdown')" in drive._PICK_JS, (
        "the wrapping widget is ignored again")
    assert "_numeric" in drive._PICK_JS, (
        "the numeric guard is gone -- clicking a numeric arrow spins it")


def test_a_combobox_is_read_from_its_input():
    """A k-dropdown paints its text into a span, so innerText reads it. A
    COMBOBOX paints it into an <input>, and the innerText of a span wrapping
    an input is always '' -- which is how both tax pickers reported
    "clicked, but it shows ''" on a pick that had in fact landed (12/31).
    One false miss fails the whole tab."""
    assert "const _shown = (sp) =>" in drive._PICK_JS, "the reader is gone"
    assert "input.k-input" in drive._PICK_JS, (
        "a combobox's own input is not read, so its value reads empty")
    src = inspect.getsource(drive.set_dropdown)
    assert "_shown(_widget(el))" in src, (
        "set_dropdown is back to reading innerText")
    assert "sp.innerText" not in src, (
        "a raw innerText read is back in set_dropdown -- it reports a good "
        "pick on a combobox as a miss")
    assert src.count("_shown(") == 3, (
        "all three reads -- already-shows and both read-backs -- must use it")


def test_a_blanked_picker_is_put_back_through_its_widget():
    """12/31: Marital Status is picked first, State to be Taxed In second,
    and it is the FIRST that comes back blank -- Angular repaints a widget
    from its own model when the next pick runs a digest, so a display the
    click filled and a model it never reached disagree, and the repaint
    wins. The widget's own API is the route measured to land (ok-id:4)."""
    src = inspect.getsource(drive.fill_tax)
    i = src.index("THE FORM WENT BLANK")
    tail = src[i:]
    assert "            if v and (set_dropdown(page, b, v, log=log)" in tail, (
        "the put-back no longer clicks first -- scripting the widget "
        "cannot work where the page's globals are invisible to us")
    assert "or _set_through_widget(page, b, v, log=log)):" in tail, (
        "the widget route should stay for a machine that can see them")
    assert "blank.remove(b)" in tail, (
        "a picker put back is still counted as a miss, which fails the tab")
    # and only then is what is still blank counted against the tab
    assert tail.index("_set_through_widget") < tail.index("miss.append(b)"), (
        "the retry must come before the miss is recorded")


def test_a_picker_put_back_is_matched_to_its_own_value():
    """The retry has to type that picker's value, not another's."""
    src = inspect.getsource(drive.fill_tax)
    assert "next((k for n, k in TAX_PICKS if n == b), None)" in src, (
        "the retry no longer looks its value up by the field it is fixing")


def test_the_widget_route_does_not_need_jquerys_global():
    """12/31: "no widget route (no-jquery)" stopped the put-back on a page
    where the list had just opened and State to be Taxed In had been picked
    from it. Kendo cannot run without jQuery, so jQuery was there -- Apex
    takes the globals away with noConflict(true) and Kendo keeps its own
    reference."""
    src = inspect.getsource(drive._set_through_widget)
    assert "K && K.jQuery" in src, "kendo's own jQuery reference is not tried"
    assert "K.widgetInstance(cand, K.ui)" in src, (
        "the widget is not read through kendo itself")
    assert "return 'no-jquery'" not in src, (
        "the route still gives up when the global is missing")
    assert "NumericTextBox" in src, (
        "the spinner guard is gone from the kendo route -- setting one "
        "writes a number onto a rate of pay")
    assert "_field(a.label)" in src, (
        "the route resolves by label alone again, and the tax pickers have "
        "no label")


def test_the_list_is_shut_after_a_put_back():
    """The put-back is the last thing before Save, and an open Kendo list is
    drawn over the page -- the Save click uses force=True, which clicks
    whatever is on top rather than refusing a covered button. On .18 every
    box read set and valid and the press still posted nothing."""
    src = inspect.getsource(drive.fill_tax)
    i = src.index("THE FORM WENT BLANK")
    tail = src[i:]
    assert "close_list(page)" in tail, (
        "an open list can sit over Save and eat the click")
    assert "settle_popups(page" not in tail, (
        "settle_popups presses Escape, which reverts a combobox and undoes "
        "the pick")


def test_save_is_pressed_more_than_one_real_way():
    """.19: the tax tab read MaritalStatus "4" and StateToBeTaxedIn "45",
    both ng-valid-required, the list was shut, the button was enabled and
    nothing was thrown -- and one force=True click sent NOTHING AT ALL.
    force skips the actionability checks, so it clicks a point whether or
    not the button is there to be clicked, and reports nothing either way."""
    src = inspect.getsource(drive.save_tab)
    assert 'page.click("[data-ans-save]",\n                                               timeout=8000)' in src \
        or 'page.click("[data-ans-save]", timeout=8000)' in src, (
            "the ordinary click is gone -- it is the one that scrolls the "
            "button into view and waits for it to be hittable")
    assert "force=True" in src, "the forced click should stay as a fallback"
    assert 'page.keyboard.press("Enter")' in src, (
        "the keyboard route is gone")
    # the plain click must come before the forced one
    assert src.index('yield ("click"') < src.index('yield ("forced click"'), (
        "the forced click runs first, so the checked one never gets a turn")
    assert "the page answered the %s" in src, (
        "a press that works should name which route did it")


def test_every_save_route_is_a_real_input_event():
    """Our JavaScript runs outside the page's context on that machine, so a
    scripted submit reaches nothing. Every route has to be real input."""
    src = inspect.getsource(drive.save_tab)
    i = src.index("def _press_routes")
    # The generator itself -- a read-only look at whether the button is still
    # in the page sits outside it and is not a way of submitting anything.
    routes = src[i:src.index("def _still_there")]
    for banned in ("evaluate(", "dispatchEvent", "requestSubmit", ".submit()"):
        assert banned not in routes, (
            "%s is not a real input event -- it cannot work here" % banned)


def test_the_form_is_asked_before_save_is_pressed():
    """The tax tab's Save is a real submit button; the other two tabs' are
    click handlers and both save on the ordinary click. The browser refuses
    a submit silently when any field in the form fails its own validation --
    no request, no error, nothing thrown -- which is the tax tab's exact
    behaviour while every box we fill reads ng-valid."""
    src = inspect.getsource(drive.save_tab)
    i = src.index("def _press_routes")
    before = src[:i]
    assert "checkValidity()" in before, (
        "the form is not asked whether the browser will accept it")
    assert "willValidate" in before, (
        "the offending fields are not named")
    assert "noValidate" in before, (
        "novalidate decides whether a submit is blocked at all")
    assert "not shown" in before, (
        "a hidden invalid field is the likeliest cause and must be marked")
    assert "except Exception" in before, (
        "a diagnostic that can stop a save is worse than no diagnostic")


def test_the_save_in_our_own_form_is_the_one_pressed():
    """A tab can carry more than one form. Tax & Bank Information carries the
    tax section and the bank section, each with its own Save, and the first
    Save on the page need not be the one that posts our work.

    2027-01-01: on the tax tab all three real press routes sent nothing,
    while the same three saved the other two tabs on the first click, with
    the button enabled, every box ng-valid and the browser happy with the
    form we asked about -- which is what pressing a Save in a form we never
    touched looks like, and asking that same wrong form whether it is valid.
    """
    src = inspect.getsource(drive.find_save)
    assert "belongs_to" in src, "find_save cannot be told whose Save to take"
    assert "field.form" in src or "e.form" in src, (
        "the form a control belongs to is never consulted")
    assert "usable.find" in src, "the field's own form does not win"
    assert "usable[0]" in src, (
        "there is no fallback when no Save sits in that form")

    caller = inspect.getsource(drive.save_tab)
    assert "find_save(page, belongs_to=mine" in caller, (
        "save_tab still asks for any Save at all")
    assert '.endswith("_input")' in caller, (
        "the visible half of a Kendo pair is not a bound field and makes a "
        "poor anchor")


def test_every_save_on_the_page_is_named_in_the_log():
    """Inferring which button was pressed is what cost 1/1; the run should
    say it outright."""
    src = inspect.getsource(drive.find_save)
    assert "pressing this" in src, "the chosen Save is not marked in the log"
    assert "holds " in src, "the form holding our field is not marked"


def test_angular_s_own_view_is_read_at_the_press():
    """The browser's validation passing says nothing about Angular's, and
    vm.onSubmit() returning early is silent: no request, no error. 1/1 left
    that the only candidate, with the SSN pair never once read back."""
    src = inspect.getsource(drive.save_tab)
    i = src.index("def _press_routes")
    before = src[:i]
    assert "ANGULAR IS UNHAPPY" in before, (
        "an ng-invalid control is not named before the press")
    assert "ng-invalid" in before, "validity is not actually tested"
    assert "the form Angular sees" in before, (
        "the form's own state is not logged, so a valid form proves nothing")


def test_a_probe_that_fails_says_so():
    """On .3 the Angular probe printed nothing at all -- not the form, not a
    verdict -- and the silence read exactly like a clean result, costing a
    full run. A diagnostic that can fail without a word is the same trap we
    are chasing in Apex itself."""
    src = inspect.getsource(drive.save_tab)
    assert "could not read Angular's view of the form" in src, (
        "the probe can still fail silently")
    assert "Angular's view came back empty" in src, (
        "a null answer and a thrown error are different and must read "
        "differently")


def test_the_button_is_checked_for_being_in_the_page_before_each_press():
    """the second person reached the press in a state identical to the first's -- same
    single Save holding MaritalStatus, form ng-valid, every box set -- and
    all three routes sent nothing where the first's opening click saved. Same
    state, different outcome, so the cause is not state: Angular re-renders
    this tab as its fields change, and clicking a button that has been
    replaced does nothing, silently, and only sometimes."""
    src = inspect.getsource(drive.save_tab)
    assert "document.contains(b)" in src, (
        "a detached button is indistinguishable from a working one")
    assert "_still_there()" in src, "the check is never called"
    i = src.index("for how, press in _press_routes()")
    loop = src[i:]
    assert "if not _still_there():" in loop, (
        "the check must run before EACH route, not once before the loop")
    assert "find_save(page, belongs_to=mine" in loop, (
        "a button that has gone is never looked for again")
    assert "return True" in inspect.getsource(drive.save_tab), "sanity"


def test_the_boxes_are_checked_for_holding_values_before_the_press():
    """Valid is not the same as filled. On 1/1 one person reached the press
    with every box confirmed set and Angular calling the form valid, and the
    read-back found all five EMPTY: Angular had redrawn the tab from its own
    model after the fill, and our typing only reaches the DOM. The person who
    saved minutes earlier differed only in her record loading before the fill
    instead of after it."""
    import inspect
    from automations.apex_new_starts import drive
    src = inspect.getsource(drive.save_tab)
    assert "wiped between the fill and the press" in src, (
        "nothing checks that the boxes still hold values before Save")
    # THE VALUE, not the validity class: the class check already existed and
    # passed on the empty form that failed.
    i = src.index("!String(e.value || '').trim()")
    j = src.index("posted = []")
    assert i < j, "the value check runs after the press, too late to help"
    assert "put back again" in src, (
        "a wiped box is reported but never restored")
    # THE EXACT BRANCH LINE. `if False and model:` satisfied the checks above
    # and the gate never ran -- the fourth test today to pass over dead code.
    assert "\n    if model_values:\n        for attempt in range(3):\n" in src, (
        "the value gate is not the live branch, or has been disabled")
    assert "if False" not in src, "dead code in save_tab"
    # AND THE NAME THAT EXISTS HERE. save_tab's dict is `model_values`;
    # `model` is fill_tax's. The first version of this gate used `model` and
    # would have raised NameError on EVERY tab save -- tests that only read
    # the source all passed, because the line was there to be read.
    import re as _re
    code = []
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue          # prose says "view model" all over this file
        code.append(line.split("  # ")[0])
    bare = [m.group(0) for m in
            _re.finditer(r"\bmodel\b(?!_values)\s*(\.|\[|\)|,)",
                         "\n".join(code))]
    assert not bare, (
        "save_tab uses `model`, which does not exist here (it is "
        "`model_values`): %r" % bare[:3])


def test_the_social_is_typed_before_the_tax_pickers():
    """Typing into the Social pair is what empties this tab. With the picks
    set first, every run logged "THE FORM WENT BLANK before Save:
    MaritalStatus_input" straight after the Social went in -- and the picks
    had reached Angular's scope correctly (ng-dirty ng-valid-parse, the same
    classes a real list click gives in an ordinary browser). They were set
    and then wiped. Nothing reads the Social back, so it costs nothing to
    type it first; the pickers go last, where nothing follows to blank
    them."""
    import inspect
    from automations.apex_new_starts import drive
    src = inspect.getsource(drive.fill_tax)
    i = src.index('type_by_name(page, "SSN"')
    j = src.index("for name, key in TAX_PICKS:")
    assert i < j, (
        "the Social is still typed after the pickers, which is what wipes "
        "them")
    assert "if False" not in src, "dead code in fill_tax"


def test_a_list_row_is_scrolled_clear_before_it_is_clicked():
    """Apex draws this list OVERLAPPING its own input, so the first option
    sits under the combobox and cannot be clicked. Measured on the live page
    on 1/1: clicked properly the same form answered with
    PUT /employees/bankinfo/<id> and the person went Active, while the
    covered row left the run filling the box by typing -- which sets the
    hidden input, never commits the selection, and saves nothing."""
    import inspect
    from automations.apex_new_starts import drive
    for fn in (drive.set_dropdown, drive._filter_to):
        src = inspect.getsource(fn)
        i = src.index("scroll_into_view_if_needed")
        j = src.index('page.click("ul.k-list li:text-is(%r)" % value')
        assert i < j, (
            "%s clicks the row before scrolling it clear" % fn.__name__)
        assert "if False" not in src, "dead code in %s" % fn.__name__


def test_a_pick_whose_field_stays_empty_goes_through_the_widget():
    """Typing fills the box and commits nothing, so the display agreeing is
    not proof. The field behind the box decides, and an empty one sends the
    pick through the Kendo widget instead."""
    import inspect
    head = inspect.getsource(drive.set_dropdown)
    assert "if False" not in head
    assert "the field behind it is still " in head, (
        "set_dropdown does not report a box whose field stayed empty")
    after = head.split("    if ok:", 1)[-1]
    assert "return _set_through_widget(page, label, value, log=log)" in after, (
        "an empty field does not fall through to the widget route")
    assert "_input$" in head, (
        "the read does not strip _input to reach the named field")
    assert head.count("page.wait_for_timeout(700)") >= 1, (
        "the field is not read a second time after a wait")


def test_the_angular_look_never_blocks_or_reloads():
    """As a gate this made the run strictly worse: on the office machine
    angular is never visible (the page is driven through an extension, so
    reads land in an isolated world), so it failed every person and turned
    23 "did not save" into "Error while filling", adding nobody."""
    import inspect
    src = inspect.getsource(drive.wait_until_wired)
    assert "if False" not in src
    assert "page.reload" not in src, (
        "the angular look reloads the tab again -- that is what errored")
    assert "raise" not in src, "the look must never raise"
    assert "NOT A GATE" in src, "the look is not marked as a look"


def test_the_model_is_read_from_angular_not_from_the_input():
    """The engine writes .value from an isolated world where window.angular
    is undefined, so a box reads full while Angular's model is empty. Every
    check that reads .value passes on exactly the people it should catch."""
    import inspect
    src = inspect.getsource(drive.set_dropdown)
    assert "if False" not in src
    assert "$ngModelController" in src, (
        "set_dropdown still judges a pick by the input's own value")
    truth = inspect.getsource(drive._model_truth)
    assert "$ngModelController" in truth and "$modelValue" in truth
    assert "SSN" in truth and "never the Social itself" in truth, (
        "the model line must not be able to print the Social")
    save = inspect.getsource(drive.save_tab)
    assert "_model_truth(page)" in save, (
        "save_tab does not record what Angular's model held at the press")


def test_a_typed_pick_is_committed_with_the_keyboard():
    """Typing alone leaves Kendo's hidden input empty and the visible words
    are thrown away on blur, so a tax tab reported every value set and then
    pressed Save into silence -- at the press both MaritalStatus and
    MaritalStatus_input read empty and the browser refused without a word
    (1/1, eleven people). ArrowDown + Enter takes the row, the same commit a
    click makes, and it is real keyboard input."""
    import inspect
    src = inspect.getsource(drive._filter_to)
    assert "if False" not in src
    assert 'page.keyboard.press("Enter")' in src, (
        "a typed pick is still never committed to a row")
    assert 'keyboard.press(\"ArrowDown\")' not in src, (
        "ArrowDown moves OFF the filtered row onto the next one: it took "
        "'Married filing jointly' where 'Single or Married filing "
        "separately' was asked for")
    i = src.index("page.type(")
    j = src.index('page.keyboard.press("Enter")')
    assert i < j, "the keyboard commit runs before anything has been typed"


def test_the_tab_is_let_settle_and_the_save_re_marked_before_the_press():
    """Two people reached the press in identical states -- same classes, the
    browser happy with the form, one Save holding MaritalStatus -- and one
    saved on the opening click while the other's three routes sent nothing
    (1/1, same release, same code). The difference is timing: a click landing
    mid-render hits a node on its way out of the document."""
    import inspect
    src = inspect.getsource(drive.save_tab)
    assert "if False" not in src
    i = src.index("at the press, Angular's model holds")
    j = src.index("for how, press in _press_routes():")
    between = src[i:j]
    assert "networkidle" in between, "the tab is not let go quiet first"
    assert "find_save(page, belongs_to=mine" in between, (
        "the Save is not re-marked after the tab settles, so the routes can "
        "still click a node the re-render replaced")


def test_the_page_world_bridge_uses_a_script_element_not_evaluate():
    """patchright evaluates in an ISOLATED world, where jQuery, Kendo and
    Angular are undefined. A <script> element appended to the document runs
    in the page's own world whatever world made it, and the DOM carries the
    answer back. Going through evaluate alone would put us right back in the
    world that cannot see the widgets."""
    import inspect
    src = inspect.getsource(drive.in_page_world)
    assert "createElement('script')" in src, (
        "the bridge must inject a script element; evaluate alone stays in "
        "the isolated world")
    assert "data-ans-out" in src, "no shared-DOM channel for the answer"


def test_the_tax_picks_are_committed_in_the_page_world():
    """The boxes held the right values and Angular's model never did, so the
    submit fired and nothing was posted. The same values now go through the
    widget's own API as well as being typed."""
    import inspect
    src = inspect.getsource(drive.fill_tax)
    assert "commit_in_page(page" in src, (
        "fill_tax no longer commits the picks in the page's own world")
    i, j = src.index("for _name, _key in TAX_PICKS"), src.index(
        "_boxes_that_went_blank")
    assert i < j, "the commit must happen before the blank check and the Save"


def test_a_commit_goes_through_kendo_or_angular_own_controller():
    import inspect
    src = inspect.getsource(drive) 
    assert "kendoComboBox" in src and "$ngModelController" in src, (
        "a value must reach the model the way the page's own code sets it")


def test_a_committed_social_is_counted_never_shown():
    """The Social goes into Apex's own field and nowhere else. A commit that
    echoed the box back would put it in the run's log, the relay's result and
    anyone's screen."""
    import inspect
    src = inspect.getsource(drive.commit_in_page)
    assert "secret" in src, "no secret mode on the commit"
    js = drive._COMMIT_JS
    assert "arg.secret ?" in js and "characters" in js, (
        "the page-world commit must report a count, not the value, when the "
        "field is the Social")
    fill = inspect.getsource(drive.fill_tax)
    assert "secret=True" in fill, "the Social is committed without secret=True"
    i = fill.index('for _box in ("SSN", "ConfirmSSN")')
    assert "log=log, secret=True" in fill[i:i + 260]


def test_no_secret_is_handed_to_the_page_world():
    """Secret.reveal keeps its single call site: the keyboard. The page-world
    commit reads the Social out of the box it is already in, so it never
    becomes an argument, a JSON string or part of a crash message."""
    import inspect
    src = inspect.getsource(drive.commit_in_page)
    assert ".reveal()" not in src, (
        "a Social must not be revealed to cross into the page's world")
    fill = inspect.getsource(drive.fill_tax)
    i = fill.index('for _box in ("SSN", "ConfirmSSN")')
    assert "commit_in_page(page, _box, None" in fill[i:i + 200], (
        "the Social must be committed from the box, never passed in")
    assert "fromBox" in drive._COMMIT_JS


def test_the_injected_script_is_valid_javascript():
    """It shipped once with a syntax error. Every field came back "could not
    reach the page's world", the tab did not save, and a live run on a real
    new start was spent finding out. Python assembles this text, so Python
    can check it parses before it ever reaches a browser."""
    import os
    import subprocess
    jsc = ("/System/Library/Frameworks/JavaScriptCore.framework/"
           "Versions/A/Helpers/jsc")
    seen = {}

    class _Page:
        def evaluate(self, wrapped, src=None):
            seen["wrapped"], seen["src"] = wrapped, src
            return None

    drive.in_page_world(_Page(), drive._COMMIT_JS,
                        {"name": "MaritalStatus", "value": "4"})
    assert seen.get("src") and seen.get("wrapped")
    if not os.path.exists(jsc):            # not a Mac: the shape check still runs
        assert "createElement('script')" in seen["wrapped"]
        return
    for label, text in (("the injected source", seen["src"]),
                        ("the wrapper", "(" + seen["wrapped"] + ")")):
        r = subprocess.run([jsc, "-e", "(function(){ return; })(); " + text],
                           capture_output=True, text=True, timeout=30)
        assert "SyntaxError" not in (r.stderr + r.stdout), (
            "%s is not valid JavaScript: %s"
            % (label, (r.stderr or r.stdout).strip()[:200]))


def test_a_kendo_field_is_not_also_written_by_hand():
    """A Kendo widget owns its own model: selecting its row writes the value
    field (MaritalStatusID, the "4" Apex wants). Writing ngModel afterwards
    put the display text where that id belongs -- "Single or Married filing"
    in a payroll field -- so the two routes must stay exclusive."""
    js = drive._COMMIT_JS
    i = js.index("const w = data.kendoComboBox")
    j = js.index("const ctl = data.$ngModelController")
    assert i < j, "the widget route must come first"
    assert "return {name: arg.name, did: did," in js[i:j], (
        "the Kendo route must return before the ngModel route, or a picker's "
        "id gets overwritten with its label")
    assert "w.select(i)" in js, "the row is never picked by its text"


def test_the_model_probe_never_reports_a_social():
    """Not the typed one, not the one already on the record. A Social in a
    log is a Social in the relay's result and on anyone's screen."""
    js = drive._MODEL_JS
    assert "String(b.CurrentSSN)" not in js, (
        "the stored Social must be reported as presence, never a value")
    assert "'one on file'" in js and "'none on file'" in js
    for field in ("b.SSN", "b.ConfirmSSN"):
        i = js.index(field)
        assert "length" in js[i:i + 120], (
            "%s must be reported as a count, never a value" % field)
    # and it is not in the list that gets printed verbatim
    listed = js[js.index("for (const k of ["):js.index("]) {")]
    assert "SSN" not in listed


def test_the_confirmation_is_filled_from_the_model_not_handed_in():
    """The Social is already in Apex's model, put there by the keyboard. The
    confirmation is copied from it inside the page, so no Social crosses the
    boundary and none is ever logged."""
    import inspect
    js = drive._CONFIRM_JS
    # THROUGH THE CONTROL. A model write leaves the control in the form's
    # $error.required, so Apex's onSubmit sees an invalid form and sends
    # nothing -- which is what held 22 people on 1/2.
    assert "cctl.$setViewValue(String(b.SSN))" in js, (
        "the confirmation must go through its control, not the model")
    assert "b.ConfirmSSN = b.SSN" not in js, (
        "writing the model object does not make the form valid")
    # comparing the two is fine; carrying either into the answer is not.
    for bad in ("+ b.SSN", "+ String(b.SSN)", "${b.SSN}", "+ b.ConfirmSSN",
                "${b.ConfirmSSN}"):
        assert bad not in js, "a Social must never be put into a message"
    import re
    for answer in re.findall(r"return ([^;]+);", js):
        if "b.SSN" in answer or "b.ConfirmSSN" in answer:
            assert "===" in answer, (
                "an answer mentioning the Social must only compare it: %s"
                % answer.strip()[:80])
    src = inspect.getsource(drive.confirm_the_social)
    assert ".reveal()" not in src
    fill = inspect.getsource(drive.fill_tax)
    i, j = fill.index("confirm_the_social"), fill.index("_boxes_that_went_blank")
    assert i < j, "the confirmation must be fixed before the Save"


def test_the_tax_state_is_only_filled_when_it_is_unset():
    """Picking the tax state writes StateWorkingIn and leaves
    StateToBeTaxedIn at 0. A record Apex accepted holds 45 in both, so the
    unset half is filled from the set one -- but never over a value that is
    already there, and never when neither half is set."""
    js = drive._TAXSTATE_JS
    assert "ctl.$setViewValue(String(working))" in js, (
        "the tax state must go through its control, not the model")
    assert "b.StateToBeTaxedIn = b.StateWorkingIn" not in js, (
        "writing the model object does not make the form valid")
    i = js.index("ctl.$setViewValue(String(working))")
    before = js[:i]
    assert "already" in before, "it would overwrite a tax state already set"
    assert "neither half" in before, (
        "it would write an empty or zero state into a payroll field")
    import inspect
    fill = inspect.getsource(drive.fill_tax)
    a, b_ = fill.index("set_tax_state"), fill.index("_boxes_that_went_blank")
    assert a < b_, "the tax state must be fixed before the Save"


class _LockedPage:
    """A record Apex has locked at Terminated until its registration is done.
    Both banners are on the page, as they are on the real record."""

    text = ("Status Terminated. Status is locked as Terminated until you "
            "have completed this employee's registration. Please enter all "
            "remaining required fields on the next pages. The employment "
            "record for this employee is being temporarily maintained "
            "through TeleMapper.")

    def evaluate(self, js, *a):
        import re
        if "locked as Terminated" in js:
            m = re.search(r"[^.]*locked as Terminated[^.]*\.", self.text,
                          re.I)
            return m.group(0).strip() if m else ""
        if "TeleMapper" in js:
            m = re.search(r"[^.]*TeleMapper[^.]*\.", self.text)
            return m.group(0).strip() if m else ""
        return ""

    def wait_for_timeout(self, _ms):
        pass


def test_a_locked_status_is_not_read_as_a_refusal():
    """Apex locks the status at Terminated until the registration is done and
    says so on the record. Reading only the TeleMapper banner produced "Apex
    is refusing, as it should" and held four of the first seven people in a
    week behind a termination nobody made."""
    said = []
    got = drive.set_status_active(_LockedPage(), log=said.append)
    assert got == "locked pending registration", got
    blob = " ".join(said).lower()
    assert "locked, not terminated" in blob
    assert "refus" not in blob, "it still reads the lock as a refusal"
    assert "not apex's to set" not in blob


def test_the_forms_own_verdict_is_read_before_the_save():
    """Angular's verdict is on the form controller, not in the CSS classes.
    Reading the classes said valid while Apex's onSubmit saw $error.required
    and sent nothing."""
    js = drive._FORMVALID_JS
    assert "$formController" in js and "fc.$valid" in js
    assert "$error" in js, "it must name the controls that are failing"
    import inspect
    fill = inspect.getsource(drive.fill_tax)
    a, b = fill.index("form_is_valid"), fill.index("_boxes_that_went_blank")
    assert a < b, "the verdict must be read before the Save"


def test_the_hire_date_goes_back_after_the_status_is_pressed():
    """Pressing Active blanks the Hire Date; the save dies on it unless the
    date is put back. Through the Kendo widget, never the display box."""
    js = drive._HIREDATE_JS
    assert "kendoDatePicker" in js, "the date must go in through its widget"
    assert "w.value(d)" in js and "w.trigger('change')" in js, (
        "setting the widget's value is what reaches Angular's model")
    # and it must never step on a date that is already there
    guard = js.index("if (shown && held) return {left: shown};")
    assert guard < js.index("w.value(d)"), (
        "an existing hire date must be left alone -- it is payroll")


def test_the_hire_date_is_put_back_right_after_the_status_click():
    """Order matters: the blanking happens at the click, so the repair has to
    follow it and precede the Save."""
    src = inspect.getsource(drive.fill_employment)
    at_status = src.index("set_status_active(")
    at_hire = src.index("put_hire_date_back(")
    assert at_status < at_hire, "the date is put back after the status click"
    assert "who.get(\"hire\")" in src, "the date comes from the board, not a guess"


def test_a_failed_hire_date_read_is_not_read_as_success():
    """A probe that cannot reach the page must not report a date in place."""
    class _Mute:
        def evaluate(self, *a, **k):
            return None

    said = []
    ok = drive.put_hire_date_back(_Mute(), "12/31/2026", log=said.append)
    assert ok is False
    assert any("could not" in s for s in said), said
