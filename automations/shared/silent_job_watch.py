"""Watch the jobs that deliberately publish NOTHING.

Most automations are watched by being seen: they write a Hub Activity row, the
Hub colours a card, and machine_digest's 10-minute watcher notices when a report
that normally runs today hasn't. A few jobs cannot join that scheme, and their
reasons are good ones:

  org_board_box_repull   `--no-manifest` is LOAD-BEARING. It re-pulls ONE section
                         of the Org Sales Board minutes before the 07:05 post, so
                         a SUCCESS here must not call mark_clean("org-sales-board")
                         (that would flip a genuinely INCOMPLETE 04:50 board green
                         and drop its retry button) and a FAILURE must not paint a
                         perfect board orange. Neither verdict is this run's to
                         give, so it gives none.

  blueink_completed_sweep  Fires seven times a day (08:15-20:15) to tick the
                         "Blue Ink" box for packets people have signed. Publishing
                         each fire would bury the run that actually matters —
                         Monday's send — under seven ticks a day.

Both therefore `exit 0` unconditionally and write no manifest and no Activity
row. That was always the intended trade for the FAILURE case: a late Box is a
normal morning, a missed tick costs a stale checkbox. What it also bought,
unintentionally, was silence for the case nobody accepted — the job not firing
AT ALL. On 2026-08-26 both showed on the Hub as "no run logged" (from phantom
cards, since deleted) while Slack said nothing, because the didn't-run watcher
builds its baseline from Activity rows and neither has ever written one. Megan:
"do something for this."

WHAT THIS IS. A heartbeat, and nothing more. Each job stamps one row — the same
row, overwritten — in a "Job Heartbeats" tab when it finishes. A checker asks one
question: has this job checked in when it should have? If not, it opens the
ordinary incident thread in #claudecorrections-and-requests, and closes it again
when the job checks back in.

WHAT THIS IS DELIBERATELY NOT. It gives no verdict on any report. It writes no
manifest, publishes no Activity row, colours no card and creates none. That
separation is the whole point: the reason these two are silent is that their
success and failure must not speak for their parent report, and a watchdog that
reintroduced that coupling would be the bug, not the fix.

WHY A SHARED SHEET AND NOT A LOCAL FILE. bg_check_sync/watchdog.py — the proven
version of this idea — keeps its heartbeat on disk and checks it from the same
machine. That cannot report the failure where the MACHINE is the thing that
stopped, and our two jobs live on different boxes (Blue Ink on Lucy 2, the BOX
top-off on the mini). One shared tab lets the single 10-minute watcher on the
mini cover both, and cover "Lucy 2 is dead" as well. Cost is nine one-row writes
a day; the tab never grows past one row per job.

TIMEZONE. Every machine in the fleet runs Central and the checker runs on the
mini, so beats and deadlines are compared in plain local time. If a runner ever
moves out of Central this needs revisiting — see the launchd TZ-drift note in
day_orchestrator.

  python -m automations.shared.silent_job_watch --beat <job_id> [--exit N]
  python -m automations.shared.silent_job_watch --check [--dry-run]
  python -m automations.shared.silent_job_watch --status
"""
from __future__ import annotations

import argparse
import datetime as dt
import socket
from typing import Dict, List, Optional

from automations.shared import fleet as _fleet

# 2026-10-29: the beats moved to their own small workbook ("LUCY FLEET -
# Heartbeats", see day_orchestrator/control_books.py). They used to share
# AUTOMATION MASTER with every Lucy's queue and the Hub activity log, and when
# Google slowed that one file down the beats froze with everything else.
# LEGACY_SHEET_ID is the old home — mirrored while machines still run old code.
LEGACY_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"   # AUTOMATION MASTER
SHEET_ID = "1GpXR5jfIEoTijp8uv9HBJAg0Q4d_iR5bdH5CvumRcyk"          # LUCY FLEET - Heartbeats


def _mirror() -> bool:
    try:
        from automations.day_orchestrator import control_books
        return bool(control_books.MIRROR_LEGACY_BEATS)
    except Exception:  # noqa: BLE001
        return True
TAB = "Job Heartbeats"
HEADERS = ["Job ID", "Last Seen", "Machine", "Status", "Note"]


def _hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


# The jobs that publish nothing, and what silence from each one MEANS. Adding a
# job here is the whole registration: the checker reads this table and nothing
# else.
#
#   first_by        local HH:MM by which a beat dated TODAY must exist. This is
#                   what catches a stall on the same morning instead of a day
#                   later — it is the job's first pass plus a real grace, not a
#                   guess derived from history.
#   max_gap_min     for a job that fires repeatedly: the longest quiet stretch
#                   allowed between beats, checked until `active_until`. Set it
#                   above the normal interval so ONE skipped pass is tolerated
#                   (the wrappers skip a pass on purpose when the previous one is
#                   still running) and two in a row is not.
#   weekdays        Python weekday(); None means every day.
#   watch_from      deployment grace. Before this date the job is not watched at
#                   all, so shipping the heartbeat does not immediately alert
#                   about the passes that ran before it existed.
JOBS: Dict[str, dict] = {
    "org_board_box_repull": {
        "name": "Org Sales Board — BOX top-off",
        "machine": "the mini",
        "first_by": "07:15",       # passes at 06:52 + 06:58, ~2-5 min each
        "max_gap_min": None,       # one opportunity a day; first_by covers it
        "active_until": None,
        "weekdays": None,          # every day, incl. weekends
        "watch_from": "2026-08-28",
        "means": ("the 07:05 board post and the emailed picture will carry "
                  "YESTERDAY's Box numbers, which is the exact thing this job "
                  "was written to stop. Nothing else breaks and nothing waits "
                  "on it."),
        "fix": "lucy rerun install_org_board_box_repull_agent",
    },
    "blueink_completed_sweep": {
        "name": "Blue Ink completed-sweep",
        "machine": "Lucy 2",
        # Runs 15 min ahead of every OBCL <- OwnerVille pass. Tue-Fri fire at
        # 07:45 too, but the watch keys on the 13:45 start so the morning-to-
        # afternoon gap (by design, 2026-09-22) never reads as a missed pass.
        "first_by": "14:45",       # first afternoon pass 13:45 + 60 min grace
        "max_gap_min": 150,        # hourly → 2.5h tolerates one skipped pass
        "active_until": "19:45",   # last pass 18:45 + grace
        "weekdays": None,
        "watch_from": "2026-08-28",
        "means": ("the \"Blue Ink\" checkboxes stop tracking who has signed, so "
                  "the OBCL will read stale until someone notices by hand. "
                  "Nothing is sent or lost — only the ticks go cold."),
        "fix": "lucy rerun install_blueink_sweep_agent --machine \"Lucy 2\"",
    },
    "apex_same_day": {
        "name": "New Starts \u2192 Apex (same day)",
        "machine": "Lucy 3",
        # Fires 11 times, 09:10-19:10, ten past because com.alphalete.obcl-ov-sweep
        # runs on the hour and is what ticks `Showed Up` -- the column this reads.
        "first_by": "10:10",       # first fire 09:10 + 60 min grace
        "max_gap_min": 150,        # hourly \u2192 2.5h tolerates one skipped pass
        "active_until": "20:10",   # last fire 19:10 + grace
        # EVERY DAY. People start Saturdays, and the OBCL board week is Sun-Sat.
        "weekdays": None,
        "watch_from": "2026-12-29",
        "means": ("somebody who turned up today does not reach Apex today. If "
                  "OwnerVille terminates them before the next pass lands, their "
                  "Apex record goes read-only through TeleMapper and NOTHING on "
                  "our side can set them Active afterwards -- which is exactly "
                  "the hole this job was written to close. They worked the days "
                  "they worked and still have to be paid for them."),
        "fix": "lucy rerun install_apex_same_day_agent --machine \"Lucy 3\"",
    },
    # (the per-machine icd_onboarding rows are built after this table)
    # WHO WAS MARKED NO IN APPLICANTSTREAM, the signal that somebody is not
    # starting. Its wrapper has beaten under this id since 2026-11-16 and this
    # dict did not know the name, so every beat printed "unknown job" and was
    # thrown away -- the heartbeat was a no-op for the whole of its life
    # (found 2026-11-22 while wiring the seed's).
    #
    # Which is the second time this job was invisible for the same reason. On
    # 2026-11-19 it fired at 19:30, met the hourly board run that owns :30,
    # skipped on its own overlap guard, and left one line in a skip log and no
    # heartbeat: "installed, scheduled, correct in every part, and never once
    # doing its job" (ff1f506). An absent heartbeat reads exactly like a job
    # nobody installed. A heartbeat nothing listens to reads the same way.
    #
    # 21:15, NOT the 19:30 that ff1f506 moved it off: 45 minutes past the last
    # board run of the day, still ahead of the 7:30am Blue Ink send, which is
    # the send this column stops. watch_from is the day of that move, not the
    # day it was installed -- before it, the job provably never completed a
    # pass, and watching those days would alert about a bug already fixed.
    "icd_onboarding_no_shows": {
        "name": "OBCL no-show walk (daily 21:15)",
        "machine": "Lucy 3",
        # 21:15 + up to 90 min waiting for the board run (the wrapper's
        # WAIT_MAX_S since 2026-12-30) + its own 45 min limit.
        "first_by": "23:30",
        "max_gap_min": None,       # one opportunity a day; first_by covers it
        "active_until": None,
        "weekdays": None,
        "watch_from": "2026-11-20",
        "means": ("nobody marked No in ApplicantStream is carried onto the "
                  "board, so a person who is NOT starting keeps their row "
                  "green, keeps getting paperwork, and counts in the week's "
                  "numbers as a start. It runs the evening before the 7:30am "
                  "Blue Ink send, which is the send this column stops -- so a "
                  "missed pass costs somebody a bundle they should not get."),
        "fix": ("lucy rerun install_icd_onboarding_no_shows_agent "
                "--machine \"Lucy 3\""),
    },
    # STEP 7 ON ITS OWN CLOCK (2026-11-22). `seed_names` is the seed with the
    # Showed Up half left off -- 49s against the full step's 7m01s -- so the
    # names land within 15 minutes of a BOB instead of within the hour. It
    # publishes NO Hub row (45 fires a day would drown the card and two
    # publishers for one card hide which half stopped), so this heartbeat is
    # the ONLY thing that can see it stop. What a stopped pass costs is time,
    # not data: the hourly board run seeds too, so the names arrive late
    # rather than never -- which is why it is worth watching and not worth
    # paging about. (It said "at :30" until 2026-11-25; the board moved to
    # the hour and the names moved to :05/:20/:50 to stop colliding with it.)
    # WEEK 3, NEVER OWNER SUBMITTED (2026-11-25). Weekly, and the only step
    # that takes somebody OFF the board without a person saying so -- which is
    # exactly why it is watched. A pass that stops firing does not break
    # anything visibly: the board simply goes on saying that a cohort which
    # drifted away three weeks ago is still onboarding, and the drug-test list
    # built from it orders tests for people who have gone. Silence is the
    # failure mode, so a heartbeat is the only thing that can see it.
    # THE WATCHER THAT EXISTS BECAUSE NOTHING WAS WATCHING (2026-11-25). A
    # background check or drug test that failed at an office machine used to
    # sit as "at office computer" until somebody opened the Office Admin page
    # -- and nobody sits on that page. This resolves them and DMs the office.
    # Its own silence is the failure mode twice over: if IT stops, nothing is
    # watching again and the admin is back to reloading a row.
    "office_send_watch": {
        "name": "Send watch — BGC/drug verdicts (:10/:25/:35/:55, 7am-9pm)",
        "machine": "Lucy 3",
        "first_by": "08:10",       # the 07:10 pass + 60 min grace
        "max_gap_min": 90,         # four an hour; 90 min of silence is a stop
        "active_until": "21:55",
        "weekdays": None,
        "watch_from": "2026-11-25",
        "means": ("a send that failed at an office machine tells nobody. The "
                  "admin believes the tests went out, nobody was invited, and "
                  "the first anybody hears of it is a start date with no "
                  "result."),
        "fix": ("lucy rerun install_office_send_watch_agent "
                "--machine \"Lucy 3\""),
    },
    "icd_onboarding_not_completed": {
        "name": "OBCL week-3 'not completed' mark (Mondays 07:40)",
        "machine": "Lucy 3",
        "first_by": "08:40",       # the one pass 07:40 + 60 min grace
        "max_gap_min": None,       # one opportunity a week; first_by covers it
        "active_until": None,
        "weekdays": (0,),          # Monday only
        "watch_from": "2026-11-25",
        "means": ("nobody is marked \"Onboarding Not Completed\", so a cohort "
                  "that never finished keeps reading as live on the board -- "
                  "and the week-3 drug-test list built from that board arrives "
                  "ticked for people who left, each order billed to the owner."),
        "fix": ("lucy rerun install_icd_onboarding_not_completed_agent "
                "--machine \"Lucy 3\""),
    },
    "icd_onboarding_seed_names": {
        "name": "OBCL seed (names, every 15 min)",
        "machine": "Lucy 3",
        "first_by": "07:00",       # first pass 06:00 + an hour of grace
        "max_gap_min": 75,         # 3 fires an hour -> one skipped hour is fine
        "active_until": "21:00",   # last pass 20:45 + grace
        "weekdays": None,
        # NOT ARMED, BECAUSE THE AGENT IS NOT INSTALLED ANYWHERE YET. Nothing
        # in onboarding goes live until the build is signed off, and a
        # "didn't run today" about a job nobody installed is the noise that
        # teaches people to ignore this whole report -- the same mistake as
        # reading a deploy/ plist as a running job. A date in the future means
        # `today < watch_from`, so the check skips it entirely.
        #
        # MOVE THIS TO THE DAY IT IS INSTALLED. The date below is a placeholder,
        # not a guess at a schedule. It was 2026-12-31 until that day arrived
        # and the watch armed itself over a job nobody had installed.
        "watch_from": "2099-12-31",
        "means": ("a new start brought on board today does not appear on the "
                  "OBCL extension until the hourly board run seeds at half "
                  "past. Nothing is lost and nothing is sent -- the office "
                  "just waits up to an hour to see the person instead of up "
                  "to fifteen minutes."),
        "fix": ("lucy rerun install_icd_onboarding_seed_names_agent "
                "--machine \"Lucy 3\""),
    },
    # THE 7PM 2ND-ROUND CLEANUP. It beat an id that was not in this registry
    # from the day it was installed, so every night's beat was printed as
    # "unknown job" and thrown away -- the pass could have stopped for a week
    # with nothing to say so. Found 2026-11-23 while reading its own logs.
    #
    # This is the ONE pass that TAKES CONTACTS OFF a phone, so a stopped pass
    # is quiet in both directions: nobody is removed, and nobody is told that
    # nobody was removed. It is also the pass whose rule is only true after
    # the day ends (a blank before 7pm means unmarked, not "no"), so there is
    # no second opportunity to catch up on later in the day.
    "second_round_contacts_evening": {
        "name": "2nd-round contacts, evening cleanup (daily 19:00)",
        "machine": "Lucy 1",       # the box holding the reception contacts tokens
        "first_by": "20:00",       # the one pass 19:00 + 60 min grace
        "max_gap_min": None,       # one opportunity a day; first_by covers it
        "active_until": None,
        "weekdays": None,          # second rounds are booked any day
        "watch_from": "2026-11-17",
        "means": ("second rounds that went nowhere keep their cards on the "
                  "owner's phone, and applicants brought on board keep being "
                  "counted as waiting. Nothing is sent and nothing is lost -- "
                  "the reception lists just stop being trimmed, and the "
                  "removal reasons for that day can never be recovered, "
                  "because the rule reads a blank the day after as the same "
                  "blank it read that evening."),
        "fix": ("lucy rerun install_second_round_contacts_evening_agent "
                "--machine \"Lucy 1\""),
    },
    "obcl_ov_sweep": {
        "name": "OBCL <- OwnerVille sweep",
        "machine": "Lucy 3",
        # Hourly 09:00-19:00 every day since 2026-12-02 (Tue-Fri also 08:00).
        # Was 14:00-19:00; mid-morning owner submits sat unmarked till 2pm.
        "first_by": "10:00",       # first pass 09:00 + 60 min grace
        "max_gap_min": 150,        # hourly → 2.5h tolerates one skipped pass
        "active_until": "20:00",   # last pass 19:00 + grace
        "weekdays": None,
        "watch_from": "2026-09-22",
        "means": ("the Digi Docs / Onboarding Quizzes / UID Request / Owner "
                  "Submit boxes stop ticking off OwnerVille, and nobody's Owner "
                  "Submit turns blue when they are ready. Nothing is sent or "
                  "lost — the OBCL just goes stale."),
        "fix": "lucy rerun install_obcl_ov_sweep_agent --machine \"Lucy 3\"",
    },
    # The push fires every 5 minutes, 07:00-22:00, rotating one ApplicantStream
    # office per tick, and is HELD Fri 1pm -> Sun 1pm (see `quiet` below). It
    # publishes a Hub row ONCE a day per office, so a card that went green at
    # 07:08 keeps reading green for the rest of the day no matter what. A missing
    # pass here is applicants sitting uncalled, which is the entire product, and
    # nothing else in the stack can see it: a stopped agent publishes nothing,
    # which is indistinguishable from a healthy morning.
    #
    # WHY THE QUIET HOOK IS NOT OPTIONAL HERE: on 2026-09-13 the diag tab showed
    # no walks since Friday 12:52 and it read exactly like a dead agent — it was
    # the weekend hold, working. An alert that cannot tell those two apart is
    # worse than no alert, because it trains you to ignore the real one.
    # applicant_push_lucy_2 left 2026-11-02: ROTATION_BY_MACHINE["Lucy 2"] has been
    # empty since 10/29, so the agent has nothing to beat for and this row
    # posted "didn't run" every day. Put it back if an office returns to Lucy 2.
    # applicant_push_lucy_4 left 2026-11-04, same reason as Lucy 2: Raf's three
    # went to his own MacBook on 11/3 (ROTATION_BY_MACHINE["Lucy 4"] is empty), so
    # the agent has nothing to beat for and this row alerted "didn't run" anyway.
    # Put it back if an office returns to a Lucy; the row is in git history.
    # NO Lucy 3 ROW. Lucy 3 works no push offices (ROTATION_BY_MACHINE), and a
    # heartbeat for an agent nobody installed would page about the absence of a
    # thing that was never there. The row is in git history at bd7979f if a
    # future split puts offices there.
}

# --- the watchdog is itself a silent job --------------------------------------
# com.alphalete.orchestrator-heartbeat is what notices that the 4am batch never
# started (Lucy 2, 2026-08-27: a conflicted autostash left schedule_config.json
# unparseable, the orchestrator died at 04:00:05 having run ZERO of its ~19
# reports, and nothing said so for four hours). It publishes nothing when it is
# happy — which is right, but it means an ABSENT watchdog and a healthy morning
# look identical. Exactly the hole this module exists to close, one level down.
#
# ONE KEY PER MACHINE (Megan 2026-08-27). beat() upserts a single row per job_id,
# so three machines sharing one id would overwrite each other and the tab would
# show whichever ran last — a green light for the whole fleet as soon as any one
# of them checked in, hiding the other two. Three ids, three rows, three
# independent deadlines.
#
# TWO PASSES A DAY (04:20 and 06:00, per the plist), so `--status` will normally
# show the 06:00 one: the row holds the LAST beat, not the first. first_by covers
# the 04:20 pass, which is the one that matters — 06:00 is already too late to be
# a warning about a 04:00 batch, it is just a second chance to record the beat.
# DERIVED FROM THE ROSTER (2026-09-17). Only machines actually ON the 4am clock
# get a heartbeat job — arming the watch on a box that was never given a batch
# pages every single morning about nothing, which is how a watchdog gets muted
# and then ignored when it is finally right. A machine joins by gaining a
# `morning_clock_since` date in automations/shared/fleet.py, and that same date
# becomes its `watch_from` below, so a newly-armed box gets one clean 04:20
# cycle to prove the wrapper landed before it can alert.
for _hb_machine in _fleet.MORNING_CLOCK_MACHINES:
    JOBS["orchestrator_heartbeat_%s" % _hb_machine.lower().replace(" ", "_")] = {
        "name": "Orchestrator heartbeat (%s)" % _hb_machine,
        "machine": _hb_machine,
        "first_by": "05:00",       # 04:20 pass + 40 min grace
        "max_gap_min": None,       # once a morning; first_by covers it
        "active_until": None,
        "weekdays": None,          # the batch runs every day, so this does too
        # Grace: the beat line ships in deploy/orchestrator_heartbeat.sh, which
        # every machine has to PULL. Each machine's own arm date, so a box added
        # later gets its own full day to take the wrapper and one clean 04:20
        # cycle to prove it, rather than alerting tomorrow about code that simply
        # had not landed yet.
        "watch_from": _fleet.heartbeat_watch_from(_hb_machine),
        "means": ("nothing is watching whether %s's 4am batch actually STARTED. "
                  "Reports are not necessarily broken — but if the batch dies "
                  "the way it did on 2026-08-27, the morning will look exactly "
                  "like a healthy one and nobody will be told." % _hb_machine),
        "fix": ("lucy rerun install_orchestrator_heartbeat_agent --machine "
                "\"%s\"" % _hb_machine),
    }
del _hb_machine

# --- the onboarding board, ONE ROW PER MACHINE ---------------------------------
# 2026-11-11: this was a single row keyed on one job id, and all three runners
# beat it. That hid exactly the failure it existed to catch -- the board was
# only ever installed on Lucy 3, so Lucy 1's steps (Contact Added, BG Status)
# and Lucy 2's (Blue Ink) had nothing running them at all, while Lucy 3's beat
# kept the row green for days. Contact Added and BG Status sat at 0 of 21 on
# Raf's live board and nothing said a word.
#
# Each step runs where its data is (icd_onboarding.run.STEPS_BY_MACHINE), so
# each box now stamps its own row and a stopped half is visible on its own.
try:
    from automations.icd_onboarding.run import STEPS_BY_MACHINE as _OB_STEPS
except Exception:                       # noqa: BLE001 -- never break the watch
    _OB_STEPS = {"Lucy 1": ("contacts", "sterling"), "Lucy 2": ("blueink",),
                 "Lucy 3": ("seed", "ownerville")}

# What stops filling when that box's half stops, in the words of the board.
_OB_MEANS = {
    "contacts": "Contact Added stops ticking",
    "sterling": "BG Status stops ticking, so a background-check result nobody "
                "reads looks like a check nobody has taken",
    "blueink": "Blue Ink stops ticking",
    "seed": "nobody new is put on the board at all",
    "ownerville": "Digi Docs, Onboarding Quizzes, Headshot Photo, UID Request "
                  "and Owner Submit stop ticking",
}

for _ob_machine, _ob_steps in sorted(_OB_STEPS.items()):
    JOBS["icd_onboarding_%s" % _ob_machine.lower().replace(" ", "_")] = {
        "name": "ICD onboarding board (%s: %s)" % (_ob_machine, ", ".join(_ob_steps)),
        "machine": _ob_machine,
        "first_by": "07:30",       # first pass 06:30 + 60 min grace
        "max_gap_min": 150,        # hourly -> 2.5h tolerates one skipped pass
        "active_until": "21:30",   # last pass 20:30 + grace
        "weekdays": None,
        # Every box gets a clean day from 2026-11-11, because the per-machine
        # beat ships in deploy/icd_onboarding.sh and each runner has to PULL it
        # -- including Lucy 3, which until now beat the old shared id.
        "watch_from": "2026-11-12",
        "means": ("%s on %s. The rest of the board carries on, which is what "
                  "makes this worth saying out loud: the printed sheets look "
                  "complete and people are chased for steps they have already "
                  "done." % (_OB_MEANS.get(_ob_steps[0], "part of the board "
                                           "stops filling"), _ob_machine)),
        "fix": ("lucy rerun install_icd_onboarding_agent --machine \"%s\""
                % _ob_machine),
    }
del _ob_machine, _ob_steps


# --- each runner's Mini Control queue -----------------------------------------
# 2026-10-19: Lucy 1 stopped taking ANY queued row at ~08:40 CT — both lanes,
# even a `ping` — and nothing said so; we found out an hour later because a
# rerun never started. The queue is how every remote fix reaches a runner, so a
# dead poller (or a dead box) is invisible until someone happens to wait on it.
#
# The READ lane stamps the beat (mini_control._maybe_pulse, every 10 min). Not
# the main lane: that one is serial and a legit rerun can hold it for an hour,
# which would read as "dead" exactly while it is working. The read lane answers
# in seconds whatever main is doing, so silence from it means the poller or the
# box is gone.
#
# WHO WATCHES. The 10-minute watcher (machine_digest --watch) lives on Lucy 1,
# so it cannot report Lucy 1 itself dying. `watched_by` hands that one row to
# Lucy 3's read lane (watch_peers); every other row stays with the mini.
_PULSE_WATCHER = {"Lucy 1": "Lucy 3"}
# ONLINE_RUNNERS, not RUNNERS: a Lucy is in the roster before it is set up (the
# walkthrough checks for it), and watching a box still in its box pages every
# 25 minutes about nothing. Its watch starts the day `online_since` says.
for _mc_machine in _fleet.ONLINE_RUNNERS:
    JOBS["mini_control_%s" % _mc_machine.lower().replace(" ", "_")] = {
        "name": "Mini Control queue (%s)" % _mc_machine,
        "machine": _mc_machine,
        "first_by": "00:30",       # beats all day; a quiet midnight is fine
        "max_gap_min": 25,         # beat every 10 min: two missed + slack
        "active_until": None,
        "weekdays": None,
        # The day the box came online (2026-10-20 for Lucy 1-4: one day to
        # pull + restart the pollers when this watch first shipped).
        "watch_from": _fleet.get(_mc_machine).online_since,
        "watched_by": _PULSE_WATCHER.get(_mc_machine),
        "means": ("%s is not taking anything from its Mini Control queue: "
                  "reruns, updates and fixes sent to it sit as 'queued' and "
                  "never start. Its scheduled reports may still run. Either the "
                  "machine is off / asleep / offline, or its queue poller died."
                  % _mc_machine),
        "fix": ("someone at %s: check it is on and online, then in Terminal: "
                "launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control "
                "&& launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control-read"
                " && launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control-text"
                % _mc_machine),
    }
del _mc_machine


def job_id_for_machine(base: str, machine: Optional[str] = None) -> str:
    """`base` + this machine's profile slug — the per-machine key for a job that
    runs on more than one runner. Lets ONE wrapper, deployed everywhere, stamp
    its own machine's row without knowing which box it is on."""
    if machine is None:
        try:
            from automations.shared import hub_identity
            machine = hub_identity.machine_name()
        except Exception:  # noqa: BLE001
            machine = socket.gethostname()
    return "%s_%s" % (base, str(machine).strip().lower().replace(" ", "_"))


# ------------------------------------------------------------------ the sheet
def _ws(create: bool = False, sheet_id: Optional[str] = None):
    """The heartbeat tab. `create=False` for every READ path: a checker that
    creates the thing it is checking would turn "this tab was never set up" into
    a silent pass, which is the failure mode this whole module exists to end.
    Only beat() — a job proving it ran — is allowed to bring the tab into being."""
    from automations.recruiting_report.fill import open_by_key
    import gspread as _gs
    sh = open_by_key(sheet_id or SHEET_ID)
    try:
        return sh.worksheet(TAB)
    except _gs.WorksheetNotFound:
        if not create:
            raise
        ws = sh.add_worksheet(title=TAB, rows=50, cols=len(HEADERS))
        ws.update([HEADERS], "A1:E1")
        return ws


def beat(job_id: str, *, ok: bool = True, note: str = "") -> bool:
    """Record that `job_id` just finished. Upserts ONE row, so the tab stays the
    size of JOBS however many times a day the job fires.

    Best-effort and silent by contract: a job must never fail, and must never
    change its exit code, because it could not reach the heartbeat sheet. The
    caller is a wrapper that already `exit 0`s unconditionally."""
    row = [job_id, dt.datetime.now().isoformat(timespec="seconds"),
           socket.gethostname(), "ok" if ok else "failed", note]
    landed = _beat_into(SHEET_ID, job_id, row)
    if _mirror():
        _beat_into(LEGACY_SHEET_ID, job_id, row)
    return landed


def _beat_into(sheet_id: str, job_id: str, row: list) -> bool:
    try:
        from automations.recruiting_report.fill import _retry
        ws = _ws(create=True, sheet_id=sheet_id)
        # A find that FAILED (a 429, a blip) is not "no row yet": appending then
        # leaves a second row for the job, the beat keeps landing on the first,
        # and the stale copy sits there. 2026-10-19 ~19:00 that duplicated
        # mini_control_lucy_2/3/4 and all three read as dead for 13 hours while
        # beating every 10 min. Skip this beat instead; the next one retries.
        found = _retry(lambda: ws.find(job_id, in_column=1))
        if found:
            _retry(lambda: ws.update([row], "A%d:E%d" % (found.row, found.row),
                                     value_input_option="RAW"))
        else:
            _retry(lambda: ws.append_row(row, value_input_option="RAW"))
        return True
    except Exception:  # noqa: BLE001 — never let a heartbeat sink its job
        return False


def read_beats(strict: bool = False) -> Dict[str, dict]:
    """{job_id: {'last_seen': datetime|None, 'machine': str, 'status': str}}.

    `strict=True` raises when the tab cannot be read instead of returning {}.
    watch_peers needs that: on 2026-10-28 a failed read on Lucy 3 turned into
    "Mini Control queue (Lucy 1) — no sign of life since never" while Lucy 1
    was up, because {} reads as "no row at all". A row that is really missing
    still comes back absent and still alerts."""
    out: Dict[str, dict] = {}
    try:
        recs = _ws().get_all_records()
    except Exception:  # noqa: BLE001
        recs = None
    if _mirror():
        # Merge the old tab: a machine still on old code beats only there. The
        # newest beat per job wins below, so a job beating in both reads once.
        try:
            old = _ws(sheet_id=LEGACY_SHEET_ID).get_all_records()
        except Exception:  # noqa: BLE001
            old = None
        if old is not None:
            recs = (recs or []) + old
    if recs is None:
        if strict:
            raise RuntimeError("heartbeat tab unreadable")
        # No tab yet, or the sheet is unreachable. Returning {} means every job
        # reads as "never checked in", which `overdue()` reports as overdue past
        # its deadline — loud, and correct: we genuinely cannot tell whether
        # these ran. `watch_from` is what keeps that from firing on day one.
        return out
    for r in recs:
        jid = str(r.get("Job ID") or "").strip()
        if not jid:
            continue
        try:
            seen = dt.datetime.fromisoformat(str(r.get("Last Seen") or "").strip())
        except Exception:
            seen = None
        # Duplicate rows (see beat) — the NEWEST beat is the truth, not the
        # bottom row.
        prev = out.get(jid)
        if prev and prev["last_seen"] and (seen is None or seen < prev["last_seen"]):
            continue
        out[jid] = {"last_seen": seen,
                    "machine": str(r.get("Machine") or ""),
                    "status": str(r.get("Status") or "").strip().lower(),
                    # mini_control's pulse carries "batch=running|idle@<utc>"
                    # here, which routing.py reads (2026-10-21).
                    "note": str(r.get("Note") or "").strip()}
    return out


# ----------------------------------------------------------------- the check
def overdue(now: Optional[dt.datetime] = None,
            beats: Optional[Dict[str, dict]] = None,
            watcher: Optional[str] = None) -> List[dict]:
    """Jobs that should have checked in by now and haven't.

    Two independent ways to be late, because the two jobs fail differently:
    a once-a-morning job is late when TODAY has produced no beat by its
    deadline, and a repeating job is late when it has gone quiet for longer
    than its cadence allows. Either one alone would miss the other's stall.

    `watcher` picks whose rows these are: None = the mini's machine_digest
    (every job without a `watched_by`), "Lucy 3" = only the rows handed to it.
    One owner per row, so a dead Lucy 1 is reported once, not twice."""
    now = now or dt.datetime.now()
    beats = read_beats() if beats is None else beats
    today = now.date()
    late: List[dict] = []
    for jid, spec in JOBS.items():
        if spec.get("watched_by") != watcher:
            continue
        wd = spec.get("weekdays")
        if wd is not None and now.weekday() not in wd:
            continue
        # A job may decline to run on purpose for part of the week — the
        # applicant push is held Fri 1pm -> Sun 1pm (Carlos 2026-09-04) and exits
        # 75 HELD on every tick in between. `weekdays` cannot say that: the
        # window starts and ends mid-day. Without this hook the heartbeat would
        # page every single weekend for a job doing exactly what it was told.
        #
        # The GRACE is the other half. The moment the window lifts, the job has
        # not beaten today and `first_by` has long passed, so a bare quiet check
        # would fire one alert at 1pm Sunday every week. Probing the window
        # `quiet_grace_min` ago keeps the job unwatched until it has had that
        # long to take its first pass — twelve ticks, for a 5-minute job.
        quiet = spec.get("quiet")
        if quiet is not None:
            grace = dt.timedelta(minutes=int(spec.get("quiet_grace_min", 60)))
            try:
                if quiet(now) or quiet(now - grace):
                    continue
            except Exception:  # noqa: BLE001 — a broken hook must not mute the job
                pass
        try:
            if today < dt.date.fromisoformat(spec["watch_from"]):
                continue                      # not armed yet — deployment grace
        except Exception:
            pass
        seen = (beats.get(jid) or {}).get("last_seen")

        # 1) Nothing today by the deadline.
        if now.time() >= _hm(spec["first_by"]):
            if seen is None or seen.date() < today:
                late.append({**spec, "job_id": jid, "last_seen": seen,
                             "why": "no run today by %s" % spec["first_by"]})
                continue

        # 2) Repeating job that has gone quiet mid-day.
        gap = spec.get("max_gap_min")
        until = spec.get("active_until")
        if gap and seen is not None and (not until or now.time() <= _hm(until)):
            quiet = (now - seen).total_seconds() / 60.0
            if quiet > gap and now.time() >= _hm(spec["first_by"]):
                late.append({**spec, "job_id": jid, "last_seen": seen,
                             "why": "no run for %d min (allowed %d)"
                                    % (int(quiet), gap)})
    return late


def _last_due_day(spec: dict, now: dt.datetime) -> Optional[dt.date]:
    """The latest day whose deadline has already passed for this job, or None
    when none has since it was armed (`watch_from`)."""
    try:
        armed = dt.date.fromisoformat(spec["watch_from"])
    except Exception:  # noqa: BLE001
        armed = None
    day = now.date()
    if now.time() < _hm(spec["first_by"]):
        day -= dt.timedelta(days=1)
    wd = spec.get("weekdays")
    for _ in range(7):
        if armed and day < armed:
            return None
        if wd is None or day.weekday() in wd:
            return day
        day -= dt.timedelta(days=1)
    return None


def healthy(now: Optional[dt.datetime] = None,
            beats: Optional[Dict[str, dict]] = None,
            watcher: Optional[str] = None) -> List[str]:
    """Job ids that are currently checking in as they should — the set whose
    incident threads should be closed.

    "Not overdue" is not enough. overdue() only asks about TODAY, so at
    midnight a job that missed its 22:15 deadline stopped being late and its
    ticket was closed as "checking in on schedule again" — the OBCL no-show
    walk missed 12/27, 12/28 and 12/29 (2026) and was called RESOLVED each
    morning. The beat has to be from the last day the job was due, or later."""
    now = now or dt.datetime.now()
    beats = read_beats() if beats is None else beats
    bad = {j["job_id"] for j in overdue(now, beats, watcher)}
    good: List[str] = []
    for j, spec in JOBS.items():
        if spec.get("watched_by") != watcher or j in bad:
            continue
        seen = (beats.get(j) or {}).get("last_seen")
        if not seen:
            continue
        due = _last_due_day(spec, now)
        if due is not None and seen.date() < due:
            continue
        good.append(j)
    return good


def watch_peers(me: str, *, now: Optional[dt.datetime] = None,
                beats: Optional[Dict[str, dict]] = None,
                dry_run: bool = False) -> int:
    """The check for the rows this machine watches (`watched_by == me`).

    Runs from mini_control's read lane on that machine. Same incident key and
    channel as machine_digest uses (`standalone-<job_id>`), opened ONCE — a
    still-open key is left alone, so a 10-minute cadence never spams the
    thread — and closed again the moment the beat is current. Returns how many
    alerts it opened. Never raises: the poller calling it must keep polling."""
    if not any(s.get("watched_by") == me for s in JOBS.values()):
        return 0
    try:
        from automations.day_orchestrator import notify, registry as _reg
        from automations.shared import incident_thread as inc
        cfg = _reg.load_config()
        ch = notify._corrections_channel(cfg)
        if not ch:
            return 0
        now = now or dt.datetime.now()
        if beats is None:
            try:
                beats = read_beats(strict=True)
            except Exception as e:  # noqa: BLE001
                # Could not read the sheet — that says nothing about the peer.
                # Skip this round; the next pulse (10 min) checks again.
                print("watch_peers(%s): heartbeat sheet unreadable, skipping "
                      "this check: %s: %s" % (me, type(e).__name__, str(e)[:120]))
                return 0
        open_now = set(inc.open_keys())
        opened = 0
        for job in overdue(now, beats, watcher=me):
            key = "standalone-%s" % job["job_id"]
            if key in open_now:
                continue
            seen = job["last_seen"]
            last = "never" if seen is None else seen.strftime("%a %H:%M")
            title = (":rotating_light: *%s* — no sign of life since %s"
                     % (job["name"], last))
            notify._incident_post(
                cfg, key=key, title=title,
                body=["*What it means:* %s" % job["means"]],
                details=["*Fix:* %s" % job["fix"],
                         "_Checked from %s. This closes itself when %s checks "
                         "in again._" % (me, job["machine"])],
                followup=[title], label="*%s*" % job["name"],
                dry_run=dry_run, tag=key)
            opened += 1
        for jid in healthy(now, beats, watcher=me):
            inc.resolve_if_open("standalone-%s" % jid,
                                what="*%s* is checking in again"
                                     % JOBS[jid]["name"],
                                channel=ch, dry_run=dry_run)
        return opened
    except Exception as e:  # noqa: BLE001 — a watcher hiccup must not stop polling
        print("watch_peers(%s) failed: %s: %s" % (me, type(e).__name__, e))
        return 0


# ------------------------------------------------------------------- runners
def _fmt_seen(seen: Optional[dt.datetime]) -> str:
    return "never" if seen is None else seen.strftime("%a %-d %b %H:%M")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="silent_job_watch")
    ap.add_argument("--beat", metavar="JOB_ID",
                    help="record that this job just finished")
    ap.add_argument("--beat-machine", metavar="BASE_ID",
                    help="like --beat, but for a job that runs on SEVERAL "
                         "machines: appends this machine's profile slug, so one "
                         "wrapper deployed everywhere stamps its own row "
                         "(orchestrator_heartbeat -> orchestrator_heartbeat_lucy_2)")
    ap.add_argument("--exit", type=int, default=0,
                    help="the job's exit code (non-zero records a failed beat)")
    ap.add_argument("--note", default="")
    ap.add_argument("--check", action="store_true",
                    help="print which jobs are overdue (read-only)")
    ap.add_argument("--status", action="store_true",
                    help="print every job's last check-in")
    args = ap.parse_args(argv)

    job_id = args.beat
    if args.beat_machine:
        # Resolved HERE, on the machine that ran the job — the wrapper is one
        # file on three runners and must not carry a hardcoded id.
        job_id = job_id_for_machine(args.beat_machine)
    if job_id:
        if job_id not in JOBS:
            print("unknown job %r — known: %s" % (job_id, ", ".join(sorted(JOBS))))
            return 1
        ok = beat(job_id, ok=(args.exit == 0), note=args.note)
        print("heartbeat %s for %s" % ("recorded" if ok else "FAILED", job_id))
        return 0                      # never non-zero: the caller must not care

    if args.status or args.check:
        beats = read_beats()
        now = dt.datetime.now()
        late = {j["job_id"]: j
                for w in {s.get("watched_by") for s in JOBS.values()}
                for j in overdue(now, beats, w)}
        for jid, spec in sorted(JOBS.items()):
            seen = (beats.get(jid) or {}).get("last_seen")
            flag = ("OVERDUE — %s" % late[jid]["why"]) if jid in late else "ok"
            print("  %-30s last %-18s %s" % (jid, _fmt_seen(seen), flag))
        if args.status:
            # A clock time here past the job's first_by is NOT by itself late, and
            # reading it that way costs a morning (Megan 2026-08-27: this column
            # said 07:20 against a 07:15 deadline while the job was in fact fine).
            # beat() keeps ONE row per job, so a job that fires more than once a
            # day overwrites its own row and this shows the LAST pass — today's
            # box re-pull met 07:15 on its 06:52 pass at 06:55, then a slow 06:58
            # pass stamped 07:20 over it. Use the `ok` / `OVERDUE` flag, which is
            # what overdue() actually computes: a same-DAY beat clears first_by.
            print("\n  'last' = most recent beat. A job with several passes a day"
                  "\n  overwrites its own row, so this can be a later pass than the"
                  "\n  one that made the deadline — trust the flag, not the clock.")
        if args.check and late:
            print("\n%d job(s) overdue." % len(late))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
