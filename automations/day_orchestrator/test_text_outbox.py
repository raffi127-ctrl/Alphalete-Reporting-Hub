import json
from pathlib import Path

from automations.day_orchestrator import text_outbox as tob


def _manifest(tmp_path: Path, day="2026-10-26", name="text_manifest_nds_board_x.json"):
    d = tmp_path / "out" / day
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("{}")
    return p


def test_drop_and_drain_sends_then_clears(tmp_path, monkeypatch):
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    mp = _manifest(tmp_path)
    tob.drop(mp, by="nds_oof")
    assert len(tob.pending()) == 1
    calls = []
    sent, left = tob.drain(lambda a: (calls.append(a), (True, "texted 2 group(s)"))[1], log=lambda s: None)
    assert calls == ["text_manifest_nds_board_x.json 2026-10-26"]
    assert (sent, left) == (1, 0) and tob.pending() == []


def test_failed_ticket_is_retried_then_parked(tmp_path, monkeypatch):
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    tob.drop(_manifest(tmp_path), by="b2b_dispositions")
    logs = []
    sent, left = tob.drain(lambda a: (False, "Messages not running"), log=logs.append, max_attempts=2)
    assert (sent, left) == (0, 1)
    info = json.loads(tob.pending()[0].read_text())
    assert info["attempts"] == 1 and "Messages" in info["last_error"]
    sent, left = tob.drain(lambda a: (False, "still down"), log=logs.append, max_attempts=2)
    assert (sent, left) == (0, 0) and tob.pending() == []
    assert list((tmp_path / "outbox" / "failed").glob("*.json"))


def test_drain_is_oldest_first_and_survives_exceptions(tmp_path, monkeypatch):
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    tob.drop(_manifest(tmp_path, name="a.json"), by="x")
    tob.drop(_manifest(tmp_path, name="b.json"), by="x")
    seen = []
    def send(a):
        seen.append(a.split()[0])
        if a.startswith("a.json"):
            raise RuntimeError("boom")
        return True, "ok"
    sent, left = tob.drain(send, log=lambda s: None)
    assert seen == ["a.json", "b.json"] and (sent, left) == (1, 1)


def test_second_drainer_steps_aside(tmp_path, monkeypatch):
    """Text lane + main covering for it (or an old poller mid-rollout) must
    never drain at once: the one that finds the drain lock held sends nothing."""
    import fcntl
    import os
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    tob.drop(_manifest(tmp_path), by="nds_oof")
    fd = os.open(str(tob.OUTBOX_DIR / tob.DRAIN_LOCK_NAME), os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)     # "the other poller"
    try:
        calls = []
        sent, left = tob.drain(lambda a: (calls.append(a), (True, "ok"))[1],
                               log=lambda s: None)
        assert calls == [] and (sent, left) == (0, 1)
    finally:
        os.close(fd)
    sent, left = tob.drain(lambda a: (True, "ok"), log=lambda s: None)
    assert (sent, left) == (1, 0)
    assert not (tob.OUTBOX_DIR / tob.DRAIN_LOCK_NAME).name.endswith(".json")


def test_text_bundles_send_is_recorded_and_closes_its_alert(tmp_path, monkeypatch):
    # 12/17: the morning PDF went out but its alert stayed open ("nothing can
    # confirm it DELIVERED") -- the run exits before the poller texts it.
    from automations.day_orchestrator import hub_publish
    from automations.shared import delivery_ledger
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    recorded, closed = [], []
    monkeypatch.setattr(delivery_ledger, "record",
                        lambda kind, dest, report_id=None, detail="", now=None:
                        recorded.append((kind, dest, report_id)) or True)
    monkeypatch.setattr(hub_publish, "_clear_failure",
                        lambda rid, name: closed.append(rid))
    tob.drop(_manifest(tmp_path, name="text_manifest_bundle_morning-0730.json"), by="text_bundles")
    sent, left = tob.drain(lambda a: (True, "texted 2 group(s)"), log=lambda s: None)
    assert (sent, left) == (1, 0)
    assert recorded == [("imessage", "text_manifest_bundle_morning-0730.json", "text_bundles")]
    assert closed == ["text_bundles"]


def test_other_reports_sends_close_nothing(tmp_path, monkeypatch):
    from automations.day_orchestrator import hub_publish
    from automations.shared import delivery_ledger
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    recorded, closed = [], []
    monkeypatch.setattr(delivery_ledger, "record", lambda *a, **k: recorded.append(a) or True)
    monkeypatch.setattr(hub_publish, "_clear_failure", lambda rid, name: closed.append(rid))
    tob.drop(_manifest(tmp_path), by="nds_oof")
    tob.drain(lambda a: (True, "texted"), log=lambda s: None)
    assert recorded == [] and closed == []


def test_failed_send_closes_nothing(tmp_path, monkeypatch):
    from automations.day_orchestrator import hub_publish
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")
    closed = []
    monkeypatch.setattr(hub_publish, "_clear_failure", lambda rid, name: closed.append(rid))
    tob.drop(_manifest(tmp_path), by="text_bundles")
    tob.drain(lambda a: (False, "Messages not running"), log=lambda s: None)
    assert closed == []


def test_a_close_that_breaks_does_not_stop_the_drain(tmp_path, monkeypatch):
    from automations.day_orchestrator import hub_publish
    monkeypatch.setattr(tob, "OUTBOX_DIR", tmp_path / "outbox")

    def boom(rid, name):
        raise RuntimeError("slack down")
    monkeypatch.setattr(hub_publish, "_clear_failure", boom)
    tob.drop(_manifest(tmp_path, name="a.json"), by="text_bundles")
    tob.drop(_manifest(tmp_path, name="b.json"), by="nds_oof")
    sent, left = tob.drain(lambda a: (True, "ok"), log=lambda s: None)
    assert (sent, left) == (2, 0)



def test_old_nds_oof_ticket_is_stale_others_not():
    import datetime as _dt
    now = _dt.datetime(2026, 12, 31, 18, 20)
    assert tob._stale({"by": "nds_oof", "queued_at": "2026-12-31T17:30:05"}, now)
    assert not tob._stale({"by": "nds_oof", "queued_at": "2026-12-31T18:00:05"}, now)
    assert not tob._stale({"by": "icd_alerts", "queued_at": "2026-12-31T12:00:00"}, now)
