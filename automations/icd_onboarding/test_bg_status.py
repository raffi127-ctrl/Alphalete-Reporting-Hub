"""BG Status: whose check is it, and is it actually finished?

The two questions that can go wrong here both end the same way — a background
check recorded against the wrong person, or a check that has not come back
showing as done on somebody's board and printed sheet.
"""
from __future__ import annotations

import datetime as dt

from automations.icd_onboarding import bg_status as BG
from automations.icd_onboarding import board as B

MONDAY = dt.date(2026, 11, 2)


class Ev:
    def __init__(self, first, last, status):
        self.first, self.last, self.status = first, last, status


def _row(name):
    return {"Name": name.split()[0], "Last Name": " ".join(name.split()[1:])}


# ------------------------------------------------- only a finished check

def test_a_check_still_in_flight_shows_where_it_got_to():
    """Megan, 2026-11-09: "a status could also be Sent but not taken". Somebody
    chasing needs to tell "nobody sent it" from "it is out and we are waiting"
    — those are different jobs for different people."""
    boards = {"raf": [_row("Ada Fournier")]}
    for status in ("Sent", "Taken - Pending", "Review"):
        routed, _ = BG.route([Ev("Ada", "Fournier", status)], boards)
        assert routed == {"raf": {"Ada Fournier": status}}


def test_the_furthest_along_status_wins():
    """The inbox carries every mail in the window, so one person has a Sent
    AND a Passed. The board should say Passed."""
    boards = {"raf": [_row("Ada Fournier")]}
    routed, _ = BG.route([Ev("Ada", "Fournier", "Sent"),
                          Ev("Ada", "Fournier", "Passed")], boards)
    assert routed == {"raf": {"Ada Fournier": "Passed"}}
    routed, _ = BG.route([Ev("Ada", "Fournier", "Passed"),
                          Ev("Ada", "Fournier", "Sent")], boards)
    assert routed == {"raf": {"Ada Fournier": "Passed"}}, "order must not matter"


def test_not_sent_is_left_blank_so_it_still_counts_as_outstanding():
    from automations.icd_onboarding import board as B
    assert B.status_rank("") == 0 and B.status_rank(B.NOT_SENT) == 0


def test_a_status_never_goes_backwards():
    """A late Sent email must not pull somebody back from Passed."""
    from automations.icd_onboarding import board as B
    assert B.status_rank("Passed") > B.status_rank("Sent")
    assert B.status_rank("Sent") > B.status_rank("")


def test_every_finished_outcome_ticks_not_just_a_pass():
    """The box means 'there is an answer', not 'they passed' — a Failed check
    is just as finished, and leaving it blank would keep chasing somebody."""
    boards = {"raf": [_row("Ada Fournier")]}
    for status in BG.DONE_STATUSES:
        routed, _ = BG.route([Ev("Ada", "Fournier", status)], boards)
        assert routed == {"raf": {"Ada Fournier": status}}


def test_it_never_invents_a_pass():
    """bg_check_sync's compliance rule, which this inherits by reusing its
    parser rather than reading the mail itself."""
    import inspect
    from automations.bg_check_sync import parse
    assert "Score PASS" in inspect.getsource(parse)


# -------------------------------------------------- whose check is it

def test_a_result_goes_to_the_one_board_the_person_is_on():
    boards = {"raf": [_row("Ada Fournier")], "omar": [_row("Bruno Castell")]}
    routed, amb = BG.route([Ev("Bruno", "Castell", "Passed")], boards)
    assert routed == {"omar": {"Bruno Castell": "Passed"}}
    assert amb == []


def test_somebody_on_two_boards_is_ticked_on_NEITHER():
    """A check recorded against the wrong person at the wrong office is worse
    than one a human has to place."""
    boards = {"raf": [_row("Ada Fournier")], "omar": [_row("Ada Fournier")]}
    routed, amb = BG.route([Ev("Ada", "Fournier", "Passed")], boards)
    assert routed == {}
    assert amb and amb[0]["offices"] == ["omar", "raf"]


def test_a_result_for_nobody_on_any_board_is_dropped_quietly():
    """The inbox carries every ICD's mail, including weeks we are not looking
    at."""
    routed, amb = BG.route([Ev("Someone", "Else", "Passed")],
                           {"raf": [_row("Ada Fournier")]})
    assert routed == {} and amb == []


def test_names_match_past_spelling():
    boards = {"raf": [_row("Esme Vance Hale")]}
    routed, _ = BG.route([Ev("Esmé", "Vance-Hale", "Passed")], boards)
    assert routed == {"raf": {"Esmé Vance-Hale": "Passed"}}


# ------------------------------------------------------------ the inbox

def test_it_reads_the_icds_own_inbox_not_the_reporting_one():
    """Sterling results are kept out of the reporting inbox on purpose, and
    there is an alarm watching for them arriving there."""
    assert BG.INBOX == "lucysterlingreports@gmail.com"
    assert "raffi127" not in BG.INBOX


def test_a_run_is_dry_by_default():
    import inspect
    assert inspect.signature(BG.run).parameters["dry_run"].default is True


# ------------------------------------- routing by who forwarded it

class FwdEv(Ev):
    def __init__(self, first, last, status, forwarded_to=""):
        super().__init__(first, last, status)
        self.forwarded_to = forwarded_to


def test_the_forwarding_address_says_whose_check_it_is():
    """Megan, 2026-11-09: "we're able to tell which office the BG is for based
    on the email forwarding it?" — better than the name, which two offices can
    share."""
    boards = {"raf": [_row("Ada Fournier")], "omar": [_row("Ada Fournier")]}
    routed, amb = BG.route([FwdEv("Ada", "Fournier", "Passed", "omar@x.com")],
                           boards, {"omar@x.com": "omar"})
    assert routed == {"omar": {"Ada Fournier": "Passed"}}
    assert amb == [], "the address settled it; no ambiguity left"


def test_an_unknown_address_falls_back_to_the_board():
    boards = {"raf": [_row("Ada Fournier")]}
    routed, _ = BG.route([FwdEv("Ada", "Fournier", "Passed", "stranger@x.com")],
                         boards, {"omar@x.com": "omar"})
    assert routed == {"raf": {"Ada Fournier": "Passed"}}


def test_with_no_address_and_two_boards_it_still_refuses_to_guess():
    boards = {"raf": [_row("Ada Fournier")], "omar": [_row("Ada Fournier")]}
    routed, amb = BG.route([FwdEv("Ada", "Fournier", "Passed", "")], boards, {})
    assert routed == {} and amb


def test_the_address_map_comes_from_the_RESULTS_tab_not_the_codes_one():
    """sterling_forward runs TWO forwards to two inboxes — codes to the
    reporting inbox, results to lucysterlingreports. An office can have done
    one and not the other, so reading the codes tab would claim a results
    forward that does not exist."""
    import inspect
    from automations.icd_alerts import code_answer as CA
    src = inspect.getsource(BG.office_by_address)
    assert "STERLING_RESULTS" in src
    assert "STERLING_MAIL_TAB" not in src
    assert CA.SERVICES[CA.STERLING_RESULTS]["tab"] == "Sterling Results Mail"


def test_the_results_inbox_matches_the_one_the_installer_sets_up():
    from automations.icd_alerts import sterling_forward as SF
    assert BG.INBOX == SF.RESULTS_INBOX


# ---------------------------------- every week the extension spans, not one

def test_the_weeks_it_reads_go_back_and_one_forward():
    """Megan, 2026-11-24: the extension has previous, current and coming
    weeks, and statuses should fill in as they come.

    IT USED TO BE ONE WEEK, which was the bug: thirty days of Sterling mail
    matched against a single week's board, so a result for somebody on last
    week's tab had no row and was quietly not ticked -- the late check being
    exactly the one somebody is waiting on.
    """
    import datetime as _dt
    from automations.icd_onboarding import bg_status as BGS
    weeks = BGS.weeks_to_read(_dt.date(2026, 11, 24))
    assert len(weeks) == BGS.WEEKS_BACK + BGS.WEEKS_FORWARD + 1
    assert weeks == sorted(weeks), "oldest first"
    # every one is a Sunday, like the Week of column
    assert all(w.weekday() == 6 for w in weeks), weeks
    # this week is in there, and so is the next one
    assert _dt.date(2026, 11, 22) in weeks
    assert _dt.date(2026, 11, 29) in weeks


def test_a_window_long_enough_for_a_check_to_come_back():
    """A check can sit "Sent" for a fortnight, and the person started weeks
    before that. One or two weeks back would re-open the same gap."""
    from automations.icd_onboarding import bg_status as BGS
    assert BGS.WEEKS_BACK >= 4


def test_a_result_is_filed_on_the_week_the_person_is_on(monkeypatch):
    """Not on the week the run was centred on."""
    import datetime as _dt
    from automations.icd_onboarding import bg_status as BGS
    from automations.icd_onboarding import board as _B
    from automations.icd_onboarding import fillers as _F
    from automations.icd_onboarding import sheet as _S

    last_week = _dt.date(2026, 11, 15)
    head = ["Week of", "Name", "Last Name", "BG Status"]

    class _WS:
        def __init__(self, week):
            self.week = week

        def get_all_values(self):
            if self.week != last_week:
                return [head]
            return [head, [_B.week_label(last_week), "Ada", "Lovelace", ""]]

    monkeypatch.setattr(_S, "board_for",
                        lambda key, week=None, create=False: _WS(week))
    monkeypatch.setattr(_F, "workbook_for", lambda key: "BOOK")
    monkeypatch.setattr(BGS, "office_by_address", lambda: {})

    class _Ev:
        first = "Ada"
        last = "Lovelace"
        status = "Passed"
        forwarded_to = ""
    monkeypatch.setattr(BGS, "events",
                        lambda since_days=30, verbose=False: [_Ev()])

    seen = []

    def fake_apply(book, week, source, verdicts, **kw):
        seen.append((week, dict(verdicts)))
        return len(verdicts)
    monkeypatch.setattr(_F, "apply", fake_apply)

    BGS.run(_dt.date(2026, 11, 24), offices=["raf"], dry_run=False,
            log=lambda *a: None)
    assert [w for w, _ in seen] == [last_week], seen
    assert seen[0][1] == {"Ada Lovelace": {"BG Status": "Passed"}}


# ---------------------------------------------------------------------------
# A SURNAME IS NOT ONE WORD (2026-12-10)
#
# People on a live board showed a blank background check while a finished
# result sat in the inbox under a longer legal name. Exact first+last folding
# cannot bridge that, and nothing was alerting on it: a result that matches
# nobody is silently held.
#
# Invented names below. This repository is public, so no real person's name
# goes in a fixture -- these only have to carry the SHAPES that broke it: a
# compound surname, a generation suffix, and two people who share a surname.
# ---------------------------------------------------------------------------

def test_a_longer_legal_surname_still_finds_the_person():
    """The source files the legal name; the board carries the short form."""
    rows = [{"Name": "Rosa", "Last Name": "Marek"},
            {"Name": "Ivo", "Last Name": "Trent"},
            {"Name": "Nadia", "Last Name": "Okonjo"}]
    idx = B.row_index(rows)
    assert B.row_at(idx, rows, "Rosa Marek Delgado")["Last Name"] == "Marek"
    assert B.row_at(idx, rows, "Ivo Trent Halvorsen")["Last Name"] == "Trent"
    assert B.row_at(idx, rows, "Nadia Bekele-Okonjo")["Last Name"] == "Okonjo"


def test_a_suffix_on_the_board_still_finds_the_person():
    """The board said "Quinn Ashford Ii"; the source said "Quinn Ashford"."""
    rows = [{"Name": "Quinn", "Last Name": "Ashford Ii"}]
    idx = B.row_index(rows)
    assert B.row_at(idx, rows, "Quinn Ashford") is not None


def test_a_name_that_reaches_two_rows_is_matched_to_neither():
    """The rule that keeps this safe.

    A background check filed against the wrong person is worse than one that
    waits for somebody to place it, so an ambiguous name is held, not guessed.
    """
    rows = [{"Name": "Rosa", "Last Name": "Marek"},
            {"Name": "Rosa", "Last Name": "Delgado"}]
    idx = B.row_index(rows)
    assert B.row_at(idx, rows, "Rosa Marek Delgado") is None


def test_a_different_person_sharing_a_surname_is_not_a_match():
    rows = [{"Name": "Rosa", "Last Name": "Marek"}]
    idx = B.row_index(rows)
    assert B.row_at(idx, rows, "Tomas Marek") is None
    assert B.row_at(idx, rows, "Lena Marek") is None


# ---------------------------------------------------------------------------
# A FILLED STATUS IS NOT A FINISHED ONE (2026-12-10)
#
# Megan: people who were owner submitted still showed a pending OwnerVille
# check. OwnerVille gates Owner Submit on its own check, so those rows had
# certainly moved on -- the board simply never looked again, because the
# reader skips anybody whose columns are all non-empty and "Taken - Pending"
# is non-empty. The cell froze on the least informative value it would hold.
# ---------------------------------------------------------------------------

def test_a_pending_check_is_never_treated_as_an_answer():
    assert B.status_settled("Taken - Pending", "OV BG Status") is False
    assert B.status_settled("Review", "OV BG Status") is False
    assert B.status_settled("Complete", "OV BG Status") is False
    # Below the terminal three on purpose: a Score PASS after adjudication
    # still wins, so this one can still move.
    assert B.status_settled("Score FAIL", "OV BG Status") is False


def test_a_terminal_check_is_not_asked_about_again():
    assert B.status_settled("Passed", "OV BG Status") is True
    assert B.status_settled("Unperformable", "OV BG Status") is True
    assert B.status_settled("", "OV BG Status") is False


def test_the_other_ranked_columns_settle_at_their_own_top():
    assert B.status_settled(B.NO_SHOW, B.SHOWED_UP) is False
    assert B.status_settled("11/16/2026", B.SHOWED_UP) is True
    assert B.status_settled(B.UID_RQ, B.UID_REQUEST) is False
    assert B.status_settled("12/01/2026", B.UID_REQUEST) is True


def test_a_plain_tick_column_still_counts_as_done_when_filled():
    """Only STATUS columns advance; a dated tick is finished when written."""
    assert "Digi Docs" not in B.STATUS_STEPS


def test_text_the_scale_does_not_know_is_left_alone():
    """Only a status we can rank is ever called unsettled.

    Otherwise a cell holding junk would be re-asked about on every run for
    ever, which is the budget this skip rule exists to protect.
    """
    assert B.status_settled("x", "OV BG Status") is True
    assert B.status_settled("11/22/2026", "OV BG Status") is True
