"""A signed-out Indeed account must never read as "this person is not in it".

Carlos 2026-12-10: "If the phone number isn't on Indeed, then we remove it due
to not having contact info." Five accounts were on Indeed's sign-in page that
day and the lookup answered "not in the list" for six people.

Run:  PYTHONPATH=. .venv/bin/python -m automations.oat_processing.test_lookup_signed_out
"""
from __future__ import annotations

from automations.oat_processing import octo_lookup as O


class _None:
    def count(self): return 0


class _Page:
    url = "https://secure.indeed.com/auth?continue=x"

    def set_viewport_size(self, _s): pass
    def goto(self, *_a, **_k): pass
    def bring_to_front(self): pass
    def locator(self, _s): return _None()
    def close(self): pass


class _Ctx:
    pages: list = []

    def new_page(self): return _Page()


def test_signed_out_stops_the_account_and_says_so():
    keep = {n: getattr(O, n) for n in ("wait_clear", "find_search", "time")}
    searched = []

    class _T:
        time = staticmethod(keep["time"].time)
        sleep = staticmethod(lambda _s: None)
    try:
        O.wait_clear = lambda *_a, **_k: True
        O.find_search = lambda _p: searched.append(1)
        O.time = _T
        got = O.lookup_names_on(_Ctx(), [{"name": "Pat Sample"}, {"name": "Lee Sample"}], log=lambda *_a: None)
    finally:
        for n, v in keep.items():
            setattr(O, n, v)
    assert [r["status"] for r in got] == ["signed_out", "signed_out"], got
    assert not searched


class _Cells:
    def __init__(self, names): self.n = names
    def count(self): return len(self.n)
    def nth(self, i): return type("C", (), {"inner_text": lambda _s, n=self.n[i]: n})()


def test_accents_do_not_hide_a_person():
    page = type("P", (), {"locator": lambda _s, _q: _Cells(["Pat Other", "ZO\u00c9 SAMPL\u00c9"])})()
    assert O._pick_candidate(page, "Zoe Sample")[1] == "ZO\u00c9 SAMPL\u00c9"
    assert O._pick_candidate(page, "Zoe Nobody")[0] is None


class _Tab:
    def __init__(self, ctx, url): self.ctx, self.url = ctx, url
    def close(self): self.ctx.pages.remove(self)


def _ctx(*urls):
    c = type("C", (), {})()
    c.pages = []
    c.pages += [_Tab(c, u) for u in urls]
    return c


def test_dead_tabs_go_and_one_always_stays():
    c = _ctx("https://mail.google.com/x", "https://secure.indeed.com/auth?a",
             "https://secure.indeed.com/oauth/error?b", "https://employers.indeed.com/candidates")
    O._tidy_tabs(c, c.pages[3])
    assert [p.url for p in c.pages] == ["https://mail.google.com/x"]
    c = _ctx("https://secure.indeed.com/auth?a", "https://secure.indeed.com/auth?b")
    O._tidy_tabs(c)
    assert len(c.pages) == 1


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
    print("%d/%d passed" % (len(tests), len(tests)))
