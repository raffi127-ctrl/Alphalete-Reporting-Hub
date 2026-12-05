"""Sale transfers, against a synthetic form and a synthetic tab.

Run: python -m automations.alphalete_sales_board.test_sale_transfers
"""
from __future__ import annotations

import datetime as dt

from automations.alphalete_sales_board import sale_transfers as T

# cols:      1   2   3        4      5      6        7      8     9     10    11
HEAD_DAY = ["", "", "", "WED", "", "", "", "", "", "", ""]
HEAD_SUB = ["", "", "Rep", "Apps", "Int", "Int Up", "DTV", "NL", "EN", "Cx", "Roll Call"]
WED = dt.date(2026, 9, 16)
FORM_HEAD = ["Timestamp",
             "Your Name ﻿﻿(That's getting the sale transferred to)",
             "Name that the Sale is under", "Date of Sale", "Type of Product Sold",
             "Customers Name", "Cx's Number", "SPM #",
             "Activation Date you Scheduled on Sara+", "Notes",
             "Quantity for each Product  ", "Status"]


def _grid(rows):
    return [HEAD_DAY, [""] * 11, HEAD_SUB] + rows + [["", "", "TOTALS"] + [""] * 8]


def _row(name, intr="", up="", dtv="", nl=""):
    return ["", "", name, "", intr, up, dtv, nl, "", "", ""]


def _form(*rows):
    return [FORM_HEAD] + [["9/17/2026 3:55:04", to, frm, date, prod, cx, "", spm, "", notes, "", ""]
                          for to, frm, date, prod, cx, spm, notes in rows]


def _todo(form, day=WED, done=None):
    return T.select(T.read_form(form), day, done or {})


def _cells(ups):
    return {u["range"]: u["values"][0][0] for u in ups}


def test_moves_only_the_form_sale():
    form = _form(("Ana Griffin", "Pranish Shrestha", "9/16/2026", "New Internet",
                  "Terry", "272214275", ""))
    todo, notes, late = _todo(form)
    grid = _grid([_row("Ana Griffin", intr="1"), _row("Pranish Shrestha", intr="3")])
    ups, moved, pn = T.plan(grid, WED, todo)
    # Pranish keeps his own 2; Ana gets the one.
    assert _cells(ups) == {"E4": "2", "E5": "2"}, (_cells(ups), pn)
    assert len(moved) == 1


def test_bonus_and_test_rows_ignored():
    form = _form(("$20 bonus", "Ana Griffin", "9/16/2026", "New Internet", "a", "1", ""),
                 ("owners pay", "Ana Griffin", "9/16/2026", "New Internet", "b", "2", ""),
                 ("owners pay / This new int is Rupinder Singh's actually", "X Y",
                  "9/16/2026", "New Internet", "c", "3", ""),
                 ("Rafael Hidalgo (TEST)", "JD Mascorro", "9/16/2026", "DTV", "d", "4", ""))
    todo, notes, late = _todo(form)
    assert todo == [] and notes == [] and late == [], (todo, notes)


def test_split_with_a_new_start_moves_nothing():
    head = FORM_HEAD + ["Is this sales transfer of splitting of commission "
                        "with new Start or leader training? "]
    row = ["12/3/2026 20:46:41", "Jordan sullivan", "Leo Buholtz", "9/16/2026",
           "Spectrum - INT", "Lizzbeth", "", "1000792712084011", "", "",
           "New Int - 1", ""]
    split = row + ["Splitting 50% of commission with New start / Trainer"]
    transfer = row[:5] + ["Other cx"] + row[6:] + [
        "Sales Transfer - 100% of commission transferred over"]
    todo, notes, late = _todo([head, split, transfer])
    assert [t["row"] for t in todo] == [3] and notes == [] and late == [], (todo, notes)


def test_only_the_closed_day_late_rows_listed():
    form = _form(("Ana Griffin", "Pranish Shrestha", "9/15/2026", "New Internet", "a", "1", ""),
                 ("Ana Griffin", "Pranish Shrestha", "9/17/2026", "New Internet", "b", "2", ""))
    todo, notes, late = _todo(form)
    assert todo == [] and [t["date_raw"] for t in late] == ["9/15/2026"]


def test_late_form_sent_after_close_is_a_catch_up():
    # MJ Malhas 9/25: 9/23's sales sent in 9/24 19:23, after 9/23's last
    # closing slot (9/24 08:00) -> moved on the 9/23 block by the 9/24 run.
    form = _form(("Amjad Malhas", "Hayden Wilson", "9/16/2026", "New Internet", "a", "1", ""))
    form[1][0] = "9/17/2026 19:23:26"
    todo, notes, late = _todo(form, day=WED + dt.timedelta(days=1))
    assert todo == [] and len(late) == 1 and late[0]["catchup"], late
    assert late[0]["metrics"] == {"Int": 1}
    grid = _grid([_row("Amjad Malhas"), _row("Hayden Wilson", intr="6")])
    ups, moved, pn = T.plan(grid, late[0]["date"], late)
    # Hayden keeps his own 5.
    assert _cells(ups) == {"E4": "1", "E5": "5"}, (_cells(ups), pn)


def test_late_form_sent_before_close_is_not_moved_again():
    # Ana Griffin 9/23: sent in 21:54 the same night -> the closing run on
    # Lucy 1 already moved it; a later run must not move it a second time.
    form = _form(("Ana Griffin", "JD Mascorro", "9/16/2026", "New Internet", "a", "1", ""))
    form[1][0] = "9/16/2026 21:54:38"
    todo, notes, late = _todo(form, day=WED + dt.timedelta(days=1))
    assert todo == [] and len(late) == 1 and not late[0]["catchup"], late


def test_catch_up_stops_after_seven_days():
    form = _form(("Ana Griffin", "Pranish Shrestha", "9/8/2026", "New Internet", "a", "1", ""))
    todo, notes, late = _todo(form)
    assert late == []


def test_quantity_answer_wins():
    ticked = {"Int": 1, "Int Up": 1, "DTV": 1, "NL": 1}
    assert T.quantities("New Int – 3 | Upg – 2 | DTV – 1 | NL – 1", ticked)         == ({"Int": 3, "Int Up": 2, "DTV": 1, "NL": 1}, "")
    assert T.quantities("New Int 1 gig - 2, 2 phones", {"Int": 1, "NL": 1})         == ({"Int": 2, "NL": 2}, "")
    assert T.quantities("3", {"Int": 1}) == ({"Int": 3}, "")
    # No dash/comma between products: the numbers split them.
    assert T.quantities("New int 1 dtv 1", {"Int": 1, "DTV": 1}) == ({"Int": 1, "DTV": 1}, "")
    assert T.quantities("1 new int 2 dtv", {"Int": 1, "DTV": 1}) == ({"Int": 1, "DTV": 2}, "")
    assert T.quantities("Int - 2 DTV - 1 NL - 3", {"Int": 1, "DTV": 1, "NL": 1}) == ({"Int": 2, "DTV": 1, "NL": 3}, "")
    assert T.quantities("int 1 gig 1 dtv 1", {"Int": 1, "DTV": 1}) == ({"Int": 1, "DTV": 1}, "")


def test_watches_and_tablets_move_nothing():
    # The sweep keeps wearables/tablets off the board, so the form must too
    # (Milandi <- Ana Griffin 11/12, row 279: board had 4 NL, form said 6).
    assert T.quantities("NL-4 NL wearable -2 ", {"NL": 1}) == ({"NL": 4}, "")
    assert T.quantities("NL - 3 | 2 watches", {"NL": 1}) == ({"NL": 3}, "")
    assert T.quantities("Int - 1, tablet 1", {"Int": 1, "NL": 1}) == ({"Int": 1}, "")


def test_a_move_into_last_week_syncs_the_new_tab():
    import datetime as dt
    mon = dt.date(2026, 11, 16)
    assert T.moved_into_closed_week([{"date": dt.date(2026, 11, 12)}], today=mon)
    assert T.moved_into_closed_week([{"date": dt.date(2026, 11, 15)}], today=dt.date(2026, 11, 18))
    assert not T.moved_into_closed_week([{"date": dt.date(2026, 11, 16)}], today=mon)
    assert not T.moved_into_closed_week([], today=mon)


def test_quantity_answer_unreadable_or_off_moves_nothing():
    assert T.quantities("3", {"Int": 1, "DTV": 1})[1]          # which one?
    assert T.quantities("New Int - 2", {"Int": 1, "DTV": 1})[1]  # DTV missing
    assert T.quantities("lots of internet", {"Int": 1})[1]      # no number
    # A ticked product given as 0 is covered, just not moved.
    assert T.quantities("Int - 2 | DTV - 0", {"Int": 1, "DTV": 1}) == ({"Int": 2}, "")


def test_quantity_column_on_the_form_moves_that_many():
    form = _form(("Ana Griffin", "Pranish Shrestha", "9/16/2026", "New Internet",
                  "Terry", "1", ""))
    form[1][10] = "New Int - 2"
    todo, notes, late = _todo(form)
    grid = _grid([_row("Ana Griffin"), _row("Pranish Shrestha", intr="3")])
    ups, moved, pn = T.plan(grid, WED, todo)
    assert _cells(ups) == {"E4": "2", "E5": "1"}, (_cells(ups), pn)


def test_which_notes_page_a_person():
    assert T.needs_person("row 176 Bas <- Paris (New Internet): TO not on the board -- x")
    assert T.needs_person("form row 9: quantity 'lots' does not say which product -- not moved")
    assert not T.needs_person("[sandbox] row 5 A <- B (DTV): NOT moved -- y")
    assert not T.needs_person("form row 7: same sale as an earlier row (a, b, c) -- counted once")
    assert not T.needs_person("no Tuesday block on this tab -- nothing moved")


def test_lines_from_notes_and_multi_product():
    m, unknown = T.products("New Internet, DTV, New Line", "It was 1 internet 1 DTV 4 Lines")
    assert m == {"Int": 1, "DTV": 1, "NL": 4} and not unknown, m
    assert T.products("New Internet, New Line", "Fiber 1 gig and 2 ported lines")[0] == \
        {"Int": 1, "NL": 2}
    assert T.products("New Internet, Other", "")[1] == ["other"]


def test_from_short_moves_nothing():
    form = _form(("Ana Griffin", "Pranish Shrestha", "9/16/2026", "New Internet, New Line",
                  "a", "1", "3 lines"))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Ana Griffin"), _row("Pranish Shrestha", intr="1", nl="2")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert ups == [] and moved == [] and "NOT moved" in notes[0], notes


def test_from_off_that_day_is_plus_only():
    form = _form(("Ana Griffin", "Rhea Mckee", "9/16/2026", "New Internet", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Ana Griffin", intr="5"), _row("Rhea McKee", intr="x")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert _cells(ups) == {"E4": "6"}, (_cells(ups), notes)


def test_manager_login_is_plus_only():
    form = _form(("Ana Griffin", "JD Mascorro", "9/16/2026", "New Internet", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Ana Griffin")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert _cells(ups) == {"E4": "1"}, (_cells(ups), notes)


def test_to_with_status_is_left_alone():
    form = _form(("Kenneth Guzman", "Anthony Marchetti", "9/16/2026", "Upgrade", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Kenneth Guzman", intr="T"), _row("Anthony Marchetti", up="1")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert ups == [] and "roll-call" in notes[0], notes


def test_to_with_x_is_written_over():
    # Eve 9/27 (Amjad Malhas <- Hayden Wilson): an X on TO's day is cleared
    # and the sale goes in; FROM still loses it.
    form = _form(("Amjad Malhas", "Hayden Wilson", "9/16/2026", "New Internet", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Amjad Malhas", up="x"), _row("Hayden Wilson", intr="3")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert _cells(ups) == {"E4": "1", "F4": "", "E5": "2"}, (_cells(ups), notes)
    assert len(moved) == 1 and "wrote over" in notes[0], notes
    assert not T.needs_person(notes[0]), notes      # handled, nobody paged


def test_to_x_not_cleared_when_the_move_fails():
    form = _form(("Amjad Malhas", "Hayden Wilson", "9/16/2026", "New Internet", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Amjad Malhas", intr="X"), _row("Hayden Wilson")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert ups == [] and moved == [] and "NOT moved" in notes[0], notes


def test_duplicate_submission_counted_once_and_state_skips():
    row = ("Ana Griffin", "Pranish Shrestha", "9/16/2026", "New Internet", "a", "1", "")
    todo, notes, _l = _todo(_form(row, row))
    assert len(todo) == 1 and "counted once" in notes[0]
    todo2, _n, _l = _todo(_form(row), done={todo[0]["key"]: "2026-09-17"})
    assert todo2 == []


def test_unknown_name_not_guessed():
    form = _form(("Andres", "Pranish Shrestha", "9/16/2026", "New Internet", "a", "1", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Andres Lopez"), _row("Andres Ruiz"), _row("Pranish Shrestha", intr="1")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert ups == [] and moved == [], notes


def test_misspelled_name_is_read():
    form = _form(("Rupinder Singh", "Pranish shresta", "9/16/2026", "New Internet", "a", "1", ""),
                 ("Kenneth guzman", "kelvinton scar bough", "9/16/2026", "Upgrade", "b", "2", ""))
    todo, _n, _l = _todo(form)
    grid = _grid([_row("Rupinder Singh (Wk 3)"), _row("Pranish Shrestha", intr="1"),
                  _row("Kenneth Guzman"), _row("Kelvinton ( BO ) Scarbough", up="1")])
    ups, moved, notes = T.plan(grid, WED, todo)
    assert _cells(ups) == {"E4": "1", "E5": "", "F6": "1", "F7": ""}, (_cells(ups), notes)


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print("ok -- %d tests" % n)



# BYOD = new lines (Eve 2026-10-09, form row 198: 'Other' + "BYOD - 6").
def _fm(product, qty=""):
    return T.form_metrics({"product": product, "notes": "", "qty": qty})


def test_other_with_byod_quantity_is_new_lines():
    assert _fm("Other", "BYOD - 4") == ({"NL": 4}, "")


def test_byod_ticked_is_a_new_line():
    assert _fm("BYOD") == ({"NL": 1}, "")


def test_other_beside_a_product_adds_what_the_quantity_names():
    assert _fm("New Internet, Other", "Int - 1 | BYOD - 2") == ({"Int": 1, "NL": 2}, "")


def test_other_alone_is_still_left_for_a_person():
    assert not _fm("Other")[0]
    assert not _fm("Other", "4")[0]


def test_campaign_prefix_is_not_a_product():
    assert T.products("Spectrum - INT", "") == ({"Int": 1}, [])
    assert T.products("AT&T - Internet", "") == ({"Int": 1}, [])
    assert T.products("Spectrum - INT, Spectrum - TV", "") == ({"Int": 1, "DTV": 1}, [])


def test_quantity_without_number_is_one_for_internet_not_lines():
    assert T.quantities("New internet", {"Int": 1}) == ({"Int": 1}, "")
    assert T.quantities("new lines", {"NL": 1})[1] != ""
