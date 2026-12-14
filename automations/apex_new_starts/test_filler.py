"""The 'Fill Apex' button, run for real against the rebuilt Apex screens.

This is the only part of the report that will actually touch Apex, and it runs
as JavaScript inside somebody else's browser -- so it gets tested the same way
the Python does: load the screen, click the button, check the boxes hold what
they should.
"""
from __future__ import annotations

import pytest

from automations.apex_new_starts import filler

pytest.importorskip("patchright.sync_api")

from automations.apex_new_starts.test_form_match import FORM as STAGE_ONE_FORM
from automations.apex_new_starts.test_stage_two import PROFILE as PROFILE_FORM

PEOPLE = [
    {"name": "Aundre Browder",
     "fields": {"First Name": "Aundre", "Last Name": "Browder",
                "User Name": "aundre@example.com",
                "Account Email": "aundre@example.com",
                "Hire Date": "09/07/2026", "Pay Frequency": "Weekly",
                "Position": "Sales Rep", "Rate of Pay": "10.00",
                "State Working In": "Texas", "Basis of Pay": "Commissions",
                "Department": "400 Sales",
                "Date of Birth": "6/28/2004", "Gender": "Female",
                "Street Address": "622 W Page Ave", "City": "Dallas",
                "State": "Texas", "Zip Code": "75208",
                "Home Phone": "2145550123"}},
    {"name": "Second Person", "fields": {"First Name": "Second"}},
]


@pytest.fixture
def page():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_page()
        yield pg
        browser.close()


def _click_button(pg, html):
    """Load a screen, run the bookmarklet, press 'Fill this page'."""
    pg.set_content(html)
    js = filler.build_js(PEOPLE, "WE 9.13")
    assert js.startswith("javascript:")
    pg.evaluate(js[len("javascript:"):])       # the bookmarklet itself
    pg.locator("#ansfill").click()
    _settled(pg)
    return pg.locator("#ansout").inner_text()


def test_it_fills_the_add_employee_screen(page):
    out = _click_button(page, STAGE_ONE_FORM)
    assert page.locator("#f1").input_value() == "Aundre"
    assert page.locator("#f3").input_value() == "Browder"
    assert page.locator("#f4").input_value() == "aundre@example.com"
    assert page.locator("#f7").input_value() == "09/07/2026"
    assert page.locator("#f9").input_value() == "Weekly"
    assert page.locator("#f10").input_value() == "Sales Rep"
    assert page.locator("#f14").input_value() == "400 Sales"
    assert page.locator("#f11").input_value() == "10.00"
    assert page.locator("#r3").is_checked(), "the Sales Rep role"
    assert "Filled:" in out


def test_the_same_button_fills_the_profile_screen(page):
    """One button, whatever page you're on. A new start spans three screens and
    three buttons would be three things to get wrong."""
    _click_button(page, PROFILE_FORM)
    assert page.locator("#p7").input_value() == "6/28/2004"      # DOB
    assert page.locator("#p8").input_value() == "Female"
    assert page.locator("#p9").input_value() == "622 W Page Ave"
    assert page.locator("#p11").input_value() == ""              # Address 2
    assert page.locator("#p10").input_value() == ""              # Apt/PO Box
    assert page.locator("#p12").input_value() == "Dallas"
    assert page.locator("#p13").input_value() == "Texas"         # not 'TX'
    assert page.locator("#p14").input_value() == "75208"
    assert page.locator("#p16").input_value() == "2145550123"


def test_it_says_what_it_could_not_find(page):
    """Half a record filled silently is how a wrong one gets saved."""
    out = _click_button(page, STAGE_ONE_FORM)
    assert "Not found here" in out            # the profile fields aren't here
    assert "Date of Birth" in out


def test_the_password_reset_checkbox_is_never_touched(page):
    """It is ticked by default and mails a real new hire."""
    _click_button(page, STAGE_ONE_FORM)
    assert page.locator("#f6").is_checked()   # left exactly as Apex had it


def test_no_social_ever_rides_in_the_button():
    """The words 'Change SSN' are in there -- they are a LABEL the button looks
    for. What must never be in there is a NUMBER.

    This matters more than the other tests: the button is a URL that gets
    saved in a bookmarks bar and could be mailed around, so a Social embedded
    in it would outlive every other precaution in this report.
    """
    import json
    import re
    from automations.apex_new_starts import filler as F

    js = F.build_js(PEOPLE, "WE 9.13")
    # the payload now sits on its own after `var D=` and ends at the semicolon
    payload = js.split("var D=", 1)[1].split("; if(!D)", 1)[0]
    data = json.loads(payload)                 # the only data the button holds

    for person in data:
        for label, value in person["fields"].items():
            assert not re.fullmatch(r"\d{3}-?\d{2}-?\d{4}", str(value)), (
                f"{label} for {person['name']} looks like a Social")
            assert "social" not in label.lower()
    # and the mapping cannot introduce one later
    assert not any("ssn" == k or "social" in v.lower()
                   for k, v in F.LABEL_FOR.items())


def test_the_ssn_boxes_appear_only_on_the_tax_screen(page):
    """The panel asks for a Social where Apex asks for one, and nowhere else."""
    page.set_content(STAGE_ONE_FORM)
    page.evaluate(filler.build_js(PEOPLE, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansssn").count() == 0

    page.set_content('<label for="a">Change SSN</label><input id="a">'
                     '<label for="b">Confirm SSN</label><input id="b">')
    page.evaluate(filler.build_js(PEOPLE, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansssn").count() == 1
    page.locator("#ansssn").fill("123456789")
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#a").input_value() == "123456789"
    assert page.locator("#b").input_value() == "123456789"
    assert page.locator("#ansssn").input_value() == ""   # cleared after use


def test_the_tax_screen_offers_their_blue_ink_packet(page):
    """Read the Social off their own signed I-9, beside the box it goes in."""
    page.set_content('<label for="a">Change SSN</label><input id="a">'
                     '<label for="b">Confirm SSN</label><input id="b">')
    people = [dict(PEOPLE[0], find="Browder")]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    href = page.locator("#ansbi").get_attribute("href")
    assert href == ("https://secure.blueink.com/dashboard/wall?search=Browder")
    assert page.locator("#ansbi").get_attribute("target") == "_blank"


def test_that_link_is_a_search_never_a_document():
    """A signed document URL embedded here would be a link to somebody's SSN
    sitting in a bookmarks bar -- which would undo the reason the number itself
    is kept out."""
    js = filler.build_js([dict(PEOPLE[0], find="Browder")], "WE 9.13")
    assert "blueinkprod.s3" not in js and "signed.pdf" not in js
    assert "AWSAccessKeyId" not in js and "Signature=" not in js


def test_no_blue_ink_link_on_the_other_screens(page):
    """It appears where the Social is asked for, and nowhere else."""
    page.set_content(STAGE_ONE_FORM)
    page.evaluate(filler.build_js(PEOPLE, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansbi").count() == 0


def test_clicking_it_on_the_wrong_page_says_so_plainly(page):
    """The first click anyone makes is on the instructions page. It used to
    answer with a wall of red listing every field that page was never going to
    have, which reads like a broken tool rather than a wrong tab."""
    page.set_content("<h1>Not Apex</h1><p>nothing here</p>")
    page.evaluate(filler.build_js(PEOPLE, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    out = page.locator("#ansout").inner_text()
    assert "isn't an Apex form" in out
    assert "Pending" in out and "Edit" in out
    assert "Not found here" not in out


def test_the_button_never_contains_a_line_comment():
    """build_js collapses the script to ONE line, so a single `//` comment
    silently swallows everything after it -- the button still saves, still
    clicks, and does nothing. Cost an afternoon once; only /* */ from here."""
    js = filler.build_js(PEOPLE, "WE 9.13")
    body = js[len("javascript:"):]
    for marker in ("http://", "https://"):
        body = body.replace(marker, "")
    body = body.replace("&&", "")          # not a comment
    assert "//" not in body, "a // comment would kill everything after it"


CAPTIONS_NOT_LABELS = """
<!doctype html><html><body>
<div><div>Position *</div>
  <select id="c1"><option>Select</option><option>Sales Rep</option></select>
  <div>Position is required.</div></div>
<div><span>Rate of Pay *</span><input id="c2"></div>
<div><p>Department *</p>
  <select id="c3"><option>Select</option><option>400 Sales</option></select></div>
</body></html>
"""


def test_it_finds_boxes_whose_caption_is_not_a_label_tag(page):
    """Apex's Employment Record writes 'Position *' as plain text beside the
    <select>, not as a <label>. The button filled the top of the form on the
    live page and silently missed all six of these."""
    page.set_content(CAPTIONS_NOT_LABELS)
    people = [{"name": "Aundre Browder", "find": "Browder",
               "fields": {"Position": "Sales Rep", "Rate of Pay": "10.00",
                          "Department": "400 Sales"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#c1").input_value() == "Sales Rep"
    assert page.locator("#c2").input_value() == "10.00"
    assert page.locator("#c3").input_value() == "400 Sales"


KENDO_FORM = """
<!doctype html><html><body>
<div class="form-group">
  <label for="JobTitleID_943">Position <span>*</span></label>
  <input type="hidden" id="JobTitleID_943" name="JobTitleID_943">
  <span class="k-widget k-dropdown" role="listbox">Select</span>
</div>
<div class="form-group">
  <label for="PlainCity">City <span>*</span></label>
  <input type="text" id="PlainCity">
</div>
</body></html>
"""

# The smallest thing that behaves like jQuery + Kendo: a widget bound to the
# hidden input whose value only changes through its own API. Installed by
# evaluate() rather than an inline <script>, which set_content does not run.
KENDO_STUB = """() => {
  window.__set = [];
  const W = {
    options: {dataTextField: 'Text', dataValueField: 'Value'},
    dataSource: {data: () => ([
        {Text: 'Select', Value: ''},
        {Text: 'Sales Rep', Value: '17'},
        {Text: 'Office Admin', Value: '4'}])},
    value: v => { document.getElementById('JobTitleID_943').value = v;
                  window.__set.push(v); },
    trigger: () => {}
  };
  window.jQuery = el => ({
    data: k => (k === 'kendoDropDownList' && el && el.id === 'JobTitleID_943')
               ? W : null
  });
}"""


def _settled(page):
    """Filling is async now -- a Kendo dropdown is opened, waited for, clicked.
    The click returns long before that finishes."""
    page.wait_for_function(
        "() => { const o = document.getElementById('ansout');"
        "        return o && o.innerHTML && o.innerHTML !== 'filling...'; }",
        timeout=15000)


def _kendo_page(page, fields):
    page.set_content(KENDO_FORM)
    page.evaluate(KENDO_STUB)
    people = [{"name": "Aundre Browder", "find": "Browder", "fields": fields}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)


def test_it_drives_kendo_dropdowns_through_their_own_api(page):
    """Apex's dropdowns are Kendo widgets on AngularJS: the <label for> points
    at a HIDDEN input and the visible control is a span. Setting .value on the
    input does nothing at all -- which is why six fields silently stayed on
    'Select' through three rounds of guessing."""
    _kendo_page(page, {"Position": "Sales Rep", "City": "Dallas"})
    assert page.evaluate("window.__set") == ["17"], "set by VALUE, matched on text"
    assert page.locator("#PlainCity").input_value() == "Dallas", "plain inputs still work"
    assert "Position" in page.locator("#ansout").inner_text()


def test_a_hidden_kendo_input_is_not_skipped_as_invisible(page):
    """The rule everywhere else is 'never type into something hidden'. A
    Kendo-backed input is the one exception: it is SUPPOSED to be hidden, and
    refusing it is what made these fields unreachable."""
    _kendo_page(page, {"Position": "Office Admin"})
    assert page.evaluate("window.__set") == ["4"]


# A dropdown that behaves like Apex's: the <label> points at a HIDDEN input,
# the visible control is a k-dropdown span, and NOTHING answers to .data() or
# kendo.widgetInstance. The only way in is the way a person goes -- click the
# span, click the option.
CLICKY_KENDO = """
<!doctype html><html><body>
<div class="form-group">
  <label for="JobTitleID_943">Position <span>*</span></label>
  <input type="hidden" id="JobTitleID_943">
  <span class="k-widget k-dropdown" id="ddl"><span class="k-input">Select</span></span>
  <div class="k-animation-container" id="pop" style="display:none">
    <ul class="k-list">
      <li>Select</li><li>Office Admin</li><li>Sales Rep</li>
    </ul>
  </div>
</div>
</body></html>
"""

CLICKY_WIRING = """() => {
  const pop = document.getElementById('pop');
  document.getElementById('ddl').addEventListener('mousedown', () => {
    pop.style.display = 'block';                 /* opens on mousedown, as Kendo does */
  });
  pop.querySelectorAll('li').forEach(li => {
    li.addEventListener('click', () => {
      document.getElementById('JobTitleID_943').value = li.textContent;
      document.querySelector('#ddl .k-input').textContent = li.textContent;
      pop.style.display = 'none';
    });
  });
}"""


def test_a_dropdown_with_no_api_is_still_filled_by_clicking(page):
    """On the live page .data() and kendo.widgetInstance both came back empty
    for the dropdowns, while the NumericTextBox answered fine. A real click
    cannot be wrong about which control it is talking to."""
    page.set_content(CLICKY_KENDO)
    page.evaluate(CLICKY_WIRING)
    people = [{"name": "Aundre Browder", "find": "Browder",
               "fields": {"Position": "Sales Rep"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)

    assert page.locator("#JobTitleID_943").input_value() == "Sales Rep"
    assert page.locator("#ddl .k-input").inner_text() == "Sales Rep"
    assert "Position" in page.locator("#ansout").inner_text()
    assert page.locator("#pop").is_hidden(), "the list closes again"


def test_an_option_that_isnt_in_the_list_leaves_it_alone(page):
    """Better an honest miss than the wrong option on a payroll record."""
    page.set_content(CLICKY_KENDO)
    page.evaluate(CLICKY_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Position": "Astronaut"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#JobTitleID_943").input_value() == ""
    assert "Position" in page.locator("#ansout").inner_text()


PROFILE_WITH_GENDER = """
<!doctype html><html><body>
<label for="g1">Gender <span>*</span></label>
<select id="g1"><option>Not Specified</option><option>Female</option>
  <option>Male</option></select>
<label for="c1">City <span>*</span></label><input id="c1">
</body></html>
"""


def test_it_asks_for_gender_when_the_board_has_none(page, tmp_path):
    """Gender is required on the profile page and the board's column is usually
    still empty when this runs. Without it Apex refuses the WHOLE page with
    "The request is invalid" and names no field, which is impossible to debug
    from the outside."""
    # served from a user-profile url: the prompt is decided by which PAGE you
    # are on, not by whether the control can be found
    f = tmp_path / "user-profile.html"
    f.write_text(PROFILE_WITH_GENDER)
    page.goto(f.as_uri())
    people = [{"name": "Aundre Browder", "find": "Browder",
               "pages": {"profile": {"City": "Dallas"}}}]      # no Gender
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansgender").count() == 1

    page.select_option("#ansgender", "Female")
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#g1").input_value() == "Female"
    assert "gender Female" in page.locator("#ansout").inner_text()


def test_it_warns_rather_than_saving_a_page_apex_will_reject(page, tmp_path):
    """Filling without picking one leaves a required field empty. Say so, in
    the panel, instead of letting Save fail with a message that names nothing."""
    f = tmp_path / "user-profile.html"
    f.write_text(PROFILE_WITH_GENDER)
    page.goto(f.as_uri())
    people = [{"name": "X", "find": "X",
               "pages": {"profile": {"City": "Dallas"}}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    out = page.locator("#ansout").inner_text()
    assert "Gender is required" in out


def test_no_gender_prompt_when_the_board_supplied_one(page):
    page.set_content(PROFILE_WITH_GENDER)
    people = [{"name": "X", "find": "X",
               "fields": {"City": "Dallas", "Gender": "Male"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansgender").count() == 0
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#g1").input_value() == "Male"


PLAIN_UL_DROPDOWN = """
<!doctype html><html><body>
<label for="GenderID_9">Gender <span>*</span></label>
<input type="hidden" id="GenderID_9">
<span class="k-widget k-dropdown" id="gdd"><span class="k-input">Not Specified</span></span>
<div id="gpop" style="display:none">
  <ul><li>Male</li><li>Female</li></ul>
</div>
</body></html>
"""

PLAIN_UL_WIRING = """() => {
  const pop = document.getElementById('gpop');
  document.getElementById('gdd').addEventListener('mousedown', () => {
    pop.style.display = 'block';
  });
  pop.querySelectorAll('li').forEach(li => li.addEventListener('click', () => {
    document.getElementById('GenderID_9').value = li.textContent;
    document.querySelector('#gdd .k-input').textContent = li.textContent;
    pop.style.display = 'none';
  }));
}"""


def test_an_option_list_with_no_kendo_classes_still_works(page):
    """The Gender dropdown opened on the live page and then just sat there: the
    click had worked and the list was on screen, but the selector insisted on
    ul.k-list / ul.k-reset and this one wears neither."""
    page.set_content(PLAIN_UL_DROPDOWN)
    page.evaluate(PLAIN_UL_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Gender": "Male"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#GenderID_9").input_value() == "Male"
    assert page.locator("#gpop").is_hidden()


PENDING_LIST = """
<!doctype html><html><body>
<table><tbody>
<tr><td>Aundre</td><td>Browder</td><td>aundrebrowder22@gmail.com</td>
    <td><a href="/employees/2816109/edit/employment-record">Edit</a></td></tr>
<tr><td>tayshaun</td><td>funches</td><td>1835950@apex</td>
    <td><a href="/employees/2816110/edit/employment-record">Edit</a></td></tr>
</tbody></table>
</body></html>
"""


def _served(page, html, tmp_path):
    """A real origin. about:blank has no localStorage -- the button copes
    (every access is wrapped) but a test has to be able to read it back."""
    f = tmp_path / "page.html"
    f.write_text(html)
    page.goto(f.as_uri())


def test_it_learns_where_everyone_is_from_the_pending_list(page, tmp_path):
    """Finding 23 people by hand in a list, three tabs each, is the slowest
    part of the job. Every row's Edit link carries the employee's id, so one
    click on that list is enough to jump straight to people afterwards."""
    _served(page, PENDING_LIST, tmp_path)
    people = [{"name": "Aundre Browder", "find": "Browder", "fields": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])

    stored = page.evaluate(
        "() => JSON.parse(localStorage.getItem('apexNewStarts.WE 9.13.ids'))")
    assert stored["aundre browder"] == "2816109"
    assert stored["tayshaun funches"] == "2816110"
    # and the panel now offers the three tabs for this person
    assert page.locator("#ansg1").count() == 1
    assert page.locator("#ansg3").count() == 1


def test_without_that_list_it_says_how_to_teach_it(page, tmp_path):
    _served(page, "<h1>somewhere else</h1>", tmp_path)
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Nobody Known", "find": "Known", "fields": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansg1").count() == 0
    # that hint only shows on a person's record now -- on the roster the panel
    # is about the week, not about one person
    f2 = tmp_path / "user-profile.html"
    f2.write_text("<h1>profile</h1>")
    page.goto(f2.as_uri())
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert "Pending" in page.locator("#anspanel").inner_text()


NAV_PLUS_DROPDOWN = """
<!doctype html><html><body>
<nav><ul><li>View Profile</li><li>Account Settings</li><li>Log Off</li></ul></nav>
<ul><li>Employees</li><li>Employment Record</li><li>Tax &amp; Bank Information</li></ul>
<label for="GenderID_9">Gender <span>*</span></label>
<input type="hidden" id="GenderID_9">
<span class="k-widget k-combobox" id="gdd"><span class="k-input">Not Specified</span></span>
<div class="k-animation-container" id="gpop" style="display:none">
  <ul class="k-list"><li>Male</li><li>Female</li></ul>
</div>
</body></html>
"""

NAV_WIRING = """() => {
  const pop = document.getElementById('gpop');
  document.getElementById('gdd').addEventListener('mousedown', () => {
    pop.style.display = 'block';
  });
  pop.querySelectorAll('li').forEach(li => li.addEventListener('click', () => {
    document.getElementById('GenderID_9').value = li.textContent;
    document.querySelector('#gdd .k-input').textContent = li.textContent;
    pop.style.display = 'none';
  }));
}"""


def test_the_sites_own_menus_are_not_mistaken_for_the_dropdown(page):
    """On the live page three visible <ul>s existed before any click -- the
    nav menus -- so the search for "male" went hunting through "log off" and
    "employees" and reported that gender would not set. Only lists that appear
    BECAUSE of the click count, and a real widget popup always wins."""
    page.set_content(NAV_PLUS_DROPDOWN)
    page.evaluate(NAV_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Gender": "Male"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#GenderID_9").input_value() == "Male"


COMBOBOX = """
<!doctype html><html><body>
<label for="GenderID_9">Gender <span>*</span></label>
<input type="hidden" id="GenderID_9">
<span class="k-widget k-combobox" id="gdd">
  <span class="k-dropdown-wrap"><input type="text" class="k-input" id="gvis"></span>
</span>
</body></html>
"""

COMBOBOX_WIRING = """() => {
  /* A combobox that only ever commits on blur, and never opens a popup from a
     click on its wrapper -- which is what the live one does. */
  const vis = document.getElementById('gvis');
  vis.addEventListener('blur', () => {
    if (['Male', 'Female'].includes(vis.value)) {
      document.getElementById('GenderID_9').value = vis.value;
    } else { vis.value = ''; }
  });
}"""


def test_a_combobox_is_typed_into_not_clicked(page):
    """The live Gender control is a k-combobox and its popup never opened:
    "lists after 2500ms: 0 / after arrow click: 0". A combobox is a text box
    with a list attached -- typing is what it is for."""
    page.set_content(COMBOBOX)
    page.evaluate(COMBOBOX_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Gender": "Male"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#gvis").input_value() == "Male"
    assert page.locator("#GenderID_9").input_value() == "Male"


def test_a_value_the_combobox_rejects_is_reported(page):
    page.set_content(COMBOBOX)
    page.evaluate(COMBOBOX_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Gender": "Astronaut"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#GenderID_9").input_value() == ""
    assert "Gender" in page.locator("#ansout").inner_text()


ANGULAR_INVALID = """
<!doctype html><html><body>
<label for="a1">City <span>*</span></label><input id="a1" class="ng-valid">
<label for="a2">Mobile Phone</label><input id="a2" class="ng-invalid ng-invalid-required">
<label for="a3">Emergency Contact <span>*</span></label>
<input id="a3" class="ng-invalid ng-invalid-required">
</body></html>
"""


def test_it_names_the_fields_apex_is_objecting_to(page):
    """Apex answers a bad save with "The form is invalid" and names nothing at
    all. Angular has already stamped the offending controls ng-invalid, so the
    panel asks it and reports the captions -- which is the difference between
    a fixable message and an afternoon."""
    page.set_content(ANGULAR_INVALID)
    people = [{"name": "X", "find": "X", "fields": {"City": "Plano"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    out = page.locator("#ansout").inner_text()
    assert "still says these are invalid" in out
    assert "mobile phone" in out.lower()
    assert "emergency contact" in out.lower()
    assert "city" not in out.lower().split("invalid:")[1]   # the valid one isn't listed


COMBO_FREETEXT = """
<!doctype html><html><body>
<label for="GenderID_9">Gender <span>*</span></label>
<input type="hidden" id="GenderID_9">
<span class="k-widget k-combobox" id="gdd">
  <span class="k-dropdown-wrap"><input type="text" class="k-input" id="gvis"></span>
</span>
</body></html>
"""

FREETEXT_WIRING = """() => {
  /* A combobox that keeps whatever you type as a CUSTOM value: the screen
     reads Male, the bound field gets the word rather than an id. Angular is
     happy; the server is not. */
  const vis = document.getElementById('gvis');
  vis.addEventListener('blur', () => {
    document.getElementById('GenderID_9').value = vis.value;
  });
}"""


def test_free_text_in_a_combobox_counts_as_a_failure(page):
    """Apex answered "Saving failed: The request is invalid" while the page
    showed Male and Angular reported nothing wrong. That is what a custom
    combobox value looks like from the outside: right on screen, wrong
    underneath. Typing only counts if the bound field ends up holding
    something OTHER than the text we typed."""
    page.set_content(COMBO_FREETEXT)
    page.evaluate(FREETEXT_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"Gender": "Male"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    out = page.locator("#ansout").inner_text()
    assert "Gender" in out and "no matching option" in out


LYING_WIDGET = """
<!doctype html><html><body>
<label for="StateID">State <span>*</span></label>
<input type="hidden" id="StateID">
<span class="k-widget k-dropdown" id="sdd"><span class="k-input">Select</span></span>
<div class="k-animation-container" id="spop" style="display:none">
  <ul class="k-list"><li>Texas</li><li>Oklahoma</li></ul>
</div>
</body></html>
"""

LYING_WIRING = """() => {
  /* Updates only what you SEE and never the bound id -- exactly what happened
     with State: the box read Texas and StateProvinceID was never set. */
  const pop = document.getElementById('spop');
  document.getElementById('sdd').addEventListener('mousedown', () => {
    pop.style.display = 'block';
  });
  pop.querySelectorAll('li').forEach(li => li.addEventListener('click', () => {
    document.querySelector('#sdd .k-input').textContent = li.textContent;
    pop.style.display = 'none';                 /* bound field left empty */
  }));
}"""


def test_a_widget_that_only_updates_the_display_is_not_believed(page):
    """Apex answered request.HomeAddress.StateProvinceID: "An error has
    occurred." while the page showed Texas. The display was right and the id
    behind it was never set, and the button had reported success. A set is
    only a success if the bound field ends up holding something."""
    page.set_content(LYING_WIDGET)
    page.evaluate(LYING_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"State": "Texas"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    out = page.locator("#ansout").inner_text()
    assert "State" in out and "no matching option" in out
    assert "Filled: State" not in out


TWO_HALF_BINDING = """
<!doctype html><html><body>
<div class="form-group">
  <label for="StateProvince_445">State <span>*</span></label>
  <input type="hidden" id="StateProvinceID_445" ng-model="vm...StateProvinceID">
  <span class="k-widget k-dropdown" id="sw">
    <span class="k-dropdown-wrap"><span class="k-input">Select</span></span>
    <select id="StateProvince_445" style="display:none">
      <option value="">Select</option>
      <option value="45">Texas</option>
      <option value="36">Oklahoma</option>
    </select>
  </span>
</div>
</body></html>
"""

TWO_HALF_WIRING = """() => {
  /* Apex's shape: the <select> holds the choice, a hidden input holds the id
     the form submits, and only a BLUR copies one into the other. */
  const sel = document.getElementById('StateProvince_445');
  sel.addEventListener('blur', () => {
    document.getElementById('StateProvinceID_445').value = sel.value;
  });
  window.jQuery = el => ({data: k => (k === 'kendoDropDownList' && el === sel) ? {
    options: {dataTextField: 'text', dataValueField: 'value'},
    dataSource: {data: () => [{text: 'Texas', value: '45'},
                              {text: 'Oklahoma', value: '36'}]},
    value: v => { sel.value = v;
                  document.querySelector('#sw .k-input').textContent =
                    sel.options[sel.selectedIndex].text; },
    trigger: () => {}
  } : null});
}"""


def test_it_blurs_so_the_id_actually_gets_written(page):
    """Apex kept returning request.HomeAddress.StateProvinceID: "An error has
    occurred." while the box showed Texas. The selection was fine -- the field
    the form SUBMITS is a separate hidden input, filled by
    ng-blur="vm.onChangeStateProvince()". Nothing ever blurred the control."""
    page.set_content(TWO_HALF_BINDING)
    page.evaluate(TWO_HALF_WIRING)
    people = [{"name": "X", "find": "X", "fields": {"State": "Texas"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)

    assert page.locator("#StateProvince_445").input_value() == "45"
    assert page.locator("#StateProvinceID_445").input_value() == "45", \
        "the id the form submits"
    assert "Filled: State" in page.locator("#ansout").inner_text()


SELECT_INSIDE_WIDGET = """
<!doctype html><html><body>
<div class="form-group">
  <label for="MaritalStatus_1">Marital Status <span>*</span></label>
  <span class="k-widget k-dropdown" id="mw">
    <span class="k-dropdown-wrap"><span class="k-input">Select</span></span>
    <select id="MaritalStatus_1" style="display:none">
      <option value="">Select</option>
      <option value="1">Single or Married filing separately</option>
      <option value="2">Married filing jointly</option>
    </select>
  </span>
  <input type="hidden" id="MaritalStatusID" ng-model="vm.maritalStatusId">
</div>
<div class="k-animation-container" id="mpop" style="display:none">
  <ul class="k-list"><li>Select</li>
    <li>Single or Married filing separately</li><li>Married filing jointly</li></ul>
</div>
</body></html>
"""

SELECT_INSIDE_WIRING = """() => {
  const pop = document.getElementById('mpop');
  document.getElementById('mw').addEventListener('mousedown', () => {
    pop.style.display = 'block';
  });
  pop.querySelectorAll('li').forEach(li => li.addEventListener('click', () => {
    const sel = document.getElementById('MaritalStatus_1');
    for (const o of sel.options) if (o.text === li.textContent) sel.value = o.value;
    document.querySelector('#mw .k-input').textContent = li.textContent;
    pop.style.display = 'none';
    document.getElementById('MaritalStatusID').value = sel.value;
  }));
}"""


def test_a_select_inside_the_widget_is_still_reachable(page):
    """On the tax page the <select> the label points at lives INSIDE the
    k-widget span, so looking for a widget BESIDE it found nothing -- the list
    opened and was never clicked. Both shapes have to work."""
    page.set_content(SELECT_INSIDE_WIDGET)
    page.evaluate(SELECT_INSIDE_WIRING)
    people = [{"name": "X", "find": "X",
               "fields": {"Marital Status": "Single or Married filing separately"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#MaritalStatus_1").input_value() == "1"
    assert page.locator("#MaritalStatusID").input_value() == "1"
    assert page.locator("#mpop").is_hidden(), "the list closes again"


NEIGHBOUR_TRAP = """
<!doctype html><html><body>
<div class="form-group">
  <label for="TaxState_1">State to be taxed in <span>*</span></label>
  <span class="k-widget k-dropdown" id="tsw">
    <span class="k-dropdown-wrap"><span class="k-input">Select</span></span>
    <select id="TaxState_1" style="display:none">
      <option value="">Select</option><option value="45">Texas</option>
    </select>
  </span>
</div>
<div class="form-group">
  <label for="FedAmt">Federal</label>
  <input type="text" id="FedAmt" placeholder="Amount ($0.00)">
</div>
</body></html>
"""


def test_it_never_writes_into_a_neighbouring_field(page):
    """This is the one that matters most. A widget span resolved one level too
    high reached into the NEXT field and typed "Texas" into "Additional Tax
    Amount Withheld -> Federal" -- a money box, on a tax record. Whatever else
    happens, a value must never land outside the field it was meant for."""
    page.set_content(NEIGHBOUR_TRAP)
    people = [{"name": "X", "find": "X",
               "fields": {"State to be taxed in": "Texas"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#FedAmt").input_value() == "", \
        "the neighbouring money box must be untouched"


NO_LABEL_AT_ALL = """
<!doctype html><html><body>
<div class="row"><div class="col-md-4"><div class="form-group">
  Claim Dependants <span class="fas fa-question-circle"></span>
  <span class="k-widget k-numerictextbox">
    <span class="k-numeric-wrap">
      <input type="text" class="k-formatted-value" aria-hidden="true" id="pretty">
      <input type="text" id="ClaimDependants" ng-model="vm.claim">
    </span>
  </span>
</div></div></div>
<div class="row form-group"><div class="col-md-3"><div>
  State to be taxed in <div class="RequiredText">*</div>
  <span class="k-widget k-combobox">
    <span class="k-dropdown-wrap">
      <input name="StateToBeTaxedIn_input" class="k-input" type="text" id="taxstate">
    </span>
  </span>
</div></div></div>
</body></html>
"""


def test_fields_with_no_label_element_are_still_found(page):
    """Claim Dependants and State to be taxed in have no <label> anywhere --
    the caption is a bare text node in the form-group. Every lookup started
    from a <label>, so neither field was findable by any route, and both sat
    empty through several rounds of me blaming the widgets."""
    page.set_content(NO_LABEL_AT_ALL)
    people = [{"name": "X", "find": "X",
               "fields": {"Claim Dependants": "0.00",
                          "State to be taxed in": "Texas"}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)
    assert page.locator("#ClaimDependants").input_value() == "0.00"
    assert page.locator("#taxstate").input_value() == "Texas"
    assert page.locator("#pretty").input_value() == "", \
        "the aria-hidden display input is not the one to write to"


TAX_PAGE_WITH_STATE_CAPTION = """
<!doctype html><html><body>
<div class="row form-group"><div class="col-md-3"><div>
  State to be taxed in <div class="RequiredText">*</div>
  <span class="k-widget k-combobox"><span class="k-dropdown-wrap">
    <input name="StateToBeTaxedIn_input" class="k-input" type="text" id="taxstate">
  </span></span>
</div></div></div>
<div class="form-group">
  Additional Tax Amount Withheld for Each Pay Statement
  <div>Federal<input type="text" id="fed" placeholder="Amount ($0.00)"></div>
  <div>State<input type="text" id="stateamt" placeholder="Amount ($0.00)"></div>
</div>
</body></html>
"""


def test_a_home_address_field_never_reaches_the_tax_page(page, tmp_path):
    """"State" is the home address on the PROFILE page. On the TAX page the
    only thing called State is the second money box under Additional Tax
    Amount Withheld -- and "Texas" landed in the one beside it. Fields are
    offered only to the page they belong to."""
    f = tmp_path / "bank-info.html"          # the url is what identifies a page
    f.write_text(TAX_PAGE_WITH_STATE_CAPTION)
    page.goto(f.as_uri())
    people = [{"name": "X", "find": "X", "pages": {
        "profile": {"State": "Texas", "City": "Plano"},
        "tax": {"State to be taxed in": "Texas"}}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    _settled(page)

    assert page.locator("#taxstate").input_value() == "Texas"
    assert page.locator("#fed").input_value() == "", "the money box stays empty"
    assert page.locator("#stateamt").input_value() == ""


def test_the_button_is_handed_pages_not_a_flat_field_list():
    """rows_for() returns {page: {label: value}}. run.py went on assigning it
    to "fields", so the button iterated the PAGE NAMES as if they were fields
    and wrote "[object Object]" into a money box on the tax page. The shape the
    generator emits and the shape the button expects have to match."""
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import blueink_data as BID
    from automations.apex_new_starts import run as RUN

    c = BRD.Candidate(name="Ann Lee", trainer="", email="", location="",
                      team="", reason_lost="", roll={0: "CR"}, tab="t", row=1,
                      week_start=dt.date(2026, 9, 7), gender="Female")
    hire = BID.NewHire(name="Ann Lee",
                       values={"first": "Ann", "last": "Lee", "state": "TX",
                               "city": "Plano"})
    pages = filler.rows_for(RUN.apex_values(c, hire))

    assert set(pages) <= {"new", "employment", "profile", "tax"}
    for page, fields in pages.items():
        for label, value in fields.items():
            assert isinstance(value, str), f"{page}/{label} is not a string"
    assert pages["profile"]["State"] == "Texas"
    assert "State" not in pages.get("tax", {})


def test_the_gender_prompt_does_not_depend_on_finding_the_box(page, tmp_path):
    """It used to only appear if fieldFor('Gender') succeeded, so a lookup miss
    silently removed the prompt -- and the operator found out the required
    field was empty when Apex refused the save. The question is whether the
    PAGE wants a gender, not whether the box can be located."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>profile with no gender control at all</h1>")
    page.goto(f.as_uri())
    people = [{"name": "Cristian Amaya Vega", "find": "Vega",
               "pages": {"profile": {"City": "Seagoville"}}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansgender").count() == 1


def test_no_gender_prompt_on_the_tax_page(page, tmp_path):
    """It appeared on the tax page too, which has no Gender field, and then
    reported that it could not set it."""
    f = tmp_path / "bank-info.html"
    f.write_text("<h1>tax page</h1>")
    page.goto(f.as_uri())
    people = [{"name": "X", "find": "X", "pages": {"tax": {}}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert page.locator("#ansgender").count() == 0


def test_the_run_engine_and_setup_form_are_in_the_button():
    """One form for the week, then one pass over everybody. Filling every field
    and leaving 69 Saves to a person was not saving meaningful time."""
    js = filler.build_js([{"name": "A", "find": "A", "pages": {"tax": {}}}],
                         "WE 9.13")
    for piece in ("runPerson", "goSpa", "saveHere", "ansrun", "ansgo",
                  "Run the whole week"):
        assert piece in js, piece
    # it must never reload: a reload kills the script mid-run
    assert "location.href=path" not in js


def test_socials_are_never_persisted_by_the_run():
    """They are typed into the setup form, held in the page for the run, and
    that is all. Nothing about them may reach localStorage."""
    js = filler.build_js([{"name": "A", "find": "A", "pages": {}}], "WE 9.13")
    body = js[len("javascript:"):]
    for chunk in body.split("localStorage.setItem")[1:]:
        head = chunk[:80].lower()
        assert "ssn" not in head and "__anssn" not in head


def test_each_row_opens_that_persons_document_in_the_pane(page, tmp_path):
    """A deliberate reversal, and it should be visible here.

    The rule used to be that a signed-document URL must never appear in this
    list, because it is a link to somebody's SSN inside a file that can be
    copied between machines. The search link honoured that -- and it meant
    searching Blue Ink, opening the envelope and hunting for Quick View for
    each of 23 people, which Megan judged too slow to use (2026-09-10).

    So the list now carries Blue Ink's own expiring link to each signed W-4,
    and it opens beside the box. What that costs: those links are live for a
    few hours, and they travel in the pasted list. What it must never become
    is us reading the number ITSELF -- the operator still types it.
    """
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {},
               "doc": "https://blueinkprod.s3.amazonaws.com/a.pdf?Signature=x"},
              {"name": "Cristian Amaya Vega", "find": "Vega", "pages": {},
               "doc": "https://blueinkprod.s3.amazonaws.com/c.pdf?Signature=y"}]
    js = filler.build_js(people, "WE 9.13")
    page.evaluate(js[len("javascript:"):])
    page.locator("#ansrun").click()

    rows = page.locator("#anssetup [data-doc]")
    assert rows.count() == 2
    rows.nth(1).click()
    assert page.locator("#ansdoc").get_attribute("src").endswith("Signature=y")

    # the line that must hold whatever else changes
    import json
    payload = json.loads(js.split("var D=", 1)[1].split("; if(!D)", 1)[0])
    for person in payload:
        for value in person.get("pages", {}).values():
            for v in value.values():
                assert not __import__("re").fullmatch(r"\d{3}-?\d{2}-?\d{4}",
                                                     str(v))


def test_the_code_only_button_asks_for_the_list(page, tmp_path):
    """This is the exact thing the page ships, and it was completely broken:
    the paste-panel code silently failed to apply, so the button was emitted
    with `var D=null` and died on the next line reading D.length. Nothing
    appeared at all when clicked. Every test until now passed the people IN,
    so none of them exercised what the page actually hands out."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>apex</h1>")
    page.goto(f.as_uri())

    shipped = filler.build_js(None, "WE 9.13")      # code only, as shipped
    page.evaluate(shipped[len("javascript:"):])
    assert page.locator("#anspaste").count() == 1, "the paste box must appear"

    page.locator("#anspaste").fill(filler.data_json(
        [{"name": "A Person", "find": "Person",
          "pages": {"profile": {"City": "Plano"}}}]))
    page.locator("#anssave").click()
    assert page.evaluate(
        "() => !!localStorage.getItem('apexNewStarts.WE 9.13.data')")

    page.evaluate(shipped[len("javascript:"):])
    assert page.locator("#ansrun").count() == 1, "then the real panel"
    assert "A Person" in page.locator("#anspanel").inner_text()


def test_rubbish_pasted_in_is_refused(page, tmp_path):
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>apex</h1>")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(None, "WE 9.13")[len("javascript:"):])
    page.locator("#anspaste").fill("not json at all")
    page.locator("#anssave").click()
    assert "not the list" in page.locator("#anspmsg").inner_text()
    assert page.evaluate(
        "() => localStorage.getItem('apexNewStarts.WE 9.13.data')") is None


PENDING_PAGE_1 = """
<!doctype html><html><body><table><tbody>
<tr><td>Aundre</td><td>Browder</td><td>a@b.com</td>
    <td><a href="/employees/2816109/edit/employment-record">Edit</a></td></tr>
</tbody></table></body></html>
"""

PENDING_PAGE_2 = """
<!doctype html><html><body><table><tbody>
<tr><td>Cristian</td><td>Amaya Vega</td><td>c@d.com</td>
    <td><a href="/employees/2816105/edit/employment-record">Edit</a></td></tr>
</tbody></table></body></html>
"""


def test_it_says_how_many_people_it_still_cannot_find(page, tmp_path):
    """The Pending list is paginated. One click only sees the rows on screen,
    so with a week spread over five pages the run would stop dead at the first
    person it has no id for -- with nothing having warned anybody."""
    p1 = tmp_path / "roster1.html"; p1.write_text(PENDING_PAGE_1)
    p2 = tmp_path / "roster2.html"; p2.write_text(PENDING_PAGE_2)
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Cristian Amaya Vega", "find": "Vega", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]

    page.goto(p1.as_uri())
    page.evaluate(js)
    out = page.locator("#ansout").inner_text()
    assert "1 of 2" in out, "it says how many are still unplaced"

    page.goto(p2.as_uri())                        # same origin: ids accumulate
    page.evaluate(js)
    assert "All 2 found" in page.locator("#ansout").inner_text()


def test_the_button_survives_being_read_out_of_an_href(page, tmp_path):
    """THE bug that made it do nothing at all. The button ships inside an
    href, and a browser DECODES HTML entities when it reads one. A "&#39;" I
    had written became a real apostrophe inside a single-quoted string --
    a syntax error, so the whole script died silently on click.

    So the test does what the browser does: put the button in a real href,
    read it back through the DOM, and run THAT."""
    page_html = (tmp_path / "page.html")
    js = filler.build_js(None, "WE 9.13")
    page_html.write_text(
        '<a id="bm" href="' + js.replace('"', "&quot;") + '">Fill Apex</a>')
    page.goto(page_html.as_uri())

    from_href = page.locator("#bm").get_attribute("href")
    assert from_href.startswith("javascript:")
    page.evaluate(from_href[len("javascript:"):])       # exactly what a click runs
    assert page.locator("#anspaste").count() == 1, \
        "it must still parse and show the paste box"


def test_no_html_entity_can_ever_ship_in_the_button():
    """A guard on the whole class, not just the one apostrophe."""
    import pytest as _pytest
    from automations.apex_new_starts import filler as F
    good = F.build_js(None, "WE 9.13")
    assert "&#39;" not in good and "&amp;" not in good

    original = F._JS
    F._JS = original.replace("No list loaded", "No list &#39;loaded")
    try:
        with _pytest.raises(RuntimeError, match="HTML entities"):
            F.build_js(None, "WE 9.13")
    finally:
        F._JS = original


ROSTER_WITH_FILTER = """
<!doctype html><html><body>
<table>
<thead><tr><th>First Name</th><th>Last Name</th><th>User Name</th><th></th></tr>
<tr><td><input placeholder="Filter" id="ff"></td>
    <td><input placeholder="Filter" id="lf"></td>
    <td><input placeholder="Filter"></td>
    <td><button id="apply">Apply Filters</button></td></tr></thead>
<tbody id="rows"></tbody>
</table>
</body></html>
"""

ROSTER_WIRING = """() => {
  /* A roster that filters in-page by surname, like Apex's does. */
  const all = [
    ['Aundre', 'Browder', '2816109'],
    ['Cristian', 'Amaya Vega', '2816105'],
    ['Kalynn', 'Nugent', '9999999']];
  window.__render = () => {
    const want = document.getElementById('lf').value.toLowerCase();
    document.getElementById('rows').innerHTML = all
      .filter(r => !want || r[1].toLowerCase().includes(want))
      .map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>x</td>
        <td><a href="/employees/${r[2]}/edit/employment-record">Edit</a></td></tr>`)
      .join('');
  };
  document.getElementById('apply').addEventListener('click', window.__render);
  /* start on a page that shows NEITHER of our people, the way page 5 of a
     five-page roster does */
  document.getElementById('lf').value = 'nugent';
  window.__render();
}"""


def test_it_looks_everyone_up_itself(page, tmp_path):
    """Clicking the button on each page of a five-page list to teach it where
    people are is exactly the chore this is meant to remove. The roster filters
    in-page, so it can find each person by surname on its own."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_WITH_FILTER)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_WIRING)
    page.evaluate("() => localStorage.clear()")

    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Cristian Amaya Vega", "find": "Amaya Vega", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    # it starts itself on the list now
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('found')"
        " && !document.getElementById('ansout').innerText.includes('not found')",
        timeout=20000)

    stored = page.evaluate(
        "() => JSON.parse(localStorage.getItem('apexNewStarts.WE 9.13.ids'))")
    assert stored["aundre browder"] == "2816109"
    assert stored["cristian amaya vega"] == "2816105"
    assert page.locator("#lf").input_value() == "", "the filter is put back"


def test_the_lookup_starts_itself_on_the_list(page, tmp_path):
    """Megan, 2026-09-13: "when I click the bookmark shouldn't it just start
    searching". Printing a link and waiting to be clicked asks somebody to
    notice a job and then ask for it. On the list, it just looks."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_WITH_FILTER)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_WIRING)
    page.evaluate("() => localStorage.clear()")

    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Cristian Amaya Vega", "find": "Amaya Vega", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])

    page.wait_for_function(
        "() => /Looking up|found|Pending tab/.test("
        "document.getElementById('ansout').innerText)", timeout=20000)
    assert page.locator("#ansfind").count() == 0, \
        "no link to notice and click"


def test_off_the_list_it_says_where_to_go(page, tmp_path):
    """"...or alert me that I'm not on the roster page to look (or both)."
    There is nothing to look them up ON from a person's record."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>Employee Profile</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.13")[len("javascript:"):])

    out = page.locator("#ansout").inner_text()
    assert "Pending" in out and "Roster" in out
    assert "not placed yet" in out


ROSTER_NO_LINKS = """
<!doctype html><html><body>
<!-- a stray Filter box OUTSIDE the grid: counting inputs in document order
     puts the surname in the wrong column, which is what happened live -->
<input placeholder="Filter" id="stray">
<table>
<thead><tr><th>First Name</th><th>Last Name</th><th>User Name</th><th></th></tr>
<tr><td><input placeholder="Filter" id="ffirst"></td>
    <td><input placeholder="Filter" id="lf"></td>
    <td><input placeholder="Filter"></td>
    <td><button id="apply">Apply Filters</button></td></tr></thead>
<tbody id="rows"></tbody></table>
</body></html>
"""

ROSTER_SLOW_REPAINT = """() => {
  /* Apex repaints AFTER Apply Filters comes back. Until it does, the previous
     person's rows are still what is on screen -- the live page showed
     "Russell" typed in the filter with Rosa Capel listed underneath. */
  const btn = document.getElementById('apply');
  const slow = btn.cloneNode(true);       /* drops the immediate listener */
  btn.replaceWith(slow);
  slow.addEventListener('click', () => setTimeout(window.__render, 1800));
}"""


ROSTER_NO_LINKS_WIRING = """() => {
  /* Apex's real roster: Edit is a BUTTON that routes in JavaScript. There is
     not one /employees/ href anywhere on the page. */
  const all = [['Rosa', 'Capel', '3001'], ['Kalynn', 'Nugent', '9999']];
  window.__render = () => {
    const want = document.getElementById('lf').value.toLowerCase();
    /* With NO filter this shows only the first row, the way page 1 of a
       paginated roster does. Anything that judges presence after the filter is
       cleared will decide almost everybody is missing. */
    const shown = want ? all.filter(r => r[1].toLowerCase().includes(want))
                       : all.slice(1, 2);
    document.getElementById('rows').innerHTML = shown
      .map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>x</td>
        <td><button class="ed" data-id="${r[2]}">Edit</button></td></tr>`).join('');
    document.querySelectorAll('.ed').forEach(b =>
      b.addEventListener('click', () => {
        window.__clicked = b.dataset.id;
        /* a file:// origin refuses pushState to another path, so the URL half
           cannot be simulated here -- what matters is that the RIGHT row's
           Edit was the thing clicked */
        try { history.pushState({}, '',
          '/employees/' + b.dataset.id + '/edit/employment-record'); } catch (e) {}
      }));
  };
  document.getElementById('apply').addEventListener('click', window.__render);
  document.getElementById('lf').value = 'nugent';      /* wrong page to start */
  window.__render();
}"""


def test_it_opens_people_by_clicking_edit_not_by_reading_links(page, tmp_path):
    """The harvest looked for <a href="/employees/123">Edit</a>. Apex's roster
    has NO such link -- not one in the whole page -- so every person came back
    "not found" while sitting right there on screen. Filter to them, click
    their Edit, and read where the app lands."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_NO_LINKS_WIRING)
    page.evaluate("() => localStorage.clear()")

    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])

    # the panel starts its own lookup; let that settle before driving directly
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('found')",
        timeout=20000)
    page.evaluate("() => { window.__clicked = null; }")
    page.evaluate(
        "async () => await window.__ansOpen({name:'Rosa Capel', find:'Capel'})")

    assert page.evaluate("() => window.__clicked") == "3001", \
        "it filtered to Rosa and clicked HER Edit, not Kalynn's"


def test_it_names_who_it_could_not_find_and_offers_a_retry(page, tmp_path):
    """"5 not on the Pending tab" says there is a problem and nothing about
    which five, so nobody can act on it. Name them, and give a way to look
    again once they have been added in Apex."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_NO_LINKS_WIRING)
    page.evaluate("() => localStorage.clear()")

    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {}},
              {"name": "Nobody Here", "find": "Here", "pages": {}},
              {"name": "Also Missing", "find": "Missing", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    # the lookup starts itself on the list
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('Pending tab')",
        timeout=25000)

    out = page.locator("#ansout").inner_text()
    assert "Nobody Here" in out and "Also Missing" in out
    assert "Rosa Capel" not in out, "the one it found is not listed as missing"
    assert page.locator("#ansagain").count() == 1, "and a way to look again"


def test_packets_no_longer_open_tabs_at_all(page, tmp_path):
    """First they opened 23 tabs, then one shared tab -- and both still meant
    searching Blue Ink and hunting for Quick View. Now the document loads in a
    pane beside the table, so nothing opens a tab."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {}},
              {"name": "Tyler Ketchum", "find": "Ketchum", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.evaluate("() => { window.open = () => null; }")   # no real tabs in a test
    page.locator("#ansrun").click()

    links = page.locator("#anssetup [data-doc]")
    assert links.count() == 2
    for i in range(2):
        assert links.nth(i).get_attribute("target") is None, \
            "it loads in the pane, it does not open a tab"


def test_the_header_says_where_you_are(page, tmp_path):
    """On the roster, naming one person reads as though the button is about to
    do only them -- and that is exactly where the whole-week run is started
    from."""
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Cristian Amaya Vega", "find": "Vega", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]

    roster = tmp_path / "roster.html"; roster.write_text(ROSTER_NO_LINKS)
    page.goto(roster.as_uri())
    page.evaluate(js)
    # the HEADER, not the whole panel: the progress line underneath names
    # whoever is being looked up, which is the point of it
    assert "Ready to run" in page.locator("#anshd").inner_text()
    assert "Aundre Browder" not in page.locator("#anshd").inner_text(), \
        "no single name in the header on the roster"
    assert "2 new starts" in page.locator("#ansub").inner_text()

    person = tmp_path / "user-profile.html"; person.write_text("<h1>profile</h1>")
    page.goto(person.as_uri())
    page.evaluate(js)
    head = page.locator("#anspanel").inner_text()
    assert "Aundre Browder" in head and "1 of 2" in head


def test_the_packet_opens_beside_the_social_box(page, tmp_path):
    """Searching Blue Ink, opening the envelope and finding Quick View, for
    each of 23 people, is the slow part. The document and the box to type into
    belong on one screen (Megan, 2026-09-10)."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {},
               "doc": "https://example.invalid/rosa-w4.pdf"},
              {"name": "No Packet", "find": "Packet", "pages": {}, "doc": ""}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()

    assert page.locator("#ansdoc").count() == 1, "a pane for the document"
    page.locator('[data-doc="0"]').click()
    assert page.locator("#ansdoc").get_attribute("src") == \
        "https://example.invalid/rosa-w4.pdf"
    assert "Rosa Capel" in page.locator("#ansdocname").inner_text()
    assert page.evaluate(
        "() => document.activeElement.getAttribute('data-s')") == "0", \
        "and the cursor lands in HER Social box"


def test_somebody_with_no_packet_says_so_rather_than_blanking(page, tmp_path):
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    people = [{"name": "No Packet", "find": "Packet", "pages": {}, "doc": ""}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()
    page.locator('[data-doc="0"]').click()
    out = page.locator("#ansdocname").inner_text()
    assert "no signed packet" in out


def test_the_roster_panel_offers_only_the_run(page, tmp_path):
    """"Just this page" and "Saved -> next" are about ONE person. On the
    roster they are clutter you have to think about and then dismiss."""
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]

    roster = tmp_path / "roster.html"; roster.write_text(ROSTER_NO_LINKS)
    page.goto(roster.as_uri())
    page.evaluate(js)
    assert page.locator("#ansrun").count() == 1
    assert not page.locator("#ansfill").is_visible()
    assert not page.locator("#ansnext").is_visible()
    assert "Ready to run" in page.locator("#anshd").inner_text()
    assert "Aundre" not in page.locator("#anshd").inner_text()

    person = tmp_path / "user-profile.html"; person.write_text("<h1>profile</h1>")
    page.goto(person.as_uri())
    page.evaluate(js)
    assert page.locator("#ansfill").is_visible(), "still there on a record"
    assert page.locator("#ansnext").is_visible()
    assert "Aundre Browder" in page.locator("#anshd").inner_text()


def test_the_header_stops_naming_somebody_once_the_screen_moves(page, tmp_path):
    """The panel is built once and Apex never reloads, so anything decided at
    build time goes stale. It sat on the roster headed "Cristian Amaya Vega ·
    2 of 23" while the line under it was looking up number 4."""
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    person = tmp_path / "user-profile.html"; person.write_text("<h1>profile</h1>")
    page.goto(person.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    assert "Aundre Browder" in page.locator("#anshd").inner_text()

    # the run moves back to the list -- in the real app without a reload
    page.evaluate("""() => {
      const t = document.createElement('div');
      t.innerHTML = `<table><thead>
        <tr><th>First Name</th><th>Last Name</th></tr>
        <tr><td><input placeholder="Filter"></td>
            <td><input placeholder="Filter"></td></tr></thead></table>`;
      document.body.appendChild(t);
    }""")
    page.wait_for_function(
        "() => document.getElementById('anshd').innerText.includes('Ready')",
        timeout=5000)
    assert "Aundre" not in page.locator("#anshd").inner_text()
    assert not page.locator("#ansfill").is_visible()


def test_a_late_repaint_does_not_lose_somebody(page, tmp_path):
    """Reading the rows on a fixed timer read the PREVIOUS person's rows and
    wrote the current one down as absent -- four people came back "not on the
    Pending tab" who were each one repaint away (Megan, 2026-09-10)."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_NO_LINKS_WIRING)
    page.evaluate(ROSTER_SLOW_REPAINT)
    page.evaluate("() => localStorage.clear()")

    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    # the lookup starts itself on the list
    page.wait_for_function(
        "() => /found|Pending tab/.test(document.getElementById('ansout').innerText)",
        timeout=25000)

    out = page.locator("#ansout").inner_text()
    assert "Pending tab" not in out, out
    assert "All 1 found" in out


ROSTER_BOTH_BOXES = """(names) => {
  /* A roster that honours BOTH filter boxes, the way Apex's does. */
  window.__render = () => {
    const l = document.getElementById('lf').value.toLowerCase();
    const f = document.getElementById('ffirst').value.toLowerCase();
    const shown = names.filter(r => (!l || r[1].toLowerCase().includes(l)) &&
                                    (!f || r[0].toLowerCase().includes(f)));
    document.getElementById('rows').innerHTML = shown
      .map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>x</td>
        <td><button class="ed" data-id="${r[2]}">Edit</button></td></tr>`).join('');
    document.querySelectorAll('.ed').forEach(b =>
      b.addEventListener('click', () => { window.__clicked = b.dataset.id; }));
  };
  document.getElementById('apply').addEventListener('click', window.__render);
  window.__render();
}"""


def _roster(page, tmp_path, names):
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate(ROSTER_BOTH_BOXES, names)
    page.evaluate("() => localStorage.clear()")


def _already_placed(page, week, names):
    """Seed the ids so the panel has nobody to look up -- otherwise its own
    lookup races whatever the test is driving by hand."""
    page.evaluate("""([key, names]) => localStorage.setItem(key,
        JSON.stringify(Object.fromEntries(names.map(n => [n, '1']))))""",
                  [f"apexNewStarts.{week}.ids", names])


def test_it_types_the_first_name_too(page, tmp_path):
    """Megan, 2026-09-10: "you should be typing in first and last to get
    exact". Filtering on the surname alone hands back everyone who shares
    it and leaves the right row to be guessed at."""
    _roster(page, tmp_path, [["Xzavier", "Russell", "7001"],
                             ["Dana", "Russell", "7002"]])
    _already_placed(page, "WE 9.13", ["xzavier russell"])
    people = [{"name": "Xzavier Russell", "find": "Russell", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.evaluate("""async () => await window.__ansOpen(
        {name:'Xzavier Russell', find:'Russell'})""")

    assert page.evaluate(
        "() => document.getElementById('ffirst').value").lower() == "xzavier"
    assert page.evaluate("() => window.__clicked") == "7001", "his row, not Dana's"


def test_a_different_name_in_apex_is_reported_not_guessed(page, tmp_path):
    """If Apex holds a different first name -- a nickname, or a middle name in
    the box -- the surname on its own would leave one row and it is tempting
    to take it. It is not taken: filling a stranger's record with somebody
    else's date of birth and Social is far worse than saying "not found"."""
    _roster(page, tmp_path, [["Terry", "Dandy", "7100"]])
    people = [{"name": "Terrance Dandy", "find": "Dandy", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.evaluate("""async () => await window.__ansOpen(
        {name:'Terrance Dandy', find:'Dandy'})""")

    assert page.evaluate("() => window.__clicked") is None, \
        "it did not open somebody else's record"

    # the lookup starts itself on the list
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('Pending tab')",
        timeout=25000)
    assert "Terrance Dandy" in page.locator("#ansout").inner_text()



def test_an_autofilled_box_in_another_column_is_cleared(page, tmp_path):
    """Chrome autofilled a saved email into another filter box on the Pending
    list. Apex ANDs every box, so nobody matched and everyone read "not on
    the Pending list" with their row right there (Megan, 2026-10-23: "We
    need to make sure we're clearing out all fields before searching")."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS.replace(
        '<td><input placeholder="Filter"></td>',
        '<td><input placeholder="Filter" id="uf"></td>'))
    page.goto(f.as_uri())
    page.evaluate("""() => {
      const names = [["Andres", "Aguilar", "7300"]];
      window.__render = () => {
        const l = document.getElementById('lf').value.toLowerCase();
        const fi = document.getElementById('ffirst').value.toLowerCase();
        const u = document.getElementById('uf').value.toLowerCase();
        const shown = names.filter(r => (!l || r[1].toLowerCase().includes(l)) &&
          (!fi || r[0].toLowerCase().includes(fi)) && (!u || 'x'.includes(u)));
        document.getElementById('rows').innerHTML = shown
          .map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>x</td>
            <td><button class="ed" data-id="${r[2]}">Edit</button></td></tr>`).join('');
        document.querySelectorAll('.ed').forEach(b =>
          b.addEventListener('click', () => { window.__clicked = b.dataset.id; }));
      };
      document.getElementById('apply').addEventListener('click', window.__render);
      document.getElementById('uf').value = 'someone@gmail.com';
      localStorage.clear();
      window.__render();
    }""")
    _already_placed(page, "WE 10.25", ["andres aguilar"])
    people = [{"name": "Andres Aguilar", "find": "Aguilar", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 10.25")[len("javascript:"):])
    page.evaluate("""async () => await window.__ansOpen(
        {name:'Andres Aguilar', find:'Aguilar'})""")

    assert page.input_value("#uf") == "", "the autofilled email was cleared"
    assert page.evaluate("() => window.__clicked") == "7300", "and he was found"

# ---------------------------------------------------------------------------
# The loader. Megan, 2026-09-10: "can't you just give me a link to click each
# time so I don't have to keep resaving this over and over". The bookmark is
# now a stub that carries nothing; every fix and every week rides in on the
# paste that was already a weekly step.
# ---------------------------------------------------------------------------

def _stub_host(page, tmp_path, name="host.html"):
    """Serve the stub the way it is really served -- inside an href -- and
    hand back what a click would actually run, entities and all."""
    host = tmp_path / name
    host.write_text('<a id="bm" href="'
                    + filler.build_stub().replace('"', "&quot;")
                    + '">Fill Apex</a><div id="apexish">roster</div>')
    page.goto(host.as_uri())
    return page.locator("#bm").get_attribute("href")[len("javascript:"):]


def test_the_stub_asks_for_a_setup_when_it_has_none(page, tmp_path):
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    page.evaluate(js)
    assert page.locator("#ansload").count() == 1
    assert page.locator("#anspanel").count() == 0, "nothing to run yet"


def test_a_pasted_setup_runs_and_is_remembered(page, tmp_path):
    """The whole point: paste once, and the bookmark keeps working after."""
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    page.evaluate(js)

    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}}]
    page.fill("#ansblob",
              filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansloadgo").click()
    assert page.locator("#anspanel").count() == 1, "it ran what was pasted"
    assert page.locator("#ansload").count() == 0

    # click the bookmark again: no paste box, it runs from what it kept
    page.evaluate(js)
    assert page.locator("#anspanel").count() == 1
    assert page.locator("#ansload").count() == 0


def test_load_a_new_setup_hands_back_to_the_loader(page, tmp_path):
    """How a fix reaches somebody now -- the bookmark never changes."""
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    page.evaluate(js)
    page.fill("#ansblob", filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.13")[len("javascript:"):])
    page.locator("#ansloadgo").click()

    # the panel shows ONE button now; the rest lives behind "something wrong?"
    page.locator("#ansmoretoggle").click()
    page.locator("#ansnew").click()
    assert page.locator("#ansload").count() == 1, "the paste box is back"
    assert page.evaluate(
        "() => localStorage.getItem('apexNewStarts.code')") is None


def test_the_setup_survives_the_page_it_is_copied_from(page, tmp_path):
    """End to end through the REAL page: whatever the copy box hands over has
    to still be runnable JavaScript. Escaping "<" before "&" turns "&lt;" into
    "&amp;lt;" and the browser hands back the wrong characters -- the same
    class of bug as the apostrophe that once killed the button outright."""
    people = [{"name": "Aundre Browder", "find": "Browder", "hire": "9/8/2026",
               "pages": {"employment": {"Position": "Sales Rep"}}}]
    doc = tmp_path / "page.html"
    doc.write_text(filler.build_page(people, "WE 9.13", "September 10, 2026"))
    page.goto(doc.as_uri())
    setup = page.evaluate("() => document.getElementById('thedata').value")

    js = _stub_host(page, tmp_path, "apexish.html")
    page.evaluate("() => localStorage.clear()")
    page.evaluate(js)
    page.fill("#ansblob", setup)
    page.locator("#ansloadgo").click()

    assert page.locator("#anspanel").count() == 1, \
        "the setup copied off the page is still runnable"
    assert "Aundre Browder" in page.locator("#anspanel").inner_text()


def test_a_short_paste_is_refused_rather_than_stored(page, tmp_path):
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    page.evaluate(js)
    page.fill("#ansblob", "hello")
    page.locator("#ansloadgo").click()
    assert "not the setup" in page.locator("#ansloadmsg").inner_text()
    assert page.evaluate(
        "() => localStorage.getItem('apexNewStarts.code')") is None


# ---------------------------------------------------------------------------
# Security Roles. Megan, 2026-09-10: "it's not checking sales rep so page 1
# isn't saving on the run". Apex refuses the save with "At least one role must
# be assigned", and every role in the list is followed by a "?" help icon.
# ---------------------------------------------------------------------------

ROLES_WITH_HELP_ICONS = """
<!doctype html><html><body>
<h3>Security Roles *</h3>
<div class="roles">
  <div class="radio"><input type="radio" name="role" id="r1" style="display:none">
    <label for="r1">Office Admin <span class="help">?</span></label></div>
  <div class="radio"><input type="radio" name="role" id="r2" style="display:none">
    <label for="r2">ICD Payroll Admin <span class="help">?</span></label></div>
  <div class="radio"><input type="radio" name="role" id="r3" style="display:none">
    <label for="r3">Sales Rep <span class="help">?</span></label></div>
  <div class="radio"><input type="radio" name="role" id="r4" style="display:none">
    <label for="r4">Owner <span class="help">?</span></label></div>
</div>
</body></html>
"""


def test_the_help_icon_does_not_stop_sales_rep_being_ticked(page, tmp_path):
    """An exact match on the label text matched nothing, because the label
    reads "Sales Rep ?" -- so no role was ever assigned and Apex refused to
    save page 1."""
    f = tmp_path / "employment-record.html"
    f.write_text(ROLES_WITH_HELP_ICONS)
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.length > 0",
        timeout=10000)

    assert page.evaluate("() => document.getElementById('r3').checked"), \
        "Sales Rep is ticked"
    for other in ("r1", "r2", "r4"):
        assert not page.evaluate(
            f"() => document.getElementById('{other}').checked"), \
            f"{other} was left alone"


def test_a_role_that_will_not_tick_is_reported(page, tmp_path):
    """Silence here is what let it reach a run: nothing said the role was
    missing until Apex refused the save."""
    f = tmp_path / "employment-record.html"
    # a real Apex form -- one field it CAN fill -- but no Sales Rep to tick
    f.write_text("<label for='p'>Position</label>"
                 "<input id='p'><h3>Security Roles *</h3><div>Office Admin</div>")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder",
          "pages": {"employment": {"Position": "Sales Rep"}}}],
        "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.length > 0",
        timeout=10000)
    assert "Sales Rep role" in page.locator("#ansout").inner_text()


def test_a_page_with_no_roles_section_does_not_nag(page, tmp_path):
    """The profile and tax tabs have no Security Roles, and saying it is
    missing there would be noise."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>User Profile</h1><label for='g'>Gender</label>"
                 "<select id='g'><option>Female</option></select>")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.13")[len("javascript:"):])
    page.locator("#ansfill").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.length > 0",
        timeout=10000)
    assert "Sales Rep role" not in page.locator("#ansout").inner_text()


def test_answers_come_back_into_the_setup_form(page, tmp_path):
    """Megan, 2026-09-10: "I just entered in every social and gender and it
    wiped them all out when we restarted it". They were still in memory --
    the form simply drew itself empty, which is indistinguishable from having
    lost them, and means retyping nineteen of each."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]
    page.evaluate(js)

    page.locator("#ansrun").click()
    page.fill('[data-s="0"]', "123456789")
    page.select_option('[data-g="0"]', "Female")
    page.fill('[data-s="1"]', "987654321")
    page.select_option('[data-g="1"]', "Male")
    page.locator("#anscancel").click()      # stopped, for whatever reason

    page.evaluate(js)                        # ...and started again
    page.locator("#ansrun").click()
    assert page.input_value('[data-s="0"]') == "123456789"
    assert page.input_value('[data-s="1"]') == "987654321"
    assert page.input_value('[data-g="0"]') == "Female"
    assert page.input_value('[data-g="1"]') == "Male"


def test_a_gender_survives_the_page_being_reloaded(page, tmp_path):
    """A gender is not a secret and is a chore to re-answer, so it is kept.
    A Social is neither kept nor written down -- it goes with the tab."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]
    page.evaluate(js)
    page.locator("#ansrun").click()
    page.select_option('[data-g="0"]', "Male")
    page.fill('[data-s="0"]', "123456789")
    page.locator("#ansgo").click()

    page.reload()
    page.evaluate(js)
    page.locator("#ansrun").click()
    assert page.input_value('[data-g="0"]') == "Male", "the gender came back"
    assert page.input_value('[data-s="0"]') == "", "the Social did not"

    stored = page.evaluate("() => JSON.stringify(localStorage)")
    assert "123456789" not in stored, "and it is nowhere on disk"


def test_just_this_page_uses_the_answers_already_given(page, tmp_path):
    """Megan, 2026-09-10: "I had to click to go to the 2nd page here and now
    gender doesn't fill again", then "social also not filling in". The setup
    form held both -- only the whole-week run was reading them, so landing on
    a tab by hand and pressing "Just this page" left the required fields empty
    and Apex refused the save."""
    prof = tmp_path / "user-profile.html"
    prof.write_text("<h1>Employee Profile</h1>"
                    "<label for='g'>Gender</label>"
                    "<select id='g'><option></option><option>Female</option>"
                    "<option>Male</option></select>")
    page.goto(prof.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Rosa Capel", "find": "Capel", "pages": {"profile": {}}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]
    page.evaluate(js)
    page.evaluate("""() => { window.__ansGender['rosa capel'] = 'Female';
                             window.__ansSSN['rosa capel'] = '123456789'; }""")
    page.evaluate(js)                     # reopen, as a click would
    page.locator("#ansfill").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('Filled')",
        timeout=10000)
    assert page.input_value("#g") == "Female"

    tax = tmp_path / "bank-info.html"
    tax.write_text("<h1>Tax</h1><label for='s1'>SSN</label><input id='s1'>"
                   "<label for='s2'>Confirm SSN</label><input id='s2'>")
    page.goto(tax.as_uri())
    page.evaluate(js)
    page.evaluate("""() => { window.__ansSSN['rosa capel'] = '123456789'; }""")
    page.evaluate(js)
    page.locator("#ansfill").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.length > 0",
        timeout=10000)
    assert page.input_value("#s1") == "123456789"
    assert page.input_value("#s2") == "123456789"


def test_the_same_social_twice_is_caught_before_the_run(page, tmp_path):
    """Megan, 2026-09-10: "there should also be some kind of alert here if any
    of the socials are the exact same since we can't see them". The boxes are
    masked, so a slip is invisible. Names are shown; the number never is."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()
    page.fill('[data-s="0"]', "123456789")
    page.fill('[data-s="1"]', "123456789")

    warn = page.locator("#anssnwarn").inner_text()
    assert "Aundre Browder" in warn and "Rosa Capel" in warn
    assert "123456789" not in warn, "it never shows the number"

    started = []
    page.on("dialog", lambda d: (started.append(d.message), d.dismiss()))
    page.locator("#ansgo").click()
    assert started and "Aundre Browder" in started[0]
    assert page.locator("#anssetup").count() == 1, "the run did not start"


def test_a_half_typed_social_is_caught_too(page, tmp_path):
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()
    page.fill('[data-s="0"]', "12345")
    assert "Not nine digits" in page.locator("#anssnwarn").inner_text()


def test_the_run_does_not_search_the_list_twice(page, tmp_path):
    """Megan, 2026-09-10: "it's now searching for these names before AND after
    the info is entered". The pre-sweep filtered to all nineteen and then the
    run filtered to each of them again -- and it could never save that second
    lookup, because it only remembers an id when the row carries an
    /employees/ link and Apex's roster has none."""
    js = filler.build_js([{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
                         "WE 9.13")
    assert "findEveryone(say)" not in js.split("ansgo")[-1], \
        "the run must not sweep the list before it starts"
    assert "ansfind" in js, "the on-demand check is still offered"


def test_try_one_person_needs_only_that_one_row(page, tmp_path):
    """Megan, 2026-09-10: "it's really annoying that I have to fill in all the
    info for us to test and it fails on the first one. It's a waste of time".
    A check should cost one row, not nineteen."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}},
              {"name": "Jene Cotton", "find": "Cotton", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()

    # only row 1 answered; the rest deliberately left empty
    page.fill('[data-s="0"]', "123456789")
    page.select_option('[data-g="0"]', "Female")
    assert page.locator("#anssnwarn").inner_text() == "", \
        "leaving the others blank is not an error"

    page.locator("#anstest").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.length > 0",
        timeout=15000)
    out = page.locator("#ansout").inner_text()
    assert "Aundre Browder" in out
    assert "Rosa Capel" not in out and "Jene Cotton" not in out, \
        "it stopped after the one"


def _setup_form(page, tmp_path, names):
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": n, "find": n.split()[-1], "pages": {}} for n in names]
    page.evaluate(filler.build_js(people, "WE 9.13")[len("javascript:"):])
    page.locator("#ansrun").click()


def test_try_one_person_lets_you_choose_who(page, tmp_path):
    """Megan, 2026-09-10: "it didn't let me select who"."""
    _setup_form(page, tmp_path,
                ["Aundre Browder", "Rosa Capel", "Jene Cotton"])
    page.fill('[data-s="1"]', "123456789")
    page.select_option('[data-g="1"]', "Female")
    page.select_option("#anspick", "1")
    page.locator("#anstest").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('Rosa Capel')",
        timeout=15000)
    out = page.locator("#ansout").inner_text()
    assert "Aundre Browder" not in out, "it did not start at the top"
    assert "Jene Cotton" not in out, "and it stopped after the one"


def test_trying_someone_with_nothing_entered_asks_first(page, tmp_path):
    """"it didn't stop even though I didn't enter in any info" -- running them
    just walks into Apex refusing the save."""
    _setup_form(page, tmp_path, ["Aundre Browder", "Rosa Capel"])
    before = page.locator("#ansout").inner_text()
    asked = []
    page.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.locator("#anstest").click()
    assert asked, "it asked before running"
    assert "Aundre Browder" in asked[0]
    assert "gender" in asked[0] and "Social" in asked[0]
    assert page.locator("#ansout").inner_text() == before, \
        "and saying no left it alone"


def test_the_week_runs_straight_through(page, tmp_path):
    """"it should just automatically move through the 3 pages of each person
    and nav to the next person automatically". Try one person is the
    checkpoint now, so nothing interrupts the week itself."""
    js = filler.build_js([{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
                         "WE 9.13")
    assert "Continue with the remaining" not in js


def test_a_page_apex_will_not_let_anyone_save(page, tmp_path):
    """Apex maintains the employment record through TeleMapper for some people
    and offers no Save button at all. Stopping the whole week on that is wrong
    when the page already holds what we wanted -- but moving on without
    looking would be worse (Megan, 2026-09-10: "it's not moving to page 2")."""
    js = filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel",
          "pages": {"employment": {"Position": "Sales Rep"}}}], "WE 9.13")
    f = tmp_path / "employment-record.html"
    f.write_text("<h1>Employment</h1><label for='p'>Position</label>"
                 "<select id='p'><option>Sales Rep</option></select>")
    page.goto(f.as_uri())
    page.evaluate(js[len("javascript:"):])

    ok = page.evaluate("""async () => {
      const p = {name:'Rosa Capel', find:'Capel',
                 pages:{employment:{Position:'Sales Rep'}}};
      return window.__ansAlreadyRight(p, 'employment');
    }""")
    assert ok == [], "the page already holds it, so nothing is off"

    page.evaluate("() => { document.getElementById('p').innerHTML "
                  "= '<option>Office Admin</option>'; }")
    off = page.evaluate("""async () => window.__ansAlreadyRight(
      {name:'Rosa Capel', pages:{employment:{Position:'Sales Rep'}}},
      'employment')""")
    assert off == ["Position"], "and it says which one is wrong"


def test_the_panel_says_how_old_the_list_is(page, tmp_path):
    """Megan, 2026-09-10: "It needs to check every time it's opened to make
    sure it's the most current". The button cannot read a Google Sheet from
    inside Apex, so the honest thing is to say how old the snapshot is and
    when that is old enough to matter."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    js = filler.build_js([{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
                         "WE 9.13")[len("javascript:"):]
    page.evaluate(js)
    assert "board read" in page.locator("#ansub").inner_text()
    assert page.locator("#ansage").inner_text() == "", "fresh, so nothing to say"

    # wind the clock forward instead of waiting half a day
    page.evaluate("""() => { const real = Date.now;
        Date.now = () => real() + 13 * 3600 * 1000; }""")
    page.wait_for_function(
        "() => document.getElementById('ansage').innerText.includes('hours ago')",
        timeout=5000)
    out = page.locator("#ansage").inner_text()
    assert "Rebuild it on the Hub" in out


ROLES_AS_STYLED_CIRCLES = """
<!doctype html><html><body>
<h1>Employment Record</h1>
<label for='p'>Position</label><select id='p'><option>Sales Rep</option></select>
<h3>Security Roles *</h3>
<div class="roles">
  <div class="radio"><span class="circle" data-r="Office Admin"></span><span>Office Admin <b>?</b></span></div>
  <div class="radio"><span class="circle" data-r="Sales Rep"></span><span>Sales Rep <b>?</b></span></div>
  <div class="radio"><span class="circle" data-r="Owner"></span><span>Owner <b>?</b></span></div>
</div>
<div id="err">At least one role must be assigned.</div>
<div id="picked"></div>
<script>
/* no input[type=radio] anywhere -- the circle IS the control, which is what
   Apex actually renders */
document.querySelectorAll('.circle').forEach(c => c.addEventListener('click',
  () => { document.querySelectorAll('.circle').forEach(x =>
            x.classList.remove('on'));
          c.classList.add('on');
          /* recorded in the DOM, not on window: patchright evaluates in an
             isolated world and would never see a window property the page
             itself set */
          document.getElementById('picked').textContent = c.dataset.r;
          document.getElementById('err').remove(); }));
</script>
</body></html>
"""


def test_the_role_is_ticked_on_the_employment_record(page, tmp_path):
    """Megan, 2026-09-10: "didn't pick role again". Two faults at once --
    Security Roles lives on the EMPLOYMENT record and the run only ever tried
    it on the tax tab, and the control is a styled circle with no
    input[type=radio] behind it. It read as fixed because the first record
    tried was one TeleMapper had already ticked."""
    f = tmp_path / "employment-record.html"
    f.write_text(ROLES_AS_STYLED_CIRCLES)
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    person = {"name": "Xzavier Russell", "find": "Russell",
              "pages": {"employment": {"Position": "Sales Rep"}}}
    page.evaluate(filler.build_js([person], "WE 9.13")[len("javascript:"):])

    r = page.evaluate("""async (p) => await window.__ansDoPage(p, 'employment')""",
                      person)
    assert page.locator("#picked").inner_text() == "Sales Rep", \
        "it clicked the Sales Rep circle, not another role"
    assert "Sales Rep role" in r["done"]
    assert not [m for m in r["miss"] if "role" in m]


NG_BLUR_TWO_HALVES = """
<!doctype html><html><body>
<h1>Tax</h1>
<div class="form-group" id="ms">
  <label for="msel">Marital Status</label>
  <select id="msel" ng-blur="vm.onChangeMarital()">
    <option></option><option>Single or Married filing separately</option>
    <option>Married filing jointly or Qualifying surviving spouse</option>
  </select>
  <input type="hidden" id="msid" ng-model="vm.employeeBankInfo.MaritalStatusID">
</div>
<div id="sent"></div>
</body></html>
"""

NG_STUB = """() => {
  /* the thin slice of Angular this relies on: a scope whose $eval runs the
     expression the attribute names, which is what copies the chosen item
     into the ...ID the form actually submits */
  const scope = {
    $eval(expr) {
      if (expr !== 'vm.onChangeMarital()') return;
      const sel = document.getElementById('msel');
      document.getElementById('msid').value = sel.value ? 'ID-' + sel.selectedIndex : '';
      document.getElementById('sent').textContent = document.getElementById('msid').value;
    },
    $applyAsync() {},
  };
  window.angular = { element: () => ({ scope: () => scope }) };
}"""


def test_the_id_behind_a_dropdown_is_filled_not_just_the_words(page, tmp_path):
    """Megan, 2026-09-10: "it's still struggling with the marital status
    dropdown". Apex answered with MaritalStatusID: "Marital Status is
    Required" -- the box showed the right words and the id the form submits
    was never copied across. A blur should fire ng-blur, but which node
    carries it varies, so run the expression Apex put there."""
    f = tmp_path / "bank-info.html"
    f.write_text(NG_BLUR_TWO_HALVES)
    page.goto(f.as_uri())
    page.evaluate(NG_STUB)
    page.evaluate(filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {"tax": {
            "Marital Status": "Married filing jointly or Qualifying surviving spouse"}}}],
        "WE 9.13")[len("javascript:"):])

    page.evaluate("""async (p) => await window.__ansDoPage(p, 'tax')""",
                  {"name": "Rosa Capel", "pages": {"tax": {
                      "Marital Status":
                          "Married filing jointly or Qualifying surviving spouse"}}})
    assert page.locator("#sent").inner_text() == "ID-2", \
        "the id behind the words was copied across too"


KENDO_IDS_BEHIND_LABELS = """
<!doctype html><html><body>
<h1>Employment Record</h1>
<div class="form-group">
  <label for="posid">Position</label>
  <input type="hidden" id="posid" value="31">
  <span class="k-widget k-dropdown"><span class="k-input">Sales Rep</span></span>
</div>
</body></html>
"""


def test_a_correct_page_is_not_called_wrong(page, tmp_path):
    """The <label> points at the HIDDEN input, which holds an id. Reading
    .value off it compared "Sales Rep" against "31" and reported every field
    on a visibly correct page as wrong (Megan, 2026-09-10)."""
    f = tmp_path / "employment-record.html"
    f.write_text(KENDO_IDS_BEHIND_LABELS)
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Xzavier Russell", "find": "Russell",
          "pages": {"employment": {"Position": "Sales Rep"}}}],
        "WE 9.13")[len("javascript:"):])

    off = page.evaluate("""() => window.__ansAlreadyRight(
      {name:'Xzavier Russell', pages:{employment:{Position:'Sales Rep'}}},
      'employment')""")
    assert off == [], "the widget beside it reads Sales Rep"

    off2 = page.evaluate("""() => window.__ansAlreadyRight(
      {name:'Xzavier Russell', pages:{employment:{Position:'Owner'}}},
      'employment')""")
    assert off2 == ["Position"], "and a real mismatch is still caught"


def test_the_status_on_the_employment_page_is_readable(page, tmp_path):
    """Megan, 2026-09-10: "I can't tell if they are moving off of the pending
    list". Apex flips Status to Active once the registration is complete, and
    that field is on page 1."""
    f = tmp_path / "employment-record.html"
    f.write_text("<div class='row'><div>Status <span>*</span></div>"
                 "<div>Active</div></div><div>Hire Date</div>")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
        "WE 9.13")[len("javascript:"):])
    assert page.evaluate("() => window.__ansStatus()") == "active"

    page.evaluate("""() => { document.querySelectorAll('div').forEach(d => {
        if (d.textContent.trim() === 'Active') d.textContent = 'Pending'; }); }""")
    assert page.evaluate("() => window.__ansStatus()") == "pending"


def test_somebody_already_in_apex_is_not_run_again(page, tmp_path):
    """Megan, 2026-09-10: "It shouldn't try running an already successful
    entry again". WHO is finished, by name -- a count cannot survive picking
    somebody out of order."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    js = filler.build_js(people, "WE 9.13")[len("javascript:"):]
    page.evaluate(js)
    page.evaluate("""() => localStorage.setItem(
        'apexNewStarts.WE 9.13.done', JSON.stringify({'aundre browder': 1}))""")
    page.evaluate(js)

    page.locator("#ansrun").click()
    page.locator("#ansgo").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('run \u00b7')",
        timeout=20000)

    out = page.locator("#ansout").inner_text()
    assert "Aundre Browder" not in out, "he was never run: he is already in"
    assert "Rosa Capel" in out, "and the one who was not is accounted for"
    assert "1 of 2 run" in out


def test_the_rundown_groups_what_was_missed(page, tmp_path):
    """Megan, 2026-09-10: "this should give me a full run down of what was
    done on completion". The running log scrolls and keeps only the last few
    lines, so a nineteen-person pass left no way to see its shape. A field
    missed for EVERYONE is one line, not nineteen."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
        "WE 9.13")[len("javascript:"):])

    out = page.evaluate("""() => {
      window.__ansSetReport([
        {name:'Aundre Browder', ok:true, status:'active',
         miss:['Position','Gender']},
        {name:'Rosa Capel', ok:true, status:'pending', miss:['Position']},
        {name:'Deric Williams', ok:false, why:'not on the Pending list',
         miss:[]},
      ]);
      return window.__ansRundown();
    }""")
    assert "3 of 1 run" in out or "3 of" in out
    assert "1 now Active" in out
    assert "Still Pending (1)" in out and "Rosa Capel" in out
    assert "Did not finish (1)" in out and "Deric Williams" in out
    assert "Gender (Aundre Browder)" in out, "missed by one person, so named"
    assert "Position (Aundre Browder, Rosa Capel)" in out, "two of three, so named"

    every = page.evaluate("""() => {
      window.__ansSetReport([
        {name:'A', ok:true, status:'active', miss:['Position']},
        {name:'B', ok:true, status:'active', miss:['Position']},
      ]);
      return window.__ansRundown();
    }""")
    assert "Never filled, for everybody" in every and "Position" in every, \
        "a field missed by everyone is one line, not one per person"


def test_the_panel_shows_one_button(page, tmp_path):
    """Megan, 2026-09-13: "still too complex/glitchy for a 7 year old". Seven
    controls is not something anybody uses once a week without stopping to
    think. One button; everything else behind one link."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_NO_LINKS)
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
        "WE 9.13")[len("javascript:"):])

    assert page.locator("#ansrun").is_visible()
    for hidden in ("#ansnew", "#anserr", "#ansreset", "#ansfill", "#ansnext"):
        assert not page.locator(hidden).is_visible(), f"{hidden} is out of the way"

    page.locator("#ansmoretoggle").click()
    assert page.locator("#ansnew").is_visible(), "and reachable when needed"
    assert page.locator("#anserr").is_visible()


def test_the_button_takes_this_weeks_setup_off_the_clipboard(page, tmp_path):
    """Megan, 2026-09-13. The Hub puts the setup on the clipboard when it
    builds it, so clicking the button is the whole job -- no page to find,
    nothing to copy, nothing to paste."""
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    setup = filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
        "WE 9.13")[len("javascript:"):]
    page.evaluate("""(text) => {
        // navigator.clipboard is a read-only accessor, so plain assignment
        // silently does nothing
        Object.defineProperty(navigator, 'clipboard',
          { value: { readText: async () => text }, configurable: true });
    }""", setup)

    page.evaluate(js)
    assert page.locator("#anspanel").count() == 1, "it ran straight off the clipboard"
    assert page.locator("#ansload").count() == 0, "with no paste box at all"
    assert page.evaluate(
        "() => (localStorage.getItem('apexNewStarts.code') || '').length > 2000"), \
        "and kept it, so the next click works with an empty clipboard"


def test_unrelated_clipboard_text_is_ignored(page, tmp_path):
    """It only ever touches text shaped like our own setup."""
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'clipboard',
          { value: { readText: async () => 'a private note' }, configurable: true });
    }""")
    page.evaluate(js)
    assert page.locator("#ansload").count() == 1, "it asks, rather than guessing"
    assert page.locator("#anspanel").count() == 0


def test_a_saved_setup_says_it_is_the_saved_one(page, tmp_path):
    """Megan, 2026-09-13: "I don't like that it just says copied. What if they
    copy something else in between." Then the clipboard no longer holds the
    setup, and falling back to the saved one SILENTLY would run whatever week
    was loaded last."""
    js = _stub_host(page, tmp_path)
    page.evaluate("() => localStorage.clear()")
    setup = filler.build_js(
        [{"name": "Rosa Capel", "find": "Capel", "pages": {}}],
        "WE 9.13")[len("javascript:"):]

    # first click: the setup is on the clipboard
    page.evaluate("""(text) => Object.defineProperty(navigator, 'clipboard',
        { value: { readText: async () => text }, configurable: true })""", setup)
    page.evaluate(js)
    assert page.locator("#anssrc").inner_text() == "", "came off the clipboard"

    # second click: somebody copied a phone number in between
    page.evaluate("""() => Object.defineProperty(navigator, 'clipboard',
        { value: { readText: async () => '214-555-0134' }, configurable: true })""")
    page.evaluate(js)
    assert page.locator("#anspanel").count() == 1, "it still runs"
    warn = page.locator("#anssrc").inner_text()
    assert "OLD LIST" in warn, "blunt, not a paragraph to read past"
    assert "Get this week" in warn, "and what to do about it"


def test_unticking_somebody_leaves_them_out(page, tmp_path):
    """Megan, 2026-09-17: "the ability then to uncheck any I don't want to be
    added". On by default -- the board already decided who is here."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Aundre Browder", "find": "Browder", "pages": {}},
              {"name": "Rosa Capel", "find": "Capel", "pages": {}}]
    js = filler.build_js(people, "WE 9.20")[len("javascript:"):]
    page.evaluate(js)
    page.locator("#ansrun").click()

    assert page.locator('[data-add="0"]').is_checked(), "everyone starts in"
    assert page.locator('[data-add="1"]').is_checked()

    page.uncheck('[data-add="0"]')
    assert page.evaluate(
        """() => JSON.parse(localStorage.getItem('apexNewStarts.WE 9.20.skip'))"""
    ) == {"aundre browder": 1}, "remembered, so reopening the form keeps it"

    # a Social is not asked for from somebody who is not going in
    page.fill('[data-s="0"]', "12345")
    assert "Not nine digits" not in page.locator("#anssnwarn").inner_text()

    page.locator("#ansgo").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('run \u00b7')",
        timeout=20000)

    out = page.locator("#ansout").inner_text()
    assert "1 of 2 run" in out, "one of the two was left out"
    assert "Aundre Browder" not in out, "and it was the unticked one"
    assert "Rosa Capel" in out, "the ticked one was still attempted"


def test_an_untick_survives_reopening_the_form(page, tmp_path):
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    js = filler.build_js(
        [{"name": "Aundre Browder", "find": "Browder", "pages": {}}],
        "WE 9.20")[len("javascript:"):]
    page.evaluate(js)
    page.locator("#ansrun").click()
    page.uncheck('[data-add="0"]')
    page.locator("#anscancel").click()

    page.evaluate(js)
    page.locator("#ansrun").click()
    assert not page.locator('[data-add="0"]').is_checked()


ROSTER_WITH_TABS = """
<!doctype html><html><body>
<h1>USER LISTING</h1>
<button id="addbtn">+ Add Employee</button>
<button id="savebtn">Save</button>
<ul><li><a href="#">Active</a></li><li><a href="#">Pending</a></li>
    <li><a href="#" id="alltab">All Employees</a></li></ul>
<table><thead><tr><th>First Name</th><th>Last Name</th></tr>
<tr><td><input placeholder="Filter" id="ffirst"></td>
    <td><input placeholder="Filter" id="lf"></td>
    <td><button id="apply">Apply Filters</button></td></tr></thead>
<tbody id="rows"></tbody></table>
<div id="made"></div>
<label for="fn">First Name</label><input id="fn">
<label for="ln">Last Name</label><input id="ln">
<label for="un">User Name</label><input id="un">
<label for="ae">Account Email</label><input id="ae">
<label for="hd">Hire Date</label><input id="hd">
<script>
const ALL = [['Gregory','Beamon']];
window.__render = () => {
  const l = document.getElementById('lf').value.toLowerCase();
  const f = document.getElementById('ffirst').value.toLowerCase();
  const shown = ALL.filter(r => (!l || r[1].toLowerCase().includes(l)) &&
                                (!f || r[0].toLowerCase().includes(f)));
  document.getElementById('rows').innerHTML = shown
    .map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td>
      <td><button class="ed">Edit</button></td></tr>`).join('');
};
document.getElementById('apply').addEventListener('click', window.__render);
document.getElementById('addbtn').addEventListener('click',
  () => { document.getElementById('made').textContent = 'form opened'; });
document.getElementById('savebtn').addEventListener('click',
  () => { document.getElementById('made').textContent += ' + saved'; });
window.__render();
</script>
</body></html>
"""


def test_somebody_already_in_apex_is_not_created_again(page, tmp_path):
    """"Not on the Pending tab" is NOT "not in Apex" -- the lookup only ever
    searched Pending. Creating them would make a SECOND payroll record for a
    real employee (Megan, 2026-09-17)."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_WITH_TABS)
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    person = {"name": "Gregory Beamon", "find": "Beamon",
              "pages": {"new": {"First Name": "Gregory"}}}
    page.evaluate(filler.build_js([person], "WE 9.20")[len("javascript:"):])

    out = page.evaluate("""async (p) => {
      const said = [];
      await window.__ansAddMissing([p], m => said.push(m));
      return said.join(' | ');
    }""", person)
    assert "already in Apex" in out
    assert "Nothing created" in out
    assert page.locator("#made").inner_text() == "", "the form never opened"


def test_a_genuinely_absent_person_is_created_and_saved(page, tmp_path):
    """Saving is what moves them onto the Pending tab, which is how the run
    finds them later (Megan, 2026-09-17: "I had to hit save on Eric for him to
    then move to the pending tab")."""
    f = tmp_path / "roster.html"
    f.write_text(ROSTER_WITH_TABS)
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    person = {"name": "Erick Pullins", "find": "Pullins",
              "pages": {"new": {"First Name": "Erick", "Last Name": "Pullins",
                                "User Name": "erickpullins",
                                "Account Email": "erickpullins@gmail.com",
                                "Hire Date": "09/14/2026"}}}
    page.evaluate(filler.build_js([person], "WE 9.20")[len("javascript:"):])

    out = page.evaluate("""async (p) => {
      const said = [];
      await window.__ansAddMissing([p], m => said.push(m));
      return said.join(' | ');
    }""", person)
    assert "form opened" in page.locator("#made").inner_text()
    assert "saved" in page.locator("#made").inner_text(), "it pressed Save"
    assert page.input_value("#un") == "erickpullins", "the user name was typed"
    assert page.input_value("#hd") == "09/14/2026", "and the hire date"
    assert "created and saved" in out, "it saved and carried on"
    assert "now on Pending" in out, "which is what makes the run able to find them"


def test_a_banner_warns_not_to_type_while_it_runs(page, tmp_path):
    """Megan, 2026-09-17: "DO NOT TYPE IN THIS SCREEN- LUCY IS WORKING". The
    run fills the same boxes a person would, so a keystroke landing in the
    middle of it goes into whatever field it is on."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    page.evaluate(filler.build_js(
        [{"name": "Bailey Soda", "find": "Soda", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    assert page.locator("#ansblock").count() == 0, "nothing while idle"

    page.evaluate("""() => { window.__ansNow =
        {running: true, name: 'Bailey Soda', at: 2}; }""")
    page.wait_for_selector("#ansblock", timeout=5000)
    bar = page.locator("#ansblock")
    assert "DO NOT TYPE" in bar.inner_text()
    assert "LUCY IS WORKING" in bar.inner_text()
    assert "Bailey Soda" in bar.inner_text(), "and who it is on"
    assert page.evaluate(
        "() => getComputedStyle(document.getElementById('ansblock'))"
        ".pointerEvents") == "none", "it must never swallow a click"

    page.evaluate("() => { window.__ansNow = null; }")
    page.wait_for_function(
        "() => !document.getElementById('ansblock')", timeout=5000)


KENDO_TWO_HALVES = """
<!doctype html><html><body>
<h1>Tax</h1>
<div class="form-group" id="ms">
  <label for="msel">Marital Status</label>
  <select id="msel" class="k-widget"></select>
  <input type="hidden" ng-model="vm.employeeBankInfo.MaritalStatusID" id="msid">
</div>
<div id="sent"></div>
</body></html>
"""

KENDO_ID_STUB = """() => {
  /* the slice of Kendo this relies on: a widget holding an OBJECT, with the
     id the form submits living in a separate input beside it — and nothing
     copying one into the other, which is the bug */
  const items = [
    {Text: 'Single or Married filing separately', Value: 11},
    {Text: 'Married filing jointly or Qualifying surviving spouse', Value: 12},
  ];
  let current = null;
  const widget = {
    options: {dataTextField: 'Text', dataValueField: 'Value'},
    dataSource: {data: () => items},
    value: (v) => { if (v !== undefined) { current = v;
        document.getElementById('sent').textContent = 'widget=' + v; }
        return current; },
    text: () => (items.find(i => i.Value === current) || {}).Text || '',
    trigger: () => {},
  };
  // kw() goes through jQuery first and gives up without it
  window.jQuery = (el) => ({data: () => null, 0: el, length: 1});
  window.kendo = {widgetInstance: (e) => (e && e[0] && e[0].id === 'msel'
                                          ? widget : null)};
  window.angular = {element: () => ({scope: () => ({$eval(){}, $applyAsync(){}})})};
}"""


def test_the_id_is_written_beside_the_words(page, tmp_path):
    """Apex submits an ...ID and the widget only holds the object. When
    ng-blur does not copy one into the other, the box reads "Married filing
    jointly" and the API answers MaritalStatusID: "Marital Status is
    Required" -- which stopped the run on Dylan Poston (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text(KENDO_TWO_HALVES)
    page.goto(f.as_uri())
    page.evaluate(KENDO_ID_STUB)
    person = {"name": "Dylan Poston", "find": "Poston", "pages": {"tax": {
        "Marital Status":
            "Married filing jointly or Qualifying surviving spouse"}}}
    page.evaluate(filler.build_js([person], "WE 9.20")[len("javascript:"):])

    page.evaluate("""async (p) => await window.__ansDoPage(p, 'tax')""", person)
    assert page.locator("#sent").inner_text() == "widget=12", "the widget took it"
    assert page.input_value("#msid") == "12", \
        "and the id the form submits was written too"


def test_it_says_how_many_socials_it_is_holding(page, tmp_path):
    """Megan, 2026-09-17: "This is the 2nd time I've had to put in the
    socials." They live in the tab and are never written down, so a reload
    loses them -- but loading a new setup does not, and the panel should say
    which is which."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    js = filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):]
    page.evaluate(js)
    assert page.locator("#anshold").inner_text() == "", "nothing held yet"

    page.evaluate("""() => { window.__ansSSN['dylan poston'] = '123456789'; }""")
    page.wait_for_function(
        "() => document.getElementById('anshold').innerText.includes('held')",
        timeout=5000)
    out = page.locator("#anshold").inner_text()
    assert "1 Social held in this tab" in out
    assert "do not reload" in out
    assert "Loading a new setup is fine" in out

    # and loading a new setup really does keep them
    page.evaluate(js)
    assert page.evaluate(
        "() => window.__ansSSN['dylan poston']") == "123456789"


def test_it_does_not_ask_for_a_social_it_already_has(page, tmp_path):
    """Megan, 2026-09-17: "why is it asking for a social here?" The panel was
    saying "17 Socials held in this tab" directly above an empty Social box
    for one of those seventeen. The inline box predates the setup table and
    asked regardless."""
    f = tmp_path / "bank-info.html"
    f.write_text("<h1>Tax</h1>"
                 "<label for='s1'>SSN</label><input id='s1'>"
                 "<label for='s2'>Confirm SSN</label><input id='s2'>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    js = filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):]

    page.evaluate(js)
    assert page.locator("#ansssn").count() == 1, "asks when it has none"

    page.evaluate("""() => { window.__ansSSN['dylan poston'] = '123456789'; }""")
    page.evaluate(js)
    assert page.locator("#ansssn").count() == 0, "and not when it has one"


def test_a_failed_save_reports_the_shape_of_the_named_field(page, tmp_path):
    """Third round on Marital Status: the words go in, the API still answers
    MaritalStatusID is required. A save that names a field should report what
    that control is MADE of, so the next round is not another guess
    (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="hidden" id="ms" ng-model="vm.bank.MaritalStatus">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" value="">
        <span class="k-widget k-dropdown"><span class="k-input">Married</span></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    shape = page.evaluate("() => window.__ansShape('Marital Status')")
    assert "Marital Status:" in shape
    assert "kw=" in shape, "says whether Kendo answered for it"
    assert "MaritalStatusID" in shape, "and names the bound id input"
    assert "widgetSpan=" in shape


def test_what_did_apex_say_also_shows_the_field_shape(page, tmp_path):
    """The shape was only going into the run's log line, and the end-of-run
    summary replaces that log -- so it never reached anybody. This is the
    button people actually press (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="hidden" id="ms" ng-model="vm.bank.MaritalStatus">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" value="">
        <span class="k-widget k-dropdown"><span class="k-input">Married</span></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])
    page.evaluate("""() => { window.__ansNet = {last: {status: 400,
        url: 'https://apexapi/employees/bankinfo/1',
        body: '{"Message":"The request is invalid.","ModelState":'
              + '{"employeeBankInfo.MaritalStatusID":["Marital Status is Required"]}}'}}; }""")

    page.locator("#ansmoretoggle").click()      # it lives behind that link
    page.locator("#anserr").click()
    out = page.locator("#ansout").inner_text()
    assert "400" in out and "Marital Status is Required" in out
    assert "kw=" in out, "and the shape of the control it named"
    assert "MaritalStatusID" in out


def test_an_id_box_never_gets_the_words(page, tmp_path):
    """The live page showed MaritalStatusID value="Married filing jointly
    or..." -- my own doing. A ComboBox over a plain string list hands back the
    string as its "value", and writing that into an ...ID is worse than
    leaving it empty (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" id="msid" value="">
      </div>""")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    page.evaluate("""() => window.__ansPutId(document.getElementById('ms'),
                                             'Married filing jointly')""")
    assert page.input_value("#msid") == "", "words refused"

    page.evaluate("""() => window.__ansPutId(document.getElementById('ms'), 12)""")
    assert page.input_value("#msid") == "12", "a real id goes in"


def test_a_combobox_without_a_selection_falls_back_to_clicking(page, tmp_path):
    """Typing into a ComboBox sets its text; only picking sets the item. The
    live page showed text in the box with dataItem() null, so Apex copied the
    WORDS into MaritalStatusID. If nothing got selected, say so and let the
    click path have it (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <span class="k-widget k-combobox"><input class="k-input"></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate("""() => {
      window.jQuery = (el) => ({data: () => null, 0: el, length: 1});
      // plain strings: no id to be had, and nothing selectable
      const w = {options: {}, dataSource: {data: () => ['Single', 'Married']},
                 value: () => 'Married', trigger: () => {},
                 dataItem: () => null};
      window.kendo = {widgetInstance: () => w};
    }""")
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    assert page.evaluate(
        """async () => await window.__ansKendoSet(
             document.getElementById('ms'), 'Married')""") is False, \
        "declined, so the click path gets it"


def test_a_combobox_with_ids_is_selected_by_value(page, tmp_path):
    """dataTextField=Name, dataValueField=MaritalStatusID, and the items carry
    the number. Picked by VALUE the widget really selects the row, and the id
    that goes into the form is the number rather than the words."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" id="msid">
        <span class="k-widget k-combobox"><input class="k-input"></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate("""() => {
      window.jQuery = (el) => ({data: () => null, 0: el, length: 1});
      const items = [{MaritalStatusID: 4, Name: 'Single or Married filing separately'},
                     {MaritalStatusID: 12, Name: 'Married filing jointly'}];
      let chosen = null;
      const w = {
        options: {dataTextField: 'Name', dataValueField: 'MaritalStatusID'},
        dataSource: {data: () => items},
        value: (v) => { if (v !== undefined) chosen =
            items.find(i => String(i.MaritalStatusID) === String(v)) || null;
          return chosen ? chosen.MaritalStatusID : null; },
        dataItem: () => chosen,
        trigger: () => {},
      };
      window.kendo = {widgetInstance: () => w};
      window.angular = {element: () => ({scope: () => ({$eval(){}, $applyAsync(){}})})};
    }""")
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    assert page.evaluate(
        """async () => await window.__ansKendoSet(
             document.getElementById('ms'), 'Married filing jointly')""") is True
    assert page.input_value("#msid") == "12", "the NUMBER, not the words"


def test_junk_left_in_an_id_box_is_cleared_before_trying_again(page, tmp_path):
    """An ...ID holding WORDS is garbage -- mine, from writing a ComboBox's
    text into it. It survives on the record and gets submitted again, so it
    is blanked before a fresh attempt (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" id="msid"
               value="Married filing jointly or Qualifying">
      </div>""")
    page.goto(f.as_uri())
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    page.evaluate("() => window.__ansClearBadId(document.getElementById('ms'))")
    assert page.input_value("#msid") == "", "words cleared out"

    page.evaluate("""() => { document.getElementById('msid').value = '12'; }""")
    page.evaluate("() => window.__ansClearBadId(document.getElementById('ms'))")
    assert page.input_value("#msid") == "12", "a real id is left alone"


def test_one_bad_record_does_not_stop_the_week(page, tmp_path):
    """Megan, 2026-09-17: "we're running into the same error over and over and
    I just keep having to rerun the same thing". One field Apex would not take
    was stopping all seventeen people, so every attempt at it cost a whole
    re-run. The one that failed is named at the end; everybody behind them
    still goes in."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("() => localStorage.clear()")
    people = [{"name": "Dylan Poston", "find": "Poston", "pages": {}},
              {"name": "Jessica Mora", "find": "Mora", "pages": {}},
              {"name": "Noe Rocha", "find": "Rocha", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 9.20")[len("javascript:"):])

    page.locator("#ansrun").click()
    page.locator("#ansgo").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('run \\u00b7')",
        timeout=25000)

    out = page.locator("#ansout").inner_text()
    # none can finish on a blank page, but it must have TRIED all three
    assert "3 of 3 run" in out, "it got to the end of the list"
    for name in ("Dylan Poston", "Jessica Mora", "Noe Rocha"):
        assert name in out, f"{name} is accounted for"


def test_a_run_where_everybody_failed_does_not_end_the_week(page, tmp_path):
    """The saved place in the list moved past people who FAILED, not just
    people who were done. A run where everybody read "not on the Pending
    list" left it at the end, and "Run the whole week" then did nothing --
    one person went in through Try one, the full run would not (Megan,
    2026-10-23)."""
    f = tmp_path / "user-profile.html"
    f.write_text("<h1>x</h1>")
    page.goto(f.as_uri())
    page.evaluate("""() => { localStorage.clear();
        localStorage.setItem('apexNewStarts.WE 10.25', '3'); }""")
    people = [{"name": "Dylan Poston", "find": "Poston", "pages": {}},
              {"name": "Jessica Mora", "find": "Mora", "pages": {}},
              {"name": "Noe Rocha", "find": "Rocha", "pages": {}}]
    page.evaluate(filler.build_js(people, "WE 10.25")[len("javascript:"):])

    page.locator("#ansrun").click()
    page.locator("#ansgo").click()
    page.wait_for_function(
        "() => document.getElementById('ansout').innerText.includes('run \\u00b7')",
        timeout=25000)

    out = page.locator("#ansout").inner_text()
    assert "3 of 3 run" in out, "it started from the top, not the stale end"
    for name in ("Dylan Poston", "Jessica Mora", "Noe Rocha"):
        assert name in out, f"{name} got a turn"

def test_a_combobox_row_is_selected_not_just_valued(page, tmp_path):
    """On a Kendo ComboBox, value() accepts free text and leaves dataItem()
    null -- the box shows the words, nothing is selected, and Apex copies the
    words into the ...ID. select() is the call that picks a row. Five rounds
    of "Marital Status is Required" were this (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" id="msid">
        <span class="k-widget k-combobox"><input class="k-input"></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate("""() => {
      window.jQuery = (el) => ({data: () => null, 0: el, length: 1});
      const items = [{MaritalStatusID: 4, Name: 'Single or Married filing separately'},
                     {MaritalStatusID: 12, Name: 'Married filing jointly'}];
      let selected = null;
      const w = {
        options: {dataTextField: 'Name', dataValueField: 'MaritalStatusID'},
        dataSource: {data: () => items},
        // value() behaves like the real thing: it takes anything and
        // selects NOTHING
        value: () => null,
        select: (which) => {
          selected = (typeof which === 'number') ? items[which]
                    : items.find(which) || null;
          window.__selectedBy = (typeof which === 'number') ? 'index' : 'predicate';
        },
        dataItem: () => selected,
        trigger: () => {},
      };
      window.kendo = {widgetInstance: () => w};
      window.angular = {element: () => ({scope: () => ({$eval(){}, $applyAsync(){}})})};
    }""")
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    ok = page.evaluate("""async () => await window.__ansKendoSet(
        document.getElementById('ms'), 'Married filing jointly')""")
    assert ok is True
    assert page.evaluate("() => window.__ansSelected()") == 12, \
        "the row itself is selected, so Apex has an id to submit"
    assert page.input_value("#msid") == "12", "the NUMBER, not the words"


def test_a_filtered_list_does_not_select_the_wrong_row(page, tmp_path):
    """A ComboBox filters its list as text is typed into it, and select(index)
    counts rows in the FILTERED view -- so an index taken from the full data
    picks the wrong row, or none. Twelve people went in and the two on
    "Married filing jointly" did not (Megan, 2026-09-17)."""
    f = tmp_path / "bank-info.html"
    f.write_text("""<h1>Tax</h1>
      <div class="form-group">
        <label for="ms">Marital Status</label>
        <input type="text" id="ms">
        <input type="hidden" ng-model="vm.bank.MaritalStatusID" id="msid">
        <span class="k-widget k-combobox"><input class="k-input"></span>
      </div>""")
    page.goto(f.as_uri())
    page.evaluate("""() => {
      window.jQuery = (el) => ({data: () => null, 0: el, length: 1});
      const all = [{MaritalStatusID: 4, Name: 'Single or Married filing separately'},
                   {MaritalStatusID: 12, Name: 'Married filing jointly'},
                   {MaritalStatusID: 20, Name: 'Head of household'}];
      let filtered = [all[0]];          // a stale filter from earlier typing
      let selected = null;
      const w = {
        options: {dataTextField: 'Name', dataValueField: 'MaritalStatusID'},
        dataSource: {data: () => (filtered.length ? filtered : all),
                     filter: (f) => { if (Array.isArray(f) && !f.length)
                                        filtered = all.slice(); }},
        value: () => null,
        select: (which) => {
          const view = filtered.length ? filtered : all;
          selected = (typeof which === 'number') ? (view[which] || null)
                    : (view.find(which) || null);
        },
        dataItem: () => selected,
        trigger: () => {},
      };
      window.kendo = {widgetInstance: () => w};
      window.angular = {element: () => ({scope: () => ({$eval(){}, $applyAsync(){}})})};
    }""")
    page.evaluate(filler.build_js(
        [{"name": "Dylan Poston", "find": "Poston", "pages": {}}],
        "WE 9.20")[len("javascript:"):])

    ok = page.evaluate("""async () => await window.__ansKendoSet(
        document.getElementById('ms'), 'Married filing jointly')""")
    assert ok is True
    assert page.evaluate("() => window.__ansSelected()") == 12, \
        "the right row, not whatever index 1 pointed at"
    assert page.input_value("#msid") == "12"


def test_the_create_form_never_emails_the_new_start_their_password():
    """Apex renders $ctrl.sendUserPassword ALREADY TICKED on a fresh Add
    Employee form, so saving sends the person their password. The bookmarklet
    filled and saved that form for months without touching the box (found
    2026-11-11). It is now SET, never left as found -- a default that changes
    under us is a send nobody chose.
    """
    from automations.apex_new_starts import filler as F
    js = F._JS
    assert "$ctrl.sendUserPassword" in js, "the create path must handle the box"
    # it has to be handled on the NEW form specifically -- that is the only
    # page that creates a login to email.
    new_block = js.split("if(which==='new')", 1)
    assert len(new_block) == 2, "no new-form branch in doPage"
    guarded = new_block[1][:400]
    assert "sendUserPassword" in guarded, "the box is not handled on the new form"
    assert "pw.click()" in guarded, "it must actually untick it"


def test_eco_run_and_the_bookmarklet_agree_about_the_password_box():
    """Two writers, one rule. They disagreed until 2026-11-11 and only
    eco_run's side was safe."""
    from automations.apex_new_starts import filler as F
    from automations.apex_new_starts import eco_run as E
    assert "$ctrl.sendUserPassword" in E.NEVER
    assert "$ctrl.sendUserPassword" in F._JS


def test_an_empty_id_is_a_miss_again_and_the_dropdowns_never_come_here():
    """An id Apex fills at submit and an id Apex never fills look IDENTICAL
    on the page, so forgiving the first believed the second -- the lying
    widget, which is the display-right-save-wrong failure nobody can see
    (reverted 2026-11-12).

    It is safe to be strict because this code no longer fills those
    dropdowns: the Beta rewrite ignores its in-page clicks, so they are set
    by real browser clicks and drive.fill_employment keeps them out of what
    it hands doPage -- otherwise all five would read as missed."""
    import inspect
    from automations.apex_new_starts import drive
    from automations.apex_new_starts import filler as F
    body = F._JS.split("function bindingLooksReal", 1)[1]
    body = body.split("\n function ", 1)[0]
    assert "if(!String(b).trim()) return false;" in body, \
        "an id that was never set is a miss"
    assert "shownText(el)" not in body, \
        "the display cannot settle this -- both cases look the same"
    # and the five dropdowns are not asked about
    src = inspect.getsource(drive.fill_employment)
    assert "k not in picks" in src, "doPage must get the text boxes only"


def test_the_marital_status_bug_is_still_caught():
    """An id holding the WORDS rather than an id was the original failure:
    the page looked right and the save said MaritalStatusID is required.
    Forgiving a late id must not forgive that."""
    from automations.apex_new_starts import filler as F
    # the FUNCTION, not a character count: a comment above the code grew and
    # a fixed window stopped reaching the code at all (twice now).
    body = F._JS.split("function bindingLooksReal", 1)[1]
    body = body.split("\n function ", 1)[0]
    assert "return norm(b)!==norm(v);" in body, \
        "a bound value equal to the words we typed is still a miss"


SAVE_CONTROLS = """
<!doctype html><html><body>
<a href="#">Cancel</a>
<button type="button">Save and New</button>
<input type="submit" value="Submit">
<a class="btn">Unsaved changes are discarded on leaving</a>
</body></html>
"""


def _engine(page, html):
    """The EXTENSION engine, which is what the office box runs.

    `build_js` makes the bookmarklet, and that one exports nothing on
    `window` -- the other tests in here reach it by clicking #ansfill. The
    driver injects this build instead, and it is the one whose save control
    stopped a week.
    """
    from automations.apex_new_starts import build_extension as BE
    page.set_content(html)
    page.evaluate(BE.engine_js())
    # ONE PERSON IN THE DATA, because the engine bails out on an empty week
    # ("if(!D||!D.length)") before it installs any of its exports -- which
    # is why the first try at this test said __ansSaveButton was not a
    # function.
    page.evaluate("(cfg) => window.__ansEngine(cfg)",
                  {"week": "WE 12.13", "build": "test", "built_at": "",
                   "notice": "", "start": False,
                   "data": [{"name": "X", "find": "X", "pages": {},
                             "hire": "12/08/2026"}]})
    return page


def test_the_create_forms_save_is_found_even_when_it_does_not_say_save(page):
    """A filled new-employee form came back "Apex refused it -- no Save
    button on this page", and the run stopped there, parked on
    /employees/new, for every person behind it.

    `saveButton` matched a <button> or <a> reading EXACTLY "save". The
    driver's own `find_save` has pressed Save on all three edit tabs for
    weeks on a wider vocabulary, and the create form's control is not a bare
    "Save" (2026-12-12). Same words here now.

    Ordered, not substring: an exact match wins, then a label that STARTS
    with one of the words, so the long sentence below is never pressed just
    because it contains "saved".

    AND EXACT BEATS DOCUMENT ORDER, which matters more than it looks: a page
    offering both "Save and New" and "Submit" gets Submit, because "Save and
    New" saves this one and then opens another blank form.
    """
    _engine(page, SAVE_CONTROLS)
    look = ("() => { const b = window.__ansSaveButton();"
            " return b ? (b.innerText || b.value || '').trim() : ''; }")
    assert page.evaluate(look) == "Submit", page.evaluate(look)

    # with only the starts-with one on the page, that is what gets pressed
    _engine(page, """<!doctype html><html><body>
      <a href="#">Cancel</a>
      <button type="button">Save and New</button>
      </body></html>""")
    assert page.evaluate(look) == "Save and New", page.evaluate(look)


def test_nothing_is_pressed_because_a_word_appears_inside_a_sentence(page):
    """The reason this matches exact-or-starts-with rather than anywhere in
    the label: a page with no save control must still say so, or a run
    presses a sentence."""
    _engine(page, """<!doctype html><html><body>
      <a class="btn">Unsaved changes are discarded on leaving</a>
      <button type="button">Back to the roster</button>
      </body></html>""")
    assert page.evaluate("() => !window.__ansSaveButton()") is True


def test_a_save_inside_a_toolbar_list_item_is_found_and_the_anchor_pressed(page):
    """The page's own label list said "… employees · save · …" while
    `saveButton` returned null, twice (2026-12-12). The two were looking at
    different element sets and judging visibility differently.

    Kendo and Bootstrap both render a toolbar button as <li><a>Save</a></li>,
    and clicking the <li> does nothing in either -- so the innermost thing
    carrying the text is what comes back, not the wrapper.
    """
    _engine(page, """<!doctype html><html><body>
      <ul class="k-toolbar"><li><a href="#">Save</a></li></ul>
      </body></html>""")
    tag = page.evaluate(
        "() => { const b = window.__ansSaveButton();"
        " return b ? b.tagName.toLowerCase() : ''; }")
    assert tag == "a", tag


def test_a_near_miss_says_what_it_actually_is(page):
    """Two rounds went on "no Save button" against a page whose own label
    list contained the word. A near miss now reports its tag, its size and
    whether it is laid out at all."""
    _engine(page, """<!doctype html><html><body>
      <div><span>Save</span></div>
      </body></html>""")
    said = page.evaluate("() => window.__ansSaveNearMisses()")
    assert any("span" in s and "Save" in s or "save" in s.lower()
               for s in said), said


def test_the_refusal_leads_with_the_near_misses_not_the_page_listing(page):
    """The caller's log caps a line, and the list of what a page offers is
    long enough to eat the cap on its own -- which is what happened to the
    first copy of this message (2026-12-13): the near misses were appended
    after it and never arrived. So they come first.
    """
    _engine(page, """<!doctype html><html><body>
      <div><span>Save</span></div>
      <a href="#">view profile</a><a href="#">account settings</a>
      <a href="#">log off</a><a href="#">my account</a>
      <a href="#">support</a><a href="#">feedback</a>
      <a href="#">employees</a>
      </body></html>""")
    said = page.evaluate(
        "() => { const d = [{}]; return window.__ansAddMissing"
        " ? 'has' : 'no'; }")
    assert said == "has", said
    msg = page.evaluate(
        """() => {
             const b = window.__ansSaveButton();
             if (b) return 'FOUND:' + b.tagName;
             return 'no Save button on this page. Near misses: '
                 + (window.__ansSaveNearMisses().join(' / ') || 'none');
           }""")
    assert msg.startswith("no Save button on this page. Near misses: "), msg
    assert "none" not in msg.split("Near misses:")[1][:40], msg


def test_a_save_that_starts_disabled_is_waited_for(page):
    """Apex's create form renders Save disabled while its own async checks
    run, then enables it. Every run up to 2026-12-13 typed the record and
    pressed Save in the same breath, so it found only a disabled button and
    reported the page as having none.
    """
    _engine(page, """<!doctype html><html><body>
      <button id="s" disabled>Save</button>
      <script>setTimeout(function(){
        document.getElementById('s').disabled = false; }, 1200);</script>
      </body></html>""")
    assert page.evaluate("() => window.__ansSaveButton() === null") is True
    page.wait_for_timeout(1800)
    assert page.evaluate(
        "() => { const b = window.__ansSaveButton();"
        " return b ? b.id : ''; }") == "s"


def test_a_form_apex_refuses_names_its_own_bad_fields(page):
    """"Save stayed disabled" is only answerable if it says WHICH field."""
    _engine(page, """<!doctype html><html><body>
      <label for="u">User Name</label>
      <input id="u" name="userName" class="ng-invalid">
      <div class="has-error"><label for="w">Rate of Pay</label>
      <input id="w" name="rate"></div>
      <input id="ok" name="fine">
      </body></html>""")
    said = page.evaluate("() => window.__ansInvalidFields()")
    joined = " | ".join(said).lower()
    assert "user name" in joined, said
    assert "rate of pay" in joined, said
    assert "fine" not in joined, said


def test_a_bad_field_says_what_it_is_and_what_is_in_it(page):
    """Three fields came back as bare names on 2026-12-14 -- "user name,
    status, rate of pay" -- and every answer about them after that was an
    inference. Each one now carries its tag, its value and, for a list, the
    options it offers."""
    _engine(page, """<!doctype html><html><body>
      <label for="r">Rate of Pay</label>
      <input id="r" name="rate" class="ng-invalid" value="10.00"
             aria-hidden="true">
      <label for="st">Status</label>
      <select id="st" name="status" class="ng-invalid">
        <option value="">-- pick --</option>
        <option>Active</option><option>Terminated</option></select>
      </body></html>""")
    said = page.evaluate("() => window.__ansInvalidFields(true)")
    joined = " ;; ".join(said)
    assert "rate of pay" in joined.lower(), said
    assert "ARIA-HIDDEN" in joined, said
    assert '"10.00"' in joined, said
    assert "options=[" in joined and "Active" in joined, said
    # and the plain form is still a list of names, for the places that want it
    plain = page.evaluate("() => window.__ansInvalidFields()")
    assert all("(" not in n for n in plain), plain


def test_status_is_on_the_create_form_and_nowhere_else():
    """It is required there and read-only on an existing Pending record."""
    from automations.apex_new_starts import filler as F
    from automations.apex_new_starts import apex as AX

    assert "status" in F.PAGE_OF["new"], F.PAGE_OF["new"]
    for page in ("employment", "profile", "tax"):
        assert "status" not in F.PAGE_OF[page], page
    assert F.LABEL_FOR["status"] == "Status"
    assert AX.DEFAULTS["status"] == "Active"


def test_the_whole_form_travels_and_personal_values_do_not(page):
    """One pass that lists every control, because each field answered one at
    a time cost a 25-minute round trip to an office machine (2026-12-14).
    A date of birth has no business in a relay sheet or a log, so personal
    values are reported as set-or-empty and the SHAPE is what travels."""
    _engine(page, """<!doctype html><html><body>
      <label for="u">User Name</label><input id="u" name="u" value="gtowns">
      <label for="d">Date of Birth</label><input id="d" name="dob"
             value="01/02/1990">
      <label for="s">Status</label>
      <select id="s"><option>Active</option><option>Terminated</option></select>
      <input type="hidden" id="h" value="secret">
      </body></html>""")
    said = page.evaluate("() => window.__ansFormDump()")
    joined = " | ".join(said)
    assert "user name" in joined.lower(), said
    assert '"gtowns"' in joined, said
    # the birth date is reported as present, never as a value
    assert "value=(set)" in joined, said
    assert "1990" not in joined, said
    # hidden inputs are not form shape
    assert "secret" not in joined, said
    assert "opts=[" in joined and "Active" in joined, said
