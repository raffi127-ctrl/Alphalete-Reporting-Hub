"""The headshot thread goes up on any day there are new starts, not Mondays.

Megan, 2026-11-24: "right now I think we only have it on Mondays. It should be
any day that there's new starts scheduled."

    python -m pytest automations/headshots/test_any_start_day.py -q
"""
import datetime as dt

import pytest

from automations.headshots import weekly_thread as W


# Noon on this week's Monday, as a Slack ts.
_THIS_WEEK = dt.datetime.combine(W.week_monday(),
                                 dt.time(12, 0)).timestamp()


class _Client:
    def __init__(self, existing=False):
        self.existing, self.posted = existing, []

    def conversations_history(self, channel, limit=200):
        if not self.existing:
            return {"messages": []}
        # THIS week's post. `find_week_anchor` only counts a marker dated on
        # or after the week's Monday, so a fixed old timestamp would be
        # invisible to it and the test would pass by posting a second thread.
        return {"messages": [{"ts": "%.1f" % _THIS_WEEK,
                              "text": ":camera_with_flash: *%s — Week of 11/23*"
                                      % W.MARKER}]}

    def chat_postMessage(self, channel, text):
        self.posted.append((channel, text))
        return {"ts": "1700000001.0"}


@pytest.fixture(autouse=True)
def _no_slack(monkeypatch):
    monkeypatch.setattr(W, "_client", lambda: _Client())


def test_the_monday_gate_is_gone():
    """A start can be any day, so the thread cannot be."""
    import inspect
    src = inspect.getsource(W.post_prompt)
    assert "Not Monday" not in src
    assert "weekday() != 0" not in src


def test_it_posts_midweek_when_somebody_is_starting(monkeypatch):
    client = _Client()
    monkeypatch.setattr(W, "_client", lambda: client)
    monkeypatch.setattr(W, "starts_this_week", lambda **k: True)
    ts = W.post_prompt(dry_run=False, channel="C1")
    assert ts and client.posted, "a Wednesday starter needs somewhere to post"


def test_a_quiet_week_posts_nothing(monkeypatch):
    """A prompt in a busy channel asking for headshots of nobody."""
    client = _Client()
    monkeypatch.setattr(W, "_client", lambda: client)
    monkeypatch.setattr(W, "starts_this_week", lambda **k: False)
    assert W.post_prompt(dry_run=False, channel="C1") is None
    assert client.posted == []


def test_force_posts_anyway(monkeypatch):
    client = _Client()
    monkeypatch.setattr(W, "_client", lambda: client)
    monkeypatch.setattr(W, "starts_this_week", lambda **k: False)
    assert W.post_prompt(dry_run=False, channel="C1", force=True)
    assert client.posted


def test_one_thread_per_week_not_one_per_day(monkeypatch):
    """The replies all belong together and the bot reads ONE thread. A thread
    per day would split a week's headshots across five places."""
    client = _Client(existing=True)
    monkeypatch.setattr(W, "_client", lambda: client)
    monkeypatch.setattr(W, "starts_this_week", lambda **k: True)
    ts = W.post_prompt(dry_run=False, channel="C1")
    assert ts == "%.1f" % _THIS_WEEK, "it found the one already up"
    assert client.posted == []


def test_an_unreadable_board_still_posts(monkeypatch):
    """"I could not look" must never read as "nobody is starting": a missing
    thread costs somebody their headshot on the one morning they are there."""
    from automations.icd_onboarding import fillers as F
    monkeypatch.setattr(F, "rows_anywhere",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    assert W.starts_this_week(monday=dt.date(2026, 11, 23)) is True


def test_somebody_marked_off_does_not_count(monkeypatch):
    from automations.icd_onboarding import board as B
    from automations.icd_onboarding import fillers as F
    rows = [{"Name": "Gone", "Last Name": "Away",
             B.TERMINATED_AT: "11/23/2026"}]
    monkeypatch.setattr(F, "rows_anywhere", lambda *a, **k: rows)
    assert W.starts_this_week(monday=dt.date(2026, 11, 23)) is False


def test_each_office_is_asked_about_its_OWN_board():
    """Asking Raf's board about Omar's week is how a thread goes up in the
    wrong place, or not at all."""
    import inspect
    src = inspect.getsource(W.main)
    assert "o.key" in src and "office_key=key" in src


def test_the_agent_fires_every_day():
    import pathlib
    text = (pathlib.Path(__file__).resolve().parents[2] / "deploy"
            / "com.alphalete.headshots-monday.plist").read_text()
    assert "<key>Weekday</key>" not in text, \
        "a Weekday key is the Monday-only gate this change removed"


def test_no_tab_for_the_week_still_posts(monkeypatch):
    """2026-12-07: Raf's book had no `OBCL 12.7` tab while 52 people were on
    D2D OBCL 12.7. A missing tab is "I could not look", not "nobody". Drives the
    REAL rows_anywhere so its "no board" note and our check stay in step."""
    from automations.icd_onboarding import fillers as F
    from automations.icd_onboarding import sheet as S
    monkeypatch.setattr(F, "on_office_machine", lambda *a, **k: False)
    monkeypatch.setattr(S, "board_for", lambda *a, **k: None)
    assert W.starts_this_week(monday=dt.date(2026, 12, 7),
                              office_key="raf") is True


def test_a_tab_with_nobody_on_it_is_a_quiet_week(monkeypatch):
    from automations.icd_onboarding import board as B
    from automations.icd_onboarding import fillers as F
    from automations.icd_onboarding import sheet as S
    import types
    monkeypatch.setattr(F, "on_office_machine", lambda *a, **k: False)
    monkeypatch.setattr(S, "rows_of", lambda *a, **k: [])
    monkeypatch.setattr(B, "for_week", lambda rows, wk: [])
    monkeypatch.setattr(S, "board_for",
                        lambda *a, **k: types.SimpleNamespace(
                            get_all_values=lambda: []))
    assert W.starts_this_week(monday=dt.date(2026, 12, 7),
                              office_key="raf") is False


class _Flaky(_Client):
    """Slack refuses the first N posts (rate limit), then takes one."""
    def __init__(self, fails, lands_anyway=False):
        super().__init__()
        self.fails, self.lands_anyway, self.calls = fails, lands_anyway, 0

    def chat_postMessage(self, channel, text):
        self.calls += 1
        if self.calls <= self.fails:
            if self.lands_anyway:       # it went up, the answer got lost
                self.existing = True
            raise RuntimeError("ratelimited")
        return super().chat_postMessage(channel, text)


def test_a_refused_post_is_tried_again():
    client = _Flaky(fails=2)
    resp = W._post_with_retry(client, "C1", "x", sleep=lambda s: None)
    assert resp["ts"] and len(client.posted) == 1 and client.calls == 3


def test_retry_never_makes_a_second_thread():
    """A post that landed but raised on the way back: the retry finds it."""
    client = _Flaky(fails=1, lands_anyway=True)
    resp = W._post_with_retry(client, "C1", "x", sleep=lambda s: None)
    assert W.MARKER in resp["text"] and client.posted == []


def test_still_failing_after_retries_fails_the_run(monkeypatch):
    """Exit 1 is what makes the wrapper publish 'failed', which is what posts
    the alert in #claudecorrections-and-requests."""
    client = _Flaky(fails=99)
    monkeypatch.setattr(W, "_client", lambda: client)
    monkeypatch.setattr(W, "starts_this_week", lambda **k: True)
    monkeypatch.setattr(W, "POST_RETRY_WAITS", (0, 0))
    monkeypatch.setattr(W, "_log_hub_run", lambda *a: None)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    assert W.main(["--channel", "C1", "--office", "raf"]) == 1


def test_the_agent_retries_later_in_the_morning():
    import pathlib
    text = (pathlib.Path(__file__).resolve().parents[2] / "deploy"
            / "com.alphalete.headshots-monday.plist").read_text()
    assert text.count("<key>Hour</key>") >= 2, "8:30 plus a retry"
