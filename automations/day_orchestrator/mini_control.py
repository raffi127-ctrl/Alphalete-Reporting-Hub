"""Remote control for the mini — a Google-Sheet command queue the mini polls.

Instead of emailing Megan a copy-paste fix block when a report glitches, Eve
(or Megan, or the orchestrator) drops a fix request into a "Mini Control" tab;
the mini polls the tab and AUTO-RUNS known-safe actions, writing the result
back. No SSH, no open ports, no network setup — both sides already auth to
Google Sheets, so it works across any network and is fully auditable (Megan
2026-06-26: "Eve should be able to remotely control the mini to fix the
glitches"; chose the easiest / least-likely-to-fail path + auto-run).

SAFETY: only WHITELISTED actions run (ACTIONS below) — NEVER arbitrary shell.
Each action has a timeout; a per-day cap guards against a runaway loop. The tab
is the audit log; every run writes its result back.

Tab columns:  Queued At · Action · Args · By · Status · Result · Finished At
Status flows  queued -> running -> done | failed.  Only 'queued' rows run.

Actions:
  rerun <report_id>     re-run one orchestrator report (today's common fix)
  update                git pull the latest code onto the mini (remote deploy)
  git_status            READ-ONLY: branch, HEAD, local edits, what blocks a pull
  git_diff [path]       READ-ONLY: the CONTENT of this machine's uncommitted
                        edits (git_status gives names only). Use before pulling
                        machine-only code back into the repo.
  git_stash [label]     park uncommitted TRACKED edits so a blocked update can
                        run. Recoverable (git stash pop); never discards.
  purge_login_test_profile   delete the leftover .ov_login_test scratch Chrome
                        profile (the one thing git_stash/git_recover won't touch)
  set_meta_token <tok>  install/refresh the brand-audit Meta page token in keys.json
  set_cloudflare_token <tok>   install Lucy's Cloudflare key (office websites +
                        their domain settings) in keys.json. Args auto-redacted.
  set_doubleentry_creds <user> <pass>   install the doubleentry.com financial
                        login into ownerville-creds.json + verify it by signing
                        in. The Args cell is auto-redacted when the row finishes.
  set_appstream_creds <user> <pass>   install the PRIMARY AppStream login into
                        ownerville-creds.json (merged, never clobbering the
                        ownerville pair) + verify by really logging in. Args
                        auto-redacted. The alt-account twin is
                        set_appstream_alt_creds.
  set_slack_token <tok> install/refresh the 'Lucy' Slack BOT token (xoxb-…) on this machine
  set_slack_user_token <tok>  install the 'Lucy' USER token (xoxp-…) — the one
                        channel/thread posts actually use. Args auto-redacted.
  slack_whoami          READ-ONLY: which Slack ACCOUNT this machine's user token
                        belongs to (so you know which app to edit at
                        api.slack.com/apps) + whether it has `users:read`.
                        Prints scopes, never the token.
  set_office_slack_token <office_key> <xoxb>  install a per-office WORKSPACE bot
                        token for an office whose channel is in a non-AO Slack
                        workspace (e.g. trang → FRESH SUCCESS). Args auto-redacted.
  set_dd_bot_token <tok>  install Jiraiya's BOT token (xoxb-…) — the always-on
                        listener that serves /dd + the Promotion Check-In buttons
  set_dd_app_token <tok>  install Jiraiya's APP-LEVEL token (xapp-…) for Socket Mode
  set_gbp_token <json>  install the Google Business Profile OAuth token (gbp-token.json contents)
  set_gdocs_token <json>  install the Google Docs OAuth token (gdocs-token.json
                        contents) so the Sunday rep shout-out can write the
                        Monday ATMO print unattended
  set_gmail_token <json>  install the gmail.compose token (gmail-token.json contents)
                        so draft-creating reports (captainship_drafts) can run
                        unattended. Verifies the mailbox is alphaletereporting@.
  set_alphalete_app_password <pw>  install the alphaletereporting@ Gmail APP
                        PASSWORD — the one credential every emailing report
                        shares (SMTP sends + IMAP inbox reads). Push it here
                        after rotating that account's password, which revokes
                        the old one. Verifies SMTP + IMAP. Args auto-redacted.
  applicant_key [remove]  is the Applicant Tracker service-account key on THIS
                        machine? `remove` deletes it + every .bak copy. Never
                        prints key material. Re-push with
                        set_applicant_service_account.
  set_ownerville_state <json>  install an ownerville browser session
                        exported on another machine (the contents of
                        .ownerville_storage_state.json). Unpauses a runner
                        whose session went stale WITHOUT anyone getting to
                        its screen. Verified reuse-only; Args auto-redacted.
  restart_holder        relaunch the ownerville session-holder LaunchAgent.
                        Recovers a DISABLED agent too (enable → kickstart,
                        bootstrap if launchd says 'could not find service')
  reseed_appstream      open the AppStream login (a human clears Cloudflare)
  sheets_login [check]  the Sales Board screenshot profile: 'check' probes it
                        headlessly; bare opens the Google login for a human
  set_sheets_cookies <json>  replay an exported Google session into that
                        profile, for a runner nobody can sit at. Source it with
                        `sheet_shot export-cookies` on a signed-in machine.

CLI:
  python -m automations.day_orchestrator.mini_control --loop      # on the mini
  python -m automations.day_orchestrator.mini_control --once
  python -m automations.day_orchestrator.mini_control --enqueue rerun daily_focus

  --dry-run / --sandbox steer THIS tool, and ONLY on the poll side (--loop/--once):
      --dry-run    poll + show what WOULD run, execute nothing
      --sandbox    use the "Mini Control TEST" tab (build/verify safely)

  Everything after `--enqueue <action>` is captured VERBATIM (argparse.REMAINDER)
  and passed through to the report, so a report's OWN flags reach it — crucially
  `--dry-run` there runs the REPORT dry (it is NOT swallowed by the poll-side
  --dry-run above). e.g.
      --enqueue rerun resume_pushing --dry-run   # dry-runs the REPORT (safe probe)
      --enqueue rerun daily_metrics --only churn
  Control flags (--machine/--by/--sandbox) are hoisted out first, so they still
  route mini_control itself even when typed AFTER the action.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

# The → / ✓ / ⚠ characters this module prints are not encodable in the Windows
# console's cp1252 default, and `enqueue` prints one AFTER it has already
# appended the row. So `--enqueue update` from Windows queued the job and THEN
# died with UnicodeEncodeError — the traceback said the deploy failed when it
# had actually worked, which is the worst possible way to be wrong about a
# deploy (Eve 2026-08-17). Same guard as opt_phase_carlos / run.py.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import gspread

from automations.recruiting_report import fill as _fill
from automations.day_orchestrator import registry
from automations.day_orchestrator import routing
from automations.day_orchestrator import control_books

REPO_ROOT = Path(__file__).resolve().parents[2]
# The control tab lives on the same workbook as Hub Activity (the orchestrator's
# existing coordination sheet — reuse the auth, one place to look).
CONTROL_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
CONTROL_TAB = "Mini Control"
SANDBOX_TAB = "Mini Control TEST"
HEADERS = ["Queued At", "Action", "Args", "By", "Status", "Result", "Finished At"]

# WHO QUEUED THE ROW BEING RUN (Megan 2026-08-20). The action handlers all take
# `(args)` and nothing else — forty of them — so rather than re-sign every one,
# poll_once parks the current row's By value here for the duration of the call.
# Only _action_rerun reads it, and only to answer one question: is a person on
# this, or is a watchdog? That decides whether the report's alert thread gets the
# :pending: mark, and marking a thread nobody is working is exactly what made
# #claudecorrections unreadable.
AUTO_BY_PREFIX = "auto:"
# By values code has always written for itself, from before AUTO_BY_PREFIX
# existed. Kept as a literal list because these rows are already in the Sheet;
# new automated callers use enqueue(auto=True) instead of growing this.
_AUTO_BY = {"appstream_watch", "tableau_screenshots", "b2b_dispositions",
            "orchestrator", "day_orchestrator", "mini", "lucy"}
_CURRENT_BY = ""
# poll_once parks (worksheet, row number) of the row it is running here, so a
# long rerun can look at its OWN row while it runs and stop if a person set it to
# 'canceled' (see _current_row_canceled). None between rows.
_CURRENT_ROW = None


def is_manual(by: str = "") -> bool:
    """Did a PERSON queue this row? Falls back to the row poll_once is running.

    Unknown / empty answers False. That is the safe direction: the cost of
    guessing wrong toward "auto" is a missing ⏳ on a thread someone is working;
    the cost of guessing wrong toward "manual" is the false ⏳ this whole change
    exists to stop — and incident_thread's own rule is that a missed mark is much
    the cheaper mistake."""
    who = (by or _CURRENT_BY or "").strip()
    if not who or who.lower().startswith(AUTO_BY_PREFIX):
        return False
    return who.lower() not in _AUTO_BY


def _who_is_here() -> str:
    """The By name for a row queued from THIS machine with none given: MINI_BY,
    else the account's first name, else "Lucy" on a Lucy box (see enqueue)."""
    try:
        from automations.shared.incident_thread import operator_name
        return operator_name()
    except Exception:  # noqa: BLE001 — unknown answers "not a person"
        return ""


# Don't auto-run more than this many SIDE-EFFECTING fixes in one day — a guard
# against a runaway loop (a fix that re-queues itself, a stuck report). Hitting
# the cap pauses auto-run and leaves the rows queued for a human to look at.
# Only the runaway-risk actions count (see PLUMBING_ACTIONS); a hands-on deploy
# day with lots of update/restart/pip_install churn shouldn't trip it.
DAILY_AUTORUN_CAP = 100
#: A cap RAISED FOR ONE DAY, and only for that day (Megan 2026-09-23).
#:
#: A backfill is a legitimate reason to blow past 100: Eve queued ~90
#: `rerun ad_photo_threads` rows that afternoon (ten offices x eight dates) and
#: the last 19 parked at the cap with the rest of the day's ordinary traffic
#: already spent. The cap is there to bound a RUNAWAY -- a report re-queuing
#: itself -- not to stop a person who has decided to re-post ten offices.
#:
#: DATED, so it cannot become the new normal by being forgotten. The file
#: carries the day it was set for and is ignored on any other, which is the
#: whole difference between "raise it for today" and "raise it": tomorrow the
#: guard is back at 100 with nobody having to remember to put it back.
_CAP_OVERRIDE_PATH = (Path.home() / ".config" / "recruiting-report"
                      / "autorun_cap.json")
#: Above this a typo is likelier than an intention. 1000 rows at even a minute
#: each is more than a day.
MAX_AUTORUN_CAP = 1000


def _daily_cap() -> int:
    """Today's cap: DAILY_AUTORUN_CAP unless a dated override raises it.

    Best effort in both directions -- an unreadable or stale file means the
    normal cap, never no cap. A missing guard is how a loop runs all night.
    """
    try:
        raw = json.loads(_CAP_OVERRIDE_PATH.read_text())
        if str(raw.get("day", "")) != dt.date.today().isoformat():
            return DAILY_AUTORUN_CAP
        cap = int(raw.get("cap") or 0)
    except Exception:  # noqa: BLE001
        return DAILY_AUTORUN_CAP
    if cap <= DAILY_AUTORUN_CAP:
        return DAILY_AUTORUN_CAP        # an override may only ever RAISE it
    return min(cap, MAX_AUTORUN_CAP)
# Bounded, idempotent operational actions — NOT runaway risks, so they don't burn
# the daily budget (a multi-person deploy day generates lots of these). The
# budget is meant to bound repeated REPORT runs (rerun), not deploy plumbing.
PLUMBING_ACTIONS = {"ping", "screendrive", "update", "restart_poller", "restart_holder",
                    # Quits + reopens Messages; sends nothing.
                    "restart_messages",
                    # Ends one stuck report; bounded, nothing re-runs.
                    "kill_report",
                    # Raises TODAY's cap. Exempt because the cap is already
                    # reached when you need it -- a lock with the key inside.
                    "set_autorun_cap",
                    "restart_orchestrator",
                    # Swaps the Lucys' peer-rescue keys; idempotent.
                    "peer_keys_sync",
                    # Reloads the Jiraiya listener's CODE. Plumbing for the
                    # same reason as the two below: `update` alone leaves that
                    # long-lived process serving pre-update modules, and the
                    # rerun that used to be the only fix is capped — so a
                    # cap-hit day left Slack stale with no way out.
                    "restart_jiraiya",
                    # Installs the read lane. Plumbing, so a cap-hit day — the
                    # exact day you most want fast reads — can still deploy it.
                    "install_mini_control_read", "install_mini_control_text",
                    "install_enrollment_pending",
                    "pip_install", "playwright_install",
                    # Pinning Chrome is deploy plumbing: it must run on a
                    # cap-hit day, which is exactly the day Chrome broke.
                    "install_pinned_chrome",
                    "set_applicant_service_account",
                    "applicant_key", "watch_test", "diag", "set_sleep",
                    # Writes a one-line identity marker, whitelisted and
                    # idempotent — re-running it is a no-op, not a second write.
                    "set_machine_profile",
                    # Deploy plumbing, like update: bounded (it refuses anything
                    # not already on origin/main) and idempotent (a commit this
                    # runner already has is a no-op). A hotfix day must not spend
                    # the budget meant for bounding repeated REPORT runs.
                    "cherry_pick",
                    "set_slack_token", "set_office_slack_token",
                    "set_gbp_token", "set_gdocs_token", "set_gmail_token",
                    "set_cloudflare_token",
                    "set_dd_bot_token", "set_dd_app_token", "install_jiraiya",
                    "set_contacts_token", "set_contacts_ro_token",
                    "set_credico_state", "set_ownerville_state",
                    "set_alphalete_app_password", "set_lucysterling_app_password",
                    "set_appstream_state", "set_appstream_alt_state",
                    "appstream_promote_alt",
                    "post_note", "signin_ask",
                    "sheets_login", "set_sheets_cookies", "sheets_whoami",
                    # Same reason as sheets_login: a human-cleared login is
                    # bounded and idempotent, and the day you need it is the
                    # day something is already broken.
                    "blueink_login",
                    "slack_whoami", "set_slack_user_token",
                    "clear_untracked", "set_doubleentry_creds", "messages_diag",
                    "set_appstream_creds",
                    "fda_check", "stage_img_test", "shortcuts_probe", "reveal_python",
                    "nsf_screenshot_diag", "nsf_status",
                    # Bookkeeping on an alert thread — a reaction and a line in
                    # a thread. Bounded, idempotent, and the laptops hand these
                    # here BECAUSE only the mini is Lucy, so they must not eat
                    # the report budget.
                    "incident_resolve", "incident_working", "incident_unmark",
                    "incident_waiting",
                    "incident_triage", "incident_close_stranded",
                    "find_group",
                    # Audit-bot window (Lucy 1): a listing, a file copy into
                    # output/logs, and one bounded move-aside. Diagnosing a
                    # crash-looping bot must not spend the report budget.
                    "audit_bot_ls", "audit_bot_peek", "audit_bot_quarantine",
                    "audit_bot_snapshot", "audit_bot_deploy",
                    # A HAND-SENT TEXT IS NOT REPORT CHURN: one message per row,
                    # typed by a person. On 2026-09-23 the cap (hit by a day of
                    # log reads + a backfill) held Khalil's group test until
                    # midnight. These run regardless.
                    "textgroup", "textgroup_image"}
# READ-ONLY diagnostics. They look at a log, the repo, or Slack and change
# NOTHING, so like plumbing they don't burn the budget — the cap exists to bound
# repeated REPORT runs, and _autoruns_today's own docstring says "side-effecting".
#
# WHY THIS IS SPLIT OUT (2026-08-13): the mini hit 100/100 by mid-afternoon and
# started leaving every rerun queued. 55 of those 100 rows were reads — 39
# logtail, 8 git_status, 3 slack_channel, 3 slack_find, 2 git_diff — i.e. the
# cost of DIAGNOSING the morning's failures was what exhausted the budget for
# FIXING them. Worse, the failure is quiet: the poller keeps running plumbing, so
# `update` still succeeds and the queue looks alive while every rerun sits at
# "queued" for hours. Reading a log should never spend a fix.
READONLY_ACTIONS = {"push_appstream_fleet",
                    "login_check",
                    "logtail", "daystate", "git_status", "git_diff",
                    "slack_channel", "slack_find", "slack_thread",
                    "focus_dm_check",
                    # Messages lookups: they read the chat list and send nothing.
                    "find_group", "group_members", "text_resolve",
                    "text_replies", "logdump",
                    # Reads sysctl + disk usage; changes nothing.
                    "machine_info",
                    # Walks the disk with du and writes a tab; deletes nothing.
                    "disk_report",
                    # NOT read-only, on purpose in this lane (2026-12-11), like
                    # ov_unstick: it deletes only Chrome's leftover self-copies
                    # (disk_cleanup.py), touches no Sheet, message or browser
                    # profile, and a nearly-full disk is exactly when the main
                    # lane is stuck behind a report.
                    "disk_cleanup",
                    # Looks at a peer over the LAN; only sends a WoL packet.
                    "peer_probe",
                    # NOT read-only, on purpose in this lane (2026-12-11): it
                    # restarts ANOTHER Lucy, and the rescuer's main lane can be
                    # hours deep in reports (Lucy 1 was, the morning Lucy 4
                    # froze). One bounded SSH call to a pinned script.
                    # `restart` is the same action under the name people type:
                    # a laptop on older code queues `lucy restart "Lucy 4"` as a
                    # plain `restart` row to Lucy 1, and it must still work.
                    "peer_rescue", "restart",
                    # Same reason: the Lucy it fixes has no queue until it runs.
                    "google_login",
                    # NOT read-only, on purpose in this lane (2026-11-11): it
                    # frees the ownerville lock from a HUNG automation job, and
                    # the main lane is exactly what sits behind that job. Bounded
                    # to one process tree, only past --min-age; see the action.
                    "ov_unstick"}

# --- lanes --------------------------------------------------------------------
# The queue is ONE serial worker, so a 2-second read waits behind whatever report
# is in front of it. On 2026-08-27 a 3-chunk ad_sales_board backfill (22 min each)
# owned the worker from 09:36; fourteen rows stacked up behind it, including a
# `text_tracker` queued by tableau_screenshots — real work, an hour late — and
# every diagnostic Megan tried looked like a dead poller. Reading a log must never
# wait on a report.
#
# So there are two lanes, each its own process, splitting the SAME queue by action:
#   read — exactly READONLY_ACTIONS. Nothing it runs writes a Sheet, sends a
#          message, or touches the shared browser profile, so it is safe to run
#          alongside a report.
#   main — everything else, unchanged: reruns, plumbing, secrets.
#   text — exactly TEXT_ACTIONS (below): the rows that send an iMessage.
# The split is disjoint and derived from the action name alone, so the lanes
# can never claim the same row — no locking, no leases.
#
# THE TEXT LANE (2026-10-26). Carlos's NDS board + gap texts sat 2-4 hours on
# Lucy 2: first a 1-hour sms_log pull, then a vantura_nds_sara rerun stuck on a
# verification code, held main while texts that take seconds waited behind
# them. Slack kept flowing; only the texts stalled. A text never waits on a
# report again: the text lane takes the text rows AND drains the local text
# outbox (text_outbox.py), which used to be drained only between main's polls.
#
# One exception keeps a text from ever being stranded: while the text lane is
# NOT running on this box (not installed yet, crashed, or a Windows box), main
# takes the text rows back — exactly the old behaviour. "Running" is a
# heartbeat file the text lane touches every 30s from a side thread, so a text
# lane busy on a long send still reads as alive (see _text_lane_live).
LANE_MAIN = "main"
LANE_READ = "read"
LANE_TEXT = "text"
LANES = (LANE_MAIN, LANE_READ, LANE_TEXT)

# Rows whose whole job is an iMessage send. NOT here: the Messages LOOKUPS
# (find_group, group_members, text_resolve, text_replies) — they send nothing
# and stay on the read lane — and reports that text as one step among many
# (`rerun …`), which stay on main and take the Messages send lock themselves
# (automations/shared/messages_lock.py, via text_post).
TEXT_ACTIONS = {"sendtext", "textgroup", "textgroup_image",
                "text_dispositions", "text_obcl", "text_tracker",
                # One-number image-send experiments.
                "sendimage_diag", "sendimage_fmt", "sendimage_loc",
                # Proves Messages for the process that SENDS — which is now
                # this lane, so the probe has to run here to mean anything.
                "messages_diag",
                # Quits + reopens Messages. Here so it waits its turn behind
                # every queued text instead of cutting one off.
                "restart_messages"}
# Text rows that capture before they send (text_tracker opens Tableau, and may
# wait on the shared browser profile behind a main-lane report). The text lane
# runs them AFTER the pure sends in a pass, so a capture never sits in front
# of a ready-to-go text.
TEXT_CAPTURE_ACTIONS = {"text_tracker"}

# The text lane's heartbeat. Per machine (a home-dir file), cross-platform.
TEXT_LANE_HEARTBEAT = (Path.home() / ".config" / "recruiting-report"
                       / "mini_control_text.alive")
TEXT_LANE_BEAT_S = 30
#: Older than this and main treats the text lane as down and takes texts back.
#: Six missed beats: a launchd restart (ThrottleInterval 30s) stays inside it.
TEXT_LANE_STALE_S = 180


def _text_lane_live(now: float | None = None) -> bool:
    """Is a text-lane process running on THIS machine right now?"""
    try:
        age = (time.time() if now is None else now) - TEXT_LANE_HEARTBEAT.stat().st_mtime
    except OSError:
        return False
    return age < TEXT_LANE_STALE_S


def _beat_text_lane() -> None:
    try:
        TEXT_LANE_HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
        TEXT_LANE_HEARTBEAT.write_text(_now())
    except Exception:  # noqa: BLE001 — a missed beat only hands texts to main
        pass


def _start_text_lane_heartbeat() -> None:
    """Touch the heartbeat now and every TEXT_LANE_BEAT_S from a daemon thread,
    so a 5-minute osascript send doesn't read as a dead lane. The thread dies
    with the process (and on the self-reload execv), which is the point."""
    import threading
    _beat_text_lane()

    def _loop():
        while True:
            time.sleep(TEXT_LANE_BEAT_S)
            _beat_text_lane()
    threading.Thread(target=_loop, name="text-lane-heartbeat", daemon=True).start()


def _lane_owns(action: str, lane: str, text_live: bool = True) -> bool:
    """Does `lane` run this action? The lanes partition every action between
    them, so exactly one of them owns any given row.

    `text_live` is whether the text lane is running on this box. When it isn't,
    main owns the text rows too (so a box without the text lane texts exactly
    as it did before the split). The default is True — the partition as
    designed — and main's poll passes the real answer."""
    a = str(action or "").strip().lower()
    if lane == LANE_READ:
        return a in READONLY_ACTIONS
    if lane == LANE_TEXT:
        return a in TEXT_ACTIONS
    if a in READONLY_ACTIONS:
        return False
    return a not in TEXT_ACTIONS or not text_live


#: poll_once tags a row it starts with its lane: "started <ts> · <lane> lane".
_LANE_TAG_RE = r"·\s*(main|read|text)\s+lane"
# Actions whose Args carry a SECRET. The poller blanks the Args cell as soon as
# the row finishes and never prints it to the log — `lucy status` dumps the whole
# Args column, so a password left sitting there is a password on screen. Older
# secret actions ask the queuer to redact by hand; these don't rely on memory.
SECRET_ACTIONS = {"set_appstream_alt_creds", "set_appstream_creds",
                  "set_cloudflare_token",
                  "google_login",       # locked, but blank it all the same
                  "set_posted_state",   # a 30KB blob -- blank the cell on finish
                  "set_ownerville_creds",
                  "set_appstream_account",
                  "set_doubleentry_creds",
                  # The applicant_tracker service-account PRIVATE KEY rides the
                  # Args cell as base64. It relied on hand-redaction — and on
                  # 2026-08-22 two old pushes were found still readable in the
                  # Sheet while re-pushing the key to Lucy 2.
                  "set_applicant_service_account",
                  # A live AppStream browser session pushed to this machine —
                  # same class of secret as set_credico_state.
                  "set_appstream_state", "set_appstream_alt_state",
                  "set_office_slack_token",
                  "set_gdocs_token", "set_slack_token", "set_cred_file",
                  # The xoxp- USER token is the one channel posts actually use
                  # and the more sensitive of the two — it was relying on the
                  # queuer clearing the cell by hand (2026-08-08).
                  "set_slack_user_token",
                  # A live Credico browser session — same class of secret as a
                  # token, and it transits the Args cell to reach Lucy 1.
                  "set_credico_state",
                  # The ownerville login cookie — same class of secret.
                  "set_ownerville_state",
                  # A live AppStream session: same class of secret, same transit
                  # through the Args cell (Eve 2026-08-24).
                  "set_appstream_state",
                  # The shared reporting mailbox's app password: one paste feeds
                  # every emailing report on the machine (2026-08-13).
                  "set_alphalete_app_password",
                  # The Sterling RESULTS inbox's app password (2026-11-08).
                  "set_lucysterling_app_password",
                  # A Gmail refresh token for that same mailbox. It was relying
                  # on the queuer blanking the cell by hand, so a token stayed
                  # readable in the Sheet for anyone with the link — noticed
                  # while re-pushing it after the 2026-08-13 password rotation.
                  "set_gmail_token",
                  # Google Contacts refresh tokens + client secret. Relied on
                  # hand-redaction, and enqueue echoed the whole JSON to the
                  # console (alphaletemarketing push, 2026-10-24).
                  "set_contacts_token", "set_contacts_ro_token"}
# Generous default — daily_rep_breakdown alone budgets ~130m. `rerun` overrides
# this with the report's own timeout_minutes.
DEFAULT_TIMEOUT_S = 130 * 60
SESSION_HOLDER_LABEL = "com.alphalete.session-holder"
MINI_CONTROL_LABEL = "com.alphalete.mini-control"   # this poller's own launchd label
# The read lane is a SECOND launchd job running the same module with --lane read.
# restart_poller kicks both, so a mini_control fix still deploys in one command.
MINI_CONTROL_READ_LABEL = "com.alphalete.mini-control-read"
# The text lane is the THIRD job: same module, --lane text. Kicked by
# restart_poller with the other two.
MINI_CONTROL_TEXT_LABEL = "com.alphalete.mini-control-text"
HUB_WATCH_LABEL = "com.alphalete.hub-watch"          # the Hub change-watcher

# Machine identity — which runner is this? A gitignored `.machine-profile` file
# at the repo root names the profile ("Lucy 1" / "Lucy 2"). Each runner polls its
# OWN control tab so two machines never grab the same queued row. Absent marker →
# "Lucy 1" (the original mini), so its tab + behavior stay exactly as they were.
_MACHINE_MARKER = REPO_ROOT / ".machine-profile"
DEFAULT_MACHINE = "Lucy 1"


def _machine_profile(explicit: str | None = None) -> str:
    """This machine's profile: explicit arg → .machine-profile marker → 'Lucy 1'."""
    if explicit and explicit.strip():
        return explicit.strip()
    try:
        v = _MACHINE_MARKER.read_text().strip()
        if v:
            return v
    except Exception:
        pass
    return DEFAULT_MACHINE


def _this_box() -> str:
    """This machine's TRUE name — the .machine-profile marker when present, else
    the hostname. Unlike _machine_profile() it never falls back to 'Lucy 1', so
    it is the right thing to compare a push TARGET against. See the note in
    _action_push_cred_file."""
    try:
        from automations.shared import hub_identity
        return hub_identity.machine_name()
    except Exception:  # noqa: BLE001
        return _machine_profile()


def _control_tab_for(machine: str) -> str:
    """Lucy 1 keeps the original 'Mini Control' tab (backward-compatible); every
    other machine gets its own 'Mini Control - <machine>' tab."""
    machine = (machine or DEFAULT_MACHINE).strip()
    return CONTROL_TAB if machine == DEFAULT_MACHINE else f"{CONTROL_TAB} - {machine}"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


# --- queue timestamps: stamp the OFFSET, not just the wall clock ---------------
# Queued At / Finished At are written by one machine and read by ANOTHER, and
# _now() is a naive local clock — so a row queued from a box on UTC-3 lands in
# the tab reading two hours ahead of the poller's own day, and `lucy status`
# shows a still-queued row stamped in the FUTURE. Measured on Lucy 2's tab
# 2026-08-27: 516 of 3202 rows, at exactly 2.00h (Eve's box now), 7.00h (the
# same box in July, on UTC+2) and 5.00h (an onboard_apply path stamping plain
# UTC). It reads as a wedged poller, which is exactly what it cost that morning.
#
# NOT _now() itself: ~15 call sites turn _now() into a FILENAME stamp via
# .replace(":", "").replace("-", "").replace("T", "-"), where an offset would
# glue a bogus "0500" onto every log name.
def _now_tz() -> str:
    """Local wall clock WITH its UTC offset — for cells another machine reads."""
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_ts(s: str) -> dt.datetime | None:
    """A queue timestamp as an aware datetime in THIS machine's local time.

    naive .astimezone() assumes local, so this handles both shapes in one call:
    an old naive row is read as local exactly as it was before this change (no
    row gets worse — whose clock it came from is unknowable), and a new row with
    an offset converts honestly."""
    try:
        return dt.datetime.fromisoformat(str(s).strip()).astimezone()
    except (TypeError, ValueError):
        return None


#: How often a poller also drains its OLD tab in AUTOMATION MASTER.
LEGACY_POLL_S = 180
#: How long a peek at the old tab may take before the lane gives up on it for
#: this round. The first cut-over (2026-10-29) ran the old-tab poll inline, and
#: AUTOMATION MASTER — the very file that froze the fleet — hung each lane for
#: minutes at a time: jobs sat 'queued' in Lucy 2's and Lucy 4's OWN workbooks
#: while their lanes waited on the old one.
LEGACY_PEEK_S = 20
#: How many of the old tab's last rows a peek looks at.
LEGACY_PEEK_ROWS = 400


def _legacy_has_work(machine: str, lane: str, wait_s: float | None = None) -> bool:
    """Is a row for this lane queued on the OLD tab? Read in a side thread with
    a hard wait, so a hung AUTOMATION MASTER skips a round instead of freezing
    the lane. False on a timeout or error — the next round looks again, and
    the lane's own workbook is never held up by the old one.

    Only the LAST rows are read (2026-12-17): a new row always lands at the
    bottom, and 4 Lucys x 3 lanes downloading a 16k-row tab every 3 minutes was
    part of what jammed that file."""
    box: dict = {}

    def _peek():
        try:
            ws = _open(False, machine, legacy=True)
            start = max(2, int(ws.row_count) - LEGACY_PEEK_ROWS + 1)
            # HEADERS order: Queued At, Action, Args, By, Status, ...
            box["rows"] = [dict(zip(HEADERS, list(r) + [""] * (5 - len(r))))
                           for r in (ws.get("A%d:E" % start) or [])]
        except Exception as e:  # noqa: BLE001
            box["err"] = e
    t = threading.Thread(target=_peek, daemon=True)
    t.start()
    t.join(LEGACY_PEEK_S if wait_s is None else wait_s)
    rows = box.get("rows")
    if rows is None:
        print("[mini_control] old tab didn't answer in {}s — skipped this round"
              .format(LEGACY_PEEK_S if wait_s is None else wait_s))
        return False
    return any(str(r.get("Status", "")).strip().lower() == "queued"
               and _lane_owns(r.get("Action", ""), lane,
                              text_live=(lane != LANE_MAIN))
               for r in rows)

#: Opened control tabs, by (workbook, tab name): (opened_at, Worksheet). Opening costs TWO
#: Sheets reads (workbook metadata, then the tab lookup) before the one read
#: that matters. 2026-10-28: every poll re-opened, so 4 Lucys x 3 lanes spent
#: ~60 reads/min — the whole per-user cap all the Lucys share — just sitting
#: idle, and every heartbeat, rerun and report on top of that got 429s. The
#: handle stays valid; every row read still goes to the network.
_WS_CACHE: dict = {}
_WS_TTL_S = 1800


def _open(sandbox: bool = False, machine: str | None = None, *,
          legacy: bool = False, runner: bool = False):
    """Open (creating if needed) the control worksheet for THIS machine — or the
    shared TEST tab when sandbox.

    The tab lives in the machine's OWN workbook (control_books, 2026-10-29);
    `legacy=True` is her old tab in AUTOMATION MASTER, which pollers keep
    draining for rows queued by code that predates the move. `runner=True` is
    the poller itself: it alone may prove a tab live (see _prove_live), because
    only a runner reading the tab makes queueing into it safe."""
    mach = _machine_profile(machine)
    tab = SANDBOX_TAB if sandbox else _control_tab_for(mach)
    book = CONTROL_SHEET_ID
    if not (sandbox or legacy):
        book = control_books.book_for(mach) or CONTROL_SHEET_ID
    key = (book, tab)
    hit = _WS_CACHE.get(key)
    if hit and time.time() - hit[0] < _WS_TTL_S:
        return hit[1]
    sh = _fill._client().open_by_key(book)
    try:
        ws = sh.worksheet(tab)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab, rows=300, cols=len(HEADERS))
        ws.update([HEADERS], "A1")
    if runner and book != CONTROL_SHEET_ID:
        _prove_live(sh, ws, mach)
    _WS_CACHE[key] = (time.time(), ws)
    return ws


def _prove_live(sh, ws, machine: str) -> None:
    """A poller's first look at its own workbook: if no runner has finished a
    row there yet, write one finished `ping` so queue commands can see that this
    tab IS read (they only queue into a tab a runner has drained — the guard
    that ended the 'Mini Control - Mini' strandings). Best-effort: a failure
    only means rows keep going to the old tab a little longer."""
    try:
        if _tab_liveness(sh, ws.title) is True:
            return
        now = _now_tz()
        ws.append_row([now, "ping", "", "poller", "done",
                       "{} reads this workbook".format(machine), now],
                      value_input_option="RAW")
        _memo_save(_memo_key(sh, ws.title))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# Actions — the whitelist. Each takes the row's Args string and returns
# (ok, short_result). Add a new fix = add a function here; nothing else runs.
# ---------------------------------------------------------------------------

#: How often a running rerun re-reads its own queue row for a cancel. One Sheet
#: read per 30s is well inside the 60-reads/min per-user cap.
_CANCEL_POLL_S = 30
#: Start of the Result text for a run stopped by a cancel. poll_once keys the
#: row's final status off it, so keep the two in step.
CANCELED_PREFIX = "canceled — stopped"


def _current_row_canceled() -> bool:
    """Has a person set the row poll_once is running to 'canceled'?

    WHY (Megan 2026-10-19). Setting a RUNNING row to 'canceled' used to change
    nothing but the label: `rerun ad_photo_threads --office cody` was canceled
    on Lucy 1 a few minutes after it started at 15:33, kept running to its
    75-minute timeout, and seven rows sat queued behind it. Nothing remote could
    stop it either -- restart_poller is a main-lane row, so it queued behind the
    very job it was meant to kill. Megan's rule: canceled means stopped, so the
    rest can run.

    Best-effort and fail-OPEN: a Sheet hiccup answers False and the run carries
    on. Killing a report because the network blinked would be far worse than
    letting a canceled one finish."""
    row = _CURRENT_ROW
    if not row:
        return False
    ws, rownum = row
    try:
        status = ws.cell(rownum, 5).value
    except Exception:  # noqa: BLE001 — a read hiccup must never stop a run
        return False
    return str(status or "").strip().lower() in ("canceled", "cancelled")


def _kill_tree(proc) -> None:
    """Stop `proc` AND everything it started, then reap it.

    A report is rarely one process: the browser reports launch Chrome, and a
    Chrome left behind keeps the shared profile locked, so the NEXT row would
    wait out the 30m profile lock (see chrome_guard). So kill the whole tree.
    Children are found by parent pid rather than by giving the child its own
    session, because a child in the poller's group is what lets a launchd
    restart of the poller take its running report down with it -- that must keep
    working. Cross-platform: taskkill /T on Windows; ps + signals elsewhere."""
    pid = proc.pid
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=30)
        except Exception:  # noqa: BLE001
            pass
    else:
        import signal
        tree = [pid] + _descendants(pid)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for p in tree:
                try:
                    os.kill(p, sig)
                except Exception:  # noqa: BLE001 — already gone is fine
                    pass
            if sig == signal.SIGTERM:
                try:
                    proc.wait(timeout=10)   # a clean exit gets 10s
                except Exception:  # noqa: BLE001
                    pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


def _descendants(pid: int) -> list:
    """Every process under `pid` (children, grandchildren…), from one `ps`
    snapshot. [] when ps can't be read -- then only the direct child dies."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:  # noqa: BLE001
        return []
    kids: dict = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            kids.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in found and c != pid:
                found.append(c)
                todo.append(c)
    return found


def _run_cmd(cmd: list[str], timeout_s: int = DEFAULT_TIMEOUT_S,
             log_name: str | None = None,
             env: dict | None = None,
             should_stop=None) -> tuple[bool, str]:
    """Run a command in the repo root; return (ok, 'exit N · <tail>').

    env: extra environment for the child (MERGED over os.environ, not a
    replacement) — for actions that target a module through an env var, like
    probe_knocks' KNOCKS_OFFICE. None (default) inherits unchanged.

    should_stop: a no-arg callable checked every _CANCEL_POLL_S while the child
    runs; when it answers True the child and its whole process tree are stopped
    and the result starts with CANCELED_PREFIX. None (default) = never checked,
    exactly the old behaviour.

    log_name: write the run's FULL output to output/logs/<log_name> so
    `lucy logtail <log_name>` can read it. The 3-line tail in the result cell is
    routinely useless on a browser report — Playwright's teardown chatter
    ("finished temporary directories cleanup") lands last and buries the actual
    traceback, which cost three blind probes to diagnose a crop bug on
    2026-07-14. The log is the only way to see a mini-only failure from the
    laptop (no SSH), so write it even when the run SUCCEEDS."""
    log_path = None
    if log_name:
        try:
            log_dir = REPO_ROOT / "output" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / log_name
        except Exception:  # noqa: BLE001 — logging must never fail the run
            log_path = None
    # EVERY timed verb tells the child its deadline, not just `rerun`.
    #
    # tableau_patchright._profile_wait_budget() caps how long a run may sit
    # waiting for a busy browser profile at a share of HUB_REPORT_TIMEOUT_S,
    # and falls back to the flat 30-MINUTE ceiling when that variable is unset.
    # `_action_rerun` exported it; nothing else did. So a `probe_knocks` with a
    # 15-minute timeout would happily queue behind the profile lock for 30,
    # get killed at 15 while still waiting, and leave the exact silent death
    # that cap was written to end (see that docstring: mobrium_list,
    # 2026-08-28). Observed again 2026-11-16: five probe_knocks runs queued
    # back to back, one lost the race for the profile, logged "waiting up to
    # 30m", and died at 900s having read nothing -- which read as "that day's
    # grid is broken" and cost six more ownerville runs to disprove.
    #
    # Setting it HERE covers every action that goes through _run_cmd. A caller
    # that already passed its own value keeps it.
    env = dict(env or {})
    env.setdefault("HUB_REPORT_TIMEOUT_S", str(timeout_s))
    child_env = dict(os.environ, **env)
    try:
        proc = subprocess.Popen(cmd, cwd=str(REPO_ROOT),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, env=child_env)
    except Exception as e:
        return False, f"launch error: {str(e).splitlines()[0][:140]}"

    def _rest() -> str:
        # communicate() keeps what it already read across TimeoutExpired, so
        # this returns the WHOLE output, not just what came after the kill.
        try:
            out, _ = proc.communicate(timeout=30)
        except Exception:  # noqa: BLE001
            out = ""
        return out or ""

    deadline = time.monotonic() + timeout_s
    while True:
        left = deadline - time.monotonic()
        step = left if should_stop is None else min(_CANCEL_POLL_S, left)
        try:
            stdout, _ = proc.communicate(timeout=max(step, 0.01))
            break
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() >= deadline:
            # A timeout still produced output — persist it, or the slowest
            # failures (the ones most worth debugging) are the ones with no log.
            proc.kill()
            out = _rest()
            if log_path is not None:
                _write_log(log_path, cmd,
                           out + f"\n\n*** TIMED OUT after {timeout_s}s ***")
            return False, (f"timed out after {timeout_s // 60}m"
                           + (f" · log: {log_path.name}" if log_path else ""))
        stop = False
        if should_stop is not None:
            try:
                stop = bool(should_stop())
            except Exception:  # noqa: BLE001 — a broken check never kills a run
                stop = False
        if stop:
            _kill_tree(proc)
            out = _rest()
            at = dt.datetime.now().strftime("%H:%M")
            if log_path is not None:
                _write_log(log_path, cmd,
                           out + f"\n\n*** STOPPED at {at}: row set to canceled ***")
            return False, (f"{CANCELED_PREFIX} at {at} (row set to canceled) — "
                           "it may have written part of its output before it "
                           "stopped"
                           + (f" · log: {log_path.name}" if log_path else ""))
    if log_path is not None:
        _write_log(log_path, cmd, stdout or "")
    tail = "\n".join((stdout or "").splitlines()[-3:])[:280]
    return proc.returncode == 0, (
        f"exit {proc.returncode}"
        + (f" · log: {log_path.name}" if log_path else "")
        + (f" · {tail}" if tail else ""))


def _write_log(path: Path, cmd: list[str], output: str) -> None:
    """Best-effort: full run output to output/logs/, for `lucy logtail`."""
    try:
        path.write_text(f"$ {' '.join(cmd)}\n[{_now()}]\n\n{output}",
                        errors="replace")
    except Exception:  # noqa: BLE001 — logging must never fail the run
        pass


def _running_pids(module: str) -> list:
    """PIDs already running `python -m <module>` on this machine ([] on Windows,
    or when pgrep isn't available). Best-effort — a check that raises would take
    down the rerun it is guarding.

    The probe itself lives in proc_guard so this path and the ORCHESTRATOR's
    (run._attempt_report_inner) ask the identical question — they used to carry
    a copy each, and both copies shared the same dead-on-macOS pgrep invocation
    that let three copies of captainship_drafts run at once on 2026-08-24. One
    implementation, one fix. Kept as a thin wrapper so every caller/reader of
    this file keeps the name it already knows."""
    from automations.day_orchestrator import proc_guard
    return proc_guard.running_pids(module)


# Flags that mean "this run deliberately delivered NOTHING". A rerun carrying one
# still publishes to the Hub, but it must not close an incident: exiting 0 proves
# the code runs, not that the report is fixed. See _probe_reason.
_PROBE_FLAGS = ("--dry-run", "--dry", "--check", "--inspect", "--preflight")
# Whole FAMILIES of read-only flags: --probe, --probe-filters, --dump-rep-grid…
# They all exit 0 having delivered nothing. Missing from the list above, the
# --probe-filters run that drop-box-order-log's own Fix line recommends would
# have ✅'d a ticket whose feed was still 4 days behind (2026-10-26).
_PROBE_PREFIXES = ("--probe", "--dump")


def _probe_reason(raw_report: dict, extra: list) -> str:
    """Why this rerun should NOT close an incident, or "" when it really ran.

    Two shapes, both real in this repo:

      • an explicit probe flag on the command line (--dry-run and friends);
      • a handle that is DRY BY DEFAULT and only acts with a flag — the BOX
        repair tools say so in their own docstrings ("DRY-RUN by default; --post
        does the work"). The config names that flag as `delivers_only_with`, so
        the knowledge lives next to the report instead of in a guess here.

    Why it matters (2026-09-01): a DRY run of box_order_log_tier_backfill exited
    0, and the ✅ that follows a clean run closed `drop-box-order-log` — 13
    minutes BEFORE the board reached the thread. The ticket said RESOLVED over a
    thread that was still missing its image.
    """
    for f in extra:
        if f in _PROBE_FLAGS or f.startswith(_PROBE_PREFIXES):
            return f
    gate = (raw_report or {}).get("delivers_only_with", "")
    if gate and gate not in extra:
        return "no {}".format(gate)
    return ""


def _action_rerun(args: str) -> tuple[bool, str]:
    """Re-run one orchestrator report by report_id, plus any EXTRA CLI args after
    it — e.g. 'daily_metrics --only churn' re-runs just that one metric, so a
    failure email's fix can rescope the run to only the part that dropped instead
    of re-doing the whole report. shlex so a quoted arg with spaces survives, e.g.
    'opt_phase --only \"Marcellus Butler\"'."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()   # unbalanced quotes → best-effort
    if not parts:
        return False, "rerun needs a report_id (e.g. daily_focus)"
    report_id, extra = parts[0], parts[1:]
    cfg = registry.load_config()
    r = registry.resolve_report(cfg, report_id)   # scheduler OR off-scheduler (e.g. leaders_call)
    if not r:
        known = ", ".join(sorted(cfg.raw.get("reports", {}))[:10])
        return False, f"unknown report_id {report_id!r}. known: {known} …"
    # A stray HUMAN Chrome open on the mini single-instances with our automation
    # Chrome and breaks every browser report ("Opening in existing browser
    # session" — this is what killed daily_rep_breakdown at 4am on 2026-07-05).
    # The orchestrator closes stray Chrome before each browser report, but the
    # manual rerun path bypassed that — so a rerun would just collide again. Run
    # the same guard here for tableau/appstream reports. Best-effort; a guard
    # that crashes the rerun is worse than the collision. [[reference_chrome_collision_guard]]
    # NEVER a second copy of the same report. Two runs of one browser report
    # collide on the shared Chrome profile and BOTH lose: each waits in
    # tableau_patchright's profile lock (up to 30m) until its own timeout kills
    # it. 2026-08-19: tableau_screenshots was started five times between 04:52
    # and 07:39 — orchestrator retries and manual reruns overlapping — every one
    # of them died on that wait and the Country Trackers reached no channel all
    # morning. A rerun fired into a run that's already going doesn't heal the
    # morning, it doubles the damage.
    # duplicate_guard False = the module is shared with another job on this box
    # and the report holds no browser profile, so a running copy is not a
    # collision — asking here would block the very rerun that repairs the
    # morning (country_sales_board_email vs the 15-minute approval checker,
    # Eve 2026-09-01). See registry.Report.duplicate_guard.
    busy = _running_pids(r.command[0]) if getattr(r, "duplicate_guard", True) else []
    if busy and getattr(r, "duplicate_guard_ignore_args", None):
        # A sibling job sharing the module (cancel_feedback's 10-min reply
        # collector) is not a second copy of this report. See
        # registry.Report.duplicate_guard_ignore_args.
        from automations.day_orchestrator import proc_guard
        busy = proc_guard.drop_sibling_jobs(r.command[0], busy,
                                            r.duplicate_guard_ignore_args)
    if busy:
        # Name the MODULE and the running copy's own args, never this report, as
        # though it were the thing running. The guard keys on the module, and a
        # multi-tenant one (39 office-metrics reports share
        # automations.office_metrics.runner on Lucy 4, differing only in
        # --office) fires for a SIBLING. "lajahnik_metrics is ALREADY running
        # here (pid 50306)" — when jacob's run held the profile — reads as a
        # report relaunching itself, and cost ~40 minutes chasing that instead
        # (Megan 2026-11-17). See proc_guard.describe.
        from automations.day_orchestrator import proc_guard
        who = (proc_guard.describe(r.command[0], busy)
               or "pid " + ", ".join(busy))
        return False, (f"{report_id} can't start: {r.command[0]} is already "
                       f"running here ({who}) — a second copy collides on the "
                       "shared Chrome profile and both time out. If those args "
                       "are a DIFFERENT report, it shares this module: wait for "
                       "it to finish, then re-queue.")
    if r.source_type in ("tableau", "appstream"):
        try:
            from automations.day_orchestrator import chrome_guard
            chrome_guard.close_stray_chrome()
            # And an ORPHAN automation Chrome still holding the shared profile:
            # its ProcessSingleton makes this rerun wait out the 30m profile lock
            # and die at its timeout — which is what a rerun is trying to escape.
            # On 2026-08-19 Megan had to run `lucy chrome_unstick` by hand
            # between two reruns; do it here so the rerun is self-healing.
            freed = chrome_guard.unstick_profile()
            if freed:
                print(f"  (freed the browser profile: orphan Chrome {freed})",
                      flush=True)
        except Exception:  # noqa: BLE001 — a guard must never crash the rerun
            pass
    # -u (unbuffered) is load-bearing, not tidiness. The child's stdout is a
    # PIPE, so Python block-buffers it; when a rerun hits the timeout below,
    # everything still sitting in that buffer dies with the process and
    # _run_cmd writes a log holding nothing but the stderr warnings. On
    # 2026-08-14 two 20-minute box_order_log_roshan reruns both left a 13-line
    # log with no trace of WHERE they stopped — the timeouts we most need to
    # read are exactly the ones this loses. The LaunchAgents already run their
    # modules with -u for the same reason (deploy/box_order_log_owners.sh:66).
    cmd = ([sys.executable, "-u", "-m", r.command[0]] + list(r.command[1:])
           + list(r.base_args) + extra)
    timeout_s = int(getattr(r, "timeout_minutes", 45) or 45) * 60

    # Publish the yellow "running" pill BEFORE the run so the Hub shows a manual
    # rerun IN PROGRESS, exactly like the orchestrator does. The rerun path used
    # to only mark DONE at the end, so a report looked idle the whole time it ran
    # (Megan 2026-07-08). Best-effort; publish_running is a no-op (returns None)
    # when the report has no Hub card. [[project_hub_live_running_pill]]
    #
    # manual=is_manual(): a rerun a PERSON queued (from the Hub, or `lucy rerun`)
    # also marks the report's alert thread :pending: — "I'm on this, don't both
    # start". A rerun a watchdog queued (appstream_watch) marks nothing: the
    # ticket is still open and still nobody's (Megan 2026-08-20).
    hub_run_id = None
    try:
        from automations.day_orchestrator import hub_publish
        hub_run_id = hub_publish.publish_running(
            report_id, getattr(r, "display_name", report_id),
            manual=is_manual(), who=_CURRENT_BY if is_manual() else "")
    except Exception:  # noqa: BLE001 — Hub publish must never fail the rerun
        hub_run_id = None

    # One log per rerun, timestamped so repeated reruns of the same report don't
    # clobber each other (logtail's newest-match-wins then picks the latest).
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    # HUB_REPORT_ID means "a runner above you owns this run" — the Tableau access
    # ledger blames the pull on it, and a report that logs its OWN Hub pill skips
    # doing so (we publish it above and below). The orchestrator has always set
    # it; the rerun path didn't, so a rerun of a self-logging report wrote two
    # rows for one run — enough to fill a daily_runs>1 pill on a single phase
    # (Megan 2026-08-18). [[reference_phase_pill_id_match]]
    # HUB_REPORT_TIMEOUT_S: same budget the timeout below enforces, so the
    # Chrome profile lock never waits longer than this rerun is allowed to live
    # (tableau_patchright._profile_wait_budget).
    # should_stop: a person who sets this row to 'canceled' mid-run stops it
    # within ~30s, so the rows behind it can run (Megan 2026-10-19).
    ok, result = _run_cmd(cmd, timeout_s,
                          log_name=f"rerun-{stamp}-{report_id}.log",
                          env={"HUB_REPORT_ID": str(report_id),
                               "HUB_REPORT_TIMEOUT_S": str(timeout_s)},
                          should_stop=_current_row_canceled)
    canceled = result.startswith(CANCELED_PREFIX)

    # A browser report killed at its timeout leaves its Chrome behind, still
    # holding the shared profile — so the NEXT rerun waits out the 30m profile
    # lock and dies the same way, once per attempt. On 2026-08-19 that loop ate
    # four consecutive tableau_screenshots runs (two orchestrator, two rerun) and
    # the trackers reached no channel all morning. Clear it here so a re-run is a
    # real second chance, not a repeat of the same 30 minutes. Orphans only (PPID
    # 1): a run can time out BECAUSE another report legitimately holds the
    # profile, and that one must not be killed.
    if not ok and (result.startswith("timed out") or canceled) \
            and r.source_type in ("tableau", "appstream"):
        try:
            from automations.day_orchestrator import chrome_guard
            freed = chrome_guard.unstick_profile()
            if freed:
                result += f" · freed the browser profile (orphan Chrome {freed})"
        except Exception:  # noqa: BLE001 — cleanup must never mask the result
            pass

    # Close the pill: flip the SAME running row (via run_id) to success/failed so
    # it never hangs yellow. Mirrors the orchestrator, which marks DONE *and*
    # INCOMPLETE as run (a report that RAN with an acceptable note should show as
    # run, not like it never ran; Megan 2026-07-01) and closes the pill on failure
    # too. Best-effort; a no-op when the report has no Hub card.
    probe = _probe_reason(
        (cfg.raw.get("reports", {}) or {}).get(report_id) or {}, extra)
    # A CANCELED run says nothing about the report either -- a person stopped
    # it -- so, like a probe, it must not post "failed" to #claudecorrections
    # or clear an open failure.
    _publish_rerun_done(report_id, getattr(r, "display_name", report_id),
                        ok, hub_run_id, probe or ("canceled" if canceled else ""),
                        manual=is_manual())
    if probe and not canceled:
        # Say it in the result cell, where the person who queued the row reads:
        # otherwise "exit 0" on a probe looks exactly like a fix that landed —
        # and "exit 1" looks like a report that just broke.
        result += (" · probe run ({}) — nothing delivered, any open "
                   "incident left OPEN".format(probe) if ok else
                   " · probe run ({}) — nothing delivered, NOT posted to "
                   "#claudecorrections".format(probe))
    return ok, result


def _publish_rerun_done(report_id: str, display_name: str, ok: bool,
                        hub_run_id, probe: str, *, manual: bool = False) -> None:
    """Close the Hub pill for a rerun — and keep a PROBE silent in BOTH
    directions.

    A probe already didn't close an incident on exit 0 (see _probe_reason). On
    exit 1 it must not OPEN one either: it delivered nothing, so its failure
    says nothing about the report.

    2026-09-03: `rerun owners_metrics_churn --only carlos --dry-run` hit a 120s
    Tableau locator timeout and posted "closed a run with status FAILED" to
    #claudecorrections — nine minutes after the real run of that report had been
    ✅'d. The identical probe eight minutes later exited 0 and, correctly, left
    the ticket open. So the channel carried an open incident for a report that
    was fine, and nothing but a hand `--resolve-report` could ever close it.

    Best-effort: Hub publishing must never fail the rerun."""
    try:
        from automations.day_orchestrator import hub_publish
        status = hub_publish.final_status(report_id, ok)
        hub_publish.publish_done(
            report_id, display_name,
            status=status, run_id=hub_run_id,
            alert_on_fail=not probe,
            clear_failure=not probe,
            # Only used if the start row never landed and this appends its own:
            # a person's rerun must not read as a scheduled run there either.
            user=hub_publish.RERUN_USER if manual else "Mini (auto)")
    except Exception:  # noqa: BLE001 — Hub publish must never fail the rerun
        return
    if manual and status != "success":
        _release_pending(report_id)


def _release_pending(report_id: str) -> None:
    """A person's rerun ended WITHOUT the ✅ — take its :pending: back off.

    publish_running(manual=True) put :pending: on the thread when the rerun
    started ("somebody is on this"), and only a clean run's ✅ ever took it off.
    A rerun that ends partial/failed left it standing — and triage treats a
    :pending: it didn't place as a person mid-fix and never grades that post
    again. 2026-09-29: christian/jacob/joseph_metrics were re-run at 14:08,
    held again on Tableau's Order Log being behind, and sat :pending: all
    evening instead of turning purple ("no deberian estar cerrados ya? o con
    circulo violeta por problemas de tableau" — Eve).

    The rerun WAS the work; once it's over the ticket is open and nobody's. So
    un-mark it and re-run triage right away (its last timed pass is 16:15), which
    gives the post its real answer: purple for a Tableau hold, red for the rest.
    Best-effort — never fails the rerun."""
    try:
        from automations.shared import incident_thread as inc
        if not inc.mark_not_working(report_id):
            return
        from automations.shared import incident_triage as tri
        tri.run()
    except Exception as e:  # noqa: BLE001
        print("  - couldn't release :pending: on {} ({}: {})".format(
            report_id, type(e).__name__, str(e)[:80]))


def _action_onboard_apply(args: str) -> tuple[bool, str]:
    """onboard_apply <kind> <key> [--post] [--dry-run] [--remove]: materialize a pending
    enrollment from the onboarding Sheet into the working tree (apply --write) so
    the office joins the morning run — and, with --post, immediately run its
    report so it posts to its channel.

    <kind> = 'metrics' (D2D/B2B office metrics) | 'tracker' (Tableau trackers)
    | 'disposition' (the KNOCKS & DISPOSITIONS board, gap_alerts).
    The onboarding forms enqueue this on submit (wire only) and from their 'Post
    now' button (--post). apply reads the 'Office/Tracker Onboarding' tab (the
    source of truth), so the office need not be committed yet — this is the same
    apply Megan runs by hand, on the mini where the Tableau/Slack sessions live.
    Durability (commit to origin) stays a laptop step; the working-tree apply is
    enough for the mini's own morning run, and `update` autostashes it."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    post = "--post" in parts
    dry = "--dry-run" in parts
    remove = "--remove" in parts
    parts = [p for p in parts if not p.startswith("--")]
    if len(parts) < 2:
        return False, ("onboard_apply needs '<kind> <key>' "
                       "(kind=metrics|tracker|disposition)")
    kind, key = parts[0].strip().lower(), parts[1].strip()

    try:
        from automations.recruiting_report.fill import _client
        gc = _client()
    except Exception as e:  # noqa: BLE001
        return False, f"no Sheets client: {type(e).__name__}: {str(e)[:120]}"

    if kind in ("metrics", "office", "d2d", "b2b"):
        from automations.office_onboarding import store as _st, apply as _ap
        _st.set_client(gc)
    elif kind in ("tracker", "trackers"):
        from automations.tracker_onboarding import store as _st, apply as _ap
        _st.set_client(gc)
    elif kind in ("disposition", "dispositions"):
        # --post here means PREFLIGHT, not "post now": the dispositions board
        # is not a once-a-day report that can be run early — it is a tick
        # inside a selling window, and the next one is at most 15 minutes away.
        # What actually needs doing on this box is proving the office works
        # (impersonation + the iMessage room) and switching it on, which is the
        # step that would otherwise be Megan's.
        from automations.disposition_signup import store as _st, apply as _ap
        _st.set_client(gc)
        if remove:
            # Applying can only add or update, so switching an office off in
            # the Sheet leaves a disabled row in the registry forever. This is
            # how it comes back out.
            return True, _ap.remove(key, True)
        rc = _ap.main(["--only", key, "--write"])
        if rc != 0:
            return False, f"apply(disposition) failed for {key!r} (rc={rc})"
        if not post:
            return True, (f"wired {key} into the dispositions run — it joins "
                          "the next tick (nothing sends while it is switched "
                          "off pending preflight)")
        from automations.disposition_signup import preflight as _pf
        prc = _pf.main(["--key", key, "--enable", "--notify"])
        if prc != 0:
            return False, (f"wired {key}, but preflight FAILED — it stays "
                           "switched off. See #claudecorrections-and-requests "
                           "for which check failed.")
        return True, (f"wired {key} and preflight passed — switched ON, it "
                      "joins the next tick")
    else:
        return False, (f"unknown kind {kind!r} "
                       "(expected metrics|tracker|disposition)")

    rc = _ap.main(["--only", key, "--write"])
    if rc != 0:
        return False, f"apply({kind}) failed for {key!r} (rc={rc}) — not posting"
    if not post:
        return True, f"wired {key} ({kind}) into the working tree — joins the next run"

    # POST ON THE MACHINE THAT OWNS THE REPORT (Megan 2026-08-26). The form's
    # "Post now" lands on whichever queue the Cloud app enqueues to (Lucy 1),
    # but a report's day is machine-local in two ways that both silently break
    # a same-day post from the wrong box:
    #   • today's tracker PNGs live in that machine's output/ — the run reuses
    #     them and posts in seconds; elsewhere it re-drives Tableau for the same
    #     pixels (~7 min), and
    #   • the freshness gate's stability ledger (_stability.json) is per machine,
    #     so a first-of-the-day sample can't prove the extract finished loading
    #     and EVERY gated board is held.
    # alisei (2026-08-26): trackers moved to Lucy 3 on 8/25, the confirm posted
    # from Lucy 1 at 21:03, and all three of its boards were held as "first
    # sample of the day" — while the identical images had gone out to the other
    # 15 channels at 04:17. Hand the post to the owning machine instead; the
    # wiring above already ran here, and the target re-applies before it posts.
    _post_report_id = ("tableau_screenshots" if kind in ("tracker", "trackers")
                       else f"{key}_metrics")
    try:
        _owner = registry.resolve_report(registry.load_config(), _post_report_id)
        _owner_machine = getattr(_owner, "machine", None) if _owner else None
    except Exception:  # noqa: BLE001 — routing must never sink the post
        _owner_machine = None
    # Compare against _machine_profile(), NOT _this_box(): the poller running
    # this row reads _control_tab_for(_machine_profile()), so that IS the name
    # of the queue it lives on. Using the hostname instead could leave a box
    # whose profile marker is missing handing the row back to the same tab
    # forever. A machine with no marker is 'Lucy 1' on both sides — consistent.
    _me = _machine_profile()
    if _owner_machine and _owner_machine.strip() != _me:
        try:
            enqueue("onboard_apply", args, by=f"routed from {_me}",
                    machine=_owner_machine.strip(), auto=True)
        except Exception as e:  # noqa: BLE001 — fall through and post here
            print(f"[onboard_apply] couldn't hand off to {_owner_machine}: "
                  f"{type(e).__name__}: {str(e)[:120]} — posting locally",
                  flush=True)
        else:
            return True, (f"wired {key} ({kind}) here; posting handed to "
                          f"{_owner_machine.strip()} (it owns "
                          f"{_post_report_id} — today's images + freshness "
                          f"samples live there). Watch "
                          f"`lucy --machine \"{_owner_machine.strip()}\" status`.")

    # Build the post command. Metrics resolves the freshly-written schedule entry
    # so D2D (office_metrics.runner) AND B2B (its own runner) each post exactly as
    # the 4am flow would. Trackers post via the org filter (no per-office entry).
    if kind in ("tracker", "trackers"):
        run_cmd = [sys.executable, "-u", "-m",
                   "automations.tableau_screenshots.run", "--orgs", key]
        if dry:
            run_cmd.append("--dry-run")
    else:
        report_id = f"{key}_metrics"
        r = registry.resolve_report(registry.load_config(), report_id)
        if not r:
            return False, (f"wired {key}, but no schedule entry {report_id!r} to "
                           "post from — run it from the office's card")
        run_cmd = ([sys.executable, "-m", r.command[0]] + list(r.command[1:])
                   + list(r.base_args))
        if dry:
            run_cmd = [a for a in run_cmd if a != "--live"] + ["--dry-run"]

    # --post: run the office's report now so it lands in its channel. Close a
    # stray human Chrome first (same guard as rerun) so a browser report doesn't
    # collide. [[reference_chrome_collision_guard]]
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, result = _run_cmd(run_cmd, 60 * 60,
                          log_name=f"onboard-{stamp}-{kind}-{key}.log")
    verb = "dry-ran" if dry else ("posted" if ok else "post FAILED for")
    return ok, f"wired + {verb} {key} → {result}"


def _session_holder_plist() -> Path:
    """Where the holder's LaunchAgent lives once installed. Its own function so
    the restart ladder's bootstrap rung is testable off a Mac."""
    return Path.home() / "Library" / "LaunchAgents" / f"{SESSION_HOLDER_LABEL}.plist"


def _action_restart_holder(args: str) -> tuple[bool, str]:
    """Relaunch the ownerville session-holder LaunchAgent on THIS machine.

    A DISABLED agent looks exactly like a dead one (2026-09-07). Both show the
    same symptom the pre-batch ping reports — "the holder hasn't re-exported in
    N minutes" — but a bare `kickstart` cannot fix the disabled case: launchd
    keeps the disable flag in the domain's override database, so the service is
    not in the domain at all and kickstart answers `Could not find service`.
    The documented remedy was three commands typed at the machine's own screen
    (`print-disabled` / `enable` / `kickstart`), which is exactly what nobody
    can do — nobody sits at a Lucy, and this action is the only remote path to
    the holder. So do the whole ladder here:

      1. `enable`    — clear the override-DB flag if it is set. Harmless and
                       idempotent on an already-enabled service.
      2. `kickstart` — the normal restart.
      3. `bootstrap` — only if kickstart says the service isn't in the domain
                       (disabled long enough to have been unloaded, or never
                       loaded since the last reboot), then kickstart again.

    Reports which rung actually did it, because "it was disabled" and "it was
    merely dead" want different follow-ups: a disabled agent was disabled by
    something, and it will come back."""
    uid = os.getuid()
    target = f"gui/{uid}/{SESSION_HOLDER_LABEL}"

    def _lc(*argv, timeout=90):
        """(returncode, combined output). Never raises — a launchctl that won't
        run is reported, not an exception that hides which rung we reached."""
        try:
            proc = subprocess.run(["launchctl", *argv], timeout=timeout,
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
            return proc.returncode, (proc.stdout or "").strip()
        except Exception as e:  # noqa: BLE001
            return -1, f"{type(e).__name__}: {str(e)[:120]}"

    # Was it disabled? Read it BEFORE clearing the flag — afterwards the
    # evidence is gone, and "it was disabled" is the part worth telling.
    _, disabled_out = _lc("print-disabled", f"gui/{uid}")
    was_disabled = bool(re.search(
        rf'"{re.escape(SESSION_HOLDER_LABEL)}"\s*=>\s*(true|disabled)',
        disabled_out or "", re.I))

    steps = []
    if was_disabled:
        rc_en, out_en = _lc("enable", target)
        steps.append(f"enable exit {rc_en}" + (f" ({out_en[:80]})" if out_en else ""))
    else:
        # Still enable — print-disabled only lists services with an explicit
        # override, and a domain that can't be read shouldn't cost us the fix.
        _lc("enable", target)

    rc, out = _lc("kickstart", "-k", target)
    steps.append(f"kickstart exit {rc}" + (f": {out[:120]}" if out else ""))

    # "Could not find service" (launchd errno 113) = not in the domain. Load it.
    if rc != 0 and ("could not find service" in (out or "").lower()
                    or "113" in (out or "")):
        plist = _session_holder_plist()
        if not plist.exists():
            return False, (f"{'; '.join(steps)} — and {plist.name} is not in "
                           f"~/Library/LaunchAgents, so there is nothing to load. "
                           f"Re-install it (deploy/setup_lucy_machine.sh).")
        rc_bs, out_bs = _lc("bootstrap", f"gui/{uid}", str(plist))
        steps.append(f"bootstrap exit {rc_bs}" + (f": {out_bs[:80]}" if out_bs else ""))
        rc, out = _lc("kickstart", "-k", target)
        steps.append(f"kickstart exit {rc}" + (f": {out[:120]}" if out else ""))

    note = " (it was DISABLED — something disabled it, expect it back)" if was_disabled else ""
    return rc == 0, "; ".join(steps) + note


# --- the restart hold ---------------------------------------------------------
# `restart_poller` SCHEDULES a kill ~3s out and returns immediately, and until
# then this pass keeps claiming rows — which run on the code the poller loaded
# when it BOOTED, not the code `update` just pulled. Deploying is always the
# same three rows (update, restart_poller, the thing you actually wanted), so
# the third one silently ran on the old code every time. On 2026-08-19 that ate
# an incident close two seconds after the restart was scheduled, and it failed
# as "no OPEN incident" — a message about the wrong subject entirely.
#
# So once a restart is scheduled we stop CLAIMING work. Rows stay `queued` with
# a note and the fresh poller takes them seconds later, on the new code.
#
# TIME-BOXED ON PURPOSE: if the kickstart never lands (launchd refuses, the
# label is wrong), an unconditional hold would freeze the queue in silence —
# strictly worse than the bug it fixes, and this queue is how the machine gets
# unstuck. After the window we resume and say so loudly.
_RESTART_HOLD_SECS = 120
_restart_scheduled_at: float | None = None


def _restart_hold_active() -> bool:
    """Are we inside the window where a restart is about to replace this code?"""
    if _restart_scheduled_at is None:
        return False
    if time.time() - _restart_scheduled_at < _RESTART_HOLD_SECS:
        return True
    print("[mini_control] ⚠ a restart was scheduled {}s ago and this process is "
          "STILL alive — the kickstart didn't land. Resuming the queue on the "
          "OLD code; re-run restart_poller or restart it by hand."
          .format(int(time.time() - _restart_scheduled_at)), flush=True)
    return False


def _action_restart_orchestrator(args: str) -> tuple[bool, str]:
    """Kickstart the DAY ORCHESTRATOR (com.alphalete.day-orchestrator) so a
    running batch reloads freshly-pulled code.

    WHY (Megan 2026-08-20): the orchestrator is a SEPARATE launchd job from this
    poller, so `restart_poller` never touched it and there was no remote path to
    it at all — a fix pulled by `update` sat unused until the next 4am. That day
    the per-report day_state save landed at 09:22 and `lucy daystate` stayed an
    hour stale for the rest of the morning because the running process still had
    the old code.

    ⚠️ THIS KILLS WHATEVER REPORT IS RUNNING. `kickstart -k` SIGKILLs the
    process group, so a mid-flight report dies and may leave an orphan Chrome
    holding the shared profile (the post-run unstick cannot fire on an outside
    kill — run `chrome_unstick` after if a browser report was in flight). The
    fresh instance re-reads today's state file and resumes: reports already
    terminal are skipped, the killed one is retried. Prefer waiting for the noon
    backstop unless the new code actually matters today.

    Pass --force to acknowledge that. Without it this refuses while a report is
    running, and only restarts when the orchestrator is idle."""
    label = "com.alphalete.day-orchestrator"
    force = "--force" in (args or "")
    if not force:
        try:
            out = subprocess.run(["pgrep", "-f", "automations\\..*\\.run"],
                                 stdout=subprocess.PIPE, text=True).stdout.strip()
            if out:
                return False, ("a report is RUNNING — restarting would SIGKILL it "
                               "and can orphan its Chrome. Re-queue with --force "
                               "if that is what you want, or wait for the batch.")
        except Exception:  # noqa: BLE001 — probe failure must not block a --force
            pass
    try:
        subprocess.Popen(
            ["/bin/sh", "-c",
             f"sleep 3; launchctl kickstart -k gui/{os.getuid()}/{label}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't schedule restart: {str(e)[:140]}"
    return True, (f"restart scheduled for {label} (~3s)"
                  f"{' (FORCED — a running report was killed)' if force else ''}"
                  f" — it re-reads today's state and resumes; terminal reports "
                  f"are skipped")


JIRAIYA_LABEL = "com.alphalete.jiraiya-bot"


def _action_restart_jiraiya(args: str) -> tuple[bool, str]:
    """Kickstart the Jiraiya Socket Mode listener so it reloads its own code.

    PLUMBING, and it has to be. Jiraiya is a long-lived KeepAlive process:
    `update` pulls the files and the running listener keeps the OLD modules in
    memory, so /dd and /knocks answer with pre-update code until something
    restarts it. Until now the only way was `rerun install_jiraiya_bot_agent`,
    which the daily cap BLOCKS — so on a cap-hit day Slack served stale code
    with no route to fix it (2026-09-01, cap reached with the knock-board
    buttons deployed but not running). That is the same argument that already
    made install_pinned_chrome and install_mini_control_read plumbing: the day
    you hit the cap is the day you most need to deploy.

    A kickstart, not a reinstall: this reloads CODE. When the PLIST itself
    changed, `rerun install_jiraiya_bot_agent` is still the right command.

    Detached after a short delay, like restart_poller — kickstart -k SIGKILLs
    the target, and this action must return its result first."""
    label = JIRAIYA_LABEL
    try:
        subprocess.Popen(
            ["/bin/sh", "-c",
             f"sleep 3; launchctl kickstart -k gui/{os.getuid()}/{label}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't kickstart {label}: {str(e)[:140]}"
    return True, (f"restart scheduled for {label} (~3s) — the listener reloads "
                  "its code; /dd and /knocks answer with the new version from "
                  "the next request")


def _action_restart_poller(args: str) -> tuple[bool, str]:
    """Kickstart THIS poller (com.alphalete.mini-control) so it reloads its own
    code — deploy a mini_control change with no human at the mini. `kickstart -k`
    SIGKILLs the current process, so run it DETACHED after a short delay: this
    action returns first (poll_once writes its result), THEN the poller is
    replaced with fresh code by launchd. start_new_session so the kickstart child
    isn't in the poller's process group and survives the kill.

    Kicks ALL THREE lanes. They are launchd jobs running this same module, so a
    restart that reloaded only main would leave the read and text lanes serving
    stale code indefinitely — and nothing in the queue would show it."""
    labels = [MINI_CONTROL_LABEL, MINI_CONTROL_READ_LABEL, MINI_CONTROL_TEXT_LABEL]
    # `|| true`: the read/text lanes may not be installed yet on a machine that
    # hasn't run their installers. A missing label must not fail the restart of
    # the lanes that ARE there.
    kicks = "; ".join(f"launchctl kickstart -k gui/{os.getuid()}/{l} || true"
                      for l in labels)
    try:
        subprocess.Popen(
            ["/bin/sh", "-c", f"sleep 3; {kicks}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't schedule restart: {str(e)[:140]}"
    global _restart_scheduled_at
    _restart_scheduled_at = time.time()
    return True, (f"restart scheduled for {' + '.join(labels)} (~3s) — every "
                  f"lane reloads its code; the rest of the queue is held "
                  f"until they do")


def _action_restart_hub(args: str) -> tuple[bool, str]:
    """Bounce the Streamlit Hub so freshly-pulled card/code changes actually
    load — the Hub caches code in memory with the file watcher OFF, and the
    post-merge hook that normally bounces it is a LOCAL git hook not every
    clone has (bit us 2026-07-18: new card pulled, Hub kept serving the old
    code). Runs deploy/restart_hub_if_running.sh, which is a no-op when no
    Hub holds :8501 and never starts one that wasn't already running."""
    script = REPO_ROOT / "deploy" / "restart_hub_if_running.sh"
    if not script.exists():
        return False, f"missing {script.name}"
    try:
        proc = subprocess.run(["/bin/bash", str(script)], timeout=120,
                              cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
    except Exception as e:  # noqa: BLE001
        return False, f"restart_hub error: {str(e)[:140]}"
    out = (proc.stdout or "").strip()[-200:]
    return proc.returncode == 0, (f"exit {proc.returncode}"
                                  + (f": {out}" if out else " — hub bounced"
                                     " (or no hub was running)"))


def _action_install_hub_watch(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the Hub change-watcher LaunchAgent on THIS machine
    — deploy the on-every-Hub-change email notifier remotely, no human at the
    mini. Steps, in order:
      1. Regenerate deploy/com.alphalete.hub-watch.plist with the mini's repo
         path → ~/Library/LaunchAgents, and plutil-lint it.
      2. Send ONE live confirmation email — proves SMTP works from here
         end-to-end; if it fails we DON'T go live (a broken credential is caught
         at install, not silently on the first real change).
      3. `--init` both watchers so the first live poll doesn't email a backlog.
      4. bootout (if loaded) + enable + bootstrap; report the loaded state.
    Run `update` (git pull) + `restart_poller` first so this action exists in the
    running poller. Idempotent — safe to re-run to redeploy after a plist change."""
    uid = os.getuid()
    label = HUB_WATCH_LABEL
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "hub_watch_10min.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")

    # 1) plist with THIS machine's path (same replace trick as the other agents).
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # 2) live confirmation email — end-to-end SMTP proof from this machine.
    try:
        from automations.shared import hub_notify_email, hub_identity
        host = hub_identity.machine_name()   # friendly runner name, e.g. "Lucy 1"
        hub_notify_email.send_html(
            "✅ Hub change-watcher installed",
            f'<p>The Hub change-watcher is now installed on <b>{host}</b>. '
            "Commit and card-update emails are currently turned off. "
            "This is a one-time install confirmation.</p>",
            f"Hub change-watcher installed on {host} — commit and card-update "
            "emails are currently turned off.",
            tag="hub-watch-installed")
    except Exception as e:  # noqa: BLE001
        return False, ("plist OK but the confirmation email FAILED — SMTP/creds "
                       "broken here, NOT going live: "
                       f"{type(e).__name__}: {str(e).splitlines()[0][:120]}")

    # 3) snapshot current state BEFORE going live (no backlog blast).
    p_ok, _ = _run_cmd([sys.executable, "-m", "automations.hub_push_watch.run",
                        "--init"], timeout_s=120)
    l_ok, _ = _run_cmd([sys.executable, "-m", "automations.hub_library_watch.run",
                        "--init"], timeout_s=120)

    # 4) (re)bootstrap the agent.
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, (f"snapshots push={'ok' if p_ok else 'FAIL'} "
                       f"lib={'ok' if l_ok else 'FAIL'}; bootstrap FAILED: "
                       f"{(boot.stdout or '').strip()[:150]}")
    pr = subprocess.run(["launchctl", "print", f"gui/{uid}/{label}"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    state = next((ln.strip() for ln in (pr.stdout or "").splitlines()
                  if "state =" in ln), "loaded")
    return True, (f"installed {label} · {state} · confirmation email sent · "
                  f"snapshots push={'ok' if p_ok else 'FAIL'} "
                  f"lib={'ok' if l_ok else 'FAIL'}")


def _action_install_mini_control_read(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the Mini Control READ LANE on THIS machine.

    The queue is one serial worker, so a `logtail` sits behind whatever report is
    in front of it. On 2026-08-27 an ad_sales_board backfill (3 chunks, ~22 min
    each) held it from 09:36 and fourteen rows stacked up behind — a
    tableau_screenshots `text_tracker` among them, an hour late — while every
    diagnostic read as a dead poller. This second job runs the same module with
    lane 'read' and takes ONLY the READONLY_ACTIONS, so a log read answers in
    seconds no matter what main is doing.

    Safe to run beside a live report: nothing in the read set writes a Sheet,
    sends a message, or touches the shared browser profile. The lanes split the
    queue by action name, so they never claim the same row, and each reclaims
    only its own orphans (a 22-min rerun is NOT an orphan to the read lane).

    Idempotent — re-run to redeploy after a plist change. Run `update` +
    `restart_poller` first so this action exists in the running poller."""
    ok, msg = _install_lane_agent(MINI_CONTROL_READ_LABEL, LANE_READ)
    if not ok:
        return ok, msg
    return True, msg + " · read lane live (20s) · reads no longer queue behind reruns"


def _action_install_mini_control_text(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the Mini Control TEXT LANE on THIS machine.

    2026-10-26: Carlos's NDS texts waited 2-4 hours on Lucy 2 behind a 1-hour
    sms_log pull and then a rerun stuck on a verification code — the queue's
    main lane is one serial worker. This job runs the same module with lane
    'text': it takes ONLY TEXT_ACTIONS and drains the local text outbox, so a
    text goes out in seconds whatever main is doing.

    Until this is installed (or whenever it is down for 3+ minutes) main keeps
    sending texts itself, so installing it — or failing to — never strands one.
    Sends are serialized machine-wide by automations/shared/messages_lock.py.

    The pre-flight pass sends whatever text rows are queued right now, exactly
    as the lane would a few seconds later — no test message is sent.

    macOS: Messages consent belongs to the python binary launchd runs, which
    is the same one main uses — prove it with a `textgroup` to a test group
    after installing. Idempotent; `update` + `restart_poller` first."""
    ok, msg = _install_lane_agent(MINI_CONTROL_TEXT_LABEL, LANE_TEXT)
    if not ok:
        return ok, msg
    return True, msg + " · text lane live (30s) · texts no longer queue behind reruns"


def _install_lane_agent(label: str, lane: str) -> tuple[bool, str]:
    """Write, lint, pre-flight and bootstrap one Mini Control lane's plist."""
    if sys.platform != "darwin":
        return False, (f"{label} is a macOS LaunchAgent — nothing to install "
                       f"on {sys.platform}")
    uid = os.getuid()
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists():
        return False, (f"missing {src_plist.name} — run `update` first to pull it")

    # 1) plist with THIS machine's repo path (same replace trick as the siblings).
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    # plutil accepts a plist that plistlib refuses (a '--' inside an XML comment
    # is the one that bit us — 2026-08-25, a phantom Hub card). Both must pass.
    try:
        import plistlib
        with open(dst_plist, "rb") as fh:
            plistlib.load(fh)
    except Exception as e:  # noqa: BLE001
        return False, (f"plutil linted OK but plistlib REFUSES it "
                       f"({type(e).__name__}) — check for '--' in an XML comment")

    # 2) one live pass before going live, so a broken lane is caught at install
    #    rather than by a read that silently never answers.
    ok, out = _run_cmd([sys.executable, "-m",
                        "automations.day_orchestrator.mini_control",
                        "--once", "--lane", lane], timeout_s=180)
    if not ok:
        return False, (f"plist OK but a {lane}-lane pass FAILED — NOT going live: "
                       f"{(out or '')[-160:]}")

    # 3) (re)bootstrap the agent.
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    pr = subprocess.run(["launchctl", "print", f"gui/{uid}/{label}"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    state = next((ln.strip() for ln in (pr.stdout or "").splitlines()
                  if "state =" in ln), "loaded")
    return True, f"installed {label} · {state}"


def _action_install_lucy2_digest(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the Lucy 2 daily summary LaunchAgent
    (com.alphalete.lucy2-digest) on THIS machine — meant for LUCY 1, which
    generates Lucy 2's 'what ran' summary from the shared Hub Activity log (so
    Lucy 2 is never touched). Regenerates the plist for the mini's path, runs a
    --dry-run smoke test (proves the read + render work, no email), then
    bootstraps it (noon daily). Run `update` + `restart_poller` first so this
    action exists in the running poller."""
    uid = os.getuid()
    label = "com.alphalete.lucy2-digest"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "lucy2_digest_daily.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # Smoke test — build the email to an .eml without sending, proving the Hub
    # Activity read + render + Lucy 2 hostname filter work here.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.machine_digest.run", "--dry-run",
         "--host", "Carloss-Mac-mini-2", "--label", "Lucy 2"],
        timeout_s=120, log_name="lucy2-digest-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT going live: {smoke[:150]}"

    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, (f"installed {label} (noon daily, reports Lucy 2 from here) · "
                  f"smoke test ok · {smoke[:80]}")


def _action_install_card_scheduler(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the card scheduler on THIS machine — auto-runs the
    uploaded Hub cards assigned to this runner (Lucy 1 / Lucy 2) at their
    scheduled time.

    Defaults to OBSERVE mode (logs "WOULD run X", executes nothing). Pass `live`
    as the args to actually run due cards:  `lucy install_card_scheduler live`.
    Re-run with/without `live` to flip modes. Run `update` + `restart_poller`
    first so this action exists in the running poller."""
    uid = os.getuid()
    label = "com.alphalete.card-scheduler"
    live = (args or "").strip().lower() == "live"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "card_scheduler_10min.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        if live:
            # flip the committed CARD_SCHEDULER_LIVE 0 -> 1
            text = text.replace(
                "<key>CARD_SCHEDULER_LIVE</key>\n        <string>0</string>",
                "<key>CARD_SCHEDULER_LIVE</key>\n        <string>1</string>")
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # Smoke test in OBSERVE mode regardless of live — proves the library read +
    # due-logic work here and reports which cards are assigned to this machine.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.card_scheduler.run"],
        timeout_s=180, log_name="card-scheduler-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT going live: {smoke[:150]}"

    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, (f"installed {label} · mode={'LIVE' if live else 'OBSERVE'} · "
                  f"{smoke[:110]}")


def _action_text_replies(args: str) -> tuple[bool, str]:
    """READ-ONLY: ask for a dump of what people wrote back in this machine's
    iMessage GROUPS, then read it with logtail.

      text_replies 5              # incoming group messages, last 5 days
      text_replies 5 Lucy         # only messages mentioning "Lucy"
      logtail text_replies.txt "" 200     # a few minutes later

    The poller itself cannot open chat.db (Full Disk Access is granted to the
    real Python binary, and the venv's python3.9 is a bash wrapper -- see
    deploy/sales_text_read_chat.py). So this only leaves a request file; the
    FDA reader LaunchAgent (com.alphalete.sales-text-reader, every few
    minutes on Lucy 1) writes output/logs/text_replies.txt on its next tick
    and consumes the request. Built 2026-10-12."""
    parts = (args or "").split()
    if parts and parts[0] == "fetch":
        # `text_replies fetch [needle]` -- hand back the dump itself (newest
        # first, capped to fit a Sheet cell) instead of logtail's two lines a
        # page. Plain file read, no FDA needed.
        out = REPO_ROOT / "output" / "logs" / "text_replies.txt"
        if not out.exists():
            return False, "no dump yet -- run `text_replies <days>` first and wait a tick"
        needle = " ".join(parts[1:]).strip().lower()
        lines = out.read_text(errors="replace").splitlines()
        head, body = lines[:3], lines[3:]
        if needle:
            body = [l for l in body if needle in l.lower()]
        # The Result cell keeps ~480 characters, so the dump goes to its own
        # tab of the control workbook instead (one line per row, cleared and
        # rewritten each fetch); the laptop reads the tab with gspread.
        try:
            sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
            title = "text_replies (%s)" % _machine_profile()
            try:
                ws = sh.worksheet(title)
                ws.clear()
            except Exception:  # noqa: BLE001 -- worksheet-not-found
                ws = sh.add_worksheet(title=title, rows=2000, cols=1)
            rows = [[l[:4000]] for l in (head + body)][:1900]
            ws.update("A1", rows, value_input_option="RAW")
        except Exception as e:  # noqa: BLE001
            return False, "dump read (%d lines) but the tab write failed: %s: %s" % (
                len(body), type(e).__name__, str(e)[:120])
        return True, ("%d line(s)%s written to the '%s' tab of the control workbook "
                      "(newest first)" % (len(body), " matching %r" % needle if needle else "", title))
    try:
        days = int(parts[0]) if parts else 3
    except ValueError:
        return False, "usage: text_replies <days> [needle]  |  text_replies fetch [needle]"
    needle = " ".join(parts[1:]).strip()
    req = Path.home() / ".config" / "recruiting-report" / "text_replies_request.json"
    try:
        req.parent.mkdir(parents=True, exist_ok=True)
        req.write_text(json.dumps({"days": days, "needle": needle,
                                   "asked": dt.datetime.now().isoformat(timespec="seconds")}))
    except OSError as e:
        return False, "could not leave the request: %s" % e
    return True, ("requested: last %d day(s)%s. The FDA reader writes "
                  "output/logs/text_replies.txt on its next tick (a few minutes); "
                  "then `logtail text_replies.txt \"\" 200`."
                  % (days, " mentioning %r" % needle if needle else ""))


def _action_approve_office(args: str) -> tuple[bool, str]:
    """approve_office <office key> [--channel C…] [--knocks] [--texts]: run
    icd_alerts.approve ON THIS LUCY. Needed for an office whose Slack lives in
    another workspace (Trang / FRESH SUCCESS, 2026-10-21): the bot token that
    can see her rooms is only on the posting Lucy, so a laptop run can neither
    resolve the channel nor check who is in it. Writes the sign-off exactly as
    a laptop run would; posts nothing."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "usage: approve_office <office key> [--channel C…] [--knocks] [--texts]"
    cmd = [sys.executable, "-m", "automations.icd_alerts.approve"] + parts
    try:
        r = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=600)
    except Exception as e:  # noqa: BLE001
        return False, "could not run approve: %s: %s" % (type(e).__name__, str(e)[:120])
    out = (r.stdout + "\n" + r.stderr).strip()
    out = "\n".join(l for l in out.splitlines() if "Warning" not in l and "warnings.warn" not in l)
    return r.returncode == 0, out[-1400:]


def _action_logdump(args: str) -> tuple[bool, str]:
    """READ-ONLY: copy a whole output/logs file into a tab of the control
    workbook, one line per row, so the laptop can read all of it at once.

      logdump rerun-2026-10-20-134757-hasani_metrics.log

    logtail answers two or three lines a page for a long-lined log, and the
    Result cell keeps ~480 characters; a 350-line log took seven round trips
    and still did not show its board counts (Hasani's dry run, 2026-10-20).
    The tab is 'logdump (<machine>)', cleared and rewritten each call."""
    name = (args or "").strip().strip('"').strip("'")
    if not name or "/" in name or ".." in name:
        return False, "usage: logdump <file name in output/logs>"
    path = REPO_ROOT / "output" / "logs" / name
    if not path.exists():
        return False, "no log in output/logs named %r" % name
    lines = path.read_text(errors="replace").splitlines()
    try:
        sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
        title = "logdump (%s)" % _machine_profile()
        try:
            ws = sh.worksheet(title)
            ws.clear()
        except Exception:  # noqa: BLE001 -- worksheet-not-found
            ws = sh.add_worksheet(title=title, rows=4000, cols=1)
        rows = [[name]] + [[l[:4000]] for l in lines][:3900]
        ws.update("A1", rows, value_input_option="RAW")
    except Exception as e:  # noqa: BLE001
        return False, "read %d line(s) but the tab write failed: %s: %s" % (
            len(lines), type(e).__name__, str(e)[:120])
    return True, "%d line(s) of %s written to the '%s' tab" % (len(lines), name, title)


def _action_peek(args: str) -> tuple[bool, str]:
    """READ-ONLY: copy a text file from this machine's repo into output/logs so
    `logtail` can read it. Writes nothing else and never leaves the repo.

      peek output/_harvest_office_addresses.py
      peek output/icd_office_addresses_unparsed/rashad-reed.html

    WHY THIS EXISTS. `logtail` can only read output/logs, and the things that
    explain a failed scrape are never there: the raw HTML a parser choked on,
    the JSON a run left behind, the one-off script that did work once. Reading
    those used to mean running the scrape again from a laptop, which on an
    ownerville job means stealing the session from this very machine. Copying
    the bytes into the one directory the existing reader can see costs nothing
    and answers the question on the first try.

    The path must resolve INSIDE the repo and the file must be text — this is a
    diagnostic window, not a file server."""
    raw = (args or "").strip().strip('"').strip("'")
    if not raw:
        return False, "usage: peek <path relative to the repo>"
    try:
        target = (REPO_ROOT / raw).resolve()
        target.relative_to(REPO_ROOT.resolve())
    except Exception:  # noqa: BLE001
        return False, f"refused: {raw!r} is outside the repo"
    if not target.exists() or not target.is_file():
        return False, f"no such file: {raw}"
    size = target.stat().st_size
    if size > 4 * 1024 * 1024:
        return False, f"{raw} is {size // 1024} KB — too big to copy"
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return False, f"could not read {raw}: {type(e).__name__}: {e}"
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")[:60]
    dest = REPO_ROOT / "output" / "logs" / f"peek-{slug}-{stamp}.log"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    lines = text.count(chr(10)) + 1
    return True, (f"copied {raw} ({size} bytes, {lines} lines) -> "
                  f"{dest.name} · read it with `lucy logtail {dest.stem} "
                  f"<pattern> <n>`")


# --- Raf's 2nd-round interview audit bot (Lucy 1) ------------------------------
# The bot lives OUTSIDE the repo (~/2nd-rd-audits, Colten's copy in
# ~/2nd-rd-audits-colten), so peek/logtail can't see it and SSH only
# works from the office LAN. On 2026-10-19 its audit watcher crash-looped all
# night while Megan was off-site and the queue was the only way in. These three
# give the queue a window into that folder: list it, copy a file into
# output/logs for `logtail`, and move ONE poison file aside. Nothing deletes.
_AUDIT_BOT_SECRET_RE = re.compile(r"(^|/)\.env|token|secret|credential|key",
                                  re.I)


def _audit_bot_root(parts: list) -> tuple[Path, list, str]:
    """Pop an optional leading `colten` and return (bot folder, rest, label)."""
    # The WHOLE bot folder, not just .runtime: the audio queue (inbox/,
    # processed/) sits beside .runtime, and the poison file is in inbox/.
    if parts and parts[0].lower() == "colten":
        return Path.home() / "2nd-rd-audits-colten", parts[1:], "colten"
    return Path.home() / "2nd-rd-audits", parts, "raf"


def _audit_bot_path(root: Path, raw: str) -> Path | None:
    """`raw` resolved under `root`, or None if it escapes the bot folder."""
    try:
        target = (root / raw).resolve()
        target.relative_to(root.resolve())
    except Exception:  # noqa: BLE001
        return None
    return target


def _audit_bot_dump(label: str, what: str, text: str) -> str:
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", what.lower()).strip("-")[:50] or "root"
    dest = REPO_ROOT / "output" / "logs" / f"auditbot-{label}-{slug}-{stamp}.log"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return dest.stem


def _action_audit_bot_ls(args: str) -> tuple[bool, str]:
    """READ-ONLY: list a folder of the audit bot (newest first) plus its running
    watcher processes, into output/logs for `logtail`.

      audit_bot_ls                 Raf's bot folder
      audit_bot_ls inbox           a subfolder
      audit_bot_ls colten inbox    Colten's copy"""
    root, rest, label = _audit_bot_root(shlex.split(args or ""))
    sub = rest[0] if rest else "."
    target = _audit_bot_path(root, sub)
    if target is None:
        return False, f"refused: {sub!r} is outside {root}"
    if not target.is_dir():
        return False, f"no such folder: {target}"
    rows = []
    for p in target.iterdir():
        try:
            st = p.stat()
        except OSError:
            continue
        rows.append((st.st_mtime, p.name + ("/" if p.is_dir() else ""),
                     st.st_size))
    rows.sort(reverse=True)
    out = [f"{target}  ({len(rows)} entries, newest first)"]
    for mtime, name, size in rows:
        when = dt.datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M")
        out.append(f"{when}  {size:>11,}  {name}")
    try:
        ps = subprocess.run(["ps", "-axo", "pid,lstart,command"],
                            capture_output=True, text=True, timeout=15).stdout
        procs = [l.strip() for l in ps.splitlines()
                 if re.search(r"audit\.py|slack_watcher|heartbeat\.sh", l)
                 and "ps -axo" not in l]
    except Exception as e:  # noqa: BLE001
        procs = [f"(ps failed: {e})"]
    out += ["", "PROCESSES:"] + (procs or ["(none)"])
    stem = _audit_bot_dump(label, "ls-" + sub, "\n".join(out) + "\n")
    return True, (f"{len(rows)} entries in {sub}, {len(procs)} bot process(es) "
                  f"-> `lucy logtail {stem} . 40`")


def _action_audit_bot_peek(args: str) -> tuple[bool, str]:
    """READ-ONLY: copy a text file from the audit bot folder into output/logs so
    `logtail` can read it. Secrets files (.env, tokens, keys) are refused. A
    file over 4 MB is copied as its LAST 4 MB (a log's end is what matters).

      audit_bot_peek .runtime/watcher.log
      audit_bot_peek colten .runtime/heartbeat.log"""
    root, rest, label = _audit_bot_root(shlex.split(args or ""))
    if not rest:
        return False, "usage: audit_bot_peek [colten] <file under the bot folder>"
    raw = rest[0]
    if _AUDIT_BOT_SECRET_RE.search(raw):
        return False, f"refused: {raw!r} looks like a secrets file"
    target = _audit_bot_path(root, raw)
    if target is None:
        return False, f"refused: {raw!r} is outside {root}"
    if not target.is_file():
        return False, f"no such file: {target}"
    size = target.stat().st_size
    cap = 4 * 1024 * 1024
    with open(target, "rb") as fh:
        if size > cap:
            fh.seek(size - cap)
        data = fh.read()
    text = data.decode("utf-8", errors="replace")
    stem = _audit_bot_dump(label, raw, text)
    note = " (last 4 MB)" if size > cap else ""
    return True, (f"copied {raw} ({size:,} bytes{note}) -> "
                  f"`lucy logtail {stem} <pattern> <n>`")


def _action_audit_bot_quarantine(args: str) -> tuple[bool, str]:
    """MOVE one file out of the audit bot's way into <bot folder>/failed/ — the fix
    for a poison inbox file the watcher re-audits (and dies on) every pass.
    Never deletes, never overwrites: a name already in failed/ is refused.

      audit_bot_quarantine inbox/slack-123_WhatsApp_Audio.mp4
      audit_bot_quarantine colten inbox/<file>"""
    root, rest, label = _audit_bot_root(shlex.split(args or ""))
    if not rest:
        return False, "usage: audit_bot_quarantine [colten] <file under the bot folder>"
    raw = rest[0]
    src = _audit_bot_path(root, raw)
    if src is None:
        return False, f"refused: {raw!r} is outside {root}"
    if not src.is_file():
        return False, f"no such file: {src}"
    failed = root / "failed"
    if src.parent.resolve() == failed.resolve():
        return False, f"{src.name} is already in failed/"
    dest = failed / src.name
    if dest.exists():
        return False, f"refused: failed/{src.name} already exists"
    failed.mkdir(exist_ok=True)
    os.rename(src, dest)
    return True, (f"[{label}] moved {raw} -> failed/{src.name} "
                  f"({dest.stat().st_size:,} bytes, nothing deleted)")


# The bot's code lived ONLY on Lucy 1 — no history, and no way to read or change
# it from off the office LAN. snapshot copies it INTO the repo (and pushes);
# deploy copies the repo's version back into .runtime. Secrets never travel:
# .env is never copied, and any file whose text looks like a token is skipped.
# (Megan OK'd the bot's code living in the private Hub repo, 2026-10-20.)
# Code only. The .json files next to it are the bot's DATA (rep + owner
# names, spend, Slack thread map) — those stay on Lucy 1.
_AUDIT_BOT_CODE_EXT = {".py", ".sh", ".md"}
_AUDIT_BOT_TOKEN_RE = re.compile(r"xox[abpr]-|xapp-|AIza[0-9A-Za-z_-]{20}|sk-[A-Za-z0-9]{20}")


def _audit_bot_repo_dir(label: str) -> Path:
    return REPO_ROOT / "automations" / "audit_bot" / label


def _action_audit_bot_snapshot(args: str) -> tuple[bool, str]:
    """Copy the audit bot's CODE (top-level .py/.sh/.txt/.md/.json in .runtime,
    no .env, nothing that contains a token) into automations/audit_bot/<raf|
    colten>/ and commit + push ONLY that folder.

      audit_bot_snapshot
      audit_bot_snapshot colten"""
    root, _rest, label = _audit_bot_root(shlex.split(args or ""))
    rt = root / ".runtime"
    if not rt.is_dir():
        return False, f"no such folder: {rt}"
    dest = _audit_bot_repo_dir(label)
    dest.mkdir(parents=True, exist_ok=True)
    copied, skipped = [], []
    for p in sorted(rt.iterdir()):
        if not p.is_file() or p.suffix.lower() not in _AUDIT_BOT_CODE_EXT:
            continue
        if _AUDIT_BOT_SECRET_RE.search(p.name) or p.stat().st_size > 512 * 1024:
            skipped.append(p.name)
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if _AUDIT_BOT_TOKEN_RE.search(text):
            skipped.append(p.name + " (token)")
            continue
        (dest / p.name).write_text(text, encoding="utf-8")
        copied.append(p.name)
    rel = str(dest.relative_to(REPO_ROOT))

    def _git(*a):
        return subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                              capture_output=True, text=True, timeout=120)
    _git("add", "--", rel)
    if _git("diff", "--cached", "--quiet", "--", rel).returncode == 0:
        return True, (f"{len(copied)} file(s) already match the repo — nothing "
                      f"to commit. skipped: {', '.join(skipped) or 'none'}")
    r = _git("-c", "user.name=Alphalete Runner",
             "-c", "user.email=alphaletereporting@gmail.com",
             "commit", "-m",
             f"audit bot: snapshot {label}'s live code from Lucy 1\n\n"
             f"- {len(copied)} file(s) from ~/{root.name}/.runtime\n"
             f"- skipped (secrets/size): {', '.join(skipped) or 'none'}\n\n"
             "Co-Authored-By: Claude <noreply@anthropic.com>", "--", rel)
    if r.returncode != 0:
        return False, f"commit failed: {(r.stderr or r.stdout).strip()[:200]}"
    r = _git("pull", "--rebase", "--autostash", "origin", "main")
    if r.returncode != 0:
        return False, f"rebase failed (commit is local): {(r.stderr or r.stdout).strip()[:200]}"
    r = _git("push", "origin", "HEAD:main")
    if r.returncode != 0:
        return False, f"push failed (commit is local): {(r.stderr or r.stdout).strip()[:200]}"
    head = _git("log", "--oneline", "-1").stdout.strip()
    return True, (f"pushed {head[:60]} · {len(copied)} file(s) · skipped: "
                  f"{', '.join(skipped) or 'none'}")


def _action_audit_bot_deploy(args: str) -> tuple[bool, str]:
    """Install the repo's copy of named bot files into .runtime, then restart
    ONLY the audit watcher. The old files go to .runtime/backup-<stamp>/ first,
    and a .py that doesn't compile is refused before anything is touched.

      audit_bot_deploy audit.py
      audit_bot_deploy colten audit.py slack_watcher.py"""
    import shutil
    root, names, label = _audit_bot_root(shlex.split(args or ""))
    if not names:
        return False, "usage: audit_bot_deploy [colten] <file> [file…]"
    rt, src_dir = root / ".runtime", _audit_bot_repo_dir(label)
    for n in names:
        if "/" in n or ".." in n or _AUDIT_BOT_SECRET_RE.search(n):
            return False, f"refused: {n!r}"
        if not (src_dir / n).is_file():
            return False, f"not in the repo: {src_dir.name}/{n} (run `update` first?)"
        if n.endswith(".py"):
            c = subprocess.run([sys.executable, "-m", "py_compile", str(src_dir / n)],
                               capture_output=True, text=True, timeout=60)
            if c.returncode != 0:
                return False, f"{n} does not compile — nothing deployed: {c.stderr.strip()[-200:]}"
    backup = rt / f"backup-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir()
    for n in names:
        if (rt / n).exists():
            shutil.copy2(rt / n, backup / n)
        shutil.copy2(src_dir / n, rt / n)
    # Restart the audit watcher (the heartbeat brings it straight back). Only
    # processes whose working folder is THIS bot copy — never the other twin.
    killed = []
    ps = subprocess.run(["ps", "-axo", "pid,command"], capture_output=True,
                        text=True, timeout=15).stdout
    for line in ps.splitlines():
        if "audit.py --watch" not in line:
            continue
        pid = line.split()[0]
        cwd = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"],
                             capture_output=True, text=True, timeout=15).stdout
        if any(l == "n" + str(rt) for l in cwd.splitlines()):
            subprocess.run(["kill", pid], timeout=15)
            killed.append(pid)
    return True, (f"[{label}] deployed {', '.join(names)} (old copies in "
                  f"{backup.name}/); stopped audit watcher pid(s) "
                  f"{', '.join(killed) or 'none found'} — heartbeat restarts it "
                  "within 5 min")


def _action_night_knocks_resend(args: str) -> tuple[bool, str]:
    """Mail a PAST night's knocking boards to the offices that never got
    theirs, with a "sorry, a glitch made this late" line at the top (same
    subject: owners filter on it).

      night_knocks_resend 2026-11-19
      night_knocks_resend 2026-11-19 <office name>

    No office = every office whose board failed OR whose whole wave failed
    that night (11/19: the Pacific wave of seven captainships, ownerville).
    Anyone already mailed for that night is skipped, so running it twice sends
    nobody twice. LIVE: it goes to the owners, like the nightly send. Run it
    on Lucy 3, where the night's state file lives."""
    parts = (args or "").strip().split(None, 1)
    if not parts or not re.match(r"^\d{4}-\d{2}-\d{2}$", parts[0]):
        return False, "usage: night_knocks_resend YYYY-MM-DD [office name]"
    cmd = [sys.executable, "-u", "-m",
           "automations.captainship_night_knocks.run",
           "--resend", parts[0], "--send", "--live"]
    if len(parts) > 1:
        cmd += ["--office", parts[1].strip().strip('"').strip("'")]
    return _run_cmd(cmd, timeout_s=45 * 60,
                    log_name="night-knocks-resend-%s.log" % parts[0])


def _action_install_night_knocks(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the NIGHT KNOCKS sender on THIS machine — the
    daily knocking sheet mailed at 9 PM in each office's own clock, one thread
    per captain filled in wave by wave (Raf, #l10-alphalete 2026-09-07).

    INSTALL IT ON LUCY 3. It impersonates ICDs in ownerville, which needs that
    machine's session, and it deliberately stands aside while knocks_intraday's
    own 9 PM boards are running there.

    Ships in SAMPLE mode: Raf's captainship only, mailed to Raf and Eve only,
    which is also the only mode that trusts the harvested timezone table. Pass
    `live` to install the real send instead — and read
    captainship_night_knocks/zones.py first, because live refuses every zone a
    person has not confirmed.

    Run `update` + `restart_poller` first so this action exists in the running
    poller. Read a night with `lucy logtail night_knocks_<YYYYMMDD>`."""
    uid = os.getuid()
    label = "com.alphalete.night-knocks"
    live = (args or "").strip().lower() == "live"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "night_knocks.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        if live:
            # The committed args are the sample's. Live is the same job with
            # the recipient allowlist off and harvested zones refused.
            text = text.replace("<string>--sample</string>",
                                "<string>--live</string>")
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # Smoke test in PLAN mode: it reads the roster and the zone table and says
    # what tonight would send, and it opens NO browser and mails nobody. That
    # is the half that has to work on this machine; the browser half is proven
    # every night by the intraday boards.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-u", "-m", "automations.captainship_night_knocks.run",
         "--plan"] + ([] if live else ["--sample"]),
        timeout_s=300, log_name="night-knocks-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT installed: {smoke[:150]}"

    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}",
                           str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if boot.returncode != 0:
        return False, (f"smoke ok; bootstrap FAILED: "
                       f"{(boot.stdout or '').strip()[:150]}")
    return True, (f"installed {label} · mode={'LIVE' if live else 'SAMPLE'} · "
                  f"{smoke[:110]}")


def _action_install_interviewer_appearance(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the INTERVIEWER APPEARANCE check on THIS machine.
    INSTALL IT ON LUCY 3 (Eve 12/2): Megan asked for nothing more on Lucy 1,
    and Lucy 3's Slack token downloads the 1st-round screenshots (proven by
    the 12/2 sample). At 10:15 and 14:15 Central it checks the new screenshots of the offices
    in ad_photo_threads/config.APPEARANCE_OFFICES and posts in
    #interviewers-compliance.

    Run `update` + `restart_poller` first so this action exists in the running
    poller. Read a day with `lucy logtail interviewer_appearance_<YYYYMMDD>`."""
    uid = os.getuid()
    label = "com.alphalete.interviewer-appearance"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "interviewer_appearance.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # Smoke test, READ-ONLY: today's sheet + Slack threads, no downloads, posts
    # nothing. Proves this machine can read them before anything is scheduled.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-u", "-m", "automations.ad_photo_threads.run",
         "--dry-run", "--no-images"],
        timeout_s=300, log_name="interviewer-appearance-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT installed: {smoke[:150]}"

    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}",
                           str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if boot.returncode != 0:
        return False, (f"smoke ok; bootstrap FAILED: "
                       f"{(boot.stdout or '').strip()[:150]}")
    return True, f"installed {label} (10:15 + 14:15 CT) · {smoke[:110]}"


def _action_install_ad_photo_threads(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the AD PHOTO THREADS nightly poster on THIS
    machine (Lucy 1 — its Slack token is the one that can download the
    screenshots). Raf 2026-09-21: every evening, the day's 1st-round Zoom
    screenshots go into one pinned thread per Indeed ad, a fresh thread each
    week, in #rafs-office-recruiting-11280.

    Ticks every 30 min; run.py's `--nightly` posts the day once after 7 PM
    Central (Mon-Sat) and is a no-op otherwise. Run `update` + `restart_poller`
    first so this action exists in the running poller. Read a night with
    `lucy logtail ad_photo_threads_<YYYYMMDD>`."""
    uid = os.getuid()
    label = "com.alphalete.ad-photo-threads"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "ad_photo_threads.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    try:
        os.chmod(wrapper, 0o755)
    except Exception:  # noqa: BLE001
        pass

    # Smoke test, READ-ONLY: today's sheet + Slack threads, text summary, no
    # downloads, posts nothing. Proves the sheet is shared with this machine
    # and the threads are readable before anything is scheduled.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-u", "-m", "automations.ad_photo_threads.run",
         "--dry-run", "--no-images"],
        timeout_s=300, log_name="ad-photo-threads-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT installed: {smoke[:150]}"

    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}",
                           str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)
    if boot.returncode != 0:
        return False, (f"smoke ok; bootstrap FAILED: "
                       f"{(boot.stdout or '').strip()[:150]}")
    return True, f"installed {label} · {smoke[:120]}"


def _action_install_jiraiya(args: str) -> tuple[bool, str]:
    """Install 'Jiraiya' on THIS machine: the always-on /dd Socket Mode listener
    (com.alphalete.jiraiya-bot, KeepAlive) + the 3am nightly DD pre-harvest
    (com.alphalete.due-diligence-harvest). Run `update` + `restart_poller` first
    so this action exists in the running poller.

    Refuses to bootstrap the KeepAlive listener unless BOTH Slack tokens are
    already on the machine (~/.config/recruiting-report/dd-bot-token = xoxb,
    dd-app-token = xapp) — otherwise it would just crash-loop. Tokens are secrets
    and can't ride the control sheet, so a human places them once by hand; this
    only wires the launchd jobs around them. Smoke-tests the import first so a
    Python-3.9-incompatible line fails loud here instead of silently.

    Pass `bot-only` to (re)install just the listener, `harvest-only` for just the
    3am job; default installs both."""
    uid = os.getuid()
    mode = (args or "").strip().lower() or "both"
    cfg = Path.home() / ".config" / "recruiting-report"
    bot_tok, app_tok = cfg / "dd-bot-token", cfg / "dd-app-token"

    want_bot = mode in ("both", "bot-only")
    want_harvest = mode in ("both", "harvest-only")
    if mode not in ("both", "bot-only", "harvest-only"):
        return False, "args must be blank, 'bot-only', or 'harvest-only'"

    # 1) Tokens must exist before we bootstrap a KeepAlive listener.
    if want_bot:
        missing = [p.name for p in (bot_tok, app_tok) if not p.exists()]
        if missing:
            return False, (f"NOT installing the listener — missing token(s) on "
                           f"{__import__('socket').gethostname()}: {', '.join(missing)} "
                           f"in {cfg}. A human must place them by hand (secrets can't "
                           f"ride the control sheet), then re-queue install_jiraiya.")

    # 2) Smoke-test the import — catches a 3.9-incompatible line loudly.
    ok, out = _run_cmd([sys.executable, "-c",
                        "import automations.due_diligence.bot, "
                        "automations.due_diligence.run"],
                       timeout_s=120, log_name="jiraiya-install-smoke.log")
    if not ok:
        return False, f"import smoke test FAILED — not installing: {out[:200]}"

    jobs = []
    if want_bot:
        jobs.append(("com.alphalete.jiraiya-bot", "jiraiya_bot.sh"))
    if want_harvest:
        jobs.append(("com.alphalete.due-diligence-harvest", "due_diligence_harvest.sh"))

    done = []
    for label, wrapper_name in jobs:
        src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
        wrapper = REPO_ROOT / "deploy" / wrapper_name
        dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
        if not src_plist.exists() or not wrapper.exists():
            return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                           "`update` first to pull them")
        try:
            text = src_plist.read_text().replace(
                "/Users/megan/1st Claude Folder", str(REPO_ROOT))
            dst_plist.parent.mkdir(parents=True, exist_ok=True)
            dst_plist.write_text(text)
            os.chmod(wrapper, 0o755)
        except Exception as e:  # noqa: BLE001
            return False, f"{label}: couldn't write plist/chmod: {str(e).splitlines()[0][:140]}"
        lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if lint.returncode != 0:
            return False, f"{label}: plist lint failed: {(lint.stdout or '')[:160]}"
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if boot.returncode != 0:
            return False, f"{label}: bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
        done.append(label)

    tail = " · listener is KeepAlive (starts now); harvest runs 3am CST." \
        if want_bot else " · harvest runs 3am CST."
    return True, (f"installed: {', '.join(done)}{tail} "
                  "Stop the laptop's jiraiya-bot so only one Socket Mode listener runs.")


def _action_appstream_status(args: str) -> tuple[bool, str]:
    """Read-only: how long do the AppStream + ownerville sessions still have?

    `lucy diag` reports the ownerville file's AGE and nothing about AppStream, so
    until 2026-08-24 there was NO remote way to see whether the AppStream session
    was alive -- you found out when a report failed. Reads the two stored tokens;
    no network, no Cloudflare risk, nothing written."""
    # log_name is load-bearing: the result cell keeps only the TAIL, and AppStream
    # prints BEFORE ownerville, so without a log the one line worth reading is
    # the one that gets cut (Eve 2026-08-24).
    # Read it whole with: lucy logtail appstream-status
    cmd = [sys.executable, "-m", "automations.shared.appstream_watch", "--status"]
    return _run_cmd(cmd, timeout_s=120, log_name="appstream-status.log")


def _action_watch_test(args: str) -> tuple[bool, str]:
    """Fire appstream_watch's one-off test ping so Megan/Eve can confirm the 6pm
    session-expiry Slack DM actually delivers — WITHOUT waiting for a real lapse
    or being physically at the mini. No side effects beyond the Slack message."""
    cmd = [sys.executable, "-m", "automations.shared.appstream_watch", "--test-ping"]
    return _run_cmd(cmd, timeout_s=120)


def _action_reseed_appstream(args: str) -> tuple[bool, str]:
    """Drive the AppStream login to mint a fresh session. Runs UNATTENDED: the
    Cloudflare box clears itself given 20-30s before submit, on AppStream and
    ownerville alike (resources/lucy-login-standard.md). Nobody has to be at the
    machine — if this fails, the cause is a wrong username, a poisoned profile
    or AppStream itself, not a missing human."""
    cmd = [sys.executable, "-m", "automations.shared.tableau_patchright",
           "--appstream-login"]
    ok, res = _run_cmd(cmd, timeout_s=12 * 60)
    return ok, res


def _action_appstream_renew_probe(args: str) -> tuple[bool, str]:
    """Does USING the console renew its rqst token? Read-only diagnostic.

    Settles the question the last ten AppStream fixes were built on top of
    without checking. Navigates two report views, then runs an idle-reload
    control in the same session, recording the token id at every step — see
    automations.shared.appstream_renew_probe. Writes nothing, and yields the
    profile immediately if a real report wants it.

    NOT in READONLY_ACTIONS despite writing nothing: it takes the shared browser
    profile, which is exactly what that lane promises not to touch.

    Args: passed through, e.g. '--settle-min 10'."""
    parts = (args or "").split()
    cmd = [sys.executable, "-m", "automations.shared.appstream_renew_probe"] + parts
    # DERIVE the timeout from the hold the caller asked for. A fixed 30 min
    # killed the first near-expiry run at 08:31 on 2026-08-28 — it was asked to
    # hold 58 min before navigating, which is the entire point of that flag, and
    # the harness cut it off before it ever ran a step. A probe whose whole job
    # is waiting must not be timed out by a constant that predates the waiting.
    hold = 0.0
    for flag in ("--pre-settle-min", "--settle-min"):
        if flag in parts:
            try:
                hold += float(parts[parts.index(flag) + 1])
            except (IndexError, ValueError):
                pass
    return _run_cmd(cmd, timeout_s=int((hold + 20) * 60),
                    log_name="appstream-renew-probe.log")


def _action_push_appstream_fleet(args: str) -> tuple[bool, str]:
    """RETIRED — a machine does not get its AppStream session from another one.

    Megan 2026-09-02: "one machine CANNOT depend on another, we don't want 1
    taking them all down."

    Its premise held while every runner shared the rcaptain login: then a pushed
    storage_state was the same session, only fresher. Since the per-person
    migration it is an IDENTITY SWAP — Lucy 1 is 'Lucy Reports', the resume
    pusher is 'Lucy Resume Pushing', and installing one machine's cookies on
    another makes that machine somebody else for every office lookup behind it.

    Its second premise is gone too: it existed because a tokenless machine could
    only be rescued by "asking a person to clear a Turnstile". That check clears
    itself given ~30s before submit, so a tokenless machine logs ITSELF back in.

    Refused, not deleted — a queued row from before this change should say why
    it did nothing rather than quietly overwriting three machines' identities."""
    return False, (
        "RETIRED (Megan 2026-09-02). Pushing a session swaps the destination "
        "machine's IDENTITY, and a fleet fed by one donor dies with the donor. "
        "Each Lucy logs itself in — the Cloudflare check clears itself. On the "
        "machine that needs a session: `--appstream-login`, then verify BOTH "
        "logins with `login_check` (ownerville and AppStream are separate and "
        "one passing says nothing about the other).")


def _dead_action_push_appstream_fleet(args: str) -> tuple[bool, str]:
    """Push THIS machine's live AppStream session to every runner — no human.

    Why this exists (Megan 2026-08-27: "I should not have to ever re-seed").
    `--appstream-push-fleet` has always been able to do this, but only from a
    keyboard, so it was treated as the second half of a HUMAN re-seed. It isn't:
    it reads a saved session that already has a token and ships it. When Lucy 1
    and Lucy 3 went tokenless for ten hours today, Lucy 2's holder was exporting
    a live session the whole time, six minutes stale — the fix was sitting on the
    fleet and there was no way to reach it except by asking a person to clear a
    Turnstile that did not need clearing.

    Read-only against the source machine, and the command refuses a session with
    no rqst_ token, so it can never distribute a dead one. Each destination
    installs + verifies its own copy (set_appstream_state) and blanks the
    session from the queue when it finishes.

    IN THE READ LANE on purpose, with one caveat worth naming: it does write —
    the control-queue rows it enqueues on the other machines' tabs. What the
    read lane actually protects is the shared browser profile and the reports
    using it, and this touches neither. It has to be here, because the lane it
    would otherwise sit in is exactly the one jammed behind a long backfill on
    the night you need this most (Lucy 2, 2026-08-27)."""
    cmd = [sys.executable, "-m", "automations.shared.tableau_patchright",
           "--appstream-push-fleet"]
    ok, res = _run_cmd(cmd, timeout_s=5 * 60, log_name="appstream-push-fleet.log")
    return ok, res + (" — each machine installs + verifies its own copy"
                      if ok else " — this machine has no live session to give")


def _action_sheets_login(args: str) -> tuple[bool, str]:
    """The Sales Board SCREENSHOT profile — check it, or open its Google login.

      sheets_login check   headless probe: can the saved profile open the sheet?
      sheets_login         open the headed login so a HUMAN finishes the Google
                           sign-in (2FA) on the mini's screen

    Why: captainship_drafts §1 (Product Summary + Captainship Units) is a real
    browser screenshot of the Sales Board, driven by a dedicated Chrome profile
    logged in as alphaletereporting@. On 2026-07-25 that profile was signed out
    and 9 of 12 captains lost §1. It can't be fixed by shipping a file the way
    set_gmail_token does — Chrome seals its cookies with an OS-level key
    (macOS Keychain / Windows DPAPI), so a profile copied off another machine is
    unreadable. Same shape as reseed_appstream: this only launches the
    legitimate human-cleared flow.

    `check` is read-only and safe to run any time; prefer it before queueing the
    interactive form, which ties up the poller until someone acts."""
    mode = (args or "").strip().lower() or "login"
    if mode not in ("login", "check"):
        return False, ("sheets_login takes 'check' (headless probe) or nothing "
                       "(open the login for a human)")
    cmd = [sys.executable, "-m", "automations.captainship_drafts.sheet_shot", mode]
    ok, res = _run_cmd(cmd, timeout_s=(3 * 60 if mode == "check" else 8 * 60),
                       log_name=f"sheets_login-{mode}.log")
    if mode == "check":
        return ok, res + (" — profile is signed in" if ok
                          else " — SIGNED OUT: queue `sheets_login` and finish "
                               "the Google sign-in on the mini's screen")
    return ok, res + " (needs a human to finish the Google sign-in on the mini)"


def _action_blueink_login(args: str) -> tuple[bool, str]:
    """Blue Ink — check the saved session, or open its login for a human.

      blueink_login check   is the saved session still good on this machine?
      blueink_login         open the headed browser so a HUMAN signs in on
                            THIS machine's screen (Google SSO + 2FA)

    WHY IT IS A QUEUE ACTION AT ALL. Lucy 2 takes no SSH, and this is the one
    login in the repo that genuinely cannot be automated: on the Unlimited
    Annual plan an API-created bundle bills against Bulk Envelopes (50/year,
    already spent), so the sends have to go through the web app — and a web
    session that can SEND documents is deliberately never minted from a
    stored password in a public repo. A person signs in; nothing here types
    anything. Same shape as sheets_login and reseed_appstream: this only
    LAUNCHES the legitimate human-cleared flow on the right machine.

    Before this existed the alert could only say "go to Lucy 2 and type
    this", which is a terminal command handed to whoever is nearest the
    machine — and on 2026-09-24 the session had been dead since the 23rd
    with nobody able to start it from anywhere else.

    NOT machine-bound, unlike ownerville/AppStream: Blue Ink is one shared
    account and the saved state does not encode WHICH machine you are. It
    still has to be seeded on the box that runs the sweep and the Monday
    send, because that is where the file is read from.

    `check` is read-only and safe any time. Prefer it first — the interactive
    form ties up the poller for up to ten minutes waiting for a person."""
    mode = (args or "").strip().lower() or "login"
    if mode not in ("login", "check"):
        return False, ("blueink_login takes 'check' (read-only probe) or "
                       "nothing (open the login for a human)")
    cmd = [sys.executable, "-m", "automations.blueink_docs.session",
           "--check" if mode == "check" else "--login"]
    # session.login() waits 600s for the sign-in on its own, so anything
    # under that kills the browser out from under whoever is mid-2FA and
    # reports a failure that never happened. Browser start + teardown on top.
    ok, res = _run_cmd(cmd, timeout_s=(3 * 60 if mode == "check" else 13 * 60),
                       log_name="blueink_login-{}.log".format(mode))
    if mode == "check":
        return ok, res + (" — the session is good" if ok else
                          " — NO SESSION: queue `blueink_login` on this "
                          "machine and sign in as alphaletemarketing@gmail.com")
    return ok, res + (" — signed in and saved" if ok else
                      " — nothing was saved; the browser is open on that "
                      "machine's screen for up to 10 minutes, so re-queue it "
                      "when somebody can be there")


def _action_set_sheets_cookies(args: str) -> tuple[bool, str]:
    """Replay an exported Google session into THIS machine's screenshot profile.

    The escape hatch from sheets_login's one hard requirement: a human at the
    screen for 2FA. Nobody sits at Lucy 1, so the captainship drafts have been
    building on Eve's laptop instead — which only works when her laptop is on,
    and the whole point of a scheduled runner is that it isn't conditional on
    that.

    This is NOT the profile copy _action_sheets_login rules out. That fails
    because Chrome seals its cookie store with an OS-level key, so the files are
    unreadable elsewhere. Here Playwright reads the cookies out through Chrome's
    own API on the source machine — already decrypted — and hands them to this
    machine's Chrome, which re-seals them with ITS key. The OS key never travels.

    Args is the JSON produced by `sheet_shot export-cookies` on a machine where
    the profile IS signed in. It is a live Google session: CLEAR THE ARGS CELL
    once this shows done, same as the token actions.

    Google may refuse a session replayed onto different hardware and a different
    OS. A failure here is expected-ish and costs nothing — it just means the
    human login is still the only way in."""
    import json

    blob = (args or "").strip()
    if not blob.startswith("["):
        return False, ("set_sheets_cookies needs the JSON array from "
                       "`sheet_shot export-cookies` as the Args")
    try:
        cookies = json.loads(blob)
    except Exception as e:  # noqa: BLE001
        return False, f"Args is not valid JSON: {str(e)[:120]}"
    if not cookies:
        return False, "no cookies in the Args"
    path = (Path.home() / ".config" / "recruiting-report" / "sheets-cookies.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(blob, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    cmd = [sys.executable, "-m", "automations.captainship_drafts.sheet_shot",
           "seed-cookies", str(path)]
    ok, res = _run_cmd(cmd, timeout_s=5 * 60, log_name="sheets-seed-cookies.log")
    # The session is spent either way — don't leave it lying on disk.
    try:
        path.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return ok, (f"{len(cookies)} cookie(s) replayed · " + res +
                (" — profile is signed in" if ok else
                 " — Google rejected it; the human sheets_login is still needed"))


def _action_set_appstream_state(args: str) -> tuple[bool, str]:
    """Install a pushed AppStream session as THIS machine's PRIMARY saved
    session (.appstream_storage_state.json) — the file every AppStream report's
    reuse path reads.

    Why: the rqst token expires ~daily on the server's schedule, and since
    AppStream's 2026-08-20 release the unattended form-login self-heal is dead
    (interactive human-check). One human-cleared login on ANY machine now feeds
    the fleet: --appstream-login there, then --appstream-push-fleet queues this
    everywhere. Backs up the old state file, installs the new one, then
    VERIFIES via the same reuse path the 4am reports use. appstream_watch's
    RECOVER step auto-reruns the morning AppStream reports once this lands
    healthy. In SECRET_ACTIONS — the Args cell is blanked on finish."""
    import json
    import shutil
    blob = (args or "").strip()
    if not blob.startswith("{"):
        return False, ("set_appstream_state needs the storage-state JSON as "
                       "Args — push it with --appstream-push-primary / "
                       "--appstream-push-fleet, don't paste by hand")
    try:
        n_rqst = sum(1 for c in json.loads(blob).get("cookies", [])
                     if str(c.get("name", "")).startswith("rqst_"))
    except Exception as e:  # noqa: BLE001
        return False, f"Args is not valid JSON: {str(e)[:120]}"
    if n_rqst == 0:
        return False, "pushed state has no rqst_ token — it can't restore a console"
    from automations.shared.tableau_patchright import APPSTREAM_STORAGE_STATE
    if APPSTREAM_STORAGE_STATE.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(APPSTREAM_STORAGE_STATE,
                         APPSTREAM_STORAGE_STATE.with_name(
                             APPSTREAM_STORAGE_STATE.name + f".bak.{stamp}"))
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        APPSTREAM_STORAGE_STATE.write_text(blob, encoding="utf-8")
        os.chmod(APPSTREAM_STORAGE_STATE, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't write {APPSTREAM_STORAGE_STATE.name}: "
                       f"{str(e).splitlines()[0][:120]}")
    # RECORD THAT THIS TOKEN CAME FROM OUTSIDE (2026-08-28).
    # The holder now logs "RENEWED" whenever the token id changes, and that line
    # is the evidence the AppStream work is being steered by. But a token
    # installed HERE by a fleet handoff changes the id exactly the same way, so
    # a machine that cannot renew at all would still print RENEWED minutes after
    # a donation landed — and we would read it as the self-heal working. That is
    # the same defect as the old `AppStream ✓` that meant nothing, one level up.
    # Leave a marker naming the id we installed so the holder can say RECEIVED.
    try:
        _ids = sorted(str(c.get("name", ""))[len("rqst_"):][:8]
                      for c in json.loads(blob).get("cookies", [])
                      if str(c.get("name", "")).startswith("rqst_"))
        APPSTREAM_STORAGE_STATE.with_name(".appstream_donated_token").write_text(
            "\n".join(_ids), encoding="utf-8")
    except Exception:  # noqa: BLE001 — a missing marker only costs log clarity
        pass
    ok, res = _run_cmd(
        [sys.executable, "-m", "automations.shared.appstream_whoami"],
        timeout_s=20 * 60, log_name="appstream-whoami.log")
    # whoami exit 4 = LOGGED IN but some probe offices are denied — normal for
    # an account that legitimately can't see them (Lucy 2's CarlosNLR primary).
    # The session itself is live, which is all this action promises.
    if not ok and res.lstrip().startswith("exit 4"):
        return True, (f"primary session installed + live (some probe offices "
                      f"denied to this account — expected) · {res[:280]}")
    if not ok:
        return False, (f"primary session installed ({n_rqst} rqst) but the "
                       f"verify FAILED: {res[:300]}")
    return True, f"primary session installed + verified · {res[:300]}"


def _action_appstream_promote_alt(args: str) -> tuple[bool, str]:
    """RETIRED — there is no alternate account left to promote (see
    _RETIRED_ALT_MSG). Kept so a queued row explains itself."""
    return False, _RETIRED_ALT_MSG


def _dead_action_appstream_promote_alt(args: str) -> tuple[bool, str]:
    """Make the ALTERNATE AppStream login this machine's PRIMARY — copy the
    alt credentials (appstream-alt.json, installed by set_appstream_alt_creds)
    into the primary keys of ownerville-creds.json. Runs entirely on THIS
    machine: no password ever transits the queue.

    Why (Megan 2026-08-21): rcaptain sees every office CarlosNLR does plus the
    6 he can't, so Lucy 2's reports should all run as rcaptain — one account,
    one daily re-seed. The alt file stays (funnel_board --account alt keeps
    working). Push the rcaptain SESSION separately with
    --appstream-push-primary; this action only aligns the configured creds so
    nothing ever falls back to the old primary account."""
    import json
    import shutil
    alt_path = Path.home() / ".config" / "recruiting-report" / "appstream-alt.json"
    try:
        alt = json.loads(alt_path.read_text())
    except Exception as e:  # noqa: BLE001
        return False, (f"no readable alt login at {alt_path.name} "
                       f"({str(e)[:80]}) — run set_appstream_alt_creds first")
    user = str(alt.get("appstream_alt_username") or "").strip()
    pw = str(alt.get("appstream_alt_password") or "")
    if not user or not pw:
        return False, f"{alt_path.name} is missing the username or password"
    path = REPO_ROOT / "ownerville-creds.json"
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except Exception as e:  # noqa: BLE001
            return False, f"couldn't read {path.name}: {str(e).splitlines()[0][:120]}"
        old = str(data.get("appstream_username") or "").strip()
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001
            pass
    else:
        old = ""
    data["appstream_username"] = user
    data["appstream_password"] = pw
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    _creds_cache_bust()
    return True, (f"primary AppStream creds now {user}"
                  + (f" (was {old})" if old and old != user else "")
                  + " — push the matching session with --appstream-push-primary")


def _action_set_appstream_alt_state(args: str) -> tuple[bool, str]:
    """RETIRED — no alternate account, so no alternate session to replay.

    Its premise is also gone twice over: it existed because the 2026-08-20
    release was believed to have put a permanent human check on the login form.
    It had not — the check clears itself given ~30s before submit — so a machine
    signs itself in rather than being handed somebody else's session."""
    return False, _RETIRED_ALT_MSG


def _dead_action_set_appstream_alt_state(args: str) -> tuple[bool, str]:
    """Seed the ALTERNATE AppStream account's live session onto THIS machine
    from a storage-state JSON exported where a human cleared the login.

    Why: AppStream's 2026-08-20 release (v2026.08.20.1) put an interactive
    'Verify you are human' checkbox in front of the login form, so the
    unattended form login is dead on every machine. The only way an account
    reaches a runner nobody sits at is a replayed session — the same pattern
    as set_sheets_cookies / set_credico_state.

    Args is the CONTENTS of .appstream_storage_state.json from the source
    machine. Don't paste it by hand — on the source machine (fresh from
    --appstream-login) run:
        python -m automations.shared.tableau_patchright --appstream-push-alt
    which queues it here directly. Injects the cookies into BOTH alternate
    browser profiles (whoami's and funnel_board's), stamps the identity
    marker so the login guard keeps them, then VERIFIES with appstream_whoami
    --alt against the six offices the primary can't see. In SECRET_ACTIONS —
    the poller blanks the Args cell the moment the row finishes."""
    import json
    blob = (args or "").strip()
    if not blob.startswith("{"):
        return False, ("set_appstream_alt_state needs the storage-state JSON "
                       "as Args — push it with --appstream-push-alt, don't "
                       "paste by hand")
    try:
        n = len(json.loads(blob).get("cookies", []))
    except Exception as e:  # noqa: BLE001
        return False, f"Args is not valid JSON: {str(e)[:120]}"
    tmp = Path.home() / ".config" / "recruiting-report" / "appstream-alt-state.json"
    try:
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(blob, encoding="utf-8")
        os.chmod(tmp, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {tmp}: {str(e).splitlines()[0][:120]}"
    ok, res = _run_cmd(
        [sys.executable, "-m", "automations.shared.tableau_patchright",
         "--appstream-seed-alt", str(tmp)],
        timeout_s=5 * 60, log_name="appstream-seed-alt.log")
    # The session is a live secret — never leave it lying on disk.
    try:
        tmp.unlink()
    except Exception:  # noqa: BLE001
        pass
    if not ok:
        return False, f"{n} cookie(s) received but the seed failed: {res[:300]}"
    ok2, res2 = _run_cmd(
        [sys.executable, "-m", "automations.shared.appstream_whoami", "--alt",
         "--offices", "22583,19717,23607,22177,23411,21328"],
        timeout_s=20 * 60, log_name="appstream-whoami.log")
    if not ok2:
        return False, (f"session seeded ({n} cookies) but the verify FAILED: "
                       f"{res2[:300]} — AppStream may refuse a session "
                       "replayed from another machine/IP")
    return True, f"alt session seeded ({n} cookies) + verified · {res2[:300]}"


def _action_ping(args: str) -> tuple[bool, str]:
    """Liveness check — proves the mini's poller is alive and processing the
    queue. No side effects; used to verify the deploy."""
    import socket
    return True, f"pong from {socket.gethostname()} @ {_now()}"


def _peer_queue_verdict(name: str) -> str:
    """For a peer that is UP: BUSY (a row is running), STUCK (rows waiting,
    nothing running) or IDLE -- read from that machine's own queue tab."""
    try:
        mach = _machine_profile(name)
        ws = _own_live_tab(mach, _control_tab_for(mach))
        if ws is None:
            ws = _open(False, name, legacy=True)
        rows = ws.get_all_records()[-40:]
    except Exception as e:  # noqa: BLE001 -- the network facts still stand
        return ("VERDICT: machine is UP on the LAN. Couldn't read its queue "
                f"({type(e).__name__}) to tell busy from stuck -- check "
                f"`lucy --machine \"{name}\" status` before restarting anything.")
    running = [r for r in rows if str(r.get("Status", "")).strip().lower() == "running"]
    queued = [r for r in rows if str(r.get("Status", "")).strip().lower() == "queued"]
    if running:
        r = running[-1]
        what = f"{r.get('Action', '')} {r.get('Args', '')}".strip()[:80]
        at = _parse_ts(str(r.get("Queued At", "")).strip())
        mins = None
        if at is not None:
            try:
                from datetime import datetime as _dt
                mins = int((_dt.now(at.tzinfo) - at).total_seconds() // 60)
            except Exception:  # noqa: BLE001
                mins = None
        age = f"{mins} min" if mins is not None else "an unknown time"
        if mins is not None and mins > 180:
            return (f"VERDICT: machine is UP; `{what}` has been 'running' for "
                    f"{age} -- longer than any report should take, so it may be "
                    f"hung. {len(queued)} row(s) waiting. Read its log before "
                    "restarting.")
        return (f"VERDICT: machine is UP and BUSY -- running `{what}` for "
                f"{age}; {len(queued)} row(s) waiting their turn. This is NOT "
                "frozen; don't restart it.")
    if queued:
        oldest = str(queued[0].get("Queued At", "")).strip()
        return (f"VERDICT: machine is UP but its queue is STUCK -- {len(queued)} "
                f"row(s) waiting since {oldest or '?'} and nothing running. Its "
                "poller is dead or it has no internet (Sheets unreachable).")
    return "VERDICT: machine is UP and IDLE -- nothing running, nothing waiting."


def _action_peer_probe(args: str) -> tuple[bool, str]:
    """From THIS box, look at another Lucy over the office LAN: is it there?

    `peer_probe "Lucy 1" [wake]`. Built 2026-10-20 when Lucy 1 went dark at
    17:56 with nobody in the office and Megan off the LAN: every Lucy-1 tool
    rides Lucy 1's own queue, so a dark Lucy 1 can only be seen from a peer.
    Reports name resolution, ping, SSH port, and the ARP (MAC) entry — which
    together separate asleep (ARP/Bonjour, no ping) from off/unplugged
    (nothing) from up-but-no-internet (ping + :22 answer). `wake` also sends a
    Wake-on-LAN magic packet to the MAC (Mac minis honour it with "Wake for
    network access" on). Read-only otherwise; nothing on the peer is changed."""
    import re as _re
    import socket
    # The queue hands args back with its own quoting around them, so match the
    # machine by pattern rather than trusting shlex to unwrap it.
    wake = bool(_re.search(r"\bwake\b", args or "", _re.I))
    m_name = _re.search(r"lucy\s*(\d+)", args or "", _re.I)
    name = f"Lucy {m_name.group(1)}" if m_name else "Lucy 1"
    from automations.shared import fleet as _fleet
    hosts = _fleet.HOSTNAMES.get(name)
    if not hosts:
        return False, f"unknown machine {name!r} — one of {', '.join(_fleet.RUNNERS)}"
    host = hosts[0]
    out = [f"{name} ({host}) as seen from {socket.gethostname()} @ {_now()}:"]
    ip = None
    try:
        ip = socket.gethostbyname(host)
        out.append(f"  resolves → {ip}")
    except OSError as e:
        out.append(f"  does NOT resolve ({e}) — no Bonjour answer on this LAN")
    ping_ok = port_ok = False
    if ip:
        r = subprocess.run(["ping", "-c", "3", "-t", "6", ip],
                           capture_output=True, text=True)
        ping_ok = r.returncode == 0
        tail = (r.stdout.strip().splitlines() or [""])[-2:]
        out.append(f"  ping: {'ANSWERS' if ping_ok else 'no answer'} · {' / '.join(tail)}")
        try:
            with socket.create_connection((ip, 22), timeout=5):
                port_ok = True
        except OSError as e:
            out.append(f"  ssh port 22: closed/unreachable ({type(e).__name__})")
        else:
            out.append("  ssh port 22: OPEN (macOS is awake)")
    mac = None
    r = subprocess.run(["arp", "-a"], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if (ip and f"({ip})" in line) or host.split(".")[0].lower() in line.lower():
            m = _re.search(r" at ([0-9a-f:]{11,17}) ", line, _re.I)
            if m and "incomplete" not in line:
                mac = m.group(1)
                out.append(f"  arp: {line.strip()}")
                break
    if not mac:
        out.append("  arp: no MAC cached for it")
    if ping_ok and port_ok:
        # UP + a stalled queue is NOT "frozen". On 2026-11-12 this line said
        # "its jobs are dead" about Lucy 4 while Eve's captainship_drafts was
        # simply running and everything else was waiting its turn -- a false
        # alarm that nearly got the box restarted. Read the peer's own queue
        # and say which it is.
        out.append(_peer_queue_verdict(name))
    elif ip or mac:
        out.append("VERDICT: on the network but not answering — most likely ASLEEP.")
    else:
        out.append("VERDICT: invisible on the LAN — powered off, unplugged, or "
                   "off the network (or this box is on a different LAN).")
    if wake:
        if not mac:
            out.append("wake: skipped — no MAC address known to aim the packet at")
        else:
            try:
                mac_hex = "".join(x.zfill(2) for x in mac.split(":"))
                pkt = b"\xff" * 6 + bytes.fromhex(mac_hex) * 16
                targets = ["255.255.255.255"] + ([ip] if ip else [])
                if ip:  # the /24 broadcast — routers often drop 255.255.255.255
                    targets.append(ip.rsplit(".", 1)[0] + ".255")
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    for _ in range(5):
                        for t in targets:
                            for port in (9, 7):
                                try:
                                    s.sendto(pkt, (t, port))
                                except OSError:
                                    pass
                        time.sleep(0.5)
                # A Mac asleep on Wi-Fi is woken by a Bonjour Sleep Proxy when
                # something asks for one of its services — ask for its SSH and
                # SMB records so the proxy (if it holds them) rings the doorbell.
                for svc in ("_ssh._tcp", "_smb._tcp", "_sftp-ssh._tcp"):
                    try:
                        r2 = subprocess.run(
                            ["/bin/sh", "-c",
                             f"(dns-sd -L '{host.split('.')[0]}' {svc} local & "
                             f"sleep 4; kill $! 2>/dev/null) 2>&1 | tail -3"],
                            capture_output=True, text=True, timeout=10)
                        line = " ".join(r2.stdout.split())[:160]
                        out.append(f"  mdns {svc}: {line or 'no answer'}")
                    except Exception as e:  # noqa: BLE001
                        out.append(f"  mdns {svc}: {type(e).__name__}")
                out.append(f"wake: magic packets x5 to {mac_hex} (bcast + /24 + direct) — re-probe in ~1 min")
            except OSError as e:
                out.append(f"wake: send failed ({e})")
    return True, "\n".join(out)


def _action_peer_rescue(args: str) -> tuple[bool, str]:
    """From THIS box, restart ANOTHER Lucy over the office network.

    `peer_rescue "Lucy 4" [kick|reboot|status|disk|messages30|oldpictures]` -- normally queued for you
    by `lucy restart "Lucy 4"`, which picks a healthy peer. kick = restart its
    queue readers; reboot = restart the Mac; status = just look; disk = its
    biggest home folders, including ones its own queue may not read;
    messages30 = set Messages to keep 30 days instead of forever;
    oldpictures = DELETE Messages pictures older than 30 days. See
    peer_rescue.py for why (Lucy 4, 2026-12-11)."""
    from automations.day_orchestrator import peer_rescue as PR
    target, verb = PR.parse_request(args or "")
    if not target:
        return False, 'usage: peer_rescue "Lucy 4" [kick|reboot|status|disk|messages30|oldpictures]'
    return PR.rescue(target, verb)


def _action_google_login(args: str) -> tuple[bool, str]:
    """`google_login pubkey | check "Lucy N" | send "Lucy N" <locked bundle>`:
    from THIS Lucy, replace the DEAD Google logins on one that lost Sheets and
    so can't read its own queue (2026-12-23). See google_login.py. In
    SECRET_ACTIONS, so the Args cell blanks on finish."""
    from automations.day_orchestrator import google_login as GL
    return GL.action(args)


def _action_peer_keys_sync(args: str) -> tuple[bool, str]:
    """Publish THIS Lucy's peer-rescue key and trust every other Lucy's (pinned
    to deploy/peer_rescue_remote.sh). `lucy peer_keys_sync` fans out to every
    Lucy. The first time, run it twice: a box can only trust keys that were
    already published when it ran."""
    from automations.day_orchestrator import peer_rescue as PR
    return PR.sync(dry_run="--dry-run" in (args or ""))


def _osascript(script: str, timeout: int = 60) -> tuple[bool, str]:
    """Run one AppleScript; return (ok, stdout-or-stderr). macOS-only."""
    import platform
    if platform.system() != "Darwin":
        return False, "not macOS — no Messages.app"
    try:
        proc = subprocess.run(["osascript", "-e", script],
                              capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return False, f"osascript launch error: {str(e)[:160]}"
    if proc.returncode != 0:
        return False, (proc.stderr or "osascript failed").strip()[:300]
    return True, (proc.stdout or "").strip()


#: Messages' background helpers. launchd starts each again on its own when
#: Messages needs it, so quitting them is a restart, not a stop.
MESSAGES_HELPERS = ("imagent", "IMDPersistenceAgent")


def _running(name: str) -> bool:
    return subprocess.run(["pgrep", "-x", name], capture_output=True,
                          text=True).returncode == 0


def _action_restart_messages(args: str) -> tuple[bool, str]:
    """Quit Messages and its background helpers, then reopen Messages hidden.

    WHY (Megan, 2026-12-11): Messages kept every picture forever -- 77 GB on
    Lucy 4, what filled its disk and froze it that night. Its Keep-messages
    setting went to 30 days (`lucy restart "Lucy N" messages30`), but a
    setting written from outside isn't acted on until Messages starts again.

    Text lane + the Messages send lock: it waits for any text in progress and
    no text can start until Messages is back. Reopens with `open -g -j`
    (background, hidden) -- nothing comes to the front."""
    from automations.shared import messages_lock
    if sys.platform != "darwin":
        return False, "Messages only exists on a Mac"
    steps = []
    with messages_lock.held("restart Messages"):
        _osascript('tell application "Messages" to quit')
        for _ in range(30):
            if not _running("Messages"):
                break
            time.sleep(1)
        if _running("Messages"):
            subprocess.run(["killall", "Messages"], capture_output=True)
            time.sleep(3)
            steps.append("Messages didn't quit when asked; closed it")
        else:
            steps.append("Messages quit")
        for name in MESSAGES_HELPERS:
            if subprocess.run(["killall", name], capture_output=True).returncode == 0:
                steps.append(f"{name} restarted")
        time.sleep(5)
        subprocess.run(["open", "-g", "-j", "-a", "Messages"], capture_output=True)
        for _ in range(45):
            if _running("Messages") and _running("imagent"):
                break
            time.sleep(1)
    back = _running("Messages") and _running("imagent")
    steps.append("Messages back up" if back else
                 "Messages did NOT come back -- the next text will reopen it")
    return back, " · ".join(steps)


def _action_messages_diag(args: str) -> tuple[bool, str]:
    """READ-ONLY: is Messages signed in on THIS machine, and as WHICH account?

    The whole point of texting 'from Lucy 2' is that Messages here is signed in
    on the intended Apple ID (alphletegp@). This proves that without sending a
    thing: it reports the running state, the active iMessage service + the
    account/handle it's registered to, and whether an SMS service exists (green-
    bubble sends need the Mac paired to an iPhone with Text Message Forwarding).
    No side effects."""
    import socket
    out = [f"host: {socket.gethostname()} · {_now()}"]

    running = subprocess.run(["pgrep", "-x", "Messages"], capture_output=True,
                             text=True).returncode == 0
    out.append(f"Messages running: {running}")

    # Enumerate accounts + their service type / handle. Recent macOS throws
    # -10000 iterating `services`, so read from `accounts` (which worked on the
    # laptop probe) and fall back to the iMessage whose-filter for the handle.
    ok, accts = _osascript(
        'tell application "Messages"\n'
        '  set out to ""\n'
        '  repeat with a in accounts\n'
        '    try\n'
        '      set out to out & (service type of a as text) & " :: " & '
        '(description of a) & " :: enabled=" & (enabled of a as text) & linefeed\n'
        '    end try\n'
        '  end repeat\n'
        '  return out\n'
        'end tell')
    if ok and accts:
        out.append("accounts:")
        for ln in accts.splitlines():
            out.append("  " + ln)
    else:
        out.append(f"accounts: (couldn't read: {accts})")

    # The iMessage handle we'd actually send from (matches swag's send path).
    ok, handle = _osascript(
        'tell application "Messages" to get id of 1st service '
        'whose service type = iMessage')
    out.append(f"iMessage service id (send-from): {handle if ok else '(none: '+handle+')'}")

    has_sms = ok and False  # informational only; SMS shows in the accounts list above
    out.append("note: blue-bubble (iMessage) sends work from a Mac alone; "
               "green-bubble/SMS needs this Mac paired to an iPhone w/ Text "
               "Message Forwarding — look for an 'SMS' line above.")
    return True, "\n".join(out)


def _action_find_group(args: str) -> tuple[bool, str]:
    """READ-ONLY: which iMessage GROUP chats on THIS machine match a name?

    Args:  <name fragment>   e.g.  find_group Box B2B

    The whole point of resolving a group by NAME is that a group's chat GUID is
    NOT stable — adding a member mints a brand-new GUID, so a hardcoded id keeps
    "sending" into a defunct thread that nobody sees and nothing errors. (That is
    exactly how the Texas de Brazil texts went silently missing.) This proves,
    before anything is built on it, that AppleScript can see the group's display
    name on THIS macOS and hand back a live id.

    Reports EVERY match with its participant count so 0-match and 2+-match are
    both visible — an ambiguous name has to fail loudly at send time, never pick
    one at random. Reads names/ids/counts only: no message text, and it sends
    nothing."""
    q = (args or "").strip()
    # --enqueue routes args through shlex.join, so a multi-word name arrives
    # QUOTED ("'Box B2B'"). Searching that literal finds nothing and reads as a
    # real "group not found" — split it back off before matching.
    try:
        parts = shlex.split(q)
        if parts:
            q = " ".join(parts)
    except ValueError:
        pass
    if not q:
        return False, "find_group needs a name fragment (e.g. find_group Box B2B)"
    safe = q.replace("\\", "\\\\").replace('"', '\\"')

    # Primary: a whose-filter (fast). Fallback: walk every chat, tolerating the
    # ones with no display name (1:1 threads), because the whose-filter throws on
    # some macOS builds rather than skipping them.
    ok, out = _osascript(
        'tell application "Messages"\n'
        '  set res to ""\n'
        '  try\n'
        f'    set hits to (chats whose name contains "{safe}")\n'
        '  on error\n'
        '    set hits to {}\n'
        '    repeat with c in chats\n'
        '      set nm to ""\n'
        '      try\n'
        '        set nm to name of c as text\n'
        '      end try\n'
        f'      if nm contains "{safe}" then set end of hits to c\n'
        '    end repeat\n'
        '  end try\n'
        '  repeat with c in hits\n'
        '    set nm to ""\n'
        '    try\n'
        '      set nm to name of c as text\n'
        '    end try\n'
        '    set pc to 0\n'
        '    try\n'
        '      set pc to count of participants of c\n'
        '    end try\n'
        '    set res to res & (id of c) & " || name=" & nm & " || participants=" '
        '& pc & linefeed\n'
        '  end repeat\n'
        '  return res\n'
        'end tell', timeout=120)

    if not ok:
        return False, (f"lookup FAILED for {q!r}: {out} · if this timed out, the "
                       "'… wants to control Messages' consent dialog is waiting "
                       "unanswered on this machine")
    lines = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
    if not lines:
        # A bare "not found" can't tell three very different problems apart:
        # Lucy isn't in the group, the name is spelled differently, or this macOS
        # won't hand group names to AppleScript at all. Listing the names it CAN
        # see separates them in one round trip — a non-empty list proves the
        # lookup mechanism works and points at the real spelling.
        ok2, seen = _osascript(
            'tell application "Messages"\n'
            '  set res to ""\n'
            '  repeat with c in chats\n'
            '    set nm to ""\n'
            '    try\n'
            '      set nm to name of c as text\n'
            '    end try\n'
            '    if nm is not "" then set res to res & nm & " | "\n'
            '  end repeat\n'
            '  return res\n'
            'end tell', timeout=120)
        names = [n.strip() for n in (seen or "").split("|") if n.strip()] if ok2 else []
        if names:
            tail = ("named chats Messages CAN see here (%d): " % len(names)
                    + ", ".join(sorted(set(names))[:14]))
        else:
            tail = ("this machine exposes NO group names to AppleScript at all — "
                    "name lookup is unusable here; the chat.db path (Full Disk "
                    "Access) would be the only option")
        return False, (f"NO chat matches {q!r} by name. " + tail)
    head = f"{len(lines)} match(es) for {q!r}:"
    if len(lines) > 1:
        head += " AMBIGUOUS — a send must refuse to guess."
    return True, head + "\n" + "\n".join("  " + ln for ln in lines)


def _normalize_us_phone(raw: str) -> str:
    """Bare 10-digit US number -> +1XXXXXXXXXX (what iMessage buddy resolution
    wants). Leave anything already +-prefixed or non-10-digit untouched."""
    digits = re.sub(r"\D", "", raw or "")
    if raw.strip().startswith("+"):
        return raw.strip()
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return raw.strip()


def _test_card_png(text: str) -> "Path":
    """A small labelled PNG for textgroup_image -- stands in for a board."""
    import tempfile
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (900, 360), (24, 64, 120))
    d = ImageDraw.Draw(img)
    d.rectangle([20, 20, 880, 340], outline=(255, 255, 255), width=6)
    d.text((60, 150), (text or "Lucy image test")[:80], fill=(255, 255, 255))
    out = Path(tempfile.gettempdir()) / "lucy-image-test.png"
    img.save(out)
    return out


def _action_textgroup_image(args: str) -> tuple[bool, str]:
    """Like textgroup, but also sends a test PICTURE -- the way boards go.

    Args:  <group name> :: <message>
    Built 2026-09-21: Aya's group could read Lucy's plain texts; the real
    question was whether the board IMAGES get through. Same send_to_group
    production uses (text first, then the image)."""
    import shlex
    try:
        args = " ".join(shlex.split(args or ""))
    except ValueError:
        args = (args or "").strip().strip("'\"")
    if "::" not in args:
        return False, "textgroup_image needs '<group name> :: <message>'"
    group, text = [x.strip() for x in args.split("::", 1)]
    if not group or not text:
        return False, "textgroup_image needs both a group name and a message"
    try:
        from automations.b2b_dispositions import text_post as tp
        png = _test_card_png(text)
        res = tp.send_to_group(group, text, [png], dry_run=False)
    except Exception as e:  # noqa: BLE001
        return False, "text+image to %r FAILED: %s: %s" % (group, type(e).__name__, e)
    return bool(res.get("ok")), "sent to %r: text + %d image(s) (%s participants)" % (
        res.get("resolved_name") or group, len(res.get("sent_images") or []),
        res.get("participants"))


def _textgroup_numbers(group: str):
    """A destination pinned to phone numbers, or None when `group` is a name.

    Two or more numbers, and nothing but numbers: one number is a person (use
    sendtext), and a name with a digit in it ("Team 5") is still a name.
    """
    import re
    parts = [x for x in re.split(r"[,;]+", group or "") if x.strip()]
    if len(parts) < 2:
        return None
    handles = []
    for part in parts:
        if re.search(r"[A-Za-z]", part):
            return None
        digits = re.sub(r"\D", "", part)
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        if len(digits) != 10:
            return None
        handles.append("+1" + digits)
    return {"group": "group with " + ", ".join(handles),
            "require_handles": handles}


def _action_textgroup(args: str) -> tuple[bool, str]:
    """Send ONE text to an iMessage GROUP, by name, from THIS machine.

    Args:  <group name> :: <message>
    e.g.   textgroup Lucy Test :: Test from Lucy - reply if you can read this

    For testing whether a group can actually see what Lucy sends. Built
    2026-09-21 when everyone in Aya's "Indelible Lvl 1 Leaders" group but
    Megan saw Lucy's boards as empty bubbles, and the only way to try a fix
    was to wait for the next scheduled board. Same sender and the same
    by-name lookup production uses (resolved fresh, refuses 0 or 2+ matches
    unless exactly one name matches in full). One message per queued row, so
    the queue tab stays the audit log of who sent what.
    """
    # THE QUEUE QUOTES ARGS WITH SPACES (--enqueue shlex-joins them), so the
    # first live send looked for a group named "'Lucy Test" and found none.
    # Unwrap exactly the way _action_rerun does before splitting.
    import shlex
    try:
        args = " ".join(shlex.split(args or ""))
    except ValueError:
        args = (args or "").strip().strip("'\"")
    if "::" not in args:
        return False, "textgroup needs '<group name> :: <message>'"
    group, text = [x.strip() for x in args.split("::", 1)]
    # A queue row is one line, so a multi-line message arrives with the two
    # characters backslash-n — on 2026-10-26 Carlos's gaps list landed in the
    # chat as "...\n\nJacob Isaiah Ortega - 49 min\n...". Turn them back into breaks.
    text = text.replace("\\n", "\n").strip()
    if not group or not text:
        return False, "textgroup needs both a group name and a message"
    # BY THE PEOPLE IN IT, when the "name" is phone numbers:
    #     textgroup +13135550142,+13135550199,+19015550107 :: Hi team ...
    # Oren's intro (2026-11-10) was refused by name -- 15 chats on Lucy 1
    # match "A Players" -- and the sign-up form now collects the owner's
    # number and two A players for exactly this. Same participant lookup the
    # boards use: the one chat holding ALL of them, or a refusal.
    dest = _textgroup_numbers(group)
    try:
        from automations.b2b_dispositions import text_post as tp
        res = tp.send_text_to_group(group, text, dry_run=False, dest=dest)
    except Exception as e:  # noqa: BLE001
        return False, "text to %r FAILED: %s: %s" % (group, type(e).__name__,
                                                     str(e)[:300])
    return True, "sent to %r (%s participants, chat %s)" % (
        res.get("resolved_name"), res.get("participants"), res.get("chat_id"))


def _action_sendtext(args: str) -> tuple[bool, str]:
    """Send ONE iMessage from THIS machine's signed-in iMessage account.

    Args:  <phone> <message…>   (first token = number, the rest = the text)
    e.g.   sendtext 4197697114 Test from Lucy 2 — reply if you got this

    Deliberately SINGLE-recipient and one message per queued row: the queue tab
    is the audit log (By/Queued At), so every send is attributable, and there's
    no bulk/loop path here. Reuses the proven swag AppleScript sender; reports
    the account it sent from so you can confirm it went out as the right Apple
    ID. A launchd poller may need one-time macOS Automation permission to control
    Messages — if it's blocked you'll see the -1743/'not allowed' error here, and
    a human grants it once at the machine (System Settings ▸ Privacy & Security ▸
    Automation)."""
    parts = (args or "").strip().split(None, 1)
    if len(parts) < 2 or not parts[0].strip():
        return False, "sendtext needs '<phone> <message>' (e.g. 4197697114 hi there)"
    phone = _normalize_us_phone(parts[0])
    text = parts[1].strip()

    # Go STRAIGHT to the send with a wide (5-min) timeout — no pre-lookup. The
    # send is itself an Apple Event to Messages, so on a machine that hasn't yet
    # authorized THIS process (the launchd poller) macOS pops the one-time
    # "… wants to control Messages" consent dialog and BLOCKS here until someone
    # clicks it. A short timeout kills osascript (and dismisses the dialog) before
    # a human can react — which is exactly why the 60s attempts failed with nobody
    # watching. 300s keeps the dialog clickable for ~5 min so a person at the
    # machine can Allow it once; after that it's granted for good and every future
    # send returns instantly. (The earlier pre-lookup is dropped: it just added a
    # second identical prompt/timeout.)
    safe = text.replace("\\", "\\\\").replace('"', '\\"')
    from automations.shared import messages_lock
    try:
        with messages_lock.held(f"sendtext {phone}"):
            sent_ok, res = _osascript(
                'tell application "Messages"\n'
                '  set svcId to id of 1st service whose service type = iMessage\n'
                '  set targetService to service id svcId\n'
                f'  set targetBuddy to buddy "{phone}" of targetService\n'
                f'  send "{safe}" to targetBuddy\n'
                'end tell', timeout=300)
    except messages_lock.MessagesBusy as e:
        return False, f"send to {phone} NOT sent: {e}"
    if not sent_ok:
        return False, (f"send to {phone} FAILED: {res} · if this timed out, the "
                       "'… wants to control Messages' dialog went unanswered on the "
                       "machine — a human must click Allow while the send is firing")

    # Permission is granted now — this returns instantly. Confirm the from-account.
    ok, handle = _osascript(
        'tell application "Messages" to get id of 1st service '
        'whose service type = iMessage', timeout=20)
    from_acct = handle if ok and handle else "(sent; account read n/a)"
    return True, f"sent to {phone} from iMessage account {from_acct} · text={text!r}"


# Paths that a materializing action (onboard_apply) writes into the working tree
# as UNTRACKED, and that are ALSO committed upstream. That exact combination is
# what makes `git pull --ff-only` abort with "untracked working tree files would
# be overwritten by merge" — which silently STRANDS a runner: every deploy fails,
# the machine drifts further behind, and no whitelisted action could fix it
# (git_stash skips untracked files by design). Lucy 2 sat 15 commits behind for
# 11 hours on exactly this, 2026-08-01.
#
# An ALLOWLIST, deliberately — not a path argument and emphatically not
# `git clean -fdx`, which would also wipe the browser-profile and extractor-cache
# directories that live untracked next to these and take a login to rebuild.
CLEARABLE_STRAYS = (
    "automations/b2b_metrics/onboarded_offices.json",
    "automations/office_metrics/onboarded_offices.json",
)


def _action_clear_untracked(args: str) -> tuple[bool, str]:
    """Move ONE known stray untracked file aside so a blocked `update` can pull.

    Safe by construction, in four ways:
      * allowlist only — CLEARABLE_STRAYS, nothing else, no wildcards
      * refuses directories (the caches/profiles next door are directories)
      * refuses anything git reports as TRACKED — that's git_stash's job
      * MOVES to output/stray-backups/ rather than deleting, so it's recoverable
        the same way git_stash is

    The file is committed upstream, so the very next `update` restores it.
    """
    import shutil
    from pathlib import Path as _P

    rel = (args or "").strip()
    allowed = ", ".join(CLEARABLE_STRAYS)
    if not rel:
        return False, f"clear_untracked needs a path. allowed: {allowed}"
    if rel not in CLEARABLE_STRAYS:
        return False, (f"{rel!r} is not clearable — this action is an ALLOWLIST, "
                       f"not a git clean. allowed: {allowed}")

    target = _P(REPO_ROOT) / rel
    if not target.exists():
        return True, f"{rel} already absent — nothing to clear"
    if target.is_dir():
        return False, (f"{rel} is a DIRECTORY — refusing (single files only; a "
                       "directory here would be a profile/cache, not a stray)")

    p = subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--short", "--", rel],
                       capture_output=True, text=True, timeout=60)
    line = (p.stdout or "").strip()
    if not line.startswith("??"):
        return False, (f"{rel} is NOT untracked (git says {line or 'clean'!r}) — "
                       "refusing. Tracked edits belong in git_stash.")

    backup_dir = _P(REPO_ROOT) / "output" / "stray-backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / "{}.{}.bak".format(target.name, _now().replace(":", "-"))
    shutil.move(str(target), str(dest))
    return True, ("moved {} -> output/stray-backups/{} (RECOVERABLE — moved, not "
                  "deleted). `update` will now restore it as a tracked file."
                  .format(rel, dest.name))


def _action_relay_faults(args: str) -> tuple[bool, str]:
    """READ-ONLY: an office computer's rows on the relay's 'ICD Faults' tab,
    with their Detail -- the only road to what a machine nobody can reach
    actually did (2026-11-17: the 5am Octo run's tally said "3 found, 6 not"
    and nothing on the mini could say who).

      relay_faults <office_key> [stage-prefix] [YYYY-MM-DD]

    e.g. `relay_faults carlos probe-octo-lookup`. Default day = today. The
    Detail is the row's JSON, cut at 3500 characters; summaries are never cut.
    Runs on the machine whose Sheets token can open the relay workbook (Lucy 1).
    """
    import datetime as _dt
    parts = (args or "").split()
    if not parts:
        return False, "relay_faults needs <office_key> [stage-prefix] [YYYY-MM-DD]"
    office = parts[0].strip().lower()
    stage_prefix = parts[1].strip() if len(parts) > 1 else ""
    try:
        day = _dt.date.fromisoformat(parts[2]) if len(parts) > 2 else _dt.date.today()
    except ValueError:
        return False, f"bad day {parts[2]!r} (YYYY-MM-DD)"
    from automations.icd_alerts import post as _P
    from automations.recruiting_report.fill import open_by_key as _open
    try:
        rows = _open(_P.RELAY_SPREADSHEET_ID).worksheet(_P.FAULTS_TAB).get_all_values()
    except Exception as e:  # noqa: BLE001
        return False, f"could not open the relay's {_P.FAULTS_TAB} tab: {type(e).__name__}: {str(e)[:120]}"
    out = []
    for i, row in enumerate(rows[1:], start=2):
        if len(row) <= _P.F_DETAIL:
            continue
        if str(row[_P.F_OFFICE] or "").strip().lower() != office:
            continue
        if _P._day_key(row[_P.F_DAY]) != day.isoformat():
            continue
        stage = str(row[_P.F_STAGE] or "").strip()
        if stage_prefix and not stage.startswith(stage_prefix):
            continue
        count = row[_P.F_COUNT] if len(row) > _P.F_COUNT else ""
        first = row[_P.F_FIRST] if len(row) > _P.F_FIRST else ""
        last = row[_P.F_LAST] if len(row) > _P.F_LAST else ""
        detail = str(row[_P.F_DETAIL]).strip()
        out.append((f"row {i} | {stage} | x{count or '?'} first {first or '?'} last {last or '?'}",
                    str(row[_P.F_SUMMARY]).strip(), detail))
    if not out:
        return True, f"no {stage_prefix or 'fault'} rows for {office} on {day.isoformat()}"
    # The Result cell keeps ~480 characters and a Detail is up to 6000, so the
    # full rows go to their own tab of the control workbook (cleared and
    # rewritten each call; a Detail longer than a cell continues on the next
    # line); the laptop reads the tab with gspread. The Result says the heads.
    title = "Relay Faults"
    try:
        sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
        try:
            ws = sh.worksheet(title)
            ws.clear()
        except Exception:  # noqa: BLE001 -- worksheet-not-found
            ws = sh.add_worksheet(title=title, rows=400, cols=1)
        lines = [f"{office} {stage_prefix or '*'} {day.isoformat()} -- read {_dt.datetime.now():%H:%M:%S}"]
        for head, summary, detail in out:
            lines += [head, summary]
            lines += [detail[k:k + 4000] for k in range(0, len(detail), 4000)] or [""]
            lines.append("")
        ws.update("A1", [[l] for l in lines][:390], value_input_option="RAW")
        where = f"full rows in the '{title}' tab of the control workbook"
    except Exception as e:  # noqa: BLE001
        where = f"tab write failed ({type(e).__name__}); Result shows the heads only"
    heads = " · ".join(f"{h} :: {sm[:120]}" for h, sm, _ in out)
    return True, f"{len(out)} row(s) -- {where} · {heads}"


def _action_sheets_whoami(args: str) -> tuple[bool, str]:
    """READ-ONLY: what Google identity does THIS machine's Sheets token use, and
    which office boards can it actually open?

    Why this exists (2026-08-01): Jamis's B2B board 403'd on Lucy 2 while other
    boards opened, and there was no way to answer 'which account IS Lucy 2?'
    without a person at the machine. A spreadsheets-scoped OAuth token can NOT
    self-report its email — Google's tokeninfo returns no `sub`/`email` for that
    grant and userinfo 401s — so the answer has to be triangulated: the token's
    own recorded account (when the flow saved one), plus a per-board open test
    whose FULL error body is printed rather than swallowed.

    Prints NO secrets: client-id tail only, never the token or refresh token.

    A per-board 403 means 'this identity isn't on that file'. A failure at
    REFRESH instead means the token itself is dead — a different fix (re-auth)
    than adding a share. This tells the two apart in one run.
    """
    import json as _json
    from pathlib import Path as _P

    tok = _P.home() / ".config" / "recruiting-report" / "oauth-token.json"
    out = [f"sheets token: {tok}"]
    if not tok.exists():
        return False, "\n".join(out + ["MISSING — run sheets_auth on this machine"])
    try:
        j = _json.loads(tok.read_text())
    except Exception as e:  # noqa: BLE001
        return False, "\n".join(out + [f"unreadable: {e}"])
    cid = str(j.get("client_id") or "")
    # Project number (the leading segment), not the trailing '…googleusercontent
    # .com' every client shares — that tail distinguishes nothing.
    out.append("recorded account: {!r}   oauth client: {}".format(
        j.get("account") or "(none — the auth flow didn't save one)",
        cid.split("-")[0] or "?"))
    out.append(f"scopes: {j.get('scopes')}   expiry: {j.get('expiry')}")

    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        creds = Credentials.from_authorized_user_file(
            str(tok), ["https://www.googleapis.com/auth/spreadsheets"])
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                out.append("refresh: OK (token was expired, refreshed cleanly)")
            else:
                return False, "\n".join(out + [
                    "refresh: IMPOSSIBLE (no refresh token) — TOKEN IS DEAD, "
                    "re-auth with sheets_auth on this machine"])
        else:
            out.append("refresh: not needed (token still valid)")
        import gspread
        gc = gspread.authorize(creds)
    except Exception as e:  # noqa: BLE001
        return False, "\n".join(out + [
            f"AUTH FAILED: {type(e).__name__}: {e} — the token itself is the "
            "problem (re-auth), NOT sheet sharing"])

    # Per-board open test. A 403 here is a per-FILE denial for whatever identity
    # the token carries.
    #
    # The three captainship workbooks were added 2026-08-25, when captainship_
    # drafts + captainship_knocks moved from Lucy 1 to Lucy 3. That move changes
    # the Sheets IDENTITY the build reads with — Lucy 1 is raffi127@, Lucy 3 is
    # alphaletereporting@ — and two of the three are owned by somebody else
    # (rafael by alphaletereception@, sales board by maudmiller4@), so a share
    # that exists for raffi127@ says nothing about alphaletereporting@. This is
    # the same trap that 403'd brand_audit on Lucy 3 on 2026-08-23. Drive's
    # permission list is no help from a non-owner account — it returns the owner
    # and nothing else — so the only honest check is opening them AS the machine.
    boards = [
        ("carlos", "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"),
        ("atef", "15YUHkAcG2AfiF6KRhCiOBKGDdS9nnjxdfvIXr7oRX30"),
        ("jamis", "1lDm-ZmV4OjAPipx-lbqQUrd1VifpULzRNP3klGqEZhU"),
        # captainship_drafts reads all three; captainship_knocks reads the roster
        # off the sales board.
        ("rafael", "1Xddk29xvB3LYp24KndVbijgTngUVSAuQ-r5tjh7uqO8"),
        ("orgboard", "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"),
        ("fibercap", "13-9f_aPDlPa6L6_Wash4ws7959mn822J__vB5OYmcB8"),
    ]
    opened, denied = [], []
    for name, key in boards:
        try:
            gc.open_by_key(key)
            opened.append(name)
        except Exception as e:  # noqa: BLE001
            cause = getattr(e, "__cause__", None)
            resp = getattr(cause, "response", None)
            code = getattr(resp, "status_code", None)
            body = (getattr(resp, "text", "") or "")[:160].replace("\n", " ")
            denied.append(f"  {name:8} {type(e).__name__} http={code} {body}")

    # DENIALS FIRST, AND THEY ARE THE EXIT CODE (2026-08-25). Two things were
    # wrong here. The Mini Control Result cell truncates at 480 chars (_set), and
    # this probe printed one verbose line per board — so with six boards the tail
    # was cut off mid-word, and a 403 on the LAST board was simply invisible.
    # Worse, it returned True unconditionally, so the row rendered "✓ done"
    # whatever the boards said. An access probe whose answer can be silently
    # truncated away, and which reports success either way, is one you cannot use
    # to clear a machine move — which is exactly what it was being used for.
    # Denials now go at the TOP in full, the boards that opened collapse to one
    # line, and a denial fails the row.
    if denied:
        out.append(f"DENIED {len(denied)} of {len(boards)} — this identity is "
                   f"not on {'them' if len(denied) > 1 else 'it'}:")
        out.extend(denied)
    out.append("open OK ({}/{}): {}".format(
        len(opened), len(boards), ", ".join(opened) or "none"))
    out.append("READ-ONLY probe — nothing was written or posted.")
    return not denied, "\n".join(out)


def _action_slack_whoami(args: str) -> tuple[bool, str]:
    """READ-ONLY: whose Slack account is THIS machine's user token, and which
    scopes does it actually have?

    Why this exists (2026-08-08): the Vantura Sales Board fill can't name a new
    rep because the token has no `users:read`, so their sales land on no row.
    Fixing that means editing the right Slack app — and there was no way to
    answer "which account IS Lucy 2's token?" from the laptop. Each teammate
    installs their OWN app (see ongoing_cancel/SETUP.md), so guessing is wrong
    as often as right.

    Prints NO secrets: the account name and the granted scopes, never the token.
    """
    import ssl as _ssl

    path = Path.home() / ".config" / "recruiting-report" / "slack-user-token"
    out = [f"slack user token: {path}"]
    if not path.exists():
        return False, "\n".join(out + [
            "MISSING — push one with set_slack_user_token <xoxp-…>"])
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(
            token=_load_token(),
            ssl=_ssl.create_default_context(cafile=certifi.where()))
        who = client.auth_test()
    except Exception as e:  # noqa: BLE001
        return False, "\n".join(out + [
            f"auth.test FAILED: {type(e).__name__} — the token is dead or "
            f"revoked; re-issue it and push with set_slack_user_token"])
    # Slack returns the granted scopes in a response header, which is the only
    # place they can be read without an admin API call.
    scopes = (who.headers.get("x-oauth-scopes") or "").replace(" ", "")
    granted = [s for s in scopes.split(",") if s]
    out += [
        f"account: {who.get('user')}  (user id {who.get('user_id')})",
        f"workspace: {who.get('team')}  {who.get('url')}",
        f"scopes ({len(granted)}): {', '.join(granted) or '(none reported)'}",
        "",
        "^ EDIT THE APP OWNED BY THAT ACCOUNT at https://api.slack.com/apps",
    ]
    # The scope this machine actually needs — probed, not just listed, because
    # a scope can be added to the app and still not be on an un-reinstalled token.
    try:
        client.users_info(user=who["user_id"])
        out.append("users:read — WORKING. New reps get named automatically; "
                   "KNOWN_USERS is now just a cache.")

    except Exception as e:  # noqa: BLE001
        err = getattr(getattr(e, "response", None), "data", {}) or {}
        if err.get("error") == "missing_scope":
            out += [
                "users:read — MISSING. Every new rep's sales land on NO row "
                "until their id is hand-added to KNOWN_USERS.",
                "  Fix: api.slack.com/apps -> that account's app -> OAuth & "
                "Permissions -> User Token Scopes -> add `users:read` -> "
                "Reinstall to Workspace -> copy the new xoxp- token -> "
                "`lucy set_slack_user_token <token> --machine \"<this machine>\"`",
                "  NOTE: reinstalling re-issues the token, which kills it on "
                "EVERY machine using this account — push the new one to all of "
                "them (run slack_whoami on each to see who shares it).",
            ]
        else:
            out.append(f"users:read — probe failed: {type(e).__name__} {err}")
    out.append("READ-ONLY probe — nothing was written or posted.")
    # A probe that ran is a SUCCESS even when the answer is "missing" — a red
    # 'failed' row here would read as a broken machine and, worse, is what the
    # corrections watcher escalates on.
    return True, "\n".join(out)


def _action_slack_channel(args: str) -> tuple[bool, str]:
    """READ-ONLY: can THIS machine's Slack token see one channel — and if not,
    what is the exact Slack error code?

      slack_channel <channel_id>        e.g. slack_channel C0A7871FAUV

    Why this exists (2026-08-13): #precisionmanagement-nds-sales failed the
    tracker run's dedup read with `SlackApiError ... conversations.history` and
    the code that logged it truncated the message before the error CODE, so the
    log couldn't tell membership (`not_in_channel`) from a rate limit
    (`ratelimited`) from a wrong id (`channel_not_found`) — three different fixes.
    Answers it without posting anything: conversations.info, then a 1-message
    conversations.history, reporting each call's raw code."""
    import ssl as _ssl

    cid = (args or "").strip().split()[0] if (args or "").strip() else ""
    if not cid:
        return False, "slack_channel needs a channel id (e.g. C0A7871FAUV)"
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
        who = client.auth_test()
    except Exception as e:  # noqa: BLE001
        return False, f"auth.test FAILED: {type(e).__name__} {str(e)[:120]}"

    def _code(e):
        data = getattr(getattr(e, "response", None), "data", {}) or {}
        return (data.get("error") or f"{type(e).__name__}: {str(e)[:60]}")

    out = [f"as {who.get('user')} ({who.get('user_id')}) in {who.get('team')}",
           f"channel {cid}"]
    try:
        ch = client.conversations_info(channel=cid)["channel"]
        out.append("  info: #{n} private={p} archived={a} member={m} "
                   "members={c}".format(n=ch.get("name"), p=ch.get("is_private"),
                                        a=ch.get("is_archived"),
                                        m=ch.get("is_member"),
                                        c=ch.get("num_members")))
    except Exception as e:  # noqa: BLE001
        out.append(f"  info: FAILED → {_code(e)}")
    try:
        h = client.conversations_history(channel=cid, limit=1)
        msgs = h.get("messages", []) or []
        out.append(f"  history: OK ({len(msgs)} msg read)")
        # WHEN the channel was last used, and by whom. An ARCHIVED channel that
        # was posted in last night is a channel someone archived TODAY — which is
        # a completely different story from "wrong channel id", and the timestamp
        # is the only thing that tells them apart (2026-08-15).
        if msgs:
            ts = float(msgs[0].get("ts") or 0)
            when = dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
            who = (msgs[0].get("user") or msgs[0].get("username")
                   or msgs[0].get("bot_id") or "?")
            text = (msgs[0].get("text") or "").replace("\n", " ")[:60]
            out.append(f"  last message: {when} by {who} — {text!r}")
    except Exception as e:  # noqa: BLE001
        out.append(f"  history: FAILED → {_code(e)}")
    out.append("READ-ONLY — nothing posted.")
    # A probe that RAN is a success even when the answer is "no access".
    return True, "\n".join(out)


def _action_focus_dm_check(args: str) -> tuple[bool, str]:
    """READ-ONLY: did the Daily Recruiting Focus screenshots land in each
    captainship's group DM on a given day?

      focus_dm_check [YYYY-MM-DD]      default: today

    Why (2026-09-29): Colten's and Jairo's DMs both logged "The read operation
    timed out" — which can mean Slack never got the upload OR that it posted and
    only the ANSWER got lost. Only Lucy is in those DMs, the log can't tell the
    two apart, and they have no stored channel id. conversations.open with the
    same users hands back the existing DM without posting anything, so this
    opens it and looks for that day's caption."""
    import ssl as _ssl
    try:
        day = (dt.date.fromisoformat(args.strip()) if (args or "").strip()
               else dt.date.today())
    except ValueError:
        return False, "focus_dm_check takes an optional date: YYYY-MM-DD"
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        from automations.recruiting_report import focus_slack
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
    except Exception as e:  # noqa: BLE001
        return False, f"setup FAILED: {type(e).__name__} {str(e)[:120]}"

    caption = focus_slack._caption(day, None)
    start = dt.datetime.combine(day, dt.time()).timestamp()
    out = [f"{day.isoformat()} — looking for {caption!r}"]
    for cs, recipients in focus_slack.FOCUS_DM_RECIPIENTS.items():
        try:
            ch = client.conversations_open(
                users=",".join(recipients.values()))["channel"]["id"]
            msgs = client.conversations_history(
                channel=ch, oldest=str(start), latest=str(start + 86400),
                limit=50).get("messages") or []
            hits = [m for m in msgs
                    if (m.get("text") or "").startswith(caption)]
            if hits:
                m = hits[-1]   # oldest match; history is newest-first
                when = dt.datetime.fromtimestamp(float(m["ts"])).strftime("%H:%M")
                out.append(f"  {cs}: SENT at {when} ({len(m.get('files') or [])} "
                           f"image(s)){' ×' + str(len(hits)) if len(hits) > 1 else ''}")
                if len(hits) > 1:
                    # a repeat send: name the room + every copy's ts, so the
                    # extra one can go with `slack_delete <ch> <ts>` (12/03)
                    out.append(f"    ch={ch} ts=" + ",".join(
                        h["ts"] for h in reversed(hits)))
            else:
                out.append(f"  {cs}: NOT SENT ({len(msgs)} other msg(s) that day)")
        except Exception as e:  # noqa: BLE001
            data = getattr(getattr(e, "response", None), "data", {}) or {}
            out.append(f"  {cs}: can't read → "
                       f"{data.get('error') or type(e).__name__ + ' ' + str(e)[:60]}")
    out.append("READ-ONLY — nothing posted.")
    return True, "\n".join(out)


def _action_slack_find(args: str) -> tuple[bool, str]:
    """READ-ONLY: which channels can THIS machine's Slack token see whose name
    contains <text>, and what are their real ids?

      slack_find precisionmanagement

    The question `slack_channel` can't answer. A channel id that returns
    `channel_not_found` is either wrong OR simply one this account isn't in, and
    those need opposite fixes (re-onboard vs. invite). conversations.list settles
    it: it returns every public channel plus the PRIVATE ones this account is a
    member of, so
      • name found, id matches config  -> config is right, membership is right
      • name found, id DIFFERENT       -> the config id is STALE (re-onboard)
      • name not found at all          -> this account isn't in it (invite), or
                                          the name is different than we think
    Built 2026-08-13: two configs disagreed about what C0A7871FAUV is called
    (trackers said #precisionmanagement-nds-sales, office metrics said
    Precision management-att-sales) and nothing on the laptop could adjudicate."""
    import ssl as _ssl

    needle = (args or "").strip().lower()
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
        who = client.auth_test()
    except Exception as e:  # noqa: BLE001
        return False, f"auth.test FAILED: {type(e).__name__} {str(e)[:120]}"

    # SPACE-SEPARATED TERMS = OR. Nobody remembers a channel's exact name ("was it
    # -nds-sales or -att-sales?"), and one call per guess is one queue round-trip
    # per guess. No terms at all = list every channel this account belongs to.
    needles = [n.lstrip("#") for n in needle.split() if n.lstrip("#")]

    # users.conversations = the channels THIS ACCOUNT IS A MEMBER OF. That is the
    # decisive question ("is Lucy in a Precision Management channel under ANY
    # name?"), and its result set is small — dozens, not thousands — so it can be
    # paged to completion. conversations.list cannot: Slack ignores `limit` and
    # returns ~5 channels per page, so a workspace-wide scan silently truncates.
    # That is exactly how a truncated 0-match scan was nearly read as PROOF that a
    # channel id was wrong (2026-08-13). An incomplete scan is now reported as
    # incomplete, and absence is only claimed when the scan actually finished.
    import time as _time
    rows, cursor, pages, ratelimits = [], None, 0, 0
    truncated = ""
    started = _time.monotonic()
    try:
        while True:
            pages += 1
            try:
                resp = client.users_conversations(
                    types="public_channel,private_channel", limit=1000,
                    exclude_archived=False, cursor=cursor)
            except Exception as e:                          # noqa: BLE001
                data = getattr(getattr(e, "response", None), "data", {}) or {}
                if data.get("error") == "ratelimited" and ratelimits < 5:
                    ratelimits += 1
                    hdrs = getattr(getattr(e, "response", None), "headers", {}) or {}
                    try:
                        wait = int(hdrs.get("Retry-After") or 5)
                    except Exception:                       # noqa: BLE001
                        wait = 5
                    _time.sleep(max(1, min(wait, 30)))
                    pages -= 1
                    continue
                raise
            for c in resp.get("channels", []):
                rows.append((c.get("name") or "", c.get("id"),
                             bool(c.get("is_private")), bool(c.get("is_archived"))))
            cursor = (resp.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
            if pages >= 200:
                truncated = "hit the 200-page cap"
                break
            if _time.monotonic() - started > 240:
                truncated = "hit the 4-minute cap"
                break
    except Exception as e:                                  # noqa: BLE001
        data = getattr(getattr(e, "response", None), "data", {}) or {}
        code = data.get("error") or type(e).__name__
        return True, (f"as {who.get('user')} — users.conversations FAILED → {code}"
                      + ("  (the token needs users:read + channels:read + "
                         "groups:read)" if code == "missing_scope" else "")
                      + "\n  NOT an answer about membership — the probe couldn't "
                        "look. Do not treat this as 'the channel isn't there'.")

    n_priv = sum(1 for _n, _i, p, _a in rows if p)
    hits = [r for r in rows if any(n in r[0].lower() for n in needles)] \
        if needles else rows
    head = (f"as {who.get('user')} ({who.get('user_id')}) is a member of "
            f"{len(rows)} channel(s) ({n_priv} private), scanned in {pages} page(s)"
            + (f"  ⚠ INCOMPLETE — {truncated}" if truncated else "  ✓ complete")
            + (f"\n  {len(hits)} match(es) for {needles}" if needles else ""))
    body = ["  #{n}  {i}  private={p} archived={a}".format(n=n, i=i, p=p, a=a)
            for n, i, p, a in sorted(hits)[:14]]
    if needles and not hits and not truncated:
        body = ["  → this account is in NO channel whose name contains any of "
                f"{needles}. The scan was COMPLETE, so that is real — but it only "
                "rules out those NAMES, not a channel called something else. "
                "Re-run with other terms, or with no terms to list all "
                f"{len(rows)}."]
    if len(hits) > 14:
        body.append(f"  … {len(hits) - 14} more (narrow with a search term)")
    return True, "\n".join([head] + body + ["READ-ONLY — nothing posted."])


def _action_diag(args: str) -> tuple[bool, str]:
    """Read-only machine health — diagnose a runner remotely without anyone AT
    the machine (the 'is it asleep / is the poller alive / is the OV session
    fresh' questions we kept hitting). Reports sleep lock, loaded agents, OV
    session age, power, disk. No side effects."""
    import socket
    import shutil
    import time as _t

    def _sh(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=10).stdout
        except Exception as e:  # noqa: BLE001
            return f"(err {type(e).__name__})"

    try:
        prof = _machine_profile()
    except Exception:  # noqa: BLE001
        prof = "?"
    out = [f"{prof} @ {socket.gethostname()} · {_now()}"]
    # macOS shows the `pmset disablesleep 1` lock as `SleepDisabled 1` in
    # `pmset -g`; caffeinate holds sleep off via an idle-sleep assertion. Report
    # whichever is keeping it awake — or warn loudly if NEITHER is.
    sd = next((ln.split()[-1] for ln in _sh(["/usr/bin/pmset", "-g"]).splitlines()
               if "sleepdisabled" in ln.lower()), "0").strip()
    asrt = _sh(["/usr/bin/pmset", "-g", "assertions"]).lower()
    caff = any("systemsleep" in ln and ln.rstrip().endswith("1")
               for ln in asrt.splitlines())
    if sd == "1":
        out.append("sleep: LOCKED OFF (SleepDisabled=1)")
    elif caff:
        out.append("sleep: held off by caffeinate (idle assertion)")
    else:
        out.append("sleep: ⚠️ NOT prevented — this machine may sleep")
    out.append("power: " + " ".join(_sh(["/usr/bin/pmset", "-g", "batt"]).split())[:70])
    ll = _sh(["/bin/launchctl", "list"])
    # List EVERY loaded com.alphalete.* agent, derived from launchctl itself —
    # not a hardcoded subset. A fixed list silently omitted new per-machine
    # agents (e.g. resume-pushing, att-order-log on Lucy 2), so "is its agent
    # loaded?" was unanswerable from diag and every miss looked the same.
    have = sorted({
        tok.split("com.alphalete.", 1)[1]
        for line in ll.splitlines() if "com.alphalete." in line
        for tok in line.split() if tok.startswith("com.alphalete.")
    })
    out.append("agents: " + (", ".join(have) if have else "NONE loaded"))
    ov = REPO_ROOT / "automations" / "shared" / ".ownerville_storage_state.json"
    if ov.exists():
        out.append(f"OV session: {(_t.time() - ov.stat().st_mtime) / 60:.0f} min old")
    else:
        out.append("OV session: MISSING")
    try:
        out.append(f"disk free: {shutil.disk_usage(str(REPO_ROOT)).free // (1024**3)} GB")
    except Exception:  # noqa: BLE001
        pass
    return True, "\n".join(out)


def _action_nsf_status(args: str) -> tuple[bool, str]:
    """New-Start Follow-Up `--mode status` on this machine. Reads only — status
    mode has no posting path at all — so it's the safe way to check from the
    laptop that the mini can still build a roster (screenshot, then this week's
    snapshot, then refuse)."""
    ok, out = _run_cmd([sys.executable, "-m", "automations.new_start_followup.run",
                        "--mode", "status"],
                       timeout_s=600, log_name="nsf-status.log")
    keep = [ln for ln in (out or "").splitlines()
            if ln.startswith(("[roster]", "WARNING", "OBCL tab", "Leaders", "INCOMPLETE"))]
    return ok, (" · ".join(keep)[:900] or (out or "")[-300:])


def _action_nsf_fix_rollcall(args: str) -> tuple[bool, str]:
    """Edit THIS week's posted New-Start roll call so it matches Aisha's
    screenshot. Runs here because only the author (Lucy, this machine) can
    chat.update the message — the laptop can read the screenshot but can't edit.

    DRY-RUN by default; pass `--post` to actually edit. Never posts a new
    message: a second list in the thread is what we're avoiding."""
    import shlex
    extra = shlex.split(args) if (args or "").strip() else []
    ok, out = _run_cmd([sys.executable, "-m",
                        "automations.new_start_followup.fix_rollcall", "--apply", *extra],
                       timeout_s=300, log_name="nsf-fix-rollcall.log")
    keep = [ln for ln in (out or "").splitlines()
            if ln.startswith(("[identity]", "[roster]", "[edited]", "[dry-run]",
                              "REFUSING", "No roll call", "Posted roll call",
                              "+", "-")) and not ln.startswith("---")]
    return ok, (" · ".join(keep)[:900] or (out or "")[-300:])


def _action_nsf_screenshot_diag(args: str) -> tuple[bool, str]:
    """Read-only: can THIS machine read Aisha's roster screenshot?

    Prints the Slack identity + scopes, finds the roster image, downloads it and
    reports whether real image bytes came back. No vision call, no writes, and
    the token is never printed. Added 2026-08-08: the read worked on the laptop
    and 400'd on the mini, which silently sent the roll call down the OBCL-sheet
    fallback and mis-tagged Bill Hirwa."""
    ok, out = _run_cmd([sys.executable, "-m",
                        "automations.new_start_followup.screenshot_roster", "--diag"],
                       timeout_s=180, log_name="nsf-screenshot-diag.log")
    keep = [ln for ln in (out or "").splitlines()
            if ln.startswith(("identity", "scopes", "image", "download", "first16",
                              "RESULT", "FAIL", "   OK", "   MISSING"))]
    return ok, (" · ".join(keep)[:900] or (out or "")[-300:])


def _action_chrome_sync_diag(args: str) -> tuple[bool, str]:
    """Read-only: report every REAL Google Chrome profile on this machine, the
    Google account(s) signed into it, and whether "history and tabs" sync is on.
    That single toggle is what broadcasts open report tabs to a person's other
    devices — the leak we chased on the laptop (a profile signed into a personal
    Google account with sync on). No side effects; touches nothing, only reads
    Chrome's Preferences JSON. Flags any profile that is a broadcast source."""
    import glob
    import json
    import socket

    root = os.path.expanduser("~/Library/Application Support/Google/Chrome")
    if not os.path.isdir(root):
        return True, f"{socket.gethostname()}: no real Chrome profile dir — nothing can sync."

    lines, sources = [], 0
    prefs = sorted(glob.glob(os.path.join(root, "Default", "Preferences")) +
                   glob.glob(os.path.join(root, "Profile *", "Preferences")))
    for pref in prefs:
        try:
            p = json.load(open(pref))
        except Exception as e:  # noqa: BLE001
            lines.append(f"  {os.path.basename(os.path.dirname(pref))}: (unreadable: {type(e).__name__})")
            continue
        accts = [a.get("email") for a in p.get("account_info", []) if a.get("email")]
        if not accts:
            continue  # no Google account → cannot sync/broadcast
        # "history and tabs" (the tab-broadcast toggle) lives under the sync
        # data-type selections. Key name has varied across Chrome versions, so
        # check the known ones and fall back to the coarse setup flag.
        sync = p.get("sync", {})
        sel = sync.get("selected_types", {}) if isinstance(sync.get("selected_types"), dict) else {}
        tabs_on = sel.get("tabs")
        if tabs_on is None:
            tabs_on = sel.get("typedUrls", sync.get("has_setup_completed"))
        prof = os.path.basename(os.path.dirname(pref))
        flag = ""
        if tabs_on:
            flag = "  ⚠️ BROADCAST SOURCE (history+tabs sync ON)"
            sources += 1
        lines.append(f"  {prof}: {', '.join(accts)} · tabs-sync={'on' if tabs_on else 'off'}{flag}")

    head = f"{socket.gethostname()} · {sources} broadcast source(s)"
    if not lines:
        return True, head + "\n  (no profile is signed into a Google account — clean)"
    return True, head + "\n" + "\n".join(lines)


def _action_set_sleep(args: str) -> tuple[bool, str]:
    """Remotely prevent/allow system sleep via passwordless `sudo pmset` (needs a
    one-time NOPASSWD sudoers entry for pmset on this machine — see
    workflows/setup-new-runner.md). Args: '1'/'off'/'disable' = never sleep
    (default); '0'/'on'/'allow' = allow sleep. Uses `sudo -n` so it fails CLEANLY
    (never hangs on a password prompt) when NOPASSWD isn't configured."""
    v = (args or "1").strip().lower()
    allow = v in ("0", "on", "allow", "enable")
    setting = "0" if allow else "1"
    r = subprocess.run(
        ["/usr/bin/sudo", "-n", "/usr/bin/pmset", "-a", "disablesleep", setting],
        capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        return False, (f"sudo pmset failed (exit {r.returncode}): "
                       f"{(r.stdout + r.stderr).strip()[:110]} — set up passwordless "
                       "sudo for pmset (see setup-new-runner.md).")
    return True, f"disablesleep={setting} — sleep {'ALLOWED' if allow else 'PREVENTED'}"


def _action_reboot(args: str) -> tuple[bool, str]:
    """Reboot this machine remotely. The reason it exists: launchd caches the
    timezone at boot and never refreshes it, so after a TZ change every calendar
    job fires at the WRONG time (the mini fired all its jobs +2h — 4am->6am — for
    weeks; 2026-07-10). bootout/bootstrap does NOT clear that; only a reboot does.
    The mini auto-logs-in and reloads its LaunchAgents (poller, holder, keep-awake,
    the 4am orchestrator) on boot, so everything comes back on its own with the
    CORRECT timezone. Detached + delayed a few seconds so this poll writes its
    result to the Sheet BEFORE the box goes down. Tries passwordless `sudo shutdown`
    first (clean, no GUI), then a System Events restart AppleEvent as a fallback."""
    script = (
        "sleep 5; "
        "sudo -n /sbin/shutdown -r now >/dev/null 2>&1 || "
        "sudo -n /sbin/reboot >/dev/null 2>&1 || "
        "osascript -e 'tell application \"System Events\" to restart' >/dev/null 2>&1"
    )
    try:
        subprocess.Popen(["/bin/sh", "-c", script], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't schedule reboot: {str(e)[:140]}"
    return True, ("reboot scheduled (~5s): sudo shutdown -r, else System Events "
                  "restart. Mini auto-logs-in + reloads its agents on boot (fixes "
                  "the cached-timezone +2h drift). Check with `lucy ping` after ~2-3m.")


# Lines worth surfacing when logtail has no explicit grep — the error/failure
# signatures across every report's log (traceback frames, our own ✗/❌ markers,
# HTTP/timeout errors, the opt_all per-step summary).
_LOGTAIL_ERR_RE = re.compile(
    r"traceback|error|exception|failed|timeout|✗|❌|skip-retail|HTTP \d", re.I)


# The queue's Result cell in practice holds ~470 chars; reserve a little of it
# for the "there is more" footer so the notice itself can never be the thing
# that gets cut off.
_LOGTAIL_CELL = 470
_LOGTAIL_FOOTER = 150


def _paginate(lines: list, budget: int) -> list:
    """Split already-rendered lines into cell-sized pages, never mid-line.

    A page always carries at least one line even when that single line is
    longer than the budget — otherwise a log of long lines would paginate into
    infinitely many empty pages and show nothing at all.
    """
    budget = max(80, int(budget))
    pages, cur, used = [], [], 0
    for l in lines:
        cost = len(l) + (1 if cur else 0)
        if cur and used + cost > budget:
            pages.append(cur)
            cur, used = [l], len(l)
        else:
            cur.append(l)
            used += cost
    if cur:
        pages.append(cur)
    return pages


def _action_logtail(args: str) -> tuple[bool, str]:
    """Read a log under output/logs/ and return its most relevant tail — the ONE
    way to see a mini-only log from the laptop (no SSH, no arbitrary shell). READ
    ONLY: it never runs or changes anything.

      logtail <name> [grep] [n] [page]
        name  a bare filename OR substring of one in output/logs (NO path
              separators); newest match wins. '.log' optional. e.g.
              `orch-2026-07-06-alphalete_org_focus`.
        grep  optional case-insensitive substring — only matching lines return.
              Omit to auto-pick error/traceback lines (falls back to plain tail).
        n     max lines to return (default 15, cap 60).
        page  1-based page when the picked lines don't fit the result cell
              (default 1). The footer tells you when there is a page 2.

    THE CELL IS ~470 CHARS AND THAT USED TO BE INVISIBLE (Megan 2026-09-15).
    The old code ended `(head + body)[:470]` — a cut mid-WORD with nothing said
    about it, so a 13-line answer arrived looking like a 4-line log that simply
    stopped. On 2026-09-15 that cost three round-trips and produced a confident
    WRONG reading of owner_chat_texts_trackers ("no completion line, so it may
    have sent nothing") when the delivery line was sitting in the log the whole
    time, just past the cut. A silent truncation is worse than a short answer:
    it is indistinguishable from evidence.
    Now the cut lands on a LINE boundary and always says what it withheld, and
    `page` walks the rest deterministically instead of re-guessing greps."""
    import glob
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()   # unbalanced quotes → best-effort
    if not parts:
        return False, "logtail needs a log name (e.g. orch-2026-07-06-alphalete_org_focus)"
    name, grep = parts[0], (parts[1] if len(parts) > 1 else None)
    try:
        n = int(parts[2]) if len(parts) > 2 else 15
    except ValueError:
        n = 15
    n = max(1, min(n, 60))
    try:
        page = int(parts[3]) if len(parts) > 3 else 1
    except ValueError:
        page = 1
    page = max(1, page)
    # Path safety: bare filename only, and the resolved path MUST stay inside
    # output/logs (defense-in-depth against a crafted glob).
    if "/" in name or "\\" in name or ".." in name:
        return False, "logtail: name must be a bare filename (no path)"
    logs_dir = (REPO_ROOT / "output" / "logs").resolve()
    cands = sorted(glob.glob(str(logs_dir / f"*{name}*")), key=os.path.getmtime)
    cands = [c for c in cands if os.path.isfile(c)]
    if not cands:
        return False, f"no log in output/logs matching {name!r}"
    path = Path(cands[-1])
    try:
        path.resolve().relative_to(logs_dir)
    except ValueError:
        return False, "logtail: refused (path escaped output/logs)"
    try:
        lines = path.read_text(errors="replace").splitlines()
    except Exception as e:  # noqa: BLE001
        return False, f"read error: {str(e).splitlines()[0][:120]}"
    if grep:
        matched = [l for l in lines if grep.lower() in l.lower()]
    else:
        matched = [l for l in lines if _LOGTAIL_ERR_RE.search(l)]
    if not matched:
        matched = lines   # nothing matched → plain tail so the call still helps
    picked = matched[-n:]
    head = (f"{path.name} · {len(matched)} match/{len(lines)} lines · "
            f"last {len(picked)}:\n")
    # A long line is cut too — say so on the line itself, or the reader takes a
    # half-sentence for the whole one.
    rendered = []
    for l in picked:
        t = l.strip()
        rendered.append(t[:200] + " …[+%d chars]" % (len(t) - 200)
                        if len(t) > 200 else t)
    pages = _paginate(rendered, _LOGTAIL_CELL - len(head) - _LOGTAIL_FOOTER)
    if not pages:
        return True, head.rstrip(":\n") + " · (nothing to show)"
    # PAGE 1 IS THE NEWEST PAGE. This is `logtail` — the caller asked for the
    # END of a log, so the end is what page 1 must hold. Paging forward from the
    # oldest picked line put the answer on the LAST page: on 2026-09-15 the one
    # line that mattered ("TEXTED trackers_pdf -> Alphalete Owners, 27
    # participants") was the final line of a 13-line log, i.e. exactly the line
    # a tail is for, and exactly the line the first page didn't show. Page 2 and
    # up walk BACKWARDS into older lines.
    idx = len(pages) - min(page, len(pages))
    body = "\n".join(pages[idx])
    foot = ""
    if len(pages) > 1:
        cur = len(pages) - idx
        older = sum(len(pg) for pg in pages[:idx])
        foot = ("\n… page {}/{} (newest first) — {} older line(s) not shown. "
                "Re-run with page {} (`logtail {} {} {} {}`) for older, or a "
                "narrower grep.".format(
                    cur, len(pages), older, min(cur + 1, len(pages)),
                    name, grep or '""', n, min(cur + 1, len(pages))))
    return True, head + body + foot


# Packages the mini may auto-install into the report venv — an ALLOWLIST, never
# arbitrary pip (that would defeat the whole no-arbitrary-shell whitelist). These
# are undeclared deps that can go missing on a venv rebuild; reportlab is the
# Leader's Call PDF library (missing it silently blocks the recognition DM — the
# run still exits 0 because PDF/Slack errors don't fail the pull).
# pillow_heif lets the Sara+ escalation turn an iPhone .heic screenshot into a
# jpeg — without it that attachment reaches Sara+ support as a .heic almost no
# mail client can open (2026-08-11). Best-effort in the report, so a missing
# wheel degrades rather than fails.
# lxml is pandas.read_html's parser — indeed_source_report failed per-office on
# Lucy 2 without it (2026-08-21: every office FAIL "Missing optional dependency
# 'lxml'"), and any other report that parses an HTML table needs it too.
# pypdf merges the per-page PDFs both review gates print (captainship drafts,
# override bulletin). Missing on the mini 2026-08-26: the 12 previews built, the
# PDF raised ModuleNotFoundError, and nothing reached #revision-emails all
# morning. The gates now self-install it (automations/shared/pkg.py); this is the
# lever for fixing a box BEFORE its next scheduled tick.
PIP_ALLOWLIST = {"reportlab", "playwright", "gspread", "pillow_heif", "lxml",
                 # headshot bot (2026-08-23): background removal
                 "rembg", "onnxruntime", "pypdf"}


def _action_pip_install(args: str) -> tuple[bool, str]:
    """Install an ALLOWLISTED package into the report venv (the poller's own
    python). Refuses anything not in PIP_ALLOWLIST."""
    pkg = (args or "").strip()
    if pkg not in PIP_ALLOWLIST:
        allowed = ", ".join(sorted(PIP_ALLOWLIST)) or "(none)"
        return False, f"pip_install refused {pkg!r}; allowed: {allowed}"
    ok, res = _run_cmd([sys.executable, "-m", "pip", "install", "--upgrade", pkg],
                       timeout_s=8 * 60)
    if ok:
        # Confirm it actually imports now (a wheel-build failure can exit 0-ish).
        chk, _ = _run_cmd([sys.executable, "-c", f"import {pkg}"], timeout_s=60)
        res += " · import OK" if chk else " · ⚠ installed but import still fails"
    return ok, res


def _action_playwright_install(args: str) -> tuple[bool, str]:
    """Download the Playwright browser binary into the report venv — the
    non-pip step `playwright install <browser>` (default: chromium). Needed by
    the applicant_tracker reports, which drive a real headless Chromium. Safe +
    idempotent: re-running is a no-op once the browser is present."""
    browser = (args or "chromium").strip() or "chromium"
    if browser not in {"chromium", "firefox", "webkit"}:
        return False, f"playwright_install refused {browser!r}; allowed: chromium, firefox, webkit"
    return _run_cmd([sys.executable, "-m", "playwright", "install", browser],
                    timeout_s=10 * 60)


def _action_install_pinned_chrome(args: str) -> tuple[bool, str]:
    """Install the PINNED Chrome (Chrome for Testing) on THIS runner.

      install_pinned_chrome                 # default 151.0.7922.138
      install_pinned_chrome 151.0.7922.138  # an explicit build

    WHY (2026-09-01). Chrome auto-updated to 152.0.7977.65 at 01:45 and began
    crashing — EXC_BREAKPOINT in ChromeMain on macOS 26.6.2, 26 crashes that day
    against ZERO on every prior day. One crash took harvest_prime from 17/17 to
    1/17; the same TargetClosedError killed the captainship reports,
    fiber_activations, the B2B tracker boards and org_sales_board's delta boxes.
    tableau_patchright now launches a pinned build when one is installed.

    THIS ACTION EXISTS BECAUSE LUCY 2 AND LUCY 3 TAKE NO SSH. Lucy 1 was fixed
    by hand in minutes; the other two had no route at all, so the fix reached one
    of three machines and the trackers (Lucy 3) stayed exposed. A queue action is
    the only way in.

    Downloads Google's official Chrome for Testing zip (~179 MB) into
    ~/chrome-for-testing, beside the team's own Chrome — nothing in
    /Applications is touched and nobody's browser changes. Also stops Keystone
    re-updating Chrome underneath us. Idempotent: a matching build already
    present is left alone."""
    import platform
    ver = (args or "151.0.7922.138").strip() or "151.0.7922.138"
    if not re.fullmatch(r"[0-9]+(\.[0-9]+){3}", ver):
        return False, f"refusing version {ver!r} — expected N.N.N.N"
    arch = "mac-arm64" if platform.machine() == "arm64" else "mac-x64"
    root = pathlib.Path.home() / "chrome-for-testing"
    exe = (root / f"chrome-{arch}" / "Google Chrome for Testing.app"
           / "Contents" / "MacOS" / "Google Chrome for Testing")
    if exe.exists():
        cur = subprocess.run([str(exe), "--version"], capture_output=True,
                             text=True, timeout=60).stdout.strip()
        if ver in cur:
            return True, f"already installed: {cur} ({arch}) — nothing to do"
    url = ("https://storage.googleapis.com/chrome-for-testing-public/"
           f"{ver}/{arch}/chrome-{arch}.zip")
    root.mkdir(parents=True, exist_ok=True)
    zp = root / f"cft-{ver}.zip"
    r = subprocess.run(["curl", "-sSL", "--max-time", "900", "-o", str(zp), url],
                       capture_output=True, text=True, timeout=16 * 60)
    if r.returncode != 0 or not zp.exists() or zp.stat().st_size < 50_000_000:
        return False, (f"download failed rc={r.returncode} "
                       f"size={zp.stat().st_size if zp.exists() else 0} "
                       f"{(r.stderr or '')[:120]}")
    mb = zp.stat().st_size / 1048576
    u = subprocess.run(["unzip", "-qo", str(zp), "-d", str(root)],
                       capture_output=True, text=True, timeout=10 * 60)
    if u.returncode != 0 or not exe.exists():
        return False, f"unzip failed rc={u.returncode} {(u.stderr or '')[:140]}"
    got = subprocess.run([str(exe), "--version"], capture_output=True,
                         text=True, timeout=60).stdout.strip()
    try:
        zp.unlink()
    except Exception:  # noqa: BLE001 — the zip is a leftover, not the deliverable
        pass
    # Stop Keystone moving Chrome again. Reversible:
    #   defaults delete com.google.Keystone.Agent checkInterval
    ks = subprocess.run(["defaults", "write", "com.google.Keystone.Agent",
                         "checkInterval", "0"], capture_output=True, text=True,
                        timeout=60)
    ks_note = "auto-update OFF" if ks.returncode == 0 else "auto-update UNCHANGED"
    ok = ver in got
    return ok, (f"{'installed' if ok else 'MISMATCH'}: {got} ({arch}, "
                f"{mb:.0f} MB) · {ks_note} · reports use it on their next run")


def _action_set_applicant_service_account(args: str) -> tuple[bool, str]:
    """Install the Applicant Tracker Google service-account key on THIS runner,
    so the applicant_tracker reports can reach the Sheet with no human at the
    machine. The key is gitignored (the repo is public), so it can't ride a
    git pull — it's passed here as BASE64 of the JSON key file (base64 so the
    multi-line JSON survives the single Args cell + the CLI cleanly).

    Writes to <repo>/applicant-tracker-service-account.json (backs up any
    existing file first — never clobbers blindly), then verifies by loading the
    creds and opening the tracker's 2R tab. NEVER echoes key material.

    SECURITY: the base64 key transits the control Sheet's Args cell to get here.
    REDACT that cell once this shows 'done' (same as set_meta_token)."""
    import base64
    import json
    import shutil

    blob = (args or "").strip()
    if not blob:
        return False, "set_applicant_service_account needs the key as BASE64 in the Args"
    try:
        raw = base64.b64decode(blob, validate=True)
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return False, f"Args isn't valid base64-of-JSON: {str(e).splitlines()[0][:100]}"
    if data.get("type") != "service_account" or not data.get("client_email"):
        return False, "decoded JSON isn't a Google service_account key"

    dest = REPO_ROOT / "applicant-tracker-service-account.json"
    if dest.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(dest, dest.parent / f"{dest.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block
            pass
    try:
        dest.write_text(raw.decode("utf-8"))
        os.chmod(dest, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write the key: {str(e).splitlines()[0][:120]}"

    # Verify it actually authenticates against the tracker (proof in `lucy status`).
    try:
        from automations.applicant_tracker import config as _cfg, sheets as _sh
        ws = _sh.open_tab(_cfg.TAB_2R)
        _ = ws.acell("A1").value
    except Exception as e:  # noqa: BLE001
        return True, (f"key written for {data.get('client_email')}, but the Sheet "
                      f"check failed (share the sheet with that email?): "
                      f"{str(e).splitlines()[0][:110]}")
    return True, f"key installed + verified against the tracker ({data.get('client_email')})"


def _applicant_key_files() -> list[Path]:
    """The service-account key and EVERY backup copy of it. `.bak.<stamp>` files
    are made by set_applicant_service_account on each install — they hold the
    same private key, so any 'is the key here / get it off this box' answer that
    ignores them is wrong."""
    out = []
    dest = REPO_ROOT / "applicant-tracker-service-account.json"
    if dest.exists():
        out.append(dest)
    out.extend(sorted(REPO_ROOT.glob("applicant-tracker-service-account.json.bak.*")))
    return out


def _action_applicant_key(args: str) -> tuple[bool, str]:
    """Report or REMOVE the Applicant Tracker service-account key on THIS runner.

        applicant_key            (or `status`) read-only: is the key here?
        applicant_key remove     delete the key AND every .bak copy

    Why: the reports run on Lucy 1 as rcaptain, but the key was also pushed to
    Lucy 2 while they were first built there. A credential should not outlive the
    machine that needs it, and there was no way to even ASK a runner whether it
    still had one.

    NEVER echoes key material — only the service-account email, size and mtime.
    `remove` is a real delete, not a rename: leaving a backup on the same box is
    leaving the key on the box. It is recoverable — re-push with
    set_applicant_service_account — so this is safe to run on a machine you are
    not sure about.
    """
    import json

    mode = (args or "status").strip().lower() or "status"
    if mode not in ("status", "remove"):
        return False, "applicant_key takes 'status' (default) or 'remove'"

    files = _applicant_key_files()
    if not files:
        return True, "no Applicant Tracker key on this machine (nothing to remove)"

    # Identify the key WITHOUT revealing it: the client_email is the useful bit.
    who = "unknown"
    try:
        who = json.loads(files[0].read_text()).get("client_email") or "unknown"
    except Exception:  # noqa: BLE001 — a corrupt/unreadable key still counts as present
        pass
    desc = ", ".join(
        f"{f.name} ({f.stat().st_size}b, {dt.datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d})"
        for f in files)

    if mode == "status":
        return True, f"key PRESENT for {who} — {len(files)} file(s): {desc}"

    removed, failed = [], []
    for f in files:
        try:
            f.unlink()
            removed.append(f.name)
        except Exception as e:  # noqa: BLE001
            failed.append(f"{f.name}: {str(e).splitlines()[0][:60]}")
    if failed:
        return False, (f"removed {len(removed)}, FAILED {len(failed)}: "
                       f"{'; '.join(failed)}")
    return True, (f"removed {len(removed)} key file(s) for {who}: "
                  f"{', '.join(removed)} — re-push with "
                  "set_applicant_service_account if this machine needs it back")


def _action_update(args: str) -> tuple[bool, str]:
    """Deploy new code onto a runner AND keep it locked to `main`.

    Production runners must always be on main — a stray dev-branch checkout is
    how Lucy 2 got stranded on resume-pushing-v2 (2026-07-15), silently missing
    every deploy. So `update` now switches to main FIRST, then pulls. This
    re-locks the runner to main on every update, so drift self-heals.

    Both steps are safe: `git checkout main` refuses if there are uncommitted
    changes (never discards them), and the pull is --ff-only (never a merge, no
    force). `--autostash` parks any working-tree edits (e.g. onboard_apply's
    Sheet-materialized onboarded_offices.json before the laptop commits it) around
    the pull and re-applies them after, so an unpushed enrollment never blocks a
    deploy. A poller-code change still needs a restart_poller after. Read the
    result with `lucy status`."""
    co = subprocess.run(["git", "-C", str(REPO_ROOT), "checkout", "main"],
                        capture_output=True, text=True)
    if co.returncode != 0:
        return False, ("couldn't switch to main (uncommitted changes on the "
                       f"current branch?): {(co.stderr or co.stdout).strip()[:150]}")

    # RECONCILE A CHERRY-PICKED RUNNER (2026-08-31). `cherry_pick` puts a commit
    # on this machine ahead of a deploy, which leaves the branch DIVERGED from
    # origin/main — and `pull --ff-only` cannot fast-forward across divergence,
    # so without this every later update fails and the runner quietly stops
    # taking deploys (the 2026-07-15 Lucy 2 stranding, by another route).
    #
    # cherry_pick only ever picks commits ALREADY on origin/main, so each one
    # carries git's own "(cherry picked from commit X)" trailer with X upstream.
    # When that holds for every local-only commit they are pure duplicates of
    # what this pull is about to deliver, so resetting to origin/main discards
    # nothing. When it does NOT hold, the local commits are somebody's real work
    # and a routine deploy must not throw them away — so refuse and say whose.
    def _g(*a, timeout=60):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout or p.stderr).strip()

    picked_note = ""
    try:
        _g("fetch", "origin", "main", "--quiet")
        dupes, local_only, detail = _local_only_upstream_duplicates(_g)
        if local_only and dupes:
            ok_r, out_r = _g("reset", "--hard", "origin/main")
            if not ok_r:
                return False, f"couldn't reset the cherry-picked runner: {out_r[:150]}"
            picked_note = (f"reconciled {len(local_only)} cherry-picked commit(s) "
                           "— origin/main now carries them. ")
        elif local_only and not dupes:
            return False, (
                f"REFUSING — this runner has {len(local_only)} local-only "
                f"commit(s) that are not cherry-picks of upstream work: {detail}. "
                "A pull cannot fast-forward across them and this deploy will not "
                "discard them. Push them, or clear the branch by hand.")
    except Exception as e:  # noqa: BLE001 — never let the probe block a deploy
        picked_note = f"(divergence check skipped: {type(e).__name__}) "

    ok, out = _run_cmd(["git", "-C", str(REPO_ROOT), "pull", "--ff-only",
                        "--autostash"], timeout_s=120)
    out = picked_note + out
    # --autostash CAN LEAVE THE TREE UNMERGED AND STILL EXIT 0. Verified by
    # reproduction 2026-08-27: a local edit to a file the pull also touches gives
    # "Applying autostash resulted in conflicts. Your changes are safe in the
    # stash." on stdout, exit code 0, and `UU <file>` in the tree. The pull did
    # succeed; only the pop failed, and git does not fail the command for it.
    #
    # That is how Lucy 2 lost its 4am batch. `update` at 00:47 answered SUCCESS
    # while leaving schedule_config.json with conflict markers, so at 04:00:05
    # registry.load_config() raised JSONDecodeError and the orchestrator ran ZERO
    # of its ~19 reports. Nothing alerted, because the didn't-run watcher only
    # notices reports it has seen run — six of the ten due were still being
    # recovered by hand at 09:30 and three had not run at all.
    #
    # deploy/day_orchestrator.sh now restores an unparseable schedule_config.json
    # from origin at 04:00, which is the right backstop. This is the other half:
    # the deploy that broke it should say so AT 00:47, not leave a landmine for a
    # batch four hours later. Nothing is discarded — the edit is in the stash.
    try:
        unmerged = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "diff", "--name-only",
             "--diff-filter=U"],
            capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception:  # noqa: BLE001 — the probe must never mask the pull result
        unmerged = ""
    # SELF-HEAL IT (2026-10-28). Saying so was not enough: the mini and Lucy 3
    # both sat with `UU office-mapping*.json` (an onboard_apply edit vs. an
    # incoming commit) — reports reading the mapping broke, and every later
    # `update` died at `checkout main` with "resolve your current index first",
    # so the fleet stopped taking deploys until a person ran git_recover. The
    # pull itself succeeded, so HEAD is the new origin code: put exactly those
    # files back to HEAD. The local edit is still in the stash (git keeps it
    # when the pop conflicts), so nothing is discarded.
    if unmerged:
        paths = [p for p in unmerged.split("\n") if p.strip()]
        healed, _h = _g("checkout", "HEAD", "--", *paths)
        files = ", ".join(paths[:6])
        if healed:
            return ok, (
                f"pulled · ⚠ the machine's own edit to {files} clashed with the "
                "new code, so those file(s) now hold the NEW version and the "
                "machine's edit is parked in `git stash list` (re-run "
                f"onboard_apply if it was an enrollment). · {out}")
        return False, (
            "PULLED, but the autostash pop CONFLICTED and left the tree "
            f"unmerged: {files}, and restoring them failed ({_h[:120]}). "
            "Anything reading those files will fail until `lucy git_recover`. "
            f"The local edit is in `git stash list`. · {out}")
    return ok, out


def _action_git_status(args: str) -> tuple[bool, str]:
    """Read-only: what is this runner's git state, and is anything blocking a
    pull? It never touches the working tree or the index — nothing is staged,
    reverted, or discarded. It does fetch remote-tracking refs (so "behind by
    N" is current) and write its own log.

    Exists because `update` fails with git's TAIL ("Please commit your changes
    or stash them before you merge"), and the file list git prints ABOVE that
    line is exactly what gets truncated out of the result cell. On 2026-07-21
    that left a blocked deploy with no way to see the cause from the laptop:
    there is no SSH, and every other action is fixed-purpose. Full output also
    goes to a log so `lucy logtail git-status` can read past the cell limit.
    """
    def _git(*a):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=30)
        return (p.stdout or p.stderr).strip()

    try:
        head = _git("log", "-1", "--format=%h %ad %s", "--date=short")
        branch = _git("rev-parse", "--abbrev-ref", "HEAD")
        dirty = _git("status", "--short")
        # What a pull would bring — names only, so the cell stays readable.
        _git("fetch", "origin", "--quiet")
        behind = _git("rev-list", "--count", "HEAD..origin/main")
        incoming = _git("diff", "--name-only", "HEAD", "origin/main")
    except Exception as e:  # noqa: BLE001
        return False, f"git_status failed: {type(e).__name__}: {str(e)[:120]}"

    inc = [l for l in incoming.splitlines() if l.strip()]
    mod = [l for l in dirty.splitlines() if l.strip()]
    # The blockers are the intersection: locally-modified files a pull would
    # also touch. That is precisely what makes `git pull --ff-only` abort.
    inc_set = {l.strip() for l in inc}
    blockers = [m for m in mod
                if m[3:].strip() in inc_set and not m.startswith("??")]
    # A HALF-MERGED file blocks EVERYTHING, overlap or not (2026-10-28): the
    # mini and Lucy 3 each had one `UU` file, `update` died at `checkout main`
    # with "resolve your current index first", and this said "nothing
    # blocking a pull" because the file wasn't in the incoming list.
    unmerged = [m for m in mod if m[:2] in ("UU", "AA", "DD", "AU", "UA",
                                             "DU", "UD")]

    lines = [f"branch {branch} · HEAD {head}",
             f"behind origin/main by {behind} commit(s)",
             f"locally modified: {len(mod)} · incoming files: {len(inc)}"]
    if unmerged:
        lines.append("⚠ HALF-MERGED — blocks every update and breaks anything "
                     "reading it; fix with `lucy git_recover`:")
        lines += [f"    {u}" for u in unmerged]
    if blockers:
        lines.append("⚠ BLOCKS THE PULL (modified AND incoming):")
        lines += [f"    {b}" for b in blockers]
    elif mod and not unmerged:
        lines.append("no pull blockers — local edits don't overlap incoming")
    lines.append("--- git status --short ---")
    lines += mod or ["(clean)"]
    lines.append("--- incoming files ---")
    lines += inc or ["(none)"]

    full = "\n".join(lines)
    try:
        log_dir = REPO_ROOT / "output" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "git-status.log").write_text(full, encoding="utf-8")
    except Exception:  # noqa: BLE001 — logging must never fail a read-only probe
        pass
    # Lead with the blockers: that is the answer the caller came for, and the
    # result cell truncates.
    head_lines = lines[:3] + ([l for l in lines if l.startswith(("⚠", "    "))]
                              or ["(nothing blocking a pull)"])
    return True, "\n".join(head_lines) + "\n· full: lucy logtail git-status"


def _action_git_diff(args: str) -> tuple[bool, str]:
    """Read-only: the CONTENT of this runner's uncommitted edits, to a log.

    `git_status` answers "which files are dirty"; it deliberately prints names
    only so the result cell stays readable. That is not enough when a machine is
    running code that exists NOWHERE ELSE — on 2026-07-29 the mini turned out to
    be the only copy of an 11th tracker org (#horizon-edge-sales), and the laptop
    could see that the file was modified but not what the edit said, so the fix
    would have had to be guessed at. Guessing at someone's channel config is how
    an office silently stops getting its report.

    Optional path argument scopes the diff (e.g. `lucy git_diff
    automations/tableau_screenshots/slack_post.py`); no argument diffs the whole
    working tree. Never touches the index or the working tree — no add, no
    stash, no checkout. Full output goes to output/logs/git-diff.log because a
    diff never fits a result cell; read it with `lucy logtail git-diff`.
    """
    def _git(*a):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=60)
        return (p.stdout or p.stderr).strip()

    # shlex so a path with spaces survives; a caller passing several paths still
    # works because they land as separate pathspec args.
    try:
        paths = shlex.split(args or "")
    except ValueError:
        paths = (args or "").split()
    spec = ["--", *paths] if paths else []
    try:
        stat = _git("diff", "--stat", *spec)
        body = _git("diff", *spec)
        untracked = _git("ls-files", "--others", "--exclude-standard", *paths)
    except Exception as e:  # noqa: BLE001
        return False, f"git_diff failed: {type(e).__name__}: {str(e)[:120]}"

    scope = " ".join(paths) if paths else "(whole working tree)"
    lines = [f"--- git diff {scope} ---", stat or "(no tracked edits)", "",
             body or "(empty diff)"]
    if untracked:
        lines += ["", "--- untracked (NOT in the diff above) ---", untracked]
    full = "\n".join(lines)
    try:
        log_dir = REPO_ROOT / "output" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "git-diff.log").write_text(full, encoding="utf-8")
    except Exception:  # noqa: BLE001 — logging must never fail a read-only probe
        pass
    n = len([l for l in body.splitlines() if l.startswith(("+", "-"))])
    return True, (f"{scope}: {n} changed line(s)\n{stat or '(no tracked edits)'}"
                  "\n· full: lucy logtail git-diff")


# Every runner, from the one roster (automations/shared/fleet.py).
from automations.shared import fleet as _fleet
_KNOWN_RUNNERS = _fleet.RUNNERS


def _action_set_machine_profile(args: str) -> tuple[bool, str]:
    """Write this runner's `.machine-profile` identity marker. Args: '<name>'.

    WHY (2026-08-28). Lucy 1 is the ORIGINAL mini and predates the marker:
    deploy/setup_lucy_machine.sh writes it, and only Lucy 2 and Lucy 3 were ever
    set up by that script. Nothing noticed for months because almost every reader
    — _machine_profile(), session_holder._this_machine() — defaults to "Lucy 1"
    when the marker is missing, so the box behaved correctly by luck.

    hub_identity.machine_name() deliberately does NOT: it falls back to the raw
    HOSTNAME, so a non-runner (Megan's laptop) is never mislabeled "Lucy 1". That
    is the right call, and it is why silent_job_watch.job_id_for_machine — which
    uses it — resolved Lucy 1's orchestrator heartbeat to the job id
    'orchestrator_heartbeat_alphaletes-mac-mini.local'. silent_job_watch rejected
    it as unknown, beat() swallowed the error by design, and Lucy 1's watchdog
    silently never stamped a beat while the watchdog itself ran perfectly. The
    marker is the fix; loosening machine_name()'s fallback would let the laptop
    stamp Lucy 1's row green, which is the exact failure this all exists to stop.

    NARROW ON PURPOSE. Only a known runner name is accepted, and an existing
    marker holding a DIFFERENT name is never overwritten — re-identifying a live
    machine would repoint its control tab and hand it another runner's queue.
    Re-writing the same name is a no-op, so this is safe to re-run.
    """
    name = (args or "").strip().strip("'\"").strip()
    if not name:
        return False, ("set_machine_profile needs '<name>' — one of: "
                       + ", ".join(_KNOWN_RUNNERS))
    match = next((r for r in _KNOWN_RUNNERS if r.lower() == name.lower()), None)
    if not match:
        return False, (f"'{name}' is not a known runner — expected one of: "
                       + ", ".join(_KNOWN_RUNNERS))
    existing = ""
    try:
        existing = _MACHINE_MARKER.read_text().strip()
    except Exception:  # noqa: BLE001 — absent is the normal case here
        pass
    if existing and existing.lower() != match.lower():
        return False, (f"refusing to overwrite: this machine is already marked "
                       f"'{existing}'. Re-identifying a runner would repoint its "
                       f"control tab — delete the marker by hand if that is "
                       f"really the intent.")
    if existing:
        return True, f".machine-profile already says '{existing}' — nothing to do"
    try:
        _MACHINE_MARKER.write_text(match + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write .machine-profile: {str(e).splitlines()[0][:120]}"
    # Prove it through the SAME resolver the heartbeat uses, not by re-reading the
    # file — the whole bug was that one caller resolved this differently.
    try:
        from automations.shared import hub_identity
        from automations.shared import silent_job_watch as _sjw
        seen = hub_identity.machine_name()
        slug = _sjw.job_id_for_machine("orchestrator_heartbeat")
        known = slug in _sjw.JOBS
        return True, (f".machine-profile written as '{match}' · machine_name() now "
                      f"resolves '{seen}' · heartbeat job id '{slug}' "
                      f"{'IS' if known else 'is NOT'} a known job")
    except Exception as e:  # noqa: BLE001
        return True, (f".machine-profile written as '{match}' (verify step failed: "
                      f"{type(e).__name__})")


def _action_icd_correct_sales(args: str) -> tuple[bool, str]:
    """Lower (or set) ONE rep's pinned sale count on the ICD relay row.

      icd_correct_sales <office> "<rep>" <METRIC>=<n> [YYYY-MM-DD]
      e.g. icd_correct_sales carlos-b2batt "Andrew De La Torre" NL=4

    WHY (Carlos 2026-10-27): SaraPlus glitched a rep to 8 NL and came back to
    4; the poster's ONLY-UP rule kept the 8 all day and every standings text
    repeated it. Only the box running the ICD poster can reach that workbook,
    so this is the way to fix it from anywhere. See icd_alerts/correct_sales.py."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if len(parts) < 3:
        return False, ('usage: icd_correct_sales <office> "<rep>" <METRIC>=<n> '
                       '[YYYY-MM-DD]  e.g. icd_correct_sales carlos-b2batt '
                       '"Andrew De La Torre" NL=4')
    office, rep, setting = parts[0], parts[1], parts[2]
    cmd = [sys.executable, "-m", "automations.icd_alerts.correct_sales",
           "--office", office, "--rep", rep, "--set", setting, "--send"]
    if len(parts) > 3:
        cmd += ["--day", parts[3]]
    return _run_cmd(cmd, timeout_s=300)


def _action_icd_board(args: str) -> tuple[bool, str]:
    """Post ONE office's knocks board right now, outside its field hours.

    WHY THIS EXISTS. The board only posts while that office's reps are out --
    a board at 7pm about a day that finished at 6:30 is a report on a finished
    day. That is right almost always, and wrong on the one evening an office
    has just been set up and wants to see the thing work before tomorrow
    morning (Roshan, 2026-09-16).

    ONLY THE BOX RUNNING THE POSTER CAN -- Lucy 1 since 2026-09-22 (it was
    Lucy 3 until the iMessage split; schedule_config.json's
    install_icd_alerts_poster_agent note is the record of where it lives). That
    box holds Lucy Reporting's Slack token, refuses SSH, and runs the ICD
    poster from a LaunchAgent rather than the orchestrator -- so there was no
    way to ask for this at all short of sitting at the machine.

    ONE OFFICE, NAMED. It will not run for everybody: forcing the fleet
    outside hours would put a board in front of every team at whatever hour
    somebody typed this.

    STILL REFUSES A STALE RELAY. --force overrides the clock, never the
    freshness check -- posting a board built on numbers from hours ago is the
    thing that made the guard necessary.
    """
    office = (args or "").strip().split()[0] if args else ""
    if not office:
        return False, ('name the office, e.g. `lucy icd_board roshan` -- it '
                       'posts one office, never the fleet')
    return _run_cmd([sys.executable, "-m",
                     "automations.icd_alerts.knocks_post",
                     "--office", office, "--force", "--send"],
                    timeout_s=600, log_name="icd_board-%s.log" % office)


def _action_purge_login_test_profile(args: str) -> tuple[bool, str]:
    """Delete the throwaway ownerville login-test profile from THIS runner.

    `tableau_patchright --ownerville-form-login` mints a scratch Chrome profile at
    automations/uploaded/.ov_login_test to test whether OV's Cloudflare auto-
    passes, and leaves it behind. On 2026-08-26 that leftover was the sole reason
    Lucy 1 reported "locally modified: 1" — 661 untracked profile files carrying a
    live OV login attempt, in a PUBLIC repo, one `git add .` from being published.
    Gitignored now, but the bytes still want clearing, and nothing else here can:
    git_stash skips untracked paths and git_recover deliberately runs no
    `git clean`.

    Scoped ON PURPOSE — the path is hardcoded and takes no argument, so this can
    never become a general remote `rm`. Safe: the flag rebuilds the profile on
    demand and no report reads it. Refuses while a patchright login test is
    running so it cannot delete the profile out from under one.
    """
    import shutil

    target = REPO_ROOT / "automations" / "uploaded" / ".ov_login_test"
    alive = subprocess.run(
        ["pgrep", "-f", "tableau_patchright"],
        capture_output=True, text=True).stdout.strip()
    if alive:
        return False, ("a tableau_patchright run is active (pid %s) — not "
                       "deleting the login-test profile under it"
                       % alive.replace("\n", ","))
    if not target.exists():
        return True, "no .ov_login_test profile present — nothing to purge"
    n = sum(1 for p in target.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
    try:
        shutil.rmtree(target)
    except Exception as e:  # noqa: BLE001
        return False, "purge failed: %s: %s" % (type(e).__name__, str(e)[:160])
    return True, ("removed %s (%d file(s), %.1f MB). Gitignored as of 2026-08-26, "
                  "so a re-test won't dirty the tree again."
                  % (target.name, n, size / 1_048_576))


def _action_git_stash(args: str) -> tuple[bool, str]:
    """Park uncommitted TRACKED changes so a blocked `update` can proceed.

    Recoverable by design — `git stash push`, never `checkout --` / `reset
    --hard`. The stash stays on the machine and `git stash pop` restores it, so
    this is safe to run remotely on someone else's work-in-progress. Untracked
    files are deliberately NOT stashed: they don't cause the "local changes
    would be overwritten by merge" abort, and sweeping up another session's new
    files is exactly the kind of surprise this queue should not create.

    Reports what it parked, so the audit row says whose work moved and where.
    """
    def _git(*a):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=60)
        return p.returncode == 0, (p.stdout or p.stderr).strip()

    ok, dirty = _git("status", "--short")
    tracked = [l for l in dirty.splitlines()
               if l.strip() and not l.startswith("??")]
    if not tracked:
        return True, ("nothing to stash — no modified tracked files "
                      "(a blocked pull is NOT caused by untracked files)")
    label = (args or "").strip() or f"lucy git_stash {_now()}"
    ok, out = _git("stash", "push", "-m", label)
    if not ok:
        return False, f"stash failed: {out[:200]}"
    _, listing = _git("stash", "list")
    n = len([l for l in listing.splitlines() if l.strip()])
    return True, ("parked " + str(len(tracked)) + " file(s) as "
                  + repr(label) + f" (stash entries now: {n})\n"
                  + "\n".join("    " + t for t in tracked[:12])
                  + "\nrestore on the machine with: git stash pop")


def _action_git_recover(args: str) -> tuple[bool, str]:
    """LAST-RESORT remote recovery from a git CONFLICT that blocks every report.

    A pull that hits a merge conflict leaves `schedule_config.json` UNMERGED (UU)
    with `<<<<<<<` markers — no longer valid JSON, so every report that loads the
    schedule dies. `git_stash` can't touch unmerged paths and `update` refuses to
    run while unmerged, so nothing else here can clear it: THIS can. It force-
    resyncs the runner to origin/main:

        git merge/rebase --abort (if any) ; git fetch origin ; git reset --hard origin/main

    DESTRUCTIVE to UNCOMMITTED tracked edits (e.g. an onboard_apply not yet
    committed) — but those are reproducible (`lucy onboard_apply <kind> <key>`).
    Untracked files (browser profiles, extractor caches) are NOT touched — no
    `git clean`. After recovery: restart_poller if poller code changed, and re-run
    any pending onboard_apply to restore its Sheet-materialized entries.
    """
    def _git(*a, timeout=180):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout or p.stderr).strip()

    _git("merge", "--abort")     # ignore result — may not be mid-merge
    _git("rebase", "--abort")
    okf, outf = _git("fetch", "origin", "main")
    if not okf:
        return False, f"git_recover: fetch failed: {outf[:200]}"
    okr, outr = _git("reset", "--hard", "origin/main")
    if not okr:
        return False, f"git_recover: reset failed: {outr[:200]}"
    _, head = _git("log", "-1", "--format=%h %ad %s", "--date=short")
    return True, ("recovered — hard reset to origin/main.\n"
                  f"HEAD now: {head}\n"
                  "Uncommitted tracked edits were discarded (re-run onboard_apply "
                  "to restore). restart_poller if poller code changed.")


# The trailer `git cherry-pick -x` writes into the commit body. It names the
# ORIGINAL commit, which is what lets `update` prove a local-only commit is a
# duplicate of something already upstream rather than real work.
_CHERRY_PICKED_FROM = re.compile(
    r"cherry picked from commit ([0-9a-f]{7,40})", re.I)


def _local_only_upstream_duplicates(git) -> tuple[bool, list[str], str]:
    """Are ALL of this runner's local-only commits just cherry-picks of commits
    that are already on origin/main?

    `git` is a callable taking git args and returning (ok, output) — passed in so
    both callers share one subprocess style and tests can drive it directly.

    Returns (all_are_duplicates, local_only_shas, human_detail). With no
    local-only commits it returns (True, [], "") — the normal case, where the
    caller should change nothing.

    This is the question `update` has to answer before it can safely reset a
    diverged runner: a duplicate is throwaway (the pull is about to deliver the
    same content properly), while anything else is somebody's work and must not
    be discarded by a routine deploy.
    """
    ok, out = git("rev-list", "origin/main..HEAD")
    if not ok:
        return False, [], "couldn't list local-only commits"
    local = [s for s in out.split() if s.strip()]
    if not local:
        return True, [], ""
    not_dupes = []
    for sha in local:
        _, body = git("log", "-1", "--format=%B", sha)
        m = _CHERRY_PICKED_FROM.search(body or "")
        if not m:
            _, subj = git("log", "-1", "--format=%h %s", sha)
            not_dupes.append(subj or sha[:9])
            continue
        # The trailer is only a CLAIM — verify the original really is upstream.
        upstream, _ = git("merge-base", "--is-ancestor", m.group(1), "origin/main")
        if not upstream:
            _, subj = git("log", "-1", "--format=%h %s", sha)
            not_dupes.append(f"{subj or sha[:9]} (claims {m.group(1)[:9]}, not on main)")
    if not_dupes:
        return False, local, "; ".join(not_dupes[:5])
    return True, local, ""


def _action_cherry_pick(args: str) -> tuple[bool, str]:
    """Put ONE already-upstream commit onto this runner without pulling the rest.

    THE GAP THIS FILLS (2026-08-31). A 3am false-alarm page was fixed in 72d266b
    at 08:09, but the runners were 20 commits behind on other sessions' in-flight
    work — so `update` meant shipping all of that mid-day just to get the one
    fix. The only alternative was SSH, and Lucy 3 refuses SSH (Remote Login is
    off), so for that machine there was no route at all.

    THE COMMIT MUST ALREADY BE ON origin/main, and that is the entire safety
    story. A cherry-pick puts this runner AHEAD of main on a commit main does not
    have — divergence — and `git pull --ff-only` refuses to fast-forward across
    it. A runner that silently stops accepting deploys is exactly how Lucy 2 got
    stranded on 2026-07-15. Requiring the commit to be upstream already makes the
    divergence temporary and throwaway: the same content arrives for real on the
    next pull, so `update` can reconcile by resetting to origin/main and lose
    nothing (see _local_only_upstream_duplicates). Picking a laptop-local commit
    would strand the runner, so it is REFUSED rather than warned about.

    Conflicts are aborted, never left in the tree. An unmerged file is not valid
    JSON/Python, and a half-applied schedule_config.json takes out the whole 4am
    batch — the landmine _action_update already documents.

    Args: one or more commit shas. `lucy cherry_pick 72d266b`
    """
    shas = [s for s in (args or "").replace(",", " ").split() if s.strip()]
    if not shas:
        return False, ("cherry_pick needs at least one commit sha, "
                       "e.g. `lucy cherry_pick 72d266b`")

    def _git(*a, timeout=120):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout or p.stderr).strip()

    ok_b, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if not ok_b or branch != "main":
        return False, (f"refusing — this runner is on {branch!r}, not main. "
                       "Production runners stay on main; fix the checkout first.")

    _, dirty = _git("status", "--short")
    blocked = [l for l in dirty.splitlines()
               if l.strip() and not l.startswith("??")]
    if blocked:
        # Split off the XY status field rather than slicing a fixed 3 chars:
        # _git strips the whole output, which eats the leading space of the
        # FIRST line of `git status --short`, so a fixed slice silently ate a
        # character of the first filename ("eploy/captainship_review.sh" on
        # Lucy 3, 2026-08-31). A path you cannot copy is not a useful refusal.
        return False, ("refusing — uncommitted tracked edits would be swept into "
                       "the pick: "
                       + ", ".join(l.strip().split(None, 1)[-1] for l in blocked[:6])
                       + ". Park them with `lucy git_stash` first.")

    ok_f, out_f = _git("fetch", "origin", "main")
    if not ok_f:
        return False, f"fetch failed: {out_f[:200]}"

    picks, already, refused = [], [], []
    for s in shas:
        ok_r, full = _git("rev-parse", "--verify", f"{s}^{{commit}}")
        if not ok_r:
            refused.append(f"{s} (no such commit on this runner)")
            continue
        upstream, _ = _git("merge-base", "--is-ancestor", full, "origin/main")
        if not upstream:
            refused.append(f"{s} (not on origin/main — push it first)")
            continue
        have, _ = _git("merge-base", "--is-ancestor", full, "HEAD")
        if have:
            already.append(s)
            continue
        picks.append(full)

    if refused:
        return False, ("refusing — " + "; ".join(refused) + ". Only a commit "
                       "already on origin/main can be picked: anything else "
                       "leaves this runner diverged and it stops taking deploys.")
    if not picks:
        return True, f"nothing to do — already on this runner: {', '.join(already)}"

    # -x records "(cherry picked from commit …)", which is both the audit trail
    # and how `update` later proves these commits are safe to reset away.
    ok_c, out_c = _git("cherry-pick", "-x", *picks, timeout=300)
    if not ok_c:
        _git("cherry-pick", "--abort")
        return False, ("cherry-pick FAILED and was aborted — the tree is clean "
                       f"and unchanged, nothing was applied: {out_c[:200]}")

    _, head = _git("log", "-1", "--format=%h %s")
    _, files = _git("diff", "--name-only", f"HEAD~{len(picks)}", "HEAD")
    changed = [f for f in files.splitlines() if f.strip()]
    skipped = f" (already here, skipped: {', '.join(already)})" if already else ""
    more = f" (+{len(changed) - 8} more)" if len(changed) > 8 else ""
    return True, (
        f"picked {len(picks)} commit(s) onto main{skipped}\n"
        f"HEAD now: {head}\n"
        f"changed: {', '.join(changed[:8])}{more}\n"
        "This runner is AHEAD of origin/main until the next `update`, which "
        "resets to origin/main and takes the same change properly. "
        "restart_poller if poller code changed.")


def _action_set_payroll_webapp(args: str) -> tuple[bool, str]:
    """Install/refresh the payroll headless-refresh Web App URL (runbook §1)
    into vantura-payroll-webapp.json at the repo root (gitignored), so the
    Wednesday vantura_payroll run can trigger the board's Commission rebuild
    itself instead of skipping it. Args = the script.google.com …/exec URL.
    Verifies with a live no-op GET before writing. The URL transits the
    control Sheet's Args cell — redact after 'done'."""
    url = (args or "").strip()
    if not (url.startswith("https://script.google.com/macros/s/")
            and url.endswith("/exec")):
        return False, "set_payroll_webapp needs the script.google.com …/exec URL as Args"
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=60) as r:  # follows redirects
            body = r.read(300).decode("utf-8", "replace")
        if '"ok"' not in body:
            return False, f"URL responded without the expected JSON: {body[:80]}"
    except Exception as e:  # noqa: BLE001 — report, don't crash the poller
        return False, f"URL check failed: {type(e).__name__}: {e}"
    (REPO_ROOT / "vantura-payroll-webapp.json").write_text(
        json.dumps({"webapp_url": url}) + "\n")
    return True, "payroll web-app URL installed + verified (no-op GET ok)"


def _action_set_meta_token(args: str) -> tuple[bool, str]:
    """Install/refresh the Meta (Facebook + Instagram) page access token in the
    mini's ~/.config/brand-audit/keys.json, so the noon brand-audit Social
    section can pull IG data with no human at the mini. The token is passed as
    the Args (a never-expiring system-user token, starts with 'EAA'). Backs up
    keys.json first, rewrites ONLY facebook_page_token (every other key is left
    untouched), then verifies against the IG account already on file and reports
    the follower count as proof. NEVER echoes the token back into the result.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell after this shows 'done' (the queuer does this from the laptop)."""
    token = (args or "").strip()
    if not token.startswith("EAA"):
        return False, "set_meta_token needs a Meta token (starts with 'EAA') as the Args"
    import json
    import shutil
    keys_path = Path.home() / ".config" / "brand-audit" / "keys.json"
    if not keys_path.exists():
        return False, f"keys.json not found at {keys_path} — seed the base keys first"
    try:
        data = json.loads(keys_path.read_text())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read keys.json: {str(e).splitlines()[0][:120]}"
    # back up before touching a credential file (never clobber blindly)
    stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
    try:
        shutil.copy2(keys_path, keys_path.parent / f"keys.json.bak.{stamp}")
    except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
        pass
    data["facebook_page_token"] = token
    try:
        keys_path.write_text(json.dumps(data, indent=2))
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write keys.json: {str(e).splitlines()[0][:120]}"
    # verify against the IG business account already on file — proof it works,
    # surfaced in `lucy status`. Best-effort: a verify hiccup doesn't undo a
    # write (the old token was dead anyway), it's just reported.
    ig = data.get("ig_business_account_id")
    if not ig:
        return True, "facebook_page_token written (no ig_business_account_id to verify against)"
    try:
        import requests
        r = requests.get(f"https://graph.facebook.com/v23.0/{ig}",
                         params={"access_token": token,
                                 "fields": "followers_count,username"},
                         timeout=20).json()
    except Exception as e:  # noqa: BLE001
        return True, f"token written; verify call errored: {str(e).splitlines()[0][:100]}"
    if "error" in r:
        return False, ("token written but IG check FAILED: "
                       + str(r["error"].get("message", ""))[:140])
    return True, (f"token installed + verified: @{r.get('username')} "
                  f"{r.get('followers_count')} followers")


def _action_set_cloudflare_token(args: str) -> tuple[bool, str]:
    """Install Lucy's Cloudflare API token (Megan 2026-11-12) in
    ~/.config/brand-audit/keys.json as cloudflare_api_token: office websites
    are hosted on Cloudflare Pages and Lucy sets each office's domain records
    (site + Google Workspace mail). Verifies it with Cloudflare before saving;
    never echoes it. Args are auto-redacted (SECRET_ACTIONS)."""
    token = (args or "").strip()
    if not token or " " in token:
        return False, "set_cloudflare_token needs the Cloudflare API token as the Args"
    import json
    import shutil
    try:
        import requests
        r = requests.get("https://api.cloudflare.com/client/v4/user/tokens/verify",
                         headers={"Authorization": f"Bearer {token}"}, timeout=20).json()
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't reach Cloudflare: {str(e).splitlines()[0][:100]}"
    if not r.get("success") or (r.get("result") or {}).get("status") != "active":
        return False, "Cloudflare says that token isn't active -- nothing saved"
    keys_path = Path.home() / ".config" / "brand-audit" / "keys.json"
    try:
        data = json.loads(keys_path.read_text()) if keys_path.exists() else {}
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read keys.json: {str(e).splitlines()[0][:120]}"
    if keys_path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(keys_path, keys_path.parent / f"keys.json.bak.{stamp}")
        except Exception:  # noqa: BLE001
            pass
    data["cloudflare_api_token"] = token
    keys_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        keys_path.write_text(json.dumps(data, indent=2))
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write keys.json: {str(e).splitlines()[0][:120]}"
    return True, "Cloudflare token verified (active) + installed"


def _action_set_slack_token(args: str) -> tuple[bool, str]:
    """Install/refresh the 'Lucy' Slack BOT token on THIS machine so reports that
    DM/post as Lucy run unattended here (e.g. carlos_captainship_bonus DMing the
    PDF to Carlos + Maud from Lucy 2 — the first Slack-posting report on that
    runner). Token is passed as the Args (a bot token, starts 'xoxb-') and written
    to ~/.config/recruiting-report/slack-bot-token — the path slack_metrics_post
    reads. Backs up any existing token first, verifies with auth_test (reading the
    file we just wrote, exactly as the reports will), and NEVER echoes the token
    back into the result.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell after this shows 'done' (the queuer does this from the laptop)."""
    import shutil
    token = (args or "").strip()
    if not token.startswith("xoxb-"):
        return False, "set_slack_token needs a Slack BOT token (starts with 'xoxb-') as the Args"
    path = Path.home() / ".config" / "recruiting-report" / "slack-bot-token"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"slack-bot-token.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(token, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify by reading the file back through the SAME client the reports use —
    # proof it works, surfaced in `lucy status`. Never echo the token itself.
    try:
        from automations.shared import slack_metrics_post as smp
        who = smp._bot_client().auth_test()
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but auth_test errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if not who.get("ok"):
        return False, f"token written but auth_test not ok: {str(who)[:120]}"
    return True, (f"Lucy Slack token installed + verified: authed as "
                  f"{who.get('user')} ({who.get('user_id')}) in team {who.get('team')}")


def _action_set_slack_user_token(args: str) -> tuple[bool, str]:
    """Install/refresh the 'Lucy' Slack USER token (xoxp-) on THIS machine.

    Distinct from set_slack_token, which installs the BOT token (xoxb-) at
    slack-bot-token. Channel/thread posts made AS Lucy go through
    slack_metrics_post._client(), which reads the USER token from
    ~/.config/recruiting-report/slack-user-token — so a runner without this file
    renders fine and then dies the moment it uploads (that's exactly how the
    sales-boards --dm test failed on Lucy 2, 2026-07-18).

    Being signed into the Slack desktop app as Lucy does NOT create this file;
    it's an API token, not an app session.

    Backs up any existing token, verifies by reading the file back through the
    same client the reports use, and NEVER echoes the token into the result.

    Note: the token transits the control Sheet's Args cell to get here — clear
    that cell once this shows 'done'."""
    import shutil
    token = (args or "").lstrip("﻿").strip()
    # Accept whatever Slack accepts — 2026-08-21's lesson: the fleet's
    # PRODUCTION posting file on Lucy 1 is xoxb-prefixed yet auth_tests as
    # lucy_reporting with full posting scopes, and three rounds of prefix
    # guessing rejected it. The auth_test below is the only real gate; its
    # result names the authed account so a wrong identity is VISIBLE.
    if not token.startswith("xox"):
        return False, ("set_slack_user_token needs a Slack token "
                       "('xox…') as the Args")
    path = Path.home() / ".config" / "recruiting-report" / "slack-user-token"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"slack-user-token.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(token, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    try:
        from automations.shared import slack_metrics_post as smp
        who = smp._client().auth_test()
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but auth_test errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if not who.get("ok"):
        return False, f"token written but auth_test not ok: {str(who)[:120]}"
    return True, (f"Lucy Slack USER token installed + verified: authed as "
                  f"{who.get('user')} ({who.get('user_id')}) in team {who.get('team')}")


def _action_push_slack_tokens(args: str) -> tuple[bool, str]:
    """Copy THIS machine's Slack tokens to another runner, zero-touch.

    Reads ~/.config/recruiting-report/slack-user-token + slack-bot-token and
    enqueues set_slack_user_token / set_slack_token rows on the TARGET
    machine's tab. The secrets ride the queue's Args cell exactly like a
    hand-pasted set_slack_token — both landing actions are in SECRET_ACTIONS,
    so the poller blanks the cell when the row finishes.

    Why (2026-08-21): provisioning Lucy 3 needed Lucy 1's tokens and every
    path required a human screen-share to read a token file. One installed
    token should feed the fleet — same idea as --appstream-push-fleet.

    Args: the target machine name, e.g. 'Lucy 3'."""
    # The CLI passthrough shlex-quotes args with spaces ('Lucy 3' arrives
    # WITH literal quotes) — strip them or the target tab lookup goes loose.
    target = (args or "").strip().strip("'\"").strip()
    if not target:
        return False, ("push_slack_tokens needs the target machine name as "
                       "Args, e.g. 'Lucy 3'")
    if target.lower() == _this_box().strip().lower():
        return False, "target is THIS machine — nothing to push"
    base = Path.home() / ".config" / "recruiting-report"
    pushed, skipped = [], []
    for fname, action, prefixes in (
            # Don't enumerate Slack's token formats (classic xoxp-, rotated
            # xoxe.xoxp-, and whatever ships next) — 2026-08-21 the push
            # rejected Lucy 1's REAL working token twice by guessing
            # prefixes. Anything 'xox…' goes; the LANDING action verifies
            # with a live auth_test, which is the test that matters.
            ("slack-user-token", "set_slack_user_token", ("xox",)),
            ("slack-bot-token", "set_slack_token", ("xoxb-", "xoxe.xoxb-"))):
        p = base / fname
        try:
            # utf-8-sig: Windows-written token files carry a BOM that
            # production's _load_token strips — a raw read pushed
            # '﻿xoxp-…' and the target rejected it (2026-08-21).
            token = p.read_text(encoding="utf-8-sig").lstrip("﻿").strip()
        except Exception:  # noqa: BLE001 — missing file just isn't pushed
            continue
        if not token:
            continue
        if not token.startswith(prefixes):
            skipped.append(f"{fname} (doesn't look like a "
                           f"{'/'.join(prefixes)}… token)")
            continue
        enqueue(action, token, by=f"push from {_machine_profile()}",
                machine=target, auto=True)
        pushed.append(fname)
    if not pushed:
        return False, ("nothing pushed — " + ("; ".join(skipped) if skipped
                       else "no Slack token files on this machine"))
    note = f" (skipped: {'; '.join(skipped)})" if skipped else ""
    return True, (f"queued {', '.join(pushed)} onto '{target}' — the target "
                  f"verifies each with auth_test; Args blank on landing{note}")


# Credential FILES the fleet can push machine-to-machine. Whitelisted key ->
# path, so a pushed secret can only ever land at a known location (same
# principle as set_office_slack_token's registered filenames). Extend here as
# new cred files earn fleet distribution.
def _creds_cache_bust() -> None:
    """Drop shared.creds' per-process cache after this action rewrote one of the
    credential files it reads. The poller is long-lived, so without this every
    installer's own verify step re-reads the copy loaded at boot."""
    try:
        from automations.shared import creds as _creds
        _creds.reload()
    except Exception:  # noqa: BLE001 — a cache bust must never fail an install
        pass


_CRED_FILES = {
    # The headshot bot's admin key for the LucyEco relay (Script Property
    # LUCY_ADMIN_KEY on the 'Lucy Ecosystem' Apps Script). Lucy 3 queues
    # headshots for office computers and reads their answers with it
    # (automations/headshots/eco.py, 2026-10-26). Outside the repo -- the repo
    # is public.
    "headshots-relay-admin-key":
        lambda: Path.home() / ".config" / "headshots" / "relay-admin-key",
    "gmail-app-password":
        lambda: Path.home() / ".config" / "recruiting-report" / "gmail-app-password",
    "gmail-app-password-raffi127":
        lambda: Path.home() / ".config" / "recruiting-report" / "gmail-app-password-raffi127",
    # alphaletegp@gmail.com's Gmail app password. SaraPlus mails the NDS
    # dealer's new-browser passcode to that inbox, so the NDS Sales Board fill
    # on Lucy 2 reads the code there when this file is present
    # (vantura_nds_sara.config.code_inbox, 2026-10-24) instead of waiting on
    # the alphaletegp -> alphaletereporting forward. Lives in ~/.config,
    # outside the repo, so `lucy update` never carries it.
    "gmail-app-password-alphaletegp":
        lambda: Path.home() / ".config" / "recruiting-report" / "gmail-app-password-alphaletegp",
    # carloshidalgo349@gmail.com's Gmail app password (the inbox manager on the
    # mini already uses it). On Lucy 2 nds_metrics.double_tier reads Sean
    # Balderrama's "Double Tier Bonus - <date>" emails from it every morning
    # (Carlos 2026-11-06: "Double tiers you can see off of my email"). Outside
    # the repo; moved with push_cred_file, never pasted.
    "gmail-app-password-carloshidalgo349":
        lambda: Path.home() / ".config" / "recruiting-report" / "gmail-app-password-carloshidalgo349",
    "ownerville-creds":
        lambda: REPO_ROOT / "ownerville-creds.json",
    # ONLY the Charter OpenDoor login out of that same file (see
    # _CRED_PUSH_FIELDS): Lucy 1 draws Raf's combined knocks board and needs
    # it, and pushing the whole file would replace her own OwnerVille login.
    "spectrum-creds":
        lambda: REPO_ROOT / "ownerville-creds.json",
    # SaraPlus portal login for the Alphalete Sales Board sweep
    # (alphalete_sales_board.config.creds). Its own account, not one of the
    # per-machine Google/ownerville identities -- so the ONLY thing that keeps
    # the sweep off another runner is the iMessage groups, and this key is what
    # moves the login to whichever box ends up holding it. Gitignored (the repo
    # is PUBLIC), so `lucy update` will never carry it.
    "saraplus-creds":
        lambda: Path.home() / ".config" / "recruiting-report" / "saraplus-creds.json",
    # Credico ARC login (arc.credico.com) for the Wednesday Spectrum pull onto
    # Raf's RH commission sheet (commission_sheet.set_credico_login, Maud
    # 2026-12-02). The site's sign-in lasts 14 days, so the job signs itself
    # in. Outside the repo; moved with push_cred_file, never pasted.
    "credico-creds":
        lambda: Path.home() / ".config" / "recruiting-report" / "credico-creds.json",
    # The NDS dealer's SaraPlus login (alphaletegp -- Carlos 2026-10-22: the
    # crew's NDS orders live on this dealer now; nds_metrics pulls it on
    # Lucy 2). Its own file + Chrome profile, never the b2b or Raf dealers'.
    "saraplus-creds-nds":
        lambda: Path.home() / ".config" / "recruiting-report" / "saraplus-creds-nds.json",
    # The NDS SaraPlus login the NDS SALES BOARD FILL reads DIRECTLY on Lucy 2
    # (vantura_nds_sara.config -- its second source when Carlos's office mini
    # has not relayed as an nds enrolment, 2026-10-23). Written and pushed by
    # `python -m automations.vantura_nds_sara.set_credentials --push "Lucy 2"`.
    # Its OWN key, deliberately: not saraplus-creds (alphaletemarketing), not
    # saraplus-creds-b2b (rc_contact_sync), not saraplus-creds-nds above
    # (nds_metrics' order-history pull) -- one key per account AND per reader,
    # so a rotation on one never hands another report the wrong dealer. Whole
    # file, two keys, never merged (like saraplus-creds-b2b). Lives in
    # ~/.config, outside the repo, so `lucy update` never carries it. The
    # receiving set_cred_file checks THIS dict, so a runner accepts the key
    # only once it runs this code.
    "saraplus-nds-creds":
        lambda: Path.home() / ".config" / "recruiting-report" / "saraplus-nds-creds.json",
    # Fathom API key(s) -- one per Zoom account that records 1st rounds -- for
    # the 1st Round Scorecards post (first_round_scorecards.fathom). Lives in
    # ~/.config, outside the repo, so `lucy update` never carries it.
    # ONLY the Claude API key out of the brand-audit keys.json (Eve 2026-10-05:
    # the captainship auto-send's visual check runs on Lucy 3, which has its own
    # keys.json for brand_audit but no anthropic key). Same file as brand_audit
    # uses; push sends just _CRED_PUSH_FIELDS and set MERGES, so Lucy 3's other
    # keys are left alone.
    "brand-audit-anthropic":
        lambda: Path.home() / ".config" / "brand-audit" / "keys.json",
    "fathom-creds":
        lambda: Path.home() / ".config" / "recruiting-report" / "fathom-creds.json",
    # alphaletereporting's FULL-drive token (first_round_scorecards.drive_auth):
    # the audit docs go in Rafael's folder, which the drive.file token can't see.
    "drive-full-reporting-token":
        lambda: Path.home() / ".config" / "recruiting-report" / "drive-full-reporting-token.json",
    # CARLOS's SaraPlus login, for the B2B Customer Contacts report on Lucy 2
    # (rc_contact_sync.config.creds). Deliberately NOT the key above: that one
    # is alphaletemarketing@gmail.com, a different dealer whose Detail Reports
    # return rows -- just not the B2B rows this report is for (Megan
    # 2026-09-02: "ONLY using Carlos' sara plus login"). One key per account,
    # so a rotation on one can never hand the other report the wrong orders.
    # Lives in ~/.config, outside the repo, so `lucy update` never carries it.
    "saraplus-creds-b2b":
        lambda: Path.home() / ".config" / "recruiting-report" / "saraplus-creds-b2b.json",
    # RingCentral app + JWT for CARLOS's B2B account, minted on TAYLOR's login
    # (rc_contact_sync.config.rc_creds). NOT the app baked into
    # automations/rc_autoread/run.py -- that one belongs to the other
    # RingCentral account in this business (Dylan/HR, main +1 207-464-7960),
    # where Taylor has no extension at all. Lives in ~/.config, outside the
    # repo, so `lucy update` never carries it.
    "ringcentral-b2b-creds":
        lambda: Path.home() / ".config" / "recruiting-report" / "ringcentral-b2b-creds.json",
    # Blue Ink private API key + envelope template id. The SEND itself goes
    # through the web app, but the pre-send dedupe (blueink_docs.recent) reads
    # Blue Ink's own bundle history over the API and needs this key. Lucy 2 --
    # the machine whose Monday 7:30 agent sends -- had no copy, so the first
    # run after the dedupe check landed exited 2 (2026-08-24). Gitignored by
    # the *-creds.json rule, so `lucy update` will never carry it.
    "blueink-creds":
        lambda: REPO_ROOT / "blueink-creds.json",
    # The Blue Ink browser SESSION, so a re-seed doesn't need somebody stood at
    # Lucy 2. A fresh login still can't be automated -- the account is Google
    # SSO with 2FA and nothing here types a password -- but once a human has
    # signed in ANYWHERE, that session can be shipped to the runner.
    #
    # Weigh this before using it: the file is a live auth session for an account
    # that sends legally-binding documents, and push_cred_file puts it through
    # the Mini Control sheet for the couple of minutes before set_cred_file
    # blanks the cell. Same channel the team already uses for ownerville-creds.
    #
    # It also cuts against [[feedback_machines_never_depend_on_each_other]] --
    # each Lucy is supposed to mint its own. This is a one-time HEAL, not a
    # runtime dependency, and the alternative is a stale sheet until someone
    # walks to the machine.
    "blueink-session":
        lambda: REPO_ROOT / "automations" / "blueink_docs"
                / ".blueink_storage_state.json",
    # Cross-workspace Slack bot tokens (office_metrics.offices.CROSS_WS_TOKEN_FILES).
    # push_slack_tokens moves only the MAIN workspace pair, so an office whose
    # channel lives in another Slack (trang -> FRESH SUCCESS) was silently left
    # behind on every new machine: Lucy 3 posted the 8/23 trackers to all 15 orgs
    # except trang's, which failed 'channel unreadable' on both runs. Add a key
    # here whenever CROSS_WS_TOKEN_FILES gains one, or the next machine repeats it.
    "slack-token-freshsuccess":
        lambda: Path.home() / ".config" / "recruiting-report" / "slack-token-freshsuccess",
    # AO workspace READ token (user xoxp-, app 'AO Cleanup') for the monthly
    # AO Slack channel cleanup (ao_cleanup.slack_read.TOKEN_PATH). Born on
    # Eve's Windows; the job is scheduled on Lucy 1, which never had it, so
    # the first scheduled run (2026-10-01) died exit 2 on NoReadToken.
    "slack-read-token":
        lambda: Path.home() / ".config" / "recruiting-report" / "slack-read-token",
    # raffi127's FULL-Drive token for Raf's commission sheets
    # (commission_sheet.drive_auth.DRIVE_TOKEN_PATH, Maud 2026-11-24). The
    # Wednesday drop + 30-min rep-tab refresh run on Lucy 1, but the consent
    # needs a browser sign-in, so it's minted on Maud's Mac and pushed here.
    # Its own file -- never oauth-token.json (that would re-scope every report).
    "drive-full-token":
        lambda: Path.home() / ".config" / "recruiting-report" / "drive-full-token.json",
    # Leader phone overlay for the New-Start texts (personal numbers — never
    # in git; the repo is PUBLIC). Filled on the laptop from
    # alphaletereception@'s Google Contacts (new_start_followup.contacts_google
    # --write), then pushed to Lucy 1, the machine whose Messages sends.
    "new-start-leader-phones":
        lambda: Path.home() / ".config" / "recruiting-report" / "new-start-leader-phones.json",
    # The six numbers in every Upline Chat (Raf, Bas, JD, Al, Alisson,
    # Tiffani -- upline_chat.config.PHONES_PATH). Personal numbers, so never
    # in git; written on the laptop from Megan's screenshots (2026-12-05) and
    # pushed to Lucy 1, the only machine that sends them.
    "upline-chat-phones":
        lambda: Path.home() / ".config" / "recruiting-report" / "upline-chat-phones.json",
    # Drive token (alphaletereporting, drive.file scope) that BOTH review gates
    # upload their approval PDF with. It was born on Lucy 1 for
    # fiber_activations and stayed there; when captainship_drafts +
    # captainship_drafts_review moved to Lucy 3 on 2026-08-25 the code followed
    # and the token did not, so 8/26's post died on
    # `RuntimeError: No Drive token at /Users/lucy3/...` AFTER printing a
    # perfectly good 21 MB PDF. drive.file only reaches files this app created,
    # so a second machine holding it widens nothing.
    "drive-token":
        lambda: Path.home() / ".config" / "recruiting-report" / "drive-token.json",
    # --- Slack / Skool email (slack_skool_email) ---------------------------
    # Three files, all born on the LAPTOP because each needs a human at a
    # browser once, and all needed on Lucy 1, where the Monday 8am agent runs.
    #
    # The Slack session is the interesting one: it is what lets the run READ
    # the current invite link out of Slack every Monday instead of somebody
    # pasting it. Slack caps invite links at 30 days with no API, so fetching
    # is the only way this report is ever hands-off -- and the fetch needs a
    # signed-in session on the machine that sends. Seeding it means signing in
    # by hand, so it is seeded wherever Megan happens to be and pushed here.
    # Gitignored (live session cookies, PUBLIC repo), so `lucy update` will
    # never carry it.
    "slack-skool-session":
        lambda: REPO_ROOT / "automations" / "slack_skool_email"
                / ".slack_storage_state.json",
    # The Skool join link (stable) and an optional manual Slack-link override
    # for a week when Slack changes its markup.
    "slack-skool-creds":
        lambda: REPO_ROOT / "slack-skool-creds.json",
    # User token (xoxp) of the plain "Lucy" Slack account (U0BCFGCR5PV) — the
    # Lucy reps see in Slack's share sheet, unlike Lucy Reporting (an app, and
    # the share sheet hides app chats). Lucy 1's lucy_audit_intake reads the
    # Voice Memos reps share to her (automations/audit_bot/lucy_intake.py).
    "slack-lucy-inbox-token":
        lambda: Path.home() / ".config" / "recruiting-report" / "slack-lucy-inbox-token",
    # Reception's OWN Gmail token -- a 4th Google identity. Gmail sends from
    # whichever mailbox authorized the token, and this email must come from
    # reception, the address new starts already reply to. Authorized on a
    # machine with a browser, then pushed to the sender.
    "gmail-token-alphaletereception":
        lambda: Path.home() / ".config" / "recruiting-report"
                / "gmail-token-alphaletereception.json",
    # READ-ONLY Google Contacts for alphaletereception@, the account that holds
    # every leader's number. Needed on the machine that TEXTS, not just the one
    # that authorizes: when New-Start learns a leader mid-week from a hand-tag,
    # it looks their number up here before asking humans for it in Slack
    # (2026-08-30 — Kenneth Guzman was asked about while his number sat in
    # Contacts). Authorize on a machine with a browser
    # (new_start_followup.contacts_google --auth), then push.
    "contacts-token-alphaletereception":
        lambda: Path.home() / ".config" / "recruiting-report"
                / "contacts-token-alphaletereception.json",
    # READ-WRITE Google Contacts for alphaletegp@, so Lucy 2 can ADD contacts
    # to that account's contact list. Authorized on the mini
    # (fiber_owners_distro.contacts_write --authorize --account
    # alphaletegp@gmail.com), then pushed to Lucy 2. An OAuth token, so it is
    # deliberately NOT in _CRED_FILES_MERGE — it has to land whole.
    "contacts-rw-token-alphaletegp":
        lambda: Path.home() / ".config" / "recruiting-report"
                / "contacts-rw-token-alphaletegp.json",
    # READ-WRITE Google Contacts for alphaletereception@, so Jiraiya can ADD
    # the applicants Raf DMs it (automations/applicant_contacts). Separate from
    # the read-only contacts-token-alphaletereception above, which New-Start
    # still uses. Authorized by someone signed in as reception
    # (fiber_owners_distro.contacts_write --authorize --account
    # alphaletereception@gmail.com), then pushed to the box running Jiraiya.
    "contacts-rw-token-alphaletereception":
        lambda: Path.home() / ".config" / "recruiting-report"
                / "contacts-rw-token-alphaletereception.json",
    # RingCentral send-creds for the cancel/disconnect feedback outreach
    # (automations/cancel_feedback). A dedicated JWT minted as the "Dylan
    # Twaddle" RC user (ext 108) that OWNS 214-845-6450, so sends go out
    # same-extension; the wrap-up auto-read JWT is the HR Department user and
    # cannot send from Dylan's number. Seeded on the laptop, pushed to the Lucy
    # that runs the feedback send. An OAuth-style JWT, so NOT in
    # _CRED_FILES_MERGE -- it has to land whole.
    "cancel-feedback-rc-creds":
        lambda: Path.home() / ".config" / "recruiting-report"
                / "cancel-feedback-rc-creds.json",
    # Raf's two Apex logins (user name + password ONLY, no 2-step) for the
    # Thursday admin-pay workbook (automations/raf_admin_pay, Maud 2026-12-01).
    # Made on Maud's Mac by raf_admin_pay.setup, pushed to the runner. One file
    # per account, whole (not merged). Never in the repo.
    "raf-apex-admins":
        lambda: Path.home() / ".config" / "recruiting-report" / "raf-apex-admins.json",
    "raf-apex-os":
        lambda: Path.home() / ".config" / "recruiting-report" / "raf-apex-os.json",
    # Maud's own Apex login (no 2-step) for ENTERING Raf's Thursday sales-rep
    # payroll (automations/raf_apex_payroll, Maud 2026-12-03). Same setup.
    "raf-apex-payroll":
        lambda: Path.home() / ".config" / "recruiting-report" / "raf-apex-payroll.json",
}

# Of those, the file-keys that are a BAG OF INDEPENDENT CREDENTIALS: one flat
# JSON object whose keys are separate logins that different machines each hold
# a different subset of. A push of one of these must MERGE, never replace.
#
# Why (2026-08-27): ownerville-creds.json holds four unrelated pairs —
# ownerville, appstream, doubleentry, saraplus. Lucy 2 pushed its own copy
# (ownerville + appstream only) onto Lucy 1 on 8/25; set_cred_file wrote the
# WHOLE file, so Lucy 1 silently lost doubleentry_username/password, and the
# next Thursday's Financial Report died on `Missing Double Entry credential`
# five steps into a run that had already downloaded the week's workbooks.
# Nothing warned: the push reported "installed (157 chars)" and went green.
# Megan had hand-cancelled the identical push two days earlier for exactly this
# reason (queue row 8/23 19:30) — a hazard you have to remember is one the code
# should be enforcing.
#
# NOT merged, on purpose:
#   * a plain-text token file (gmail-app-password, slack-token-freshsuccess) —
#     nothing to merge, the file IS the value;
#   * an OAuth token or a live browser session (drive-token,
#     gmail-token-alphaletereception, slack-skool-session) — one identity that
#     has to land whole, since half of a refreshed token is worse than none.
#
# new-start-leader-phones WAS excluded here ("merging would resurrect a leader
# deliberately removed on the laptop") — that reasoning is now WRONG, and the
# exclusion was the more dangerous half of the trade (2026-09-05). Lucy 1 is
# where that overlay is WRITTEN, not just read: the Saturday sweep looks a
# missing leader up in reception's Google Contacts and calls
# roster.save_phones() ON LUCY 1 (number_requests._fill_from_contacts). So the
# laptop's copy is behind by construction — it was 44 numbers, last written
# 8/30, while Lucy 1 had gained more — and a wholesale push silently ate every
# number the sweep had filled in. That is the same failure as the doubleentry
# one above, with the same green "installed (N chars)".
#
# Removal still works, via a TOMBSTONE instead of a deleted key: set the
# leader's value to "" on the laptop and push. The merge (incoming wins) drives
# Lucy 1's entry to "", and roster.load_phones() drops falsy values, so they
# read as having no number. A DELETED key is the one thing merge can't carry —
# so don't delete, blank it.
_CRED_FILES_MERGE = {
    "ownerville-creds",
    "spectrum-creds",
    "blueink-creds",
    "saraplus-creds",
    "slack-skool-creds",
    "new-start-leader-phones",
    "upline-chat-phones",
    "brand-audit-anthropic",
}

# Keys pushed for a file-key that shares a file with other secrets: push_cred_file
# sends ONLY these fields, never the whole file.
_CRED_PUSH_FIELDS = {
    # + the plan-credit keys (Megan, 2026-12-18): tried before the main key,
    # see automations/brand_audit/anthropic_credit.py.
    "brand-audit-anthropic": ("anthropic_api_key", "anthropic_credit_keys"),
    "spectrum-creds": ("spectrum_username", "spectrum_password"),
}


def _cred_file_for(key: str):
    """The whitelisted path for a cred-file key, or None. Besides the fixed
    table, any `contacts-rw-token-<account>` key is accepted (2026-10-31):
    one Google Contacts token per new owner's reception Gmail
    (fiber_owners_distro.contacts_write.token_path), read by
    second_round_contacts on Lucy 1."""
    if key in _CRED_FILES:
        return _CRED_FILES[key]()
    import re as _re
    if _re.fullmatch(r"contacts-rw-token-[a-z0-9_]{1,64}", key):
        return Path.home() / ".config" / "recruiting-report" / f"{key}.json"
    return None


def _action_push_cred_file(args: str) -> tuple[bool, str]:
    """Push one whitelisted credential FILE from THIS machine to another
    runner (zero-touch, like push_slack_tokens — born 2026-08-21 when Lucy
    3's first dry tracker run died on a missing gmail-app-password that
    only existed on Lucy 1). Args: '<file-key> <target machine>'."""
    parts = (args or "").strip().strip("'\"").split(None, 1)
    if len(parts) < 2:
        return False, ("push_cred_file needs '<file-key> <target machine>' — "
                       f"known keys: {', '.join(sorted(_CRED_FILES))}")
    key, target = parts[0], parts[1].strip().strip("'\"").strip()
    if _cred_file_for(key) is None:
        return False, f"unknown file-key '{key}' — known: {', '.join(sorted(_CRED_FILES))} (or contacts-rw-token-<account>)"
    # Compare against this box's TRUE identity, not _machine_profile(), which
    # falls back to DEFAULT_MACHINE ("Lucy 1") when there is no .machine-profile
    # marker. Megan's laptop has no marker, so every `push_cred_file … "Lucy 1"`
    # typed there refused itself as a self-push — twice on 2026-08-26, once
    # silently. hub_identity.machine_name() falls back to the HOSTNAME for
    # exactly this reason ("so a non-runner machine isn't mislabeled 'Lucy 1'"),
    # so a real runner still refuses to push to itself while the laptop can push
    # to any of them. The marker itself must stay absent on the laptop: routing
    # (_control_tab_for) reads the same fallback, and a marker there would send
    # every bare `lucy rerun` to a tab no poller reads.
    if target.lower() == _this_box().strip().lower():
        return False, "target is THIS machine — nothing to push"
    path = _cred_file_for(key)
    try:
        content = path.read_text(encoding="utf-8-sig")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read {path.name} here: {str(e).splitlines()[0][:100]}"
    if not content.strip():
        return False, f"{path.name} is empty on this machine — not pushing"
    fields = _CRED_PUSH_FIELDS.get(key)
    if fields:
        import json as _json
        try:
            data = _json.loads(content)
        except Exception as e:  # noqa: BLE001
            return False, f"{path.name} isn't readable JSON here ({str(e)[:80]})"
        picked = {f: data[f] for f in fields if data.get(f)}
        if not picked:
            return False, (f"{path.name} here has none of {', '.join(fields)} — "
                           "not pushing")
        content = _json.dumps(picked)
    enqueue("set_cred_file", f"{key} {content}",
            by=f"push from {_machine_profile()}", machine=target, auto=True)
    return True, (f"queued {key} ({len(content)} chars) onto '{target}' — "
                  "Args blank on landing")


# "ALREADY POSTED" STATE FOR THE SINGLE-OWNER CUTS (2026-09-29, office metrics
# moving Lucy 1 -> Lucy 4). Canceled Orders and Disconnects post only rows that
# are NEW since the last run, remembered per owner in output/<report>/_posted/
# (shared/single_owner_dedup). A runner without that memory posts every row in
# the 30-day window as if it were new -- so the memory has to travel with the
# reports. Same route as push_cred_file (the queue, no LAN needed); the payload
# is a gzipped tar of just those two folders, base64'd into the Args cell.
POSTED_STATE_DIRS = ("canceled_orders/_posted", "disconnects/_posted")
_POSTED_STATE_MAX_CHARS = 45_000   # a Sheet cell holds 50,000


def _action_push_posted_state(args: str) -> tuple[bool, str]:
    """Push this machine's single-owner 'already posted' state to another
    runner. Args: '<target machine>'."""
    import base64, io, tarfile
    target = (args or "").strip().strip("'\"").strip()
    if not target:
        return False, "push_posted_state needs '<target machine>'"
    if target.lower() == _this_box().strip().lower():
        return False, "target is THIS machine — nothing to push"
    out = REPO_ROOT / "output"
    have = [d for d in POSTED_STATE_DIRS if (out / d).is_dir()]
    if not have:
        return False, "no _posted state on this machine — nothing to push"
    # SPLIT ACROSS ROWS (2026-12-26): 59 offices' files outgrew one Sheet cell
    # (49,884 chars), and the only other way was SSH from inside the office.
    # Every part is a complete archive, so set_posted_state needs no change and
    # the parts can land in any order.
    def pack(files):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for d, f in files:
                tar.add(str(f), arcname=f"{d}/{f.name}")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def parts(files):
        payload = pack(files)
        if len(payload) <= _POSTED_STATE_MAX_CHARS:
            return [payload]
        if len(files) == 1:
            raise ValueError(f"{files[0][1].name} alone is {len(payload)} chars")
        mid = len(files) // 2
        return parts(files[:mid]) + parts(files[mid:])

    files = [(d, f) for d in have for f in sorted((out / d).glob("*.json"))]
    if not files:
        return False, "no _posted files on this machine — nothing to push"
    try:
        payloads = parts(files)      # all packed before anything is queued
    except ValueError as e:
        return False, f"{e} — too big for one Sheet cell; copy it by hand"
    for payload in payloads:
        enqueue("set_posted_state", payload, by=f"push from {_machine_profile()}",
                machine=target, auto=True)
    return True, (f"queued {len(files)} file(s) from {', '.join(have)} onto "
                  f"'{target}' in {len(payloads)} part(s)")


def _action_set_posted_state(args: str) -> tuple[bool, str]:
    """Unpack a pushed 'already posted' state. Only ever writes *.json inside
    output/{canceled_orders,disconnects}/_posted; backs up what is there first;
    never replaces a file that is NEWER here than the pushed copy."""
    import base64, io, shutil, tarfile
    raw = (args or "").strip().strip("'\"")
    try:
        data = base64.b64decode(raw, validate=True)
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except Exception as e:  # noqa: BLE001
        return False, f"payload unreadable: {type(e).__name__}"
    out = REPO_ROOT / "output"
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    wrote, kept = 0, 0
    with tar:
        for m in tar.getmembers():
            d, _, name = m.name.rpartition("/")
            if (not m.isfile() or d not in POSTED_STATE_DIRS or "/" in name
                    or not name.endswith(".json") or name.startswith(".")):
                return False, f"refused: unexpected member {m.name!r} — nothing written"
        for m in tar.getmembers():
            dst = out / m.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                if dst.stat().st_mtime > m.mtime:
                    kept += 1
                    continue
                bak = out / "_posted_backup" / stamp / m.name
                bak.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, bak)
            with tar.extractfile(m) as src, open(dst, "wb") as fh:
                fh.write(src.read())
            os.utime(dst, (m.mtime, m.mtime))
            wrote += 1
    return True, f"installed {wrote} file(s); kept {kept} newer local file(s)"


def _action_set_cred_file(args: str) -> tuple[bool, str]:
    """Install a pushed credential file at its whitelisted path (see
    _CRED_FILES). In SECRET_ACTIONS, so the Args cell blanks on finish.
    Backs up any existing file first; never echoes the contents."""
    parts = (args or "").split(None, 1)
    if len(parts) < 2:
        return False, "set_cred_file needs '<file-key> <contents>'"
    key, content = parts[0], parts[1]
    # UNWRAP shlex quoting. `lucy` shlex-joins Args before the Sheet round-trip,
    # so a JSON payload arrives as '{"a": 1}' — quotes included — and every later
    # reader gets "Expecting value: line 1 column 1 (char 0)". A bare token has no
    # special characters and never showed this, so it went unnoticed until Lucy 3's
    # ownerville-creds.json landed unreadable on 2026-08-23. Only unwrap when the
    # result is actually JSON, so a value that legitimately contains quotes is
    # left exactly as sent.
    _c = content.strip()
    if len(_c) >= 2 and _c[0] == _c[-1] and _c[0] in "'\"" \
            and _c[1:-1].lstrip()[:1] in ("{", "["):
        content = _c[1:-1]
        note = " (unwrapped shlex quoting)"
    else:
        note = ""
    if _cred_file_for(key) is None:
        return False, f"unknown file-key '{key}' — known: {', '.join(sorted(_CRED_FILES))} (or contacts-rw-token-<account>)"
    path = _cred_file_for(key)
    # A bag-of-credentials file MERGES: the sender only ever holds the logins it
    # needs, and the keys it doesn't carry belong to reports that run here and
    # not there (see _CRED_FILES_MERGE).
    kept: list[str] = []
    if key in _CRED_FILES_MERGE:
        import json as _json
        try:
            incoming = _json.loads(content)
        except Exception as e:  # noqa: BLE001
            return False, (f"{path.name} is a merge-type credential file and the "
                           f"pushed payload isn't readable JSON ({str(e)[:80]}) — "
                           "NOT written, the file here is untouched")
        if not isinstance(incoming, dict):
            return False, (f"{path.name} must be a JSON object of credentials, "
                           f"got {type(incoming).__name__} — NOT written")
        existing: dict = {}
        if path.exists():
            try:
                existing = _json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:  # noqa: BLE001 — unreadable local file: take the push
                existing = {}
        if isinstance(existing, dict):
            kept = [k for k in existing if k not in incoming]
            merged = dict(existing)
            merged.update(incoming)
            content = _json.dumps(merged, indent=2)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            import shutil
            stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
            shutil.copy2(path, path.with_name(path.name + f".bak.{stamp}"))
        path.write_text(content, encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    _creds_cache_bust()
    # Name the keys the push did NOT carry: they are the ones a clobber would
    # have eaten, so seeing them listed is how anybody knows the merge worked.
    if kept:
        note += f" · kept {len(kept)} local key(s) the push didn't carry: {', '.join(sorted(kept))}"
    elif key in _CRED_FILES_MERGE:
        note += " (merged)"
    return True, f"{path.name} installed ({len(content)} chars, chmod 600){note}"


def _action_set_office_slack_token(args: str) -> tuple[bool, str]:
    """set_office_slack_token <office_key> <xoxb-token>: install the WORKSPACE bot
    token for an office whose Slack channel lives in a non-AO workspace (e.g.
    trang -> FRESH SUCCESS). The office's token filename is registered in
    office_metrics.offices.CROSS_WS_TOKEN_FILES, so the token can only ever land
    at that known path — never an arbitrary file. Writes it, verifies with
    auth_test against the SAME file the runner reads, and NEVER echoes the token.
    In SECRET_ACTIONS, so the poller auto-blanks the Args cell when the row ends."""
    import shutil
    parts = (args or "").split()
    if len(parts) < 2:
        return False, "set_office_slack_token needs '<office_key> <xoxb-token>'"
    key, token = parts[0].strip(), parts[1].strip()
    if not token.startswith("xoxb-"):
        return False, "the token must be a Slack BOT token (starts with 'xoxb-')"
    try:
        from automations.office_metrics import offices as _off
        fname = _off.CROSS_WS_TOKEN_FILES.get(key)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read office registry: {type(e).__name__}: {str(e)[:100]}"
    if not fname:
        return False, (f"office {key!r} has no cross-workspace token file in "
                       "offices.CROSS_WS_TOKEN_FILES — add it there first")
    path = Path.home() / ".config" / "recruiting-report" / fname
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{fname}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(token, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify by reading the file back through a bot client — proof the runner will
    # authenticate. Never echo the token itself.
    try:
        import ssl as _ssl
        import certifi
        from slack_sdk import WebClient
        ctx = _ssl.create_default_context(cafile=certifi.where())
        who = WebClient(token=path.read_text(encoding="utf-8-sig").strip(),
                        ssl=ctx).auth_test()
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but auth_test errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if not who.get("ok"):
        return False, f"token written but auth_test not ok: {str(who)[:120]}"
    return True, (f"{key} workspace Slack token installed + verified: authed as "
                  f"{who.get('user')} ({who.get('user_id')}) in team {who.get('team')}")


def _action_screendrive(args: str) -> tuple[bool, str]:
    """Drive the on-screen ApplicantStream extractor via real clicks/screenshots
    (resume_pushing.run --snap / --click / --extract-smart). Unlike `rerun`, it
    does NOT close Chrome — it operates the EXISTING logged-in browser where the
    plugin is alive. Needs Accessibility + Screen-Recording granted to THIS poller's
    python (System Settings → Privacy). shlex so quoted coords survive."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    cmd = [sys.executable, "-m", "automations.resume_pushing.run"] + parts
    return _run_cmd(cmd, timeout_s=1500)


def _action_set_gbp_token(args: str) -> tuple[bool, str]:
    """Install the Google Business Profile OAuth token on THIS machine so the
    noon review-replies run can read reviews + post replies unattended. The Args
    is the CONTENTS of ~/.config/brand-audit/gbp-token.json (a JSON object with a
    refresh_token; it self-contains client_id/secret so no oauth-client.json is
    needed here). Backs up any existing token, writes it, then verifies by
    resolving the configured location. NEVER echoes the token.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell after this shows 'done' (the queuer does this from the laptop)."""
    import json
    import shlex
    import shutil
    # `lucy` shlex-joins multi-char args before the Sheet round-trip, so undo it
    # to recover the raw JSON (mirrors _action_rerun's shlex.split pairing).
    raw = (args or "").strip()
    try:
        parts = shlex.split(raw)
        blob = parts[0].strip() if parts else raw
    except Exception:  # noqa: BLE001
        blob = raw
    if not blob.startswith("{"):
        return False, "set_gbp_token needs the gbp-token.json CONTENTS (a JSON object) as Args"
    try:
        parsed = json.loads(blob)
    except Exception as e:  # noqa: BLE001
        return False, f"Args isn't valid JSON: {str(e).splitlines()[0][:120]}"
    if not parsed.get("refresh_token"):
        return False, "token JSON has no refresh_token — re-authorize and pass the whole file"
    path = Path.home() / ".config" / "brand-audit" / "gbp-token.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"gbp-token.json.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify: resolve the configured location through the SAME client the noon
    # job uses — proof it works, surfaced in `lucy status`. Never echo the token.
    try:
        from automations.brand_audit import gbp_api
        from automations.brand_audit.config import GBP_LOCATION_PATH
        if not GBP_LOCATION_PATH:
            return True, "gbp token written (GBP_LOCATION_PATH not set — can't verify a location)"
        sample = gbp_api.list_reviews(GBP_LOCATION_PATH, limit=1)
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but verify errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    return True, (f"GBP token installed + verified: location reachable "
                  f"(fetched {len(sample)} review as a check)")


def _action_set_gdocs_token(args: str) -> tuple[bool, str]:
    """Install the Google Docs OAuth token on THIS machine so the Sunday rep
    shout-out run can write the names onto the Monday ATMO print unattended. Args
    is the CONTENTS of ~/.config/brand-audit/gdocs-token.json (a JSON object with
    a refresh_token). Backs up any existing token, writes it, then verifies by
    fetching the target doc. NEVER echoes the token. In SECRET_ACTIONS, so the
    poller auto-blanks the Args cell the moment the row ends."""
    import json
    import shlex
    import shutil
    raw = (args or "").strip()
    try:
        parts = shlex.split(raw)
        blob = parts[0].strip() if parts else raw
    except Exception:  # noqa: BLE001
        blob = raw
    if not blob.startswith("{"):
        return False, "set_gdocs_token needs the gdocs-token.json CONTENTS (a JSON object) as Args"
    try:
        parsed = json.loads(blob)
    except Exception as e:  # noqa: BLE001
        return False, f"Args isn't valid JSON: {str(e).splitlines()[0][:120]}"
    if not parsed.get("refresh_token"):
        return False, "token JSON has no refresh_token — re-authorize and pass the whole file"
    path = Path.home() / ".config" / "brand-audit" / "gdocs-token.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"gdocs-token.json.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify: fetch the target doc through the SAME service the Sunday job uses.
    try:
        from automations.brand_audit import atmo_doc
        svc = atmo_doc._service()
        doc = svc.documents().get(documentId=atmo_doc.DOC_ID).execute()
        title = doc.get("title", "?")
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but verify errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    return True, f"Docs token installed + verified: reached {title!r}"


def _safe_shlex_first(raw: str) -> bool:
    """True if `raw` shlex-splits into at least one token (so callers can try the
    un-shlexed form without wrapping every use in its own try/except)."""
    import shlex as _shlex
    try:
        return bool(_shlex.split(raw))
    except Exception:  # noqa: BLE001 — unbalanced quotes
        return False


def _action_set_gmail_token(args: str) -> tuple[bool, str]:
    """Install the gmail.compose OAuth token on THIS machine so reports that
    create Gmail DRAFTS (captainship_drafts) can run unattended. Args is the
    CONTENTS of ~/.config/recruiting-report/gmail-token.json (self-contained:
    refresh_token + client_id/secret, so no oauth-client.json is needed here).

    Why this exists: on 2026-07-25 captainship_drafts died on its FIRST draft
    with "No Gmail token at ~/.config/recruiting-report/gmail-token.json" — the
    one-time `python -m automations.shared.gmail_auth` had never been run on the
    mini, and that authorization is interactive (browser + consent), so it can't
    be done over the queue. Shipping the already-authorized token is the only
    unattended path. Backs up any existing token, writes it, then verifies by
    resolving the mailbox. NEVER echoes the token.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell after this shows 'done' (the queuer does this from the laptop)."""
    import json
    import shlex
    import shutil
    # Two delivery paths reach here: `lucy` shlex-JOINS multi-char args before
    # the Sheet round-trip, while enqueue() writes the cell verbatim. shlex.split
    # on already-raw JSON eats the quotes ('{"a":1}' -> '{a:1}'), so try the raw
    # text FIRST and only fall back to un-shlexing. Handles both without guessing.
    raw = (args or "").strip()
    parsed = None
    for cand in (raw, *( [shlex.split(raw)[0]] if _safe_shlex_first(raw) else [] )):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001 — try the next candidate
            continue
    if parsed is None:
        if not raw.startswith("{") and not raw.startswith('"{'):
            return False, ("set_gmail_token needs the gmail-token.json CONTENTS "
                           "(a JSON object) as Args")
        return False, "Args isn't valid JSON (neither raw nor shlex-unwrapped)"
    if not parsed.get("refresh_token"):
        return False, "token JSON has no refresh_token — re-authorize and pass the whole file"
    if not (parsed.get("client_id") and parsed.get("client_secret")):
        return False, ("token JSON has no client_id/client_secret — it must be "
                       "self-contained to refresh on this machine")

    from automations.shared.gmail_auth import GMAIL_ACCOUNT, GMAIL_TOKEN_PATH
    path = GMAIL_TOKEN_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"gmail-token.json.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify through the SAME loader the reports use — proof it refreshes here
    # AND lands in the right mailbox (a token for the wrong account would file
    # every draft where nobody looks). Never echo the token.
    try:
        from googleapiclient.discovery import build

        from automations.shared.gmail_auth import load_credentials
        svc = build("gmail", "v1", credentials=load_credentials(),
                    cache_discovery=False)
        who = svc.users().getProfile(userId="me").execute().get("emailAddress", "")
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but verify errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if who.lower() != GMAIL_ACCOUNT.lower():
        return False, (f"token written but it authorizes {who!r}, not "
                       f"{GMAIL_ACCOUNT!r} — drafts would land in the wrong mailbox")
    return True, f"Gmail token installed + verified: mailbox {who}"


def _action_set_ownerville_state(args: str) -> tuple[bool, str]:
    """Install an ownerville browser session on THIS machine. Args is the
    CONTENTS of automations/shared/.ownerville_storage_state.json, exported on a
    machine where a HUMAN did the login (output/_scratch_ownerville_export_state.py).

    WHY THIS EXISTS. A stale ownerville session PAUSES EVERY report on the
    machine — the readiness check is machine-wide, not per-report — and the only
    documented fix was "log back in on that machine's session-holder window".
    That needs someone at (or screen-shared into) the runner, which is the same
    wall set_credico_state was built to get around. 2026-09-02: Lucy 1 sat
    paused with 542 minutes of stale session while the person who could fix it
    was on another continent.

    No password travels — an ownerville session is the ColdFusion login cookie.
    The ephemeral rqst SSO token is NOT replayed; v2.ownerville re-mints it from
    the login cookie on the next load, which is exactly what
    _reuse_ownerville_storage_state already does for every report.

    A Playwright storage_state is plain JSON with no OS key in it, so it replays
    on another machine — unlike a Chrome profile (Keychain/DPAPI), which is why
    sheets_login still needs a human at the screen.

    Backs up any existing state, writes it 0600, then VERIFIES with the real
    reuse-only loader (--ownerville-check never touches the login form, so a
    session bound to the exporting browser fails here instead of looking
    installed and dying on the next report). NEVER echoes the state; in
    SECRET_ACTIONS, so the Args cell blanks the moment the row ends."""
    import json
    import shlex
    import shutil
    # Same two delivery paths as set_credico_state: `lucy` shlex-JOINS its args,
    # while enqueue() writes the cell verbatim. Raw text first — shlex on raw
    # JSON eats the quotes — then fall back to un-shlexing.
    raw = (args or "").strip()
    parsed = None
    for cand in (raw, *([shlex.split(raw)[0]] if _safe_shlex_first(raw) else [])):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001 — try the next candidate
            continue
    if parsed is None:
        return False, ("set_ownerville_state needs the CONTENTS of "
                       ".ownerville_storage_state.json (a JSON object) as Args")
    cookies = parsed.get("cookies") or []
    if not cookies:
        return False, ("no cookies in this state — ownerville keeps its login "
                       "there, so the export ran before the login completed. "
                       "Re-export once the ownerville page is fully on screen.")

    from automations.shared.tableau_patchright import (
        OWNERVILLE_STORAGE_STATE as path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=1), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    ok, res = _run_cmd([sys.executable, "-m",
                        "automations.shared.tableau_patchright",
                        "--ownerville-check"],
                       timeout_s=5 * 60, log_name="ownerville-set-state.log")
    head = f"{len(cookies)} cookie(s) installed · "
    if ok:
        return True, head + ("session VERIFIED here — the readiness gate should "
                             "clear on the next orchestrator pass")
    return False, (head + "but ownerville REJECTED it on this machine: " +
                   res[:150] + " — full log: lucy logtail ownerville-set-state")


def _action_set_credico_state(args: str) -> tuple[bool, str]:
    """Install a Credico browser session on THIS machine so the DD pull can run
    unattended. Args is the CONTENTS of the .credico_storage_state.json produced
    by `python -m automations.credico.session --login` on a machine where a HUMAN
    did the login.

    WHY THIS EXISTS. credico_fetch died on 2026-08-13 with "Credico session
    expired", and session.py's only documented fix is an interactive headed login
    ON LUCY 1 with someone at the screen — but nobody had access to that screen,
    and the Thursday DD Bulletin needs the Credico fold by 10:30 Central. Same
    escape hatch as set_contacts_ro_token: the human step does not have to happen
    on the mini. Eve logs in on her own machine; this ships the RESULT.

    No password travels — a Credico session is cookies + localStorage, and
    session.py never types credentials on either machine.

    This is NOT the Chrome-profile copy _action_sheets_login rules out. That
    fails because Chrome seals its cookie store with an OS key. A Playwright
    storage_state is a plain JSON file with no OS key in it, so it replays
    elsewhere. Credico may still refuse a session presented from a different
    IP — the verify below is what tells us, and a rejection costs only the round
    trip (the saved session is already dead, so there is nothing to lose).

    Backs up any existing state, writes it 0600, then verifies with the REAL
    loader. NEVER echoes the state. In SECRET_ACTIONS, so the poller blanks the
    Args cell the moment the row ends."""
    import json
    import shlex
    import shutil
    # Same two delivery paths as set_gmail_token: `lucy` shlex-JOINS its args,
    # while enqueue() writes the cell verbatim. Try the raw text FIRST — shlex
    # on raw JSON eats the quotes — then fall back to un-shlexing.
    raw = (args or "").strip()
    # `--account murrugarra <json>` installs a second Credico login (Nicolas
    # Murrugarra's, 2026-10-22); no prefix is Carlos's, as it always was.
    account = "carlos"
    if raw.startswith("--account"):
        parts = raw.split(None, 2)
        if len(parts) < 3:
            return False, "set_credico_state --account needs <key> <json>"
        account, raw = parts[1], parts[2].strip()
    parsed = None
    for cand in (raw, *([shlex.split(raw)[0]] if _safe_shlex_first(raw) else [])):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001 — try the next candidate
            continue
    if parsed is None:
        return False, ("set_credico_state needs the CONTENTS of "
                       ".credico_storage_state.json (a JSON object) as Args")
    # Credico is a hash-router SPA that keeps its auth token in localStorage, NOT
    # in cookies (see session.credico_session). A cookies-only state passes every
    # cheap check and then fails on the NEXT pull, a week later — refuse it here
    # instead, the same way save_login warns about it at the source.
    n_c = len(parsed.get("cookies") or [])
    n_ls = sum(len(o.get("localStorage", []) or [])
               for o in (parsed.get("origins") or []))
    if n_ls == 0:
        return False, ("no localStorage in this state — that's where Credico "
                       "keeps its auth token, so the login never completed. "
                       "Re-run --login and wait for the dashboard to be fully "
                       "on screen before closing it.")

    from automations.credico.session import ACCOUNTS
    if account not in ACCOUNTS:
        return False, (f"unknown Credico account {account!r} — one of "
                       f"{', '.join(ACCOUNTS)}")
    path = ACCOUNTS[account]["state"]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=1), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify through the SAME loader every Credico report uses — proof the
    # replayed session authenticates FROM THIS MACHINE, not just from Eve's.
    ok, res = _run_cmd([sys.executable, "-m", "automations.credico.session",
                        "--check", "--account", account],
                       timeout_s=5 * 60, log_name="credico-set-state.log")
    head = f"{n_c} cookie(s) + {n_ls} localStorage item(s) installed · "
    if ok:
        return True, head + "session VERIFIED here — credico_fetch can run"
    return False, (head + "but Credico REJECTED it on this machine: " +
                   res[:150] + " — the session may be bound to the browser/IP "
                   "that logged in; full log: lucy logtail credico-set-state")


def _action_set_appstream_state(args: str) -> tuple[bool, str]:
    """Install an AppStream recruiting session on THIS machine, exported by a
    human ELSEWHERE. Args is the CONTENTS of .appstream_storage_state.json,
    produced by output/_scratch_appstream_export_state.py on a machine where a
    person cleared the Cloudflare check.

    WHY THIS EXISTS. AppStream's rqst token expires about daily and only a human
    can mint a new one -- the login form went back behind an interactive check in
    the 2026-08-20 release. Until now the only fix was `reseed_appstream`, which
    opens a window ON THE MINI'S SCREEN, so a dead session meant finding someone
    with physical access. On 2026-08-24 nobody had it: the token expired at
    2:05PM, four runs died on it, and the fix needed a person at the machine.
    Same escape hatch as set_credico_state -- the human step does not have to
    happen on the mini. The human clears Cloudflare on their own screen; this
    ships the RESULT.

    No password travels: an AppStream session is cookies, and the exporter never
    types credentials on this side.

    This is NOT the Chrome-profile copy _action_sheets_login rules out. That
    fails because Chrome seals its cookie store with an OS key. A Playwright
    storage_state is plain JSON with no OS key in it, so it replays elsewhere --
    proven cross-country for Credico (login in Argentina, verified from Texas).
    AppStream MAY still refuse a session presented from another IP; the verify
    below is what tells us, and a rejection costs only the round trip, since the
    session it replaces is already dead.

    Backs up any existing state, writes it 0600, then verifies with a REUSE-ONLY
    probe (--appstream-check never logs in, so a bad ship cannot be masked by a
    silent re-login). NEVER echoes the state. In SECRET_ACTIONS, so the poller
    blanks the Args cell the moment the row ends."""
    import json
    import shlex
    import shutil
    # Same two delivery paths as set_credico_state: `lucy` shlex-JOINS its args,
    # while enqueue() writes the cell verbatim. Raw text FIRST -- shlex on raw
    # JSON eats the quotes -- then fall back to un-shlexing.
    raw = (args or "").strip()
    parsed = None
    for cand in (raw, *([shlex.split(raw)[0]] if _safe_shlex_first(raw) else [])):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001 -- try the next candidate
            continue
    if parsed is None:
        return False, ("set_appstream_state needs the CONTENTS of "
                       ".appstream_storage_state.json (a JSON object) as Args")
    # The auth lives in the rqst_* SSO cookies: _reuse_appstream_storage_state
    # navigates index.cfm?rqst=<TOKEN> for each one, and cookies ALONE land on
    # the login page. A state with none of them is dead on arrival -- refuse it
    # here rather than after a browser launch.
    cookies = parsed.get("cookies") or []
    rqst = [c for c in cookies if str(c.get("name", "")).startswith("rqst_")]
    if not rqst:
        return False, (f"{len(cookies)} cookie(s) but NO rqst_* SSO token -- that "
                       "is where AppStream keeps the auth, so the login never "
                       "completed. Re-run the export and wait for the console "
                       "(the applicant search box) to be on screen first.")

    from automations.shared.tableau_patchright import APPSTREAM_STORAGE_STATE as path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 -- a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(json.dumps(parsed, indent=1), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    ok, res = _run_cmd([sys.executable, "-m",
                        "automations.shared.tableau_patchright",
                        "--appstream-check"],
                       timeout_s=8 * 60, log_name="appstream-set-state.log")
    head = f"{len(cookies)} cookie(s), {len(rqst)} rqst token(s) installed - "
    if ok:
        return True, head + "session VERIFIED here - the AppStream reports can run"
    return False, (head + "but AppStream REJECTED it on this machine: " +
                   res[:150] + " - the session may be bound to the browser/IP "
                   "that logged in; full log: lucy logtail appstream-set-state")



def _action_set_contacts_ro_token(args: str) -> tuple[bool, str]:
    """Install the alphaletereporting READ-ONLY Contacts token on THIS machine —
    the one `shared.contacts_auth` uses to expand the distro groups that address
    the Org Sales Board email.

    WHY THIS EXISTS. That token died on 2026-07-31 and took the Org board email
    with it: `expand_groups` raised RefreshError('invalid_grant: Token has been
    expired or revoked'), the send exited 1, and the gate reported "Could not
    send" every 15 minutes. Re-authorizing is a BROWSER flow, and nobody can sit
    at the mini — but the flow does not have to run there. Eve authorizes on her
    own machine (the redirect is to HER localhost), and the refresh token that
    comes out works from anywhere. This ships it.

    `set_contacts_token` (the neighbour above) writes the raffi127 read-WRITE
    token that fiber_owners_distro uses — a DIFFERENT file for a different job.
    Pointing this at the same path would have quietly left contacts_auth broken.

    Args is the contents of ~/.config/recruiting-report/contacts-token.json.
    Backs up any existing token, writes it 0600, then verifies by expanding a
    group through the very loader the report uses. NEVER echoes the token.

    The token transits the control Sheet's Args cell — redact that cell once
    this shows 'done'."""
    import json
    import shlex
    import shutil
    raw = (args or "").strip()
    parsed = None
    for cand in (raw, *([shlex.split(raw)[0]] if _safe_shlex_first(raw) else [])):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001
            continue
    if parsed is None:
        return False, ("set_contacts_ro_token needs the contacts-token.json "
                       "contents as Args")
    if not parsed.get("refresh_token"):
        return False, "token JSON has no refresh_token — re-authorize and pass the whole file"
    if not (parsed.get("client_id") and parsed.get("client_secret")):
        return False, "token JSON has no client_id/client_secret — must be self-contained"

    from automations.shared import contacts_auth as ca
    path = ca.CONTACTS_TOKEN_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001
            pass
    try:
        path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify the way the report does — a token that writes but won't refresh
    # here is the failure we are trying to end, so prove it before saying done.
    try:
        to, missing = ca.expand_groups(["Alphalete Org Owners"])
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but verify FAILED "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if missing:
        return True, f"token written + refreshes, but group(s) not found: {missing}"
    return True, (f"Contacts read-only token installed + verified — "
                  f"'Alphalete Org Owners' expands to {len(to)} address(es)")


def _action_set_contacts_token(args: str) -> tuple[bool, str]:
    """Install the raffi127 read-WRITE Google Contacts token on THIS machine so
    fiber_owners_distro can sync the "ATT Fiber Owners" group unattended. Args is
    the CONTENTS of contacts-rw-token-raffi127.json (self-contained: refresh_token
    + client_id/secret). That authorization is interactive (browser consent), so
    it can't be done over the queue — shipping the already-authorized token is the
    only unattended path. Backs up any existing token, writes it, verifies by
    listing contact groups. NEVER echoes the token.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell after this shows 'done' (the queuer does this from the laptop)."""
    import json
    import shlex
    import shutil
    raw = (args or "").strip()
    # Optional leading "<account> <json>" (for alphaletereporting); bare JSON →
    # raffi127 (back-compat with the first install).
    account = "raffi127@gmail.com"
    head = raw.split(None, 1)
    if head and "@" in head[0] and "{" not in head[0]:
        account = head[0].strip()
        raw = head[1].strip() if len(head) > 1 else ""
    parsed = None
    for cand in (raw, *([shlex.split(raw)[0]] if _safe_shlex_first(raw) else [])):
        cand = (cand or "").strip()
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
            break
        except Exception:  # noqa: BLE001
            continue
    if parsed is None:
        return False, ("set_contacts_token needs the contacts-rw token JSON as Args "
                       "(optionally prefixed with the account email)")
    if not parsed.get("refresh_token"):
        return False, "token JSON has no refresh_token — re-authorize and pass the whole file"
    if not (parsed.get("client_id") and parsed.get("client_secret")):
        return False, "token JSON has no client_id/client_secret — must be self-contained"

    from automations.fiber_owners_distro import contacts_write as cw
    path = cw.token_path(account)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001
            pass
    try:
        path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify through the same loader the report uses — proves it refreshes here.
    try:
        from googleapiclient.discovery import build
        svc = build("people", "v1", credentials=cw.load_credentials(account),
                    cache_discovery=False)
        n = len(svc.contactGroups().list(pageSize=5).execute().get("contactGroups", []))
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but verify errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    return True, f"Contacts ({account}) read-write token installed + verified (People API OK, {n}+ groups)"


def _action_set_raffi_app_password(args: str) -> tuple[bool, str]:
    """Install the raffi127 Gmail APP PASSWORD on THIS machine so bg_check_sync
    can read the First Advantage / Sterling emails over IMAP unattended. Args is
    the 16-char app password (spaces ok). Writes it to
    ~/.config/recruiting-report/gmail-app-password-raffi127 (chmod 600), then
    verifies by logging into IMAP. NEVER echoes the password.

    Note: the password transits the control Sheet's Args cell to get here —
    redact that cell after this shows 'done' (the queuer does this from the
    laptop)."""
    import shlex
    raw = (args or "").strip()
    try:
        parts = shlex.split(raw)
        pw = parts[0].strip() if parts else raw
    except Exception:  # noqa: BLE001
        pw = raw
    if len(pw.replace(" ", "")) < 12:
        return False, "set_raffi_app_password needs the 16-char app password as Args"
    path = Path.home() / ".config" / "recruiting-report" / "gmail-app-password-raffi127"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pw + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    # Verify: log into IMAP with the SAME code path the report uses. No echo.
    try:
        from automations.bg_check_sync import email_source
        M = email_source._connect()
        M.logout()
    except Exception as e:  # noqa: BLE001
        return True, (f"password written to {path} but IMAP login FAILED "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:100]}) — check the code")
    return True, f"raffi127 app password installed + IMAP login verified ({path.name})"


def _action_set_lucysterling_app_password(args: str) -> tuple[bool, str]:
    """Install the lucysterlingreports@ Gmail APP PASSWORD on THIS machine (the
    Sterling RESULTS inbox each ICD forwards to -- code_answer.RESULTS_INBOX).
    Lucy 1 reads it to confirm the ICDs' Gmail forwards and to publish each
    office's BG statuses. Args = the 16-char app password (spaces ok). Writes
    ~/.config/recruiting-report/gmail-app-password-lucysterling (chmod 600) and
    proves it with a read-only IMAP login. NEVER echoes it; Args auto-redacted."""
    import imaplib
    import shlex
    raw = (args or "").strip()
    try:
        parts = shlex.split(raw)
        pw = "".join(parts).strip() if parts else raw
    except Exception:  # noqa: BLE001
        pw = raw
    pw = pw.replace(" ", "")
    if len(pw) < 12:
        return False, "set_lucysterling_app_password needs the 16-char app password as Args"
    from automations.icd_alerts import code_answer as CA
    path = CA.RESULTS_APP_PW
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pw + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com")
        M.login(CA.RESULTS_INBOX, pw)
        M.select('"[Gmail]/All Mail"', readonly=True)
        M.logout()
    except Exception as e:  # noqa: BLE001
        return True, (f"password written to {path} but IMAP login FAILED "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:100]}) — check the code")
    return True, f"{CA.RESULTS_INBOX} app password installed + IMAP login verified ({path.name})"


def _action_set_alphalete_app_password(args: str) -> tuple[bool, str]:
    """Install the alphaletereporting@ Gmail APP PASSWORD on THIS machine. Args
    is the 16-char app password (spaces ok). Writes it to
    ~/.config/recruiting-report/gmail-app-password (chmod 600), then verifies by
    logging into BOTH Gmail SMTP (the sending half) and IMAP (the reading half).
    NEVER echoes the password.

    This one file is what nearly every emailing report shares: the SMTP sender
    (scheduled_6_days_out.email_send.app_password — captainship, org board, board
    emails, override bulletin, BOX order log, SARA down, the orchestrator's own
    notifications) and the IMAP readers (shared.email_ingest, sci_campaigns,
    residential_rep_count). Changing that account's Gmail password REVOKES the
    app password, so a rotation silently breaks all of them at once until the new
    one lands on every runner. Only raffi127's could be pushed remotely; this one
    had to be typed at each mini, which nobody can sit at (Eve 2026-08-13).

    In SECRET_ACTIONS, so the poller blanks the Args cell the moment the row ends.
    """
    import smtplib
    import ssl

    # Google DISPLAYS the password as 4 groups of 4, and that is how it gets
    # copied, so the whole Args cell is the password — join every whitespace-
    # separated piece instead of taking the first token (shlex.split + parts[0]
    # would keep only 'jlar' out of 'jlar ukpl vlce kfwz' and fail the length
    # check below). Surrounding quotes are dropped for the caller who quotes it.
    raw = (args or "").strip().strip('"').strip("'")
    pw = "".join(raw.split())
    if len(pw) < 12:
        return False, ("set_alphalete_app_password needs the 16-char app password "
                       "as Args (generate it at myaccount.google.com → Security → "
                       "App passwords, signed in as alphaletereporting@)")
    path = Path.home() / ".config" / "recruiting-report" / "gmail-app-password"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pw + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"

    # Verify through the SAME loaders the reports use. SMTP first: it is the half
    # with the most consumers, and an auth failure there means the paste is wrong
    # (or belongs to another account) — worth failing the row over, since a
    # written-but-dead credential looks installed while every send still breaks.
    from automations.scheduled_6_days_out.email_send import (
        FROM_ADDR, SMTP_HOST, SMTP_PORT, _APP_PW_ENV, app_password)
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT,
                              context=ssl.create_default_context(),
                              timeout=45) as s:
            s.login(FROM_ADDR, app_password())
    except Exception as e:  # noqa: BLE001
        return False, (f"written to {path} but SMTP login FAILED "
                       f"({type(e).__name__}: {str(e).splitlines()[0][:100]}) — "
                       f"wrong app password, or it belongs to another account. "
                       f"Reports on this machine still can't send.")
    # email_send reads the env var BEFORE the file, so a stale env var on this
    # machine would keep winning over what we just wrote — and the SMTP check
    # above would have tested the env var, not the new paste.
    env_note = ""
    if os.environ.get(_APP_PW_ENV, "").strip():
        env_note = (f" ⚠ {_APP_PW_ENV} is set in this machine's environment and "
                    f"OVERRIDES the file — unset it or the old password keeps "
                    f"being used by the sending half")
    try:
        from automations.shared import email_ingest
        M = email_ingest._connect()
        M.logout()
    except Exception as e:  # noqa: BLE001
        return True, (f"app password installed, SMTP send verified — but IMAP "
                      f"login FAILED ({type(e).__name__}: "
                      f"{str(e).splitlines()[0][:90]}); inbox-reading reports "
                      f"(financial, sci_campaigns, residential_rep_count) are "
                      f"still down{env_note}")
    return True, (f"alphaletereporting app password installed + verified "
                  f"(SMTP send + IMAP read){env_note}")


def _action_set_doubleentry_creds(args: str) -> tuple[bool, str]:
    """Install the Double Entry (doubleentry.com) login on THIS machine, so the
    Thursday financial_report can pull the ORG SUMMARY REPORT unattended now that
    the financials come off the web instead of emailed workbooks.

    Args is `<username> <password>` — quote the password if it contains spaces.
    Merges the two keys into the repo-root ownerville-creds.json (every other
    credential in that file is left untouched), backs the file up first, then
    VERIFIES by actually signing in through the same code path the report uses.
    NEVER echoes the password.

    Nobody can sit at Lucy, so this is the only way the credential reaches it
    (Eve 2026-08-02). The password transits the control Sheet's Args cell — the
    poller BLANKS that cell itself the moment the row finishes (SECRET_ACTIONS),
    rather than trusting a human to remember, because `lucy status` dumps the
    whole Args column."""
    import json
    import shlex
    import shutil
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]}) — quote the password"
    if len(parts) != 2:
        return False, ("set_doubleentry_creds needs exactly `<username> "
                       "<password>` as the Args (quote the password if it has "
                       f"spaces) — got {len(parts)} value(s)")
    user, pw = parts[0].strip(), parts[1]
    if len(pw) < 6:
        return False, "that password looks too short — check the Args"
    path = REPO_ROOT / "ownerville-creds.json"
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except Exception as e:  # noqa: BLE001
            return False, f"couldn't read {path.name}: {str(e).splitlines()[0][:120]}"
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    data["doubleentry_username"] = user
    data["doubleentry_password"] = pw
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    _creds_cache_bust()
    # Verify with a REAL headless sign-in. This is also the answer to "can this
    # run unattended here at all?" — if Double Entry ever puts a second factor in
    # front of the login, it fails HERE, at install time, instead of silently on
    # a Thursday 4am run.
    try:
        from automations.financial_report import web_source
        ok, detail = web_source.check_login()
    except Exception as e:  # noqa: BLE001
        return True, (f"creds written to {path.name} but the verify couldn't run "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]}) — "
                      "run `playwright_install` if patchright is missing")
    if not ok:
        return False, f"creds written to {path.name} but SIGN-IN FAILED: {detail}"
    return True, f"Double Entry creds installed for {user} + sign-in verified · {detail}"


def _action_install_enrollment_pending(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the pending-enrollments LaunchAgent
    (com.alphalete.enrollment-pending-hourly) on THIS machine — hourly 09:00
    through 22:00, every day.

    Megan 2026-08-19: the check moved OFF the 4am orchestrator pass onto this
    cadence, so until this agent is bootstrapped it runs NOWHERE. It only speaks
    when an office enrollment is sitting un-applied, so a silent card is the
    healthy state — which is exactly why a missing agent would go unnoticed.

    Regenerates the plist for this machine's path, lints it, runs a real
    smoke test (the module reads the sheet and posts only on a genuine pending
    row), then bootstraps. Run `update` first so the plist and wrapper exist."""
    uid = os.getuid()
    label = "com.alphalete.enrollment-pending-hourly"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "enrollment_pending_hourly.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
        os.chmod(wrapper, 0o755)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist/wrapper: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.office_onboarding.pending_alert"],
        timeout_s=180, log_name="enrollment-pending-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT going live: {smoke[:150]}"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, (f"installed {label} (hourly 09:00-22:00) · smoke ok · {smoke[:70]}")


def _action_git_push_setup(args: str) -> tuple[bool, str]:
    """One-time: give THIS machine push access to the Hub repo via its own SSH
    deploy key — so the enrollment auto-commit can make a confirmed office
    durable from an always-on runner instead of the laptop (Megan 2026-08-20:
    "my laptop won't always be on — that's why we have lucy 1 and 2").

    Generates ~/.ssh/alphalete_hub_deploy (ed25519, no passphrase) if absent,
    configures THE REPO ONLY (ssh push URL + pinned key + committer identity —
    nothing global, fetch URL untouched so `update` keeps working over https),
    and returns the PUBLIC key. Register that on GitHub as a READ-WRITE deploy
    key (repo → Settings → Deploy keys), then verify with `git_push_check`.
    Idempotent — re-running reuses the existing key."""
    def _git(*a):
        p = subprocess.run(["git", "-C", str(REPO_ROOT), *a],
                           capture_output=True, text=True, timeout=60)
        return p.returncode == 0, (p.stdout or p.stderr).strip()
    key = Path.home() / ".ssh" / "alphalete_hub_deploy"
    try:
        key.parent.mkdir(mode=0o700, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass
    if not key.exists():
        r = subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-C",
             "alphalete-hub-auto-commit-" + _machine_profile().replace(" ", ""),
             "-f", str(key)],
            capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return False, f"ssh-keygen failed: {(r.stderr or r.stdout)[:200]}"
    try:
        pub = key.with_suffix(".pub").read_text().strip()
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read public key: {str(e)[:160]}"
    ssh_cmd = (f'ssh -i "{key}" -o IdentitiesOnly=yes '
               "-o StrictHostKeyChecking=accept-new")
    for k, v in (("core.sshCommand", ssh_cmd),
                 ("user.name", f"Alphalete Runner ({_machine_profile()})"),
                 ("user.email", "alphaletereporting@gmail.com")):
        ok, out = _git("config", k, v)
        if not ok:
            return False, f"git config {k} failed: {out[:160]}"
    ok, out = _git("remote", "set-url", "--push", "origin",
                   "git@github.com:raffi127-ctrl/Alphalete-Reporting-Hub.git")
    if not ok:
        return False, f"set-url --push failed: {out[:160]}"
    return True, f"PUBKEY {pub}"


def _action_git_push_check(args: str) -> tuple[bool, str]:
    """`git push --dry-run origin main` — proves the deploy key + push wiring
    work end to end WITHOUT pushing anything. Run after git_push_setup + the
    key is registered on GitHub."""
    p = subprocess.run(["git", "-C", str(REPO_ROOT), "push", "--dry-run",
                        "origin", "main"],
                       capture_output=True, text=True, timeout=120)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    return p.returncode == 0, (out[:300] or f"exit {p.returncode}")


def _action_install_tracker_auto_commit(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the tracker enrollment auto-commit LaunchAgent
    (com.alphalete.tracker-auto-commit) on THIS machine — daily 03:15 + 17:30.
    It commits confirmed (wired) tracker enrollments to origin/main so the 4am
    self-update can never reset a freshly confirmed office out of the daily
    tracker run. Prereqs, in order: `update`, `restart_poller`,
    `git_push_setup` (+ key registered on GitHub), `git_push_check`.
    Smoke = push --dry-run, then one REAL module pass (idempotent — a quiet
    day prints 'No enrollment changes')."""
    uid = os.getuid()
    label = "com.alphalete.tracker-auto-commit"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "tracker_auto_commit.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
        os.chmod(wrapper, 0o755)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist/wrapper: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    # smoke 1: push auth must already work, else the agent would fail silently
    # at 3am forever.
    p = subprocess.run(["git", "-C", str(REPO_ROOT), "push", "--dry-run",
                        "origin", "main"],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return False, ("push --dry-run failed — run git_push_setup and "
                       "register the key first: "
                       + ((p.stderr or p.stdout) or "").strip()[:150])
    # smoke 2: one real pass (idempotent).
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.tracker_onboarding.auto_commit"],
        timeout_s=300, log_name="tracker-auto-commit-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke pass failed — NOT going live: {smoke[:150]}"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, f"installed {label} (03:15 + 17:30) · smoke ok · {smoke[:70]}"


def _action_install_bg_check_sync(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the BG-check sync LaunchAgent
    (com.alphalete.bg-check-sync) on THIS machine — 3x/day (8:00/11:30/16:00),
    Monday 11:30 the must-run. Regenerates the plist for the mini's path, runs a
    --dry-run smoke test (reads IMAP + the sheet, NO writes, NO Slack — proves the
    app password + sheet access work), then bootstraps it. Run `update` +
    `restart_poller` + `set_raffi_app_password` first."""
    uid = os.getuid()
    label = "com.alphalete.bg-check-sync"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "bg_check_sync.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run "
                       "`update` first to pull them")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
        os.chmod(wrapper, 0o755)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist/wrapper: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    # Smoke test — real IMAP + sheet read, NO writes, NO Slack post.
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.bg_check_sync.run", "--dry-run",
         "--since-days", "5"],
        timeout_s=180, log_name="bg-check-sync-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT going live: {smoke[:150]}"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, (f"installed {label} (8:00/11:30/16:00 daily) · smoke ok · {smoke[:80]}")


def _action_install_bg_check_watchdog(args: str) -> tuple[bool, str]:
    """Install (or reinstall) the bg_check_sync WATCHDOG LaunchAgent
    (com.alphalete.bg-check-watchdog) on THIS machine — 12:45 + 17:00 daily. It
    DMs Raf via Lucy if bg_check_sync's heartbeat goes stale (scheduler stall).
    Regenerates the plist for the mini path, runs a --dry-run smoke test (checks
    the heartbeat, never DMs), then bootstraps it. Run `update`+`restart_poller` first."""
    uid = os.getuid()
    label = "com.alphalete.bg-check-watchdog"
    src_plist = REPO_ROOT / "deploy" / f"{label}.plist"
    wrapper = REPO_ROOT / "deploy" / "bg_check_watchdog.sh"
    dst_plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if not src_plist.exists() or not wrapper.exists():
        return False, (f"missing {src_plist.name} or {wrapper.name} — run `update` first")
    try:
        text = src_plist.read_text().replace(
            "/Users/megan/1st Claude Folder", str(REPO_ROOT))
        dst_plist.parent.mkdir(parents=True, exist_ok=True)
        dst_plist.write_text(text)
        os.chmod(wrapper, 0o755)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write plist/wrapper: {str(e).splitlines()[0][:140]}"
    lint = subprocess.run(["plutil", "-lint", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if lint.returncode != 0:
        return False, f"plist lint failed: {(lint.stdout or '')[:160]}"
    smoke_ok, smoke = _run_cmd(
        [sys.executable, "-m", "automations.bg_check_sync.watchdog", "--dry-run"],
        timeout_s=60, log_name="bg-check-watchdog-install-smoke.log")
    if not smoke_ok:
        return False, f"smoke test failed — NOT going live: {smoke[:150]}"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    boot = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dst_plist)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if boot.returncode != 0:
        return False, f"smoke ok; bootstrap FAILED: {(boot.stdout or '').strip()[:150]}"
    return True, f"installed {label} (12:45 + 17:00 daily) · smoke ok"


def _action_post_nsf_correction(args: str) -> tuple[bool, str]:
    """One-off: post the corrected New-Start counts into Aisha's weekly thread as
    Lucy (week of 8/3). Default LIVE; pass --dry-run to just print."""
    import shlex
    extra = shlex.split(args) if (args or "").strip() else ["--post"]
    ok, out = _run_cmd([sys.executable, "-m",
                        "automations.new_start_followup.post_correction", *extra],
                       timeout_s=120, log_name="nsf-correction.log")
    tail = [ln for ln in (out or "").splitlines() if "posted" in ln or "identity" in ln]
    return ok, (" · ".join(tail)[:300] or (out or "")[-200:])


def _action_signin_ask(args: str) -> tuple[bool, str]:
    """Send an office's "Lucy cannot sign into X" DM again TODAY, to the
    people on file right now. `signin_ask atef SaraPlus`. The poster says it
    once a day on its own; this is for when the DM's people changed after
    it went out (Atef 2026-10-29: Cesar + Atef added mid-morning)."""
    parts = (args or "").split()
    if not parts:
        return False, "usage: signin_ask <office> [SaraPlus|ownerville|servicecloud]"
    office = parts[0].strip().lower()
    system = (parts[1] if len(parts) > 1 else "saraplus").strip().lower()
    from automations.icd_alerts import post as P
    # The system is a SYSTEMS key ("saraplus", "ownerville", "servicecloud"),
    # never free text: "SaraPlus" fell through to the Service Cloud wording
    # and told Atef, who has no Box office, to fix My Service Cloud
    # (2026-10-29 12:24). Refuse anything that is not a key.
    known = set(getattr(P, "SYSTEMS", {}) or {})
    if known and system not in known:
        return False, "unknown system %r -- one of: %s" % (system, ", ".join(sorted(known)))
    lines: list = []
    ok = P.ask_office_to_sign_in(office, "", system=system, send=True,
                                 log=lines.append, force=True)
    return bool(ok), ("sent to the office DM" if ok else "not sent") + " | " + " / ".join(l[:160] for l in lines[-4:])


def _action_post_note(args: str) -> tuple[bool, str]:
    """post_note <channel_id> [thread=<ts> | edit=<ts>] <text>: post a plain
    message to Slack from THIS machine's Slack identity. On a mini that identity
    is Lucy, which is the whole point — a note typed from the laptop would go out
    as Evelyn, and a reminder to the team about the reports should come from the
    account that runs them ([[reference_lucy-slack-identity]],
    [[project_two-lucy-slack-accounts]]).

    The text is everything after the channel id (and the optional thread=/edit=).
    A literal '\\n' becomes a newline, since the queue carries the whole thing in
    one Sheet cell. Slack mrkdwn works (*bold*, `code`, <@U…> mentions).

    `edit=<ts>` REWRITES a message this identity already posted instead of adding
    another one — for fixing a note in place rather than following it with a
    correction the channel then has to read twice. Only Lucy's own messages can
    be edited, which is the same reason this action lives on the mini at all.

    `thread=<ts>` REPLIES INSTEAD OF POSTING (Megan 2026-08-25). #claudecorrections
    is one-thread-per-problem on purpose: Megan triages the channel by scanning
    top-level items and their reactions, so a top-level post is a claim that
    there is a NEW problem. A follow-up on something already in the channel —
    correcting an earlier note, saying an item is waiting on an upstream feed —
    is not new, and posting it at top level costs her a triage decision on a
    non-item. incident_thread's own alerts already reply into the thread; this
    is the same courtesy for a note typed by hand. The ts is the parent's, the
    one in its permalink (…/p1787568657523449 → 1787568657.523449).

    `users=U1,U2,...` IN PLACE OF THE CHANNEL sends a private group DM to those
    people (Lucy is added by Slack itself). conversations.open hands back the
    DM they already share, so repeating it never makes a second one. For a
    note only the owner, Megan and Eve should see (Eve 2026-10-06: Eveliz's
    SaraPlus code -- "tiene que ir a un DM privado con megan y evelyn").

    Not a report and not idempotent — it posts once per queued row. Queue it
    again and the channel gets a second copy."""
    raw = (args or "").strip()
    parts = raw.split(None, 1)
    to_users = (parts[0].lower().startswith("users=") if parts else False)
    if len(parts) < 2 or not (to_users or parts[0].upper().startswith("C")):
        return False, ("post_note needs '<channel_id> [thread=<ts>] <text>' "
                       "(channel id looks like C0BK5PRG259 — "
                       "#claudecorrections-and-requests), or "
                       "'users=U1,U2 <text>' for a group DM")
    channel, rest = parts[0].strip(), parts[1].strip()
    if to_users:
        ids = [u.strip() for u in channel.split("=", 1)[1].split(",") if u.strip()]
        if not ids or not all(re.fullmatch(r"U[A-Z0-9]{6,}", u) for u in ids):
            return False, ("users= wants Slack user ids like "
                           "U048WU3EUFJ,U04G5HJBGFN, got %r" % channel)
        try:
            from automations.shared import slack_metrics_post as smp
            channel = smp._client().conversations_open(
                users=",".join(ids))["channel"]["id"]
        except Exception as e:  # noqa: BLE001
            return False, (f"couldn't open the DM with {','.join(ids)} "
                           f"({type(e).__name__}: {str(e).splitlines()[0][:120]})")
    thread_ts = edit_ts = None
    for _ in range(2):          # thread= and edit= are mutually exclusive, but
        low = rest.lower()      # accept them in either position
        if not (low.startswith("thread=") or low.startswith("edit=")):
            break
        bits = rest.split(None, 1)
        opt, val = bits[0].split("=", 1)
        val = val.strip()
        rest = bits[1].strip() if len(bits) > 1 else ""
        # A ts Slack won't recognise silently becomes a TOP-LEVEL post, which is
        # exactly the noise the option exists to avoid — so reject it here
        # rather than let the channel gain a stray item. (chat.update is
        # stricter and errors, but there is no reason to spend the API call.)
        if not re.fullmatch(r"\d{10}\.\d{6}", val):
            return False, (f"{opt.lower()}= wants a Slack ts like "
                           f"1787568657.523449, got {val!r}")
        if opt.lower() == "thread":
            thread_ts = val
        else:
            edit_ts = val
    if thread_ts and edit_ts:
        return False, ("post_note takes thread= OR edit=, not both — an edit "
                       "already knows which thread its message is in")

    # UNWRAP THE QUEUE'S QUOTING (Megan 2026-08-25). `--enqueue` joins its
    # argv with shlex.join, so a note passed as one quoted argument arrives as
    # a single shlex TOKEN — and post_note, which takes the rest of the line
    # verbatim, used to post the surrounding quotes into the channel along with
    # it. Every other action that takes free text calls shlex.split; this one
    # can't, because splitting would shred the note into words. So: split, and
    # accept the result ONLY when it is exactly one token, which is precisely
    # the "whole note was quoted" case. Anything else (an unquoted multi-word
    # note, or text with an unbalanced apostrophe that makes shlex raise) keeps
    # the raw string, so mrkdwn, backticks and <@U…> mentions pass through
    # untouched.
    try:
        tokens = shlex.split(rest)
        if len(tokens) == 1:
            rest = tokens[0]
    except ValueError:
        pass

    text = rest.replace("\\n", "\n")
    if not text:
        return False, "post_note got an empty message"
    try:
        from automations.shared import slack_metrics_post as smp
        who = "?"
        try:
            who = smp._client().auth_test().get("user", "?")
        except Exception:  # noqa: BLE001
            pass
        # A line that is just '---' becomes a thin Slack divider between
        # sections (Eve 2026-12-03: topics in one post, split by a line).
        blocks = None
        if re.search(r"(?m)^---$", text):
            # a trailing '---' = a closing line, so the next post reads apart
            closing = bool(re.search(r"(?m)^---\s*\Z", text))
            chunks = [c.strip("\n") for c in re.split(r"(?m)^---$", text)]
            chunks = [c for c in chunks if c.strip()]
            text = "\n".join(chunks)
            blocks = []
            for i, c in enumerate(chunks):
                if i:
                    blocks.append({"type": "divider"})
                blocks.append({"type": "section",
                               "text": {"type": "mrkdwn", "text": c[:3000]}})
            if closing:
                blocks.append({"type": "divider"})
        if edit_ts:
            kw = {"channel": channel, "ts": edit_ts, "text": text}
            if blocks:
                kw["blocks"] = blocks
            smp._client().chat_update(**kw)
        else:
            kw = {"channel": channel, "text": text}
            if blocks:
                kw["blocks"] = blocks
            if thread_ts:
                kw["thread_ts"] = thread_ts
            smp._client().chat_postMessage(**kw)
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't post to {channel} "
                       f"({type(e).__name__}: {str(e).splitlines()[0][:120]})")
    if edit_ts:
        return True, f"edited {channel} message {edit_ts} as {who} ({len(text)} chars)"
    where = f"{channel} thread {thread_ts}" if thread_ts else channel
    return True, f"posted to {where} as {who} ({len(text)} chars)"


def _action_incident_resolve(args: str) -> tuple[bool, str]:
    """Close an OPEN incident thread in #claudecorrections-and-requests, from
    THIS machine's Slack identity.

      incident_resolve <key> [note]
        key   the id in the thread's own marker line, e.g.
              `_incident · failure-captainship_cancel_rate · open 2026-08-15_`
        note  optional one-liner appended under the ✅ (say WHY it's closed)

    WHY THIS EXISTS (2026-08-15). Several reports moved to "fill-but-flag": they
    do the whole job, merely NOTE a data gap, exit 0, and land INCOMPLETE via the
    run-manifest (captainship_cancel_rate, owners_metrics_churn e568bf9,
    vantura_board_audit 8fa4e2e). But `_close_carryover_incidents` in run.py only
    closes a thread for a report that reached **DONE**, and a soft INCOMPLETE
    never does while the data gap persists — so its thread stays open forever.
    That is exactly the "which of these is still real?" pile the incident threads
    were built to prevent, and until now nothing could close one by hand.

    RUN IT FROM THE MINI. `incident_thread.resolve` replies in the thread AND
    edits the parent post to ✅ — and chat.update only works on your OWN
    messages. The parents are posted by Lucy, so the same command from a laptop
    leaves the header still reading `open` while the reply says resolved
    ([[reference_lucy-slack-identity]], [[project_two-lucy-slack-accounts]]).

    Idempotent in the way that matters: a key with no OPEN incident returns a
    plain "nothing to close", never a second ✅ on a thread that already has one.
    """
    raw = (args or "").strip()
    if not raw:
        return False, ("incident_resolve needs a key (e.g. "
                       "failure-captainship_cancel_rate); an optional note "
                       "follows it")
    parts = raw.split(None, 1)
    key = parts[0].strip()
    note = parts[1].strip().replace("\\n", " ") if len(parts) > 1 else ""
    try:
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_thread "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # A REPORT ID is as valid here as an incident key. mark_working already took
    # both; this took only the key, so `incident_thread --resolve-report <id>`
    # handed off from a laptop arrived as a bare id and died on "no OPEN
    # incident for 'vantura-board-audit'" — the id is right, it just isn't the
    # key (`drop-vantura-board-audit`), and the laptop can't translate it: the
    # index that maps id → key lives on the machine that opened the thread.
    # The poller is a LONG-LIVED process and incident_thread caches the channel
    # history in a module global for the life of that process (_HISTORY_CACHE,
    # invalidated only after IT posts something). A thread another machine opened
    # after the poller booted is therefore invisible to the lookup below, which
    # fails as "no OPEN incident" while the post is sitting right there. Drop the
    # cache first — one extra conversations.history call per queued row, nothing
    # next to silently swallowing a :pending: or a ✅.
    #
    # NOT confirmed as the cause of the 2026-08-18 outage: 5 hand-offs failed that
    # day (drop-tableau-screenshots ×2, drop-tableau-screenshots-box,
    # org-sales-board, drop-org-sales-board) and a restart_poller did NOT clear
    # it, so something else is also wrong on that path. This closes a real
    # staleness hole; it is not the whole fix, and that outage is still open.
    inc._forget_history(inc.CHANNEL)
    # A key or a report id — resolve_any() tries the string LITERALLY first and
    # only then expands it. The old test was the prefix alone, which broke every
    # thread filed under a CUSTOM key (vantura-sales-week-hold, org-sales-board,
    # applicant-tracker-gaps): those have no family prefix, so a key copied
    # straight off its own marker line was treated as a report id, expanded to
    # `failure-<key>`, and died on "no OPEN incident" with the post right there.
    # (2026-08-19)
    try:
        if inc.resolve_any(key, note=note):
            told = True
        else:
            told = inc.resolve_report(key, note=note)
    except Exception as e:  # noqa: BLE001 — resolve() swallows its own, but the
        # import-time client build can still raise (no token on this machine).
        return False, (f"resolve failed ({type(e).__name__}: {str(e)[:100]})")
    if not told:
        return False, (f"no OPEN incident for {key!r} — copy the key from the "
                       f"thread's marker line (_incident · <key> · open …_); it "
                       f"may already be closed")
    return True, (f"closed {key} — replied in its own thread and marked the "
                  f"parent post resolved")


def _action_incident_working(args: str) -> tuple[bool, str]:
    """Mark an open incident thread as BEING WORKED ON — a :pending: reaction on
    its post in #claudecorrections-and-requests.

      incident_working <key|report_id> [note]

    WHY FROM THE MINI (Eve 2026-08-17): every message and reaction in that
    channel goes out as Lucy, and the mini is Lucy. A laptop reacting under a
    person's own name is exactly the ambiguity this is meant to remove — two
    people pick tickets off that channel, so ":pending: means someone is on it"
    only works if it always comes from the same place.

    The ✅ that closes the incident clears the :pending: on its own, so nothing
    has to remember to un-mark it."""
    raw = (args or "").strip()
    if not raw:
        return False, ("incident_working needs a key or report id (e.g. "
                       "b2b_metrics)")
    parts = raw.split(None, 1)
    key = parts[0].strip()
    note = parts[1].strip().replace("\\n", " ") if len(parts) > 1 else ""
    try:
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_thread "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # The poller is a LONG-LIVED process and incident_thread caches the channel
    # history in a module global for the life of that process (_HISTORY_CACHE,
    # invalidated only after IT posts something). A thread another machine opened
    # after the poller booted is therefore invisible to the lookup below, which
    # fails as "no OPEN incident" while the post is sitting right there. Drop the
    # cache first — one extra conversations.history call per queued row, nothing
    # next to silently swallowing a :pending: or a ✅.
    #
    # NOT confirmed as the cause of the 2026-08-18 outage: 5 hand-offs failed that
    # day (drop-tableau-screenshots ×2, drop-tableau-screenshots-box,
    # org-sales-board, drop-org-sales-board) and a restart_poller did NOT clear
    # it, so something else is also wrong on that path. This closes a real
    # staleness hole; it is not the whole fix, and that outage is still open.
    inc._forget_history(inc.CHANNEL)
    try:
        ok = inc.mark_working(key, note=note)
    except Exception as e:  # noqa: BLE001
        return False, f"mark_working failed ({type(e).__name__}: {str(e)[:100]})"
    if not ok:
        return False, (f"no OPEN incident for {key!r} — nothing to mark "
                       f"(it may already be closed)")
    return True, f"{key} marked :pending: — someone is on it"


def _action_incident_waiting(args: str) -> tuple[bool, str]:
    """Mark an open incident thread as WAITING ON ITS SOURCE — a
    :large_purple_circle: on its post, in place of :pending: / red.

      incident_waiting <key|report_id> [note]

    For a ticket a person has checked and found nothing to fix — the data just
    hasn't landed (Eve 2026-10-06: Tableau's B2B workbook hadn't loaded the
    week). Runs here for the same reason as incident_working: the mark has to be
    Lucy's, or it can never come off again."""
    raw = (args or "").strip()
    if not raw:
        return False, ("incident_waiting needs a key or report id (e.g. "
                       "b2b_metrics)")
    parts = raw.split(None, 1)
    key = parts[0].strip()
    note = parts[1].strip().replace("\\n", " ") if len(parts) > 1 else ""
    try:
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_thread "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # Long-lived poller, cached channel history — see incident_working.
    inc._forget_history(inc.CHANNEL)
    try:
        ok = inc.mark_waiting(key, note=note)
    except Exception as e:  # noqa: BLE001
        return False, f"mark_waiting failed ({type(e).__name__}: {str(e)[:100]})"
    if not ok:
        return False, (f"no OPEN incident for {key!r} — nothing to mark "
                       f"(it may already be closed)")
    return True, f"{key} marked purple — waiting on its source"


def _action_incident_triage(args: str) -> tuple[bool, str]:
    """Sort every OPEN incident into needs-you / Lucy / waiting, and put the one
    matching reaction on each post.

      incident_triage [--dry-run]

    WHY FROM THE MINI: same reason as incident_working — Slack only lets you
    remove your OWN reaction, so a circle added under a person's token can never
    be taken off when the state changes. Every mark in that channel is Lucy's or
    it is permanent.

    Read-only apart from the reactions and one line per state change: it never
    re-runs a report and never edits code."""
    dry = "--dry-run" in (args or "")
    try:
        from automations.shared import incident_triage as tri
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_triage "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # Same staleness hole as incident_working: the poller is long-lived and the
    # channel history is cached per process, so an incident another machine
    # opened after boot would be invisible to the scan.
    inc._forget_history(inc.CHANNEL)
    try:
        out = tri.run(dry_run=dry)
    except Exception as e:  # noqa: BLE001
        return False, f"triage failed ({type(e).__name__}: {str(e)[:100]})"
    if not out:
        return False, "triage did not run (not Lucy on this machine?)"
    need = out.get(tri.NEEDS_YOU) or []
    msg = "{} need you{} | {} with Lucy | {} waiting".format(
        len(need), (": " + ", ".join(need[:3])) if need else "",
        len(out.get(tri.LUCY) or []), len(out.get(tri.WAITING) or []))
    return True, ("DRY-RUN " + msg) if dry else msg


def _action_incident_unmark(args: str) -> tuple[bool, str]:
    """Take the :pending: / waiting mark back OFF an incident post — nobody is
    on it after all.

      incident_unmark <key|report_id>

    The incident's STATE is untouched: an open ticket stays open, it just stops
    claiming somebody has picked it up. Works on a closed post too.

    WHY IT HAS TO RUN HERE: Slack only lets you remove your OWN reaction, and
    these marks are Lucy's. The mini is Lucy — from a laptop this would try to
    remove a reaction that isn't there and change nothing.

    What it is for (Megan 2026-08-20): the 4am batch loads its code at 04:00 and
    keeps it in memory all morning, so a `git pull` mid-morning does NOT stop the
    running process from behaving the old way. `failure-credico_fetch` got a
    :pending: at 08:30 from code that had been fixed on disk an hour earlier.
    Also covers the ordinary case — somebody picked a ticket up, then put it
    down."""
    key = (args or "").strip().split(None, 1)[0] if (args or "").strip() else ""
    if not key:
        return False, ("incident_unmark needs a key or report id (e.g. "
                       "failure-credico_fetch)")
    try:
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_thread "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # Same long-lived-poller staleness as the two actions above: this process
    # caches channel history for its whole life, so a post opened after it booted
    # is invisible until the cache is dropped.
    inc._forget_history(inc.CHANNEL)
    try:
        ok = inc.mark_not_working(key)
    except Exception as e:  # noqa: BLE001
        return False, (f"mark_not_working failed ({type(e).__name__}: "
                       f"{str(e)[:100]})")
    if not ok:
        return False, (f"no post found for {key!r} — copy the key off the "
                       f"thread's marker line (_incident · <key> · … _)")
    return True, f"{key}: in-progress mark cleared — nobody is shown on it now"


def _action_incident_close_stranded(args: str) -> tuple[bool, str]:
    """Finish the parent edit on threads that are CLOSED but still read `open`.

      incident_close_stranded [--dry-run]

    WHY IT HAS TO RUN HERE, and why it needed an action at all: chat.update only
    touches your OWN posts. An incident opened by Lucy and fixed from a laptop
    gets its reply and its ✅, and the marker edit is REFUSED — the thread is
    genuinely closed, the parent says `open` forever, and every machine scanning
    that channel still counts it as open. incident_thread.close_stranded has
    existed for this since 2026-08-26 and even printed "run
    `lucy incident_close_stranded`" when it hit posts it didn't own — but that
    action was never registered, so the one instruction that finishes the job
    pointed at a command that did not exist. It does now.

    Narrow and idempotent, same as the underlying function: it only touches a
    parent that ALREADY carries the ✅ (or already says RESOLVED). It never
    posts, never replies, and never resolves anything that isn't resolved."""
    dry = "--dry-run" in (args or "")
    try:
        from automations.shared import incident_thread as inc
    except Exception as e:  # noqa: BLE001
        return False, (f"couldn't import incident_thread "
                       f"({type(e).__name__}: {str(e)[:90]})")
    # Same long-lived-poller staleness as the other incident actions: this
    # process caches channel history for its whole life.
    inc._forget_history(inc.CHANNEL)
    try:
        out = inc.close_stranded(dry_run=dry)
    except Exception as e:  # noqa: BLE001
        return False, (f"close_stranded failed ({type(e).__name__}: "
                       f"{str(e)[:100]})")
    closed, theirs = out.get("closed") or [], out.get("not_ours") or []
    what = "would close" if dry else "closed"
    msg = f"{what} {len(closed)}"
    if closed:
        msg += ": " + ", ".join(closed[:6])
    if theirs:
        msg += (f" · {len(theirs)} belong to another machine, run it there: "
                + ", ".join(theirs[:6]))
    if not closed and not theirs:
        msg = "nothing stranded — every closed thread's parent already reads resolved"
    return True, msg


def _action_run_bg_check_sync(args: str) -> tuple[bool, str]:
    """Run bg_check_sync NOW on THIS machine. Default = LIVE: writes col K, posts
    the weekly thread as Lucy, and corrects names to Sterling's spelling on the
    checklist AND in OwnerVille. Pass extra args to override, e.g. `--dry-run`
    (no writes/post), `--week 7/27/2026`, or `--ov-only "Name"` to touch exactly
    one OwnerVille profile."""
    import shlex
    extra = shlex.split(args) if (args or "").strip() else []
    if not extra:
        extra = ["--post", "--since-days", "30", "--ov", "--ov-apply"]
    # The OwnerVille pass drives a browser through the rep table, so a run that
    # meets several new hires takes minutes rather than seconds. 300s was
    # generous before that existed and would now be the thing that kills it
    # half way through.
    ok, out = _run_cmd([sys.executable, "-m", "automations.bg_check_sync.run", *extra],
                       timeout_s=900, log_name="bg-check-sync-run.log")
    lines = [ln for ln in (out or "").splitlines()
             if ("| roster" in ln or "[writes]" in ln or "[slack" in ln
                 or "[name-gate]" in ln
                 or "POST new" in ln or "EDIT existing" in ln or "fuzzy-match" in ln
                 or ln.strip() == "=== done ===")]
    return ok, (" · ".join(lines)[:400] or (out or "")[-300:])


def _action_box_backfill_pending(args: str) -> tuple[bool, str]:
    """Drop the Pending Orders image into TODAY's BOX thread and fix its header.

    For the day a section ships: the morning thread posted before the code
    existed, so it has no pending image and its header doesn't list one. Must
    run HERE, not from a laptop — a reply goes out under the token the machine
    holds, and Slack only lets the AUTHOR edit a message, so only the identity
    that posted the thread can correct the header.

    Default = LIVE (--post). Re-running is a no-op: it checks the thread for an
    existing pending image first. Pass `--date YYYY-MM-DD` for an older day, or
    `--owner-office "..."` when the day's pull is the shared all-offices file."""
    import shlex
    extra = shlex.split(args) if (args or "").strip() else []
    if not any(a in ("--post", "--dry-run") for a in extra):
        extra.append("--post")
    extra = [a for a in extra if a != "--dry-run"]
    ok, out = _run_cmd([sys.executable, "-m",
                        "automations.box_order_log.backfill_pending", *extra],
                       timeout_s=300, log_name="box-backfill-pending.log")
    lines = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
    return ok, (" · ".join(lines)[:400] or (out or "")[-300:])


def _action_focus_owner(args: str) -> tuple[bool, str]:
    """Re-scrape ONE (or a few) Focus Office ATT owner tab(s) from ownerville —
    the surgical fix for when the full daily_rep_breakdown finished but a single
    owner's ownerville scrape stalled (e.g. the Office-Access DataTables AJAX
    stall). Runs `run_all_owners --only "<names>" --daily-window`, which is:
      • --only         → MERGE semantics: ONLY the named tab(s) are touched; every
                         other owner tab AND their scrape_results status are
                         preserved (no checkpoint, always scrapes fresh).
      • --daily-window → weekday-safe incremental (re-scrape yesterday + today
                         only); NEVER a full-week wipe.
    Does NOT run daily.py — no Tableau/freeze/cosmetic pass, none of the
    ~90-130m job. Pass the owner tab name(s) exactly as they appear in the Sheet,
    e.g. `focus_owner "Carissa Ng"` (space or comma-separate a few: "A" "B")."""
    import shlex
    try:
        names = shlex.split(args or "")
    except ValueError:
        names = (args or "").split()
    only = ",".join(n for n in names if n.strip())
    if not only:
        return False, 'focus_owner needs an owner tab name, e.g. focus_owner "Carissa Ng"'
    # A stray HUMAN Chrome open on the mini single-instances with our patchright
    # Chrome and breaks the browser scrape. Close it first, like the orchestrator
    # (and rerun) do for browser reports. [[reference_chrome_collision_guard]]
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    cmd = [sys.executable, "-m", "automations.focus_office_att.run_all_owners",
           "--only", only, "--daily-window"]
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, res = _run_cmd(cmd, timeout_s=20 * 60,
                       log_name=f"focus-owner-{stamp}.log")
    return ok, res


def _action_probe_knocks(args: str) -> tuple[bool, str]:
    """READ-ONLY: scrape ONE office's knocks for ONE day and print what came
    back. Touches no Sheet, posts nothing to Slack — it runs
    `automations.rashad_metrics.knocks_pull` standalone, whose whole job is the
    preview (`_print_preview`).

      probe_knocks "<ownerville office>" [YYYY-MM-DD] [campaign=<id|none>]
        office  the name to IMPERSONATE — i.e. an office's `knocks_office` in
                office_metrics/offices.py, NOT its owner. Quote it.
                Use the word `master` for Raf's own office: his login IS
                office 11280, so he is not in the Office Access list and
                CANNOT be impersonated — probing him by name just returns
                "couldn't be found in ownerville" (2026-08-24). `master`
                runs total_knocks.pull instead, which is the exact path his
                daily report uses.
        date    default: yesterday (Central), same as the daily run.
        force   run even inside the gap_alerts selling window. REFUSED there
                by default: this takes the machine-wide ownerville session,
                and a slow probe silently eats Raf's boards (2026-09-02).
        campaign=<id>    pin a different TeleMapper campaign for this probe
        campaign=none    skip the pin entirely (what an NDS office gets in
                         weekly_knock_dispositions). Lets the "is the pin
                         blanking this office?" question be asked from the
                         laptop instead of needing a code change + deploy.

    Why this exists: when a daily metrics run posts "No data available", the log
    only says `0 rep(s)` — which reads identically whether (a) the office really
    logged nothing, (b) its roster moved, or (c) the scrape broke. Re-running the
    report to find out re-POSTS to the office's channel. This asks the same
    question with no side effects, and takes a DATE, so you can compare a
    suspect day against a known-good one:

      probe_knocks "Muhammad Waqar" 2026-07-30   → 7 rep(s), known good
      probe_knocks "Muhammad Waqar" 2026-08-04   → 0 rep(s), the day in question

    Read the full table with `lucy logtail probe-knocks-<office>`."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, ('probe_knocks needs an office name, e.g. '
                       'probe_knocks "Muhammad Waqar" 2026-08-04')
    office = parts[0].strip()
    date_arg = None
    campaign = None                      # None = leave the default pin alone
    force = False
    for raw in parts[1:]:
        arg = raw.strip()
        if arg.lower() in ("force", "--force"):
            force = True
            continue
        if arg.lower().startswith("campaign="):
            val = arg.split("=", 1)[1].strip()
            # 'none' / '' both mean DON'T pin — knocks_pull skips the pin on
            # an empty KNOCKS_CAMPAIGN_ID.
            campaign = "" if val.lower() in ("none", "off", "") else val
            continue
        date_arg = arg
    if date_arg:
        try:
            dt.datetime.strptime(date_arg, "%Y-%m-%d")
        except ValueError:
            return False, f"probe_knocks: date must be YYYY-MM-DD, got {date_arg!r}"

    # NOT DURING THE SELLING WINDOW, unless you say so on purpose.
    #
    # This action is read-only to the DATA and anything but read-only to the
    # SESSION. On 2026-09-02 one `probe_knocks "Jay Turnage"` broke Raf's live
    # gap_alerts twice inside an hour: it stranded the impersonation (his 2:05
    # board came out as another office's grid), and it held the machine-wide
    # ownerville lock for ten minutes, which ate the 2:30 and 2:40 boards
    # outright — gap_alerts waits 120s, then logs "SKIPPED this tick" and
    # exits 0, so a starved report looks healthy.
    #
    # A separate Chrome profile is NOT a separate session: every job restores
    # the same storage_state, so they share one server-side session and
    # impersonation lives there. See
    # [[reference_ownerville_one_session_per_machine]].
    #
    # `force` is the deliberate override, because sometimes the thing you need
    # to debug only happens while the field is out.
    if not force:
        try:
            from automations.gap_alerts import config as _gc
            _now = dt.datetime.now()
            if _gc.in_selling_window(_now):
                return False, (
                    "probe_knocks refused: it is %s, inside the gap_alerts "
                    "selling window, and this probe takes the machine-wide "
                    "ownerville session — a slow one silently eats Raf's "
                    "boards (2026-09-02). Run it after the window, or add "
                    "`force` to override on purpose."
                    % _now.strftime("%I:%M %p").lstrip("0"))
        except Exception:  # noqa: BLE001 — a guard must never block the action
            pass

    # Same guard the other browser actions use — a human Chrome left open on the
    # mini single-instances with patchright's and breaks the scrape.
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    master = office.lower() in ("master", "raf", "rafael hidalgo")
    module = ("automations.total_knocks.pull" if master
              else "automations.rashad_metrics.knocks_pull")
    cmd = [sys.executable, "-m", module]
    if date_arg:
        cmd.append(date_arg)
    env = {} if master else {"KNOCKS_OFFICE": office}
    if campaign is not None:
        env["KNOCKS_CAMPAIGN_ID"] = campaign
    slug = "".join(c if c.isalnum() else "-" for c in office).strip("-").lower()
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, res = _run_cmd(cmd, timeout_s=15 * 60,
                       log_name=f"probe-knocks-{slug}-{stamp}.log",
                       env=env or None)
    return ok, res


def _action_captainship_send_owner(args: str) -> tuple[bool, str]:
    """Mail ONE captainship report to ONE named address — the corrected-copy
    path, for the morning after a board went out wrong.

      captainship_send_owner <captain key> to=<addr> [cc=<addr>] [owner="Name"]
                             [note="..."] [prefix="..."] [date=YYYY-MM-DD]

        captain key  rafael, chan, wayne, … (captainship_drafts config.CAPTAINS)
        to=          REQUIRED. Where this copy goes. There is no form of this
                     action that reaches a captainship's real distribution
                     list — see below. Takes a comma-separated list, and
                     accepts display names: to="Chan Park <a@b.com>, Eve <c@d>".
        cc=          Cc, same shape. Headers only — the body is untouched.
        owner=       keep only this ICD's knock boards; every other owner in
                     the captainship is dropped the honest way
                     (`--drop-owner`: grey note, still counted in "N of M").
        note=        one bold line above the greeting, e.g. why this copy
                     exists. Defaults to a correction notice.
        prefix=      Subject prefix. Default NONE: the subject stays exactly
                     the morning's, because owners file these reports with
                     Gmail filters on the subject and a changed one can miss
                     the folder they read (Eve 2026-11-05). The note at the top
                     of the mail is what says it is an update.
        date=        rebuild for another day (default today).
        full=yes     rebuild the WHOLE report, Sales Board and Tableau
                     sections included. For a correction in those sections
                     (2026-11-05: the weekly totals left Wednesday out), where
                     the default knocks-only copy would drop the very tables
                     being corrected. Still mails only to=.

    WHY IT EXISTS. `lucy rerun captainship_drafts` cannot send: the registry
    gives that report `--dry-run` in base_args and rerun appends extra args
    AFTER it, so `--send` is silently outranked (run.py: `args.send and not
    args.dry_run`). That guard is right — the scheduled build must never mail —
    but it left NO route from the laptop to "this one owner got a wrong board,
    send him the fixed one", which is exactly what 2026-09-08 needed (Christian
    Esposito's 9/7 board mailed 2 reps of 22).

    WHY `to=` IS MANDATORY. The real send path is the review gate, which mails
    a block only after a human ✅. An action that could default to a captain's
    distro would be a second, unreviewed door to 145 people. This one can only
    ever reach the address typed into it.

    It reuses the knock PNGs already on disk (no `--fresh-knocks`), so the
    corrected board is the one a `rerun captainship_knocks … --fresh` just
    wrote, and it skips the Sheets/Tableau sections — those take sessions this
    copy has no business holding, and their notes say so in the mail.

    Read the full run with `lucy logtail captainship-send-<key>`."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, ('captainship_send_owner needs a captain key, e.g. '
                       'captainship_send_owner wayne to=someone@example.com '
                       'owner="Christian Esposito"')
    key = parts[0].strip().lower()
    opts: dict = {}
    for raw in parts[1:]:
        if "=" not in raw:
            return False, (f"captainship_send_owner: unknown argument {raw!r} "
                           "— expected to=/owner=/note=/prefix=/date=/full=")
        k, v = raw.split("=", 1)
        opts[k.strip().lower()] = v.strip()
    unknown = set(opts) - {"to", "cc", "owner", "note", "prefix", "date",
                           "full"}
    if unknown:
        return False, ("captainship_send_owner: unknown option(s) "
                       f"{sorted(unknown)}")
    to = opts.get("to", "")
    if "@" not in to:
        return False, ("captainship_send_owner needs to=<address> — this "
                       "action never falls back to a captain's real "
                       "distribution list.")
    date_arg = opts.get("date")
    if date_arg:
        try:
            dt.datetime.strptime(date_arg, "%Y-%m-%d")
        except ValueError:
            return False, ("captainship_send_owner: date must be YYYY-MM-DD, "
                           f"got {date_arg!r}")
    try:
        from automations.captainship_drafts import config as _ccfg
    except Exception as e:  # noqa: BLE001
        return False, f"captainship config unavailable: {type(e).__name__}: {e}"
    known = [c.key for c in _ccfg.CAPTAINS]
    if key not in known:
        return False, (f"unknown captain key {key!r}. known: "
                       + ", ".join(known))

    full = opts.get("full", "").lower()
    if full not in ("", "yes", "no"):
        return False, ("captainship_send_owner: full= takes yes or no, "
                       f"got {full!r}")
    full = full == "yes"
    cmd = [sys.executable, "-u", "-m", "automations.captainship_drafts.run",
           "--only", key, "--send", "--to", to]
    if full:
        # The whole report, rebuilt from the boards as they are now. --no-wait:
        # a correction comes after the fact, the morning fills are long done.
        cmd += ["--no-wait"]
        default_note = ("Updated report: this replaces this morning's "
                        "version.")
    else:
        # A knocks correction, not a rebuild of the whole report: those two
        # sections would take the Sheets/Tableau sessions, and the mail
        # already prints its own 'pending' note where they'd be.
        cmd += ["--skip-sheets", "--skip-tableau"]
        default_note = ("Updated report: this replaces the knock boards in "
                        "this morning's version.")
    if opts.get("prefix"):
        cmd += ["--subject-prefix", opts["prefix"]]
    cmd += ["--note", opts.get("note", default_note)]
    if opts.get("cc"):
        cmd += ["--cc", opts["cc"]]
    if date_arg:
        cmd += ["--date", date_arg]
    owner = opts.get("owner", "")
    if owner:
        # Drop every OTHER owner in this captainship, by name, from the roster
        # the capture itself reads — so "just his board" cannot drift from who
        # the report thinks the captainship holds.
        try:
            from automations.captainship_drafts.knock_dispo_images import (
                owner_names)
            names = list(owner_names(key) or [])
        except Exception as e:  # noqa: BLE001
            return False, ("couldn't read the captainship roster to drop the "
                           f"other owners: {type(e).__name__}: {e}")
        from automations.focus_office_att.aliases import _norm_name
        keep = [n for n in names if _norm_name(n) == _norm_name(owner)]
        if not keep:
            return False, (f"{owner!r} is not an owner in {key!r}: "
                           + ", ".join(names))
        for n in names:
            if _norm_name(n) != _norm_name(owner):
                cmd += ["--drop-owner", n]

    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, res = _run_cmd(cmd, timeout_s=45 * 60,
                       log_name=f"captainship-send-{key}-{stamp}.log")
    return ok, (f"to {to} · " + res)


def _action_harvest_zones(args: str) -> tuple[bool, str]:
    """READ-ONLY: read each captainship ICD's street address and print the
    timezone it implies. Touches no Sheet, posts nothing, mails nobody — it runs
    `automations.captainship_night_knocks.harvest_zones`, whose whole job is to
    produce the table the night knock send needs.

      harvest_zones                    every ICD in every captainship (~44)
      harvest_zones --only rafael      one captainship
      harvest_zones --icd "Aya Mohamed"

    Why this exists: Raf asked (2026-09-07) for the daily knocking sheet mailed
    to the captainships at 9 PM LOCAL, one thread per captain filled in as each
    timezone finishes its day. Nothing in the repo knows where an ICD is —
    office_metrics has eleven addresses, the captainships run ~44 — and
    ownerville's `timezoneFullName` describes the LOGGED-IN ACCOUNT, not the
    office (proven across 21 impersonations 2026-08-25). The office's own
    address IS readable under impersonation, so this reads it.

    RUN IT ON LUCY 3. It takes the machine-wide ownerville session for ~45
    minutes, and gap_alerts posts Raf's boards off LUCY 1's session every 15
    minutes until 10 PM — the same collision that ate two of his boards on
    2026-09-02 when a probe ran on the mini mid-window. Two machines CAN
    impersonate the same account at once, which is the whole reason
    captainship_knocks lives on Lucy 3. What it DOES collide with there is
    knocks_intraday's own slots (2:00 / 5:15 PM and the 9 PM boards, Lucy 3), so
    leave a clear hour before one of those.

    Read the full table with `lucy logtail harvest-zones-<stamp>`."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    # Same guard the other browser actions use — a human Chrome left open
    # single-instances with patchright's and breaks the scrape.
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
        freed = chrome_guard.unstick_profile()
        if freed:
            print(f"  (freed the browser profile: orphan Chrome {freed})",
                  flush=True)
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    cmd = [sys.executable, "-u", "-m",
           "automations.captainship_night_knocks.harvest_zones"] + parts
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    # 75 min: ~44 impersonations in single file at ~45s each, plus headroom for
    # the ones that fail slowly. The 3-line result cell is useless here — the
    # paste-ready table is the whole point — so read the log.
    ok, res = _run_cmd(cmd, timeout_s=75 * 60,
                       log_name=f"harvest-zones-{stamp}.log")
    return ok, res


def _action_campaign_scan(args: str) -> tuple[bool, str]:
    """READ-ONLY: which offices run MORE THAN ONE campaign — i.e. who CANNOT be
    enrolled for daily dispositions yet. Runs
    `automations.disposition_signup.campaign_scan`, which impersonates each
    granted office, reads its campaigns off an unpinned p=89, and exits
    impersonation. No Sheet, no Slack, nothing written to ownerville.

      campaign_scan                     the full list, after-hours guarded
      campaign_scan "Jay Turnage"       just one office (substring match)
      campaign_scan limit=5             the first 5, for a smoke test
      campaign_scan force               run even inside the selling window

    Why it must run HERE and not from the laptop: it needs a live ownerville
    session, and a laptop runs no session holder — its
    .ownerville_storage_state.json only ages, so the scan dies on
    "session expired or missing" before it reads a single office
    (2026-09-03, the run that prompted this action).

    Why `force` is not the default: the full ~90-office scan takes 30-45
    minutes and holds the machine-wide ownerville session for all of it (one
    office at a time — it takes and releases the gap_alerts lock per office, so
    a tick waits seconds, not half an hour). Inside the selling window that
    still costs Raf boards, so the underlying script refuses to start there and
    exits 2. `force` drops --after-hours on purpose.

    Read the full table with `lucy logtail campaign-scan-<stamp>`; the report
    also lands in output/disposition-campaign-scan-<date>.md and .json."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    only = ""
    limit = None
    force = False
    bare: list[str] = []
    for raw in parts:
        arg = raw.strip()
        if not arg:
            continue
        if arg.lower() in ("force", "--force"):
            force = True
            continue
        if arg.lower().startswith("limit="):
            val = arg.split("=", 1)[1].strip()
            if not val.isdigit():
                return False, f"campaign_scan: limit must be a number, got {val!r}"
            limit = val
            continue
        if arg.lower().startswith("only="):
            only = arg.split("=", 1)[1].strip()
            continue
        # A bare name is the office. JOINED, not overwritten: an unquoted
        # `campaign_scan Jay Turnage` used to scan `--only Turnage` — the last
        # word silently won, and a substring match on a surname is exactly the
        # kind of wrong answer nobody double-checks.
        bare.append(arg)
    if bare and not only:
        only = " ".join(bare)
    # Same guard the other browser actions use — a human Chrome left open on the
    # mini single-instances with patchright's and breaks the scrape.
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    cmd = [sys.executable, "-m", "automations.disposition_signup.campaign_scan"]
    if not force:
        cmd.append("--after-hours")
    if only:
        cmd += ["--only", only]
    if limit:
        cmd += ["--limit", limit]
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    return _run_cmd(cmd, timeout_s=90 * 60,
                    log_name=f"campaign-scan-{stamp}.log")


def _action_set_dd_bot_token(args: str) -> tuple[bool, str]:
    """Install/refresh Jiraiya's Slack BOT token (xoxb-) on THIS machine at
    ~/.config/recruiting-report/dd-bot-token — the file due_diligence.watch._client()
    reads. Jiraiya is the always-on Socket Mode listener that serves BOTH the /dd
    popup AND the Weekly Promotion Check-In buttons, so the mini needs this token to
    run the listener at all. Backs up any existing token, verifies via auth_test,
    NEVER echoes the token.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell once this shows 'done'."""
    import shutil
    token = (args or "").strip()
    if not token.startswith("xoxb-"):
        return False, "set_dd_bot_token needs Jiraiya's BOT token (starts with 'xoxb-') as the Args"
    path = Path.home() / ".config" / "recruiting-report" / "dd-bot-token"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"dd-bot-token.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    try:
        path.write_text(token, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    try:
        from automations.due_diligence.watch import _client
        who = _client().auth_test()
    except Exception as e:  # noqa: BLE001
        return True, (f"token written to {path} but auth_test errored "
                      f"({type(e).__name__}: {str(e).splitlines()[0][:110]})")
    if not who.get("ok"):
        return False, f"token written but auth_test not ok: {str(who)[:120]}"
    return True, (f"Jiraiya bot token installed + verified: authed as "
                  f"{who.get('user')} ({who.get('user_id')}) in team {who.get('team')}")


def _action_set_dd_app_token(args: str) -> tuple[bool, str]:
    """Install/refresh Jiraiya's Slack APP-LEVEL token (xapp-) on THIS machine at
    ~/.config/recruiting-report/dd-app-token — needed for Socket Mode. App tokens
    open the socket rather than call Web API, so this validates the prefix + writes
    (no auth_test). Backs up any existing token, NEVER echoes it.

    Note: the token transits the control Sheet's Args cell to get here — redact
    that cell once this shows 'done'."""
    import shutil
    token = (args or "").strip()
    if not token.startswith("xapp-"):
        return False, "set_dd_app_token needs Jiraiya's APP-LEVEL token (starts with 'xapp-') as the Args"
    path = Path.home() / ".config" / "recruiting-report" / "dd-app-token"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't create {path.parent}: {str(e).splitlines()[0][:120]}"
    if path.exists():
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"dd-app-token.bak.{stamp}")
        except Exception:  # noqa: BLE001
            pass
    try:
        path.write_text(token, encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path}: {str(e).splitlines()[0][:120]}"
    return True, (f"Jiraiya app-level token installed at {path} ({len(token)} chars) "
                  "— Socket Mode ready. Reload the listener: "
                  "`lucy rerun install_jiraiya_bot_agent`.")


def _action_run_b2b_dispositions(args: str) -> tuple[bool, str]:
    """Run the B2B Dispositions capture on THIS machine (Lucy 2 — where Carlos's
    OwnerVille B2B campaigns live). Default = --preview (DM the shots to Megan,
    post nothing) so a bare enqueue is always safe; pass args to override:
      run_b2b_dispositions --which all --dry-run   # capture only, no Slack
      run_b2b_dispositions --which hourly --preview # DM Megan the 2 hourly shots
      run_b2b_dispositions --which all --final --send  # LIVE to the channels
    A stray human Chrome on the mini breaks the patchright scrape, so close it
    first like the orchestrator does for browser reports."""
    import shlex
    extra = shlex.split(args) if (args or "").strip() else []
    if not extra:
        extra = ["--which", "all", "--preview"]
    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, out = _run_cmd([sys.executable, "-m", "automations.b2b_dispositions.run",
                        *extra], timeout_s=25 * 60,
                       log_name=f"b2b-dispositions-{stamp}.log")
    # Surface the per-shot summary lines (capture path + any full-page/campaign
    # flags) and the final status, trimmed to fit the result cell.
    lines = [ln for ln in (out or "").splitlines()
             if (ln.strip().startswith("[") or "⚠" in ln
                 or "territories" in ln or "PREVIEW" in ln or "DRY-RUN" in ln
                 or ln.startswith("Posted"))]
    return ok, (" · ".join(lines)[:450] or (out or "")[-300:])


def _action_sendimage_diag(args: str) -> tuple[bool, str]:
    """Try several AppleScript attachment forms at ONE number, each labelled.

    Args:  <phone> [image path]   (default image = today's hourly AT&T shot)

    Sending an image through Messages is the one step that fails SILENTLY:
    osascript returns success and the attachment never arrives, which is what
    happened on the first live disposition text (2026-08-04) and, in hindsight,
    is why the Texas de Brazil image sends were never actually landing either.
    Since nothing errors, the only way to learn which form works is to fire each
    one at a single willing recipient with a label in front of it and ask which
    labels showed up. Deliberately 1:1 — never point this at a group.

    Each variant sends a text tag first, then the image, so a missing image is
    attributable to a specific form rather than to the whole run."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "sendimage_diag needs a phone number"
    phone = _normalize_us_phone(parts[0])
    if len(parts) > 1:
        img = Path(parts[1])
    else:
        from automations.b2b_dispositions import run as bd_run
        img = (bd_run.OUTPUT_DIR / dt.date.today().isoformat() / "hourly_at-t.png")
    if not img.exists():
        return False, f"no image at {img}"
    p = str(img).replace("\\", "\\\\").replace('"', '\\"')

    # RESOLVE the 1:1 chat id — never construct it. The first run of this diag
    # guessed "iMessage;-;+1XXX" and Messages answered "Can't get chat id …",
    # which made the two chat-id variants look like failures when the test itself
    # was malformed. Those are the variants that matter, because the group send
    # addresses a chat id too.
    ok_c, found = _osascript(
        'tell application "Messages"\n'
        '  set res to ""\n'
        '  repeat with c in chats\n'
        '    try\n'
        f'      if (id of c) contains "{phone}" then set res to res & (id of c) & linefeed\n'
        '    end try\n'
        '  end repeat\n'
        '  return res\n'
        'end tell', timeout=120)
    ids = [x.strip() for x in (found or "").splitlines() if x.strip()] if ok_c else []
    if not ids:
        return False, (f"no existing 1:1 chat with {phone} on this machine — send "
                       "that number a plain text first so the thread exists, then "
                       "re-run")
    chat_id = ids[0].replace("\\", "\\\\").replace('"', '\\"')

    def _tag(n: int, how: str) -> tuple[bool, str]:
        return _osascript(
            'tell application "Messages"\n'
            '  set svcId to id of 1st service whose service type = iMessage\n'
            f'  send "IMG TEST v{n} — {how}" to buddy "{phone}" of service id svcId\n'
            'end tell', timeout=120)

    variants = [
        # v1: exactly what the disposition send used (POSIX file, inside tell,
        # addressed to a chat id). This is the one that silently did nothing.
        (1, "POSIX file -> chat id",
         'tell application "Messages"\n'
         f'  set theChat to a reference to chat id "{chat_id}"\n'
         f'  send (POSIX file "{p}") to theChat\n'
         'end tell'),
        # v2: coerce to an alias OUTSIDE the tell block — the form most commonly
        # reported as the one that still works on recent macOS.
        (2, "alias outside tell -> chat id",
         f'set f to (POSIX file "{p}") as alias\n'
         'tell application "Messages"\n'
         f'  set theChat to a reference to chat id "{chat_id}"\n'
         '  send f to theChat\n'
         'end tell'),
        # v3: address a buddy instead of a chat. swag believes this can't work;
        # worth one datapoint rather than another inherited assumption.
        (3, "POSIX file -> buddy",
         'tell application "Messages"\n'
         '  set svcId to id of 1st service whose service type = iMessage\n'
         f'  send (POSIX file "{p}") to buddy "{phone}" of service id svcId\n'
         'end tell'),
        # v4: alias + buddy.
        (4, "alias outside tell -> buddy",
         f'set f to (POSIX file "{p}") as alias\n'
         'tell application "Messages"\n'
         '  set svcId to id of 1st service whose service type = iMessage\n'
         f'  send f to buddy "{phone}" of service id svcId\n'
         'end tell'),
    ]

    out = []
    for n, how, script in variants:
        _tag(n, how)
        time.sleep(3)
        ok, res = _osascript(script, timeout=180)
        out.append(f"v{n}({how.split(' -> ')[0]}): "
                   + ("no error" if ok else f"ERROR {res[:60]}"))
        time.sleep(12)   # let Messages finish the upload before the next one
    return True, (f"sent 4 labelled attempts + image {img.name} to {phone} "
                  f"(chat id {chat_id[:34]}…) · " + " · ".join(out)
                  + " · ASK THE RECIPIENT which v#'s IMAGE actually arrived — "
                    "'no error' here does NOT mean it was delivered")


def _action_sendimage_fmt(args: str) -> tuple[bool, str]:
    """Does Messages reject the IMAGE ITSELF rather than the send?

    Args:  <phone> [image path]

    Every AppleScript addressing form failed identically (8 labels delivered, 0
    images), which points away from "how we send" and toward "what we send".
    Texas de Brazil never handed Messages a raw artifact either — it rendered
    fresh RGB PNGs at 100 dpi and trimmed them. Our disposition shots are
    Playwright screenshots stitched by PIL: likely RGBA, and very tall.

    So this sends the SAME picture four ways — as captured, flattened to RGB,
    as JPEG, and downscaled — and reports each file's real mode/dimensions/bytes.
    Whichever labels arrive with a picture tells us the constraint. 1:1 only."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "sendimage_fmt needs a phone number"
    phone = _normalize_us_phone(parts[0])
    if len(parts) > 1:
        src = Path(parts[1])
    else:
        from automations.b2b_dispositions import run as bd_run
        src = (bd_run.OUTPUT_DIR / dt.date.today().isoformat() / "hourly_at-t.png")
    if not src.exists():
        return False, f"no image at {src}"

    try:
        from PIL import Image
    except ImportError:
        return False, "Pillow not installed on this machine"

    im = Image.open(src)
    facts = "src mode=%s size=%dx%d bytes=%d" % (
        im.mode, im.size[0], im.size[1], src.stat().st_size)

    work = src.parent
    made = []   # (label, path)
    made.append(("c1 as-captured", src))

    rgb = im.convert("RGB")
    p2 = work / "fmt_rgb.png"
    rgb.save(p2)
    made.append(("c2 flattened RGB png", p2))

    p3 = work / "fmt.jpg"
    rgb.save(p3, "JPEG", quality=85)
    made.append(("c3 jpeg", p3))

    # Very tall images are the other suspect: a stitched rep-list + gap card can
    # run thousands of pixels down, and Messages is fussy about extreme ratios.
    small = rgb.copy()
    small.thumbnail((900, 1600))
    p4 = work / "fmt_small.jpg"
    small.save(p4, "JPEG", quality=85)
    made.append(("c4 jpeg <=900x1600", p4))

    out = []
    for label, path in made:
        p = str(path).replace("\\", "\\\\").replace('"', '\\"')
        info = ""
        try:
            with Image.open(path) as x:
                info = "%s %dx%d %dkb" % (x.mode, x.size[0], x.size[1],
                                          path.stat().st_size // 1024)
        except Exception:  # noqa: BLE001
            pass
        _osascript(
            'tell application "Messages"\n'
            '  set svcId to id of 1st service whose service type = iMessage\n'
            f'  send "FMT {label} — {info}" to buddy "{phone}" of service id svcId\n'
            'end tell', timeout=120)
        time.sleep(3)
        ok, res = _osascript(
            f'set f to (POSIX file "{p}") as alias\n'
            'tell application "Messages"\n'
            '  set svcId to id of 1st service whose service type = iMessage\n'
            f'  send f to buddy "{phone}" of service id svcId\n'
            'end tell', timeout=180)
        out.append("%s: %s" % (label.split()[0], "no error" if ok else "ERR"))
        time.sleep(12)
    return True, (facts + " · " + " · ".join(out)
                  + " · ASK which FMT label came WITH a picture")


def _action_sendimage_loc(args: str) -> tuple[bool, str]:
    """Is Messages simply unable to READ the file where we keep it?

    Args:  <phone> [image path]

    Addressing form didn't matter; image format didn't matter. The remaining
    difference between our sends and a human's is WHERE the file lives: ours sit
    under the repo's output/ tree, and Messages is a sandboxed app. A sandboxed
    app that can't read a path drops the attachment and reports nothing — which
    is exactly the symptom (text delivers, picture never appears, no error).

    Copies the same picture into progressively more 'normal' locations and sends
    each labelled. Whichever arrives tells us where captures have to be staged."""
    import shlex
    import shutil
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "sendimage_loc needs a phone number"
    phone = _normalize_us_phone(parts[0])
    if len(parts) > 1:
        src = Path(parts[1])
    else:
        from automations.b2b_dispositions import run as bd_run
        src = (bd_run.OUTPUT_DIR / dt.date.today().isoformat() / "hourly_at-t.png")
    if not src.exists():
        return False, f"no image at {src}"

    home = Path.home()
    targets = [
        ("L1 repo output (current)", src),
        ("L2 home folder", home / "lucy_img_test.png"),
        ("L3 Pictures", home / "Pictures" / "lucy_img_test.png"),
        ("L4 Downloads", home / "Downloads" / "lucy_img_test.png"),
        ("L5 tmp", Path("/tmp") / "lucy_img_test.png"),
    ]
    out = []
    for label, path in targets:
        try:
            if path != src:
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, path)
                try:
                    os.chmod(path, 0o644)
                except Exception:  # noqa: BLE001
                    pass
        except Exception as e:  # noqa: BLE001
            out.append(f"{label.split()[0]}: copy failed {str(e)[:40]}")
            continue
        p = str(path).replace("\\", "\\\\").replace('"', '\\"')
        _osascript(
            'tell application "Messages"\n'
            '  set svcId to id of 1st service whose service type = iMessage\n'
            f'  send "LOC {label}" to buddy "{phone}" of service id svcId\n'
            'end tell', timeout=120)
        time.sleep(3)
        ok, res = _osascript(
            f'set f to (POSIX file "{p}") as alias\n'
            'tell application "Messages"\n'
            '  set svcId to id of 1st service whose service type = iMessage\n'
            f'  send f to buddy "{phone}" of service id svcId\n'
            'end tell', timeout=180)
        out.append("%s: %s" % (label.split()[0], "no error" if ok else "ERR " + res[:40]))
        time.sleep(12)
    return True, (" · ".join(out) + " · ASK which LOC label came WITH a picture")


def _action_fda_check(args: str) -> tuple[bool, str]:
    """READ-ONLY: does THIS process have Full Disk Access? Sends nothing.

    Text sends work and attachments silently vanish. The two need different
    things: scripting Messages needs Automation (granted 2026-08-03), but an
    attachment makes Messages copy the file into ~/Library/Messages/Attachments,
    which is TCC-protected. If the poller lacks Full Disk Access that copy fails
    and the picture is dropped with no error — matching every result so far
    (addressing form, image format and file location all ruled out).

    ~/Library/Messages/chat.db is the standard FDA probe: readable = granted."""
    import sqlite3
    db = Path.home() / "Library" / "Messages" / "chat.db"
    # The path a human must actually add. `.venv/bin/python` is a SYMLINK, and
    # macOS registers the resolved binary — adding the link can silently grant
    # nothing. It also lives in a dot-directory the file picker hides by default,
    # so hand over the real target instead.
    out = [f"interpreter: {sys.executable}",
           f"resolved: {os.path.realpath(sys.executable)}",
           f"chat.db exists: {db.exists()}"]
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=10)
        con.execute("SELECT COUNT(*) FROM chat").fetchone()
        con.close()
        out.append("FULL DISK ACCESS: GRANTED for this process")
        out.append("=> FDA is NOT the reason attachments are being dropped")
    except Exception as e:  # noqa: BLE001
        out.append(f"FULL DISK ACCESS: DENIED ({type(e).__name__}: {str(e)[:80]})")
        out.append("=> LIKELY CAUSE. A human at Lucy 2: System Settings ▸ Privacy "
                   "& Security ▸ Full Disk Access ▸ + ▸ add the poller's python "
                   "(the same binary the LaunchAgent runs), then restart_poller.")
    return True, " · ".join(out)


def _action_stage_img_test(args: str) -> tuple[bool, str]:
    """Write a one-command image-send test for a HUMAN to run in Terminal.

    Args:  <phone> [image path]

    Terminal is already in Lucy 2's Full Disk Access list (switched off) and
    already holds the Automation grant from 2026-08-03. Flipping that one toggle
    gives a single process BOTH permissions — so running this script from
    Terminal isolates the question we can't answer from here: is Full Disk Access
    what's swallowing the attachment, or is AppleScript unable to send images on
    this macOS at all (which is what swag_welcome concluded)?

    Cheaper and far less error-prone than adding a symlinked binary out of a
    hidden .venv directory through the file picker. Writes the script only;
    sends nothing itself."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "stage_img_test needs a phone number"
    phone = _normalize_us_phone(parts[0])
    if len(parts) > 1:
        img = Path(parts[1])
    else:
        from automations.b2b_dispositions import run as bd_run
        img = (bd_run.OUTPUT_DIR / dt.date.today().isoformat() / "hourly_at-t.png")
    if not img.exists():
        return False, f"no image at {img}"

    script = Path.home() / "img_test.applescript"
    script.write_text(
        '-- Sends one picture to %s from this machine\'s iMessage account.\n'
        '-- Run from Terminal AFTER switching Terminal on in Full Disk Access.\n'
        'set f to (POSIX file "%s") as alias\n'
        'tell application "Messages"\n'
        '  set svcId to id of 1st service whose service type = iMessage\n'
        '  send "TERMINAL TEST — picture should follow" to buddy "%s" of service id svcId\n'
        '  delay 2\n'
        '  send f to buddy "%s" of service id svcId\n'
        'end tell\n' % (phone, img, phone, phone), encoding="utf-8")
    return True, (f"staged {script} (image {img.name}) · AT LUCY 2: switch Terminal "
                  "ON in Full Disk Access, open Terminal, paste:  osascript "
                  f"~/img_test.applescript  · then check {phone} for the PICTURE")


def _action_shortcuts_probe(args: str) -> tuple[bool, str]:
    """READ-ONLY: what Shortcuts exist on this machine, and is the CLI usable?

    The Shortcuts route is the fallback for sending pictures, since AppleScript
    attachments never arrive here. swag_welcome drives a Shortcut named
    'Alphalete Swag Card' the same way. Before building anything on that, find
    out whether the `shortcuts` CLI works on Lucy 2 and whether that Shortcut
    (or any) is present — it was built on a different Mac, and a Shortcut can
    only be created by a human in the Shortcuts app.

    Sends nothing."""
    try:
        proc = subprocess.run(["shortcuts", "list"], capture_output=True,
                              text=True, timeout=30)
    except FileNotFoundError:
        return False, "no `shortcuts` CLI on this machine (needs macOS 12+)"
    except Exception as e:  # noqa: BLE001
        return False, f"shortcuts list failed: {str(e)[:120]}"
    if proc.returncode != 0:
        return False, ("shortcuts list exited %d: %s"
                       % (proc.returncode, (proc.stderr or "").strip()[:160]))
    names = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    swag = [n for n in names if "swag" in n.lower()]
    return True, ("%d shortcut(s): %s%s · swag card present: %s"
                  % (len(names), ", ".join(names[:12]),
                     " …" if len(names) > 12 else "",
                     swag[0] if swag else "NO — a human must build one in the "
                     "Shortcuts app on Lucy 2"))


def _action_reveal_python(args: str) -> tuple[bool, str]:
    """Open Finder on THIS machine with the poller's own interpreter selected.

    Granting Full Disk Access means dragging that exact binary into the list,
    and it lives in `.venv/bin/` — a dot-directory the file picker hides, which
    is precisely where the person at Lucy 2 got stuck (Cmd+Shift+G appeared to
    do nothing because the picker had not opened yet). `open -R` sidesteps all
    of it: Finder opens with the file highlighted and it can be dragged straight
    into System Settings.

    Reports the path too, so it can be pasted if the reveal is missed. Opens a
    window on the machine; sends nothing and changes nothing."""
    target = os.path.realpath(sys.executable)
    try:
        subprocess.run(["open", "-R", target], capture_output=True, timeout=20)
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't reveal {target}: {str(e)[:120]}"
    return True, (f"Finder is now open on this machine with {Path(target).name} "
                  f"selected · full path: {target} · AT LUCY 2: drag that "
                  "highlighted file into System Settings ▸ Privacy & Security ▸ "
                  "Full Disk Access, switch it ON, and remove the earlier "
                  "python3.9 entry (wrong binary)")


def _action_text_dispositions(args: str) -> tuple[bool, str]:
    """Text one captured disposition posting to its campaign's iMessage group.

    Args:  <manifest filename> [YYYY-MM-DD]   e.g.
           text_dispositions text_manifest_hourly_3-00-pm.json

    THIS ACTION EXISTS FOR ONE REASON: permission. macOS grants "control
    Messages" per executable identity. THIS poller earned that grant on
    2026-08-03 when a human clicked Allow at Lucy 2. The scheduled
    b2b-dispositions job is a different identity (launchd runs it through
    /bin/bash on a wrapper) and has never been authorized — sending from there
    would pop a consent dialog on a machine nobody is sitting at, hang five
    minutes, and fail, every hour. So the capture job writes a manifest and
    queues this; the send happens here, inside the already-permitted process.

    The manifest names the groups by NAME; text_post re-resolves them at send
    time, so a membership change can't leave us texting a dead thread."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, ("text_dispositions needs a manifest filename (e.g. "
                       "text_manifest_hourly_3-00-pm.json)")
    name = parts[0]
    day = parts[1] if len(parts) > 1 else dt.date.today().isoformat()

    from automations.b2b_dispositions import run as bd_run
    from automations.b2b_dispositions import text_post as tp
    path = bd_run.OUTPUT_DIR / day / name
    if not path.exists():
        return False, f"no manifest {name!r} under {path.parent}"

    try:
        res = tp.send_manifest(path, dry_run=False)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:220]}"
    if res.get("skipped"):
        return True, f"already sent ({res['skipped']}) — not re-texting"
    sent = res.get("sent") or []
    lines = ["%s -> %s (%s imgs)" % (s.get("campaign"), s.get("group"),
                                     len(s.get("sent_images") or []))
             for s in sent]
    if res.get("errors"):
        return False, "FAILED: " + " · ".join(res["errors"])[:300]
    return True, ("texted %d group(s): " % len(sent)) + " · ".join(lines)


def _action_text_obcl(args: str) -> tuple[bool, str]:
    """Text the OBCL picture to the "ORIENTATION CREW - Real" group.

    Args:  <png filename> [<png> ...] [--dry-run]
           e.g.  text_obcl obcl_2026-09-22_1400_1.png obcl_2026-09-22_1400_2.png

    Queued by obcl_ov_sweep after an hourly pass whose picture CHANGED (Megan
    2026-09-21). Sent from here, not from the sweep, for the usual reason: only
    this poller holds the macOS "control Messages" grant. Idempotent via a
    .sent marker next to the PNG, so a queue retry never double-texts."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, "text_obcl needs a png filename"
    from automations.obcl_ov_sweep import snapshot
    try:
        pngs = [x for x in parts if not x.startswith("--")]
        res = snapshot.send(pngs, dry_run="--dry-run" in parts)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:220]}"
    if res.get("skipped"):
        return True, f"already sent at {res['skipped']} — not re-texting"
    if not res.get("ok"):
        return False, f"not sent: {str(res)[:260]}"
    return True, (f"texted {' '.join(pngs)} to {res.get('resolved_name')!r} "
                  f"({res.get('participants')} people)"
                  + (" [DRY RUN]" if res.get("dry_run") else ""))


def _action_text_tracker(args: str) -> tuple[bool, str]:
    """Text one Tableau Country Tracker board to its iMessage group(s).

    Args:  <tracker id> [extra flags]   e.g.
           text_tracker b2b_att_country            -> LIVE send (default)
           text_tracker b2b_box --dry-run          -> capture + resolve, no text

    Same permission story as text_dispositions: macOS grants "control Messages"
    per executable identity, and only THIS poller earned the grant (2026-08-03).
    The mini queues this the moment the board posts to Slack; the poller runs
    tracker_texts.run as a SUBPROCESS, which inherits the grant and does both the
    Tableau capture and the send. Idempotent per (tracker, day) via a .sent marker
    inside tracker_texts, so the control queue's retries never double-text a group.

    Default is LIVE (--send) because the trigger only ever queues a real send; a
    dry-run for verification is opt-in by passing --dry-run in the args."""
    import shlex
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return False, ("text_tracker needs a tracker id (e.g. "
                       "text_tracker b2b_att_country)")
    tracker = parts[0]
    extra = parts[1:]
    # Default to a real send; an explicit --dry-run in the args overrides it.
    if not any(f in ("--send", "--dry-run") for f in extra):
        extra = extra + ["--send"]

    try:
        from automations.day_orchestrator import chrome_guard
        chrome_guard.close_stray_chrome()
    except Exception:  # noqa: BLE001 — a guard must never crash the run
        pass

    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    ok, out = _run_cmd([sys.executable, "-m", "automations.tracker_texts.run",
                        "--tracker", tracker, *extra], timeout_s=15 * 60,
                       log_name=f"tracker-texts-{tracker}-{stamp}.log")
    lines = [ln for ln in (out or "").splitlines()
             if ("TEXT" in ln or "skipped" in ln or "ERROR" in ln
                 or "FAILED" in ln or ln.strip().startswith("image"))]
    return ok, (" · ".join(lines)[:450] or (out or "")[-300:])


def _action_install_b2b_dispositions(args: str) -> tuple[bool, str]:
    """Install the two B2B Dispositions launchd agents on THIS machine (Lucy 2):
    the hourly (12-6pm) and the 6:30 final. Idempotent — reinstalling re-locks the
    plist. `git pull` (update) must have landed the plists first."""
    from automations.day_orchestrator import install_agent
    out = []
    ok_all = True
    for label in ("b2b-dispositions-hourly", "b2b-dispositions-final"):
        try:
            ok, msg = install_agent.install(label)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, f"{type(e).__name__}: {str(e)[:80]}"
        ok_all = ok_all and ok
        out.append(f"{label}: {'OK' if ok else 'FAIL'} {msg[:80]}")
    return ok_all, " · ".join(out)


def _action_install_indeed_source_report(args: str) -> tuple[bool, str]:
    """Install the Source Report - Indeed refresh agent on THIS machine (Lucy 2).

    Rebuilds the CURRENT month of the "Source Report - Indeed" tab in the Alphalete
    Org Applicant Tracker from AppStream's Source Report, for all 28 offices, at
    4:00am / 12:00pm / 5:00pm. Idempotent — reinstalling re-locks the plist.
    `git pull` (update) must have landed the plist first."""
    from automations.day_orchestrator import install_agent
    try:
        ok, msg = install_agent.install("indeed-source-report")
    except Exception as e:  # noqa: BLE001 — report the reason, never a stack trace
        return False, f"{type(e).__name__}: {str(e)[:120]}"
    return ok, msg[:400]


def _action_install_day_orchestrator(args: str) -> tuple[bool, str]:
    """Install the 4am day-orchestrator LaunchAgent on THIS machine.

    Born 2026-08-22 for Lucy 3: reports get assigned to a machine via
    schedule_config's per-report "machine" field, but a machine can't run
    its share of the morning without the orchestrator agent — and until
    now installing it meant hands on the box. Idempotent — reinstalling
    re-locks the plist. `update` must have landed the plist first."""
    from automations.day_orchestrator import install_agent
    try:
        ok, msg = install_agent.install("day-orchestrator")
    except Exception as e:  # noqa: BLE001 — report the reason, never a stack trace
        return False, f"{type(e).__name__}: {str(e)[:120]}"
    return ok, msg[:400]


def _action_set_ownerville_creds(args: str) -> tuple[bool, str]:
    """Install THIS machine's ownerville login.

      set_ownerville_creds <username> <password>

    WHY IT HAD TO EXIST (2026-09-02). `login_check` found Lucy 3 running with NO
    ownerville credential at all. Nothing looked wrong — its saved session was
    live, so every ownerville report worked. But a session lasts ~60h and a
    machine with no credential cannot log itself back in when one dies, so it
    was a machine that would fail silently at some future 4am and could not
    self-heal. Lucy 3 takes no SSH, and every other credential already had a
    queue action; this one did not, so there was no way to fix it remotely.

    Ownerville and AppStream are SEPARATE logins — this touches ONLY the two
    ownerville_* keys, exactly like set_ownerville_login does on the console.
    The AppStream and Double Entry logins in the same file are left alone.

    In SECRET_ACTIONS, so the poller blanks the Args cell the moment the row
    finishes. Backs the file up first, and verifies by driving a real login
    rather than by trusting that a write succeeded — a stored credential that
    cannot log in is worse than none, because it looks configured."""
    import json as _json
    import shlex
    import shutil
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, "couldn't read Args (%s) — quote the password" % str(e)[:80]
    if len(parts) != 2:
        return False, ("need: set_ownerville_creds <username> <password> "
                       "(quote the password if it has spaces)")
    user, pw = parts[0], parts[1]

    path = REPO_ROOT / "ownerville-creds.json"
    data: dict = {}
    if path.exists():
        try:
            data = _json.loads(path.read_text())
        except Exception as e:  # noqa: BLE001
            return False, "couldn't read %s: %s" % (path.name, str(e).splitlines()[0][:120])
        shutil.copy2(path, path.with_suffix(
            ".json.bak.%s" % dt.datetime.now().strftime("%Y%m%d-%H%M%S")))
    kept = sorted(k for k in data if not k.startswith("ownerville_"))
    data["ownerville_username"] = user
    data["ownerville_password"] = pw
    try:
        path.write_text(_json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
        _creds_cache_bust()
    except Exception as e:  # noqa: BLE001
        return False, "couldn't write %s: %s" % (path.name, str(e).splitlines()[0][:120])

    # PROVE IT. The Cloudflare check clears itself given ~30s before submit, so
    # this really does log in unattended — no human, no window.
    ok, res = _run_cmd(
        [sys.executable, "-c",
         "from automations.shared.appstream_autorenew import refresh_ownerville;"
         " raise SystemExit(0 if refresh_ownerville(verbose=True) else 1)"],
        timeout_s=10 * 60, log_name="ownerville-creds-verify.log")
    tail = str(res).split("\n")[-1][:200]
    if not ok:
        return False, ("stored %s in %s (kept: %s) but the LOGIN FAILED: %s"
                       % (user, path.name, ", ".join(kept) or "none", tail))
    return True, ("ownerville creds installed for %s + login verified (kept: %s) · %s"
                  % (user, ", ".join(kept) or "none", tail))


def _action_purge_retired_appstream_creds(args: str) -> tuple[bool, str]:
    """Delete retired AppStream credentials from THIS machine.

    Only two logins exist (Megan 2026-09-02): 'Lucy Reports' for every report and
    'Lucy Resume Pushing' for the resume pusher. The code already refuses to
    SELECT anything else, but a retired credential sitting on disk is still worth
    removing: it is a live login for an account nobody audits, and every call
    site that could reach it is one edit away from existing again.

    Removes ~/.config/recruiting-report/appstream-alt.json (the CarlosNLR slot)
    and any non-allowed entry in appstream-accounts.json. Backs each up beside
    itself with a .retired suffix rather than destroying it — an account we turn
    out to still need is recoverable, and nothing here is the only copy.

    Read-only against the two accounts that remain: it never touches
    ownerville-creds.json, so the reporting login and its password are untouched."""
    import json as _json
    cfg = Path.home() / ".config" / "recruiting-report"
    removed, kept = [], []

    alt = cfg / "appstream-alt.json"
    if alt.exists():
        bak = alt.with_suffix(".json.retired")
        alt.replace(bak)
        removed.append("appstream-alt.json (backed up as %s)" % bak.name)

    acc = cfg / "appstream-accounts.json"
    if acc.exists():
        try:
            blob = _json.loads(acc.read_text())
        except Exception as e:  # noqa: BLE001
            return False, "appstream-accounts.json is unreadable: %s" % str(e)[:120]
        if isinstance(blob, dict):
            from automations.shared import creds as _creds
            bad = [k for k in blob if k not in _creds.ALLOWED_APPSTREAM_ACCOUNTS]
            if bad:
                (cfg / "appstream-accounts.json.retired").write_text(
                    _json.dumps(blob, indent=2))
                for k in bad:
                    blob.pop(k, None)
                acc.write_text(_json.dumps(blob, indent=2))
                try:
                    os.chmod(acc, 0o600)
                except OSError:
                    pass
                removed.extend("account %r" % k for k in bad)
            kept = sorted(blob)

    _creds_cache_bust()
    if not removed:
        return True, ("nothing retired on this machine · accounts: %s"
                      % (", ".join(kept) or "primary only"))
    return True, ("removed: %s · accounts remaining: %s"
                  % ("; ".join(removed), ", ".join(kept) or "primary only"))


def _action_text_resolve(args: str) -> tuple[bool, str]:
    """text_resolve <office key>: which chat each of an office's approved text
    destinations would send to RIGHT NOW, without sending. The check to run
    after pinning a group to its people (2026-09-24, every ECO group)."""
    key = (args or "").strip().strip("'\"").lower()
    if not key:
        return False, "text_resolve needs an office key"
    from automations.icd_alerts import post as P
    from automations.b2b_dispositions import text_post as tp
    dests = P.approved_texts().get(key) or []
    if not dests:
        return False, "no approved text destination for %r" % key
    lines = []
    for d in dests:
        try:
            hit = tp.resolve_dest(d)
            lines.append("%s -> %s (%s participants, chat %s)%s" % (
                d.get("channel_name"), hit.get("name"), hit.get("participants"), hit.get("id"),
                "  [pinned to %d handles]" % len(d.get("require_handles") or []) if d.get("require_handles") else "  [BY NAME]"))
        except Exception as e:  # noqa: BLE001
            lines.append("%s -> REFUSED: %s" % (d.get("channel_name"), str(e)[:200]))
    return all("REFUSED" not in l for l in lines), "\n".join(lines)[-1500:]


def _action_group_members(args: str) -> tuple[bool, str]:
    """group_members <name part>: every iMessage chat on THIS machine whose
    name contains it, with its chat id and every participant handle. What
    `require_handles` is written from when a group is pinned to its people
    instead of its name (Aya's chat was renamed on 2026-09-24 and every send
    refused). Read-only; uses the same listing the sender does."""
    import shlex
    try:
        name = " ".join(shlex.split(args or "")).strip()
    except ValueError:
        name = (args or "").strip().strip("'\"")
    if not name:
        return False, "group_members needs part of a group name"
    from automations.b2b_dispositions import text_post as tp
    try:
        chats = tp.list_chats()
    except Exception as e:  # noqa: BLE001
        return False, "could not list chats: %s: %s" % (type(e).__name__, str(e)[:120])
    # BY NAME, OR BY A PHONE NUMBER IN IT. A group somebody just added Lucy
    # to shows on her Mac as "+1 (313) 688-5585 and 3 People" until the name
    # syncs, if it ever does (Jacob Dover's chat, 2026-10-01) -- and a chat
    # with no name can only be found by who is in it. Digits only, so
    # "313-688-5585", "3136885585" and "+13136885585" all match.
    digits = "".join(ch for ch in name if ch.isdigit())
    lines = []
    for c in chats:
        handles = c.get("handles") or []
        by_name = name.lower() in (c.get("name") or "").lower()
        # ... OR BY ITS CHAT ID, so a pinned group can be checked by the very
        # id on its destination row (Hasani's "A PLAYERS", 2026-10-21: five
        # chats share that name and the answer did not fit the result cell).
        by_id = len(name) >= 8 and name.lower() in (c.get("id") or "").lower()
        by_handle = bool(digits) and len(digits) >= 7 and any(
            digits in "".join(ch for ch in str(h) if ch.isdigit()) for h in handles)
        if by_name or by_handle or by_id:
            lines.append("%s || name=%s || %d handles: %s"
                         % (c["id"], c.get("name"), len(handles), ", ".join(handles)))
    return True, ("\n".join(lines) or "(no chat whose name or numbers contain %r)" % name)[-1800:]


def _action_sara_probe(args: str) -> tuple[bool, str]:
    """sara_probe [--chromium]: can THIS machine log into SaraPlus hidden, in
    the headless shell (default) or full Chromium? Throwaway profile, the
    sales board's account, read-only. Built 2026-09-22 to A/B the browser
    Khalil's hidden read was moved to, on a machine we can see."""
    cmd = [sys.executable, "-m", "automations.shared.saraplus_probe"] + (args or "").split()
    ok, res = _run_cmd(cmd, timeout_s=6 * 60, log_name="sara-probe.log")
    return ok, res[-1200:]


def _action_login_check(args: str) -> tuple[bool, str]:
    """Are BOTH logins live on THIS machine — ownerville AND AppStream?

      login_check           read the stored sessions (fast, no browser)
      login_check --deep    also open the AppStream console and read back which
                            account it is actually signed in as

    WHY IT IS A QUEUE ACTION: Lucy 2 and Lucy 3 have no SSH, so this is the only
    way to audit them, and auditing them SEPARATELY is the point — Megan
    2026-09-02: "Ownerville and App stream ARE NOT the same login and should not
    be considered fixed if only one of them works."

    Read-only. It reads session files and, with --deep, opens a console and
    reads the page back. Nothing is written, nothing is pushed anywhere: each
    machine answers for itself."""
    cmd = [sys.executable, "-m", "automations.shared.login_check"] + (args or "").split()
    ok, res = _run_cmd(cmd, timeout_s=20 * 60, log_name="login-check.log")
    return ok, res[:900]


def _action_funnel_board_unlock(args: str) -> tuple[bool, str]:
    """Clear a stale funnel_board run lock left by a killed run.

    run.py takes automations/funnel_board/state/run.lock and releases it via
    atexit — which never fires when the poller's timeout SIGKILLs a long
    backfill. The lock then blocks every later run for STALE_MIN (90) minutes,
    and those runs exit 0, so the report looks healthy while doing nothing.

    Reports the lock's age and removes it. Refuses if a funnel_board process is
    actually alive, so this can't be used to break a lock that is doing its job."""
    import shutil, time
    lock = REPO_ROOT / "automations" / "funnel_board" / "state" / "run.lock"
    if not lock.exists():
        return True, "no lock present — nothing to clear"
    alive = subprocess.run(["pgrep", "-f", "automations.funnel_board.run"],
                           capture_output=True, text=True).stdout.strip()
    age = (time.time() - lock.stat().st_mtime) / 60.0
    if alive:
        return False, ("lock is %.0f min old but funnel_board IS running (pid %s) "
                       "— refusing to break a live lock"
                       % (age, alive.replace("\n", ",")))
    shutil.rmtree(lock, ignore_errors=True)
    return not lock.exists(), "cleared a %.0f min old lock (no funnel_board running)" % age


_RETIRED_ALT_MSG = (
    "RETIRED (Megan 2026-09-02). There are exactly two AppStream logins: "
    "'Lucy Reports' — every report on every Lucy — and 'Lucy Resume Pushing' — "
    "the resume pusher. rcaptain and the CarlosNLR 'alt' slot are gone. "
    "Use set_appstream_creds / set_appstream_username for the reporting login, "
    "or set_appstream_account lucyresume for the resume login. This action is "
    "kept only so an old queued row gets this sentence instead of quietly "
    "installing a third account.")


def _action_set_appstream_alt_creds(args: str) -> tuple[bool, str]:
    """RETIRED — installing a third AppStream login is no longer allowed.

    It used to write a second credential beside the primary, because Lucy 2
    signed in as CarlosNLR and could not see six of the 28 offices while
    rcaptain could. Both accounts are gone; every Lucy signs in as
    'Lucy Reports' and reaches all of them.

    It refuses rather than being deleted because the danger is a QUEUED row: the
    queue outlives a deploy, and a row landing after this change should say why
    it did nothing, not install an account no report is allowed to select."""
    return False, _RETIRED_ALT_MSG


def _dead_action_set_appstream_alt_creds(args: str) -> tuple[bool, str]:
    import json as _json
    parts = (args or "").split()
    if len(parts) < 2:
        return False, "need: set_appstream_alt_creds <username> <password>"
    user, pw = parts[0], " ".join(parts[1:])
    path = Path.home() / ".config" / "recruiting-report" / "appstream-alt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps({"appstream_alt_username": user,
                                 "appstream_alt_password": pw}))
    try:
        path.chmod(0o600)
    except OSError:
        pass
    _creds_cache_bust()
    # Prove it before declaring success — a stored credential that cannot log in
    # is worse than none, because it looks configured.
    ok, res = _run_cmd([sys.executable, "-m", "automations.shared.appstream_whoami",
                        "--user", user, "--pass", pw,
                        "--offices", "22583,19717,23607,22177,23411,21328"],
                       timeout_s=20 * 60, log_name="appstream-alt-verify.log")
    tail = res.split("·")[-1].strip()[:200]
    if not ok:
        return False, ("stored %s at %s but the login/office check FAILED: %s"
                       % (user, path.name, tail))
    return True, "stored %s and verified: %s" % (user, tail)


def _action_appstream_whoami(args: str) -> tuple[bool, str]:
    """WHICH AppStream account is this machine's SAVED session? READ ONLY.

      appstream_whoami [office,office,...]

    QUOTE the office list when you queue this from a laptop —
    `appstream_whoami '"23221,22434,20788,22524"'`. An unquoted comma-grouped
    all-digit string is read by the Google Sheet as a NUMBER, and comes back with
    the commas stripped (enqueue already sends value_input_option="RAW"; that is
    NOT enough). Verified 2026-09-03: quoted → reachable=4/4, denied=none;
    unquoted → reachable=0/1, "did not land on 23221224342078822524".

    No login, no --force: it reads the console banner off the session the
    SCHEDULED reports actually reuse. That is the only way to answer "is the
    fleet really running as the new login?" — the AppStream activity log records
    applicant actions, not report pulls, so a 4am read leaves no trace there
    (Megan 2026-08-31).

    Deliberately distinct from appstream_whoami_account, which drives a fresh
    login as a named account: that proves the account WORKS, this proves what the
    fleet IS. Retiring the old shared login needs the second answer."""
    import shlex
    cmd = [sys.executable, "-m", "automations.shared.appstream_whoami"]
    try:
        parts = shlex.split((args or "").strip())
    except Exception:  # noqa: BLE001
        parts = []
    if parts:
        cmd += ["--offices", parts[0]]
    ok, res = _run_cmd(cmd, timeout_s=20 * 60, log_name="appstream-whoami.log")
    return ok, res.split("·")[-1].strip()[:400]


def _action_appstream_whoami_account(args: str) -> tuple[bool, str]:
    """Which AppStream account is a NAMED login, and what can it see? READ ONLY.

      appstream_whoami_account <name> [office,office,...]

    Drives a real login as that account and reports the Account No it lands on
    plus which offices answer. The password is resolved ON the machine from
    appstream-accounts.json, so it never travels through a queue row.

    WHY (Megan 2026-08-31): the scoped push login showed no activity stamps in
    AppStream, and the run log could say only that no console ever rendered —
    which cannot tell "the account does not exist", "wrong password", "no office
    access" and "Cloudflare blocked it" apart. Those need different fixes, so
    guessing between them is worse than asking."""
    import shlex
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]})"
    if not parts:
        return False, "need: appstream_whoami_account <name> [office,office,...]"
    cmd = [sys.executable, "-m", "automations.shared.appstream_whoami",
           "--account", parts[0], "--force"]
    if len(parts) > 1:
        cmd += ["--offices", parts[1]]
    ok, res = _run_cmd(cmd, timeout_s=20 * 60,
                       log_name="appstream-whoami-account.log")
    return ok, res.split("·")[-1].strip()[:400]


def _action_provision_appstream(args: str) -> tuple[bool, str]:
    """Create an office's "Lucy ECO <Owner>" AppStream admin login and assign
    their office — BEFORE they enroll / alongside the dry run (Megan 2026-11-06).

      provision_appstream "<Owner Name>" [--office-id N] [--check] [--no-verify]

    Drives Settings -> Admins -> Add New Admin as this machine's 'Lucy Reports'
    session: First Name 'Lucy ECO', Last Name = the owner, Username
    LucyECO<First>, Password <First>123!, ticks the owner's office under
    'Offices Not Assigned', Save Changes, then re-opens the admin to prove the
    office sits under 'Already Assigned' and signs in as the new login once.
    Re-running on an existing admin only does the assignment. If the owner is
    not in the office list the login is still created and Megan gets a DM:
    AppStream has to add them to our call center first. The result lands on
    the 'AppStream Logins' tab of the Lucy Access App. --check is read-only.
    Log: appstream-provision.log (lucy logtail appstream-provision.log)."""
    import shlex
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]})"
    if not parts:
        return False, 'need: provision_appstream "<Owner Name>" [--office-id N] [--check]'
    cmd = [sys.executable, "-m", "automations.shared.appstream_admins"] + parts
    ok, res = _run_cmd(cmd, timeout_s=25 * 60, log_name="appstream-provision.log")
    # keep the SUMMARY line whole — it is the answer, and it has '·' in it, so
    # splitting on '·' first (the usual tail trick) kept only its last piece
    for line in reversed(res.splitlines()):
        if line.strip().startswith("SUMMARY"):
            return ok, line.strip()[:420]
    return ok, res.split("·")[-1].strip()[:420]


def _action_set_appstream_account(args: str) -> tuple[bool, str]:
    """Install a NAMED AppStream login on THIS machine.

      set_appstream_account <name> <username> <password>

    WHY A THIRD MECHANISM (Megan 2026-08-31): primary + alt is two slots, and
    Lucy 2 needs three kinds of access at once — a broad account for funnel_board
    / indeed_source_report / ad_sales_board / daily_update_fill, whatever already
    occupies the alt slot, and now LucyResume, scoped to the only two offices
    Applicant Push may touch. Overwriting either existing slot to make room is
    how you trade an over-push for four broken reports.

    Writes ~/.config/recruiting-report/appstream-accounts.json — OUTSIDE the repo,
    which is public. Merges, so installing one account never disturbs another.
    NEVER echoes the password; in SECRET_ACTIONS so the poller blanks the Args
    cell as soon as the row finishes.

    Deliberately does NOT verify by logging in. The verify in
    set_appstream_creds drives the patchright form, which has been human-gated
    since 2026-08-20 — on a scoped account that check would fail on a perfectly
    good credential and read as a broken install. The real proof is
    `lucy rerun applicant_push --dry-run`, which signs in on the real-Chrome path
    the report actually uses and records the account number for the send-time
    identity assert."""
    import json as _json
    import pathlib as _pathlib   # this module imports os, not pathlib
    import shlex
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]}) — quote the password"
    if len(parts) != 3:
        return False, ("set_appstream_account needs `<name> <username> <password>` "
                       f"(quote the password if it has spaces) — got {len(parts)}")
    name, user, pw = parts[0].strip().lower(), parts[1].strip(), parts[2]
    if name in ("primary", "alt"):
        return False, ("%r is a built-in slot — use set_appstream_creds or "
                       "set_appstream_alt_creds for that one" % name)
    if not name or not user or not pw:
        return False, "name, username and password must all be non-empty"
    path = (_pathlib.Path.home() / ".config" / "recruiting-report"
            / "appstream-accounts.json")
    blob = {}
    if path.exists():
        try:
            blob = _json.loads(path.read_text())
        except Exception:  # noqa: BLE001 — unreadable starts clean, same as creds.py
            blob = {}
    if not isinstance(blob, dict):
        blob = {}
    existing = blob.get(name) if isinstance(blob.get(name), dict) else {}
    entry = {"username": user, "password": pw}
    # Drop any recorded account_no when the USERNAME changes — a fingerprint from
    # the previous login would make the send-time assert vouch for the wrong one.
    if existing.get("username") == user and existing.get("account_no"):
        entry["account_no"] = existing["account_no"]
    blob[name] = entry
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps(blob, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
        _creds_cache_bust()
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    others = sorted(k for k in blob if k != name)
    return True, ("stored AppStream account %r as %s (untouched: %s). NOT verified "
                  "here — prove it with `lucy rerun applicant_push --dry-run`, "
                  "which also records the account number the live send asserts "
                  "against." % (name, user, ", ".join(others) or "none"))


def _action_set_appstream_username(args: str) -> tuple[bool, str]:
    """Fix ONLY the AppStream username on THIS machine, leaving the password.

      set_appstream_username "Lucy Reports"

    WHY (Megan 2026-09-02). The username was stored as `LucyReports` — no space —
    where the real account is `Lucy Reports` (23981). A wrong username here does
    NOT fail loudly: the unattended form login fills it, clears Cloudflare,
    submits, and then reports "form login reached the console" and "saved fresh
    AppStream session". It never authenticated. The console rendered off
    CFID/CFTOKEN from the previously saved state re-injected on the ?rqst=&p=701
    hop, carrying no new token — so every layer above read a dead session as a
    live one. On Lucy 1 that took out the whole 4am batch (daily_focus,
    applicant_sync_morning, recruiter_retention_daily) and cost a morning of
    wrong diagnoses before anyone checked the username.

    set_appstream_creds already exists but demands `<username> <password>`, so
    correcting a typo meant re-sending the password through the Sheet — and on a
    never-touch runner (Lucy 3 takes no SSH) there was no other way in. This
    changes the one field that is not a secret, which is why it is NOT in
    SECRET_ACTIONS: the Args cell should stay readable so the fix is auditable.

    Merges — the ownerville pair every Tableau report needs lives in the same
    file — and backs up first. Verifies with appstream_whoami, which prints
    `configured=` next to the session's real account label, so a mismatch is
    visible in one line."""
    import json as _json
    import shlex
    import shutil
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]}) — quote the username"
    user = " ".join(parts).strip()
    if not user:
        return False, ('set_appstream_username needs the username, quoted if it '
                       'has a space — e.g. set_appstream_username "Lucy Reports"')
    path = REPO_ROOT / "ownerville-creds.json"
    if not path.exists():
        return False, (f"{path.name} does not exist — there is no password to "
                       "keep, so use set_appstream_creds <username> <password>")
    try:
        data = _json.loads(path.read_text())
    except Exception as e:  # noqa: BLE001
        # Refuse rather than start clean: unlike set_appstream_creds we have no
        # password in hand, so replacing an unreadable file would leave the
        # machine with a username and NO credential at all.
        return False, (f"{path.name} is unreadable ({str(e).splitlines()[0][:60]}) "
                       "— fix it with set_appstream_creds, which can rebuild it")
    if not str(data.get("appstream_password") or "").strip():
        return False, (f"{path.name} has no appstream_password to keep — use "
                       "set_appstream_creds <username> <password> instead")
    old = data.get("appstream_username")
    if old == user:
        return True, f"appstream_username was already {user!r} — nothing to change"
    stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
    try:
        shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
    except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
        pass
    data["appstream_username"] = user
    try:
        path.write_text(_json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
        _creds_cache_bust()
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    ok, res = _run_cmd([sys.executable, "-m", "automations.shared.appstream_whoami"],
                       timeout_s=20 * 60, log_name="appstream-username-verify.log")
    tail = res.split("·")[-1].strip()[:200]
    if not ok:
        return False, (f"set appstream_username {old!r} -> {user!r} but the "
                       f"verify FAILED: {tail}")
    return True, f"appstream_username {old!r} -> {user!r}, verified: {tail}"


def _action_set_appstream_creds(args: str) -> tuple[bool, str]:
    """Install the PRIMARY AppStream login on THIS machine.

      set_appstream_creds <username> <password>

    WHY (Megan 2026-08-23): there was a set_appstream_alt_creds for the SECOND
    account but nothing for the first, so the only ways onto a new machine were
    hand-editing JSON or the macOS keychain — neither reachable on a never-touch
    runner. Lucy 3 took alphalete_org_focus on 8/22 and its very first step, the
    recruiting pull, died with `Missing AppStream credential 'appstream_username'`
    while the other five steps passed. shared.creds._resolve_as reads the creds
    FILE first, then the env var, then the keychain — so writing the file is the
    portable fix and the one a push_cred_file can later replicate.

    MERGES into the repo-root ownerville-creds.json and backs it up first: that
    file already holds the ownerville pair every Tableau report depends on, and
    replacing it wholesale would log the machine out of ownerville — which is the
    exact machine-wide outage this same day was spent fixing.

    Verifies by really logging in (appstream_whoami) — a stored credential that
    cannot authenticate is worse than none, because it looks configured. NEVER
    echoes the password. In SECRET_ACTIONS, so the poller blanks the Args cell the
    moment the row finishes (`lucy status` prints the whole Args column)."""
    import json as _json
    import shlex
    import shutil
    try:
        parts = shlex.split((args or "").strip())
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't read Args ({str(e)[:80]}) — quote the password"
    if len(parts) != 2:
        return False, ("set_appstream_creds needs exactly `<username> <password>` "
                       "(quote the password if it has spaces) — got "
                       f"{len(parts)} value(s)")
    user, pw = parts[0].strip(), parts[1]
    if not user or not pw:
        return False, "username and password must both be non-empty"
    path = REPO_ROOT / "ownerville-creds.json"
    data: dict = {}
    salvaged = ""
    if path.exists():
        try:
            data = _json.loads(path.read_text())
        except Exception as e:  # noqa: BLE001
            # UNPARSEABLE, not missing. Refusing outright strands the machine:
            # on 2026-08-23 Lucy 3's copy arrived shlex-quoted through the
            # push_cred_file -> Sheet -> set_cred_file round-trip, so every later
            # install bounced off a file that json.loads can't open. Nothing is
            # lost by starting clean — an unreadable creds file already resolves
            # to {} everywhere (shared.creds._file swallows the error) — but SAY
            # SO in the result, because any ownerville pair inside it is going
            # away and only the .bak still has it.
            salvaged = (f" NOTE: the existing {path.name} was UNREADABLE "
                        f"({str(e).splitlines()[0][:60]}); it was backed up and "
                        "replaced. Any ownerville keys it held are only in the "
                        ".bak now — re-push ownerville-creds if they're needed.")
            data = {}
        stamp = _now().replace(":", "").replace("-", "").replace("T", "-")
        try:
            shutil.copy2(path, path.parent / f"{path.name}.bak.{stamp}")
        except Exception:  # noqa: BLE001 — a failed backup shouldn't block the fix
            pass
    kept = sorted(k for k in data if not k.startswith("appstream_"))
    data["appstream_username"] = user
    data["appstream_password"] = pw
    try:
        path.write_text(_json.dumps(data, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
        _creds_cache_bust()
    except Exception as e:  # noqa: BLE001
        return False, f"couldn't write {path.name}: {str(e).splitlines()[0][:120]}"
    ok, res = _run_cmd([sys.executable, "-m", "automations.shared.appstream_whoami",
                        "--user", user, "--pass", pw],
                       timeout_s=20 * 60, log_name="appstream-creds-verify.log")
    tail = res.split("·")[-1].strip()[:200]
    if not ok:
        return False, (f"stored {user} in {path.name} (kept: {', '.join(kept) or 'none'}) "
                       f"but the LOGIN CHECK FAILED: {tail}{salvaged}")
    return True, (f"AppStream creds installed for {user} + login verified "
                  f"(kept existing keys: {', '.join(kept) or 'none'}) · {tail}{salvaged}")


def _action_appstream_clear_session(args: str) -> tuple[bool, str]:
    """Delete this machine's saved AppStream session so the next run must log in.

    .appstream_storage_state.json is injected whenever it is still live, which is
    how a machine keeps operating as an account nobody configured: Lucy 2 reads
    configured=rcaptain and lands on account_no=6039 "Carlos Hidalgo" on every
    probe, including forced ones. Removing the file leaves nothing to fall back
    to, so the next login either authenticates with the stored credentials or
    fails loudly — which is the distinction we actually need.

    Safe: it is a cache. The next run rebuilds it. Refuses while an AppStream
    automation is running so it cannot yank the session out from under one."""
    alive = subprocess.run(["pgrep", "-f", "automations.funnel_board.run"],
                           capture_output=True, text=True).stdout.strip()
    if alive:
        return False, ("a funnel_board run is active (pid %s) — not clearing the "
                       "session under it" % alive.replace("\n", ","))
    from automations.shared.tableau_patchright import APPSTREAM_STORAGE_STATE
    if not APPSTREAM_STORAGE_STATE.exists():
        return True, "no saved session present — next run must log in already"
    size = APPSTREAM_STORAGE_STATE.stat().st_size
    APPSTREAM_STORAGE_STATE.unlink()
    return True, ("removed %s (%d bytes). The next run has to log in with the "
                  "stored credentials." % (APPSTREAM_STORAGE_STATE.name, size))


def _action_install_tracker_mirror(args: str) -> tuple[bool, str]:
    """Install the tracker-mirror agent on THIS machine (Lucy 1): ferries each
    manager's ad tracker values from the org tracker's authorized IMPORTRANGE
    staging tabs into Alphalete Recruiting Dashboard, every 2h through the workday.
    Idempotent; `update` must have landed the plist first."""
    from automations.day_orchestrator import install_agent
    try:
        ok, msg = install_agent.install("tracker-mirror")
    except Exception as e:  # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, str(e)[:120])
    return ok, msg[:400]


def _action_machine_info(args: str) -> tuple[bool, str]:
    """READ-ONLY: this box's model, chip, memory, cores and free disk.

    Built 2026-11-12 to pick which Lucy can run heavy work (the 973MB
    birefnet-portrait cutout froze Lucy 3 overnight on 11/11)."""
    import shutil
    def _sysctl(key):
        try:
            return subprocess.run(["sysctl", "-n", key], capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            return ""
    mem = _sysctl("hw.memsize")
    gb = f"{int(mem) / 2**30:.0f} GB" if mem.isdigit() else "?"
    chip = _sysctl("machdep.cpu.brand_string") or "?"
    model = _sysctl("hw.model") or "?"
    cores = _sysctl("hw.ncpu") or "?"
    try:
        du = shutil.disk_usage(str(Path.home()))
        disk = f"{du.free / 2**30:.0f} GB free of {du.total / 2**30:.0f} GB"
    except Exception:  # noqa: BLE001
        disk = "?"
    swap = _sysctl("vm.swapusage")
    return True, (f"memory {gb} · {chip} · {cores} cores · {model} · "
                  f"disk {disk} · swap {swap}")


def _action_disk_cleanup(args: str) -> tuple[bool, str]:
    """Give this box disk back: remove Chrome's leftover self-copies (one per
    killed Chrome launch, in macOS's code-signing temp folder). Keeps any copy
    a running Chrome could be using. `--dry` gives the count and deletes
    nothing. Also runs by itself once a day from stall_watch.

    Built 2026-12-11 after a full disk froze Lucy 4 overnight. See
    disk_cleanup.py."""
    from automations.day_orchestrator import disk_cleanup
    return True, disk_cleanup.run(dry_run="--dry" in (args or "").split())


def _action_disk_report(args: str) -> tuple[bool, str]:
    """READ-ONLY: where this box's disk went. Every folder of 1 GB or more goes
    to the control workbook's 'disk (<machine>)' tab; the biggest spots go in
    the Result cell. Deletes nothing. Can take a few minutes on a big disk.

    Built 2026-12-11: Lucy 4's disk filled and froze it overnight (Errno 28),
    and nothing remote could say what had filled it. See disk_space.py."""
    from automations.day_orchestrator import disk_space
    rows, summary = disk_space.report()
    try:
        sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
        title = "disk (%s)" % _machine_profile()
        try:
            ws = sh.worksheet(title)
            ws.clear()
        except Exception:  # noqa: BLE001 -- worksheet-not-found
            ws = sh.add_worksheet(title=title, rows=max(len(rows) + 10, 100), cols=3)
        ws.update("A1", [[f"{_now()} · {summary}"]] + rows,
                  value_input_option="RAW")
        summary += " · all folders: '%s' tab" % title
    except Exception as e:  # noqa: BLE001 -- the summary is still worth having
        summary += " · (tab write failed: %s)" % type(e).__name__
    return True, summary


def _action_kill_report(args: str) -> tuple[bool, str]:
    """End a STUCK report on this machine, by module name.

      kill_report <module> [--dry]
        module  e.g. rep_knock_threads  (or automations.rep_knock_threads.run)
        --dry   list what would be ended and change nothing

    WHY (Megan 2026-11-11): a rep_knock_threads run held Lucy 3's ownerville
    session for hours, so every headshot upload and the OBCL sweep sat waiting
    behind it, and the queue had no way to end a report that isn't a rerun.
    Only `python -m automations.<module>` processes match (never Chrome, the
    poller or the session holder). SIGTERM, then SIGKILL after 10s. Their
    browser may be left behind: chrome_unstick <profile> clears that."""
    import signal as _signal
    parts = (args or "").split()
    dry = "--dry" in parts
    names = [p for p in parts if p != "--dry"]
    if not names:
        return False, "usage: kill_report <module> [--dry]   e.g. rep_knock_threads"
    mod = names[0]
    if not mod.startswith("automations."):
        mod = "automations." + mod
    if not re.fullmatch(r"automations(\.[A-Za-z_][\w]*)+", mod):
        return False, f"not a module name: {names[0]!r}"
    if mod.startswith("automations.day_orchestrator"):
        return False, "refusing: that is the queue/orchestrator itself"
    try:
        out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True,
                             text=True, timeout=20).stdout
    except Exception as e:  # noqa: BLE001
        return False, f"ps failed: {str(e)[:120]}"
    pat = re.compile(r"-m\s+" + re.escape(mod) + r"(\.run)?(\s|$)")
    hits = []
    for line in out.splitlines():
        line = line.strip()
        if not line or "Google Chrome" in line:
            continue
        pid, _, cmd = line.partition(" ")
        if pat.search(cmd) and int(pid) != os.getpid():
            hits.append((int(pid), cmd.strip()))
    if not hits:
        return True, f"nothing running for {mod}"
    shown = "; ".join(f"pid {p} ({c[:70]})" for p, c in hits[:4])
    if dry:
        return True, f"WOULD end: {shown}"
    for p, _ in hits:
        try:
            os.kill(p, _signal.SIGTERM)
        except OSError:
            pass
    time.sleep(10)
    for p, _ in hits:
        try:
            os.kill(p, _signal.SIGKILL)
        except OSError:
            pass
    return True, f"ended: {shown}"


def _action_ov_unstick(args: str) -> tuple[bool, str]:
    """Stop a HUNG automation job that still holds this box's ownerville lock.

      ov_unstick [--dry] [--min-age MIN]
        --dry         say who holds it and what WOULD be stopped; change nothing
        --min-age     only stop a holder running at least MIN minutes (default 30)

    WHY (Megan 2026-11-11, "no one is at the machine"): rep_knock_threads hung
    on Lucy 3 at 17:12 with no browser left, still holding the ownerville
    session lock. The stall alert said "kill pid 46739 on Lucy 3"; nothing
    remote could, so for 3+ hours the knocks fill, /knocks, the knock boards,
    the OBCL sweep and Intraday Knocks all skipped or failed. chrome_unstick
    only kills Chromes, and there was no Chrome to kill.

    Guards: the holder must be a `-m automations.*` Python job, never this
    poller and never the session-holder Chrome; it must be older than
    --min-age; it gets SIGTERM, 10s, then SIGKILL, and its children go with it.
    Lives in the READ lane so it can't queue behind the job it is freeing."""
    import shlex
    import signal as _signal
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    dry = "--dry" in parts
    min_age = 30
    if "--min-age" in parts:
        try:
            min_age = int(parts[parts.index("--min-age") + 1])
        except (IndexError, ValueError):
            return False, "--min-age needs a number of minutes"
    from automations.shared import tableau_patchright as _tp
    lock = str(_tp.OWNERVILLE_SESSION_LOCK)
    try:
        pids = subprocess.run(["lsof", "-t", lock], capture_output=True,
                              text=True, timeout=10).stdout.split()
    except Exception as e:  # noqa: BLE001
        return False, "couldn't ask who holds the lock: {}".format(e)
    if not pids:
        return True, "ownerville lock is FREE on this box — nothing to stop"
    me = {os.getpid(), os.getppid()}
    out, stopped = [], 0
    for p in pids:
        if not p.isdigit() or int(p) in me:
            continue
        try:
            row = subprocess.run(["ps", "-p", p, "-o", "etime=,command="],
                                 capture_output=True, text=True,
                                 timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            row = ""
        if not row:
            continue
        etime, _, cmd = row.partition(" ")
        mod = re.search(r"-m\s+(automations\.[\w.]+)", cmd)
        # etime: [[dd-]hh:]mm:ss
        mins = 0
        try:
            d, _, rest = etime.rpartition("-")
            hms = [int(x) for x in rest.split(":")]
            while len(hms) < 3:
                hms.insert(0, 0)
            mins = (int(d) if d else 0) * 1440 + hms[0] * 60 + hms[1]
        except ValueError:
            pass
        who = "pid {} ({}, {} min)".format(p, mod.group(1) if mod else
                                           (cmd.split()[0] if cmd else "?"), mins)
        if not mod or "mini_control" in cmd or "holder" in cmd:
            out.append(who + " — left alone (not a stoppable automation job)")
            continue
        if mins < min_age:
            out.append(who + " — left alone (younger than {} min)".format(min_age))
            continue
        if dry:
            out.append(who + " — WOULD stop")
            continue
        tree = [int(p)] + _descendants(int(p))
        for pid in tree:
            try:
                os.kill(pid, _signal.SIGTERM)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(10)
        for pid in tree:
            try:
                os.kill(pid, 0)
                os.kill(pid, _signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass
        stopped += 1
        out.append(who + " — STOPPED ({} process(es))".format(len(tree)))
    return True, "; ".join(out) or "only this poller holds it — nothing to stop"


def _action_chrome_unstick(args: str) -> tuple[bool, str]:
    """Kill an AUTOMATION Chrome left holding a shared browser profile.

      chrome_unstick [profile-name] [--dry]
        profile-name  the profile dir's name, default '.browser_profile'
                      (tableau_patchright.PROFILE_DIR — what every Tableau
                      report on this machine launches on)
        --dry         list what would be killed and change nothing

    WHY THIS EXISTS (2026-08-14): when `lucy rerun` kills a browser report at
    its timeout, Playwright's Chrome can outlive the Python parent and keep the
    profile's ProcessSingleton. Every later run on that profile then dies with
    "Failed to create a ProcessSingleton for your profile directory", AFTER
    burning the full 30-minute profile-lock wait (_PROFILE_LOCK_WAIT_S) — which
    is exactly how box_order_log_abel failed twice that afternoon while Roshan's
    identical run had gone through an hour earlier.

    chrome_guard can't clean this up: it protects everything under
    `automations/uploaded` on purpose, so the orphan survives every guard pass
    and would have broken the 7:00 LaunchAgents the next morning too.

    Matched on the `--user-data-dir=` VALUE, by exact dir name, not a substring:
    '.browser_profile' must not also match the session holder's
    '.browser_profile_holder' (killing the holder logs every report out). Only
    the main browser process is signalled; helpers (`--type=`) die with it."""
    import shlex
    import signal as _signal
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    dry = "--dry" in parts
    named = [p for p in parts if not p.startswith("-")]
    target = named[0] if named else ".browser_profile"
    if sys.platform != "darwin":
        return False, f"chrome_unstick is macOS-only (this machine: {sys.platform})"
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,command="], capture_output=True,
                             text=True, timeout=15).stdout
    except Exception as e:  # noqa: BLE001
        return False, f"ps failed: {type(e).__name__}: {str(e)[:100]}"
    victims = []
    for line in out.splitlines():
        line = line.strip()
        if "Google Chrome.app/Contents/MacOS/Google Chrome" not in line:
            continue
        if "--type=" in line:
            continue                       # helper process, not the browser
        udd = ""
        for tok in line.split():
            if tok.startswith("--user-data-dir="):
                udd = tok.split("=", 1)[1]
                break
        if not udd or os.path.basename(udd.rstrip("/")) != target:
            continue
        try:
            victims.append(int(line.split(None, 1)[0]))
        except ValueError:
            continue
    if not victims:
        return True, f"no Chrome is holding {target!r} — nothing to unstick"
    if dry:
        return True, f"DRY: would kill PID(s) {victims} holding {target!r}"
    killed = []
    for pid in victims:
        try:
            os.kill(pid, _signal.SIGTERM)
            killed.append(pid)
        except ProcessLookupError:
            pass
        except Exception as e:  # noqa: BLE001
            return False, f"kill {pid} failed: {type(e).__name__}: {str(e)[:80]}"
    time.sleep(5)
    still = []
    for pid in killed:
        try:
            os.kill(pid, 0)
            os.kill(pid, _signal.SIGKILL)
            still.append(pid)
        except OSError:
            pass
    return True, (f"unstuck {target!r}: closed PID(s) {killed}"
                  + (f" (SIGKILL needed for {still})" if still else ""))


def _action_daystate(args: str) -> tuple[bool, str]:
    """Read the orchestrator's OWN per-report record for a day. READ ONLY.

      daystate [YYYY-MM-DD] [filter]
        date    defaults to today
        filter  optional status substring (e.g. failed, incomplete, still) —
                omit for the full roll-up

    WHY THIS EXISTS (Megan 2026-08-19): "what actually ran today?" was
    unanswerable from a laptop all day. The Hub Activity sheet logs runs from
    ANY machine (so a laptop run looks like a mini run), and `logtail` only sees
    the orchestrator's console lines — reports that neither DONE nor failed
    simply do not appear. Both got read as evidence and both gave wrong answers.
    output/day_state/<date>.json is the orchestrator's own status per report,
    and logtail cannot reach it (it is path-locked to output/logs).

    NOTE the mini's day_state only knows what the MINI ran. Reports run by hand
    from Megan's laptop (2026-08-19: owner_showdown, daily_rep_breakdown, the
    d2d metrics) are absent here and are NOT failures.

    The Sheet result cell holds ~470 chars, so this returns COUNTS plus the
    reports that are not terminal-clean; the full dump is teed to
    output/logs/daystate-<date>.log for `lucy logtail daystate`."""
    import json as _json
    parts = (args or "").split()
    date = _now()[:10]
    filt = None
    for tok in parts:
        if len(tok) == 10 and tok[4] == "-" and tok[7] == "-":
            date = tok
        else:
            filt = tok.lower()
    if not all(c.isdigit() or c == "-" for c in date):
        return False, "daystate: date must be YYYY-MM-DD"
    path = (REPO_ROOT / "output" / "day_state" / f"{date}.json").resolve()
    root = (REPO_ROOT / "output" / "day_state").resolve()
    if root not in path.parents:
        return False, "daystate: refused (path escaped output/day_state)"
    if not path.exists():
        return False, f"no day_state for {date} (the orchestrator may not have run)"
    try:
        data = _json.loads(path.read_text())
    except Exception as e:  # noqa: BLE001
        return False, f"daystate: unreadable ({type(e).__name__}: {e})"
    reports = data.get("reports") or {}
    buckets: dict = {}
    detail = []
    for rid, rs in sorted(reports.items()):
        st = str((rs or {}).get("status", "?")).lower()
        buckets[st] = buckets.get(st, 0) + 1
        if filt and filt not in st:
            continue
        if filt or not st.startswith("done"):
            why = str((rs or {}).get("reason") or (rs or {}).get("waiting_on") or "")[:60]
            detail.append(f"{rid}: {st}{(' - ' + why) if why else ''}")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(buckets.items(), key=lambda kv: -kv[1]))
    full = (f"day_state {date} — {len(reports)} report(s)\n{counts}\n\n"
            + "\n".join(detail if detail else ["(all terminal-clean)"]))
    try:
        _log_dir = REPO_ROOT / "output" / "logs"
        _log_dir.mkdir(parents=True, exist_ok=True)
        _write_log(_log_dir / f"daystate-{date}.log", ["daystate", date], full)
    except Exception:  # noqa: BLE001 — the tee is a convenience, never a failure
        pass
    head = f"{len(reports)} report(s) · {counts}"
    shown = "; ".join(detail[:6])
    more = f" (+{len(detail)-6} more — lucy logtail daystate-{date})" if len(detail) > 6 else ""
    return True, (head + ((" · " + shown + more) if detail else " · all terminal-clean"))


def _action_slack_thread(args: str) -> tuple[bool, str]:
    """READ-ONLY: list one thread's replies with their ts, author and, for image
    files, the byte size — which is how you spot a capture that posted blank.

      slack_thread <channel_id> <thread_ts|last> [max_bytes]

    `last` picks the most recent message in the channel that HAS replies, so a
    mirror channel's thread can be reached without knowing its ts — the mirror
    gets its own parent, unrelated to the one in the office channel.

    `max_bytes` lists ONLY file messages at or below that size — the delete
    list, without the good captures crowding the 470-char Result cell.

    Why the size matters (2026-08-25): a Sheets PDF export of a HIDDEN tab comes
    back as an empty page, so the section posts a white rectangle that looks
    exactly like a good one in the Result cell and in the log. The tell is the
    file size — a real churn shot is 130-210KB, the blank ones were ~15KB — so
    this prints it and lets a human decide what to delete."""
    import ssl as _ssl
    parts = (args or "").split()
    if len(parts) < 2:
        return False, "slack_thread needs <channel_id> <thread_ts>"
    cid, ts = parts[0], parts[1]
    try:
        max_bytes = int(parts[2]) if len(parts) > 2 else None
    except ValueError:
        max_bytes = None
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
        if ts == "last":
            hist = client.conversations_history(channel=cid, limit=60)
            roots = [m for m in (hist.get("messages") or [])
                     if int(m.get("reply_count", 0) or 0) > 0]
            if not roots:
                return False, f"no threaded message in the last 60 of {cid}"
            ts = roots[0]["ts"]
        r = client.conversations_replies(channel=cid, ts=ts, limit=200)
    except Exception as e:  # noqa: BLE001
        return False, f"conversations.replies FAILED: {type(e).__name__} {str(e)[:140]}"
    lines = []
    total = 0
    for m in r.get("messages", []) or []:
        total += 1
        bits = [m.get("ts", "?")]
        files = m.get("files") or []
        if max_bytes is not None:
            small = [f for f in files
                     if isinstance(f.get("size"), int) and f["size"] <= max_bytes]
            if not small:
                continue
            files = small
        for f in files:
            bits.append("{} {}B {}x{}".format(
                (f.get("title") or f.get("name") or "?")[:24],
                f.get("size", "?"), f.get("original_w", "?"),
                f.get("original_h", "?")))
        if not files:
            bits.append((m.get("text") or "")[:38].replace(chr(10), " "))
        lines.append(" | ".join(str(b) for b in bits))
    head = (f"{len(lines)} of {total} msg(s) in {cid}/{ts}"
            + (f" at/below {max_bytes}B" if max_bytes is not None else "")
            + ":" + chr(10))
    return True, (head + chr(10).join(lines))[:470]


def _action_slack_delete(args: str) -> tuple[bool, str]:
    """Delete ONE Slack message by channel + ts — the only way to retract a
    capture that posted blank, since chat.delete only touches messages the
    caller owns and everything in these channels goes out as Lucy.

      slack_delete <channel_id> <ts>

    Deliberately one ts per call and no globbing: this is the single destructive
    Slack verb on the whitelist, and a pattern match here could erase a thread
    nobody can rebuild. Get the ts from `slack_thread` first."""
    import ssl as _ssl
    parts = (args or "").split()
    if len(parts) < 2:
        return False, "slack_delete needs <channel_id> <ts> (exactly one message)"
    cid, ts = parts[0], parts[1]
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
        client.chat_delete(channel=cid, ts=ts)
    except Exception as e:  # noqa: BLE001
        return False, f"chat.delete FAILED: {type(e).__name__} {str(e)[:160]}"
    return True, f"deleted {ts} from {cid}"


def _action_slack_copy_thread(args: str) -> tuple[bool, str]:
    """Re-post one of Lucy's threads into another room, as Lucy — Slack has no
    "move", so an office that changes rooms gets its posts copied over.

      slack_copy_thread <from_channel> <thread_ts> <to_channel>

    The parent and every reply LUCY wrote go over in order, text + blocks,
    images re-uploaded into the new thread; other people's replies stay
    behind. Copy only: the old thread is untouched (retract it with
    `slack_delete` once the copy is checked). Megan 2026-11-06, Omar's
    #old-omar-dont-use -> #24232-kalkan-marketing-inc-omar-mohamad."""
    import ssl as _ssl, time as _time
    import urllib.request
    parts = (args or "").split()
    if len(parts) < 3:
        return False, "slack_copy_thread needs <from_channel> <thread_ts> <to_channel>"
    src, ts, dest = parts[0], parts[1], parts[2]
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        token = _load_token()
        ctx = _ssl.create_default_context(cafile=certifi.where())
        client = WebClient(token=token, ssl=ctx)
        me = client.auth_test()["user_id"]
        msgs = client.conversations_replies(channel=src, ts=ts, limit=200)["messages"]
        mine = [m for m in msgs if m.get("user") == me]
        if not mine or mine[0].get("ts") != ts:
            return False, f"{src}/{ts} is not a thread Lucy ({me}) started"
        new_ts, copied = None, 0
        for m in mine:
            text = m.get("text") or ""
            if m.get("files"):
                for f in m["files"]:
                    req = urllib.request.Request(
                        f["url_private"], headers={"Authorization": f"Bearer {token}"})
                    data = urllib.request.urlopen(req, context=ctx, timeout=60).read()
                    if data[:15].lower().startswith(b"<!doctype html"):
                        return False, f"could not download {f.get('name')} (sign-in page)"
                    client.files_upload_v2(
                        channel=dest, thread_ts=new_ts, file=data,
                        filename=f.get("name") or "image.png",
                        initial_comment=text or None)
                    text = ""
            else:
                kw = {"channel": dest, "text": text,
                      "unfurl_links": False, "unfurl_media": False}
                if m.get("blocks"):
                    kw["blocks"] = m["blocks"]
                if new_ts:
                    kw["thread_ts"] = new_ts
                r = client.chat_postMessage(**kw)
                if new_ts is None:
                    new_ts = r["ts"]
            copied += 1
            _time.sleep(1.2)
    except Exception as e:  # noqa: BLE001
        return False, f"copy FAILED after part of it: {type(e).__name__} {str(e)[:160]}"
    return True, f"copied {copied} of Lucy's msg(s) {src}/{ts} -> {dest}/{new_ts}"


def _action_slack_dedupe(args: str) -> tuple[bool, str]:
    """Delete REPEATS of a line Lucy posted, keeping the first -- across every
    room her call-outs go to, or one room.

      slack_dedupe all 300            # preview: the last 300 min, every call-out room
      slack_dedupe all 300 --apply    # delete the repeats
      slack_dedupe C0A32EEEG4Q 120 --apply

    2026-09-28 19:33: four overlapping poster runs put the same pace line
    four times into #highline-b2b-box-sales and #southshore-d2d-sales
    (fixed with a run lock, af4a7b2); Megan: "get the dupes deleted asap --
    check ALL channels". Only messages LUCY posted (chat.delete cannot touch
    anyone else's), only EXACT repeats of a text inside the window, and the
    earliest copy always stays. A board post carries its time in the text,
    so two boards never match; an identical alert line twice inside the
    window is a repeat by definition. Preview unless --apply."""
    import ssl as _ssl, time as _time
    parts = (args or "").split()
    if not parts:
        return False, "slack_dedupe <channel_id|all> [minutes] [--apply]"
    where = parts[0]
    apply = "--apply" in parts
    nums = [p for p in parts[1:] if p.isdigit()]
    minutes = int(nums[0]) if nums else 240
    try:
        import certifi
        from slack_sdk import WebClient
        from automations.shared.slack_metrics_post import _load_token
        client = WebClient(token=_load_token(),
                           ssl=_ssl.create_default_context(cafile=certifi.where()))
        me = client.auth_test().get("user_id")
    except Exception as e:  # noqa: BLE001
        return False, f"slack client: {type(e).__name__} {str(e)[:160]}"
    if where.lower() == "all":
        rooms = set()
        try:
            from automations.icd_alerts import post as _P, gap_callouts as _GC
            for chans in _P.approved_channels().values():
                rooms.update(c.id for c in chans)
            for chans in _P.approved_knocks().values():
                rooms.update(d["channel_id"] for d in chans if not str(d.get("channel_id", "")).startswith("imessage"))
            rooms.update(_GC.HOST_SLACK.values())
        except Exception as e:  # noqa: BLE001
            return False, f"could not list the rooms: {type(e).__name__} {str(e)[:160]}"
        rooms = sorted(rooms)
    else:
        rooms = [where]
    oldest = str(_time.time() - minutes * 60)
    lines, deleted, kept = [], 0, 0
    for cid in rooms:
        try:
            res = client.conversations_history(channel=cid, oldest=oldest, limit=200) or {}
        except Exception as e:  # noqa: BLE001
            lines.append(f"{cid}: cannot read ({type(e).__name__} {str(e)[:80]})")
            continue
        mine = [m for m in (res.get("messages") or []) if m.get("user") == me and not m.get("files")]
        by_text: dict = {}
        for m in mine:
            by_text.setdefault((m.get("text") or "").strip(), []).append(m)
        for text, msgs in by_text.items():
            if len(msgs) < 2 or not text:
                continue
            msgs.sort(key=lambda m: float(m["ts"]))
            first, dupes = msgs[0], msgs[1:]
            kept += 1
            head = text.splitlines()[0][:70]
            for m in dupes:
                if apply:
                    try:
                        client.chat_delete(channel=cid, ts=m["ts"])
                        deleted += 1
                        lines.append(f"{cid} deleted {m['ts']}  {head}")
                    except Exception as e:  # noqa: BLE001
                        lines.append(f"{cid} FAILED {m['ts']}: {type(e).__name__} {str(e)[:80]}")
                else:
                    deleted += 1
                    lines.append(f"{cid} would delete {m['ts']}  {head}")
    verb = "deleted" if apply else "would delete"
    summary = (f"{len(rooms)} room(s), last {minutes} min: {verb} {deleted} repeat(s) of {kept} line(s)"
               + ("" if apply else "  [preview -- add --apply]"))
    return True, summary + ("\n" + "\n".join(lines[:60]) if lines else "")


def _action_set_autorun_cap(args: str) -> tuple[bool, str]:
    """Raise TODAY's runaway cap -- `lucy set_autorun_cap 150`.

    For the backfill day: somebody has decided to re-post ten offices and the
    hundred ordinary runs are already spent. It writes a DATED file, so the
    guard is back at its normal 100 tomorrow with nobody having to remember to
    put it back.

    PLUMBING, and it has to be: the cap is already reached when you need this,
    and an action that the cap itself blocks would be a lock with the key
    inside. Only ever UP -- a row that could LOWER the cap could silence the
    queue, and the way to stop work is to cancel the rows.
    """
    text = (args or "").strip().split()
    if not text:
        return False, ("say a number, e.g. `lucy set_autorun_cap 150` -- "
                       "today's cap is %d" % _daily_cap())
    try:
        want = int(text[0])
    except ValueError:
        return False, "%r is not a number" % text[0][:40]
    if want > MAX_AUTORUN_CAP:
        return False, ("%d is past the %d ceiling -- that is likelier a typo "
                       "than an intention" % (want, MAX_AUTORUN_CAP))
    if want <= DAILY_AUTORUN_CAP:
        return False, ("%d is not above the standing cap of %d; an override may "
                       "only raise it. Cancel rows to do less."
                       % (want, DAILY_AUTORUN_CAP))
    today = dt.date.today().isoformat()
    try:
        _CAP_OVERRIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CAP_OVERRIDE_PATH.write_text(json.dumps({"day": today, "cap": want}))
    except OSError as e:
        return False, "could not write the override: %s" % str(e)[:120]
    return True, ("cap raised to %d for %s only (back to %d tomorrow); "
                  "queued rows resume on the next pass"
                  % (want, today, DAILY_AUTORUN_CAP))


ACTIONS = {
    "ping": _action_ping,
    "peer_probe": _action_peer_probe,
    "peer_rescue": _action_peer_rescue,
    "restart": _action_peer_rescue,
    "peer_keys_sync": _action_peer_keys_sync,
    "google_login": _action_google_login,
    "set_autorun_cap": _action_set_autorun_cap,
    "messages_diag": _action_messages_diag,
    "restart_messages": _action_restart_messages,
    "find_group": _action_find_group,
    "sendtext": _action_sendtext,
    "textgroup": _action_textgroup,
    "textgroup_image": _action_textgroup_image,
    "run_b2b_dispositions": _action_run_b2b_dispositions,
    "text_dispositions": _action_text_dispositions,
    "text_tracker": _action_text_tracker,
    "text_obcl": _action_text_obcl,
    "sendimage_diag": _action_sendimage_diag,
    "sendimage_fmt": _action_sendimage_fmt,
    "sendimage_loc": _action_sendimage_loc,
    "fda_check": _action_fda_check,
    "stage_img_test": _action_stage_img_test,
    "shortcuts_probe": _action_shortcuts_probe,
    "reveal_python": _action_reveal_python,
    "install_b2b_dispositions": _action_install_b2b_dispositions,
    "focus_owner": _action_focus_owner,
    "screendrive": _action_screendrive,
    "logtail": _action_logtail,
    "daystate": _action_daystate,
    "probe_knocks": _action_probe_knocks,
    "captainship_send_owner": _action_captainship_send_owner,
    "harvest_zones": _action_harvest_zones,
    "campaign_scan": _action_campaign_scan,
    "pip_install": _action_pip_install,
    "playwright_install": _action_playwright_install,
    "install_pinned_chrome": _action_install_pinned_chrome,
    "set_applicant_service_account": _action_set_applicant_service_account,
    "applicant_key": _action_applicant_key,
    "rerun": _action_rerun,
    "onboard_apply": _action_onboard_apply,
    "update": _action_update,
    "git_status": _action_git_status,
    "git_diff": _action_git_diff,
    "git_stash": _action_git_stash,
    "git_recover": _action_git_recover,
    "cherry_pick": _action_cherry_pick,
    "set_machine_profile": _action_set_machine_profile,
    "icd_board": _action_icd_board,
    "icd_correct_sales": _action_icd_correct_sales,
    "purge_login_test_profile": _action_purge_login_test_profile,
    "set_meta_token": _action_set_meta_token,
    "set_cloudflare_token": _action_set_cloudflare_token,
    "set_doubleentry_creds": _action_set_doubleentry_creds,
    "set_appstream_creds": _action_set_appstream_creds,
    "set_appstream_username": _action_set_appstream_username,
    "set_appstream_state": _action_set_appstream_state,
    "set_appstream_alt_state": _action_set_appstream_alt_state,
    "appstream_promote_alt": _action_appstream_promote_alt,
    "set_payroll_webapp": _action_set_payroll_webapp,
    "set_slack_token": _action_set_slack_token,
    "set_slack_user_token": _action_set_slack_user_token,
    "push_slack_tokens": _action_push_slack_tokens,
    "push_cred_file": _action_push_cred_file,
    "push_posted_state": _action_push_posted_state,
    "set_posted_state": _action_set_posted_state,
    "set_cred_file": _action_set_cred_file,
    "set_office_slack_token": _action_set_office_slack_token,
    "set_dd_bot_token": _action_set_dd_bot_token,
    "set_dd_app_token": _action_set_dd_app_token,
    "set_gbp_token": _action_set_gbp_token,
    "set_gdocs_token": _action_set_gdocs_token,
    "set_gmail_token": _action_set_gmail_token,
    "set_credico_state": _action_set_credico_state,
    "set_ownerville_state": _action_set_ownerville_state,
    "set_appstream_state": _action_set_appstream_state,
    "set_contacts_token": _action_set_contacts_token,
    "set_contacts_ro_token": _action_set_contacts_ro_token,
    "restart_holder": _action_restart_holder,
    "restart_orchestrator": _action_restart_orchestrator,
    "restart_poller": _action_restart_poller,
    "restart_hub": _action_restart_hub,
    "install_hub_watch": _action_install_hub_watch,
    "install_mini_control_read": _action_install_mini_control_read,
    "install_mini_control_text": _action_install_mini_control_text,
    "restart_jiraiya": _action_restart_jiraiya,
    "install_lucy2_digest": _action_install_lucy2_digest,
    "install_card_scheduler": _action_install_card_scheduler,
    "peek": _action_peek,
    "audit_bot_ls": _action_audit_bot_ls,
    "audit_bot_peek": _action_audit_bot_peek,
    "audit_bot_quarantine": _action_audit_bot_quarantine,
    "audit_bot_snapshot": _action_audit_bot_snapshot,
    "audit_bot_deploy": _action_audit_bot_deploy,
    "text_replies": _action_text_replies,
    "logdump": _action_logdump,
    "approve_office": _action_approve_office,
    "install_night_knocks": _action_install_night_knocks,
    "night_knocks_resend": _action_night_knocks_resend,
    "install_ad_photo_threads": _action_install_ad_photo_threads,
    "install_interviewer_appearance": _action_install_interviewer_appearance,
    "install_jiraiya": _action_install_jiraiya,
    "set_raffi_app_password": _action_set_raffi_app_password,
    "set_alphalete_app_password": _action_set_alphalete_app_password,
    "set_lucysterling_app_password": _action_set_lucysterling_app_password,
    "post_note": _action_post_note,
    "signin_ask": _action_signin_ask,
    "incident_resolve": _action_incident_resolve,
    "incident_working": _action_incident_working,
    "incident_waiting": _action_incident_waiting,
    "incident_triage": _action_incident_triage,
    "incident_unmark": _action_incident_unmark,
    "incident_close_stranded": _action_incident_close_stranded,
    "install_enrollment_pending": _action_install_enrollment_pending,
    "git_push_setup": _action_git_push_setup,
    "git_push_check": _action_git_push_check,
    "install_tracker_auto_commit": _action_install_tracker_auto_commit,
    "funnel_board_unlock": _action_funnel_board_unlock,
    "appstream_clear_session": _action_appstream_clear_session,
    "set_appstream_alt_creds": _action_set_appstream_alt_creds,
    "set_appstream_account": _action_set_appstream_account,
    "appstream_whoami_account": _action_appstream_whoami_account,
    "appstream_whoami": _action_appstream_whoami,
    "provision_appstream": _action_provision_appstream,
    "install_indeed_source_report": _action_install_indeed_source_report,
    "install_tracker_mirror": _action_install_tracker_mirror,
    "install_day_orchestrator": _action_install_day_orchestrator,
    "install_bg_check_sync": _action_install_bg_check_sync,
    "install_bg_check_watchdog": _action_install_bg_check_watchdog,
    "run_bg_check_sync": _action_run_bg_check_sync,
    "box_backfill_pending": _action_box_backfill_pending,
    "post_nsf_correction": _action_post_nsf_correction,
    "reseed_appstream": _action_reseed_appstream,
    "push_appstream_fleet": _action_push_appstream_fleet,
    "login_check": _action_login_check,
    "sara_probe": _action_sara_probe,
    "group_members": _action_group_members,
    "text_resolve": _action_text_resolve,
    "purge_retired_appstream_creds": _action_purge_retired_appstream_creds,
    "set_ownerville_creds": _action_set_ownerville_creds,
    "appstream_renew_probe": _action_appstream_renew_probe,
    "sheets_login": _action_sheets_login,
    "blueink_login": _action_blueink_login,
    "set_sheets_cookies": _action_set_sheets_cookies,
    "appstream_status": _action_appstream_status,
    "watch_test": _action_watch_test,
    "diag": _action_diag,
    "nsf_screenshot_diag": _action_nsf_screenshot_diag,
    "nsf_fix_rollcall": _action_nsf_fix_rollcall,
    "nsf_status": _action_nsf_status,
    "chrome_sync_diag": _action_chrome_sync_diag,
    "chrome_unstick": _action_chrome_unstick,
    "ov_unstick": _action_ov_unstick,
    "kill_report": _action_kill_report,
    "machine_info": _action_machine_info,
    "disk_report": _action_disk_report,
    "disk_cleanup": _action_disk_cleanup,
    "sheets_whoami": _action_sheets_whoami,
    "relay_faults": _action_relay_faults,
    "slack_whoami": _action_slack_whoami,
    "slack_channel": _action_slack_channel,
    "slack_find": _action_slack_find,
    "focus_dm_check": _action_focus_dm_check,
    "slack_thread": _action_slack_thread,
    "slack_delete": _action_slack_delete,
    "slack_copy_thread": _action_slack_copy_thread,
    "slack_dedupe": _action_slack_dedupe,
    "clear_untracked": _action_clear_untracked,
    "set_sleep": _action_set_sleep,
    "reboot": _action_reboot,
}


# ---------------------------------------------------------------------------
# Enqueue + poll
# ---------------------------------------------------------------------------

def _rerun_home(args: str, by: str = "") -> str | None:
    """The runner that owns the report a `rerun` row names, or None for Lucy 1.

    A rerun with no --machine used to land on Lucy 1 whatever the report was.
    2026-10-10: the failure post said `lucy rerun rc_contact_sync`, that went
    to Lucy 1, and Lucy 1 has no B2B SaraPlus login -- it died in a second and
    the post counted it as 'failed again'. 230 reports live on Lucy 2/3/4, and
    their credentials and browser sessions live there with them. An explicit
    --machine still wins; this only fills in the one nobody named."""
    try:
        parts = shlex.split(args or "")
    except ValueError:
        parts = (args or "").split()
    if not parts:
        return None
    try:
        cfg = registry.load_config()
        r = registry.resolve_report(cfg, parts[0])
    except Exception:  # noqa: BLE001 — routing must never sink the rerun
        return None
    home = (getattr(r, "machine", None) or "").strip() if r else ""
    # 2026-10-21 (Megan): a hand-queued rerun goes to the emptiest Lucy that can
    # really run it — never onto a box mid-4am-batch. All the rules live in
    # routing.py; any error leaves the job at home, exactly as before.
    raw_r = ((getattr(cfg, "raw", None) or {}).get("reports", {})
             .get(parts[0]) if r else None)
    if raw_r is not None and not str(by).startswith(AUTO_BY_PREFIX):
        try:
            history = {}
            for m in _fleet.RUNNERS:
                try:
                    # Own workbooks only (2026-12-17): AUTOMATION MASTER used to
                    # be opened first, so a jam there held up every rerun. A Lucy
                    # with no live queue of her own just isn't a target.
                    ws = _own_live_tab(m, _control_tab_for(m))
                    if ws is not None:
                        history[m] = ws.get_all_values()[1:]
                except Exception:  # noqa: BLE001 — that box just isn't a target
                    pass
            from automations.shared import silent_job_watch as _sjw
            picked = routing.pick(
                raw_r, parts[0], by,
                history, _sjw.read_beats(), _parse_ts,
                beat_id=lambda m: _sjw.job_id_for_machine("mini_control", m))
        except Exception as e:  # noqa: BLE001 — fall back to home
            print("[mini_control] couldn't compare queues ({}) — using "
                  "home".format(e), flush=True)
            picked = None
        if picked:
            print("[mini_control] {} → {} (least loaded right now; its usual "
                  "box {} is busier)".format(parts[0], picked,
                                            home or DEFAULT_MACHINE), flush=True)
            return picked
    if not home or home == DEFAULT_MACHINE:
        return None
    print("[mini_control] {} lives on {} — queuing it there".format(
        parts[0], home), flush=True)
    return home


def enqueue(action: str, args: str = "", by: str = "", *, sandbox: bool = False,
            machine: str | None = None, auto: bool = False,
            skip_if_waiting: bool = False) -> None:
    """Add a fix request to the queue (called by Eve / Megan / the orchestrator).
    Targets `machine`'s tab (default 'Lucy 1' → the original 'Mini Control').

    `auto=True` stamps the By column `auto:<name>` — CODE queued this, not a
    person. A `rerun` row is the only place that changes behaviour today: a
    human's rerun marks the report's alert thread :pending: ("I'm on this"), and
    a watchdog's must not, because nobody is (see _action_rerun / is_manual).
    Any future automated enqueuer should pass it; forgetting it costs one wrong
    ⏳, which the daily sweep clears.

    No `by` = WHOEVER THIS MACHINE IS (Megan 2026-12-13: "you should know based
    on the machine"): the Mac's/PC's account name, "Lucy" on a Lucy box. It used
    to be "Eve" for everyone, so a rerun queued by code on a Lucy, or from
    Megan's Mac without --by, put "Working on it -- Eve" on a thread Eve never
    touched. "Lucy" is in _AUTO_BY, so a Lucy's own rerun marks nothing."""
    if not str(by).strip():
        by = _who_is_here()
    if auto and not str(by).startswith(AUTO_BY_PREFIX):
        by = "{}{}".format(AUTO_BY_PREFIX, by)
    if action == "rerun" and machine is None:
        machine = _rerun_home(args, by)
    # No machine named = this box's own queue (Lucy 1 off a laptop), but still
    # through the OWN-WORKBOOK path below. Left as None it fell to
    # `_open(..., legacy=True)` — the old AUTOMATION MASTER tab — so a plain
    # `lucy rerun <lucy-1 report>` ran but never showed in Lucy 1's own
    # `--status` (2026-11-11: two reruns looked lost for an hour and nearly got
    # queued twice; see reference_per_lucy_queue_workbooks).
    if machine is None and not sandbox:
        machine = _machine_profile(None)
    # NOTE _tab_is_live (module level) is what "a runner reads this tab" means.
    # An EXPLICIT --machine target whose tab doesn't exist is a typo, not a new
    # machine: _open would silently create a tab no poller reads and the row
    # would sit "queued" forever (--machine lucy2 vs 'Lucy 2', 2026-08-20 —
    # looked exactly like a wedged poller). Machine names are matched loosely
    # (case/space/hyphen-insensitive) against the tabs that already exist, so
    # 'lucy2' still routes to 'Mini Control - Lucy 2'. A genuinely NEW machine
    # bootstraps its own tab the first time ITS poller runs — never from here.
    #
    # HER OWN WORKBOOK FIRST, and then AUTOMATION MASTER is never touched
    # (2026-12-17). It used to be opened for its tab list on every queue command,
    # so when that file jammed, queueing to a perfectly healthy Lucy hung with
    # it: Lucy 4 waited ten minutes for an `update`.
    state, ws = (None, None) if machine is None or sandbox \
        else _own_queue(machine)
    if state == "idle":
        print("[mini_control] {} has never run anything from her queue — nothing "
              "queued, it would sit 'queued' forever. Is she set up yet?".format(
                  control_books.name_for(machine)))
        return
    if state == "live":
        machine = control_books.name_for(machine)
    elif machine is not None and not sandbox:
        sh, sheets = _book()
        prefix = "{} - ".format(CONTROL_TAB)
        tabs = {t.title for t in sheets
                if t.title == CONTROL_TAB or t.title.startswith(prefix)}
        def _canon_m(s):
            return re.sub(r"[^a-z0-9]", "", s.lower())
        wanted = _control_tab_for(machine)
        cands = [t for t in tabs if _canon_m(t) == _canon_m(wanted)]
        if not cands:
            known = ", ".join(sorted(
                (t[len(prefix):] if t != CONTROL_TAB else DEFAULT_MACHINE)
                for t in tabs))
            print("[mini_control] UNKNOWN machine '{}' — nothing queued. "
                  "Known machines: {}".format(machine, known))
            return
        # EXISTING is not the same as READ (Megan 2026-08-25). The check above
        # only refuses a tab that isn't there, so it stopped NEW orphan tabs and
        # nothing else — an orphan created before it landed still matches, still
        # passes, and still swallows the row. 'Mini Control - Mini' is exactly
        # that: `--machine "Mini"` (Lucy 1's tab is plain 'Mini Control') made it
        # before 1839245, and Eve lost a push_cred_file into it on 8/24, FOUR DAYS
        # after the guard shipped. It sat 'queued' for five days with no error,
        # which is the whole failure mode this was supposed to end.
        #
        # So the bar is a tab a RUNNER has demonstrably drained, applied to a lone
        # candidate too, not just to twins.
        proven = [t for t in cands if _tab_is_live(sh, t)]
        if len(cands) == 1:
            if not proven:
                if _tab_liveness(sh, cands[0]) is None:
                    # UNREADABLE is not ORPHANED (2026-10-26). Sheets timed out all
                    # afternoon and Lucy 4 — 681 rows drained, one that same evening
                    # — was reported as a tab "NO runner has ever drained". Still
                    # refuse to queue (fail-safe), but say what actually happened.
                    print("[mini_control] couldn't read {} — Google Sheets isn't "
                          "answering. Nothing queued for '{}'; try again in a few "
                          "minutes.".format(cands[0], machine))
                    return
                print("[mini_control] machine '{}' has a tab ({}) but NO runner "
                      "has ever drained it — nothing queued, it would sit "
                      "'queued' forever. Known machines: {}".format(
                          machine, cands[0], ", ".join(sorted(
                              (t[len(prefix):] if t != CONTROL_TAB
                               else DEFAULT_MACHINE) for t in tabs
                              if _tab_is_live(sh, t)))))
                return
            target = cands[0]
        else:
            # Twin tabs that differ only in case/spacing (an orphan from an old
            # typo next to the real one): route to the tab a poller has
            # DEMONSTRABLY read — it has processed rows; an orphan never does.
            target = proven[0] if len(proven) == 1 else (
                wanted if wanted in tabs else cands[0])
        machine = DEFAULT_MACHINE if target == CONTROL_TAB \
            else target[len(prefix):]
        # The tab list already holds this tab's handle — _open would spend two
        # more reads (workbook + tab lookup) fetching the same object.
        for t in sheets:
            if t.title == target and (CONTROL_SHEET_ID, target) not in _WS_CACHE:
                _WS_CACHE[(CONTROL_SHEET_ID, target)] = (time.time(), t)
        ws = _open(sandbox, machine, legacy=True)
    else:
        ws = _open(sandbox, machine, legacy=True)
    if skip_if_waiting and _already_waiting(ws, action, args):
        print(f"[mini_control] skipped: {action} {args} is already waiting on "
              f"{_control_tab_for(_machine_profile(machine))}")
        return
    ws.append_row([_now_tz(), action, args, by, "queued", "", ""],
                  value_input_option="RAW")
    # Don't echo a secret back at the person queueing it — their terminal
    # scrollback is one more place the password would sit.
    shown = "<redacted>" if action in SECRET_ACTIONS else args
    where = getattr(getattr(ws, "spreadsheet", None), "id", None)
    home = " (own workbook)" if where and where != CONTROL_SHEET_ID else ""
    print(f"[mini_control] queued: {action} {shown} (by {by}) "
          f"→ {_control_tab_for(_machine_profile(machine))}{home}")


def _already_waiting(ws, action: str, args: str) -> bool:
    """Is the same job already queued or running on this tab?

    WHY (Megan 2026-10-29). The new-start thread scan queues a rerun every 30
    minutes whether or not the last one ran. While Lucy 1's queue was stuck it
    stacked FIVE copies of `rerun new_start_thread_replies`, which would have
    run back to back. A scheduled enqueuer passes skip_if_waiting so one waiting
    copy is enough. A read error answers False — queueing a duplicate is safer
    than dropping the job."""
    try:
        rows = ws.get_all_values()[1:]
    except Exception:  # noqa: BLE001
        return False
    want = (str(action).strip().lower(), str(args or "").strip())
    return any(len(r) > 4
               and (str(r[1]).strip().lower(), str(r[2]).strip()) == want
               and str(r[4]).strip().lower() in ("queued", "running")
               for r in rows)


#: Statuses only a RUNNER writes. A tab carrying one of these has been drained
#: by a real poller at least once, which is the only proof that queueing into it
#: will ever do anything.
#:
#: `canceled` is deliberately NOT here, and that is the whole subtlety (Megan
#: 2026-08-25). The orphan 'Mini Control - Mini' reads
#: {'canceled': 10, 'queued': 4} — a human clearing out rows that were never
#: going to run. So the obvious test, "any row not queued", calls that tab LIVE
#: and lets the next row strand exactly like the last five. Only done/failed are
#: written by a poller finishing work.
_RUNNER_STATUSES = ("done", "failed")


#: The control workbook + its tab list, opened once per process (2026-10-29).
#: `lucy update` queues on every Lucy, and each enqueue used to re-open the
#: workbook, re-list its tabs and re-read the WHOLE tab for proof of life: ~6
#: reads a Lucy, 24 for one update — on the per-user cap every Lucy shares.
#: With the cap already full, each of those 24 got a 429, slept and retried, and
#: `lucy update` sat 25 minutes queueing nothing. Same TTL as _WS_CACHE.
_BOOK_CACHE: dict = {}


def _book(key: str = CONTROL_SHEET_ID):
    """(Spreadsheet, [Worksheet]) for a control workbook — 2 reads the first
    time in a process, none after."""
    hit = _BOOK_CACHE.get(key)
    if hit and time.time() - hit[0] < _WS_TTL_S:
        return hit[1], hit[2]
    sh = _fill._client().open_by_key(key)
    sheets = sh.worksheets()
    _BOOK_CACHE[key] = (time.time(), sh, sheets)
    return sh, sheets


def _own_queue(machine: str):
    """(state, tab) of `machine`'s queue in her OWN workbook:

      "live"       a runner drains it — queue here.
      "idle"       it reads fine and NO runner ever has: she isn't set up (a
                   poller proves its own tab the first time it opens it).
      "unreadable" Google didn't answer. The old tab is still drained, so
                   falling back there can't strand a row.
      None         no workbook of her own (a laptop, a typo)."""
    name = control_books.name_for(machine)
    if not name:
        return None, None
    tab = _control_tab_for(name)
    try:
        osh, osheets = _book(control_books.BOOKS[name])
        ws = next((t for t in osheets if t.title == tab), None)
        live = False if ws is None else _tab_liveness(osh, tab)
    except Exception:  # noqa: BLE001
        return "unreadable", None
    if live is None:
        return "unreadable", None
    return ("live", ws) if live else ("idle", None)


def _own_live_tab(machine: str, tab: str = ""):
    """`machine`'s tab in her OWN workbook when a runner has proven it, else
    None."""
    return _own_queue(machine)[1]


#: Tabs a runner has drained, remembered on disk so a queue command doesn't
#: re-read a whole control tab (hundreds of rows) to re-prove what it proved an
#: hour ago. Only a YES is remembered: "never drained" and "unreadable" are
#: always re-checked, so an orphan can never be waved through by the memo.
_LIVE_MEMO = REPO_ROOT / "output" / ".mini_control_live_tabs.json"
_LIVE_MEMO_TTL_S = 24 * 3600


def _memo_key(sh, title: str):
    sid = getattr(sh, "id", None)
    return "{}|{}".format(sid, title) if isinstance(sid, str) else None


def _memo_live(key) -> bool:
    if not key:
        return False
    try:
        seen = json.loads(_LIVE_MEMO.read_text(encoding="utf-8")).get(key)
        return bool(seen) and time.time() - float(seen) < _LIVE_MEMO_TTL_S
    except Exception:  # noqa: BLE001
        return False


def _memo_save(key) -> None:
    if not key:
        return
    try:
        try:
            memo = json.loads(_LIVE_MEMO.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            memo = {}
        memo[key] = time.time()
        _LIVE_MEMO.parent.mkdir(parents=True, exist_ok=True)
        _LIVE_MEMO.write_text(json.dumps(memo), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


#: Seconds to wait before each re-read of a control tab that failed to read.
_LIVENESS_RETRY_S = (3, 10)


def _tab_liveness(sh, title: str):
    """True = a runner has drained this tab, False = none ever has, None = the
    tab could not be read (after retrying — a slow Sheets read is not proof of
    an orphan; 2026-10-26 Lucy 4)."""
    key = _memo_key(sh, title)
    if _memo_live(key):
        return True
    for wait in (0,) + tuple(_LIVENESS_RETRY_S):
        if wait:
            time.sleep(wait)
        try:
            vals = sh.worksheet(title).get_all_values()
        except Exception:  # noqa: BLE001
            continue
        live = any(len(r) > 4 and str(r[4]).strip().lower() in _RUNNER_STATUSES
                   for r in vals[1:])
        if live:
            _memo_save(key)
        return live
    return None


def _tab_is_live(sh, title: str) -> bool:
    """Has a runner ever drained this control tab?

    Fail-SAFE on a read error: answers False, so an unreadable tab is treated as
    an orphan and the caller refuses to queue rather than dropping the row into
    something that may never be read. The cost of a false 'no' is a clear error
    message; the cost of a false 'yes' is silence for five days. (The caller
    tells "unreadable" apart from "orphaned" with _tab_liveness.)"""
    return _tab_liveness(sh, title) is True


def _set(ws, rownum: int, status: str, result: str = "", finished: bool = False) -> None:
    """Write Status / Result / Finished At (cols E,F,G) for one row, one call."""
    fin = _now_tz() if finished else ""
    ws.update_cells(
        [gspread.Cell(rownum, 5, status),
         gspread.Cell(rownum, 6, (result or "")[:480]),
         gspread.Cell(rownum, 7, fin)],
        value_input_option="RAW",
    )


def _autoruns_today(rows: list[dict]) -> int:
    """How many SIDE-EFFECTING fixes already ran (or are running) today — for the
    runaway cap. PLUMBING_ACTIONS (ping, update, restart_*, pip_install, …) are
    bounded/idempotent deploy churn, not runaway risks, so they're excluded: a
    hands-on multi-person deploy day shouldn't burn the budget that's meant to
    bound repeated REPORT runs (rerun). READONLY_ACTIONS (logtail, git_status,
    git_diff, …) are excluded for the same reason and one more: they're how a
    failure gets diagnosed, so charging them means a bad morning spends the
    budget it needs (2026-08-13 — 55 of the day's 100 rows were reads).

    "Today" is THIS poller's day. Matching the date as a string prefix charged a
    row to whatever day the QUEUER's clock said, so an off-timezone late-night
    row counted on the wrong side of midnight (2 such rows on Lucy 2's tab, both
    2026-08-13) — see _parse_ts."""
    today = dt.datetime.now().astimezone().date()
    free = PLUMBING_ACTIONS | READONLY_ACTIONS
    n = 0
    for r in rows:
        if str(r.get("Status", "")).strip().lower() not in ("done", "failed", "running"):
            continue
        if str(r.get("Action", "")).strip().lower() in free:
            continue
        queued = _parse_ts(r.get("Queued At", ""))
        if queued is not None and queued.date() == today:
            n += 1
    return n


_ORPHAN_GRACE_MIN = 10


def _reclaim_orphans(ws, rows, lane: str = LANE_MAIN,
                     text_live: bool = True) -> int:
    """Close rows still marked 'running' that nothing is actually running.

    WHY (Megan 2026-08-19): three stale pills in one day —
    box_order_log_roshan (orphaned by a poller restart), fiber_activations
    (sat 'running' ~5h after it had finished writing both blocks) and the
    daily_rep_breakdown row. Each one cost real time chasing work that was
    already done, and the fiber pill nearly caused a DUPLICATE re-run.

    THE INVARIANT that makes this safe: poll_once is SYNCHRONOUS and
    single-threaded — it sets a row 'running', executes the action to
    completion, then writes the result. So at the TOP of a pass nothing this
    poller launched can still legitimately be 'running'; anything that is was
    left behind by a crash, a kill, a re-exec or a launchd restart.

    THAT INVARIANT IS PER-LANE, and this only reclaims rows its OWN lane runs.
    The lanes are separate processes: a 22-minute `rerun` is legitimately
    'running' in the main lane while the read lane polls every 20s, and the read
    lane must not mistake it for an orphan and mark it dead mid-flight — that is
    precisely the duplicate-run hazard this function exists to prevent. Since the
    lane split is by action name, "rows my lane runs" is exact, not a heuristic.

    A _ORPHAN_GRACE_MIN cushion on the row's own 'started <ts>' stamp guards the
    one case the invariant does not cover: a second poller process briefly
    overlapping this one. Rows younger than that are left alone, so a live job is
    never stolen. Marked 'orphaned' (not 'failed') so it is obvious in the tab
    that the action's outcome is UNKNOWN — it may well have completed.

    WHO STARTED IT WINS over the action name. A text row can run on main (while
    the text lane is down) or on the text lane, so poll_once tags each row it
    starts "· <lane> lane"; a tagged row is only ever reclaimed by that lane.
    Untagged rows (started by older code) fall back to the action-name split."""
    import re as _re
    now = dt.datetime.now()
    n = 0
    for i, row in enumerate(rows):
        if str(row.get("Status", "")).strip().lower() != "running":
            continue
        tag = _re.search(_LANE_TAG_RE, str(row.get("Result", "")))
        if tag:
            if tag.group(1) != lane:
                continue                  # another lane started it — hands off
        elif not _lane_owns(str(row.get("Action", "")), lane, text_live):
            continue                      # the other lane's live job — hands off
        started = None
        m = _re.search(r"started\s+(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})",
                       str(row.get("Result", "")))
        if m:
            try:
                started = dt.datetime.fromisoformat(m.group(1).replace(" ", "T"))
            except Exception:  # noqa: BLE001
                started = None
        if started and (now - started).total_seconds() < _ORPHAN_GRACE_MIN * 60:
            continue                      # too fresh — could be a live overlap
        age = f", running {int((now - started).total_seconds() // 60)}m" if started else ""
        try:
            _set(ws, i + 2, "orphaned",
                 f"no poller was running this at {now:%H:%M} — left behind by a "
                 f"restart/kill{age}. The action may have COMPLETED; check its "
                 f"log or output before re-running.", finished=True)
            n += 1
        except Exception:  # noqa: BLE001 — reclaiming must never break the pass
            pass
    return n


def _pass_order(rows: list, lane: str = LANE_MAIN) -> list:
    """(index, row) for one pass — PLUMBING FIRST, then sheet order.

    THE QUEUE IS ONE SERIAL WORKER AND A BACKFILL IS DOZENS OF ROWS. On
    2026-09-23 Eve queued ~90 `rerun ad_photo_threads` rows (ten offices x eight
    dates, four to six minutes each); a deploy queued at 12:49 was still waiting
    at 15:15, and so were two incident rows and the ping behind it. Nothing was
    broken -- the lane was healthy and grinding through them in order -- but
    three hours is the same outcome as broken for the person waiting, and it is
    exactly how a session concludes the poller is dead. It cost one this
    afternoon.

    The read lane already fixed this for READS (2026-08-27). This is the same
    argument for the other cheap rows: `update`, `restart_poller`, `ping` and
    their siblings are bounded, idempotent plumbing -- seconds each -- and they
    are how the machine gets fixed. A deploy that has to wait out a backfill is
    a deploy nobody can rely on, and `update` is already exempt from the daily
    cap for this very reason.

    NOT A PRIORITY SYSTEM, and deliberately not. Two buckets, each in sheet
    order: plumbing, then everything else. Reports keep their FIFO order among
    themselves -- a backfill still runs oldest-first, which is what makes it
    re-runnable -- and plumbing cannot starve reports because there is never
    much of it.

    The TEXT lane adds one rule: captures (text_tracker) go after the pure
    sends, so a Tableau capture waiting on the browser never holds a ready
    text. Main's order is unchanged.
    """
    numbered = list(enumerate(rows))

    def _key(pair):
        a = str(pair[1].get("Action", "")).strip().lower()
        if a in PLUMBING_ACTIONS:
            return 0
        if lane == LANE_TEXT and a in TEXT_CAPTURE_ACTIONS:
            return 2
        return 1
    return sorted(numbered, key=_key)


def _plumbing_waiting(ws, lane: str) -> bool:
    """Is a PLUMBING row (update, restart_poller, ping…) sitting queued for this
    lane right now? Re-reads the Sheet, so call it between rows, not per row
    read. Best-effort: a read hiccup answers False and the pass carries on."""
    if lane != LANE_MAIN:
        return False
    try:
        rows = ws.get_all_records()
    except Exception:  # noqa: BLE001 — never stall the pass on a peek
        return False
    return any(str(r.get("Status", "")).strip().lower() == "queued"
               and str(r.get("Action", "")).strip().lower() in PLUMBING_ACTIONS
               for r in rows)


#: Set by poll_once when it cut a pass short for plumbing; poll_loop then polls
#: again AT ONCE instead of sleeping (see _plumbing_waiting's caller).
_REPOLL_NOW = False


def poll_once(*, dry_run: bool = False, sandbox: bool = False,
              machine: str | None = None, lane: str = LANE_MAIN,
              legacy: bool = False) -> int:
    """One poll pass: run every 'queued' row's whitelisted action. Returns the
    number of rows acted on.

    Only rows belonging to `lane` are considered — see _lane_owns. The main lane
    leaves READONLY_ACTIONS to the read lane and TEXT_ACTIONS to the text lane
    — the latter only while the text lane is actually running here."""
    ws = _open(sandbox, machine, legacy=legacy, runner=True)
    rows = ws.get_all_records()           # list of dicts keyed by header
    if not (legacy or sandbox):
        global _LAST_ROWS
        _LAST_ROWS = rows                 # stall_watch reuses it: no extra read
    text_live = _text_lane_live() if lane == LANE_MAIN else True
    # Close anything left 'running' by a previous pass before doing new work, so
    # a stale pill never reads as live (see _reclaim_orphans).
    if not dry_run:
        _orphans = _reclaim_orphans(ws, rows, lane, text_live)
        if _orphans:
            print(f"[mini_control] reclaimed {_orphans} orphaned 'running' row(s)",
                  flush=True)
            rows = ws.get_all_records()   # re-read: statuses just changed
    cap_used = _autoruns_today(rows)
    acted = 0
    for i, row in _pass_order(rows, lane):
        if str(row.get("Status", "")).strip().lower() != "queued":
            continue
        rownum = i + 2                    # +1 header row, +1 for 1-based
        action = str(row.get("Action", "")).strip()
        args = str(row.get("Args", "")).strip()
        # Not this lane's row. Skip QUIETLY and leave it 'queued' — the other
        # lane owns it and will pick it up on its own pass. An unknown action
        # belongs to main (the lane that reports it), so it still gets failed
        # rather than sitting queued forever.
        if not _lane_owns(action, lane, text_live):
            continue
        # MAIN COVERING FOR A DOWN TEXT LANE. This pass's snapshot may be an
        # hour old by the time main reaches a text row (it ran a report first),
        # and the text lane may have come up meanwhile and taken the row. So
        # re-ask both right before claiming it — the same row must never be
        # texted by two lanes.
        if (lane == LANE_MAIN and action.strip().lower() in TEXT_ACTIONS
                and not dry_run):
            if _text_lane_live():
                continue                  # the text lane is back — it's theirs
            try:
                if str(ws.cell(rownum, 5).value or "").strip().lower() != "queued":
                    continue              # someone already took it
            except Exception:  # noqa: BLE001 — can't confirm: leave it queued
                continue
        handler = ACTIONS.get(action)

        # A restart is landing: leave this row for the process that will have
        # the new code, and stop the pass. Nothing is lost — the row keeps its
        # place in the queue (see _restart_hold_active).
        if not dry_run and _restart_hold_active():
            _set(ws, rownum, "queued",
                 f"held @ {_now()} — a poller restart is landing; this runs on "
                 f"the NEW code in a few seconds")
            print(f"[mini_control] holding {action} until the restart lands",
                  flush=True)
            break

        if handler is None:
            _set(ws, rownum, "failed",
                 f"unknown action {action!r}; allowed: {', '.join(ACTIONS)}", finished=True)
            acted += 1
            continue
        # The cap bounds runaway REPORT churn only. PLUMBING actions (update,
        # restart_poller, ping, …) must ALWAYS run — else a cap-hit freezes the
        # deploy/recovery channel itself (incl. the very command that clears it).
        # Never let a secret-carrying Args reach a log line or the Result cell.
        shown = "<redacted>" if action in SECRET_ACTIONS else args
        if (action.strip().lower() not in PLUMBING_ACTIONS
                and action.strip().lower() not in READONLY_ACTIONS
                and cap_used >= _daily_cap()):
            # SAY SO OUT LOUD. A capped row stays "queued" while plumbing keeps
            # succeeding, so the queue reads as alive and the skipped rerun looks
            # like it's merely waiting its turn — on 2026-08-13 that cost an hour
            # of watching a row that was never going to run.
            print(f"[mini_control] daily cap ({_daily_cap()}) reached — "
                  f"leaving {action} {shown} queued for a human")
            _set(ws, rownum, "queued",
                 f"daily cap {_daily_cap()} reached @ {_now()} — NOT run; "
                 f"waiting for a human or for the date to roll. Raise it for "
                 f"TODAY with `lucy set_autorun_cap <n>`.")
            continue
        if dry_run:
            print(f"[mini_control] DRY-RUN would run: {action} {shown}")
            _set(ws, rownum, "queued", f"[dry-run] would run {action} {shown} @ {_now()}")
            continue

        print(f"[mini_control] running: {action} {shown}")
        _set(ws, rownum, "running", f"started {_now()} · {lane} lane")
        cap_used += 1
        # Park who queued this for the handler to read (see _CURRENT_BY). Always
        # cleared, so a handler can never inherit the previous row's author.
        global _CURRENT_BY, _CURRENT_ROW
        _CURRENT_BY = str(row.get("By", "")).strip()
        # And which row this is, so a rerun can see a cancel on it mid-run.
        _CURRENT_ROW = (ws, rownum)
        try:
            ok, result = handler(args)
        except Exception as e:
            ok, result = False, f"handler error: {str(e).splitlines()[0][:160]}"
        finally:
            _CURRENT_BY = ""
            _CURRENT_ROW = None
        # A run a person stopped stays 'canceled' -- writing 'failed' over the
        # status they set would read as the report breaking.
        final = ("canceled" if str(result).startswith(CANCELED_PREFIX)
                 else "done" if ok else "failed")
        _set(ws, rownum, final, result, finished=True)
        if action in SECRET_ACTIONS:
            # Blank the Args cell now that the secret has been consumed — pass or
            # fail, it must not stay in the Sheet. Best-effort: losing the redact
            # must not turn a successful install into a failed row, but say so.
            try:
                ws.update_cells([gspread.Cell(rownum, 3, "<redacted>")],
                                value_input_option="RAW")
            except Exception as e:  # noqa: BLE001
                print(f"[mini_control]   ⚠ could NOT redact row {rownum}'s Args "
                      f"({type(e).__name__}) — clear it by hand")
        print(f"[mini_control]   -> {final if final != 'failed' else 'FAILED'}: "
              f"{result[:160]}")
        acted += 1
        # PLUMBING QUEUED MID-PASS JUMPS THE REST OF THE PASS (2026-10-05).
        # _pass_order puts plumbing first, but only among the rows read when the
        # pass STARTED. An `update` queued after that waited for every report the
        # pass had already seen: at 19:25 a fleet deploy reached Lucy 2/3/4 in
        # minutes and sat queued on Lucy 1 behind a delta_lastweek_backfill rerun
        # — which read as "Lucy 1 doesn't drain updates". So after each report,
        # peek: if plumbing is now waiting, end the pass and let poll_loop poll
        # again at once — where an `update` that moved HEAD also reloads the
        # poller BEFORE the next report runs on stale code. Reports keep their
        # FIFO order; they just resume one poll later.
        if (action.strip().lower() not in PLUMBING_ACTIONS
                and _plumbing_waiting(ws, lane)):
            print("[mini_control] plumbing queued mid-pass — ending this pass "
                  "so it runs next", flush=True)
            global _REPOLL_NOW
            _REPOLL_NOW = True
            break
    return acted


def _git_head() -> "str | None":
    """Current repo commit, or None if git can't be read. Used to self-reload the
    poller when `lucy update` advances HEAD."""
    try:
        r = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


# Daily schedule reconcile — the DRIFT-IMMUNE anchor for the 4am start. Every
# timed report is a launchd StartCalendarInterval job that can drift (launchd keeps
# a stale in-memory schedule when a `git pull` updates the plist FILE) — that's the
# 4am->6am recurrence. The com.alphalete.orchestrator-schedule-guard fixes it, but
# it is ITSELF a calendar job that could drift. THIS poller is KeepAlive (no
# calendar → cannot drift; it ran every command all day), so reconciling the
# schedules from HERE is the reliable belt the calendar guard can't be. Runs once
# per day, on the first poll in the 1–2am window (well before the 3am/4am jobs).
_RECONCILE_HOURS = (1, 2)
# AppStream session watch. The module has predicted the rqst expiry and pinged
# for a re-seed since June, but NOTHING CALLED IT: it was unhooked on 2026-06-30
# when Cloudflare started auto-passing, so reports could drive their own login.
# The 2026-08-20 release put that login back behind an interactive check and the
# watch was never re-hooked -- on 8/24 the session died mid-morning in silence
# and surfaced as four failed runs. Hooked HERE because this poller is KeepAlive:
# no calendar to drift, it reloads itself on a code change, and it is already the
# home of the once-a-day reconcile below. watch() is cheap (reads a local file,
# no network), self-throttles to one ping per window per day, and never raises.
# ONE machine only: the state file and the ping throttle are per-machine, so a
# second poller running this would double every ping. The mini is where
# daily_focus / att_focus_raf run and where the human re-seed happens.
def _maybe_appstream_watch(machine: str | None) -> None:
    """Predict / ping / recover both browser sessions. Best-effort, every poll."""
    if _machine_profile(machine) != DEFAULT_MACHINE:
        return
    try:
        from automations.shared import appstream_watch
        appstream_watch.watch()
    except Exception as e:  # noqa: BLE001 -- a watch hiccup must never stall polling
        print(f"[mini_control] appstream watch error: {type(e).__name__}: {str(e)[:160]}")


def _maybe_reconcile_schedules() -> None:
    """Once/day from the always-on poller: re-bootstrap every timed LaunchAgent's
    schedule so launchd can never hold a stale one. Per-date marker (written FIRST
    so a slow/failed run can't loop every 2 min); the 2:45 calendar guard is the
    backup if this ever misses. Best-effort — never raises into the poll loop."""
    now = dt.datetime.now()
    if now.hour not in _RECONCILE_HOURS:
        return
    marker_dir = REPO_ROOT / "output" / "day_state"
    marker = marker_dir / f".schedule_reconciled_{now.date().isoformat()}"
    if marker.exists():
        return
    marker_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(now.isoformat())
    print(f"[mini_control] daily schedule reconcile (drift-immune anchor) @ {now.isoformat()}")
    try:
        r = subprocess.run(
            [sys.executable, "-m", "automations.day_orchestrator.schedule_guard"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=600)
        print(f"[mini_control]   reconcile exit {r.returncode}: {(r.stdout or '')[-400:]}")
    except Exception as e:  # noqa: BLE001 — a reconcile hiccup must not stall polling
        print(f"[mini_control]   reconcile error: {type(e).__name__}: {str(e)[:160]}")


# Every 10 min the READ lane says "this runner's queue is alive" and, on the box
# that watches a peer, checks that peer (silent_job_watch: mini_control_<slug>,
# watch_peers). Read lane only: main is serial and a long rerun would look like
# a dead queue. 2026-10-19: Lucy 1 stopped polling at ~08:40 and nobody knew.
_PULSE_EVERY_S = 600
# This box's own queue as the last poll read it (stall_watch's queue check).
_LAST_ROWS = None
_last_pulse = 0.0


def _orchestrator_has_child(pid: int) -> bool | None:
    """Does the orchestrator have a child process (= a report running now)?
    None when we can't tell (no pgrep, e.g. Windows) — routing reads busy."""
    try:
        r = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True,
                           text=True, timeout=10)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode == 0:
        return True
    return False if r.returncode == 1 else None


def _batch_running() -> bool | None:
    """True while this machine's 4am batch is actually BUSY, False when it isn't,
    None when we can't tell. Checks yesterday too: a batch resumed after
    midnight still holds the previous day's lock.

    Holding the day lock is not enough on its own (2026-10-23): Lucy 3 keeps it
    until its 2:45pm screenshot slot, so it read busy all day. While the lock
    is held, routing.batch_busy decides from the day_state file — busy if a
    report is running now, waiting on anything but the clock, or due within
    30 min; free if everything left is parked behind a later start time."""
    try:
        from automations.day_orchestrator import state as _state
        today = dt.date.today()
        for d in (today, today - dt.timedelta(days=1)):
            lp = _state._lock_path(d.isoformat())
            if not lp.exists():
                continue
            pid = int((lp.read_text().strip() or "0"))
            if not (pid and _state._pid_alive(pid)):
                continue
            try:
                raw = json.loads(_state._state_path(d.isoformat()).read_text())
                reports = raw.get("reports") or {}
            except Exception:  # noqa: BLE001 — no readable state: busy
                return True
            return routing.batch_busy(reports, dt.datetime.now(),
                                      _orchestrator_has_child(pid))
        return False
    except Exception:  # noqa: BLE001 — unknown, and routing treats it as busy
        return None


def _maybe_pulse(mach: str) -> None:
    """Best-effort and never raises — a heartbeat must not stall polling."""
    global _last_pulse
    now = time.monotonic()
    if _last_pulse and now - _last_pulse < _PULSE_EVERY_S:
        return
    _last_pulse = now
    try:
        from automations.shared import silent_job_watch as _sjw
        # The note tells routing.py whether this box's 4am batch is still
        # going, so a hand-queued rerun never spills onto a mid-batch Lucy.
        _sjw.beat(_sjw.job_id_for_machine("mini_control", mach),
                  note=routing.batch_note(_batch_running()))
        _sjw.watch_peers(mach)
        # Alive but stuck: ownerville held too long, or this box's queue not
        # moving (2026-10-30, Lucy 3 skipped Raf's knocks for ~an hour).
        from automations.day_orchestrator import stall_watch as _stall
        _stall.check(mach, rows=_LAST_ROWS)
    except Exception as e:  # noqa: BLE001
        print(f"[mini_control] pulse error (continuing): {type(e).__name__}: {str(e)[:160]}")


def _drain_text_outbox(*, dry_run: bool, sandbox: bool, lane: str) -> None:
    """Send whatever the capture jobs dropped in the local text outbox. The
    TEXT lane's job (it never waits on a report); main does it only while the
    text lane is down on this box. Never in dry-run/sandbox, never on the read
    lane. text_outbox.drain takes a lock, so two drainers never overlap. Never
    raises: a text problem must not stop the queue."""
    if dry_run or sandbox:
        return
    if lane == LANE_READ or (lane == LANE_MAIN and _text_lane_live()):
        return
    try:
        from automations.day_orchestrator import text_outbox as tob
        if not tob.pending():
            return
        sent, left = tob.drain(_action_text_dispositions,
                               log=lambda m: print(m, flush=True))
        print(f"[mini_control] text outbox: {sent} sent, {left} still pending",
              flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[mini_control] text outbox error (continuing): "
              f"{type(e).__name__}: {str(e)[:160]}", flush=True)


#: Least seconds between two reads of the queue SHEET, per lane. The launchd
#: plists wake read every 20s and text every 30s; reading the sheet that often
#: on 4 Lucys is most of the 60 reads/min the shared Google login gets (see
#: _WS_CACHE). Read-lane answers now take up to 45s, queued text actions up to
#: 60s; the local text outbox still drains on every wake. Main keeps its 120s.
_SHEET_POLL_MIN_S = {LANE_READ: 45, LANE_TEXT: 60}


def poll_loop(interval_s: int = 120, *, dry_run: bool = False, sandbox: bool = False,
              machine: str | None = None, lane: str = LANE_MAIN) -> None:
    mach = _machine_profile(machine)
    tab = SANDBOX_TAB if sandbox else _control_tab_for(mach)
    print(f"[mini_control] poll loop every {interval_s}s on {tab!r} "
          f"(machine {mach!r}, lane {lane!r})"
          + (" [DRY-RUN]" if dry_run else ""))
    startup_head = _git_head()
    if lane == LANE_TEXT and not (dry_run or sandbox):
        _start_text_lane_heartbeat()
    sheet_gap = _SHEET_POLL_MIN_S.get(lane, 0)
    last_poll = None
    last_legacy = None
    force_poll = False
    while True:
        # Self-reload: if `lucy update` advanced the repo, re-exec with the FRESH
        # code at this safe boundary (between polls, nothing in flight) so a
        # mini_control change (a new action, a parsing fix) deploys with no manual
        # poller restart. Guarded so a git hiccup (None) never triggers a spurious
        # reload; os.execv keeps the same PID so launchd KeepAlive is untouched.
        head = _git_head()
        if head and startup_head and head != startup_head:
            print(f"[mini_control] repo advanced {startup_head[:7]}->{head[:7]} — "
                  f"reloading poller with fresh code")
            argv = [sys.executable, "-u", "-m",
                    "automations.day_orchestrator.mini_control",
                    "--loop", "--interval", str(interval_s),
                    "--lane", lane]
            if sandbox:
                argv.append("--sandbox")
            if dry_run:
                argv.append("--dry-run")
            os.execv(sys.executable, argv)
        # Texts first: the local outbox never waits on the sheet (see
        # text_outbox.py). Drained again after the poll so a slow sheet costs
        # a text at most one poll_once, never a loop.
        _drain_text_outbox(dry_run=dry_run, sandbox=sandbox, lane=lane)
        # The loop still wakes every interval_s (the text outbox is local and
        # free); the SHEET is read at most every _SHEET_POLL_MIN_S for the lane.
        if (force_poll or last_poll is None
                or time.monotonic() - last_poll >= sheet_gap):
            force_poll = False
            last_poll = time.monotonic()
            try:
                poll_once(dry_run=dry_run, sandbox=sandbox, machine=mach, lane=lane)
            except Exception as e:
                _WS_CACHE.clear()     # a renamed/re-made tab: open fresh next time
                _BOOK_CACHE.clear()
                print(f"[mini_control] poll error (continuing): {type(e).__name__}: {str(e)[:160]}")
            # The OLD tab in AUTOMATION MASTER, for rows from code that predates
            # the per-Lucy workbooks (a laptop not yet updated, the onboarding
            # app's queue_enqueue). Slow on purpose: that workbook is the one
            # that froze the fleet.
            if (not sandbox and control_books.book_for(mach)
                    and (last_legacy is None
                         or time.monotonic() - last_legacy >= LEGACY_POLL_S)):
                last_legacy = time.monotonic()
                try:
                    if _legacy_has_work(mach, lane):
                        poll_once(dry_run=dry_run, sandbox=sandbox, machine=mach,
                                  lane=lane, legacy=True)
                except Exception as e:  # noqa: BLE001
                    print(f"[mini_control] old-tab poll error (continuing): "
                          f"{type(e).__name__}: {str(e)[:160]}")
            _drain_text_outbox(dry_run=dry_run, sandbox=sandbox, lane=lane)
        # Drift-immune daily schedule reconcile (no-op except the first poll in the
        # 1-2am window). Kept OUT of the try above so its own guard applies, but it
        # never raises anyway.
        # MAIN LANE ONLY: both of these are explicitly once-per-machine (the
        # AppStream watch's own docstring says a second caller doubles every
        # ping), and the read lane is a second process on the same machine.
        if not (dry_run or sandbox) and lane == LANE_MAIN:
            _maybe_reconcile_schedules()
            _maybe_appstream_watch(mach)
        if not (dry_run or sandbox) and lane == LANE_READ:
            _maybe_pulse(mach)
        global _REPOLL_NOW
        if _REPOLL_NOW:
            _REPOLL_NOW = False
            force_poll = True
            continue      # plumbing is waiting — straight to the next poll
        time.sleep(interval_s)


def print_status(n: int = 10, *, sandbox: bool = False, machine: str | None = None) -> None:
    """Print the last N queue rows + their results to the terminal, so you can
    check what the mini did WITHOUT opening the Sheet. Newest row last (right
    above your prompt)."""
    ws = None
    if not sandbox:
        state, ws = _own_queue(_machine_profile(machine))
        if state == "idle":
            print("{} isn't set up yet — nothing has ever run there.".format(
                control_books.name_for(machine)))
            return
    if ws is None:
        ws = _open(sandbox, machine, legacy=True)
    rows = ws.get_all_records()
    if not rows:
        print("(no commands on the Mini Control queue yet)")
        return
    recent = rows[-n:]
    icons = {"done": "✓", "failed": "✗", "running": "…", "queued": "•",
             "canceled": "⊘"}
    print(f"Last {len(recent)} Mini Control command(s) — newest last:\n")
    for row in recent:
        status = str(row.get("Status", "")).strip()
        icon = icons.get(status.lower(), "?")
        action = str(row.get("Action", "")).strip()
        args = str(row.get("Args", "")).strip()
        # A secret-carrying row is redacted by the poller once it runs, but a
        # still-QUEUED one holds the live password — never print it here.
        if action in SECRET_ACTIONS:
            args = "<redacted>"
        by = str(row.get("By", "")).strip()
        result = str(row.get("Result", "")).strip()
        # Render in the READER's clock. A row queued from another timezone is
        # stored with its own offset, and printing that raw is what made a
        # healthy queue look wedged on 2026-08-27 (a queued row dated 11:35 at
        # 10:15). Unparseable / pre-offset rows print exactly as before.
        when_raw = (str(row.get("Finished At", "")).strip()
                    or str(row.get("Queued At", "")).strip())
        when_at = _parse_ts(when_raw)
        when = when_at.strftime("%Y-%m-%dT%H:%M:%S") if when_at else when_raw
        head = f"{icon} {status.lower():<7} {action} {args}".rstrip()
        if by:
            head += f"  (by {by})"
        print(head)
        if result:
            print(f"      {result}")
        if when:
            print(f"      {when}")
    print()


def print_help() -> None:
    """Friendly terminal cheat-sheet: the actions + the live report list, so the
    name in the daily email maps straight to the `lucy rerun <id>` to type."""
    print(
        "lucy — control the Mac mini from your terminal.\n\n"
        "  lucy ping                 is the mini awake?  (look for 'pong')\n"
        "  lucy status               show the last 10 commands + their results\n"
        "  lucy status 25            show the last 25\n"
        "  lucy rerun <report_id>    re-run a report that failed in the daily email\n"
        "  lucy logtail <name>       show the tail of a mini log in output/logs\n"
        '  lucy probe_knocks "<office>" [date] [campaign=<id|none>]\n'
        "                            READ-ONLY: what a knocks scrape returns for\n"
        "                            one office on one day (no Sheet, no Slack).\n"
        '                            Use "master" as the office for Raf (he cannot\n'
        "                            be impersonated). campaign=none skips the\n"
        "                            TeleMapper pin, to test whether the pin is\n"
        "                            what is blanking an office.\n"
        '  lucy harvest_zones [--only <captain>] [--icd "<name>"]\n'
        "                            READ-ONLY: read each captainship ICD's\n"
        "                            address in ownerville and print the timezone\n"
        "                            it implies (no Sheet, no Slack, no mail).\n"
        "                            Feeds the 9 PM-local knock email. ~45 min on\n"
        "                            LUCY 3 — it holds that machine's ownerville\n"
        "                            session, so keep it clear of knocks_intraday's\n"
        "                            5:15 PM and 9 PM slots.\n"
        '  lucy campaign_scan ["<office>"] [limit=N] [force]\n'
        "                            READ-ONLY: which offices run more than one\n"
        "                            campaign, i.e. who CANNOT be enrolled for\n"
        "                            daily dispositions yet (no Sheet, no Slack).\n"
        "                            The full ~90-office run takes 30-45 min and\n"
        "                            refuses to start inside the selling window;\n"
        "                            `force` overrides that on purpose.\n"
        "  lucy update               git pull the latest code onto the mini\n"
        "  lucy git_status           branch, HEAD, and what's blocking a pull\n"
        "  lucy git_diff [path]      what this machine's uncommitted edits SAY\n"
        "  lucy git_stash            park uncommitted edits so update can run\n"
        "  lucy cherry_pick <sha>    take ONE already-pushed commit onto this\n"
        "                            machine without pulling everything else\n"
        "                            (the commit must be on origin/main first)\n"
        "  lucy icd_board <office>   post ONE office's knocks board now,\n"
        "                            outside its field hours (Lucy 3 only --\n"
        "                            it holds Lucy's Slack token). Still\n"
        "                            refuses a stale relay.\n"
        "  lucy purge_login_test_profile\n"
        "                            delete the leftover .ov_login_test profile\n"
        "  lucy restart_holder       restart the session keep-alive\n"
        "  lucy diag                 machine health: sleep, agents, session, disk\n"
        "  lucy peer_probe \"Lucy 1\" [wake]\n"
        "                            from ANOTHER Lucy: is that machine asleep,\n"
        "                            off, or up? `wake` sends a network wake-up\n"
        "  lucy restart \"Lucy 4\"      a Lucy is frozen: a HEALTHY Lucy restarts its\n"
        "                            queue over the office network. Works from\n"
        "                            anywhere. Add `reboot` to restart the whole\n"
        "                            Mac, or `status` to just look\n"
        "  lucy peer_keys_sync       (all Lucys) swap the keys `restart` uses --\n"
        "                            twice the first time, again for a new Lucy\n"
        "  lucy set_sleep 1|0        prevent (1) / allow (0) sleep (needs NOPASSWD pmset)\n"
        "  lucy reseed_appstream    mint a fresh AppStream session (unattended)\n"
        "  lucy watch_test           send a test of the 6pm session-expiry Slack ping\n"
        '  lucy incident_resolve <key> ["note"]\n'
        "                            close an incident thread in #claudecorrections\n"
        "                            (the key is in its '_incident · … · open …_' line)\n"
        '  lucy incident_waiting <key> ["note"]\n'
        "                            purple circle on a post — still open, but\n"
        "                            waiting on its source (Tableau), not a person\n"
        "  lucy incident_unmark <key>\n"
        "                            take the :pending: mark back OFF a post —\n"
        "                            nobody is on it (leaves the incident open)\n"
        "  lucy help                 show this\n\n"
        "After any command, run 'lucy status' to see if it worked (done / failed).\n"
    )
    try:
        from automations.day_orchestrator import registry
        reports = list(registry.load_config().reports.items())
    except Exception as e:  # noqa: BLE001
        print(f"(couldn't load the report list: {e})")
        return
    print("Re-run a report — match the name in the email to the id:\n")
    width = max((len(rid) for rid, _ in reports), default=12)
    for rid, r in reports:
        name = getattr(r, "display_name", "") or rid
        print(f"  lucy rerun {rid:<{width}}   {name}")
    print()


# Reserved control flags — they steer mini_control ITSELF (which tab, who queued,
# sandbox), never a report's own args. --enqueue uses argparse.REMAINDER so report
# flags (--dry-run/--only/--week) pass through VERBATIM; the downside of REMAINDER
# is it also swallows these control flags when they TRAIL the action — e.g.
# `lucy rerun X --machine "Lucy 2"` (the lucy fn appends the user's words after
# --enqueue), which would silently queue to Lucy 1 instead of Lucy 2. So hoist any
# control flags to the FRONT before parsing, wherever the user put them, while
# everything else stays in the REMAINDER for the report.
_VALUE_CONTROL_FLAGS = ("--machine", "--by")   # take a value
_BOOL_CONTROL_FLAGS = ("--sandbox", "--skip-if-waiting")   # bare toggles


def _hoist_control_flags(argv: List[str]) -> List[str]:
    hoisted: List[str] = []
    rest: List[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _VALUE_CONTROL_FLAGS and i + 1 < len(argv):
            hoisted += [tok, argv[i + 1]]
            i += 2
            continue
        if any(tok.startswith(f + "=") for f in _VALUE_CONTROL_FLAGS):
            hoisted.append(tok)
            i += 1
            continue
        if tok in _BOOL_CONTROL_FLAGS:
            hoisted.append(tok)
            i += 1
            continue
        rest.append(tok)
        i += 1
    return hoisted + rest


def _last_answer(machine: str) -> dt.datetime | None:
    """When `machine`'s queue last FINISHED a row -- proof its poller is alive.
    None = unknown (unreadable or empty), not 'dead'."""
    try:
        state, ws = _own_queue(machine)
        if state == "idle":
            return None               # not set up: never ran a row anywhere
        if ws is None:
            ws = _open(False, machine, legacy=True)
        vals = ws.get_all_values()[-60:]
    except Exception:  # noqa: BLE001
        return None
    seen = [_parse_ts(r[6]) for r in vals if len(r) > 6 and str(r[6]).strip()]
    seen = [t for t in seen if t is not None]
    return max(seen) if seen else None


def _enqueue_restart(words: list, *, by: str, machine: str | None) -> int:
    """`lucy restart "Lucy 4" [kick|reboot|status]` -- queue a peer_rescue on a
    Lucy whose queue is answering, because the frozen one can't read its own.
    `--machine` picks the rescuer by hand."""
    from automations.day_orchestrator import peer_rescue as PR
    from automations.shared import fleet
    target, verb = PR.parse_request(" ".join(words))
    if not target:
        print('usage: lucy restart "Lucy 4" [reboot|status]  (one of: %s)'
              % ", ".join(fleet.RUNNERS))
        return 2
    if machine:
        rescuer = PR.canon(machine)
    else:
        seen = {m: _last_answer(m) for m in fleet.RUNNERS if m != target}
        rescuer = PR.pick_rescuer(target, seen)
    if not rescuer or rescuer == target:
        print("%s can't restart itself -- name another Lucy with --machine" % target)
        return 2
    enqueue("peer_rescue", shlex.join([target, verb]), by=by, machine=rescuer)
    print('[mini_control] %s will %s %s. See the result: lucy --machine "%s" '
          "--status 3" % (rescuer, {"kick": "restart the queue on",
                                    "reboot": "REBOOT", "status": "look at"}[verb],
                          target, rescuer))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mini remote-control command queue")
    ap.add_argument("--loop", action="store_true", help="poll forever (run on the mini)")
    ap.add_argument("--once", action="store_true", help="poll once and exit")
    ap.add_argument("--enqueue", nargs=argparse.REMAINDER, metavar="ACTION",
                    help="queue an action + its args, e.g. --enqueue rerun "
                         "daily_focus. REMAINDER: everything after --enqueue is "
                         "captured VERBATIM, so report flags (--dry-run, --only, "
                         "--week) pass through to the report instead of being "
                         "eaten by mini_control's own --dry-run/--sandbox. Control "
                         "flags (--machine/--by/--sandbox) are hoisted out first, "
                         "so they still route correctly even after the action.")
    ap.add_argument("--by", default="",
                    help="who queued this — the audit-log 'By' column (or set "
                         "MINI_BY in the shell). Default: whoever this machine "
                         "is -- its account's first name, Lucy on a Lucy.")
    ap.add_argument("--actions", action="store_true",
                    help="print the cheat-sheet + the live report list and exit")
    ap.add_argument("--status", nargs="?", type=int, const=10, metavar="N",
                    help="print the last N queue rows + their results and exit "
                         "(default 10) — check outcomes without the Sheet")
    ap.add_argument("--interval", type=int, default=120, help="loop interval seconds")
    ap.add_argument("--lane", default=LANE_MAIN, choices=list(LANES),
                    help="which part of the queue this process runs. 'main' "
                         "(default) = reruns + plumbing; 'read' = the read-only "
                         "actions (logtail, git_status, …); 'text' = the iMessage "
                         "sends + the local text outbox. Each runs in its own "
                         "launchd job so neither a log read nor a text ever "
                         "waits on a report.")
    ap.add_argument("--dry-run", action="store_true", help="poll but execute nothing")
    ap.add_argument("--sandbox", action="store_true", help="use the TEST tab")
    ap.add_argument("--skip-if-waiting", action="store_true",
                    help="don't queue if the same job is already queued/running")
    ap.add_argument("--machine", default=None,
                    help="target machine profile, e.g. 'Lucy 2'. Enqueue side: "
                         "which runner's tab to queue to (default 'Lucy 1'). Loop "
                         "side: normally omitted — reads the .machine-profile marker.")
    raw = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(_hoist_control_flags(raw))

    if a.actions:
        print_help()
        return 0
    if a.status is not None:
        print_status(a.status, sandbox=a.sandbox, machine=a.machine)
        return 0
    if a.enqueue:
        # shlex.join (paired with _action_rerun's shlex.split) so a quoted
        # multi-word arg survives the Sheet round-trip, e.g.
        # `lucy rerun opt_phase --only "Marcellus Butler"` stays ONE token.
        # `update` goes to EVERY Lucy unless one is named (Megan 2026-09-21:
        # a fix pushed to three boxes left Lucy 4 on old code). The roster is
        # fleet.RUNNERS, so a Lucy 5 added there is included with no edit here.
        # `--machine all` works for it too.
        if a.enqueue[0] == "restart":
            return _enqueue_restart(a.enqueue[1:], by=a.by, machine=a.machine)
        targets = [a.machine]
        if (a.enqueue[0] in ("update", "peer_keys_sync")
                and (a.machine or "").lower() in ("", "all")):
            from automations.shared import fleet
            targets = list(fleet.RUNNERS)
        for m in targets:
            extra = {"skip_if_waiting": True} if a.skip_if_waiting else {}
            enqueue(a.enqueue[0], shlex.join(a.enqueue[1:]), by=a.by,
                    sandbox=a.sandbox, machine=m, **extra)
        return 0
    if a.loop:
        poll_loop(a.interval, dry_run=a.dry_run, sandbox=a.sandbox,
                  machine=a.machine, lane=a.lane)
        return 0
    n = poll_once(dry_run=a.dry_run, sandbox=a.sandbox, machine=a.machine,
                  lane=a.lane)           # default: one pass
    print(f"[mini_control] acted on {n} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
