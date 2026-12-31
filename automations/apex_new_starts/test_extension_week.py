"""Fill Apex must open THIS week's list, not the one it saved last time.

Alisson, 2026-12-31: the Hub built WE 1.3 correctly and Fill Apex still opened
WE 12.27. The extension ran whatever it had saved and only looked at the
clipboard when nothing was saved. These drive the real setup.js + loader.js
with Chrome's storage and clipboard stood in for.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from automations.apex_new_starts import filler

pytest.importorskip("patchright.sync_api")

EXT = Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts"
MON = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
THIS, LAST = MON.isoformat(), (MON - dt.timedelta(days=7)).isoformat()


@pytest.fixture(scope="module")
def browser():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


def _clip(name, start, week="WE x"):
    return filler.build_js([{"name": name, "pages": {}}], week, "b", "",
                           start)[len("javascript:"):]


def _held(name, start, built_at=1, **kw):
    return {"week": "WE held", "start": start, "built_at": built_at,
            "data": [{"name": name}], **kw}


def _press(browser, held, clip):
    """Press Fill Apex. Returns (names run, message shown, week saved)."""
    pg = browser.new_page()
    try:
        pg.set_content("<body></body>")
        pg.evaluate("""([held, clip]) => {
          window.__store = held ? {week: held} : {};
          window.chrome = {storage: {local: {
              get: async () => JSON.parse(JSON.stringify(window.__store)),
              set: async o => Object.assign(window.__store, o)}},
            runtime: {onMessage: {addListener: () => {}}}};
          Object.defineProperty(navigator, 'clipboard', {value: {
            readText: async () => { if (clip === null) throw new Error('no');
                                    return clip; }}, configurable: true});
          window.__ansEngine = cfg => { window.__ran = cfg; };
        }""", [held, clip])
        for f in ("main.js", "setup.js", "loader.js"):
            pg.evaluate((EXT / f).read_text(encoding="utf-8"))
        pg.click("#lucy-ans-btn")
        # evaluate, not wait_for_function: patchright runs that one in another
        # world, where window.__ran is never set.
        pg.evaluate("""() => new Promise(done => {
          const t0 = Date.now(), i = setInterval(() => {
            if (window.__ran || document.querySelector('.lucy-ans-err')
                || Date.now() - t0 > 3000) { clearInterval(i); done(); }
          }, 20); })""")
        return pg.evaluate("""() => [
          window.__ran ? window.__ran.data.map(p => p.name) : null,
          (document.getElementById('lucy-ans-msg') || {}).textContent || '',
          window.__store.week || null]""")
    finally:
        pg.close()


def test_a_new_week_on_the_clipboard_beats_last_weeks_saved_one(browser):
    ran, _, saved = _press(browser, _held("Old", LAST), _clip("New", THIS))
    assert ran == ["New"]
    assert saved["start"] == THIS


def test_last_weeks_saved_list_never_runs_on_its_own(browser):
    for clip in ("something else", None):
        ran, said, _ = _press(browser, _held("Old", LAST), clip)
        assert ran is None
        assert "that week is over" in said


def test_a_finished_week_on_the_clipboard_is_refused(browser):
    ran, said, _ = _press(browser, None, _clip("Old", LAST))
    assert ran is None
    assert "that week is over" in said


def test_this_weeks_saved_list_still_runs_without_a_clipboard(browser):
    for clip in ("something else", None, _clip("Old", LAST)):
        assert _press(browser, _held("Now", THIS), clip)[0] == ["Now"]


def test_fetching_again_in_the_same_week_takes_the_newer_list(browser):
    ran, _, saved = _press(browser, _held("Early", THIS, skip=["Gone"]),
                           _clip("Later", THIS))
    assert ran == ["Later"]
    assert saved["skip"] == ["Gone"]


def test_a_saved_list_with_no_monday_is_judged_by_when_it_was_built(browser):
    assert _press(browser, _held("Old", "", built_at=1000), None)[0] is None


def test_the_icon_can_tell_a_finished_week():
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    assert html.index("setup.js") < html.index("popup.js")
    assert "ApexSetup.isOver" in (EXT / "popup.js").read_text(encoding="utf-8")
