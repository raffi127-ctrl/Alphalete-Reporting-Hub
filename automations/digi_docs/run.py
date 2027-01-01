"""Digi Docs — send this week's new starts their OwnerVille document bundle.

    # who WOULD be sent to, and who wouldn't and why. Touches nothing.
    python -m automations.digi_docs.run

    # the two phases, separately (see PHASES below)
    python -m automations.digi_docs.run --add-only --live
    python -m automations.digi_docs.run --send-only --live

DRY RUN IS THE DEFAULT. Nothing reaches OwnerVille or the Sheet without
--live, because step 8 of this flow mails somebody a nine-document contract
bundle and cannot be undone.

PHASES (workflows/digi-docs-onboarding-quizzes.md has the full click-path).
Batched on purpose, rather than a whole add-then-send cycle per person:
  1. read this week's D2D OBCL tab, every chart, and drop who isn't starting
  2. --add-only : add every eligible rep who isn't in OwnerVille yet. Mails
     nobody, ticks nothing, safe to re-run.
  3. --send-only: generate each bundle, then tint the Digi Docs CELL. Never the
     name, never the checkbox -- a person hand-marks that.
"""
from __future__ import annotations

import argparse
import sys

from automations.digi_docs import config, roster


def _open_tab(tab_name: str = ""):
    from automations.recruiting_report.fill import open_by_key
    wb = open_by_key(config.SHEET_ID)
    ws = _bir_current_tab(wb, tab_name)
    return ws, ws.get_all_values()


def _bir_current_tab(wb, tab_name: str):
    from automations.blueink_docs import roster as _bir
    return _bir.current_tab(wb, tab_name)


def preview(tab_name: str = "") -> int:
    ws, values = _open_tab(tab_name)
    cands = roster.candidates(values, ws.title)
    send = roster.to_send(cands)
    done = roster.done_by_hand(cands)
    skipped = [c for c in cands if not c.eligible]

    print(f"\nTab: {ws.title}   ({len(cands)} people on it, this week's charts)")
    from automations.blueink_docs import roster as _bir
    for line in _bir.describe_other_week_charts(values, ws.title):
        print(f"  {line}")
    print(f"Bundle: {config.BUNDLE_TYPE} / {config.BUNDLE}")
    print(f"Machine: {config.MACHINE}\n")

    print(f"WOULD SEND ({len(send)}):")
    for c in send:
        col = f"col {c.digi_col}" if c.digi_col else "NO Digi Docs COLUMN"
        now = f" (cell now: {c.digi_val!r})" if c.digi_val else ""
        print(f"  • {c.name:28} row {c.row:>3}  {col}{now}")

    print(f"\nALREADY MARKED DONE BY HAND ({len(done)}):")
    for c in done:
        print(f"  ✓ {c.name:28} row {c.row:>3}")

    # Correct skips are printed here but NOT posted to Slack -- they'd bury the
    # names that need acting on. Same rule as blueink_docs.
    print(f"\nNOT STARTING ({len(skipped)}):")
    for c in skipped:
        print(f"  · {c.name:28} row {c.row:>3}  {c.skip_reason}")

    gap = roster.missing_column(cands)
    if gap:
        # Paperwork beats a marking: this is a loud warning, not a blocker.
        print(f"\n⚠ {len(gap)} eligible people have no "
              f"'{config.COL_DIGI_DOCS}' column on their chart — they would "
              f"still be SENT, just not marked:")
        for c in gap:
            print(f"    {c.name} (row {c.row})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="automations.digi_docs.run")
    ap.add_argument("--live", action="store_true",
                    help="actually act. Without it, nothing is touched.")
    ap.add_argument("--add-only", action="store_true",
                    help="phase 2 only: add missing reps to OwnerVille")
    ap.add_argument("--send-only", action="store_true",
                    help="phase 3 only: generate bundles + tint the cell")
    ap.add_argument("--both", action="store_true",
                    help="phase 2 then phase 3 — what the Monday run does. "
                         "Add everyone missing FIRST, then send, because a "
                         "rep who isn't in OwnerVille yet has nothing to "
                         "generate against.")
    ap.add_argument("--office", default="",
                    help="which office's new starts these are, by its ECO "
                         "office key. Left out, Alphalete's own — whose "
                         "bundle answers are config.py's constants. Any "
                         "other office's come off the Office Settings tab, "
                         "and an office nobody has asked is REFUSED, never "
                         "sent Alphalete's contract.")
    ap.add_argument("--tab", default="",
                    help="a specific D2D OBCL tab (default: the newest)")
    ap.add_argument("--today", action="store_true",
                    help="only the people whose CHART is dated for today. What "
                         "both scheduled passes use — the report fires on the "
                         "date written above a chart, not on a fixed weekday.")
    ap.add_argument("--due-now", action="store_true",
                    help="send only the people whose start time is within "
                         "their office's lead (%d minutes for Raf's office, "
                         "%d elsewhere). What the day's tick passes; without "
                         "it --send-only still means the whole cohort at once."
                         % (config.send_lead_minutes(""),
                            config.SEND_LEAD_MINUTES))
    ap.add_argument("--only", default="",
                    help="work ONE person by name, not the whole cohort. For "
                         "verifying a phase against the live site without "
                         "putting 30 people through an unproven click-path.")
    ap.add_argument("--employee-id", default="",
                    help="the OwnerVille employee id to add, when two people "
                         "share a name and the dropdown shows both as the same "
                         "string. Only valid with --only.")
    args = ap.parse_args(argv)

    # AN EXPLICIT PHASE BEATS --both (2026-09-14). The Hub and `lucy rerun
    # digi_docs` carry base_args `--both --live`, and mini_control APPENDS what
    # you type rather than replacing it — so `lucy rerun digi_docs --add-only`
    # arrives as `--both --live --add-only`, and `or args.both` downstream
    # turned the send phase straight back on. Somebody asking for adds only got
    # a full send, and for this report a send cannot be taken back: generating
    # a bundle IS the send. Found by using it — an add-only proof generated a
    # real bundle for a no-show.
    #
    # It is resolved HERE, where the arguments are read, and not beside the
    # do_add/do_send lines that consume them: anything else calling in with a
    # namespace would inherit the trap.
    if args.both and (args.add_only or args.send_only):
        args.both = False
        print("  (--add-only/--send-only given, so --both is ignored)")
    if not (args.add_only or args.send_only or args.both):
        return preview(args.tab)
    return _phases(args)


def _create_missing(ov, page, c) -> bool:
    """Create this person's OwnerVille employee record. True if it now exists.

    Lives on the Sales Reps page (p=20), which is a DIFFERENT page from the
    campaign's Add Sales Rep modal despite the identical button name — see
    digi_docs.new_rep. It navigates the page away, so View Progress has to be
    re-opened before the campaign add is retried; add_sales_rep's own
    _select_campaign does that from wherever it lands, but only if the page is
    back on View Progress first.
    """
    from automations.digi_docs import new_rep
    out = new_rep.create(page, c.person, dry_run=False)
    # EVERY FAILURE CARRIES A REASON (Megan 2026-09-14: "and there's no reason
    # on this one?"). The caller used to have a `if not made` branch whose
    # message was a bare "could not be created" with nothing after it — a
    # sentence that tells the reader to go do something by hand without ever
    # saying what went wrong. Anything other than a made record raises here,
    # with what happened, so that branch cannot produce a reasonless line.
    if out not in ("created", "exists"):
        raise new_rep.Refused(
            f"{c.name} could not be created in OwnerVille — the form returned "
            f"{out!r}, which is not a saved record. Add them by hand under "
            f"Sales Reps → + Add Sales Rep.")
    # Back to where the add flow expects to be.
    from automations.b2b_dispositions.capture import capture_rqst
    rqst = capture_rqst(page)
    page.goto(f"https://v2.ownerville.com/index.cfm?p={ov.config.VIEW_PROGRESS_P}"
              f"&rqst={rqst}", wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                                       # noqa: BLE001
        pass
    return out in ("created", "exists")


def _flag_terminated(people) -> None:
    """Advisory only — surface anyone on the shared terminated list BEFORE we
    mail them a contract, and never let the check itself take a run down.

    Same call and same shape as blueink_docs, which sends the other packet to
    this same cohort. The eligibility block-list already drops anyone with a
    Final Status, so this is the second net: it catches somebody terminated
    centrally whose OBCL row nobody has updated yet.
    """
    if not people:
        return
    try:
        from automations.shared import terminated_icds as ti
        _, flag = ti.alert_terminated([p.name for p in people],
                                      report_label="Digi Docs")
        if flag:
            print(f"\n{flag}")
    except Exception:                                       # noqa: BLE001
        pass


def _not_live_yet() -> str:
    """The reason this may not send yet, or "" once the date has passed.

    Downgrades a --live run to a dry one rather than failing it: the run still
    reads the tab, still says exactly who it WOULD have sent to, and still
    exits 0. A hard failure here would light the Hub card red every day until
    Monday and teach everyone to ignore it.
    """
    import datetime as _dt
    on = getattr(config, "GO_LIVE_ON", "")
    if not on:
        return ""
    try:
        go = _dt.date.fromisoformat(on)
    except ValueError:
        return ""
    today = _dt.date.today()
    if today >= go:
        return ""
    days = (go - today).days
    # %-d is Mac-only; this has to run on Windows too.
    return (f"Digi Docs is not live until {go:%A} {go.day} {go:%B} "
            f"({days} day{'' if days == 1 else 's'} away) — "
            f"config.GO_LIVE_ON")


def did_work_marker_path() -> str:
    """Touched when a run actually DID something. The wrapper reads it to
    decide whether this firing is worth a row on the Hub."""
    return "output/logs/.digi-docs-did-work"


def _mark_did_work(did: bool) -> None:
    """The send pass is a tick: on a start day it fires every five minutes from
    6am to 8pm, and the great majority of those find nobody due yet. Publishing
    a Hub row for each would put ~168 rows against this one card in a day and
    green its two-pass pill within the first ten minutes, which makes the card
    say nothing at all. So the wrapper only publishes when this marker says the
    run added somebody, sent somebody, or has something to report."""
    import os
    path = did_work_marker_path()
    try:
        if did:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write("1")
        elif os.path.exists(path):
            os.remove(path)
    except Exception:                                       # noqa: BLE001
        pass


def quiet_marker_path() -> str:
    """The file the wrapper checks before starting Python at all."""
    import datetime as _dt
    return f"output/logs/.digi-docs-quiet-{_dt.date.today().isoformat()}"


def _mark_quiet_day(quiet: bool) -> None:
    """Leave (or clear) the note that says there was no work a moment ago.

    Touched fresh each time so the wrapper's age check restarts: the marker
    means "no chart was dated today as of this timestamp", never "no work
    today". A chart added at 10am has to be found, and the alternative — a
    latch set at 6am — means nobody gets their documents and the first anyone
    hears of it is the next morning.
    """
    import os
    path = quiet_marker_path()
    try:
        if quiet:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write("no chart dated today\n")
        elif os.path.exists(path):
            os.remove(path)
    except Exception:                                       # noqa: BLE001
        pass    # a missing marker only costs the next tick a sheet read


# WHO THIS MACHINE ALREADY SENT TODAY (Megan 2026-09-21: "why haven't the last
# 3 [been sent]"). Every tick used to reopen every due person in OwnerVille,
# including the ones an earlier tick had just sent. Each of those cost a full
# Set Status page walk only to read PENDING, so by 12:39 a tick had 38 people to
# get through, took 15+ minutes, and the 1:00 starts were still waiting at 1:00.
# The same pass also reported each of them as "NOT SENT and not finished" and
# re-opened the corrections alert every tick with people who had their
# documents. A confirmed generate goes in this file right away, and later ticks
# skip those people before opening a browser.
#
# Only THIS machine's confirmed sends. Somebody sent by hand is not in it and
# still gets the OwnerVille check, which is the authoritative one.
def _manifest_all_sent(names) -> None:
    """Clean delivery manifest for a live send pass with nothing left to send
    today (every due person already sent, or no chart dated today)."""
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest("digi_docs", failed=[], ok=True,
                           succeeded=list(names))
    except Exception:                                   # noqa: BLE001
        pass    # a manifest we cannot write must not fail the run


def sent_ledger_path() -> str:
    import datetime as _dt
    return f"output/logs/.digi-docs-sent-{_dt.date.today().isoformat()}"


def _ledger_key(name: str) -> str:
    return " ".join((name or "").lower().split())


def _sent_today() -> set:
    try:
        with open(sent_ledger_path()) as fh:
            return {_ledger_key(l) for l in fh if l.strip()}
    except Exception:                                       # noqa: BLE001
        return set()   # no ledger = check everyone in OwnerVille, as before


def _record_sent(name: str) -> None:
    import os
    path = sent_ledger_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write(_ledger_key(name) + "\n")
    except Exception:                                       # noqa: BLE001
        pass   # worst case the next tick reads PENDING in OwnerVille instead


# A RETIRED PERSON MUST NOT HOLD UP EVERYONE ELSE (2026-12-14). Six people on
# D2D OBCL 12.14 were RETIRED in OwnerVille. Every send tick re-tried them --
# search, Add Sales Rep, create, "Email address already exists", look them up
# on the Retired list -- about three minutes each, and a tick that is still
# running makes the next ones skip. So the 12:30 group, due 11:45, sat unsent
# behind three 12:00 people who could never be sent. Nothing may stop a Digi
# Docs send (Megan 2026-12-07); somebody nobody has reactivated is not a send.
#
# So: once a person is refused as RETIRED, the next ticks leave them alone for
# RETIRED_RECHECK_MIN, and when they ARE looked at again it is after everyone
# else. The alert's promise still holds -- reactivate them in OwnerVille and a
# later tick adds and sends them -- it just cannot cost anybody else their slot.
RETIRED_RECHECK_MIN = 30
_RETIRED_MARK = "is RETIRED in OwnerVille"


def retired_ledger_path() -> str:
    import datetime as _dt
    return f"output/logs/.digi-docs-retired-{_dt.date.today().isoformat()}"


def _retired_seen() -> dict:
    """{ledger key: epoch seconds of the LAST retired refusal} for today."""
    seen = {}
    try:
        with open(retired_ledger_path()) as fh:
            for line in fh:
                key, _, at = line.rstrip("\n").rpartition("\t")
                try:
                    seen[key] = float(at)
                except ValueError:
                    continue
    except Exception:                                       # noqa: BLE001
        pass   # no ledger = look at everyone, as before
    return seen


def _record_retired(name: str, err) -> None:
    """Note a RETIRED refusal. Anything else is not ours to hold back."""
    if _RETIRED_MARK not in str(err):
        return
    import os
    import time
    path = retired_ledger_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write(f"{_ledger_key(name)}\t{time.time():.0f}\n")
    except Exception:                                       # noqa: BLE001
        pass   # worst case they are looked at again next tick, as before


def _hold_back_retired(send, now=None):
    """(to_work, held). Retired people refused in the last RETIRED_RECHECK_MIN
    are held; older ones are kept but moved to the END, after everyone who can
    actually be sent."""
    import time
    now = time.time() if now is None else now
    seen = _retired_seen()
    first, last, held = [], [], []
    for c in send:
        at = seen.get(_ledger_key(c.name))
        if at is None:
            first.append(c)
        elif now - at < RETIRED_RECHECK_MIN * 60:
            held.append(c)
        else:
            last.append(c)
    return first + last, held


# CAMPAIGN MOVES (Megan 2026-12-14: "Yes, build it"). Four people changed
# campaign on the OBCL AFTER their bundle went out -- Alisia Caldwell and Ingrid
# Mills to AT&T, Claudia Appel and Isabel Medina to Spectrum -- and every one
# was fixed by hand. "Door to Door- General 1" is the same for both campaigns,
# so a move needs only the OTHER campaign's commission grid, that campaign's
# Set Status boxes, and the person on that campaign in OwnerVille.
#
# HOW A MOVE IS SEEN: every send writes the campaign it went out for to
# campaign_ledger_path. A person whose OBCL Campaign no longer matches the last
# one written there has moved. (A bundle sent by another machine, or on an
# earlier day, is not on this machine's ledger -- those stay by hand.)
#
# A MOVE NEVER COSTS A SEND: moves run after the due sends, at most
# config.MOVE_MAX_PER_TICK a tick, and the pass stops the moment somebody else
# comes due (_someone_waiting).
MOVE_MAX_TRIES = 3


def campaign_ledger_path() -> str:
    import datetime as _dt
    return f"output/logs/.digi-docs-campaign-{_dt.date.today().isoformat()}"


def moves_ledger_path() -> str:
    import datetime as _dt
    return f"output/logs/.digi-docs-moves-{_dt.date.today().isoformat()}"


def _read_tsv(path) -> list:
    try:
        with open(path) as fh:
            return [l.rstrip("\n").split("\t") for l in fh if l.strip()]
    except Exception:                                       # noqa: BLE001
        return []


def _append_tsv(path, *cols) -> None:
    import os
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write("\t".join(str(c) for c in cols) + "\n")
    except Exception:                                       # noqa: BLE001
        pass   # worst case a move is looked at again next tick


def _campaign_history() -> dict:
    """{ledger key: [kinds, oldest first]} -- every campaign this machine sent
    or moved them to today."""
    hist = {}
    for row in _read_tsv(campaign_ledger_path()):
        if len(row) >= 2 and row[1] in ("att", "spectrum"):
            hist.setdefault(row[0], []).append(row[1])
    return hist


def _record_campaign(name: str, kind: str) -> None:
    if kind in ("att", "spectrum"):
        _append_tsv(campaign_ledger_path(), _ledger_key(name), kind)


def _move_events(name: str, kind: str) -> list:
    key = _ledger_key(name)
    return [r[2] for r in _read_tsv(moves_ledger_path())
            if len(r) >= 3 and r[0] == key and r[1] == kind]


def _record_move_event(name: str, kind: str, event: str) -> None:
    _append_tsv(moves_ledger_path(), _ledger_key(name), kind, event)


def _find_moves(cands) -> list:
    """[(candidate, old kind)] for everyone whose OBCL Campaign differs from
    the campaign this machine last sent or moved them to today. Somebody who
    already failed MOVE_MAX_TRIES times is left for a person (the alert said
    so)."""
    hist = _campaign_history()
    out = []
    for c in cands:
        kind = getattr(c, "campaign_kind", "")
        seen = hist.get(_ledger_key(c.name))
        if kind not in ("att", "spectrum") or not seen or seen[-1] == kind:
            continue
        if _move_events(c.name, kind).count("try") >= MOVE_MAX_TRIES:
            continue
        out.append((c, seen[-1]))
    return out


def _someone_waiting(add_list, tried, *, office_key: str = "") -> list:
    """Who is due a bundle that has not gone and was not already tried this
    tick -- non-empty means the move pass stops and leaves OwnerVille to the
    send. Retired people (see RETIRED_RECHECK_MIN) are not waiting on us."""
    try:
        due, _later, _no_time = roster.due_now(list(add_list),
                                               office_key=office_key)
    except Exception:                                       # noqa: BLE001
        return []
    sent, retired = _sent_today(), _retired_seen()
    return [c for c in due
            if _ledger_key(c.name) not in sent
            and _ledger_key(c.name) not in retired
            and _ledger_key(c.name) not in tried]


# A SHEET THAT IS BUSY IS NOT A RUN THAT DIED (2026-09-18). The 06:01 tick hit
# Google's per-minute read quota (429) on the roster read — the 6am batch shares
# that quota — and fill's retry spent ~3 minutes on it before giving up. The
# wrapper then posted "the run was killed before it could report" and tagged
# the three approvers, on a day with no chart dated for it at all. A tick runs
# again in five minutes and re-reads the same sheet, so one busy read costs
# nothing. It only becomes news if it KEEPS happening: past this window a send
# could land late, so from then on the error goes out loud like any other.
SHEET_BUSY_GRACE_MIN = 30

# How long a rep added during the SEND pass gets before we open their document
# portal. See the send loop: two people failed inside the portal on 2026-09-28
# seconds after being added, and both sent fine on the next tick.
SETTLE_AFTER_ADD_MS = 8000


def sheet_busy_marker_path() -> str:
    import datetime as _dt
    return f"output/logs/.digi-docs-sheet-busy-{_dt.date.today().isoformat()}"


def _mark_sheet_busy(busy: bool) -> float:
    """Record the FIRST busy read of the day (kept, not refreshed, so the grace
    window cannot slide forever); clear it on a good read. Returns how many
    minutes the sheet has been busy."""
    import os
    import time
    path = sheet_busy_marker_path()
    try:
        if not busy:
            if os.path.exists(path):
                os.remove(path)
            return 0.0
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write("sheet read rate-limited\n")
        return (time.time() - os.path.getmtime(path)) / 60.0
    except Exception:                                       # noqa: BLE001
        return 0.0


def _sheet_busy_is_a_skip(args, err: BaseException) -> bool:
    """True when this failed sheet read should end the tick quietly: only the
    send TICK (the add fires once a day and must never skip in silence), only
    a transient Google error, and only inside the grace window."""
    from automations.shared import sheets_retry
    if not (args.due_now and args.send_only) or not sheets_retry.is_retryable(err):
        return False
    busy_for = _mark_sheet_busy(True)
    if busy_for >= SHEET_BUSY_GRACE_MIN:
        print(f"⛔ the sheet has been rate-limited for {busy_for:.0f} min — "
              "reporting it")
        return False
    print(f"sheet busy ({sheets_retry.status_code(err)}) for {busy_for:.0f} min "
          "— skipping this tick, the next one re-reads it")
    return True


def _refuse(refused, line, dry, *, alert: bool = True):
    """Record a failure, and by default alert on it immediately.

    `alert=False` is the ADD phase (Megan 2026-09-14: "it should alert #/#
    added to OV and will be send digi docs 30min prior to start time"). That
    phase now ends with ONE post carrying the count and every name that did not
    make it, so alerting per person on the way through would rebuild the flood
    it replaces. The SEND phase still alerts immediately — there each failure
    is its own person, minutes from their own start, and a summary at the end
    of the pass arrives after the moment it mattered.

    Megan 2026-08-26: "if anything fails it needs to alert right away." Holding
    these until the end of the pass was fine when this was one 7:45 batch; it
    is not now that a send goes 30 minutes before that person starts, because
    the delay eats the window somebody has to fix it in.
    """
    refused.append(line)
    print(f"  ⛔ {line}")
    if not alert:
        return
    try:
        from automations.digi_docs import slack_post
        slack_post.alert_failure(line, dry_run=dry)
    except Exception:                                       # noqa: BLE001
        pass   # an alert that fails must never take the run down with it


def _refuse_together(refused, lines, dry, *, what: str, need: str,
                     head: str = "") -> None:
    """Record one refusal per person, but alert ONCE for the lot. For a cell
    somebody has not filled in, which is usually blank for many people at the
    same time. People already named today are left out of the post."""
    for line in lines:
        _refuse(refused, line, dry, alert=False)
    if not lines:
        return
    try:
        from automations.digi_docs import slack_post
        slack_post.alert_together(lines, what=what, need=need, dry_run=dry,
                                  head=head)
    except Exception as e:                                  # noqa: BLE001
        # An alert that fails must never take the run down with it.
        print(f"  (group alert failed: {type(e).__name__}: {str(e)[:120]})")


def _is_campaign_hold(line: str) -> bool:
    """A refusal that is the blank/unknown-Campaign hold -- see the
    no_campaign lines in _phases, which have their own one post."""
    low = (line or "").lower()
    return "no campaign picked" in low or "campaign says" in low


def _campaign_heads_up(tab: str, office: str = "", now=None):
    """(headline, sentence) for people with no Campaign on the OBCL.

    A HEADS-UP, NOT A FAILURE (Megan 2026-12-14). The send tick starts at 6am,
    so this is usually said hours before anything is due -- and it said "could
    not send" while nothing was being sent. So it names the real deadline:
    before the add pass, the add pass; after it, their own send time.
    """
    import datetime as _dt
    head = "Digi Docs — no Campaign for {n} {people}"
    add_at = config.add_pass_time(office)
    if add_at:
        h, m = (int(x) for x in add_at.split(":"))
        if config.office_now(office, now).time() < _dt.time(h, m):
            # SHORT (Megan 2026-12-14: the first draft was "too wordy").
            return head, f"Pick AT&T or Spectrum on the OBCL by {(h % 12) or 12}:{m:02d}."
    return head, "Pick AT&T or Spectrum on the OBCL to send their documents."


def _for_corrections(refused, office: str = "", now=None):
    """The refusals that belong in the corrections channel right now.

    A blank Campaign already got its one heads-up in the office's own Slack
    channel, with the add pass as its deadline. Filing the same people here at
    6am posted the whole Monday class a second time, as a fault, 4.5 hours
    before anything was due (12/7, 12/14, 12/21 and 12/28: 72, 68, 37 and 61
    names). So a blank Campaign waits for the deadline that heads-up gave. Still
    blank after it, or blank at an office with no add pass of its own: filed as
    before. Any other refusal is filed the moment it happens.
    """
    import datetime as _dt
    add_at = config.add_pass_time(office)
    if not add_at:
        return list(refused)
    h, m = (int(x) for x in add_at.split(":"))
    if config.office_now(office, now).time() >= _dt.time(h, m):
        return list(refused)
    return [r for r in refused if not _is_campaign_hold(r)]


def _transient(e: Exception) -> bool:
    """A blip worth one more try — not a decision about this person.

    OwnerVille gets slow part-way through a long run. On 2026-11-16 seven
    people came back as `TimeoutError: Locator.wait_for: Timeout 20000ms
    exceeded` and every one of them went through on a second attempt minutes
    later, on the SAME session: Ailonnie Moore, Emilee Bennett and Kimberly
    Arreaga were all re-run by hand and all three answered COMPLETED at once.
    So one timeout is not evidence that anything is wrong with the person or
    the data, and reporting it as a failure is most of why that morning's
    post read as 26 people with no documents when 43 of the 52 already had
    theirs.

    ov.Refused is caught BEFORE this everywhere it is used and never reaches
    it. That matters: a Refused is a decision ("not in the Add Sales Rep
    employee list", "two employees share this name"), and re-running one buys
    nothing while risking doing it twice — and both of these loops do things
    that cannot be taken back.
    """
    name = type(e).__name__
    text = str(e)
    return ("Timeout" in name or "Timeout" in text
            or "Navigation" in text or "net::ERR" in text
            # The page never drew the button that OPENS the add form, so
            # nothing was submitted for this person (2026-12-28).
            or "couldn't click 'Add Sales Rep'" in text)


def _retry_pass(first, parked):
    """Yield everyone once, then anyone a transient error parked for one more
    try.

    A GENERATOR on purpose. The send loop's body is a couple of hundred lines
    whose every branch is load-bearing and irreversible, and wrapping it in a
    `for sweep in (1, 2)` would re-indent all of it for no behavioural gain.
    `parked` is appended to DURING the first pass and drained after it, so the
    retries run once the rest of the cohort is done — which is also the right
    order: a person whose page was slow gets the second look after the queue
    has drained, not immediately, when whatever slowed it down is still going.
    """
    for c in first:
        yield c
    i = 0
    while i < len(parked):
        yield parked[i]
        i += 1


def _park_or_refuse(e, c, parked, retried, refused, dry, *, what: str) -> bool:
    """True if this person was parked for one more try; False to refuse now.

    One retry, never a loop: a second failure is reported exactly as before,
    so a genuinely broken run still says so at the same volume. The print is
    deliberately not a ⛔ -- it is not a failure yet, and a line that looks
    like one teaches people to read the real ones as noise.
    """
    if _transient(e) and c.name not in retried:
        retried.add(c.name)
        parked.append(c)
        print(f"  ↻ {c.name}: {type(e).__name__} — slow page, one more try "
              f"after the others ({what})", flush=True)
        return True
    return False


class SessionLost(RuntimeError):
    """Raised when a run concludes the OwnerVille session died UNDER it."""


class _Streak:
    """Counts transient failures in a row, so a dead session is caught in the
    first minute instead of the fourth hour.

    THIS IS NOT WHAT HAPPENED ON 2026-11-16, and the first version of this
    comment said it was. Read that correction before trusting this class to
    catch the next bad morning, because it will not catch THAT one.

    The 10:30 add pass that failed 26 of 52 did NOT lose its session. Its log
    interleaves failures with successes the whole way through — Seneca
    Meadows times out, then Stephanie Perez, Jada Woods and Landen Murphy are
    all added, then Ailonnie Moore and Mariah Gaines fail, then Jazmyne Suess
    is added. A dead session cannot add Jazmyne Suess. "26 succeeded, 26
    failed" invites the story that it died half way; the ORDER is what
    disproves it, so read the order, not the counts.

    What it really was: three processes on one machine sharing ONE OwnerVille
    session (`[ownerville_session] another run holds the ownerville session
    … one session per machine; a separate Chrome profile is not a separate
    session`). captainship_drafts ran 10:18:39 → 13:04 straight through the
    add, icd_onboarding started at 10:30, waited its full 30 minutes and gave
    up with OwnervilleBusy, and this report competed with both. The retry in
    _park_or_refuse is what answers that, and it is the part that is proven:
    every person re-run by hand that day came back immediately.

    So what is this class FOR? A genuinely dead session, which does happen —
    the laptop hit one at 12:17 the same day and said so outright
    (`ownerville session dead — minting a new one`). That failure looks
    different: EVERY person fails, in a row, because no page renders at all.
    Three in a row is that shape and not the contention shape, which is why
    it is three IN A ROW rather than three in total. Expect it to stay quiet
    through a contention morning; that is correct, not a miss.

    Stopping is the RIGHT answer rather than a sad one, because it is now
    self-healing: the run aborts, and the next five-minute tick pre-flights
    the session (_ensure_ownerville_session), finds it dead, mints a fresh
    one before opening a browser, and works the cohort properly. Nobody has
    to be watching.
    """

    LIMIT = 3

    def __init__(self, where: str):
        self.where = where
        self.run = 0

    def ok(self) -> None:
        self.run = 0

    def bad(self, name: str) -> None:
        self.run += 1
        if self.run >= self.LIMIT:
            raise SessionLost(
                f"three people in a row failed the same way in the {self.where} "
                f"phase (last: {name}) — the OwnerVille session has almost "
                f"certainly died under this run. Stopping rather than spending "
                f"20 seconds per remaining person to learn it again; the next "
                f"tick mints a fresh session before it opens a browser.")


def _ownerville_session_alive() -> bool:
    """Is the SAVED OwnerVille session still live? Asked over plain HTTP,
    before any browser opens.

    Why this exists: on 2026-11-16 the LAPTOP opened a run against a stored
    session that was no longer good and said so -- `ownerville session dead
    -- minting a new one` -- and then could not do anything about it, because
    digi_docs' own re-mint CANNOT run from inside a report that is already
    driving a browser. It refuses, correctly, rather than start a nested
    sync_playwright, and the run was left holding cookies that no longer
    worked.

    NOT the Lucy 3 morning. That one failed 26 of 52 for a different reason
    entirely -- three processes contending for one machine's single
    OwnerVille session -- and this check would have passed it, rightly. See
    _Streak for why the counts invite the wrong story and the ORDER settles
    it. Do not reach for this function to explain a run whose failures are
    interleaved with successes.

    Asking BEFORE the browser opens is what makes the fix possible: at that
    point a mint is just a subprocess, with no playwright loop to nest inside.

    Cheap on purpose -- the send tick fires every five minutes and must not
    pay for a browser just to ask the question.

    BIASED TOWARDS "ALIVE". A wrong "dead" costs a 90-second mint and swaps
    the machine's OwnerVille identity; a wrong "alive" costs nothing we were
    not already paying. So it says dead only when it is looking at a login
    form, and anything it cannot read -- no cookies, a timeout, an odd
    response -- is alive.
    """
    try:
        import json as _json
        import requests
        from automations.shared.tableau_patchright import (
            OWNERVILLE_STORAGE_STATE)
        if not OWNERVILLE_STORAGE_STATE.exists():
            return False        # nothing saved at all IS the dead case
        state = _json.loads(OWNERVILLE_STORAGE_STATE.read_text())
        jar = {c["name"]: c["value"] for c in state.get("cookies", [])
               if "ownerville" in (c.get("domain") or "")}
        if not jar:
            return False
        r = requests.get("https://v2.ownerville.com/index.cfm",
                         cookies=jar, timeout=20, allow_redirects=True)
        body = (r.text or "").lower()
    except Exception:                                   # noqa: BLE001
        return True             # cannot tell -> do not act on a guess
    # A live session lands on a page carrying the rqst token; a dead one is
    # handed the login form. Judge on the form, not on the token's absence:
    # ownerville serves plenty of pages without one.
    looks_like_login = ('name="password"' in body or "type=\"password\"" in body)
    return not looks_like_login


def _mint_cooldown_path() -> str:
    import datetime as _dt
    return (f"output/logs/.digi-docs-minted-"
            f"{_dt.date.today().isoformat()}")


def _ensure_ownerville_session(dry: bool) -> str:
    """Mint a fresh OwnerVille session if the saved one is dead. Returns a
    note for the log, or "" if nothing was done.

    AT MOST ONCE EVERY 30 MINUTES. The tick fires twelve times an hour; if
    the probe above ever misjudges a live session as dead, the cooldown is
    what stops that becoming a mint every five minutes on a machine other
    reports are trying to use.
    """
    if dry:
        return ""
    import os
    import subprocess
    import sys
    import time
    path = _mint_cooldown_path()
    try:
        if os.path.exists(path) and (time.time() - os.path.getmtime(path)) < 1800:
            return ""
    except OSError:
        pass
    if _ownerville_session_alive():
        return ""
    print("-> saved ownerville session looks DEAD — minting one before the "
          "browser opens (a mint cannot run once a report is driving a "
          "browser)", flush=True)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write("minted\n")
    except OSError:
        pass
    try:
        r = subprocess.run(
            [sys.executable, "-m", "automations.shared.appstream_autorenew",
             "--ownerville-only"],
            capture_output=True, text=True, timeout=8 * 60)
    except Exception as e:                              # noqa: BLE001
        return f"ownerville mint could not run ({type(e).__name__})"
    tail = (r.stdout + r.stderr).strip().splitlines()
    last = tail[-1][:160] if tail else ""
    if r.returncode == 0:
        print(f"-> ownerville re-minted before the run: {last}", flush=True)
        return ""
    # NOT FATAL. The saved cookies may still work -- the probe is a guess and
    # the browser is the real judge -- so say so and let the run try.
    return f"ownerville mint failed ({last})"


def _office_settings(args):
    """The bundle answers for the office this run is for.

    Alphalete is the default because it is the office the constants were
    written for, not because defaulting is safe -- for any other office
    `for_office` refuses until somebody has run the setup question on that
    office's own computer, which is the only place the real bundle labels
    can be read.
    """
    from automations.digi_docs import office_config as OC
    key = (getattr(args, "office", "") or "").strip().lower() or OC.HOUSE
    s = OC.for_office(key)
    print(f"office: {s.office} · campaign {s.campaign!r} · "
          f"bundle type {s.bundle_type!r}", flush=True)
    return s


def _phases(args) -> int:
    """Add every rep, then send every bundle — batched, never a full cycle per
    person. The two phases live on different pages, so interleaving pays the
    expensive transition once per rep instead of once; the Show All filter is
    flipped once at the top; and if the send phase dies halfway, everyone still
    EXISTS in OwnerVille rather than the roster being half-added."""
    from automations.digi_docs import ownerville as ov

    do_add = args.add_only or args.both
    do_send = args.send_only or args.both
    try:
        ws, values = _open_tab(args.tab)
    except Exception as e:                                  # noqa: BLE001
        if not _sheet_busy_is_a_skip(args, e):
            raise
        return 0
    _mark_sheet_busy(False)
    cands = roster.candidates(values, ws.title)
    send = roster.to_send(cands)
    if args.only:
        want = args.only.strip().lower()
        send = [c for c in send if want in c.name.lower()]
        if len(send) != 1:
            print(f"⛔ --only {args.only!r} matched {len(send)} people "
                  f"({[c.name for c in send][:4]}) — expected exactly one. "
                  "Refusing: a scoped run that silently widens is the whole "
                  "thing --only exists to prevent.")
            return 1
        print(f"--only {send[0].name}")
    if getattr(args, "employee_id", "") and not args.only:
        print("⛔ --employee-id answers WHICH of two same-named people to add, "
              "so it only means anything for one person. Use it with --only.")
        return 1
    _flag_terminated(send)
    dry = not args.live
    if not dry:
        blocked = _not_live_yet()
        if blocked:
            print(f"\n⛔ {blocked}")
            print("   Running as a DRY RUN instead — nothing will be sent.")
            dry = True
    if not dry:
        from automations.digi_docs import slack_post as _sp
        _sp.clear_reported()
        _mark_did_work(False)

    # WHICH DAY IS THIS CHART FOR? Not "is it Monday" — that was only ever true
    # by coincidence, because the charts happen to be dated for Mondays (Megan
    # 2026-08-26). A chart dated for a Wednesday sends on that Wednesday with
    # nothing rescheduled. A chart with no readable date sends nobody.
    if args.today or args.due_now:
        before = len(send)
        send = roster.starting_today(send)
        print(f"charts dated today: {len(send)} of {before} on the tab")
        if not send:
            print("no chart is dated for today — nothing to do")
            _mark_quiet_day(True)
            if not dry and do_send:
                _manifest_all_sent([])
            return 0
        _mark_quiet_day(False)

    # WHICH CAMPAIGN, FROM THE OBCL (Megan 2026-11-30) -- see
    # config.COL_CAMPAIGN. Spectrum people are ADDED (under Charter) but never
    # sent a bundle; a blank/unknown Campaign is held out of both passes.
    att, spectrum, no_campaign = _split_by_campaign(send)
    args.held_no_campaign = len(no_campaign)
    if spectrum or no_campaign:
        print(f"campaign (OBCL): {len(att)} AT&T · {len(spectrum)} Spectrum "
              f"(Charter, Telecom commission grid) · {len(no_campaign)} "
              f"held, no Campaign picked")
    # BOTH CAMPAIGNS GET A BUNDLE (Megan 2026-11-30: "for digi docs on charter
    # (we do send them)"). Each person's own campaign, commission grid and
    # Set Status row come from _settings_for / _open_kw / _docs_kw.
    send = att + spectrum

    # WHO CHANGED CAMPAIGN SINCE THEIR BUNDLE (see MOVE_MAX_TRIES). Read off
    # everyone dated today, signed or not -- somebody who signed the Spectrum
    # papers and was then moved still owes the AT&T ones.
    moves = []
    if do_send and (args.due_now or args.only):
        everyone = [c for c in cands if c.eligible]
        if args.only:
            everyone = [c for c in everyone
                        if args.only.strip().lower() in c.name.lower()]
        if args.today or args.due_now:
            everyone = roster.starting_today(everyone)
        moves = _find_moves(everyone)
        for c, old in moves:
            print(f"campaign move: {c.name} — sent as "
                  f"{config.CAMPAIGN_WORD[old]}, OBCL now says "
                  f"{config.CAMPAIGN_WORD[c.campaign_kind]}")

    # The ADD pass takes everyone starting today, due or not: somebody starting
    # at 1pm still has to exist in OwnerVille by the time their 12:30 send comes
    # round. NOTE adding is itself a send: it mails the onboarding email.
    add_list = list(send)
    # EARLIEST START FIRST (2026-11-30). The add pass can be cut short -- see
    # _add_pass_should_yield -- so the people whose bundles are due soonest
    # must be the ones it reaches. A blank start time sorts last.
    add_list.sort(key=_by_send_time)
    no_time = []
    not_yet = []
    if args.due_now and do_send:
        # ON THAT OFFICE'S CLOCK. `--office` is already the ECO office key, so
        # a bundle for an office outside Central is due at ITS 30-minutes-before,
        # not a Central Lucy's (Megan, 2026-11-24).
        send, not_yet, no_time = roster.due_now(send, office_key=args.office)
        print(f"due now: {len(send)} · not yet: {len(not_yet)} · "
              f"no readable start time: {len(no_time)}")
        # See sent_ledger_path. Live only: a dry run sends nobody, so its
        # "sends" were never recorded and there is nothing to skip.
        if not dry:
            ledger = _sent_today()
            already = [c for c in send if _ledger_key(c.name) in ledger]
            if already:
                send = [c for c in send if _ledger_key(c.name) not in ledger]
                print(f"already sent today by an earlier tick: "
                      f"{len(already)} — not reopening them")
            # See RETIRED_RECHECK_MIN. Already alerted on, so held quietly.
            send, held = _hold_back_retired(send)
            if held:
                print(f"RETIRED in OwnerVille, checked under "
                      f"{RETIRED_RECHECK_MIN} min ago — not holding up the "
                      f"others: {', '.join(c.name for c in held)}")
        for c in not_yet:
            at = roster.send_due_at(c, args.office)
            # %-I is Mac-only; this has to run on Windows too.
            when = f"{(at.hour % 12) or 12}:{at.minute:02d}" if at else "?"
            print(f"  · {c.name}: starts {c.start_time}, sends at {when}")

    print(f"\n{ws.title}: {len(send)} to work "
          f"({'DRY RUN' if dry else 'LIVE'})\n")

    added, done, refused = [], [], []
    # No campaign picked = not added anywhere and nothing sent, said by name so
    # somebody picks one; the next tick after they do picks the person up.
    # ONE POST FOR ALL OF THEM (2026-12-14): the whole column was blank that
    # morning, and one post per person was 60+ in a minute -- Slack started
    # hiding Lucy's messages in the office channel.
    lines = []
    for c in no_campaign:
        why = (f"Campaign says {c.campaign!r}" if c.campaign.strip()
               else "no Campaign picked")
        lines.append(f"{c.name}: {why} on the OBCL — not added to "
                     f"OwnerVille and no Digi Docs until it says AT&T or "
                     f"Spectrum")
    head, need = _campaign_heads_up(ws.title, getattr(args, "office", ""))
    _refuse_together(refused, lines, dry,
                     what=f"no Campaign picked on {ws.title}",
                     need=need, head=head)
    # Somebody whose start time we cannot read is NEVER sent on a guess, and
    # never silently dropped either -- they go in refused, so the channel names
    # them and a person can put a time in the cell.
    #
    # THIS HAS TO COME BEFORE THE EARLY RETURN BELOW. It did not, and the first
    # --due-now probe (2026-08-26) showed why: when nobody else was due the run
    # returned before recording these, so a person with a blank Start Time was
    # dropped in silence on every tick — the exact failure this report spent the
    # afternoon eliminating everywhere else.
    # A MISSING COLUMN IS ONE PROBLEM, NOT THIRTY. On 2026-08-26 the header on
    # Raf's tab was renamed from "Start Time" to "Trainer" while the 1:00 values
    # stayed underneath, and every person on it came back "no readable Start
    # Time ('')" — thirty identical lines that read like thirty blank cells
    # somebody had to chase, when the fix was one header. Say which it is.
    no_col = [c for c in no_time if not c.start_col]
    blank = [c for c in no_time if c.start_col]
    if no_col:
        _refuse(refused,
                f"the {config.COL_START_TIME!r} column is not on this tab — "
                f"{len(no_col)} people cannot be scheduled until it is back",
                dry)
    _refuse_together(refused,
                     [f"{c.name}: no readable Start Time ({c.start_time!r})"
                      for c in blank], dry,
                     what=f"no readable Start Time on {ws.title}",
                     need="put their time in the Start Time column. Lucy "
                          "sends their documents on her next pass after that.")

    # NOTHING DUE -> DON'T OPEN A BROWSER. The send tick fires through the
    # whole day, and most of those firings have nobody due yet. Opening
    # OwnerVille to discover that would be a session churned every few minutes
    # on the same machine the headshots tick is already driving — the exact
    # collision separate profiles only half-protect against. The Sheet read
    # above is enough to know there is no work.
    #
    # ...UNLESS A SEND IS MINUTES AWAY (2026-11-30). Then take OwnerVille NOW
    # and hold it until they are due. A reservation cannot interrupt a run
    # that already has the session, and on start days a two-hour report
    # (captainship drafts held it ~10:30-12:50 that day) could slip in during
    # the gap between ticks and make every send wait behind it. Holding the
    # session idle for at most PREWARM_MIN costs other jobs a few minutes; a
    # missed start time costs a new start their first-day paperwork.
    hold_for = []
    if args.due_now and do_send and not send and not do_add and not dry:
        hold_for = _due_within(not_yet, PREWARM_MIN,
                               office_key=getattr(args, "office", "") or "")
        if hold_for:
            print(f"{len(hold_for)} bundle(s) due within {PREWARM_MIN} min "
                  f"({', '.join(c.name for c in hold_for[:3])}"
                  f"{'…' if len(hold_for) > 3 else ''}) — taking OwnerVille "
                  f"now and holding it until they are due", flush=True)
    quiet = not send and not moves      # a campaign move needs OwnerVille too
    if args.due_now and do_send and quiet and not do_add and not hold_for:
        print("nobody is due yet — not opening OwnerVille")
        # Nobody due, nobody still waiting on a later start time, nobody
        # refused = everyone on today's chart is already on this machine's
        # sent ledger. That IS delivered; say so, or a clean re-run after a
        # killed pass leaves the ticket open on "nothing can confirm it
        # delivered" (2026-11-09).
        if not dry and not not_yet and not refused:
            _manifest_all_sent([c.name for c in add_list])
        return _write_back(args, ws, send, added, done, refused,
                           tinted_dry=dry, do_send=do_send, fatal="")
    # `fatal` is what makes the WORST case the loudest one. Everything below
    # already survives one rep failing, but a session that won't open, or a
    # browser that dies mid-batch, threw straight past the Slack post — so the
    # run where NOBODY got their documents was the one run that told nobody.
    # Only the Hub card went red. Catch it, and fall through to the write-back
    # so the channel still hears about it.
    fatal = ""
    # BEFORE THE BROWSER, NOT DURING IT. See _ensure_ownerville_session: a
    # dead session is only fixable here, because once ov.session() below is
    # driving a browser the mint can no longer start.
    # WHOSE BUNDLE, decided ONCE and before anything opens. for_office
    # raises for an office nobody has asked, and that has to stop the run
    # rather than fall through to the house answers: the bundle list is per
    # campaign, so the wrong one is a different contract mailed to a real
    # person with no unsend.
    try:
        settings = _office_settings(args)
    except Exception as e:                          # noqa: BLE001
        _refuse(refused, str(e), dry)
        return _write_back(args, ws, send, added, done, refused,
                           tinted_dry=dry, do_send=do_send,
                           fatal=f"{type(e).__name__}")
    mint_note = _ensure_ownerville_session(dry)
    if mint_note:
        _refuse(refused, mint_note, dry, alert=False)
    try:
        _work(ov, page_ctx=ov.session(headless=not dry), do_add=do_add,
              do_send=do_send, send=send, add_list=add_list, dry=dry,
              added=added, done=done, refused=refused, args_ns=args, ws=ws,
              settings=settings, hold_for=hold_for, moves=moves)
    except Exception as e:                          # noqa: BLE001
        fatal = f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"
        print(f"\n⛔ the run stopped before it finished — {fatal}")

    return _write_back(args, ws, send, added, done, refused, tinted_dry=dry,
                       do_send=do_send, fatal=fatal)


def _tint_now(ws, c, dry, color=None) -> None:
    """Green this ONE person's cell, the moment their bundle went.

    Megan 2026-09-21 and again 2026-09-28: "nothing is going green/sent on the
    OBCL yet?" while a batch was half done. The end-of-run tint is one Sheets
    write for everybody, which is cheap — but a pass working through eighteen
    people takes twenty minutes, and for all of it the board says nobody was
    sent. The office reads that board to know who still needs chasing, so it
    has to keep up with the sending, not with the run.

    Best-effort and silent: the end-of-run tint still paints everyone who was
    sent, so a failure here costs nothing but the live update. A bundle that
    went out must never be reported as not sent because a cell would not
    colour. [[feedback_green_means_delivered]]
    """
    if ws is None or dry:
        return
    try:
        from automations.digi_docs import mark
        mark.tint(ws, [c], dry_run=False, color=color)
    except Exception as e:                              # noqa: BLE001
        print(f"     (cell not tinted yet for {c.name}: {type(e).__name__} "
              f"— the end-of-run tint will catch it)")


def _by_send_time(c):
    """Sort key: earliest send moment first, unreadable start times last."""
    import datetime as _dt
    try:
        at = roster.send_due_at(c)
    except Exception:                                       # noqa: BLE001
        at = None
    return (at is None, at or _dt.time(0, 0))


#: How far ahead of a due send the tick takes OwnerVille and holds it.
PREWARM_MIN = 10


def _due_within(pending, minutes: int, *, office_key: str = "") -> list:
    """The people in `pending` whose send moment falls within the next
    `minutes` (on the office's clock), not yet sent by this machine today."""
    import datetime as _dt
    soon = _dt.datetime.now() + _dt.timedelta(minutes=minutes)
    try:
        due, _later, _no_time = roster.due_now(list(pending), now=soon,
                                               office_key=office_key)
    except Exception:                                       # noqa: BLE001
        return []           # can't tell = don't hold OwnerVille for nobody
    sent = _sent_today()
    return [c for c in due if _ledger_key(c.name) not in sent]


def _wait_until_due(hold_for, send, *, office_key: str = "",
                    max_wait_s: int = (PREWARM_MIN + 2) * 60,
                    _sleep=None) -> None:
    """Hold here (OwnerVille already taken) until somebody in `hold_for` is
    due, then move every now-due person onto `send` IN PLACE -- the caller
    reads the same list afterwards for tinting and the Slack summary."""
    import time as _time
    sleep = _sleep or _time.sleep
    waited = 0
    while True:
        due, _later, _nt = roster.due_now(list(hold_for), office_key=office_key)
        if due or waited >= max_wait_s:
            break
        sleep(20)
        waited += 20
    have = {c.name for c in send}
    send.extend(c for c in due if c.name not in have)


def _split_by_campaign(cands) -> tuple:
    """(AT&T, Spectrum, held) off each person's OBCL Campaign cell.

    AT&T goes on exactly as before (added under RES-AT&T, then sent the
    bundle). Spectrum is added under Charter and sent the same bundle with the
    Telecom commission grid (config.SPECTRUM_COMMISSION). Blank or anything
    else is held
    out of BOTH passes, because adding mails that campaign's onboarding email
    and a wrong guess cannot be taken back. See config.COL_CAMPAIGN."""
    att, spectrum, held = [], [], []
    for c in cands:
        kind = getattr(c, "campaign_kind", "att")
        (att if kind == "att" else spectrum if kind == "spectrum"
         else held).append(c)
    return att, spectrum, held


def _settings_for(ov, c, settings):
    """The office's add/send settings for this person. A Spectrum row gets
    the Charter campaign and the Telecom commission grid; bundle type and
    bundle are the same as AT&T's (Megan 2026-11-30: "it's all the same up to
    this point but for charter we choose telecom")."""
    if getattr(c, "campaign_kind", "att") != "spectrum":
        return settings
    import dataclasses
    return dataclasses.replace(ov.bundle_settings(settings),
                               campaign=config.SPECTRUM_CAMPAIGN,
                               commission=tuple(config.SPECTRUM_COMMISSION))


def _is_spectrum(c) -> bool:
    return getattr(c, "campaign_kind", "att") == "spectrum"


def _docs_kw(c) -> dict:
    """Charter's digital-doc row is 4B COMPLIANCE. Empty for AT&T, so every
    AT&T call reads exactly as it always has."""
    return {"row": config.SPECTRUM_DOCS_ROW} if _is_spectrum(c) else {}


def _open_kw(c) -> dict:
    return ({"campaign": config.SPECTRUM_CAMPAIGN} if _is_spectrum(c)
            else {})


def _start_charter_bg(page, c, refused, dry) -> None:
    """Right after a Spectrum rep lands on Charter, tick Charter's Background
    Check box so OwnerVille starts looking for the Sterling result (Megan
    2026-11-30: "each time someone is added to charter - that this BG check
    gets ticked"). AT&T rows and dry runs: nothing. A box that will not tick
    costs only itself -- named in the summary, and the hourly OBCL sweep
    (obcl_ov_sweep.run._charter_bg_start) tries again."""
    if dry or getattr(c, "campaign_kind", "att") != "spectrum":
        return
    try:
        from automations.obcl_ov_sweep import config as swc
        from automations.obcl_ov_sweep import owner_submit
        bo, bd = owner_submit.start_bg_check(
            page, c.name, campaign=config.SPECTRUM_CAMPAIGN,
            dry_run=not swc.CHARTER_BG_START_LIVE)
    except Exception as e:                                  # noqa: BLE001
        bo, bd = "refused", f"{c.name}: {type(e).__name__}: {e}"
    print(f"  CHARTER BG START {bo.upper()}: {bd}", flush=True)
    if bo == "refused":
        _refuse(refused, f"{c.name}: added to Charter, but the Background "
                         f"Check box was not ticked ({bd.split(': ', 1)[-1]}). "
                         f"The hourly OBCL sweep will try again.",
                dry, alert=False)
    vo, vd = _charter_verify(page, c, dry)
    if vo == "refused":
        _refuse(refused, f"{c.name}: added to Charter, but Phone/Email Verify "
                         f"were not ticked ({vd.split(': ', 1)[-1]}). The send "
                         f"and the hourly OBCL sweep will try again.",
                dry, alert=False)


# CHARTER PHONE + EMAIL VERIFY GO IN WITH THE ADD (Megan 2026-12-07: "When
# Spectrum reps are added to Ownerville, we should be checking already the
# phone verify as well as the email verify, and then saving those changes. And
# that means that our OBCL should be marked that those 2 columns were done if
# they've been sent their digital documents"). Until then they were ticked only
# by the hourly sweep, and only once Sterling said Passed -- so Airyana Zabka
# had her bundle and two red Required Action rows. Ticked right after the add
# and again after the bundle (a rep added on an earlier pass), and the OBCL's
# Phone Verify / Email Verify boxes are ticked the moment OwnerVille has them.
VERIFY_TICKED = ("Phone Verify", "Email Verify")


def _charter_verify(page, c, dry) -> tuple:
    """owner_submit.verify_contact for one Spectrum rep on Charter. Never
    raises: ('refused', why) instead."""
    try:
        from automations.obcl_ov_sweep import config as swc
        from automations.obcl_ov_sweep import owner_submit
        vo, vd = owner_submit.verify_contact(
            page, c.name, campaign=config.SPECTRUM_CAMPAIGN,
            dry_run=dry or not swc.CHARTER_VERIFY_LIVE)
    except Exception as e:                                  # noqa: BLE001
        vo, vd = "refused", f"{c.name}: {type(e).__name__}: {e}"
    print(f"  CHARTER VERIFY {vo.upper()}: {vd}", flush=True)
    return vo, vd


def _tick_obcl_verify(ws, c, dry) -> None:
    """Tick the OBCL's Phone Verify + Email Verify boxes for ONE Spectrum rep
    whose OwnerVille sections now read COMPLETED. Found by NAME on the tab as
    it is now (rows move all day) and by header LABEL; only an unticked box is
    written. Best-effort: the hourly sweep ticks them from OwnerVille too."""
    if ws is None or dry:
        return
    try:
        from automations.digi_docs import mark
        from automations.digi_docs.roster import _header_above
        fresh = mark._rows_as_they_are_now(ws, [c])
        if not fresh:
            return
        row = fresh[0].row
        values = ws.get_all_values()
        heads = [h.strip().lower() for h in (_header_above(values, row) or [])]
        cur = values[row - 1] if row - 1 < len(values) else []
        cells = []
        for label in VERIFY_TICKED:
            if label.lower() not in heads:
                print(f"     (no {label!r} column above row {row} — not "
                      f"ticking it for {c.name})")
                continue
            i = heads.index(label.lower())
            now = (cur[i] if i < len(cur) else "").strip().upper()
            if now != "TRUE":
                cells.append({"range": gspread_a1(row, i + 1),
                              "values": [[True]]})
        if cells:
            ws.batch_update(cells, value_input_option="USER_ENTERED")
            print(f"     OBCL: ticked {len(cells)} verify box(es) for "
                  f"{c.name} (row {row})")
    except Exception as e:                                  # noqa: BLE001
        print(f"     (OBCL verify boxes not ticked for {c.name}: "
              f"{type(e).__name__} — the hourly sweep will catch it)")


def gspread_a1(row: int, col: int) -> str:
    from gspread.utils import rowcol_to_a1
    return rowcol_to_a1(row, col)


def _charter_attest(page, c, dry) -> list:
    """After a Charter bundle: make sure the Background Check box is ticked,
    and Phone Verify + Email Verify (see VERIFY_TICKED). Returns what is
    ticked, like tick_attestations; raises with .ticked/.missed so the caller
    names the box for a person to tick by hand."""
    from automations.obcl_ov_sweep import config as swc
    from automations.obcl_ov_sweep import owner_submit
    ticked, missed = [], []
    bo, bd = owner_submit.start_bg_check(
        page, c.name, campaign=config.SPECTRUM_CAMPAIGN,
        dry_run=dry or not swc.CHARTER_BG_START_LIVE)
    print(f"  CHARTER BG START {bo.upper()}: {bd}", flush=True)
    if bo == "refused":
        missed.append("Background Check (Charter)")
    else:
        ticked.append("Background Check (Charter)")
    vo, vd = _charter_verify(page, c, dry)
    if vo in ("verified", "already"):
        ticked.extend(VERIFY_TICKED)
    elif vo != "would verify":
        missed.extend(VERIFY_TICKED)
    if missed:
        err = RuntimeError(bd if bo == "refused" else vd)
        err.ticked, err.missed = ticked, missed
        raise err
    return ticked


def _add_pass_should_yield(add_list, *, office_key: str = "",
                           dry: bool = False) -> list:
    """Who in this cohort is already DUE a bundle that this machine has not
    sent today -- non-empty means an add-only pass should stop now.

    WHY (2026-11-30, D2D OBCL 11.30, 95 people): the 10:30 add pass is a
    digi_docs.run process, and the five-minute send tick skips while one is
    running. That pass took until 12:19 and was still going when it was
    killed, so the 12:00 starters -- already in the classroom -- had no
    bundles at all. Adding is only a head start: the send tick adds anybody
    still missing as it reaches them. So once a send is due, the add pass
    hands over instead of holding everyone's paperwork hostage to its own
    progress. A failure to tell is "keep adding" -- the old behaviour."""
    try:
        due, _later, _no_time = roster.due_now(list(add_list),
                                               office_key=office_key)
    except Exception:                                       # noqa: BLE001
        return []
    if not dry:
        sent = _sent_today()
        due = [c for c in due if _ledger_key(c.name) not in sent]
    return due


def _work(ov, *, page_ctx, do_add, do_send, send, add_list, dry,
          added, done, refused, args_ns=None, ws=None, settings=None,
          hold_for=(), moves=()):
    """The two phases. Split out only so the caller can wrap the whole thing
    in one try/except without burying the loops inside it.

    `add_list` is the whole cohort and `send` is only who is DUE — they are
    different lists now that each person's bundle goes 30 minutes before
    their own start time. Adding is NOT free -- it mails the onboarding email
    for the campaign the person lands on (Megan 2026-08-31) -- but adding late
    is worse: somebody starting at 1pm has to exist in OwnerVille before their
    12:30 send comes round."""
    created = []                # people this run put INTO OwnerVille
    handed_over = False         # the add pass stopped early for the send tick
    with page_ctx as page:
        if hold_for:
            # OwnerVille is ours now -- wait here for their send moment.
            _wait_until_due(hold_for, send,
                            office_key=getattr(args_ns, "office", "") or "")
            print(f"  holding done — {len(send)} due now", flush=True)
        if do_add:
            print("PHASE: add reps")
            # ONE roster read for the cohort instead of a whole-site search per
            # person (~2 min each: two runs died on their timeout partway on
            # 2026-08-31). It is only trusted when the read PROVED it was
            # complete against the table's own entry count — a partial read
            # reports real people as absent, and since adding MAILS them their
            # onboarding email, absent-when-wrong is a duplicate welcome to a
            # real person. Not complete, or empty, means fall straight back to
            # asking per person, which is slow and right.
            #
            # THE WHOLE-LIST READ CANNOT WORK, SO IT IS NOT ATTEMPTED
            # (2026-09-21). View Progress is a SERVER-SIDE table: the browser
            # only ever holds the one 25-row page OwnerVille sends, and it
            # ignores the page-size menu (roster_probe). Every run since 8/31
            # read 24 rows, said INCOMPLETE, and fell back to per-person
            # anyway — after spending minutes walking every campaign first.
            # Per-person is the path that works, so go straight to it.
            roster, trust = set(), False
            print("  checking each person in OwnerVille individually",
                  flush=True)
            parked_add, retried_add = [], set()
            streak_add = _Streak("add")
            for c in _retry_pass(add_list, parked_add):
                # HAND OVER TO THE SEND TICK once anybody's bundle is due --
                # an add-only pass only. See _add_pass_should_yield.
                if not do_send:
                    owed = _add_pass_should_yield(
                        add_list, dry=dry,
                        office_key=getattr(args_ns, "office", "") or "")
                    if owed:
                        handed_over = True
                        print(f"  ⏭ {len(owed)} bundle(s) are due now "
                              f"({', '.join(x.name for x in owed[:3])}"
                              f"{'…' if len(owed) > 3 else ''}) -- stopping the "
                              f"add pass so the send tick can run; it adds "
                              f"anyone still missing as it sends", flush=True)
                        break
                try:
                    if trust and ov.present(roster, c.name):
                        print(f"  {c.name}: already in OwnerVille")
                        streak_add.ok()
                        continue
                    outcome = ov.add_sales_rep(
                        page, c.name, dry_run=dry,
                        settings=_settings_for(ov, c, settings),
                        employee_id=getattr(args_ns, "employee_id", "") or None,
                        # A RETRY ALWAYS RE-CHECKS. known_absent skips the "is
                        # this person already here?" lookup, which is only safe
                        # the first time: the attempt we are retrying may have
                        # timed out AFTER submitting, and adding somebody twice
                        # mails them a second onboarding email that cannot be
                        # taken back.
                        known_absent=trust and c.name not in retried_add)
                    if outcome in ("added", "dry"):
                        added.append(c.name)
                    if outcome == "added":
                        _start_charter_bg(page, c, refused, dry)
                    streak_add.ok()
                except ov.Refused as e:
                    # SECOND SWEEP: CREATE THE PERSON, THEN ADD THEM (Megan
                    # 2026-09-14: "that 11am needs a 2nd sweep to add the
                    # missing people and then they will get sent on time").
                    #
                    # "not in the Add Sales Rep employee list" means the picker
                    # cannot offer them because OwnerVille has no employee
                    # record for them at all. On 9/14 that was fifteen of
                    # forty-eight, and it was only discovered thirty minutes
                    # before each person's own start — far too late for anyone
                    # to fix by hand before the bundle was due.
                    #
                    # IT HAPPENS HERE, INSIDE THE 11:00 PASS, not as a separate
                    # job afterwards. A second job is a second thing that can
                    # not run, and the whole point is that the person exists
                    # before their 12:30 send comes round. Create, then retry
                    # the add immediately, so by the time this pass ends they
                    # are on the campaign like everybody else.
                    #
                    # CREATING IS A SEND. The form mails them their account,
                    # exactly as adding mails the onboarding email — which is
                    # why this runs at 11:00, a people-facing hour, and never
                    # in the 4am batch.
                    # NEVER REPORT THE SYMPTOM WE JUST ACTED ON (Megan
                    # 2026-09-14, reading the summary: "the not being in the
                    # add sales rep employee list shouldn't happen as you
                    # should add them"). Exactly so. Once this pass creates
                    # missing people, "not in the Add Sales Rep employee list"
                    # is no longer an outcome — it is the trigger. If a name
                    # still lands in the summary, the reader has to be told
                    # what failed about CREATING them, not re-told the thing
                    # that started it.
                    if "add sales rep" not in str(e).lower():
                        _refuse(refused, str(e), dry, alert=False)
                        continue
                    if dry:
                        _refuse(refused,
                                f"{c.name}: not in OwnerVille — a live run "
                                f"would create them here", dry, alert=False)
                        continue
                    try:
                        _create_missing(ov, page, c)
                    except Exception as ce:                 # noqa: BLE001
                        # `ce` already names the person and says what to do
                        # about them -- see new_rep's refusals. Prefixing the
                        # name again gave "Billy Garvin: is not in OwnerVille
                        # and could not be created -- no email on the board",
                        # which says the same thing twice and still leaves the
                        # reader to work out what to type where.
                        _record_retired(c.name, ce)
                        _refuse(refused,
                                f"{ce} No documents have gone out to them.",
                                dry, alert=False)
                        continue

                    created.append(c.name)
                    try:
                        outcome = ov.add_sales_rep(
                            page, c.name, dry_run=dry, known_absent=False,
                            settings=_settings_for(ov, c, settings))
                        if outcome in ("added", "dry", "exists"):
                            added.append(c.name)
                        if outcome == "added":
                            _start_charter_bg(page, c, refused, dry)
                    except ov.Refused as e2:
                        # Created but not addable yet. Say so plainly: the
                        # record now exists, so the five-minute send tick will
                        # pick them up on its own once the directory catches
                        # up, and a human re-running this would only risk a
                        # duplicate.
                        _refuse(refused,
                                f"{c.name}: created in OwnerVille, but the "
                                f"campaign picker has not caught up yet "
                                f"({e2}). The send tick will add them.",
                                dry, alert=False)
                    except Exception as e2:                 # noqa: BLE001
                        # ONE PERSON'S PAGE MUST NOT END THE ADD, here too. An
                        # error raised inside an `except` block skips the
                        # handler below, so on 2026-12-28 one slow page right
                        # after creating Homer Cerda Jr ended the 10:30 pass on
                        # person 11 of 62. Their record exists now; the second
                        # look re-checks before it adds, so nobody is mailed
                        # twice.
                        if not _park_or_refuse(e2, c, parked_add, retried_add,
                                               refused, dry, what="add"):
                            _refuse(refused,
                                    f"{c.name}: created in OwnerVille, but not "
                                    f"on the campaign yet "
                                    f"({type(e2).__name__}: "
                                    f"{(str(e2).splitlines() or [''])[0][:110]}). "
                                    f"The send tick will try again before "
                                    f"their start.",
                                    dry, alert=False)
                except Exception as e:                      # noqa: BLE001
                    # ONE PERSON'S PAGE MUST NOT END THE ADD (2026-09-28). The
                    # send loop has had this since 8/25; the add loop caught
                    # only its own Refused, so a bare "TimeoutError:
                    # Locator.wait_for: Timeout 20000ms exceeded" in the Add
                    # Sales Rep picker killed the 10:30 pass on its FIRST
                    # person and left all 53 unadded — nobody got their
                    # onboarding email and every send tick then had to add,
                    # create and send inside somebody's last 30 minutes.
                    if _transient(e):
                        streak_add.bad(c.name)
                    if _park_or_refuse(e, c, parked_add, retried_add, refused,
                                       dry, what="add"):
                        continue
                    _refuse(refused,
                            f"{c.name}: {type(e).__name__}: "
                            f"{str(e).splitlines()[0][:110]} — not added here; "
                            f"the send tick will try again before their start.",
                            dry, alert=False)

        if created:
            print(f"  created {len(created)} employee record(s) in "
                  f"OwnerVille: {', '.join(created)}")

        if do_add and handed_over:
            # A PASS THAT HANDED OVER DID NOT CHECK EVERYONE, so it cannot say
            # "N/N in OwnerVille" (its dry run on 11/30 would have posted
            # 76/76 having looked at nobody). The send tick's own thread
            # reports each person as it goes.
            #
            # BUT WHOEVER IT ALREADY FAILED IS STILL SAID (Megan 2026-12-14:
            # "anyone unable to be added should show up as an alert"). Until
            # then a handed-over pass posted nothing, so those people surfaced
            # only at their own send time. Blank-Campaign people are left out:
            # they already had their own one post this morning.
            print("  (add summary not posted: the add pass handed over to "
                  "the send tick before checking everyone)")
            try:
                from automations.digi_docs import slack_post
                slack_post.post_add_failures(
                    [r for r in refused if not _is_campaign_hold(r)],
                    dry_run=dry, names=[c.name for c in add_list])
            except Exception as e:                          # noqa: BLE001
                print(f"  (add failures not posted: {type(e).__name__}: "
                      f"{str(e)[:90]})")
        elif do_add:
            # ONE post for the whole pass (Megan 2026-09-14). The count is the
            # thing a reader actually wants at 10:30 -- "are my people going to
            # get their documents" -- and the names only matter for whoever
            # did not make it.
            try:
                from automations.digi_docs import slack_post
                # Held-for-no-Campaign people are in `refused` but not in
                # add_list, so they count in the total too: "46/48" with two
                # named as not added is the true picture.
                held = int(getattr(args_ns, "held_no_campaign", 0) or 0)
                ready = len(add_list) + held - len(refused)
                slack_post.post_add_summary(
                    ready, len(add_list) + held,
                    [r for r in refused], dry_run=dry,
                    names=[c.name for c in add_list],
                    spectrum=sum(1 for x in add_list
                                 if getattr(x, "campaign_kind", "att")
                                 == "spectrum"))
            except Exception as e:                          # noqa: BLE001
                print(f"  (add summary not posted: {type(e).__name__}: "
                      f"{str(e)[:90]})")

        if do_send:
            print("\nPHASE: send bundles")
            # NO top-level Show All flip. The first probe on Lucy 3 died here
            # (2026-08-25): the filter lives on View Progress, and at this point
            # the session is still on whatever page it opened, so there was
            # nothing to click. find_rep already widens to Show All per search
            # when a rep isn't in the default 3-week window -- which is the
            # proven path and the one a just-added rep needs anyway.
            parked_send, retried_send = [], set()
            streak_send = _Streak("send")
            for c in _retry_pass(send, parked_send):
                tab = None
                blipped = False
                try:
                    try:
                        modal, matched = ov.open_set_status(
                            page, c.name, **_open_kw(c))
                    except ov.Refused as miss:
                        # ADD THE STRAGGLERS (Megan 2026-09-07: "we need to
                        # correct the issue").
                        #
                        # THE GAP. The add pass runs ONCE, at 11:00. The send
                        # pass ticks every five minutes all day. So anybody
                        # whose row reaches the chart after 11:00 is never
                        # added to OwnerVille at all — and then, thirty minutes
                        # before they start, the send finds nothing and refuses
                        # them. On 2026-09-07 that was Brittany Brandon: absent
                        # from the 11:00 log entirely, not added, not refused,
                        # simply never attempted, and by the time it showed up
                        # as "not found in OwnerVille" she was half an hour
                        # from her start time.
                        #
                        # A person who is not there is not a failure to report,
                        # it is an add we have not done yet. Do it, then carry
                        # on to their bundle in the same pass.
                        if "not found in OwnerVille" not in str(miss):
                            raise
                        print(f"  ↻ {c.name}: not in OwnerVille yet — adding "
                              f"now (reached the chart after the add pass)")
                        # known_absent=True on purpose: open_set_status just
                        # searched RES-AT&T and came back empty, so re-walking
                        # the same page would only cost another page load.
                        #
                        # THE DUPLICATE-EMAIL GUARD IS OWNERVILLE'S OWN PICKER.
                        # Adding mails the onboarding email, so a wrong "absent"
                        # would mail somebody twice. OV does not offer a rep who
                        # is already on the campaign, so that case refuses here
                        # with "not in the Add Sales Rep employee list" instead
                        # of sending — which is exactly what SHOULD happen for
                        # someone like Zahra Muhsen, who was in OwnerVille but
                        # unfindable by name.
                        # AND IF THEY DO NOT EXIST AT ALL, CREATE THEM
                        # (Megan 2026-09-14: "will there be another pass after
                        # 11 to add them? Or will someone just need to manually
                        # add them?").
                        #
                        # There was not, and that made the alert's own promise
                        # false: it told the office that fixing the board meant
                        # Lucy would pick the person up, when only the 10:30
                        # pass could create anybody and it had already run. An
                        # email typed in at 11:05 would have sat there all day.
                        #
                        # Now every tick can create, so the promise holds for
                        # anyone fixed before their start — which is exactly
                        # what the alert says, and what people will act on.
                        try:
                            outcome = ov.add_sales_rep(
                                page, c.name, dry_run=dry, known_absent=True,
                                settings=_settings_for(ov, c, settings))
                        except ov.Refused as none_such:
                            if ("add sales rep" not in str(none_such).lower()
                                    or dry):
                                raise
                            print(f"  ↻ {c.name}: no OwnerVille record at all "
                                  f"— creating them now")
                            _create_missing(ov, page, c)
                            created.append(c.name)
                            outcome = ov.add_sales_rep(
                                page, c.name, dry_run=dry, known_absent=False,
                                settings=_settings_for(ov, c, settings))
                        if outcome in ("added", "dry", "exists"):
                            added.append(c.name)
                        if outcome == "added":
                            _start_charter_bg(page, c, refused, dry)
                        # LET A BRAND-NEW REP SETTLE (2026-09-28). Breija Smith
                        # and Ammi Rojas were both added seconds earlier and
                        # then failed inside the portal — one on "no clickable
                        # 'Get Documents for Selected Bundle'", the other on a
                        # 20s wait — and both went through on the next tick.
                        # Baker Al Mutlaq did the same on 9/14. OwnerVille
                        # needs a moment before a just-added rep's documents
                        # page is real. A pause cannot double-send; retrying
                        # the generate could, so this waits instead.
                        page.wait_for_timeout(SETTLE_AFTER_ADD_MS)
                        # ONE retry, never a loop: if they still cannot be
                        # found after being added, that is a real refusal.
                        modal, matched = ov.open_set_status(
                            page, c.name, **_open_kw(c))
                    state = ov.docs_row_state(modal, **_docs_kw(c))
                    sendable = getattr(ov.config, "DOCS_SENDABLE_STATES",
                                       (ov.config.DOCS_NEEDED_STATE,))
                    # PENDING: ASK THE ROW, NOT THE CHIP (2026-10-05). Five
                    # people sat in the corrections thread as "needs a person"
                    # because the chip cannot say whether a bundle went. The
                    # opened row can — see ownerville.docs_generated.
                    if state == "PENDING" and hasattr(ov, "docs_generated"):
                        gen, body = ov.docs_generated(modal, page,
                                                      **_docs_kw(c))
                        print(f"    Onboarding Documents row: "
                              f"{body[:160] or '(would not open)'}")
                        if gen is False:
                            print(f"  ↻ {c.name}: PENDING, but OwnerVille "
                                  f"says no doc was generated — sending")
                            state = ov.config.DOCS_NEEDED_STATE
                        elif gen is True:
                            # A bundle exists: out, awaiting signature. Not
                            # ours to chase and not a blocked person.
                            print(f"  · {c.name}: skipped — a bundle already "
                                  f"exists (PENDING signature)")
                            if _ledger_key(c.name) not in _sent_today():
                                from automations.digi_docs import mark as _mk
                                _tint_now(ws, c, dry,
                                          color=_mk.PENDING_GREEN)
                            continue
                        # None: the row would not open. Fall through and
                        # report it exactly as before — never send on a guess.
                    if state not in sendable:
                        shown = state or "unreadable"
                        done_states = getattr(ov.config, "DOCS_DONE_STATES",
                                              ("COMPLETED",))
                        if shown in done_states:
                            # Finished. Nothing owed, nothing to say.
                            print(f"  · {c.name}: skipped — Onboarding "
                                  f"Documents is {shown}")
                        else:
                            # RECORDED, NOT PAGED. Any other state — PENDING
                            # above all — used to make a person invisible, so
                            # it has to be reported. But NOT one Slack alert
                            # each: the send pass is a five-minute tick and
                            # there are dozens of them, which floods the
                            # channel the first time it runs (2026-08-31, and
                            # it was this line that did it). It goes in the
                            # run's summary instead, once, with everyone else.
                            print(f"  ⚠ {c.name}: NOT SENT and not finished — "
                                  f"Onboarding Documents is {shown}; nothing "
                                  f"will pick this person up on its own")
                            # A DARKER GREEN, NOT A BLANK CELL (Megan
                            # 2026-09-28, on Patrick Eaddy: "if there's one
                            # pending then it should go a darker green").
                            # PENDING means OwnerVille already holds a bundle
                            # for them, so a blank Digi Docs cell sends the
                            # office chasing documents that exist — but this
                            # was not our send and still owes a signature, so
                            # it must not look like the ones we did.
                            #
                            # NOT FOR OUR OWN SENDS. A bundle we generated
                            # reads PENDING too, from the moment it goes until
                            # they sign. Those cells are already OUR green and
                            # must stay that way — repainting them darker says
                            # "somebody else sent this" about a send of ours.
                            # The day's sent list is what tells them apart.
                            if (shown == "PENDING"
                                    and _ledger_key(c.name) not in _sent_today()):
                                from automations.digi_docs import mark as _mk
                                _tint_now(ws, c, dry, color=_mk.PENDING_GREEN)
                            refused.append(
                                f"{c.name}: NOT SENT and not finished — "
                                f"Onboarding Documents is {shown}, which this "
                                f"report does not act on. Nothing will pick "
                                f"this person up on its own; check them in "
                                f"OwnerVille.")
                        continue
                    tab = ov.open_docs_portal(page, modal, **_docs_kw(c))
                    ov.generate_bundle(tab, c.name, dry_run=dry,
                                       settings=_settings_for(ov, c,
                                                              settings))
                    if not dry and not ov.confirm_generated(tab, c.name):
                        why = ""
                        if hasattr(ov, "why_not_generated"):
                            why = " — " + ov.why_not_generated(tab, c.name)
                        _refuse(refused, f"{c.name}: no success banner{why}",
                                dry)
                        continue
                    if not dry:
                        _record_sent(c.name)
                        _record_campaign(c.name,
                                         getattr(c, "campaign_kind", ""))
                    # THE SEND ALREADY HAPPENED (2026-08-31). generate_bundle
                    # is the send — OwnerVille mails the packet on that click —
                    # and confirm_generated above saw the success banner. So a
                    # failure from here on is NOT a failed send, and reporting
                    # it as one is what made 2026-08-31 look like twelve people
                    # got nothing when all twelve had their documents. Record
                    # them as sent, tint the cell, and raise the attestation
                    # separately for what it is: a compliance step still owed.
                    try:
                        if _is_spectrum(c):
                            # Charter has no drug test or service section;
                            # its one box is the Background Check start.
                            ticked = _charter_attest(page, c, dry)
                        else:
                            ticked = ov.tick_attestations(page, modal,
                                                          dry_run=dry)
                    except Exception as e:              # noqa: BLE001
                        # STILL TINTED (Megan 2026-08-31: "no cells are turned
                        # green for those the digi doc bundle sent to"). The
                        # success banner above is confirmation the bundle
                        # generated, and generating IS the send — so the cell
                        # has to say sent. Ticking the attestation boxes is a
                        # separate obligation that failed, and it is raised as
                        # its own alert rather than by withholding the tint,
                        # because a blank cell reads as "never sent" and sends
                        # somebody looking for a bundle that already went.
                        #
                        # The reason to distrust the banner earlier was the
                        # WRONG CAMPAIGN: reps were being added under
                        # Water/Primo, so bundles generated against the wrong
                        # campaign's list. That is fixed at the source now.
                        #
                        # NAME THE BOXES THAT ARE ACTUALLY OWED (2026-09-07).
                        # "the attestation boxes were not ticked" made an admin
                        # go and check all four; when three of them saved, the
                        # honest ask is the one that did not.
                        ticked = list(getattr(e, "ticked", []))
                        missed = getattr(e, "missed", None)
                        owed = (", ".join(missed) if missed
                                else "all of them")
                        _refuse(refused,
                                f"{c.name}: bundle SENT (success banner "
                                f"confirmed) — tick these in OwnerVille by "
                                f"hand: {owed}. "
                                f"({type(e).__name__}: "
                                f"{str(e).splitlines()[0][:70]}) "
                                f"This person does NOT need a re-send.", dry)
                    done.append((c.name, matched, ticked))
                    # The send already happened; say so on the board NOW.
                    _tint_now(ws, c, dry)
                    if _is_spectrum(c) and set(VERIFY_TICKED) <= set(ticked):
                        _tick_obcl_verify(ws, c, dry)
                except ov.Refused as e:
                    _refuse(refused, str(e), dry)
                except Exception as e:              # noqa: BLE001
                    # ONE rep's page must not end the batch. Run 5 (2026-08-25)
                    # died on rep 3 of 30 inside a scroll-into-view, taking the
                    # other 27 with it -- and the phase split exists precisely
                    # so a stall costs one person, not the cohort. Anything
                    # unexpected is recorded against that rep and the run goes
                    # on; the summary still exits non-zero.
                    #
                    # Retrying here is safe BECAUSE of where the retry starts:
                    # the body re-opens Set Status and re-reads Onboarding
                    # Documents before it generates anything, so a bundle that
                    # did go out before the timeout is seen as COMPLETED or
                    # PENDING and skipped. The second attempt cannot double-send.
                    if _transient(e):
                        blipped = True
                        streak_send.bad(c.name)
                    _record_retired(c.name, e)
                    if _park_or_refuse(e, c, parked_send, retried_send,
                                       refused, dry, what="send"):
                        continue
                    _refuse(refused, f"{c.name}: {type(e).__name__}: "
                                     f"{str(e).splitlines()[0][:120]}", dry)
                finally:
                    # Anything that was NOT a timeout-shaped failure proves the
                    # session is still answering — including a Refused, which
                    # OwnerVille had to be alive to give us.
                    if not blipped:
                        streak_send.ok()
                    # Close the portal tab on EVERY path. It only ever closed
                    # on the success path, so a batch of 30 left a tab open per
                    # refusal.
                    if tab is not None:
                        try:
                            tab.close()
                        except Exception:           # noqa: BLE001
                            pass

        # AFTER every due send, never before (see MOVE_MAX_TRIES).
        if moves:
            _move_pass(ov, page, moves, add_list=add_list, send=send,
                       settings=settings, refused=refused, dry=dry,
                       office_key=getattr(args_ns, "office", "") or "")


def _move_pass(ov, page, moves, *, add_list, send, settings, refused, dry,
               office_key: str = "") -> list:
    """Put each moved person right in OwnerVille. Returns the Slack lines for
    the ones that finished. A failure costs only that person, goes out as an
    alert like any other refusal, and is tried again next tick (up to
    MOVE_MAX_TRIES)."""
    tried = {_ledger_key(c.name) for c in send}
    lines = []
    for n, (c, old) in enumerate(moves):
        if n >= config.MOVE_MAX_PER_TICK:
            print(f"  (moves: {len(moves) - n} more next tick)")
            break
        waiting = [] if dry else _someone_waiting(add_list, tried,
                                                  office_key=office_key)
        if waiting:
            print(f"  (moves paused — {len(waiting)} bundle(s) due now: "
                  f"{', '.join(w.name for w in waiting[:3])})")
            break
        try:
            line = _move_one(ov, page, c, old, settings=settings, dry=dry)
        except Exception as e:                              # noqa: BLE001
            word = config.CAMPAIGN_WORD[c.campaign_kind]
            last = (not dry and _move_events(c.name, c.campaign_kind)
                    .count("try") >= MOVE_MAX_TRIES)
            _refuse(refused,
                    f"{c.name}: moved to {word} on the OBCL but Lucy could "
                    f"not finish it in OwnerVille — "
                    f"{str(e).splitlines()[0][:140]}"
                    + (" Needs a person now." if last else
                       " Lucy tries again on her next pass."), dry)
            continue
        if line:
            lines.append(line)
    if lines:
        from automations.digi_docs import slack_post
        slack_post.post_moves(lines, dry_run=dry)
    return lines


def _move_one(ov, page, c, old, *, settings, dry) -> str:
    """One move, each step skipped when OwnerVille (or this machine's own
    record of today) shows it is already done, so a retry never repeats a
    send or un-ticks a box."""
    kind = c.campaign_kind
    word, old_word = config.CAMPAIGN_WORD[kind], config.CAMPAIGN_WORD[old]
    if not dry:
        _record_move_event(c.name, kind, "try")
    print(f"\nMOVE {c.name}: {old_word} -> {word}")
    # 1. On the new campaign. Adding mails that campaign's onboarding email --
    #    the same thing the by-hand fix did.
    outcome = ov.add_sales_rep(page, c.name, dry_run=dry, known_absent=False,
                               settings=_settings_for(ov, c, settings))
    print(f"  on {word}: {outcome}")
    # 2. The new campaign's commission grid onto their General 1 bundle. That
    #    click emails it to them.
    grid = ov.add_commission_grid(page, c.name, config.COMMISSION_GRID[kind],
                                  dry_run=dry)
    print(f"  {config.COMMISSION_GRID[kind]}: {grid}")
    # 3. The new campaign's Set Status boxes. AT&T's checkboxes toggle on a
    #    click, so each is read first and only an empty one is clicked --
    #    somebody may have ticked them by hand, or an earlier AT&T send did.
    if kind == "spectrum":
        _charter_attest(page, c, dry)
    else:
        modal, _m = ov.open_set_status(page, c.name)
        boxes = ov.tick_missing_attestations(page, modal, dry_run=dry)
        print(f"  AT&T boxes: {len(boxes['ticked'])} ticked"
              f"{' (dry)' if dry else ''}, {len(boxes['already'])} "
              f"already ticked")
    # 4. The old campaign. Taking someone OFF one is a removal, so it waits for
    #    a yes (config.MOVE_TAKE_OFF_OLD); until then the line says so.
    still = ""
    if getattr(config, "MOVE_TAKE_OFF_OLD", False):
        off = ov.deactivate_campaign(page, c.name, config.CAMPAIGN_BID[old],
                                     dry_run=dry)
        print(f"  off {old_word}: {off}")
    elif ov.campaign_active(page, c.name, config.CAMPAIGN_BID[old]):
        still = f" Still on {old_word} in OwnerVille."
    if not dry:
        _record_move_event(c.name, kind, "done")
        _record_campaign(c.name, kind)
    docs = (f"already had the {word} documents" if grid == "already" else
            f"{word} documents {'would be sent' if dry else 'sent'}")
    return f"{c.name} → {word}: {docs}, {word} boxes ticked.{still}"


def _write_back(args, ws, send, added, done, refused, *, tinted_dry,
                do_send, fatal):
    """Tint the Digi Docs CELL for whoever actually got their bundle, then say
    so in Slack. Never the name, never the checkbox.

    SEND PHASE ONLY. Both of these ran unconditionally, so `--add-only --live`
    -- a phase that ticks nothing and sends no BUNDLE -- would still
    have posted "*0* new starts sent digi docs" into #rafs-office-recruiting-11280 off an empty
    `done`. Adding reps is not a send and must not announce itself as one.
    """
    dry = tinted_dry
    if not dry:
        _mark_did_work(bool(added or done or refused or fatal))
    tinted = 0
    if do_send:
        from automations.digi_docs import mark, slack_post
        sent_names = {n for n, _m, _t in done}
        tinted = mark.tint(ws, [c for c in send if c.name in sent_names],
                           dry_run=dry)
        slack_post.post(len(done), refused, done, fatal=fatal, dry_run=dry)
    else:
        print("\n(add phase — no tint, no Slack: nothing was sent)")
        if fatal and not dry:
            # The Hub's failure post already carries this reason. Without the
            # marker deploy/digi_docs.sh posts a second one saying the run "was
            # killed before it could report", which is not true (2026-12-28).
            from automations.digi_docs import slack_post
            slack_post._mark_reported()

    # LEAVE THE WHY WHERE THE ALERT WILL FIND IT (Megan 2026-08-31: "when
    # that's the error - it needs to say that on slack corrections channel").
    # hub_publish's failure alert only ever said "closed a run with status
    # FAILED", so "the 'Start Time' column is not on this tab — 31 people
    # cannot be scheduled" reached the channel as a generic red nobody could
    # act on. A clean run clears it, so a stale reason can never outlive the
    # failure it described.
    #
    # ONLY A FATAL WRITES A WHY NOW (Megan 2026-09-07). A refusal is not the
    # run's reason for failing, because the run did not fail — see the exit
    # code below — and putting one person's name here made the Hub's red
    # failure callout read "Why: Ly Quan Milligan: not in the Add Sales Rep
    # employee list" for a pass that added the other 52.
    try:
        from automations.day_orchestrator import hub_publish as _hp
        _hp.write_failure_reason("digi_docs", fatal or "")
    except Exception:                                   # noqa: BLE001
        pass

    # REFUSALS ARE FINDINGS, NOT A FAILED RUN (Megan 2026-09-07).
    #
    # WHAT WENT WRONG. One person out of 53 was not in OwnerVille's employee
    # list. The other 52 were added, on the right campaign, exactly as intended
    # — and because ANY refusal exited 1, the orchestrator closed the run
    # "status **FAILED**" in corrections and told whoever read it to "re-run
    # it". For this report that advice is worse than useless: generating a
    # bundle IS the send, there is no unsend, and a re-run to chase one missing
    # name would walk the click-path for everyone again.
    #
    # `kind='blocked_person'` is that shape — "it worked and it found work for
    # a human" — and run_manifest.outcome() resolves it to orange 'partial',
    # never red, so the card still refuses to read green while a name is
    # outstanding. [[reference_findings_are_not_failures]]
    #
    # IT USED TO SAY `finding` (until 2026-09-14). The shape was right and the
    # WORDS were somebody else's: 'finding' is worded for the Vantura board
    # audit, so fifteen new starts missing from OwnerVille reached Raf's office
    # as "15 board data-quality findings", with a fix line pointing at "Roll
    # Call status, Stations formula, …" and a closing "nothing is missing" —
    # three sentences about a board, on a morning when fifteen people had no
    # onboarding documents.
    #
    # A `fatal` is untouched: the run really did break, red is right, and
    # re-running it IS the fix.
    # WHAT REACHES THE CHANNEL CHANGED TWICE ON 2026-09-14, and the second
    # change is not a reversal of the first.
    #
    # Megan, mid-afternoon: "there should be no reporting of who isn't in OV."
    # Right at the time — the run could not do anything about those people, so
    # every name was a chore for the office and fifteen of them buried the
    # channel.
    #
    # Megan, after the second sweep landed: "we still need to alert in slack if
    # something fails to get added." Also right, and about a different thing:
    # the pass now CREATES anybody who is missing, so it no longer reports
    # routine paperwork. A name that gets here has survived being created AND
    # re-added, which means the automation could not do its job — a fault, not
    # a to-do.
    filed = _for_corrections(refused, getattr(args, "office", ""))
    if refused and not filed and not dry and not fatal:
        print(f"  ({len(refused)} with no Campaign: already told in the office "
              f"channel, filed as a problem only if still blank at "
              f"{config.add_pass_time(getattr(args, 'office', ''))})")
    if not dry and filed and not fatal:
        try:
            from automations.shared import run_manifest as _rm
            _rm.write_manifest(
                "digi_docs", failed=filed, kind="blocked_person",
                ok=False,
                succeeded=[n for n, _m, _t in done] + list(added),
                note="Per-person items needing a human; the run itself was "
                     "fine. Do NOT re-run to chase these — generating a "
                     "bundle is the send.")
        except Exception:                               # noqa: BLE001
            pass    # a manifest we cannot write must not fail the run
    # A CLEAN SEND PASS CLOSES THE TICKET (Eve 2026-09-28). The send tick
    # retries everyone still in REQUIRED ACTION every five minutes, so a name
    # that timed out at 12:51 usually goes through at 13:15. But only a pass
    # WITH refusals ever wrote a manifest, so the finding opened by the failing
    # pass stayed open all day naming people who already had their documents
    # (9/28: Breija Smith, Ammi Rojas, Kierra Smith). A pass that walked
    # OwnerVille and refused nobody now writes a clean manifest, and
    # run_manifest's resolve closes the thread with its ✅.
    # Only a pass that actually worked people: "nobody due yet" ticks say
    # nothing about whether earlier refusals got cleared.
    elif not dry and do_send and send and not refused and not fatal:
        try:
            from automations.shared import run_manifest as _rm
            _rm.write_manifest(
                "digi_docs", failed=[], ok=True,
                succeeded=[n for n, _m, _t in done] + list(added))
        except Exception:                               # noqa: BLE001
            pass    # a manifest we cannot write must not fail the run

    print(f"\nadded {len(added)} · sent {len(done)} · tinted {tinted} · "
          f"refused {len(refused)}")
    for r in refused:
        print(f"  ⛔ {r}")
    # The audit trail the Slack post points at. Per rep, by name, with what was
    # ticked: the drug-test box asserts a completed review to AT&T, so who we
    # said it about has to be recoverable even though Slack only shows a count.
    for name, matched, ticked in done:
        as_ = f" (as {matched})" if matched and matched != name else ""
        print(f"  ✓ {name}{as_}: ticked {', '.join(ticked)}")
    # EXIT 0 ON REFUSALS. They are recorded as findings above (orange card,
    # named in the office thread); exiting non-zero would re-light the red
    # "FAILED … re-run it" ticket that made 52 successful adds look like a
    # broken run. Only a fatal is a failure.
    return 1 if fatal else 0


if __name__ == "__main__":
    raise SystemExit(main())
