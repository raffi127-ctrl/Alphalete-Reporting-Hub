"""calendar_walk: the step language and its guards (no browser)."""
from automations.second_round_report import calendar_walk as W


def test_steps_parse_in_order():
    st = W.parse("goto p=601 ;; fill [name=fname] => {first};;check #directCalendar ;; dump entry ;; ")
    assert [s["verb"] for s in st] == ["goto", "fill", "check", "dump"]
    assert st[1]["arg"] == "[name=fname] => {first}"


def test_an_unknown_step_stops_before_anything_runs():
    try:
        W.parse("goto p=601 ;; submit form")
    except ValueError as e:
        assert "submit" in str(e)
    else:
        raise AssertionError("an unknown verb parsed")


def test_placeholders_come_from_the_dummy_and_never_go_in_blank():
    who = {"first": "Test", "last": "Dummy", "phone": "2145550101", "email": "t@example.com"}
    assert W.fill_in("[name=fname] => {first} {last}", who) == "[name=fname] => Test Dummy"
    try:
        W.fill_in("#txtPhone => {phone}", {"first": "Test"})
    except W.WalkStop as e:
        assert "phone" in str(e)
    else:
        raise AssertionError("typed a blank placeholder")
    assert W.fill_in("click #btnSearch", {}) == "click #btnSearch"       # no placeholder, no identity needed
    # any other key on the tab works the same way, and a missing one stops the walk too
    assert W.fill_in("#ePhone => {phone_nico}", {"phone_nico": "2145550102"}) == "#ePhone => 2145550102"
    try:
        W.fill_in("#ePhone => {phone_nobody}", who)
    except W.WalkStop as e:
        assert "phone_nobody" in str(e)
    else:
        raise AssertionError("typed a placeholder that is not on the tab")


def test_split_needs_every_part():
    assert W.split_arg("Dummy || select.doneBy || Carlos Hidalgo", "||", 3) == ["Dummy", "select.doneBy", "Carlos Hidalgo"]
    assert W.split_arg("#jb => Other", "=>", 2) == ["#jb", "Other"]
    assert W.split_arg("#notes =>", "=>", 2) == ["#notes", ""]            # an empty VALUE is allowed
    for bad in ("Dummy || select", "|| select || x"):
        try:
            W.split_arg(bad, "||", 3)
        except W.WalkStop:
            pass
        else:
            raise AssertionError("accepted %r" % bad)


def test_it_acts_in_the_allowed_office_only():
    rows = W.run("goto p=601", "11580", log=lambda *_: None)             # Carlos's live office: refused, no session opened
    assert len(rows) == 1 and rows[0][2] == "STOP" and "11580" in rows[0][3]
    assert W.ALLOWED_OFFICES == {"23536"}


def test_every_changing_verb_is_office_checked():
    assert {"fill", "select", "check", "uncheck", "click", "rowclick", "rowselect", "rowcheck"} == W.CHANGING
    assert W.CHANGING < W.VERBS


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
