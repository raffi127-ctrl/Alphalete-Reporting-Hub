

# ---------------------------------------------------------------- the state
# rescued off the W-4, 2026-12-18. Seven of Raf's 12/14 week were refused by
# Apex for "no value for: state" on packets that all said Texas -- the I-9's
# state SELECT was left blank and the state written freehand in the W-4's
# city/state/ZIP box. Real boxes, spellings copied exactly.

class _Hire:
    def __init__(self, vals):
        self.values = dict(vals)


def _ask(box, w4_last, *, zip_="76227", last="Arreola", city="Aubrey"):
    from automations.apex_new_starts import values as V
    return V._state_from_w4(_Hire({"w4_city_state_zip": box,
                                   "w4_last": w4_last}),
                            {"zip": zip_, "last": last, "city": city})


def test_the_state_is_read_however_it_was_written():
    real = [
        ("Aubrey, Tx, 76227", "Arreola", "76227", "Arreola", "Aubrey", "TX"),
        ("Garland Tx  75043", "Martinez", "75043", "Martinez", "Garland", "TX"),
        ("Plano TX. 75074", "Gabriel", "75074", "Gabriel", "Plano", "TX"),
        ("Wylie TX 75098", "Mickles", "75098", "Mickles", "Wylie", "TX"),
        # The state glued onto the I-9's city box. Taking the city away took
        # the state with it until the second pass was added.
        ("Allen tx 75002", "Whirley", "75002", "Whirley", "Allen tx", "TX"),
        ("Rowlett texas 75088", "Campos", "75088", "Campos", "Rowlett",
         "TEXAS"),
    ]
    for box, w4l, zp, last, city, want in real:
        got = _ask(box, w4l, zip_=zp, last=last, city=city)
        assert got == want, "%s: %r -> %r, wanted %r" % (last, box, got, want)


def test_a_state_is_never_taken_off_somebody_elses_line():
    # THE GUARDS ARE THE WHOLE POINT. This form carries the EMPLOYER's address
    # too; a state read off the wrong box lands on a tax record where nobody
    # would ever see it was wrong. Each of these must come back empty, which
    # holds the person back and names them, exactly as before the rescue.
    assert _ask("Aubrey, Tx, 76227", "Arreola", zip_="75001") == ""
    assert _ask("Aubrey, Tx, 76227", "Smith") == ""
    assert _ask("Aubrey, Tx, 76227", "Arreola", zip_="") == ""
    assert _ask("Aubrey, Tx, 76227", "") == ""
    assert _ask("", "Arreola") == ""
    assert _ask("Aubrey, 76227", "Arreola") == ""


def test_a_city_named_after_a_state_is_not_read_as_one():
    assert _ask("Kansas City MO 64106", "Doe", zip_="64106", last="Doe",
                city="Kansas City") == "MO"
    assert _ask("Washington DC 20001", "Doe", zip_="20001", last="Doe",
                city="Washington") == "DC"
    assert _ask("Buffalo New York 14201", "Doe", zip_="14201", last="Doe",
                city="Buffalo") == "NEW YORK"


def test_a_box_with_no_zip_proves_itself_on_the_city():
    # Some write only "Dallas tx" in that box. With no ZIP to check, the city
    # is the only other thing on the line, so that must match instead -- the
    # box still has to agree with something the I-9 already said.
    assert _ask("Dallas tx", "Kamara", zip_="75212", last="Kamara",
                city="Dallas") == "TX"
    assert _ask("Dallas tx", "Kamara", zip_="75212", last="Kamara",
                city="Houston") == ""
    assert _ask("Dallas", "Kamara", zip_="75212", last="Kamara",
                city="Dallas") == ""


def test_the_zip_settles_a_state_nobody_wrote():
    from automations.apex_new_starts import values as V
    assert V._state_from_zip("75077") == "TX"      # Lewisville
    assert V._state_from_zip("75165") == "TX"      # Waxahachie
    assert V._state_from_zip("88510") == "TX"      # El Paso, in the 885xx block
    # Outside the ranges this table is sure of it says nothing, which holds
    # the person exactly as a missing state does today.
    assert V._state_from_zip("30301") == ""
    assert V._state_from_zip("88999") == ""
    assert V._state_from_zip("9999") == ""
    assert V._state_from_zip("") == ""
    assert V._state_from_zip(None) == ""
