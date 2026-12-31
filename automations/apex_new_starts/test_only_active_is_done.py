"""A save Apex ignored must never read as "done".

Alisson, 2026-12-31: she typed every Social, the run said done, and all of
them were still on Pending with no Social. Apex ignores events a script makes,
the save step hears nothing back and calls that saved, and a Status it could
not read counted as finished. This walks one person through a page whose Save
does nothing at all.
"""
from __future__ import annotations

import pytest

from automations.apex_new_starts import filler

pytest.importorskip("patchright.sync_api")

PAGE = """<body>
<a href="/employees/7/edit/employment-record">Employment Record</a>
<a href="/employees/7/edit/user-profile">User Profile</a>
<a href="/employees/7/edit/bank-info">Tax</a>
<button type="button">Save</button>%s
<script>
 document.querySelectorAll('a').forEach(a => a.onclick = e => {
   e.preventDefault(); history.pushState({}, '', a.getAttribute('href')); });
</script></body>"""


@pytest.fixture(scope="module")
def browser():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


def _run(browser, status):
    row = "<div><div>Status</div><div>%s</div></div>" % status if status else ""
    pg = browser.new_page()
    try:
        pg.route("**/*", lambda r: r.fulfill(
            content_type="text/html", body=PAGE % row))
        pg.goto("http://apex.test/employees/7/edit/employment-record")
        # Same waits, twenty times quicker. In evaluate, not in the page:
        # patchright runs the two in separate worlds.
        pg.evaluate("""() => { const real = window.setTimeout;
          window.setTimeout = (f, ms) => real(f, (ms || 0) / 20); }""")
        pg.evaluate(filler.build_js(
            [{"name": "Rosa Capel", "pages": {}}], "WE 1.3")[
                len("javascript:"):])
        # Already looked up once, so the walk starts at the first tab.
        return pg.evaluate("""async () => {
          const said = [];
          localStorage.setItem('apexNewStarts.WE 1.3.ids',
                               '{"rosa capel":"7"}');
          const ok = await window.__ansRunPerson(
              {name: 'Rosa Capel', pages: {}}, t => said.push(t));
          return [ok, said.join(' | '), window.__ansRundown()];
        }""")
    finally:
        pg.close()


@pytest.mark.parametrize("status", ["Pending", ""])
def test_not_active_is_not_done(browser, status):
    ok, said, rundown = _run(browser, status)
    assert "saved" in said, "all three tabs were walked: %s" % said
    assert ok is False, said
    assert "NOT in yet (1)" in rundown
    assert "tick these" not in rundown.split("NOT in yet")[0]


def test_active_is_done(browser):
    ok, said, rundown = _run(browser, "Active")
    assert ok is True, said
    assert "1 now Active" in rundown
