"""The orientation table -> Campaign / Classroom.

Location is NOT in that list: it is the city a rep works, typed by a
person, and the table's "Where?" is the room a sitting runs in
(Megan, 2026-12-14).
"""
from automations.icd_onboarding import orientation as O


def test_one_spelling_for_one_sitting():
    """The office writes "12:30"; AppStream may write "12:30 PM". Two
    spellings of one sitting would join nothing."""
    assert O.normal_time("12:30 PM") == "12:30"
    assert O.normal_time(" 12:30 ") == "12:30"
    assert O.normal_time("1:00pm") == "1:00"
    assert O.normal_time("9:05 a.m.") == "9:05"


def test_a_cell_that_is_not_a_time_is_not_guessed_at():
    for junk in ("", "TOTAL", "New Starts Booked", None, "lunch"):
        assert O.normal_time(junk) == ""


def test_the_dropdowns_own_spelling():
    """The table writes ATT; `shared.campaign.says_spectrum` and the strict
    dropdown want AT&T."""
    assert O.campaign_word("ATT") == "AT&T"
    assert O.campaign_word("AT&T") == "AT&T"
    assert O.campaign_word("Spectrum") == "Spectrum"
    assert O.campaign_word("Charter") == "Spectrum"


def test_an_unreadable_teaching_cell_is_not_a_campaign():
    """Blank beats a guess: Campaign decides which boxes a row even has."""
    for junk in ("", "?", "TBD", None):
        assert O.campaign_word(junk) == ""


def test_the_campaign_word_feeds_says_spectrum():
    """Pinned end to end -- a spelling this module emits that
    `shared.campaign` cannot read would silently keep the AT&T ten."""
    from automations.shared import campaign as C
    assert C.says_spectrum(O.campaign_word("Spectrum")) is True
    assert C.says_spectrum(O.campaign_word("ATT")) is False


def test_algemar_goes_in_as_al():
    """The Classroom dropdown is strict (Megan, 2026-12-07)."""
    assert O.classroom_word("Algemar") == "Al"
    assert O.classroom_word("algemar") == "Al"
    assert O.classroom_word("JD") == "JD"
    assert O.classroom_word("jd") == "JD"


def test_a_leader_nobody_has_listed_still_lands():
    """A new leader must reach the board rather than be dropped; somebody
    can fix one spelling, nobody can fix a missing row."""
    assert O.classroom_word("Keisha") == "Keisha"


def test_teaching_is_per_slot_not_per_leader():
    """Megan: "they all teach both campaigns" -- two leaders on 12:30 are
    both teaching whatever 12:30 teaches."""
    table = [{"time": "12:30", "leader": "Al", "room": "NY", "campaign": "AT&T"},
             {"time": "12:30", "leader": "Willie", "room": "CHI", "campaign": "AT&T"},
             {"time": "1:00", "leader": "JD", "room": "CR", "campaign": "Spectrum"}]
    assert O.campaign_by_time(table) == {"12:30": "AT&T", "1:00": "Spectrum"}


def test_a_slot_whose_rows_disagree_is_left_out():
    """Row order must never decide a campaign. A slot that says two things
    is a table to fix, not a cell to fill."""
    table = [{"time": "12:30", "leader": "Al", "room": "", "campaign": "AT&T"},
             {"time": "12:30", "leader": "Willie", "room": "", "campaign": "Spectrum"}]
    assert O.campaign_by_time(table) == {}


def test_the_split_is_even_and_in_list_order():
    """Megan accepted "first half to the first leader listed" (2026-12-07)
    because anyone can re-pick from the dropdown."""
    seats = [{"leader": "Bas", "room": "LV"}, {"leader": "Drew", "room": "DEN"}]
    got = O.split_evenly(["a", "b", "c", "d"], seats)
    assert [got[n]["leader"] for n in "abcd"] == ["Bas", "Bas", "Drew", "Drew"]


def test_an_odd_split_still_seats_everybody():
    seats = [{"leader": "Bas"}, {"leader": "Drew"}, {"leader": "Al"}]
    got = O.split_evenly(["a", "b", "c", "d", "e"], seats)
    assert len(got) == 5
    assert set(s["leader"] for s in got.values()) <= {"Bas", "Drew", "Al"}


def test_one_leader_takes_the_whole_sitting():
    got = O.split_evenly(["a", "b", "c"], [{"leader": "JD", "room": "CR"}])
    assert all(v["leader"] == "JD" for v in got.values())


def test_a_sitting_nobody_runs_seats_nobody():
    assert O.split_evenly(["a", "b"], []) == {}


# --- plan_for ---------------------------------------------------------------

from automations.icd_onboarding import board as B      # noqa: E402

TABLE = [{"time": "12:30", "leader": "Al", "room": "New York", "campaign": "AT&T"},
         {"time": "1:00", "leader": "JD", "room": "Conference Room",
          "campaign": "Spectrum"}]


def test_a_row_with_no_scheduled_time_is_left_alone():
    """No time is no answer. Taking the nearest sitting would write a
    confident wrong campaign into the column that decides which boxes a row
    even has."""
    rows = [{"Name": "C", "Last Name": "Three", B.START_TIME: ""}]
    assert O.plan_for(rows, TABLE) == {}


def test_a_sitting_the_table_does_not_list_is_left_alone():
    rows = [{"Name": "A", "Last Name": "One", B.START_TIME: "9:00"}]
    assert O.plan_for(rows, TABLE) == {}


def test_the_campaign_follows_the_sitting():
    rows = [{"Name": "A", "Last Name": "One", B.START_TIME: "12:30"},
            {"Name": "B", "Last Name": "Two", B.START_TIME: "1:00 PM"}]
    got = O.plan_for(rows, TABLE)
    assert got[B.CAMPAIGN] == {"A One": "AT&T", "B Two": "Spectrum"}
    # Location is a CITY somebody types, not the room this table names
    # (Megan, 2026-12-14), so the fill no longer writes it.
    assert B.LOCATION not in got, got


def test_a_cell_somebody_picked_is_never_overwritten():
    """Campaign/Classroom/Location are `board.BY_HAND`: a person's own pick
    always wins and this only ever fills a blank."""
    rows = [{"Name": "D", "Last Name": "Four", B.START_TIME: "12:30",
             B.CAMPAIGN: "Spectrum"}]
    got = O.plan_for(rows, TABLE)
    assert B.CAMPAIGN not in got
    assert got[B.CLASSROOM] == {"D Four": "Al"}


def test_somebody_marked_off_is_not_planned():
    rows = [{"Name": "G", "Last Name": "One", B.START_TIME: "12:30",
             B.TERMINATED_AT: "12/07/2026"}]
    assert O.plan_for(rows, TABLE) == {}


def test_the_three_columns_are_the_by_hand_ones():
    """Pinned: anything this writes goes through `by_hand`'s guard, which
    refuses a column that is not on that list."""
    rows = [{"Name": "A", "Last Name": "One", B.START_TIME: "12:30"}]
    for col in O.plan_for(rows, TABLE):
        assert col in B.BY_HAND, col


def test_a_sitting_with_two_rooms_leaves_the_classroom_for_a_person():
    """Raf's 12:00 is Bas in Las Vegas AND Drew in Denver, so the time cannot
    say which room anybody is in. Dealing the sitting evenly between them put
    all five of Bas's people under Drew and gave Bas twelve he had never met
    (Megan, 2026-12-14). Campaign is still filled: both rooms teach the same
    thing, so there is nothing to guess there."""
    from automations.icd_onboarding import board as B
    table = [{"time": "12:00", "leader": "Bas", "room": "Las Vegas",
              "campaign": "ATT"},
             {"time": "12:00", "leader": "Drew", "room": "Denver",
              "campaign": "ATT"}]
    rows = [{"Name": "Kileigh", "Last Name": "Huskey", B.START_TIME: "12:00 PM"},
            {"Name": "Jalen", "Last Name": "Kyles", B.START_TIME: "12:00 PM"}]
    got = O.plan_for(rows, table)
    assert B.CLASSROOM not in got, got
    assert B.LOCATION not in got, got
    assert got.get(B.CAMPAIGN), got


def test_a_sitting_with_one_room_is_still_filled():
    """Nothing to guess, so the fill stays."""
    from automations.icd_onboarding import board as B
    table = [{"time": "1:00", "leader": "JD", "room": "Conference Room",
              "campaign": "Spectrum"}]
    rows = [{"Name": "Katy", "Last Name": "Gossett", B.START_TIME: "1:00 PM"}]
    got = O.plan_for(rows, table)
    assert got[B.CLASSROOM]["Katy Gossett"] == "JD", got
    assert B.LOCATION not in got, got
