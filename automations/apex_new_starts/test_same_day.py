"""The same-day add: today's arrivals, handed over once.

    python -m pytest automations/apex_new_starts/test_same_day.py
"""
import datetime as dt
import json

from automations.apex_new_starts import same_day as SD
from automations.icd_onboarding import board as B

TODAY = dt.date(2026, 12, 28)
MONDAY = dt.date(2026, 12, 28)      # a Monday


def _row(first, last, showed, start="", removed=""):
    return {"Name": first, "Last Name": last,
            "Email": "%s@example.com" % first.lower(),
            "Phone": "(555) 010-0001", B.SHOWED_UP: showed,
            B.START: start, B.TERMINATED_AT: removed, B.REMOVED_WHY: ""}


def _rows(*rows):
    return lambda office, monday, log=None: list(rows)


def _quiet(*a, **k):
    pass


def test_only_todays_arrivals_are_handed_over(tmp_path):
    got = SD.run(live=True, today=TODAY, log=_quiet,
                 path=tmp_path / "s.json",
                 request_job=lambda o, k, p, mode=None: "job-1",
                 board_rows=_rows(_row("Ada", "Fournier", "12/28/2026"),
                                  _row("Bo", "Castell", "12/22/2026")))
    assert got["status"] == "queued"
    assert got["queued"] == ["Ada Fournier"]


def test_a_no_show_is_not_an_arrival(tmp_path):
    got = SD.run(live=True, today=TODAY, log=_quiet,
                 path=tmp_path / "s.json",
                 request_job=lambda o, k, p, mode=None: "job-1",
                 board_rows=_rows(_row("Ada", "Fournier", B.NO_SHOW),
                                  _row("Bo", "Castell", "")))
    assert got["status"] == "none"


def test_terminated_after_showing_up_still_goes(tmp_path):
    """Megan: they could be terminated day 3 and still need paying for
    days 1 and 2. Showing up is what decides."""
    got = SD.run(live=True, today=TODAY, log=_quiet,
                 path=tmp_path / "s.json",
                 request_job=lambda o, k, p, mode=None: "job-1",
                 board_rows=_rows(_row("Ada", "Fournier", "12/28/2026",
                                       removed="12/28/2026")))
    assert got["queued"] == ["Ada Fournier"]


def test_nobody_is_handed_over_twice(tmp_path):
    """The board is ticked through the day, so this runs again and again."""
    path = tmp_path / "s.json"
    rows = _rows(_row("Ada", "Fournier", "12/28/2026"))
    calls = []
    jq = lambda o, k, p, mode=None: (calls.append(p) or "job-%d" % len(calls))
    first = SD.run(live=True, today=TODAY, log=_quiet, path=path,
                   request_job=jq, board_rows=rows)
    second = SD.run(live=True, today=TODAY, log=_quiet, path=path,
                    request_job=jq, board_rows=rows)
    assert first["queued"] == ["Ada Fournier"]
    assert second["status"] == "none" and second["queued"] == []
    assert len(calls) == 1


def test_somebody_ticked_later_in_the_day_still_goes(tmp_path):
    """A second pass queues the NEW name and not the one already sent."""
    path = tmp_path / "s.json"
    calls = []
    jq = lambda o, k, p, mode=None: (calls.append(p) or "job-%d" % len(calls))
    SD.run(live=True, today=TODAY, log=_quiet, path=path, request_job=jq,
           board_rows=_rows(_row("Ada", "Fournier", "12/28/2026")))
    got = SD.run(live=True, today=TODAY, log=_quiet, path=path, request_job=jq,
                 board_rows=_rows(_row("Ada", "Fournier", "12/28/2026"),
                                  _row("Bo", "Castell", "12/28/2026")))
    assert got["queued"] == ["Bo Castell"]
    assert len(calls) == 2
    assert calls[1]["only"] == ["Bo Castell"]


def test_the_job_carries_the_day_and_the_week(tmp_path):
    calls = []
    SD.run(live=True, today=TODAY, log=_quiet, path=tmp_path / "s.json",
           request_job=lambda o, k, p, mode=None: (calls.append((k, p, mode))
                                                   or "job-1"),
           board_rows=_rows(_row("Ada", "Fournier", "12/28/2026")))
    kind, payload, mode = calls[0]
    assert kind == "apex_week" and mode == "live"
    assert payload["showed_up_on"] == "2026-12-28"
    assert payload["week_start"] == MONDAY.isoformat()
    assert payload["only"] == ["Ada Fournier"]


def test_a_dry_run_hands_over_nothing(tmp_path):
    path = tmp_path / "s.json"
    got = SD.run(live=False, today=TODAY, log=_quiet, path=path,
                 request_job=lambda *a, **k: (_ for _ in ()).throw(
                     AssertionError("a dry run must not queue")),
                 board_rows=_rows(_row("Ada", "Fournier", "12/28/2026")))
    assert got["status"] == "dry_run" and got["would"] == ["Ada Fournier"]
    assert not path.exists()


def test_an_unreadable_board_is_an_error_not_an_empty_day(tmp_path):
    """"0 showed up" would quietly leave real people off payroll."""
    def _boom(office, monday, log=None):
        raise RuntimeError("the board did not open")
    got = SD.run(live=True, today=TODAY, log=_quiet, path=tmp_path / "s.json",
                 request_job=lambda *a, **k: "job-1", board_rows=_boom)
    assert got["status"] == "error"
    assert "onboarding board" in got["error"]


def test_the_record_does_not_grow_for_ever(tmp_path):
    path = tmp_path / "s.json"
    SD.run(live=True, today=TODAY, log=_quiet, path=path,
           request_job=lambda *a, **k: "job-1",
           board_rows=_rows(_row("Ada", "Fournier", "12/28/2026")))
    st = json.loads(path.read_text(encoding="utf-8"))
    st["handed_over"]["raf/2026-01-01"] = ["Someone Old"]
    path.write_text(json.dumps(st), encoding="utf-8")
    SD.run(live=True, today=TODAY, log=_quiet, path=path,
           request_job=lambda *a, **k: "job-2",
           board_rows=_rows(_row("Ada", "Fournier", "12/28/2026"),
                            _row("Bo", "Castell", "12/28/2026")))
    st = json.loads(path.read_text(encoding="utf-8"))
    assert "raf/2026-01-01" not in st["handed_over"]
