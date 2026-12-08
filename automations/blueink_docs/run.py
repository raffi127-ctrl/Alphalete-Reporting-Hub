"""Send Blue Ink onboarding docs to this week's new starts.

    # who would get docs this week, and who wouldn't and why (writes nothing)
    python -m automations.blueink_docs.run

    # the envelope templates on the account, with their signer role keys
    python -m automations.blueink_docs.run --list-templates

    # one real send, to prove the template and the email look right
    python -m automations.blueink_docs.run --send --limit 1

    # the week's batch
    python -m automations.blueink_docs.run --send

    # refresh 'sent' -> 'complete' in the log as people sign
    python -m automations.blueink_docs.run --sync-status

Dry-run is the default and --send is the only thing that mails anybody.
Creating a Blue Ink bundle launches it immediately -- there is no unsend --
so the ledger is written for each person BEFORE the next one goes out, and a
crash mid-batch can never re-send the people already done.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import List

from automations.blueink_docs import (blueink, completed, config, ledger,
                                      session_alert,
                                      mark, recent, slack_post,
                                      recent_ui)
from automations.blueink_docs import session as bi_session
from automations.blueink_docs import ui_send
from automations.blueink_docs.roster import (NewStart, attach_chart_dates,
                                             current_tab,
                                             final_status_is_unrecognised,
                                             collapse_duplicates, parse_tab,
                                             describe_other_week_charts,
                                             unparsed_email_rows)
from automations.recruiting_report import fill
from automations.shared import new_start_timing as timing
from automations.shared import obcl_tabs


def _workbook():
    return fill._client().open_by_key(config.SHEET_ID)


def sent_today(rows: List[List[str]], tab: str = "",
               today: dt.date = None) -> List[str]:
    """Names the Blue Ink Log shows a packet going out to TODAY.

    A row counts only with a bundle id: that id is Blue Ink's own receipt, so
    it is the proof the packet exists, whatever the Status column has moved on
    to since (completed, declined...)."""
    day = (today or dt.date.today()).isoformat()
    week = (tab or "").strip()
    names = []
    for r in rows:
        r = list(r) + [""] * (ledger.COL_STATUS + 1 - len(r))
        if not str(r[ledger.COL_SENT_AT]).startswith(day):
            continue
        if not str(r[ledger.COL_BUNDLE]).strip():
            continue
        if week and str(r[ledger.COL_WEEK]).strip() != week:
            continue
        names.append(str(r[ledger.COL_NAME]).strip())
    return names


def _post_sent_summary(rows: List[List[str]], tab: str, *, post: bool) -> int:
    """The channel summary for packets that ALREADY went out today. Sends nothing.

    For a send run by hand from the queue without --slack. 2026-11-23: the
    daily agent had never fired, the 11 owed went out 9:31-9:40, and the
    recruiting room never heard. Re-running the send with --slack instead would
    say "0 sent, 11 already sent earlier" -- and would mail anyone added to the
    tab since, which nobody approved. Nothing sent today = nothing posted (no
    blank board)."""
    names = sent_today(rows, tab)
    where = " on %r" % tab.strip() if (tab or "").strip() else ""
    print("%d packet(s) went out today%s: %s"
          % (len(names), where, ", ".join(names) or "none"))
    if not names:
        print("Nothing sent today -- nothing to post.")
        return 1
    slack_post.post(len(names), [], dry_run=not post)
    return 0


def _print_templates() -> int:
    templates = blueink.list_envelope_templates()
    if not templates:
        print("No envelope templates on this Blue Ink account.")
        return 1
    print(f"{len(templates)} envelope template(s) on the account:\n")
    for t in templates:
        print(f"  id:      {t.get('id')}")
        print(f"  name:    {t.get('name')}")
        if t.get("description"):
            print(f"  about:   {t['description']}")
        signers = t.get("signers") or []
        keys = ", ".join(f"{s.get('key')} ({s.get('label')})" for s in signers)
        print(f"  signers: {keys or '-'}")
        docs = ", ".join(d.get("name", "") for d in (t.get("documents") or []))
        print(f"  docs:    {docs or '-'}")
        print()
    print("Put the right id in blueink-creds.json as \"envelope_template_id\", "
          f"and if the signer key isn't {config.SIGNER_KEY!r} update "
          "config.SIGNER_KEY to match.")
    return 0


def _test_send(email: str, name: str, send: bool,
               headless: bool = True) -> int:
    """One packet to a chosen address -- how you check the template, the email
    and the signing flow WITHOUT mailing a real new start.

    Goes through the WEB APP, like every other send here. It used to call the
    API, which needs blueink-creds.json and 403s on this plan anyway -- so the
    one safe way to rehearse a send was itself the only path that couldn't
    run (found 2026-08-24, while trying to prove the send chain before arming
    the Monday job).

    Without --send this still drives the whole wizard and stops at the Send
    button, which is the cheapest way to prove the flow after a Blue Ink UI
    change. The draft it leaves behind delivers nothing.

    Deliberately not logged in the ledger: a test isn't a person's real packet,
    and a stray row there would make the batch skip somebody.
    """
    parts = (name or "").split()
    first = parts[0] if parts else "Test"
    last = " ".join(parts[1:]) or "Signer"
    print(f"Template {config.TEMPLATE_NAME!r} -> {first} {last} <{email}>")
    with bi_session._sync_api()() as p:
        browser, ctx = ui_send.open_browser(p, headless=headless)
        page = ctx.new_page()
        try:
            r = ui_send.send_one(page, first=first, last=last, email=email,
                                 template_name=config.TEMPLATE_NAME,
                                 really_send=send)
        finally:
            browser.close()
    if send:
        print(f"\nSent. Bundle {r.bundle_id} ({r.status}). "
              "Not written to the log -- this was a test.")
    else:
        print(f"\nWalked the whole wizard and stopped at Send "
              f"(bundle {r.bundle_id}). NOTHING WAS SENT. "
              "Add --send to mail this one packet.")
    return 0


def _report(people: List[NewStart], sent_map: dict, tab_title: str):
    """Print the full roll -- who's getting docs, who isn't, why.

    Returns (people to send, people we have ALREADY sent in an earlier week).
    That second list used to be printed here and then dropped on the floor, so
    somebody carried over from last week's tab left no mark anywhere: no green
    on their row, no line in Slack. Their row looked exactly like a row nobody
    had touched, which is what had Megan asking why Le'derius Arnold wasn't
    marked as sent (2026-09-14) -- the same question Jose Laureano prompted on
    2026-08-31, from the other half of the same hold.
    """
    to_send, skipped, dupes = [], [], []
    for p in people:
        if not p.eligible:
            skipped.append(p)
        elif mark.is_ticked(p):
            # A ticked Blue Ink box means Blue Ink shows them SIGNED (the
            # untick check clears any tick Blue Ink contradicts). Signed is
            # done: never mail a second packet, whatever the log says. Until
            # 2026-12-08 the send list never looked at the tick, so a person
            # whose email was corrected on the sheet after their send, or who
            # the team hand-sent under another address, looked unsent and was
            # queued again (two signed new starts on the 12.7 tab).
            p.skip_reason = "already signed (Blue Ink box ticked)"
            skipped.append(p)
        elif ledger.seen(sent_map, p):
            dupes.append(p)
        else:
            to_send.append(p)

    print(f"Source: 'All in One Local Office - Raf' -> tab {tab_title!r} "
          f"({len(people)} people across "
          f"{max((p.section for p in people), default=0)} section(s))\n")

    print(f"WILL SEND -- {len(to_send)}")
    for p in to_send:
        print(f"  {p.name:<28} {p.email:<38} row {p.row} (sec {p.section})")

    if dupes:
        print(f"\nALREADY SENT -- {len(dupes)} (in {config.LEDGER_TAB})")
        for p in dupes:
            print(f"  {p.name:<28} bundle {ledger.seen(sent_map, p)}")

    if skipped:
        print(f"\nNOT SENDING -- {len(skipped)}")
        for p in skipped:
            print(f"  {p.name:<28} {p.skip_reason}  (row {p.row})")

    unknown = [p for p in to_send
               if final_status_is_unrecognised(p.final_status)]
    if unknown:
        print(f"\n⚠️  {len(unknown)} person(s) have a Final Status nobody has "
              "taught this report about. They ARE in the send list above -- "
              "check that's right before --send:")
        for p in unknown:
            print(f"  {p.name:<28} Final Status: {p.final_status!r}  "
                  f"(row {p.row})")
        print("  If any of these means they're NOT starting, add a marker to "
              "config.FINAL_STATUS_BLOCK_MARKERS; if it's fine, add it to "
              "config.FINAL_STATUS_KNOWN_OK to silence this.")

    no_email = [p for p in skipped if "email" in p.skip_reason]
    if no_email:
        print(f"\n⚠️  {len(no_email)} person(s) have no usable email on the "
              "sheet and can't be sent anything until that's filled in.")
    return to_send, dupes


def _flag_terminated(people: List[NewStart]) -> None:
    """Advisory only -- surface anyone on the shared terminated list before we
    mail them, and never let the check itself take a run down."""
    if not people:
        return
    try:
        from automations.shared import terminated_icds as ti
        _, flag = ti.alert_terminated([p.name for p in people],
                                      report_label="Blue Ink New Start Docs")
        if flag:
            print(f"\n{flag}")
    except Exception:
        pass


REPORT_ID = "blueink_docs"          # the schedule_config key, and the incident
                                    # key (`failure-blueink_docs`). delivery_check
                                    # also tries the dashed spelling by itself.


def _record_run(sent_names, failed_names, *, dry_run: bool) -> None:
    """Tell the Hub -- and delivery_check -- what this run actually DELIVERED.

    WHY (2026-09-14). This report wrote no manifest and had no `verify` wired,
    so delivery_check could only ever answer UNKNOWN, and UNKNOWN is explicitly
    not allowed to close a ticket. Its corrections-channel incident therefore
    stayed :pending: no matter what happened: a CLEAN rerun at 9:17 posted
    "ran clean, but nothing can confirm it DELIVERED, so this stays open".
    Megan saw a pending ticket for a report that had already delivered.

    A manifest is the honest answer, not `close_on: exit_zero` -- this report
    CAN prove delivery, because it writes a ledger row per person as it goes.
    So: who went out, who didn't, and the args that retry only the stragglers.

    retry_args is a bare --send on purpose. The ledger already makes a rerun
    skip everyone who has a bundle id, so "run it again" IS "retry only the
    failures" here -- and it stays right for any number of them, which
    `--only <name>` (one person) could not.
    """
    try:
        from automations.shared import run_manifest
        run_manifest.write_manifest(
            REPORT_ID,
            kind="new start",
            failed=list(failed_names),
            succeeded=list(sent_names),
            retry_args=["--send"],
            note=("%d sent, %d failed" % (len(sent_names), len(failed_names))),
            dry_run=dry_run)
    except Exception as exc:                       # noqa: BLE001
        # Bookkeeping. It must never be the reason a run that mailed the right
        # people reports itself as broken.
        print(f"\n(couldn't write the run manifest: {exc})")


def _one_line(exc: Exception) -> str:
    """The sentence a human needs, without Playwright's log dump.

    A browser timeout stringifies as its message plus twenty lines of
    "=========== logs ===========" internals. That went into the ledger note
    AND into Slack, so the 2026-09-14 post spent three paragraphs saying
    "Timeout 90000ms exceeded" three times. The first line carries all of it.
    """
    first = str(exc).strip().splitlines()
    return first[0].strip() if first else exc.__class__.__name__


def _send_one_with_retry(page, person, template, really_send):
    """One person, with a second attempt at anything that failed before Send.

    Every failure short of the Send click leaves the envelope a DRAFT, and a
    draft mails nobody -- so a retry costs one stranded draft and buys back a
    person who would otherwise be on the "send these by hand" list. The one
    exception is SendUncertain: Send was already clicked there, and a retry is
    the only mistake in this file that cannot be taken back.
    """
    try:
        return ui_send.send_one(page, first=person.first, last=person.last,
                                email=person.email, template_name=template,
                                really_send=really_send)
    except ui_send.SendUncertain:
        raise
    except Exception as exc:                       # noqa: BLE001
        print(f"     (first attempt failed: {_one_line(exc)} -- retrying once)")
        return ui_send.send_one(page, first=person.first, last=person.last,
                                email=person.email, template_name=template,
                                really_send=really_send)


def _send_via_ui(workbook, worksheet, people: List[NewStart],
                 really_send: bool, headless: bool = True,
                 office_key: str = "") -> int:
    """The live path. One browser for the whole batch -- relaunching per person
    would roughly double a run that already takes ~a minute each."""
    failures, sent = 0, []
    log = ledger.Writer(workbook)
    problems: List[tuple] = []
    sent_failed: List[str] = []        # send failures ONLY -- `problems` later
                                       # collects skips and held-backs too, and
                                       # neither of those is a failed delivery
    # THE OFFICE'S OWN BUNDLE NAME. Megan, 2026-11-22: "no one will be like
    # alphalete's" -- every ICD's template has its own name on its own
    # account, so the constant is Alphalete's and nobody else's. An office
    # that has not mapped its name yet is REFUSED here, by name, before a
    # browser is opened: carrying on with ours would hunt their account for
    # a template that cannot be in it, and the failure would arrive one
    # person at a time, mid-batch, looking like a Blue Ink fault.
    template = config.template_name_for(office_key) if office_key else config.TEMPLATE_NAME
    if not template:
        raise RuntimeError(
            "%s has not mapped its Blue Ink bundle yet. Open Blue Ink -> "
            "Templates on that office's account, copy the name of the bundle "
            "their new starts sign, and put it on the LucyECO Onboarding "
            "enrolment form. Nothing was sent." % office_key)
    with bi_session._sync_api()() as p:
        browser, ctx = ui_send.open_browser(p, headless=headless)
        page = ctx.new_page()
        try:
            for i, person in enumerate(people, 1):
                try:
                    r = _send_one_with_retry(page, person, template, really_send)
                    print(f"  [{i}/{len(people)}] {r.status:<26} "
                          f"{person.name:<26} {person.email:<36} {r.bundle_id}")
                    if really_send:
                        row = ledger.row_for(person, r.bundle_id, r.status)
                        sent.append(person)
                except Exception as exc:          # one bad row can't stop the batch
                    failures += 1
                    why = _one_line(exc)
                    problems.append((person.name, why[:160]))
                    sent_failed.append(person.name)
                    print(f"  [{i}/{len(people)}] FAILED  {person.name:<26} {why}")
                    if really_send:
                        row = ledger.row_for(person, "", "failed", why[:200])
                # Per-person, before the next one starts: a crash mid-batch
                # must never leave a sent person looking unsent. A write that
                # FAILS is held and retried, never raised -- the packet has
                # already gone, and on 2026-09-28 raising here stranded 41.
                if really_send:
                    log.add(row)
        finally:
            browser.close()
    unlogged = log.finish() if really_send else []

    if really_send:
        try:
            tinted = mark.highlight(worksheet, sent)
            if tinted:
                print(f"\nColoured {tinted} Blue Ink cell(s) light blue on "
                      f"{worksheet.title!r}.")
        except Exception as exc:
            print(f"\nSends went out, but the green highlight failed: {exc}\n"
                  "Nothing to re-send -- rerun with --highlight-only to tint.")
    # The NAMES, not just a count: the manifest has to say who delivered and
    # who didn't, and a count can only be turned back into names by slicing
    # to_send -- which silently attributes the wrong people, because the ones
    # that failed are scattered through the batch, not at the end of it.
    return (failures, len(sent), problems, [p.name for p in sent], sent_failed,
            unlogged)


def _send(workbook, worksheet, people: List[NewStart], is_test: bool) -> int:
    failures, sent = 0, []
    log = ledger.Writer(workbook)
    template = config.template_id()
    for p in people:
        try:
            bundle = blueink.send_from_template(
                name=p.name, email=p.email, phone=p.phone,
                template_id_=template, is_test=is_test)
            print(f"  sent  {p.name:<28} {p.email:<38} bundle {bundle.bundle_id}")
            row = ledger.row_for(p, bundle.bundle_id, bundle.status,
                                 "test bundle" if is_test else "")
            sent.append(p)
        except Exception as exc:                      # keep the batch going
            failures += 1
            print(f"  FAIL  {p.name:<28} {exc}")
            row = ledger.row_for(p, "", "failed", str(exc)[:200])
        # Written per-person, not at the end: a crash halfway through must
        # not leave already-sent people looking unsent on the next run.
        log.add(row)
    unlogged = log.finish()
    if unlogged:
        print(f"\nSent but NOT written to the {config.LEDGER_TAB!r} tab: "
              f"{', '.join(unlogged)}")

    # Light green on the first name of everyone who actually got docs -- only
    # after the sends, and only for the ones that succeeded, so the tint on the
    # sheet always means "this person has their packet".
    try:
        tinted = mark.highlight(worksheet, sent)
        if tinted:
            print(f"\nColoured {tinted} Blue Ink cell(s) light blue on "
                  f"{worksheet.title!r}.")
    except Exception as exc:
        print(f"\nSends went out, but the green highlight failed: {exc}\n"
              "Nothing to re-send -- the log is the record; just tint by hand "
              "or rerun with --highlight-only.")
    return failures


def _sent_this_week(verdict: str, tab_title: str) -> bool:
    """Is a hold's packet from THIS tab's week, not an earlier one?

    The verdict ends in the packet's date ("Sent 9/28/26"). The dated tab is
    named for its Monday start day, so a packet on or after that Monday is
    this week's -- an earlier run of today's send, or the team hand-sending
    it. Unreadable date or undated tab -> False: the old "carried" reading.
    """
    start = obcl_tabs.tab_date(tab_title)
    parts = (verdict or "").split()
    if not start or len(parts) != 2:
        return False
    try:
        when = dt.datetime.strptime(parts[1], "%m/%d/%y").date()
    except ValueError:
        return False
    return when >= start


def _handle_held(worksheet, to_send_all: List[NewStart], held: dict,
                 carried: List[tuple] = None):
    """Deal with everyone Blue Ink already shows a packet for.

    They split in two, because a reader needs opposite things from them:

      "same name ..."  an ambiguous match nobody has confirmed. That IS a
                       problem -- it gets tagged for a human, same as a failure.
      everything else  a clean hit on the person's own address. Not a failure:
                       they already have their paperwork, and there is nothing
                       for anyone to do.

    The clean ones get the send blue. Without any mark their row looks
    identical to somebody nobody touched, which is exactly what had Megan
    asking why Jose Laureano was skipped (2026-08-31). (They had a DEEPER blue
    until 2026-11-30, for "packet from an earlier week"; Megan folded it into
    the one light blue -- sent is sent.)

    `carried` is the same thing reached by the other road: [(person, verdict)]
    for people OUR OWN ledger already has a send for, from an earlier week.
    Blue Ink's lookup never sees them -- they are dropped before the screen
    runs -- so without this they were the one kind of hold that stayed
    invisible, which is the bug Megan hit on 2026-09-14.

    A hold whose packet is from THIS week isn't carried over at all -- it's
    this week's send reached by an earlier run (2026-09-28: 14 sent at 7:30,
    a crash, then a rerun painted all 14 the "earlier week" blue and Slack
    listed them as "already had a packet"). Those get the ordinary send blue
    and come back as a bare count, not in the carried list.

    Returns ([(name, verdict)] for the carried ones, [(name, why)] to add to
    problems, [names] already sent this week).
    """
    ok, problems, verdict = [], [], {}
    for pp in to_send_all:
        why = held.get(pp.email.strip().lower(), "")
        if not why:
            continue
        if why.startswith("same name"):
            problems.append((pp.name, why))
        else:
            ok.append(pp)
            verdict[id(pp)] = why
    for pp, why in (carried or []):
        ok.append(pp)
        verdict[id(pp)] = why
    fresh = [pp for pp in ok
             if _sent_this_week(verdict.get(id(pp), ""), worksheet.title)]
    fresh_ids = {id(pp) for pp in fresh}
    ok = [pp for pp in ok if id(pp) not in fresh_ids]
    for group, what in ((fresh, "sent earlier this week"),
                        (ok, "carried over from an earlier week")):
        if not group:
            continue
        try:
            tinted = mark.highlight(worksheet, group)
            if tinted:
                print(f"\nTinted {tinted} {what} on {worksheet.title!r}.")
        except Exception as exc:
            # Cosmetic. Never worth failing a run that mailed the right people.
            print(f"\nCouldn't tint the held packets ({what}): {exc}")
    return ([(pp.name, verdict.get(id(pp), "")) for pp in ok], problems,
            [pp.name for pp in fresh])


def _repaint(workbook, worksheet, people: List[NewStart]) -> int:
    """Re-apply the Blue Ink colours to the whole tab, by rule, every sweep
    (Megan 2026-11-30 -- three states, one colour each):

      box ticked, or Blue Ink shows it signed     blue, ticked  (signed --
                                                  an empty box gets ticked)
      a packet out -- our log OR Blue Ink's own   light blue    (waiting)
      Blue Ink shows no packet at all             gray          (nothing sent)

    Gray is only ever painted off a Blue Ink read that ANSWERED. The team
    hand-sends, so our own log can't prove "nothing"; if Blue Ink can't be
    read, the unproven cells are left exactly as they are.

    WHY every sweep and not just at send time (2026-09-21): Google silently
    SKIPS formatting on rows a filter has hidden -- the request succeeds and
    the cell doesn't change. The 9.21 tab had 22 rows filtered out, so 14
    cells kept the old colour through a repaint that reported 49 done. The
    sweep can't clear the team's filter and shouldn't, so it just re-applies
    the rule; a hidden row catches up on the first sweep after it's shown.
    The same pass is what keeps a hand-painted cell uniform with the rest.
    Idempotent and one batch per colour.
    """
    try:
        out, signed = completed.packet_state(people)
    except Exception as exc:                       # noqa: BLE001
        print(f"Couldn't read Blue Ink's list ({exc}) -- nothing goes gray "
              f"this pass; an unread person is not a proven 'nothing'.")
        out, signed = None, {}
    # Signed in Blue Ink but the box is empty: tick it. The hourly tick pass
    # only looks back 7 days, so somebody who signed before a rescheduled start
    # stayed light blue for good (Megan 2026-11-30: "100% accurate").
    late = [pp for pp in people if pp.row and pp.blueink_col
            and pp.key in signed and not mark.is_ticked(pp)]
    if late:
        completed.tick(worksheet, late, signed)
        for pp in late:
            pp.blueink_val = "TRUE"
        print(f"Ticked {len(late)} box(es) Blue Ink shows signed: "
              + ", ".join(f"{pp.name} ({signed[pp.key]})" for pp in late))
    done, sent, unsent = _colour_groups(workbook, worksheet, people, out)
    return (mark.signed(worksheet, done) + mark.highlight(worksheet, sent)
            + mark.not_sent(worksheet, unsent))


def _colour_groups(workbook, worksheet, people: List[NewStart], out=None):
    """(signed, sent, nothing sent) -- who gets which colour.

    `out` is Blue Ink's own {person key: date} of packets out (completed.
    packets_out), or None when it couldn't be read -- then nobody is "nothing
    sent", because nothing proved it."""
    sent_map = ledger.already_sent(workbook)
    done, sent, unsent = [], [], []
    for pp in people:
        if not (pp.row and pp.blueink_col):
            continue
        if mark.is_ticked(pp):
            done.append(pp)
        elif ledger.seen(sent_map, pp) or (out is not None and pp.key in out):
            sent.append(pp)
        elif out is not None:
            unsent.append(pp)
    return done, sent, unsent


def _untick_check(workbook, worksheet, people: List[NewStart]) -> List[NewStart]:
    """Clear any Blue Ink box that Blue Ink itself contradicts, and recolour it.

    Megan 2026-09-22, after the OV sweep ticked a column of boxes it never
    meant to (Jeremiah Ireland's Blue Ink read "signed", in red). A ticked box
    is a claim -- "this person signed" -- and Blue Ink is the only thing that
    can confirm it. So: ticked, but no signed packet in Blue Ink's last 45 days,
    means the tick comes off and the cell goes back to light blue (still
    waiting) or gray (no packet at all). Refuses to act on a bad read -- see
    completed.wrongly_ticked for the two valves -- and prints every name it
    clears, so nobody has to wonder where a tick went.
    """
    try:
        signed = completed.signed_recently(people)
    except Exception as exc:                       # noqa: BLE001
        print(f"Untick check skipped -- couldn't read Blue Ink's signed list "
              f"({exc}). A failed read is not a reason to clear anything.")
        return []
    wrong = completed.wrongly_ticked(people, signed)
    if not wrong:
        return []
    completed.untick(worksheet, wrong)
    print(f"Unticked {len(wrong)} box(es) Blue Ink shows NOT signed:")
    for pp in wrong:
        print(f"  row {pp.row:>3}  {pp.name}")
    _repaint(workbook, worksheet, wrong)
    return wrong


def _sync_completed(worksheet, people: List[NewStart],
                    headless: bool = True, use_api: bool = True) -> int:
    """Tick the Blue Ink checkbox -- and give the cell the signed blue -- for
    anyone Blue Ink shows as signed. Boxes already ticked (by us earlier, or by
    hand) get it too; they're skipped by the lookup, so this is their only
    chance."""
    done = completed.find_completed(people, headless=headless, use_api=use_api)
    n = completed.tick(worksheet, people, done) if done else 0
    try:
        completed.paint_ticked(worksheet, people)
    except Exception as exc:                       # noqa: BLE001 -- cosmetic
        print(f"Couldn't colour the already-ticked boxes: {exc}")
    return n


def _highlight_only(workbook, worksheet, people: List[NewStart]) -> int:
    """Back-fill the blue on everyone the log says already has their docs --
    for when a batch sent fine but the colour didn't land. Anyone already
    signed gets the signed blue instead (mark.highlight decides)."""
    sent_map = ledger.already_sent(workbook)
    done = [p for p in people if ledger.seen(sent_map, p)]
    if not done:
        print("Nobody on this tab is in the log yet -- nothing to tint.")
        return 0
    print(f"Colouring {len(done)} Blue Ink cell(s) on {worksheet.title!r} (light blue = sent, blue + ticked = signed):")
    for p in done:
        print(f"  {p.name:<28} row {p.row}")
    mark.highlight(worksheet, done)
    return 0


def _sync_status(workbook) -> int:
    updates, checked = {}, 0
    for i, row in enumerate(ledger.read(workbook), start=2):
        row = (row + [""] * len(ledger.HEADER))[:len(ledger.HEADER)]
        bundle_id, status = row[ledger.COL_BUNDLE].strip(), row[ledger.COL_STATUS].strip()
        if not bundle_id or status in ("complete", "cancelled", "expired", "declined"):
            continue
        try:
            now = blueink.bundle_status(bundle_id)
        except Exception as exc:
            print(f"  could not read {bundle_id}: {exc}")
            continue
        checked += 1
        if now != status:
            print(f"  {row[ledger.COL_NAME]:<28} {status} -> {now}")
            updates[i] = now
    ledger.update_statuses(workbook, updates)
    print(f"\nChecked {checked} bundle(s); updated {len(updates)}.")
    return 0


def main(argv=None) -> int:
    from automations.blueink_docs import config as BC
    try:
        return _main(argv)
    except (blueink.BlueInkError, RuntimeError) as exc:
        # Setup problems (no API key, no template picked, a 401) are for a
        # human to fix -- print the sentence, not a traceback.
        print(f"\n{exc}", file=sys.stderr)
        return 2


def _a_logged_send(rows: list) -> list:
    """A few addresses this report has already sent and logged, best first --
    the positive canary for the duplicate check (see recent_ui._canaries). More
    than one since 2026-12-08: a single packet that has left Blue Ink's list
    (a mistyped address, corrected) stopped every send; see ledger.recent_sends.

    Reads the ledger ROWS, newest first, so the canary is a packet Blue Ink is
    certainly still listing. It used to take the first key containing "@" out
    of `already_sent`, which is a dict built oldest-row-first: that address was
    always the first person this report ever sent (Angelica Pedroza, 2026-08-24)
    and it only got older. See recent_ui.found_rows for the Monday that cost.

    Empty is fine: on the very first run nothing has been logged yet, and the
    check says so.
    """
    return ledger.recent_sends(rows, recent_ui.LOOKBACK_DAYS, n=3)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--send", action="store_true",
                    help="actually send. Without it nothing leaves the building.")
    ap.add_argument("--dry-run", action="store_true",
                    help="explicit no-op (the default anyway)")
    ap.add_argument("--office", default="",
                    help="read that office's own onboarding board instead of "
                         "Raf's D2D OBCL tab. This is how every office other "
                         "than Alphalete gets documents at all: nobody else "
                         "has an OBCL tab, the board we build IS theirs "
                         "(Megan, 2026-11-16). Left out, nothing changes.")
    ap.add_argument("--tab", default="",
                    help="a specific week's tab, e.g. 'D2D OBCL 8.24'. "
                         "Default: the newest dated tab.")
    ap.add_argument("--limit", type=int, default=0,
                    help="send to at most N people (use --limit 1 first)")
    ap.add_argument("--only", default="",
                    help="just this person, by name")
    ap.add_argument("--test-bundle", action="store_true",
                    help="mark the bundle is_test in Blue Ink (does not count "
                         "against the plan; still emails the signer)")
    ap.add_argument("--list-templates", action="store_true",
                    help="show the account's envelope templates and exit")
    ap.add_argument("--sync-status", action="store_true",
                    help="refresh bundle statuses in the log")
    ap.add_argument("--test-to", default="",
                    help="send ONE packet to this address instead of anyone on "
                         "the roster, to prove the template before a real "
                         "batch. Nothing is written to the log.")
    ap.add_argument("--test-name", default="Test Signer",
                    help="name on the --test-to packet")
    ap.add_argument("--walk", action="store_true",
                    help="on a dry run, actually drive the wizard for the first "
                         "person up to (not including) Send -- proves the UI "
                         "path still works without mailing anyone")
    ap.add_argument("--via", choices=("ui", "api"), default="ui",
                    help="'ui' (default) drives the web app and draws on the "
                         "UNLIMITED Envelopes bucket. 'api' is faster but every "
                         "bundle costs a Bulk Envelope -- 50/YEAR on this plan, "
                         "already spent, so it 403s.")
    ap.add_argument("--sweep-browser", action="store_true",
                    help="make --sync-completed read the SIGNED list off the "
                         "web app instead of the API. Debugging only: the API "
                         "is the default because it cannot be logged out, and "
                         "it already falls back here by itself if there is no "
                         "key. Nothing to do with --via, which is about "
                         "SENDING.")
    ap.add_argument("--headed", action="store_true",
                    help="show the browser while the UI path runs")
    ap.add_argument("--slack", action="store_true",
                    help="actually post the summary to Slack. Without it the "
                         "message is printed and nothing is posted.")
    ap.add_argument("--no-lead-gate", action="store_true",
                    help="Send to everyone on the tab, ignoring how far off "
                         "their start date is. The old whole-tab behaviour; "
                         "for a backfill, not for the daily run.")
    ap.add_argument("--no-dedupe", action="store_true",
                    help="skip the check against Blue Ink's own send history. "
                         "Only if you're certain nobody was hand-sent -- this "
                         "check is what stops duplicate packets.")
    ap.add_argument("--probe-sent", action="store_true",
                    help="describe Blue Ink's own Sent list on this "
                         "machine and exit -- how the web-app duplicate "
                         "check gets mapped. Reads nothing else, sends "
                         "nothing, needs no API key.")
    ap.add_argument("--sync-completed", action="store_true",
                    help="send nothing; just tick the Blue Ink checkbox for "
                         "anyone whose packet is now signed")
    ap.add_argument("--highlight-only", action="store_true",
                    help="send nothing; just light-green the first name of "
                         "everyone the log already shows as sent")
    ap.add_argument("--post-sent-summary", action="store_true",
                    help="send nothing; post the channel summary for packets "
                         "the Blue Ink Log shows went out TODAY (add --slack "
                         "to really post; --tab narrows it to one week)")
    args = ap.parse_args(argv)

    if args.list_templates:
        return _print_templates()

    if args.probe_sent:
        return recent_ui.probe(email=args.only.strip(),
                               headless=not args.headed)

    if args.test_to:
        return _test_send(args.test_to, args.test_name, args.send,
                          headless=not args.headed)

    workbook = _workbook()
    if args.sync_status:
        return _sync_status(workbook)
    if args.post_sent_summary:
        return _post_sent_summary(ledger.read(workbook), args.tab,
                                  post=args.slack)

    if args.office:
        # THE OFFICE'S OWN BOARD. Same NewStart shape, so the ledger, the
        # duplicate guard and the send below are untouched -- only where the
        # cohort came from changes. No "other week charts" note: the board has
        # one row per person per week and no stacked charts to mis-read.
        from automations.blueink_docs import board_roster as BOARD
        from automations.icd_onboarding import board as OB
        week = OB.week_start_of(dt.date.today())
        people = BOARD.from_board(args.office.strip().lower(), week)
        ws, raw_values = None, []
        source = "%s's onboarding board, week of %s" % (
            args.office.strip().lower(), OB.week_label(week))
        # READ ONLY FOR NOW, DELIBERATELY. Everything above this point is
        # settled: the cohort, the eligibility rule, who is held and why. What
        # is NOT yet done is the other end of the send -- `_handle_held`,
        # `_sync_completed` and `_send_via_ui` all write back into a chart's
        # own cells, and a board has none of them. Rather than thread None
        # through a path that mails people and cannot unmail them, the preview
        # is the whole feature today: look at it, confirm the list is the list,
        # and the send gets wired next with its own one-person verification
        # (Megan's standing rule, and a Blue Ink bundle launches on creation).
        # WHOSE ACCOUNT WOULD THIS GO OUT OF. Asked before the preview, not
        # after: an office reading a list it could never actually send is
        # being told the wrong thing, and this is the one failure that
        # succeeds silently -- a real contract from Alphalete's account with
        # nothing reporting it.
        BC.assert_key_belongs_to(args.office.strip().lower())
        if args.send:
            print("--office previews only, for now. The list below is what "
                  "WOULD be sent; the sending half still writes back into a "
                  "D2D OBCL chart's cells and has to be pointed at the board "
                  "first. Run it without --send to see the list.")
            return 2
    else:
        ws = current_tab(workbook, args.tab)
        raw_values = ws.get_all_values()
        people = parse_tab(raw_values, ws.title)
        # Their own start date, off the chart each of them sits in. Needed
        # before the lead gate below can say whose paperwork is due.
        attach_chart_dates(raw_values, people, ws.title)
        for line in describe_other_week_charts(raw_values, ws.title):
            print(line)
        source = ws.title
    before = len(people)
    people = collapse_duplicates(people)
    if before != len(people):
        print(f"({before - len(people)} duplicate row(s) on this tab collapsed "
              f"to the person's most complete entry.)")
    if args.only:
        want = args.only.strip().lower()
        people = [p for p in people if want in p.name.lower()]
        if not people:
            print(f"Nobody matching {args.only!r} on {source!r}.")
            return 1

    if args.sync_completed:
        # THE TICKING GOES THROUGH THE API, and needs no browser session at all
        # (Megan's call, 2026-09-09). The browser session on Lucy 2 expired
        # twice in a fortnight, each time silently stopping the marking, and it
        # cannot be renewed remotely -- a login is Google SSO and nothing here
        # types a password. Reads over the API don't touch the send quota, so
        # the sweep simply stops depending on the fragile thing.
        # Colours first, ticks second: _repaint works from the boxes as they
        # were read, so anything that ticks in THIS sweep must be coloured after
        # it, not painted back to blue by a stale read.
        try:
            _repaint(workbook, ws, people)
        except Exception as exc:                   # noqa: BLE001 -- cosmetic
            print(f"Couldn't re-apply the Blue Ink colours: {exc}")
        try:
            n = _sync_completed(ws, people, headless=not args.headed,
                                use_api=not args.sweep_browser)
        except Exception as exc:
            # Only reachable when the API route was unavailable too (no
            # blueink-creds.json here) AND the browser fallback couldn't sign
            # in -- i.e. the machine genuinely can't see Blue Ink by any route.
            if session_alert.looks_dead(exc):
                session_alert.alert_dead(
                    exc, what_failed="the completed sweep",
                    dry_run=not args.slack)
            raise
        print(f"Checked off {n} completed packet(s) in {config.COL_BLUEINK!r} "
              f"on {source!r}.")
        # AFTER the ticks, and API-only: the browser route can't read far
        # enough back to know an old tick is right, and a wrong untick fights
        # whoever ticked the box.
        if not args.sweep_browser:
            _untick_check(workbook, ws, people)

        # The browser session still matters -- but for MONDAY'S SEND, which is
        # the one thing the API can't do (its bundles bill as Bulk Envelopes,
        # 50/year, long spent). So it's checked here, ADVISORY: a dead session
        # is worth someone's attention days early, and is not a reason to fail
        # a sweep that just did its job. The alert dedupes to one post per
        # outage, so this cannot nag every two hours.
        #
        # A DEAD SESSION SIGNS ITSELF BACK IN FIRST (Megan, 2026-12-06) with
        # this machine's own saved login, and only what that can't fix is
        # posted. See session_alert.heal for why a refused password is typed
        # once and never again.
        why = ""
        try:
            try:
                completed.verify_ui_session(headless=not args.headed)
            except Exception as exc:
                if not session_alert.looks_dead(exc):
                    raise
                healed, why = session_alert.heal()
                if not healed:
                    raise
                why = ("it signed in, but Blue Ink still showed it signed "
                       "out")
                completed.verify_ui_session(headless=not args.headed)
            session_alert.clear(dry_run=not args.slack)
        except Exception as exc:
            if session_alert.looks_dead(exc):
                print("\n⚠️  Ticking is fine, but this machine can't sign in to "
                      "Blue Ink, so MONDAY'S SEND would fail. Raising it now "
                      "rather than on Monday morning.")
                session_alert.alert_dead(
                    exc, what_failed="Monday's 7:30am send",
                    send_at_risk=True, why_not_healed=why,
                    dry_run=not args.slack)
            else:
                print(f"\n(couldn't check send-readiness: {exc})")
        return 0

    if args.highlight_only:
        # Tinting a chart's first-name cell green. There is no such cell on the
        # board: its `Blue Ink` column is the onboarding run's to tick, and
        # nothing in this report may write it.
        if ws is None:
            print("--highlight-only tints a D2D OBCL chart. The board has no "
                  "cell to tint — its Blue Ink column is ticked by "
                  "`icd_onboarding.run --only blueink`.")
            return 2
        return _highlight_only(workbook, ws, people)

    # Anyone the parser didn't see is someone who silently gets no docs. Only
    # a hand-kept chart can hide somebody this way: the board has one row per
    # person and no sections to reword, so there is nothing to miss.
    stray = (unparsed_email_rows(raw_values, people, ws.title) if ws else [])
    if stray:
        print(f"⚠️  {len(stray)} row(s) hold an email but weren't read as "
              f"people. If a section was added or reworded, they are being "
              f"MISSED -- check before trusting this list:")
        for rownum, email, label in stray[:12]:
            print(f"     row {rownum}: {email}  |  {label}")
        print()

    # WHOSE PAPERWORK IS DUE TODAY (Megan, 2026-11-18). Theirs goes out
    # SEND_LEAD_DAYS before their own start date, not on one clock for the
    # whole tab. The lead is a floor, so a late BOB and a day the machine was
    # down both still send -- see automations/shared/new_start_timing.py.
    #
    # Only on the tab path: the --office board read has no chart dates to key
    # on, and --only/--test-to are somebody asking for one person by name,
    # which is an instruction and not a schedule.
    if ws is not None and not args.no_lead_gate and not args.only:
        ready, waiting, undated = timing.split(
            people, start_of=lambda pp: pp.chart_date,
            lead_days=config.SEND_LEAD_DAYS)
        if waiting:
            print("\nNot due yet -- %d person/people start later, and theirs "
                  "goes out %d day(s) before:" % (len(waiting),
                                                  config.SEND_LEAD_DAYS))
            for pp in waiting[:12]:
                print("     %-28s %s" % (pp.name,
                                         timing.why_not_yet(
                                             pp.chart_date,
                                             lead_days=config.SEND_LEAD_DAYS)))
            if len(waiting) > 12:
                print("     ... and %d more" % (len(waiting) - 12))
        if undated:
            # Loud, and separate from "not due yet": a chart with no date
            # sends NOBODY on it, so this is the one that needs a person.
            print("\n⚠️  %d person/people have no start date on their chart, "
                  "so there is no way to know when their paperwork is due. "
                  "They are NOT being sent -- add the date above their chart:"
                  % len(undated))
            for pp in undated[:12]:
                print("     %-28s row %s of %r" % (pp.name, pp.row, pp.tab))
        people = ready
        if not people:
            print("\nNobody is due today. Nothing sent.")
            return 0

    # One read of the ledger tab answers both questions asked of it below:
    # who has already been sent, and which address the canary should ask about.
    ledger_rows = ledger.read(workbook)
    sent_map = ledger.already_sent(workbook, rows=ledger_rows)
    to_send, already = _report(people, sent_map, source)

    # Carried over from an earlier week: our ledger already has their packet,
    # so they are correctly not sent again -- but they still have to SHOW. The
    # verdict is worded like the screen's ("Sent 9/7/26") so Slack renders both
    # kinds of hold with one phrase.
    when_map = ledger.sent_when(ledger_rows)
    carried = [(pp, "Sent %s" % ledger.when(when_map, pp)) for pp in already
               if ledger.when(when_map, pp)]

    # Blue Ink's OWN history, not just our log: the team hand-sends too, and a
    # person with a live packet must not get a second one whoever sent the
    # first. This is why Angelica Pedroza got two on 2026-08-24.
    to_send_all = list(to_send)
    held: dict = {}
    if not args.no_dedupe and to_send:
        print(f"\nChecking Blue Ink's own list for packets already sent "
              f"to these {len(to_send)} (last {recent_ui.LOOKBACK_DAYS} days, "
              f"about 10s each)...")
        why = ""
        try:
            try:
                blocked = recent_ui.screen(
                    to_send, headless=not args.headed,
                    known_sent=_a_logged_send(ledger_rows))
            except Exception as exc:
                # Same self-heal as the sweep: on a Monday morning a session
                # that lapsed overnight is signed back in here, not posted.
                if not session_alert.looks_dead(exc):
                    raise
                healed, why = session_alert.heal()
                if not healed:
                    raise
                why = ("it signed in, but Blue Ink still showed it signed "
                       "out")
                print("Signed back in to Blue Ink with this machine's own "
                      "saved login -- reading the list again.")
                blocked = recent_ui.screen(
                    to_send, headless=not args.headed,
                    known_sent=_a_logged_send(ledger_rows))
        except Exception as exc:
            # Only a REAL send has anything to lose here. A dry run mails
            # nobody, so there is no duplicate to prevent and no reason to
            # fail -- on 2026-08-24 a --dry-run came back FAILED on the Hub
            # for a check the preview itself never needed. An expired Blue
            # Ink session or a moved search box lands here the same way.
            print(f"\nCouldn't read Blue Ink's list ({exc}).")
            if session_alert.looks_dead(exc) and args.send:
                # Worse here than in the sweep: the send REFUSES without this
                # check, so a dead session on a Monday means nobody gets docs.
                session_alert.alert_dead(
                    exc, what_failed="the Monday 7:30am send",
                    send_at_risk=True, why_not_healed=why,
                    dry_run=not args.slack)
            if args.send:
                print("REFUSING to send -- without that check this could "
                      "duplicate packets your team already sent by hand. "
                      "Rerun when Blue Ink answers, or pass --no-dedupe if "
                      "you're certain.")
                return 2
            print("Not fatal on a dry run -- nothing is being sent. But the "
                  "WILL SEND list above is UNSCREENED: some of those people "
                  "may already have a packet the team sent by hand, and this "
                  "has to work before --send will do anything.")
            blocked = {}
        held = dict(blocked)
        if blocked:
            print(f"\nALREADY HAVE A PACKET -- {len(blocked)} (skipping)")
            for pp in to_send:
                why = blocked.get(pp.email.strip().lower())
                if why:
                    print(f"  {pp.name:<28} {why}")
            to_send = [pp for pp in to_send
                       if pp.email.strip().lower() not in blocked]
            print(f"\nStill to send: {len(to_send)}")
            # Name them. The WILL SEND list above was printed BEFORE the
            # screen, so on a morning like 2026-08-24 -- 51 of 52 already
            # had packets -- a bare count leaves the reader scrolling to
            # work out who is actually left.
            for pp in to_send:
                print(f"  {pp.name:<28} {pp.email:<38} row {pp.row}")

    if args.limit:
        to_send = to_send[:args.limit]
    _flag_terminated(to_send)

    if not args.send:
        print(f"\nDRY RUN -- nothing sent. Add --send to mail these "
              f"{len(to_send)} people.")
        if args.walk and to_send:
            print("\nWalking the real wizard for the first person, stopping at "
                  "the Send button (leaves a harmless draft):")
            _send_via_ui(workbook, ws, to_send[:1], really_send=False,
                         office_key=(args.office or "").strip().lower(),
                         headless=not args.headed)
        return 0
    if not to_send:
        print("\nNothing to send.")
        # A week where EVERYONE already has a packet is a real outcome, not an
        # empty one -- the 2026-08-24 screen cut 58 people to 3, so 3 to 0 is
        # one quiet Monday away. Falling straight out here would tint nothing
        # and say nothing in Slack, and a silent channel reads exactly like a
        # job that never fired. So mark them and post anyway.
        held_pairs, held_problems, this_week = _handle_held(
            ws, to_send_all, held, carried)
        if held_pairs or held_problems or this_week:
            try:
                _sync_completed(ws, people)
            except Exception as exc:
                print(f"Couldn't refresh completed packets: {exc}")
            try:
                slack_post.post(0, held_problems, held=held_pairs,
                                earlier=this_week, dry_run=not args.slack)
            except Exception as exc:
                print(f"\nThe Slack summary failed ({exc}).")
        # A week where everyone already has their packet IS a delivered run --
        # the same outcome as sending, reached by a shorter road. Saying so
        # here is what stops the ticket hanging open on a quiet Monday.
        _record_run([p.name for p in to_send_all], [], dry_run=not args.send)
        return 0

    if args.via == "api":
        print(f"\nSENDING to {len(to_send)} people via the API"
              f"{' (test bundles)' if args.test_bundle else ''}...")
        failures = _send(workbook, ws, to_send, args.test_bundle)
    else:
        print(f"\nSENDING to {len(to_send)} people through the web app "
              f"(~1 min each, so roughly {max(1, len(to_send))} minutes)...")
        (failures, sent_count, problems, sent_names, failed_names,
         unlogged) = _send_via_ui(workbook, ws, to_send, really_send=True,
                                  office_key=(args.office or "").strip().lower(),
                                  headless=not args.headed)

        # Anyone who SHOULD have docs and doesn't. Deliberate exclusions (quit,
        # failed background, declined) are the report working correctly, so
        # they stay out -- listing 14 of those every Monday would bury the one
        # or two names that actually need somebody.
        for pp in people:
            if pp.eligible or "email" not in pp.skip_reason:
                continue
            problems.append((pp.name, pp.skip_reason))
        held_pairs, held_problems, this_week = _handle_held(
            ws, to_send_all, held, carried)
        problems += held_problems

        # The Blue Ink column is where the green tint and the signed checkbox
        # go. Missing means those marks can't be written -- worth saying out
        # loud, but never a reason to withhold somebody's paperwork.
        warnings = []
        if unlogged:
            # Delivered, but our log doesn't say so. Not a re-send risk (Blue
            # Ink's own history check holds anyone with a live packet), but
            # nobody should find the gap by accident.
            print(f"\nSent but NOT written to the {config.LEDGER_TAB!r} tab "
                  f"({len(unlogged)}): {', '.join(unlogged)}")
            warnings.append(
                "%d packet(s) went out but couldn't be written to the *%s* tab "
                "(Google Sheets quota): %s. They are delivered -- nothing to "
                "re-send -- just missing from the log."
                % (len(unlogged), config.LEDGER_TAB, ", ".join(unlogged)))
        # Only about a chart's own column. On the board path nothing here
        # tints anything -- the board's `Blue Ink` column is ticked by the
        # onboarding run, which is the one place allowed to write it -- so a
        # missing blueink_col is expected rather than a warning.
        if ws and any(not pp.blueink_col for pp in to_send):
            warnings.append(
                "No *%s* column on `%s`, so sent packets could not be marked "
                "green or checked off. The sends themselves went out fine."
                % (config.COL_BLUEINK, ws.title))

        # Tick anyone whose packet Blue Ink now shows as SIGNED. Advisory: a
        # failure here leaves the sheet a little stale, nothing worse.
        try:
            ticked = _sync_completed(ws, people)
            if ticked:
                print(f"Checked off {ticked} completed packet(s) in "
                      f"{config.COL_BLUEINK!r}.")
        except Exception as exc:
            print(f"Couldn't refresh completed packets: {exc}")
            warnings.append("Couldn't refresh the signed/completed checkboxes: "
                            "%s" % str(exc)[:120])

        try:
            slack_post.post(sent_count, problems, warnings=warnings,
                            held=held_pairs, earlier=this_week,
                            dry_run=not args.slack)
        except Exception as exc:
            print(f"\nThe Slack summary failed ({exc}). The sends themselves "
                  "are fine and logged -- this is only the notification.")
    if args.via != "api":
        _record_run(sent_names, failed_names, dry_run=False)
    print(f"\nDone: {len(to_send) - failures} sent, {failures} failed. "
          f"Logged in the {config.LEDGER_TAB!r} tab.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
