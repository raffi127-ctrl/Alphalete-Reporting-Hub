"""The board steps an office's own computer does for itself.

    python -m pytest automations/icd_onboarding/test_eco_steps.py -q
"""
import datetime as dt
import inspect

import pytest

from automations.icd_onboarding import eco_steps as ES

MON = dt.date(2026, 11, 22)


def _account(monkeypatch, phones=(), emails=(), token=True):
    from automations.second_round_contacts import contacts as K
    monkeypatch.setattr(ES, "reception_account", lambda key: "recep@example.com")
    monkeypatch.setattr(K, "has_token", lambda a: token)
    monkeypatch.setattr(K, "token_file", lambda a: "tok.json")
    monkeypatch.setattr(K, "service", lambda a: object())
    monkeypatch.setattr(K, "existing_index",
                        lambda svc: ({p: "x" for p in phones},
                                     {e: "x" for e in emails}))


def _board(monkeypatch, rows):
    monkeypatch.setattr(ES.F, "rows_anywhere", lambda key, week, log=print: rows)
    got = {}

    def fake_apply(key, week, source, verdicts, *, dry_run=True, log=print):
        got.update(verdicts)
        return len(verdicts)
    monkeypatch.setattr(ES.F, "apply_anywhere", fake_apply)
    return got


def test_the_step_reaches_the_board_the_way_that_works_on_both_machines():
    """`rows_anywhere` / `apply_anywhere` are the pair that choose gspread on a
    Lucy and the RELAY on an office machine. The step body knows no difference,
    which is the only reason one implementation is correct in both places."""
    src = inspect.getsource(ES.contacts)
    assert "rows_anywhere" in src and "apply_anywhere" in src
    assert "board_for" not in src and "open_board" not in src, \
        "an office Mac has no Google access at all"


def test_the_hub_runner_delegates_rather_than_keeping_a_second_copy():
    """A Hub copy and an office copy of the same step would drift, and the one
    that drifted would be the one nobody was reading."""
    from automations.icd_onboarding import run as R
    src = inspect.getsource(R.from_contacts)
    assert "eco_steps" in src
    assert "existing_index" not in src, "the body belongs in eco_steps"


def test_no_token_is_a_skip_that_ticks_nothing(monkeypatch):
    """A box without the token is not broken; it is not the one that does this
    job. Nothing is ticked on the way past, so a skipped pass can never read
    as 'nobody has been contacted'.

    IT RAISES RATHER THAN RETURNING 0 -- the whole point of `StepNotHere`:
    from the Hub a zero is indistinguishable from a week where nobody has
    signed anything, and the prover printed exactly that as "ok 0 cell(s)".
    This asserted the old `return 0` contract and stayed green because
    `unittest discover` cannot collect this module.
    """
    _account(monkeypatch, token=False)
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "(555) 010-0100", "Contact Added": ""}])
    with pytest.raises(ES.StepNotHere) as e:
        ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert "no Google Contacts token" in str(e.value)
    assert got == {}


def test_no_reception_account_ticks_nothing(monkeypatch):
    # Also a StepNotHere and not a zero -- see the test above.
    monkeypatch.setattr(ES, "reception_account", lambda key: "")
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "L"}])
    with pytest.raises(ES.StepNotHere) as e:
        ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert "no reception account" in str(e.value)
    assert got == {}


def test_a_read_that_throws_is_unread_not_an_empty_account(monkeypatch):
    """AND IT RAISES, rather than logging the reason and answering 0.

    On a Lucy that log sits on the machine somebody is reading; on an office's
    own Mac it does not, and the Hub only ever sees the step's answer. A
    swallowed read error came back as "contacts ok -- 0 cell(s)", exactly like
    a week with nothing left to tick, which is how this sat unexplained on
    Raf's box on 2026-12-07.
    """
    from automations.second_round_contacts import contacts as K
    _account(monkeypatch)
    monkeypatch.setattr(K, "existing_index",
                        lambda svc: (_ for _ in ()).throw(RuntimeError("502")))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "L",
                                "Phone": "(555) 010-0100", "Contact Added": ""}])
    said = []
    with pytest.raises(RuntimeError) as e:
        ES.contacts("raf", MON, dry_run=True,
                    log=lambda *a: said.append(" ".join(map(str, a))))
    assert "could not read" in str(e.value)
    assert "502" in str(e.value), "the reason travels with it, not just a type"
    assert not isinstance(e.value, ES.StepNotHere), \
        "this box IS the one that does this job -- it is a fault, not a skip"
    assert got == {}
    assert any("could not read" in s for s in said), said


def test_a_board_with_nobody_on_it_is_a_failed_read_not_a_finished_week(monkeypatch):
    """The week's people are what the seed writes, so an empty read is the
    board read failing.

    The two used to come out the same way: with no rows `want` is empty, so
    the "everybody is already ticked" branch fired and the step answered 0 --
    identical to a finished week. On an office Mac the board is read through
    the Apps Script relay, which can answer nothing for reasons that have
    nothing to do with the week, and every one of those reached the Hub as a
    clean zero.
    """
    _account(monkeypatch, phones=("5550100100",))
    got = _board(monkeypatch, [])
    with pytest.raises(RuntimeError) as e:
        ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    said = str(e.value)
    assert "nobody on the week" in said
    assert "11/22/2026" in said, "it names the week it asked for"
    assert not isinstance(e.value, ES.StepNotHere)
    assert got == {}


def test_it_matches_on_the_phone(monkeypatch):
    _account(monkeypatch, phones=("5550100100",))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "(555) 010-0100", "Contact Added": ""}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {"Ada Lovelace": {"Contact Added": True}}


def test_it_falls_back_to_the_email(monkeypatch):
    _account(monkeypatch, emails=("ada@example.com",))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Email": "Ada@Example.com", "Contact Added": ""}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {"Ada Lovelace": {"Contact Added": True}}


def test_it_never_matches_on_the_name(monkeypatch):
    """An applicant types their own name into ApplicantStream, so the two
    sides disagree over Mike/Michael, a middle name or an accent -- and a name
    match that is wrong ticks a step for somebody nobody ever rang."""
    _account(monkeypatch, phones=("5559999999",), emails=("someone@example.com",))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "", "Email": "", "Contact Added": ""}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {}


def test_somebody_already_ticked_is_not_looked_up_again(monkeypatch):
    """A tick never comes off, so once everybody on the week is ticked the
    answer cannot change -- and the read is the WHOLE account, 8,000-odd
    contacts, 29 times a day."""
    _account(monkeypatch, phones=("5550100100",))
    got = _board(monkeypatch, [{"Name": "Done", "Last Name": "Already",
                                "Phone": "(555) 010-0100",
                                "Contact Added": "11/20/2026"}])
    said = []
    assert ES.contacts("raf", MON, dry_run=True,
                       log=lambda *a: said.append(" ".join(map(str, a)))) == 0
    assert got == {}
    assert any("already ticked" in s for s in said), said


def test_somebody_marked_off_the_board_is_left_alone(monkeypatch):
    _account(monkeypatch, phones=("5550100100",))
    got = _board(monkeypatch, [{"Name": "Gone", "Last Name": "Away",
                                "Phone": "(555) 010-0100", "Contact Added": "",
                                ES.B.TERMINATED_AT: "11/21/2026"}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {}


def test_one_step_never_costs_the_others(monkeypatch):
    """An office needing two things done and getting one would look done."""
    def boom(key, week, *, dry_run=True, log=print):
        raise RuntimeError("the account would not open")
    monkeypatch.setattr(ES, "STEPS",
                        (("first", boom),
                         ("second", lambda k, w, *, dry_run=True, log=print: 3)))
    said = []
    assert ES.run_once("raf", MON, log=said.append) == 3
    assert any("would not open" in s for s in said), said


def test_the_offices_are_this_machines_own(monkeypatch):
    from automations.icd_alerts import config as C
    monkeypatch.setattr(C, "enrollments",
                        lambda: [{"office_key": "jamis"},
                                 {"office_key": "jamis10"}])
    assert ES.offices() == ["jamis"]


def test_every_step_takes_the_same_four_things():
    """`run_once` and the CLI both call them the same way; a step with its own
    signature would fail only when it was its turn."""
    for name, fn in ES.STEPS:
        sig = inspect.signature(fn)
        assert list(sig.parameters)[:2] == ["office_key", "week_start"], name
        assert "dry_run" in sig.parameters and "log" in sig.parameters, name


def test_the_cli_is_dry_until_told_otherwise(monkeypatch):
    """Every new report runs --dry-run until the output is confirmed."""
    seen = {}
    monkeypatch.setattr(ES, "STEPS", (("contacts", lambda k, w, *, dry_run=True,
                                       log=print: seen.setdefault("dry", dry_run) and 0),))
    monkeypatch.setattr(ES, "offices", lambda: ["raf"])
    ES.main(["--week", "2026-11-22"])
    assert seen["dry"] is True


# --------------------------------- the one step that ACTS, 2026-11-24

def test_owner_submit_is_last_in_the_pass():
    """`ownerville` runs before it so the press works off what OwnerVille says
    this minute, not an hour-old board."""
    names = [n for n, _ in ES.STEPS]
    assert names.index("ownerville") < names.index("owner_submit")
    assert names[-2:] == ["owner_submit", "no_shows"], names


def test_no_office_is_armed_to_press():
    """The confirm box attests a criminal background check was reviewed AND
    PASSED, and there is no unsubmit. Alphalete keeps the switch it has had
    since 2026-09-22; everybody else is named one at a time, and nobody is."""
    from automations.obcl_ov_sweep import config as OVC
    assert OVC.OWNER_SUBMIT_LIVE_OFFICES == frozenset()
    assert OVC.owner_submit_live("omar") is False
    assert OVC.owner_submit_live("raf") is True


def test_the_gate_fails_closed_for_an_unknown_office():
    """The mistake it guards against is unfixable, so the default is no."""
    from automations.obcl_ov_sweep import config as OVC
    for key in ("someone", "SOMEONE", " someone ", "jamis10"):
        assert OVC.owner_submit_live(key) is False, key


def test_the_press_asks_the_gate_per_office():
    """Not the module constant: inheriting September's switch would have armed
    forty offices at once."""
    import inspect
    from automations.icd_onboarding import presses as P
    src = inspect.getsource(P.press_owner_submit)
    assert "owner_submit_live(office_key)" in src
    assert "live_gate=OVC.OWNER_SUBMIT_LIVE," not in src


def test_the_press_body_is_not_copied_into_eco_steps():
    """It is shared with the Hub side and its session is already routed, so a
    copy here would just be a second place for the press to live."""
    import ast
    import inspect
    # THE CODE, NOT THE PROSE -- and the docstring stripped by AST, not by
    # `getsource().replace(getdoc())`. getdoc DEDENTS, so that replace never
    # matches the raw source and the prose stays in: my first two attempts
    # both failed on this function's own docstring, which names the very
    # mechanics it is explaining are NOT here. test_fillers' invariant warns
    # about exactly this and I walked into it anyway.
    fn = ast.parse(inspect.getsource(ES.owner_submit).lstrip()).body[0]
    body = fn.body[1:] if isinstance(
        getattr(fn.body[0], "value", None), ast.Constant) else fn.body
    code = "\n".join(ast.unparse(n) for n in body)
    assert "press_owner_submit" in code
    for mechanic in ("session_anywhere", "submit_one", "candidates("):
        assert mechanic not in code, mechanic


def test_nothing_on_an_office_machine_imports_the_sweeps_runner():
    """`obcl_ov_sweep/run.py` imports gspread. Three separate reaches for
    `PROFILE_DIR` -- a PATH -- dragged it in before the constant moved to
    `config`; the shipped-closure test caught each one."""
    import ast
    import pathlib
    root = pathlib.Path(__file__).resolve().parent
    for name in ("eco_steps.py", "presses.py", "sessions.py"):
        tree = ast.parse((root / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and \
                    node.module == "automations.obcl_ov_sweep.run":
                raise AssertionError("%s:%d imports the sweep's runner"
                                     % (name, node.lineno))


class _FakeMe:
    """Just enough People API to answer `people/me`."""
    def __init__(self, email):
        self._email = email

    def people(self):
        return self

    def get(self, **kw):
        return self

    def execute(self):
        return {"emailAddresses": [{"value": self._email}]}


def test_a_token_minted_under_the_wrong_sign_in_is_a_fault_not_a_zero(monkeypatch):
    """`has_token` only says a file with that NAME is on the disk, and the
    name is made from the address we meant. What is inside it is whichever
    Google account somebody picked in the chooser at that Mac.

    Get that wrong and nothing fails: the read succeeds against the wrong
    account and every person on the week matches nobody, so the step answers
    a clean zero -- which on Raf's office would have taken Contact Added from
    97% of the week to none of it.
    """
    from automations.second_round_contacts import contacts as K
    _account(monkeypatch, phones=("5550100100",))
    monkeypatch.setattr(K, "service", lambda a: _FakeMe("rafseco@gmail.com"))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "(555) 010-0100",
                                "Contact Added": ""}])
    with pytest.raises(RuntimeError) as e:
        ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    said = str(e.value)
    assert "rafseco@gmail.com" in said and "recep@example.com" in said, \
        "it names BOTH accounts -- the one in hand and the one wanted"
    assert got == {}, "nothing is ticked off the wrong account"


def test_the_right_sign_in_goes_straight_through(monkeypatch):
    from automations.second_round_contacts import contacts as K
    _account(monkeypatch, phones=("5550100100",))
    monkeypatch.setattr(K, "service", lambda a: _FakeMe("RECEP@Example.com"))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "(555) 010-0100",
                                "Contact Added": ""}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {"Ada Lovelace": {"Contact Added": True}}, \
        "the comparison is case-blind -- Google hands the address back as typed"


def test_an_account_that_will_not_say_who_it_is_is_not_blocked(monkeypatch):
    """A People API that answers nothing for `people/me` is not evidence of
    the wrong account, and refusing the step on it would turn one more silent
    zero into a step that never runs."""
    from automations.second_round_contacts import contacts as K
    _account(monkeypatch, phones=("5550100100",))
    monkeypatch.setattr(K, "service", lambda a: object())
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "Lovelace",
                                "Phone": "(555) 010-0100",
                                "Contact Added": ""}])
    ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert got == {"Ada Lovelace": {"Contact Added": True}}


def test_an_account_with_nothing_in_it_is_a_failed_read(monkeypatch):
    """The reception book is where the second-round sync puts every applicant
    it rings; Alphalete's holds 16,000-odd. A People call that answers "no
    connections" and does not raise looked somewhere else."""
    _account(monkeypatch)                       # no phones, no emails
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "L",
                                "Phone": "(555) 010-0100",
                                "Email": "ada@example.com",
                                "Contact Added": ""}])
    with pytest.raises(RuntimeError) as e:
        ES.contacts("raf", MON, dry_run=True, log=lambda *a: None)
    assert "no contacts at all" in str(e.value)
    assert got == {}


def test_a_whole_week_matching_nobody_is_reported_with_its_numbers(monkeypatch):
    """A person who really is not in the book is a true zero and must stay
    one -- unread and not-done are the same blank cell here. But the numbers
    that tell a real zero from a broken read were only ever printed on the
    office's own Mac, so they travel with the answer instead of replacing it.
    """
    _account(monkeypatch, phones=("5559999999",), emails=("nobody@example.com",))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "L",
                                "Phone": "(555) 010-0100",
                                "Email": "ada@example.com",
                                "Contact Added": ""}])
    ES.NOTES.clear()
    assert ES.contacts("raf", MON, dry_run=True, log=lambda *a: None) == 0, \
        "still a zero -- it is the one thing this step is right about"
    said = ES.take_note("contacts")
    assert "none of the 1" in said
    assert "1 contact(s) with a phone" in said, "the account's size travels"
    assert "11/22/2026" in said
    assert ES.take_note("contacts") == "", "a note is read once"
    assert got == {}


def test_nobody_with_a_phone_or_an_email_is_still_a_clean_zero(monkeypatch):
    """With nothing to match on, matching nothing is arithmetic. Raising here
    would fail a week for the one thing the step is right about."""
    _account(monkeypatch, phones=("5559999999",))
    got = _board(monkeypatch, [{"Name": "Ada", "Last Name": "L",
                                "Phone": "", "Email": "",
                                "Contact Added": ""}])
    assert ES.contacts("raf", MON, dry_run=True, log=lambda *a: None) == 0
    assert got == {}


def test_digi_docs_sent_carries_phone_and_email_verify():
    """A bundle cannot go out to a number and an address nobody has
    confirmed, so the send IS the evidence (Megan, 2026-12-07: "phone and
    email verify should also be being checked if digi docs were sent").

    `digi_docs.run` already ticks the two when it adds a Spectrum rep to
    OwnerVille -- but only for Spectrum, and only on the pass that did the
    adding. Everyone else kept two blank cells on a board whose whole job is
    to show what is outstanding.
    """
    rows = [{"Name": "Ada", "Last Name": "Lovelace", "Digi Docs": "12/05/2026",
             ES.B.CAMPAIGN: "Spectrum"},
            {"Name": "Grace", "Last Name": "Hopper", "Digi Docs": "",
             ES.B.CAMPAIGN: "Spectrum"}]
    verdicts = {}
    assert ES.verify_from_digi_docs(rows, verdicts) == 1
    assert verdicts == {"Ada Lovelace": {"Phone Verify": True,
                                         "Email Verify": True}}


def test_a_bundle_recorded_this_pass_counts_too():
    """The two sources disagree by one pass: the bundle this run just
    recorded is in the verdicts and not yet on the board."""
    rows = [{"Name": "Grace", "Last Name": "Hopper", "Digi Docs": "",
             ES.B.CAMPAIGN: "Spectrum"}]
    verdicts = {"Grace Hopper": {"Digi Docs": True}}
    assert ES.verify_from_digi_docs(rows, verdicts) == 1
    assert verdicts["Grace Hopper"]["Phone Verify"] is True
    assert verdicts["Grace Hopper"]["Email Verify"] is True


def test_an_ask_is_not_a_send():
    """A NEEDS:/QUEUED: cell is the step saying it is still waiting."""
    rows = [{"Name": "Ada", "Last Name": "L", "Digi Docs": "QUEUED: today",
             ES.B.CAMPAIGN: "Spectrum"}]
    verdicts = {}
    assert ES.verify_from_digi_docs(rows, verdicts) == 0
    assert verdicts == {}


def test_somebody_marked_off_is_left_alone():
    rows = [{"Name": "Gone", "Last Name": "Away", "Digi Docs": "12/05/2026",
             ES.B.CAMPAIGN: "Spectrum",
             ES.B.TERMINATED_AT: "12/06/2026"}]
    verdicts = {}
    assert ES.verify_from_digi_docs(rows, verdicts) == 0
    assert verdicts == {}


def test_a_real_reading_is_never_overwritten():
    """It only ever fills a blank -- OwnerVille's own answer wins."""
    rows = [{"Name": "Ada", "Last Name": "L", "Digi Docs": "12/05/2026",
             ES.B.CAMPAIGN: "Spectrum"}]
    verdicts = {"Ada L": {"Phone Verify": "12/01/2026"}}
    ES.verify_from_digi_docs(rows, verdicts)
    assert verdicts["Ada L"]["Phone Verify"] == "12/01/2026"
    assert verdicts["Ada L"]["Email Verify"] is True


def test_an_att_row_never_gets_charters_verify_boxes():
    """Phone Verify and Email Verify are Charter's own boxes
    (`shared.campaign.CHARTER_STEPS`): an AT&T rep never does them, and on
    the D2D OBCL the two cells read "doesn't apply".

    NOTHING WRITES THAT NA INTO THE SHEET -- `board._printed_steps` supplies
    it for the printout -- so an unscoped derivation finds a blank cell and
    stamps a date in it. Raf's board is campaign att with a few Charter
    classrooms, so most of his week would have been given two ticks for work
    that is not theirs.
    """
    rows = [{"Name": "Ada", "Last Name": "L", "Digi Docs": "12/05/2026",
             ES.B.CAMPAIGN: "AT&T"}]
    verdicts = {}
    assert ES.verify_from_digi_docs(rows, verdicts) == 0
    assert verdicts == {}


def test_a_blank_campaign_is_left_alone_too():
    """A blank Campaign keeps the AT&T ten (`says_spectrum` answers None), so
    it has no Charter boxes either. Every row on the board before the column
    existed is blank, and none of them should start collecting ticks."""
    rows = [{"Name": "Ada", "Last Name": "L", "Digi Docs": "12/05/2026"}]
    verdicts = {}
    assert ES.verify_from_digi_docs(rows, verdicts) == 0
    assert verdicts == {}


def test_a_name_with_no_row_is_not_guessed_at():
    """Somebody in the verdicts and on no row is on another week. Guessing
    their campaign is exactly how an AT&T rep gets a Charter tick."""
    rows = [{"Name": "Ada", "Last Name": "L", "Digi Docs": "",
             ES.B.CAMPAIGN: "Spectrum"}]
    verdicts = {"Nobody Here": {"Digi Docs": True}}
    assert ES.verify_from_digi_docs(rows, verdicts) == 0
    assert "Phone Verify" not in verdicts["Nobody Here"]


def test_the_two_columns_are_charters_own():
    """Pinned against `shared.campaign`, so a step moving campaigns cannot
    leave this derivation scoping on a stale list."""
    from automations.shared import campaign as C
    for col in ES.VERIFIED_BY_DIGI_DOCS:
        assert col in C.CHARTER_STEPS, col


def test_both_columns_belong_to_the_ownerville_step():
    """No new source and no new permission: `plan` raises if a source writes
    a column it does not own."""
    from automations.icd_onboarding import fillers as F
    owned = set(F.columns_for("ownerville"))
    for col in ES.VERIFIED_BY_DIGI_DOCS:
        assert col in owned, col


# --- a funnel this login cannot open ----------------------------------------

def _seed_src():
    import inspect
    from automations.icd_onboarding import eco_steps as _ES
    return inspect.getsource(_ES.seed)


def test_an_unopenable_funnel_does_not_cost_the_other_funnels():
    """Raf's board was pointed at 11280 + 24226 on 2026-12-07 and 24226 is
    not in the picker of the login on his box. `select_office` raised, the
    exception left the funnel loop, and `people` -- which accumulates across
    funnels and is written only AFTER the loop -- went out of scope with
    11280's whole roster still in it. Every pass failed and the board gained
    nobody, over a funnel that was never readable.

    `sessions` already says "ONE FUNNEL NEVER COSTS THE NEXT"; the seed was
    the one place that did not honour it.
    """
    src = _seed_src()
    assert "OfficeNotAvailable" in src, "the seed must name the access failure"
    assert "unreadable[account]" in src, "it must record the funnel it skipped"
    # The skip has to CONTINUE the loop, not return out of it.
    where = src.index("unreadable[account]")
    assert "continue" in src[where:where + 700], \
        "an unopenable funnel must continue to the next, not end the step"


def test_only_an_access_failure_is_skipped():
    """A picker that never responded at all is transient and the caller's
    retry is the cure, so everything other than OfficeNotAvailable still
    raises -- otherwise a broken page reads as 'that funnel is empty'."""
    src = _seed_src()
    assert 'type(e).__name__ != "OfficeNotAvailable"' in src
    where = src.index('type(e).__name__ != "OfficeNotAvailable"')
    assert "raise" in src[where:where + 120]


def test_every_funnel_unreadable_is_a_failed_read():
    """Skipping one is safe because the others answer. When none did there is
    no answer at all, and seeding from that would say "nobody is due in"
    about a week nobody could look at."""
    src = _seed_src()
    assert "len(unreadable) == len(accounts)" in src
    where = src.index("len(unreadable) == len(accounts)")
    assert "raise RuntimeError" in src[where:where + 200]


def test_a_partial_read_is_said_out_loud_in_the_report():
    """An unreadable funnel is not an empty one: the step's own report has to
    carry it, or a board short a whole funnel's people reads as finished."""
    src = _seed_src()
    assert 'note("seed"' in src


def _full_att_row(name, last):
    """A row with every column the AT&T read fills already answered."""
    row = {"Name": name, "Last Name": last}
    for c in ES.F.columns_for("ownerville"):
        if c not in ES.B.CHARTER_STEPS:
            row[c] = "11/22/2026"
    return row


def test_a_zero_from_ownerville_says_which_pass_did_what(monkeypatch):
    """`wrote: 0` is the only number that reaches the Hub, and it reads the
    same for "everything was already filled" as for "nobody matched the
    roster". Raf's box answered a flat 0 while Digi Docs was 41 short on the
    hand sheet, and the log that tells those apart was on his Mac
    (2026-12-07).
    """
    monkeypatch.setattr(ES, "_ov_program", lambda key: "RES-AT&T")
    _board(monkeypatch, [_full_att_row("Ada", "L"), _full_att_row("Bo", "M")])
    ES.NOTES.clear()
    assert ES.from_ownerville("raf", MON, dry_run=True,
                              log=lambda *a: None) == 0
    said = ES.take_note("ownerville")
    assert "2 AT&T row(s) already full" in said, said
    assert "nothing asked" in said, said


def test_a_board_with_no_spectrum_row_says_charter_was_never_opened(monkeypatch):
    """THE line that explains a whole campaign's worth of blanks. With the
    Campaign column empty every row goes to AT&T, so Charter's View Progress
    is never opened and its seven boxes are never answered for anybody -- and
    the answer used to be an unexplained 0.
    """
    monkeypatch.setattr(ES, "_ov_program", lambda key: "RES-AT&T")
    _board(monkeypatch, [_full_att_row("Ada", "L")])
    ES.NOTES.clear()
    ES.from_ownerville("raf", MON, dry_run=True, log=lambda *a: None)
    said = ES.take_note("ownerville")
    assert "no row says Spectrum" in said, said
    assert "was not read at all" in said, said


def test_the_census_never_changes_what_the_step_answered():
    """A note is a note. `contacts` learned this the hard way -- raising on a
    zero turned a true zero into a failure -- and the rule is the same here.
    """
    src = inspect.getsource(ES.from_ownerville)
    body = src.split("census: List[str] = []", 1)[1]
    for line in body.splitlines():
        if "census.append" in line or 'note("ownerville"' in line:
            assert "wrote" not in line, \
                "the census must not touch the number: %s" % line.strip()
    assert "return wrote" in src


# --- the per-name OwnerVille search, now that it has been measured ----------

def _from_ov_src():
    import inspect
    from automations.icd_onboarding import eco_steps as _ES
    return inspect.getsource(_ES.from_ownerville)


def _missing_branch(code_only=False):
    """The body of `if missing:` -- where the search decision is made.

    `code_only` drops comment-only lines first. Both the 12/06 comment and
    the measurement note under it name `ov_table.lookup_person` in prose, so
    an ordering assertion that scans the raw source finds the COMMENT and not
    the call (it failed that way when this was written).
    """
    src = _from_ov_src()
    body = src[src.index("if missing:"):]
    if code_only:
        body = "\n".join(ln for ln in body.splitlines()
                          if not ln.lstrip().startswith("#"))
    return body


def test_a_complete_read_does_not_pay_for_the_per_name_search():
    """MEASURED, not assumed. The 12/06 change ran the search even on a
    complete read, on purpose, to settle whether it could find somebody the
    bulk read missed. Three runs say no -- 11/15: 7 searched none found;
    12/09 Raf AT&T: 15 in 492s none found; 12/09 Raf Charter: 10 in 336s none
    found -- 0 of 32. `complete` means we hold every row the table claims and
    the search fires the same server-side request, so it can only re-confirm
    an absence.

    What it cost to re-prove hourly: Raf's 12/09 pass was 14m36s with 828s of
    it searching, and the AT&T budget still ran out with 18 names never
    asked, on a step whose clock is 15 minutes.
    """
    body = _missing_branch(code_only=True)
    assert "if complete:" in body, \
        "a complete read must take its own branch rather than search"
    head = body.index("if complete:")
    tail = body.index("else:", head)
    on_complete = body[head:tail]
    assert "lookup_person" not in on_complete, \
        "the complete-read branch must not run the per-name search"
    assert "OVM.remember" in on_complete, \
        "an absence OwnerVille confirmed still goes in the miss list"


def test_a_read_that_fell_short_still_searches():
    """There the missing rows genuinely were not read, so the search is the
    only way to see them -- this is the case the 12/06 change was really
    about, and it keeps its budget and its cooldown."""
    body = _missing_branch(code_only=True)
    after = body[body.index("else:", body.index("if complete:")):]
    for want in ("OVM.fresh", "lookup_person", "budget", "OVM.COOLDOWN_MIN"):
        assert want in after, "the fell-short path lost %s" % want


def test_somebody_who_turned_up_is_forgotten_on_either_path():
    """`OVM.forget` has to run whether or not we searched: on the complete
    path `paired` is the bulk read's own answer, so a name that came back
    since the last pass must stop being treated as absent.

    A FORWARD GUARD, not a regression test -- it passes against the source
    before the complete/short split too (there was no `else:` to nest it in).
    It is here to catch the plausible next edit: tucking `forget` inside the
    fell-short branch, which would strand a returning name in the miss list
    on every complete read.
    """
    body = _missing_branch(code_only=True)
    forget = body.index("OVM.forget")
    # it sits outside the else:, at the `if missing:` body's own indent
    line = body[:forget].rsplit("\n", 1)[-1] + "OVM.forget"
    assert line.startswith("                OVM.forget"), \
        "forget must not be nested inside the fell-short branch (indent was %r)" % line


def test_the_budget_is_still_only_spent_on_a_short_read():
    """A guard against the obvious regression: re-adding an unconditional
    search would put `lookup_person` before the `if complete:` split."""
    body = _missing_branch(code_only=True)
    assert body.index("if complete:") < body.index("lookup_person("), \
        "the search must come after the complete/short decision, never before"


# --- where the OwnerVille programme comes from ------------------------------

def test_the_config_dict_still_wins_over_the_form():
    """An office somebody pinned in code is not overridden by a form answer.
    Alphalete's own campaign lives in that dict."""
    from automations.icd_onboarding import eco_steps as _ES
    src = inspect.getsource(_ES._ov_program)
    assert src.index("OC.office") < src.index("office_steps"), \
        "the config dict must be consulted before the sheet"
    assert "if said.strip():" in src, "a config answer must short-circuit"


def test_an_unreadable_sheet_is_not_an_answer():
    """A Sheets failure must not come back as a campaign, and must not raise
    either: the caller's job is to skip and SAY it skipped. Returning
    something plausible here would read an empty roster instead."""
    from automations.icd_onboarding import eco_steps as _ES
    src = inspect.getsource(_ES._ov_program)
    assert 'return ""' in src.split("except")[-1], \
        "an unreadable sheet has to fall back to no answer"


def test_the_launch_check_asks_the_same_way_the_pass_does():
    """launch_check's own rule: "a check that agrees with itself and
    disagrees with the thing it is checking is worse than no check". It read
    the config dict alone, so an office that had answered the form would
    still have failed its launch check."""
    from automations.icd_onboarding import launch_check as LC
    src = inspect.getsource(LC.check_ov_program)
    assert "_ov_program" in src, \
        "the check must call the resolver, not re-read the config dict"


# ---------------------------------------------------------------------------
# BLUE INK IS NOT ALWAYS THE OFFICE'S (2026-12-10)
#
# The column stopped filling the day Raf's box went live. Every other step
# reads something the office owns; this one reads Alphalete's account, which
# the office box has no login for and should not be given one for. It failed
# there silently, looking like an install somebody forgot.
# ---------------------------------------------------------------------------

def test_the_office_box_refuses_a_blue_ink_account_that_is_not_the_offices():
    from automations.icd_onboarding import fillers as F
    from automations.icd_onboarding import office_steps as OS
    import pytest as _pytest

    assert OS.on_our_blueink_account("raf") is True
    assert OS.on_our_blueink_account("someone_else") is False

    real = F.on_office_machine
    try:
        F.on_office_machine = lambda key="": True
        with _pytest.raises(ES.StepNotHere) as e:
            ES._has_blueink("raf", log=lambda *a: None)
        said = str(e.value).lower()
        # It names the reason, not a missing install.
        assert "alphalete" in said and "hub-side" in said, said
        assert "blueink_setup" not in said, \
            "that instruction would put our account on an ICD's machine"
    finally:
        F.on_office_machine = real
