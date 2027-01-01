"""A job that publishes nothing must still be missed when it stops.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.shared.test_silent_job_watch

org_board_box_repull and blueink_completed_sweep exit 0 unconditionally and
write no manifest and no Activity row — for good reasons the module documents.
The cost was that nothing anywhere could tell they had stopped firing: the Hub
showed them via phantom cards that always read "no run logged", and Slack's
didn't-run watcher was structurally blind because it builds its baseline from
Activity rows and neither has ever written one.

These tests drive `overdue()` with an injected clock and an injected heartbeat
table — no Sheets, no Slack, nothing sent. `beat()` and `read_beats()` are the
only functions that touch the network; they run against a fake worksheet.
"""
from __future__ import annotations

import datetime as dt
import re
import unittest
from unittest import mock

from automations.shared import silent_job_watch as sjw

BOX = "org_board_box_repull"
SWEEP = "blueink_completed_sweep"


def _at(day: str, hhmm: str) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{day}T{hhmm}:00")


def _beats(**seen) -> dict:
    """{job_id: {...}} from job_id=datetime|None kwargs."""
    return {k: {"last_seen": v, "machine": "m", "status": "ok"}
            for k, v in seen.items()}


# A Thursday, comfortably after every job's watch_from.
DAY = "2026-09-03"
YDAY = "2026-09-02"


class TheDeadlineCatchesAMorningStall(unittest.TestCase):

    def test_box_is_fine_once_it_has_beaten_today(self):
        late = sjw.overdue(_at(DAY, "07:20"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "08:16")}))
        self.assertNotIn(BOX, [j["job_id"] for j in late])

    def test_box_is_overdue_when_today_produced_nothing(self):
        late = sjw.overdue(_at(DAY, "07:20"),
                           _beats(**{BOX: _at(YDAY, "06:59"),
                                     SWEEP: _at(DAY, "08:16")}))
        hit = [j for j in late if j["job_id"] == BOX]
        self.assertEqual(len(hit), 1)
        self.assertIn("07:15", hit[0]["why"])

    def test_box_is_not_called_late_before_its_deadline(self):
        """06:52 and 06:58 with a real grace — at 07:00 nothing is wrong yet."""
        late = sjw.overdue(_at(DAY, "07:00"),
                           _beats(**{BOX: _at(YDAY, "06:59"),
                                     SWEEP: _at(YDAY, "20:16")}))
        self.assertNotIn(BOX, [j["job_id"] for j in late])

    def test_a_job_that_has_never_beaten_is_overdue_not_invisible(self):
        """The whole blind spot in one line: never-run must not read as fine."""
        late = sjw.overdue(_at(DAY, "07:20"), _beats(**{BOX: None, SWEEP: None}))
        self.assertIn(BOX, [j["job_id"] for j in late])


class TheGapCatchesAMidDayStall(unittest.TestCase):
    """The sweep fires 15 min ahead of every OBCL <- OwnerVille pass: 07:45
    Tue-Fri, then hourly 13:45-18:45 (2026-09-22). A deadline alone would
    call it healthy all afternoon on the strength of one beat; the gap rule
    is what notices it stopped. The watch keys on the 13:45 start, so the
    morning pass and the by-design morning-to-afternoon quiet are never read
    as a stall."""

    def test_one_skipped_pass_is_tolerated(self):
        """The wrapper skips a pass on purpose when blueink_docs is running."""
        late = sjw.overdue(_at(DAY, "16:00"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "13:46")}))   # 2h 14m quiet
        self.assertNotIn(SWEEP, [j["job_id"] for j in late])

    def test_two_missed_passes_in_a_row_is_a_stall(self):
        late = sjw.overdue(_at(DAY, "17:00"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "13:46")}))   # 3h 14m quiet
        hit = [j for j in late if j["job_id"] == SWEEP]
        self.assertEqual(len(hit), 1)
        self.assertIn("allowed 150", hit[0]["why"])

    def test_the_overnight_gap_is_not_a_stall(self):
        """18:45 to the next morning is many quiet hours BY DESIGN. Checked at
        21:30 -- past active_until -- the gap rule must not fire."""
        late = sjw.overdue(_at(DAY, "21:30"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "18:46")}))
        self.assertNotIn(SWEEP, [j["job_id"] for j in late])

    def test_the_gap_rule_stays_quiet_before_the_first_pass(self):
        """At 08:00 the last beat is yesterday's 18:45 -- 13h quiet, way over
        the gap, and entirely correct. Firing here would page every single
        morning."""
        late = sjw.overdue(_at(DAY, "08:00"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(YDAY, "18:46")}))
        self.assertNotIn(SWEEP, [j["job_id"] for j in late])

    def test_the_morning_to_afternoon_gap_is_by_design(self):
        """The 07:45 pass ran; nothing is due again until 13:45. At 13:00
        that is 5h quiet and nothing is wrong."""
        late = sjw.overdue(_at(DAY, "13:00"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "07:46")}))
        self.assertNotIn(SWEEP, [j["job_id"] for j in late])

    def test_a_missing_afternoon_start_is_caught(self):
        """07:45 ran, 13:45 never came. By 15:00 the sweep is overdue."""
        late = sjw.overdue(_at(DAY, "15:00"),
                           _beats(**{BOX: _at(DAY, "06:59"),
                                     SWEEP: _at(DAY, "07:46")}))
        self.assertIn(SWEEP, [j["job_id"] for j in late])


class DeploymentAndRecovery(unittest.TestCase):

    def test_nothing_is_watched_before_its_watch_from(self):
        """Shipping the heartbeat must not alert about the passes that ran
        before it existed."""
        early = dt.date.fromisoformat(sjw.JOBS[BOX]["watch_from"]) - dt.timedelta(days=1)
        late = sjw.overdue(dt.datetime.combine(early, dt.time(23, 0)),
                           _beats(**{BOX: None, SWEEP: None}))
        self.assertEqual(late, [])

    def test_healthy_lists_exactly_what_is_not_overdue(self):
        beats = _beats(**{BOX: _at(DAY, "06:59"), SWEEP: _at(YDAY, "20:16")})
        now = _at(DAY, "09:30")
        bad = {j["job_id"] for j in sjw.overdue(now, beats)}
        good = set(sjw.healthy(now, beats))
        self.assertEqual(bad & good, set())
        # Every job that is ARMED at `now` must land in exactly one of the two
        # sets. Scoped to armed jobs on purpose: a job still inside its
        # deployment grace is deliberately neither — overdue() skips it and
        # healthy() will not vouch for a job it has never heard from. Comparing
        # against all of JOBS made adding any new job with a future watch_from
        # fail this test for the one reason that is not a bug.
        armed = {j for j, spec in sjw.JOBS.items()
                 if dt.date.fromisoformat(spec["watch_from"]) <= now.date()}
        self.assertEqual(bad | good, armed)

    def test_midnight_does_not_make_a_missed_night_healthy(self):
        """The no-show walk last beat Sat 12/26 and missed 12/27-12/29; its
        ticket was closed at 4am every morning (2026-12-30)."""
        walk = "icd_onboarding_no_shows"
        beats = _beats(**{walk: _at("2026-12-26", "21:18")})
        for day in ("2026-12-28", "2026-12-29", "2026-12-30"):
            self.assertNotIn(walk, sjw.healthy(_at(day, "04:00"), beats))
        ran = _beats(**{walk: _at("2026-12-29", "21:25")})
        self.assertIn(walk, sjw.healthy(_at("2026-12-30", "04:00"), ran))
        # A run that lands late, after the alert, still closes it.
        late = _beats(**{walk: _at("2026-12-29", "23:10")})
        self.assertIn(walk, sjw.healthy(_at("2026-12-29", "23:20"), late))

    def test_the_walk_may_wait_for_the_board_run_without_an_alert(self):
        walk = "icd_onboarding_no_shows"
        beats = _beats(**{walk: _at("2026-12-29", "21:25")})
        late = lambda hhmm: [o["job_id"] for o in sjw.overdue(
            _at("2026-12-30", hhmm), beats)]
        self.assertNotIn(walk, late("22:20"))
        self.assertIn(walk, late("23:35"))

    def test_a_missed_weekly_job_is_not_healthy_the_next_day(self):
        weekly = "icd_onboarding_not_completed"     # Mondays
        missed = _beats(**{weekly: _at("2026-12-21", "07:40")})
        self.assertNotIn(weekly, sjw.healthy(_at("2026-12-29", "09:00"), missed))
        ran = _beats(**{weekly: _at("2026-12-28", "07:40")})
        self.assertIn(weekly, sjw.healthy(_at("2026-12-30", "09:00"), ran))

    def test_a_job_that_never_beat_is_never_called_healthy(self):
        """healthy() closes incident threads — it must not close one for a job
        we have simply never heard from."""
        now = _at(DAY, "07:00")          # before BOX's deadline, so not overdue
        self.assertNotIn(BOX, sjw.healthy(now, _beats(**{BOX: None, SWEEP: None})))


class AJobThatIsHeldOnPurpose(unittest.TestCase):
    """The applicant push is HELD Fri 1pm -> Sun 1pm (Carlos 2026-09-04) and exits
    75 on every tick in between. From the outside that is indistinguishable from a
    dead agent — on 2026-09-13 the walk-diag tab showed nothing since Friday 12:52
    and read exactly like an outage. An alert that cannot tell those apart fires
    every weekend and trains you to ignore the one that matters."""

    # No Lucy pushes today (11/4: every office is on its own computer), so this
    # pins the hold rule on a stand-in row. Put back on a real one if that changes.
    JID = "applicant_push_lucy_4"
    MON = dt.date(2026, 9, 21)          # a Monday, watched from this day

    def setUp(self):
        from automations.applicant_push.window import quiet_window
        patcher = mock.patch.dict(sjw.JOBS, {self.JID: {
            "name": "Applicant Push", "machine": "Lucy 4", "first_by": "07:30",
            "max_gap_min": 45, "active_until": "22:00", "weekdays": None,
            "quiet": quiet_window, "watch_from": "2026-09-21",
            "means": "stand-in", "fix": "stand-in"}})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _at(self, wd, h, m=0):
        return dt.datetime.combine(self.MON + dt.timedelta(days=wd), dt.time(h, m))

    def _late(self, now, seen):
        beats = {self.JID: {"last_seen": seen}} if seen else {}
        return self.JID in {j["job_id"] for j in sjw.overdue(now, beats)}

    def test_a_normal_weekday_gap_still_alerts(self):
        self.assertTrue(self._late(self._at(2, 16), self._at(2, 14, 30)))

    def test_friday_afternoon_is_held_not_broken(self):
        # Last pass 12:52, the window shuts at 13:00. Silence after that is the
        # job obeying its own gate.
        self.assertFalse(self._late(self._at(4, 14), self._at(4, 12, 52)))

    def test_saturday_is_silent_all_day_and_that_is_correct(self):
        self.assertFalse(self._late(self._at(5, 10), self._at(4, 12, 52)))
        self.assertFalse(self._late(self._at(6, 12), self._at(4, 12, 52)))

    def test_the_grace_covers_the_moment_the_window_lifts(self):
        # 13:00 Sunday: the window is open but the push has not taken a pass yet,
        # and first_by (07:30) is hours gone. Without the grace this fires one
        # false alert at 1pm every single Sunday.
        self.assertFalse(self._late(self._at(6, 13, 30), self._at(4, 12, 52)))

    def test_but_a_push_that_never_comes_back_does_alert(self):
        # Grace over, still nothing since Friday — now it is a real outage.
        self.assertTrue(self._late(self._at(6, 14, 30), self._at(4, 12, 52)))

    def test_a_push_that_resumed_after_the_hold_is_quiet(self):
        self.assertFalse(self._late(self._at(6, 14, 30), self._at(6, 14, 10)))


class TheRegistryStaysHonest(unittest.TestCase):

    def test_no_push_row_for_a_lucy_that_pushes_nobody(self):
        """Lucy 2 (11/2) and Lucy 4 (11/4) each kept a row after their offices
        left, and each posted a false "didn't run today" every morning."""
        from automations.applicant_push.offices import ROTATION_BY_MACHINE
        for jid, spec in sjw.JOBS.items():
            if jid.startswith("applicant_push"):
                with self.subTest(job=jid):
                    self.assertTrue(ROTATION_BY_MACHINE.get(spec["machine"]))

    def test_every_job_declares_what_silence_means(self):
        for jid, spec in sjw.JOBS.items():
            with self.subTest(job=jid):
                for field in ("name", "machine", "first_by", "watch_from",
                              "means", "fix"):
                    self.assertTrue(spec.get(field), f"{jid} is missing {field}")

    def test_the_wrappers_actually_beat(self):
        """A registry entry with no wrapper calling it is a job we THINK is
        watched and isn't — worse than not listing it.

        Two ways a wrapper can stamp a job. `--beat <jid>` names it outright.
        `--beat-machine <base>` is for one wrapper deployed to several runners:
        it appends the machine slug at run time, so the id it stamps on the box
        declared in this job's `machine` field must come back as exactly `jid`.
        Deriving it from the registry's OWN machine field is what keeps the
        second form honest — a key whose slug doesn't match the machine it
        claims to run on still fails here."""
        from pathlib import Path
        root = Path(sjw.__file__).resolve().parents[2]
        deploy = root / "deploy"
        blob = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                         for p in deploy.glob("*.sh"))
        # The one beat stamped from Python, not a wrapper: mini_control's read
        # lane (2026-10-19). Same rule — its base must resolve to the job id.
        poller = (root / "automations" / "day_orchestrator" /
                  "mini_control.py").read_text(encoding="utf-8", errors="replace")
        py_bases = re.findall(r'job_id_for_machine\("([A-Za-z0-9_]+)", mach\)', poller)
        for jid, spec in sjw.JOBS.items():
            with self.subTest(job=jid):
                if "--beat %s" % jid in blob:
                    continue
                bases = re.findall(r"--beat-machine\s+([A-Za-z0-9_]+)", blob) + py_bases
                derived = {sjw.job_id_for_machine(b, spec["machine"])
                           for b in bases}
                self.assertIn(
                    jid, derived,
                    f"no deploy wrapper stamps a heartbeat for {jid} — no "
                    f"`--beat {jid}`, and no --beat-machine base in deploy/*.sh "
                    f"({sorted(bases) or 'none found'}) resolves to it on "
                    f"{spec['machine']!r}")


    def test_every_wrapper_beat_is_a_registered_job(self):
        """The reverse of the test above, and the one that was missing.

        A beat whose id is not in JOBS is PRINTED as "unknown job" and thrown
        away: the wrapper looks watched, the registry says nothing, and the
        pass can stop for a week with nobody told. It has happened twice --
        `icd_onboarding_no_shows` (found 2026-11-22, unwatched since 11/16) and
        `second_round_contacts_evening` (found 2026-11-23, unwatched since it
        was installed on 11/17). Both were found by reading a log by hand,
        which is not a mechanism."""
        from pathlib import Path
        root = Path(sjw.__file__).resolve().parents[2]
        for wrapper in sorted((root / "deploy").glob("*.sh")):
            text = wrapper.read_text(encoding="utf-8", errors="replace")
            for jid in re.findall(r"--beat\s+([A-Za-z0-9_]+)", text):
                with self.subTest(wrapper=wrapper.name, job=jid):
                    self.assertIn(
                        jid, sjw.JOBS,
                        f"{wrapper.name} beats {jid!r}, which is not in "
                        f"silent_job_watch.JOBS — the beat is discarded as an "
                        f"unknown job, so nothing notices if that pass stops")


class EachQueueIsWatchedOnce(unittest.TestCase):
    """mini_control_<lucy>: the read lane beats every 10 min (2026-10-19, Lucy 1
    stopped polling and nothing said so). Lucy 3 watches Lucy 1 — the mini's
    own watcher can't report the mini dying — and every other row stays with
    the mini, so no outage is reported twice."""

    L1, L2 = "mini_control_lucy_1", "mini_control_lucy_2"
    DAY = "2026-10-21"

    def _late(self, now, watcher=None, **seen):
        return {j["job_id"] for j in sjw.overdue(now, _beats(**seen), watcher)}

    def test_a_queue_beating_every_ten_minutes_is_fine(self):
        now = _at(self.DAY, "10:00")
        fresh = now - dt.timedelta(minutes=10)
        self.assertNotIn(self.L1, self._late(now, "Lucy 3", **{self.L1: fresh}))

    def test_a_queue_silent_for_half_an_hour_is_late(self):
        now = _at(self.DAY, "10:10")
        self.assertIn(self.L1, self._late(now, "Lucy 3",
                                          **{self.L1: _at(self.DAY, "09:35")}))

    def test_lucy_1_is_lucy_3s_row_not_the_minis(self):
        now = _at(self.DAY, "10:10")
        stale = _at(self.DAY, "08:40")
        self.assertNotIn(self.L1, self._late(now, None, **{self.L1: stale}))
        self.assertIn(self.L2, self._late(now, None, **{self.L2: stale}))
        self.assertNotIn(self.L2, self._late(now, "Lucy 3", **{self.L2: stale}))

    def test_healthy_is_split_the_same_way(self):
        now = _at(self.DAY, "10:00")
        fresh = now - dt.timedelta(minutes=5)
        beats = _beats(**{self.L1: fresh, self.L2: fresh})
        self.assertIn(self.L1, sjw.healthy(now, beats, "Lucy 3"))
        self.assertNotIn(self.L1, sjw.healthy(now, beats))
        self.assertIn(self.L2, sjw.healthy(now, beats))

    def test_not_armed_before_the_pollers_have_the_code(self):
        now = _at("2026-10-19", "10:10")
        self.assertFalse(self._late(now, "Lucy 3", **{self.L1: None}))

    def test_a_machine_that_watches_nothing_does_nothing(self):
        self.assertEqual(sjw.watch_peers("Lucy 2", beats={}), 0)


class AnUnreadableSheetIsNotADeadPeer(unittest.TestCase):
    """2026-10-28: Lucy 3 posted "Mini Control queue (Lucy 1) — no sign of life
    since never" with Lucy 1 up. A failed read of the heartbeat tab came back
    as {} — "no row at all" — and the peer check alerted on it."""

    def test_a_failed_read_raises_when_strict(self):
        orig = sjw._ws
        def boom(create=False):
            raise RuntimeError("429 quota")
        sjw._ws = boom
        self.addCleanup(setattr, sjw, "_ws", orig)
        self.assertEqual(sjw.read_beats(), {})
        with self.assertRaises(RuntimeError):
            sjw.read_beats(strict=True)

    def test_watch_peers_posts_nothing_when_it_cannot_read(self):
        from unittest import mock
        from automations.day_orchestrator import notify
        from automations.shared import incident_thread as inc
        with mock.patch.object(sjw, "read_beats",
                               side_effect=RuntimeError("429 quota")), \
             mock.patch.object(notify, "_corrections_channel", return_value="C1"), \
             mock.patch.object(notify, "_incident_post") as post, \
             mock.patch.object(inc, "open_keys", return_value=[]), \
             mock.patch.object(inc, "resolve_if_open") as resolve:
            self.assertEqual(sjw.watch_peers("Lucy 3", now=_at("2026-10-28", "12:00")), 0)
        post.assert_not_called()
        resolve.assert_not_called()


class _FakeWs:
    """Just enough of a gspread Worksheet for beat() / read_beats()."""

    def __init__(self, recs, find_raises=False):
        self.recs, self.find_raises, self.appended = recs, find_raises, []

    def get_all_records(self):
        return self.recs

    def find(self, *_a, **_k):
        if self.find_raises:
            raise RuntimeError("429 quota")
        return None

    def append_row(self, row, **_k):
        self.appended.append(row)


class DuplicateRowsDontHideALiveJob(unittest.TestCase):
    """2026-10-19 ~19:00: a failed find made beat() append a second row for
    mini_control_lucy_2/3/4. Beats kept landing on the first row, the check read
    the stale bottom one, and three live queues were reported dead all night."""

    def _with(self, ws):
        orig = sjw._ws
        sjw._ws = lambda create=False: ws
        self.addCleanup(setattr, sjw, "_ws", orig)

    def test_the_newest_beat_wins_whatever_its_row(self):
        jid = "mini_control_lucy_4"
        self._with(_FakeWs([
            {"Job ID": jid, "Last Seen": "2026-10-20T07:38:02", "Machine": "m", "Status": "ok"},
            {"Job ID": jid, "Last Seen": "2026-10-19T19:09:05", "Machine": "m", "Status": "ok"},
        ]))
        self.assertEqual(sjw.read_beats()[jid]["last_seen"],
                         _at("2026-10-20", "07:38") + dt.timedelta(seconds=2))

    def test_a_failed_lookup_does_not_append_a_second_row(self):
        ws = _FakeWs([], find_raises=True)
        self._with(ws)
        self.assertFalse(sjw.beat("mini_control_lucy_4"))
        self.assertEqual(ws.appended, [])


if __name__ == "__main__":
    unittest.main()


# --- the same-day Apex add (2026-12-29) ---------------------------------

def test_the_same_day_apex_add_is_a_job_this_dict_knows():
    """THE THIRD TIME a beat went to an id this dict had never heard of.

    The two cases written out above cost one job its whole life and another
    two separate spells of invisibility. The same-day add joined them: it was
    installed on Lucy 3 on 2026-12-28, fired correctly at 19:10, and every
    beat printed "unknown job 'apex_same_day'" and was thrown away. An absent
    heartbeat and a heartbeat nothing listens to read exactly alike.
    """
    from automations.shared import silent_job_watch as S
    j = S.JOBS["apex_same_day"]
    assert j["machine"] == "Lucy 3"
    # fires 09:10-19:10, so the deadline is the first fire plus grace and the
    # window closes after the last one -- not a weekday-only job, people start
    # on Saturdays and the OBCL board week is Sun-Sat
    assert j["first_by"] == "10:10"
    assert j["active_until"] == "20:10"
    assert j["weekdays"] is None
    # what a silent day COSTS, in the terms the person reading the alert needs
    assert "TeleMapper" in j["means"]
    assert "install_apex_same_day_agent" in j["fix"]


def test_the_same_day_add_publishes_to_the_apex_card():
    """One card, many clocks: the hourly timer is the same report.

    With no mapping the resolver invents a library card from the unmapped id,
    and the 12/28 fires in fact published nothing at all.
    """
    from automations.day_orchestrator import hub_publish as H
    assert H._HUB_CARD["apex_same_day"] == "apex-new-starts"
