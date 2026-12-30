"""Alphalete Sales Board -- SaraPlus sweep, every 5 minutes of the selling day.

    python -m automations.alphalete_sales_board.run                # PREVIEW
    python -m automations.alphalete_sales_board.run --apply        # write board
    python -m automations.alphalete_sales_board.run --apply --send # + notify
    python -m automations.alphalete_sales_board.run --date 2026-08-25 --force
    python -m automations.alphalete_sales_board.run --catch-up             # preview yesterday's top-up too
    python -m automations.alphalete_sales_board.run --refresh --apply      # the 2am pass: yesterday only

ONE SWEEP: log into SaraPlus, read the day's three ReportingHub grids, work out
each rep's Int / Int Up / DTV / NL, write TODAY's block on this week's Sales
Board tab, and announce whatever went up since the last sweep.

WHY IT RUNS ON LUCY 1 (Megan 2026-08-26). Lucy 1 is the busiest runner -- ~130
reports in the 4am batch -- and on load alone this belongs on Lucy 3, which is
nearly idle after 8:30am. It is here because of the TEXTS: the two chats live in
Lucy 1's Messages (alphaletereporting@, the account owner_chat_texts already
sends the owner trackers from) and Lucy 3's chat.db has no Alphalete groups at
all. Splitting the sweep -- scrape on Lucy 3, text from Lucy 1 -- would trade a
quiet box for a cross-machine handoff of state that is re-read every five
minutes, which is the shape of dependency this repo has been burned by before.

SO THE LOAD IS FENCED INSTEAD, four ways:
  1. its OWN Chrome profile (automations/uploaded/.saraplus_profile), so it can
     never collide with the Tableau/ownerville `.browser_profile` the 4am batch
     holds, and chrome_guard protects it like the others;
  2. HEADLESS, and SaraPlus is plain old ASP.NET -- no real-Chrome channel, no
     bot-detection dance, so a sweep is a short-lived process, not a session;
  3. it does not start until 07:00, after the batch's browser-heavy wave. This
     costs nothing: SaraPlus is CUMULATIVE within a day, so the first sweep
     reads the whole morning at once;
  4. a pid lock, so a slow sweep is skipped rather than stacked -- 150 runs a
     day is exactly where an overlapping-run bug turns into 300.

WHAT IT WILL NOT DO: write any day but today, blank a number, overwrite a
roll-call letter, or touch Apps / Roll Call. See fill.py.

THE HUB PILL IS PUBLISHED ONCE A DAY, on the first sweep that succeeds -- a
green pill 150 times over would say nothing. Failures are counted instead: one
alert after FAIL_STREAK consecutive failures, then a cooldown, because a
SaraPlus outage at 9am must not post 150 incidents by lunch.
[[feedback_launchd_reports_must_publish]]

Python 3.9-safe (Lucy runtime). Cross-platform: no Mac-only calls except the
iMessage leg, which is skipped when --send is off.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.alphalete_sales_board import (aliases, apply_replies,
                                               calc, config as C, fill)
from automations.alphalete_sales_board import notify as N
from automations.alphalete_sales_board import sara, state as S
from automations.alphalete_sales_board import times_of_sales as TOS
from automations.shared import saraplus as _sp
from automations.rep_sales_fill import board as B
from automations.shared import name_case

HUB_CARD_ID = "alphalete-sales-board"
HUB_CARD_NAME = "Sales Text Updates"
TIMES_CARD_ID = "times-of-sales"
TIMES_CARD_NAME = "Times of Sales"
FAIL_STREAK = 3                     # ~15 minutes of failures before we speak
ALERT_COOLDOWN_HOURS = 2
CORRECTIONS_CHANNEL = "C0BK5PRG259"  # #claudecorrections-and-requests
INCIDENT_KEY = "alphalete_sales_board"   # incident_thread key = the report id
FAIL_PATH = Path.home() / ".config" / "recruiting-report" / "alphalete_sales_board_fails.json"


def _log(msg: str = "") -> None:
    print(msg, flush=True)


# --- singleton lock ---------------------------------------------------------
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


class Lock:
    """Skip this sweep if the last one is still going. A sweep that waited
    would just queue behind the next tick; there is another one in 5 minutes."""

    def __init__(self, path: Path = None):
        self.path = path or C.LOCK_PATH
        self.held = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                pid = int(self.path.read_text().strip() or 0)
            except (ValueError, OSError):
                pid = 0
            if pid and _pid_alive(pid):
                return self
            self.path.unlink(missing_ok=True)
        self.path.write_text(str(os.getpid()))
        self.held = True
        return self

    def __exit__(self, *exc):
        if self.held:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


# --- failure streak ---------------------------------------------------------
def _fails() -> Dict:
    try:
        return json.loads(FAIL_PATH.read_text())
    except (OSError, ValueError):
        return {}


# Who gets woken when SaraPlus wants a new password. Megan 2026-09-12:
# "it should alert eve and I". Both, because either of them can go and set it
# and the board is dark until one does.
MEGAN = "U04G5HJBGFN"          # Megan Hidalgo
EVE = "U088E2KJEV8"            # Evelyn Sobrino
CORRECTIONS = "C0BK5PRG259"    # #claudecorrections-and-requests
_PW_ALERT_PATH = FAIL_PATH.with_name("alphalete_sales_board_pw_alert.txt")
PW_ALERT_COOLDOWN_H = 6.0


def _pw_alert_recent() -> bool:
    """One ping per 6h. The sweep runs every 5 minutes, so without this a
    password SaraPlus wants is 130 identical @-mentions a day."""
    try:
        last = dt.datetime.fromisoformat(_PW_ALERT_PATH.read_text().strip())
    except (OSError, ValueError):
        return False
    return (dt.datetime.now() - last).total_seconds() / 3600.0 < PW_ALERT_COOLDOWN_H


def _alert_password_reset(detail: str, *, dry_run: bool) -> None:
    """@-mention Megan and Eve in #claudecorrections. Never raises: an alert
    that crashes the sweep is worse than no alert."""
    msg = ("<@%s> <@%s> :key: *SaraPlus wants a new password* — Sales Text "
           "Updates is stopped until somebody sets one, and the board and the "
           "chats get nothing meanwhile.\n\nThis is the every-few-weeks "
           "SaraPlus reset, not a bug: a brand-new browser profile hit the "
           "same Change Password page, which rules out the usual stuck-profile "
           "cause.\n\n*To fix:* sign in at https://ui.saraplus.com as "
           "`alphaletemarketing@gmail.com`, set a new password — 8-15 "
           "characters, 1 upper, 1 lower, 1 number, not any of the last 5, and "
           "no run of 3+ characters from the old one — then store it:\n"
           "```ssh -t alphalete@alphaletes-mac-mini.local 'cd ~/recruiting-report "
           "&& PYTHONPATH=. .venv/bin/python -m "
           "automations.alphalete_sales_board.set_credentials "
           "--email alphaletemarketing@gmail.com'```\n"
           "The sweep picks it up on the next 5-minute tick by itself."
           % (MEGAN, EVE))
    if dry_run:
        _log("[pw-alert] would post to #claudecorrections:\n%s" % msg)
        return
    if _pw_alert_recent():
        _log("[pw-alert] already pinged inside the %gh cooldown" % PW_ALERT_COOLDOWN_H)
        return
    try:
        from automations.shared import slack_metrics_post as smp
        smp._client().chat_postMessage(channel=CORRECTIONS, text=msg)
        _PW_ALERT_PATH.parent.mkdir(parents=True, exist_ok=True)
        _PW_ALERT_PATH.write_text(dt.datetime.now().isoformat())
        _log("[pw-alert] pinged Megan + Eve in #claudecorrections")
    except Exception as e:  # noqa: BLE001 — an alert must never crash the sweep
        _log("[pw-alert] could not post: %s: %s" % (type(e).__name__, str(e)[:200]))


def _record_failure(err: str, *, dry_run: bool) -> None:
    """Count it, and speak once the streak says this is not a blip."""
    data = _fails()
    data["streak"] = int(data.get("streak", 0)) + 1
    data["last_error"] = err[:400]
    data["last_at"] = dt.datetime.now().isoformat(timespec="seconds")
    streak = data["streak"]
    _log("failure #%d: %s" % (streak, err[:200]))

    should_alert = streak >= FAIL_STREAK
    last_alert = data.get("alerted_at")
    if should_alert and last_alert:
        try:
            age = (dt.datetime.now()
                   - dt.datetime.fromisoformat(last_alert)).total_seconds() / 3600.0
            if age < ALERT_COOLDOWN_HOURS:
                should_alert = False
        except ValueError:
            pass

    if should_alert and not dry_run:
        # Through incident_thread, NOT a bare chat_postMessage. The first
        # version posted the alert directly, which meant it could never be
        # closed: the ✅ is put on by the code when the report next runs clean,
        # and only a post the machinery OPENED can be found again. The 20:00
        # alert on the first night live sat open with its cause already fixed.
        # [[project_corrections_slack_channel]]
        try:
            from automations.shared import incident_thread
            incident_thread.open_or_followup(
                key=INCIDENT_KEY,
                title="%s has failed %d passes in a row" % (HUB_CARD_NAME, streak),
                body=["The board is not updating and the chats are getting "
                      "nothing."],
                details=["```", err[:1500], "```"],
                followup=["Re-run once the cause is clear: "
                          "`lucy rerun alphalete_sales_board --apply --send`"],
                label=HUB_CARD_NAME)
            data["alerted_at"] = dt.datetime.now().isoformat(timespec="seconds")
        except Exception as e:  # noqa: BLE001 — an alert must never crash the sweep
            _log("alert failed: %s: %s" % (type(e).__name__, str(e)[:120]))

    _write_fails(data)


def _write_fails(data: Dict) -> None:
    try:
        FAIL_PATH.parent.mkdir(parents=True, exist_ok=True)
        FAIL_PATH.write_text(json.dumps(data, indent=1))
    except OSError:
        pass


def _clear_failures() -> None:
    data = _fails()
    if data.get("streak"):
        _log("recovered after %d failed pass(es)" % data["streak"])
    # Free when nothing is open (a local index read, no Slack call), so it is
    # safe on every clean sweep -- which is what puts the ✅ on the alert
    # instead of leaving it open with the cause long fixed.
    try:
        from automations.shared import incident_thread
        incident_thread.resolve_if_open(
            INCIDENT_KEY, what="*%s*" % HUB_CARD_NAME,
            detail="The sweep ran clean: the board is filling and the chats "
                   "are getting the standings again.")
    except Exception as e:  # noqa: BLE001 — closing must never break the run
        _log("couldn't close the incident: %s: %s" % (type(e).__name__, str(e)[:120]))
    _write_fails({"streak": 0, "recovered_at": dt.datetime.now().isoformat(timespec="seconds")})


# --- week to date -----------------------------------------------------------
def week_to_date(grid, upto: dt.date) -> int:
    """Org total Mon..`upto` off the board itself -- Int + Int Up + DTV + NL,
    the board's own 'Total Units'. Read from the sheet rather than accumulated
    locally so a hand correction is reflected."""
    blocks = B.day_blocks(grid)
    last = B.last_rep_row(grid)
    days = [(upto - dt.timedelta(days=upto.weekday() - i)).strftime("%A")
            for i in range(upto.weekday() + 1)]
    total = 0
    for day_name in days:
        cols = blocks.get(day_name) or {}
        # Upgrades INCLUDED, because the board's own week rows count them:
        # 'WE 6/2 - 6/8' reads Total Units 213 against INT 128 + INT UP 42 +
        # DTV 8 + NL 36. Leaving them out made the goal line disagree with the
        # TOTALS line directly above it (2026-08-26).
        for metric in ("Int", "Int Up", "DTV", "NL"):
            col = cols.get(metric)
            if not col:
                continue
            for r in range(B.SUB_ROW + 1, last + 1):
                v = B.cell(grid, r, col).strip()
                if v.isdigit():
                    total += int(v)
    return total


# --- one sweep --------------------------------------------------------------
def _sandbox_recorrida(live_ws, live_grid, live_updates, sbx_ws, sbx_grid,
                       sbx_updates, *, applied: bool) -> None:
    """Log what still separates the two tabs once the mirror has run.

    ONE LINE unless something differs. This is inside a job that runs every five
    minutes; a checklist printed 150 times a day is a checklist nobody reads. The
    terminations are the exception -- they are always named when the two tabs
    disagree about one, because that is the step Eve has to do by hand and the
    log is where she sees it is pending.

    Never raises: a comparison is not worth failing a sweep over.
    """
    try:
        from automations.alphalete_sales_board import sandbox_parity as SP
        if live_grid is None:
            return
        monday = SP.week_monday(live_ws.title)
        if monday is None:
            _log("recorrida sandbox: %r no dice qué semana es -- salteada"
                 % live_ws.title)
            return
        lg = SP.patched(live_grid, live_updates) if applied else live_grid
        sg = SP.patched(sbx_grid, sbx_updates) if applied else sbx_grid
        for line in SP.summary_lines(lg, live_ws.title, sg, sbx_ws.title, monday):
            _log(line)
    except Exception as e:  # noqa: BLE001 -- a check must not fail the sweep
        _log("recorrida sandbox skipped: %s: %s" % (type(e).__name__, str(e)[:200]))


def _mirror_to_sandbox(day: dt.date, agents, alias_map, live_ws,
                       *, apply_writes: bool,
                       live_grid=None, live_updates=None) -> None:
    """Put the same day's sales on the '<tab> SANDBOX' twin, if there is one.

    Eve, 2026-09-09: the Talk-To columns are being judged on the sandbox, and a
    sandbox that has yesterday's sales while the live tab has today's cannot be
    compared with anything.

    IT IS PLANNED AGAINST THE TWIN'S OWN GRID, not copied cell for cell. The two
    tabs are sorted differently -- the same rep sits on different rows -- so the
    live tab's A1 ranges would land on the wrong people. Names, matching and
    plan all run again over the twin; only the SaraPlus scrape is shared, which
    is the expensive part.

    AND IT CAN NEVER COST THE LIVE WRITE. No texts, no Slack, no roster append
    (`missing` is dropped on purpose: adding a rep is a decision, and it belongs
    to the real board). Anything it raises is caught and logged -- a mirror for
    evaluation must not fail a job that runs 150 times a day.

    THEN IT WALKS THE TWO TABS (`sandbox_parity`) and logs what still differs.
    Mirroring the sales is only half of "the two tabs are the same": the other
    half is the roll-call letters and the 'T' marks, which a PERSON types and
    this must never write. Eve, 2026-09-11: *"esos se cargan a mano, no lo haces
    vos, por eso te pido que lo pongas como paso a chequear"*. So the walk-through
    lists them; she loads them. Both grids are patched with the updates we just
    sent so the check reads the tabs as they are now, not as they were before
    the write. Read-only, in memory, no extra API call.
    """
    try:
        ws = fill.sandbox_twin(live_ws)
        if ws is None:
            return
        grid = ws.get_all_values()
        rows, _notes, _missing = calc.calculate(
            agents, fill.board_names(grid), alias_map)
        updates, _plan_notes = fill.plan(grid, day, rows)
        if apply_writes and updates:
            _log("sandbox %r: wrote %d cell(s)"
                 % (ws.title, fill.apply(ws, updates)))
        else:
            _log("sandbox %r: %d cell(s) would change (preview)"
                 % (ws.title, len(updates)))
        _sandbox_recorrida(live_ws, live_grid, live_updates, ws, grid, updates,
                           applied=apply_writes)
    except Exception as e:  # noqa: BLE001 -- never let the twin fail the sweep
        _log("sandbox mirror skipped: %s: %s" % (type(e).__name__, str(e)[:200]))


def sweep(day: dt.date, *, apply_writes: bool, send: bool,
          headless: bool = True, times_label: Optional[str] = None) -> int:
    scraped = sara.scrape(day, headless=headless, log=_log)
    agents, records = scraped["agents"], scraped["records"]

    # RAF'S LIVE BOARD. The same numbers go to the LucyEco relay as his
    # office's feed, so the ICD site's board, morning check and LucyEco list
    # see him like every other office. Sales only; never raises (eco_relay).
    from automations.alphalete_sales_board import eco_relay
    eco_relay.send(agents, day, dry_run=not apply_writes, log=_log)

    ws = fill.open_tab(day)
    grid = ws.get_all_values()
    names = fill.board_names(grid)
    _log("board tab %r: %d reps on the roster" % (ws.title, len(names)))

    alias_map = aliases.load()
    if alias_map:
        _log("%d alias(es) from the %r tab" % (len(alias_map), aliases.TAB))
    rows, notes, missing = calc.calculate(agents, names, alias_map)
    for n in notes:
        _log("  note: %s" % n)

    updates, plan_notes = fill.plan(grid, day, rows)
    for n in plan_notes:
        _log("  note: %s" % n)

    if apply_writes and updates:
        changed = fill.apply(ws, updates)
        _log("wrote %d cell(s) to %s" % (changed, ws.title))
    elif apply_writes:
        # Not "(preview)": that word on a live run read as "it didn't apply"
        # (2026-09-22). The board already matched SaraPlus.
        _log("nothing to write -- %s already matches SaraPlus" % ws.title)
    else:
        _log("%d cell(s) would change (preview)" % len(updates))
        for u in updates[:15]:
            _log("    %s -> %r" % (u["range"], u["values"][0][0]))

    # SPECTRUM, off the reps' #alphalete-sales posts (Megan 2026-12-14: "we
    # can write them in to test on the live one"). Same tab, same grid, its
    # own batch; never a rep the AT&T write above just took, never a cell a
    # person typed (spectrum_fill). Walled off: it must never cost the AT&T
    # write or the texts below.
    spec_cells = 0
    try:
        from automations.alphalete_sales_board import spectrum_fill as SF
        spec_cells = SF.run(ws, grid, day, apply_writes=apply_writes, log=_log,
                            skip=[r["board_name"] for r in rows
                                  if any(int(v or 0) for v in
                                         (r.get("metrics") or {}).values())])
    except Exception as e:  # noqa: BLE001
        _log("spectrum fill skipped: %s: %s" % (type(e).__name__, str(e)[:200]))

    _mirror_to_sandbox(day, agents, alias_map, ws, apply_writes=apply_writes,
                       live_grid=grid, live_updates=updates)

    # Roll Call Off / T -> the Line Up: NOT here any more (2026-12-07). It runs
    # every minute on its own timer (lineup_pool --tick, deploy/
    # alphalete_lineup_pool_1min.sh); this sweep takes most of 5 minutes, so it
    # could never go faster from inside it. Don't add it back: two writers
    # would each think the other's names were typed by a person.

    # Who is on the board today that our pull can't explain? (See fill.
    # board_only_reps.) Logged every sweep so a pattern is visible in one grep.
    accounted = [r["board_name"] for r in rows] + [
        n for n in names if any(a.get("name") and
                                calc.match_name(a["name"], [n])[0] == n
                                for a in agents)]
    try:                        # Spectrum rows come from Slack, not SaraPlus
        from automations.alphalete_sales_board import spectrum_fill as SF
        accounted += SF.spectrum_rows(grid)
    except Exception:  # noqa: BLE001 -- a log line, never the sweep
        pass
    board_only = fill.board_only_reps(grid, day, accounted)
    if board_only:
        _log("COVERAGE: %d rep(s) have numbers on the board today that SaraPlus "
             "did not give us: %s" % (len(board_only), ", ".join(board_only)))
    else:
        _log("COVERAGE: every rep with numbers on today's board is one we pulled")

    # --- the half-hour snapshot ---------------------------------------------
    # Fires only on a :00/:30 tick inside the Times of Sales window, and the
    # label was decided BEFORE the scrape (see times_of_sales) so a 60-second
    # scrape cannot slide the reading into the next slot's column.
    #
    # Wrapped, because it is an ADDITION to the sweep: the board write is what
    # this job exists for, and a Times of Sales failure -- a missing tab, a
    # Sheets 429, an unresolvable chat -- must cost the snapshot, never the
    # board and never the leaderboard that follows it.
    if times_label:
        try:
            TOS.snapshot(agents, times_label, day, apply_writes=apply_writes,
                         send=send, log=_log)
            # Stamped only on a REAL run, so a preview never consumes a slot
            # the live sweep still owes the chat. Stamped even if the send
            # raised: the slot has had its attempt, and retrying it on the next
            # tick would put a 4:07 reading in the 4:00 column.
            if apply_writes or send:
                S.save(S.mark_times_sent(S.load(), day, times_label))
                _publish_times_hub(times_label)
        except Exception as e:  # noqa: BLE001
            _log("Times of Sales skipped: %s: %s" % (type(e).__name__, str(e)[:200]))

    # --- a rep who sold but has no row gets one, now -------------------------
    # Megan 2026-08-26: say in the text that they weren't on the board, that
    # they were added, and that their numbers land next sweep. Next sweep and
    # not this one because the row has to exist before plan() can find it, and
    # re-reading the whole tab to fill one rep would double every sweep's Sheets
    # work for a case that happens a few times a week.
    for item in missing:
        if not apply_writes:
            item["status"] = "would be added"
            continue
        clash = fill.near_matches(item["sara_name"], names)
        if clash:
            item["status"] = (
                "NOT added - could be %s already on the board. Same person? "
                "Add a row to the '%s' tab (SaraPlus Name | Board Name). "
                "Different person? Type their name into a blank roster row."
                % (" or ".join(clash[:2]), aliases.TAB))
            _log("  %s: %s" % (item["sara_name"], item["status"]))
            continue
        board_name = name_case.titlecase_name(item["sara_name"])
        row, note = fill.add_rep(ws, grid, board_name)
        if row is None:
            item["status"] = note
        else:
            item["status"] = "wasn't on the board - added, numbers fill next sweep"
            _log("  added %s to row %d" % (item["sara_name"], row))
            # Finish the row the way a person would (Raf 2026-08-27): trainer,
            # 1st Wk, Fiber, the trainer's team, In Training, this Monday. The
            # grid is re-read first because the board RE-SORTS through the day
            # and the row we just wrote may already have moved.
            try:
                fresh = ws.get_all_values()
                det, dnotes = fill.new_rep_details(fresh, board_name, day)
                if det:
                    ws.batch_update(det, value_input_option="USER_ENTERED")
                for n in dnotes:
                    _log("    %s" % n)
                # A surname match is a JUDGEMENT, so the room sees it and can
                # say otherwise. A clean match says nothing extra.
                guessed = next((n for n in dnotes if "surname" in n), "")
                if guessed:
                    item["status"] += " (%s)" % guessed
            except Exception as e:  # noqa: BLE001 — details must never fail the add
                _log("    couldn't fill %s's details: %s: %s"
                     % (board_name, type(e).__name__, str(e)[:140]))
            # Recorded so an alias confirmed later can take the row back if it
            # turns out they were already on the board under another spelling.
            S.save(S.record_added(S.load(), day, item["sara_name"], board_name, row))

    # Chat replies ("Bo=Kelvinton"): alias them, take back the row we wrongly
    # created for them, and answer in the room. Only rows WE recorded adding
    # are ever cleared (Megan: "if you added it").
    try:
        apply_replies.remember_unmatched(day, [m["sara_name"] for m in missing])
        for line in apply_replies.handle(ws, grid, names,
                                         [m["sara_name"] for m in missing],
                                         day, send=send, log=_log):
            _log("  answered: %s" % line[:120])
    except Exception as e:  # noqa: BLE001 — a chat reply must never fail a sweep
        _log("reply handling skipped: %s: %s" % (type(e).__name__, str(e)[:160]))

    # --- what is NEW since the last sweep -----------------------------------
    data = S.load()
    today = {r["board_name"]: r["metrics"] for r in rows}
    # JD'S SALES COUNT IN THE TEXT (Raf 2026-11-05), never on the board: they
    # join `today` after the board writes above, so the scoreboard, TOTALS and
    # the team lines (he has no team -> Unassigned) carry them. Kept out of the
    # per-sale Slack hype below, which never announced him.
    text_only = calc.text_only_sales(agents)
    today.update(text_only)
    gained = S.deltas(data, day, today)
    rec_gained = S.record_deltas(data, day, records)

    # BASELINE PASS. With no state for today, EVERY sale reads as new -- so the
    # first sweep after a cutover, a state-file loss, or a mid-day start would
    # fire one hype line per rep and one credit-check line per rep. On the day
    # this shipped that was 11 + 31 = 42 Slack messages and a leaderboard with a
    # flame beside every name, announcing as "just now" sales that happened
    # hours ago. So the first sweep of a day SETTLES rather than celebrates: one
    # leaderboard with the true picture, no flames, no per-sale hype, no credit
    # -check pings. From the next sweep on, deltas mean what they say.
    # ONCE a day: S.day_started counts credit checks and empty sweeps too, so
    # an early credit check or the day's first sale is never a second baseline.
    baseline = not S.day_started(data, day)
    if baseline and (gained or rec_gained):
        _log("BASELINE pass (no state for %s yet): sending the standings once, "
             "with no per-sale hype for %d rep(s) and no credit-check pings for "
             "%d" % (day.isoformat(), len(gained), len(rec_gained)))
    _log("new this sweep: %d rep(s) with sales, %d with credit checks"
         % (len(gained), len(rec_gained)))

    # TEAM TOTALS under the scoreboard (Megan 2026-09-19), off the Team column
    # of the week tab this sweep already read -- no extra Sheets call. A tab
    # with no Team column just drops the block; it never costs the text.
    try:
        from automations.weekly_knock_dispositions import teams as TEAMS
        team_book = TEAMS.from_grid(grid, ws.title)
    except Exception as e:  # noqa: BLE001
        team_book = None
        _log("team totals skipped: %s: %s" % (type(e).__name__, str(e)[:160]))

    # THE BOARD'S HEADCOUNT BLOCK under the team lines (Raf 2026-10-21) --
    # reps in the field / on the board / zeros / % / averages, read off the
    # board itself (fill.board_stats). Failing drops the block, never the text.
    try:
        stats = fill.board_stats(ws, grid, day,
                                 fresh=apply_writes and bool(updates or spec_cells))
    except Exception as e:  # noqa: BLE001
        stats = []
        _log("board stats skipped: %s: %s" % (type(e).__name__, str(e)[:160]))
    _log("board stats: %s" % "; ".join("%s=%s" % kv for kv in stats))

    if gained and not baseline and send:
        # WHEN each rep sold, for the gap lists: a sale restarts their clock
        # (Megan 2026-12-30, shared.gap_clock). Every tick, whoever speaks in
        # Slack -- the cheers below usually belong to Raf's own computer.
        from automations.shared import gap_clock
        gap_clock.record("ao-board", sorted(gained))

    if gained or rec_gained or missing:
        wtd = week_to_date(grid, day) if apply_writes else None
        body = N.leaderboard(today, [] if baseline else list(gained), wtd, missing,
                             goal=fill.board_goal(grid), teams=team_book, stats=stats)
        if gained or (baseline and today):
            for group in C.LIVE_GROUPS:
                N.text_group(group, body, dry_run=not send, log=_log)
        # WHO SPEAKS IN SLACK. Normally Raf's own computer (config.SLACK_LINES
        # is False). While that computer is dark, this sweep does -- see
        # eco_cover. Asked only when there is a line to say, and only on a
        # run that really sends.
        _slack_lines = C.SLACK_LINES
        if not baseline and not _slack_lines and send:
            from automations.alphalete_sales_board import eco_cover
            _slack_lines = eco_cover.dark(log=_log)
        if not baseline and not _slack_lines:
            # Raf's ECO computer announces these in #alphalete-sales now
            # (config.SLACK_LINES). Said in the log so a quiet channel on a
            # day his Mac is shut is explainable from here.
            _log("Slack lines left to Raf's ECO computer: %d sale line(s), "
                 "%d credit-check line(s) not posted from this sweep"
                 % (len([r for r in gained if r not in text_only]),
                    len(rec_gained)))
        if not baseline and _slack_lines:
            # THE SAME DAILY GIF ALLOWANCE THE ICD OFFICES GET. Raf's board
            # posts the same lines from shared/sale_hype, and without this it
            # was the one room with no cap: a rep past the gif bar stays past
            # it, so every later sale of theirs carried another one.
            from automations.shared import sale_hype as _SH
            # BATCHED, so no two reps get the same sentence. Each of these
            # is posted as its own Slack message and Slack groups them, so a
            # repeat is as visible here as inside one post.
            _order = [rep for rep, _d in sorted(gained.items())
                      if rep not in text_only]
            _hype = N.hype_batch(_order, gained, day)
            _hype, _gifs = _SH.within_budget(_hype, day, "ao-board")
            # ONE REP'S RUNNING JOKE (Megan 2026-10-27, shared.rep_asides):
            # every Nth sale line that names him carries his tag after his
            # name, and the aside goes under that post. The lines come back
            # one per rep, in `_order`.
            from automations.shared import rep_asides as _RA
            for _rep, _line in zip(_order, _hype):
                _rule = _RA.due("ao-board", _rep, remember=send)
                if _rule:
                    _line = _RA.tag_name(_line, N._first(_rep), _rule["tag"])
                _ts = N.slack(_line, dry_run=not send, log=_log)
                if _rule and _rule.get("aside"):
                    N.slack_reply(_ts, _rule["aside"], dry_run=not send, log=_log)
            if send:
                # Recorded AFTER they go out, so a dry run never spends it.
                _SH.record_gifs(day, "ao-board", _gifs)
            for rep, up in sorted(rec_gained.items()):
                N.slack(N.records_line(rep, records.get(rep, up), up),
                        dry_run=not send, log=_log)

    # CARLOS'S FOURTEEN, to HIS chats (Carlos 2026-09-29) -- AFTER everything
    # of Raf's has gone out, and walled off: a failure here costs this feed
    # and nothing else. See guest_feed.
    try:
        from automations.alphalete_sales_board import guest_feed
        data = guest_feed.run(data, day, agents, records, rec_gained,
                              raf_baseline=baseline, send=send,
                              apply_writes=apply_writes, log=_log)
    except Exception as e:  # noqa: BLE001
        _log("guest feed skipped: %s: %s" % (type(e).__name__, str(e)[:160]))

    if C.lvl1_due() and not S.lvl1_sent(data, day):
        # One resolve+send per room. A group that can't be resolved must not
        # cost the others their scoreboard, so each is attempted on its own.
        # flag_missing=False: the players see the sales, not the paperwork.
        # Spectrum off the reps' #alphalete-sales posts, same as the live
        # board (Megan 2026-12-14); None if Slack can't be read.
        # Spectrum-only sellers count as on the board in the headcount too.
        from automations.alphalete_sales_board import spectrum_slack as SS
        spec = SS.read_today(day, log=_log)
        sold = list(today.items()) + [(i.get("sara_name", ""), i.get("metrics") or {})
                                      for i in missing]
        eod_stats = SS.headcount(stats, spec, team_book, att_on_board=[
            rep for rep, m in sold
            if sum(int((m or {}).get(k, 0) or 0) for k in ("Int", "DTV", "NL"))],
            on_sheet=SS.sold_on_sheet(grid, day))
        body = N.leaderboard(today, [], week_to_date(grid, day), missing,
                             goal=fill.board_goal(grid), flag_missing=False,
                             teams=team_book, stats=eod_stats, spectrum=spec)
        for group in C.END_OF_DAY_GROUPS:
            try:
                N.text_group(group, body, dry_run=not send, log=_log)
            except Exception as e:  # noqa: BLE001
                _log("  %s FAILED: %s: %s" % (group, type(e).__name__, str(e)[:160]))
        if send:
            data = S.mark_lvl1_sent(data, day)

    if apply_writes:
        data = S.remember(data, day, today, records)
        S.save(data)
    else:
        _log("(preview: state not updated, so the next preview says the same)")
    return len(updates)


def catch_up(prev: dt.date, *, apply_writes: bool, headless: bool = True) -> int:
    """Re-read the PREVIOUS selling day once and top up its block on the board.

    WHY (Rafael 2026-09-22): "Today theirs 8 apps missing that were done after
    Sara+ stopped checking." An order keyed into SaraPlus after the last tick
    of the day -- after midnight, or on a Saturday evening, or during an
    outage -- never reached the board, because every later sweep reads only
    its own day. SaraPlus is cumulative per day, so one read of yesterday
    returns the closed day in full.

    BOARD ONLY. No texts, no Slack, no roster append, no chat replies: those
    belong to the live day. It writes through the same plan(), so it can raise
    or re-split a number and can never blank one, and it leaves any day cell
    carrying a roll-call letter alone. Returns the number of cells changed.
    """
    _log("--- catch-up: re-reading %s (%s) for orders entered after its last "
         "sweep ---" % (prev.isoformat(), prev.strftime("%A")))
    scraped = sara.scrape(prev, headless=headless, log=_log)
    agents = scraped["agents"]
    ws = fill.open_tab(prev)
    grid = ws.get_all_values()
    names = fill.board_names(grid)
    alias_map = aliases.load()
    rows, notes, missing = calc.calculate(agents, names, alias_map)
    for n in notes:
        _log("  note: %s" % n)
    if missing:
        _log("  catch-up: %d SaraPlus name(s) with no row on %r are NOT added "
             "here (%s) -- the live day owns the roster"
             % (len(missing), ws.title,
                ", ".join(m["sara_name"] for m in missing[:5])))
    updates, plan_notes = fill.plan(grid, prev, rows)
    for n in plan_notes:
        _log("  note: %s" % n)
    if apply_writes and updates:
        changed = fill.apply(ws, updates)
        _log("catch-up wrote %d cell(s) to %s for %s"
             % (changed, ws.title, prev.strftime("%A")))
    elif apply_writes:
        changed = 0
        _log("catch-up: nothing to write -- %s on %s already matches SaraPlus"
             % (prev.strftime("%A"), ws.title))
    else:
        changed = 0
        _log("catch-up: %d cell(s) would change on %s (preview)"
             % (len(updates), ws.title))
    for u in updates[:15]:
        _log("    %s -> %r" % (u["range"], u["values"][0][0]))
    _mirror_to_sandbox(prev, agents, alias_map, ws, apply_writes=apply_writes,
                       live_grid=grid, live_updates=updates)
    return changed


def _refresh(day: dt.date, *, apply_writes: bool, send: bool, force: bool,
             headless: bool = True) -> int:
    """The 2am pass: yesterday's top-up and nothing else.

    Every tick of REFRESH_HOUR lands here. The first one that succeeds marks
    the day (state._catchup) and the rest exit before touching a browser. A
    failure marks NOTHING -- the next tick retries, and if the whole hour
    fails the noon sweep's catch-up still owes the day. Never texts: there is
    nothing new about a closed day at 2am, only cells to fill.
    """
    prev = C.previous_selling_day(day)
    if not force and S.catchup_done(S.load(), prev):
        _log("refresh: %s already caught up -- nothing to do" % prev.isoformat())
        return 0
    with Lock() as lock:
        if not lock.held:
            _log("another pass is still running -- skipping this tick")
            return 0
        try:
            catch_up(prev, apply_writes=apply_writes, headless=headless)
        except _sp.SaraPasswordChangeRequired as e:
            # The one failure a retry can't fix: say so now, as the live
            # sweep would, instead of letting ten more ticks fail quietly.
            _alert_password_reset(str(e), dry_run=not send)
            _log("refresh of %s FAILED: %s" % (prev.isoformat(), e))
            return 1
        except Exception as e:  # noqa: BLE001
            _log("refresh of %s FAILED (next tick retries): %s: %s"
                 % (prev.isoformat(), type(e).__name__, str(e)[:300]))
            return 1
    if apply_writes:
        S.save(S.mark_catchup(S.load(), prev, ok=True))
    _log("=== done ===")
    return 0


def _publish_times_hub(label: str) -> None:
    """EVERY snapshot publishes, not just the first of the day.

    Deliberately the opposite of the sweep's once-a-day row beside it, because
    the two cards say different things. The sweep runs ~150 times and one green
    pill is the whole story; this card is PHASE-COLOURED (daily_runs: 17 on a
    weekday, 14 on Saturday), so the pill ramps as the afternoon fills in and
    only reads green once the last slot is in. That needs one row per snapshot
    to count -- publishing once would leave it stuck at 1/17 all day, which
    reads as a report that stalled at lunchtime.

    Its own card, because the two fail apart: the sweep can be filling the
    board perfectly while this tab gets nothing.
    [[feedback_launchd_reports_must_publish]]
    """
    try:
        from automations.shared import hub_activity
        hub_activity.log_completed(TIMES_CARD_ID, TIMES_CARD_NAME,
                                   status="success")
    except Exception as e:  # noqa: BLE001 — the Hub row must never fail the sweep
        _log("hub publish skipped for %s: %s: %s"
             % (label, type(e).__name__, str(e)[:120]))


def _record_delivery(n_cells: int, *, run_ts: Optional[dt.datetime] = None) -> None:
    """Write today's run manifest -- the PROOF of delivery
    shared/delivery_check looks for.

    2026-09-12 to 09-21 the ticket stayed open every day -- "ran clean, but
    nothing can confirm it DELIVERED" -- because this report had no verify and
    wrote no manifest. Filed under HUB_CARD_ID because that is the id the Hub
    row carries, so it is the id the closer asks about; delivery_check also
    tries the dashed spelling of the schedule_config key, which lands on the
    same file.

    Only on a real sweep (--apply, no --dry-run) that got through: the board is
    now what SaraPlus says, even when 0 cells had to change -- SaraPlus is
    cumulative, so an unchanged board is a current one. A preview, a skipped
    tick or a crash writes nothing, so a later bad sweep never erases an
    earlier sweep's proof. Never raises."""
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest(
            HUB_CARD_ID, succeeded=["Sales Board"],
            note="sweep wrote %d cell(s); board matches SaraPlus" % n_cells,
            run_ts=run_ts)
    except Exception as e:  # noqa: BLE001 — the proof must never fail the sweep
        _log("manifest skipped: %s: %s -- the board is filled, but a failure "
             "ticket won't close itself" % (type(e).__name__, str(e)[:120]))


def _publish_hub_once(day: dt.date) -> None:
    """First good sweep of the day paints the card; the other 149 stay quiet."""
    data = S.load()
    key = day.isoformat()
    if (data.get("_hub") or {}).get(key):
        return
    try:
        from automations.shared import hub_activity
        hub_activity.log_completed(HUB_CARD_ID, HUB_CARD_NAME, status="success")
        data.setdefault("_hub", {})[key] = True
        S.save(data)
    except Exception as e:  # noqa: BLE001 — the Hub row must never fail the sweep
        _log("hub publish skipped: %s: %s" % (type(e).__name__, str(e)[:120]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="YYYY-MM-DD (default today)")
    ap.add_argument("--apply", action="store_true",
                    help="write the board (default: preview only)")
    ap.add_argument("--send", action="store_true",
                    help="send the iMessages and Slack posts")
    ap.add_argument("--force", action="store_true",
                    help="run outside the selling-day window")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    ap.add_argument("--catch-up", action="store_true",
                    help="also re-read the previous selling day and top up its "
                         "block (the live sweep does this by itself once a day)")
    ap.add_argument("--all-standings", action="store_true",
                    help="READ-ONLY: Raf's board + Carlos's crew from the last "
                         "sweep's state (no login, posts nothing)")
    ap.add_argument("--guest-standings", action="store_true",
                    help="READ-ONLY: print Carlos's crew's standings from the "
                         "last sweep's state (no login, posts nothing)")
    ap.add_argument("--refresh", action="store_true",
                    help="the 2am pass: ONLY the previous-day top-up, no live "
                         "sweep, no texts; exits at once if it already ran")
    ap.add_argument("--dry-run", action="store_true",
                    help="explicit preview (the default; here for the house flag)")
    ap.add_argument("--times-slot", metavar="LABEL",
                    help="force a Times of Sales snapshot for this slot "
                         "(e.g. \"4:00 PM\") instead of waiting for the clock")
    ap.add_argument("--probe-grid", action="store_true",
                    help="READ-ONLY: dump a grid's headers + first rows with "
                         "column indexes, to check the COL_* mapping")
    ap.add_argument("--service", default="AT&T Internet",
                    help="which grid --probe-grid dumps")
    ap.add_argument("--probe", action="store_true",
                    help="READ-ONLY: log in and dump what the ReportingHub page "
                         "actually contains (for when a selector goes missing)")
    args = ap.parse_args(argv)
    if getattr(args, "all_standings", False):
        from automations.alphalete_sales_board import guest_feed
        print(guest_feed.all_standings_now(), flush=True)
        return 0
    if getattr(args, "guest_standings", False):
        from automations.alphalete_sales_board import guest_feed
        print(guest_feed.standings_now(), flush=True)
        return 0

    if args.probe_grid:
        try:
            sara.probe_grid(args.service, headless=not args.headed, log=_log)
        except Exception as e:  # noqa: BLE001
            _log("PROBE FAILED: %s: %s" % (type(e).__name__, str(e)[:400]))
            return 1
        _log("=== done ===")
        return 0

    if args.probe:
        # Deliberately ahead of the window gate: you diagnose when you can, not
        # only between 7 and 9:30.
        try:
            sara.probe(headless=not args.headed, log=_log)
        except Exception as e:  # noqa: BLE001
            _log("PROBE FAILED: %s: %s" % (type(e).__name__, str(e)[:400]))
            return 1
        _log("=== done ===")
        return 0

    day = (dt.datetime.strptime(args.date, "%Y-%m-%d").date()
           if args.date else dt.date.today())
    apply_writes = args.apply and not args.dry_run
    send = args.send and not args.dry_run

    if args.refresh:
        return _refresh(day, apply_writes=apply_writes, send=send,
                        force=args.force, headless=not args.headed)

    # THE CHECKPOINT IS READ HERE, before the window gate and long before the
    # scrape. A sweep takes 30-60 seconds; asking the clock afterwards would
    # stamp the 4:00 column with numbers read at 3:59, or miss 4:00 entirely
    # because the tick had already become 4:00:40. [[times_of_sales]]
    # Only ever for TODAY. A --date re-run of last Tuesday must not stamp last
    # Tuesday's row with the numbers standing right now.
    times_label = args.times_slot or (
        TOS.due(sent=S.times_sent(S.load(), day))
        if day == dt.date.today() else None)

    # A due Times of Sales checkpoint opens the gate on its own. Since
    # 2026-09-22 the sweep runs noon-midnight every day and every snapshot slot
    # sits inside that, so this is only a safety net for the two windows
    # drifting apart again (it once bought back Saturday's 5:30-6:30 snapshots
    # when the board's sweep stopped at 17:00).
    if not args.force and not C.in_selling_window() and not times_label:
        _log("outside the selling day (%s-%s today) -- nothing to do"
             % ("%02d:%02d" % C.day_start(dt.date.today().weekday()),
                "%02d:%02d" % C.DAY_END_HHMM))
        return 0
    if times_label and not C.in_selling_window():
        _log("outside the sweep window, but %s is a Times of Sales slot "
             "-- running for the snapshot" % times_label)

    with Lock() as lock:
        if not lock.held:
            _log("another sweep is still running -- skipping this tick")
            return 0
        try:
            n_cells = sweep(day, apply_writes=apply_writes, send=send,
                            headless=not args.headed, times_label=times_label)
        except _sp.SaraPasswordChangeRequired as e:
            # NOT a breakage, and not something a retry or a rotated profile
            # can fix -- SaraPlus asks for a new password every few weeks
            # (Megan 2026-09-12) and only a person can choose one. Ping
            # immediately instead of waiting out the failure streak: every
            # tick until somebody acts is a tick the chats get nothing.
            _alert_password_reset(str(e), dry_run=not send)
            _record_failure("%s: %s" % (type(e).__name__, e), dry_run=not send)
            return 1
        except Exception as e:  # noqa: BLE001
            _record_failure("%s: %s" % (type(e).__name__, e), dry_run=not send)
            return 1

        # THE PREVIOUS DAY, ONCE. After today's sweep has succeeded (so a
        # broken login never costs today its pass), the first live tick of the
        # day (noon) re-reads yesterday for anything entered after its last
        # sweep at 23:59 -- or during an outage. Runs AFTER today so the Partners chat gets the live
        # picture first; inside the lock so the next tick cannot stack on it.
        # A failure spends one of three tries and can never fail this tick.
        prev = C.previous_selling_day(day)
        wants_catchup = args.catch_up or (
            apply_writes and day == dt.date.today()
            and not S.catchup_done(S.load(), prev))
        if wants_catchup:
            try:
                catch_up(prev, apply_writes=apply_writes,
                         headless=not args.headed)
                if apply_writes:
                    S.save(S.mark_catchup(S.load(), prev, ok=True))
            except Exception as e:  # noqa: BLE001 -- never fail today's sweep
                _log("catch-up of %s FAILED: %s: %s"
                     % (prev.isoformat(), type(e).__name__, str(e)[:300]))
                if apply_writes:
                    data = S.mark_catchup(S.load(), prev, ok=False)
                    S.save(data)
                    if S.catchup_done(data, prev):
                        _log("catch-up of %s: giving up after %d tries -- "
                             "run `--date %s --apply --force` by hand"
                             % (prev.isoformat(), S.CATCHUP_MAX_TRIES,
                                prev.isoformat()))

        # SARA+ CC (Raf Loom 2026-11-23): every ~15 min, Activities -> the
        # 'SARA+ CC' tab. HERE, inside this lock, because it is the same
        # SaraPlus login ("only one login at a time"). Never raises.
        if apply_writes and day == dt.date.today():
            try:
                from automations.sara_activities import run as SARA_CC
                SARA_CC.maybe_run(headless=not args.headed, log=_log)
            except Exception as e:  # noqa: BLE001 -- never the board's problem
                _log("SARA+ CC step skipped: %s: %s" % (type(e).__name__, e))

    _clear_failures()
    if apply_writes:
        _record_delivery(n_cells)     # BEFORE the Hub row: that is where the close is decided
        _publish_hub_once(day)
    _log("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
