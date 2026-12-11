"""A paused office never posts, whatever the wrapper passes.

Raf in #org-indeed-accounts, 2026-12-10, under that day's post: "we can put
a pause on this specific daily update post". The 5pm wrapper still passes
--post on his line; offices.py `post_paused` is what holds it.
"""
from __future__ import annotations

from automations.raf_daily_update import offices as OFF
from automations.raf_daily_update import run as R


def _run(monkeypatch, office_key, *extra):
    """main() up to the pull, with nothing touching AppStream, Sheets or
    Slack: the pull comes back empty, so it stops at 'nothing to post'."""
    seen = {}
    monkeypatch.setattr(OFF, "channel_for", lambda o, log=print: o.channel)
    monkeypatch.setattr(R, "_harvest_with_retry", lambda *a, **k: [])
    monkeypatch.setattr(R, "post", lambda *a, **k: seen.setdefault("posted", a))
    lines = []
    monkeypatch.setattr(R, "log", lines.append)
    rc = R.main(["--office", office_key, "--date", "2026-12-10",
                 "--post", *extra])
    return rc, "\n".join(lines), seen


def test_rafs_post_is_paused():
    assert OFF.get("raf").post_paused


def test_the_other_offices_still_post():
    for key in ("omar", "algemar", "cyrus", "vincent"):
        assert not OFF.get(key).post_paused, key


def test_a_paused_office_runs_as_no_post(monkeypatch):
    rc, out, _ = _run(monkeypatch, "raf", "--channel", "C0BH637AM8F")
    assert rc == 0
    assert "POST PAUSED" in out
    assert "+ POST" not in out


def test_force_post_does_not_override_the_pause(monkeypatch):
    _, out, _ = _run(monkeypatch, "raf", "--force-post")
    assert "POST PAUSED" in out
    assert "+ POST" not in out


def test_an_unpaused_office_still_posts(monkeypatch):
    # The BOB-calls gate is consulted for a live post; keep it out of this.
    from automations.office_admin import bob_calls as BOB
    monkeypatch.setattr(BOB, "gate_holds", lambda *a, **k: False)
    _, out, _ = _run(monkeypatch, "omar")
    assert "POST PAUSED" not in out
    assert "+ POST" in out
