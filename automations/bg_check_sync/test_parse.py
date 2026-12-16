from automations.bg_check_sync import parse



def test_unperformable_is_not_hidden_by_another_search_passing():
    """Sterling mails one result per search; a pass must not bury a UP.

    Alisson, 2026-12-16: an identity search that could not be run came
    back UnPerformable while the county criminal passed, and the OBCL
    said "Passed" -- the roll-up kept whichever mail it read last.
    """
    assert parse.RANK[parse.UNPERFORMABLE] > parse.RANK[parse.PASSED]


def test_the_relay_copy_of_the_ranking_agrees():
    """resources/icd-alerts-relay.gs hand-pastes these numbers."""
    import pathlib
    gs = pathlib.Path(parse.__file__).resolve().parents[2] \
        / "resources" / "icd-alerts-relay.gs"
    line = [l for l in gs.read_text(encoding="utf-8").splitlines()
            if "'unperformable'" in l]
    assert line, "no BOARD_STATUS_RANK line in the relay script"
    assert "'unperformable': %d" % parse.RANK[parse.UNPERFORMABLE] in line[0], \
        line[0]
