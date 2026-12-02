"""Reading OwnerVille's View Progress table.

The sweep judges these cells to decide what is done. One of them -- Background
Check -- is also reported verbatim onto the onboarding board, beside Sterling's
answer, so the two can be compared while OwnerVille catches up.
"""
from __future__ import annotations

from automations.obcl_ov_sweep import ov_table as OV


# ------------------------------- what OwnerVille says about the background check

def _cell(text="", html=""):
    return {"text": text, "html": html}


def test_a_green_dated_background_check_reads_as_passed():
    """Megan, 2026-11-11, pointing at Lance Brogdon's row on View Progress:
    "the BGstatus is the BG check column and what it says". His cell is a
    green tick and 11/11/26 10:50 AM."""
    heads = ["Name", "Background Check", "Owner Submit"]
    cells = [_cell("Lance Brogdon"),
             _cell("11/11/26 10:50 AM", "<i class='fa-check'></i>"),
             _cell()]
    assert OV.bg_status_text(heads, cells) == "Passed"


def test_pending_in_ownerville_reads_as_pending():
    heads = ["Name", "Background Check"]
    assert OV.bg_status_text(heads, [_cell("X"), _cell("Pending")]) == "Taken - Pending"


def test_a_red_background_check_is_never_a_pass():
    """Even with a date on it."""
    heads = ["Name", "Background Check"]
    cells = [_cell("X"), _cell("11/11/26", "<span class='badge-error'>")]
    assert OV.bg_status_text(heads, cells) == "Failed"


def test_an_unreadable_header_says_nothing_rather_than_nothing_happened():
    """Unread is never a state. A blank keeps the column empty instead of
    writing a wrong answer onto the board."""
    assert OV.bg_status_text(["Name"], [_cell("X")]) == ""
    assert OV.bg_status_text(["Name", "Background Check"],
                             [_cell("X"), _cell()]) == ""


def test_words_nobody_has_seen_are_passed_through_not_guessed():
    """The board shows an unknown status in its own words and gives it no
    colour. Squeezing it into the nearest familiar one is how a bad result
    comes to look like progress."""
    heads = ["Name", "Background Check"]
    got = OV.bg_status_text(heads, [_cell("X"), _cell("Adverse Action")])
    assert got == "Adverse Action"


def test_it_is_not_sterlings_answer():
    """OwnerVille's cell is its own attestation -- Sterling passing somebody
    does not turn it green, which is why the board carries both columns."""
    import inspect
    src = inspect.getsource(OV.bg_status_text)
    assert "sterling" in src.lower(), "the distinction has to be written down"


# ------------------------------------------- the OBCL's "OV BG Status" column
# Cells exactly as getStatus served them on 2026-12-01 (Megan: "add in a column
# that says 'OV BG Status' because it's not always the same as Sterling").

_GREEN = ('<div class="m-t-2 m-b-2 text-center"> <div class="label label-success">'
          '<i class="fa fa-check"></i>    </div>  <div class="date-font-12"> '
          '11/30/26<br>9:20 AM </div>  </div>')
_PENDING = '<div class="label label-pending">Pending</div>'
_HEADS = ["Name", "Background Check", "Owner Submit"]


def _row(text, html):
    return [_cell("Rep"), _cell(text, html), _cell()]


def test_att_green_with_a_date_is_passed():
    assert OV.ov_bg_word(_HEADS, _row("11/30/26 9:20 AM", _GREEN)) == "Passed"


_CH_HEADS = ["Name", "Background Check", "Upload Documents"]
_UP_BG = ("<div class='label label-success label-document'>Photo</div>"
          "<div class='label label-success label-document'>Background Check</div>")
_UP_NO_BG = ("<div class='label label-success label-document'>Photo</div>"
             "<div class='label label-danger label-document'>Background Check</div>")


def _ch(bg_text, bg_html, up_html):
    return [_cell("Rep"), _cell(bg_text, bg_html),
            _cell("Photo Background Check", up_html)]


def test_charter_green_without_the_report_is_pending_not_passed():
    """Anthony Johnson, 2026-12-01: Charter cell green 11/30 10:02 AM (the
    Started box), Sterling still Sent, no report uploaded. Megan read
    "Passed" as OwnerVille passing him -- it isn't."""
    assert OV.ov_bg_word(_CH_HEADS, _ch("11/30/26 10:02 AM", _GREEN, _UP_NO_BG),
                         charter=True) == "Pending"


def test_charter_green_with_the_report_uploaded_is_passed():
    assert OV.ov_bg_word(_CH_HEADS, _ch("11/30/26 9:20 AM", _GREEN, _UP_BG),
                         charter=True) == "Passed"


def test_charter_never_passed_when_upload_documents_cannot_be_read():
    assert OV.ov_bg_word(_HEADS[:2], _row("11/30/26 9:20 AM", _GREEN)[:2],
                         charter=True) == "Pending"
    assert OV.ov_bg_word(_CH_HEADS, _ch("11/30/26 9:20 AM", _GREEN, ""),
                         charter=True) == "Pending"


def test_charter_not_started_is_na():
    assert OV.ov_bg_word(_CH_HEADS, _ch("", "", _UP_BG), charter=True) == "NA"


def test_att_green_is_passed_whatever_upload_documents_says():
    assert OV.ov_bg_word(_CH_HEADS, _ch("11/30/26 9:20 AM", _GREEN, _UP_NO_BG),
                         charter=False) == "Passed"


# Upload Documents and Owner Submit EXACTLY as getStatus served them for Alayla
# Coleman / Alexis Palma / Anna Yetter on 2026-12-01 -- the ICON INSIDE the
# pill is what the first pill reader missed (every report read "not uploaded",
# 14 owner-submitted Spectrum reps read Pending). Keep the real markup here.
_REAL_UP = ('<div class="m-t-2 m-b-2 text-center"> <div class="label label-success '
            'label-document"> <i class="fa fa-check"></i> Photo </div> </div> '
            '<div class="m-t-2 m-b-2 text-center"> <div class="label label-success '
            'label-document"> <i class="fa fa-check"></i> Background Check </div> '
            '</div>')
_REAL_UP_RED = _REAL_UP.replace('label-success label-document"> <i class="fa fa-check">'
                                '</i> Background Check',
                                'label-danger label-document"> <i class="fa fa-times">'
                                '</i> Background Check')
_OS_ACCEPTED = ('<div class="m-t-2 m-b-2 text-center"> <div class="label label-success">'
                ' <i class="fa fa-check"></i> Accepted </div> </div>')
_OS_APPROVED = ('<div class="m-t-2 m-b-2 text-center"> <div class="label label-success">'
                ' <i class="fa fa-check"></i> Approved </div> <div class="date-font-12">'
                ' 12/01/26 12:00 AM </div> </div>')
_OS_REJECTED = ('<div class="m-t-2 m-b-2 text-center"> <div class="label label-danger">'
                ' <i class="fa fa-ban"></i> Rejected </div> </div>')
_FULL = ["Name", "Background Check", "Upload Documents", "Owner Submit"]


def _full(up_html, os_text="", os_html="", bg_html=_GREEN):
    return [_cell("Rep"), _cell("11/30/26 9:20 AM", bg_html),
            _cell("Photo Background Check", up_html), _cell(os_text, os_html)]


def test_real_pill_with_its_icon_reads_uploaded():
    assert OV.bg_report_uploaded(_FULL, _full(_REAL_UP)) is True
    assert OV.bg_report_uploaded(_FULL, _full(_REAL_UP_RED)) is False


def test_charter_report_uploaded_with_the_real_markup_is_passed():
    assert OV.ov_bg_word(_FULL, _full(_REAL_UP), charter=True) == "Passed"
    assert OV.ov_bg_word(_FULL, _full(_REAL_UP_RED), charter=True) == "Pending"


def test_owner_submitted_in_ownerville_is_passed_whatever_the_bg_cell_says():
    """Megan 2026-12-01: "The ownerville background status can't be pending
    if they've been owner submitted." """
    for text, html in (("Accepted", _OS_ACCEPTED), ("Approved", _OS_APPROVED),
                       ("Review in Progress", '<div class="label label-info">'
                                              'Review in Progress</div>')):
        for charter in (True, False):
            cells = _full(_REAL_UP_RED, text, html, bg_html=_PENDING)
            cells[1] = _cell("Pending", _PENDING)
            assert OV.ov_bg_word(_FULL, cells, charter=charter) == "Passed", text


def test_rejected_is_not_submitted_and_falls_to_the_bg_cell():
    assert OV.ov_bg_word(_FULL, _full(_REAL_UP_RED, "Rejected", _OS_REJECTED),
                         charter=True) == "Pending"
    assert OV.ov_bg_word(_FULL, _full(_REAL_UP, "Rejected", _OS_REJECTED),
                         charter=True) == "Passed"


def test_not_submitted_blank_owner_submit_changes_nothing():
    cells = _full(_REAL_UP_RED)
    cells[1] = _cell("Pending", _PENDING)
    assert OV.ov_bg_word(_FULL, cells, charter=False) == "Pending"


def test_only_the_three_words_for_every_cell_seen():
    seen = [_ch("11/30/26 9:20 AM", _GREEN, _UP_BG),
            _ch("Pending", _PENDING, ""),
            _ch("", "", "")]
    for charter in (True, False):
        assert {OV.ov_bg_word(_CH_HEADS, c, charter=charter) for c in seen} == \
            {"Passed", "Pending", "NA"}


def test_pending_with_or_without_a_date_is_pending():
    assert OV.ov_bg_word(_HEADS, _row("Pending", _PENDING)) == "Pending"
    assert OV.ov_bg_word(
        _HEADS, _row("Pending 11/30/26 9:00 AM",
                     _PENDING + '<div class="date-font-12">11/30/26</div>')
    ) == "Pending"


def test_an_empty_cell_is_na_on_both_programmes():
    """Megan 2026-12-01: "if nothing is there/blank then put 'NA'". (Daniel
    Tubman / Addison Ragosino: Sterling Passed, OwnerVille blank.)"""
    assert OV.ov_bg_word(_HEADS, _row("", "")) == "NA"
    assert OV.ov_bg_word(_HEADS, _row("", ""), charter=True) == "NA"


def test_red_is_failed():
    assert OV.ov_bg_word(
        _HEADS, _row("11/30/26", '<i class="fa fa-times text-red"></i>')) == "Failed"


def test_no_background_check_column_writes_nothing():
    assert OV.ov_bg_word(["Name", "Owner Submit"], [_cell("Rep"), _cell()]) is None
    assert OV.ov_bg_word(_HEADS, [_cell("Rep")]) is None


def test_an_icon_with_no_words_is_no_answer():
    assert OV.ov_bg_word(_HEADS, _row("", '<div class="label label-info"></div>')) is None


# ------------------------------- attestations a hand-sent bundle never got
_AH = ["Name", "Onboarding Documents", "Background Check", "Drug Test", "Service"]
_DONE = _cell("11/30/26 9:20 AM", _GREEN)
_PEND = _cell("Pending", _PENDING)
_EMPTY = _cell("", "")


def test_hand_sent_bundle_with_empty_boxes_is_owed():
    """Daniel Tubman, 11/30: bundle signed, all three empty in OwnerVille."""
    cells = [_cell("Rep"), _DONE, _EMPTY, _EMPTY, _EMPTY]
    assert OV.attest_owed(_AH, cells) == ["background check", "drug test", "service"]


def test_a_pending_bundle_counts_as_out():
    cells = [_cell("Rep"), _PEND, _EMPTY, _EMPTY, _EMPTY]
    assert OV.attest_owed(_AH, cells) == ["background check", "drug test", "service"]


def test_only_the_empty_ones_are_owed():
    """Joseph Garcia: BG ticked (Pending) by hand, drug test + service empty."""
    cells = [_cell("Rep"), _DONE, _PEND, _EMPTY, _EMPTY]
    assert OV.attest_owed(_AH, cells) == ["drug test", "service"]


def test_no_bundle_yet_is_digi_docs_own_job():
    cells = [_cell("Rep"), _EMPTY, _EMPTY, _EMPTY, _EMPTY]
    assert OV.attest_owed(_AH, cells) == []


def test_all_done_owes_nothing_and_a_missing_column_never_guesses():
    assert OV.attest_owed(_AH, [_cell("Rep"), _DONE, _DONE, _DONE, _DONE]) == []
    assert OV.attest_owed(_AH[:4], [_cell("Rep"), _DONE, _EMPTY, _EMPTY]) == []
