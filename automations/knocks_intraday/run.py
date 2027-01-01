"""The intraday knock boards — every enrolled office, the CURRENT day.

THREE MOMENTS IN A REP'S DAY, EACH ON THAT OFFICE'S OWN CLOCK:

  2:00 PM  first knocks   — did we get out the door
  5:15 PM  money lap      — knocks going into the start of money lap
  9:00 PM  end of day     — the full breakdown to read at night

Cody Cannon asked for all three (Slack DM 2026-08-24). Raf asked for the 9 PM
board org-wide the next morning, writing "9:00PM CEN" — which read as one clock
for everybody. Megan settled it 2026-08-25: **office-local, all three**, Mon-Sat.
That distinction is not cosmetic. Four of the eleven enrolled offices are
EASTERN (aya, hammad, salik, nii), so a single Central fire would have handed
them their "first knocks" board at 3 PM — an hour into the afternoon it exists
to check on — and their EOD board at 10 PM.

WHICH OFFICE IS OWED WHICH SLOT lives in `schedule.py`, which is pure clock
arithmetic and testable without a browser. This file pulls, renders and posts
what that module says is due.

TONIGHT'S PULL MUST NOT BECOME TOMORROW'S ANSWER. Every slot is a partial day —
reps keep knocking after it. Tomorrow morning the same calendar date is
"yesterday", and the morning board has to re-collect it from ownerville. So this
module writes NOTHING either of the morning readers looks at:

  · the `/knocks` cache — never touched. We call the pull directly, so
    `knocks_request.service.save_rows` is never reached. (It would refuse today
    anyway: it stores only finished days.)
  · the captainship build's sidecar — our PNGs and rows go under
    `output/knocks_intraday/`, never under `captainship_drafts` RENDER_DIR,
    which is the tree `service.cached_rows` globs for `daily_knocks_*`.

`test_no_morning_reuse` pins both. It is the test to run before changing where
this module writes anything.

Nothing here scrapes or draws anything new: the pull is the same
`pull_offices_days` the morning boards use and the image is the same
`render_knocks_boards`. What is new is the trigger and the post.

    python -m automations.knocks_intraday.run --tick              # what's due now
    python -m automations.knocks_intraday.run --slot eod           # dry-run, all
    python -m automations.knocks_intraday.run --slot first --office cody
    python -m automations.knocks_intraday.run --tick --send        # posts
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path
from typing import List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 — Windows console, best effort
    pass

from automations.knocks_intraday import roster
from automations.shared import knock_kpis
from automations.weekly_knock_dispositions import teams as TEAMS

OUT_DIR = Path("output") / "knocks_intraday"
# Our OWN Chrome profile: the shared one is first-come-first-served and this
# job runs alongside whatever else the evening has going. Ownerville itself
# parallelises fine — the limit is one browser per profile dir.
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / "_shared" / ".browser_profile_knocks_intraday")

POST_EMOJI = ":door:"
# How a zone is SPELLED in the caption. Standard-time spelling year-round, on
# purpose: Megan 2026-08-25 ("CST instead of central") — nobody here writes CDT
# in August, and an office reading its own board wants the abbreviation it uses.
# Keyed by IANA zone, so an office in a new zone must be spelled here rather
# than silently posting a zone name nobody recognises.
ZONE_ABBR = {
    "America/Chicago": "CST",
    "America/Detroit": "EST",
    "America/New_York": "EST",
    "America/Indiana/Indianapolis": "EST",
}
DEFAULT_ABBR = "CST"


def central_today() -> dt.date:
    from automations.total_knocks.pull import central_today as _ct
    return _ct()


def compare_office() -> str:
    """Whose TOTAL rides every board as the teal comparison line. Resolved
    through the same alias table the morning boards use, so a re-spelling of
    his name in ownerville doesn't silently drop the line."""
    from automations.knocks_request.service import compare_office as _c
    try:
        return _c()
    except Exception:  # noqa: BLE001 — no comparison is not a failed board
        return ""


def _norm(name: str) -> str:
    return " ".join((name or "").lower().split())


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


def first_name(owner: str) -> str:
    """'Cody Cannon' -> 'Cody'. The board posts in that office's OWN channel,
    so the full ICD name in the header is saying what the channel already says
    (Megan 2026-08-25). The first name stays because two offices SHARE
    #elite-prime-sales — Hammad and Salik — and with no name at all their two
    boards are indistinguishable sitting next to each other.

    Capitalize the leading letter so an owner stored lowercase for matching
    (trang's Tableau match-key is 'trang canavan') still reads 'Trang' in the
    caption. Only the first letter — 'DeShawn'/'McCoy' keep their inner caps."""
    first = (owner or "").strip().split()[0] if (owner or "").strip() else ""
    return first[:1].upper() + first[1:] if first else ""


def _date_text(day: dt.date) -> str:
    """'8/25' — no leading zeros. Built by hand, not %-m/%-d, which is
    glibc/BSD only and throws on Windows (the cross-platform rule)."""
    return f"{day.month}/{day.day}"


def zone_abbr(office) -> str:
    """How this office's zone is written in its own caption."""
    return ZONE_ABBR.get(getattr(office, "timezone", "") or "", DEFAULT_ABBR)


def _clock(slot) -> str:
    """'2:00 PM' / '5:15 PM' — no leading zero, no %-I (Windows rejects it)."""
    hh = slot.hour % 12 or 12
    return f"{hh}:{slot.minute:02d} {'AM' if slot.hour < 12 else 'PM'}"


def _caption(owner: str, day: dt.date, slot, abbr: str) -> str:
    """What rides above the image.

    Every slot is a partial day, so each carries the time it was taken — a
    screenshot of it outlives this message, and "Total Knocks" with no stamp
    reads as a finished day. The time is the OFFICE's, in the office's own
    abbreviation: a Michigan office reading "9:00 PM CST" would be looking at a
    board stamped an hour off its own evening. Just the stamp, though: how the
    morning re-pull works is our plumbing, not something the channel needs
    reading every night (Megan 2026-08-25)."""
    who = first_name(owner)
    who = f"{who} — " if who else ""
    return (f"{POST_EMOJI} *Total Knocks — {slot.label} — {who}"
            f"{_date_text(day)}*\n_As of {_clock(slot)} {abbr}._")


def _build_guest_boards(rec: dict, day: dt.date, extra, *,
                        logfn=print) -> None:
    """Draw each guest office's own board off the rows just taken off `rec`.

    Their reps, the same Chan comparison line, drawn FLAT: the team split
    reads the host's sales board and these reps are not on it, so every one of
    them would land in one grey UNASSIGNED band. A guest board that fails to
    draw is logged and dropped — it must never cost the host the board his
    whole channel is waiting on."""
    for guest, g_rows in (rec.get("guest_rows") or {}).items():
        try:
            from automations.total_knocks import guest_board as _gb
            g_png, _shape = _gb.build(
                day, guest, g_rows, extra_totals=extra,
                out_dir=OUT_DIR / "guests", date_text=_date_text(day),
                logfn=lambda m: logfn(f"[knocks] {m}"))
            if g_png is not None:
                rec.setdefault("guest_pngs", {})[guest] = g_png
        except Exception as e:  # noqa: BLE001 — a guest ≠ the host's board
            logfn(f"[knocks] ⚠ {guest} board off {rec.get('key')} failed "
                  f"({type(e).__name__}: {e}) — {rec.get('key')}'s board is "
                  "unaffected")


def build(slot, jobs_in, *, logfn=print) -> List[dict]:
    """Pull + render the CURRENT-day board for each office owed `slot`.

    `jobs_in` is [(office, local_date), …] — the office's OWN date, not the
    runner's. At 9 PM Central it is already tomorrow in UTC and still today in
    Denver; "which day did this office knock" is a question about the office's
    calendar, so the caller (schedule.due) answers it and this function trusts
    it rather than re-deriving a date from the machine clock.

    Returns one dict per office: {office, label, day, channel_id, channel_name,
    token_file, png, rows, error}. A per-office failure rides in its own dict
    and never aborts the others — one dark office must not cost the other ten
    their board.
    """
    from automations.rashad_metrics.knocks_pull import pull_offices_days
    from automations.total_knocks import render as knocks_render

    offices = [o for o, _d in jobs_in]
    days = {o.key: d for o, d in jobs_in}
    for line in roster.blocked_lines():
        logfn(f"[knocks] not included: {line}")
    logfn(f"[knocks] {slot.key}: {len(offices)} office(s) — "
          + ", ".join(f"{o.key} {days[o.key].isoformat()}" for o in offices))

    # Chan's TOTAL rides every board as the comparison line (Raf 2026-08-23,
    # the same teal row the morning boards carry) — Megan asked for it here
    # too, 2026-08-25. He is pulled in the SAME session as the offices, never
    # a second one: a comparison is a nicety and must not cost its own login.
    compare = compare_office()
    compare_days = sorted({d for d in days.values()})
    jobs = [(o.knocks_office, [days[o.key]]) for o in offices]
    if compare and _norm(compare) not in {_norm(o.knocks_office) for o in offices}:
        jobs.append((compare, compare_days))
    # A SESSION THAT DIES TAKES EVERY OFFICE WITH IT — AS FAILURES, NOT A CRASH
    # (2026-10-21). pull_offices_days raises outright when ownerville's login
    # is dead ("session expired or missing, and the unattended login ... did not
    # reach a live session either"). That escaped build(), so the slot never
    # printed its "eod: posted= skipped= failed=" line; knocks_intraday.sh reads
    # that line to decide whether a pass did any work, saw none, and published
    # NOTHING — no red card, no #claudecorrections alert. Cody, Haytham and Raf
    # had no 9 PM board and Haytham was the one who noticed. Charging the error
    # to each office lands it on the per-office failure path below, which is
    # already loud.
    try:
        pulled = {name: (by_day, err) for name, by_day, err in
                  pull_offices_days(jobs, verbose=True, profile_dir=PROFILE_DIR)}
    except Exception as e:  # noqa: BLE001 — a dead session fails every office
        logfn(f"[knocks] ❌ ownerville pull died for the whole slot: "
              f"{type(e).__name__}: {str(e)[:200]}")
        pulled = {name: ({}, e) for name, _days in jobs}

    # A failed comparison costs one line, never the board.
    chan_by_day, chan_err = pulled.get(compare, ({}, None))
    if chan_err is not None:
        logfn(f"[knocks] ⚠ {compare} comparison pull failed "
              f"({type(chan_err).__name__}) — boards go out without the line")
        chan_by_day = {}

    out: List[dict] = []
    for o in offices:
        day = days[o.key]
        rec = {"office": o.knocks_office, "key": o.key, "day": day,
               "abbr": zone_abbr(o),
               "label": o.header_label or o.owner,
               # channel_for() overrides an HOURLY office to its own channel
               # (trang -> #freshsuccess-team); everyone else = o.channel_id.
               "channel_id": roster.channel_for(o), "channel_name": o.channel_name,
               # Only set where two offices SHARE a channel (Hammad + Salik →
               # #elite-prime-sales), so each board is attributable.
               "header_label": o.header_label,
               "token_file": o.slack_token_file,
               "png": None, "rows": [], "error": None}
        by_day, err = pulled.get(o.knocks_office, ({}, None))
        try:
            if err is not None:
                raise err
            rows = by_day.get(day) or []
            # Reps knocking under this office who belong to somebody else come
            # off it here (Carlos's fourteen on Raf's ownerville, 2026-09-25),
            # before the board is drawn — so the TOTAL, the rate columns and
            # the team bands are all computed over the reps actually shown.
            # Their own board rides along on `rec`, built from the same pull.
            from automations.total_knocks import guests as _guests
            rows, rec["guest_rows"] = _guests.split(
                o.knocks_office, rows, logfn=lambda m: logfn(f"[knocks] {m}"))
            rec["rows"] = rows
            # Chan's comparison line, built BEFORE the empty-office exit
            # below: it is also the guest boards' comparison line, and a day
            # when only the guests knocked still owes them their board.
            extra = []
            chan_rows = chan_by_day.get(day) or []
            if chan_rows and _norm(o.knocks_office) != _norm(compare):
                extra.append((compare, chan_rows))
                rec["compared_to"] = compare
            elif not chan_rows:
                logfn(f"[knocks] {o.key}: no {compare} rows for {day} — "
                      "board goes out without the comparison line")
            _build_guest_boards(rec, day, extra, logfn=logfn)
            if not rows:
                # Visible absence, never a blank board (standing rule): no post
                # goes out for this office and the log says which one.
                logfn(f"[knocks] ⚠ {o.key}: no rows — nothing to post")
                out.append(rec)
                continue
            # Per-office out dir: the renderers name files by DATE, so two
            # offices in one run would otherwise overwrite each other.
            # Broken up by team for an office whose sales board can say who
            # is on what (Raf 2026-09-13, "the team breakdown for all his
            # daily interval knock dispo posts"). RAF'S IS THE ONLY ONE THAT
            # CHANGES (Megan, same day): teams.SALES_BOARDS holds his board
            # and no one else's, so for_office returns None for every other
            # office and their boards are untouched. It is cached per office
            # per week, so the slots after the first cost no Sheets read.
            _teams = TEAMS.for_office(o.knocks_office, day)
            pngs, shape = knocks_render.render_knocks_boards(
                day, rows=rows, out_dir=OUT_DIR / _slug(o.knocks_office),
                title_suffix=first_name(rec["label"]),
                date_text=_date_text(day), extra_totals=extra,
                teams=_teams,
                # Raf's green / gray / red KPIs — every office (2026-10-21).
                kpis=knock_kpis.for_office(o.knocks_office, logfn=logfn))
            rec["png"] = pngs[0]
            rec["shape"] = shape
            logfn(f"[knocks] {o.key}: {len(rows)} rep(s) -> {pngs[0].name}")
        except Exception as e:  # noqa: BLE001 — one office ≠ the run
            rec["error"] = e
            logfn(f"[knocks] ❌ {o.key}: {type(e).__name__}: {str(e)[:160]}")
        out.append(rec)
    return out


def token_path(rec: dict) -> Optional[Path]:
    """Where a cross-workspace office's own bot token lives on this machine
    (trang → FRESH SUCCESS), or None for an office that posts as Lucy. Same
    file `office_metrics.runner` and the weekly board read."""
    tf = rec.get("token_file")
    if not tf:
        return None
    return Path.home() / ".config" / "recruiting-report" / tf


def access_pending(rec: dict) -> bool:
    """The pull failed ONLY because ownerville still shows our access request
    as "Request Sent" (run_all_owners' 'ov access request pending' reason)."""
    err = rec.get("error")
    return err is not None and "access request pending" in str(err)


def post(results: List[dict], slot, *, dry_run: bool = True,
         logfn=print) -> int:
    """Post each office's board to its own channel. Returns an exit code.

    An office with no rows is SKIPPED, not posted as an empty board — the
    standing never-post-blank rule. It still shows in the log so a silent
    office is visible to whoever reads the run.

    AN OFFICE WHOSE PULL RAISED IS FAILED, NOT SKIPPED. "Nothing posted" is the
    only thing those two states share; one is an answer and the other is the
    absence of one. Skipping a raised office is what let a dead board exit 0 and
    paint the card green on 2026-08-29 — see the branch below.

    CROSS-WORKSPACE OFFICES POST WITH THEIR OWN TOKEN, never Lucy's. Trang's
    channel lives in the FRESH SUCCESS workspace; posting her board on the AO
    token would either fail or, worse, land a channel id that means something
    different over there. The no-fallback rule is absolute.

    A MISSING CROSS-WORKSPACE TOKEN IS A FAILURE, NOT A SKIP (Megan 2026-08-25:
    "it should fail loudly"). This used to count as `skipped` and reasoned that
    the office "simply can't be posted from this box" — structural, so benign.
    It isn't benign: the run then exited 0, the wrapper published SUCCESS, and
    the card went GREEN while an office got no board and nobody heard about it.
    That is exactly the silent drop the never-post-blank rule exists to stop,
    only quieter — a blank board is at least visible.

    It is the likeliest way this breaks, too: push_slack_tokens moves only the
    MAIN workspace pair, so every new machine starts without the cross-workspace
    ones. Lucy 3 posted the 2026-08-23 trackers to all 15 orgs except Trang's
    for precisely this reason.

    So it counts as FAILED: non-zero exit -> the wrapper publishes 'failed' ->
    the card goes red AND publish_done's alert_on_fail posts to the corrections
    channel. The other offices still post — one office's missing credential must
    not cost the other eleven their boards.
    """
    import os

    from automations.shared import slack_metrics_post as smp

    # Offices whose MIRROR channel already gets a dispositions board. Their
    # primary post still goes out; only the mirror copy is skipped. Computed
    # once per slot, and best-effort: if the registries can't be read we mirror
    # exactly as before — a duplicate is noise, a board that vanishes is a
    # report nobody notices died. See roster.mirror_collisions.
    try:
        from automations.knocks_intraday import roster as _roster
        _mirror_off = {o.key for o in _roster.mirror_collisions(
            [o for o in _roster.everyone()])}
    except Exception:      # noqa: BLE001
        _mirror_off = set()
    if _mirror_off:
        logfn(f"[knocks] mirror copy suppressed for: {', '.join(sorted(_mirror_off))} "
              "(the mirror channel already gets a dispositions board)")

    posted = failed = skipped = 0
    for rec in results:
        day = rec["day"]
        cap = _caption(rec["label"], day, slot, rec["abbr"])
        if access_pending(rec):
            # WAITING ON THE OWNER, NOT BROKEN (2026-10-26). The Office Access
            # row still reads "Request Sent": the owner has not accepted our
            # access request, so there is no board to make and nothing in
            # this code to fix. Omar's first nights went red in
            # #claudecorrections for exactly this, a ticket nobody here can
            # close. Same reading disposition_signup.resolve_office gives it
            # (PENDING = a retry, not a failure). Not a marker either, so the
            # first tick after he accepts posts the board.
            skipped += 1
            rec["waiting"] = True
            logfn(f"[knocks] ⏳ {rec['key']}: ownerville access request still "
                  "pending — the owner has to accept it; no board until then")
            continue
        if rec["error"] is not None:
            # A BROKEN PULL IS A FAILURE, NOT A SKIP (2026-08-30). This used to
            # share the `skipped` branch with a verified-empty office, on the
            # reasoning that neither one posts so neither one matters. They are
            # opposites: an empty office HAS its answer and the answer is
            # nothing; a raised office has no answer at all.
            #
            # What that cost, 2026-08-29: Hammad's 9 PM board died on the
            # ownerville Office-Access table (RuntimeError after 3x30s of
            # stalled DataTables AJAX), the slot logged
            # `posted=2 skipped=2 failed=0`, exited 0, and knocks_intraday.sh
            # published the phase SUCCESS. Green card, no #claudecorrections
            # alert, and that office simply had no board that night — found only
            # because someone went looking. schedule.GRACE_MIN had closed by the
            # time the pass ended, so it never retried either.
            #
            # Same treatment the missing cross-workspace token already gets
            # below, for the reason Megan gave it (2026-08-25: "it should fail
            # loudly"). The other offices still post — one dark office must not
            # cost the rest their board.
            failed += 1
            logfn(f"[knocks] ❌ {rec['key']}: {type(rec['error']).__name__}: "
                  f"{str(rec['error'])[:160]} — no board, and NOT calling this "
                  "a clean run")
            continue
        if rec["png"] is None:
            # Verified empty: the pull WORKED and the office genuinely logged
            # nothing (Salik, the same 2026-08-29 slot — Time Tracker answered
            # 200 with no rows). Never a blank board, and never a failure.
            skipped += 1
            logfn(f"[knocks] skip {rec['key']} (no rows) — nothing posted")
            continue
        tok = token_path(rec)
        if tok is not None and not tok.exists():
            # LOUD, not quiet — see the note above. Counted as failed so the run
            # exits non-zero and the Hub card cannot go green over a missing board.
            failed += 1
            logfn(f"[knocks] ❌ {rec['key']}: cross-workspace token ({tok}) "
                  f"isn't on this machine — NOT posting with Lucy's token, and "
                  f"NOT calling this a clean run. Push it with "
                  f"`lucy push_cred_file {tok.name} \"<this machine>\"` "
                  f"from a box that has it.")
            continue
        if dry_run:
            who = " (own workspace token)" if tok else ""
            logfn(f"[knocks] would post to {rec['channel_name']}{who}: "
                  f"{rec['png']}")
            posted += 1
            continue
        keep_chan, keep_label = smp.CHANNEL_ID, smp.HEADER_LABEL
        keep_tok = os.environ.get("SLACK_USER_TOKEN")
        try:
            smp.CHANNEL_ID = rec["channel_id"]
            smp.HEADER_LABEL = rec.get("header_label", "") or ""
            if tok is not None:
                # _client() reads SLACK_USER_TOKEN per call, so this office's
                # thread lookup AND its image both ride its own workspace
                # token. Restored in the finally, always.
                os.environ["SLACK_USER_TOKEN"] = tok.read_text(
                    encoding="utf-8-sig").strip()
            smp.post_reply_with_image(
                Path(rec["png"]), comment=cap, today=day,
                channel_id=rec["channel_id"],
                file_name=f"{rec['label']} knocks {day} {slot.key}.png",
                wait_visible=True,
                # Skip the MIRROR copy when the mirror channel already gets a
                # dispositions board for this office (Megan 2026-09-04). Raf is
                # the live case: this board goes to #alphalete-sales, which
                # mirrors into #alphalete-lvl1-chat, where gap_alerts had
                # already posted the same knock board minutes earlier — 9/3 at
                # 21:04 and 21:08. The primary post is untouched, so
                # #alphalete-sales keeps the board it has always had and lvl1
                # stops getting two. DERIVED from the registries, not a name
                # check: an office that leaves the dispositions roster starts
                # mirroring again on its own.
                mirror=rec["key"] not in _mirror_off,
                # EVERY slot posts to the CHANNEL, not into the day's Metrics
                # thread (Megan 2026-08-25, of the 9 PM board and then of Cody's
                # 2 PM / 5:15 PM: "should NOT go in a thread but just be posted
                # to the channel so everyone can see it"). The whole point of
                # the night board is that people read it without digging — Raf
                # asked for it so "people can look at it at night for break
                # downs". A thread reply is exactly the burial that defeats it.
                top_level=True)
            posted += 1
            rec["posted"] = True
            logfn(f"[knocks] ✓ posted {rec['key']} -> {rec['channel_name']}")
        except Exception as e:  # noqa: BLE001 — one channel ≠ the run
            failed += 1
            logfn(f"[knocks] ❌ post {rec['key']}: {type(e).__name__}: {e}")
        finally:
            smp.CHANNEL_ID, smp.HEADER_LABEL = keep_chan, keep_label
            if keep_tok is None:
                os.environ.pop("SLACK_USER_TOKEN", None)
            else:
                os.environ["SLACK_USER_TOKEN"] = keep_tok
    logfn(f"[knocks] {slot.key}: {'DRY-RUN ' if dry_run else ''}"
          f"posted={posted} skipped={skipped} failed={failed}")
    return 1 if failed else 0


def post_guests(results: List[dict], slot, *, dry_run: bool = True,
                logfn=print) -> int:
    """Deliver each guest office's board to its OWN people. Returns an exit
    code, and it is always 0 for a destination that isn't configured yet.

    SEPARATE FROM post() ON PURPOSE. The host loop owns the counters, the
    delivery manifest and the per-office markers that decide what a retry
    re-posts; a guest board is a second audience for the same pull, not
    another office, and folding it into that loop would have one guest's
    iMessage failure mark a host office undelivered. A guest failing here is
    logged and counted on its own — the host's board already landed."""
    sent = failed = 0
    for rec in results:
        for guest, png in (rec.get("guest_pngs") or {}).items():
            from automations.total_knocks import guest_board as _gb
            who = first_name(rec["label"])
            cap = (f"{POST_EMOJI} *Total Knocks — {slot.label} — {guest} — "
                   f"{_date_text(rec['day'])}*\n_As of {_clock(slot)} "
                   f"{rec['abbr']}. Reps dispositioning on "
                   f"{who}'s ownerville._")
            res = _gb.deliver(png, guest, cap, dry_run=dry_run,
                              logfn=lambda m: logfn(f"[knocks] {m}"))
            sent += len(res["sent"])
            failed += len(res["failed"])
    if sent or failed:
        logfn(f"[knocks] guest boards: {'DRY-RUN ' if dry_run else ''}"
              f"sent={sent} failed={failed}")
    return 1 if failed else 0


def _ran_path() -> Path:
    """Per-machine 'already posted' markers. Never committed — two machines
    running the same slot is a deploy question, not a state question."""
    return (Path.home() / ".config" / "recruiting-report"
            / "knocks-intraday-ran.json")


def load_markers() -> set:
    import json
    try:
        return set(json.loads(_ran_path().read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001 — no file / bad file = nothing posted yet
        return set()


def record_marker(marker: str) -> None:
    """Written only AFTER a successful post, so a crash mid-slot retries on the
    next tick instead of marking a board that never landed."""
    import json
    p = _ran_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        keep = load_markers() | {marker}
        # Markers are date-stamped; keep it from growing forever.
        today = dt.date.today().isoformat()
        cutoff = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        keep = {m for m in keep if m.rsplit(":", 1)[-1] >= cutoff or
                m.endswith(today)}
        p.write_text(json.dumps(sorted(keep)), encoding="utf-8")
    except Exception:  # noqa: BLE001 — a marker that won't write is not fatal
        pass


MANIFEST_ID = "knocks_intraday"     # schedule_config key = Hub report_id


def record_delivery(slot, results, *, logfn=print) -> None:
    """Today's delivery manifest: which office boards landed, which didn't.

    WHY (2026-09-14): Joseph's 9 PM board died on files.completeUploadExternal,
    the ticket opened, and ten minutes later delivery_check refused to close it
    — "verify is not wired and it wrote no manifest today". Without this file a
    clean run can never prove it delivered, so every ticket stays open forever.

    MERGED ACROSS THE DAY: the 9 PM slot fires once per timezone, and a later
    tick (Central, a retry) must not wipe an Eastern office that failed earlier.
    An office that fails and then posts on a retry moves from failed to
    succeeded. A verified-empty office (no rows) has its answer, so it counts as
    delivered. alert=False: a failed tick already exits 1 and the wrapper's
    'failed' publish opens the ticket — the manifest must not ping twice."""
    try:
        from automations.shared import run_manifest as rm
        good, bad = set(), set()
        for rec in results:
            part = f"{rec['key']}:{slot.key}"
            if access_pending(rec):
                continue        # neither delivered nor broken — waiting on the owner
            if rec.get("posted") or (rec.get("png") is None
                                     and rec.get("error") is None):
                good.add(part)
            else:
                bad.add(part)
        prior = rm.read_manifest(MANIFEST_ID) or {}
        if str(prior.get("run_ts") or "").startswith(dt.date.today().isoformat()):
            ok_all = set(prior.get("succeeded") or [])
            bad_all = set(prior.get("failed") or [])
        else:
            ok_all, bad_all = set(), set()
        ok_all = (ok_all - bad) | good
        bad_all = (bad_all - good) | bad
        rm.write_manifest(
            MANIFEST_ID, kind="office", failed=sorted(bad_all),
            succeeded=sorted(ok_all), alert=False,
            note=(f"{len(ok_all)} board(s) delivered today"
                  + (f"; MISSING: {', '.join(sorted(bad_all))}" if bad_all else "")))
    except Exception as e:  # noqa: BLE001 — a manifest must never fail the run
        logfn(f"[knocks] ⚠ delivery manifest not written: {type(e).__name__}: {e}")


# --- a first miss waits for the next pass ------------------------------------
#
# WHY (2027-01-01). Intraday Knocks opened 17 red tickets in December. Nearly
# all were the 8 PM Central pass meeting a slow OwnerVille, and the next pass,
# minutes later, posted the same boards. The alert was out before the retry ran.
#
# So a board missed ONLY because OwnerVille did not load waits for one more
# pass before it goes red. Never silently:
#   * the SECOND miss goes red,
#   * so does a first miss with no time left for another pass,
#   * so does a wait whose window shut without a second pass (overdue_holds),
#   * anything else (a failed Slack post, no access, a wrong name) is red at once.
_SLOW_OV = re.compile(
    r"timeout|timed out|never finished loading|couldn't reach the ownerville "
    r"office access|held the ownerville session|session expired or missing|"
    r"failed to fetch|net::err_", re.I)
# One launchd tick (5 min after the last pass ended) plus room to start.
HOLD_MIN_LEFT = 7


def _holds_path() -> Path:
    return _ran_path().with_name("knocks-intraday-holds.json")


def load_holds() -> dict:
    """{marker: "waiting" | "told"}"""
    import json
    try:
        return dict(json.loads(_holds_path().read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001 — no file = nothing waiting
        return {}


def save_holds(holds: dict) -> bool:
    import json
    try:
        p = _holds_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(holds, sort_keys=True), encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001
        return False


def slow_ownerville(rec: dict) -> bool:
    err = rec.get("error")
    return (err is not None and not access_pending(rec)
            and bool(_SLOW_OV.search(f"{type(err).__name__}: {err}")))


def may_hold(slot, jobs_in, results, *, now=None, logfn=print) -> bool:
    """True when everything this pass missed gets one more try before the red."""
    from automations.knocks_intraday import schedule as S
    now = now or dt.datetime.now(dt.timezone.utc)
    missed = [r for r in results if not r.get("posted")
              and not verified_empty(r) and not access_pending(r)]
    holds = load_holds()
    offices = {o.key: o for o, _d in jobs_in}
    keys = [f"{r['key']}:{slot.key}:{r['day'].isoformat()}" for r in missed]
    ok = bool(missed)
    for r, key in zip(missed, keys):
        left = (S.slot_window(offices[r["key"]], slot, now)[1]
                - S.local_now(offices[r["key"]], now))
        if (key in holds or not slow_ownerville(r)
                or left < dt.timedelta(minutes=HOLD_MIN_LEFT)):
            ok = False
    for key in keys:
        holds[key] = "waiting" if ok else "told"
    # A wait nobody wrote down could never be followed up, so it isn't taken.
    ok = save_holds(holds) and ok
    if ok:
        logfn(f"[knocks] {slot.key} HELD: OwnerVille was slow for "
              + ", ".join(r["key"] for r in missed)
              + " — trying again next pass; red if that misses too")
    return ok


def overdue_holds(now, markers, *, logfn=print) -> int:
    """A board that waited and never got its second pass goes red now. Returns
    1 when there was one. Also forgets boards that landed and old days."""
    from automations.knocks_intraday import schedule as S
    holds = load_holds()
    if not holds:
        return 0
    offices = {o.key: o for o in roster.everyone()}
    late: dict = {}
    keep = {}
    for key, state in holds.items():
        if key in markers:
            continue
        okey, skey, day = key.split(":")
        office, slot = offices.get(okey), S.SLOTS_BY_KEY.get(skey)
        if office and slot and S.is_due(office, slot, now, markers):
            keep[key] = state                  # still has a pass coming
        elif state == "waiting":
            late.setdefault(skey, []).append(okey)
            keep[key] = "told"
        elif day >= (now.date() - dt.timedelta(days=1)).isoformat():
            keep[key] = state
    if keep != holds:
        save_holds(keep)
    for skey, keys in late.items():
        logfn(f"[knocks] ❌ no second try before the window shut: "
              f"{', '.join(keys)}")
        # The line knocks_intraday.sh reads to publish a failed slot.
        logfn(f"[knocks] {skey}: posted=0 skipped=0 failed={len(keys)}")
    return 1 if late else 0


# The slots that read a FINISHED day. An office that read clean with no knocks
# here is done, the same as one whose board posted.
#
# WHY (12/26, ticket failure-knocks_intraday): Nii and Vincent had no knocks, so
# no board, so no marker, and the 60-minute End of Day window re-read them every
# few minutes. OwnerVille's Office Access page stalled on some of those extra
# reads, and each stall overwrote the good "no knocks" with FAILED — a red
# ticket over a night when every board owed had posted.
#
# NOT the 2 PM / 5:15 PM / hourly slots: there the day is still going, and an
# office empty on one tick can have knocks on the next.
FINAL_SLOTS = ("eod", "h21")


def verified_empty(rec: dict) -> bool:
    """The pull WORKED and the office logged nothing. An error, or an access
    request still waiting on the owner, is not an answer."""
    return (rec.get("error") is None and rec.get("png") is None
            and not rec.get("rows"))


def run_slot(slot, jobs_in, *, dry_run: bool, logfn=print,
             hold: bool = False) -> int:
    """One slot, the offices due for it. Markers are recorded per office, so a
    single office failing is retried next tick without re-posting the ten that
    already landed.

    A marker means THE BOARD LANDED, not "it rendered". Until 2026-09-15 this
    marked every rendered office, so a post that raised (Joseph, 9/14,
    files.completeUploadExternal) was marked done and never retried inside
    GRACE_MIN — the retry this docstring promised never happened.

    AT END OF DAY A CLEAN "NO KNOCKS" IS ALSO AN ANSWER (2026-12-27): see
    FINAL_SLOTS."""
    if not jobs_in:
        return 0
    results = build(slot, jobs_in, logfn=logfn)
    rc = post(results, slot, dry_run=dry_run, logfn=logfn)
    guests_rc = post_guests(results, slot, dry_run=dry_run, logfn=logfn)
    if rc and hold and not dry_run and may_hold(slot, jobs_in, results,
                                                logfn=logfn):
        rc = 0
    rc |= guests_rc
    if not dry_run:
        for rec in results:
            if rec.get("posted") or (slot.key in FINAL_SLOTS
                                     and verified_empty(rec)):
                record_marker(f"{rec['key']}:{slot.key}:{rec['day'].isoformat()}")
        record_delivery(slot, results, logfn=logfn)
    return rc


def main() -> int:
    from automations.knocks_intraday import schedule as S
    from automations.office_metrics.offices import unconfirmed_timezones

    ap = argparse.ArgumentParser(
        description="Intraday knock boards, on each office's own clock.")
    ap.add_argument("--tick", action="store_true",
                    help="post whatever is due RIGHT NOW (what launchd runs)")
    ap.add_argument("--slot", choices=[s.key for s in S.ALL_SLOTS],
                    help="run one slot explicitly, ignoring the clock "
                         "(h12…h21 are the hourly slots)")
    ap.add_argument("--send", action="store_true",
                    help="actually post to Slack (default: dry-run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="render only, no Slack post (the default)")
    ap.add_argument("--office", help="one office key, e.g. cody")
    ap.add_argument("--date", help="YYYY-MM-DD (default: each office's today)")
    a = ap.parse_args()

    dry = not a.send
    bad = roster.unknown_keys()
    if bad:
        raise SystemExit(f"roster names offices that don't exist: {bad}")

    def _for(slot_key):
        offices = roster.enrolled(slot_key)
        if a.office:
            offices = [o for o in offices if o.key == a.office]
        return offices

    # A guessed timezone is not a fact. Say so out loud, every run.
    unknown = [k for k in unconfirmed_timezones()
               if k in {o.key for o in roster.everyone()}]
    if unknown:
        print(f"[knocks] ⚠ no confirmed timezone for {', '.join(unknown)} — "
              "running them on the Central default", flush=True)

    if a.tick:
        now = dt.datetime.now(dt.timezone.utc)
        markers = load_markers()
        rc = did = 0
        for slot in S.ALL_SLOTS:
            offices = _for(slot.key)
            jobs = [(d.office, d.local_date)
                    for d in S.due(now, offices, done=markers)
                    if d.slot is slot]
            if not jobs:
                continue
            did += 1
            print(f"[knocks] {slot.key} due: "
                  f"{', '.join(o.key for o, _ in jobs)}", flush=True)
            rc |= run_slot(slot, jobs, dry_run=dry, hold=True)
        if not dry:
            rc |= overdue_holds(now, load_markers())
        if not did:
            def _slots_for(office):
                return [s for s in S.ALL_SLOTS
                        if office.key in {o.key
                                          for o in roster.enrolled(s.key)}]

            for line in S.describe(now, roster.everyone(), _slots_for):
                print(f"[knocks] {line}", flush=True)
            print("[knocks] nothing due this tick", flush=True)
        return rc

    if not a.slot:
        raise SystemExit("Pick one: --tick (what's due now) or --slot "
                         f"<{'|'.join(s.key for s in S.SLOTS)}>.")
    slot = S.SLOTS_BY_KEY[a.slot]
    offices = _for(slot.key)
    if not offices:
        raise SystemExit(
            f"No office enrolled for --slot {slot.key}"
            + (f" matching --office {a.office}" if a.office else "")
            + f". Enrolled: {', '.join(o.key for o in roster.enrolled(slot.key))}")
    if a.date:
        day = dt.date.fromisoformat(a.date)
        jobs = [(o, day) for o in offices]
    else:
        now = dt.datetime.now(dt.timezone.utc)
        jobs = [(o, S.local_now(o, now).date()) for o in offices]
    print(f"[knocks] {slot.key} — {'DRY-RUN' if dry else 'LIVE'} — "
          f"{', '.join(o.key for o in offices)}", flush=True)
    return run_slot(slot, jobs, dry_run=dry)


if __name__ == "__main__":
    raise SystemExit(main())
