"""The board as the ICD sees it in the icon.

Run against the real board.js in a browser, because the panel is where the
rules become visible: a step that reads done when it is not, or somebody who
disappears instead of being marked off, is a person who gets missed — which is
the whole thing this is meant to stop.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("patchright.sync_api")

from automations.icd_onboarding import board as B

PANEL = Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts" / "board.js"


@pytest.fixture
def page():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        pg.set_content("<body><div id='root'></div></body>")
        pg.evaluate("() => { window.chrome = {runtime: {sendMessage: (m, cb) => cb({ok: true})}}; }")
        pg.evaluate(PANEL.read_text(encoding="utf-8"))
        yield pg
        browser.close()


def _person(name, classroom="", off="", **steps):
    row = {"Week of": "11/02/2026", "Name": name.split()[0],
           "Last Name": " ".join(name.split()[1:]), "Classroom": classroom,
           "Terminated": off}
    for s in B.STEPS:
        row[s] = steps.get(s.replace(" ", "_"), "")
    return row


def _sep_texts(pg):
    """The group headings, WITHOUT the disclosure caret.

    These groups collapse (73086d6, 2026-11-19: "removed groups start shut"),
    so each heading carries a ▸/▾ caret that flips when it is clicked. These
    tests are about the GROUPING -- which reasons get their own heading and
    how many people are under each -- so the caret is noise, and asserting on
    it made two grouping tests fail for a glyph that was working as intended.
    """
    return [t.strip() for t in pg.eval_on_selector_all(
        "tr.sep",
        "els => els.map(e => e.textContent.replace(/[\\u25b8\\u25be]/g, ''))")]


def _show(pg, people, show_off=False):
    pg.evaluate("""([people, showOff]) => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.state.showOff = showOff;
        LucyBoard.render(document.getElementById('root'));
    }""", [people, show_off])
    return pg.inner_text("#root")


def test_the_panel_and_python_agree_on_the_steps(page):
    """Two lists of the same steps. If they drift the board shows the
    wrong thing rather than erroring, so this is the thing that catches it.

    An EMPTY person has no campaign, so both sides must answer with the AT&T
    list -- which is what every row was before the Campaign column existed."""
    js = page.evaluate("() => LucyBoard.remaining({})")
    assert js == list(B.steps_for({}))


def test_the_bands_match_the_printout(page):
    """The ladder, counted in steps somebody can actually do.

    The undone steps are taken off the FRONT of the list on purpose: the one
    on the end is Apex, which neither side counts towards the band, so
    truncating from the end would only ever test that rule and never this
    ladder."""
    steps = [s for s in B.steps_for({}) if s != B.APEX_STEP]
    for left, want in ((0, "done"), (1, "close"), (2, "close"), (3, "behind")):
        undone = steps[:left]
        done = {s: "x" for s in B.steps_for({}) if s not in undone}
        got = page.evaluate("p => LucyBoard.band(p)", done)
        assert got == want, "%d left should be %s" % (left, want)
        assert got == B.band_of({"remaining": list(undone)})


def test_apex_alone_does_not_keep_somebody_off_green(page):
    """Megan, 2026-12-09: Apex is pressed Thursday or Friday, so counting it
    left every person on the board short of 'done' from Monday to Wednesday --
    a board of 14 finished people read "0 fully done". Both sides skip it."""
    done = {s: "x" for s in B.steps_for({}) if s != B.APEX_STEP}
    assert page.evaluate("p => LucyBoard.band(p)", done) == "done"
    assert B.band_of({"remaining": [B.APEX_STEP]}) == "done"
    # ...but it is still a step that is OUTSTANDING, not one that vanished.
    assert B.APEX_STEP in B.steps_for({})
    assert page.evaluate("p => LucyBoard.remaining(p)", done) == [B.APEX_STEP]


def test_somebody_marked_off_is_hidden_until_asked_for(page):
    people = [_person("Ada Fournier"), _person("Bruno Castell", off="11/06/2026")]
    assert "Bruno" not in _show(page, people)
    shown = _show(page, people, show_off=True)
    assert "Bruno" in shown and "removed" in shown


def test_the_count_of_people_marked_off_is_offered(page):
    people = [_person("Ada Fournier"), _person("Bruno Castell", off="11/06/2026")]
    assert "show 1 removed" in _show(page, people)


def test_one_group_per_classroom_with_no_classroom_last(page):
    people = [_person("Ada Fournier", "Tuesday AM"), _person("Bruno Castell")]
    heads = page.evaluate("() => LucyBoard.grouped(LucyBoard.state.people).map(g => g.classroom)")
    _show(page, people)
    heads = page.evaluate("() => LucyBoard.grouped(LucyBoard.state.people.filter(p => !p.Terminated)).map(g => g.classroom)")
    assert heads == ["Tuesday AM", "No classroom yet"]


def test_whoever_is_furthest_behind_comes_first(page):
    nearly = _person("Ada Fournier", "A", **{s.replace(" ", "_"): "x" for s in B.STEPS[:8]})
    fresh = _person("Bruno Castell", "A")
    _show(page, [nearly, fresh])
    order = page.evaluate("() => LucyBoard.grouped(LucyBoard.state.people)[0].people"
                          ".map(p => p.Name)")
    assert order == ["Bruno", "Ada"]


def test_a_finished_person_reads_done_not_missing(page):
    done = _person("Ada Fournier", "A", **{s.replace(" ", "_"): "x" for s in B.STEPS})
    text = _show(page, [done])
    assert "Ada Fournier" in text and "done" in text


def test_the_summary_counts_only_people_still_on_the_board(page):
    people = [_person("Ada Fournier"), _person("Bruno Castell", off="11/06/2026")]
    _show(page, people)
    got = page.evaluate("() => LucyBoard.counts()")
    assert got["live"] == 1 and got["off"] == 1
    assert got["outstanding"] == len(B.steps_for({})), \
        "the one marked off is not chased"


def test_the_week_picker_offers_every_week(page):
    page.evaluate("""() => {
        LucyBoard.state.people = [];
        LucyBoard.state.weeks = ['11/09/2026', '11/02/2026'];
        LucyBoard.state.week = '11/09/2026';
        LucyBoard.render(document.getElementById('root'));
    }""")
    opts = page.eval_on_selector_all("#bd-week option", "els => els.map(e => e.textContent)")
    assert opts == ["11/09/2026", "11/02/2026"]


def test_every_person_offers_mark_off_and_a_classroom_box(page):
    _show(page, [_person("Ada Fournier")])
    assert page.locator(".bd-ask").count() == 1
    assert page.locator(".bd-cls").count() == 1
    assert page.locator(".bd-loc").count() == 1
    assert page.locator("#bd-print").count() == 1


def test_removing_somebody_asks_why_before_it_does_anything(page):
    """Megan, 2026-11-11: "when it's clicked we make them have a reason why".
    The press opens the question; nothing is written until a reason is picked,
    so a mis-click on a small button costs nothing."""
    _show(page, [_person("Ada Fournier")])
    assert page.locator(".whyrow").count() == 1
    assert page.locator(".whyrow:not([hidden])").count() == 0, "asks nothing yet"
    page.locator(".bd-ask").first.click()
    assert page.locator(".whyrow:not([hidden])").count() == 1
    offered = page.eval_on_selector_all(
        ".whyrow:not([hidden]) .bd-why", "els => els.map(e => e.textContent)")
    assert offered == list(B.REMOVAL_REASONS)
    assert page.locator(".whyrow:not([hidden]) .bd-other").count() == 1
    page.locator(".whyrow:not([hidden]) .bd-nvm").click()
    assert page.locator(".whyrow:not([hidden])").count() == 0, "cancel closes it"


def test_a_sign_in_error_is_somewhere_it_can_actually_be_seen():
    """It used to render inside #home, which is hidden until you ARE signed
    in — so a failed sign-in looked like nothing happening at all, which is
    exactly how it was reported (Megan, 2026-11-09: "it just clears out the
    pw")."""
    html = (Path(__file__).resolve().parents[2] / "extension" /
            "apex-new-starts" / "popup.html").read_text(encoding="utf-8")
    before_home = html.split('id="home"')[0]
    assert 'id="msg"' in before_home, (
        "#msg must sit outside the signed-in section, or sign-in errors are "
        "invisible")


def test_a_background_check_code_says_what_it_means_on_hover(page):
    """Megan asked for this twice: two letters mean nothing to somebody who
    does not already have the list. The browser's own `title` waits about a
    second and often never shows, so the panel carries its own tooltip and the
    meaning has to be ON the cell, not only in a colour."""
    _show(page, [_person("Ada Fournier", "A", BG_Status="Complete")])
    cell = page.locator("td.bg").first
    assert cell.inner_text().strip() == "C"
    tip = cell.get_attribute("data-tip") or ""
    assert "Complete" in tip and "NOT a pass" in tip, tip
    cell.hover()
    shown = page.locator(".bd-tip:not([hidden])")
    assert shown.count() == 1, "the tooltip has to actually appear"
    assert "Complete" in shown.inner_text()


def test_every_background_check_status_has_a_meaning(page):
    """A code with no explanation is the thing this exists to prevent."""
    _show(page, [_person("Ada Fournier")])
    got = page.evaluate("Object.values(window.LucyBoard.BG || {})"
                        ".map(g => [g.code, g.name, g.means])")
    assert got, "the status table is not reachable"
    for code, name, means in got:
        assert code and name and means, (code, name, means)


def _removed(name, why, classroom="A"):
    row = _person(name, classroom, off="11/10/2026")
    row[B.REMOVED_WHY] = why
    return row


def test_removed_people_are_grouped_by_reason(page):
    """Megan, 2026-11-11: "same reasons should be grouped together". Four No
    Shows under one heading is a fact about the week; the same four scattered
    down a list is something somebody has to count by hand."""
    people = [_person("Ada Fournier", "A"),
              _removed("Bruno Castell", "No Show"),
              _removed("Cara Dunne", "No Show"),
              _removed("Dane Ellis", "Failed BG")]
    _show(page, people, show_off=True)
    heads = _sep_texts(page)
    assert heads == ["Removed \u00b7 Failed BG (1)", "Removed \u00b7 No Show (2)"], heads
    # the reason is on the row itself too, not only in the heading above it
    assert "Failed BG" in page.inner_text("tr.b-gone td.gonewhy")


def test_a_removal_with_no_reason_is_not_hidden(page):
    """An older row from before the reason existed still has to show up --
    under a heading that says plainly that nobody recorded one."""
    _show(page, [_person("Ada Fournier", "A"),
                 _person("Bruno Castell", "A", off="11/10/2026")],
          show_off=True)
    heads = _sep_texts(page)
    assert heads == ["Removed \u00b7 No reason recorded (1)"], heads


def test_live_people_are_numbered_down_the_left(page):
    """Megan, 2026-11-11: "we need them numbered on the left" -- so two people
    on the phone can say "number 7" and mean the same row. Each removal group
    counts from 1 again, which is what makes its heading's count readable."""
    people = [_person("Ada Fournier", "A"), _person("Bruno Castell", "A"),
              _removed("Cara Dunne", "No Show"),
              _removed("Dane Ellis", "No Show")]
    _show(page, people, show_off=True)
    nums = page.eval_on_selector_all("td.no", "els => els.map(e => e.textContent)")
    assert nums == ["1", "2", "1", "2"], nums


def test_other_lets_somebody_type_a_reason_and_refuses_a_blank_one(page):
    """Megan, 2026-11-11: an Other option they can free type. A blank one is
    not a reason, though -- saving nothing would record a removal nobody can
    explain later, which is the whole point of asking."""
    _show(page, [_person("Ada Fournier", "A")])
    page.locator(".bd-ask").first.click()
    page.locator(".bd-other").first.click()
    assert not page.locator(".whypick").first.is_visible(), "the buttons give way"
    assert page.locator(".bd-whytext").first.is_visible()
    page.evaluate("""() => {
        const seen = [], old = window.chrome.runtime.sendMessage;
        window.chrome.runtime.sendMessage = (m, cb) => { seen.push(m); old(m, cb); };
        window.__seen = seen;
    }""")
    page.locator(".bd-whysave").first.click()
    assert page.evaluate("() => window.__seen.length") == 0, "a blank is not saved"
    page.locator(".bd-whytext").first.fill("Moved out of state")
    page.locator(".bd-whysave").first.click()
    # A plain wait, not wait_for_function: that one polls in an isolated
    # world where the page's own window.__seen does not exist.
    page.wait_for_timeout(500)
    sent = page.evaluate("() => window.__seen[0]")
    assert sent["call"] == "board_mark"
    assert sent["extra"]["action"] == "terminate"
    assert sent["extra"]["reason"] == "Moved out of state"


# ------------------------------- send digi docs to the people ticked off

def _dd(name, **steps):
    return _person(name, "A", **steps)


def test_an_ask_is_not_a_finished_step(page):
    """The panel must read NEEDS:/QUEUED: as outstanding, like Python does.

    A request writes QUEUED: into the Digi Docs cell. If the panel counted
    that as done it would turn the line green and drop the person off the
    outstanding list -- the one thing a request must not do.
    """
    got = page.evaluate("""() => ({
        ask: LucyBoard.remaining({'Digi Docs': 'QUEUED: digi docs asked for 11/22/2026'}),
        needs: LucyBoard.remaining({'Digi Docs': 'NEEDS: an email on the chart'}),
        real: LucyBoard.remaining({'Digi Docs': '11/22/2026'}),
    })""")
    assert "Digi Docs" in got["ask"], "a queued request read as done"
    assert "Digi Docs" in got["needs"], "an ask read as done"
    assert "Digi Docs" not in got["real"], "a real date must still count"


def test_the_panel_and_python_agree_on_the_ask_prefixes(page):
    """Two lists of the same prefixes. If they drift, the panel and the board
    disagree about who still owes a step."""
    from automations.icd_onboarding import board as B
    js = page.evaluate("() => LucyBoard.askPrefixes()")
    assert js == list(B.NOT_ANSWERS)


def test_only_sendable_rows_get_a_box(page):
    """A box that refuses when you click it is worse than no box."""
    _show(page, [_dd("Ada Fournier"),
                 _dd("Bruno Castell", Digi_Docs="11/20/2026"),
                 _person("Cara Dunne", "A", off="11/10/2026")],
          show_off=True)
    boxes = page.eval_on_selector_all(
        ".bd-pick", "els => els.map(e => e.dataset.who)")
    assert boxes == ["Ada Fournier"], boxes


def test_a_queued_person_keeps_their_box(page):
    """Their documents have NOT gone yet -- the job may still fail, and then
    somebody has to be able to ask again."""
    _show(page, [_dd("Ada Fournier",
                     Digi_Docs="QUEUED: digi docs asked for 11/22/2026")])
    boxes = page.eval_on_selector_all(
        ".bd-pick", "els => els.map(e => e.dataset.who)")
    assert boxes == ["Ada Fournier"]


def test_the_send_bar_is_hidden_until_somebody_is_picked(page):
    _show(page, [_dd("Ada Fournier"), _dd("Bruno Castell")])
    assert page.eval_on_selector("#bd-sendbar", "e => e.hidden") is True
    page.check(".bd-pick[data-who='Ada Fournier']")
    assert page.eval_on_selector("#bd-sendbar", "e => e.hidden") is False
    assert "1 person picked" in page.inner_text(".bd-sendn")
    page.check(".bd-pick[data-who='Bruno Castell']")
    assert "2 people picked" in page.inner_text(".bd-sendn")


def test_clear_unticks_everybody(page):
    _show(page, [_dd("Ada Fournier"), _dd("Bruno Castell")])
    page.check(".bd-pick[data-who='Ada Fournier']")
    page.click("#bd-sendclear")
    assert page.eval_on_selector_all(".bd-pick:checked", "e => e.length") == 0
    assert page.eval_on_selector("#bd-sendbar", "e => e.hidden") is True


def test_the_grid_rows_span_every_column(page):
    """Two rows span the whole grid; a miscount shears the table."""
    _show(page, [_dd("Ada Fournier")])
    widths = page.evaluate("""() => {
        const head = document.querySelectorAll('.bd-grid thead th').length;
        const body = [...document.querySelectorAll('.bd-grid tbody tr')]
            .map(tr => [...tr.children].reduce(
                (n, td) => n + (td.colSpan || 1), 0));
        return {head, body};
    }""")
    assert widths["body"], "no rows rendered"
    for w in widths["body"]:
        assert w == widths["head"], (w, widths["head"])


def test_the_test_button_sends_nothing(page):
    """A send cannot be undone, so the only other way to find out whether the
    path works was to send somebody their documents. The dry call runs the
    same checks and writes nothing."""
    calls = []
    page.evaluate("""() => { window.__calls = [];
        window.chrome = {runtime: {sendMessage: (m, cb) => {
            window.__calls.push(m);
            cb({ok: true, dry: !!(m.extra && m.extra.dry),
                queued: ['Ada Fournier'], refused: [], machine: 'Lucy 3'});
        }}}; }""")
    _show(page, [_dd("Ada Fournier"), _dd("Bruno Castell")])
    page.check(".bd-pick[data-who='Ada Fournier']")
    page.click("#bd-testdd")
    page.wait_for_timeout(200)
    sent = page.evaluate("() => window.__calls")
    assert sent, "the test button asked nothing"
    last = sent[-1]
    assert last["call"] == "board_digi_docs"
    assert last["extra"]["dry"] is True, "the test button must ask dry"
    assert last["extra"]["names"] == ["Ada Fournier"]
    said = page.inner_text(".bd-sendsaid")
    assert "TEST" in said and "nothing sent" in said, said


def test_the_send_button_is_not_dry(page):
    page.evaluate("""() => { window.__calls = [];
        window.chrome = {runtime: {sendMessage: (m, cb) => {
            window.__calls.push(m);
            cb({ok: true, queued: ['Ada Fournier'], refused: [],
                machine: 'Lucy 3'});
        }}};
        window.confirm = () => true; }""")
    _show(page, [_dd("Ada Fournier")])
    page.check(".bd-pick[data-who='Ada Fournier']")
    page.click("#bd-senddd")
    page.wait_for_timeout(200)
    # NOT the last call: a real send reloads the board afterwards, so
    # board_week is what arrives last.
    sends = page.evaluate(
        "() => window.__calls.filter(m => m.call === 'board_digi_docs')")
    assert len(sends) == 1, sends
    assert sends[0]["extra"]["dry"] is False


def test_a_cancelled_send_asks_nothing_at_all(page):
    """Cancel on the confirm must not reach Lucy."""
    page.evaluate("""() => { window.__calls = [];
        window.chrome = {runtime: {sendMessage: (m, cb) => {
            window.__calls.push(m); cb({ok: true});
        }}};
        window.confirm = () => false; }""")
    _show(page, [_dd("Ada Fournier")])
    page.check(".bd-pick[data-who='Ada Fournier']")
    page.click("#bd-senddd")
    page.wait_for_timeout(200)
    assert page.evaluate("() => window.__calls.length") == 0


def test_the_campaign_dropdown_offers_the_two_campaigns_and_saves(page):
    """Megan, 2026-12-05: a dropdown "to select which campaign a person is
    being onboarded for". A select with the right words in it, and blank
    first so nothing is guessed.
    """
    _show(page, [_dd("Ada Fournier")])
    got = page.evaluate("""() => {
        const s = document.querySelector('.bd-grid tbody select.bd-camp');
        if (!s) return null;
        return {who: s.dataset.who,
                opts: [...s.options].map(o => o.value),
                picked: s.value};
    }""")
    assert got, "no campaign dropdown on the row"
    assert got["who"] == "Ada Fournier"
    assert got["opts"] == ["", "AT&T", "Spectrum"]
    assert got["picked"] == "", "a campaign was guessed"


def test_a_row_whose_campaign_is_already_set_comes_back_selected(page):
    """A saved answer has to show as the picked one, or somebody re-picks it
    every time they open the panel.
    """
    row = _dd("Bas Teller")
    row["Campaign"] = "Spectrum"
    _show(page, [row])
    assert page.evaluate(
        "() => document.querySelector('.bd-grid tbody select.bd-camp').value"
    ) == "Spectrum"


def test_the_campaign_heading_sits_with_the_other_side_columns(page):
    """Beside Classroom, not out among the vertical step headings -- it is a
    thing about the person, read across, not a step read down.
    """
    _show(page, [_dd("Ada Fournier")])
    heads = page.evaluate(
        "() => [...document.querySelectorAll('.bd-grid thead th')]"
        ".map(t => t.className + '|' + t.textContent.trim())")
    camp = [i for i, h in enumerate(heads) if h.startswith("h-camp")]
    cls = [i for i, h in enumerate(heads) if h.startswith("h-cls")]
    assert camp and cls, (camp, cls, heads)
    assert camp[0] == cls[0] - 1, heads
    assert heads[camp[0]].endswith("|Campaign")


def test_the_panel_knows_charters_steps_are_spectrums_alone(page):
    """The panel carries its own copy of the step list, so a drift here shows
    the office a different row from the one the printed sheet shows."""
    from automations.shared import campaign as CAMP

    att = page.evaluate("() => LucyBoard.stepsFor({'Campaign': 'AT&T'})")
    spec = page.evaluate("() => LucyBoard.stepsFor({'Campaign': 'Spectrum'})")
    assert att == list(B.steps_for({"Campaign": "AT&T"}))
    assert spec == list(B.steps_for({"Campaign": "Spectrum"}))
    for box in CAMP.CHARTER_STEPS:
        assert box not in att and box in spec, box
    for step in CAMP.NA_STEPS:
        assert step in att and step not in spec, step


def test_the_panel_leaves_a_blank_campaign_exactly_as_it_was(page):
    blank = page.evaluate("() => LucyBoard.stepsFor({})")
    assert blank == page.evaluate("() => LucyBoard.stepsFor({'Campaign': 'AT&T'})")
    assert blank == list(B.steps_for({}))


def test_the_panel_counts_a_spectrum_rep_out_of_their_own_list(page):
    """"6 of 10 done" for somebody who has finished everything there is was
    the arithmetic this closes."""
    person = _person("Ana Ruiz")
    person["Campaign"] = "Spectrum"
    left = page.evaluate("p => LucyBoard.remaining(p)", person)
    assert "Onboarding Quizzes" not in left
    assert "Charter D2D Course" in left
    assert len(left) == len(B.remaining(dict(person, **{"Campaign": "Spectrum"})))


def test_the_extension_has_no_gender_column():
    """Megan, 2026-11-24: "gender now is just assumed based on name and does
    not belong on the OBCL. It'll only come into play on the Apex fill" --
    and again 2026-12-07, because the Python board dropped it that day and
    the extension did not.

    The picker sat blank on every row, which on a board of ticks reads as a
    step nobody has done.
    """
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts"
    js = (root / "board.js").read_text(encoding="utf-8")
    html = (root / "popup.html").read_text(encoding="utf-8")
    for bad in ("h-gen", "bd-gen", "GENDERS", "board_gender", "td.gen"):
        assert bad not in js, "board.js still carries %r" % bad
        assert bad not in html, "popup.html still carries %r" % bad
    # The column before it must still be there -- so this test cannot pass
    # just because the header block moved or was deleted wholesale. The
    # heading gained a sort attribute on 2026-12-09, hence the two pieces
    # rather than one literal.
    assert "'<th class=\"h-loc\"' + sortable('Location')" in js, \
        "the Location heading must still be there"
    assert ">Location'" in js, "...and must still say Location"


def test_no_body_cell_claims_the_whole_table_width():
    """`width: 100%` on a `<td>` is how Campaign swallowed half the screen.

    Under `table-layout: fixed` the heading row settles the widths -- and in
    the popup it did -- but Full screen sets `width: auto` on the table, and
    there the body cells won. Measured in a browser at a 1800px window:
    Campaign 1114px and the step columns 16px each with the rule, 133px and
    27px without it (Megan, 2026-12-07: "campaign has way too much deadspace
    / stretched too much").

    The width belongs to what is INSIDE the cell -- the select, the input --
    not to the cell.
    """
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts"
    css = (root / "popup.html").read_text(encoding="utf-8")
    for block in re.findall(r"\.bd-grid td\.(?:camp|cls|loc)[^{}]*\{[^}]*\}", css):
        head = block.split("{")[0]
        # a rule that only names cells must not set a width; one that also
        # names what is inside them (`td.cls input`) may.
        if re.search(r"(select|input)", head):
            continue
        assert "width" not in block.split("{")[1], \
            "a body cell claims a width again: %s" % " ".join(block.split())[:110]


def test_full_screen_gives_every_side_column_a_width():
    """With the table at `width: auto`, whichever column has no number takes
    the rest of a 2000px screen. Name is the one that is allowed to."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts"
    css = (root / "popup.html").read_text(encoding="utf-8")
    for col in ("h-nm", "h-camp", "h-cls", "h-loc"):
        assert "body.full .bd-grid th.%s { width:" % col in css, col


def test_a_no_show_is_collapsed_into_the_removed_drawer(page):
    """Megan, 2026-12-09: "it should only show those marked as yes to showed
    up in app stream. the no shows should be collapsed in the 'show removed'
    section". On Raf's 12/07 board that was 43 no-shows burying the 38 people
    who actually turned up.

    AppStream filling "Showed Up" is the whole test: somebody whose start day
    has not arrived is NOT a no-show, and nothing is written to the sheet --
    they come straight back the moment AppStream fills it."""
    came = _person("Ada Fournier")
    came["Start"], came["Showed Up"] = "11/02/2026", "11/02/2026"
    never = _person("Bruno Castell")
    never["Start"] = "11/02/2026"               # due, and AppStream says nothing
    later = _person("Cleo Ngata")
    later["Start"] = "01/05/2099"               # not due yet, so not a no-show

    shown = _show(page, [came, never, later])
    assert "Ada" in shown, "somebody AppStream marked as showed up is on the board"
    assert "Cleo" in shown, "somebody who has not started yet is not a no-show"
    assert "Bruno" not in shown, "a no-show is collapsed, not listed"

    # ...and asking for the removed drawer brings them back, under 'No Show'.
    back = _show(page, [came, never, later], show_off=True)
    assert "Bruno" in back
    assert "No Show" in back


def test_every_heading_can_sort_the_board(page):
    """Megan, 2026-12-09: "I want to be able to sort this obcl ext by any
    column as well". Name, the three editable columns and every step."""
    want = ["name", "Campaign", "Classroom", "Location"] + list(B.STEPS)
    _show(page, [_person("Ada Fournier")])
    got = page.evaluate(
        "() => [...document.querySelectorAll('.bd-grid thead [data-sort]')]"
        "        .map(th => th.dataset.sort)")
    assert got == want, "every heading sorts, in the order they are drawn"


def test_sorting_by_a_step_puts_the_people_who_did_it_together(page):
    """A step column sorts by DONE or NOT, never by the text in the cell --
    the cells hold dates, 'PA', 'RQ' and NEEDS:/QUEUED: notes, and sorting
    those as words puts a date above a tick for no readable reason."""
    done = _person("Zoe Done", **{"Blue_Ink": "11/02/2026"})
    notyet = _person("Ada Waiting")
    queued = _person("Mo Queued", **{"Blue_Ink": "QUEUED: 11/02"})

    order = page.evaluate("""people => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.state.sort = {key: 'Blue Ink', dir: -1};
        LucyBoard.render(document.getElementById('root'));
        return [...document.querySelectorAll('.bd-grid tbody td.nm')]
                 .map(td => td.textContent.trim().split(' ')[0]);
    }""", [notyet, done, queued])

    assert order[0] == "Zoe", "the one who has done it comes first"
    # QUEUED is an ask, not an answer, so it sorts with the outstanding ones.
    assert set(order[1:]) == {"Ada", "Mo"}


def test_clicking_the_same_heading_three_times_gives_the_grouping_back(page):
    """There has to be a way back to the classroom grouping without a reload."""
    _show(page, [_person("Ada Fournier"), _person("Bo Marsh")])
    seq = page.evaluate("""() => {
        const out = [];
        const th = () => document.querySelector('.bd-grid thead [data-sort="name"]');
        for (let i = 0; i < 3; i++) {
            th().click();
            out.push(LucyBoard.state.sort
                     ? LucyBoard.state.sort.dir : null);
        }
        return out;
    }""")
    assert seq == [1, -1, None], "down, up, then back to the grouping"


def test_a_step_this_campaign_never_asks_for_is_greyed_not_blank(page):
    """Megan, 2026-12-10: "if the campaign doesn't require some of these
    boxes then they should be grayed out."

    White means "not done yet" everywhere else on this grid, so an AT&T line
    sitting beside seven blank Charter columns read as seven steps
    outstanding -- while its own badge, which has counted per campaign since
    12/09, said 8/10. The row now agrees with its badge.
    """
    att = _person("Ann Att")
    att["Campaign"] = "AT&T"
    spec = _person("Sam Spectrum")
    spec["Campaign"] = "Spectrum"

    greyed = page.evaluate("""people => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.state.sort = {key: 'name', dir: 1};
        LucyBoard.render(document.getElementById('root'));
        return [...document.querySelectorAll('.bd-grid tbody tr')]
          .filter(tr => tr.querySelector('td.nm'))
          .map(tr => ({
            who: tr.querySelector('td.nm').textContent.trim().split(' ')[0],
            na: [...tr.querySelectorAll('td.na')].length,
            all: [...tr.querySelectorAll('td.na')]
                   .every(td => !td.textContent.trim())}));
    }""", [spec, att])

    by = {r["who"]: r for r in greyed}
    self_steps = len(B.STEPS)
    # Each campaign greys exactly the columns it does not use, and the two
    # campaigns grey DIFFERENT ones -- the test would pass on a bug that
    # greyed every blank cell, so it pins the counts against steps_for.
    att_used = len(B.steps_for({"Campaign": "AT&T"}))
    spec_used = len(B.steps_for({"Campaign": "Spectrum"}))
    assert by["Ann"]["na"] == self_steps - att_used, by
    assert by["Sam"]["na"] == self_steps - spec_used, by
    assert by["Ann"]["na"] != by["Sam"]["na"], "both campaigns greyed the same"
    # A greyed cell carries no glyph: it is not a tick and not a blank.
    assert by["Ann"]["all"] and by["Sam"]["all"]


def test_every_bg_status_the_sheet_writes_has_a_colour(page):
    """Megan, 2026-12-10: "if they fail BG then it should be red."

    bg_check_sync owns the words that land in the BG column. When it gained
    "Score FAIL" (ee9ae53b) the extension's map still only knew 'failed', so
    a failed check rendered as bg-unknown -- pale grey-blue, the colour for
    "not a status we recognise" -- and read like a note rather than a stop.
    This walks bg_check_sync's own list so the next new status fails here
    instead of on Megan's screen.
    """
    from automations.bg_check_sync import parse
    known = page.evaluate(
        "statuses => statuses.map(s => {"
        "  const g = LucyBoard.BG[s.toLowerCase()];"
        "  return [s, g ? g.cls : null];"
        "})", list(parse.RANK))
    missing = [s for s, cls in known if not cls]
    assert not missing, "no colour for: %s" % missing
    by = dict(known)
    assert by["Score FAIL"] == "bg-fail", by
    assert by["Failed"] == "bg-fail", by
    assert by["Passed"] == "bg-pass", by


def test_owner_submitted_people_leave_the_working_list(page):
    """Megan, 2026-12-10: "once someone has been ownersubmitted, we should
    move them to a section called 'Owner Submitted' so that the focus is on
    who still needs something ... split by campaign and not collapsed."

    The section is per campaign, it is NOT collapsed (no caret, no hidden
    class), and a row carrying a stop never reaches it however Owner Submit
    came to be ticked.
    """
    att = _person("Sam Submitted", "A", **{"Owner_Submit": "12/08/2026"})
    att["Campaign"] = "AT&T"
    spec = _person("Sue Sent", "A", **{"Owner_Submit": "12/08/2026"})
    spec["Campaign"] = "Spectrum"
    busy = _person("Ada Working", "A")
    busy["Campaign"] = "AT&T"
    # Owner Submit ticked, but the check failed: never a settled line.
    bad = _person("Flo Failed", "A", **{"Owner_Submit": "12/08/2026",
                                        "BG_Status": "Score FAIL"})
    bad["Campaign"] = "AT&T"

    out = page.evaluate("""people => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.state.sort = null;
        LucyBoard.render(document.getElementById('root'));
        const heads = [...document.querySelectorAll('.bd-grid tr.sep-sub')];
        const rows = [...document.querySelectorAll('.bd-grid tbody tr')];
        const order = rows.map(tr => tr.classList.contains('sep-sub')
            ? 'HEAD:' + tr.textContent.trim()
            : (tr.querySelector('td.nm')
                 ? tr.querySelector('td.nm').textContent.trim().split(' ')[0]
                 : null)).filter(Boolean);
        return {order: order,
                heads: heads.map(h => h.textContent.trim()),
                carets: heads.filter(h => h.querySelector('.off-caret')).length,
                hidden: rows.filter(tr => tr.className.indexOf('og-hid') >= 0).length};
    }""", [att, spec, busy, bad])

    # Both unfinished lines come first, then the per-campaign headings.
    assert out["order"].index("Ada") < out["order"].index("HEAD:Owner Submitted · AT&T (1)"), out["order"]
    assert out["order"].index("Flo") < out["order"].index("HEAD:Owner Submitted · AT&T (1)"), out["order"]
    assert "Owner Submitted · AT&T (1)" in out["heads"], out["heads"]
    assert "Owner Submitted · Spectrum (1)" in out["heads"], out["heads"]
    # Not collapsed: no caret on the heading, nothing hidden under it.
    assert out["carets"] == 0, out
    assert out["hidden"] == 0, out


def test_each_column_heading_says_which_campaign_needs_it(page):
    """Megan, 2026-12-10: Spectrum-only columns dark green, AT&T-only the
    same blue as the AT&T bar, and gold where both campaigns do the step.

    Read off the same two lists steps_for filters by, so a step added to
    either one is coloured without anybody editing the header code.
    """
    att_only = set(B.STEPS) - set(B.steps_for({"Campaign": "Spectrum"}))
    spec_only = set(B.STEPS) - set(B.steps_for({"Campaign": "AT&T"}))
    both = set(B.STEPS) - att_only - spec_only
    assert att_only and spec_only and both, "the three sets must be real"

    # A row is needed: with nobody on the board there is no table to read
    # headings off, and every lookup comes back None.
    somebody = _person("Ann Att", "A")
    somebody["Campaign"] = "AT&T"
    got = page.evaluate("""people => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.render(document.getElementById('root'));
        const out = {};
        document.querySelectorAll('.bd-grid thead th.h-st').forEach(th => {
            const t = th.textContent.replace(/[\\u25b2\\u25bc]/g, '').trim();
            if (!t) return;
            out[t] = th.classList.contains('h-att') ? 'att'
                   : th.classList.contains('h-spec') ? 'spec'
                   : th.classList.contains('h-both') ? 'both' : null;
        });
        return out;
    }""", [somebody])

    def lab(s):
        return {"UID Request": "UID Requested", "Added to APEX": "Added to Apex"}.get(s, s)

    for s in att_only:
        assert got.get(lab(s)) == "att", (s, got.get(lab(s)))
    for s in spec_only:
        assert got.get(lab(s)) == "spec", (s, got.get(lab(s)))
    for s in both:
        assert got.get(lab(s)) == "both", (s, got.get(lab(s)))


def test_clicking_a_name_says_what_that_person_is_missing(page):
    """Megan, 2026-12-10: "Maybe if we click their name on the list a box can
    pop up like that square of what they are missing."

    The square used to sit in a panel above the board, which answered the
    question for everybody at once and cost the top of the screen to do it.
    Most of the time the question is about one person, and that person is
    already being looked at -- so the name is the handle.
    """
    behind = _person("Ada Behind", "A")
    behind["Campaign"] = "AT&T"
    done = _person("Cy Done", "A", **{s.replace(" ", "_"): "x"
                                      for s in B.steps_for({"Campaign": "AT&T"})})
    done["Campaign"] = "AT&T"

    got = page.evaluate("""people => {
        LucyBoard.state.people = people;
        LucyBoard.state.week = '11/02/2026';
        LucyBoard.state.weeks = ['11/02/2026'];
        LucyBoard.state.sort = null;
        const root = document.getElementById('root');
        LucyBoard.render(root);
        const out = {panel: !!document.querySelector('.bd-focus-list')};
        const cell = [...root.querySelectorAll('td.nm[data-open]')]
            .find(td => td.dataset.open === 'Ada Behind');
        out.clickable = !!cell;
        if (cell) {
            cell.click();
            const box = document.querySelector('.bd-pop');
            out.opened = !!box;
            if (box) {
                out.who = box.querySelector('b').textContent.trim();
                out.n = box.querySelector('.fc-n').textContent.trim();
                out.chips = [...box.querySelectorAll('.fc-chips i')]
                    .map(i => i.textContent.trim());
            }
            document.body.click();
            out.shut = !document.querySelector('.bd-pop');
        }
        return out;
    }""", [behind, done])

    # The panel above the board is gone.
    assert got["panel"] is False
    assert got["clickable"] and got["opened"], got
    assert got["who"] == "Ada Behind", got
    # The steps are NAMED, not counted.
    assert "Owner Submit" in got["chips"], got
    assert got["n"].endswith("left"), got
    # And it goes away again.
    assert got["shut"] is True, got


def _print_header(pg, people, room):
    """The step columns the printed sheet actually carries for that room."""
    return pg.evaluate("""([people, room]) => {
        LucyBoard.state.people = people;
        let html = '';
        window.open = () => ({ document: { write: h => { html += h; }, close(){} },
                               focus(){}, print(){} });
        LucyBoard.printSheets(room);
        const m = /<thead><tr>([\\s\\S]*?)<\\/tr><\\/thead>/.exec(html);
        return m ? [...m[1].matchAll(/<th[^>]*>(.*?)<\\/th>/g)].map(x => x[1]) : [];
    }""", [people, room])


def test_a_room_prints_only_its_own_campaigns_columns(page):
    """An AT&T classroom was going in with Charter D2D Course and Data
    Security Course as blank boxes, which reads as work owed (Megan,
    2026-12-14). The screen already blacks those out; paper was printing
    every column there is."""
    att = [_person("A One", classroom="Bas"), _person("A Two", classroom="Bas")]
    for p in att:
        p["Campaign"] = "AT&T"
        p["Start"] = "11/02/2026"
    got = _print_header(page, att, "Bas")
    assert "Charter D2D Course" not in got, got
    assert "Data Security Course" not in got, got
    assert "Contact Added" in got, got


def test_a_room_with_both_campaigns_keeps_both_sets(page):
    """The union over the room's own people, never the first person's
    steps: dropping a set would hide real work from half the room."""
    both = [_person("A One", classroom="Bas"), _person("S One", classroom="Bas")]
    both[0]["Campaign"], both[1]["Campaign"] = "AT&T", "Spectrum"
    for p in both:
        p["Start"] = "11/02/2026"
    got = _print_header(page, both, "Bas")
    assert "Charter D2D Course" in got, got
    assert "Contact Added" in got, got


def test_added_to_apex_is_not_on_paper(page):
    """It happens after the room, on a machine, by us."""
    att = [_person("A One", classroom="Bas")]
    att[0]["Campaign"], att[0]["Start"] = "AT&T", "11/02/2026"
    assert "Added to Apex" not in _print_header(page, att, "Bas")
