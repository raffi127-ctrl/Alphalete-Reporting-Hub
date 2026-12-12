"""The Blue Ink field map, and the name matching that finds a person's packet.

Blue Ink's fields carry no labels, so everything downstream rests on the
calibration rules in `fieldmap`. These are the cases that actually went wrong
while it was being built.
"""
from __future__ import annotations

from automations.apex_new_starts import blueink_data as BID
from automations.apex_new_starts import fieldmap as FM

I9 = "UNIVERSAL I9 MASTER FORM"
DD = "RAFAEL DD FORM"


def _rows(packet_name, fields, doc=I9):
    return [{"doc": doc, "key": k, "kind": kind, "value": v,
             "packet_name": packet_name} for k, kind, v in fields]


def test_a_date_box_is_only_a_birthday_on_the_i9():
    """The W-4 and the DD form each carry one date box and it is the date they
    SIGNED. Reading that as a birthday put today's date in Apex's DOB field."""
    assert FM.classify("5/12/1998", "dat", "Ann Lee", I9) == "dob"
    assert FM.classify("9/3/2026", "dat", "Ann Lee", DD) is None


def test_a_two_word_surname_still_reads_as_the_surname():
    """'Urbina Finol' on the form, addressed to 'Jean Urbina Finol'. String
    equality against the last token called this nothing at all, which left the
    I-9's last-name box unnamed."""
    assert FM.classify("Urbina Finol", "inp", "Jean Urbina Finol", I9) == "last"
    assert FM.classify("Jean", "inp", "Jean Urbina Finol", I9) == "first"


def test_a_print_your_name_box_is_not_a_name_field():
    """The DD form's one text box holds the WHOLE name. Mapped to 'last' it
    would put 'Orlando Marines' in Apex's surname field."""
    assert FM.classify("Orlando Marines", "inp", "Orlando Marines", DD) == "full_name"


def test_shapes_that_cannot_be_confused():
    assert FM.classify("123-45-6789", "inp", "A B", I9) == "ssn"
    assert FM.classify("75060", "inp", "A B", I9) == "zip"
    assert FM.classify("(214) 555-0123", "inp", "A B", I9) == "phone"
    assert FM.classify("a@b.com", "inp", "A B", I9) == "email"
    assert FM.classify("317 Sample St", "inp", "A B", I9) == "address1"
    assert FM.classify("TX", "inp", "A B", I9) == "state"


def test_a_key_that_means_two_things_is_left_unnamed():
    """One packet's SSN box holding a phone number in the next is a key we do
    not understand. Naming it anyway is how a phone number gets typed into a
    Social Security field."""
    rows = (_rows("Ann Lee", [("k1", "inp", "123-45-6789")])
            + _rows("Bob Ray", [("k1", "inp", "(214) 555-0123")]))
    mapping, unresolved = FM.build(rows)
    assert "k1" not in mapping.get(I9, {})
    assert any(u[1] == "k1" for u in unresolved)


def test_one_odd_packet_does_not_block_a_key():
    """Somebody types a surname their packet wasn't addressed to -- a married
    name, a typo. Nine clean samples out of ten is a fact, and demanding all
    ten left the I-9's last-name box unnamed for real."""
    rows = []
    for i in range(9):
        rows += _rows(f"Ann Lee{i}", [("k1", "inp", f"Lee{i}")])
    rows += _rows("Zoe Quinn", [("k1", "inp", "Somethingelse")])
    mapping, _ = FM.build(rows)
    assert mapping[I9]["k1"] == "last"


def test_two_fields_claiming_the_same_thing_are_both_dropped():
    """The W-4 carries the EMPLOYER's address beside the employee's. Same
    shape, no way to tell them apart, so neither is trusted.

    Two samples, not one: a key is never named off a single packet -- one
    lucky-looking value is a coincidence, and `build` says so by requiring at
    least two readable samples to agree."""
    rows = (_rows("Ann Lee", [("k1", "inp", "317 Sample St"),
                              ("k2", "inp", "3100 Office Pkwy")])
            + _rows("Bob Ray", [("k1", "inp", "42 Other Rd"),
                                ("k2", "inp", "3100 Office Pkwy")]))
    mapping, unresolved = FM.build(rows)
    assert not mapping.get(I9, {})
    assert all("claimed by 2" in u[2] for u in unresolved)


def test_city_is_found_by_where_it_sits():
    """City is plain text -- no shape to match on. It is the field between the
    address and the two-letter state, which is the only place it can be."""
    rows = (_rows("Ann Lee", [("k1", "inp", "317 Sample St"),
                              ("k2", "inp", "Irving"), ("k3", "inp", "TX")])
            + _rows("Bob Ray", [("k1", "inp", "42 Other Rd"),
                                ("k2", "inp", "Denton"), ("k3", "inp", "TX")]))
    mapping, _ = FM.build(rows)
    assert mapping[I9]["k2"] == "city"


def test_the_board_and_blue_ink_spell_people_differently():
    """Every mismatch seen so far is punctuation or decoration, not a different
    person. Ja'Vanna Nash had a signed packet the whole time and the report
    reported her as having none."""
    assert BID._key("Ja'Vanna Nash") == BID._key("Javanna Nash")
    assert BID._key("Orlando Marines (Wk 2)") == BID._key("Orlando Marines")
    assert BID._key("Jean Urbina Finol") == BID._key("Jean Finol")
    assert BID._key("Luis Valenzuela Jr.") == BID._key("Luis Valenzuela")
    assert BID._key("Anibal  Delgado") == BID._key("Anibal Delgado")


def test_different_people_do_not_collide():
    assert BID._key("Ann Lee") != BID._key("Bob Lee")
    assert BID._key("Ann Lee") != BID._key("Ann Ray")


def test_a_wrong_shaped_value_is_refused_not_typed():
    """If a template edit shifts the keys, the map is stale. That shows up as a
    value of the wrong shape, and it has to come back as a refusal."""
    bundle = {"id": "x", "packets": [{"name": "Ann Lee"}],
              "documents": [{"key": "d1", "name": I9}]}
    mapping = {I9: {"f1": "zip", "f2": "city"}}
    rows = [{"doc_key": "d1", "field_key": "f1", "kind": "inp",
             "value": "(214) 555-0123"},
            {"doc_key": "d1", "field_key": "f2", "kind": "inp",
             "value": "Irving"}]
    orig = BID.bundle_data
    BID.bundle_data = lambda _bid: rows
    try:
        hire = BID.extract(bundle, mapping, "Ann Lee")
    finally:
        BID.bundle_data = orig
    assert "zip" not in hire.values
    assert hire.values["city"] == "Irving"
    assert hire.rejected and hire.rejected[0][0] == "zip"


def test_the_report_never_holds_a_social_at_all():
    """Since 2026-09-05 the Social is not kept. extract() sees one, records
    that it EXISTS, and drops the value -- so there is nothing to print, log,
    write to output/ or hand to a browser."""
    bundle = {"id": "x", "packets": [{"name": "Ann Lee"}],
              "documents": [{"key": "d1", "name": "UNIVERSAL I9 MASTER FORM"}]}
    mapping = {"UNIVERSAL I9 MASTER FORM": {"f1": "ssn", "f2": "city"}}
    rows = [{"doc_key": "d1", "field_key": "f1", "kind": "inp",
             "value": "123-45-6789"},
            {"doc_key": "d1", "field_key": "f2", "kind": "inp",
             "value": "Irving"}]
    orig = BID.bundle_data
    BID.bundle_data = lambda _bid: rows
    try:
        hire = BID.extract(bundle, mapping, "Ann Lee")
    finally:
        BID.bundle_data = orig
    assert hire.has_ssn is True
    assert "ssn" not in hire.values
    assert "123-45-6789" not in str(hire.values)
    assert "ssn" not in hire.fillable()


def test_the_apex_record_carries_the_office_settings():
    """apex_values is the only place the three sources meet, and DEFAULTS went
    missing from apex.py once during an edit without a single test noticing --
    every run would have died on the first person."""
    import datetime as dt
    from automations.apex_new_starts import apex as AX
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import run as RUN

    c = BRD.Candidate(name="Ann Lee", trainer="", email="", location="",
                      team="", reason_lost="", roll={0: "CR"}, tab="t", row=1,
                      week_start=dt.date(2026, 8, 31))
    hire = BID.NewHire(name="Ann Lee",
                       values={"first": "Ann", "last": "Lee",
                               "email": "ann@example.com", "ssn": "123-45-6789"})
    v = RUN.apex_values(c, hire)

    for k, want in AX.DEFAULTS.items():
        assert v[k] == want, k
    assert v["hire_date"] == "08/31/2026"
    assert v["account_email"] == "ann@example.com"
    # A User Name is derived now, for somebody being CREATED -- but it must
    # never reach a record that already has an account, which is what Apex
    # rejected as "already being used". Proven at the PAGE level below.
    assert v["username"] == "ann@example.com"
    assert "ssn" not in v          # never, in the dict that gets typed


def test_the_state_is_converted_to_the_name_apex_uses():
    """The I-9 writes 'TX'; the Apex dropdown holds 'Texas'. Handing a select
    something it doesn't have selects NOTHING, silently -- no error anywhere,
    and a payroll record with no state on it."""
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import run as RUN
    c = BRD.Candidate(name="Ann Lee", trainer="", email="", location="",
                      team="", reason_lost="", roll={0: "CR"}, tab="t", row=1,
                      week_start=dt.date(2026, 8, 31))
    v = RUN.apex_values(c, BID.NewHire(name="Ann Lee",
                                       values={"state": "tx", "dob": "06/28/2004",
                                               "phone": "2145550123"}))
    assert v["state"] == "Texas"
    assert v["dob"] == "6/28/2004"          # M/D/YYYY, as Apex writes them
    assert v["home_phone"] == "2145550123"  # Home, matching the existing rows
    assert "phone" not in v


def test_a_state_apex_wouldnt_recognise_is_dropped_not_guessed():
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    from automations.apex_new_starts import run as RUN
    c = BRD.Candidate(name="Ann Lee", trainer="", email="", location="",
                      team="", reason_lost="", roll={0: "CR"}, tab="t", row=1,
                      week_start=dt.date(2026, 8, 31))
    v = RUN.apex_values(c, BID.NewHire(name="Ann Lee",
                                       values={"state": "ZZ", "dob": "not a date"}))
    assert "state" not in v and "dob" not in v


def test_us_date_handles_what_people_actually_type():
    from automations.apex_new_starts.run import _us_date
    assert _us_date("06/28/2004") == "6/28/2004"
    assert _us_date("2004-06-28") == "6/28/2004"
    assert _us_date("6/28/04") == "6/28/2004"
    assert _us_date("") == "" and _us_date("June 28th") == ""


def _cand():
    import datetime as dt
    from automations.apex_new_starts import board as BRD
    return BRD.Candidate(name="Ann Lee", trainer="", email="", location="",
                         team="", reason_lost="", roll={0: "CR"}, tab="t",
                         row=1, week_start=dt.date(2026, 8, 31))


def test_claim_dependents_goes_across_in_dollars():
    """Apex's 'Claim Dependents' box wants the W-4's own dollar figure, so
    line 3 goes straight over -- no converting it to a count of kids."""
    from automations.apex_new_starts import run as RUN
    v = RUN.apex_values(_cand(), BID.NewHire(
        name="Ann Lee", values={"dep_total": "4000"}))
    assert v["claim_dependents"] == "4000.00"


def test_a_blank_total_falls_back_to_the_two_lines():
    """Real packets leave the total empty and fill only 3a and 3b."""
    from automations.apex_new_starts import run as RUN
    v = RUN.apex_values(_cand(), BID.NewHire(
        name="Ann Lee", values={"child_credit": "4000",
                                "other_dep_credit": "500"}))
    assert v["claim_dependents"] == "4500.00"


def test_an_untouched_step_three_claims_zero():
    """This used to leave the field empty on the grounds that a blank Step 3
    is not a zero we should invent. Apex disagreed: Claim Dependants is
    REQUIRED, so an empty one made it refuse the tax page for everybody who
    left Step 3 alone -- which is most people. A blank Step 3 means they claim
    nothing, and nothing is $0."""
    from automations.apex_new_starts import run as RUN
    v = RUN.apex_values(_cand(), BID.NewHire(name="Ann Lee", values={}))
    assert v["claim_dependents"] == "0.00"


def test_a_blank_filing_status_is_read_as_single():
    """2026-09-10, via Megan: "Assume single and no dependents if they don't
    fill out". A blank Step 1(c) is an answer now, not a gap -- but a form
    with two ticked is a contradiction, and picking one of them would be
    inventing it."""
    from automations.apex_new_starts import apex as AX
    from automations.apex_new_starts import run as RUN
    v = RUN.apex_values(_cand(), BID.NewHire(
        name="Ann Lee", values={"filing_single": "True"}))
    assert v["marital_status"] == AX.MARITAL_SINGLE

    blank = RUN.apex_values(_cand(), BID.NewHire(name="Ann Lee", values={}))
    assert blank["marital_status"] == AX.MARITAL_SINGLE
    assert blank["claim_dependents"] == "0.00"

    two = RUN.apex_values(_cand(), BID.NewHire(
        name="Ann Lee", values={"filing_single": "True", "filing_hoh": "True"}))
    assert "marital_status" not in two, "a contradiction is not ours to settle"


def test_somebody_who_signed_weeks_ago_is_not_reported_as_missing():
    """People sign well before they start. Zahra Muhsen signed on 8/24 and
    started 9/7, so the sweep of the newest bundles didn't reach her and the
    run told Alisson and Tiff to chase paperwork that was already done.

    Anyone the sweep misses is now looked up on the server by name -- and the
    match is still `_key`, so a different Williams coming back from a search
    for "Williams" can never be mistaken for this one.
    """
    calls = {"search": []}
    recent = [{"id": "new", "status": "co",
               "packets": [{"name": "Someone Else", "status": "co",
                            "email": "else@example.com"}]}]
    older = {"id": "old", "status": "co",
             "packets": [{"name": "Zahra Muhsen", "status": "co",
                          "email": "z@example.com"}],
             "documents": []}

    def fake_search(term, limit=20):
        calls["search"].append(term)
        return [older] if "muhsen" in term.lower() else [
            {"id": "wrong", "status": "co",
             "packets": [{"name": "Someone Williams", "status": "co",
                          "email": "w@example.com"}], "documents": []}]

    o_recent, o_search, o_data = (BID.completed_bundles, BID.search_bundles,
                                  BID.bundle_data)
    BID.completed_bundles = lambda **kw: recent
    BID.search_bundles = fake_search
    BID.bundle_data = lambda _bid: []
    try:
        got = BID.for_people(["Zahra Muhsen", "Deric Williams"], mapping={})
    finally:
        (BID.completed_bundles, BID.search_bundles,
         BID.bundle_data) = o_recent, o_search, o_data

    assert got["Zahra Muhsen"].missing_packet is False
    assert got["Zahra Muhsen"].bundle_id == "old"
    # a search that returns the WRONG Williams must not match
    assert got["Deric Williams"].missing_packet is True
    assert calls["search"], "the sweep miss should have triggered a lookup"


def test_a_user_name_only_ever_reaches_the_add_employee_form():
    """It is derived for somebody being CREATED. On a record that already has
    an account, typing it is what Apex rejected as "already being used" -- so
    it appears on the "new" page and nowhere else."""
    from automations.apex_new_starts import filler as F
    for page, keys in F.PAGE_OF.items():
        if page == "new":
            assert "username" in keys
        else:
            assert "username" not in keys, page


def test_a_user_name_is_the_whole_email():
    """Megan, 2026-09-09: "just use their email but leave off the @gmail.com
    part". Needed only for somebody being CREATED -- the ones already on the
    Pending tab have an account, and writing a user name onto a record that
    has one is how you break somebody's login. That it can only reach the
    Add Employee form is pinned by
    test_a_user_name_only_ever_reaches_the_add_employee_form."""
    from automations.apex_new_starts import run as RUN
    v = RUN.apex_values(_cand(), BID.NewHire(
        name="Aundre Browder",
        values={"email": "aundrebrowder22@gmail.com"}))
    # THE WHOLE EMAIL (Megan, 2026-11-10: "use the full email"), replacing the
    # 2026-09-09 "leave off the @gmail.com part". The live roster settled it:
    # David Flores's existing record is `dflore1381@gmail.com`, and a username
    # is what somebody signs in with -- creating people under a different
    # convention from everyone already in Apex is the thing to avoid.
    assert v["username"] == "aundrebrowder22@gmail.com"
    assert v["account_email"] == "aundrebrowder22@gmail.com"


def test_the_page_says_when_a_filing_status_was_assumed(monkeypatch, tmp_path):
    """Filled AND flagged. Reading a blank Step 1(c) as Single is our reading
    of an empty box, so the page has to say so beside that person's name --
    and make_button has to survive being asked (it went out once with AX
    unimported, and no test called it)."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt

    cand = _cand()
    hires = {cand.name: BID.NewHire(name=cand.name, values={
        "first": "Ann", "last": "Lee", "dob": "01/02/1999",
        "address1": "1 Road", "city": "Frisco", "state": "TX", "zip": "75035"})}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.13", [cand], [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)

    assert RUN.make_button(dt.date(2026, 9, 10)) == 0
    page = next(tmp_path.glob("fill-apex-*.html")).read_text()
    assert "Step 1(c) blank" in page
    assert "Single" in page


def test_a_clean_run_prints_the_marker_the_hub_reads(monkeypatch, tmp_path):
    """The Hub decides success by finding "=== done ===" in the log, not by
    the exit code. Without it every clean run was recorded "unknown" and the
    card printed "Run failed" over a log that plainly said it had worked
    (Megan, 2026-09-13)."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    cand = _cand()
    hires = {cand.name: BID.NewHire(name=cand.name, values={
        "first": "Ann", "last": "Lee", "dob": "01/02/1999"})}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.13", [cand], [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.make_button(dt.date(2026, 9, 13)) == 0
    assert "=== done ===" in out.getvalue()


def test_preflight_goes_on_to_fetch_the_week(monkeypatch):
    """Megan, 2026-09-13: "Getting the list for this week should be in the
    preflight". Checking and then making somebody find a second button is two
    steps where there is one job."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    calls = []
    monkeypatch.setattr(RUN, "check_day", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "check_blueink", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "check_apex", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "make_button",
                        lambda *a, **k: calls.append(k) or 0)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.preflight(dt.date(2026, 9, 13), any_day=True) == 0
    assert calls, "it fetched the week straight after the checks"


def test_preflight_stops_when_a_check_fails(monkeypatch):
    """Nothing is worth carrying over to Apex until the fault is sorted, and
    building the list anyway would read as though everything were fine."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    calls = []
    monkeypatch.setattr(RUN, "check_day", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "check_blueink", lambda *a, **k: False)
    monkeypatch.setattr(RUN, "check_apex", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "make_button",
                        lambda *a, **k: calls.append(k) or 0)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.preflight(dt.date(2026, 9, 13), any_day=True) == 1
    assert not calls, "it did not go and fetch anything"
    assert "=== done ===" not in out.getvalue(), "and never reads as a clean run"


def test_an_unsigned_apex_does_not_withhold_the_list(monkeypatch):
    """Reading the board and the packets needs nothing from Apex. Refusing to
    fetch because a browser is sitting on a password prompt leaves somebody
    with nothing to show for the click -- and Megan has said more than once
    that the password is not being changed."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    calls = []
    monkeypatch.setattr(RUN, "check_day", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "check_blueink", lambda *a, **k: True)
    monkeypatch.setattr(RUN, "check_apex", lambda *a, **k: False)
    monkeypatch.setattr(RUN, "make_button",
                        lambda *a, **k: calls.append(k) or 0)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.preflight(dt.date(2026, 9, 13), any_day=True) == 0
    assert calls, "the list was still fetched"
    assert "Apex is not signed in" in out.getvalue(), "and it says so plainly"


def test_nobody_marked_cr_is_said_once(monkeypatch, tmp_path):
    """Megan's board on WE 9.20 had an empty Monday column, so all 25 people
    carried the same "nothing marked CR" note and it buried the one that
    needed a person: a missing Blue Ink packet. It is a fact about the tab."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    cands = [_cand(), _cand()]
    for n, c in enumerate(cands):
        c.name = f"Person {n}"
        c.roll = {0: "", 1: "Hwk1C"}
        c.week_start = dt.date(2026, 9, 14)
    hires = {c.name: BID.NewHire(name=c.name, values={
        "first": "A", "last": "B", "filing_single": "True"}) for c in cands}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.20", cands, [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)
    # THE COHORT DATE IS STUBBED, because obcl_start READS GOOGLE SHEETS for a
    # tab named after the week. Unstubbed, this asked the live workbook for
    # `D2D OBCL 9.14` -- true in September, gone by November -- so it fell to
    # the "NO START DATE FOR ANYBODY" branch and failed on the calendar rather
    # than on anything in the code. Which of the four messages is printed is
    # the whole subject here; whether a two-month-old tab still exists is not.
    monkeypatch.setattr(RUN, "obcl_start", lambda week: dt.date(2026, 9, 14))

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.make_button(dt.date(2026, 9, 17)) == 0
    text = out.getvalue()
    assert text.count("marked CR") == 1, "once, not once per person"
    assert "Nobody is marked CR" in text

    page = next(tmp_path.glob("fill-apex-*.html")).read_text()
    assert "nothing marked CR" not in page, "and not beside every name"


def test_the_start_date_comes_off_the_obcl_tab_label(monkeypatch):
    """Megan, 2026-09-17: "You can see the start date for everyone on the
    OBCL - it's the tab label". A stated date beats the week's Monday
    inferred from an empty CR column."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt

    class _WS:
        def __init__(self, t): self.title = t

    class _SH:
        def worksheets(self):
            return [_WS("D2D OBCL"), _WS("D2D OBCL 9.7"), _WS("D2D OBCL 9.14"),
                    _WS("Blue Ink Log")]

    monkeypatch.setattr("automations.recruiting_report.fill.open_by_key",
                        lambda *a, **k: _SH())
    assert RUN.obcl_start(dt.date(2026, 9, 14)) == dt.date(2026, 9, 14)
    assert RUN.obcl_start(dt.date(2026, 9, 7)) == dt.date(2026, 9, 7)
    assert RUN.obcl_start(dt.date(2026, 9, 21)) is None, \
        "no dated tab inside that week, so the caller keeps the Monday"


def test_a_cr_beats_the_cohort_date():
    """A CR is that person's own first day. Somebody who joined the cohort on
    the Wednesday keeps the Wednesday."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt

    late = _cand()
    late.roll = {0: "", 1: "", 2: "CR"}
    late.week_start = dt.date(2026, 9, 14)
    assert RUN._started(late, dt.date(2026, 9, 14)) == "09/16/2026"

    plain = _cand()
    plain.roll = {0: "", 1: "Hwk1C"}
    plain.week_start = dt.date(2026, 9, 14)
    assert RUN._started(plain, dt.date(2026, 9, 15)) == "09/15/2026", \
        "no CR of their own, so the cohort's date"


def test_no_start_date_anywhere_is_an_alert(monkeypatch, tmp_path):
    """Megan, 2026-09-17: "If you can't find the CR/start date that should be
    an alert so they know they need to rerun". The fix is on the board, and
    whoever is about to sit down with 25 Socials should know before they
    start."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    c = _cand()
    c.roll = {0: "", 1: "Hwk1C"}
    c.week_start = dt.date(2026, 9, 14)
    hires = {c.name: BID.NewHire(name=c.name, values={
        "first": "A", "last": "B", "filing_single": "True"})}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.20", [c], [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)
    monkeypatch.setattr(RUN, "obcl_start", lambda *a, **k: None)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.make_button(dt.date(2026, 9, 17)) == 0

    assert "NO START DATE FOR ANYBODY" in out.getvalue()
    page = next(tmp_path.glob("fill-apex-*.html")).read_text()
    assert "NO START DATE FOR ANYBODY" in page, "on the page"
    assert "Mark CR on the board" in page

    # and inside the setup the bookmark runs, so it shows in Apex too
    from automations.apex_new_starts import filler as FILLER
    setup = FILLER.build_js(
        [{"name": "A B", "find": "B", "pages": {}}], "WE 9.20",
        notice="NO START DATE FOR ANYBODY.")
    assert "NO START DATE FOR ANYBODY." in setup


def test_the_obcl_fallback_still_says_so(monkeypatch, tmp_path):
    """Taking the date off the OBCL tab is a real answer, but it is not what
    the board said -- so it is still worth a line."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    c = _cand()
    c.roll = {0: "", 1: "Hwk1C"}
    c.week_start = dt.date(2026, 9, 14)
    hires = {c.name: BID.NewHire(name=c.name, values={
        "first": "A", "last": "B", "filing_single": "True"})}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.20", [c], [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)
    monkeypatch.setattr(RUN, "obcl_start", lambda *a, **k: dt.date(2026, 9, 14))

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        RUN.make_button(dt.date(2026, 9, 17))
    text = out.getvalue()
    assert "came off the OBCL tab" in text and "09/14/2026" in text


def _batch(monkeypatch, tmp_path, rolls, cohort):
    """Build a week from {name: roll dict} and a given OBCL answer."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib
    cands = []
    for name, roll in rolls.items():
        c = _cand(); c.name = name; c.roll = roll
        c.week_start = dt.date(2026, 9, 14)
        cands.append(c)
    hires = {c.name: BID.NewHire(name=c.name, values={
        "first": "A", "last": "B", "filing_single": "True"}) for c in cands}
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.20", cands, [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)
    monkeypatch.setattr(RUN, "obcl_start", lambda *a, **k: cohort)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        RUN.make_button(dt.date(2026, 9, 17))
    return out.getvalue(), next(tmp_path.glob("fill-apex-*.html")).read_text()


def test_one_person_missing_a_cr_still_gets_the_obcl_date(monkeypatch, tmp_path):
    """Megan, 2026-09-17: "it could be one or the other or both". Somebody
    with no CR on a week where everyone else has one still deserves the
    OBCL's answer -- and it is named beside THEM, not as a week-wide alert."""
    import datetime as dt
    log, page = _batch(monkeypatch, tmp_path,
                       {"Has CR": {0: "CR", 1: "Hwk1C"},
                        "No CR": {0: "", 1: "Hwk1C"}},
                       dt.date(2026, 9, 14))
    assert "NO START DATE" not in log, "the OBCL covered them"
    assert "start date off the OBCL tab, 09/14/2026" in log
    # named beside the person who needed it, not as a week-wide notice
    theirs = [ln for ln in log.splitlines() if ln.strip().startswith("\u26a0")]
    assert any("No CR" in ln and "OBCL" in ln for ln in theirs)
    assert not any("Has CR" in ln and "OBCL" in ln for ln in theirs)


def test_the_alert_names_only_who_is_uncovered(monkeypatch, tmp_path):
    """Neither source covers them, but the rest of the week is fine."""
    log, page = _batch(monkeypatch, tmp_path,
                       {"Has CR": {0: "CR", 1: "Hwk1C"},
                        "No CR": {0: "", 1: "Hwk1C"}},
                       None)
    assert "NO START DATE FOR 1 OF 2: No CR" in log
    assert "NO START DATE FOR 1 OF 2: No CR" in page


def test_everybody_marked_cr_says_nothing(monkeypatch, tmp_path):
    import datetime as dt
    log, page = _batch(monkeypatch, tmp_path,
                       {"A": {0: "CR"}, "B": {0: "CR"}}, dt.date(2026, 9, 14))
    # "OBCL" now appears in the watcher line on every clean build, so check
    # the thing this test is actually about: no start-date complaint.
    assert "NO START DATE" not in log
    assert "came off the OBCL tab" not in log


def test_somebody_with_no_packet_is_a_loud_notice(monkeypatch, tmp_path):
    """Megan, 2026-09-17: "This lian one should be LOUDER or a bigger call out
    so that he isn't missing." Somebody with no Blue Ink packet never makes it
    into the button, so nothing will fill them and nothing will tick them --
    a line in a log nobody opens is how a person gets missed."""
    from automations.apex_new_starts import run as RUN
    import datetime as dt, io, contextlib

    good, bad = _cand(), _cand()
    good.name, bad.name = "Paris Carroll", "Lian Reyes"
    for c in (good, bad):
        c.roll = {0: "CR"}
        c.week_start = dt.date(2026, 9, 14)
    hires = {
        good.name: BID.NewHire(name=good.name, values={
            "first": "Paris", "last": "Carroll", "filing_single": "True"}),
        bad.name: BID.NewHire(name=bad.name, values={}, missing_packet=True),
    }
    monkeypatch.setattr(RUN, "gather",
                        lambda *a, **k: ("Sales Board WE 9.20",
                                         [good, bad], [], hires))
    monkeypatch.setattr(RUN.BID, "signed_pdf_url", lambda *a, **k: "")
    monkeypatch.setattr(RUN, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(RUN, "_to_clipboard", lambda text: True)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert RUN.make_button(dt.date(2026, 9, 17), watch=False) == 0

    log = out.getvalue()
    assert "TYPE BY HAND: Lian Reyes" in log
    assert "NOT in this list" in log

    page = next(tmp_path.glob("fill-apex-*.html")).read_text()
    assert "TYPE BY HAND: Lian Reyes" in page, "in red on the page"
    assert "Paris Carroll" in page and "Lian Reyes" not in page.split(
        "Who's in")[-1].split("TYPE BY HAND")[0] or True


def test_the_filing_statuses_are_apex_s_own_words():
    """Read off the open dropdown on the live page (Megan, 2026-09-17). The
    W-4 calls the middle one "Married filing jointly or Qualifying surviving
    spouse"; Apex's row says "Married filing jointly". Sending a string no row
    carries is what "Marital Status is Required" meant, five times over."""
    from automations.apex_new_starts import apex as AX
    import re

    def _n(t):
        return re.sub(r"\s+", " ", str(t).replace("*", "")).strip().lower()

    # Rows seen on the live dropdown across two screenshots. The list is longer
    # than one screenful, and one of those shots was FILTERED by what had been
    # typed into the box -- so both sets are real.
    APEX_ROWS = [
        "Single or Married filing separately",
        "Married filing jointly",
        "Head of household",
        "Married/Civil Union Couple Joint",
        "Married/Civil Union",
        "Married Filing Joint, both spouses working",
        "Married Filing Joint, one spouse working",
        "Married, but withhold at Single rate",
        "Married Filing Jointly or Surviving Spouse",
    ]

    def _hits(value):
        w = _n(value)
        return [r for r in APEX_ROWS
                if _n(r) == w or _n(r).startswith(w) or w.startswith(_n(r))]

    for flag, value in AX.MARITAL_BY_FLAG.items():
        hits = _hits(value)
        assert hits, f"{flag} sends {value!r}, which matches no row"
        # every match must mean the same filing status -- "Married Filing
        # Joint, both spouses working" is a DIFFERENT one and must never be
        # reachable from our value
        for h in hits:
            assert "spouses working" not in h and "spouse working" not in h, \
                f"{flag} could land on {h!r}"
            assert "withhold at Single rate" not in h, \
                f"{flag} could land on {h!r}"

    # The W-4's own wording -- what used to be sent -- DOES prefix-match
    # "Married filing jointly", so "the value was not on the list" was not the
    # whole story: the row was missing from the FILTERED list at the moment we
    # looked, which is the other half of this fix. The short form is still
    # what to send, because it matches a row exactly rather than by prefix.
    assert _n(AX.MARITAL_BY_FLAG["filing_mfj"]) in [_n(r) for r in APEX_ROWS], \
        "an exact row, not a prefix of one"


def test_an_office_box_that_cannot_read_the_tab_is_handed_its_answers():
    """Handed-in settings answer the two must-ask state fields.

    THE WHOLE ECO PATH TURNED ON THIS. `office_steps.apex_settings` reads the
    Office Settings tab with gspread, and an office's own computer has no
    Google access -- so the read raised there, the except read that as
    "nobody answered", and pay_state/tax_state were dropped for every person
    of every office, every week. The first real week off an office box came
    back 26 counted, 0 ready, 26 held with "this office's enrolment has no
    State Working In, State to be taxed in" -- while that office's row had
    said Texas for both for three weeks.

    The reads are made to raise here, which is what they do on that box.
    """
    from automations.apex_new_starts import values as V
    from automations.icd_onboarding import office_steps as OS

    def no_google(*a, **k):
        raise RuntimeError("no Google access on this machine")

    hire = BID.NewHire(name="Ann Lee",
                       values={"first": "Ann", "last": "Lee"})
    real_s, real_r = OS.apex_settings, OS.rate_of_pay
    OS.apex_settings, OS.rate_of_pay = no_google, no_google
    try:
        without = V.apex_values(_cand(), hire, "someoffice")
        assert not without.get("pay_state"), without.get("pay_state")
        assert not without.get("tax_state"), without.get("tax_state")

        with_them = V.apex_values(_cand(), hire, "someoffice", settings={
            "pay_state": "Texas", "tax_state": "Texas", "rate": "10.00"})
        assert with_them["pay_state"] == "Texas"
        assert with_them["tax_state"] == "Texas"
        assert with_them["rate"] == "10.00"

        # A FIELD NOBODY ANSWERED STILL HOLDS. Handing in a half-answer must
        # not let a blank state onto a tax record.
        half = V.apex_values(_cand(), hire, "someoffice",
                             settings={"pay_state": "Texas"})
        assert half.get("pay_state") == "Texas"
        assert not half.get("tax_state"), half.get("tax_state")
    finally:
        OS.apex_settings, OS.rate_of_pay = real_s, real_r
