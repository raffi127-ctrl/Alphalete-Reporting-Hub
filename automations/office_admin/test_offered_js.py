"""The Chrome extension's "Today's offers" reader (extension/office-admin/offered.js)
against both V1 calendar layouts.

Cody Cannon, 2026-11-30: "Nobody marked Yes for Offer Position today yet" on
his calendar (account 21151, his OWN login) while four rows plainly said Offer
Position? = Yes. His layout puts the name, "Phone: ..." and "Email: ..." in ONE
cell, with no First Name / Email header row -- the reader only knew the
call-center layout and skipped every row. "Next week's starts" worked because
that reader never needed the header.

THE PEOPLE HERE ARE INVENTED; the fixtures copy the SHAPE of the screenshot
only. Like test_fdot.py, this proves the reader on markup shaped like the page,
not on a saved copy of the live page.
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("patchright.sync_api")

JS = (Path(__file__).resolve().parents[2] / "extension" / "office-admin" / "offered.js").read_text()

# (first, last, phone, email, showed, offer) -- invented.
PEOPLE = [
    ("Ada", "Fournier", "555-010-0001", "ada.f@example.com", True, "Yes"),
    ("Bruno", "De La Cruz", "555-010-0002", "Bruno.D@example.com", False, ""),
    ("Cora", "Lind", "555-010-0003", "cora@example.com", True, "Yes"),
    ("Dev", "Patel", "555-010-0004", "dev@example.com", True, "No"),
]


def _offer_select(offer: str, with_id: bool) -> str:
    attrs = ' id="sOfferPosition" class="offerPosition"' if with_id else ' name="offer_123"'
    opts = "".join(f"<option{' selected' if o == offer else ''}>{o}</option>" for o in ("", "Yes", "No"))
    return f"<select{attrs}>{opts}</select>"


def _done_by() -> str:
    return ('<select name="doneBy"><option>Sam Interviewer</option>'
            '<option selected>Pat Owner</option></select>')


def owner_row(p, with_id=False, nested=True) -> str:
    """Cody's layout: Time | name+Phone:+Email: cell | Job Board | Set By | Show Up box | ..."""
    first, last, phone, email, showed, offer = p
    icons = ('<table><tr><td><img alt=""></td><td><img alt=""></td></tr></table>'
             if nested else "")
    person = (f'<td><a href="#">{first} {last}</a><br>Phone: <a href="#">{phone}</a><br>'
              f'Email:<br>{email}<br>{icons}</td>')
    show = (f'<input type="radio" {"checked" if showed else ""}> Yes '
            f'<input type="radio" {"" if showed else "checked"}> No<br>')
    if showed:
        show += f"Offer Position? {_offer_select(offer, with_id)} Done By: {_done_by()}"
    else:
        show += f"Done By: {_done_by()}"
    if nested:
        show = f"<table><tr><td>{show}</td></tr></table>"
    return (f"<tr><td>9:00 AM</td>{person}<td>Indeed</td><td>Someone at 11/27 04:48 PM</td>"
            f"<td>{show}</td><td>Jennifer NLR</td><td>Confirmed by Text</td></tr>")


def owner_page(rows_second, rows_first=(), **kw) -> str:
    first = "".join(owner_row(p, **kw) for p in rows_first)
    second = "".join(owner_row(p, **kw) for p in rows_second)
    return (
        "<html><body><div>(Account No: 21151)</div><div>Calendars for 11-30-2026</div>"
        f"<div>FIRST INTERVIEWS</div><table>{first}</table>"
        f"<div>SECOND INTERVIEWS Brought on Board: 0</div><table>{second}</table>"
        "<div>FIRST DAY OF TRAINING</div><table></table>"
        "</body></html>")


def callcenter_page(rows) -> str:
    """The call-center layout the reader was first proved on (Omar/Raf)."""
    head = ("<tr><th>Time</th><th>First Name</th><th>Last Name</th><th>Phone</th>"
            "<th>Email</th><th>Show Up</th><th>Done By</th></tr>")
    body = ""
    for first, last, phone, email, showed, offer in rows:
        sel = _offer_select(offer, True) if showed else ""
        body += (f"<tr><td>9:00 AM</td><td>{first}</td><td>{last}</td><td>{phone}</td>"
                 f"<td>{email}</td><td>{sel}</td><td>{_done_by()}</td></tr>")
    return ("<html><body><div>Office ID: 11280</div>"
            f"<div>SECOND INTERVIEWS</div><table>{head}{body}</table></body></html>")


@pytest.fixture(scope="module")
def page():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser.new_page()
        browser.close()


def read(pg, html):
    # patchright evaluates in an isolated world, where a <script> tag's globals
    # are invisible -- so the reader is loaded inside the same evaluate.
    pg.set_content(html)
    return pg.evaluate("async () => {" + JS + """
        try { return {ok: true, people: await LucyOffered.read()}; }
        catch (e) { return {ok: false, error: e.message}; }
    }""")


def names(got):
    assert got["ok"], got
    return [(p["first_name"], p["last_name"]) for p in got["people"]]


# ------------------------------------------------------- Cody's layout (11/30)

@pytest.mark.parametrize("with_id", [False, True])
@pytest.mark.parametrize("nested", [False, True])
def test_owner_layout_finds_the_yes_rows(page, with_id, nested):
    got = read(page, owner_page(PEOPLE, with_id=with_id, nested=nested))
    assert names(got) == [("Ada", "Fournier"), ("Cora", "Lind")]
    ada = got["people"][0]
    assert ada["email"] == "ada.f@example.com"
    assert ada["phone"] == "5550100001"


def test_owner_layout_skips_first_interviews(page):
    first_round = [("Eli", "Moss", "555-010-0005", "eli@example.com", True, "Yes")]
    got = read(page, owner_page(PEOPLE, rows_first=first_round))
    assert ("Eli", "Moss") not in names(got)


def test_done_by_is_not_read_as_the_offer(page):
    """The Done By dropdown sits in the same cell; only the one after
    "Offer Position?" counts."""
    got = read(page, owner_page([("Ada", "Fournier", "555-010-0001", "a@example.com", True, "No")]))
    assert names(got) == []


def test_nobody_offered_yet_is_still_an_empty_list(page):
    got = read(page, owner_page([PEOPLE[1]]))
    assert got == {"ok": True, "people": []}


# ------------------------------------------------- call-center layout unchanged

def test_callcenter_layout_still_reads(page):
    got = read(page, callcenter_page(PEOPLE))
    assert names(got) == [("Ada", "Fournier"), ("Cora", "Lind")]
    assert got["people"][1]["email"] == "cora@example.com"


# ------------------------------------------------- never a quiet "nobody"

def test_a_yes_with_no_readable_name_is_an_error(page):
    html = ("<html><body><div>SECOND INTERVIEWS</div><table><tr><td>9:00 AM</td>"
            f"<td>someone</td><td>Offer Position? {_offer_select('Yes', True)}</td></tr>"
            "</table></body></html>")
    got = read(page, html)
    assert not got["ok"] and "couldn't read" in got["error"]


def test_offer_words_without_a_dropdown_is_an_error(page):
    html = ("<html><body><div>SECOND INTERVIEWS</div><table><tr><td>9:00 AM</td>"
            "<td>Offer Position? <input type='text' value='Yes'></td></tr></table></body></html>")
    got = read(page, html)
    assert not got["ok"] and "dropdown" in got["error"]
