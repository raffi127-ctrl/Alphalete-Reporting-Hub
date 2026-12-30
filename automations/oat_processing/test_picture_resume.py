"""A resume drawn as a PICTURE is read off the screen, not filed as "blocked".

Carlos 2026-12-10, 52 waiting: "this type of stuff can't happen". Indeed draws a
designed resume as a picture; its page has no text but the viewer's own header,
so _blocked_reason says "viewer chrome only" and the read returned before the
screen reader was ever tried. 9 of that day's 17 no-number applicants had the
number printed at the top of the page. And when such a resume was the first of a
session it was taken for Indeed's check, which silenced the whole tick.

Run:  PYTHONPATH=. .venv/bin/python -m automations.oat_processing.test_picture_resume
"""
from __future__ import annotations  # the office machines run Python 3.9

import contextlib

from automations.oat_processing import run as R

CHROME = ("Pat Sample's Resume\nView candidate\nDownload\nHelp\nSign in\n"
          "Privacy center\nYour privacy choices\nSecurity\nBilling\nContact\n"
          "Cookies, privacy and terms\n(c) 2026 Indeed\n" + "nav item\n" * 20)


class _Tab:
    def __init__(self, title="Indeed for Employers", body=CHROME):
        self._t, self._b, self.url, self.closed = title, body, "https://employers.indeed.com/x", False
        self.frames = []

    def title(self): return self._t
    def inner_text(self, *_a, **_k): return self._b
    def evaluate(self, *_a): return self._b
    def wait_for_timeout(self, _ms): pass
    def close(self): self.closed = True


class _Link:
    def click(self, **_k): pass
    def get_attribute(self, _n): return "https://employers.indeed.com/x"


class _Panel:
    def __init__(self, tab):
        self.context = self
        self._tab = tab

    @contextlib.contextmanager
    def expect_page(self, **_k):
        yield type("P", (), {"value": self._tab})

    def wait_for_timeout(self, _ms): pass


class _RD:
    LAST_EMAIL = ""
    calls = 0

    def __init__(self, dl=(None, "no download link")): self.dl = dl
    def phone_from_attachment(self, _p): return None, "no attachment on the panel"


def _read(tab, screens, dl=(None, "no download link"), first=True):
    """lookup_resume_phone with the browser and the screen reader faked.
    `screens`: what each look at the screen says, in order (last one repeats)."""
    from automations.oat_processing import resume_download as RD
    seen = {"looks": 0, "downloads": 0}

    def text(_pg, full_page=False):
        s = screens[min(seen["looks"], len(screens) - 1)] if screens else ""
        seen["looks"] += 1
        return s

    def download(_pg, *_a, **_k):
        seen["downloads"] += 1
        return dl

    keep = {n: getattr(R, n) for n in ("_rd_mod", "_view_resume_link", "_view_resume_href",
                                       "_local_screen_text", "_office_emails", "_shot",
                                       "_bring_front", "_CF_FIRST_READ_POLLS", "_log")}
    keep_dl = RD.download_and_read_phone
    real_rd = R._rd_mod()
    fake = _RD()
    fake.phone_from_text, fake.email_from_text = real_rd.phone_from_text, real_rd.email_from_text
    R.reset_cf_session()
    if not first:
        R._mark_cf_cleared()
    try:
        R._rd_mod = lambda: fake
        R._view_resume_link = lambda _p: (None, _Link())
        R._view_resume_href = lambda _p: "https://employers.indeed.com/x"
        R._local_screen_text = text
        R._office_emails = lambda _p: set()
        R._shot = lambda *_a: None
        R._bring_front = lambda *_a: None
        R._log = lambda *_a: None
        R._CF_FIRST_READ_POLLS = 2
        RD.download_and_read_phone = download
        out = R.lookup_resume_phone(_Panel(tab))
        return out, seen, R._cf_walled()
    finally:
        for n, v in keep.items():
            setattr(R, n, v)
        RD.download_and_read_phone = keep_dl
        R.reset_cf_session()


HEADER = "Pat Sample\nFort Worth, TX\n(817) 555-0142\npat@example.com\nEXPERIENCE"


def test_number_on_a_picture_is_read():
    (ph, why), _s, walled = _read(_Tab(), [HEADER])
    assert ph and R._digits(ph) == "8175550142", (ph, why)
    assert not walled


def test_resume_still_white_is_looked_at_again():
    (ph, _w), seen, _ = _read(_Tab(), ["Pat Sample's Resume", "", "Pat Sample's Resume", "", HEADER])
    assert ph and R._digits(ph) == "8175550142"
    assert seen["looks"] >= 5


def test_unable_to_display_goes_on_to_the_download():
    t = _Tab(body="We are unable to display this resume. Please download the original resume.")
    (ph, why), seen, _ = _read(t, [""], dl=("(817) 555-0142", "downloaded r.pdf"), first=False)
    assert seen["downloads"] == 1 and R._digits(ph) == "8175550142", why


def test_nothing_readable_stays_retryable_never_no_number():
    (ph, why), _s, walled = _read(_Tab(), ["Pat Sample's Resume"])
    assert ph is None and R._is_blocked_detail(why), why
    assert not walled, "one picture resume must not silence the tick"


def test_real_check_still_walls_the_session():
    t = _Tab(title="Just a moment...", body="Verify you are human " * 20)
    (ph, why), seen, walled = _read(t, [HEADER])
    assert ph is None and R._is_blocked_detail(why) and walled
    assert seen["looks"] == 0 and seen["downloads"] == 0


def test_a_blank_first_page_is_not_the_check():
    """Atef's office, 12/30: "Indeed for Employers", empty body, no check."""
    (ph, why), _s, walled = _read(_Tab("Indeed for Employers", ""), [""])
    assert ph is None and R._is_blocked_detail(why), why
    assert not walled, "nobody can tick a box that is not there"


def test_blank_after_the_check_showed_is_still_the_wall():
    class Flip(_Tab):
        n = 0
        def title(self):
            self.n += 1
            return "Just a moment..." if self.n == 1 else "Indeed for Employers"
    (ph, _w), _s, walled = _read(Flip("", ""), [""])
    assert ph is None and walled


def test_blank_pages_in_a_row_stop_the_reads_and_a_good_one_does_not():
    R.reset_cf_session()
    try:
        R._BLANK_READS = R.BLANK_READS_MAX - 1
        assert not R._blank_stop()
        R._BLANK_READS += 1
        assert R._blank_stop() and not R._cf_walled()
        R._mark_cf_cleared()
        assert not R._blank_stop()
        R.reset_cf_session()
        assert R._BLANK_READS == 0
    finally:
        R.reset_cf_session()


def test_which_reasons_are_worth_a_look():
    assert R._unread_not_walled("viewer chrome only — resume body never rendered")
    assert R._unread_not_walled("resume page never rendered (empty body)")
    for r in ("", "cloudflare challenge never cleared", "indeed sign-in wall",
              "indeed blocked the read (title says 'blocked')"):
        assert not R._unread_not_walled(r)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok  %s" % fn.__name__)
    print("%d/%d passed" % (len(tests), len(tests)))
