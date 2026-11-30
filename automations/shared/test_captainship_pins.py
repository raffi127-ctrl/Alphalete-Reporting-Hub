"""NOT_IN_SOURCE — the expected-absence half of the pin list (2026-08-23).

`detect_went_dark` flags a rep with recent history on the tab who is missing
from today's pull. That is right for a rep dropped from a Tableau filter and
wrong for a rep who simply sells nothing that source measures: their blanks
match the source, but the flag re-fires every morning until their last numbers
age out of the ~6-day recent window — holding the report INCOMPLETE and, since
the partial-send rule, holding that captain's draft back from the send.

These pin the two things that make the suppression safe to have at all:

  (a) it is keyed by the FULL report slug, so silencing a rep on a captain's
      NEW INTERNET tab does NOT silence them on his WIRELESS one — where the
      same two reps do fill, and a real disappearance must still page;
  (b) it never touches anybody else's finding, and a map that empties out
      returns {} so the run reads CLEAN instead of INCOMPLETE.

Run:  python -m automations.shared.test_captainship_pins   (or via pytest)
"""
from __future__ import annotations

from automations.shared import captainship_pins as pins


def test_expected_absence_clears_the_finding():
    """Tony's NI tab: both reps hushed, nothing left -> clean, not INCOMPLETE."""
    wd = {"0-30": ["Kobe Cireus", "Melik El Jaiez"],
          "90": ["Melik El Jaiez"]}
    assert pins.drop_expected_absent(wd, "tony") == {}


def test_a_real_finding_on_the_same_tab_survives():
    """Suppressing the known two must not swallow a third rep going dark."""
    wd = {"0-30": ["Kobe Cireus", "Someone Else"]}
    assert pins.drop_expected_absent(wd, "tony") == {"0-30": ["Someone Else"]}


def test_wireless_tab_is_a_different_source():
    """'-wl' is NOT stripped: they fill on the wireless tab, so a dark reading
    there is real and has to keep paging."""
    wd = {"0-30": ["Kobe Cireus"]}
    assert pins.drop_expected_absent(wd, "tony-wl") == wd
    assert pins.absent_ok("tony-wl") == ()


def test_other_captains_are_untouched():
    wd = {"0-30": ["Kobe Cireus"]}
    assert pins.drop_expected_absent(wd, "wayne") == wd


def test_matching_ignores_case_and_spacing():
    """The Tableau spelling of the day can't slip past the list."""
    wd = {"0-30": ["  kobe   cireus "]}
    assert pins.drop_expected_absent(wd, "TONY") == {}


def test_pinned_out_rep_is_never_dark_on_either_tab():
    """Jeremiah Minor (off Sahil 2026-08-21, dropped by the churn views
    2026-09-18): drop_reps removes him from the pull, so his leftover row can
    never fill — that is expected on BOTH of Sahil's tabs, NI and wireless."""
    wd = {"0-30": ["Jeremiah Minor"], "90": ["Jeremiah Minor"]}
    assert pins.drop_expected_absent(wd, "sahil") == {}
    assert pins.drop_expected_absent(wd, "sahil-wl") == {}


def test_pinned_out_rep_does_not_hush_a_real_finding():
    wd = {"0-30": ["Jeremiah Minor", "Brian Tran"]}
    assert pins.drop_expected_absent(wd, "sahil") == {"0-30": ["Brian Tran"]}
    # and the pin is scoped to Sahil — elsewhere the name still pages
    assert pins.drop_expected_absent({"0-30": ["Jeremiah Minor"]}, "tony")         == {"0-30": ["Jeremiah Minor"]}


def test_not_in_source_is_not_not_on_team():
    """The two lists must stay separate: these reps ARE on Tony's captainship,
    so their numbers must still reach every other tab of his."""
    # 2026-11-30: Jay Turnage is the one real Tony pin (off, doing Spectrum).
    assert pins.names_for("tony") == ("Jay Turnage",)
    assert not pins.is_pinned("tony", "Kobe Cireus")


def _main() -> int:
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("  ok   " + name)
            except AssertionError as e:
                fails += 1
                print("  FAIL " + name + ": " + str(e))
    print(("FAILED " + str(fails)) if fails else "all green")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(_main())


def test_any_team_adoption_follows_the_rep_wherever_tableau_files_him():
    """Miguel Zaragoza (Starr, 2026-11-05): adopted from ANY team until
    SmartCircle puts him on Starr's — Unassigned, another captain, anything."""
    for team in ("Unassigned", "Tony's Team", "", "Starr's Team"):
        assert pins.route_team(team, "Miguel Zaragoza") == "Starr's Team"
    assert pins.route_team("Unassigned", "miguel  zaragoza carranza") == "Starr's Team"
    assert pins.adopted_from("Starr's Team", "Miguel Zaragoza") == pins.ANY_TEAM


def test_any_team_adoption_leaves_everyone_else_alone():
    assert pins.route_team("Unassigned", "Juan Botero-Berrio") == "Unassigned"
    assert pins.route_team("Wayne's Team", "Juan Botero-Berrio") == "Wayne's Team"


def test_alex_touati_back_on_tony_and_jay_turnage_off():
    """2026-11-30 (Tony/Eve): Alex Touati back to Tony from any team, off Pat;
    Jay Turnage off Tony (doing Spectrum)."""
    for team in ("Tony's Team", "Pat's Team", "Unassigned"):
        assert pins.route_team(team, "Alex Touati") == "Tony's Team"
    assert "Alex Touati" in pins.NOT_ON_TEAM["Pat"]
    assert "Jay Turnage" in pins.NOT_ON_TEAM["Tony"]
